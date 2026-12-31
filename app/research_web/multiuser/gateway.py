"""Authenticated, fixed-target gateway for private per-user Research Web stacks."""

from __future__ import annotations

import asyncio
import hmac
import re
import secrets
from contextlib import AsyncExitStack, asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from core.observability import get_logger

from .. import report_handoff_bridge, shell_assets, valuation
from ..ai_news_routes import router as ai_news_router
from ..ai_news_service import create_ai_news_service
from ..aihot_routes import router as aihot_router
from ..documentation import DOCUMENT_NAMES
from ..mcp_facade.config import enabled as mcp_feature_enabled
from ..shared_reports import SharedReportsStore
from ..shared_templates import SharedTemplatesStore
from ..shared_watchlists import SharedWatchlistsStore
from ..system_observation import gateway_snapshot_reader
from .accounts import AccountError, AccountStore
from .alerts import AdminAlertNotifier
from .data_bridge import LocalDataBridgeBroker
from .fingpt import FinGPTConfig, FinGPTIdentity
from .gateway_parts import (
    IMMUTABLE_CHUNK_CACHE_CONTROL,
    GatewayContext,
    is_hashed_shell_chunk,
    register_auth_admin_routes,
    register_boundary_middleware,
    register_data_bridge_routes,
    register_entry_routes,
    register_exception_handlers,
    register_proxy_routes,
    register_static_shell_routes,
    register_team_routes,
    resolve_gateway_revision,
)
from .gateway_parts.schemas import (
    AdminAlertConfigBody,
    BatchCreateUsers,
    BatchUserItem,
    ChangePassword,
    CreateMCPToken,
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
    DiscoveryTrackingControl,
    Login,
    NewPassword,
    NewUser,
    PersonalValuationBody,
    SharedTemplateCreate,
    StrictBody,
    TeamReportPublish,
    TeamWatchlistCreate,
    TeamWatchlistPatch,
    UnbanIpBody,
    UnlockAccountBody,
    UpdateUserGovernance,
    UserStatus,
)
from .origin import validate_origin
from .plugin_routes import configure as configure_plugins
from .plugin_routes import router as plugin_router
from .quota import StorageQuotaTracker
from .security import GatewaySecurityShield
from .system_impact_routes import configure as configure_system_impact
from .system_impact_routes import router as system_impact_router
from .system_recovery_routes import router as recovery_router
from .system_retention_routes import router as retention_router
from .system_routes import configure as configure_system_routes
from .system_routes import router as system_router
from .system_versions_routes import router as versions_router
from .team_handoff_routes import configure as configure_team_handoff
from .team_handoff_routes import router as team_handoff_router
from .watchlist_runs import configure as configure_watchlist_runs
from .watchlist_runs import router as watchlist_runs_router

log = get_logger(__name__)
UI = Path(__file__).resolve().parents[1] / "ui"
COOKIE = "rwb_session"
_VALUATION_KEY = secrets.token_bytes(32)
DOCUMENT_COOKIE = "rwb_documentation"
DOCUMENT_PREFIX = "/api/research/documentation/"
DOCUMENT_PATHS = frozenset(f"{DOCUMENT_PREFIX}{name}" for name in DOCUMENT_NAMES)
_FORWARDED_PREFIX = re.compile(r"(?:/[a-z0-9][a-z0-9_-]{0,31}){1,4}\Z", re.ASCII)
KEY_HEADER = "X-RWB-Tenant-Gateway-Key"
TENANT_USER_HEADER = "X-RWB-Tenant-User"
DATA_BRIDGE_MACHINE_PATHS = frozenset(
    {
        "/api/server/data-bridge/poll",
        "/api/server/data-bridge/confirm",
        "/api/server/data-bridge/result",
        "/api/server/data-bridge/disconnect",
        "/api/server/internal/data-bridge/status",
        "/api/server/internal/data-bridge/query",
    }
)
MAX_REQUEST_BYTES = 32 * 1024 * 1024
AI_PREFIXES = ("/api/research/ai-news", "/api/research/aihot")
AI_FEED = re.compile(
    r"/api/research/ai-news/feeds/(?:selected|selected-full|all|daily|weekly|monthly)\.xml\Z"
)
REQUEST_HEADERS = {
    "accept",
    "accept-encoding",
    "content-type",
    "range",
    "if-none-match",
    "idempotency-key",
    "x-research-user-action",
}
RESPONSE_HEADERS = {
    "content-type",
    "content-length",
    "content-disposition",
    "content-encoding",
    "etag",
    "accept-ranges",
    "content-range",
    "last-modified",
    "content-security-policy",
    "x-frame-options",
}


