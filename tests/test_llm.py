"""Tests for reliable LLM calls: validation, retries, bounds, telemetry."""

import asyncio
import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from sales_ops.api import app
from sales_ops.errors import (
    LLMCostCapExceededError,
    LLMInvalidOutputError,
    LLMProviderError,
    LLMTimeoutError,
)
from sales_ops.ingest import Settings
from sales_ops.llm import (
    LLMClient,
    LLMCompletion,
    LLMUsage,
    OpenAICompatibleProvider,
    TelemetryStore,
    TicketSummary,
)
from sales_ops.models import Corpus, Ticket


def make_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "llm_max_retries": 2,
        "llm_timeout_seconds": 1.0,
        "llm_max_tokens": 100,
        "llm_max_cost_usd": 1.0,
        "llm_input_cost_per_1k_tokens": 0.001,
        "llm_output_cost_per_1k_tokens": 0.002,
    }
    return Settings(**(defaults | overrides))  # type: ignore[arg-type]


def valid_summary_json(**overrides: object) -> str:
    data: dict[str, object] = {
        "severity": "high",
        "category": "authentication",
        "entities": ["VPN", "Acme Corp"],
        "summary": "User cannot log in after VPN changes.",
    }
    return json.dumps(data | overrides)


class FakeProvider:
    """Deterministic LLM provider for tests — never calls a real API."""

    model = "fake-model"

    def __init__(
        self,
        outputs: list[str | Exception],
        *,
        prompt_tokens: int = 10,
        completion_tokens: int = 20,
    ) -> None:
        self._outputs = outputs
        self._usage = LLMUsage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
        )
        self.calls = 0
        self.prompts: list[str] = []

    async def complete(self, prompt: str, *, max_tokens: int) -> LLMCompletion:
        self.calls += 1
        self.prompts.append(prompt)
        output = self._outputs[self.calls - 1]
        if isinstance(output, Exception):
            raise output
        return LLMCompletion(text=output, usage=self._usage, model=self.model)

    async def complete_chat(self, prompt: str, *, max_tokens: int) -> LLMCompletion:
        self.calls += 1
        self.prompts.append(prompt)
        output = self._outputs[self.calls - 1]
        if isinstance(output, Exception):
            raise output
        return LLMCompletion(text=output, usage=self._usage, model=self.model)


def make_client(
    outputs: list[str | Exception],
    *,
    settings: Settings | None = None,
    telemetry: TelemetryStore | None = None,
    **provider_kwargs: object,
) -> tuple[LLMClient, TelemetryStore, FakeProvider]:
    telemetry = telemetry or TelemetryStore()
    provider = FakeProvider(outputs, **provider_kwargs)  # type: ignore[arg-type]
    client = LLMClient(provider, settings or make_settings(), telemetry)
    return client, telemetry, provider


# --- Schema validation ---


def test_ticket_summary_schema_accepts_valid_payload() -> None:
    summary = TicketSummary.model_validate(json.loads(valid_summary_json()))
    assert summary.severity == "high"
    assert summary.category == "authentication"
    assert summary.entities == ["VPN", "Acme Corp"]


def test_ticket_summary_schema_rejects_invalid_severity() -> None:
    with pytest.raises(ValidationError):
        TicketSummary.model_validate(json.loads(valid_summary_json(severity="catastrophic")))


# --- Reliable client ---


def test_complete_structured_returns_valid_model() -> None:
    client, telemetry, provider = make_client([valid_summary_json()])
    result = asyncio.run(client.complete_structured("prompt", TicketSummary, ticket_id="T-1"))

    assert isinstance(result, TicketSummary)
    assert result.severity == "high"
    assert provider.calls == 1
    assert len(telemetry.records) == 1
    record = telemetry.records[0]
    assert record.success is True
    assert record.attempts == 1
    assert record.ticket_id == "T-1"
    assert record.prompt_tokens == 10
    assert record.completion_tokens == 20
    assert record.total_tokens == 30
    assert record.cost_usd > 0


def test_complete_structured_retries_malformed_json() -> None:
    client, telemetry, provider = make_client(
        ["not json", valid_summary_json()],
        settings=make_settings(llm_max_retries=1),
    )
    result = asyncio.run(client.complete_structured("prompt", TicketSummary))

    assert isinstance(result, TicketSummary)
    assert provider.calls == 2
    record = telemetry.records[0]
    assert record.success is True
    assert record.attempts == 2
    assert record.prompt_tokens == 20
    assert record.completion_tokens == 40


