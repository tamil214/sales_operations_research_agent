"""Tests for Sales Ops Research domain models and error hierarchy."""

from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError as PydanticValidationError

from sales_ops.errors import (
    InvalidStateTransitionError,
    NotFoundError,
    SalesOpsError,
    SalesOpsInternalError,
    ValidationError,
)
from sales_ops.models import (
    AgentRun,
    AgentRunStatus,
    Answer,
    Document,
    Ticket,
    TicketPriority,
    TicketStatus,
)


def make_ticket(**overrides: object) -> Ticket:
    defaults: dict[str, object] = {
        "id": "T-1",
        "title": "Login fails",
        "requester": "jane@example.com",
    }
    return Ticket(**(defaults | overrides))  # type: ignore[arg-type]


# --- Ticket ---


def test_ticket_valid_defaults() -> None:
    ticket = make_ticket()
    assert ticket.status == TicketStatus.OPEN
    assert ticket.priority == TicketPriority.MEDIUM
    assert ticket.created_at.tzinfo is not None


def test_ticket_rejects_blank_id() -> None:
    with pytest.raises(PydanticValidationError):
        make_ticket(id="   ")


def test_ticket_rejects_empty_title() -> None:
    with pytest.raises(PydanticValidationError):
        make_ticket(title="")


def test_ticket_transition_open_to_in_progress() -> None:
    ticket = make_ticket().transition_to(TicketStatus.IN_PROGRESS)
    assert ticket.status == TicketStatus.IN_PROGRESS


def test_ticket_terminal_state_blocks_transition() -> None:
    ticket = make_ticket().transition_to(TicketStatus.RESOLVED)
    assert ticket.is_terminal
    with pytest.raises(InvalidStateTransitionError):
        ticket.transition_to(TicketStatus.CLOSED)


def test_ticket_invalid_status_rejected() -> None:
    with pytest.raises(PydanticValidationError):
        make_ticket(status="bogus")


# --- Document ---


def test_document_valid() -> None:
    doc = Document(
        id="D-1",
        title="VPN setup",
        source_uri="https://kb.example.com/vpn",
        content="Step 1: ...",
    )
    assert doc.id == "D-1"


def test_document_rejects_blank_content() -> None:
    with pytest.raises(PydanticValidationError):
        Document(id="D-1", title="T", source_uri="https://x", content="  ")


# --- Answer ---


def test_answer_valid_with_citations() -> None:
    answer = Answer(
        id="A-1",
        ticket_id="T-1",
        question="How do I reset my password?",
        text="Use the self-service portal.",
        citations=["D-1", "D-2"],
        confidence=0.9,
    )
    assert answer.citations == ["D-1", "D-2"]


def test_answer_rejects_confidence_out_of_range() -> None:
    with pytest.raises(PydanticValidationError):
        Answer(
            id="A-1",
            ticket_id="T-1",
            question="q",
            text="a",
            confidence=1.5,
        )


def test_answer_defaults() -> None:
    answer = Answer(id="A-1", ticket_id="T-1", question="q", text="a")
    assert answer.citations == []
    assert answer.confidence == 1.0


# --- AgentRun ---


def test_agent_run_valid_succeeded() -> None:
    start = datetime.now(UTC)
    run = AgentRun(
        id="R-1",
        agent_name="triage",
        status=AgentRunStatus.SUCCEEDED,
        started_at=start,
        finished_at=start + timedelta(seconds=5),
    )
    assert run.status == AgentRunStatus.SUCCEEDED


def test_agent_run_failed_requires_error() -> None:
    with pytest.raises(PydanticValidationError):
        AgentRun(
            id="R-1",
            agent_name="triage",
            status=AgentRunStatus.FAILED,
        )


def test_agent_run_rejects_finished_before_started() -> None:
    start = datetime.now(UTC)
    with pytest.raises(PydanticValidationError):
        AgentRun(
            id="R-1",
            agent_name="triage",
            started_at=start,
            finished_at=start - timedelta(seconds=1),
        )


# --- Error hierarchy ---


def test_error_hierarchy_is_catchable_as_salesops_error() -> None:
    for exc in (
        ValidationError("bad input"),
        NotFoundError("missing"),
        InvalidStateTransitionError("nope"),
        SalesOpsInternalError("boom"),
    ):
        assert isinstance(exc, SalesOpsError)
        assert isinstance(exc, Exception)


def test_validation_error_is_value_error() -> None:
    assert isinstance(ValidationError("x"), ValueError)
