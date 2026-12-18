"""Tests for the LCEL RAG pipeline, memory, and /ask/stream (Day 13)."""

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

from sales_ops.api import app
from sales_ops.ingest import Settings
from sales_ops.llm import LLMClient, TelemetryStore
from sales_ops.llm.provider import LLMCompletion
from sales_ops.llm.schemas import LLMUsage
from sales_ops.memory import ConversationMemory
from sales_ops.models import Corpus, Document
from sales_ops.rag import VectorStore
from sales_ops.rag.embeddings import HashEmbeddingFunction
from sales_ops.rag.lcel import LCELRAGPipeline
from sales_ops.rag.pipeline_v2 import RAGPipelineV2


class FakeProvider:
    """Deterministic provider for LCEL tests — never calls a real API."""

    model = "fake-model"

    def __init__(self, outputs: list[str]) -> None:
        self._outputs = outputs
        self.calls = 0
        self.prompts: list[str] = []

    async def complete(self, prompt: str, *, max_tokens: int) -> LLMCompletion:
        return await self.complete_chat(prompt, max_tokens=max_tokens)

    async def complete_chat(self, prompt: str, *, max_tokens: int) -> LLMCompletion:
        self.calls += 1
        self.prompts.append(prompt)
        text = self._outputs[min(self.calls - 1, len(self._outputs) - 1)]
        return LLMCompletion(
            text=text,
            usage=LLMUsage(prompt_tokens=10, completion_tokens=20),
            model=self.model,
        )


def _doc(doc_id: str, content: str) -> Document:
    return Document(
        id=doc_id, title=f"Doc {doc_id}", source_uri=f"file:///{doc_id}.md", content=content
    )


def _corpus() -> Corpus:
    return Corpus(
        documents=[
            _doc(
                "DOC-1",
                "The VPN gateway certificate must be renewed monthly. Renewal fixes drops.",
            ),
            _doc("DOC-2", "Billing invoices are emailed on the first of each month."),
        ]
    )


def _store(tmp_path: Path) -> VectorStore:
    return VectorStore(tmp_path / "v", embedding_function=HashEmbeddingFunction())


def _llm(outputs: list[str]) -> LLMClient:
    return LLMClient(FakeProvider(outputs), Settings(), TelemetryStore())


def _lcel(
    tmp_path: Path,
    outputs: list[str],
    memory: ConversationMemory | None = None,
) -> LCELRAGPipeline:
    store = _store(tmp_path)
    pipeline = LCELRAGPipeline(store, _llm(outputs), Settings(rag_min_score=0.05), memory=memory)
    pipeline.index_corpus(_corpus())
    return pipeline


