"""Heavy-task concurrency and queue backpressure guards for Research Web.

Provides per-lane concurrency caps and bounded wait queues (`export`, `backtest`,
`probe`) with structured `BackpressureRejectedError` load-shedding and live
utilization snapshots across both sync and async execution paths.
"""

from __future__ import annotations

import asyncio
import math
import threading
from collections import deque
from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from typing import Any

from core.observability import get_logger

log = get_logger(__name__)


@dataclass(frozen=True)
class LanePolicy:
    """Static concurrency and queueing limits for a single workload lane."""

    lane: str
    max_concurrency: int
    max_queue: int
    retry_after_seconds: float = 2.0

    def __post_init__(self) -> None:
        if not self.lane or not self.lane.strip():
            raise ValueError("lane name must be non-empty")
        if self.max_concurrency < 1:
            raise ValueError("max_concurrency must be >= 1")
        if self.max_queue < 0:
            raise ValueError("max_queue must be >= 0")
        if self.retry_after_seconds <= 0:
            raise ValueError("retry_after_seconds must be > 0")


DEFAULT_LANE_POLICIES: dict[str, LanePolicy] = {
    "export": LanePolicy(lane="export", max_concurrency=2, max_queue=4, retry_after_seconds=3.0),
    "backtest": LanePolicy(
        lane="backtest", max_concurrency=2, max_queue=4, retry_after_seconds=5.0
    ),
    "probe": LanePolicy(lane="probe", max_concurrency=4, max_queue=8, retry_after_seconds=1.5),
}


class BackpressureRejectedError(RuntimeError):
    """Structured error raised when a lane rejects work due to backpressure."""

    def __init__(
        self,
        lane: str,
        retry_after_seconds: float,
        active: int,
        queued: int,
        *,
        max_concurrency: int | None = None,
        max_queue: int | None = None,
        reason: str = "lane_overloaded",
    ) -> None:
        self.lane = lane
        self.retry_after_seconds = float(retry_after_seconds)
        self.active = int(active)
        self.queued = int(queued)
        self.max_concurrency = max_concurrency
        self.max_queue = max_queue
        self.reason = reason
        super().__init__(
            f"Backpressure rejected lane={lane!r} ({reason}): "
            f"active={self.active}, queued={self.queued}, "
            f"retry_after_seconds={self.retry_after_seconds:.2f}"
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": "backpressure_rejected",
            "lane": self.lane,
            "reason": self.reason,
            "retry_after_seconds": self.retry_after_seconds,
            "active": self.active,
            "queued": self.queued,
            "max_concurrency": self.max_concurrency,
            "max_queue": self.max_queue,
        }


@dataclass
class _Waiter:
    """Represents a queued sync or async caller awaiting a slot handoff."""

    event: threading.Event | None = None
    loop: asyncio.AbstractEventLoop | None = None
    future: asyncio.Future[bool] | None = None
    granted: bool = False
    cancelled: bool = False


class _SlotLease:
    """Idempotent lease handle ensuring a slot is released at most once."""

    def __init__(self, gate: BackpressureGate) -> None:
        self._gate = gate
        self._released = False

    def release(self) -> None:
        if not self._released:
            self._released = True
            self._gate._release_slot()


class BackpressureGate:
    """Thread-safe sync/async concurrency cap and bounded FIFO queue for one lane."""

    def __init__(
        self,
        lane: str,
        *,
        max_concurrency: int,
        max_queue: int = 0,
        retry_after_seconds: float = 2.0,
    ) -> None:
        self._policy = LanePolicy(
            lane=lane.strip(),
            max_concurrency=max_concurrency,
            max_queue=max_queue,
            retry_after_seconds=retry_after_seconds,
        )
        self._lock = threading.Lock()
        self._active = 0
        self._waiters: deque[_Waiter] = deque()
        self._total_accepted = 0
        self._total_completed = 0
        self._total_rejected = 0
        self._peak_active = 0
        self._peak_queued = 0

    @property
    def lane(self) -> str:
        return self._policy.lane

    @property
    def policy(self) -> LanePolicy:
        return self._policy

    def _compute_retry_after(self, queued: int) -> float:
        base = self._policy.retry_after_seconds
        if queued <= 0:
            return base
        return round(base * (1.0 + min(queued, 10) * 0.25), 2)

    def _reject(self, *, reason: str) -> BackpressureRejectedError:
        """Record rejection metrics under lock and build structured error."""
        self._total_rejected += 1
        active = self._active
        queued = len(self._waiters)
        retry_after = self._compute_retry_after(queued)
        log.warning(
            "task_backpressure_rejected",
            lane=self._policy.lane,
            reason=reason,
            active=active,
            queued=queued,
            max_concurrency=self._policy.max_concurrency,
            max_queue=self._policy.max_queue,
            retry_after_seconds=retry_after,
        )
        return BackpressureRejectedError(
            lane=self._policy.lane,
            retry_after_seconds=retry_after,
            active=active,
            queued=queued,
            max_concurrency=self._policy.max_concurrency,
            max_queue=self._policy.max_queue,
            reason=reason,
        )

    def _release_slot(self) -> None:
        with self._lock:
            self._total_completed += 1
            while self._waiters:
                waiter = self._waiters.popleft()
                if waiter.cancelled:
                    continue
                waiter.granted = True
                self._total_accepted += 1
                if waiter.event is not None:
                    waiter.event.set()
                elif waiter.loop is not None and waiter.future is not None:
                    fut = waiter.future
                    if not fut.done():
                        try:
                            waiter.loop.call_soon_threadsafe(fut.set_result, True)
                        except RuntimeError:
                            # Event loop already closed; skip dead waiter and try next.
                            waiter.granted = False
                            self._total_accepted -= 1
                            continue
                return
            if self._active > 0:
                self._active -= 1

    def _cancel_or_release_waiter(self, waiter: _Waiter, *, count_rejection: bool) -> None:
        needs_release = False
        err: BackpressureRejectedError | None = None
        with self._lock:
            if waiter.granted:
                needs_release = True
            else:
                waiter.cancelled = True
                try:
                    self._waiters.remove(waiter)
                except ValueError:
                    pass
            if count_rejection:
                err = self._reject(reason="queue_timeout")
        if needs_release:
            self._release_slot()
        if err is not None:
            raise err

    def try_acquire(self) -> _SlotLease:
        """Immediately acquire an active slot without queueing, or raise."""
        with self._lock:
            if self._active < self._policy.max_concurrency and not self._waiters:
                self._active += 1
                self._total_accepted += 1
                self._peak_active = max(self._peak_active, self._active)
                return _SlotLease(self)
            raise self._reject(reason="concurrency_saturated")

    @contextmanager
    def acquire(self, *, timeout: float | None = None) -> Iterator[None]:
        """Synchronously acquire a lane slot (queueing up to `max_queue`)."""
        waiter: _Waiter | None = None
        with self._lock:
            if self._active < self._policy.max_concurrency and not self._waiters:
                self._active += 1
                self._total_accepted += 1
                self._peak_active = max(self._peak_active, self._active)
            elif self._policy.max_queue == 0 or len(self._waiters) >= self._policy.max_queue:
                raise self._reject(reason="queue_full")
            else:
                waiter = _Waiter(event=threading.Event())
                self._waiters.append(waiter)
                self._peak_queued = max(self._peak_queued, len(self._waiters))

        if waiter is not None:
            assert waiter.event is not None
            signaled = waiter.event.wait(timeout=timeout)
            if not signaled or not waiter.granted:
                self._cancel_or_release_waiter(waiter, count_rejection=True)

        lease = _SlotLease(self)
        try:
            yield
        finally:
            lease.release()

    @asynccontextmanager
    async def acquire_async(self, *, timeout: float | None = None) -> AsyncIterator[None]:
        """Asynchronously acquire a lane slot without blocking the event loop."""
        loop = asyncio.get_running_loop()
        waiter: _Waiter | None = None
        with self._lock:
            if self._active < self._policy.max_concurrency and not self._waiters:
                self._active += 1
                self._total_accepted += 1
                self._peak_active = max(self._peak_active, self._active)
            elif self._policy.max_queue == 0 or len(self._waiters) >= self._policy.max_queue:
                raise self._reject(reason="queue_full")
            else:
                future: asyncio.Future[bool] = loop.create_future()
                waiter = _Waiter(loop=loop, future=future)
                self._waiters.append(waiter)
                self._peak_queued = max(self._peak_queued, len(self._waiters))

        if waiter is not None:
            assert waiter.future is not None
            try:
                if timeout is None:
                    await waiter.future
                else:
                    await asyncio.wait_for(waiter.future, timeout=timeout)
            except TimeoutError:
                self._cancel_or_release_waiter(waiter, count_rejection=True)
            except BaseException:
                self._cancel_or_release_waiter(waiter, count_rejection=False)
                raise

        lease = _SlotLease(self)
        try:
            yield
        finally:
            lease.release()

    def snapshot(self) -> dict[str, Any]:
        """Return live concurrency, queue depth, and utilization metrics."""
        with self._lock:
            active = self._active
            queued = len(self._waiters)
            max_conc = self._policy.max_concurrency
            max_q = self._policy.max_queue
            utilization = round(active / max_conc, 4)
            queue_utilization = round(queued / max_q, 4) if max_q > 0 else 0.0
            saturated = active >= max_conc and queued >= max_q
            return {
                "lane": self._policy.lane,
                "max_concurrency": max_conc,
                "max_queue": max_q,
                "retry_after_seconds": self._policy.retry_after_seconds,
                "active": active,
                "queued": queued,
                "utilization": utilization,
                "queue_utilization": queue_utilization,
                "saturated": saturated,
                "peak_active": self._peak_active,
                "peak_queued": self._peak_queued,
                "total_accepted": self._total_accepted,
                "total_completed": self._total_completed,
                "total_rejected": self._total_rejected,
            }


