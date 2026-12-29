import datetime
import uuid
from typing import Literal
from fastapi import APIRouter, Body, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.dependencies import require_authenticated_owner
from app.core.clock import resolve_owner_timezone
from app.db.session import get_db_session
from app.models.career import (
    Contact,
    FollowUpTask,
    Milestone,
    Opportunity,
    OpportunityContact,
    OpportunityEvent,
    OpportunityStatus,
    ReviewProposal,
)
from app.models.mailbox import EmailMessage
from app.schemas.career import (
    AnalyticsSummaryDTO,
    BriefingActivityDTO,
    BriefingFollowUpDTO,
    BriefingMilestoneDTO,
    ContactDTO,
    ContactDirectoryDTO,
    ContactOpportunityRefDTO,
    FollowUpDirectoryItemDTO,
    FollowUpTaskDTO,
    FunnelStageDTO,
    MilestoneDTO,
    OpportunityDetailDTO,
    OpportunityEventDTO,
    OpportunitySummaryDTO,
    PipelineAnalyticsDTO,
    ResolveReviewProposalRequest,
    ReviewProposalDTO,
    SankeyLinkDTO,
    SankeyNodeDTO,
    SourceEmailDTO,
    SourceYieldDTO,
    StaleOpportunityDTO,
    StatusCountDTO,
    UpdateOpportunityRequest,
)

from app.schemas.planner import ChannelStatsDTO
from app.services.channels import load_channel_stats
from app.services.matching import INACTIVE_STAGES, is_generic_role
from app.services.statuses import NO_REPLY, set_status, stage_of

router = APIRouter(prefix="/api/career", tags=["career"])


async def _resolve_owner_today(db: AsyncSession, now: datetime.datetime) -> datetime.date:
    """Resolve today's calendar date in the owner's configured IANA timezone."""
    return now.astimezone(await resolve_owner_timezone(db)).date()


def _milestone_order(milestone: Milestone) -> tuple[bool, str]:
    """Oldest first, with undated entries at the end."""
    when = milestone.scheduled_at or milestone.scheduled_date
    return (when is None, when.isoformat() if when else milestone.title)


def _is_upcoming_milestone(
    milestone: Milestone,
    opp_status: str,
    now: datetime.datetime,
    today: datetime.date,
) -> bool:
    """Return True only for pending milestones on active opportunities that are not in the past."""
    if milestone.status != "pending" or opp_status in INACTIVE_STAGES:
        return False
    if milestone.scheduled_at is not None:
        scheduled_at = milestone.scheduled_at
        if scheduled_at.tzinfo is None:
            scheduled_at = scheduled_at.replace(tzinfo=datetime.timezone.utc)
        return scheduled_at >= now
    if milestone.scheduled_date is not None:
        return milestone.scheduled_date >= today
    return True


@router.get("/opportunities", response_model=list[OpportunitySummaryDTO])
async def list_opportunities(
    status_filter: OpportunityStatus | None = Query(None, alias="status"),
    type_filter: str | None = Query(None, alias="type"),
    session: dict = Depends(require_authenticated_owner),
    db: AsyncSession = Depends(get_db_session),
):
    """Returns list of opportunities with company and latest activity."""
    # The latest event, not the row's update time: an import touches every row on the same day
    last_event_at = (
        select(func.max(OpportunityEvent.occurred_at))
        .where(OpportunityEvent.opportunity_id == Opportunity.id)
        .correlate(Opportunity)
        .scalar_subquery()
    )
    last_activity_at = func.coalesce(last_event_at, Opportunity.updated_at).label("last_activity_at")
    stmt = (
        select(Opportunity, last_activity_at)
        .options(selectinload(Opportunity.company), selectinload(Opportunity.follow_ups), selectinload(Opportunity.milestones))
        .order_by(last_activity_at.desc())
    )

    if status_filter:
        stmt = stmt.where(Opportunity.status == status_filter)
    if type_filter:
        stmt = stmt.where(Opportunity.opportunity_type == type_filter)

    result = await db.execute(stmt)
    now = datetime.datetime.now(datetime.timezone.utc)
    today = await _resolve_owner_today(db, now)

    summaries = []
    for opp, active_at in result.all():
        pending_tasks = len([f for f in opp.follow_ups if f.status == "pending"])
        interviews = len(
            [
                m
                for m in opp.milestones
                if m.milestone_type == "interview"
                and _is_upcoming_milestone(m, opp.status, now, today)
            ]
        )
        summaries.append(
            OpportunitySummaryDTO(
                id=opp.id,
                company_name=opp.company.name,
                company_domain=opp.company.domain,
                role_title=opp.role_title,
                opportunity_type=opp.opportunity_type,
                status=opp.status,
                salary_text=opp.salary_text,
                location=opp.location,
                source=opp.source,
                last_activity_at=active_at,
                pending_follow_ups_count=pending_tasks,
                upcoming_interviews_count=interviews,
            )
        )
    return summaries


