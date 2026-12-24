"""Regression tests for problems found in the review of PR #1."""

import datetime
import os
import signal
import subprocess
import sys
import time
import uuid

import httpx
import pytest
from sqlalchemy import func, select

from app.api import google_oauth
from app.auth.google_oauth import CALENDAR_READONLY_SCOPE, GMAIL_READONLY_SCOPE
from app.core.clock import parse_timezone
from app.core.config import BACKEND_DIR
from app.db.session import async_session_factory
from app.integrations.calendar.google import IngestedCalendarEvent, parse_google_event
from app.integrations.llm.base import AIRateLimitedError
from app.models.auth import OAuthSessionState
from app.models.career import Company, Contact, FollowUpTask, Milestone, Opportunity, OpportunityContact, OpportunityEvent
from app.models.mailbox import EmailMessage, MailboxAccount
from app.models.planner import CalendarEvent
from app.services.ai_pause import get_pause
from app.services.calendar_sync import CalendarSyncService
from app.services.milestones import MilestoneFacts, upsert_milestone
from app.services.nudges import ContactRef, Message, Situation, assess
from app.services.senders import company_domain_from, is_machine_address, is_person_sender

UTC = datetime.timezone.utc
IST = parse_timezone("Asia/Kolkata")
NOW = datetime.datetime(2026, 12, 24, 9, tzinfo=UTC)


def days_from_now(days: float) -> datetime.datetime:
    return datetime.datetime.now(UTC).replace(microsecond=0) + datetime.timedelta(days=days)


class FakeCalendar:
    def __init__(self, *events: IngestedCalendarEvent):
        self.events = list(events)
        self.error: Exception | None = None

    async def fetch_events(self, time_min, time_max):
        if self.error:
            raise self.error
        return self.events


def booked(title: str = "Technical interview", days: float = 2, id: str = "g1", **kwargs) -> IngestedCalendarEvent:
    start = days_from_now(days)
    kwargs.setdefault("organizer", "priya@northlight.example")
    return IngestedCalendarEvent(id, title, start, start + datetime.timedelta(minutes=45), **kwargs)


def deleted(id: str = "g1") -> IngestedCalendarEvent:
    """What Google returns for a deleted event: an id and a status, without title or times."""
    return parse_google_event({"kind": "calendar#event", "id": id, "status": "cancelled"}, UTC)


async def world(*roles: tuple[str, str], linked: bool = True) -> list[uuid.UUID]:
    """One company with a contact, and an opportunity for each (role, status)."""
    async with async_session_factory() as session:
        company = Company(name="Northlight", domain="northlight.example")
        session.add_all([company, MailboxAccount(email_address="sam@example.com")])
        await session.flush()
        contact = Contact(company_id=company.id, name="Priya", email="priya@northlight.example")
        session.add(contact)
        ids = []
        for role, status in roles or (("AI Engineer", "screening"),):
            opportunity = Opportunity(company_id=company.id, role_title=role, status=status)
            session.add_all([contact, opportunity])
            await session.flush()
            if linked:
                session.add(OpportunityContact(opportunity_id=opportunity.id, contact_id=contact.id))
            ids.append(opportunity.id)
        # The last one was changed most recently
        opportunity.updated_at = days_from_now(1)
        await session.commit()
    return ids


async def sync(*events: IngestedCalendarEvent) -> int:
    return await CalendarSyncService(FakeCalendar(*events)).sync_calendar()


async def rounds() -> list[Milestone]:
    async with async_session_factory() as session:
        return list((await session.execute(select(Milestone).order_by(Milestone.created_at))).scalars())


# 1. Deleted calendar events


@pytest.mark.asyncio
async def test_deleting_the_event_cancels_the_round_and_keeps_its_details(empty_db, client):
    await world()
    event = booked()
    await sync(event)
    await sync(deleted())
    async with async_session_factory() as session:
        stored = (await session.execute(select(CalendarEvent))).scalar_one()
        assert (stored.status, stored.title, stored.starts_at) == ("cancelled", event.title, event.starts_at)
    assert [m.status for m in await rounds()] == ["cancelled"]
    assert (await client.get("/api/brief")).json()["schedule"] == []


