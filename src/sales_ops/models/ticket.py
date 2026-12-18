"""Support ticket domain model."""

from datetime import UTC, datetime
from enum import StrEnum

from pydantic import BaseModel, Field, field_validator

from sales_ops.errors import InvalidStateTransitionError


class TicketStatus(StrEnum):
    """Lifecycle states for a support ticket."""

    OPEN = "open"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"
    CLOSED = "closed"


class TicketPriority(StrEnum):
    """Relative urgency of a support ticket."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


_TERMINAL_STATES = {TicketStatus.RESOLVED, TicketStatus.CLOSED}


class Ticket(BaseModel):
    """A customer support ticket."""

    id: str = Field(min_length=1, max_length=64)
    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=10_000)
    status: TicketStatus = TicketStatus.OPEN
    priority: TicketPriority = TicketPriority.MEDIUM
    requester: str = Field(min_length=1, max_length=200)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_validator("id", "title", "requester")
    @classmethod
    def _reject_blank(cls, value: str) -> str:
        if not value.strip():
            msg = "value must not be blank"
            raise ValueError(msg)
        return value

    @property
    def is_terminal(self) -> bool:
        """Whether the ticket can no longer change state."""
        return self.status in _TERMINAL_STATES

    def transition_to(self, new_status: TicketStatus) -> "Ticket":
        """Return a copy of the ticket in ``new_status``.

        Raises:
            InvalidStateTransitionError: If the ticket is already in a
                terminal state.
        """
        if self.is_terminal:
            msg = f"cannot transition ticket {self.id!r} from {self.status!r}"
            raise InvalidStateTransitionError(msg)
        return self.model_copy(update={"status": new_status})
