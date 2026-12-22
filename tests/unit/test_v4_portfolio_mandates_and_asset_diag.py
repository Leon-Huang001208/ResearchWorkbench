"""Offline unit tests for Phase 2 & 3 deterministic quant engines:
- `research_engine/ops/portfolio_mandates.py`
- `research_engine/ops/asset_diagnosis.py`
"""

from __future__ import annotations

import ast
import json
import sqlite3
from datetime import date, timedelta
from pathlib import Path

import pytest

from research_engine.ops.asset_diagnosis import (
    SEMANTIC_THEMES,
    classify_asset_query,
    diagnose_native_index,
    diagnose_sw1_sector,
    evaluate_mixed_watchlist,
)
from research_engine.ops.portfolio_mandates import (
    MANDATE_ORDER,
    compute_holdings_deviation,
    compute_rebalance_diff,
    evaluate_all_mandates,
    evaluate_mandate,
    resolve_mandate_id,
)

REPO_ROOT = Path(__file__).resolve().parents[2]
VALID_SEMANTIC_HEX = {t["hex"] for t in SEMANTIC_THEMES.values()}
KNOWN_ETF_SYMBOLS = {
    "510300.SH",
    "510500.SH",
    "510880.SH",
    "511010.SH",
    "511260.SH",
    "512100.SH",
    "513100.SH",
    "513180.SH",
    "518880.SH",
    "588000.SH",
    "159915.SZ",
}


def _trading_dates(n: int = 80, end: date = date(2026, 12, 18)) -> list[str]:
    out: list[str] = []
    cur = end
    while len(out) < n:
        if cur.weekday() < 5:
            out.append(cur.isoformat())
        cur -= timedelta(days=1)
    out.reverse()
    return out


