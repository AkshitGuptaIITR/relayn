import pytest
from sqlalchemy import func, select
from app.db.session import async_session_factory
from app.integrations.mailbox.synthetic import SyntheticMailboxGateway
from app.models.jobs import Job
from app.models.mailbox import EmailMessage, MailboxAccount
from app.services.sync import MailboxSyncService


@pytest.mark.asyncio
async def test_synthetic_mailbox_sync_and_deduplication():
    gateway = SyntheticMailboxGateway()
    sync_service = MailboxSyncService(gateway=gateway)

    # Clean DB before test
    async with async_session_factory() as session:
        await session.execute(EmailMessage.__table__.delete())
        await session.execute(Job.__table__.delete())
        await session.execute(MailboxAccount.__table__.delete())
        await session.commit()

    # 1. Initial sync
    new_count = await sync_service.sync_mailbox(trigger="test_initial", limit=500)
    assert new_count > 0

    # Verify messages and queued jobs exist in DB
    async with async_session_factory() as session:
        msg_count = (await session.execute(select(func.count(EmailMessage.id)))).scalar()
        job_count = (await session.execute(select(func.count(Job.id)).where(Job.job_type == "process_email"))).scalar()
        assert msg_count == new_count
        assert job_count == new_count

    # 2. Second sync immediately after: should ingest 0 duplicates
    second_count = await sync_service.sync_mailbox(trigger="test_incremental", limit=500)
    assert second_count == 0

    # Verify message count did not change
    async with async_session_factory() as session:
        msg_count_after = (await session.execute(select(func.count(EmailMessage.id)))).scalar()
        assert msg_count_after == msg_count


@pytest.mark.asyncio
async def test_outbound_direction_detection_from_labels_and_sender():
    import datetime
    from app.integrations.mailbox.gateway import IngestedMessage, SyncResult

    class OutboundStubGateway:
        async def fetch_messages(self, after_history_id=None, limit=50):
            now = datetime.datetime.now(datetime.timezone.utc)
            return SyncResult(
                messages=[
                    IngestedMessage(
                        gmail_message_id="msg_sent_label",
                        gmail_thread_id="thread_sent_1",
                        history_id="2001",
                        direction="outbound",
                        label_ids=["SENT"],
                        sender="demo.owner@relayn.local",
                        recipients=["hr@acme.io"],
                        subject="Reaching out about Backend Engineer role",
                        sent_at=now,
                        body_plain="Hi, interested in open roles.",
                    ),
                    IngestedMessage(
                        gmail_message_id="msg_sent_sender_match",
                        gmail_thread_id="thread_sent_2",
                        history_id="2002",
                        direction="inbound",
                        label_ids=[],
                        sender="Owner <demo.owner@relayn.local>",
                        recipients=["jobs@beta.io"],
                        subject="Applying for Software Engineer",
                        sent_at=now,
                        body_plain="Attached is my resume.",
                    ),
                ],
                new_history_id="2002",
                has_more=False,
            )

    async with async_session_factory() as session:
        await session.execute(EmailMessage.__table__.delete())
        await session.execute(Job.__table__.delete())
        await session.execute(MailboxAccount.__table__.delete())
        await session.commit()

    sync_service = MailboxSyncService(gateway=OutboundStubGateway())
    count = await sync_service.sync_mailbox(trigger="test_outbound", limit=10)
    assert count == 2

    async with async_session_factory() as session:
        msgs = (await session.execute(select(EmailMessage).order_by(EmailMessage.history_id.asc()))).scalars().all()
        assert len(msgs) == 2
        assert msgs[0].direction == "outbound"
        assert msgs[0].label_ids == ["SENT"]
        assert msgs[1].direction == "outbound"


