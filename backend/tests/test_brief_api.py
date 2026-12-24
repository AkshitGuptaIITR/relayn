import datetime
import uuid

import pytest
from sqlalchemy import func, select

from app.core.clock import parse_timezone
from app.db.session import async_session_factory
from app.demo import DemoRefusedError, seed_demo_data
from app.models.auth import InstallationState
from app.models.career import Company, Contact, FollowUpTask, Milestone, Opportunity, OpportunityContact, OpportunityEvent
from app.models.mailbox import MailboxAccount
from app.models.planner import CalendarEvent

pytestmark = pytest.mark.asyncio
IST = parse_timezone("Asia/Kolkata")


def noon(offset: int = 0) -> datetime.datetime:
    today = datetime.datetime.now(IST).date()
    return datetime.datetime.combine(today + datetime.timedelta(days=offset), datetime.time(12), tzinfo=IST)


@pytest.fixture
async def demo(empty_db):
    await seed_demo_data()


async def action(client, kind: str, text: str = "") -> dict | None:
    items = (await client.get("/api/brief")).json()["actions"]
    return next((a for a in items if a["kind"] == kind and text in a["title"]), None)


async def opportunity_id(name: str) -> uuid.UUID:
    async with async_session_factory() as session:
        return (await session.execute(select(Opportunity.id).join(Company).where(Company.name == name))).scalar_one()


async def test_brief_requires_sign_in():
    from httpx import ASGITransport, AsyncClient

    from app.main import app

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as anonymous:
        for path in ("/api/brief", "/api/brief/export", "/api/nudges"):
            assert (await anonymous.get(path)).status_code == 401
        assert (await anonymous.post("/api/career/opportunities", json={})).status_code == 401


async def test_empty_database_gives_an_empty_brief(empty_db, client):
    brief = (await client.get("/api/brief")).json()
    assert brief["actions"] == [] and brief["recap"]["is_empty"]
    assert brief["headline"] == "Nothing urgent today."


async def test_brief_lists_the_day(demo, client):
    brief = (await client.get("/api/brief")).json()
    kinds = {a["kind"] for a in brief["actions"]}
    assert {"interview", "deadline", "reply", "log", "thank_you", "follow_up", "link"} <= kinds
    recap = {g["key"]: len(g["items"]) for g in brief["recap"]["groups"]}
    assert recap == {"interviews": 1, "outreach": 4, "sent": 1, "rejections": 1}
    # An open assignment is a deadline, not a question to answer
    assert await action(client, "reply", "Fernway") is None


async def test_recap_uses_the_owners_day_not_utc(empty_db, client):
    # 01:00 in India is still the previous day in UTC
    at = noon(-1).replace(hour=1)
    async with async_session_factory() as session:
        company = Company(name="Nightowl")
        session.add(company)
        await session.flush()
        opp = Opportunity(company_id=company.id, role_title="Engineer", status="applied")
        session.add(opp)
        await session.flush()
        session.add(OpportunityEvent(opportunity_id=opp.id, event_type="application_submitted", summary="Applied", occurred_at=at))
        await session.commit()
    recap = (await client.get("/api/brief/recap", params={"day": at.date().isoformat()})).json()
    assert recap["groups"][0]["items"][0]["company_name"] == "Nightowl"
    before = (at.date() - datetime.timedelta(days=1)).isoformat()
    assert (await client.get("/api/brief/recap", params={"day": before})).json()["is_empty"]


async def test_shared_export_has_no_names(demo, client):
    private = (await client.get("/api/brief/export")).json()["markdown"]
    shared = (await client.get("/api/brief/export", params={"private": False})).json()["markdown"]
    async with async_session_factory() as session:
        names = (await session.execute(select(Company.name))).scalars().all()
        names += (await session.execute(select(Contact.name))).scalars().all()
    assert "Northlight Audio" in private
    assert not [n for n in names if n in shared]
    assert "Cold emails sent: 4" in shared


async def test_marking_a_follow_up_as_sent_and_undoing_it(demo, client):
    item = await action(client, "follow_up", "Leverstone")
    assert (await client.post("/api/brief/actions", json={"key": item["key"], "action": "done"})).status_code == 200
    assert await action(client, "follow_up", "Leverstone") is None

    nudge = next(n for n in (await client.get("/api/nudges")).json() if n["company_name"] == "Leverstone")
    assert nudge["state"] == "later" and nudge["follow_ups_sent"] == 1

    done = (await client.get("/api/brief")).json()["done_today"]
    assert "Leverstone" in done[0]["title"]
    await client.post("/api/brief/actions", json={"key": done[0]["key"], "action": "reopen"})
    assert await action(client, "follow_up", "Leverstone")


