"""Tests for the bounded ReAct agent, its tools, and /agent endpoints (Day 14)."""

import asyncio
from pathlib import Path

from fastapi.testclient import TestClient

from sales_ops.agent import AgentTools, ReActAgent
from sales_ops.agent.tools import _safe_eval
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
    """Scripted provider for agent tests — never calls a real API."""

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


def _tools(tmp_path: Path, corpus: Corpus | None = None) -> AgentTools:
    store = VectorStore(tmp_path / "v", embedding_function=HashEmbeddingFunction())
    corpus = corpus or _corpus()
    from sales_ops.rag import chunk_corpus

    store.upsert_chunks(chunk_corpus(corpus))
    return AgentTools(store, corpus)


def _agent(tmp_path: Path, outputs: list[str], **kwargs: object) -> tuple[ReActAgent, FakeProvider]:
    provider = FakeProvider(outputs)
    llm = LLMClient(provider, Settings(), TelemetryStore())
    agent = ReActAgent(llm, _tools(tmp_path), Settings(), **kwargs)  # type: ignore[arg-type]
    return agent, provider


class TestCalculator:
    def test_safe_eval_arithmetic(self) -> None:
        assert _safe_eval("12 * 3 + 5") == 41.0
        assert _safe_eval("(10 - 4) / 2") == 3.0
        assert _safe_eval("2 ** 10") == 1024.0

    def test_safe_eval_rejects_unsafe(self) -> None:
        for bad in ["__import__('os')", "1/0", "2 ** 9999", "open('x')"]:
            try:
                _safe_eval(bad)
            except (ValueError, ZeroDivisionError, SyntaxError):
                continue
            raise AssertionError(f"{bad!r} should have been rejected")


class TestTools:
    def test_calculator_tool(self, tmp_path: Path) -> None:
        tools = _tools(tmp_path)
        tool = tools.get("calculator")
        assert tool is not None
        assert asyncio.run(tool.func({"expression": "6 * 7"})) == "42.0"

    def test_ticket_lookup_found_and_missing(self, tmp_path: Path) -> None:
        tools = _tools(tmp_path)
        tool = tools.get("ticket_lookup")
        assert tool is not None
        found = asyncio.run(tool.func({"ticket_id": "T-1"}))
        assert "VPN drops hourly" in found
        assert "high" in found
        missing = asyncio.run(tool.func({"ticket_id": "T-999"}))
        assert "not found" in missing

    def test_knowledge_search(self, tmp_path: Path) -> None:
        tools = _tools(tmp_path)
        tool = tools.get("knowledge_search")
        assert tool is not None
        result = asyncio.run(tool.func({"query": "vpn certificate renewal"}))
        assert "DOC-1" in result


class TestReActAgent:
    def test_action_then_final_answer(self, tmp_path: Path) -> None:
        agent, provider = _agent(
            tmp_path,
            [
                "Thought: I need the VPN renewal info.\n"
                "Action: knowledge_search\n"
                'Action Input: {"query": "vpn certificate"}',
                "Thought: I have enough info.\nFinal Answer: Renew the VPN certificate monthly.",
            ],
        )
        result = asyncio.run(agent.run("How often is the VPN certificate renewed?"))
        assert result.terminated_reason == "final_answer"
        assert result.answer == "Renew the VPN certificate monthly."
        assert len(result.steps) == 2
        assert result.steps[0].action == "knowledge_search"
        assert "DOC-1" in result.steps[0].observation
        assert provider.calls == 2

    def test_max_steps_termination(self, tmp_path: Path) -> None:
        agent, _ = _agent(
            tmp_path,
            [
                'Thought: search.\nAction: knowledge_search\nAction Input: {"query": "vpn"}',
            ],
            max_steps=2,
        )
        result = asyncio.run(agent.run("anything"))
        assert result.terminated_reason == "max_steps"
        assert "maximum number of steps" in result.answer

    def test_cost_cap_termination(self, tmp_path: Path) -> None:
        agent, _ = _agent(
            tmp_path,
            [
                'Thought: search.\nAction: knowledge_search\nAction Input: {"query": "vpn"}',
                'Thought: again.\nAction: knowledge_search\nAction Input: {"query": "vpn"}',
            ],
            max_cost_usd=0.0,
        )
        result = asyncio.run(agent.run("anything"))
        assert result.terminated_reason == "cost_cap"

    def test_unknown_tool_observation(self, tmp_path: Path) -> None:
        agent, _ = _agent(
            tmp_path,
            [
                "Thought: try a bad tool.\nAction: delete_everything\nAction Input: {}",
                "Thought: give up gracefully.\nFinal Answer: I could not help with that.",
            ],
        )
        result = asyncio.run(agent.run("do something bad"))
        assert result.terminated_reason == "final_answer"
        assert "unknown tool" in result.steps[0].observation

    def test_unparseable_output_recovers(self, tmp_path: Path) -> None:
        agent, _ = _agent(
            tmp_path,
            [
                "I am not sure what to do.",
                "Thought: now I know.\nFinal Answer: Done.",
            ],
        )
        result = asyncio.run(agent.run("question"))
        assert result.terminated_reason == "final_answer"
        assert result.answer == "Done."
        assert result.steps[0].action == "unparseable"

    def test_calculator_in_loop(self, tmp_path: Path) -> None:
        agent, _ = _agent(
            tmp_path,
            [
                'Thought: compute.\nAction: calculator\nAction Input: {"expression": "6 * 7"}',
                "Thought: answer.\nFinal Answer: The result is 42.",
            ],
        )
        result = asyncio.run(agent.run("what is 6 times 7?"))
        assert result.answer == "The result is 42."
        assert "42.0" in result.steps[0].observation


class TestAgentEndpoints:
    def _setup(self, tmp_path: Path, outputs: list[str]) -> None:
        state = app.state.sales
        provider = FakeProvider(outputs)
        state.llm_client = LLMClient(provider, Settings(), TelemetryStore())
        state.agent_tools = _tools(tmp_path)

    def test_agent_endpoint(self, tmp_path: Path) -> None:
        with TestClient(app) as client:
            self._setup(
                tmp_path,
                [
                    'Thought: search.\nAction: knowledge_search\nAction Input: {"query": "vpn"}',
                    "Thought: done.\nFinal Answer: Renew monthly.",
                ],
            )
            resp = client.post("/agent", json={"question": "vpn renewal?"})
        assert resp.status_code == 200
        data = resp.json()
        assert data["answer"] == "Renew monthly."
        assert data["terminated_reason"] == "final_answer"
        assert len(data["steps"]) == 2
        assert data["llm_calls"] == 2

    def test_agent_stream_endpoint(self, tmp_path: Path) -> None:
        with TestClient(app) as client:
            self._setup(
                tmp_path,
                [
                    'Thought: search.\nAction: knowledge_search\nAction Input: {"query": "vpn"}',
                    "Thought: done.\nFinal Answer: Renew monthly.",
                ],
            )
            resp = client.post("/agent/stream", json={"question": "vpn renewal?"})
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/event-stream")
        assert "event: step" in resp.text
        assert "event: done" in resp.text
        assert "Renew monthly." in resp.text

    def test_agent_no_llm_503(self) -> None:
        with TestClient(app) as client:
            state = app.state.sales
            state.llm_client = None
            resp = client.post("/agent", json={"question": "hi"})
        assert resp.status_code == 503
