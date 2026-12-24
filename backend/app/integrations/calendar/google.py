"""Read-only Google Calendar gateway."""

import asyncio
import datetime
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from app.auth.google_oauth import GoogleOAuthService
from app.integrations.google_client import build_google_service
from app.services.html_text import html_to_text

_MEETING_URL = re.compile(
    r"https://(?:meet\.google\.com/[a-z-]+|[\w.-]*zoom\.us/(?:j|my|w)/[^\s<>\"')]+|"
    r"teams\.microsoft\.com/[^\s<>\"')]+|teams\.live\.com/[^\s<>\"')]+|[\w.-]*webex\.com/[^\s<>\"')]+)",
    re.IGNORECASE,
)


@dataclass
class IngestedCalendarEvent:
    google_event_id: str
    title: str
    # Only a cancelled event can lack its times
    starts_at: datetime.datetime | None
    ends_at: datetime.datetime | None
    description: str = ""
    is_all_day: bool = False
    status: str = "confirmed"
    response_status: str | None = None
    organizer: str | None = None
    attendees: list[str] = field(default_factory=list)
    meeting_url: str | None = None
    html_link: str | None = None


class CalendarGateway(Protocol):
    async def fetch_events(
        self, time_min: datetime.datetime, time_max: datetime.datetime
    ) -> list[IngestedCalendarEvent]:
        ...


def find_meeting_url(*texts: str | None) -> str | None:
    for text in texts:
        match = _MEETING_URL.search(text or "")
        if match:
            return match.group(0)
    return None


def _parse_moment(value: dict[str, Any], default_tz: datetime.tzinfo) -> tuple[datetime.datetime, bool]:
    if value.get("dateTime"):
        moment = datetime.datetime.fromisoformat(value["dateTime"].replace("Z", "+00:00"))
        return (moment if moment.tzinfo else moment.replace(tzinfo=default_tz)), False
    day = datetime.date.fromisoformat(value["date"])
    return datetime.datetime.combine(day, datetime.time.min, tzinfo=default_tz), True


def parse_google_event(raw: dict[str, Any], default_tz: datetime.tzinfo) -> IngestedCalendarEvent | None:
    """Convert a Google event. Returns None for entries that cannot be placed in time."""
    if not raw.get("id"):
        return None
    if not raw.get("start") or not raw.get("end"):
        if raw.get("status") != "cancelled":
            return None
        # A deleted event comes back with little more than its id
        return IngestedCalendarEvent(raw["id"], raw.get("summary") or "", None, None, status="cancelled")
    starts_at, is_all_day = _parse_moment(raw["start"], default_tz)
    ends_at, _ = _parse_moment(raw["end"], default_tz)
    attendees = raw.get("attendees") or []
    own_entry = next((a for a in attendees if a.get("self")), {})
    description = html_to_text(raw.get("description") or "")
    video_link = next(
        (
            entry.get("uri")
            for entry in (raw.get("conferenceData") or {}).get("entryPoints", [])
            if entry.get("entryPointType") == "video"
        ),
        None,
    )
    return IngestedCalendarEvent(
        google_event_id=raw["id"],
        title=raw.get("summary") or "(No title)",
        description=description[:4000],
        starts_at=starts_at,
        ends_at=ends_at,
        is_all_day=is_all_day,
        status=raw.get("status", "confirmed"),
        response_status=own_entry.get("responseStatus"),
        organizer=(raw.get("organizer") or {}).get("email"),
        attendees=[a["email"].lower() for a in attendees if a.get("email") and not a.get("self")],
        meeting_url=raw.get("hangoutLink")
        or video_link
        or find_meeting_url(raw.get("location"), raw.get("description")),
        html_link=raw.get("htmlLink"),
    )


class GoogleCalendarGateway:
    """Lists events of the primary calendar. It never writes to the calendar."""

    def __init__(
        self,
        encrypted_credentials: str,
        oauth_service: GoogleOAuthService,
        default_tz: datetime.tzinfo = datetime.timezone.utc,
    ):
        self.encrypted_credentials = encrypted_credentials
        self.oauth_service = oauth_service
        self.default_tz = default_tz

    async def fetch_events(
        self, time_min: datetime.datetime, time_max: datetime.datetime
    ) -> list[IngestedCalendarEvent]:
        return await asyncio.to_thread(self._fetch_blocking, time_min, time_max)

    def _fetch_blocking(
        self, time_min: datetime.datetime, time_max: datetime.datetime
    ) -> list[IngestedCalendarEvent]:
        service = build_google_service(self.encrypted_credentials, self.oauth_service, "calendar", "v3")
        events: list[IngestedCalendarEvent] = []
        page_token: str | None = None
        while True:
            response = (
                service.events()
                .list(
                    calendarId="primary",
                    timeMin=time_min.isoformat(),
                    timeMax=time_max.isoformat(),
                    singleEvents=True,
                    showDeleted=True,
                    maxResults=250,
                    pageToken=page_token,
                )
                .execute()
            )
            for raw in response.get("items", []):
                event = parse_google_event(raw, self.default_tz)
                if event:
                    events.append(event)
            page_token = response.get("nextPageToken")
            if not page_token:
                return events
