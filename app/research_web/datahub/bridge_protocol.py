"""Canonical envelope, sanitized error, validation, and proxy helpers for the Local Data Bridge.

Shared protocol primitives usable by both bridge clients (`bridge_client.py`,
`scripts/rwb_data_bridge.py`) and the gateway broker (`multiuser/data_bridge.py`).

Design invariants:
- Pure standard-library + `core.observability` + `provider_http` (no gateway/tenant reverse imports).
- No secrets, PATs, cookies, or raw authorization headers ever enter error envelopes or logs.
- Proxy environment variables are stripped by default so loopback/domestic bridge traffic is
  never hijacked by workstation system proxies.
"""

from __future__ import annotations

import json
import re
import urllib.request
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

from core.observability import get_logger

from .provider_http import (
    PROXY_ENV_KEYS,
    build_httpx_client_kwargs,
    no_proxy_env,
    strip_proxy_env,
)

log = get_logger(__name__)

BRIDGE_PROTOCOL_VERSION = "rwb.data_bridge.v1"

BRIDGE_URL_ENV = "RWB_DATA_BRIDGE_URL"
BRIDGE_HOST_ENV = "RWB_DATA_BRIDGE_HOST"
TENANT_USER_ENV = "RWB_TENANT_USER"
TENANT_USER_HEADER = "X-RWB-Tenant-User"

BRIDGE_STATUS_MAX_BYTES = 65_536
BRIDGE_MAX_SOURCES = 128
BRIDGE_MAX_ROWS = 5_000
BRIDGE_MAX_PAYLOAD_BYTES = 24 * 1024 * 1024
BRIDGE_DEFAULT_QUERY_TIMEOUT_SECONDS = 28.0
BRIDGE_DEFAULT_STATUS_TIMEOUT_SECONDS = 1.5

BRIDGE_PROXY_ENV_KEYS: tuple[str, ...] = PROXY_ENV_KEYS

ALLOWED_RESULT_STATUSES: frozenset[str] = frozenset({"complete", "partial", "empty", "failed"})
ALLOWED_PLATFORMS: frozenset[str] = frozenset({"darwin", "windows", "linux"})
ALLOWED_MODES: frozenset[str] = frozenset({"rwb", "standalone"})
ALLOWED_DEVICE_ROLES: frozenset[str] = frozenset({"primary", "data", "compute"})
ALLOWED_PURPOSES: frozenset[str] = frozenset({"display", "research", "backtest"})
ALLOWED_QUALITIES: frozenset[str] = frozenset({"strict", "allow_stale"})

BRIDGE_ERROR_HTTP_STATUS: dict[str, int] = {
    "invalid_bridge_client_id": 400,
    "invalid_bridge_sources": 400,
    "invalid_bridge_platform": 400,
    "invalid_bridge_mode": 400,
    "invalid_bridge_device_name": 400,
    "invalid_bridge_device_role": 400,
    "invalid_bridge_query": 400,
    "reports_dir_not_mounted": 400,
    "unsupported_extension": 400,
    "permission_denied": 403,
    "path_outside_mount": 403,
    "file_not_found": 404,
    "local_data_bridge_offline": 409,
    "bridge_device_offline": 409,
    "cache_only": 409,
    "file_too_large": 413,
    "row_limit": 413,
    "query_size_limit": 413,
    "local_data_bridge_busy": 429,
    "quota_exceeded": 429,
    "local_data_bridge_invalid_response": 502,
    "invalid_bridge_result": 502,
    "local_data_bridge_unconfigured": 503,
    "local_data_bridge_unavailable": 503,
    "local_data_bridge_source_unavailable": 503,
    "source_unavailable": 503,
    "local_data_bridge_error": 503,
    "local_data_bridge_timeout": 504,
    "upstream_timeout": 504,
}

_CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9._-]{4,80}\Z", re.ASCII)
_SOURCE_ID_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}\Z", re.ASCII)
_ERROR_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}\Z", re.ASCII)
_CAPABILITY_RE = re.compile(r"^[a-z][a-z0-9_.-]{1,63}\Z", re.ASCII)
_VERSION_RE = re.compile(r"^[0-9]+(?:\.[0-9]+){1,2}\Z", re.ASCII)
_SECRET_TOKEN_RE = re.compile(
    r"(rwb_pat_[A-Za-z0-9_-]{8,}|Bearer\s+[A-Za-z0-9._-]{8,}|"
    r"(?:TOKEN|SECRET|PASSWORD|API_KEY|CJ_KEY)\s*=\s*[^\s]+|"
    r'"(?:password|api_key|refresh_token|access_token|secret|token)"\s*:\s*"[^"]*"|'
    r"://[^/\s:@]+:[^/\s@]+@|"
    r"(?:Cookie|Set-Cookie)\s*:\s*[^\r\n]+|"
    r"rwb_session=[^\s;]+)",
    re.IGNORECASE,
)


class BridgeProtocolError(ValueError):
    """Typed, non-sensitive local data bridge protocol error."""

    def __init__(self, code: str, status_code: int | None = None) -> None:
        safe_code = sanitize_bridge_error_code(code)
        super().__init__(safe_code)
        self.code = safe_code
        self.status_code = (
            status_code if status_code is not None else http_status_for_bridge_error(safe_code)
        )


@dataclass(frozen=True)
class BridgeEndpoint:
    """Validated loopback bridge callback endpoint."""

    base_url: str
    host: str
    port: int
    user_id: str


def http_status_for_bridge_error(code: str, default: int = 503) -> int:
    """Map a bridge error code to its canonical HTTP status code."""
    return BRIDGE_ERROR_HTTP_STATUS.get(str(code or "").strip(), default)


def sanitize_bridge_error_code(code: Any, default: str = "local_data_bridge_error") -> str:
    """Return a strictly bounded snake_case bridge error code without echoing arbitrary strings."""
    if not isinstance(code, str):
        return default
    cleaned = code.strip()
    if _ERROR_CODE_RE.fullmatch(cleaned):
        return cleaned
    return default


def redact_bridge_secrets(text: str) -> str:
    """Scrub PATs, bearer tokens, passwords, cookies, and embedded credentials from text."""
    if not text:
        return ""
    return _SECRET_TOKEN_RE.sub("[REDACTED]", text)


def make_error_envelope(
    code: str,
    *,
    job_id: str | None = None,
    detail: str | None = None,
    status_code: int | None = None,
) -> dict[str, Any]:
    """Construct a canonical, secret-safe bridge error envelope."""
    safe_code = sanitize_bridge_error_code(code)
    http_status = (
        status_code if status_code is not None else http_status_for_bridge_error(safe_code)
    )
    error_obj: dict[str, Any] = {
        "code": safe_code,
        "status": http_status,
    }
    if detail:
        error_obj["detail"] = redact_bridge_secrets(str(detail))[:256]
    envelope: dict[str, Any] = {
        "protocol": BRIDGE_PROTOCOL_VERSION,
        "ok": False,
        "error": error_obj,
    }
    if job_id:
        envelope["job_id"] = str(job_id)[:128]
    return envelope


def extract_error_code_from_payload(
    payload: Any,
    *,
    default: str = "local_data_bridge_error",
) -> str:
    """Extract and sanitize an error code from a bridge HTTP error JSON payload."""
    if not isinstance(payload, Mapping):
        return default
    err = payload.get("error")
    if isinstance(err, Mapping):
        return sanitize_bridge_error_code(err.get("code"), default=default)
    if isinstance(err, str):
        return sanitize_bridge_error_code(err, default=default)
    return sanitize_bridge_error_code(payload.get("code"), default=default)


def parse_loopback_endpoint(
    base_url: str | None,
    host: str | None,
    user_id: str | None,
) -> BridgeEndpoint | None:
    """Validate that a bridge callback URL targets strict loopback (`http://127.0.0.1:<port>`)."""
    raw_url = str(base_url or "").strip().rstrip("/")
    clean_host = str(host or "").strip().lower()
    clean_user = str(user_id or "").strip()
    if not raw_url or not clean_host or not clean_user:
        return None
    parsed = urlsplit(raw_url)
    if (
        parsed.scheme != "http"
        or parsed.hostname != "127.0.0.1"
        or parsed.port is None
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.query
        or parsed.fragment
    ):
        log.warning("bridge_protocol_endpoint_rejected")
        return None
    return BridgeEndpoint(
        base_url=raw_url,
        host=clean_host,
        port=int(parsed.port),
        user_id=clean_user,
    )


