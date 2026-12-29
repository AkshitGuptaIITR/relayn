"""The local MCP server that lets Claude read Relayn's records."""

import datetime
import json
import os
import sys

import pytest
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.mcpserver.exceptions import ToolError
from sqlalchemy import text
from typer.testing import CliRunner

from app.cli import app as cli
from app.core.config import settings
from app.db.session import async_session_factory
from app.mcp_server import list_applications, read_only_session, server
from app.models.career import Company, Opportunity, OpportunityEvent, OpportunityStatus
from app.models.mailbox import MailboxAccount

UTC = datetime.timezone.utc


@pytest.fixture
async def records(empty_db):
    """Three applications: contact on 1, 10 and 20 December, plus one without a timeline."""
    async with async_session_factory() as session:
        session.add(
            MailboxAccount(
                email_address="sam@example.com", last_synced_at=datetime.datetime(2026, 12, 20, 9, 0, tzinfo=UTC)
            )
        )
        for name, role, status, days in (
            ("Northlight", "AI Engineer", "no_reply", (1,)),
            ("Fernway 100%", "Backend Engineer", "interviewing", (5, 10)),
            ("Tidepool", "AI Engineer", "applied", (20,)),
            ("Untouched", "Designer", "applied", ()),
        ):
            company = Company(name=name)
            session.add(company)
            await session.flush()
            opportunity = Opportunity(
                company_id=company.id, role_title=role, status=status,
                status_before_no_reply="screening" if status == "no_reply" else None,
            )
            session.add(opportunity)
            await session.flush()
            for day in days:
                session.add(
                    OpportunityEvent(
                        opportunity_id=opportunity.id, event_type="general_update", summary="Private note",
                        occurred_at=datetime.datetime(2026, 12, day, 12, 0, tzinfo=UTC),
                    )
                )
        await session.commit()


@pytest.mark.asyncio
async def test_lists_and_counts(records):
    result = await list_applications()
    assert [a.company for a in result.applications] == ["Tidepool", "Fernway 100%", "Northlight", "Untouched"]
    assert (result.total, result.active, result.matching, result.shown) == (4, 3, 4, 4)
    assert set(result.counts_by_status) == {s.value for s in OpportunityStatus}
    assert result.counts_by_status["applied"] == 2 and result.counts_by_status["offer"] == 0

    fernway, northlight, untouched = result.applications[1:]
    assert (fernway.first_contact, fernway.last_contact) == (datetime.date(2026, 12, 5), datetime.date(2026, 12, 10))
    assert northlight.stage_before_no_reply == "screening"
    assert untouched.last_contact is None
    assert "Private note" not in result.model_dump_json()


@pytest.mark.asyncio
async def test_filters_do_not_change_the_counts(records):
    by_status = await list_applications(status=OpportunityStatus.APPLIED, limit=1)
    assert (by_status.matching, by_status.shown, by_status.total) == (2, 1, 4)
    assert [a.company for a in (await list_applications(search=" ai eng ")).applications] == ["Tidepool", "Northlight"]
    # A percent sign is searched for, not used as a wildcard
    assert [a.company for a in (await list_applications(search="%")).applications] == ["Fernway 100%"]


@pytest.mark.asyncio
async def test_an_empty_relayn_is_no_error(empty_db):
    result = await list_applications()
    assert (result.total, result.applications, result.gmail_read_until) == (0, [], None)


@pytest.mark.asyncio
async def test_postgres_refuses_changes(records):
    with pytest.raises(ToolError, match="ReadOnlySQLTransactionError"):
        async with read_only_session() as session:
            await session.execute(text("DELETE FROM opportunities"))
    assert (await list_applications()).total == 4


@pytest.mark.asyncio
async def test_tools_say_what_they_may_do():
    tools = {t.name: t.annotations for t in await server.list_tools()}
    assert {name for name, a in tools.items() if a.read_only_hint} == {"list_applications", "find_unsaved_emails"}
    assert set(tools) - {"list_applications", "find_unsaved_emails"} == {
        "start_check", "save_emails", "import_emails", "finish_check"
    }
    assert not any(a.destructive_hint for a in tools.values())


def started_by_claude(database_url: str, **env: str) -> StdioServerParameters:
    """Start it exactly as `mcp-config` tells the Claude app to, from an unrelated folder."""
    config = json.loads(CliRunner().invoke(cli, ["mcp-config"]).stdout)["mcpServers"]["relayn"]
    assert config["command"] == sys.executable
    return StdioServerParameters(
        command=config["command"], args=config["args"], cwd=os.path.abspath(os.sep),
        env={**os.environ, "DATABASE_URL": database_url, **env},
    )


@pytest.mark.asyncio
async def test_a_real_client_can_call_it(records):
    async with stdio_client(started_by_claude(settings.DATABASE_URL)) as streams, ClientSession(*streams) as client:
        await client.initialize()
        result = await client.call_tool("list_applications", {"status": "interviewing"})
        assert not result.is_error
        assert [a["company"] for a in result.structured_content["applications"]] == ["Fernway 100%"]
        wrong = await client.call_tool("list_applications", {"status": "maybe"})
        assert wrong.is_error


@pytest.mark.asyncio
async def test_it_explains_a_stopped_database_without_the_password():
    unreachable = "postgresql+asyncpg://relayn:hunter2@127.0.0.1:1/relayn"
    async with stdio_client(started_by_claude(unreachable)) as streams, ClientSession(*streams) as client:
        await client.initialize()
        result = await client.call_tool("list_applications", {})
        message = result.content[0].text
        assert result.is_error and "Start PostgreSQL" in message and "hunter2" not in message


@pytest.mark.asyncio
async def test_a_whole_check_through_a_real_client(empty_db):
    email = {
        "gmail_message_id": "1a2b3c4d5e6f7a8b", "gmail_thread_id": "1a2b3c4d5e6f7a8b", "direction": "inbound",
        "sender": "Ines <ines@northlight.example>", "recipients": ["sam@example.com"], "subject": "Interview",
        "sent_at": "2026-11-02T10:00:00+05:30", "excerpt": "We would like to invite you to an interview.",
        "result": {"primary_category": "career_direct", "company_name": "Northlight", "role_title": "AI Engineer",
                   "current_stage": "interviewing", "event_type": "interview_scheduled", "confidence": 0.95},
    }
    params = started_by_claude(settings.DATABASE_URL, MAIL_READER="claude")
    async with stdio_client(params) as streams, ClientSession(*streams) as client:
        await client.initialize()

        async def call(name: str, **args):
            result = await client.call_tool(name, args)
            assert not result.is_error, result.content
            return result.structured_content

        assert (await call("start_check", owner_email="sam@example.com"))["read_until"] is None
        assert (await call("find_unsaved_emails", gmail_message_ids=[email["gmail_message_id"]]))["result"]
        report = await call("save_emails", emails=[email])
        assert report["outcomes"] == {"saved": 1} and report["emails"][0]["status"] == "interviewing"
        done = await call("finish_check", read_until="2026-11-03T00:00:00+05:30")
        assert done["state"]["applications"] == 1 and done["moved_to_no_reply"] == 0
        assert (await call("list_applications"))["counts_by_status"]["interviewing"] == 1