def _build_synthetic_lake(tmp_path: Path) -> Path:
    """Create a rich, strictly offline PIT SQLite database for deterministic tests."""
    db_path = tmp_path / "research.sqlite3"
    conn = sqlite3.connect(db_path)
    conn.executescript("""
        CREATE TABLE dim_assets (
            symbol TEXT PRIMARY KEY,
            code TEXT,
            name TEXT,
            asset_type TEXT,
            sector_sw1 TEXT,
            is_st INTEGER DEFAULT 0
        );
        CREATE TABLE bars_daily_raw (
            symbol TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            asset_type TEXT NOT NULL,
            open REAL,
            high REAL,
            low REAL,
            close REAL NOT NULL,
            volume REAL,
            amount REAL,
            pe_ttm REAL,
            pb_mrq REAL,
            PRIMARY KEY (symbol, trade_date)
        );
        CREATE TABLE macro_series_pit (
            series_id TEXT NOT NULL,
            business_date TEXT NOT NULL,
            available_at TEXT NOT NULL,
            value REAL,
            PRIMARY KEY (series_id, business_date)
        );
        CREATE TABLE market_regime_daily (
            trade_date TEXT PRIMARY KEY,
            available_at TEXT NOT NULL,
            regime_label TEXT NOT NULL,
            trend_score REAL,
            fan_rotation_speed REAL,
            bubble_temp_score REAL,
            erp_spread REAL,
            growth_vs_value_20d REAL,
            large_vs_small_20d REAL,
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
        CREATE TABLE rotation_signals_daily (
            trade_date TEXT NOT NULL,
            target_code TEXT NOT NULL,
            target_type TEXT NOT NULL,
            odds_score REAL,
            trend_score REAL,
            crowding_score REAL,
            composite_score REAL,
            extra_json TEXT,
            PRIMARY KEY (trade_date, target_code, target_type)
        );
        CREATE TABLE veto_flags_daily (
            symbol TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            is_vetoed INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (symbol, trade_date)
        );
        CREATE TABLE financial_records_pit (
            symbol TEXT NOT NULL,
            business_date TEXT NOT NULL,
            available_at TEXT NOT NULL,
            metric_key TEXT NOT NULL,
            value_num REAL
        );
        CREATE TABLE industry_membership_pit (
            index_code TEXT NOT NULL,
            symbol TEXT NOT NULL,
            industry_name TEXT,
            weight REAL
        );
        CREATE TABLE portfolio_mandate_snapshots (
            as_of_date TEXT NOT NULL,
            mandate_id TEXT NOT NULL,
            weights_json TEXT NOT NULL,
            regime TEXT,
            created_at TEXT,
            PRIMARY KEY (as_of_date, mandate_id)
        );
        """)

    dates = _trading_dates(80)
    as_of = dates[-1]

    # Regime & macro allocation baseline
    conn.execute(
        """
        INSERT INTO market_regime_daily VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            as_of,
            as_of,
            "rebound_rotation",
            62.5,
            55.0,
            42.0,
            4.6,
            3.5,
            1.2,
            json.dumps({"soil_score": 62.5, "cn_bond_10y": 1.65}),
        ),
    )
    conn.execute(
        "INSERT INTO macro_allocation_signals VALUES (?, ?, ?, ?, ?, ?, ?)",
        (as_of, "rebound_rotation", 0.45, 0.30, 0.15, 0.10, "{}"),
    )

    # Macro series: CN_BOND_10Y (falling yield = bond bull), US_BOND_10Y, PMI, M1-M2
    for i, d in enumerate(dates):
        cn10 = 1.95 - i * 0.004 + (0.015 if i % 3 == 0 else -0.008)
        us10 = 4.35 + i * 0.001 + (0.02 if i % 2 == 0 else -0.015)
        conn.execute(
            "INSERT INTO macro_series_pit VALUES (?, ?, ?, ?)",
            ("CN_BOND_10Y", d, d, round(cn10, 4)),
        )
        conn.execute(
            "INSERT INTO macro_series_pit VALUES (?, ?, ?, ?)",
            ("US_BOND_10Y", d, d, round(us10, 4)),
        )
    conn.execute(
        "INSERT INTO macro_series_pit VALUES (?, ?, ?, ?)", ("CN_PMI_MFG", as_of, as_of, 50.8)
    )
    conn.execute(
        "INSERT INTO macro_series_pit VALUES (?, ?, ?, ?)",
        ("CN_M1_M2_SCISSORS", as_of, as_of, -1.0),
    )

    # Native benchmarks & global indices with realistic vol & trend profiles
    index_series_cfg = [
        ("000001.SH", "上证指数", "benchmark", 3200.0, 0.0012, 0.008, 13.5, 1.3),
        ("000300.SH", "沪深300", "benchmark", 3850.0, 0.0016, 0.010, 12.2, 1.4),
        ("000905.SH", "中证500", "benchmark", 5600.0, 0.0018, 0.012, 22.0, 1.8),
        ("000680.SH", "科创综指", "benchmark", 1300.0, 0.0028, 0.015, 45.0, 3.2),
        ("000922.CSI", "中证红利", "benchmark", 5100.0, 0.0010, 0.006, 7.2, 0.8),
        ("399006.SZ", "创业板指", "benchmark", 2150.0, 0.0022, 0.014, 30.0, 3.8),
        ("HSI.HK", "恒生指数", "global_index", 19500.0, 0.0015, 0.013, 10.5, 1.1),
        ("HSTECH.HK", "恒生科技", "global_index", 4400.0, 0.0020, 0.018, 21.0, 2.4),
        ("IXIC.US", "纳斯达克", "global_index", 18500.0, 0.0024, 0.011, 31.0, 5.2),
        ("SPX.US", "标普500", "global_index", 5800.0, 0.0015, 0.008, 24.0, 4.5),
        ("GC.CMX", "COMEX黄金", "commodity", 2650.0, 0.0014, 0.007, None, None),
    ]
    for sym, name, atype, start_px, drift, amp, pe0, pb0 in index_series_cfg:
        conn.execute(
            "INSERT INTO dim_assets VALUES (?, ?, ?, ?, NULL, 0)",
            (sym, sym.split(".")[0], name, atype),
        )
        px = start_px
        for i, d in enumerate(dates):
            cyc = amp if i % 2 == 0 else -amp * 0.7
            px = px * (1.0 + drift + cyc)
            pe_val = round(pe0 * (0.9 + 0.002 * i), 2) if pe0 is not None else None
            pb_val = round(pb0 * (0.95 + 0.001 * i), 2) if pb0 is not None else None
            conn.execute(
                "INSERT INTO bars_daily_raw VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    sym,
                    d,
                    atype,
                    round(px * 0.995, 2),
                    round(px * 1.008, 2),
                    round(px * 0.990, 2),
                    round(px, 2),
                    1_000_000.0,
                    5e9,
                    pe_val,
                    pb_val,
                ),
            )

    # 6 SW1 sectors with distinct momentum & crowding profiles
    sw1_cfg = [
        ("801770.SI", "通信", 0.0040, 0.2, 6.2, 26.5),
        ("801080.SI", "电子", 0.0032, 0.1, 5.8, 38.0),
        ("801120.SI", "食品饮料", 0.0022, -0.8, 4.5, 21.0),
        ("801050.SI", "有色金属", 0.0026, -0.4, 5.2, 18.5),
        ("801780.SI", "银行", 0.0008, -0.6, 3.0, 6.2),
        ("801180.SI", "房地产", -0.0030, 1.5, -2.0, 15.0),
    ]
    for sym, name, drift, crowd, prosp, pe_s in sw1_cfg:
        conn.execute(
            "INSERT INTO dim_assets VALUES (?, ?, ?, 'sw1', NULL, 0)",
            (sym, sym.split(".")[0], name),
        )
        px = 3000.0
        for i, d in enumerate(dates):
            px = px * (1.0 + drift + (0.004 if i % 2 == 0 else -0.003))
            conn.execute(
                "INSERT INTO bars_daily_raw VALUES (?, ?, 'sw1', ?, ?, ?, ?, ?, ?, ?, ?)",
                (sym, d, px * 0.99, px * 1.01, px * 0.985, round(px, 2), 5e7, 2e10, pe_s, 2.0),
            )
        conn.execute(
            "INSERT INTO rotation_signals_daily VALUES (?, ?, 'citic_industry', ?, ?, ?, ?, ?)",
            (
                as_of,
                sym,
                prosp / 2.0,
                drift * 200.0,
                crowd,
                prosp,
                json.dumps(
                    {"display_name": name, "prosperity_score": prosp, "pe": pe_s},
                    ensure_ascii=False,
                ),
            ),
        )

    # A-share stocks: 6 in 通信 (1 vetoed, 1 ST, 4 clean) + 贵州茅台 + 平安银行
    stocks_cfg = [
        ("300308.SZ", "300308", "中际旭创", "通信", 0, False, 120.0, 0.0035, 22.0, 24.0),
        ("600941.SH", "600941", "中国移动", "通信", 0, False, 102.0, 0.0018, 14.0, 16.5),
        ("601728.SH", "601728", "中国电信", "通信", 0, False, 6.5, 0.0015, 16.0, 11.2),
        ("300628.SZ", "300628", "亿联网络", "通信", 0, False, 38.0, 0.0022, 18.0, 21.0),
        ("300999.SZ", "300999", "暴雷通信", "通信", 0, True, 18.0, 0.0050, 12.0, 5.0),
        ("002999.SZ", "002999", "*ST通信", "通信", 1, False, 4.0, 0.0060, 10.0, 2.0),
        ("600519.SH", "600519", "贵州茅台", "食品饮料", 0, False, 1520.0, 0.0010, 21.0, 32.0),
        ("000001.SZ", "000001", "平安银行", "银行", 0, False, 11.2, 0.0005, 5.5, 10.5),
    ]
    for sym, code, name, sw1, is_st, is_veto, px0, drift, pe_v, roe_v in stocks_cfg:
        conn.execute(
            "INSERT INTO dim_assets VALUES (?, ?, ?, 'stock', ?, ?)",
            (sym, code, name, sw1, is_st),
        )
        px = px0
        for i, d in enumerate(dates):
            px = px * (1.0 + drift + (0.005 if i % 3 == 0 else -0.002))
            conn.execute(
                "INSERT INTO bars_daily_raw VALUES (?, ?, 'stock', ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    sym,
                    d,
                    round(px * 0.99, 2),
                    round(px * 1.015, 2),
                    round(px * 0.985, 2),
                    round(px, 2),
                    2e7,
                    4e8,
                    pe_v,
                    2.5,
                ),
            )
        conn.execute(
            "INSERT INTO veto_flags_daily VALUES (?, ?, ?)",
            (sym, as_of, 1 if is_veto else 0),
        )
        conn.execute(
            "INSERT INTO financial_records_pit VALUES (?, ?, ?, 'roe', ?)",
            (sym, "2026-09-30", "2026-10-30", roe_v),
        )
        if sw1 == "通信":
            conn.execute(
                "INSERT INTO industry_membership_pit VALUES ('801770.SI', ?, '通信', 8.5)",
                (sym,),
            )

    # Prior weekly snapshot for macro_tactical to test real SQLite prev -> curr diff
    conn.execute(
        "INSERT INTO portfolio_mandate_snapshots VALUES (?, ?, ?, ?, ?)",
        (
            dates[-6],
            "macro_tactical",
            json.dumps(
                {
                    "000300.SH": 20.0,
                    "000905.SH": 10.0,
                    "CN_BOND_10Y": 35.0,
                    "GC.CMX": 20.0,
                    "CASH_CNY": 15.0,
                }
            ),
            "range_chop",
            "2026-12-11T10:00:00Z",
        ),
    )

    conn.commit()
    conn.close()
    return db_path


# ---------------------------------------------------------------------------
# Layer Boundary Compliance Test
# ---------------------------------------------------------------------------


def test_zero_app_research_web_imports() -> None:
    """Strictly enforce layer-boundaries.json: ZERO imports of `app.research_web`."""
    for rel in (
        "research_engine/ops/portfolio_mandates.py",
        "research_engine/ops/asset_diagnosis.py",
    ):
        tree = ast.parse((REPO_ROOT / rel).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(
                        "app.research_web"
                    ), f"Forbidden import in {rel}"
            elif isinstance(node, ast.ImportFrom):
                mod = node.module or ""
                assert not mod.startswith("app.research_web"), f"Forbidden from-import in {rel}"


# ---------------------------------------------------------------------------
# Portfolio Mandates Tests (All 7 MECE Portfolios + Diff + Deviation)
# ---------------------------------------------------------------------------


def test_evaluate_all_7_mece_mandates_native_only(tmp_path: Path) -> None:
    db = _build_synthetic_lake(tmp_path)
    res = evaluate_all_mandates(db_path=db, default_mandate="equity_mixed")

    assert res["available"] is True
    assert list(res["mandates"].keys()) == list(MANDATE_ORDER)
    assert len(res["matrix_rows"]) == 7
    assert len(res["pinned_mandates"]) == 4

    for mid in MANDATE_ORDER:
        m = res["mandates"][mid]
        assert m["available"] is True
        total_w = round(sum(w["weight_pct"] for w in m["weights"]), 1)
        assert total_w == pytest.approx(100.0, abs=0.15)
        ac_sum = round(sum(m["asset_class_weights"].values()), 1)
        assert ac_sum == pytest.approx(100.0, abs=0.2)
        # NO ETFs as primary protagonists!
        for w in m["weights"]:
            assert w["symbol"] not in KNOWN_ETF_SYMBOLS
            assert "ETF" not in w["name"].upper()
        # No raw English regime enums in Chinese fields
        assert m["regime_zh"] in {
            "右侧主升浪",
            "结构反弹轮动",
            "箱体震荡",
            "泡沫过热警戒",
            "熊市防御",
        }
        assert "--" not in m["rebalance_diff"]["summary_direction"]


def test_resolve_mandate_aliases() -> None:
    assert resolve_mandate_id("大类战术") == "macro_tactical"
    assert resolve_mandate_id("全天候") == "all_weather"
    assert resolve_mandate_id("全球配置") == "global_multi_asset"
    assert resolve_mandate_id("固收+") == "fixed_income_plus"
    assert resolve_mandate_id("偏股混合") == "equity_mixed"
    assert resolve_mandate_id("红利哑铃") == "dividend_barbell"
    assert resolve_mandate_id("行业轮动") == "sector_rotation"
    assert resolve_mandate_id("7") == "sector_rotation"
    assert resolve_mandate_id("unknown_xyz") is None


def test_macro_tactical_erp_soil_and_kill_switch(tmp_path: Path) -> None:
    db = _build_synthetic_lake(tmp_path)
    bull = evaluate_mandate(
        "macro_tactical",
        db_path=db,
        market_context={
            "regime": "bull_main_wave",
            "soil_score": 80.0,
            "erp_spread": 5.8,
            "bubble_temp": 45.0,
        },
        macro_signals={"macro_cycle_score": 0.6},
    )
    bear = evaluate_mandate(
        "macro_tactical",
        db_path=db,
        market_context={
            "regime": "bear_defensive",
            "soil_score": 20.0,
            "erp_spread": 2.0,
            "bubble_temp": 30.0,
        },
        macro_signals={"macro_cycle_score": -0.6},
    )
    assert bull["asset_class_weights"]["equity"] > bear["asset_class_weights"]["equity"] + 30.0
    assert bear["kill_switch"]["triggered"] is True
    assert bear["asset_class_weights"]["equity"] <= 20.0
    # Prior snapshot in SQLite produces real weekly diff
    assert bull["rebalance_diff"]["has_prev_snapshot"] is True
    assert bull["rebalance_diff"]["add_count"] >= 1


def test_all_weather_inverse_volatility_responds_to_sigma(tmp_path: Path) -> None:
    db = _build_synthetic_lake(tmp_path)
    low_eq_vol = evaluate_mandate(
        "all_weather",
        db_path=db,
        live_quotes={
            "000300.SH": {"vol_60d_ann": 0.12},
            "CN_BOND_10Y": {"vol_60d_ann": 0.06},
            "GC.CMX": {"vol_60d_ann": 0.14},
        },
    )
    high_eq_vol = evaluate_mandate(
        "all_weather",
        db_path=db,
        live_quotes={
            "000300.SH": {"vol_60d_ann": 0.36},
            "CN_BOND_10Y": {"vol_60d_ann": 0.06},
            "GC.CMX": {"vol_60d_ann": 0.14},
        },
    )
    assert low_eq_vol["weights_map_pct"]["000300.SH"] > high_eq_vol["weights_map_pct"]["000300.SH"]
    assert "vol_60d_ann_pct" in high_eq_vol["formula_audit"]
    assert "inv_vol_raw" in high_eq_vol["formula_audit"]


def test_global_multi_asset_enforces_35pct_per_market_cap(tmp_path: Path) -> None:
    db = _build_synthetic_lake(tmp_path)
    skewed = evaluate_mandate(
        "global_multi_asset",
        db_path=db,
        live_quotes={
            "000300.SH": {"ret_60d_pct": -15.0, "vol_60d_ann": 0.25},
            "HSI.HK": {"ret_60d_pct": -12.0, "vol_60d_ann": 0.28},
            "IXIC.US": {"ret_60d_pct": 45.0, "vol_60d_ann": 0.10},
            "GC.CMX": {"ret_60d_pct": 18.0, "vol_60d_ann": 0.10},
            "CN_BOND_10Y": {"ret_60d_pct": 5.0, "vol_60d_ann": 0.05},
            "US_BOND_10Y": {"ret_60d_pct": 4.0, "vol_60d_ann": 0.06},
        },
    )
    per_mkt = skewed["formula_audit"]["per_market_weights_pct"]
    for mkt, w in per_mkt.items():
        if mkt != "CASH":
            assert w <= 35.0, f"Market {mkt} breached 35% cap: {w}%"
    assert round(sum(skewed["weights_map_pct"].values()), 1) == pytest.approx(100.0, abs=0.15)


def test_fixed_income_plus_locks_75_to_85_bond_gold_floor(tmp_path: Path) -> None:
    db = _build_synthetic_lake(tmp_path)
    for reg, soil, erp in (
        ("bull_main_wave", 85.0, 6.0),
        ("range_chop", 50.0, 4.0),
        ("bear_defensive", 20.0, 2.0),
    ):
        m = evaluate_mandate(
            "fixed_income_plus",
            db_path=db,
            market_context={
                "regime": reg,
                "soil_score": soil,
                "erp_spread": erp,
                "bubble_temp": 40.0,
            },
        )
        bg = m["asset_class_weights"]["bond"] + m["asset_class_weights"]["gold"]
        eq = m["asset_class_weights"]["equity"]
        assert 75.0 <= bg <= 85.0
        assert 15.0 <= eq <= 25.0
        # Dividend dominates equity sleeve
        assert m["weights_map_pct"]["000922.CSI"] > m["weights_map_pct"]["000300.SH"]


def test_equity_mixed_and_dividend_barbell_dynamics(tmp_path: Path) -> None:
    db = _build_synthetic_lake(tmp_path)
    em_bull = evaluate_mandate(
        "equity_mixed",
        db_path=db,
        market_context={"regime": "bull_main_wave", "soil_score": 80.0, "growth_vs_value_20d": 6.0},
    )
    em_bear = evaluate_mandate(
        "equity_mixed",
        db_path=db,
        market_context={
            "regime": "bear_defensive",
            "soil_score": 20.0,
            "growth_vs_value_20d": -6.0,
        },
    )
    assert 80.0 <= em_bull["asset_class_weights"]["equity"] <= 90.0
    assert em_bear["kill_switch"]["triggered"] is True
    assert em_bear["asset_class_weights"]["equity"] <= 50.0

    bb_normal = evaluate_mandate(
        "dividend_barbell",
        db_path=db,
        market_context={"regime": "range_chop", "soil_score": 52.0, "fan_speed": 55.0},
    )
    assert 40.0 <= bb_normal["formula_audit"]["left_wing_pct"] <= 60.0
    assert 20.0 <= bb_normal["formula_audit"]["right_wing_pct"] <= 40.0

    bb_fan = evaluate_mandate(
        "dividend_barbell",
        db_path=db,
        market_context={"regime": "range_chop", "soil_score": 52.0, "fan_speed": 82.0},
    )
    assert bb_fan["kill_switch"]["triggered"] is True
    assert bb_fan["formula_audit"]["right_wing_pct"] <= 20.5


def test_sector_rotation_top4_and_kill_switch_to_cash(tmp_path: Path) -> None:
    db = _build_synthetic_lake(tmp_path)
    healthy = evaluate_mandate(
        "sector_rotation",
        db_path=db,
        market_context={
            "regime": "rebound_rotation",
            "soil_score": 65.0,
            "fan_speed": 55.0,
            "bubble_temp": 45.0,
        },
    )
    assert healthy["kill_switch"]["triggered"] is False
    assert len(healthy["weights"]) == 4
    assert all(w["weight_pct"] == 25.0 for w in healthy["weights"])
    assert all(w["symbol"].endswith(".SI") for w in healthy["weights"])
    # High-crowding negative-trend 房地产 (801180.SI) must NOT be in Top 4
    assert "801180.SI" not in healthy["weights_map_pct"]

    # Hard Kill-Switch #1: fan >= 80
    ks_fan = evaluate_mandate(
        "sector_rotation",
        db_path=db,
        market_context={
            "regime": "rebound_rotation",
            "soil_score": 65.0,
            "fan_speed": 80.0,
            "bubble_temp": 45.0,
        },
    )
    assert ks_fan["kill_switch"]["triggered"] is True
    assert ks_fan["weights_map_pct"] == {"CASH_CNY": 100.0}

    # Hard Kill-Switch #2: bear_defensive
    ks_bear = evaluate_mandate(
        "sector_rotation",
        db_path=db,
        market_context={
            "regime": "bear_defensive",
            "soil_score": 22.0,
            "fan_speed": 40.0,
            "bubble_temp": 25.0,
        },
    )
    assert ks_bear["kill_switch"]["triggered"] is True
    assert ks_bear["weights_map_pct"] == {"CASH_CNY": 100.0}


def test_compute_rebalance_diff_and_holdings_deviation(tmp_path: Path) -> None:
    db = _build_synthetic_lake(tmp_path)
    diff = compute_rebalance_diff(
        {"000300.SH": 30.0, "CN_BOND_10Y": 50.0, "GC.CMX": 20.0},
        {"000300.SH": 40.0, "CN_BOND_10Y": 40.0, "GC.CMX": 20.0},
    )
    by_sym = {r["symbol"]: r for r in diff["items"]}
    assert by_sym["000300.SH"]["delta_pct"] == 10.0
    assert by_sym["000300.SH"]["action"] == "加仓"
    assert by_sym["CN_BOND_10Y"]["delta_pct"] == -10.0
    assert by_sym["CN_BOND_10Y"]["action"] == "减仓"
    assert by_sym["GC.CMX"]["action"] == "维持"
    assert diff["one_way_turnover_pct"] == 10.0

    # Holdings deviation with concentration warning (>40% in 通信)
    target = evaluate_mandate("equity_mixed", db_path=db)
    holdings = [
        {"symbol": "300308.SZ", "shares": 500, "current_price": 120.0},  # 60,000 (通信)
        {"symbol": "600941.SH", "shares": 200, "current_price": 100.0},  # 20,000 (通信)
        {"symbol": "511260.SH", "shares": 200, "current_price": 100.0},  # 20,000 (bond)
    ]
    dev = compute_holdings_deviation(holdings, target, db_path=db)
    assert dev["is_empty_portfolio"] is False
    assert dev["valuation_basis"] == "市值加权"
    assert dev["real_asset_weights"]["equity"] == 80.0
    assert dev["real_asset_weights"]["bond"] == 20.0
    assert any("通信" in w for w in dev["concentration_warnings"])

    # Empty holdings check
    empty_dev = compute_holdings_deviation([], target, db_path=db)
    assert empty_dev["is_empty_portfolio"] is True
    assert empty_dev["real_asset_weights"]["cash"] == 100.0


# ---------------------------------------------------------------------------
# Asset Diagnosis & Smart Router Tests
# ---------------------------------------------------------------------------


def test_classify_asset_query_smart_router(tmp_path: Path) -> None:
    db = _build_synthetic_lake(tmp_path)
    cases = [
        ("600519", ("stock", "600519.SH", "贵州茅台")),
        ("贵州茅台", ("stock", "600519.SH", "贵州茅台")),
        ("茅台", ("stock", "600519.SH", "贵州茅台")),
        ("000001", ("stock", "000001.SZ", "平安银行")),
        ("000001.SH", ("index", "000001.SH", "上证指数")),
        ("上证指数", ("index", "000001.SH", "上证指数")),
        ("000680", ("index", "000680.SH", "科创综指")),
        ("STAR_ALL", ("index", "000680.SH", "科创综指")),
        ("科创综指", ("index", "000680.SH", "科创综指")),
        ("恒生科技", ("index", "HSTECH.HK", "恒生科技")),
        ("纳斯达克", ("index", "IXIC.US", "纳斯达克")),
        ("HXC", ("index", "HXC.US", "纳斯达克金龙")),
        ("COMEX黄金", ("benchmark", "GC.CMX", "COMEX黄金")),
        ("10Y国债", ("benchmark", "CN_BOND_10Y", "10Y中国国债")),
        ("离岸人民币", ("benchmark", "USDCNH", "离岸人民币")),
        ("富时A50", ("benchmark", "FTSE_A50", "富时A50")),
        ("通信", ("sector", "801770.SI", "通信")),
        ("801770.SI", ("sector", "801770.SI", "通信")),
        ("食品饮料", ("sector", "801120.SI", "食品饮料")),
        ("半导体", ("sector", "801080.SI", "电子")),
    ]
    for query, expected in cases:
        assert classify_asset_query(query, db_path=db) == expected, f"Failed for {query!r}"

    assert classify_asset_query("", db_path=db)[0] == "unknown"
    assert classify_asset_query("绝对不存在乱码XYZ", db_path=db)[0] == "unknown"


def test_diagnose_native_index_full_payload_and_edge_cases(tmp_path: Path) -> None:
    db = _build_synthetic_lake(tmp_path)
    diag = diagnose_native_index(
        "科创综指",
        db_path=db,
        constituents=[
            {
                "symbol": "688981.SH",
                "name": "中芯国际",
                "weight_pct": 6.5,
                "close": 92.0,
                "pct_chg_1d": 2.1,
            }
        ],
    )
    assert diag["available"] is True
    assert diag["symbol"] == "000680.SH"
    assert diag["name"] == "科创综指"
    assert diag["theme"]["hex"] in VALID_SEMANTIC_HEX
    assert len(diag["kpis"]) == 4
    assert len(diag["price_ladder"]["cells"]) == 4
    assert diag["pe_ttm"] is not None and diag["pe_percentile"] is not None
    assert len(diag["series_60d"]) == 60
    assert len(diag["top_constituents"]) == 1
    assert "588000.SH" in diag["tracking_footnote"]
    for kpi in diag["kpis"]:
        assert "--" not in kpi["value"]
        assert "--" not in kpi["sub"]

    # Yield benchmark (falling yield -> bond bull)
    bond = diagnose_native_index("10Y国债", db_path=db)
    assert bond["available"] is True
    assert bond["is_yield"] is True
    assert bond["symbol"] == "CN_BOND_10Y"
    assert len(bond["series_60d"]) == 60

    # Live-quote-only benchmark (USDCNH not in SQLite) should not falsely flag overstretched
    fx = diagnose_native_index(
        "离岸人民币",
        db_path=db,
        live_quote={"price": 7.245, "change_pct": -0.12, "as_of": "2026-12-18"},
    )
    assert fx["available"] is True
    assert fx["symbol"] == "USDCNH"
    assert fx["theme"]["tier"] != "warning_overheat"


def test_diagnose_sw1_sector_excludes_st_and_vetoed_leaders(tmp_path: Path) -> None:
    db = _build_synthetic_lake(tmp_path)
    sec = diagnose_sw1_sector("通信", db_path=db)
    assert sec["available"] is True
    assert sec["index_code"] == "801770.SI"
    assert sec["sector_name"] == "通信"
    assert sec["ret_20d_pct"] > 0
    assert sec["ret_60d_pct"] > 0
    assert sec["crowding_score"] == pytest.approx(0.2, abs=0.05)
    assert sec["cycle_stage"] in {
        "景气主升期",
        "过热拥挤期",
        "左侧筑底修复期",
        "震荡轮动期",
        "弱势磨底期",
        "下行出清期",
    }
    assert sec["theme"]["hex"] in VALID_SEMANTIC_HEX
    assert len(sec["kpis"]) == 4
    assert len(sec["series_60d"]) == 60
    assert "core_drivers" in sec["cycle_playbook"]

    leader_syms = [x["symbol"] for x in sec["top_leaders"]]
    assert len(leader_syms) == 4  # 6 stocks in 通信 minus 1 vetoed minus 1 ST = 4 clean leaders
    assert "300999.SZ" not in leader_syms  # vetoed excluded
    assert "002999.SZ" not in leader_syms  # ST excluded
    assert "300308.SZ" in leader_syms


def test_evaluate_mixed_watchlist_and_empty_state(tmp_path: Path) -> None:
    db = _build_synthetic_lake(tmp_path)

    # Empty watchlist returns 3 quick-add suggestions
    empty = evaluate_mixed_watchlist([], db_path=db)
    assert empty["is_empty"] is True
    assert len(empty["quick_add_suggestions"]) == 3
    assert {s["symbol"] for s in empty["quick_add_suggestions"]} == {
        "000680.SH",
        "HSTECH.HK",
        "IXIC.US",
    }

    # Mixed stock + vetoed stock + index + benchmark + sector
    wl = evaluate_mixed_watchlist(
        [
            {"symbol": "600519.SH", "target_buy_price": 1700.0, "note": "核心消费"},
            {
                "symbol": "300999.SZ",
                "target_buy_price": 999.0,
            },  # vetoed -> must NOT trigger buy zone!
            {"symbol": "000680.SH"},
            {"symbol": "GC.CMX"},
            {"symbol": "通信"},
        ],
        db_path=db,
        live_quotes={
            "600519.SH": {"price": 1650.0, "change_pct": -1.25, "as_of": "2026-12-18"},
            "GC.CMX": {"price": 2700.0, "change_pct": 0.65, "as_of": "2026-12-18"},
        },
    )
    assert wl["is_empty"] is False
    assert wl["total_count"] == 5
    assert wl["counts_by_type"] == {"stock": 2, "index": 1, "benchmark": 1, "sector": 1}

    by_sym = {x["symbol"]: x for x in wl["items"]}
    assert by_sym["600519.SH"]["is_live"] is True
    assert by_sym["600519.SH"]["price"] == 1650.0
    assert by_sym["600519.SH"]["buy_zone_triggered"] is True
    assert by_sym["300999.SZ"]["is_vetoed"] is True
    assert by_sym["300999.SZ"]["buy_zone_triggered"] is False
    assert by_sym["000680.SH"]["asset_type"] == "index"
    assert by_sym["GC.CMX"]["asset_type"] == "benchmark"
    assert by_sym["801770.SI"]["asset_type"] == "sector"
