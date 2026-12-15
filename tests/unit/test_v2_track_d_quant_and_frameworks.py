"""Offline deterministic tests for Track D M5: quant factor engine, 6-step paper reproduction,
22->8-15 evergreen framework miner, Kill-Switch ablation, Meta-Regime scheduler,
PortfolioRiskBudgeter, TradeDecisionJournal, 22 classic books & 31 SW1 industry playbooks.

100% isolated on tmp_path — NEVER touches /Volumes/WorkDisk (Linux CI safe).
"""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

import numpy as np
import pandas as pd

from core.roe_history import calculate_roe
from research_engine.backtest.risk_budget import (
    PortfolioRiskBudgeter,
    PositionCandidate,
    RiskBudgetLimits,
)
from research_engine.backtest.trade_journal import TradeDecisionJournal, TradeDecisionRecord
from research_engine.frameworks.meta_scheduler import (
    diagnose_meta_regime_schedule,
    simulate_meta_regime_portfolio,
)
from research_engine.frameworks.strategy_miner import (
    CANDIDATE_FRAMEWORKS,
    mine_evergreen_frameworks,
)
from research_engine.ingest.lake_store import RESEARCH_SCHEMA, ensure_databases, upsert_many
from research_engine.knowledge.book_distill import CLASSIC_BOOKS, distill_and_verify_classic_books
from research_engine.knowledge.sw31_cycles import (
    ATOMIC_INSTITUTE_SKILLS,
    SW31_INDUSTRY_SPECS,
    generate_sw31_cycle_playbooks,
)
from research_engine.quant.factor_engine import (
    FACTOR_REGISTRY,
    build_pit_factor_panel_from_lake,
    evaluate_all_factors_on_lake,
    neutralize_factor_cross_section,
    optional_ml_backend_status,
)
from research_engine.quant.paper_reproduction import reproduce_quant_papers_six_step


