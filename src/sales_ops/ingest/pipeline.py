"""Orchestrate the ingestion pipeline.

Loads all configured sources, normalizes records into the shared domain
models, merges them into one :class:`Corpus`, and reports what happened.
"""

from dataclasses import dataclass, field
from pathlib import Path

import httpx

from sales_ops.ingest.csv_source import load_tickets_csv
from sales_ops.ingest.markdown import load_markdown_dir
from sales_ops.ingest.quality import QualityIssue, check_corpus
from sales_ops.ingest.rest import load_tickets_rest
from sales_ops.ingest.settings import Settings
from sales_ops.models import Corpus, Document, Ticket


@dataclass
class IngestReport:
    """Summary of a pipeline run."""

    corpus: Corpus
    loaded: int
    skipped: int
    errors: list[str] = field(default_factory=list)
    quality_issues: list[QualityIssue] = field(default_factory=list)


def run_pipeline(
    settings: Settings,
    markdown_dir: str | Path | None = None,
    csv_path: str | Path | None = None,
    rest_client: httpx.Client | None = None,
    include_rest: bool = True,
) -> IngestReport:
    """Run all enabled sources and return a merged, quality-checked corpus."""
    documents: list[Document] = []
    tickets: list[Ticket] = []
    errors: list[str] = []
    skipped = 0

    if markdown_dir is not None:
        md_result = load_markdown_dir(markdown_dir)
        documents.extend(md_result.items)
        errors.extend(md_result.errors)
        skipped += md_result.skipped

    if csv_path is not None:
        csv_result = load_tickets_csv(csv_path)
        tickets.extend(csv_result.items)
        errors.extend(csv_result.errors)
        skipped += csv_result.skipped

    if include_rest:
        rest_result = load_tickets_rest(settings, client=rest_client)
        tickets.extend(rest_result.items)
        errors.extend(rest_result.errors)
        skipped += rest_result.skipped

    corpus = Corpus(documents=documents, tickets=tickets)
    return IngestReport(
        corpus=corpus,
        loaded=len(documents) + len(tickets),
        skipped=skipped,
        errors=errors,
        quality_issues=check_corpus(corpus),
    )
