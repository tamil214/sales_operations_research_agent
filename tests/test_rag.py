"""Tests for the RAG pipeline: chunking, vector store, ask, and /ask endpoint."""

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

from sales_ops.api import app
from sales_ops.ingest import Settings
from sales_ops.models import Corpus, Document
from sales_ops.rag import RAGPipeline, VectorStore, chunk_document
from sales_ops.rag.embeddings import HashEmbeddingFunction


def _doc(
    doc_id: str = "DOC-1",
    content: str = "The VPN gateway certificate must be renewed monthly.",
) -> Document:
    return Document(id=doc_id, title="VPN Guide", source_uri="file:///vpn.md", content=content)


def _corpus() -> Corpus:
    return Corpus(
        documents=[
            _doc(
                "DOC-1",
                "The VPN gateway certificate must be renewed monthly. Renewal fixes hourly drops.",
            ),
            _doc("DOC-2", "Billing invoices are emailed on the first of each month."),
        ]
    )


def _pipeline(tmp_path: Path) -> RAGPipeline:
    store = VectorStore(tmp_path / "vectors", embedding_function=HashEmbeddingFunction())
    return RAGPipeline(store, None, Settings(rag_min_score=0.05))


class TestChunking:
    def test_short_document_single_chunk(self) -> None:
        chunks = chunk_document(_doc())
        assert len(chunks) == 1
        assert chunks[0].document_id == "DOC-1"
        assert chunks[0].id == "DOC-1#c0"

    def test_long_document_multiple_chunks_with_overlap(self) -> None:
        content = "\n\n".join(
            f"Paragraph {i} about VPN certificates and renewal." for i in range(30)
        )
        chunks = chunk_document(_doc(content=content), max_chars=200, overlap=40)
        assert len(chunks) > 1
        assert all(c.document_id == "DOC-1" for c in chunks)
        assert chunks[0].id != chunks[1].id

    def test_chunk_corpus(self) -> None:
        from sales_ops.rag import chunk_corpus

        chunks = chunk_corpus(_corpus())
        assert len(chunks) == 2


class TestVectorStore:
    def test_upsert_and_search(self, tmp_path: Path) -> None:
        store = VectorStore(tmp_path / "v", embedding_function=HashEmbeddingFunction())
        from sales_ops.rag import chunk_corpus

        store.upsert_chunks(chunk_corpus(_corpus()))
        assert store.count() == 2
        results = store.search("vpn certificate renewal")
        assert results
        assert results[0].document_id == "DOC-1"
        assert results[0].score > 0

    def test_search_empty_store(self, tmp_path: Path) -> None:
        store = VectorStore(tmp_path / "v", embedding_function=HashEmbeddingFunction())
        assert store.search("anything") == []


class TestRAGPipeline:
    def test_index_and_ask_grounded(self, tmp_path: Path) -> None:
        pipeline = _pipeline(tmp_path)
        pipeline.index_corpus(_corpus())
        result = asyncio.run(pipeline.ask("How often must the VPN certificate be renewed?"))
        assert result.grounded is True
        assert result.citations
        assert result.citations[0].document_id == "DOC-1"
        assert "VPN" in result.answer or "certificate" in result.answer

    def test_ask_no_answer_when_irrelevant(self, tmp_path: Path) -> None:
        pipeline = _pipeline(tmp_path)
        pipeline.index_corpus(_corpus())
        # Unrelated question → low score → honest no-answer.
        result = asyncio.run(pipeline.ask("What is the capital of France?"))
        assert result.grounded is False
        assert "couldn't find" in result.answer.lower() or "don't have" in result.answer.lower()

    def test_ask_empty_store(self, tmp_path: Path) -> None:
        pipeline = _pipeline(tmp_path)
        result = asyncio.run(pipeline.ask("anything"))
        assert result.grounded is False


class TestAskEndpoint:
    def test_ask_returns_citations(self, tmp_path: Path) -> None:
        with TestClient(app) as client:
            state = app.state.sales
            state.rag_pipeline = _pipeline(tmp_path)
            state.rag_pipeline.index_corpus(_corpus())
            resp = client.post("/ask", json={"question": "vpn certificate renewal"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["grounded"] is True
        assert data["citations"]
        assert data["citations"][0]["document_id"] == "DOC-1"
        assert data["answer"]

    def test_ask_validation_error(self) -> None:
        with TestClient(app) as client:
            resp = client.post("/ask", json={"question": ""})
        assert resp.status_code == 422
