"""Loader for a paginated REST ticket source.

Handles flaky behaviour: timeouts, connection errors, HTTP 429 and 5xx are
retried with exponential backoff. Records that fail validation are skipped.
A source-level failure (retries exhausted, bad payload) is reported in
``errors`` rather than raised, so one bad source doesn't kill the run.
"""

import time

import httpx
from pydantic import ValidationError as PydanticValidationError

from sales_ops.ingest.settings import Settings
from sales_ops.ingest.types import SourceResult
from sales_ops.models import Ticket

_RETRYABLE_STATUSES = {429, 500, 502, 503, 504}


def _request_with_retry(
    client: httpx.Client,
    url: str,
    params: dict[str, int | str],
    settings: Settings,
) -> httpx.Response:
    """GET ``url`` with retries and exponential backoff."""
    headers = {}
    if settings.rest_api_key is not None:
        headers["Authorization"] = f"Bearer {settings.rest_api_key.get_secret_value()}"

    last_exc: Exception | None = None
    for attempt in range(settings.rest_max_retries + 1):
        try:
            response = client.get(
                url,
                params=params,
                headers=headers,
                timeout=settings.rest_timeout_seconds,
            )
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            last_exc = exc
        else:
            if response.status_code not in _RETRYABLE_STATUSES:
                response.raise_for_status()
                return response
            last_exc = httpx.HTTPStatusError(
                f"retryable status {response.status_code}",
                request=response.request,
                response=response,
            )

        if attempt < settings.rest_max_retries:
            delay = settings.rest_backoff_base_seconds * (2**attempt)
            time.sleep(delay)

    msg = f"request failed after {settings.rest_max_retries + 1} attempts: {last_exc}"
    raise httpx.HTTPError(msg) from last_exc


def load_tickets_rest(
    settings: Settings,
    client: httpx.Client | None = None,
) -> SourceResult[Ticket]:
    """Page through ``{rest_base_url}/tickets`` and validate each record."""
    result = SourceResult[Ticket](source="rest")
    owns_client = client is None
    client = client or httpx.Client(base_url=settings.rest_base_url)

    try:
        page = 1
        while True:
            response = _request_with_retry(
                client,
                "/tickets",
                {"page": page, "page_size": settings.rest_page_size},
                settings,
            )
            payload = response.json()
            items = payload.get("items") if isinstance(payload, dict) else payload
            if not isinstance(items, list):
                result.errors.append("unexpected payload: missing 'items' list")
                break

            for record in items:
                try:
                    result.items.append(Ticket.model_validate(record))
                except (PydanticValidationError, TypeError, ValueError) as exc:
                    result.errors.append(f"page {page}: {exc}")

            has_more = bool(payload.get("has_more")) if isinstance(payload, dict) else False
            if not has_more or not items:
                break
            page += 1
    except (httpx.HTTPError, ValueError) as exc:
        result.errors.append(str(exc))
    finally:
        if owns_client:
            client.close()

    return result
