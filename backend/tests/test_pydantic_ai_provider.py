import os
import types

import pytest
from app.integrations.llm.base import ExtractionUnavailableError

from app.integrations.llm.pydantic_ai_provider import PydanticAIExtractionProvider
from app.schemas.extraction import EmailExtractionResult


def _career_result() -> EmailExtractionResult:
    return EmailExtractionResult(
        is_career_related=True,
        company_name="Stripe",
        role_title="Staff Backend Engineer",
        current_stage="interviewing",
        event_type="interview_scheduled",
    )


@pytest.mark.asyncio
async def test_provider_uses_agent_output(monkeypatch):
    provider = PydanticAIExtractionProvider(api_key="test-api-key")
    expected = _career_result()
    captured: dict[str, str] = {}

    async def fake_run(prompt: str):
        captured["prompt"] = prompt
        return types.SimpleNamespace(output=expected)

    provider.agent = types.SimpleNamespace(run=fake_run)

    result = await provider.extract_email(
        sender="recruiter@stripe.com",
        recipients=["owner@relayn.local"],
        subject="Interview scheduled",
        body_plain="Let's schedule your system design round.",
        direction="outbound",
    )

    assert result is expected
    assert "Direction: OUTBOUND" in captured["prompt"]
    assert "recruiter@stripe.com" in captured["prompt"]


@pytest.mark.asyncio
async def test_provider_does_not_mutate_environment(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    PydanticAIExtractionProvider(api_key="test-api-key")

    assert "GEMINI_API_KEY" not in os.environ


@pytest.mark.asyncio
async def test_provider_falls_back_without_api_key(monkeypatch):
    monkeypatch.setattr(
        "app.integrations.llm.pydantic_ai_provider.settings.GEMINI_API_KEY",
        "",
    )
    provider = PydanticAIExtractionProvider()

    assert provider.agent is None

    result = await provider.extract_email(
        sender="jobs@stripe.com",
        recipients=["owner@relayn.local"],
        subject="Application received",
        body_plain="We received your application for Staff Backend Engineer.",
    )

    assert result.is_career_related is True
    assert result.company_name == "Stripe"


@pytest.mark.asyncio
async def test_provider_reports_503_so_the_job_is_retried(monkeypatch):
    provider = PydanticAIExtractionProvider(api_key="test-api-key")

    async def fake_failing_run(prompt: str):
        from pydantic_ai.exceptions import ModelUnavailableError
        raise ModelUnavailableError(
            "gemini-3.5-flash-lite",
            "This model is currently experiencing high demand. Spikes in demand are usually temporary.",
        )

    provider.agent = types.SimpleNamespace(run=fake_failing_run)

    # A guess by the rule-based extractor would be stored as final, so the email waits for the AI instead
    monkeypatch.setattr("app.integrations.llm.pydantic_ai_provider.settings.RELAYN_ENV", "production")
    monkeypatch.setattr("app.integrations.llm.pydantic_ai_provider.settings.AI_PROVIDER", "gemini")

    email = {
        "sender": "jobs@stripe.com",
        "recipients": ["owner@relayn.local"],
        "subject": "Application received",
        "body_plain": "We received your application for Staff Backend Engineer.",
    }
    with pytest.raises(ExtractionUnavailableError):
        await provider.extract_email(**email)

    monkeypatch.setattr("app.integrations.llm.pydantic_ai_provider.settings.AI_FALLBACK_TO_RULES", True)
    result = await provider.extract_email(**email)
    assert result.is_career_related is True
    assert result.company_name == "Stripe"


@pytest.mark.asyncio
async def test_provider_fallback_preserves_outbound_direction(monkeypatch):
    provider = PydanticAIExtractionProvider(api_key="test-api-key")

    async def fake_failing_run(prompt: str):
        from pydantic_ai.exceptions import ModelUnavailableError
        raise ModelUnavailableError("gemini-3.5-flash-lite", "503 unavailable")

    provider.agent = types.SimpleNamespace(run=fake_failing_run)
    monkeypatch.setattr("app.integrations.llm.pydantic_ai_provider.settings.RELAYN_ENV", "production")
    monkeypatch.setattr("app.integrations.llm.pydantic_ai_provider.settings.AI_PROVIDER", "gemini")
    monkeypatch.setattr("app.integrations.llm.pydantic_ai_provider.settings.AI_FALLBACK_TO_RULES", True)

    result = await provider.extract_email(
        sender="me@example.com",
        recipients=["founder@hevodata.com"],
        subject="Exploring SDE Opportunities at Hevo Data",
        body_plain="Hi, reaching out about open roles.",
        direction="outbound",
    )

    assert result.is_career_related is True
    assert result.lifecycle_intent == "candidate_outreach"
    assert result.opportunity_type == "lead"
