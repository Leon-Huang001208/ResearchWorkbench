"""Server-only exact numeric comparison of two independently sourced daily observations."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from core.observability import get_logger

from ..market_store import (
    DatasetIdentity,
    MarketStoreCancelled,
    MarketStoreError,
    RawOriginal,
    StoreScope,
)
from ..market_store.models import canonical, day, digest, identifier, instant
from ..market_store.operation import checkpoint

if TYPE_CHECKING:
    from .readiness_receipts import BoundReadiness, ReceiptHistory

log = get_logger(__name__)
_RULE = "independent-daily-numeric-v1"


@dataclass(frozen=True)
class Origin:
    """Resolved by the Host for the exact fact version, never by the query caller."""

    upstream: str
    revision: str
    captured_at: datetime
    original: RawOriginal


@dataclass(frozen=True)
class Comparison:
    version: str
    reference_version: str
    conflicts: tuple[str, ...]
    capture_ref: str
    captured_at: datetime
    validation_ref: str
    validated_at: datetime


def _observe(reader, period, cutoff, resolve):
    result = reader.service.read_range(
        reader.actor, reader.scope, reader.dataset, period, period, as_of=cutoff
    )
    facts = sorted(result.facts, key=lambda f: f.metric)
    if (
        result.as_of != cutoff
        or not result.pit_complete
        or not facts
        or [f.metric for f in facts] != sorted(reader.dataset.metrics)
    ):
        raise MarketStoreError("incomplete_observation")
    values = {}
    for fact in facts:
        checkpoint()
        if (
            fact.business_date != period
            or fact.period != "daily"
            or fact.dimensions
            or fact.available_at is None
            or fact.ingested_at > cutoff
            or type(fact.value) not in (int, float)
        ):
            raise MarketStoreError("invalid_observation")
        values[fact.metric] = Decimal(fact.value_json)
    version = digest(canonical([f.identity for f in facts]))
    try:
        origin = resolve(reader.actor, reader.scope, reader.dataset, period, version)
    except MarketStoreCancelled:
        raise
    except Exception:  # noqa: BLE001 - resolver messages may contain private source details.
        log.warning("datahub_comparison_origin_unavailable")
        raise MarketStoreError("missing_origin") from None
    if (
        not isinstance(origin, Origin)
        or not isinstance(origin.original, RawOriginal)
        or not origin.original.payload
    ):
        raise MarketStoreError("missing_origin")
    identifier(origin.upstream)
    identifier(origin.revision)
    instant(origin.captured_at)
    raw_hash = origin.original.sha256
    if any(f.raw_hash != raw_hash or origin.captured_at > f.ingested_at for f in facts):
        raise MarketStoreError("origin_mismatch")
    return version, values, origin


def compare_daily(
    primary: BoundReadiness, reference: BoundReadiness, *, target_period: date, resolve, authorize
) -> Comparison:
    """Both bindings and the canonical upstream/revision resolver belong to the Host."""
    day(target_period)
    checkpoint()
    identifier(primary.actor)
    if (
        primary.actor != reference.actor
        or not isinstance(primary.dataset, DatasetIdentity)
        or primary.dataset != reference.dataset
        or primary.dataset.frequency != "daily"
        or not all(isinstance(r.scope, StoreScope) for r in (primary, reference))
        or primary.scope.source.strip().casefold() == reference.scope.source.strip().casefold()
        or any(r.scope.source.strip().casefold() == "auto" for r in (primary, reference))
    ):
        raise MarketStoreError("incomparable_observations")

    def check():
        for r in (primary, reference):
            try:
                permitted = authorize(r.actor, r.scope, r.dataset) is True
            except MarketStoreCancelled:
                raise
            except Exception:  # noqa: BLE001 - deny without disclosing credentials.
                log.warning("datahub_comparison_policy_failed")
                permitted = False
            if not permitted:
                raise MarketStoreError("warehouse_access_denied")
        checkpoint()

    check()
    cutoff = datetime.now(UTC)
    version, left, a = _observe(primary, target_period, cutoff, resolve)
    other, right, b = _observe(reference, target_period, cutoff, resolve)
    check()
    roots = [x.upstream.strip().casefold() for x in (a, b)]
    if (
        roots[0] == roots[1]
        or any(x in {"auto", "unknown", "unverified", "none"} for x in roots)
        or a.original.sha256 == b.original.sha256
        or a.revision != b.revision
        or a.revision.strip().casefold() in {"unknown", "none", "unverified"}
    ):
        raise MarketStoreError("independent_revision_evidence_required")
    conflicts = tuple(k for k in left if left[k] != right[k])
    validated = datetime.now(UTC)
    if validated < cutoff:
        raise MarketStoreError("validation_clock_regressed")
    ref = digest(
        canonical(
            [
                _RULE,
                primary.actor,
                primary.scope.key,
                reference.scope.key,
                primary.dataset.key,
                target_period.isoformat(),
                version,
                other,
                roots,
                a.revision,
                validated.isoformat(),
                conflicts,
            ]
        )
    )
    return Comparison(version, other, conflicts, a.original.sha256, a.captured_at, ref, validated)


def validate_daily(
    primary: BoundReadiness,
    reference: BoundReadiness,
    *,
    target_period: date,
    resolve,
    authorize,
    history: ReceiptHistory,
) -> Comparison:
    """Record comparable results only. A conflict writes a negative verdict for this version."""
    from .readiness import EvidenceKey, ReadinessEvidence

    result = compare_daily(
        primary, reference, target_period=target_period, resolve=resolve, authorize=authorize
    )
    key = EvidenceKey(
        primary.actor, primary.scope.key, primary.dataset.key, target_period, result.version
    )
    checkpoint()
    history.record(
        ReadinessEvidence(
            key,
            result.captured_at,
            result.capture_ref,
            result.validated_at,
            result.validation_ref,
            _RULE,
            not result.conflicts,
        )
    )
    log.info("datahub_daily_comparison_recorded", conflict_count=len(result.conflicts))
    return result