@router.get("/opportunities/{opportunity_id}", response_model=OpportunityDetailDTO)
async def get_opportunity_detail(
    opportunity_id: uuid.UUID,
    session: dict = Depends(require_authenticated_owner),
    db: AsyncSession = Depends(get_db_session),
):
    """Returns full details of an opportunity including timeline, SWE interview rounds, tasks, and source emails."""
    stmt = (
        select(Opportunity)
        .options(
            selectinload(Opportunity.company),
            selectinload(Opportunity.events).selectinload(OpportunityEvent.email_message),
            selectinload(Opportunity.milestones),
            selectinload(Opportunity.follow_ups),
            selectinload(Opportunity.contacts).selectinload(OpportunityContact.contact),
        )
        .where(Opportunity.id == opportunity_id)
    )
    result = await db.execute(stmt)
    opp = result.scalar_one_or_none()

    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")

    contacts = [(oc.contact, oc.is_excluded) for oc in opp.contacts if oc.contact]

    seen_email_ids: set[uuid.UUID] = set()
    source_emails: list[SourceEmailDTO] = []
    for event in sorted(opp.events, key=lambda e: e.occurred_at, reverse=True):
        email_msg = event.email_message
        if email_msg and email_msg.id not in seen_email_ids:
            seen_email_ids.add(email_msg.id)
            source_emails.append(
                SourceEmailDTO(
                    id=email_msg.id,
                    gmail_message_id=email_msg.gmail_message_id,
                    gmail_thread_id=email_msg.gmail_thread_id,
                    direction=email_msg.direction,
                    sender=email_msg.sender,
                    subject=email_msg.subject,
                    snippet=email_msg.snippet,
                    classification_evidence=email_msg.classification_evidence,
                    sent_at=email_msg.sent_at,
                )
            )

    return OpportunityDetailDTO(
        id=opp.id,
        company_name=opp.company.name,
        company_domain=opp.company.domain,
        role_title=opp.role_title,
        opportunity_type=opp.opportunity_type,
        status=opp.status,
        provenance=opp.provenance,
        record_version=opp.record_version,
        salary_text=opp.salary_text,
        location=opp.location,
        notes=opp.notes,
        source=opp.source,
        nudges_muted=opp.nudges_muted,
        snoozed_until=opp.snoozed_until,
        created_at=opp.created_at,
        updated_at=opp.updated_at,
        contacts=[
            ContactDTO(
                id=c.id,
                name=c.name,
                email=c.email,
                role=c.role,
                linkedin_url=c.linkedin_url,
                is_excluded=is_excluded,
            )
            for c, is_excluded in contacts
        ],
        milestones=[
            MilestoneDTO(
                id=m.id,
                title=m.title,
                milestone_type=m.milestone_type,
                round_category=m.round_category,
                round_number=m.round_number,
                meeting_url=m.meeting_url,
                prep_notes=m.prep_notes,
                scheduled_at=m.scheduled_at,
                scheduled_date=m.scheduled_date,
                is_time_uncertain=m.is_time_uncertain,
                status=m.status,
                outcome=m.outcome,
                outcome_notes=m.outcome_notes,
                is_from_calendar=m.calendar_event_id is not None,
            )
            for m in sorted(opp.milestones, key=_milestone_order)
        ],
        follow_ups=[
            FollowUpTaskDTO(
                id=f.id,
                title=f.title,
                description=f.description,
                due_date=f.due_date,
                status=f.status,
            )
            for f in opp.follow_ups
        ],
        events=[
            OpportunityEventDTO(
                id=e.id,
                event_type=e.event_type,
                summary=e.summary,
                occurred_at=e.occurred_at,
                email_message_id=e.email_message_id,
                gmail_thread_id=e.email_message.gmail_thread_id if e.email_message else None,
                provenance=e.provenance,
            )
            for e in opp.events
        ],
        source_emails=source_emails,
    )


