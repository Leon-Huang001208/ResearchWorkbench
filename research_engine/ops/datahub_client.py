"""Pure stdlib + httpx DataHub HTTP/MCP client for Research Engine ops.

Layering contract (docs/architecture/research-web/layer-boundaries.json):
- ZERO imports of ``app.research_web`` (strictly obeys ``research_engine_web_ratchet``).
- Calls local Research Web DataHub HTTP tool endpoint:
    ``POST {base_url}/api/research/data/tools/{tool_name}/execute``
  with official headers (``Content-Type: application/json``, ``Origin: {origin}``,
  plus optional Bearer token / session cookie + ``X-RWB-Page-User`` / tenant key)
  or optional MCP Harness StreamableHTTP endpoint (``/mcp/harness`` with Bearer PAT).
- Credentials are loaded ONLY from explicit arguments, environment variables, or a
  ``0600`` regular file under ``~/.research-workbench/secrets/`` — never hardcoded,
  never bypassing auth, and never logged.
- Enforces per-tool timeout (default 5.0s) and bounded concurrency to protect upstream
  DataHub providers (e.g. OpenBB) against burst ``datahub_busy`` / 504 errors.
- Returns a clean normalized envelope ``{ok, degraded, source_tool, data, error, ...}``
  so callers fall back to the latest local PIT lake snapshot with an explicit degraded
  flag instead of falling back to raw external ``urllib`` crawlers.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import os
import sqlite3
import stat
import time
from collections.abc import Callable, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import httpx

from research_engine import DB_PATH

log = logging.getLogger(__name__)

DEFAULT_DATAHUB_HTTP_URL = "http://127.0.0.1:8088"
DEFAULT_HARNESS_URL = "http://127.0.0.1:3081/mcp/harness"
DEFAULT_TOOL_TIMEOUT_SECONDS = 5.0
DEFAULT_MAX_CONCURRENCY = 3
DEFAULT_SECRET_PATH = Path.home() / ".research-workbench" / "secrets" / "datahub_client.json"
ALLOWED_SECRET_ROOT = Path.home() / ".research-workbench" / "secrets"

_TRANSIENT_ERROR_CODES = frozenset({"provider_busy", "datahub_busy", "vendor_timeout"})


def _derive_origin(url: str) -> str:
    parsed = urlsplit(str(url or "").strip())
    if parsed.scheme in {"http", "https"} and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"
    return DEFAULT_DATAHUB_HTTP_URL


def _safe_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _extract_rows(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    for key in ("rows", "items"):
        raw = payload.get(key)
        if isinstance(raw, list):
            return [item for item in raw if isinstance(item, dict)]
    nested = payload.get("result")
    if isinstance(nested, dict):
        for key in ("items", "rows"):
            raw = nested.get(key)
            if isinstance(raw, list):
                return [item for item in raw if isinstance(item, dict)]
    return []


def _extract_error_code(payload: Any) -> str | None:
    if payload is None:
        return "empty_payload"
    if not isinstance(payload, dict):
        return f"invalid_payload_type:{type(payload).__name__}"
    err = payload.get("error")
    if err:
        if isinstance(err, dict):
            return str(err.get("code") or err.get("message") or "datahub_error")
        return str(err)
    status_val = str(payload.get("status") or "").strip().lower()
    if payload.get("ok") is False or payload.get("data_success") is False:
        # DataHub marks truncated pagination as status="partial" with data_success=False
        # even when valid live rows were returned (e.g. CLS telegraph returning 18/25 rows).
        if status_val == "partial" and _extract_rows(payload):
            return None
        return str(
            payload.get("failure_code")
            or payload.get("status")
            or payload.get("message")
            or "datahub_failed"
        )
    if status_val in {"error", "failed", "not_loaded"}:
        return str(payload.get("failure_code") or status_val)
    return None


def _parse_mcp_http_body(resp: httpx.Response) -> dict[str, Any]:
    text = resp.text.strip()
    if text.startswith(("event:", "data:")) or "\ndata:" in text:
        for line in text.splitlines():
            if line.startswith("data:"):
                parsed = json.loads(line[5:].strip())
                if isinstance(parsed, dict):
                    return parsed
    parsed = resp.json()
    if not isinstance(parsed, dict):
        raise TypeError("mcp_response_not_object")
    return parsed


def _load_secret_file(
    secret_path: Path,
    *,
    require_0600: bool = True,
) -> dict[str, Any]:
    """Load JSON config from a regular 0600 file without logging or leaking secret values."""
    try:
        st = os.lstat(secret_path)
    except FileNotFoundError as exc:
        raise FileNotFoundError(f"datahub_secret_not_found:{secret_path}") from exc
    except OSError as exc:
        raise PermissionError(f"datahub_secret_stat_failed:{secret_path}") from exc

    if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
        raise PermissionError(f"datahub_secret_must_be_regular_file:{secret_path}")

    mode = stat.S_IMODE(st.st_mode)
    if require_0600 and (mode & 0o077) != 0:
        raise PermissionError(f"datahub_secret_requires_0600_mode:{oct(mode)}")

    try:
        raw = json.loads(secret_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"datahub_secret_invalid_json:{secret_path}") from exc

    if not isinstance(raw, dict):
        raise TypeError("datahub_secret_root_must_be_object")
    return raw


@dataclass(frozen=True)
class DataHubClientConfig:
    """Immutable connection and auth configuration for :class:`DataHubToolClient`."""

    base_url: str = DEFAULT_DATAHUB_HTTP_URL
    mode: str = "http"  # "http" | "mcp_harness"
    origin: str = DEFAULT_DATAHUB_HTTP_URL
    bearer_token: str | None = None
    session_cookie: str | None = None
    page_user: str | None = None
    tenant_gateway_key: str | None = None
    timeout_seconds: float = DEFAULT_TOOL_TIMEOUT_SECONDS
    max_concurrency: int = DEFAULT_MAX_CONCURRENCY
    secret_path: Path | None = None

    def sanitized_summary(self) -> dict[str, Any]:
        """Return safe diagnostic metadata with all credentials redacted."""
        return {
            "base_url": self.base_url,
            "mode": self.mode,
            "origin": self.origin,
            "has_bearer_token": bool(self.bearer_token),
            "has_session_cookie": bool(self.session_cookie),
            "has_page_user": bool(self.page_user),
            "has_tenant_gateway_key": bool(self.tenant_gateway_key),
            "timeout_seconds": self.timeout_seconds,
            "max_concurrency": self.max_concurrency,
        }


def load_datahub_client_config(
    secret_path: Path | str | None = None,
    *,
    require_0600: bool = True,
    env: Mapping[str, str] | None = None,
) -> DataHubClientConfig:
    """Resolve DataHub client config from env vars and optional 0600 secret JSON file.

    Precedence: explicit environment variables > 0600 secret file > safe localhost:8088 defaults.
    """
    environ = env if env is not None else os.environ
    secret_data: dict[str, Any] = {}
    resolved_secret: Path | None = None

    explicit_secret = secret_path or environ.get("RWB_DATAHUB_SECRET_FILE")
    if explicit_secret:
        candidate = Path(explicit_secret).expanduser()
        secret_data = _load_secret_file(candidate, require_0600=require_0600)
        resolved_secret = candidate
    elif DEFAULT_SECRET_PATH.exists() or DEFAULT_SECRET_PATH.is_symlink():
        secret_data = _load_secret_file(DEFAULT_SECRET_PATH, require_0600=require_0600)
        resolved_secret = DEFAULT_SECRET_PATH

    raw_url = (
        environ.get("RWB_DATAHUB_HTTP_URL")
        or environ.get("RWB_DATAHUB_BASE_URL")
        or environ.get("RWB_HARNESS_URL")
        or str(secret_data.get("base_url") or secret_data.get("url") or "").strip()
        or DEFAULT_DATAHUB_HTTP_URL
    ).strip()

    mode_raw = (
        environ.get("RWB_DATAHUB_MODE") or str(secret_data.get("mode") or "").strip()
    ).lower()
    if mode_raw in {"http", "mcp_harness"}:
        mode = mode_raw
    elif raw_url.rstrip("/").endswith("/mcp/harness"):
        mode = "mcp_harness"
    else:
        mode = "http"

    bearer = (
        environ.get("RWB_DATAHUB_TOKEN")
        or environ.get("RWB_HARNESS_PAT")
        or str(secret_data.get("bearer_token") or secret_data.get("token") or "").strip()
        or None
    )
    session_cookie = (
        environ.get("RWB_DATAHUB_SESSION_COOKIE")
        or str(secret_data.get("session_cookie") or "").strip()
        or None
    )
    page_user = (
        environ.get("RWB_DATAHUB_PAGE_USER")
        or str(secret_data.get("page_user") or "").strip()
        or None
    )
    tenant_key = (
        environ.get("RWB_DATAHUB_TENANT_KEY")
        or str(secret_data.get("tenant_gateway_key") or "").strip()
        or None
    )
    origin = (
        environ.get("RWB_DATAHUB_ORIGIN")
        or str(secret_data.get("origin") or "").strip()
        or _derive_origin(raw_url)
    ).strip()

    timeout_raw = _safe_float(
        environ.get("RWB_DATAHUB_TIMEOUT_SECONDS") or secret_data.get("timeout_seconds")
    )
    timeout_s = (
        max(0.2, min(float(timeout_raw), 60.0))
        if timeout_raw is not None
        else DEFAULT_TOOL_TIMEOUT_SECONDS
    )

    conc_raw = _safe_float(
        environ.get("RWB_DATAHUB_MAX_CONCURRENCY") or secret_data.get("max_concurrency")
    )
    max_conc = max(1, min(int(conc_raw), 8)) if conc_raw is not None else DEFAULT_MAX_CONCURRENCY

    return DataHubClientConfig(
        base_url=raw_url.rstrip("/"),
        mode=mode,
        origin=origin.rstrip("/"),
        bearer_token=bearer,
        session_cookie=session_cookie,
        page_user=page_user,
        tenant_gateway_key=tenant_key,
        timeout_seconds=timeout_s,
        max_concurrency=max_conc,
        secret_path=resolved_secret,
    )


def _make_envelope(
    *,
    ok: bool,
    degraded: bool,
    source_tool: str,
    data: Any,
    error: str | None,
    rows: list[dict[str, Any]] | None = None,
    as_of: str | None = None,
    provider: str | None = None,
    fallback_used: bool = False,
    latency_ms: float = 0.0,
) -> dict[str, Any]:
    return {
        "ok": bool(ok),
        "degraded": bool(degraded),
        "source_tool": str(source_tool),
        "data": data,
        "error": error,
        "rows": list(rows) if rows is not None else _extract_rows(data),
        "as_of": as_of,
        "provider": provider,
        "fallback_used": bool(fallback_used),
        "latency_ms": round(float(latency_ms), 2),
    }


def _apply_fallback(
    tool_name: str,
    err_code: str,
    fallback_fn: Callable[[], Any] | None,
    latency_ms: float,
) -> dict[str, Any]:
    if fallback_fn is not None:
        try:
            fb_data = fallback_fn()
            if fb_data is not None:
                fb_rows = _extract_rows(fb_data)
                fb_as_of = fb_data.get("as_of") if isinstance(fb_data, dict) else None
                return _make_envelope(
                    ok=False,
                    degraded=True,
                    source_tool=tool_name,
                    data=fb_data,
                    error=err_code,
                    rows=fb_rows,
                    as_of=str(fb_as_of) if fb_as_of else None,
                    provider="local_lake_snapshot",
                    fallback_used=True,
                    latency_ms=latency_ms,
                )
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "datahub_fallback_failed tool=%s error_type=%s",
                tool_name,
                type(exc).__name__,
            )
    return _make_envelope(
        ok=False,
        degraded=True,
        source_tool=tool_name,
        data=None,
        error=err_code,
        rows=[],
        as_of=None,
        provider=None,
        fallback_used=False,
        latency_ms=latency_ms,
    )


class DataHubToolClient:
    """Async + sync client for Research Web DataHub HTTP tool execution & MCP Harness."""

    def __init__(
        self,
        config: DataHubClientConfig | None = None,
        *,
        base_url: str | None = None,
        mode: str | None = None,
        origin: str | None = None,
        bearer_token: str | None = None,
        session_cookie: str | None = None,
        page_user: str | None = None,
        tenant_gateway_key: str | None = None,
        timeout_seconds: float | None = None,
        max_concurrency: int | None = None,
        async_transport: httpx.AsyncBaseTransport | None = None,
        sync_transport: httpx.BaseTransport | None = None,
    ) -> None:
        base_cfg = config or load_datahub_client_config()
        resolved_url = (base_url if base_url is not None else base_cfg.base_url).rstrip("/")
        resolved_mode = (
            mode
            if mode is not None
            else ("mcp_harness" if resolved_url.endswith("/mcp/harness") else base_cfg.mode)
        )
        resolved_origin = (
            origin
            if origin is not None
            else (_derive_origin(resolved_url) if base_url is not None else base_cfg.origin)
        ).rstrip("/")
        self.config = DataHubClientConfig(
            base_url=resolved_url,
            mode=resolved_mode,
            origin=resolved_origin,
            bearer_token=bearer_token if bearer_token is not None else base_cfg.bearer_token,
            session_cookie=(
                session_cookie if session_cookie is not None else base_cfg.session_cookie
            ),
            page_user=page_user if page_user is not None else base_cfg.page_user,
            tenant_gateway_key=(
                tenant_gateway_key
                if tenant_gateway_key is not None
                else base_cfg.tenant_gateway_key
            ),
            timeout_seconds=(
                float(timeout_seconds) if timeout_seconds is not None else base_cfg.timeout_seconds
            ),
            max_concurrency=(
                max(1, int(max_concurrency))
                if max_concurrency is not None
                else base_cfg.max_concurrency
            ),
            secret_path=base_cfg.secret_path,
        )
        self._async_transport = async_transport
        self._sync_transport = sync_transport

    def _build_http_headers(self) -> dict[str, str]:
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Origin": self.config.origin,
        }
        if self.config.bearer_token:
            headers["Authorization"] = f"Bearer {self.config.bearer_token}"
        if self.config.session_cookie:
            headers["Cookie"] = f"rwb_session={self.config.session_cookie}"
        if self.config.page_user:
            headers["X-RWB-Page-User"] = self.config.page_user
        if self.config.tenant_gateway_key:
            headers["X-RWB-Tenant-Gateway-Key"] = self.config.tenant_gateway_key
        return headers

    def _build_http_endpoint(self, tool_name: str) -> str:
        safe_name = quote(str(tool_name).strip(), safe="")
        base = self.config.base_url.rstrip("/")
        if base.endswith("/api/research"):
            return f"{base}/data/tools/{safe_name}/execute"
        return f"{base}/api/research/data/tools/{safe_name}/execute"

    @staticmethod
    def _build_http_body(
        arguments: dict[str, Any] | None,
        *,
        refresh: bool = False,
        scope: str | None = None,
        call_id: str | None = None,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {"arguments": dict(arguments or {})}
        if refresh:
            body["refresh"] = True
        if scope:
            body["scope"] = str(scope)
        if call_id:
            body["call_id"] = str(call_id)
        return body

    @staticmethod
    def _classify_http_error(resp: httpx.Response) -> str:
        detail = ""
        try:
            payload = resp.json()
            if isinstance(payload, dict):
                err = payload.get("error")
                if isinstance(err, dict):
                    detail = str(err.get("code") or "")
                elif isinstance(err, str):
                    detail = err
        except (ValueError, TypeError):
            detail = ""
        if detail:
            return f"http_{resp.status_code}:{detail}"
        return f"http_{resp.status_code}"

    async def _execute_http_async(
        self,
        client: httpx.AsyncClient,
        tool_name: str,
        arguments: dict[str, Any] | None,
        *,
        refresh: bool,
        scope: str | None,
        call_id: str | None,
        timeout: float,
    ) -> dict[str, Any]:
        endpoint = self._build_http_endpoint(tool_name)
        headers = self._build_http_headers()
        body = self._build_http_body(arguments, refresh=refresh, scope=scope, call_id=call_id)
        resp = await client.post(endpoint, json=body, headers=headers, timeout=timeout)
        if resp.status_code >= 400:
            raise RuntimeError(self._classify_http_error(resp))
        payload = resp.json()
        err_code = _extract_error_code(payload)
        if err_code is not None:
            raise RuntimeError(err_code)
        return payload

    async def _execute_mcp_async(
        self,
        client: httpx.AsyncClient,
        tool_name: str,
        arguments: dict[str, Any] | None,
        *,
        timeout: float,
    ) -> dict[str, Any]:
        if not self.config.bearer_token:
            raise RuntimeError("mcp_harness_token_missing")
        url = self.config.base_url
        headers: dict[str, str] = {
            "Authorization": f"Bearer {self.config.bearer_token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        deadline = time.monotonic() + timeout
        req_id = 1

        async def _post(method: str, params: dict[str, Any]) -> dict[str, Any]:
            nonlocal req_id
            remaining = max(0.2, deadline - time.monotonic())
            resp = await client.post(
                url,
                json={"jsonrpc": "2.0", "id": req_id, "method": method, "params": params},
                headers=headers,
                timeout=remaining,
            )
            req_id += 1
            if resp.status_code >= 400:
                raise RuntimeError(self._classify_http_error(resp))
            sid = resp.headers.get("mcp-session-id")
            if sid:
                headers["Mcp-Session-Id"] = sid
            return _parse_mcp_http_body(resp)

        def _unwrap(rpc_body: dict[str, Any]) -> dict[str, Any]:
            if "error" in rpc_body:
                err_obj = rpc_body["error"]
                code = err_obj.get("code") if isinstance(err_obj, dict) else "mcp_error"
                raise RuntimeError(f"mcp_rpc_error:{code}")
            res = rpc_body.get("result") or {}
            if res.get("isError"):
                raise RuntimeError("mcp_tool_error")
            if isinstance(res.get("structuredContent"), dict):
                return res["structuredContent"]
            content = res.get("content")
            if isinstance(content, list) and content and isinstance(content[0], dict):
                parsed = json.loads(str(content[0].get("text") or "{}"))
                if isinstance(parsed, dict):
                    return parsed
            return {}

        await _post(
            "initialize",
            {
                "protocolVersion": "2025-06-18",
                "capabilities": {},
                "clientInfo": {"name": "rwb-ops-datahub-client", "version": "1.0"},
            },
        )
        data = _unwrap(
            await _post(
                "tools/call",
                {
                    "name": "rwb_datahub_execute_tool",
                    "arguments": {"tool_name": tool_name, "arguments": dict(arguments or {})},
                },
            )
        )
        # Poll async DataHub job within remaining timeout budget
        if (
            isinstance(data, dict)
            and data.get("id")
            and data.get("status") in {"running", "queued", "pending"}
        ):
            qid = str(data["id"])
            while time.monotonic() < deadline:
                await asyncio.sleep(min(0.25, max(0.05, deadline - time.monotonic())))
                polled = _unwrap(
                    await _post(
                        "tools/call",
                        {
                            "name": "rwb_datahub_status",
                            "arguments": {"query_id": qid, "offset": 0, "limit": 500},
                        },
                    )
                )
                st = str(polled.get("status") or "").lower()
                if st in {"completed", "failed", "cancelled"}:
                    if st != "completed" or polled.get("data_success") is False:
                        raise RuntimeError(str(polled.get("failure_code") or f"mcp_job_{st}"))
                    res_block = polled.get("result") or {}
                    if isinstance(res_block, dict) and "items" in res_block:
                        polled["rows"] = list(res_block.get("items") or [])
                    return polled
            raise TimeoutError("mcp_job_timeout")

        err_code = _extract_error_code(data)
        if err_code is not None:
            raise RuntimeError(err_code)
        return data

    async def execute_tool(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        refresh: bool = False,
        scope: str | None = None,
        call_id: str | None = None,
        timeout: float | None = None,
        fallback_fn: Callable[[], Any] | None = None,
    ) -> dict[str, Any]:
        """Execute one DataHub tool with hard timeout and degraded fallback envelope."""
        started = time.monotonic()
        eff_timeout = float(timeout) if timeout is not None else self.config.timeout_seconds
        eff_timeout = max(0.1, eff_timeout)

        try:
            async with asyncio.timeout(eff_timeout):
                async with httpx.AsyncClient(
                    transport=self._async_transport,
                    timeout=httpx.Timeout(eff_timeout, connect=min(eff_timeout, 3.0)),
                    follow_redirects=False,
                    trust_env=False,
                ) as client:
                    if self.config.mode == "mcp_harness":
                        payload = await self._execute_mcp_async(
                            client, tool_name, arguments, timeout=eff_timeout
                        )
                    else:
                        payload = await self._execute_http_async(
                            client,
                            tool_name,
                            arguments,
                            refresh=refresh,
                            scope=scope,
                            call_id=call_id,
                            timeout=eff_timeout,
                        )
            latency_ms = (time.monotonic() - started) * 1000.0
            rows = _extract_rows(payload)
            return _make_envelope(
                ok=True,
                degraded=False,
                source_tool=tool_name,
                data=payload,
                error=None,
                rows=rows,
                as_of=str(payload.get("as_of")) if payload.get("as_of") else None,
                provider=(
                    str(payload.get("provider") or payload.get("source"))
                    if (payload.get("provider") or payload.get("source"))
                    else None
                ),
                fallback_used=False,
                latency_ms=latency_ms,
            )
        except asyncio.CancelledError:
            raise
        except (TimeoutError, httpx.TimeoutException):
            latency_ms = (time.monotonic() - started) * 1000.0
            log.warning("datahub_tool_timeout tool=%s timeout_s=%.2f", tool_name, eff_timeout)
            return _apply_fallback(tool_name, "timeout", fallback_fn, latency_ms)
        except httpx.ConnectError:
            latency_ms = (time.monotonic() - started) * 1000.0
            log.warning("datahub_tool_unreachable tool=%s", tool_name)
            return _apply_fallback(tool_name, "connection_error", fallback_fn, latency_ms)
        except httpx.HTTPError as exc:
            latency_ms = (time.monotonic() - started) * 1000.0
            log.warning(
                "datahub_tool_http_error tool=%s error_type=%s", tool_name, type(exc).__name__
            )
            return _apply_fallback(
                tool_name, f"http_transport:{type(exc).__name__}", fallback_fn, latency_ms
            )
        except (RuntimeError, ValueError, TypeError) as exc:
            latency_ms = (time.monotonic() - started) * 1000.0
            code = str(exc) or type(exc).__name__
            log.warning("datahub_tool_failed tool=%s code=%s", tool_name, code)
            return _apply_fallback(tool_name, code, fallback_fn, latency_ms)

    async def execute_many(
        self,
        calls: Sequence[Mapping[str, Any]],
        *,
        max_concurrency: int | None = None,
        timeout: float | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Execute multiple DataHub tool calls concurrently with bounded semaphore & per-tool timeout.

        Each item in ``calls`` is a dict with:
        - ``key`` (optional str, defaults to ``tool_name`` or ``f"{tool_name}_{idx}"``)
        - ``tool_name`` (required str)
        - ``arguments`` (optional dict)
        - ``refresh`` (optional bool)
        - ``scope`` (optional str)
        - ``call_id`` (optional str)
        - ``timeout`` (optional float)
        - ``fallback_fn`` (optional callable)
        """
        limit = max(1, int(max_concurrency or self.config.max_concurrency))
        semaphore = asyncio.Semaphore(limit)
        results: dict[str, dict[str, Any]] = {}

        async def _run_one(idx: int, spec: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
            tool_name = str(spec["tool_name"])
            key = str(spec.get("key") or f"{tool_name}_{idx}")
            async with semaphore:
                env = await self.execute_tool(
                    tool_name,
                    spec.get("arguments"),
                    refresh=bool(spec.get("refresh", False)),
                    scope=spec.get("scope"),
                    call_id=spec.get("call_id"),
                    timeout=spec.get("timeout", timeout),
                    fallback_fn=spec.get("fallback_fn"),
                )
            return key, env

        pairs = await asyncio.gather(*(_run_one(idx, spec) for idx, spec in enumerate(calls)))
        for key, env in pairs:
            results[key] = env
        return results

    def execute_tool_sync(
        self,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
        *,
        refresh: bool = False,
        scope: str | None = None,
        call_id: str | None = None,
        timeout: float | None = None,
        fallback_fn: Callable[[], Any] | None = None,
    ) -> dict[str, Any]:
        """Synchronous wrapper for :meth:`execute_tool` safe inside or outside an event loop."""
        if self._sync_transport is not None and self.config.mode == "http":
            started = time.monotonic()
            eff_timeout = max(
                0.1, float(timeout) if timeout is not None else self.config.timeout_seconds
            )
            try:
                with httpx.Client(
                    transport=self._sync_transport,
                    timeout=httpx.Timeout(eff_timeout, connect=min(eff_timeout, 3.0)),
                    follow_redirects=False,
                    trust_env=False,
                ) as client:
                    resp = client.post(
                        self._build_http_endpoint(tool_name),
                        json=self._build_http_body(
                            arguments, refresh=refresh, scope=scope, call_id=call_id
                        ),
                        headers=self._build_http_headers(),
                        timeout=eff_timeout,
                    )
                if resp.status_code >= 400:
                    raise RuntimeError(self._classify_http_error(resp))
                payload = resp.json()
                err_code = _extract_error_code(payload)
                if err_code is not None:
                    raise RuntimeError(err_code)
                latency_ms = (time.monotonic() - started) * 1000.0
                return _make_envelope(
                    ok=True,
                    degraded=False,
                    source_tool=tool_name,
                    data=payload,
                    error=None,
                    rows=_extract_rows(payload),
                    as_of=str(payload.get("as_of")) if payload.get("as_of") else None,
                    provider=(
                        str(payload.get("provider") or payload.get("source"))
                        if (payload.get("provider") or payload.get("source"))
                        else None
                    ),
                    fallback_used=False,
                    latency_ms=latency_ms,
                )
            except (TimeoutError, httpx.TimeoutException):
                return _apply_fallback(
                    tool_name, "timeout", fallback_fn, (time.monotonic() - started) * 1000.0
                )
            except httpx.ConnectError:
                return _apply_fallback(
                    tool_name,
                    "connection_error",
                    fallback_fn,
                    (time.monotonic() - started) * 1000.0,
                )
            except httpx.HTTPError as exc:
                return _apply_fallback(
                    tool_name,
                    f"http_transport:{type(exc).__name__}",
                    fallback_fn,
                    (time.monotonic() - started) * 1000.0,
                )
            except (RuntimeError, ValueError, TypeError) as exc:
                return _apply_fallback(
                    tool_name,
                    str(exc) or type(exc).__name__,
                    fallback_fn,
                    (time.monotonic() - started) * 1000.0,
                )

        coro = self.execute_tool(
            tool_name,
            arguments,
            refresh=refresh,
            scope=scope,
            call_id=call_id,
            timeout=timeout,
            fallback_fn=fallback_fn,
        )
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(coro)
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()

    def execute_many_sync(
        self,
        calls: Sequence[Mapping[str, Any]],
        *,
        max_concurrency: int | None = None,
        timeout: float | None = None,
    ) -> dict[str, dict[str, Any]]:
        """Synchronous wrapper for :meth:`execute_many`."""
        if self._sync_transport is not None and self.config.mode == "http":
            limit = max(1, int(max_concurrency or self.config.max_concurrency))
            results: dict[str, dict[str, Any]] = {}

            def _worker(idx_spec: tuple[int, Mapping[str, Any]]) -> tuple[str, dict[str, Any]]:
                idx, spec = idx_spec
                tool_name = str(spec["tool_name"])
                key = str(spec.get("key") or f"{tool_name}_{idx}")
                env = self.execute_tool_sync(
                    tool_name,
                    spec.get("arguments"),
                    refresh=bool(spec.get("refresh", False)),
                    scope=spec.get("scope"),
                    call_id=spec.get("call_id"),
                    timeout=spec.get("timeout", timeout),
                    fallback_fn=spec.get("fallback_fn"),
                )
                return key, env

            with ThreadPoolExecutor(max_workers=limit) as pool:
                for key, env in pool.map(_worker, enumerate(calls)):
                    results[key] = env
            return results

        coro = self.execute_many(calls, max_concurrency=max_concurrency, timeout=timeout)
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(coro)
        with ThreadPoolExecutor(max_workers=1) as pool:
            return pool.submit(asyncio.run, coro).result()

    # -----------------------------------------------------------------------
    # Typed convenience wrappers for official DataHub tools
    # -----------------------------------------------------------------------

    async def get_index_quote(
        self,
        *,
        index_set: str | None = "global-v1",
        index: str | None = None,
        refresh: bool = False,
        timeout: float | None = None,
        fallback_fn: Callable[[], Any] | None = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {}
        if index:
            args["index"] = index
        elif index_set:
            args["index_set"] = index_set
        if refresh:
            args["refresh"] = True
        return await self.execute_tool(
            "get_index_quote",
            args,
            refresh=refresh,
            scope="market",
            timeout=timeout,
            fallback_fn=fallback_fn,
        )

    async def get_stock_quote(
        self,
        assets: Sequence[str],
        *,
        fields: Sequence[str] | None = None,
        refresh: bool = False,
        timeout: float | None = None,
        fallback_fn: Callable[[], Any] | None = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {"assets": list(assets)}
        if fields:
            args["fields"] = list(fields)
        return await self.execute_tool(
            "get_stock_quote",
            args,
            refresh=refresh,
            scope="market",
            timeout=timeout,
            fallback_fn=fallback_fn,
        )

    async def get_index_kline(
        self,
        index: str,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
        count: int | None = None,
        refresh: bool = False,
        timeout: float | None = None,
        fallback_fn: Callable[[], Any] | None = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {"index": index}
        if start_date:
            args["start_date"] = start_date
        if end_date:
            args["end_date"] = end_date
        if count is not None:
            args["count"] = int(count)
        return await self.execute_tool(
            "get_index_kline",
            args,
            refresh=refresh,
            scope="market",
            timeout=timeout,
            fallback_fn=fallback_fn,
        )

    async def get_economic_calendar(
        self,
        *,
        scope: str = "official_schedule",
        source_id: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        refresh: bool = False,
        timeout: float | None = None,
        fallback_fn: Callable[[], Any] | None = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {"scope": scope}
        if source_id:
            args["source_id"] = source_id
        if start_date:
            args["start_date"] = start_date
        if end_date:
            args["end_date"] = end_date
        return await self.execute_tool(
            "get_economic_calendar",
            args,
            refresh=refresh,
            scope="calendar",
            timeout=timeout,
            fallback_fn=fallback_fn,
        )

    async def get_financial_news(
        self,
        *,
        query: str | None = None,
        limit: int = 20,
        refresh: bool = False,
        timeout: float | None = None,
        fallback_fn: Callable[[], Any] | None = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {"limit": max(1, min(int(limit), 100))}
        if query:
            args["query"] = query
        return await self.execute_tool(
            "get_financial_news",
            args,
            refresh=refresh,
            scope="intel",
            timeout=timeout,
            fallback_fn=fallback_fn,
        )

    async def get_trading_calendar(
        self,
        *,
        market: str = "CN",
        start_date: str | None = None,
        end_date: str | None = None,
        refresh: bool = False,
        timeout: float | None = None,
        fallback_fn: Callable[[], Any] | None = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {"market": market}
        if start_date:
            args["start_date"] = start_date
        if end_date:
            args["end_date"] = end_date
        return await self.execute_tool(
            "get_trading_calendar",
            args,
            refresh=refresh,
            scope="market",
            timeout=timeout,
            fallback_fn=fallback_fn,
        )

    async def get_commodity_spot(
        self,
        *,
        symbol: str | None = None,
        refresh: bool = False,
        timeout: float | None = None,
        fallback_fn: Callable[[], Any] | None = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {}
        if symbol:
            args["asset"] = symbol
        return await self.execute_tool(
            "get_commodity_spot",
            args,
            refresh=refresh,
            scope="market",
            timeout=timeout,
            fallback_fn=fallback_fn,
        )

    async def get_macro_allocation_signals(
        self,
        *,
        view: str | None = None,
        limit: int = 30,
        refresh: bool = False,
        timeout: float | None = None,
        fallback_fn: Callable[[], Any] | None = None,
    ) -> dict[str, Any]:
        args: dict[str, Any] = {"limit": max(1, min(int(limit), 200))}
        if view:
            args["view"] = view
        return await self.execute_tool(
            "get_macro_allocation_signals",
            args,
            refresh=refresh,
            scope="frameworks",
            timeout=timeout,
            fallback_fn=fallback_fn,
        )


# ---------------------------------------------------------------------------
# Local PIT Lake Read-Only Snapshot Fallbacks (NEVER external urllib crawlers)
# ---------------------------------------------------------------------------


def _connect_readonly_lake(db_path: Path) -> sqlite3.Connection | None:
    path = Path(db_path)
    if not path.is_file():
        return None
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ? LIMIT 1",
        (table_name,),
    ).fetchone()
    return row is not None


def load_lake_stock_quotes_fallback(
    symbols: Sequence[str],
    *,
    db_path: Path = DB_PATH,
) -> dict[str, Any] | None:
    """Read latest local PIT SQLite daily close snapshot for symbols when DataHub is unavailable."""
    conn = _connect_readonly_lake(db_path)
    if conn is None:
        return None
    try:
        if not _table_exists(conn, "bars_daily_raw"):
            return None
        rows: list[dict[str, Any]] = []
        latest_dt: str | None = None
        for sym in symbols:
            brows = conn.execute(
                """
                SELECT symbol, trade_date, close, preclose, pct_chg, volume, amount
                FROM bars_daily_raw
                WHERE symbol = ?
                ORDER BY trade_date DESC
                LIMIT 2
                """,
                (str(sym).strip(),),
            ).fetchall()
            if not brows:
                continue
            r0 = brows[0]
            close_px = _safe_float(r0["close"])
            pct_chg = _safe_float(r0["pct_chg"])
            if pct_chg is None and len(brows) >= 2:
                prev_c = _safe_float(brows[1]["close"])
                if close_px is not None and prev_c and prev_c > 0:
                    pct_chg = round((close_px / prev_c - 1.0) * 100.0, 2)
            td = str(r0["trade_date"] or "")
            if td and (latest_dt is None or td > latest_dt):
                latest_dt = td
            rows.append(
                {
                    "symbol": str(r0["symbol"]),
                    "price": close_px,
                    "change_pct": pct_chg,
                    "pct_chg": pct_chg,
                    "volume": _safe_float(r0["volume"]),
                    "turnover": _safe_float(r0["amount"]),
                    "as_of": td,
                    "stale": True,
                    "source": "local_lake_snapshot",
                }
            )
        if not rows:
            return None
        return {
            "rows": rows,
            "as_of": latest_dt,
            "source": "local_lake_snapshot",
            "degraded_notice": "本机 DataHub 不可达，已回退本地研究湖最新落盘快照（非实时）",
        }
    finally:
        conn.close()


def load_lake_index_quotes_fallback(
    symbols: Sequence[str],
    *,
    db_path: Path = DB_PATH,
) -> dict[str, Any] | None:
    """Read latest local PIT SQLite index/benchmark bars snapshot when DataHub is unavailable."""
    return load_lake_stock_quotes_fallback(symbols, db_path=db_path)


def load_lake_calendar_fallback(
    *,
    start_date: str | None = None,
    end_date: str | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any] | None:
    """Read latest local PIT SQLite ``economic_calendar_pit`` snapshot when DataHub is unavailable."""
    conn = _connect_readonly_lake(db_path)
    if conn is None:
        return None
    try:
        if not _table_exists(conn, "economic_calendar_pit"):
            return None
        clauses = ["1=1"]
        params: list[Any] = []
        if start_date:
            clauses.append("business_date >= ?")
            params.append(str(start_date)[:10])
        if end_date:
            clauses.append("business_date <= ?")
            params.append(str(end_date)[:10])
        qrows = conn.execute(
            f"""
            SELECT event_id, country, indicator, business_date, importance,
                   actual_val, consensus_val, previous_val, source
            FROM economic_calendar_pit
            WHERE {' AND '.join(clauses)}
            ORDER BY business_date ASC
            LIMIT 100
            """,
            params,
        ).fetchall()
        if not qrows:
            return None
        rows = [
            {
                "id": str(r["event_id"]),
                "country": str(r["country"]),
                "title": str(r["indicator"]),
                "date": str(r["business_date"]),
                "importance": str(r["importance"] or ""),
                "actual": _safe_float(r["actual_val"]),
                "consensus": _safe_float(r["consensus_val"]),
                "previous": _safe_float(r["previous_val"]),
                "source": str(r["source"] or "local_lake_snapshot"),
            }
            for r in qrows
        ]
        return {
            "rows": rows,
            "as_of": rows[-1]["date"],
            "source": "local_lake_snapshot",
            "degraded_notice": "本机 DataHub 不可达，已回退本地研究湖财经日历快照（非实时）",
        }
    finally:
        conn.close()


__all__ = [
    "DEFAULT_DATAHUB_HTTP_URL",
    "DEFAULT_HARNESS_URL",
    "DEFAULT_MAX_CONCURRENCY",
    "DEFAULT_SECRET_PATH",
    "DEFAULT_TOOL_TIMEOUT_SECONDS",
    "DataHubClientConfig",
    "DataHubToolClient",
    "load_datahub_client_config",
    "load_lake_calendar_fallback",
    "load_lake_index_quotes_fallback",
    "load_lake_stock_quotes_fallback",
]
