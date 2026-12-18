"""Tests for the LangGraph agent: state graph, retry branch, checkpoint resume."""

import asyncio
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from sales_ops.agent import AgentTools
from sales_ops.agent.graph import build_agent_graph, stream_graph_events
from sales_ops.api import app
from sales_ops.ingest import Settings
from sales_ops.llm import LLMClient, TelemetryStore
from sales_ops.llm.provider import LLMCompletion
from sales_ops.llm.schemas import LLMUsage
from sales_ops.models import Corpus, Document, Ticket
from sales_ops.models.ticket import TicketPriority, TicketStatus
from sales_ops.rag import VectorStore
from sales_ops.rag.embeddings import HashEmbeddingFunction


class FakeProvider:
    model = "fake-model"

    def __init__(self, outputs: list[str]) -> None:
        self._outputs = outputs
        self.calls = 0

    async def complete(self, prompt: str, *, max_tokens: int) -> LLMCompletion:
        return await self.complete_chat(prompt, max_tokens=max_tokens)

    async def complete_chat(self, prompt: str, *, max_tokens: int) -> LLMCompletion:
        self.calls += 1
        text = self._outputs[min(self.calls - 1, len(self._outputs) - 1)]
        return LLMCompletion(
            text=text,
            usage=LLMUsage(prompt_tokens=10, completion_tokens=20),
            model=self.model,
        )


def _corpus() -> Corpus:
    return Corpus(
        documents=[
            Document(
                id="DOC-1",
                title="VPN Guide",
                source_uri="file:///vpn.md",
                content="The VPN gateway certificate must be renewed monthly.",
            )
        ],
        tickets=[
            Ticket(
                id="T-1",
                title="VPN drops hourly",
                description="Connection drops every hour since the cert change.",
                status=TicketStatus.OPEN,
                priority=TicketPriority.HIGH,
                requester="acme",
            )
        ],
    )


def _tools(tmp_path: Path) -> AgentTools:
    store = VectorStore(tmp_path / "v", embedding_function=HashEmbeddingFunction())
    corpus = _corpus()
    from sales_ops.rag import chunk_corpus

    store.upsert_chunks(chunk_corpus(corpus))
    return AgentTools(store, corpus)


def _graph(
    tmp_path: Path, outputs: list[str], **kwargs: object
) -> tuple[Any, FakeProvider, MemorySaver]:
    provider = FakeProvider(outputs)
    llm = LLMClient(provider, Settings(), TelemetryStore())
    saver = MemorySaver()
    graph = build_agent_graph(
        llm,
        _tools(tmp_path),
        Settings(),
        checkpointer=saver,
        **kwargs,  # type: ignore[arg-type]
    )
    return graph, provider, saver


def _initial(question: str = "vpn renewal?") -> dict[str, Any]:
    return {
        "question": question,
        "observations": [],
        "steps": [],
        "llm_calls": 0,
        "cost_before": 0.0,
        "pending_action": None,
        "consecutive_failures": 0,
        "answer": None,
        "terminated_reason": None,
        "thread_id": "t1",
    }