@router.patch("/opportunities/{opportunity_id}", response_model=OpportunityDetailDTO)
async def update_opportunity(
    opportunity_id: uuid.UUID,
    payload: UpdateOpportunityRequest,
    session: dict = Depends(require_authenticated_owner),
    db: AsyncSession = Depends(get_db_session),
):
    """Applies manual owner corrections to an opportunity and records an audit event."""
    opp = await db.get(Opportunity, opportunity_id)
    if not opp:
        raise HTTPException(status_code=404, detail="Opportunity not found")

    if payload.expected_version is not None and opp.record_version != payload.expected_version:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Opportunity was updated elsewhere. Refresh and try again.",
        )

    changes: list[str] = []
    if payload.status is not None and payload.status != opp.status:
        changes.append(f"stage {opp.status} -> {payload.status}")
        set_status(opp, payload.status)
    if payload.role_title is not None:
        cleaned_role = payload.role_title.strip()
        if cleaned_role and cleaned_role != opp.role_title:
            changes.append(f"role updated to {cleaned_role}")
            opp.role_title = cleaned_role
    if payload.opportunity_type is not None and payload.opportunity_type != opp.opportunity_type:
        changes.append(f"type {opp.opportunity_type} -> {payload.opportunity_type}")
        opp.opportunity_type = payload.opportunity_type
    if payload.location is not None and payload.location != opp.location:
        opp.location = payload.location.strip() or None
        changes.append("location updated")
    if payload.salary_text is not None and payload.salary_text != opp.salary_text:
        opp.salary_text = payload.salary_text.strip() or None
        changes.append("compensation updated")
    if payload.source is not None and payload.source != opp.source:
        opp.source = payload.source
        changes.append("channel updated")
    if payload.notes is not None and payload.notes != opp.notes:
        opp.notes = payload.notes.strip() or None
        changes.append("notes updated")

    if changes:
        opp.provenance = "manual"
        opp.record_version += 1
        db.add(
            OpportunityEvent(
                opportunity_id=opp.id,
                email_message_id=None,
                event_type="manual_update",
                summary="Manual update: " + ", ".join(changes),
                occurred_at=datetime.datetime.now(datetime.timezone.utc),
                provenance="manual",
            )
        )
        await db.commit()

    return await get_opportunity_detail(opportunity_id=opportunity_id, session=session, db=db)


@router.get("/contacts", response_model=list[ContactDirectoryDTO])
async def list_contacts(
    session: dict = Depends(require_authenticated_owner),
    db: AsyncSession = Depends(get_db_session),
):
    """Returns discovered recruiter and hiring contacts with linked company and opportunities."""
    stmt = (
        select(Contact)
        .options(
            selectinload(Contact.company),
            selectinload(Contact.opportunities)
            .selectinload(OpportunityContact.opportunity)
            .selectinload(Opportunity.company),
        )
        .order_by(Contact.updated_at.desc(), Contact.name.asc())
    )
    contacts = (await db.execute(stmt)).scalars().all()

    directory: list[ContactDirectoryDTO] = []
    for c in contacts:
        opp_refs: list[ContactOpportunityRefDTO] = []
        last_interaction: datetime.datetime | None = None
        for link in c.opportunities:
            opp = link.opportunity
            if not opp:
                continue
            opp_refs.append(
                ContactOpportunityRefDTO(
                    id=opp.id,
                    company_name=opp.company.name if opp.company else "Unknown Company",
                    role_title=opp.role_title,
                    opportunity_type=opp.opportunity_type,
                    status=opp.status,
                )
            )
            if last_interaction is None or opp.updated_at > last_interaction:
                last_interaction = opp.updated_at

        directory.append(
            ContactDirectoryDTO(
                id=c.id,
                name=c.name,
                email=c.email,
                role=c.role,
                linkedin_url=c.linkedin_url,
                company_name=c.company.name if c.company else None,
                company_domain=c.company.domain if c.company else None,
                last_interaction_at=last_interaction,
                opportunities=opp_refs,
            )
        )

    return directory


