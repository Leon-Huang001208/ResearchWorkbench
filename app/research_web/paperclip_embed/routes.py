"""FastAPI router for same-origin Paperclip reverse proxy, WS relay, and health control.

Security contract:
- SSRF guard: Upstream is pinned to `http://127.0.0.1:8090` by default and may only be overridden
  via `RWB_PAPERCLIP_UPSTREAM_URL` when the parsed hostname is strictly `127.0.0.1` or `localhost`
  (never touching forbidden ports `8443` or `8097` or any non-loopback host).
- Fail-closed auth: Reuses `rsi_agent_hud.routes._resolve_store_and_owner` semantics across all
  HTTP `/paperclip-app/*`, WebSocket `/paperclip-app/*`, and `/api/research/paperclip/*` routes.
  Unauthenticated HTTP requests return `403`; unauthenticated or cross-origin WebSocket upgrades
  close with code `4403`.
- CSRF protection: `POST /api/research/paperclip/ensure-running` enforces
  `X-Research-User-Action: ?1`.
- Cache policy: `Cache-Control: private, no-store` by default; `private, max-age=300` only for
  successful static `/paperclip-app/assets/*` and `/paperclip-app/fonts/*` responses.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sys
from collections.abc import AsyncIterator
from contextlib import suppress
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx
import websockets
from fastapi import APIRouter, Header, Request, Response, WebSocket
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.requests import HTTPConnection
from websockets.exceptions import WebSocketException
from websockets.typing import Origin, Subprotocol

from ..report_workflows.draft_handoff import resolve_request_principal
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from .theme_bridge import MOUNT_PREFIX, rewrite_paperclip_css, rewrite_paperclip_html

log = logging.getLogger(__name__)

router = APIRouter(tags=["paperclip-embed"])

DEFAULT_PAPERCLIP_UPSTREAM_URL = "http://127.0.0.1:8090"
UPSTREAM_URL_ENV = "RWB_PAPERCLIP_UPSTREAM_URL"

_ALLOWED_SCHEMES = frozenset({"http", "https"})
_ALLOWED_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost"})
_FORBIDDEN_PORTS = frozenset({8443, 8097})

_HOP_BY_HOP_REQUEST_HEADERS = frozenset(
    {
        "host",
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "content-length",
        "accept-encoding",
        "cookie",
        "origin",
        "referer",
        "x-forwarded-for",
        "x-forwarded-host",
        "x-forwarded-proto",
        "forwarded",
    }
)

_HOP_BY_HOP_RESPONSE_HEADERS = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "te",
        "trailers",
        "transfer-encoding",
        "upgrade",
        "content-encoding",
        "content-length",
        "x-frame-options",
        "x-powered-by",
        "content-security-policy",
        "cache-control",
    }
)

_DEFAULT_EMBED_CSP = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline'; "
    "worker-src 'self' blob:; "
    "style-src 'self' 'unsafe-inline'; "
    "font-src 'self' data:; "
    "img-src 'self' data: blob:; "
    "connect-src 'self' ws: wss:; "
    "frame-src 'self'; "
    "object-src 'none'; "
    "frame-ancestors 'self'"
)

_FRAME_ANCESTORS_RE = re.compile(r"frame-ancestors\s+[^;]*", re.IGNORECASE)
_WORKER_SRC_RE = re.compile(r"worker-src\s+[^;]*", re.IGNORECASE)
_REPO_ROOT = Path(__file__).resolve().parents[3]


def resolve_upstream_url(raw_url: str | None = None) -> str:
    """Resolve and strictly validate the loopback-only Paperclip upstream URL."""
    candidate = (
        raw_url
        if raw_url is not None
        else os.environ.get(UPSTREAM_URL_ENV, DEFAULT_PAPERCLIP_UPSTREAM_URL)
    )
    cleaned = candidate.strip()
    if not cleaned:
        cleaned = DEFAULT_PAPERCLIP_UPSTREAM_URL

    parsed = urlsplit(cleaned)
    scheme = (parsed.scheme or "").lower()
    host = (parsed.hostname or "").lower()
    try:
        port = parsed.port
    except ValueError as exc:
        log.warning("paperclip_upstream_invalid_port raw=%s", cleaned)
        raise StoreError(
            "Paperclip 上游地址端口无效",
            "paperclip_upstream_forbidden",
            403,
        ) from exc

    if (
        scheme not in _ALLOWED_SCHEMES
        or host not in _ALLOWED_LOOPBACK_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
        or (parsed.path and parsed.path not in {"", "/"})
        or (port is not None and port in _FORBIDDEN_PORTS)
    ):
        log.warning(
            "paperclip_upstream_rejected scheme=%s host=%s port=%s",
            scheme,
            host,
            port,
        )
        raise StoreError(
            "Paperclip 上游地址仅允许本机回环 127.0.0.1 或 localhost（禁止 8443/8097）",
            "paperclip_upstream_forbidden",
            403,
        )

    netloc = f"{host}:{port}" if port is not None else host
    return f"{scheme}://{netloc}"


def _build_upstream_target_url(base_url: str, path: str, query: str) -> str:
    """Join a request subpath onto a validated loopback base URL without SSRF escape."""
    clean_path = (path or "").lstrip("/")
    if clean_path.startswith("//") or "://" in clean_path.split("/", 1)[0]:
        raise StoreError("非法的 Paperclip 代理路径", "paperclip_path_invalid", 400)

    target = f"{base_url}/{clean_path}" if clean_path else f"{base_url}/"
    if query:
        target = f"{target}?{query}"

    base_parsed = urlsplit(base_url)
    target_parsed = urlsplit(target)
    if (
        target_parsed.scheme != base_parsed.scheme
        or (target_parsed.hostname or "").lower() != (base_parsed.hostname or "").lower()
        or target_parsed.port != base_parsed.port
    ):
        raise StoreError("代理目标偏离允许的回环上游", "paperclip_upstream_forbidden", 403)
    return target


def _to_ws_url(http_url: str) -> str:
    if http_url.startswith("https://"):
        return "wss://" + http_url[len("https://") :]
    if http_url.startswith("http://"):
        return "ws://" + http_url[len("http://") :]
    raise StoreError("不支持的 WebSocket 上游协议", "paperclip_upstream_forbidden", 403)


def _resolve_store_and_owner(
    conn: HTTPConnection, response: Response | None = None
) -> tuple[Any, str]:
    """Fail-closed owner & store resolution matching `rsi_agent_hud.routes`."""
    if response is not None:
        response.headers["Cache-Control"] = "private, no-store"
    try:
        principal = resolve_request_principal(conn)  # type: ignore[arg-type]
    except WorkflowError as exc:
        raise StoreError("无法核实当前账号", "paperclip_identity_required", 403) from exc

    owner = principal.principal_id.strip()
    if (
        not owner
        or owner == "__unidentified_tenant__"
        or (owner == "local_primary" and principal.auth_source != "local_resident")
        or (principal.auth_source == "tenant_gateway" and principal.is_primary is not True)
    ):
        log.warning("paperclip_identity_required auth_source=%s", principal.auth_source)
        raise StoreError("无法核实当前账号", "paperclip_identity_required", 403)

    research_state = getattr(conn.app.state, "research", None)
    store = getattr(research_state, "store", None)
    if store is None:
        log.error("paperclip_store_unavailable owner=%s", owner)
        raise StoreError("研究存储不可用", "paperclip_store_unavailable", 500)

    return store, owner


def _require_user_action(x_research_user_action: str | None) -> None:
    """Enforce explicit user action CSRF header `X-Research-User-Action: ?1`."""
    if (x_research_user_action or "").strip() != "?1":
        log.warning("paperclip_explicit_user_action_missing")
        raise StoreError("需要明确用户操作", "explicit_user_action_required", 403)


def _check_ws_same_origin(websocket: WebSocket) -> bool:
    """Verify same-origin constraints for WebSocket upgrade requests."""
    if (websocket.headers.get("sec-fetch-site") or "").strip().lower() == "cross-site":
        return False

    origin = (websocket.headers.get("origin") or "").strip()
    if not origin:
        return True

    parsed_origin = urlsplit(origin)
    if parsed_origin.scheme.lower() not in {"http", "https"} or not parsed_origin.netloc:
        return False

    allowed_origins: set[str] = set()
    host = (websocket.headers.get("host") or "").strip()
    if host:
        ws_scheme = "https" if websocket.url.scheme == "wss" else "http"
        allowed_origins.add(f"{ws_scheme}://{host}".lower())
        # Allow Tailscale Serve HTTPS termination proxying to loopback HTTP uvicorn.
        allowed_origins.add(f"https://{host}".lower())

    private_origin = (os.environ.get("RESEARCH_WEB_PRIVATE_ORIGIN") or "").strip()
    if private_origin:
        allowed_origins.add(private_origin.rstrip("/").lower())

    normalized_origin = f"{parsed_origin.scheme.lower()}://{parsed_origin.netloc.lower()}"
    return normalized_origin in allowed_origins


def rewrite_csp_header(upstream_csp: str | None) -> str:
    """Ensure proxied CSP allows same-origin iframe embedding and blob adapter UI-parser workers."""
    if not upstream_csp or not upstream_csp.strip():
        return _DEFAULT_EMBED_CSP
    if _FRAME_ANCESTORS_RE.search(upstream_csp):
        rewritten = _FRAME_ANCESTORS_RE.sub("frame-ancestors 'self'", upstream_csp)
    else:
        stripped = upstream_csp.strip().rstrip(";")
        rewritten = f"{stripped}; frame-ancestors 'self'"
    if _WORKER_SRC_RE.search(rewritten):
        rewritten = _WORKER_SRC_RE.sub("worker-src 'self' blob:", rewritten)
    else:
        rewritten = f"{rewritten.strip().rstrip(';')}; worker-src 'self' blob:"
    return rewritten


def rewrite_location_header(
    location: str,
    *,
    upstream_base: str,
    mount_prefix: str = MOUNT_PREFIX,
) -> str:
    """Rewrite upstream root-relative or upstream-origin Location headers under mount_prefix."""
    clean_prefix = mount_prefix.rstrip("/")
    raw = location.strip()
    if not raw:
        return raw

    if raw.startswith(f"{clean_prefix}/") or raw == clean_prefix:
        return raw

    if raw.startswith("/") and not raw.startswith("//"):
        return f"{clean_prefix}{raw}"

    base_parsed = urlsplit(upstream_base)
    loc_parsed = urlsplit(raw)
    if (
        loc_parsed.scheme.lower() == base_parsed.scheme.lower()
        and (loc_parsed.hostname or "").lower() == (base_parsed.hostname or "").lower()
        and loc_parsed.port == base_parsed.port
    ):
        suffix = loc_parsed.path or "/"
        if not suffix.startswith("/"):
            suffix = f"/{suffix}"
        if loc_parsed.query:
            suffix = f"{suffix}?{loc_parsed.query}"
        if loc_parsed.fragment:
            suffix = f"{suffix}#{loc_parsed.fragment}"
        if suffix.startswith(f"{clean_prefix}/") or suffix == clean_prefix:
            return suffix
        return f"{clean_prefix}{suffix}"

    return raw


def _cache_control_for_path(path: str, status_code: int) -> str:
    clean_path = (path or "").lstrip("/")
    if status_code == 200 and clean_path.startswith(("assets/", "fonts/", "brands/")):
        return "private, max-age=300"
    return "private, no-store"


def _create_http_client(*, timeout: httpx.Timeout | float | None = None) -> httpx.AsyncClient:
    effective_timeout = (
        timeout
        if timeout is not None
        else httpx.Timeout(connect=5.0, read=60.0, write=30.0, pool=5.0)
    )
    return httpx.AsyncClient(
        follow_redirects=False,
        trust_env=False,
        timeout=effective_timeout,
    )


def _select_primary_company(companies: Any) -> dict[str, Any] | None:
    if isinstance(companies, dict):
        for key in ("companies", "items", "data"):
            nested = companies.get(key)
            if isinstance(nested, list):
                companies = nested
                break
    if not isinstance(companies, list) or not companies:
        return None
    dict_items = [item for item in companies if isinstance(item, dict)]
    if not dict_items:
        return None
    for item in dict_items:
        prefix = str(item.get("issuePrefix") or item.get("prefix") or "").strip().upper()
        if prefix == "RWB":
            return item
    return dict_items[0]


async def _probe_paperclip_status(upstream_url: str) -> dict[str, Any]:
    """Probe Paperclip `/api/health` + `/api/companies` gracefully without raising 500."""
    base_payload: dict[str, Any] = {
        "ok": False,
        "running": False,
        "upstream_url": upstream_url,
        "version": None,
        "deployment_mode": None,
        "company_prefix": None,
        "company_id": None,
        "company_name": None,
        "agents_count": 0,
        "detail": "",
    }
    try:
        async with _create_http_client(
            timeout=httpx.Timeout(connect=2.5, read=5.0, write=5.0, pool=2.5)
        ) as client:
            health_resp = await client.get(
                f"{upstream_url}/api/health",
                headers={"Accept": "application/json"},
            )
            if health_resp.status_code != 200:
                base_payload["detail"] = f"Paperclip 健康检查返回 HTTP {health_resp.status_code}"
                return base_payload
            health_data = health_resp.json() if health_resp.content else {}
            if not isinstance(health_data, dict):
                health_data = {}

            companies_data: Any = []
            try:
                comp_resp = await client.get(
                    f"{upstream_url}/api/companies",
                    headers={"Accept": "application/json"},
                )
                if comp_resp.status_code == 200 and comp_resp.content:
                    companies_data = comp_resp.json()
            except (httpx.HTTPError, ValueError) as exc:
                log.warning("paperclip_status_companies_failed err=%s", exc)

            company = _select_primary_company(companies_data)
            company_id = str(company.get("id") or "") if company else None
            company_name = str(company.get("name") or "") if company else None
            company_prefix = (
                str(company.get("issuePrefix") or company.get("prefix") or "").strip() or None
                if company
                else None
            )

            agents_count = 0
            if company is not None:
                raw_count = company.get("agentsCount")
                if raw_count is None:
                    raw_count = company.get("agents_count")
                if isinstance(raw_count, int):
                    agents_count = raw_count
                elif company_id:
                    try:
                        agents_resp = await client.get(
                            f"{upstream_url}/api/companies/{company_id}/agents",
                            headers={"Accept": "application/json"},
                        )
                        if agents_resp.status_code == 200 and agents_resp.content:
                            agents_payload = agents_resp.json()
                            if isinstance(agents_payload, list):
                                agents_count = len(agents_payload)
                            elif isinstance(agents_payload, dict):
                                for key in ("agents", "items", "data"):
                                    if isinstance(agents_payload.get(key), list):
                                        agents_count = len(agents_payload[key])
                                        break
                    except (httpx.HTTPError, ValueError) as exc:
                        log.warning("paperclip_status_agents_failed err=%s", exc)

            return {
                "ok": True,
                "running": True,
                "upstream_url": upstream_url,
                "version": health_data.get("version") or health_data.get("serverVersion"),
                "deployment_mode": health_data.get("deploymentMode"),
                "company_prefix": company_prefix,
                "company_id": company_id or None,
                "company_name": company_name or None,
                "agents_count": agents_count,
                "detail": str(health_data.get("status") or "ok"),
            }
    except (httpx.HTTPError, OSError, ValueError) as exc:
        log.info("paperclip_status_unreachable upstream=%s err=%s", upstream_url, exc)
        base_payload["detail"] = f"Paperclip 上游服务未运行或不可达: {type(exc).__name__}"
        return base_payload


async def _run_helper_script(
    script_path: Path,
    args: list[str],
    *,
    timeout_sec: float = 60.0,
) -> dict[str, Any]:
    """Execute a local maintenance script safely and capture structured JSON output."""
    if not script_path.is_file():
        log.warning("paperclip_helper_script_missing path=%s", script_path)
        return {
            "ok": False,
            "returncode": -1,
            "error": f"脚本不存在: {script_path.name}",
        }
    proc = await asyncio.create_subprocess_exec(
        sys.executable,
        str(script_path),
        *args,
        cwd=str(_REPO_ROOT),
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout_bytes, stderr_bytes = await asyncio.wait_for(
            proc.communicate(),
            timeout=timeout_sec,
        )
    except TimeoutError:
        with suppress(ProcessLookupError):
            proc.kill()
        with suppress(Exception):
            await proc.communicate()
        log.warning("paperclip_helper_script_timeout path=%s", script_path.name)
        return {
            "ok": False,
            "returncode": -1,
            "error": f"执行超时 ({timeout_sec:.0f}s): {script_path.name}",
        }

    stdout_text = stdout_bytes.decode("utf-8", errors="replace").strip()
    stderr_text = stderr_bytes.decode("utf-8", errors="replace").strip()
    parsed_stdout: Any = None
    if stdout_text:
        try:
            parsed_stdout = json.loads(stdout_text)
        except ValueError:
            parsed_stdout = stdout_text[-1000:]

    return {
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "output": parsed_stdout,
        "stderr": stderr_text[-500:] if stderr_text else "",
    }


def _build_forwarded_request_headers(
    request: Request,
    *,
    upstream_base: str,
) -> dict[str, str]:
    forwarded: dict[str, str] = {}
    for key, value in request.headers.items():
        if key.lower() in _HOP_BY_HOP_REQUEST_HEADERS:
            continue
        forwarded[key] = value
    forwarded["Accept-Encoding"] = "identity"
    forwarded["Origin"] = upstream_base
    return forwarded


def _build_proxy_response_headers(
    upstream_headers: httpx.Headers,
    *,
    upstream_base: str,
    path: str,
    status_code: int,
) -> dict[str, str]:
    headers: dict[str, str] = {}
    for key, value in upstream_headers.items():
        lower = key.lower()
        if lower in _HOP_BY_HOP_RESPONSE_HEADERS:
            continue
        if lower == "location":
            headers["Location"] = rewrite_location_header(
                value,
                upstream_base=upstream_base,
                mount_prefix=MOUNT_PREFIX,
            )
            continue
        headers[key] = value

    headers["Content-Security-Policy"] = rewrite_csp_header(
        upstream_headers.get("content-security-policy")
    )
    headers["Cache-Control"] = _cache_control_for_path(path, status_code)
    return headers


@router.get("/api/research/paperclip/status")
async def get_paperclip_status(request: Request, response: Response) -> dict[str, Any]:
    """Return live Paperclip health, deployment mode, company prefix, and agent count."""
    _resolve_store_and_owner(request, response)
    upstream_url = resolve_upstream_url()
    return await _probe_paperclip_status(upstream_url)


@router.post("/api/research/paperclip/ensure-running")
async def ensure_paperclip_running(
    request: Request,
    response: Response,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Start local Paperclip service and seed the institute company (CSRF protected)."""
    _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    upstream_url = resolve_upstream_url()

    scripts_dir = _REPO_ROOT / "scripts"
    start_res = await _run_helper_script(
        scripts_dir / "paperclip_service.py",
        ["start", "--json"],
    )
    seed_res = await _run_helper_script(
        scripts_dir / "paperclip_institute_seed.py",
        ["--json"],
    )

    status_payload = await _probe_paperclip_status(upstream_url)
    status_payload["actions"] = {
        "start": start_res,
        "seed": seed_res,
    }
    return status_payload


