"""Sales Ops Research Agent v2: a LangGraph state machine (Day 15).

The hand-written ReAct loop becomes an explicit graph: state, nodes, and
conditional edges are all visible. A ``MemorySaver`` checkpointer persists
state after every node so a run can be interrupted and resumed from the last
checkpoint — demonstrated by the ``confirm`` node, which pauses for human
approval of the proposed answer.
"""

import json
from collections.abc import AsyncIterator
from typing import Any, TypedDict

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import START, StateGraph
from langgraph.types import interrupt

from sales_ops.agent.models import AgentStep
from sales_ops.agent.react import _ACTION_INPUT_RE, _ACTION_RE, _FINAL_RE, _thought
from sales_ops.agent.tools import AgentTools
from sales_ops.ingest.settings import Settings
from sales_ops.llm import LLMClient
from sales_ops.llm.telemetry import TelemetryStore

_SYSTEM = """You are Sales Ops Research Agent, a sales research copilot with tools. \
Solve the user's question by reasoning step by step.

Available tools:
{tools}

Each turn, reply with EXACTLY one of:

Thought: <your reasoning>
Action: <tool_name>
Action Input: <json object or plain text>

or, when you have enough information:

Thought: <your reasoning>
Final Answer: <concise answer>

Rules:
- Use only the tools listed. Never invent tool names.
- Keep Action Input minimal (a JSON object matching the tool's parameters).
- If a tool returns an error, try a different approach or give a Final Answer.
- Do not repeat the same action with the same input."""

_MAX_CONSECUTIVE_FAILURES = 2


class AgentState(TypedDict, total=False):
    """The graph's shared state — every node reads and updates parts of it."""

    question: str
    observations: list[str]
    steps: list[dict[str, Any]]
    llm_calls: int
    cost_before: float
    pending_action: dict[str, Any] | None
    consecutive_failures: int
    answer: str | None
    terminated_reason: str | None
    thread_id: str
    _tool_ok: bool


def _step_dict(step: AgentStep) -> dict[str, Any]:
    return {
        "step": step.step,
        "thought": step.thought,
        "action": step.action,
        "action_input": step.action_input,
        "observation": step.observation,
        "error": step.error,
    }


