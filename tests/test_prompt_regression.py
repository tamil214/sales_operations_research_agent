"""Tests for the versioned prompt library and golden-set regression."""

import asyncio
import json
from pathlib import Path

import pytest

from sales_ops.llm.schemas import TicketSummary
from sales_ops.prompts import (
    CHAT_SYSTEM_V1,
    JSON_SYSTEM_V1,
    TICKET_SUMMARY_V1,
    get_prompt,
    list_prompts,
)
from sales_ops.prompts.base import Prompt
from sales_ops.prompts.golden import (
    CaseOutcome,
    GoldenCase,
    load_golden,
    render_case_prompt,
    run_golden,
    score_chat,
    score_ticket_summary,
)

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "golden"


class TestPromptLibrary:
    def test_prompts_are_registered_and_versioned(self) -> None:
        ids = {p.id for p in list_prompts()}
        assert {"ticket_summary", "chat_system", "chat_user", "json_system"} <= ids
        for prompt in list_prompts():
            assert prompt.version
            assert prompt.template.strip()

    def test_get_prompt_by_id_and_version(self) -> None:
        assert get_prompt("ticket_summary").version == "1.0.0"
        assert get_prompt("ticket_summary", "1.0.0") is TICKET_SUMMARY_V1
        assert get_prompt("chat_system") is CHAT_SYSTEM_V1
        assert get_prompt("json_system") is JSON_SYSTEM_V1

    def test_get_prompt_unknown_raises(self) -> None:
        with pytest.raises(KeyError, match="unknown prompt"):
            get_prompt("nope")

    def test_render_requires_all_variables(self) -> None:
        prompt = Prompt(id="t", version="1.0.0", template="Hello {name}, {thing}!")
        assert prompt.render(name="Ada", thing="world") == "Hello Ada, world!"
        with pytest.raises(KeyError, match="missing variables"):
            prompt.render(name="Ada")
        with pytest.raises(KeyError, match="unused variables"):
            prompt.render(name="Ada", thing="world", extra=1)

    def test_ticket_summary_prompt_renders_schema_and_fields(self) -> None:
        from sales_ops.models import Ticket

        ticket = Ticket(id="T-1", title="VPN drops", requester="a@b.c", description="drops hourly")
        rendered = TICKET_SUMMARY_V1.render(
            schema="{}",
            ticket_id=ticket.id,
            title=ticket.title,
            requester=ticket.requester,
            priority=ticket.priority.value,
            status=ticket.status.value,
            description=ticket.description,
        )
        assert "T-1" in rendered and "VPN drops" in rendered and "{}" in rendered


class TestScoring:
    def test_score_ticket_summary_perfect(self) -> None:
        summary = TicketSummary(
            severity="high",
            category="authentication",
            entities=["vpn", "certificate"],
            summary="The VPN certificate needs renewal.",
        )
        expect = {
            "severity": "high",
            "category": "authentication",
            "entities": ["vpn", "certificate"],
            "summary_keywords": ["certificate", "renewal"],
        }
        assert score_ticket_summary(summary, expect) == pytest.approx(1.0)

    def test_score_ticket_summary_partial(self) -> None:
        summary = TicketSummary(
            severity="low",
            category="billing",
            entities=[],
            summary="An invoice question.",
        )
        expect = {
            "severity": "high",
            "category": "billing",
            "entities": ["vpn"],
            "summary_keywords": ["invoice"],
        }
        # category (0.2) + summary keyword (0.25) = 0.45
        assert score_ticket_summary(summary, expect) == pytest.approx(0.45)

    def test_score_chat_keyword_coverage(self) -> None:
        assert score_chat("reset your password here", {"keywords": ["password", "reset"]}) == 1.0
        assert score_chat("nothing relevant", {"keywords": ["password", "reset"]}) == 0.0


class TestGoldenSet:
    def test_golden_files_load(self) -> None:
        ticket_cases = load_golden(GOLDEN_DIR / "ticket_summary.json")
        chat_cases = load_golden(GOLDEN_DIR / "chat.json")
        assert len(ticket_cases) >= 10
        assert len(chat_cases) >= 10
        for case in ticket_cases + chat_cases:
            assert case.prompt_version == "1.0.0"
            assert case.mock is not None

    def test_render_case_prompt(self) -> None:
        case = GoldenCase(
            id="x",
            prompt_id="chat_user",
            prompt_version="1.0.0",
            task="chat",
            input={"message": "hello"},
            expect={},
        )
        assert render_case_prompt(case) == "hello"

    def test_run_golden_mock_passes(self) -> None:
        """The golden set passes against canned completions (deterministic CI)."""
        cases = [
            *load_golden(GOLDEN_DIR / "ticket_summary.json"),
            *load_golden(GOLDEN_DIR / "chat.json"),
        ]

        async def run_case(case: GoldenCase, prompt: str) -> CaseOutcome:
            assert prompt  # rendered prompt is non-empty
            if case.task == "ticket_summary":
                return CaseOutcome(output=TicketSummary.model_validate_json(case.mock or "{}"))
            return CaseOutcome(output=case.mock or "")

        report = asyncio.run(run_golden(cases, run_case))
        assert report.mean_accuracy == pytest.approx(1.0)
        assert report.version_mismatches == []
        assert len(report.cases) == len(cases)

    def test_run_golden_flags_version_mismatch(self) -> None:
        case = GoldenCase(
            id="stale",
            prompt_id="ticket_summary",
            prompt_version="0.0.1",  # not the latest
            task="ticket_summary",
            input={
                "id": "T-1",
                "title": "t",
                "requester": "r",
                "priority": "low",
                "status": "open",
                "description": "d",
            },
            expect={},
            mock="{}",
        )

        async def run_case(case: GoldenCase, prompt: str) -> CaseOutcome:
            return CaseOutcome(output=None, error="skip")

        report = asyncio.run(run_golden([case], run_case))
        assert report.cases[0].version_mismatch is True

    def test_golden_json_is_valid(self) -> None:
        for path in GOLDEN_DIR.glob("*.json"):
            json.loads(path.read_text(encoding="utf-8"))
