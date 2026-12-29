import datetime
from pydantic import BaseModel, Field


class SettingsResponse(BaseModel):
    timezone: str
    is_demo_mode: bool
    is_setup_completed: bool
    mailbox_email: str | None = None
    sync_status: str = "idle"
    has_google_credentials: bool = False
    google_oauth_configured: bool = False
    mail_reader: str = "relayn"
    ai_provider: str = "fixtures"
    ai_model: str = "deterministic-fixtures"
    ai_framework: str = "pydantic-ai"
    has_gemini_api_key: bool = False
    has_calendar_access: bool = False
    calendar_synced_at: datetime.datetime | None = None
    calendar_error: str | None = None
    owner_name: str | None = None
    weekly_outreach_goal: int | None = None
    weekly_application_goal: int | None = None


class UpdateSettingsRequest(BaseModel):
    timezone: str | None = None
    is_demo_mode: bool | None = None
    owner_name: str | None = Field(default=None, max_length=128)
    weekly_outreach_goal: int | None = Field(default=None, ge=0, le=500)
    weekly_application_goal: int | None = Field(default=None, ge=0, le=500)


class LifecycleActionResponse(BaseModel):
    message: str
    status: str
