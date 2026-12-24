import datetime
import uuid
from unittest.mock import MagicMock

import pytest
from sqlalchemy import select

from app.db.session import async_session_factory
from app.integrations.mailbox.gmail import GmailGateway
from app.models.career import Company, Milestone, Opportunity
from app.services.html_text import html_to_text
from app.services.matching import company_key, next_status, roles_compatible
from app.services.milestones import MilestoneFacts, upsert_milestone
from app.services.senders import company_domain_from, is_bulk_mail, is_machine_address
from app.services.sources import infer_source

UTC = datetime.timezone.utc


def day(n: int) -> datetime.datetime:
    return datetime.datetime(2026, 12, n, 10, tzinfo=UTC)


def test_company_names_match_without_legal_suffix():
    assert company_key("Acme Technologies Pvt. Ltd.") == company_key("ACME")
    assert company_key("Acme") != company_key("Acmeon")


@pytest.mark.parametrize(
    ("a", "b", "same"),
    [
        ("Backend Engineer", "Senior Backend Engineer", True),
        ("SDE", "Software Engineer", True),
        ("AI Engineer", "Backend Engineer", False),
        ("Forward Deployed Engineer", "FDE", True),
        ("Software Engineer", "AI Engineer", True),  # a generic title fits anything
    ],
)
def test_roles_compatible(a, b, same):
    assert roles_compatible(a, b) is same


@pytest.mark.parametrize(
    ("current", "proposed", "email", "closed", "active", "expected"),
    [
        ("interviewing", "applied", 5, None, 4, "interviewing"),  # never moves back
        ("applied", "interviewing", 5, None, 4, "interviewing"),
        ("rejected", "interviewing", 9, 5, None, "interviewing"),  # a newer interview reopens it
        ("rejected", "interviewing", 3, 5, None, "rejected"),  # an older one processed late does not
        ("rejected", "applied", 9, 5, None, "rejected"),  # an acknowledgement proves nothing
        ("interviewing", "rejected", 3, None, 6, "interviewing"),  # a rejection older than the progress
        ("interviewing", "rejected", 8, None, 6, "rejected"),
    ],
)
def test_next_status_uses_dates(current, proposed, email, closed, active, expected):
    assert (
        next_status(
            current,
            proposed,
            email_at=day(email),
            closed_at=day(closed) if closed else None,
            last_active_at=day(active) if active else None,
        )
        == expected
    )


def test_sender_rules():
    assert is_bulk_mail("LinkedIn <jobalerts-noreply@linkedin.com>", "AI Engineer: new jobs")
    assert not is_bulk_mail("Priya <priya@northlight.example>", "Your interview")
    assert is_machine_address("no-reply@ashbyhq.com")
    assert not is_machine_address("priya@northlight.example")
    # A hiring tool or a private mailbox never names the employer
    assert company_domain_from("no-reply@ashbyhq.com") is None
    assert company_domain_from("someone@gmail.com") is None
    assert company_domain_from("priya@northlight.example") == "northlight.example"


def test_infer_source():
    assert infer_source("me@x.example", "Hi", "", "outbound", "candidate_outreach_sent") == "cold_email"
    assert infer_source("jobs-noreply@linkedin.com", "Application sent", "", "inbound", "application_submitted") == "linkedin"
    assert infer_source("no-reply@ashbyhq.com", "Thanks for applying", "", "inbound", "application_submitted") == "company_site"
    assert infer_source("ana@agency.example", "A role for you", "", "inbound", "recruiter_outreach") == "recruiter"


def test_html_body_keeps_links_and_drops_hidden_text():
    text = html_to_text(
        "<head><style>p{color:red}</style></head><div style='display:none'>preheader</div>"
        "<p>Hi Sam,<br>pick a slot <a href='https://cal.example/x'>here</a>.</p>"
    )
    assert "preheader" not in text and "color" not in text
    assert "Hi Sam," in text
    assert "https://cal.example/x" in text


def test_gmail_reads_html_only_messages():
    import base64

    data = base64.urlsafe_b64encode(b"<p>Your interview is <b>booked</b></p>").decode()
    message = {
        "id": "m1",
        "threadId": "t1",
        "historyId": "5",
        "internalDate": "1766484000000",
        "labelIds": ["INBOX"],
        "payload": {
            "mimeType": "multipart/alternative",
            "headers": [
                {"name": "From", "value": "Priya <priya@northlight.example>"},
                {"name": "To", "value": "Sam <sam@example.com>"},
                {"name": "Cc", "value": "\"Moreau, Ines\" <ines@northlight.example>"},
                {"name": "Subject", "value": "Interview"},
            ],
            "parts": [{"mimeType": "text/html", "body": {"data": data}}],
        },
    }
    service = MagicMock()
    service.users().messages().get().execute.return_value = message
    parsed = GmailGateway(encrypted_credentials="x", oauth_service=None)._fetch_message_detail(service, "m1")
    assert "Your interview is booked" in parsed.body_plain
    assert any("ines@northlight.example" in r for r in parsed.recipients)
    assert len(parsed.recipients) == 2


async def _opportunity(session) -> uuid.UUID:
    company = Company(name="Northlight")
    session.add(company)
    await session.flush()
    opportunity = Opportunity(company_id=company.id, role_title="AI Engineer", status="interviewing")
    session.add(opportunity)
    await session.flush()
    return opportunity.id


@pytest.mark.asyncio
async def test_milestones_are_not_duplicated_and_can_be_rescheduled(empty_db):
    def facts(**kwargs) -> MilestoneFacts:
        return MilestoneFacts(
            title="Technical interview", milestone_type="interview", round_category="technical_screen", round_number=1, **kwargs
        )

    async with async_session_factory() as session:
        opp = await _opportunity(session)
        first, created = await upsert_milestone(session, opp, facts(scheduled_at=day(20)), known_at=day(10), owner_tz=UTC)
        assert created
        # The reminder email repeats the same interview
        same, created = await upsert_milestone(session, opp, facts(scheduled_at=day(20)), known_at=day(18), owner_tz=UTC)
        assert not created and same.id == first.id
        # Moved to another day before it took place
        moved, created = await upsert_milestone(session, opp, facts(scheduled_at=day(23)), known_at=day(19), owner_tz=UTC)
        assert not created and moved.scheduled_at == day(23)
        # The calendar sets the exact time, and a later email cannot change it
        await upsert_milestone(
            session, opp, facts(scheduled_at=day(23), calendar_event_id="g1"), known_at=day(19), owner_tz=UTC
        )
        kept, _ = await upsert_milestone(session, opp, facts(scheduled_at=day(24)), known_at=day(20), owner_tz=UTC)
        assert kept.scheduled_at == day(23)
        assert len((await session.execute(select(Milestone))).scalars().all()) == 1