@pytest.mark.asyncio
async def test_deleting_an_unknown_event_stores_nothing(empty_db):
    await world()
    assert await sync(deleted("never-seen")) == 0
    async with async_session_factory() as session:
        assert (await session.execute(select(func.count(CalendarEvent.id)))).scalar() == 0


def test_event_without_times_that_is_not_cancelled_is_ignored():
    assert parse_google_event({"id": "x", "status": "confirmed"}, UTC) is None


# 2. Opportunities added by hand


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("source", "status", "days", "kind"),
    [
        ("cold_email", "lead", 9, "follow_up"),
        ("recruiter", "lead", 9, "follow_up"),
        ("linkedin", "applied", 9, "follow_up"),
        ("referral", "applied", 9, "follow_up"),
    ],
)
async def test_added_by_hand_gets_a_follow_up_without_another_log(empty_db, client, source, status, days, kind):
    happened = (datetime.datetime.now(IST).date() - datetime.timedelta(days=days)).isoformat()
    body = {
        "company_name": "Harborview", "role_title": "AI Engineer", "status": status, "source": source,
        "contact_name": "Noor Aziz", "contact_email": "noor@harborview.example", "happened_on": happened,
    }
    assert (await client.post("/api/career/opportunities", json=body)).status_code == 201
    [nudge] = (await client.get("/api/nudges")).json()
    assert (nudge["kind"], nudge["state"], nudge["contact"]["name"]) == (kind, "now", "Noor Aziz")


@pytest.mark.asyncio
async def test_application_without_a_contact_has_nobody_to_follow_up_with(empty_db, client):
    body = {"company_name": "Harborview", "role_title": "AI Engineer", "status": "applied", "source": "company_site"}
    await client.post("/api/career/opportunities", json=body)
    assert (await client.get("/api/nudges")).json() == []


# 3. Question marks inside links


@pytest.mark.parametrize(
    "text",
    [
        "Your interview is booked. Join (https://us02web.zoom.us/j/123?pwd=abc)",
        "Thanks for your time today.\nhttps://news.example/unsubscribe?token=1",
    ],
)
def test_a_link_is_not_a_question(text):
    def kind(body: str) -> str:
        message = Message(
            at=NOW - datetime.timedelta(days=1), direction="inbound", counterpart="priya@northlight.example",
            text=body, intent="status_update",
        )
        return assess(Situation("screening", [message], [ContactRef("Priya", "priya@northlight.example")]), NOW, UTC).kind

    assert kind(text) == "follow_up"
    assert kind(f"{text}\nDoes Monday work?") == "reply"


# 4. OAuth callback


class FakeGoogle:
    """Stands in for httpx.AsyncClient inside the callback."""

    token: dict = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return None

    async def post(self, url, data):
        return httpx.Response(200, json={"access_token": "a", "refresh_token": "r", **self.token})

    async def get(self, url, headers):
        return httpx.Response(200, json={"emailAddress": "sam@example.com"})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("scope", "result", "scopes"),
    [
        ({}, "error=gmail_permission_missing", None),
        ({"scope": ""}, "error=gmail_permission_missing", None),
        ({"scope": CALENDAR_READONLY_SCOPE}, "error=gmail_permission_missing", None),
        ({"scope": GMAIL_READONLY_SCOPE}, "connected=true", [GMAIL_READONLY_SCOPE]),
        (
            {"scope": f"{GMAIL_READONLY_SCOPE} {CALENDAR_READONLY_SCOPE}"},
            "connected=true",
            [GMAIL_READONLY_SCOPE, CALENDAR_READONLY_SCOPE],
        ),
    ],
)
async def test_callback_records_only_what_google_granted(empty_db, client, monkeypatch, scope, result, scopes):
    monkeypatch.setattr(google_oauth.httpx, "AsyncClient", FakeGoogle)
    monkeypatch.setattr(FakeGoogle, "token", scope)
    async with async_session_factory() as session:
        session.add(OAuthSessionState(state_token="s", code_verifier="v", expires_at=days_from_now(1), is_used=False))
        await session.commit()
    callback = next(r.path for r in google_oauth.router.routes if r.path.endswith("/callback"))
    response = await client.get(callback, params={"code": "c", "state": "s"})
    assert response.headers["location"].endswith(result)
    async with async_session_factory() as session:
        mailbox = (await session.execute(select(MailboxAccount))).scalar_one_or_none()
        assert (mailbox.scopes if mailbox else None) == scopes


