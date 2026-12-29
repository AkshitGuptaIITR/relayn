"""MAIL_READER=claude: Claude reads Gmail, Relayn saves the result and fetches nothing itself."""

import datetime
import json

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select

from app.core.config import settings
from app.db.session import async_session_factory
from app.jobs.repository import JobRepository
from app.models.career import Opportunity, OpportunityEvent
from app.models.jobs import Job
from app.models.mailbox import EmailMessage, MailboxAccount
from app.services import claude_mail
from app.services.brief import build_brief
from app.services.claude_mail import MailReaderError, ReadEmail, finish_check, find_unsaved, save_emails, start_check
from app.services.sync import DEMO_MAILBOX_ADDRESS, MailboxSyncService
from app.worker import BackgroundWorker, create_default_dispatcher

UTC = datetime.timezone.utc
OWNER = "sam@example.com"


@pytest.fixture
async def claude(empty_db, monkeypatch):
    monkeypatch.setattr(settings, "MAIL_READER", "claude")


def email(number: int, day: int, *, thread: int | None = None, month: int = 11, **result) -> ReadEmail:
    direction = result.pop("direction", "inbound")
    return ReadEmail.model_validate(
        {
            "gmail_message_id": f"{number:016x}", "gmail_thread_id": f"{thread or number:016x}", "direction": direction,
            "sender": "Ines <ines@northlight.example>" if direction == "inbound" else OWNER,
            "recipients": [OWNER] if direction == "inbound" else ["ines@northlight.example"],
            "subject": "AI Engineer at Northlight", "sent_at": f"2026-{month}-{day:02d}T10:00:00+05:30",
            "excerpt": "The part that matters.",
            "result": {"primary_category": "career_direct", "company_name": "Northlight", "role_title": "AI Engineer",
                       "confidence": 0.95} | result,
        }
    )


async def count(model) -> int:
    async with async_session_factory() as session:
        return (await session.execute(select(func.count()).select_from(model))).scalar_one()


@pytest.mark.asyncio
async def test_a_conversation_becomes_one_application(claude):
    await start_check(OWNER)
    saved = await save_emails([
        email(3, 9, thread=1, current_stage="interviewing", event_type="interview_scheduled"),
        email(1, 2, direction="outbound", lifecycle_intent="outbound_application",
              current_stage="applied", event_type="application_submitted"),
        email(2, 5, thread=1, current_stage="screening", event_type="screening_scheduled"),
    ])
    assert [(e.gmail_message_id[-1], e.outcome, e.status) for e in saved] == [
        ("1", "saved", "applied"), ("2", "saved", "screening"), ("3", "saved", "interviewing")
    ]
    assert len({e.application_id for e in saved}) == 1
    assert (await count(Opportunity), await count(OpportunityEvent)) == (1, 3)


@pytest.mark.asyncio
async def test_saving_twice_changes_nothing(claude):
    await start_check(OWNER)
    first = email(1, 2, current_stage="applied", event_type="application_submitted")
    await save_emails([first])
    again = await save_emails([first, first])
    assert [e.outcome for e in again] == ["already_saved", "already_saved"]
    assert again[0].company == "Northlight"
    assert (await count(EmailMessage), await count(OpportunityEvent)) == (1, 1)
    assert await find_unsaved([f"{2:016x}", f"{1:016x}", f"{2:016x}"]) == [f"{2:016x}"]


@pytest.mark.asyncio
async def test_an_old_email_saved_later_does_not_undo_progress(claude):
    await start_check(OWNER)
    await save_emails([email(2, 20, thread=1, current_stage="rejected", event_type="rejection_received")])
    late = await save_emails([email(1, 2, thread=1, current_stage="applied", event_type="application_submitted")])
    assert late[0].status == "rejected"


@pytest.mark.asyncio
async def test_private_mail_is_not_stored(claude):
    await start_check(OWNER)
    saved = await save_emails([email(1, 2, primary_category="non_career"), email(2, 2, primary_category="career_automated")])
    assert {e.outcome for e in saved} == {"not_job_mail"}
    assert await count(EmailMessage) == 0


@pytest.mark.asyncio
async def test_one_bad_email_does_not_stop_the_others(claude):
    await start_check(OWNER)
    future = email(1, 2).model_copy(update={"sent_at": datetime.datetime.now(UTC) + datetime.timedelta(days=2)})
    saved = {e.gmail_message_id: e for e in await save_emails([future, email(2, 3)])}
    assert saved[f"{1:016x}"].outcome == "failed" and "future" in saved[f"{1:016x}"].problem
    assert saved[f"{2:016x}"].outcome == "saved"


@pytest.mark.asyncio
async def test_unsure_results_go_to_review(claude):
    await start_check(OWNER)
    assert (await save_emails([email(1, 2, confidence=0.5)]))[0].needs_review


@pytest.mark.parametrize(
    "change",
    [{"gmail_message_id": "not-an-id"}, {"sent_at": "2026-11-02T10:00:00"}, {"note": "extra"}, {"excerpt": "x" * 2001}],
)
def test_wrong_input_is_refused(change):
    with pytest.raises(ValidationError):
        ReadEmail.model_validate(email(1, 2).model_dump(mode="json") | change)


