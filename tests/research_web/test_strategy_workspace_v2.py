"""Comprehensive offline tests for Strategy Workspace V2 (Phase 1A) PIT Cockpit APIs.

100% deterministic using temporary SQLite fixtures + FastAPI TestClient.
Zero imports from `research_engine`. Safe when WorkDisk is unavailable.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web import pit_cockpit_routes as routes_mod
from app.research_web.main import create_app


def _make_v2_lake(root: Path) -> Path:
    db_path = root / "lake" / "research.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE dim_assets (
            symbol TEXT PRIMARY KEY,
            code TEXT,
            name TEXT,
            asset_type TEXT,
            sector_sw1 TEXT
        );
        CREATE TABLE industry_membership_pit (
            index_code TEXT,
            symbol TEXT,
            effective_from TEXT,
            taxonomy TEXT,
            industry_name TEXT
        );
        CREATE TABLE bars_daily_raw (
            symbol TEXT,
            asset_type TEXT,
            trade_date TEXT,
            close REAL,
            low REAL
        );
        CREATE TABLE market_regime_daily (
            trade_date TEXT PRIMARY KEY,
            regime_label TEXT,
            trend_score REAL,
            fan_rotation_speed REAL,
            bubble_temp_score REAL,
            growth_vs_value_20d REAL,
            large_vs_small_20d REAL,
            sentiment_phase TEXT,
            details_json TEXT
        );
        CREATE TABLE macro_allocation_signals (
            trade_date TEXT PRIMARY KEY,
            regime_label TEXT,
            equity_weight REAL,
            bond_weight REAL,
            gold_weight REAL,
            cash_weight REAL,
            signals_json TEXT
        );
        CREATE TABLE macro_series_pit (
            series_id TEXT,
            business_date TEXT,
            value REAL,
            frequency TEXT
        );
        CREATE TABLE cne6_risk_daily (
            trade_date TEXT,
            factor_name TEXT,
            factor_return REAL
        );
        CREATE TABLE framework_backtest_ledgers (
            framework_id TEXT PRIMARY KEY,
            as_of_date TEXT,
            oos_cagr REAL,
            oos_sharpe REAL,
            oos_max_dd REAL,
            quant_audit_pass INTEGER,
            details_json TEXT
        );
        CREATE TABLE pattern_probability_cards (
            pattern_id TEXT PRIMARY KEY,
            pattern_name TEXT,
            category TEXT,
            direction TEXT,
            sample_count INTEGER,
            win_rate_5d REAL,
            win_rate_20d REAL,
            win_rate_60d REAL,
            payoff_ratio REAL,
            expectancy REAL,
            barrier_success_prob REAL,
            oos_is_win_rate REAL,
            oos_out_win_rate REAL,
            oos_stability_pass INTEGER,
            regime_matrix_json TEXT
        );
        CREATE TABLE index_daily_bars (
            symbol TEXT,
            name TEXT,
            kind TEXT,
            trade_date TEXT,
            close REAL
        );
        CREATE TABLE rotation_signals_daily (
            trade_date TEXT,
            target_code TEXT,
            target_type TEXT,
            odds_score REAL,
            trend_score REAL,
            crowding_score REAL,
            composite_score REAL,
            extra_json TEXT
        );
        CREATE TABLE sector_divergence_events (
            event_id TEXT PRIMARY KEY,
            sector_code TEXT,
            trade_date TEXT,
            leader_symbol TEXT,
            laggard_symbol TEXT,
            spread_20d REAL,
            details_json TEXT
        );
        CREATE TABLE veto_flags_daily (
            symbol TEXT,
            trade_date TEXT,
            is_vetoed INTEGER,
            veto_reasons_json TEXT
        );
        CREATE TABLE trade_decision_journal (
            entry_id TEXT PRIMARY KEY,
            symbol TEXT NOT NULL,
            action TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            framework_id TEXT,
            stop_loss_price REAL,
            snapshot_7d_json TEXT,
            notes TEXT,
            created_at TEXT NOT NULL
        );
    """)

    # 1. market_regime_daily
    conn.execute(
        """
        INSERT INTO market_regime_daily
        (trade_date, regime_label, trend_score, fan_rotation_speed, bubble_temp_score,
         growth_vs_value_20d, large_vs_small_20d, sentiment_phase, details_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "2026-12-21",
            "range_chop",
            39.74,
            None,
            28.43,
            2.85,
            -6.95,
            "ferment",
            json.dumps(
                {
                    "legacy_regime": "range",
                    "hysteresis_confirm_days": 3,
                    "breadth_score": 41.87,
                    "money_effect_score": 54.46,
                    "multi_idx_above_ma20_ratio": 0.7,
                    "multi_idx_above_ma60_ratio": 0.25,
                    "index_trend_scores": {
                        "000300.SH": 30.49,
                        "000905.SH": 40.23,
                        "000852.SH": 36.19,
                        "399006.SZ": 22.52,
                    },
                }
            ),
        ),
    )

    # 2. macro_allocation_signals
    conn.execute(
        """
        INSERT INTO macro_allocation_signals
        (trade_date, regime_label, equity_weight, bond_weight, gold_weight, cash_weight, signals_json)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (
            "2026-12-21",
            "range_chop",
            0.348,
            0.371,
            0.193,
            0.088,
            json.dumps({"regime_headline": "震荡防抖"}, ensure_ascii=False),
        ),
    )

    # 3. framework_backtest_ledgers (one explicit calmar, one fallback calmar)
    conn.executemany(
        """
        INSERT INTO framework_backtest_ledgers
        (framework_id, as_of_date, oos_cagr, oos_sharpe, oos_max_dd, quant_audit_pass, details_json)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                "fw_alpha_one",
                "2026-12-20",
                14.5,
                1.1,
                -10.0,
                1,
                json.dumps(
                    {
                        "selected_evergreen": True,
                        "name": "主升趋势一",
                        "school": "右侧趋势",
                        "cash_period_ratio_pct": 33.7,
                        "with_kill_switch": {
                            "cagr_pct": 14.5,
                            "sharpe": 1.1,
                            "max_dd_pct": -10.0,
                            "calmar": 1.45,
                        },
                        "always_invested": {"cagr_pct": 9.0, "sharpe": 0.6, "max_dd_pct": -25.0},
                        "kill_switch_ablation": {"dd_reduction_pct": 15.0},
                    },
                    ensure_ascii=False,
                ),
            ),
            (
                "fw_calmar_fallback",
                "2026-12-20",
                12.0,
                0.8,
                -8.0,
                1,
                json.dumps(
                    {
                        "selected_evergreen": True,
                        "name": "缺省Calmar回算",
                        "school": "质量轮动",
                        "with_kill_switch": {
                            "cagr_pct": 12.0,
                            "sharpe": 0.8,
                            "max_dd_pct": -8.0,
                            "cash_period_ratio_pct": 42.5,
                        },
                        "always_invested": {"cagr_pct": 7.0, "sharpe": 0.4, "max_dd_pct": -20.0},
                    },
                    ensure_ascii=False,
                ),
            ),
        ],
    )

    # 4. macro_series_pit (all 9 required series, 260 points each)
    macro_base = date(2026, 1, 1)
    macro_specs = [
        ("CN_BOND_10Y", 1.50, 0.001, "daily"),
        ("CN_BOND_30Y", 1.95, 0.001, "daily"),
        ("CN_BOND_10Y_2Y", 0.40, 0.0005, "daily"),
        ("CN_US_10Y_SPREAD", -3.20, -0.001, "daily"),
        ("US_HY_CREDIT_OAS", 3.50, 0.002, "daily"),
        ("US_VIX_INDEX", 18.0, 0.05, "daily"),
        ("CN_M1_M2_SCISSORS", -4.0, 0.02, "monthly"),
        ("CN_MARGIN_BALANCE_TOTAL_YI", 20000.0, 10.0, "daily"),
        ("HK_SOUTHBOUND_NET_BUY", 30.0, 0.5, "daily"),
    ]
    macro_rows = []
    for sid, start_v, step, freq in macro_specs:
        for i in range(260):
            dt = (macro_base + timedelta(days=i)).isoformat()
            macro_rows.append((sid, dt, round(start_v + i * step, 4), freq))
    conn.executemany(
        "INSERT INTO macro_series_pit (series_id, business_date, value, frequency) VALUES (?, ?, ?, ?)",
        macro_rows,
    )

    # 5. cne6_risk_daily (65 days for size, momentum, btop, growth, ind_b101, country)
    cne6_base = date(2026, 9, 1)
    cne6_rows = []
    daily_map = {
        "size": 0.001,
        "momentum": 0.002,
        "btop": -0.001,
        "growth": 0.0015,
        "ind_b101": 0.005,
        "country": 0.003,
    }
    for i in range(65):
        dt = (cne6_base + timedelta(days=i)).isoformat()
        for fname, ret in daily_map.items():
            cne6_rows.append((dt, fname, ret))
    conn.executemany(
        "INSERT INTO cne6_risk_daily (trade_date, factor_name, factor_return) VALUES (?, ?, ?)",
        cne6_rows,
    )

    # 6. pattern_probability_cards
    conn.executemany(
        """
        INSERT INTO pattern_probability_cards
        (pattern_id, pattern_name, category, direction, sample_count,
         win_rate_5d, win_rate_20d, win_rate_60d, payoff_ratio, expectancy,
         barrier_success_prob, oos_is_win_rate, oos_out_win_rate, oos_stability_pass,
         regime_matrix_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                "pat_vcp_green",
                "VCP波动率收敛突破",
                "bottom",
                "bullish",
                1200,
                0.52,
                0.56,
                0.58,
                1.85,
                0.062,
                0.41,
                0.57,
                0.56,
                1,
                json.dumps(
                    {
                        "bull": {"n": 400, "win_60d": 0.61},
                        "range": {"n": 500, "win_60d": 0.54},
                        "bear": {"n": 300, "win_60d": 0.45},
                    }
                ),
            ),
            (
                "pat_small_yellow",
                "极罕见地量反转",
                "reversal",
                "bullish",
                18,
                0.48,
                0.50,
                0.51,
                1.40,
                0.021,
                0.35,
                0.55,
                0.50,
                0,
                json.dumps({"range_chop": {"n": 8, "win_20d": 0.625}}),
            ),
            (
                "pat_decay_red",
                "高位放量追涨",
                "breakout",
                "bullish",
                450,
                0.40,
                0.38,
                0.36,
                1.05,
                -0.015,
                0.22,
                0.58,
                0.42,
                0,
                json.dumps({"range": {"n": 150, "win_60d": 0.37}}),
            ),
        ],
    )

    # 7. dim_assets & industry_membership_pit (with both SW2021 and CSI_INDEX rows!)
    conn.executemany(
        "INSERT INTO dim_assets (symbol, code, name, asset_type, sector_sw1) VALUES (?, ?, ?, ?, ?)",
        [
            ("600519.SH", "600519", "贵州茅台", "stock", "食品饮料"),
            ("300750.SZ", "300750", "宁德时代", "stock", "电力设备"),
            ("603986.SH", "603986", "兆易创新", "stock", "电子"),
            ("688981.SH", "688981", "中芯国际", "stock", "电子"),
            ("600608.SH", "600608", "ST沪科", "stock", "商贸零售"),
            ("000010.SZ", "000010", "*ST美丽", "stock", "建筑装饰"),
            ("002001.SZ", "002001", "新和成", "stock", "基础化工"),
        ],
    )
    conn.executemany(
        "INSERT INTO industry_membership_pit (index_code, symbol, effective_from, taxonomy, industry_name) VALUES (?, ?, ?, ?, ?)",
        [
            ("801120.SI", "600519.SH", "2021-12-13", "SW2021", "食品饮料"),
            ("000016.SH", "600519.SH", "2026-11-30", "CSI_INDEX", "上证50"),
            ("801080.SI", "603986.SH", "2021-12-13", "SW2021", "电子"),
            ("000300.SH", "603986.SH", "2026-11-30", "CSI_INDEX", "沪深300"),
            ("801080.SI", "688981.SH", "2021-12-13", "SW2021", "电子"),
            ("801730.SI", "300750.SZ", "2021-12-13", "SW2021", "电力设备"),
        ],
    )

    # 8. SW1 industries covering all 4 quadrants + short-history (None quadrant)
    ind_base = date(2026, 9, 1)

    def _seed_ind(sym: str, name: str, prices: list[float]) -> None:
        for idx, px in enumerate(prices):
            dt = (ind_base + timedelta(days=idx)).isoformat()
            conn.execute(
                "INSERT INTO index_daily_bars (symbol, name, kind, trade_date, close) VALUES (?, ?, 'sw1', ?, ?)",
                (sym, name, dt, px),
            )

    # 65 bars: index 0..64 -> latest is idx 64, -20 is idx 44, -60 is idx 4
    # 主升强势: ret_20d > 0 and ret_60d > 0
    _seed_ind("801080.SI", "电子", [1000.0 + i * 10.0 for i in range(65)])
    # 超跌反弹: ret_20d > 0 and ret_60d <= 0 (drops to 700 by idx 44, bounces to 850 by idx 64)
    rebound_px = [1000.0 - i * 6.8 for i in range(45)] + [700.0 + (i + 1) * 7.5 for i in range(20)]
    _seed_ind("801110.SI", "家用电器", rebound_px)
    # 高位回撤: ret_20d <= 0 and ret_60d > 0 (rises to 1500 by idx 44, pulls back to 1300 by idx 64)
    pullback_px = [1000.0 + i * 11.3 for i in range(45)] + [
        1500.0 - (i + 1) * 10.0 for i in range(20)
    ]
    _seed_ind("801120.SI", "食品饮料", pullback_px)
    # 弱势寻底: ret_20d <= 0 and ret_60d <= 0
    _seed_ind("801180.SI", "房地产", [1500.0 - i * 8.0 for i in range(65)])
    # Short history (10 bars only): ret_20d is None -> quadrant is None
    _seed_ind("801980.SI", "美容护理", [1000.0 + i * 2.0 for i in range(10)])

    # 9. rotation_signals_daily (direct SW1 code, exact CITIC name, CITIC alias, plus style/etf noise)
    conn.executemany(
        """
        INSERT INTO rotation_signals_daily
        (trade_date, target_code, target_type, odds_score, trend_score, crowding_score, composite_score, extra_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                "2026-12-18",
                "801080.SI",
                "sw1",
                2.80,
                0.65,
                1.42,
                4.20,
                json.dumps({"display_name": "电子"}, ensure_ascii=False),
            ),
            (
                "2026-12-18",
                "CI005016.WI",
                "citic_industry",
                1.95,
                0.54,
                -0.29,
                2.50,
                json.dumps({"display_name": "家电"}, ensure_ascii=False),
            ),
            (
                "2026-12-18",
                "CI005019.WI",
                "citic_industry",
                1.32,
                0.37,
                -0.23,
                1.80,
                json.dumps({"display_name": "食品饮料"}, ensure_ascii=False),
            ),
            (
                "2026-12-18",
                "BP",
                "style",
                9.99,
                9.99,
                9.99,
                9.99,
                json.dumps({"display_name": "电子"}, ensure_ascii=False),
            ),
        ],
    )

    # 10. sector_divergence_events (25 rows to test LIMIT 20 + latest ordering + dim_assets names)
    div_rows = []
    for i in range(25):
        dt = (date(2026, 11, 1) + timedelta(days=i)).isoformat()
        div_rows.append(
            (
                f"div_{i:02d}",
                "801080.SI",
                dt,
                "603986.SH",
                "688981.SH",
                round(0.15 + i * 0.01, 4),
                json.dumps(
                    {
                        "sector_name": "电子",
                        "spread_60d": round(0.30 + i * 0.01, 4),
                        "laggard_vetoed": 0,
                    },
                    ensure_ascii=False,
                ),
            )
        )
    conn.executemany(
        """
        INSERT INTO sector_divergence_events
        (event_id, sector_code, trade_date, leader_symbol, laggard_symbol, spread_20d, details_json)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        div_rows,
    )

    # 11. veto_flags_daily (older date + latest date 2026-12-21)
    conn.executemany(
        "INSERT INTO veto_flags_daily (symbol, trade_date, is_vetoed, veto_reasons_json) VALUES (?, ?, ?, ?)",
        [
            ("600519.SH", "2026-12-20", 1, json.dumps(["OLD_STALE_REASON"])),
            ("600519.SH", "2026-12-21", 0, "[]"),
            (
                "600608.SH",
                "2026-12-21",
                1,
                json.dumps(["INVESTIGATION_OR_DELIST_WARNING", "LIQUIDITY_DROUGHT"]),
            ),
            (
                "000010.SZ",
                "2026-12-21",
                1,
                json.dumps(["INVESTIGATION_OR_DELIST_WARNING"]),
            ),
            (
                "002001.SZ",
                "2026-12-21",
                1,
                json.dumps(["HIGH_PLEDGE_LIQUIDATION_RISK"]),
            ),
        ],
    )

    # 12. bars_daily_raw (60 days starting 2026-09-01)
    bar_start = date(2026, 9, 1)
    bar_rows = []
    for i in range(60):
        dt = (bar_start + timedelta(days=i)).isoformat()
        # 603986.SH: rises steadily from 100 to 120 (latest_close = 120.0)
        p_603 = round(100.0 + (20.0 * i / 59.0), 2)
        bar_rows.append(("603986.SH", "stock", dt, p_603, round(p_603 - 1.0, 2)))
        # 688981.SH: flat near 50.0 (latest_close = 50.0, stop 49.0 -> distance 2.0% <= 3%!)
        bar_rows.append(("688981.SH", "stock", dt, 50.0, 49.5))
        # 600519.SH: closed at day 10 (price 100), then rallies to 120 by day 30 (+20% post_exit_20d!)
        p_mt = 100.0 if i <= 10 else round(100.0 + (i - 10) * 1.0, 2)
        bar_rows.append(("600519.SH", "stock", dt, p_mt, round(p_mt - 1.0, 2)))
        # 300750.SZ: enters at day 5 (100), stop at 95 (-5%), drops to low 82 and close 85 (-15%) -> breach extra dd -10%
        if i <= 5:
            p_catl, l_catl = 100.0, 99.0
        elif i <= 25:
            p_catl, l_catl = 85.0, 82.0
        else:
            p_catl, l_catl = 85.0, 84.0
        bar_rows.append(("300750.SZ", "stock", dt, p_catl, l_catl))
        # 600608.SH: vetoed stock open at 10.0, drops to 8.0
        p_st = round(10.0 - i * 0.03, 2)
        bar_rows.append(("600608.SH", "stock", dt, p_st, round(p_st - 0.1, 2)))
        # 002001.SZ: skipped stock at day 5 (20.0), drops to 16.0 by day 25 (-20%!)
        p_skip = 20.0 if i <= 5 else (16.0 if i >= 25 else round(20.0 - (i - 5) * 0.2, 2))
        bar_rows.append(("002001.SZ", "stock", dt, p_skip, round(p_skip - 0.2, 2)))
    conn.executemany(
        "INSERT INTO bars_daily_raw (symbol, asset_type, trade_date, close, low) VALUES (?, ?, ?, ?, ?)",
        bar_rows,
    )

    # 13. trade_decision_journal
    d5 = (bar_start + timedelta(days=5)).isoformat()
    d10 = (bar_start + timedelta(days=10)).isoformat()
    conn.executemany(
        """
        INSERT INTO trade_decision_journal
        (entry_id, symbol, action, trade_date, framework_id, stop_loss_price, snapshot_7d_json, notes, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                "tdj_open_semi_1",
                "603986.SH",
                "buy",
                d5,
                "fw_alpha_one",
                108.0,  # latest 120 -> distance 10.0%, pos 20% -> risk 2.0%
                json.dumps({"status": "OPEN", "fill_price": 102.0, "position_size_pct": 20.0}),
                "存储核心龙一",
                f"{d5}T09:30:00Z",
            ),
            (
                "tdj_open_semi_2",
                "688981.SH",
                "buy",
                d5,
                "fw_alpha_one",
                49.0,  # latest 50 -> distance 2.0% (<=3% near_stop!), pos 15% -> risk 0.30%
                json.dumps({"status": "OPEN", "fill_price": 50.0, "position_size_pct": 15.0}),
                "晶圆代工同主线",
                f"{d5}T09:35:00Z",
            ),
            (
                "tdj_open_vetoed",
                "600608.SH",
                "buy",
                d5,
                "fw_calmar_fallback",
                7.5,
                json.dumps(
                    {
                        "status": "OPEN",
                        "fill_price": 9.8,
                        "position_size_pct": 5.0,
                        "veto_triggered_at_entry": False,
                    }
                ),
                "后续触发排雷",
                f"{d5}T09:40:00Z",
            ),
            (
                "tdj_closed_missed_gain",
                "600519.SH",
                "buy",
                d5,
                "fw_alpha_one",
                92.0,
                json.dumps(
                    {
                        "status": "CLOSED",
                        "fill_price": 95.0,
                        "exit_date": d10,
                        "exit_price": 100.0,
                        "realized_pnl_pct": 5.26,
                        "position_size_pct": 10.0,
                    }
                ),
                "过早止盈测试",
                f"{d5}T09:45:00Z",
            ),
            (
                "tdj_closed_stop_breach",
                "300750.SZ",
                "buy",
                d5,
                "fw_calmar_fallback",
                95.0,  # entry 100, stop -5%, min_low 82, realized -15% -> extra dd -10.0%
                json.dumps(
                    {
                        "status": "CLOSED",
                        "fill_price": 100.0,
                        "exit_date": (bar_start + timedelta(days=25)).isoformat(),
                        "exit_price": 85.0,
                        "realized_pnl_pct": -15.0,
                        "position_size_pct": 10.0,
                    }
                ),
                "扛单未止损测试",
                f"{d5}T09:50:00Z",
            ),
            (
                "tdj_skip_veto",
                "002001.SZ",
                "skip",
                d5,
                "fw_alpha_one",
                None,
                json.dumps({"status": "CLOSED", "position_size_pct": 0.0}),
                "高质押排雷放弃",
                f"{d5}T09:55:00Z",
            ),
        ],
    )

    conn.commit()
    conn.close()
    return db_path


def test_overview_market_state_decay_macro_pulse_and_cne6(tmp_path, monkeypatch):
    lake = tmp_path / "lake_v2"
    _make_v2_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))
    client = TestClient(create_app())

    resp = client.get("/api/research/pit-cockpit/overview?profile=aggressive")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["available"] is True

    # 1. market_state new fields alongside legacy fields
    ms = body["market_state"]
    assert ms["regime_label"] == "range_chop"
    assert ms["trend_score"] == 39.74
    assert ms["breadth_score"] == 41.87
    assert ms["money_effect_score"] == 54.46
    assert ms["large_vs_small_20d"] == -6.95
    assert ms["multi_idx_above_ma20_ratio"] == 0.7
    assert ms["multi_idx_above_ma60_ratio"] == 0.25
    assert ms["hysteresis_confirm_days"] == 3
    assert ms["index_trend_scores"] == {
        "000300.SH": 30.49,
        "000905.SH": 40.23,
        "000852.SH": 36.19,
        "399006.SZ": 22.52,
    }

    # 2. decay_monitor frameworks cash_period_ratio_pct and calmar (explicit & fallback)
    by_fw = {fw["framework_id"]: fw for fw in body["decay_monitor"]["frameworks"]}
    assert by_fw["fw_alpha_one"]["cash_period_ratio_pct"] == 33.7
    assert by_fw["fw_alpha_one"]["with_kill_switch"]["calmar"] == 1.45
    assert by_fw["fw_calmar_fallback"]["cash_period_ratio_pct"] == 42.5
    assert by_fw["fw_calmar_fallback"]["with_kill_switch"]["calmar"] == 1.5

    # 3. macro_pit_pulse
    pulse = body["macro_pit_pulse"]
    assert pulse["available"] is True
    expected_ids = {
        "CN_BOND_10Y",
        "CN_BOND_30Y",
        "CN_BOND_10Y_2Y",
        "CN_US_10Y_SPREAD",
        "US_HY_CREDIT_OAS",
        "US_VIX_INDEX",
        "CN_M1_M2_SCISSORS",
        "CN_MARGIN_BALANCE_TOTAL_YI",
        "HK_SOUTHBOUND_NET_BUY",
    }
    assert set(pulse["series"].keys()) == expected_ids
    cn10 = pulse["series"]["CN_BOND_10Y"]
    assert len(cn10["series_60d"]) == 60
    assert len(cn10["series_250d"]) == 250
    assert cn10["delta"] == 0.001
    assert cn10["delta_20d"] == 0.02
    assert cn10["series_60d"][-1] == {"date": cn10["latest_date"], "value": cn10["latest_value"]}

    # 4. cne6_style_pulse (excludes ind_b101 & country, compounds 5D/20D/60D)
    cne6 = body["cne6_style_pulse"]
    assert cne6["available"] is True
    cne6_names = [f["factor_name"] for f in cne6["factors"]]
    assert "ind_b101" not in cne6_names
    assert "country" not in cne6_names
    assert cne6_names == ["size", "momentum", "btop", "growth"]
    size_f = cne6["factors"][0]
    assert size_f["ret_5d_pct"] == round(((1.001**5) - 1.0) * 100.0, 2)
    assert size_f["ret_20d_pct"] == round(((1.001**20) - 1.0) * 100.0, 2)
    assert size_f["ret_60d_pct"] == round(((1.001**60) - 1.0) * 100.0, 2)


def test_overview_degrades_cleanly_when_optional_tables_and_columns_absent(tmp_path, monkeypatch):
    lake = tmp_path / "minimal_lake"
    db_path = lake / "lake" / "research.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.executescript("""
            CREATE TABLE market_regime_daily (
                trade_date TEXT PRIMARY KEY,
                regime_label TEXT,
                trend_score REAL,
                fan_rotation_speed REAL,
                bubble_temp_score REAL,
                growth_vs_value_20d REAL,
                sentiment_phase TEXT
            );
            INSERT INTO market_regime_daily VALUES ('2026-12-21', 'range', 45.0, NULL, 30.0, 1.2, 'neutral');
        """)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))
    client = TestClient(create_app())

    resp = client.get("/api/research/pit-cockpit/overview")
    assert resp.status_code == 200
    body = resp.json()
    assert body["available"] is True
    assert body["market_state"]["breadth_score"] is None
    assert body["market_state"]["large_vs_small_20d"] is None
    assert body["market_state"]["index_trend_scores"] == {}
    assert body["macro_pit_pulse"] == {"available": False, "as_of_date": None, "series": {}}
    assert body["cne6_style_pulse"] == {"available": False, "as_of_date": None, "factors": []}


def test_patterns_endpoint_regime_matrix_small_sample_and_filters(tmp_path, monkeypatch):
    lake = tmp_path / "lake_v2"
    _make_v2_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))
    client = TestClient(create_app())

    all_resp = client.get("/api/research/pit-cockpit/patterns")
    assert all_resp.status_code == 200, all_resp.text
    body = all_resp.json()
    assert body["available"] is True
    assert body["current_regime_label"] == "range_chop"
    assert body["summary"] == {"total": 3, "green": 1, "yellow": 1, "red": 1}
    assert body["total"] == 3

    by_id = {p["pattern_id"]: p for p in body["patterns"]}
    green = by_id["pat_vcp_green"]
    assert green["status"] == "GREEN"
    assert green["is_small_sample"] is False
    assert green["current_regime_win_rate"] == 0.54
    assert green["payoff_ratio"] == 1.85
    assert green["expectancy"] == 0.062
    assert green["barrier_success_prob"] == 0.41

    small = by_id["pat_small_yellow"]
    assert small["status"] == "YELLOW"
    assert small["sample_count"] == 18
    assert small["is_small_sample"] is True
    assert small["current_regime_win_rate"] == 0.625

    red = by_id["pat_decay_red"]
    assert red["status"] == "RED"
    assert red["current_regime_win_rate"] == 0.37

    # Filter by status & substring q
    f_red = client.get("/api/research/pit-cockpit/patterns?status=RED").json()
    assert f_red["total"] == 1
    assert f_red["summary"]["total"] == 3
    assert f_red["patterns"][0]["pattern_id"] == "pat_decay_red"

    f_q = client.get("/api/research/pit-cockpit/patterns?q=地量").json()
    assert f_q["total"] == 1
    assert f_q["patterns"][0]["pattern_id"] == "pat_small_yellow"

    # Invalid status rejected cleanly with 422
    assert client.get("/api/research/pit-cockpit/patterns?status=BLUE").status_code == 422


def test_industries_rotation_quadrants_and_divergences(tmp_path, monkeypatch):
    lake = tmp_path / "lake_v2"
    _make_v2_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))
    client = TestClient(create_app())

    resp = client.get("/api/research/pit-cockpit/industries")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["available"] is True
    assert body["total"] == 5

    by_sym = {row["symbol"]: row for row in body["industries"]}
    # Direct SW1 code match + 主升强势
    assert by_sym["801080.SI"]["quadrant"] == "主升强势"
    assert by_sym["801080.SI"]["odds_score"] == 2.8
    assert by_sym["801080.SI"]["trend_score"] == 0.65
    assert by_sym["801080.SI"]["crowding_score"] == 1.42
    # CITIC alias match (家用电器 -> 家电) + 超跌反弹
    assert by_sym["801110.SI"]["quadrant"] == "超跌反弹"
    assert by_sym["801110.SI"]["odds_score"] == 1.95
    assert by_sym["801110.SI"]["crowding_score"] == -0.29
    # CITIC exact name match + 高位回撤
    assert by_sym["801120.SI"]["quadrant"] == "高位回撤"
    assert by_sym["801120.SI"]["odds_score"] == 1.32
    # No rotation signal + 弱势寻底
    assert by_sym["801180.SI"]["quadrant"] == "弱势寻底"
    assert by_sym["801180.SI"]["odds_score"] is None
    # Short history -> None quadrant
    assert by_sym["801980.SI"]["quadrant"] is None

    # Sort by odds_score
    by_odds = client.get("/api/research/pit-cockpit/industries?sort_by=odds_score").json()
    assert by_odds["industries"][0]["symbol"] == "801080.SI"

    # Divergences: latest 20 of 25, enriched with dim_assets names
    divs = body["divergences"]
    assert len(divs) == 20
    assert divs[0]["event_id"] == "div_24"
    assert divs[0]["sector_name"] == "电子"
    assert divs[0]["leader_name"] == "兆易创新"
    assert divs[0]["laggard_name"] == "中芯国际"
    assert divs[0]["spread_20d"] == 0.39
    assert divs[0]["spread_20d_pct"] == 39.0


def test_vetoes_search_reason_filter_pagination_and_journal_overlap(tmp_path, monkeypatch):
    lake = tmp_path / "lake_v2"
    _make_v2_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))
    client = TestClient(create_app())

    resp = client.get("/api/research/pit-cockpit/vetoes")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["available"] is True
    assert body["trade_date"] == "2026-12-21"
    assert body["total"] == 3
    assert body["all_vetoed_count"] == 3
    assert body["reason_counts"] == {
        "INVESTIGATION_OR_DELIST_WARNING": 2,
        "LIQUIDITY_DROUGHT": 1,
        "HIGH_PLEDGE_LIQUIDATION_RISK": 1,
    }
    # 600608.SH is OPEN in journal; 002001.SZ is CLOSED skip -> NOT in overlap!
    assert body["journal_overlap_symbols"] == ["600608.SH"]
    by_sym = {item["symbol"]: item for item in body["items"]}
    assert by_sym["600608.SH"]["in_open_journal"] is True
    assert by_sym["002001.SZ"]["in_open_journal"] is False

    # Search q
    q_resp = client.get("/api/research/pit-cockpit/vetoes?q=美丽").json()
    assert q_resp["total"] == 1
    assert q_resp["items"][0]["symbol"] == "000010.SZ"

    # Reason filter
    r_resp = client.get(
        "/api/research/pit-cockpit/vetoes?reason=INVESTIGATION_OR_DELIST_WARNING"
    ).json()
    assert r_resp["total"] == 2
    assert r_resp["reason_counts"]["HIGH_PLEDGE_LIQUIDATION_RISK"] == 1

    # Pagination
    p_resp = client.get("/api/research/pit-cockpit/vetoes?limit=2&offset=1").json()
    assert p_resp["total"] == 3
    assert len(p_resp["items"]) == 2
    assert [x["symbol"] for x in p_resp["items"]] == ["002001.SZ", "600608.SH"]


def test_veto_check_valid_clean_vetoed_and_invalid(tmp_path, monkeypatch):
    lake = tmp_path / "lake_v2"
    _make_v2_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))
    client = TestClient(create_app())

    # Clean stock with SW2021 + CSI_INDEX memberships -> MUST return SW1 ('食品饮料'), NOT '上证50'
    r_clean = client.get("/api/research/pit-cockpit/veto-check?symbol=600519")
    assert r_clean.status_code == 200, r_clean.text
    clean = r_clean.json()
    assert clean["available"] is True
    assert clean["symbol"] == "600519.SH"
    assert clean["name"] == "贵州茅台"
    assert clean["is_vetoed"] is False
    assert clean["veto_reasons"] == []
    assert clean["veto_trade_date"] == "2026-12-21"
    assert clean["latest_close"] == 149.0
    assert clean["sw1_industry"] == "食品饮料"

    # Vetoed stock
    r_veto = client.get("/api/research/pit-cockpit/veto-check?symbol=600608.SH")
    assert r_veto.status_code == 200
    veto = r_veto.json()
    assert veto["is_vetoed"] is True
    assert "LIQUIDITY_DROUGHT" in veto["veto_reasons"]
    assert veto["sw1_industry"] == "商贸零售"

    # Invalid symbol -> 422
    assert client.get("/api/research/pit-cockpit/veto-check?symbol=bad;sql").status_code == 422
    assert client.get("/api/research/pit-cockpit/veto-check").status_code == 422


def test_journal_enrichment_portfolio_summary_behavior_audit_and_logic_themes(
    tmp_path, monkeypatch
):
    lake = tmp_path / "lake_v2"
    _make_v2_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))

    app = FastAPI()
    app.include_router(routes_mod.router)

    # Inject mock Logic OS enricher to prove portfolio_summary runs AFTER enrich_cockpit_journal
    def _fake_enrich(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for e in entries:
            item = dict(e)
            if item["symbol"] in {"603986.SH", "688981.SH"}:
                item["logic_link"] = {
                    "linked": True,
                    "theme_slug": "ai_compute",
                    "theme_name": "AI算力与存储",
                }
                item["logic_alert"] = (
                    {"tone": "danger", "label": "法证红灯"}
                    if item["symbol"] == "688981.SH"
                    else {"tone": "ok", "label": "正常"}
                )
                item["beta_alpha"] = {
                    "stock_return_pct": 12.0,
                    "sector_beta_pct": 4.0,
                    "alpha_return_pct": 8.0,
                }
            else:
                item["logic_link"] = None
                item["logic_alert"] = None
                item["beta_alpha"] = None
            out.append(item)
        return out

    app.state.research = SimpleNamespace(logic=SimpleNamespace(enrich_cockpit_journal=_fake_enrich))
    client = TestClient(app)

    resp = client.get("/api/research/pit-cockpit/journal")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["available"] is True

    by_id = {e["entry_id"]: e for e in body["entries"]}
    # Entry-level enrichments
    assert by_id["tdj_open_semi_1"]["single_trade_risk_pct"] == 2.0
    assert by_id["tdj_open_semi_1"]["sw1_industry"] == "电子"
    assert by_id["tdj_open_semi_2"]["single_trade_risk_pct"] == 0.3
    assert by_id["tdj_closed_missed_gain"]["single_trade_risk_pct"] is None
    assert by_id["tdj_closed_missed_gain"]["sw1_industry"] == "食品饮料"
    assert by_id["tdj_closed_missed_gain"]["post_exit_20d_ret_pct"] == 20.0
    assert by_id["tdj_closed_stop_breach"]["stop_breach_extra_dd_pct"] == -10.0

    ps = body["portfolio_summary"]
    # Open positions: 20 + 15 + 5 = 40.0 vs target 34.8 -> gap +5.2
    assert ps["open_total_position_pct"] == 40.0
    assert ps["target_equity_budget_pct"] == 34.8
    assert ps["budget_gap_pct"] == 5.2
    assert ps["max_single_position_pct"] == 20.0
    assert ps["near_stop_count"] == 1  # tdj_open_semi_2 distance = 2.0% <= 3.0%
    assert ps["logic_alert_count"] == 1  # tdj_open_semi_2 tone = danger
    assert ps["veto_open_count"] == 1  # tdj_open_vetoed is in latest veto_flags_daily
    assert ps["total_stop_risk_pct"] > 2.3

    # Dual concentration: Top SW1 industries + Logic OS theme alert (>30%)
    assert ps["top_industries"][0] == {"name": "电子", "weight_pct": 35.0, "count": 2}
    assert ps["top_themes"] == [
        {
            "theme_slug": "ai_compute",
            "theme_name": "AI算力与存储",
            "weight_pct": 35.0,
            "stop_risk_pct": 2.3,
            "count": 2,
            "alert": True,
        }
    ]

    # Behavior audit (post-exit 20D, stop breach extra dd, skip validation)
    ba = ps["behavior_audit"]
    assert ba["missed_gain_count"] == 1
    assert ba["avg_post_exit_20d_pct"] == 10.0  # (20.0 + 0.0) / 2 closed with exit_date
    assert ba["stop_breach_count"] == 1
    assert ba["avg_stop_breach_extra_dd_pct"] == -10.0
    assert ba["skip_count"] == 1
    assert ba["skip_avg_20d_ret_pct"] == -20.0

    # Framework attribution
    fw_by_id = {f["framework_id"]: f for f in ps["framework_attribution"]}
    assert fw_by_id["fw_alpha_one"]["count"] == 4
    assert fw_by_id["fw_alpha_one"]["closed_count"] == 2
    assert fw_by_id["fw_alpha_one"]["win_rate_pct"] == 100.0
    assert fw_by_id["fw_alpha_one"]["avg_pnl_pct"] == 5.26
    assert fw_by_id["fw_alpha_one"]["avg_alpha_pct"] == 8.0
    assert fw_by_id["fw_calmar_fallback"]["win_rate_pct"] == 0.0
    assert fw_by_id["fw_calmar_fallback"]["avg_pnl_pct"] == -15.0


def test_missing_lake_and_mode_ro_enforcement_for_new_endpoints(tmp_path, monkeypatch):
    # 1. Missing lake degrades gracefully (200 available=False)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", "/dev/null/no-workdisk")
    client = TestClient(create_app())
    for url in (
        "/api/research/pit-cockpit/patterns",
        "/api/research/pit-cockpit/vetoes",
        "/api/research/pit-cockpit/veto-check?symbol=600519",
    ):
        resp = client.get(url)
        assert resp.status_code == 200, (url, resp.text)
        body = resp.json()
        assert body["available"] is False
        assert body["reason"] == "pit_lake_not_found"

    # 2. All new GET routes enforce mode=ro + uri=True
    lake = tmp_path / "ro_lake"
    _make_v2_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))

    connect_calls: list[tuple[str, dict[str, Any]]] = []
    real_connect = sqlite3.connect

    def spy_connect(database, *args, **kwargs):
        connect_calls.append((str(database), dict(kwargs)))
        return real_connect(database, *args, **kwargs)

    monkeypatch.setattr(routes_mod.sqlite3, "connect", spy_connect)

    for url in (
        "/api/research/pit-cockpit/overview",
        "/api/research/pit-cockpit/patterns",
        "/api/research/pit-cockpit/industries",
        "/api/research/pit-cockpit/vetoes",
        "/api/research/pit-cockpit/veto-check?symbol=600519",
        "/api/research/pit-cockpit/journal",
    ):
        assert client.get(url).status_code == 200

    assert len(connect_calls) >= 6
    for target, kwargs in connect_calls:
        assert "mode=ro" in target
        assert kwargs.get("uri") is True


def _make_phase2_etf_lake(root: Path) -> Path:
    """Seed deterministic offline PIT lake for Phase 2 ETF universe & backtest tests."""
    db_path = root / "lake" / "research.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE dim_assets (
            symbol TEXT PRIMARY KEY,
            code TEXT,
            name TEXT,
            asset_type TEXT
        );
        CREATE TABLE bars_daily_raw (
            symbol TEXT,
            trade_date TEXT,
            asset_type TEXT,
            close REAL,
            amount REAL,
            PRIMARY KEY (symbol, trade_date)
        );
        CREATE TABLE fund_records_pit (
            symbol TEXT,
            business_date TEXT,
            record_type TEXT,
            unit_nav REAL,
            acc_nav REAL
        );
        CREATE TABLE adjustment_factors (
            symbol TEXT,
            trade_date TEXT,
            adj_factor REAL,
            cum_factor REAL
        );
        CREATE TABLE bond_daily_raw (
            symbol TEXT,
            trade_date TEXT,
            close REAL,
            PRIMARY KEY (symbol, trade_date)
        );
    """)

    conn.executemany(
        "INSERT INTO dim_assets (symbol, code, name, asset_type) VALUES (?, ?, ?, ?)",
        [
            ("510300.SH", "510300", "沪深300ETF华泰柏瑞", "etf"),
            ("511010.SH", "511010", "国债ETF", "etf"),
            ("511260.SH", "511260", "十年国债ETF国泰", "etf"),
            ("518880.SH", "518880", "黄金ETF华安", "etf"),
            ("513100.SH", "513100", "纳指ETF", "etf"),
            ("511990.SH", "511990", "华宝添益ETF", "etf"),
            ("589999.SH", "589999", "无行情占位ETF", "etf"),
        ],
    )

    # Generate ~500 weekdays spanning 2021-11-01 .. 2023-10-31 (covers 2022_drawdown stress window!)
    trading_days: list[str] = []
    cur = date(2021, 11, 1)
    while cur <= date(2023, 10, 31):
        if cur.weekday() < 5:
            trading_days.append(cur.isoformat())
        cur += timedelta(days=1)

    bar_rows: list[tuple[str, str, str, float, float]] = []
    nav_rows: list[tuple[str, str, str, float, float]] = []
    bond_rows: list[tuple[str, str, float]] = []

    # 000300.SH benchmark: dips during 2022_drawdown then recovers
    bench_px = 5000.0
    for dt in trading_days:
        if "2021-12-13" <= dt <= "2022-10-31":
            bench_px *= 0.9985
        else:
            bench_px *= 1.0008
        bar_rows.append(("000300.SH", dt, "benchmark", round(bench_px, 2), 1e10))

    # CN_BOND_1Y: 2.52% yield -> +0.01% per trading day
    for dt in trading_days:
        bond_rows.append(("CN_BOND_1Y", dt, 2.52))

    # 510300.SH (Tier 2 NAV TR): pre-listing IPO row BEFORE min_bar_dt, a 2:1 split + 10% cash dividend!
    # Constant true daily return = +0.001 (0.1%/day) every day so exact TR is deterministic!
    nav_rows.append(("510300.SH", "2021-10-15", "nav", 1.0, 1.0))  # pre-listing IPO row
    u_300 = 2.0
    s_300 = 0.5
    c_300 = 0.0
    for idx, dt in enumerate(trading_days):
        if idx > 0:
            # True economic +0.1% daily move
            u_300 *= 1.001
            # Day 50: 1-for-2 stock split (unit halves, S doubles -> acc_nav unchanged!)
            if idx == 50:
                u_300 /= 2.0
                s_300 *= 2.0
            # Day 100: cash dividend = 5% of unit_nav (unit drops 5%, cum_div_c increases!)
            if idx == 100:
                div_ps = u_300 * 0.05
                u_300 -= div_ps
                c_300 += s_300 * div_ps
        a_300 = s_300 * u_300 + c_300
        bar_rows.append(("510300.SH", dt, "etf", round(u_300, 4), 5e9))
        # Leave last 2 days without NAV to exercise trailing bar stitch!
        if idx < len(trading_days) - 2:
            nav_rows.append(("510300.SH", dt, "nav", round(u_300, 6), round(a_300, 6)))

    # 511010.SH (Tier 2 NAV TR, par-100 bond ETF with S=0.01, steady +0.02%/day)
    u_bd5 = 100.0
    for idx, dt in enumerate(trading_days):
        if idx > 0:
            u_bd5 *= 1.0002
        bar_rows.append(("511010.SH", dt, "etf", round(u_bd5, 4), 3e9))
        nav_rows.append(("511010.SH", dt, "nav", round(u_bd5, 6), round(u_bd5 * 0.01, 6)))

    # 511260.SH (later inception: starts at index 20 -> becomes limiting_symbol! + drops day 25 to test missing_dates_dropped)
    u_bd10 = 100.0
    for idx, dt in enumerate(trading_days[20:], start=20):
        if idx == 25:
            continue
        if idx > 20:
            u_bd10 *= 1.0003
        bar_rows.append(("511260.SH", dt, "etf", round(u_bd10, 4), 2e9))
        nav_rows.append(("511260.SH", dt, "nav", round(u_bd10, 6), round(u_bd10 * 0.01, 6)))

    # 518880.SH (Tier 1 adjustment_factors QFQ: raw close halves on day 40, cum_factor doubles -> smooth TR!)
    raw_gold = 4.0
    cum_f = 1.0
    for idx, dt in enumerate(trading_days):
        if idx > 0:
            raw_gold *= 1.0005
            if idx == 40:
                raw_gold /= 2.0
                cum_f *= 2.0
        bar_rows.append(("518880.SH", dt, "etf", round(raw_gold, 6), 4e9))
        if idx in (0, 40):
            conn.execute(
                "INSERT INTO adjustment_factors (symbol, trade_date, adj_factor, cum_factor) VALUES (?, ?, ?, ?)",
                ("518880.SH", dt, 1.0, cum_f),
            )

    # 513100.SH (Tier 3 raw close ONLY, contains -50% unadjusted split on day 60!)
    raw_ndx = 5.0
    for idx, dt in enumerate(trading_days):
        if idx > 0:
            raw_ndx *= 1.0004
            if idx == 60:
                raw_ndx *= 0.5
        bar_rows.append(("513100.SH", dt, "etf", round(raw_ndx, 4), 1e9))

    # 511990.SH (Tier 3 money-market flat price)
    for dt in trading_days:
        bar_rows.append(("511990.SH", dt, "etf", 100.0, 8e9))

    conn.executemany(
        "INSERT INTO bars_daily_raw (symbol, trade_date, asset_type, close, amount) VALUES (?, ?, ?, ?, ?)",
        bar_rows,
    )
    conn.executemany(
        "INSERT INTO fund_records_pit (symbol, business_date, record_type, unit_nav, acc_nav) VALUES (?, ?, ?, ?, ?)",
        nav_rows,
    )
    conn.executemany(
        "INSERT INTO bond_daily_raw (symbol, trade_date, close) VALUES (?, ?, ?)",
        bond_rows,
    )
    conn.commit()
    conn.close()
    return db_path


