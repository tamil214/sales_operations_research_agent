"""Tools available to Sales Ops Research agents (CB-03).

Each tool is a plain async function with a name, description, and JSON-schema
parameters so the ReAct prompt can advertise them. Tools never raise — errors
are returned as observations so the agent can recover or terminate.

CB-03 adds *write* tools (``update_ticket_status``, ``add_ticket_note``) that
mutate the in-memory account corpus — the stand-in for consequential external
writes. They are only exposed to the Resolver specialist, and the team graph
gates them behind a human approval interrupt before execution.
"""

import ast
import asyncio
import operator
from collections.abc import Callable, Coroutine
from dataclasses import dataclass
from typing import Any

from sales_ops.models import Corpus
from sales_ops.models.ticket import TicketStatus
from sales_ops.rag.store import VectorStore


@dataclass(frozen=True)
class Tool:
    """A named tool the agent can call."""

    name: str
    description: str
    parameters: dict[str, Any]
    func: Callable[[dict[str, Any]], Coroutine[Any, Any, str]]


class AgentTools:
    """Account research search, record lookup, and a safe calculator."""

    def __init__(self, store: VectorStore, corpus: Corpus) -> None:
        self._store = store
        self._corpus = corpus
        self._tools: dict[str, Tool] = {
            "knowledge_search": Tool(
                name="knowledge_search",
                description=("Search account notes and knowledge passages for relevant evidence."),
                parameters={
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                    "required": ["query"],
                },
                func=self._knowledge_search,
            ),
            "ticket_lookup": Tool(
                name="ticket_lookup",
                description="Look up an account record by its ID.",
                parameters={
                    "type": "object",
                    "properties": {"ticket_id": {"type": "string"}},
                    "required": ["ticket_id"],
                },
                func=self._ticket_lookup,
            ),
            "calculator": Tool(
                name="calculator",
                description="Evaluate an arithmetic expression (e.g. '12 * 3 + 5').",
                parameters={
                    "type": "object",
                    "properties": {"expression": {"type": "string"}},
                    "required": ["expression"],
                },
                func=self._calculator,
            ),
            # -- write tools (CB-03): consequential, approval-gated ---------
            "update_ticket_status": Tool(
                name="update_ticket_status",
                description=(
                    "Change an account record's status (open, in_progress, resolved, closed). "
                    "CONSEQUENTIAL — requires human approval."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "ticket_id": {"type": "string"},
                        "status": {"type": "string"},
                    },
                    "required": ["ticket_id", "status"],
                },
                func=self._update_ticket_status,
            ),
            "add_ticket_note": Tool(
                name="add_ticket_note",
                description=(
                    "Append a research note to an account record's description. "
                    "CONSEQUENTIAL — requires human approval."
                ),
                parameters={
                    "type": "object",
                    "properties": {
                        "ticket_id": {"type": "string"},
                        "note": {"type": "string"},
                    },
                    "required": ["ticket_id", "note"],
                },
                func=self._add_ticket_note,
            ),
        }

    def get(self, name: str) -> Tool | None:
        """Return a tool by name, or None."""
        return self._tools.get(name)

    def list_tools(self) -> list[Tool]:
        """All available tools."""
        return list(self._tools.values())

    def describe(self) -> str:
        """Prompt-ready tool descriptions."""
        lines = []
        for tool in self._tools.values():
            lines.append(f"- {tool.name}: {tool.description}")
        return "\n".join(lines)

    def only(self, names: list[str]) -> "AgentTools":
        """Return a scoped view exposing only the named tools (CB-03).

        Specialists see a subset of the team's tools — e.g. the Researcher gets
        read-only tools while the Resolver also gets the write tools.
        """
        scoped = AgentTools.__new__(AgentTools)
        scoped._store = self._store
        scoped._corpus = self._corpus
        scoped._tools = {n: self._tools[n] for n in names if n in self._tools}
        return scoped

    @property
    def write_tool_names(self) -> set[str]:
        """Names of tools that perform consequential writes (CB-03)."""
        return {"update_ticket_status", "add_ticket_note"}

    # -- tool implementations ----------------------------------------------

    async def _knowledge_search(self, args: dict[str, Any]) -> str:
        query = str(args.get("query", "")).strip()
        if not query:
            return "Error: empty query."
        results = await asyncio.to_thread(self._store.search, query, k=3)
        if not results:
            return "No relevant passages found."
        return "\n\n".join(
            f"[{r.document_id}] {r.document_title}: {r.text.strip()}" for r in results
        )

    async def _ticket_lookup(self, args: dict[str, Any]) -> str:
        ticket_id = str(args.get("ticket_id", "")).strip()
        ticket = next((t for t in self._corpus.tickets if t.id == ticket_id), None)
        if ticket is None:
            return f"Error: ticket {ticket_id!r} not found."
        return (
            f"Ticket {ticket.id}: {ticket.title}\n"
            f"Status: {ticket.status.value}\n"
            f"Priority: {ticket.priority.value}\n"
            f"Requester: {ticket.requester}\n"
            f"Description: {ticket.description}"
        )

    async def _calculator(self, args: dict[str, Any]) -> str:
        expression = str(args.get("expression", "")).strip()
        try:
            value = _safe_eval(expression)
        except (ValueError, ZeroDivisionError, SyntaxError) as exc:
            return f"Error: {exc}"
        return str(value)

    # -- write tools (CB-03) -------------------------------------------------
    # These mutate the in-memory corpus — the project's stand-in for an
    # external ticket system. The team graph never calls them directly; it
    # routes them through the approval gate first.

    def _find_ticket_index(self, ticket_id: str) -> int | None:
        for i, t in enumerate(self._corpus.tickets):
            if t.id == ticket_id:
                return i
        return None

    async def _update_ticket_status(self, args: dict[str, Any]) -> str:
        ticket_id = str(args.get("ticket_id", "")).strip()
        status_raw = str(args.get("status", "")).strip().lower()
        idx = self._find_ticket_index(ticket_id)
        if idx is None:
            return f"Error: ticket {ticket_id!r} not found."
        try:
            status = TicketStatus(status_raw)
        except ValueError:
            valid = ", ".join(s.value for s in TicketStatus)
            return f"Error: unknown status {status_raw!r}. Valid: {valid}."
        ticket = self._corpus.tickets[idx]
        try:
            updated = ticket.transition_to(status)
        except Exception as exc:
            return f"Error: {exc}"
        self._corpus.tickets[idx] = updated
        return f"Ticket {ticket_id} status updated: {ticket.status.value} → {status.value}."

    async def _add_ticket_note(self, args: dict[str, Any]) -> str:
        ticket_id = str(args.get("ticket_id", "")).strip()
        note = str(args.get("note", "")).strip()
        idx = self._find_ticket_index(ticket_id)
        if idx is None:
            return f"Error: ticket {ticket_id!r} not found."
        if not note:
            return "Error: empty note."
        ticket = self._corpus.tickets[idx]
        updated = ticket.model_copy(
            update={"description": f"{ticket.description}\n\n[Note] {note}".strip()}
        )
        self._corpus.tickets[idx] = updated
        return f"Note added to ticket {ticket_id}."


# -- safe arithmetic evaluator ---------------------------------------------

_BIN_OPS: dict[type[ast.operator], Callable[[float, float], float]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY_OPS: dict[type[ast.unaryop], Callable[[float], float]] = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}
_MAX_POW = 1000


def _safe_eval(expression: str) -> float:
    """Evaluate a numeric expression with only + - * / % ** and parentheses."""
    tree = ast.parse(expression, mode="eval")
    return float(_eval_node(tree.body))


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _BIN_OPS:
        left = _eval_node(node.left)
        right = _eval_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(right) > _MAX_POW:
            raise ValueError("exponent too large")
        return float(_BIN_OPS[type(node.op)](left, right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY_OPS:
        return float(_UNARY_OPS[type(node.op)](_eval_node(node.operand)))
    raise ValueError(f"unsupported expression element: {type(node).__name__}")