@router.get("/follow-ups", response_model=list[FollowUpDirectoryItemDTO])
async def list_follow_ups(
    status_filter: Literal["pending", "resolved", "all"] = Query("all", alias="status"),
    session: dict = Depends(require_authenticated_owner),
    db: AsyncSession = Depends(get_db_session),
):
    """Returns flat list of follow-up tasks with company and opportunity context."""
    stmt = (
        select(FollowUpTask)
        .options(selectinload(FollowUpTask.opportunity).selectinload(Opportunity.company))
        .order_by(FollowUpTask.due_date.asc(), FollowUpTask.created_at.desc())
    )
    if status_filter == "pending":
        stmt = stmt.where(FollowUpTask.status == "pending")
    elif status_filter == "resolved":
        stmt = stmt.where(FollowUpTask.status.in_(["completed", "dismissed"]))

    tasks = (await db.execute(stmt)).scalars().all()
    today = await _resolve_owner_today(db, datetime.datetime.now(datetime.timezone.utc))

    items: list[FollowUpDirectoryItemDTO] = []
    for task in tasks:
        opp = task.opportunity
        items.append(
            FollowUpDirectoryItemDTO(
                id=task.id,
                opportunity_id=task.opportunity_id,
                company_name=opp.company.name if opp and opp.company else "Unknown Company",
                role_title=opp.role_title if opp else "Software Engineer",
                opportunity_status=opp.status if opp else "applied",
                title=task.title,
                description=task.description,
                due_date=task.due_date,
                is_overdue=task.status == "pending" and task.due_date < today,
                status=task.status,
                created_at=task.created_at,
            )
        )
    return items