def error(code: str, status: int, *, message: str | None = None) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message or code}}, status_code=status)


def ai_path(path: str) -> bool:
    return any(path == prefix or path.startswith(prefix + "/") for prefix in AI_PREFIXES)


def page_matches(request: Request, user) -> bool:
    """Keep an old tab from submitting to a newly logged-in account."""
    values = (request.headers.get("X-RWB-Page-User"), request.query_params.get("rwb_user"))
    return not any(value is not None and value != user.id for value in values) and (
        request.method in {"GET", "HEAD"} or user.id in values
    )


def documentation_navigation(request: Request) -> bool:
    """Top-level navigation into the fixed, isolated documentation allowlist."""
    return (
        request.url.path in DOCUMENT_PATHS
        and request.method in {"GET", "HEAD"}
        and request.headers.get("sec-fetch-mode") == "navigate"
        and request.headers.get("sec-fetch-dest") == "document"
        and request.headers.get("sec-fetch-user") == "?1"
    )


def home_navigation(request: Request) -> bool:
    return (
        request.url.path == "/"
        and request.method == "GET"
        and request.headers.get("origin") is None
        and request.headers.get("sec-fetch-mode") == "navigate"
        and request.headers.get("sec-fetch-dest") == "document"
        and request.headers.get("sec-fetch-user") == "?1"
    )


def _forwarded_prefix(request: Request) -> str:
    """Return one validated reverse-proxy mount prefix such as '/rwb', or ''."""
    raw = request.headers.get("x-forwarded-prefix", "").strip()
    if not raw or raw == "/":
        return ""
    normalized = raw.rstrip("/")
    if not _FORWARDED_PREFIX.fullmatch(normalized):
        return ""
    return normalized


def _with_prefix(prefix: str, path: str) -> str:
    if not prefix or not path.startswith("/"):
        return path
    if path == prefix or path.startswith(f"{prefix}/"):
        return path
    return f"{prefix}{path}"


def _apply_html_base(html: str, prefix: str) -> str:
    if not prefix:
        return html
    meta = f'<meta name="rwb-base-path" content="{prefix}">'
    if "<head>" in html:
        html = html.replace("<head>", f"<head>\n  {meta}", 1)
    for attr in ("href", "src"):
        for root_dir in ("/static/", "/server-static/"):
            html = html.replace(f'{attr}="{root_dir}', f'{attr}="{prefix}{root_dir}')
    return html.replace('href="/"', f'href="{prefix}/"')


def _session_token(request: Request) -> str:
    """The document cookie is only accepted for the fixed documentation allowlist."""
    token = request.cookies.get(COOKIE, "")
    if token or request.url.path not in DOCUMENT_PATHS:
        return token
    return request.cookies.get(DOCUMENT_COOKIE, "")


def _valuation_session(token: str) -> str:
    """Page binding only. It cannot authenticate and is invalid after a gateway restart."""
    return hmac.digest(_VALUATION_KEY, token.encode(), "sha256").hex()


def _weknora_oauth_navigation(request: Request, facade) -> bool:
    """Allow the validated OAuth navigation and its login redirect only."""
    if (
        facade is None
        or request.method != "GET"
        or request.headers.get("origin") is not None
        or request.headers.get("sec-fetch-mode") != "navigate"
        or request.headers.get("sec-fetch-dest") != "document"
    ):
        return False
    from ..mcp_facade.models import WEKNORA_CLIENT_ID
    from ..mcp_facade.oauth_views import validated_login_return

    if request.url.path == "/authorize":
        ids = request.query_params.getlist("client_id")
        callbacks = request.query_params.getlist("redirect_uri")
    elif request.url.path == "/auth":
        destinations = request.query_params.getlist("return_to")
        if len(destinations) != 1 or not validated_login_return(destinations[0]):
            return False
        query = parse_qs(urlsplit(destinations[0]).query, keep_blank_values=True)
        ids = query.get("client_id", [])
        callbacks = query.get("redirect_uri", [])
    else:
        return False
    if ids != [WEKNORA_CLIENT_ID] or len(callbacks) != 1:
        return False
    try:
        facade.store.validate_redirect(callbacks[0], client_id=WEKNORA_CLIENT_ID)
    except AccountError:
        return False
    return True


