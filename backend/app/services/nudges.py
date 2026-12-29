"""
Follow-up engine: for every open opportunity, work out whose turn it is and when to write next.

`assess` is a pure function over a `Situation`, so every rule can be tested without a database.
`load_nudges` builds the situations from stored emails, events and interview rounds.

The rules, in order:
1. An upcoming interview pauses follow-ups until a few days after it.
2. A person asked you something and you have not answered: reply now.
3. An interview just happened: send a thank-you, and later ask for news.
4. You wrote last: follow up after some working days, at most a few times, then let it go.
5. Only machines have written: there is nobody to nudge.
"""

import datetime
import re
import uuid
from collections import defaultdict
from dataclasses import dataclass, field
from typing import Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.clock import as_utc, next_weekday
from app.models.career import Milestone, Opportunity, OpportunityContact, OpportunityEvent
from app.models.mailbox import EmailMessage, MailboxAccount
from app.services.matching import INACTIVE_STAGES, TERMINAL_STAGES
from app.services.senders import address_of, is_bulk_mail, is_machine_address, is_person_sender, name_of

NudgeKind = Literal["reply", "thank_you", "follow_up", "last_follow_up"]
NudgeState = Literal["now", "later", "needs_contact", "quiet"]

WARM_WAIT_WORKDAYS = 5
COLD_WAIT_WORKDAYS = (5, 7)
MAX_FOLLOW_UPS = 2
AFTER_INTERVIEW_DAYS = 3
THANK_YOU_WINDOW_DAYS = 2
REPLY_WINDOW_DAYS = 30
# A follow-up that is this late would only confuse the reader
COLD_EXPIRY_DAYS = 21
WARM_EXPIRY_DAYS = 45

# Events without an email, which the owner entered by hand
OUTBOUND_EVENTS = {
    "candidate_outreach_sent", "follow_up_sent", "contact_logged_out", "technical_assessment_submitted",
}
INBOUND_EVENTS = {"recruiter_outreach", "contact_logged_in"}
_NO_REPLY_NEEDED = {
    "rejection_notice",
    "application_acknowledgment",
    "interview_survey",
    "job_digest",
    "referral_update",
    "irrelevant_noise",
}
_ASKS_SOMETHING = re.compile(
    r"\?|\b(let me know|let us know|please (share|send|confirm|reply|respond|provide|book|pick|choose|schedule|fill)|"
    r"kindly|looking forward to (hearing|your)|share your|your availability|works? for you|are you (available|open|interested))",
    re.IGNORECASE,
)
_URL = re.compile(r"\b(?:https?://|www\.)\S+", re.IGNORECASE)
_VIA_LINKEDIN = re.compile(r"\s+(via|on|through) LinkedIn$", re.IGNORECASE)
_QUOTED = re.compile(
    r"(^>.*$|^On .{5,120}wrote:.*|^-{2,}\s*(Original|Forwarded) message.*|^From:\s.+)", re.IGNORECASE | re.MULTILINE
)


@dataclass
class Message:
    at: datetime.datetime
    direction: Literal["inbound", "outbound"]
    is_person: bool = True
    counterpart: str = ""  # sender when inbound, first recipient when outbound
    subject: str = ""
    text: str = ""
    intent: str | None = None
    thread_id: str | None = None


@dataclass
class ContactRef:
    name: str
    email: str  # empty when the person can only be answered in the thread
    id: uuid.UUID | None = None
    is_excluded: bool = False


@dataclass
class Interview:
    at: datetime.datetime
    title: str
    happened: bool = True


@dataclass
class Situation:
    status: str
    messages: list[Message] = field(default_factory=list)
    contacts: list[ContactRef] = field(default_factory=list)
    interviews: list[Interview] = field(default_factory=list)
    snoozed_until: datetime.date | None = None
    has_open_assignment: bool = False


@dataclass
class Nudge:
    state: NudgeState
    kind: NudgeKind
    due_on: datetime.date
    reason: str
    priority: int
    last_contact_at: datetime.datetime | None = None
    follow_ups_sent: int = 0
    contact: ContactRef | None = None
    thread_id: str | None = None
    subject: str = ""
    interview_title: str | None = None
    interview_at: datetime.datetime | None = None
    is_cold: bool = False
    # Filled in by load_nudges
    opportunity_id: uuid.UUID | None = None
    company_name: str = ""
    role_title: str = ""
    status: str = ""
    source: str | None = None


