"""Prompt construction for Sales Ops Research LLM calls.

Prompts now live in the versioned ``sales_ops.prompts`` library; this
module keeps the historical import path working.
"""

from sales_ops.models import Ticket
from sales_ops.prompts.ticket_summary import ticket_summary_prompt as _render


def ticket_summary_prompt(ticket: Ticket) -> str:
    """Build the prompt used to summarize a support ticket."""
    return _render(ticket)
