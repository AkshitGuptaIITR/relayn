# Relayn — Autonomous AI Career Relationship Management Agent

> **Tagline:** *Your job search, on autopilot.*

Relayn is a private, local-first, autonomous career relationship management agent engineered specifically for software engineers and tech professionals. By connecting securely and directly to your Gmail inbox via read-only OAuth, Relayn continuously monitors career communications, extracts structured hiring intelligence with **Pydantic AI**, tracks multi-round technical interview loops, maintains an immutable evidence timeline, and visualizes your entire application-to-offer funnel with authentic **D3 Sankey diagrams**.

Every morning it answers three questions: what happened yesterday, what is coming up, and whom should you write to today.

![The Today page with fictional demo data](docs/today.png)

*The screenshot shows fictional data. See it yourself in a few minutes: [try it with demo data](#try-it-with-demo-data).*

---

## 📑 Table of Contents
1. [The Problem & Why Relayn Exists](#1-the-problem--why-relayn-exists)
2. [The Core Philosophy: Autonomous Agent vs. Generic Chatbot](#2-the-core-philosophy-autonomous-agent-vs-generic-chatbot)
3. [Key Capabilities & Feature Highlights](#3-key-capabilities--feature-highlights)
4. [System Architecture & Tech Stack](#4-system-architecture--tech-stack)
5. [The Autonomous AI Agent Pipeline](#5-the-autonomous-ai-agent-pipeline)
6. [Local-First Security & Privacy Model](#6-local-first-security--privacy-model)
7. [Step-by-Step Local Setup Guide](#7-step-by-step-local-setup-guide)
8. [Google Cloud Console Setup (Live Gmail Integration)](#8-google-cloud-console-setup-live-gmail-integration)
9. [Running the Application Locally](#9-running-the-application-locally)
10. [Testing & Verification](#10-testing--verification)
11. [Troubleshooting & FAQs](#11-troubleshooting--faqs)

---

## 1. The Problem & Why Relayn Exists

In modern software engineering job searches, candidates apply to dozens or hundreds of positions across company portals (Greenhouse, Lever, Ashby, Workday), engage with recruiters over LinkedIn, schedule phone screens, submit take-home coding challenges, and go through multi-stage technical loops (DSA, System Design, Hiring Manager rounds).

### The Reality of Modern Tech Job Searches:
- **Scattered Communication**: Important emails are lost across hundreds of confirmation notices, automated rejection templates, recruiter follow-ups, and calendar invites.
- **Manual Spreadsheet Fatigue**: Job seekers frequently use Notion tables or Google Sheets, but manually updating status columns, recruiter names, and follow-up deadlines creates immense friction and quickly becomes outdated.
- **Missed Deadlines**: Take-home assessments and offer expiration deadlines slip through the cracks.
- **The "Black Hole" Problem**: It is difficult to analyze where candidates get stuck—whether resumes are rejected early (resume block) or if drop-offs happen during the technical screen or system design loops.

**Relayn solves this by eliminating manual record keeping completely.** You connect your Gmail once; the agent operates in the background, continuously maintaining your career pipeline.

---

## 2. The Core Philosophy: Autonomous Agent vs. Generic Chatbot

Relayn is **not** a chat window where you ask questions about your resume, nor is it a dumb scraper. It is an **autonomous workflow agent** governed by three principles:

1. **The User Manages Their Career; The Agent Manages the Administration.**  
   You focus on solving algorithm problems, designing distributed systems, and interviewing. The agent categorizes correspondence, logs recruiter contacts, calculates conversion rates, and flags upcoming tasks.
2. **Deterministic Governance Over Raw LLM Outputs.**  
   AI models can hallucinate. Relayn treats LLMs as **proposal engines**, not unrestrained database manipulators. Extraction results pass through strict Pydantic v2 validation and transactional state machines. Older emails cannot revert newer statuses, and low-confidence classifications are quarantined in a **Human Review Queue**.
3. **Strictly Read-Only & Zero-Exfiltration Privacy.**  
   Relayn requires only `gmail.readonly`, plus `calendar.events.readonly` if you want your booked interviews. It **never** requests permissions to send emails, modify mailbox labels, or create drafts: it writes follow-up text for you, and you send it from Gmail. Your career history remains on your local machine in your own PostgreSQL database.

---

## 3. Key Capabilities & Feature Highlights

### ☀️ Today: your daily brief
- **To-do list**: interviews, deadlines, people waiting for your reply, follow-ups that are due, interviews to write notes about, and your weekly outreach goal, in order of importance. Mark items as done, get reminded later, or undo.
- **What happened**: everything from yesterday, or from any other day, grouped into replies, applications, interviews and rejections.
- **Coming up**: the next two weeks of interviews and deadlines from Gmail and Google Calendar.
- **This week**: cold emails, applications, replies and interviews against your goal and last week, plus which channel brings the most calls.
- **Copy as text**: the full brief for Notion, or a version without companies, people and roles that you can share. `uv run python -m app.cli brief` prints the same text.

### ✉️ Follow-ups that know when to stop
Relayn reads each conversation and decides whose turn it is:

| Situation | What Relayn suggests |
|---|---|
| Someone asked you something | Reply now |
| You had an interview in the last 2 days | Send a thank-you |
| You had an interview and heard nothing | Follow up after 5 working days |
| You wrote last | Follow up after 5 working days, twice at most |
| An interview is booked | Wait until 3 days after it |
| No answer to three messages | Stop, and move on |

Each one comes with a draft that you can edit, copy and open in the right Gmail thread. With Gemini configured, *Write with AI* bases the draft on the conversation. You can mark a contact as the wrong person, log LinkedIn messages and calls, add opportunities by hand and merge duplicates.

### 📊 1. Executive Career Dashboard & 8-Stage True Sankey Diagram
- **Authentic Sankey Diagram**: Built with `d3-sankey`, featuring cubic Bézier flow ribbons whose widths are strictly proportional to applicant volume:
  $$\text{Applications} \longrightarrow \text{Screening / Ghosted / Rejected} \longrightarrow \text{OA / Take-Home} \longrightarrow \text{Tech Rounds} \longrightarrow \text{Offers}$$
- **Automatic Ghosted Detection**: Identifies applications with zero updates after 30 days and routes them to a dedicated *Ghosted / No Reply* branch.
- **Key Metrics**: Real-time *Interview Conversion Rate (%)* and *Offer Rate (%)*.

### 💻 2. Tailored Software Engineering Interview Tracking
Unlike generic trackers, Relayn understands tech hiring loops:
- **Round Categorization**: Automatically detects `recruiter_screen`, `coding_dsa`, `system_design`, `take_home_review`, `hiring_manager`, `behavioral`, and `onsite_loop`.
- **Direct Video Meeting Links**: Extracts Google Meet, Zoom, and Teams URLs directly from email invitations.
- **Interview Preparation Notes**: Surfaces candidate prep advice extracted from recruiter bodies (e.g. *"Please prepare a 10-minute presentation on a recent distributed project"*).

### 📬 3. Intelligent Dual-Mode Mailbox Gateway
- **Live Gmail Integration**: Searches your inbox for career mail across a configurable window (`RELAYN_IMPORT_LOOKBACK_DAYS`, 180 days by default), then keeps up with cursor-based incremental sync (`history.list`).
- **Google Calendar (optional)**: Matches booked interviews to opportunities. Only career events are stored, never private ones.
- **Offline Synthetic Demo Mode**: Bundled with a rich library of realistic synthetic engineering emails for immediate evaluation without Google credentials or internet access.

### 🛡️ 4. Human-in-the-Loop Review Queue
- If an email contains ambiguous data (e.g. uncertain role title or conflicting company domain), the agent flags it for human review.
- The **Review Queue** UI shows the emails Relayn was unsure about. Accept confirms the application as it is now, edit corrects it, and dismiss leaves it alone. Accepting an old email never undoes what a newer one established.

### ⏰ 5. Actionable Follow-ups & Recruiter Contacts Directory
- Captures recruiter names, email addresses, and roles.
- Tracks actionable candidate commitments (e.g., *"Reply with availability for Thursday"* or *"Submit GitHub solution before Sunday 11:59 PM"*).

---

## 4. System Architecture & Tech Stack

Relayn is designed as a modular monorepo with clear separation between user interface, REST API, worker processes, and database.

```
┌────────────────────────────────────────────────────────┐
│                      Owner Browser                     │
│           (React 19 + TypeScript + Vite + Tailwind)     │
└───────────────────────────▲────────────────────────────┘
                            │ HTTP + SameSite Encrypted Cookie
┌───────────────────────────▼────────────────────────────┐
│                  FastAPI Backend Server                │
│    (/api/auth, /api/career, /api/sync, /api/settings)  │
└─────────────┬────────────────────────────┬─────────────┘
              │ Direct DB Sessions         │ Enqueue Jobs
┌─────────────▼────────────────────────────▼─────────────┐
│                   PostgreSQL Database                  │
│       - Domain Entities (Companies, Opportunities)     │
│       - Queue Table (`FOR UPDATE SKIP LOCKED`)         │
└─────────────▲────────────────────────────▲─────────────┘
              │ Lease Heartbeats           │ Claim Jobs
┌─────────────┴────────────────────────────┴─────────────┐
│               Python Background Worker                 │
│  - Periodic Mailbox Poller (5-min ticks)               │
│  - Pydantic AI Extraction Engine                       │
│  - Monotonic Status Projection & Deduplication         │
└────────────────────────────────────────────────────────┘
```

### Technology Selection:
| Layer | Technologies | Purpose |
|---|---|---|
| **Frontend** | React 19, TypeScript, Vite, Tailwind CSS, TanStack React Query, React Router, Lucide Icons | High-performance, fully typed, responsive client-side UI. |
| **Data Viz** | `d3-sankey`, `d3-shape`, `recharts` | Flow diagrams with proportional bands and interactive tooltips. |
| **Backend API** | Python 3.11+, FastAPI, Pydantic v2, Uvicorn | Asynchronous REST endpoints, typed DTOs, and automatic validation. |
| **Database** | PostgreSQL 15+, SQLAlchemy 2.0 (AsyncIO), Alembic | Transactional consistency, relational mapping, and schema migrations. |
| **Job Queue** | Native PostgreSQL Queue (`SKIP LOCKED`) | Reliable background execution without external Redis or Celery overhead. |
| **AI Framework** | Pydantic AI (`pydantic-ai`), Google Gemini (`gemini-3.8-flash`) | Type-safe agentic extraction with self-healing validation retry loops. |
| **Security** | Argon2id, AES-256-GCM, Cryptography | Master password hashing, encrypted stateless session cookies, PKCE. |

---

## 5. The Autonomous AI Agent Pipeline

```mermaid
flowchart TD
    A[Gmail Ingestion] -->|Raw Message| B[Persist in email_messages]
    B -->|Durable Job| C[PostgreSQL Job Queue]
    C -->|Claim Job| D[Background Worker]
    D -->|Sanitized Body| E[Pydantic AI Agent]
    E -->|Self-Healing Retries| F{Confidence Check}
    F -->|High Confidence| G[Career Pipeline Service]
    F -->|Ambiguous / Low Confidence| H[Review Proposals Queue]
    G --> I[Normalize Company & Contacts]
    G --> J[Monotonic Status Projection]
    G --> K[Extract SWE Interview Rounds & Tasks]
    G --> L[Commit Opportunity & Timeline Event]
```

### Extraction Workflow:
1. **Raw Persistence**: Emails are fetched from Gmail and saved to `email_messages` *before* AI extraction. An LLM outage will never lose messages or trigger re-imports.
2. **Pydantic AI Extraction**: The email's plain text is analyzed by `PydanticAIExtractionProvider` against the strict `EmailExtractionResult` schema. If an invalid field is returned, Pydantic AI sends the error back to the model for automatic correction.
3. **Stays Within Your Gemini Limits**: Calls are paced with `GEMINI_REQUESTS_PER_MINUTE` (10 by default). When Gemini still reports a limit (`429`), all Gemini work pauses until the time Google asks for, or until the daily quota resets, and then continues by itself. Mail and calendar keep syncing, and the Today page shows when reading continues. If Gemini is overloaded (`503`), the email is retried with growing pauses. Set `AI_FALLBACK_TO_RULES=true` to use the local rule-based extractor instead, which makes more mistakes.
4. **Monotonic Status Projection**: The pipeline enforces a unidirectional rank:
   $$\text{Lead} < \text{Applied} < \text{Screening} < \text{Assessment} < \text{Interviewing} < \text{Offer} / \text{Rejected}$$
   Historical emails arriving out of order will never demote an active offer or interview loop back to "Applied". One exception uses the email dates: a rejected application reopens when a **newer** email shows a screen, assessment, interview or offer.
5. **Nothing Stays "Applied" Forever**: After 30 days without any contact, an application moves to **No reply** and leaves the active pipeline. If they answer later, it returns to the stage it had. **Closed by company** is for roles that were paused, frozen, filled or cancelled.

---

### Let Claude Read Your Job Mail
Instead of Gemini, Claude can read your Gmail through its own connection and save the result here, through a small local MCP server. Relayn then fetches no mail and sends none to an AI.

1. Set `MAIL_READER=claude` in `.env`.
2. In `backend`, run `uv run python -m app.cli mcp-config`.
3. In the Claude desktop app, open **Settings > Developer > Edit Config** and add the printed `relayn` entry under `mcpServers`. Keep any entries that are already there.
4. Connect Gmail in Claude, then quit Claude completely and open it again.
5. Ask: *"Check my job mail since 27 October and save it in Relayn."* After that, *"Check my job mail"* continues where the last check stopped.

PostgreSQL must be running during a check. Relayn's API and worker only have to run when you want to look at the app or use the calendar. Relayn stores the sender, subject, date and a short excerpt of each job email, and never private mail. Matching, duplicates and statuses follow the same rules as before.

---

## 6. Local-First Security & Privacy Model

Relayn is built for single-tenant local ownership:
- **No Shared Cloud Accounts**: There is no public user registration, multi-tenant database, or third-party user management. Exactly one person owns the installation.
- **Local Master Password**: Protected by **Argon2id** (`RELAYN_PASSWORD_HASH`). Direct private APIs reject any request lacking a verified session.
- **AES-256-GCM Stateless Cookies**: Session data and Google OAuth refresh tokens are encrypted at rest using an AES-256-GCM key (`RELAYN_SESSION_SECRET`).
- **CSRF & Rate Limiting**: Mutating HTTP requests require matching `x-csrf-token` headers. Consecutive failed login attempts trigger progressive IP throttling (max 5 attempts per 15 minutes).
- **Generation Fencing & Safe Purge**: Clicking "Purge" increments the mailbox generation counter, immediately invalidating and cancelling any background worker jobs in flight.

---

## 7. Step-by-Step Local Setup Guide

### System Prerequisites:
- **Python**: Version `3.11` or higher.
- **uv**: Fast Python package manager (`pip install uv` or `winget install astral-sh.uv`).
- **Node.js**: Version `20+` or `24+` with **pnpm** enabled (`corepack enable pnpm`).
- **PostgreSQL**: Local PostgreSQL server running on port `5432`.

### Step 1: Clone & Navigate
```powershell
git clone <repository_url> relayn
cd relayn
```

### Step 2: Create Local Database
Open `psql` or pgAdmin and create the application database:
```sql
CREATE DATABASE relayn;
```

### Step 3: Generate Security Secrets
Navigate into `backend` and use the built-in CLI to generate your session key and master password hash:

```powershell
cd backend

# 1. Generate AES-256 session secret (32 bytes hex)
uv run python -m app.cli generate-secret

# 2. Hash your personal unlock password
uv run python -m app.cli hash-password
```
*(Copy both generated values).*

### Step 4: Configure the Environment (`.env`)
In the root directory of the project (`relayn/`), create a `.env` file (copied from `.env.example`):

```dotenv
# Application & Network
RELAYN_ENV=development
RELAYN_PORT=8000
RELAYN_HOST=127.0.0.1
RELAYN_APP_URL=http://localhost:3000

# Security (Paste your generated values here)
RELAYN_PASSWORD_HASH=$argon2id$v=19$m=65536,t=3,p=4$...
RELAYN_SESSION_SECRET=e38f5ace7d68f757ae8ff78b88ffd60f5d11bcf3e4b693bffe837a7f21512082

# Your timezone decides when a day starts and ends
RELAYN_TIMEZONE=Asia/Kolkata

# Local Database (Adjust user/password if different)
DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/relayn

# AI Provider Configuration
AI_PROVIDER=gemini
GEMINI_API_KEY=your_gemini_api_key_here

# Google OAuth (Leave blank for Synthetic Demo Mode; configure for real Gmail)
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
```

### Step 5: Run Database Migrations
Apply the initial schema and SWE interview round tables to PostgreSQL:

```powershell
cd backend
uv run alembic upgrade head
```

### Try it with demo data
To look around without connecting Gmail, use a second database, so demo and real data never mix:
```powershell
# In psql or pgAdmin: CREATE DATABASE relayn_demo;
cd backend
$env:DATABASE_URL="postgresql+asyncpg://postgres:postgres@localhost:5432/relayn_demo"
uv run alembic upgrade head
uv run python -m app.cli seed-demo
```
Then start Relayn from the same terminal ([section 9](#9-running-the-application-locally)). All companies and people in the demo are invented, and its dates are always relative to today.

---

## 8. Google Cloud Console Setup (Live Gmail Integration)

To connect your real Gmail mailbox:

1. Visit the [Google Cloud Console](https://console.cloud.google.com/) and create a project named **Relayn**.
2. **Enable the APIs**: Search for "Gmail API" and click **Enable**. Do the same for "Google Calendar API" if you want your booked interviews.
3. **Configure OAuth Consent Screen**:
   - User Type: **External** → Click **Create**.
   - App Name: `Relayn`, support email: your email.
   - **Scopes**: Click *Add or Remove Scopes*, search and select `https://www.googleapis.com/auth/gmail.readonly`, and `https://www.googleapis.com/auth/calendar.events.readonly` for the calendar.
   - **Test Users**: Click *+ Add Users* and enter your personal Gmail address.
4. **Create Web Credentials**:
   - Go to **APIs & Services** → **Credentials** → **Create Credentials** → **OAuth client ID**.
   - Application Type: **Web application**.
   - **Authorized redirect URIs**: Add:
     ```text
     http://localhost:8000/api/auth/google/callback
     http://127.0.0.1:8000/api/auth/google/callback
     ```
5. Copy your **Client ID** and **Client Secret** into your `.env` file:
   ```dotenv
   GOOGLE_CLIENT_ID=your_id.apps.googleusercontent.com
   GOOGLE_CLIENT_SECRET=your_client_secret
   ```

---

## 9. Running the Application Locally

### Everyday use: one command
Build the web app once, and again after each update:
```powershell
cd frontend
pnpm install
pnpm build
cd ../backend
uv run python -m app.cli up
```
This applies migrations and starts the API and the worker together. Open **`http://localhost:8000`**, and press Ctrl+C to stop. Set `RELAYN_APP_URL=http://localhost:8000` in `.env`, so Google sends you back to the right address.

### Development: three terminals
For live reloading, run the Backend API, the Frontend Web UI and the Background Worker in separate terminal windows:

#### Terminal 1: FastAPI Backend
```powershell
cd backend
uv run uvicorn app.main:app --reload --port 8000
```

#### Terminal 2: Vite React Frontend
```powershell
cd frontend
pnpm install
pnpm dev
```

#### Terminal 3: Python Background Worker
```powershell
cd backend
uv run python -m app.worker
```

Open your browser to: **`http://localhost:3000`**
1. Unlock the app using your master password.
2. In **Settings**, click **"Connect Real Gmail Account"** and allow Gmail and Calendar.
3. In **Today**, click **"Sync now"**. The first import can take a while, and the page shows how many emails are waiting.
4. Set your name and weekly goals in **Settings**.

---

## 10. Testing & Verification

Relayn features comprehensive test suites covering unit logic, database queue operations, Pydantic AI extractions, Google OAuth, and end-to-end pipelines:

```powershell
cd backend

# Once: create the test database (in psql: CREATE DATABASE relayn_test;) and migrate it
$env:DATABASE_URL="postgresql+asyncpg://postgres:root@localhost:5432/relayn_test"
uv run alembic upgrade head

# Run the entire test suite
uv run pytest

# Run individual test modules
uv run pytest tests/test_jobs_repository.py      # Atomic queue & lease claims
uv run pytest tests/test_google_oauth.py         # PKCE & state security
uv run pytest tests/test_pydantic_ai_provider.py # AI extraction & fallback
uv run pytest tests/test_pipeline_e2e.py         # Full email-to-opportunity loop
uv run pytest tests/test_nudges.py               # Follow-up rules
uv run pytest tests/test_brief_api.py            # Daily brief and owner actions
```

---

## 11. Troubleshooting & FAQs

### Q: Why did Google say "Google hasn't verified this app"?
When using a private personal developer project in "Testing" mode, Google displays a standard warning on the consent screen. Simply click **"Advanced"** → **"Go to Relayn (unsafe)"** and proceed.

### Q: What happens if I hit the Gemini Free Tier limit?
No email is lost. Reading pauses for all emails and continues by itself: after a minute limit within minutes, and after the daily limit when Google resets it at midnight Pacific time. The Today page shows the time, and **Try now** continues at once, for example after you change your plan. A limit never counts as a failed attempt. To hit the limit less often, set `GEMINI_REQUESTS_PER_MINUTE` in `.env` a little below the limit that Google AI Studio shows for your model. Job alerts and newsletters from known senders are filed by rules and never use your quota.

Other errors are retried up to 10 times over about 6 hours. After that, use **Retry failed** in Settings.

### Q: I used an older version. How do I get the improved results for old emails?
Emails that were already processed are not read again by themselves. To rebuild everything from Gmail, stop the worker and run `uv run python reset_and_sync.py --enqueue-only`, then start Relayn. This **deletes your current records, including notes and manual changes**, and reads each email with Gemini again.

### Q: Interviews from my calendar are missing.
Open **Settings** and click **"Add calendar"**. If you connected Gmail before calendar support existed, Google has to ask for permission once more. Events that match no opportunity appear on the Today page, where you can choose the company.

### Q: How do I switch back to Offline Synthetic Demo Mode?
Use a separate database, as described in [Try it with demo data](#try-it-with-demo-data). A database that was connected to a real mailbox never receives sample emails, so the two cannot mix.

---

*Relayn — Engineered for developers who want to manage their career, not their spreadsheets.*