class TestGraphRun:
    def test_action_then_interrupt_then_approve(self, tmp_path: Path) -> None:
        graph, provider, _ = _graph(
            tmp_path,
            [
                'Thought: search.\nAction: knowledge_search\nAction Input: {"query": "vpn"}',
                "Thought: done.\nFinal Answer: Renew monthly.",
            ],
        )
        config = {"configurable": {"thread_id": "t1"}}
        final = asyncio.run(graph.ainvoke(_initial(), config))
        # Paused at the confirm node awaiting approval.
        assert final.get("__interrupt__")
        assert final["answer"] == "Renew monthly."
        assert provider.calls == 2

        resumed = asyncio.run(graph.ainvoke(Command(resume="approve"), config))
        assert resumed["terminated_reason"] == "final_answer"
        assert resumed["answer"] == "Renew monthly."
        assert len(resumed["steps"]) == 2

    def test_reject_sends_back_to_think(self, tmp_path: Path) -> None:
        graph, provider, _ = _graph(
            tmp_path,
            [
                "Thought: first.\nFinal Answer: Wrong answer.",
                "Thought: retry.\nFinal Answer: Right answer.",
            ],
        )
        config = {"configurable": {"thread_id": "t2"}}
        asyncio.run(graph.ainvoke(_initial(), config))
        resumed = asyncio.run(graph.ainvoke(Command(resume="reject"), config))
        # Reject → back to think → second Final Answer → confirm again.
        assert resumed.get("__interrupt__")
        assert resumed["answer"] == "Right answer."
        assert provider.calls == 2
        done = asyncio.run(graph.ainvoke(Command(resume="approve"), config))
        assert done["terminated_reason"] == "final_answer"
        assert done["answer"] == "Right answer."

    def test_tool_failure_retry_branch(self, tmp_path: Path) -> None:
        graph, _, _ = _graph(
            tmp_path,
            [
                "Thought: bad tool.\nAction: nope\nAction Input: {}",
                "Thought: bad again.\nAction: nope\nAction Input: {}",
            ],
        )
        config = {"configurable": {"thread_id": "t3"}}
        final = asyncio.run(graph.ainvoke(_initial(), config))
        # Two consecutive tool failures → tool_failures termination.
        assert final["terminated_reason"] == "tool_failures"
        assert "repeated tool failures" in final["answer"]

    def test_max_steps_termination(self, tmp_path: Path) -> None:
        graph, _, _ = _graph(
            tmp_path,
            ['Thought: search.\nAction: knowledge_search\nAction Input: {"query": "vpn"}'],
            max_steps=2,
        )
        config = {"configurable": {"thread_id": "t4"}}
        final = asyncio.run(graph.ainvoke(_initial(), config))
        assert final["terminated_reason"] == "max_steps"

    def test_unparseable_retries_llm(self, tmp_path: Path) -> None:
        graph, provider, _ = _graph(
            tmp_path,
            [
                "garbage output",
                "Thought: ok.\nFinal Answer: Done.",
            ],
        )
        config = {"configurable": {"thread_id": "t5"}}
        final = asyncio.run(graph.ainvoke(_initial(), config))
        assert final.get("__interrupt__")
        assert provider.calls == 2
        assert final["steps"][0]["action"] == "unparseable"


class TestGraphStreaming:
    def test_stream_events(self, tmp_path: Path) -> None:
        graph, _, _ = _graph(
            tmp_path,
            [
                'Thought: search.\nAction: knowledge_search\nAction Input: {"query": "vpn"}',
                "Thought: done.\nFinal Answer: Renew monthly.",
            ],
        )

        async def collect() -> list[dict[str, Any]]:
            return [
                event async for event in stream_graph_events(graph, "vpn renewal?", thread_id="t6")
            ]

        events = asyncio.run(collect())
        types = [e["type"] for e in events]
        assert "node" in types
        assert "interrupt" in types
        assert "done" not in types  # paused for approval
        node_names = {e["node"] for e in events if e["type"] == "node"}
        assert {"think", "act"} <= node_names


class TestGraphEndpoints:
    def _setup(self, tmp_path: Path, outputs: list[str]) -> None:
        state = app.state.sales
        provider = FakeProvider(outputs)
        state.llm_client = LLMClient(provider, Settings(), TelemetryStore())
        state.agent_tools = _tools(tmp_path)
        state.agent_checkpointer = MemorySaver()

    def test_graph_endpoint_interrupt_and_resume(self, tmp_path: Path) -> None:
        with TestClient(app) as client:
            self._setup(
                tmp_path,
                [
                    'Thought: search.\nAction: knowledge_search\nAction Input: {"query": "vpn"}',
                    "Thought: done.\nFinal Answer: Renew monthly.",
                ],
            )
            resp = client.post("/agent/graph", json={"question": "vpn renewal?"})
            assert resp.status_code == 200
            data = resp.json()
            assert data["status"] == "interrupted"
            thread_id = data["thread_id"]

            resumed = client.post(
                "/agent/graph/resume",
                json={"thread_id": thread_id, "decision": "approve"},
            )
            assert resumed.status_code == 200
            rdata = resumed.json()
            assert rdata["status"] == "done"
            assert rdata["result"]["answer"] == "Renew monthly."
            assert rdata["result"]["terminated_reason"] == "final_answer"

    def test_graph_stream_endpoint(self, tmp_path: Path) -> None:
        with TestClient(app) as client:
            self._setup(
                tmp_path,
                [
                    'Thought: search.\nAction: knowledge_search\nAction Input: {"query": "vpn"}',
                    "Thought: done.\nFinal Answer: Renew monthly.",
                ],
            )
            resp = client.post("/agent/graph/stream", json={"question": "vpn?"})
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        assert "event: node" in resp.text
        assert "event: interrupt" in resp.text

    def test_graph_no_llm_503(self) -> None:
        with TestClient(app) as client:
            state = app.state.sales
            state.llm_client = None
            resp = client.post("/agent/graph", json={"question": "hi"})
        assert resp.status_code == 503