def add_workdays(day: datetime.date, count: int) -> datetime.date:
    while count > 0:
        day += datetime.timedelta(days=1)
        if day.weekday() < 5:
            count -= 1
    return next_weekday(day)


def without_quotes(text: str) -> str:
    """Keep only what the sender wrote, not the thread quoted below it."""
    match = _QUOTED.search(text)
    return text[: match.start()] if match else text


def asks_something(message: Message) -> bool:
    if message.intent in _NO_REPLY_NEEDED:
        return False
    # A link such as zoom.us/j/1?pwd=x contains a question mark, but asks nothing
    text = _URL.sub(" ", without_quotes(message.text))
    return bool(_ASKS_SOMETHING.search(text[:2000]))


def format_day(day: datetime.date) -> str:
    return f"{day.day} {day:%b}"


def _days(count: int) -> str:
    return "today" if count == 0 else "1 day ago" if count == 1 else f"{count} days ago"


def _pick_contact(situation: Situation, messages: list[Message]) -> tuple[ContactRef | None, bool]:
    """Return the person to write to, and whether everyone we know was marked as the wrong person."""
    by_email = {c.email.lower(): c for c in situation.contacts}
    skipped_excluded = False
    # The last person who wrote is the best choice, then the last person written to, then any known contact
    ordered = [m.counterpart for m in reversed(messages) if m.direction == "inbound" and m.is_person]
    ordered += [m.counterpart for m in reversed(messages) if m.direction == "outbound"]
    ordered += [c.email for c in situation.contacts]
    for raw in ordered:
        address = address_of(raw)
        if not address or is_machine_address(address):
            continue
        known = by_email.get(address)
        if known and known.is_excluded:
            skipped_excluded = True
            continue
        if known:
            return known, False
        return ContactRef(name=name_of(raw) or address.split("@")[0].replace(".", " ").title(), email=address), False
    if not skipped_excluded:
        # LinkedIn hides the address, but the person can be answered in the thread
        for message in reversed(messages):
            if message.direction == "inbound" and message.is_person and name_of(message.counterpart):
                return ContactRef(name=_VIA_LINKEDIN.sub("", name_of(message.counterpart)), email=""), False
    return None, skipped_excluded


