"""Compare authorized, already selected observations without choosing a preferred source."""

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import Context, Decimal, localcontext
from typing import Protocol

from core.observability import get_logger

from .analytics_history import Observation

log = get_logger(__name__)


class SourceKey(Protocol):
    @property
    def scope(self) -> str: ...
    @property
    def subject(self) -> str: ...
    @property
    def metric(self) -> str: ...
    @property
    def source_kind(self) -> str: ...
    @property
    def source(self) -> str: ...
    @property
    def formula_version(self) -> str | None: ...


class SelectedValue(Protocol):
    @property
    def key(self) -> SourceKey: ...
    @property
    def period(self) -> str: ...
    @property
    def definition(self) -> str: ...
    @property
    def unit(self) -> str: ...
    @property
    def value(self) -> Decimal: ...
    @property
    def evidence(self) -> Observation: ...
    @property
    def historical_vintage(self) -> bool: ...


@dataclass(frozen=True)
class Comparison:
    left: SelectedValue
    right: SelectedValue
    incompatible: tuple[str, ...]
    delta: Decimal | None


@dataclass(frozen=True)
class SeriesChange:
    previous_period: str
    period: str
    fields: tuple[str, ...]


def _validate(row: SelectedValue, scope: str) -> None:
    key = row.key
    if not isinstance(scope, str) or not scope.strip() or key.scope != scope:
        log.warning("analytics_comparison_scope_mismatch")
        raise PermissionError("comparison_scope_mismatch")
    labels: tuple[str | None, ...] = (
        key.subject,
        key.metric,
        key.source,
        row.period,
        row.definition,
        row.unit,
        row.evidence.revision,
    )
    if key.source_kind == "computed" or key.formula_version is not None:
        labels = (*labels, key.formula_version)
    if (
        key.source_kind not in ("computed", "vendor", "disclosed")
        or type(row.historical_vintage) is not bool
        or not all(isinstance(v, str) and v and v.strip() == v for v in labels)
    ):
        log.warning("analytics_comparison_identity_invalid")
        raise ValueError("comparison_identity_invalid")


def _differences(left: SelectedValue, right: SelectedValue, *, series: bool) -> tuple[str, ...]:
    pairs: list[tuple[str, object, object]] = [
        ("subject", left.key.subject, right.key.subject),
        ("metric", left.key.metric, right.key.metric),
    ]
    if series:
        pairs.extend(
            [
                ("source_kind", left.key.source_kind, right.key.source_kind),
                ("source", left.key.source, right.key.source),
            ]
        )
    else:
        pairs.append(("period", left.period, right.period))
    pairs.extend(
        [
            ("definition", left.definition, right.definition),
            ("unit", left.unit, right.unit),
            ("historical_vintage", left.historical_vintage, right.historical_vintage),
        ]
    )
    if series or (
        left.key.source_kind == right.key.source_kind
        and (left.key.source_kind == "computed" or left.key.source == right.key.source)
    ):
        pairs.append(("formula_version", left.key.formula_version, right.key.formula_version))
    return tuple(name for name, a, b in pairs if a != b)


def compare_values(left: SelectedValue, right: SelectedValue, *, scope: str) -> Comparison:
    """Compare right minus left for one common cutoff and normalized definition supplied upstream."""
    for row in (left, right):
        _validate(row, scope)
    mismatch = _differences(left, right, series=False)
    if mismatch:
        return Comparison(left, right, mismatch, None)
    for value in (left.value, right.value):
        if (
            not isinstance(value, Decimal)
            or not value.is_finite()
            or not isinstance(exponent := value.as_tuple().exponent, int)
            or not -324 <= exponent <= 324
            or value.adjusted() > 324
        ):
            log.warning("analytics_comparison_value_invalid")
            raise ValueError("comparison_value_invalid")
    # At most 649 decimal places across both magnitudes plus a carry digit.
    with localcontext(Context(prec=650)):
        return Comparison(left, right, (), right.value - left.value)


def series_changes(rows: Iterable[SelectedValue], *, scope: str) -> tuple[SeriesChange, ...]:
    """Report changes between observed periods in caller order, including across gaps."""
    seen = set()
    previous = None
    changes = []
    for row in rows:
        _validate(row, scope)
        if row.period in seen or (
            previous is not None
            and (previous.key.subject, previous.key.metric) != (row.key.subject, row.key.metric)
        ):
            log.warning("analytics_comparison_series_invalid")
            raise ValueError("comparison_series_invalid")
        seen.add(row.period)
        if previous is not None:
            fields = _differences(previous, row, series=True)
            if fields:
                changes.append(SeriesChange(previous.period, row.period, fields))
        previous = row
    return tuple(changes)
