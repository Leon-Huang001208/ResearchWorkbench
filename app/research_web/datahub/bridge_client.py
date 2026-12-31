"""Tenant-side client for dispatching DataHub queries to the user's Local Data Bridge.

Non-primary multiuser tenants never touch server-side network endpoints,
host credentials, or host desktop terminals (Wind/Excel/Tinysoft/iFinD/etc.).
All DataHub catalog checks, probes, and queries route exclusively through the
gateway's authenticated internal callback to THAT user's own workstation bridge.
"""

from __future__ import annotations

import json
import os
import time
from typing import Any

import httpx

from core.observability import get_logger

from ..tenant_policy import GATEWAY_HEADER, _gateway_key
from .bridge_protocol import (
    ALLOWED_RESULT_STATUSES,
    BRIDGE_DEFAULT_QUERY_TIMEOUT_SECONDS,
    BRIDGE_DEFAULT_STATUS_TIMEOUT_SECONDS,
    BRIDGE_HOST_ENV,
    BRIDGE_STATUS_MAX_BYTES,
    BRIDGE_URL_ENV,
    TENANT_USER_ENV,
    TENANT_USER_HEADER,
    BridgeProtocolError,
    build_bridge_httpx_kwargs,
    build_bridge_urllib_opener,
    build_query_envelope,
    extract_error_code_from_payload,
    normalize_bridge_status,
    parse_loopback_endpoint,
    redact_bridge_secrets,
    validate_result_envelope,
)
from .contracts import CNSTOCK_SOURCE, BusinessQuery
from .provider_http import (
    RetryPolicy,
    sanitize_http_error,
    sync_urlopen_with_retry,
)
from .providers import MAX_QUERY_BYTES, MAX_ROWS, ProviderError, Result

log = get_logger(__name__)

STATUS_TIMEOUT_SECONDS = BRIDGE_DEFAULT_STATUS_TIMEOUT_SECONDS
QUERY_TIMEOUT_SECONDS = BRIDGE_DEFAULT_QUERY_TIMEOUT_SECONDS
_ALLOWED_STATUSES = ALLOWED_RESULT_STATUSES
_BRIDGE_SYNC_STATUS_POLICY = RetryPolicy(max_attempts=1)


def _endpoint() -> tuple[str, str, str, str] | None:
    base_url = os.environ.get(BRIDGE_URL_ENV, "").strip().rstrip("/")
    host = os.environ.get(BRIDGE_HOST_ENV, "").strip().lower()
    user_id = os.environ.get(TENANT_USER_ENV, "").strip()
    if not base_url or not host or not user_id:
        return None
    endpoint = parse_loopback_endpoint(base_url, host, user_id)
    if endpoint is None:
        log.warning("data_bridge_endpoint_invalid", provider="local_data_bridge")
        return None
    try:
        key = _gateway_key()
    except (OSError, ValueError, UnicodeError, TypeError):
        log.warning("data_bridge_gateway_key_unavailable", provider="local_data_bridge")
        return None
    return endpoint.base_url, endpoint.host, endpoint.user_id, key


def bridge_configured() -> bool:
    return _endpoint() is not None


def bridge_status_sync() -> dict[str, Any]:
    """Read this tenant's current Local Data Bridge status over loopback."""
    endpoint = _endpoint()
    if endpoint is None:
        return normalize_bridge_status(None, fallback_reason="local_data_bridge_unconfigured")
    base_url, host, user_id, key = endpoint
    started = time.perf_counter()
    try:
        status_code, _headers, raw = sync_urlopen_with_retry(
            f"{base_url}/api/server/internal/data-bridge/status",
            headers={
                "Host": host,
                GATEWAY_HEADER: key,
                TENANT_USER_HEADER: user_id,
            },
            policy=_BRIDGE_SYNC_STATUS_POLICY,
            timeout=STATUS_TIMEOUT_SECONDS,
            strip_proxy=True,
            max_bytes=BRIDGE_STATUS_MAX_BYTES,
            opener=build_bridge_urllib_opener(strip_proxy=True),
        )
        if status_code != 200:
            return normalize_bridge_status(None, fallback_reason="local_data_bridge_unavailable")
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return normalize_bridge_status(None, fallback_reason="local_data_bridge_unavailable")
        return normalize_bridge_status(payload)
    except (ProviderError, BridgeProtocolError, OSError, ValueError, TypeError) as exc:
        duration_ms = round((time.perf_counter() - started) * 1000, 1)
        log.warning(
            "data_bridge_status_failed",
            provider="local_data_bridge",
            duration_ms=duration_ms,
            error_code=str(sanitize_http_error(exc)),
            error_type=type(exc).__name__,
        )
        return normalize_bridge_status(None, fallback_reason="local_data_bridge_unavailable")