def validate_client_id(value: Any) -> str:
    if not isinstance(value, str) or not _CLIENT_ID_RE.fullmatch(value):
        raise BridgeProtocolError("invalid_bridge_client_id", 400)
    return value


def validate_sources(values: Sequence[Any]) -> tuple[str, ...]:
    if not isinstance(values, (list, tuple)) or len(values) > BRIDGE_MAX_SOURCES:
        raise BridgeProtocolError("invalid_bridge_sources", 400)
    cleaned: list[str] = []
    seen: set[str] = set()
    for item in values:
        if not isinstance(item, str) or not _SOURCE_ID_RE.fullmatch(item):
            raise BridgeProtocolError("invalid_bridge_sources", 400)
        if item not in seen:
            seen.add(item)
            cleaned.append(item)
    return tuple(cleaned)


def validate_platform(value: Any) -> str:
    normalized = value.strip().lower() if isinstance(value, str) else ""
    if normalized not in ALLOWED_PLATFORMS:
        raise BridgeProtocolError("invalid_bridge_platform", 400)
    return normalized


def validate_mode(value: Any) -> str:
    normalized = value.strip().lower() if isinstance(value, str) else ""
    if normalized not in ALLOWED_MODES:
        raise BridgeProtocolError("invalid_bridge_mode", 400)
    return normalized


def validate_device_role(value: Any) -> str:
    if value is None:
        return "data"
    if not isinstance(value, str):
        raise BridgeProtocolError("invalid_bridge_device_role", 400)
    normalized = value.strip().lower()
    if not normalized:
        return "data"
    if normalized not in ALLOWED_DEVICE_ROLES:
        raise BridgeProtocolError("invalid_bridge_device_role", 400)
    return normalized


def parse_version_tuple(value: str | None) -> tuple[int, int, int] | None:
    """Parse a semantic version string (`X.Y` or `X.Y.Z`) into a 3-tuple."""
    if not isinstance(value, str):
        return None
    cleaned = value.strip()
    if not cleaned or not _VERSION_RE.fullmatch(cleaned):
        return None
    parts = [int(part) for part in cleaned.split(".")]
    while len(parts) < 3:
        parts.append(0)
    return (parts[0], parts[1], parts[2])


def build_query_envelope(
    *,
    capability: str,
    source: str,
    parameters: Mapping[str, Any] | None = None,
    allow_fallback: bool = False,
    refresh: bool = False,
    purpose: str = "research",
    quality: str = "strict",
    job_id: str | None = None,
) -> dict[str, Any]:
    """Build and validate a canonical bridge query envelope."""
    cap = str(capability or "").strip()
    src = str(source or "").strip()
    if not _CAPABILITY_RE.fullmatch(cap):
        raise BridgeProtocolError("invalid_bridge_query", 400)
    if not _SOURCE_ID_RE.fullmatch(src):
        raise BridgeProtocolError("invalid_bridge_query", 400)
    if purpose not in ALLOWED_PURPOSES or quality not in ALLOWED_QUALITIES:
        raise BridgeProtocolError("invalid_bridge_query", 400)
    if parameters is not None and not isinstance(parameters, Mapping):
        raise BridgeProtocolError("invalid_bridge_query", 400)
    query_obj: dict[str, Any] = {
        "capability": cap,
        "source": src,
        "allow_fallback": bool(allow_fallback),
        "parameters": dict(parameters or {}),
        "refresh": bool(refresh),
        "purpose": purpose,
        "quality": quality,
    }
    envelope: dict[str, Any] = {
        "protocol": BRIDGE_PROTOCOL_VERSION,
        "query": query_obj,
    }
    if job_id is not None:
        envelope["job_id"] = str(job_id)[:128]
    return envelope


