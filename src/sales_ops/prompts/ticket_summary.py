"""Versioned prompt: ticket summarization (structured JSON output)."""

import json

from sales_ops.llm.schemas import TicketSummary
from sales_ops.models import Ticket
from sales_ops.prompts.base import Prompt, register

TICKET_SUMMARY_V1 = register(
    Prompt(
        id="ticket_summary",
        version="1.0.0",
        description="Summarize an account record into the TicketSummary schema.",
        template="""Summarize the following account record for Sales Ops Research.

Return ONLY a JSON object that conforms to this schema:
{schema}

Rules:
- severity must be one of: low, medium, high, critical.
- category must be a short lowercase label such as "account" or "research".
- entities must be a list of named things mentioned in the ticket.
- summary must be one concise paragraph.

Account record:
ID: {ticket_id}
Title: {title}
Requester: {requester}
Priority: {priority}
Status: {status}
Description:
{description}
""",
    )
)


def ticket_summary_prompt(ticket: Ticket) -> str:
    """Render the ticket_summary prompt for a Ticket model."""
    schema = json.dumps(TicketSummary.model_json_schema(), indent=2)
    return TICKET_SUMMARY_V1.render(
        schema=schema,
        ticket_id=ticket.id,
        title=ticket.title,
        requester=ticket.requester,
        priority=ticket.priority.value,
        status=ticket.status.value,
        description=ticket.description,
    )
