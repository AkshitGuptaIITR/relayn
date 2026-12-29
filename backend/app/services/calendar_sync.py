"""Copy career events from Google Calendar and link them to opportunities."""

import datetime
import logging
import re
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.google_oauth import CALENDAR_READONLY_SCOPE, GoogleOAuthService
from app.core.clock import as_utc, resolve_owner_timezone
from app.db.session import async_session_factory
from app.integrations.calendar.google import CalendarGateway, GoogleCalendarGateway, IngestedCalendarEvent
from app.models.career import Company, Contact, Milestone, Opportunity, OpportunityContact, OpportunityEvent
from app.models.mailbox import MailboxAccount
from app.models.planner import CalendarEvent
from app.services.matching import INACTIVE_STAGES, UNKNOWN_COMPANY, next_status, role_words
from app.services.milestones import MilestoneFacts, upsert_milestone
from app.services.senders import address_of, company_domain_from
from app.services.statuses import apply_contact, stage_of
from app.services.sync import describe_google_error

logger = logging.getLogger("relayn.calendar")

PAST_DAYS = 30
FUTURE_DAYS = 60

_CAREER_TITLE = re.compile(
    r"\b(interview|recruiter|hiring|screening|phone screen|intro(ductory)? (call|chat)|initial call|"
    r"hr (round|call|discussion)|technical (round|discussion|screen)|system design|candidate|"
    r"take[- ]home|assessment|round \d|r[1-6])\b",
    re.IGNORECASE,
)
_ROUND_NUMBER = re.compile(r"\b(?:round|r)[\s#-]?([1-9])\b", re.IGNORECASE)
_ROUND_CATEGORIES: tuple[tuple[str, str], ...] = (
    (r"system design|architecture", "system_design"),
    (r"hiring manager|manager round|\bhm\b", "hiring_manager"),
    (r"coding|dsa|algorithm|live code|pair programming", "coding_dsa"),
    (r"take[- ]home review|assignment (review|discussion)", "take_home_review"),
    (r"behaviou?ral|culture|values", "behavioral"),
    (r"onsite|panel|loop", "onsite_loop"),
    (r"recruiter|phone screen|screener|screening call|intro|initial call|\bhr\b", "recruiter_screen"),
    (r"technical|interview", "technical_screen"),
)


def is_career_title(title: str) -> bool:
    return bool(_CAREER_TITLE.search(title))


def infer_round(title: str, description: str = "") -> tuple[str | None, int | None]:
    """Read the round type and number from an event title such as 'R2 Interview - AI Engineer'."""
    number = _ROUND_NUMBER.search(title)
    text = f"{title}\n{description[:400]}"
    category = next(
        (name for pattern, name in _ROUND_CATEGORIES if re.search(pattern, title, re.IGNORECASE)),
        None,
    ) or next((name for pattern, name in _ROUND_CATEGORIES[:-1] if re.search(pattern, text, re.IGNORECASE)), None)
    return category, int(number.group(1)) if number else None


async def match_event(
    session: AsyncSession, event: IngestedCalendarEvent, owner_address: str
) -> Opportunity | None:
    """
    Match by a known contact, then by company domain, then by company name in the title.

    When several applications fit, the role named in the event decides, then an open one, then the latest.
    """
    addresses = {address_of(a) for a in [event.organizer or "", *event.attendees]} - {"", owner_address}

    title_words, description_words = role_words(event.title), role_words(event.description[:1000])

    def names_role(opportunity: Opportunity, words: set[str]) -> int:
        """How many words of the role the event names, or 0 when one is missing. 'Senior AI' beats 'AI'."""
        role = role_words(opportunity.role_title)
        return len(role) if role and role <= words else 0

    def best(candidates: list[Opportunity]) -> Opportunity | None:
        return max(
            candidates,
            key=lambda o: (
                names_role(o, title_words),
                names_role(o, description_words),
                o.status not in INACTIVE_STAGES,
                as_utc(o.updated_at),
            ),
            default=None,
        )

    if addresses:
        linked = (
            await session.execute(
                select(Opportunity)
                .join(OpportunityContact, OpportunityContact.opportunity_id == Opportunity.id)
                .join(Contact, Contact.id == OpportunityContact.contact_id)
                .where(Contact.email.in_(addresses))
            )
        ).scalars().unique().all()
        if linked:
            return best(list(linked))

        domains = {d for d in (company_domain_from(a) for a in addresses) if d}
        if domains:
            by_domain = (
                await session.execute(select(Opportunity).join(Company).where(Company.domain.in_(domains)))
            ).scalars().all()
            if by_domain:
                return best(list(by_domain))

    text = f"{event.title}\n{event.description[:1000]}"
    opportunities = (
        await session.execute(select(Opportunity).options(selectinload(Opportunity.company)))
    ).scalars().all()
    named = [
        o
        for o in opportunities
        if o.company.name != UNKNOWN_COMPANY
        and len(o.company.name) >= 3
        and re.search(rf"(?<!\w){re.escape(o.company.name)}(?!\w)", text, re.IGNORECASE)
    ]
    return best(named)