def create_gateway(
    accounts: AccountStore,
    pool,
    *,
    origin: str,
    upstream: httpx.AsyncClient | None = None,
    ai_news_factory=None,
    mcp_enabled: bool | None = None,
    weknora_oauth_origin: str | None = None,
    fingpt_config: FinGPTConfig | None = None,
    security_shield: GatewaySecurityShield | None = None,
    valuation_grants: tuple[valuation.SharedGrant, ...] = (),
    valuation_pilot: valuation.ValuationPilot | None = None,
) -> FastAPI:
    """Build one gateway without starting tenant processes or reading model secrets."""
    if valuation_pilot is not None and valuation_grants:
        raise ValueError("conflicting_valuation_approvals")
    origin = validate_origin(origin)
    authority = urlsplit(origin).netloc
    secure = origin.startswith("https:")
    fingpt_config = fingpt_config or FinGPTConfig.configured(accounts.root)
    if fingpt_config and (
        fingpt_config.origin == origin
        or (
            urlsplit(fingpt_config.origin).hostname == urlsplit(origin).hostname
            and not fingpt_config.cookie_isolated
        )
    ):
        raise ValueError("fingpt_cookie_origin_conflict")
    fingpt = FinGPTIdentity(accounts, pool, fingpt_config, origin) if fingpt_config else None
    facade = None
    if mcp_feature_enabled(mcp_enabled):
        from ..mcp_facade.config import validate_weknora_gateway
        from ..mcp_facade.server import Facade

        if weknora_oauth_origin is not None:
            validate_weknora_gateway(
                origin,
                weknora_oauth_origin,
                urlsplit(origin).port or 443,
                cookie_isolated=bool(
                    fingpt_config
                    and fingpt_config.cookie_isolated
                    and fingpt_config.origin == weknora_oauth_origin
                ),
            )
        facade = Facade(accounts, pool, origin, weknora_oauth_origin=weknora_oauth_origin)
    elif weknora_oauth_origin is not None:
        raise ValueError("weknora_oauth_requires_mcp")
    client = upstream or httpx.AsyncClient(
        timeout=httpx.Timeout(30, read=None), follow_redirects=False, trust_env=False
    )

    @asynccontextmanager
    async def lifespan(app):
        try:
            if hasattr(pool, "start"):
                await pool.start()
            private_pool = getattr(pool, "private_pool", pool)
            if hasattr(private_pool, "restore_discovery_tracks"):
                # Registered enabled accounts are the only restoration inventory.
                users = await asyncio.to_thread(accounts.list_users)
                await private_pool.restore_discovery_tracks(
                    [
                        user.id
                        for user in users
                        if user.enabled and user.id != getattr(pool, "primary_user_id", None)
                    ]
                )
            async with AsyncExitStack() as stack:
                if facade is not None:
                    await stack.enter_async_context(facade.server.session_manager.run())
                yield
        finally:
            await pool.close()
            await client.aclose()
            if facade is not None:
                await facade.client.aclose()

    project_root = Path(__file__).resolve().parents[3]
    app = FastAPI(title="Research Workbench Private Server", lifespan=lifespan)
    shield = security_shield or GatewaySecurityShield()
    quota_tracker = StorageQuotaTracker()
    templates_store = SharedTemplatesStore(accounts.root / "shared")
    watchlists_store = SharedWatchlistsStore(accounts.root / "shared")
    reports_store = SharedReportsStore(accounts.root / "shared")
    alert_notifier = AdminAlertNotifier(accounts.root / "shared" / "admin_alerts.json")
    data_bridge = LocalDataBridgeBroker()
    bridge_tokens = facade.harness.tokens if facade is not None else None

    app.state.security_shield = shield
    app.state.quota_tracker = quota_tracker
    app.state.shared_templates = templates_store
    app.state.shared_watchlists = watchlists_store
    app.state.shared_reports = reports_store
    app.state.admin_alerts = alert_notifier
    app.state.accounts = accounts
    app.state.pool = pool
    app.state.system_snapshot = gateway_snapshot_reader(accounts, pool)
    app.state.data_bridge = data_bridge

    configure_system_impact(app, pool, client)
    configure_system_routes(app, accounts, pool, impact_source=app.state.system_impact_source)
    configure_plugins(app, accounts, pool, client)
    configure_watchlist_runs(app, accounts, watchlists_store)
    configure_team_handoff(app, accounts)
    check_handoff, forward_handoff = report_handoff_bridge.handlers(
        accounts, pool, app.state.watchlist_runs
    )

    ctx = GatewayContext(
        accounts=accounts,
        pool=pool,
        origin=origin,
        authority=authority,
        secure=secure,
        project_root=project_root,
        client=client,
        facade=facade,
        fingpt=fingpt,
        fingpt_config=fingpt_config,
        shield=shield,
        quota_tracker=quota_tracker,
        templates_store=templates_store,
        watchlists_store=watchlists_store,
        reports_store=reports_store,
        alert_notifier=alert_notifier,
        data_bridge=data_bridge,
        bridge_tokens=bridge_tokens,
        valuation_grants=valuation_grants,
        valuation_pilot=valuation_pilot,
        forward_handoff=forward_handoff,
        gateway_revision=resolve_gateway_revision(pool, project_root),
    )

    register_entry_routes(app, ctx)
    app.include_router(system_impact_router)
    app.include_router(plugin_router)
    app.include_router(retention_router)
    app.include_router(watchlist_runs_router)
    app.include_router(team_handoff_router)

    @app.post("/api/server/internal/report-handoff/check", include_in_schema=False)
    async def check_report_handoff(request: Request):
        return await check_handoff(request)

    app.include_router(recovery_router)
    app.include_router(versions_router)
    app.include_router(system_router)
    # One server-owned news store, outside every user's DSH/data/credential namespace.
    # Constructing the default bridge does no I/O and never starts a runtime or DB.
    app.state.ai_news = (ai_news_factory or create_ai_news_service)(
        project_root, accounts.root / "shared"
    )
    app.state.aihot = app.state.ai_news.reader
    app.include_router(aihot_router)
    app.include_router(ai_news_router)

    register_exception_handlers(app, ctx)
    register_boundary_middleware(app, ctx)
    register_auth_admin_routes(app, ctx)
    register_data_bridge_routes(app, ctx)
    register_team_routes(app, ctx)
    register_static_shell_routes(app, ctx)
    register_proxy_routes(app, ctx)
    return app


