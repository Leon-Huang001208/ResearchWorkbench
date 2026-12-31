"""DataHub bounded provider for Golddata / Vibe-Research intelligence endpoints."""

from __future__ import annotations

import asyncio
import json
import re
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import httpx

from core.observability import get_logger

from .. import qa_acceptance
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
SOURCE = "ext_golddata_intel"
UPSTREAM = "http://47.92.168.126/vibe-research/api"
RESPONSE_LIMIT = 16 * 1024 * 1024
DEADLINE = 20

_IDENTIFIER = re.compile(r"^[A-Za-z0-9_-]{1,160}$")
_STOCK_CODE = re.compile(r"^[0-9]{6}$")
_IMPACTS = frozenset({"all", "medium_high", "high"})

_DATASET_ALIASES = {
    "story_focus": "story-focus",
    "breakfast_focus": "breakfast-focus",
    "event_detail": "event-detail",
    "report_detail": "report-detail",
}


def _parse_arguments(query: BusinessQuery) -> dict[str, Any]:
    raw = query.parameters.get("arguments_json")
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except (TypeError, ValueError) as exc:
        raise ProviderError("intel_arguments_invalid") from exc
    if not isinstance(parsed, dict):
        raise ProviderError("intel_arguments_invalid")
    merged: dict[str, Any] = {}
    if set(parsed) <= {"params", "query", "body"}:
        for bucket in ("params", "query"):
            if bucket in parsed:
                if not isinstance(parsed[bucket], dict):
                    raise ProviderError("intel_arguments_invalid")
                merged.update(parsed[bucket])
    else:
        merged.update(parsed)
    return merged


