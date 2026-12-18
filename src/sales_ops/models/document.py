"""Knowledge document domain model."""

from datetime import UTC, datetime

from pydantic import BaseModel, Field, field_validator


class Document(BaseModel):
    """A knowledge-base document that answers can cite."""

    id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=300)
    source_uri: str = Field(min_length=1, max_length=2000)
    content: str = Field(min_length=1)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("id", "title", "source_uri", "content")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        if not value.strip():
            msg = "value must not be blank"
            raise ValueError(msg)
        return value
