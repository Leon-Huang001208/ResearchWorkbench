"""Per-user server storage measurement, caching, and quota enforcement helpers."""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any

from core.observability import get_logger

log = get_logger(__name__)

DEFAULT_USER_QUOTA_MB = 500
DEFAULT_USER_QUOTA_BYTES = DEFAULT_USER_QUOTA_MB * 1024 * 1024
QUOTA_CACHE_TTL_SECONDS = 15.0
QUOTA_MIN_MB = 50
QUOTA_MAX_MB = 51200
QUOTA_EXCEEDED_MESSAGE = "个人服务端空间配额已满，请清理历史文件或联系管理员扩容。"

_cache_lock = threading.Lock()
_dir_cache: dict[str, tuple[float, int]] = {}
_user_keys: dict[str, set[str]] = {}


def default_user_quota_bytes() -> int:
    """Resolve the default per-user quota in bytes dynamically from env."""
    raw = os.environ.get("RWB_DEFAULT_USER_QUOTA_MB")
    if raw is None or not raw.strip():
        return DEFAULT_USER_QUOTA_BYTES
    try:
        mb = int(raw.strip())
        if mb <= 0:
            raise ValueError("non_positive")
        return mb * 1024 * 1024
    except ValueError:
        log.warning("multiuser_invalid_default_quota_mb", raw_value=raw.strip()[:32])
        return DEFAULT_USER_QUOTA_BYTES


def resolve_user_quota_bytes(raw_quota: int | None) -> int:
    """Resolve effective quota bytes, honoring env overrides for untouched defaults."""
    if raw_quota is None or int(raw_quota) <= 0:
        return default_user_quota_bytes()
    val = int(raw_quota)
    if val == DEFAULT_USER_QUOTA_BYTES and "RWB_DEFAULT_USER_QUOTA_MB" in os.environ:
        return default_user_quota_bytes()
    return val


def resolve_primary_user_id(pool: Any) -> str | None:
    primary_id = getattr(pool, "primary_user_id", None)
    if primary_id is None:
        primary_storage = getattr(getattr(pool, "config", None), "primary_storage", None)
        primary_id = getattr(primary_storage, "user_id", None)
    if primary_id is None:
        private_pool = getattr(pool, "private_pool", None)
        primary_storage = getattr(getattr(private_pool, "config", None), "primary_storage", None)
        primary_id = getattr(primary_storage, "user_id", None)
    return primary_id


def resolve_user_storage_dir(pool: Any, user_id: str) -> Path | None:
    """Resolve the on-disk storage directory owned by a user."""
    primary_id = resolve_primary_user_id(pool)
    if primary_id is not None and user_id == primary_id:
        for container in (pool, getattr(pool, "private_pool", None)):
            primary_storage = getattr(getattr(container, "config", None), "primary_storage", None)
            data_root = getattr(primary_storage, "data_root", None)
            if isinstance(data_root, Path):
                return data_root
        binding = getattr(pool, "binding", None)
        data_root = getattr(binding, "data_root", None)
        if isinstance(data_root, Path):
            return data_root

    state_dir_for = getattr(pool, "state_dir_for", None)
    if callable(state_dir_for):
        candidate = state_dir_for(user_id)
        if isinstance(candidate, Path):
            return candidate

    cfg = getattr(pool, "config", None) or getattr(
        getattr(pool, "private_pool", None), "config", None
    )
    root = getattr(cfg, "root", None) or getattr(pool, "root", None)
    if isinstance(root, Path):
        return root / "users" / user_id
    return None


def _scan_directory_bytes(user_root: Path) -> int:
    if not user_root.exists() or user_root.is_symlink() or not user_root.is_dir():
        return 0
    total = 0
    stack = [user_root]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    try:
                        if entry.is_symlink():
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            total += entry.stat(follow_symlinks=False).st_size
                    except OSError:
                        continue
        except OSError:
            continue
    return total


def measure_user_storage_bytes(
    user_root: Path | None,
    *,
    user_id: str | None = None,
    ttl_seconds: float = QUOTA_CACHE_TTL_SECONDS,
    use_cache: bool = True,
) -> int:
    """Measure regular-file bytes under user_root with an optional short-lived cache."""
    if user_root is None:
        return 0
    cache_key = f"{user_id or ''}:{user_root}"
    now = time.monotonic()
    if use_cache and ttl_seconds > 0:
        with _cache_lock:
            cached = _dir_cache.get(cache_key)
            if cached is not None and now < cached[0]:
                return cached[1]
    total = _scan_directory_bytes(user_root)
    if use_cache and ttl_seconds > 0:
        with _cache_lock:
            if len(_dir_cache) > 512:
                _dir_cache.clear()
                _user_keys.clear()
            _dir_cache[cache_key] = (time.monotonic() + ttl_seconds, total)
            if user_id:
                _user_keys.setdefault(user_id, set()).add(cache_key)
    return total


def invalidate(user_id: str | None = None) -> None:
    """Invalidate cached storage measurement for one user or all users."""
    with _cache_lock:
        if user_id is None:
            _dir_cache.clear()
            _user_keys.clear()
            return
        keys = _user_keys.pop(user_id, set())
        for key in keys:
            _dir_cache.pop(key, None)
        suffix = f":{user_id}"
        for key in [k for k in _dir_cache if k.startswith(f"{user_id}:") or k.endswith(suffix)]:
            _dir_cache.pop(key, None)