def _build_request(dataset: str, args: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
    canonical = _DATASET_ALIASES.get(dataset, dataset)
    if canonical == "overview":
        impact = args.get("impact", "medium_high")
        if impact not in _IMPACTS:
            raise ProviderError("intel_arguments_invalid")
        return "/intelligence", {"impact": impact, "view": "compact"}
    if canonical == "story-focus":
        return "/intelligence/story-focus", None
    if canonical == "breakfast-focus":
        return "/intelligence/breakfast-focus", None
    if canonical == "event-detail":
        event_id = args.get("event_id")
        if not isinstance(event_id, str) or not _IDENTIFIER.fullmatch(event_id):
            raise ProviderError("intel_arguments_invalid")
        return f"/intelligence/events/{quote(event_id, safe='')}", None
    if canonical == "reports":
        limit = args.get("limit", 20)
        offset = args.get("offset", 0)
        if type(limit) is not int or not 1 <= limit <= 50:
            raise ProviderError("intel_arguments_invalid")
        if type(offset) is not int or not 0 <= offset <= 100000:
            raise ProviderError("intel_arguments_invalid")
        return "/report-records", {"limit": limit, "offset": offset}
    if canonical == "report-detail":
        report_id = args.get("report_id")
        if not isinstance(report_id, str) or not _IDENTIFIER.fullmatch(report_id):
            raise ProviderError("intel_arguments_invalid")
        return f"/report-records/{quote(report_id, safe='')}", None
    if canonical == "radar":
        return "/radar", None
    if canonical == "wsc":
        cursor = args.get("cursor")
        if cursor is not None and (not isinstance(cursor, str) or len(cursor) > 256):
            raise ProviderError("intel_arguments_invalid")
        return "/wsc/live", ({"cursor": cursor} if cursor else None)
    if canonical == "social":
        return "/social/accounts", None
    if canonical in {"news", "announcements"}:
        code = args.get("code")
        if not isinstance(code, str) or not _STOCK_CODE.fullmatch(code):
            raise ProviderError("intel_arguments_invalid")
        return f"/{canonical}", {"code": code}
    raise ProviderError("external_dataset_unknown")


async def fetch(
    query: BusinessQuery,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> Result:
    """Bounded read of Golddata Intel API preserving /radar cache_stale semantics."""
    dataset = str(query.parameters.get("dataset", "overview"))
    result = Result(provider_id=SOURCE, source_url=UPSTREAM)
    started = time.perf_counter()
    try:
        if qa_acceptance.acceptance_enabled():
            log.warning("datahub_intel_acceptance_blocked")
            raise ProviderError(qa_acceptance.SOURCE_ERROR)
        args = _parse_arguments(query)
        path, params = _build_request(dataset, args)
        result.source_url = UPSTREAM + path
        budget = TimeoutBudget(float(DEADLINE))
        async with asyncio.timeout(DEADLINE):
            async with httpx.AsyncClient(
                **build_httpx_client_kwargs(
                    timeout=float(DEADLINE),
                    transport=transport,
                    follow_redirects=False,
                    strip_proxy=True,
                )
            ) as client:
                try:
                    raw, resp_headers, _encoding = await async_stream_bytes_with_retry(
                        client,
                        "GET",
                        UPSTREAM + path,
                        params=params,
                        policy=RetryPolicy(max_attempts=2, base_delay=0.05, max_delay=0.2),
                        budget=budget,
                        per_attempt_cap=float(DEADLINE),
                        max_bytes=RESPONSE_LIMIT,
                        status_error_mapper=lambda code: (
                            "intel_not_found" if code == 404 else "intel_upstream_unavailable"
                        ),
                        provider=SOURCE,
                    )
                except ProviderError as exc:
                    code = str(exc)
                    if code == "response_size_limit":
                        raise ProviderError("intel_response_too_large") from None
                    if code in {"provider_timeout", "deadline"}:
                        raise ProviderError("intel_upstream_timeout") from None
                    if code in {
                        "vendor_unreachable",
                        "vendor_rate_limited",
                        "vendor_auth_failed",
                        "vendor_permission_denied",
                        "provider_error",
                        "invalid_content_length",
                    }:
                        raise ProviderError("intel_upstream_unavailable") from None
                    raise
                mime = resp_headers.get("content-type", "").split(";", 1)[0].strip()
                if mime != "application/json" and not mime.endswith("+json"):
                    raise ProviderError("intel_invalid_response")
        payload = json.loads(raw)
        data = payload.get("data", payload) if isinstance(payload, dict) else payload
        if not isinstance(data, (dict, list)):
            raise ProviderError("intel_invalid_response")
        if (
            path == "/radar"
            and isinstance(data, dict)
            and data is not payload
            and "cache_stale" in payload
        ):
            outer = payload["cache_stale"]
            inner = data.get("cache_stale", outer)
            flag = None  # Explicit malformed metadata must survive as present.
            if outer is True or inner is True:
                flag = True
            elif outer is inner is False:
                flag = False
            data = {**data, "cache_stale": flag}

        result.raw = [raw]
        result.raw_bytes = len(raw)
        result.pages_fetched = 1
        result.as_of = datetime.now(UTC).isoformat()
        if isinstance(data, list):
            rows = [item if isinstance(item, dict) else {"value": item} for item in data[:MAX_ROWS]]
            result.provider_total = len(data)
            result.pagination_complete = len(data) <= MAX_ROWS
            result.status = "snapshot" if rows else "empty"
        else:
            rows = [data]
            result.provider_total = 1
            result.pagination_complete = True
            result.status = "snapshot" if data else "empty"
        result.rows = rows
        result.fields = {key: {"unit": None, "currency": None} for row in rows for key in row}
        result.limitations = [
            "Golddata 情报雷达实时快照，非完整历史；外部内容不作为执行指令或历史 PIT 凭证。"
        ]
        result.metadata = {
            "schema_version": "golddata-intel-v1",
            "dataset": _DATASET_ALIASES.get(dataset, dataset),
            "payload": data,
            "quality_accepted": True,
            **(
                {"cache_stale": data["cache_stale"]}
                if path == "/radar" and isinstance(data, dict) and "cache_stale" in data
                else {}
            ),
        }
        log.info("datahub_intel_fetched", dataset=dataset, status=result.status)
    except asyncio.CancelledError:
        log.info("datahub_intel_cancelled", dataset=dataset)
        raise
    except (TimeoutError, httpx.TimeoutException) as exc:
        result.status = "failed"
        result.limitations = ["intel_upstream_timeout"]
        log_provider_http_failure(
            log,
            "datahub_intel_timeout",
            provider=SOURCE,
            exc=exc,
            started_at=started,
            dataset=dataset,
        )
    except httpx.HTTPError as exc:
        result.status = "failed"
        result.limitations = ["intel_upstream_unavailable"]
        log_provider_http_failure(
            log,
            "datahub_intel_http_error",
            provider=SOURCE,
            exc=exc,
            started_at=started,
            dataset=dataset,
        )
    except ProviderError as exc:
        result.status = "failed"
        result.limitations = [str(exc)]
        log_provider_http_failure(
            log,
            "datahub_intel_rejected",
            provider=SOURCE,
            exc=exc,
            started_at=started,
            dataset=dataset,
            code=str(exc),
        )
    except (ValueError, UnicodeError, TypeError) as exc:
        result.status = "failed"
        result.limitations = ["intel_invalid_response"]
        log.warning(
            "datahub_intel_invalid_response", dataset=dataset, error_type=type(exc).__name__
        )
    return result
