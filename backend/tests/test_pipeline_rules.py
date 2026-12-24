"""End-to-end rules of the pipeline, with a scripted extractor in place of the AI."""

import datetime

import pytest
from sqlalchemy import func, select

from app.db.session import async_session_factory
from app.models.career import Milestone, Opportunity, OpportunityEvent
from app.models.mailbox import EmailMessage, MailboxAccount
from app.schemas.extraction import EmailExtractionResult
from app.services.pipeline import CareerPipelineService

pytestmark = pytest.mark.asyncio


class Scripted:
    def __init__(self):
        self.answers: dict[str, dict] = {}
        self.calls = 0

    async def extract_email(self, sender, recipients, subject, body_plain, direction="inbound", **_):
        self.calls += 1
        return EmailExtractionResult.model_validate(
            {"primary_category": "career_direct", "is_career_related": True, "confidence": 0.95, "company_name": "Northlight"}
            | self.answers[subject]
        )


class Inbox:
    def __init__(self):
        self.ai = Scripted()
        self.count = 0

    async def receive(self, day: int, subject: str, sender: str = "hr@northlight.example", thread: str | None = None, **answer):
        self.ai.answers[subject] = answer
        self.count += 1
        async with async_session_factory() as session:
            mailbox = (await session.execute(select(MailboxAccount))).scalar_one_or_none()
            if mailbox is None:
                mailbox = MailboxAccount(email_address="sam@example.com")
                session.add(mailbox)
                await session.flush()
            email = EmailMessage(
                mailbox_id=mailbox.id, gmail_message_id=f"m{self.count}", gmail_thread_id=thread or f"t{self.count}",
                direction="inbound", label_ids=["INBOX"], sender=sender, recipients=["sam@example.com"], subject=subject,
                sent_at=datetime.datetime(2026, 11, day, 10, tzinfo=datetime.timezone.utc), snippet=subject,
                body_plain=subject, generation=mailbox.generation,
            )
            session.add(email)
            await session.commit()
            email_id = email.id
        await CareerPipelineService(llm_provider=self.ai).process_email_message(email_id)


@pytest.fixture
async def inbox(empty_db):
    return Inbox()


async def opportunities() -> list[Opportunity]:
    async with async_session_factory() as session:
        return list((await session.execute(select(Opportunity).order_by(Opportunity.created_at))).scalars())


APPLIED = {"lifecycle_intent": "application_acknowledgment", "event_type": "application_submitted", "current_stage": "applied"}
REJECTED = {"lifecycle_intent": "rejection_notice", "event_type": "rejection_received", "current_stage": "rejected"}
INTERVIEW = {"lifecycle_intent": "interview_scheduled", "event_type": "interview_scheduled", "current_stage": "interviewing"}


async def test_two_roles_at_one_company_stay_apart(inbox):
    await inbox.receive(1, "a", role_title="AI Engineer", **APPLIED)
    await inbox.receive(2, "b", role_title="Backend Engineer", **APPLIED)
    await inbox.receive(5, "c", role_title="Backend Engineer", **REJECTED)
    assert {o.role_title: o.status for o in await opportunities()} == {
        "AI Engineer": "applied",
        "Backend Engineer": "rejected",
    }


async def test_one_recruiter_with_two_roles_keeps_both(inbox):
    recruiter = [{"name": "Priya Nair", "email": "priya@northlight.example"}]
    await inbox.receive(1, "a", role_title="AI Engineer", contacts=recruiter, **APPLIED)
    await inbox.receive(2, "b", role_title="Backend Engineer", contacts=recruiter, **INTERVIEW)
    await inbox.receive(3, "c", role_title="Senior Backend Engineer", contacts=recruiter, **INTERVIEW)
    assert {o.role_title: o.status for o in await opportunities()} == {
        "AI Engineer": "applied",
        "Backend Engineer": "interviewing",
    }


async def test_newer_interview_reopens_a_rejected_application(inbox):
    await inbox.receive(1, "a", role_title="AI Engineer", **APPLIED)
    await inbox.receive(4, "b", role_title="AI Engineer", **REJECTED)
    await inbox.receive(9, "c", role_title="AI Engineer", **INTERVIEW)
    [only] = await opportunities()
    assert only.status == "interviewing"


async def test_old_emails_processed_late_change_nothing(inbox):
    await inbox.receive(9, "c", role_title="AI Engineer", **INTERVIEW)
    await inbox.receive(4, "b", role_title="AI Engineer", **REJECTED)
    await inbox.receive(1, "a", role_title="AI Engineer", **APPLIED)
    [only] = await opportunities()
    assert only.status == "interviewing"
    async with async_session_factory() as session:
        assert (await session.execute(select(func.count(OpportunityEvent.id)))).scalar() == 3


async def test_reminders_do_not_duplicate_the_interview(inbox):
    milestone = {
        "title": "Technical interview", "milestone_type": "interview", "round_category": "technical_screen",
        "scheduled_at": "2026-11-20T10:00:00+05:30",
    }
    await inbox.receive(9, "booked", role_title="AI Engineer", milestones=[milestone], **INTERVIEW)
    await inbox.receive(19, "reminder", role_title="AI Engineer", milestones=[{**milestone, "title": "Interview reminder"}], **INTERVIEW)
    async with async_session_factory() as session:
        assert (await session.execute(select(func.count(Milestone.id)))).scalar() == 1


async def test_job_alerts_never_reach_the_ai(inbox):
    await inbox.receive(1, "AI Engineer: 20 new jobs", sender="LinkedIn <jobalerts-noreply@linkedin.com>")
    assert inbox.ai.calls == 0
    assert await opportunities() == []
    async with async_session_factory() as session:
        email = (await session.execute(select(EmailMessage))).scalar_one()
        assert email.is_processed and not email.is_relevant
