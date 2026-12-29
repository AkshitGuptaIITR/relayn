import datetime
from email.utils import parseaddr
import inspect
import logging
from typing import Any
import uuid
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from app.auth.google_oauth import GoogleOAuthService
from app.core.config import settings
from app.db.session import async_session_factory
from app.integrations.mailbox.gateway import SyncResult
from app.integrations.mailbox.gmail import GmailGateway
from app.integrations.mailbox.synthetic import SyntheticMailboxGateway
from app.jobs.repository import JobRepository
from app.models.mailbox import EmailMessage, MailboxAccount

logger = logging.getLogger("relayn.sync")

# With the retry delays in JobRepository, this keeps an email waiting through several hours of AI downtime
PROCESS_EMAIL_MAX_ATTEMPTS = 10


DEMO_MAILBOX_ADDRESS = "demo.owner@relayn.local"


def is_disconnected(mailbox: MailboxAccount) -> bool:
    """True when a real Google account was connected before but its sign-in has been removed."""
    return not mailbox.encrypted_credentials and mailbox.email_address != DEMO_MAILBOX_ADDRESS


def describe_google_error(error: Exception) -> str:
    """Turn the common Google sign-in failures into something the owner can act on."""
    text = str(error)
    lowered = text.lower()
    if "invalid_grant" in lowered or "token has been expired or revoked" in lowered:
        return (
            "Google sign-in has expired. Open Settings and reconnect your account. "
            "(Google ends sign-ins after 7 days while your OAuth app is in testing mode.)"
        )
    if "insufficient" in lowered and "scope" in lowered:
        return "Google did not grant this permission. Open Settings and reconnect your account."
    return text


async def _fetch_gateway_batch(
    gateway: Any,
    after_history_id: str | None,
    limit: int,
    query_override: str | None = None,
    fallback_after_date: datetime.date | None = None,
    page_token: str | None = None,
) -> SyncResult:
    """Invoke gateway.fetch_messages while staying compatible with minimal test stubs."""
    params = inspect.signature(gateway.fetch_messages).parameters
    accepts_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
    kwargs: dict[str, Any] = {
        "after_history_id": after_history_id,
        "limit": limit,
    }
    if query_override is not None and (accepts_var_kw or "query_override" in params):
        kwargs["query_override"] = query_override
    if fallback_after_date is not None and (accepts_var_kw or "fallback_after_date" in params):
        kwargs["fallback_after_date"] = fallback_after_date
    if page_token is not None and (accepts_var_kw or "page_token" in params):
        kwargs["page_token"] = page_token
    return await gateway.fetch_messages(**kwargs)