@pytest.mark.asyncio
async def test_finishing_moves_forward_only_and_closes_silent_applications(claude):
    await start_check(OWNER)
    await save_emails([
        email(1, 2, current_stage="applied", event_type="application_submitted"),
        email(2, 20, company_name="Fernway", current_stage="applied", event_type="application_submitted"),
    ])
    state, closed = await finish_check(datetime.datetime(2026, 11, 25, tzinfo=UTC))
    assert (closed, state.saved_emails, state.applications) == (0, 2, 2)
    # Only as of the day that was read: by 5 December one of them has been silent for 30 days
    state, closed = await finish_check(datetime.datetime(2026, 12, 5, tzinfo=UTC))
    assert closed == 1
    state, _ = await finish_check(datetime.datetime(2026, 11, 1, tzinfo=UTC))
    assert state.read_until == datetime.datetime(2026, 12, 5, tzinfo=UTC)
    with pytest.raises(MailReaderError, match="future"):
        await finish_check(datetime.datetime.now(UTC) + datetime.timedelta(days=1))


@pytest.mark.asyncio
async def test_mail_left_from_relayns_own_import(claude):
    """The state after stopping Relayn in the middle of an import."""
    async with async_session_factory() as session:
        mailbox = MailboxAccount(email_address=OWNER, sync_status="syncing", encrypted_credentials="x")
        session.add(mailbox)
        await session.flush()
        for number in (1, 2):
            raw = EmailMessage(
                mailbox_id=mailbox.id, gmail_message_id=f"{number:016x}", gmail_thread_id=f"{number:016x}",
                direction="inbound", label_ids=[], sender="a@b.example", recipients=[OWNER], subject="Hi",
                sent_at=datetime.datetime(2026, 11, 2, tzinfo=UTC), snippet="", body_plain="Full text", generation=1,
            )
            session.add(raw)
            await session.flush()
            await JobRepository(session).enqueue(
                "process_email", {"email_message_id": str(raw.id)}, unique_key=f"process_email_{raw.id}", generation=1
            )
        await session.commit()

    state = await start_check(OWNER)
    assert (state.saved_emails, state.read_until) == (0, None)
    assert await find_unsaved([f"{1:016x}"]) == [f"{1:016x}"]
    assert (await save_emails([email(1, 2, current_stage="applied")]))[0].outcome == "saved"
    async with async_session_factory() as session:
        assert (await session.execute(select(MailboxAccount.sync_status))).scalar_one() == "idle"
        assert sorted((await session.execute(select(Job.status))).scalars()) == ["completed", "queued"]
        assert not [w for w in (await build_brief(session)).freshness.warnings if "waiting" in w]
    # The leftover email that nobody will read does not hold back "no reply"
    assert (await finish_check(datetime.datetime(2026, 12, 20, tzinfo=UTC)))[1] == 1


@pytest.mark.asyncio
async def test_the_old_reader_is_off(claude, client):
    await start_check(OWNER)
    dispatcher = create_default_dispatcher()
    assert set(dispatcher.registered_types()) == {"sync_calendar", "mark_no_reply"}
    await BackgroundWorker(dispatcher).enqueue_recurring_jobs()
    async with async_session_factory() as session:
        assert set((await session.execute(select(Job.job_type))).scalars()) == {"sync_calendar", "mark_no_reply"}
    assert await MailboxSyncService().sync_mailbox() == 0
    assert "Ask Claude" in (await client.post("/api/sync/trigger")).json()["message"]
    assert (await client.get("/api/settings")).json()["mail_reader"] == "claude"
    assert await count(EmailMessage) == 0


@pytest.mark.asyncio
async def test_saving_is_refused_while_relayn_reads_itself(empty_db):
    for action in (start_check(OWNER), save_emails([email(1, 2)]), finish_check(datetime.datetime(2026, 11, 2, tzinfo=UTC))):
        with pytest.raises(MailReaderError, match="MAIL_READER=claude"):
            await action


@pytest.mark.asyncio
async def test_the_mailbox_must_be_the_owners(claude):
    await start_check(OWNER)
    with pytest.raises(MailReaderError, match="different Gmail address"):
        await start_check("someone@else.example")
    async with async_session_factory() as session:
        (await session.execute(select(MailboxAccount))).scalar_one().email_address = DEMO_MAILBOX_ADDRESS
        await session.commit()
    with pytest.raises(MailReaderError, match="demo"):
        await start_check(OWNER)


@pytest.mark.asyncio
async def test_a_stuck_sync_label_is_cleared_at_start(empty_db):
    async with async_session_factory() as session:
        session.add(MailboxAccount(email_address=OWNER, sync_status="syncing"))
        await session.commit()
    await BackgroundWorker(create_default_dispatcher())._prepare_existing_records()
    async with async_session_factory() as session:
        assert (await session.execute(select(MailboxAccount.sync_status))).scalar_one() == "idle"


def test_import_files(tmp_path, monkeypatch):
    monkeypatch.setattr(claude_mail, "IMPORT_DIR", tmp_path)
    good = [email(1, 2).model_dump(mode="json"), email(2, 3).model_dump(mode="json")]
    (tmp_path / "november.json").write_text(json.dumps(good), encoding="utf-8-sig")
    assert len(claude_mail.read_import_file("november.json")) == 2

    (tmp_path / "bad.json").write_text(json.dumps([good[0], good[1] | {"sent_at": "yesterday"}]))
    with pytest.raises(MailReaderError, match=r"1\.sent_at"):
        claude_mail.read_import_file("bad.json")
    (tmp_path / "broken.json").write_text("[{")
    for name in ("broken.json", "missing.json", "../.env", "..\\secret.json", "/etc/passwd"):
        with pytest.raises(MailReaderError):
            claude_mail.read_import_file(name)
