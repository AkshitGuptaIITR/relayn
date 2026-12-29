"""Changes an opportunity's status, and closes applications that nobody answered."""

import datetime
import logging
import uuid
from collections.abc import Iterable

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.clock import as_utc, resolve_owner_timezone
from app.core.config import settings
from app.models.career import FollowUpTask, Milestone, Opportunity, OpportunityEvent
from app.models.jobs import Job
from app.models.mailbox import EmailMessage, MailboxAccount
from app.services.matching import TERMINAL_STAGES

logger = logging.getLogger("relayn.statuses")

NO_REPLY = "no_reply"
NO_REPLY_AFTER = datetime.timedelta(days=30)
# An offer is never closed by silence: the owner decides about it
CAN_GO_QUIET = ("lead", "applied", "screening", "assessment", "interviewing")


def stage_of(opportunity: Opportunity) -> str:
    """The stage it reached, looking through no_reply."""
    if opportunity.status == NO_REPLY:
        return opportunity.status_before_no_reply or "applied"
    return opportunity.status


def set_status(opportunity: Opportunity, status: str) -> bool:
    """Set the status and remember the stage behind no_reply. Returns whether anything changed."""
    if status == opportunity.status:
        return False
    opportunity.status_before_no_reply = opportunity.status if status == NO_REPLY else None
    opportunity.status = str(status)
    return True


def apply_contact(
    opportunity: Opportunity,
    stage: str,
    contact_at: datetime.datetime,
    now: datetime.datetime | None = None,
) -> bool:
    """
    Apply the stage that an email, call or meeting led to.

    Recent contact brings a no_reply opportunity back. Old contact that is only recorded now corrects
    the stage behind it, and the opportunity stays closed.
    """
    now = now or datetime.datetime.now(datetime.timezone.utc)
    is_recent = as_utc(contact_at) > now - NO_REPLY_AFTER
    if opportunity.status != NO_REPLY or stage in TERMINAL_STAGES or is_recent:
        return set_status(opportunity, stage)
    if stage_of(opportunity) == stage:
        return False
    opportunity.status_before_no_reply = stage
    return True


async def mark_no_reply(session: AsyncSession, now: datetime.datetime | None = None) -> int:
    """
    Move opportunities without any contact for 30 days to no_reply. Returns how many changed.

    Contact is anything in the timeline except a review, any email in its threads in either direction, and any interview
    round, also one that is still ahead.
    """
    now = now or datetime.datetime.now(datetime.timezone.utc)
    mailbox = (await session.execute(select(MailboxAccount).limit(1))).scalar_one_or_none()
    if mailbox is not None:
        # Claude reports how far it has read, and does not use Relayn's queue
        waiting = settings.MAIL_READER == "relayn" and await _has_unread_mail(session, mailbox.generation)
        if mailbox.last_synced_at is None or waiting:
            return 0  # The answer may be in mail that Relayn has not read yet
        # While Gmail is out of reach, silence proves nothing
        now = min(now, as_utc(mailbox.last_synced_at))
    today = now.astimezone(await resolve_owner_timezone(session)).date()

    candidates = (
        await session.execute(select(Opportunity).where(Opportunity.status.in_(CAN_GO_QUIET)))
    ).scalars().all()
    if not candidates:
        return 0
    last_contact = await _last_contacts(session, [o.id for o in candidates])
    planned = set(
        (
            await session.execute(
                select(FollowUpTask.opportunity_id).where(
                    FollowUpTask.status == "pending", FollowUpTask.due_date >= today
                )
            )
        ).scalars()
    )

    quiet = [
        o
        for o in candidates
        if last_contact.get(o.id, as_utc(o.created_at)) <= now - NO_REPLY_AFTER
        and not (o.snoozed_until and o.snoozed_until >= today)
        and o.id not in planned
    ]
    if not quiet:
        return 0
    for opportunity in quiet:
        set_status(opportunity, NO_REPLY)
        opportunity.record_version += 1
    # Overdue tasks of a closed application would only clutter the list
    tasks = await session.execute(
        select(FollowUpTask).where(
            FollowUpTask.opportunity_id.in_([o.id for o in quiet]), FollowUpTask.status == "pending"
        )
    )
    for task in tasks.scalars():
        task.status = "dismissed"
    await session.flush()
    logger.info("Marked %d opportunities as no reply.", len(quiet))
    return len(quiet)


async def _has_unread_mail(session: AsyncSession, generation: int) -> bool:
    stmt = select(Job.id).where(
        Job.job_type == "process_email", Job.status.in_(("queued", "running")), Job.generation == generation
    )
    return (await session.execute(stmt.limit(1))).first() is not None


async def _last_contacts(
    session: AsyncSession, opportunity_ids: Iterable[uuid.UUID]
) -> dict[uuid.UUID, datetime.datetime]:
    ids = list(opportunity_ids)
    linked = aliased(EmailMessage)
    queries = (
        # A review is the owner reading an old email, not contact with the company
        select(OpportunityEvent.opportunity_id, func.max(OpportunityEvent.occurred_at))
        .where(OpportunityEvent.opportunity_id.in_(ids), OpportunityEvent.event_type != "review_resolved")
        .group_by(OpportunityEvent.opportunity_id),
        # The whole thread, including short replies that were not classified as career mail
        select(OpportunityEvent.opportunity_id, func.max(EmailMessage.sent_at))
        .join(linked, linked.id == OpportunityEvent.email_message_id)
        .join(EmailMessage, EmailMessage.gmail_thread_id == linked.gmail_thread_id)
        .where(OpportunityEvent.opportunity_id.in_(ids))
        .group_by(OpportunityEvent.opportunity_id),
        select(Milestone.opportunity_id, func.max(Milestone.scheduled_at))
        .where(Milestone.opportunity_id.in_(ids), Milestone.status != "cancelled")
        .group_by(Milestone.opportunity_id),
    )
    latest: dict[uuid.UUID, datetime.datetime] = {}

    def note(opportunity_id: uuid.UUID, at: datetime.datetime | None) -> None:
        if at is not None:
            latest[opportunity_id] = max(as_utc(at), latest.get(opportunity_id, as_utc(at)))

    for query in queries:
        for opportunity_id, at in await session.execute(query):
            note(opportunity_id, at)
    days = await session.execute(
        select(Milestone.opportunity_id, func.max(Milestone.scheduled_date))
        .where(Milestone.opportunity_id.in_(ids), Milestone.status != "cancelled")
        .group_by(Milestone.opportunity_id)
    )
    for opportunity_id, day in days:
        if day is not None:
            note(opportunity_id, datetime.datetime.combine(day, datetime.time(23, 59), tzinfo=datetime.timezone.utc))
    return latest
