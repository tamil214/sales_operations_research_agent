"""Tests for the Sales Ops Research FastAPI service."""

from collections.abc import Callable
from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from sales_ops.api import app


def mock_client(
    handler: Callable[[httpx.Request], httpx.Response],
) -> httpx.Client:
    return httpx.Client(
        transport=httpx.MockTransport(handler),
        base_url="https://api.test",
    )


def empty_rest_handler(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"items": [], "has_more": False})


def use_mock_rest() -> None:
    """Point the app's REST client at an empty mock (call inside `with`)."""
    app.state.sales.rest_client = mock_client(empty_rest_handler)


def test_health() -> None:
    with TestClient(app) as client:
        use_mock_rest()
        resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_ingest_validation_error() -> None:
    with TestClient(app) as client:
        use_mock_rest()
        resp = client.post("/ingest", json={"markdown_dir": 123})
    assert resp.status_code == 422


def test_documents_empty_before_ingest() -> None:
    with TestClient(app) as client:
        use_mock_rest()
        resp = client.get("/documents")
    assert resp.status_code == 200
    assert resp.json() == []


def test_ingest_markdown_and_list_documents(tmp_path: Path) -> None:
    (tmp_path / "guide.md").write_text(
        "---\nid: guide-1\ntitle: Setup Guide\n---\n# Setup\n\nSteps.\n",
        encoding="utf-8",
    )
    with TestClient(app) as client:
        use_mock_rest()
        resp = client.post(
            "/ingest",
            json={"markdown_dir": str(tmp_path), "include_rest": False},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["loaded"] == 1
        assert body["documents"] == 1
        assert body["skipped"] == 0

        docs = client.get("/documents")
        assert docs.status_code == 200
        assert docs.json() == [
            {
                "id": "guide-1",
                "title": "Setup Guide",
                "source_uri": (tmp_path / "guide.md").as_uri(),
            }
        ]


def test_ingest_reports_skipped_rows(tmp_path: Path) -> None:
    csv_file = tmp_path / "tickets.csv"
    csv_file.write_text(
        "id,title,requester,description\nT-1,Login fails,jane@x.com,desc\n,, , ,\n",
        encoding="utf-8",
    )
    with TestClient(app) as client:
        use_mock_rest()
        resp = client.post(
            "/ingest",
            json={"csv_path": str(csv_file), "include_rest": False},
        )
        body = resp.json()
        assert body["loaded"] == 1
        assert body["skipped"] == 1
        assert body["tickets"] == 1
        assert any("row 3" in e for e in body["errors"])
