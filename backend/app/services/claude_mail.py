"""
Saves job emails that Claude read in Gmail (MAIL_READER=claude).

Claude decides what an email says. Everything after that, such as matching companies, moving stages and
avoiding duplicates, is done by CareerPipelineService, exactly as for mail that Relayn reads itself.
"""

import datetime
import json
import logging
import re
import uuid
from pathlib import Path
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, TypeAdapter, ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.core.clock import as_utc, resolve_owner_timezone
from app.core.config import ROOT_DIR, settings
from app.db.session import async_session_factory
from app.models.career import Company, Opportunity, OpportunityEvent, ReviewProposal
from app.models.jobs import Job
from app.models.mailbox import EmailMessage, MailboxAccount
from app.schemas.extraction import EmailExtractionResult
from app.services.pipeline import CareerPipelineService
from app.services.statuses import mark_no_reply
from app.services.sync import DEMO_MAILBOX_ADDRESS

logger = logging.getLogger("relayn.claude_mail")

IMPORT_DIR = ROOT_DIR / "imports"
MAX_IMPORT = 1000
CLOCK_TOLERANCE = datetime.timedelta(minutes=10)

GmailId = Annotated[str, Field(pattern=r"^[0-9a-f]{10,20}$", description="As Gmail gives it, 16 hex characters")]


class MailReaderError(Exception):
    """Something the owner or Claude can correct. The message says how."""


class ReadEmail(BaseModel):
    """One job email, with what Claude understood from it."""

    model_config = ConfigDict(extra="forbid")

    gmail_message_id: GmailId
    gmail_thread_id: GmailId
    direction: Literal["inbound", "outbound"] = Field(description="outbound when the owner sent it")
    sender: str = Field(min_length=3, max_length=255, description="From, as 'Name <address>' or the address")
    recipients: list[str] = Field(default_factory=list, max_length=50)
    subject: str = Field(default="", max_length=1000)
    sent_at: AwareDatetime = Field(description="When it was sent, with its UTC offset")
    excerpt: str = Field(
        default="", max_length=2000, description="The sentences that matter, copied from the email. Leave out codes."
    )
    result: EmailExtractionResult


class SavedEmail(BaseModel):
    gmail_message_id: str
    outcome: Literal["saved", "already_saved", "not_job_mail", "failed"]
    application_id: str | None = None
    company: str | None = None
    role: str | None = None
    status: str | None = Field(default=None, description="Status of the application after this email")
    needs_review: bool = Field(default=False, description="The owner will find it in the Review Queue")
    problem: str | None = None


class MailState(BaseModel):
    read_until: datetime.datetime | None = Field(
        description="All job mail up to here has been read. Null before the first finished check."
    )
    now: datetime.datetime
    saved_emails: int
    applications: int


def require_claude_mode() -> None:
    if settings.MAIL_READER != "claude":
        raise MailReaderError(
            "Relayn still reads Gmail itself, so saving here could store emails twice. Set MAIL_READER=claude in "
            "Relayn's .env, then restart Relayn and the Claude app."
        )


async def start_check(owner_email: str) -> MailState:
    """Say how far the mail has been read, and set up the mailbox the first time."""
    require_claude_mode()
    owner_email = owner_email.strip().lower()
    async with async_session_factory() as session:
        mailbox = (await session.execute(select(MailboxAccount).limit(1))).scalar_one_or_none()
        if mailbox is None:
            mailbox = MailboxAccount(email_address=owner_email, sync_status="idle")
            session.add(mailbox)
        elif mailbox.email_address == DEMO_MAILBOX_ADDRESS:
            raise MailReaderError("This database holds demo records. Purge them in Relayn's Settings first.")
        elif mailbox.email_address.strip().lower() != owner_email:
            raise MailReaderError("Relayn belongs to a different Gmail address than the one given.")
        mailbox.sync_status = "idle"
        mailbox.sync_error = None
        await session.commit()
    return await mail_state()


async def mail_state() -> MailState:
    async with async_session_factory() as session:
        tz = await resolve_owner_timezone(session)
        read_until = (await session.execute(select(MailboxAccount.last_synced_at).limit(1))).scalar_one_or_none()
        saved = select(func.count(EmailMessage.id)).where(EmailMessage.is_processed.is_(True))
        return MailState(
            read_until=as_utc(read_until).astimezone(tz) if read_until else None,
            now=datetime.datetime.now(tz),
            saved_emails=(await session.execute(saved)).scalar_one(),
            applications=(await session.execute(select(func.count(Opportunity.id)))).scalar_one(),
        )


async def find_unsaved(gmail_message_ids: list[str]) -> list[str]:
    """Which of these emails Relayn does not know yet, in the order given."""
    async with async_session_factory() as session:
        known = set(
            (
                await session.execute(
                    select(EmailMessage.gmail_message_id).where(
                        EmailMessage.gmail_message_id.in_(gmail_message_ids), EmailMessage.is_processed.is_(True)
                    )
                )
            ).scalars()
        )
    return [i for i in dict.fromkeys(gmail_message_ids) if i not in known]


