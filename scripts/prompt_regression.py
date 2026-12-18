"""Golden-set regression for Sales Ops Research prompts.

Scores every golden case on accuracy, latency, and cost against the
versioned prompt library. A prompt change is only accepted when the numbers
say it is better.

Usage:
    uv run python scripts/prompt_regression.py            # real LLM (needs SALES_LLM_*)
    uv run python scripts/prompt_regression.py --mock     # deterministic canned completions
    uv run python scripts/prompt_regression.py --min-accuracy 0.8 --report report.json
"""

import argparse
import asyncio
import json
import sys
import time
from pathlib import Path

from sales_ops.ingest import Settings
from sales_ops.llm import LLMClient, OpenAICompatibleProvider, TelemetryStore
from sales_ops.llm.schemas import TicketSummary
from sales_ops.prompts.golden import (
    CaseOutcome,
    GoldenCase,
    load_golden,
    run_golden,
)

GOLDEN_DIR = Path(__file__).resolve().parents[1] / "golden"


async def _real_run_case(llm: LLMClient, telemetry: TelemetryStore):
    async def run_case(case: GoldenCase, prompt: str) -> CaseOutcome:
        before = len(telemetry.records)
        start = time.perf_counter()
        try:
            if case.task == "ticket_summary":
                output = await llm.complete_structured(prompt, TicketSummary)
            else:
                output = await llm.complete_text(prompt)
            latency_ms = (time.perf_counter() - start) * 1000
            new_records = telemetry.records[before:]
            cost = sum(r.cost_usd for r in new_records)
            return CaseOutcome(output=output, latency_ms=latency_ms, cost_usd=cost)
        except Exception as exc:  # noqa: BLE001 - report, don't crash the run
            latency_ms = (time.perf_counter() - start) * 1000
            return CaseOutcome(latency_ms=latency_ms, error=str(exc))

    return run_case


async def _mock_run_case(case: GoldenCase, prompt: str) -> CaseOutcome:
    """Deterministic runner using each case's canned ``mock`` completion."""
    start = time.perf_counter()
    if case.mock is None:
        return CaseOutcome(error="no mock completion for case", latency_ms=0.0)
    try:
        if case.task == "ticket_summary":
            output = TicketSummary.model_validate_json(case.mock)
        else:
            output = case.mock
    except Exception as exc:  # noqa: BLE001
        return CaseOutcome(error=f"mock parse failed: {exc}", latency_ms=0.0)
    latency_ms = (time.perf_counter() - start) * 1000
    return CaseOutcome(output=output, latency_ms=latency_ms, cost_usd=0.0)


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mock", action="store_true", help="use canned completions (no API key)")
    parser.add_argument(
        "--min-accuracy", type=float, default=0.8, help="fail below this mean accuracy"
    )
    parser.add_argument("--report", type=Path, default=None, help="write JSON report here")
    parser.add_argument("--golden", type=Path, default=None, help="golden file or directory")
    args = parser.parse_args()

    golden_paths = (
        sorted(args.golden.glob("*.json"))
        if args.golden and args.golden.is_dir()
        else [args.golden]
        if args.golden
        else sorted(GOLDEN_DIR.glob("*.json"))
    )
    cases = [case for path in golden_paths for case in load_golden(path)]
    if not cases:
        print("No golden cases found.", file=sys.stderr)
        return 1

    if args.mock:
        run_case = _mock_run_case
    else:
        settings = Settings()
        if settings.llm_provider == "disabled" or (
            settings.llm_api_key is None and settings.llm_base_url is None
        ):
            print(
                "LLM is not configured (set SALES_LLM_API_KEY / SALES_LLM_BASE_URL) "
                "— use --mock for a deterministic run.",
                file=sys.stderr,
            )
            return 1
        import httpx

        base_url = settings.llm_base_url or "https://api.openai.com/v1"
        client = httpx.AsyncClient(
            base_url=base_url,
            timeout=settings.llm_timeout_seconds,
        )
        provider = OpenAICompatibleProvider(
            client,
            api_key=settings.llm_api_key,
            model=settings.llm_model,
        )
        telemetry = TelemetryStore()
        llm = LLMClient(provider, settings, telemetry)
        run_case = await _real_run_case(llm, telemetry)

    report = await run_golden(cases, run_case)
    summary = report.to_dict()
    print(json.dumps(summary, indent=2))

    if args.report:
        args.report.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        print(f"\nReport written to {args.report}")

    failed = report.mean_accuracy < args.min_accuracy
    if report.version_mismatches:
        print(
            f"\nWARNING: {len(report.version_mismatches)} case(s) pinned to a non-latest "
            f"prompt version: {report.version_mismatches}",
            file=sys.stderr,
        )
    if failed:
        print(
            f"\nFAIL: mean accuracy {report.mean_accuracy:.3f} < {args.min_accuracy}",
            file=sys.stderr,
        )
        return 1
    print(f"\nPASS: mean accuracy {report.mean_accuracy:.3f} over {len(cases)} cases")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
