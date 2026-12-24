"""
A fictional job search with dates relative to today.

It shows every part of the Today page without anyone's real data. All companies and people are invented,
and all addresses use the reserved .example domain.
"""

import datetime
import itertools

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import resolve_owner_timezone
from app.db.session import async_session_factory
from app.models.auth import InstallationState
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
from app.models.mailbox import EmailMessage, MailboxAccount
from app.models.planner import BriefActionState, CalendarEvent
from app.services.sync import DEMO_MAILBOX_ADDRESS

OWNER = f"Sam Rivera <{DEMO_MAILBOX_ADDRESS}>"

APPLIED_TO = (
    "Aldermoor", "Basalt Works", "Cindergate", "Dovetail Freight", "Emberline", "Foxglove Bio", "Gullwing Labs",
    "Hollowbrook", "Inkwell Legal", "Juniper Trail", "Kestrel Grid", "Lanternfish", "Mosswood", "Nightjar Systems",
    "Oakhaven", "Pebblestack", "Quarrystone", "Riverbend Tax", "Saltmarsh", "Thistledown", "Umberfield",
    "Violet Harbor", "Wrenfield", "Yarrow Health", "Zephyr Rail", "Birchline",
)
WRITTEN_TO = (
    ("Amberloop", "Noor Aziz"), ("Bluegrain", "Theo Marsh"), ("Clearfen", "Lucia Prado"), ("Driftwood AI", "Hana Sato"),
    ("Eastlight", "Marcus Boyd"), ("Fieldnote", "Asha Verma"), ("Glasswing", "Pavel Novak"), ("Highmoor", "Erin Walsh"),
    ("Ironbark", "Femi Ade"), ("Kitewing", "Sofia Lund"), ("Longacre", "Dev Malhotra"), ("Marrowbone", "Julia Stein"),
)


class DemoRefusedError(RuntimeError):
    """The database holds records that demo data must not touch."""


class _Seeder:
    def __init__(self, session: AsyncSession, mailbox: MailboxAccount, now: datetime.datetime, tz: datetime.tzinfo):
        self.session, self.mailbox, self.now, self.tz = session, mailbox, now, tz
        self._ids = itertools.count(1)
        self.created = 0

    def day(self, offset: int) -> datetime.date:
        return self.now.astimezone(self.tz).date() + datetime.timedelta(days=offset)

    def at(self, offset: int, hour: int = 11, minute: int = 0) -> datetime.datetime:
        moment = datetime.datetime.combine(self.day(offset), datetime.time(hour, minute), tzinfo=self.tz)
        # "Today at 15:00" may still be ahead, and an email cannot come from the future
        return moment

    async def opportunity(
        self, company: str, role: str, status: str, source: str, contact: str | None = None, title: str | None = None
    ) -> tuple[Opportunity, Contact | None]:
        slug = "".join(ch for ch in company.lower() if ch.isalnum())
        entity = Company(name=company, domain=f"{slug}.example")
        self.session.add(entity)
        await self.session.flush()
        opportunity = Opportunity(
            company_id=entity.id,
            role_title=role,
            status=status,
            source=source,
            opportunity_type="lead" if source == "recruiter" or status == "lead" else "application",
        )
        self.session.add(opportunity)
        await self.session.flush()
        person = None
        if contact:
            person = Contact(
                company_id=entity.id,
                name=contact,
                email=f"{contact.split()[0].lower()}@{slug}.example",
                role=title or "recruiter",
            )
            self.session.add(person)
            await self.session.flush()
            self.session.add(OpportunityContact(opportunity_id=opportunity.id, contact_id=person.id))
        self.created += 1
        return opportunity, person

    async def email(
        self,
        opportunity: Opportunity,
        when: datetime.datetime,
        event_type: str,
        summary: str,
        subject: str,
        body: str,
        sender: str | None = None,
        to: str | None = None,
        intent: str | None = None,
    ) -> None:
        outbound = sender is None
        number = next(self._ids)
        message = EmailMessage(
            mailbox_id=self.mailbox.id,
            gmail_message_id=f"demo-{number}",
            gmail_thread_id=f"demo-thread-{opportunity.id}",
            direction="outbound" if outbound else "inbound",
            label_ids=["SENT"] if outbound else ["INBOX"],
            sender=sender or OWNER,
            recipients=[to or DEMO_MAILBOX_ADDRESS],
            subject=subject,
            sent_at=when,
            snippet=body[:140],
            body_plain=body,
            is_processed=True,
            is_relevant=True,
            primary_category="career_direct",
            lifecycle_intent=intent,
            classification_confidence=0.95,
            generation=self.mailbox.generation,
        )
        self.session.add(message)
        await self.session.flush()
        self.session.add(
            OpportunityEvent(
                opportunity_id=opportunity.id,
                email_message_id=message.id,
                event_type=event_type,
                summary=summary,
                occurred_at=when,
            )
        )


