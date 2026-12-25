"""Host-only, one verified correction against one frozen source dependency."""

from collections.abc import Callable
from dataclasses import dataclass, fields
from datetime import UTC, date, datetime
from typing import Literal

from core.observability import get_logger

from ..market_store import (
    DatasetIdentity,
    Fact,
    MarketStoreCancelled,
    MarketStoreService,
    StoreScope,
)
from ..market_store.models import day, identifier, instant
from ..market_store.operation import checkpoint

log = get_logger(__name__)


@dataclass(frozen=True)
class SourceRecord:
    scope_key: str
    dataset: DatasetIdentity
    record_id: str
    security: str
    business_date: date
    period: str
    metric: str
    source_version: str
    dimensions: tuple[tuple[str, str], ...]
    as_of: datetime

    @classmethod
    def capture(
        cls, scope: StoreScope, dataset: DatasetIdentity, fact: Fact, as_of: datetime
    ) -> "SourceRecord":
        return cls(
            scope.key,
            dataset,
            fact.identity,
            dataset.asset,
            fact.business_date,
            fact.period,
            fact.metric,
            fact.source_version,
            fact.dimensions,
            as_of,
        )


@dataclass(frozen=True)
class TrustedCorrection:
    correction_id: str
    old: SourceRecord
    new: SourceRecord
    recorded_at: datetime


@dataclass(frozen=True)
class CorrectionMatch:
    status: Literal["matched", "unknown", "unrelated"]
    reasons: tuple[str, ...]
    correction: TrustedCorrection | None = None
    citation: SourceRecord | None = None


def _missing(prefix: str, record: SourceRecord) -> tuple[str, ...]:
    if not isinstance(record, SourceRecord):
        return (prefix,)
    return tuple(
        f"{prefix}.{field.name}"
        for field in fields(record)
        if getattr(record, field.name) is None or getattr(record, field.name) == ""
    )


def _verified(
    store: MarketStoreService, actor: str, scope: StoreScope, record: SourceRecord, cutoff: datetime
) -> bool:
    instant(record.as_of)
    day(record.business_date)
    labels = (
        record.source_version,
        record.period,
        record.security,
        record.metric,
        *(item for pair in record.dimensions for item in pair),
    )
    if any(not text or text.strip() != text for text in labels):
        return False
    if (
        record.scope_key != scope.key
        or record.as_of.astimezone(UTC) > cutoff.astimezone(UTC)
        or record.security != record.dataset.asset
    ):
        return False
    rows = store.read_range(
        actor, scope, record.dataset, record.business_date, record.business_date, as_of=record.as_of
    )
    return any(
        fact.available_at is not None
        and fact.available_at <= record.as_of
        and fact.ingested_at <= record.as_of
        and SourceRecord.capture(scope, record.dataset, fact, record.as_of) == record
        for fact in rows.facts
    )


def match_correction(
    store: MarketStoreService,
    lookup: Callable[[str, StoreScope, str], TrustedCorrection | None],
    *,
    actor: str,
    scope: StoreScope,
    correction_id: str,
    citation: SourceRecord | None,
    as_of: datetime,
) -> CorrectionMatch:
    """Host supplies authenticated context, verified ledger lookup and frozen citation.

    Never accept these from an event body. Only a complete set of unrelated
    dependencies can exclude impact. A single result never authorizes delivery.
    """
    try:
        checkpoint()
        identifier(correction_id)
        instant(as_of)
        store.require_read_access(actor, scope)
        event = lookup(actor, scope, correction_id)
        checkpoint()
        store.require_read_access(actor, scope)
        if not isinstance(event, TrustedCorrection) or event.correction_id != correction_id:
            return CorrectionMatch("unknown", ("correction",))
        instant(event.recorded_at)
        if event.recorded_at.astimezone(UTC) > as_of.astimezone(UTC):
            return CorrectionMatch("unknown", ("not_visible",))
        old, new = event.old, event.new
        gaps = _missing("old", old) + _missing("new", new)
        if gaps:
            return CorrectionMatch("unknown", gaps)
        if (
            old.dataset != new.dataset
            or old.business_date != new.business_date
            or old.period != new.period
            or old.metric != new.metric
            or old.dimensions != new.dimensions
            or old.source_version == new.source_version
            or old.record_id == new.record_id
            or old.as_of.astimezone(UTC) >= new.as_of.astimezone(UTC)
        ):
            return CorrectionMatch("unknown", ("inconsistent_transition",))
        if not all(_verified(store, actor, scope, row, event.recorded_at) for row in (old, new)):
            return CorrectionMatch("unknown", ("unverified_transition",))
        if citation is None:
            result = CorrectionMatch("unknown", ("citation",), event)
        elif missing := _missing("citation", citation):
            result = CorrectionMatch("unknown", missing, event)
        elif not _verified(store, actor, scope, citation, as_of):
            result = CorrectionMatch("unknown", ("unverified_citation",), event)
        else:
            differences = tuple(
                key
                for key in (
                    "security",
                    "dataset",
                    "business_date",
                    "period",
                    "metric",
                    "dimensions",
                    "source_version",
                    "record_id",
                )
                if getattr(old, key) != getattr(citation, key)
            )
            if differences == ("record_id",):
                result = CorrectionMatch("unknown", ("conflicting_record",), event)
            elif differences:
                result = CorrectionMatch("unrelated", differences, event, citation)
            else:
                result = CorrectionMatch(
                    "matched", ("record_id", "source_version"), event, citation
                )
        store.require_read_access(actor, scope)
        checkpoint()
        return result
    except MarketStoreCancelled:
        raise
    except Exception:  # noqa: BLE001 - policy, ledger and store failures cannot exclude impact.
        log.warning("datahub_correction_evidence_unavailable")
        return CorrectionMatch("unknown", ("evidence_unavailable",))
