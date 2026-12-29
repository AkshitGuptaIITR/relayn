"""Review Queue decisions must not undo what newer emails or the owner established."""

import datetime

import pytest
from httpx import ASGITransport, AsyncClient

from app.auth.dependencies import require_authenticated_owner
from app.core.config import settings
from app.db.session import async_session_factory
from app.main import app
from app.models.career import Company, Opportunity, ReviewProposal
from app.models.mailbox import EmailMessage, MailboxAccount
from app.services.claude_mail import ReadEmail, finish_check, save_emails, start_check

OWNER = "sam@example.com"


@pytest.fixture
async def client(empty_db, monkeypatch):
    monkeypatch.setattr(settings, "MAIL_READER", "claude")
    app.dependency_overrides[require_authenticated_owner] = lambda: {"authenticated": True, "csrf_token": "x"}
    try:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
            yield http
    finally:
        app.dependency_overrides.pop(require_authenticated_owner, None)


def email(number: int, day: int, **result) -> ReadEmail:
    return ReadEmail.model_validate(
        {
            "gmail_message_id": f"{number:016x}", "gmail_thread_id": f"{number:016x}", "direction": "inbound",
            "sender": "Northlight <jobs@northlight.example>", "recipients": [OWNER], "subject": "Your application",
            "sent_at": f"2026-11-{day:02d}T10:00:00+05:30",
            "result": {"primary_category": "career_direct", "company_name": "Northlight", "confidence": 0.95} | result,
        }
    )


async def pending(client: AsyncClient) -> list[dict]:
    return (await client.get("/api/career/review-proposals?status=pending")).json()


async def opportunity(client: AsyncClient, opportunity_id: str) -> dict:
    return (await client.get(f"/api/career/opportunities/{opportunity_id}")).json()


async def flagged(client: AsyncClient, *, role: str, status: str, proposed_role: str, proposed_stage: str | None):
    """An opportunity as it is now, with a proposal that was made earlier. Returns both IDs."""
    async with async_session_factory() as session:
        mailbox = MailboxAccount(email_address=OWNER)
        company = Company(name="Northlight")
        session.add_all([mailbox, company])
        await session.flush()
        message = EmailMessage(
            mailbox_id=mailbox.id, gmail_message_id="m1", gmail_thread_id="t1", sender="jobs@northlight.example",
            recipients=[OWNER], subject="Your application", sent_at=datetime.datetime.now(datetime.timezone.utc),
        )
        opp = Opportunity(company_id=company.id, role_title=role, opportunity_type="application", status=status)
        session.add_all([message, opp])
        await session.flush()
        proposal = ReviewProposal(
            email_message_id=message.id, opportunity_id=opp.id, proposal_type="ambiguous_role_or_match",
            proposed_changes={"role_title": proposed_role, "stage": proposed_stage}, status="pending",
        )
        session.add(proposal)
        await session.commit()
        return str(proposal.id), str(opp.id)


@pytest.mark.asyncio
async def test_accepting_an_old_email_keeps_a_later_rejection(client):
    await start_check(OWNER)
    await save_emails([
        email(1, 2, current_stage="applied", event_type="application_submitted"),
        email(2, 9, current_stage="rejected", event_type="rejection_received", role_title="Platform Engineer"),
    ])
    [proposal] = await pending(client)
    assert (proposal["current_status"], proposal["proposed_changes"]["stage"]) == ("rejected", "applied")

    done = await client.post(f"/api/career/review-proposals/{proposal['id']}/resolve?action=accepted")
    assert done.status_code == 200

    after = await opportunity(client, proposal["opportunity_id"])
    assert (after["role_title"], after["status"], after["provenance"]) == ("Platform Engineer", "rejected", "confirmed")
    assert await pending(client) == []


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["lead", "applied", "interviewing", "offer", "no_reply", "closed", "withdrawn"])
async def test_accepting_never_changes_the_stage(client, status):
    proposal_id, opp_id = await flagged(
        client, role="Platform Engineer", status=status, proposed_role="Software Engineer", proposed_stage="screening"
    )
    await client.post(f"/api/career/review-proposals/{proposal_id}/resolve?action=accepted")
    after = await opportunity(client, opp_id)
    assert (after["role_title"], after["status"]) == ("Platform Engineer", status)


@pytest.mark.asyncio
async def test_accepting_fills_in_a_role_that_was_unknown(client):
    proposal_id, opp_id = await flagged(
        client, role="Software Engineer", status="applied", proposed_role="Platform Engineer", proposed_stage=None
    )
    await client.post(f"/api/career/review-proposals/{proposal_id}/resolve?action=accepted")
    assert (await opportunity(client, opp_id))["role_title"] == "Platform Engineer"


@pytest.mark.asyncio
async def test_accepting_does_not_swap_one_generic_role_for_another(client):
    proposal_id, opp_id = await flagged(
        client, role="Unknown role", status="applied", proposed_role="Software Engineer", proposed_stage="applied"
    )
    await client.post(f"/api/career/review-proposals/{proposal_id}/resolve?action=accepted")
    assert (await opportunity(client, opp_id))["role_title"] == "Unknown role"


@pytest.mark.asyncio
async def test_editing_changes_only_what_the_owner_sent(client):
    proposal_id, opp_id = await flagged(
        client, role="Software Engineer", status="interviewing", proposed_role="Software Engineer",
        proposed_stage="applied",
    )
    await client.post(
        f"/api/career/review-proposals/{proposal_id}/resolve?action=edited", json={"role_title": "Platform Engineer"}
    )
    after = await opportunity(client, opp_id)
    assert (after["role_title"], after["status"]) == ("Platform Engineer", "interviewing")


@pytest.mark.asyncio
async def test_the_owner_can_still_move_a_stage_back_by_editing(client):
    proposal_id, opp_id = await flagged(
        client, role="Platform Engineer", status="interviewing", proposed_role="Platform Engineer",
        proposed_stage="interviewing",
    )
    await client.post(f"/api/career/review-proposals/{proposal_id}/resolve?action=edited", json={"stage": "applied"})
    assert (await opportunity(client, opp_id))["status"] == "applied"


@pytest.mark.asyncio
async def test_a_review_is_not_contact_with_the_company(client):
    now = datetime.datetime.now(datetime.timezone.utc)
    await start_check(OWNER)
    old = email(1, 2, current_stage="applied", event_type="application_submitted")
    await save_emails([old.model_copy(update={"sent_at": now - datetime.timedelta(days=40)})])
    [proposal] = await pending(client)
    await client.post(f"/api/career/review-proposals/{proposal['id']}/resolve?action=accepted")
    await finish_check(now)
    assert (await opportunity(client, proposal["opportunity_id"]))["status"] == "no_reply"
