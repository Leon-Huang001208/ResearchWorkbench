"""Pure-HTTP web search providers for DataHub `search_web` (Tavily & Bocha)."""

from __future__ import annotations

import json
import math
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse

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
from .providers import DEADLINE, MAX_RESPONSE_BYTES, ProviderError, Result

log = get_logger(__name__)

TAVILY_SEARCH_URL = "https://api.tavily.com/search"
BOCHA_SEARCH_URL = "https://api.bochaai.com/v1/web-search"
WEB_SEARCH_SOURCES = frozenset({"tavily", "bocha"})
DEFAULT_LIMIT = 8
MAX_LIMIT = 20
MAX_QUERY_CHARS = 500
PROBE_TIMEOUT = 10.0


def _safe_http_url(raw: object) -> str:
    if not isinstance(raw, str):
        return ""
    text = raw.strip()
    if not text:
        return ""
    parsed = urlparse(text)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return ""
    return text


def validate_supported_query(query: BusinessQuery) -> tuple[str, int]:
    """Validate a `search_web` BusinessQuery and return `(cleaned_query, limit)`."""
    if query.capability != "search_web":
        raise ProviderError("data_operation_unsupported")
    params = query.parameters
    raw_query = params.get("query")
    if not isinstance(raw_query, str):
        raise ProviderError("invalid_query")
    cleaned = raw_query.strip()
    if not cleaned or len(cleaned) > MAX_QUERY_CHARS:
        raise ProviderError("invalid_query")
    raw_limit = params.get("limit", DEFAULT_LIMIT)
    if isinstance(raw_limit, bool) or not isinstance(raw_limit, int):
        raise ProviderError("invalid_limit")
    if raw_limit < 1 or raw_limit > MAX_LIMIT:
        raise ProviderError("invalid_limit")
    return cleaned, raw_limit


def _web_search_status_error(status_code: int) -> str:
    if status_code in {401, 403}:
        return "vendor_auth_failed"
    if status_code == 429:
        return "vendor_rate_limited"
    return "vendor_unreachable"


async def _post_json(
    *,
    url: str,
    headers: dict[str, str],
    body: dict[str, Any],
    provider_id: str,
    transport=None,
    timeout: float = DEADLINE,
) -> tuple[dict[str, Any], bytes]:
    started = time.perf_counter()
    budget = TimeoutBudget(float(timeout))
    try:
        async with httpx.AsyncClient(
            **build_httpx_client_kwargs(
                timeout=float(timeout),
                transport=transport,
                follow_redirects=False,
                strip_proxy=True,
            )
        ) as client:
            try:
                raw, _headers, _encoding = await async_stream_bytes_with_retry(
                    client,
                    "POST",
                    url,
                    headers=headers,
                    json_body=body,
                    policy=RetryPolicy(max_attempts=2, base_delay=0.05, max_delay=0.2),
                    budget=budget,
                    per_attempt_cap=float(timeout),
                    max_bytes=MAX_RESPONSE_BYTES,
                    status_error_mapper=_web_search_status_error,
                    provider=provider_id,
                )
            except ProviderError as exc:
                code = str(exc)
                if code in {"response_size_limit", "invalid_content_length"}:
                    raise ProviderError("vendor_schema_invalid") from None
                if code in {"provider_timeout", "deadline"}:
                    log_provider_http_failure(
                        log,
                        "datahub_web_search_timeout",
                        provider=provider_id,
                        exc=exc,
                        started_at=started,
                    )
                    raise ProviderError("deadline") from None
                if code == "redirect_denied":
                    raise ProviderError("vendor_unreachable") from None
                if code in {"vendor_auth_failed", "vendor_rate_limited", "vendor_unreachable"}:
                    raise
                log_provider_http_failure(
                    log,
                    "datahub_web_search_http_error",
                    provider=provider_id,
                    exc=exc,
                    started_at=started,
                )
                raise ProviderError("vendor_unreachable") from None
    except ProviderError:
        raise
    except httpx.TimeoutException as exc:
        log_provider_http_failure(
            log,
            "datahub_web_search_timeout",
            provider=provider_id,
            exc=exc,
            started_at=started,
        )
        raise ProviderError("deadline") from exc
    except httpx.HTTPError as exc:
        log_provider_http_failure(
            log,
            "datahub_web_search_http_error",
            provider=provider_id,
            exc=exc,
            started_at=started,
        )
        raise ProviderError("vendor_unreachable") from exc

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ProviderError("vendor_schema_invalid") from exc
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")
    return payload, raw


