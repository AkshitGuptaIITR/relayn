"""The no_reply and closed statuses, and the database enum behind them."""

import datetime

import pytest
from pydantic import ValidationError
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError

from app.db.session import async_session_factory
from app.integrations.llm.fixtures import DeterministicFixtureProvider
from app.jobs.repository import JobRepository
from app.models.career import Company, FollowUpTask, Milestone, Opportunity, OpportunityEvent, OpportunityStatus
from app.models.jobs import Job
from app.models.mailbox import EmailMessage, MailboxAccount
from app.schemas.extraction import EmailExtractionResult
from app.schemas.planner import LogContactRequest
from app.services.brief import build_brief
from app.services.matching import INACTIVE_STAGES, STAGE_RANK
from app.services.opportunity_actions import log_contact, merge_opportunities
from app.services.pipeline import CareerPipelineService
from app.services.statuses import CAN_GO_QUIET, apply_contact, mark_no_reply, set_status, stage_of
from app.worker import BackgroundWorker, create_default_dispatcher

UTC = datetime.timezone.utc
NOW = datetime.datetime.now(UTC)


def ago(days: float) -> datetime.datetime:
    return NOW - datetime.timedelta(days=days)


async def add(session, name: str, status: str = "applied", contact_days_ago: float = 40, role: str = "AI Engineer") -> Opportunity:
    company = Company(name=name, domain=f"{name.lower()}.example")
    session.add(company)
    await session.flush()
    opportunity = Opportunity(company_id=company.id, role_title=role, status=status)
    session.add(opportunity)
    await session.flush()
    session.add(
        OpportunityEvent(
            opportunity_id=opportunity.id, event_type="general_update", summary="Contact", occurred_at=ago(contact_days_ago)
        )
    )
    await session.flush()
    return opportunity


async def mailbox(session, synced_days_ago: float | None = 0) -> MailboxAccount:
    account = MailboxAccount(
        email_address="sam@example.com", last_synced_at=None if synced_days_ago is None else ago(synced_days_ago)
    )
    session.add(account)
    await session.flush()
    return account


async def mail(session, account, opportunity, days_ago: float, thread: str, linked: bool = True, key: str = "a") -> EmailMessage:
    email = EmailMessage(
        mailbox_id=account.id, gmail_message_id=f"{thread}-{key}", gmail_thread_id=thread, direction="inbound",
        label_ids=["INBOX"], sender="hr@x.example", recipients=["sam@example.com"], subject="Hi", sent_at=ago(days_ago),
        snippet="Hi", body_plain="Hi", generation=account.generation,
    )
    session.add(email)
    await session.flush()
    if linked:
        session.add(
            OpportunityEvent(
                opportunity_id=opportunity.id, email_message_id=email.id, event_type="general_update", summary="Mail",
                occurred_at=email.sent_at,
            )
        )
        await session.flush()
    return email


def test_every_list_of_statuses_agrees():
    statuses = {s.value for s in OpportunityStatus}
    assert set(STAGE_RANK) | {"no_reply"} == statuses
    assert set(CAN_GO_QUIET) | {"offer"} | INACTIVE_STAGES == statuses


def test_the_ai_can_close_a_role_but_not_guess_silence():
    base = {"primary_category": "career_direct", "is_career_related": True, "confidence": 0.9}
    assert EmailExtractionResult.model_validate(base | {"current_stage": "closed"}).current_stage == "closed"
    with pytest.raises(ValidationError):
        EmailExtractionResult.model_validate(base | {"current_stage": "no_reply"})


@pytest.mark.asyncio
async def test_the_rule_based_reader_tells_closed_from_rejected():
    async def read(body: str) -> str | None:
        result = await DeterministicFixtureProvider().extract_email(
            sender="Ines <ines@northlight.example>", recipients=["sam@example.com"],
            subject="Your application for AI Engineer at Northlight", body_plain=body,
        )
        return result.current_stage

    assert await read("Unfortunately we have paused hiring for this team.") == "closed"
    assert await read("The role has been filled and we decided to move forward with other candidates.") == "rejected"


@pytest.mark.asyncio
async def test_the_database_has_an_enum_with_applied_as_default(empty_db):
    async with async_session_factory() as session:
        company = Company(name="Northlight")
        session.add(company)
        await session.flush()
        insert = "INSERT INTO opportunities (id, company_id, role_title, opportunity_type, provenance, record_version, nudges_muted{c}) VALUES (gen_random_uuid(), :company, 'AI Engineer', 'application', 'manual', 1, false{v}) RETURNING status"
        status = (await session.execute(text(insert.format(c="", v="")), {"company": company.id})).scalar_one()
        assert status == "applied"
        with pytest.raises(DBAPIError):
            await session.execute(text(insert.format(c=", status", v=", 'maybe'")), {"company": company.id})


