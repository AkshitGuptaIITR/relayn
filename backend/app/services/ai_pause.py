"""
One pause for all Gemini work after a limit was hit.

It is stored in the database, so it survives a restart and the web app can show it.
"""

import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.clock import as_utc
from app.integrations.llm.base import AIRateLimitedError
from app.models.auth import InstallationState

# Jobs that call Gemini. Everything else keeps running during a pause.
AI_JOB_TYPES = frozenset({"process_email"})

FIRST_PAUSE = datetime.timedelta(minutes=1)
LONGEST_PAUSE = datetime.timedelta(hours=1)


async def get_pause(session: AsyncSession, now: datetime.datetime | None = None) -> tuple[datetime.datetime, bool] | None:
    """Return when Gemini work continues and whether the daily limit is the reason, or None when it is not paused."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    row = (
        await session.execute(select(InstallationState.ai_paused_until, InstallationState.ai_pause_is_daily).limit(1))
    ).first()
    if row is None or row[0] is None or as_utc(row[0]) <= now:
        return None
    return as_utc(row[0]), row[1]


async def start_pause(
    session: AsyncSession, error: AIRateLimitedError, now: datetime.datetime | None = None
) -> datetime.datetime:
    """Pause until the time Google asked for. Limits hit in a row make the pause longer, up to an hour."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    state = (await session.execute(select(InstallationState).limit(1).with_for_update())).scalar_one_or_none()
    if state is None:
        state = InstallationState(id=1, ai_limit_hits=0)
        session.add(state)
    state.ai_limit_hits += 1
    if error.is_daily and error.retry_at:
        until = error.retry_at
    else:
        growing = min(FIRST_PAUSE * 2 ** min(state.ai_limit_hits - 1, 10), LONGEST_PAUSE)
        until = max(now + growing, error.retry_at or now)
    state.ai_paused_until = until
    state.ai_pause_is_daily = error.is_daily
    await session.flush()
    return until


async def end_pause(session: AsyncSession) -> None:
    """Forget the pause, after a call went through or because the owner wants to try again."""
    await session.execute(
        update(InstallationState)
        .where(InstallationState.ai_limit_hits > 0)
        .values(ai_paused_until=None, ai_limit_hits=0, ai_pause_is_daily=False)
    )
