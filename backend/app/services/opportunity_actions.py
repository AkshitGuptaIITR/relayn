"""Changes the owner makes by hand: add, merge, log contact, record outcomes."""

import datetime
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import as_utc
from app.models.career import (
    Company,
    Contact,
    FollowUpTask,
    Milestone,
    Opportunity,
    OpportunityContact,
    OpportunityEvent,
    ReviewProposal,
)
from app.models.planner import BriefActionState, CalendarEvent
from app.schemas.planner import CreateMilestoneRequest, CreateOpportunityRequest, LogContactRequest
from app.services.matching import STAGE_RANK, TERMINAL_STAGES, find_company, is_generic_role
from app.services.senders import company_domain_from
from app.services.statuses import NO_REPLY, apply_contact, set_status, stage_of

CHANNEL_LABELS = {
    "linkedin": "on LinkedIn",
    "whatsapp": "on WhatsApp",
    "phone": "by phone",
    "email": "by email",
    "in_person": "in person",
    "other": "",
}
OUTCOME_LABELS = {
    "good": "went well",
    "mixed": "was mixed",
    "poor": "went badly",
    "did_not_happen": "did not happen",
    "submitted": "was submitted",
}


def moment_for(day: datetime.date | None, tz: datetime.tzinfo) -> datetime.datetime:
    """Noon on a chosen past day, or the current time for today."""
    now = datetime.datetime.now(tz)
    if day is None or day >= now.date():
        return now
    return datetime.datetime.combine(day, datetime.time(12), tzinfo=tz)


def add_event(
    session: AsyncSession, opportunity_id: uuid.UUID, event_type: str, summary: str, at: datetime.datetime
) -> OpportunityEvent:
    event = OpportunityEvent(
        opportunity_id=opportunity_id,
        event_type=event_type,
        summary=summary,
        occurred_at=at,
        provenance="manual",
    )
    session.add(event)
    return event


async def create_opportunity(
    session: AsyncSession, payload: CreateOpportunityRequest, tz: datetime.tzinfo
) -> Opportunity:
    """Add an opportunity that has no email yet, such as a LinkedIn conversation."""
    name = payload.company_name.strip()
    domain = company_domain_from(payload.contact_email) if payload.contact_email else None
    company = await find_company(session, name, domain)
    if company is None:
        company = Company(name=name, domain=domain)
        session.add(company)
        await session.flush()

    opportunity = Opportunity(
        company_id=company.id,
        role_title=payload.role_title.strip(),
        opportunity_type="lead" if payload.status == "lead" or payload.source == "recruiter" else "application",
        status=payload.status,
        provenance="manual",
        source=payload.source,
        location=(payload.location or "").strip() or None,
        notes=(payload.notes or "").strip() or None,
    )
    session.add(opportunity)
    await session.flush()

    if payload.contact_email:
        await add_contact(session, opportunity, payload.contact_name or "", payload.contact_email)

    started_at = moment_for(payload.happened_on, tz)
    event_type = {
        "cold_email": "candidate_outreach_sent",
        "recruiter": "recruiter_outreach",
    }.get(payload.source, "application_submitted" if payload.status != "lead" else "contact_logged_out")
    add_event(
        session,
        opportunity.id,
        event_type,
        f"Added by hand: {opportunity.role_title} at {company.name}",
        started_at,
    )
    if event_type == "application_submitted" and payload.contact_email and payload.source in ("linkedin", "referral"):
        # It started by talking to this person, so a follow-up is due like after any other message
        who = (payload.contact_name or "").strip() or payload.contact_email.strip()
        add_event(session, opportunity.id, "contact_logged_out", f"You wrote to {who}", started_at)
    await session.flush()
    return opportunity


async def add_contact(
    session: AsyncSession, opportunity: Opportunity, name: str, email: str, role: str | None = None
) -> Contact:
    """Link a person to an opportunity, reusing the contact when the address is known."""
    email = email.strip().lower()
    contact = (await session.execute(select(Contact).where(func.lower(Contact.email) == email))).scalar_one_or_none()
    if contact is None:
        contact = Contact(
            company_id=opportunity.company_id,
            name=name.strip() or email.split("@")[0].replace(".", " ").title(),
            email=email,
            role=(role or "").strip() or None,
        )
        session.add(contact)
        await session.flush()
    link = await session.get(OpportunityContact, (opportunity.id, contact.id))
    if link is None:
        session.add(OpportunityContact(opportunity_id=opportunity.id, contact_id=contact.id))
    else:
        link.is_excluded = False
    await session.flush()
    return contact


