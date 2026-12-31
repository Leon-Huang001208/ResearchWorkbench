"""DataHub bounded provider for official schedules and public event sources."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from datetime import UTC, datetime
from typing import Any

import httpx

from core.observability import get_logger

from .contracts import BusinessQuery
from .provider_http import (
    RetryPolicy,
    TimeoutBudget,
    async_stream_bytes_with_retry,
    build_httpx_client_kwargs,
    log_provider_http_failure,
)
from .providers import MAX_ROWS, ProviderError, Result

log = get_logger(__name__)
SOURCE = "ext_official_schedule"
MAX_RESPONSE = 16 * 1024 * 1024
DEADLINE = 18


async def fetch_raw(
    source_id: str,
    *,
    year: int | None = None,
    page: int = 0,
    transport: httpx.AsyncBaseTransport | None = None,
) -> tuple[str, bytes]:
    """Download bounded raw bytes for one cataloged official/public event source."""
    from ..event_timeline.sources import CATALOG, endpoint

    url = endpoint(source_id, year=year, page=page)
    if CATALOG[source_id].get("requires_token"):
        raise ProviderError("event_source_credentials_required")
    started = time.perf_counter()
    budget = TimeoutBudget(float(DEADLINE))
    try:
        async with asyncio.timeout(DEADLINE):
            async with httpx.AsyncClient(
                **build_httpx_client_kwargs(
                    timeout=8.0,
                    transport=transport,
                    follow_redirects=False,
                    strip_proxy=True,
                )
            ) as client:
                try:
                    raw, _headers, _encoding = await async_stream_bytes_with_retry(
                        client,
                        "GET",
                        url,
                        headers={
                            "User-Agent": "ResearchWorkbench/1.0 public-event-research",
                            "Accept-Encoding": "identity",
                        },
                        policy=RetryPolicy(max_attempts=2, base_delay=0.05, max_delay=0.2),
                        budget=budget,
                        per_attempt_cap=8.0,
                        max_bytes=MAX_RESPONSE,
                        status_error_mapper=lambda _code: "event_source_http_failed",
                        provider=SOURCE,
                    )
                except ProviderError as exc:
                    code = str(exc)
                    if code == "response_size_limit":
                        raise ProviderError("event_source_response_limit") from None
                    if code in {"redirect_denied", "event_source_http_failed"}:
                        raise
                    log_provider_http_failure(
                        log,
                        "datahub_event_source_fetch_failed",
                        provider=SOURCE,
                        exc=exc,
                        started_at=started,
                        source=source_id,
                    )
                    raise ProviderError("event_source_unavailable") from None
                return url, raw
    except asyncio.CancelledError:
        raise
    except ProviderError:
        raise
    except (OSError, TimeoutError, httpx.HTTPError) as exc:
        log_provider_http_failure(
            log,
            "datahub_event_source_fetch_failed",
            provider=SOURCE,
            exc=exc,
            started_at=started,
            source=source_id,
        )
        raise ProviderError("event_source_unavailable") from exc


def _parse_arguments(query: BusinessQuery) -> dict[str, Any]:
    raw = query.parameters.get("arguments_json")
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ProviderError("external_arguments_invalid") from exc
    if not isinstance(parsed, dict):
        raise ProviderError("external_arguments_invalid")
    merged: dict[str, Any] = {}
    if set(parsed) <= {"params", "query", "body"}:
        for bucket in ("params", "query"):
            if bucket in parsed:
                if not isinstance(parsed[bucket], dict):
                    raise ProviderError("external_arguments_invalid")
                merged.update(parsed[bucket])
    else:
        merged.update(parsed)
    return merged


async def fetch(
    query: BusinessQuery,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Result:
    """Fetch and parse one official schedule or event source into a DataHub Result."""
    from ..event_timeline.sources import parse

    args = _parse_arguments(query)
    source_id = str(query.parameters.get("dataset") or args.get("source_id") or "")
    year = args.get("year")
    page = args.get("page", 0)
    offset = args.get("offset", 0)
    result = Result(provider_id=SOURCE)
    try:
        if not source_id:
            raise ProviderError("event_source_invalid")
        url, raw = await fetch_raw(source_id, year=year, page=page, transport=transport)
        captured_at = datetime.now(UTC)
        result.source_url = url
        result.raw = [raw]
        result.raw_bytes = len(raw)
        result.pages_fetched = 1
        parsed = parse(source_id, raw, offset=offset, page=page)
        events = parsed.get("events", [])
        start_date = args.get("start_date")
        end_date = args.get("end_date")
        if start_date or end_date:
            events = [
                row
                for row in events
                if (not start_date or row.get("occurrence_start", "") >= start_date)
                and (not end_date or row.get("occurrence_start", "") <= end_date)
            ]
        limit = query.parameters.get("limit", MAX_ROWS)
        if type(limit) is not int or not 1 <= limit <= MAX_ROWS:
            limit = MAX_ROWS
        parsed_at = datetime.now(UTC)
        if parsed_at < captured_at:
            raise ProviderError("schedule_clock_regressed")
        result.rows = events[:limit]
        result.provider_total = len(events)
        result.pagination_complete = (
            parsed.get("next_offset") is None
            and parsed.get("next_page") is None
            and not parsed["bounded"]
            and len(events) <= limit
        )
        result.status = "snapshot" if result.rows else "empty"
        observed_at = parsed_at.isoformat()
        result.as_of = observed_at
        result.fields = {
            key: {"unit": None, "currency": None} for row in result.rows for key in row
        }
        result.limitations = ["官方公开日程与候选事件记录，不代表实际发布正文或历史时点(PIT)资格。"]
        result.metadata = {
            "schema_version": "official-schedule-v1",
            "source_id": source_id,
            "observed_at": observed_at,
            "captured_at": captured_at.isoformat(),
            "parsed_at": observed_at,
            "historical_pit": False,
            "coverage": parsed["coverage"],
            "next_page": parsed["next_page"],
            "raw_sha256": hashlib.sha256(raw).hexdigest(),
            "next_offset": parsed.get("next_offset"),
            "quality_accepted": True,
        }
        log.info("datahub_official_schedule_fetched", source_id=source_id, rows=len(result.rows))
    except asyncio.CancelledError:
        raise
    except ProviderError as exc:
        result.status = "failed"
        result.limitations = [str(exc)]
    except Exception as exc:  # noqa: BLE001 - closed boundary for HTML/ZIP parser errors.
        code = getattr(exc, "code", None)
        safe = code if isinstance(code, str) and code else "event_source_parse_failed"
        result.status = "failed"
        result.limitations = [safe]
        log.warning("datahub_official_schedule_failed", source_id=source_id, code=safe)
    return result
