"""
The daily brief: what happened on a day, and what to do now.

Everything here is computed from stored records on request. Only the owner's decisions about items
(done, dismissed, snoozed) are saved, in `brief_action_states`.
"""

import datetime
import re
import uuid
from collections import Counter
from dataclasses import dataclass, field

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.google_oauth import CALENDAR_READONLY_SCOPE
from app.core.config import settings
from app.core.clock import as_utc, day_bounds, resolve_owner_timezone
from app.models.auth import InstallationState
from app.models.career import FollowUpTask, Milestone, Opportunity, OpportunityEvent, ReviewProposal
from app.models.jobs import Job
from app.models.mailbox import EmailMessage, MailboxAccount
from app.models.planner import BriefActionState, CalendarEvent
from app.services.ai_pause import get_pause
from app.services.channels import ChannelStats, channel_insights, load_channel_stats
from app.services.drafts import gmail_thread_url
from app.services.matching import INACTIVE_STAGES, TERMINAL_STAGES
from app.services.nudges import Nudge, format_day, load_nudges

WARM_NUDGES_PER_DAY = 8
COLD_NUDGES_PER_DAY = 5
DEADLINE_HORIZON_DAYS = 3
TASK_HORIZON_DAYS = 1
OLD_TASK_DAYS = 21
LOG_WINDOW_DAYS = 7
MEETING_LENGTH = datetime.timedelta(minutes=45)
STALE_SYNC = datetime.timedelta(hours=2)
STALE_CLAUDE_CHECK = datetime.timedelta(hours=36)

RECAP_GROUPS: tuple[tuple[str, str, frozenset[str]], ...] = (
    ("offers", "Offers", frozenset({"offer_received", "offer_accepted"})),
    (
        "progress",
        "Moved forward",
        frozenset({"screening_invitation", "screening_scheduled", "technical_assessment_assigned", "interview_scheduled"}),
    ),
    ("replies", "Replies and updates", frozenset({"recruiter_outreach", "general_update", "contact_logged_in"})),
    ("applications", "Applications sent", frozenset({"application_submitted"})),
    ("outreach", "Cold emails sent", frozenset({"candidate_outreach_sent"})),
    (
        "sent",
        "Replies and follow-ups you sent",
        frozenset({"candidate_reply_sent", "follow_up_sent", "contact_logged_out", "technical_assessment_submitted"}),
    ),
    ("rejections", "Rejections", frozenset({"rejection_received", "position_closed", "offer_declined"})),
)
# Interviews held are taken from the schedule, so emails about them are not listed a second time
REPLY_LIKE_TASK = re.compile(r"\b(reply|respond|follow[ -]?up|availability|get back|answer)\b", re.IGNORECASE)
_LEGACY_OUTREACH_TASK = "Follow up on outreach to "


@dataclass
class RecapItem:
    opportunity_id: uuid.UUID | None
    company_name: str
    role_title: str
    summary: str
    at: datetime.datetime
    thread_url: str | None = None


@dataclass
class RecapGroup:
    key: str
    label: str
    items: list[RecapItem] = field(default_factory=list)


@dataclass
class Recap:
    day: datetime.date
    groups: list[RecapGroup]
    emails_read: int
    is_empty: bool


@dataclass
class ScheduleItem:
    id: str
    title: str
    starts_at: datetime.datetime | None
    day: datetime.date
    kind: str  # interview, deadline
    is_past: bool
    opportunity_id: uuid.UUID | None = None
    milestone_id: uuid.UUID | None = None
    calendar_event_id: uuid.UUID | None = None
    company_name: str | None = None
    role_title: str | None = None
    round_category: str | None = None
    meeting_url: str | None = None
    prep_notes: str | None = None


@dataclass
class ActionItem:
    key: str
    kind: str  # interview, log, deadline, reply, thank_you, follow_up, task, link, review, goal
    title: str
    reason: str
    priority: int
    due_on: datetime.date | None = None
    opportunity_id: uuid.UUID | None = None
    milestone_id: uuid.UUID | None = None
    calendar_event_id: uuid.UUID | None = None
    company_name: str | None = None
    role_title: str | None = None
    starts_at: datetime.datetime | None = None
    meeting_url: str | None = None
    thread_url: str | None = None
    contact_name: str | None = None


