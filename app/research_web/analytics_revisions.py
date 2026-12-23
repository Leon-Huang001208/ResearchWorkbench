"""Point-in-time selection over already authorized historical input vintages."""

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from core.observability import get_logger

from .analytics_history import Observation

log = get_logger(__name__)
Clock = Literal["publication", "system"]


@dataclass(frozen=True)
class SeriesKey:
    scope: str
    subject: str
    metric: str
    source_kind: Literal["computed", "vendor", "disclosed"]
    source: str
    formula_version: str | None = None


@dataclass(frozen=True)
class Vintage:
    key: SeriesKey
    period: str
    definition: str
    unit: str
    value: Decimal
    evidence: Observation
    historical_vintage: bool


@dataclass(frozen=True)
class PeriodChoice:
    period: str
    selected: Vintage | None
    reason: str


@dataclass(frozen=True)
class HistoricalSeries:
    key: SeriesKey
    definition: str
    unit: str
    clock: Clock
    as_of: datetime
    points: tuple[PeriodChoice, ...]

    @property
    def coverage(self) -> tuple[int, int]:
        return sum(p.selected is not None for p in self.points), len(self.points)

    @property
    def formal_backtest_eligible(self) -> bool:
        return False


def _utc(t: datetime | None) -> datetime | None:
    return t.astimezone(UTC) if isinstance(t, datetime) and t.utcoffset() is not None else None


def _valid(label: str | None) -> bool:
    return isinstance(label, str) and bool(label) and label.strip() == label


def select_vintages(
    rows: Iterable[Vintage],
    *,
    key: SeriesKey,
    periods: Iterable[str],
    definition: str,
    unit: str,
    as_of: datetime,
    clock: Clock,
) -> HistoricalSeries:
    """Keep caller period order and gaps. Never silently fall back across definitions."""
    cutoff = _utc(as_of)
    requested = tuple(periods)
    if (
        cutoff is None
        or clock not in ("publication", "system")
        or isinstance(periods, str)
        or not requested
        or not all(
            map(
                _valid,
                (*requested, key.scope, key.subject, key.metric, key.source, definition, unit),
            )
        )
        or len(set(requested)) != len(requested)
        or key.source_kind not in ("computed", "vendor", "disclosed")
        or (
            (key.source_kind == "computed" or key.formula_version is not None)
            and not _valid(key.formula_version)
        )
    ):
        log.warning("analytics_vintage_query_invalid")
        raise ValueError("vintage_query_invalid")
    latest: dict[str, datetime] = {}
    choices: dict[str, list[Vintage]] = {p: [] for p in requested}
    for row in rows:
        if row.key != key or row.period not in choices or row.historical_vintage is not True:
            continue
        published = _utc(row.evidence.published_at)
        if published is None or published > cutoff:
            continue
        known = _utc(row.evidence.known_at)
        if clock == "system":
            if known is None or known > cutoff or known < published:
                continue
        elif known is None or not published <= known <= cutoff:
            known = None
        row = replace(row, evidence=Observation(row.evidence.revision, published, known))
        previous = latest.get(row.period)
        if previous is None or published > previous:
            latest[row.period] = published
            choices[row.period] = [row]
        elif published == previous:
            choices[row.period].append(row)

    def choose(period: str, contenders: list[Vintage]) -> PeriodChoice:
        if not contenders:
            return PeriodChoice(period, None, "historical_evidence_missing")
        first = contenders[0]
        if any(not _valid(v.evidence.revision) for v in contenders):
            return PeriodChoice(period, None, "revision_missing")
        if any(not isinstance(v.value, Decimal) or not v.value.is_finite() for v in contenders):
            return PeriodChoice(period, None, "invalid_value")
        if any(v != first for v in contenders[1:]):
            return PeriodChoice(period, None, "ambiguous_revision")
        if (first.definition, first.unit) != (definition, unit):
            return PeriodChoice(period, None, "definition_changed")
        return PeriodChoice(period, first, "candidate_only")

    return HistoricalSeries(
        key, definition, unit, clock, cutoff, tuple(choose(p, c) for p, c in choices.items())
    )
