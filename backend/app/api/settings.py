from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_authenticated_owner
from app.auth.google_oauth import CALENDAR_READONLY_SCOPE
from app.core.config import settings
from app.db.session import get_db_session
from app.jobs.repository import JobRepository
from app.models.auth import InstallationState
from app.models.career import (
    Company,
    Contact,
    FollowUpTask,
    Milestone,
    Opportunity,
    OpportunityContact,
    OpportunityEvent,
    ReviewProposal,
)
from app.models.mailbox import EmailMessage, MailboxAccount
from app.models.planner import BriefActionState, CalendarEvent
from app.schemas.settings import (
    LifecycleActionResponse,
    SettingsResponse,
    UpdateSettingsRequest,
)

router = APIRouter(prefix="/api/settings", tags=["settings"])


def _build_settings_response(
    state: InstallationState | None,
    mailbox: MailboxAccount | None,
) -> SettingsResponse:
    ai_provider = settings.AI_PROVIDER
    has_gemini_key = bool(settings.GEMINI_API_KEY)
    ai_model = settings.GEMINI_MODEL if ai_provider == "gemini" else "deterministic-fixtures"
    return SettingsResponse(
        timezone=state.timezone if state else settings.RELAYN_TIMEZONE,
        is_demo_mode=state.is_demo_mode if state else False,
        is_setup_completed=state.is_setup_completed if state else True,
        mailbox_email=mailbox.email_address if mailbox else None,
        sync_status=mailbox.sync_status if mailbox and settings.MAIL_READER == "relayn" else "idle",
        has_google_credentials=bool(mailbox and mailbox.encrypted_credentials),
        google_oauth_configured=bool(settings.GOOGLE_CLIENT_ID and settings.GOOGLE_CLIENT_SECRET),
        mail_reader=settings.MAIL_READER,
        ai_provider=ai_provider,
        ai_model=ai_model,
        ai_framework="pydantic-ai",
        has_gemini_api_key=has_gemini_key,
        has_calendar_access=bool(
            mailbox and mailbox.encrypted_credentials and CALENDAR_READONLY_SCOPE in (mailbox.scopes or [])
        ),
        calendar_synced_at=mailbox.calendar_synced_at if mailbox else None,
        calendar_error=mailbox.calendar_error if mailbox else None,
        owner_name=state.owner_name if state else None,
        weekly_outreach_goal=state.weekly_outreach_goal if state else None,
        weekly_application_goal=state.weekly_application_goal if state else None,
    )


@router.get("", response_model=SettingsResponse)
async def get_settings(
    session: dict = Depends(require_authenticated_owner),
    db: AsyncSession = Depends(get_db_session),
):
    """Returns owner preferences, timezone, and mailbox connection status."""
    state_res = await db.execute(select(InstallationState).where(InstallationState.id == 1))
    state = state_res.scalar_one_or_none()

    mb_res = await db.execute(select(MailboxAccount).limit(1))
    mailbox = mb_res.scalar_one_or_none()

    return _build_settings_response(state, mailbox)


@router.patch("", response_model=SettingsResponse)
async def update_settings(
    payload: UpdateSettingsRequest,
    session: dict = Depends(require_authenticated_owner),
    db: AsyncSession = Depends(get_db_session),
):
    """Updates owner preferences (timezone, demo mode toggle)."""
    state_res = await db.execute(select(InstallationState).where(InstallationState.id == 1))
    state = state_res.scalar_one_or_none()
    if not state:
        state = InstallationState(id=1)
        db.add(state)

    if payload.timezone is not None:
        tz_name = payload.timezone.strip()
        try:
            ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=f"Invalid IANA timezone: {tz_name}",
            )
        state.timezone = tz_name

    if payload.is_demo_mode is not None:
        state.is_demo_mode = payload.is_demo_mode

    # These can also be cleared, so an explicit null differs from a missing field
    if "owner_name" in payload.model_fields_set:
        state.owner_name = (payload.owner_name or "").strip() or None
    if "weekly_outreach_goal" in payload.model_fields_set:
        state.weekly_outreach_goal = payload.weekly_outreach_goal or None
    if "weekly_application_goal" in payload.model_fields_set:
        state.weekly_application_goal = payload.weekly_application_goal or None

    await db.commit()
    await db.refresh(state)

    mb_res = await db.execute(select(MailboxAccount).limit(1))
    mailbox = mb_res.scalar_one_or_none()

    return _build_settings_response(state, mailbox)


@router.post("/disconnect", response_model=LifecycleActionResponse)
async def disconnect_mailbox(
    session: dict = Depends(require_authenticated_owner),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Disconnects Gmail mailbox:
    - Removes stored encrypted Google tokens and resets to disconnected state.
    - Preserves all imported messages, career opportunities, events, and tasks.
    """
    mb_res = await db.execute(select(MailboxAccount).limit(1))
    mailbox = mb_res.scalar_one_or_none()

    if mailbox:
        mailbox.encrypted_credentials = None
        mailbox.sync_status = "disconnected"
        mailbox.sync_error = None
        mailbox.scopes = []
        mailbox.calendar_error = None
        await db.commit()

    return LifecycleActionResponse(
        message="Mailbox disconnected successfully. Your existing career records remain saved.",
        status="disconnected",
    )


@router.post("/purge", response_model=LifecycleActionResponse)
async def purge_all_data(
    session: dict = Depends(require_authenticated_owner),
    db: AsyncSession = Depends(get_db_session),
):
    """
    Full data purge:
    - Increments mailbox generation counter to fence out any in-flight background worker jobs.
    - Purges all opportunities, companies, contacts, milestones, follow-ups, and raw email messages.
    - Preserves local owner master password and app settings.
    """
    mb_res = await db.execute(select(MailboxAccount).limit(1))
    mailbox = mb_res.scalar_one_or_none()

    # 1. Generation fencing: Cancel all in-flight or queued background jobs
    new_gen = 2
    if mailbox:
        mailbox.generation += 1
        new_gen = mailbox.generation
        mailbox.last_history_id = None
        mailbox.last_synced_at = None
        mailbox.calendar_synced_at = None
        mailbox.sync_status = "idle"
        mailbox.sync_error = None

    repo = JobRepository(db)
    await repo.cancel_generation(new_gen)

    # 2. Delete all domain records cleanly
    await db.execute(delete(BriefActionState))
    await db.execute(delete(CalendarEvent))
    await db.execute(delete(ReviewProposal))
    await db.execute(delete(FollowUpTask))
    await db.execute(delete(Milestone))
    await db.execute(delete(OpportunityEvent))
    await db.execute(delete(OpportunityContact))
    await db.execute(delete(Opportunity))
    await db.execute(delete(Contact))
    await db.execute(delete(Company))
    await db.execute(delete(EmailMessage))

    await db.commit()

    return LifecycleActionResponse(
        message="All career data, opportunities, and imported emails have been purged successfully.",
        status="purged",
    )
