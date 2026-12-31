"""Team-shared templates, watchlists, and shared reports routes."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse, Response

from ..data_bridge import LOCAL_REPORTS_ERROR_STATUS, DataBridgeError
from .context import GatewayContext, gateway_facade
from .schemas import (
    SharedTemplateCreate,
    TeamReportPublish,
    TeamWatchlistCreate,
    TeamWatchlistPatch,
)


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
        return {"items": items}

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
        return {"ok": True, "item": item}

    @app.patch("/api/server/team-watchlists/{pool_id}")
    async def patch_team_watchlist(pool_id: str, body: TeamWatchlistPatch, request: Request):
        ctx.admin(request)
        item = await asyncio.to_thread(
            ctx.watchlists_store.update_watchlist,
            pool_id,
            name=body.name if "name" in body.model_fields_set else None,
            description=body.description if "description" in body.model_fields_set else None,
            symbols=body.symbols if "symbols" in body.model_fields_set else None,
            target_groups=body.target_groups if "target_groups" in body.model_fields_set else None,
        )
        return {"ok": True, "item": item}

    @app.delete("/api/server/team-watchlists/{pool_id}")
    async def delete_team_watchlist(pool_id: str, request: Request):
        ctx.admin(request)
        await asyncio.to_thread(ctx.watchlists_store.delete_watchlist, pool_id)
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
