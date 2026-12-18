"""Tests for the ingestion pipeline: loaders, retries, quality checks."""

from collections.abc import Callable
from pathlib import Path

import httpx
import pytest

from sales_ops.ingest import Settings, check_corpus, run_pipeline
from sales_ops.ingest.csv_source import load_tickets_csv
from sales_ops.ingest.markdown import load_markdown_dir
from sales_ops.ingest.rest import load_tickets_rest
from sales_ops.models import Corpus, Ticket


def make_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "rest_base_url": "https://api.test",
        "rest_timeout_seconds": 1.0,
        "rest_max_retries": 2,
        "rest_backoff_base_seconds": 0.0,
        "rest_page_size": 2,
    }
    return Settings(**(defaults | overrides))  # type: ignore[arg-type]


def ticket_payload(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "id": "T-1",
        "title": "Login fails",
        "requester": "jane@example.com",
        "description": "Cannot log in",
        "priority": "high",
        "status": "open",
    }
    return base | overrides


def mock_client(
    handler: Callable[[httpx.Request], httpx.Response],
) -> httpx.Client:
    return httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url="https://api.test",
    )


# --- Markdown loader ---


def test_markdown_loads_front_matter(tmp_path: Path) -> None:
    (tmp_path / "vpn.md").write_text(
        "---\nid: vpn-setup\ntitle: VPN Setup Guide\n---\n# VPN Setup\n\nSteps...\n",
        encoding="utf-8",
    )
    result = load_markdown_dir(tmp_path)
    assert result.skipped == 0
    assert result.items[0].id == "vpn-setup"
    assert result.items[0].title == "VPN Setup Guide"
    assert "Steps..." in result.items[0].content


def test_markdown_derives_id_and_title_without_front_matter(tmp_path: Path) -> None:
    (tmp_path / "password-reset.md").write_text(
        "# Password Reset\n\nHow to reset.\n", encoding="utf-8"
    )
    result = load_markdown_dir(tmp_path)
    assert result.items[0].id == "password-reset"
    assert result.items[0].title == "Password Reset"


def test_markdown_skips_malformed_front_matter(tmp_path: Path) -> None:
    (tmp_path / "bad.md").write_text("---\nno-colon-line\n---\nbody\n", encoding="utf-8")
    result = load_markdown_dir(tmp_path)
    assert result.items == []
    assert result.skipped == 1
    assert "bad.md" in result.errors[0]


def test_markdown_missing_directory_reports_error(tmp_path: Path) -> None:
    result = load_markdown_dir(tmp_path / "nope")
    assert result.items == []
    assert result.skipped == 1


# --- CSV loader ---


def test_csv_loads_valid_rows(tmp_path: Path) -> None:
    csv_file = tmp_path / "tickets.csv"
    csv_file.write_text(
        "id,title,requester,description,priority,status\n"
        "T-1,Login fails,jane@x.com,Cannot log in,high,open\n"
        "T-2,Slow report, bob@x.com ,,low,in_progress\n",
        encoding="utf-8",
    )
    result = load_tickets_csv(csv_file)
    assert result.skipped == 0
    assert len(result.items) == 2
    assert result.items[1].priority.value == "low"


def test_csv_skips_malformed_row(tmp_path: Path) -> None:
    csv_file = tmp_path / "tickets.csv"
    csv_file.write_text(
        "id,title,requester,description,priority,status\n"
        "T-1,Login fails,jane@x.com,desc,high,open\n"
        ",, , ,bogus,bogus\n",
        encoding="utf-8",
    )
    result = load_tickets_csv(csv_file)
    assert len(result.items) == 1
    assert result.skipped == 1
    assert "row 3" in result.errors[0]


def test_csv_missing_file_reports_error(tmp_path: Path) -> None:
    result = load_tickets_csv(tmp_path / "missing.csv")
    assert result.items == []
    assert result.skipped == 1


