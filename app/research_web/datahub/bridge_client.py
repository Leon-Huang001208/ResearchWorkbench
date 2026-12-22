"""Tenant-side client for dispatching DataHub queries to the user's Local Data Bridge.

Non-primary multiuser tenants never touch server-side network endpoints,
host credentials, or host desktop terminals (Wind/Excel/Tinysoft/iFinD/etc.).
All DataHub catalog checks, probes, and queries route exclusively through the
gateway's authenticated internal callback to THAT user's own workstation bridge.
"""

from __future__ import annotations

import http.client
import json
import os
from typing import Any
from urllib.parse import urlsplit

import httpx

from core.observability import get_logger

from ..tenant_policy import GATEWAY_HEADER, _gateway_key
from .contracts import CNSTOCK_SOURCE, BusinessQuery
from .providers import MAX_QUERY_BYTES, MAX_ROWS, ProviderError, Result

log = get_logger(__name__)

BRIDGE_URL_ENV = "RWB_DATA_BRIDGE_URL"
BRIDGE_HOST_ENV = "RWB_DATA_BRIDGE_HOST"
TENANT_USER_ENV = "RWB_TENANT_USER"
TENANT_USER_HEADER = "X-RWB-Tenant-User"

STATUS_TIMEOUT_SECONDS = 1.5
QUERY_TIMEOUT_SECONDS = 28.0
_ALLOWED_STATUSES = frozenset({"complete", "partial", "empty", "failed"})


def _endpoint() -> tuple[str, str, str, str] | None:
    base_url = os.environ.get(BRIDGE_URL_ENV, "").strip().rstrip("/")
    host = os.environ.get(BRIDGE_HOST_ENV, "").strip().lower()
    user_id = os.environ.get(TENANT_USER_ENV, "").strip()
    if not base_url or not host or not user_id:
        return None
    parsed = urlsplit(base_url)
    if parsed.scheme != "http" or parsed.hostname != "127.0.0.1" or parsed.port is None:
        log.warning("data_bridge_endpoint_invalid")
        return None
    try:
        key = _gateway_key()
    except (OSError, ValueError, UnicodeError, TypeError):
        log.warning("data_bridge_gateway_key_unavailable")
        return None
    return base_url, host, user_id, key


def bridge_configured() -> bool:
    return _endpoint() is not None


def bridge_status_sync() -> dict[str, Any]:
    """Read this tenant's current Local Data Bridge status over loopback."""
    endpoint = _endpoint()
    if endpoint is None:
        return {"connected": False, "sources": [], "reason": "local_data_bridge_unconfigured"}
    base_url, host, user_id, key = endpoint
    parsed = urlsplit(base_url)
    conn = http.client.HTTPConnection("127.0.0.1", parsed.port, timeout=STATUS_TIMEOUT_SECONDS)
    try:
        conn.request(
            "GET",
            "/api/server/internal/data-bridge/status",
            headers={
                "Host": host,
                GATEWAY_HEADER: key,
                TENANT_USER_HEADER: user_id,
            },
        )
        response = conn.getresponse()
        raw = response.read(65537)
        if response.status != 200 or len(raw) > 65536:
            return {"connected": False, "sources": [], "reason": "local_data_bridge_unavailable"}
        payload = json.loads(raw)
        if not isinstance(payload, dict):
            return {"connected": False, "sources": [], "reason": "local_data_bridge_unavailable"}
        return {
            "connected": bool(payload.get("connected")),
            "client_id": payload.get("client_id"),
            "host_platform": payload.get("host_platform"),
            "mode": payload.get("mode"),
            "sources": list(payload.get("sources") or ()),
            "last_seen_at": payload.get("last_seen_at"),
        }
    except (OSError, ValueError, TypeError, http.client.HTTPException) as exc:
        log.warning("data_bridge_status_failed", error_type=type(exc).__name__)
        return {"connected": False, "sources": [], "reason": "local_data_bridge_unavailable"}
    finally:
        conn.close()