def assess(situation: Situation, now: datetime.datetime, tz: datetime.tzinfo) -> Nudge | None:
    """Apply the follow-up rules. Returns None when there is nothing to write."""
    if situation.status in INACTIVE_STAGES:
        return None
    today = now.astimezone(tz).date()

    def local_day(moment: datetime.datetime) -> datetime.date:
        return as_utc(moment).astimezone(tz).date()

    messages = sorted((m for m in situation.messages if as_utc(m.at) <= now), key=lambda m: as_utc(m.at))
    people = [m for m in messages if m.direction == "outbound" or m.is_person]
    past = sorted((i for i in situation.interviews if i.happened and as_utc(i.at) <= now), key=lambda i: as_utc(i.at))
    upcoming = sorted((i for i in situation.interviews if as_utc(i.at) > now), key=lambda i: as_utc(i.at))
    if not people and not past and not upcoming:
        return None

    last_in = next((m for m in reversed(people) if m.direction == "inbound"), None)
    last_out = next((m for m in reversed(people) if m.direction == "outbound"), None)
    last = people[-1] if people else None
    contact, everyone_excluded = _pick_contact(situation, people)
    thread = next((m for m in reversed(people) if m.thread_id), None)
    is_cold = last_in is None and not past and not upcoming
    stage_bonus = {"offer": 25, "interviewing": 15, "assessment": 10, "screening": 10}.get(situation.status, 0)

    def build(kind: NudgeKind, due_on: datetime.date, reason: str, priority: int, **extra) -> Nudge:
        if situation.snoozed_until and situation.snoozed_until > due_on:
            due_on = situation.snoozed_until
        state: NudgeState = "now" if due_on <= today else "later"
        if everyone_excluded:
            state = "needs_contact"
        return Nudge(
            state=state,
            kind=kind,
            due_on=due_on,
            reason=reason,
            priority=priority + stage_bonus,
            last_contact_at=last.at if last else None,
            contact=contact,
            thread_id=thread.thread_id if thread else None,
            subject=thread.subject if thread else "",
            is_cold=is_cold,
            **extra,
        )

    # The answer to an assignment is the assignment, which has its own place on the list
    if situation.has_open_assignment and last_in and last is last_in and last_in.intent == "technical_assessment":
        return None

    # 2. They asked something and nobody has answered. This stands even with an interview ahead.
    if last_in and (last_out is None or as_utc(last_in.at) > as_utc(last_out.at)) and asks_something(last_in):
        waited = (today - local_day(last_in.at)).days
        answered_by_meeting = any(as_utc(i.at) > as_utc(last_in.at) for i in situation.interviews)
        if waited <= REPLY_WINDOW_DAYS and not answered_by_meeting:
            who = contact.name if contact else "They"
            return build("reply", today, f"{who} wrote {_days(waited)} and is waiting for your answer.", 70)

    # 1. An interview is coming up
    if upcoming:
        nxt = upcoming[0]
        day = local_day(nxt.at)
        due = next_weekday(day + datetime.timedelta(days=AFTER_INTERVIEW_DAYS))
        return build(
            "follow_up",
            due,
            f"{nxt.title} is on {format_day(day)}. Follow up if you hear nothing after it.",
            40,
            interview_title=nxt.title,
            interview_at=nxt.at,
        )

    # 3. An interview happened and you have not written since
    if past:
        latest = past[-1]
        wrote_after = last is not None and as_utc(last.at) > as_utc(latest.at)
        if not wrote_after:
            day = local_day(latest.at)
            since = (today - day).days
            extra = {"interview_title": latest.title, "interview_at": latest.at}
            if since <= THANK_YOU_WINDOW_DAYS:
                return build("thank_you", today, f"{latest.title} was {_days(since)}. Send a short thank-you.", 60, **extra)
            if since > WARM_EXPIRY_DAYS:
                return None
            due = add_workdays(day, WARM_WAIT_WORKDAYS)
            return build("follow_up", due, f"{latest.title} was {_days(since)} and you have no news yet.", 50, **extra)

    if last is None:
        return None

    # 4. Waiting for them. Several messages on one day count as one attempt.
    since_reply = [
        m for m in people if m.direction == "outbound" and (last_in is None or as_utc(m.at) > as_utc(last_in.at))
    ]
    attempt_days = sorted({local_day(m.at) for m in since_reply})
    follow_ups_sent = max(0, len(attempt_days) - 1)
    last_day = local_day(last.at)
    silent = (today - last_day).days

    if last.direction == "inbound":
        # They wrote last but asked nothing, for example "we will get back to you"
        due = add_workdays(last_day, WARM_WAIT_WORKDAYS)
        if silent > WARM_EXPIRY_DAYS:
            return None
        return build("follow_up", due, f"Their last message was {_days(silent)}. No news since.", 45)

    if follow_ups_sent >= MAX_FOLLOW_UPS:
        quiet = build(
            "last_follow_up",
            today,
            f"You wrote on {len(attempt_days)} days without an answer. Put your time elsewhere.",
            0,
            follow_ups_sent=follow_ups_sent,
        )
        quiet.state = "quiet"
        return quiet

    wait = COLD_WAIT_WORKDAYS[min(follow_ups_sent, 1)] if is_cold else WARM_WAIT_WORKDAYS
    due = add_workdays(last_day, wait)
    expiry = COLD_EXPIRY_DAYS if is_cold else WARM_EXPIRY_DAYS
    if (today - due).days > expiry:
        return None
    is_last = follow_ups_sent + 1 >= MAX_FOLLOW_UPS
    reason = f"You wrote {_days(silent)} and got no answer."
    if is_last:
        reason += " Make this the last one."
    return build(
        "last_follow_up" if is_last else "follow_up",
        due,
        reason,
        15 if is_cold else 45,
        follow_ups_sent=follow_ups_sent,
    )


