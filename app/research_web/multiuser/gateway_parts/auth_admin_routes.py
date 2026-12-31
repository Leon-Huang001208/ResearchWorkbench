"""Entry routes (robots, FinGPT, MCP harness), authentication, account, user admin, and security routes."""

from __future__ import annotations

import asyncio
import csv
import io
import json
import math
import os
import secrets
from datetime import UTC, datetime
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, RedirectResponse
from pydantic import Field

from ..accounts import SESSION_TTL_SECONDS, AccountError
from ..collaboration_policy import utc_now_iso
from ..quota import quota_summary, resolve_user_quota_bytes
from ..runtime import RuntimeErrorSafe
from ..security import ROBOTS_TXT_BODY, _valid_ip_text
from ..share_links import ShareLinkStore
from ..sso_oauth import (
    SsoBindingStore,
    SsoOAuthError,
    SsoProviderRegistry,
    SsoStateStore,
    build_authorize_url,
    complete_sso_callback,
    issue_account_session,
    resolve_sso_credentials,
)
from ..webhook_notify import validate_webhook_url
from .context import GatewayContext, gateway_facade
from .schemas import (
    AdminAlertConfigBody,
    BatchCreateUsers,
    ChangePassword,
    CreateMCPToken,
    DiscoveryTrackingControl,
    Login,
    NewPassword,
    NewUser,
    StrictBody,
    UnbanIpBody,
    UnlockAccountBody,
    UpdateUserGovernance,
    UserStatus,
)


class SsoCallbackBody(StrictBody):
    code: str = Field(min_length=1, max_length=2048)
    state: str = Field(min_length=16, max_length=512)
    redirect_uri: str | None = Field(default=None, max_length=1024)


class OffboardUserBody(StrictBody):
    successor_user_id: str | None = Field(default=None, min_length=1, max_length=128)
    reason: str = Field(default="", max_length=256)
    transfer_private_metadata: bool = True


def _get_sso_registry(app: FastAPI) -> SsoProviderRegistry:
    existing = getattr(app.state, "sso_registry", None)
    if isinstance(existing, SsoProviderRegistry):
        return existing
    registry = SsoProviderRegistry()
    app.state.sso_registry = registry
    return registry


def _get_sso_state_store(app: FastAPI) -> SsoStateStore:
    existing = getattr(app.state, "sso_state_store", None)
    if isinstance(existing, SsoStateStore):
        return existing
    store = SsoStateStore()
    app.state.sso_state_store = store
    return store


def _get_sso_binding_store(app: FastAPI, ctx: GatewayContext) -> SsoBindingStore:
    existing = getattr(app.state, "sso_bindings", None)
    if isinstance(existing, SsoBindingStore):
        return existing
    store = SsoBindingStore(ctx.accounts.root / "shared" / "sso")
    app.state.sso_bindings = store
    return store


def _get_share_link_store_for_offboard(app: FastAPI, ctx: GatewayContext) -> ShareLinkStore:
    existing = getattr(app.state, "share_links", None)
    if isinstance(existing, ShareLinkStore):
        return existing
    store = ShareLinkStore(ctx.accounts.root / "shared" / "share-links")
    app.state.share_links = store
    return store


def _record_ownership_transfer_manifest(
    ctx: GatewayContext,
    *,
    actor_id: str,
    from_user_id: str,
    from_username: str,
    to_user_id: str,
    to_username: str,
    reason: str,
) -> dict[str, Any]:
    """Persist an append-only ownership transfer receipt for offboarded private resources."""
    reports = ctx.reports_store.list_reports(is_admin=True)
    transferred_report_ids = [
        str(item["id"])
        for item in reports
        if item.get("author_id") == from_user_id or item.get("author_username") == from_username
    ]
    watchlists = ctx.watchlists_store.list_watchlists(is_admin=True)
    transferred_watchlist_ids = [
        str(item["id"])
        for item in watchlists
        if item.get("created_by") in {from_user_id, from_username}
    ]
    transfer_record = {
        "transfer_id": f"xfr_{secrets.token_hex(10)}",
        "transferred_at": utc_now_iso(),
        "actor_id": actor_id,
        "from_user_id": from_user_id,
        "from_username": from_username,
        "to_user_id": to_user_id,
        "to_username": to_username,
        "reason": reason,
        "private_workspace_owner_transfer": {
            "workspace_id": f"personal:{from_user_id}",
            "previous_owner_id": from_user_id,
            "successor_owner_id": to_user_id,
        },
        "transferred_report_ids": transferred_report_ids,
        "transferred_watchlist_ids": transferred_watchlist_ids,
    }
    ledger_dir = ctx.accounts.root / "shared"
    ledger_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    ledger_path = ledger_dir / "ownership_transfers.jsonl"
    flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND
    fd = os.open(str(ledger_path), flags, 0o600)
    try:
        os.write(
            fd,
            (json.dumps(transfer_record, ensure_ascii=False, sort_keys=True) + "\n").encode(
                "utf-8"
            ),
        )
    finally:
        os.close(fd)
    return transfer_record


