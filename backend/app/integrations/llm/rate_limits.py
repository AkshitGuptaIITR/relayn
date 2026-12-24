"""
Keep Gemini calls within the owner's plan.

Google limits requests per minute and per day, for the whole project. Calls are paced to stay under the
minute limit, and an error that reports a limit is turned into one that says when to continue.
"""

import asyncio
import datetime
import logging
import re
import time
from collections import deque
from typing import Any
from zoneinfo import ZoneInfo

from pydantic_ai.exceptions import ModelQuotaExceededError, ModelRateLimitError
from pydantic_ai.models.wrapper import WrapperModel

from app.core.config import settings
from app.integrations.llm.base import AIRateLimitedError

logger = logging.getLogger("relayn.rate_limits")

# Google resets daily quotas at midnight Pacific time
_QUOTA_ZONE = ZoneInfo("America/Los_Angeles")
_RESET_MARGIN = datetime.timedelta(minutes=2)
_DURATION = re.compile(r"^(\d+(?:\.\d+)?)s$")


class RequestPacer:
    """Allows a number of calls in any 60 seconds, and makes further calls wait their turn."""

    WINDOW_SECONDS = 60.0

    def __init__(self) -> None:
        self._starts: deque[float] = deque()

    def reserve(self, now: float, per_minute: int) -> float:
        """Book the next free start time and return how long to wait for it."""
        if per_minute <= 0:
            return 0.0
        while self._starts and self._starts[0] <= now - self.WINDOW_SECONDS:
            self._starts.popleft()
        start = now
        if len(self._starts) >= per_minute:
            start = max(now, self._starts[-per_minute] + self.WINDOW_SECONDS)
        self._starts.append(start)
        return start - now

    async def wait(self) -> None:
        delay = self.reserve(time.monotonic(), settings.GEMINI_REQUESTS_PER_MINUTE)
        if delay > 0:
            logger.info("Waiting %.0fs to stay within %d Gemini calls a minute.", delay, settings.GEMINI_REQUESTS_PER_MINUTE)
            await asyncio.sleep(delay)


# One per process, because every job builds its own provider
pacer = RequestPacer()


class PacedModel(WrapperModel):
    """Paces every request, including the extra ones made to correct an invalid answer."""

    async def request(self, *args: Any, **kwargs: Any):
        await pacer.wait()
        return await super().request(*args, **kwargs)


def next_daily_reset(now: datetime.datetime) -> datetime.datetime:
    tomorrow = now.astimezone(_QUOTA_ZONE).date() + datetime.timedelta(days=1)
    midnight = datetime.datetime.combine(tomorrow, datetime.time.min, tzinfo=_QUOTA_ZONE)
    return (midnight + _RESET_MARGIN).astimezone(datetime.timezone.utc)


def _error_details(error: Exception) -> list[dict[str, Any]]:
    body = getattr(error, "body", None)
    inner = body.get("error", body) if isinstance(body, dict) else None
    details = inner.get("details") if isinstance(inner, dict) else None
    return [d for d in details if isinstance(d, dict)] if isinstance(details, list) else []


def as_rate_limit(error: Exception, now: datetime.datetime | None = None) -> AIRateLimitedError | None:
    """Translate a limit error from Gemini, or return None when it is a different problem."""
    is_limit = isinstance(error, (ModelRateLimitError, ModelQuotaExceededError))
    if not is_limit and getattr(error, "status_code", None) != 429:
        return None

    now = now or datetime.datetime.now(datetime.timezone.utc)
    is_daily = False
    wait: float | None = None
    for detail in _error_details(error):
        for violation in detail.get("violations") or []:
            if isinstance(violation, dict) and "perday" in str(violation.get("quotaId", "")).lower():
                is_daily = True
        match = _DURATION.match(str(detail.get("retryDelay", "")))
        if match:
            wait = float(match.group(1))
    if is_daily:
        # The delay Google sends with it is for the minute limit, and would only cause more refused calls
        return AIRateLimitedError("Gemini's daily limit is reached.", retry_at=next_daily_reset(now), is_daily=True)

    if wait is None:
        wait = getattr(error, "retry_after", None)  # From the Retry-After header
    retry_at = now + datetime.timedelta(seconds=wait) if wait is not None else None
    return AIRateLimitedError("Gemini's limit is reached.", retry_at=retry_at)
