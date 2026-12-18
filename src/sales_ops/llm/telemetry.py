"""Token and cost telemetry for LLM calls."""

from datetime import UTC, datetime
from pathlib import Path

from pydantic import BaseModel, Field


class LLMCallRecord(BaseModel):
    """Telemetry for one structured LLM request."""

    ticket_id: str | None = None
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    attempts: int = 1
    success: bool
    error: str | None = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class TelemetryStore:
    """In-memory telemetry with optional JSONL persistence."""

    def __init__(self, path: str | Path | None = None) -> None:
        self._path = Path(path) if path is not None else None
        if self._path is not None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
        self._records: list[LLMCallRecord] = []

    def record(self, record: LLMCallRecord) -> None:
        self._records.append(record)
        if self._path is not None:
            with self._path.open("a", encoding="utf-8") as handle:
                handle.write(record.model_dump_json() + "\n")

    @property
    def records(self) -> list[LLMCallRecord]:
        return list(self._records)