@pytest.mark.asyncio
async def test_gmail_incremental_history_paginates_and_preserves_cursor_on_truncation(monkeypatch):
    import base64
    from app.integrations.mailbox.gmail import GmailGateway

    history_calls: list[dict] = []
    pages = {
        None: {
            "historyId": "999",
            "nextPageToken": "page2",
            "history": [
                {"id": "101", "messagesAdded": [{"message": {"id": "m1"}}]},
                {"id": "102", "messagesAdded": [{"message": {"id": "m2"}}]},
            ],
        },
        "page2": {
            "historyId": "999",
            "history": [
                {"id": "103", "messagesAdded": [{"message": {"id": "m3"}}]},
            ],
        },
    }

    encoded_body = base64.urlsafe_b64encode(b"Hi, reaching out about Backend Engineer role.").decode("ascii")

    class FakeExec:
        def __init__(self, payload):
            self._payload = payload

        def execute(self):
            return self._payload

    class FakeHistory:
        def list(self, **kwargs):
            history_calls.append(kwargs)
            return FakeExec(pages[kwargs.get("pageToken")])

    class FakeMessages:
        def get(self, userId, id, format):
            return FakeExec({
                "id": id,
                "threadId": f"t_{id}",
                "historyId": "103",
                "internalDate": "1796118227000",
                "labelIds": ["SENT"],
                "snippet": "Reaching out",
                "payload": {
                    "mimeType": "text/plain",
                    "headers": [
                        {"name": "From", "value": "me@example.com"},
                        {"name": "To", "value": "hr@acme.io"},
                        {"name": "Subject", "value": "Outreach"},
                    ],
                    "body": {"data": encoded_body},
                },
            })

    class FakeUsers:
        def history(self):
            return FakeHistory()

        def messages(self):
            return FakeMessages()

    class FakeService:
        def users(self):
            return FakeUsers()

    gateway = GmailGateway.__new__(GmailGateway)
    monkeypatch.setattr(gateway, "_get_service", lambda: FakeService())

    # Full pagination collects all 3 messages across pages and advances cursor to 999
    res_full = await gateway.fetch_messages(after_history_id="100", limit=10)
    assert [m.gmail_message_id for m in res_full.messages] == ["m1", "m2", "m3"]
    assert res_full.new_history_id == "999"
    assert res_full.has_more is False
    assert history_calls[0]["historyTypes"] == ["messageAdded"]

    # Truncation at limit=2 stops before m3 and keeps cursor at 102 (NOT 999)
    res_trunc = await gateway.fetch_messages(after_history_id="100", limit=2)
    assert [m.gmail_message_id for m in res_trunc.messages] == ["m1", "m2"]
    assert res_trunc.new_history_id == "102"
    assert res_trunc.has_more is True


@pytest.mark.asyncio
async def test_backfill_query_override_preserves_existing_cursor():
    import datetime
    from app.integrations.mailbox.gateway import IngestedMessage, SyncResult

    calls: list[dict] = []

    class BackfillStubGateway:
        async def fetch_messages(self, after_history_id=None, limit=50, query_override=None):
            calls.append({"after_history_id": after_history_id, "limit": limit, "query_override": query_override})
            return SyncResult(
                messages=[
                    IngestedMessage(
                        gmail_message_id="msg_backfill_1",
                        gmail_thread_id="thread_bf_1",
                        history_id="500",
                        direction="outbound",
                        label_ids=["SENT"],
                        sender="owner@relayn.local",
                        recipients=["founder@popclub.co"],
                        subject="Application for SDE-1 Role at POPCLUB",
                        sent_at=datetime.datetime(2026, 11, 27, 8, 45, tzinfo=datetime.timezone.utc),
                        body_plain="Reaching out about SDE-1 role.",
                    )
                ],
                new_history_id="500",
                has_more=False,
            )

    async with async_session_factory() as session:
        await session.execute(EmailMessage.__table__.delete())
        await session.execute(Job.__table__.delete())
        await session.execute(MailboxAccount.__table__.delete())
        session.add(
            MailboxAccount(
                email_address="owner@relayn.local",
                sync_status="idle",
                last_history_id="9999",
            )
        )
        await session.commit()

    sync_service = MailboxSyncService(gateway=BackfillStubGateway())
    count = await sync_service.sync_mailbox(
        trigger="manual_backfill",
        limit=300,
        query_override="in:sent after:2026/10/31",
        advance_cursor=False,
    )
    assert count == 1
    assert calls == [{"after_history_id": None, "limit": 300, "query_override": "in:sent after:2026/10/31"}]

    async with async_session_factory() as session:
        mb = (await session.execute(select(MailboxAccount).limit(1))).scalar_one()
        assert mb.last_history_id == "9999"