def test_complete_structured_retries_missing_field() -> None:
    missing_summary = json.dumps({"severity": "low", "category": "billing", "entities": []})
    client, telemetry, provider = make_client(
        [missing_summary, valid_summary_json(severity="low")],
        settings=make_settings(llm_max_retries=1),
    )
    result = asyncio.run(client.complete_structured("prompt", TicketSummary))

    assert result.severity == "low"
    assert provider.calls == 2
    assert telemetry.records[0].success is True


def test_complete_structured_raises_after_retries_exhausted() -> None:
    client, telemetry, provider = make_client(
        ["bad", "still bad"],
        settings=make_settings(llm_max_retries=1),
    )
    with pytest.raises(LLMInvalidOutputError):
        asyncio.run(client.complete_structured("prompt", TicketSummary))

    assert provider.calls == 2
    record = telemetry.records[0]
    assert record.success is False
    assert record.attempts == 2
    assert record.error is not None


def test_complete_structured_enforces_timeout() -> None:
    client, telemetry, _ = make_client([TimeoutError("slow")])
    with pytest.raises(LLMTimeoutError):
        asyncio.run(client.complete_structured("prompt", TicketSummary))

    record = telemetry.records[0]
    assert record.success is False
    assert record.error == "timeout"


def test_complete_structured_wraps_provider_errors() -> None:
    client, telemetry, _ = make_client([RuntimeError("boom")])
    with pytest.raises(LLMProviderError):
        asyncio.run(client.complete_structured("prompt", TicketSummary))

    record = telemetry.records[0]
    assert record.success is False
    assert "boom" in (record.error or "")


def test_complete_structured_enforces_cost_cap() -> None:
    client, telemetry, _ = make_client(
        [valid_summary_json()],
        settings=make_settings(
            llm_max_cost_usd=0.000001,
            llm_input_cost_per_1k_tokens=1.0,
            llm_output_cost_per_1k_tokens=1.0,
        ),
    )
    with pytest.raises(LLMCostCapExceededError):
        asyncio.run(client.complete_structured("prompt", TicketSummary))

    record = telemetry.records[0]
    assert record.success is False
    assert record.error == "cost cap exceeded"


def test_openai_compatible_provider_posts_json_request() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["authorization"] = request.headers.get("authorization")
        captured["body"] = json.loads(request.content)
        return httpx.Response(
            200,
            json={
                "model": "fake-model",
                "choices": [{"message": {"content": valid_summary_json()}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 7},
            },
        )

    async def run() -> LLMCompletion:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            base_url="https://llm.test",
        ) as client:
            provider = OpenAICompatibleProvider(
                client,
                api_key=SecretStr("sk-test"),
                model="fake-model",
            )
            return await provider.complete("prompt", max_tokens=50)

    completion = asyncio.run(run())

    assert json.loads(completion.text)["severity"] == "high"
    assert completion.usage == LLMUsage(prompt_tokens=5, completion_tokens=7)
    assert completion.model == "fake-model"
    assert captured["authorization"] == "Bearer sk-test"
    body = captured["body"]
    assert isinstance(body, dict)
    assert body["response_format"] == {"type": "json_object"}
    assert body["max_tokens"] == 50


def test_openai_compatible_provider_rejects_malformed_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"unexpected": True})

    async def run() -> None:
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(handler),
            base_url="https://llm.test",
        ) as client:
            provider = OpenAICompatibleProvider(client, api_key=None, model="fake-model")
            await provider.complete("prompt", max_tokens=50)

    with pytest.raises(LLMProviderError):
        asyncio.run(run())


def test_telemetry_store_persists_jsonl(tmp_path: Path) -> None:
    path = tmp_path / "telemetry.jsonl"
    telemetry = TelemetryStore(path)
    client, _, _ = make_client([valid_summary_json()], telemetry=telemetry)
    asyncio.run(client.complete_structured("prompt", TicketSummary, ticket_id="T-9"))

    lines = path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 1
    payload = json.loads(lines[0])
    assert payload["ticket_id"] == "T-9"
    assert payload["success"] is True
    assert payload["model"] == "fake-model"


# --- API endpoint ---


