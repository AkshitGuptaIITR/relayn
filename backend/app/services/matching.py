"""Rules that decide whether two records describe the same company, role or stage."""

import datetime
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.career import Company

UNKNOWN_COMPANY = "Unknown Company"

# Stage ranking to prevent older emails from reverting newer statuses
STAGE_RANK = {
    "lead": 1,
    "applied": 2,
    "screening": 3,
    "assessment": 4,
    "interviewing": 5,
    "offer": 6,
    "closed": 7,
    "rejected": 7,
    "withdrawn": 7,
}
# Someone decided to end these
TERMINAL_STAGES = {"closed", "rejected", "withdrawn"}
# Not part of the active pipeline. A no_reply application still belongs to its thread and can come back.
INACTIVE_STAGES = TERMINAL_STAGES | {"no_reply"}
# Only these show that a closed process has really started again
REOPENING_STAGES = {"screening", "assessment", "interviewing", "offer"}

GENERIC_ROLES = {"software engineer", "systems engineer", "unknown role", "engineer", "developer", "software developer"}

_LEGAL_SUFFIX = re.compile(
    r"\b(inc|incorporated|llc|llp|ltd|limited|pvt|private|corp|corporation|gmbh|plc|co|company|"
    r"technologies|technology|labs|solutions|india)\b\.?",
    re.IGNORECASE,
)
_ROLE_STOPWORDS = {
    "engineer", "engineering", "developer", "at", "for", "the", "a", "of", "in", "and", "role", "position",
    "remote", "india", "hybrid", "onsite", "full", "time",
}
_ROLE_ALIASES = {
    "sde": "software", "swe": "software", "fde": "forward deployed", "ml": "machine learning",
    "artificial intelligence": "ai", "fullstack": "full stack", "full-stack": "full stack", "back-end": "backend",
    "back end": "backend", "front-end": "frontend", "front end": "frontend", "sr": "senior", "jr": "junior",
}


def company_key(name: str) -> str:
    """Compare companies by this key: 'Acme Technologies Pvt. Ltd.' and 'ACME' are the same."""
    cleaned = re.sub(r"[^\w\s]", " ", name.lower())
    stripped = _LEGAL_SUFFIX.sub(" ", cleaned)
    key = re.sub(r"\s+", "", stripped)
    return key or re.sub(r"\s+", "", cleaned)


def role_words(title: str) -> set[str]:
    """Meaningful words of a role title, with common abbreviations expanded."""
    text = re.sub(r"[^\w\s-]", " ", title.lower())
    for short, full in _ROLE_ALIASES.items():
        text = re.sub(rf"(?<!\w){re.escape(short)}(?!\w)", full, text)
    return {w for w in re.split(r"[\s-]+", text) if w and w not in _ROLE_STOPWORDS and not w.isdigit()}


def is_generic_role(title: str | None) -> bool:
    return not title or title.strip().lower() in GENERIC_ROLES


def roles_compatible(a: str | None, b: str | None) -> bool:
    """
    True when two titles can belong to one application.

    A generic title is compatible with anything. Otherwise the shorter title's words must all appear in
    the longer one, so 'Backend Engineer' matches 'Senior Backend Engineer' but not 'AI Engineer'.
    """
    if is_generic_role(a) or is_generic_role(b):
        return True
    words_a, words_b = role_words(a or ""), role_words(b or "")
    if not words_a or not words_b:
        return True
    return words_a <= words_b or words_b <= words_a


def next_status(
    current: str,
    proposed: str | None,
    *,
    email_at: datetime.datetime,
    closed_at: datetime.datetime | None,
    last_active_at: datetime.datetime | None,
) -> str:
    """
    Decide the stage after an email. Stages only move forward, with two date-aware exceptions:

    - A closed opportunity reopens when a newer email shows real progress (screen, test, interview, offer).
    - A rejection that is older than the latest progress does not close the opportunity.

    An older email processed late can therefore never undo what a newer one established.
    "no_reply" is not a stage here: callers pass the stage from before it (see services/statuses.py).
    """
    if not proposed or proposed == current:
        return current
    if current in TERMINAL_STAGES:
        if proposed in REOPENING_STAGES and closed_at is not None and email_at > closed_at:
            return proposed
        return current
    if proposed in TERMINAL_STAGES and last_active_at is not None and email_at < last_active_at:
        return current
    if STAGE_RANK.get(proposed, 0) >= STAGE_RANK.get(current, 0):
        return proposed
    return current


async def find_company(session: AsyncSession, name: str | None, domain: str | None) -> Company | None:
    """Find a company by normalized name first, then by domain when the names do not contradict it."""
    companies = (await session.execute(select(Company))).scalars().all()
    key = company_key(name) if name and name != UNKNOWN_COMPANY else ""
    if key:
        for company in companies:
            if company_key(company.name) == key:
                return company
    if domain:
        for company in companies:
            if company.domain and company.domain.lower() == domain.lower():
                other = company_key(company.name)
                if not key or key.startswith(other) or other.startswith(key):
                    return company
    return None
