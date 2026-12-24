"""DTOs for the daily brief, follow-ups, drafts and calendar."""

import datetime
import uuid
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class _FromService(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class RecapItemDTO(_FromService):
    opportunity_id: uuid.UUID | None = None
    company_name: str
    role_title: str
    summary: str
    at: datetime.datetime
    thread_url: str | None = None


class RecapGroupDTO(_FromService):
    key: str
    label: str
    items: list[RecapItemDTO]


class RecapDTO(_FromService):
    day: datetime.date
    groups: list[RecapGroupDTO]
    emails_read: int
    is_empty: bool


class ScheduleItemDTO(_FromService):
    id: str
    title: str
    starts_at: datetime.datetime | None = None
    day: datetime.date
    kind: Literal["interview", "deadline"]
    is_past: bool
    opportunity_id: uuid.UUID | None = None
    milestone_id: uuid.UUID | None = None
    calendar_event_id: uuid.UUID | None = None
    company_name: str | None = None
    role_title: str | None = None
    round_category: str | None = None
    meeting_url: str | None = None
    prep_notes: str | None = None


ActionKind = Literal[
    "interview", "log", "deadline", "reply", "thank_you", "follow_up", "task", "link", "review", "goal"
]


class ActionItemDTO(_FromService):
    key: str
    kind: ActionKind
    title: str
    reason: str
    priority: int
    due_on: datetime.date | None = None
    opportunity_id: uuid.UUID | None = None
    milestone_id: uuid.UUID | None = None
    calendar_event_id: uuid.UUID | None = None
    company_name: str | None = None
    role_title: str | None = None
    starts_at: datetime.datetime | None = None
    meeting_url: str | None = None
    thread_url: str | None = None
    contact_name: str | None = None


class DoneItemDTO(_FromService):
    key: str
    title: str
    status: str
    at: datetime.datetime


class WeekStatDTO(_FromService):
    key: str
    label: str
    count: int
    previous: int
    goal: int | None = None


class ChannelStatsDTO(_FromService):
    source: str
    label: str
    total: int
    active: int
    moved_forward: int
    calls: int
    offers: int
    call_rate: float


class FreshnessDTO(_FromService):
    last_synced_at: datetime.datetime | None = None
    calendar_state: Literal["connected", "not_connected", "error", "demo"]
    waiting_emails: int
    failed_jobs: int
    warnings: list[str]
    ai_paused_until: datetime.datetime | None = None
    ai_pause_is_daily: bool = False


class BriefDTO(_FromService):
    day: datetime.date
    timezone: str
    generated_at: datetime.datetime
    headline: str
    recap: RecapDTO
    schedule: list[ScheduleItemDTO]
    actions: list[ActionItemDTO]
    done_today: list[DoneItemDTO]
    nudges_now: int
    nudges_later: int
    week: list[WeekStatDTO]
    insights: list[str]
    channels: list[ChannelStatsDTO]
    freshness: FreshnessDTO


class BriefExportDTO(BaseModel):
    markdown: str


class BriefActionRequest(BaseModel):
    key: str = Field(..., min_length=3, max_length=255, pattern=r"^[a-z_]+:.+$")
    action: Literal["done", "dismissed", "snoozed", "reopen"]
    title: str | None = Field(default=None, max_length=500)
    until: datetime.date | None = None


class NudgeContactDTO(_FromService):
    id: uuid.UUID | None = None
    name: str
    email: str


class NudgeDTO(_FromService):
    opportunity_id: uuid.UUID
    company_name: str
    role_title: str
    status: str
    source: str | None = None
    state: Literal["now", "later", "needs_contact", "quiet"]
    kind: Literal["reply", "thank_you", "follow_up", "last_follow_up"]
    due_on: datetime.date
    reason: str
    last_contact_at: datetime.datetime | None = None
    follow_ups_sent: int
    is_cold: bool
    contact: NudgeContactDTO | None = None
    thread_url: str | None = None


class DraftRequest(BaseModel):
    kind: Literal["reply", "thank_you", "follow_up", "last_follow_up"] | None = None
    use_ai: bool = False


class DraftDTO(_FromService):
    kind: str
    to: str | None = None
    subject: str
    body: str
    thread_url: str | None = None
    compose_url: str | None = None
    written_by: Literal["template", "ai"]
    notice: str | None = None


class SnoozeRequest(BaseModel):
    until: datetime.date | None = Field(default=None, description="Leave empty to remove the snooze")


class MuteRequest(BaseModel):
    muted: bool


class LinkEventRequest(BaseModel):
    opportunity_id: uuid.UUID


class CreateOpportunityRequest(BaseModel):
    company_name: str = Field(..., min_length=1, max_length=255)
    role_title: str = Field(..., min_length=1, max_length=255)
    status: Literal["lead", "applied", "screening", "assessment", "interviewing", "offer"] = "applied"
    source: Literal["cold_email", "linkedin", "company_site", "job_board", "recruiter", "referral", "other"] = "other"
    location: str | None = Field(default=None, max_length=128)
    notes: str | None = Field(default=None, max_length=10_000)
    contact_name: str | None = Field(default=None, max_length=255)
    contact_email: str | None = Field(default=None, max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    happened_on: datetime.date | None = None


class MergeOpportunityRequest(BaseModel):
    duplicate_id: uuid.UUID


class LogContactRequest(BaseModel):
    direction: Literal["out", "in"]
    channel: Literal["linkedin", "whatsapp", "phone", "email", "in_person", "other"] = "other"
    note: str | None = Field(default=None, max_length=2000)
    happened_on: datetime.date | None = None


class CreateMilestoneRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=255)
    milestone_type: Literal["interview", "technical_assessment", "deadline", "offer_response"] = "interview"
    round_category: Literal[
        "recruiter_screen", "technical_screen", "coding_dsa", "system_design",
        "take_home_review", "hiring_manager", "behavioral", "onsite_loop",
    ] | None = None
    scheduled_at: datetime.datetime | None = None
    scheduled_date: datetime.date | None = None
    meeting_url: str | None = Field(default=None, max_length=512, pattern=r"^https?://")


class MilestoneOutcomeRequest(BaseModel):
    outcome: Literal["good", "mixed", "poor", "did_not_happen", "submitted"]
    notes: str | None = Field(default=None, max_length=10_000)


class AddContactRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    email: str = Field(..., max_length=255, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    role: str | None = Field(default=None, max_length=128)


class ExcludeContactRequest(BaseModel):
    is_excluded: bool