def build_agent_graph(
    llm_client: LLMClient,
    tools: AgentTools,
    settings: Settings,
    *,
    max_steps: int = 6,
    max_cost_usd: float | None = None,
    telemetry: TelemetryStore | None = None,
    checkpointer: MemorySaver | None = None,
) -> Any:
    """Compile the agent state graph.

    Nodes: ``think`` (LLM → parse), ``act`` (tool exec), ``retry`` (failure
    branch), ``confirm`` (interrupt for approval), ``finish`` (terminate).
    Edges: think → act | confirm | think(retry) | finish; act → think |
    retry; retry → think | finish.
    """
    system = _SYSTEM.replace("{tools}", tools.describe())

    def total_cost() -> float:
        if telemetry is None:
            return 0.0
        return sum(r.cost_usd for r in telemetry.records)

    def build_prompt(state: AgentState) -> str:
        observations = state.get("observations") or []
        history = "\n\n".join(observations) if observations else "(none yet)"
        return (
            f"{system}\n\n"
            f"Question: {state['question']}\n\n"
            f"Observations so far:\n{history}\n\n"
            "What is your next Thought/Action or Final Answer?"
        )

    # -- nodes ---------------------------------------------------------------

    async def think(state: AgentState) -> dict[str, Any]:
        """Call the LLM and parse its Thought/Action or Final Answer."""
        llm_calls = state.get("llm_calls", 0)
        cost_before = state.get("cost_before", 0.0)
        # Budget guards — terminate before spending more.
        if llm_calls >= max_steps:
            return {
                "terminated_reason": "max_steps",
                "answer": "I reached the maximum number of steps without a final answer.",
            }
        if max_cost_usd is not None and total_cost() - cost_before >= max_cost_usd:
            return {
                "terminated_reason": "cost_cap",
                "answer": "I stopped because the run reached its cost budget.",
            }
        try:
            raw = await llm_client.complete_text(build_prompt(state))
        except Exception as exc:
            return {
                "terminated_reason": "llm_error",
                "answer": f"I couldn't complete the request: {exc}",
            }
        llm_calls += 1
        step_no = llm_calls
        thought = _thought(raw)

        final = _FINAL_RE.search(raw)
        if final:
            answer = final.group(1).strip()
            steps = list(state.get("steps") or [])
            steps.append(
                _step_dict(
                    AgentStep(
                        step=step_no,
                        thought=thought,
                        action="final_answer",
                        action_input="",
                        observation="",
                    )
                )
            )
            return {
                "llm_calls": llm_calls,
                "steps": steps,
                "answer": answer,
                "pending_action": None,
            }

        action_match = _ACTION_RE.search(raw)
        if not action_match:
            observations = list(state.get("observations") or [])
            observations.append(
                "Error: your last reply was not in the required format. "
                "Reply with Thought/Action/Action Input or Final Answer."
            )
            steps = list(state.get("steps") or [])
            steps.append(
                _step_dict(
                    AgentStep(
                        step=step_no,
                        thought=thought,
                        action="unparseable",
                        action_input="",
                        observation=observations[-1],
                        error="unparseable llm output",
                    )
                )
            )
            return {
                "llm_calls": llm_calls,
                "steps": steps,
                "observations": observations,
                "pending_action": None,
            }

        tool_name = action_match.group(1)
        action_input = _parse_action_input(raw, tool_name, tools)
        steps = list(state.get("steps") or [])
        steps.append(
            _step_dict(
                AgentStep(
                    step=step_no,
                    thought=thought,
                    action=tool_name,
                    action_input=json.dumps(action_input, default=str)[:500],
                    observation="",  # filled in by act/retry
                )
            )
        )
        return {
            "llm_calls": llm_calls,
            "steps": steps,
            "pending_action": {"name": tool_name, "input": action_input},
        }

    async def act(state: AgentState) -> dict[str, Any]:
        """Execute the pending tool call and record the observation."""
        pending = state.get("pending_action") or {}
        name = str(pending.get("name", ""))
        args = pending.get("input") or {}
        tool = tools.get(name)
        if tool is None:
            observation = f"Error: unknown tool {name!r}."
            ok = False
        else:
            try:
                observation = await tool.func(args)
                ok = True
            except Exception as exc:  # tools never raise, but guard anyway
                observation = f"Error: tool {name} failed: {exc}"
                ok = False
        observations = list(state.get("observations") or [])
        observations.append(f"Observation: {observation}")
        steps = list(state.get("steps") or [])
        if steps:
            last = dict(steps[-1])
            last["observation"] = observation[:1000]
            if not ok:
                last["error"] = observation[:200]
            steps[-1] = last
        return {
            "observations": observations,
            "steps": steps,
            "pending_action": None,
            "_tool_ok": ok,
        }

    async def retry(state: AgentState) -> dict[str, Any]:
        """Failure branch: count consecutive failures; terminate if stuck."""
        failures = state.get("consecutive_failures", 0) + 1
        if failures >= _MAX_CONSECUTIVE_FAILURES:
            return {
                "consecutive_failures": failures,
                "terminated_reason": "tool_failures",
                "answer": "I couldn't complete the request after repeated tool failures.",
            }
        return {"consecutive_failures": failures}

    async def confirm(state: AgentState) -> dict[str, Any]:
        """Interrupt for human approval of the proposed answer (resumable)."""
        decision = interrupt(
            {
                "type": "approval",
                "answer": state.get("answer"),
                "steps": state.get("steps") or [],
            }
        )
        if decision == "approve":
            return {"terminated_reason": "final_answer"}
        # Rejected — send the agent back to think with feedback.
        observations = list(state.get("observations") or [])
        observations.append("Observation: the user rejected your proposed answer. Try again.")
        return {
            "terminated_reason": None,
            "answer": None,
            "observations": observations,
        }

    def finish(state: AgentState) -> dict[str, Any]:
        """Terminal node — nothing to do; state already holds the result."""
        return {}

    # -- routing -------------------------------------------------------------

    def route_after_think(state: AgentState) -> str:
        if state.get("terminated_reason"):
            return "finish"
        if state.get("answer") is not None:
            return "confirm"
        if state.get("pending_action"):
            return "act"
        return "think"  # unparseable → retry the LLM call

    def route_after_act(state: AgentState) -> str:
        return "think" if state.get("_tool_ok", True) else "retry"

    def route_after_retry(state: AgentState) -> str:
        return "finish" if state.get("terminated_reason") else "think"

    # -- graph ----------------------------------------------------------------

    graph = StateGraph(AgentState)
    graph.add_node("think", think)
    graph.add_node("act", act)
    graph.add_node("retry", retry)
    graph.add_node("confirm", confirm)
    graph.add_node("finish", finish)

    graph.add_edge(START, "think")
    graph.add_conditional_edges("think", route_after_think)
    graph.add_conditional_edges("act", route_after_act)
    graph.add_conditional_edges("retry", route_after_retry)
    # confirm routes via interrupt resume: approve → finish, reject → think.
    graph.add_conditional_edges(
        "confirm",
        lambda s: "finish" if s.get("terminated_reason") else "think",
    )

    return graph.compile(checkpointer=checkpointer)


