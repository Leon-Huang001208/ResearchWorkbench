"""Boundary security middleware and domain exception handlers for the multiuser gateway."""

from __future__ import annotations

import asyncio
from urllib.parse import urlsplit

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from ... import report_handoff_bridge
from ...mcp_facade.config import MACHINE_PATHS
from ...plugins import PluginError
from ...shared_reports import SharedReportsError
from ...shared_templates import SharedTemplatesError
from ...shared_watchlists import SharedWatchlistsError
from ..accounts import AccountError
from ..collaboration_policy import (
    REQUEST_ID_HEADER,
    OptimisticLockConflictError,
    resolve_request_id,
)
from ..data_bridge import DataBridgeError
from ..fingpt import MACHINE as FINGPT_MACHINE
from ..security import STATIC_ASSET_PREFIXES, classify_rate_limit_tier
from ..share_links import ShareLinkError
from ..sso_oauth import SsoOAuthError
from ..webhook_notify import WebhookSecurityError
from .context import GatewayContext, gateway_facade
from .idor_guard import IdorAccessError, optimistic_conflict_response
from .static_shell import IMMUTABLE_CHUNK_CACHE_CONTROL


def register_exception_handlers(app: FastAPI, ctx: GatewayContext) -> None:
    """Register safe, structured JSON error handlers for domain and unexpected errors."""
    gw = gateway_facade()

    @app.exception_handler(AccountError)
    async def account_error(request, exc):
        return gw.error(exc.code, exc.status, message=getattr(exc, "message", None))

    @app.exception_handler(DataBridgeError)
    async def data_bridge_error(request, exc):
        return gw.error(exc.code, exc.status)

    @app.exception_handler(PluginError)
    async def plugin_error(request, exc):
        return gw.error(exc.code, exc.status)

    @app.exception_handler(SharedTemplatesError)
    async def shared_templates_error(request, exc):
        return gw.error(exc.code, exc.status, message=getattr(exc, "message", None))

    @app.exception_handler(SharedWatchlistsError)
    async def shared_watchlists_error(request, exc):
        return gw.error(exc.code, exc.status, message=getattr(exc, "message", None))

    @app.exception_handler(SharedReportsError)
    async def shared_reports_error(request, exc):
        return gw.error(exc.code, exc.status, message=getattr(exc, "message", None))

    @app.exception_handler(ShareLinkError)
    async def share_link_error(request, exc):
        return gw.error(exc.code, exc.status, message=str(exc))

    @app.exception_handler(SsoOAuthError)
    async def sso_oauth_error(request, exc):
        return gw.error(exc.code, exc.status, message=str(exc))

    @app.exception_handler(WebhookSecurityError)
    async def webhook_security_error(request, exc):
        return gw.error(exc.code, exc.status, message=exc.message)

    @app.exception_handler(IdorAccessError)
    async def idor_access_error(request, exc):
        return JSONResponse(
            {"error": exc.to_payload()},
            status_code=exc.status,
            headers={"Cache-Control": "no-store"},
        )

    @app.exception_handler(OptimisticLockConflictError)
    async def optimistic_lock_conflict(request, exc):
        return optimistic_conflict_response(exc)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        return gw.error("invalid_request", 422)

    @app.exception_handler(Exception)
    async def unexpected_error(request, exc):
        gw.log.error("multiuser_request_failed", error_type=type(exc).__name__)
        return gw.error("server_request_failed", 503)


