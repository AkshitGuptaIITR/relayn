import datetime
import uuid
from typing import Literal
from pydantic import BaseModel, Field
from app.schemas.planner import ChannelStatsDTO


class ContactDTO(BaseModel):
    id: uuid.UUID
    name: str
    email: str
    role: str | None = None
    linkedin_url: str | None = None
    is_excluded: bool = False


class ContactOpportunityRefDTO(BaseModel):
    id: uuid.UUID
    company_name: str
    role_title: str
    opportunity_type: str
    status: str


class ContactDirectoryDTO(BaseModel):
    id: uuid.UUID
    name: str
    email: str
    role: str | None = None
    linkedin_url: str | None = None
    company_name: str | None = None
    company_domain: str | None = None
    last_interaction_at: datetime.datetime | None = None
    opportunities: list[ContactOpportunityRefDTO] = []


class MilestoneDTO(BaseModel):
    id: uuid.UUID
    title: str
    milestone_type: str
    round_category: str | None = None
    round_number: int | None = None
    meeting_url: str | None = None
    prep_notes: str | None = None
    scheduled_at: datetime.datetime | None = None
    scheduled_date: datetime.date | None = None
    is_time_uncertain: bool = False
    status: str
    outcome: str | None = None
    outcome_notes: str | None = None
    is_from_calendar: bool = False


class FollowUpTaskDTO(BaseModel):
    id: uuid.UUID
    title: str
    description: str | None = None
    due_date: datetime.date
    status: str


class OpportunityEventDTO(BaseModel):
    id: uuid.UUID
    event_type: str
    summary: str
    occurred_at: datetime.datetime
    email_message_id: uuid.UUID | None = None
    gmail_thread_id: str | None = None
    provenance: str = "inferred"


class SourceEmailDTO(BaseModel):
    id: uuid.UUID
    gmail_message_id: str
    gmail_thread_id: str
    direction: str
    sender: str
    subject: str
    snippet: str
    classification_evidence: str | None = None
    sent_at: datetime.datetime


class OpportunitySummaryDTO(BaseModel):
    id: uuid.UUID
    company_name: str
    company_domain: str | None = None
    role_title: str
    opportunity_type: str
    status: str
    salary_text: str | None = None
    location: str | None = None
    source: str | None = None
    last_activity_at: datetime.datetime
    pending_follow_ups_count: int = 0
    upcoming_interviews_count: int = 0


class OpportunityDetailDTO(BaseModel):
    id: uuid.UUID
    company_name: str
    company_domain: str | None = None
    role_title: str
    opportunity_type: str
    status: str
    provenance: str = "inferred"
    record_version: int = 1
    salary_text: str | None = None
    location: str | None = None
    notes: str | None = None
    source: str | None = None
    nudges_muted: bool = False
    snoozed_until: datetime.date | None = None
    created_at: datetime.datetime
    updated_at: datetime.datetime

    contacts: list[ContactDTO] = []
    milestones: list[MilestoneDTO] = []
    follow_ups: list[FollowUpTaskDTO] = []
    events: list[OpportunityEventDTO] = []
    source_emails: list[SourceEmailDTO] = []


OpportunityStatusLiteral = Literal[
    "lead",
    "applied",
    "screening",
    "assessment",
    "interviewing",
    "offer",
    "rejected",
    "withdrawn",
]


OpportunitySourceLiteral = Literal[
    "cold_email",
    "linkedin",
    "company_site",
    "job_board",
    "recruiter",
    "referral",
    "other",
]


class UpdateOpportunityRequest(BaseModel):
    status: OpportunityStatusLiteral | None = None
    role_title: str | None = Field(default=None, min_length=1, max_length=255)
    opportunity_type: Literal["application", "lead"] | None = None
    location: str | None = Field(default=None, max_length=128)
    salary_text: str | None = Field(default=None, max_length=128)
    notes: str | None = None
    source: OpportunitySourceLiteral | None = None
    expected_version: int | None = None


