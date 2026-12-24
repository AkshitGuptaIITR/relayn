"""Work out which channel an opportunity came from, so the owner can see which one brings interviews."""

import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.career import Opportunity, OpportunityEvent
from app.models.mailbox import EmailMessage
from app.services.senders import ASSESSMENT_DOMAINS, ATS_DOMAINS, JOB_BOARD_DOMAINS, address_of, domain_of, in_domains

SOURCE_LABELS: dict[str, str] = {
    "cold_email": "Cold emails",
    "linkedin": "LinkedIn",
    "company_site": "Company sites",
    "job_board": "Job boards",
    "recruiter": "Recruiter wrote first",
    "referral": "Referrals",
    "other": "Other or unclear",
}

_REFERRAL = re.compile(r"\b(you have been referred|referred you|employee referral|referred by)\b", re.IGNORECASE)


def infer_source(sender: str, subject: str, body: str, direction: str, event_type: str | None) -> str:
    """Infer the channel from the first email of an opportunity."""
    if direction == "outbound":
        return "cold_email" if event_type != "candidate_reply_sent" else "other"
    if _REFERRAL.search(f"{subject}\n{body[:1500]}"):
        return "referral"
    domain = domain_of(sender)
    if in_domains(domain, ("linkedin.com",)):
        # hit-reply addresses carry a message written by a person
        return "recruiter" if "hit-reply" in address_of(sender) else "linkedin"
    if in_domains(domain, JOB_BOARD_DOMAINS):
        return "job_board"
    if event_type == "recruiter_outreach":
        return "recruiter"
    if in_domains(domain, ATS_DOMAINS + ASSESSMENT_DOMAINS) or event_type == "application_submitted":
        return "company_site"
    return "other"


async def backfill_sources(session: AsyncSession) -> int:
    """Fill in the channel for opportunities stored before channels were tracked."""
    missing = (await session.execute(select(Opportunity).where(Opportunity.source.is_(None)))).scalars().all()
    for opportunity in missing:
        row = (
            await session.execute(
                select(EmailMessage, OpportunityEvent.event_type)
                .join(OpportunityEvent, OpportunityEvent.email_message_id == EmailMessage.id)
                .where(OpportunityEvent.opportunity_id == opportunity.id)
                .order_by(EmailMessage.sent_at.asc())
                .limit(1)
            )
        ).first()
        if row is None:
            opportunity.source = "other"
            continue
        email, event_type = row
        opportunity.source = infer_source(
            email.sender, email.subject, email.body_plain, email.direction, event_type
        )
    await session.flush()
    return len(missing)