async def bridge_status() -> dict[str, Any]:
    """Async status check for this tenant's Local Data Bridge."""
    endpoint = _endpoint()
    if endpoint is None:
        return normalize_bridge_status(None, fallback_reason="local_data_bridge_unconfigured")
    base_url, host, user_id, key = endpoint
    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(
            **build_bridge_httpx_kwargs(timeout=STATUS_TIMEOUT_SECONDS, strip_proxy=True)
        ) as client:
            response = await client.get(
                f"{base_url}/api/server/internal/data-bridge/status",
                headers={
                    "Host": host,
                    GATEWAY_HEADER: key,
                    TENANT_USER_HEADER: user_id,
                },
            )
        if response.status_code != 200 or len(response.content) > BRIDGE_STATUS_MAX_BYTES:
            return normalize_bridge_status(None, fallback_reason="local_data_bridge_unavailable")
        payload = response.json()
        if not isinstance(payload, dict):
            return normalize_bridge_status(None, fallback_reason="local_data_bridge_unavailable")
        return normalize_bridge_status(payload)
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        duration_ms = round((time.perf_counter() - started) * 1000, 1)
        log.warning(
            "data_bridge_status_failed",
            provider="local_data_bridge",
            duration_ms=duration_ms,
            error_code=str(sanitize_http_error(exc)),
            error_type=type(exc).__name__,
        )
        return normalize_bridge_status(None, fallback_reason="local_data_bridge_unavailable")


async def bridge_probe(source_id: str) -> dict[str, Any]:
    """Report source health solely from the user's own connected Local Data Bridge."""
    status = await bridge_status()
    if not status.get("connected"):
        return {"health": "unavailable", "failure_code": "local_data_bridge_offline"}
    sources = set(status.get("sources") or ())
    if source_id in sources:
        return {"health": "healthy", "failure_code": None}
    return {"health": "unavailable", "failure_code": "local_data_bridge_source_unavailable"}


def _decode_result(payload: dict[str, Any], query: BusinessQuery) -> Result:
    if not isinstance(payload, dict):
        raise ProviderError("local_data_bridge_invalid_response")
    raw_rows = payload.get("rows", [])
    status = payload.get("status", "complete" if raw_rows else "empty")
    archive_snapshot = (
        status == "snapshot"
        and query.capability == "search_news"
        and query.source == CNSTOCK_SOURCE
        and payload.get("provider_id") == query.source
        and isinstance(raw_rows, list)
        and bool(raw_rows)
        and all(
            isinstance(row, dict)
            and row.get("source") == query.source
            and row.get("content_type") in ("news", "flash")
            and query.parameters.get("dataset", "all") in ("all", row["content_type"])
            for row in raw_rows
        )
    )
    try:
        validated = validate_result_envelope(
            payload,
            default_source=query.source,
            default_capability=query.capability,
            max_rows=MAX_ROWS,
            max_bytes=MAX_QUERY_BYTES,
            allow_snapshot=archive_snapshot,
        )
    except BridgeProtocolError as exc:
        raise ProviderError(exc.code) from None

    clean_metadata = validated["metadata"]
    provider_id = validated["provider_id"]
    # Standalone GJ forwards MCP discovery or a raw RPC envelope, never normalized rows.
    if clean_metadata.get("adapter") == "mcp_standalone" and "ext_gjresearch" in (
        query.source,
        provider_id,
    ):
        log.warning(
            "data_bridge_gjresearch_unsupported",
            provider="local_data_bridge",
            capability=query.capability,
        )
        raise ProviderError("local_data_bridge_invalid_response")

    return Result(
        rows=validated["rows"],
        raw=[validated["encoded_rows"]],
        source_url=validated["source_url"],
        status=validated["status"],
        pages_fetched=validated["pages_fetched"],
        provider_total=validated["provider_total"],
        pagination_complete=validated["pagination_complete"],
        limitations=validated["limitations"],
        missing=validated["missing"],
        fields=validated["fields"],
        duplicates=0,
        as_of=validated["as_of"],
        raw_bytes=validated["raw_bytes"],
        provider_id=provider_id,
        metadata=clean_metadata,
    )