@dataclass
class DoneItem:
    key: str
    title: str
    status: str
    at: datetime.datetime


@dataclass
class WeekStat:
    key: str
    label: str
    count: int
    previous: int
    goal: int | None = None


@dataclass
class Freshness:
    last_synced_at: datetime.datetime | None
    calendar_state: str  # connected, not_connected, error, demo
    waiting_emails: int
    failed_jobs: int
    warnings: list[str]
    ai_paused_until: datetime.datetime | None = None
    ai_pause_is_daily: bool = False


@dataclass
class Brief:
    day: datetime.date
    timezone: str
    generated_at: datetime.datetime
    headline: str
    recap: Recap
    schedule: list[ScheduleItem]
    actions: list[ActionItem]
    done_today: list[DoneItem]
    nudges_now: int
    nudges_later: int
    week: list[WeekStat]
    insights: list[str]
    channels: list[ChannelStats]
    freshness: Freshness


def nudge_key(nudge: Nudge) -> str:
    """The key changes with every new message, so dismissing one reminder never hides the next."""
    stamp = nudge.last_contact_at or nudge.interview_at
    return f"nudge:{nudge.opportunity_id}:{nudge.kind}:{as_utc(stamp).date().isoformat() if stamp else 'none'}"


def nudge_title(nudge: Nudge) -> str:
    who = nudge.contact.name if nudge.contact else nudge.company_name
    at_company = f" at {nudge.company_name}" if nudge.contact and nudge.company_name not in who else ""
    verb = {"reply": "Reply to", "thank_you": "Thank"}.get(nudge.kind, "Follow up with")
    return f"{verb} {who}{at_company}"


async def build_recap(session: AsyncSession, day: datetime.date, tz: datetime.tzinfo) -> Recap:
    """List what happened on one calendar day in the owner's timezone."""
    start, end = day_bounds(day, tz)
    account = (await session.execute(select(MailboxAccount.email_address).limit(1))).scalar_one_or_none()
    rows = (
        await session.execute(
            select(OpportunityEvent, EmailMessage.gmail_thread_id)
            .outerjoin(EmailMessage, EmailMessage.id == OpportunityEvent.email_message_id)
            .options(selectinload(OpportunityEvent.opportunity).selectinload(Opportunity.company))
            .where(OpportunityEvent.occurred_at >= start, OpportunityEvent.occurred_at < end)
            .order_by(OpportunityEvent.occurred_at.asc())
        )
    ).all()

    groups = {key: RecapGroup(key, label) for key, label, _ in RECAP_GROUPS}
    for event, thread_id in rows:
        key = next((k for k, _, types in RECAP_GROUPS if event.event_type in types), None)
        if key is None:
            continue
        groups[key].items.append(
            RecapItem(
                opportunity_id=event.opportunity_id,
                company_name=event.opportunity.company.name,
                role_title=event.opportunity.role_title,
                summary=event.summary,
                at=event.occurred_at,
                thread_url=gmail_thread_url(thread_id, account),
            )
        )

    held = RecapGroup("interviews", "Interviews held")
    milestones = (
        await session.execute(
            select(Milestone)
            .options(selectinload(Milestone.opportunity).selectinload(Opportunity.company))
            .where(
                Milestone.milestone_type == "interview",
                Milestone.scheduled_at >= start,
                Milestone.scheduled_at < min(end, datetime.datetime.now(datetime.timezone.utc)),
                Milestone.status.in_(("pending", "completed")),
                or_(Milestone.outcome.is_(None), Milestone.outcome != "did_not_happen"),
            )
            .order_by(Milestone.scheduled_at.asc())
        )
    ).scalars().all()
    for m in milestones:
        held.items.append(
            RecapItem(m.opportunity_id, m.opportunity.company.name, m.opportunity.role_title, m.title, m.scheduled_at)
        )

    emails_read = (
        await session.execute(
            select(func.count(EmailMessage.id)).where(EmailMessage.sent_at >= start, EmailMessage.sent_at < end)
        )
    ).scalar() or 0
    ordered = [groups["offers"], held, *(groups[k] for k, _, _ in RECAP_GROUPS if k != "offers")]
    filled = [g for g in ordered if g.items]
    return Recap(day=day, groups=filled, emails_read=emails_read, is_empty=not filled)


