"""Golden-set regression harness for Sales Ops Research prompts.

A golden set is a JSON file of cases, each pinning a ``prompt_id`` +
``prompt_version`` so a past result can be reproduced. ``run_golden`` scores
each case on accuracy (against ``expect``), latency, and cost, and returns a
report. Prompt changes are only accepted when the numbers say they are better.
"""

import json
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal, assert_never

from sales_ops.llm.schemas import TicketSummary
from sales_ops.models import Ticket
from sales_ops.prompts.base import get_prompt
from sales_ops.prompts.ticket_summary import ticket_summary_prompt

Task = Literal["ticket_summary", "chat"]


@dataclass(frozen=True)
class GoldenCase:
    """One golden-set case."""

    id: str
    prompt_id: str
    prompt_version: str
    task: Task
    input: dict[str, Any]
    expect: dict[str, Any]
    mock: str | None = None  # canned completion for deterministic test runs


@dataclass
class CaseOutcome:
    """Result of running one case through the LLM."""

    output: TicketSummary | str | None = None
    latency_ms: float = 0.0
    cost_usd: float = 0.0
    error: str | None = None


@dataclass
class CaseResult:
    """Scored result for one case."""

    case_id: str
    prompt_id: str
    prompt_version: str
    task: str
    accuracy: float
    latency_ms: float
    cost_usd: float
    version_mismatch: bool = False
    error: str | None = None


@dataclass
class GoldenReport:
    """Aggregate regression report."""

    cases: list[CaseResult] = field(default_factory=list)

    @property
    def mean_accuracy(self) -> float:
        if not self.cases:
            return 0.0
        return sum(c.accuracy for c in self.cases) / len(self.cases)

    @property
    def total_latency_ms(self) -> float:
        return sum(c.latency_ms for c in self.cases)

    @property
    def total_cost_usd(self) -> float:
        return sum(c.cost_usd for c in self.cases)

    @property
    def version_mismatches(self) -> list[str]:
        return [c.case_id for c in self.cases if c.version_mismatch]

    def to_dict(self) -> dict[str, Any]:
        return {
            "mean_accuracy": round(self.mean_accuracy, 4),
            "total_latency_ms": round(self.total_latency_ms, 2),
            "total_cost_usd": round(self.total_cost_usd, 6),
            "version_mismatches": self.version_mismatches,
            "cases": [
                {
                    "id": c.case_id,
                    "prompt_id": c.prompt_id,
                    "prompt_version": c.prompt_version,
                    "task": c.task,
                    "accuracy": round(c.accuracy, 4),
                    "latency_ms": round(c.latency_ms, 2),
                    "cost_usd": round(c.cost_usd, 6),
                    "version_mismatch": c.version_mismatch,
                    "error": c.error,
                }
                for c in self.cases
            ],
        }


def load_golden(path: str | Path) -> list[GoldenCase]:
    """Load golden cases from a JSON file."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    cases = data["cases"] if isinstance(data, dict) else data
    return [
        GoldenCase(
            id=c["id"],
            prompt_id=c["prompt_id"],
            prompt_version=c["prompt_version"],
            task=c["task"],
            input=c["input"],
            expect=c["expect"],
            mock=c.get("mock"),
        )
        for c in cases
    ]


def render_case_prompt(case: GoldenCase) -> str:
    """Render the user-turn prompt for a case using its pinned prompt version."""
    if case.task == "ticket_summary":
        ticket = Ticket(**case.input)
        return ticket_summary_prompt(ticket)
    if case.task == "chat":
        prompt = get_prompt(case.prompt_id, case.prompt_version)
        return prompt.render(**case.input)
    assert_never(case.task)


def _contains(haystack: str, needle: str) -> bool:
    return needle.lower() in haystack.lower()


def score_ticket_summary(summary: TicketSummary, expect: dict[str, Any]) -> float:
    """Score a structured summary: severity 0.3, category 0.2, entities 0.25, keywords 0.25."""
    score = 0.0
    if expect.get("severity") and summary.severity == expect["severity"]:
        score += 0.3
    if expect.get("category") and summary.category.lower() == str(expect["category"]).lower():
        score += 0.2
    expected_entities = expect.get("entities") or []
    if expected_entities:
        hits = sum(
            1
            for ent in expected_entities
            if any(_contains(out, str(ent)) for out in summary.entities)
        )
        score += 0.25 * (hits / len(expected_entities))
    keywords = expect.get("summary_keywords") or []
    if keywords:
        hits = sum(1 for kw in keywords if _contains(summary.summary, str(kw)))
        score += 0.25 * (hits / len(keywords))
    return score


def score_chat(text: str, expect: dict[str, Any]) -> float:
    """Score a chat answer by keyword coverage."""
    keywords = expect.get("keywords") or []
    if not keywords:
        return 1.0 if text.strip() else 0.0
    hits = sum(1 for kw in keywords if _contains(text, str(kw)))
    return hits / len(keywords)


def score_case(case: GoldenCase, outcome: CaseOutcome) -> float:
    """Score one case outcome against its expectations."""
    if outcome.error or outcome.output is None:
        return 0.0
    if case.task == "ticket_summary" and isinstance(outcome.output, TicketSummary):
        return score_ticket_summary(outcome.output, case.expect)
    if case.task == "chat" and isinstance(outcome.output, str):
        return score_chat(outcome.output, case.expect)
    return 0.0


RunCase = Callable[[GoldenCase, str], Awaitable[CaseOutcome]]


async def run_golden(cases: list[GoldenCase], run_case: RunCase) -> GoldenReport:
    """Run every case through ``run_case`` and score it.

    ``run_case(case, rendered_prompt)`` returns a :class:`CaseOutcome`.
    """
    report = GoldenReport()
    for case in cases:
        latest = get_prompt(case.prompt_id)
        version_mismatch = latest.version != case.prompt_version
        try:
            prompt = render_case_prompt(case)
        except Exception as exc:  # noqa: BLE001 - report, don't crash the run
            report.cases.append(
                CaseResult(
                    case_id=case.id,
                    prompt_id=case.prompt_id,
                    prompt_version=case.prompt_version,
                    task=case.task,
                    accuracy=0.0,
                    latency_ms=0.0,
                    cost_usd=0.0,
                    version_mismatch=version_mismatch,
                    error=f"render failed: {exc}",
                )
            )
            continue
        outcome = await run_case(case, prompt)
        report.cases.append(
            CaseResult(
                case_id=case.id,
                prompt_id=case.prompt_id,
                prompt_version=case.prompt_version,
                task=case.task,
                accuracy=score_case(case, outcome),
                latency_ms=outcome.latency_ms,
                cost_usd=outcome.cost_usd,
                version_mismatch=version_mismatch,
                error=outcome.error,
            )
        )
    return report