async def fetch(
    query: BusinessQuery,
    *,
    api_key: str | None = None,
    transport=None,
    timeout: float = DEADLINE,
) -> Result:
    """Execute a `search_web` query against Tavily or Bocha."""
    source_id = query.source
    if source_id not in WEB_SEARCH_SOURCES:
        raise ProviderError("data_operation_unsupported")
    cleaned_query, limit = validate_supported_query(query)
    key = (api_key or "").strip()
    source_url = TAVILY_SEARCH_URL if source_id == "tavily" else BOCHA_SEARCH_URL
    if not key:
        return Result(
            source_url=source_url,
            provider_id=source_id,
            status="failed",
            limitations=["blocked_config"],
            as_of=datetime.now(UTC).isoformat(),
        )

    try:
        if source_id == "tavily":
            payload, raw = await _post_json(
                url=TAVILY_SEARCH_URL,
                headers={"Accept": "application/json", "Content-Type": "application/json"},
                body={
                    "api_key": key,
                    "query": cleaned_query,
                    "max_results": limit,
                    "search_depth": "basic",
                    "include_answer": False,
                },
                provider_id="tavily",
                transport=transport,
                timeout=timeout,
            )
            raw_results = payload.get("results")
            if not isinstance(raw_results, list):
                raise ProviderError("vendor_schema_invalid")
            rows: list[dict[str, Any]] = []
            for item in raw_results[:limit]:
                if not isinstance(item, dict):
                    continue
                url = _safe_http_url(item.get("url"))
                title = str(item.get("title") or "").strip()
                snippet = str(item.get("content") or item.get("snippet") or "").strip()
                if not url and not title:
                    continue
                score = item.get("score")
                clean_score = (
                    float(score)
                    if not isinstance(score, bool)
                    and isinstance(score, (int, float))
                    and math.isfinite(float(score))
                    else None
                )
                rows.append(
                    {
                        "provider": "tavily",
                        "title": title,
                        "url": url,
                        "snippet": snippet,
                        "published_at": (
                            str(item.get("published_date")).strip()
                            if item.get("published_date")
                            else None
                        ),
                        "score": clean_score,
                    }
                )
            return Result(
                rows=rows,
                raw=[raw],
                raw_bytes=len(raw),
                source_url=TAVILY_SEARCH_URL,
                provider_id="tavily",
                pages_fetched=1,
                pagination_complete=True,
                as_of=datetime.now(UTC).isoformat(),
                status="complete" if rows else "empty",
            )

        # bocha (https://api.bochaai.com/v1/web-search)
        payload, raw = await _post_json(
            url=BOCHA_SEARCH_URL,
            headers={
                "Authorization": f"Bearer {key}",
                "Accept": "application/json",
                "Content-Type": "application/json",
            },
            body={
                "query": cleaned_query,
                "count": limit,
                "summary": True,
            },
            provider_id="bocha",
            transport=transport,
            timeout=timeout,
        )
        code = payload.get("code")
        if isinstance(code, bool) or code not in {200, "200", 0, "0", None}:
            if not isinstance(code, bool) and code in {401, 403, "401", "403"}:
                raise ProviderError("vendor_auth_failed")
            if not isinstance(code, bool) and code in {429, "429"}:
                raise ProviderError("vendor_rate_limited")
            log.warning("datahub_bocha_api_error", code=str(code))
            raise ProviderError("provider_error")
        data_node = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        web_pages = data_node.get("webPages") if isinstance(data_node, dict) else None
        raw_results = web_pages.get("value") if isinstance(web_pages, dict) else None
        if not isinstance(raw_results, list):
            raise ProviderError("vendor_schema_invalid")
        rows = []
        for item in raw_results[:limit]:
            if not isinstance(item, dict):
                continue
            url = _safe_http_url(item.get("url"))
            title = str(item.get("name") or item.get("title") or "").strip()
            snippet = str(item.get("summary") or item.get("snippet") or "").strip()
            if not url and not title:
                continue
            rows.append(
                {
                    "provider": "bocha",
                    "title": title,
                    "url": url,
                    "snippet": snippet,
                    "site_name": (
                        str(item.get("siteName")).strip() if item.get("siteName") else None
                    ),
                    "published_at": (
                        str(item.get("datePublished") or item.get("dateLastCrawled")).strip()
                        if (item.get("datePublished") or item.get("dateLastCrawled"))
                        else None
                    ),
                }
            )
        return Result(
            rows=rows,
            raw=[raw],
            raw_bytes=len(raw),
            source_url=BOCHA_SEARCH_URL,
            provider_id="bocha",
            pages_fetched=1,
            pagination_complete=True,
            as_of=datetime.now(UTC).isoformat(),
            status="complete" if rows else "empty",
        )
    except ProviderError as exc:
        return Result(
            source_url=source_url,
            provider_id=source_id,
            status="failed",
            limitations=[str(exc)],
            as_of=datetime.now(UTC).isoformat(),
        )


async def probe(
    source_id: str,
    *,
    api_key: str | None = None,
    transport=None,
) -> dict[str, Any]:
    """Verify a Tavily or Bocha API key with a bounded single-result probe."""
    if source_id not in WEB_SEARCH_SOURCES:
        return {"health": "unavailable", "failure_code": "probe_not_implemented"}
    key = (api_key or "").strip()
    if not key:
        return {"health": "unavailable", "failure_code": "blocked_config"}
    probe_query = BusinessQuery(
        capability="search_web",
        source=source_id,
        parameters={
            "query": "A股 沪深300" if source_id == "bocha" else "global financial markets",
            "limit": 1,
        },
    )
    res = await fetch(probe_query, api_key=key, transport=transport, timeout=PROBE_TIMEOUT)
    if res.status == "failed":
        return {
            "health": "unavailable",
            "failure_code": res.limitations[-1] if res.limitations else "probe_failed",
        }
    if res.status == "empty":
        return {"health": "degraded", "failure_code": "partial_or_empty"}
    return {"health": "healthy", "failure_code": None, "rows": len(res.rows)}