class FollowUpDirectoryItemDTO(BaseModel):
    id: uuid.UUID
    opportunity_id: uuid.UUID
    company_name: str
    role_title: str
    opportunity_status: str
    title: str
    description: str | None = None
    due_date: datetime.date
    is_overdue: bool
    status: str
    created_at: datetime.datetime


class ReviewProposalDTO(BaseModel):
    id: uuid.UUID
    email_message_id: uuid.UUID
    opportunity_id: uuid.UUID | None = None
    proposal_type: str
    proposed_changes: dict
    status: str
    created_at: datetime.datetime
    resolved_at: datetime.datetime | None = None
    email_subject: str | None = None
    email_sender: str | None = None
    email_snippet: str | None = None
    email_evidence: str | None = None
    email_sent_at: datetime.datetime | None = None
    gmail_thread_id: str | None = None
    current_company_name: str | None = None
    current_role_title: str | None = None
    current_status: str | None = None


class ResolveReviewProposalRequest(BaseModel):
    company_name: str | None = Field(default=None, min_length=1, max_length=255)
    role_title: str | None = Field(default=None, min_length=1, max_length=255)
    stage: Literal[
        "lead",
        "applied",
        "screening",
        "assessment",
        "interviewing",
        "offer",
        "rejected",
        "withdrawn",
    ] | None = None


class FunnelStageDTO(BaseModel):
    key: str
    label: str
    count: int
    conversion_from_total: float
    conversion_from_previous: float


class StatusCountDTO(BaseModel):
    status: str
    label: str
    count: int


class SourceYieldDTO(BaseModel):
    opportunity_type: str
    label: str
    total: int
    active: int
    reached_screen: int
    reached_interview: int
    offers: int
    screen_rate: float
    offer_rate: float


class StaleOpportunityDTO(BaseModel):
    id: uuid.UUID
    company_name: str
    role_title: str
    status: str
    days_since_activity: int
    last_activity_at: datetime.datetime


class BriefingMilestoneDTO(BaseModel):
    id: uuid.UUID
    opportunity_id: uuid.UUID
    company_name: str
    role_title: str
    title: str
    milestone_type: str
    round_category: str | None = None
    scheduled_at: datetime.datetime | None = None
    scheduled_date: datetime.date | None = None
    is_time_uncertain: bool = False
    meeting_url: str | None = None


class BriefingFollowUpDTO(BaseModel):
    id: uuid.UUID
    opportunity_id: uuid.UUID
    company_name: str
    role_title: str
    title: str
    due_date: datetime.date
    is_overdue: bool


class BriefingActivityDTO(BaseModel):
    id: uuid.UUID
    opportunity_id: uuid.UUID
    company_name: str
    role_title: str
    event_type: str
    summary: str
    occurred_at: datetime.datetime


class SankeyNodeDTO(BaseModel):
    id: str
    label: str
    column: int
    count: int
    tone: str
    filter_href: str | None = None


class SankeyLinkDTO(BaseModel):
    source: str
    target: str
    value: int


class AnalyticsSummaryDTO(BaseModel):
    total_opportunities: int
    active_pipeline: int
    applications_count: int
    leads_count: int
    active_interviews_count: int
    upcoming_interviews_count: int
    offers_count: int
    rejected_count: int
    withdrawn_count: int
    pending_follow_ups_count: int
    overdue_follow_ups_count: int
    pending_reviews_count: int
    screen_rate: float
    interview_rate: float
    offer_rate: float


class PipelineAnalyticsDTO(BaseModel):
    summary: AnalyticsSummaryDTO
    funnel_stages: list[FunnelStageDTO]
    status_distribution: list[StatusCountDTO]
    source_yield: list[SourceYieldDTO]
    stale_opportunities: list[StaleOpportunityDTO]
    upcoming_milestones: list[BriefingMilestoneDTO]
    priority_follow_ups: list[BriefingFollowUpDTO]
    recent_activity: list[BriefingActivityDTO]
    sankey_nodes: list[SankeyNodeDTO] = []
    sankey_links: list[SankeyLinkDTO] = []
    channels: list[ChannelStatsDTO] = []
