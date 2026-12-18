"""Agent run domain model."""

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator, model_validator


class AgentRunStatus(StrEnum):
    """Lifecycle states for an agent run."""

    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class AgentRun(BaseModel):
    """A single execution of an agent."""

    id: str = Field(min_length=1, max_length=64)
    agent_name: str = Field(min_length=1, max_length=100)
    status: AgentRunStatus = AgentRunStatus.PENDING
    input_summary: str = Field(default="", max_length=2000)
    output_summary: str = Field(default="", max_length=2000)
    error: str | None = Field(default=None, max_length=2000)
    started_at: datetime | None = None
    finished_at: datetime | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("id", "agent_name")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        if not value.strip():
            msg = "value must not be blank"
            raise ValueError(msg)
        return value

    @model_validator(mode="after")
    def _check_timestamps(self) -> "AgentRun":
        if (
            self.finished_at is not None
            and self.started_at is not None
            and self.finished_at < self.started_at
        ):
            msg = "finished_at must not be before started_at"
            raise ValueError(msg)
        if self.status == AgentRunStatus.FAILED and not self.error:
            msg = "a failed run must record an error"
            raise ValueError(msg)
        return self
