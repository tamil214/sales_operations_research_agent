"""Sales Ops Research v3: supervisor + specialists with an approval gate (Day 16).

One agent is not always enough. This graph splits work across three
specialists coordinated by a supervisor, all sharing one state:

- **supervisor** — routes each turn to ``researcher``, ``resolver``,
  ``writer``, or ``finish`` based on the shared context.
- **researcher** — read-only ReAct loop (knowledge_search, ticket_lookup,
  calculator); appends findings to shared state.
- **resolver** — ReAct loop with read tools *and* the consequential write
  tools. A write action never executes directly: it is parked in
  ``pending_write`` and routed through ``approve_write``, which ``interrupt()``
  s for a human decision. Approve → ``execute_write``; reject → back to the
  supervisor with a rejection observation.
- **writer** — composes the final answer from findings + resolution.

The ``MemorySaver`` checkpointer makes the approval pause resumable: the run
survives indefinitely while it waits for a human.
"""

import json
import re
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

_SUPERVISOR_SYSTEM = """You are the Sales Ops Research supervisor. A user asked a question \
and a team of specialists will help answer it.

Specialists:
- researcher: gathers facts from the knowledge base and tickets (read-only).
- resolver: investigates and can change ticket state (status, notes) — writes \
need human approval.
- writer: composes the final user-facing answer from the team's findings.

Shared context so far:
{context}

Decide the NEXT specialist. Reply with EXACTLY one line:

Route: researcher
Route: resolver
Route: writer
Route: done

Rules:
- Start with researcher unless the context already has findings.
- Use resolver when the task needs ticket changes or deeper investigation.
- Use writer once there is enough material for a final answer.
- Use done only when the answer is complete."""

_SPECIALIST_SYSTEM = """You are the {role} specialist on the Sales Ops Research team.

Team question: {question}

Findings gathered so far:
{findings}

Your role: {role_description}

Available tools:
{tools}

Each turn, reply with EXACTLY one of:

Thought: <your reasoning>
Action: <tool_name>
Action Input: <json object or plain text>

or, when your part is complete:

Thought: <your reasoning>
Final Answer: <your findings or result>

Rules:
- Use only the tools listed. Never invent tool names.
- Keep Action Input minimal.
- If a tool returns an error, try a different approach or give a Final Answer.
- Do not repeat the same action with the same input."""

_ROLE_DESCRIPTIONS = {
    "researcher": (
        "Gather facts relevant to the question using read-only tools. Report concise findings."
    ),
    "resolver": (
        "Investigate the question and, when justified, change ticket state "
        "with the write tools. Write actions are reviewed by a human before "
        "they execute — propose them only when clearly needed."
    ),
}

_WRITER_SYSTEM = """You are the Writer specialist on the Sales Ops Research team. Compose \
the final answer to the user's question from the team's shared findings.

Team question: {question}

Findings:
{findings}

Resolution notes:
{resolution}

Reply with EXACTLY:

Thought: <brief reasoning>
Final Answer: <the complete user-facing answer>"""

_ROUTE_RE = re.compile(r"Route:\s*([A-Za-z_]+)", re.IGNORECASE)

_MAX_INNER_STEPS = 3


class TeamState(TypedDict, total=False):
    """Shared state for the whole team — every node reads and updates it."""

    question: str
    route: str | None
    findings: list[str]
    resolution: list[str]
    observations: list[str]
    steps: list[dict[str, Any]]
    llm_calls: int
    cost_before: float
    pending_action: dict[str, Any] | None
    pending_write: dict[str, Any] | None
    answer: str | None
    terminated_reason: str | None
    thread_id: str


def _step_dict(step: AgentStep, agent: str) -> dict[str, Any]:
    return {
        "step": step.step,
        "agent": agent,
        "thought": step.thought,
        "action": step.action,
        "action_input": step.action_input,
        "observation": step.observation,
        "error": step.error,
    }


