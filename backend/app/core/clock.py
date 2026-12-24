"""Owner-timezone helpers shared by the API, the brief and the background worker."""

import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.auth import InstallationState


def parse_timezone(name: str | None) -> datetime.tzinfo:
    """Return the named IANA zone, or UTC when the name is missing or invalid."""
    try:
        return ZoneInfo(name or "UTC")
    except (ZoneInfoNotFoundError, ValueError):
        return datetime.timezone.utc


async def resolve_owner_timezone(db: AsyncSession) -> datetime.tzinfo:
    """Resolve the owner's configured timezone, falling back to RELAYN_TIMEZONE."""
    name = (await db.execute(select(InstallationState.timezone).limit(1))).scalar_one_or_none()
    return parse_timezone(name or settings.RELAYN_TIMEZONE)


def as_utc(value: datetime.datetime) -> datetime.datetime:
    """Treat naive datetimes as UTC so comparisons never raise."""
    if value.tzinfo is None:
        return value.replace(tzinfo=datetime.timezone.utc)
    return value.astimezone(datetime.timezone.utc)


def day_bounds(day: datetime.date, tz: datetime.tzinfo) -> tuple[datetime.datetime, datetime.datetime]:
    """Return the [start, end) instants of a calendar day in the given timezone."""
    start = datetime.datetime.combine(day, datetime.time.min, tzinfo=tz)
    end = datetime.datetime.combine(day + datetime.timedelta(days=1), datetime.time.min, tzinfo=tz)
    return start, end


def next_weekday(day: datetime.date) -> datetime.date:
    """Move Saturday and Sunday to the following Monday."""
    if day.weekday() >= 5:
        return day + datetime.timedelta(days=7 - day.weekday())
    return day
