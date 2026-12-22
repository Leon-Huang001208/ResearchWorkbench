"""Bounded execution attempts; authorization and equivalence remain resolver-owned."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Awaitable, Callable
from threading import RLock
from typing import TypeVar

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
