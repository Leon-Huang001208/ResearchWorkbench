"""Bounded execution attempts; authorization and equivalence remain resolver-owned."""

from __future__ import annotations

import asyncio
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from threading import RLock
from typing import Any, Literal, TypeVar

from core.observability import get_logger

from .providers import ProviderError, Result

log = get_logger(__name__)
Candidate = TypeVar("Candidate")
TOTAL_DEADLINE = 18.0  # Below the existing 22-second native bridge deadline.
MAX_ATTEMPTS = 4
HEALTH_LIMIT = 256
TRANSIENT_HEALTH_CODES = frozenset(
    {"deadline", "provider_timeout", "vendor_unreachable", "vendor_rate_limited"}
)
TRANSIENT_CODES = frozenset(
    {
        "deadline",
        "provider_timeout",
        "provider_busy",
        "datahub_busy",
        "provider_error",
        "vendor_unreachable",
        "vendor_rate_limited",
        "vendor_auth_failed",
        "vendor_permission_denied",
        "wind_not_logged_in",
        "wind_method_unavailable",
        "blocked_config",
        "missing_dependency",
        "vendor_schema_invalid",
    }
)


class CircuitBreaker:
    """Per-authority/endpoint health; a new configuration never inherits denial."""

    def __init__(self, *, clock=time.monotonic, threshold=3, cooldown=60.0):
        if threshold < 1 or cooldown <= 0:
            raise ValueError("data_health_policy_invalid")
        self.clock, self.threshold, self.cooldown = clock, threshold, cooldown
        self._states: dict[tuple[str, str, str], dict] = {}

        self._lock = RLock()
        self._epochs: dict[tuple[str, str, str], object] = {}

    def available(self, key: tuple[str, str, str]) -> bool:
        with self._lock:
            state = self._states.get(key)
            return state is None or (not state["probing"] and self.clock() >= state["open_until"])

    def begin(self, key: tuple[str, str, str]) -> object:
        """Claim a single half-open attempt. Selection alone never reserves capacity."""
        with self._lock:
            if not self.available(key):
                raise ProviderError("provider_busy")
            if key not in self._states:
                if len(self._states) >= HEALTH_LIMIT:
                    idle = (
                        k
                        for k, s in self._states.items()
                        if not s["probing"] and not s["open_until"]
                    )
                    oldest = min(idle, key=lambda k: self._states[k]["checked_at"], default=None)
                    if oldest is None:
                        # A full table of suspended endpoints must not block unrelated sources.
                        # Untracked results cannot update or recover any existing endpoint.
                        return object()
                    del self._states[oldest], self._epochs[oldest]
                self._states[key] = {
                    "failures": 0,
                    "open_until": 0.0,
                    "probing": False,
                    "checked_at": self.clock(),
                    "last_failure_code": None,
                }
                self._epochs[key] = object()
            state = self._states[key]
            if state["open_until"]:
                state["probing"] = True
            return self._epochs[key]

    def record(
        self,
        key: tuple[str, str, str],
        *,
        accepted: bool,
        code: str | None,
        epoch: object | None = None,
    ):
        with self._lock:
            if epoch is None:
                epoch = self.begin(key)
            if self._epochs.get(key) is not epoch:
                return  # A completion from before the circuit opened cannot restore service.
            state = self._states[key]
            state["checked_at"] = self.clock()
            probe = state["probing"]
            state["probing"] = False
            if accepted:
                state.update(failures=0, open_until=0.0, last_failure_code=None)
                if probe:
                    log.info("datahub_circuit_recovered", source=key[0], capability=key[1])
            elif probe or code in TRANSIENT_HEALTH_CODES:
                if code in TRANSIENT_CODES:
                    state["last_failure_code"] = code
                state["failures"] += 1
                if state["failures"] >= self.threshold:
                    state["open_until"] = self.clock() + self.cooldown
                    self._epochs[key] = object()
                    log.warning("datahub_circuit_opened", source=key[0], capability=key[1])

    def snapshot(self) -> list[dict]:
        with self._lock:
            return [
                dict(
                    source=key[0],
                    capability=key[1],
                    configuration_digest=key[2],
                    **state,
                    available=self.available(key),
                )
                for key, state in self._states.items()
            ]


def failure_code(result: Result) -> str | None:
    """Only known non-sensitive codes enter execution diagnostics."""
    return next((code for code in result.limitations if code in TRANSIENT_CODES), None)