def test_etf_universe_listing_filters_presets_and_missing_lake(tmp_path, monkeypatch):
    # Missing lake degrades gracefully with presets still available
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", "/dev/null/no-workdisk")
    client = TestClient(create_app())
    miss = client.get("/api/research/pit-cockpit/etf-universe")
    assert miss.status_code == 200
    miss_body = miss.json()
    assert miss_body["available"] is False
    assert miss_body["reason"] == "pit_lake_not_found"
    assert "pit_allocation_default" in miss_body["presets"]
    assert len(miss_body["gs_mapping_rules"]) >= 10

    lake = tmp_path / "etf_lake"
    _make_phase2_etf_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))

    resp = client.get("/api/research/pit-cockpit/etf-universe?limit=50")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["available"] is True
    # 589999.SH has no bars and must be excluded; CASH_CN + 6 ETFs with bars = 7 items
    syms = [item["symbol"] for item in body["items"]]
    assert "589999.SH" not in syms
    assert syms[0] == "CASH_CN"
    assert body["total"] == 7

    by_sym = {item["symbol"]: item for item in body["items"]}
    assert by_sym["CASH_CN"]["return_tier"] == "cash_1y"
    assert by_sym["510300.SH"]["has_nav_tr"] is True
    assert by_sym["510300.SH"]["return_tier"] == "nav_tr"
    assert by_sym["513100.SH"]["return_tier"] == "raw_close"
    assert "unadjusted_raw_price_only" in by_sym["513100.SH"]["warnings"]
    assert "known_unadjusted_split" in by_sym["513100.SH"]["warnings"]
    assert "money_market_off_price_yield" in by_sym["511990.SH"]["warnings"]

    # Category & substring filter
    cash_only = client.get("/api/research/pit-cockpit/etf-universe?category=cash").json()
    assert {x["symbol"] for x in cash_only["items"]} == {"CASH_CN", "511990.SH"}
    q_gold = client.get("/api/research/pit-cockpit/etf-universe?q=黄金").json()
    assert [x["symbol"] for x in q_gold["items"]] == ["518880.SH"]