def validate_query_envelope(envelope: Mapping[str, Any]) -> dict[str, Any]:
    """Validate an incoming bridge query envelope and return the normalized query dict."""
    if not isinstance(envelope, Mapping):
        raise BridgeProtocolError("invalid_bridge_query", 400)
    raw_query = envelope.get("query") if "query" in envelope else envelope
    if not isinstance(raw_query, Mapping):
        raise BridgeProtocolError("invalid_bridge_query", 400)
    built = build_query_envelope(
        capability=str(raw_query.get("capability") or ""),
        source=str(raw_query.get("source") or ""),
        parameters=raw_query.get("parameters") or {},
        allow_fallback=bool(raw_query.get("allow_fallback", False)),
        refresh=bool(raw_query.get("refresh", False)),
        purpose=str(raw_query.get("purpose") or "research"),
        quality=str(raw_query.get("quality") or "strict"),
        job_id=str(envelope["job_id"]) if envelope.get("job_id") is not None else None,
    )
    return dict(built["query"])


def build_result_envelope(
    *,
    rows: Sequence[Mapping[str, Any]],
    status: str | None = None,
    source_url: str = "",
    provider_id: str = "",
    fields: Mapping[str, Any] | None = None,
    limitations: Sequence[str] | None = None,
    missing: Sequence[str] | None = None,
    metadata: Mapping[str, Any] | None = None,
    as_of: str | None = None,
    pages_fetched: int = 1,
    provider_total: int | None = None,
    pagination_complete: bool = True,
    job_id: str | None = None,
) -> dict[str, Any]:
    """Build a canonical bridge result envelope ready for JSON transport."""
    normalized_rows = [dict(r) for r in rows]
    eff_status = status if status is not None else ("complete" if normalized_rows else "empty")
    result_obj: dict[str, Any] = {
        "rows": normalized_rows,
        "status": eff_status,
        "source_url": source_url,
        "provider_id": provider_id,
        "fields": dict(fields) if isinstance(fields, Mapping) else {},
        "limitations": [str(item) for item in (limitations or ())[:32]],
        "missing": [str(item) for item in (missing or ())[:32]],
        "metadata": dict(metadata) if isinstance(metadata, Mapping) else {},
        "as_of": str(as_of) if as_of is not None else None,
        "pages_fetched": max(0, int(pages_fetched)),
        "provider_total": (
            max(0, int(provider_total)) if provider_total is not None else len(normalized_rows)
        ),
        "pagination_complete": bool(pagination_complete),
    }
    envelope: dict[str, Any] = {
        "protocol": BRIDGE_PROTOCOL_VERSION,
        "ok": True,
        "result": result_obj,
    }
    if job_id is not None:
        envelope["job_id"] = str(job_id)[:128]
    return envelope