async def build_schedule(
    session: AsyncSession, now: datetime.datetime, tz: datetime.tzinfo, days: int = 14
) -> list[ScheduleItem]:
    """Interviews, deadlines and career events from today on."""
    today = now.astimezone(tz).date()
    start, _ = day_bounds(today, tz)
    _, end = day_bounds(today + datetime.timedelta(days=days), tz)
    milestones = (
        await session.execute(
            select(Milestone)
            .join(Opportunity)
            .options(selectinload(Milestone.opportunity).selectinload(Opportunity.company))
            .where(
                Milestone.status.in_(("pending", "completed")),
                Opportunity.status.notin_(TERMINAL_STAGES),
                or_(
                    Milestone.scheduled_at.between(start, end),
                    Milestone.scheduled_date.between(today, today + datetime.timedelta(days=days)),
                ),
            )
        )
    ).scalars().all()
    items = [
        ScheduleItem(
            id=f"milestone:{m.id}",
            title=m.title,
            starts_at=m.scheduled_at,
            day=as_utc(m.scheduled_at).astimezone(tz).date() if m.scheduled_at else m.scheduled_date,
            kind="interview" if m.milestone_type == "interview" else "deadline",
            is_past=m.status == "completed"
            or bool(m.scheduled_at and as_utc(m.scheduled_at) + MEETING_LENGTH < now),
            opportunity_id=m.opportunity_id,
            milestone_id=m.id,
            company_name=m.opportunity.company.name,
            role_title=m.opportunity.role_title,
            round_category=m.round_category,
            meeting_url=m.meeting_url,
            prep_notes=m.prep_notes,
        )
        for m in milestones
    ]
    unlinked = (
        await session.execute(
            select(CalendarEvent).where(
                CalendarEvent.opportunity_id.is_(None),
                CalendarEvent.status != "cancelled",
                or_(CalendarEvent.response_status.is_(None), CalendarEvent.response_status != "declined"),
                CalendarEvent.starts_at.between(start, end),
            )
        )
    ).scalars().all()
    items += [
        ScheduleItem(
            id=f"event:{e.id}",
            title=e.title,
            starts_at=None if e.is_all_day else e.starts_at,
            day=as_utc(e.starts_at).astimezone(tz).date(),
            kind="interview",
            is_past=as_utc(e.ends_at) < now,
            calendar_event_id=e.id,
            meeting_url=e.meeting_url,
        )
        for e in unlinked
    ]
    latest = datetime.datetime.max.replace(tzinfo=datetime.timezone.utc)
    items.sort(key=lambda i: (i.day, as_utc(i.starts_at) if i.starts_at else latest, i.title))
    return items


def _is_open(key: str, decisions: dict[str, BriefActionState], today: datetime.date) -> bool:
    """False while the owner's decision about an item stands."""
    decision = decisions.get(key)
    if decision is None:
        return True
    return decision.status == "snoozed" and decision.snoozed_until is not None and decision.snoozed_until <= today


def _nudge_actions(nudges: list[Nudge], account: str | None) -> list[ActionItem]:
    """Today's share of open follow-ups. A cap keeps a long list of cold emails from burying the rest."""
    ready = [n for n in nudges if n.state == "now"]
    chosen = [n for n in ready if not n.is_cold][:WARM_NUDGES_PER_DAY]
    chosen += [n for n in ready if n.is_cold][:COLD_NUDGES_PER_DAY]
    return [
        ActionItem(
            key=nudge_key(n),
            kind="follow_up" if n.kind == "last_follow_up" else n.kind,
            title=nudge_title(n),
            reason=n.reason,
            priority=n.priority,
            due_on=n.due_on,
            opportunity_id=n.opportunity_id,
            company_name=n.company_name,
            role_title=n.role_title,
            thread_url=gmail_thread_url(n.thread_id, account),
            contact_name=n.contact.name if n.contact else None,
        )
        for n in chosen
    ]


