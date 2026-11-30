import datetime
import pytest
from httpx import ASGITransport, AsyncClient
from app.auth.dependencies import require_authenticated_owner
from app.db.session import async_session_factory
from app.main import app
from app.models.career import (
    Company,
    Contact,
    Opportunity,
    OpportunityContact,
    OpportunityEvent,
)
from app.models.mailbox import EmailMessage, MailboxAccount


@pytest.mark.asyncio
async def test_opportunity_detail_patch_and_contacts_endpoints():
    async with async_session_factory() as session:
        await session.execute(OpportunityContact.__table__.delete())
        await session.execute(OpportunityEvent.__table__.delete())
        await session.execute(Opportunity.__table__.delete())
        await session.execute(Contact.__table__.delete())
        await session.execute(Company.__table__.delete())
        await session.execute(EmailMessage.__table__.delete())
        await session.execute(MailboxAccount.__table__.delete())
        await session.commit()

    app.dependency_overrides[require_authenticated_owner] = lambda: {
        "authenticated": True,
        "csrf_token": "test_csrf",
    }

    try:
        now = datetime.datetime.now(datetime.timezone.utc)
        async with async_session_factory() as session:
            mailbox = MailboxAccount(email_address="owner@example.com")
            session.add(mailbox)
            await session.flush()

            email = EmailMessage(
                mailbox_id=mailbox.id,
                gmail_message_id="gmail_msg_1",
                gmail_thread_id="gmail_thread_1",
                sender="sarah@stripe.com",
                recipients=["owner@example.com"],
                subject="Stripe Staff Backend Engineer",
                sent_at=now - datetime.timedelta(days=2),
                snippet="We would love to schedule a screen",
                body_plain="Full email body",
                classification_evidence="love to schedule a screen",
            )
            session.add(email)

            company = Company(name="Stripe", domain="stripe.com")
            session.add(company)
            await session.flush()

            contact = Contact(
                company_id=company.id,
                name="Sarah Connor",
                email="sarah@stripe.com",
                role="recruiter",
                linkedin_url="https://linkedin.com/in/sarah-connor",
            )
            session.add(contact)

            opp = Opportunity(
                company_id=company.id,
                role_title="Backend Engineer",
                opportunity_type="application",
                status="applied",
            )
            session.add(opp)
            await session.flush()

            session.add(OpportunityContact(opportunity_id=opp.id, contact_id=contact.id))
            session.add(
                OpportunityEvent(
                    opportunity_id=opp.id,
                    email_message_id=email.id,
                    event_type="application_submitted",
                    summary="Applied to Stripe",
                    occurred_at=now - datetime.timedelta(days=2),
                    provenance="inferred",
                )
            )
            await session.commit()
            opp_id = str(opp.id)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Opportunity detail includes source_emails and gmail_thread_id
            detail_res = await client.get(f"/api/career/opportunities/{opp_id}")
            assert detail_res.status_code == 200
            detail = detail_res.json()
            assert len(detail["source_emails"]) == 1
            assert detail["source_emails"][0]["gmail_thread_id"] == "gmail_thread_1"
            assert detail["events"][0]["gmail_thread_id"] == "gmail_thread_1"
            assert detail["record_version"] == 1

            # 2. Stale expected_version returns 409
            conflict_res = await client.patch(
                f"/api/career/opportunities/{opp_id}",
                json={"status": "screening", "expected_version": 999},
            )
            assert conflict_res.status_code == 409

            # 3. Valid PATCH updates fields, sets manual provenance, and appends audit event
            patch_res = await client.patch(
                f"/api/career/opportunities/{opp_id}",
                json={
                    "status": "interviewing",
                    "role_title": "Staff Backend Engineer",
                    "notes": "Focus on distributed consensus",
                    "expected_version": 1,
                },
            )
            assert patch_res.status_code == 200
            patched = patch_res.json()
            assert patched["status"] == "interviewing"
            assert patched["role_title"] == "Staff Backend Engineer"
            assert patched["notes"] == "Focus on distributed consensus"
            assert patched["provenance"] == "manual"
            assert patched["record_version"] == 2
            assert any(ev["event_type"] == "manual_update" for ev in patched["events"])

            # 4. Contacts directory returns Sarah Connor with Stripe opportunity link
            contacts_res = await client.get("/api/career/contacts")
            assert contacts_res.status_code == 200
            contacts = contacts_res.json()
            assert len(contacts) == 1
            assert contacts[0]["name"] == "Sarah Connor"
            assert contacts[0]["company_name"] == "Stripe"
            assert len(contacts[0]["opportunities"]) == 1
            assert contacts[0]["opportunities"][0]["role_title"] == "Staff Backend Engineer"
    finally:
        app.dependency_overrides.pop(require_authenticated_owner, None)
