"""Check a scheduled data dependency without emitting events or admitting runs."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Literal, Protocol

from core.observability import get_logger

from ..market_store import MarketStoreCancelled
from ..market_store.models import (
    DatasetIdentity,
    StoreScope,
    canonical,
    day,
    digest,
    hash_value,
    instant,
)

log = get_logger(__name__)
Status = Literal["ready", "pending", "blocked"]


class ReadinessSnapshot(Protocol):
    """Structural view of the frozen result supplied by DataHub."""

    @property
    def status(self) -> Status: ...
    @property
    def reason(self) -> str: ...
    @property
    def known_at(self) -> datetime | None: ...
    @property
    def ready_at(self) -> datetime | None: ...
    @property
    def version(self) -> str | None: ...
    @property
    def evidence_refs(self) -> tuple[str, ...]: ...


@dataclass(frozen=True)
class ReadinessDecision:
    status: Status
    reason: str
    known_at: datetime | None = None
    ready_at: datetime | None = None
    version: str | None = None
    evidence_refs: tuple[str, ...] = ()
    fact_id: str | None = None

    def request_id(self, definition_version: int) -> str:
        """AutomationService.run additionally namespaces requests by automation ID."""
        if self.status != "ready" or not self.fact_id:
            raise ValueError("dependency_not_ready")
        if type(definition_version) is not int or definition_version < 1:
            raise ValueError("invalid_definition_version")
        return digest(canonical(["readiness", self.fact_id, definition_version]))


def _utc(value: datetime) -> datetime:
    instant(value)
    return value.astimezone(UTC)


def _present(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def check_readiness(
    *,
    actor: str,
    scope: StoreScope,
    source_id: str,
    dataset: DatasetIdentity,
    target_period: date,
    as_of: datetime,
    deadline: datetime,
    reader: object,
    query_readiness: Callable[..., ReadinessSnapshot],
) -> ReadinessDecision:
    """Use server-injected DataHub query and reader afresh on every eligible tick."""
    day(target_period)
    now, limit = _utc(as_of), _utc(deadline)
    if now > limit:
        return ReadinessDecision("blocked", "deadline_exceeded")
    if not _present(actor) or not _present(source_id) or reader is None:
        return ReadinessDecision("blocked", "missing_authority")
    try:
        result = query_readiness(
            actor=actor,
            scope=scope,
            source_id=source_id,
            dataset=dataset,
            target_period=target_period,
            as_of=now,
            reader=reader,
        )
    except MarketStoreCancelled:
        raise
    except (OSError, RuntimeError, ValueError, TypeError, LookupError):
        log.warning("Automation readiness query failed")
        return ReadinessDecision("blocked", "query_failed")
    try:
        status, reason = result.status, result.reason
        known = _utc(result.known_at) if result.known_at is not None else None
        ready, version, refs = result.ready_at, result.version, result.evidence_refs
        if (
            not _present(reason)
            or (known is not None and known > now)
            or not isinstance(refs, tuple)
        ):
            raise ValueError
        if status in ("pending", "blocked"):
            if ready is not None or version is not None or refs:
                raise ValueError
            if status == "pending" and now == limit:
                return ReadinessDecision("blocked", "deadline_exceeded", known)
            return ReadinessDecision(status, reason, known)
        if status != "ready" or known is None or ready is None or version is None:
            raise ValueError
        ready = _utc(ready)
        hash_value(version)
        if (
            not known <= ready <= now
            or not refs
            or not all(map(_present, refs))
            or len(set(refs)) != len(refs)
        ):
            raise ValueError
        fact_id = digest(
            canonical(
                [actor, scope.key, source_id, dataset.key, target_period.isoformat(), version]
            )
        )
        return ReadinessDecision("ready", reason, known, ready, version, refs, fact_id)
    except (AttributeError, TypeError, ValueError, OverflowError):
        log.warning("Invalid Automation readiness evidence")
        return ReadinessDecision("blocked", "invalid_evidence")
