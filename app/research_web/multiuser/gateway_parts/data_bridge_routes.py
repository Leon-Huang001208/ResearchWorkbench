"""Local data bridge, installer, local-reports, and valuation pilot routes."""

from __future__ import annotations

import asyncio
import base64
import binascii
import hashlib
import hmac
import re
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response

from ..accounts import AccountError
from ..data_bridge import (
    LOCAL_REPORTS_ERROR_STATUS,
    DataBridgeError,
    build_client_bundle_zip,
    build_unified_bridge_catalog,
)
from ..data_bridge_installer import (
    BRIDGE_CJPY_WHEEL_FILENAME,
    BRIDGE_LATEST_VERSION,
    BRIDGE_MIN_SUPPORTED_VERSION,
    build_client_manifest,
    build_macos_install_script,
    build_windows_install_script,
    read_bridge_cjpy_wheel_bytes,
    read_bridge_script_bytes,
)
from .context import GatewayContext, gateway_facade
from .schemas import (
    DataBridgeConfirmBody,
    DataBridgeDisconnectBody,
    DataBridgePickDirBody,
    DataBridgePollBody,
    DataBridgePreferencesBody,
    DataBridgeQueryBody,
    DataBridgeResultBody,
    DataBridgeSelfUpdateBody,
    DataBridgeSourceConfigBody,
    DataBridgeSourceDeleteBody,
    DataBridgeSourceProbeBody,
    DataBridgeTargetBody,
    PersonalValuationBody,
)