async def _milestone_actions(
    session: AsyncSession, now: datetime.datetime, today: datetime.date, tz: datetime.tzinfo
) -> list[ActionItem]:
    milestones = (
        await session.execute(
            select(Milestone)
            .join(Opportunity)
            .options(selectinload(Milestone.opportunity).selectinload(Opportunity.company))
            .where(Milestone.status == "pending", Opportunity.status.notin_(INACTIVE_STAGES))
        )
    ).scalars().all()
    actions: list[ActionItem] = []
    for m in milestones:
        day = as_utc(m.scheduled_at).astimezone(tz).date() if m.scheduled_at else m.scheduled_date
        if day is None:
            continue
        company, role = m.opportunity.company.name, m.opportunity.role_title
        common = {
            "due_on": day,
            "opportunity_id": m.opportunity_id,
            "milestone_id": m.id,
            "company_name": company,
            "role_title": role,
            "starts_at": m.scheduled_at,
            "meeting_url": m.meeting_url,
        }
        away = (day - today).days
        if m.milestone_type == "interview":
            finished = bool(m.scheduled_at and as_utc(m.scheduled_at) + MEETING_LENGTH < now) or away < 0
            if finished and -LOG_WINDOW_DAYS <= away:
                actions.append(
                    ActionItem(
                        key=f"log:{m.id}",
                        kind="log",
                        title=f"How did it go at {company}?",
                        reason=f"{m.title}. Write down the questions while you remember them.",
                        priority=75 if away >= -1 else 35,
                        **common,
                    )
                )
            elif not finished and away in (0, 1):
                when = "today" if away == 0 else "tomorrow"
                actions.append(
                    ActionItem(
                        key=f"interview:{m.id}:{today.isoformat()}",
                        kind="interview",
                        title=f"{'Attend' if away == 0 else 'Prepare for'} {company} {when}",
                        reason=m.prep_notes or m.title,
                        priority=100 if away == 0 else 85,
                        **common,
                    )
                )
        elif -LOG_WINDOW_DAYS <= away <= DEADLINE_HORIZON_DAYS:
            when = (
                "due today" if away == 0 else "due tomorrow" if away == 1
                else f"was due {format_day(day)}" if away < 0 else f"due {format_day(day)}"
            )
            actions.append(
                ActionItem(
                    key=f"deadline:{m.id}",
                    kind="deadline",
                    title=f"{m.title}: {when}",
                    reason="Finish and submit it before any new application."
                    if away >= 0
                    else "Submit it, or ask the company for a new date.",
                    priority=98 if away == 0 else 90 if away == 1 else 72 if away < 0 else 65,
                    **common,
                )
            )
    return actions


async def _task_actions(
    session: AsyncSession, today: datetime.date, nudged: set[uuid.UUID]
) -> tuple[list[ActionItem], int]:
    tasks = (
        await session.execute(
            select(FollowUpTask)
            .join(Opportunity)
            .options(selectinload(FollowUpTask.opportunity).selectinload(Opportunity.company))
            .where(
                FollowUpTask.status == "pending",
                FollowUpTask.due_date <= today + datetime.timedelta(days=TASK_HORIZON_DAYS),
                Opportunity.status.notin_(INACTIVE_STAGES),
            )
            .order_by(FollowUpTask.due_date.desc())
        )
    ).scalars().all()
    actions: list[ActionItem] = []
    old = 0
    for task in tasks:
        if task.title.startswith(_LEGACY_OUTREACH_TASK):
            continue  # Replaced by the follow-up engine
        if task.opportunity_id in nudged and REPLY_LIKE_TASK.search(task.title):
            continue  # The follow-up item already covers it
        if (today - task.due_date).days > OLD_TASK_DAYS:
            old += 1
            continue
        late = (today - task.due_date).days
        actions.append(
            ActionItem(
                key=f"task:{task.id}",
                kind="task",
                title=task.title,
                reason=task.description or f"From your email with {task.opportunity.company.name}.",
                priority=55 if late <= 0 else 50 if late <= 7 else 25,
                due_on=task.due_date,
                opportunity_id=task.opportunity_id,
                company_name=task.opportunity.company.name,
                role_title=task.opportunity.role_title,
            )
        )
    return actions, old