# 5. LinkedIn messages written by people


def test_hit_reply_is_a_person_but_not_a_contact_address():
    sender = "Priya Nair via LinkedIn <hit-reply@linkedin.com>"
    assert is_person_sender(sender)
    assert is_person_sender("Priya <inmail-hit-reply@linkedin.com>")
    assert not is_person_sender("LinkedIn <jobs-noreply@linkedin.com>")
    # Every recruiter shares this address, so it must never become a contact or a company
    assert is_machine_address(sender)
    assert company_domain_from(sender) is None


@pytest.mark.asyncio
async def test_linkedin_recruiter_is_waiting_for_a_reply(empty_db, client):
    [opportunity_id] = await world(linked=False)
    async with async_session_factory() as session:
        mailbox = (await session.execute(select(MailboxAccount))).scalar_one()
        email = EmailMessage(
            mailbox_id=mailbox.id, gmail_message_id="m1", gmail_thread_id="t1", direction="inbound", label_ids=[],
            sender="Dana Phillips via LinkedIn <hit-reply@linkedin.com>", recipients=["sam@example.com"],
            subject="Dana sent you a message", sent_at=days_from_now(-2), snippet="",
            body_plain="Are you open to a call this week?", generation=mailbox.generation,
        )
        session.add(email)
        await session.flush()
        session.add(
            OpportunityEvent(
                opportunity_id=opportunity_id, email_message_id=email.id, event_type="recruiter_outreach",
                summary="Dana wrote", occurred_at=email.sent_at,
            )
        )
        await session.commit()
    [nudge] = (await client.get("/api/nudges")).json()
    assert (nudge["kind"], nudge["state"], nudge["contact"]["name"]) == ("reply", "now", "Dana Phillips")
    draft = (await client.post(f"/api/nudges/{opportunity_id}/draft", json={})).json()
    # The answer goes into the thread, because the shared address reaches nobody by itself
    assert draft["to"] is None and draft["compose_url"] is None and draft["thread_url"]
    assert draft["body"].startswith("Hi Dana,")


# 6, 7. Interview rounds


@pytest.mark.asyncio
async def test_round_without_a_number_is_the_same_round(empty_db):
    [opportunity_id] = await world()
    monday, known = NOW + datetime.timedelta(days=4), NOW
    facts = {"title": "Technical interview", "milestone_type": "interview", "round_category": "technical_screen"}
    async with async_session_factory() as session:

        async def add(**extra) -> tuple[Milestone, bool]:
            return await upsert_milestone(session, opportunity_id, MilestoneFacts(**facts, **extra), known_at=known, owner_tz=UTC)

        first, _ = await add(round_number=1, scheduled_at=monday)
        same, created = await add(scheduled_at=monday + datetime.timedelta(hours=2), calendar_event_id="g1")
        assert not created and same.id == first.id and same.round_number == 1
        # Different numbers are different rounds
        second, created = await add(round_number=2, scheduled_at=monday + datetime.timedelta(days=1))
        assert created
        # With both booked, the exact number wins over the round that merely fits
        moved, created = await add(round_number=2, scheduled_at=monday + datetime.timedelta(days=2))
        assert not created and moved.id == second.id