@pytest.mark.asyncio
async def test_silent_applications_become_no_reply(empty_db):
    async with async_session_factory() as session:
        await mailbox(session)
        old = await add(session, "Old", "interviewing", 31)
        recent = await add(session, "Recent", "applied", 29)
        offer = await add(session, "Offer", "offer", 90)
        rejected = await add(session, "Rejected", "rejected", 90)
        snoozed = await add(session, "Snoozed", "applied", 90)
        snoozed.snoozed_until = (NOW + datetime.timedelta(days=5)).date()
        ahead = await add(session, "Ahead", "interviewing", 90)
        session.add(Milestone(opportunity_id=ahead.id, title="Final", milestone_type="interview", status="pending",
                              scheduled_at=NOW + datetime.timedelta(days=3)))
        planned = await add(session, "Planned", "applied", 90)
        session.add(FollowUpTask(opportunity_id=planned.id, title="Ask again", due_date=(NOW + datetime.timedelta(days=4)).date()))
        overdue = FollowUpTask(opportunity_id=old.id, title="Reply", due_date=ago(20).date(), status="pending")
        session.add(overdue)
        await session.flush()

        assert await mark_no_reply(session, NOW) == 1
        assert (old.status, old.status_before_no_reply, overdue.status) == ("no_reply", "interviewing", "dismissed")
        assert [o.status for o in (recent, offer, rejected, snoozed, ahead, planned)] == [
            "applied", "offer", "rejected", "applied", "interviewing", "applied"
        ]
        assert await mark_no_reply(session, NOW) == 0


@pytest.mark.asyncio
async def test_a_short_reply_in_the_thread_counts_as_contact(empty_db):
    async with async_session_factory() as session:
        account = await mailbox(session)
        opportunity = await add(session, "Northlight", "applied", 60)
        await mail(session, account, opportunity, 60, "t1")
        # Not linked to the opportunity, because it was not classified as career mail
        await mail(session, account, opportunity, 10, "t1", linked=False, key="b")
        assert await mark_no_reply(session, NOW) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("synced_days_ago, unread", [(None, False), (20, False), (0, True)])
async def test_silence_proves_nothing_until_the_mail_is_read(empty_db, synced_days_ago, unread):
    async with async_session_factory() as session:
        account = await mailbox(session, synced_days_ago)
        opportunity = await add(session, "Northlight", "applied", 40)
        if unread:
            await JobRepository(session).enqueue("process_email", {}, generation=account.generation)
        assert await mark_no_reply(session, NOW) == 0
        assert opportunity.status == "applied"


class Scripted:
    def __init__(self, **answer):
        self.answer = answer

    async def extract_email(self, **_):
        return EmailExtractionResult.model_validate(
            {"primary_category": "career_direct", "is_career_related": True, "confidence": 0.95,
             "company_name": "Northlight", "role_title": "AI Engineer"} | self.answer
        )


async def receive(days_ago: float, thread: str = "t9", **answer) -> Opportunity:
    async with async_session_factory() as session:
        account = (await session.execute(select(MailboxAccount))).scalar_one()
        email = await mail(session, account, None, days_ago, thread, linked=False, key=str(days_ago))
        await session.commit()
        email_id = email.id
    await CareerPipelineService(llm_provider=Scripted(**answer)).process_email_message(email_id)
    async with async_session_factory() as session:
        return (await session.execute(select(Opportunity))).scalar_one()


@pytest.fixture
async def quiet(empty_db):
    async with async_session_factory() as session:
        await mailbox(session)
        opportunity = await add(session, "Northlight", "interviewing", 45)
        await mark_no_reply(session, NOW)
        await session.commit()
        assert opportunity.status == "no_reply"


@pytest.mark.asyncio
async def test_a_late_reply_brings_the_application_back(quiet):
    opportunity = await receive(1, event_type="general_update", lifecycle_intent="status_update")
    assert (opportunity.status, opportunity.status_before_no_reply) == ("interviewing", None)


@pytest.mark.asyncio
async def test_a_late_rejection_ends_it(quiet):
    opportunity = await receive(1, event_type="rejection_received", current_stage="rejected")
    assert (opportunity.status, opportunity.status_before_no_reply) == ("rejected", None)


@pytest.mark.asyncio
async def test_an_old_email_read_late_does_not_reopen_it(quiet):
    opportunity = await receive(44, event_type="offer_received", current_stage="offer")
    assert (opportunity.status, opportunity.status_before_no_reply) == ("no_reply", "offer")


