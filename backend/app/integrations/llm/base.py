import datetime
from typing import Protocol
from app.schemas.extraction import EmailExtractionResult


class ExtractionUnavailableError(RuntimeError):
    """The AI provider cannot answer right now. The email stays unprocessed and is retried later."""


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
