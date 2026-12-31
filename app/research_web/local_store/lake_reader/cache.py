"""Write-sensitive `(mtime_ns, wal_size)` metadata TTL cache with thread-safe single-flight coalescing."""

from __future__ import annotations

import copy
import os
import random
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

from core.observability import get_logger

log = get_logger(__name__)

T = TypeVar("T")

DEFAULT_METADATA_TTL_SECONDS: float = 10.0
DEFAULT_TTL_JITTER_RATIO: float = 0.15
DEFAULT_NEGATIVE_TTL_SECONDS: float = 5.0
_NEGATIVE_SENTINEL: Any = object()


def apply_ttl_jitter(
    base_ttl_seconds: float,
    *,
    jitter_ratio: float = DEFAULT_TTL_JITTER_RATIO,
    rng: Callable[[float, float], float] | None = None,
) -> float:
    """Apply symmetric `±jitter_ratio` (default `±15%`) TTL jitter to prevent cache avalanches."""
    base = max(0.0, float(base_ttl_seconds))
    if base <= 0.0:
        return 0.0
    ratio = max(0.0, min(float(jitter_ratio), 0.5))
    if ratio <= 0.0:
        return base
    uniform_fn = rng if rng is not None else random.uniform
    factor = float(uniform_fn(1.0 - ratio, 1.0 + ratio))
    factor = max(1.0 - ratio, min(factor, 1.0 + ratio))
    return base * factor


def resolve_metadata_ttl_seconds(default: float = DEFAULT_METADATA_TTL_SECONDS) -> float:
    """Resolve metadata cache TTL from env `RWB_LAKE_METADATA_CACHE_TTL_SECONDS` (clamped 1..60s)."""
    raw = os.environ.get("RWB_LAKE_METADATA_CACHE_TTL_SECONDS", "").strip()
    if not raw:
        return default
    try:
        val = float(raw)
    except ValueError:
        return default
    return max(1.0, min(val, 60.0))


def sqlite_file_fingerprint(db_path: Path) -> tuple[str, int, int, int, int]:
    """Return `(db_path, db_mtime_ns, db_size, wal_mtime_ns_if_nonempty, wal_size)`.

    Enforces the 0-byte WAL lesson: SQLite WAL mode often leaves a 0-byte `-wal` file
    after checkpointing whose mtime advances on read-only opens. Only treat WAL stat as
    active when `wal_stat.st_size > 0`.
    """
    db_mtime_ns = 0
    db_size = 0
    wal_mtime_ns = 0
    wal_size = 0
    try:
        st = os.stat(db_path)
        db_mtime_ns = int(st.st_mtime_ns)
        db_size = int(st.st_size)
    except OSError as exc:
        log.debug("lake_fingerprint_db_stat_failed", path=str(db_path), error=str(exc))

    wal_path = Path(f"{db_path}-wal")
    try:
        if wal_path.is_file():
            wst = os.stat(wal_path)
            if wst.st_size > 0:
                wal_mtime_ns = int(wst.st_mtime_ns)
                wal_size = int(wst.st_size)
    except OSError as exc:
        log.debug("lake_fingerprint_wal_stat_failed", path=str(wal_path), error=str(exc))

    return (str(db_path), db_mtime_ns, db_size, wal_mtime_ns, wal_size)


@dataclass
class _InFlightCall:
    event: threading.Event = field(default_factory=threading.Event)
    value: Any = None
    error: BaseException | None = None
    has_value: bool = False


