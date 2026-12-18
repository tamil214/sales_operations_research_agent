"""LLM integration: providers, schemas, reliable client, telemetry."""

from sales_ops.llm.client import LLMClient
from sales_ops.llm.prompts import ticket_summary_prompt
from sales_ops.llm.provider import LLMCompletion, LLMProvider, OpenAICompatibleProvider
from sales_ops.llm.schemas import LLMUsage, TicketSummary
from sales_ops.llm.telemetry import LLMCallRecord, TelemetryStore

__all__ = [
    "LLMCallRecord",
    "LLMClient",
    "LLMCompletion",
    "LLMProvider",
    "LLMUsage",
    "OpenAICompatibleProvider",
    "TelemetryStore",
    "TicketSummary",
    "ticket_summary_prompt",
]
