# Plan: daily check with Claude

**Status:** draft for discussion. Nothing here is built yet.
**Updated:** 24 December 2026
**Based on:** `feat/daily-command-center` (PR #1). Merge that first.

**To pick up the discussion:** start with [Open questions](#open-questions). Each one has a suggested answer, so "agree with all except 3" is enough. Then record the result in the [Decision log](#decision-log).

This repository is public. Do not put real companies, contacts, interview dates or email text in this file, in tests or in commits. The examples below are invented.

## Goal

Once a day, without being asked, Relayn should answer:

1. What changed since the last check?
2. Where does every application stand now?
3. What should I do today, hour by hour, including what to study?

Claude does the reading and planning, using the owner's own Claude plan. Relayn stores the data, enforces the rules and shows the result.

**Not part of this plan:** sending email, applying to jobs automatically, or running when the laptop is off.

## How it works

```
Claude desktop app (local scheduled task, on the laptop)
        |
        |  a small, fixed set of Relayn tools (local MCP server)
        v
Relayn services: sync, matching, status rules, follow-up rules
        |
        v
PostgreSQL  -->  Today page
```

| Part | Responsible for |
|---|---|
| Relayn | Fetching Gmail and Calendar, remembering what was read, duplicates, stages, follow-up dates, all counts |
| Claude | Understanding emails, summarizing changes, choosing priorities, planning the day, choosing study topics |
| Owner | Approving uncertain changes, marking work as done, rating study sessions |

**Rule of thumb:** if code can work it out reliably, code does it. Claude never counts, and never decides by itself what "yesterday" means.

## One daily run

1. **Start.** Claude calls `start_check`. Relayn syncs Gmail and Calendar, records the run, and returns the time of the last completed check, the current time and the number of unread emails.
2. **Read.** Claude fetches unread emails in batches of 20, oldest first, and saves a structured result for each. An email counts as read only once its result is saved.
3. **Summarize.** `get_changes` returns everything recorded since the last completed check. Claude writes a short summary from it.
4. **Plan.** `get_planning_context` returns interviews, deadlines, follow-ups, goals, study topics and free time. Claude saves a plan, which Relayn validates.
5. **Finish.** `finish_check` closes the run. Only now does "last check" move forward.

**If it stops halfway:** saved emails stay saved, the run stays marked as unfinished, and the next run continues with the rest. The Today page shows the time of the last completed check, so a missed day is visible.

**If it runs late:** the planning context contains only the time left today. Late in the evening, Claude plans tomorrow instead.

**If the laptop was off for days:** the next run covers everything since the last completed check, grouped by day.

## Tools for Claude

The server offers these tools and nothing else. There is no tool to run SQL, delete records, change settings or send messages.

| Tool | Purpose |
|---|---|
| `start_check` | Sync, open a run, return the starting point |
| `get_unread_emails` | Next batch, with earlier messages of the thread and likely matching opportunities |
| `save_email_result` | Save one result, checked against `EmailExtractionResult` |
| `get_changes` | Events since the last completed check, with counts |
| `get_opportunity` | Full history of one opportunity, when more context is needed |
| `get_planning_context` | Everything needed to plan the day |
| `save_summary` | Text for "Since the last check" |
| `save_day_plan` | Plan blocks for a day |
| `propose_correction` | Suggest a fix to an existing record; goes to the Review Queue |
| `finish_check` | Close the run |

**Why a local MCP server and not shell commands:** a scheduled run has nobody there to approve commands. With a fixed set of tools, the task can be allowed to use only these, and shell and file access can be switched off.

## Reading emails

`CareerPipelineService.process_email_message` currently does two jobs: it asks the AI, then applies the answer. Split it:

- `apply_extraction(email_id, result, source)` holds everything after the AI call: company and opportunity matching, stages, contacts, interview rounds and tasks.
- The Gemini path and `save_email_result` both call it, so the same rules apply to both.

Details that need care:

- **New mode `AI_PROVIDER=claude`.** Today, any value other than `gemini` silently uses the rule-based reader. The new mode must be explicit. In it, the worker leaves `process_email` jobs alone, the same way it does during a Gemini pause.
- **No double processing.** Lock the email row and check `is_processed` again before applying a result. The current code checks only before the AI call.
- **Queue.** Saving a result also completes the email's `process_email` job.
- **Bulk mail.** Job alerts and newsletters are still filed by rule, and never reach Claude.
- **Evidence.** `evidence_quote` must appear in the email. If it doesn't, the result is rejected and Claude has to try again.
- **Risky changes.** Today, a low-confidence result is applied and also sent to review. For `rejected`, `withdrawn` and `offer`, hold the change until the owner approves it.
- **Corrections without an email.** `ReviewProposal.email_message_id` is required today. It must become optional for `propose_correction`.

## Day plan

Each block has a start, an end, a type, a title, a one-line reason, and an optional link to an opportunity, a to-do item or a study topic.

Types: interview, preparation, reply, follow-up, applications, assignment, study, break.

Priorities, in this order:

1. Interviews and deadlines today, with preparation time before them
2. People waiting for a reply
3. Preparation for interviews in the next three days
4. Follow-ups that are due
5. Study: one LLD topic and one HLD (system design) topic
6. New applications and outreach, towards the weekly goal

Relayn rejects a plan that overlaps an interview, leaves the owner's working hours, links to something that doesn't exist, or has more hours than the day has left.

A plan block uses the key of its to-do item (for example `task:<id>`), so finishing one finishes the other. A later run never changes blocks that are done or that the owner edited.

**Example, normal day**

| Time | Block | Reason |
|---|---|---|
| 9:30 | Reply to the recruiter at Northlight | Asked for your availability yesterday |
| 10:00 | LLD: parking lot | Not practised yet |
| 11:30 | 3 follow-ups | Due today, drafts are ready |
| 12:00 | 5 cold emails | 12 of 25 this week |
| 15:00 | HLD: rate limiter | Rated 2 of 5 last time |
| 16:30 | Notes on what was hard | Used to choose tomorrow's topics |

**Example, interview day**

| Time | Block | Reason |
|---|---|---|
| 10:00 | Prepare for Fernway, round 2 | System design at 14:30; caching was weak last time |
| 13:30 | Break | One hour before the interview |
| 14:30 | Interview: Fernway | From the calendar |
| 16:00 | Write interview notes, send a thank-you | While it is fresh |

No study blocks or cold emails on the second day: the plan follows the day instead of a fixed template.

## Study tracker

- **Topic:** track (LLD, HLD, AI/ML, DSA, résumé, behavioural), title, status, confidence from 1 to 5, last studied, notes.
- **Session:** topic, day, minutes, confidence afterwards, what was hard.

Relayn makes a shortlist for each track: topics for an upcoming interview first, then low confidence, then not started, then longest ago. Claude picks from the shortlist and gives the reason. Interview notes marked "went badly" lower the confidence of the related topics, after the owner agrees.

Topics are entered in the app or imported from a Markdown checklist, so an existing list from Notion can be pasted in. Personal topic lists stay in the database.

## What changes on screen

- **Today:** a "Since the last check" card at the top, and the day plan as a timeline with Done, Skip and Move. The current to-do list, schedule and recap stay.
- **Study:** a new page with topics by track, and a quick way to log a session.
- **Review Queue:** also shows corrections suggested by Claude, with the old and new values.
- **Settings:** working hours, study tracks, and the time and result of the last checks.

## Data model

New tables, each with a migration and included in Purge:

| Table | Main fields |
|---|---|
| `daily_checks` | started, finished, status, covers from, emails read, emails left, summary |
| `day_plan_blocks` | day, start, end, type, title, reason, linked record, status, edited by owner |
| `study_topics` | track, title, status, confidence, last studied, notes |
| `study_sessions` | topic, day, minutes, confidence, what was hard |

Changed: `review_proposals.email_message_id` becomes optional. Events record whether rules, Gemini, Claude or the owner created them. Rows tied to the mailbox carry the current `generation`.

## Safety and privacy

- **Emails are untrusted.** Anyone can write "ignore your instructions" in an email. Email text is passed as data, the instructions say so, and the tools can't send, delete or change settings. The worst case is a wrong record, which the owner can see and undo.
- **What leaves the laptop:** the content of career emails is sent to Anthropic, as it is sent to Google in Gemini mode. Bulk mail is not. The README must say this.
- **Undo:** everything saved by a run is linked to that run, so one bad run can be found and reversed.
- **Backup:** back up the database before the first run and before each migration.

## Limits to expect

- A local scheduled task runs only while the Claude desktop app is open and the laptop is awake. Closing the lid counts as asleep.
- After missed runs, the app starts one catch-up run, for misses in the last seven days. It can start at any time of day, which is why late runs are handled above.
- Runs count towards the owner's Claude plan limits. To save usage: remove quoted replies, limit the body length, and cap a run at 100 emails.
- Relayn must not offer Claude sign-in or use one person's plan for others. Anyone who wants this mode sets up the task in their own Claude app, with their own account. Gemini mode stays for everyone else.

Sources, checked on 24 December 2026: [scheduled tasks](https://code.claude.com/docs/en/desktop-scheduled-tasks), [permissions](https://code.claude.com/docs/en/permissions), [authentication rules](https://code.claude.com/docs/en/legal-and-compliance).

## Build steps

Each step is useful by itself and can be its own PR.

### Step 0: check the risky assumptions
- [ ] Merge PR #1, and import the real inbox once
- [ ] On Windows, confirm that a scheduled task can start a local MCP server and use its tools without prompts
- [ ] Confirm that shell and file tools can be blocked for this task only
- [ ] Have Claude and Gemini read the same 50 real emails, compare them by hand, and measure plan usage. Keep the results out of Git.

**Go on if** Claude is clearly better on company, role and stage, and a normal day uses an acceptable part of the plan. Otherwise keep Gemini for reading, and use Claude only for the summary and the plan.

### Step 1: reading emails
- [ ] Split `apply_extraction` out of the pipeline, with no change in behaviour
- [ ] Add `AI_PROVIDER=claude`, `daily_checks` and the reading tools
- [ ] Hold risky changes for review

**Done when** a run that is stopped halfway and started again reads each email exactly once.

### Step 2: summary and day plan
- [ ] Add change summary, planning context, plan validation and the Today page parts

**Done when** interview days, late runs and days without new email all give a sensible plan.

### Step 3: study tracker
- [ ] Add topics, sessions, Markdown import, the shortlist and the Study page

**Done when** the plan picks different topics as confidence changes.

### Step 4: setup and sharing
- [ ] Provide the task instructions, the permission settings and a setup guide
- [ ] Add demo data for the new screens
- [ ] Run it for a week, and note every wrong record and every plan that was ignored

### Tests
Tests don't call Claude. They call the tools directly and cover: stopped and repeated runs, the worker and a check running together, invented evidence quotes, emails that contain instructions, impossible plans, daylight saving and timezones, and Purge.

## Open questions

1. **How often?** Suggested: a full run at 8:30, and a short run at 14:00 that reads new email and adjusts the rest of the day.
2. **First import?** Suggested: Gemini once, because it is hundreds of emails. Claude reads everything after that.
3. **Are LLD, HLD and system design two topics a day or three?** Suggested: two, with HLD and system design as one track.
4. **Working hours and days off?** Suggested: 9:30 to 18:30, a lighter Saturday, and Sunday off unless there is an interview.
5. **How much may Claude change by itself?** Suggested: it saves normal updates directly. Rejections, withdrawals, offers and fixes to old records need approval.
6. **How strict is the plan?** Suggested: times of day for interviews and preparation, and only an order for everything else.
7. **Should Claude also write follow-up drafts during the run?** Suggested: not at first. The current templates work without using the plan.
8. **Should the study list stay in Notion?** Suggested: import it once, then keep it in Relayn so progress is in one place.

## Decision log

| Date | Decision | Reason |
|---|---|---|
| 24 Dec 2026 | Claude works through a daily scheduled task on the laptop | Fits one check a day, and uses the owner's Claude plan |
| 24 Dec 2026 | Relayn, not Claude, remembers which emails were read | A stopped run loses nothing |
| 24 Dec 2026 | Claude never writes to the database directly | Keeps the duplicate and stage rules in force |
| 24 Dec 2026 | Gemini mode stays | Others can use Relayn without a Claude plan |
