"""Read-only monthly facts bound to the exact revision verified by DataHub."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from math import isfinite
from typing import Any, Literal

from core.observability import get_logger

from ..market_store import MarketStoreCancelled, MarketStoreError
from ..market_store.models import canonical, day, digest, identifier, instant
from .readiness import EvidenceKey, query_readiness
from .readiness_receipts import BoundReadiness

log = get_logger(__name__)

# Propagate cancellation, including its operation outcome, across the facade.
ReadCancelled = MarketStoreCancelled

PROVENANCE_MODES = ("realtime_captured", "historical_vintage")
REALTIME_CAPTURED_RULESET = "monthly-realtime-v1"
HISTORICAL_VINTAGE_RULESET = "historical-vintage-v1"
VINTAGE_GRADES = (
    "realtime_captured",
    "immutable_exchange_close",
    "official_vintage_archive",
    "post_hoc_export_unverified",
)
HISTORICAL_VINTAGE_GRADES = (
    "immutable_exchange_close",
    "official_vintage_archive",
    "post_hoc_export_unverified",
)


@dataclass(frozen=True)
class MonthlyProvenance:
    """Trusted provenance receipt for a monthly fact revision.

    ingested_at, captured_at, validated_at and recorded_at always retain true
    capture/validation timestamps and are never backdated or spoofed.
    """

    key: EvidenceKey
    provenance_mode: Literal["realtime_captured", "historical_vintage"]
    vintage_grade: str
    source_origin: str
    observed_trading_date: date
    available_at: datetime
    ingested_at: datetime
    captured_at: datetime
    validated_at: datetime
    recorded_at: datetime
    capture_ref: str
    validation_ref: str
    ruleset: str
    accepted: bool
    post_hoc_export_unverified: bool = False
    post_hoc_acknowledged: bool = False
    acknowledgement_reason: str = ""


@dataclass(frozen=True, kw_only=True)
class MonthlyReadinessBinding(BoundReadiness):
    """BoundReadiness extension carrying explicit monthly provenance policy."""

    provenance_mode: Literal["realtime_captured", "historical_vintage"] = "realtime_captured"
    provenance_lookup: Callable[[EvidenceKey, datetime], MonthlyProvenance | None] | None = None
    realtime_provenance_lookup: (
        Callable[[EvidenceKey, datetime], MonthlyProvenance | None] | None
    ) = None
    allow_post_hoc_acknowledged: bool = False
    monthly_store: Any | None = None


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


def _blocked(reason: str, **extra) -> dict:
    return {"status": "blocked", "reason": reason, **extra}


def _utc(value: datetime) -> datetime:
    instant(value)
    return value.astimezone(UTC)


def _scalar_value(value: Any) -> bool:
    if isinstance(value, bool) or value is None or isinstance(value, (list, dict)):
        return False
    if isinstance(value, (int, float)):
        return isfinite(value) and -1e308 < value < 1e308
    return isinstance(value, str) and bool(value.strip())


def _read_realtime(reader, field, target, cutoff):
    actor, scope, dataset = reader.actor, reader.scope, reader.dataset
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
    point = {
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
    if isinstance(reader, MonthlyReadinessBinding):
        point["provenance_mode"] = "realtime_captured"
        rt_lookup = reader.realtime_provenance_lookup
        if callable(rt_lookup):
            prov = rt_lookup(key, cutoff)
            reader.service.require_read_access(actor, scope)
            if (
                isinstance(prov, MonthlyProvenance)
                and prov.key == key
                and prov.provenance_mode == "realtime_captured"
                and prov.validation_ref == proof.validation_ref
                and _utc(prov.recorded_at) <= cutoff
            ):
                point["vintage_grade"] = prov.vintage_grade
                point["source_origin"] = prov.source_origin
                point["observed_trading_date"] = prov.observed_trading_date.isoformat()
                point["recorded_at"] = _utc(prov.recorded_at).isoformat()
                point["post_hoc_export_unverified"] = False
    return point


def _read_historical_vintage(
    reader: MonthlyReadinessBinding, field: str, target: date, cutoff: datetime
):
    actor, scope, dataset = reader.actor, reader.scope, reader.dataset
    if scope.source.strip().casefold() == "auto":
        return _blocked("source_mismatch")
    lookup = reader.provenance_lookup
    if not callable(lookup):
        return _blocked("missing_evidence", provenance_mode="historical_vintage")
    result = reader.service.read_range(actor, scope, dataset, target, target, as_of=cutoff)
    reader.service.require_read_access(actor, scope)
    if result.as_of != cutoff or not result.pit_complete:
        return _blocked("unverified_cutoff", provenance_mode="historical_vintage")
    facts = sorted(result.facts, key=lambda f: f.metric)
    if not facts:
        return {
            "status": "pending",
            "reason": "incomplete_period",
            "available_frequency": dataset.frequency,
            "market": dataset.asset,
            "provenance_mode": "historical_vintage",
        }
    if [f.metric for f in facts] != sorted(dataset.metrics) or any(
        f.business_date != target
        or f.period != dataset.frequency
        or f.dimensions
        or f.available_at is None
        or not _scalar_value(f.value)
        or not f.available_at <= cutoff
        or not f.available_at <= f.ingested_at
        for f in facts
    ):
        return _blocked("unexpected_fact", provenance_mode="historical_vintage")
    version = digest(canonical([f.identity for f in facts]))
    key = EvidenceKey(actor, scope.key, dataset.key, target, version)
    prov = lookup(key, cutoff)
    reader.service.require_read_access(actor, scope)
    if not isinstance(prov, MonthlyProvenance):
        return _blocked("missing_evidence", provenance_mode="historical_vintage")
    if prov.key != key or prov.accepted is not True:
        return _blocked("evidence_mismatch", provenance_mode="historical_vintage")
    if prov.provenance_mode != "historical_vintage" or prov.ruleset != HISTORICAL_VINTAGE_RULESET:
        return _blocked("invalid_validation", provenance_mode="historical_vintage")
    if prov.vintage_grade not in HISTORICAL_VINTAGE_GRADES:
        return _blocked("invalid_validation", provenance_mode="historical_vintage")
    if not isinstance(prov.source_origin, str) or not prov.source_origin.strip():
        return _blocked("incomplete_validation", provenance_mode="historical_vintage")
    try:
        identifier(prov.capture_ref)
        identifier(prov.validation_ref)
        identifier(prov.ruleset)
        day(prov.observed_trading_date)
        available_at = _utc(prov.available_at)
        ingested_at = _utc(prov.ingested_at)
        captured_at = _utc(prov.captured_at)
        validated_at = _utc(prov.validated_at)
        recorded_at = _utc(prov.recorded_at)
    except MarketStoreError:
        return _blocked("evidence_mismatch", provenance_mode="historical_vintage")

    # Observed trading date must belong to the exact same calendar month and not
    # exceed calendar month_end(period) (no prior-month forward-fill).
    if (
        prov.observed_trading_date > target
        or prov.observed_trading_date.year != target.year
        or prov.observed_trading_date.month != target.month
    ):
        return _blocked("observed_date_out_of_period", provenance_mode="historical_vintage")
    if available_at > cutoff or available_at.date() < prov.observed_trading_date:
        return _blocked("unverified_cutoff", provenance_mode="historical_vintage")

    fact = next(f for f in facts if f.metric == field)
    if fact.available_at != available_at or fact.ingested_at != ingested_at:
        return _blocked("evidence_mismatch", provenance_mode="historical_vintage")

    known_at = max(captured_at, *(f.ingested_at for f in facts))
    if not (available_at <= ingested_at <= known_at <= validated_at <= recorded_at):
        return _blocked("evidence_mismatch", provenance_mode="historical_vintage")

    is_post_hoc = bool(
        prov.post_hoc_export_unverified or prov.vintage_grade == "post_hoc_export_unverified"
    )
    acknowledged = bool(
        is_post_hoc
        and prov.post_hoc_acknowledged is True
        and isinstance(prov.acknowledgement_reason, str)
        and bool(prov.acknowledgement_reason.strip())
        and reader.allow_post_hoc_acknowledged is True
    )
    if is_post_hoc and not acknowledged:
        return _blocked(
            "post_hoc_export_unverified",
            available_frequency=dataset.frequency,
            market=dataset.asset,
            source_id=scope.source,
            provenance_mode="historical_vintage",
            vintage_grade=prov.vintage_grade,
            source_origin=prov.source_origin.strip(),
            observed_trading_date=prov.observed_trading_date.isoformat(),
            post_hoc_export_unverified=True,
            post_hoc_acknowledged=False,
        )

    refs = list(dict.fromkeys((prov.capture_ref, prov.validation_ref)))
    result_point = {
        "status": "ready",
        "value": fact.value,
        "reason": "verified_historical_vintage",
        "version": version,
        "source_version": fact.source_version,
        "source_id": scope.source,
        "market": dataset.asset,
        "available_at": available_at.isoformat(),
        "ingested_at": ingested_at.isoformat(),
        "known_at": known_at.isoformat(),
        "ready_at": validated_at.isoformat(),
        "recorded_at": recorded_at.isoformat(),
        "visible_at": available_at.isoformat(),
        "observed_trading_date": prov.observed_trading_date.isoformat(),
        "provenance_mode": "historical_vintage",
        "vintage_grade": prov.vintage_grade,
        "source_origin": prov.source_origin.strip(),
        "post_hoc_export_unverified": is_post_hoc,
        "post_hoc_acknowledged": acknowledged,
        "evidence_refs": refs,
    }
    if acknowledged:
        result_point["acknowledgement_reason"] = prov.acknowledgement_reason.strip()
    return result_point


def _has_historical_vintage_receipt(
    reader: MonthlyReadinessBinding, target: date, cutoff: datetime
) -> bool:
    lookup = reader.provenance_lookup
    if not callable(lookup):
        return False
    result = reader.service.read_range(
        reader.actor, reader.scope, reader.dataset, target, target, as_of=cutoff
    )
    reader.service.require_read_access(reader.actor, reader.scope)
    facts = sorted(result.facts, key=lambda f: f.metric)
    if not facts or [f.metric for f in facts] != sorted(reader.dataset.metrics):
        return False
    version = digest(canonical([f.identity for f in facts]))
    key = EvidenceKey(reader.actor, reader.scope.key, reader.dataset.key, target, version)
    prov = lookup(key, cutoff)
    return isinstance(prov, MonthlyProvenance) and prov.provenance_mode == "historical_vintage"


def _read(reader, field, target, cutoff, *, require_realtime: bool = False):
    dataset = reader.dataset
    if dataset.frequency != "monthly" or field not in dataset.metrics:
        return {
            **_blocked(
                "frequency_mismatch" if dataset.frequency != "monthly" else "metric_missing"
            ),
            "available_frequency": dataset.frequency,
        }
    mode = getattr(reader, "provenance_mode", "realtime_captured")
    if mode not in PROVENANCE_MODES:
        return _blocked("invalid_provenance_mode", available_frequency=dataset.frequency)

    # Always attempt strict realtime_captured first. A genuine realtime capture
    # with ingested_at <= cutoff satisfies both historical and forward M6 checks.
    realtime = _read_realtime(reader, field, target, cutoff)
    if realtime["status"] == "ready":
        return realtime

    if require_realtime:
        if isinstance(reader, MonthlyReadinessBinding) and _has_historical_vintage_receipt(
            reader, target, cutoff
        ):
            return _blocked(
                "realtime_capture_required",
                available_frequency=dataset.frequency,
                market=dataset.asset,
                provenance_mode="historical_vintage",
            )
        return realtime

    if mode == "historical_vintage" and isinstance(reader, MonthlyReadinessBinding):
        return _read_historical_vintage(reader, field, target, cutoff)

    return realtime


def read_monthly_fact(
    resolve: Callable[[], BoundReadiness | None],
    owner: str,
    field: str,
    target: date,
    as_of: datetime,
    *,
    target_market: str | None = None,
    require_realtime: bool = False,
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
        point = _read(
            reader,
            field,
            target,
            as_of.astimezone(UTC),
            require_realtime=require_realtime,
        )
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
