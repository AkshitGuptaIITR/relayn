import datetime
import pytest
from httpx import ASGITransport, AsyncClient
from app.auth.dependencies import require_authenticated_owner
from app.db.session import async_session_factory
from app.main import app
from app.models.career import (
    Company,
    FollowUpTask,
    Milestone,
    Opportunity,
    OpportunityEvent,
    ReviewProposal,
)


@pytest.mark.asyncio
async def test_analytics_funnel_endpoint_honesty_and_math():
    # Clean career tables
    async with async_session_factory() as session:
        await session.execute(ReviewProposal.__table__.delete())
        await session.execute(FollowUpTask.__table__.delete())
        await session.execute(Milestone.__table__.delete())
        await session.execute(OpportunityEvent.__table__.delete())
        await session.execute(Opportunity.__table__.delete())
        await session.execute(Company.__table__.delete())
        await session.commit()

    app.dependency_overrides[require_authenticated_owner] = lambda: {
        "authenticated": True,
        "csrf_token": "test_csrf",
    }

    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            # 1. Empty state returns exact zeros (never fabricated minimums)
            empty_res = await client.get("/api/career/analytics/funnel")
            assert empty_res.status_code == 200
            empty_data = empty_res.json()
            assert empty_data["summary"]["total_opportunities"] == 0
            assert empty_data["summary"]["offer_rate"] == 0.0
            assert empty_data["summary"]["interview_rate"] == 0.0
            assert all(stage["count"] == 0 for stage in empty_data["funnel_stages"])
            assert empty_data["stale_opportunities"] == []
            assert empty_data["sankey_nodes"] == []
            assert empty_data["sankey_links"] == []

            # 2. Seed realistic mixed opportunities
            now = datetime.datetime.now(datetime.timezone.utc)
            async with async_session_factory() as session:
                c_offer = Company(name="Stripe", domain="stripe.com")
                c_rej_after_iv = Company(name="Acme", domain="acme.dev")
                c_stale = Company(name="SlowCorp", domain="slowcorp.io")
                c_lead = Company(name="CloudCo", domain="cloudco.ai")
                c_withdrawn = Company(name="OptOut", domain="optout.io")
                session.add_all([c_offer, c_rej_after_iv, c_stale, c_lead, c_withdrawn])
                await session.flush()

                opp_offer = Opportunity(
                    company_id=c_offer.id,
                    role_title="Staff Backend Engineer",
                    opportunity_type="application",
                    status="offer",
                )
                opp_rej_iv = Opportunity(
                    company_id=c_rej_after_iv.id,
                    role_title="Senior Platform Engineer",
                    opportunity_type="application",
                    status="rejected",
                )
                opp_stale = Opportunity(
                    company_id=c_stale.id,
                    role_title="Systems Engineer",
                    opportunity_type="application",
                    status="applied",
                )
                opp_lead = Opportunity(
                    company_id=c_lead.id,
                    role_title="Principal Engineer",
                    opportunity_type="lead",
                    status="lead",
                )
                opp_withdrawn = Opportunity(
                    company_id=c_withdrawn.id,
                    role_title="Backend Engineer",
                    opportunity_type="application",
                    status="withdrawn",
                )
                session.add_all([opp_offer, opp_rej_iv, opp_stale, opp_lead, opp_withdrawn])
                await session.flush()

                session.add_all([
                    OpportunityEvent(
                        opportunity_id=opp_offer.id,
                        event_type="offer_received",
                        summary="Offer extended",
                        occurred_at=now - datetime.timedelta(days=1),
                    ),
                    OpportunityEvent(
                        opportunity_id=opp_rej_iv.id,
                        event_type="interview_scheduled",
                        summary="Tech round scheduled",
                        occurred_at=now - datetime.timedelta(days=8),
                    ),
                    OpportunityEvent(
                        opportunity_id=opp_rej_iv.id,
                        event_type="rejection_received",
                        summary="Rejected after loop",
                        occurred_at=now - datetime.timedelta(days=3),
                    ),
                    OpportunityEvent(
                        opportunity_id=opp_stale.id,
                        event_type="application_submitted",
                        summary="Applied via portal",
                        occurred_at=now - datetime.timedelta(days=24),
                    ),
                    OpportunityEvent(
                        opportunity_id=opp_lead.id,
                        event_type="recruiter_outreach",
                        summary="Inbound recruiter email",
                        occurred_at=now - datetime.timedelta(days=2),
                    ),
                ])
                session.add(
                    FollowUpTask(
                        opportunity_id=opp_lead.id,
                        title="Reply to recruiter",
                        due_date=(now - datetime.timedelta(days=1)).date(),
                        status="pending",
                    )
                )
                session.add(
                    Milestone(
                        opportunity_id=opp_offer.id,
                        title="Offer Discussion",
                        milestone_type="interview",
                        round_category="hiring_manager",
                        scheduled_at=now + datetime.timedelta(days=2),
                        status="pending",
                    )
                )
                # Past interview & past deadline on active opportunities should be excluded
                session.add_all([
                    Milestone(
                        opportunity_id=opp_offer.id,
                        title="Past Technical Screen",
                        milestone_type="interview",
                        round_category="technical_screen",
                        scheduled_at=now - datetime.timedelta(hours=2),
                        status="pending",
                    ),
                    Milestone(
                        opportunity_id=opp_stale.id,
                        title="Past Coding Assignment",
                        milestone_type="technical_assessment",
                        scheduled_date=now.date() - datetime.timedelta(days=1),
                        status="pending",
                    ),
                    # Future interview on a rejected opportunity should also be excluded
                    Milestone(
                        opportunity_id=opp_rej_iv.id,
                        title="Cancelled Future Loop",
                        milestone_type="interview",
                        scheduled_at=now + datetime.timedelta(days=1),
                        status="pending",
                    ),
                ])
                await session.commit()

            res = await client.get("/api/career/analytics/funnel")
            assert res.status_code == 200
            data = res.json()

            summary = data["summary"]
            assert summary["total_opportunities"] == 5
            assert summary["active_pipeline"] == 3  # offer, applied, lead (excludes rejected, withdrawn)
            assert summary["offers_count"] == 1
            assert summary["rejected_count"] == 1
            assert summary["withdrawn_count"] == 1
            assert summary["applications_count"] == 4
            assert summary["leads_count"] == 1
            assert summary["pending_follow_ups_count"] == 1
            assert summary["overdue_follow_ups_count"] == 1
            assert summary["upcoming_interviews_count"] == 1
            # Both opp_offer and opp_rej_iv reached interviewing -> 2 / 5 = 0.4
            assert summary["interview_rate"] == 0.4
            assert summary["offer_rate"] == 0.2

            # Monotonic funnel verification
            funnel_counts = [s["count"] for s in data["funnel_stages"]]
            assert funnel_counts == [5, 2, 2, 2, 1]
            assert all(funnel_counts[i] >= funnel_counts[i + 1] for i in range(len(funnel_counts) - 1))

            # Status distribution includes withdrawn
            dist = {item["status"]: item["count"] for item in data["status_distribution"]}
            assert dist["withdrawn"] == 1
            assert dist["offer"] == 1
            assert dist["rejected"] == 1

            # Stale watchlist detects SlowCorp (>= 14 days idle)
            stale_companies = [item["company_name"] for item in data["stale_opportunities"]]
            assert stale_companies == ["SlowCorp"]
            assert data["stale_opportunities"][0]["days_since_activity"] >= 24

            # Briefing items populated (only active, non-past milestones)
            assert len(data["priority_follow_ups"]) == 1
            assert data["priority_follow_ups"][0]["is_overdue"] is True
            assert [m["title"] for m in data["upcoming_milestones"]] == ["Offer Discussion"]
            assert len(data["recent_activity"]) == 5

            opps_res = await client.get("/api/career/opportunities")
            assert opps_res.status_code == 200
            by_company = {item["company_name"]: item for item in opps_res.json()}
            assert by_company["Stripe"]["upcoming_interviews_count"] == 1
            assert by_company["Acme"]["upcoming_interviews_count"] == 0

            # Sankey flow conservation: entry == outcomes == 5, zero fake ghosted/screen nodes
            s_nodes = {n["id"]: n for n in data["sankey_nodes"]}
            s_links = data["sankey_links"]
            assert all(link["value"] > 0 for link in s_links)
            assert "outcome_ghosted" not in s_nodes
            entry_sum = sum(n["count"] for n in s_nodes.values() if n["column"] == 0)
            outcome_sum = sum(n["count"] for n in s_nodes.values() if n["column"] == 4)
            assert entry_sum == 5
            assert outcome_sum == 5
            for node_id, node in s_nodes.items():
                inflow = sum(l["value"] for l in s_links if l["target"] == node_id)
                outflow = sum(l["value"] for l in s_links if l["source"] == node_id)
                if node["column"] == 0:
                    assert outflow == node["count"]
                elif node["column"] == 4:
                    assert inflow == node["count"]
                else:
                    assert inflow == node["count"] == outflow
    finally:
        app.dependency_overrides.pop(require_authenticated_owner, None)
