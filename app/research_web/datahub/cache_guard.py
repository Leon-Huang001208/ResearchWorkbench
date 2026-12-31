"""Thread-safe Singleflight + Negative Cache + Jittered TTL guard for DataHub fetches.

Protects upstream providers against the three classic cache failure modes:
- Cache breakdown (热点击穿): concurrent identical misses coalesce onto one in-flight loader.
- Cache penetration (缓存穿透): bounded short-TTL negative cache isolates misses/not-found keys
  from the positive LRU so random-key bursts never evict hot entries.
- Cache avalanche (缓存雪崩): +/-15% TTL jitter desynchronizes expiry waves.
"""

from __future__ import annotations

import asyncio
import random
import threading
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any, Generic, TypeVar

from core.observability import get_logger

log = get_logger(__name__)

T = TypeVar("T")

_MISSING = object()


@dataclass(frozen=True)
class _CacheEntry:
    value: Any
    expires_at: float
    is_negative: bool = False
    stored_at: float = 0.0


class _InflightSlot:
    __slots__ = ("error", "event", "has_value", "value")

    def __init__(self) -> None:
        self.event = threading.Event()
        self.value: Any = None
        self.error: BaseException | None = None
        self.has_value = False


@dataclass(frozen=True)
class CacheGuardStats:
    """Point-in-time telemetry snapshot for a `SingleflightCache` instance."""

    hits: int
    misses: int
    coalesced: int
    negative_hits: int
    negative_stores: int
    errors: int
    evictions: int
    invalidations: int
    positive_entries: int
    negative_entries: int
    inflight: int

    @property
    def total_lookups(self) -> int:
        return self.hits + self.negative_hits + self.misses

    @property
    def hit_rate(self) -> float:
        total = self.total_lookups
        if total <= 0:
            return 0.0
        return round((self.hits + self.negative_hits) / total, 4)

    def to_dict(self) -> dict[str, Any]:
        return {
            "hits": self.hits,
            "misses": self.misses,
            "coalesced": self.coalesced,
            "negative_hits": self.negative_hits,
            "negative_stores": self.negative_stores,
            "errors": self.errors,
            "evictions": self.evictions,
            "invalidations": self.invalidations,
            "positive_entries": self.positive_entries,
            "negative_entries": self.negative_entries,
            "inflight": self.inflight,
            "total_lookups": self.total_lookups,
            "hit_rate": self.hit_rate,
        }