def register_entry_routes(app: FastAPI, ctx: GatewayContext) -> None:
    """Register `/robots.txt`, FinGPT OIDC endpoints, and MCP facade/harness routes."""
    gw = gateway_facade()

    @app.get("/robots.txt")
    async def robots_txt():
        return ctx.apply_extra_headers(PlainTextResponse(ROBOTS_TXT_BODY))

    if ctx.fingpt is not None:
        fingpt = ctx.fingpt

        @app.get("/.well-known/openid-configuration")
        async def fingpt_discovery():
            return await fingpt.discovery()

        @app.get("/api/server/fingpt/workspace")
        async def fingpt_workspace(request: Request):
            return await fingpt.workspace(request)

        @app.get("/api/server/fingpt/authorize")
        async def fingpt_authorize(request: Request):
            return await fingpt.authorize(request)

        @app.post("/api/server/fingpt/token")
        async def fingpt_token(request: Request):
            return await fingpt.token(request)

        @app.get("/api/server/fingpt/userinfo")
        async def fingpt_userinfo(request: Request):
            return await fingpt.userinfo(request)

    if ctx.facade is not None:
        facade = ctx.facade
        app.state.mcp_facade = facade
        app.router.routes.extend(facade.routes)

        async def _check_harness_user_policy(user_id: str) -> JSONResponse | None:
            gov = await asyncio.to_thread(ctx.accounts.get_user_governance, user_id)
            expires_at = gov.get("expires_at")
            if expires_at is not None and ctx.accounts._now() >= float(expires_at):
                return gw.error("account_expired", 403, message="账号已过期，请联系管理员续期。")
            if not gov.get("allow_mcp_harness", True):
                return gw.error("mcp_harness_disabled", 403)
            return None

        async def _handle_harness_request(request: Request, *, record_success_call: bool):
            client_ip = getattr(request.state, "client_ip", ctx.shield.resolve_client_ip(request))
            bearer_gate = ctx.shield.check_bearer_allowed(client_ip)
            if not bearer_gate.allowed:
                return ctx.shield_response(bearer_gate)
            auth_header = request.headers.get("authorization", "").strip()
            user_id: str | None = None
            username: str | None = None
            if auth_header.lower().startswith("bearer "):
                raw_pat = auth_header[7:].strip()
                try:
                    rec = await asyncio.to_thread(
                        facade.harness.tokens.verify_token,
                        raw_pat,
                        issuer=ctx.origin,
                        resource=f"{ctx.origin}/mcp/harness",
                    )
                    user_id = rec.user_id
                    await asyncio.to_thread(ctx.accounts.touch_last_active, user_id)
                    try:
                        harness_user = await asyncio.to_thread(ctx.accounts.get_user, user_id)
                        username = harness_user.username
                    except AccountError:
                        username = None
                except AccountError:
                    ctx.shield.record_bearer_failure(client_ip, path="/mcp/harness")
            rate_gate = ctx.shield.check_rate_limit(request, client_ip, user_id, username=username)
            if not rate_gate.allowed:
                return ctx.shield_response(rate_gate)
            if user_id is not None:
                denied = await _check_harness_user_policy(user_id)
                if denied is not None:
                    return denied
            response = await facade.harness.handle(request)
            if record_success_call and username is not None and response.status_code < 400:
                ctx.shield.record_user_call(username, "harness")
            return response

        @app.post("/mcp/harness")
        async def harness_mcp_post(request: Request):
            return await _handle_harness_request(request, record_success_call=True)

        @app.get("/mcp/harness")
        async def harness_mcp_get(request: Request):
            return await _handle_harness_request(request, record_success_call=False)