@router.post("/follow-ups/{task_id}/resolve")
async def resolve_follow_up(
    task_id: uuid.UUID,
    action: str = Query(..., pattern="^(completed|dismissed)$"),
    session: dict = Depends(require_authenticated_owner),
    db: AsyncSession = Depends(get_db_session),
):
    """Mark a follow-up task as completed or dismissed."""
    task = await db.get(FollowUpTask, task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Follow-up task not found")
    task.status = action
    await db.commit()
    return {"status": "ok", "action": action}


@router.get("/review-proposals", response_model=list[ReviewProposalDTO])
async def list_review_proposals(
    status_filter: Literal["pending", "resolved", "all"] = Query("pending", alias="status"),
    session: dict = Depends(require_authenticated_owner),
    db: AsyncSession = Depends(get_db_session),
):
    """List review proposals with source email evidence and current opportunity context."""
    stmt = select(ReviewProposal).order_by(ReviewProposal.created_at.desc())
    if status_filter == "pending":
        stmt = stmt.where(ReviewProposal.status == "pending")
    elif status_filter == "resolved":
        stmt = stmt.where(ReviewProposal.status.in_(["accepted", "edited", "dismissed"]))

    proposals = (await db.execute(stmt)).scalars().all()

    email_ids = {p.email_message_id for p in proposals}
    opp_ids = {p.opportunity_id for p in proposals if p.opportunity_id}

    emails_by_id: dict[uuid.UUID, EmailMessage] = {}
    if email_ids:
        email_rows = (
            await db.execute(select(EmailMessage).where(EmailMessage.id.in_(email_ids)))
        ).scalars().all()
        emails_by_id = {e.id: e for e in email_rows}

    opps_by_id: dict[uuid.UUID, Opportunity] = {}
    if opp_ids:
        opp_rows = (
            await db.execute(
                select(Opportunity)
                .options(selectinload(Opportunity.company))
                .where(Opportunity.id.in_(opp_ids))
            )
        ).scalars().all()
        opps_by_id = {o.id: o for o in opp_rows}

    results: list[ReviewProposalDTO] = []
    for p in proposals:
        email_msg = emails_by_id.get(p.email_message_id)
        opp = opps_by_id.get(p.opportunity_id) if p.opportunity_id else None
        results.append(
            ReviewProposalDTO(
                id=p.id,
                email_message_id=p.email_message_id,
                opportunity_id=p.opportunity_id,
                proposal_type=p.proposal_type,
                proposed_changes=p.proposed_changes,
                status=p.status,
                created_at=p.created_at,
                resolved_at=p.resolved_at,
                email_subject=email_msg.subject if email_msg else None,
                email_sender=email_msg.sender if email_msg else None,
                email_snippet=email_msg.snippet if email_msg else None,
                email_evidence=email_msg.classification_evidence if email_msg else None,
                email_sent_at=email_msg.sent_at if email_msg else None,
                gmail_thread_id=email_msg.gmail_thread_id if email_msg else None,
                current_company_name=opp.company.name if opp and opp.company else None,
                current_role_title=opp.role_title if opp else None,
                current_status=opp.status if opp else None,
            )
        )
    return results


@router.post("/review-proposals/{proposal_id}/resolve")
async def resolve_review_proposal(
    proposal_id: uuid.UUID,
    action: str = Query(..., pattern="^(accepted|edited|dismissed)$"),
    payload: ResolveReviewProposalRequest | None = Body(default=None),
    session: dict = Depends(require_authenticated_owner),
    db: AsyncSession = Depends(get_db_session),
):
    """Accept confirms the opportunity as it is now, edit applies the fields sent, dismiss changes nothing."""
    proposal = await db.get(ReviewProposal, proposal_id)
    if not proposal:
        raise HTTPException(status_code=404, detail="Proposal not found")

    if action in ("accepted", "edited") and proposal.opportunity_id:
        opp = await db.get(Opportunity, proposal.opportunity_id)
        if opp:
            # The pipeline applied this email when it flagged it, so the proposal is a copy of an older
            # state. Only what the owner sends may change the stage, and accepting confirms today's.
            next_role = payload.role_title if payload else None
            next_stage = payload.stage if payload else None
            if action == "accepted" and next_role is None and is_generic_role(opp.role_title):
                flagged_role = (proposal.proposed_changes or {}).get("role_title")
                next_role = None if is_generic_role(flagged_role) else flagged_role

            applied_notes: list[str] = []
            if isinstance(next_role, str) and next_role.strip() and next_role.strip() != opp.role_title:
                opp.role_title = next_role.strip()
                applied_notes.append(f"role={opp.role_title}")
            if next_stage is not None and set_status(opp, next_stage):
                applied_notes.append(f"stage={opp.status}")

            opp.provenance = "manual" if action == "edited" else "confirmed"
            opp.record_version += 1

            summary_suffix = f" ({', '.join(applied_notes)})" if applied_notes else ""
            db.add(
                OpportunityEvent(
                    opportunity_id=opp.id,
                    email_message_id=proposal.email_message_id,
                    event_type="review_resolved",
                    summary=f"Human review {action}{summary_suffix}",
                    occurred_at=datetime.datetime.now(datetime.timezone.utc),
                    provenance=opp.provenance,
                )
            )

    if action == "edited" and payload:
        updated_changes = dict(proposal.proposed_changes or {})
        if payload.company_name:
            updated_changes["company_name"] = payload.company_name.strip()
        if payload.role_title:
            updated_changes["role_title"] = payload.role_title.strip()
        if payload.stage:
            updated_changes["stage"] = payload.stage
        proposal.proposed_changes = updated_changes

    proposal.status = action
    proposal.resolved_at = datetime.datetime.now(datetime.timezone.utc)
    await db.commit()
    return {"status": "ok", "action": action}


STATUS_LABELS: list[tuple[str, str]] = [
    ("lead", "Lead"),
    ("applied", "Applied"),
    ("screening", "Screening"),
    ("assessment", "Assessment / OA"),
    ("interviewing", "Interviewing"),
    ("offer", "Offer"),
    ("no_reply", "No reply"),
    ("closed", "Closed by company"),
    ("rejected", "Rejected"),
    ("withdrawn", "Withdrawn"),
]

OFFER_EVENT_TYPES = {"offer_received", "offer_accepted", "offer_declined"}
INTERVIEW_EVENT_TYPES = {"interview_scheduled", "interview_completed"} | OFFER_EVENT_TYPES
TECH_EVENT_TYPES = {"technical_assessment_assigned", "technical_assessment_submitted"} | INTERVIEW_EVENT_TYPES
SCREEN_EVENT_TYPES = {"screening_invitation", "screening_scheduled"} | TECH_EVENT_TYPES


@router.get("/analytics/funnel", response_model=PipelineAnalyticsDTO)
async def get_pipeline_analytics(
    session: dict = Depends(require_authenticated_owner),
    db: AsyncSession = Depends(get_db_session),
):
    """Returns deterministic Option S1 pipeline analytics, cumulative funnel, source yield, stale watchlist, and daily briefing."""
    stmt = select(Opportunity).options(
        selectinload(Opportunity.company),
        selectinload(Opportunity.events),
        selectinload(Opportunity.milestones),
        selectinload(Opportunity.follow_ups),
    )
    opps = (await db.execute(stmt)).scalars().all()

    pending_reviews_count = (
        await db.execute(
            select(func.count(ReviewProposal.id)).where(ReviewProposal.status == "pending")
        )
    ).scalar() or 0

    now = datetime.datetime.now(datetime.timezone.utc)
    today = await _resolve_owner_today(db, now)

    total = len(opps)
    active_pipeline = 0
    applications_count = 0
    leads_count = 0
    active_interviews_count = 0
    upcoming_interviews_count = 0
    offers_count = 0
    rejected_count = 0
    withdrawn_count = 0
    no_reply_count = 0
    closed_count = 0
    pending_follow_ups_count = 0
    overdue_follow_ups_count = 0

    reached_screen_total = 0
    reached_tech_total = 0
    reached_interview_total = 0
    reached_offer_total = 0

    status_counts: dict[str, int] = {key: 0 for key, _ in STATUS_LABELS}
    source_acc: dict[str, dict[str, int]] = {
        "application": {"total": 0, "active": 0, "screen": 0, "interview": 0, "offer": 0},
        "lead": {"total": 0, "active": 0, "screen": 0, "interview": 0, "offer": 0},
    }

    stale_items: list[StaleOpportunityDTO] = []
    upcoming_milestones: list[BriefingMilestoneDTO] = []
    priority_follow_ups: list[BriefingFollowUpDTO] = []
    activity_items: list[BriefingActivityDTO] = []

    sankey_node_counts: dict[str, int] = {}
    sankey_edge_counts: dict[tuple[str, str], int] = {}

    for opp in opps:
        status_counts[opp.status] = status_counts.get(opp.status, 0) + 1
        is_active = opp.status not in INACTIVE_STAGES
        stage = stage_of(opp)  # How far a silent application got still counts in the funnel
        if is_active:
            active_pipeline += 1
        if opp.opportunity_type == "lead":
            leads_count += 1
        else:
            applications_count += 1

        if opp.status in {"screening", "assessment", "interviewing"}:
            active_interviews_count += 1
        if opp.status == "offer":
            offers_count += 1
        elif opp.status == "rejected":
            rejected_count += 1
        elif opp.status == "withdrawn":
            withdrawn_count += 1
        elif opp.status == NO_REPLY:
            no_reply_count += 1
        elif opp.status == "closed":
            closed_count += 1

        event_types = {e.event_type for e in opp.events}
        has_offer = stage == "offer" or bool(event_types & OFFER_EVENT_TYPES)
        has_interview = has_offer or stage == "interviewing" or bool(event_types & INTERVIEW_EVENT_TYPES)
        has_tech = has_interview or stage == "assessment" or bool(event_types & TECH_EVENT_TYPES)
        has_screen = has_tech or stage == "screening" or bool(event_types & SCREEN_EVENT_TYPES)

        if has_screen:
            reached_screen_total += 1
        if has_tech:
            reached_tech_total += 1
        if has_interview:
            reached_interview_total += 1
        if has_offer:
            reached_offer_total += 1

        src_key = "lead" if opp.opportunity_type == "lead" else "application"
        source_acc[src_key]["total"] += 1
        if is_active:
            source_acc[src_key]["active"] += 1
        if has_screen:
            source_acc[src_key]["screen"] += 1
        if has_interview:
            source_acc[src_key]["interview"] += 1
        if has_offer:
            source_acc[src_key]["offer"] += 1

        last_activity_at = opp.updated_at
        if opp.events:
            latest_event_at = max(e.occurred_at for e in opp.events)
            last_activity_at = latest_event_at
        if last_activity_at.tzinfo is None:
            last_activity_at = last_activity_at.replace(tzinfo=datetime.timezone.utc)

        days_idle = max(0, (now - last_activity_at).days)
        if opp.status in {"lead", "applied", "screening", "assessment"} and days_idle >= 14:
            stale_items.append(
                StaleOpportunityDTO(
                    id=opp.id,
                    company_name=opp.company.name,
                    role_title=opp.role_title,
                    status=opp.status,
                    days_since_activity=days_idle,
                    last_activity_at=last_activity_at,
                )
            )

        # Build exact, flow-conserving Sankey DAG path for this opportunity
        entry_node = "entry_lead" if opp.opportunity_type == "lead" else "entry_applied"
        visited_screen = stage == "screening" or bool(
            event_types & {"screening_invitation", "screening_scheduled"}
        )
        visited_assessment = stage == "assessment" or bool(
            event_types & {"technical_assessment_assigned", "technical_assessment_submitted"}
        )
        visited_interview = stage == "interviewing" or bool(
            event_types & {"interview_scheduled", "interview_completed"}
        )

        if opp.status == "offer":
            outcome_node = "outcome_offer"
        elif opp.status == "rejected":
            outcome_node = "outcome_rejected"
        elif opp.status == "withdrawn":
            outcome_node = "outcome_withdrawn"
        elif opp.status == "closed":
            outcome_node = "outcome_closed"
        elif opp.status == NO_REPLY:
            outcome_node = "outcome_no_reply"
        else:
            outcome_node = "outcome_active"

        path: list[str] = [entry_node]
        if visited_screen:
            path.append("stage_screen")
        if visited_assessment:
            path.append("stage_assessment")
        if visited_interview:
            path.append("stage_interview")
        path.append(outcome_node)

        for node_id in path:
            sankey_node_counts[node_id] = sankey_node_counts.get(node_id, 0) + 1
        for src_id, dst_id in zip(path, path[1:]):
            sankey_edge_counts[(src_id, dst_id)] = sankey_edge_counts.get((src_id, dst_id), 0) + 1

        for m in opp.milestones:
            if _is_upcoming_milestone(m, opp.status, now, today):
                if m.milestone_type == "interview":
                    upcoming_interviews_count += 1
                upcoming_milestones.append(
                    BriefingMilestoneDTO(
                        id=m.id,
                        opportunity_id=opp.id,
                        company_name=opp.company.name,
                        role_title=opp.role_title,
                        title=m.title,
                        milestone_type=m.milestone_type,
                        round_category=m.round_category,
                        scheduled_at=m.scheduled_at,
                        scheduled_date=m.scheduled_date,
                        is_time_uncertain=m.is_time_uncertain,
                        meeting_url=m.meeting_url,
                    )
                )

        for f in opp.follow_ups:
            if f.status == "pending":
                pending_follow_ups_count += 1
                is_overdue = f.due_date < today
                if is_overdue:
                    overdue_follow_ups_count += 1
                priority_follow_ups.append(
                    BriefingFollowUpDTO(
                        id=f.id,
                        opportunity_id=opp.id,
                        company_name=opp.company.name,
                        role_title=opp.role_title,
                        title=f.title,
                        due_date=f.due_date,
                        is_overdue=is_overdue,
                    )
                )

        for e in opp.events:
            activity_items.append(
                BriefingActivityDTO(
                    id=e.id,
                    opportunity_id=opp.id,
                    company_name=opp.company.name,
                    role_title=opp.role_title,
                    event_type=e.event_type,
                    summary=e.summary,
                    occurred_at=e.occurred_at,
                )
            )

    def safe_ratio(num: int, den: int) -> float:
        return round(num / den, 4) if den > 0 else 0.0

    raw_funnel = [
        ("tracked", "Tracked Opportunities", total),
        ("screening", "Reached Screen", reached_screen_total),
        ("technical", "Assessment / Tech", reached_tech_total),
        ("interviewing", "Interview Rounds", reached_interview_total),
        ("offer", "Offers Received", reached_offer_total),
    ]
    funnel_stages: list[FunnelStageDTO] = []
    prev_count = total
    for idx, (key, label, count) in enumerate(raw_funnel):
        funnel_stages.append(
            FunnelStageDTO(
                key=key,
                label=label,
                count=count,
                conversion_from_total=safe_ratio(count, total),
                conversion_from_previous=1.0 if idx == 0 and total > 0 else safe_ratio(count, prev_count),
            )
        )
        prev_count = count

    status_distribution = [
        StatusCountDTO(status=key, label=label, count=status_counts.get(key, 0))
        for key, label in STATUS_LABELS
    ]

    source_yield = [
        SourceYieldDTO(
            opportunity_type="application",
            label="Direct Applications",
            total=source_acc["application"]["total"],
            active=source_acc["application"]["active"],
            reached_screen=source_acc["application"]["screen"],
            reached_interview=source_acc["application"]["interview"],
            offers=source_acc["application"]["offer"],
            screen_rate=safe_ratio(source_acc["application"]["screen"], source_acc["application"]["total"]),
            offer_rate=safe_ratio(source_acc["application"]["offer"], source_acc["application"]["total"]),
        ),
        SourceYieldDTO(
            opportunity_type="lead",
            label="Recruiter Outreach",
            total=source_acc["lead"]["total"],
            active=source_acc["lead"]["active"],
            reached_screen=source_acc["lead"]["screen"],
            reached_interview=source_acc["lead"]["interview"],
            offers=source_acc["lead"]["offer"],
            screen_rate=safe_ratio(source_acc["lead"]["screen"], source_acc["lead"]["total"]),
            offer_rate=safe_ratio(source_acc["lead"]["offer"], source_acc["lead"]["total"]),
        ),
    ]

    stale_items.sort(key=lambda item: item.days_since_activity, reverse=True)

    def milestone_sort_key(item: BriefingMilestoneDTO) -> tuple[int, str, str]:
        if item.scheduled_at:
            dt = item.scheduled_at
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=datetime.timezone.utc)
            else:
                dt = dt.astimezone(datetime.timezone.utc)
            return (0, dt.isoformat(), item.title)
        if item.scheduled_date:
            return (0, f"{item.scheduled_date.isoformat()}T23:59:59+00:00", item.title)
        return (1, "", item.title)

    upcoming_milestones.sort(key=milestone_sort_key)
    priority_follow_ups.sort(key=lambda item: item.due_date)
    activity_items.sort(key=lambda item: item.occurred_at, reverse=True)

    sankey_catalog: list[tuple[str, str, int, str, str | None]] = [
        ("entry_applied", "Direct Applications", 0, "neutral", "/opportunities?type=application"),
        ("entry_lead", "Recruiter Outreach", 0, "primary", "/opportunities?type=lead"),
        ("stage_screen", "Phone Screen", 1, "primary", "/opportunities?status=screening"),
        ("stage_assessment", "Assessment / OA", 2, "primary", "/opportunities?status=assessment"),
        ("stage_interview", "Interview Loop", 3, "interview", "/opportunities?status=interviewing"),
        ("outcome_active", "In Progress", 4, "neutral", "/opportunities?status=active"),
        ("outcome_offer", "Offers Received", 4, "offer", "/opportunities?status=offer"),
        ("outcome_no_reply", "No reply", 4, "warning", "/opportunities?status=no_reply"),
        ("outcome_closed", "Closed by company", 4, "muted", "/opportunities?status=closed"),
        ("outcome_rejected", "Rejected", 4, "danger", "/opportunities?status=rejected"),
        ("outcome_withdrawn", "Withdrawn", 4, "muted", "/opportunities?status=withdrawn"),
    ]
    sankey_nodes = [
        SankeyNodeDTO(
            id=node_id,
            label=label,
            column=column,
            count=sankey_node_counts[node_id],
            tone=tone,
            filter_href=filter_href,
        )
        for node_id, label, column, tone, filter_href in sankey_catalog
        if sankey_node_counts.get(node_id, 0) > 0
    ]
    sankey_links = [
        SankeyLinkDTO(source=src_id, target=dst_id, value=value)
        for (src_id, dst_id), value in sorted(sankey_edge_counts.items())
        if value > 0
    ]

    return PipelineAnalyticsDTO(
        summary=AnalyticsSummaryDTO(
            total_opportunities=total,
            active_pipeline=active_pipeline,
            applications_count=applications_count,
            leads_count=leads_count,
            active_interviews_count=active_interviews_count,
            upcoming_interviews_count=upcoming_interviews_count,
            offers_count=offers_count,
            rejected_count=rejected_count,
            withdrawn_count=withdrawn_count,
            no_reply_count=no_reply_count,
            closed_count=closed_count,
            pending_follow_ups_count=pending_follow_ups_count,
            overdue_follow_ups_count=overdue_follow_ups_count,
            pending_reviews_count=pending_reviews_count,
            screen_rate=safe_ratio(reached_screen_total, total),
            interview_rate=safe_ratio(reached_interview_total, total),
            offer_rate=safe_ratio(offers_count, total),
        ),
        funnel_stages=funnel_stages,
        status_distribution=status_distribution,
        source_yield=source_yield,
        stale_opportunities=stale_items[:8],
        upcoming_milestones=upcoming_milestones[:6],
        priority_follow_ups=priority_follow_ups[:6],
        recent_activity=activity_items[:6],
        sankey_nodes=sankey_nodes,
        sankey_links=sankey_links,
        channels=[ChannelStatsDTO.model_validate(c) for c in await load_channel_stats(db)],
    )