def test_etf_drawdown_window_and_recovery():
    from app.research_web.analytics_drawdown import MAX_DRAWDOWN

    for window, expected_pct in [([80, 90], 0), ([100, 80, 90], -20), ([100, 120, 90], -25)]:
        result = MAX_DRAWDOWN.calculate(window, initial_nav=None, version="1.0.0")
        strategy = routes_mod._compute_series_drawdown(list("abc")[: len(window)], window)
        assert strategy[1] == round(result.signed_ratio * 100, 2) == expected_pct

    assert routes_mod._compute_series_drawdown(list("abcde"), [100, 100, 80, 80, 100]) == (
        [0, 0, -20, -20, 0],
        -20,
        "b",
        "c",
        2,
        1,
        2,
    )
    assert routes_mod._compute_series_drawdown([], []) == ([], 0, None, None, None, 0, 0)


def test_etf_backtest_3tier_tr_split_dividend_and_cash_cn(tmp_path, monkeypatch):
    lake = tmp_path / "etf_lake"
    _make_phase2_etf_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))
    client = TestClient(create_app())

    # 1. Tier 2 NAV TR (510300.SH with split + dividend + trailing stitch) + Tier 1 QFQ (518880.SH) + CASH_CN
    resp = client.post(
        "/api/research/pit-cockpit/etf-backtest",
        json={
            "holdings": [
                {"symbol": "510300.SH", "weight_pct": 50.0},
                {"symbol": "518880.SH", "weight_pct": 30.0},
                {"symbol": "CASH_CN", "weight_pct": 20.0},
            ],
            "lookback": "MAX",
            "rebalance_freq": "none",
            "benchmark": "000300.SH",
            "fee_bps": 0.0,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["available"] is True
    assert body["trading_days"] > 450
    assert len(body["curve"]) <= 400
    assert body["metrics"]["max_drawdown_pct"] == 0.0  # all 3 series strictly monotonic positive!

    contrib = {c["symbol"]: c for c in body["holding_contributions"]}
    assert contrib["510300.SH"]["return_tier"] == "nav_tr"
    assert contrib["518880.SH"]["return_tier"] == "adj_qfq"
    assert contrib["CASH_CN"]["return_tier"] == "cash_1y"
    # Verify exact multiplicative TR neutralized both the 1:2 split AND 5% dividend on 510300.SH!
    expected_300 = round(((1.001 ** (body["trading_days"] - 1)) - 1.0) * 100.0, 2)
    assert abs(contrib["510300.SH"]["total_return_pct"] - expected_300) < 0.5
    # Verify Tier 1 QFQ neutralized the 1:2 split on 518880.SH!
    expected_gold = round(((1.0005 ** (body["trading_days"] - 1)) - 1.0) * 100.0, 2)
    assert abs(contrib["518880.SH"]["total_return_pct"] - expected_gold) < 0.2
    assert contrib["CASH_CN"]["total_return_pct"] > 4.0

    # 2. Tier 3 raw_close with unadjusted split must surface explicit warnings
    raw_resp = client.post(
        "/api/research/pit-cockpit/etf-backtest",
        json={
            "holdings": [
                {"symbol": "513100.SH", "weight_pct": 50.0},
                {"symbol": "CASH_CN", "weight_pct": 50.0},
            ],
            "lookback": "MAX",
            "rebalance_freq": "none",
            "benchmark": "000300.SH",
            "fee_bps": 0.0,
        },
    ).json()
    assert raw_resp["available"] is True
    assert "513100.SH:unadjusted_raw_price_only" in raw_resp["data_warnings"]
    assert "513100.SH:suspected_unadjusted_split" in raw_resp["data_warnings"]


def test_etf_backtest_inner_join_rebalance_fee_drag_60_40_and_stress_windows(tmp_path, monkeypatch):
    lake = tmp_path / "etf_lake"
    _make_phase2_etf_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))
    client = TestClient(create_app())

    common_holdings = [
        {"symbol": "510300.SH", "weight_pct": 60.0},
        {"symbol": "511260.SH", "weight_pct": 40.0},
    ]
    r_none = client.post(
        "/api/research/pit-cockpit/etf-backtest",
        json={
            "holdings": common_holdings,
            "lookback": "MAX",
            "rebalance_freq": "none",
            "benchmark": "60_40_CN",
            "fee_bps": 10.0,
        },
    ).json()
    r_qtr = client.post(
        "/api/research/pit-cockpit/etf-backtest",
        json={
            "holdings": common_holdings,
            "lookback": "MAX",
            "rebalance_freq": "quarterly",
            "benchmark": "60_40_CN",
            "fee_bps": 10.0,
        },
    ).json()
    r_mon = client.post(
        "/api/research/pit-cockpit/etf-backtest",
        json={
            "holdings": common_holdings,
            "lookback": "MAX",
            "rebalance_freq": "monthly",
            "benchmark": "60_40_CN",
            "fee_bps": 10.0,
        },
    ).json()

    # Inner-join alignment: 511260.SH started 20 days later and dropped 1 interior day!
    assert r_qtr["limiting_symbol"] == "511260.SH"
    assert r_qtr["missing_dates_dropped"] == 1
    assert r_none["metrics"]["total_turnover_pct"] == 0.0
    assert r_none["metrics"]["total_fee_drag_pct"] == 0.0
    assert r_qtr["metrics"]["total_turnover_pct"] > 0.0
    assert r_mon["metrics"]["total_turnover_pct"] >= r_qtr["metrics"]["total_turnover_pct"]
    assert r_mon["metrics"]["total_fee_drag_pct"] > 0.0
    assert r_mon["metrics"]["benchmark_total_return_pct"] is not None
    assert len(r_mon["annual_returns"]) == 3  # 2021, 2022, 2023

    # Stress windows: 2015/2018/2020 unavailable before inception, 2022_drawdown evaluated!
    sw_by_id = {w["window_id"]: w for w in r_qtr["stress_windows"]}
    assert len(sw_by_id) == 6
    assert sw_by_id["2015_crash"]["status"] == "unavailable_before_inception"
    assert sw_by_id["2018_bear"]["status"] == "unavailable_before_inception"
    assert sw_by_id["2018_bear"]["limiting_symbol"] == "511260.SH"
    assert sw_by_id["2022_drawdown"]["status"] == "evaluated"
    assert sw_by_id["2022_drawdown"]["portfolio_return_pct"] is not None

    # Short 1Y lookback distinguishes outside_selected_lookback (holdings existed in 2022)
    # from unavailable_before_inception (holdings did not exist in 2018).
    r_1y = client.post(
        "/api/research/pit-cockpit/etf-backtest",
        json={
            "holdings": common_holdings,
            "lookback": "1Y",
            "rebalance_freq": "quarterly",
            "benchmark": "000300.SH",
            "fee_bps": 5.0,
        },
    ).json()
    sw_1y = {w["window_id"]: w for w in r_1y["stress_windows"]}
    assert sw_1y["2018_bear"]["status"] == "unavailable_before_inception"
    assert sw_1y["2018_bear"]["limiting_symbol"] == "511260.SH"
    assert sw_1y["2022_drawdown"]["status"] == "outside_selected_lookback"
    assert sw_1y["2022_drawdown"]["limiting_symbol"] is None

    # Missing holding emits single-prefixed warning (no double symbol prefix)
    r_missing = client.post(
        "/api/research/pit-cockpit/etf-backtest",
        json={
            "holdings": [
                {"symbol": "510300.SH", "weight_pct": 50.0},
                {"symbol": "599999.SH", "weight_pct": 50.0},
            ],
            "lookback": "MAX",
        },
    ).json()
    assert r_missing["available"] is False
    assert r_missing["reason"] == "insufficient_holding_data"
    assert r_missing["data_warnings"] == ["599999.SH:missing_bars"]


