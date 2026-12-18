"""Data models for the ReAct agent's decision log and result."""

from dataclasses import dataclass, field


@dataclass(frozen=True)
class AgentStep:
    """One reason → act → observe cycle, recorded for diagnosis."""

    step: int
    thought: str
    action: str
    action_input: str
    observation: str
    error: str | None = None


@dataclass(frozen=True)
class AgentResult:
    """The agent's final answer plus its full decision log."""

    answer: str
    steps: list[AgentStep] = field(default_factory=list)
    terminated_reason: str = "final_answer"
    llm_calls: int = 0
    total_cost_usd: float = 0.0
