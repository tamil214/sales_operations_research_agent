"""Data-quality checks run over the normalized corpus."""

from dataclasses import dataclass

from sales_ops.models import Corpus


@dataclass(frozen=True)
class QualityIssue:
    """A single data-quality finding."""

    severity: str  # "error" | "warning"
    source: str
    message: str


def check_corpus(corpus: Corpus) -> list[QualityIssue]:
    """Validate the merged corpus and return any quality issues.

    Checks: duplicate ids within each collection, and tickets with empty
    descriptions (allowed by the model but suspicious for downstream QA).
    """
    issues: list[QualityIssue] = []

    for label, items in (
        ("document", corpus.documents),
        ("ticket", corpus.tickets),
    ):
        seen: set[str] = set()
        for item in items:
            if item.id in seen:
                issues.append(
                    QualityIssue(
                        severity="error",
                        source=label,
                        message=f"duplicate id: {item.id}",
                    )
                )
            seen.add(item.id)

    for ticket in corpus.tickets:
        if not ticket.description.strip():
            issues.append(
                QualityIssue(
                    severity="warning",
                    source="ticket",
                    message=f"ticket {ticket.id} has an empty description",
                )
            )

    return issues