def register_auth_admin_routes(app: FastAPI, ctx: GatewayContext) -> None:
    """Register auth, self-service account/MCP-token, health, user governance, and security routes."""
    gw = gateway_facade()

    @app.post("/api/server/login")
    async def login(body: Login, request: Request):
        client_ip = getattr(request.state, "client_ip", ctx.shield.resolve_client_ip(request))
        login_gate = ctx.shield.check_login_allowed(client_ip, body.username)
        if not login_gate.allowed:
            return ctx.shield_response(login_gate)
        try:
            token, user = await asyncio.to_thread(
                ctx.accounts.login,
                body.username,
                body.password,
                user_agent=request.headers.get("user-agent"),
            )
        except AccountError:
            ctx.shield.record_login_result(client_ip, body.username, success=False)
            raise
        # A successful Set-Cookie replaces this browser session. Retire only its
        # previous cookie so its in-flight results cannot survive a same-user login.
        previous = request.cookies.get(gw.COOKIE)
        if previous and previous != token:
            await asyncio.to_thread(ctx.accounts.logout, previous)
        ctx.shield.record_login_result(client_ip, body.username, success=True)
        prefix = gw._forwarded_prefix(request)
        cookie_path = f"{prefix}/" if prefix else "/"
        payload = {"user": user.public()}
        if ctx.facade is not None:
            from ...mcp_facade.oauth_views import validated_login_return

            target = validated_login_return(body.return_to)
            if target:
                payload["return_to"] = target
        response = JSONResponse(payload)
        response.set_cookie(
            gw.COOKIE,
            token,
            max_age=SESSION_TTL_SECONDS,
            httponly=True,
            secure=ctx.secure,
            samesite="strict",
            path=cookie_path,
        )
        gw.log.info("multiuser_login", user_id=user.id)
        return response

    @app.post("/api/server/logout")
    async def logout(request: Request):
        await asyncio.to_thread(ctx.accounts.logout, request.cookies.get(gw.COOKIE, ""))
        prefix = gw._forwarded_prefix(request)
        cookie_path = f"{prefix}/" if prefix else "/"
        doc_cookie_path = gw._with_prefix(prefix, gw.DOCUMENT_PREFIX)
        response = JSONResponse({"ok": True})
        response.delete_cookie(
            gw.COOKIE, path=cookie_path, secure=ctx.secure, httponly=True, samesite="strict"
        )
        response.delete_cookie(
            gw.DOCUMENT_COOKIE,
            path=doc_cookie_path,
            secure=ctx.secure,
            httponly=True,
            samesite="lax",
        )
        return response

    @app.get("/api/server/sso/providers")
    async def sso_list_providers():
        registry = _get_sso_registry(app)
        keyring_backend = getattr(app.state, "sso_keyring", None)
        environ_override = getattr(app.state, "sso_environ", None)
        items = registry.list_providers(
            keyring_backend=keyring_backend,
            environ=environ_override,
        )
        return {
            "enabled": any(bool(item.get("configured")) for item in items),
            "providers": items,
        }

    @app.get("/api/server/sso/{provider_id}/authorize")
    async def sso_authorize(
        provider_id: str,
        request: Request,
        redirect_uri: str | None = None,
        return_to: str = "/",
        redirect: bool = False,
    ):
        registry = _get_sso_registry(app)
        state_store = _get_sso_state_store(app)
        keyring_backend = getattr(app.state, "sso_keyring", None)
        environ_override = getattr(app.state, "sso_environ", None)
        spec = registry.get_provider(provider_id)
        cid, csec = resolve_sso_credentials(
            spec, keyring_backend=keyring_backend, environ=environ_override
        )
        if not cid or not csec or not spec.authorize_url.strip():
            raise SsoOAuthError(
                f"SSO 提供方 {spec.provider_id} 尚未启用或未配置完整凭据",
                "sso_not_configured",
                503,
            )
        prefix = gw._forwarded_prefix(request)
        default_callback = f"{ctx.origin}{prefix}/api/server/sso/{spec.provider_id}/callback"
        resolved_redirect = (redirect_uri or default_callback).strip()
        auth_req = build_authorize_url(
            spec,
            redirect_uri=resolved_redirect,
            client_id=cid,
            state_store=state_store,
            registry=registry,
            keyring_backend=keyring_backend,
            environ=environ_override,
            return_to=return_to,
        )
        if redirect:
            return RedirectResponse(
                auth_req.authorize_url,
                status_code=302,
                headers={"Cache-Control": "no-store"},
            )
        return JSONResponse(
            {
                "ok": True,
                "provider_id": auth_req.provider_id,
                "authorize_url": auth_req.authorize_url,
                "state": auth_req.state,
                "code_challenge": auth_req.code_challenge,
                "code_challenge_method": auth_req.code_challenge_method,
                "redirect_uri": auth_req.redirect_uri,
                "return_to": auth_req.return_to,
                "expires_at": auth_req.expires_at,
            },
            headers={"Cache-Control": "no-store"},
        )

    async def _handle_sso_callback(
        provider_id: str,
        request: Request,
        *,
        code: str,
        state: str,
        redirect_uri: str | None = None,
        idp_error: str | None = None,
    ) -> JSONResponse:
        if idp_error:
            raise SsoOAuthError("企业身份提供方拒绝了本次授权", "sso_idp_error", 400)
        registry = _get_sso_registry(app)
        state_store = _get_sso_state_store(app)
        binding_store = _get_sso_binding_store(app, ctx)
        keyring_backend = getattr(app.state, "sso_keyring", None)
        environ_override = getattr(app.state, "sso_environ", None)
        identity_resolver = getattr(app.state, "sso_identity_resolver", None)
        allowed_domains = getattr(app.state, "sso_allowed_domains", None)
        auto_provision = bool(
            getattr(
                app.state,
                "sso_auto_provision",
                os.environ.get("RWB_SSO_AUTO_PROVISION", "").strip().lower()
                in {"1", "true", "yes"},
            )
        )
        outcome = await asyncio.to_thread(
            complete_sso_callback,
            provider_id=provider_id,
            code=code,
            state=state,
            state_store=state_store,
            registry=registry,
            keyring_backend=keyring_backend,
            environ=environ_override,
            expected_redirect_uri=redirect_uri,
            account_store=ctx.accounts,
            binding_store=binding_store,
            allowed_domains=allowed_domains,
            auto_provision=auto_provision,
            identity_resolver=identity_resolver,
        )
        mapping = outcome.mapping
        if mapping.status not in {"linked", "provisioned"} or not mapping.account_id:
            return JSONResponse(
                {
                    "ok": False,
                    "authenticated": False,
                    "provider_id": outcome.provider_id,
                    "status": mapping.status,
                    "suggested_username": mapping.username,
                    "email": mapping.email,
                },
                status_code=202,
                headers={"Cache-Control": "no-store"},
            )

        token, account = await asyncio.to_thread(
            issue_account_session,
            ctx.accounts,
            mapping.account_id,
            user_agent=request.headers.get("user-agent"),
            device_label=f"SSO · {outcome.provider_id}",
        )
        previous = request.cookies.get(gw.COOKIE)
        if previous and previous != token:
            await asyncio.to_thread(ctx.accounts.logout, previous)
        prefix = gw._forwarded_prefix(request)
        cookie_path = f"{prefix}/" if prefix else "/"
        response = JSONResponse(
            {
                "ok": True,
                "authenticated": True,
                "provider_id": outcome.provider_id,
                "status": mapping.status,
                "matched_by": mapping.matched_by,
                "return_to": outcome.return_to,
                "user": account.public(),
            },
            headers={"Cache-Control": "no-store"},
        )
        response.set_cookie(
            gw.COOKIE,
            token,
            max_age=SESSION_TTL_SECONDS,
            httponly=True,
            secure=ctx.secure,
            samesite="strict",
            path=cookie_path,
        )
        return response

    @app.get("/api/server/sso/{provider_id}/callback")
    async def sso_callback_get(
        provider_id: str,
        request: Request,
        code: str = "",
        state: str = "",
        redirect_uri: str | None = None,
        error: str | None = None,
    ):
        return await _handle_sso_callback(
            provider_id,
            request,
            code=code,
            state=state,
            redirect_uri=redirect_uri,
            idp_error=error,
        )

    @app.post("/api/server/sso/{provider_id}/callback")
    async def sso_callback_post(
        provider_id: str,
        body: SsoCallbackBody,
        request: Request,
    ):
        return await _handle_sso_callback(
            provider_id,
            request,
            code=body.code,
            state=body.state,
            redirect_uri=body.redirect_uri,
        )

    @app.get("/api/server/me")
    async def me(request: Request):
        active_sessions = await asyncio.to_thread(
            ctx.accounts.active_session_count, request.state.user.id
        )
        gov = await asyncio.to_thread(ctx.accounts.get_user_governance, request.state.user.id)
        used_bytes = await asyncio.to_thread(ctx.user_storage_bytes, request.state.user.id)
        quota_bytes = resolve_user_quota_bytes(gov.get("quota_bytes"))
        q_summary = quota_summary(used_bytes, quota_bytes)
        return {
            "fingpt_workspace": ctx.fingpt is not None,
            "user": {
                **request.state.user.public(),
                **({"mcp_readonly_enabled": True} if ctx.facade is not None else {}),
            },
            "email": gov["email"],
            "user_group": gov.get("user_group"),
            "must_change_password": bool(gov.get("must_change_password", False)),
            "primary": request.state.user.id == ctx.resolve_primary_user_id(),
            "valuation_session": gw._valuation_session(gw._session_token(request)),
            "active_sessions": active_sessions,
            **q_summary,
            "permissions": {
                "allow_mcp_harness": bool(gov.get("allow_mcp_harness", True)),
                "allow_custom_models": bool(gov.get("allow_custom_models", True)),
                "expires_at": gov.get("expires_at"),
            },
        }

    @app.post("/api/server/me/password")
    async def change_own_password(body: ChangePassword, request: Request):
        if request.state.user is None:
            return gw.error("login_required", 401)
        revoked = await asyncio.to_thread(
            ctx.accounts.change_password,
            request.state.user.id,
            body.current_password,
            body.new_password,
            keep_token=request.cookies.get(gw.COOKIE, ""),
        )
        return {"ok": True, "revoked_sessions": revoked}

    @app.get("/api/server/me/sessions")
    async def list_own_sessions(request: Request):
        if request.state.user is None:
            return gw.error("login_required", 401)
        items = await asyncio.to_thread(
            ctx.accounts.list_sessions,
            request.state.user.id,
            current_token=request.cookies.get(gw.COOKIE, ""),
        )
        return {"items": items, "active_sessions": len(items)}

    @app.delete("/api/server/me/sessions/{session_id}")
    async def revoke_own_session(session_id: str, request: Request):
        if request.state.user is None:
            return gw.error("login_required", 401)
        await asyncio.to_thread(
            ctx.accounts.revoke_session,
            request.state.user.id,
            session_id,
            current_token=request.cookies.get(gw.COOKIE, ""),
        )
        active_sessions = await asyncio.to_thread(
            ctx.accounts.active_session_count, request.state.user.id
        )
        return {"ok": True, "active_sessions": active_sessions}

    @app.post("/api/server/me/sessions/revoke-others")
    async def revoke_other_sessions(request: Request):
        if request.state.user is None:
            return gw.error("login_required", 401)
        revoked = await asyncio.to_thread(
            ctx.accounts.revoke_other_sessions,
            request.state.user.id,
            request.cookies.get(gw.COOKIE, ""),
        )
        active_sessions = await asyncio.to_thread(
            ctx.accounts.active_session_count, request.state.user.id
        )
        return {"ok": True, "revoked": revoked, "active_sessions": active_sessions}

    @app.get("/api/server/me/mcp-tokens")
    async def list_own_mcp_tokens(request: Request):
        if ctx.facade is None:
            return gw.error("mcp_disabled", 404)
        if request.state.user is None:
            return gw.error("login_required", 401)
        items = await asyncio.to_thread(
            ctx.facade.harness.tokens.list_tokens, request.state.user.id
        )
        gov = await asyncio.to_thread(ctx.accounts.get_user_governance, request.state.user.id)
        conn = await asyncio.to_thread(
            ctx.facade.harness.tokens.connectivity_summary, request.state.user.id
        )
        return {
            "items": [item.public() for item in items],
            "allowed": bool(gov.get("allow_mcp_harness", True)),
            "endpoint_url": f"{ctx.request_public_base(request)}/mcp/harness",
            "last_connected_at": conn["last_connected_at"],
            "last_client_hint": conn["last_client_hint"],
        }

    @app.post("/api/server/me/mcp-tokens", status_code=201)
    async def create_own_mcp_token(body: CreateMCPToken, request: Request):
        if ctx.facade is None:
            return gw.error("mcp_disabled", 404)
        if request.state.user is None:
            return gw.error("login_required", 401)
        gov = await asyncio.to_thread(ctx.accounts.get_user_governance, request.state.user.id)
        if gov.get("must_change_password"):
            return gw.error(
                "password_change_required",
                403,
                message="首次登录请先修改初始密码后再继续使用。",
            )
        raw, info = await asyncio.to_thread(
            ctx.facade.harness.tokens.create_token,
            request.state.user.id,
            label=body.label,
            ttl_days=body.ttl_days,
        )
        return {"token": raw, "item": info.public()}

    @app.delete("/api/server/me/mcp-tokens/{token_id}")
    async def revoke_own_mcp_token(token_id: str, request: Request):
        if ctx.facade is None:
            return gw.error("mcp_disabled", 404)
        if request.state.user is None:
            return gw.error("login_required", 401)
        await asyncio.to_thread(
            ctx.facade.harness.tokens.revoke_token, request.state.user.id, token_id
        )
        return {"ok": True}

    @app.get("/api/server/users/{user_id}/mcp-tokens")
    async def admin_list_mcp_tokens(user_id: str, request: Request):
        ctx.admin(request)
        if ctx.facade is None:
            return gw.error("mcp_disabled", 404)
        items = await asyncio.to_thread(ctx.facade.harness.tokens.list_tokens, user_id)
        return {"items": [item.public() for item in items]}

    @app.post("/api/server/users/{user_id}/mcp-tokens", status_code=201)
    async def admin_create_mcp_token(user_id: str, body: CreateMCPToken, request: Request):
        ctx.admin(request)
        if ctx.facade is None:
            return gw.error("mcp_disabled", 404)
        raw, info = await asyncio.to_thread(
            ctx.facade.harness.tokens.create_token,
            user_id,
            label=body.label,
            ttl_days=body.ttl_days,
        )
        return {"token": raw, "item": info.public()}

    @app.post("/api/server/users/{user_id}/mcp-tokens/revoke-all")
    async def admin_revoke_all_mcp_tokens(user_id: str, request: Request):
        ctx.admin(request)
        if ctx.facade is None:
            return gw.error("mcp_disabled", 404)
        revoked = await asyncio.to_thread(ctx.facade.harness.tokens.revoke_all_tokens, user_id)
        return {"ok": True, "revoked": revoked}

    @app.delete("/api/server/users/{user_id}/mcp-tokens/{token_id}")
    async def admin_revoke_mcp_token(user_id: str, token_id: str, request: Request):
        ctx.admin(request)
        if ctx.facade is None:
            return gw.error("mcp_disabled", 404)
        await asyncio.to_thread(ctx.facade.harness.tokens.revoke_token, user_id, token_id)
        return {"ok": True}

    @app.get("/api/server/health")
    async def health():
        if hasattr(ctx.pool, "health"):
            try:
                value = await ctx.pool.health()
                if (
                    getattr(ctx.pool, "deployment_path", None) is not None
                    or getattr(ctx.pool, "deploy_journal_path", None) is not None
                ):
                    value["deployment_fenced"] = ctx.deployment_fenced()
                return {**value, "mcp_readonly_enabled": ctx.facade is not None}
            except RuntimeErrorSafe as exc:
                return gw.error(exc.code, exc.status)
        payload = {
            "status": "ready",
            "runtime": "not_started_by_health",
            "execution_mode": (
                "external"
                if getattr(getattr(ctx.pool, "config", None), "service_only", False)
                else "embedded"
            ),
            "mcp_readonly_enabled": ctx.facade is not None,
        }
        if ctx.gateway_revision is not None:
            payload["revision"] = ctx.gateway_revision
        return payload

    @app.get("/api/server/users")
    async def users(request: Request):
        ctx.admin(request)
        user_list = await asyncio.to_thread(ctx.accounts.list_users)
        gov_map = await asyncio.to_thread(ctx.accounts.list_governance_map)
        session_counts = await asyncio.to_thread(ctx.accounts.active_session_counts)
        token_counts = (
            await asyncio.to_thread(ctx.facade.harness.tokens.active_token_counts)
            if ctx.facade is not None
            else {}
        )
        snap_getter = getattr(ctx.pool, "runtime_snapshots", None)
        snapshots = snap_getter() if callable(snap_getter) else {}
        primary_user_id = ctx.resolve_primary_user_id()
        max_instances = ctx.resolve_max_instances()

        enriched_items = []
        for u in user_list:
            gov = gov_map.get(u.id, {})
            snap = snapshots.get(u.id, {})
            runtime_status = snap.get("runtime_status", "stopped")
            bridge_raw = await ctx.data_bridge.status(u.id)
            bridge_online = bool(bridge_raw.get("connected"))
            bridge_sources = list(bridge_raw.get("sources") or [])
            storage_bytes = await asyncio.to_thread(ctx.user_storage_bytes, u.id)
            quota_bytes = resolve_user_quota_bytes(gov.get("quota_bytes"))
            q_summary = quota_summary(storage_bytes, quota_bytes)
            enriched_items.append(
                {
                    **u.public(),
                    "email": gov.get("email"),
                    "primary": u.id == primary_user_id,
                    "active_sessions": session_counts.get(u.id, 0),
                    "mcp_tokens_count": token_counts.get(u.id, 0),
                    "last_active_at": gov.get("last_active_at"),
                    "runtime_status": runtime_status,
                    "data_bridge": {
                        "online": bridge_online,
                        "connected": bridge_online,
                        "device_count": int(bridge_raw.get("device_count", 0)),
                        "platform": bridge_raw.get("host_platform"),
                        "sources_count": len(bridge_sources),
                        "sources": bridge_sources,
                        "reports_mounted": bool(bridge_raw.get("reports_mounted")),
                        "reports_root_name": bridge_raw.get("reports_root_name"),
                    },
                    "storage_bytes": storage_bytes,
                    "quota_bytes": quota_bytes,
                    "quota_status": q_summary["quota_status"],
                    "allow_mcp_harness": gov.get("allow_mcp_harness", True),
                    "allow_custom_models": gov.get("allow_custom_models", True),
                    "expires_at": gov.get("expires_at"),
                    "user_group": gov.get("user_group"),
                    "must_change_password": bool(gov.get("must_change_password", False)),
                }
            )

        running_count = sum(1 for item in enriched_items if item["runtime_status"] == "running")
        hibernated_count = sum(
            1 for item in enriched_items if item["runtime_status"] == "hibernated"
        )
        bridge_online_count = sum(1 for item in enriched_items if item["data_bridge"]["online"])
        cfg = getattr(ctx.pool, "config", None) or getattr(
            getattr(ctx.pool, "private_pool", None), "config", None
        )
        additional_max = ctx.resolve_additional_max_instances()
        pool_payload: dict[str, Any] = {
            "running_count": running_count,
            "hibernated_count": hibernated_count,
            "max_instances": max_instances,
            "bridge_online_count": bridge_online_count,
        }
        if additional_max is not None:
            pool_payload["primary_resident"] = primary_user_id is not None
            pool_payload["additional_max_instances"] = additional_max
        if hasattr(cfg, "idle_timeout_seconds"):
            pool_payload["idle_timeout_seconds"] = getattr(cfg, "idle_timeout_seconds", None)
        if hasattr(cfg, "evict_lru_on_capacity"):
            pool_payload["lru_evict"] = bool(getattr(cfg, "evict_lru_on_capacity", False))
        return {
            "items": enriched_items,
            "primary_user_id": primary_user_id,
            "pool": pool_payload,
        }

    @app.get("/api/server/discovery-tracking-status")
    async def discovery_tracking_status(request: Request):
        private_pool = getattr(ctx.pool, "private_pool", ctx.pool)
        user_id = request.state.user.id
        if user_id == getattr(ctx.pool, "primary_user_id", None):
            return {"status": "resident_owned"}
        return getattr(private_pool, "discovery_restoration", {}).get(
            user_id, {"status": "not_required"}
        )

    @app.post("/api/server/discovery-tracking/control")
    async def discovery_tracking_control(body: DiscoveryTrackingControl, request: Request):
        user = ctx.admin(request)
        if request.headers.get("X-Research-User-Action") != "?1":
            return gw.error("discovery_tracking_control_not_admitted", 403)
        primary_user_id = getattr(ctx.pool, "primary_user_id", None)
        target_user_id = body.target_user_id or user.id
        if body.target_user_id is not None and body.target_user_id != primary_user_id:
            await asyncio.to_thread(ctx.accounts.get_user, target_user_id)
        checked_at = datetime.now(UTC).isoformat()
        if primary_user_id is not None and target_user_id == primary_user_id:
            if body.action in {"pause", "resume"}:
                gw.log.warning(
                    "discovery_tracking_resident_protected",
                    action=body.action,
                    target_user_id=target_user_id,
                )
                return JSONResponse(
                    {
                        "error": {
                            "code": "resident_discovery_protected",
                            "message": "主实例（3081/8088）发现追踪由宿主常驻服务管理，受保护不可在 Web 端暂停或恢复",
                        }
                    },
                    status_code=409,
                )
            gw.log.info("discovery_tracking_controlled", action=body.action, scope="resident_owned")
            return {
                "ok": True,
                "action": body.action,
                "target_user_id": target_user_id,
                "status": "resident_owned",
                "controlled": True,
                "paused": False,
                "checked_at": checked_at,
            }
        private_pool = getattr(ctx.pool, "private_pool", ctx.pool)
        paused_map = getattr(private_pool, "discovery_tracking_paused", None)
        if not isinstance(paused_map, dict):
            paused_map = {}
            private_pool.discovery_tracking_paused = paused_map
        restoration = getattr(private_pool, "discovery_restoration", None)
        if not isinstance(restoration, dict):
            restoration = {}
            private_pool.discovery_restoration = restoration
        current = dict(restoration.get(target_user_id) or {"status": "not_required"})
        if body.action == "pause":
            paused_map[target_user_id] = True
            status_value = "paused"
            restoration[target_user_id] = {
                **current,
                "status": status_value,
                "paused": True,
                "checked_at": checked_at,
            }
            paused = True
        elif body.action == "resume":
            paused_map[target_user_id] = False
            status_value = (
                "restored"
                if current.get("status") in {"paused", "restored"}
                else current.get("status", "not_required")
            )
            restoration[target_user_id] = {
                **current,
                "status": status_value,
                "paused": False,
                "checked_at": checked_at,
            }
            paused = False
        else:
            paused = bool(paused_map.get(target_user_id, current.get("status") == "paused"))
            status_value = "paused" if paused else current.get("status", "not_required")
        gw.log.info(
            "discovery_tracking_controlled",
            action=body.action,
            target_user_id=target_user_id,
            paused=paused,
        )
        return {
            "ok": True,
            "action": body.action,
            "target_user_id": target_user_id,
            "status": status_value,
            "paused": paused,
            "checked_at": checked_at,
        }

    @app.post("/api/server/users", status_code=201)
    async def create_user(body: NewUser, request: Request):
        ctx.admin(request)
        user = await asyncio.to_thread(
            ctx.accounts.create_user,
            body.username,
            body.password,
            body.role,
            email=body.email,
            must_change_password=body.must_change_password,
        )
        return {"user": user.public()}

    @app.post("/api/server/users/batch")
    async def batch_create_users(body: BatchCreateUsers, request: Request):
        ctx.admin(request)
        has_items = body.items is not None
        has_csv = body.csv_text is not None
        if has_items == has_csv:
            return gw.error("invalid_request", 400)
        rows_to_create: list[tuple[int, str, str | None, str, str | None]] = []
        if has_items:
            assert body.items is not None
            if len(body.items) > 100:
                return gw.error("batch_limit_exceeded", 400)
            for idx, item in enumerate(body.items, start=1):
                clean_email = item.email.strip() if isinstance(item.email, str) else None
                if clean_email == "":
                    clean_email = None
                clean_role = (item.role or "user").strip() or "user"
                clean_pw = item.password if item.password else None
                rows_to_create.append(
                    (idx, item.username.strip(), clean_email, clean_role, clean_pw)
                )
        else:
            assert body.csv_text is not None
            raw_lines = [
                (idx, line.strip())
                for idx, line in enumerate(body.csv_text.splitlines(), start=1)
                if line.strip() and not line.strip().startswith("#")
            ]
            if raw_lines:
                first_cols = next(csv.reader([raw_lines[0][1]]))
                if first_cols and first_cols[0].strip().lower() == "username":
                    raw_lines = raw_lines[1:]
            if len(raw_lines) > 100:
                return gw.error("batch_limit_exceeded", 400)
            for idx, line in raw_lines:
                cols = next(csv.reader(io.StringIO(line)))
                if not cols or len(cols) > 4:
                    rows_to_create.append((idx, "", None, "user", "__INVALID_CSV_COLS__"))
                    continue
                uname = cols[0].strip()
                uemail = cols[1].strip() if len(cols) >= 2 and cols[1].strip() else None
                urole = cols[2].strip() if len(cols) >= 3 and cols[2].strip() else "user"
                upw = cols[3].strip() if len(cols) >= 4 and cols[3].strip() else None
                rows_to_create.append((idx, uname, uemail, urole, upw))

        created: list[dict[str, Any]] = []
        errors: list[dict[str, Any]] = []
        for line_no, uname, uemail, urole, upw in rows_to_create:
            if upw == "__INVALID_CSV_COLS__":
                errors.append({"line": line_no, "username": uname, "error": "invalid_csv_columns"})
                continue
            temp_pw = upw if upw is not None else secrets.token_urlsafe(12)
            try:
                acc = await asyncio.to_thread(
                    ctx.accounts.create_user,
                    uname,
                    temp_pw,
                    urole,
                    email=uemail,
                    must_change_password=body.must_change_password,
                )
            except AccountError as exc:
                errors.append({"line": line_no, "username": uname, "error": exc.code})
                continue
            created.append(
                {
                    "id": acc.id,
                    "username": acc.username,
                    "email": acc.email,
                    "role": acc.role,
                    "temporary_password": temp_pw,
                }
            )
        gw.log.info(
            "multiuser_batch_users_processed",
            created_count=len(created),
            error_count=len(errors),
        )
        return {"created": created, "errors": errors}

    @app.patch("/api/server/users/{user_id}")
    async def set_enabled(user_id: str, body: UserStatus, request: Request):
        ctx.admin(request)
        has_enabled = "enabled" in body.model_fields_set
        has_email = "email" in body.model_fields_set
        if not has_enabled and not has_email:
            return gw.error("invalid_request", 400)
        if has_enabled:
            if body.enabled is None:
                raise AccountError("invalid_enabled")
            if not body.enabled and user_id == ctx.resolve_primary_user_id():
                raise AccountError("primary_account_protected", 409)
        user = None
        if has_email:
            email_val = body.email.strip() if isinstance(body.email, str) else None
            if email_val == "":
                email_val = None
            user = await asyncio.to_thread(ctx.accounts.set_email, user_id, email_val)
        if has_enabled:
            assert body.enabled is not None
            user = await asyncio.to_thread(ctx.accounts.set_enabled, user_id, body.enabled)
            if not user.enabled:
                await ctx.pool.stop(user.id)
        assert user is not None
        return {"user": user.public()}

    @app.post("/api/server/users/{user_id}/force-logout")
    async def force_logout(user_id: str, request: Request):
        actor = ctx.admin(request)
        if user_id == actor.id:
            raise AccountError("cannot_force_logout_self", 409)
        revoked = await asyncio.to_thread(ctx.accounts.revoke_all_sessions, user_id)
        return {"ok": True, "revoked_sessions": revoked}

    @app.post("/api/server/users/{user_id}/password")
    async def reset_password(user_id: str, body: NewPassword, request: Request):
        ctx.admin(request)
        await asyncio.to_thread(
            ctx.accounts.reset_password,
            user_id,
            body.password,
            must_change_password=body.must_change_password,
        )
        return {"ok": True}

    @app.post("/api/server/users/{user_id}/stop")
    async def stop_user(user_id: str, request: Request):
        ctx.admin(request)
        user = await asyncio.to_thread(ctx.accounts.get_user, user_id)
        await ctx.pool.stop(user.id)
        return {"ok": True}

    @app.post("/api/server/users/{user_id}/hibernate")
    async def hibernate_user_route(user_id: str, request: Request):
        ctx.admin(request)
        user = await asyncio.to_thread(ctx.accounts.get_user, user_id)
        hibernate = getattr(ctx.pool, "hibernate_user", None)
        if callable(hibernate):
            try:
                result = await hibernate(user.id)
            except RuntimeErrorSafe as exc:
                return gw.error(exc.code, exc.status)
        else:
            await ctx.pool.stop(user.id)
            result = {"ok": True, "user_id": user.id, "runtime_status": "hibernated"}
        snap_getter = getattr(ctx.pool, "runtime_snapshots", None)
        snapshots = snap_getter() if callable(snap_getter) else {}
        snap = snapshots.get(
            user.id,
            {
                "runtime_status": result.get("runtime_status", "hibernated"),
                "active_requests": 0,
                "last_used_at": None,
                "idle_seconds": None,
            },
        )
        return {**result, "snapshot": snap}

    @app.patch("/api/server/users/{user_id}/governance")
    async def update_user_governance_route(
        user_id: str, body: UpdateUserGovernance, request: Request
    ):
        ctx.admin(request)
        if not body.model_fields_set:
            return gw.error("invalid_request", 400)
        if "quota_mb" in body.model_fields_set and body.quota_mb is None:
            return gw.error("invalid_request", 422)
        if "allow_mcp_harness" in body.model_fields_set and body.allow_mcp_harness is None:
            return gw.error("invalid_request", 422)
        if "allow_custom_models" in body.model_fields_set and body.allow_custom_models is None:
            return gw.error("invalid_request", 422)
        update_expires_at = "expires_at" in body.model_fields_set
        if (
            update_expires_at
            and body.expires_at is not None
            and (
                type(body.expires_at) is bool
                or not math.isfinite(body.expires_at)
                or body.expires_at <= 0
            )
        ):
            return gw.error("invalid_request", 422)
        primary_user_id = ctx.resolve_primary_user_id()
        if (
            primary_user_id is not None
            and user_id == primary_user_id
            and (
                body.allow_mcp_harness is False
                or (update_expires_at and body.expires_at is not None)
            )
        ):
            return gw.error("primary_account_protected", 400)

        gov_kwargs: dict[str, Any] = {}
        if "quota_mb" in body.model_fields_set:
            assert body.quota_mb is not None
            gov_kwargs["quota_bytes"] = int(body.quota_mb) * 1024 * 1024
        if "allow_mcp_harness" in body.model_fields_set:
            gov_kwargs["allow_mcp_harness"] = body.allow_mcp_harness
        if "allow_custom_models" in body.model_fields_set:
            gov_kwargs["allow_custom_models"] = body.allow_custom_models
        if update_expires_at:
            gov_kwargs["expires_at"] = body.expires_at
        if "user_group" in body.model_fields_set:
            gov_kwargs["user_group"] = body.user_group
        if "must_change_password" in body.model_fields_set:
            gov_kwargs["must_change_password"] = body.must_change_password
        gov = await asyncio.to_thread(ctx.accounts.update_user_governance, user_id, **gov_kwargs)
        used_bytes = await asyncio.to_thread(ctx.user_storage_bytes, user_id)
        quota_bytes = resolve_user_quota_bytes(gov.get("quota_bytes"))
        q_summary = quota_summary(used_bytes, quota_bytes)
        gw.log.info("multiuser_user_governance_updated", target_user_id=user_id)
        return {
            "ok": True,
            "user_id": user_id,
            **gov,
            "quota_bytes": quota_bytes,
            "quota_mb": round(quota_bytes / (1024 * 1024)),
            **q_summary,
        }

    @app.post("/api/server/users/{user_id}/offboard")
    async def offboard_user_route(user_id: str, body: OffboardUserBody, request: Request):
        actor = ctx.admin(request)
        primary_user_id = ctx.resolve_primary_user_id()
        target = await asyncio.to_thread(ctx.accounts.get_user, user_id)
        successor_username: str | None = None
        if body.successor_user_id is not None:
            successor_account = await asyncio.to_thread(
                ctx.accounts.get_user, body.successor_user_id
            )
            successor_username = successor_account.username

        def _handover_private_metadata(from_uid: str, to_uid: str) -> dict[str, Any]:
            if not body.transfer_private_metadata:
                return {"skipped": True}
            return _record_ownership_transfer_manifest(
                ctx,
                actor_id=actor.id,
                from_user_id=from_uid,
                from_username=target.username,
                to_user_id=to_uid,
                to_username=successor_username or to_uid,
                reason=body.reason,
            )

        result = await asyncio.to_thread(
            ctx.accounts.offboard_user,
            actor.id,
            user_id,
            successor_user_id=body.successor_user_id,
            reason=body.reason,
            primary_user_id=primary_user_id,
            resource_handover=(
                _handover_private_metadata if body.successor_user_id is not None else None
            ),
        )
        await ctx.pool.stop(user_id)
        await ctx.data_bridge.disconnect(user_id)
        ctx.quota_tracker.invalidate(user_id)
        if ctx.facade is not None:
            await asyncio.to_thread(ctx.facade.harness.tokens.revoke_all_tokens, user_id)
        share_store = _get_share_link_store_for_offboard(app, ctx)
        share_revocation = await asyncio.to_thread(
            share_store.revoke_links_for_creators,
            [target.id, target.username],
            revoked_by=actor.id,
            reason=body.reason or "account_offboarded",
        )
        sso_bindings = _get_sso_binding_store(app, ctx)
        revoked_sso_bindings = await asyncio.to_thread(
            sso_bindings.delete_bindings_for_account, target.id
        )
        gw.log.info(
            "multiuser_user_offboarded_via_gateway",
            target_user_id=user_id,
            actor_id=actor.id,
            revoked_share_links=share_revocation["revoked_count"],
            revoked_sso_bindings=revoked_sso_bindings,
        )
        return {
            "ok": True,
            **result,
            "revoked_share_links": share_revocation,
            "revoked_sso_bindings": revoked_sso_bindings,
        }

    @app.get("/api/server/users/{user_id}/audit-log")
    async def user_audit_log(user_id: str, request: Request, limit: int = 100):
        ctx.admin(request)
        items = await asyncio.to_thread(
            ctx.accounts.list_audit_events,
            target_user_id=user_id,
            limit=max(1, min(int(limit), 500)),
        )
        return {"user_id": user_id, "items": items}

    @app.delete("/api/server/users/{user_id}")
    async def delete_user(user_id: str, request: Request):
        actor = ctx.admin(request)
        primary_user_id = ctx.resolve_primary_user_id()
        if user_id == actor.id:
            raise AccountError("cannot_delete_self", 409)
        if primary_user_id is not None and user_id == primary_user_id:
            raise AccountError("cannot_delete_primary", 409)
        target = await asyncio.to_thread(ctx.accounts.get_user, user_id)
        if target.role == "admin" and target.enabled:
            all_users = await asyncio.to_thread(ctx.accounts.list_users)
            if sum(1 for u in all_users if u.role == "admin" and u.enabled) <= 1:
                raise AccountError("last_active_admin", 409)
        await ctx.pool.stop(user_id)
        await ctx.data_bridge.disconnect(user_id)
        ctx.quota_tracker.invalidate(user_id)
        if ctx.facade is not None:
            await asyncio.to_thread(ctx.facade.harness.tokens.revoke_all_tokens, user_id)
        await asyncio.to_thread(
            ctx.accounts.delete_user, user_id, actor.id, primary_user_id=primary_user_id
        )
        return {"deleted": True, "id": user_id}

    @app.get("/api/server/security/overview")
    async def security_overview(request: Request, limit: int = 100):
        ctx.admin(request)
        bounded = max(1, min(limit, 500))
        return ctx.shield.snapshot(limit=bounded)

    @app.post("/api/server/security/unban-ip")
    async def security_unban_ip(body: UnbanIpBody, request: Request):
        ctx.admin(request)
        raw_ip = body.ip.strip()
        if not raw_ip or any(ch.isspace() or ord(ch) < 32 for ch in raw_ip):
            return gw.error("invalid_request", 422)
        target_ip = _valid_ip_text(raw_ip) or raw_ip
        unbanned = ctx.shield.unban_ip(target_ip)
        snap = ctx.shield.snapshot(limit=1)
        return {
            "ok": True,
            "unbanned": unbanned,
            "ip": target_ip,
            "summary": snap["summary"],
        }

    @app.post("/api/server/security/unlock-account")
    async def security_unlock_account(body: UnlockAccountBody, request: Request):
        ctx.admin(request)
        username = body.username.strip()
        if not username or any(ord(ch) < 32 for ch in username):
            return gw.error("invalid_request", 422)
        shield_unlocked = ctx.shield.unlock_account(username)
        clear_fn = getattr(ctx.accounts, "clear_login_failures", None)
        db_cleared = await asyncio.to_thread(clear_fn, username) if callable(clear_fn) else 0
        snap = ctx.shield.snapshot(limit=1)
        return {
            "ok": True,
            "unlocked": bool(shield_unlocked or db_cleared > 0),
            "shield_unlocked": bool(shield_unlocked),
            "db_cleared": int(db_cleared),
            "username": username.lower(),
            "summary": snap["summary"],
        }

    @app.get("/api/server/security/alerts")
    async def security_alerts_get(request: Request):
        ctx.admin(request)
        state = ctx.alert_notifier.get_public_state()
        now_ts = ctx.accounts._now()
        expiring_soon: list[dict[str, Any]] = []
        try:
            all_users = await asyncio.to_thread(ctx.accounts.list_users)
            gov_map = await asyncio.to_thread(ctx.accounts.list_governance_map)
            for u in all_users:
                exp = (gov_map.get(u.id) or {}).get("expires_at")
                if exp is not None and now_ts < float(exp) <= now_ts + 3 * 86400:
                    expiring_soon.append({"username": u.username, "expires_at": float(exp)})
        except Exception:  # noqa: BLE001
            expiring_soon = []
        return {**state, "expiring_soon": expiring_soon}

    @app.put("/api/server/security/alerts")
    async def security_alerts_put(body: AdminAlertConfigBody, request: Request):
        ctx.admin(request)
        if not body.clear_webhook and body.webhook_url is not None and body.webhook_url.strip():
            validate_webhook_url(body.webhook_url, resolve_dns=False)
        try:
            updated = await asyncio.to_thread(
                ctx.alert_notifier.update_config,
                enabled=body.enabled,
                provider=body.provider,
                webhook_url=body.webhook_url,
                clear_webhook=body.clear_webhook,
                cooldown_seconds=body.cooldown_seconds,
                events=body.events,
            )
        except ValueError as exc:
            return gw.error(str(exc), 422)
        return {"ok": True, "config": updated}

    @app.post("/api/server/security/alerts/test")
    async def security_alerts_test(request: Request):
        ctx.admin(request)
        res = await asyncio.to_thread(ctx.alert_notifier.send_test)
        if not res.get("sent"):
            code = str(res.get("reason") or res.get("status") or "alert_delivery_failed")
            return gw.error(code, 400 if code == "webhook_not_configured" else 502)
        return {"ok": True, **res}
