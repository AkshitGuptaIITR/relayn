import datetime
import types

import pytest
from pydantic_ai.exceptions import ModelHTTPError
from sqlalchemy import select

from app.db.session import async_session_factory
from app.integrations.llm.base import AIRateLimitedError
from app.integrations.llm.pydantic_ai_provider import PydanticAIExtractionProvider
from app.integrations.llm.rate_limits import PacedModel, RequestPacer, as_rate_limit, next_daily_reset, pacer
from app.jobs.dispatcher import JobDispatcher
from app.jobs.repository import JobRepository
from app.models.auth import InstallationState
from app.models.jobs import Job
from app.services.ai_pause import get_pause, start_pause
from app.worker import BackgroundWorker

UTC = datetime.timezone.utc
NOW = datetime.datetime(2026, 12, 24, 9, tzinfo=UTC)


def refused(*details: dict, **kwargs) -> ModelHTTPError:
    body = {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "details": list(details)}}
    return ModelHTTPError(429, "gemini", body=body, **kwargs)


RETRY_IN_34S = {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "34s"}


def quota(name: str) -> dict:
    return {"@type": "type.googleapis.com/google.rpc.QuotaFailure", "violations": [{"quotaId": name}]}


def test_pacer_allows_a_burst_and_then_spreads_calls():
    p = RequestPacer()
    assert [p.reserve(0, 3) for _ in range(3)] == [0, 0, 0]
    assert p.reserve(10, 3) == 50  # when the first call leaves the window
    assert p.reserve(61, 3) == 0
    # Never more than three starts in any 60 seconds
    p = RequestPacer()
    starts = [t + p.reserve(t, 3) for t in range(0, 40, 2)]
    assert all(b - a >= 60 for a, b in zip(starts, starts[3:]))
    assert RequestPacer().reserve(0, 0) == 0


def test_reads_the_wait_time_from_the_error():
    limit = as_rate_limit(refused(quota("GenerateRequestsPerMinutePerProjectPerModel-FreeTier"), RETRY_IN_34S), NOW)
    assert limit.retry_at == NOW + datetime.timedelta(seconds=34) and not limit.is_daily
    assert as_rate_limit(refused(), NOW).retry_at is None
    assert as_rate_limit(ModelHTTPError(503, "gemini"), NOW) is None
    assert as_rate_limit(ValueError("429 ways to fail"), NOW) is None


def test_daily_limit_waits_for_midnight_pacific():
    limit = as_rate_limit(refused(quota("GenerateRequestsPerDayPerProjectPerModel-FreeTier"), RETRY_IN_34S), NOW)
    assert limit.is_daily
    # 09:00 UTC is 01:00 in California, so the next midnight there is 08:00 UTC tomorrow
    assert limit.retry_at == datetime.datetime(2026, 12, 25, 8, 2, tzinfo=UTC)
    # In summer the reset is an hour earlier
    assert next_daily_reset(datetime.datetime(2026, 7, 1, 9, tzinfo=UTC)).hour == 7


@pytest.mark.asyncio
async def test_every_request_is_paced(monkeypatch):
    from pydantic_ai import Agent
    from pydantic_ai.models.test import TestModel

    waits = []

    async def wait():
        waits.append(1)

    monkeypatch.setattr(pacer, "wait", wait)
    await Agent(PacedModel(TestModel())).run("hello")
    assert len(waits) == 1
    assert isinstance(PydanticAIExtractionProvider(api_key="k").agent.model, PacedModel)


@pytest.mark.asyncio
async def test_provider_reports_the_limit(monkeypatch):
    async def fail(prompt):
        raise refused(RETRY_IN_34S)

    provider = PydanticAIExtractionProvider(api_key="k")
    provider.agent = types.SimpleNamespace(run=fail)
    monkeypatch.setattr("app.integrations.llm.pydantic_ai_provider.settings.RELAYN_ENV", "production")
    monkeypatch.setattr("app.integrations.llm.pydantic_ai_provider.settings.AI_PROVIDER", "gemini")
    with pytest.raises(AIRateLimitedError):
        await provider.extract_email("a@b.example", [], "s", "b")


@pytest.mark.asyncio
async def test_repeated_limits_wait_longer_up_to_an_hour(empty_db):
    async with async_session_factory() as session:
        waits = [(await start_pause(session, AIRateLimitedError("x"), NOW) - NOW).total_seconds() / 60 for _ in range(8)]
        assert waits == [1, 2, 4, 8, 16, 32, 60, 60]
        asked = AIRateLimitedError("x", retry_at=NOW + datetime.timedelta(hours=3))
        assert await start_pause(session, asked, NOW) == NOW + datetime.timedelta(hours=3)


class Handler:
    def __init__(self):
        self.error: Exception | None = None
        self.calls = 0

    async def handle(self, payload):
        self.calls += 1
        if self.error:
            raise self.error


@pytest.mark.asyncio
async def test_a_limit_pauses_all_emails_but_not_the_sync(empty_db, client):
    emails, sync = Handler(), Handler()
    dispatcher = JobDispatcher()
    dispatcher.register("process_email", emails)
    dispatcher.register("sync_mailbox", sync)
    worker = BackgroundWorker(dispatcher)
    async with async_session_factory() as session:
        repo = JobRepository(session)
        for number in range(3):
            await repo.enqueue("process_email", {}, unique_key=f"e{number}", priority=2, max_attempts=1)
        await session.commit()

    emails.error = AIRateLimitedError("Gemini's limit is reached.")
    assert await worker._claim_and_execute_one()
    # The other emails are not tried against a limit that is known
    assert not await worker._claim_and_execute_one()
    assert emails.calls == 1
    async with async_session_factory() as session:
        jobs = (await session.execute(select(Job))).scalars().all()
        assert {(j.status, j.attempts) for j in jobs} == {("queued", 0)}
        await JobRepository(session).enqueue("sync_mailbox", {}, unique_key="s")
        await session.commit()
    assert await worker._claim_and_execute_one() and sync.calls == 1

    freshness = (await client.get("/api/brief")).json()["freshness"]
    assert freshness["ai_paused_until"] and not freshness["ai_pause_is_daily"]

    # "Try now" ends the pause, and a call that goes through clears the count
    emails.error = None
    assert (await client.post("/api/sync/resume-ai")).status_code == 200
    while await worker._claim_and_execute_one():
        pass
    assert emails.calls == 4
    async with async_session_factory() as session:
        assert await get_pause(session) is None
        assert (await session.execute(select(InstallationState.ai_limit_hits))).scalar_one() == 0


@pytest.mark.asyncio
async def test_pause_ends_by_itself(empty_db):
    async with async_session_factory() as session:
        until = await start_pause(session, AIRateLimitedError("x"), NOW)
        assert await get_pause(session, NOW) == (until, False)
        assert await get_pause(session, until) is None
