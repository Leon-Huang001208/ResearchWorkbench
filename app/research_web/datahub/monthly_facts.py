"""Read-only monthly facts bound to the exact revision verified by DataHub."""

from collections.abc import Callable
from datetime import UTC, date, datetime

from core.observability import get_logger

from ..market_store import MarketStoreCancelled, MarketStoreError
from ..market_store.models import canonical, digest
from .readiness import EvidenceKey, query_readiness
from .readiness_receipts import BoundReadiness

log = get_logger(__name__)

# Propagate cancellation, including its operation outcome, across the facade.
ReadCancelled = MarketStoreCancelled


def _authorize(reader, owner):
    if (
        not isinstance(reader, BoundReadiness)
        or reader.actor != owner
        or reader.scope.owner_id != owner
    ):
        raise MarketStoreError("warehouse_access_denied")
    reader.service.require_read_access(owner, reader.scope)


def authorized_identity(reader: BoundReadiness, owner: str, target_market: str | None):
    """Recheck the active entitlement before returning a snapshot identity."""
    _authorize(reader, owner)
    if target_market is not None and reader.dataset.asset != target_market:
        raise MarketStoreError("warehouse_access_denied")
    return reader.scope.key, reader.dataset.key


def _blocked(reason):
    return {"status": "blocked", "reason": reason}


def _read(reader, field, target, cutoff):
    actor, scope, dataset = reader.actor, reader.scope, reader.dataset
    if dataset.frequency != "monthly" or field not in dataset.metrics:
        return {
            **_blocked(
                "frequency_mismatch" if dataset.frequency != "monthly" else "metric_missing"
            ),
            "available_frequency": dataset.frequency,
        }
    ready = query_readiness(
        actor=actor,
        scope=scope,
        source_id=scope.source,
        dataset=dataset,
        target_period=target,
        as_of=cutoff,
        reader=reader,
    )
    if ready.status != "ready":
        return {"status": ready.status, "reason": ready.reason}
    result = reader.service.read_range(actor, scope, dataset, target, target, as_of=cutoff)
    reader.service.require_read_access(actor, scope)
    if result.as_of != cutoff or not result.pit_complete:
        return _blocked("unverified_cutoff")
    facts = sorted(result.facts, key=lambda f: f.metric)
    if [f.metric for f in facts] != sorted(dataset.metrics) or any(
        f.business_date != target
        or f.period != dataset.frequency
        or f.dimensions
        or f.available_at is None
        or not f.available_at <= f.ingested_at <= cutoff
        for f in facts
    ):
        return _blocked("unexpected_fact")
    version = digest(canonical([f.identity for f in facts]))
    if version != ready.version:
        return _blocked("revision_changed")
    key = EvidenceKey(actor, scope.key, dataset.key, target, version)
    proof = reader.lookup(key, cutoff)
    reader.service.require_read_access(actor, scope)
    if (
        not proof
        or proof.key != key
        or proof.accepted is not True
        or not proof.ruleset
        or not proof.validation_ref
        or not proof.capture_ref
        or tuple(dict.fromkeys((proof.capture_ref, proof.validation_ref))) != ready.evidence_refs
        or not ready.known_at
        or not ready.ready_at
        or ready.known_at != max(proof.captured_at, *(f.ingested_at for f in facts))
        or ready.ready_at != proof.validated_at
        or not ready.known_at <= ready.ready_at <= cutoff
    ):
        return _blocked("evidence_mismatch")
    fact = next(f for f in facts if f.metric == field)
    return {
        "status": "ready",
        "value": fact.value,
        "reason": ready.reason,
        "version": version,
        "source_version": fact.source_version,
        "source_id": scope.source,
        "market": dataset.asset,
        "available_at": fact.available_at.isoformat(),
        "ingested_at": fact.ingested_at.isoformat(),
        "known_at": ready.known_at.isoformat(),
        "ready_at": ready.ready_at.isoformat(),
        "visible_at": ready.ready_at.isoformat(),
        "evidence_refs": list(ready.evidence_refs),
    }


def read_monthly_fact(
    resolve: Callable[[], BoundReadiness | None],
    owner: str,
    field: str,
    target: date,
    as_of: datetime,
    *,
    target_market: str | None = None,
) -> dict:
    """Resolve the current Host grant and return only an independently verified fact."""
    try:
        if as_of.utcoffset() is None or as_of.astimezone(UTC).date() != target:
            return _blocked("unverified_cutoff")
        reader = resolve()
        if reader is None:
            return _blocked("missing_target_binding" if target_market else "missing_binding")
        _authorize(reader, owner)
        if target_market is not None and reader.dataset.asset != target_market:
            return _blocked("identity_mismatch")
        point = _read(reader, field, target, as_of.astimezone(UTC))
        reader.service.require_read_access(owner, reader.scope)
        # Missing-period diagnostics contain no fact. Keep them replayable even
        # after the user installs the correct binding for a fresh attempt.
        if point["status"] != "ready":
            return point
        return {
            **point,
            "available_frequency": reader.dataset.frequency,
            "scope_key": reader.scope.key,
            "dataset_key": reader.dataset.key,
        }
    except MarketStoreCancelled:
        raise
    except MarketStoreError:
        log.warning("datahub_monthly_binding_denied")
        return _blocked("access_denied")
    except Exception:  # noqa: BLE001 - never put adapter payloads in logs or user records.
        log.warning("datahub_monthly_reader_failed")
        return _blocked("reader_failed")
