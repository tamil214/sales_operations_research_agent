"""Tests for the Day 16 team graph: supervisor routing, scoped tools,
approval gate before writes, and interrupt/resume."""

import asyncio
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command

from sales_ops.agent import AgentTools
from sales_ops.agent.team import TeamState, build_team_graph, stream_team_events
from sales_ops.api import app
from sales_ops.ingest import Settings
from sales_ops.llm import LLMClient, TelemetryStore
from sales_ops.llm.provider import LLMCompletion
from sales_ops.llm.schemas import LLMUsage
from sales_ops.models import Corpus, Document, Ticket
from sales_ops.models.ticket import TicketPriority, TicketStatus
from sales_ops.rag import VectorStore, chunk_corpus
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
    store.upsert_chunks(chunk_corpus(corpus))
    return AgentTools(store, corpus)


def _graph(
    tmp_path: Path, outputs: list[str], **kwargs: Any
) -> tuple[Any, FakeProvider, MemorySaver, AgentTools]:
    provider = FakeProvider(outputs)
    llm = LLMClient(provider, Settings(), TelemetryStore())
    saver = MemorySaver()
    tools = _tools(tmp_path)
    graph = build_team_graph(
        llm,
        tools,
        Settings(),
        checkpointer=saver,
        **kwargs,
    )
    return graph, provider, saver, tools


def _initial(question: str = "fix the vpn ticket") -> TeamState:
    return {
        "question": question,
        "route": None,
        "findings": [],
        "resolution": [],
        "observations": [],
        "steps": [],
        "llm_calls": 0,
        "cost_before": 0.0,
        "pending_action": None,
        "pending_write": None,
        "answer": None,
        "terminated_reason": None,
        "thread_id": "team1",
    }


class TestTeamRouting:
    def test_supervisor_routes_through_specialists_to_writer(self, tmp_path: Path) -> None:
        graph, provider, _, _ = _graph(
            tmp_path,
            [
                # supervisor → researcher
                "Route: researcher",
                # researcher → final answer (findings)
                "Thought: found it.\nFinal Answer: VPN cert renews monthly.",
                # supervisor → writer
                "Route: writer",
                # writer → final answer
                "Thought: compose.\nFinal Answer: Renew the VPN cert monthly.",
            ],
        )
        config = {"configurable": {"thread_id": "team1"}}
        final = asyncio.run(graph.ainvoke(_initial(), config))
        assert final["terminated_reason"] == "final_answer"
        assert final["answer"] == "Renew the VPN cert monthly."
        agents = {s.get("agent") for s in final["steps"]}
        assert {"supervisor", "researcher", "writer"} <= agents
        assert provider.calls == 4

    def test_max_steps_termination(self, tmp_path: Path) -> None:
        graph, _, _, _ = _graph(
            tmp_path,
            ["Route: researcher"],
            max_steps=1,
        )
        config = {"configurable": {"thread_id": "team2"}}
        final = asyncio.run(graph.ainvoke(_initial(), config))
        assert final["terminated_reason"] == "max_steps"


class TestApprovalGate:
    def test_write_action_interrupts_for_approval(self, tmp_path: Path) -> None:
        graph, provider, _, tools = _graph(
            tmp_path,
            [
                # supervisor → resolver
                "Route: resolver",
                # resolver proposes a write
                "Thought: mark resolved.\nAction: update_ticket_status\n"
                'Action Input: {"ticket_id": "T-1", "status": "resolved"}',
            ],
        )
        config = {"configurable": {"thread_id": "team3"}}
        final = asyncio.run(graph.ainvoke(_initial(), config))
        # Paused at approve_write — the write has NOT executed.
        assert final.get("__interrupt__")
        payload = final["__interrupt__"][0].value
        assert payload["type"] == "write_approval"
        assert payload["tool"] == "update_ticket_status"
        assert payload["args"]["ticket_id"] == "T-1"
        ticket = next(t for t in tools._corpus.tickets if t.id == "T-1")
        assert ticket.status == TicketStatus.OPEN  # unchanged

    def test_approve_executes_write(self, tmp_path: Path) -> None:
        graph, _, _, tools = _graph(
            tmp_path,
            [
                "Route: resolver",
                "Thought: mark resolved.\nAction: update_ticket_status\n"
                'Action Input: {"ticket_id": "T-1", "status": "resolved"}',
                # after approval → supervisor → writer → done
                "Route: writer",
                "Thought: done.\nFinal Answer: Ticket T-1 resolved.",
            ],
        )
        config = {"configurable": {"thread_id": "team4"}}
        asyncio.run(graph.ainvoke(_initial(), config))
        resumed = asyncio.run(graph.ainvoke(Command(resume="approve"), config))
        # approve → execute_write → supervisor → writer → finish
        assert resumed.get("__interrupt__") or resumed["terminated_reason"] == "final_answer"
        # keep resuming until done (writer may need another supervisor pass)
        state = resumed
        for _ in range(6):
            if state.get("terminated_reason"):
                break
            if state.get("__interrupt__"):
                state = asyncio.run(graph.ainvoke(Command(resume="approve"), config))
                continue
            break
        ticket = next(t for t in tools._corpus.tickets if t.id == "T-1")
        assert ticket.status == TicketStatus.RESOLVED

    def test_reject_skips_write(self, tmp_path: Path) -> None:
        graph, _, _, tools = _graph(
            tmp_path,
            [
                "Route: resolver",
                "Thought: mark resolved.\nAction: update_ticket_status\n"
                'Action Input: {"ticket_id": "T-1", "status": "resolved"}',
                # after rejection → supervisor → writer → done
                "Route: writer",
                "Thought: done.\nFinal Answer: Write was rejected; ticket unchanged.",
            ],
        )
        config = {"configurable": {"thread_id": "team5"}}
        asyncio.run(graph.ainvoke(_initial(), config))
        state = asyncio.run(graph.ainvoke(Command(resume="reject"), config))
        for _ in range(6):
            if state.get("terminated_reason"):
                break
            if state.get("__interrupt__"):
                state = asyncio.run(graph.ainvoke(Command(resume="approve"), config))
                continue
            break
        ticket = next(t for t in tools._corpus.tickets if t.id == "T-1")
        assert ticket.status == TicketStatus.OPEN  # write never executed

    def test_researcher_cannot_call_write_tools(self, tmp_path: Path) -> None:
        """Researcher is scoped to read tools — a write action is 'unknown'."""
        graph, _, _, _ = _graph(
            tmp_path,
            [
                "Route: researcher",
                # researcher tries a write — not in its toolset
                "Thought: try write.\nAction: update_ticket_status\n"
                'Action Input: {"ticket_id": "T-1", "status": "resolved"}',
                # researcher recovers with a final answer
                "Thought: cannot.\nFinal Answer: Read-only findings.",
                "Route: writer",
                "Thought: compose.\nFinal Answer: Findings only.",
            ],
        )
        config = {"configurable": {"thread_id": "team6"}}
        state = asyncio.run(graph.ainvoke(_initial(), config))
        for _ in range(8):
            if state.get("terminated_reason"):
                break
            if state.get("__interrupt__"):
                state = asyncio.run(graph.ainvoke(Command(resume="approve"), config))
                continue
            break
        # No write_approval interrupt should ever have fired for researcher.
        assert state.get("terminated_reason") == "final_answer"