async def execute(
    *,
    resolve: Callable[[frozenset[str]], Candidate | None],
    fetch: Callable[[Candidate], Awaitable[Result]],
    source_id: Callable[[Candidate], str],
    budget: float = TOTAL_DEADLINE,
    allow_fallback: bool = True,
    accept_partial: bool = False,
    monotonic: Callable[[], float] = time.monotonic,
) -> tuple[Result, Candidate]:
    """One logical call, one shared deadline; never retry an unknown outcome.

    The resolver must recheck current source authorization and query semantics
    on every invocation. Cancellation propagates to the owning DataHub lifecycle;
    it must drain actual synchronous futures before releasing their capacity.
    """
    if not 0 < budget <= TOTAL_DEADLINE:
        raise ValueError("data_query_budget_invalid")
    deadline = monotonic() + budget
    excluded: frozenset[str] = frozenset()
    attempts: list[dict] = []
    last: tuple[Result, Candidate] | None = None
    for _ in range(MAX_ATTEMPTS):
        remaining = deadline - monotonic()
        if remaining <= 0:
            break
        candidate = resolve(excluded)
        if candidate is None:
            break
        source = source_id(candidate)
        if source in excluded:
            break
        started = monotonic()
        timer = asyncio.timeout(remaining)
        try:
            async with timer:
                result = await fetch(candidate)
        except asyncio.CancelledError:
            if not timer.expired():
                raise
            # A drained storage cancellation subclasses CancelledError. The
            # deadline still owns it even when timeout cannot translate it.
            result = Result(status="failed", limitations=["deadline"])
        except TimeoutError:
            result = Result(status="failed", limitations=["deadline"])
        except ProviderError as exc:
            code = str(exc)
            if code not in TRANSIENT_CODES:
                log.warning("datahub_execution_rejected", source=source)
                raise
            result = Result(status="failed", limitations=[code])
        code = failure_code(result)
        accepted = result.status in {"complete", "snapshot", "empty"} or (
            accept_partial and result.status == "partial"
        )
        attempts.append(
            {
                "source": source,
                "stage": "execution",
                "status": result.status,
                "failure_code": code,
                "quality_accepted": accepted,
                "duration_ms": max(0, round((monotonic() - started) * 1000)),
            }
        )
        result.attempted_sources = [*attempts]
        result.metadata = {**result.metadata, "quality_accepted": accepted}
        last = result, candidate
        log.info(
            "datahub_execution_attempt",
            source=source,
            status=result.status,
            quality_accepted=accepted,
            attempt=len(attempts),
        )
        if accepted or not allow_fallback or (result.status == "failed" and code is None):
            return last
        excluded = excluded | {source}
    if last is None:
        raise ProviderError("data_no_authorized_candidate")
    return last


CircuitState = Literal["closed", "open", "half_open"]


@dataclass
class _SlidingBreakerEntry:
    failures: deque[float] = field(default_factory=deque)
    state: CircuitState = "closed"
    open_until: float = 0.0
    in_flight_probes: int = 0
    total_failures: int = 0
    total_successes: int = 0
    last_failure_at: float | None = None
    last_success_at: float | None = None
    last_error: str | None = None
    updated_at: float = 0.0