def _build_synthetic_pit_lake(tmp_path: Path) -> tuple[Path, Path]:
    """Build a self-contained deterministic synthetic Option-A SQLite lake for fast offline tests."""
    lake_root = tmp_path / "synthetic_lake"
    db_path = lake_root / "lake" / "research.sqlite3"
    knowledge_path = lake_root / "knowledge" / "knowledge.sqlite3"
    knowledge_path.parent.mkdir(parents=True, exist_ok=True)
    ensure_databases(db_path=db_path, knowledge_path=knowledge_path)

    rng = np.random.default_rng(42)
    dates = pd.bdate_range("2020-01-02", periods=160).strftime("%Y-%m-%d").tolist()
    sectors = ["电子", "银行", "医药生物", "有色金属", "食品饮料"]
    n_stocks = 30
    symbols = [f"{600001 + i:06d}.SH" for i in range(n_stocks)]

    dim_rows = []
    bar_rows = []
    adj_rows = []
    fin_rows = []
    hld_rows = []
    veto_rows = []

    # Stock latent quality drives positive drift so quality/value/low-vol have clear signal
    latent_quality = np.linspace(-1.0, 1.5, n_stocks)
    for idx, sym in enumerate(symbols):
        sec = sectors[idx % len(sectors)]
        dim_rows.append(
            (
                sym,
                sym.split(".")[0],
                f"测试股{idx:02d}",
                "stock",
                "SH",
                "MAIN",
                sec,
                sec,
                "2010-01-01",
                None,
                0,
                1 if idx < 5 else 0,
                "test",
                dates[-1],
                "synthetic",
                "{}",
            )
        )
        px = 10.0 + idx * 0.5
        for d_i, dt in enumerate(dates):
            # Regime shift: middle segment bear, start/end bull/range
            mkt_drift = -0.004 if (70 <= d_i < 105) else 0.0018
            q_drift = latent_quality[idx] * 0.0012
            ret = float(
                mkt_drift + q_drift + rng.normal(0.0, 0.014 + (0.008 if idx % 3 == 0 else 0.0))
            )
            prev_px = px
            px = max(2.0, px * (1.0 + ret))
            vol = float(1_500_000 + rng.integers(0, 500_000))
            amt = float(px * vol)
            pe = max(6.0, 28.0 - latent_quality[idx] * 8.0 + rng.normal(0, 1.2))
            pb = max(0.7, 3.2 - latent_quality[idx] * 0.8)
            bar_rows.append(
                (
                    sym,
                    dt,
                    "stock",
                    round(prev_px, 4),
                    round(max(prev_px, px) * 1.01, 4),
                    round(min(prev_px, px) * 0.99, 4),
                    round(px, 4),
                    round(prev_px, 4),
                    vol,
                    amt,
                    round(1.5 + (0.9 if idx % 3 == 0 else 0.0) + abs(rng.normal(0, 0.3)), 3),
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
            # Veto last stock on every day
            if idx == n_stocks - 1:
                veto_rows.append((sym, dt, dt, "official_release", 1, '["ST_RISK"]', "synthetic"))

        # PIT financials disclosed strictly before evaluation window
        roe_val = round(0.10 + latent_quality[idx] * 0.06, 4)
        yoy_val = round(0.12 + latent_quality[idx] * 0.15, 4)
        fin_rows.append(
            (
                sym,
                "2019-12-31",
                "2020-01-15",
                "official_release",
                "profit",
                "roe_avg",
                roe_val,
                None,
                "CNY",
                "ratio",
                roe_val,
                1e8,
                0.1,
                0.3,
                1.2,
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
                "2020-01-15",
                "official_release",
                "growth",
                "yoy_ni",
                yoy_val,
                None,
                "CNY",
                "ratio",
                None,
                None,
                None,
                None,
                None,
                yoy_val,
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
                "2020-01-15",
                "official_release",
                "holder_count",
                "__ALL__",
                "retail",
                20000,
                round(-latent_quality[idx] * 5.0, 2),
                1000.0,
                None,
                None,
                "{}",
                "synthetic",
            )
        )

    # Market regime + ETFs + SW1 indices
    reg_rows = []
    etf_defs = [
        ("510300.SH", "沪深300ETF", "etf"),
        ("159915.SZ", "创业板ETF", "etf"),
        ("510880.SH", "红利ETF", "etf"),
        ("511010.SH", "国债ETF", "etf"),
        ("518880.SH", "黄金ETF", "etf"),
        ("000300.SH", "沪深300", "index"),
    ]
    sw_defs = [
        ("801080.SI", "电子", "sw1"),
        ("801780.SI", "银行", "sw1"),
        ("801150.SI", "医药生物", "sw1"),
        ("801050.SI", "有色金属", "sw1"),
        ("801120.SI", "食品饮料", "sw1"),
    ]
    for sym, nm, kind in etf_defs + sw_defs:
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
            if sym in {"511010.SH", "518880.SH"}:
                drift = 0.0005 if (70 <= d_i < 105) else 0.0003
            else:
                drift = -0.0035 if (70 <= d_i < 105) else 0.0015
            px = max(10.0, px * (1.0 + drift + float(rng.normal(0, 0.008))))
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

    for d_i, dt in enumerate(dates):
        if 70 <= d_i < 105:
            lbl, fan, bub, breadth = "bear", 68.0, 22.0, 0.16
        elif d_i >= 120:
            lbl, fan, bub, breadth = "bull", 55.0, 62.0, 0.65
        else:
            lbl, fan, bub, breadth = "range", 60.0, 50.0, 0.48
        reg_rows.append(
            (
                dt,
                dt,
                lbl,
                65.0 if lbl == "bull" else (25.0 if lbl == "bear" else 50.0),
                breadth,
                breadth,
                breadth,
                40,
                10,
                lbl,
                fan,
                bub,
                4.5,
                2.0,
                1.0,
                "{}",
            )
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
            "market_regime_daily",
            [
                "trade_date",
                "available_at",
                "regime_label",
                "trend_score",
                "breadth_up_ratio",
                "pct_above_ma20",
                "pct_above_ma60",
                "limit_up_count",
                "limit_down_count",
                "sentiment_phase",
                "fan_rotation_speed",
                "bubble_temp_score",
                "erp_spread",
                "growth_vs_value_20d",
                "large_vs_small_20d",
                "details_json",
            ],
            reg_rows,
        )
        conn.commit()

    return db_path, knowledge_path


def test_factor_neutralization_and_optional_backend_status():
    rng = np.random.default_rng(7)
    n = 120
    industries = np.array(["电子", "银行", "医药生物", "有色金属"] * (n // 4))
    size = rng.normal(0, 1, n)
    vol = rng.normal(0, 1, n)
    # Factor heavily contaminated by size and industry
    ind_bias = np.where(industries == "电子", 2.0, 0.0)
    raw_factor = 0.8 * size + 0.5 * ind_bias + rng.normal(0, 0.4, n)
    neu, r2 = neutralize_factor_cross_section(
        raw_factor,
        industries=industries,
        style_controls=np.column_stack([size, vol]),
    )
    assert r2 > 0.5
    # Correlation with size after neutralization should be near zero
    corr_after = abs(float(np.corrcoef(neu, size)[0, 1]))
    assert corr_after < 0.08
    backends = optional_ml_backend_status()
    assert "numpy" in backends and backends["numpy"]["installed"] is True
    assert "lightgbm" in backends and backends["lightgbm"]["mode"] in {
        "native",
        "fallback_numpy_scipy",
    }


def test_factor_engine_six_step_paper_reproduction_and_rolling_models(tmp_path: Path):
    db_path, _ = _build_synthetic_pit_lake(tmp_path)
    out = evaluate_all_factors_on_lake(
        db_path=db_path,
        start_date="2020-01-01",
        oos_split_date="2020-06-01",
        min_avg_amount_20d=1e5,
        publish=True,
        export_parquet=False,
    )
    assert out["available"] is True
    assert len(out["factors"]) == len(FACTOR_REGISTRY)
    assert set(out["multifactor_models"]) == {"rolling_ridge", "rolling_gbdt_stumps"}
    assert out["publish_receipt"]["catalog_upserted"] == len(FACTOR_REGISTRY)

    # Check cash shading intervals exist (because synthetic lake has bear regime segment)
    sample_f = out["factors"][0]
    assert sample_f["cash_period_ratio_pct"] > 0.0
    assert len(sample_f["cash_shading_windows"]) >= 1
    assert "Q1" in sample_f["quantile_annual_returns_pct"]

    # Six-step paper reproduction + pitfall archive + single-release OOS ledger
    pitfall_dir = tmp_path / "pitfalls"
    oos_ledger = tmp_path / "oos_ledger.json"
    rep = reproduce_quant_papers_six_step(
        db_path=db_path,
        oos_ledger_path=oos_ledger,
        pitfall_dir=pitfall_dir,
        start_date="2020-01-01",
        oos_split_date="2020-06-01",
        min_avg_amount_20d=1e5,
        publish_catalog=True,
        export_parquet=False,
    )
    assert rep["available"] is True
    assert rep["total_papers"] == 12
    assert rep["commercial_status"]["huayuan_quant_paper_mysql"] == "MANUAL_REQUIRED"
    assert (pitfall_dir / "README.md").is_file()
    # Explicit pitfall control paper must NEVER be admitted as passed
    pitfall_rec = next(
        r for r in rep["results"] if r["paper_id"] == "qp_12_naive_high_turnover_chase_pitfall"
    )
    assert pitfall_rec["step6_verdict"] == "failed_replication"


def test_evergreen_framework_miner_kill_switch_and_meta_scheduler(tmp_path: Path):
    db_path, _ = _build_synthetic_pit_lake(tmp_path)
    assert len(CANDIDATE_FRAMEWORKS) == 22

    mined = mine_evergreen_frameworks(
        db_path=db_path,
        start_date="2020-01-01",
        oos_split_date="2020-06-01",
        min_avg_amount_20d=1e5,
        publish=True,
        export_parquet=False,
    )
    assert mined["available"] is True
    assert mined["total_candidates_scanned"] >= 18
    assert 8 <= mined["selected_count"] <= 15
    # Control pitfalls must never be selected
    assert "fw_21_naive_daily_chase_fan_control" not in mined["selected_framework_ids"]
    assert "fw_22_naive_micro_speculation_control" not in mined["selected_framework_ids"]
    # Every selected framework must have complete 4-dim manual and Kill-Switch ablation
    for fw in mined["frameworks"]:
        if fw["selected_evergreen"]:
            assert set(fw["four_dim_manual"]) == {
                "tailwind_soil",
                "kill_switch_rule",
                "persona_and_execution",
                "decay_monitor",
            }
            assert "dd_reduction_pct" in fw["kill_switch_ablation"]

    # Meta-Regime dynamic scheduler simulation & signal persistence
    meta = simulate_meta_regime_portfolio(
        mined,
        db_path=db_path,
        publish_signal=True,
        export_parquet=False,
    )
    assert meta["available"] is True
    assert meta["signal_receipt"]["upserted"] == 1
    assert meta["latest_schedule"]["total_active_weight"] <= 1.0

    # Direct regime diagnosis check: bear regime must hibernate trend frameworks & boost cash/shield
    bear_sched = diagnose_meta_regime_schedule(
        as_of_date="2026-12-13",
        regime="bear",
        fan_rotation_speed=85.0,
        bubble_temp_score=25.0,
        breadth_up_ratio=0.15,
    )
    assert bear_sched.cash_and_shield_weight >= 0.50
    dormant_ids = {d["framework_id"] for d in bear_sched.dormant_frameworks}
    assert "fw_03_seven_dim_resonance_trend" in dormant_ids


def test_portfolio_risk_budgeter_and_trade_decision_journal(tmp_path: Path):
    db_path, _ = _build_synthetic_pit_lake(tmp_path)
    budgeter = PortfolioRiskBudgeter(RiskBudgetLimits())
    cands = [
        PositionCandidate(
            "600001.SH", 0.18, "电子", avg_amount_20d=2e8, style_exposures={"size": 2.2}
        ),
        PositionCandidate(
            "600002.SH", 0.16, "电子", avg_amount_20d=2e8, style_exposures={"size": 2.0}
        ),
        PositionCandidate(
            "600003.SH", 0.16, "电子", avg_amount_20d=2e8, style_exposures={"size": 1.8}
        ),
        PositionCandidate(
            "600004.SH", 0.12, "银行", avg_amount_20d=5e5, style_exposures={"size": 0.2}
        ),  # tiny ADV
        PositionCandidate(
            "600005.SH", 0.10, "医药生物", avg_amount_20d=2e8, is_vetoed=True
        ),  # vetoed!
        PositionCandidate(
            "600006.SH", 0.10, "有色金属", avg_amount_20d=2e8, style_exposures={"size": -0.5}
        ),
    ]
    corr = {
        "600001.SH": {"600002.SH": 0.85, "600003.SH": 0.80},
        "600002.SH": {"600001.SH": 0.85, "600003.SH": 0.82},
    }
    decision = budgeter.enforce(
        cands,
        portfolio_capital_cny=2_000_000.0,
        monthly_drawdown=-0.09,  # triggers ORANGE circuit breaker (cap 45%)
        corr_matrix=corr,
    )
    assert decision.circuit_breaker_level == "ORANGE"
    assert "600005.SH" not in decision.final_weights  # vetoed -> 0
    assert decision.industry_exposure.get("电子", 0.0) <= 0.2501
    assert sum(decision.final_weights.values()) <= 0.4501
    assert decision.final_weights.get("600004.SH", 0.0) <= (5e5 * 0.05 / 2_000_000.0) + 1e-4

    # Regression for MF-4: identical extreme style exposure across all holdings must still satisfy |style_z| <= limit
    extreme_budgeter = PortfolioRiskBudgeter(
        RiskBudgetLimits(
            max_single_stock_weight=0.60, max_sw1_industry_weight=0.95, max_style_z_deviation=1.25
        )
    )
    ext_dec = extreme_budgeter.enforce(
        [
            PositionCandidate(
                "600010.SH", 0.55, "电子", avg_amount_20d=5e8, style_exposures={"size": 2.5}
            ),
            PositionCandidate(
                "600011.SH", 0.55, "医药生物", avg_amount_20d=5e8, style_exposures={"size": 2.5}
            ),
        ],
        portfolio_capital_cny=1_000_000.0,
        monthly_drawdown=0.0,
    )
    assert abs(ext_dec.style_exposure_after["size"]) <= 1.251
    assert all(a["rule"] != "MONTHLY_DD_CIRCUIT_BREAKER" for a in ext_dec.adjustments)

    # TradeDecisionJournal record + automated review (slippage, logic, discipline violations)
    journal = TradeDecisionJournal(db_path=db_path)
    journal.record_decision(
        TradeDecisionRecord(
            symbol="600020.SH",
            action="buy",
            trade_date="2020-01-20",
            framework_id="fw_03_seven_dim_resonance_trend",
            stop_loss_price=15.0,
            snapshot_7d={"composite_score": 78},
            wiki_era_id="era_2020_q1",
            planned_price=20.0,
            fill_price=20.1,
            framework_status_at_entry="GREEN_ACTIVE",
            veto_triggered_at_entry=False,
            notes="strict discipline entry",
        )
    )
    journal.record_decision(
        TradeDecisionRecord(
            symbol="600030.SH",
            action="buy",
            trade_date="2020-04-10",
            framework_id="fw_03_seven_dim_resonance_trend",
            stop_loss_price=None,
            planned_price=24.0,
            fill_price=24.5,
            framework_status_at_entry="RED_DORMANT",
            veto_triggered_at_entry=True,
            notes="discipline breach test",
        )
    )
    review = journal.review_decisions()
    assert review["total_decisions"] == 2
    assert review["avg_slippage_bps"] is not None
    assert review["discipline_violation_count"] == 1
    bad = next(i for i in review["items"] if i["symbol"] == "600030.SH")
    assert any("VIOLATION_BOUGHT_VETOED_STOCK" in v for v in bad["discipline_violations"])
    assert any("VIOLATION_TRADED_RED_KILL_SWITCH" in v for v in bad["discipline_violations"])


def test_22_classic_books_and_31_sw1_playbooks_offline(tmp_path: Path):
    db_path, knowledge_path = _build_synthetic_pit_lake(tmp_path)
    assert len(CLASSIC_BOOKS) == 22
    assert len(SW31_INDUSTRY_SPECS) == 31
    assert len(ATOMIC_INSTITUTE_SKILLS) == 57

    wiki_meth = tmp_path / "wiki" / "06-methodology"
    audited = distill_and_verify_classic_books(
        db_path=db_path,
        knowledge_path=knowledge_path,
        wiki_methodology_dir=wiki_meth,
    )
    assert len(audited) == 22
    assert (wiki_meth / "classic-books-pit-audit.md").is_file()

    out_dir = tmp_path / "sw31_docs"
    wiki_ind = tmp_path / "wiki" / "03-industries"
    res = generate_sw31_cycle_playbooks(out_dir, wiki_industries_dir=wiki_ind, db_path=db_path)
    assert res["sw1_count"] == 31
    assert res["docs_written"] == 32
    assert res["wiki_files_enriched"] == 31
    assert (out_dir / "README.md").is_file()


def _parent_metrics():
    # 2025 Q2–Q4 profits 2, 3, 4 followed by 2026 Q1 profit 3. Q1 resets YTD.
    return [
        {
            "metric_key": key,
            "business_date": period,
            "value_num": value,
            "unit_scale": scale,
            "version_id": f"v{i}",
            "source": "synthetic",
            "currency": "CNY",
        }
        for i, (key, period, value, scale) in enumerate(
            [
                ("parent_net_profit_ytd", "2025-03-31", 1, "yuan"),
                ("parent_net_profit_ytd", "2025-06-30", 3, "yuan"),
                ("parent_net_profit_ytd", "2025-09-30", 6, "yuan"),
                ("parent_net_profit_ytd", "2025-12-31", 10, "yuan"),
                ("parent_net_profit_ytd", "2026-03-31", 0.0003, "wan_yuan"),
                ("parent_equity", "2025-03-31", 80, "yuan"),
                ("parent_equity", "2026-03-31", 120, "yuan"),
            ]
        )
    ]


def test_rolling_roe_parent_quarters_and_gaps():
    rows = _parent_metrics()
    answer = calculate_roe(rows)
    assert answer["ratio"] == 0.12
    assert answer["percent"] == 12.0
    assert answer["version_ids"] == [f"v{i}" for i in range(7)]
    later = {"business_date": "2026-06-30", "metric_key": "summary"}
    assert calculate_roe([*rows, {**later, "report_type": "forecast"}]) == answer
    assert calculate_roe([*rows, {**later, "report_type": "profit"}])["ratio"] is None
    for missing in range(5):
        assert calculate_roe(rows[:missing] + rows[missing + 1 :])["gap"] == "missing_quarter"
    assert calculate_roe(rows[:-1])["gap"] == "missing_equity"
    assert (
        calculate_roe([{"metric_key": "summary", "net_profit": 12}])["gap"]
        == "missing_parent_metrics"
    )
    for changes, reason in [
        ({"value_num": -80}, "zero_average_equity"),
        ({"value_num": -1}, "negative_equity"),
        ({"value_num": None}, "invalid_amount"),
        ({"version_id": None}, "missing_version"),
        ({"currency": "USD"}, "unsupported_amount_unit"),
        ({"unit_scale": "pct"}, "unsupported_amount_unit"),
    ]:
        answer = calculate_roe([*rows[:-1], {**rows[-1], **changes}])
        assert answer["gap"] == reason
        assert answer["ratio"] is None and answer["percent"] is None


def _roe_db(tmp_path: Path):
    path = tmp_path / "synthetic.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.executescript(RESEARCH_SCHEMA)
        conn.executemany(
            "INSERT INTO bars_daily_raw(symbol,trade_date,open,high,low,close,amount,available_at,source) "
            "VALUES('600001.SH',?,1,1,1,1,1e8,?,'synthetic')",
            [(day, day) for day in pd.bdate_range("2026-04-14", "2026-05-12").strftime("%Y-%m-%d")],
        )
    conn.close()
    return path


def test_roe_daily_close_mixed_disclosure_units_and_times(tmp_path: Path):
    path = _roe_db(tmp_path)
    with sqlite3.connect(path) as conn:
        conn.executemany(
            "INSERT INTO financial_records_pit(symbol,business_date,report_type,available_at,roe_avg,unit_scale,source) "
            "VALUES('600001.SH','2026-03-31','profit',?,?,?,'synthetic')",
            [
                ("2026-04-20T18:00:00+08:00", 0.12, "yuan"),
                ("2026-04-22T07:00:00Z", 1.2, "pct"),
                ("2026-04-23 15:00:01", 0.15, "ratio"),
                ("2026-04-27", 0.2, "ratio"),
            ],
        )
    conn.close()
    panel = build_pit_factor_panel_from_lake(
        path, frequency="daily", horizon_days=1, use_duckdb_parquet=False
    )
    quality = panel.set_index("trade_date")["roe_pit_quality"]
    assert pd.isna(quality["2026-04-20"])
    assert quality["2026-04-21"] == 0.12
    assert quality["2026-04-22"] == quality["2026-04-23"] == 0.012
    assert quality["2026-04-24"] == quality["2026-04-27"] == 0.15
    assert quality["2026-04-28"] == 0.2


def test_roe_factor_panel_selected_versions(tmp_path: Path):
    path = _roe_db(tmp_path)

    def add(conn, row, disclosure, receipt, disclosed=None):
        evidence = {
            "version_id": row["version_id"],
            "source_available_at": disclosure,
            "received_at": receipt,
        }
        conn.execute(
            "INSERT INTO financial_records_pit(symbol,business_date,report_type,metric_key,available_at,value_num,unit_scale,source,raw_json,roe_avg) "
            "VALUES('600001.SH',?,?,?,?,?,?,'synthetic',?,?)",
            (
                row["business_date"],
                "balance" if row["metric_key"] == "parent_equity" else "profit",
                row["metric_key"],
                disclosure,
                row["value_num"],
                row["unit_scale"],
                json.dumps({"pit": evidence}),
                disclosed,
            ),
        )

    def snapshot(stamp, visibility="personal"):
        panel = build_pit_factor_panel_from_lake(path, roe_as_of=stamp, visibility=visibility)
        assert len(panel) == 1 and "fwd_ret" not in panel
        return panel.iloc[0]

    rows = _parent_metrics()
    initial = ("2026-04-20T18:00:00+08:00", "2026-04-21T09:00:00+08:00")
    with sqlite3.connect(path) as conn:
        for row in rows:
            add(conn, row, *initial, 0.18 if row["version_id"] == "v4" else None)
    conn.close()
    known = snapshot("2026-04-21T10:00:00")
    assert known.roe_ttm == 0.12 and known.roe_ttm_pct == 12
    assert known.roe_pit_quality == 0.18
    # Independent 3B revision sample, same report period and denominator.
    with sqlite3.connect(path) as conn:
        conn.execute(
            "DELETE FROM financial_records_pit WHERE business_date='2026-03-31' AND report_type='profit'"
        )
        current = dict(rows[4], unit_scale="yuan")
        add(conn, dict(current, version_id="first", value_num=100), *initial, 0.20)
        add(
            conn,
            dict(current, version_id="revision", value_num=80),
            "2026-05-08T12:00:00+08:00",
            "2026-05-08T14:00:00+08:00",
            0.16,
        )
    conn.close()
    early = snapshot("2026-05-08T13:00:00")
    assert early.roe_ttm == 1.09 and early.roe_pit_quality == 0.20
    assert "first" in early.roe_ttm_version_ids and "revision" not in early.roe_ttm_version_ids
    for later in (snapshot("2026-05-08T05:00:00Z", "public"), snapshot("2026-05-08T14:30:00")):
        assert later.roe_ttm == 0.89 and later.roe_pit_quality == 0.16
        assert "revision" in later.roe_ttm_version_ids and "first" not in later.roe_ttm_version_ids
    assert snapshot("2026-04-21T10:00:00").roe_ttm == 1.09
