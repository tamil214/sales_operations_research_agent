"""Schemas for structured LLM output."""

from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class TicketSummary(BaseModel):
    """Structured summary extracted from a support ticket."""

    severity: Literal["low", "medium", "high", "critical"]
    category: str = Field(min_length=1, max_length=50)
    entities: list[str] = Field(default_factory=list, max_length=20)
    summary: str = Field(min_length=1, max_length=500)

    @field_validator("category", "summary")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        if not value.strip():
            msg = "value must not be blank"
            raise ValueError(msg)
        return value

    @field_validator("entities")
    @classmethod
    def _clean_entities(cls, value: list[str]) -> list[str]:
        cleaned = [entity.strip() for entity in value if entity.strip()]
        if len(cleaned) != len(value):
            return cleaned
        return value


@dataclass(frozen=True)
class LLMUsage:
    """Token usage reported by a provider."""

    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens
