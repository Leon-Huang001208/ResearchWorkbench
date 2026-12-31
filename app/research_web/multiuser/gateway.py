"""Authenticated, fixed-target gateway for private per-user Research Web stacks."""

from __future__ import annotations

import asyncio
import base64
import binascii
import csv
import hashlib
import hmac
import io
import json
import math
import os
import re
import secrets
import stat
from contextlib import AsyncExitStack, asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qs, quote, urlsplit

import httpx
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from .. import report_handoff_bridge, shell_assets, valuation
from ..ai_news_routes import router as ai_news_router
from ..ai_news_service import create_ai_news_service
from ..aihot_routes import router as aihot_router
from ..documentation import DOCUMENT_NAMES
from ..mcp_facade.config import MACHINE_PATHS
from ..mcp_facade.config import enabled as mcp_feature_enabled
from ..plugins import PluginError
from ..shared_reports import SharedReportsError, SharedReportsStore
from ..shared_templates import SharedTemplatesError, SharedTemplatesStore
from ..shared_watchlists import SharedWatchlistsError, SharedWatchlistsStore
from ..system_observation import gateway_snapshot_reader
from ..tenant_policy import ALLOW_CUSTOM_MODELS_HEADER, report_handoff_route
from .accounts import SESSION_TTL_SECONDS, Account, AccountError, AccountStore
from .alerts import ALERT_EVENT_TYPES, AdminAlertNotifier
from .data_bridge import (
    LOCAL_REPORTS_ERROR_STATUS,
    DataBridgeError,
    LocalDataBridgeBroker,
    build_client_bundle_zip,
    build_unified_bridge_catalog,
)
from .data_bridge_installer import (
    BRIDGE_CJPY_WHEEL_FILENAME,
    BRIDGE_LATEST_VERSION,
    BRIDGE_MIN_SUPPORTED_VERSION,
    build_client_manifest,
    build_macos_install_script,
    build_windows_install_script,
    read_bridge_cjpy_wheel_bytes,
    read_bridge_script_bytes,
)
from .fingpt import MACHINE as FINGPT_MACHINE
from .fingpt import FinGPTConfig, FinGPTIdentity
from .origin import validate_origin
from .plugin_routes import configure as configure_plugins
from .plugin_routes import router as plugin_router
from .quota import (
    QUOTA_EXCEEDED_MESSAGE,
    QUOTA_MAX_MB,
    QUOTA_MIN_MB,
    StorageQuotaTracker,
    quota_summary,
    resolve_user_quota_bytes,
    resolve_user_storage_dir,
)
from .runtime import RuntimeErrorSafe
from .security import (
    EXTRA_SECURITY_HEADERS,
    ROBOTS_TXT_BODY,
    GatewaySecurityShield,
    ShieldDecision,
    _valid_ip_text,
)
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


class StrictBody(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Login(StrictBody):
    username: str = Field(max_length=254)
    password: str = Field(max_length=1024)
    return_to: str | None = Field(default=None, max_length=8192)


class NewUser(StrictBody):
    username: str = Field(max_length=64)
    password: str = Field(max_length=1024)
    role: str = "user"
    email: str | None = Field(default=None, max_length=254)
    must_change_password: bool = False


class UserStatus(StrictBody):
    enabled: bool | None = Field(default=None, strict=True)
    email: str | None = Field(default=None, max_length=254)


class BatchUserItem(StrictBody):
    username: str = Field(max_length=64)
    email: str | None = Field(default=None, max_length=254)
    role: str = "user"
    password: str | None = Field(default=None, max_length=1024)


class BatchCreateUsers(StrictBody):
    items: list[BatchUserItem] | None = Field(default=None, max_length=100)
    csv_text: str | None = Field(default=None, max_length=65536)
    must_change_password: bool = False


class ChangePassword(StrictBody):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=8, max_length=1024)


class NewPassword(StrictBody):
    password: str = Field(max_length=1024)
    must_change_password: bool = False


class UpdateUserGovernance(StrictBody):
    quota_mb: int | None = Field(default=None, ge=QUOTA_MIN_MB, le=QUOTA_MAX_MB, strict=True)
    allow_mcp_harness: bool | None = Field(default=None, strict=True)
    allow_custom_models: bool | None = Field(default=None, strict=True)
    expires_at: float | None = Field(default=None)
    user_group: str | None = Field(default=None, max_length=32)
    must_change_password: bool | None = Field(default=None, strict=True)


class UnbanIpBody(StrictBody):
    ip: str = Field(min_length=1, max_length=64)


class UnlockAccountBody(StrictBody):
    username: str = Field(min_length=1, max_length=254)


class SharedTemplateCreate(StrictBody):
    kind: Literal["skill", "report_template"]
    title: str = Field(min_length=1, max_length=120)
    summary: str = Field(default="", max_length=400)
    category: str = Field(default="", max_length=64)
    target_groups: list[str] = Field(default_factory=list, max_length=20)
    content: str = Field(min_length=1, max_length=131072)


class TeamWatchlistCreate(StrictBody):
    name: str = Field(min_length=1, max_length=80)
    description: str = Field(default="", max_length=240)
    target_groups: list[str] = Field(default_factory=list, max_length=20)
    symbols: list[Any] = Field(default_factory=list, max_length=200)


class TeamWatchlistPatch(StrictBody):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = Field(default=None, max_length=240)
    target_groups: list[str] | None = Field(default=None, max_length=20)
    symbols: list[Any] | None = Field(default=None, max_length=200)


class TeamReportPublish(StrictBody):
    title: str | None = Field(default=None, max_length=140)
    summary: str = Field(default="", max_length=300)
    symbols: list[str] = Field(default_factory=list, max_length=12)
    target_groups: list[str] = Field(default_factory=list, max_length=20)
    local_rel_path: str | None = Field(default=None, max_length=512)
    kind: Literal["markdown", "pdf"] | None = None
    filename: str = Field(default="", max_length=140)
    content: str | None = None
    content_base64: str | None = None


class DiscoveryTrackingControl(StrictBody):
    action: Literal["refresh_status", "pause", "resume"]
    target_user_id: str | None = Field(default=None, min_length=1, max_length=128)


class CreateMCPToken(StrictBody):
    label: str = Field(default="harness", min_length=1, max_length=64)
    ttl_days: int | None = Field(default=None, ge=1, le=365)


class PersonalValuationBody(StrictBody):
    symbol: str = Field(strict=True, max_length=16)
    source: str = Field(strict=True, max_length=16)


class DataBridgePollBody(StrictBody):
    client_id: str = Field(min_length=4, max_length=80)
    client_version: str | None = Field(default=None, max_length=32)
    device_name: str | None = Field(default=None, max_length=64)
    device_role: str | None = Field(default=None, max_length=16)
    host_platform: str = Field(default="darwin", min_length=3, max_length=16)
    mode: str = Field(default="standalone", min_length=3, max_length=16)
    sources: list[str] = Field(default_factory=list, max_length=128)
    wait_seconds: float = Field(default=25.0, ge=0.0, le=25.0)
    cache_stats: dict[str, Any] | None = None
    reports_mounted: bool = False
    reports_root_name: str | None = Field(default=None, max_length=128)
    disk_free_bytes: int | None = Field(default=None, ge=0)


class DataBridgeTargetBody(StrictBody):
    client_id: str | None = Field(default=None, min_length=4, max_length=80)


class DataBridgeSelfUpdateBody(StrictBody):
    client_id: str | None = Field(default=None, min_length=4, max_length=80)
    all_devices: bool = False


class DataBridgePreferencesBody(StrictBody):
    client_id: str | None = Field(default=None, min_length=4, max_length=80)
    cache_max_mb: int | None = Field(default=None, ge=64, le=102400)
    reports_dir: str | None = Field(default=None, max_length=512)


class DataBridgePickDirBody(StrictBody):
    client_id: str | None = Field(default=None, min_length=4, max_length=80)
    purpose: Literal["reports_dir"] = "reports_dir"


class DataBridgeSourceConfigBody(StrictBody):
    client_id: str | None = Field(default=None, min_length=4, max_length=80)
    broadcast: bool = False
    payload: dict[str, Any] = Field(default_factory=dict)


class DataBridgeSourceDeleteBody(StrictBody):
    client_id: str | None = Field(default=None, min_length=4, max_length=80)
    broadcast: bool = False


class DataBridgeSourceProbeBody(StrictBody):
    client_id: str | None = Field(default=None, min_length=4, max_length=80)
    mode: Literal["probe", "verify"] = "probe"


class DataBridgeConfirmBody(StrictBody):
    client_id: str = Field(min_length=4, max_length=80)
    job_id: str = Field(min_length=8, max_length=80)


class DataBridgeResultBody(DataBridgeConfirmBody):
    ok: bool = Field(strict=True)
    result: dict[str, Any] | None = None
    error_code: str | None = Field(default=None, max_length=64)


class DataBridgeDisconnectBody(StrictBody):
    client_id: str | None = Field(default=None, min_length=4, max_length=80)


class DataBridgeQueryBody(StrictBody):
    query: dict[str, Any]
    timeout_seconds: float = Field(default=25.0, ge=1.0, le=60.0)


