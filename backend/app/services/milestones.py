"""Create or update interview rounds and deadlines without duplicating them."""

import datetime
import uuid
from dataclasses import dataclass

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import as_utc
from app.models.career import Milestone

SAME_TIME_TOLERANCE = datetime.timedelta(minutes=15)


@dataclass
class MilestoneFacts:
    """What an email or a calendar event says about one round or deadline."""

    title: str
    milestone_type: str
    round_category: str | None = None
    round_number: int | None = None
    meeting_url: str | None = None
    prep_notes: str | None = None
    scheduled_at: datetime.datetime | None = None
    scheduled_date: datetime.date | None = None
    is_time_uncertain: bool = False
    calendar_event_id: str | None = None


def _day(at: datetime.datetime | None, on: datetime.date | None, tz: datetime.tzinfo) -> datetime.date | None:
    return as_utc(at).astimezone(tz).date() if at else on


def _is_same_time(existing: Milestone, facts: MilestoneFacts) -> bool:
    return bool(
        existing.scheduled_at
        and facts.scheduled_at
        and abs(as_utc(existing.scheduled_at) - as_utc(facts.scheduled_at)) <= SAME_TIME_TOLERANCE
    )


def _is_same_round(existing: Milestone, facts: MilestoneFacts) -> bool:
    if existing.round_category != facts.round_category:
        return False
    if existing.round_number == facts.round_number:
        return True
    # Calendar titles often leave out the number that an email gave, or the other way round
    return facts.round_category is not None and None in (existing.round_number, facts.round_number)


def _describes_same(
    existing: Milestone, facts: MilestoneFacts, known_at: datetime.datetime, tz: datetime.tzinfo
) -> bool:
    if facts.calendar_event_id and existing.calendar_event_id:
        return existing.calendar_event_id == facts.calendar_event_id
    if existing.milestone_type != facts.milestone_type:
        return False
    if _is_same_time(existing, facts):
        return True
    if existing.meeting_url and existing.meeting_url == facts.meeting_url:
        return True

    same_round = _is_same_round(existing, facts)
    existing_day = _day(existing.scheduled_at, existing.scheduled_date, tz)
    new_day = _day(facts.scheduled_at, facts.scheduled_date, tz)
    if existing_day and new_day and existing_day == new_day:
        # One of them has no exact time, or both name the same round
        return same_round or not (existing.scheduled_at and facts.scheduled_at)
    if not same_round or facts.round_category is None:
        # Without a round name, only an entry that still lacks a date can be the same one
        return existing.title.strip().lower() == facts.title.strip().lower() and (
            existing_day is None or new_day is None
        )
    if existing_day is None or new_day is None:
        return True
    # Same round on another day: a reschedule if the first slot was still ahead, otherwise a new round
    return existing_day >= known_at.astimezone(tz).date()


async def upsert_milestone(
    session: AsyncSession,
    opportunity_id: uuid.UUID,
    facts: MilestoneFacts,
    *,
    known_at: datetime.datetime,
    owner_tz: datetime.tzinfo,
) -> tuple[Milestone, bool]:
    """Return the milestone for these facts and whether it was created."""
    usable = Milestone.status.in_(("pending", "completed"))
    if facts.calendar_event_id:
        # The round of this event is reused even when it was cancelled, so it never exists twice
        usable = or_(usable, Milestone.calendar_event_id == facts.calendar_event_id)
    candidates = (
        await session.execute(select(Milestone).where(Milestone.opportunity_id == opportunity_id, usable))
    ).scalars().all()
    existing = max(
        (m for m in candidates if _describes_same(m, facts, known_at, owner_tz)),
        # Several rounds can fit, so the strongest evidence decides
        key=lambda m: (
            facts.calendar_event_id is not None and m.calendar_event_id == facts.calendar_event_id,
            _is_same_time(m, facts),
            m.round_number == facts.round_number,
        ),
        default=None,
    )

    if existing is None:
        milestone = Milestone(
            opportunity_id=opportunity_id,
            title=facts.title[:255],
            milestone_type=facts.milestone_type,
            round_category=facts.round_category,
            round_number=facts.round_number,
            meeting_url=(facts.meeting_url or "")[:512] or None,
            prep_notes=facts.prep_notes,
            scheduled_at=facts.scheduled_at,
            scheduled_date=facts.scheduled_date,
            is_time_uncertain=facts.is_time_uncertain,
            calendar_event_id=facts.calendar_event_id,
            status="pending",
        )
        session.add(milestone)
        await session.flush()
        return milestone, True

    # The calendar is the best source for the time; an email must not overwrite it
    if facts.calendar_event_id or not existing.calendar_event_id:
        if facts.scheduled_at:
            existing.scheduled_at = facts.scheduled_at
            existing.scheduled_date = None
            existing.is_time_uncertain = facts.is_time_uncertain
        elif facts.scheduled_date and not existing.scheduled_at:
            existing.scheduled_date = facts.scheduled_date
    existing.calendar_event_id = existing.calendar_event_id or facts.calendar_event_id
    existing.meeting_url = (facts.meeting_url or existing.meeting_url or "")[:512] or None
    existing.prep_notes = existing.prep_notes or facts.prep_notes
    existing.round_category = existing.round_category or facts.round_category
    existing.round_number = existing.round_number or facts.round_number
    await session.flush()
    return existing, False