class SingleflightCache(Generic[T]):
    """Thread-safe & async-safe singleflight cache with negative caching and jittered TTL."""

    def __init__(
        self,
        *,
        name: str = "datahub",
        max_entries: int = 2048,
        max_negative_entries: int = 512,
        default_ttl: float = 300.0,
        negative_ttl: float = 15.0,
        jitter_ratio: float = 0.15,
        is_negative: Callable[[Any], bool] | None = None,
        clock: Callable[[], float] | None = None,
        rng: random.Random | None = None,
    ) -> None:
        if max_entries <= 0:
            raise ValueError("max_entries_must_be_positive")
        if max_negative_entries < 0:
            raise ValueError("max_negative_entries_must_be_non_negative")
        if default_ttl <= 0:
            raise ValueError("default_ttl_must_be_positive")
        if negative_ttl < 0:
            raise ValueError("negative_ttl_must_be_non_negative")
        if not 0.0 <= jitter_ratio <= 0.5:
            raise ValueError("jitter_ratio_out_of_range")

        self.name = name
        self.max_entries = int(max_entries)
        self.max_negative_entries = int(max_negative_entries)
        self.default_ttl = float(default_ttl)
        self.negative_ttl = float(negative_ttl)
        self.jitter_ratio = float(jitter_ratio)
        self._default_is_negative = is_negative or (lambda value: value is None)
        self._clock = clock or time.monotonic
        self._rng = rng or random.Random()

        self._lock = threading.Lock()
        self._positive: OrderedDict[str, _CacheEntry] = OrderedDict()
        self._negative: OrderedDict[str, _CacheEntry] = OrderedDict()
        self._inflight: dict[str, _InflightSlot] = {}
        self._async_inflight: dict[tuple[int, str], asyncio.Future[Any]] = {}

        self._hits = 0
        self._misses = 0
        self._coalesced = 0
        self._negative_hits = 0
        self._negative_stores = 0
        self._errors = 0
        self._evictions = 0
        self._invalidations = 0

    def _compute_ttl(self, base_ttl: float) -> float:
        if base_ttl <= 0:
            return 0.0
        if self.jitter_ratio == 0.0:
            return base_ttl
        factor = self._rng.uniform(1.0 - self.jitter_ratio, 1.0 + self.jitter_ratio)
        return max(0.001, base_ttl * factor)

    def _lookup_unlocked(self, key: str, now: float) -> tuple[bool, Any, bool]:
        entry = self._positive.get(key)
        if entry is not None:
            if now < entry.expires_at:
                self._positive.move_to_end(key)
                self._hits += 1
                return True, entry.value, False
            del self._positive[key]

        neg = self._negative.get(key)
        if neg is not None:
            if now < neg.expires_at:
                self._negative.move_to_end(key)
                self._negative_hits += 1
                return True, neg.value, True
            del self._negative[key]

        return False, _MISSING, False

    def _store_unlocked(
        self,
        key: str,
        value: Any,
        *,
        is_negative: bool,
        ttl: float,
        now: float,
    ) -> None:
        if ttl <= 0:
            return
        effective_ttl = self._compute_ttl(ttl)
        entry = _CacheEntry(
            value=value,
            expires_at=now + effective_ttl,
            is_negative=is_negative,
            stored_at=now,
        )
        if is_negative:
            if self.max_negative_entries <= 0:
                return
            self._positive.pop(key, None)
            self._negative[key] = entry
            self._negative.move_to_end(key)
            self._negative_stores += 1
            while len(self._negative) > self.max_negative_entries:
                self._negative.popitem(last=False)
                self._evictions += 1
        else:
            self._negative.pop(key, None)
            self._positive[key] = entry
            self._positive.move_to_end(key)
            while len(self._positive) > self.max_entries:
                self._positive.popitem(last=False)
                self._evictions += 1

    def get(self, key: str, default: Any = None) -> Any:
        """Read a cached value (positive or negative) without triggering a load."""
        now = self._clock()
        with self._lock:
            found, value, _is_neg = self._lookup_unlocked(key, now)
            return value if found else default

    def set(
        self,
        key: str,
        value: T,
        *,
        ttl: float | None = None,
        is_negative: bool = False,
    ) -> None:
        """Explicitly insert or update a cache entry with jittered TTL."""
        base_ttl = (
            (self.negative_ttl if ttl is None else float(ttl))
            if is_negative
            else (self.default_ttl if ttl is None else float(ttl))
        )
        now = self._clock()
        with self._lock:
            self._store_unlocked(key, value, is_negative=is_negative, ttl=base_ttl, now=now)

    def invalidate(self, key: str) -> bool:
        """Remove a key from both positive and negative caches."""
        with self._lock:
            removed = (self._positive.pop(key, _MISSING) is not _MISSING) or (
                self._negative.pop(key, _MISSING) is not _MISSING
            )
            if removed:
                self._invalidations += 1
            return removed

    def clear(self) -> None:
        """Clear all positive and negative entries (does not cancel active loaders)."""
        with self._lock:
            self._positive.clear()
            self._negative.clear()

    def purge_expired(self) -> int:
        """Evict all expired entries and return the number purged."""
        now = self._clock()
        purged = 0
        with self._lock:
            for store in (self._positive, self._negative):
                expired = [k for k, entry in store.items() if now >= entry.expires_at]
                for k in expired:
                    del store[k]
                purged += len(expired)
        return purged

    def get_or_load(
        self,
        key: str,
        loader: Callable[[], T],
        *,
        ttl: float | None = None,
        negative_ttl: float | None = None,
        is_negative: Callable[[Any], bool] | None = None,
        negative_exceptions: tuple[type[BaseException], ...] = (),
        negative_value: Any = None,
        wait_timeout: float | None = None,
    ) -> T:
        """Synchronously fetch from cache or coalesce concurrent misses onto one loader."""
        neg_check = is_negative or self._default_is_negative
        now = self._clock()
        leader = False

        with self._lock:
            found, cached, _is_neg = self._lookup_unlocked(key, now)
            if found:
                return cached
            slot = self._inflight.get(key)
            if slot is not None:
                self._coalesced += 1
            else:
                self._misses += 1
                slot = _InflightSlot()
                self._inflight[key] = slot
                leader = True

        if not leader:
            completed = slot.event.wait(timeout=wait_timeout)
            if not completed:
                raise TimeoutError(f"cache_guard_singleflight_wait_timeout:{key}")
            if slot.error is not None:
                raise slot.error
            return slot.value

        try:
            value = loader()
        except BaseException as exc:
            if negative_exceptions and isinstance(exc, negative_exceptions):
                eff_neg_ttl = self.negative_ttl if negative_ttl is None else float(negative_ttl)
                with self._lock:
                    self._store_unlocked(
                        key,
                        negative_value,
                        is_negative=True,
                        ttl=eff_neg_ttl,
                        now=self._clock(),
                    )
                    slot.value = negative_value
                    slot.has_value = True
                    self._inflight.pop(key, None)
                    slot.event.set()
                log.debug(
                    "cache_guard_negative_exception_cached",
                    cache=self.name,
                    error_type=type(exc).__name__,
                )
                return negative_value

            with self._lock:
                self._errors += 1
                slot.error = exc
                self._inflight.pop(key, None)
                slot.event.set()
            raise

        is_neg = bool(neg_check(value))
        eff_ttl = (
            (self.negative_ttl if negative_ttl is None else float(negative_ttl))
            if is_neg
            else (self.default_ttl if ttl is None else float(ttl))
        )
        with self._lock:
            self._store_unlocked(
                key,
                value,
                is_negative=is_neg,
                ttl=eff_ttl,
                now=self._clock(),
            )
            slot.value = value
            slot.has_value = True
            self._inflight.pop(key, None)
            slot.event.set()
        return value

    async def aget_or_load(
        self,
        key: str,
        loader: Callable[[], Awaitable[T]],
        *,
        ttl: float | None = None,
        negative_ttl: float | None = None,
        is_negative: Callable[[Any], bool] | None = None,
        negative_exceptions: tuple[type[BaseException], ...] = (),
        negative_value: Any = None,
    ) -> T:
        """Asynchronously fetch from cache or coalesce concurrent coroutines per event loop."""
        neg_check = is_negative or self._default_is_negative
        loop = asyncio.get_running_loop()
        loop_key = (id(loop), key)
        now = self._clock()
        leader = False

        with self._lock:
            found, cached, _is_neg = self._lookup_unlocked(key, now)
            if found:
                return cached
            fut = self._async_inflight.get(loop_key)
            if fut is not None and not fut.done():
                self._coalesced += 1
            else:
                self._misses += 1
                fut = loop.create_future()
                self._async_inflight[loop_key] = fut
                leader = True

        if not leader:
            return await asyncio.shield(fut)

        try:
            value = await loader()
        except BaseException as exc:
            if negative_exceptions and isinstance(exc, negative_exceptions):
                eff_neg_ttl = self.negative_ttl if negative_ttl is None else float(negative_ttl)
                with self._lock:
                    self._store_unlocked(
                        key,
                        negative_value,
                        is_negative=True,
                        ttl=eff_neg_ttl,
                        now=self._clock(),
                    )
                    self._async_inflight.pop(loop_key, None)
                if not fut.done():
                    fut.set_result(negative_value)
                return negative_value

            with self._lock:
                self._errors += 1
                self._async_inflight.pop(loop_key, None)
            if not fut.done():
                fut.set_exception(exc)
                # Prevent "Future exception was never retrieved" when no waiters attached.
                fut.exception()
            raise

        is_neg = bool(neg_check(value))
        eff_ttl = (
            (self.negative_ttl if negative_ttl is None else float(negative_ttl))
            if is_neg
            else (self.default_ttl if ttl is None else float(ttl))
        )
        with self._lock:
            self._store_unlocked(
                key,
                value,
                is_negative=is_neg,
                ttl=eff_ttl,
                now=self._clock(),
            )
            self._async_inflight.pop(loop_key, None)
        if not fut.done():
            fut.set_result(value)
        return value

    def stats(self) -> CacheGuardStats:
        """Return a thread-safe telemetry snapshot."""
        with self._lock:
            return CacheGuardStats(
                hits=self._hits,
                misses=self._misses,
                coalesced=self._coalesced,
                negative_hits=self._negative_hits,
                negative_stores=self._negative_stores,
                errors=self._errors,
                evictions=self._evictions,
                invalidations=self._invalidations,
                positive_entries=len(self._positive),
                negative_entries=len(self._negative),
                inflight=len(self._inflight) + len(self._async_inflight),
            )


__all__ = [
    "CacheGuardStats",
    "SingleflightCache",
]
