"""How well each application channel works."""

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.career import Opportunity, OpportunityEvent
from app.services.matching import TERMINAL_STAGES
from app.services.sources import SOURCE_LABELS

CALL_EVENTS = {"screening_scheduled", "interview_scheduled", "interview_completed"}
PROGRESS_EVENTS = CALL_EVENTS | {
    "screening_invitation", "technical_assessment_assigned", "technical_assessment_submitted", "offer_received",
}
CALL_STATUSES = {"interviewing", "offer"}
MIN_SAMPLE = 15
MIN_CALLS = 2


@dataclass
class ChannelStats:
    source: str
    label: str
    total: int = 0
    active: int = 0
    moved_forward: int = 0
    calls: int = 0
    offers: int = 0

    @property
    def call_rate(self) -> float:
        return round(self.calls / self.total, 4) if self.total else 0.0


async def load_channel_stats(session: AsyncSession) -> list[ChannelStats]:
    """Count opportunities per channel and how many reached a call with a person."""
    events: dict[object, set[str]] = {}
    for opportunity_id, event_type in (
        await session.execute(select(OpportunityEvent.opportunity_id, OpportunityEvent.event_type).distinct())
    ).all():
        events.setdefault(opportunity_id, set()).add(event_type)

    stats: dict[str, ChannelStats] = {}
    rows = await session.execute(select(Opportunity.id, Opportunity.source, Opportunity.status))
    for opportunity_id, source, status in rows:
        key = source if source in SOURCE_LABELS else "other"
        entry = stats.setdefault(key, ChannelStats(key, SOURCE_LABELS[key]))
        seen = events.get(opportunity_id, set())
        entry.total += 1
        entry.active += status not in TERMINAL_STAGES
        entry.moved_forward += bool(seen & PROGRESS_EVENTS) or status in {"screening", "assessment", *CALL_STATUSES}
        entry.calls += bool(seen & CALL_EVENTS) or status in CALL_STATUSES
        entry.offers += status == "offer" or "offer_received" in seen
    return sorted(stats.values(), key=lambda s: (-s.calls, -s.total))


def channel_insights(stats: list[ChannelStats]) -> list[str]:
    """Compare channels in plain words, but only when there is enough data to say something."""
    # Recruiters who write first are not a channel the owner can choose to use more
    usable = [s for s in stats if s.total >= MIN_SAMPLE and s.source not in ("other", "recruiter")]
    if len(usable) < 2:
        return []
    ranked = sorted(usable, key=lambda s: s.call_rate, reverse=True)
    best, worst = ranked[0], max(ranked[1:], key=lambda s: s.total)
    if best.calls < MIN_CALLS or best.call_rate <= worst.call_rate:
        return []

    def per_call(s: ChannelStats) -> str:
        return f"1 call per {round(s.total / s.calls)}" if s.calls else f"no calls from {s.total}"

    return [
        f"{best.label} work best so far: {per_call(best)}. {worst.label}: {per_call(worst)}. "
        "These are small numbers, so treat them as a hint."
    ]