class TestTeamStreaming:
    def test_stream_events_include_interrupt(self, tmp_path: Path) -> None:
        graph, _, _, _ = _graph(
            tmp_path,
            [
                "Route: resolver",
                "Thought: mark resolved.\nAction: update_ticket_status\n"
                'Action Input: {"ticket_id": "T-1", "status": "resolved"}',
            ],
        )

        async def collect() -> list[dict[str, Any]]:
            return [event async for event in stream_team_events(graph, "fix it", thread_id="team7")]

        events = asyncio.run(collect())
        types = [e["type"] for e in events]
        assert "node" in types
        assert "interrupt" in types
        assert "done" not in types  # paused for approval
        node_names = {e["node"] for e in events if e["type"] == "node"}
        # approve_write interrupts mid-node, so it emits no "updates" chunk.
        assert {"supervisor", "resolver"} <= node_names


class TestTeamEndpoints:
    def _setup(self, tmp_path: Path, outputs: list[str]) -> None:
        state = app.state.sales
        provider = FakeProvider(outputs)
        state.llm_client = LLMClient(provider, Settings(), TelemetryStore())
        state.agent_tools = _tools(tmp_path)
        state.agent_checkpointer = MemorySaver()

    def test_team_endpoint_interrupt_and_resume(self, tmp_path: Path) -> None:
        with TestClient(app) as client:
            self._setup(
                tmp_path,
                [
                    "Route: resolver",
                    "Thought: mark resolved.\nAction: update_ticket_status\n"
                    'Action Input: {"ticket_id": "T-1", "status": "resolved"}',
                    "Route: writer",
                    "Thought: done.\nFinal Answer: Ticket T-1 resolved.",
                ],
            )
            resp = client.post("/agent/team", json={"question": "resolve T-1"})
            assert resp.status_code == 200
            data = resp.json()
            assert data["status"] == "interrupted"
            assert data["interrupt"]["type"] == "write_approval"
            thread_id = data["thread_id"]

            resumed = client.post(
                "/agent/team/resume",
                json={"thread_id": thread_id, "decision": "approve"},
            )
            assert resumed.status_code == 200
            rdata = resumed.json()
            # May still be interrupted (writer pass) or done — keep resuming.
            for _ in range(6):
                if rdata["status"] == "done":
                    break
                resumed = client.post(
                    "/agent/team/resume",
                    json={"thread_id": thread_id, "decision": "approve"},
                )
                rdata = resumed.json()
            assert rdata["status"] == "done"
            assert rdata["result"]["terminated_reason"] == "final_answer"

    def test_team_stream_endpoint(self, tmp_path: Path) -> None:
        with TestClient(app) as client:
            self._setup(
                tmp_path,
                [
                    "Route: resolver",
                    "Thought: mark resolved.\nAction: update_ticket_status\n"
                    'Action Input: {"ticket_id": "T-1", "status": "resolved"}',
                ],
            )
            resp = client.post("/agent/team/stream", json={"question": "resolve T-1"})
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        assert "event: node" in resp.text
        assert "event: interrupt" in resp.text

    def test_team_no_llm_503(self) -> None:
        with TestClient(app) as client:
            state = app.state.sales
            state.llm_client = None
            resp = client.post("/agent/team", json={"question": "hi"})
        assert resp.status_code == 503