class MailboxSyncService:
    """
    Orchestrates mailbox synchronization:
    1. Selects either real GmailGateway (if connected with tokens) or SyntheticMailboxGateway.
    2. Fetches new messages from the gateway (draining all pages on resync when enabled).
    3. Persists newly discovered messages into email_messages (deduplicated by gmail_message_id).
    4. Enqueues a process_email job for each new message.
    5. Advances last_history_id and last_synced_at, and updates sync_status.
    """

    def __init__(self, gateway=None):
        self._custom_gateway = gateway

    async def _resolve_gateway(self, mailbox: MailboxAccount, session: AsyncSession):
        if self._custom_gateway:
            return self._custom_gateway

        # If real encrypted Google OAuth credentials exist, use GmailGateway
        if mailbox.encrypted_credentials:
            oauth_service = GoogleOAuthService(session)
            return GmailGateway(mailbox.encrypted_credentials, oauth_service)

        # Fallback to offline synthetic fixture gateway
        return SyntheticMailboxGateway()

    async def sync_mailbox(
        self,
        trigger: str = "manual",
        limit: int = 200,
        query_override: str | None = None,
        advance_cursor: bool = True,
        drain_all: bool = False,
        drain_on_resync: bool = False,
    ) -> int:
        if settings.MAIL_READER == "claude" and self._custom_gateway is None:
            logger.info("Claude reads the mail; skipping mailbox sync.")
            return 0

        async with async_session_factory() as session:
            # 1. Get or create singleton MailboxAccount
            stmt = select(MailboxAccount).limit(1)
            result = await session.execute(stmt)
            mailbox = result.scalar_one_or_none()

            if not mailbox:
                mailbox = MailboxAccount(
                    email_address=DEMO_MAILBOX_ADDRESS,
                    sync_status="idle",
                )
                session.add(mailbox)
                await session.flush()

            if self._custom_gateway is None and is_disconnected(mailbox):
                # Never mix the bundled sample emails into a real owner's records
                logger.info("Gmail is disconnected; skipping mailbox sync.")
                return 0

            mailbox.sync_status = "syncing"
            mailbox.sync_error = None
            await session.commit()
            mailbox_id = mailbox.id
            mailbox_email = (mailbox.email_address or "").strip().lower()
            last_history = mailbox.last_history_id
            last_synced_at = mailbox.last_synced_at
            generation = mailbox.generation

            # last_synced_at is only set once every page is stored. Until then the whole import window is
            # searched again, because Gmail lists newest first and an interrupted import misses old mail.

            # Resolve gateway dynamically based on connection status
            gateway = await self._resolve_gateway(mailbox, session)

        is_resync = bool(last_history or last_synced_at)
        should_drain = drain_all or (drain_on_resync and is_resync)
        fallback_after_date = (
            last_synced_at.astimezone(datetime.timezone.utc).date()
            if (last_synced_at and query_override is None)
            else None
        )

        current_after_history = None if query_override is not None else last_history
        current_page_token: str | None = None
        pending_query_history_id: str | None = None
        seen_page_tokens: set[str] = set()
        seen_history_cursors: set[str] = set()
        new_messages_count = 0

        try:
            # 2. Fetch and persist messages batch-by-batch from resolved gateway
            while True:
                sync_result: SyncResult = await _fetch_gateway_batch(
                    gateway,
                    after_history_id=current_after_history,
                    limit=limit,
                    query_override=query_override,
                    fallback_after_date=fallback_after_date,
                    page_token=current_page_token,
                )

                async with async_session_factory() as session:
                    repo = JobRepository(session)

                    for msg_data in sync_result.messages:
                        # Determine direction from gateway labels or sender address match
                        sender_addr = parseaddr(msg_data.sender)[1].strip().lower()
                        direction = msg_data.direction
                        if direction == "inbound" and mailbox_email and sender_addr == mailbox_email:
                            direction = "outbound"

                        # Insert the raw email. A concurrent sync may already have stored it, so conflicts
                        # are skipped instead of failing the whole batch.
                        insert_stmt = pg_insert(EmailMessage).values(
                            id=uuid.uuid4(),
                            mailbox_id=mailbox_id,
                            gmail_message_id=msg_data.gmail_message_id,
                            gmail_thread_id=msg_data.gmail_thread_id,
                            history_id=msg_data.history_id,
                            direction=direction,
                            label_ids=msg_data.label_ids,
                            sender=msg_data.sender,
                            recipients=msg_data.recipients,
                            subject=msg_data.subject,
                            sent_at=msg_data.sent_at,
                            snippet=msg_data.snippet,
                            body_plain=msg_data.body_plain,
                            generation=generation,
                        ).on_conflict_do_nothing(index_elements=["gmail_message_id"]).returning(EmailMessage.id)
                        email_id = (await session.execute(insert_stmt)).scalar_one_or_none()
                        if email_id is None:
                            continue

                        # Enqueue processing job for this email
                        await repo.enqueue(
                            job_type="process_email",
                            payload={"email_message_id": str(email_id)},
                            unique_key=f"process_email_{email_id}",
                            generation=generation,
                            priority=2,
                            max_attempts=PROCESS_EMAIL_MAX_ATTEMPTS,
                        )
                        new_messages_count += 1

                    # 3. Determine whether another batch will follow
                    next_token = sync_result.next_page_token
                    will_continue = False
                    if should_drain and sync_result.has_more:
                        if next_token:
                            if next_token not in seen_page_tokens:
                                will_continue = True
                        elif (
                            sync_result.new_history_id
                            and sync_result.new_history_id != current_after_history
                            and sync_result.new_history_id not in seen_history_cursors
                        ):
                            will_continue = True

                    # Hold query-pagination cursor until the final page finishes so no page is skipped on interruption
                    if next_token and will_continue:
                        pending_query_history_id = pending_query_history_id or sync_result.new_history_id
                        final_history_id = None
                    else:
                        final_history_id = pending_query_history_id or sync_result.new_history_id
                        pending_query_history_id = None

                    mb = await session.get(MailboxAccount, mailbox_id)
                    if mb:
                        if advance_cursor and final_history_id:
                            mb.last_history_id = final_history_id
                        if not will_continue:
                            mb.sync_status = "idle"
                            if advance_cursor:
                                mb.last_synced_at = datetime.datetime.now(datetime.timezone.utc)

                    await session.commit()

                if not will_continue:
                    break

                if next_token:
                    seen_page_tokens.add(next_token)
                    current_page_token = next_token
                    current_after_history = None
                else:
                    assert sync_result.new_history_id is not None
                    seen_history_cursors.add(sync_result.new_history_id)
                    current_after_history = sync_result.new_history_id
                    current_page_token = None

            logger.info("Sync finished. Ingested %d new messages.", new_messages_count)
            return new_messages_count

        except Exception as e:
            logger.exception("Mailbox sync failed: %s", e)
            async with async_session_factory() as session:
                mb = await session.get(MailboxAccount, mailbox_id)
                if mb:
                    mb.sync_status = "error"
                    mb.sync_error = describe_google_error(e)
                await session.commit()
            raise
