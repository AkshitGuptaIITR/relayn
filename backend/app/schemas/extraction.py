import datetime
from typing import Literal
from pydantic import BaseModel, Field, model_validator

# Primary email category (Tier 1)
EmailPrimaryCategory = Literal[
    "career_direct",    # Direct personal application, interview, assessment, offer, or rejection
    "career_outreach",  # 1-on-1 personalized recruiter outreach
    "career_automated", # Automated job alerts (LinkedIn/Indeed), talent community blasts, referral receipts
    "non_career",       # Commercial emails, receipts, orders, newsletters, personal, spam
]

# Lifecycle communication intent (Tier 2)
EmailLifecycleIntent = Literal[
    "application_acknowledgment",
    "outbound_application",
    "candidate_outreach",
    "candidate_reply",
    "recruiter_screen_invitation",
    "screening_scheduled",
    "technical_assessment",
    "interview_scheduled",
    "interview_completed",
    "interview_survey",
    "offer_communication",
    "rejection_notice",
    "status_update",
    "job_digest",
    "referral_update",
    "irrelevant_noise",
]

# Opportunity types
OpportunityType = Literal["application", "lead"]

# Stage / Status progression. "no_reply" is missing on purpose: it depends on the date, not on an email.
OpportunityStage = Literal[
    "lead",
    "applied",
    "screening",
    "interviewing",
    "assessment",
    "offer",
    "closed",
    "rejected",
    "withdrawn",
]

# Event types
EventType = Literal[
    "application_submitted",
    "recruiter_outreach",
    "candidate_outreach_sent",
    "candidate_reply_sent",
    "screening_invitation",
    "screening_scheduled",
    "technical_assessment_assigned",
    "technical_assessment_submitted",
    "interview_scheduled",
    "interview_completed",
    "rejection_received",
    "position_closed",
    "offer_received",
    "offer_accepted",
    "offer_declined",
    "general_update",
]


# Software engineering interview round categories
InterviewRoundCategory = Literal[
    "recruiter_screen",
    "technical_screen",
    "coding_dsa",
    "system_design",
    "take_home_review",
    "hiring_manager",
    "behavioral",
    "onsite_loop",
]


class ExtractedContact(BaseModel):
    """Recruiter, hiring manager, or referral contact extracted from email."""

    name: str = Field(..., description="Full name of the contact")
    email: str = Field(..., description="Email address of the contact")
    role: str | None = Field(default=None, description="e.g. recruiter, hiring_manager, interviewer")
    linkedin_url: str | None = Field(default=None, description="LinkedIn profile URL if mentioned")


class ExtractedMilestone(BaseModel):
    """Interview round, technical assessment deadline, or offer response deadline."""

    title: str = Field(..., description="Title of the milestone (e.g. System Design Interview)")
    milestone_type: Literal["interview", "technical_assessment", "deadline", "offer_response"]
    
    # Software Engineering interview round specific fields
    round_category: InterviewRoundCategory | None = Field(
        default=None,
        description="Software engineering interview round category",
    )
    round_number: int | None = Field(
        default=None,
        description="Round sequence number (e.g. 1 for phone screen, 2 for technical screen)",
    )
    meeting_url: str | None = Field(
        default=None,
        description="Google Meet, Zoom, Teams, or Chime meeting link if present",
    )
    prep_notes: str | None = Field(
        default=None,
        description="Specific preparation advice or expectations mentioned in the email",
    )

    scheduled_at: datetime.datetime | None = Field(
        default=None,
        description="Exact ISO timestamp if date and time are both known",
    )
    scheduled_date: datetime.date | None = Field(
        default=None,
        description="Date-only if time of day was not specified",
    )
    is_time_uncertain: bool = Field(
        default=False,
        description="True if exact time is ambiguous or pending confirmation",
    )


class ExtractedFollowUp(BaseModel):
    """Actionable recommendation or follow-up item."""

    title: str = Field(..., description="What the candidate needs to do (e.g. Reply with availability)")
    description: str | None = Field(default=None, description="Detailed instructions or context")
    due_date: datetime.date = Field(..., description="Target completion date")


class EmailExtractionResult(BaseModel):
    """
    Standardized structured outcome produced by the AI extraction pipeline:
    - Categorizes email into two-tier taxonomy (primary_category + lifecycle_intent).
    - Identifies if the email is career-related.
    - Proposes company, role, stage, contacts, milestones, and follow-ups.
    - Includes confidence score and source quote evidence.
    """

    primary_category: EmailPrimaryCategory = Field(
        default="career_direct",
        description="High-level category: career_direct, career_outreach, career_automated, non_career",
    )
    lifecycle_intent: EmailLifecycleIntent | None = Field(
        default=None,
        description="Specific intent or communication purpose",
    )
    is_career_related: bool = Field(
        default=True,
        description="True if this email is an application, recruiter outreach, interview, offer, or rejection",
    )
    confidence: float = Field(
        default=1.0,
        ge=0.0,
        le=1.0,
        description="Confidence score of the extraction (0.0 to 1.0)",
    )

    @model_validator(mode="before")
    @classmethod
    def sync_categories_and_relevance(cls, data: dict):
        if not isinstance(data, dict):
            return data
        
        # If lifecycle_intent is non-career or automated, ensure is_career_related is False
        if data.get("lifecycle_intent") in ["interview_survey", "job_digest", "referral_update", "irrelevant_noise"]:
            data["is_career_related"] = False
            if data.get("lifecycle_intent") in ["job_digest", "referral_update", "interview_survey"]:
                data.setdefault("primary_category", "career_automated")
            else:
                data.setdefault("primary_category", "non_career")
        elif data.get("primary_category") in ["non_career", "career_automated"]:
            data["is_career_related"] = False
        elif data.get("primary_category") in ["career_direct", "career_outreach"]:
            data["is_career_related"] = True
        elif "is_career_related" in data:
            if not data["is_career_related"]:
                data.setdefault("primary_category", "non_career")
            else:
                data.setdefault("primary_category", "career_direct")

        return data

    # Opportunity details (if career related)
    company_name: str | None = Field(default=None, description="Normalized company name, e.g. Stripe, Google")
    company_domain: str | None = Field(default=None, description="Company web domain if detectable, e.g. stripe.com")
    role_title: str | None = Field(default=None, description="Job title, e.g. Staff Backend Engineer")
    opportunity_type: OpportunityType = Field(default="application")
    current_stage: OpportunityStage | None = Field(default=None)

    # Event details
    event_type: EventType | None = Field(default=None)
    event_summary: str | None = Field(default=None, description="One-line factual summary of this communication")
    evidence_quote: str | None = Field(
        default=None,
        description="Exact excerpt from the email body supporting this classification",
    )

    # Associated entities
    salary_text: str | None = Field(default=None, description="Salary/compensation mentioned, if any")
    location: str | None = Field(default=None, description="Job location or Remote, if mentioned")
    contacts: list[ExtractedContact] = Field(default_factory=list)
    milestones: list[ExtractedMilestone] = Field(default_factory=list)
    follow_ups: list[ExtractedFollowUp] = Field(default_factory=list)

    # Flag for human review
    requires_human_review: bool = Field(
        default=False,
        description="True if the match, role title, or status transition is ambiguous or low confidence",
    )
    review_reason: str | None = Field(
        default=None,
        description="Explanation why human review is recommended",
    )