@pytest.mark.asyncio
async def test_a_closed_role_can_open_again(empty_db):
    async with async_session_factory() as session:
        await mailbox(session)
        await add(session, "Northlight", "applied", 20)
        await session.commit()
    closed = await receive(10, event_type="position_closed", current_stage="closed", lifecycle_intent="status_update")
    assert closed.status == "closed"
    # A receipt for the old application does not open it, an interview does
    assert (await receive(8, event_type="general_update", current_stage="applied")).status == "closed"
    assert (await receive(2, event_type="interview_scheduled", current_stage="interviewing")).status == "interviewing"


@pytest.mark.asyncio
async def test_logged_contact_and_merging(empty_db):
    async with async_session_factory() as session:
        quiet = await add(session, "Quiet", "screening", 50)
        set_status(quiet, "no_reply")
        await log_contact(session, quiet, LogContactRequest(channel="phone", direction="in"), UTC)
        assert quiet.status == "screening"

        set_status(quiet, "no_reply")
        active = await add(session, "Active", "applied", 2)
        await merge_opportunities(session, quiet, active)
        assert (quiet.status, quiet.status_before_no_reply) == ("screening", None)

        set_status(quiet, "no_reply")
        ended = await add(session, "Ended", "rejected", 60)
        await merge_opportunities(session, ended, quiet)
        assert (ended.status, stage_of(ended)) == ("no_reply", "screening")


def test_old_contact_only_corrects_the_stage_behind_no_reply():
    opportunity = Opportunity(role_title="AI Engineer", status="no_reply", status_before_no_reply="applied")
    assert apply_contact(opportunity, "screening", ago(40), NOW)
    assert (opportunity.status, opportunity.status_before_no_reply) == ("no_reply", "screening")
    assert not apply_contact(opportunity, "screening", ago(40), NOW)


@pytest.mark.asyncio
async def test_api_filters_counts_and_edits(empty_db, client):
    async with async_session_factory() as session:
        await mailbox(session)
        quiet = await add(session, "Quiet", "interviewing", 45)
        closed = await add(session, "Closed", "closed", 5)
        await add(session, "Open", "applied", 3)
        await mark_no_reply(session, NOW)
        await session.commit()
        quiet_id, closed_id = quiet.id, closed.id

    listed = (await client.get("/api/career/opportunities", params={"status": "no_reply"})).json()
    assert [o["company_name"] for o in listed] == ["Quiet"]
    assert (await client.get("/api/career/opportunities", params={"status": "maybe"})).status_code == 422

    data = (await client.get("/api/career/analytics/funnel")).json()
    summary = data["summary"]
    assert (summary["active_pipeline"], summary["no_reply_count"], summary["closed_count"]) == (1, 1, 1)
    # It still counts as an application that reached interviews
    assert summary["interview_rate"] == pytest.approx(1 / 3, abs=1e-3)
    nodes = {n["id"]: n for n in data["sankey_nodes"]}
    assert nodes["outcome_no_reply"]["filter_href"] == "/opportunities?status=no_reply"
    assert nodes["outcome_closed"]["count"] == nodes["outcome_active"]["count"] == nodes["stage_interview"]["count"] == 1
    assert {d["status"]: d["count"] for d in data["status_distribution"]}["closed"] == 1

    # By hand, both ways
    for chosen in ("applied", "no_reply"):
        res = await client.patch(f"/api/career/opportunities/{quiet_id}", json={"status": chosen})
        assert (res.status_code, res.json()["status"]) == (200, chosen)
    assert (await client.patch(f"/api/career/opportunities/{closed_id}", json={"status": "maybe"})).status_code == 422


@pytest.mark.asyncio
async def test_no_reminders_for_no_reply(empty_db):
    async with async_session_factory() as session:
        opportunity = await add(session, "Quiet", "applied", 10)
        session.add(FollowUpTask(opportunity_id=opportunity.id, title="Reply", due_date=NOW.date(), status="pending"))
        await session.flush()
        before = await build_brief(session, NOW)
        set_status(opportunity, "no_reply")
        await session.flush()
        after = await build_brief(session, NOW)
        assert before.actions and not after.actions


@pytest.mark.asyncio
async def test_the_worker_checks_for_silence_after_reading_mail(empty_db):
    dispatcher = create_default_dispatcher()
    assert "mark_no_reply" in dispatcher.registered_types()
    async with async_session_factory() as session:
        await mailbox(session)
        await add(session, "Quiet", "applied", 45)
        await session.commit()
    await BackgroundWorker(dispatcher).enqueue_recurring_jobs()
    async with async_session_factory() as session:
        priority = dict((await session.execute(select(Job.job_type, Job.priority))).all())
    assert priority["mark_no_reply"] < 2 < priority["sync_mailbox"]
    await dispatcher.get_handler("mark_no_reply").handle({})
    async with async_session_factory() as session:
        assert (await session.execute(select(Opportunity.status))).scalar_one() == "no_reply"