def setup_fake_llm(
    outputs: list[str | Exception],
    *,
    settings: Settings | None = None,
) -> TelemetryStore:
    state = app.state.sales
    telemetry = TelemetryStore()
    state.telemetry = telemetry
    state.llm_client = LLMClient(FakeProvider(outputs), settings or make_settings(), telemetry)
    state.corpus = Corpus(
        tickets=[
            Ticket(
                id="T-1",
                title="Login fails",
                requester="jane@example.com",
                description="Cannot log in after VPN changes.",
            )
        ]
    )
    return telemetry


def test_summarize_endpoint_returns_schema_validated_summary() -> None:
    with TestClient(app) as client:
        setup_fake_llm([valid_summary_json()])
        resp = client.post("/summarize", json={"ticket_id": "T-1"})

    assert resp.status_code == 200
    body = resp.json()
    assert body["ticket_id"] == "T-1"
    assert body["summary"]["severity"] == "high"
    assert body["summary"]["category"] == "authentication"


def test_summarize_endpoint_records_telemetry() -> None:
    with TestClient(app) as client:
        setup_fake_llm([valid_summary_json()])
        resp = client.post("/summarize", json={"ticket_id": "T-1"})
        assert resp.status_code == 200
        telemetry_resp = client.get("/telemetry")

    assert telemetry_resp.status_code == 200
    records = telemetry_resp.json()
    assert len(records) == 1
    assert records[0]["success"] is True
    assert records[0]["ticket_id"] == "T-1"
    assert records[0]["total_tokens"] == 30


def test_summarize_endpoint_returns_404_for_unknown_ticket() -> None:
    with TestClient(app) as client:
        setup_fake_llm([valid_summary_json()])
        resp = client.post("/summarize", json={"ticket_id": "missing"})

    assert resp.status_code == 404


def test_summarize_endpoint_returns_503_when_llm_not_configured() -> None:
    with TestClient(app) as client:
        state = app.state.sales
        state.llm_client = None
        state.corpus = Corpus(
            tickets=[Ticket(id="T-1", title="Login fails", requester="jane@example.com")]
        )
        resp = client.post("/summarize", json={"ticket_id": "T-1"})

    assert resp.status_code == 503


def test_summarize_endpoint_returns_502_after_invalid_output_retries() -> None:
    with TestClient(app) as client:
        setup_fake_llm(
            ["bad", "still bad"],
            settings=make_settings(llm_max_retries=1),
        )
        resp = client.post("/summarize", json={"ticket_id": "T-1"})

    assert resp.status_code == 502


# --- Free-text chat + SSE streaming ---


def test_complete_text_returns_raw_text() -> None:
    client, telemetry, provider = make_client(["Hello there, how can I help?"])
    result = asyncio.run(client.complete_text("hi"))

    assert result == "Hello there, how can I help?"
    assert provider.calls == 1
    record = telemetry.records[0]
    assert record.success is True
    assert record.attempts == 1


def test_complete_text_enforces_timeout() -> None:
    client, telemetry, _ = make_client([TimeoutError("slow")])
    with pytest.raises(LLMTimeoutError):
        asyncio.run(client.complete_text("hi"))

    assert telemetry.records[0].success is False
    assert telemetry.records[0].error == "timeout"


def test_chat_stream_endpoint_streams_sse_events() -> None:
    answer = "The VPN gateway needs a certificate renewal before login will work again."
    with TestClient(app) as client:
        setup_fake_llm([answer])
        resp = client.post("/chat/stream", json={"message": "why is login failing?"})

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    body = resp.text
    assert "event: status" in body
    assert "event: token" in body
    assert "event: done" in body
    # Concatenated token payloads reconstruct the full answer.
    tokens = [
        json.loads(line.removeprefix("data: "))["text"]
        for line in body.splitlines()
        if line.startswith("data: ") and '"text"' in line
    ]
    assert " ".join(tokens) == answer


def test_chat_stream_endpoint_returns_503_when_llm_not_configured() -> None:
    with TestClient(app) as client:
        app.state.sales.llm_client = None
        resp = client.post("/chat/stream", json={"message": "hi"})

    assert resp.status_code == 503


def test_chat_stream_endpoint_emits_error_event_on_provider_failure() -> None:
    with TestClient(app) as client:
        setup_fake_llm([RuntimeError("boom")])
        resp = client.post("/chat/stream", json={"message": "hi"})

    assert resp.status_code == 200
    assert "event: error" in resp.text
    assert "boom" in resp.text


def test_cors_allows_vite_dev_origin() -> None:
    with TestClient(app) as client:
        resp = client.options(
            "/health",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
            },
        )

    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == "http://localhost:5173"