async def save_emails(emails: list[ReadEmail]) -> list[SavedEmail]:
    """Save each email by itself, oldest first, so one bad email never undoes the others."""
    require_claude_mode()
    pipeline = CareerPipelineService()
    outcomes: list[SavedEmail] = []
    for email in sorted(emails, key=lambda e: e.sent_at):
        try:
            outcomes.append(await _save_one(pipeline, email))
        except MailReaderError as e:
            outcomes.append(SavedEmail(gmail_message_id=email.gmail_message_id, outcome="failed", problem=str(e)))
        except OSError:
            raise  # The database is gone, so the rest would fail as well
        except Exception as e:
            logger.exception("Could not save email %s", email.gmail_message_id)
            outcomes.append(
                SavedEmail(gmail_message_id=email.gmail_message_id, outcome="failed", problem=type(e).__name__)
            )
    return outcomes


async def _save_one(pipeline: CareerPipelineService, email: ReadEmail) -> SavedEmail:
    if email.result.primary_category not in ("career_direct", "career_outreach"):
        # Private mail and newsletters are not stored at all
        return SavedEmail(gmail_message_id=email.gmail_message_id, outcome="not_job_mail")
    if as_utc(email.sent_at) > datetime.datetime.now(datetime.timezone.utc) + CLOCK_TOLERANCE:
        raise MailReaderError("sent_at is in the future. Check the date and its UTC offset.")

    async with async_session_factory() as session:
        mailbox = (await session.execute(select(MailboxAccount).limit(1))).scalar_one_or_none()
        if mailbox is None:
            raise MailReaderError("Call start_check first.")
        excerpt = email.excerpt.strip()
        await session.execute(
            pg_insert(EmailMessage)
            .values(
                id=uuid.uuid4(),
                mailbox_id=mailbox.id,
                gmail_message_id=email.gmail_message_id,
                gmail_thread_id=email.gmail_thread_id,
                direction=email.direction,
                label_ids=[],
                sender=email.sender,
                recipients=email.recipients,
                subject=email.subject,
                sent_at=email.sent_at,
                snippet=excerpt[:200],
                body_plain=excerpt,
                generation=mailbox.generation,
            )
            .on_conflict_do_nothing(index_elements=["gmail_message_id"])
        )
        email_id = (
            await session.execute(
                select(EmailMessage.id).where(EmailMessage.gmail_message_id == email.gmail_message_id)
            )
        ).scalar_one()
        await session.commit()

    is_new = await pipeline.apply_extraction(email_id, email.result)

    async with async_session_factory() as session:
        # Relayn's own import may have queued this email for its AI before the switch
        await session.execute(
            update(Job)
            .where(Job.unique_key == f"process_email_{email_id}", Job.status == "queued")
            .values(status="completed")
        )
        await session.commit()
        found = (
            await session.execute(
                select(Opportunity, Company.name)
                .join(Opportunity.company)
                .join(OpportunityEvent, OpportunityEvent.opportunity_id == Opportunity.id)
                .where(OpportunityEvent.email_message_id == email_id)
                .limit(1)
            )
        ).first()
        needs_review = (
            await session.execute(
                select(ReviewProposal.id).where(
                    ReviewProposal.email_message_id == email_id, ReviewProposal.status == "pending"
                )
            )
        ).first() is not None
    saved = SavedEmail(
        gmail_message_id=email.gmail_message_id,
        outcome="saved" if is_new else "already_saved",
        needs_review=needs_review,
    )
    if found:
        opportunity, saved.company = found
        saved.application_id, saved.role, saved.status = str(opportunity.id), opportunity.role_title, opportunity.status
    return saved


def read_import_file(file_name: str) -> list[ReadEmail]:
    """Read a JSON list of emails from Relayn's imports folder. Nothing is returned unless all of it is valid."""
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}\.json", file_name):
        raise MailReaderError("Give only a file name such as november.json.")
    path: Path = IMPORT_DIR / file_name
    if not path.is_file():
        raise MailReaderError(f"There is no {file_name} in Relayn's imports folder.")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        return TypeAdapter(Annotated[list[ReadEmail], Field(min_length=1, max_length=MAX_IMPORT)]).validate_python(
            data
        )
    except ValueError as e:
        if isinstance(e, ValidationError):
            first = e.errors()[0]
            place = ".".join(str(p) for p in first["loc"])
            raise MailReaderError(f"{e.error_count()} problems in {file_name}. First, at {place}: {first['msg']}") from e
        raise MailReaderError(f"{file_name} is not valid JSON.") from e


async def finish_check(read_until: datetime.datetime) -> tuple[MailState, int]:
    """Remember how far the mail has been read, then close applications nobody answered."""
    require_claude_mode()
    if as_utc(read_until) > datetime.datetime.now(datetime.timezone.utc) + CLOCK_TOLERANCE:
        raise MailReaderError("read_until is in the future.")
    async with async_session_factory() as session:
        mailbox = (await session.execute(select(MailboxAccount).limit(1).with_for_update())).scalar_one_or_none()
        if mailbox is None:
            raise MailReaderError("Call start_check first.")
        if mailbox.last_synced_at is None or as_utc(read_until) > as_utc(mailbox.last_synced_at):
            mailbox.last_synced_at = as_utc(read_until)
        await session.flush()
        closed = await mark_no_reply(session)
        await session.commit()
    return await mail_state(), closed
