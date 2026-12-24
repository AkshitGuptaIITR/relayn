import asyncio
import base64
import datetime
import logging
import time
from typing import Any
from app.auth.google_oauth import GoogleOAuthService
from app.core.config import settings
from app.integrations.google_client import build_google_service
from app.integrations.mailbox.gateway import IngestedMessage, SyncResult
from app.services.html_text import html_to_text
from app.services.senders import ASSESSMENT_DOMAINS, ATS_DOMAINS, split_addresses

logger = logging.getLogger("relayn.gmail_gateway")

SKIPPED_GMAIL_LABELS = {"DRAFT", "SPAM", "TRASH"}

# Subjects that appear in real application, interview and assessment mail
_CAREER_SUBJECTS = (
    "interview",
    "application",
    "applying",
    "applied",
    "candidacy",
    "candidate",
    "shortlisted",
    "assessment",
    "assignment",
    "screening",
    "hiring",
    "recruiter",
    "recruiting",
    "recruitment",
    '"coding challenge"',
    '"take home"',
    '"next steps"',
    '"next step"',
    '"moving forward"',
    '"job offer"',
    '"offer letter"',
    '"offer of employment"',
    '"let\'s connect"',
    '"intro call"',
    '"your profile"',
    "referred",
    "role",
    "opportunity",
    "opening",
)

# People reply on LinkedIn through these addresses; every other LinkedIn sender is an alert
_LINKEDIN_PEOPLE = (
    "hit-reply@linkedin.com",
    "inmail-hit-reply@linkedin.com",
    "jobs-noreply@linkedin.com",
)

_SENT_KEYWORDS = (
    "resume",
    "CV",
    '"applying for"',
    '"application for"',
    '"software engineer"',
    '"ai engineer"',
    '"backend engineer"',
    '"reaching out"',
    '"interested in"',
    '"open role"',
    "opportunity",
    "interview",
    "assignment",
    '"follow up"',
    '"following up"',
    '"checking in"',
)

# Finds career mail for the first import. It is broad on purpose: a missed interview costs more than an
# extra email to classify, and alerts are filed later without an AI call (see app/services/senders.py).
SWE_CAREER_GMAIL_QUERY = (
    "("
    f"from:({' OR '.join(ATS_DOMAINS + ASSESSMENT_DOMAINS + ('calendly.com', 'cal.com') + _LINKEDIN_PEOPLE)}) "
    f"OR subject:({' OR '.join(_CAREER_SUBJECTS)}) "
    f"OR (in:sent ({' OR '.join(_SENT_KEYWORDS)}))"
    ") "
    "-in:drafts "
    "-from:(jobalerts-noreply@linkedin.com OR donotreply@jobalert.indeed.com OR noreply@glassdoor.com) "
    '-subject:("order confirmation" OR "has shipped" OR "your receipt" '
    'OR "credit card" OR "statement is ready" OR "password reset")'
)


