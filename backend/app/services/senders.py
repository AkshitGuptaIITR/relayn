"""
Rules about who sent an email.

Three questions come up everywhere in Relayn, and they must always get the same answer:
- Is this a bulk mailing (job alerts, newsletters) that never needs an AI call?
- Is this a machine address (no-reply, ATS relay) that nobody reads replies on?
- Which company does this address belong to?
"""

import re
from email.utils import getaddresses, parseaddr

# Applicant tracking systems, assessment tools and schedulers. They send on behalf of an employer, so
# their domain must never become the company's domain.
ATS_DOMAINS = (
    "greenhouse-mail.io",
    "greenhouse.io",
    "lever.co",
    "ashbyhq.com",
    "smartrecruiters.com",
    "myworkday.com",
    "myworkdayjobs.com",
    "jobvite.com",
    "icims.com",
    "bamboohr.com",
    "rippling.com",
    "rippling-ats.com",
    "workable.com",
    "workablemail.com",
    "teamtailor.com",
    "teamtailor-mail.com",
    "applytojob.com",
    "breezy.hr",
    "recruitee.com",
    "zohorecruit.com",
    "zohorecruitmail.com",
    "freshteam.com",
    "keka.com",
    "darwinbox.in",
    "darwinbox.com",
    "join.com",
    "successfactors.com",
    "successfactors.eu",
    "oraclecloud.com",
    "eightfold.ai",
    "personio.de",
    "personio.com",
    "ceipalmail.com",
    "turbohire.co",
)

ASSESSMENT_DOMAINS = (
    "hackerrank.com",
    "hackerrankforwork.com",
    "hackerearth.com",
    "codility.com",
    "codesignal.com",
    "coderbyte.com",
    "testgorilla.com",
    "mettl.com",
    "coderpad.io",
    "hirevue.com",
)

SCHEDULER_DOMAINS = ("calendly.com", "cal.com", "savvycal.com", "calendar-notification.google.com")

JOB_BOARD_DOMAINS = (
    "wellfound.com",
    "angel.co",
    "indeed.com",
    "glassdoor.com",
    "naukri.com",
    "instahyre.com",
    "cutshort.io",
    "hirist.com",
    "hirist.tech",
    "foundit.in",
    "monsterindia.com",
    "ziprecruiter.com",
    "workatastartup.com",
    "ycombinator.com",
    "dice.com",
    "otta.com",
    "welcometothejungle.com",
)

FREE_MAIL_DOMAINS = (
    "gmail.com",
    "googlemail.com",
    "outlook.com",
    "hotmail.com",
    "live.com",
    "yahoo.com",
    "yahoo.co.in",
    "icloud.com",
    "me.com",
    "proton.me",
    "protonmail.com",
    "zoho.com",
    "rediffmail.com",
)

# Exact senders that only ever send digests, alerts or marketing.
BULK_SENDERS = (
    "jobalerts-noreply@linkedin.com",
    "newsletters-noreply@linkedin.com",
    "messages-noreply@linkedin.com",
    "notifications-noreply@linkedin.com",
    "invitations@linkedin.com",
    "updates-noreply@linkedin.com",
    "groups-noreply@linkedin.com",
    "editors-noreply@linkedin.com",
    "donotreply@jobalert.indeed.com",
    "alert@indeed.com",
    "noreply@glassdoor.com",
    "noreply@redditmail.com",
    "noreply@medium.com",
)

# Messages that people write on LinkedIn arrive from these addresses
LINKEDIN_PEOPLE = ("hit-reply@linkedin.com", "inmail-hit-reply@linkedin.com")

BULK_LOCAL_PARTS = re.compile(
    r"^(newsletter|newsletters|marketing|digest|jobalerts?|job-alerts?|daily-report|promotions?)\b"
)
BULK_DOMAINS = ("substack.com", "redditmail.com", "mailsuite.com", "mailtrack.io", "jobalert.indeed.com")
BULK_SUBJECT = re.compile(
    r"(\bnew jobs? (for|match)|\bjobs? you may be interested|\bother jobs you may|\brecommended jobs|"
    r"\bjob recommendations?\b|\bmore jobs in\b|\bjob alert\b|\btop job matches\b|\bweekly digest\b|\bdaily digest\b)",
    re.IGNORECASE,
)

