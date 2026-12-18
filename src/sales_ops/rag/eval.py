"""Evaluation harness for the /ask RAG pipeline.

An evaluation set is a JSON file of cases, each with a question, the document
IDs that should be retrieved (``relevant_document_ids``), and answer keywords.
``run_eval`` measures retrieval (context precision/recall) and answer
(faithfulness/relevance) metrics so every retrieval upgrade is justified by
numbers, not intuition.
"""

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sales_ops.rag.pipeline import RAGPipeline


@dataclass(frozen=True)
class EvalCase:
    """One evaluation case."""

    id: str
    question: str
    relevant_document_ids: list[str]
    answer_keywords: list[str]
    allowed_document_ids: list[str] | None = None  # access-control scope


@dataclass
class EvalResult:
    """Scored result for one case."""

    case_id: str
    context_precision: float
    context_recall: float
    answer_relevance: float
    faithfulness: float
    grounded: bool
    retrieved_document_ids: list[str] = field(default_factory=list)


@dataclass
class EvalReport:
    """Aggregate evaluation report."""

    results: list[EvalResult] = field(default_factory=list)

    @property
    def mean_context_precision(self) -> float:
        return _mean(r.context_precision for r in self.results)

    @property
    def mean_context_recall(self) -> float:
        return _mean(r.context_recall for r in self.results)

    @property
    def mean_answer_relevance(self) -> float:
        return _mean(r.answer_relevance for r in self.results)

    @property
    def mean_faithfulness(self) -> float:
        return _mean(r.faithfulness for r in self.results)

    @property
    def grounded_rate(self) -> float:
        return _mean(1.0 if r.grounded else 0.0 for r in self.results)

    def to_dict(self) -> dict[str, Any]:
        return {
            "mean_context_precision": round(self.mean_context_precision, 4),
            "mean_context_recall": round(self.mean_context_recall, 4),
            "mean_answer_relevance": round(self.mean_answer_relevance, 4),
            "mean_faithfulness": round(self.mean_faithfulness, 4),
            "grounded_rate": round(self.grounded_rate, 4),
            "cases": [
                {
                    "id": r.case_id,
                    "context_precision": round(r.context_precision, 4),
                    "context_recall": round(r.context_recall, 4),
                    "answer_relevance": round(r.answer_relevance, 4),
                    "faithfulness": round(r.faithfulness, 4),
                    "grounded": r.grounded,
                    "retrieved_document_ids": r.retrieved_document_ids,
                }
                for r in self.results
            ],
        }


def _mean(values: Any) -> float:
    values = list(values)
    return sum(values) / len(values) if values else 0.0


def load_eval(path: str | Path) -> list[EvalCase]:
    """Load evaluation cases from a JSON file."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    cases = data["cases"] if isinstance(data, dict) else data
    return [
        EvalCase(
            id=c["id"],
            question=c["question"],
            relevant_document_ids=c["relevant_document_ids"],
            answer_keywords=c["answer_keywords"],
            allowed_document_ids=c.get("allowed_document_ids"),
        )
        for c in cases
    ]


def _contains(haystack: str, needle: str) -> bool:
    return needle.lower() in haystack.lower()


def score_answer(answer: str, keywords: list[str]) -> float:
    """Answer relevance: fraction of expected keywords present."""
    if not keywords:
        return 1.0 if answer.strip() else 0.0
    hits = sum(1 for kw in keywords if _contains(answer, kw))
    return hits / len(keywords)


async def run_eval(pipeline: RAGPipeline, cases: list[EvalCase]) -> EvalReport:
    """Run every case through the pipeline and score retrieval + answer."""
    report = EvalReport()
    for case in cases:
        result = await pipeline.ask(
            case.question,
            allowed_document_ids=case.allowed_document_ids,
        )
        retrieved = [c.document_id for c in result.citations]
        relevant = set(case.relevant_document_ids)
        retrieved_set = set(retrieved)

        # Context precision: fraction of retrieved docs that are relevant.
        context_precision = (
            len(retrieved_set & relevant) / len(retrieved_set) if retrieved_set else 0.0
        )
        # Context recall: fraction of relevant docs that were retrieved.
        context_recall = len(retrieved_set & relevant) / len(relevant) if relevant else 0.0
        answer_relevance = score_answer(result.answer, case.answer_keywords)
        # Faithfulness: grounded answers that mention at least one keyword.
        faithfulness = answer_relevance if result.grounded else 0.0

        report.results.append(
            EvalResult(
                case_id=case.id,
                context_precision=context_precision,
                context_recall=context_recall,
                answer_relevance=answer_relevance,
                faithfulness=faithfulness,
                grounded=result.grounded,
                retrieved_document_ids=retrieved,
            )
        )
    return report
