import datetime
import logging
import re
import uuid
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.clock import as_utc, resolve_owner_timezone
from app.db.session import async_session_factory
from app.integrations.llm.base import LLMProvider
from app.integrations.llm.factory import get_llm_provider
from app.models.career import (
    Company,
    Contact,
    FollowUpTask,
    Opportunity,
    OpportunityContact,
    OpportunityEvent,
    ReviewProposal,
)
from app.models.mailbox import EmailMessage, MailboxAccount
from app.schemas.extraction import EmailExtractionResult
from app.services.matching import (
    TERMINAL_STAGES,
    UNKNOWN_COMPANY,
    find_company,
    is_generic_role,
    next_status,
    roles_compatible,
)
from app.services.milestones import MilestoneFacts, upsert_milestone
from app.services.senders import (
    address_of,
    company_domain_from,
    company_name_from_domain,
    is_bulk_mail,
    is_machine_address,
)
from app.services.sources import infer_source
from app.services.statuses import apply_contact, stage_of

logger = logging.getLogger("relayn.pipeline")

# Events that show a process is alive, used to judge whether a rejection is older than the latest progress
ACTIVE_EVENT_TYPES = {
    "screening_invitation",
    "screening_scheduled",
    "technical_assessment_assigned",
    "technical_assessment_submitted",
    "interview_scheduled",
    "interview_completed",
    "offer_received",
}
CLOSING_EVENT_TYPES = {
    "rejection_received", "position_closed", "offer_declined", "manual_update", "review_resolved",
}

# Tasks that are finished as soon as the owner writes back
_REPLY_TASK = re.compile(r"\b(reply|respond|follow[ -]?up|availability|confirm|share|send|answer)\b", re.IGNORECASE)


