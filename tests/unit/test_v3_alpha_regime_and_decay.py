"""Offline deterministic unit tests for V3 Wave 2 · Track V3-B:
- V3-B.1: Multi-broad-index hysteresis market soil model (strict prefix causality, anti-jitter, 5-state & bond_daily_raw ERP)
- V3-B.2: 160-factor V3 catalog, true Barra CNE6 time-series attribution, Huayuan paper screening, and no-lightgbm/sklearn graceful fallback
- V3-B.3: Classified Decay Monitor (`defensive_shield` vs `equity_offensive`) & zero-contradiction Decay↔Meta closed loop
- V3-B.4: 6 high-elasticity right-side main-wave frameworks (`fw_23..fw_28`), real `bond_daily_raw` shield & dual-profile Meta-Regime

100% isolated on `tmp_path` — NEVER touches `/Volumes/WorkDisk` (Linux CI & RWB shared test env safe).
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from research_engine.features.market_regime_and_fan import (
    apply_causal_hysteresis_regime,
    compute_and_store_market_regime,
    is_defensive_regime,
    normalize_regime_5state,
)
from research_engine.frameworks.meta_scheduler import (
    diagnose_meta_regime_schedule,
    simulate_meta_regime_portfolio,
)
from research_engine.frameworks.strategy_miner import (
    ALL_CANDIDATE_FRAMEWORKS_V3,
    CANDIDATE_FRAMEWORKS,
    RIGHT_SIDE_HIGH_BETA_FRAMEWORKS,
    mine_evergreen_frameworks,
)
from research_engine.ingest.lake_store import ensure_databases, upsert_many
from research_engine.ops.decay_monitor import (
    evaluate_framework_decay_light,
    evaluate_strategy_decay,
    generate_weekly_allocation_brief,
    reconcile_schedule_with_decay,
    verify_decay_meta_consistency,
)
from research_engine.quant.factor_catalog_v3 import FACTOR_REGISTRY_V3
from research_engine.quant.factor_engine import (
    build_pit_factor_panel_from_lake,
    evaluate_factor_batch_fast,
    run_rolling_multifactor_models,
)
from research_engine.quant.paper_reproduction import screen_huayuan_paper_catalog


def _build_v3_synthetic_lake(tmp_path: Path, *, n_days: int = 160) -> tuple[Path, Path]:
    """Create a rich, deterministic synthetic Option-A SQLite lake with 4 benchmarks, bond_daily_raw, CNE6 & papers."""
    lake_root = tmp_path / "v3_synth_lake"
    db_path = lake_root / "lake" / "research.sqlite3"
    knowledge_path = lake_root / "knowledge" / "knowledge.sqlite3"
    knowledge_path.parent.mkdir(parents=True, exist_ok=True)
    ensure_databases(db_path=db_path, knowledge_path=knowledge_path)

    rng = np.random.default_rng(2026)
    dates = pd.bdate_range("2020-01-02", periods=n_days).strftime("%Y-%m-%d").tolist()
    sectors = ["电子", "银行", "医药生物", "有色金属", "食品饮料"]
    n_stocks = 35
    symbols = [f"{600001 + i:06d}.SH" for i in range(n_stocks)]

    dim_rows = []
    bar_rows = []
    adj_rows = []
    fin_rows = []
    hld_rows = []
    veto_rows = []

    latent_q = np.linspace(-1.0, 1.5, n_stocks)
    for idx, sym in enumerate(symbols):
        sec = sectors[idx % len(sectors)]
        dim_rows.append(
            (
                sym,
                sym.split(".")[0],
                f"样本股{idx:02d}",
                "stock",
                "SH",
                "MAIN",
                sec,
                sec,
                "2010-01-01",
                None,
                0,
                0,
                "test",
                dates[-1],
                "synthetic",
                "{}",
            )
        )
        px = 12.0 + idx * 0.4
        for d_i, dt in enumerate(dates):
            # Phase 0 (0..59): range; Phase 1 (60..94): bear crash; Phase 2 (95..124): rebound; Phase 3 (125..): bull
            if 60 <= d_i < 95:
                drift = -0.0065
            elif 95 <= d_i < 125:
                drift = 0.0045
            elif d_i >= 125:
                drift = 0.0055
            else:
                drift = 0.0005
            ret = float(drift + latent_q[idx] * 0.001 + rng.normal(0.0, 0.012))
            pre = px
            px = max(2.0, px * (1.0 + ret))
            hi = max(pre, px) * 1.01
            lo = min(pre, px) * 0.99
            vol = float(1_800_000 + rng.integers(0, 400_000))
            amt = float(px * vol)
            pe = max(6.0, 26.0 - latent_q[idx] * 6.0)
            pb = max(0.8, 3.0 - latent_q[idx] * 0.6)
            bar_rows.append(
                (
                    sym,
                    dt,
                    "stock",
                    round(pre, 4),
                    round(hi, 4),
                    round(lo, 4),
                    round(px, 4),
                    round(pre, 4),
                    vol,
                    amt,
                    round(1.6 + abs(rng.normal(0, 0.3)), 3),
                    round(ret * 100.0, 3),
                    round(pe, 2),
                    round(pb, 2),
                    2.0,
                    0,
                    dt,
                    "official_release",
                    "synthetic",
                )
            )
            if d_i == 0:
                adj_rows.append(
                    (
                        sym,
                        dt,
                        1.0,
                        1.0,
                        None,
                        0.0,
                        0.0,
                        1.0,
                        "synthetic",
                        dt,
                        "official_release",
                        "synthetic",
                    )
                )
            if idx == n_stocks - 1:
                veto_rows.append((sym, dt, dt, "official_release", 1, '["ST_RISK"]', "synthetic"))

        fin_rows.append(
            (
                sym,
                "2019-12-31",
                "2020-01-10",
                "official_release",
                "profit",
                "roe_avg",
                round(0.10 + latent_q[idx] * 0.05, 4),
                None,
                "CNY",
                "ratio",
                round(0.10 + latent_q[idx] * 0.05, 4),
                1e8,
                0.12,
                0.32,
                1.1,
                None,
                None,
                None,
                None,
                None,
                None,
                "{}",
                "synthetic",
            )
        )
        fin_rows.append(
            (
                sym,
                "2019-12-31",
                "2020-01-10",
                "official_release",
                "growth",
                "yoy_ni",
                round(0.15 + latent_q[idx] * 0.12, 4),
                None,
                "CNY",
                "ratio",
                None,
                None,
                None,
                None,
                None,
                round(0.15 + latent_q[idx] * 0.12, 4),
                0.1,
                None,
                None,
                None,
                None,
                "{}",
                "synthetic",
            )
        )
        hld_rows.append(
            (
                sym,
                "2019-12-31",
                "2020-01-10",
                "official_release",
                "holder_count",
                "__ALL__",
                "all_shareholders",
                18000,
                round(-latent_q[idx] * 4.0, 2),
                1200.0,
                None,
                None,
                "{}",
                "synthetic",
            )
        )

    # 4 broad benchmarks + high-beta ETFs + bond/gold ETFs + 5 SW1 sectors
    idx_defs = [
        ("000300.SH", "沪深300", "benchmark"),
        ("000905.SH", "中证500", "benchmark"),
        ("000852.SH", "中证1000", "benchmark"),
        ("399006.SZ", "创业板指", "benchmark"),
        ("510300.SH", "沪深300ETF", "etf"),
        ("159915.SZ", "创业板ETF", "etf"),
        ("588000.SH", "科创50ETF", "etf"),
        ("512480.SH", "半导体ETF", "etf"),
        ("510880.SH", "红利ETF", "etf"),
        ("511010.SH", "国债ETF", "etf"),
        ("511260.SH", "十年国债ETF", "etf"),
        ("518880.SH", "黄金ETF", "etf"),
        ("801080.SI", "电子", "sw1"),
        ("801780.SI", "银行", "sw1"),
        ("801150.SI", "医药生物", "sw1"),
        ("801050.SI", "有色金属", "sw1"),
        ("801120.SI", "食品饮料", "sw1"),
    ]
    bond_rows = []
    for sym, nm, kind in idx_defs:
        dim_rows.append(
            (
                sym,
                sym.split(".")[0],
                nm,
                kind,
                "SH",
                "NA",
                nm if kind == "sw1" else None,
                None,
                "2010-01-01",
                None,
                0,
                0,
                kind,
                dates[-1],
                "synthetic",
                "{}",
            )
        )
        px = 100.0
        for d_i, dt in enumerate(dates):
            if sym in {"511010.SH", "511260.SH", "518880.SH"}:
                drift = 0.0008 if (60 <= d_i < 95) else 0.0004
            elif 60 <= d_i < 95:
                drift = -0.006
            elif d_i >= 95:
                drift = 0.0045
            else:
                drift = 0.0005
            px = max(10.0, px * (1.0 + drift + float(rng.normal(0.0, 0.006))))
            bar_rows.append(
                (
                    sym,
                    dt,
                    kind,
                    px,
                    px * 1.005,
                    px * 0.995,
                    px,
                    px,
                    1e6,
                    1e8,
                    0.5,
                    drift * 100.0,
                    None,
                    None,
                    None,
                    0,
                    dt,
                    "official_release",
                    "synthetic",
                )
            )
            if sym in {"511010.SH", "511260.SH", "518880.SH"}:
                btype = "gold_etf" if sym == "518880.SH" else "gov"
                bond_rows.append(
                    (
                        sym,
                        dt,
                        btype,
                        px,
                        px * 1.002,
                        px * 0.998,
                        px,
                        px,
                        px,
                        None,
                        1e6,
                        1e8,
                        dt,
                        "official_release",
                        "{}",
                        "synthetic",
                    )
                )

    # Real CN_BOND_10Y yield curve in bond_daily_raw
    y10 = 3.0
    for d_i, dt in enumerate(dates):
        y10 = max(1.6, y10 - 0.003 if d_i >= 60 else y10 + 0.001)
        bond_rows.append(
            (
                "CN_BOND_10Y",
                dt,
                "gov",
                y10,
                y10,
                y10,
                y10,
                y10,
                y10,
                y10,
                0.0,
                0.0,
                dt,
                "official_release",
                "{}",
                "synthetic",
            )
        )

    # Synthetic Barra CNE6 daily factor returns
    cne6_rows = []
    for dt in dates:
        for fn in (
            "beta",
            "size",
            "midcap",
            "momentum",
            "resvol",
            "btop",
            "earnyild",
            "liquidity",
            "growth",
            "leverage",
            "profitability",
            "short_term_reversal",
        ):
            cne6_rows.append(
                (dt, fn, dt, "official_release", float(rng.normal(0.0, 0.005)), "{}", "synthetic")
            )

    with sqlite3.connect(db_path) as conn:
        upsert_many(
            conn,
            "dim_assets",
            [
                "symbol",
                "code",
                "name",
                "asset_type",
                "exchange",
                "board_type",
                "sector_sw1",
                "sector_sw2",
                "list_date",
                "delist_date",
                "is_st",
                "is_golden_50",
                "tag",
                "as_of_date",
                "source",
                "extra_json",
            ],
            dim_rows,
        )
        upsert_many(
            conn,
            "bars_daily_raw",
            [
                "symbol",
                "trade_date",
                "asset_type",
                "open",
                "high",
                "low",
                "close",
                "preclose",
                "volume",
                "amount",
                "turnover_rate_pct",
                "pct_chg",
                "pe_ttm",
                "pb_mrq",
                "ps_ttm",
                "is_st",
                "available_at",
                "pit_basis",
                "source",
            ],
            bar_rows,
        )
        upsert_many(
            conn,
            "adjustment_factors",
            [
                "symbol",
                "trade_date",
                "adj_factor",
                "cum_factor",
                "ex_div_date",
                "div_cash_ps",
                "bonus_share_ps",
                "split_ratio",
                "factor_contract",
                "available_at",
                "pit_basis",
                "source",
            ],
            adj_rows,
        )
        upsert_many(
            conn,
            "financial_records_pit",
            [
                "symbol",
                "business_date",
                "available_at",
                "pit_basis",
                "report_type",
                "metric_key",
                "value_num",
                "value_text",
                "currency",
                "unit_scale",
                "roe_avg",
                "net_profit",
                "np_margin",
                "gp_margin",
                "eps_ttm",
                "yoy_ni",
                "yoy_equity",
                "cash_div_ps",
                "forecast_type",
                "forecast_chg_up",
                "forecast_chg_down",
                "raw_json",
                "source",
            ],
            fin_rows,
        )
        upsert_many(
            conn,
            "holders_events_pit",
            [
                "symbol",
                "business_date",
                "available_at",
                "pit_basis",
                "record_type",
                "holder_name",
                "holder_category",
                "holder_count",
                "holder_chg_pct",
                "avg_shares",
                "hold_shares",
                "hold_ratio_pct",
                "raw_json",
                "source",
            ],
            hld_rows,
        )
        upsert_many(
            conn,
            "veto_flags_daily",
            [
                "symbol",
                "trade_date",
                "available_at",
                "pit_basis",
                "is_vetoed",
                "veto_reasons_json",
                "source",
            ],
            veto_rows,
        )
        upsert_many(
            conn,
            "bond_daily_raw",
            [
                "symbol",
                "trade_date",
                "bond_type",
                "open",
                "high",
                "low",
                "close",
                "clean_price",
                "dirty_price",
                "ytm",
                "volume",
                "amount",
                "available_at",
                "pit_basis",
                "extra_json",
                "source",
            ],
            bond_rows,
        )
        upsert_many(
            conn,
            "cne6_risk_daily",
            [
                "trade_date",
                "factor_name",
                "available_at",
                "pit_basis",
                "factor_return",
                "extra_json",
                "source",
            ],
            cne6_rows,
        )
        conn.commit()

    # Seed synthetic quant_paper_catalog in knowledge DB
    with sqlite3.connect(knowledge_path) as kconn:
        kconn.execute("""
            INSERT OR REPLACE INTO quant_paper_catalog
            (paper_id, title, title_zh, primary_category, methodology, concepts_json, available_at, pit_basis, source, updated_at)
            VALUES
            ('p1', 'Short-term reversal and turnover in A-shares', 'A股短期反转与换手率研究', 'q-fin.PM', 'factor', '["reversal","turnover"]', '2024-01-01', 'official_release', 'synthetic', '2026-12-14T00:00:00Z'),
            ('p2', 'Low volatility anomaly and tail risk', '低波动异象与尾部风险', 'q-fin.RM', 'factor', '["volatility"]', '2024-01-01', 'official_release', 'synthetic', '2026-12-14T00:00:00Z'),
            ('p3', 'Central bank digital currency macro theory', '央行数字货币宏观理论', 'q-fin.EC', 'macro', '["cbdc"]', '2024-01-01', 'official_release', 'synthetic', '2026-12-14T00:00:00Z')
            """)
        kconn.commit()

    return db_path, knowledge_path


def test_v3_multi_index_hysteresis_regime_causality_and_anti_jitter(tmp_path: Path):
    # 1. Pure hysteresis filter prefix-causality & single-day spike immunity
    raw = (
        ["bear_defensive"] * 5
        + ["rebound_rotation"]  # single-day jitter spike must NOT flip!
        + ["bear_defensive"] * 3
        + ["rebound_rotation"] * 4  # sustained 4 days MUST confirm!
        + ["bull_main_wave"] * 5
    )
    scores = np.array([30.0] * 5 + [48.0] + [30.0] * 3 + [52.0] * 4 + [70.0] * 5)
    bubs = np.full(len(raw), 40.0)
    full_out = apply_causal_hysteresis_regime(raw, scores, bubs, confirm_days=3)

    # Single-day spike at index 5 must remain bear_defensive (anti-jitter)
    assert full_out[5] == "bear_defensive"
    # After 3 consecutive rebound days (indices 9, 10, 11), index 11 switches to rebound_rotation
    assert full_out[11] == "rebound_rotation"
    assert full_out[-1] == "bull_main_wave"

    # Strict prefix-causality invariant: truncating future days never changes any earlier label
    for cut in range(1, len(raw)):
        prefix_out = apply_causal_hysteresis_regime(
            raw[:cut], scores[:cut], bubs[:cut], confirm_days=3
        )
        assert prefix_out == full_out[:cut]

    # 2. End-to-end DB computation with 4 broad indices + real bond_daily_raw CN_BOND_10Y
    db_path, _ = _build_v3_synthetic_lake(tmp_path, n_days=140)
    df_full = compute_and_store_market_regime(db_path=db_path, export_parquet=False)
    assert not df_full.empty
    assert set(df_full["regime_label"].unique()).issubset(
        {"bull_main_wave", "rebound_rotation", "range_chop", "bubble_overheat", "bear_defensive"}
    )
    # ERP spread must be populated using bond_daily_raw CN_BOND_10Y
    assert df_full["cn_bond_10y"].notna().all()
    assert df_full["erp_spread"].notna().any()
    # Continuous trend_score must NOT be quantized to coarse 20-point steps
    unique_scores = df_full["trend_score"].round(2).nunique()
    assert unique_scores > 30

    # Helpers handle both legacy 3-state and V3 5-state seamlessly
    assert normalize_regime_5state("bear") == "bear_defensive"
    assert normalize_regime_5state("bull") == "bull_main_wave"
    assert is_defensive_regime("bear_defensive") is True
    assert is_defensive_regime("bubble_overheat") is True
    assert is_defensive_regime("rebound_rotation", bubble_temp=30.0) is False


def test_v3_decay_classified_thresholds_and_zero_contradiction_closed_loop(tmp_path: Path):
    # 1. Defensive bond+gold shield with OOS CAGR 8.15%, Sharpe 1.02, MaxDD -7.69% (vs IS -4.55%)
    # MUST be GREEN_HEALTHY — NEVER falsely killed RED_SUSPEND as in V2!
    shield_verdict = evaluate_framework_decay_light(
        framework_id="fw_20_bond_gold_crisis_shield",
        school="危机避险绝对收益",
        oos_cagr=8.15,
        oos_sharpe=1.02,
        oos_max_dd=-7.69,
        is_max_dd=-4.55,
        audit_ok=True,
    )
    assert shield_verdict["archetype"] == "defensive_shield"
    assert shield_verdict["status"] == "GREEN_HEALTHY"
    assert shield_verdict["recommended_weight_multiplier"] == 1.0

    # Broken defensive shield (negative Sharpe / deep drawdown) MUST trigger RED_SUSPEND
    bad_shield = evaluate_framework_decay_light(
        framework_id="fw_20_bond_gold_crisis_shield",
        oos_cagr=-3.5,
        oos_sharpe=-0.30,
        oos_max_dd=-18.5,
        audit_ok=True,
    )
    assert bad_shield["status"] == "RED_SUSPEND"
    assert bad_shield["recommended_weight_multiplier"] == 0.0

    # Equity offensive thresholds: YELLOW_DECAY_WATCH (0.5x) & RED_SUSPEND (0.0x)
    eq_yellow = evaluate_framework_decay_light(
        framework_id="fw_23_rightside_vcp_breakout_high_beta",
        oos_cagr=4.0,
        oos_sharpe=0.22,
        oos_max_dd=-22.0,
        is_max_dd=-24.0,
        audit_ok=True,
    )
    assert eq_yellow["archetype"] == "equity_offensive"
    assert eq_yellow["status"] == "YELLOW_DECAY_WATCH"
    assert eq_yellow["recommended_weight_multiplier"] == 0.5

    # 2. Closed-loop Meta-Regime enforcement: RED_SUSPEND -> 0.0 weight, YELLOW -> 0.5x
    decay_states = {
        "fw_20_bond_gold_crisis_shield": shield_verdict,
        "fw_23_rightside_vcp_breakout_high_beta": eq_yellow,
        "fw_03_seven_dim_resonance_trend": {
            "archetype": "equity_offensive",
            "status": "RED_SUSPEND",
            "recommended_weight_multiplier": 0.0,
            "action": "样本外失效停用",
        },
        "fw_27_high_beta_etf_sector_main_wave": {
            "archetype": "equity_offensive",
            "status": "GREEN_HEALTHY",
            "recommended_weight_multiplier": 1.0,
            "action": "绿灯健康",
        },
    }
    sched = diagnose_meta_regime_schedule(
        as_of_date="2026-12-11",
        regime="rebound_rotation",
        fan_rotation_speed=65.0,
        bubble_temp_score=28.0,
        breadth_up_ratio=0.65,
        selected_framework_ids=list(decay_states.keys()),
        decay_states=decay_states,
        profile="right_side_high_beta",
    )
    active_ids = {x["framework_id"]: x for x in sched.active_frameworks}
    dormant_ids = {x["framework_id"]: x for x in sched.dormant_frameworks}

    assert "fw_03_seven_dim_resonance_trend" not in active_ids
    assert dormant_ids["fw_03_seven_dim_resonance_trend"]["status"] == "RED_DECAY_SUSPENDED"
    assert dormant_ids["fw_03_seven_dim_resonance_trend"]["suggested_weight"] == 0.0
    assert active_ids["fw_23_rightside_vcp_breakout_high_beta"]["status"] == "YELLOW_DOWNWEIGHTED"
    assert active_ids["fw_27_high_beta_etf_sector_main_wave"]["status"] == "GREEN_ACTIVE"
    assert active_ids["fw_20_bond_gold_crisis_shield"]["status"] == "GREEN_ACTIVE"

    # Reconciliation & consistency check on a purposely contradictory raw schedule
    bad_raw = {
        "active_frameworks": [
            {
                "framework_id": "fw_03_seven_dim_resonance_trend",
                "name": "坏框架",
                "suggested_weight": 0.30,
                "status": "GREEN_ACTIVE",
            },
            {
                "framework_id": "fw_27_high_beta_etf_sector_main_wave",
                "name": "好框架",
                "suggested_weight": 0.30,
                "status": "GREEN_ACTIVE",
            },
        ],
        "dormant_frameworks": [],
        "total_active_weight": 0.60,
        "cash_and_shield_weight": 0.40,
    }
    fixed = reconcile_schedule_with_decay(bad_raw, decay_states)
    consistency = verify_decay_meta_consistency(
        fixed,
        {"frameworks": [{"framework_id": k, **v} for k, v in decay_states.items()]},
    )
    assert consistency["verified"] is True
    assert consistency["contradiction_count"] == 0
    assert all(
        x["framework_id"] != "fw_03_seven_dim_resonance_trend" for x in fixed["active_frameworks"]
    )


def test_v3_dual_profile_rightside_frameworks_t1_veto_and_kill_switch_ablation(tmp_path: Path):
    assert len(CANDIDATE_FRAMEWORKS) == 22
    assert len(RIGHT_SIDE_HIGH_BETA_FRAMEWORKS) == 6
    assert len(ALL_CANDIDATE_FRAMEWORKS_V3) == 28
    assert len(FACTOR_REGISTRY_V3) >= 150

    db_path, _ = _build_v3_synthetic_lake(tmp_path, n_days=220)
    compute_and_store_market_regime(db_path=db_path, export_parquet=False)

    mined = mine_evergreen_frameworks(
        db_path=db_path,
        start_date="2020-01-01",
        oos_split_date="2020-08-01",
        min_avg_amount_20d=1e5,
        include_v3_rightside=True,
        publish=True,
        export_parquet=False,
    )
    assert mined["available"] is True
    assert mined["total_candidates_scanned"] >= 26
    assert 8 <= mined["selected_count"] <= 15
    assert "fw_21_naive_daily_chase_fan_control" not in mined["selected_framework_ids"]
    assert "fw_22_naive_micro_speculation_control" not in mined["selected_framework_ids"]

    meta = simulate_meta_regime_portfolio(
        mined,
        db_path=db_path,
        horizon_days=5,
        oos_split_date="2020-06-01",
        publish_signal=True,
        export_parquet=False,
    )
    assert meta["available"] is True
    assert set(meta["profiles"]) == {"right_side_high_beta", "steady_balanced"}
    assert meta["decay_meta_consistency"]["verified"] is True
    assert meta["decay_meta_consistency"]["contradiction_count"] == 0

    # Verify bull_main_wave offensive profile allocates higher budget than steady_balanced
    bull_agg = diagnose_meta_regime_schedule(
        as_of_date="2026-12-11",
        regime="bull_main_wave",
        fan_rotation_speed=55.0,
        bubble_temp_score=55.0,
        breadth_up_ratio=0.72,
        selected_framework_ids=mined["selected_framework_ids"],
        profile="right_side_high_beta",
    )
    bull_bal = diagnose_meta_regime_schedule(
        as_of_date="2026-12-11",
        regime="bull_main_wave",
        fan_rotation_speed=55.0,
        bubble_temp_score=55.0,
        breadth_up_ratio=0.72,
        selected_framework_ids=mined["selected_framework_ids"],
        profile="steady_balanced",
    )
    assert bull_agg.total_active_weight > bull_bal.total_active_weight

    # Verify persisted macro_allocation_signals stores dual profiles for Web Cockpit & weekly brief has 0 contradictions
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT signals_json FROM macro_allocation_signals ORDER BY trade_date DESC LIMIT 1"
        ).fetchone()
        assert row is not None
        parsed = json.loads(row[0])
        assert {"aggressive", "balanced", "right_side_high_beta", "steady_balanced"}.issubset(
            set(parsed.get("profiles", {}))
        )

    decay = evaluate_strategy_decay(db_path=db_path)
    assert decay["available"] is True
    brief = generate_weekly_allocation_brief(db_path=db_path)
    assert brief["available"] is True
    assert brief["decay_meta_consistency"]["verified"] is True
    assert brief["decay_meta_consistency"]["contradiction_count"] == 0


def test_v3_cne6_attribution_huayuan_screening_and_no_ml_fallback(tmp_path: Path, monkeypatch):
    db_path, knowledge_path = _build_v3_synthetic_lake(tmp_path, n_days=220)
    compute_and_store_market_regime(db_path=db_path, export_parquet=False)

    # 1. Huayuan paper catalog screening maps testable themes vs data-gap honestly
    scr = screen_huayuan_paper_catalog(knowledge_path)
    assert scr["available"] is True
    assert scr["total_catalog_papers"] == 3
    assert scr["mapped_to_testable_themes"] == 2
    assert scr["unmapped_data_gap"] == 1

    # 2. Fast batch evaluator uses real cne6_risk_daily when present
    panel = build_pit_factor_panel_from_lake(
        db_path=db_path,
        start_date="2020-01-01",
        frequency="weekly",
        horizon_days=5,
        min_avg_amount_20d=1e5,
        use_duckdb_parquet=False,
        include_v3_factors=True,
    )
    assert not panel.empty
    sample_defs = [f for f in FACTOR_REGISTRY_V3 if f.factor_id in panel.columns][:8]
    evals = evaluate_factor_batch_fast(
        panel,
        sample_defs,
        db_path=db_path,
        frequency="weekly",
        horizon_days=5,
        oos_split_date="2020-06-01",
    )
    assert len(evals) == len(sample_defs)
    assert all(e.cne6_neutralization_mode == "true_cne6_plus_sw1" for e in evals)
    assert all(e.cne6_ts_alpha_ann_pct is not None for e in evals)

    # 3. Graceful fallback when lightgbm & sklearn are absent (simulating RWB shared test env / Linux CI)
    monkeypatch.setitem(sys.modules, "lightgbm", None)
    monkeypatch.setitem(sys.modules, "sklearn", None)
    monkeypatch.setitem(sys.modules, "sklearn.linear_model", None)
    mf = run_rolling_multifactor_models(
        panel,
        [e.factor_id for e in evals[:4]],
        frequency="weekly",
        horizon_days=5,
        train_window_periods=8,
    )
    assert set(mf) == {"rolling_ridge", "rolling_gbdt_stumps"}
    assert "numpy" in mf["rolling_ridge"].backend
    assert "numpy" in mf["rolling_gbdt_stumps"].backend
    assert mf["rolling_gbdt_stumps"].n_oos_periods >= 3
