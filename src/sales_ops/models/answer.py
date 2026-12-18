"""Generated answer domain model."""

from datetime import UTC, datetime

from pydantic import BaseModel, Field, field_validator


class Answer(BaseModel):
    """A generated answer to a support question, with citations."""

    id: str = Field(min_length=1, max_length=64)
    ticket_id: str = Field(min_length=1, max_length=64)
    question: str = Field(min_length=1, max_length=10_000)
    text: str = Field(min_length=1)
    citations: list[str] = Field(default_factory=list)
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("id", "ticket_id", "question", "text")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        if not value.strip():
            msg = "value must not be blank"
            raise ValueError(msg)
        return value