async def merge_opportunities(session: AsyncSession, target: Opportunity, duplicate: Opportunity) -> None:
    """Move everything from the duplicate into the target, then delete the duplicate."""
    for model in (OpportunityEvent, Milestone, FollowUpTask, ReviewProposal, CalendarEvent):
        await session.execute(
            update(model).where(model.opportunity_id == duplicate.id).values(opportunity_id=target.id)
        )

    kept = {
        link.contact_id
        for link in (
            await session.execute(select(OpportunityContact).where(OpportunityContact.opportunity_id == target.id))
        ).scalars()
    }
    links = (
        await session.execute(select(OpportunityContact).where(OpportunityContact.opportunity_id == duplicate.id))
    ).scalars().all()
    for link in links:
        if link.contact_id not in kept:
            session.add(
                OpportunityContact(
                    opportunity_id=target.id, contact_id=link.contact_id, is_excluded=link.is_excluded
                )
            )
        await session.delete(link)

    if is_generic_role(target.role_title) and not is_generic_role(duplicate.role_title):
        target.role_title = duplicate.role_title
    # An open stage wins over a closed one, because the duplicate may only hold an old rejection
    stage, other = stage_of(target), stage_of(duplicate)
    went_quiet = NO_REPLY in (target.status, duplicate.status) and all(
        o.status == NO_REPLY or o.status in TERMINAL_STAGES for o in (target, duplicate)
    )
    if other not in TERMINAL_STAGES and (stage in TERMINAL_STAGES or STAGE_RANK[other] > STAGE_RANK[stage]):
        stage = other
    set_status(target, stage)
    if went_quiet:
        set_status(target, NO_REPLY)
    target.salary_text = target.salary_text or duplicate.salary_text
    target.location = target.location or duplicate.location
    target.source = target.source if target.source not in (None, "other") else duplicate.source
    if duplicate.notes:
        target.notes = f"{target.notes}\n\n{duplicate.notes}" if target.notes else duplicate.notes
    target.provenance = "manual"
    target.record_version += 1
    # Not "manual_update": that type also marks when a stage was closed by hand
    add_event(
        session,
        target.id,
        "records_merged",
        f"Merged with a duplicate record: {duplicate.role_title}",
        datetime.datetime.now(datetime.timezone.utc),
    )
    await session.flush()
    # The rows were moved with bulk updates, so forget the loaded collections before the cascade runs
    session.expire(duplicate)
    await session.refresh(duplicate, ["events", "milestones", "follow_ups", "contacts"])
    await session.delete(duplicate)
    await session.flush()


async def log_contact(
    session: AsyncSession, opportunity: Opportunity, payload: LogContactRequest, tz: datetime.tzinfo
) -> None:
    """Record contact that Relayn cannot see, so follow-up timing stays right."""
    where = CHANNEL_LABELS[payload.channel]
    lead = "You wrote" if payload.direction == "out" else "They wrote"
    if payload.channel in ("phone", "in_person"):
        lead = "You talked"
    summary = " ".join(part for part in (lead, where) if part)
    if payload.note and payload.note.strip():
        summary += f": {payload.note.strip()}"
    at = moment_for(payload.happened_on, tz)
    add_event(
        session,
        opportunity.id,
        "contact_logged_out" if payload.direction == "out" else "contact_logged_in",
        summary,
        at,
    )
    apply_contact(opportunity, stage_of(opportunity), at)
    if payload.direction == "out":
        opportunity.snoozed_until = None
    await session.flush()


async def add_milestone(
    session: AsyncSession, opportunity: Opportunity, payload: CreateMilestoneRequest
) -> Milestone:
    milestone = Milestone(
        opportunity_id=opportunity.id,
        title=payload.title.strip(),
        milestone_type=payload.milestone_type,
        round_category=payload.round_category,
        scheduled_at=as_utc(payload.scheduled_at) if payload.scheduled_at else None,
        scheduled_date=None if payload.scheduled_at else payload.scheduled_date,
        meeting_url=payload.meeting_url,
        status="pending",
    )
    session.add(milestone)
    if milestone.scheduled_at or milestone.scheduled_date:
        # A dated round shows the process is alive
        day = milestone.scheduled_date or milestone.scheduled_at.date()
        at = milestone.scheduled_at or datetime.datetime.combine(day, datetime.time(12), tzinfo=datetime.timezone.utc)
        apply_contact(opportunity, stage_of(opportunity), at)
    await session.flush()
    return milestone


async def record_outcome(
    session: AsyncSession, milestone: Milestone, outcome: str, notes: str | None
) -> None:
    """Close an interview or deadline and keep the owner's notes about it."""
    now = datetime.datetime.now(datetime.timezone.utc)
    is_new = milestone.outcome is None
    milestone.outcome = outcome
    if notes is not None:
        milestone.outcome_notes = notes.strip() or None
    milestone.status = "cancelled" if outcome == "did_not_happen" else "completed"
    if is_new:
        if milestone.milestone_type == "technical_assessment" and outcome != "did_not_happen":
            event_type = "technical_assessment_submitted"
            occurred_at = now
        elif milestone.milestone_type == "interview" and outcome != "did_not_happen":
            event_type = "interview_completed"
            occurred_at = min(now, as_utc(milestone.scheduled_at)) if milestone.scheduled_at else now
        else:
            event_type, occurred_at = "milestone_closed", now
        add_event(
            session, milestone.opportunity_id, event_type, f"{milestone.title} {OUTCOME_LABELS[outcome]}", occurred_at
        )
        # Shown under "Done today", from where it can be taken back
        prefix = "log" if milestone.milestone_type == "interview" else "deadline"
        key = f"{prefix}:{milestone.id}"
        state = await session.get(BriefActionState, key)
        if state is None:
            state = BriefActionState(key=key, title=milestone.title)
            session.add(state)
        state.status, state.snoozed_until, state.updated_at = "done", None, now
    await session.flush()


async def reopen_milestone(session: AsyncSession, milestone: Milestone) -> None:
    """Undo `record_outcome`. The notes stay, because the owner wrote them."""
    milestone.outcome = None
    milestone.status = "pending"
    event = (
        await session.execute(
            select(OpportunityEvent)
            .where(
                OpportunityEvent.opportunity_id == milestone.opportunity_id,
                OpportunityEvent.provenance == "manual",
                OpportunityEvent.event_type.in_(
                    ("technical_assessment_submitted", "interview_completed", "milestone_closed")
                ),
                OpportunityEvent.summary.startswith(milestone.title, autoescape=True),
            )
            .order_by(OpportunityEvent.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if event:
        await session.delete(event)
    await session.flush()