class MetadataTTLCache:
    """Thread-safe TTL cache + single-flight request coalescing for lake metadata endpoints.

    Keyed by `(namespace, db_fingerprint, extra_key)` so any SQLite main or non-empty WAL
    mutation immediately invalidates cached metadata even within the short TTL window.
    Concurrent callers requesting the same uncached/expired key share a single execution pass.
    Supports `±15%` TTL jitter and short-TTL negative caching to prevent cache avalanches
    and repeated miss penetration.
    """

    def __init__(
        self,
        *,
        default_ttl_seconds: float | None = None,
        max_entries: int = 128,
        ttl_jitter_ratio: float = DEFAULT_TTL_JITTER_RATIO,
        jitter_rng: Callable[[float, float], float] | None = None,
    ) -> None:
        self._default_ttl = (
            float(default_ttl_seconds)
            if default_ttl_seconds is not None
            else resolve_metadata_ttl_seconds()
        )
        self._max_entries = max(8, int(max_entries))
        self._ttl_jitter_ratio = max(0.0, min(float(ttl_jitter_ratio), 0.5))
        self._jitter_rng = jitter_rng
        self._lock = threading.Lock()
        # key -> (stored_ts, expires_ts, stored_val, is_negative)
        self._entries: dict[Any, tuple[float, float, Any, bool]] = {}
        self._inflight: dict[Any, _InFlightCall] = {}
        self._hits: int = 0
        self._misses: int = 0
        self._negative_hits: int = 0

    @property
    def default_ttl_seconds(self) -> float:
        return self._default_ttl

    @property
    def ttl_jitter_ratio(self) -> float:
        return self._ttl_jitter_ratio

    def _effective_ttl(self, base_ttl_seconds: float) -> float:
        return apply_ttl_jitter(
            base_ttl_seconds,
            jitter_ratio=self._ttl_jitter_ratio,
            rng=self._jitter_rng,
        )

    def store_negative(
        self,
        key: Any,
        *,
        now_ts: float,
        ttl_seconds: float = DEFAULT_NEGATIVE_TTL_SECONDS,
    ) -> float:
        """Explicitly cache a short-TTL negative (miss/`None`) entry with jitter."""
        jittered = self._effective_ttl(max(0.0, float(ttl_seconds)))
        if jittered <= 0.0:
            return 0.0
        with self._lock:
            if len(self._entries) >= self._max_entries and key not in self._entries:
                self._evict_oldest_locked()
            self._entries[key] = (now_ts, now_ts + jittered, _NEGATIVE_SENTINEL, True)
        return jittered

    def get_or_compute(
        self,
        key: Any,
        compute_fn: Callable[[], T],
        *,
        now_ts: float,
        ttl_seconds: float | None = None,
        clone: Callable[[Any], Any] | None = copy.deepcopy,
        cache_none: bool = False,
        negative_ttl_seconds: float | None = None,
    ) -> T:
        """Return a cached value or coalesce concurrent misses into a single `compute_fn()` call."""
        base_ttl = self._default_ttl if ttl_seconds is None else max(0.0, float(ttl_seconds))
        neg_ttl = (
            max(0.0, float(negative_ttl_seconds))
            if negative_ttl_seconds is not None
            else (base_ttl if cache_none else 0.0)
        )

        while True:
            with self._lock:
                cached = self._entries.get(key)
                if cached is not None:
                    stored_ts, expires_ts, stored_val, is_negative = cached
                    if stored_ts <= now_ts < expires_ts:
                        if is_negative:
                            self._negative_hits += 1
                            return None  # type: ignore[return-value]
                        self._hits += 1
                        return clone(stored_val) if clone is not None else stored_val
                    # Expired entry: remove so stale snapshots do not linger
                    self._entries.pop(key, None)

                existing_flight = self._inflight.get(key)
                if existing_flight is None:
                    flight = _InFlightCall()
                    self._inflight[key] = flight
                    self._misses += 1
                    is_leader = True
                else:
                    flight = existing_flight
                    is_leader = False

            if not is_leader:
                flight.event.wait()
                if flight.error is not None:
                    raise flight.error
                if flight.has_value:
                    return clone(flight.value) if clone is not None else flight.value
                # Defensive retry if leader exited without value or error
                continue

            try:
                result = compute_fn()
            except BaseException as exc:
                with self._lock:
                    flight.error = exc
                    self._inflight.pop(key, None)
                    flight.event.set()
                raise

            with self._lock:
                flight.value = result
                flight.has_value = True
                if result is None:
                    if neg_ttl > 0.0:
                        jittered_neg = self._effective_ttl(neg_ttl)
                        if jittered_neg > 0.0:
                            if len(self._entries) >= self._max_entries and key not in self._entries:
                                self._evict_oldest_locked()
                            self._entries[key] = (
                                now_ts,
                                now_ts + jittered_neg,
                                _NEGATIVE_SENTINEL,
                                True,
                            )
                elif base_ttl > 0.0:
                    jittered_pos = self._effective_ttl(base_ttl)
                    if jittered_pos > 0.0:
                        if len(self._entries) >= self._max_entries and key not in self._entries:
                            self._evict_oldest_locked()
                        self._entries[key] = (
                            now_ts,
                            now_ts + jittered_pos,
                            clone(result) if clone is not None else result,
                            False,
                        )
                self._inflight.pop(key, None)
                flight.event.set()

            return clone(result) if clone is not None else result

    def _evict_oldest_locked(self) -> None:
        if not self._entries:
            return
        oldest_key = min(self._entries.items(), key=lambda item: item[1][0])[0]
        self._entries.pop(oldest_key, None)

    def invalidate(self, namespace: str | None = None) -> None:
        """Drop all cached entries (or only entries whose tuple key starts with `namespace`)."""
        with self._lock:
            if namespace is None:
                self._entries.clear()
                return
            to_drop = [k for k in self._entries if isinstance(k, tuple) and k and k[0] == namespace]
            for k in to_drop:
                self._entries.pop(k, None)

    def stats(self) -> dict[str, int]:
        """Return lightweight observability counters for diagnostics and unit tests."""
        with self._lock:
            negative_entries = sum(1 for entry in self._entries.values() if entry[3])
            return {
                "cached_entries": len(self._entries),
                "negative_entries": negative_entries,
                "in_flight": len(self._inflight),
                "hits": self._hits,
                "misses": self._misses,
                "negative_hits": self._negative_hits,
            }