async def test_submitting_a_deadline_and_undoing_it(demo, client):
    item = await action(client, "deadline")
    await client.post("/api/brief/actions", json={"key": item["key"], "action": "done", "title": item["title"]})
    assert await action(client, "deadline") is None
    async with async_session_factory() as session:
        assert (await session.get(Milestone, uuid.UUID(item["milestone_id"]))).status == "completed"
    await client.post("/api/brief/actions", json={"key": item["key"], "action": "reopen"})
    assert await action(client, "deadline")
    async with async_session_factory() as session:
        events = (
            await session.execute(
                select(func.count()).select_from(OpportunityEvent)
                .where(OpportunityEvent.event_type == "technical_assessment_submitted")
            )
        ).scalar()
        assert events == 0


async def test_snooze_hides_an_item_until_the_date(demo, client):
    item = await action(client, "log")
    body = {"key": item["key"], "action": "snoozed"}
    assert (await client.post("/api/brief/actions", json=body)).status_code == 422
    tomorrow = noon(1).date().isoformat()
    await client.post("/api/brief/actions", json={**body, "until": tomorrow})
    assert await action(client, "log") is None
    await client.post("/api/brief/actions", json={**body, "until": noon(0).date().isoformat()})
    assert await action(client, "log")


async def test_interview_outcome_is_saved(demo, client):
    item = await action(client, "log")
    response = await client.post(
        f"/api/career/milestones/{item['milestone_id']}/outcome", json={"outcome": "good", "notes": "Asked about queues"}
    )
    assert response.status_code == 200
    assert await action(client, "log") is None
    detail = (await client.get(f"/api/career/opportunities/{item['opportunity_id']}")).json()
    assert detail["milestones"][0]["outcome_notes"] == "Asked about queues"


async def test_linking_a_calendar_event_creates_the_round(demo, client):
    item = await action(client, "link")
    target = await opportunity_id("Tidepool Voice")
    await client.post(f"/api/calendar/events/{item['calendar_event_id']}/link", json={"opportunity_id": str(target)})
    assert await action(client, "link") is None
    detail = (await client.get(f"/api/career/opportunities/{target}")).json()
    assert detail["status"] == "interviewing"
    assert detail["milestones"][0]["is_from_calendar"]


async def test_draft_never_uses_the_wrong_contact(demo, client):
    target = await opportunity_id("Tidepool Voice")
    draft = (await client.post(f"/api/nudges/{target}/draft", json={})).json()
    assert draft["to"] is None and "Lena" not in draft["body"]

    leverstone = await opportunity_id("Leverstone")
    draft = (await client.post(f"/api/nudges/{leverstone}/draft", json={"use_ai": True})).json()
    assert draft["to"] == "kiran@leverstone.example"
    assert draft["body"].startswith("Hi Kiran,") and "Sam Rivera" in draft["body"]
    # Without an API key the template is used, and the owner is told
    assert draft["written_by"] == "template" and draft["notice"]


async def test_snoozing_on_the_brief_also_moves_the_follow_up(demo, client):
    item = await action(client, "follow_up", "Leverstone")

    async def state() -> str:
        return next(n["state"] for n in (await client.get("/api/nudges")).json() if n["company_name"] == "Leverstone")

    await client.post("/api/brief/actions", json={"key": item["key"], "action": "snoozed", "until": noon(3).date().isoformat()})
    assert await state() == "later"
    await client.post("/api/brief/actions", json={"key": item["key"], "action": "reopen"})
    assert await state() == "now"


async def test_list_shows_the_last_event_not_the_import_time(demo, client):
    rows = (await client.get("/api/career/opportunities")).json()
    leverstone = next(r for r in rows if r["company_name"] == "Leverstone")
    active = datetime.datetime.fromisoformat(leverstone["last_activity_at"]).astimezone(IST).date()
    assert active == noon(-12).date()


async def test_mute_and_snooze_follow_ups(demo, client):
    target = await opportunity_id("Leverstone")

    async def state() -> str | None:
        nudges = (await client.get("/api/nudges")).json()
        return next((n["state"] for n in nudges if n["opportunity_id"] == str(target)), None)

    assert await state() == "now"
    await client.post(f"/api/nudges/{target}/snooze", json={"until": noon(5).date().isoformat()})
    assert await state() == "later"
    await client.post(f"/api/nudges/{target}/mute", json={"muted": True})
    assert await state() is None


async def test_excluding_a_contact(demo, client):
    target = await opportunity_id("Leverstone")
    contact = (await client.get(f"/api/career/opportunities/{target}")).json()["contacts"][0]
    url = f"/api/career/opportunities/{target}/contacts/{contact['id']}"
    assert (await client.patch(url, json={"is_excluded": True})).status_code == 200
    nudges = (await client.get("/api/nudges")).json()
    assert next(n for n in nudges if n["opportunity_id"] == str(target))["state"] == "needs_contact"

    added = await client.post(f"/api/career/opportunities/{target}/contacts", json={"name": "Ada Moss", "email": "ada@leverstone.example"})
    assert added.status_code == 201
    nudge = next(n for n in (await client.get("/api/nudges")).json() if n["opportunity_id"] == str(target))
    assert nudge["state"] == "now" and nudge["contact"]["name"] == "Ada Moss"