class TestLCELPipeline:
    def test_ask_grounded_with_citations(self, tmp_path: Path) -> None:
        pipeline = _lcel(tmp_path, ["Renew the VPN certificate monthly [DOC-1]."])
        result = asyncio.run(pipeline.ask("How often is the VPN certificate renewed?"))
        assert result.grounded is True
        assert result.citations[0].document_id == "DOC-1"
        assert "VPN" in result.answer

    def test_ask_no_llm_falls_back_to_extractive(self, tmp_path: Path) -> None:
        store = _store(tmp_path)
        pipeline = LCELRAGPipeline(store, None, Settings(rag_min_score=0.05))
        pipeline.index_corpus(_corpus())
        result = asyncio.run(pipeline.ask("vpn certificate renewal"))
        assert result.grounded is True
        assert result.citations

    def test_ask_ungrounded(self, tmp_path: Path) -> None:
        pipeline = _lcel(tmp_path, ["unused"])
        result = asyncio.run(pipeline.ask("What is the capital of France?"))
        assert result.grounded is False

    def test_memory_accumulates_turns(self, tmp_path: Path) -> None:
        memory = ConversationMemory()
        pipeline = _lcel(tmp_path, ["Answer one.", "Answer two."], memory=memory)
        asyncio.run(pipeline.ask("vpn certificate renewal?", session_id="s1"))
        asyncio.run(pipeline.ask("billing invoice schedule?", session_id="s1"))
        assert memory.turn_count("s1") == 2
        assert "vpn certificate renewal?" in memory.history_text("s1")

    def test_memory_injected_into_prompt(self, tmp_path: Path) -> None:
        memory = ConversationMemory()
        store = _store(tmp_path)
        provider_outputs = ["First answer.", "Second answer."]
        provider = FakeProvider(provider_outputs)
        llm = LLMClient(provider, Settings(), TelemetryStore())
        pipeline = LCELRAGPipeline(store, llm, Settings(rag_min_score=0.05), memory=memory)
        pipeline.index_corpus(_corpus())
        asyncio.run(pipeline.ask("vpn certificate?", session_id="s1"))
        asyncio.run(pipeline.ask("billing invoices?", session_id="s1"))
        # The second LLM call should see the first turn in its prompt.
        assert "Conversation so far" in provider.prompts[1]
        assert "vpn certificate?" in provider.prompts[1]

    def test_no_memory_without_session(self, tmp_path: Path) -> None:
        memory = ConversationMemory()
        store = _store(tmp_path)
        provider = FakeProvider(["A.", "B."])
        llm = LLMClient(provider, Settings(), TelemetryStore())
        pipeline = LCELRAGPipeline(store, llm, Settings(rag_min_score=0.05), memory=memory)
        pipeline.index_corpus(_corpus())
        asyncio.run(pipeline.ask("vpn certificate?"))
        asyncio.run(pipeline.ask("billing invoices?"))
        assert memory.turn_count("default") == 0
        assert "(no prior conversation)" in provider.prompts[1]


class TestEvalParity:
    def test_lcel_matches_v2_eval_scores(self, tmp_path: Path) -> None:
        """The refactor must not change behaviour: same eval scores as v2."""
        from sales_ops.rag.eval import load_eval, run_eval

        cases = load_eval(Path(__file__).resolve().parents[1] / "eval" / "rag_eval.json")
        # No LLM → both pipelines use the extractive fallback; scores must match.
        store_v2 = _store(tmp_path / "v2")
        v2 = RAGPipelineV2(store_v2, None, Settings(rag_min_score=0.05))
        v2.index_corpus(_corpus())
        store_lcel = _store(tmp_path / "lcel")
        lcel = LCELRAGPipeline(store_lcel, None, Settings(rag_min_score=0.05))
        lcel.index_corpus(_corpus())
        report_v2 = asyncio.run(run_eval(v2, cases))
        report_lcel = asyncio.run(run_eval(lcel, cases))
        assert report_lcel.mean_context_precision == report_v2.mean_context_precision
        assert report_lcel.mean_context_recall == report_v2.mean_context_recall
        assert report_lcel.mean_answer_relevance == report_v2.mean_answer_relevance


class TestAskStream:
    def test_ask_stream_events(self, tmp_path: Path) -> None:
        with TestClient(app) as client:
            state = app.state.sales
            state.rag_pipeline = _lcel(tmp_path, ["Renew monthly [DOC-1]."])
            resp = client.post("/ask/stream", json={"question": "vpn certificate?"})
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        body = resp.text
        assert "event: token" in body
        assert "event: done" in body
        assert "Renew monthly" in body
        assert "DOC-1" in body

    def test_ask_stream_ungrounded(self, tmp_path: Path) -> None:
        with TestClient(app) as client:
            state = app.state.sales
            state.rag_pipeline = _lcel(tmp_path, ["unused"])
            resp = client.post("/ask/stream", json={"question": "capital of France?"})
        assert resp.status_code == 200
        assert '"grounded": false' in resp.text

    def test_ask_with_session_id(self, tmp_path: Path) -> None:
        with TestClient(app) as client:
            state = app.state.sales
            state.rag_pipeline = _lcel(tmp_path, ["Answer [DOC-1]."])
            resp = client.post("/ask", json={"question": "vpn?", "session_id": "web-1"})
        assert resp.status_code == 200
        assert resp.json()["grounded"] is True
