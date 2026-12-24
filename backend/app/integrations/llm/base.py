import datetime
from typing import Protocol
from app.schemas.extraction import EmailExtractionResult


class ExtractionUnavailableError(RuntimeError):
    """The AI provider cannot answer right now. The email stays unprocessed and is retried later."""


class AIRateLimitedError(ExtractionUnavailableError):
    """The AI provider's limit is reached. All AI work should pause until `retry_at`, when it is known."""

    def __init__(self, message: str, retry_at: datetime.datetime | None = None, is_daily: bool = False):
        super().__init__(message)
        self.retry_at = retry_at
        self.is_daily = is_daily


class LLMProvider(Protocol):
    """Protocol for LLM extraction providers (Deterministic Fixtures, Google Gemini, etc.)."""

    async def extract_email(
        self,
        sender: str,
        recipients: list[str],
        subject: str,
        body_plain: str,
        direction: str = "inbound",
        sent_at: datetime.datetime | None = None,
    ) -> EmailExtractionResult:
        ...
