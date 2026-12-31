"""Layered security controls for the Research Web multiuser gateway.

Provides bounded-memory, zero-dependency protections against:
- Login and Bearer PAT brute-force attacks (IP rate limit + progressive account lockout)
- Vulnerability scanners, automated scrapers, and search-engine indexing
- Unauthenticated and authenticated CC/flood traffic (tiered token-bucket rate limits)
- Authenticated bulk data scraping (dedicated data-endpoint budget + high-volume audit logs)
- Spoofed X-Forwarded-For headers (trusted-proxy rightmost-hop client IP resolution)
"""

from __future__ import annotations

import hashlib
import ipaddress
import os
import re
import secrets
import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from fastapi import Request

from core.observability import get_logger

log = get_logger(__name__)

ROBOTS_TXT_BODY = "User-agent: *\nDisallow: /\n"

EXTRA_SECURITY_HEADERS: dict[str, str] = {
    "X-Frame-Options": "DENY",
    "X-Robots-Tag": "noindex, nofollow, noarchive, nosnippet",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}

SCANNER_PATH_FRAGMENTS: tuple[str, ...] = (
    "/.env",
    "/.git",
    "/.svn",
    "/.hg",
    "/.aws",
    "/.ssh",
    "/.ds_store",
    "/wp-login",
    "/wp-admin",
    "/wp-content",
    "/wp-includes",
    "/xmlrpc.php",
    "/phpmyadmin",
    "/pma/",
    "/adminer",
    "/actuator",
    "/vendor/phpunit",
    "/cgi-bin/",
    "/boaform/",
    "/eval-stdin.php",
    "/shell.php",
    "/backup.sql",
    "/dump.sql",
    "/config.php",
    "/etc/passwd",
)

SCANNER_UA_MARKERS: tuple[str, ...] = (
    "sqlmap",
    "nikto",
    "nmap",
    "masscan",
    "zgrab",
    "nuclei",
    "dirbuster",
    "gobuster",
    "ffuf",
    "wpscan",
    "acunetix",
    "nessus",
    "openvas",
    "havij",
    "w3af",
    "hydra",
    "medusa",
    "nessus",
    "censysinspect",
    "shodan",
)

CRAWLER_UA_MARKERS: tuple[str, ...] = (
    "scrapy",
    "bytespider",
    "gptbot",
    "ccbot",
    "claudebot",
    "oai-searchbot",
    "chatgpt-user",
    "semrushbot",
    "ahrefsbot",
    "mj12bot",
    "dotbot",
    "petalbot",
    "bingbot",
    "googlebot",
    "baiduspider",
    "sogou",
    "360spider",
    "yandexbot",
    "blexbot",
    "dataforseobot",
    "amazonbot",
    "meta-externalagent",
    "applebot-extended",
    "facebookexternalhit",
)

DATA_INTENSIVE_PREFIXES: tuple[str, ...] = (
    "/api/research/data/",
    "/api/research/market/",
    "/api/research/assets/",
    "/api/research/reports/",
    "/api/research/export",
    "/mcp/harness",
)

STATIC_ASSET_PREFIXES: tuple[str, ...] = (
    "/static/",
    "/server-static/",
    "/favicon.ico",
)

RateLimitTier = Literal["auth", "export", "ai", "default"]

DEFAULT_TIER_RATE_LIMITS: dict[RateLimitTier, tuple[int, float]] = {
    "auth": (15, 60.0),
    "export": (20, 60.0),
    "ai": (30, 60.0),
    "default": (120, 60.0),
}

_AUTH_TIER_PREFIXES: tuple[str, ...] = (
    "/api/server/login",
    "/api/server/logout",
    "/api/server/me/password",
    "/api/server/me/mcp-tokens",
    "/oauth/",
    "/authorize",
    "/token",
)
_EXPORT_TIER_MARKERS: tuple[str, ...] = (
    "/export",
    "/download",
    "/api/research/export",
)
_AI_TIER_PREFIXES: tuple[str, ...] = (
    "/api/research/fingpt/",
    "/api/research/ai-news/",
    "/api/research/aihot/",
    "/api/research/sessions/",
    "/api/research/qa/",
)


def classify_rate_limit_tier(path: str) -> RateLimitTier:
    """Classify an HTTP request path into one of the four rate-limit tiers."""
    normalized = (path or "/").split("?", 1)[0].strip().lower()
    if any(normalized == prefix or normalized.startswith(prefix) for prefix in _AUTH_TIER_PREFIXES):
        return "auth"
    if any(marker in normalized for marker in _EXPORT_TIER_MARKERS):
        return "export"
    if any(normalized.startswith(prefix) for prefix in _AI_TIER_PREFIXES):
        return "ai"
    return "default"