async def _proxy_http_request(request: Request, path: str) -> Response:
    _resolve_store_and_owner(request, response=None)
    upstream_base = resolve_upstream_url()
    target_url = _build_upstream_target_url(upstream_base, path, request.url.query)
    forwarded_headers = _build_forwarded_request_headers(
        request,
        upstream_base=upstream_base,
    )
    body = await request.body()

    client = _create_http_client()
    try:
        upstream_req = client.build_request(
            method=request.method,
            url=target_url,
            headers=forwarded_headers,
            content=body if body else None,
        )
        upstream_resp = await client.send(upstream_req, stream=True)
    except (httpx.HTTPError, OSError) as exc:
        await client.aclose()
        log.warning(
            "paperclip_proxy_upstream_error method=%s path=%s err=%s",
            request.method,
            path,
            exc,
        )
        return JSONResponse(
            status_code=502,
            content={
                "code": "paperclip_upstream_unavailable",
                "detail": f"Paperclip 上游服务不可达: {type(exc).__name__}",
            },
            headers={"Cache-Control": "private, no-store"},
        )

    content_type = upstream_resp.headers.get("content-type", "")
    resp_headers = _build_proxy_response_headers(
        upstream_resp.headers,
        upstream_base=upstream_base,
        path=path,
        status_code=upstream_resp.status_code,
    )

    if "text/event-stream" in content_type.lower():
        resp_headers["X-Accel-Buffering"] = "no"

        async def _sse_stream() -> AsyncIterator[bytes]:
            try:
                async for chunk in upstream_resp.aiter_bytes():
                    yield chunk
            except (httpx.HTTPError, OSError) as exc:
                log.warning("paperclip_proxy_sse_broken path=%s err=%s", path, exc)
            finally:
                with suppress(Exception):
                    await upstream_resp.aclose()
                with suppress(Exception):
                    await client.aclose()

        return StreamingResponse(
            _sse_stream(),
            status_code=upstream_resp.status_code,
            headers=resp_headers,
            media_type="text/event-stream",
        )

    try:
        raw_bytes = await upstream_resp.aread()
    except (httpx.HTTPError, OSError) as exc:
        log.warning("paperclip_proxy_read_failed path=%s err=%s", path, exc)
        return JSONResponse(
            status_code=502,
            content={
                "code": "paperclip_upstream_read_failed",
                "detail": f"读取 Paperclip 响应失败: {type(exc).__name__}",
            },
            headers={"Cache-Control": "private, no-store"},
        )
    finally:
        with suppress(Exception):
            await upstream_resp.aclose()
        with suppress(Exception):
            await client.aclose()

    if "text/html" in content_type.lower():
        encoding = upstream_resp.encoding or "utf-8"
        decoded_html = raw_bytes.decode(encoding, errors="replace")
        rewritten_html = rewrite_paperclip_html(decoded_html, mount_prefix=MOUNT_PREFIX)
        return Response(
            content=rewritten_html.encode("utf-8"),
            status_code=upstream_resp.status_code,
            headers=resp_headers,
            media_type="text/html; charset=utf-8",
        )

    if "text/css" in content_type.lower():
        encoding = upstream_resp.encoding or "utf-8"
        decoded_css = raw_bytes.decode(encoding, errors="replace")
        rewritten_css = rewrite_paperclip_css(decoded_css, mount_prefix=MOUNT_PREFIX)
        return Response(
            content=rewritten_css.encode("utf-8"),
            status_code=upstream_resp.status_code,
            headers=resp_headers,
            media_type="text/css; charset=utf-8",
        )

    return Response(
        content=raw_bytes,
        status_code=upstream_resp.status_code,
        headers=resp_headers,
    )


