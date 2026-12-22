"""Read-only, single-period readiness for authenticated Host callers.

The Host supplies both the authorized store and a trusted evidence lookup.
Never deserialize either from a request or infer validation from a schedule.
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime
from typing import Literal

from core.observability import get_logger

from ..market_store import (
    DatasetIdentity,
    MarketStoreCancelled,
    MarketStoreError,
    MarketStoreService,
    StoreScope,
)
from ..market_store.models import canonical, day, digest, identifier, instant
from ..market_store.operation import checkpoint

log = get_logger(__name__)


@dataclass(frozen=True)
class ReadinessResult:
    status: Literal["ready", "pending", "blocked"]
    reason: str
    known_at: datetime | None = None
    ready_at: datetime | None = None
    version: str | None = None
    evidence_refs: tuple[str, ...] = ()


@dataclass(frozen=True)
class EvidenceKey:
    actor: str
    scope_key: str
    dataset_key: str
    target_period: date
    version: str


@dataclass(frozen=True)
class ReadinessEvidence:
    """Trusted receipt for the complete metric set, including its original capture."""

    key: EvidenceKey
    captured_at: datetime
    capture_ref: str
    validated_at: datetime | None
    validation_ref: str | None
    ruleset: str | None
    accepted: bool | None


@dataclass(frozen=True)
class ReadinessReader:
    service: MarketStoreService
    lookup: Callable[[EvidenceKey, datetime], ReadinessEvidence | None]


def query_readiness(
    *,
    actor: str,
    scope: StoreScope,
    source_id: str,
    dataset: DatasetIdentity,
    target_period: date,
    as_of: datetime,
    reader: ReadinessReader,
) -> ReadinessResult:
    """Read one scalar per declared metric. Never fetch, refresh or fall back."""
    try:
        checkpoint()
        identifier(actor)
        day(target_period)
        instant(as_of)
        cutoff = as_of.astimezone(UTC)
        if source_id != scope.source or source_id.lower() == "auto":
            return ReadinessResult("blocked", "source_mismatch")
        result = reader.service.read_range(
            actor, scope, dataset, target_period, target_period, as_of=cutoff
        )
        checkpoint()
        reader.service.require_read_access(actor, scope)
        checkpoint()
        if result.as_of != cutoff or not result.pit_complete:
            return ReadinessResult("blocked", "unverified_cutoff")
        facts = sorted(result.facts, key=lambda fact: fact.metric)
        if any(
            f.business_date != target_period
            or f.period != dataset.frequency
            or f.dimensions
            or isinstance(f.value, (list, dict))
            or f.metric not in dataset.metrics
            for f in facts
        ) or len({f.metric for f in facts}) != len(facts):
            return ReadinessResult("blocked", "unexpected_fact")
        if len(facts) != len(dataset.metrics) or any(
            f.available_at is None
            or f.ingested_at > cutoff
            or f.value is None
            or (isinstance(f.value, str) and not f.value.strip())
            for f in facts
        ):
            return ReadinessResult("pending", "incomplete_period")
        # Fact enforces available_at <= ingested_at. The latter is only a lower bound.
        version = digest(canonical([f.identity for f in facts]))
        key = EvidenceKey(actor, scope.key, dataset.key, target_period, version)
        proof = reader.lookup(key, cutoff)
        checkpoint()
        reader.service.require_read_access(actor, scope)
        checkpoint()
        if proof is None:
            return ReadinessResult("blocked", "missing_evidence")
        if proof.key != key:
            return ReadinessResult("blocked", "evidence_mismatch")
        instant(proof.captured_at)
        identifier(proof.capture_ref)
        known = max(proof.captured_at.astimezone(UTC), *(f.ingested_at for f in facts))
        if known > cutoff:
            return ReadinessResult("pending", "not_yet_known")
        if proof.validated_at is None:
            if proof.accepted is not None:
                return ReadinessResult("blocked", "undated_verdict", known)
            return ReadinessResult("pending", "awaiting_validation", known)
        instant(proof.validated_at)
        validated = proof.validated_at.astimezone(UTC)
        if validated > cutoff:
            return ReadinessResult("pending", "awaiting_validation", known)
        if validated < known or proof.accepted is not True:
            return ReadinessResult("blocked", "invalid_validation", known)
        if not proof.validation_ref or not proof.ruleset:
            return ReadinessResult("blocked", "incomplete_validation", known)
        identifier(proof.validation_ref)
        identifier(proof.ruleset)
        refs = tuple(dict.fromkeys((proof.capture_ref, proof.validation_ref)))
        return ReadinessResult("ready", "verified", known, validated, version, refs)
    except MarketStoreCancelled:
        raise
    except MarketStoreError as exc:
        reason = (
            "access_denied"
            if str(exc) == "warehouse_access_denied"
            else "invalid_evidence_or_request"
        )
        log.warning("datahub_readiness_blocked", reason=reason)
        return ReadinessResult("blocked", reason)
    except Exception:  # noqa: BLE001 - trusted adapters can fail, never disclose their payload.
        log.warning("datahub_readiness_reader_failed")
        return ReadinessResult("blocked", "reader_failed")
