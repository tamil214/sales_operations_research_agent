"""Async FastAPI service exposing the Sales Ops Research ingestion pipeline.

Endpoints:
- ``GET  /health``      — liveness probe, always cheap.
- ``POST /ingest``      — run the pipeline over the requested sources.
- ``GET  /documents``   — list documents from the most recent corpus.
- ``POST /summarize``   — schema-validated LLM ticket summary.
- ``POST /chat/stream`` — SSE-streamed free-text chat answer.
- ``POST /ask``         — grounded RAG answer with citations.
- ``GET  /telemetry``   — recorded LLM token/cost telemetry.

Concurrency is bounded by ``_ingest_semaphore`` so a burst of requests
cannot overwhelm the rate-limited upstream REST source.
"""

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from langgraph.checkpoint.memory import MemorySaver
from langgraph.types import Command
from pydantic import BaseModel, Field

from sales_ops.agent import AgentTools, ReActAgent
from sales_ops.agent.graph import build_agent_graph, stream_graph_events
from sales_ops.agent.models import AgentResult, AgentStep
from sales_ops.agent.team import TeamState, build_team_graph, stream_team_events
from sales_ops.errors import LLMCostCapExceededError, LLMError, LLMTimeoutError
from sales_ops.ingest import Settings, run_pipeline
from sales_ops.llm import (
    LLMCallRecord,
    LLMClient,
    OpenAICompatibleProvider,
    TelemetryStore,
    TicketSummary,
    ticket_summary_prompt,
)
from sales_ops.memory import ConversationMemory
from sales_ops.models import Corpus
from sales_ops.rag import VectorStore
from sales_ops.rag.embeddings import HashEmbeddingFunction
from sales_ops.rag.lcel import LCELRAGPipeline


class _State:
    """Mutable service state: settings, clients, corpus, LLM, telemetry."""

    def __init__(self) -> None:
        self.settings = Settings()
        self.rest_client = httpx.Client(base_url=self.settings.rest_base_url)
        self.corpus = Corpus()
        self.telemetry = TelemetryStore(self.settings.llm_telemetry_path)
        self.llm_http_client: httpx.AsyncClient | None = None
        self.llm_client: LLMClient | None = None
        embedding = HashEmbeddingFunction() if self.settings.rag_embedding == "hash" else None
        self.vector_store = VectorStore(self.settings.vector_db_path, embedding_function=embedding)
        self._configure_llm()
        self.memory = ConversationMemory()
        self.rag_pipeline = LCELRAGPipeline(
            self.vector_store, self.llm_client, self.settings, memory=self.memory
        )
        self.agent_tools = AgentTools(self.vector_store, self.corpus)
        self.agent_checkpointer = MemorySaver()

    def _configure_llm(self) -> None:
        if self.settings.llm_provider == "disabled":
            return
        if self.settings.llm_api_key is None and self.settings.llm_base_url is None:
            return
        base_url = self.settings.llm_base_url or "https://api.openai.com/v1"
        self.llm_http_client = httpx.AsyncClient(
            base_url=base_url,
            timeout=self.settings.llm_timeout_seconds,
        )
        provider = OpenAICompatibleProvider(
            self.llm_http_client,
            api_key=self.settings.llm_api_key,
            model=self.settings.llm_model,
        )
        self.llm_client = LLMClient(provider, self.settings, self.telemetry)

    async def aclose(self) -> None:
        self.rest_client.close()
        if self.llm_http_client is not None:
            await self.llm_http_client.aclose()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    app.state.sales = _State()
    yield
    await app.state.sales.aclose()


app = FastAPI(title="Sales Ops Research API", version="0.1.0", lifespan=lifespan)

