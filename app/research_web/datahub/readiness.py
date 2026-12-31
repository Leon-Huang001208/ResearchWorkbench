"""Read-only, single-period readiness for authenticated Host callers.

The Host supplies both the authorized store and a trusted evidence lookup.
Never deserialize either from a request or infer validation from a schedule.
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime
from typing import Any, Literal, Protocol

from core.observability import get_logger

from ..market_store import (
    DatasetIdentity,
    Fact,
    MarketStoreCancelled,
    MarketStoreError,
    MarketStoreService,
    StoreScope,
)
from ..market_store.models import canonical, day, digest, hash_value, identifier, instant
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


class _ReadinessStoreProtocol(Protocol):
    def require_read_access(self, actor: str, scope: StoreScope) -> None: ...

    def read_range(
        self,
        actor: str,
        scope: StoreScope,
        dataset: DatasetIdentity,
        start: date,
        end: date,
        *,
        as_of: datetime,
    ) -> Any: ...


class ReadinessReaderProtocol(Protocol):
    @property
    def service(self) -> _ReadinessStoreProtocol: ...

    def lookup(self, key: EvidenceKey, cutoff: datetime) -> ReadinessEvidence | None: ...


@dataclass(frozen=True)
class ReadinessReader:
    service: MarketStoreService
    lookup: Callable[[EvidenceKey, datetime], ReadinessEvidence | None]
    required_ruleset: str | None = None


_BAR_RULE = "daily-bar-projected-v1"


def _projected_bar(dataset: DatasetIdentity) -> bool:
    if (
        dataset.capability != "market_bars"
        or dataset.frequency != "daily"
        or len(dataset.metrics) != 6
    ):
        return False
    from .research_warehouse import BAR_METRICS, SEMANTICS

    original = DatasetIdentity(
        "market_bars",
        dataset.asset,
        "CN",
        "daily",
        "OHLC:CNY/share;volume:share;turnover:CNY",
        "none",
        "raw",
        SEMANTICS,
        BAR_METRICS,
    )
    return dataset == replace(
        original,
        metrics=BAR_METRICS[:-1],
        semantic_digest=digest(canonical([_BAR_RULE, original.key])),
    )


def _matches_daily_receipt(
    proof: ReadinessEvidence,
    scope: StoreScope,
    dataset: DatasetIdentity,
    facts: list[Fact],
    validated: datetime,
) -> bool:
    """Check issuer-specific invariants without reading or recording evidence again."""
    if _projected_bar(dataset) != (proof.ruleset == _BAR_RULE):
        return False
    if proof.ruleset not in ("independent-daily-numeric-v1", _BAR_RULE):
        return True  # Other trusted Host issuers have their own reference formats.
    if dataset.frequency != "daily" or any(type(f.value) not in (int, float) for f in facts):
        return False
    if proof.validation_ref is None:
        return False
    try:
        hash_value(proof.capture_ref)
        hash_value(proof.validation_ref)
    except MarketStoreError:
        return False
    if proof.ruleset == "independent-daily-numeric-v1":
        # The trusted ledger attests the comparison. Only the primary facts are in this read.
        return proof.capture_ref != proof.validation_ref and all(
            f.raw_hash == proof.capture_ref and proof.captured_at <= f.ingested_at for f in facts
        )

    from .providers import ProviderError, cn_stock_identity

    try:
        cn_stock_identity(dataset.asset)
    except ProviderError:
        return False

    # The projected source version binds both full observations, including their original rows.
    return (
        scope.owner_id == proof.key.actor
        and scope.entitlement_scope == "personal-research-v1"
        and scope.source in {"akshare", "baostock", "wind", "ext_finance_mcp"}
        and proof.captured_at >= max(f.ingested_at for f in facts)
        and all(f.source_version == proof.capture_ref and f.value >= 0 for f in facts)
        and proof.validation_ref
        == digest(
            canonical(
                [proof.ruleset, proof.key.version, proof.capture_ref, validated.isoformat(), []]
            )
        )
    )


def query_readiness(
    *,
    actor: str,
    scope: StoreScope,
    source_id: str,
    dataset: DatasetIdentity,
    target_period: date,
    as_of: datetime,
    reader: ReadinessReaderProtocol,
) -> ReadinessResult:
    """Read one scalar per declared metric. Never fetch, refresh or fall back."""
    try:
        checkpoint()
        identifier(actor)
        day(target_period)
        instant(as_of)
        cutoff = as_of.astimezone(UTC)
        if source_id != scope.source or source_id.strip().casefold() == "auto":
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
        required = getattr(reader, "required_ruleset", None)
        if (required is not None and proof.ruleset != required) or not _matches_daily_receipt(
            proof, scope, dataset, facts, validated
        ):
            log.warning("datahub_readiness_validation_mismatch")
            return ReadinessResult("blocked", "invalid_validation")
        checkpoint()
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