def test_csv_missing_columns_reports_error(tmp_path: Path) -> None:
    csv_file = tmp_path / "tickets.csv"
    csv_file.write_text("id,title\nT-1,X\n", encoding="utf-8")
    result = load_tickets_csv(csv_file)
    assert result.items == []
    assert "missing columns" in result.errors[0]


# --- REST loader ---


def test_rest_single_page() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"items": [ticket_payload()], "has_more": False})

    result = load_tickets_rest(make_settings(), client=mock_client(handler))
    assert result.skipped == 0
    assert len(result.items) == 1
    assert result.items[0].id == "T-1"


def test_rest_paginates() -> None:
    pages = {
        1: {"items": [ticket_payload(id="T-1")], "has_more": True},
        2: {"items": [ticket_payload(id="T-2")], "has_more": False},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params["page"])
        return httpx.Response(200, json=pages[page])

    result = load_tickets_rest(make_settings(), client=mock_client(handler))
    assert {t.id for t in result.items} == {"T-1", "T-2"}


def test_rest_retries_on_500_then_succeeds() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(500, json={"error": "boom"})
        return httpx.Response(200, json={"items": [ticket_payload()], "has_more": False})

    result = load_tickets_rest(make_settings(), client=mock_client(handler))
    assert calls["n"] == 2
    assert len(result.items) == 1


def test_rest_retries_exhausted_records_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"error": "down"})

    result = load_tickets_rest(make_settings(), client=mock_client(handler))
    assert result.items == []
    assert result.skipped == 1
    assert "failed after" in result.errors[0]


def test_rest_skips_invalid_record() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "items": [ticket_payload(), ticket_payload(id="  ", title="")],
                "has_more": False,
            },
        )

    result = load_tickets_rest(make_settings(), client=mock_client(handler))
    assert len(result.items) == 1
    assert result.skipped == 1


def test_rest_timeout_retries() -> None:
    calls = {"n": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 3:
            raise httpx.TimeoutException("slow", request=request)
        return httpx.Response(200, json={"items": [], "has_more": False})

    result = load_tickets_rest(make_settings(), client=mock_client(handler))
    assert calls["n"] == 3
    assert result.skipped == 0


# --- Quality checks ---


def test_quality_flags_duplicate_ids() -> None:
    corpus = Corpus(
        tickets=[
            Ticket(id="T-1", title="a", requester="r"),
            Ticket(id="T-1", title="b", requester="r"),
        ]
    )
    issues = check_corpus(corpus)
    assert any(i.severity == "error" and "duplicate" in i.message for i in issues)


def test_quality_warns_on_empty_description() -> None:
    corpus = Corpus(tickets=[Ticket(id="T-1", title="a", requester="r")])
    issues = check_corpus(corpus)
    assert any(i.severity == "warning" for i in issues)


def test_quality_clean_corpus() -> None:
    corpus = Corpus(tickets=[Ticket(id="T-1", title="a", requester="r", description="d")])
    assert check_corpus(corpus) == []


# --- Pipeline + settings ---


def test_run_pipeline_merges_sources(tmp_path: Path) -> None:
    (tmp_path / "doc.md").write_text("# Guide\n\nContent.\n", encoding="utf-8")
    csv_file = tmp_path / "tickets.csv"
    csv_file.write_text(
        "id,title,requester,description\nT-9,Issue,jane@x.com,desc\n",
        encoding="utf-8",
    )

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"items": [], "has_more": False})

    report = run_pipeline(
        make_settings(),
        markdown_dir=tmp_path,
        csv_path=csv_file,
        rest_client=mock_client(handler),
    )
    assert report.loaded == 2
    assert len(report.corpus.documents) == 1
    assert len(report.corpus.tickets) == 1
    assert report.quality_issues == []


def test_settings_reads_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SALES_REST_BASE_URL", "https://env.example.com")
    monkeypatch.setenv("SALES_REST_API_KEY", "secret-token")
    settings = Settings()
    assert settings.rest_base_url == "https://env.example.com"
    assert settings.rest_api_key is not None
    assert settings.rest_api_key.get_secret_value() == "secret-token"
