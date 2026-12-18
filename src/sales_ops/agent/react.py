"""Hand-written ReAct reason → act → observe loop (Day 14).

No framework: the loop is explicit so every failure mode is visible and
guarded — a step budget, termination rules, a cost guard, and a full decision
log. The LLM is asked for a structured block each turn:

    Thought: <reasoning>
    Action: <tool_name>
    Action Input: <json-or-text>

or, when done:

    Thought: <reasoning>
    Final Answer: <answer>
"""

import json
import re
from collections.abc import AsyncIterator
from typing import Any

from sales_ops.agent.models import AgentResult, AgentStep
from sales_ops.agent.tools import AgentTools
from sales_ops.ingest.settings import Settings
from sales_ops.llm import LLMClient
from sales_ops.llm.telemetry import TelemetryStore

_ACTION_RE = re.compile(r"Action:\s*([A-Za-z_][A-Za-z0-9_]*)", re.IGNORECASE)
_ACTION_INPUT_RE = re.compile(r"Action Input:\s*(.+)", re.IGNORECASE | re.DOTALL)
_FINAL_RE = re.compile(r"Final Answer:\s*(.+)", re.IGNORECASE | re.DOTALL)
_THOUGHT_RE = re.compile(
    r"Thought:\s*(.+?)(?=\n\s*(?:Action|Final Answer)\s*:|\Z)", re.IGNORECASE | re.DOTALL
)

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


class ReActAgent:
    """A bounded ReAct agent over Sales Ops Research's tools."""

    def __init__(
        self,
        llm_client: LLMClient,
        tools: AgentTools,
        settings: Settings,
        *,
        max_steps: int = 6,
        max_cost_usd: float | None = None,
        telemetry: TelemetryStore | None = None,
    ) -> None:
        self._llm = llm_client
        self._tools = tools
        self._settings = settings
        self._max_steps = max_steps
        self._max_cost_usd = max_cost_usd
        self._telemetry = telemetry
        self._system = _SYSTEM.replace("{tools}", tools.describe())

    # -- public API ---------------------------------------------------------

    async def run(self, question: str) -> AgentResult:
        """Run the loop to completion and return the answer + decision log."""
        events = self._iterate(question)
        result: AgentResult | None = None
        async for event in events:
            if event["type"] == "done":
                result = event["result"]
        assert result is not None
        return result

    async def run_stream(self, question: str) -> AsyncIterator[dict[str, Any]]:
        """Stream reasoning events, then a final ``done`` event."""
        async for event in self._iterate(question):
            yield event

    # -- the loop -----------------------------------------------------------

    async def _iterate(self, question: str) -> AsyncIterator[dict[str, Any]]:
        observations: list[str] = []
        steps: list[AgentStep] = []
        llm_calls = 0
        cost_before = self._total_cost()

        for step_no in range(1, self._max_steps + 1):
            # Cost guard: stop before spending beyond the budget.
            if (
                self._max_cost_usd is not None
                and self._total_cost() - cost_before >= self._max_cost_usd
            ):
                yield self._done(
                    "I stopped because the run reached its cost budget.",
                    steps,
                    "cost_cap",
                    llm_calls,
                    cost_before,
                )
                return

            prompt = self._build_prompt(question, observations)
            try:
                raw = await self._llm.complete_text(prompt)
            except Exception as exc:  # LLM errors terminate the run honestly.
                yield self._done(
                    f"I couldn't complete the request: {exc}",
                    steps,
                    "llm_error",
                    llm_calls,
                    cost_before,
                )
                return
            llm_calls += 1
            yield {"type": "llm_output", "step": step_no, "text": raw}

            final = _FINAL_RE.search(raw)
            if final:
                answer = final.group(1).strip()
                thought = _thought(raw)
                steps.append(
                    AgentStep(
                        step=step_no,
                        thought=thought,
                        action="final_answer",
                        action_input="",
                        observation="",
                    )
                )
                yield self._done(answer, steps, "final_answer", llm_calls, cost_before)
                return

            action_match = _ACTION_RE.search(raw)
            if not action_match:
                # Unparseable output — give the model one more chance via a
                # corrective observation, else terminate.
                observations.append(
                    "Error: your last reply was not in the required format. "
                    "Reply with Thought/Action/Action Input or Final Answer."
                )
                steps.append(
                    AgentStep(
                        step=step_no,
                        thought=_thought(raw),
                        action="unparseable",
                        action_input="",
                        observation=observations[-1],
                        error="unparseable llm output",
                    )
                )
                continue

            tool_name = action_match.group(1)
            action_input = self._parse_action_input(raw, tool_name)
            tool = self._tools.get(tool_name)
            if tool is None:
                observation = f"Error: unknown tool {tool_name!r}."
            else:
                try:
                    observation = await tool.func(action_input)
                except Exception as exc:  # tools never raise, but guard anyway
                    observation = f"Error: tool {tool_name} failed: {exc}"
            observations.append(f"Observation: {observation}")
            step = AgentStep(
                step=step_no,
                thought=_thought(raw),
                action=tool_name,
                action_input=json.dumps(action_input, default=str)[:500],
                observation=observation[:1000],
            )
            steps.append(step)
            yield {"type": "step", "step": step_no, "data": _step_dict(step)}

        yield self._done(
            "I reached the maximum number of steps without a final answer.",
            steps,
            "max_steps",
            llm_calls,
            cost_before,
        )

    # -- helpers ------------------------------------------------------------

    def _build_prompt(self, question: str, observations: list[str]) -> str:
        history = "\n\n".join(observations) if observations else "(none yet)"
        return (
            f"{self._system}\n\n"
            f"Question: {question}\n\n"
            f"Observations so far:\n{history}\n\n"
            "What is your next Thought/Action or Final Answer?"
        )

    def _parse_action_input(self, raw: str, tool_name: str) -> dict[str, Any]:
        match = _ACTION_INPUT_RE.search(raw)
        if not match:
            return {}
        text = match.group(1).strip()
        # Action Input may be followed by nothing else in our format; trim at
        # a trailing "Observation:" if the model echoed one.
        text = text.split("\nObservation:")[0].strip()
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
            return {"value": parsed}
        except json.JSONDecodeError:
            pass
        # Plain text: map to the tool's single required parameter.
        tool = self._tools.get(tool_name)
        if tool is not None:
            required = tool.parameters.get("required", [])
            if len(required) == 1:
                return {required[0]: text}
        return {"input": text}

    def _total_cost(self) -> float:
        if self._telemetry is None:
            return 0.0
        return sum(r.cost_usd for r in self._telemetry.records)

    def _done(
        self,
        answer: str,
        steps: list[AgentStep],
        reason: str,
        llm_calls: int,
        cost_before: float,
    ) -> dict[str, Any]:
        result = AgentResult(
            answer=answer,
            steps=steps,
            terminated_reason=reason,
            llm_calls=llm_calls,
            total_cost_usd=self._total_cost() - cost_before,
        )
        return {
            "type": "done",
            "result": result,
            "answer": answer,
            "terminated_reason": reason,
            "steps": [_step_dict(s) for s in steps],
            "llm_calls": llm_calls,
            "total_cost_usd": result.total_cost_usd,
        }


def _thought(raw: str) -> str:
    match = _THOUGHT_RE.search(raw)
    return match.group(1).strip() if match else ""


def _step_dict(step: AgentStep) -> dict[str, Any]:
    return {
        "step": step.step,
        "thought": step.thought,
        "action": step.action,
        "action_input": step.action_input,
        "observation": step.observation,
        "error": step.error,
    }
