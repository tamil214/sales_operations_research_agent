"""Evaluation report for the /ask RAG pipeline (Day 12).

Runs the eval set against RAG v1 and v2 and writes a JSON report showing the
measured lift of v2 over v1.

Usage:
    uv run python scripts/rag_eval.py                 # v1 vs v2 report
    uv run python scripts/rag_eval.py --version v2    # single version
    uv run python scripts/rag_eval.py --report eval/report.json
"""

import argparse
import asyncio
import json
import sys
from pathlib import Path

from sales_ops.ingest import Settings
from sales_ops.models import Corpus, Document
from sales_ops.rag import RAGPipeline, VectorStore
from sales_ops.rag.embeddings import HashEmbeddingFunction
from sales_ops.rag.eval import EvalReport, load_eval, run_eval
from sales_ops.rag.pipeline_v2 import RAGPipelineV2

ROOT = Path(__file__).resolve().parents[1]
EVAL_DIR = ROOT / "eval"


def _load_corpus() -> Corpus:
    data = json.loads((EVAL_DIR / "corpus.json").read_text(encoding="utf-8"))
    return Corpus(documents=[Document(**d) for d in data["documents"]])


def _build_pipeline(version: str, tmp_dir: Path) -> RAGPipeline:
    store = VectorStore(tmp_dir / version, embedding_function=HashEmbeddingFunction())
    settings = Settings(rag_min_score=0.05)
    cls = RAGPipelineV2 if version == "v2" else RAGPipeline
    pipeline = cls(store, None, settings)
    pipeline.index_corpus(_load_corpus())
    return pipeline


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", choices=["v1", "v2", "both"], default="both")
    parser.add_argument("--report", type=Path, default=None, help="write JSON report here")
    parser.add_argument("--eval", type=Path, default=EVAL_DIR / "rag_eval.json")
    args = parser.parse_args()

    cases = load_eval(args.eval)
    if not cases:
        print("No eval cases found.", file=sys.stderr)
        return 1

    versions = ["v1", "v2"] if args.version == "both" else [args.version]
    reports: dict[str, EvalReport] = {}
    for version in versions:
        pipeline = _build_pipeline(version, EVAL_DIR / "_vectors")
        reports[version] = await run_eval(pipeline, cases)

    summary: dict[str, object] = {"versions": {}}
    for version, report in reports.items():
        summary["versions"][version] = report.to_dict()  # type: ignore[index]

    if "v1" in reports and "v2" in reports:
        v1, v2 = reports["v1"], reports["v2"]
        lift = {
            "context_precision": round(v2.mean_context_precision - v1.mean_context_precision, 4),
            "context_recall": round(v2.mean_context_recall - v1.mean_context_recall, 4),
            "answer_relevance": round(v2.mean_answer_relevance - v1.mean_answer_relevance, 4),
            "faithfulness": round(v2.mean_faithfulness - v1.mean_faithfulness, 4),
        }
        summary["lift_v2_over_v1"] = lift
        print("\n=== RAG Evaluation Report ===")
        for version, report in reports.items():
            d = report.to_dict()
            print(
                f"{version}: precision={d['mean_context_precision']:.3f} "
                f"recall={d['mean_context_recall']:.3f} "
                f"relevance={d['mean_answer_relevance']:.3f} "
                f"faithfulness={d['mean_faithfulness']:.3f} "
                f"grounded={d['grounded_rate']:.3f}"
            )
        print(f"\nLift v2 over v1: {json.dumps(lift, indent=2)}")

    print(json.dumps(summary, indent=2))
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(f"\nReport written to {args.report}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
