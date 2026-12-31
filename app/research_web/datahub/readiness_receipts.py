"""Host-only binding for authorized facts and versioned validation history."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from threading import Lock
from typing import TYPE_CHECKING, Any

from core.observability import get_logger

from ..market_store import (
    DatasetIdentity,
    MarketStoreCancelled,
    MarketStoreError,
    MarketStoreService,
    StoreScope,
)
from ..market_store.models import day, hash_value, identifier, instant
from ..market_store.operation import checkpoint

if TYPE_CHECKING:
    from .readiness import EvidenceKey, ReadinessEvidence, ReadinessResult

log = get_logger(__name__)


@dataclass(frozen=True)
class RecordedValidation:
    """A trusted ledger entry. recorded_at is when the verdict became observable."""

    recorded_at: datetime
    evidence: ReadinessEvidence


def _utc(value: datetime) -> datetime:
    instant(value)
    return value.astimezone(UTC)


def _select(entries: tuple[RecordedValidation, ...], key: EvidenceKey, cutoff: datetime):
    if not isinstance(entries, tuple):
        raise MarketStoreError("invalid_receipt_history")
    visible: dict[datetime, tuple[tuple[Any, ...], ReadinessEvidence]] = {}
    for entry in entries:
        checkpoint()
        if not isinstance(entry, RecordedValidation):
            raise MarketStoreError("invalid_receipt")
        recorded = _utc(entry.recorded_at)
        if recorded > cutoff:
            continue
        proof = entry.evidence
        if proof.key != key or type(proof.accepted) is not bool:
            raise MarketStoreError("receipt_mismatch")
        if proof.validated_at is None:
            raise MarketStoreError("timezone_required")
        captured, validated = _utc(proof.captured_at), _utc(proof.validated_at)
        if not captured <= validated <= recorded:
            raise MarketStoreError("invalid_receipt_time")
        if proof.validation_ref is None or proof.ruleset is None:
            raise MarketStoreError("invalid_identity")
        for value in (proof.capture_ref, proof.validation_ref, proof.ruleset):
            identifier(value)
        # Normalize instants before comparing: equal local wall times can span a DST fold.
        identity = (
            captured,
            proof.capture_ref,
            validated,
            proof.validation_ref,
            proof.ruleset,
            proof.accepted,
        )
        if recorded in visible and visible[recorded][0] != identity:
            raise MarketStoreError("ambiguous_receipt")
        visible[recorded] = identity, proof
    if not visible:
        return None
    previous = None
    refs: dict[str, tuple[Any, ...]] = {}
    for recorded in sorted(visible):
        identity, proof = visible[recorded]
        if previous and (
            identity[:2] != previous[:2] or identity[2] <= previous[2] and identity != previous
        ):
            raise MarketStoreError("conflicting_receipt_history")
        assert proof.validation_ref is not None
        if refs.setdefault(proof.validation_ref, identity) != identity:
            raise MarketStoreError("reused_verdict_reference")
        previous = identity
    return visible[max(visible)][1]


class ReceiptHistory:
    """Process-local history owned by the Host validator, never an API input."""

    def __init__(self):
        self._lock = Lock()
        self._history: dict[EvidenceKey, tuple[RecordedValidation, ...]] = {}
        self._invalid: set[EvidenceKey] = set()

    def record(self, evidence: ReadinessEvidence) -> None:
        key = evidence.key
        with self._lock:
            now = datetime.now(UTC)
            entries = self._history.get(key, ())
            if key in self._invalid:
                raise MarketStoreError("invalid_receipt_history")
            candidate = (*entries, RecordedValidation(now, evidence))
            try:
                if entries and now < entries[-1].recorded_at:
                    raise MarketStoreError("receipt_clock_regressed")
                _select(candidate, key, now)
            except MarketStoreCancelled:
                raise
            except Exception:  # noqa: BLE001 - invalidate a suspect stream, including stale passes.
                self._invalid.add(key)
                log.warning("datahub_readiness_history_invalidated")
                raise MarketStoreError("invalid_receipt_history") from None
            self._history[key] = candidate

    def read(self, key: EvidenceKey, cutoff: datetime) -> tuple[RecordedValidation, ...]:
        limit = _utc(cutoff)
        with self._lock:
            if key in self._invalid:
                raise MarketStoreError("invalid_receipt_history")
            entries = self._history.get(key, ())
        return tuple(item for item in entries if item.recorded_at <= limit)


@dataclass(frozen=True, kw_only=True)
class BoundReadiness:
    """One authenticated Host binding. Never construct from tool arguments."""

    actor: str
    scope: StoreScope
    dataset: DatasetIdentity
    store: MarketStoreService
    authorize: Callable[[str, StoreScope, DatasetIdentity], bool]
    receipts: Callable[[EvidenceKey, datetime], tuple[RecordedValidation, ...]]

    def _check(self):
        try:
            if self.authorize(self.actor, self.scope, self.dataset) is True:
                return
        except MarketStoreCancelled:
            raise
        except Exception:  # noqa: BLE001 - never expose policy details.
            log.warning("datahub_readiness_policy_failed")
        raise MarketStoreError("warehouse_access_denied")

    @property
    def service(self) -> BoundReadiness:
        # Keep reads and policy rechecks behind the same Host binding.
        return self

    def require_read_access(self, actor: str, scope: StoreScope) -> None:
        if (
            type(actor) is not str
            or type(scope) is not StoreScope
            or actor != self.actor
            or scope != self.scope
        ):
            raise MarketStoreError("warehouse_access_denied")
        self._check()
        self.store.require_read_access(actor, scope)
        self._check()

    def read_range(
        self,
        actor: str,
        scope: StoreScope,
        dataset: DatasetIdentity,
        start: date,
        end: date,
        *,
        as_of: datetime,
    ) -> Any:
        if (actor, scope, dataset) != (self.actor, self.scope, self.dataset) or start != end:
            raise MarketStoreError("warehouse_access_denied")
        day(start)
        cutoff = _utc(as_of)
        self._check()
        result = self.store.read_range(actor, scope, dataset, start, end, as_of=cutoff)
        self._check()
        return result

    def lookup(self, key: EvidenceKey, cutoff: datetime) -> ReadinessEvidence | None:
        if (key.actor, key.scope_key, key.dataset_key) != (
            self.actor,
            self.scope.key,
            self.dataset.key,
        ):
            raise MarketStoreError("warehouse_access_denied")
        day(key.target_period)
        hash_value(key.version)
        cutoff = _utc(cutoff)
        self._check()
        try:
            result = _select(self.receipts(key, cutoff), key, cutoff)
        except MarketStoreCancelled:
            raise
        except Exception:  # noqa: BLE001 - no payload or backend errors in logs.
            log.warning("datahub_readiness_receipts_unavailable")
            raise MarketStoreError("invalid_receipt_history") from None
        self._check()
        return result

    def query(self, *, target_period: date, as_of: datetime) -> ReadinessResult:
        from .readiness import query_readiness

        return query_readiness(
            actor=self.actor,
            scope=self.scope,
            source_id=self.scope.source,
            dataset=self.dataset,
            target_period=target_period,
            as_of=as_of,
            reader=self,
        )


def bind_readiness(*, actor, scope, dataset, service, authorize, receipts) -> BoundReadiness:
    identifier(actor)
    if (
        not isinstance(scope, StoreScope)
        or scope.source.lower() == "auto"
        or not isinstance(dataset, DatasetIdentity)
        or not isinstance(service, MarketStoreService)
        or not callable(authorize)
        or not callable(receipts)
    ):
        raise MarketStoreError("invalid_readiness_binding")
    return BoundReadiness(
        actor=actor,
        scope=scope,
        dataset=dataset,
        store=service,
        authorize=authorize,
        receipts=receipts,
    )