@pytest.mark.asyncio
async def test_resync_drains_all_batches_from_last_cursor():
    import datetime
    from app.integrations.mailbox.gateway import IngestedMessage, SyncResult

    calls: list[str | None] = []

    class PagedHistoryGateway:
        async def fetch_messages(self, after_history_id=None, limit=50):
            calls.append(after_history_id)
            now = datetime.datetime.now(datetime.timezone.utc)
            if after_history_id == "100":
                return SyncResult(
                    messages=[
                        IngestedMessage(
                            gmail_message_id="msg_p1_1",
                            gmail_thread_id="t_p1_1",
                            history_id="101",
                            sender="recruiter@acme.io",
                            recipients=["owner@relayn.local"],
                            subject="Screen 1",
                            sent_at=now,
                            body_plain="Body 1",
                        ),
                        IngestedMessage(
                            gmail_message_id="msg_p1_2",
                            gmail_thread_id="t_p1_2",
                            history_id="102",
                            sender="recruiter@beta.io",
                            recipients=["owner@relayn.local"],
                            subject="Screen 2",
                            sent_at=now,
                            body_plain="Body 2",
                        ),
                    ],
                    new_history_id="102",
                    has_more=True,
                )
            if after_history_id == "102":
                return SyncResult(
                    messages=[
                        IngestedMessage(
                            gmail_message_id="msg_p2_1",
                            gmail_thread_id="t_p2_1",
                            history_id="103",
                            sender="recruiter@gamma.io",
                            recipients=["owner@relayn.local"],
                            subject="Screen 3",
                            sent_at=now,
                            body_plain="Body 3",
                        ),
                    ],
                    new_history_id="105",
                    has_more=False,
                )
            return SyncResult(messages=[], new_history_id=after_history_id, has_more=False)

    async with async_session_factory() as session:
        await session.execute(EmailMessage.__table__.delete())
        await session.execute(Job.__table__.delete())
        await session.execute(MailboxAccount.__table__.delete())
        session.add(
            MailboxAccount(
                email_address="owner@relayn.local",
                sync_status="idle",
                last_history_id="100",
                last_synced_at=datetime.datetime(2026, 12, 1, 10, 0, tzinfo=datetime.timezone.utc),
            )
        )
        await session.commit()

    sync_service = MailboxSyncService(gateway=PagedHistoryGateway())
    count = await sync_service.sync_mailbox(
        trigger="manual_trigger",
        limit=2,
        drain_on_resync=True,
    )
    assert count == 3
    assert calls == ["100", "102"]

    async with async_session_factory() as session:
        mb = (await session.execute(select(MailboxAccount).limit(1))).scalar_one()
        assert mb.last_history_id == "105"
        assert mb.sync_status == "idle"
        assert mb.last_synced_at > datetime.datetime(2026, 12, 1, 10, 0, tzinfo=datetime.timezone.utc)


@pytest.mark.asyncio
async def test_expired_history_fallback_scopes_to_last_sync_and_drains_pages(monkeypatch):
    import base64
    import datetime
    from app.integrations.mailbox.gmail import GmailGateway, SWE_CAREER_GMAIL_QUERY

    list_calls: list[dict] = []
    encoded_body = base64.urlsafe_b64encode(b"Interview invitation for Backend Engineer.").decode("ascii")

    class FakeExec:
        def __init__(self, payload):
            self._payload = payload

        def execute(self):
            return self._payload

    class ExpiredHistory:
        def list(self, **kwargs):
            raise RuntimeError("404 HistoryId expired")

    class FakeMessages:
        def list(self, **kwargs):
            list_calls.append(kwargs)
            token = kwargs.get("pageToken")
            if token is None:
                return FakeExec({
                    "messages": [{"id": "gm_1"}, {"id": "gm_2"}],
                    "nextPageToken": "tok_page2",
                })
            return FakeExec({
                "messages": [{"id": "gm_3"}],
            })

        def get(self, userId, id, format):
            return FakeExec({
                "id": id,
                "threadId": f"t_{id}",
                "historyId": "750",
                "internalDate": "1796118227000",
                "labelIds": ["INBOX"],
                "snippet": "Interview invite",
                "payload": {
                    "mimeType": "text/plain",
                    "headers": [
                        {"name": "From", "value": "talent@acme.io"},
                        {"name": "To", "value": "owner@relayn.local"},
                        {"name": "Subject", "value": f"Interview {id}"},
                    ],
                    "body": {"data": encoded_body},
                },
            })

    class FakeUsers:
        def history(self):
            return ExpiredHistory()

        def messages(self):
            return FakeMessages()

        def getProfile(self, userId):
            return FakeExec({"historyId": "9001"})

    class FakeService:
        def users(self):
            return FakeUsers()

    gateway = GmailGateway.__new__(GmailGateway)
    monkeypatch.setattr(gateway, "_get_service", lambda: FakeService())
    monkeypatch.setattr("app.integrations.mailbox.gmail.time.sleep", lambda *_: None)

    async with async_session_factory() as session:
        await session.execute(EmailMessage.__table__.delete())
        await session.execute(Job.__table__.delete())
        await session.execute(MailboxAccount.__table__.delete())
        session.add(
            MailboxAccount(
                email_address="owner@relayn.local",
                sync_status="idle",
                last_history_id="100",
                last_synced_at=datetime.datetime(2026, 12, 5, 14, 0, tzinfo=datetime.timezone.utc),
            )
        )
        await session.commit()

    sync_service = MailboxSyncService(gateway=gateway)
    count = await sync_service.sync_mailbox(
        trigger="manual_trigger",
        limit=2,
        drain_on_resync=True,
    )
    assert count == 3
    expected_query = f"({SWE_CAREER_GMAIL_QUERY}) after:2026/12/04"
    assert [c["q"] for c in list_calls] == [expected_query, expected_query]
    assert [c["pageToken"] for c in list_calls] == [None, "tok_page2"]

    async with async_session_factory() as session:
        mb = (await session.execute(select(MailboxAccount).limit(1))).scalar_one()
        assert mb.last_history_id == "9001"
        assert mb.sync_status == "idle"


