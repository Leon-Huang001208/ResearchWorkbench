"""Wave 5 Track 2 tests: gf_five_dim_dividend template, PB reduction param, & ingest-workdisk-gf-dims CLI."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import math
import plistlib
import sqlite3
from datetime import UTC, date, datetime, time, timedelta
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.research_web.datahub.monthly_facts import read_monthly_fact
from app.research_web.datahub.rsi_monthly_store import RsiMonthlyStore, calendar_month_end
from app.research_web.research_rsi import (
    coverage,
    data_adapter,
    reproduction,
    review,
)
from app.research_web.store import StoreError
from scripts import rsi_monthly_ingest

ALL_GF_FIELDS = (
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
) -> dict:
    src = source or {"source_id": "upload:" + "b" * 64, "version": "b" * 64}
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
    return {
        "owner": owner,
        "actor": owner,
        "mode": "real",
        "draft": {"source": src, "as_of": "2026-12-30"},
        "records": records,
        "now": "2026-12-30T10:00:00+00:00",
    }


def _ingest_and_check_coverage(
    store_root: Path,
    *,
    market: str,
    rule: dict,
    period_values: list[tuple[str, dict[str, float | None]]],
    source_id: str = "gf_fixture_src",
    bound_fields: tuple[str, ...] | None = None,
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
        source_origin="gf_five_dim_test",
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
    source = {"source_id": "upload:" + "b" * 64, "version": "b" * 64}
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
        "draft": {"source": source, "as_of": "2026-12-30"},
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


def test_gf_five_dim_full_replay_all_position_tiers_and_audit(tmp_path):
    """Full 5-dim GF replay hits 1.0, 0.9, 0.8, 0.6, 0.4, 0.2, 0.1, 0.0 tiers cleanly."""
    # Rolling window = 5 -> inclusive pct >= 0.8 iff current is >= 4 of 5 values in window (rank >= 4).
    # Warmup 4 months (2024-01..2024-04) with baseline values [10, 20, 30, 40].
    # Evaluation months (2024-05..2024-12) control each dimension deterministically:
    #   low value = 5.0 (rank 1 -> 0.2 < 0.8, NOT triggered)
    #   high value = 100.0+idx (strictly highest -> rank 5 -> 1.0 >= 0.8, TRIGGERED)
    periods = _periods(2024, 1, 12)
    # Per-eval-month trigger matrix: (cpi, cgb, pb, aum, share, vol_high, mkt_ret, mfi_14) -> expected weight
    # 2024-05: none triggered -> 1.0
    # 2024-06: cpi only (-0.1) -> 0.9
    # 2024-07: pb only (-0.2) -> 0.8
    # 2024-08: macro full (-0.2) + pb (-0.2) -> 0.6
    # 2024-09: macro (-0.2) + pb (-0.2) + crowding full (-0.2) -> 0.4
    # 2024-10: macro (-0.2) + pb (-0.2) + crowding (-0.2) + vol&down (-0.2) -> 0.2
    # 2024-11: cpi (-0.1) + pb (-0.2) + crowding (-0.2) + vol&down (-0.2) + mfi (-0.2) -> 0.1
    # 2024-12: all 5 dims fully triggered -> 0.0
    spec = [
        (False, False, False, False, False, False, 0.01, 55.0, 1.0),
        (True, False, False, False, False, False, 0.02, 50.0, 0.9),
        (False, False, True, False, False, False, 0.01, 45.0, 0.8),
        (True, True, True, False, False, False, 0.01, 60.0, 0.6),
        (True, True, True, True, True, False, 0.02, 40.0, 0.4),
        (True, True, True, True, True, True, -0.03, 35.0, 0.2),
        (True, False, True, True, True, True, -0.04, 18.0, 0.1),
        (True, True, True, True, True, True, -0.05, 12.0, 0.0),
    ]

    # Build monotonic-low / strictly-high values so rolling window=5 always yields exact rank 1 or rank 5.
    base_warm = [10.0, 20.0, 30.0, 40.0]
    series_vals: dict[str, list[float]] = {f: [] for f in ALL_GF_FIELDS}
    for i in range(4):
        for f in (
            "cpi_yoy",
            "cgb_1y_ytm",
            "pb",
            "dividend_fund_aum",
            "dividend_fund_share",
            "volatility",
        ):
            series_vals[f].append(base_warm[i])
        series_vals["market_return"].append(0.01)
        series_vals["mfi_14"].append(50.0)

    high_counter = 100.0
    low_counter = 5.0
    for cpi_t, cgb_t, pb_t, aum_t, shr_t, vol_t, mkt_ret, mfi_val, _ in spec:
        high_counter += 10.0
        low_counter -= 0.1
        for fname, trig in (
            ("cpi_yoy", cpi_t),
            ("cgb_1y_ytm", cgb_t),
            ("pb", pb_t),
            ("dividend_fund_aum", aum_t),
            ("dividend_fund_share", shr_t),
            ("volatility", vol_t),
        ):
            series_vals[fname].append(high_counter if trig else low_counter)
        series_vals["market_return"].append(mkt_ret)
        series_vals["mfi_14"].append(mfi_val)

    period_values = [
        (p, {f: series_vals[f][idx] for f in ALL_GF_FIELDS}) for idx, p in enumerate(periods)
    ]
    rule = {
        "strategy": "gf_five_dim_dividend",
        "strategy_params": {
            "enabled_dimensions": ["macro", "valuation", "crowding", "volatility", "price_volume"],
            "pct_threshold": 0.8,
            "window_months": 5,
            "mfi_oversold": 20.0,
            "active_only_equal_weight": False,
        },
        "market": "H00922.CSI",
        "fields": list(ALL_GF_FIELDS),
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
    assert run["strategy_template"] == "gf_five_dim_dividend"
    assert run["strategy_label"] == "广发五维度红利择时"
    assert len(run["periods"]) == len(spec)

    actual_weights = [row["target_weight"] for row in run["periods"]]
    expected_weights = [row[-1] for row in spec]
    assert actual_weights == expected_weights
    assert [row["target"] for row in run["periods"]] == expected_weights
    assert run["periods"][0]["triggered"] is False
    assert all(row["triggered"] is True for row in run["periods"][1:])

    # Verify exact schema fields and sub-dimension details.
    p_09 = run["periods"][1]
    assert p_09["period"] == "2024-06"
    assert p_09["dimension_weights"] == {
        "macro": 0.1,
        "valuation": 0.2,
        "crowding": 0.2,
        "volatility": 0.2,
        "price_volume": 0.2,
    }
    assert p_09["dimension_signals"]["macro"]["triggered"] is True
    assert p_09["dimension_signals"]["macro"]["detail"]["cpi_triggered"] is True
    assert p_09["dimension_signals"]["macro"]["detail"]["cgb_triggered"] is False
    assert p_09["active_dimensions"] == [
        "macro",
        "valuation",
        "crowding",
        "volatility",
        "price_volume",
    ]
    assert p_09["effective"] == "next_tradable_time"

    p_00 = run["periods"][-1]
    assert p_00["dimension_weights"] == {
        "macro": 0.0,
        "valuation": 0.0,
        "crowding": 0.0,
        "volatility": 0.0,
        "price_volume": 0.0,
    }
    assert p_00["dimension_signals"]["price_volume"]["triggered"] is True
    assert p_00["dimension_signals"]["price_volume"]["detail"]["mfi_14"] == 12.0

    # Independent review audit replays identically.
    audit_ctx = {
        **repro_ctx,
        "records": [
            *repro_ctx["records"],
            {
                "id": "run_gf",
                "action": "reproduce",
                "mode": "real",
                "actor": "alice",
                "result": run,
            },
        ],
    }
    audited = review.audit(audit_ctx, audit_ctx["records"][-1])
    assert audited["independent"] is True and audited["run_id"] == "run_gf"


def test_gf_five_dim_compound_volatility_and_mfi_signal_binary(tmp_path):
    """Volatility triggers ONLY when vol_pct >= threshold AND market_return < 0.0; mfi_signal <= 0 works."""
    periods = _periods(2024, 1, 8)
    # Warmup 4 months [1.0, 2.0, 3.0, 4.0], then 4 quadrants:
    # 2024-05: vol high (10.0) + market_return = -0.02 (<0)  -> vol triggered (0.0), mfi_signal=1 (0.5) => 0.5
    # 2024-06: vol high (20.0) + market_return = 0.0   (==0) -> vol NOT triggered (0.5), mfi_signal=1 (0.5) => 1.0
    # 2024-07: vol high (30.0) + market_return = +0.03 (>0)  -> vol NOT triggered (0.5), mfi_signal=0 (0.0) => 0.5
    # 2024-08: vol low  (0.5)  + market_return = -0.05 (<0)  -> vol NOT triggered (0.5), mfi_signal=-1 (0.0) => 0.5
    vol_series = [1.0, 2.0, 3.0, 4.0, 10.0, 20.0, 30.0, 0.5]
    mkt_series = [0.01, 0.01, 0.01, 0.01, -0.02, 0.0, 0.03, -0.05]
    sig_series = [1.0, 1.0, 1.0, 1.0, 1.0, 1.0, 0.0, -1.0]
    period_values = [
        (
            p,
            {
                "volatility": vol_series[i],
                "market_return": mkt_series[i],
                "mfi_signal": sig_series[i],
            },
        )
        for i, p in enumerate(periods)
    ]
    rule = {
        "strategy": "gf_five_dim_dividend",
        "strategy_params": {
            "enabled_dimensions": ["volatility", "price_volume"],
            "pct_threshold": 0.8,
            "window_months": 5,
        },
        "market": "H00922.CSI",
        "fields": ["volatility", "market_return", "mfi_signal"],
        "end_month": periods[-1],
        "months": len(periods),
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    cov = _ingest_and_check_coverage(
        tmp_path, market="H00922.CSI", rule=rule, period_values=period_values
    )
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
        _make_repro_context(cov),
    )
    assert run["status"] == "complete"
    p_down, p_zero, p_up, p_low_vol = run["periods"]

    assert p_down["dimension_signals"]["volatility"]["triggered"] is True
    assert p_down["dimension_weights"] == {"volatility": 0.0, "price_volume": 0.5}
    assert p_down["target_weight"] == 0.5

    assert p_zero["dimension_signals"]["volatility"]["detail"]["vol_high"] is True
    assert p_zero["dimension_signals"]["volatility"]["detail"]["market_down"] is False
    assert p_zero["dimension_signals"]["volatility"]["triggered"] is False
    assert p_zero["target_weight"] == 1.0

    assert p_up["dimension_signals"]["volatility"]["triggered"] is False
    assert p_up["dimension_signals"]["price_volume"]["triggered"] is True
    assert p_up["dimension_signals"]["price_volume"]["detail"]["field"] == "mfi_signal"
    assert p_up["target_weight"] == 0.5

    assert p_low_vol["dimension_signals"]["volatility"]["detail"]["vol_high"] is False
    assert p_low_vol["dimension_signals"]["volatility"]["detail"]["market_down"] is True
    assert p_low_vol["dimension_signals"]["volatility"]["triggered"] is False
    assert p_low_vol["dimension_signals"]["price_volume"]["triggered"] is True
    assert p_low_vol["target_weight"] == 0.5


def test_gf_valuation_only_subset_and_pb_optional_reduction(tmp_path):
    """Single-module enabled_dimensions=['valuation'] and pb_lf_60_inclusive_full reduction=1.0."""
    periods = _periods(2020, 1, 61)
    # First 59 months: 1.01..1.59 (ascending)
    # Month 60 (idx 59): 1.48 -> rank 48/60 = 0.80 >= 0.8 -> triggered!
    # Month 61 (idx 60): 1.20 -> rank < 48/60 -> not triggered!
    pb_vals = [round(1.0 + (i + 1) / 100.0, 4) for i in range(59)] + [1.48, 1.20]
    period_values = [(p, {"pb": pb_vals[i]}) for i, p in enumerate(periods)]

    gf_rule = {
        "strategy": "gf_five_dim_dividend",
        "strategy_params": {
            "enabled_dimensions": ["valuation"],
            "pct_threshold": 0.8,
            "window_months": 60,
        },
        "market": "H00922.CSI",
        "fields": ["pb"],
        "end_month": periods[-1],
        "months": len(periods),
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    cov_gf = _ingest_and_check_coverage(
        tmp_path / "gf_val", market="H00922.CSI", rule=gf_rule, period_values=period_values
    )
    gf_run = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        _make_repro_context(cov_gf),
    )
    assert gf_run["status"] == "complete"
    assert len(gf_run["periods"]) == 2
    assert gf_run["periods"][0]["active_dimensions"] == ["valuation"]
    assert gf_run["periods"][0]["triggered"] is True
    assert gf_run["periods"][0]["target_weight"] == 0.0
    assert gf_run["periods"][0]["dimension_weights"] == {"valuation": 0.0}
    assert gf_run["periods"][1]["triggered"] is False
    assert gf_run["periods"][1]["target_weight"] == 1.0
    assert gf_run["periods"][1]["dimension_weights"] == {"valuation": 1.0}

    # pb_lf_60_inclusive_full honors optional strategy_params["reduction"] = 1.0 (standalone cash)
    # while keeping default reduction = 0.2 bit-for-bit identical.
    pb_rule_full_cash = {
        "strategy": "pb_lf_60_inclusive_full",
        "strategy_params": {"reduction": 1.0},
        "market": "H00922.CSI",
        "fields": ["pb"],
        "end_month": periods[-1],
        "months": len(periods),
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    cov_pb = _ingest_and_check_coverage(
        tmp_path / "pb_full",
        market="H00922.CSI",
        rule=pb_rule_full_cash,
        period_values=period_values,
    )
    pb_run = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        _make_repro_context(cov_pb),
    )
    assert pb_run["status"] == "complete"
    assert pb_run["parameters"]["reduction"] == 1.0
    assert pb_run["periods"][0]["triggered"] is True
    assert pb_run["periods"][0]["target"] == 0.0
    assert pb_run["periods"][1]["target"] == 1.0

    # Invalid PB reduction (<= 0 or > 1) fails closed cleanly.
    bad_pb_rule = {**pb_rule_full_cash, "strategy_params": {"reduction": 1.5}}
    cov_bad = _ingest_and_check_coverage(
        tmp_path / "pb_bad", market="H00922.CSI", rule=bad_pb_rule, period_values=period_values
    )
    bad_run = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        _make_repro_context(cov_bad),
    )
    assert bad_run["status"] == "blocked"
    assert "reduction" in bad_run["gaps"][0]["blocked"]


def test_gf_active_only_equal_weight_vs_default_fail_closed_missing_dimensions(tmp_path):
    """Default mode MUST block on missing dimensions; active_only_equal_weight=True reweights active dims."""
    periods = _periods(2024, 1, 6)
    # Only valuation (pb) and price_volume (mfi_14) have data; crowding/macro/volatility missing.
    # Warmup for window_months=4: months 0..2 only price_volume is active; months 3..5 both valuation & price_volume active.
    pb_vals = [1.0, 2.0, 3.0, 10.0, 0.5, 20.0]
    mfi_vals = [50.0, 15.0, 50.0, 50.0, 10.0, 10.0]
    period_values = [
        (
            p,
            {
                "pb": pb_vals[i],
                "mfi_14": mfi_vals[i],
                "cpi_yoy": None,
                "cgb_1y_ytm": None,
            },
        )
        for i, p in enumerate(periods)
    ]

    # 1. Default strict fail-closed (active_only_equal_weight=False) -> blocked with exact missing fields.
    strict_rule = {
        "strategy": "gf_five_dim_dividend",
        "strategy_params": {
            "enabled_dimensions": ["macro", "valuation", "price_volume"],
            "pct_threshold": 0.8,
            "window_months": 4,
            "active_only_equal_weight": False,
        },
        "market": "H00922.CSI",
        "fields": ["cpi_yoy", "cgb_1y_ytm", "pb", "mfi_14"],
        "end_month": periods[-1],
        "months": len(periods),
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    cov_strict = _ingest_and_check_coverage(
        tmp_path / "strict", market="H00922.CSI", rule=strict_rule, period_values=period_values
    )
    assert cov_strict["status"] == "partial"
    blocked = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        _make_repro_context(cov_strict),
    )
    assert blocked["status"] == "blocked"
    assert blocked["periods"] == []
    assert "cpi_yoy" in blocked["gaps"][0]["blocked"]
    assert "cgb_1y_ytm" in blocked["gaps"][0]["blocked"]

    # 2. Explicit active_only_equal_weight=True -> only complete dimensions participate equally per period!
    active_rule = {
        **strict_rule,
        "strategy_params": {
            **strict_rule["strategy_params"],
            "active_only_equal_weight": True,
        },
    }
    cov_active = _ingest_and_check_coverage(
        tmp_path / "active_only", market="H00922.CSI", rule=active_rule, period_values=period_values
    )
    active_run = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        _make_repro_context(cov_active),
    )
    assert active_run["status"] == "complete"
    assert len(active_run["periods"]) == 6
    # Month 0 (2024-01): only price_volume active (mfi=50 > 20) -> weight 1.0
    assert active_run["periods"][0]["active_dimensions"] == ["price_volume"]
    assert active_run["periods"][0]["target_weight"] == 1.0
    # Month 1 (2024-02): only price_volume active (mfi=15 <= 20) -> weight 0.0
    assert active_run["periods"][1]["active_dimensions"] == ["price_volume"]
    assert active_run["periods"][1]["target_weight"] == 0.0
    # Month 3 (2024-04): valuation (pb=10.0 rank 4/4=1.0 -> cash 0.0) & price_volume (mfi=50 -> 0.5) => 0.5
    assert active_run["periods"][3]["active_dimensions"] == ["valuation", "price_volume"]
    assert active_run["periods"][3]["dimension_weights"] == {"valuation": 0.0, "price_volume": 0.5}
    assert active_run["periods"][3]["target_weight"] == 0.5
    # Month 4 (2024-05): valuation (pb=0.5 -> 0.5) & price_volume (mfi=10 -> 0.0) => 0.5
    assert active_run["periods"][4]["dimension_weights"] == {"valuation": 0.5, "price_volume": 0.0}
    # Month 5 (2024-06): both triggered => 0.0
    assert active_run["periods"][5]["target_weight"] == 0.0

    # 3. active_only_equal_weight=True with ZERO active dimensions -> STILL fail-closed blocked!
    zero_active_rule = {
        "strategy": "gf_five_dim_dividend",
        "strategy_params": {
            "enabled_dimensions": ["valuation"],
            "pct_threshold": 0.8,
            "window_months": 12,  # Only 6 months available -> 0 active dims!
            "active_only_equal_weight": True,
        },
        "market": "H00922.CSI",
        "fields": ["pb"],
        "end_month": periods[-1],
        "months": len(periods),
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    cov_zero = _ingest_and_check_coverage(
        tmp_path / "zero_active",
        market="H00922.CSI",
        rule=zero_active_rule,
        period_values=[(p, {"pb": pb_vals[i]}) for i, p in enumerate(periods)],
    )
    blocked_zero = reproduction.apply(
        "reproduce",
        {
            "coverage_id": "cov1",
            "assignment_id": "asgn1",
            "variant": "original",
            "parameters": {},
            "tolerance": {"absolute": 0, "relative": 0},
            "sample_use": "holdout",
        },
        _make_repro_context(cov_zero),
    )
    assert blocked_zero["status"] == "blocked"
    assert blocked_zero["periods"] == []
    assert "active_dimensions=0" in blocked_zero["gaps"][0]["blocked"]


def test_gf_single_param_innovation_pct_threshold_first_divergence_compare(tmp_path):
    """Innovation pct_threshold=0.75 detects exact first-divergence period across target_weight & dimension_weights."""
    # Rolling window = 4:
    # 2024-01..2024-03: [1.0, 2.0, 4.0]
    # 2024-04 (idx 3): pb = 1.5 -> rank 2/4 = 0.50 (both 0.8 and 0.75 NOT triggered -> 1.0)
    # 2024-05 (idx 4): window [2.0, 4.0, 1.5, 3.0] -> pb = 3.0 -> rank 3/4 = 0.75!
    #   Under original pct_threshold=0.8:  0.75 < 0.8  -> NOT triggered (weight 1.0)
    #   Under innovation pct_threshold=0.75: 0.75 >= 0.75 -> TRIGGERED (weight 0.5)
    #   Exact first divergence = 2024-05!
    periods = _periods(2024, 1, 5)
    pb_vals = [1.0, 2.0, 4.0, 1.5, 3.0]
    mfi_vals = [50.0, 50.0, 50.0, 50.0, 50.0]
    period_values = [(p, {"pb": pb_vals[i], "mfi_14": mfi_vals[i]}) for i, p in enumerate(periods)]

    rule = {
        "strategy": "gf_five_dim_dividend",
        "strategy_params": {
            "enabled_dimensions": ["valuation", "price_volume"],
            "pct_threshold": 0.8,
            "window_months": 4,
            "mfi_oversold": 20.0,
        },
        "market": "H00922.CSI",
        "fields": ["pb", "mfi_14"],
        "end_month": periods[-1],
        "months": len(periods),
        "frequency": "monthly",
        "decision": "month_end_utc",
    }
    cov = _ingest_and_check_coverage(
        tmp_path, market="H00922.CSI", rule=rule, period_values=period_values
    )
    repro_ctx = _make_repro_context(cov)
    base_payload = {
        "coverage_id": "cov1",
        "assignment_id": "asgn1",
        "variant": "original",
        "parameters": {},
        "tolerance": {"absolute": 0, "relative": 0},
        "sample_use": "holdout",
    }
    orig = reproduction.apply("reproduce", base_payload, repro_ctx)
    innov = reproduction.apply(
        "reproduce",
        {**base_payload, "variant": "innovation", "parameters": {"pct_threshold": 0.75}},
        repro_ctx,
    )
    assert orig["status"] == "complete" and innov["status"] == "complete"
    assert [p["target_weight"] for p in orig["periods"]] == [1.0, 1.0]
    assert [p["target_weight"] for p in innov["periods"]] == [1.0, 0.5]

    cmp_ctx = {
        **repro_ctx,
        "records": [
            *repro_ctx["records"],
            {
                "id": "run_orig",
                "action": "reproduce",
                "mode": "real",
                "actor": "alice",
                "result": orig,
            },
            {
                "id": "run_innov",
                "action": "reproduce",
                "mode": "real",
                "actor": "alice",
                "result": innov,
            },
        ],
    }
    cmp_res = reproduction.apply("compare", {"run_ids": ["run_orig", "run_innov"]}, cmp_ctx)
    assert cmp_res["status"] == "complete"
    assert cmp_res["strategy_template"] == "gf_five_dim_dividend"
    assert cmp_res["strategy_label"] == "广发五维度红利择时"
    assert cmp_res["first_difference"] == "2024-05"
    assert "target_weight" in cmp_res["reason"]
    assert "dimension_weights" in cmp_res["reason"]
    assert cmp_res["impact"][0]["action_changed"] is True
    assert cmp_res["impact"][0]["values"]["target_weight"] == [1.0, 0.5]
    assert cmp_res["impact"][0]["values"]["dimension_weights"] == [
        {"valuation": 0.5, "price_volume": 0.5},
        {"valuation": 0.0, "price_volume": 0.5},
    ]
    assert cmp_res["parameter_differences"][0]["changes"] == {"pct_threshold": [0.8, 0.75]}

    # Multi-parameter innovation override must be rejected (422).
    with pytest.raises(StoreError) as exc_info:
        reproduction.apply(
            "reproduce",
            {
                **base_payload,
                "variant": "innovation",
                "parameters": {"pct_threshold": 0.75, "mfi_oversold": 25.0},
            },
            repro_ctx,
        )
    assert exc_info.value.status == 422


def _create_isolated_pit_lake(db_path: Path) -> Path:
    """Build an isolated offline SQLite PIT-lake fixture mirroring WorkDisk schema."""
    conn = sqlite3.connect(str(db_path))
    conn.executescript("""
        CREATE TABLE macro_series_pit (
            series_id TEXT NOT NULL,
            business_date TEXT NOT NULL,
            available_at TEXT NOT NULL,
            pit_basis TEXT,
            value REAL,
            frequency TEXT,
            release_lag_days INTEGER,
            source TEXT
        );
        CREATE TABLE bond_daily_raw (
            symbol TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            bond_type TEXT,
            ytm REAL,
            close REAL,
            available_at TEXT,
            pit_basis TEXT,
            source TEXT
        );
        CREATE TABLE bars_daily_raw (
            symbol TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            asset_type TEXT,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            volume REAL,
            pb_mrq REAL,
            available_at TEXT,
            pit_basis TEXT,
            source TEXT
        );
    """)
    # 1. CN_CPI_YOY with realistic 1-month publication lag (business_date in M -> available_at in M+1)
    conn.executemany(
        "INSERT INTO macro_series_pit VALUES ('CN_CPI_YOY', ?, ?, 'official_release', ?, 'monthly', 18, 'akshare_macro')",
        [
            ("2024-12-28", "2025-01-15", 0.1),
            ("2025-01-28", "2025-02-15", 0.5),
            ("2025-02-28", "2025-03-15", -0.7),
            ("2025-03-28", "2025-04-15", -0.1),
        ],
    )
    # 2. CN_BOND_1Y daily YTM across 2025-01..2025-04 (testing 1-trading-day lag)
    bond_rows = [
        ("2025-01-26", 1.25),
        ("2025-01-27", 1.30),  # 2nd-to-last trading day in Jan -> lagged value for 2025-01!
        ("2025-01-28", 1.35),  # last trading day in Jan
        ("2025-02-27", 1.42),  # lagged value for 2025-02!
        ("2025-02-28", 1.48),
        ("2025-03-28", 1.55),  # lagged value for 2025-03!
        ("2025-03-31", 1.60),
        ("2025-04-29", 1.50),  # lagged value for 2025-04!
        ("2025-04-30", 1.52),
    ]
    conn.executemany(
        "INSERT INTO bond_daily_raw VALUES ('CN_BOND_1Y', ?, 'gov', ?, ?, ?, 'official_release', 'akshare_bond_china_yield')",
        [(d, y, y, d) for d, y in bond_rows],
    )
    # 3. H00922.CSI daily bars (~85 weekdays across 2025-01-02..2025-04-30) -> enough for 60d vol & MFI(14), pb_mrq=NULL
    cur = date(2025, 1, 2)
    idx_bars = []
    step = 0
    price = 5000.0
    while cur <= date(2025, 4, 30):
        if cur.weekday() < 5:
            # Alternating slight moves so volatility > 0 and MFI(14) is strictly finite in (0, 100)
            delta = 15.0 if step % 3 != 0 else -12.0
            price = max(1000.0, price + delta)
            idx_bars.append(
                (
                    "H00922.CSI",
                    cur.isoformat(),
                    "benchmark",
                    price - 5.0,
                    price + 10.0,
                    price - 10.0,
                    price,
                    1_000_000.0 + step * 1000.0,
                    None,
                    cur.isoformat(),
                    "exchange_close",
                    "fixture_idx",
                )
            )
            step += 1
        cur += timedelta(days=1)
    conn.executemany(
        "INSERT INTO bars_daily_raw VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        idx_bars,
    )
    # 4. 000985.CSI benchmark closes + 000985.SZ stock decoy (MUST NOT be mistaken for 000985.CSI!)
    mkt_bars = [
        ("000985.CSI", "2025-01-28", "benchmark", 5000.0, 5010.0, 4990.0, 5000.0, 100.0, None),
        (
            "000985.CSI",
            "2025-02-28",
            "benchmark",
            5100.0,
            5110.0,
            5090.0,
            5100.0,
            100.0,
            None,
        ),  # +2%
        (
            "000985.CSI",
            "2025-03-31",
            "benchmark",
            4845.0,
            4855.0,
            4835.0,
            4845.0,
            100.0,
            None,
        ),  # -5%
        (
            "000985.CSI",
            "2025-04-30",
            "benchmark",
            4845.0,
            4855.0,
            4835.0,
            4845.0,
            100.0,
            None,
        ),  # 0%
        # Stock decoy with same code prefix:
        ("000985.SZ", "2025-01-28", "stock", 10.0, 11.0, 9.0, 10.0, 100.0, 1.5),
        ("000985.SZ", "2025-02-28", "stock", 99.0, 99.0, 99.0, 99.0, 100.0, 1.5),
    ]
    conn.executemany(
        "INSERT INTO bars_daily_raw VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'exchange_close', 'fixture_mkt')",
        [(*row, row[1]) for row in mkt_bars],
    )
    conn.commit()
    conn.close()
    return db_path


def test_ingest_workdisk_gf_dims_cli_offline_fixture_and_uuid_guard(tmp_path):
    """Offline unit test for ingest-workdisk-gf-dims: read-only, exact PIT lag, honest absent report, UUID guard."""
    lake_db = _create_isolated_pit_lake(tmp_path / "pit_lake.sqlite3")
    before_sha = hashlib.sha256(lake_db.read_bytes()).hexdigest()
    store_root = tmp_path / "monthly_store"

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = rsi_monthly_ingest.main(
            [
                "ingest-workdisk-gf-dims",
                "--store-root",
                str(store_root),
                "--lake-db",
                str(lake_db),
                "--market",
                "H00922.CSI",
                "--source-id",
                "workdisk_gf_dims",
                "--vintage-grade",
                "official_vintage_archive",
                "--cgb-lag-days",
                "1",
                "--json",
            ]
        )
    assert rc == 0
    report = json.loads(buf.getvalue())
    assert report["ok"] is True
    assert report["provenance_mode"] == "historical_vintage"
    assert report["vintage_grade"] == "official_vintage_archive"
    assert report["workdisk_identity"]["workdisk_checked"] is False
    # Macro, volatility, and price_volume are ingested; valuation (pb_mrq=NULL) and crowding are honestly absent!
    assert set(report["ingested_dimensions"]) == {"macro", "volatility", "price_volume"}
    assert set(report["absent_dimensions"]) == {"valuation", "crowding"}
    assert report["dimensions"]["valuation"]["fields"]["pb"]["status"] == "absent"
    assert report["dimensions"]["crowding"]["fields"]["dividend_fund_aum"]["status"] == "absent"

    # Fixture lake DB MUST remain 100% unmodified (read-only mode=ro).
    assert hashlib.sha256(lake_db.read_bytes()).hexdigest() == before_sha

    # Verify stored monthly facts & exact PIT values via RsiMonthlyStore.
    store = RsiMonthlyStore(store_root)
    store.grant_binding(
        "alice",
        "H00922.CSI",
        role="original",
        source_id="workdisk_gf_dims",
        fields=("cpi_yoy", "cgb_1y_ytm", "volatility", "market_return", "mfi_14"),
        provenance_mode="historical_vintage",
    )

    cutoff_feb = datetime(2025, 2, 28, 23, 59, 59, 999999, tzinfo=UTC)
    cpi_feb = read_monthly_fact(
        lambda: store.resolve_binding("alice", "cpi_yoy"),
        "alice",
        "cpi_yoy",
        date(2025, 2, 28),
        cutoff_feb,
    )
    assert cpi_feb["status"] == "ready"
    assert cpi_feb["value"] == pytest.approx(0.5)  # Jan CPI released on 2025-02-15!
    assert cpi_feb["observed_trading_date"] == "2025-02-15"

    cgb_feb = read_monthly_fact(
        lambda: store.resolve_binding("alice", "cgb_1y_ytm"),
        "alice",
        "cgb_1y_ytm",
        date(2025, 2, 28),
        cutoff_feb,
    )
    assert cgb_feb["status"] == "ready"
    assert cgb_feb["value"] == pytest.approx(
        1.42
    )  # 1-trading-day lag (2025-02-27), observed on 2025-02-28!
    assert cgb_feb["observed_trading_date"] == "2025-02-28"

    mkt_mar = read_monthly_fact(
        lambda: store.resolve_binding("alice", "market_return"),
        "alice",
        "market_return",
        date(2025, 3, 31),
        datetime(2025, 3, 31, 23, 59, 59, 999999, tzinfo=UTC),
    )
    assert mkt_mar["status"] == "ready"
    assert mkt_mar["value"] == pytest.approx(-0.05)  # 4845 / 5100 - 1

    cutoff_apr = datetime(2025, 4, 30, 23, 59, 59, 999999, tzinfo=UTC)
    vol_apr = read_monthly_fact(
        lambda: store.resolve_binding("alice", "volatility"),
        "alice",
        "volatility",
        date(2025, 4, 30),
        cutoff_apr,
    )
    assert vol_apr["status"] == "ready" and vol_apr["value"] > 0.0

    mfi_apr = read_monthly_fact(
        lambda: store.resolve_binding("alice", "mfi_14"),
        "alice",
        "mfi_14",
        date(2025, 4, 30),
        cutoff_apr,
    )
    assert mfi_apr["status"] == "ready"
    assert math.isfinite(mfi_apr["value"]) and 0.0 <= mfi_apr["value"] <= 100.0

    # WorkDisk APFS UUID guard fails closed on UUID mismatch.
    fake_plist = plistlib.dumps(
        {"VolumeUUID": "00000000-0000-0000-0000-000000000000", "FilesystemType": "apfs"}
    )
    fake_proc = SimpleNamespace(stdout=fake_plist, returncode=0)
    with (
        patch.object(Path, "exists", return_value=True),
        patch.object(rsi_monthly_ingest.subprocess, "run", return_value=fake_proc),
    ):
        err_buf = io.StringIO()
        with contextlib.redirect_stdout(err_buf):
            rc_err = rsi_monthly_ingest.main(
                [
                    "ingest-workdisk-gf-dims",
                    "--store-root",
                    str(store_root),
                    "--lake-db",
                    "/Volumes/WorkDisk/Data/RWB/a_share_research_lake/lake/research.sqlite3",
                    "--json",
                ]
            )
        assert rc_err == 1
        err_payload = json.loads(err_buf.getvalue())
        assert err_payload["ok"] is False
        assert "workdisk_identity_mismatch" in err_payload["error"]
