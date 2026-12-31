"""Pure-stdlib OAuth2/OIDC enterprise SSO registry, PKCE/state flow, and account mapping skeleton.

Supports Feishu (飞书), DingTalk (钉钉), WeCom (企业微信), and Generic OIDC providers:
- Secrets (``client_id`` / ``client_secret``) are NEVER hardcoded and are resolved only from
  a caller-provided keyring backend or environment variables.
- Generates cryptographic ``state``, ``nonce``, and RFC 7636 PKCE ``S256`` pairs, validates
  ``redirect_uri`` and ``return_to`` strictly against open redirects, and enforces single-use
  TTL-bounded callback state verification.
- Maps verified external identities deterministically to local ``AccountStore`` accounts
  without logging secrets or raw credentials.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.request
import uuid
from collections.abc import Callable, Mapping, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlencode, urlparse

from core.observability import get_logger

log = get_logger(__name__)

DEFAULT_STATE_TTL_SECONDS = 300
MIN_STATE_TTL_SECONDS = 30
MAX_STATE_TTL_SECONDS = 900
MAX_PENDING_STATES = 2048
_KEYRING_SERVICE = "research-workbench-sso"
_USERNAME_SAFE_RE = re.compile(r"[^a-z0-9_.-]+", re.ASCII)
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


class SsoOAuthError(Exception):
    """Structured error raised during SSO provider lookup, authorize, callback, or mapping."""

    def __init__(self, message: str, code: str = "sso_error", status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status = status

    def to_payload(self) -> dict[str, Any]:
        return {"code": self.code, "message": str(self)}


class KeyringLike(Protocol):
    """Minimal keyring protocol matching ``CredentialBackend`` without hard coupling."""

    def get_password(self, service: str, account: str) -> str | None: ...


class AccountStoreLike(Protocol):
    """Minimal account-store protocol compatible with ``multiuser.accounts.AccountStore``."""

    def list_users(self) -> list[Any]: ...

    def create_user(
        self,
        username: str,
        password: str,
        role: str = "user",
        *,
        email: str | None = None,
    ) -> Any: ...


@dataclass(frozen=True)
class SsoProviderSpec:
    """Immutable OAuth2 / OIDC enterprise identity provider descriptor (zero embedded secrets)."""

    provider_id: str
    display_name: str
    authorize_url: str
    token_url: str
    userinfo_url: str
    client_id_env: str
    client_secret_env: str
    scopes: tuple[str, ...] = ("openid", "profile", "email")
    issuer: str | None = None
    keyring_service: str = _KEYRING_SERVICE
    keyring_client_id_account: str | None = None
    keyring_client_secret_account: str | None = None
    pkce_supported: bool = True
    extra_authorize_params: tuple[tuple[str, str], ...] = ()

    def resolved_keyring_secret_account(self) -> str:
        return self.keyring_client_secret_account or f"{self.provider_id}:client_secret"

    def resolved_keyring_client_id_account(self) -> str:
        return self.keyring_client_id_account or f"{self.provider_id}:client_id"

    def to_public_dict(self, *, configured: bool = False) -> dict[str, Any]:
        """Serialize non-secret provider metadata for UI/API inspection."""
        return {
            "provider_id": self.provider_id,
            "display_name": self.display_name,
            "authorize_url": self.authorize_url,
            "issuer": self.issuer,
            "scopes": list(self.scopes),
            "pkce_supported": self.pkce_supported,
            "configured": configured,
            "client_id_env": self.client_id_env,
            "client_secret_env": self.client_secret_env,
        }


BUILTIN_SSO_PROVIDERS: dict[str, SsoProviderSpec] = {
    "feishu": SsoProviderSpec(
        provider_id="feishu",
        display_name="飞书 (Feishu)",
        authorize_url="https://open.feishu.cn/open-apis/authen/v1/authorize",
        token_url="https://open.feishu.cn/open-apis/authen/v1/oidc/access_token",
        userinfo_url="https://open.feishu.cn/open-apis/authen/v1/user_info",
        issuer="https://open.feishu.cn",
        scopes=("openid", "contact:user.email:readonly", "contact:user.base:readonly"),
        client_id_env="RWB_SSO_FEISHU_CLIENT_ID",
        client_secret_env="RWB_SSO_FEISHU_CLIENT_SECRET",
        pkce_supported=True,
    ),
    "dingtalk": SsoProviderSpec(
        provider_id="dingtalk",
        display_name="钉钉 (DingTalk)",
        authorize_url="https://login.dingtalk.com/oauth2/auth",
        token_url="https://api.dingtalk.com/v1.0/oauth2/userAccessToken",
        userinfo_url="https://api.dingtalk.com/v1.0/contact/users/me",
        issuer="https://login.dingtalk.com",
        scopes=("openid", "corpid"),
        client_id_env="RWB_SSO_DINGTALK_CLIENT_ID",
        client_secret_env="RWB_SSO_DINGTALK_CLIENT_SECRET",
        pkce_supported=True,
        extra_authorize_params=(("prompt", "consent"),),
    ),
    "wecom": SsoProviderSpec(
        provider_id="wecom",
        display_name="企业微信 (WeCom)",
        authorize_url="https://login.work.weixin.qq.com/wwlogin/sso/login",
        token_url="https://qyapi.weixin.qq.com/cgi-bin/gettoken",
        userinfo_url="https://qyapi.weixin.qq.com/cgi-bin/auth/getuserinfo",
        issuer="https://login.work.weixin.qq.com",
        scopes=("snsapi_base",),
        client_id_env="RWB_SSO_WECOM_CLIENT_ID",
        client_secret_env="RWB_SSO_WECOM_CLIENT_SECRET",
        pkce_supported=True,
        extra_authorize_params=(("login_type", "CorpApp"),),
    ),
    "oidc": SsoProviderSpec(
        provider_id="oidc",
        display_name="通用 OIDC (Generic OIDC)",
        authorize_url="",
        token_url="",
        userinfo_url="",
        issuer=None,
        scopes=("openid", "profile", "email"),
        client_id_env="RWB_SSO_OIDC_CLIENT_ID",
        client_secret_env="RWB_SSO_OIDC_CLIENT_SECRET",
        pkce_supported=True,
    ),
}


def resolve_sso_credentials(
    spec: SsoProviderSpec,
    *,
    keyring_backend: KeyringLike | None = None,
    environ: Mapping[str, str] | None = None,
) -> tuple[str | None, str | None]:
    """Read ``(client_id, client_secret)`` exclusively from keyring or environment variables."""
    env_map = os.environ if environ is None else environ
    client_id: str | None = None
    client_secret: str | None = None

    if keyring_backend is not None:
        try:
            kr_id = keyring_backend.get_password(
                spec.keyring_service, spec.resolved_keyring_client_id_account()
            )
            if isinstance(kr_id, str) and kr_id.strip():
                client_id = kr_id.strip()
            kr_secret = keyring_backend.get_password(
                spec.keyring_service, spec.resolved_keyring_secret_account()
            )
            if isinstance(kr_secret, str) and kr_secret.strip():
                client_secret = kr_secret.strip()
        except Exception as exc:  # noqa: BLE001 - keyring errors must never leak secrets
            log.warning(
                "sso_keyring_lookup_failed",
                provider_id=spec.provider_id,
                error_type=type(exc).__name__,
            )

    if not client_id:
        env_id = str(env_map.get(spec.client_id_env, "")).strip()
        if env_id:
            client_id = env_id

    if not client_secret:
        env_secret = str(env_map.get(spec.client_secret_env, "")).strip()
        if env_secret:
            client_secret = env_secret

    return client_id, client_secret


class SsoProviderRegistry:
    """Thread-safe registry for built-in and custom enterprise SSO providers."""

    def __init__(self, providers: Mapping[str, SsoProviderSpec] | None = None) -> None:
        self._lock = threading.RLock()
        self._providers: dict[str, SsoProviderSpec] = dict(BUILTIN_SSO_PROVIDERS)
        if providers:
            for key, spec in providers.items():
                self.register_provider(spec, alias=key)

    def register_provider(self, spec: SsoProviderSpec, *, alias: str | None = None) -> None:
        key = (alias or spec.provider_id).strip().lower()
        if not key or not re.fullmatch(r"[a-z0-9_-]{2,32}", key):
            raise SsoOAuthError("无效的 SSO 提供方标识", "sso_invalid_provider", 400)
        with self._lock:
            self._providers[key] = spec

    def get_provider(self, provider_id: str) -> SsoProviderSpec:
        key = str(provider_id or "").strip().lower()
        with self._lock:
            spec = self._providers.get(key)
        if spec is None:
            raise SsoOAuthError(f"未注册的 SSO 提供方: {provider_id}", "sso_unknown_provider", 404)
        return spec

    def list_providers(
        self,
        *,
        keyring_backend: KeyringLike | None = None,
        environ: Mapping[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        with self._lock:
            specs = list(self._providers.values())
        items: list[dict[str, Any]] = []
        for spec in specs:
            cid, csec = resolve_sso_credentials(
                spec, keyring_backend=keyring_backend, environ=environ
            )
            has_endpoint = bool(spec.authorize_url.strip())
            items.append(spec.to_public_dict(configured=bool(cid and csec and has_endpoint)))
        return items


def generate_pkce_pair() -> tuple[str, str]:
    """Generate RFC 7636 PKCE ``(code_verifier, code_challenge)`` using ``S256``."""
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).decode("ascii").rstrip("=")
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


def _validate_https_or_local_url(raw_url: str, *, field_name: str) -> str:
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise SsoOAuthError(f"缺少 {field_name}", "sso_invalid_url", 400)
    cleaned = raw_url.strip()
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise SsoOAuthError(f"{field_name} 包含非法控制字符", "sso_invalid_url", 400)
    parsed = urlparse(cleaned)
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https" and host:
        return cleaned
    if parsed.scheme == "http" and host in _LOCAL_HOSTS:
        return cleaned
    raise SsoOAuthError(
        f"{field_name} 仅允许 https 或本地 localhost 回调地址",
        "sso_invalid_redirect_uri",
        400,
    )


def _validate_return_to(return_to: str) -> str:
    if not isinstance(return_to, str) or not return_to.strip():
        return "/"
    cleaned = return_to.strip()
    if not cleaned.startswith("/") or cleaned.startswith("//") or "\\" in cleaned:
        raise SsoOAuthError("return_to 仅允许站内相对路径", "sso_invalid_return_to", 400)
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise SsoOAuthError("return_to 包含非法字符", "sso_invalid_return_to", 400)
    return cleaned


@dataclass(frozen=True)
class SsoStateRecord:
    """Single-use pending OAuth2/OIDC state and PKCE verifier record."""

    state: str
    provider_id: str
    redirect_uri: str
    code_verifier: str
    code_challenge: str
    nonce: str
    return_to: str
    created_at: float
    expires_at: float


@dataclass(frozen=True)
class SsoAuthorizeRequest:
    """Prepared OAuth2/OIDC authorization redirect payload (never contains client_secret)."""

    provider_id: str
    authorize_url: str
    state: str
    nonce: str
    code_verifier: str
    code_challenge: str
    code_challenge_method: str
    redirect_uri: str
    return_to: str
    expires_at: str


class SsoStateStore:
    """Bounded-memory, thread-safe, single-use TTL store for OAuth2 callback states."""

    def __init__(
        self,
        *,
        ttl_seconds: int = DEFAULT_STATE_TTL_SECONDS,
        max_entries: int = MAX_PENDING_STATES,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if (
            type(ttl_seconds) is not int
            or ttl_seconds < MIN_STATE_TTL_SECONDS
            or ttl_seconds > MAX_STATE_TTL_SECONDS
        ):
            raise SsoOAuthError("state TTL 超出允许范围", "sso_invalid_config", 400)
        self._lock = threading.RLock()
        self._ttl_seconds = ttl_seconds
        self._max_entries = max(16, int(max_entries))
        self._clock = clock
        self._records: dict[str, SsoStateRecord] = {}

    @property
    def ttl_seconds(self) -> int:
        return self._ttl_seconds

    def _prune_locked(self, now_ts: float) -> None:
        expired = [k for k, rec in self._records.items() if now_ts >= rec.expires_at]
        for key in expired:
            self._records.pop(key, None)
        while len(self._records) >= self._max_entries:
            oldest_key = min(self._records, key=lambda k: self._records[k].created_at)
            self._records.pop(oldest_key, None)

    def put(self, record: SsoStateRecord, *, now: float | None = None) -> None:
        now_ts = float(now if now is not None else self._clock())
        with self._lock:
            self._prune_locked(now_ts)
            self._records[record.state] = record

    def consume(
        self,
        *,
        provider_id: str,
        state: str,
        expected_redirect_uri: str | None = None,
        now: float | None = None,
    ) -> SsoStateRecord:
        if not isinstance(state, str) or len(state) < 16:
            raise SsoOAuthError("回调 state 缺失或格式无效", "sso_state_invalid", 400)
        now_ts = float(now if now is not None else self._clock())
        clean_provider = str(provider_id or "").strip().lower()

        with self._lock:
            matched_key: str | None = None
            for candidate in list(self._records.keys()):
                if hmac.compare_digest(candidate, state):
                    matched_key = candidate
                    break
            record = self._records.pop(matched_key, None) if matched_key is not None else None

        if record is None:
            log.warning("sso_state_missing_or_replayed", provider_id=clean_provider)
            raise SsoOAuthError(
                "登录状态无效或已被使用，请重新发起 SSO 登录", "sso_state_invalid", 403
            )

        if now_ts >= record.expires_at:
            log.warning("sso_state_expired", provider_id=clean_provider)
            raise SsoOAuthError("登录状态已过期，请重新发起 SSO 登录", "sso_state_expired", 403)

        if record.provider_id != clean_provider:
            log.warning(
                "sso_state_provider_mismatch",
                expected=record.provider_id,
                actual=clean_provider,
            )
            raise SsoOAuthError("SSO 提供方与回调状态不匹配", "sso_state_mismatch", 403)

        if expected_redirect_uri is not None and record.redirect_uri != expected_redirect_uri:
            raise SsoOAuthError("SSO 回调地址与原始请求不一致", "sso_redirect_mismatch", 403)

        return record


def build_authorize_url(
    provider: SsoProviderSpec | str,
    *,
    redirect_uri: str,
    client_id: str | None = None,
    state_store: SsoStateStore | None = None,
    registry: SsoProviderRegistry | None = None,
    keyring_backend: KeyringLike | None = None,
    environ: Mapping[str, str] | None = None,
    return_to: str = "/",
    scopes: Sequence[str] | None = None,
    now: float | None = None,
) -> SsoAuthorizeRequest:
    """Construct a PKCE-protected OAuth2/OIDC authorize URL and register single-use state."""
    spec = (
        provider
        if isinstance(provider, SsoProviderSpec)
        else (registry or SsoProviderRegistry()).get_provider(provider)
    )
    authorize_base = _validate_https_or_local_url(spec.authorize_url, field_name="authorize_url")
    safe_redirect = _validate_https_or_local_url(redirect_uri, field_name="redirect_uri")
    safe_return_to = _validate_return_to(return_to)

    resolved_client_id = (
        client_id.strip() if isinstance(client_id, str) and client_id.strip() else None
    )
    if not resolved_client_id:
        resolved_client_id, _ = resolve_sso_credentials(
            spec, keyring_backend=keyring_backend, environ=environ
        )
    if not resolved_client_id:
        raise SsoOAuthError(
            f"SSO 提供方 {spec.provider_id} 尚未配置 client_id（环境变量 {spec.client_id_env} 或系统凭据库）",
            "sso_not_configured",
            503,
        )

    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(24)
    code_verifier, code_challenge = generate_pkce_pair()
    now_ts = float(now if now is not None else time.time())
    ttl = state_store.ttl_seconds if state_store is not None else DEFAULT_STATE_TTL_SECONDS
    expires_ts = now_ts + float(ttl)

    if state_store is not None:
        state_store.put(
            SsoStateRecord(
                state=state,
                provider_id=spec.provider_id,
                redirect_uri=safe_redirect,
                code_verifier=code_verifier,
                code_challenge=code_challenge,
                nonce=nonce,
                return_to=safe_return_to,
                created_at=now_ts,
                expires_at=expires_ts,
            ),
            now=now_ts,
        )

    effective_scopes = tuple(scopes) if scopes is not None else spec.scopes
    params: list[tuple[str, str]] = [
        ("response_type", "code"),
        ("client_id", resolved_client_id),
        ("redirect_uri", safe_redirect),
        ("scope", " ".join(s.strip() for s in effective_scopes if s.strip())),
        ("state", state),
        ("nonce", nonce),
    ]
    if spec.pkce_supported:
        params.append(("code_challenge", code_challenge))
        params.append(("code_challenge_method", "S256"))
    params.extend(spec.extra_authorize_params)

    separator = "&" if "?" in authorize_base else "?"
    full_url = f"{authorize_base}{separator}{urlencode(params)}"
    expires_iso = datetime.fromtimestamp(expires_ts, tz=UTC).isoformat().replace("+00:00", "Z")
    log.info("sso_authorize_url_built", provider_id=spec.provider_id, pkce=spec.pkce_supported)
    return SsoAuthorizeRequest(
        provider_id=spec.provider_id,
        authorize_url=full_url,
        state=state,
        nonce=nonce,
        code_verifier=code_verifier,
        code_challenge=code_challenge,
        code_challenge_method="S256" if spec.pkce_supported else "none",
        redirect_uri=safe_redirect,
        return_to=safe_return_to,
        expires_at=expires_iso,
    )


def verify_callback_state(
    state_store: SsoStateStore,
    *,
    provider_id: str,
    state: str,
    expected_redirect_uri: str | None = None,
    now: float | None = None,
) -> SsoStateRecord:
    """Validate and atomically consume a pending OAuth2/OIDC callback state."""
    safe_redirect = (
        _validate_https_or_local_url(expected_redirect_uri, field_name="redirect_uri")
        if expected_redirect_uri is not None
        else None
    )
    return state_store.consume(
        provider_id=provider_id,
        state=state,
        expected_redirect_uri=safe_redirect,
        now=now,
    )


@dataclass(frozen=True)
class ExternalIdentity:
    """Normalized enterprise identity attributes returned after an IdP token/userinfo exchange."""

    provider_id: str
    subject: str
    email: str | None = None
    display_name: str | None = None
    department: str | None = None
    raw_groups: tuple[str, ...] = field(default_factory=tuple)
    email_verified: bool = False


@dataclass(frozen=True)
class SsoIdentityMapping:
    """Result of mapping an external enterprise identity to a local workbench account."""

    status: str  # "linked" | "provisioned" | "provision_pending"
    provider_id: str
    subject: str
    external_key: str
    account_id: str | None
    username: str
    role: str
    email: str | None
    matched_by: str  # "binding" | "verified_email" | "auto_provision" | "none"


def _derive_safe_username(identity: ExternalIdentity) -> str:
    seed = ""
    if identity.email and "@" in identity.email:
        seed = identity.email.split("@", 1)[0].lower()
    elif identity.display_name:
        seed = identity.display_name.lower()
    else:
        seed = identity.subject.lower()

    cleaned = _USERNAME_SAFE_RE.sub("_", seed).strip("._-")
    if not cleaned or not cleaned[0].isalpha():
        cleaned = f"sso_{cleaned}" if cleaned else "sso_user"
    digest = hashlib.sha256(f"{identity.provider_id}:{identity.subject}".encode()).hexdigest()[:6]
    base = cleaned[:50]
    candidate = f"{base}_{digest}"
    return candidate[:63]


def map_external_identity_to_account(
    identity: ExternalIdentity,
    *,
    account_store: AccountStoreLike | None = None,
    existing_bindings: Mapping[str, str] | None = None,
    allowed_domains: Sequence[str] | None = None,
    default_role: str = "user",
    auto_provision: bool = False,
) -> SsoIdentityMapping:
    """Map a verified external SSO identity to an existing or newly provisioned local account."""
    provider_id = str(identity.provider_id or "").strip().lower()
    subject = str(identity.subject or "").strip()
    if not provider_id or not subject:
        raise SsoOAuthError("外部身份缺少 provider_id 或 subject", "sso_identity_invalid", 400)
    if default_role not in ("user", "admin"):
        raise SsoOAuthError("非法默认角色", "sso_invalid_role", 400)

    clean_email = (
        identity.email.strip().lower()
        if isinstance(identity.email, str) and identity.email.strip()
        else None
    )
    if allowed_domains:
        normalized_domains = {d.strip().lower().lstrip("@") for d in allowed_domains if d.strip()}
        if not clean_email or "@" not in clean_email:
            raise SsoOAuthError("该企业登录策略要求已验证的企业邮箱", "sso_domain_denied", 403)
        domain = clean_email.rsplit("@", 1)[-1]
        if domain not in normalized_domains:
            raise SsoOAuthError("邮箱域名不在允许的企业白名单内", "sso_domain_denied", 403)

    external_key = f"{provider_id}:{subject}"
    users = list(account_store.list_users()) if account_store is not None else []
    users_by_id = {getattr(u, "id", None): u for u in users}

    if existing_bindings and external_key in existing_bindings:
        bound_id = existing_bindings[external_key]
        matched_user = users_by_id.get(bound_id)
        if matched_user is not None:
            if not getattr(matched_user, "enabled", True):
                raise SsoOAuthError("绑定的本地账号已停用", "sso_account_disabled", 403)
            return SsoIdentityMapping(
                status="linked",
                provider_id=provider_id,
                subject=subject,
                external_key=external_key,
                account_id=str(matched_user.id),
                username=str(matched_user.username),
                role=str(matched_user.role),
                email=getattr(matched_user, "email", clean_email),
                matched_by="binding",
            )
        if account_store is None:
            return SsoIdentityMapping(
                status="linked",
                provider_id=provider_id,
                subject=subject,
                external_key=external_key,
                account_id=bound_id,
                username=_derive_safe_username(identity),
                role=default_role,
                email=clean_email,
                matched_by="binding",
            )

    if clean_email and identity.email_verified and account_store is not None:
        for user in users:
            user_email = getattr(user, "email", None)
            if isinstance(user_email, str) and user_email.strip().lower() == clean_email:
                if not getattr(user, "enabled", True):
                    raise SsoOAuthError("匹配的本地账号已停用", "sso_account_disabled", 403)
                return SsoIdentityMapping(
                    status="linked",
                    provider_id=provider_id,
                    subject=subject,
                    external_key=external_key,
                    account_id=str(user.id),
                    username=str(user.username),
                    role=str(user.role),
                    email=user_email,
                    matched_by="verified_email",
                )

    suggested_username = _derive_safe_username(identity)
    if auto_provision and account_store is not None:
        random_secret_pw = secrets.token_urlsafe(32)
        created = account_store.create_user(
            suggested_username,
            random_secret_pw,
            role=default_role,
            email=clean_email,
        )
        log.info("sso_account_provisioned", provider_id=provider_id, role=default_role)
        return SsoIdentityMapping(
            status="provisioned",
            provider_id=provider_id,
            subject=subject,
            external_key=external_key,
            account_id=str(created.id),
            username=str(created.username),
            role=str(created.role),
            email=getattr(created, "email", clean_email),
            matched_by="auto_provision",
        )

    return SsoIdentityMapping(
        status="provision_pending",
        provider_id=provider_id,
        subject=subject,
        external_key=external_key,
        account_id=None,
        username=suggested_username,
        role=default_role,
        email=clean_email,
        matched_by="none",
    )


_BINDINGS_SCHEMA = """
CREATE TABLE IF NOT EXISTS sso_account_bindings (
    external_key TEXT PRIMARY KEY,
    provider_id TEXT NOT NULL,
    subject TEXT NOT NULL,
    account_id TEXT NOT NULL,
    email TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sso_bindings_account ON sso_account_bindings(account_id);
"""


class SsoBindingStore:
    """SQLite-backed store mapping verified external SSO identities to local accounts."""

    def __init__(
        self,
        root: Path | str | None = None,
        *,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self._lock = threading.RLock()
        self._clock = clock
        self._root = Path(root) if root is not None else None
        if self._root is not None:
            self._root.mkdir(parents=True, exist_ok=True)
            self._db_path = str(self._root / "sso_bindings.sqlite3")
            self._memory_conn: sqlite3.Connection | None = None
        else:
            self._db_path = ":memory:"
            self._memory_conn = sqlite3.connect(":memory:", check_same_thread=False)
        with self._db(write=True) as conn:
            conn.executescript(_BINDINGS_SCHEMA)

    @contextmanager
    def _db(self, *, write: bool = False):
        with self._lock:
            try:
                if self._memory_conn is not None:
                    conn = self._memory_conn
                    conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                    try:
                        yield conn
                        conn.commit()
                    except Exception:
                        conn.rollback()
                        raise
                else:
                    with closing(sqlite3.connect(self._db_path, timeout=15.0)) as conn:
                        conn.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                        try:
                            yield conn
                            conn.commit()
                        except Exception:
                            conn.rollback()
                            raise
            except SsoOAuthError:
                raise
            except (sqlite3.Error, OSError) as exc:
                log.error("sso_binding_store_failed", error_type=type(exc).__name__)
                raise SsoOAuthError("SSO 绑定存储暂时不可用", "sso_store_unavailable", 503) from exc

    def get_bindings_map(self) -> dict[str, str]:
        with self._db(write=False) as conn:
            rows = conn.execute(
                "SELECT external_key, account_id FROM sso_account_bindings"
            ).fetchall()
        return {str(r[0]): str(r[1]) for r in rows}

    def upsert_binding(
        self,
        *,
        provider_id: str,
        subject: str,
        account_id: str,
        email: str | None = None,
        now: float | None = None,
    ) -> dict[str, Any]:
        clean_provider = str(provider_id or "").strip().lower()
        clean_subject = str(subject or "").strip()
        clean_account_id = str(account_id or "").strip()
        if not clean_provider or not clean_subject or not clean_account_id:
            raise SsoOAuthError("SSO 账号绑定参数不完整", "sso_binding_invalid", 400)
        external_key = f"{clean_provider}:{clean_subject}"
        ts = float(now if now is not None else self._clock())
        with self._db(write=True) as conn:
            conn.execute(
                """
                INSERT INTO sso_account_bindings
                    (external_key, provider_id, subject, account_id, email, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(external_key) DO UPDATE SET
                    account_id = excluded.account_id,
                    email = excluded.email,
                    updated_at = excluded.updated_at
                """,
                (external_key, clean_provider, clean_subject, clean_account_id, email, ts, ts),
            )
        return {
            "external_key": external_key,
            "provider_id": clean_provider,
            "subject": clean_subject,
            "account_id": clean_account_id,
        }

    def list_bindings(self, *, account_id: str | None = None) -> list[dict[str, Any]]:
        with self._db(write=False) as conn:
            if account_id is not None:
                rows = conn.execute(
                    """
                    SELECT external_key, provider_id, subject, account_id, email, created_at, updated_at
                    FROM sso_account_bindings
                    WHERE account_id = ?
                    ORDER BY updated_at DESC
                    """,
                    (account_id,),
                ).fetchall()
            else:
                rows = conn.execute("""
                    SELECT external_key, provider_id, subject, account_id, email, created_at, updated_at
                    FROM sso_account_bindings
                    ORDER BY updated_at DESC
                    """).fetchall()
        return [
            {
                "external_key": str(r[0]),
                "provider_id": str(r[1]),
                "subject": str(r[2]),
                "account_id": str(r[3]),
                "email": r[4],
            }
            for r in rows
        ]

    def delete_bindings_for_account(self, account_id: str) -> int:
        if not isinstance(account_id, str) or not account_id.strip():
            return 0
        with self._db(write=True) as conn:
            cur = conn.execute(
                "DELETE FROM sso_account_bindings WHERE account_id = ?",
                (account_id.strip(),),
            )
            return max(0, int(cur.rowcount or 0))


def parse_provider_userinfo(provider_id: str, payload: Mapping[str, Any]) -> ExternalIdentity:
    """Normalize Feishu / DingTalk / WeCom / OIDC userinfo payloads into ``ExternalIdentity``."""
    pid = str(provider_id or "").strip().lower()
    data: Mapping[str, Any] = payload
    nested = payload.get("data")
    if isinstance(nested, Mapping) and not payload.get("sub"):
        data = nested

    subject = ""
    for key in ("sub", "union_id", "open_id", "unionId", "openId", "userid", "UserId", "id"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            subject = val.strip()
            break
    if not subject:
        raise SsoOAuthError("IdP 返回的身份信息缺少主体标识", "sso_identity_invalid", 502)

    email: str | None = None
    for key in ("email", "enterprise_email", "biz_mail"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            email = val.strip().lower()
            break

    display_name: str | None = None
    for key in ("name", "nick", "nickname", "en_name", "preferred_username"):
        val = data.get(key)
        if isinstance(val, str) and val.strip():
            display_name = val.strip()[:120]
            break

    raw_verified = data.get("email_verified")
    email_verified = bool(raw_verified) if raw_verified is not None else bool(email)

    return ExternalIdentity(
        provider_id=pid,
        subject=subject,
        email=email,
        display_name=display_name,
        email_verified=email_verified,
    )


def _post_json_or_form(
    url: str,
    *,
    json_body: dict[str, Any] | None = None,
    form_body: dict[str, str] | None = None,
    headers: Mapping[str, str] | None = None,
    timeout_seconds: float = 10.0,
) -> dict[str, Any]:
    _validate_https_or_local_url(url, field_name="token_url")
    req_headers: dict[str, str] = {"Accept": "application/json", "User-Agent": "RWB-SSO/1.0"}
    if headers:
        req_headers.update(headers)
    if json_body is not None:
        raw_data = json.dumps(json_body).encode("utf-8")
        req_headers["Content-Type"] = "application/json; charset=utf-8"
    elif form_body is not None:
        raw_data = urlencode(form_body).encode("utf-8")
        req_headers["Content-Type"] = "application/x-www-form-urlencoded"
    else:
        raw_data = None
    req = urllib.request.Request(
        url,
        data=raw_data,
        headers=req_headers,
        method="POST" if raw_data is not None else "GET",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_seconds) as resp:
            body = resp.read().decode("utf-8", errors="replace")
    except (urllib.error.URLError, OSError, ValueError) as exc:
        raise SsoOAuthError("SSO 令牌或用户信息交换失败", "sso_exchange_failed", 502) from exc
    try:
        parsed = json.loads(body)
    except json.JSONDecodeError as exc:
        raise SsoOAuthError("SSO 提供方返回了无效 JSON", "sso_exchange_failed", 502) from exc
    if not isinstance(parsed, dict):
        raise SsoOAuthError("SSO 提供方返回结构无效", "sso_exchange_failed", 502)
    return parsed


def exchange_code_for_identity(
    spec: SsoProviderSpec,
    *,
    code: str,
    code_verifier: str,
    redirect_uri: str,
    client_id: str,
    client_secret: str,
    timeout_seconds: float = 10.0,
) -> ExternalIdentity:
    """Exchange an authorization code + PKCE verifier for a verified ``ExternalIdentity``."""
    clean_code = str(code or "").strip()
    if not clean_code:
        raise SsoOAuthError("缺少授权码 code", "sso_code_missing", 400)
    if not spec.token_url.strip() or not spec.userinfo_url.strip():
        raise SsoOAuthError(
            f"SSO 提供方 {spec.provider_id} 尚未配置 token/userinfo 端点",
            "sso_not_configured",
            503,
        )

    if spec.provider_id == "dingtalk":
        token_resp = _post_json_or_form(
            spec.token_url,
            json_body={
                "clientId": client_id,
                "clientSecret": client_secret,
                "code": clean_code,
                "grantType": "authorization_code",
                "codeVerifier": code_verifier,
            },
            timeout_seconds=timeout_seconds,
        )
        access_token = str(token_resp.get("accessToken") or "").strip()
        if not access_token:
            raise SsoOAuthError("钉钉未返回有效访问令牌", "sso_exchange_failed", 502)
        userinfo = _post_json_or_form(
            spec.userinfo_url,
            headers={"x-acs-dingtalk-access-token": access_token},
            timeout_seconds=timeout_seconds,
        )
        return parse_provider_userinfo(spec.provider_id, userinfo)

    if spec.provider_id == "feishu":
        token_resp = _post_json_or_form(
            spec.token_url,
            json_body={
                "grant_type": "authorization_code",
                "client_id": client_id,
                "client_secret": client_secret,
                "code": clean_code,
                "redirect_uri": redirect_uri,
                "code_verifier": code_verifier,
            },
            timeout_seconds=timeout_seconds,
        )
        raw_data = token_resp.get("data")
        token_data: dict[str, Any] = raw_data if isinstance(raw_data, dict) else token_resp
        access_token = str(token_data.get("access_token") or "").strip()
        if not access_token:
            raise SsoOAuthError("飞书未返回有效访问令牌", "sso_exchange_failed", 502)
        userinfo = _post_json_or_form(
            spec.userinfo_url,
            headers={"Authorization": f"Bearer {access_token}"},
            timeout_seconds=timeout_seconds,
        )
        return parse_provider_userinfo(spec.provider_id, userinfo)

    if spec.provider_id == "wecom":
        token_url = (
            f"{spec.token_url}?{urlencode({'corpid': client_id, 'corpsecret': client_secret})}"
        )
        token_resp = _post_json_or_form(token_url, timeout_seconds=timeout_seconds)
        access_token = str(token_resp.get("access_token") or "").strip()
        if not access_token:
            raise SsoOAuthError("企业微信未返回有效访问令牌", "sso_exchange_failed", 502)
        info_url = (
            f"{spec.userinfo_url}?{urlencode({'access_token': access_token, 'code': clean_code})}"
        )
        userinfo = _post_json_or_form(info_url, timeout_seconds=timeout_seconds)
        return parse_provider_userinfo(spec.provider_id, userinfo)

    # Generic OIDC / OAuth2 PKCE
    token_resp = _post_json_or_form(
        spec.token_url,
        form_body={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "client_secret": client_secret,
            "code": clean_code,
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
        },
        timeout_seconds=timeout_seconds,
    )
    access_token = str(token_resp.get("access_token") or "").strip()
    if not access_token:
        raise SsoOAuthError("OIDC 未返回有效访问令牌", "sso_exchange_failed", 502)
    userinfo = _post_json_or_form(
        spec.userinfo_url,
        headers={"Authorization": f"Bearer {access_token}"},
        timeout_seconds=timeout_seconds,
    )
    return parse_provider_userinfo(spec.provider_id, userinfo)


IdentityResolver = Callable[[SsoProviderSpec, str, SsoStateRecord, str, str], ExternalIdentity]


@dataclass(frozen=True)
class SsoCallbackOutcome:
    """Result of validating an SSO callback, exchanging PKCE code, and mapping the account."""

    provider_id: str
    mapping: SsoIdentityMapping
    return_to: str
    nonce: str


def complete_sso_callback(
    *,
    provider_id: str,
    code: str,
    state: str,
    state_store: SsoStateStore,
    registry: SsoProviderRegistry | None = None,
    keyring_backend: KeyringLike | None = None,
    environ: Mapping[str, str] | None = None,
    expected_redirect_uri: str | None = None,
    account_store: AccountStoreLike | None = None,
    binding_store: SsoBindingStore | None = None,
    allowed_domains: Sequence[str] | None = None,
    default_role: str = "user",
    auto_provision: bool = False,
    identity_resolver: IdentityResolver | None = None,
    now: float | None = None,
) -> SsoCallbackOutcome:
    """Validate single-use PKCE state, exchange code for identity, and map to a local account."""
    spec = (registry or SsoProviderRegistry()).get_provider(provider_id)
    client_id, client_secret = resolve_sso_credentials(
        spec, keyring_backend=keyring_backend, environ=environ
    )
    if not client_id or not client_secret:
        raise SsoOAuthError(
            f"SSO 提供方 {spec.provider_id} 尚未配置完整凭据（{spec.client_id_env} / {spec.client_secret_env}）",
            "sso_not_configured",
            503,
        )
    clean_code = str(code or "").strip()
    if not clean_code or len(clean_code) > 2048:
        raise SsoOAuthError("回调缺少有效的授权码 code", "sso_code_missing", 400)

    state_rec = verify_callback_state(
        state_store,
        provider_id=spec.provider_id,
        state=state,
        expected_redirect_uri=expected_redirect_uri,
        now=now,
    )

    if identity_resolver is not None:
        identity = identity_resolver(spec, clean_code, state_rec, client_id, client_secret)
    else:
        identity = exchange_code_for_identity(
            spec,
            code=clean_code,
            code_verifier=state_rec.code_verifier,
            redirect_uri=state_rec.redirect_uri,
            client_id=client_id,
            client_secret=client_secret,
        )

    existing_bindings = binding_store.get_bindings_map() if binding_store is not None else None
    mapping = map_external_identity_to_account(
        identity,
        account_store=account_store,
        existing_bindings=existing_bindings,
        allowed_domains=allowed_domains,
        default_role=default_role,
        auto_provision=auto_provision,
    )
    if (
        binding_store is not None
        and mapping.account_id is not None
        and mapping.status in {"linked", "provisioned"}
    ):
        binding_store.upsert_binding(
            provider_id=mapping.provider_id,
            subject=mapping.subject,
            account_id=mapping.account_id,
            email=mapping.email,
            now=now,
        )

    log.info(
        "sso_callback_completed",
        provider_id=spec.provider_id,
        status=mapping.status,
        matched_by=mapping.matched_by,
    )
    return SsoCallbackOutcome(
        provider_id=spec.provider_id,
        mapping=mapping,
        return_to=state_rec.return_to,
        nonce=state_rec.nonce,
    )


def issue_account_session(
    account_store: Any,
    account_id: str,
    *,
    user_agent: str | None = None,
    device_label: str | None = None,
) -> tuple[str, Any]:
    """Mint a standard revocable opaque session in ``AccountStore`` after verified SSO login."""
    from .accounts import (
        MAX_SESSIONS_PER_USER,
        SESSION_TTL_SECONDS,
        AccountError,
        parse_user_agent_device,
    )

    account = account_store.get_user(account_id)
    if not account.enabled:
        raise AccountError("account_disabled", 403)
    now = float(account_store._now())
    gov = account_store.get_user_governance(account_id)
    raw_expires = gov.get("expires_at")
    if raw_expires is not None and now >= float(raw_expires):
        raise AccountError("account_expired", 403, "账号已过期，请联系管理员续期。")

    token = secrets.token_urlsafe(32)
    token_hash = account_store._token_hash(token)
    if token_hash is None:
        raise SsoOAuthError("无法签发会话令牌", "sso_session_failed", 500)
    parsed_label, parsed_type = parse_user_agent_device(user_agent)
    resolved_label = (device_label or parsed_label)[:64]
    session_id = str(uuid.uuid4())
    with account_store._connection(write=True, operation="sso_session") as db:
        db.execute("DELETE FROM sessions WHERE expires_at <= ?", (now,))
        db.execute(
            "DELETE FROM sessions WHERE token_hash IN (SELECT token_hash FROM sessions "
            "WHERE user_id=? ORDER BY created_at DESC, rowid DESC LIMIT -1 OFFSET ?)",
            (account.id, MAX_SESSIONS_PER_USER - 1),
        )
        db.execute(
            "INSERT INTO sessions "
            "(token_hash, user_id, created_at, expires_at, "
            "session_id, device_label, device_type, last_seen_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            (
                token_hash,
                account.id,
                now,
                now + SESSION_TTL_SECONDS,
                session_id,
                resolved_label,
                parsed_type,
                now,
            ),
        )
        db.execute("UPDATE accounts SET last_active_at=? WHERE id=?", (now, account.id))
    log.info("sso_session_issued", account_id=account.id)
    return token, account
