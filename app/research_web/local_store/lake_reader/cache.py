"""Write-sensitive `(mtime_ns, wal_size)` metadata TTL cache with thread-safe single-flight coalescing."""

from __future__ import annotations

import copy
import os
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

from core.observability import get_logger

log = get_logger(__name__)

T = TypeVar("T")

DEFAULT_METADATA_TTL_SECONDS: float = 10.0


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
    """

    def __init__(
        self,
        *,
        default_ttl_seconds: float | None = None,
        max_entries: int = 128,
    ) -> None:
        self._default_ttl = (
            float(default_ttl_seconds)
            if default_ttl_seconds is not None
            else resolve_metadata_ttl_seconds()
        )
        self._max_entries = max(8, int(max_entries))
        self._lock = threading.Lock()
        self._entries: dict[Any, tuple[float, Any]] = {}
        self._inflight: dict[Any, _InFlightCall] = {}

    @property
    def default_ttl_seconds(self) -> float:
        return self._default_ttl

    def get_or_compute(
        self,
        key: Any,
        compute_fn: Callable[[], T],
        *,
        now_ts: float,
        ttl_seconds: float | None = None,
        clone: Callable[[Any], Any] | None = copy.deepcopy,
        cache_none: bool = False,
    ) -> T:
        """Return a cached value or coalesce concurrent misses into a single `compute_fn()` call."""
        eff_ttl = self._default_ttl if ttl_seconds is None else max(0.0, float(ttl_seconds))

        while True:
            with self._lock:
                cached = self._entries.get(key)
                if cached is not None:
                    stored_ts, stored_val = cached
                    if eff_ttl > 0.0 and 0.0 <= (now_ts - stored_ts) < eff_ttl:
                        return clone(stored_val) if clone is not None else stored_val
                    # Expired entry: remove so stale snapshots do not linger
                    self._entries.pop(key, None)

                existing_flight = self._inflight.get(key)
                if existing_flight is None:
                    flight = _InFlightCall()
                    self._inflight[key] = flight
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
                if eff_ttl > 0.0 and (result is not None or cache_none):
                    if len(self._entries) >= self._max_entries:
                        self._evict_oldest_locked()
                    self._entries[key] = (
                        now_ts,
                        clone(result) if clone is not None else result,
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
            return {
                "cached_entries": len(self._entries),
                "in_flight": len(self._inflight),
            }