def test_etf_backtest_validation_missing_lake_and_mode_ro(tmp_path, monkeypatch):
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", "/dev/null/no-workdisk")
    client = TestClient(create_app())

    # 1. Invalid payloads -> 422
    invalid_payloads = [
        {"holdings": [{"symbol": "510300.SH", "weight_pct": 100.0}]},  # < 2 holdings
        {
            "holdings": [
                {"symbol": "510300.SH", "weight_pct": 50.0},
                {"symbol": "510300.SH", "weight_pct": 50.0},
            ]
        },  # duplicate symbol
        {
            "holdings": [
                {"symbol": "510300.SH", "weight_pct": 50.0},
                {"symbol": "511260.SH", "weight_pct": 30.0},
            ]
        },  # weights sum != 100
        {
            "holdings": [
                {"symbol": "510300.SH", "weight_pct": 50.0},
                {"symbol": "511260.SH", "weight_pct": 50.0},
            ],
            "start_date": "2023-05-01",
            "end_date": "2023-01-01",
        },  # start >= end
        {
            "holdings": [
                {"symbol": "510300.SH", "weight_pct": 50.0},
                {"symbol": "511260.SH", "weight_pct": 50.0},
            ],
            "unexpected_field": 1,
        },  # extra forbidden
    ]
    for bad in invalid_payloads:
        assert client.post("/api/research/pit-cockpit/etf-backtest", json=bad).status_code == 422

    # 2. Missing lake -> 200 available=False (no X-Research-User-Action required for read-only sim)
    ok_payload = {
        "holdings": [
            {"symbol": "510300.SH", "weight_pct": 60.0},
            {"symbol": "511260.SH", "weight_pct": 40.0},
        ],
        "lookback": "MAX",
    }
    miss = client.post("/api/research/pit-cockpit/etf-backtest", json=ok_payload)
    assert miss.status_code == 200
    assert miss.json()["available"] is False
    assert miss.json()["reason"] == "pit_lake_not_found"

    # 3. mode=ro enforced on both new Phase 2 endpoints
    lake = tmp_path / "ro_etf_lake"
    _make_phase2_etf_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))

    connect_calls: list[tuple[str, dict[str, Any]]] = []
    real_connect = sqlite3.connect

    def spy_connect(database, *args, **kwargs):
        connect_calls.append((str(database), dict(kwargs)))
        return real_connect(database, *args, **kwargs)

    monkeypatch.setattr(routes_mod.sqlite3, "connect", spy_connect)

    assert client.get("/api/research/pit-cockpit/etf-universe").status_code == 200
    assert client.post("/api/research/pit-cockpit/etf-backtest", json=ok_payload).status_code == 200
    assert len(connect_calls) >= 2
    for target, kwargs in connect_calls:
        assert "mode=ro" in target
        assert kwargs.get("uri") is True


# ---------------------------------------------------------------------------
# Phase 3 Offline Tests: Regime-Dynamic ETF Backtest, Alerts + Push, Report Handoff
# ---------------------------------------------------------------------------


def _seed_regime_history(db_path: Path, dates: list[str], labels_by_idx: list[str]) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS market_regime_daily (
                trade_date TEXT PRIMARY KEY,
                regime_label TEXT,
                trend_score REAL
            )
            """)
        conn.executemany(
            "INSERT OR REPLACE INTO market_regime_daily (trade_date, regime_label, trend_score) VALUES (?, ?, ?)",
            [(dt, lbl, 50.0) for dt, lbl in zip(dates, labels_by_idx, strict=True)],
        )
        conn.commit()


def test_etf_backtest_regime_dynamic_strict_causality_and_override(tmp_path, monkeypatch):
    lake = tmp_path / "etf_regime_lake"
    db_path = _make_phase2_etf_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))

    with sqlite3.connect(db_path) as conn:
        common_days = [
            r[0]
            for r in conn.execute(
                "SELECT trade_date FROM bars_daily_raw WHERE symbol = '511260.SH' ORDER BY trade_date ASC"
            ).fetchall()
        ]
    # Cycle through all 5 canonical regimes across the window
    cycle = [
        "bull_main_wave",
        "rebound_rotation",
        "range_chop",
        "bubble_overheat",
        "bear_defensive",
    ]
    labels = [cycle[(i // 60) % len(cycle)] for i in range(len(common_days))]
    _seed_regime_history(db_path, common_days, labels)

    client = TestClient(create_app())

    # 1. Static mode backward compatibility includes mode='static' & regime_summary=None
    static_resp = client.post(
        "/api/research/pit-cockpit/etf-backtest",
        json={
            "holdings": [
                {"symbol": "510300.SH", "weight_pct": 60.0},
                {"symbol": "511260.SH", "weight_pct": 40.0},
            ],
            "lookback": "MAX",
        },
    )
    assert static_resp.status_code == 200, static_resp.text
    static_body = static_resp.json()
    assert static_body["mode"] == "static"
    assert static_body["regime_summary"] is None

    # 2. Dynamic mode auto-derives holdings from default regime_assets
    dyn_agg_resp = client.post(
        "/api/research/pit-cockpit/etf-backtest",
        json={
            "mode": "regime_dynamic",
            "regime_profile": "aggressive",
            "lookback": "MAX",
            "rebalance_freq": "quarterly",
            "fee_bps": 5.0,
        },
    )
    assert dyn_agg_resp.status_code == 200, dyn_agg_resp.text
    dyn_agg = dyn_agg_resp.json()
    assert dyn_agg["available"] is True
    assert dyn_agg["mode"] == "regime_dynamic"
    rs = dyn_agg["regime_summary"]
    assert rs is not None
    assert rs["profile"] == "aggressive"
    assert rs["assets"] == {
        "equity": "510300.SH",
        "bond": "511260.SH",
        "gold": "518880.SH",
        "cash": "CASH_CN",
    }
    assert rs["switch_count"] >= 4
    assert len(rs["switches"]) == min(rs["switch_count"], 40)
    assert len(rs["regime_breakdown"]) == 5
    assert sum(row["days"] for row in rs["regime_breakdown"]) == dyn_agg["trading_days"] - 1
    assert abs(sum(row["share_pct"] for row in rs["regime_breakdown"]) - 100.0) < 0.2
    sc = rs["static_comparison"]
    assert sc["cagr_pct"] is not None
    assert sc["excess_cagr_pct"] == round(dyn_agg["metrics"]["cagr_pct"] - sc["cagr_pct"], 2)
    assert sc["max_dd_improvement_pct"] == round(
        abs(sc["max_drawdown_pct"]) - abs(dyn_agg["metrics"]["max_drawdown_pct"]), 2
    )

    # 3. STRICT CAUSALITY check A: mutating market_regime_daily on the FINAL day must NOT alter results
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            "UPDATE market_regime_daily SET regime_label = 'bubble_overheat' WHERE trade_date = ?",
            (common_days[-1],),
        )
        conn.commit()
    dyn_agg_after_tail = client.post(
        "/api/research/pit-cockpit/etf-backtest",
        json={
            "mode": "regime_dynamic",
            "regime_profile": "aggressive",
            "lookback": "MAX",
            "rebalance_freq": "quarterly",
            "fee_bps": 5.0,
        },
    ).json()
    assert dyn_agg_after_tail["metrics"] == dyn_agg["metrics"]
    assert dyn_agg_after_tail["curve"] == dyn_agg["curve"]
    assert dyn_agg_after_tail["regime_summary"]["switches"] == rs["switches"]

    # 4. Balanced profile & custom regime_weights_override
    dyn_bal = client.post(
        "/api/research/pit-cockpit/etf-backtest",
        json={
            "mode": "regime_dynamic",
            "regime_profile": "balanced",
            "regime_weights_override": {
                "bull_main_wave": {"equity": 90.0, "bond": 4.0, "gold": 3.0, "cash": 3.0},
            },
            "lookback": "MAX",
            "rebalance_freq": "none",
            "fee_bps": 0.0,
        },
    ).json()
    assert dyn_bal["available"] is True
    assert dyn_bal["regime_summary"]["profile"] == "balanced"
    assert dyn_bal["regime_summary"]["matrix_used"]["bull_main_wave"]["equity"] == 90.0
    assert dyn_bal["regime_summary"]["matrix_used"]["bear_defensive"]["equity"] == 5.0

    # 5. Validation errors -> 422
    bad_payloads = [
        {"mode": "static"},  # missing holdings
        {"mode": "regime_dynamic", "regime_assets": {"equity": "510300.SH"}},  # missing buckets
        {
            "mode": "regime_dynamic",
            "regime_weights_override": {
                "unknown_regime": {"equity": 50.0, "bond": 50.0, "gold": 0.0, "cash": 0.0}
            },
        },
        {
            "mode": "regime_dynamic",
            "regime_weights_override": {
                "bull_main_wave": {"equity": 50.0, "bond": 10.0, "gold": 0.0, "cash": 0.0}
            },
        },
    ]
    for bad in bad_payloads:
        assert client.post("/api/research/pit-cockpit/etf-backtest", json=bad).status_code == 422

    # 6. Tier-1 adjustment_factors visibility in /etf-universe (518880.SH is adj_qfq with 0 warnings)
    univ = client.get("/api/research/pit-cockpit/etf-universe?limit=50").json()
    by_sym = {x["symbol"]: x for x in univ["items"]}
    assert by_sym["518880.SH"]["return_tier"] == "adj_qfq"
    assert by_sym["518880.SH"]["warnings"] == []


def test_etf_backtest_regime_dynamic_zero_lookahead_on_crash_day(tmp_path, monkeypatch):
    """Prove day t cannot see day t's regime flip (only day t-1), and protects starting day t+1."""
    lake = tmp_path / "causal_crash_lake"
    db_path = lake / "lake" / "research.sqlite3"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    days = ["2026-01-05", "2026-01-06", "2026-01-07", "2026-01-08", "2026-01-09"]
    # Equity crashes -50% on day 2 (2026-01-07) and another -50% on day 3 (2026-01-08)
    eq_px = [100.0, 100.0, 50.0, 25.0, 25.0]
    with sqlite3.connect(db_path) as conn:
        conn.executescript("""
            CREATE TABLE bars_daily_raw (symbol TEXT, trade_date TEXT, asset_type TEXT, close REAL, amount REAL);
            CREATE TABLE bond_daily_raw (symbol TEXT, trade_date TEXT, close REAL);
            CREATE TABLE market_regime_daily (trade_date TEXT PRIMARY KEY, regime_label TEXT);
            """)
        for dt, px in zip(days, eq_px, strict=True):
            conn.execute(
                "INSERT INTO bars_daily_raw VALUES ('510300.SH', ?, 'etf', ?, 1e9)", (dt, px)
            )
            conn.execute(
                "INSERT INTO bars_daily_raw VALUES ('511260.SH', ?, 'etf', 100.0, 1e9)", (dt,)
            )
            conn.execute(
                "INSERT INTO bars_daily_raw VALUES ('518880.SH', ?, 'etf', 100.0, 1e9)", (dt,)
            )
            conn.execute("INSERT INTO bond_daily_raw VALUES ('CN_BOND_1Y', ?, 0.0)", (dt,))
        # Pre-start day 2026-01-02 and days 0,1 are bull_main_wave (100% equity);
        # Regime flips to bear_defensive (0% equity) ON crash day 2026-01-07!
        conn.executemany(
            "INSERT INTO market_regime_daily VALUES (?, ?)",
            [
                ("2026-01-02", "bull_main_wave"),
                ("2026-01-05", "bull_main_wave"),
                ("2026-01-06", "bull_main_wave"),
                ("2026-01-07", "bear_defensive"),
                ("2026-01-08", "bear_defensive"),
                ("2026-01-09", "bear_defensive"),
            ],
        )
        conn.commit()

    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))
    client = TestClient(create_app())
    resp = client.post(
        "/api/research/pit-cockpit/etf-backtest",
        json={
            "mode": "regime_dynamic",
            "regime_weights_override": {
                "bull_main_wave": {"equity": 100.0, "bond": 0.0, "gold": 0.0, "cash": 0.0},
                "bear_defensive": {"equity": 0.0, "bond": 100.0, "gold": 0.0, "cash": 0.0},
            },
            "lookback": "MAX",
            "rebalance_freq": "none",
            "fee_bps": 0.0,
        },
    ).json()
    assert resp["available"] is True
    nav_by_date = {pt["date"]: pt["portfolio_nav"] for pt in resp["curve"]}
    # Day 2026-01-07 MUST still suffer the full -50% crash (NAV 1.0 -> 0.5) because regime flipped ON 2026-01-07
    assert nav_by_date["2026-01-06"] == 1.0
    assert nav_by_date["2026-01-07"] == 0.5
    # Day 2026-01-08 switches to bear_defensive (0% equity) BEFORE day 2026-01-08's -50% crash -> NAV stays 0.5!
    assert nav_by_date["2026-01-08"] == 0.5
    assert resp["regime_summary"]["switches"] == [
        {"date": "2026-01-08", "from_regime": "bull_main_wave", "to_regime": "bear_defensive"}
    ]


