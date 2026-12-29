"""Daily brief, follow-ups, drafts and calendar links."""

import datetime
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_authenticated_owner
from app.core.clock import resolve_owner_timezone
from app.db.session import get_db_session
from app.models.auth import InstallationState
from app.models.career import FollowUpTask, Milestone, Opportunity, OpportunityEvent
from app.models.mailbox import EmailMessage, MailboxAccount
from app.models.planner import BriefActionState, CalendarEvent
from app.schemas.planner import (
    BriefActionRequest,
    BriefDTO,
    BriefExportDTO,
    DraftDTO,
    DraftRequest,
    LinkEventRequest,
    MuteRequest,
    NudgeDTO,
    RecapDTO,
    SnoozeRequest,
)
from app.services.ai_pause import get_pause, start_pause
from app.services.brief import REPLY_LIKE_TASK, build_brief, build_recap, nudge_title, render_markdown
from app.services.calendar_sync import link_event
from app.services.drafts import build_draft, gmail_thread_url
from app.services.nudges import Nudge, load_nudges, load_situations
from app.services.opportunity_actions import add_event, record_outcome, reopen_milestone
from app.services.senders import name_of
from app.services.statuses import apply_contact, stage_of

router = APIRouter(prefix="/api", tags=["planner"], dependencies=[Depends(require_authenticated_owner)])


async def _account(db: AsyncSession) -> str | None:
    return (await db.execute(select(MailboxAccount.email_address).limit(1))).scalar_one_or_none()