class AdminAlertConfigBody(StrictBody):
    enabled: bool | None = None
    provider: str | None = Field(default=None, max_length=32)
    webhook_url: str | None = Field(default=None, max_length=1024)
    clear_webhook: bool = False
    cooldown_seconds: int | None = Field(default=None, ge=30, le=86400)
    events: dict[str, bool] | None = None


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

    app = FastAPI(title="Research Workbench Private Server", lifespan=lifespan)
    shield = security_shield or GatewaySecurityShield()
    quota_tracker = StorageQuotaTracker()
    templates_store = SharedTemplatesStore(accounts.root / "shared")
    watchlists_store = SharedWatchlistsStore(accounts.root / "shared")
    reports_store = SharedReportsStore(accounts.root / "shared")
    alert_notifier = AdminAlertNotifier(accounts.root / "shared" / "admin_alerts.json")
    app.state.security_shield = shield
    app.state.quota_tracker = quota_tracker
    app.state.shared_templates = templates_store
    app.state.shared_watchlists = watchlists_store
    app.state.shared_reports = reports_store
    app.state.admin_alerts = alert_notifier

    def _fire_admin_alert(event_type: str, dedupe_key: str, title: str, detail: str) -> None:
        if event_type not in ALERT_EVENT_TYPES:
            return
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(
                asyncio.to_thread(
                    alert_notifier.notify,
                    event_type,
                    dedupe_key=dedupe_key,
                    title=title,
                    detail=detail,
                )
            )
        except RuntimeError:
            alert_notifier.notify(event_type, dedupe_key=dedupe_key, title=title, detail=detail)

    app.state.accounts = accounts
    app.state.pool = pool
    app.state.system_snapshot = gateway_snapshot_reader(accounts, pool)

    def _apply_extra_headers(response: Response) -> Response:
        for header_name, header_value in EXTRA_SECURITY_HEADERS.items():
            response.headers.setdefault(header_name, header_value)
        return response

    def _shield_response(decision: ShieldDecision) -> JSONResponse:
        code = decision.error_code or "rate_limited"
        if code in {
            "security_ip_temporarily_blocked",
            "login_temporarily_locked",
            "bearer_bruteforce",
        }:
            _fire_admin_alert(
                "ip_ban",
                dedupe_key=f"shield:{code}",
                title=f"安全拦截告警：{code}",
                detail=f"网关安全盾触发自动封禁/锁定（{code}），请前往「设置 → 安全与审计」查看明细。",
            )
        elif code in {"rate_limited", "bearer_rate_limited"}:
            _fire_admin_alert(
                "high_frequency",
                dedupe_key=f"rate:{code}",
                title="高频异常请求限流",
                detail=f"网关触发限流保护（{code}），可前往「设置 → 安全与审计」核对调用排行。",
            )
        resp = error(code, decision.status_code)
        if decision.retry_after is not None:
            resp.headers["Retry-After"] = str(decision.retry_after)
        return _apply_extra_headers(resp)

    @app.get("/robots.txt")
    async def robots_txt():
        return _apply_extra_headers(PlainTextResponse(ROBOTS_TXT_BODY))

    if fingpt is not None:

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

    if facade is not None:
        app.state.mcp_facade = facade
        app.router.routes.extend(facade.routes)

        async def _check_harness_user_policy(user_id: str) -> JSONResponse | None:
            gov = await asyncio.to_thread(accounts.get_user_governance, user_id)
            expires_at = gov.get("expires_at")
            if expires_at is not None and accounts._now() >= float(expires_at):
                return error("account_expired", 403, message="账号已过期，请联系管理员续期。")
            if not gov.get("allow_mcp_harness", True):
                return error("mcp_harness_disabled", 403)
            return None

        @app.post("/mcp/harness")
        async def harness_mcp_post(request: Request):
            client_ip = getattr(request.state, "client_ip", shield.resolve_client_ip(request))
            bearer_gate = shield.check_bearer_allowed(client_ip)
            if not bearer_gate.allowed:
                return _shield_response(bearer_gate)
            auth_header = request.headers.get("authorization", "").strip()
            user_id: str | None = None
            username: str | None = None
            if auth_header.lower().startswith("bearer "):
                raw_pat = auth_header[7:].strip()
                try:
                    rec = await asyncio.to_thread(
                        facade.harness.tokens.verify_token,
                        raw_pat,
                        issuer=origin,
                        resource=f"{origin}/mcp/harness",
                    )
                    user_id = rec.user_id
                    await asyncio.to_thread(accounts.touch_last_active, user_id)
                    try:
                        harness_user = await asyncio.to_thread(accounts.get_user, user_id)
                        username = harness_user.username
                    except AccountError:
                        username = None
                except AccountError:
                    shield.record_bearer_failure(client_ip, path="/mcp/harness")
            rate_gate = shield.check_rate_limit(request, client_ip, user_id, username=username)
            if not rate_gate.allowed:
                return _shield_response(rate_gate)
            if user_id is not None:
                denied = await _check_harness_user_policy(user_id)
                if denied is not None:
                    return denied
            response = await facade.harness.handle(request)
            if username is not None and response.status_code < 400:
                shield.record_user_call(username, "harness")
            return response

        @app.get("/mcp/harness")
        async def harness_mcp_get(request: Request):
            client_ip = getattr(request.state, "client_ip", shield.resolve_client_ip(request))
            bearer_gate = shield.check_bearer_allowed(client_ip)
            if not bearer_gate.allowed:
                return _shield_response(bearer_gate)
            auth_header = request.headers.get("authorization", "").strip()
            user_id: str | None = None
            username: str | None = None
            if auth_header.lower().startswith("bearer "):
                raw_pat = auth_header[7:].strip()
                try:
                    rec = await asyncio.to_thread(
                        facade.harness.tokens.verify_token,
                        raw_pat,
                        issuer=origin,
                        resource=f"{origin}/mcp/harness",
                    )
                    user_id = rec.user_id
                    await asyncio.to_thread(accounts.touch_last_active, user_id)
                    try:
                        harness_user = await asyncio.to_thread(accounts.get_user, user_id)
                        username = harness_user.username
                    except AccountError:
                        username = None
                except AccountError:
                    shield.record_bearer_failure(client_ip, path="/mcp/harness")
            rate_gate = shield.check_rate_limit(request, client_ip, user_id, username=username)
            if not rate_gate.allowed:
                return _shield_response(rate_gate)
            if user_id is not None:
                denied = await _check_harness_user_policy(user_id)
                if denied is not None:
                    return denied
            return await facade.harness.handle(request)

    configure_system_impact(app, pool, client)
    app.include_router(system_impact_router)
    configure_system_routes(app, accounts, pool, impact_source=app.state.system_impact_source)
    configure_plugins(app, accounts, pool, client)
    app.include_router(plugin_router)
    app.include_router(retention_router)
    configure_watchlist_runs(app, accounts, watchlists_store)
    app.include_router(watchlist_runs_router)
    configure_team_handoff(app, accounts)
    app.include_router(team_handoff_router)
    check_handoff, forward_handoff = report_handoff_bridge.handlers(
        accounts, pool, app.state.watchlist_runs
    )

    @app.post("/api/server/internal/report-handoff/check", include_in_schema=False)
    async def check_report_handoff(request: Request):
        return await check_handoff(request)

    app.include_router(recovery_router)
    app.include_router(versions_router)
    data_bridge = LocalDataBridgeBroker()
    bridge_tokens = facade.harness.tokens if facade is not None else None
    app.state.data_bridge = data_bridge
    app.include_router(system_router)
    # One server-owned news store, outside every user's DSH/data/credential namespace.
    # Constructing the default bridge does no I/O and never starts a runtime or DB.
    app.state.ai_news = (ai_news_factory or create_ai_news_service)(
        Path(__file__).resolve().parents[3], accounts.root / "shared"
    )
    app.state.aihot = app.state.ai_news.reader
    app.include_router(aihot_router)
    app.include_router(ai_news_router)

    def original_reading(request: Request) -> bool:
        user = request.state.user
        return (
            user is not None
            and user.id == getattr(pool, "primary_user_id", None)
            and not getattr(pool, "service_only", False)
            and request.url.path.startswith("/api/research/aihot/")
        )

    @app.exception_handler(AccountError)
    async def account_error(request, exc):
        return error(exc.code, exc.status, message=getattr(exc, "message", None))

    @app.exception_handler(DataBridgeError)
    async def data_bridge_error(request, exc):
        return error(exc.code, exc.status)

    @app.exception_handler(PluginError)
    async def plugin_error(request, exc):
        return error(exc.code, exc.status)

    @app.exception_handler(SharedTemplatesError)
    async def shared_templates_error(request, exc):
        return error(exc.code, exc.status, message=getattr(exc, "message", None))

    @app.exception_handler(SharedWatchlistsError)
    async def shared_watchlists_error(request, exc):
        return error(exc.code, exc.status, message=getattr(exc, "message", None))

    @app.exception_handler(SharedReportsError)
    async def shared_reports_error(request, exc):
        return error(exc.code, exc.status, message=getattr(exc, "message", None))

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request, exc):
        return error("invalid_request", 422)

    @app.exception_handler(Exception)
    async def unexpected_error(request, exc):
        log.error("multiuser_request_failed", error_type=type(exc).__name__)
        return error("server_request_failed", 503)

    def _deployment_fenced() -> bool:
        return any(
            path is not None and (path.exists() or path.is_symlink())
            for path in (
                getattr(pool, "deployment_path", None),
                getattr(pool, "deploy_journal_path", None),
            )
        )

    def _resolve_gateway_revision() -> str | None:
        pool_rev = getattr(pool, "revision", None)
        if isinstance(pool_rev, str) and re.fullmatch(r"[a-f0-9]{40}", pool_rev):
            return pool_rev
        env_rev = os.environ.get("RESEARCH_RESIDENT_REVISION")
        if isinstance(env_rev, str) and re.fullmatch(r"[a-f0-9]{40}", env_rev):
            return env_rev
        project_root = Path(__file__).resolve().parents[3]
        release_meta = project_root / ".rwb-release.json"
        try:
            info = release_meta.lstat()
            if (
                not stat.S_ISLNK(info.st_mode)
                and stat.S_ISREG(info.st_mode)
                and info.st_size <= 64 * 1024
            ):
                data = json.loads(release_meta.read_text(encoding="utf-8"))
                rev = data.get("revision") if isinstance(data, dict) else None
                if isinstance(rev, str) and re.fullmatch(r"[a-f0-9]{40}", rev):
                    return rev
        except (OSError, TypeError, ValueError, json.JSONDecodeError):
            pass
        try:
            dot_git = project_root / ".git"
            git_dir: Path | None = None
            if dot_git.is_dir():
                git_dir = dot_git
            elif dot_git.is_file():
                marker = dot_git.read_text(encoding="utf-8").strip()
                if marker.startswith("gitdir:"):
                    raw_dir = marker.split(":", 1)[1].strip()
                    cand = Path(raw_dir)
                    git_dir = cand if cand.is_absolute() else (project_root / cand).resolve()
            if git_dir is not None:
                head_text = (git_dir / "HEAD").read_text(encoding="utf-8").strip()
                if re.fullmatch(r"[a-f0-9]{40}", head_text):
                    return head_text
                if head_text.startswith("ref:"):
                    ref_name = head_text.split(":", 1)[1].strip()
                    search_dirs = [git_dir]
                    common_file = git_dir / "commondir"
                    if common_file.is_file():
                        common_raw = common_file.read_text(encoding="utf-8").strip()
                        common_path = Path(common_raw)
                        search_dirs.append(
                            common_path
                            if common_path.is_absolute()
                            else (git_dir / common_path).resolve()
                        )
                    for base_dir in search_dirs:
                        ref_path = base_dir / ref_name
                        if ref_path.is_file():
                            rev = ref_path.read_text(encoding="utf-8").strip()
                            if re.fullmatch(r"[a-f0-9]{40}", rev):
                                return rev
                        packed = base_dir / "packed-refs"
                        if packed.is_file():
                            for line in packed.read_text(encoding="utf-8").splitlines():
                                if not line or line.startswith(("#", "^")):
                                    continue
                                parts = line.split(" ", 1)
                                if (
                                    len(parts) == 2
                                    and parts[1].strip() == ref_name
                                    and re.fullmatch(r"[a-f0-9]{40}", parts[0].strip())
                                ):
                                    return parts[0].strip()
        except (OSError, ValueError):
            pass
        return None

    gateway_revision = _resolve_gateway_revision()

    def check_system_session(token: str, expected: Account) -> None:
        fresh = accounts.authenticate(token, require_current_password=True)
        if (
            fresh is None
            or fresh.id != expected.id
            or fresh.role != expected.role
            or not fresh.enabled
        ):
            raise AccountError("account_changed", 401)

    @app.middleware("http")
    async def boundary(request: Request, call_next):
        if _deployment_fenced() and request.url.path != "/api/server/health":
            log.info("multiuser_deployment_fenced")
            return error("server_maintenance", 503)
        maintenance = getattr(pool, "maintenance_path", None)
        if (
            maintenance is not None
            and (maintenance.exists() or maintenance.is_symlink())
            and request.method not in {"GET", "HEAD"}
            and request.url.path not in {"/api/server/login", "/api/server/logout"}
        ):
            return error("server_maintenance", 503)
        if request.headers.get("host", "").lower() != authority:
            return error("server_host_denied", 403)
        client_ip = shield.resolve_client_ip(request)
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
            or (facade is not None and request.url.path in MACHINE_PATHS)
            or (fingpt is not None and request.url.path in FINGPT_MACHINE)
            or request.url.path in DATA_BRIDGE_MACHINE_PATHS
            or bearer_bridge_read
        )
        preflight = shield.check_request_preflight(request, client_ip, is_machine=machine)
        if not preflight.allowed:
            return _shield_response(preflight)
        cross_site = request.headers.get("sec-fetch-site") == "cross-site"
        oauth_navigation = cross_site and _weknora_oauth_navigation(request, facade)
        fingpt_navigation = fingpt is not None and fingpt.navigation(request)
        document_navigation = cross_site and documentation_navigation(request)
        home_entry = cross_site and home_navigation(request)
        if (
            (supplied_origin is not None and supplied_origin != origin)
            or (
                cross_site
                and not oauth_navigation
                and not fingpt_navigation
                and not document_navigation
                and not home_entry
            )
            or (not machine and request.method not in {"GET", "HEAD"} and supplied_origin != origin)
        ):
            return error("server_origin_denied", 403)
        raw_path = request.scope.get("raw_path", b"").split(b"?", 1)[0].lower()
        if any(value in raw_path for value in (b"%2f", b"%5c", b"%00", b"%2e", b"\\")):
            return error("server_path_denied", 403)
        if request.url.path.startswith("/static/") and request.url.path.endswith(".html"):
            return error("server_entry_required", 403)
        try:
            length = int(request.headers.get("content-length", "0"))
        except ValueError:
            return error("invalid_request", 400)
        if length < 0 or length > MAX_REQUEST_BYTES:
            return error("request_too_large", 413)
        if home_entry:
            prefix = _forwarded_prefix(request)
            target_home = f"{prefix}/" if prefix else "/"
            log.info("multiuser_home_navigation")
            return HTMLResponse(
                f'<!doctype html><title>返回 Research Web</title><script>location.replace("{target_home}")</script>',
                headers={
                    "Cache-Control": "no-store",
                    "Content-Security-Policy": "default-src 'none'; script-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
                    "Referrer-Policy": "no-referrer",
                },
            )
        public = request.url.path in {
            "/auth",
            "/robots.txt",
            "/api/server/login",
            "/api/server/logout",
            "/api/server/health",
        } or request.url.path.startswith(("/static/", "/server-static/"))
        try:
            if machine:
                request.state.user = None
                if internal_handoff or request.url.path in DATA_BRIDGE_MACHINE_PATHS:
                    response = await call_next(request)
                    response.headers["Cache-Control"] = "no-store"
                    response.headers["X-Accel-Buffering"] = "no"
                    return _apply_extra_headers(response)
                # The AS explicitly uses browser login only for /authorize.
                # Resource server and token routes authenticate independently.
                return _apply_extra_headers(await call_next(request))
            try:
                user = (
                    None
                    if oauth_navigation
                    else await asyncio.to_thread(accounts.authenticate, _session_token(request))
                )
            except AccountError as exc:
                if public and exc.code == "account_expired":
                    user = None
                else:
                    raise
            request.state.user = user
            if request.url.path != "/api/server/login":
                rate_gate = shield.check_rate_limit(
                    request,
                    client_ip,
                    user.id if user is not None else None,
                    username=user.username if user is not None else None,
                )
                if not rate_gate.allowed:
                    return _shield_response(rate_gate)
            if user is None and not public:
                if request.url.path in {"/", "/account"}:
                    return RedirectResponse(
                        _with_prefix(_forwarded_prefix(request), "/auth"), status_code=303
                    )
                return error("login_required", 401)
            if user is not None and request.url.path != "/api/server/logout":
                session_cookie = _session_token(request)
                request_ua = request.headers.get("user-agent")

                def _touch_activity() -> None:
                    accounts.touch_last_active(user.id)
                    if session_cookie:
                        accounts.touch_session(session_cookie, user_agent=request_ua)

                await asyncio.to_thread(_touch_activity)
            news = ai_path(request.url.path)
            news_admin = request.url.path in {
                "/api/research/ai-news/status",
                "/api/research/ai-news/control",
            }
            if news:
                if user is None:
                    return error("login_required", 401)
                # Tailscale terminates HTTPS before this loopback HTTP gateway. RSS links
                # use the operator-validated origin scheme, never forwarded browser headers.
                request.scope["scheme"] = urlsplit(origin).scheme
                if "//" in request.url.path or "\\" in request.url.path:
                    return error("server_path_denied", 403)
                if not page_matches(request, user):
                    return error("account_changed", 401)
                if news_admin:
                    if user.role != "admin":
                        log.warning("multiuser_ai_news_admin_denied", user_id=user.id)
                        return error("administrator_required", 403)
                    expected = "POST" if request.url.path.endswith("/control") else "GET"
                    if request.method != expected:
                        return error("method_not_allowed", 405)
                elif not (
                    request.method in {"GET", "HEAD"}
                    and (
                        request.url.path.startswith("/api/research/aihot/")
                        or AI_FEED.fullmatch(request.url.path)
                    )
                ):
                    return error("not_found", 404)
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
                if length > maximum:
                    return error("request_too_large", 413)
                parts = []
                size = 0
                async for chunk in request.stream():
                    size += len(chunk)
                    if size > maximum:
                        return error("request_too_large", 413)
                    parts.append(chunk)
                # Starlette's cached request replays this bounded body to the route.
                request._body = b"".join(parts)
                if user is not None:
                    fresh = await asyncio.to_thread(accounts.authenticate, _session_token(request))
                    if fresh is None or fresh.id != user.id:
                        return error("login_required", 401)
                    request.state.user = fresh
                    if news_admin and fresh.role != "admin":
                        return error("administrator_required", 403)
                    if news_admin:
                        log.info("multiuser_ai_news_control_admitted", user_id=fresh.id)
            system_read = request.url.path in {
                "/api/server/system/business",
                "/api/server/system/diagnostics",
                "/api/server/system/inventory",
                "/api/server/system/recovery",
                "/api/server/system/retention",
                "/api/server/system/versions",
            }
            if system_read and user is not None:
                await asyncio.to_thread(check_system_session, _session_token(request), user)
            impact = request.url.path == "/api/server/system/impact" and user is not None
            if impact:
                governance = await asyncio.to_thread(accounts.get_user_governance, user.id)
                if governance.get("must_change_password"):
                    return error("password_change_required", 403)
            # Preserve the attached owner's original UI/API version pair. Shared
            # news rollout remains independent from this authentication cutover.
            response = (
                await proxy(request.url.path.lstrip("/"), request)
                if original_reading(request)
                else await call_next(request)
            )
            if system_read and user is not None:
                await asyncio.to_thread(check_system_session, _session_token(request), user)
            if impact:
                fresh = await asyncio.to_thread(accounts.authenticate, _session_token(request))
                if (
                    fresh is None
                    or fresh.id != user.id
                    or fresh.role != user.role
                    or not fresh.enabled
                ):
                    return error("account_changed", 401)
                governance = await asyncio.to_thread(accounts.get_user_governance, fresh.id)
                if governance.get("must_change_password"):
                    return error("password_change_required", 403)
            if news:
                # AI responses are bounded complete JSON/XML/image reads, not tenant SSE.
                fresh = await asyncio.to_thread(accounts.authenticate, _session_token(request))
                if fresh is None or user is None or fresh.id != user.id:
                    return error("login_required", 401)
                if news_admin and fresh.role != "admin":
                    return error("administrator_required", 403)
        except AccountError as exc:
            response = error(exc.code, exc.status, message=getattr(exc, "message", None))
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Referrer-Policy": (
                    "same-origin"
                    if facade is not None
                    and request.method == "GET"
                    and request.url.path in {"/mcp/consent", "/mcp/applications"}
                    else "no-referrer"
                ),
            }
        )
        response.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self' data:; connect-src 'self'; frame-src 'self'"
            + (" " + fingpt_config.origin if fingpt_config else "")
            + "; object-src 'none'; frame-ancestors 'none'",
        )
        return _apply_extra_headers(response)

    def admin(request: Request):
        user = request.state.user
        if user is None or user.role != "admin":
            raise AccountError("administrator_required", 403)
        return user

    @app.post("/api/server/login")
    async def login(body: Login, request: Request):
        client_ip = getattr(request.state, "client_ip", shield.resolve_client_ip(request))
        login_gate = shield.check_login_allowed(client_ip, body.username)
        if not login_gate.allowed:
            return _shield_response(login_gate)
        try:
            token, user = await asyncio.to_thread(
                accounts.login,
                body.username,
                body.password,
                user_agent=request.headers.get("user-agent"),
            )
        except AccountError:
            shield.record_login_result(client_ip, body.username, success=False)
            raise
        # A successful Set-Cookie replaces this browser session. Retire only its
        # previous cookie so its in-flight results cannot survive a same-user login.
        previous = request.cookies.get(COOKIE)
        if previous and previous != token:
            await asyncio.to_thread(accounts.logout, previous)
        shield.record_login_result(client_ip, body.username, success=True)
        prefix = _forwarded_prefix(request)
        cookie_path = f"{prefix}/" if prefix else "/"
        payload = {"user": user.public()}
        if facade is not None:
            from ..mcp_facade.oauth_views import validated_login_return

            target = validated_login_return(body.return_to)
            if target:
                payload["return_to"] = target
        response = JSONResponse(payload)
        response.set_cookie(
            COOKIE,
            token,
            max_age=SESSION_TTL_SECONDS,
            httponly=True,
            secure=secure,
            samesite="strict",
            path=cookie_path,
        )
        log.info("multiuser_login", user_id=user.id)
        return response

    @app.post("/api/server/logout")
    async def logout(request: Request):
        await asyncio.to_thread(accounts.logout, request.cookies.get(COOKIE, ""))
        prefix = _forwarded_prefix(request)
        cookie_path = f"{prefix}/" if prefix else "/"
        doc_cookie_path = _with_prefix(prefix, DOCUMENT_PREFIX)
        response = JSONResponse({"ok": True})
        response.delete_cookie(
            COOKIE, path=cookie_path, secure=secure, httponly=True, samesite="strict"
        )
        response.delete_cookie(
            DOCUMENT_COOKIE, path=doc_cookie_path, secure=secure, httponly=True, samesite="lax"
        )
        return response

    def _resolve_primary_user_id() -> str | None:
        primary_id = getattr(pool, "primary_user_id", None)
        if primary_id is None:
            primary_storage = getattr(getattr(pool, "config", None), "primary_storage", None)
            primary_id = getattr(primary_storage, "user_id", None)
        return primary_id

    def _resolve_additional_max_instances() -> int | None:
        private_pool = getattr(pool, "private_pool", None)
        if private_pool is None:
            return None
        cfg = getattr(private_pool, "config", None)
        val = getattr(cfg, "max_instances", None)
        return val if isinstance(val, int) and val > 0 else 1

    def _resolve_max_instances() -> int:
        additional = _resolve_additional_max_instances()
        if additional is not None:
            has_separate_primary = _resolve_primary_user_id() is not None and not getattr(
                pool, "service_only", False
            )
            return additional + (1 if has_separate_primary else 0)
        cfg = getattr(pool, "config", None)
        val = getattr(cfg, "max_instances", None)
        if isinstance(val, int) and val > 0:
            return val
        return 10

    def _user_storage_bytes(user_id: str) -> int:
        return quota_tracker.get_used_bytes(user_id, pool)

    def _quota_exceeded_response(used_bytes: int, quota_bytes: int) -> JSONResponse:
        _fire_admin_alert(
            "quota_or_expiry",
            dedupe_key=f"quota:{used_bytes // (10 * 1024 * 1024)}",
            title="用户服务端空间配额超限 (507)",
            detail=f"当前已用 {used_bytes / (1024 * 1024):.1f} MiB / 配额 {quota_bytes / (1024 * 1024):.1f} MiB，写入请求已被拦截。",
        )
        return JSONResponse(
            {
                "error": "storage_quota_exceeded",
                "message": QUOTA_EXCEEDED_MESSAGE,
                "used_bytes": int(used_bytes),
                "quota_bytes": int(quota_bytes),
            },
            status_code=507,
        )

    @staticmethod
    def _is_quota_gated_proxy_request(method: str, req_path: str) -> bool:
        if method not in {"POST", "PUT", "PATCH"}:
            return False
        if req_path.startswith(("/api/research/data/tools/", "/api/research/probes/")):
            return False
        if req_path in {
            "/api/research/sessions/search",
            "/api/research/runtime/refresh",
            "/api/research/runtime/model/test",
            "/api/research/operations/storage/cleanup",
        }:
            return False
        if method == "POST":
            parts = req_path.split("/")
            if (
                len(parts) == 6
                and parts[:4] == ["", "api", "research", "delivery-channels"]
                and parts[5] == "test"
                and parts[4] not in {"", ".", ".."}
            ):
                return False
        return not (req_path.startswith("/api/research/sessions/") and req_path.endswith("/cancel"))

    @app.get("/api/server/me")
    async def me(request: Request):
        active_sessions = await asyncio.to_thread(
            accounts.active_session_count, request.state.user.id
        )
        gov = await asyncio.to_thread(accounts.get_user_governance, request.state.user.id)
        used_bytes = await asyncio.to_thread(_user_storage_bytes, request.state.user.id)
        quota_bytes = resolve_user_quota_bytes(gov.get("quota_bytes"))
        q_summary = quota_summary(used_bytes, quota_bytes)
        return {
            "fingpt_workspace": fingpt is not None,
            "user": {
                **request.state.user.public(),
                **({"mcp_readonly_enabled": True} if facade is not None else {}),
            },
            "email": gov["email"],
            "user_group": gov.get("user_group"),
            "must_change_password": bool(gov.get("must_change_password", False)),
            "primary": request.state.user.id == _resolve_primary_user_id(),
            "valuation_session": _valuation_session(_session_token(request)),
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
            return error("login_required", 401)
        revoked = await asyncio.to_thread(
            accounts.change_password,
            request.state.user.id,
            body.current_password,
            body.new_password,
            keep_token=request.cookies.get(COOKIE, ""),
        )
        return {"ok": True, "revoked_sessions": revoked}

    @app.get("/api/server/me/sessions")
    async def list_own_sessions(request: Request):
        if request.state.user is None:
            return error("login_required", 401)
        items = await asyncio.to_thread(
            accounts.list_sessions,
            request.state.user.id,
            current_token=request.cookies.get(COOKIE, ""),
        )
        return {"items": items, "active_sessions": len(items)}

    @app.delete("/api/server/me/sessions/{session_id}")
    async def revoke_own_session(session_id: str, request: Request):
        if request.state.user is None:
            return error("login_required", 401)
        await asyncio.to_thread(
            accounts.revoke_session,
            request.state.user.id,
            session_id,
            current_token=request.cookies.get(COOKIE, ""),
        )
        active_sessions = await asyncio.to_thread(
            accounts.active_session_count, request.state.user.id
        )
        return {"ok": True, "active_sessions": active_sessions}

    @app.post("/api/server/me/sessions/revoke-others")
    async def revoke_other_sessions(request: Request):
        if request.state.user is None:
            return error("login_required", 401)
        revoked = await asyncio.to_thread(
            accounts.revoke_other_sessions,
            request.state.user.id,
            request.cookies.get(COOKIE, ""),
        )
        active_sessions = await asyncio.to_thread(
            accounts.active_session_count, request.state.user.id
        )
        return {"ok": True, "revoked": revoked, "active_sessions": active_sessions}

    def _request_public_base(request: Request) -> str:
        prefix = _forwarded_prefix(request)
        xf_host = request.headers.get("x-forwarded-host", "").strip().lower()
        xf_proto = request.headers.get("x-forwarded-proto", "").strip().lower()
        scheme = xf_proto if xf_proto in {"http", "https"} else urlsplit(origin).scheme
        if xf_host and re.fullmatch(r"[a-z0-9.-]+(?::[0-9]{1,5})?\Z", xf_host):
            return f"{scheme}://{xf_host}{prefix}"
        req_host = request.headers.get("host", "").strip().lower()
        if req_host and re.fullmatch(r"[a-z0-9.-]+(?::[0-9]{1,5})?\Z", req_host):
            return f"{scheme}://{req_host}{prefix}"
        return f"{origin}{prefix}"

    @app.get("/api/server/me/mcp-tokens")
    async def list_own_mcp_tokens(request: Request):
        if facade is None:
            return error("mcp_disabled", 404)
        if request.state.user is None:
            return error("login_required", 401)
        items = await asyncio.to_thread(facade.harness.tokens.list_tokens, request.state.user.id)
        gov = await asyncio.to_thread(accounts.get_user_governance, request.state.user.id)
        conn = await asyncio.to_thread(
            facade.harness.tokens.connectivity_summary, request.state.user.id
        )
        return {
            "items": [item.public() for item in items],
            "allowed": bool(gov.get("allow_mcp_harness", True)),
            "endpoint_url": f"{_request_public_base(request)}/mcp/harness",
            "last_connected_at": conn["last_connected_at"],
            "last_client_hint": conn["last_client_hint"],
        }

    @app.post("/api/server/me/mcp-tokens", status_code=201)
    async def create_own_mcp_token(body: CreateMCPToken, request: Request):
        if facade is None:
            return error("mcp_disabled", 404)
        if request.state.user is None:
            return error("login_required", 401)
        gov = await asyncio.to_thread(accounts.get_user_governance, request.state.user.id)
        if gov.get("must_change_password"):
            return error(
                "password_change_required",
                403,
                message="首次登录请先修改初始密码后再继续使用。",
            )
        raw, info = await asyncio.to_thread(
            facade.harness.tokens.create_token,
            request.state.user.id,
            label=body.label,
            ttl_days=body.ttl_days,
        )
        return {"token": raw, "item": info.public()}

    @app.delete("/api/server/me/mcp-tokens/{token_id}")
    async def revoke_own_mcp_token(token_id: str, request: Request):
        if facade is None:
            return error("mcp_disabled", 404)
        if request.state.user is None:
            return error("login_required", 401)
        await asyncio.to_thread(facade.harness.tokens.revoke_token, request.state.user.id, token_id)
        return {"ok": True}

    @app.get("/api/server/users/{user_id}/mcp-tokens")
    async def admin_list_mcp_tokens(user_id: str, request: Request):
        admin(request)
        if facade is None:
            return error("mcp_disabled", 404)
        items = await asyncio.to_thread(facade.harness.tokens.list_tokens, user_id)
        return {"items": [item.public() for item in items]}

    @app.post("/api/server/users/{user_id}/mcp-tokens", status_code=201)
    async def admin_create_mcp_token(user_id: str, body: CreateMCPToken, request: Request):
        admin(request)
        if facade is None:
            return error("mcp_disabled", 404)
        raw, info = await asyncio.to_thread(
            facade.harness.tokens.create_token,
            user_id,
            label=body.label,
            ttl_days=body.ttl_days,
        )
        return {"token": raw, "item": info.public()}

    @app.post("/api/server/users/{user_id}/mcp-tokens/revoke-all")
    async def admin_revoke_all_mcp_tokens(user_id: str, request: Request):
        admin(request)
        if facade is None:
            return error("mcp_disabled", 404)
        revoked = await asyncio.to_thread(facade.harness.tokens.revoke_all_tokens, user_id)
        return {"ok": True, "revoked": revoked}

    @app.delete("/api/server/users/{user_id}/mcp-tokens/{token_id}")
    async def admin_revoke_mcp_token(user_id: str, token_id: str, request: Request):
        admin(request)
        if facade is None:
            return error("mcp_disabled", 404)
        await asyncio.to_thread(facade.harness.tokens.revoke_token, user_id, token_id)
        return {"ok": True}

    def _bridge_bearer_user_id(request: Request) -> str:
        if bridge_tokens is None:
            raise DataBridgeError("data_bridge_disabled", 404)
        client_ip = getattr(request.state, "client_ip", shield.resolve_client_ip(request))
        bearer_gate = shield.check_bearer_allowed(client_ip)
        if not bearer_gate.allowed:
            raise AccountError(bearer_gate.error_code or "bearer_rate_limited", 429)
        header = request.headers.get("authorization", "").strip()
        if not header.lower().startswith("bearer "):
            shield.record_bearer_failure(client_ip, path=request.url.path)
            raise AccountError("invalid_mcp_token", 401)
        raw_token = header[7:].strip()
        try:
            record = bridge_tokens.verify_token(
                raw_token,
                issuer=origin,
                resource=f"{origin}/api/server/data-bridge",
            )
        except AccountError:
            shield.record_bearer_failure(client_ip, path=request.url.path)
            raise
        rate_gate = shield.check_rate_limit(request, client_ip, record.user_id)
        if not rate_gate.allowed:
            raise AccountError(rate_gate.error_code or "rate_limited", 429)
        gov = accounts.get_user_governance(record.user_id)
        expires_at = gov.get("expires_at")
        if expires_at is not None and accounts._now() >= float(expires_at):
            raise AccountError("account_expired", 403, "账号已过期，请联系管理员续期。")
        accounts.touch_last_active(record.user_id)
        request.state.bridge_grant_id = record.grant_id
        return record.user_id

    def _bridge_tenant_user_id(request: Request) -> str:
        user_id = request.headers.get(TENANT_USER_HEADER, "").strip()
        provided_key = request.headers.get(KEY_HEADER, "").strip()
        verify = getattr(pool, "verify_tenant_key", None)
        if not user_id or not provided_key or not callable(verify):
            raise DataBridgeError("tenant_backend_auth_denied", 403)
        if not verify(user_id, provided_key):
            raise DataBridgeError("tenant_backend_auth_denied", 403)
        return user_id

    def _valuation_user(request: Request) -> str:
        user = request.state.user
        if user is None or request.headers.get("X-RWB-Page-User") != user.id:
            raise AccountError("account_changed", 401)
        bindings = request.headers.getlist("X-RWB-Valuation-Session")
        if len(bindings) != 1 or not hmac.compare_digest(
            bindings[0].encode(), _valuation_session(_session_token(request)).encode()
        ):
            raise AccountError("session_revoked", 401)
        if not page_matches(request, user) or user.id == _resolve_primary_user_id():
            raise AccountError("permission_denied", 403)
        return user.id

    def _check_valuation_access(session: str, user_id: str, grant_id: str | None) -> None:
        current = accounts.authenticate(session)
        if current is None or current.id != user_id:
            raise DataBridgeError("session_revoked", 401)
        gov = accounts.get_user_governance(user_id)
        if gov.get("must_change_password") or user_id == _resolve_primary_user_id():
            raise DataBridgeError("permission_denied", 403)
        if grant_id is None:
            return
        if bridge_tokens is None or not gov.get("allow_mcp_harness", True):
            raise DataBridgeError("permission_denied", 403)
        if not any(
            item.id == grant_id
            and not item.revoked
            and (item.expires_at is None or item.expires_at > accounts._now())
            for item in bridge_tokens.list_tokens(user_id)
        ):
            raise DataBridgeError("permission_denied", 403)

    @app.get("/api/server/me/valuation/shared")
    async def shared_valuation(request: Request, symbol: str):
        user_id = _valuation_user(request)
        await asyncio.to_thread(_check_valuation_access, _session_token(request), user_id, None)
        try:
            if valuation_pilot is not None:
                return valuation_pilot.read_shared(user_id, symbol)
            return valuation.shared_valuation(user_id, symbol, grants=valuation_grants)
        except ValueError:
            return error("invalid_request", 400)

    @app.post("/api/server/me/valuation/personal")
    async def personal_valuation(request: Request, body: PersonalValuationBody):
        user_id = _valuation_user(request)
        try:
            query = valuation.personal_query(body.symbol, body.source)
        except ValueError:
            return error("invalid_request", 400)
        session = _session_token(request)
        if valuation_pilot is None or not valuation_pilot.has_personal(user_id):
            raise DataBridgeError("permission_denied", 403)
        binding = data_bridge.personal_binding(user_id)
        permission = valuation_pilot.personal_binding(user_id, binding[0])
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
            if valuation_pilot.personal_binding(user_id, binding[0]) is not permission:
                raise DataBridgeError("permission_denied", 403)
            if data_bridge.personal_binding(user_id) != binding:
                raise DataBridgeError("local_data_bridge_reconnected", 409)

        # Only this HTTP request owns the future. No tenant proxy, snapshot or retry.
        pending = asyncio.create_task(data_bridge.dispatch(user_id, query, authorize=authorize))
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
        user_id = await asyncio.to_thread(_bridge_bearer_user_id, request)
        job = await data_bridge.poll(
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
        user_id = await asyncio.to_thread(_bridge_bearer_user_id, request)
        await data_bridge.confirm(
            user_id,
            client_id=body.client_id,
            job_id=body.job_id,
            grant_id=request.state.bridge_grant_id,
        )
        return {"ok": True}

    @app.post("/api/server/data-bridge/result")
    async def data_bridge_result(body: DataBridgeResultBody, request: Request):
        user_id = await asyncio.to_thread(_bridge_bearer_user_id, request)
        await data_bridge.submit_result(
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
        user_id = await asyncio.to_thread(_bridge_bearer_user_id, request)
        await data_bridge.disconnect(user_id, client_id=body.client_id)
        return {"ok": True}

    @app.get("/api/server/data-bridge/status")
    async def data_bridge_status(request: Request):
        if request.headers.get("authorization", "").lower().startswith("bearer "):
            user_id = await asyncio.to_thread(_bridge_bearer_user_id, request)
        elif request.state.user is not None:
            user_id = request.state.user.id
        else:
            return error("login_required", 401)
        status = await data_bridge.status(user_id)
        primary_user_id = getattr(pool, "primary_user_id", None)
        if primary_user_id is None:
            primary_storage = getattr(getattr(pool, "config", None), "primary_storage", None)
            primary_user_id = getattr(primary_storage, "user_id", None)
        return {**status, "required": user_id != primary_user_id}

    @app.post("/api/server/data-bridge/clear-cache")
    async def data_bridge_clear_cache(
        request: Request,
        client_id: str | None = None,
        body: DataBridgeTargetBody | None = None,
    ):
        if request.state.user is None:
            return error("login_required", 401)
        target = ((body.client_id if body is not None else None) or client_id or "").strip() or None
        result, executed_by = await data_bridge.dispatch_with_device(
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
            return error("login_required", 401)
        target = ((body.client_id if body is not None else None) or client_id or "").strip() or None
        result, executed_by = await data_bridge.dispatch_with_device(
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
            return error("login_required", 401)
        removed = await data_bridge.disconnect(request.state.user.id, client_id=client_id)
        if not removed:
            return error("bridge_device_offline", 404)
        status = await data_bridge.status(request.state.user.id)
        return {
            "ok": True,
            "disconnected": client_id,
            "device_count": status.get("device_count", 0),
        }

    @app.get("/api/server/data-bridge/client-bundle")
    async def data_bridge_client_bundle(request: Request):
        bearer_mode = request.headers.get("authorization", "").lower().startswith("bearer ")
        if bearer_mode:
            user_id = await asyncio.to_thread(_bridge_bearer_user_id, request)
        elif request.state.user is not None:
            user_id = request.state.user.id
        else:
            return error("login_required", 401)
        public_base = _request_public_base(request)
        preset_token: str | None = None
        if not bearer_mode and request.query_params.get("auto_token") != "0" and facade is not None:
            try:
                raw_pat, _info = await asyncio.to_thread(
                    facade.harness.tokens.create_token,
                    user_id,
                    label="本机数据源启动包",
                    ttl_days=None,
                )
                preset_token = raw_pat
            except AccountError:
                log.warning("data_bridge_bundle_auto_token_skipped", user_id=user_id)
        project_root = Path(__file__).resolve().parents[3]
        bundle = await asyncio.to_thread(
            build_client_bundle_zip,
            public_base,
            project_root,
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

    def _request_trusted_public_base(request: Request) -> str:
        """Derive installer/manifest base URL strictly from validated gateway origin + allowlisted proxy hosts."""
        prefix = _forwarded_prefix(request)
        raw_allow = os.environ.get("RESEARCH_WEB_TRUSTED_PUBLIC_HOSTS", "")
        trusted_hosts = {
            h.strip().lower()
            for h in raw_allow.split(",")
            if h.strip() and re.fullmatch(r"[a-z0-9.-]+(?::[0-9]{1,5})?\Z", h.strip().lower())
        }
        xf_host = request.headers.get("x-forwarded-host", "").strip().lower()
        if xf_host and xf_host in trusted_hosts:
            scheme = urlsplit(origin).scheme
            return f"{scheme}://{xf_host}{prefix}"
        return f"{origin}{prefix}"

    @app.get("/api/server/data-bridge/manifest")
    async def data_bridge_manifest(request: Request):
        if request.headers.get("authorization", "").lower().startswith("bearer "):
            await asyncio.to_thread(_bridge_bearer_user_id, request)
        elif request.state.user is None:
            return error("login_required", 401)
        public_base = _request_trusted_public_base(request)
        project_root = Path(__file__).resolve().parents[3]
        try:
            manifest = await asyncio.to_thread(build_client_manifest, public_base, project_root)
        except ValueError as exc:
            return error(str(exc), 400)
        except FileNotFoundError as exc:
            return error(str(exc), 503)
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
            await asyncio.to_thread(_bridge_bearer_user_id, request)
        elif request.state.user is None:
            return error("login_required", 401)
        project_root = Path(__file__).resolve().parents[3]
        script_bytes = await asyncio.to_thread(read_bridge_script_bytes, project_root)
        if script_bytes is None:
            return error("bridge_bundle_unavailable", 503)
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
            await asyncio.to_thread(_bridge_bearer_user_id, request)
        elif request.state.user is None:
            return error("login_required", 401)
        project_root = Path(__file__).resolve().parents[3]
        wheel_bytes = await asyncio.to_thread(read_bridge_cjpy_wheel_bytes, project_root)
        if wheel_bytes is None:
            return error("bridge_cjpy_unavailable", 503)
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
            await asyncio.to_thread(_bridge_bearer_user_id, request)
        elif request.state.user is None:
            return error("login_required", 401)
        public_base = _request_trusted_public_base(request)
        try:
            script_text = build_macos_install_script(public_base)
        except ValueError as exc:
            return error(str(exc), 400)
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
            await asyncio.to_thread(_bridge_bearer_user_id, request)
        elif request.state.user is None:
            return error("login_required", 401)
        public_base = _request_trusted_public_base(request)
        try:
            script_text = build_windows_install_script(public_base)
        except ValueError as exc:
            return error(str(exc), 400)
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
            return error("login_required", 401)
        if not page_matches(request, request.state.user):
            return error("account_changed", 401)
        target = ((body.client_id if body is not None else None) or client_id or "").strip() or None
        broadcast = bool(body.all_devices) if body is not None and not target else False
        outcome = await data_bridge.dispatch_to_devices(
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
            return error("login_required", 401)
        target = (client_id or "").strip() or None
        result, executed_by = await data_bridge.dispatch_with_device(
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
            return error("login_required", 401)
        if not page_matches(request, request.state.user):
            return error("account_changed", 401)
        payload: dict[str, Any] = {}
        if body.cache_max_mb is not None:
            payload["cache_max_mb"] = body.cache_max_mb
        if body.reports_dir is not None:
            payload["reports_dir"] = body.reports_dir.strip()
        if not payload:
            return error("invalid_bridge_preferences", 400)
        result, executed_by = await data_bridge.dispatch_with_device(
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
            return error("login_required", 401)
        if not page_matches(request, request.state.user):
            return error("account_changed", 401)
        result, executed_by = await data_bridge.dispatch_with_device(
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
            return error("login_required", 401)
        user_id = request.state.user.id
        target = (client_id or "").strip() or None
        bridge_status = await data_bridge.status(user_id)
        remote_configs: dict[str, dict[str, Any]] = {}
        upgrade_required = False
        if bridge_status.get("connected"):
            try:
                res, _exec_by = await data_bridge.dispatch_with_device(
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
                    bridge_status = await data_bridge.status(user_id)
                else:
                    log.warning("data_bridge_sources_list_degraded", code=exc.code)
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
            return error("login_required", 401)
        clean_source = source_id.strip().lower()
        if (
            not clean_source
            or len(clean_source) > 64
            or not re.fullmatch(r"[a-z][a-z0-9_]*", clean_source)
        ):
            return error("invalid_source_id", 400)
        user_id = request.state.user.id
        target = (client_id or "").strip() or None
        bridge_status = await data_bridge.status(user_id)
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
            res, executed_by = await data_bridge.dispatch_with_device(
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
            return error("login_required", 401)
        if not page_matches(request, request.state.user):
            return error("account_changed", 401)
        clean_source = source_id.strip().lower()
        if (
            not clean_source
            or len(clean_source) > 64
            or not re.fullmatch(r"[a-z][a-z0-9_]*", clean_source)
        ):
            return error("invalid_source_id", 400)
        user_id = request.state.user.id
        target = (body.client_id or "").strip() or None
        ephemeral_payload = dict(body.payload)
        try:
            outcome = await data_bridge.dispatch_to_devices(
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
        res = outcome.get("result") if isinstance(outcome.get("result"), dict) else {}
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
            return error("login_required", 401)
        if not page_matches(request, request.state.user):
            return error("account_changed", 401)
        clean_source = source_id.strip().lower()
        if (
            not clean_source
            or len(clean_source) > 64
            or not re.fullmatch(r"[a-z][a-z0-9_]*", clean_source)
        ):
            return error("invalid_source_id", 400)
        user_id = request.state.user.id
        target = ((body.client_id if body is not None else None) or client_id or "").strip() or None
        do_broadcast = bool((body.broadcast if body is not None else broadcast) and not target)
        outcome = await data_bridge.dispatch_to_devices(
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
        res = outcome.get("result") if isinstance(outcome.get("result"), dict) else {}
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
            return error("login_required", 401)
        if not page_matches(request, request.state.user):
            return error("account_changed", 401)
        clean_source = source_id.strip().lower()
        if (
            not clean_source
            or len(clean_source) > 64
            or not re.fullmatch(r"[a-z][a-z0-9_]*", clean_source)
        ):
            return error("invalid_source_id", 400)
        user_id = request.state.user.id
        target = (body.client_id if body is not None else None) or None
        mode = body.mode if body is not None else "probe"
        res, executed_by = await data_bridge.dispatch_with_device(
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
        user_id = _bridge_tenant_user_id(request)
        return await data_bridge.status(user_id)

    @app.post("/api/server/internal/data-bridge/query")
    async def internal_data_bridge_query(body: DataBridgeQueryBody, request: Request):
        user_id = _bridge_tenant_user_id(request)
        result, executed_by = await data_bridge.dispatch_with_device(
            user_id, body.query, timeout=body.timeout_seconds
        )
        try:
            bridge_user = await asyncio.to_thread(accounts.get_user, user_id)
            shield.record_user_call(bridge_user.username, "datahub")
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
            return error("login_required", 401)
        bounded_entries = max(1, min(max_entries, 500))
        try:
            return await data_bridge.call_reports_task(
                user.id,
                "reports.list",
                {"subpath": subpath, "max_entries": bounded_entries},
                target_client_id=(client_id or "").strip() or None,
            )
        except DataBridgeError as exc:
            return error(exc.code, LOCAL_REPORTS_ERROR_STATUS.get(exc.code, exc.status))

    @app.get("/api/server/local-reports/file")
    async def read_local_report_file(
        request: Request,
        path: str,
        raw: int = 0,
        client_id: str | None = None,
    ):
        user = request.state.user
        if user is None:
            return error("login_required", 401)
        try:
            result = await data_bridge.call_reports_task(
                user.id,
                "reports.read",
                {"rel_path": path},
                target_client_id=(client_id or "").strip() or None,
            )
        except DataBridgeError as exc:
            return error(exc.code, LOCAL_REPORTS_ERROR_STATUS.get(exc.code, exc.status))
        if raw == 1:
            if result.get("kind") == "pdf":
                b64 = result.get("content_base64")
                if not isinstance(b64, str):
                    return error("invalid_bridge_result", 502)
                try:
                    pdf_bytes = base64.b64decode(b64, validate=True)
                except (ValueError, binascii.Error):
                    return error("invalid_bridge_result", 502)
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

    @app.get("/api/server/health")
    async def health():
        if hasattr(pool, "health"):
            try:
                value = await pool.health()
                if (
                    getattr(pool, "deployment_path", None) is not None
                    or getattr(pool, "deploy_journal_path", None) is not None
                ):
                    value["deployment_fenced"] = _deployment_fenced()
                return {**value, "mcp_readonly_enabled": facade is not None}
            except RuntimeErrorSafe as exc:
                return error(exc.code, exc.status)
        payload = {
            "status": "ready",
            "runtime": "not_started_by_health",
            "execution_mode": (
                "external"
                if getattr(getattr(pool, "config", None), "service_only", False)
                else "embedded"
            ),
            "mcp_readonly_enabled": facade is not None,
        }
        if gateway_revision is not None:
            payload["revision"] = gateway_revision
        return payload

    @app.get("/api/server/users")
    async def users(request: Request):
        admin(request)
        user_list = await asyncio.to_thread(accounts.list_users)
        gov_map = await asyncio.to_thread(accounts.list_governance_map)
        session_counts = await asyncio.to_thread(accounts.active_session_counts)
        token_counts = (
            await asyncio.to_thread(facade.harness.tokens.active_token_counts)
            if facade is not None
            else {}
        )
        snap_getter = getattr(pool, "runtime_snapshots", None)
        snapshots = snap_getter() if callable(snap_getter) else {}
        primary_user_id = _resolve_primary_user_id()
        max_instances = _resolve_max_instances()

        enriched_items = []
        for u in user_list:
            gov = gov_map.get(u.id, {})
            snap = snapshots.get(u.id, {})
            runtime_status = snap.get("runtime_status", "stopped")
            bridge_raw = await data_bridge.status(u.id)
            bridge_online = bool(bridge_raw.get("connected"))
            bridge_sources = list(bridge_raw.get("sources") or [])
            storage_bytes = await asyncio.to_thread(_user_storage_bytes, u.id)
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
        cfg = getattr(pool, "config", None) or getattr(
            getattr(pool, "private_pool", None), "config", None
        )
        additional_max = _resolve_additional_max_instances()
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
        private_pool = getattr(pool, "private_pool", pool)
        user_id = request.state.user.id
        if user_id == getattr(pool, "primary_user_id", None):
            return {"status": "resident_owned"}
        return getattr(private_pool, "discovery_restoration", {}).get(
            user_id, {"status": "not_required"}
        )

    @app.post("/api/server/discovery-tracking/control")
    async def discovery_tracking_control(body: DiscoveryTrackingControl, request: Request):
        user = admin(request)
        if request.headers.get("X-Research-User-Action") != "?1":
            return error("discovery_tracking_control_not_admitted", 403)
        primary_user_id = getattr(pool, "primary_user_id", None)
        target_user_id = body.target_user_id or user.id
        if body.target_user_id is not None and body.target_user_id != primary_user_id:
            await asyncio.to_thread(accounts.get_user, target_user_id)
        checked_at = datetime.now(UTC).isoformat()
        if primary_user_id is not None and target_user_id == primary_user_id:
            if body.action in {"pause", "resume"}:
                log.warning(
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
            log.info("discovery_tracking_controlled", action=body.action, scope="resident_owned")
            return {
                "ok": True,
                "action": body.action,
                "target_user_id": target_user_id,
                "status": "resident_owned",
                "controlled": True,
                "paused": False,
                "checked_at": checked_at,
            }
        private_pool = getattr(pool, "private_pool", pool)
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
        log.info(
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
        admin(request)
        user = await asyncio.to_thread(
            accounts.create_user,
            body.username,
            body.password,
            body.role,
            email=body.email,
            must_change_password=body.must_change_password,
        )
        return {"user": user.public()}

    @app.post("/api/server/users/batch")
    async def batch_create_users(body: BatchCreateUsers, request: Request):
        admin(request)
        has_items = body.items is not None
        has_csv = body.csv_text is not None
        if has_items == has_csv:
            return error("invalid_request", 400)
        rows_to_create: list[tuple[int, str, str | None, str, str | None]] = []
        if has_items:
            assert body.items is not None
            if len(body.items) > 100:
                return error("batch_limit_exceeded", 400)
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
                return error("batch_limit_exceeded", 400)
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
                    accounts.create_user,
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
        log.info(
            "multiuser_batch_users_processed",
            created_count=len(created),
            error_count=len(errors),
        )
        return {"created": created, "errors": errors}

    @app.patch("/api/server/users/{user_id}")
    async def set_enabled(user_id: str, body: UserStatus, request: Request):
        admin(request)
        has_enabled = "enabled" in body.model_fields_set
        has_email = "email" in body.model_fields_set
        if not has_enabled and not has_email:
            return error("invalid_request", 400)
        if has_enabled:
            if body.enabled is None:
                raise AccountError("invalid_enabled")
            if not body.enabled and user_id == _resolve_primary_user_id():
                raise AccountError("primary_account_protected", 409)
        user = None
        if has_email:
            email_val = body.email.strip() if isinstance(body.email, str) else None
            if email_val == "":
                email_val = None
            user = await asyncio.to_thread(accounts.set_email, user_id, email_val)
        if has_enabled:
            assert body.enabled is not None
            user = await asyncio.to_thread(accounts.set_enabled, user_id, body.enabled)
            if not user.enabled:
                await pool.stop(user.id)
        assert user is not None
        return {"user": user.public()}

    @app.post("/api/server/users/{user_id}/force-logout")
    async def force_logout(user_id: str, request: Request):
        actor = admin(request)
        if user_id == actor.id:
            raise AccountError("cannot_force_logout_self", 409)
        revoked = await asyncio.to_thread(accounts.revoke_all_sessions, user_id)
        return {"ok": True, "revoked_sessions": revoked}

    @app.post("/api/server/users/{user_id}/password")
    async def reset_password(user_id: str, body: NewPassword, request: Request):
        admin(request)
        await asyncio.to_thread(
            accounts.reset_password,
            user_id,
            body.password,
            must_change_password=body.must_change_password,
        )
        return {"ok": True}

    @app.post("/api/server/users/{user_id}/stop")
    async def stop_user(user_id: str, request: Request):
        admin(request)
        user = await asyncio.to_thread(accounts.get_user, user_id)
        await pool.stop(user.id)
        return {"ok": True}

    @app.post("/api/server/users/{user_id}/hibernate")
    async def hibernate_user_route(user_id: str, request: Request):
        admin(request)
        user = await asyncio.to_thread(accounts.get_user, user_id)
        hibernate = getattr(pool, "hibernate_user", None)
        if callable(hibernate):
            try:
                result = await hibernate(user.id)
            except RuntimeErrorSafe as exc:
                return error(exc.code, exc.status)
        else:
            await pool.stop(user.id)
            result = {"ok": True, "user_id": user.id, "runtime_status": "hibernated"}
        snap_getter = getattr(pool, "runtime_snapshots", None)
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
        admin(request)
        if not body.model_fields_set:
            return error("invalid_request", 400)
        if "quota_mb" in body.model_fields_set and body.quota_mb is None:
            return error("invalid_request", 422)
        if "allow_mcp_harness" in body.model_fields_set and body.allow_mcp_harness is None:
            return error("invalid_request", 422)
        if "allow_custom_models" in body.model_fields_set and body.allow_custom_models is None:
            return error("invalid_request", 422)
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
            return error("invalid_request", 422)
        primary_user_id = _resolve_primary_user_id()
        if (
            primary_user_id is not None
            and user_id == primary_user_id
            and (
                body.allow_mcp_harness is False
                or (update_expires_at and body.expires_at is not None)
            )
        ):
            return error("primary_account_protected", 400)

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
        gov = await asyncio.to_thread(accounts.update_user_governance, user_id, **gov_kwargs)
        used_bytes = await asyncio.to_thread(_user_storage_bytes, user_id)
        quota_bytes = resolve_user_quota_bytes(gov.get("quota_bytes"))
        q_summary = quota_summary(used_bytes, quota_bytes)
        log.info("multiuser_user_governance_updated", target_user_id=user_id)
        return {
            "ok": True,
            "user_id": user_id,
            **gov,
            "quota_bytes": quota_bytes,
            "quota_mb": round(quota_bytes / (1024 * 1024)),
            **q_summary,
        }

    @app.delete("/api/server/users/{user_id}")
    async def delete_user(user_id: str, request: Request):
        actor = admin(request)
        primary_user_id = _resolve_primary_user_id()
        if user_id == actor.id:
            raise AccountError("cannot_delete_self", 409)
        if primary_user_id is not None and user_id == primary_user_id:
            raise AccountError("cannot_delete_primary", 409)
        target = await asyncio.to_thread(accounts.get_user, user_id)
        if target.role == "admin" and target.enabled:
            all_users = await asyncio.to_thread(accounts.list_users)
            if sum(1 for u in all_users if u.role == "admin" and u.enabled) <= 1:
                raise AccountError("last_active_admin", 409)
        await pool.stop(user_id)
        await data_bridge.disconnect(user_id)
        quota_tracker.invalidate(user_id)
        if facade is not None:
            await asyncio.to_thread(facade.harness.tokens.revoke_all_tokens, user_id)
        await asyncio.to_thread(
            accounts.delete_user, user_id, actor.id, primary_user_id=primary_user_id
        )
        return {"deleted": True, "id": user_id}

    @app.get("/api/server/security/overview")
    async def security_overview(request: Request, limit: int = 100):
        admin(request)
        bounded = max(1, min(limit, 500))
        return shield.snapshot(limit=bounded)

    @app.post("/api/server/security/unban-ip")
    async def security_unban_ip(body: UnbanIpBody, request: Request):
        admin(request)
        raw_ip = body.ip.strip()
        if not raw_ip or any(ch.isspace() or ord(ch) < 32 for ch in raw_ip):
            return error("invalid_request", 422)
        target_ip = _valid_ip_text(raw_ip) or raw_ip
        unbanned = shield.unban_ip(target_ip)
        snap = shield.snapshot(limit=1)
        return {
            "ok": True,
            "unbanned": unbanned,
            "ip": target_ip,
            "summary": snap["summary"],
        }

    @app.post("/api/server/security/unlock-account")
    async def security_unlock_account(body: UnlockAccountBody, request: Request):
        admin(request)
        username = body.username.strip()
        if not username or any(ord(ch) < 32 for ch in username):
            return error("invalid_request", 422)
        shield_unlocked = shield.unlock_account(username)
        clear_fn = getattr(accounts, "clear_login_failures", None)
        db_cleared = await asyncio.to_thread(clear_fn, username) if callable(clear_fn) else 0
        snap = shield.snapshot(limit=1)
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
        admin(request)
        state = alert_notifier.get_public_state()
        now_ts = accounts._now()
        expiring_soon: list[dict[str, Any]] = []
        try:
            all_users = await asyncio.to_thread(accounts.list_users)
            gov_map = await asyncio.to_thread(accounts.list_governance_map)
            for u in all_users:
                exp = (gov_map.get(u.id) or {}).get("expires_at")
                if exp is not None and now_ts < float(exp) <= now_ts + 3 * 86400:
                    expiring_soon.append({"username": u.username, "expires_at": float(exp)})
        except Exception:  # noqa: BLE001
            expiring_soon = []
        return {**state, "expiring_soon": expiring_soon}

    @app.put("/api/server/security/alerts")
    async def security_alerts_put(body: AdminAlertConfigBody, request: Request):
        admin(request)
        try:
            updated = await asyncio.to_thread(
                alert_notifier.update_config,
                enabled=body.enabled,
                provider=body.provider,
                webhook_url=body.webhook_url,
                clear_webhook=body.clear_webhook,
                cooldown_seconds=body.cooldown_seconds,
                events=body.events,
            )
        except ValueError as exc:
            return error(str(exc), 422)
        return {"ok": True, "config": updated}

    @app.post("/api/server/security/alerts/test")
    async def security_alerts_test(request: Request):
        admin(request)
        res = await asyncio.to_thread(alert_notifier.send_test)
        if not res.get("sent"):
            code = str(res.get("reason") or res.get("status") or "alert_delivery_failed")
            return error(code, 400 if code == "webhook_not_configured" else 502)
        return {"ok": True, **res}

    @app.get("/api/server/shared-templates")
    async def list_shared_templates(request: Request, kind: str | None = None):
        if request.state.user is None:
            return error("login_required", 401)
        if kind is not None and kind not in {"skill", "report_template"}:
            return error("invalid_request", 422)
        gov = await asyncio.to_thread(accounts.get_user_governance, request.state.user.id)
        items = await asyncio.to_thread(
            templates_store.list_templates,
            kind,
            user_group=gov.get("user_group"),
            is_admin=request.state.user.role == "admin",
        )
        return {"items": items}

    @app.post("/api/server/shared-templates", status_code=201)
    async def create_shared_template(body: SharedTemplateCreate, request: Request):
        actor = admin(request)
        item = await asyncio.to_thread(
            templates_store.create_template,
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
            return error("login_required", 401)
        gov = await asyncio.to_thread(accounts.get_user_governance, request.state.user.id)
        items = await asyncio.to_thread(
            watchlists_store.list_watchlists,
            user_group=gov.get("user_group"),
            is_admin=request.state.user.role == "admin",
        )
        return {"items": items}

    @app.post("/api/server/team-watchlists", status_code=201)
    async def create_team_watchlist(body: TeamWatchlistCreate, request: Request):
        actor = admin(request)
        item = await asyncio.to_thread(
            watchlists_store.create_watchlist,
            name=body.name,
            description=body.description,
            symbols=body.symbols,
            target_groups=body.target_groups,
            created_by=actor.username,
        )
        return {"ok": True, "item": item}

    @app.patch("/api/server/team-watchlists/{pool_id}")
    async def patch_team_watchlist(pool_id: str, body: TeamWatchlistPatch, request: Request):
        admin(request)
        item = await asyncio.to_thread(
            watchlists_store.update_watchlist,
            pool_id,
            name=body.name if "name" in body.model_fields_set else None,
            description=body.description if "description" in body.model_fields_set else None,
            symbols=body.symbols if "symbols" in body.model_fields_set else None,
            target_groups=body.target_groups if "target_groups" in body.model_fields_set else None,
        )
        return {"ok": True, "item": item}

    @app.delete("/api/server/team-watchlists/{pool_id}")
    async def delete_team_watchlist(pool_id: str, request: Request):
        admin(request)
        await asyncio.to_thread(watchlists_store.delete_watchlist, pool_id)
        return {"ok": True, "deleted": True, "id": pool_id}

    @app.get("/api/server/team-reports")
    async def list_team_reports(request: Request, q: str = "", symbol: str = ""):
        user = request.state.user
        if user is None:
            return error("login_required", 401)
        gov = await asyncio.to_thread(accounts.get_user_governance, user.id)
        items = await asyncio.to_thread(
            reports_store.list_reports,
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
            return error("login_required", 401)
        gov = await asyncio.to_thread(accounts.get_user_governance, user.id)
        meta, payload = await asyncio.to_thread(
            reports_store.get_report,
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
            return error("login_required", 401)
        kind = body.kind or "markdown"
        filename = body.filename
        content_text = body.content
        content_b64 = body.content_base64
        ext: str | None = None
        if body.local_rel_path:
            try:
                local_result = await data_bridge.call_reports_task(
                    user.id,
                    "reports.read",
                    {"rel_path": body.local_rel_path},
                )
            except DataBridgeError as exc:
                return error(exc.code, LOCAL_REPORTS_ERROR_STATUS.get(exc.code, exc.status))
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
            reports_store.publish_report,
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
            return error("login_required", 401)
        await asyncio.to_thread(
            reports_store.delete_report,
            report_id,
            actor_id=user.id,
            is_admin=user.role == "admin",
        )
        return {"ok": True, "deleted": True, "id": report_id}

    @app.delete("/api/server/shared-templates/{template_id}")
    async def delete_shared_template(template_id: str, request: Request):
        admin(request)
        await asyncio.to_thread(templates_store.delete_template, template_id)
        return {"ok": True, "deleted": True, "id": template_id}

    @app.get("/auth")
    async def auth_page(request: Request):
        prefix = _forwarded_prefix(request)
        if request.state.user is not None:
            target = None
            if facade is not None:
                from ..mcp_facade.oauth_views import validated_login_return

                target = validated_login_return(request.query_params.get("return_to", ""))
            dest = _with_prefix(prefix, target) if target else (f"{prefix}/" if prefix else "/")
            return RedirectResponse(dest, status_code=303)
        return HTMLResponse(
            _apply_html_base((UI / "server-accounts.html").read_text(encoding="utf-8"), prefix)
        )

    @app.get("/account")
    async def account_page(request: Request):
        prefix = _forwarded_prefix(request)
        return HTMLResponse(
            _apply_html_base((UI / "server-accounts.html").read_text(encoding="utf-8"), prefix)
        )

    @app.get("/")
    async def research_page(request: Request):
        prefix = _forwarded_prefix(request)
        ui = (
            getattr(pool, "primary_ui", UI)
            if request.state.user.id == getattr(pool, "primary_user_id", None)
            else UI
        )
        source = (ui / "index.html").read_text(encoding="utf-8")
        html = source.replace('src="/static/app.mjs"', 'src="/server-static/session.mjs"')
        return HTMLResponse(_apply_html_base(html, prefix))

    class _ProtectedUIStaticFiles(StaticFiles):
        async def get_response(self, path: str, scope):
            if shell_assets.is_shell_dist_static_path(path):
                return error("not_found", 404)
            return await super().get_response(path, scope)

    primary_ui = getattr(pool, "primary_ui", UI)
    current_static = _ProtectedUIStaticFiles(directory=UI)
    primary_static = _ProtectedUIStaticFiles(directory=primary_ui)

    @app.get("/static/shell-dist/{name:path}")
    async def shell_static(name: str, request: Request):
        if not shell_assets.is_allowed_shell_asset_name(name):
            return error("not_found", 404)
        user = getattr(request.state, "user", None)
        app_root = (
            primary_ui.parent
            if user and user.id == getattr(pool, "primary_user_id", None)
            else UI.parent
        )
        root = shell_assets.shell_assets_root(app_root)
        if root is None:
            return error("shell_assets_unavailable", 503)
        target = shell_assets.verified_shell_asset_target(root, name)
        if target is None:
            candidate = root / name
            if (
                name.startswith(f"{shell_assets.SHELL_CHUNKS_DIR}/")
                and not candidate.is_symlink()
                and not candidate.exists()
            ):
                return error("not_found", 404)
            return error("shell_assets_unavailable", 503)
        return FileResponse(target, media_type=shell_assets.shell_asset_media_type(name))

    async def user_static(scope, receive, send):
        user = scope.get("state", {}).get("user")
        target = (
            primary_static
            if user is not None and user.id == getattr(pool, "primary_user_id", None)
            else current_static
        )
        await target(scope, receive, send)

    app.mount("/static", user_static, name="research-static")
    app.mount(
        "/server-static",
        _ProtectedUIStaticFiles(directory=UI / "server"),
        name="server-static",
    )

    async def proxy(path: str, request: Request):
        path = request.url.path.lstrip("/")
        if ai_path(request.url.path) and not original_reading(request):
            # Unknown shared-news routes never allocate a per-user Web/DSH instance.
            return error("not_found", 404)
        if not path.startswith("api/research/") and not path.startswith("frameworks-embed/"):
            return error("not_found", 404)
        if path.startswith("api/research/internal/") or "//" in path or "\\" in path:
            return error("server_internal_route_denied", 403)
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
            user.role != "admin" or user.id != getattr(pool, "primary_user_id", None)
        ):
            log.warning("multiuser_report_owner_denied", user_id=user.id)
            return error("primary_administrator_required", 403)
        token = _session_token(request)
        if not page_matches(request, user):
            return error("account_changed", 401)
        gov = await asyncio.to_thread(accounts.get_user_governance, user.id)
        if gov.get("must_change_password"):
            return error(
                "password_change_required",
                403,
                message="首次登录请先修改初始密码后再继续使用。",
            )
        primary_user_id = _resolve_primary_user_id()
        quota_gated = (
            primary_user_id is None or user.id != primary_user_id
        ) and _is_quota_gated_proxy_request(request.method, request.url.path)
        quota_limit = 0
        user_storage_root: Path | None = None
        reserved_bytes = 0
        raw_cl = request.headers.get("content-length")
        cl_val = 0
        if quota_gated:
            quota_limit = resolve_user_quota_bytes(gov.get("quota_bytes"))
            user_storage_root = resolve_user_storage_dir(pool, user.id)
            if raw_cl is not None:
                try:
                    cl_val = int(raw_cl)
                except ValueError:
                    return error("invalid_request", 400)
                if cl_val < 0:
                    return error("invalid_request", 400)
            ok, quota_used = await asyncio.to_thread(
                quota_tracker.try_reserve,
                user.id,
                user_storage_root,
                cl_val,
                quota_limit,
            )
            if not ok:
                return _quota_exceeded_response(quota_used, quota_limit)
            reserved_bytes = cl_val

        transfer_to_stream = False
        try:
            try:
                backend = await pool.backend_for(user.id)
            except RuntimeErrorSafe as exc:
                log.warning(
                    "multiuser_backend_unavailable", error_type=type(exc).__name__, code=exc.code
                )
                _fire_admin_alert(
                    "capacity_or_runtime",
                    dedupe_key=f"runtime:{exc.code}",
                    title=f"租户实例异常：{exc.code}",
                    detail=f"用户 {user.username} 启动/分配租户实例失败（{exc.code}），请检查槽位与运行状态。",
                )
                return error(
                    getattr(exc, "code", "runtime_unavailable"), getattr(exc, "status", 503)
                )
            # Never forward browser cookies, Authorization, proxy headers or a chosen tenant key.
            headers = {k: v for k, v in request.headers.items() if k.lower() in REQUEST_HEADERS}
            if backend.key:
                headers[KEY_HEADER] = backend.key
            headers[ALLOW_CUSTOM_MODELS_HEADER] = (
                "1" if gov.get("allow_custom_models", True) else "0"
            )
            headers["Origin"] = backend.url
            parts = []
            size = 0
            async for chunk in request.stream():
                size += len(chunk)
                if size > MAX_REQUEST_BYTES:
                    return error("request_too_large", 413)
                if quota_gated:
                    if raw_cl is None:
                        ok_chunk, chunk_used = await asyncio.to_thread(
                            quota_tracker.reserve_chunk,
                            user.id,
                            user_storage_root,
                            len(chunk),
                            quota_limit,
                        )
                        if not ok_chunk:
                            return _quota_exceeded_response(chunk_used, quota_limit)
                        reserved_bytes += len(chunk)
                    elif size > reserved_bytes:
                        extra = size - reserved_bytes
                        ok_extra, extra_used = await asyncio.to_thread(
                            quota_tracker.reserve_chunk,
                            user.id,
                            user_storage_root,
                            extra,
                            quota_limit,
                        )
                        if not ok_extra:
                            return _quota_exceeded_response(extra_used, quota_limit)
                        reserved_bytes += extra
                parts.append(chunk)
            current = await asyncio.to_thread(accounts.authenticate, token)
            if current is None or current.id != user.id:
                return error("login_required", 401)
            if report_admin and (
                current.role != "admin" or current.id != getattr(pool, "primary_user_id", None)
            ):
                return error("primary_administrator_required", 403)
            handoff = report_handoff_route(request.method, request.url.path)
            pool_service_only = bool(
                getattr(
                    pool,
                    "service_only",
                    getattr(getattr(pool, "config", None), "service_only", False),
                )
            )
            use_handoff_bridge = handoff and (
                pool_service_only
                or bool(getattr(backend, "service_only", False))
                or bool(backend.key)
            )
            if handoff and not report_admin:
                return error("primary_administrator_required", 403)
            if use_handoff_bridge and (
                not backend.key or not getattr(backend, "service_only", False)
            ):
                return error("primary_administrator_required", 403)
            query = httpx.QueryParams(request.url.query).remove("rwb_user")
            target = httpx.URL(backend.url + "/" + path).copy_with(query=str(query).encode())
            outbound = client.build_request(
                request.method, target, headers=headers, content=b"".join(parts)
            )
            # httpx's shared cookie jar may have learned a backend Set-Cookie.
            # Backend authentication is exclusively the per-instance header.
            outbound.headers.pop("cookie", None)
            if use_handoff_bridge:
                if any(
                    len(request.headers.getlist(h)) > 1 for h in report_handoff_bridge.BOUND_HEADERS
                ):
                    return error("duplicate_handoff_header", 400)
                try:
                    rendered = await forward_handoff(
                        client, outbound, request, current.id, token, backend, RESPONSE_HEADERS
                    )
                except RuntimeErrorSafe as exc:
                    return error(exc.code, exc.status)
                except httpx.HTTPError as exc:
                    log.warning("multiuser_proxy_failed", error_type=type(exc).__name__)
                    return error("runtime_unavailable", 503)
                finally:
                    if request.method == "POST":
                        quota_tracker.invalidate(user.id)
                if 300 <= rendered.status_code < 400:
                    return error("runtime_redirect_denied", 502)
                return rendered
            ticket = None
            if request.method not in {"GET", "HEAD"} and hasattr(pool, "request_started"):
                try:
                    ticket = await pool.request_started(user.id, backend)
                except RuntimeErrorSafe as exc:
                    return error(exc.code, exc.status)
            try:
                response = await client.send(outbound, stream=True, follow_redirects=False)
            except httpx.HTTPError as exc:
                if ticket is not None:
                    await pool.request_finished(user.id, ticket)
                log.warning("multiuser_proxy_failed", error_type=type(exc).__name__)
                return error("runtime_unavailable", 503)
            if 300 <= response.status_code < 400:
                await response.aclose()
                if ticket is not None:
                    await pool.request_finished(user.id, ticket)
                return error("runtime_redirect_denied", 502)

            embed_prefix = (
                _forwarded_prefix(request) if path.startswith("frameworks-embed/") else ""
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
                    log.warning("multiuser_embed_read_failed", error_type=type(exc).__name__)
                    return error("runtime_unavailable", 503)
                finally:
                    await response.aclose()
                    if ticket is not None:
                        await pool.request_finished(user.id, ticket)
                rewritten = raw_body.replace(
                    b'"/frameworks-embed/', f'"{embed_prefix}/frameworks-embed/'.encode("ascii")
                ).replace(
                    b"'/frameworks-embed/", f"'{embed_prefix}/frameworks-embed/".encode("ascii")
                )
                resp_headers = {
                    k: v
                    for k, v in response.headers.items()
                    if k.lower() in RESPONSE_HEADERS
                    and k.lower() not in {"content-length", "content-encoding"}
                }
                return Response(content=rewritten, status_code=200, headers=resp_headers)

            if (
                response.status_code < 400
                and request.method == "POST"
                and request.url.path.startswith("/api/research/data/tools/")
                and user.id == _resolve_primary_user_id()
            ):
                shield.record_user_call(user.username, "datahub")

            if request.url.path in DOCUMENT_PATHS:
                # Sandboxed documents need a path-scoped cookie: a Strict session is not
                # sent when the opaque sandbox navigates to the next reviewed document.
                # The same revocable token is reused, so logout and account disablement
                # revoke both cookies; the document cookie never unlocks another route.
                token = _session_token(request)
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
                        log.warning("multiuser_stream_failed", error_type=type(exc).__name__)
                    finally:
                        await stream.aclose()

                rendered = StreamingResponse(
                    document_content(),
                    status_code=response.status_code,
                    headers={
                        k: v for k, v in response.headers.items() if k.lower() in RESPONSE_HEADERS
                    },
                )
                rendered.set_cookie(
                    DOCUMENT_COOKIE,
                    token,
                    max_age=SESSION_TTL_SECONDS,
                    httponly=True,
                    secure=secure,
                    samesite="lax",
                    path=_with_prefix(_forwarded_prefix(request), DOCUMENT_PREFIX),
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
                            if await asyncio.to_thread(accounts.authenticate, token) is None:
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
                            if await asyncio.to_thread(accounts.authenticate, token) is None:
                                break
                        except AccountError:
                            break
                        yield chunk
                except httpx.HTTPError as exc:
                    log.warning("multiuser_stream_failed", error_type=type(exc).__name__)
                finally:
                    if pending is not None:
                        pending.cancel()
                        await asyncio.gather(pending, return_exceptions=True)
                    await response.aclose()
                    if quota_gated:
                        quota_tracker.release(user.id, stream_reserved_bytes)
                    if request.method not in {"GET", "HEAD"}:
                        quota_tracker.invalidate(user.id)
                    if ticket is not None:
                        await pool.request_finished(user.id, ticket)

            transfer_to_stream = True
            return StreamingResponse(
                content(),
                status_code=response.status_code,
                headers={
                    k: v for k, v in response.headers.items() if k.lower() in RESPONSE_HEADERS
                },
            )
        finally:
            if not transfer_to_stream and reserved_bytes > 0:
                quota_tracker.release(user.id, reserved_bytes)

    methods = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD"]
    if facade is None:
        app.add_api_route("/{path:path}", proxy, methods=methods)
    else:
        app.add_api_route("/api/research/{path:path}", proxy, methods=methods)
        app.add_api_route("/frameworks-embed/{path:path}", proxy, methods=methods)
        app.mount("/", facade.app, name="mcp-readonly")
    return app
