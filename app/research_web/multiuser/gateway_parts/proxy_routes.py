"""Tenant backend reverse proxy and MCP readonly mount routes."""

from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import Response, StreamingResponse

from ... import report_handoff_bridge
from ...tenant_policy import ALLOW_CUSTOM_MODELS_HEADER, report_handoff_route
from ..accounts import SESSION_TTL_SECONDS, AccountError
from ..quota import resolve_user_quota_bytes, resolve_user_storage_dir
from ..runtime import RuntimeErrorSafe
from .context import GatewayContext, gateway_facade


def register_proxy_routes(app: FastAPI, ctx: GatewayContext) -> None:
    """Register the per-tenant backend proxy and fallback MCP readonly mount."""
    gw = gateway_facade()

    async def proxy(path: str, request: Request):
        path = request.url.path.lstrip("/")
        if gw.ai_path(request.url.path) and not ctx.original_reading(request):
            # Unknown shared-news routes never allocate a per-user Web/DSH instance.
            return gw.error("not_found", 404)
        if not path.startswith("api/research/") and not path.startswith("frameworks-embed/"):
            return gw.error("not_found", 404)
        if path.startswith("api/research/internal/") or "//" in path or "\\" in path:
            return gw.error("server_internal_route_denied", 403)
        user = request.state.user
        report_admin = request.url.path.startswith(
            (
                "/api/research/report-workflows",
                "/api/research/report-runs",
                "/api/research/report-projects",
                "/api/research/automations",
                "/api/research/automation-runs",
            )
        )
        if report_admin and (
            user.role != "admin" or user.id != getattr(ctx.pool, "primary_user_id", None)
        ):
            gw.log.warning("multiuser_report_owner_denied", user_id=user.id)
            return gw.error("primary_administrator_required", 403)
        token = gw._session_token(request)
        if not gw.page_matches(request, user):
            return gw.error("account_changed", 401)
        gov = await asyncio.to_thread(ctx.accounts.get_user_governance, user.id)
        if gov.get("must_change_password"):
            return gw.error(
                "password_change_required",
                403,
                message="首次登录请先修改初始密码后再继续使用。",
            )
        primary_user_id = ctx.resolve_primary_user_id()
        quota_gated = (
            primary_user_id is None or user.id != primary_user_id
        ) and ctx.is_quota_gated_proxy_request(request.method, request.url.path)
        quota_limit = 0
        user_storage_root: Path | None = None
        reserved_bytes = 0
        raw_cl = request.headers.get("content-length")
        cl_val = 0
        if quota_gated:
            quota_limit = resolve_user_quota_bytes(gov.get("quota_bytes"))
            user_storage_root = resolve_user_storage_dir(ctx.pool, user.id)
            if raw_cl is not None:
                try:
                    cl_val = int(raw_cl)
                except ValueError:
                    return gw.error("invalid_request", 400)
                if cl_val < 0:
                    return gw.error("invalid_request", 400)
            ok, quota_used = await asyncio.to_thread(
                ctx.quota_tracker.try_reserve,
                user.id,
                user_storage_root,
                cl_val,
                quota_limit,
            )
            if not ok:
                return ctx.quota_exceeded_response(quota_used, quota_limit)
            reserved_bytes = cl_val

        transfer_to_stream = False
        try:
            try:
                backend = await ctx.pool.backend_for(user.id)
            except RuntimeErrorSafe as exc:
                gw.log.warning(
                    "multiuser_backend_unavailable", error_type=type(exc).__name__, code=exc.code
                )
                ctx.fire_admin_alert(
                    "capacity_or_runtime",
                    dedupe_key=f"runtime:{exc.code}",
                    title=f"租户实例异常：{exc.code}",
                    detail=f"用户 {user.username} 启动/分配租户实例失败（{exc.code}），请检查槽位与运行状态。",
                )
                return gw.error(
                    getattr(exc, "code", "runtime_unavailable"), getattr(exc, "status", 503)
                )
            # Never forward browser cookies, Authorization, proxy headers or a chosen tenant key.
            headers = {k: v for k, v in request.headers.items() if k.lower() in gw.REQUEST_HEADERS}
            request_id = getattr(request.state, "request_id", None)
            if isinstance(request_id, str) and request_id:
                headers["X-Request-Id"] = request_id
            if backend.key:
                headers[gw.KEY_HEADER] = backend.key
            headers[ALLOW_CUSTOM_MODELS_HEADER] = (
                "1" if gov.get("allow_custom_models", True) else "0"
            )
            headers["Origin"] = backend.url
            parts = []
            size = 0
            async for chunk in request.stream():
                size += len(chunk)
                if size > gw.MAX_REQUEST_BYTES:
                    return gw.error("request_too_large", 413)
                if quota_gated:
                    if raw_cl is None:
                        ok_chunk, chunk_used = await asyncio.to_thread(
                            ctx.quota_tracker.reserve_chunk,
                            user.id,
                            user_storage_root,
                            len(chunk),
                            quota_limit,
                        )
                        if not ok_chunk:
                            return ctx.quota_exceeded_response(chunk_used, quota_limit)
                        reserved_bytes += len(chunk)
                    elif size > reserved_bytes:
                        extra = size - reserved_bytes
                        ok_extra, extra_used = await asyncio.to_thread(
                            ctx.quota_tracker.reserve_chunk,
                            user.id,
                            user_storage_root,
                            extra,
                            quota_limit,
                        )
                        if not ok_extra:
                            return ctx.quota_exceeded_response(extra_used, quota_limit)
                        reserved_bytes += extra
                parts.append(chunk)
            current = await asyncio.to_thread(ctx.accounts.authenticate, token)
            if current is None or current.id != user.id:
                return gw.error("login_required", 401)
            if report_admin and (
                current.role != "admin" or current.id != getattr(ctx.pool, "primary_user_id", None)
            ):
                return gw.error("primary_administrator_required", 403)
            handoff = report_handoff_route(request.method, request.url.path)
            pool_service_only = bool(
                getattr(
                    ctx.pool,
                    "service_only",
                    getattr(getattr(ctx.pool, "config", None), "service_only", False),
                )
            )
            use_handoff_bridge = handoff and (
                pool_service_only
                or bool(getattr(backend, "service_only", False))
                or bool(backend.key)
            )
            if handoff and not report_admin:
                return gw.error("primary_administrator_required", 403)
            if use_handoff_bridge and (
                not backend.key or not getattr(backend, "service_only", False)
            ):
                return gw.error("primary_administrator_required", 403)
            query = httpx.QueryParams(request.url.query).remove("rwb_user")
            target = httpx.URL(backend.url + "/" + path).copy_with(query=str(query).encode())
            outbound = ctx.client.build_request(
                request.method, target, headers=headers, content=b"".join(parts)
            )
            # httpx's shared cookie jar may have learned a backend Set-Cookie.
            # Backend authentication is exclusively the per-instance header.
            outbound.headers.pop("cookie", None)
            if use_handoff_bridge:
                if any(
                    len(request.headers.getlist(h)) > 1 for h in report_handoff_bridge.BOUND_HEADERS
                ):
                    return gw.error("duplicate_handoff_header", 400)
                try:
                    rendered = await ctx.forward_handoff(
                        ctx.client,
                        outbound,
                        request,
                        current.id,
                        token,
                        backend,
                        gw.RESPONSE_HEADERS,
                    )
                except RuntimeErrorSafe as exc:
                    return gw.error(exc.code, exc.status)
                except httpx.HTTPError as exc:
                    gw.log.warning("multiuser_proxy_failed", error_type=type(exc).__name__)
                    return gw.error("runtime_unavailable", 503)
                finally:
                    if request.method == "POST":
                        ctx.quota_tracker.invalidate(user.id)
                if 300 <= rendered.status_code < 400:
                    return gw.error("runtime_redirect_denied", 502)
                return rendered
            ticket = None
            if request.method not in {"GET", "HEAD"} and hasattr(ctx.pool, "request_started"):
                try:
                    ticket = await ctx.pool.request_started(user.id, backend)
                except RuntimeErrorSafe as exc:
                    return gw.error(exc.code, exc.status)
            try:
                response = await ctx.client.send(outbound, stream=True, follow_redirects=False)
            except httpx.HTTPError as exc:
                if ticket is not None:
                    await ctx.pool.request_finished(user.id, ticket)
                gw.log.warning("multiuser_proxy_failed", error_type=type(exc).__name__)
                return gw.error("runtime_unavailable", 503)
            if 300 <= response.status_code < 400:
                await response.aclose()
                if ticket is not None:
                    await ctx.pool.request_finished(user.id, ticket)
                return gw.error("runtime_redirect_denied", 502)

            embed_prefix = (
                gw._forwarded_prefix(request) if path.startswith("frameworks-embed/") else ""
            )
            if (
                embed_prefix
                and response.status_code == 200
                and request.method == "GET"
                and response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                in {"text/html", "application/javascript", "text/javascript", "text/css"}
            ):
                try:
                    raw_body = await response.aread()
                except httpx.HTTPError as exc:
                    gw.log.warning("multiuser_embed_read_failed", error_type=type(exc).__name__)
                    return gw.error("runtime_unavailable", 503)
                finally:
                    await response.aclose()
                    if ticket is not None:
                        await ctx.pool.request_finished(user.id, ticket)
                rewritten = raw_body.replace(
                    b'"/frameworks-embed/', f'"{embed_prefix}/frameworks-embed/'.encode("ascii")
                ).replace(
                    b"'/frameworks-embed/", f"'{embed_prefix}/frameworks-embed/".encode("ascii")
                )
                resp_headers = {
                    k: v
                    for k, v in response.headers.items()
                    if k.lower() in gw.RESPONSE_HEADERS
                    and k.lower() not in {"content-length", "content-encoding"}
                }
                return Response(content=rewritten, status_code=200, headers=resp_headers)

            if (
                response.status_code < 400
                and request.method == "POST"
                and request.url.path.startswith("/api/research/data/tools/")
                and user.id == ctx.resolve_primary_user_id()
            ):
                ctx.shield.record_user_call(user.username, "datahub")

            if request.url.path in gw.DOCUMENT_PATHS:
                # Sandboxed documents need a path-scoped cookie: a Strict session is not
                # sent when the opaque sandbox navigates to the next reviewed document.
                # The same revocable token is reused, so logout and account disablement
                # revoke both cookies; the document cookie never unlocks another route.
                token = gw._session_token(request)
                stream = response

                async def document_content():
                    try:
                        iterator = (
                            stream.aiter_bytes()
                            if stream.is_stream_consumed
                            else stream.aiter_raw()
                        )
                        async for chunk in iterator:
                            yield chunk
                    except httpx.HTTPError as exc:
                        gw.log.warning("multiuser_stream_failed", error_type=type(exc).__name__)
                    finally:
                        await stream.aclose()

                rendered = StreamingResponse(
                    document_content(),
                    status_code=response.status_code,
                    headers={
                        k: v
                        for k, v in response.headers.items()
                        if k.lower() in gw.RESPONSE_HEADERS
                    },
                )
                rendered.set_cookie(
                    gw.DOCUMENT_COOKIE,
                    token,
                    max_age=SESSION_TTL_SECONDS,
                    httponly=True,
                    secure=ctx.secure,
                    samesite="lax",
                    path=gw._with_prefix(gw._forwarded_prefix(request), gw.DOCUMENT_PREFIX),
                )
                return rendered

            stream_reserved_bytes = reserved_bytes

            async def content():
                pending = None
                try:
                    iterator = (
                        response.aiter_bytes()
                        if response.is_stream_consumed
                        else response.aiter_raw()
                    ).__aiter__()
                    while True:
                        try:
                            if await asyncio.to_thread(ctx.accounts.authenticate, token) is None:
                                break
                        except AccountError:
                            break
                        if pending is None:
                            pending = asyncio.create_task(anext(iterator))
                        done, _ = await asyncio.wait({pending}, timeout=1)
                        if not done:
                            continue
                        try:
                            chunk = pending.result()
                        except StopAsyncIteration:
                            break
                        pending = None
                        try:
                            if await asyncio.to_thread(ctx.accounts.authenticate, token) is None:
                                break
                        except AccountError:
                            break
                        yield chunk
                except httpx.HTTPError as exc:
                    gw.log.warning("multiuser_stream_failed", error_type=type(exc).__name__)
                finally:
                    if pending is not None:
                        pending.cancel()
                        await asyncio.gather(pending, return_exceptions=True)
                    await response.aclose()
                    if quota_gated:
                        ctx.quota_tracker.release(user.id, stream_reserved_bytes)
                    if request.method not in {"GET", "HEAD"}:
                        ctx.quota_tracker.invalidate(user.id)
                    if ticket is not None:
                        await ctx.pool.request_finished(user.id, ticket)

            transfer_to_stream = True
            return StreamingResponse(
                content(),
                status_code=response.status_code,
                headers={
                    k: v for k, v in response.headers.items() if k.lower() in gw.RESPONSE_HEADERS
                },
            )
        finally:
            if not transfer_to_stream and reserved_bytes > 0:
                ctx.quota_tracker.release(user.id, reserved_bytes)

    ctx.proxy_handler = proxy
    methods = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"]
    if ctx.facade is None:
        app.add_api_route("/{path:path}", proxy, methods=methods)
    else:
        app.add_api_route("/api/research/{path:path}", proxy, methods=methods)
        app.add_api_route("/frameworks-embed/{path:path}", proxy, methods=methods)
        app.mount("/", ctx.facade.app, name="mcp-readonly")
