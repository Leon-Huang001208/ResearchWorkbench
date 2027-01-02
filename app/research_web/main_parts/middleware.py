"""HTTP middleware stack, service-only route policy, and SSE ring buffer."""

from __future__ import annotations

import os
import re
import time
from collections import deque
from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from core.observability import get_logger
from research_workbench_entrypoint.resident.admission import MaintenanceBusy, admission

from ..architecture_topology import (
    record_http_flow_event,
    should_observe_flow_path,
    should_publish_flow_event,
)
from ..client import RuntimeFailure
from ..datahub.external_sources import dev_local_request
from ..documentation import DOCUMENT_NAMES
from ..fingpt_harness.mcp_bridge import set_observed_local_origin
from ..runtime_telemetry import (
    ETAG_ENABLED_PATHS,
    REQUEST_ID_HEADER,
    RuntimeTelemetry,
    bind_request_id,
    bind_request_logger,
    compute_json_etag,
    etag_matches,
    reset_request_id,
    resolve_request_id,
)
from ..tenant_policy import check_request as check_tenant_request
from ..tenant_policy import enabled as tenant_mode_enabled

log = get_logger(__name__)

_CONDITIONAL_ETAG_PATHS: frozenset[str] = ETAG_ENABLED_PATHS | frozenset(
    {
        "/api/research/capabilities",
        "/api/research/data/local-store/status",
    }
)


class _SessionEventRingBuffer:
    """Bounded per-session SSE frame ring buffer supporting ``Last-Event-ID`` replay."""

    def __init__(self, *, max_events_per_session: int = 64, max_sessions: int = 256) -> None:
        self._max_events = max(1, int(max_events_per_session))
        self._max_sessions = max(1, int(max_sessions))
        self._buffers: dict[str, deque[tuple[int, str, str]]] = {}
        self._next_ids: dict[str, int] = {}

    def record(self, sid: str, event: str, payload: str) -> int:
        buf = self._buffers.get(sid)
        if buf is None:
            if len(self._buffers) >= self._max_sessions:
                oldest = next(iter(self._buffers))
                self._buffers.pop(oldest, None)
                self._next_ids.pop(oldest, None)
            buf = deque(maxlen=self._max_events)
            self._buffers[sid] = buf
            self._next_ids[sid] = 0
        elif buf and buf[-1][1] == event and buf[-1][2] == payload:
            return buf[-1][0]
        seq = self._next_ids[sid] + 1
        self._next_ids[sid] = seq
        buf.append((seq, event, payload))
        return seq

    def replay_since(self, sid: str, last_event_id: str | None) -> list[tuple[int, str, str]]:
        if not last_event_id:
            return []
        raw = str(last_event_id).strip()
        if not raw.isdigit():
            return []
        cursor = int(raw)
        buf = self._buffers.get(sid)
        if not buf:
            return []
        return [(seq, event, payload) for seq, event, payload in buf if seq > cursor]

    def latest_for_cursor(self, sid: str, last_event_id: str | None) -> str | None:
        if not last_event_id:
            return None
        raw = str(last_event_id).strip()
        if not raw.isdigit():
            return None
        cursor = int(raw)
        buf = self._buffers.get(sid)
        if not buf:
            return None
        for seq, event, payload in reversed(buf):
            if seq == cursor and event == "snapshot":
                return payload
        return None


_SERVICE_ONLY_READ = frozenset(
    {
        "runtime",
        "runtime/telemetry",
        "workspaces",
        "sessions",
        "knowledge",
        "knowledge/bases",
        "knowledge/sync",
        "capabilities",
        "tools",
        "workflows",
        "data/catalog",
        "data/reliability",
        "data/tools",
        "market",
    }
)
_SERVICE_ONLY_READ_PATTERN = re.compile(
    r"(?:documentation|capabilities|data/(?:capabilities|sources|tools))/[^/]+"
    r"|data/system/[^/]+/datasets/[^/]+/files/[^/]+"
    r"|data/system/[^/]+/[^/]+/export"
    r"|knowledge/evidence/[a-f0-9]{64}(?:/original/[a-f0-9]{64})?"
    r"|sessions/[a-f0-9-]{36}(?:/files(?:/[a-f0-9]{24}/(?:download|preview))?"
    r"|/datasets(?:/[^/]+(?:/rows|/files/[^/]+)?)?)?"
    r"|data/queries/[a-f0-9-]{36}"
)
_SERVICE_ONLY_KNOWLEDGE_POST = frozenset(
    {
        "knowledge/binding",
        "knowledge/login",
        "knowledge/scopes",
        "knowledge/search",
        "knowledge/read",
        "knowledge/freeze",
        "knowledge/sync/config",
        "knowledge/sync/scan",
    }
)


