"""Wave 8 Track 2 tests: M3 Strategy Performance Metrics & Theory Equity Curve."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, time, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.research_web.datahub.rsi_monthly_store import RsiMonthlyStore, calendar_month_end
from app.research_web.research_rsi import (
    contracts,
    coverage,
    data_adapter,
    reproduction,
    review,
)

ALL_GF_8_FIELDS = (
    "cpi_yoy",
    "cgb_1y_ytm",
    "pb",
    "dividend_fund_aum",
    "dividend_fund_share",
    "volatility",
    "market_return",
    "mfi_14",
)


def _periods(start_year: int, start_month: int, count: int) -> list[str]:
    base = start_year * 12 + (start_month - 1)
    return [f"{(base + i) // 12:04d}-{(base + i) % 12 + 1:02d}" for i in range(count)]


def _last_weekday(period: str) -> date:
    end = calendar_month_end(period)
    while end.weekday() >= 5:
        end -= timedelta(days=1)
    return end


def _make_repro_context(
    cov_result: dict,
    *,
    source: dict | None = None,
    extra_records: list[dict] | None = None,
    owner: str = "alice",
    readiness=None,
) -> dict:
    src = source or {"source_id": "upload:" + "e" * 64, "version": "e" * 64}
    records = [
        {
            "id": "cov1",
            "action": "check_data",
            "mode": "real",
            "actor": owner,
            "result": cov_result,
        },
        {
            "id": "asgn1",
            "action": "assign_review",
            "mode": "real",
            "actor": owner,
            "result": {
                "status": "complete",
                "reviewer_id": "bob",
                "expires_at": "2027-12-31T00:00:00+00:00",
            },
        },
        *(extra_records or []),
    ]
    ctx = {
        "owner": owner,
        "actor": owner,
        "mode": "real",
        "draft": {"source": src, "as_of": "2026-12-30"},
        "records": records,
        "now": "2026-12-30T10:00:00+00:00",
    }
    if readiness is not None:
        ctx["readiness"] = readiness
    return ctx


def _ingest_and_check_coverage(
    store_root: Path,
    *,
    market: str,
    rule: dict,
    period_values: list[tuple[str, dict[str, float | None]]],
    source_id: str = "m3_perf_src",
    bound_fields: tuple[str, ...] | None = None,
    as_of: str = "2026-12-30",
) -> dict:
    monthly = RsiMonthlyStore(store_root)
    ingested = datetime(2026, 12, 30, 8, 0, 0, tzinfo=UTC)
    observations = []
    for period, values in period_values:
        obs_date = _last_weekday(period)
        observations.append(
            {
                "period": period,
                "observed_trading_date": obs_date,
                "available_at": datetime.combine(obs_date, time(7, 0, 0), UTC),
                "values": values,
            }
        )
    monthly.ingest_monthly_observations(
        market=market,
        source_id=source_id,
        source_origin="m3_perf_test",
        observations=observations,
        provenance_mode="historical_vintage",
        vintage_grade="immutable_exchange_close",
        ingested_at=ingested,
        recorded_at=ingested,
    )
    monthly.grant_binding(
        "alice",
        market,
        role="original",
        source_id=source_id,
        fields=bound_fields or tuple(rule["fields"]),
        provenance_mode="historical_vintage",
    )
    source = {"source_id": "upload:" + "e" * 64, "version": "e" * 64}
    verified = {
        **source,
        "status": "complete",
        "items": [{"verification": {"decision": "confirmed"}}],
        "data_rule": rule,
    }
    ctx = {
        "owner": "alice",
        "actor": "alice",
        "mode": "real",
        "draft": {"source": source, "as_of": as_of},
        "records": [{"action": "verify", "mode": "real", "id": "v1", "result": verified}],
        "now": "2026-12-30T10:00:00+00:00",
        "readiness": partial(data_adapter.readiness, SimpleNamespace(root=store_root), "alice"),
    }
    payload = {
        "extract_id": "v1",
        "fields": list(rule["fields"]),
        "end_month": rule["end_month"],
        "months": rule["months"],
    }
    return coverage.apply("check_data", payload, ctx)


def test_zero_lookahead_and_exact_performance_math_multi_year():
    """Decision at end of month t strictly earns index_return_{t+1}; never index_return_t."""
    # Decisions across 2023-12 .. 2024-05 (last decision 2024-05 has no 2024-06 return -> 5 matched months).
    # Notice 2023-12 has a massive +0.90 return that MUST BE IGNORED (same-month lookahead guard!).
    periods = [
        {"period": "2023-12", "target_weight": 1.0},  # earns 2024-01 (+0.10) -> strat +0.10
        {"period": "2024-01", "target_weight": 0.0},  # earns 2024-02 (-0.20) -> strat  0.00
        {"period": "2024-02", "target_weight": 0.5},  # earns 2024-03 (+0.04) -> strat +0.02
        {"period": "2024-03", "target_weight": 1.0},  # earns 2024-04 (-0.05) -> strat -0.05
        {"period": "2024-04", "target_weight": 0.8},  # earns 2024-05 (+0.10) -> strat +0.08
        {"period": "2024-05", "target_weight": 0.2},  # no 2024-06 return -> excluded
    ]
    cov = {
        "fields": [
            {
                "field": "index_return",
                "points": [
                    {"period": "2023-12", "status": "ready", "value": 0.90, "market": "H00922.CSI"},
                    {"period": "2024-01", "status": "ready", "value": 0.10, "market": "H00922.CSI"},
                    {
                        "period": "2024-02",
                        "status": "ready",
                        "value": -0.20,
                        "market": "H00922.CSI",
                    },
                    {"period": "2024-03", "status": "ready", "value": 0.04, "market": "H00922.CSI"},
                    {
                        "period": "2024-04",
                        "status": "ready",
                        "value": -0.05,
                        "market": "H00922.CSI",
                    },
                    {"period": "2024-05", "status": "ready", "value": 0.10, "market": "H00922.CSI"},
                ],
            }
        ]
    }
    perf = reproduction.compute_performance(periods, cov, input_market="H00922.CSI")
    assert perf is not None

    # Exact manual calculations:
    strat_rets = [0.10, 0.0, 0.02, -0.05, 0.08]
    bench_rets = [0.10, -0.20, 0.04, -0.05, 0.10]
    n = 5

    strat_nav = 1.0
    bench_nav = 1.0
    for sr, br in zip(strat_rets, bench_rets, strict=True):
        strat_nav *= 1.0 + sr
        bench_nav *= 1.0 + br

    expected_cum = strat_nav - 1.0
    expected_bench_cum = bench_nav - 1.0
    expected_cagr = strat_nav ** (12.0 / n) - 1.0
    expected_bench_cagr = bench_nav ** (12.0 / n) - 1.0

    mean_s = sum(strat_rets) / n
    expected_vol = math.sqrt(sum((r - mean_s) ** 2 for r in strat_rets) / (n - 1)) * math.sqrt(12.0)
    mean_b = sum(bench_rets) / n
    expected_bench_vol = math.sqrt(
        sum((r - mean_b) ** 2 for r in bench_rets) / (n - 1)
    ) * math.sqrt(12.0)

    # Strategy peaks at 2024-03 (1.1 * 1.0 * 1.02 = 1.122), drops -5% in 2024-04 -> max_dd = -0.05!
    expected_strat_dd = -0.05
    # Benchmark peaks at 2024-01 (1.10), drops to 2024-04 (1.1 * 0.8 * 1.04 * 0.95 = 0.86944)
    # -> max_dd = (0.86944 - 1.10) / 1.10 = 0.8 * 1.04 * 0.95 - 1 = -0.2096
    expected_bench_dd = (0.8 * 1.04 * 0.95) - 1.0
    expected_dd_red = (abs(expected_bench_dd) - abs(expected_strat_dd)) / abs(expected_bench_dd)
    expected_sharpe = expected_cagr / expected_vol

    assert perf["return_periods"] == 5
    assert perf["annualized_months"] == 5
    assert perf["start_period"] == "2024-01"
    assert perf["end_period"] == "2024-05"
    assert perf["cumulative_return"] == pytest.approx(expected_cum, abs=1e-6)
    assert perf["benchmark_cumulative_return"] == pytest.approx(expected_bench_cum, abs=1e-6)
    assert perf["excess_cumulative_return"] == pytest.approx(
        expected_cum - expected_bench_cum, abs=1e-6
    )
    assert perf["cagr"] == pytest.approx(expected_cagr, abs=1e-6)
    assert perf["benchmark_cagr"] == pytest.approx(expected_bench_cagr, abs=1e-6)
    assert perf["annual_volatility"] == pytest.approx(expected_vol, abs=1e-6)
    assert perf["benchmark_annual_volatility"] == pytest.approx(expected_bench_vol, abs=1e-6)
    assert perf["max_drawdown"] == pytest.approx(expected_strat_dd, abs=1e-6)
    assert perf["benchmark_max_drawdown"] == pytest.approx(expected_bench_dd, abs=1e-6)
    assert perf["drawdown_reduction_pct"] == pytest.approx(expected_dd_red, abs=1e-6)
    assert perf["sharpe_zero_rf"] == pytest.approx(expected_sharpe, abs=1e-6)

    # Theory curve starts from 1.0 at base decision period 2023-12 and ends at compounded NAV.
    curve = perf["theory_curve"]
    assert len(curve) == 6
    assert curve[0] == {
        "period": "2023-12",
        "strategy_nav": 1.0,
        "benchmark_nav": 1.0,
        "target_weight": 1.0,
    }
    assert curve[1]["period"] == "2024-01"
    assert curve[1]["strategy_nav"] == pytest.approx(1.1, abs=1e-6)
    assert curve[2]["period"] == "2024-02"
    assert curve[2]["strategy_nav"] == pytest.approx(1.1, abs=1e-6)
    assert curve[2]["benchmark_nav"] == pytest.approx(0.88, abs=1e-6)
    assert curve[-1]["period"] == "2024-05"
    assert curve[-1]["strategy_nav"] == pytest.approx(strat_nav, abs=1e-6)
    assert curve[-1]["benchmark_nav"] == pytest.approx(bench_nav, abs=1e-6)

    # Annual returns table cleanly groups calendar year 2024.
    assert len(perf["annual_returns"]) == 1
    yr = perf["annual_returns"][0]
    assert yr["year"] == "2024"
    assert yr["months"] == 5
    assert yr["strategy_return"] == pytest.approx(expected_cum, abs=1e-6)
    assert yr["benchmark_return"] == pytest.approx(expected_bench_cum, abs=1e-6)
    assert yr["excess_return"] == pytest.approx(expected_cum - expected_bench_cum, abs=1e-6)
    assert yr["avg_weight"] == pytest.approx((1.0 + 0.0 + 0.5 + 1.0 + 0.8) / 5.0, abs=1e-6)


def test_annual_returns_multi_year_calendar_compounding():
    """Calendar-year buckets compound cleanly across year boundaries (2023, 2024, 2025)."""
    # Decision 2023-10 -> return 2023-11; 2023-11 -> 2023-12 (2 months in 2023)
    # Decisions 2023-12..2024-11 -> returns 2024-01..2024-12 (12 months in 2024)
    # Decisions 2024-12..2025-01 -> returns 2025-01..2025-02 (2 months in 2025)
    decision_periods = _periods(2023, 10, 16)
    return_periods = _periods(2023, 11, 16)

    periods = []
    index_points = []
    for i, dp in enumerate(decision_periods):
        rp = return_periods[i]
        yr = rp[:4]
        weight = 0.5 if yr == "2023" else (1.0 if yr == "2024" else 0.25)
        ret = 0.04 if yr == "2023" else (0.01 if yr == "2024" else -0.08)
        periods.append({"period": dp, "target_weight": weight})
        index_points.append({"period": rp, "status": "ready", "value": ret})

    perf = reproduction.compute_performance(
        periods, {"fields": [{"field": "index_return", "points": index_points}]}
    )
    assert perf is not None
    assert perf["return_periods"] == 16
    assert [row["year"] for row in perf["annual_returns"]] == ["2023", "2024", "2025"]

    y2023, y2024, y2025 = perf["annual_returns"]
    assert y2023["months"] == 2
    assert y2023["strategy_return"] == pytest.approx((1.02**2) - 1.0, abs=1e-6)
    assert y2023["benchmark_return"] == pytest.approx((1.04**2) - 1.0, abs=1e-6)
    assert y2023["avg_weight"] == pytest.approx(0.5, abs=1e-6)

    assert y2024["months"] == 12
    assert y2024["strategy_return"] == pytest.approx((1.01**12) - 1.0, abs=1e-6)
    assert y2024["benchmark_return"] == pytest.approx((1.01**12) - 1.0, abs=1e-6)
    assert y2024["excess_return"] == pytest.approx(0.0, abs=1e-6)
    assert y2024["avg_weight"] == pytest.approx(1.0, abs=1e-6)

    assert y2025["months"] == 2
    assert y2025["strategy_return"] == pytest.approx((0.98**2) - 1.0, abs=1e-6)
    assert y2025["benchmark_return"] == pytest.approx((0.92**2) - 1.0, abs=1e-6)
    assert y2025["avg_weight"] == pytest.approx(0.25, abs=1e-6)

    # Product of (1 + annual_return) MUST equal (1 + cumulative_return)!
    prod_strat = 1.0
    prod_bench = 1.0
    for row in perf["annual_returns"]:
        prod_strat *= 1.0 + row["strategy_return"]
        prod_bench *= 1.0 + row["benchmark_return"]
    assert prod_strat - 1.0 == pytest.approx(perf["cumulative_return"], abs=1e-5)
    assert prod_bench - 1.0 == pytest.approx(perf["benchmark_cumulative_return"], abs=1e-5)


def test_fail_closed_edges_missing_incomplete_wipeout_zero_vol_and_zero_dd():
    """Fail-closed on absent/incomplete/gapped/invalid returns; clean None on wipeout, 0 vol, 0 bench DD."""
    base_periods = [
        {"period": "2024-01", "target_weight": 1.0},
        {"period": "2024-02", "target_weight": 1.0},
        {"period": "2024-03", "target_weight": 1.0},
    ]

    # 1. Absent index_return field -> None
    assert reproduction.compute_performance(base_periods, {"fields": []}) is None

    # 2. Fewer than 2 matched next-month return periods -> None
    one_month_cov = {
        "fields": [
            {
                "field": "index_return",
                "points": [
                    {"period": "2024-01", "status": "ready", "value": 0.05},  # same-month ignored
                    {"period": "2024-02", "status": "ready", "value": 0.03},  # only 1 matched
                ],
            }
        ]
    }
    assert reproduction.compute_performance(base_periods, one_month_cov) is None

    # 3. Interior gap in index_return (2024-02 ready, 2024-03 blocked, 2024-04 ready) -> None
    gapped_cov = {
        "fields": [
            {
                "field": "index_return",
                "points": [
                    {"period": "2024-02", "status": "ready", "value": 0.02},
                    {"period": "2024-03", "status": "blocked", "reason": "missing_evidence"},
                    {"period": "2024-04", "status": "ready", "value": 0.03},
                ],
            }
        ]
    }
    assert reproduction.compute_performance(base_periods, gapped_cov) is None

    # 4. Invalid return < -1.0 -> fail-closed None
    invalid_cov = {
        "fields": [
            {
                "field": "index_return",
                "points": [
                    {"period": "2024-02", "status": "ready", "value": -1.2},
                    {"period": "2024-03", "status": "ready", "value": 0.05},
                ],
            }
        ]
    }
    assert reproduction.compute_performance(base_periods, invalid_cov) is None

    # 5. Total wipeout (-100% -> cum <= -1) -> cagr=None, sharpe_zero_rf=None, no crash/NaN!
    wipeout_cov = {
        "fields": [
            {
                "field": "index_return",
                "points": [
                    {"period": "2024-02", "status": "ready", "value": 0.05},
                    {"period": "2024-03", "status": "ready", "value": -1.0},
                ],
            }
        ]
    }
    wipe = reproduction.compute_performance(base_periods, wipeout_cov)
    assert wipe is not None
    assert wipe["cumulative_return"] == -1.0
    assert wipe["cagr"] is None
    assert wipe["benchmark_cagr"] is None
    assert wipe["sharpe_zero_rf"] is None
    assert wipe["max_drawdown"] == -1.0
    contracts.canonical(wipe)  # strictly finite JSON

    # 6. Zero volatility (all 0% cash) & monotonically rising benchmark (0 bench drawdown) -> sharpe=None, dd_red=None
    cash_periods = [
        {"period": "2024-01", "target_weight": 0.0},
        {"period": "2024-02", "target_weight": 0.0},
        {"period": "2024-03", "target_weight": 0.0},
    ]
    rising_cov = {
        "fields": [
            {
                "field": "index_return",
                "points": [
                    {"period": "2024-02", "status": "ready", "value": 0.02},
                    {"period": "2024-03", "status": "ready", "value": 0.03},
                    {"period": "2024-04", "status": "ready", "value": 0.01},
                ],
            }
        ]
    }
    flat = reproduction.compute_performance(cash_periods, rising_cov)
    assert flat is not None
    assert flat["annual_volatility"] == 0.0
    assert flat["sharpe_zero_rf"] is None
    assert flat["benchmark_max_drawdown"] == 0.0
    assert flat["drawdown_reduction_pct"] is None


def test_pb_lf_60_reproduce_with_index_return_and_review_audit(tmp_path):
    """pb_lf_60_inclusive_full attaches honest performance when index_return is in coverage & passes review.audit."""
    # 64 months: 2020-01 .. 2025-04 -> 5 decision periods (2024-12 .. 2025-04), 4 matched next-month returns!
    periods = _periods(2020, 1, 64)
    pb_vals = [round(1.0 + (i + 1) / 100.0, 4) for i in range(59)] + [
        1.55,  # 2024-12: high rank -> triggered -> target=0.8
        1.10,  # 2025-01: low rank -> target=1.0
        1.58,  # 2025-02: high rank -> triggered -> target=0.8
        1.12,  # 2025-03: low rank -> target=1.0
        1.15,  # 2025-04: last decision (no 2025-05 return)
    ]
    ret_vals = [0.01] * 60 + [-0.10, 0.05, -0.05, 0.04]
    period_values = [
        (p, {"pb": pb_vals[i], "index_return": ret_vals[i]}) for i, p in enumerate(periods)
    ]
    rule = {
        "strategy": "pb_lf_60_inclusive_full",
        "market": "H00922.CSI",
        "fields": ["pb", "index_return"],
        "end_month": periods[-1],
        "months": len(periods),
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    cov = _ingest_and_check_coverage(
        tmp_path, market="H00922.CSI", rule=rule, period_values=period_values
    )
    assert cov["status"] == "complete"

    repro_ctx = _make_repro_context(cov)
    run = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        repro_ctx,
    )
    assert run["status"] == "complete"
    assert len(run["periods"]) == 5
    perf = run["performance"]
    assert perf is not None
    assert perf["return_periods"] == 4
    assert perf["start_period"] == "2025-01"
    assert perf["end_period"] == "2025-04"
    # 2024-12 weight 0.8 earns 2025-01 return -0.10 -> -0.08 vs benchmark -0.10
    assert perf["theory_curve"][1]["strategy_nav"] == pytest.approx(0.92, abs=1e-6)
    assert perf["theory_curve"][1]["benchmark_nav"] == pytest.approx(0.90, abs=1e-6)
    assert perf["excess_cumulative_return"] > 0
    assert perf["drawdown_reduction_pct"] is not None and perf["drawdown_reduction_pct"] > 0
    contracts.canonical(run)

    # Independent review.audit still passes cleanly!
    audit_ctx = {
        **repro_ctx,
        "records": [
            *repro_ctx["records"],
            {
                "id": "run_pb_perf",
                "action": "reproduce",
                "mode": "real",
                "actor": "alice",
                "result": run,
            },
        ],
    }
    audited = review.audit(audit_ctx, audit_ctx["records"][-1])
    assert audited["independent"] is True and audited["run_id"] == "run_pb_perf"


def test_gf_five_dim_reproduce_with_coverage_and_readiness_index_return_and_audit(tmp_path):
    """gf_five_dim_dividend computes performance both from coverage fields and 8-field readiness fallback."""
    # Case 1: Subset GF 5-dim with index_return directly inside coverage fields.
    periods = _periods(2024, 1, 9)
    # window_months = 4 -> decisions on 2024-04 .. 2024-09 (6 decision periods, 5 matched next-month returns!)
    pb_vals = [1.0, 2.0, 3.0, 10.0, 0.5, 20.0, 0.4, 30.0, 0.3]
    mfi_vals = [50.0, 50.0, 50.0, 50.0, 50.0, 15.0, 50.0, 50.0, 50.0]
    idx_rets = [0.01, 0.01, 0.01, 0.01, -0.08, 0.06, -0.10, 0.05, -0.04]
    period_values = [
        (p, {"pb": pb_vals[i], "mfi_14": mfi_vals[i], "index_return": idx_rets[i]})
        for i, p in enumerate(periods)
    ]
    rule = {
        "strategy": "gf_five_dim_dividend",
        "strategy_params": {
            "enabled_dimensions": ["valuation", "price_volume"],
            "pct_threshold": 0.8,
            "window_months": 4,
            "mfi_oversold": 20.0,
        },
        "market": "H00922.CSI",
        "fields": ["pb", "mfi_14", "index_return"],
        "end_month": periods[-1],
        "months": len(periods),
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    cov = _ingest_and_check_coverage(
        tmp_path / "gf_sub", market="H00922.CSI", rule=rule, period_values=period_values
    )
    assert cov["status"] == "complete"
    repro_ctx = _make_repro_context(cov)
    run = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        repro_ctx,
    )
    assert run["status"] == "complete"
    assert run["performance"] is not None
    assert run["performance"]["return_periods"] == 5
    assert run["performance"]["start_period"] == "2024-05"
    assert run["performance"]["end_period"] == "2024-09"
    # Strategy dodged -8% (50% weight -> -4%), -10% (0% weight -> 0%), -4% (50% weight -> -2%)!
    assert run["performance"]["excess_cumulative_return"] > 0
    assert run["performance"]["drawdown_reduction_pct"] > 0

    audit_ctx = {
        **repro_ctx,
        "records": [
            *repro_ctx["records"],
            {
                "id": "run_gf_perf",
                "action": "reproduce",
                "mode": "real",
                "actor": "alice",
                "result": run,
            },
        ],
    }
    audited = review.audit(audit_ctx, audit_ctx["records"][-1])
    assert audited["independent"] is True

    # Case 2: Full 8-field GF 5-dim where coverage holds all 8 signal fields and index_return is
    # bound separately in RsiMonthlyStore -> context["readiness"] computes honest performance!
    full_values = [
        (
            p,
            {
                "cpi_yoy": pb_vals[i],
                "cgb_1y_ytm": pb_vals[i],
                "pb": pb_vals[i],
                "dividend_fund_aum": pb_vals[i],
                "dividend_fund_share": pb_vals[i],
                "volatility": pb_vals[i],
                "market_return": -0.02 if pb_vals[i] >= 10.0 else 0.02,
                "mfi_14": mfi_vals[i],
                "index_return": idx_rets[i],
            },
        )
        for i, p in enumerate(periods)
    ]
    full_rule = {
        "strategy": "gf_five_dim_dividend",
        "strategy_params": {
            "enabled_dimensions": ["macro", "valuation", "crowding", "volatility", "price_volume"],
            "pct_threshold": 0.8,
            "window_months": 4,
            "mfi_oversold": 20.0,
        },
        "market": "H00922.CSI",
        "fields": list(ALL_GF_8_FIELDS),
        "end_month": periods[-1],
        "months": len(periods),
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    full_root = tmp_path / "gf_full8"
    cov_full = _ingest_and_check_coverage(
        full_root,
        market="H00922.CSI",
        rule=full_rule,
        period_values=full_values,
        bound_fields=(*ALL_GF_8_FIELDS, "index_return"),
    )
    assert cov_full["status"] == "complete"
    readiness_cb = partial(data_adapter.readiness, SimpleNamespace(root=full_root), "alice")
    run_full = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        _make_repro_context(cov_full, readiness=readiness_cb),
    )
    assert run_full["status"] == "complete"
    assert run_full["performance"] is not None
    assert run_full["performance"]["return_periods"] == 5
    assert run_full["performance"]["start_period"] == "2024-05"
    assert run_full["performance"]["end_period"] == "2024-09"

    # Without readiness callback AND without index_return in coverage -> strictly fail-closed None!
    run_no_ret = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        _make_repro_context(cov_full),
    )
    assert run_no_ret["status"] == "complete"
    assert run_no_ret["performance"] is None