async def link_event(
    session: AsyncSession, event: CalendarEvent, opportunity: Opportunity, owner_tz: datetime.tzinfo
) -> None:
    """Mirror a calendar event as an interview round of the opportunity and move the stage forward."""
    event.opportunity_id = opportunity.id
    if event.is_all_day:
        return

    # When the owner corrects a link, the round moves with it
    mirrored = (
        await session.execute(select(Milestone).where(Milestone.calendar_event_id == event.google_event_id))
    ).scalars().all()
    for milestone in mirrored:
        if milestone.opportunity_id != opportunity.id:
            milestone.opportunity_id = opportunity.id

    if event.status == "cancelled" or event.response_status == "declined":
        for milestone in mirrored:
            if milestone.status == "pending":
                milestone.status = "cancelled"
        return

    now = datetime.datetime.now(datetime.timezone.utc)
    for milestone in mirrored:
        was_moved = milestone.scheduled_at is None or as_utc(milestone.scheduled_at) != as_utc(event.starts_at)
        if milestone.outcome == "did_not_happen" and was_moved and as_utc(event.starts_at) > now:
            milestone.outcome = None  # Booked again at a new time
        if milestone.status == "cancelled" and milestone.outcome is None:
            milestone.status = "pending"  # Accepted or restored after it was cancelled
    category, number = infer_round(event.title, event.description)
    milestone, created = await upsert_milestone(
        session,
        opportunity.id,
        MilestoneFacts(
            title=event.title,
            milestone_type="interview",
            round_category=category,
            round_number=number,
            meeting_url=event.meeting_url,
            scheduled_at=event.starts_at,
            calendar_event_id=event.google_event_id,
        ),
        known_at=now,
        owner_tz=owner_tz,
    )
    if milestone.status == "completed" and milestone.outcome is None and as_utc(event.starts_at) > now:
        milestone.status = "pending"

    if created:
        stage = "screening" if category == "recruiter_screen" else "interviewing"
        # The sync may see an event long after it was booked, so it is dated no later than the meeting
        noted_at = min(now, as_utc(event.starts_at))
        session.add(
            OpportunityEvent(
                opportunity_id=opportunity.id,
                event_type="screening_scheduled" if stage == "screening" else "interview_scheduled",
                summary=f"On your calendar: {event.title}",
                occurred_at=noted_at,
                provenance="calendar",
            )
        )
        reached = next_status(
            stage_of(opportunity), stage, email_at=noted_at, closed_at=None, last_active_at=None
        )
        apply_contact(opportunity, reached, as_utc(event.starts_at), now)


class CalendarSyncService:
    """Keeps a small window of career events up to date. Personal events are never stored."""

    def __init__(self, gateway: CalendarGateway | None = None):
        self._custom_gateway = gateway

    async def sync_calendar(self) -> int:
        async with async_session_factory() as session:
            mailbox = (await session.execute(select(MailboxAccount).limit(1))).scalar_one_or_none()
            if mailbox is None:
                return 0
            owner_tz = await resolve_owner_timezone(session)
            gateway = self._custom_gateway
            if gateway is None:
                if not mailbox.encrypted_credentials or CALENDAR_READONLY_SCOPE not in (mailbox.scopes or []):
                    return 0
                gateway = GoogleCalendarGateway(
                    mailbox.encrypted_credentials, GoogleOAuthService(session), owner_tz
                )
            mailbox_id, generation = mailbox.id, mailbox.generation
            owner_address = address_of(mailbox.email_address)

        now = datetime.datetime.now(datetime.timezone.utc)
        try:
            events = await gateway.fetch_events(
                now - datetime.timedelta(days=PAST_DAYS), now + datetime.timedelta(days=FUTURE_DAYS)
            )
        except Exception as e:
            logger.exception("Calendar sync failed: %s", e)
            async with async_session_factory() as session:
                stored = await session.get(MailboxAccount, mailbox_id)
                if stored:
                    stored.calendar_error = describe_google_error(e)
                await session.commit()
            raise

        async with async_session_factory() as session:
            stored = await session.get(MailboxAccount, mailbox_id)
            if stored is None or stored.generation != generation:
                logger.info("Mailbox generation changed during calendar sync; discarding the result.")
                return 0
            saved = 0
            for incoming in events:
                if await self._store(session, incoming, mailbox_id, generation, owner_address, owner_tz):
                    saved += 1
            stored.calendar_synced_at = now
            stored.calendar_error = None
            await session.commit()
        logger.info("Calendar sync finished: %d career events.", saved)
        return saved

    async def _store(
        self,
        session: AsyncSession,
        incoming: IngestedCalendarEvent,
        mailbox_id: uuid.UUID,
        generation: int,
        owner_address: str,
        owner_tz: datetime.tzinfo,
    ) -> bool:
        event = (
            await session.execute(
                select(CalendarEvent).where(CalendarEvent.google_event_id == incoming.google_event_id)
            )
        ).scalar_one_or_none()
        if incoming.status == "cancelled":
            # Keep what is stored, because a deleted event no longer carries its title or times
            if event is None:
                return False
            event.status = "cancelled"
            event.generation = generation
            await session.flush()
            opportunity = await session.get(Opportunity, event.opportunity_id) if event.opportunity_id else None
            if opportunity is not None:
                await link_event(session, event, opportunity, owner_tz)
            return True

        # An existing link is kept: the owner may have set it by hand
        opportunity = (
            await session.get(Opportunity, event.opportunity_id)
            if event and event.opportunity_id
            else await match_event(session, incoming, owner_address)
        )
        if event is None:
            if opportunity is None and not is_career_title(incoming.title):
                return False
            event = CalendarEvent(mailbox_id=mailbox_id, google_event_id=incoming.google_event_id)
            session.add(event)

        event.generation = generation
        event.title = incoming.title
        event.description = incoming.description
        event.starts_at = incoming.starts_at
        event.ends_at = incoming.ends_at
        event.is_all_day = incoming.is_all_day
        event.status = incoming.status
        event.response_status = incoming.response_status
        event.organizer = incoming.organizer
        event.attendees = incoming.attendees
        event.meeting_url = (incoming.meeting_url or "")[:512] or None
        event.html_link = (incoming.html_link or "")[:1024] or None
        await session.flush()
        if opportunity is not None:
            await link_event(session, event, opportunity, owner_tz)
        return True