class TieredSlidingWindowLimiter:
    """Bounded-memory per-(ip, user, tier) sliding-window rate limiter."""

    def __init__(
        self,
        tier_limits: dict[str, tuple[int, float]] | None = None,
        *,
        max_tracked_keys: int = 10000,
        clock: Callable[[], float] | None = None,
    ) -> None:
        merged: dict[str, tuple[int, float]] = {
            str(k): v for k, v in DEFAULT_TIER_RATE_LIMITS.items()
        }
        if tier_limits:
            for tier_name, (limit_val, window_val) in tier_limits.items():
                merged[str(tier_name).strip().lower()] = (
                    max(1, int(limit_val)),
                    max(1.0, float(window_val)),
                )
        self._tier_limits = merged
        self._max_tracked_keys = max(16, int(max_tracked_keys))
        self._now = clock or time.monotonic
        self._lock = threading.Lock()
        self._windows: dict[tuple[str, str, str], deque[float]] = {}

    def _resolve_rule(
        self, tier: str, limit: int | None, window_seconds: float | None
    ) -> tuple[str, int, float]:
        norm_tier = tier.strip().lower() if isinstance(tier, str) else "default"
        if norm_tier not in self._tier_limits:
            norm_tier = "default"
        base_limit, base_window = self._tier_limits[norm_tier]
        eff_limit = max(1, int(limit)) if limit is not None else base_limit
        eff_window = max(1.0, float(window_seconds)) if window_seconds is not None else base_window
        return norm_tier, eff_limit, eff_window

    @staticmethod
    def _key(client_ip: str, user_id: str | None, tier: str) -> tuple[str, str, str]:
        ip_part = (_valid_ip_text(client_ip) or client_ip.strip() or "unknown")[:64]
        user_part = (
            user_id.strip()[:128] if isinstance(user_id, str) and user_id.strip() else "anon"
        )
        return (ip_part, user_part, tier)

    def _evict_if_full(self) -> None:
        if len(self._windows) >= self._max_tracked_keys:
            drop = max(1, self._max_tracked_keys // 10)
            for key in list(self._windows.keys())[:drop]:
                self._windows.pop(key, None)

    def check(
        self,
        client_ip: str,
        user_id: str | None,
        tier: RateLimitTier = "default",
        *,
        limit: int | None = None,
        window_seconds: float | None = None,
    ) -> ShieldDecision:
        """Consume one slot in the ``(ip, user, tier)`` sliding window or return HTTP 429."""
        norm_tier, max_requests, window = self._resolve_rule(tier, limit, window_seconds)
        key = self._key(client_ip, user_id, norm_tier)
        now = self._now()
        cutoff = now - window
        with self._lock:
            hits = self._windows.get(key)
            if hits is None:
                self._evict_if_full()
                hits = deque()
                self._windows[key] = hits
            while hits and hits[0] <= cutoff:
                hits.popleft()
            if len(hits) >= max_requests:
                retry_after = max(1, int(window - (now - hits[0]) + 0.999))
                return ShieldDecision(
                    allowed=False,
                    status_code=429,
                    error_code="rate_limited",
                    retry_after=retry_after,
                )
            hits.append(now)
            return ShieldDecision(allowed=True)

    def remaining(
        self,
        client_ip: str,
        user_id: str | None,
        tier: RateLimitTier = "default",
        *,
        limit: int | None = None,
        window_seconds: float | None = None,
    ) -> int:
        """Return remaining request slots in the current sliding window without consuming."""
        norm_tier, max_requests, window = self._resolve_rule(tier, limit, window_seconds)
        key = self._key(client_ip, user_id, norm_tier)
        now = self._now()
        cutoff = now - window
        with self._lock:
            hits = self._windows.get(key)
            if not hits:
                return max_requests
            while hits and hits[0] <= cutoff:
                hits.popleft()
            return max(0, max_requests - len(hits))

    def reset(
        self,
        client_ip: str | None = None,
        user_id: str | None = None,
        tier: RateLimitTier | None = None,
    ) -> int:
        """Clear matching sliding-window buckets and return count removed."""
        with self._lock:
            if client_ip is None and user_id is None and tier is None:
                removed = len(self._windows)
                self._windows.clear()
                return removed
            ip_filter = (
                (_valid_ip_text(client_ip) or client_ip.strip()) if client_ip is not None else None
            )
            user_filter = user_id.strip() if isinstance(user_id, str) and user_id.strip() else None
            tier_filter = tier.strip().lower() if isinstance(tier, str) else None
            to_drop = [
                k
                for k in self._windows
                if (ip_filter is None or k[0] == ip_filter)
                and (user_filter is None or k[1] == user_filter)
                and (tier_filter is None or k[2] == tier_filter)
            ]
            for k in to_drop:
                self._windows.pop(k, None)
            return len(to_drop)


def _env_int(name: str, default: int, *, minimum: int = 1) -> int:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return max(minimum, value)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name, "").strip().lower()
    if not raw:
        return default
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    return default


def _parse_trusted_proxies(raw: str) -> frozenset[str]:
    items = [part.strip() for part in raw.split(",") if part.strip()]
    return frozenset(items) if items else frozenset({"127.0.0.1", "::1"})


def _valid_ip_text(value: str) -> str | None:
    text = value.strip()
    if not text:
        return None
    if text.startswith("[") and "]" in text:
        text = text[1 : text.index("]")]
    try:
        return str(ipaddress.ip_address(text))
    except ValueError:
        return None


_PAT_SUBSTRING_RE = re.compile(r"rwb_pat_[A-Za-z0-9._-]+", re.IGNORECASE)


def _redact_pat_substrings(text: str) -> str:
    return _PAT_SUBSTRING_RE.sub("[redacted]", text)


def _identifier_fingerprint(identifier: str) -> str:
    normalized = identifier.strip().lower().encode("utf-8", errors="ignore")
    return hashlib.sha256(normalized).hexdigest()[:12]


