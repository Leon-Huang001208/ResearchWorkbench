"""Static UI pages, protected static mounts, and verified shell-dist asset delivery."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .context import GatewayContext, gateway_facade

IMMUTABLE_CHUNK_CACHE_CONTROL = "public, max-age=31536000, immutable"


def is_hashed_shell_chunk(name: str) -> bool:
    """Return True for content-hashed JS chunks under `chunks/*.js`."""
    gw = gateway_facade()
    return name.startswith(f"{gw.shell_assets.SHELL_CHUNKS_DIR}/") and name.endswith(".js")


def register_static_shell_routes(app: FastAPI, ctx: GatewayContext) -> None:
    """Register HTML entry pages, `/static/shell-dist/*`, and protected static mounts."""
    gw = gateway_facade()

    @app.get("/auth")
    async def auth_page(request: Request):
        prefix = gw._forwarded_prefix(request)
        if request.state.user is not None:
            target = None
            if ctx.facade is not None:
                from ...mcp_facade.oauth_views import validated_login_return

                target = validated_login_return(request.query_params.get("return_to", ""))
            dest = gw._with_prefix(prefix, target) if target else (f"{prefix}/" if prefix else "/")
            return RedirectResponse(dest, status_code=303)
        return HTMLResponse(
            gw._apply_html_base(
                (gw.UI / "server-accounts.html").read_text(encoding="utf-8"), prefix
            )
        )

    @app.get("/account")
    async def account_page(request: Request):
        prefix = gw._forwarded_prefix(request)
        return HTMLResponse(
            gw._apply_html_base(
                (gw.UI / "server-accounts.html").read_text(encoding="utf-8"), prefix
            )
        )

    @app.get("/")
    async def research_page(request: Request):
        prefix = gw._forwarded_prefix(request)
        ui = (
            getattr(ctx.pool, "primary_ui", gw.UI)
            if request.state.user.id == getattr(ctx.pool, "primary_user_id", None)
            else gw.UI
        )
        source = (ui / "index.html").read_text(encoding="utf-8")
        html = source.replace('src="/static/app.mjs"', 'src="/server-static/session.mjs"')
        return HTMLResponse(gw._apply_html_base(html, prefix))

    class _ProtectedUIStaticFiles(StaticFiles):
        async def get_response(self, path: str, scope):
            if gw.shell_assets.is_shell_dist_static_path(path):
                return gw.error("not_found", 404)
            return await super().get_response(path, scope)

    ui_dir = gw.UI
    primary_ui = getattr(ctx.pool, "primary_ui", ui_dir)
    current_static = _ProtectedUIStaticFiles(directory=ui_dir)
    primary_static = _ProtectedUIStaticFiles(directory=primary_ui)

    @app.get("/static/shell-dist/{name:path}")
    async def shell_static(name: str, request: Request):
        shell_mod = gw.shell_assets
        if not shell_mod.is_allowed_shell_asset_name(name):
            return gw.error("not_found", 404)
        user = getattr(request.state, "user", None)
        app_root = (
            primary_ui.parent
            if user and user.id == getattr(ctx.pool, "primary_user_id", None)
            else gw.UI.parent
        )
        root = shell_mod.shell_assets_root(app_root)
        if root is None:
            return gw.error("shell_assets_unavailable", 503)
        target = shell_mod.verified_shell_asset_target(root, name)
        if target is None:
            candidate = root / name
            if (
                name.startswith(f"{shell_mod.SHELL_CHUNKS_DIR}/")
                and not candidate.is_symlink()
                and not candidate.exists()
            ):
                return gw.error("not_found", 404)
            return gw.error("shell_assets_unavailable", 503)
        headers = (
            {"Cache-Control": IMMUTABLE_CHUNK_CACHE_CONTROL}
            if is_hashed_shell_chunk(name)
            else None
        )
        return FileResponse(
            target,
            media_type=shell_mod.shell_asset_media_type(name),
            headers=headers,
        )

    async def user_static(scope, receive, send):
        user = scope.get("state", {}).get("user")
        target = (
            primary_static
            if user is not None and user.id == getattr(ctx.pool, "primary_user_id", None)
            else current_static
        )
        await target(scope, receive, send)

    app.mount("/static", user_static, name="research-static")
    app.mount(
        "/server-static",
        _ProtectedUIStaticFiles(directory=ui_dir / "server"),
        name="server-static",
    )