async def _week_stats(
    session: AsyncSession, today: datetime.date, tz: datetime.tzinfo, state: InstallationState | None
) -> list[WeekStat]:
    monday = today - datetime.timedelta(days=today.weekday())
    this_start, _ = day_bounds(monday, tz)
    last_start, _ = day_bounds(monday - datetime.timedelta(days=7), tz)
    _, now_end = day_bounds(today, tz)
    # Compare with the same part of last week, so Monday is not measured against a full week
    last_end = now_end - datetime.timedelta(days=7)
    rows = (
        await session.execute(
            select(OpportunityEvent.event_type, OpportunityEvent.occurred_at).where(
                OpportunityEvent.occurred_at >= last_start, OpportunityEvent.occurred_at < now_end
            )
        )
    ).all()
    current: Counter[str] = Counter()
    previous: Counter[str] = Counter()
    for event_type, occurred_at in rows:
        if occurred_at >= this_start:
            current[event_type] += 1
        elif occurred_at < last_end:
            previous[event_type] += 1

    def total(counter: Counter[str], *types: str) -> int:
        return sum(counter[t] for t in types)

    async def interviews(start: datetime.datetime, end: datetime.datetime) -> int:
        return (
            await session.execute(
                select(func.count(Milestone.id)).where(
                    Milestone.milestone_type == "interview",
                    Milestone.scheduled_at >= start,
                    Milestone.scheduled_at < end,
                    Milestone.status.in_(("pending", "completed")),
                    or_(Milestone.outcome.is_(None), Milestone.outcome != "did_not_happen"),
                )
            )
        ).scalar() or 0

    replies = ("recruiter_outreach", "screening_invitation", "technical_assessment_assigned", "general_update")
    return [
        WeekStat(
            "outreach",
            "Cold emails",
            total(current, "candidate_outreach_sent"),
            total(previous, "candidate_outreach_sent"),
            state.weekly_outreach_goal if state else None,
        ),
        WeekStat(
            "applications",
            "Applications",
            total(current, "application_submitted"),
            total(previous, "application_submitted"),
            state.weekly_application_goal if state else None,
        ),
        WeekStat("replies", "Replies", total(current, *replies), total(previous, *replies)),
        WeekStat(
            "interviews", "Interviews", await interviews(this_start, now_end), await interviews(last_start, last_end)
        ),
    ]


async def _freshness(session: AsyncSession, now: datetime.datetime) -> Freshness:
    mailbox = (await session.execute(select(MailboxAccount).limit(1))).scalar_one_or_none()
    waiting = (
        await session.execute(select(func.count(EmailMessage.id)).where(EmailMessage.is_processed.is_(False)))
    ).scalar() or 0
    failed = (await session.execute(select(func.count(Job.id)).where(Job.status == "failed"))).scalar() or 0
    warnings: list[str] = []
    calendar_state = "not_connected"
    claude_reads = settings.MAIL_READER == "claude"
    if claude_reads:
        waiting = 0  # Mail left over from Relayn's own import is not waiting for anyone
        if mailbox is None or mailbox.last_synced_at is None:
            warnings.append("Claude has not finished reading your job mail yet, so this list may be incomplete.")
        elif now - as_utc(mailbox.last_synced_at) > STALE_CLAUDE_CHECK:
            warnings.append("Claude last checked your job mail over a day ago. Ask it to check again.")
    if mailbox and mailbox.encrypted_credentials:
        if claude_reads:
            pass
        elif mailbox.sync_status == "error":
            warnings.append(f"Gmail sync is failing: {mailbox.sync_error or 'unknown error'}")
        elif mailbox.last_synced_at is None:
            warnings.append("Your first Gmail import has not finished yet, so this list may be incomplete.")
        elif now - as_utc(mailbox.last_synced_at) > STALE_SYNC:
            warnings.append("Gmail has not been checked for over 2 hours. Is the background worker running?")
        if CALENDAR_READONLY_SCOPE in (mailbox.scopes or []):
            calendar_state = "error" if mailbox.calendar_error else "connected"
            if mailbox.calendar_error:
                warnings.append(f"Calendar sync is failing: {mailbox.calendar_error}")
    elif mailbox:
        calendar_state = "demo"
    pause = await get_pause(session, now)
    if waiting and not pause:
        warnings.append(f"{waiting} email{'s are' if waiting != 1 else ' is'} still waiting to be read by the AI.")
    if failed:
        warnings.append(f"{failed} background job{'s' if failed != 1 else ''} failed. You can retry them in Settings.")
    return Freshness(
        last_synced_at=mailbox.last_synced_at if mailbox else None,
        calendar_state=calendar_state,
        waiting_emails=waiting,
        failed_jobs=failed,
        warnings=warnings,
        ai_paused_until=pause[0] if pause else None,
        ai_pause_is_daily=pause[1] if pause else False,
    )