async def _clear(session: AsyncSession) -> None:
    for model in (
        BriefActionState, CalendarEvent, ReviewProposal, FollowUpTask, Milestone, OpportunityEvent,
        OpportunityContact, Opportunity, Contact, Company, EmailMessage,
    ):
        await session.execute(delete(model))


async def seed_demo_data(replace: bool = False, now: datetime.datetime | None = None) -> int:
    """Insert the demo search. Refuses to run when real mail is connected or stored."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    async with async_session_factory() as session:
        mailbox = (await session.execute(select(MailboxAccount).limit(1))).scalar_one_or_none()
        if mailbox and (mailbox.encrypted_credentials or mailbox.email_address != DEMO_MAILBOX_ADDRESS):
            raise DemoRefusedError(
                "This database belongs to a real Gmail account. Point DATABASE_URL at a separate, empty database."
            )
        existing = (await session.execute(select(func.count(Opportunity.id)))).scalar() or 0
        if existing and not replace:
            raise DemoRefusedError("The database already has opportunities. Use --replace to delete them first.")
        await _clear(session)

        if mailbox is None:
            mailbox = MailboxAccount(email_address=DEMO_MAILBOX_ADDRESS)
            session.add(mailbox)
        mailbox.sync_status = "idle"
        mailbox.last_synced_at = now
        # Past the last bundled sample email, so the worker does not add those to the demo
        mailbox.last_history_id = "999999999"
        await session.flush()

        state = await session.get(InstallationState, 1)
        if state is None:
            state = InstallationState(id=1)
            session.add(state)
        state.is_demo_mode = True
        state.owner_name = "Sam Rivera"
        state.weekly_outreach_goal = state.weekly_outreach_goal or 25
        await session.flush()

        seeder = _Seeder(session, mailbox, now, await resolve_owner_timezone(session))
        await _story(seeder)
        await session.commit()
        return seeder.created


async def _story(s: _Seeder) -> None:
    add = s.session.add

    # Interview today, booked by calendar
    opp, who = await s.opportunity("Northlight Audio", "AI Engineer", "interviewing", "cold_email", "Priya Nair")
    subject = "AI Engineer at Northlight Audio"
    await s.email(opp, s.at(-20), "candidate_outreach_sent", "You wrote to Priya about the AI Engineer role", subject,
                  "Hi Priya, I build retrieval and agent systems and would love to help your team.", to=who.email)
    await s.email(opp, s.at(-18), "screening_invitation", "Priya invited you to an intro call", f"Re: {subject}",
                  "Hi Sam, thanks for writing. Could you share your availability this week?", f"Priya Nair <{who.email}>")
    await s.email(opp, s.at(-17), "candidate_reply_sent", "You shared your availability", f"Re: {subject}",
                  "Any time after 2 PM works for me.", to=who.email)
    add(Milestone(opportunity_id=opp.id, title="Intro call with Priya", milestone_type="interview",
                  round_category="recruiter_screen", round_number=1, scheduled_at=s.at(-12, 15), status="completed",
                  outcome="good", outcome_notes="Asked about RAG evaluation and why I want to work on audio."))
    soon = max(s.at(0, 15), s.now + datetime.timedelta(hours=2)).replace(minute=0, second=0, microsecond=0)
    add(Milestone(opportunity_id=opp.id, title="Round 2: AI fundamentals", milestone_type="interview",
                  round_category="technical_screen", round_number=2, scheduled_at=soon,
                  meeting_url="https://meet.google.com/demo-call-link",
                  prep_notes="Covers RAG, agents and evaluation. Bring one example of a failed experiment."))

    # Take-home due today
    opp, who = await s.opportunity("Fernway", "Forward Deployed Engineer", "assessment", "recruiter", "Tomas Weber")
    await s.email(opp, s.at(-3), "technical_assessment_assigned", "Fernway sent a take-home assignment",
                  "Your take-home assignment", "Please send your repository and a short video by the deadline.",
                  f"Tomas Weber <{who.email}>", intent="technical_assessment")
    add(Milestone(opportunity_id=opp.id, title="Take-home and video", milestone_type="technical_assessment",
                  scheduled_date=s.day(0)))

    # Someone is waiting for an answer
    opp, who = await s.opportunity("Raylane", "Full-Stack Engineer", "screening", "linkedin", "Dana Phillips", "founder")
    await s.email(opp, s.at(-9), "general_update", "Dana sent roles that match your profile", "Roles for you",
                  "That role is on hold, but I found others for you. Let me know if any look interesting and I can "
                  "connect you with those teams.", f"Dana Phillips <{who.email}>", intent="status_update")

    # Interview yesterday, not logged yet
    opp, who = await s.opportunity("Copperfield Labs", "Backend Engineer", "interviewing", "cold_email", "Ines Moreau")
    await s.email(opp, s.at(-6), "interview_scheduled", "Copperfield Labs booked a technical interview",
                  "Technical interview", "You are booked with our backend team.", f"Ines Moreau <{who.email}>",
                  intent="interview_scheduled")
    add(Milestone(opportunity_id=opp.id, title="Technical interview", milestone_type="interview",
                  round_category="technical_screen", round_number=1, scheduled_at=s.at(-1, 16)))

    # Assignment sent, no news
    opp, who = await s.opportunity("Leverstone", "Founding Engineer", "assessment", "cold_email", "Kiran Shah", "founder")
    subject = "Founding Engineer assignment"
    await s.email(opp, s.at(-16), "technical_assessment_assigned", "Leverstone sent an assignment", subject,
                  "Here is the assignment. Good luck!", f"Kiran Shah <{who.email}>", intent="technical_assessment")
    await s.email(opp, s.at(-12), "candidate_reply_sent", "You sent the assignment", f"Re: {subject}",
                  "Here is my submission with a README and tests.", to=who.email)

    # Waiting, nudge due later
    opp, who = await s.opportunity("Bright Harbor", "AI Engineer", "screening", "cold_email", "Omar Haddad")
    await s.email(opp, s.at(-4), "screening_invitation", "Omar offered a call", "Intro call",
                  "Happy to talk. We will send times next week.", f"Omar Haddad <{who.email}>")
    await s.email(opp, s.at(-1, 10), "candidate_reply_sent", "You thanked Omar", "Re: Intro call",
                  "Thank you, that works for me.", to=who.email)

    # Next week
    opp, who = await s.opportunity("Meridian Robotics", "Software Engineer, Platform", "screening", "company_site", "Ada Lindqvist")
    await s.email(opp, s.at(-2), "screening_scheduled", "Meridian Robotics booked a recruiter call",
                  "Your recruiter call", "Looking forward to speaking with you.", f"Ada Lindqvist <{who.email}>",
                  intent="screening_scheduled")
    add(Milestone(opportunity_id=opp.id, title="Recruiter call", milestone_type="interview",
                  round_category="recruiter_screen", round_number=1, scheduled_at=s.at(4, 16),
                  meeting_url="https://zoom.us/j/5550100"))
    add(CalendarEvent(mailbox_id=s.mailbox.id, google_event_id="demo-unlinked", title="Technical screening with Joan",
                      starts_at=s.at(6, 11), ends_at=s.at(6, 11, 30), organizer="joan@tidepool.example"))

    # The wrong contact was ruled out
    opp, who = await s.opportunity("Tidepool Voice", "Backend Engineer", "assessment", "company_site", "Lena Fox")
    await s.email(opp, s.at(-13), "candidate_reply_sent", "You asked about the take-home", "Take-home",
                  "I have submitted the take-home through your link.", to=who.email)
    link = (await s.session.execute(select(OpportunityContact).where(OpportunityContact.contact_id == who.id))).scalar_one()
    link.is_excluded = True

    # Yesterday's activity and the long tail
    for index, name in enumerate(("Alderpoint", "Quillmark", "Sundial Health", "Vantage Loop")):
        opp, who = await s.opportunity(name, "AI Engineer", "lead", "cold_email", ("Maya Lin", "Jon Bell", "Rita Osei", "Paul Kerr")[index])
        await s.email(opp, s.at(-1, 12, index * 5), "candidate_outreach_sent", f"You wrote to {who.name}",
                      f"AI Engineer at {name}", "I build production AI systems and would like to join your team.", to=who.email)
    opp, _ = await s.opportunity("Granite Pay", "Backend Engineer", "rejected", "company_site")
    await s.email(opp, s.at(-1, 9), "rejection_received", "Granite Pay chose other candidates", "Your application",
                  "We have decided to move forward with other candidates.", "no-reply@granitepay.example", intent="rejection_notice")
    for index, name in enumerate(APPLIED_TO):
        opp, _ = await s.opportunity(name, "Software Engineer", "rejected" if index % 3 == 0 else "applied", "company_site")
        await s.email(opp, s.at(-2 - index), "application_submitted", "Application received", "Thank you for applying",
                      "We received your application.", "no-reply@careers.example", intent="application_acknowledgment")
    for index, (name, person) in enumerate(WRITTEN_TO):
        opp, who = await s.opportunity(name, "AI Engineer", "lead", "cold_email", person)
        await s.email(opp, s.at(-8 - index), "candidate_outreach_sent", f"You wrote to {who.name}",
                      "AI Engineer role", "I would love to help your team.", to=who.email)
