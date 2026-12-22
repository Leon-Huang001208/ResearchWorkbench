"""Unit tests for unified pure-stdlib financial and research primitives in `core/`."""

from __future__ import annotations

import math
from decimal import Decimal

import pytest

from core.financial_history import shanghai_cutoff as fh_shanghai_cutoff
from core.performance import (
    annualized_volatility,
    cagr,
    calmar_ratio,
    drawdown_series,
    max_drawdown,
    sharpe_ratio,
    summarize_nav_series,
    summarize_price_series,
)
from core.pit_time import filter_rows_as_of, shanghai_cutoff, validate_iso_date
from core.roe_history import disclosed_roe_ratio
from core.symbols import (
    classify_a_share_board,
    normalize_a_share_symbol,
    normalize_canonical_symbol,
    normalize_pit_symbol,
    split_symbol,
    to_exchange_prefix,
)
from core.units import disclosed_ratio, scale_amount_decimal, to_percent_by_unit_scale


def test_symbol_normalization_and_board_classification() -> None:
    assert normalize_a_share_symbol("600519") == "600519.SH"
    assert normalize_a_share_symbol("sh.600519") == "600519.SH"
    assert normalize_a_share_symbol("SH600519") == "600519.SH"
    assert normalize_a_share_symbol("000001") == "000001.SZ"
    assert normalize_a_share_symbol("830799") == "830799.BJ"
    assert normalize_a_share_symbol("") == ""

    assert normalize_canonical_symbol("sz.000001") == "000001.SZ"
    assert normalize_canonical_symbol("700.hk") == "00700.HK"
    assert normalize_canonical_symbol("000700.HK") == "00700.HK"
    assert normalize_canonical_symbol("000001.SHI") == "000001.SHI"
    assert normalize_canonical_symbol("399001.SZI") == "399001.SZI"
    assert normalize_canonical_symbol("aapl.us") == "AAPL.US"
    assert normalize_canonical_symbol("BRK.B-TEST123.US") == "BRK.B-TEST123.US"
    assert normalize_canonical_symbol("801010", asset_hint="sw1") == "801010.SI"
    assert normalize_canonical_symbol("510300", asset_hint="etf") == "510300.SH"
    with pytest.raises(ValueError, match="empty_symbol"):
        normalize_canonical_symbol("")
    with pytest.raises(ValueError, match="unsupported_symbol_format"):
        normalize_canonical_symbol("ABC.SH")
    with pytest.raises(ValueError, match="unsupported_symbol_format"):
        normalize_canonical_symbol("BAD SYMBOL!!")

    assert normalize_pit_symbol("600519", strict=True) == "600519.SH"
    assert normalize_pit_symbol("300750", strict=True) == "300750.SZ"
    assert normalize_pit_symbol("920001", strict=True) == "920001.BJ"
    with pytest.raises(ValueError, match="invalid_symbol"):
        normalize_pit_symbol("A", strict=True)
    with pytest.raises(ValueError, match="invalid_symbol"):
        normalize_pit_symbol("X" * 25, strict=True)
    with pytest.raises(ValueError, match="invalid_symbol"):
        normalize_pit_symbol("../etc/passwd", strict=True)

    assert split_symbol("600519.SH") == ("600519", "SH")
    assert to_exchange_prefix("600519.SH") == "sh600519"
    assert to_exchange_prefix("600519.SH", sep=".") == "sh.600519"

    assert classify_a_share_board("688981.SH") == "STAR"
    assert classify_a_share_board("300750.SZ") == "CHINEXT"
    assert classify_a_share_board("830799.BJ") == "BJ"
    assert classify_a_share_board("600519.SH", name="*ST示例") == "ST"
    assert classify_a_share_board("600519.SH", name="贵州茅台") == "MAIN"


def test_performance_primitives_and_summaries() -> None:
    dd, uw = max_drawdown([1.0, 1.2, 0.9, 1.0, 1.25, 1.1])
    assert math.isclose(dd, -0.25, rel_tol=1e-9)
    assert uw == 2

    # Leading NaN/Inf must not poison running peak
    nan_dd, _ = max_drawdown([float("nan"), 100.0, 80.0])
    inf_dd, _ = max_drawdown([float("inf"), 100.0, 80.0])
    assert math.isclose(nan_dd, -0.20, rel_tol=1e-9)
    assert math.isclose(inf_dd, -0.20, rel_tol=1e-9)
    series = drawdown_series([float("nan"), 100.0, 80.0])
    assert series[0] == 0.0 and series[1] == 0.0 and math.isclose(series[2], -0.20, rel_tol=1e-9)

    assert math.isclose(cagr(0.21, 2.0), 0.1, rel_tol=1e-9)
    assert cagr(-1.0, 1.0) == -1.0

    vol = annualized_volatility([0.01, -0.01, 0.02, -0.02, 0.01], periods_per_year=252.0, ddof=1)
    assert vol is not None and vol > 0.0
    assert sharpe_ratio(0.12, vol, risk_free_rate=0.02) > 0.0
    assert sharpe_ratio(0.12, 0.0) == 0.0
    assert math.isclose(calmar_ratio(0.20, -0.10), 2.0, rel_tol=1e-9)

    prices = [100.0 + i * 0.5 for i in range(30)]
    price_summary = summarize_price_series(prices)
    assert price_summary["latest_close"] == 114.5
    assert price_summary["ret_20d_pct"] is not None
    assert price_summary["ret_60d_pct"] is None
    assert price_summary["max_drawdown_pct"] == 0.0
    assert price_summary["annualized_vol_pct"] is not None

    nav_summary = summarize_nav_series([1.0, 1.02, 0.98, 1.05, 1.10])
    assert nav_summary["observations"] == 5
    assert nav_summary["max_dd"] < 0.0
    assert nav_summary["total_return"] > 0.0