def _goal_action(stats: list[WeekStat], today: datetime.date) -> ActionItem | None:
    outreach = next((s for s in stats if s.key == "outreach"), None)
    if not outreach or not outreach.goal or today.weekday() > 4:
        return None
    missing = outreach.goal - outreach.count
    if missing <= 0:
        return None
    days_left = 5 - today.weekday()
    share = -(-missing // days_left)
    return ActionItem(
        key=f"goal:outreach:{today.isoformat()}",
        kind="goal",
        title=f"Send {share} cold email{'s' if share != 1 else ''}",
        reason=f"{outreach.count} of {outreach.goal} sent this week, with {days_left} working day{'s' if days_left != 1 else ''} left.",
        priority=42,
        due_on=today,
    )


def _headline(actions: list[ActionItem]) -> str:
    kinds = Counter(a.kind for a in actions)
    today_interviews = sum(1 for a in actions if a.kind == "interview" and a.title.startswith("Attend"))
    due = sum(1 for a in actions if a.kind == "deadline" and a.priority >= 98)

    def count(number: int, one: str, many: str) -> str:
        return f"{number} {one if number == 1 else many}"

    parts: list[str] = []
    if today_interviews:
        parts.append(count(today_interviews, "interview", "interviews") + " today")
    if due:
        parts.append(count(due, "deadline", "deadlines") + " today")
    if kinds["reply"]:
        parts.append(count(kinds["reply"], "person waiting for your reply", "people waiting for your reply"))
    follow_ups = kinds["follow_up"] + kinds["thank_you"]
    if follow_ups:
        parts.append(count(follow_ups, "follow-up", "follow-ups") + " to send")
    if not parts:
        return "Nothing urgent today." if not actions else "No interviews, deadlines or replies due today."
    text = parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]
    return text[0].upper() + text[1:] + "."