async def bridge_status() -> dict[str, Any]:
    """Async status check for this tenant's Local Data Bridge."""
    endpoint = _endpoint()
    if endpoint is None:
        return {"connected": False, "sources": [], "reason": "local_data_bridge_unconfigured"}
    base_url, host, user_id, key = endpoint
    try:
        async with httpx.AsyncClient(
            trust_env=False, timeout=STATUS_TIMEOUT_SECONDS, follow_redirects=False
        ) as client:
            response = await client.get(
                f"{base_url}/api/server/internal/data-bridge/status",
                headers={
                    "Host": host,
                    GATEWAY_HEADER: key,
                    TENANT_USER_HEADER: user_id,
                },
            )
        if response.status_code != 200 or len(response.content) > 65536:
            return {"connected": False, "sources": [], "reason": "local_data_bridge_unavailable"}
        payload = response.json()
        if not isinstance(payload, dict):
            return {"connected": False, "sources": [], "reason": "local_data_bridge_unavailable"}
        return {
            "connected": bool(payload.get("connected")),
            "client_id": payload.get("client_id"),
            "host_platform": payload.get("host_platform"),
            "mode": payload.get("mode"),
            "sources": list(payload.get("sources") or ()),
            "last_seen_at": payload.get("last_seen_at"),
        }
    except (httpx.HTTPError, ValueError, TypeError) as exc:
        log.warning("data_bridge_status_failed", error_type=type(exc).__name__)
        return {"connected": False, "sources": [], "reason": "local_data_bridge_unavailable"}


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
    rows = payload.get("rows", [])
    if not isinstance(rows, list) or any(not isinstance(item, dict) for item in rows):
        raise ProviderError("local_data_bridge_invalid_response")
    if len(rows) > MAX_ROWS:
        raise ProviderError("row_limit")
    encoded_rows = json.dumps(rows, ensure_ascii=False, default=str).encode("utf-8")
    if len(encoded_rows) > MAX_QUERY_BYTES:
        raise ProviderError("query_size_limit")

    status = payload.get("status", "complete" if rows else "empty")
    archive_snapshot = (
        status == "snapshot"
        and query.capability == "search_news"
        and query.source == CNSTOCK_SOURCE
        and payload.get("provider_id") == query.source
        and bool(rows)
        and all(
            row.get("source") == query.source
            and row.get("content_type") in ("news", "flash")
            and query.parameters.get("dataset", "all") in ("all", row["content_type"])
            for row in rows
        )
    )
    if status not in _ALLOWED_STATUSES and not archive_snapshot:
        raise ProviderError("local_data_bridge_invalid_response")
    source_url = payload.get("source_url")
    if not isinstance(source_url, str) or not source_url.strip():
        source_url = f"bridge://{query.source}/{query.capability}"
    provider_id = payload.get("provider_id")
    if not isinstance(provider_id, str) or not provider_id.strip():
        provider_id = query.source

    fields = payload.get("fields")
    if not isinstance(fields, dict):
        fields = {}
    for row in rows:
        for key in row:
            fields.setdefault(key, {"unit": None, "currency": None})

    limitations = payload.get("limitations")
    clean_limitations = (
        [str(item) for item in limitations[:32]] if isinstance(limitations, list) else []
    )
    missing = payload.get("missing")
    clean_missing = [str(item) for item in missing[:32]] if isinstance(missing, list) else []
    metadata = payload.get("metadata")
    clean_metadata = dict(metadata) if isinstance(metadata, dict) else {}
    # Standalone GJ forwards MCP discovery or a raw RPC envelope, never normalized rows.
    if clean_metadata.get("adapter") == "mcp_standalone" and "ext_gjresearch" in (
        query.source,
        provider_id,
    ):
        log.warning("data_bridge_gjresearch_unsupported", capability=query.capability)
        raise ProviderError("local_data_bridge_invalid_response")
    clean_metadata["via_local_data_bridge"] = True

    as_of = payload.get("as_of")
    clean_as_of = str(as_of) if as_of is not None else None
    pages_fetched = payload.get("pages_fetched", 1)
    if not isinstance(pages_fetched, int) or pages_fetched < 0:
        pages_fetched = 1
    provider_total = payload.get("provider_total")
    if provider_total is not None and (not isinstance(provider_total, int) or provider_total < 0):
        provider_total = len(rows)

    return Result(
        rows=rows,
        raw=[encoded_rows],
        source_url=source_url,
        status=status,
        pages_fetched=pages_fetched,
        provider_total=provider_total if provider_total is not None else len(rows),
        pagination_complete=bool(payload.get("pagination_complete", True)),
        limitations=clean_limitations,
        missing=clean_missing,
        fields=fields,
        duplicates=0,
        as_of=clean_as_of,
        raw_bytes=len(encoded_rows),
        provider_id=provider_id,
        metadata=clean_metadata,
    )


async def bridge_execute(query: BusinessQuery, *, timeout: float = QUERY_TIMEOUT_SECONDS) -> Result:
    """Execute one BusinessQuery strictly through this tenant's own Local Data Bridge."""
    endpoint = _endpoint()
    if endpoint is None:
        raise ProviderError("local_data_bridge_unconfigured")
    base_url, host, user_id, key = endpoint
    body = {
        "capability": query.capability,
        "source": query.source,
        "allow_fallback": query.allow_fallback,
        "parameters": query.parameters,
        "refresh": query.refresh,
        "purpose": query.purpose,
        "quality": query.quality,
    }
    try:
        async with httpx.AsyncClient(
            trust_env=False, timeout=timeout, follow_redirects=False
        ) as client:
            response = await client.post(
                f"{base_url}/api/server/internal/data-bridge/query",
                headers={
                    "Host": host,
                    GATEWAY_HEADER: key,
                    TENANT_USER_HEADER: user_id,
                },
                json={"query": body},
            )
    except httpx.TimeoutException as exc:
        log.warning("data_bridge_query_timeout", source=query.source, capability=query.capability)
        raise ProviderError("local_data_bridge_timeout") from exc
    except httpx.HTTPError as exc:
        log.warning("data_bridge_query_transport_failed", error_type=type(exc).__name__)
        raise ProviderError("local_data_bridge_unavailable") from exc

    if response.status_code != 200:
        code = "local_data_bridge_error"
        try:
            payload = response.json()
            if isinstance(payload, dict):
                err = payload.get("error")
                if isinstance(err, dict) and isinstance(err.get("code"), str):
                    code = err["code"]
        except ValueError:
            pass
        log.warning(
            "data_bridge_query_rejected",
            source=query.source,
            capability=query.capability,
            status=response.status_code,
            code=code,
        )
        raise ProviderError(code)

    try:
        data = response.json()
    except ValueError as exc:
        raise ProviderError("local_data_bridge_invalid_response") from exc
    if not isinstance(data, dict) or not isinstance(data.get("result"), dict):
        raise ProviderError("local_data_bridge_invalid_response")
    return _decode_result(data["result"], query)