def _safe_display_label(identifier: str) -> str:
    cleaned = "".join(ch for ch in identifier.strip() if ord(ch) >= 32 and ord(ch) != 127)
    if not cleaned or cleaned.lower().startswith("rwb_pat_"):
        return _identifier_fingerprint(identifier)
    return _redact_pat_substrings(cleaned).lower()[:128]


def _sanitize_event_path(path: str | None) -> str | None:
    if not path:
        return None
    base = path.split("?", 1)[0].split("#", 1)[0]
    cleaned = "".join(ch for ch in base if ord(ch) >= 32 and ord(ch) != 127)
    return _redact_pat_substrings(cleaned)[:120] or None


@dataclass(frozen=True)
class SecurityConfig:
    enabled: bool = True
    trusted_proxies: frozenset[str] = frozenset({"127.0.0.1", "::1"})
    login_ip_limit_per_min: int = 15
    login_account_max_failures: int = 5
    login_account_lock_seconds: int = 300
    login_account_hard_failures: int = 10
    login_account_hard_lock_seconds: int = 1800
    bearer_fail_ip_limit_per_min: int = 20
    bearer_fail_ban_seconds: int = 600
    anon_ip_limit_per_min: int = 120
    anon_ip_burst: int = 40
    static_limit_per_min: int = 1800
    static_burst: int = 400
    user_api_limit_per_min: int = 600
    user_api_burst: int = 150
    user_data_limit_per_min: int = 120
    user_data_burst: int = 65
    bridge_limit_per_min: int = 600
    bridge_burst: int = 160
    scanner_strike_window_seconds: int = 300
    scanner_strike_threshold: int = 3
    scanner_ban_seconds: int = 900
    high_volume_data_window_seconds: int = 300
    high_volume_data_audit_threshold: int = 150
    max_tracked_keys: int = 10000

    @classmethod
    def from_env(cls) -> SecurityConfig:
        return cls(
            enabled=_env_bool("RWB_SECURITY_SHIELD_ENABLED", True),
            trusted_proxies=_parse_trusted_proxies(
                os.environ.get("RWB_TRUSTED_PROXY_IPS", "127.0.0.1,::1")
            ),
            login_ip_limit_per_min=_env_int("RWB_LOGIN_IP_LIMIT_PER_MIN", 15),
            login_account_max_failures=_env_int("RWB_LOGIN_MAX_FAILURES", 5),
            login_account_lock_seconds=_env_int("RWB_LOGIN_LOCK_SECONDS", 300),
            login_account_hard_failures=_env_int("RWB_LOGIN_HARD_FAILURES", 10),
            login_account_hard_lock_seconds=_env_int("RWB_LOGIN_HARD_LOCK_SECONDS", 1800),
            bearer_fail_ip_limit_per_min=_env_int("RWB_BEARER_FAIL_LIMIT_PER_MIN", 20),
            bearer_fail_ban_seconds=_env_int("RWB_BEARER_FAIL_BAN_SECONDS", 600),
            anon_ip_limit_per_min=_env_int("RWB_ANON_IP_LIMIT_PER_MIN", 120),
            anon_ip_burst=_env_int("RWB_ANON_IP_BURST", 40),
            static_limit_per_min=_env_int("RWB_STATIC_LIMIT_PER_MIN", 1800),
            static_burst=_env_int("RWB_STATIC_BURST", 400),
            user_api_limit_per_min=_env_int("RWB_USER_API_LIMIT_PER_MIN", 600),
            user_api_burst=_env_int("RWB_USER_API_BURST", 150),
            user_data_limit_per_min=_env_int("RWB_USER_DATA_LIMIT_PER_MIN", 120),
            user_data_burst=_env_int("RWB_USER_DATA_BURST", 65),
            bridge_limit_per_min=_env_int("RWB_BRIDGE_LIMIT_PER_MIN", 600),
            bridge_burst=_env_int("RWB_BRIDGE_BURST", 160),
            scanner_strike_threshold=_env_int("RWB_SCANNER_STRIKE_THRESHOLD", 3),
            scanner_ban_seconds=_env_int("RWB_SCANNER_BAN_SECONDS", 900),
            high_volume_data_audit_threshold=_env_int("RWB_DATA_AUDIT_THRESHOLD", 150),
        )


@dataclass(frozen=True)
class ShieldDecision:
    allowed: bool
    status_code: int = 200
    error_code: str = ""
    retry_after: int | None = None


@dataclass
class _TokenBucket:
    tokens: float
    updated_at: float


@dataclass
class _AccountFailureState:
    consecutive_failures: int = 0
    locked_until: float = 0.0
    locked_until_wall: float = 0.0
    last_attempt_at: float = 0.0


