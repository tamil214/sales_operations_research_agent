"""Tests for the RAG evaluation harness and v2 upgrades (Day 12)."""

import asyncio
import json
from pathlib import Path

from sales_ops.ingest import Settings
from sales_ops.models import Corpus, Document
from sales_ops.rag import RAGPipeline, VectorStore
from sales_ops.rag.embeddings import HashEmbeddingFunction
from sales_ops.rag.eval import load_eval, run_eval, score_answer
from sales_ops.rag.pipeline_v2 import RAGPipelineV2
from sales_ops.rag.retrieval import hybrid_search, rerank, rewrite_query

ROOT = Path(__file__).resolve().parents[1]
EVAL_DIR = ROOT / "eval"


def _corpus() -> Corpus:
    data = json.loads((EVAL_DIR / "corpus.json").read_text(encoding="utf-8"))
    return Corpus(documents=[Document(**d) for d in data["documents"]])


def _pipeline(cls: type[RAGPipeline], tmp_path: Path) -> RAGPipeline:
    store = VectorStore(tmp_path / "v", embedding_function=HashEmbeddingFunction())
    pipeline = cls(store, None, Settings(rag_min_score=0.05))
    pipeline.index_corpus(_corpus())
    return pipeline


class TestEvalSet:
    def test_load_eval_cases(self) -> None:
        cases = load_eval(EVAL_DIR / "rag_eval.json")
        assert len(cases) >= 6
        assert all(c.question for c in cases)
        assert all(c.relevant_document_ids is not None for c in cases)

    def test_score_answer(self) -> None:
        assert score_answer("reset your password here", ["password", "reset"]) == 1.0
        assert score_answer("nothing relevant", ["password"]) == 0.0


class TestRetrievalUpgrades:
    def test_rewrite_query_adds_synonyms(self) -> None:
        rewritten = rewrite_query("How do I reset my password?")
        assert "password" in rewritten
        assert "reset" in rewritten or "login" in rewritten

    def test_hybrid_search_merges_vector_and_keyword(self, tmp_path: Path) -> None:
        pipeline = _pipeline(RAGPipeline, tmp_path)
        chunks = []
        from sales_ops.rag import chunk_corpus

        chunks = chunk_corpus(_corpus())
        vector = pipeline._store.search("password reset", k=4)
        results = hybrid_search(vector, chunks, "password reset", k=4)
        assert results
        assert all(r.score > 0 for r in results)

    def test_rerank_reorders_by_combined_score(self) -> None:
        from sales_ops.rag.store import SearchResult

        results = [
            SearchResult("a", "DOC-1", "T", "u", "password reset login", 0.5),
            SearchResult("b", "DOC-2", "T", "u", "unrelated billing invoice", 0.6),
        ]
        reranked = rerank(results, "password reset")
        assert reranked[0].chunk_id == "a"


class TestRAGV2:
    def test_v2_answers_grounded(self, tmp_path: Path) -> None:
        pipeline = _pipeline(RAGPipelineV2, tmp_path)
        result = asyncio.run(pipeline.ask("How do I reset my password?"))
        assert result.grounded is True
        assert result.citations

    def test_v2_access_control(self, tmp_path: Path) -> None:
        pipeline = _pipeline(RAGPipelineV2, tmp_path)
        result = asyncio.run(
            pipeline.ask("How do I reset my password?", allowed_document_ids=["DOC-BILL"])
        )
        # Access control restricts retrieval to DOC-BILL only.
        assert all(c.document_id == "DOC-BILL" for c in result.citations)


class TestEvalReport:
    def test_v2_lifts_over_v1(self, tmp_path: Path) -> None:
        cases = load_eval(EVAL_DIR / "rag_eval.json")
        v1 = _pipeline(RAGPipeline, tmp_path / "v1")
        v2 = _pipeline(RAGPipelineV2, tmp_path / "v2")
        report_v1 = asyncio.run(run_eval(v1, cases))
        report_v2 = asyncio.run(run_eval(v2, cases))
        # v2 should be at least as good as v1 on the eval set.
        assert report_v2.mean_context_precision >= report_v1.mean_context_precision - 0.01
        assert report_v2.mean_context_recall >= report_v1.mean_context_recall - 0.01
