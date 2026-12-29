# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## What this is

Relayn is a single-owner, local-first app that reads a Gmail inbox (read-only OAuth), extracts job-search data from career emails with an LLM, and shows it as a pipeline (opportunities, interview rounds, contacts, follow-ups, Sankey funnel). Monorepo: `backend/` (FastAPI + async SQLAlchemy + Postgres, managed with `uv`) and `frontend/` (React 19 + Vite + Tailwind v4 + TanStack Query, managed with `pnpm`). Design docs at the root (`ARCHITECTURE.md`, `REQUIREMENTS.md`, `DEVELOPMENT_PLAN.md`, `AI_AGENT_ARCHITECTURE.md`) describe the original plan; the code is the source of truth where they differ.

## Commands

`uv run python -m app.cli up` (in `backend/`) applies migrations and runs the API and worker together; it serves the web app too when `frontend/dist` exists. For development, use three processes, each in its own terminal:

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
uv run python -m app.cli brief                      # print today's brief as Markdown (--share leaves out names)
uv run python -m app.cli seed-demo                  # fictional demo data; refuses a database with a real mailbox
uv run python reset_and_sync.py --help              # wipe DB and/or backfill-sync (--synthetic, --no-wipe, --after, --enqueue-only, ...)
```

Tests (backend only; pytest with `asyncio_mode = auto`):
```powershell
uv run pytest
uv run pytest tests/test_pipeline_e2e.py
uv run pytest tests/test_sync_service.py::test_name
```
Tests hit a real local Postgres database named `relayn_test`; its connection URL is hard-coded in `backend/tests/conftest.py`. That file rebinds the engine and forces `AI_PROVIDER=fixtures`. Nothing creates the tables, so `relayn_test` must exist and be migrated first (run alembic with `DATABASE_URL` pointing at it). Fixtures: `empty_db` clears every table, `client` is an API client signed in as the owner.

Frontend (no test suite):
```powershell
pnpm lint
pnpm build     # tsc -b && vite build; this is the type check
```

## Configuration

`backend/app/core/config.py` reads the **root** `.env` (not `backend/.env`); see `.env.example`. Key switches:
- `AI_PROVIDER=fixtures|gemini`: `fixtures` uses `DeterministicFixtureProvider`, a rule-based extractor that needs no API key.
- `AI_FALLBACK_TO_RULES` (default false): when Gemini fails, providers raise `ExtractionUnavailableError` and the job is retried. True stores the rule-based result instead.
- Mailbox source: if the `MailboxAccount` has encrypted Google OAuth credentials, sync uses `GmailGateway`. Otherwise it falls back to `SyntheticMailboxGateway`, which serves the bundled fixture emails. A disconnected real mailbox is skipped, so sample emails never reach real records.

## Architecture

### Ingestion → extraction flow
1. **Sync** (`app/services/sync.py`, `MailboxSyncService.sync_mailbox`): resolves the gateway, fetches `IngestedMessage` batches, and stores each new one as an `EmailMessage` row, deduplicated by `gmail_message_id`. Raw mail is saved *before* any LLM call. Each new row gets a `process_email` job. Pagination is drained on resync, and the history cursor is held back until the last page commits so an interrupted sync never skips a page. Draft, spam and trash mail is filtered out at the gateway.
2. **Job queue** (`app/jobs/`): a Postgres table queue with no Redis or Celery. `JobRepository.claim_next_job` uses `FOR UPDATE SKIP LOCKED` with leases. `app/worker.py` renews the lease with a heartbeat while a handler runs, retries failures with a growing delay (`run_after`), and enqueues `sync_mailbox` and `sync_calendar` at start and every 5 minutes. These reuse one row per `unique_key`, so they need `recurring=True`; without it a completed job is never queued again. To add a job type, write a handler with `async handle(payload)` in `jobs/handlers.py` and register it in `create_default_dispatcher()`.
3. **Pipeline** (`app/services/pipeline.py`, `CareerPipelineService.process_email_message`): calls `LLMProvider.extract_email` and gets back an `EmailExtractionResult` (`app/schemas/extraction.py`). Bulk mail (`services/senders.py`) is filed by rule without an AI call. Mail outside `career_direct`/`career_outreach` is marked non-relevant and stops there. Career mail is turned into Company, Contact and Opportunity records. The opportunity is found by the first match in this order: same Gmail thread → shared contact → the company's opportunities with a compatible role → create a new one. Company and role comparison lives in `services/matching.py`. A `candidate_reply` that matches nothing does not create an opportunity. The pipeline then adds events, milestones (interview rounds, always through `upsert_milestone` in `services/milestones.py` so reminders and reschedules do not duplicate them), follow-ups and `ReviewProposal`s for low-confidence or ambiguous mail.
4. **Monotonic status**: `next_status` in `services/matching.py` only moves an opportunity forward by `STAGE_RANK`, so an older email processed late cannot demote it. Two date-aware exceptions: a newer email with real progress reopens a closed opportunity, and a rejection older than the latest progress does not close it. Keep this invariant when touching status logic.
5. **Statuses**: `OpportunityStatus` in `models/career.py` is the one list behind the Postgres enum `opportunity_status` and the API; the frontend mirrors it in `types/career.ts` and `lib/stage-meta.ts`. A new status needs a migration (`ALTER TYPE … ADD VALUE`), because autogenerate does not notice new enum values. Change a status only through `services/statuses.py` (`set_status`, or `apply_contact` when an email, call or meeting caused it).
   - `no_reply`: set by the `mark_no_reply` job after 30 days without contact, never by the AI. It waits until all fetched mail has been read, and counts the 30 days up to the last successful sync. `status_before_no_reply` keeps the stage, so recent contact brings the opportunity back.
   - `closed`: the company ended the role. It is final like `rejected` and `withdrawn` (`TERMINAL_STAGES`). `INACTIVE_STAGES` adds `no_reply`; use it to ask whether something is in the active pipeline.

### Daily brief and follow-ups
- `services/nudges.py`: `assess()` is a pure function from a `Situation` (messages, contacts, interviews) to a `Nudge`. All follow-up rules live there; no reminder is stored. Test rule changes in `tests/test_nudges.py`.
- `services/brief.py`: computes the Today page on request. `BriefActionState` stores only the owner's decisions, by item key (`nudge:…`, `deadline:…`, `task:…`). A key must change when a new reminder is due.
- LinkedIn delivers messages from people through one shared address. Use `is_person_sender` to ask whether a person wrote, and `is_machine_address` to ask whether an address may be stored as a contact or written to.
- `services/drafts.py`: writes follow-ups from templates or with Gemini. Relayn never sends mail or creates Gmail drafts.
- `services/calendar_sync.py`: needs the optional `calendar.events.readonly` scope. Stores career events only, and mirrors linked events as milestones.
- `services/opportunity_actions.py`: manual edits (add, merge, log contact, outcomes). They are recorded as events with `provenance="manual"`.
- Days are calendar days in the owner's timezone: use `core/clock.py`, never UTC dates.

### LLM providers (`app/integrations/llm/`)
`LLMProvider` is a Protocol, and `factory.get_llm_provider()` picks the implementation. `PydanticAIExtractionProvider` runs a Pydantic AI agent on Gemini. On quota or availability errors it raises `ExtractionUnavailableError`, so the job is retried (see `AI_FALLBACK_TO_RULES`). Wrap every Gemini model in `PacedModel` (`rate_limits.py`), which keeps calls under `GEMINI_REQUESTS_PER_MINUTE`. A 429 becomes `AIRateLimitedError`: the worker then stores one pause for all `AI_JOB_TYPES` (`services/ai_pause.py`) and releases the job without counting the attempt. `gemini.py` is an older direct-SDK provider.

### Local MCP server (`app/mcp_server.py`)
Lets the Claude desktop app on the same computer use Relayn. The app starts it over stdio, so it needs neither the API nor a port. `uv run python -m app.cli mcp-config` prints the settings for `claude_desktop_config.json`.
- `MAIL_READER=claude` turns the old path off: the worker registers neither `sync_mailbox` nor `process_email`, and `sync_mailbox()` returns at once. Claude reads Gmail through its own connection and saves with `start_check` → `find_unsaved_emails` → `save_emails` or `import_emails` → `finish_check`. Saving is refused in the default mode, so an email is never read by both.
- `services/claude_mail.py` stores the email and hands Claude's `EmailExtractionResult` to `CareerPipelineService.apply_extraction`, the same code that applies Gemini's results. Put matching and status rules there, never in a tool.
- `finish_check` moves `MailboxAccount.last_synced_at`, which is also the date up to which `mark_no_reply` may judge silence.
- `import_emails` reads only `imports/*.json` in the project root (gitignored, since it holds real mail).
- Rules for tools: use `read_only_session()` for looking and `explained_errors()` for saving; never print to stdout; return no email text or contact details; add no tool that deletes, runs SQL or sends.

### Generation fencing
`MailboxAccount.generation` is stamped on emails and jobs. Purge (`POST /api/settings/purge`) increments it and calls `JobRepository.cancel_generation`, which cancels in-flight work from the old generation. New mailbox-scoped writes must carry the current generation.

### Auth / security
Single owner, no user table. A password is checked against `RELAYN_PASSWORD_HASH`. The session is an AES-256-GCM encrypted cookie (`relayn_session`, `app/auth/session.py`) that also holds the CSRF token. Protect routes with `Depends(require_authenticated_owner)` (`app/auth/dependencies.py`), which also requires the `x-csrf-token` header on POST/PUT/PATCH/DELETE. The frontend `apiRequest` in `frontend/src/lib/api.ts` attaches that header and `credentials: 'include'`, so call the backend through it. Google OAuth uses PKCE (`app/auth/google_oauth.py`), and refresh tokens are stored encrypted. Gmail scope stays `gmail.readonly`; calendar access is optional and read-only.

### Backend layout
`api/` routers, one per area: `auth`, `career` (opportunities, review, follow-ups, contacts, analytics/funnel; the largest file), `opportunity_actions` (manual edits), `planner` (brief, nudges, drafts, calendar links), `google_oauth`, `settings`, `sync`. Also `models/` (SQLAlchemy 2.0 ORM), `schemas/` (Pydantic DTOs), `services/`, `integrations/`. Every route lives under `/api`, and unknown `/api/*` paths return a JSON 404 from a catch-all in `main.py`.

### Frontend layout
`src/features/<area>/` holds one folder per page; routes are lazy-loaded in `App.tsx`. Shared primitives are in `src/components/ui/`. All TanStack Query keys are in `src/lib/query-keys.ts`; call `refreshCareerData` after any edit, because one change affects several pages. The start page is `features/today/`, shown as a tab of the dashboard. Pipeline stage labels and colors are in `src/lib/stage-meta.ts`. API types in `src/types/` mirror the backend schemas by hand, so update both together. The dashboard Sankey (`pipeline-sankey-diagram.tsx`) is a custom component.

## Environment notes
- Development happens on Windows/PowerShell. The worker skips POSIX signal handlers when they are unsupported.
- `.agents/` (gitignored) holds installed agent skills listed in `skills-lock.json`: FastAPI, Pydantic, Pydantic AI, Postgres best practices, and Vercel React/composition/web-design guidelines. `reports/` and `.impeccable/` hold past classification and UI/UX audit reports.
