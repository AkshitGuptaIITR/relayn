import datetime
import pytest
from httpx import ASGITransport, AsyncClient
from app.auth.dependencies import require_authenticated_owner
from app.db.session import async_session_factory
from app.main import app
from app.models.auth import InstallationState
from app.models.career import (
    Company,
    FollowUpTask,
    Opportunity,
    OpportunityEvent,
    ReviewProposal,
)
from app.models.mailbox import EmailMessage, MailboxAccount


@pytest.mark.asyncio
async def test_phase5_followups_review_settings_and_oauth_error_redirect():
    async with async_session_factory() as session:
        await session.execute(ReviewProposal.__table__.delete())
        await session.execute(FollowUpTask.__table__.delete())
        await session.execute(OpportunityEvent.__table__.delete())
        await session.execute(Opportunity.__table__.delete())
        await session.execute(Company.__table__.delete())
        await session.execute(EmailMessage.__table__.delete())
        await session.execute(MailboxAccount.__table__.delete())
        await session.execute(InstallationState.__table__.delete())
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
                gmail_message_id="msg_rev_1",
                gmail_thread_id="thread_rev_1",
                sender="talent@linear.app",
                recipients=["owner@example.com"],
                subject="Next steps for Founding Engineer",
                sent_at=now - datetime.timedelta(hours=5),
                snippet="Would love to invite you to a system design screen",
                body_plain="Full body",
                classification_evidence="invite you to a system design screen",
            )
            session.add(email)

            company = Company(name="Linear", domain="linear.app")
            session.add(company)
            await session.flush()

            opp = Opportunity(
                company_id=company.id,
                role_title="Software Engineer",
                opportunity_type="application",
                status="applied",
            )
            session.add(opp)
            await session.flush()

            overdue_task = FollowUpTask(
                opportunity_id=opp.id,
                title="Send interview availability",
                description="Reply with Tuesday/Wednesday slots",
                due_date=(now - datetime.timedelta(days=2)).date(),
                status="pending",
            )
            completed_task = FollowUpTask(
                opportunity_id=opp.id,
                title="Submit portfolio link",
                due_date=(now - datetime.timedelta(days=4)).date(),
                status="completed",
            )
            session.add_all([overdue_task, completed_task])

            proposal = ReviewProposal(
                email_message_id=email.id,
                opportunity_id=opp.id,
                proposal_type="ambiguous_role_or_match",
                proposed_changes={
                    "company_name": "Linear",
                    "role_title": "Founding Engineer",
                    "stage": "screening",
                    "confidence": 0.78,
                    "reason": "Role title updated in reply",
                },
                status="pending",
            )
            session.add(proposal)
            await session.commit()
            proposal_id = str(proposal.id)
            opp_id = str(opp.id)

        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Flat follow-ups endpoint returns pending & resolved with overdue flag
            fu_all = await client.get("/api/career/follow-ups")
            assert fu_all.status_code == 200
            tasks = fu_all.json()
            assert len(tasks) == 2
            pending = [t for t in tasks if t["status"] == "pending"]
            assert len(pending) == 1
            assert pending[0]["company_name"] == "Linear"
            assert pending[0]["is_overdue"] is True

            # 2. Review proposals include email evidence and current opportunity fields
            rev_pending = await client.get("/api/career/review-proposals?status=pending")
            assert rev_pending.status_code == 200
            proposals = rev_pending.json()
            assert len(proposals) == 1
            assert proposals[0]["email_subject"] == "Next steps for Founding Engineer"
            assert proposals[0]["gmail_thread_id"] == "thread_rev_1"
            assert proposals[0]["current_role_title"] == "Software Engineer"
            assert proposals[0]["current_status"] == "applied"

            # 3. Resolving with action=edited applies edited role & stage to opportunity
            resolve_res = await client.post(
                f"/api/career/review-proposals/{proposal_id}/resolve?action=edited",
                json={"role_title": "Founding Backend Engineer", "stage": "interviewing"},
            )
            assert resolve_res.status_code == 200

            opp_res = await client.get(f"/api/career/opportunities/{opp_id}")
            assert opp_res.status_code == 200
            opp_data = opp_res.json()
            assert opp_data["role_title"] == "Founding Backend Engineer"
            assert opp_data["status"] == "interviewing"
            assert any(e["event_type"] == "review_resolved" for e in opp_data["events"])

            rev_resolved = await client.get("/api/career/review-proposals?status=resolved")
            assert rev_resolved.status_code == 200
            assert len(rev_resolved.json()) == 1
            assert rev_resolved.json()[0]["status"] == "edited"

            # 4. Settings validation & real AI metadata
            bad_tz = await client.patch("/api/settings", json={"timezone": "Not/A_Zone"})
            assert bad_tz.status_code == 422

            good_tz = await client.patch(
                "/api/settings",
                json={"timezone": "Asia/Kolkata", "is_demo_mode": True},
            )
            assert good_tz.status_code == 200
            settings_data = good_tz.json()
            assert settings_data["timezone"] == "Asia/Kolkata"
            assert settings_data["is_demo_mode"] is True
            assert "ai_model" in settings_data
            assert "google_oauth_configured" in settings_data

            # 5. OAuth consent denial without code redirects cleanly to /settings?error=access_denied
            oauth_err = await client.get(
                "/api/auth/google/callback?error=access_denied",
                follow_redirects=False,
            )
            assert oauth_err.status_code in (302, 307)
            assert "/settings?error=access_denied" in oauth_err.headers["location"]
    finally:
        app.dependency_overrides.pop(require_authenticated_owner, None)