class GatewaySecurityShield:
    """In-process bounded security shield for the multiuser FastAPI gateway."""

    def __init__(
        self,
        config: SecurityConfig | None = None,
        *,
        clock: Callable[[], float] | None = None,
    ) -> None:
        self.config = config or SecurityConfig.from_env()
        self._now = clock or time.monotonic
        self._mono_start = self._now()
        self._wall_start = time.time()
        self._lock = threading.Lock()
        self._buckets: dict[str, _TokenBucket] = {}
        self._login_ip_hits: dict[str, deque[float]] = {}
        self._account_failures: dict[str, _AccountFailureState] = {}
        self._fingerprint_labels: dict[str, str] = {}
        self._bearer_ip_fails: dict[str, deque[float]] = {}
        self._scanner_strikes: dict[str, deque[float]] = {}
        self._ip_bans: dict[str, tuple[float, str]] = {}
        self._ip_ban_wall_expiries: dict[str, float] = {}
        self._data_audit_hits: dict[str, deque[float]] = {}
        self._data_audit_last_logged: dict[str, float] = {}
        self._audit_events: deque[dict[str, Any]] = deque(maxlen=500)
        self._user_calls: dict[str, deque[list[Any]]] = {}
        self._failure_timestamps: deque[float] = deque(maxlen=10000)
        self._rate_limit_timestamps: deque[float] = deque(maxlen=10000)
        self._scanner_block_timestamps: deque[float] = deque(maxlen=10000)
        self._tiered_limiter = TieredSlidingWindowLimiter(
            {
                "auth": (self.config.login_ip_limit_per_min, 60.0),
                "export": DEFAULT_TIER_RATE_LIMITS["export"],
                "ai": DEFAULT_TIER_RATE_LIMITS["ai"],
                "default": DEFAULT_TIER_RATE_LIMITS["default"],
            },
            max_tracked_keys=self.config.max_tracked_keys,
            clock=self._now,
        )

    def resolve_client_ip(self, request: Request) -> str:
        peer = request.client.host if request.client and request.client.host else ""
        peer_ip = _valid_ip_text(peer) or peer or "unknown"
        if peer_ip not in self.config.trusted_proxies:
            return peer_ip

        xff = request.headers.get("x-forwarded-for", "").strip()
        if xff:
            hops = [hop.strip() for hop in xff.split(",") if hop.strip()]
            for hop in reversed(hops):
                parsed = _valid_ip_text(hop)
                if parsed and parsed not in self.config.trusted_proxies:
                    return parsed

        x_real = _valid_ip_text(request.headers.get("x-real-ip", ""))
        if x_real and x_real not in self.config.trusted_proxies:
            return x_real
        return peer_ip

    def _evict_if_full(self, store: dict) -> None:
        cap = self.config.max_tracked_keys
        if len(store) >= cap:
            drop = max(1, cap // 10)
            for key in list(store.keys())[:drop]:
                store.pop(key, None)

    def _prune_window(self, hits: deque[float], now: float, window: float) -> None:
        cutoff = now - window
        while hits and hits[0] <= cutoff:
            hits.popleft()

    def _record_window_hit(
        self, store: dict[str, deque[float]], key: str, now: float, window: float
    ) -> int:
        hits = store.get(key)
        if hits is None:
            self._evict_if_full(store)
            hits = deque()
            store[key] = hits
        self._prune_window(hits, now, window)
        hits.append(now)
        return len(hits)

    def _consume_bucket(
        self, key: str, rate_per_min: int, burst: int, now: float
    ) -> tuple[bool, int]:
        rate_per_sec = max(0.01, float(rate_per_min) / 60.0)
        capacity = float(max(1, burst))
        bucket = self._buckets.get(key)
        if bucket is None:
            self._evict_if_full(self._buckets)
            bucket = _TokenBucket(tokens=capacity, updated_at=now)
            self._buckets[key] = bucket
        elapsed = max(0.0, now - bucket.updated_at)
        bucket.tokens = min(capacity, bucket.tokens + elapsed * rate_per_sec)
        bucket.updated_at = now
        if bucket.tokens >= 1.0:
            bucket.tokens -= 1.0
            return True, 0
        needed = 1.0 - bucket.tokens
        retry_after = max(1, int((needed / rate_per_sec) + 0.999))
        return False, retry_after

    def _wall_now(self, mono_now: float | None = None) -> float:
        current = self._now() if mono_now is None else mono_now
        return self._wall_start + (current - self._mono_start)

    def _emit_event(
        self,
        *,
        now: float,
        kind: str,
        ip: str,
        reason: str,
        username: str | None = None,
        path: str | None = None,
        detail: str | None = None,
    ) -> None:
        safe_user = _safe_display_label(username) if username else None
        safe_path = _sanitize_event_path(path)
        safe_detail = (
            _redact_pat_substrings(
                "".join(ch for ch in detail if ord(ch) >= 32 and ord(ch) != 127)
            )[:160]
            if detail
            else None
        )
        self._audit_events.append(
            {
                "id": secrets.token_hex(8),
                "ts": round(self._wall_now(now), 3),
                "kind": kind,
                "ip": ip,
                "username": safe_user,
                "path": safe_path,
                "reason": reason,
                "detail": safe_detail,
            }
        )
        if kind in {"login_failed", "login_locked", "bearer_failed"}:
            self._prune_window(self._failure_timestamps, now, 86400.0)
            self._failure_timestamps.append(now)
        elif kind == "rate_limited":
            self._prune_window(self._rate_limit_timestamps, now, 86400.0)
            self._rate_limit_timestamps.append(now)
        elif kind == "scanner_blocked":
            self._prune_window(self._scanner_block_timestamps, now, 86400.0)
            self._scanner_block_timestamps.append(now)

    def _active_ban(self, client_ip: str, now: float) -> ShieldDecision | None:
        entry = self._ip_bans.get(client_ip)
        if entry is None:
            return None
        until, reason = entry
        if until <= now:
            self._ip_bans.pop(client_ip, None)
            self._ip_ban_wall_expiries.pop(client_ip, None)
            return None
        retry_after = max(1, int(until - now + 0.999))
        return ShieldDecision(
            allowed=False,
            status_code=429,
            error_code=reason,
            retry_after=retry_after,
        )

    def _strike_scanner(self, client_ip: str, now: float, *, kind: str, path: str) -> None:
        count = self._record_window_hit(
            self._scanner_strikes,
            client_ip,
            now,
            float(self.config.scanner_strike_window_seconds),
        )
        if count >= self.config.scanner_strike_threshold:
            self._evict_if_full(self._ip_bans)
            self._evict_if_full(self._ip_ban_wall_expiries)
            self._ip_bans[client_ip] = (
                now + self.config.scanner_ban_seconds,
                "security_ip_temporarily_blocked",
            )
            self._ip_ban_wall_expiries[client_ip] = round(
                self._wall_now(now) + self.config.scanner_ban_seconds, 3
            )
            self._emit_event(
                now=now,
                kind="ip_banned",
                ip=client_ip,
                path=path,
                reason="security_ip_temporarily_blocked",
                detail=f"kind={kind},strikes={count}",
            )
            log.warning(
                "security_scanner_ip_banned",
                client_ip=client_ip,
                kind=kind,
                strikes=count,
                ban_seconds=self.config.scanner_ban_seconds,
                path=path[:120],
            )

    def check_request_preflight(
        self, request: Request, client_ip: str, *, is_machine: bool = False
    ) -> ShieldDecision:
        if not self.config.enabled:
            return ShieldDecision(allowed=True)

        path = request.url.path or "/"
        lower_path = path.lower()
        ua = request.headers.get("user-agent", "").strip().lower()
        now = self._now()

        with self._lock:
            banned = self._active_ban(client_ip, now)
            if banned is not None:
                return banned

            if lower_path == "/robots.txt":
                return ShieldDecision(allowed=True)

            if any(frag in lower_path for frag in SCANNER_PATH_FRAGMENTS):
                log.warning(
                    "security_scanner_path_blocked",
                    client_ip=client_ip,
                    path=lower_path[:120],
                )
                self._emit_event(
                    now=now,
                    kind="scanner_blocked",
                    ip=client_ip,
                    path=lower_path,
                    reason="scanner_path_blocked",
                    detail="kind=path",
                )
                self._strike_scanner(client_ip, now, kind="path", path=lower_path)
                return ShieldDecision(allowed=False, status_code=404, error_code="not_found")

            if ua and any(marker in ua for marker in SCANNER_UA_MARKERS):
                log.warning(
                    "security_scanner_ua_blocked",
                    client_ip=client_ip,
                    path=lower_path[:120],
                    ua=ua[:80],
                )
                self._emit_event(
                    now=now,
                    kind="scanner_blocked",
                    ip=client_ip,
                    path=lower_path,
                    reason="scanner_ua_blocked",
                    detail="kind=ua",
                )
                self._strike_scanner(client_ip, now, kind="ua", path=lower_path)
                return ShieldDecision(allowed=False, status_code=403, error_code="access_denied")

            if not is_machine and ua and any(marker in ua for marker in CRAWLER_UA_MARKERS):
                log.info(
                    "security_crawler_ua_blocked",
                    client_ip=client_ip,
                    path=lower_path[:120],
                    ua=ua[:80],
                )
                self._emit_event(
                    now=now,
                    kind="scanner_blocked",
                    ip=client_ip,
                    path=lower_path,
                    reason="crawler_blocked",
                    detail="kind=crawler",
                )
                return ShieldDecision(allowed=False, status_code=403, error_code="crawler_blocked")

        return ShieldDecision(allowed=True)

    def check_login_allowed(self, client_ip: str, identifier: str) -> ShieldDecision:
        if not self.config.enabled:
            return ShieldDecision(allowed=True)
        now = self._now()
        acct_key = _identifier_fingerprint(identifier)
        with self._lock:
            banned = self._active_ban(client_ip, now)
            if banned is not None:
                return banned

            state = self._account_failures.get(acct_key)
            if state is not None and state.locked_until > now:
                retry_after = max(1, int(state.locked_until - now + 0.999))
                log.warning(
                    "security_login_locked_rejected",
                    client_ip=client_ip,
                    identifier_hash=acct_key,
                    retry_after=retry_after,
                )
                return ShieldDecision(
                    allowed=False,
                    status_code=429,
                    error_code="login_temporarily_locked",
                    retry_after=retry_after,
                )

            hits = self._login_ip_hits.get(client_ip)
            if hits is None:
                self._evict_if_full(self._login_ip_hits)
                hits = deque()
                self._login_ip_hits[client_ip] = hits
            self._prune_window(hits, now, 60.0)
            if len(hits) >= self.config.login_ip_limit_per_min:
                oldest = hits[0]
                retry_after = max(1, int(60.0 - (now - oldest) + 0.999))
                self._emit_event(
                    now=now,
                    kind="rate_limited",
                    ip=client_ip,
                    username=identifier,
                    path="/api/server/login",
                    reason="login_rate_limited",
                    detail=f"attempts={len(hits)}",
                )
                log.warning(
                    "security_login_ip_rate_limited",
                    client_ip=client_ip,
                    attempts=len(hits),
                    retry_after=retry_after,
                )
                return ShieldDecision(
                    allowed=False,
                    status_code=429,
                    error_code="login_rate_limited",
                    retry_after=retry_after,
                )
            hits.append(now)

        return ShieldDecision(allowed=True)

    def record_login_result(self, client_ip: str, identifier: str, *, success: bool) -> None:
        if not self.config.enabled:
            return
        now = self._now()
        acct_key = _identifier_fingerprint(identifier)
        display_label = _safe_display_label(identifier)
        with self._lock:
            if success:
                self._account_failures.pop(acct_key, None)
                self._fingerprint_labels.pop(acct_key, None)
                return
            state = self._account_failures.get(acct_key)
            if state is None:
                self._evict_if_full(self._account_failures)
                state = _AccountFailureState()
                self._account_failures[acct_key] = state
            elif now - state.last_attempt_at > self.config.login_account_hard_lock_seconds:
                state.consecutive_failures = 0
                state.locked_until = 0.0
                state.locked_until_wall = 0.0
            self._evict_if_full(self._fingerprint_labels)
            self._fingerprint_labels[acct_key] = display_label
            state.consecutive_failures += 1
            state.last_attempt_at = now
            if state.consecutive_failures >= self.config.login_account_hard_failures:
                state.locked_until = now + self.config.login_account_hard_lock_seconds
                state.locked_until_wall = round(
                    self._wall_now(now) + self.config.login_account_hard_lock_seconds, 3
                )
                self._emit_event(
                    now=now,
                    kind="login_locked",
                    ip=client_ip,
                    username=display_label,
                    path="/api/server/login",
                    reason="login_temporarily_locked",
                    detail=f"failures={state.consecutive_failures},lock_seconds={self.config.login_account_hard_lock_seconds}",
                )
                log.warning(
                    "security_login_account_locked",
                    client_ip=client_ip,
                    identifier_hash=acct_key,
                    failures=state.consecutive_failures,
                    lock_seconds=self.config.login_account_hard_lock_seconds,
                )
            elif state.consecutive_failures >= self.config.login_account_max_failures:
                state.locked_until = now + self.config.login_account_lock_seconds
                state.locked_until_wall = round(
                    self._wall_now(now) + self.config.login_account_lock_seconds, 3
                )
                self._emit_event(
                    now=now,
                    kind="login_locked",
                    ip=client_ip,
                    username=display_label,
                    path="/api/server/login",
                    reason="login_temporarily_locked",
                    detail=f"failures={state.consecutive_failures},lock_seconds={self.config.login_account_lock_seconds}",
                )
                log.warning(
                    "security_login_account_locked",
                    client_ip=client_ip,
                    identifier_hash=acct_key,
                    failures=state.consecutive_failures,
                    lock_seconds=self.config.login_account_lock_seconds,
                )
            else:
                self._emit_event(
                    now=now,
                    kind="login_failed",
                    ip=client_ip,
                    username=display_label,
                    path="/api/server/login",
                    reason="invalid_credentials",
                    detail=f"failures={state.consecutive_failures}",
                )

    def check_bearer_allowed(self, client_ip: str) -> ShieldDecision:
        if not self.config.enabled:
            return ShieldDecision(allowed=True)
        now = self._now()
        with self._lock:
            banned = self._active_ban(client_ip, now)
            if banned is not None:
                return banned
        return ShieldDecision(allowed=True)

    def record_bearer_failure(self, client_ip: str, *, path: str | None = None) -> None:
        if not self.config.enabled:
            return
        now = self._now()
        with self._lock:
            count = self._record_window_hit(self._bearer_ip_fails, client_ip, now, 60.0)
            self._emit_event(
                now=now,
                kind="bearer_failed",
                ip=client_ip,
                path=path,
                reason="invalid_mcp_token",
                detail=f"failures={count}",
            )
            if count >= self.config.bearer_fail_ip_limit_per_min:
                self._evict_if_full(self._ip_bans)
                self._evict_if_full(self._ip_ban_wall_expiries)
                self._ip_bans[client_ip] = (
                    now + self.config.bearer_fail_ban_seconds,
                    "bearer_rate_limited",
                )
                self._ip_ban_wall_expiries[client_ip] = round(
                    self._wall_now(now) + self.config.bearer_fail_ban_seconds, 3
                )
                self._emit_event(
                    now=now,
                    kind="ip_banned",
                    ip=client_ip,
                    path=path,
                    reason="bearer_rate_limited",
                    detail=f"failures={count},ban_seconds={self.config.bearer_fail_ban_seconds}",
                )
                log.warning(
                    "security_bearer_ip_banned",
                    client_ip=client_ip,
                    failures=count,
                    ban_seconds=self.config.bearer_fail_ban_seconds,
                )

    @staticmethod
    def _bridge_bucket_key(request: Request, user_id: str) -> str:
        raw_cid = (
            request.headers.get("x-rwb-bridge-client-id")
            or request.query_params.get("client_id")
            or ""
        ).strip()
        if raw_cid and re.fullmatch(r"[A-Za-z0-9._-]{1,48}", raw_cid):
            return f"bridge:{user_id}:{raw_cid}"
        return f"bridge:{user_id}"

    def check_rate_limit(
        self,
        request: Request,
        client_ip: str,
        user_id: str | None,
        *,
        username: str | None = None,
    ) -> ShieldDecision:
        if not self.config.enabled:
            return ShieldDecision(allowed=True)

        path = request.url.path or "/"
        if path in {"/api/server/health", "/robots.txt"}:
            return ShieldDecision(allowed=True)

        now = self._now()
        is_static = any(path.startswith(prefix) for prefix in STATIC_ASSET_PREFIXES)
        is_bridge = path.startswith("/api/server/data-bridge/")
        is_data = any(path.startswith(prefix) for prefix in DATA_INTENSIVE_PREFIXES)

        with self._lock:
            banned = self._active_ban(client_ip, now)
            if banned is not None:
                return banned

            if is_static:
                key = f"static:{user_id or client_ip}"
                ok, retry = self._consume_bucket(
                    key, self.config.static_limit_per_min, self.config.static_burst, now
                )
            elif is_bridge and user_id is not None:
                key = self._bridge_bucket_key(request, user_id)
                ok, retry = self._consume_bucket(
                    key, self.config.bridge_limit_per_min, self.config.bridge_burst, now
                )
                if ok and key != f"bridge:{user_id}":
                    ok_user, retry_user = self._consume_bucket(
                        f"bridge_user:{user_id}",
                        self.config.bridge_limit_per_min * 4,
                        self.config.bridge_burst * 4,
                        now,
                    )
                    if not ok_user:
                        ok, retry = False, retry_user
            elif user_id is None:
                key = f"anon:{client_ip}"
                ok, retry = self._consume_bucket(
                    key, self.config.anon_ip_limit_per_min, self.config.anon_ip_burst, now
                )
            elif is_data:
                key = f"data:{user_id}"
                ok, retry = self._consume_bucket(
                    key, self.config.user_data_limit_per_min, self.config.user_data_burst, now
                )
                audit_count = self._record_window_hit(
                    self._data_audit_hits,
                    user_id,
                    now,
                    float(self.config.high_volume_data_window_seconds),
                )
                last_logged = self._data_audit_last_logged.get(user_id, 0.0)
                if (
                    audit_count >= self.config.high_volume_data_audit_threshold
                    and now - last_logged >= self.config.high_volume_data_window_seconds
                ):
                    self._evict_if_full(self._data_audit_last_logged)
                    self._data_audit_last_logged[user_id] = now
                    log.warning(
                        "security_high_volume_data_access",
                        user_id=user_id,
                        client_ip=client_ip,
                        count=audit_count,
                        window_seconds=self.config.high_volume_data_window_seconds,
                        path=path[:120],
                    )
            else:
                key = f"api:{user_id}"
                ok, retry = self._consume_bucket(
                    key, self.config.user_api_limit_per_min, self.config.user_api_burst, now
                )

            if not ok:
                bucket_name = key.split(":", 1)[0]
                self._emit_event(
                    now=now,
                    kind="rate_limited",
                    ip=client_ip,
                    username=username,
                    path=path,
                    reason="rate_limited",
                    detail=f"bucket={bucket_name},retry_after={retry}",
                )
                log.warning(
                    "security_rate_limited",
                    bucket=bucket_name,
                    user_id=user_id,
                    client_ip=client_ip,
                    path=path[:120],
                    retry_after=retry,
                )
                return ShieldDecision(
                    allowed=False,
                    status_code=429,
                    error_code="rate_limited",
                    retry_after=retry,
                )

        return ShieldDecision(allowed=True)

    def check_tiered_rate_limit(
        self,
        client_ip: str,
        user_id: str | None,
        tier: RateLimitTier = "default",
        *,
        path: str | None = None,
        username: str | None = None,
        limit: int | None = None,
        window_seconds: float | None = None,
    ) -> ShieldDecision:
        """Enforce a per-(ip, user, tier) sliding-window limit with audit emission."""
        if not self.config.enabled:
            return ShieldDecision(allowed=True)
        now = self._now()
        with self._lock:
            banned = self._active_ban(client_ip, now)
            if banned is not None:
                return banned
        decision = self._tiered_limiter.check(
            client_ip,
            user_id,
            tier,
            limit=limit,
            window_seconds=window_seconds,
        )
        if not decision.allowed:
            with self._lock:
                self._emit_event(
                    now=now,
                    kind="rate_limited",
                    ip=client_ip,
                    username=username,
                    path=path,
                    reason="rate_limited",
                    detail=f"tier={tier},retry_after={decision.retry_after}",
                )
            log.warning(
                "security_tiered_rate_limited",
                tier=tier,
                user_id=user_id,
                client_ip=client_ip,
                path=(path or "")[:120],
                retry_after=decision.retry_after,
            )
        return decision

    def record_user_call(self, username: str, channel: Literal["harness", "datahub"]) -> None:
        if channel not in ("harness", "datahub"):
            raise ValueError(f"unsupported channel: {channel}")
        if not isinstance(username, str) or not username.strip():
            return
        clean_user = _safe_display_label(username)
        now = self._now()
        h_inc = 1 if channel == "harness" else 0
        d_inc = 1 if channel == "datahub" else 0
        with self._lock:
            dq = self._user_calls.get(clean_user)
            if dq is None:
                self._evict_if_full(self._user_calls)
                dq = deque(maxlen=86400)
                self._user_calls[clean_user] = dq
            cutoff = now - 86400.0
            while dq and dq[0][0] <= cutoff:
                dq.popleft()
            if dq and (dq[-1][0] == now or (len(dq) >= 1000 and (now - dq[-1][0]) < 1.0)):
                dq[-1][1] += h_inc
                dq[-1][2] += d_inc
            else:
                dq.append([now, h_inc, d_inc])

    def unban_ip(self, ip: str) -> bool:
        if not isinstance(ip, str):
            return False
        norm_ip = _valid_ip_text(ip) or ip.strip()
        if not norm_ip:
            return False
        now = self._now()
        with self._lock:
            was_banned = self._ip_bans.pop(norm_ip, None) is not None
            self._ip_ban_wall_expiries.pop(norm_ip, None)
            had_strikes = self._scanner_strikes.pop(norm_ip, None) is not None
            had_bearer = self._bearer_ip_fails.pop(norm_ip, None) is not None
            had_login = self._login_ip_hits.pop(norm_ip, None) is not None
            changed = was_banned or had_strikes or had_bearer or had_login
            if changed:
                self._emit_event(
                    now=now,
                    kind="ip_unbanned",
                    ip=norm_ip,
                    path="/api/server/security/unban-ip",
                    reason="admin_unban",
                )
                log.info("security_ip_unbanned", client_ip=norm_ip)
            return changed

    def unlock_account(self, username: str) -> bool:
        if not isinstance(username, str) or not username.strip():
            return False
        acct_key = _identifier_fingerprint(username)
        now = self._now()
        with self._lock:
            state = self._account_failures.pop(acct_key, None)
            label = self._fingerprint_labels.pop(acct_key, None)
            if state is not None:
                self._emit_event(
                    now=now,
                    kind="account_unlocked",
                    ip="admin",
                    username=label or _safe_display_label(username),
                    path="/api/server/security/unlock-account",
                    reason="admin_unlock",
                )
                log.info("security_account_unlocked", identifier_hash=acct_key)
                return True
            return False

    def snapshot(self, limit: int = 100) -> dict[str, Any]:
        bounded_limit = max(1, min(int(limit), 500))
        now = self._now()
        with self._lock:
            # Prune expired IP bans and build active_bans list.
            active_bans: list[dict[str, Any]] = []
            for ip, (until, reason) in list(self._ip_bans.items()):
                if until <= now:
                    self._ip_bans.pop(ip, None)
                    self._ip_ban_wall_expiries.pop(ip, None)
                    continue
                remaining = max(1, int(until - now + 0.999))
                expires_at = self._ip_ban_wall_expiries.get(ip)
                if expires_at is None:
                    expires_at = round(self._wall_now(until), 3)
                active_bans.append(
                    {
                        "ip": ip,
                        "reason": reason,
                        "remaining_seconds": remaining,
                        "expires_at": expires_at,
                    }
                )
            active_bans.sort(key=lambda item: (-item["remaining_seconds"], item["ip"]))

            # Build locked_accounts list from unexpired locks.
            locked_accounts: list[dict[str, Any]] = []
            for acct_key, state in list(self._account_failures.items()):
                if state.locked_until > now:
                    remaining = max(1, int(state.locked_until - now + 0.999))
                    expires_at = state.locked_until_wall or round(
                        self._wall_now(state.locked_until), 3
                    )
                    locked_accounts.append(
                        {
                            "username": self._fingerprint_labels.get(acct_key, acct_key),
                            "failures": state.consecutive_failures,
                            "remaining_seconds": remaining,
                            "expires_at": expires_at,
                        }
                    )
                elif now - state.last_attempt_at > self.config.login_account_hard_lock_seconds:
                    self._account_failures.pop(acct_key, None)
                    self._fingerprint_labels.pop(acct_key, None)
            locked_accounts.sort(key=lambda item: (-item["remaining_seconds"], item["username"]))

            # Prune 24h metric windows.
            self._prune_window(self._failure_timestamps, now, 86400.0)
            self._prune_window(self._rate_limit_timestamps, now, 86400.0)
            self._prune_window(self._scanner_block_timestamps, now, 86400.0)

            # Prune & aggregate 24h user calls.
            cutoff = now - 86400.0
            ranking: list[dict[str, Any]] = []
            for uname, dq in list(self._user_calls.items()):
                while dq and dq[0][0] <= cutoff:
                    dq.popleft()
                if not dq:
                    self._user_calls.pop(uname, None)
                    continue
                harness_calls = sum(int(entry[1]) for entry in dq)
                datahub_calls = sum(int(entry[2]) for entry in dq)
                total = harness_calls + datahub_calls
                if total > 0:
                    ranking.append(
                        {
                            "username": uname,
                            "harness_calls": harness_calls,
                            "datahub_calls": datahub_calls,
                            "total": total,
                        }
                    )
            ranking.sort(
                key=lambda item: (-item["total"], -item["harness_calls"], item["username"])
            )

            events = [dict(evt) for evt in reversed(self._audit_events)][:bounded_limit]
            return {
                "summary": {
                    "active_bans_count": len(active_bans),
                    "locked_accounts_count": len(locked_accounts),
                    "recent_failures_24h": len(self._failure_timestamps),
                    "rate_limits_24h": len(self._rate_limit_timestamps),
                    "scanner_blocks_24h": len(self._scanner_block_timestamps),
                },
                "active_bans": active_bans,
                "locked_accounts": locked_accounts,
                "user_call_ranking_24h": ranking[:50],
                "events": events,
            }
