"""Ingestion pipeline: load heterogeneous sources into one clean corpus."""

from sales_ops.ingest.pipeline import IngestReport, run_pipeline
from sales_ops.ingest.quality import QualityIssue, check_corpus
from sales_ops.ingest.settings import Settings
from sales_ops.models import Corpus

__all__ = [
    "Corpus",
    "IngestReport",
    "QualityIssue",
    "Settings",
    "check_corpus",
    "run_pipeline",
]