class ProviderCircuitBreaker:
    """Thread-safe sliding-window circuit breaker (closed -> open -> half-open -> closed).

    Uses pure Python stdlib (`collections.deque`, `threading.RLock`, `time.monotonic`)
    with bounded state table size and structured logging.
    """

    def __init__(
        self,
        *,
        failure_threshold: int = 5,
        window_seconds: float = 60.0,
        cooldown_seconds: float = 30.0,
        half_open_max_probes: int = 1,
        max_entries: int = HEALTH_LIMIT,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if (
            type(failure_threshold) is not int
            or failure_threshold < 1
            or window_seconds <= 0
            or cooldown_seconds <= 0
            or type(half_open_max_probes) is not int
            or half_open_max_probes < 1
            or type(max_entries) is not int
            or max_entries < 1
        ):
            raise ValueError("circuit_breaker_policy_invalid")
        self.failure_threshold = failure_threshold
        self.window_seconds = float(window_seconds)
        self.cooldown_seconds = float(cooldown_seconds)
        self.half_open_max_probes = half_open_max_probes
        self.max_entries = max_entries
        self.clock = clock
        self._lock = RLock()
        self._entries: dict[str, _SlidingBreakerEntry] = {}

    @staticmethod
    def _make_key(provider: str, capability: str | None = None) -> str:
        prov = str(provider or "").strip()
        if not prov:
            raise ValueError("circuit_breaker_provider_required")
        cap = str(capability).strip() if capability is not None else ""
        return f"{prov}:{cap}" if cap else prov

    def _prune(self, entry: _SlidingBreakerEntry, now: float) -> None:
        cutoff = now - self.window_seconds
        while entry.failures and entry.failures[0] <= cutoff:
            entry.failures.popleft()

    def _effective_state(self, entry: _SlidingBreakerEntry, now: float) -> CircuitState:
        if entry.state == "open" and now >= entry.open_until:
            return "half_open"
        return entry.state

    def _get_or_create(self, key: str, now: float) -> _SlidingBreakerEntry | None:
        entry = self._entries.get(key)
        if entry is not None:
            return entry
        if len(self._entries) >= self.max_entries:
            idle_keys = [
                k
                for k, v in self._entries.items()
                if self._effective_state(v, now) == "closed" and v.in_flight_probes == 0
            ]
            if not idle_keys:
                return None
            oldest = min(idle_keys, key=lambda k: self._entries[k].updated_at)
            del self._entries[oldest]
        entry = _SlidingBreakerEntry(updated_at=now)
        self._entries[key] = entry
        return entry

    def state(self, provider: str, capability: str | None = None) -> CircuitState:
        key = self._make_key(provider, capability)
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return "closed"
            return self._effective_state(entry, self.clock())

    def allow_request(self, provider: str, capability: str | None = None) -> bool:
        """Non-mutating check whether a request or half-open probe is currently permitted."""
        key = self._make_key(provider, capability)
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                return True
            eff = self._effective_state(entry, self.clock())
            if eff == "closed":
                return True
            if eff == "half_open":
                return entry.in_flight_probes < self.half_open_max_probes
            return False

    def acquire(self, provider: str, capability: str | None = None) -> bool:
        """Atomically admit a call or raise `ProviderError('provider_busy')`.

        Returns True when the caller owns a half-open recovery probe slot, False otherwise.
        """
        key = self._make_key(provider, capability)
        with self._lock:
            now = self.clock()
            entry = self._get_or_create(key, now)
            if entry is None:
                return False
            self._prune(entry, now)
            eff = self._effective_state(entry, now)
            if eff == "open":
                raise ProviderError("provider_busy")
            if eff == "half_open":
                if entry.in_flight_probes >= self.half_open_max_probes:
                    raise ProviderError("provider_busy")
                entry.state = "half_open"
                entry.in_flight_probes += 1
                entry.updated_at = now
                return True
            entry.updated_at = now
            return False

    def record_success(self, provider: str, capability: str | None = None) -> None:
        key = self._make_key(provider, capability)
        with self._lock:
            now = self.clock()
            entry = self._get_or_create(key, now)
            if entry is None:
                return
            self._prune(entry, now)
            eff = self._effective_state(entry, now)
            entry.total_successes += 1
            entry.last_success_at = now
            entry.updated_at = now
            if eff == "half_open" or entry.state == "half_open":
                entry.in_flight_probes = max(0, entry.in_flight_probes - 1)
                entry.state = "closed"
                entry.open_until = 0.0
                entry.failures.clear()
                entry.last_error = None
                log.info("datahub_provider_circuit_recovered", key=key)

    def record_failure(
        self,
        provider: str,
        capability: str | None = None,
        *,
        code: str | None = None,
    ) -> None:
        key = self._make_key(provider, capability)
        with self._lock:
            now = self.clock()
            entry = self._get_or_create(key, now)
            if entry is None:
                return
            self._prune(entry, now)
            eff = self._effective_state(entry, now)
            entry.total_failures += 1
            entry.last_failure_at = now
            entry.updated_at = now
            if code is not None:
                entry.last_error = str(code)
            if eff == "half_open" or entry.state == "half_open":
                entry.in_flight_probes = max(0, entry.in_flight_probes - 1)
                entry.state = "open"
                entry.open_until = now + self.cooldown_seconds
                entry.failures.append(now)
                log.warning(
                    "datahub_provider_circuit_reopened",
                    key=key,
                    cooldown_seconds=self.cooldown_seconds,
                    error_code=entry.last_error,
                )
                return
            entry.failures.append(now)
            if len(entry.failures) >= self.failure_threshold:
                entry.state = "open"
                entry.open_until = now + self.cooldown_seconds
                log.warning(
                    "datahub_provider_circuit_opened",
                    key=key,
                    failures_in_window=len(entry.failures),
                    window_seconds=self.window_seconds,
                    cooldown_seconds=self.cooldown_seconds,
                    error_code=entry.last_error,
                )

    def reset(self, provider: str | None = None, capability: str | None = None) -> None:
        with self._lock:
            if provider is None:
                self._entries.clear()
                return
            key = self._make_key(provider, capability)
            self._entries.pop(key, None)

    def snapshot(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            now = self.clock()
            result: dict[str, dict[str, Any]] = {}
            for key, entry in self._entries.items():
                self._prune(entry, now)
                eff = self._effective_state(entry, now)
                rem = max(0.0, round(entry.open_until - now, 3)) if eff == "open" else 0.0
                available = eff == "closed" or (
                    eff == "half_open" and entry.in_flight_probes < self.half_open_max_probes
                )
                result[key] = {
                    "state": eff,
                    "available": available,
                    "failures_in_window": len(entry.failures),
                    "total_failures": entry.total_failures,
                    "total_successes": entry.total_successes,
                    "in_flight_probes": entry.in_flight_probes,
                    "open_until": entry.open_until,
                    "remaining_cooldown_seconds": rem,
                    "last_error": entry.last_error,
                }
            return result


class DataHubHitRateTracker:
    """Thread-safe FinOps telemetry tracking local lake hit rate vs upstream calls."""

    def __init__(self, *, max_keys: int = 512) -> None:
        if type(max_keys) is not int or max_keys < 1:
            raise ValueError("hit_rate_policy_invalid")
        self.max_keys = max_keys
        self._lock = RLock()
        self._local_hits = 0
        self._upstream_calls = 0
        self._by_capability: dict[str, list[int]] = {}
        self._by_source: dict[str, list[int]] = {}
        self._by_pair: dict[tuple[str, str], list[int]] = {}

    @staticmethod
    def _validate_count(count: int) -> int:
        if type(count) is not int or count < 1:
            raise ValueError("hit_rate_count_invalid")
        return count

    @staticmethod
    def _clean_label(value: str, default: str) -> str:
        text = str(value or "").strip()
        return text or default

    def _bump(
        self,
        bucket: dict[Any, list[int]],
        key: Any,
        *,
        slot: int,
        count: int,
    ) -> None:
        counts = bucket.get(key)
        if counts is None:
            if len(bucket) >= self.max_keys:
                return
            counts = [0, 0]
            bucket[key] = counts
        counts[slot] += count

    def record_local_hit(
        self,
        capability: str,
        source: str = "local_lake",
        *,
        count: int = 1,
    ) -> None:
        """Record one or more DataHub reads served directly from the local lake/cache."""
        inc = self._validate_count(count)
        cap = self._clean_label(capability, "unknown")
        src = self._clean_label(source, "local_lake")
        with self._lock:
            self._local_hits += inc
            self._bump(self._by_capability, cap, slot=0, count=inc)
            self._bump(self._by_source, src, slot=0, count=inc)
            self._bump(self._by_pair, (cap, src), slot=0, count=inc)

    def record_upstream_call(
        self,
        capability: str,
        source: str = "unknown",
        *,
        count: int = 1,
    ) -> None:
        """Record one or more DataHub calls routed to an external/commercial upstream source."""
        inc = self._validate_count(count)
        cap = self._clean_label(capability, "unknown")
        src = self._clean_label(source, "unknown")
        with self._lock:
            self._upstream_calls += inc
            self._bump(self._by_capability, cap, slot=1, count=inc)
            self._bump(self._by_source, src, slot=1, count=inc)
            self._bump(self._by_pair, (cap, src), slot=1, count=inc)

    @staticmethod
    def _metrics(local_hits: int, upstream_calls: int) -> dict[str, Any]:
        total = local_hits + upstream_calls
        rate = round(local_hits / total, 4) if total > 0 else 0.0
        return {
            "local_hits": local_hits,
            "upstream_calls": upstream_calls,
            "total_requests": total,
            "lake_hit_rate": rate,
        }

    def snapshot(self) -> dict[str, Any]:
        """Return an immutable-style FinOps snapshot of overall & per-capability/source hit rate."""
        with self._lock:
            summary = self._metrics(self._local_hits, self._upstream_calls)
            summary["by_capability"] = {
                cap: self._metrics(vals[0], vals[1])
                for cap, vals in sorted(self._by_capability.items())
            }
            summary["by_source"] = {
                src: self._metrics(vals[0], vals[1])
                for src, vals in sorted(self._by_source.items())
            }
            summary["by_capability_source"] = {
                f"{cap}:{src}": {
                    "capability": cap,
                    "source": src,
                    **self._metrics(vals[0], vals[1]),
                }
                for (cap, src), vals in sorted(self._by_pair.items())
            }
            return summary

    def reset(self) -> None:
        with self._lock:
            self._local_hits = 0
            self._upstream_calls = 0
            self._by_capability.clear()
            self._by_source.clear()
            self._by_pair.clear()