MACHINE_LOCAL_PART = re.compile(
    r"(^|[._+-])(no-?reply|do-?not-?reply|donotreply|notifications?|notify|alerts?|mailer|mailer-daemon|"
    r"postmaster|bounces?|automated|auto-?confirm|reminders?|support|system)($|[._+\-0-9])"
)


def address_of(value: str) -> str:
    """Extract the bare lowercase address from a header value such as 'Maya Lin <maya@x.com>'."""
    return parseaddr(value or "")[1].strip().lower()


def name_of(value: str) -> str:
    """Extract the display name from a header value, without quotes."""
    return parseaddr(value or "")[0].strip().strip('"')


def split_addresses(*headers: str | None) -> list[str]:
    """Split To/Cc headers correctly, including quoted names that contain commas."""
    result: list[str] = []
    for name, addr in getaddresses([h for h in headers if h]):
        if not addr:
            continue
        result.append(f"{name} <{addr}>" if name else addr)
    return result


def domain_of(value: str) -> str:
    addr = address_of(value)
    return addr.rsplit("@", 1)[1] if "@" in addr else ""


def in_domains(domain: str, domains: tuple[str, ...]) -> bool:
    """True when domain equals or is a subdomain of any listed domain."""
    return any(domain == d or domain.endswith(f".{d}") for d in domains)


def is_bulk_mail(sender: str, subject: str = "") -> bool:
    """True for alerts and newsletters that can be filed without an AI call."""
    addr = address_of(sender)
    if not addr:
        return False
    if addr in LINKEDIN_PEOPLE:
        return False
    if addr in BULK_SENDERS:
        return True
    local, _, domain = addr.partition("@")
    if in_domains(domain, BULK_DOMAINS) or BULK_LOCAL_PARTS.match(local):
        return True
    # Job boards also send real application updates, so there the subject decides.
    if in_domains(domain, JOB_BOARD_DOMAINS + ("linkedin.com",)) and BULK_SUBJECT.search(subject or ""):
        return True
    return False


def is_machine_address(value: str) -> bool:
    """True when nobody reads replies at this address."""
    addr = address_of(value)
    if not addr or "@" not in addr:
        return True
    local, _, domain = addr.partition("@")
    if MACHINE_LOCAL_PART.search(local):
        return True
    if in_domains(domain, SCHEDULER_DOMAINS + ASSESSMENT_DOMAINS):
        return True
    if in_domains(domain, ("linkedin.com",)):
        return True
    return False


def is_person_sender(value: str) -> bool:
    """
    True when a person wrote the message.

    LinkedIn delivers messages from people through one shared address. They count as written by a person,
    but the address is no contact: every recruiter has the same one, and mail sent to it reaches nobody.
    """
    return address_of(value) in LINKEDIN_PEOPLE or not is_machine_address(value)


def company_domain_from(value: str) -> str | None:
    """Return the employer's domain for an address, or None when the domain is a shared service."""
    domain = domain_of(value)
    if not domain:
        return None
    shared = ATS_DOMAINS + ASSESSMENT_DOMAINS + SCHEDULER_DOMAINS + JOB_BOARD_DOMAINS + FREE_MAIL_DOMAINS
    if in_domains(domain, shared + ("linkedin.com",)):
        return None
    # Calendar invitations and Drive shares come from Google, not from Google the employer.
    if in_domains(domain, ("google.com",)) and is_machine_address(value):
        return None
    return domain


_NOISE_LABELS = {
    "mail", "email", "e", "em", "careers", "career", "jobs", "job", "hr", "talent", "recruiting", "recruitment",
    "hiring", "people", "notifications", "notify", "info", "team", "reply", "inbound", "send", "go", "www", "app",
}
_SECOND_LEVEL = {"co", "com", "net", "org", "ac", "gov"}


def company_name_from_domain(domain: str) -> str:
    """Guess a readable company name: careers.acme.co.in -> Acme."""
    labels = [label for label in domain.lower().split(".") if label]
    if len(labels) > 1:
        labels = labels[:-1]
    if len(labels) > 1 and labels[-1] in _SECOND_LEVEL:
        labels = labels[:-1]
    while len(labels) > 1 and labels[0] in _NOISE_LABELS:
        labels = labels[1:]
    return labels[-1].replace("-", " ").title() if labels else domain
