# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Relayn is a single-owner, local-first app that reads a Gmail inbox (read-only OAuth), extracts job-search data from career emails with an LLM, and shows it as a pipeline (opportunities, interview rounds, contacts, follow-ups, Sankey funnel). Monorepo: `backend/` (FastAPI + async SQLAlchemy + Postgres, managed with `uv`) and `frontend/` (React 19 + Vite + Tailwind v4 + TanStack Query, managed with `pnpm`). Design docs at the root (`ARCHITECTURE.md`, `REQUIREMENTS.md`, `DEVELOPMENT_PLAN.md`, `AI_AGENT_ARCHITECTURE.md`) describe the original plan; the code is the source of truth where they differ.

## Commands

The backend runs as three processes, each in its own terminal:

```powershell
# backend/ : API on :8000 (Swagger at /api/docs)
uv run uvicorn app.main:app --reload --port 8000
# backend/ : background worker (job queue consumer + 5-min scheduled mailbox sync)
uv run python -m app.worker
# frontend/ : Vite dev server on :3000, proxies /api -> 127.0.0.1:8000
pnpm dev
```

Backend:
```powershell
uv run alembic upgrade head                         # apply migrations (uses DATABASE_URL)
uv run alembic revision --autogenerate -m "msg"     # new migration from model changes
uv run python -m app.cli generate-secret            # RELAYN_SESSION_SECRET
uv run python -m app.cli hash-password              # RELAYN_PASSWORD_HASH (Argon2id)
uv run python reset_and_sync.py --help              # wipe DB and/or backfill-sync (--synthetic, --no-wipe, --after, --enqueue-only, ...)
```

Tests (backend only; pytest with `asyncio_mode = auto`):
```powershell
uv run pytest
uv run pytest tests/test_pipeline_e2e.py
uv run pytest tests/test_sync_service.py::test_name
```
Tests hit a real local Postgres database named `relayn_test`; its connection URL is hard-coded in `backend/tests/conftest.py`. That file rebinds the engine and forces `AI_PROVIDER=fixtures`. Nothing creates the tables, so `relayn_test` must exist and be migrated first (run alembic with `DATABASE_URL` pointing at it).

Frontend (no test suite):
```powershell
pnpm lint
pnpm build     # tsc -b && vite build; this is the type check
```

## Configuration

`backend/app/core/config.py` reads the **root** `.env` (not `backend/.env`); see `.env.example`. Key switches:
- `AI_PROVIDER=fixtures|gemini`: `fixtures` uses `DeterministicFixtureProvider`, a rule-based extractor that needs no API key.
- Mailbox source: if the `MailboxAccount` has encrypted Google OAuth credentials, sync uses `GmailGateway`. Otherwise it falls back to `SyntheticMailboxGateway`, which serves the bundled fixture emails.

## Architecture

### Ingestion → extraction flow
1. **Sync** (`app/services/sync.py`, `MailboxSyncService.sync_mailbox`): resolves the gateway, fetches `IngestedMessage` batches, and stores each new one as an `EmailMessage` row, deduplicated by `gmail_message_id`. Raw mail is saved *before* any LLM call. Each new row gets a `process_email` job. Pagination is drained on resync, and the history cursor is held back until the last page commits so an interrupted sync never skips a page. Draft, spam and trash mail is filtered out at the gateway.
2. **Job queue** (`app/jobs/`): a Postgres table queue with no Redis or Celery. `JobRepository.claim_next_job` uses `FOR UPDATE SKIP LOCKED` with leases. `app/worker.py` renews the lease with a heartbeat while a handler runs, retries failures, and enqueues `sync_mailbox` every 5 minutes (deduplicated by `unique_key`). To add a job type, write a handler with `async handle(payload)` in `jobs/handlers.py` and register it in `create_default_dispatcher()`.
3. **Pipeline** (`app/services/pipeline.py`, `CareerPipelineService.process_email_message`): calls `LLMProvider.extract_email` and gets back an `EmailExtractionResult` (`app/schemas/extraction.py`). Mail outside `career_direct`/`career_outreach` is marked non-relevant and stops there. Career mail is turned into Company, Contact and Opportunity records. The opportunity is found by the first match in this order: same Gmail thread → shared contact → the company's only active opportunity → role-title substring → role-title keyword overlap → create a new one. A `candidate_reply` that matches nothing does not create an opportunity. The pipeline then adds events, milestones (interview rounds), follow-ups and `ReviewProposal`s for low-confidence or ambiguous mail.
4. **Monotonic status**: `STAGE_RANK` in `pipeline.py` means an opportunity's status only moves forward, so an older email processed late cannot demote it. Keep this invariant when touching status logic.

### LLM providers (`app/integrations/llm/`)
`LLMProvider` is a Protocol, and `factory.get_llm_provider()` picks the implementation. `PydanticAIExtractionProvider` runs a Pydantic AI agent on Gemini. On quota, availability or other errors it falls back to `DeterministicFixtureProvider` and does not fail the job. `gemini.py` is an older direct-SDK provider.

### Generation fencing
`MailboxAccount.generation` is stamped on emails and jobs. Purge (`POST /api/settings/purge`) increments it and calls `JobRepository.cancel_generation`, which cancels in-flight work from the old generation. New mailbox-scoped writes must carry the current generation.

### Auth / security
Single owner, no user table. A password is checked against `RELAYN_PASSWORD_HASH`. The session is an AES-256-GCM encrypted cookie (`relayn_session`, `app/auth/session.py`) that also holds the CSRF token. Protect routes with `Depends(require_authenticated_owner)` (`app/auth/dependencies.py`), which also requires the `x-csrf-token` header on POST/PUT/PATCH/DELETE. The frontend `apiRequest` in `frontend/src/lib/api.ts` attaches that header and `credentials: 'include'`, so call the backend through it. Google OAuth uses PKCE (`app/auth/google_oauth.py`), and refresh tokens are stored encrypted. Gmail scope stays `gmail.readonly`.

### Backend layout
`api/` routers, one per area: `auth`, `career` (opportunities, review, follow-ups, contacts, analytics/funnel; the largest file), `google_oauth`, `settings`, `sync`. Also `models/` (SQLAlchemy 2.0 ORM), `schemas/` (Pydantic DTOs), `services/`, `integrations/`. Every route lives under `/api`, and unknown `/api/*` paths return a JSON 404 from a catch-all in `main.py`.

### Frontend layout
`src/features/<area>/` holds one folder per page; routes are lazy-loaded in `App.tsx`. Shared primitives are in `src/components/ui/`. All TanStack Query keys are in `src/lib/query-keys.ts`. Pipeline stage labels and colors are in `src/lib/stage-meta.ts`. API types in `src/types/` mirror the backend schemas by hand, so update both together. The dashboard Sankey (`pipeline-sankey-diagram.tsx`) is a custom component.

## Environment notes
- Development happens on Windows/PowerShell. The worker skips POSIX signal handlers when they are unsupported.
- `.agents/` (gitignored) holds installed agent skills listed in `skills-lock.json`: FastAPI, Pydantic, Pydantic AI, Postgres best practices, and Vercel React/composition/web-design guidelines. `reports/` and `.impeccable/` hold past classification and UI/UX audit reports.