class CareerPipelineService:
    """
    Transforms extracted email insights into normalized relational career entities:
    - Normalizes companies and recruiter contacts
    - Matches related emails to the same ongoing Opportunity
    - Advances status monotonically and creates timeline events
    - Creates interview milestones and actionable follow-ups
    - Creates human review proposals when ambiguity is detected
    """

    def __init__(self, llm_provider: LLMProvider | None = None):
        self._llm = llm_provider

    @property
    def llm(self) -> LLMProvider:
        # Created on first use: saving a result that Claude worked out needs no AI provider
        if self._llm is None:
            self._llm = get_llm_provider()
        return self._llm

    async def process_email_message(self, email_message_id: uuid.UUID) -> bool:
        """Processes a single email message from the database."""
        async with async_session_factory() as session:
            email = await session.get(EmailMessage, email_message_id)
            if not email or email.is_processed:
                return False

            sender = email.sender
            recipients = email.recipients
            subject = email.subject
            body = email.body_plain
            sent_at = email.sent_at
            direction = email.direction
            owner_tz = await resolve_owner_timezone(session)

            if direction == "inbound" and is_bulk_mail(sender, subject):
                # Job alerts and newsletters are filed by rule, which saves an AI call for each one
                email.is_processed = True
                email.is_relevant = False
                email.primary_category = "career_automated"
                email.lifecycle_intent = "job_digest"
                email.classification_confidence = 1.0
                await session.commit()
                return True

        # 1. Run structured extraction
        extracted: EmailExtractionResult = await self.llm.extract_email(
            sender=sender,
            recipients=recipients,
            subject=subject,
            body_plain=body,
            direction=direction,
            sent_at=as_utc(sent_at).astimezone(owner_tz),
        )
        return await self.apply_extraction(email_message_id, extracted)

    async def apply_extraction(self, email_message_id: uuid.UUID, extracted: EmailExtractionResult) -> bool:
        """Turn what was read from a stored email into records. The rules are the same whoever read it."""
        async with async_session_factory() as session:
            # Locked, so two readers can never apply the same email twice
            email = await session.get(EmailMessage, email_message_id, with_for_update=True)
            if not email or email.is_processed:
                return False

            sender = email.sender
            recipients = email.recipients
            subject = email.subject
            body = email.body_plain
            sent_at = email.sent_at
            direction = email.direction
            owner_tz = await resolve_owner_timezone(session)
            owner_address = address_of(
                (await session.execute(select(MailboxAccount.email_address).limit(1))).scalar_one_or_none() or ""
            )

            email.is_processed = True
            email.primary_category = extracted.primary_category
            email.lifecycle_intent = extracted.lifecycle_intent
            email.classification_confidence = extracted.confidence
            email.classification_evidence = extracted.evidence_quote
            email.is_relevant = extracted.primary_category in ["career_direct", "career_outreach"]

            if not email.is_relevant:
                await session.commit()
                logger.info(
                    "Email %s categorized as %s (%s); marked non-career.",
                    email_message_id,
                    extracted.primary_category,
                    extracted.lifecycle_intent,
                )
                return True

            # 2. Match or create Company
            counterpart = sender if direction == "inbound" else (recipients[0] if recipients else "")
            company_domain = company_domain_from(f"x@{extracted.company_domain}") if extracted.company_domain else None
            company_domain = company_domain or company_domain_from(counterpart)
            company_name = (extracted.company_name or "").strip()
            if not company_name or company_name == UNKNOWN_COMPANY:
                company_name = company_name_from_domain(company_domain) if company_domain else UNKNOWN_COMPANY
            company = await find_company(session, company_name, company_domain)
            is_known_company = company_name != UNKNOWN_COMPANY

            if not company:
                company = (
                    await session.execute(select(Company).where(func.lower(Company.name) == company_name.lower()))
                ).scalar_one_or_none()
            if not company:
                company = Company(name=company_name, domain=company_domain)
                session.add(company)
                await session.flush()
            elif company_domain and not company.domain and is_known_company:
                company.domain = company_domain

            # 3. Match or create contacts, leaving out the owner and addresses nobody reads
            created_contacts: list[Contact] = []
            for c_data in extracted.contacts:
                contact_address = address_of(c_data.email)
                if not contact_address or contact_address == owner_address or is_machine_address(contact_address):
                    continue
                if any(c.email == contact_address for c in created_contacts):
                    continue
                contact = (
                    await session.execute(select(Contact).where(func.lower(Contact.email) == contact_address))
                ).scalar_one_or_none()

                if not contact:
                    contact = Contact(
                        company_id=company.id,
                        name=c_data.name,
                        email=contact_address,
                        role=c_data.role,
                        linkedin_url=c_data.linkedin_url,
                    )
                    session.add(contact)
                    await session.flush()
                created_contacts.append(contact)

            # 4. Smart Hierarchical Opportunity Resolution:
            # Step A: Match by Gmail Thread ID (Strongest signal: same email chain)
            opportunity = None
            if email.gmail_thread_id:
                thread_stmt = (
                    select(Opportunity)
                    .join(OpportunityEvent, OpportunityEvent.opportunity_id == Opportunity.id)
                    .join(EmailMessage, OpportunityEvent.email_message_id == EmailMessage.id)
                    .where(EmailMessage.gmail_thread_id == email.gmail_thread_id)
                    .limit(1)
                )
                thread_res = await session.execute(thread_stmt)
                opportunity = thread_res.scalar_one_or_none()

            # Step B: Match by Recruiter Contact already linked to an active opportunity at this company
            if not opportunity and created_contacts:
                contact_ids = [c.id for c in created_contacts]
                contact_opp_stmt = (
                    select(Opportunity)
                    .join(OpportunityContact, OpportunityContact.opportunity_id == Opportunity.id)
                    .where(OpportunityContact.contact_id.in_(contact_ids))
                    .where(Opportunity.company_id == company.id)
                    .where(Opportunity.status.notin_(TERMINAL_STAGES))
                    .order_by(Opportunity.updated_at.desc())
                )
                # One recruiter often handles several roles, so the role has to fit too
                known_opps = (await session.execute(contact_opp_stmt)).scalars().unique().all()
                opportunity = next(
                    (o for o in known_opps if roles_compatible(o.role_title, extracted.role_title)), None
                )

            # Steps C to E: match by company and role. A different, specific role at the same company is a
            # separate application, and unknown companies are never matched to each other.
            starts_application = extracted.event_type == "application_submitted"
            if not opportunity and is_known_company:
                company_opps = (
                    await session.execute(
                        select(Opportunity)
                        .where(Opportunity.company_id == company.id)
                        .order_by(Opportunity.updated_at.desc())
                    )
                ).scalars().all()
                active_opps = [o for o in company_opps if o.status not in TERMINAL_STAGES]
                closed_opps = [o for o in company_opps if o.status in TERMINAL_STAGES]

                # Step C: the only active opportunity, when the roles do not contradict each other
                if len(active_opps) == 1 and roles_compatible(active_opps[0].role_title, extracted.role_title):
                    opportunity = active_opps[0]
                # Step D: a specific role title that matches an active opportunity
                if not opportunity and not is_generic_role(extracted.role_title):
                    opportunity = next(
                        (
                            o
                            for o in active_opps
                            if not is_generic_role(o.role_title)
                            and roles_compatible(o.role_title, extracted.role_title)
                        ),
                        None,
                    )
                # Step E: a closed opportunity, unless this email starts a new application after it closed
                if not opportunity and not active_opps:
                    for candidate in closed_opps:
                        if not roles_compatible(candidate.role_title, extracted.role_title):
                            continue
                        closed_at = await self._latest_event_at(session, candidate.id, CLOSING_EVENT_TYPES)
                        if starts_application and closed_at and as_utc(sent_at) > closed_at:
                            continue
                        opportunity = candidate
                        break

            # Step F: Create new Opportunity if no existing candidacy matched
            # Do not create a new opportunity from a routine reply if no thread/company match exists
            if not opportunity and extracted.lifecycle_intent == "candidate_reply":
                await session.commit()
                logger.info("Outbound reply %s had no matching opportunity; skipping creation.", email_message_id)
                return True

            is_new_opportunity = False
            role_title = extracted.role_title or "Software Engineer"
            if not opportunity:
                opportunity = Opportunity(
                    company_id=company.id,
                    role_title=role_title,
                    opportunity_type=extracted.opportunity_type,
                    status=extracted.current_stage or "applied",
                    provenance="inferred",
                    source=infer_source(sender, subject, body, direction, extracted.event_type),
                    salary_text=extracted.salary_text,
                    location=extracted.location,
                )
                session.add(opportunity)
                await session.flush()
                is_new_opportunity = True
            else:
                # If existing opportunity had a generic title and the new email has a specific role, upgrade it
                if (
                    is_generic_role(opportunity.role_title)
                    and extracted.role_title
                    and not is_generic_role(extracted.role_title)
                ):
                    opportunity.role_title = extracted.role_title

                # Date-aware forward-only status progression (see matching.next_status)
                new_status = next_status(
                    stage_of(opportunity),
                    extracted.current_stage,
                    email_at=as_utc(sent_at),
                    closed_at=await self._latest_event_at(session, opportunity.id, CLOSING_EVENT_TYPES),
                    last_active_at=await self._latest_event_at(session, opportunity.id, ACTIVE_EVENT_TYPES),
                )
                if apply_contact(opportunity, new_status, as_utc(sent_at)):
                    opportunity.record_version += 1

                if extracted.salary_text and not opportunity.salary_text:
                    opportunity.salary_text = extracted.salary_text

            # Link contacts to opportunity
            for contact in created_contacts:
                link_stmt = select(OpportunityContact).where(
                    OpportunityContact.opportunity_id == opportunity.id,
                    OpportunityContact.contact_id == contact.id,
                )
                link_res = await session.execute(link_stmt)
                if not link_res.scalar_one_or_none():
                    session.add(
                        OpportunityContact(
                            opportunity_id=opportunity.id,
                            contact_id=contact.id,
                        )
                    )

            # 5. Create Chronological OpportunityEvent
            event = OpportunityEvent(
                opportunity_id=opportunity.id,
                email_message_id=email.id,
                event_type=extracted.event_type or "general_update",
                summary=extracted.event_summary or f"Update from {company.name}",
                occurred_at=sent_at,
                provenance="inferred",
            )
            session.add(event)

            # 6. Create or update milestones, so a reminder or reschedule never adds a duplicate round
            for m_data in extracted.milestones:
                await upsert_milestone(
                    session,
                    opportunity.id,
                    MilestoneFacts(**m_data.model_dump()),
                    known_at=as_utc(sent_at),
                    owner_tz=owner_tz,
                )

            # 7. Keep the task list in step with what happened. Reminders to chase a silent company are not
            # stored here: app/services/nudges.py works them out from the conversation itself.
            await self._update_tasks(session, opportunity, extracted, direction, as_utc(sent_at))

            # 8. Human Review Proposal (if flagged or low confidence or missing role)
            is_routine_reply = extracted.lifecycle_intent == "candidate_reply"
            should_review = (
                extracted.requires_human_review
                or extracted.confidence < 0.80
                or (extracted.role_title is None and is_new_opportunity and not is_routine_reply)
                or not is_known_company
            )
            if should_review:
                proposal_type = (
                    "low_confidence_extraction"
                    if extracted.confidence < 0.80
                    else "ambiguous_role_or_match"
                )
                proposal = ReviewProposal(
                    email_message_id=email.id,
                    opportunity_id=opportunity.id,
                    proposal_type=proposal_type,
                    proposed_changes={
                        "company_name": company_name,
                        "role_title": opportunity.role_title,
                        "stage": extracted.current_stage,
                        "confidence": extracted.confidence,
                        "reason": extracted.review_reason or "Low confidence or missing role title",
                    },
                    status="pending",
                )
                session.add(proposal)

            await session.commit()
            logger.info("Successfully processed email %s into opportunity %s", email.id, opportunity.id)
            return True


    @staticmethod
    async def _latest_event_at(
        session: AsyncSession, opportunity_id: uuid.UUID, event_types: set[str]
    ) -> datetime.datetime | None:
        value = (
            await session.execute(
                select(func.max(OpportunityEvent.occurred_at)).where(
                    OpportunityEvent.opportunity_id == opportunity_id,
                    OpportunityEvent.event_type.in_(event_types),
                )
            )
        ).scalar_one_or_none()
        return as_utc(value) if value else None

    @staticmethod
    async def _update_tasks(
        session: AsyncSession,
        opportunity: Opportunity,
        extracted: EmailExtractionResult,
        direction: str,
        sent_at: datetime.datetime,
    ) -> None:
        """Close tasks that the email settles, then add new ones without repeating an open task."""
        pending = (
            await session.execute(
                select(FollowUpTask).where(
                    FollowUpTask.opportunity_id == opportunity.id,
                    FollowUpTask.status == "pending",
                )
            )
        ).scalars().all()

        if opportunity.status in TERMINAL_STAGES:
            for task in pending:
                task.status = "dismissed"
            return

        if direction == "outbound":
            for task in pending:
                if _REPLY_TASK.search(task.title) and task.due_date >= sent_at.date() - datetime.timedelta(days=30):
                    task.status = "completed"

        open_titles = {task.title.strip().lower() for task in pending if task.status == "pending"}
        for item in extracted.follow_ups:
            if item.title.strip().lower() in open_titles:
                continue
            open_titles.add(item.title.strip().lower())
            session.add(
                FollowUpTask(
                    opportunity_id=opportunity.id,
                    title=item.title[:255],
                    description=item.description,
                    due_date=item.due_date,
                    status="pending",
                )
            )