async def build_brief(session: AsyncSession, now: datetime.datetime | None = None) -> Brief:
    now = now or datetime.datetime.now(datetime.timezone.utc)
    tz = await resolve_owner_timezone(session)
    today = now.astimezone(tz).date()
    state = (await session.execute(select(InstallationState).limit(1))).scalar_one_or_none()
    account = (await session.execute(select(MailboxAccount.email_address).limit(1))).scalar_one_or_none()

    decisions = {s.key: s for s in (await session.execute(select(BriefActionState))).scalars().all()}
    nudges = await load_nudges(session, now, tz)
    # Decided items leave before the cap, so the next follow-ups move up. They still stand for their
    # opportunity: a task that asks for the same reply must not bring them back.
    decided = {
        n.opportunity_id for n in nudges if n.state == "now" and not _is_open(nudge_key(n), decisions, today)
    }
    actions = _nudge_actions([n for n in nudges if n.opportunity_id not in decided], account)
    nudged = {a.opportunity_id for a in actions if a.opportunity_id} | decided
    actions += await _milestone_actions(session, now, today, tz)
    task_actions, old_tasks = await _task_actions(session, today, nudged)
    actions += task_actions

    schedule = await build_schedule(session, now, tz)
    for item in schedule:
        if item.calendar_event_id and not item.is_past:
            actions.append(
                ActionItem(
                    key=f"link:{item.calendar_event_id}",
                    kind="link",
                    title=f"Which company is \"{item.title}\"?",
                    reason=f"This is on your calendar for {format_day(item.day)}, but no opportunity matches it.",
                    priority=58,
                    due_on=item.day,
                    calendar_event_id=item.calendar_event_id,
                    starts_at=item.starts_at,
                    meeting_url=item.meeting_url,
                )
            )

    reviews = (
        await session.execute(select(func.count(ReviewProposal.id)).where(ReviewProposal.status == "pending"))
    ).scalar() or 0
    if reviews:
        actions.append(
            ActionItem(
                key=f"review:{today.isoformat()}",
                kind="review",
                title=f"Check {reviews} unclear email{'s' if reviews != 1 else ''}",
                reason="The AI wasn't sure about the company, role or stage.",
                priority=20,
            )
        )

    week = await _week_stats(session, today, tz, state)
    goal = _goal_action(week, today)
    if goal:
        actions.append(goal)

    actions = [a for a in actions if _is_open(a.key, decisions, today)]
    actions.sort(key=lambda a: (-a.priority, a.due_on or today, a.title.lower()))

    day_start, day_end = day_bounds(today, tz)
    done_today = sorted(
        (
            DoneItem(s.key, s.title or s.key, s.status, s.updated_at)
            for s in decisions.values()
            if day_start <= as_utc(s.updated_at) < day_end
        ),
        key=lambda d: d.at,
        reverse=True,
    )

    recap = await build_recap(session, today - datetime.timedelta(days=1), tz)
    channels = await load_channel_stats(session)
    insights = channel_insights(channels)
    if old_tasks:
        insights.append(
            f"{old_tasks} task{'s are' if old_tasks != 1 else ' is'} more than {OLD_TASK_DAYS} days old. "
            "Clear them on the Follow-ups page."
        )
    return Brief(
        day=today,
        timezone=str(tz),
        generated_at=now,
        headline=_headline(actions),
        recap=recap,
        schedule=schedule,
        actions=actions,
        done_today=done_today,
        nudges_now=sum(1 for n in nudges if n.state == "now"),
        nudges_later=sum(1 for n in nudges if n.state == "later"),
        week=week,
        insights=insights,
        channels=channels,
        freshness=await _freshness(session, now),
    )


def render_markdown(brief: Brief, tz: datetime.tzinfo, private: bool = True) -> str:
    """
    Text version for Notion, chat or a terminal.

    With private=False, companies, people and roles are left out, so progress can be shared with others.
    """
    lines = [f"# Job search: {brief.day:%A}, {brief.day.day} {brief.day:%B %Y}", ""]
    if private:
        lines += [brief.headline, ""]
        lines += ["## To do", ""]
        if not brief.actions:
            lines.append("- Nothing open")
        for action in brief.actions:
            when = f" ({as_utc(action.starts_at).astimezone(tz):%H:%M})" if action.kind == "interview" and action.starts_at else ""
            lines.append(f"- [ ] **{action.title}**{when}: {action.reason}")
        lines.append("")
        upcoming = [i for i in brief.schedule if not i.is_past]
        if upcoming:
            lines += ["## Coming up", ""]
            for item in upcoming:
                time_label = f", {as_utc(item.starts_at).astimezone(tz):%H:%M}" if item.starts_at else ""
                company = f"{item.company_name}: " if item.company_name else ""
                lines.append(f"- {format_day(item.day)}{time_label}: {company}{item.title}")
            lines.append("")
    lines += ["## Yesterday", ""]
    if brief.recap.is_empty:
        lines.append("- No job-search activity")
    for group in brief.recap.groups:
        names = ", ".join(dict.fromkeys(i.company_name for i in group.items))
        lines.append(f"- {group.label}: {len(group.items)}" + (f" ({names})" if private else ""))
    lines += ["", "## This week", ""]
    for stat in brief.week:
        goal = f" of {stat.goal}" if stat.goal else ""
        lines.append(f"- {stat.label}: {stat.count}{goal} (same point last week: {stat.previous})")
    if brief.insights and private:
        lines += ["", "## Worth knowing", ""] + [f"- {text}" for text in brief.insights]
    return "\n".join(lines).strip() + "\n"