def quota_summary(used_bytes: int, quota_bytes: int) -> dict[str, Any]:
    used = max(0, int(used_bytes))
    quota = max(1, int(quota_bytes))
    if used >= quota:
        status = "exceeded"
    elif used >= int(quota * 0.8):
        status = "warning"
    else:
        status = "normal"
    return {
        "storage_used_bytes": used,
        "storage_quota_bytes": quota,
        "quota_status": status,
    }


class StorageQuotaTracker:
    """Instance-scoped quota tracker for a gateway/pool pair."""

    def __init__(self, *, ttl_seconds: float = QUOTA_CACHE_TTL_SECONDS):
        self._ttl = ttl_seconds
        self._lock = threading.Lock()
        self._cache: dict[str, tuple[float, int, Path | None]] = {}
        self._reserved: dict[str, int] = {}

    def _get_used_bytes_locked(
        self,
        user_id: str,
        target: Path | None,
        *,
        now: float | None = None,
        use_cache: bool = True,
    ) -> int:
        cur = time.monotonic() if now is None else now
        if use_cache and self._ttl > 0:
            cached = self._cache.get(user_id)
            if cached is not None and cached[2] == target and cur < cached[0]:
                return cached[1]
        total = _scan_directory_bytes(target) if target is not None else 0
        if self._ttl > 0:
            if len(self._cache) > 512:
                self._cache.clear()
            self._cache[user_id] = (time.monotonic() + self._ttl, total, target)
        return total

    def cached_usage_estimate(self, user_id: str, pool: Any) -> int | None:
        """Never scan on a miss. A failed measurement can also produce zero."""
        target = resolve_user_storage_dir(pool, user_id)
        with self._lock:
            cached = self._cache.get(user_id)
            if target is None or cached is None or cached[2] != target:
                return None
            expires, size, _ = cached
            return size if time.monotonic() < expires and size > 0 else None

    def get_used_bytes(self, user_id: str, pool: Any, *, use_cache: bool = True) -> int:
        target = resolve_user_storage_dir(pool, user_id)
        with self._lock:
            return self._get_used_bytes_locked(user_id, target, use_cache=use_cache)

    def try_reserve(
        self,
        user_id: str,
        user_root: Path | None,
        needed_bytes: int,
        quota_bytes: int,
    ) -> tuple[bool, int]:
        needed = max(0, int(needed_bytes))
        quota = max(1, int(quota_bytes))
        now = time.monotonic()
        with self._lock:
            used = self._get_used_bytes_locked(user_id, user_root, now=now, use_cache=True)
            reserved = self._reserved.get(user_id, 0)
            effective_used = used + reserved
            if effective_used >= quota or (needed > 0 and effective_used + needed > quota):
                return False, effective_used
            if needed > 0:
                self._reserved[user_id] = reserved + needed
            return True, effective_used + needed

    def reserve_chunk(
        self,
        user_id: str,
        user_root: Path | None,
        chunk_bytes: int,
        quota_bytes: int,
    ) -> tuple[bool, int]:
        chunk_len = max(0, int(chunk_bytes))
        quota = max(1, int(quota_bytes))
        now = time.monotonic()
        with self._lock:
            used = self._get_used_bytes_locked(user_id, user_root, now=now, use_cache=True)
            reserved = self._reserved.get(user_id, 0)
            effective_used = used + reserved
            if effective_used >= quota or effective_used + chunk_len > quota:
                return False, effective_used
            if chunk_len > 0:
                self._reserved[user_id] = reserved + chunk_len
            return True, effective_used + chunk_len

    def release(self, user_id: str, reserved_bytes: int) -> None:
        amount = max(0, int(reserved_bytes))
        if amount <= 0:
            return
        with self._lock:
            current = self._reserved.get(user_id, 0)
            remaining = current - amount
            if remaining > 0:
                self._reserved[user_id] = remaining
            else:
                self._reserved.pop(user_id, None)

    def invalidate(self, user_id: str | None = None) -> None:
        with self._lock:
            if user_id is None:
                self._cache.clear()
            else:
                self._cache.pop(user_id, None)
        invalidate(user_id)


def update_user_governance_fallback(
    accounts: Any,
    user_id: str,
    *,
    quota_mb: int | None = None,
    allow_mcp_harness: bool | None = None,
    allow_custom_models: bool | None = None,
    expires_at: float | None = None,
    update_expires_at: bool = False,
) -> dict[str, Any]:
    """Update governance fields via AccountStore connection when native method is absent."""
    with accounts._connection() as db:
        accounts._find(db, user_id)
        updates: list[str] = []
        params: list[Any] = []
        if quota_mb is not None:
            updates.append("quota_bytes=?")
            params.append(int(quota_mb) * 1024 * 1024)
        if allow_mcp_harness is not None:
            updates.append("allow_mcp_harness=?")
            params.append(1 if allow_mcp_harness else 0)
        if allow_custom_models is not None:
            updates.append("allow_custom_models=?")
            params.append(1 if allow_custom_models else 0)
        if update_expires_at:
            updates.append("expires_at=?")
            params.append(float(expires_at) if expires_at is not None else None)
        if updates:
            params.append(user_id)
            db.execute(f"UPDATE accounts SET {', '.join(updates)} WHERE id=?", params)
        row = accounts._find(db, user_id)
        return accounts._governance_from_row(row)
