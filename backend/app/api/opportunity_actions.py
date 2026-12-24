"""Owner edits that go beyond changing a field: add, merge, log contact, rounds and outcomes."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_authenticated_owner
from app.core.clock import resolve_owner_timezone
from app.db.session import get_db_session
from app.models.career import Milestone, Opportunity, OpportunityContact
from app.schemas.planner import (
    AddContactRequest,
    CreateMilestoneRequest,
    CreateOpportunityRequest,
    ExcludeContactRequest,
    LogContactRequest,
    MergeOpportunityRequest,
    MilestoneOutcomeRequest,
)
from app.services import opportunity_actions as actions

router = APIRouter(
    prefix="/api/career", tags=["career-actions"], dependencies=[Depends(require_authenticated_owner)]
)


async def _load(db: AsyncSession, opportunity_id: uuid.UUID) -> Opportunity:
    opportunity = await db.get(Opportunity, opportunity_id)
    if opportunity is None:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    return opportunity


@router.post("/opportunities", status_code=status.HTTP_201_CREATED)
async def create_opportunity(payload: CreateOpportunityRequest, db: AsyncSession = Depends(get_db_session)):
    opportunity = await actions.create_opportunity(db, payload, await resolve_owner_timezone(db))
    await db.commit()
    return {"id": opportunity.id}


@router.post("/opportunities/{opportunity_id}/merge")
async def merge_opportunity(
    opportunity_id: uuid.UUID, payload: MergeOpportunityRequest, db: AsyncSession = Depends(get_db_session)
):
    """Move the duplicate's history into this opportunity and remove the duplicate."""
    if payload.duplicate_id == opportunity_id:
        raise HTTPException(status_code=422, detail="Choose a different opportunity to merge")
    target = await _load(db, opportunity_id)
    duplicate = await _load(db, payload.duplicate_id)
    await actions.merge_opportunities(db, target, duplicate)
    await db.commit()
    return {"id": opportunity_id}


@router.post("/opportunities/{opportunity_id}/log", status_code=status.HTTP_201_CREATED)
async def log_contact(
    opportunity_id: uuid.UUID, payload: LogContactRequest, db: AsyncSession = Depends(get_db_session)
):
    """Record a LinkedIn message, call or chat that is not in Gmail."""
    opportunity = await _load(db, opportunity_id)
    await actions.log_contact(db, opportunity, payload, await resolve_owner_timezone(db))
    await db.commit()
    return {"status": "ok"}


@router.post("/opportunities/{opportunity_id}/milestones", status_code=status.HTTP_201_CREATED)
async def create_milestone(
    opportunity_id: uuid.UUID, payload: CreateMilestoneRequest, db: AsyncSession = Depends(get_db_session)
):
    if payload.scheduled_at is None and payload.scheduled_date is None:
        raise HTTPException(status_code=422, detail="Choose a date")
    if payload.scheduled_at is not None and payload.scheduled_at.tzinfo is None:
        raise HTTPException(status_code=422, detail="scheduled_at needs a timezone offset")
    milestone = await actions.add_milestone(db, await _load(db, opportunity_id), payload)
    await db.commit()
    return {"id": milestone.id}


@router.post("/milestones/{milestone_id}/outcome")
async def record_outcome(
    milestone_id: uuid.UUID, payload: MilestoneOutcomeRequest, db: AsyncSession = Depends(get_db_session)
):
    """Save how an interview went, or that a deadline was met."""
    milestone = await db.get(Milestone, milestone_id)
    if milestone is None:
        raise HTTPException(status_code=404, detail="Interview or deadline not found")
    await actions.record_outcome(db, milestone, payload.outcome, payload.notes)
    await db.commit()
    return {"status": "ok"}


@router.post("/opportunities/{opportunity_id}/contacts", status_code=status.HTTP_201_CREATED)
async def add_contact(
    opportunity_id: uuid.UUID, payload: AddContactRequest, db: AsyncSession = Depends(get_db_session)
):
    """Add the right person to write to."""
    contact = await actions.add_contact(
        db, await _load(db, opportunity_id), payload.name, payload.email, payload.role
    )
    await db.commit()
    return {"id": contact.id}


@router.patch("/opportunities/{opportunity_id}/contacts/{contact_id}")
async def exclude_contact(
    opportunity_id: uuid.UUID,
    contact_id: uuid.UUID,
    payload: ExcludeContactRequest,
    db: AsyncSession = Depends(get_db_session),
):
    """Mark someone as the wrong person to follow up with for this opportunity."""
    link = await db.get(OpportunityContact, (opportunity_id, contact_id))
    if link is None:
        raise HTTPException(status_code=404, detail="This contact is not linked to the opportunity")
    link.is_excluded = payload.is_excluded
    await db.commit()
    return {"status": "ok", "is_excluded": link.is_excluded}
