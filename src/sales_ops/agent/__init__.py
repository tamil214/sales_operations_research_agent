"""Agent v1: a bounded, hand-written ReAct loop (Day 14).

No framework — the reason → act → observe cycle is written explicitly so the
failure modes (runaway loops, unbounded cost, silent tool errors) are visible
and guarded: step budget, termination rules, cost guard, and a full decision
log.
"""

from sales_ops.agent.models import AgentResult, AgentStep
from sales_ops.agent.react import ReActAgent
from sales_ops.agent.tools import AgentTools

__all__ = ["AgentResult", "AgentStep", "AgentTools", "ReActAgent"]