def test_strategy_alerts_scan_and_controlled_channel_push(tmp_path, monkeypatch):
    lake = tmp_path / "alerts_lake"
    db_path = _make_v2_lake(lake)
    # Add: (1) an OPEN entry breaching stop loss; (2) a recent 5-day regime shift
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO trade_decision_journal
            (entry_id, symbol, action, trade_date, framework_id, stop_loss_price, snapshot_7d_json, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                "tdj_open_breach",
                "300750.SZ",
                "buy",
                "2026-09-10",
                "fw_alpha_one",
                95.0,  # latest_close is 85.0 -> distance_to_stop_pct < 0 (critical!)
                json.dumps({"status": "OPEN", "fill_price": 100.0, "position_size_pct": 10.0}),
                "跌破止损位预警测试",
                "2026-09-10T09:30:00Z",
            ),
        )
        conn.executemany(
            """
            INSERT OR REPLACE INTO market_regime_daily
            (trade_date, regime_label, trend_score, fan_rotation_speed, bubble_temp_score,
             growth_vs_value_20d, large_vs_small_20d, sentiment_phase, details_json)
            VALUES (?, ?, 40.0, NULL, 30.0, 1.0, 0.0, 'ferment', '{}')
            """,
            [
                ("2026-12-18", "rebound_rotation"),
                ("2026-12-17", "rebound_rotation"),
            ],
        )
        conn.commit()

    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))
    app = FastAPI()
    app.include_router(routes_mod.router)

    def _fake_enrich(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        out = []
        for e in entries:
            item = dict(e)
            if item["symbol"] == "603986.SH":
                item["logic_alert"] = {"tone": "warning", "label": "景气度边际放缓"}
            elif item["symbol"] == "688981.SH":
                item["logic_alert"] = {"tone": "danger", "label": "法证红灯证伪"}
            out.append(item)
        return out

    dispatched: list[tuple[dict[str, Any], dict[str, Any]]] = []

    class _FakeChannelStore:
        def __init__(self, rows: list[dict[str, Any]]) -> None:
            self._rows = {r["id"]: r for r in rows}

        def list(self) -> dict[str, Any]:
            return {"items": list(self._rows.values())}

        def get(self, channel_id: str) -> dict[str, Any]:
            return dict(self._rows[channel_id])

    async def _fake_transport(channel: dict[str, Any], event: dict[str, Any]) -> None:
        dispatched.append((channel, event))

    channel_store = _FakeChannelStore(
        [
            {
                "id": "ch_feishu_1",
                "name": "飞书投研群",
                "kind": "feishu_app",
                "enabled": True,
                "configured": True,
                "secret": "SUPER_SECRET_NEVER_EXPOSE",
                "credential_ref": {"service": "ResearchWorkbench.Delivery", "account": "x"},
            },
            {
                "id": "ch_disabled",
                "name": "备用邮件",
                "kind": "smtp",
                "enabled": False,
                "configured": True,
            },
        ]
    )
    app.state.research = SimpleNamespace(
        logic=SimpleNamespace(enrich_cockpit_journal=_fake_enrich),
        delivery_channels=channel_store,
        automations=SimpleNamespace(
            channels=channel_store,
            dispatcher=SimpleNamespace(transport=_fake_transport),
        ),
    )
    client = TestClient(app)

    # 1. GET /alerts deterministic scan & zero secret leakage
    resp = client.get("/api/research/pit-cockpit/alerts")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["available"] is True
    assert "SUPER_SECRET_NEVER_EXPOSE" not in resp.text
    assert "credential_ref" not in resp.text
    assert body["channels"] == [
        {"id": "ch_feishu_1", "name": "飞书投研群", "kind": "feishu_app", "enabled": True},
        {"id": "ch_disabled", "name": "备用邮件", "kind": "smtp", "enabled": False},
    ]

    kinds = {a["kind"] for a in body["alerts"]}
    assert {
        "stop_loss_breach",
        "near_stop_loss",
        "holding_veto_triggered",
        "holding_logic_alert",
        "regime_shift_alert",
    }.issubset(kinds)
    assert body["counts"]["critical"] >= 3  # breach + veto + danger logic alert
    assert body["counts"]["warning"] >= 3  # near_stop + warning logic alert + regime_shift
    assert body["counts"]["total"] == len(body["alerts"])

    # 2. POST /alerts/push guards: 403 without header, 422 on extra field
    assert (
        client.post("/api/research/pit-cockpit/alerts/push", json={"dry_run": True}).status_code
        == 403
    )
    assert (
        client.post(
            "/api/research/pit-cockpit/alerts/push",
            headers={"X-Research-User-Action": "?1"},
            json={"dry_run": True, "extra_bad": 1},
        ).status_code
        == 422
    )

    # 3. dry_run=True preview (no outbound dispatch)
    dry = client.post(
        "/api/research/pit-cockpit/alerts/push",
        headers={"X-Research-User-Action": "?1"},
        json={"min_severity": "critical", "dry_run": True},
    ).json()
    assert dry["pushed"] is False
    assert dry["dry_run"] is True
    assert dry["alert_count"] == body["counts"]["critical"]
    assert dry["channel_id"] == "ch_feishu_1"
    assert "策略风控预警简报" in dry["markdown"]
    assert len(dispatched) == 0

    # 4. dry_run=False live push via DeliveryTransport
    live = client.post(
        "/api/research/pit-cockpit/alerts/push",
        headers={"X-Research-User-Action": "?1"},
        json={"channel_id": "ch_feishu_1", "min_severity": "warning", "dry_run": False},
    ).json()
    assert live["pushed"] is True
    assert live["dry_run"] is False
    assert live["channel_id"] == "ch_feishu_1"
    assert len(dispatched) == 1
    assert dispatched[0][1]["kind"] == "strategy_risk_alerts"

    # 5. Disabled or unconfigured channel honestly returns channel_not_configured (NEVER fakes success)
    disabled_push = client.post(
        "/api/research/pit-cockpit/alerts/push",
        headers={"X-Research-User-Action": "?1"},
        json={"channel_id": "ch_disabled", "min_severity": "warning", "dry_run": False},
    ).json()
    assert disabled_push["pushed"] is False
    assert disabled_push["reason"] == "channel_not_configured"

    # 6. Missing automation store degrades cleanly on GET /alerts and honestly refuses push
    bare_app = FastAPI()
    bare_app.include_router(routes_mod.router)
    bare_client = TestClient(bare_app)
    bare_alerts = bare_client.get("/api/research/pit-cockpit/alerts").json()
    assert bare_alerts["available"] is True
    assert bare_alerts["channels"] == []
    bare_push = bare_client.post(
        "/api/research/pit-cockpit/alerts/push",
        headers={"X-Research-User-Action": "?1"},
        json={"dry_run": False},
    ).json()
    assert bare_push["pushed"] is False
    assert bare_push["reason"] == "channel_not_configured"


def test_strategy_report_draft_handoff(tmp_path, monkeypatch):
    lake = tmp_path / "draft_lake"
    _make_v2_lake(lake)
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", str(lake))
    client = TestClient(create_app())

    # 1. Requires X-Research-User-Action: ?1 and forbids extra fields
    assert client.post("/api/research/pit-cockpit/handoff/report-draft", json={}).status_code == 403
    assert (
        client.post(
            "/api/research/pit-cockpit/handoff/report-draft",
            headers={"X-Research-User-Action": "?1"},
            json={"unexpected_key": True},
        ).status_code
        == 422
    )

    # 2. Full weekly allocation report draft with ETF dynamic backtest snapshot
    snapshot = {
        "mode": "regime_dynamic",
        "effective_start_date": "2022-01-04",
        "effective_end_date": "2026-12-21",
        "trading_days": 1200,
        "metrics": {
            "total_return_pct": 48.5,
            "cagr_pct": 8.4,
            "sharpe": 1.12,
            "max_drawdown_pct": -9.8,
            "calmar": 0.86,
        },
        "regime_summary": {
            "switch_count": 14,
            "static_comparison": {
                "label": "固定权重基准 (60/25/10/5)",
                "excess_cagr_pct": 2.35,
                "max_dd_improvement_pct": 6.4,
            },
            "regime_breakdown": [
                {
                    "regime": "bull_main_wave",
                    "label": "主升浪进攻",
                    "days": 320,
                    "share_pct": 26.7,
                    "cumulative_return_pct": 31.2,
                }
            ],
        },
        "holding_contributions": [
            {
                "symbol": "510300.SH",
                "name": "沪深300ETF",
                "weight_pct": 45.0,
                "total_return_pct": 22.0,
                "contribution_pct": 18.5,
            }
        ],
    }
    resp = client.post(
        "/api/research/pit-cockpit/handoff/report-draft",
        headers={"X-Research-User-Action": "?1"},
        json={
            "profile": "aggressive",
            "include_macro": True,
            "include_frameworks": True,
            "include_journal": True,
            "etf_backtest_snapshot": snapshot,
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["draft_id"].startswith("strdrf_")
    assert body["source"] == "strategy_workbench"
    assert body["as_of_date"] == "2026-12-21"
    assert [s["id"] for s in body["sections"]] == [
        "macro_soil",
        "frameworks_industries",
        "journal_risk",
        "etf_backtest",
    ]
    for sec in body["sections"]:
        assert sec["heading"]
        assert sec["markdown"]
    assert "PIT 土壤动态择时" in body["markdown"]
    assert "中债10Y收益率" in body["markdown"]
    assert "申万一级行业" in body["markdown"]
    assert "实盘敞口对比" in body["markdown"]

    # 3. Missing lake degrades gracefully into a valid draft structure
    monkeypatch.setenv("RWB_RESEARCH_LAKE_ROOT", "/dev/null/no-workdisk")
    miss = client.post(
        "/api/research/pit-cockpit/handoff/report-draft",
        headers={"X-Research-User-Action": "?1"},
        json={
            "title": "离线快照测试周报",
            "profile": "balanced",
            "include_macro": True,
            "include_frameworks": False,
            "include_journal": False,
        },
    )
    assert miss.status_code == 201, miss.text
    miss_body = miss.json()
    assert miss_body["source"] == "strategy_workbench"
    assert miss_body["title"] == "离线快照测试周报"
    assert [s["id"] for s in miss_body["sections"]] == ["macro_soil"]


# ---------------------------------------------------------------------------
# R29.5 C: Formal strategy experiments, PIT irreproducibility, revision rerun,
# and Harness R29.8 server-side principal/workspace/version verification
# ---------------------------------------------------------------------------


def _make_r29_5_app(
    tmp_path: Path,
    *,
    principal_holder: dict[str, Any],
    clock: Any = None,
) -> tuple[TestClient, Any]:
    from app.research_web.strategy_experiments import (
        StrategyExperimentStore,
    )
    from app.research_web.strategy_experiments import router as experiments_router

    store = StrategyExperimentStore(
        tmp_path / "strategy-experiments",
        clock=clock or (lambda: 1797900000.0),
    )
    app = FastAPI()
    app.state.strategy_experiments_store = store

    @app.middleware("http")
    async def inject_gateway_principal(request, call_next):
        if "strategy_principal" in principal_holder:
            request.state.strategy_principal = principal_holder["strategy_principal"]
        if "user" in principal_holder:
            request.state.user = principal_holder["user"]
        if "workspace_id" in principal_holder:
            request.state.workspace_id = principal_holder["workspace_id"]
        return await call_next(request)

    app.include_router(experiments_router)
    return TestClient(app), store


def _base_r29_5_payload(
    sample: dict[str, Any], *, known_as_of: str = "2026-12-23T08:00:00Z"
) -> dict[str, Any]:
    return {
        "title": "周三沪深300动量与回撤实验",
        "claims": [
            {
                "claim_id": "claim_macro_liquidity",
                "claim_version": "v3",
                "content_sha256": "a" * 64,
                "target_kind": "theme",
                "target_id": "liquidity-cycle",
                "stance": "bullish",
                "status": "supported",
                "review_state": "clean",
                "known_at": "2026-12-22T09:00:00Z",
            }
        ],
        "rule_mappings": [
            {
                "rule_id": "rule_entry_trend",
                "rule_version": "r1.2",
                "claim_id": "claim_macro_liquidity",
                "mapping_type": "entry",
                "expression": "liquidity_regime == 'easing' and drawdown >= -0.25",
                "parameters": {"max_drawdown_guard": -0.25},
            }
        ],
        "sample": sample,
        "metrics": [
            {
                "metric_id": "risk.max_drawdown",
                "metric_version": "1.0.0",
                "unit": "signed_ratio",
            },
            {
                "metric_id": "return.period",
                "metric_version": "1.0.0",
                "unit": "decimal_return",
                "implementation_sha256": "b" * 64,
            },
        ],
        "parameters": {
            "horizon_days": 20,
            "cost_bps": 10,
            "rebalance_freq": "weekly",
        },
        "known_as_of": known_as_of,
        "intervals": [
            {
                "interval_id": "int_2025_q4_510300",
                "symbol": "510300.SH",
                "start_date": "2025-10-01",
                "end_date": "2025-12-31",
                "observations": [
                    {
                        "observation_id": "obs_nav_1",
                        "revision": "rev-1",
                        "metric_id": "risk.max_drawdown",
                        "metric_version": "1.0.0",
                        "unit": "signed_ratio",
                        "value": "100",
                        "observed_at": "2025-10-10T07:00:00Z",
                        "published_at": "2025-10-10T08:00:00Z",
                        "known_at": "2025-10-10T08:30:00Z",
                    },
                    {
                        "observation_id": "obs_nav_2",
                        "revision": "rev-1",
                        "metric_id": "risk.max_drawdown",
                        "metric_version": "1.0.0",
                        "unit": "signed_ratio",
                        "value": "80",
                        "observed_at": "2025-11-10T07:00:00Z",
                        "published_at": "2025-11-10T08:00:00Z",
                        "known_at": "2025-11-10T08:30:00Z",
                    },
                    {
                        "observation_id": "obs_nav_3",
                        "revision": "rev-1",
                        "metric_id": "risk.max_drawdown",
                        "metric_version": "1.0.0",
                        "unit": "signed_ratio",
                        "value": "90",
                        "observed_at": "2025-12-10T07:00:00Z",
                        "published_at": "2025-12-10T08:00:00Z",
                        "known_at": "2025-12-10T08:30:00Z",
                    },
                    # Future restatement after cutoff MUST be excluded and never alter Wed run
                    {
                        "observation_id": "obs_nav_2_future_restatement",
                        "revision": "rev-2-late",
                        "metric_id": "risk.max_drawdown",
                        "metric_version": "1.0.0",
                        "unit": "signed_ratio",
                        "value": "50",
                        "observed_at": "2025-11-10T07:00:00Z",
                        "published_at": "2026-12-24T01:00:00Z",
                        "known_at": "2026-12-24T01:30:00Z",
                    },
                ],
            },
            {
                # Missing contemporaneous history: only a post-cutoff current revision exists -> MUST be irreproducible
                "interval_id": "int_2024_q1_510500",
                "symbol": "510500.SH",
                "start_date": "2024-01-01",
                "end_date": "2024-03-31",
                "observations": [
                    {
                        "observation_id": "obs_ret_current_only",
                        "revision": "rev-current-2026",
                        "metric_id": "return.period",
                        "metric_version": "1.0.0",
                        "unit": "decimal_return",
                        "value": 0.12,
                        "observed_at": "2024-03-29T07:00:00Z",
                        "published_at": "2026-12-24T09:00:00Z",
                        "known_at": "2026-12-24T09:05:00Z",
                    }
                ],
            },
        ],
    }


def test_r29_5_c_draft_vs_formal_lock_pit_irreproducible_revision_and_compare(tmp_path: Path):
    from app.research_web.shared_watchlists import SharedWatchlistsStore
    from app.research_web.strategy_experiments import (
        AuthorizedPrincipal,
        freeze_watchlist_sample,
    )

    # 1. Market watchlist pool exists and can evolve live
    wl_store = SharedWatchlistsStore(tmp_path / "shared", clock=lambda: 1797900000.0)
    pool = wl_store.create_watchlist(
        name="宽基核心池",
        symbols=[
            {"symbol": "510300.SH", "name": "沪深300ETF"},
            {"symbol": "510500.SH", "name": "中证500ETF"},
        ],
    )
    frozen_wed = freeze_watchlist_sample(
        pool, pool_version="wl-v1", frozen_at="2026-12-23T07:00:00Z"
    )

    principal_alice = AuthorizedPrincipal(subject="user_alice", workspace_id="ws_alpha")
    holder: dict[str, Any] = {"strategy_principal": principal_alice}
    now_clock = {"t": 1797900000.0}
    client, _store = _make_r29_5_app(
        tmp_path, principal_holder=holder, clock=lambda: now_clock["t"]
    )
    act_headers = {"X-Research-User-Action": "?1"}

    # 2. Mutable draft follows live upstream objects
    draft_resp = client.post(
        "/api/research/strategy-experiments/drafts",
        headers=act_headers,
        json={
            "title": "宽基轮动草稿",
            "watchlist_pool_id": pool["id"],
            "parameters": {"horizon_days": 20},
        },
    )
    assert draft_resp.status_code == 201, draft_resp.text
    draft = draft_resp.json()

    # 3. Wednesday formal experiment locks all 6 inputs
    wed_payload = _base_r29_5_payload(frozen_wed.model_dump())
    wed_payload["draft_id"] = draft["draft_id"]
    wed_resp = client.post(
        "/api/research/strategy-experiments/runs",
        headers={**act_headers, "Idempotency-Key": "wed-run-001"},
        json=wed_payload,
    )
    assert wed_resp.status_code == 201, wed_resp.text
    wed_run = wed_resp.json()
    assert wed_run["run_sequence"] == 1
    assert wed_run["frozen_version"] == f"v1:{wed_run['input_manifest_sha256']}"
    assert wed_run["research_only"] is True
    assert wed_run["trading_authorized"] is False
    assert wed_run["formal_backtest_certified"] is False
    assert wed_run["reproducibility_status"] == "partially_reproducible"
    assert wed_run["result"]["backfilled_with_current_data"] is False

    intervals_by_id = {it["interval_id"]: it for it in wed_run["result"]["interval_results"]}
    # Interval 1: 100 -> 80 -> 90 using strictly <= cutoff observations -> max drawdown -0.2 (future 50 excluded!)
    int1 = intervals_by_id["int_2025_q4_510300"]
    assert int1["status"] == "reproducible"
    assert int1["excluded_future_observation_ids"] == ["obs_nav_2_future_restatement"]
    dd = int1["computed_metrics"]["risk.max_drawdown"]
    assert dd["metric_version"] == "1.0.0"
    assert dd["unit"] == "signed_ratio"
    assert abs(dd["signed_ratio"] - (-0.2)) < 1e-12
    assert dd["peak_index"] == 0
    assert dd["trough_index"] == 1
    assert len(dd["implementation_sha256"]) == 64

    # Interval 2: only post-cutoff observation -> explicitly irreproducible, NEVER backfilled
    int2 = intervals_by_id["int_2024_q1_510500"]
    assert int2["status"] == "irreproducible"
    assert int2["backfilled_with_current_data"] is False
    assert int2["computed_metrics"] == {}
    assert "missing_historical_evidence" in int2["irreproducible_reasons"]
    assert "future_evidence_excluded" in int2["irreproducible_reasons"]

    # Idempotency retry returns exact same run; conflicting payload returns 409
    retry_resp = client.post(
        "/api/research/strategy-experiments/runs",
        headers={**act_headers, "Idempotency-Key": "wed-run-001"},
        json=wed_payload,
    )
    assert retry_resp.status_code == 201
    assert retry_resp.json()["run_id"] == wed_run["run_id"]

    conflict_payload = {**wed_payload, "title": "篡改载荷重试"}
    conflict_resp = client.post(
        "/api/research/strategy-experiments/runs",
        headers={**act_headers, "Idempotency-Key": "wed-run-001"},
        json=conflict_payload,
    )
    assert conflict_resp.status_code == 409
    assert conflict_resp.json()["error"]["code"] == "idempotency_key_conflict"

    # 4. Upstream live Market watchlist & draft mutate later; Wednesday formal run stays immutable!
    updated_pool = wl_store.update_watchlist(
        pool["id"],
        symbols=[
            {"symbol": "510300.SH", "name": "沪深300ETF"},
            {"symbol": "510500.SH", "name": "中证500ETF"},
            {"symbol": "159915.SZ", "name": "创业板ETF"},
        ],
    )
    patch_draft = client.patch(
        f"/api/research/strategy-experiments/drafts/{draft['draft_id']}",
        headers=act_headers,
        json={"parameters": {"horizon_days": 60}},
    )
    assert patch_draft.status_code == 200
    assert patch_draft.json()["revision"] == 2

    wed_after = client.get(f"/api/research/strategy-experiments/runs/{wed_run['run_id']}").json()
    assert wed_after["locked_inputs"]["sample"]["pool_version"] == "wl-v1"
    assert [m["symbol"] for m in wed_after["locked_inputs"]["sample"]["members"]] == [
        "510300.SH",
        "510500.SH",
    ]
    assert wed_after["locked_inputs"]["parameters"]["horizon_days"] == 20

    # Deterministic replay succeeds even when wall clock advances
    now_clock["t"] = 1797999999.0
    replay_resp = client.post(
        f"/api/research/strategy-experiments/runs/{wed_run['run_id']}/replay",
        headers=act_headers,
    )
    assert replay_resp.status_code == 200
    replay_body = replay_resp.json()
    assert replay_body["verified"] is True
    assert replay_body["input_manifest_sha256"] == wed_run["input_manifest_sha256"]
    assert replay_body["result_sha256"] == wed_run["result_sha256"]

    # 5. Thursday revision creates a brand-new linked run (NEVER overwrites Wednesday run)
    frozen_thu = freeze_watchlist_sample(
        updated_pool, pool_version="wl-v2", frozen_at="2026-12-24T08:00:00Z"
    )
    thu_resp = client.post(
        f"/api/research/strategy-experiments/runs/{wed_run['run_id']}/revise",
        headers=act_headers,
        json={
            "revision_note": "周四更新流动性主张至 v4、纳入创业板样本并推进 cutoff 至周四午间",
            "title": "周四修订版沪深300动量与回撤实验",
            "claims": [
                {
                    "claim_id": "claim_macro_liquidity",
                    "claim_version": "v4",
                    "content_sha256": "c" * 64,
                    "target_kind": "theme",
                    "target_id": "liquidity-cycle",
                    "stance": "neutral",
                    "status": "supported",
                    "review_state": "needs_review",
                    "known_at": "2026-12-24T07:30:00Z",
                }
            ],
            "sample": frozen_thu.model_dump(),
            "parameters": {"horizon_days": 60, "cost_bps": 10, "rebalance_freq": "weekly"},
            "known_as_of": "2026-12-24T10:00:00Z",
        },
    )
    assert thu_resp.status_code == 201, thu_resp.text
    thu_run = thu_resp.json()
    assert thu_run["run_id"] != wed_run["run_id"]
    assert thu_run["parent_run_id"] == wed_run["run_id"]
    assert thu_run["root_run_id"] == wed_run["run_id"]
    assert thu_run["run_sequence"] == 2
    assert thu_run["reproducibility_status"] == "reproducible"
    # At Thu 10:00Z cutoff, both restatement (50 -> -0.5 dd) and 2024 Q1 late observation are now known
    thu_intervals = {it["interval_id"]: it for it in thu_run["result"]["interval_results"]}
    assert (
        abs(
            thu_intervals["int_2025_q4_510300"]["computed_metrics"]["risk.max_drawdown"][
                "signed_ratio"
            ]
            - (-0.5)
        )
        < 1e-12
    )
    assert thu_intervals["int_2024_q1_510500"]["status"] == "reproducible"

    # Wednesday run is STILL untouched and reproducible at its original -0.2 drawdown
    wed_still = client.get(f"/api/research/strategy-experiments/runs/{wed_run['run_id']}").json()
    assert wed_still["input_manifest_sha256"] == wed_run["input_manifest_sha256"]
    assert wed_still["result_sha256"] == wed_run["result_sha256"]

    # 6. Side-by-side comparison surfaces all 6 input diffs and refuses fake delta on irreproducible interval
    cmp_resp = client.get(
        "/api/research/strategy-experiments/compare",
        params={"base_run_id": wed_run["run_id"], "target_run_id": thu_run["run_id"]},
    )
    assert cmp_resp.status_code == 200, cmp_resp.text
    cmp_body = cmp_resp.json()
    assert cmp_body["same_lineage"] is True
    assert cmp_body["input_diffs"]["claims"]["changed"][0]["base_version"] == "v3"
    assert cmp_body["input_diffs"]["claims"]["changed"][0]["target_version"] == "v4"
    assert cmp_body["input_diffs"]["claims"]["changed"][0]["target_review_state"] == "needs_review"
    assert cmp_body["input_diffs"]["sample"]["added_symbols"] == ["159915.SZ"]
    assert cmp_body["input_diffs"]["parameters"]["changed"]["horizon_days"] == {
        "base": 20,
        "target": 60,
    }
    assert cmp_body["input_diffs"]["known_as_of"]["changed"] is True
    assert cmp_body["reproducibility_diff"] == {
        "base_status": "partially_reproducible",
        "target_status": "reproducible",
        "changed": True,
    }
    cmp_ints = {it["interval_id"]: it for it in cmp_body["interval_comparisons"]}
    assert cmp_ints["int_2025_q4_510300"]["comparable"] is True
    assert (
        abs(cmp_ints["int_2025_q4_510300"]["metric_deltas"]["risk.max_drawdown"]["delta"] - (-0.3))
        < 1e-12
    )
    assert cmp_ints["int_2024_q1_510500"]["comparable"] is False
    assert cmp_ints["int_2024_q1_510500"]["reason"] == "irreproducible_in_base_or_target"


def test_r29_5_c_pit_guards_tamper_detection_and_harness_access_verification(tmp_path: Path):
    from app.research_web.strategy_experiments import (
        AuthorizedPrincipal,
        StrategyExperimentError,
        verify_experiment_access,
    )

    principal_alice_a = AuthorizedPrincipal(subject="user_alice", workspace_id="ws_alpha")
    principal_alice_b = AuthorizedPrincipal(subject="user_alice", workspace_id="ws_beta")
    principal_bob_a = AuthorizedPrincipal(subject="user_bob", workspace_id="ws_alpha")
    holder: dict[str, Any] = {}
    client, store = _make_r29_5_app(tmp_path, principal_holder=holder)
    act_headers = {"X-Research-User-Action": "?1"}

    sample = {
        "source_pool_id": "twl_core",
        "pool_name": "核心池",
        "pool_version": "wl-v1",
        "frozen_at": "2026-12-23T07:00:00Z",
        "members": [
            {"symbol": "510300.SH", "name": "沪深300ETF", "note": ""},
            {"symbol": "510500.SH", "name": "中证500ETF", "note": ""},
        ],
    }

    # 1. Fail-closed when gateway did not inject principal, even if client spoofs headers/body
    spoof_resp = client.get(
        "/api/research/strategy-experiments/runs/exp_fake/verify",
        params={"frozen_version": f"v1:{'0' * 64}"},
        headers={
            "X-RWB-Page-User": "user_alice",
            "X-RWB-Tenant-User": "user_alice",
            "X-Workspace-Id": "ws_alpha",
        },
    )
    assert spoof_resp.status_code == 403
    assert spoof_resp.json()["error"]["code"] == "principal_unauthenticated"

    # Inject Alice @ ws_alpha via server middleware
    holder["strategy_principal"] = principal_alice_a

    # Missing explicit X-Research-User-Action on write returns 403
    no_action = client.post(
        "/api/research/strategy-experiments/runs",
        json=_base_r29_5_payload(sample),
    )
    assert no_action.status_code == 403
    assert no_action.json()["error"]["code"] == "explicit_user_action_required"

    # Naive timestamp (no timezone) rejected with 422
    naive_payload = _base_r29_5_payload(sample, known_as_of="2026-12-23T08:00:00")
    assert (
        client.post(
            "/api/research/strategy-experiments/runs", headers=act_headers, json=naive_payload
        ).status_code
        == 422
    )

    # Extra client-supplied owner_subject in payload rejected (extra="forbid")
    extra_owner = {**_base_r29_5_payload(sample), "owner_subject": "user_bob"}
    assert (
        client.post(
            "/api/research/strategy-experiments/runs", headers=act_headers, json=extra_owner
        ).status_code
        == 422
    )

    # Claim known AFTER cutoff -> entire experiment marked irreproducible (no metrics fabricated)
    after_cutoff_payload = _base_r29_5_payload(sample, known_as_of="2026-12-21T00:00:00Z")
    irrep_resp = client.post(
        "/api/research/strategy-experiments/runs", headers=act_headers, json=after_cutoff_payload
    )
    assert irrep_resp.status_code == 201, irrep_resp.text
    irrep_run = irrep_resp.json()
    assert irrep_run["reproducibility_status"] == "irreproducible"
    assert "claim_known_after_cutoff" in irrep_run["result"]["irreproducible_reasons"]
    assert "sample_frozen_after_cutoff" in irrep_run["result"]["irreproducible_reasons"]
    assert irrep_run["result"]["summary_metrics"] == {}

    # Create partially reproducible run for Alice @ ws_alpha
    run_resp = client.post(
        "/api/research/strategy-experiments/runs",
        headers=act_headers,
        json=_base_r29_5_payload(sample),
    )
    assert run_resp.status_code == 201, run_resp.text
    run = run_resp.json()
    run_id = run["run_id"]
    ver = run["frozen_version"]

    # 2. Harness R29.8 public server-side verification: positive case
    ok_verdict = verify_experiment_access(
        store,
        principal=principal_alice_a,
        experiment_id=run_id,
        frozen_version=ver,
    )
    assert ok_verdict.visible is True
    assert ok_verdict.valid is True
    assert ok_verdict.integrity_ok is True
    assert ok_verdict.reason == "ok"
    assert ok_verdict.reproducibility_status == "partially_reproducible"
    assert ok_verdict.research_only is True
    assert ok_verdict.trading_authorized is False

    # Strict `require_fully_reproducible=True` rejects partially reproducible run
    strict_verdict = verify_experiment_access(
        store,
        principal=principal_alice_a,
        experiment_id=run_id,
        frozen_version=ver,
        require_fully_reproducible=True,
    )
    assert strict_verdict.visible is True
    assert strict_verdict.valid is False
    assert strict_verdict.integrity_ok is True
    assert strict_verdict.reason == "experiment_partially_reproducible"

    # Fully irreproducible run is visible but NOT valid for formal reuse
    irrep_verdict = verify_experiment_access(
        store,
        principal=principal_alice_a,
        experiment_id=irrep_run["run_id"],
        frozen_version=irrep_run["frozen_version"],
    )
    assert irrep_verdict.visible is True
    assert irrep_verdict.valid is False
    assert irrep_verdict.integrity_ok is True
    assert irrep_verdict.reason == "experiment_irreproducible"

    # Wrong frozen_version fails cleanly
    wrong_ver = f"v1:{'f' * 64}"
    mismatch = verify_experiment_access(
        store,
        principal=principal_alice_a,
        experiment_id=run_id,
        frozen_version=wrong_ver,
    )
    assert mismatch.visible is True
    assert mismatch.valid is False
    assert mismatch.reason == "frozen_version_mismatch"

    # Cross-subject, cross-workspace, and missing run MUST return identical fail-closed verdict (no existence oracle)
    cross_subject = verify_experiment_access(
        store, principal=principal_bob_a, experiment_id=run_id, frozen_version=ver
    )
    cross_workspace = verify_experiment_access(
        store, principal=principal_alice_b, experiment_id=run_id, frozen_version=ver
    )
    missing = verify_experiment_access(
        store, principal=principal_alice_a, experiment_id="exp_nonexistent", frozen_version=ver
    )
    for v in (cross_subject, cross_workspace, missing):
        assert v.visible is False
        assert v.valid is False
        assert v.integrity_ok is False
        assert v.reason == "experiment_not_visible"
        assert v.input_manifest_sha256 is None
        assert v.owner_subject is None
        assert v.workspace_id is None

    # HTTP endpoint honors ONLY server-injected principal even when client spoofs Alice headers while gateway injects Bob
    holder["strategy_principal"] = principal_bob_a
    http_spoof = client.get(
        f"/api/research/strategy-experiments/runs/{run_id}/verify",
        params={"frozen_version": ver},
        headers={"X-RWB-Page-User": "user_alice", "X-Workspace-Id": "ws_alpha"},
    )
    assert http_spoof.status_code == 200
    assert http_spoof.json()["visible"] is False
    assert http_spoof.json()["valid"] is False
    assert http_spoof.json()["reason"] == "experiment_not_visible"

    # Passing raw dict instead of AuthorizedPrincipal raises fail-closed 403
    try:
        verify_experiment_access(
            store,
            principal={"subject": "user_alice", "workspace_id": "ws_alpha"},  # type: ignore[arg-type]
            experiment_id=run_id,
            frozen_version=ver,
        )
        raise AssertionError("expected StrategyExperimentError")
    except StrategyExperimentError as exc:
        assert exc.code == "principal_invalid"
        assert exc.status == 403

    # 3. Revoked run is visible to owner but invalid
    store.set_run_status(principal_alice_a, run_id, "revoked")
    revoked_verdict = verify_experiment_access(
        store, principal=principal_alice_a, experiment_id=run_id, frozen_version=ver
    )
    assert revoked_verdict.visible is True
    assert revoked_verdict.valid is False
    assert revoked_verdict.reason == "experiment_inactive"
    store.set_run_status(principal_alice_a, run_id, "active")

    # 4. On-disk tamper is detected by both replay and verify_experiment_access
    raw_disk = json.loads(store.path.read_text(encoding="utf-8"))
    raw_disk["runs"][run_id]["locked_inputs"]["parameters"]["horizon_days"] = 999
    store.path.write_text(json.dumps(raw_disk), encoding="utf-8")

    holder["strategy_principal"] = principal_alice_a
    tampered_replay = client.post(
        f"/api/research/strategy-experiments/runs/{run_id}/replay",
        headers=act_headers,
    )
    assert tampered_replay.status_code == 409
    assert tampered_replay.json()["error"]["code"] == "experiment_replay_mismatch"

    tampered_verdict = verify_experiment_access(
        store, principal=principal_alice_a, experiment_id=run_id, frozen_version=ver
    )
    assert tampered_verdict.visible is True
    assert tampered_verdict.valid is False
    assert tampered_verdict.integrity_ok is False
    assert tampered_verdict.reason == "experiment_integrity_invalid"


def test_r29_5_c_tenant_backend_binding_revocation_and_formula_drift(
    tmp_path: Path, monkeypatch: Any
):
    import os

    from app.research_web import strategy_experiments as exp_mod

    # 1. Non-tenant mode MUST NOT trust `request.state.user` (does not cross gateway/backend processes)
    holder: dict[str, Any] = {
        "user": SimpleNamespace(id="gw_user_1"),
        "workspace_id": "research",
    }
    client, store = _make_r29_5_app(tmp_path, principal_holder=holder)
    act_headers = {"X-Research-User-Action": "?1"}
    sample = {
        "source_pool_id": "twl_core",
        "pool_name": "核心池",
        "pool_version": "wl-v1",
        "frozen_at": "2026-12-23T07:00:00Z",
        "members": [
            {"symbol": "510300.SH", "name": "沪深300ETF", "note": ""},
            {"symbol": "510500.SH", "name": "中证500ETF", "note": ""},
        ],
    }

    unauth_resp = client.post(
        "/api/research/strategy-experiments/runs",
        headers=act_headers,
        json=_base_r29_5_payload(sample),
    )
    assert unauth_resp.status_code == 403
    assert unauth_resp.json()["error"]["code"] == "principal_unauthenticated"

    # 2. Real tenant backend mode (`RWB_TENANT_MODE=1` + 0600 `gateway.key` + `RWB_TENANT_USER` + generation)
    key_file = tmp_path / "gateway.key"
    tenant_key = "k" * 48
    key_file.write_text(tenant_key, encoding="utf-8")
    os.chmod(key_file, 0o600)
    gen_v1 = "a" * 32

    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_GATEWAY_KEY_FILE", str(key_file))
    monkeypatch.setenv("RWB_TENANT_USER", "tenant_alice")
    monkeypatch.setenv("RWB_TENANT_GENERATION", gen_v1)
    monkeypatch.delenv("RWB_TENANT_WORKSPACE", raising=False)
    holder.clear()

    # Missing or wrong gateway key fails closed even when client spoofs headers
    bad_key_resp = client.post(
        "/api/research/strategy-experiments/runs",
        headers={
            **act_headers,
            "X-RWB-Tenant-Gateway-Key": "wrong" * 10,
            "X-RWB-Tenant-User": "tenant_alice",
            "X-RWB-Page-User": "tenant_alice",
        },
        json=_base_r29_5_payload(sample),
    )
    assert bad_key_resp.status_code == 403
    assert bad_key_resp.json()["error"]["code"] == "tenant_backend_auth_denied"

    # Valid gateway key authenticates strictly as `RWB_TENANT_USER` + default workspace `"research"`
    gw_headers = {**act_headers, "X-RWB-Tenant-Gateway-Key": tenant_key}
    resp = client.post(
        "/api/research/strategy-experiments/runs",
        headers={
            **gw_headers,
            # Client spoofing another user / workspace / sponsor delegation is completely ignored
            "X-RWB-Tenant-User": "tenant_bob",
            "X-Workspace-Id": "ws_hijack",
            "X-Delegated-By": "admin_sponsor",
        },
        json=_base_r29_5_payload(sample),
    )
    assert resp.status_code == 201, resp.text
    run = resp.json()
    assert run["owner_subject"] == "tenant_alice"
    assert run["workspace_id"] == "research"

    # HTTP verify endpoint succeeds with valid gateway key
    ok_http = client.get(
        f"/api/research/strategy-experiments/runs/{run['run_id']}/verify",
        params={"frozen_version": run["frozen_version"]},
        headers={"X-RWB-Tenant-Gateway-Key": tenant_key},
    )
    assert ok_http.status_code == 200
    assert ok_http.json()["visible"] is True
    assert ok_http.json()["valid"] is True

    # In-process Harness caller resolves bound tenant principal via `resolve_service_principal`
    bound_principal = exp_mod.resolve_service_principal(gateway_key=tenant_key)
    assert bound_principal.subject == "tenant_alice"
    assert bound_principal.workspace_id == "research"
    assert bound_principal.generation == gen_v1

    # Sponsor / subject override delegation is strictly forbidden in tenant mode
    for bad_kwargs, expected_code in (
        ({"gateway_key": tenant_key, "local_subject": "tenant_bob"}, "tenant_principal_mismatch"),
        ({"gateway_key": tenant_key, "workspace_id": "ws_other"}, "tenant_workspace_mismatch"),
        ({"gateway_key": "x" * 48}, "tenant_backend_auth_denied"),
    ):
        try:
            exp_mod.resolve_service_principal(**bad_kwargs)
            raise AssertionError(f"expected {expected_code}")
        except exp_mod.StrategyExperimentError as exc:
            assert exc.code == expected_code
            assert exc.status == 403

    # Mismatched subject / workspace / stale generation on `verify_experiment_access` fail closed (403)
    for bad_principal, expected_code in (
        (
            exp_mod.AuthorizedPrincipal(
                subject="tenant_bob", workspace_id="research", generation=gen_v1
            ),
            "tenant_principal_mismatch",
        ),
        (
            exp_mod.AuthorizedPrincipal(
                subject="tenant_alice", workspace_id="ws_other", generation=gen_v1
            ),
            "tenant_workspace_mismatch",
        ),
        (
            exp_mod.AuthorizedPrincipal(
                subject="tenant_alice", workspace_id="research", generation="b" * 32
            ),
            "tenant_generation_mismatch",
        ),
    ):
        try:
            exp_mod.verify_experiment_access(
                store,
                principal=bad_principal,
                experiment_id=run["run_id"],
                frozen_version=run["frozen_version"],
            )
            raise AssertionError(f"expected {expected_code}")
        except exp_mod.StrategyExperimentError as exc:
            assert exc.code == expected_code
            assert exc.status == 403

    # Mid-flight revocation via `revocation_check` (2nd check after replay) fails closed (403)
    calls = {"n": 0}

    def revoke_on_second_check(_p: Any) -> bool:
        calls["n"] += 1
        return calls["n"] == 1

    try:
        exp_mod.verify_experiment_access(
            store,
            principal=bound_principal,
            experiment_id=run["run_id"],
            frozen_version=run["frozen_version"],
            revocation_check=revoke_on_second_check,
        )
        raise AssertionError("expected principal_revoked")
    except exp_mod.StrategyExperimentError as exc:
        assert exc.code == "principal_revoked"
        assert exc.status == 403
    assert calls["n"] == 2

    # Missing RWB_TENANT_USER fails closed
    monkeypatch.setenv("RWB_TENANT_USER", "")
    missing_user_resp = client.get(
        f"/api/research/strategy-experiments/runs/{run['run_id']}/verify",
        params={"frozen_version": run["frozen_version"]},
        headers={"X-RWB-Tenant-Gateway-Key": tenant_key},
    )
    assert missing_user_resp.status_code == 403
    assert missing_user_resp.json()["error"]["code"] == "tenant_subject_missing"

    # Cross-tenant store binding mismatch (e.g. another tenant process pointing at Alice's store) fails closed
    monkeypatch.setenv("RWB_TENANT_USER", "tenant_bob")
    bob_principal = exp_mod.resolve_service_principal(gateway_key=tenant_key)
    try:
        exp_mod.verify_experiment_access(
            store,
            principal=bob_principal,
            experiment_id=run["run_id"],
            frozen_version=run["frozen_version"],
        )
        raise AssertionError("expected tenant_store_mismatch")
    except exp_mod.StrategyExperimentError as exc:
        assert exc.code == "tenant_store_mismatch"
        assert exc.status == 403

    # Restore Alice tenant user, then simulate gateway key file removal (revocation) -> 403
    monkeypatch.setenv("RWB_TENANT_USER", "tenant_alice")
    key_file.unlink()
    revoked_key_resp = client.get(
        f"/api/research/strategy-experiments/runs/{run['run_id']}/verify",
        params={"frozen_version": run["frozen_version"]},
        headers={"X-RWB-Tenant-Gateway-Key": tenant_key},
    )
    assert revoked_key_resp.status_code == 403
    assert revoked_key_resp.json()["error"]["code"] == "tenant_binding_revoked"

    # Restore key file and test built-in MaxDrawdown implementation drift -> replay & verify fail-closed
    key_file.write_text(tenant_key, encoding="utf-8")
    os.chmod(key_file, 0o600)
    monkeypatch.setattr(exp_mod, "_max_drawdown_implementation_sha256", lambda: "9" * 64)
    drifted_replay = client.post(
        f"/api/research/strategy-experiments/runs/{run['run_id']}/replay",
        headers=gw_headers,
    )
    assert drifted_replay.status_code == 409
    assert drifted_replay.json()["error"]["code"] == "experiment_replay_mismatch"

    drifted_verify = exp_mod.verify_experiment_access(
        store,
        principal=bound_principal,
        experiment_id=run["run_id"],
        frozen_version=run["frozen_version"],
    )
    assert drifted_verify.visible is True
    assert drifted_verify.valid is False
    assert drifted_verify.integrity_ok is False
    assert drifted_verify.reason == "experiment_integrity_invalid"


def test_r29_5_c_review_regressions_pit_ordering_rollback_compare_and_storage_safety(
    tmp_path: Path,
):
    from app.research_web import strategy_experiments as exp_mod

    principal = exp_mod.AuthorizedPrincipal(
        subject="user_reg", workspace_id="research", granted_by="service_local"
    )
    holder: dict[str, Any] = {"strategy_principal": principal}
    client, store = _make_r29_5_app(tmp_path, principal_holder=holder)
    act_headers = {"X-Research-User-Action": "?1"}

    sample = {
        "source_pool_id": "twl_reg",
        "pool_name": "回归样本",
        "pool_version": "wl-v1",
        "frozen_at": "2026-12-23T07:00:00Z",
        "members": [{"symbol": "510300.SH", "name": "沪深300ETF", "note": ""}],
    }

    # 1. Microsecond vs whole-second ordering & same-instant revision deduplication (P1 #1 & #4a)
    micro_payload = {
        "title": "微秒时序与修订去重回归",
        "claims": [
            {
                "claim_id": "c1",
                "claim_version": "v1",
                "content_sha256": "a" * 64,
                "target_kind": "entity",
                "target_id": "510300.SH",
                "stance": "bullish",
                "status": "supported",
                "review_state": "clean",
                "known_at": "2026-12-22T00:00:00Z",
            }
        ],
        "rule_mappings": [
            {
                "rule_id": "r1",
                "rule_version": "v1",
                "claim_id": "c1",
                "mapping_type": "entry",
                "expression": "score > 0",
            }
        ],
        "sample": sample,
        "metrics": [
            {
                "metric_id": "risk.max_drawdown",
                "metric_version": "1.0.0",
                "unit": "signed_ratio",
            },
            {
                "metric_id": "alpha.score",
                "metric_version": "1.0.0",
                "unit": "points",
                "implementation_sha256": "d" * 64,
            },
        ],
        "parameters": {"k": 1},
        "known_as_of": "2026-12-23T08:00:00Z",
        "intervals": [
            {
                "interval_id": "int_micro",
                "symbol": "510300.SH",
                "start_date": "2025-10-01",
                "end_date": "2025-10-31",
                "observations": [
                    # Earlier whole-second NAV=100; later +500ms NAV=80 (ASCII '.' < 'Z' would invert string sort!)
                    {
                        "observation_id": "nav_t0",
                        "revision": "rev-1",
                        "metric_id": "risk.max_drawdown",
                        "metric_version": "1.0.0",
                        "unit": "signed_ratio",
                        "value": "100",
                        "observed_at": "2025-10-10T08:30:00Z",
                        "published_at": "2025-10-10T08:30:00Z",
                        "known_at": "2025-10-10T08:30:00Z",
                    },
                    {
                        "observation_id": "nav_t1_old",
                        "revision": "rev-1",
                        "metric_id": "risk.max_drawdown",
                        "metric_version": "1.0.0",
                        "unit": "signed_ratio",
                        "value": "120",
                        "observed_at": "2025-10-10T08:30:00.500000Z",
                        "published_at": "2025-10-10T08:30:00.500000Z",
                        "known_at": "2025-10-10T08:31:00Z",
                    },
                    # Later revision at +500ms known_at MUST beat whole-second known_at
                    {
                        "observation_id": "nav_t1_new",
                        "revision": "rev-2",
                        "metric_id": "risk.max_drawdown",
                        "metric_version": "1.0.0",
                        "unit": "signed_ratio",
                        "value": "80",
                        "observed_at": "2025-10-10T08:30:00.500000Z",
                        "published_at": "2025-10-10T08:30:00.500000Z",
                        "known_at": "2025-10-10T08:31:00.500000Z",
                    },
                    # Non-drawdown metric same-instant restatement MUST deduplicate old revision
                    {
                        "observation_id": "score_old",
                        "revision": "rev-1",
                        "metric_id": "alpha.score",
                        "metric_version": "1.0.0",
                        "unit": "points",
                        "value": 10.0,
                        "observed_at": "2025-10-10T08:30:00Z",
                        "published_at": "2025-10-10T08:30:00Z",
                        "known_at": "2025-10-10T08:31:00Z",
                    },
                    {
                        "observation_id": "score_new",
                        "revision": "rev-2",
                        "metric_id": "alpha.score",
                        "metric_version": "1.0.0",
                        "unit": "points",
                        "value": 25.0,
                        "observed_at": "2025-10-10T08:30:00Z",
                        "published_at": "2025-10-10T08:30:00Z",
                        "known_at": "2025-10-10T08:31:00.500000Z",
                    },
                    # Unknown availability time & version mismatch excluded cleanly
                    {
                        "observation_id": "score_missing_clock",
                        "revision": "rev-bad-clock",
                        "metric_id": "alpha.score",
                        "metric_version": "1.0.0",
                        "unit": "points",
                        "value": 999.0,
                        "published_at": None,
                        "known_at": None,
                    },
                    {
                        "observation_id": "score_wrong_ver",
                        "revision": "rev-bad-ver",
                        "metric_id": "alpha.score",
                        "metric_version": "2.0.0",
                        "unit": "points",
                        "value": 888.0,
                        "published_at": "2025-10-10T08:30:00Z",
                        "known_at": "2025-10-10T08:30:00Z",
                    },
                ],
            }
        ],
    }
    resp = client.post(
        "/api/research/strategy-experiments/runs", headers=act_headers, json=micro_payload
    )
    assert resp.status_code == 201, resp.text
    run1 = resp.json()
    res1 = run1["result"]["interval_results"][0]
    assert res1["status"] == "reproducible"
    assert res1["excluded_unknown_time_observation_ids"] == ["score_missing_clock"]
    assert res1["excluded_version_mismatch_observation_ids"] == ["score_wrong_ver"]
    assert abs(res1["computed_metrics"]["risk.max_drawdown"]["signed_ratio"] - (-0.2)) < 1e-12
    assert res1["computed_metrics"]["alpha.score"]["count"] == 1
    assert res1["computed_metrics"]["alpha.score"]["latest_value"] == 25.0
    assert res1["computed_metrics"]["alpha.score"]["mean_value"] == 25.0

    # 2. Failed later metric in multi-metric interval rolls back summary_metrics cleanly (P1 #2)
    bad_nav_payload = json.loads(json.dumps(micro_payload))
    bad_nav_payload["intervals"][0]["observations"][0]["value"] = "-5"
    bad_resp = client.post(
        "/api/research/strategy-experiments/runs", headers=act_headers, json=bad_nav_payload
    )
    assert bad_resp.status_code == 201, bad_resp.text
    bad_run = bad_resp.json()
    assert bad_run["reproducibility_status"] == "irreproducible"
    assert bad_run["result"]["summary_metrics"] == {}
    assert "invalid_metric_input" in bad_run["result"]["irreproducible_reasons"]

    # 3. compare_runs rejects fake deltas when unit or interval definition changes (P1 #4b)
    unit_rev = client.post(
        f"/api/research/strategy-experiments/runs/{run1['run_id']}/revise",
        headers=act_headers,
        json={
            "revision_note": "将 alpha.score 单位改为 bps",
            "metrics": [
                {
                    "metric_id": "risk.max_drawdown",
                    "metric_version": "1.0.0",
                    "unit": "signed_ratio",
                },
                {
                    "metric_id": "alpha.score",
                    "metric_version": "1.0.0",
                    "unit": "bps",
                    "implementation_sha256": "e" * 64,
                },
            ],
            "intervals": [
                {
                    "interval_id": "int_micro",
                    "symbol": "510300.SH",
                    "start_date": "2025-10-01",
                    "end_date": "2025-10-31",
                    "observations": [
                        {
                            "observation_id": "score_bps",
                            "revision": "rev-1",
                            "metric_id": "alpha.score",
                            "metric_version": "1.0.0",
                            "unit": "bps",
                            "value": 250.0,
                            "published_at": "2025-10-10T08:30:00Z",
                            "known_at": "2025-10-10T08:30:00Z",
                        }
                    ],
                }
            ],
        },
    )
    assert unit_rev.status_code == 201, unit_rev.text
    unit_cmp = client.get(
        "/api/research/strategy-experiments/compare",
        params={"base_run_id": run1["run_id"], "target_run_id": unit_rev.json()["run_id"]},
    ).json()
    assert unit_cmp["interval_comparisons"][0]["metric_deltas"]["alpha.score"] == {
        "comparable": False,
        "reason": "metric_unit_changed",
        "base_unit": "points",
        "target_unit": "bps",
    }

    win_rev = client.post(
        f"/api/research/strategy-experiments/runs/{run1['run_id']}/revise",
        headers=act_headers,
        json={
            "revision_note": "修改区间结束日期",
            "intervals": [
                {
                    "interval_id": "int_micro",
                    "symbol": "510300.SH",
                    "start_date": "2025-10-01",
                    "end_date": "2025-11-30",
                    "observations": [
                        {
                            "observation_id": "score_win",
                            "revision": "rev-1",
                            "metric_id": "alpha.score",
                            "metric_version": "1.0.0",
                            "unit": "points",
                            "value": 30.0,
                            "published_at": "2025-10-10T08:30:00Z",
                            "known_at": "2025-10-10T08:30:00Z",
                        }
                    ],
                }
            ],
        },
    )
    assert win_rev.status_code == 201, win_rev.text
    win_cmp = client.get(
        "/api/research/strategy-experiments/compare",
        params={"base_run_id": run1["run_id"], "target_run_id": win_rev.json()["run_id"]},
    ).json()
    assert win_cmp["interval_comparisons"][0]["comparable"] is False
    assert win_cmp["interval_comparisons"][0]["reason"] == "interval_definition_changed"

    # 4. Whitespace-only Idempotency-Key is rejected with 422 (P2 #1)
    blank_idem = client.post(
        "/api/research/strategy-experiments/runs",
        headers={**act_headers, "Idempotency-Key": "   "},
        json=micro_payload,
    )
    assert blank_idem.status_code == 422
    assert blank_idem.json()["error"]["code"] == "idempotency_key_invalid"

    # 5. _resolve_store caches and shares the same Store/RLock instance (P1 #3)
    fake_app = SimpleNamespace(
        state=SimpleNamespace(research=SimpleNamespace(store=SimpleNamespace(root=tmp_path / "c")))
    )
    fake_req = SimpleNamespace(app=fake_app)
    s1 = exp_mod._resolve_store(fake_req)  # type: ignore[arg-type]
    s2 = exp_mod._resolve_store(fake_req)  # type: ignore[arg-type]
    assert s1 is s2

    # 6. Symlink storage file and malformed non-dict record fail closed with 503 (P2 #2/#3)
    sym_root = tmp_path / "sym-root"
    sym_root.mkdir()
    target_file = tmp_path / "outside.json"
    target_file.write_text("{}", encoding="utf-8")
    (sym_root / "strategy_experiments.json").symlink_to(target_file)
    sym_store = exp_mod.StrategyExperimentStore(sym_root)
    try:
        sym_store.list_runs(principal)
        raise AssertionError("expected symlink rejection")
    except exp_mod.StrategyExperimentError as exc:
        assert exc.code == "strategy_experiments_storage_unsafe"
        assert exc.status == 503

    corrupt_root = tmp_path / "corrupt-root"
    corrupt_root.mkdir()
    (corrupt_root / "strategy_experiments.json").write_text(
        json.dumps({"drafts": {}, "runs": {"bad": "not-a-dict"}, "idempotency": {}}),
        encoding="utf-8",
    )
    corrupt_store = exp_mod.StrategyExperimentStore(corrupt_root)
    try:
        corrupt_store.list_runs(principal)
        raise AssertionError("expected corrupt rejection")
    except exp_mod.StrategyExperimentError as exc:
        assert exc.code == "strategy_experiments_storage_corrupt"
        assert exc.status == 503

    # Verify unused store fixture remains valid
    assert store.list_runs(principal)


def test_r29_5_watchlist_replay_wrong_key_pool_swap_revocation_revision_and_compat(
    tmp_path: Path,
) -> None:
    from datetime import UTC, datetime

    from app.research_web import strategy_experiments as exp
    from app.research_web.multiuser import watchlist_runs as wl_runs
    from app.research_web.multiuser.accounts import AccountStore
    from app.research_web.shared_watchlists import SharedWatchlistsStore

    clock_state = {"t": 1797900000.0}
    acct_root = tmp_path / "gateway-accounts"
    accounts = AccountStore(acct_root, clock=lambda: clock_state["t"])
    admin = accounts.create_user("admin", "AdminPass#2026", role="admin")
    alice = accounts.create_user("alice", "AlicePass#2026", role="user")
    accounts.update_user_governance(alice.id, user_group="equity")
    alice_token, _ = accounts.login("alice", "AlicePass#2026")

    pools = SharedWatchlistsStore(acct_root / "shared", clock=lambda: clock_state["t"])
    pool_a = pools.create_watchlist(
        name="宽基核心池A",
        symbols=[
            {"symbol": "510300.SH", "name": "沪深300ETF", "note": "核心"},
            {"symbol": "510500.SH", "name": "中证500ETF", "note": "均衡"},
        ],
        target_groups=["equity"],
        created_by=admin.id,
    )
    pool_b = pools.create_watchlist(
        name="创业板增强池B",
        symbols=[
            {"symbol": "510300.SH", "name": "沪深300ETF", "note": "核心"},
            {"symbol": "159915.SZ", "name": "创业板ETF", "note": "成长"},
        ],
        target_groups=["equity"],
        created_by=admin.id,
    )
    runs = wl_runs.WatchlistRuns(accounts, pools)
    RunKey = wl_runs.RunKey

    def sample_from_market(record: dict[str, Any], *, pool_name: str) -> dict[str, Any]:
        frozen_iso = (
            datetime.fromtimestamp(float(record["frozen_at"]), tz=UTC)
            .isoformat()
            .replace("+00:00", "Z")
        )
        return {
            "source_pool_id": record["pool_id"],
            "pool_name": pool_name,
            "pool_version": record["member_version"],
            "frozen_at": frozen_iso,
            "members": [
                {
                    "symbol": item["symbol"],
                    "name": item.get("name", ""),
                    "note": item.get("note", ""),
                }
                for item in record["symbols"]
            ],
        }

    def make_payload(sample: dict[str, Any], *, parameters: dict[str, Any]) -> dict[str, Any]:
        payload = _base_r29_5_payload(sample)
        payload["parameters"] = parameters
        payload["intervals"] = [payload["intervals"][0]]
        return payload

    # Freeze real authoritative market executions
    rec_a1 = runs.run(
        alice_token,
        alice.id,
        pool_a["id"],
        RunKey(purpose="experiment", execution_id="exec-wed-001"),
        freeze=True,
    )
    rec_a1_twin = runs.run(
        alice_token,
        alice.id,
        pool_a["id"],
        RunKey(purpose="experiment", execution_id="exec-wed-twin-002"),
        freeze=True,
    )
    rec_report = runs.run(
        alice_token,
        alice.id,
        pool_a["id"],
        RunKey(purpose="report", execution_id="exec-report-only"),
        freeze=True,
    )
    assert rec_report["purpose"] == "report"

    clock_state["t"] += 3600.0
    rec_b1 = runs.run(
        alice_token,
        alice.id,
        pool_b["id"],
        RunKey(purpose="experiment", execution_id="exec-thu-pool-b"),
        freeze=True,
    )

    sample_a1 = sample_from_market(rec_a1, pool_name=pool_a["name"])
    sample_b1 = sample_from_market(rec_b1, pool_name=pool_b["name"])

    replay_hook: dict[str, Any] = {
        "calls": 0,
        "revoke_on_second": False,
        "override_record": None,
    }

    def request_watchlist_resolver(request, *, principal, pool_id, purpose, execution_id):
        replay_hook["calls"] += 1
        assert purpose == "experiment"
        if replay_hook["revoke_on_second"] and replay_hook["calls"] == 2:
            accounts.update_user_governance(alice.id, user_group="fixed_income")
        if replay_hook["override_record"] is not None:
            return replay_hook["override_record"]
        req_token = request.cookies.get("rwb_session", "")
        return runs.run(
            req_token,
            principal.subject,
            pool_id,
            RunKey(purpose=purpose, execution_id=execution_id),
            freeze=False,
        )

    store = exp.StrategyExperimentStore(tmp_path / "exp-store", clock=lambda: clock_state["t"])
    principal_alice = exp.AuthorizedPrincipal(
        subject=alice.id, workspace_id="research", granted_by="service_local"
    )
    app = FastAPI()
    app.state.strategy_experiments_store = store
    app.state.strategy_watchlist_execution_resolver = request_watchlist_resolver

    @app.middleware("http")
    async def inject_principal(request, call_next):
        request.state.strategy_principal = principal_alice
        return await call_next(request)

    app.include_router(exp.router)
    client = TestClient(app)
    client.cookies.set("rwb_session", alice_token)
    act = {"X-Research-User-Action": "?1"}

    # 1. Legitimate watchlist-backed formal experiment succeeds and double-checks before write
    ok_resp = client.post(
        "/api/research/strategy-experiments/runs",
        headers=act,
        json=make_payload(
            sample_a1,
            parameters={"horizon_days": 20, "watchlist_execution_id": "exec-wed-001"},
        ),
    )
    assert ok_resp.status_code == 201, ok_resp.text
    wed_run = ok_resp.json()
    assert wed_run["locked_inputs"]["parameters"]["watchlist_execution_id"] == "exec-wed-001"
    assert wed_run["locked_inputs"]["sample"]["pool_version"] == rec_a1["member_version"]
    assert replay_hook["calls"] == 2

    # 2. Wrong key: invalid format (422), null (422), unknown (404), report-purpose (404/409)
    for bad_key in ("bad key with spaces", None):
        resp = client.post(
            "/api/research/strategy-experiments/runs",
            headers=act,
            json=make_payload(sample_a1, parameters={"watchlist_execution_id": bad_key}),
        )
        assert resp.status_code == 422
        assert resp.json()["error"]["code"] == "watchlist_execution_id_invalid"

    for missing_key in ("exec-does-not-exist", "exec-report-only"):
        resp = client.post(
            "/api/research/strategy-experiments/runs",
            headers=act,
            json=make_payload(sample_a1, parameters={"watchlist_execution_id": missing_key}),
        )
        assert resp.status_code == 404
        assert resp.json()["error"]["code"] == "watchlist_execution_not_found"

    replay_hook["override_record"] = rec_report
    bad_purpose = client.post(
        "/api/research/strategy-experiments/runs",
        headers=act,
        json=make_payload(sample_a1, parameters={"watchlist_execution_id": "exec-report-only"}),
    )
    assert bad_purpose.status_code == 409
    assert bad_purpose.json()["error"]["code"] == "watchlist_execution_mismatch"
    replay_hook["override_record"] = None

    # 3. Pool swap / sample tamper rejection
    swap_pool = client.post(
        "/api/research/strategy-experiments/runs",
        headers=act,
        json=make_payload(sample_b1, parameters={"watchlist_execution_id": "exec-wed-001"}),
    )
    assert swap_pool.status_code == 404
    assert swap_pool.json()["error"]["code"] == "watchlist_execution_not_found"

    replay_hook["override_record"] = rec_a1
    swap_pool_record = client.post(
        "/api/research/strategy-experiments/runs",
        headers=act,
        json=make_payload(sample_b1, parameters={"watchlist_execution_id": "exec-wed-001"}),
    )
    assert swap_pool_record.status_code == 409
    assert swap_pool_record.json()["error"]["code"] == "watchlist_pool_mismatch"
    replay_hook["override_record"] = None

    tampered_sample = json.loads(json.dumps(sample_a1))
    tampered_sample["members"][0]["weight"] = 0.6
    tampered_resp = client.post(
        "/api/research/strategy-experiments/runs",
        headers=act,
        json=make_payload(tampered_sample, parameters={"watchlist_execution_id": "exec-wed-001"}),
    )
    assert tampered_resp.status_code == 409
    assert tampered_resp.json()["error"]["code"] == "watchlist_sample_mismatch"

    # 4. Mid-flight revocation between pre-check and pre-persist + revoked session
    runs_before = len(store.list_runs(principal_alice))
    replay_hook["calls"] = 0
    replay_hook["revoke_on_second"] = True
    mid_rev = client.post(
        "/api/research/strategy-experiments/runs",
        headers=act,
        json=make_payload(sample_a1, parameters={"watchlist_execution_id": "exec-wed-001"}),
    )
    assert mid_rev.status_code in {403, 404}
    assert len(store.list_runs(principal_alice)) == runs_before
    replay_hook["revoke_on_second"] = False
    accounts.update_user_governance(alice.id, user_group="equity")

    client.cookies.set("rwb_session", "revoked-session-token")
    revoked_resp = client.post(
        "/api/research/strategy-experiments/runs",
        headers=act,
        json=make_payload(sample_a1, parameters={"watchlist_execution_id": "exec-wed-001"}),
    )
    assert revoked_resp.status_code == 403
    assert revoked_resp.json()["error"]["code"] == "watchlist_authorization_revoked"
    client.cookies.set("rwb_session", alice_token)

    # 5. Revision anti-impersonation & legitimate pool switch
    drop_key = client.post(
        f"/api/research/strategy-experiments/runs/{wed_run['run_id']}/revise",
        headers=act,
        json={"revision_note": "缺键冒充", "parameters": {"horizon_days": 60}},
    )
    assert drop_key.status_code == 422
    assert drop_key.json()["error"]["code"] == "watchlist_execution_id_required"

    impersonate_inherited = client.post(
        f"/api/research/strategy-experiments/runs/{wed_run['run_id']}/revise",
        headers=act,
        json={
            "revision_note": "换键冒充继承样本",
            "parameters": {"horizon_days": 60, "watchlist_execution_id": "exec-wed-twin-002"},
        },
    )
    assert impersonate_inherited.status_code == 409
    assert impersonate_inherited.json()["error"]["code"] == "watchlist_execution_impersonation"

    sample_a1_twin = sample_from_market(rec_a1_twin, pool_name=pool_a["name"])
    impersonate_same_sample = client.post(
        f"/api/research/strategy-experiments/runs/{wed_run['run_id']}/revise",
        headers=act,
        json={
            "revision_note": "换键冒充同四元组原样本",
            "sample": sample_a1_twin,
            "parameters": {"horizon_days": 60, "watchlist_execution_id": "exec-wed-twin-002"},
        },
    )
    assert impersonate_same_sample.status_code == 409
    assert impersonate_same_sample.json()["error"]["code"] == "watchlist_execution_impersonation"

    same_key_swap = client.post(
        f"/api/research/strategy-experiments/runs/{wed_run['run_id']}/revise",
        headers=act,
        json={
            "revision_note": "沿用旧键换池",
            "sample": sample_b1,
            "parameters": {"horizon_days": 60, "watchlist_execution_id": "exec-wed-001"},
        },
    )
    assert same_key_swap.status_code in {404, 409}

    rev_same_wl = client.post(
        f"/api/research/strategy-experiments/runs/{wed_run['run_id']}/revise",
        headers=act,
        json={
            "revision_note": "沿用周三观察池执行，仅调参",
            "parameters": {"horizon_days": 60, "watchlist_execution_id": "exec-wed-001"},
        },
    )
    assert rev_same_wl.status_code == 201, rev_same_wl.text

    rev_new_wl = client.post(
        f"/api/research/strategy-experiments/runs/{wed_run['run_id']}/revise",
        headers=act,
        json={
            "revision_note": "切换至池B并绑定新冻结执行键",
            "sample": sample_b1,
            "parameters": {"horizon_days": 60, "watchlist_execution_id": "exec-thu-pool-b"},
        },
    )
    assert rev_new_wl.status_code == 201, rev_new_wl.text
    cmp_body = client.get(
        "/api/research/strategy-experiments/compare",
        params={"base_run_id": wed_run["run_id"], "target_run_id": rev_new_wl.json()["run_id"]},
    ).json()
    assert cmp_body["input_diffs"]["sample"]["source_pool_changed"] is True
    assert cmp_body["input_diffs"]["parameters"]["changed"]["watchlist_execution_id"] == {
        "base": "exec-wed-001",
        "target": "exec-thu-pool-b",
    }

    # 6. Missing resolver fails closed for watchlist runs, while non-watchlist & historical reads stay intact
    app.state.strategy_watchlist_execution_resolver = None
    no_resolver = client.post(
        "/api/research/strategy-experiments/runs",
        headers=act,
        json=make_payload(sample_a1, parameters={"watchlist_execution_id": "exec-wed-001"}),
    )
    assert no_resolver.status_code == 503
    assert no_resolver.json()["error"]["code"] == "watchlist_resolver_unavailable"

    non_wl_sample = {
        "source_pool_id": "custom_manual_list",
        "pool_name": "手工自选样本",
        "pool_version": "manual-v1",
        "frozen_at": "2026-12-23T07:00:00Z",
        "members": [{"symbol": "510300.SH", "name": "沪深300ETF", "note": ""}],
    }
    non_wl_run = client.post(
        "/api/research/strategy-experiments/runs",
        headers=act,
        json=make_payload(non_wl_sample, parameters={"horizon_days": 20}),
    )
    assert non_wl_run.status_code == 201, non_wl_run.text
    non_wl_id = non_wl_run.json()["run_id"]
    non_wl_rev = client.post(
        f"/api/research/strategy-experiments/runs/{non_wl_id}/revise",
        headers=act,
        json={"revision_note": "非观察池调参", "parameters": {"horizon_days": 40}},
    )
    assert non_wl_rev.status_code == 201, non_wl_rev.text

    app.state.strategy_watchlist_execution_resolver = request_watchlist_resolver
    attach_impersonate = client.post(
        f"/api/research/strategy-experiments/runs/{non_wl_id}/revise",
        headers=act,
        json={
            "revision_note": "事后给非观察池样本贴观察池键",
            "parameters": {"horizon_days": 40, "watchlist_execution_id": "exec-wed-001"},
        },
    )
    assert attach_impersonate.status_code == 409
    assert attach_impersonate.json()["error"]["code"] == "watchlist_execution_impersonation"

    app.state.strategy_watchlist_execution_resolver = None
    assert (
        client.get(f"/api/research/strategy-experiments/runs/{wed_run['run_id']}").status_code
        == 200
    )
    assert (
        client.post(
            f"/api/research/strategy-experiments/runs/{wed_run['run_id']}/replay", headers=act
        ).status_code
        == 200
    )
    verdict = exp.verify_experiment_access(
        store,
        principal=principal_alice,
        experiment_id=non_wl_id,
        frozen_version=non_wl_run.json()["frozen_version"],
    )
    assert verdict.visible is True and verdict.valid is True


def test_strategy_experiments_router_delegates_to_strategy_experiment_access(
    tmp_path: Path, monkeypatch
):
    import os
    from types import SimpleNamespace

    from app.research_web.strategy_experiments import router as experiments_router

    root = tmp_path / "exp_store"
    root.mkdir()
    app = FastAPI()
    app.state.research = SimpleNamespace(store=SimpleNamespace(root=root))
    revoked = {"flag": False}
    app.state.strategy_principal_revocation_check = lambda _p: not revoked["flag"]
    app.include_router(experiments_router)
    client = TestClient(app)

    monkeypatch.setenv("RWB_TENANT_MODE", "bogus")
    bad_mode = client.get("/api/research/strategy-experiments/drafts")
    assert bad_mode.status_code == 403
    assert bad_mode.json()["error"]["code"] == "tenant_mode_invalid"

    key_file = tmp_path / "gw.key"
    key_value = "b" * 64
    key_file.write_text(key_value, encoding="utf-8")
    os.chmod(key_file, 0o600)
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_GATEWAY_KEY_FILE", str(key_file))
    monkeypatch.setenv("RWB_TENANT_USER", "alice")
    monkeypatch.setenv("RWB_TENANT_WORKSPACE", "research")

    revoked["flag"] = True
    revoked_resp = client.get(
        "/api/research/strategy-experiments/drafts",
        headers={"X-RWB-Tenant-Gateway-Key": key_value},
    )
    assert revoked_resp.status_code == 403
    assert revoked_resp.json()["error"]["code"] == "principal_revoked"

    revoked["flag"] = False
    ok_resp = client.get(
        "/api/research/strategy-experiments/drafts",
        headers={"X-RWB-Tenant-Gateway-Key": key_value},
    )
    assert ok_resp.status_code == 200, ok_resp.text


# ---------------------------------------------------------------------------
# Wave 5 Track H: AI FinOps (SemanticResponseCache + ModelTierRouter)
# and Decision Journal 1W / 1M / 3M PIT Outcome Attribution BI
# ---------------------------------------------------------------------------


def test_ai_finops_semantic_cache_ttl_lru_and_thread_safety():
    from concurrent.futures import ThreadPoolExecutor

    from app.research_web.ai_finops import SemanticResponseCache

    now = [1000.0]
    cache = SemanticResponseCache(max_entries=2, default_ttl_seconds=60.0, clock=lambda: now[0])

    # Initial miss
    assert cache.get("fingpt_qa", "600519.SH", "分析茅台最新季报", {"as_of": "2026-12-01"}) is None
    assert cache.cache_misses == 1
    assert cache.cache_hits == 0

    # Put + normalized hit (case/whitespace/dict-key-order insensitive)
    cache.put(
        "FinGPT_QA",
        "600519.sh",
        "分析茅台   最新季报\n",
        {"answer": "毛利率保持高位"},
        {"b": 2, "a": 1},
        estimated_cost_usd=0.0125,
        model="deepseek-reasoner",
    )
    res = cache.lookup("fingpt_qa", "600519.SH", "分析茅台 最新季报", {"a": 1, "b": 2})
    assert res.hit is True
    assert res.value == {"answer": "毛利率保持高位"}
    assert res.estimated_usd_saved == 0.0125
    assert cache.cache_hits == 1
    assert cache.estimated_usd_saved == 0.0125

    # LRU eviction: add entry 2, touch entry 1, add entry 3 -> entry 2 evicted
    cache.put("fingpt_qa", "000858.SZ", "五粮液点评", {"answer": "ok"}, estimated_cost_usd=0.005)
    assert cache.get("fingpt_qa", "600519.SH", "分析茅台 最新季报", {"a": 1, "b": 2}) is not None
    cache.put("fingpt_qa", "300750.SZ", "宁德时代点评", {"answer": "ok3"}, estimated_cost_usd=0.006)
    assert cache.get("fingpt_qa", "000858.SZ", "五粮液点评") is None
    assert cache.get("fingpt_qa", "600519.SH", "分析茅台 最新季报", {"a": 1, "b": 2}) is not None
    assert cache.stats()["evictions"] == 1

    # TTL expiration
    now[0] += 61.0
    assert cache.get("fingpt_qa", "600519.SH", "分析茅台 最新季报", {"a": 1, "b": 2}) is None
    assert cache.stats()["expired_evictions"] >= 1

    # Concurrent thread safety
    shared_cache = SemanticResponseCache(max_entries=32, default_ttl_seconds=120.0)
    shared_cache.put(
        "summary_short", "H00922.CSI", "红利低波综述", "stable", estimated_cost_usd=0.002
    )

    def _worker(i: int) -> bool:
        if i % 2 == 0:
            return shared_cache.get("summary_short", "H00922.CSI", "红利低波综述") == "stable"
        shared_cache.put("summary_short", f"SYM{i:02d}", f"prompt {i}", i, estimated_cost_usd=0.001)
        return True

    with ThreadPoolExecutor(max_workers=6) as pool:
        outcomes = list(pool.map(_worker, range(24)))
    assert all(outcomes)
    assert shared_cache.cache_hits == 12
    assert shared_cache.estimated_usd_saved == round(12 * 0.002, 8)


def test_ai_finops_model_tier_router_and_cost_ledger_integration():
    from app.research_web.ai_finops import ModelTierRouter
    from app.research_web.runtime_telemetry import LlmCostLedger

    router = ModelTierRouter()
    assert router.classify_task_tier("classification", context_chars=400) == "fast"
    assert router.classify_task_tier("fingpt_qa", context_chars=6000, tool_depth=2) == "standard"
    assert router.classify_task_tier("investment_memo", context_chars=2000) == "flagship"
    assert router.classify_task_tier("fingpt_qa", context_chars=1000, tool_depth=4) == "flagship"
    assert router.classify_task_tier("extraction", context_tokens=40_000) == "flagship"
    assert router.classify_task_tier("comparison", multi_doc_count=6) == "flagship"

    fast_decision = router.route(
        "nl_parse",
        context_tokens=1000,
        expected_completion_tokens=400,
    )
    assert fast_decision.selected_tier == "fast"
    assert fast_decision.estimated_savings_usd > 0.0
    assert fast_decision.savings_ratio > 0.8

    # Budget-aware downgrade with LlmCostLedger
    ledger = LlmCostLedger()
    ledger.set_workspace_budget("ws-finops", 0.005)
    downgraded = router.route(
        "investment_memo",
        context_tokens=2000,
        expected_completion_tokens=1000,
        workspace_id="ws-finops",
        ledger=ledger,
    )
    assert downgraded.classified_tier == "flagship"
    assert downgraded.selected_tier in {"standard", "fast"}
    assert downgraded.budget_downgraded is True
    assert downgraded.budget_allowed is True

    # Cache hit does not charge ledger; cache miss charges ledger accurately
    hit_rec = router.record_routed_usage(
        ledger,
        "ws-finops",
        downgraded,
        prompt_tokens=2000,
        completion_tokens=1000,
        cache_hit=True,
    )
    assert hit_rec["charged_usd"] == 0.0
    assert hit_rec["ledger_recorded"] is False
    assert ledger.workspace_rollup("ws-finops")["calls"] == 0

    miss_rec = router.record_routed_usage(
        ledger,
        "ws-finops",
        downgraded,
        prompt_tokens=2000,
        completion_tokens=1000,
        cache_hit=False,
    )
    assert miss_rec["ledger_recorded"] is True
    assert miss_rec["charged_usd"] > 0.0
    assert ledger.workspace_rollup("ws-finops")["calls"] == 1

    # Exhausted budget flags budget_allowed=False
    ledger.set_workspace_budget("ws-empty", 0.00001)
    blocked = router.route(
        "classification",
        context_tokens=1000,
        expected_completion_tokens=500,
        workspace_id="ws-empty",
        ledger=ledger,
    )
    assert blocked.budget_allowed is False


def test_decision_attribution_pit_1w_1m_3m_and_no_future_peek():
    from app.research_web.decision_attribution import evaluate_decision_outcomes

    # Build 80 deterministic trading days (weekdays only) starting 2026-01-05
    trading_days: list[str] = []
    cur = date(2026, 1, 5)
    while len(trading_days) < 80:
        if cur.weekday() < 5:
            trading_days.append(cur.isoformat())
        cur += timedelta(days=1)

    # Stock A trends upward linearly (+1% per trading day), Stock B drops (-0.5% per day)
    # Benchmark grows +0.2% per trading day
    stock_a = [(d, round(100.0 * (1.0 + 0.01 * i), 6)) for i, d in enumerate(trading_days)]
    stock_b = [(d, round(100.0 * (1.0 - 0.005 * i), 6)) for i, d in enumerate(trading_days)]
    bench = [(d, round(1000.0 * (1.0 + 0.002 * i), 6)) for i, d in enumerate(trading_days)]

    decisions = [
        {
            "entry_id": "d-win-long",
            "symbol": "600519.SH",
            "action": "buy",
            "trade_date": trading_days[0],
            "weight": 0.6,
            "framework_id": "fw_momentum",
        },
        {
            "entry_id": "d-win-short",
            "symbol": "000001.SZ",
            "action": "sell",
            "trade_date": trading_days[0],
            "weight": 0.4,
            "framework_id": "fw_veto",
        },
        {
            "entry_id": "d-loss-long",
            "symbol": "000001.SZ",
            "action": "buy",
            "trade_date": trading_days[5],
            "weight": 0.5,
            "framework_id": "fw_momentum",
        },
        {
            # Late decision: only 10 bars ahead -> 1W evaluated, 1M and 3M must remain pending!
            "entry_id": "d-partial-pit",
            "symbol": "600519.SH",
            "action": "buy",
            "trade_date": trading_days[69],
            "weight": 0.5,
            "framework_id": "fw_momentum",
        },
    ]

    report = evaluate_decision_outcomes(
        decisions,
        {"600519.SH": stock_a, "000001.SZ": stock_b},
        benchmark_series=bench,
    )
    assert report["total_decisions"] == 4
    by_id = {d["entry_id"]: d for d in report["decisions"]}

    # Verify exact 1W (+5), 1M (+21), 3M (+63) math for d-win-long
    win_long = by_id["d-win-long"]
    assert win_long["horizons"]["1W"]["status"] == "evaluated"
    assert win_long["horizons"]["1W"]["raw_return"] == round((105.0 / 100.0) - 1.0, 6)
    assert win_long["horizons"]["1W"]["benchmark_return"] == round((1010.0 / 1000.0) - 1.0, 6)
    assert win_long["horizons"]["1W"]["excess_return"] == round(0.05 - 0.01, 6)
    assert win_long["horizons"]["1M"]["raw_return"] == round((121.0 / 100.0) - 1.0, 6)
    assert win_long["horizons"]["3M"]["raw_return"] == round((163.0 / 100.0) - 1.0, 6)

    # Short decision profits when stock_b drops
    win_short = by_id["d-win-short"]
    assert win_short["horizons"]["1W"]["raw_return"] < 0.0
    assert win_short["horizons"]["1W"]["directional_return"] > 0.0

    # Partial PIT decision must NOT peek past available bars
    partial = by_id["d-partial-pit"]
    assert partial["horizons"]["1W"]["status"] == "evaluated"
    assert partial["horizons"]["1M"]["status"] == "pending"
    assert partial["horizons"]["1M"]["directional_return"] is None
    assert partial["horizons"]["3M"]["status"] == "pending"
    assert partial["horizons"]["3M"]["available_bars_ahead"] == 10

    # Aggregate hit rate, payoff ratio, and equity attribution
    s_1w = report["summary_by_horizon"]["1W"]
    assert s_1w["evaluated_count"] == 4
    assert s_1w["hit_rate"] == 0.75
    assert s_1w["payoff_ratio"] is not None and s_1w["payoff_ratio"] > 0.0
    assert "fw_momentum" in report["equity_attribution"]["by_framework"]
    assert "600519.SH" in report["equity_attribution"]["by_symbol"]

    # Strict PIT as_of_date cutoff: capping at trading_days[10] blocks 1M/3M for day-0 entries
    pit_capped = evaluate_decision_outcomes(
        decisions,
        {"600519.SH": stock_a, "000001.SZ": stock_b},
        benchmark_series=bench,
        as_of_date=trading_days[10],
    )
    capped_by_id = {d["entry_id"]: d for d in pit_capped["decisions"]}
    assert capped_by_id["d-win-long"]["horizons"]["1W"]["status"] == "evaluated"
    assert capped_by_id["d-win-long"]["horizons"]["1M"]["status"] == "pending"
    assert capped_by_id["d-partial-pit"]["horizons"]["1W"]["status"] == "pending_entry"
