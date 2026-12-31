"""Shared gateway runtime context and cohesive helper methods."""

from __future__ import annotations

import asyncio
import json
import os
import re
import stat
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, TypeVar
from urllib.parse import urlsplit

import httpx
from fastapi import Request
from fastapi.responses import JSONResponse, Response

from ...shared_reports import SharedReportsStore
from ...shared_templates import SharedTemplatesStore
from ...shared_watchlists import SharedWatchlistsStore
from ..accounts import Account, AccountError, AccountStore
from ..alerts import ALERT_EVENT_TYPES, AdminAlertNotifier
from ..data_bridge import DataBridgeError, LocalDataBridgeBroker
from ..fingpt import FinGPTConfig, FinGPTIdentity
from ..quota import QUOTA_EXCEEDED_MESSAGE, StorageQuotaTracker
from ..security import EXTRA_SECURITY_HEADERS, GatewaySecurityShield, ShieldDecision

_ResponseT = TypeVar("_ResponseT", bound=Response)


def gateway_facade():
    """Return the live gateway facade module so monkeypatches apply at runtime."""
    from .. import gateway

    return gateway


def resolve_gateway_revision(pool: Any, project_root: Path) -> str | None:
    """Resolve the 40-char git revision of the active gateway checkout/release."""
    pool_rev = getattr(pool, "revision", None)
    if isinstance(pool_rev, str) and re.fullmatch(r"[a-f0-9]{40}", pool_rev):
        return pool_rev
    env_rev = os.environ.get("RESEARCH_RESIDENT_REVISION")
    if isinstance(env_rev, str) and re.fullmatch(r"[a-f0-9]{40}", env_rev):
        return env_rev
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


