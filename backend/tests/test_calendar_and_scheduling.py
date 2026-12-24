import datetime

import pytest
from sqlalchemy import select

from app.db.session import async_session_factory
from app.integrations.calendar.google import IngestedCalendarEvent, parse_google_event
from app.jobs.repository import JobRepository
from app.models.career import Company, Contact, Milestone, Opportunity, OpportunityContact
from app.models.jobs import Job
from app.models.mailbox import EmailMessage, MailboxAccount
from app.models.planner import CalendarEvent
from app.services.calendar_sync import CalendarSyncService, infer_round
from app.services.sync import MailboxSyncService
from app.worker import BackgroundWorker, create_default_dispatcher

UTC = datetime.timezone.utc


class FakeCalendar:
    def __init__(self, *events: IngestedCalendarEvent):
        self.events = list(events)

    async def fetch_events(self, time_min, time_max):
        return self.events


def event(id: str, title: str, days: float = 2, **kwargs) -> IngestedCalendarEvent:
    start = datetime.datetime.now(UTC).replace(microsecond=0) + datetime.timedelta(days=days)
    return IngestedCalendarEvent(id, title, start, start + datetime.timedelta(minutes=45), **kwargs)


async def _world(status: str = "screening") -> None:
    async with async_session_factory() as session:
        company = Company(name="Northlight", domain="northlight.example")
        session.add_all([company, MailboxAccount(email_address="sam@example.com")])
        await session.flush()
        contact = Contact(company_id=company.id, name="Priya", email="priya@northlight.example")
        opp = Opportunity(company_id=company.id, role_title="AI Engineer", status=status)
        session.add_all([contact, opp])
        await session.flush()
        session.add(OpportunityContact(opportunity_id=opp.id, contact_id=contact.id))
        await session.commit()


@pytest.mark.parametrize(
    ("title", "expected"),
    [
        ("R2 Interview - AI Engineer", ("technical_screen", 2)),
        ("Round 3: System Design", ("system_design", 3)),
        ("Intro call with Priya", ("recruiter_screen", None)),
    ],
)
def test_infer_round(title, expected):
    assert infer_round(title) == expected


def test_parse_google_event():
    raw = {
        "id": "e1",
        "summary": "Interview",
        "start": {"dateTime": "2026-12-28T14:30:00+05:30"},
        "end": {"dateTime": "2026-12-28T15:30:00+05:30"},
        "description": "<p>Join https://us02web.zoom.us/j/123?pwd=x</p>",
        "attendees": [{"email": "sam@example.com", "self": True, "responseStatus": "accepted"}],
    }
    parsed = parse_google_event(raw, UTC)
    assert parsed.starts_at == datetime.datetime(2026, 12, 28, 9, tzinfo=UTC)
    assert parsed.meeting_url.startswith("https://us02web.zoom.us/j/123")
    assert parsed.response_status == "accepted"
    cancelled = parse_google_event({"id": "e2", "status": "cancelled"}, UTC)
    assert (cancelled.status, cancelled.starts_at) == ("cancelled", None)


@pytest.mark.asyncio
async def test_calendar_links_moves_and_cancels_rounds(empty_db):
    await _world()
    booked = event("g1", "Technical interview", organizer="priya@northlight.example")
    private = event("g2", "Dentist")
    unknown = event("g3", "Interview with a new company")
    assert await CalendarSyncService(FakeCalendar(booked, private, unknown)).sync_calendar() == 2
    async with async_session_factory() as session:
        stored = (await session.execute(select(CalendarEvent.title))).scalars().all()
        assert sorted(stored) == ["Interview with a new company", "Technical interview"]  # nothing private
        opp = (await session.execute(select(Opportunity))).scalar_one()
        assert opp.status == "interviewing"

    # The same event at a new time moves the round
    booked.starts_at += datetime.timedelta(days=3)
    await CalendarSyncService(FakeCalendar(booked)).sync_calendar()
    async with async_session_factory() as session:
        milestone = (await session.execute(select(Milestone))).scalar_one()
        assert milestone.scheduled_at == booked.starts_at

    booked.status = "cancelled"
    await CalendarSyncService(FakeCalendar(booked)).sync_calendar()
    async with async_session_factory() as session:
        assert (await session.execute(select(Milestone))).scalar_one().status == "cancelled"


@pytest.mark.asyncio
async def test_calendar_never_reopens_a_closed_application(empty_db):
    await _world(status="rejected")
    await CalendarSyncService(FakeCalendar(event("g1", "Interview", organizer="priya@northlight.example"))).sync_calendar()
    async with async_session_factory() as session:
        assert (await session.execute(select(Opportunity))).scalar_one().status == "rejected"


@pytest.mark.asyncio
async def test_scheduled_sync_runs_again_after_it_completed(empty_db):
    async with async_session_factory() as session:
        session.add(MailboxAccount(email_address="sam@example.com", generation=3))
        await session.commit()
    worker = BackgroundWorker(create_default_dispatcher())

    async def sync_jobs() -> list[Job]:
        async with async_session_factory() as session:
            return list((await session.execute(select(Job).where(Job.job_type == "sync_mailbox"))).scalars())

    await worker.enqueue_recurring_jobs()
    assert [(j.status, j.generation) for j in await sync_jobs()] == [("queued", 3)]
    async with async_session_factory() as session:
        job = (await session.execute(select(Job).where(Job.job_type == "sync_mailbox"))).scalar_one()
        job.status = "completed"
        await session.commit()
    await worker.enqueue_recurring_jobs()
    assert [j.status for j in await sync_jobs()] == ["queued"]


@pytest.mark.asyncio
async def test_recurring_job_recovers_from_a_crashed_run(empty_db):
    past = datetime.datetime.now(UTC) - datetime.timedelta(minutes=5)
    async with async_session_factory() as session:
        repo = JobRepository(session)
        job = await repo.enqueue("sync_mailbox", {}, unique_key="k", recurring=True)
        job.status, job.attempts, job.leased_until = "running", 3, past
        await session.flush()
        assert (await repo.enqueue("sync_mailbox", {}, unique_key="k", recurring=True)).status == "queued"
        # A run that is still alive is left alone
        job.status, job.leased_until = "running", datetime.datetime.now(UTC) + datetime.timedelta(minutes=1)
        await session.flush()
        assert (await repo.enqueue("sync_mailbox", {}, unique_key="k", recurring=True)).status == "running"


@pytest.mark.asyncio
async def test_disconnected_real_mailbox_never_receives_sample_emails(empty_db):
    async with async_session_factory() as session:
        session.add(MailboxAccount(email_address="someone@gmail.com"))
        await session.commit()
    assert await MailboxSyncService().sync_mailbox() == 0
    async with async_session_factory() as session:
        assert (await session.execute(select(EmailMessage))).first() is None