def _service_only_route_allowed(method: str, path: str) -> bool:
    # Some existing GET routes reconcile native workflows. Allow only audited reads.
    prefix = "/api/research/"
    if not path.startswith(prefix):
        return True
    route = path[len(prefix) :]
    if route.startswith("data/local-store"):
        return False
    if method in {"GET", "HEAD"}:
        return route in _SERVICE_ONLY_READ or bool(_SERVICE_ONLY_READ_PATTERN.fullmatch(route))
    return method == "POST" and (
        route in _SERVICE_ONLY_KNOWLEDGE_POST
        or route in {"data/contexts", "data/queries"}
        or bool(re.fullmatch(r"data/queries/[a-f0-9-]{36}/cancel", route))
    )


def install_middlewares(
    app: FastAPI,
    *,
    private_origin: str,
    private_host: str | None,
    service_only: bool,
    telemetry: RuntimeTelemetry,
) -> None:
    """Register all HTTP middlewares in exact Starlette LIFO order."""

    @app.middleware("http")
    async def architecture_flow_observer(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        path = request.url.path
        if not should_observe_flow_path(path):
            return await call_next(request)
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            try:
                if should_publish_flow_event(
                    method=request.method,
                    path=path,
                    status_code=status_code,
                ):
                    record_http_flow_event(
                        request.app,
                        method=request.method,
                        path=path,
                        status_code=status_code,
                        duration_ms=(time.perf_counter() - started) * 1000.0,
                    )
            except Exception as exc:  # noqa: BLE001 - observer must never impact requests
                log.debug("architecture_flow_observe_skipped", error_type=type(exc).__name__)

    @app.middleware("http")
    async def release_admission(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        service = getattr(request.app.state, "research", None)
        gate = getattr(service, "maintenance", None)
        if (
            gate is None
            or request.method in {"GET", "HEAD", "OPTIONS"}
            or request.url.path.startswith("/api/research/internal/")
        ):
            return await call_next(request)
        try:
            async with gate.admit():
                return await call_next(request)
        except RuntimeFailure as exc:
            return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=503)

    @app.middleware("http")
    async def conditional_etag(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        if (
            request.method not in {"GET", "HEAD"}
            or request.url.path not in _CONDITIONAL_ETAG_PATHS
            or response.status_code != 200
        ):
            return response
        content_type = response.headers.get("content-type", "").lower()
        if "application/json" not in content_type:
            return response
        body_iterator = getattr(response, "body_iterator", None)
        if body_iterator is None:
            return response
        chunks: list[bytes] = []
        async for chunk in body_iterator:
            chunks.append(bytes(chunk))
        body = b"".join(chunks)
        etag = compute_json_etag(body)
        preserved_headers = {
            k: v for k, v in response.headers.items() if k.lower() not in {"content-length", "etag"}
        }
        preserved_headers["ETag"] = etag
        if etag_matches(request.headers.get("if-none-match"), etag):
            not_modified_headers = {
                k: v
                for k, v in preserved_headers.items()
                if k.lower() not in {"content-type", "content-encoding"}
            }
            return Response(status_code=304, headers=not_modified_headers)
        return Response(
            content=body,
            status_code=response.status_code,
            headers=preserved_headers,
            media_type=response.media_type,
        )

    app.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["127.0.0.1", "localhost", "[::1]", "testserver"]
        + ([private_host] if private_host else []),
    )
    # Static ES modules and stylesheets are served uncompressed; gzip cuts them
    # to roughly a quarter. Starlette's middleware already skips text/event-stream,
    # so the realtime SSE stream is unaffected.
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    @app.middleware("http")
    async def local_boundary(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        tenant_denial = await check_tenant_request(request)
        if tenant_denial is not None:
            return tenant_denial
        plugin_control = request.url.path.startswith("/api/research/internal/plugin-runtime/")
        if tenant_mode_enabled() and not plugin_control:
            active = request.app.state.research
            if active.plugin_runtime_frozen:
                return JSONResponse({"error": {"code": "plugin_runtime_frozen"}}, status_code=409)
        if request.url.path.startswith(
            "/api/research/internal/data/"
        ) and not request.app.state.research.datahub.authenticate(
            request.headers.get("X-Research-Data-Key")
        ):
            return JSONResponse(
                {"error": {"code": "data_auth_denied", "message": "仅可信原生插件可发起资料查询"}},
                status_code=403,
            )
        # Loopback app, no CORS. Stop drive-by requests / opaque sandbox origins.
        origin = request.headers.get("origin")
        host = request.headers.get("host", "")
        remote_host = private_host and host.split(":", 1)[0].casefold() == private_host
        if remote_host and (
            host.casefold() not in {private_host, f"{private_host}:443"}
            or request.url.scheme != "https"
        ):
            log.warning("research_web_private_transport_denied")
            return JSONResponse({"error": {"code": "private_transport_denied"}}, status_code=400)
        own = private_origin if remote_host else f"{request.url.scheme}://{host}"
        if (
            not remote_host
            and request.url.hostname in {"127.0.0.1", "localhost"}
            and request.url.port
        ):
            set_observed_local_origin(f"http://127.0.0.1:{request.url.port}")
        # A user-activated top-level GET may load only the static app shell.
        # Fetch Metadata is browser-controlled; API/resource/iframe requests and
        # explicit foreign Origins never inherit this navigation exception.
        entry_navigation = (
            request.url.path == "/"
            and request.method == "GET"
            and request.headers.get("sec-fetch-mode") == "navigate"
            and request.headers.get("sec-fetch-dest") == "document"
            and request.headers.get("sec-fetch-user") == "?1"
            and origin in {None, own}
        )
        documentation_path = request.url.path in {
            f"/api/research/documentation/{name}" for name in DOCUMENT_NAMES
        }
        # An opaque-origin index can navigate only to these public, isolated documents.
        public_document_navigation = (
            documentation_path
            and request.method == "GET"
            and request.headers.get("sec-fetch-mode") == "navigate"
            and request.headers.get("sec-fetch-dest") == "document"
            and request.headers.get("sec-fetch-user") == "?1"
        )
        oauth_callback_navigation = (
            request.url.path == "/api/research/mcp/oauth/callback"
            and request.method == "GET"
            and request.headers.get("sec-fetch-mode") == "navigate"
            and request.headers.get("sec-fetch-dest") == "document"
        )
        office_addin_navigation = (
            request.url.path in {"/office-addin", "/office-addin/"}
            and request.method == "GET"
            and request.headers.get("sec-fetch-mode") == "navigate"
            and origin in {None, own}
        )
        if not (
            entry_navigation
            or public_document_navigation
            or oauth_callback_navigation
            or office_addin_navigation
        ) and ((origin and origin != own) or request.headers.get("sec-fetch-site") == "cross-site"):
            return JSONResponse(
                {"error": {"code": "origin_denied", "message": "跨站请求被拒绝"}}, status_code=403
            )

        async def dispatch() -> Response:
            if service_only and not _service_only_route_allowed(request.method, request.url.path):
                log.warning("embedded_research_route_denied", method=request.method)
                return JSONResponse(
                    {
                        "error": {
                            "code": "embedded_research_disabled",
                            "message": "请使用外部研究宿主",
                        }
                    },
                    status_code=403,
                )
            research_write = request.method not in {"GET", "HEAD", "OPTIONS"} and any(
                request.url.path == prefix or request.url.path.startswith(prefix + "/")
                for prefix in (
                    "/api/research/events",
                    "/api/research/event-studies",
                    "/api/research/analytics",
                    "/api/research/market-scores",
                    "/api/research/research-bots",
                    "/api/research/datahub/execution",
                    "/api/research/datahub/governance",
                    "/api/research/datahub/onboarding",
                    "/api/research/datahub/rsi",
                    "/api/research/platform-v3",
                )
            )
            if research_write and request.headers.get("X-Research-User-Action") != "?1":
                log.warning("event_research_explicit_action_missing")
                return JSONResponse(
                    {
                        "error": {
                            "code": "explicit_user_action_required",
                            "message": "需要明确用户操作",
                        }
                    },
                    status_code=403,
                )
            if research_write:
                length = request.headers.get("content-length", "")
                if request.headers.get("transfer-encoding") or not length.isdecimal():
                    return JSONResponse(
                        {
                            "error": {
                                "code": "event_request_length_required",
                                "message": "请求需要明确长度",
                            }
                        },
                        status_code=411,
                    )
                if int(length) > 64 * 1024:
                    log.warning("event_research_request_budget_exceeded")
                    return JSONResponse(
                        {
                            "error": {
                                "code": "event_request_too_large",
                                "message": "事件研究请求超出上限",
                            }
                        },
                        status_code=413,
                    )
            ticket = (
                tenant_mode_enabled()
                and not plugin_control
                and request.method not in {"GET", "HEAD"}
            )
            if ticket:
                active = request.app.state.research
                if active.plugin_runtime_frozen:
                    return JSONResponse(
                        {"error": {"code": "plugin_runtime_frozen"}}, status_code=409
                    )
                active.plugin_inflight += 1
            try:
                return await call_next(request)
            finally:
                if ticket:
                    active.plugin_inflight -= 1

        # The owner may run a private dev preview alongside the local UI. Never
        # attribute a proxied, MCP or tenant request to a loopback browser.
        direct_preview = (
            os.environ.get("RWB_DEV_PREVIEW") == "1"
            and not remote_host
            and not tenant_mode_enabled()
            and request.client is not None
            and request.client.host in {"127.0.0.1", "::1"}
            and request.url.hostname in {"127.0.0.1", "localhost", "::1"}
            and request.url.scheme == "http"
            and not any(
                k in request.headers
                for k in ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto")
            )
            and (
                request.url.path
                in {
                    "/api/research/data/catalog",
                    "/api/research/data/tools/query_external_dataset/execute",
                }
                or re.fullmatch(r"/api/research/sessions/[a-f0-9-]{36}/messages", request.url.path)
                is not None
            )
        )
        request_token = dev_local_request.set(bool(direct_preview))
        try:
            # Internal plugin callbacks remain authenticated above and must not
            # deadlock startup while the updater holds the exclusive fence.
            if request.method not in {"GET", "HEAD", "OPTIONS"} and not request.url.path.startswith(
                "/api/research/internal/"
            ):
                with admission():
                    response = await dispatch()
            else:
                response = await dispatch()
        except MaintenanceBusy:
            log.info("research_web_resident_maintenance")
            return JSONResponse(
                {"error": {"code": "deployment_busy", "message": "正在安全更新，请稍后重试"}},
                status_code=503,
                headers={"Retry-After": "5"},
            )
        finally:
            dev_local_request.reset(request_token)
        if (
            entry_navigation
            and request.headers.get("sec-fetch-site") == "cross-site"
            and response.status_code == 200
        ):
            log.info("research_web_entry_navigation_allowed")
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        documentation_response = documentation_path and response.status_code == 200
        # Vendored framework apps and managed Paperclip embed have route-scoped same-origin iframe policies.
        embed_response = request.url.path.startswith("/frameworks-embed/")
        paperclip_embed_response = (
            request.url.path == "/paperclip-app" or request.url.path.startswith("/paperclip-app/")
        )
        office_addin_response = request.url.path in {"/office-addin", "/office-addin/"}
        if embed_response:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; font-src 'self' data:; img-src 'self' data:; connect-src 'self'; frame-src 'self'; object-src 'none'; frame-ancestors 'self'"
            )
        elif paperclip_embed_response:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self' 'unsafe-inline'; worker-src 'self' blob:; style-src 'self' 'unsafe-inline'; font-src 'self' data:; img-src 'self' data: blob:; connect-src 'self' ws: wss:; frame-src 'self'; object-src 'none'; frame-ancestors 'self'"
            )
        elif office_addin_response:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self' https://appsforoffice.microsoft.com https://ajax.aspnetcdn.com; style-src 'self' 'unsafe-inline'; font-src 'self' data:; img-src 'self' data:; connect-src 'self' https://appsforoffice.microsoft.com; frame-src 'self'; object-src 'none'; frame-ancestors 'self' https://*.office.com https://*.office365.com https://*.officeapps.live.com"
            )
        elif "/preview" not in request.url.path and not documentation_response:
            response.headers["Content-Security-Policy"] = (
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; frame-src 'self'; object-src 'none'; frame-ancestors 'none'"
            )
        if (
            response.status_code == 200
            and request.url.path.startswith("/static/shell-dist/chunks/")
            and "immutable" in response.headers.get("Cache-Control", "")
        ):
            return response
        if (
            response.status_code == 200
            and paperclip_embed_response
            and request.url.path.startswith(
                ("/paperclip-app/assets/", "/paperclip-app/fonts/", "/paperclip-app/brands/")
            )
            and "max-age=" in response.headers.get("Cache-Control", "")
        ):
            return response
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.middleware("http")
    async def request_tracing_and_telemetry(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = resolve_request_id(request.headers.get(REQUEST_ID_HEADER))
        request.state.request_id = request_id
        token = bind_request_id(request_id)
        started = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            response.headers[REQUEST_ID_HEADER] = request_id
            return response
        except Exception:
            bind_request_logger(log, request_id).error(
                "research_http_unhandled_error",
                method=request.method,
                path=request.url.path,
            )
            raise
        finally:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            telemetry.record_route_latency(
                request.method,
                request.url.path,
                elapsed_ms,
                status_code,
            )
            reset_request_id(token)
