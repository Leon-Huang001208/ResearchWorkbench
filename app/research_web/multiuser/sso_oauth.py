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
import os
import re
import secrets
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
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