def register_data_bridge_routes(app: FastAPI, ctx: GatewayContext) -> None:
    """Register valuation pilot, local data bridge, installer, and local-reports routes."""
    gw = gateway_facade()

    def _valuation_user(request: Request) -> str:
        user = request.state.user
        if user is None or request.headers.get("X-RWB-Page-User") != user.id:
            raise AccountError("account_changed", 401)
        bindings = request.headers.getlist("X-RWB-Valuation-Session")
        if len(bindings) != 1 or not hmac.compare_digest(
            bindings[0].encode(), gw._valuation_session(gw._session_token(request)).encode()
        ):
            raise AccountError("session_revoked", 401)
        if not gw.page_matches(request, user) or user.id == ctx.resolve_primary_user_id():
            raise AccountError("permission_denied", 403)
        return user.id

    def _check_valuation_access(session: str, user_id: str, grant_id: str | None) -> None:
        current = ctx.accounts.authenticate(session)
        if current is None or current.id != user_id:
            raise DataBridgeError("session_revoked", 401)
        gov = ctx.accounts.get_user_governance(user_id)
        if gov.get("must_change_password") or user_id == ctx.resolve_primary_user_id():
            raise DataBridgeError("permission_denied", 403)
        if grant_id is None:
            return
        if ctx.bridge_tokens is None or not gov.get("allow_mcp_harness", True):
            raise DataBridgeError("permission_denied", 403)
        if not any(
            item.id == grant_id
            and not item.revoked
            and (item.expires_at is None or item.expires_at > ctx.accounts._now())
            for item in ctx.bridge_tokens.list_tokens(user_id)
        ):
            raise DataBridgeError("permission_denied", 403)

    @app.get("/api/server/me/valuation/shared")
    async def shared_valuation(request: Request, symbol: str):
        user_id = _valuation_user(request)
        await asyncio.to_thread(_check_valuation_access, gw._session_token(request), user_id, None)
        try:
            if ctx.valuation_pilot is not None:
                return ctx.valuation_pilot.read_shared(user_id, symbol)
            return gw.valuation.shared_valuation(user_id, symbol, grants=ctx.valuation_grants)
        except ValueError:
            return gw.error("invalid_request", 400)

    @app.post("/api/server/me/valuation/personal")
    async def personal_valuation(request: Request, body: PersonalValuationBody):
        user_id = _valuation_user(request)
        try:
            query = gw.valuation.personal_query(body.symbol, body.source)
        except ValueError:
            return gw.error("invalid_request", 400)
        session = gw._session_token(request)
        if ctx.valuation_pilot is None or not ctx.valuation_pilot.has_personal(user_id):
            raise DataBridgeError("permission_denied", 403)
        binding = ctx.data_bridge.personal_binding(user_id)
        permission = ctx.valuation_pilot.personal_binding(user_id, binding[0])
        if permission is None:
            raise DataBridgeError("permission_denied", 403)

        # FastAPI has consumed the complete JSON body. The next ASGI event is a
        # disconnect. Keep one receive alive through HTTP middleware, including
        # while the assistant confirms. Fail closed if the receive channel fails.
        disconnected = asyncio.ensure_future(request.receive())

        async def authorize() -> None:
            try:
                await asyncio.to_thread(_check_valuation_access, session, user_id, binding[0])
            except AccountError:
                raise DataBridgeError("session_revoked", 401) from None
            if disconnected.done():
                raise DataBridgeError("session_revoked", 499)
            if ctx.valuation_pilot.personal_binding(user_id, binding[0]) is not permission:
                raise DataBridgeError("permission_denied", 403)
            if ctx.data_bridge.personal_binding(user_id) != binding:
                raise DataBridgeError("local_data_bridge_reconnected", 409)

        # Only this HTTP request owns the future. No tenant proxy, snapshot or retry.
        pending = asyncio.create_task(ctx.data_bridge.dispatch(user_id, query, authorize=authorize))
        try:
            while not pending.done():
                await asyncio.wait(
                    {pending, disconnected}, timeout=0.5, return_when=asyncio.FIRST_COMPLETED
                )
                if disconnected.done():
                    raise DataBridgeError("session_revoked", 499)
                if not pending.done():
                    await authorize()
            payload = pending.result()
            await authorize()
            return JSONResponse(payload, headers={"X-Accel-Buffering": "no"})
        finally:
            pending.cancel()
            disconnected.cancel()
            await asyncio.gather(pending, disconnected, return_exceptions=True)

    @app.post("/api/server/data-bridge/poll")
    async def data_bridge_poll(body: DataBridgePollBody, request: Request):
        user_id = await asyncio.to_thread(ctx.bridge_bearer_user_id, request)
        job = await ctx.data_bridge.poll(
            user_id,
            client_id=body.client_id,
            client_version=body.client_version,
            device_name=body.device_name,
            device_role=body.device_role,
            grant_id=request.state.bridge_grant_id,
            host_platform=body.host_platform,
            mode=body.mode,
            sources=body.sources,
            wait_seconds=body.wait_seconds,
            cache_stats=body.cache_stats,
            reports_mounted=body.reports_mounted,
            reports_root_name=body.reports_root_name,
            disk_free_bytes=body.disk_free_bytes,
        )
        protocol_headers = {
            "X-RWB-Bridge-Latest-Version": BRIDGE_LATEST_VERSION,
            "X-RWB-Bridge-Min-Version": BRIDGE_MIN_SUPPORTED_VERSION,
            "Cache-Control": "no-store",
        }
        if job is None:
            return Response(status_code=204, headers=protocol_headers)
        return JSONResponse(job, headers=protocol_headers)

    @app.post("/api/server/data-bridge/confirm")
    async def data_bridge_confirm(body: DataBridgeConfirmBody, request: Request):
        user_id = await asyncio.to_thread(ctx.bridge_bearer_user_id, request)
        await ctx.data_bridge.confirm(
            user_id,
            client_id=body.client_id,
            job_id=body.job_id,
            grant_id=request.state.bridge_grant_id,
        )
        return {"ok": True}

    @app.post("/api/server/data-bridge/result")
    async def data_bridge_result(body: DataBridgeResultBody, request: Request):
        user_id = await asyncio.to_thread(ctx.bridge_bearer_user_id, request)
        await ctx.data_bridge.submit_result(
            user_id,
            client_id=body.client_id,
            job_id=body.job_id,
            grant_id=request.state.bridge_grant_id,
            ok=body.ok,
            result=body.result,
            error_code=body.error_code,
        )
        return {"ok": True}

    @app.post("/api/server/data-bridge/disconnect")
    async def data_bridge_disconnect(body: DataBridgeDisconnectBody, request: Request):
        user_id = await asyncio.to_thread(ctx.bridge_bearer_user_id, request)
        await ctx.data_bridge.disconnect(user_id, client_id=body.client_id)
        return {"ok": True}

    @app.get("/api/server/data-bridge/status")
    async def data_bridge_status(request: Request):
        if request.headers.get("authorization", "").lower().startswith("bearer "):
            user_id = await asyncio.to_thread(ctx.bridge_bearer_user_id, request)
        elif request.state.user is not None:
            user_id = request.state.user.id
        else:
            return gw.error("login_required", 401)
        status = await ctx.data_bridge.status(user_id)
        primary_user_id = ctx.resolve_primary_user_id()
        return {**status, "required": user_id != primary_user_id}

    @app.post("/api/server/data-bridge/clear-cache")
    async def data_bridge_clear_cache(
        request: Request,
        client_id: str | None = None,
        body: DataBridgeTargetBody | None = None,
    ):
        if request.state.user is None:
            return gw.error("login_required", 401)
        target = ((body.client_id if body is not None else None) or client_id or "").strip() or None
        result, executed_by = await ctx.data_bridge.dispatch_with_device(
            request.state.user.id,
            {"capability": "bridge.clear_cache", "task": "bridge.clear_cache"},
            timeout=15.0,
            target_client_id=target,
        )
        return {
            "ok": True,
            "cleared": int(result.get("cleared", 0)) if isinstance(result, dict) else 0,
            "cache_stats": result.get("cache_stats") if isinstance(result, dict) else None,
            "executed_by": executed_by,
        }

    @app.post("/api/server/data-bridge/diagnose")
    async def data_bridge_diagnose(
        request: Request,
        client_id: str | None = None,
        body: DataBridgeTargetBody | None = None,
    ):
        if request.state.user is None:
            return gw.error("login_required", 401)
        target = ((body.client_id if body is not None else None) or client_id or "").strip() or None
        result, executed_by = await ctx.data_bridge.dispatch_with_device(
            request.state.user.id,
            {"capability": "bridge.diagnose", "task": "bridge.diagnose"},
            timeout=20.0,
            target_client_id=target,
        )
        return {
            "ok": True,
            "executed_by": executed_by,
            **(result if isinstance(result, dict) else {}),
        }

    @app.post("/api/server/data-bridge/devices/{client_id}/disconnect")
    async def data_bridge_disconnect_device(client_id: str, request: Request):
        if request.state.user is None:
            return gw.error("login_required", 401)
        removed = await ctx.data_bridge.disconnect(request.state.user.id, client_id=client_id)
        if not removed:
            return gw.error("bridge_device_offline", 404)
        status = await ctx.data_bridge.status(request.state.user.id)
        return {
            "ok": True,
            "disconnected": client_id,
            "device_count": status.get("device_count", 0),
        }

    @app.get("/api/server/data-bridge/client-bundle")
    async def data_bridge_client_bundle(request: Request):
        bearer_mode = request.headers.get("authorization", "").lower().startswith("bearer ")
        if bearer_mode:
            user_id = await asyncio.to_thread(ctx.bridge_bearer_user_id, request)
        elif request.state.user is not None:
            user_id = request.state.user.id
        else:
            return gw.error("login_required", 401)
        public_base = ctx.request_public_base(request)
        preset_token: str | None = None
        if (
            not bearer_mode
            and request.query_params.get("auto_token") != "0"
            and ctx.facade is not None
        ):
            try:
                raw_pat, _info = await asyncio.to_thread(
                    ctx.facade.harness.tokens.create_token,
                    user_id,
                    label="本机数据源启动包",
                    ttl_days=None,
                )
                preset_token = raw_pat
            except AccountError:
                gw.log.warning("data_bridge_bundle_auto_token_skipped", user_id=user_id)
        bundle = await asyncio.to_thread(
            build_client_bundle_zip,
            public_base,
            ctx.project_root,
            preset_token=preset_token,
        )
        return Response(
            content=bundle,
            media_type="application/zip",
            headers={
                "Content-Disposition": 'attachment; filename="rwb-local-data-bridge.zip"',
                "Cache-Control": "no-store",
            },
        )

    @app.get("/api/server/data-bridge/manifest")
    async def data_bridge_manifest(request: Request):
        if request.headers.get("authorization", "").lower().startswith("bearer "):
            await asyncio.to_thread(ctx.bridge_bearer_user_id, request)
        elif request.state.user is None:
            return gw.error("login_required", 401)
        public_base = ctx.request_trusted_public_base(request)
        try:
            manifest = await asyncio.to_thread(build_client_manifest, public_base, ctx.project_root)
        except ValueError as exc:
            return gw.error(str(exc), 400)
        except FileNotFoundError as exc:
            return gw.error(str(exc), 503)
        return JSONResponse(
            manifest,
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/api/server/data-bridge/script")
    async def data_bridge_script(request: Request):
        if request.headers.get("authorization", "").lower().startswith("bearer "):
            await asyncio.to_thread(ctx.bridge_bearer_user_id, request)
        elif request.state.user is None:
            return gw.error("login_required", 401)
        script_bytes = await asyncio.to_thread(read_bridge_script_bytes, ctx.project_root)
        if script_bytes is None:
            return gw.error("bridge_bundle_unavailable", 503)
        digest = hashlib.sha256(script_bytes).hexdigest()
        return Response(
            content=script_bytes,
            media_type="text/x-python; charset=utf-8",
            headers={
                "X-RWB-Script-SHA256": digest,
                "X-RWB-Bridge-Latest-Version": BRIDGE_LATEST_VERSION,
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/api/server/data-bridge/cjpy.whl")
    async def data_bridge_cjpy_wheel(request: Request):
        if request.headers.get("authorization", "").lower().startswith("bearer "):
            await asyncio.to_thread(ctx.bridge_bearer_user_id, request)
        elif request.state.user is None:
            return gw.error("login_required", 401)
        wheel_bytes = await asyncio.to_thread(read_bridge_cjpy_wheel_bytes, ctx.project_root)
        if wheel_bytes is None:
            return gw.error("bridge_cjpy_unavailable", 503)
        digest = hashlib.sha256(wheel_bytes).hexdigest()
        return Response(
            content=wheel_bytes,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="{BRIDGE_CJPY_WHEEL_FILENAME}"',
                "X-RWB-Cjpy-SHA256": digest,
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/api/server/data-bridge/install.sh")
    async def data_bridge_install_sh(request: Request):
        if request.headers.get("authorization", "").lower().startswith("bearer "):
            await asyncio.to_thread(ctx.bridge_bearer_user_id, request)
        elif request.state.user is None:
            return gw.error("login_required", 401)
        public_base = ctx.request_trusted_public_base(request)
        try:
            script_text = build_macos_install_script(public_base)
        except ValueError as exc:
            return gw.error(str(exc), 400)
        return Response(
            content=script_text.encode("utf-8"),
            media_type="text/x-shellscript; charset=utf-8",
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.get("/api/server/data-bridge/install.ps1")
    async def data_bridge_install_ps1(request: Request):
        if request.headers.get("authorization", "").lower().startswith("bearer "):
            await asyncio.to_thread(ctx.bridge_bearer_user_id, request)
        elif request.state.user is None:
            return gw.error("login_required", 401)
        public_base = ctx.request_trusted_public_base(request)
        try:
            script_text = build_windows_install_script(public_base)
        except ValueError as exc:
            return gw.error(str(exc), 400)
        return Response(
            content=script_text.encode("utf-8"),
            media_type="text/plain; charset=utf-8",
            headers={
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
            },
        )

    @app.post("/api/server/data-bridge/self-update")
    async def data_bridge_self_update(
        request: Request,
        client_id: str | None = None,
        body: DataBridgeSelfUpdateBody | None = None,
    ):
        if request.state.user is None:
            return gw.error("login_required", 401)
        if not gw.page_matches(request, request.state.user):
            return gw.error("account_changed", 401)
        target = ((body.client_id if body is not None else None) or client_id or "").strip() or None
        broadcast = bool(body.all_devices) if body is not None and not target else False
        outcome = await ctx.data_bridge.dispatch_to_devices(
            request.state.user.id,
            {"capability": "bridge.self_update", "task": "bridge.self_update"},
            target_client_id=target,
            broadcast=broadcast,
            timeout=120.0,
        )
        return JSONResponse(
            {
                "ok": True,
                "executed_by": outcome["executed_by"],
                "synced_devices": outcome["synced_devices"],
                "failed_devices": outcome["failed_devices"],
                **(outcome["result"] if isinstance(outcome.get("result"), dict) else {}),
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/server/data-bridge/preferences")
    async def data_bridge_get_preferences(request: Request, client_id: str | None = None):
        if request.state.user is None:
            return gw.error("login_required", 401)
        target = (client_id or "").strip() or None
        result, executed_by = await ctx.data_bridge.dispatch_with_device(
            request.state.user.id,
            {"capability": "bridge.prefs.get", "task": "bridge.prefs.get"},
            timeout=15.0,
            target_client_id=target,
        )
        return JSONResponse(
            {
                "ok": True,
                "executed_by": executed_by,
                "zero_server_secret": True,
                **(result if isinstance(result, dict) else {}),
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.put("/api/server/data-bridge/preferences")
    async def data_bridge_set_preferences(
        body: DataBridgePreferencesBody,
        request: Request,
    ):
        if request.state.user is None:
            return gw.error("login_required", 401)
        if not gw.page_matches(request, request.state.user):
            return gw.error("account_changed", 401)
        payload: dict[str, Any] = {}
        if body.cache_max_mb is not None:
            payload["cache_max_mb"] = body.cache_max_mb
        if body.reports_dir is not None:
            payload["reports_dir"] = body.reports_dir.strip()
        if not payload:
            return gw.error("invalid_bridge_preferences", 400)
        result, executed_by = await ctx.data_bridge.dispatch_with_device(
            request.state.user.id,
            {
                "capability": "bridge.prefs.set",
                "task": "bridge.prefs.set",
                "payload": payload,
            },
            timeout=15.0,
            target_client_id=(body.client_id or "").strip() or None,
        )
        return JSONResponse(
            {
                "ok": True,
                "executed_by": executed_by,
                "zero_server_secret": True,
                **(result if isinstance(result, dict) else {}),
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/server/data-bridge/pick-directory")
    async def data_bridge_pick_directory(
        body: DataBridgePickDirBody,
        request: Request,
    ):
        if request.state.user is None:
            return gw.error("login_required", 401)
        if not gw.page_matches(request, request.state.user):
            return gw.error("account_changed", 401)
        result, executed_by = await ctx.data_bridge.dispatch_with_device(
            request.state.user.id,
            {
                "capability": "bridge.prefs.pick_dir",
                "task": "bridge.prefs.pick_dir",
                "payload": {"purpose": body.purpose},
            },
            timeout=60.0,
            target_client_id=(body.client_id or "").strip() or None,
        )
        return JSONResponse(
            {
                "ok": True,
                "executed_by": executed_by,
                "zero_server_secret": True,
                **(result if isinstance(result, dict) else {}),
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/server/data-bridge/sources")
    async def data_bridge_sources(request: Request, client_id: str | None = None):
        if request.state.user is None:
            return gw.error("login_required", 401)
        user_id = request.state.user.id
        target = (client_id or "").strip() or None
        bridge_status = await ctx.data_bridge.status(user_id)
        remote_configs: dict[str, dict[str, Any]] = {}
        upgrade_required = False
        if bridge_status.get("connected"):
            try:
                res, _exec_by = await ctx.data_bridge.dispatch_with_device(
                    user_id,
                    {"capability": "config.list", "task": "config.list"},
                    timeout=12.0,
                    target_client_id=target,
                )
                if isinstance(res, dict) and isinstance(res.get("sources"), dict):
                    remote_configs = res["sources"]
            except DataBridgeError as exc:
                if exc.code == "bridge_upgrade_required":
                    upgrade_required = True
                elif exc.code in {"local_data_bridge_offline", "bridge_device_offline"}:
                    bridge_status = await ctx.data_bridge.status(user_id)
                else:
                    gw.log.warning("data_bridge_sources_list_degraded", code=exc.code)
        catalog = await asyncio.to_thread(
            build_unified_bridge_catalog,
            bridge_status,
            remote_configs=remote_configs,
            active_client_id=target,
            upgrade_required=upgrade_required,
        )
        return JSONResponse(catalog, headers={"Cache-Control": "no-store"})

    @app.get("/api/server/data-bridge/sources/{source_id}/configuration")
    async def data_bridge_source_configuration(
        source_id: str, request: Request, client_id: str | None = None
    ):
        if request.state.user is None:
            return gw.error("login_required", 401)
        clean_source = source_id.strip().lower()
        if (
            not clean_source
            or len(clean_source) > 64
            or not re.fullmatch(r"[a-z][a-z0-9_]*", clean_source)
        ):
            return gw.error("invalid_source_id", 400)
        user_id = request.state.user.id
        target = (client_id or "").strip() or None
        bridge_status = await ctx.data_bridge.status(user_id)
        if not bridge_status.get("connected"):
            return JSONResponse(
                {
                    "source_id": clean_source,
                    "configured": False,
                    "secret_configured": False,
                    "bridge_connected": False,
                    "storage": "local_bridge",
                },
                headers={"Cache-Control": "no-store"},
            )
        try:
            res, executed_by = await ctx.data_bridge.dispatch_with_device(
                user_id,
                {"capability": "config.list", "task": "config.list", "source_id": clean_source},
                timeout=12.0,
                target_client_id=target,
            )
        except DataBridgeError as exc:
            if exc.code == "bridge_upgrade_required":
                return JSONResponse(
                    {
                        "source_id": clean_source,
                        "configured": False,
                        "secret_configured": False,
                        "bridge_connected": True,
                        "upgrade_required": True,
                        "storage": "local_bridge",
                    },
                    headers={"Cache-Control": "no-store"},
                )
            raise
        sources_map = (
            res.get("sources")
            if isinstance(res, dict) and isinstance(res.get("sources"), dict)
            else {}
        )
        summary = next(iter(sources_map.values()), None) if sources_map else None
        payload = (
            dict(summary)
            if isinstance(summary, dict)
            else {
                "source_id": clean_source,
                "configured": False,
                "secret_configured": False,
                "storage": "local_bridge",
            }
        )
        payload["bridge_connected"] = True
        payload["executed_by"] = executed_by
        return JSONResponse(payload, headers={"Cache-Control": "no-store"})

    @app.put("/api/server/data-bridge/sources/{source_id}/configuration")
    async def data_bridge_save_source_configuration(
        source_id: str,
        body: DataBridgeSourceConfigBody,
        request: Request,
    ):
        if request.state.user is None:
            return gw.error("login_required", 401)
        if not gw.page_matches(request, request.state.user):
            return gw.error("account_changed", 401)
        clean_source = source_id.strip().lower()
        if (
            not clean_source
            or len(clean_source) > 64
            or not re.fullmatch(r"[a-z][a-z0-9_]*", clean_source)
        ):
            return gw.error("invalid_source_id", 400)
        user_id = request.state.user.id
        target = (body.client_id or "").strip() or None
        ephemeral_payload = dict(body.payload)
        try:
            outcome = await ctx.data_bridge.dispatch_to_devices(
                user_id,
                {
                    "capability": "config.save",
                    "task": "config.save",
                    "source_id": clean_source,
                    "payload": ephemeral_payload,
                },
                target_client_id=target,
                broadcast=bool(body.broadcast and not target),
                timeout=20.0,
                ephemeral_secret=True,
            )
        finally:
            ephemeral_payload.clear()
            body.payload.clear()
        raw_res = outcome.get("result")
        res: dict[str, Any] = raw_res if isinstance(raw_res, dict) else {}
        return JSONResponse(
            {
                "ok": True,
                "source_id": res.get("source_id") or clean_source,
                "configuration": res.get("configuration") or {},
                "executed_by": outcome.get("executed_by"),
                "synced_devices": outcome.get("synced_devices") or [],
                "failed_devices": outcome.get("failed_devices") or [],
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.delete("/api/server/data-bridge/sources/{source_id}/configuration")
    async def data_bridge_delete_source_configuration(
        source_id: str,
        request: Request,
        client_id: str | None = None,
        broadcast: bool = False,
        body: DataBridgeSourceDeleteBody | None = None,
    ):
        if request.state.user is None:
            return gw.error("login_required", 401)
        if not gw.page_matches(request, request.state.user):
            return gw.error("account_changed", 401)
        clean_source = source_id.strip().lower()
        if (
            not clean_source
            or len(clean_source) > 64
            or not re.fullmatch(r"[a-z][a-z0-9_]*", clean_source)
        ):
            return gw.error("invalid_source_id", 400)
        user_id = request.state.user.id
        target = ((body.client_id if body is not None else None) or client_id or "").strip() or None
        do_broadcast = bool((body.broadcast if body is not None else broadcast) and not target)
        outcome = await ctx.data_bridge.dispatch_to_devices(
            user_id,
            {
                "capability": "config.delete",
                "task": "config.delete",
                "source_id": clean_source,
            },
            target_client_id=target,
            broadcast=do_broadcast,
            timeout=15.0,
        )
        raw_res = outcome.get("result")
        res: dict[str, Any] = raw_res if isinstance(raw_res, dict) else {}
        return JSONResponse(
            {
                "ok": True,
                "deleted": bool(res.get("deleted")),
                "source_id": res.get("source_id") or clean_source,
                "executed_by": outcome.get("executed_by"),
                "synced_devices": outcome.get("synced_devices") or [],
                "failed_devices": outcome.get("failed_devices") or [],
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.post("/api/server/data-bridge/sources/{source_id}/probe")
    async def data_bridge_probe_source(
        source_id: str,
        request: Request,
        body: DataBridgeSourceProbeBody | None = None,
    ):
        if request.state.user is None:
            return gw.error("login_required", 401)
        if not gw.page_matches(request, request.state.user):
            return gw.error("account_changed", 401)
        clean_source = source_id.strip().lower()
        if (
            not clean_source
            or len(clean_source) > 64
            or not re.fullmatch(r"[a-z][a-z0-9_]*", clean_source)
        ):
            return gw.error("invalid_source_id", 400)
        user_id = request.state.user.id
        target = (body.client_id if body is not None else None) or None
        mode = body.mode if body is not None else "probe"
        res, executed_by = await ctx.data_bridge.dispatch_with_device(
            user_id,
            {
                "capability": "source.probe",
                "task": "source.probe",
                "source_id": clean_source,
                "mode": mode,
            },
            timeout=25.0,
            target_client_id=target,
        )
        return JSONResponse(
            {
                "ok": True,
                "executed_by": executed_by,
                **(res if isinstance(res, dict) else {}),
            },
            headers={"Cache-Control": "no-store"},
        )

    @app.get("/api/server/internal/data-bridge/status")
    async def internal_data_bridge_status(request: Request):
        user_id = ctx.bridge_tenant_user_id(request)
        return await ctx.data_bridge.status(user_id)

    @app.post("/api/server/internal/data-bridge/query")
    async def internal_data_bridge_query(body: DataBridgeQueryBody, request: Request):
        user_id = ctx.bridge_tenant_user_id(request)
        result, executed_by = await ctx.data_bridge.dispatch_with_device(
            user_id, body.query, timeout=body.timeout_seconds
        )
        try:
            bridge_user = await asyncio.to_thread(ctx.accounts.get_user, user_id)
            ctx.shield.record_user_call(bridge_user.username, "datahub")
        except AccountError:
            pass
        return {"result": result, "executed_by": executed_by}

    @app.get("/api/server/local-reports")
    async def list_local_reports(
        request: Request,
        subpath: str = "",
        max_entries: int = 200,
        client_id: str | None = None,
    ):
        user = request.state.user
        if user is None:
            return gw.error("login_required", 401)
        bounded_entries = max(1, min(max_entries, 500))
        try:
            return await ctx.data_bridge.call_reports_task(
                user.id,
                "reports.list",
                {"subpath": subpath, "max_entries": bounded_entries},
                target_client_id=(client_id or "").strip() or None,
            )
        except DataBridgeError as exc:
            return gw.error(exc.code, LOCAL_REPORTS_ERROR_STATUS.get(exc.code, exc.status))

    @app.get("/api/server/local-reports/file")
    async def read_local_report_file(
        request: Request,
        path: str,
        raw: int = 0,
        client_id: str | None = None,
    ):
        user = request.state.user
        if user is None:
            return gw.error("login_required", 401)
        try:
            result = await ctx.data_bridge.call_reports_task(
                user.id,
                "reports.read",
                {"rel_path": path},
                target_client_id=(client_id or "").strip() or None,
            )
        except DataBridgeError as exc:
            return gw.error(exc.code, LOCAL_REPORTS_ERROR_STATUS.get(exc.code, exc.status))
        if raw == 1:
            if result.get("kind") == "pdf":
                b64 = result.get("content_base64")
                if not isinstance(b64, str):
                    return gw.error("invalid_bridge_result", 502)
                try:
                    pdf_bytes = base64.b64decode(b64, validate=True)
                except (ValueError, binascii.Error):
                    return gw.error("invalid_bridge_result", 502)
                return Response(
                    content=pdf_bytes,
                    media_type="application/pdf",
                    headers={
                        "Content-Disposition": "inline",
                        "X-Content-Type-Options": "nosniff",
                        "X-Frame-Options": "SAMEORIGIN",
                        "Content-Security-Policy": (
                            "default-src 'self'; object-src 'self'; frame-ancestors 'self'"
                        ),
                    },
                )
            if result.get("kind") == "markdown":
                return PlainTextResponse(
                    content=str(result.get("content") or ""),
                    media_type="text/markdown; charset=utf-8",
                    headers={
                        "Content-Disposition": "inline",
                        "X-Content-Type-Options": "nosniff",
                    },
                )
        return result