async def _owner_name(db: AsyncSession) -> str:
    """The name from Settings, or the one the owner's own emails are sent with."""
    stored = (await db.execute(select(InstallationState.owner_name).limit(1))).scalar_one_or_none()
    if stored:
        return stored
    sender = (
        await db.execute(
            select(EmailMessage.sender)
            .where(EmailMessage.direction == "outbound")
            .order_by(EmailMessage.sent_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    return name_of(sender or "")


async def _opportunity(db: AsyncSession, opportunity_id: uuid.UUID) -> Opportunity:
    opportunity = await db.get(Opportunity, opportunity_id)
    if opportunity is None:
        raise HTTPException(status_code=404, detail="Opportunity not found")
    return opportunity


def _nudge_dto(nudge: Nudge, account: str | None) -> NudgeDTO:
    dto = NudgeDTO.model_validate(nudge)
    dto.thread_url = gmail_thread_url(nudge.thread_id, account)
    return dto


@router.get("/brief", response_model=BriefDTO)
async def get_brief(db: AsyncSession = Depends(get_db_session)):
    """Today's list, schedule, yesterday's recap and this week's numbers."""
    return BriefDTO.model_validate(await build_brief(db))


@router.get("/brief/recap", response_model=RecapDTO)
async def get_recap(
    day: datetime.date = Query(..., description="Calendar day in the owner's timezone"),
    db: AsyncSession = Depends(get_db_session),
):
    """What happened on any day."""
    return RecapDTO.model_validate(await build_recap(db, day, await resolve_owner_timezone(db)))


@router.get("/brief/export", response_model=BriefExportDTO)
async def export_brief(
    private: bool = Query(True, description="False leaves out companies, people and roles"),
    db: AsyncSession = Depends(get_db_session),
):
    """The brief as Markdown, for Notion, chat or sharing."""
    brief = await build_brief(db)
    return BriefExportDTO(markdown=render_markdown(brief, await resolve_owner_timezone(db), private=private))


@router.post("/brief/actions")
async def decide_action(payload: BriefActionRequest, db: AsyncSession = Depends(get_db_session)):
    """Mark an item done, dismiss it, snooze it or bring it back."""
    if payload.action == "snoozed" and payload.until is None:
        raise HTTPException(status_code=422, detail="Choose a date to snooze until")
    kind, _, reference = payload.key.partition(":")
    state = await db.get(BriefActionState, payload.key)

    if payload.action == "reopen":
        await _undo(db, kind, reference, state)
        if state:
            await db.delete(state)
        await db.commit()
        return {"status": "ok", "action": payload.action}

    # Some items stand for a record, which must change with them
    if kind == "task" and payload.action in ("done", "dismissed"):
        task = await _by_reference(db, FollowUpTask, reference)
        if task is None:
            raise HTTPException(status_code=404, detail="Task not found")
        task.status = "completed" if payload.action == "done" else "dismissed"
    elif kind == "deadline" and payload.action == "done":
        milestone = await _by_reference(db, Milestone, reference)
        if milestone is None:
            raise HTTPException(status_code=404, detail="Deadline not found")
        await record_outcome(db, milestone, "submitted", None)
        state = await db.get(BriefActionState, payload.key)  # record_outcome may have just added it
    elif kind == "nudge" and payload.action == "done":
        opportunity = await _by_reference(db, Opportunity, reference)
        if opportunity is None:
            raise HTTPException(status_code=404, detail="Opportunity not found")
        await _record_sent(db, opportunity)
        await db.commit()
        return {"status": "ok", "action": payload.action}

    if kind == "nudge" and payload.action == "snoozed":
        opportunity = await _by_reference(db, Opportunity, reference)
        if opportunity:
            opportunity.snoozed_until = payload.until  # The Follow-ups page must agree

    if state is None:
        state = BriefActionState(key=payload.key, status=payload.action)
        db.add(state)
    state.status = payload.action
    state.snoozed_until = payload.until if payload.action == "snoozed" else None
    state.title = payload.title or state.title
    state.updated_at = datetime.datetime.now(datetime.timezone.utc)
    await db.commit()
    return {"status": "ok", "action": payload.action}


async def _undo(db: AsyncSession, kind: str, reference: str, state: BriefActionState | None) -> None:
    """Take back what marking an item as done changed."""
    if kind == "task":
        task = await _by_reference(db, FollowUpTask, reference)
        if task:
            task.status = "pending"
    elif kind in ("deadline", "log"):
        milestone = await _by_reference(db, Milestone, reference)
        if milestone and milestone.outcome is not None:
            await reopen_milestone(db, milestone)
    elif kind == "nudge":
        opportunity = await _by_reference(db, Opportunity, reference)
        if opportunity:
            opportunity.snoozed_until = None
    elif kind == "sent":
        event = await _by_reference(db, OpportunityEvent, reference)
        if event and event.event_type == "follow_up_sent":
            await db.delete(event)
        if state and state.closed_task_ids:
            await db.execute(
                update(FollowUpTask)
                .where(FollowUpTask.id.in_(state.closed_task_ids), FollowUpTask.status == "completed")
                .values(status="pending")
            )


async def _record_sent(db: AsyncSession, opportunity: Opportunity) -> None:
    """Log a follow-up as sent, and settle the open tasks that asked for a reply."""
    now = datetime.datetime.now(datetime.timezone.utc)
    nudges = await load_nudges(db, now, await resolve_owner_timezone(db), [opportunity.id])
    title = nudge_title(nudges[0]) if nudges else "Follow-up"
    event = add_event(db, opportunity.id, "follow_up_sent", f"You marked this as sent: {title}", now)
    apply_contact(opportunity, stage_of(opportunity), now, now)
    opportunity.snoozed_until = None
    tasks = (
        await db.execute(
            select(FollowUpTask).where(
                FollowUpTask.opportunity_id == opportunity.id, FollowUpTask.status == "pending"
            )
        )
    ).scalars().all()
    settled = [task for task in tasks if REPLY_LIKE_TASK.search(task.title)]
    for task in settled:
        task.status = "completed"
    await db.flush()
    db.add(
        BriefActionState(
            key=f"sent:{event.id}", status="done", title=title, closed_task_ids=[task.id for task in settled]
        )
    )


async def _by_reference(db: AsyncSession, model, reference: str):
    try:
        return await db.get(model, uuid.UUID(reference.split(":")[0]))
    except ValueError:
        raise HTTPException(status_code=422, detail="This item can no longer be found")


@router.get("/nudges", response_model=list[NudgeDTO])
async def list_nudges(db: AsyncSession = Depends(get_db_session)):
    """Every open conversation with the next follow-up date and reason."""
    now = datetime.datetime.now(datetime.timezone.utc)
    account = await _account(db)
    return [_nudge_dto(n, account) for n in await load_nudges(db, now, await resolve_owner_timezone(db))]


@router.post("/nudges/{opportunity_id}/draft", response_model=DraftDTO)
async def draft_follow_up(
    opportunity_id: uuid.UUID, payload: DraftRequest, db: AsyncSession = Depends(get_db_session)
):
    """Write a follow-up. Relayn only drafts it: sending always happens in the owner's Gmail."""
    opportunity = await _opportunity(db, opportunity_id)
    now = datetime.datetime.now(datetime.timezone.utc)
    tz = await resolve_owner_timezone(db)
    today = now.astimezone(tz).date()
    nudges = await load_nudges(db, now, tz, [opportunity_id])
    situations = await load_situations(db, [opportunity_id])
    if nudges:
        nudge = nudges[0]
    else:
        await db.refresh(opportunity, ["company"])
        nudge = Nudge(
            state="now",
            kind="follow_up",
            due_on=today,
            reason="You asked for a draft.",
            priority=0,
            opportunity_id=opportunity.id,
            company_name=opportunity.company.name,
            role_title=opportunity.role_title,
            status=opportunity.status,
        )
        contacts = [c for c in (situations[0][1].contacts if situations else []) if not c.is_excluded]
        nudge.contact = contacts[0] if contacts else None
    if payload.kind:
        nudge.kind = payload.kind
    pause = await get_pause(db, now) if payload.use_ai else None
    draft = await build_draft(
        nudge,
        situations[0][1].messages if situations else [],
        owner_name=await _owner_name(db),
        account=await _account(db),
        tz=tz,
        today=today,
        use_ai=payload.use_ai and pause is None,
    )
    if draft.rate_limit:
        # The worker must stop too, instead of finding the same limit with its next email
        pause = (await start_pause(db, draft.rate_limit, now), draft.rate_limit.is_daily)
        await db.commit()
    if pause:
        until = f"{pause[0].astimezone(tz):%d %b, %H:%M}"
        draft.notice = f"Gemini's limit is reached until {until}, so this is the standard draft."
    return DraftDTO.model_validate(draft)


@router.post("/nudges/{opportunity_id}/sent")
async def mark_follow_up_sent(opportunity_id: uuid.UUID, db: AsyncSession = Depends(get_db_session)):
    """Record that a follow-up was sent, which restarts the waiting time straight away."""
    opportunity = await _opportunity(db, opportunity_id)
    await _record_sent(db, opportunity)
    await db.commit()
    return {"status": "ok"}


@router.post("/nudges/{opportunity_id}/snooze")
async def snooze_follow_up(
    opportunity_id: uuid.UUID, payload: SnoozeRequest, db: AsyncSession = Depends(get_db_session)
):
    opportunity = await _opportunity(db, opportunity_id)
    opportunity.snoozed_until = payload.until
    await db.commit()
    return {"status": "ok", "snoozed_until": payload.until}


@router.post("/nudges/{opportunity_id}/mute")
async def mute_follow_ups(
    opportunity_id: uuid.UUID, payload: MuteRequest, db: AsyncSession = Depends(get_db_session)
):
    """Stop or resume follow-up reminders for one opportunity."""
    opportunity = await _opportunity(db, opportunity_id)
    opportunity.nudges_muted = payload.muted
    await db.commit()
    return {"status": "ok", "muted": payload.muted}


@router.post("/calendar/events/{event_id}/link")
async def link_calendar_event(
    event_id: uuid.UUID, payload: LinkEventRequest, db: AsyncSession = Depends(get_db_session)
):
    """Tell Relayn which opportunity a calendar event belongs to."""
    event = await db.get(CalendarEvent, event_id)
    if event is None:
        raise HTTPException(status_code=404, detail="Calendar event not found")
    opportunity = await _opportunity(db, payload.opportunity_id)
    await link_event(db, event, opportunity, await resolve_owner_timezone(db))
    await db.commit()
    return {"status": "ok"}
