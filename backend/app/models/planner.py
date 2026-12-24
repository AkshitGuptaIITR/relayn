import datetime
import uuid
from sqlalchemy import Boolean, Date, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.dialects.postgresql import ARRAY, UUID
from sqlalchemy.orm import Mapped, mapped_column
from app.db.base import Base, TimestampMixin


class CalendarEvent(Base, TimestampMixin):
    """Read-only copy of a career event from Google Calendar. Personal events are not stored."""

    __tablename__ = "calendar_events"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    mailbox_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("mailbox_accounts.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    google_event_id: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    opportunity_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("opportunities.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    title: Mapped[str] = mapped_column(Text, default="", nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    starts_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False, index=True)
    ends_at: Mapped[datetime.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    is_all_day: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="confirmed", nullable=False)  # confirmed, tentative, cancelled
    response_status: Mapped[str | None] = mapped_column(String(32), nullable=True)
    organizer: Mapped[str | None] = mapped_column(String(255), nullable=True)
    attendees: Mapped[list[str]] = mapped_column(ARRAY(String), default=list, nullable=False)
    meeting_url: Mapped[str | None] = mapped_column(String(512), nullable=True)
    html_link: Mapped[str | None] = mapped_column(String(1024), nullable=True)
    generation: Mapped[int] = mapped_column(Integer, default=1, nullable=False)


class BriefActionState(Base, TimestampMixin):
    """
    What the owner did with an item on the Today list.

    Items are worked out fresh on every request, so only the decision is stored, under the item's key.
    The key contains the fact that caused the item, so new activity produces a new item.
    """

    __tablename__ = "brief_action_states"

    key: Mapped[str] = mapped_column(String(255), primary_key=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False)  # done, dismissed, snoozed
    snoozed_until: Mapped[datetime.date | None] = mapped_column(Date, nullable=True)
    title: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Tasks that this decision completed, so taking it back can reopen exactly those
    closed_task_ids: Mapped[list[uuid.UUID]] = mapped_column(
        ARRAY(UUID(as_uuid=True)), default=list, server_default="{}", nullable=False
    )