__all__ = [
    "AI_FEED",
    "AI_PREFIXES",
    "COOKIE",
    "DATA_BRIDGE_MACHINE_PATHS",
    "DOCUMENT_COOKIE",
    "DOCUMENT_PATHS",
    "DOCUMENT_PREFIX",
    "IMMUTABLE_CHUNK_CACHE_CONTROL",
    "KEY_HEADER",
    "MAX_REQUEST_BYTES",
    "REQUEST_HEADERS",
    "RESPONSE_HEADERS",
    "TENANT_USER_HEADER",
    "UI",
    "AdminAlertConfigBody",
    "BatchCreateUsers",
    "BatchUserItem",
    "ChangePassword",
    "CreateMCPToken",
    "DataBridgeConfirmBody",
    "DataBridgeDisconnectBody",
    "DataBridgePickDirBody",
    "DataBridgePollBody",
    "DataBridgePreferencesBody",
    "DataBridgeQueryBody",
    "DataBridgeResultBody",
    "DataBridgeSelfUpdateBody",
    "DataBridgeSourceConfigBody",
    "DataBridgeSourceDeleteBody",
    "DataBridgeSourceProbeBody",
    "DataBridgeTargetBody",
    "DiscoveryTrackingControl",
    "Login",
    "NewPassword",
    "NewUser",
    "PersonalValuationBody",
    "SharedTemplateCreate",
    "StrictBody",
    "TeamReportPublish",
    "TeamWatchlistCreate",
    "TeamWatchlistPatch",
    "UnbanIpBody",
    "UnlockAccountBody",
    "UpdateUserGovernance",
    "UserStatus",
    "ai_path",
    "create_gateway",
    "documentation_navigation",
    "error",
    "home_navigation",
    "is_hashed_shell_chunk",
    "log",
    "page_matches",
    "shell_assets",
    "valuation",
]
