"""Team-shared templates, watchlists, reports, share links, and webhook notification routes."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from pydantic import Field

from ..data_bridge import LOCAL_REPORTS_ERROR_STATUS, DataBridgeError
from ..share_links import (
    DEFAULT_TTL_SECONDS,
    MAX_TTL_SECONDS,
    MAX_WATERMARK_LEN,
    MIN_TTL_SECONDS,
    ShareLinkStore,
)
from ..webhook_notify import TeamWebhookNotifier
from .context import GatewayContext, gateway_facade
from .idor_guard import (
    ResourceVersionRegistry,
    WorkspaceRole,
    authorize_resource_access,
    format_version_etag,
    verify_optimistic_lock,
)
from .schemas import (
    SharedTemplateCreate,
    StrictBody,
    TeamReportPublish,
    TeamWatchlistCreate,
    TeamWatchlistPatch,
)


class ShareLinkCreateBody(StrictBody):
    resource_kind: str = Field(min_length=1, max_length=64)
    resource_id: str = Field(min_length=1, max_length=128)
    workspace_id: str | None = Field(default=None, max_length=128)
    owner_id: str | None = Field(default=None, max_length=128)
    workspace_role: Literal["owner", "editor", "viewer"] | None = None
    snapshot: dict[str, Any] | None = None
    ttl_seconds: int = Field(
        default=DEFAULT_TTL_SECONDS, ge=MIN_TTL_SECONDS, le=MAX_TTL_SECONDS, strict=True
    )
    watermark_label: str | None = Field(default=None, max_length=MAX_WATERMARK_LEN)


class ShareLinkRevokeBody(StrictBody):
    reason: str | None = Field(default=None, max_length=240)


class TeamWebhookDispatchBody(StrictBody):
    provider: Literal["feishu", "dingtalk", "wecom", "webhook"]
    webhook_url: str = Field(min_length=1, max_length=1024)
    title: str = Field(min_length=1, max_length=160)
    summary: str = Field(default="", max_length=1500)
    event_type: str = Field(default="team_update", max_length=64)
    resource: str | None = Field(default=None, max_length=128)
    fields: dict[str, Any] | None = None
    action_url: str | None = Field(default=None, max_length=1024)
    severity: Literal["info", "success", "warning", "critical"] = "info"
    workspace_id: str | None = Field(default=None, max_length=128)
    workspace_role: Literal["owner", "editor", "viewer"] | None = None
    dry_run: bool = False


def get_share_link_store(app: FastAPI, ctx: GatewayContext) -> ShareLinkStore:
    """Lazily resolve or construct the gateway's HMAC-signed share link store."""
    existing = getattr(app.state, "share_links", None)
    if isinstance(existing, ShareLinkStore):
        return existing
    store = ShareLinkStore(ctx.accounts.root / "shared" / "share-links")
    app.state.share_links = store
    return store


def get_version_registry(app: FastAPI) -> ResourceVersionRegistry:
    """Return the gateway's thread-safe optimistic-lock version registry."""
    existing = getattr(app.state, "resource_versions", None)
    if isinstance(existing, ResourceVersionRegistry):
        return existing
    registry = ResourceVersionRegistry()
    app.state.resource_versions = registry
    return registry


def get_team_webhook_notifier(app: FastAPI) -> TeamWebhookNotifier:
    """Return the gateway's SSRF-protected outbound team webhook notifier."""
    existing = getattr(app.state, "team_webhook_notifier", None)
    if isinstance(existing, TeamWebhookNotifier):
        return existing
    notifier = TeamWebhookNotifier()
    app.state.team_webhook_notifier = notifier
    return notifier


def _user_workspace_memberships(app: FastAPI, user_id: str) -> dict[str, Any] | None:
    memberships = getattr(app.state, "workspace_memberships", None)
    if isinstance(memberships, dict):
        user_map = memberships.get(user_id)
        if isinstance(user_map, dict):
            return user_map
    return None