def build_team_graph(
    llm_client: LLMClient,
    tools: AgentTools,
    settings: Settings,
    *,
    max_steps: int = 12,
    max_cost_usd: float | None = None,
    telemetry: TelemetryStore | None = None,
    checkpointer: MemorySaver | None = None,
) -> Any:
    """Compile the supervisor + specialists graph.

    Nodes: ``supervisor``, ``researcher``, ``resolver``, ``approve_write``,
    ``execute_write``, ``writer``, ``finish``.
    """
    read_tools = tools.only(["knowledge_search", "ticket_lookup", "calculator"])
    resolver_tools = tools.only(
        ["knowledge_search", "ticket_lookup", "calculator"] + sorted(tools.write_tool_names)
    )
    write_names = tools.write_tool_names

    def total_cost() -> float:
        if telemetry is None:
            return 0.0
        return sum(r.cost_usd for r in telemetry.records)

    def budget_exceeded(llm_calls: int, cost_before: float) -> str | None:
        """Return a termination reason if a budget guard trips, else None."""
        if llm_calls >= max_steps:
            return "max_steps"
        if max_cost_usd is not None and total_cost() - cost_before >= max_cost_usd:
            return "cost_cap"
        return None

    def context_summary(state: TeamState) -> str:
        findings = state.get("findings") or []
        resolution = state.get("resolution") or []
        parts = [f"Question: {state.get('question', '')}"]
        if findings:
            parts.append("Findings:\n" + "\n".join(f"- {f}" for f in findings))
        if resolution:
            parts.append("Resolution notes:\n" + "\n".join(f"- {r}" for r in resolution))
        return "\n\n".join(parts)

    async def llm_call(prompt: str) -> str:
        return await llm_client.complete_text(prompt)

    # -- nodes ---------------------------------------------------------------

    async def supervisor(state: TeamState) -> dict[str, Any]:
        """Decide which specialist runs next."""
        reason = budget_exceeded(state.get("llm_calls", 0), state.get("cost_before", 0.0))
        if reason is not None:
            return {
                "terminated_reason": reason,
                "answer": state.get("answer")
                or "I reached the team's step budget before finishing.",
                "route": "finish",
            }
        prompt = _SUPERVISOR_SYSTEM.replace("{context}", context_summary(state))
        try:
            raw = await llm_call(prompt)
        except Exception as exc:
            return {
                "terminated_reason": "llm_error",
                "answer": f"I couldn't complete the request: {exc}",
                "route": "finish",
            }
        llm_calls = state.get("llm_calls", 0) + 1
        steps = list(state.get("steps") or [])
        steps.append(
            _step_dict(
                AgentStep(
                    step=llm_calls,
                    thought=_thought(raw),
                    action="route",
                    action_input="",
                    observation=raw.strip()[:500],
                ),
                "supervisor",
            )
        )
        match = _ROUTE_RE.search(raw)
        route = match.group(1).lower() if match else "researcher"
        if route not in {"researcher", "resolver", "writer", "done", "finish"}:
            route = "researcher"
        if route == "done":
            route = "finish"
        return {"llm_calls": llm_calls, "steps": steps, "route": route}

    async def _specialist(state: TeamState, role: str, scoped: AgentTools) -> dict[str, Any]:
        """Run a bounded ReAct loop for one specialist over shared state."""
        observations = list(state.get("observations") or [])
        steps = list(state.get("steps") or [])
        findings = list(state.get("findings") or [])
        resolution = list(state.get("resolution") or [])
        llm_calls = state.get("llm_calls", 0)
        step_no = llm_calls

        system = _SPECIALIST_SYSTEM.replace("{role}", role)
        system = system.replace("{role_description}", _ROLE_DESCRIPTIONS[role])
        system = system.replace("{question}", state.get("question", ""))
        system = system.replace("{findings}", "\n".join(findings) if findings else "(none yet)")
        system = system.replace("{tools}", scoped.describe())

        for _ in range(_MAX_INNER_STEPS):
            reason = budget_exceeded(llm_calls, state.get("cost_before", 0.0))
            if reason is not None:
                return {
                    "llm_calls": llm_calls,
                    "steps": steps,
                    "observations": observations,
                    "findings": findings,
                    "resolution": resolution,
                    "terminated_reason": reason,
                    "answer": "I reached the team's step budget before finishing.",
                }
            history = "\n\n".join(observations) if observations else "(none yet)"
            prompt = (
                f"{system}\n\nObservations so far:\n{history}\n\n"
                "What is your next Thought/Action or Final Answer?"
            )
            try:
                raw = await llm_call(prompt)
            except Exception as exc:
                return {
                    "llm_calls": llm_calls,
                    "steps": steps,
                    "observations": observations,
                    "findings": findings,
                    "resolution": resolution,
                    "terminated_reason": "llm_error",
                    "answer": f"I couldn't complete the request: {exc}",
                }
            llm_calls += 1
            step_no += 1
            thought = _thought(raw)

            final = _FINAL_RE.search(raw)
            if final:
                text = final.group(1).strip()
                steps.append(
                    _step_dict(
                        AgentStep(
                            step=step_no,
                            thought=thought,
                            action="final_answer",
                            action_input="",
                            observation="",
                        ),
                        role,
                    )
                )
                if role == "researcher":
                    findings.append(text)
                else:
                    resolution.append(text)
                return {
                    "llm_calls": llm_calls,
                    "steps": steps,
                    "observations": observations,
                    "findings": findings,
                    "resolution": resolution,
                }

            action_match = _ACTION_RE.search(raw)
            if not action_match:
                observations.append(
                    "Error: your last reply was not in the required format. "
                    "Reply with Thought/Action/Action Input or Final Answer."
                )
                steps.append(
                    _step_dict(
                        AgentStep(
                            step=step_no,
                            thought=thought,
                            action="unparseable",
                            action_input="",
                            observation=observations[-1],
                            error="unparseable llm output",
                        ),
                        role,
                    )
                )
                continue

            tool_name = action_match.group(1)
            action_input = _parse_action_input(raw, tool_name, scoped)
            steps.append(
                _step_dict(
                    AgentStep(
                        step=step_no,
                        thought=thought,
                        action=tool_name,
                        action_input=json.dumps(action_input, default=str)[:500],
                        observation="",
                    ),
                    role,
                )
            )

            # Consequential write? Park it for the approval gate — never
            # execute inside the specialist. Only tools in this specialist's
            # scoped set can be gated; others fall through to "unknown tool".
            if tool_name in write_names and scoped.get(tool_name) is not None:
                return {
                    "llm_calls": llm_calls,
                    "steps": steps,
                    "observations": observations,
                    "findings": findings,
                    "resolution": resolution,
                    "pending_write": {
                        "name": tool_name,
                        "input": action_input,
                        "reason": thought,
                    },
                }

            tool = scoped.get(tool_name)
            if tool is None:
                observation = f"Error: unknown tool {tool_name!r}."
            else:
                try:
                    observation = await tool.func(action_input)
                except Exception as exc:  # tools never raise, but guard anyway
                    observation = f"Error: tool {tool_name} failed: {exc}"
            observations.append(f"Observation: {observation}")
            if steps:
                last = dict(steps[-1])
                last["observation"] = observation[:1000]
                steps[-1] = last

        # Inner budget exhausted — report what we have.
        text = f"{role} completed its investigation budget."
        if role == "researcher":
            findings.append(text)
        else:
            resolution.append(text)
        return {
            "llm_calls": llm_calls,
            "steps": steps,
            "observations": observations,
            "findings": findings,
            "resolution": resolution,
        }

    async def researcher(state: TeamState) -> dict[str, Any]:
        return await _specialist(state, "researcher", read_tools)

    async def resolver(state: TeamState) -> dict[str, Any]:
        return await _specialist(state, "resolver", resolver_tools)

    async def approve_write(state: TeamState) -> dict[str, Any]:
        """Human approval gate — pauses the run until a decision arrives."""
        pending = state.get("pending_write") or {}
        decision = interrupt(
            {
                "type": "write_approval",
                "tool": pending.get("name"),
                "args": pending.get("input") or {},
                "reason": pending.get("reason") or "",
                "question": state.get("question"),
            }
        )
        if decision == "approve":
            return {"route": "execute_write"}
        # Rejected — record it and let the supervisor decide what next.
        observations = list(state.get("observations") or [])
        observations.append(
            f"Observation: the user REJECTED the proposed write "
            f"{pending.get('name')}({json.dumps(pending.get('input') or {})}). "
            "Do not propose it again; find another way or report the blocker."
        )
        return {
            "route": "supervisor",
            "pending_write": None,
            "observations": observations,
        }

    async def execute_write(state: TeamState) -> dict[str, Any]:
        """Run the approved write tool and record the observation."""
        pending = state.get("pending_write") or {}
        name = str(pending.get("name", ""))
        args = pending.get("input") or {}
        tool = tools.get(name)
        if tool is None:
            observation = f"Error: unknown tool {name!r}."
        else:
            try:
                observation = await tool.func(args)
            except Exception as exc:
                observation = f"Error: tool {name} failed: {exc}"
        observations = list(state.get("observations") or [])
        observations.append(f"Observation: {observation}")
        steps = list(state.get("steps") or [])
        steps.append(
            _step_dict(
                AgentStep(
                    step=state.get("llm_calls", 0),
                    thought="human-approved write",
                    action=name,
                    action_input=json.dumps(args, default=str)[:500],
                    observation=observation[:1000],
                ),
                "resolver",
            )
        )
        resolution = list(state.get("resolution") or [])
        resolution.append(f"Write executed: {name} → {observation}")
        return {
            "route": "supervisor",
            "pending_write": None,
            "observations": observations,
            "steps": steps,
            "resolution": resolution,
        }

    async def writer(state: TeamState) -> dict[str, Any]:
        """Compose the final answer from the team's shared findings."""
        reason = budget_exceeded(state.get("llm_calls", 0), state.get("cost_before", 0.0))
        if reason is not None:
            return {
                "terminated_reason": reason,
                "answer": state.get("answer")
                or "I reached the team's step budget before finishing.",
                "route": "finish",
            }
        findings = state.get("findings") or []
        resolution = state.get("resolution") or []
        prompt = _WRITER_SYSTEM.replace("{question}", state.get("question", ""))
        prompt = prompt.replace("{findings}", "\n".join(findings) if findings else "(none)")
        prompt = prompt.replace("{resolution}", "\n".join(resolution) if resolution else "(none)")
        try:
            raw = await llm_call(prompt)
        except Exception as exc:
            return {
                "terminated_reason": "llm_error",
                "answer": f"I couldn't complete the request: {exc}",
                "route": "finish",
            }
        llm_calls = state.get("llm_calls", 0) + 1
        steps = list(state.get("steps") or [])
        steps.append(
            _step_dict(
                AgentStep(
                    step=llm_calls,
                    thought=_thought(raw),
                    action="compose",
                    action_input="",
                    observation="",
                ),
                "writer",
            )
        )
        final = _FINAL_RE.search(raw)
        answer = final.group(1).strip() if final else raw.strip()
        return {
            "llm_calls": llm_calls,
            "steps": steps,
            "answer": answer,
            "route": "finish",
            "terminated_reason": "final_answer",
        }

    def finish(state: TeamState) -> dict[str, Any]:
        """Terminal node — state already holds the result."""
        return {}

    # -- routing -------------------------------------------------------------

    def route_after_supervisor(state: TeamState) -> str:
        if state.get("terminated_reason"):
            return "finish"
        route = state.get("route") or "researcher"
        return route if route in {"researcher", "resolver", "writer", "finish"} else "researcher"

    def route_after_specialist(state: TeamState) -> str:
        if state.get("terminated_reason"):
            return "finish"
        if state.get("pending_write"):
            return "approve_write"
        return "supervisor"

    # -- graph ----------------------------------------------------------------

    graph = StateGraph(TeamState)
    graph.add_node("supervisor", supervisor)
    graph.add_node("researcher", researcher)
    graph.add_node("resolver", resolver)
    graph.add_node("approve_write", approve_write)
    graph.add_node("execute_write", execute_write)
    graph.add_node("writer", writer)
    graph.add_node("finish", finish)

    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges("supervisor", route_after_supervisor)
    graph.add_conditional_edges("researcher", route_after_specialist)
    graph.add_conditional_edges("resolver", route_after_specialist)
    graph.add_conditional_edges(
        "approve_write",
        lambda s: "execute_write" if s.get("route") == "execute_write" else "supervisor",
    )
    graph.add_edge("execute_write", "supervisor")
    graph.add_edge("writer", "finish")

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


async def stream_team_events(
    graph: Any,
    question: str,
    *,
    thread_id: str,
    max_steps: int = 12,
    telemetry: TelemetryStore | None = None,
) -> AsyncIterator[dict[str, Any]]:
    """Stream node-level updates from the team graph as they happen.

    Yields ``{"type": "node", "node": name, "data": state_delta}`` per node,
    ``{"type": "interrupt", ...}`` when the approval gate pauses the run, and
    a final ``{"type": "done", "result": {...}}``.
    """
    config = {"configurable": {"thread_id": thread_id}}
    cost_before = sum(r.cost_usd for r in telemetry.records) if telemetry is not None else 0.0
    initial: TeamState = {
        "question": question,
        "route": None,
        "findings": [],
        "resolution": [],
        "observations": [],
        "steps": [],
        "llm_calls": 0,
        "cost_before": cost_before,
        "pending_action": None,
        "pending_write": None,
        "answer": None,
        "terminated_reason": None,
        "thread_id": thread_id,
    }
    final_state: TeamState | None = None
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