def register_boundary_middleware(app: FastAPI, ctx: GatewayContext) -> None:
    """Register the HTTP security boundary middleware on ``app``."""
    gw = gateway_facade()

    @app.middleware("http")
    async def boundary(request: Request, call_next):
        request_id = resolve_request_id(request.headers.get("x-request-id"))
        request.state.request_id = request_id
        response = await _boundary_dispatch(request, call_next)
        response.headers[REQUEST_ID_HEADER] = request_id
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault(
            "Referrer-Policy",
            "no-referrer" if request.url.path == "/auth" else "strict-origin-when-cross-origin",
        )
        return response

    async def _boundary_dispatch(request: Request, call_next):
        if ctx.deployment_fenced() and request.url.path != "/api/server/health":
            gw.log.info("multiuser_deployment_fenced")
            return gw.error("server_maintenance", 503)
        maintenance = getattr(ctx.pool, "maintenance_path", None)
        if (
            maintenance is not None
            and (maintenance.exists() or maintenance.is_symlink())
            and request.method not in {"GET", "HEAD"}
            and request.url.path not in {"/api/server/login", "/api/server/logout"}
        ):
            return gw.error("server_maintenance", 503)
        if request.headers.get("host", "").lower() != ctx.authority:
            return gw.error("server_host_denied", 403)
        client_ip = ctx.shield.resolve_client_ip(request)
        request.state.client_ip = client_ip
        supplied_origin = request.headers.get("origin")
        bearer_bridge_read = request.url.path in {
            "/api/server/data-bridge/status",
            "/api/server/data-bridge/client-bundle",
            "/api/server/data-bridge/manifest",
            "/api/server/data-bridge/script",
            "/api/server/data-bridge/cjpy.whl",
            "/api/server/data-bridge/install.sh",
            "/api/server/data-bridge/install.ps1",
        } and request.headers.get("authorization", "").lower().startswith("bearer ")
        internal_handoff = (
            request.method == "POST" and request.url.path == report_handoff_bridge.CHECK_PATH
        )
        machine = (
            internal_handoff
            or (ctx.facade is not None and request.url.path in MACHINE_PATHS)
            or (ctx.fingpt is not None and request.url.path in FINGPT_MACHINE)
            or request.url.path in gw.DATA_BRIDGE_MACHINE_PATHS
            or bearer_bridge_read
        )
        preflight = ctx.shield.check_request_preflight(request, client_ip, is_machine=machine)
        if not preflight.allowed:
            return ctx.shield_response(preflight)
        cross_site = request.headers.get("sec-fetch-site") == "cross-site"
        oauth_navigation = cross_site and gw._weknora_oauth_navigation(request, ctx.facade)
        fingpt_navigation = ctx.fingpt is not None and ctx.fingpt.navigation(request)
        document_navigation = cross_site and gw.documentation_navigation(request)
        home_entry = cross_site and gw.home_navigation(request)
        sso_callback_navigation = (
            cross_site
            and request.method == "GET"
            and supplied_origin is None
            and request.headers.get("sec-fetch-mode") == "navigate"
            and request.headers.get("sec-fetch-dest") == "document"
            and request.url.path.startswith("/api/server/sso/")
            and request.url.path.endswith("/callback")
        )
        share_link_navigation = (
            cross_site
            and request.method == "GET"
            and supplied_origin is None
            and request.headers.get("sec-fetch-mode") == "navigate"
            and request.headers.get("sec-fetch-dest") == "document"
            and (
                request.url.path == "/api/server/share-links/verify"
                or request.url.path.startswith("/api/server/share-links/public/")
            )
        )
        if (
            (supplied_origin is not None and supplied_origin != ctx.origin)
            or (
                cross_site
                and not oauth_navigation
                and not fingpt_navigation
                and not document_navigation
                and not home_entry
                and not sso_callback_navigation
                and not share_link_navigation
            )
            or (
                not machine
                and request.method not in {"GET", "HEAD"}
                and supplied_origin != ctx.origin
            )
        ):
            return gw.error("server_origin_denied", 403)
        raw_path = request.scope.get("raw_path", b"").split(b"?", 1)[0].lower()
        if any(value in raw_path for value in (b"%2f", b"%5c", b"%00", b"%2e", b"\\")):
            return gw.error("server_path_denied", 403)
        if request.url.path.startswith("/static/") and request.url.path.endswith(".html"):
            return gw.error("server_entry_required", 403)
        try:
            length = int(request.headers.get("content-length", "0"))
        except ValueError:
            return gw.error("invalid_request", 400)
        if length < 0 or length > gw.MAX_REQUEST_BYTES:
            return gw.error("request_too_large", 413)
        if home_entry:
            prefix = gw._forwarded_prefix(request)
            target_home = f"{prefix}/" if prefix else "/"
            gw.log.info("multiuser_home_navigation")
            return HTMLResponse(
                f'<!doctype html><title>返回 Research Web</title><script>location.replace("{target_home}")</script>',
                headers={
                    "Cache-Control": "no-store",
                    "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
                    "Referrer-Policy": "no-referrer",
                },
            )
        public = (
            request.url.path
            in {
                "/auth",
                "/robots.txt",
                "/api/server/login",
                "/api/server/logout",
                "/api/server/health",
                "/api/server/share-links/verify",
                "/api/server/sso/providers",
            }
            or request.url.path.startswith(
                (
                    "/static/",
                    "/server-static/",
                    "/api/server/share-links/public/",
                )
            )
            or (
                request.url.path.startswith("/api/server/sso/")
                and (
                    request.url.path.endswith("/authorize")
                    or request.url.path.endswith("/callback")
                )
            )
        )
        try:
            if machine:
                request.state.user = None
                if internal_handoff or request.url.path in gw.DATA_BRIDGE_MACHINE_PATHS:
                    response = await call_next(request)
                    response.headers["Cache-Control"] = "no-store"
                    response.headers["X-Accel-Buffering"] = "no"
                    return ctx.apply_extra_headers(response)
                # The AS explicitly uses browser login only for /authorize.
                # Resource server and token routes authenticate independently.
                return ctx.apply_extra_headers(await call_next(request))
            try:
                user = (
                    None
                    if oauth_navigation
                    else await asyncio.to_thread(
                        ctx.accounts.authenticate, gw._session_token(request)
                    )
                )
            except AccountError as exc:
                if public and exc.code == "account_expired":
                    user = None
                else:
                    raise
            request.state.user = user
            if request.url.path != "/api/server/login":
                rate_gate = ctx.shield.check_rate_limit(
                    request,
                    client_ip,
                    user.id if user is not None else None,
                    username=user.username if user is not None else None,
                )
                if not rate_gate.allowed:
                    return ctx.shield_response(rate_gate)
                if request.url.path not in {"/api/server/health", "/robots.txt"} and not any(
                    request.url.path.startswith(prefix) for prefix in STATIC_ASSET_PREFIXES
                ):
                    tier = classify_rate_limit_tier(request.url.path)
                    tiered_gate = ctx.shield.check_tiered_rate_limit(
                        client_ip,
                        user.id if user is not None else None,
                        tier,
                        path=request.url.path,
                        username=user.username if user is not None else None,
                    )
                    if not tiered_gate.allowed:
                        return ctx.shield_response(tiered_gate)
            if user is None and not public:
                if request.url.path in {"/", "/account"}:
                    return RedirectResponse(
                        gw._with_prefix(gw._forwarded_prefix(request), "/auth"), status_code=303
                    )
                return gw.error("login_required", 401)
            if user is not None and request.url.path != "/api/server/logout":
                session_cookie = gw._session_token(request)
                request_ua = request.headers.get("user-agent")

                def _touch_activity() -> None:
                    ctx.accounts.touch_last_active(user.id)
                    if session_cookie:
                        ctx.accounts.touch_session(session_cookie, user_agent=request_ua)

                await asyncio.to_thread(_touch_activity)
            news = gw.ai_path(request.url.path)
            news_admin = request.url.path in {
                "/api/research/ai-news/status",
                "/api/research/ai-news/control",
            }
            if news:
                if user is None:
                    return gw.error("login_required", 401)
                # Tailscale terminates HTTPS before this loopback HTTP gateway. RSS links
                # use the operator-validated origin scheme, never forwarded browser headers.
                request.scope["scheme"] = urlsplit(ctx.origin).scheme
                if "//" in request.url.path or "\\" in request.url.path:
                    return gw.error("server_path_denied", 403)
                if not gw.page_matches(request, user):
                    return gw.error("account_changed", 401)
                if news_admin:
                    if user.role != "admin":
                        gw.log.warning("multiuser_ai_news_admin_denied", user_id=user.id)
                        return gw.error("administrator_required", 403)
                    expected = "POST" if request.url.path.endswith("/control") else "GET"
                    if request.method != expected:
                        return gw.error("method_not_allowed", 405)
                elif not (
                    request.method in {"GET", "HEAD"}
                    and (
                        request.url.path.startswith("/api/research/aihot/")
                        or gw.AI_FEED.fullmatch(request.url.path)
                    )
                ):
                    return gw.error("not_found", 404)
            if (request.url.path.startswith("/api/server/") or news) and request.method not in {
                "GET",
                "HEAD",
            }:
                maximum = (
                    24 * 1024 * 1024
                    if (
                        request.url.path == "/api/server/data-bridge/result"
                        or request.url.path.startswith("/api/server/data-bridge/jobs/")
                    )
                    else (
                        11 * 1024 * 1024
                        if request.url.path.startswith("/api/server/plugins/")
                        else (
                            589824
                            if request.url.path == "/api/server/share-links"
                            else (
                                262144
                                if request.url.path == "/api/server/shared-templates"
                                else (
                                    65536
                                    if news or request.url.path == "/api/server/users/batch"
                                    else 16384
                                )
                            )
                        )
                    )
                )
                if length > maximum:
                    return gw.error("request_too_large", 413)
                parts = []
                size = 0
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > maximum:
                        return gw.error("request_too_large", 413)
                    parts.append(chunk)
                # Starlette's cached request replays this bounded body to the route.
                request._body = b"".join(parts)
                if user is not None:
                    fresh = await asyncio.to_thread(
                        ctx.accounts.authenticate, gw._session_token(request)
                    )
                    if fresh is None or fresh.id != user.id:
                        return gw.error("login_required", 401)
                    request.state.user = fresh
                    if news_admin and fresh.role != "admin":
                        return gw.error("administrator_required", 403)
                    if news_admin:
                        gw.log.info("multiuser_ai_news_control_admitted", user_id=fresh.id)
            system_read = request.url.path in {
                "/api/server/system/business",
                "/api/server/system/diagnostics",
                "/api/server/system/inventory",
                "/api/server/system/recovery",
                "/api/server/system/retention",
                "/api/server/system/versions",
            }
            if system_read and user is not None:
                await asyncio.to_thread(ctx.check_system_session, gw._session_token(request), user)
            impact = request.url.path == "/api/server/system/impact" and user is not None
            if impact and user is not None:
                governance = await asyncio.to_thread(ctx.accounts.get_user_governance, user.id)
                if governance.get("must_change_password"):
                    return gw.error("password_change_required", 403)
            # Preserve the attached owner's original UI/API version pair. Shared
            # news rollout remains independent from this authentication cutover.
            if ctx.original_reading(request) and ctx.proxy_handler is not None:
                response = await ctx.proxy_handler(request.url.path.lstrip("/"), request)
            else:
                response = await call_next(request)
            if system_read and user is not None:
                await asyncio.to_thread(ctx.check_system_session, gw._session_token(request), user)
            if impact and user is not None:
                fresh = await asyncio.to_thread(
                    ctx.accounts.authenticate, gw._session_token(request)
                )
                if (
                    fresh is None
                    or fresh.id != user.id
                    or fresh.role != user.role
                    or not fresh.enabled
                ):
                    return gw.error("account_changed", 401)
                governance = await asyncio.to_thread(ctx.accounts.get_user_governance, fresh.id)
                if governance.get("must_change_password"):
                    return gw.error("password_change_required", 403)
            if news:
                # AI responses are bounded complete JSON/XML/image reads, not tenant SSE.
                fresh = await asyncio.to_thread(
                    ctx.accounts.authenticate, gw._session_token(request)
                )
                if fresh is None or user is None or fresh.id != user.id:
                    return gw.error("login_required", 401)
                if news_admin and fresh.role != "admin":
                    return gw.error("administrator_required", 403)
        except AccountError as exc:
            response = gw.error(exc.code, exc.status, message=getattr(exc, "message", None))
        chunks_prefix = f"/static/shell-dist/{gw.shell_assets.SHELL_CHUNKS_DIR}/"
        is_immutable_shell_chunk = (
            response.status_code == 200
            and request.method in {"GET", "HEAD"}
            and request.url.path.startswith(chunks_prefix)
            and request.url.path.endswith(".js")
            and response.headers.get("cache-control") == IMMUTABLE_CHUNK_CACHE_CONTROL
        )
        if not is_immutable_shell_chunk:
            response.headers["Cache-Control"] = "no-store"
        if (
            ctx.facade is not None
            and request.method == "GET"
            and request.url.path
            in {
                "/mcp/consent",
                "/mcp/applications",
            }
        ):
            referrer_policy = "same-origin"
        elif request.url.path == "/auth":
            referrer_policy = "no-referrer"
        else:
            referrer_policy = "strict-origin-when-cross-origin"
        response.headers.update(
            {
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": referrer_policy,
            }
        )
        frame_ancestors = "'none'" if request.url.path == "/auth" else "'self'"
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self'; frame-src 'self'"
            + (" " + ctx.fingpt_config.origin if ctx.fingpt_config else "")
            + f"; object-src 'none'; base-uri 'self'; frame-ancestors {frame_ancestors}",
        )
        return ctx.apply_extra_headers(response)
