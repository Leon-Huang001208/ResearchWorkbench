"""Synthetic checks for source and accounting-definition comparisons."""

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from decimal import Decimal, localcontext

import pytest

from app.research_web.analytics_comparison import compare_values, series_changes
from app.research_web.analytics_history import Observation


@dataclass(frozen=True)
class Key:
    scope: str = "desk"
    subject: str = "ABC"
    metric: str = "roe"
    source_kind: str = "computed"
    source: str = "local"
    formula_version: str | None = "v1"


NOW = datetime(2025, 5, 1, tzinfo=UTC)
ORIGINAL = Observation("r1", NOW, NOW)


@dataclass(frozen=True)
class Value:
    key: Key = Key()
    period: str = "2024"
    definition: str = "simple_parent_equity"
    unit: str = "ratio"
    value: Decimal = Decimal("0.3448")
    evidence: Observation = ORIGINAL
    historical_vintage: bool = True


def test_different_sources_retain_original_evidence_and_delta_direction():
    a = Value()
    b = replace(
        a,
        key=Key(source_kind="vendor", source="V", formula_version="release3"),
        value=Decimal("0.3452"),
        evidence=Observation("r2", NOW, NOW),
    )
    with localcontext() as ctx:
        ctx.prec = 1
        result = compare_values(a, b, scope="desk")
    assert result.left is a and result.right is b
    assert result.delta == Decimal("0.0004")
    assert compare_values(b, a, scope="desk").delta == Decimal("-0.0004")


def test_semantics_precede_numbers():
    a = Value()
    b = replace(
        a,
        key=Key(source_kind="disclosed", source="issuer", formula_version=None),
        definition="weighted",
        unit="pct",
        value=Decimal("NaN"),
    )
    result = compare_values(a, b, scope="desk")
    assert result.incompatible == ("definition", "unit") and result.delta is None
    for row, reason in [
        (replace(a, key=Key(formula_version="v2")), "formula_version"),
        (replace(a, period="2023"), "period"),
        (replace(a, historical_vintage=False), "historical_vintage"),
        (replace(a, key=Key(subject="DEF")), "subject"),
    ]:
        assert compare_values(a, row, scope="desk").incompatible == (reason,)


def test_invalid_identity_and_nonfinite_values():
    a = Value()
    with pytest.raises(PermissionError):
        compare_values(a, replace(a, key=Key(scope="private")), scope="desk")
    for bad in (
        replace(a, key=Key(formula_version=None)),
        replace(a, evidence=Observation("", NOW, NOW)),
        replace(a, key=Key(source_kind="unknown")),
    ):
        with pytest.raises(ValueError, match="identity_invalid"):
            compare_values(a, bad, scope="desk")
    for raw in ("sNaN", "Infinity", "1e9999"):
        with pytest.raises(ValueError, match="value_invalid"):
            compare_values(a, replace(a, value=Decimal(raw)), scope="desk")


def test_series_reports_changes_across_gaps_without_treating_new_revisions_as_definition_changes():
    a = Value()
    b = replace(a, period="2025", evidence=Observation("r2", NOW, NOW))
    c = replace(
        b,
        period="2027",
        key=Key(source_kind="vendor", source="V", formula_version=None),
        definition="weighted",
    )
    (change,) = series_changes(iter([a, b, c]), scope="desk")
    assert (change.previous_period, change.period) == ("2025", "2027")
    assert change.fields == ("source_kind", "source", "definition", "formula_version")
    for invalid in (a, replace(b, key=Key(metric="roa"))):
        with pytest.raises(ValueError, match="series_invalid"):
            series_changes([a, invalid], scope="desk")
