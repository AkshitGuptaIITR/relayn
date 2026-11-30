# Relayn UI/UX, Sankey & Frontend Architecture Audit

> **Document Purpose:** Comprehensive design, usability, data-visualization, accessibility, and frontend-code audit of Relayn (`frontend/`), structured as a **pick-and-choose decision and implementation backlog**. Check off (`[x]`) the visual direction, Sankey replacement strategy, and tasks you want to execute in the next pass.
>
> **Audit Method:** Dual-agent isolated evaluation (`impeccable critique` + `impeccable audit` + Vercel Web Interface Guidelines + end-to-end backend/frontend Sankey verification)  
> **Target Scope:** `frontend/index.html`, `frontend/package.json`, `frontend/src/**/*`, cross-checked against `REQUIREMENTS.md`, `ARCHITECTURE.md`, and `backend/app/api/*`  
> **Date:** 2026-12-01

---

## Table of Contents
1. [Executive Scorecard & Strategic Verdict](#1-executive-scorecard--strategic-verdict)
2. [Sankey Chart & Dashboard Analytics Audit (Why It Is Incorrect & Not Useful)](#2-sankey-chart--dashboard-analytics-audit-why-it-is-incorrect--not-useful)
3. [UX & Design Critique (Holistic, Heuristics, Cognitive Load, Journey & Personas)](#3-ux--design-critique-holistic-heuristics-cognitive-load-journey--personas)
4. [Color, Typography & Visual System Audit + Redesign Directions](#4-color-typography--visual-system-audit--redesign-directions)
5. [Page-by-Page & Flow Gap Analysis (Current UI vs. Spec & Backend)](#5-page-by-page--feature-gap-analysis-current-ui-vs-spec--backend)
6. [Technical Quality, Detector, Web Interface Guidelines & Code Architecture](#6-technical-quality-detector-web-interface-guidelines--code-architecture)
7. [Pick-and-Choose Decision Matrix & Implementation Backlog](#7-pick-and-choose-decision-matrix--implementation-backlog)

---

## 1. Executive Scorecard & Strategic Verdict

| Evaluation Framework | Score / Verdict | Rating Band | Summary |
|---|---|---|---|
| **UX Design Heuristics** (Nielsen's 10, 0–4 each) | **11 / 40** (27.5%) | **Critical** | Major overhaul needed; hidden error states, fake/hardcoded status indicators, missing evidence & edit flows, broken navigation state. |
| **Technical Audit** (5 dimensions, 0–4 each) | **7 / 20** (35%) | **Poor** | Zero design tokens, verified WCAG AA contrast failures (`3.7:1` / `2.7:1`), `<div onClick>` cards, N+1 fetches, broken ESLint (`TS 7.0`), `727.36 kB` single JS chunk. |
| **Cognitive Load Checklist** (8 checks) | **7 / 8 failed** | **High Load** | Sync telemetry dominates Overview; 29 competing read/action targets on landing; review queue forces memory recall. |
| **Design Specificity Verdict** | **Generic AI Admin Kit** | **Fail** | Dark `slate-950/900` + `indigo` + 9 neon pill hues contradicts `REQUIREMENTS.md:383-385` (*"polished personal productivity product... light theme"*). |
| **Implementation Integrity Verdict** | **Fail** | **Fail** | Fabricated Sankey flow numbers, hardcoded `"Sync Idle"` / `"Synthetic Ingestion"` / `"Pydantic AI (v2.66.0)"` strings, stub `ContactsPage`, unremoved Vite starter assets. |

### Core Recommendation: Clean Frontend UI & Architecture Rebuild vs. Incremental Patching

**Recommendation: Clean UI & Architecture Rebuild inside `frontend/`** (retaining `vite.config.ts`, `tsconfig*.json`, and `AuthProvider` / domain types refactored cleanly) rather than patching CSS classes in place.

**Why a clean rebuild is faster and cleaner:**
1. **Small surface area:** Only ~20 active TypeScript/TSX files exist in `frontend/src/`. Rebuilding over a cohesive component kit (`shadcn/ui` or a small curated Radix + Tailwind v4 token primitive layer, as planned in `REQUIREMENTS.md:564` and `ARCHITECTURE.md:13`) is less work than retrofitting contrast, focus rings, touch targets, headings, and responsive drawers across 9 copy-pasted pages.
2. **Theme polarity & token rewrite:** `frontend/src/index.css` is 1 line (`@import "tailwindcss";`). Every screen hardcodes `slate-*`/`indigo-*` utilities and raw hex literals. Moving to a calm, spec-aligned light palette (or refined token system) touches almost every JSX element anyway.
3. **Structural data & routing fixes needed regardless:** Replacing local `useState(selectedOppId)` with `/opportunities/:id`, removing the `FollowUpsPage` N+1 waterfall, rebuilding the Sankey/funnel analytics on real backend data, implementing `ContactsPage`, fixing `apiClient` error handling (`401`/`409`/`422`/`429`), adding `ErrorBoundary` + `React.lazy`, and fixing the broken ESLint/TypeScript config touch the core wiring of every existing page.

---

## 2. Sankey Chart & Dashboard Analytics Audit (Why It Is Incorrect & Not Useful)

The centerpiece chart (`frontend/src/features/dashboard/true-sankey-diagram.tsx` inside `pipeline-analytics-dashboard.tsx`) has **critical data-fabrication bugs, math errors, SVG geometry clipping, and poor UX utility**.

### 2.1 Five Reasons the Current Sankey Shows Incorrect Data

1. **Fabricated Stage Counts via Hardcoded Multipliers (`true-sankey-diagram.tsx:60-69`):**
   ```ts
   const totalApplications = Math.max(appliedCount, 1)
   const totalLeads = Math.max(leadCount, 0)
   const screens = Math.max(screeningCount, Math.round((interviewCount + oaCount + offerCount) * 1.2))
   const techAssessments = Math.max(oaCount, Math.round(interviewCount * 0.8))
   const fullInterviews = Math.max(interviewCount, Math.round(offerCount * 1.5))
   const offers = Math.max(offerCount, 0)
   const directRejections = Math.max(rejectedCount, 1)
   const ghosted = Math.max(ghostedCount, Math.round(totalApplications * 0.4))
   ```
   - Even if **0** applications are ghosted (>30 days idle), it invents **`40%` of all applications as Ghosted**.
   - Even if **0** applications are rejected, it forces `directRejections = 1`.
   - Even if **0** opportunities went through a phone screen or OA, it fabricates `screens = round((interview + oa + offer) * 1.2)` and `techAssessments = round(interview * 0.8)`.
2. **Fabricated Link Splits & `Math.max(1, ...)` Ghost Ribbons (`true-sankey-diagram.tsx:101-122`):**
   - Every edge uses arbitrary hardcoded ratios (`0.85`, `0.7`, `0.3`, `0.15`, `0.8`, `0.2`, `0.9`, `0.1`, `0.6`) and wraps the value in `Math.max(1, ...)`.
   - **Consequence:** When `offers === 0`, `{ source: 5, target: 7, value: Math.max(1, stats.offers) }` still draws an emerald ribbon of volume `1` flowing into **`Offers (0)`**!
   - When `leads === 0`, `Recruiter Outreach (0)` still emits two outgoing bands (`>= 1` to Phone Screen and `>= 1` to Ghosted).
3. **Broken Flow Conservation (Node Labels Contradict Ribbon Heights):**
   - Tracing the first 5 synthetic scenarios in `backend/tests/fixtures/generate_fixtures.py:13-141` (**Stripe** = `offer`, **Datadog** = `interviewing`, **Google** = `lead`, **Meta** = `rejected`, **Anthropic** = `assessment`):
     - Real counts: `appliedCount = 4`, `leadCount = 1`, `screeningCount = 0`, `oaCount = 1`, `interviewCount = 1`, `offerCount = 1`, `rejectedCount = 1`, `ghostedCount = 0`.
     - Chart output: `Applications (4)` emits `2 + 1 + 3 = 6` outgoing units; `Recruiter Outreach (1)` emits `2` outgoing units; `Rejections (1)` receives `1 + 1 + 1 + 1 = 4` incoming units; `Ghosted (2)` is completely invented (`0` actual).
4. **No Historical Transition Data (Current Snapshot Only):**
   - `OpportunitySummaryDTO` (`backend/app/schemas/career.py:44-55`) returns only each opportunity's **current** `status`, not the stage transitions recorded in `opportunity_events` (`backend/app/models/career.py:140-175`).
   - Real software engineering loops frequently skip stages (e.g., `Datadog`: `Applied -> Interviewing` without OA; `Recruiter Lead -> Interviewing` without cold application) or stay **currently active** at `Applied`, `Screening`, `Assessment`, or `Interviewing` without flowing onward yet. Without an `"Active / In Progress"` terminal sink per stage and real `OpportunityEvent` traversal from the backend, a multi-stage Sankey is mathematically impossible.
5. **Companion Dashboard Metric Bugs (`dashboard-page.tsx:17-19`, `pipeline-analytics-dashboard.tsx:19-27,46-50`):**
   - `interviewsCount` only counts `['screening', 'assessment', 'interviewing']` — **excluding `offer`** (and previously interviewed `rejected` roles!). If 1/1 application reaches `offer`, the UI displays **`Interview Rate: 0%`** alongside **`Offer Rate: 100%`**.
   - `STAGE_ORDER` in `pipeline-analytics-dashboard.tsx:19-27` omits `withdrawn` even though it is a valid status (`backend/app/services/pipeline.py:33`, `frontend/src/types/career.ts:55`).
   - `Offers Received: X% win rate` (`dashboard-page.tsx:68`) and `Offer Rate: X%` (`pipeline-analytics-dashboard.tsx:72`) duplicate the exact same metric ~100px apart.

### 2.2 Five Reasons the Current Sankey Is Visually Broken & Not Useful

1. **Left-Edge Label Clipping (`true-sankey-diagram.tsx:127-130, 209-227`):**
   - `d3Sankey` uses `extent([[20, 20], [width - 170, height - 20]])`, leaving only `20px` on the left.
   - Line 209 sets `isRightSide = node.x0 > width / 2`, and line 220 sets `x={isRightSide ? node.x1 - node.x0 + 8 : -8}` with `textAnchor="end"` for left nodes.
   - Stage 0 labels (`Applications (N)` and `Recruiter Outreach (N)` at `x0 = 20`) draw leftwards starting at `x = 12` into negative SVG coordinates (`x ≈ -95`), **clipping the text off the canvas**.
2. **Middle-Column Label Overlap:** Nodes in intermediate columns render labels directly across incoming flow ribbons without a background pill/halo.
3. **Non-Responsive Fixed `880×360` Canvas (`line 23, 156`):** Forces horizontal scrollbars on viewports `<940px` and looks tiny on large monitors.
4. **Hover-Only Top Banner + Wrong Copy (`line 145-153`):** Shows `"1 candidates"` (an ATS recruiter term, not a job-seeker term) in a fixed banner above the SVG rather than a contextual tooltip; inaccessible to keyboard/touch users.
5. **Zero Drill-Down Utility:** Clicking `Ghosted / No Reply` or `Tech Rounds` does nothing — users cannot inspect *which* companies are ghosted or stalled.

### 2.3 Selectable Visualization Replacement Options

Pick one direction in Section 7:

- **Option S1 — Actionable Stage Funnel + Source Conversion + Stale Aging (Recommended for Overview)**
  - Replace the Sankey on the main Overview page with three genuinely useful, 100% accurate views derived directly from backend records:
    1. **Cumulative Stage Progression Funnel** (*All Opportunities → Reached Screen → Reached Technical/OA → Reached Loop → Offers*), showing real drop-off rates and counts (honoring `offer` and `withdrawn`).
    2. **Channel / Source Yield Comparison** (*Cold Applications vs. Recruiter Outreach / Leads*), answering *"Which channel gets me interviews?"*
    3. **Stale / Ghosted Watchlist** (*Applied >14d or >30d with no reply*), each row clickable directly to the opportunity.
- **Option S2 — Real Event-Backed Sankey (Dedicated Analytics Tab / Toggle)**
  - Add a backend `GET /api/career/analytics/funnel` endpoint that reads `opportunities` + `opportunity_events` to compute **actual** observed transitions plus explicit **`Still Active`** sinks (zero fake minimums, zero 0-count edges).
  - Render via responsive `viewBox` with `150px` left/right label gutters, accessible `<title>` + data-table toggle, `"opportunities"` copy, and **click-to-filter** navigation to `/opportunities?stage=...`.
- **Option S3 — Weekly Application Velocity & Milestone Timeline**
  - Add the missing `REQUIREMENTS.md:422` **"Applications over time"** bar/area chart (weekly/monthly cadence) alongside upcoming interview milestones.

---

## 3. UX & Design Critique (Holistic, Heuristics, Cognitive Load, Journey & Personas)

### 3.1 Strengths Worth Preserving
1. **Tailored SWE Interview Loop Domain Model (`opportunity-detail.tsx:20-29, 114-215`):** Explicit modeling of `recruiter_screen`, `technical_screen`, `coding_dsa`, `system_design`, `take_home_review`, `hiring_manager`, `behavioral`, and `onsite_loop` with round numbers, direct video meeting links, and `Prep Focus` notes gives Relayn clear product differentiation.
2. **Disciplined Anti-Chatbot Focus (`REQUIREMENTS.md:7`, `app-layout.tsx:17-24`):** Keeping navigation focused on pipeline execution rather than bolting on a generic chat drawer fits *"Your job search, on autopilot."*
3. **Clean Security & Auth Boundary (`auth-context.tsx`, `lib/api.ts`, `login-page.tsx`):** Single-owner local unlock, encrypted session cookie (`HttpOnly`, `SameSite=Lax`), CSRF header injection, and separation of app login from `gmail.readonly` OAuth match the local-first model.

### 3.2 Nielsen's 10 Usability Heuristics (Score: 11 / 40 — Critical)

| # | Heuristic | Score | Key Findings & Code Evidence |
|---|---|---|---|
| 1 | **Visibility of System Status** | **1 / 4** | Hardcoded green pulsing `"Sync Idle"` (`app-layout.tsx:70`) & `"Single Mailbox"` (`:93`); hardcoded `"Synthetic Ingestion"` (`sync-control-panel.tsx:40`); `?connected=true`/`?error=...` OAuth params ignored (`settings-page.tsx`); `sync_error` & `failed_jobs` hidden (`sync-control-panel.tsx`); `Review Queue` missing nav count badge (`app-layout.tsx:20`); mutations lack pending indicators (`review-queue-page.tsx`, `follow-ups-page.tsx`). |
| 2 | **Match System / Real World** | **2 / 4** | Strong SWE round taxonomy (`opportunity-detail.tsx:20-29`), undermined by `"candidates"` in Sankey (`true-sankey-diagram.tsx:148`), `"Queued Jobs"` / `"Completed Jobs"` / `"generation fencing"` / `"Pydantic AI (v2.66.0)"` leaks, `"Lock Application"` (`app-layout.tsx:81`), and raw `.replace(/_/g, ' ')` enums. |
| 3 | **User Control and Freedom** | **1 / 4** | `selectedOppId` in `useState` (`App.tsx:25`) breaks browser Back/Forward/refresh; no undo or edit on Review proposals; no `Dismiss` UI for follow-ups (`follow-ups-page.tsx:90`); no manual status editing on Opportunity Detail; no clear-filters control. |
| 4 | **Consistency and Standards** | **2 / 4** | Inconsistent container widths (`max-w-6xl` vs `5xl` vs `4xl` vs unconstrained `App.tsx:37`); shell `<h1>` (`16px`) smaller than page `<h2>` (`20px`); `"Complete"` vs `"Done"` for identical follow-up mutation (`opportunity-detail.tsx:256` vs `follow-ups-page.tsx:94`); conflicting Demo indicators across `AppLayout`, `SyncControlPanel`, and `SettingsPage`. |
| 5 | **Error Prevention** | **1 / 4** | Two quick clicks permanently purge all career data and emails (`settings-page.tsx:203-218`) with no typed safeguard or record-count summary; `Disconnect Mailbox` fires immediately without confirmation (`:142`); `ReviewQueuePage` allows accepting proposals without seeing source email evidence. |
| 6 | **Recognition Rather Than Recall** | **1 / 4** | `ReviewQueuePage` hides source email evidence and existing values; `OpportunityDetailView` hides underlying email bodies/Gmail links; `SettingsPage` hides Google OAuth setup instructions when unconfigured; `AppLayout` hides actual connected mailbox address. |
| 7 | **Flexibility and Efficiency** | **1 / 4** | Zero keyboard shortcuts (`/` search, `j/k`, `Esc`, `Cmd+K`); no search input, sorting, or compact table view in `OpportunityList`; no batch accept/complete; `FollowUpsPage` triggers an N+1 API waterfall (`follow-ups-page.tsx:25-48`). |
| 8 | **Aesthetic and Minimalist Design** | **1 / 4** | Box-in-box dark cards (`slate-900` wrapping `slate-950`), 9 competing accent hues, duplicated offer-rate metrics, infra `SyncControlPanel` dominating Dashboard hero, and uncleaned Vite scaffold files (`App.css`, `hero.png`, `<title>frontend</title>`). |
| 9 | **Error Recovery** | **0 / 4** | Zero `isError` handling across all data queries (`OpportunityDetailView:53` traps user in infinite `"Loading..."` on error); OAuth redirect errors (`?error=...`) silently dropped; failed mutations show no error alert; `SyncControlPanel` drops `status.sync_error`. |
| 10 | **Help and Documentation** | **1 / 4** | No first-run onboarding checklist, no empty-state guidance on Dashboard (`opportunities.length === 0`) or Follow-ups (literally blank), no explanation of confidence thresholds or Google Cloud OAuth setup when credentials are missing. |

### 3.3 Cognitive Load Assessment (Score: 7 / 8 Failures — High Load)

| Checklist Criterion | Status | Observed Failure |
|---|---|---|
| 1. Single focus | **FAIL** | `DashboardPage` mixes sync worker counters, 4 KPIs, 2 rate pills, an 8-node Sankey, and a 7-bar chart—with zero daily priority focus. |
| 2. Chunking (≤4 items/group) | **FAIL** | 6 nav links + Lock button in sidebar; 5 filter pills; 28 visual data elements inside `PipelineAnalyticsDashboard`. |
| 3. Grouping | **Borderline Pass** | `OpportunityDetailView` and `SettingsPage` group cards logically, though `SyncControlPanel` groups infra telemetry inside Career Overview. |
| 4. Visual hierarchy | **FAIL** | Static shell `<h1>` (`16px`) < page `<h2>` (`20px`); equal dark-bordered boxes make infra counters visually heavier than career insights. |
| 5. One thing at a time | **FAIL** | `OpportunityDetailView` expands all rounds, prep notes, assessments, tasks, contacts, and timelines flatly with no priority fold or tabs. |
| 6. Minimal choices (≤4 options) | **FAIL** | Dashboard exposes ~29 distinct visual read/action targets before any company/task appears; Opportunity cards pack 8–10 metadata points each. |
| 7. Working memory | **FAIL** | **Memory Bridge failure:** `ReviewQueuePage` shows proposed fields without source email quotes or current DB values—forcing users to remember Gmail content or leave the page. |
| 8. Progressive disclosure | **FAIL** | Worker job counts, `generation fencing`, framework versions, and Sankey sub-flows sit inline at full prominence instead of on-demand drawers/settings. |

### 3.4 Emotional Journey Summary (Peaks & Valleys)

- **Login (`login-page.tsx`):** Calm dark card, but `placeholder-slate-600` (`2.7:1`) is dim, no show/hide password toggle, no `"Keep me signed in"`, and crypto jargon (`Argon2id & AES-256-GCM`) feels sterile.
- **First-Run / Empty (`dashboard-page.tsx`):** **Severe Valley.** Four `0` KPI cards, technical sync telemetry claiming `"Synthetic Ingestion"`, and blank whitespace below with zero onboarding guidance.
- **Connecting Gmail (`settings-page.tsx`, `sync-control-panel.tsx`):** **Trust Valley.** Backend redirects to `/settings?connected=true` (or `?error=...`), `SettingsPage` ignores the query params, and `SyncControlPanel` *still* hardcodes `"Mode: Synthetic Ingestion (Offline Fixtures)"`.
- **Daily Dashboard (`dashboard-page.tsx`, `true-sankey-diagram.tsx`):** **Confusion Valley.** Missing Daily Briefing / Today's Tasks; left Sankey labels clipped; fake green link into `Offers (0)`.
- **Review Queue (`review-queue-page.tsx`):** **Anxiety Valley.** Cannot see source email quote, current values, or edit controls before clicking `Accept`.
- **Opportunity Detail (`opportunity-detail.tsx`):** **Peak → Drop-off.** SWE interview rounds + meeting links + prep notes are a genuine high point, followed by frustration when unable to edit stage/notes, inspect source emails, dismiss tasks, or press browser `Refresh` (`F5` loses `selectedOppId`).
- **Follow-ups (`follow-ups-page.tsx`):** **Dead End.** Blank white/dark void when 0 tasks are pending; no opportunity link or `Dismiss` button when tasks exist.

### 3.5 Persona Red Flags

- **Alex (Power User):** Cannot middle-click/Cmd+click cards (`<div onClick>`), loses detail view on `F5` (`useState`), has no search/sort/table view in `OpportunityList`, has zero keyboard shortcuts (`⌘K`, `j/k`, `a/d`), and lacks batch triage.
- **Sam (Accessibility-Dependent):** Cannot reach any opportunity via Tab/Enter (`opportunity-list.tsx:84`); cannot read Sankey (`hover`-only `<path>`, clipped SVG labels, no `aria-label`/table fallback); suffers `3.7:1` / `2.7:1` contrast failures and `h-screen overflow-hidden` collapse at `200%` zoom.
- **Jordan (First-Timer):** Sees contradictory `"Demo"` / `"Synthetic Ingestion"` / `"Live Gmail"` labels; sees fake `"Offers (0)"` Sankey flow & `"candidates"` copy; lands on dead `"No recruiter contacts discovered yet"` stub.
- **Riley (Stress Tester):** Hitting an invalid/deleted opportunity ID or API 500 traps `OpportunityDetailView` in infinite `"Loading..."`; `FollowUpsPage` triggers `1 + N` HTTP waterfall requests; OAuth/mutation errors fail silently.

---

## 4. Color, Typography & Visual System Audit + Redesign Directions

### 4.1 What Is Wrong With the Current Visual System

1. **Contradicts Explicit Product Polarity (`REQUIREMENTS.md:383-385`):**
   - Spec: *"The application should feel like a polished personal productivity product rather than an internal admin dashboard. Use a clean, professional design. Prefer a light theme with neutral backgrounds, thoughtful spacing, clear typography, subtle borders, and restrained accent colors."*
   - Reality: Hardcoded dark `slate-950` (`#020617`) + `slate-900` (`#0f172a`) + `slate-800` (`#1e293b`) + heavy `shadow-xl` boxes.
2. **Rainbow Semantic Overload (9+ Simultaneous Accent Colors):**
   - `indigo` (brand, buttons, active nav, `applied`, timeline dots, `coding_dsa`, alert banners), `blue` (`lead`, `technical_screen`), `purple` (`screening`, `recruiter_screen`), `amber` (`assessment`, demo badge, follow-ups, queued jobs, review icon), `cyan` (`interviewing`, `system_design`, interview rate), `emerald` (offer, salary, completed jobs, idle dot, complete buttons), `rose` (`withdrawn`, errors, danger zone, logout hover), `fuchsia` (`onsite_loop`), `red` (Gmail icon in `settings-page.tsx:93`).
   - Result: Everything glows equally (`bg-*-500/10 border-*-500/20`), destroying priority signaling.
3. **Verified Contrast Failures (`impeccable` Puppeteer Measurement):**
   - `p.text-xs.text-slate-500` on `bg-slate-900` (`login-page.tsx:98`): **`3.7:1`** (fails WCAG AA `4.5:1`). Same pattern repeats across 9 files.
   - `#password` placeholder (`placeholder-slate-600` on `bg-slate-950`, `login-page.tsx:64`): **`2.7:1`** (fails WCAG AA `4.5:1`).
4. **Typography Defects:**
   - Zero loaded font family (`index.css:1` is `@import "tailwindcss";`, relying on fallback system stack).
   - Inverted heading hierarchy: `app-layout.tsx:89` `<h1>` is `16px` (`text-base`), while subpage `<h2>` headings are `20px` (`text-xl`). Login skips `<h1>` and starts at `<h2>`. Lists jump `<h2>` → `<h4>`.
   - Overuse of `10px`–`12px` (`text-[10px]`, `text-[11px]`, `text-xs`) for primary prose like prep notes, event summaries, and danger warnings.
   - Missing `tabular-nums` on every KPI counter, percentage, sync count, and date (causes layout jitter during 5–6s polling).
   - Overuse of `font-mono` for non-code metadata (dates, domains, emails, Sankey hover banner).
5. **Visual Slop & Dead Template Styling:**
   - Live detector flagged `icon-tile-stack` (`56×56px` rounded icon tile directly above `h2 "Relayn"` on `login-page.tsx:33-36`) and `straggler` (`"AES-256-GCM."` orphan word at `390×844`).
   - Hardcoded pulsing green dot next to `"Sync Idle"` (`app-layout.tsx:70`) misuses `animate-pulse` (reserved for active work, not idle).

---

### 4.2 Selectable Visual & Color Directions (Pick One)

Relayn operates in **Operate** mode (daily pipeline triage, evidence verification, clarity under uncertainty). Choose **one** direction below:

#### `[x]` Direction A: **"Editorial Crisp" — Warm Daylight Studio (Recommended)**
*Best alignment with `REQUIREMENTS.md:385`. Calm, low-stress productivity feel (Linear Light × Things 3 / Notion).*
- **Surfaces:**
  - App Canvas: `#F7F6F2` (Warm Stone)
  - Sidebar Rail: `#F0EFEA` (Soft Parchment)
  - Elevated Cards / Table / Inputs: `#FFFFFF` with hairline border `#E4E2DC`
  - Subtle Hover / Nested Row: `#F9F8F5`
- **Typography & Ink:**
  - Ink Primary: `#18181B` (~16:1 on white)
  - Ink Secondary: `#52524E` (~7.3:1 on white)
  - Ink Muted: `#6B6A64` (~5.1:1 on `#FFFFFF` and ~4.7:1 on `#F7F6F2` — AA safe!)
  - Font: `Inter` or `Plus Jakarta Sans` + `font-variant-numeric: tabular-nums`; `JetBrains Mono` strictly for technical IDs/URLs.
- **Restrained Accent & Semantic Tokens:**
  - **Primary Brand / Interactive Accent:** Deep Cobalt `#2563EB` (hover `#1D4ED8`, subtle tint `#EFF6FF`)
  - **Active Interview / Live Round:** Deep Teal `#0F766E` (`#F0FDFA`)
  - **Offer / Success:** Forest Emerald `#15803D` (`#F0FDF4`)
  - **Action / Follow-up / Review Warning:** Warm Ochre `#B45309` (`#FFFBEB`)
  - **Rejection / Error / Danger:** Muted Crimson `#B91C1C` (`#FEF2F2`)
  - **Neutral Pipeline Stages (`lead`, `applied`, `withdrawn`):** Neutral Stone `#F1F0EB` with `#44443F` text + `6px` status dot (cuts rainbow clutter dramatically).

#### `[ ]` Direction B: **"Precision Instrument" — Cool Paper & Ink Workspace**
*Ultra-crisp, analytical software-engineering clarity (Stripe Dashboard × Attio CRM). Ideal for dense 50–150 application tables.*
- **Surfaces:**
  - App Canvas: `#F8FAFC` (Cool Slate-50)
  - Sidebar & Topbar: `#FFFFFF` with `#E2E8F0` dividers
  - Elevated Cards / Tables: `#FFFFFF` with `#E2E8F0` border and subtle `0 1px 2px rgba(15,23,42,0.04)` shadow
- **Typography & Ink:**
  - Ink Primary: `#0F172A` | Ink Secondary: `#334155` | Ink Muted: `#475569` (~7.5:1 on white)
  - Font: `Inter` + `JetBrains Mono` for salaries, timestamps, and round indices (`tabular-nums`).
- **Restrained Accent & Semantic Tokens:**
  - **Primary Accent:** Crisp Indigo `#4338CA` (`#EEF2FF`)
  - **Live Interviews / Video:** Sky `#0369A1` (`#F0F9FF`)
  - **Offer:** Emerald `#047857` | **Attention:** Amber `#B45309` | **Error:** Rose `#BE123C`
  - **Stage Pills:** White/Slate-100 pill (`border-slate-200`) with a small `6px` colored status dot instead of saturated full-pill tints.

#### `[ ]` Direction C: **"Obsidian Cockpit" — Refined Neutral Dark Mode (+ Optional Light Toggle)**
*Keep dark mode deliberately, but eliminate muddy `slate-900` box-stacking, fix all AA contrast gaps, and replace rainbow neons.*
- **Surfaces:**
  - App Canvas: `#0B0D11` (Neutral Obsidian)
  - Sidebar Rail: `#111319`
  - Cards / Tables: `#161922` with hairline `rgba(255,255,255,0.09)` border (no heavy `shadow-xl`)
  - Elevated / Nested Input: `#0E1117`
- **Typography & Ink:**
  - Ink Primary: `#F4F4F5` | Ink Secondary: `#C4C4CC` | Ink Muted: `#9CA3AF` (~7.0:1 on `#161922` — cures current `3.7:1` failures!)
- **Restrained Accent & Semantic Tokens:**
  - **Primary Accent:** Cool Periwinkle `#818CF8` (actions/links only)
  - **Status Semantics:** Limit colored badges strictly to `Offer` (`#34D399`), `Interviewing` (`#38BDF8`), `Needs Action` (`#FBBF24`), `Error/Danger` (`#FB7185`); keep `Lead`/`Applied`/`Rejected`/`Withdrawn` in clean zinc surfaces (`#222633` / `#D4D4D8`).

---

## 5. Page-by-Page & Feature Gap Analysis (Current UI vs. Spec & Backend)

| Surface | Current State & Line References | Spec (`REQUIREMENTS.md`) & Backend Reality | Required Fixes |
|---|---|---|---|
| **Shell & Nav** (`app-layout.tsx`) | `h-screen overflow-hidden` traps mobile scroll (`:27`); `<NavLink to="/">` missing `end` (`:48`); hardcoded `"Sync Idle"` green pulsing dot (`:70`) & `"Single Mailbox"` (`:93`); static `16px` `<h1>` (`:89`); no pending review count. | Show pending review count in nav (`:404`); dynamic page `<h1>`; collapsible mobile nav; live sync status & connected mailbox email (`GET /api/sync/status`, `GET /api/settings`). | Replace fixed `h-screen` with `min-h-screen` + mobile drawer; pass `end` on `/`; wire real sync/mailbox pill + pending review badge; move `<h1>` into each page; add skip-to-content link. |
| **Login** (`login-page.tsx`) | `icon-tile-stack` slop (`:33-36`); starts at `<h2>` (`:36`); `2.7:1` placeholder & `3.7:1` footer contrast (`:64,98`); button disabled when empty (`:82`); missing `"Keep me signed in"` & password toggle; mobile `"AES-256-GCM."` straggler. | Simple password-only login with `"Keep me signed in"`, clear error/rate-limit feedback, and demo vs real label (`:391,447`). | Add real `<h1>`, inline validation, show/hide toggle, `role="alert"` error box, `"Keep me signed in"` (+ backend TTL support), AA contrast, and clear Demo/Local indicator. |
| **Overview Dashboard** (`dashboard-page.tsx`, `sync-control-panel.tsx`) | `SyncControlPanel` (4 infra counters, hardcoded `"Synthetic Ingestion"`, hidden `sync_error`/`failed_jobs`) sits on top; fabricated Sankey + buggy `interviewRate` below; blank void when `total === 0`. | Top metrics (`Total`, `Active`, `Recruiter leads`, `Interviews`, `Offers`, `Pending follow-ups`), **Daily Career Briefing**, **Priority follow-ups**, **Recent activity**, **Discovered opportunities**, and honest charts (`:406-432`). | Demote sync telemetry to slim ambient top status bar + Settings diagnostics; build Daily Briefing + Today's Priority Actions hero; replace fake Sankey (Section 2.3); add rich First-Run Onboarding empty state. |
| **Applications & Leads** (`App.tsx`, `opportunity-list.tsx`) | Merged list with no `application` vs `lead` tabs; `selectedOppId` in `useState` (`App.tsx:25`); `<div onClick>` cards (`:84`); only 5 filter buttons; no search, sort, or table view; fake `'company.com'` fallback (`:100`). | Separate or clearly distinguish **Applications** vs **Opportunities & Leads** (`:396-397,470-475`); searchable, filterable table/board (`:435-448`); URL deep-linking. | Route `/opportunities/:id` (+ URL `?type=&status=&q=` sync); convert cards to `<Link>`; add Search, Type tabs (`All` / `Applications` / `Recruiter Leads`), Sort, and compact Table/Card toggle; remove fake `'company.com'`. |
| **Opportunity Detail** (`opportunity-detail.tsx`) | Traps user on `"Loading..."` on query error (`:53`); ignores `scheduled_at` & `is_time_uncertain` (`:164`); hides `notes`, `company_domain`, `linkedin_url`, `email_message_id`; read-only status; no `Dismiss` task; unvalidated `meeting_url` (`:179`); broken completed line-through styling (`:235`). | Spec says *"one of the strongest parts of the product"* (`:452`): full details, AI summary, manual status editing, field provenance, source email content + **"Open in Gmail"** link, pending review links, and structured timestamps (`:450-469`). | Add `isError` retry state; format `scheduled_at` + timezone + uncertain-time badge; validate `^https?://` + `rel="noopener noreferrer"`; add `Dismiss` task button; expose source email preview / Gmail thread link, `notes`, and manual status/field edit API + UI. |
| **Contacts** (`App.tsx:52-61`) | Hardcoded stub `"No recruiter contacts discovered yet."` with zero API call. | Full Contacts directory (`Name`, `Email`, `Company`, `Designation`, `Related opportunities`, `Last interaction`, `History`) (`:476-486`). | Add backend `GET /api/career/contacts` (with company + opportunity count + last interaction) and build searchable Contact Directory with clickable links to opportunities & LinkedIn. |
| **Follow-Ups** (`follow-ups-page.tsx`) | N+1 query waterfall (fetches `/opportunities/{id}` for *every* opportunity, `:25-48`); completely blank screen when 0 pending tasks (`:61`); no Dismiss, priority, link to opportunity, or completed tab; raw `due_date`. | Actionable tasks with priority, due date, reason, associated company, completion & dismiss controls (`:488-491`). | Add backend `GET /api/career/follow-ups` (single request); group by `Overdue` / `Upcoming` / `Completed & Dismissed`; add `Complete` + `Dismiss` + link to `/opportunities/:id`; add encouraging empty state. |
| **Review Queue** (`review-queue-page.tsx`) | Shows proposed changes with hardcoded `'Software Engineer'`/`'Applied'` fallbacks (`:108,113`); **no source email evidence**, **no current vs proposed diff**, **no inline Edit**, **no link to opportunity**, **no resolved filter**, no pending lock/error handling. | Show source email evidence, current vs proposed diff, accept / edit / dismiss, link to affected opportunity/email, and Pending vs Resolved filter (`:498-501`). | Enrich `ReviewProposalDTO` with email snippet/subject/thread link + current opportunity fields; add side-by-side Evidence vs Proposed Diff + Inline Edit form + `Pending`/`Resolved` tabs + optimistic error handling. |
| **Settings** (`settings-page.tsx`) | Ignores `?connected=true` / `?error=...` OAuth redirects (`google_oauth.py:58-130`); hardcodes `"Pydantic AI (v2.66.0)"` & `"google:gemini-3.5-flash-lite"` (`:170,174`); lacks `PATCH /api/settings` controls (timezone/demo mode); lacks confirmation on Disconnect; 2-click Purge lacks typed safeguard; lacks OAuth `.env` setup state. | Timezone, lookback, follow-up interval, auto-sync/polling, worker health/heartbeat, failed job retry, AI provider/model status & acknowledgment, OAuth status + setup guidance, confirmed purge (`:502-522`). | Parse `useSearchParams()` for OAuth banner; add timezone selector & editable preferences wired to `PATCH /api/settings`; expose real `AI_PROVIDER`/`GEMINI_MODEL`/worker status from backend; add Disconnect modal + typed `"PURGE"` safeguard. |

### Backend Support Needed for Complete UI Fixes
*(Note: UI visual, contrast, routing, Sankey honesty, and accessibility fixes can happen purely in `frontend/`; the items below require small, clean additions to `backend/app/api/*`)*:
1. `GET /api/career/analytics/funnel` — Event-backed stage transition counts + explicit active sinks + source conversion rates (powers an honest Sankey/Funnel).
2. `GET /api/career/contacts` — Aggregate contacts with company, role, linked opportunities, and latest communication date (powers `ContactsPage`).
3. `GET /api/career/follow-ups` — Flat, filterable list of follow-ups with company/role metadata (eliminates `FollowUpsPage` N+1 waterfall).
4. `PATCH /api/career/opportunities/{id}` — Manual status/role/notes corrections with provenance event logging (`REQUIREMENTS.md:465`).
5. Expand `OpportunityDetailDTO` & `ReviewProposalDTO` with `source_email` snippet/subject/`gmail_thread_id` (enables *"Open in Gmail"* and side-by-side Review evidence).
6. Expand `SettingsResponse` with real `ai_provider`, `ai_model`, `google_oauth_configured`, and worker heartbeat timestamp; align `vite.config.ts` / `google_oauth.py` redirect URI with `RELAYN_APP_URL` (`localhost:3000` vs `127.0.0.1:8000` proxy mismatch).

---

## 6. Technical Quality, Detector, Web Interface Guidelines & Code Architecture

### 6.1 `impeccable detect` Output (Engine `0.1.32`)

- **Static scan (`frontend/src` + `frontend/index.html`, 22 files):** `0` regex findings (`[]`, exit code `0`). Impeccable notes static scans miss DOM-computed rules (`low-contrast`, `tiny-text`, `straggler`, etc.).
- **Live Browser Scan (`http://localhost:3000/login` — backend port `8000` offline so protected routes redirect to `/login`):**
  - **Desktop `1280×800` (Exit `2`):**
    - `icon-tile-stack` (`warning`, `slop`, `h2.text-3xl.font-extrabold`): `56x56px` icon tile above `h2 "Relayn"` (`login-page.tsx:33-36`) — **True Positive**.
    - `low-contrast` (`warning`, `quality`, `p.text-xs.text-slate-500`): `3.7:1` (`#62748e` on `#0f172b`, needs `4.5:1`) (`login-page.tsx:98-100`) — **True Positive**.
    - `low-contrast` (`advisory`, `quality`, `#password`): `2.7:1` (`#45556c` on `#020618`) placeholder `"Enter local master password"` (`login-page.tsx:64-65`) — **True Positive**.
  - **Mobile `390×844` (Exit `2`):** Same 3 findings plus:
    - `straggler` (`advisory`, `quality`, `p.text-xs.text-slate-500`): `"AES-256-GCM."` isolated on line 2 (`18%` of measure) (`login-page.tsx:98-100`) — **True Positive**.
- **Verified Unscanned DOM/Pattern Equivalents in Authenticated TSX:**
  - `pulsing-dot`: `app-layout.tsx:70`, `sync-control-panel.tsx:87`
  - `nested-cards`: `sync-control-panel.tsx:66`, `pipeline-analytics-dashboard.tsx:78,91`, `follow-ups-page.tsx:79`, `opportunity-detail.tsx:142,207,233,281`, `review-queue-page.tsx:105`, `settings-page.tsx:115,167`
  - `skipped-heading`: `login-page.tsx:36` (no `<h1>`); `opportunity-list.tsx:96`, `follow-ups-page.tsx:67`, `review-queue-page.tsx:75` (`<h2>` → `<h4>`)
  - `tiny-text` / `undersized-ui-text`: `text-[10px]` / `text-[11px]` across 8 files.

### 6.2 Build, Bundle & Lint Status
- **`pnpm build` (`tsc -b && vite build`):** Passes (exit `0`, `9.87s`), but emits **1 single unsplit JS chunk of `727.36 kB` (`215.07 kB` gzip)** (`>500 kB` Vite warning) because `App.tsx` eagerly imports all routes + `recharts` + `d3-sankey` on `/login`.
- **`pnpm lint` (`eslint .`):** **Crashes (exit `2`)** — `Error: typescript-eslint does not support TS 7.0.` (`package.json:36-37` pins `typescript: ~7.0.2` with `typescript-eslint: ^8.72.0`). All React hook and refresh lint rules are currently inactive!

### 6.3 Web Interface Guidelines Violations (`file:line` Index)

- **`frontend/index.html`**: `:2` missing `color-scheme`; `:5` default Vite `/favicon.svg`; `:6` missing `<meta name="theme-color">`; `:7` `<title>frontend</title>`.
- **`frontend/src/index.css`**: `:1` missing design tokens & `@media (prefers-reduced-motion: reduce)`.
- **`frontend/src/App.tsx`**: `:25` `selectedOppId` in `useState` instead of URL route; `:55` `<h2>` without page `<h1>`; `:56` dead stub `ContactsPage`; missing `ErrorBoundary` & `React.lazy`.
- **`frontend/src/app/auth-context.tsx`**: `:31,55` `any` types; `:68` `window.location.href` hard reload instead of `queryClient.clear()` + router navigate.
- **`frontend/src/app/protected-route.tsx`**: `:9` missing `role="status"` & `aria-live="polite"`; `:10` `animate-spin` without `prefers-reduced-motion`; `:11` `"..."` → `"…"`.
- **`frontend/src/app/app-layout.tsx`**: `:27` missing skip-to-main link & mobile scroll trap (`h-screen overflow-hidden`); `:48` `<NavLink to="/">` missing `end` prop & `focus-visible:ring-*`; `:52,76` bare `transition`; `:59,80,92` icons missing `aria-hidden="true"`; `:70` pulsing idle dot; `:73,92` `text-slate-500` low contrast; `:89` static `16px` `<h1>`.
- **`frontend/src/features/auth/login-page.tsx`**: `:33-36` `icon-tile-stack` & skipped `<h1>`; `:54,72,90` icons missing `aria-hidden="true"`; `:64` `2.7:1` placeholder without `"…"`; `:65,83` `:focus` instead of `:focus-visible`, bare `transition`; `:71` error missing `role="alert"`; `:82` submit disabled while empty; `:86` `"Unlocking..."` → `"Unlocking…"`; `:98` `3.7:1` contrast & missing `text-pretty`.
- **`frontend/src/features/sync/sync-control-panel.tsx`**: `:36,51` icons missing `aria-hidden="true"`; `:44` missing `focus-visible:ring-*` & bare `transition`; `:54` `"Syncing..."` → `"Syncing…"`; `:59` feedback missing `aria-live="polite"` & uses blue info box for errors; `:68,73,78` missing `tabular-nums`; `:24` un-cleared `setTimeout`.
- **`frontend/src/features/dashboard/dashboard-page.tsx`**: `:29,46,55,64,75` icons missing `aria-hidden="true"`; `:48,57,66,77` missing `tabular-nums`; `:83` `"..."` → `"…"`, low contrast; `:87` missing empty state.
- **`frontend/src/features/dashboard/pipeline-analytics-dashboard.tsx`**: `:57,80` icons missing `aria-hidden="true"`; `:68,72` missing `tabular-nums`; `:83` low contrast.
- **`frontend/src/features/dashboard/true-sankey-diagram.tsx`**: `:148` missing `tabular-nums`; `:151` low contrast; `:156` fixed `width={880}` overflow & missing `role="img"` / `aria-label` / `<title>`; `:187` mouse-only `<path>` handlers, bare `transition`; `:159-208` `as any` casts.
- **`frontend/src/features/opportunities/opportunity-list.tsx`**: `:30` filter in `useState` vs URL params; `:51` filter buttons missing `aria-pressed` & `focus-visible:ring-*`; `:66` `"..."` → `"…"`, low contrast; `:84` clickable `<div onClick>` anti-pattern; `:95` flex wrapper missing `min-w-0`; `:96` `<h4>` skips `<h3>`; `:119,125,137,143,150` icons missing `aria-hidden="true"`.
- **`frontend/src/features/opportunities/opportunity-detail.tsx`**: `:53` ignores `isError` (infinite `"Loading..."`); `:55` `"..."` → `"…"`, low contrast; `:69,250` undersized targets & missing `focus-visible:ring-*`; `:164,210,245,321` ignore `scheduled_at`/`is_time_uncertain`/timezone & `Intl.DateTimeFormat`; `:179` `rel="noreferrer"` missing `noopener` & `^https?://` check; `:235-240` broken completed task `line-through` color override; `:86-305` 13 icons missing `aria-hidden="true"`.
- **`frontend/src/features/followups/follow-ups-page.tsx`**: `:17,85` icons missing `aria-hidden="true"`; `:25-48` N+1 waterfall; `:61` missing empty state; `:67` `<h4>` skips `<h3>`; `:86` raw `due_date`; `:90` undersized button, missing `focus-visible:ring-*` & pending lock.
- **`frontend/src/features/review/review-queue-page.tsx`**: `:31,52,72,91,99` icons missing `aria-hidden="true"`; `:46` `"..."` → `"…"`; `:46,54` low contrast; `:75` `<h4>` skips `<h3>`; `:85,93` missing `focus-visible:ring-*`, pending disable, & error feedback.
- **`frontend/src/features/settings/settings-page.tsx`**: `:61` ignores `isError`; `:62` `"..."` → `"…"`, low contrast; `:78` feedback missing `aria-live="polite"` & error styling; `:80` unpadded `Dismiss` button; `:116-128,168-178` unguarded `flex justify-between`; `:134-219` missing `focus-visible:ring-*`, bare `transition`, immediate disconnect without confirm.

### 6.4 Dead Code, Unused Dependencies & Architecture Gaps
- **Unused Vite Template Files to Delete (6 files):**
  - `frontend/src/App.css` (184 lines referencing undefined CSS vars)
  - `frontend/src/assets/hero.png`, `frontend/src/assets/react.svg`, `frontend/src/assets/vite.svg`
  - `frontend/public/icons.svg`, `frontend/public/favicon.svg`
- **Unused / Redundant Dependencies (`frontend/package.json`):**
  - `d3-shape` (`^3.2.1`) and `@types/d3-shape` (`^3.2.0`) — **0 imports in codebase**.
  - Dual charting stack (`recharts` + `d3-sankey`) bloating bundle to `727.36 kB` — pick **one** (`recharts` already ships `<Sankey />`, or build lightweight SVG funnel + `d3-sankey` lazy-loaded).
- **Missing Architectural Layers:**
  - Zero shared components (`frontend/src/components/` does not exist).
  - Scattered raw React Query keys (`lib/query-keys.ts` missing).
  - Unstructured `apiClient` errors (`lib/api.ts:35-46` strips HTTP `status`, omits `429 Retry-After`, turns FastAPI `422` detail arrays into `"[object Object]"`).

---

## 7. Pick-and-Choose Decision Matrix & Implementation Backlog

Use this checklist to pick exactly what we should implement next.

### Part A — Architectural & Design Decisions (Select 1 per Row)

1. **Scope of Frontend Work:**
   - `[x]` **Clean UI & Architecture Rebuild (Recommended):** Scaffold clean tokens + shared UI primitives (`components/ui/*`), fix routing/tooling, rebuild pages cleanly while preserving Vite/API types.
   - `[ ]` **Targeted Incremental Fixes Only:** Keep existing page structure, fix Sankey math + P0/P1 bugs + contrast + routing.
2. **Visual & Color Direction (from Section 4.2):**
   - `[x]` **Direction A — "Editorial Crisp" (Recommended):** Warm Stone light theme (`#F7F6F2` + `#FFFFFF` + Deep Cobalt `#2563EB`), matches `REQUIREMENTS.md:385`.
   - `[ ]` **Direction B — "Precision Instrument":** Cool Paper light theme (`#F8FAFC` + `#FFFFFF` + Indigo `#4338CA`), compact data-table focus.
   - `[ ]` **Direction C — "Obsidian Cockpit":** Refined neutral dark mode (`#0B0D11` + `#161922` + `#818CF8`), fixing contrast & removing rainbow clutter.
   - `[ ]` **Optional:** Light default + Dark theme toggle via CSS custom properties.
3. **Dashboard & Sankey Strategy (from Section 2.3):**
   - `[x]` **Option S1 (Recommended):** Actionable Overview (*Today's Briefing + Priority Actions*) + Honest Cumulative Stage Funnel + Source Conversion + Stale/Ghosted Watchlist.
   - `[x]` **Option S2:** Add backend `/api/career/analytics/funnel` from `OpportunityEvent` history and render a **true** responsive, click-to-filter Sankey (no fake multipliers/0-ribbons).
   - `[ ]` **Option S3:** Weekly Applications Over Time chart (`REQUIREMENTS.md:422`).
4. **Backend Scope:**
   - `[x]` **Frontend + Targeted Backend API Additions (Recommended):** Add `/contacts`, `/follow-ups`, `/analytics/funnel`, `PATCH /opportunities/:id`, review email evidence, and real `SettingsResponse` fields.
   - `[ ]` **Frontend-Only Changes:** Fix everything possible against existing endpoints; remove/hide `Contacts` until backend exists.

---

### Part B — Prioritized Implementation Backlog (Check Items to Include)

#### Phase 1: Foundation, Design Tokens & Tooling (P0/P1)
- `[x]` **1.1 Fix ESLint / TypeScript toolchain** (`package.json`, `eslint.config.js`): Pin supported TypeScript (`~5.x`) for `typescript-eslint` so `pnpm lint` runs cleanly; remove unused `d3-shape` / `@types/d3-shape` (and `d3-sankey` / `@types/d3-sankey` since Option S1 replaces the Sankey).
- `[x]` **1.2 Delete Vite scaffold junk & brand app shell**: Delete `App.css`, `assets/{hero.png,react.svg,vite.svg}`, `public/{icons.svg,favicon.svg}`; add Relayn favicon, `<title>Relayn — Career Pipeline</title>`, `theme-color`, `color-scheme`, and font setup in `index.html` & `index.css`.
- `[x]` **1.3 Define CSS tokens & `@media (prefers-reduced-motion: reduce)`** (`index.css`): Establish semantic surface, ink (AA `>=4.5:1`), border, primary, and stage/status variables for **Direction A ("Editorial Crisp")**.
- `[x]` **1.4 Create shared UI primitives (`src/components/ui/*`)**: `Button`, `Badge`, `Card`, `Alert`, `EmptyState`, `Skeleton`, `ConfirmDialog`, `Input`, `Select`, `DataTable` with `focus-visible:ring-*`, `min-h-[44px]`/`24px+` spacing, `tabular-nums`, and proper `aria-hidden` icons.
- `[x]` **1.5 Harden API & Formatting utilities (`src/lib/*`)**: Typed `ApiError` (`status`, `422` detail parser, `429` `Retry-After`), central `401` session reset, `query-keys.ts`, `format.ts` (`Intl.DateTimeFormat` + owner timezone, `Intl.NumberFormat`), URL scheme validator (`^https?://`).
- `[x]` **1.6 Route code-splitting & Error Boundaries (`App.tsx`)**: `React.lazy` + `Suspense` to break up the `727.36 kB` bundle, plus route-level `ErrorBoundary`.

#### Phase 2: App Shell, Navigation & Auth (P0/P1/P2)
- `[x]` **2.1 Rebuild responsive `AppLayout` (`app-layout.tsx`)**: Replace `h-screen overflow-hidden` with `min-h-screen` + mobile slide-over drawer; add skip link; fix `<NavLink to="/" end>`; remove static `<h1>` and move `<h1>` per route.
- `[x]` **2.2 Live Ambient Sync & Review Indicators (`app-layout.tsx`)**: Replace hardcoded pulsing `"Sync Idle"` and `"Single Mailbox"` with real `/api/sync/status` + `/api/settings` state (Demo vs Live Gmail address, Syncing/Error/Idle) + live pending Review count badge.
- `[x]` **2.3 Rebuild `LoginPage` (`login-page.tsx`) & `AuthContext`**: Remove `icon-tile-stack`, add `<h1>`, AA contrast, show/hide password toggle, inline validation, `role="alert"`, `"Keep me signed in"` option (`24h` vs `30d`), `queryClient.clear()` + SPA navigate on logout.

#### Phase 3: Dashboard & Honest Pipeline Analytics (P0/P1)
- `[x]` **3.1 Reframe `DashboardPage` around Daily Career Action**: Move `SyncControlPanel` job metrics to Settings and keep a compact top sync bar (`Last synced · Sync now` + error surface + invalidation of `['opportunities']` & `['review-proposals']`). Add **Daily Briefing / Today's Priority Actions** (today's interviews, overdue follow-ups, pending reviews) and First-Run Onboarding empty state.
- `[x]` **3.2 Replace/Rebuild `TrueSankeyDiagram` & `PipelineAnalyticsDashboard` (Option S1 + S2)**: Delete fake `Math.max` / multiplier logic (`true-sankey-diagram.tsx:60-122`); fix `interviewRate` (`include offer`) and add `withdrawn`; build honest Cumulative Stage Progression Funnel + Source Conversion + clickable Stale/Ghosted Watchlist + responsive flow-conserving `PipelineSankeyDiagram` (`d3-sankey`, event-backed DAG, click-to-filter & flow table) backed by `GET /api/career/analytics/funnel` with accessible keyboard/table support.

#### Phase 4: Opportunities, Detail & Contacts (P0/P1)
- `[x]` **4.1 Deep-linked `OpportunitiesPage` (`opportunity-list.tsx`)**: Route `/opportunities/:id` + URL search params (`?type=`, `?status=`, `?q=`); separate/tab **Applications** vs **Opportunities & Leads**; add search, sort, Table/Card view toggle; convert `<div onClick>` to accessible `<Link>`; remove `'company.com'` fallback.
- `[x]` **4.2 Upgrade `OpportunityDetailView` (`opportunity-detail.tsx`)**: Add `isError` recovery; render `scheduled_at` + timezone + `is_time_uncertain`; add `Dismiss` task action; display `notes`, `company_domain`, `linkedin_url`, and source email evidence + **"Open in Gmail"** link; add manual status/notes editing (`PATCH /api/career/opportunities/{id}`); fix `meeting_url` XSS guard (`^https?://` + `rel="noopener noreferrer"`).
- `[x]` **4.3 Implement `ContactsPage`**: Wire to `GET /api/career/contacts` with search, company grouping, role tags, and links to related opportunities.

#### Phase 5: Human Review, Follow-Ups & Settings (P0/P1/P3)
- `[x]` **5.1 Rebuild `FollowUpsPage` (`follow-ups-page.tsx`)**: Eliminate `1+N` waterfall via flat `/api/career/follow-ups` endpoint; group by `Overdue` / `Due Soon` / `Completed & Dismissed`; add `Complete` + `Dismiss` + opportunity links + encouraging empty state.
- `[x]` **5.2 Upgrade `ReviewQueuePage` (`review-queue-page.tsx`)**: Display source email excerpt/subject + `"Open in Gmail"` link + current vs proposed diff + inline field editing + `Pending`/`Resolved` filter + pending/error handling on mutations.
- `[x]` **5.3 Harden `SettingsPage` (`settings-page.tsx`)**: Parse `?connected=true` / `?error=...` OAuth callback banners; fix Vite/OAuth redirect host alignment (`localhost:3000`); add editable timezone & sync/lookback/follow-up preferences (`PATCH /api/settings`); expose real AI provider/model & worker health (remove hardcoded `v2.66.0` / `gemini-3.5-flash-lite`); add Disconnect confirmation & typed `"PURGE"` safeguard.

---

*Next Step: Pick your options in **Part A** and check off items in **Part B** (or tell us "go with recommended defaults: Rebuild + Direction A + Option S1 + Full Backend/Frontend"), and we can turn this into the clean implementation right away.*
