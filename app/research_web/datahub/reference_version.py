"""Bind independent daily receipts to the reference observed at issuance."""

from dataclasses import dataclass, replace
from datetime import UTC

from core.observability import get_logger

from ..market_store import MarketStoreCancelled, MarketStoreError
from ..market_store.models import canonical, day, digest, hash_value, instant
from ..market_store.operation import checkpoint
from .readiness import EvidenceKey, ReadinessEvidence

log = get_logger(__name__)
_RULE = "independent-daily-numeric-v1"


@dataclass(frozen=True)
class ReferenceRecord:
    evidence: ReadinessEvidence
    scope_key: str
    version: str


def _check_pair(primary, reference):
    sources = {r.scope.source.strip().casefold() for r in (primary, reference)}
    if (
        primary.actor != reference.actor
        or primary.dataset != reference.dataset
        or primary.dataset.frequency != "daily"
        or len(sources) != 2
        or "auto" in sources
    ):
        raise MarketStoreError("invalid_reference_pair")


def reference_record(primary, reference, target_period, comparison) -> ReferenceRecord:
    """Host only. Save the exact validate_daily result with its original arguments."""
    _check_pair(primary, reference)
    day(target_period)
    for value in (
        comparison.version,
        comparison.reference_version,
        comparison.validation_ref,
        comparison.capture_ref,
    ):
        hash_value(value)
    key = EvidenceKey(
        primary.actor, primary.scope.key, primary.dataset.key, target_period, comparison.version
    )
    proof = ReadinessEvidence(
        key,
        comparison.captured_at,
        comparison.capture_ref,
        comparison.validated_at,
        comparison.validation_ref,
        _RULE,
        not comparison.conflicts,
    )
    return ReferenceRecord(proof, reference.scope.key, comparison.reference_version)


def _verify_reference(reference, key, cutoff, record):
    period = key.target_period
    result = reference.read_range(
        reference.actor, reference.scope, reference.dataset, period, period, as_of=cutoff
    )
    checkpoint()
    reference.require_read_access(reference.actor, reference.scope)
    checkpoint()
    facts = sorted(result.facts, key=lambda f: f.metric)
    if (
        result.as_of != cutoff
        or not result.pit_complete
        or not facts
        or [f.metric for f in facts] != sorted(reference.dataset.metrics)
        or any(
            f.business_date != period
            or f.period != "daily"
            or f.dimensions
            or f.available_at is None
            or f.ingested_at > cutoff
            or type(f.value) not in (int, float)
            for f in facts
        )
        or digest(canonical([f.identity for f in facts])) != record.version
    ):
        raise MarketStoreError("reference_version_mismatch")


def bind_reference(primary, reference, *, resolve, generation):
    """Wrap a protected BoundReadiness. Host epoch covers both grants and snapshot changes."""
    _check_pair(primary, reference)
    if not callable(resolve) or not callable(generation):
        raise MarketStoreError("invalid_reference_binding")

    def epoch():
        checkpoint()
        try:
            value = generation()
            checkpoint()
            if type(value) is int and value >= 0:
                return value
        except MarketStoreCancelled:
            raise
        except Exception:  # noqa: BLE001 - discard private adapter details.
            checkpoint()
        raise MarketStoreError("warehouse_access_denied")

    initial = epoch()

    def authorize(actor, scope, dataset):
        if (actor, scope, dataset) != (
            primary.actor,
            primary.scope,
            primary.dataset,
        ) or epoch() != initial:
            return False
        try:
            if primary.authorize(actor, scope, dataset) is not True:
                return False
            checkpoint()
            reference.require_read_access(reference.actor, reference.scope)
            return epoch() == initial
        finally:
            checkpoint()

    def receipts(key, cutoff):
        try:
            if epoch() != initial:
                raise ValueError
            entries = primary.receipts(key, cutoff)
            if epoch() != initial or not isinstance(entries, tuple):
                raise TypeError
            latest = None
            for item in entries:
                checkpoint()
                instant(item.recorded_at)
                recorded = item.recorded_at.astimezone(UTC)
                if recorded <= cutoff and (
                    latest is None or recorded > latest.recorded_at.astimezone(UTC)
                ):
                    latest = item
            if latest is None:
                return entries
            proof = latest.evidence
            if proof.key != key or proof.ruleset != _RULE or proof.accepted is not True:
                raise ValueError
            hash_value(proof.validation_ref)
            record = resolve(proof.validation_ref)
            checkpoint()
            if (
                not isinstance(record, ReferenceRecord)
                or record.evidence != proof
                or record.scope_key != reference.scope.key
                or not authorize(primary.actor, primary.scope, primary.dataset)
            ):
                raise ValueError
            _verify_reference(reference, key, cutoff, record)
            if epoch() != initial:
                raise ValueError
            # Preserve the complete stream for the binding's conflict and time checks.
            return entries
        except MarketStoreCancelled:
            raise
        except Exception:  # noqa: BLE001 - never log authorization or receipt payloads.
            checkpoint()
            log.warning("datahub_reference_unavailable")
            raise MarketStoreError("invalid_reference_receipt") from None

    return replace(primary, authorize=authorize, receipts=receipts)