def validate_result_envelope(
    payload: Mapping[str, Any],
    *,
    default_source: str = "",
    default_capability: str = "",
    max_rows: int = BRIDGE_MAX_ROWS,
    max_bytes: int = BRIDGE_MAX_PAYLOAD_BYTES,
    allow_snapshot: bool = False,
) -> dict[str, Any]:
    """Validate and normalize a bridge result payload with strict row/size/status bounds."""
    if not isinstance(payload, Mapping):
        raise BridgeProtocolError("local_data_bridge_invalid_response", 502)
    raw_result = payload.get("result") if isinstance(payload.get("result"), Mapping) else payload
    if not isinstance(raw_result, Mapping):
        raise BridgeProtocolError("local_data_bridge_invalid_response", 502)

    rows = raw_result.get("rows", [])
    if not isinstance(rows, list) or any(not isinstance(item, dict) for item in rows):
        raise BridgeProtocolError("local_data_bridge_invalid_response", 502)
    if len(rows) > max_rows:
        raise BridgeProtocolError("row_limit", 413)

    encoded_rows = json.dumps(rows, ensure_ascii=False, default=str).encode("utf-8")
    if len(encoded_rows) > max_bytes:
        raise BridgeProtocolError("query_size_limit", 413)

    status = raw_result.get("status", "complete" if rows else "empty")
    allowed = ALLOWED_RESULT_STATUSES | ({"snapshot"} if allow_snapshot else set())
    if not isinstance(status, str) or status not in allowed:
        raise BridgeProtocolError("local_data_bridge_invalid_response", 502)

    source_url = raw_result.get("source_url")
    if not isinstance(source_url, str) or not source_url.strip():
        source_url = f"bridge://{default_source}/{default_capability}"
    provider_id = raw_result.get("provider_id")
    if not isinstance(provider_id, str) or not provider_id.strip():
        provider_id = default_source

    raw_fields = raw_result.get("fields")
    fields: dict[str, Any] = dict(raw_fields) if isinstance(raw_fields, dict) else {}
    for row in rows:
        for key in row:
            fields.setdefault(key, {"unit": None, "currency": None})

    raw_limitations = raw_result.get("limitations")
    limitations = (
        [str(item) for item in raw_limitations[:32]] if isinstance(raw_limitations, list) else []
    )
    raw_missing = raw_result.get("missing")
    missing = [str(item) for item in raw_missing[:32]] if isinstance(raw_missing, list) else []
    raw_meta = raw_result.get("metadata")
    metadata: dict[str, Any] = dict(raw_meta) if isinstance(raw_meta, dict) else {}
    metadata["via_local_data_bridge"] = True

    as_of = raw_result.get("as_of")
    clean_as_of = str(as_of) if as_of is not None else None
    pages_fetched = raw_result.get("pages_fetched", 1)
    if isinstance(pages_fetched, bool) or not isinstance(pages_fetched, int) or pages_fetched < 0:
        pages_fetched = 1
    provider_total = raw_result.get("provider_total")
    if (
        provider_total is None
        or isinstance(provider_total, bool)
        or not isinstance(provider_total, int)
        or provider_total < 0
    ):
        provider_total = len(rows)

    return {
        "rows": rows,
        "encoded_rows": encoded_rows,
        "raw_bytes": len(encoded_rows),
        "status": status,
        "source_url": source_url,
        "provider_id": provider_id,
        "fields": fields,
        "limitations": limitations,
        "missing": missing,
        "metadata": metadata,
        "as_of": clean_as_of,
        "pages_fetched": pages_fetched,
        "provider_total": provider_total,
        "pagination_complete": bool(raw_result.get("pagination_complete", True)),
    }


def normalize_bridge_status(
    payload: Mapping[str, Any] | None,
    *,
    fallback_reason: str = "local_data_bridge_unavailable",
) -> dict[str, Any]:
    """Normalize a gateway status response into a fixed safe dictionary."""
    if not isinstance(payload, Mapping):
        return {
            "connected": False,
            "sources": [],
            "reason": sanitize_bridge_error_code(fallback_reason),
        }
    return {
        "connected": bool(payload.get("connected")),
        "client_id": payload.get("client_id"),
        "host_platform": payload.get("host_platform"),
        "mode": payload.get("mode"),
        "sources": list(payload.get("sources") or ()),
        "last_seen_at": payload.get("last_seen_at"),
    }


class _BridgeNoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> None:  # type: ignore[override]
        raise BridgeProtocolError("redirect_denied", 502)


def strip_bridge_proxy_env(env: Mapping[str, str] | None = None) -> dict[str, str]:
    """Return a shallow copy of `env` (or `os.environ`) with proxy env keys removed."""
    return strip_proxy_env(env)


@contextmanager
def bridge_no_proxy_env() -> Iterator[None]:
    """Context manager clearing proxy env keys during a synchronous bridge call."""
    with no_proxy_env():
        yield


def build_bridge_urllib_opener(*, strip_proxy: bool = True) -> urllib.request.OpenerDirector:
    """Create a stdlib urllib opener that refuses redirects and strips proxies by default."""
    handlers: list[Any] = [_BridgeNoRedirectHandler()]
    if strip_proxy:
        handlers.append(urllib.request.ProxyHandler({}))
    return urllib.request.build_opener(*handlers)


def build_bridge_httpx_kwargs(
    *,
    timeout: float = BRIDGE_DEFAULT_QUERY_TIMEOUT_SECONDS,
    strip_proxy: bool = True,
    headers: Mapping[str, str] | None = None,
    transport: Any = None,
) -> dict[str, Any]:
    """Build safe `httpx.AsyncClient` / `httpx.Client` kwargs for bridge traffic."""
    return build_httpx_client_kwargs(
        timeout=timeout,
        transport=transport,
        headers=headers,
        follow_redirects=False,
        strip_proxy=strip_proxy,
    )