def _parse_action_input(raw: str, tool_name: str, tools: AgentTools) -> dict[str, Any]:
    match = _ACTION_INPUT_RE.search(raw)
    if not match:
        return {}
    text = match.group(1).strip()
    text = text.split("\nObservation:")[0].strip()
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
        return {"value": parsed}
    except json.JSONDecodeError:
        pass
    tool = tools.get(tool_name)
    if tool is not None:
        required = tool.parameters.get("required", [])
        if len(required) == 1:
            return {required[0]: text}
    return {"input": text}


async def stream_graph_events(
    graph: Any,
    question: str,
    *,
    thread_id: str,
    max_steps: int = 6,
    telemetry: TelemetryStore | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Stream node-level updates from the graph as they happen.

    Yields ``{"type": "node", "node": name, "data": state_delta}`` for each
    completed node, ``{"type": "interrupt", ...}`` when the graph pauses for
    approval, and a final ``{"type": "done", "result": {...}}``.
    """
    config = {"configurable": {"thread_id": thread_id}}
    cost_before = sum(r.cost_usd for r in telemetry.records) if telemetry is not None else 0.0
    initial: AgentState = {
        "question": question,
        "observations": [],
        "steps": [],
        "llm_calls": 0,
        "cost_before": cost_before,
        "pending_action": None,
        "consecutive_failures": 0,
        "answer": None,
        "terminated_reason": None,
        "thread_id": thread_id,
    }
    final_state: AgentState | None = None
    interrupted = False
    async for chunk in graph.astream(initial, config, stream_mode="updates"):
        for node_name, delta in chunk.items():
            if node_name == "__interrupt__":
                interrupted = True
                items = delta if isinstance(delta, (list, tuple)) else [delta]
                for item in items:
                    yield {
                        "type": "interrupt",
                        "thread_id": thread_id,
                        "payload": getattr(item, "value", item),
                    }
                continue
            yield {"type": "node", "node": node_name, "data": delta}
            final_state = {**(final_state or {}), **delta}
    if interrupted:
        return
    state = final_state or {}
    steps = state.get("steps") or []
    reason = state.get("terminated_reason") or "final_answer"
    total_cost = (
        sum(r.cost_usd for r in telemetry.records) - cost_before if telemetry is not None else 0.0
    )
    yield {
        "type": "done",
        "result": {
            "answer": state.get("answer") or "",
            "steps": steps,
            "terminated_reason": reason,
            "llm_calls": state.get("llm_calls", 0),
            "total_cost_usd": total_cost,
        },
    }