async def load_situations(
    session: AsyncSession, opportunity_ids: list[uuid.UUID] | None = None
) -> list[tuple[Opportunity, Situation]]:
    """Collect the conversation, contacts and rounds of every opportunity that nobody ended."""
    stmt = (
        select(Opportunity)
        .options(
            selectinload(Opportunity.company),
            selectinload(Opportunity.milestones),
            selectinload(Opportunity.contacts).selectinload(OpportunityContact.contact),
        )
        .where(Opportunity.status.notin_(TERMINAL_STAGES))
    )
    if opportunity_ids is not None:
        stmt = stmt.where(Opportunity.id.in_(opportunity_ids))
    opportunities = (await session.execute(stmt)).scalars().all()
    if not opportunities:
        return []
    ids = [o.id for o in opportunities]
    owner = address_of(
        (await session.execute(select(MailboxAccount.email_address).limit(1))).scalar_one_or_none() or ""
    )

    threads: dict[str, set[uuid.UUID]] = defaultdict(set)
    logged: dict[uuid.UUID, list[Message]] = defaultdict(list)
    rows = await session.execute(
        select(
            OpportunityEvent.opportunity_id,
            OpportunityEvent.event_type,
            OpportunityEvent.occurred_at,
            OpportunityEvent.summary,
            EmailMessage.gmail_thread_id,
        )
        .outerjoin(EmailMessage, EmailMessage.id == OpportunityEvent.email_message_id)
        .where(OpportunityEvent.opportunity_id.in_(ids))
    )
    for opportunity_id, event_type, occurred_at, summary, thread_id in rows:
        if thread_id:
            threads[thread_id].add(opportunity_id)
        elif event_type in OUTBOUND_EVENTS:
            logged[opportunity_id].append(Message(at=occurred_at, direction="outbound", text=summary))
        elif event_type in INBOUND_EVENTS:
            logged[opportunity_id].append(Message(at=occurred_at, direction="inbound", text=summary))

    conversation: dict[uuid.UUID, list[Message]] = defaultdict(list)
    if threads:
        # The whole thread counts, including short replies that were not classified as career mail
        emails = await session.execute(
            select(
                EmailMessage.gmail_thread_id,
                EmailMessage.direction,
                EmailMessage.sender,
                EmailMessage.recipients,
                EmailMessage.subject,
                EmailMessage.sent_at,
                EmailMessage.lifecycle_intent,
                func.substr(EmailMessage.body_plain, 1, 4000),
            ).where(EmailMessage.gmail_thread_id.in_(threads.keys()))
        )
        for thread_id, direction, sender, recipients, subject, sent_at, intent, body in emails:
            if direction == "inbound" and address_of(sender) == owner:
                direction = "outbound"
            outbound = direction == "outbound"
            message = Message(
                at=sent_at,
                direction="outbound" if outbound else "inbound",
                is_person=outbound or (is_person_sender(sender) and not is_bulk_mail(sender, subject)),
                counterpart=(recipients[0] if recipients else "") if outbound else sender,
                subject=subject,
                text=body or "",
                intent=intent,
                thread_id=thread_id,
            )
            for opportunity_id in threads[thread_id]:
                conversation[opportunity_id].append(message)

    result: list[tuple[Opportunity, Situation]] = []
    for opportunity in opportunities:
        situation = Situation(
            status=opportunity.status,
            messages=conversation[opportunity.id] + logged[opportunity.id],
            contacts=[
                ContactRef(link.contact.name, link.contact.email, link.contact.id, link.is_excluded)
                for link in opportunity.contacts
                if link.contact
            ],
            interviews=[
                Interview(at, m.title, m.outcome != "did_not_happen")
                for m in opportunity.milestones
                if (at := _interview_time(m)) is not None
            ],
            snoozed_until=opportunity.snoozed_until,
            has_open_assignment=any(
                m.milestone_type == "technical_assessment" and m.status == "pending" for m in opportunity.milestones
            ),
        )
        result.append((opportunity, situation))
    return result


def _interview_time(milestone: Milestone) -> datetime.datetime | None:
    """When the interview is. A day without a time counts as noon, so it still pauses follow-ups."""
    if milestone.milestone_type != "interview" or milestone.status not in ("pending", "completed"):
        return None
    if milestone.scheduled_at:
        return as_utc(milestone.scheduled_at)
    if milestone.scheduled_date:
        return datetime.datetime.combine(milestone.scheduled_date, datetime.time(12), tzinfo=datetime.timezone.utc)
    return None


async def load_nudges(
    session: AsyncSession,
    now: datetime.datetime,
    tz: datetime.tzinfo,
    opportunity_ids: list[uuid.UUID] | None = None,
) -> list[Nudge]:
    """Assess every open opportunity, most important first."""
    nudges: list[Nudge] = []
    for opportunity, situation in await load_situations(session, opportunity_ids):
        if opportunity.nudges_muted:
            continue
        nudge = assess(situation, now, tz)
        if nudge is None:
            continue
        nudge.opportunity_id = opportunity.id
        nudge.company_name = opportunity.company.name
        nudge.role_title = opportunity.role_title
        nudge.status = opportunity.status
        nudge.source = opportunity.source
        nudges.append(nudge)
    nudges.sort(key=lambda n: (-n.priority, n.due_on, n.company_name.lower()))
    return nudges