async def test_adding_an_opportunity_by_hand(empty_db, client):
    body = {
        "company_name": "Harborview", "role_title": "AI Engineer", "status": "screening", "source": "linkedin",
        "contact_name": "Noor Aziz", "contact_email": "Noor@harborview.example",
    }
    created = await client.post("/api/career/opportunities", json=body)
    assert created.status_code == 201
    # A second role at the same company reuses the company and the person
    await client.post("/api/career/opportunities", json={**body, "company_name": "HARBORVIEW Pvt Ltd", "role_title": "FDE"})
    async with async_session_factory() as session:
        assert (await session.execute(select(func.count(Company.id)))).scalar() == 1
        assert (await session.execute(select(func.count(Contact.id)))).scalar() == 1

    target = created.json()["id"]
    await client.post(f"/api/career/opportunities/{target}/log", json={"direction": "in", "channel": "linkedin", "note": "Are you free on Monday?"})
    nudge = next(n for n in (await client.get("/api/nudges")).json() if n["opportunity_id"] == target)
    assert nudge["kind"] == "reply" and nudge["state"] == "now"


async def test_merging_duplicates_keeps_the_history(empty_db, client):
    async with async_session_factory() as session:
        company = Company(name="Twinfold")
        session.add(company)
        await session.flush()
        contact = Contact(company_id=company.id, name="Ann Lee", email="ann@twinfold.example")
        session.add(contact)
        rows = [
            Opportunity(company_id=company.id, role_title=role, status=status)
            for role, status in (("Software Engineer", "applied"), ("Platform Engineer", "interviewing"))
        ]
        session.add_all(rows)
        await session.flush()
        keep, duplicate = rows[0].id, rows[1].id
        for opp in rows:
            session.add(OpportunityContact(opportunity_id=opp.id, contact_id=contact.id))
            session.add(OpportunityEvent(opportunity_id=opp.id, event_type="application_submitted", summary="Applied", occurred_at=noon(-3)))
        session.add(Milestone(opportunity_id=duplicate, title="Round 1", milestone_type="interview", scheduled_at=noon(2)))
        session.add(FollowUpTask(opportunity_id=duplicate, title="Send the portfolio", due_date=noon(1).date()))
        await session.commit()

    assert (await client.post(f"/api/career/opportunities/{keep}/merge", json={"duplicate_id": str(keep)})).status_code == 422
    assert (await client.post(f"/api/career/opportunities/{keep}/merge", json={"duplicate_id": str(duplicate)})).status_code == 200
    detail = (await client.get(f"/api/career/opportunities/{keep}")).json()
    assert detail["status"] == "interviewing" and detail["role_title"] == "Platform Engineer"
    assert len(detail["milestones"]) == 1 and len(detail["contacts"]) == 1
    assert len(detail["follow_ups"]) == 1 and len(detail["events"]) == 3
    assert (await client.get(f"/api/career/opportunities/{duplicate}")).status_code == 404


async def test_goals_and_name_are_saved_and_cleared(empty_db, client):
    await client.patch("/api/settings", json={"owner_name": "Sam Rivera", "weekly_outreach_goal": 10})
    settings = (await client.get("/api/settings")).json()
    assert settings["owner_name"] == "Sam Rivera" and settings["weekly_outreach_goal"] == 10
    assert settings["has_calendar_access"] is False
    await client.patch("/api/settings", json={"weekly_outreach_goal": None})
    settings = (await client.get("/api/settings")).json()
    assert settings["weekly_outreach_goal"] is None and settings["owner_name"] == "Sam Rivera"


async def test_purge_removes_planner_data(demo, client):
    item = await action(client, "log")
    await client.post("/api/brief/actions", json={"key": item["key"], "action": "dismissed"})
    assert (await client.post("/api/settings/purge")).status_code == 200
    async with async_session_factory() as session:
        assert (await session.execute(select(func.count(CalendarEvent.id)))).scalar() == 0
    brief = (await client.get("/api/brief")).json()
    # The weekly goal is a setting, so it stays
    assert {a["kind"] for a in brief["actions"]} <= {"goal"} and brief["done_today"] == []


async def test_demo_refuses_a_real_account(empty_db):
    async with async_session_factory() as session:
        session.add(MailboxAccount(email_address="someone@gmail.com"))
        session.add(InstallationState(id=1))
        await session.commit()
    with pytest.raises(DemoRefusedError):
        await seed_demo_data(replace=True)