def register_team_routes(app: FastAPI, ctx: GatewayContext) -> None:
    """Register `/api/server/shared-templates`, `/team-watchlists`, and `/team-reports`."""
    gw = gateway_facade()

    @app.get("/api/server/shared-templates")
    async def list_shared_templates(request: Request, kind: str | None = None):
        if request.state.user is None:
            return gw.error("login_required", 401)
        if kind is not None and kind not in {"skill", "report_template"}:
            return gw.error("invalid_request", 422)
        gov = await asyncio.to_thread(ctx.accounts.get_user_governance, request.state.user.id)
        items = await asyncio.to_thread(
            ctx.templates_store.list_templates,
            kind,
            user_group=gov.get("user_group"),
            is_admin=request.state.user.role == "admin",
        )
        return {"items": items}

    @app.post("/api/server/shared-templates", status_code=201)
    async def create_shared_template(body: SharedTemplateCreate, request: Request):
        actor = ctx.admin(request)
        item = await asyncio.to_thread(
            ctx.templates_store.create_template,
            kind=body.kind,
            title=body.title,
            summary=body.summary,
            category=body.category,
            target_groups=body.target_groups,
            content=body.content,
            published_by=actor.username,
        )
        return {"ok": True, "item": item}

    @app.get("/api/server/team-watchlists")
    async def list_team_watchlists(request: Request):
        if request.state.user is None:
            return gw.error("login_required", 401)
        gov = await asyncio.to_thread(ctx.accounts.get_user_governance, request.state.user.id)
        items = await asyncio.to_thread(
            ctx.watchlists_store.list_watchlists,
            user_group=gov.get("user_group"),
            is_admin=request.state.user.role == "admin",
        )
        versions = get_version_registry(app)
        enriched = []
        for item in items:
            item_id = str(item.get("id") or "")
            ver = versions.get_version("team_watchlist", item_id) if item_id else 1
            enriched.append({**item, "version": ver, "etag": format_version_etag(ver)})
        return {"items": enriched}

    @app.post("/api/server/team-watchlists", status_code=201)
    async def create_team_watchlist(body: TeamWatchlistCreate, request: Request):
        actor = ctx.admin(request)
        item = await asyncio.to_thread(
            ctx.watchlists_store.create_watchlist,
            name=body.name,
            description=body.description,
            symbols=body.symbols,
            target_groups=body.target_groups,
            created_by=actor.username,
        )
        versions = get_version_registry(app)
        ver = versions.set_version("team_watchlist", str(item["id"]), 1)
        etag = format_version_etag(ver)
        return JSONResponse(
            {"ok": True, "item": {**item, "version": ver, "etag": etag}},
            status_code=201,
            headers={"ETag": etag},
        )

    @app.patch("/api/server/team-watchlists/{pool_id}")
    async def patch_team_watchlist(pool_id: str, body: TeamWatchlistPatch, request: Request):
        ctx.admin(request)
        versions = get_version_registry(app)
        current_ver = versions.get_version("team_watchlist", pool_id)
        verify_optimistic_lock(
            current_version=current_ver,
            request=request,
            resource=f"team_watchlist:{pool_id}",
        )
        item = await asyncio.to_thread(
            ctx.watchlists_store.update_watchlist,
            pool_id,
            name=body.name if "name" in body.model_fields_set else None,
            description=body.description if "description" in body.model_fields_set else None,
            symbols=body.symbols if "symbols" in body.model_fields_set else None,
            target_groups=body.target_groups if "target_groups" in body.model_fields_set else None,
        )
        new_ver = versions.set_version("team_watchlist", pool_id, current_ver + 1)
        etag = format_version_etag(new_ver)
        return JSONResponse(
            {"ok": True, "item": {**item, "version": new_ver, "etag": etag}},
            headers={"ETag": etag},
        )

    @app.delete("/api/server/team-watchlists/{pool_id}")
    async def delete_team_watchlist(pool_id: str, request: Request):
        ctx.admin(request)
        versions = get_version_registry(app)
        current_ver = versions.get_version("team_watchlist", pool_id)
        verify_optimistic_lock(
            current_version=current_ver,
            request=request,
            resource=f"team_watchlist:{pool_id}",
        )
        await asyncio.to_thread(ctx.watchlists_store.delete_watchlist, pool_id)
        versions.delete("team_watchlist", pool_id)
        return {"ok": True, "deleted": True, "id": pool_id}

    @app.get("/api/server/team-reports")
    async def list_team_reports(request: Request, q: str = "", symbol: str = ""):
        user = request.state.user
        if user is None:
            return gw.error("login_required", 401)
        gov = await asyncio.to_thread(ctx.accounts.get_user_governance, user.id)
        items = await asyncio.to_thread(
            ctx.reports_store.list_reports,
            user_group=gov.get("user_group"),
            is_admin=user.role == "admin",
            query=q,
            symbol=symbol,
        )
        return {"items": items}

    @app.get("/api/server/team-reports/{report_id}")
    async def get_team_report(report_id: str, request: Request, raw: int = 0, download: int = 0):
        user = request.state.user
        if user is None:
            return gw.error("login_required", 401)
        gov = await asyncio.to_thread(ctx.accounts.get_user_governance, user.id)
        meta, payload = await asyncio.to_thread(
            ctx.reports_store.get_report,
            report_id,
            user_group=gov.get("user_group"),
            is_admin=user.role == "admin",
        )
        filename = str(meta.get("filename") or f"{report_id}{meta.get('ext') or '.md'}")
        disp_type = "attachment" if download == 1 else "inline"
        ascii_name = re.sub(r"[^\x20-\x7e]", "_", filename).replace('"', "'")
        content_disp = f"{disp_type}; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(filename)}"
        if raw == 1:
            if meta.get("kind") == "pdf":
                return Response(
                    content=payload,
                    media_type="application/pdf",
                    headers={
                        "Content-Disposition": content_disp,
                        "X-Content-Type-Options": "nosniff",
                        "X-Frame-Options": "SAMEORIGIN",
                        "Content-Security-Policy": (
                            "default-src 'self'; object-src 'self'; frame-ancestors 'self'"
                        ),
                    },
                )
            return PlainTextResponse(
                content=payload.decode("utf-8", errors="replace"),
                media_type="text/markdown; charset=utf-8",
                headers={
                    "Content-Disposition": content_disp,
                    "X-Content-Type-Options": "nosniff",
                },
            )
        if meta.get("kind") == "pdf":
            return dict(meta)
        return {**meta, "content": payload.decode("utf-8", errors="replace")}

    @app.post("/api/server/team-reports", status_code=201)
    async def publish_team_report(body: TeamReportPublish, request: Request):
        user = request.state.user
        if user is None:
            return gw.error("login_required", 401)
        kind = body.kind or "markdown"
        filename = body.filename
        content_text = body.content
        content_b64 = body.content_base64
        ext: str | None = None
        if body.local_rel_path:
            try:
                local_result = await ctx.data_bridge.call_reports_task(
                    user.id,
                    "reports.read",
                    {"rel_path": body.local_rel_path},
                )
            except DataBridgeError as exc:
                return gw.error(exc.code, LOCAL_REPORTS_ERROR_STATUS.get(exc.code, exc.status))
            kind = str(local_result.get("kind") or "markdown")
            filename = str(local_result.get("name") or Path(body.local_rel_path).name)
            ext = Path(filename).suffix.lower() or None
            if kind == "pdf":
                content_b64 = str(local_result.get("content_base64") or "")
                content_text = None
            else:
                content_text = str(local_result.get("content") or "")
                content_b64 = None
        elif filename:
            ext = Path(filename).suffix.lower() or None
        item = await asyncio.to_thread(
            ctx.reports_store.publish_report,
            title=body.title or "",
            summary=body.summary,
            symbols=body.symbols,
            kind=kind,
            ext=ext,
            filename=filename,
            content_text=content_text,
            content_base64=content_b64,
            target_groups=body.target_groups,
            author_id=user.id,
            author_username=user.username,
        )
        return {"ok": True, "item": item}

    @app.delete("/api/server/team-reports/{report_id}")
    async def delete_team_report(report_id: str, request: Request):
        user = request.state.user
        if user is None:
            return gw.error("login_required", 401)
        await asyncio.to_thread(
            ctx.reports_store.delete_report,
            report_id,
            actor_id=user.id,
            is_admin=user.role == "admin",
        )
        return {"ok": True, "deleted": True, "id": report_id}

    @app.delete("/api/server/shared-templates/{template_id}")
    async def delete_shared_template(template_id: str, request: Request):
        ctx.admin(request)
        await asyncio.to_thread(ctx.templates_store.delete_template, template_id)
        return {"ok": True, "deleted": True, "id": template_id}

    @app.post("/api/server/share-links", status_code=201)
    async def create_share_link(body: ShareLinkCreateBody, request: Request):
        user = request.state.user
        if user is None:
            return gw.error("login_required", 401)
        gov = await asyncio.to_thread(ctx.accounts.get_user_governance, user.id)
        workspace_id = (body.workspace_id or f"personal:{user.id}").strip()
        owner_id = (
            body.owner_id.strip()
            if isinstance(body.owner_id, str) and body.owner_id.strip()
            else (user.id if workspace_id == f"personal:{user.id}" else None)
        )
        authorize_resource_access(
            user=user,
            resource_kind=body.resource_kind,
            resource_id=body.resource_id,
            workspace_id=workspace_id,
            owner_id=owner_id,
            action="share",
            user_group=gov.get("user_group"),
            explicit_role=body.workspace_role,
            workspace_memberships=_user_workspace_memberships(app, user.id),
            group_default_role=WorkspaceRole.VIEWER,
        )
        snapshot = body.snapshot
        if snapshot is None:
            if body.resource_kind == "team_report":
                meta, payload = await asyncio.to_thread(
                    ctx.reports_store.get_report,
                    body.resource_id,
                    user_group=gov.get("user_group"),
                    is_admin=user.role == "admin",
                )
                snapshot = {
                    **meta,
                    "content": (
                        payload.decode("utf-8", errors="replace")
                        if meta.get("kind") != "pdf"
                        else None
                    ),
                }
            else:
                return gw.error("invalid_request", 422, message="缺少分享快照 snapshot")
        watermark = (
            body.watermark_label
            if body.watermark_label is not None
            else f"仅限内部审阅 · {user.username}"
        )
        store = get_share_link_store(app, ctx)
        created = await asyncio.to_thread(
            store.create_link,
            resource_kind=body.resource_kind,
            resource_id=body.resource_id,
            snapshot=snapshot,
            created_by=user.id,
            ttl_seconds=body.ttl_seconds,
            watermark_label=watermark,
        )
        return {"ok": True, "item": created}

    @app.get("/api/server/share-links")
    async def list_share_links(
        request: Request,
        resource_kind: str | None = None,
        resource_id: str | None = None,
        include_revoked: bool = True,
        created_by: str | None = None,
        limit: int = 100,
    ):
        user = request.state.user
        if user is None:
            return gw.error("login_required", 401)
        if user.role == "admin":
            creator_filter = created_by
        else:
            if created_by is not None and created_by != user.id:
                authorize_resource_access(
                    user=user,
                    resource_kind="share_link",
                    resource_id="*",
                    workspace_id=f"personal:{created_by}",
                    owner_id=created_by,
                    action="list",
                )
            creator_filter = user.id
        store = get_share_link_store(app, ctx)
        items = await asyncio.to_thread(
            store.list_links,
            created_by=creator_filter,
            resource_kind=resource_kind,
            resource_id=resource_id,
            include_revoked=include_revoked,
            limit=limit,
        )
        return {"items": items}

    async def _verify_public_share_token(token: str, request: Request) -> JSONResponse:
        store = get_share_link_store(app, ctx)
        client_ip = getattr(request.state, "client_ip", ctx.shield.resolve_client_ip(request))
        actor = getattr(request.state, "user", None)
        verified = await asyncio.to_thread(
            store.verify_link,
            token,
            viewer_ip=client_ip,
            user_agent=request.headers.get("user-agent"),
            actor_id=actor.id if actor is not None else None,
        )
        return JSONResponse(
            {"ok": True, **verified},
            headers={
                "Cache-Control": "no-store",
                "X-Robots-Tag": "noindex, nofollow, noarchive, nosnippet",
            },
        )

    @app.get("/api/server/share-links/verify")
    async def verify_share_link_query(request: Request, token: str = ""):
        return await _verify_public_share_token(token, request)

    @app.get("/api/server/share-links/public/{token}")
    async def verify_share_link_path(token: str, request: Request):
        return await _verify_public_share_token(token, request)

    async def _revoke_share_link_impl(
        link_id: str, request: Request, *, reason: str | None = None
    ) -> dict[str, Any]:
        user = request.state.user
        if user is None:
            raise ValueError("login_required")
        store = get_share_link_store(app, ctx)
        meta = await asyncio.to_thread(store.get_link_meta, link_id)
        authorize_resource_access(
            user=user,
            resource_kind="share_link",
            resource_id=link_id,
            workspace_id=f"personal:{meta['created_by']}",
            owner_id=meta["created_by"],
            action="revoke",
            workspace_memberships=_user_workspace_memberships(app, user.id),
        )
        revoked = await asyncio.to_thread(
            store.revoke_link,
            link_id,
            revoked_by=user.id,
            reason=reason,
        )
        return {"ok": True, **revoked}

    @app.post("/api/server/share-links/{link_id}/revoke")
    async def revoke_share_link_post(
        link_id: str, request: Request, body: ShareLinkRevokeBody | None = None
    ):
        if request.state.user is None:
            return gw.error("login_required", 401)
        return await _revoke_share_link_impl(
            link_id, request, reason=body.reason if body is not None else None
        )

    @app.delete("/api/server/share-links/{link_id}")
    async def revoke_share_link_delete(link_id: str, request: Request):
        if request.state.user is None:
            return gw.error("login_required", 401)
        return await _revoke_share_link_impl(link_id, request, reason="deleted_by_owner")

    @app.get("/api/server/share-links/{link_id}/audit")
    async def share_link_audit(link_id: str, request: Request, limit: int = 100):
        user = request.state.user
        if user is None:
            return gw.error("login_required", 401)
        store = get_share_link_store(app, ctx)
        meta = await asyncio.to_thread(store.get_link_meta, link_id)
        authorize_resource_access(
            user=user,
            resource_kind="share_link",
            resource_id=link_id,
            workspace_id=f"personal:{meta['created_by']}",
            owner_id=meta["created_by"],
            action="audit",
            workspace_memberships=_user_workspace_memberships(app, user.id),
        )
        hits = await asyncio.to_thread(store.list_audit_hits, link_id, limit=limit)
        return {"link_id": link_id, "items": hits}

    @app.post("/api/server/team-notifications/dispatch")
    async def dispatch_team_notification(body: TeamWebhookDispatchBody, request: Request):
        user = request.state.user
        if user is None:
            return gw.error("login_required", 401)
        gov = await asyncio.to_thread(ctx.accounts.get_user_governance, user.id)
        workspace_id = (body.workspace_id or f"personal:{user.id}").strip()
        authorize_resource_access(
            user=user,
            resource_kind="team_notification",
            resource_id=body.event_type,
            workspace_id=workspace_id,
            owner_id=user.id if workspace_id == f"personal:{user.id}" else None,
            action="notify",
            user_group=gov.get("user_group"),
            explicit_role=body.workspace_role,
            workspace_memberships=_user_workspace_memberships(app, user.id),
            group_default_role=WorkspaceRole.VIEWER,
        )
        notifier = get_team_webhook_notifier(app)
        result = await asyncio.to_thread(
            notifier.dispatch,
            webhook_url=body.webhook_url,
            provider=body.provider,
            title=body.title,
            summary=body.summary,
            event_type=body.event_type,
            actor=user.username,
            resource=body.resource,
            fields=body.fields,
            action_url=body.action_url,
            severity=body.severity,
            dry_run=body.dry_run,
        )
        return result