class BackpressureRegistry:
    """Registry managing named `BackpressureGate` lanes and aggregate telemetry."""

    def __init__(self, policies: dict[str, LanePolicy] | None = None) -> None:
        self._lock = threading.RLock()
        self._gates: dict[str, BackpressureGate] = {}
        seed = policies if policies is not None else DEFAULT_LANE_POLICIES
        for policy in seed.values():
            self.register(policy)

    def register(self, policy: LanePolicy) -> BackpressureGate:
        """Register (or replace) a lane policy and return its gate."""
        gate = BackpressureGate(
            policy.lane,
            max_concurrency=policy.max_concurrency,
            max_queue=policy.max_queue,
            retry_after_seconds=policy.retry_after_seconds,
        )
        with self._lock:
            self._gates[policy.lane] = gate
        return gate

    def gate(self, lane: str) -> BackpressureGate:
        with self._lock:
            found = self._gates.get(lane)
        if found is None:
            raise KeyError(f"unknown backpressure lane: {lane!r}")
        return found

    def lanes(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._gates.keys()))

    @contextmanager
    def acquire(self, lane: str, *, timeout: float | None = None) -> Iterator[None]:
        with self.gate(lane).acquire(timeout=timeout):
            yield

    @asynccontextmanager
    async def acquire_async(
        self, lane: str, *, timeout: float | None = None
    ) -> AsyncIterator[None]:
        async with self.gate(lane).acquire_async(timeout=timeout):
            yield

    def snapshot(self) -> dict[str, Any]:
        """Return per-lane snapshots and aggregate utilization summary."""
        with self._lock:
            items = sorted(self._gates.items())
        lane_snapshots: dict[str, dict[str, Any]] = {}
        total_active = 0
        total_queued = 0
        total_rejected = 0
        saturated_lanes: list[str] = []
        for name, gate in items:
            snap = gate.snapshot()
            lane_snapshots[name] = snap
            total_active += int(snap["active"])
            total_queued += int(snap["queued"])
            total_rejected += int(snap["total_rejected"])
            if snap["saturated"]:
                saturated_lanes.append(name)
        return {
            "lanes": lane_snapshots,
            "total_active": total_active,
            "total_queued": total_queued,
            "total_rejected": total_rejected,
            "saturated_lanes": saturated_lanes,
        }


_default_registry_lock = threading.Lock()
_default_registry: BackpressureRegistry | None = None


def get_backpressure_registry() -> BackpressureRegistry:
    """Return the process-wide default `BackpressureRegistry`."""
    global _default_registry
    with _default_registry_lock:
        if _default_registry is None:
            _default_registry = BackpressureRegistry()
        return _default_registry


def reset_backpressure_registry() -> BackpressureRegistry:
    """Replace and return a fresh default `BackpressureRegistry` (for tests)."""
    global _default_registry
    with _default_registry_lock:
        _default_registry = BackpressureRegistry()
        return _default_registry


def retry_after_header_value(exc: BackpressureRejectedError) -> str:
    """Return an RFC 9110 integer-seconds ``Retry-After`` header value (>= 1)."""
    seconds = float(exc.retry_after_seconds)
    if not math.isfinite(seconds) or seconds <= 0.0:
        return "1"
    return str(max(1, math.ceil(seconds)))


def backpressure_error_payload(exc: BackpressureRejectedError) -> dict[str, Any]:
    """Build a standard Research Web JSON error body for HTTP 503 backpressure responses."""
    return {
        "error": {
            "code": "backpressure_rejected",
            "message": str(exc),
            "details": exc.to_dict(),
        }
    }


__all__ = [
    "DEFAULT_LANE_POLICIES",
    "BackpressureGate",
    "BackpressureRegistry",
    "BackpressureRejectedError",
    "LanePolicy",
    "backpressure_error_payload",
    "get_backpressure_registry",
    "reset_backpressure_registry",
    "retry_after_header_value",
]