# Allow the Vite dev server (and any configured origins) to call the API.
_cors_origins = [o.strip() for o in Settings().cors_origins.split(",") if o.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Bound concurrent ingestions so we never overwhelm upstream sources.
_ingest_semaphore = asyncio.Semaphore(5)


# --- Contracts ---


class IngestRequest(BaseModel):
    """Which sources to ingest. ``None`` disables a source."""

    markdown_dir: str | None = None
    csv_path: str | None = None
    include_rest: bool = True


class QualityIssueOut(BaseModel):
    severity: str
    source: str
    message: str


class IngestResponse(BaseModel):
    loaded: int
    skipped: int
    errors: list[str]
    quality_issues: list[QualityIssueOut]
    documents: int
    tickets: int


class DocumentSummary(BaseModel):
    id: str
    title: str
    source_uri: str


class HealthResponse(BaseModel):
    status: str = "ok"


class SummarizeRequest(BaseModel):
    ticket_id: str = Field(min_length=1, max_length=64)


class SummarizeResponse(BaseModel):
    ticket_id: str
    summary: TicketSummary


class ChatRequest(BaseModel):
    """A single user chat message for the streaming endpoint."""

    message: str = Field(min_length=1, max_length=2000)


class AskRequest(BaseModel):
    """A question to answer from the ingested corpus."""

    question: str = Field(min_length=1, max_length=2000)
    session_id: str | None = Field(default=None, max_length=64)


class AgentRequest(BaseModel):
    """A question for the bounded ReAct agent."""

    question: str = Field(min_length=1, max_length=2000)
    max_steps: int = Field(default=6, ge=1, le=20)


class AgentStepOut(BaseModel):
    step: int
    thought: str
    action: str
    action_input: str
    observation: str
    error: str | None = None


class AgentResponse(BaseModel):
    answer: str
    steps: list[AgentStepOut]
    terminated_reason: str
    llm_calls: int
    total_cost_usd: float


class CitationOut(BaseModel):
    document_id: str
    document_title: str
    source_uri: str
    chunk_id: str
    score: float


class AskResponse(BaseModel):
    answer: str
    citations: list[CitationOut]
    grounded: bool
    top_score: float


# --- Endpoints ---


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Liveness probe — must stay cheap and dependency-free."""
    return HealthResponse()


@app.post("/ingest", response_model=IngestResponse)
async def ingest(req: IngestRequest) -> IngestResponse:
    """Run the ingestion pipeline over the requested sources."""
    state: _State = app.state.sales

    async with _ingest_semaphore:
        # run_pipeline is synchronous — offload to a thread so the event
        # loop stays free for other requests.
        report = await asyncio.to_thread(
            run_pipeline,
            state.settings,
            markdown_dir=req.markdown_dir,
            csv_path=req.csv_path,
            rest_client=state.rest_client,
            include_rest=req.include_rest,
        )

    state.corpus = report.corpus
    state.agent_tools = AgentTools(state.vector_store, state.corpus)
    # Index the new corpus into the vector store (sync Chroma work → thread).
    await asyncio.to_thread(state.rag_pipeline.index_corpus, state.corpus)
    return IngestResponse(
        loaded=report.loaded,
        skipped=report.skipped,
        errors=report.errors,
        quality_issues=[
            QualityIssueOut(severity=i.severity, source=i.source, message=i.message)
            for i in report.quality_issues
        ],
        documents=len(report.corpus.documents),
        tickets=len(report.corpus.tickets),
    )


@app.get("/documents", response_model=list[DocumentSummary])
def list_documents() -> list[DocumentSummary]:
    """List documents from the most recently ingested corpus."""
    state: _State = app.state.sales
    return [
        DocumentSummary(id=d.id, title=d.title, source_uri=d.source_uri)
        for d in state.corpus.documents
    ]


@app.post("/summarize", response_model=SummarizeResponse)
async def summarize(req: SummarizeRequest) -> SummarizeResponse:
    """Summarize a ticket with schema-validated, cost-bounded LLM output."""
    state: _State = app.state.sales
    ticket = next((t for t in state.corpus.tickets if t.id == req.ticket_id), None)
    if ticket is None:
        raise HTTPException(status_code=404, detail=f"ticket {req.ticket_id!r} not found")
    if state.llm_client is None:
        raise HTTPException(status_code=503, detail="LLM provider is not configured")

    try:
        summary = await state.llm_client.complete_structured(
            ticket_summary_prompt(ticket),
            TicketSummary,
            ticket_id=ticket.id,
        )
    except LLMTimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except LLMCostCapExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    return SummarizeResponse(ticket_id=ticket.id, summary=summary)


def _sse(event: str, data: dict[str, object]) -> str:
    """Format one Server-Sent Events frame."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _chunk_text(text: str, words_per_chunk: int = 5) -> list[str]:
    """Split ``text`` into small chunks for incremental SSE delivery."""
    words = text.split(" ")
    return [" ".join(words[i : i + words_per_chunk]) for i in range(0, len(words), words_per_chunk)]


@app.post("/chat/stream")
async def chat_stream(req: ChatRequest, request: Request) -> StreamingResponse:
    """Stream a free-text chat answer as Server-Sent Events.

    Event types: ``status`` (connecting/stopped), ``token`` (text chunk),
    ``done`` (full answer), ``error`` (kind + message). The generator checks
    ``request.is_disconnected()`` between chunks so a client that presses
    stop or navigates away stops the work cleanly.
    """
    state: _State = app.state.sales
    llm_client = state.llm_client
    if llm_client is None:
        raise HTTPException(status_code=503, detail="LLM provider is not configured")

    async def events() -> AsyncIterator[str]:
        yield _sse("status", {"stage": "connecting"})
        try:
            text = await llm_client.complete_text(req.message)
        except LLMTimeoutError as exc:
            yield _sse("error", {"kind": "timeout", "message": str(exc)})
            return
        except LLMCostCapExceededError as exc:
            yield _sse("error", {"kind": "cost_cap", "message": str(exc)})
            return
        except LLMError as exc:
            yield _sse("error", {"kind": "provider", "message": str(exc)})
            return

        for chunk in _chunk_text(text):
            if await request.is_disconnected():
                yield _sse("status", {"stage": "stopped"})
                return
            yield _sse("token", {"text": chunk})
            await asyncio.sleep(0.02)
        yield _sse("done", {"message": text})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.post("/ask", response_model=AskResponse)
async def ask(req: AskRequest) -> AskResponse:
    """Answer a question from the corpus with inline citations.

    Retrieval is synchronous Chroma work (offloaded to a thread); generation
    uses the configured LLM when available, else an extractive fallback.
    """
    state: _State = app.state.sales
    result = await state.rag_pipeline.ask(req.question, session_id=req.session_id)
    return AskResponse(
        answer=result.answer,
        citations=[
            CitationOut(
                document_id=c.document_id,
                document_title=c.document_title,
                source_uri=c.source_uri,
                chunk_id=c.chunk_id,
                score=round(c.score, 4),
            )
            for c in result.citations
        ],
        grounded=result.grounded,
        top_score=round(result.top_score, 4),
    )


@app.post("/ask/stream")
async def ask_stream(req: AskRequest, request: Request) -> StreamingResponse:
    """Stream a grounded RAG answer as Server-Sent Events (Day 13).

    Event types: ``token`` (answer text), ``done`` (grounded + citations +
    top_score). The LCEL chain's output is streamed end to end into the UI.
    """
    state: _State = app.state.sales

    async def events() -> AsyncIterator[str]:
        try:
            async for event in state.rag_pipeline.ask_stream(
                req.question, session_id=req.session_id
            ):
                if await request.is_disconnected():
                    yield _sse("status", {"stage": "stopped"})
                    return
                yield _sse(str(event["type"]), {k: v for k, v in event.items() if k != "type"})
        except LLMTimeoutError as exc:
            yield _sse("error", {"kind": "timeout", "message": str(exc)})
        except LLMCostCapExceededError as exc:
            yield _sse("error", {"kind": "cost_cap", "message": str(exc)})
        except LLMError as exc:
            yield _sse("error", {"kind": "provider", "message": str(exc)})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


def _agent_response(result: AgentResult) -> AgentResponse:
    return AgentResponse(
        answer=result.answer,
        steps=[
            AgentStepOut(
                step=s.step,
                thought=s.thought,
                action=s.action,
                action_input=s.action_input,
                observation=s.observation,
                error=s.error,
            )
            for s in result.steps
        ],
        terminated_reason=result.terminated_reason,
        llm_calls=result.llm_calls,
        total_cost_usd=round(result.total_cost_usd, 6),
    )


@app.post("/agent", response_model=AgentResponse)
async def agent(req: AgentRequest) -> AgentResponse:
    """Run the bounded ReAct agent and return its answer + decision log."""
    state: _State = app.state.sales
    if state.llm_client is None:
        raise HTTPException(status_code=503, detail="LLM provider is not configured")
    agent = ReActAgent(
        state.llm_client,
        state.agent_tools,
        state.settings,
        max_steps=req.max_steps,
        telemetry=state.telemetry,
    )
    try:
        result = await agent.run(req.question)
    except LLMTimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except LLMCostCapExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return _agent_response(result)


@app.post("/agent/stream")
async def agent_stream(req: AgentRequest, request: Request) -> StreamingResponse:
    """Stream the agent's reasoning trace as SSE, then the final answer."""
    state: _State = app.state.sales
    if state.llm_client is None:
        raise HTTPException(status_code=503, detail="LLM provider is not configured")
    agent = ReActAgent(
        state.llm_client,
        state.agent_tools,
        state.settings,
        max_steps=req.max_steps,
        telemetry=state.telemetry,
    )

    async def events() -> AsyncIterator[str]:
        try:
            async for event in agent.run_stream(req.question):
                if await request.is_disconnected():
                    yield _sse("status", {"stage": "stopped"})
                    return
                if event["type"] == "step":
                    yield _sse("step", event["data"])
                elif event["type"] == "done":
                    payload = _agent_response(event["result"]).model_dump()
                    yield _sse("done", payload)
        except LLMTimeoutError as exc:
            yield _sse("error", {"kind": "timeout", "message": str(exc)})
        except LLMCostCapExceededError as exc:
            yield _sse("error", {"kind": "cost_cap", "message": str(exc)})
        except LLMError as exc:
            yield _sse("error", {"kind": "provider", "message": str(exc)})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


class AgentResumeRequest(BaseModel):
    """Resume an interrupted graph run with an approval decision."""

    thread_id: str = Field(min_length=1, max_length=200)
    decision: str = Field(pattern="^(approve|reject)$")


class GraphRunResponse(BaseModel):
    """Result of a graph run — either finished or paused for approval."""

    status: str  # "done" | "interrupted"
    thread_id: str
    result: AgentResponse | None = None
    interrupt: dict[str, Any] | None = None


@app.post("/agent/graph", response_model=GraphRunResponse)
async def agent_graph(req: AgentRequest) -> GraphRunResponse:
    """Run the LangGraph agent; returns the answer or an approval interrupt."""
    state: _State = app.state.sales
    if state.llm_client is None:
        raise HTTPException(status_code=503, detail="LLM provider is not configured")
    thread_id = uuid.uuid4().hex
    graph = build_agent_graph(
        state.llm_client,
        state.agent_tools,
        state.settings,
        max_steps=req.max_steps,
        telemetry=state.telemetry,
        checkpointer=state.agent_checkpointer,
    )
    config = {"configurable": {"thread_id": thread_id}}
    initial: dict[str, Any] = {
        "question": req.question,
        "observations": [],
        "steps": [],
        "llm_calls": 0,
        "cost_before": sum(r.cost_usd for r in state.telemetry.records),
        "pending_action": None,
        "consecutive_failures": 0,
        "answer": None,
        "terminated_reason": None,
        "thread_id": thread_id,
    }
    try:
        final = await graph.ainvoke(initial, config)
    except LLMTimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except LLMCostCapExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    interrupts = final.get("__interrupt__") or []
    if interrupts:
        payload = getattr(interrupts[0], "value", interrupts[0])
        return GraphRunResponse(
            status="interrupted",
            thread_id=thread_id,
            interrupt=payload if isinstance(payload, dict) else {"value": payload},
        )
    result = AgentResult(
        answer=final.get("answer") or "",
        steps=[AgentStep(**s) for s in final.get("steps") or []],
        terminated_reason=final.get("terminated_reason") or "final_answer",
        llm_calls=final.get("llm_calls", 0),
        total_cost_usd=sum(r.cost_usd for r in state.telemetry.records) - initial["cost_before"],
    )
    return GraphRunResponse(status="done", thread_id=thread_id, result=_agent_response(result))


@app.post("/agent/graph/resume", response_model=GraphRunResponse)
async def agent_graph_resume(req: AgentResumeRequest) -> GraphRunResponse:
    """Resume an interrupted graph run from its last checkpoint."""
    state: _State = app.state.sales
    if state.llm_client is None:
        raise HTTPException(status_code=503, detail="LLM provider is not configured")
    graph = build_agent_graph(
        state.llm_client,
        state.agent_tools,
        state.settings,
        telemetry=state.telemetry,
        checkpointer=state.agent_checkpointer,
    )
    config = {"configurable": {"thread_id": req.thread_id}}
    try:
        final = await graph.ainvoke(Command(resume=req.decision), config)
    except LLMTimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except LLMCostCapExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    interrupts = final.get("__interrupt__") or []
    if interrupts:
        payload = getattr(interrupts[0], "value", interrupts[0])
        return GraphRunResponse(
            status="interrupted",
            thread_id=req.thread_id,
            interrupt=payload if isinstance(payload, dict) else {"value": payload},
        )
    result = AgentResult(
        answer=final.get("answer") or "",
        steps=[AgentStep(**s) for s in final.get("steps") or []],
        terminated_reason=final.get("terminated_reason") or "final_answer",
        llm_calls=final.get("llm_calls", 0),
        total_cost_usd=0.0,
    )
    return GraphRunResponse(status="done", thread_id=req.thread_id, result=_agent_response(result))


@app.post("/agent/graph/stream")
async def agent_graph_stream(req: AgentRequest, request: Request) -> StreamingResponse:
    """Stream LangGraph node events as SSE, including interrupts."""
    state: _State = app.state.sales
    if state.llm_client is None:
        raise HTTPException(status_code=503, detail="LLM provider is not configured")
    thread_id = uuid.uuid4().hex
    graph = build_agent_graph(
        state.llm_client,
        state.agent_tools,
        state.settings,
        max_steps=req.max_steps,
        telemetry=state.telemetry,
        checkpointer=state.agent_checkpointer,
    )

    async def events() -> AsyncIterator[str]:
        try:
            async for event in stream_graph_events(
                graph,
                req.question,
                thread_id=thread_id,
                max_steps=req.max_steps,
                telemetry=state.telemetry,
            ):
                if await request.is_disconnected():
                    yield _sse("status", {"stage": "stopped"})
                    return
                if event["type"] == "node":
                    yield _sse("node", {"node": event["node"], "data": event["data"]})
                elif event["type"] == "interrupt":
                    yield _sse(
                        "interrupt",
                        {"thread_id": event["thread_id"], "payload": event["payload"]},
                    )
                elif event["type"] == "done":
                    yield _sse("done", event["result"])
        except LLMTimeoutError as exc:
            yield _sse("error", {"kind": "timeout", "message": str(exc)})
        except LLMCostCapExceededError as exc:
            yield _sse("error", {"kind": "cost_cap", "message": str(exc)})
        except LLMError as exc:
            yield _sse("error", {"kind": "provider", "message": str(exc)})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


_STEP_FIELDS = {"step", "thought", "action", "action_input", "observation", "error"}


def _graph_result(
    final: dict[str, Any], cost_before: float, telemetry: TelemetryStore
) -> AgentResponse:
    """Build an AgentResponse from a finished graph state dict."""
    result = AgentResult(
        answer=final.get("answer") or "",
        steps=[
            AgentStep(**{k: v for k, v in s.items() if k in _STEP_FIELDS})
            for s in final.get("steps") or []
        ],
        terminated_reason=final.get("terminated_reason") or "final_answer",
        llm_calls=final.get("llm_calls", 0),
        total_cost_usd=sum(r.cost_usd for r in telemetry.records) - cost_before,
    )
    return _agent_response(result)


def _interrupt_response(final: dict[str, Any], thread_id: str) -> GraphRunResponse:
    """Build an interrupted GraphRunResponse from a paused graph state."""
    interrupts = final.get("__interrupt__") or []
    payload = getattr(interrupts[0], "value", interrupts[0]) if interrupts else {}
    return GraphRunResponse(
        status="interrupted",
        thread_id=thread_id,
        interrupt=payload if isinstance(payload, dict) else {"value": payload},
    )


@app.post("/agent/team", response_model=GraphRunResponse)
async def agent_team(req: AgentRequest) -> GraphRunResponse:
    """Run the Day 16 team graph; returns the answer or an approval interrupt."""
    state: _State = app.state.sales
    if state.llm_client is None:
        raise HTTPException(status_code=503, detail="LLM provider is not configured")
    thread_id = uuid.uuid4().hex
    graph = build_team_graph(
        state.llm_client,
        state.agent_tools,
        state.settings,
        max_steps=req.max_steps * 2,  # team runs more nodes per question
        telemetry=state.telemetry,
        checkpointer=state.agent_checkpointer,
    )
    config = {"configurable": {"thread_id": thread_id}}
    cost_before = sum(r.cost_usd for r in state.telemetry.records)
    initial: TeamState = {
        "question": req.question,
        "route": None,
        "findings": [],
        "resolution": [],
        "observations": [],
        "steps": [],
        "llm_calls": 0,
        "cost_before": cost_before,
        "pending_action": None,
        "pending_write": None,
        "answer": None,
        "terminated_reason": None,
        "thread_id": thread_id,
    }
    try:
        final = await graph.ainvoke(initial, config)
    except LLMTimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except LLMCostCapExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if final.get("__interrupt__"):
        return _interrupt_response(final, thread_id)
    return GraphRunResponse(
        status="done",
        thread_id=thread_id,
        result=_graph_result(final, cost_before, state.telemetry),
    )


@app.post("/agent/team/resume", response_model=GraphRunResponse)
async def agent_team_resume(req: AgentResumeRequest) -> GraphRunResponse:
    """Resume an interrupted team run (e.g. approve/reject a write)."""
    state: _State = app.state.sales
    if state.llm_client is None:
        raise HTTPException(status_code=503, detail="LLM provider is not configured")
    graph = build_team_graph(
        state.llm_client,
        state.agent_tools,
        state.settings,
        telemetry=state.telemetry,
        checkpointer=state.agent_checkpointer,
    )
    config = {"configurable": {"thread_id": req.thread_id}}
    try:
        final = await graph.ainvoke(Command(resume=req.decision), config)
    except LLMTimeoutError as exc:
        raise HTTPException(status_code=504, detail=str(exc)) from exc
    except LLMCostCapExceededError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc
    except LLMError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    if final.get("__interrupt__"):
        return _interrupt_response(final, req.thread_id)
    return GraphRunResponse(
        status="done",
        thread_id=req.thread_id,
        result=_graph_result(final, 0.0, state.telemetry),
    )


@app.post("/agent/team/stream")
async def agent_team_stream(req: AgentRequest, request: Request) -> StreamingResponse:
    """Stream team graph node events as SSE, including approval interrupts."""
    state: _State = app.state.sales
    if state.llm_client is None:
        raise HTTPException(status_code=503, detail="LLM provider is not configured")
    thread_id = uuid.uuid4().hex
    graph = build_team_graph(
        state.llm_client,
        state.agent_tools,
        state.settings,
        max_steps=req.max_steps * 2,
        telemetry=state.telemetry,
        checkpointer=state.agent_checkpointer,
    )

    async def events() -> AsyncIterator[str]:
        try:
            async for event in stream_team_events(
                graph,
                req.question,
                thread_id=thread_id,
                max_steps=req.max_steps * 2,
                telemetry=state.telemetry,
            ):
                if await request.is_disconnected():
                    yield _sse("status", {"stage": "stopped"})
                    return
                if event["type"] == "node":
                    yield _sse("node", {"node": event["node"], "data": event["data"]})
                elif event["type"] == "interrupt":
                    yield _sse(
                        "interrupt",
                        {"thread_id": event["thread_id"], "payload": event["payload"]},
                    )
                elif event["type"] == "done":
                    yield _sse("done", event["result"])
        except LLMTimeoutError as exc:
            yield _sse("error", {"kind": "timeout", "message": str(exc)})
        except LLMCostCapExceededError as exc:
            yield _sse("error", {"kind": "cost_cap", "message": str(exc)})
        except LLMError as exc:
            yield _sse("error", {"kind": "provider", "message": str(exc)})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
            "Connection": "keep-alive",
        },
    )


@app.get("/report")
def report() -> dict[str, Any]:
    """Return a domain-specific report built from the current corpus."""
    from sales_ops.domain import build_report

    state: _State = app.state.sales
    return build_report(state.corpus)


@app.get("/telemetry", response_model=list[LLMCallRecord])
def list_telemetry() -> list[LLMCallRecord]:
    """Return recorded LLM token/cost telemetry."""
    state: _State = app.state.sales
    return state.telemetry.records


# --- Static client (production packaging) ---
#
# When ``web/dist`` exists (after ``npm run build`` or inside the Docker
# image), the API serves the React client itself: hashed assets under
# ``/assets`` and an SPA fallback that returns ``index.html`` for any
# unmatched GET path. API routes are registered above, so they always win.

_WEB_DIST = Path(__file__).resolve().parents[2] / "web" / "dist"

if _WEB_DIST.is_dir():
    app.mount("/assets", StaticFiles(directory=_WEB_DIST / "assets"), name="web-assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa_fallback(full_path: str) -> FileResponse:
        """Serve the React app for client-side routes (e.g. /chat)."""
        candidate = _WEB_DIST / full_path
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return FileResponse(_WEB_DIST / "index.html")