@router.get("/paperclip-app")
@router.post("/paperclip-app")
@router.put("/paperclip-app")
@router.patch("/paperclip-app")
@router.delete("/paperclip-app")
@router.options("/paperclip-app", include_in_schema=False)
@router.head("/paperclip-app")
async def proxy_paperclip_root(request: Request) -> Response:
    """Proxy root `/paperclip-app` requests to Paperclip upstream."""
    return await _proxy_http_request(request, "")


@router.get("/paperclip-app/{path:path}")
@router.post("/paperclip-app/{path:path}")
@router.put("/paperclip-app/{path:path}")
@router.patch("/paperclip-app/{path:path}")
@router.delete("/paperclip-app/{path:path}")
@router.options("/paperclip-app/{path:path}", include_in_schema=False)
@router.head("/paperclip-app/{path:path}")
async def proxy_paperclip_subpath(request: Request, path: str) -> Response:
    """Proxy `/paperclip-app/{path}` HTTP requests to Paperclip upstream."""
    return await _proxy_http_request(request, path)


async def proxy_paperclip_websocket(websocket: WebSocket, path: str) -> None:
    """Bidirectional WebSocket relay for Paperclip real-time event streams."""
    if not _check_ws_same_origin(websocket):
        log.warning("paperclip_ws_origin_denied path=%s", path)
        await websocket.close(code=4403)
        return

    try:
        _resolve_store_and_owner(websocket, response=None)
        upstream_base = resolve_upstream_url()
        upstream_http = _build_upstream_target_url(
            upstream_base,
            path,
            websocket.url.query,
        )
        upstream_ws_url = _to_ws_url(upstream_http)
    except StoreError as exc:
        log.warning("paperclip_ws_auth_or_upstream_denied path=%s code=%s", path, exc.code)
        await websocket.close(code=4403)
        return

    raw_proto_header = websocket.headers.get("sec-websocket-protocol") or ""
    requested_subprotocols: list[Subprotocol] = [
        Subprotocol(item.strip()) for item in raw_proto_header.split(",") if item.strip()
    ]

    try:
        upstream_ws = await websockets.connect(
            upstream_ws_url,
            origin=Origin(upstream_base),
            subprotocols=requested_subprotocols or None,
            proxy=None,
            open_timeout=10,
            ping_interval=20,
            ping_timeout=20,
        )
    except (WebSocketException, OSError, TimeoutError) as exc:
        log.warning("paperclip_ws_upstream_connect_failed path=%s err=%s", path, exc)
        await websocket.close(code=1011)
        return

    negotiated = upstream_ws.subprotocol
    await websocket.accept(subprotocol=str(negotiated) if negotiated else None)

    async def _client_to_upstream() -> None:
        while True:
            message = await websocket.receive()
            msg_type = message.get("type")
            if msg_type == "websocket.disconnect":
                break
            text_data = message.get("text")
            if text_data is not None:
                await upstream_ws.send(text_data)
                continue
            bytes_data = message.get("bytes")
            if bytes_data is not None:
                await upstream_ws.send(bytes_data)

    async def _upstream_to_client() -> None:
        async for payload in upstream_ws:
            if isinstance(payload, bytes):
                await websocket.send_bytes(payload)
            else:
                await websocket.send_text(payload)

    tasks = [
        asyncio.create_task(_client_to_upstream()),
        asyncio.create_task(_upstream_to_client()),
    ]
    try:
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        for task in pending:
            with suppress(asyncio.CancelledError, Exception):
                await task
        for task in done:
            with suppress(asyncio.CancelledError, WebSocketException, OSError, RuntimeError):
                task.result()
    finally:
        with suppress(Exception):
            await upstream_ws.close()
        with suppress(Exception):
            await websocket.close()


router.add_api_websocket_route("/paperclip-app/{path:path}", proxy_paperclip_websocket)