@pytest.mark.asyncio
async def test_accepting_a_declined_invitation_restores_the_round(empty_db):
    await world()
    await sync(booked(response_status="accepted"))
    await sync(booked(response_status="declined"))
    assert [m.status for m in await rounds()] == ["cancelled"]
    await sync(booked(response_status="accepted"))
    assert [m.status for m in await rounds()] == ["pending"]


@pytest.mark.asyncio
async def test_did_not_happen_survives_the_next_sync_until_a_new_time_is_booked(empty_db, client):
    await world()
    await sync(booked(days=-1))
    [first] = await rounds()
    await client.post(f"/api/career/milestones/{first.id}/outcome", json={"outcome": "did_not_happen"})
    await sync(booked(days=-1))
    assert [(m.status, m.outcome) for m in await rounds()] == [("cancelled", "did_not_happen")]
    await sync(booked(days=3))
    assert [(m.status, m.outcome) for m in await rounds()] == [("pending", None)]


# 8. Calendar matching by role


@pytest.mark.asyncio
@pytest.mark.parametrize("linked", [True, False])
@pytest.mark.parametrize("backend_status", ["applied", "rejected"])
async def test_the_role_in_the_title_decides_between_applications(empty_db, linked, backend_status):
    # The AI role is open and was changed last, so recency alone would pick it
    backend, _ = await world(("Backend Engineer", backend_status), ("AI Engineer", "applied"), linked=linked)
    await sync(booked("Backend Engineer Interview"))
    assert [m.opportunity_id for m in await rounds()] == [backend]


@pytest.mark.asyncio
async def test_without_a_role_in_the_title_the_open_application_wins(empty_db):
    _, ai = await world(("Backend Engineer", "rejected"), ("AI Engineer", "applied"))
    await sync(booked("Interview with Northlight"))
    assert [m.opportunity_id for m in await rounds()] == [ai]


# 9, 10. The Today list


async def many_cold_emails(count: int) -> None:
    async with async_session_factory() as session:
        for number in range(count):
            company = Company(name=f"Company {number:02d}")
            session.add(company)
            await session.flush()
            opportunity = Opportunity(company_id=company.id, role_title="AI Engineer", status="lead")
            session.add(opportunity)
            await session.flush()
            session.add(
                OpportunityEvent(
                    opportunity_id=opportunity.id, event_type="contact_logged_out", summary="Wrote", occurred_at=days_from_now(-9)
                )
            )
        await session.commit()


@pytest.mark.asyncio
async def test_dismissed_follow_ups_make_room_for_the_next_ones(empty_db, client):
    await many_cold_emails(8)

    async def shown() -> list[dict]:
        return [a for a in (await client.get("/api/brief")).json()["actions"] if a["kind"] == "follow_up"]

    first = await shown()
    assert len(first) == 5
    for item in first:
        await client.post("/api/brief/actions", json={"key": item["key"], "action": "dismissed"})
    rest = await shown()
    assert len(rest) == 3 and not {a["key"] for a in rest} & {a["key"] for a in first}


@pytest.mark.asyncio
async def test_undoing_sent_reopens_only_the_tasks_it_closed(empty_db, client):
    await many_cold_emails(1)
    today = datetime.datetime.now(IST).date()
    async with async_session_factory() as session:
        opportunity_id = (await session.execute(select(Opportunity.id))).scalar_one()
        for title, status in (("Reply with your availability", "pending"), ("Answer the form", "completed"), ("Send portfolio", "pending")):
            session.add(FollowUpTask(opportunity_id=opportunity_id, title=title, due_date=today, status=status))
        await session.commit()

    async def tasks() -> dict[str, str]:
        async with async_session_factory() as session:
            rows = await session.execute(select(FollowUpTask.title, FollowUpTask.status))
            return {title: status for title, status in rows}

    before = await tasks()
    await client.post(f"/api/nudges/{opportunity_id}/sent")
    assert (await tasks())["Reply with your availability"] == "completed"
    [done] = (await client.get("/api/brief")).json()["done_today"]
    await client.post("/api/brief/actions", json={"key": done["key"], "action": "reopen"})
    assert await tasks() == before