@dataclass
class GatewayContext:
    """Shared state and domain helpers wired into a single gateway FastAPI app."""

    accounts: AccountStore
    pool: Any
    origin: str
    authority: str
    secure: bool
    project_root: Path
    client: httpx.AsyncClient
    facade: Any
    fingpt: FinGPTIdentity | None
    fingpt_config: FinGPTConfig | None
    shield: GatewaySecurityShield
    quota_tracker: StorageQuotaTracker
    templates_store: SharedTemplatesStore
    watchlists_store: SharedWatchlistsStore
    reports_store: SharedReportsStore
    alert_notifier: AdminAlertNotifier
    data_bridge: LocalDataBridgeBroker
    bridge_tokens: Any
    valuation_grants: tuple[Any, ...]
    valuation_pilot: Any
    forward_handoff: Callable[..., Awaitable[Response]]
    gateway_revision: str | None
    proxy_handler: Callable[[str, Request], Awaitable[Response]] | None = None

    def fire_admin_alert(self, event_type: str, dedupe_key: str, title: str, detail: str) -> None:
        if event_type not in ALERT_EVENT_TYPES:
            return
        try:
            loop = asyncio.get_running_loop()
            loop.create_task(
                asyncio.to_thread(
                    self.alert_notifier.notify,
                    event_type,
                    dedupe_key=dedupe_key,
                    title=title,
                    detail=detail,
                )
            )
        except RuntimeError:
            self.alert_notifier.notify(
                event_type, dedupe_key=dedupe_key, title=title, detail=detail
            )

    @staticmethod
    def apply_extra_headers(response: _ResponseT) -> _ResponseT:
        for header_name, header_value in EXTRA_SECURITY_HEADERS.items():
            response.headers.setdefault(header_name, header_value)
        return response

    def shield_response(self, decision: ShieldDecision) -> JSONResponse:
        gw = gateway_facade()
        code = decision.error_code or "rate_limited"
        if code in {
            "security_ip_temporarily_blocked",
            "login_temporarily_locked",
            "bearer_bruteforce",
        }:
            self.fire_admin_alert(
                "ip_ban",
                dedupe_key=f"shield:{code}",
                title=f"安全拦截告警：{code}",
                detail=f"网关安全盾触发自动封禁/锁定（{code}），请前往「设置 → 安全与审计」查看明细。",
            )
        elif code in {"rate_limited", "bearer_rate_limited"}:
            self.fire_admin_alert(
                "high_frequency",
                dedupe_key=f"rate:{code}",
                title="高频异常请求限流",
                detail=f"网关触发限流保护（{code}），可前往「设置 → 安全与审计」核对调用排行。",
            )
        resp = gw.error(code, decision.status_code)
        if decision.retry_after is not None:
            resp.headers["Retry-After"] = str(decision.retry_after)
        return self.apply_extra_headers(resp)

    def original_reading(self, request: Request) -> bool:
        user = request.state.user
        return (
            user is not None
            and user.id == getattr(self.pool, "primary_user_id", None)
            and not getattr(self.pool, "service_only", False)
            and request.url.path.startswith("/api/research/aihot/")
        )

    def deployment_fenced(self) -> bool:
        return any(
            path is not None and (path.exists() or path.is_symlink())
            for path in (
                getattr(self.pool, "deployment_path", None),
                getattr(self.pool, "deploy_journal_path", None),
            )
        )

    def check_system_session(self, token: str, expected: Account) -> None:
        fresh = self.accounts.authenticate(token, require_current_password=True)
        if (
            fresh is None
            or fresh.id != expected.id
            or fresh.role != expected.role
            or not fresh.enabled
        ):
            raise AccountError("account_changed", 401)

    @staticmethod
    def admin(request: Request) -> Account:
        user = request.state.user
        if user is None or user.role != "admin":
            raise AccountError("administrator_required", 403)
        return user

    def resolve_primary_user_id(self) -> str | None:
        primary_id = getattr(self.pool, "primary_user_id", None)
        if primary_id is None:
            primary_storage = getattr(getattr(self.pool, "config", None), "primary_storage", None)
            primary_id = getattr(primary_storage, "user_id", None)
        return primary_id

    def resolve_additional_max_instances(self) -> int | None:
        private_pool = getattr(self.pool, "private_pool", None)
        if private_pool is None:
            return None
        cfg = getattr(private_pool, "config", None)
        val = getattr(cfg, "max_instances", None)
        return val if isinstance(val, int) and val > 0 else 1

    def resolve_max_instances(self) -> int:
        additional = self.resolve_additional_max_instances()
        if additional is not None:
            has_separate_primary = self.resolve_primary_user_id() is not None and not getattr(
                self.pool, "service_only", False
            )
            return additional + (1 if has_separate_primary else 0)
        cfg = getattr(self.pool, "config", None)
        val = getattr(cfg, "max_instances", None)
        if isinstance(val, int) and val > 0:
            return val
        return 10

    def user_storage_bytes(self, user_id: str) -> int:
        return self.quota_tracker.get_used_bytes(user_id, self.pool)

    def quota_exceeded_response(self, used_bytes: int, quota_bytes: int) -> JSONResponse:
        self.fire_admin_alert(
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
    def is_quota_gated_proxy_request(method: str, req_path: str) -> bool:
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

    def request_public_base(self, request: Request) -> str:
        gw = gateway_facade()
        prefix = gw._forwarded_prefix(request)
        xf_host = request.headers.get("x-forwarded-host", "").strip().lower()
        xf_proto = request.headers.get("x-forwarded-proto", "").strip().lower()
        scheme = xf_proto if xf_proto in {"http", "https"} else urlsplit(self.origin).scheme
        if xf_host and re.fullmatch(r"[a-z0-9.-]+(?::[0-9]{1,5})?\Z", xf_host):
            return f"{scheme}://{xf_host}{prefix}"
        req_host = request.headers.get("host", "").strip().lower()
        if req_host and re.fullmatch(r"[a-z0-9.-]+(?::[0-9]{1,5})?\Z", req_host):
            return f"{scheme}://{req_host}{prefix}"
        return f"{self.origin}{prefix}"

    def request_trusted_public_base(self, request: Request) -> str:
        """Derive installer/manifest base URL strictly from validated gateway origin + allowlisted proxy hosts."""
        gw = gateway_facade()
        prefix = gw._forwarded_prefix(request)
        raw_allow = os.environ.get("RESEARCH_WEB_TRUSTED_PUBLIC_HOSTS", "")
        trusted_hosts = {
            h.strip().lower()
            for h in raw_allow.split(",")
            if h.strip() and re.fullmatch(r"[a-z0-9.-]+(?::[0-9]{1,5})?\Z", h.strip().lower())
        }
        xf_host = request.headers.get("x-forwarded-host", "").strip().lower()
        if xf_host and xf_host in trusted_hosts:
            scheme = urlsplit(self.origin).scheme
            return f"{scheme}://{xf_host}{prefix}"
        return f"{self.origin}{prefix}"

    def bridge_bearer_user_id(self, request: Request) -> str:
        if self.bridge_tokens is None:
            raise DataBridgeError("data_bridge_disabled", 404)
        client_ip = getattr(request.state, "client_ip", self.shield.resolve_client_ip(request))
        bearer_gate = self.shield.check_bearer_allowed(client_ip)
        if not bearer_gate.allowed:
            raise AccountError(bearer_gate.error_code or "bearer_rate_limited", 429)
        header = request.headers.get("authorization", "").strip()
        if not header.lower().startswith("bearer "):
            self.shield.record_bearer_failure(client_ip, path=request.url.path)
            raise AccountError("invalid_mcp_token", 401)
        raw_token = header[7:].strip()
        try:
            record = self.bridge_tokens.verify_token(
                raw_token,
                issuer=self.origin,
                resource=f"{self.origin}/api/server/data-bridge",
            )
        except AccountError:
            self.shield.record_bearer_failure(client_ip, path=request.url.path)
            raise
        rate_gate = self.shield.check_rate_limit(request, client_ip, record.user_id)
        if not rate_gate.allowed:
            raise AccountError(rate_gate.error_code or "rate_limited", 429)
        gov = self.accounts.get_user_governance(record.user_id)
        expires_at = gov.get("expires_at")
        if expires_at is not None and self.accounts._now() >= float(expires_at):
            raise AccountError("account_expired", 403, "账号已过期，请联系管理员续期。")
        self.accounts.touch_last_active(record.user_id)
        request.state.bridge_grant_id = record.grant_id
        return record.user_id

    def bridge_tenant_user_id(self, request: Request) -> str:
        gw = gateway_facade()
        user_id = request.headers.get(gw.TENANT_USER_HEADER, "").strip()
        provided_key = request.headers.get(gw.KEY_HEADER, "").strip()
        verify = getattr(self.pool, "verify_tenant_key", None)
        if not user_id or not provided_key or not callable(verify):
            raise DataBridgeError("tenant_backend_auth_denied", 403)
        if not verify(user_id, provided_key):
            raise DataBridgeError("tenant_backend_auth_denied", 403)
        return user_id