def test_unit_scale_normalization() -> None:
    assert disclosed_ratio(12.5, "pct") == pytest.approx(0.125)
    assert disclosed_ratio(0.125, "ratio") == pytest.approx(0.125)
    assert disclosed_ratio(0.125, "yuan") == pytest.approx(0.125)
    assert disclosed_roe_ratio(12.5, "percent") == pytest.approx(0.125)
    assert disclosed_ratio("bad", "pct") is None

    assert to_percent_by_unit_scale(0.1234, "ratio") == 12.34
    assert to_percent_by_unit_scale(12.34, "pct") == 12.34
    assert scale_amount_decimal("12.5", "wan_yuan") == Decimal("125000.0")
    assert scale_amount_decimal("12.5", "unknown") is None


def test_pit_time_and_row_filtering() -> None:
    assert fh_shanghai_cutoff is shanghai_cutoff
    dt = shanghai_cutoff("2026-04-20")
    assert dt.year == 2026 and dt.month == 4 and dt.day == 20 and dt.hour == 23

    assert validate_iso_date("2026-04-20") == "2026-04-20"
    with pytest.raises(ValueError, match="invalid_date_format"):
        validate_iso_date("2026/04/20")
    with pytest.raises(ValueError, match="invalid_calendar_date"):
        validate_iso_date("2026-02-30")

    rows = [
        {"trade_date": "2026-04-19", "available_at": "2026-04-19T18:00:00+08:00", "v": 1},
        {"trade_date": "2026-04-20", "available_at": "2026-04-21T09:00:00+08:00", "v": 2},
        {"trade_date": "2026-04-22", "available_at": "2026-04-22T09:00:00+08:00", "v": 3},
    ]
    kept = filter_rows_as_of(rows, "2026-04-20")
    assert [r["v"] for r in kept] == [1]


def test_caller_parity_across_web_and_research_engine() -> None:
    from app.research_web.pit_cockpit_routes import _normalize_symbol, _validate_iso_date
    from app.research_web.research_skills.report_skills import _calc_return_and_drawdown
    from app.research_web.research_skills.unified_store_adapter import (
        _filter_rows_pit,
        _to_percent_by_unit_scale,
    )
    from app.research_web.research_skills.unified_store_adapter import (
        normalize_a_share_symbol as adapter_norm,
    )
    from research_engine.ingest.lake_store import classify_a_share_board as lake_board
    from research_engine.ingest.lake_store import normalize_canonical_symbol as lake_norm

    assert adapter_norm is normalize_a_share_symbol
    assert lake_norm is normalize_canonical_symbol
    assert lake_board is classify_a_share_board
    assert _normalize_symbol("600519", strict=True) == "600519.SH"
    assert _validate_iso_date("2026-04-20") == "2026-04-20"
    assert _to_percent_by_unit_scale(0.15, "ratio") == 15.0
    assert _filter_rows_pit([{"trade_date": "2026-05-01"}], "2026-04-30") == []
    assert _calc_return_and_drawdown([{"close": 10.0}, {"close": 12.0}])["latest_close"] == 12.0


def test_drawdown_report_and_strategy_match_versioned_window() -> None:
    from app.research_web.analytics_drawdown import MAX_DRAWDOWN
    from app.research_web.pit_cockpit_routes import _compute_series_drawdown
    from app.research_web.research_skills.report_skills import _calc_return_and_drawdown

    for window, expected_pct in [([80, 90], 0), ([100, 80, 90], -20), ([100, 120, 90], -25)]:
        result = MAX_DRAWDOWN.calculate(window, initial_nav=None, version="1.0.0")
        report = _calc_return_and_drawdown([{"close": value} for value in window])
        strategy = _compute_series_drawdown(list("abc")[: len(window)], window)
        assert result.signed_ratio == max_drawdown(window)[0]
        assert round(result.signed_ratio * 100, 2) == expected_pct
        assert strategy[1] == report["max_drawdown_pct"] == expected_pct

    assert _compute_series_drawdown(list("abcde"), [100, 100, 80, 80, 100]) == (
        [0, 0, -20, -20, 0],
        -20,
        "b",
        "c",
        2,
        1,
        2,
    )
    assert _compute_series_drawdown([], []) == ([], 0, None, None, None, 0, 0)