@pytest.mark.asyncio
async def test_api_sync_trigger_drains_remaining_synthetic_emails():
    from httpx import ASGITransport, AsyncClient
    from app.auth.dependencies import require_authenticated_owner
    from app.main import app

    async with async_session_factory() as session:
        await session.execute(EmailMessage.__table__.delete())
        await session.execute(Job.__table__.delete())
        await session.execute(MailboxAccount.__table__.delete())
        await session.commit()

    app.dependency_overrides[require_authenticated_owner] = lambda: {
        "authenticated": True,
        "csrf_token": "test_csrf",
    }
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # First sync (initial): bounded to 200
            r1 = await client.post("/api/sync/trigger")
            assert r1.status_code == 200
            assert r1.json()["new_messages"] == 200

            # Second sync (UI resync): drains all remaining synthetic emails since last sync
            r2 = await client.post("/api/sync/trigger")
            assert r2.status_code == 200
            assert r2.json()["new_messages"] == 100

            # Purge resets both last_history_id and last_synced_at
            r_purge = await client.post("/api/settings/purge")
            assert r_purge.status_code == 200
    finally:
        app.dependency_overrides.pop(require_authenticated_owner, None)

    async with async_session_factory() as session:
        mb = (await session.execute(select(MailboxAccount).limit(1))).scalar_one()
        assert mb.last_history_id is None
        assert mb.last_synced_at is None
        assert mb.sync_status == "idle"


@pytest.mark.asyncio
async def test_gmail_history_skips_drafts_and_404_deleted_messages(monkeypatch, caplog):
    import base64
    import logging
    from app.integrations.mailbox.gmail import GmailGateway

    fetched_ids: list[str] = []
    encoded_body = base64.urlsafe_b64encode(b"Recruiter reply").decode("ascii")

    class FakeExec:
        def __init__(self, payload):
            self._payload = payload

        def execute(self):
            return self._payload

    class FakeNotFoundExec:
        def execute(self):
            raise RuntimeError(
                "HttpError 404 when requesting messages/deleted_1: "
                "\"Requested entity was not found.\" Details: \"[{'reason': 'notFound'}]\""
            )

    class FakeHistory:
        def list(self, **kwargs):
            return FakeExec({
                "historyId": "500",
                "history": [
                    {
                        "id": "201",
                        "messagesAdded": [
                            {"message": {"id": "draft_1", "labelIds": ["DRAFT"]}},
                            {"message": {"id": "spam_1", "labelIds": ["SPAM"]}},
                            {"message": {"id": "deleted_1", "labelIds": ["INBOX"]}},
                            {"message": {"id": "valid_1", "labelIds": ["INBOX"]}},
                        ],
                    }
                ],
            })

    class FakeMessages:
        def get(self, userId, id, format):
            fetched_ids.append(id)
            if id == "deleted_1":
                return FakeNotFoundExec()
            return FakeExec({
                "id": id,
                "threadId": f"t_{id}",
                "historyId": "201",
                "internalDate": "1796118227000",
                "labelIds": ["INBOX"],
                "snippet": "Recruiter reply",
                "payload": {
                    "mimeType": "text/plain",
                    "headers": [
                        {"name": "From", "value": "talent@acme.io"},
                        {"name": "To", "value": "owner@relayn.local"},
                        {"name": "Subject", "value": "Interview"},
                    ],
                    "body": {"data": encoded_body},
                },
            })

    class FakeUsers:
        def history(self):
            return FakeHistory()

        def messages(self):
            return FakeMessages()

    class FakeService:
        def users(self):
            return FakeUsers()

    gateway = GmailGateway.__new__(GmailGateway)
    monkeypatch.setattr(gateway, "_get_service", lambda: FakeService())

    with caplog.at_level(logging.ERROR, logger="relayn.gmail_gateway"):
        res = await gateway.fetch_messages(after_history_id="200", limit=10)

    assert fetched_ids == ["deleted_1", "valid_1"]
    assert [m.gmail_message_id for m in res.messages] == ["valid_1"]
    assert res.new_history_id == "500"
    assert caplog.records == []
