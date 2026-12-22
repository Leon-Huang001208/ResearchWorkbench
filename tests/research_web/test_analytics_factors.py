"""Purpose-specific cross-sectional diagnostics on synthetic, aligned inputs."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from app.research_web.analytics_factors import FactorPair, review_factor
from core.contracts.factors import FactorDefinition

SIGNAL = datetime(2026, 1, 1, tzinfo=UTC)
END = SIGNAL + timedelta(days=5)
DEF = FactorDefinition(factor_id="quality", name="quality", category="quality", horizon_days=5)
ROWS = tuple(
    FactorPair(str(i), v, SIGNAL, i / 100, SIGNAL, END, END) for i, v in enumerate([1, 1, 2, 3])
)


def review(rows, purpose="forward_return", definition=DEF):
    return review_factor(
        definition, rows, purpose=purpose, signal_at=SIGNAL, evaluated_at=END, sample_version="u1"
    )


def test_forward_ties_use_average_rank_and_preserve_raw_sign():
    result = review(ROWS)
    assert result == review(ROWS[::-1])
    assert result.rank_ic == pytest.approx(0.9**0.5)
    assert result.ic == pytest.approx(3.5 / (2.75 * 5) ** 0.5)
    assert result.horizon_days == 5 and result.exposure_correlation is None
    assert review([replace(r, value=-r.value) for r in ROWS]).ic == pytest.approx(-result.ic)


def test_exposure_is_contemporaneous_and_not_a_return_ic():
    rows = [replace(r, target_end=SIGNAL, target_known_at=SIGNAL, target=r.value) for r in ROWS]
    result = review(rows, "risk_exposure")
    assert result.exposure_correlation == pytest.approx(1)
    assert result.ic is result.rank_ic is result.horizon_days is None
    assert review(rows).coverage == review(ROWS, "risk_exposure").coverage == 0


def test_late_or_missing_data_stays_in_denominator():
    bad = [
        replace(ROWS[0], subject="A", available_at=END),
        replace(ROWS[0], subject="B", value=None),
        replace(ROWS[0], subject="C", target_known_at=END + timedelta(microseconds=1)),
        replace(ROWS[0], subject="D", target=None),
    ]
    result = review([*ROWS, *bad])
    assert result.coverage == 0.5 and result.sample_size == 4
    assert result.excluded == (
        ("A", "factor_late"),
        ("B", "factor_missing"),
        ("C", "target_unavailable"),
        ("D", "target_missing"),
    )
    assert result.ic == review(ROWS).ic


def test_zero_is_distinct_from_unknown():
    assert review(ROWS[:2]).reason == "insufficient_pairs"
    flat = review([replace(r, value=0) for r in ROWS])
    assert flat.reason == "constant_series" and flat.ic is flat.rank_ic is None
    zero = review(
        [
            replace(r, value=x, target=y)
            for r, x, y in zip(ROWS, [-1, 1, 1, -1], [-1, -1, 1, 1], strict=True)
        ]
    )
    assert zero.ic == zero.rank_ic == 0 and zero.reason is None


def test_bad_universe_clock_and_invalid_values_fail_closed():
    for rows in (
        [],
        [*ROWS, ROWS[0]],
        [replace(ROWS[0], available_at=SIGNAL.replace(tzinfo=None))],
        [replace(ROWS[0], target=float("inf"))],
    ):
        with pytest.raises(ValueError):
            review(rows)
    with pytest.raises(ValueError, match="horizon_missing"):
        review(ROWS, definition=DEF.model_copy(update={"horizon_days": None}))


def test_scale_cannot_turn_correlation_into_a_false_zero():
    for scale in (1e-200, 1e-100, 1e100, 1e200):
        rows = [replace(r, value=r.value * scale, target=r.target * scale) for r in ROWS]
        assert review(rows).ic == pytest.approx(3.5 / (2.75 * 5) ** 0.5)


def test_delayed_history_and_overlapping_returns_are_not_forward_returns():
    before = SIGNAL - timedelta(microseconds=1)
    for row in (
        replace(ROWS[0], target_start=before, target_end=SIGNAL),
        replace(ROWS[0], target_start=before),
        replace(ROWS[0], target_known_at=SIGNAL),
        replace(ROWS[0], target_start=END),
    ):
        assert review([row]).excluded == (("0", "target_clock_mismatch"),)
    assert review([replace(ROWS[0], target_start=None)]).excluded == (("0", "target_missing"),)