async def bridge_execute(query: BusinessQuery, *, timeout: float = QUERY_TIMEOUT_SECONDS) -> Result:
    """Execute one BusinessQuery strictly through this tenant's own Local Data Bridge."""
    endpoint = _endpoint()
    if endpoint is None:
        raise ProviderError("local_data_bridge_unconfigured")
    base_url, host, user_id, key = endpoint
    try:
        envelope = build_query_envelope(
            capability=query.capability,
            source=query.source,
            parameters=query.parameters,
            allow_fallback=query.allow_fallback,
            refresh=query.refresh,
            purpose=query.purpose,
            quality=query.quality,
        )
    except BridgeProtocolError as exc:
        raise ProviderError(exc.code) from None

    started = time.perf_counter()
    try:
        async with httpx.AsyncClient(
            **build_bridge_httpx_kwargs(timeout=timeout, strip_proxy=True)
        ) as client:
            response = await client.post(
                f"{base_url}/api/server/internal/data-bridge/query",
                headers={
                    "Host": host,
                    GATEWAY_HEADER: key,
                    TENANT_USER_HEADER: user_id,
                },
                json=envelope,
            )
    except httpx.TimeoutException as exc:
        duration_ms = round((time.perf_counter() - started) * 1000, 1)
        log.warning(
            "data_bridge_query_timeout",
            provider="local_data_bridge",
            source=query.source,
            capability=query.capability,
            duration_ms=duration_ms,
            error_code=str(sanitize_http_error(exc)),
        )
        raise ProviderError("local_data_bridge_timeout") from exc
    except httpx.HTTPError as exc:
        duration_ms = round((time.perf_counter() - started) * 1000, 1)
        log.warning(
            "data_bridge_query_transport_failed",
            provider="local_data_bridge",
            source=query.source,
            capability=query.capability,
            duration_ms=duration_ms,
            error_code=str(sanitize_http_error(exc)),
            error_type=type(exc).__name__,
        )
        raise ProviderError("local_data_bridge_unavailable") from exc

    if response.status_code != 200:
        code = "local_data_bridge_error"
        try:
            payload = response.json()
            code = extract_error_code_from_payload(payload, default="local_data_bridge_error")
        except ValueError as exc:
            log.warning(
                "data_bridge_error_payload_invalid",
                provider="local_data_bridge",
                source=query.source,
                status=response.status_code,
                error_type=type(exc).__name__,
                snippet=redact_bridge_secrets(response.text[:120]),
            )
        duration_ms = round((time.perf_counter() - started) * 1000, 1)
        log.warning(
            "data_bridge_query_rejected",
            provider="local_data_bridge",
            source=query.source,
            capability=query.capability,
            duration_ms=duration_ms,
            status=response.status_code,
            code=code,
        )
        raise ProviderError(code)

    try:
        data = response.json()
    except ValueError as exc:
        duration_ms = round((time.perf_counter() - started) * 1000, 1)
        log.warning(
            "data_bridge_response_json_invalid",
            provider="local_data_bridge",
            source=query.source,
            duration_ms=duration_ms,
            error_type=type(exc).__name__,
        )
        raise ProviderError("local_data_bridge_invalid_response") from exc
    if not isinstance(data, dict) or not isinstance(data.get("result"), dict):
        raise ProviderError("local_data_bridge_invalid_response")
    return _decode_result(data["result"], query)
