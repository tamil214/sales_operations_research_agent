"""Reliable structured LLM calls with retries, bounds, and telemetry."""

import asyncio
import json
import time
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from sales_ops.errors import (
    LLMCostCapExceededError,
    LLMError,
    LLMInvalidOutputError,
    LLMProviderError,
    LLMTimeoutError,
)
from sales_ops.ingest.settings import Settings
from sales_ops.llm.provider import LLMProvider
from sales_ops.llm.schemas import LLMUsage
from sales_ops.llm.telemetry import LLMCallRecord, TelemetryStore

T = TypeVar("T", bound=BaseModel)


class LLMClient:
    """Wraps an LLM provider with validation, retries, and cost controls."""

    def __init__(
        self,
        provider: LLMProvider,
        settings: Settings,
        telemetry: TelemetryStore,
    ) -> None:
        self._provider = provider
        self._settings = settings
        self._telemetry = telemetry

    async def complete_structured(
        self,
        prompt: str,
        response_model: type[T],
        *,
        ticket_id: str | None = None,
    ) -> T:
        """Call the provider until ``response_model`` validates or retries run out."""
        started = time.perf_counter()
        prompt_tokens = 0
        completion_tokens = 0
        attempts = 0
        max_attempts = self._settings.llm_max_retries + 1

        for attempt in range(1, max_attempts + 1):
            attempts = attempt
            try:
                completion = await asyncio.wait_for(
                    self._provider.complete(
                        prompt,
                        max_tokens=self._settings.llm_max_tokens,
                    ),
                    timeout=self._settings.llm_timeout_seconds,
                )
            except LLMError:
                self._record(
                    ticket_id=ticket_id,
                    model=self._provider.model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    latency_ms=_elapsed_ms(started),
                    attempts=attempts,
                    success=False,
                    error="provider error",
                )
                raise
            except TimeoutError as exc:
                self._record(
                    ticket_id=ticket_id,
                    model=self._provider.model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    latency_ms=_elapsed_ms(started),
                    attempts=attempts,
                    success=False,
                    error="timeout",
                )
                raise LLMTimeoutError(
                    f"LLM call timed out after {self._settings.llm_timeout_seconds}s"
                ) from exc
            except Exception as exc:
                self._record(
                    ticket_id=ticket_id,
                    model=self._provider.model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    latency_ms=_elapsed_ms(started),
                    attempts=attempts,
                    success=False,
                    error=str(exc),
                )
                raise LLMProviderError(f"LLM provider call failed: {exc}") from exc

            prompt_tokens += completion.usage.prompt_tokens
            completion_tokens += completion.usage.completion_tokens
            call_cost = self._estimate_cost(completion.usage)
            if call_cost > self._settings.llm_max_cost_usd:
                self._record(
                    ticket_id=ticket_id,
                    model=completion.model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    latency_ms=_elapsed_ms(started),
                    attempts=attempts,
                    success=False,
                    error="cost cap exceeded",
                )
                raise LLMCostCapExceededError(
                    f"LLM call cost {call_cost:.6f} USD exceeded cap "
                    f"{self._settings.llm_max_cost_usd:.6f} USD"
                )

            try:
                data = json.loads(completion.text)
                result = response_model.model_validate(data)
            except (json.JSONDecodeError, ValidationError) as exc:
                if attempt == max_attempts:
                    self._record(
                        ticket_id=ticket_id,
                        model=completion.model,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        latency_ms=_elapsed_ms(started),
                        attempts=attempts,
                        success=False,
                        error=str(exc),
                    )
                    raise LLMInvalidOutputError(
                        f"LLM output failed schema validation after {attempts} attempt(s)"
                    ) from exc
                continue

            self._record(
                ticket_id=ticket_id,
                model=completion.model,
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                latency_ms=_elapsed_ms(started),
                attempts=attempts,
                success=True,
            )
            return result

        raise LLMInvalidOutputError("LLM call failed unexpectedly")

    async def complete_text(
        self,
        prompt: str,
        *,
        ticket_id: str | None = None,
    ) -> str:
        """Free-text chat completion with timeout, cost cap, and telemetry.

        Unlike :meth:`complete_structured` there is no JSON schema to
        validate — the answer is returned as-is for streaming to the UI.
        """
        started = time.perf_counter()
        try:
            completion = await asyncio.wait_for(
                self._provider.complete_chat(
                    prompt,
                    max_tokens=self._settings.llm_max_tokens,
                ),
                timeout=self._settings.llm_timeout_seconds,
            )
        except LLMError:
            self._record(
                ticket_id=ticket_id,
                model=self._provider.model,
                prompt_tokens=0,
                completion_tokens=0,
                latency_ms=_elapsed_ms(started),
                attempts=1,
                success=False,
                error="provider error",
            )
            raise
        except TimeoutError as exc:
            self._record(
                ticket_id=ticket_id,
                model=self._provider.model,
                prompt_tokens=0,
                completion_tokens=0,
                latency_ms=_elapsed_ms(started),
                attempts=1,
                success=False,
                error="timeout",
            )
            raise LLMTimeoutError(
                f"LLM call timed out after {self._settings.llm_timeout_seconds}s"
            ) from exc
        except Exception as exc:
            self._record(
                ticket_id=ticket_id,
                model=self._provider.model,
                prompt_tokens=0,
                completion_tokens=0,
                latency_ms=_elapsed_ms(started),
                attempts=1,
                success=False,
                error=str(exc),
            )
            raise LLMProviderError(f"LLM provider call failed: {exc}") from exc

        call_cost = self._estimate_cost(completion.usage)
        if call_cost > self._settings.llm_max_cost_usd:
            self._record(
                ticket_id=ticket_id,
                model=completion.model,
                prompt_tokens=completion.usage.prompt_tokens,
                completion_tokens=completion.usage.completion_tokens,
                latency_ms=_elapsed_ms(started),
                attempts=1,
                success=False,
                error="cost cap exceeded",
            )
            raise LLMCostCapExceededError(
                f"LLM call cost {call_cost:.6f} USD exceeded cap "
                f"{self._settings.llm_max_cost_usd:.6f} USD"
            )

        self._record(
            ticket_id=ticket_id,
            model=completion.model,
            prompt_tokens=completion.usage.prompt_tokens,
            completion_tokens=completion.usage.completion_tokens,
            latency_ms=_elapsed_ms(started),
            attempts=1,
            success=True,
        )
        return completion.text

    def _estimate_cost(self, usage: LLMUsage) -> float:
        return (usage.prompt_tokens / 1000) * self._settings.llm_input_cost_per_1k_tokens + (
            usage.completion_tokens / 1000
        ) * self._settings.llm_output_cost_per_1k_tokens

    def _record(
        self,
        *,
        ticket_id: str | None,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        latency_ms: float,
        attempts: int,
        success: bool,
        error: str | None = None,
    ) -> None:
        usage = LLMUsage(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)
        self._telemetry.record(
            LLMCallRecord(
                ticket_id=ticket_id,
                model=model,
                prompt_tokens=usage.prompt_tokens,
                completion_tokens=usage.completion_tokens,
                total_tokens=usage.total_tokens,
                cost_usd=self._estimate_cost(usage),
                latency_ms=latency_ms,
                attempts=attempts,
                success=success,
                error=error,
            )
        )


def _elapsed_ms(started: float) -> float:
    return (time.perf_counter() - started) * 1000