class GmailGateway:
    """
    Live Gmail API gateway:
    - Decrypts refresh tokens and uses Google Credentials with auto-refresh
    - Executes the first import as a query search bounded by RELAYN_IMPORT_LOOKBACK_DAYS
    - Executes incremental synchronization using history.list
    - Extracts headers, plain text, and HTML-to-plain sanitized bodies
    """

    def __init__(self, encrypted_credentials: str, oauth_service: GoogleOAuthService):
        self.encrypted_credentials = encrypted_credentials
        self.oauth_service = oauth_service
        self._service = None

    def _get_service(self):
        if self._service:
            return self._service

        self._service = build_google_service(self.encrypted_credentials, self.oauth_service, "gmail", "v1")
        return self._service

    async def fetch_messages(
        self,
        after_history_id: str | None = None,
        limit: int = 50,
        query_override: str | None = None,
        fallback_after_date: datetime.date | None = None,
        page_token: str | None = None,
    ) -> SyncResult:
        """Fetch one batch. The Google client blocks, so it runs in a thread to keep heartbeats alive."""
        return await asyncio.to_thread(
            self._fetch_messages_blocking,
            after_history_id,
            limit,
            query_override,
            fallback_after_date,
            page_token,
        )

    def _fetch_messages_blocking(
        self,
        after_history_id: str | None,
        limit: int,
        query_override: str | None,
        fallback_after_date: datetime.date | None,
        page_token: str | None,
    ) -> SyncResult:
        service = self._get_service()

        if after_history_id and not query_override and not page_token:
            # Incremental sync with history.list (paginated, messageAdded only)
            try:
                ordered_msg_ids: list[str] = []
                seen_msg_ids: set[str] = set()
                history_page_token: str | None = None
                cursor_history_id = after_history_id
                latest_mailbox_history_id = after_history_id
                truncated = False

                while True:
                    history_resp = (
                        service.users()
                        .history()
                        .list(
                            userId="me",
                            startHistoryId=after_history_id,
                            historyTypes=["messageAdded"],
                            maxResults=500,
                            pageToken=history_page_token,
                        )
                        .execute()
                    )

                    latest_mailbox_history_id = history_resp.get("historyId", latest_mailbox_history_id)
                    histories = history_resp.get("history", [])

                    for h in histories:
                        added_ids = []
                        for added in h.get("messagesAdded", []):
                            msg_obj = added.get("message", {})
                            msg_id = msg_obj.get("id")
                            msg_labels = set(msg_obj.get("labelIds") or [])
                            if msg_id and not (msg_labels & SKIPPED_GMAIL_LABELS):
                                added_ids.append(msg_id)
                        new_in_record = [mid for mid in added_ids if mid not in seen_msg_ids]
                        if ordered_msg_ids and len(ordered_msg_ids) + len(new_in_record) > limit:
                            truncated = True
                            break
                        for mid in new_in_record:
                            seen_msg_ids.add(mid)
                            ordered_msg_ids.append(mid)
                        if h.get("id"):
                            cursor_history_id = str(h["id"])

                    if truncated:
                        break

                    history_page_token = history_resp.get("nextPageToken")
                    if not history_page_token:
                        cursor_history_id = latest_mailbox_history_id
                        break

                messages = []
                for mid in ordered_msg_ids:
                    msg = self._fetch_message_detail(service, mid)
                    if msg:
                        messages.append(msg)

                return SyncResult(
                    messages=messages,
                    new_history_id=cursor_history_id,
                    has_more=truncated,
                )
            except Exception as e:
                # If history cursor has expired (HTTP 404), fallback to query search
                logger.warning("history.list failed or expired: %s; falling back to query search", e)

        # Capture mailbox history boundary before listing so messages arriving during pagination are caught next sync
        new_history_id = self._fetch_profile_history_id(service) if page_token is None else None

        # Initial, fallback, or explicit backfill query search
        if query_override:
            search_query = query_override
        elif fallback_after_date is not None:
            gmail_after = (fallback_after_date - datetime.timedelta(days=1)).strftime("%Y/%m/%d")
            search_query = f"({SWE_CAREER_GMAIL_QUERY}) after:{gmail_after}"
        else:
            first_day = datetime.date.today() - datetime.timedelta(days=settings.RELAYN_IMPORT_LOOKBACK_DAYS)
            search_query = f"({SWE_CAREER_GMAIL_QUERY}) after:{first_day.strftime('%Y/%m/%d')}"

        msg_stubs = []
        current_page_token = page_token
        while len(msg_stubs) < limit:
            batch_size = min(limit - len(msg_stubs), 500)
            search_resp = (
                service.users()
                .messages()
                .list(
                    userId="me",
                    q=search_query,
                    maxResults=batch_size,
                    pageToken=current_page_token,
                )
                .execute()
            )
            stubs = search_resp.get("messages", [])
            if not stubs:
                current_page_token = None
                break
            msg_stubs.extend(stubs)
            current_page_token = search_resp.get("nextPageToken")
            if not current_page_token:
                break

        messages = []
        for stub in msg_stubs:
            msg = self._fetch_message_detail(service, stub["id"])
            if msg:
                messages.append(msg)
            time.sleep(0.08)  # Polite pacing to respect Gmail API per-minute limits

        if not new_history_id and messages:
            # Fallback to highest history ID among fetched messages
            histories = [int(m.history_id) for m in messages if m.history_id and m.history_id.isdigit()]
            if histories:
                new_history_id = str(max(histories))

        return SyncResult(
            messages=messages,
            new_history_id=new_history_id,
            has_more=bool(current_page_token),
            next_page_token=current_page_token,
        )

    def _fetch_profile_history_id(self, service: Any) -> str | None:
        """Fetches the current Gmail profile historyId with brief rate-limit retry."""
        for _ in range(3):
            try:
                profile = service.users().getProfile(userId="me").execute()
                return profile.get("historyId")
            except Exception as e:
                if "rateLimitExceeded" in str(e) or "403" in str(e):
                    time.sleep(5)
                else:
                    break
        return None

    def _fetch_message_detail(self, service: Any, message_id: str) -> IngestedMessage | None:
        max_retries = 4
        for attempt in range(max_retries):
            try:
                full_msg = (
                    service.users()
                    .messages()
                    .get(userId="me", id=message_id, format="full")
                    .execute()
                )
                headers = {
                    h["name"].lower(): h["value"]
                    for h in full_msg.get("payload", {}).get("headers", [])
                }

                sender = headers.get("from", "unknown@sender.com")
                recipients = split_addresses(headers.get("to"), headers.get("cc"))
                subject = headers.get("subject", "")
                
                # Internal date timestamp (ms to UTC datetime)
                internal_date_ms = int(full_msg.get("internalDate", "0"))
                sent_at = datetime.datetime.fromtimestamp(
                    internal_date_ms / 1000.0, tz=datetime.timezone.utc
                ) if internal_date_ms else datetime.datetime.now(datetime.timezone.utc)

                snippet = full_msg.get("snippet", "")
                body_plain = self._extract_body(full_msg.get("payload", {})) or snippet
                label_ids = full_msg.get("labelIds", [])
                if set(label_ids) & SKIPPED_GMAIL_LABELS:
                    logger.debug("Skipping Gmail message %s with excluded labels %s", message_id, label_ids)
                    return None
                direction = "outbound" if "SENT" in label_ids else "inbound"

                return IngestedMessage(
                    gmail_message_id=full_msg["id"],
                    gmail_thread_id=full_msg["threadId"],
                    history_id=full_msg.get("historyId"),
                    direction=direction,
                    label_ids=label_ids,
                    sender=sender,
                    recipients=recipients,
                    subject=subject,
                    sent_at=sent_at,
                    snippet=snippet,
                    body_plain=body_plain,
                )
            except Exception as e:
                err_str = str(e)
                status_code = getattr(getattr(e, "resp", None), "status", None)
                if status_code == 404 or "Requested entity was not found" in err_str or "'reason': 'notFound'" in err_str:
                    # Deleted emails and discarded/sent Gmail drafts appear in history.list but 404 on messages.get
                    logger.info("Skipping Gmail message %s: no longer exists in mailbox (404 notFound).", message_id)
                    return None
                # Without an HTTP status it is a network problem
                is_temporary = "rateLimitExceeded" in err_str or status_code in (None, 403, 429, 500, 502, 503, 504)
                if is_temporary and attempt < max_retries - 1:
                    backoff = 6 * (attempt + 1)
                    logger.warning("Could not fetch Gmail message %s yet; waiting %ds before retry...", message_id, backoff)
                    time.sleep(backoff)
                elif is_temporary:
                    # Skipping the message would lose it for good; a failed sync runs again
                    raise
                else:
                    logger.error("Failed to fetch Gmail message %s: %s", message_id, e)
                    return None

    def _extract_body(self, payload: dict) -> str:
        """Return the plain-text body, converting the HTML part when there is no usable text part."""
        plain = self._find_part(payload, "text/plain").strip()
        if plain and not plain.lstrip().lower().startswith(("<!doctype", "<html")):
            return plain
        return html_to_text(self._find_part(payload, "text/html") or plain)

    def _find_part(self, payload: dict, mime_type: str) -> str:
        """Depth-first search for the first non-empty, non-attachment part of the given type."""
        if payload.get("mimeType") == mime_type and not payload.get("filename"):
            data = payload.get("body", {}).get("data")
            if data:
                return base64.urlsafe_b64decode(data.encode("ascii")).decode("utf-8", errors="replace")
        for part in payload.get("parts", []) or []:
            found = self._find_part(part, mime_type)
            if found.strip():
                return found
        return ""
