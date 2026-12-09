"""Health-weighted LRU multi-account pool with warm cookie reuse and smart cooldown failover."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import threading
import time
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    import fcntl
except ImportError:  # pragma: no cover - Windows fallback
    fcntl = None  # type: ignore[assignment]

from .anti_scrape import AntiScrapeConfig, HumanSchedulePolicy
from .client import ZhiQiuClient
from .exceptions import (
    ZhiQiuAuthError,
    ZhiQiuCaptchaError,
    ZhiQiuError,
    ZhiQiuNetworkError,
    ZhiQiuPdfError,
    ZhiQiuQuietHoursError,
    ZhiQiuRateLimitError,
    ZhiQiuSchemaError,
    ZhiQiuSessionExpiredError,
)

logger = logging.getLogger(__name__)

DEFAULT_SESSION_TTL_SECONDS = 3600.0 * 4  # 4h warm cookie reuse before proactive re-login
DEFAULT_SHORT_COOLDOWN_SECONDS = 180.0  # 3m for transient session/network issues
DEFAULT_RATE_LIMIT_BASE_SECONDS = 120.0  # 2m -> 4m -> 8m -> ... up to 30m
DEFAULT_RATE_LIMIT_MAX_SECONDS = 1800.0
DEFAULT_QUARANTINE_SECONDS = 3600.0  # 60m quarantine for CAPTCHA or auth failure
DEFAULT_MIN_ACCOUNT_INTERVAL = 1.0
DEFAULT_CIRCUIT_WINDOW_SECONDS = 300.0  # 5m sliding window for cascade risk detection
DEFAULT_CIRCUIT_COOLDOWN_SECONDS = 180.0  # 3m global protective cool-off on cascade risk


def credential_digest(username: str, password: str) -> str:
    """Short non-reversible fingerprint used only to invalidate stale sessions on password change."""
    return hashlib.sha256(f"{username}\x00{password}".encode()).hexdigest()[:16]


def default_client_factory(
    username: str,
    password: str,
    *,
    account_id: str = "",
    profile_index: int | None = None,
) -> ZhiQiuClient:
    """Create an isolated, browser-consistent ZhiQiuClient with respectful per-account quotas."""
    anti_scrape = AntiScrapeConfig(
        base_delay=0.75,
        jitter_range=0.35,
        min_delay=0.35,
        max_delay=1.8,
        backoff_base=2.0,
        backoff_max=60.0,
        enable_rate_limit=True,
        max_requests_per_minute=18,
        max_requests_per_hour=240,
        max_requests_per_day=1200,
    )
    seed = account_id or hashlib.sha256(username.encode()).hexdigest()[:12]
    return ZhiQiuClient(
        username,
        password,
        anti_scrape_config=anti_scrape,
        debug_dump_failed_login=False,
        raise_on_error=True,
        profile_seed=seed,
        profile_index=profile_index,
    )


@dataclass
class _PoolEntry:
    account_id: str
    digest: str
    profile_index: int = 0
    client: Any = None
    logged_in_at: float = 0.0
    session_ttl_jitter: float = 1.0
    last_used_at: float = 0.0
    cooldown_until: float = 0.0
    failure_streak: int = 0
    total_success: int = 0
    total_failure: int = 0
    last_error_code: str | None = None
    in_flight: int = 0
    op_lock: threading.RLock = field(default_factory=threading.RLock)


class ZhiQiuAccountPool:
    """Thread-safe health-weighted LRU multi-account pool.

    Design principles:
    - Even wear across all configured accounts (least-recently-used + lowest hourly load).
    - Warm session & cookie reuse (minimizes login.htm RSA handshakes).
    - Strict per-account failure isolation:
      * SessionExpired -> 1 clean re-login; if still failing, short cooldown + failover.
      * RateLimit -> exponential jittered cooldown + immediate failover to idle account.
      * Captcha / AuthError -> 60m quarantine (never bypasses CAPTCHA!) + failover.
      * Non-retryable payload errors (invalid_pdf / response_size_limit) -> propagate directly
        without penalizing healthy accounts.
    - Optional 0600 local cookie + non-secret telemetry persistence (NEVER stores passwords).
    """

    def __init__(
        self,
        *,
        client_factory: Callable[..., Any] = default_client_factory,
        session_ttl_seconds: float = DEFAULT_SESSION_TTL_SECONDS,
        short_cooldown_seconds: float = DEFAULT_SHORT_COOLDOWN_SECONDS,
        rate_limit_base_seconds: float = DEFAULT_RATE_LIMIT_BASE_SECONDS,
        rate_limit_max_seconds: float = DEFAULT_RATE_LIMIT_MAX_SECONDS,
        quarantine_seconds: float = DEFAULT_QUARANTINE_SECONDS,
        min_account_interval: float = DEFAULT_MIN_ACCOUNT_INTERVAL,
        circuit_window_seconds: float = DEFAULT_CIRCUIT_WINDOW_SECONDS,
        circuit_cooldown_seconds: float = DEFAULT_CIRCUIT_COOLDOWN_SECONDS,
        schedule_policy: HumanSchedulePolicy | None = None,
        state_path: Path | None = None,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
        now_fn: Callable[[], datetime] | None = None,
    ) -> None:
        self._client_factory = client_factory
        self._session_ttl = session_ttl_seconds
        self._short_cooldown = short_cooldown_seconds
        self._rate_limit_base = rate_limit_base_seconds
        self._rate_limit_max = rate_limit_max_seconds
        self._quarantine = quarantine_seconds
        self._min_account_interval = min_account_interval
        self._circuit_window = circuit_window_seconds
        self._circuit_cooldown = circuit_cooldown_seconds
        self._schedule = schedule_policy or HumanSchedulePolicy()
        self._state_path = Path(state_path) if state_path is not None else None
        self._clock = clock
        self._wall_clock = wall_clock
        self._now_fn = now_fn
        self._lock = threading.Lock()
        self._entries: dict[str, _PoolEntry] = {}
        self._persisted_cookies: dict[str, dict[str, Any]] = {}
        self._persisted_stats: dict[str, dict[str, Any]] = {}
        self._risk_events: list[tuple[float, str]] = []  # (mono_ts, account_id)
        self._circuit_open_until: float = 0.0
        self._load_persisted_state()

    def schedule_status(
        self,
        *,
        seed_key: str | None = None,
        allow_outside_hours: bool = False,
    ) -> dict[str, Any]:
        current_dt = self._now_fn() if self._now_fn is not None else None
        return self._schedule.evaluate(
            current_dt,
            seed_key=seed_key,
            allow_outside_hours=allow_outside_hours,
        )

    @contextmanager
    def _state_file_lock(self):
        if self._state_path is None or fcntl is None:
            yield
            return
        lock_path = self._state_path.with_suffix(".lock")
        lock_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            with open(lock_path, "a+", encoding="utf-8") as fd:
                os.chmod(lock_path, 0o600)
                fcntl.flock(fd.fileno(), fcntl.LOCK_EX)
                try:
                    yield
                finally:
                    try:
                        fcntl.flock(fd.fileno(), fcntl.LOCK_UN)
                    except OSError:
                        pass
        except OSError:
            yield

    @staticmethod
    def _close_client(client: Any) -> None:
        if client is not None and hasattr(client, "close"):
            try:
                client.close()
            except Exception as exc:  # noqa: BLE001 - best effort close
                logger.debug("关闭知丘客户端会话失败: %s", type(exc).__name__)

    def reset(self) -> None:
        with self._lock:
            for entry in self._entries.values():
                self._close_client(entry.client)
            self._entries.clear()
            self._persisted_cookies.clear()
            self._persisted_stats.clear()
            self._risk_events.clear()
            self._circuit_open_until = 0.0

    def _load_persisted_state(self) -> None:
        if self._state_path is None or not self._state_path.exists():
            return
        try:
            with self._state_file_lock():
                if self._state_path.is_symlink() or self._state_path.stat().st_size > 512 * 1024:
                    return
                data = json.loads(self._state_path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                return
            saved_cookies = data.get("cookies")
            if isinstance(saved_cookies, dict):
                self._persisted_cookies = saved_cookies
            saved_stats = data.get("stats")
            if isinstance(saved_stats, dict):
                self._persisted_stats = saved_stats
            cb_wall = data.get("circuit_open_until_wall")
            if isinstance(cb_wall, (int, float)):
                rem = float(cb_wall) - self._wall_clock()
                if rem > 0.0:
                    self._circuit_open_until = self._clock() + rem
        except (OSError, ValueError):
            pass

    def _save_persisted_state(self) -> None:
        if self._state_path is None:
            return
        now_wall = self._wall_clock()
        now_mono = self._clock()
        with self._lock:
            cookies_snapshot: dict[str, Any] = dict(self._persisted_cookies)
            stats_snapshot: dict[str, Any] = dict(self._persisted_stats)
            for aid, entry in self._entries.items():
                cooldown_rem = max(0.0, entry.cooldown_until - now_mono)
                quota_ts: list[float] = []
                if entry.client is not None and hasattr(entry.client, "anti_scrape"):
                    if hasattr(entry.client.anti_scrape, "export_quota_timestamps"):
                        quota_ts = entry.client.anti_scrape.export_quota_timestamps()
                elif isinstance(stats_snapshot.get(aid), dict):
                    prev_ts = stats_snapshot[aid].get("request_timestamps")
                    if isinstance(prev_ts, list):
                        quota_ts = [
                            float(x)
                            for x in prev_ts
                            if isinstance(x, (int, float)) and 0.0 <= now_wall - float(x) < 86400.0
                        ]
                stats_snapshot[aid] = {
                    "digest": entry.digest,
                    "total_success": entry.total_success,
                    "total_failure": entry.total_failure,
                    "failure_streak": entry.failure_streak,
                    "last_error_code": entry.last_error_code,
                    "cooldown_remaining_s": round(cooldown_rem, 1),
                    "cooldown_until_wall": (
                        round(now_wall + cooldown_rem, 3) if cooldown_rem > 0 else 0.0
                    ),
                    "request_timestamps": quota_ts[-1500:],
                }
                if (
                    entry.client is not None
                    and getattr(entry.client, "_logged_in", False)
                    and hasattr(entry.client, "export_cookies")
                ):
                    exported = entry.client.export_cookies()
                    if exported.get("REPORT_SESSION_COOKIE"):
                        cookies_snapshot[aid] = {
                            "digest": entry.digest,
                            "saved_at": now_wall,
                            "cookies": exported,
                        }
            self._persisted_cookies = cookies_snapshot
            self._persisted_stats = stats_snapshot
            cb_rem = max(0.0, self._circuit_open_until - now_mono)
            payload = {
                "schema_version": 2,
                "updated_at": now_wall,
                "circuit_open_until_wall": round(now_wall + cb_rem, 3) if cb_rem > 0 else 0.0,
                "stats": stats_snapshot,
                "cookies": cookies_snapshot,
            }
        try:
            self._state_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            with self._state_file_lock():
                # Merge newer disk cookies/cooldowns from peer processes without clobbering
                if self._state_path.exists() and not self._state_path.is_symlink():
                    try:
                        disk = json.loads(self._state_path.read_text(encoding="utf-8"))
                        if isinstance(disk, dict):
                            disk_cookies = disk.get("cookies")
                            if isinstance(disk_cookies, dict):
                                for daid, drec in disk_cookies.items():
                                    if daid not in payload["cookies"] and isinstance(drec, dict):
                                        payload["cookies"][daid] = drec
                            disk_stats = disk.get("stats")
                            if isinstance(disk_stats, dict):
                                for daid, dstat in disk_stats.items():
                                    if not isinstance(dstat, dict):
                                        continue
                                    local_stat = payload["stats"].get(daid)
                                    if local_stat is None:
                                        payload["stats"][daid] = dstat
                                    elif float(dstat.get("cooldown_until_wall", 0.0)) > float(
                                        local_stat.get("cooldown_until_wall", 0.0)
                                    ):
                                        local_stat["cooldown_until_wall"] = dstat[
                                            "cooldown_until_wall"
                                        ]
                    except (OSError, ValueError):
                        pass
                tmp = self._state_path.with_suffix(".tmp")
                tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                os.chmod(tmp, 0o600)
                os.replace(tmp, self._state_path)
        except OSError:
            pass

    def _restore_entry_telemetry_locked(self, entry: _PoolEntry) -> None:
        saved = self._persisted_stats.get(entry.account_id)
        if not isinstance(saved, dict) or saved.get("digest") != entry.digest:
            return
        entry.total_success = int(saved.get("total_success") or 0)
        entry.total_failure = int(saved.get("total_failure") or 0)
        entry.failure_streak = int(saved.get("failure_streak") or 0)
        err_code = saved.get("last_error_code")
        entry.last_error_code = str(err_code) if err_code else None
        cd_wall = saved.get("cooldown_until_wall")
        if isinstance(cd_wall, (int, float)):
            rem = float(cd_wall) - self._wall_clock()
            if rem > 0.0:
                entry.cooldown_until = self._clock() + rem

    def _sync_accounts_locked(self, accounts: list[dict[str, str]]) -> None:
        valid_ids = {item["id"] for item in accounts}
        for stale_id in [aid for aid in self._entries if aid not in valid_ids]:
            stale = self._entries.pop(stale_id, None)
            if stale:
                self._close_client(stale.client)
        for idx, item in enumerate(accounts):
            aid = item["id"]
            digest = credential_digest(item["username"], item["password"])
            existing = self._entries.get(aid)
            if existing is None:
                entry = _PoolEntry(
                    account_id=aid,
                    digest=digest,
                    profile_index=idx,
                    session_ttl_jitter=random.uniform(0.85, 1.15),
                )
                self._restore_entry_telemetry_locked(entry)
                self._entries[aid] = entry
            elif existing.digest != digest:
                self._close_client(existing.client)
                entry = _PoolEntry(
                    account_id=aid,
                    digest=digest,
                    profile_index=idx,
                    session_ttl_jitter=random.uniform(0.85, 1.15),
                )
                self._entries[aid] = entry
            else:
                existing.profile_index = idx

    def _account_load_score(self, entry: _PoolEntry, now: float) -> tuple[Any, ...]:
        """Lower tuple = higher priority. Balances even wear, staggered shifts, and reading pauses."""
        in_cooldown = 1 if entry.cooldown_until > now else 0
        quota_wait = 0.0
        reading_pause = 0.0
        hour_count = 0
        minute_count = 0
        if entry.client is not None and hasattr(entry.client, "anti_scrape"):
            quota_wait = float(entry.client.anti_scrape.quota_wait_seconds())
            if hasattr(entry.client.anti_scrape, "reading_pause_remaining"):
                reading_pause = float(entry.client.anti_scrape.reading_pause_remaining())
            stats = entry.client.anti_scrape.get_current_stats()
            hour_count = int(stats.get("hour_requests", 0))
            minute_count = int(stats.get("minute_requests", 0))
        quota_blocked = 1 if quota_wait > 0.0 else 0
        in_reading_pause = 1 if reading_pause > 0.0 else 0
        shift_info = self.schedule_status(seed_key=entry.account_id, allow_outside_hours=True)
        personal_shift_off = 0 if shift_info.get("personal_shift_active") else 1
        recently_used = (
            1
            if entry.last_used_at > 0.0 and (now - entry.last_used_at) < self._min_account_interval
            else 0
        )
        return (
            in_cooldown,
            quota_blocked,
            entry.in_flight,
            personal_shift_off,
            in_reading_pause,
            recently_used,
            entry.failure_streak,
            minute_count,
            hour_count,
            entry.last_used_at,  # LRU: oldest used goes first!
            entry.cooldown_until,
        )

    def _ordered_candidates(self, accounts: list[dict[str, str]]) -> list[dict[str, str]]:
        now = self._clock()
        with self._lock:
            self._sync_accounts_locked(accounts)
            scored = [
                (self._account_load_score(self._entries[item["id"]], now), item)
                for item in accounts
            ]
        scored.sort(key=lambda pair: pair[0])
        return [item for _, item in scored]

    def _build_client(self, item: dict[str, str], *, profile_index: int = 0) -> Any:
        try:
            client = self._client_factory(
                item["username"],
                item["password"],
                account_id=item["id"],
                profile_index=profile_index,
            )
        except TypeError:
            try:
                client = self._client_factory(
                    item["username"], item["password"], account_id=item["id"]
                )
            except TypeError:
                # Support 2-arg custom test factories cleanly
                client = self._client_factory(item["username"], item["password"])
        # Restore persisted rolling 24h request timestamps so restart doesn't reset safety quotas
        saved_stat = self._persisted_stats.get(item["id"])
        if (
            isinstance(saved_stat, dict)
            and isinstance(saved_stat.get("request_timestamps"), list)
            and hasattr(client, "anti_scrape")
            and hasattr(client.anti_scrape, "import_quota_timestamps")
        ):
            client.anti_scrape.import_quota_timestamps(saved_stat["request_timestamps"])
        return client

    def _get_or_login(self, item: dict[str, str], *, force_relogin: bool = False) -> Any:
        now = self._clock()
        now_wall = self._wall_clock()
        aid = item["id"]
        digest = credential_digest(item["username"], item["password"])

        with self._lock:
            entry = self._entries.get(aid)
            effective_ttl = (
                self._session_ttl * entry.session_ttl_jitter
                if entry is not None
                else self._session_ttl
            )
            profile_index = entry.profile_index if entry is not None else 0
            if (
                not force_relogin
                and entry is not None
                and entry.digest == digest
                and entry.client is not None
                and getattr(entry.client, "_logged_in", False)
                and (now - entry.logged_in_at) < effective_ttl
            ):
                return entry.client
            saved_cookie_rec = None if force_relogin else self._persisted_cookies.get(aid)

        client = self._build_client(item, profile_index=profile_index)

        # Try restoring warm persisted cookie before doing a fresh RSA login
        if (
            isinstance(saved_cookie_rec, dict)
            and saved_cookie_rec.get("digest") == digest
            and (now_wall - float(saved_cookie_rec.get("saved_at", 0.0))) < self._session_ttl
            and hasattr(client, "load_cookies")
            and client.load_cookies(saved_cookie_rec.get("cookies") or {})
        ):
            with self._lock:
                entry = self._entries.setdefault(
                    aid, _PoolEntry(account_id=aid, digest=digest, profile_index=profile_index)
                )
                entry.client = client
                entry.logged_in_at = now
                entry.digest = digest
            return client

        ok = bool(client.login())
        if not ok:
            last_err = getattr(client, "last_error", None)
            if isinstance(last_err, ZhiQiuError):
                raise last_err
            raise ZhiQiuAuthError()

        with self._lock:
            entry = self._entries.setdefault(
                aid, _PoolEntry(account_id=aid, digest=digest, profile_index=profile_index)
            )
            entry.client = client
            entry.logged_in_at = self._clock()
            entry.digest = digest
            entry.cooldown_until = 0.0
        self._save_persisted_state()
        return client

    def _record_success(self, account_id: str) -> None:
        now = self._clock()
        with self._lock:
            entry = self._entries.get(account_id)
            if entry is not None:
                entry.last_used_at = now
                entry.failure_streak = 0
                entry.cooldown_until = 0.0
                entry.last_error_code = None
                entry.total_success += 1
        self._save_persisted_state()

    def _record_failure(
        self, account_id: str, error: ZhiQiuError, *, drop_client: bool = True
    ) -> None:
        now = self._clock()
        with self._lock:
            entry = self._entries.get(account_id)
            if entry is None:
                return
            entry.last_used_at = now
            entry.total_failure += 1
            entry.failure_streak += 1
            entry.last_error_code = error.code
            if drop_client:
                self._close_client(entry.client)
                entry.client = None
                entry.logged_in_at = 0.0
                self._persisted_cookies.pop(account_id, None)

            if isinstance(error, (ZhiQiuCaptchaError, ZhiQiuAuthError)):
                cooldown = self._quarantine
            elif isinstance(error, ZhiQiuRateLimitError):
                exp = min(
                    self._rate_limit_base * (2 ** max(0, entry.failure_streak - 1)),
                    self._rate_limit_max,
                )
                if error.retry_after_seconds:
                    exp = max(exp, error.retry_after_seconds)
                cooldown = exp * random.uniform(0.85, 1.15)
            else:
                cooldown = min(
                    self._short_cooldown * entry.failure_streak, self._rate_limit_max
                ) * random.uniform(0.85, 1.15)
            entry.cooldown_until = now + cooldown

            # Pool-wide cascade circuit breaker: if >=50% (and >=2) accounts hit rate-limit or CAPTCHA
            # within the sliding risk window, open a protective global cool-off to prevent cascade bans.
            if isinstance(error, (ZhiQiuRateLimitError, ZhiQiuCaptchaError)):
                self._risk_events = [
                    (ts, a) for ts, a in self._risk_events if now - ts <= self._circuit_window
                ]
                self._risk_events.append((now, account_id))
                affected = {a for _, a in self._risk_events}
                total_pool = max(1, len(self._entries))
                threshold = min(total_pool, max(3, (total_pool + 1) // 2))
                if len(affected) >= threshold:
                    self._circuit_open_until = max(
                        self._circuit_open_until, now + self._circuit_cooldown
                    )
                    logger.error(
                        "知丘账号池触发级联风控熔断：%.0fs 内 %d/%d 个账号受限，暂停调度 %.0fs",
                        self._circuit_window,
                        len(affected),
                        total_pool,
                        self._circuit_cooldown,
                    )

        logger.warning(
            "知丘账号 %s 进入冷却 %.0fs (code=%s streak=%d)",
            account_id,
            cooldown,
            error.code,
            entry.failure_streak,
        )
        self._save_persisted_state()

    def execute(
        self,
        accounts: list[dict[str, str]],
        operation: Callable[[Any], Any],
        *,
        allow_outside_hours: bool = False,
    ) -> tuple[Any, str]:
        """Execute operation using the healthiest idle account with human-schedule & failover guards."""
        if not accounts:
            raise ZhiQiuError("未配置知丘账号", code="credential_missing")

        # Enforce daytime working-hours policy BEFORE touching any account or attempting login
        current_dt = self._now_fn() if self._now_fn is not None else None
        self._schedule.assert_active(current_dt, allow_outside_hours=allow_outside_hours)

        now = self._clock()
        with self._lock:
            if self._circuit_open_until > now:
                remaining = round(self._circuit_open_until - now, 1)
                raise ZhiQiuRateLimitError(
                    f"知丘账号池处于级联风控保护熔断期，请 {remaining}s 后重试",
                    retry_after_seconds=remaining,
                )

        candidates = self._ordered_candidates(accounts)
        last_error: ZhiQiuError | None = None
        auth_failures = 0

        for item in candidates:
            aid = item["id"]
            with self._lock:
                entry = self._entries[aid]
                entry.in_flight += 1
                op_lock = entry.op_lock
            try:
                # Serialize operations on the exact same account Session to prevent cookie races
                with op_lock:
                    client = self._get_or_login(item, force_relogin=False)
                    try:
                        output = operation(client)
                        if output is None:
                            raise ZhiQiuSessionExpiredError("接口返回空结果，尝试重新登录")
                    except ZhiQiuSessionExpiredError:
                        # One clean re-login on session expiry / ejection before failing over
                        client = self._get_or_login(item, force_relogin=True)
                        output = operation(client)
                        if output is None:
                            raise ZhiQiuSessionExpiredError("重新登录后仍返回空结果")

                self._record_success(aid)
                return output, aid
            except ZhiQiuQuietHoursError:
                # Quiet-hours block is policy-level, never penalize healthy accounts
                raise
            except (ZhiQiuPdfError, ZhiQiuSchemaError) as exc:
                # Document-level or payload-level error, not an account ban — propagate immediately
                if exc.code in {"invalid_pdf", "response_size_limit"}:
                    raise
                last_error = exc
                self._record_failure(aid, exc, drop_client=False)
            except ZhiQiuAuthError as exc:
                auth_failures += 1
                last_error = exc
                self._record_failure(aid, exc, drop_client=True)
            except ZhiQiuError as exc:
                last_error = exc
                self._record_failure(aid, exc, drop_client=True)
                # Abort failover immediately if cascade circuit breaker just opened
                with self._lock:
                    if self._circuit_open_until > self._clock():
                        raise ZhiQiuRateLimitError(
                            "知丘账号池触发级联风控熔断，已停止切换其余健康账号",
                            retry_after_seconds=round(
                                max(1.0, self._circuit_open_until - self._clock()), 1
                            ),
                        ) from exc
            except Exception as exc:  # noqa: BLE001 - isolate unexpected vendor exceptions
                wrapped = ZhiQiuNetworkError(f"执行异常: {type(exc).__name__}")
                last_error = wrapped
                self._record_failure(aid, wrapped, drop_client=True)
            finally:
                with self._lock:
                    if aid in self._entries:
                        self._entries[aid].in_flight = max(0, self._entries[aid].in_flight - 1)

        if auth_failures == len(candidates):
            raise ZhiQiuAuthError("所有已配置知丘账号均认证失败")
        raise last_error or ZhiQiuNetworkError("所有知丘账号当前均不可用")

    def health_summary(self, accounts: list[dict[str, str]] | None = None) -> dict[str, Any]:
        """Return aggregated pool health & circuit-breaker telemetry (no secrets)."""
        rows = self.stats(accounts)
        now = self._clock()
        with self._lock:
            cb_remaining = round(max(0.0, self._circuit_open_until - now), 1)
        counts = {"warm": 0, "idle": 0, "cooling": 0, "quarantined": 0}
        for row in rows:
            st = str(row.get("state") or "idle")
            if st in counts:
                counts[st] += 1
        sched = self.schedule_status()
        return {
            "accounts_total": len(rows),
            "ready_accounts": counts["warm"] + counts["idle"],
            "warm_accounts": counts["warm"],
            "idle_accounts": counts["idle"],
            "cooling_accounts": counts["cooling"],
            "quarantined_accounts": counts["quarantined"],
            "circuit_open": cb_remaining > 0.0,
            "circuit_remaining_s": cb_remaining,
            "quiet_hours_active": not bool(sched.get("active", True)),
            "schedule_period": sched.get("period"),
            "active_window": sched.get("active_window"),
            "next_active_at": sched.get("next_active_at"),
            "delay_multiplier": sched.get("delay_multiplier"),
            "quota_scale": sched.get("quota_scale"),
            "total_success": sum(int(r.get("total_success", 0)) for r in rows),
            "total_failure": sum(int(r.get("total_failure", 0)) for r in rows),
        }

    def stats(self, accounts: list[dict[str, str]] | None = None) -> list[dict[str, Any]]:
        """Return safe, non-secret health telemetry for every account in the pool."""
        now = self._clock()
        with self._lock:
            if accounts is not None:
                self._sync_accounts_locked(accounts)
            snapshot = []
            for aid, entry in self._entries.items():
                cooldown_left = max(0.0, entry.cooldown_until - now)
                traffic = (
                    entry.client.anti_scrape.get_current_stats()
                    if entry.client is not None and hasattr(entry.client, "anti_scrape")
                    else {}
                )
                state = (
                    "quarantined"
                    if cooldown_left > self._rate_limit_max
                    else (
                        "cooling"
                        if cooldown_left > 0
                        else (
                            "warm"
                            if entry.client is not None
                            and getattr(entry.client, "_logged_in", False)
                            else "idle"
                        )
                    )
                )
                shift_info = self.schedule_status(seed_key=aid, allow_outside_hours=True)
                reading_pause_left = (
                    round(float(entry.client.anti_scrape.reading_pause_remaining()), 1)
                    if entry.client is not None
                    and hasattr(entry.client, "anti_scrape")
                    and hasattr(entry.client.anti_scrape, "reading_pause_remaining")
                    else 0.0
                )
                snapshot.append(
                    {
                        "account_id": aid,
                        "state": state,
                        "warm_session": bool(
                            entry.client is not None and getattr(entry.client, "_logged_in", False)
                        ),
                        "profile": (
                            entry.client.anti_scrape.profile.name
                            if entry.client is not None and hasattr(entry.client, "anti_scrape")
                            else None
                        ),
                        "personal_shift": shift_info.get("personal_shift"),
                        "personal_shift_active": bool(shift_info.get("personal_shift_active")),
                        "reading_pause_remaining_s": reading_pause_left,
                        "minute_requests": int(traffic.get("minute_requests", 0)),
                        "hour_requests": int(traffic.get("hour_requests", 0)),
                        "day_requests": int(traffic.get("day_requests", 0)),
                        "total_success": entry.total_success,
                        "total_failure": entry.total_failure,
                        "failure_streak": entry.failure_streak,
                        "cooldown_remaining_s": round(cooldown_left, 1),
                        "last_error_code": entry.last_error_code,
                    }
                )
            return snapshot