# 14. Gemini limits while drafting


@pytest.mark.asyncio
async def test_a_limit_during_a_draft_pauses_gemini_for_everything(empty_db, client, monkeypatch):
    calls = []

    async def limited(*args, **kwargs):
        calls.append(1)
        raise AIRateLimitedError("Gemini's limit is reached.", retry_at=days_from_now(0.1))

    monkeypatch.setattr("app.services.drafts.write_with_ai", limited)
    await many_cold_emails(1)
    async with async_session_factory() as session:
        opportunity_id = (await session.execute(select(Opportunity.id))).scalar_one()
    url = f"/api/nudges/{opportunity_id}/draft"
    draft = (await client.post(url, json={"use_ai": True})).json()
    assert draft["written_by"] == "template" and "limit is reached until" in draft["notice"]
    async with async_session_factory() as session:
        assert await get_pause(session)
    # The next draft doesn't try again before the pause ends
    assert "limit is reached until" in (await client.post(url, json={"use_ai": True})).json()["notice"]
    assert len(calls) == 1


# Other coverage gaps


@pytest.mark.asyncio
async def test_calendar_error_is_stored_and_cleared(empty_db):
    await world()
    calendar = FakeCalendar()
    calendar.error = RuntimeError("no network")
    with pytest.raises(RuntimeError):
        await CalendarSyncService(calendar).sync_calendar()

    async def error() -> str | None:
        async with async_session_factory() as session:
            return (await session.execute(select(MailboxAccount.calendar_error))).scalar_one()

    assert await error()
    calendar.error = None
    await CalendarSyncService(calendar).sync_calendar()
    assert await error() is None


def cli(*args: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "DATABASE_URL": TEST_URL, "PYTHONIOENCODING": "utf-8"}
    return subprocess.run(
        [sys.executable, "-m", "app.cli", *args], cwd=BACKEND_DIR, env=env, capture_output=True, text=True, timeout=60
    )


def _test_url() -> str:
    from app.db import session as session_module

    return session_module.engine.url.render_as_string(hide_password=False)


TEST_URL = _test_url()


@pytest.mark.asyncio
async def test_seed_demo_and_brief_commands(empty_db):
    assert cli("seed-demo").returncode == 0
    assert cli("seed-demo").returncode == 1  # refuses to overwrite without --replace
    printed = cli("brief")
    assert printed.returncode == 0 and "Northlight Audio" in printed.stdout
    assert "Northlight Audio" not in cli("brief", "--share").stdout


@pytest.mark.skipif(os.name == "nt", reason="POSIX signals; on Windows, check Ctrl+C by hand")
@pytest.mark.parametrize("sig", [signal.SIGINT, signal.SIGTERM])
def test_up_stops_the_api_and_the_worker(sig):
    env = {**os.environ, "DATABASE_URL": TEST_URL, "AI_PROVIDER": "fixtures"}
    process = subprocess.Popen(
        [sys.executable, "-m", "app.cli", "up", "--port", "8765", "--no-migrate"], cwd=BACKEND_DIR, env=env,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(60):
            try:
                assert httpx.get("http://127.0.0.1:8765/api/nope", trust_env=False).status_code == 404
                break
            except httpx.TransportError:
                time.sleep(0.5)
        else:
            pytest.fail("The API did not start")
        children = subprocess.run(["pgrep", "-P", str(process.pid)], capture_output=True, text=True).stdout.split()
        assert len(children) == 2
        process.send_signal(sig)
        assert process.wait(timeout=30) == 0
        for pid in children:
            with pytest.raises(ProcessLookupError):
                os.kill(int(pid), 0)
    finally:
        if process.poll() is None:
            process.kill()
