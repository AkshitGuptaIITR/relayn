from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_authenticated_owner
from app.core.config import settings
from app.db.session import get_db_session
from app.models.jobs import Job
from app.models.mailbox import EmailMessage, MailboxAccount
from app.schemas.sync import JobStatusResponse, SyncTriggerResponse
from app.services.ai_pause import end_pause
from app.services.calendar_sync import CalendarSyncService
from app.services.sync import MailboxSyncService

router = APIRouter(prefix="/api/sync", tags=["sync"])


@router.post("/trigger", response_model=SyncTriggerResponse)
async def trigger_sync(
    session: dict = Depends(require_authenticated_owner),
    db: AsyncSession = Depends(get_db_session),
):
    """Manually triggers mailbox sync and enqueues email processing jobs."""
    sync_service = MailboxSyncService()
    try:
        new_count = await sync_service.sync_mailbox(
            trigger="manual_trigger",
            drain_all=True,
        )
        try:
            await CalendarSyncService().sync_calendar()
        except Exception:
            # The reason is stored on the mailbox and shown on the Today page; the emails are in
            pass
        if settings.MAIL_READER == "claude":
            return SyncTriggerResponse(
                message="Claude reads your mail, so Relayn did not fetch anything. Ask Claude to check your job mail.",
                new_messages=0,
            )
        return SyncTriggerResponse(
            message=f"Mailbox sync completed successfully. Ingested {new_count} new messages.",
            new_messages=new_count,
        )
    except Exception as e:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Mailbox sync failed: {e}",
        )


@router.get("/status", response_model=JobStatusResponse)
async def get_sync_and_job_status(
    session: dict = Depends(require_authenticated_owner),
    db: AsyncSession = Depends(get_db_session),
):
    """Returns current sync status and background job queue counts."""
    # 1. Mailbox status
    mb_stmt = select(MailboxAccount).limit(1)
    mb_res = await db.execute(mb_stmt)
    mailbox = mb_res.scalar_one_or_none()

    # 2. Total messages
    msg_stmt = select(func.count(EmailMessage.id))
    msg_count = (await db.execute(msg_stmt)).scalar() or 0

    # 3. Job status counts
    jobs_stmt = select(Job.status, func.count(Job.id)).group_by(Job.status)
    jobs_res = await db.execute(jobs_stmt)
    status_counts = dict(jobs_res.fetchall())

    return JobStatusResponse(
        # Relayn's own connection does not matter while Claude reads the mail
        sync_status=mailbox.sync_status if mailbox and settings.MAIL_READER == "relayn" else "idle",
        last_synced_at=mailbox.last_synced_at if mailbox else None,
        last_history_id=mailbox.last_history_id if mailbox else None,
        sync_error=mailbox.sync_error if mailbox and settings.MAIL_READER == "relayn" else None,
        queued_jobs=status_counts.get("queued", 0),
        running_jobs=status_counts.get("running", 0),
        completed_jobs=status_counts.get("completed", 0),
        failed_jobs=status_counts.get("failed", 0),
        total_messages=msg_count,
    )


@router.post("/retry-failed")
async def retry_failed_jobs(
    session: dict = Depends(require_authenticated_owner),
    db: AsyncSession = Depends(get_db_session),
):
    """Re-queues all failed background jobs for immediate worker processing."""
    stmt = (
        update(Job)
        .where(Job.status == "failed")
        .values(status="queued", attempts=0, run_after=None, last_error=None, lease_token=None, leased_until=None)
    )
    res = await db.execute(stmt)
    await end_pause(db)
    await db.commit()
    retried = res.rowcount or 0
    return {"message": f"Re-queued {retried} failed job(s).", "retried": retried}


@router.post("/resume-ai")
async def resume_ai(
    session: dict = Depends(require_authenticated_owner),
    db: AsyncSession = Depends(get_db_session),
):
    """End the pause after a Gemini limit now, for example after changing the plan."""
    await end_pause(db)
    await db.commit()
    return {"message": "Reading emails continues."}
