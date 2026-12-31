"""Comprehensive tests for Track A / M1 (V2-0.1 ~ V2-0.4):
- Unified Option-A schema (19 standard entity + 6 extended + 6 governance + dq_quarantine)
- Canonical symbol normalization & 5-tier PIT taxonomy
- Dynamic QFQ/HFQ adjustment parity (< 1e-8) without historical bar mutation
- DQ Firewall 6 hard validation gates + quarantine + trading_calendar sync_gaps reconciliation
- Lossless V1 -> V2 atomic migration & backward-compatible pit_research_bridge views
- DataHub LocalDataReader read-through (historical ms hit, gap-only upstream stitch, get_stock_quote & refresh=True bypass)
- Incremental refresh + F9 API / DataHub / /mcp/harness same-contract verification
"""

from __future__ import annotations

import asyncio
import sqlite3
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pandas as pd
import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from app.research_web.asset_routes import router as asset_router
from app.research_web.datahub import DataHub
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.providers import Result
from app.research_web.local_store.reader import LocalDataReader
from app.research_web.mcp_facade.pit_research_bridge import (
    pit_allocate,
    pit_diagnose_stock,
    pit_query_stock_waves,
)
from app.research_web.mcp_facade.pit_routes import router as pit_router
from app.research_web.multiuser.accounts import AccountStore
from app.research_web.multiuser.gateway import create_gateway
from app.research_web.multiuser.runtime import Backend
from app.research_web.store import Store
from research_engine.ingest.dq_firewall import (
    persist_quarantine,
    reconcile_calendar_gaps,
    validate_adjustment_factors_batch,
    validate_daily_bars_batch,
    validate_financials_pit_batch,
    validate_macro_series_pit_batch,
)
from research_engine.ingest.lake_store import (
    DQ_TABLES,
    EXTENDED_ENTITY_TABLES,
    GOVERNANCE_TABLES,
    STANDARD_ENTITY_TABLES,
    VALID_PIT_BASES,
    apply_dynamic_adjustment,
    connect_research,
    ensure_databases,
    normalize_canonical_symbol,
    resolve_sync_gap,
    validate_pit_basis,
)
from research_engine.ingest.migrate_v2_lake import migrate_v1_lake_to_v2

ORIGIN = "http://localhost"


class _StubPool:
    def __init__(self, running: dict[str, Backend]):
        self.running = running

    async def backend_for(self, user_id: str) -> Backend:
        return self.running[user_id]

    async def backend_for_readonly(self, user_id: str) -> Backend:
        return self.running[user_id]

    async def stop(self, user_id: str) -> None:
        return None

    async def close(self) -> None:
        return None


def test_v2_schema_19_entity_6_governance_dq_and_canonical_symbols(tmp_path: Path) -> None:
    db = tmp_path / "lake" / "research.sqlite3"
    kdb = tmp_path / "knowledge" / "knowledge.sqlite3"
    ensure_databases(db_path=db, knowledge_path=kdb)

    assert len(STANDARD_ENTITY_TABLES) == 19
    assert len(EXTENDED_ENTITY_TABLES) == 6
    assert len(GOVERNANCE_TABLES) == 6
    assert DQ_TABLES == ("dq_quarantine",)

    with connect_research(db_path=db, readonly=True) as conn:
        tables = {
            r[0]
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()
        }
        for t in STANDARD_ENTITY_TABLES + EXTENDED_ENTITY_TABLES + GOVERNANCE_TABLES + DQ_TABLES:
            assert t in tables, f"missing_table:{t}"

        # bars_daily_raw MUST NOT embed adj_factor or close_qfq
        bar_cols = {r[1] for r in conn.execute("PRAGMA table_info(bars_daily_raw)").fetchall()}
        assert "adj_factor" not in bar_cols
        assert "close_qfq" not in bar_cols
        assert {
            "symbol",
            "trade_date",
            "open",
            "high",
            "low",
            "close",
            "volume",
            "amount",
        } <= bar_cols

        # data_catalog is seeded for all 19 + 6 + 6 + 1 = 32 governed tables
        cat_rows = {
            r[0]: r[1]
            for r in conn.execute("SELECT table_name, datahub_domain FROM data_catalog").fetchall()
        }
        assert len(cat_rows) == 32
        assert len(set(cat_rows.values())) == 10

    # Canonical symbol normalization
    assert normalize_canonical_symbol("000001") == "000001.SZ"
    assert normalize_canonical_symbol("sh.600519") == "600519.SH"
    assert normalize_canonical_symbol("bj920000") == "920000.BJ"
    assert normalize_canonical_symbol("700.hk") == "00700.HK"
    assert normalize_canonical_symbol("aapl.us") == "AAPL.US"
    assert normalize_canonical_symbol("801010.si") == "801010.SI"
    assert normalize_canonical_symbol("au0.fut") == "AU0.FUT"

    # 5-tier PIT basis enforcement
    assert len(VALID_PIT_BASES) == 5
    for b in VALID_PIT_BASES:
        assert validate_pit_basis(b) == b
    with pytest.raises(ValueError, match="invalid_pit_basis"):
        validate_pit_basis("guessed_timestamp")


def test_dynamic_qfq_hfq_adjustment_parity_under_1e_8() -> None:
    # Two ex-div events: 2025-06-20 (factor step 0.8 -> 0.9) and 2026-06-20 (0.9 -> 1.0)
    bars = pd.DataFrame(
        [
            {
                "symbol": "600519.SH",
                "trade_date": "2025-06-19",
                "open": 100.0,
                "high": 102.0,
                "low": 99.0,
                "close": 100.0,
                "preclose": 99.5,
                "volume": 1000.0,
                "amount": 100000.0,
            },
            {
                "symbol": "600519.SH",
                "trade_date": "2025-06-20",
                "open": 88.8,
                "high": 90.0,
                "low": 88.0,
                "close": 88.88888889,
                "preclose": 88.88888889,
                "volume": 1200.0,
                "amount": 106666.0,
            },
            {
                "symbol": "600519.SH",
                "trade_date": "2026-06-19",
                "open": 110.0,
                "high": 112.0,
                "low": 109.0,
                "close": 111.11111111,
                "preclose": 110.0,
                "volume": 1100.0,
                "amount": 122222.0,
            },
            {
                "symbol": "600519.SH",
                "trade_date": "2026-06-20",
                "open": 99.0,
                "high": 101.0,
                "low": 98.5,
                "close": 100.0,
                "preclose": 100.0,
                "volume": 1500.0,
                "amount": 150000.0,
            },
        ]
    )
    factors = pd.DataFrame(
        [
            {"trade_date": "2025-06-19", "adj_factor": 0.80, "cum_factor": 1.000},
            {"trade_date": "2025-06-20", "adj_factor": 0.90, "cum_factor": 1.125},
            {"trade_date": "2026-06-20", "adj_factor": 1.00, "cum_factor": 1.250},
        ]
    )

    qfq = apply_dynamic_adjustment(bars, factors, adjust="qfq")
    expected_qfq = [80.0, 80.0, 100.0, 100.0]
    for got, exp in zip(qfq["close"].tolist(), expected_qfq, strict=True):
        assert abs(got - exp) < 1e-8
    # Volume & amount remain raw unadjusted
    assert qfq["volume"].tolist() == [1000.0, 1200.0, 1100.0, 1500.0]
    assert qfq["amount"].tolist() == [100000.0, 106666.0, 122222.0, 150000.0]

    # Historical PIT QFQ anchored at 2025-06-20 (before 2026-06-20 ex-div!)
    qfq_pit = apply_dynamic_adjustment(
        bars.iloc[:2], factors.iloc[:2], adjust="qfq", as_of="2025-06-20"
    )
    assert abs(qfq_pit.iloc[0]["close"] - (100.0 * (1.0 / 1.125))) < 1e-8
    assert abs(qfq_pit.iloc[1]["close"] - 88.88888889) < 1e-8

    # Dynamic HFQ anchored at listing (cum_factor)
    hfq = apply_dynamic_adjustment(bars, factors, adjust="hfq")
    assert abs(hfq.iloc[0]["close"] - 100.0) < 1e-8
    assert abs(hfq.iloc[3]["close"] - 125.0) < 1e-8


def test_dq_firewall_all_6_hard_rules_and_quarantine(tmp_path: Path) -> None:
    db = tmp_path / "lake" / "research.sqlite3"
    ensure_databases(db_path=db, knowledge_path=tmp_path / "knowledge" / "k.sqlite3")
    ref_today = date(2026, 12, 13)

    # DQ1 (price/volume) + DQ3 (board limits) + DQ6 (dup PK)
    bars_res = validate_daily_bars_batch(
        [
            # Valid MAIN (+9.9%)
            {
                "symbol": "600519.SH",
                "trade_date": "2026-12-11",
                "asset_type": "stock",
                "open": 1500,
                "high": 1650,
                "low": 1495,
                "close": 1648,
                "preclose": 1500,
                "pct_chg": 9.87,
                "volume": 1000,
                "amount": 1.6e6,
            },
            # DQ1: negative price
            {
                "symbol": "600519.SH",
                "trade_date": "2026-12-10",
                "asset_type": "stock",
                "open": -1,
                "high": 1500,
                "low": 1490,
                "close": 1500,
                "volume": 100,
                "amount": 1e5,
            },
            # DQ1: low > high
            {
                "symbol": "600519.SH",
                "trade_date": "2026-12-09",
                "asset_type": "stock",
                "open": 1500,
                "high": 1490,
                "low": 1510,
                "close": 1500,
                "volume": 100,
                "amount": 1e5,
            },
            # DQ1: negative volume
            {
                "symbol": "600519.SH",
                "trade_date": "2026-12-08",
                "asset_type": "stock",
                "open": 1500,
                "high": 1510,
                "low": 1490,
                "close": 1505,
                "volume": -5,
                "amount": 1e5,
            },
            # DQ3: MAIN +18% breach
            {
                "symbol": "000001.SZ",
                "trade_date": "2026-12-11",
                "asset_type": "stock",
                "open": 10,
                "high": 11.8,
                "low": 10,
                "close": 11.8,
                "preclose": 10,
                "pct_chg": 18.0,
                "volume": 1000,
                "amount": 1.1e4,
            },
            # DQ3: ST +8% breach
            {
                "symbol": "000004.SZ",
                "trade_date": "2026-12-11",
                "asset_type": "stock",
                "open": 10,
                "high": 10.8,
                "low": 10,
                "close": 10.8,
                "preclose": 10,
                "pct_chg": 8.0,
                "is_st": 1,
                "volume": 1000,
                "amount": 1e4,
            },
            # Valid ChiNext +19.8% and BJ +29.5%
            {
                "symbol": "300308.SZ",
                "trade_date": "2026-12-11",
                "asset_type": "stock",
                "open": 100,
                "high": 119.8,
                "low": 99,
                "close": 119.8,
                "preclose": 100,
                "pct_chg": 19.8,
                "volume": 1000,
                "amount": 1e5,
            },
            {
                "symbol": "920000.BJ",
                "trade_date": "2026-12-11",
                "asset_type": "stock",
                "open": 10,
                "high": 12.95,
                "low": 10,
                "close": 12.95,
                "preclose": 10,
                "pct_chg": 29.5,
                "volume": 1000,
                "amount": 1.2e4,
            },
            # DQ6: duplicate PK for 600519.SH on 2026-12-11
            {
                "symbol": "600519.SH",
                "trade_date": "2026-12-11",
                "asset_type": "stock",
                "open": 1500,
                "high": 1650,
                "low": 1495,
                "close": 1648,
                "preclose": 1500,
                "pct_chg": 9.87,
                "volume": 1000,
                "amount": 1.6e6,
            },
        ],
        board_map={
            "600519.SH": "MAIN",
            "000001.SZ": "MAIN",
            "000004.SZ": "ST",
            "300308.SZ": "CHINEXT",
            "920000.BJ": "BJ",
        },
        today=ref_today,
    )
    assert len(bars_res.accepted) == 3
    assert bars_res.duplicate_pks == 1
    assert {v.rule_id for v in bars_res.violations} == {
        "DQ1_PRICE_VOLUME",
        "DQ3_LIMIT_BREACH",
        "DQ6_PK_CALENDAR",
    }

    # DQ2: non-ex-div jump rejected, ex-div jump accepted
    adj_res = validate_adjustment_factors_batch(
        [
            {
                "symbol": "600519.SH",
                "trade_date": "2026-06-18",
                "adj_factor": 0.95,
                "cum_factor": 1.0,
                "ex_div_date": None,
            },
            {
                "symbol": "600519.SH",
                "trade_date": "2026-06-19",
                "adj_factor": 1.05,
                "cum_factor": 1.105,
                "ex_div_date": None,
            },  # 10.5% jump without ex_div -> REJECT
            {
                "symbol": "600519.SH",
                "trade_date": "2026-06-20",
                "adj_factor": 1.00,
                "cum_factor": 1.0526,
                "ex_div_date": "2026-06-20",
            },  # valid ex_div -> ACCEPT
        ]
    )
    assert len(adj_res.accepted) == 2
    assert [v.rule_id for v in adj_res.violations] == ["DQ2_ADJ_JUMP"]

    # DQ4: financial >100x scale jump & PIT lookahead rejected
    fin_res = validate_financials_pit_batch(
        [
            {
                "symbol": "600519.SH",
                "business_date": "2026-06-30",
                "available_at": "2026-08-10",
                "report_type": "profit",
                "net_profit": 4.2e10,
            },
            {
                "symbol": "600519.SH",
                "business_date": "2026-09-30",
                "available_at": "2026-10-25",
                "report_type": "profit",
                "net_profit": 6.0e6,
            },  # wan-yuan mix-up -> REJECT
            {
                "symbol": "000001.SZ",
                "business_date": "2026-09-30",
                "available_at": "2026-09-15",
                "report_type": "profit",
                "net_profit": 3.0e10,
            },  # lookahead -> REJECT
            {
                "symbol": "600519.SH",
                "business_date": "2026-09-30",
                "available_at": "2026-10-26",
                "report_type": "profit",
                "net_profit": 6.1e10,
            },  # valid -> ACCEPT
        ],
        today=ref_today,
    )
    assert len(fin_res.accepted) == 2
    assert [v.rule_id for v in fin_res.violations] == ["DQ4_FIN_SCALE_PIT", "DQ4_FIN_SCALE_PIT"]

    # DQ5: monthly macro official publication lag guard
    macro_res = validate_macro_series_pit_batch(
        [
            {
                "series_id": "CN_CPI_YOY",
                "business_date": "2026-10-28",
                "available_at": "2026-10-28",
                "frequency": "monthly",
                "value": 0.3,
            },  # same month -> REJECT
            {
                "series_id": "CN_CPI_YOY",
                "business_date": "2026-10-28",
                "available_at": "2026-11-10",
                "frequency": "monthly",
                "value": 0.3,
            },  # next month -> ACCEPT
        ],
        today=ref_today,
    )
    assert len(macro_res.accepted) == 1
    assert [v.rule_id for v in macro_res.violations] == ["DQ5_MACRO_LAG"]

    # Persist all violations into dq_quarantine & reconcile calendar gaps into sync_gaps
    with connect_research(db_path=db) as conn:
        q_count = persist_quarantine(
            conn,
            bars_res.violations + adj_res.violations + fin_res.violations + macro_res.violations,
            run_id="test_dq_run",
        )
        assert q_count == 10
        conn.executemany(
            "INSERT INTO trading_calendar (market, trade_date, is_trading_day, source) VALUES ('CN', ?, 1, 'test')",
            [("2026-12-09",), ("2026-12-10",), ("2026-12-11",)],
        )
        conn.execute("""
            INSERT INTO bars_daily_raw
            (symbol, trade_date, asset_type, open, high, low, close, available_at, pit_basis, source)
            VALUES ('600519.SH', '2026-12-09', 'stock', 1500, 1510, 1490, 1505, '2026-12-09', 'vendor_native', 'baostock'),
                   ('600519.SH', '2026-12-11', 'stock', 1505, 1520, 1500, 1515, '2026-12-11', 'vendor_native', 'baostock')
            """)
        gap_out = reconcile_calendar_gaps(
            conn,
            symbols=["600519.SH"],
            start_date="2026-12-09",
            end_date="2026-12-11",
            run_id="test_dq_run",
        )
        assert gap_out["gaps_detected"] == 1
        assert gap_out["gaps_by_symbol"] == {"600519.SH": ["2026-12-10"]}
        resolved = resolve_sync_gap(
            conn,
            dataset_key="bars_daily_raw",
            symbol="600519.SH",
            missing_date="2026-12-10",
        )
        assert resolved == 1


def test_v1_to_v2_lossless_migration_and_bridge_compat(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "mini_v1_lake"
    (root / "lake").mkdir(parents=True)
    (root / "knowledge").mkdir(parents=True)
    db = root / "lake" / "research.sqlite3"
    conn = sqlite3.connect(db)
    conn.executescript("""
        CREATE TABLE stock_universe (symbol TEXT PRIMARY KEY, code TEXT, name TEXT, exchange TEXT, board_type TEXT, sector_sw1 TEXT, tag TEXT, is_golden_50 INT, as_of_date TEXT, source TEXT);
        CREATE TABLE stock_daily_bars (symbol TEXT, trade_date TEXT, available_at TEXT, open REAL, high REAL, low REAL, close REAL, preclose REAL, volume REAL, amount REAL, turnover_rate_pct REAL, pct_chg REAL, pe_ttm REAL, pb_mrq REAL, ps_ttm REAL, is_st INT, adj_factor REAL, close_qfq REAL, source TEXT, PRIMARY KEY(symbol, trade_date));
        CREATE TABLE index_daily_bars (symbol TEXT, name TEXT, kind TEXT, trade_date TEXT, available_at TEXT, open REAL, high REAL, low REAL, close REAL, volume REAL, amount REAL, pct_chg REAL, source TEXT, PRIMARY KEY(symbol, trade_date));
        CREATE TABLE macro_series_pit (series_id TEXT, business_date TEXT, available_at TEXT, value REAL, extra_json TEXT, source TEXT, PRIMARY KEY(series_id, business_date));
        CREATE TABLE financials_pit (symbol TEXT, stat_date TEXT, available_at TEXT, report_type TEXT, roe_avg REAL, net_profit REAL, np_margin REAL, gp_margin REAL, eps_ttm REAL, yoy_ni REAL, yoy_equity REAL, cash_div_ps REAL, forecast_type TEXT, forecast_chg_up REAL, forecast_chg_down REAL, raw_json TEXT, source TEXT);
        CREATE TABLE holder_count_pit (symbol TEXT, stat_date TEXT, available_at TEXT, holder_count REAL, holder_chg_pct REAL, avg_shares REAL, source TEXT);
        CREATE TABLE dragon_tiger_pit (symbol TEXT, trade_date TEXT, available_at TEXT, name TEXT, close REAL, pct_chg REAL, net_buy REAL, buy_amt REAL, sell_amt REAL, lhb_amt REAL, mkt_amt REAL, net_buy_ratio REAL, turnover_pct REAL, float_mktcap REAL, reason TEXT, interpretation TEXT, source TEXT);
        CREATE TABLE market_regime_daily (trade_date TEXT PRIMARY KEY, available_at TEXT, regime_label TEXT, trend_score REAL, breadth_up_ratio REAL, pct_above_ma20 REAL, pct_above_ma60 REAL, limit_up_count INT, limit_down_count INT, sentiment_phase TEXT, fan_rotation_speed REAL, bubble_temp_score REAL, erp_spread REAL, growth_vs_value_20d REAL, large_vs_small_20d REAL, details_json TEXT);
        CREATE TABLE waves_dual_level (wave_id TEXT PRIMARY KEY, symbol TEXT, board_type TEXT, level TEXT, direction TEXT, t_start TEXT, t_end TEXT, trading_days INT, start_price REAL, end_price REAL, ret_total REAL, ret_market_beta REAL, ret_industry_beta REAL, ret_alpha REAL, max_drawdown_in_wave REAL, regime_at_start TEXT, era_id TEXT, dominant_drivers_json TEXT, capital_type TEXT, is_signal_led INT, pre_start_pit_json TEXT, mid_pit_json TEXT, turn_pit_json TEXT, confidence REAL);
        CREATE TABLE pattern_events_pit (event_id TEXT PRIMARY KEY, symbol TEXT, board_type TEXT, trade_date TEXT, available_at TEXT, pattern_id TEXT, category TEXT, direction TEXT, regime_at_signal TEXT, ret_5d REAL, ret_10d REAL, ret_20d REAL, ret_60d REAL, ret_120d REAL, max_up_60d REAL, max_dd_60d REAL, barrier_outcome TEXT, days_to_outcome INT, chip_profit_frac REAL, chip_conc90 REAL, vol_ratio_20d REAL, pe_pct_rank REAL, details_json TEXT);
        CREATE TABLE pattern_probability_cards (pattern_id TEXT PRIMARY KEY, pattern_name TEXT, category TEXT, direction TEXT, sample_count INT, stock_count INT, era_span TEXT, win_rate_5d REAL, win_rate_20d REAL, win_rate_60d REAL, avg_ret_20d REAL, median_ret_20d REAL, avg_ret_60d REAL, median_ret_60d REAL, barrier_success_prob REAL, barrier_fail_prob REAL, barrier_dissipation_prob REAL, payoff_ratio REAL, expectancy REAL, oos_is_win_rate REAL, oos_out_win_rate REAL, oos_stability_pass INT, regime_matrix_json TEXT, board_matrix_json TEXT, seven_dim_lift_json TEXT, updated_at TEXT);
        CREATE TABLE sync_watermarks (dataset_key TEXT PRIMARY KEY, last_date TEXT, row_count INT, status TEXT, updated_at TEXT, detail TEXT);
        INSERT INTO stock_universe VALUES ('300308.SZ','300308','中际旭创','SZ','CHINEXT','通信','AI光模块',1,'2026-12-11','test');
        INSERT INTO market_regime_daily VALUES ('2026-12-11','2026-12-11','bull',72.0,0.6,0.65,0.62,80,5,'ferment',55.0,45.0,3.2,4.1,1.0,'{}');
        INSERT INTO dragon_tiger_pit VALUES ('300308.SZ','2026-12-11','2026-12-11','中际旭创',210.0,5.0,1e8,2e8,1e8,3e8,1e9,0.1,3.2,2e11,'日涨幅偏离值达7%','机构净买','akshare_em_lhb');
        INSERT INTO financials_pit VALUES ('300308.SZ','2026-09-30','2026-10-25','profit',0.36,4e9,0.22,0.34,4.2,NULL,NULL,NULL,NULL,NULL,NULL,'{}','baostock');
        INSERT INTO holder_count_pit VALUES ('300308.SZ','2026-09-30','2026-10-25',85000,-6.0,12000,'akshare_em');
        INSERT INTO macro_series_pit VALUES ('CN_CPI_YOY','2026-10-28','2026-11-15',0.4,NULL,'akshare_macro');
        INSERT INTO waves_dual_level VALUES ('300308.SZ:trend:up:2026-10-01:2026-12-11','300308.SZ','CHINEXT','trend','up','2026-10-01','2026-12-11',50,150.0,210.0,0.4,0.1,0.2,0.2,-0.05,'bull','2024_2026','["戴维斯双击"]','institution_trend',1,'{}','{}','{}',0.85);
    """)
    for i in range(65):
        day = (
            f"2026-10-{(i % 28) + 1:02d}"
            if i < 28
            else (f"2026-11-{(i % 28) + 1:02d}" if i < 56 else f"2026-12-{i - 53:02d}")
        )
        af = 0.85 if i < 30 else 1.0
        px = 150.0 + i * 0.9
        conn.execute(
            "INSERT INTO stock_daily_bars VALUES ('300308.SZ',?,?,?,?,?,?,?,100000,1e8,2.1,0.5,22.0,5.2,6.1,0,?,?,'baostock')",
            (day, day, px, px + 1, px - 1, px, px - 0.5, af, px * af),
        )
        conn.execute(
            "INSERT INTO index_daily_bars VALUES ('518880.SH','黄金ETF','etf',?,?,5.0,5.1,4.9,?,1000,5000,0.1,'akshare_sina_etf')",
            (day, day, 5.0 + i * 0.01),
        )
    conn.commit()
    conn.close()

    receipt = migrate_v1_lake_to_v2(
        lake_root=root,
        export_parquet=False,
        require_workdisk=False,
    )
    assert receipt["status"] == "succeeded"
    assert receipt["dst_counts"]["bars_daily_raw_stock"] == 65
    assert receipt["dst_counts"]["adjustment_factors"] == 2
    assert receipt["dst_counts"]["flow_margin_pit_lhb"] == 1
    assert receipt["qfq_parity"]["passed"] is True
    assert receipt["qfq_parity"]["max_abs_err"] < 1e-8
    assert Path(receipt["swap"]["rollback_snapshot"]).is_file()

    # Live pit_research_bridge.py MUST seamlessly read the migrated V2 DB via compat views!
    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(root))
    alloc = pit_allocate()
    assert alloc["available"] is True and alloc["market_state"]["regime"] == "bull"
    diag = pit_diagnose_stock("300308.SZ")
    assert diag["available"] is True and diag["found"] is True
    assert diag["key_pit_metrics"]["latest_pit_roe_pct"] == 36.0
    waves = pit_query_stock_waves("300308.SZ")
    assert waves["total_waves"] == 1


def test_datahub_local_reader_readthrough_gap_stitch_and_quote_bypass(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lake_root = tmp_path / "opt_a_lake"
    db = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db, knowledge_path=lake_root / "knowledge" / "k.sqlite3")

    with connect_research(db_path=db) as conn:
        conn.executemany(
            "INSERT INTO trading_calendar (market, trade_date, is_trading_day, source) VALUES ('CN', ?, 1, 'test')",
            [
                ("2026-12-08",),
                ("2026-12-09",),
                ("2026-12-10",),
                ("2026-12-11",),
                ("2026-12-14",),
            ],
        )
        # Seed 3 historical days (Dec 8, 9, 10) in bars_daily_raw; Dec 11 is MISSING (gap/today)!
        conn.executemany(
            """
            INSERT INTO bars_daily_raw
            (symbol, trade_date, asset_type, open, high, low, close, preclose, volume, amount,
             turnover_rate_pct, pct_chg, available_at, pit_basis, source)
            VALUES (?, ?, 'stock', ?, ?, ?, ?, ?, 100000, 1.5e8, 0.5, 0.5, ?, 'vendor_native', 'baostock')
            """,
            [
                ("600519.SH", "2026-12-08", 1500.0, 1510.0, 1495.0, 1505.0, 1500.0, "2026-12-08"),
                ("600519.SH", "2026-12-09", 1505.0, 1520.0, 1500.0, 1515.0, 1505.0, "2026-12-09"),
                ("600519.SH", "2026-12-10", 1515.0, 1530.0, 1510.0, 1525.0, 1515.0, "2026-12-10"),
            ],
        )
        conn.executemany(
            """
            INSERT INTO adjustment_factors
            (symbol, trade_date, adj_factor, cum_factor, ex_div_date, factor_contract, available_at, pit_basis, source)
            VALUES (?, ?, ?, ?, ?, 'baostock_fore_v1', ?, 'vendor_native', 'baostock')
            """,
            [
                ("600519.SH", "2026-12-08", 0.90, 1.0, None, "2026-12-08"),
                ("600519.SH", "2026-12-09", 1.00, 1.0 / 0.90, "2026-12-09", "2026-12-09"),
            ],
        )

    reader = LocalDataReader(
        root=tmp_path / "unused_store",
        lake_root=lake_root,
        enabled=True,
        require_workdisk=False,
        clock=lambda: datetime(2026, 12, 11, 8, 0, tzinfo=UTC),
    )

    store = Store(tmp_path / "app-data")
    sid = store.create("fingpt", "v2-readthrough")["id"]
    hub = DataHub(store, local_reader=reader)
    upstream_calls: list[dict[str, Any]] = []

    async def fake_fetch(
        _sid: str,
        query_obj: Any,
        _configuration: str | None = None,
        *,
        business_query: Any = None,
        deadline: float | None = None,
    ) -> Result:
        q_eff = business_query if business_query is not None else query_obj
        params = dict(
            getattr(q_eff, "parameters", None) or getattr(query_obj, "parameters", None) or {}
        )
        cap = getattr(q_eff, "capability", getattr(query_obj, "capability", ""))
        upstream_calls.append({"capability": cap, "params": params})
        if cap == "market_snapshot":
            return Result(
                rows=[{"asset": "600519.SH", "price": 1542.0, "change_pct": 1.11}],
                raw=[b'{"asset":"600519.SH","price":1542.0}'],
                source_url="mock://live-quote",
                status="snapshot",
                provider_id="akshare",
            )
        # Return only the requested gap date (2026-12-11)
        return Result(
            rows=[
                {
                    "asset": "600519.SH",
                    "date": "2026-12-11",
                    "open": 1525.0,
                    "high": 1545.0,
                    "low": 1520.0,
                    "close": 1540.0,
                    "volume": 120000.0,
                    "turnover": 1.84e8,
                    "adjustment": params.get("adjustment", "none"),
                }
            ],
            raw=[b'{"date":"2026-12-11","close":1540.0}'],
            source_url="mock://baostock-gap",
            status="complete",
            provider_id="baostock",
        )

    monkeypatch.setattr(hub, "_fetch_with_execution_health", fake_fetch)

    # 1. Historical complete window (Dec 8..10) -> 0 upstream calls, direct local ms hit + dynamic QFQ!
    res_hist = asyncio.run(
        hub.query(
            sid,
            "call-hist-qfq",
            BusinessQuery(
                capability="market_bars",
                source="auto",
                parameters={
                    "asset": "600519.SH",
                    "asset_type": "stock",
                    "frequency": "daily",
                    "adjustment": "qfq",
                    "start_date": "2026-12-08",
                    "end_date": "2026-12-10",
                },
            ),
        )
    )
    assert len(upstream_calls) == 0
    assert res_hist["row_count"] == 3
    assert res_hist["provider_metadata"]["unified_lake_hit"] is True
    hist_rows = hub.rows(sid, res_hist["dataset_id"], 0, 10)["items"]
    assert abs(hist_rows[0]["close"] - 1505.0 * 0.90) < 1e-8
    assert abs(hist_rows[1]["close"] - 1515.0) < 1e-8

    # 2. Historical + today/gap window (Dec 8..11) -> fetches ONLY Dec 11 upstream and stitches!
    res_stitch = asyncio.run(
        hub.query(
            sid,
            "call-gap-stitch",
            BusinessQuery(
                capability="market_bars",
                source="baostock",
                parameters={
                    "asset": "600519.SH",
                    "asset_type": "stock",
                    "frequency": "daily",
                    "adjustment": "none",
                    "start_date": "2026-12-08",
                    "end_date": "2026-12-11",
                },
            ),
        )
    )
    assert len(upstream_calls) == 1
    assert upstream_calls[0]["params"]["start_date"] == "2026-12-11"
    assert upstream_calls[0]["params"]["end_date"] == "2026-12-11"
    assert res_stitch["row_count"] == 4
    assert res_stitch["provider_metadata"]["local_store_stitched"] is True
    assert res_stitch["provider_metadata"]["local_store_gap_ranges"] == [
        ["2026-12-11", "2026-12-11"]
    ]
    stitched_rows = hub.rows(sid, res_stitch["dataset_id"], 0, 10)["items"]
    assert [r["date"] for r in stitched_rows] == [
        "2026-12-08",
        "2026-12-09",
        "2026-12-10",
        "2026-12-11",
    ]
    assert stitched_rows[-1]["close"] == 1540.0

    # 3. refresh=True MUST bypass LocalDataReader and hit upstream directly
    upstream_calls.clear()
    asyncio.run(
        hub.query(
            sid,
            "call-force-refresh",
            BusinessQuery(
                capability="market_bars",
                source="baostock",
                refresh=True,
                parameters={
                    "asset": "600519.SH",
                    "asset_type": "stock",
                    "frequency": "daily",
                    "adjustment": "none",
                    "start_date": "2026-12-08",
                    "end_date": "2026-12-10",
                },
            ),
        )
    )
    assert len(upstream_calls) == 1
    assert upstream_calls[0]["params"]["start_date"] == "2026-12-08"

    # 4. get_stock_quote MUST bypass LocalDataReader and hit upstream directly
    upstream_calls.clear()
    quote_plan = reader.plan_read_through(
        BusinessQuery(
            capability="market_snapshot",
            parameters={"assets": ["600519.SH"]},
        )
    )
    assert quote_plan is None
    res_quote = asyncio.run(
        hub.execute_tool(
            sid,
            "call-live-quote",
            "get_stock_quote",
            {"assets": ["600519.SH"]},
        )
    )
    assert len(upstream_calls) == 1
    assert res_quote["row_count"] == 1


def test_f9_api_and_mcp_harness_same_contract_on_v2_lake(
    pit_offline: None,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lake_root = tmp_path / "same_contract_lake"
    db = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db, knowledge_path=lake_root / "knowledge" / "knowledge.sqlite3")
    with connect_research(db_path=db) as conn:
        conn.execute("""
            INSERT INTO dim_assets
            (symbol, code, name, asset_type, exchange, board_type, sector_sw1, is_golden_50, as_of_date, source)
            VALUES ('600519.SH','600519','贵州茅台','stock','SH','MAIN','食品饮料',1,'2026-12-12','test')
            """)
        conn.execute("""
            INSERT INTO market_regime_daily
            (trade_date, available_at, regime_label, trend_score, sentiment_phase, fan_rotation_speed, bubble_temp_score, erp_spread, growth_vs_value_20d)
            VALUES ('2026-12-12','2026-12-12','range',58.0,'ferment',60.0,42.0,3.4,-1.2)
            """)
        for i in range(65):
            day = (
                f"2026-10-{(i % 28) + 1:02d}"
                if i < 28
                else (f"2026-11-{(i % 28) + 1:02d}" if i < 56 else f"2026-12-{i - 52:02d}")
            )
            px = 1480.0 + i * 1.0
            conn.execute(
                """
                INSERT INTO bars_daily_raw
                (symbol, trade_date, asset_type, open, high, low, close, preclose, volume, amount,
                 turnover_rate_pct, pct_chg, pe_ttm, pb_mrq, ps_ttm, is_st, available_at, pit_basis, source)
                VALUES ('600519.SH', ?, 'stock', ?, ?, ?, ?, ?, 10000, 1.5e7, 0.2, 0.1, 20.5, 7.1, 9.2, 0, ?, 'vendor_native', 'baostock')
                """,
                (day, px, px + 2, px - 2, px, px - 1, day),
            )
            conn.execute(
                "INSERT OR IGNORE INTO trading_calendar (market, trade_date, is_trading_day, source) VALUES ('CN', ?, 1, 'test')",
                (day,),
            )
        conn.execute("""
            INSERT INTO adjustment_factors
            (symbol, trade_date, adj_factor, cum_factor, ex_div_date, factor_contract, available_at, pit_basis, source)
            VALUES ('600519.SH','2026-10-01',1.0,1.0,NULL,'baostock_fore_v1','2026-10-01','vendor_native','baostock')
            """)

    monkeypatch.setenv("RWB_PIT_LAKE_ROOT", str(lake_root))

    # 1. F9 HTTP API
    f9_app = FastAPI()
    f9_app.include_router(asset_router)
    f9_client = TestClient(f9_app)
    f9_resp = f9_client.get("/api/research/assets/pit-insights?asset=600519.SH").json()

    # 2. /mcp/harness
    store = AccountStore(tmp_path / "accounts", clock=lambda: 1000.0)
    admin = store.create_user("admin", "a safe admin password", "admin")
    pool = _StubPool({admin.id: Backend("http://primary.local", "primary-key")})
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "1")
    monkeypatch.setenv("RWB_TENANT_USER", admin.id)
    f9_app.include_router(pit_router)
    upstream = httpx.AsyncClient(transport=httpx.ASGITransport(app=f9_app))
    gw = create_gateway(store, pool, origin=ORIGIN, upstream=upstream, mcp_enabled=True)
    gw.state.mcp_facade.harness.datahub.client = upstream
    with TestClient(gw, base_url=ORIGIN) as gw_client:
        gw_client.post(
            "/api/server/login",
            json={"username": "admin", "password": "a safe admin password"},
            headers={"Origin": ORIGIN},
        )
        tok = gw_client.post(
            "/api/server/me/mcp-tokens",
            json={"label": "v2-same-contract", "ttl_days": 7},
            headers={"Origin": ORIGIN},
        ).json()["token"]
        mcp_resp = gw_client.post(
            "/mcp/harness",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "rwb_pit_diagnose_stock", "arguments": {"symbol": "600519.SH"}},
            },
            headers={"Authorization": f"Bearer {tok}"},
        ).json()["result"]["structuredContent"]

    # 3. DataHub LocalDataReader
    reader = LocalDataReader(lake_root=lake_root, enabled=True, require_workdisk=False)
    dh_plan = reader.plan_read_through(
        BusinessQuery(
            capability="market_bars",
            parameters={
                "asset": "600519.SH",
                "asset_type": "stock",
                "frequency": "daily",
                "adjustment": "qfq",
                "start_date": "2026-12-01",
                "end_date": "2026-12-12",
            },
        )
    )
    assert dh_plan is not None and dh_plan.status == "complete"

    assert (
        f9_resp["as_of_date"]
        == mcp_resp["as_of_date"]
        == dh_plan.local_result.rows[-1]["date"]
        == "2026-12-12"
    )
    assert f9_resp["close"] == mcp_resp["close"] == round(dh_plan.local_result.rows[-1]["close"], 2)


# ---------------------------------------------------------------------------
# 7. Cold-Start Review Regressions:
#    - Sina incremental cum_factor chaining + rounding-noise suppression
#    - Dynamic QFQ in SQLite stock_daily_bars compat view after new ex-div
#    - LocalDataReader financials statements/periods/schema_version filtering
#    - LocalDataReader bars_daily exact_source / allowed_sources across all rows
# ---------------------------------------------------------------------------


def test_sina_incremental_cum_factor_chaining_and_dynamic_compat_views(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import sys
    import types

    from research_engine.ingest.incremental_pipeline import _fetch_incremental_bars_and_factors_sina

    # Mock akshare.stock_zh_a_hist_sina with:
    # - Day 1 (12-09) & Day 2 (12-10): pre-ex-div with realistic 0.01 CNY qfq rounding jitter
    # - Day 3 (12-11): real 20% ex-div event (raw close drops 100 -> 80, qfq stays 80 -> ratio jumps 0.80 -> 1.00)
    raw_df = pd.DataFrame(
        [
            {
                "date": "2026-12-09",
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.0,
                "volume": 1000.0,
                "amount": 100000.0,
                "turnover": 0.01,
            },
            {
                "date": "2026-12-10",
                "open": 100.0,
                "high": 101.0,
                "low": 99.0,
                "close": 100.0,
                "volume": 1000.0,
                "amount": 100000.0,
                "turnover": 0.01,
            },
            {
                "date": "2026-12-11",
                "open": 80.0,
                "high": 81.0,
                "low": 79.0,
                "close": 80.0,
                "volume": 1200.0,
                "amount": 96000.0,
                "turnover": 0.012,
            },
        ]
    )
    qfq_df = pd.DataFrame(
        [
            {"date": "2026-12-09", "close": 80.00},
            {
                "date": "2026-12-10",
                "close": 80.01,
            },  # +0.01 CNY rounding jitter -> must NOT emit spurious factor
            {"date": "2026-12-11", "close": 80.00},  # genuine ex-div jump: af 0.8001 -> 1.0000
        ]
    )
    fake_ak = types.SimpleNamespace(
        stock_zh_a_hist_sina=lambda symbol, start_date, end_date, adjust="": (
            qfq_df.copy() if adjust == "qfq" else raw_df.copy()
        )
    )
    monkeypatch.setitem(sys.modules, "akshare", fake_ak)

    bars, facs = _fetch_incremental_bars_and_factors_sina(
        "600519.SH", "2026-12-09", "2026-12-11", prev_db_cum_factor=8.0
    )
    assert len(bars) == 3
    # Only the genuine ex-div date is recorded (rounding jitter on 12-10 is suppressed)
    assert len(facs) == 1
    assert facs[0]["trade_date"] == "2026-12-11"
    # Chained off prev_db_cum_factor=8.0 (approx 10.0, NEVER unchained ~1.25)
    expected_cum = 8.0 * (1.0 / (80.01 / 100.0))
    assert facs[0]["cum_factor"] == pytest.approx(expected_cum, rel=1e-9)
    assert facs[0]["cum_factor"] > 9.9

    # Now verify SQLite stock_daily_bars compat view dynamically rescales pre-ex-div rows!
    lake_root = tmp_path / "lake_exdiv"
    db_path = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "knowledge.sqlite3")
    with connect_research(db_path) as conn:
        conn.execute(
            "INSERT INTO dim_assets(symbol, code, name, asset_type, exchange, board_type, as_of_date, source) VALUES ('600519.SH', '600519', '贵州茅台', 'stock', 'SH', 'MAIN', '2026-12-11', 'test')"
        )
        # Historical baseline factor BEFORE new ex-div: cum_factor = 8.0, stored adj_factor was 1.0 before 12-11!
        conn.execute("""
            INSERT INTO adjustment_factors
            (symbol, trade_date, adj_factor, cum_factor, ex_div_date, factor_contract, available_at, pit_basis, source)
            VALUES ('600519.SH', '2026-01-02', 1.0, 8.0, '2026-01-02', 'baostock_fore_v1', '2026-01-02', 'vendor_native', 'baostock')
            """)
        # Insert historical + new ex-div bars and the new chained factor (WITHOUT touching 2026-01-02 adj_factor!)
        for b in bars:
            conn.execute(
                """
                INSERT INTO bars_daily_raw
                (symbol, trade_date, asset_type, open, high, low, close, volume, amount, available_at, pit_basis, source)
                VALUES (?, ?, 'stock', ?, ?, ?, ?, ?, ?, ?, 'vendor_native', 'baostock')
                """,
                (
                    b["symbol"],
                    b["trade_date"],
                    b["open"],
                    b["high"],
                    b["low"],
                    b["close"],
                    b["volume"],
                    b["amount"],
                    b["available_at"],
                ),
            )
        conn.execute(
            """
            INSERT INTO adjustment_factors
            (symbol, trade_date, adj_factor, cum_factor, ex_div_date, factor_contract, available_at, pit_basis, source)
            VALUES (?, ?, ?, ?, ?, ?, ?, 'vendor_native', 'akshare')
            """,
            (
                facs[0]["symbol"],
                facs[0]["trade_date"],
                facs[0]["adj_factor"],
                facs[0]["cum_factor"],
                facs[0]["ex_div_date"],
                facs[0]["factor_contract"],
                facs[0]["available_at"],
            ),
        )
        view_rows = conn.execute(
            "SELECT trade_date, close, adj_factor, close_qfq FROM stock_daily_bars WHERE symbol='600519.SH' ORDER BY trade_date ASC"
        ).fetchall()

    assert len(view_rows) == 3
    # Pre-ex-div 12-09 & 12-10 must be dynamically scaled down by 8.0 / expected_cum (~0.8001), NOT left at 1.0 * 100 = 100!
    assert view_rows[0]["adj_factor"] == pytest.approx(8.0 / expected_cum, rel=1e-9)
    assert view_rows[0]["close_qfq"] == pytest.approx(80.01, abs=1e-6)
    assert view_rows[1]["close_qfq"] == pytest.approx(80.01, abs=1e-6)
    # Ex-div day 12-11 must have adj_factor = 1.0 and close_qfq = 80.0
    assert view_rows[2]["adj_factor"] == pytest.approx(1.0, rel=1e-9)
    assert view_rows[2]["close_qfq"] == pytest.approx(80.0, abs=1e-6)

    # Confirm DataHub LocalDataReader dynamic QFQ matches SQLite compat view identically
    reader = LocalDataReader(lake_root=lake_root, enabled=True, require_workdisk=False)
    plan = reader.plan_read_through(
        BusinessQuery(
            capability="market_bars",
            parameters={
                "asset": "600519.SH",
                "asset_type": "stock",
                "frequency": "daily",
                "adjustment": "qfq",
                "start_date": "2026-12-09",
                "end_date": "2026-12-11",
            },
        )
    )
    assert plan is not None and plan.status == "complete"
    assert [round(r["close"], 4) for r in plan.local_result.rows] == [
        round(view_rows[0]["close_qfq"], 4),
        round(view_rows[1]["close_qfq"], 4),
        round(view_rows[2]["close_qfq"], 4),
    ]


def test_calendar_read_through_checks_actual_source_for_every_day(tmp_path: Path) -> None:
    lake = tmp_path / "calendar"
    db = lake / "lake" / "research.sqlite3"
    ensure_databases(db_path=db, knowledge_path=lake / "knowledge" / "k.sqlite3")
    reader = LocalDataReader(
        root=tmp_path / "empty", lake_root=lake, enabled=True, require_workdisk=False
    )
    query = BusinessQuery(capability="trading_calendar", parameters={"market": "CN"})
    with connect_research(db) as conn:
        conn.executemany(
            "INSERT INTO trading_calendar(market, trade_date, is_trading_day, source) VALUES ('CN', ?, 1, ?)",
            [("2026-12-09", "akshare"), ("2026-12-10", "akshare_em")],
        )
    plan = reader.plan_read_through(query)
    assert plan is not None and plan.source == plan.local_result.provider_id == "akshare"
    assert plan.local_result.source_url.endswith("/akshare")
    assert reader.plan_read_through(query.model_copy(update={"source": "baostock"})) is None
    assert reader.plan_read_through(query, allowed_sources={"baostock"}) is None
    assert reader.plan_read_through(query, allowed_sources={"akshare"}) is not None
    for source in ("baostock", " "):
        with connect_research(db) as conn:
            conn.execute(
                "UPDATE trading_calendar SET source=? WHERE trade_date='2026-12-09'", (source,)
            )
        assert reader.plan_read_through(query) is None


def test_local_data_reader_financials_filters_and_bars_all_row_source_check(tmp_path: Path) -> None:
    lake_root = tmp_path / "lake_filters"
    db_path = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "knowledge.sqlite3")

    with connect_research(db_path) as conn:
        conn.execute(
            "INSERT INTO dim_assets(symbol, code, name, asset_type, exchange, board_type, as_of_date, source) VALUES ('600519.SH', '600519', '贵州茅台', 'stock', 'SH', 'MAIN', '2026-12-11', 'test')"
        )
        for d in ("2026-12-09", "2026-12-10"):
            conn.execute(
                "INSERT INTO trading_calendar(market, trade_date, is_trading_day, source) VALUES ('CN', ?, 1, 'test')",
                (d,),
            )
        # Mixed-source bar window: day 1 baostock, day 2 akshare
        conn.execute("""
            INSERT INTO bars_daily_raw
            (symbol, trade_date, asset_type, open, high, low, close, volume, amount, available_at, pit_basis, source)
            VALUES
              ('600519.SH', '2026-12-09', 'stock', 1500, 1510, 1495, 1505, 1000, 1505000, '2026-12-09', 'vendor_native', 'baostock'),
              ('600519.SH', '2026-12-10', 'stock', 1505, 1520, 1500, 1515, 1100, 1666500, '2026-12-10', 'vendor_native', 'akshare')
            """)
        # Financials: only 'profit' for 2025-12-31 and 2026-03-31 (NO cash_flow, NO 2026-06-30)
        conn.execute("""
            INSERT INTO financial_records_pit
            (symbol, business_date, available_at, pit_basis, report_type, metric_key, roe_avg, net_profit, source)
            VALUES
              ('600519.SH', '2025-12-31', '2026-04-02', 'official_release', 'profit', 'summary', 32.0, 86000000000.0, 'baostock'),
              ('600519.SH', '2026-03-31', '2026-04-28', 'official_release', 'profit', 'summary', 10.5, 26000000000.0, 'baostock')
            """)

    reader = LocalDataReader(lake_root=lake_root, enabled=True, require_workdisk=False)

    # 1. Mixed-source bar window must reject exact_source="baostock" and allowed_sources={"baostock"}
    bar_q_exact = BusinessQuery(
        capability="market_bars",
        source="baostock",
        parameters={
            "asset": "600519.SH",
            "asset_type": "stock",
            "frequency": "daily",
            "adjustment": "none",
            "start_date": "2026-12-09",
            "end_date": "2026-12-10",
        },
    )
    assert reader.plan_read_through(bar_q_exact) is None

    bar_q_auto = BusinessQuery(
        capability="market_bars",
        parameters={
            "asset": "600519.SH",
            "asset_type": "stock",
            "frequency": "daily",
            "adjustment": "none",
            "start_date": "2026-12-09",
            "end_date": "2026-12-10",
        },
    )
    assert reader.plan_read_through(bar_q_auto, allowed_sources={"baostock"}) is None
    plan_both = reader.plan_read_through(bar_q_auto, allowed_sources={"baostock", "akshare"})
    assert (
        plan_both is not None
        and plan_both.status == "complete"
        and len(plan_both.local_result.rows) == 2
    )

    assert plan_both.local_result.metadata["local_store_sources"] == ["akshare", "baostock"]

    with connect_research(db_path) as conn:
        conn.execute("UPDATE bars_daily_raw SET source = 'auto' WHERE trade_date = '2026-12-09'")
    assert reader.plan_read_through(bar_q_auto) is None

    # 2. Financials: exact matching statements & periods hit with proper schema_version
    fin_hit = reader.plan_read_through(
        BusinessQuery(
            capability="financials",
            parameters={
                "asset": "600519.SH",
                "statements": ["profit"],
                "periods": ["2025-12-31"],
            },
        )
    )
    assert fin_hit is not None and fin_hit.status == "complete"
    assert len(fin_hit.local_result.rows) == 1
    assert fin_hit.local_result.rows[0]["report_period"] == "2025-12-31"
    from app.research_web.local_store.reader import BAOSTOCK_FINANCIAL_SCHEMA

    assert fin_hit.local_result.metadata.get("schema_version") == BAOSTOCK_FINANCIAL_SCHEMA

    # 3. Financials: missing statement (cash_flow) or partial statements MUST return None (fallback upstream)
    assert (
        reader.plan_read_through(
            BusinessQuery(
                capability="financials",
                parameters={"asset": "600519.SH", "statements": ["cash_flow"]},
            )
        )
        is None
    )
    assert (
        reader.plan_read_through(
            BusinessQuery(
                capability="financials",
                parameters={"asset": "600519.SH", "statements": ["profit", "cash_flow"]},
            )
        )
        is None
    )

    # 4. Financials: missing requested period MUST return None
    assert (
        reader.plan_read_through(
            BusinessQuery(
                capability="financials",
                parameters={
                    "asset": "600519.SH",
                    "statements": ["profit"],
                    "periods": ["2025-12-31", "2026-06-30"],
                },
            )
        )
        is None
    )

    # 5. Financials: mismatched statement (income_statement) or exact source mismatch MUST return None
    assert (
        reader.plan_read_through(
            BusinessQuery(
                capability="financials",
                parameters={"asset": "600519.SH", "statements": ["income_statement"]},
            )
        )
        is None
    )
    assert (
        reader.plan_read_through(
            BusinessQuery(
                capability="financials",
                source="akshare",
                parameters={
                    "asset": "600519.SH",
                    "statements": ["profit"],
                    "periods": ["2025-12-31"],
                },
            )
        )
        is None
    )


# ---------------------------------------------------------------------------
# 8. Empirical Challenger Regressions:
#    - DQ2 canonical symbol sort + split_ratio<=0 rejection
#    - DQ3 spoofed pct_chg / missing preclose derivation / intraday span guard
#    - DQ4 <1e5 early baseline retention (5e4 -> 5e8 jump caught)
#    - DQ5 CN_PMI month-start premature disclosure (2026-10-01 -> 2026-10-02 rejected)
#    - DataHub.query(..., asset="920000.BJ", source="auto") local read-through
# ---------------------------------------------------------------------------


def test_dq_challenger_edge_cases() -> None:
    ref_today = date(2026, 12, 13)

    # 1. DQ2: mixed non-canonical '000001' + canonical '000001.SZ' must sort together and catch jump
    dq2_mixed = validate_adjustment_factors_batch(
        [
            {
                "symbol": "000001.SZ",
                "trade_date": "2026-12-10",
                "adj_factor": 1.0,
                "cum_factor": 2.5,
            },
            {"symbol": "000001", "trade_date": "2026-12-09", "adj_factor": 1.0, "cum_factor": 2.0},
        ]
    )
    assert len(dq2_mixed.accepted) == 1
    assert len(dq2_mixed.violations) == 1
    assert dq2_mixed.violations[0].rule_id == "DQ2_ADJ_JUMP"
    assert dq2_mixed.violations[0].symbol == "000001.SZ"

    # 2. DQ2: split_ratio=0.0 or negative MUST be rejected, never treated as ex-div exemption
    dq2_split0 = validate_adjustment_factors_batch(
        [
            {
                "symbol": "600519.SH",
                "trade_date": "2026-12-09",
                "adj_factor": 1.0,
                "cum_factor": 7.5,
            },
            {
                "symbol": "600519.SH",
                "trade_date": "2026-12-10",
                "adj_factor": 1.0,
                "cum_factor": 9.0,
                "split_ratio": 0.0,
            },
            {
                "symbol": "600519.SH",
                "trade_date": "2026-12-11",
                "adj_factor": 1.0,
                "cum_factor": 9.0,
                "split_ratio": -1.0,
            },
        ]
    )
    assert len(dq2_split0.accepted) == 1
    assert len(dq2_split0.violations) == 2
    assert all(v.rule_id == "DQ2_ADJ_JUMP" for v in dq2_split0.violations)

    # 3. DQ3: spoofed pct_chg=1.0 when actual close/preclose = +50% MUST be rejected
    dq3_spoof = validate_daily_bars_batch(
        [
            {
                "symbol": "600519.SH",
                "trade_date": "2026-12-10",
                "asset_type": "stock",
                "open": 10.5,
                "high": 15.0,
                "low": 10.5,
                "close": 15.0,
                "preclose": 10.0,
                "pct_chg": 1.0,  # spoofed!
                "volume": 1000.0,
                "amount": 15000.0,
            }
        ],
        board_map={"600519.SH": "MAIN"},
        today=ref_today,
    )
    assert len(dq3_spoof.accepted) == 0
    assert len(dq3_spoof.violations) == 1
    assert dq3_spoof.violations[0].rule_id == "DQ3_LIMIT_BREACH"

    # 4. DQ3: missing preclose & pct_chg caught via chronological prev close OR extreme intraday range
    dq3_derived = validate_daily_bars_batch(
        [
            {
                "symbol": "600036.SH",
                "trade_date": "2026-12-09",
                "asset_type": "stock",
                "open": 10.0,
                "high": 10.2,
                "low": 9.9,
                "close": 10.0,
                "volume": 1000.0,
                "amount": 10000.0,
            },
            {
                "symbol": "600036.SH",
                "trade_date": "2026-12-10",
                "asset_type": "stock",
                "open": 13.5,
                "high": 14.0,
                "low": 13.5,
                "close": 14.0,  # +40% vs prev bar close 10.0, both preclose & pct_chg omitted!
                "volume": 1000.0,
                "amount": 14000.0,
            },
            {
                "symbol": "000001.SZ",
                "trade_date": "2026-12-10",
                "asset_type": "stock",
                "open": 10.0,
                "high": 20.0,  # 100% intraday range with no preclose/pct_chg!
                "low": 10.0,
                "close": 15.0,
                "volume": 1000.0,
                "amount": 15000.0,
            },
        ],
        board_map={"600036.SH": "MAIN", "000001.SZ": "MAIN"},
        today=ref_today,
    )
    assert len(dq3_derived.accepted) == 1
    assert len(dq3_derived.violations) == 2
    assert all(v.rule_id == "DQ3_LIMIT_BREACH" for v in dq3_derived.violations)

    # 5. DQ4: early value < min_scale_baseline (5e4) jumping to 5e8 (10,000x) MUST be caught
    dq4_sub = validate_financials_pit_batch(
        [
            {
                "symbol": "600519.SH",
                "business_date": "2025-12-31",
                "available_at": "2026-04-02",
                "pit_basis": "official_release",
                "report_type": "profit",
                "metric_key": "summary",
                "net_profit": 50_000.0,  # < 1e5
            },
            {
                "symbol": "600519.SH",
                "business_date": "2026-03-31",
                "available_at": "2026-04-28",
                "pit_basis": "official_release",
                "report_type": "profit",
                "metric_key": "summary",
                "net_profit": 500_000_000.0,  # 10,000x jump!
            },
        ],
        today=ref_today,
    )
    assert len(dq4_sub.accepted) == 1
    assert len(dq4_sub.violations) == 1
    assert dq4_sub.violations[0].rule_id == "DQ4_FIN_SCALE_PIT"

    # 6. DQ5: CN_PMI with business_date=2026-10-01 MUST reject available_at=2026-10-02, accept 2026-10-31
    dq5_pmi = validate_macro_series_pit_batch(
        [
            {
                "series_id": "CN_PMI_MFG",
                "business_date": "2026-10-01",
                "available_at": "2026-10-02",
                "pit_basis": "official_release",
                "frequency": "monthly",
                "value": 50.1,
            },
            {
                "series_id": "CN_PMI_MFG",
                "business_date": "2026-09-01",
                "available_at": "2026-09-30",
                "pit_basis": "official_release",
                "frequency": "monthly",
                "value": 49.8,
            },
        ],
        today=ref_today,
    )
    assert len(dq5_pmi.accepted) == 1
    assert dq5_pmi.accepted[0]["business_date"] == "2026-09-01"
    assert len(dq5_pmi.violations) == 1
    assert dq5_pmi.violations[0].rule_id == "DQ5_MACRO_LAG"


def test_datahub_query_bj_920000_auto_readthrough(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lake_root = tmp_path / "lake_bj"
    db_path = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "knowledge.sqlite3")
    with connect_research(db_path) as conn:
        conn.execute(
            "INSERT INTO dim_assets(symbol, code, name, asset_type, exchange, board_type, as_of_date, source) VALUES ('920000.BJ', '920000', '安徽凤凰', 'stock', 'BJ', 'BJ', '2026-12-11', 'akshare_sina_bj')"
        )
        for d, close_p in (("2026-12-09", 9.40), ("2026-12-10", 9.48), ("2026-12-11", 9.53)):
            conn.execute(
                "INSERT INTO trading_calendar(market, trade_date, is_trading_day, source) VALUES ('CN', ?, 1, 'test')",
                (d,),
            )
            conn.execute(
                """
                INSERT INTO bars_daily_raw
                (symbol, trade_date, asset_type, open, high, low, close, volume, amount, available_at, pit_basis, source)
                VALUES ('920000.BJ', ?, 'stock', ?, ?, ?, ?, 10000, 95000, ?, 'vendor_native', 'akshare_sina_bj')
                """,
                (d, close_p, close_p + 0.1, close_p - 0.1, close_p, d),
            )
        conn.execute("""
            INSERT INTO adjustment_factors
            (symbol, trade_date, adj_factor, cum_factor, ex_div_date, factor_contract, available_at, pit_basis, source)
            VALUES ('920000.BJ', '2026-09-30', 1.0, 1.3020833333, '2026-09-30', 'sina_qfq_ratio_v1', '2026-09-30', 'vendor_native', 'akshare_sina_bj')
            """)

    store = Store(tmp_path / "rwb_store_bj")
    sid = store.create("fingpt", "bj-readthrough")["id"]
    reader = LocalDataReader(
        root=tmp_path / "unused_store_bj",
        lake_root=lake_root,
        enabled=True,
        require_workdisk=False,
        clock=lambda: datetime(2026, 12, 13, 8, 0, tzinfo=UTC),
    )
    hub = DataHub(store, local_reader=reader)
    upstream_calls: list[dict[str, Any]] = []

    async def fail_if_upstream(*args: Any, **kwargs: Any) -> Result:
        upstream_calls.append({"args": args, "kwargs": kwargs})
        raise AssertionError("Expected local BJ read-through without hitting live upstream!")

    monkeypatch.setattr(hub, "_fetch_with_execution_health", fail_if_upstream)

    for adj in ("qfq", "none"):
        q = BusinessQuery(
            capability="market_bars",
            source="auto",
            parameters={
                "asset": "920000.BJ",
                "asset_type": "stock",
                "frequency": "daily",
                "adjustment": adj,
                "start_date": "2026-12-09",
                "end_date": "2026-12-11",
            },
        )
        res = asyncio.run(hub.query(sid, f"call-bj-{adj}", q))
        assert res["status"] == "complete"
        assert res["row_count"] == 3
        assert res["provider_metadata"]["unified_lake_hit"] is True
        assert len(upstream_calls) == 0

    with connect_research(db_path) as conn:
        conn.execute("UPDATE adjustment_factors SET source='baostock'")
    adjusted = q.model_copy(update={"parameters": {**q.parameters, "adjustment": "qfq"}})
    plan = reader.plan_read_through(adjusted)
    assert plan.local_result.metadata["local_store_sources"] == ["akshare", "baostock"]
    assert reader.plan_read_through(adjusted, allowed_sources={"akshare"}) is None
    assert reader.plan_read_through(adjusted.model_copy(update={"source": "akshare"})) is None
    assert reader.plan_read_through(q).local_result.metadata["local_store_sources"] == ["akshare"]


def test_connect_research_and_reader_apply_sqlite_perf_pragmas(tmp_path: Path) -> None:
    lake_root = tmp_path / "lake_pragmas"
    db_path = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "knowledge.sqlite3")

    with connect_research(db_path=db_path, readonly=False) as rw_conn:
        assert int(rw_conn.execute("PRAGMA cache_size").fetchone()[0]) == -131072
        assert int(rw_conn.execute("PRAGMA synchronous").fetchone()[0]) == 1  # NORMAL
        assert int(rw_conn.execute("PRAGMA temp_store").fetchone()[0]) == 2  # MEMORY

    with connect_research(db_path=db_path, readonly=True) as ro_conn:
        assert int(ro_conn.execute("PRAGMA cache_size").fetchone()[0]) == -131072
        assert int(ro_conn.execute("PRAGMA query_only").fetchone()[0]) == 1

    reader = LocalDataReader(
        root=tmp_path / "nonexistent_legacy_store",
        lake_root=lake_root,
        enabled=True,
        require_workdisk=False,
    )
    try:
        assert reader._store_ready() is False
        conn1 = reader._get_lake_ro()
        conn2 = reader._get_lake_ro()
        assert conn1 is not None
        assert conn1 is conn2
        assert int(conn1.execute("PRAGMA query_only").fetchone()[0]) == 1
        assert int(conn1.execute("PRAGMA cache_size").fetchone()[0]) == -131072
    finally:
        reader.close()


def test_local_data_reader_ro_pool_reopens_on_atomic_inode_swap(tmp_path: Path) -> None:
    lake_root = tmp_path / "lake_swap"
    db_path = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "knowledge.sqlite3")
    with connect_research(db_path) as conn:
        conn.execute(
            "INSERT INTO trading_calendar(market, trade_date, is_trading_day, source) VALUES ('CN', '2026-12-10', 1, 'akshare')"
        )

    reader = LocalDataReader(
        root=tmp_path / "unused_legacy",
        lake_root=lake_root,
        enabled=True,
        require_workdisk=False,
    )
    try:
        c1 = reader._get_lake_ro()
        assert c1 is not None
        assert c1.execute("SELECT COUNT(*) FROM trading_calendar").fetchone()[0] == 1

        # Build a brand-new SQLite file at a fresh inode, checkpoint WAL, and atomically swap it into place
        staged = lake_root / "lake" / "research.sqlite3.new"
        ensure_databases(
            db_path=staged, knowledge_path=lake_root / "knowledge" / "knowledge.sqlite3"
        )
        with connect_research(staged) as conn:
            conn.executemany(
                "INSERT INTO trading_calendar(market, trade_date, is_trading_day, source) VALUES ('CN', ?, 1, 'akshare')",
                [("2026-12-10",), ("2026-12-11",)],
            )
            conn.commit()
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        for sidecar in (Path(f"{db_path}-wal"), Path(f"{db_path}-shm")):
            if sidecar.exists():
                sidecar.unlink()
        staged.replace(db_path)

        c2 = reader._get_lake_ro()
        assert c2 is not None
        assert c2 is not c1
        assert c2.execute("SELECT COUNT(*) FROM trading_calendar").fetchone()[0] == 2
    finally:
        reader.close()
        assert len(reader._lake_conns) == 0


def test_index_universe_backfill_join_dedup_excludes_non_universe_stocks(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from research_engine.ingest import index_universe_sync as ius

    lake_root = tmp_path / "lake_idx_dedup"
    db_path = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "knowledge.sqlite3")

    with connect_research(db_path) as conn:
        # 1 stock (NOT in csindex_universe) with 60 baostock rows + 2 CSI indices (1 done, 1 pending)
        conn.executemany(
            "INSERT INTO dim_assets(symbol, code, name, asset_type, exchange, board_type, tag, as_of_date, source) "
            "VALUES (?, ?, ?, ?, ?, 'MAIN', ?, '2026-12-30', 'test')",
            [
                ("600519.SH", "600519", "贵州茅台", "stock", "SH", "a_share_stock"),
                ("H00922.CSI", "H00922", "中证红利全收益", "benchmark", "CSI", "csindex_universe"),
                ("950096.CSI", "950096", "上证科创芯片", "benchmark", "CSI", "csindex_universe"),
            ],
        )
        bar_rows = []
        for idx_day in range(55):
            dt = f"2026-{(idx_day // 28) + 1:02d}-{(idx_day % 28) + 1:02d}"
            bar_rows.append(("600519.SH", dt, "stock", "baostock"))
            bar_rows.append(("H00922.CSI", dt, "benchmark", "akshare_csindex"))
        conn.executemany(
            "INSERT INTO bars_daily_raw(symbol, trade_date, asset_type, open, high, low, close, available_at, pit_basis, source) "
            "VALUES (?, ?, ?, 100.0, 101.0, 99.0, 100.5, '2026-12-30', 'vendor_native', ?)",
            bar_rows,
        )

    fetched: list[str] = []

    def fake_fetch(sym: str, code: str, s: str, e: str, avail: str):
        fetched.append(sym)
        return (
            sym,
            [
                (
                    sym,
                    "2026-12-30",
                    "benchmark",
                    1000.0,
                    1010.0,
                    990.0,
                    1005.0,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    None,
                    0,
                    avail,
                    "vendor_native",
                    "akshare_csindex",
                    None,
                )
            ],
            None,
        )

    monkeypatch.setattr(ius, "_fetch_one_csi_history", fake_fetch)
    res = ius.backfill_csi_universe_history(
        db_path=db_path,
        lake_root=lake_root,
        pause_seconds=0.0,
        workers=1,
    )
    assert res["status"] == "ok"
    assert fetched == ["950096.CSI"]  # H00922.CSI skipped via indexed JOIN
    with connect_research(db_path, readonly=True) as conn:
        ckpt = conn.execute(
            "SELECT completed_items, total_items, status FROM sync_checkpoints WHERE checkpoint_key = 'backfill:csi_universe_history'"
        ).fetchone()
    assert ckpt is not None
    assert int(ckpt["total_items"]) == 2
    assert int(ckpt["completed_items"]) == 2  # Must NOT include 600519.SH stock!


def test_export_duckdb_parquet_cleans_staging_file_on_error(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pytest.importorskip("duckdb")
    from research_engine.ingest import export_duckdb_parquet as edp

    lake_root = tmp_path / "lake_duck_err"
    db_path = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "knowledge.sqlite3")

    def boom(*_args: Any, **_kwargs: Any) -> int:
        raise RuntimeError("simulated_parquet_failure")

    monkeypatch.setattr(edp, "_stream_sqlite_table_to_parquet", boom)
    with pytest.raises(RuntimeError, match="simulated_parquet_failure"):
        edp.export_lake_to_parquet_and_duckdb(
            db_path=db_path,
            knowledge_path=lake_root / "knowledge" / "knowledge.sqlite3",
            lake_root=lake_root,
        )

    leftovers = list((lake_root / "lake").glob("research.duckdb.tmp.*"))
    assert leftovers == []


def test_phase_b_shared_lake_common_ssot_and_unified_reader_split() -> None:
    from app.research_web.local_store import reader as reader_mod
    from app.research_web.local_store import unified_lake_reader as ulr_mod
    from app.research_web.local_store import workdisk as wd_mod
    from core import lake_common as lc
    from research_engine.ingest import lake_store as ls_mod

    assert issubclass(reader_mod.LocalDataReader, ulr_mod.UnifiedLakeReaderMixin)
    assert reader_mod.LocalReadThroughPlan is ulr_mod.LocalReadThroughPlan
    assert reader_mod._lake_dynamic_adjust_rows is ulr_mod._lake_dynamic_adjust_rows
    assert reader_mod._LAKE_SOURCE_TO_DATAHUB is lc.LAKE_SOURCE_TO_DATAHUB
    assert ulr_mod._LAKE_SOURCE_TO_DATAHUB is lc.LAKE_SOURCE_TO_DATAHUB
    assert wd_mod.WORKDISK_UUID == ls_mod.WORKDISK_APFS_UUID == lc.WORKDISK_APFS_UUID
    assert wd_mod.WORKDISK_MOUNT_POINT == ls_mod.WORKDISK_MOUNT_POINT == lc.WORKDISK_MOUNT_POINT
    assert lc.safe_float("12.34%") == pytest.approx(12.34)
    assert lc.safe_float("--") is None
    assert lc.safe_float(True) is None
    assert lc.is_under_workdisk(Path("/Volumes/WorkDisk/Data/RWB/a_share_research_lake")) is True
    assert lc.is_under_workdisk(Path("/tmp/not_workdisk")) is False


def test_local_store_routes_serve_unified_lake_status_gaps_and_guard_legacy_sync(
    tmp_path: Path,
) -> None:
    import types

    from fastapi.responses import JSONResponse

    from app.research_web.local_store.routes import router as ls_router
    from app.research_web.store import StoreError

    lake_root = tmp_path / "unified_lake_routes"
    db_path = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "knowledge.sqlite3")
    with connect_research(db_path) as conn:
        conn.execute(
            "UPDATE data_catalog SET row_count = 15227380, min_date = '1991-01-02', max_date = '2026-12-30' "
            "WHERE table_name = 'bars_daily_raw'"
        )
        conn.execute(
            "INSERT INTO sync_watermarks(dataset_key, last_date, row_count, status, updated_at, detail) "
            "VALUES ('bars_daily_raw:full_index_universe_daily', '2026-12-30', 4499, 'ok', '2026-12-30T14:49:18Z', 'ok')"
        )
        conn.execute(
            "INSERT INTO sync_runs(run_id, pipeline_name, mode, started_at, finished_at, status, rows_read, rows_written) "
            "VALUES ('run_u1', 'daily_post_close', 'incremental', '2026-12-30T09:15:00Z', '2026-12-30T09:17:00Z', 'succeeded', 5000, 4950)"
        )
        conn.execute(
            "INSERT INTO sync_gaps(dataset_key, symbol, missing_date, reason, state, detected_at, detail) "
            "VALUES ('bars_daily_raw', '000001.SZ', '2026-12-29', 'missing_trading_day', 'open', '2026-12-30T10:00:00Z', 'gap_test')"
        )

    unused_legacy_root = tmp_path / "nonexistent_market_data"
    reader = LocalDataReader(
        root=unused_legacy_root,
        lake_root=lake_root,
        enabled=True,
        require_workdisk=False,
    )
    app = FastAPI()
    app.add_exception_handler(
        StoreError,
        lambda _req, exc: JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        ),
    )
    app.state.research = types.SimpleNamespace(local_reader=reader, local_sync=None)
    app.include_router(ls_router)

    try:
        client = TestClient(app)
        status_resp = client.get("/api/research/data/local-store/status")
        assert status_resp.status_code == 200
        body = status_resp.json()
        assert body["storage_backend"] == "option_a_unified_lake"
        assert body["initialized"] is True
        assert body["open_gaps_count"] == 1
        assert len(body["datasets"]) >= 25
        ds_ids = [d["dataset_id"] for d in body["datasets"]]
        assert "bars_daily_raw" in ds_ids
        assert ds_ids.index("bars_daily_raw") < ds_ids.index("data_catalog")
        assert ds_ids.index("dim_assets") < ds_ids.index("dq_quarantine")
        assert body["scheduler"]["active"] is True
        assert body["scheduler"]["mode"] == "external_pit_lake"
        assert body["scheduler"]["last_tick_at"] == "2026-12-30T09:17:00Z"
        assert body["scheduler"]["in_flight_tasks"] == 0
        assert any(
            w["dataset_id"] == "bars_daily_raw" and w["record_count"] == 15227380
            for w in body["watermarks"]
        )
        assert body["recent_runs"][0]["run_id"] == "run_u1"
        assert body["disk_usage"]["catalog_bytes"] > 0

        gaps_resp = client.get("/api/research/data/local-store/datasets/bars_daily_raw/gaps")
        assert gaps_resp.status_code == 200
        gaps_body = gaps_resp.json()
        assert gaps_body["count"] == 1
        assert gaps_body["items"][0]["scope_key"] == "000001.SZ"
        assert gaps_body["items"][0]["missing_date"] == "2026-12-29"

        # Unknown dataset still returns 404
        unknown_resp = client.get("/api/research/data/local-store/datasets/does_not_exist/gaps")
        assert unknown_resp.status_code == 404

        # POST /sync refuses cleanly with 409 and never creates a zombie legacy market-data dir
        sync_resp = client.post(
            "/api/research/data/local-store/sync",
            headers={"X-Research-User-Action": "?1"},
            json={"dry_run": False},
        )
        assert sync_resp.status_code == 409
        assert sync_resp.json()["error"]["code"] == "unified_lake_managed_externally"
        assert not unused_legacy_root.exists()
    finally:
        reader.close()


def test_unified_lake_status_disk_usage_ttl_cache_and_write_invalidation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    lake_root = tmp_path / "lake_ttl_cache"
    db_path = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "knowledge.sqlite3")
    (lake_root / "lake" / "bronze").mkdir(parents=True, exist_ok=True)
    (lake_root / "lake" / "bronze" / "part1.parquet").write_bytes(b"a" * 256)

    now = [datetime(2026, 12, 30, 12, 0, 0, tzinfo=UTC)]
    reader = LocalDataReader(
        root=tmp_path / "unused_legacy",
        lake_root=lake_root,
        enabled=True,
        require_workdisk=False,
        clock=lambda: now[0],
    )
    scan_calls = 0
    orig_scan = LocalDataReader._safe_dir_bytes

    def counting_scan(path: Path) -> int:
        nonlocal scan_calls
        scan_calls += 1
        return orig_scan(path)

    monkeypatch.setattr(reader, "_safe_dir_bytes", counting_scan)
    try:
        # 1. Cold call scans bronze/silver/gold/snapshots (4 dir scans)
        s1 = reader.unified_lake_status_summary()
        assert s1 is not None
        assert s1["disk_usage"]["partitions_bytes"] == 256
        assert scan_calls == 4

        # 2. Second call within 60s hits cache -> 0 new rglob scans
        now[0] = datetime(2026, 12, 30, 12, 0, 30, tzinfo=UTC)
        s2 = reader.unified_lake_status_summary()
        assert s2 is not None
        assert s2["disk_usage"] == s1["disk_usage"]
        assert scan_calls == 4

        # 3. Advancing past 60s TTL triggers fresh scan
        (lake_root / "lake" / "bronze" / "part2.parquet").write_bytes(b"b" * 128)
        now[0] = datetime(2026, 12, 30, 12, 1, 5, tzinfo=UTC)
        s3 = reader.unified_lake_status_summary()
        assert s3 is not None
        assert s3["disk_usage"]["partitions_bytes"] == 384
        assert scan_calls == 8

        # 4. Writing to SQLite DB auto-invalidates cache immediately even within 60s
        with connect_research(db_path) as conn:
            conn.execute(
                "INSERT INTO trading_calendar(market, trade_date, is_trading_day, source) "
                "VALUES ('CN', '2026-12-30', 1, 'akshare')"
            )
            conn.commit()
        (lake_root / "lake" / "bronze" / "part3.parquet").write_bytes(b"c" * 64)
        now[0] = datetime(2026, 12, 30, 12, 1, 10, tzinfo=UTC)
        s4 = reader.unified_lake_status_summary()
        assert s4 is not None
        assert s4["disk_usage"]["partitions_bytes"] == 448
        assert scan_calls == 12
    finally:
        reader.close()


def test_unified_lake_status_asset_coverage_summary(tmp_path: Path) -> None:
    lake_root = tmp_path / "lake_asset_cov"
    db_path = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "knowledge.sqlite3")

    with connect_research(db_path) as conn:
        conn.executemany(
            """
            INSERT INTO dim_assets
            (symbol, code, name, asset_type, exchange, board_type, list_date, as_of_date, source)
            VALUES (?, ?, ?, ?, ?, 'MAIN', ?, ?, 'test')
            """,
            [
                ("600519.SH", "600519", "贵州茅台", "stock", "SH", "2001-08-27", "2026-12-30"),
                ("000001.SZ", "000001", "平安银行", "stock", "SZ", "1991-04-03", "2026-12-30"),
                (
                    "H00922.CSI",
                    "H00922",
                    "中证红利全收益",
                    "benchmark",
                    "CSI",
                    "2008-05-26",
                    "2026-12-30",
                ),
                ("399300.CNI", "399300", "国证300", "benchmark", "CNI", "2005-04-08", "2026-12-30"),
                ("801010.SI", "801010", "农林牧渔", "sw1", "SI", "1999-12-30", "2026-12-30"),
                ("000300.SH", "000300", "沪深300", "benchmark", "SH", "2005-04-08", "2026-12-30"),
                ("510300.SH", "510300", "沪深300ETF", "etf", "SH", "2012-05-28", "2026-12-30"),
                ("000001.OF", "000001", "华夏成长", "fund", "OF", "2001-12-18", "2026-12-30"),
                ("113050.SH", "113050", "南银转债", "bond", "SH", "2021-07-01", "2026-12-30"),
                ("00700.HK", "00700", "腾讯控股", "hk_stock", "HK", "2004-06-16", "2026-12-30"),
                ("AAPL.US", "AAPL", "Apple", "us_stock", "US", "1980-12-12", "2026-12-30"),
                ("AU0.FUT", "AU0", "沪金主连", "futures", "SHFE", "2008-01-09", "2026-12-30"),
            ],
        )
        conn.executemany(
            """
            INSERT INTO bars_daily_raw
            (symbol, trade_date, asset_type, open, high, low, close, available_at, pit_basis, source)
            VALUES (?, ?, ?, 10.0, 11.0, 9.0, 10.5, ?, 'vendor_native', 'baostock')
            """,
            [
                ("600519.SH", "2010-01-04", "stock", "2010-01-04"),
                ("600519.SH", "2026-12-30", "stock", "2026-12-30"),
                ("510300.SH", "2015-01-05", "etf", "2015-01-05"),
                ("510300.SH", "2026-12-29", "etf", "2026-12-29"),
                ("H00922.CSI", "2009-01-05", "benchmark", "2009-01-05"),
                ("H00922.CSI", "2026-12-30", "benchmark", "2026-12-30"),
            ],
        )
        conn.execute(
            "UPDATE data_catalog SET min_date = '2020-01-02', max_date = '2026-12-28' "
            "WHERE table_name = 'bond_daily_raw'"
        )
        conn.execute(
            "UPDATE data_catalog SET min_date = '2018-01-02', max_date = '2026-12-27' "
            "WHERE table_name = 'fund_records_pit'"
        )

    reader = LocalDataReader(
        root=tmp_path / "unused_legacy",
        lake_root=lake_root,
        enabled=True,
        require_workdisk=False,
    )
    try:
        status = reader.unified_lake_status_summary(include_disk_usage=False)
        assert status is not None
        cov = status["asset_coverage_summary"]
        assert isinstance(cov, list)
        by_key = {item["key"]: item for item in cov}
        assert [item["key"] for item in cov] == [
            "a_shares",
            "csi_indices",
            "cni_indices",
            "sw_indices",
            "cn_indices",
            "etfs",
            "funds",
            "bonds",
            "overseas",
            "derivatives",
        ]
        assert by_key["a_shares"]["count"] == 2
        assert by_key["a_shares"]["min_date"] == "2010-01-04"
        assert by_key["a_shares"]["max_date"] == "2026-12-30"
        assert by_key["etfs"]["count"] == 1
        assert by_key["etfs"]["min_date"] == "2015-01-05"
        assert by_key["etfs"]["max_date"] == "2026-12-29"
        assert by_key["csi_indices"]["count"] == 1
        assert by_key["csi_indices"]["min_date"] == "2009-01-05"
        assert by_key["cni_indices"]["count"] == 1
        assert by_key["sw_indices"]["count"] == 1
        assert by_key["sw_indices"]["min_date"] == "1999-12-30"
        assert by_key["funds"]["count"] == 1
        assert by_key["funds"]["min_date"] == "2018-01-02"
        assert by_key["bonds"]["count"] == 1
        assert by_key["bonds"]["min_date"] == "2020-01-02"
        assert by_key["overseas"]["count"] == 2
        assert by_key["derivatives"]["count"] == 1
    finally:
        reader.close()


def test_read_bars_batch_single_query_dynamic_adjustment_and_compare_prefetch_wiring(
    tmp_path: Path,
) -> None:
    from types import SimpleNamespace

    from app.research_web.fingpt_harness.compare_prefetch import run_compare_prefetch

    lake_root = tmp_path / "lake_batch_bars"
    db_path = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "knowledge.sqlite3")

    dates = [
        "2026-12-01",
        "2026-12-02",
        "2026-12-03",
        "2026-12-04",
        "2026-12-07",
        "2026-12-08",
    ]
    with connect_research(db_path) as conn:
        for i, d in enumerate(dates):
            conn.execute(
                """
                INSERT INTO bars_daily_raw
                (symbol, trade_date, asset_type, open, high, low, close, preclose, volume, amount,
                 turnover_rate_pct, pct_chg, available_at, pit_basis, source)
                VALUES (?, ?, 'stock', ?, ?, ?, ?, ?, 10000, 1.5e8, 1.2, 0.5, ?, 'vendor_native', 'baostock')
                """,
                ("600519.SH", d, 100.0 + i, 102.0 + i, 99.0 + i, 100.0 + i, 99.5 + i, d),
            )
            conn.execute(
                """
                INSERT INTO bars_daily_raw
                (symbol, trade_date, asset_type, open, high, low, close, preclose, volume, amount,
                 turnover_rate_pct, pct_chg, available_at, pit_basis, source)
                VALUES (?, ?, 'stock', ?, ?, ?, ?, ?, 20000, 2.0e8, 2.1, 1.0, ?, 'vendor_native', 'baostock')
                """,
                (
                    "300308.SZ",
                    d,
                    50.0 + i * 2,
                    52.0 + i * 2,
                    49.0 + i * 2,
                    50.0 + i * 2,
                    49.0 + i * 2,
                    d,
                ),
            )
            # Store 000300 as .CSI in lake to test .SH <-> .CSI alias resolution
            conn.execute(
                """
                INSERT INTO bars_daily_raw
                (symbol, trade_date, asset_type, open, high, low, close, preclose, volume, amount,
                 available_at, pit_basis, source)
                VALUES (?, ?, 'benchmark', ?, ?, ?, ?, ?, 50000, 3.0e9, ?, 'vendor_native', 'akshare_csindex')
                """,
                (
                    "000300.CSI",
                    d,
                    3800.0 + i * 10,
                    3820.0 + i * 10,
                    3790.0 + i * 10,
                    3800.0 + i * 10,
                    3795.0 + i * 10,
                    d,
                ),
            )
        conn.executemany(
            """
            INSERT INTO adjustment_factors
            (symbol, trade_date, adj_factor, cum_factor, ex_div_date, factor_contract, available_at, pit_basis, source)
            VALUES (?, ?, ?, ?, ?, 'baostock_fore_v1', ?, 'vendor_native', 'baostock')
            """,
            [
                ("600519.SH", "2026-12-01", 0.50, 1.0, None, "2026-12-01"),
                ("600519.SH", "2026-12-04", 1.00, 2.0, "2026-12-04", "2026-12-04"),
            ],
        )

    reader = LocalDataReader(
        root=tmp_path / "unused_legacy",
        lake_root=lake_root,
        enabled=True,
        require_workdisk=False,
    )
    try:
        batch_qfq = reader.read_bars_batch(
            ["600519.SH", "300308.SZ", "000300.SH", "999999.SH"],
            "2026-12-01",
            "2026-12-08",
            adjust="qfq",
        )
        assert set(batch_qfq.keys()) == {"600519.SH", "300308.SZ", "000300.SH"}
        assert len(batch_qfq["600519.SH"]) == 6
        assert batch_qfq["600519.SH"][0]["close"] == pytest.approx(50.0, abs=1e-8)
        assert batch_qfq["600519.SH"][3]["close"] == pytest.approx(103.0, abs=1e-8)
        assert batch_qfq["300308.SZ"][0]["close"] == pytest.approx(50.0, abs=1e-8)
        assert batch_qfq["000300.SH"][0]["asset"] == "000300.SH"
        assert batch_qfq["000300.SH"][0]["close"] == pytest.approx(3800.0, abs=1e-8)

        batch_none = reader.read_bars_batch(
            ["600519.SH"], "2026-12-01", "2026-12-08", adjust="none"
        )
        assert batch_none["600519.SH"][0]["close"] == pytest.approx(100.0, abs=1e-8)

        # Strict PIT as_of excludes later bars & later ex-div factors
        batch_pit = reader.read_bars_batch(
            ["600519.SH"], "2026-12-01", "2026-12-08", adjust="qfq", as_of="2026-12-03"
        )
        assert [r["date"] for r in batch_pit["600519.SH"]] == [
            "2026-12-01",
            "2026-12-02",
            "2026-12-03",
        ]
        assert batch_pit["600519.SH"][0]["close"] == pytest.approx(100.0, abs=1e-8)

        with pytest.raises(ValueError, match="unsupported_adjustment"):
            reader.read_bars_batch(["600519.SH"], "2026-12-01", "2026-12-08", adjust="bad")

        # End-to-end compare_prefetch batch lake hit + fallback for missing symbol
        kline_tool_calls: list[tuple[str, str]] = []

        class _BatchCompareHub:
            def __init__(self, local_reader: LocalDataReader) -> None:
                self.local_reader = local_reader
                self._ds: dict[str, list[dict[str, Any]]] = {}

            async def execute_tool(
                self, session_id: str, call_id: str, tool_name: str, args: dict[str, Any]
            ) -> dict[str, Any]:
                if tool_name in {"get_stock_kline", "get_index_kline"}:
                    sym = str(args.get("asset") or args.get("index") or "")
                    kline_tool_calls.append((tool_name, sym))
                    if sym == "000858.SZ":
                        ds_id = f"ds-{call_id}"
                        self._ds[ds_id] = [
                            {"asset": sym, "date": d, "close": 140.0 + i, "turnover": 1.0e8}
                            for i, d in enumerate(dates)
                        ]
                        return {"status": "complete", "provider": "akshare", "dataset_id": ds_id}
                return {"status": "failed", "error": "unused"}

            def rows(
                self, session_id: str, dataset_id: str, offset: int, limit: int
            ) -> dict[str, Any]:
                items = self._ds.get(dataset_id, [])
                return {"items": items[offset : offset + limit], "total": len(items)}

        hub = _BatchCompareHub(reader)
        out = asyncio.run(
            run_compare_prefetch(
                research_service=SimpleNamespace(datahub=hub),
                workspace=None,
                session_id="sess-batch-lake",
                referenced_tickers=[
                    {
                        "symbol": "600519.SH",
                        "name": "贵州茅台",
                        "market": "CN",
                        "asset_type": "stock",
                    },
                    {
                        "symbol": "300308.SZ",
                        "name": "中际旭创",
                        "market": "CN",
                        "asset_type": "stock",
                    },
                    {
                        "symbol": "000858.SZ",
                        "name": "五粮液",
                        "market": "CN",
                        "asset_type": "stock",
                    },
                ],
                prompt="",
                compare_options={
                    "window": "custom",
                    "start_date": "2026-12-01",
                    "end_date": "2026-12-08",
                    "benchmark_symbol": "000300.SH",
                },
                as_of="2026-12-08",
            )
        )
        assert out is not None
        # 600519.SH, 300308.SZ, and benchmark 000300.SH were served by read_bars_batch (0 DataHub kline calls!)
        # Only missing symbol 000858.SZ fell back to DataHub get_stock_kline!
        assert kline_tool_calls == [("get_stock_kline", "000858.SZ")]
        bundle = out["compare_bundle"]
        assert [a["symbol"] for a in bundle["assets"]] == ["600519.SH", "300308.SZ", "000858.SZ"]
        assert bundle["date_range"]["trading_days"] == 6
        assert bundle["benchmark"] is not None
        assert bundle["benchmark"]["symbol"] == "000300.SH"
        assert bundle["chart_spec"] is not None
    finally:
        reader.close()


# ---------------------------------------------------------------------------
# Wave 2 Track B: In-Memory dim_assets Search Cache & RO Table Preview API
# ---------------------------------------------------------------------------


def test_dim_assets_search_cache_speed_and_mtime_invalidation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import time

    from app.research_web.local_store.reader import LocalDataReader

    lake_root = tmp_path / "lake_dim_cache"
    db_path = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "k.sqlite3")

    seed_assets = [
        ("600519.SH", "600519", "贵州茅台", "stock", "SH", "MAIN", "食品饮料", "2001-08-27"),
        ("000858.SZ", "000858", "五粮液", "stock", "SZ", "MAIN", "食品饮料", "1998-04-27"),
        ("300750.SZ", "300750", "宁德时代", "stock", "SZ", "CHINEXT", "电力设备", "2018-06-11"),
        ("510300.SH", "510300", "沪深300ETF", "etf", "SH", "ETF", None, "2012-05-28"),
        ("000300.SH", "000300", "沪深300", "benchmark", "SH", "INDEX", None, "2005-04-08"),
    ]
    for idx in range(250):
        code = f"60{idx:04d}"
        if code == "600519":
            continue
        seed_assets.append(
            (
                f"{code}.SH",
                code,
                f"测试样本股{idx:03d}",
                "stock",
                "SH",
                "MAIN",
                "电子",
                "2020-01-02",
            )
        )

    with connect_research(db_path=db_path, readonly=False) as conn:
        conn.executemany(
            """
            INSERT INTO dim_assets
            (symbol, code, name, asset_type, exchange, board_type, sector_sw1, list_date, as_of_date, source)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, '2026-12-30', 'test')
            """,
            seed_assets,
        )

    reader = LocalDataReader(
        root=tmp_path / "unused_legacy",
        lake_root=lake_root,
        enabled=True,
        require_workdisk=False,
    )
    try:
        # Cold load + ranking checks
        exact = reader.search_lake_assets_cached("600519", limit=10)
        assert exact and exact[0]["symbol"] == "600519.SH"
        assert exact[0]["name"] == "贵州茅台"

        by_name = reader.search_lake_assets_cached("宁德", limit=5)
        assert [r["symbol"] for r in by_name] == ["300750.SZ"]

        by_sub = reader.search_lake_assets_cached("茅台", limit=5)
        assert [r["symbol"] for r in by_sub] == ["600519.SH"]

        by_pfx = reader.search_lake_assets_cached("6000", limit=10)
        assert len(by_pfx) == 10
        assert all(r["code"].startswith("6000") for r in by_pfx)

        assert reader.search_lake_assets_cached("   ") == []

        # Mutating returned dict must not corrupt cache
        exact[0]["name"] = "TAMPERED"
        assert reader.search_lake_assets_cached("600519", limit=10)[0]["name"] == "贵州茅台"

        # Repeated searches must hit in-memory cache with ZERO SQLite scans and < 1 ms/call
        sqlite_calls = 0
        orig_get_ro = reader._get_lake_ro

        def _counting_get_ro():
            nonlocal sqlite_calls
            sqlite_calls += 1
            return orig_get_ro()

        monkeypatch.setattr(reader, "_get_lake_ro", _counting_get_ro)
        t0 = time.perf_counter()
        for _ in range(50):
            hits = reader.search_lake_assets_cached("600519", limit=20)
            assert hits[0]["symbol"] == "600519.SH"
        avg_ms = (time.perf_counter() - t0) * 1000.0 / 50.0
        assert sqlite_calls == 0
        assert avg_ms < 1.0, f"Cached asset search too slow: {avg_ms:.3f} ms/call"

        # Write a new asset into SQLite -> (db_mtime_ns, db_size) / WAL changes -> auto-invalidates cache!
        with connect_research(db_path=db_path, readonly=False) as conn:
            conn.execute("""
                INSERT INTO dim_assets
                (symbol, code, name, asset_type, exchange, board_type, sector_sw1, list_date, as_of_date, source)
                VALUES ('688981.SH', '688981', '中芯国际', 'stock', 'SH', 'STAR', '电子', '2020-07-16', '2026-12-30', 'test')
                """)
            conn.commit()

        refreshed = reader.search_lake_assets_cached("中芯", limit=5)
        assert [r["symbol"] for r in refreshed] == ["688981.SH"]
        assert sqlite_calls == 1
    finally:
        reader.close()


def test_unified_lake_preview_table_whitelist_sqli_defense_and_routes(
    tmp_path: Path,
) -> None:
    import json
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.research_web.local_store.reader import LocalDataReader
    from app.research_web.local_store.routes import router as local_store_router

    lake_root = tmp_path / "lake_preview"
    db_path = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "k.sqlite3")

    with connect_research(db_path=db_path, readonly=False) as conn:
        # Insert 25 bars and update data_catalog row_count
        bar_rows = [
            (
                "600519.SH",
                f"2026-12-{day:02d}",
                "stock",
                1500.0 + day,
                1510.0 + day,
                1495.0 + day,
                1505.0 + day,
                1500.0 + day - 1,
                10000.0,
                1.5e8,
                1.1,
                0.5,
                25.0,
                8.0,
                10.0,
                0,
                f"2026-12-{day:02d}",
                "vendor_native",
                "baostock",
                None,
            )
            for day in range(1, 26)
        ]
        conn.executemany(
            "INSERT INTO bars_daily_raw VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            bar_rows,
        )
        conn.execute(
            "UPDATE data_catalog SET row_count = 25, min_date = '2026-12-01', max_date = '2026-12-25' "
            "WHERE table_name = 'bars_daily_raw'"
        )
        # Create a table NOT registered in data_catalog to prove whitelist enforcement
        conn.execute(
            "CREATE TABLE unregistered_internal_notes (id INTEGER PRIMARY KEY, secret TEXT)"
        )
        conn.execute("INSERT INTO unregistered_internal_notes VALUES (1, 'must-not-leak')")

    reader = LocalDataReader(
        root=tmp_path / "unused_legacy",
        lake_root=lake_root,
        enabled=True,
        require_workdisk=False,
    )
    try:
        # 1. Direct reader tests
        p10 = reader.unified_lake_preview_table("bars_daily_raw")
        assert p10 is not None
        assert p10["dataset_id"] == "bars_daily_raw"
        assert "symbol" in p10["columns"] and "trade_date" in p10["columns"]
        assert p10["total_count"] == 25
        assert p10["sampled_count"] == 10
        assert len(p10["rows"]) == 10
        assert p10["rows"][0]["trade_date"] == "2026-12-25"  # newest first

        # Limit clamping 1..20
        assert reader.unified_lake_preview_table("bars_daily_raw", limit=999)["sampled_count"] == 20
        assert reader.unified_lake_preview_table("bars_daily_raw", limit=0)["sampled_count"] == 1
        assert reader.unified_lake_preview_table("bars_daily_raw", limit=-5)["sampled_count"] == 1

        # SQLi & whitelist rejections
        for bad_id in (
            "unregistered_internal_notes",
            "sqlite_master",
            "bars_daily_raw; DROP TABLE bars_daily_raw;--",
            'bars_daily_raw" UNION SELECT 1--',
            "../etc/passwd",
            "",
        ):
            assert reader.unified_lake_preview_table(bad_id) is None

        # 2. HTTP route tests (200, clamping, 404, 503)
        app = FastAPI()
        app.include_router(local_store_router)
        app.state.research = SimpleNamespace(local_reader=reader, local_sync=None)
        client = TestClient(app)

        r_ok = client.get("/api/research/data/local-store/datasets/bars_daily_raw/preview?limit=5")
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert set(body.keys()) == {
            "dataset_id",
            "columns",
            "column_types",
            "rows",
            "total_count",
            "sampled_count",
            "parquet_synced_at",
        }
        assert body["dataset_id"] == "bars_daily_raw"
        assert body["total_count"] == 25
        assert body["sampled_count"] == 5
        assert len(body["rows"]) == 5
        assert body["column_types"]["symbol"] == "text"
        assert body["column_types"]["trade_date"] == "date"
        assert body["column_types"]["close"] == "number"
        assert body["parquet_synced_at"] is None

        # When a Parquet manifest exists, parquet_synced_at is surfaced cleanly
        (lake_root / "lake" / "parquet_export_manifest.json").write_text(
            json.dumps(
                {
                    "schema_version": 1,
                    "exported_at": "2026-12-30T17:20:00+00:00",
                    "tables": {
                        "bars_daily_raw": {
                            "layer": "bronze",
                            "exported_at": "2026-12-30T17:20:00+00:00",
                        }
                    },
                }
            ),
            encoding="utf-8",
        )
        reader._get_metadata_cache().invalidate()
        r_synced = client.get(
            "/api/research/data/local-store/datasets/bars_daily_raw/preview?limit=3"
        )
        assert r_synced.status_code == 200
        assert r_synced.json()["parquet_synced_at"] == "2026-12-30T17:20:00+00:00"

        r_clamp = client.get(
            "/api/research/data/local-store/datasets/bars_daily_raw/preview?limit=500"
        )
        assert r_clamp.status_code == 200
        assert r_clamp.json()["sampled_count"] == 20

        r_404 = client.get(
            "/api/research/data/local-store/datasets/unregistered_internal_notes/preview"
        )
        assert r_404.status_code == 404
        assert r_404.json()["error"]["code"] == "unknown_dataset"

        r_sqli = client.get(
            "/api/research/data/local-store/datasets/bars_daily_raw;DROP_TABLE/preview"
        )
        assert r_sqli.status_code == 404
        assert r_sqli.json()["error"]["code"] == "unknown_dataset"

        # 503 when unified lake is unavailable
        missing_reader = LocalDataReader(
            root=tmp_path / "unused_legacy_2",
            lake_root=tmp_path / "nonexistent_lake",
            enabled=True,
            require_workdisk=False,
        )
        try:
            app.state.research = SimpleNamespace(local_reader=missing_reader, local_sync=None)
            r_503 = client.get(
                "/api/research/data/local-store/datasets/bars_daily_raw/preview?limit=10"
            )
            assert r_503.status_code == 503
            assert r_503.json()["error"]["code"] == "lake_unavailable"
        finally:
            missing_reader.close()
    finally:
        reader.close()


# ---------------------------------------------------------------------------
# Wave 3 Track C: Facade splits, Metadata TTL + Single-Flight, 0-byte WAL & DuckDB Accel
# ---------------------------------------------------------------------------


def test_wave3_facades_line_limits_exports_and_ingestors_monkeypatch_compat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.research_web.datahub.providers import Result
    from app.research_web.local_store import ingestors as ingestors_mod
    from app.research_web.local_store import unified_lake_reader as ulr_mod

    repo_root = Path(__file__).resolve().parents[2]
    ulr_lines = (
        (repo_root / "app/research_web/local_store/unified_lake_reader.py")
        .read_text(encoding="utf-8")
        .splitlines()
    )
    ing_lines = (
        (repo_root / "app/research_web/local_store/ingestors.py")
        .read_text(encoding="utf-8")
        .splitlines()
    )
    assert len(ulr_lines) < 1300
    assert len(ing_lines) < 1300

    for sym in (
        "UnifiedLakeReaderMixin",
        "LocalReadThroughPlan",
        "MetadataTTLCache",
        "sqlite_file_fingerprint",
        "is_duckdb_available",
        "_lake_dynamic_adjust_rows",
        "_LAKE_SOURCE_TO_DATAHUB",
        "apply_sqlite_perf_pragmas",
    ):
        assert hasattr(ulr_mod, sym)

    for sym in (
        "DATASET_REGISTRY",
        "DATASET_SUPPORTED_SOURCES",
        "IngestOutcome",
        "get_dataset_spec",
        "classify_failure",
        "ingest_dataset",
        "datahub_fetch",
        "_check_source_readiness",
        "MarketProvider",
        "import_local_market_cache",
        "import_zq_archive",
    ):
        assert hasattr(ingestors_mod, sym)

    # Monkeypatching attributes on the `ingestors` facade must intercept calls inside `ingest_parts/*`
    called_queries: list[str] = []

    async def _fake_fetch(query: Any, **_kw: Any) -> Result:
        called_queries.append(f"{query.capability}:{query.source}")
        return Result(
            rows=[{"date": "2026-12-30", "is_trading_day": True}],
            raw=[b'{"ok":true}'],
            source_url="fake://calendar",
            status="complete",
        )

    monkeypatch.setattr(ingestors_mod, "_check_source_readiness", lambda _src, _conn=None: None)
    monkeypatch.setattr(ingestors_mod, "datahub_fetch", _fake_fetch)

    spec = ingestors_mod.get_dataset_spec("market_quotes_indices.trading_calendar")
    outcome = asyncio.run(
        ingestors_mod.ingest_dataset(
            spec, source="akshare", start_date="2026-12-30", end_date="2026-12-30"
        )
    )
    assert outcome.status == "succeeded"
    assert len(outcome.records) == 1
    assert called_queries == ["trading_calendar:akshare"]


def test_wave3_metadata_ttl_cache_0byte_wal_and_single_flight_coalescing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import os
    import threading
    import time
    from types import SimpleNamespace

    from app.research_web.local_store.lake_reader.cache import (
        MetadataTTLCache,
        sqlite_file_fingerprint,
    )
    from app.research_web.local_store.lake_reader.duckdb_accel import fresh_parquet_source
    from app.research_web.local_store.routes import router as local_store_router

    lake_root = tmp_path / "lake_w3_cache"
    db_path = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "knowledge.sqlite3")
    # Checkpoint schema into main DB file so synthetic WAL mutation tests do not drop schema frames
    with connect_research(db_path=db_path, readonly=False) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    # 1. 0-byte WAL lesson: bumping a 0-byte -wal mtime MUST NOT change fingerprint or stale Parquet
    bronze_dir = lake_root / "lake" / "bronze"
    bronze_dir.mkdir(parents=True, exist_ok=True)
    pq_file = bronze_dir / "bars_daily_raw.parquet"
    pq_file.write_bytes(b"PAR1")
    db_mtime_ns = os.stat(db_path).st_mtime_ns
    os.utime(pq_file, ns=(db_mtime_ns + 1_000_000, db_mtime_ns + 1_000_000))

    wal_path = Path(f"{db_path}-wal")
    wal_path.write_bytes(b"")
    os.utime(wal_path, ns=(db_mtime_ns + 5_000_000_000, db_mtime_ns + 5_000_000_000))

    fp_zero_wal = sqlite_file_fingerprint(db_path)
    assert fp_zero_wal[3] == 0 and fp_zero_wal[4] == 0
    assert fresh_parquet_source(db_path, "bars_daily_raw", layer="bronze") is not None

    # Non-empty WAL with newer mtime MUST change fingerprint AND invalidate Parquet freshness
    wal_path.write_bytes(b"non-empty-wal-frame")
    os.utime(wal_path, ns=(db_mtime_ns + 9_000_000_000, db_mtime_ns + 9_000_000_000))
    fp_live_wal = sqlite_file_fingerprint(db_path)
    assert fp_live_wal[3] > 0 and fp_live_wal[4] == len(b"non-empty-wal-frame")
    assert fp_live_wal != fp_zero_wal
    assert fresh_parquet_source(db_path, "bars_daily_raw", layer="bronze") is None
    wal_path.unlink()

    # 2. Single-flight coalescing on MetadataTTLCache: 8 concurrent callers -> 1 compute pass
    cache = MetadataTTLCache(default_ttl_seconds=10.0)
    compute_calls = 0
    compute_lock = threading.Lock()
    started = threading.Event()
    release = threading.Event()

    def _slow_compute() -> dict[str, Any]:
        nonlocal compute_calls
        with compute_lock:
            compute_calls += 1
        started.set()
        release.wait(timeout=2.0)
        return {"ok": True, "calls": compute_calls, "nested": [1, 2, 3]}

    results: list[dict[str, Any]] = []
    errors: list[BaseException] = []

    def _worker() -> None:
        try:
            res = cache.get_or_compute(("k", fp_zero_wal), _slow_compute, now_ts=100.0)
            results.append(res)
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=_worker) for _ in range(8)]
    for t in threads:
        t.start()
    assert started.wait(timeout=2.0)
    time.sleep(0.03)
    release.set()
    for t in threads:
        t.join(timeout=5.0)

    assert errors == []
    assert compute_calls == 1
    assert len(results) == 8
    assert all(r["ok"] is True for r in results)
    # Mutating a returned copy must not corrupt cached snapshot
    results[0]["nested"].append(999)
    cached_again = cache.get_or_compute(("k", fp_zero_wal), _slow_compute, now_ts=105.0)
    assert cached_again["nested"] == [1, 2, 3]
    assert compute_calls == 1

    # 3. Single-flight + TTL coalescing on `/api/research/data/local-store/status`
    now = [datetime(2026, 12, 30, 12, 0, 0, tzinfo=UTC)]
    reader = LocalDataReader(
        root=tmp_path / "unused_legacy",
        lake_root=lake_root,
        enabled=True,
        require_workdisk=False,
        clock=lambda: now[0],
    )
    status_sql_calls = 0
    orig_get_ro = reader._get_lake_ro
    barrier_started = threading.Event()
    barrier_release = threading.Event()

    def _slow_get_ro() -> Any:
        nonlocal status_sql_calls
        status_sql_calls += 1
        barrier_started.set()
        barrier_release.wait(timeout=2.0)
        return orig_get_ro()

    monkeypatch.setattr(reader, "_get_lake_ro", _slow_get_ro)
    app = FastAPI()
    app.include_router(local_store_router)
    app.state.research = SimpleNamespace(local_reader=reader, local_sync=None)
    client = TestClient(app)

    http_bodies: list[dict[str, Any]] = []
    http_errors: list[BaseException] = []

    def _http_worker() -> None:
        try:
            resp = client.get("/api/research/data/local-store/status")
            assert resp.status_code == 200
            http_bodies.append(resp.json())
        except BaseException as exc:  # noqa: BLE001
            http_errors.append(exc)

    try:
        http_threads = [threading.Thread(target=_http_worker) for _ in range(6)]
        for t in http_threads:
            t.start()
        assert barrier_started.wait(timeout=2.0)
        time.sleep(0.03)
        barrier_release.set()
        for t in http_threads:
            t.join(timeout=5.0)

        assert http_errors == []
        assert len(http_bodies) == 6
        assert status_sql_calls == 1  # All 6 concurrent HTTP requests coalesced into 1 pass!

        # Another call within 10s TTL hits cache with 0 SQLite calls
        now[0] = datetime(2026, 12, 30, 12, 0, 5, tzinfo=UTC)
        r_hit = client.get("/api/research/data/local-store/status")
        assert r_hit.status_code == 200
        assert status_sql_calls == 1

        # After TTL expires (>10s), recomputes once
        now[0] = datetime(2026, 12, 30, 12, 0, 15, tzinfo=UTC)
        r_exp = client.get("/api/research/data/local-store/status")
        assert r_exp.status_code == 200
        assert status_sql_calls == 2
    finally:
        reader.close()


def test_wave3_valuation_cross_section_and_sqlite_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.research_web.local_store.lake_reader import duckdb_accel

    lake_root = tmp_path / "lake_val_xsec"
    db_path = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path, knowledge_path=lake_root / "knowledge" / "knowledge.sqlite3")

    rows = [
        # 600519.SH: PE rises from 20 -> 25 -> 30 (latest 30 => 100% hist pct)
        ("600519.SH", "2026-12-01", "stock", 1500.0, 20.0, 6.0, 10.0),
        ("600519.SH", "2026-12-02", "stock", 1520.0, 25.0, 6.5, 10.5),
        ("600519.SH", "2026-12-03", "stock", 1550.0, 30.0, 7.0, 11.0),
        # 000001.SZ: PE falls from 8 -> 6 -> 5 (latest 5 => 33.33% hist pct, lowest xsec)
        ("000001.SZ", "2026-12-01", "stock", 12.0, 8.0, 0.8, 1.5),
        ("000001.SZ", "2026-12-02", "stock", 11.5, 6.0, 0.7, 1.4),
        ("000001.SZ", "2026-12-03", "stock", 11.0, 5.0, 0.6, 1.3),
        # 300750.SZ: middle PE=18
        ("300750.SZ", "2026-12-01", "stock", 200.0, 16.0, 4.0, 3.0),
        ("300750.SZ", "2026-12-02", "stock", 205.0, 17.0, 4.1, 3.1),
        ("300750.SZ", "2026-12-03", "stock", 210.0, 18.0, 4.2, 3.2),
    ]
    with connect_research(db_path=db_path, readonly=False) as conn:
        conn.executemany(
            """
            INSERT INTO bars_daily_raw
            (symbol, trade_date, asset_type, open, high, low, close, pe_ttm, pb_mrq, ps_ttm,
             available_at, pit_basis, source)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'vendor_native', 'baostock')
            """,
            [(s, d, t, c, c, c, c, pe, pb, ps, d) for s, d, t, c, pe, pb, ps in rows],
        )

    monkeypatch.setattr(duckdb_accel, "_import_duckdb", lambda: None)
    reader = LocalDataReader(
        root=tmp_path / "unused_legacy",
        lake_root=lake_root,
        enabled=True,
        require_workdisk=False,
    )
    try:
        xsec = reader.query_valuation_cross_section(
            symbols=["600519.SH", "000001.SZ", "300750.SZ"],
            as_of="2026-12-03",
            lookback_bars=100,
        )
        assert set(xsec.keys()) == {"600519.SH", "000001.SZ", "300750.SZ"}
        assert xsec["600519.SH"]["engine"] == "sqlite_fallback"
        assert xsec["600519.SH"]["pe_ttm"] == pytest.approx(30.0)
        assert xsec["600519.SH"]["pe_ttm_hist_pct"] == pytest.approx(100.0)
        assert xsec["600519.SH"]["pe_ttm_xsec_pct"] == pytest.approx(100.0)
        assert xsec["300750.SZ"]["pe_ttm_xsec_pct"] == pytest.approx(50.0)
        assert xsec["000001.SZ"]["pe_ttm_xsec_pct"] == pytest.approx(0.0)
        assert xsec["000001.SZ"]["pe_ttm_hist_pct"] == pytest.approx(33.33, abs=0.02)

        # Strict PIT as_of excludes 2026-12-03
        xsec_pit = reader.query_valuation_cross_section(
            symbols=["600519.SH"],
            as_of="2026-12-02",
        )
        assert xsec_pit["600519.SH"]["latest_date"] == "2026-12-02"
        assert xsec_pit["600519.SH"]["pe_ttm"] == pytest.approx(25.0)
        assert xsec_pit["600519.SH"]["obs_count"] == 2
    finally:
        reader.close()


def test_unified_lake_multi_symbol_alias_dedup_and_global_index_calendar(tmp_path: Path) -> None:
    """Multi-symbol aliases (.SH/.CSI, .SZ/.CNI, commodities) deduplicate by trade_date with exact priority; global indices skip CN holidays."""
    lake_root = tmp_path / "alias_dedup_lake"
    db = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db, knowledge_path=lake_root / "knowledge" / "k.sqlite3")

    with connect_research(db_path=db) as conn:
        conn.executemany(
            "INSERT INTO trading_calendar (market, trade_date, is_trading_day, source) VALUES ('CN', ?, 1, 'test')",
            [
                ("2026-12-25",),
                ("2026-12-28",),
                ("2026-12-29",),
                ("2026-12-30",),
            ],
        )
        # Seed BOTH 000922.SH and 000922.CSI on identical dates with distinct closes so exact-first priority is proven
        rows = [
            ("000922.SH", "2026-12-28", "benchmark", 5600.0, "akshare_csindex"),
            ("000922.SH", "2026-12-29", "benchmark", 5610.0, "akshare_csindex"),
            ("000922.SH", "2026-12-30", "benchmark", 5620.0, "akshare_csindex"),
            ("000922.CSI", "2026-12-28", "benchmark", 5500.0, "akshare_csindex"),
            ("000922.CSI", "2026-12-29", "benchmark", 5510.0, "akshare_csindex"),
            ("000922.CSI", "2026-12-30", "benchmark", 5520.0, "akshare_csindex"),
            # 399303.SZ stored only under .SZ, queried via .CNI alias
            ("399303.SZ", "2026-12-28", "benchmark", 9000.0, "akshare_em"),
            ("399303.SZ", "2026-12-29", "benchmark", 9010.0, "akshare_em"),
            ("399303.SZ", "2026-12-30", "benchmark", 9020.0, "akshare_em"),
            # Commodity duplicate across GC.CMX and COMEXGC
            ("GC.CMX", "2026-12-29", "commodity", 2650.0, "ext_global_commodity"),
            ("GC.CMX", "2026-12-30", "commodity", 2660.0, "ext_global_commodity"),
            ("COMEXGC", "2026-12-29", "commodity", 2600.0, "ext_global_commodity"),
            ("COMEXGC", "2026-12-30", "commodity", 2610.0, "ext_global_commodity"),
            # Global indices missing 2026-12-25 (Christmas holiday in US/HK, open in CN)
            ("SP500", "2026-12-28", "global_index", 6000.0, "global_indices"),
            ("SP500", "2026-12-29", "global_index", 6010.0, "global_indices"),
            ("SP500", "2026-12-30", "global_index", 6020.0, "global_indices"),
            ("HSI", "2026-12-28", "global_index", 20000.0, "global_indices"),
            ("HSI", "2026-12-29", "global_index", 20100.0, "global_indices"),
            ("HSI", "2026-12-30", "global_index", 20200.0, "global_indices"),
        ]
        conn.executemany(
            """
            INSERT INTO bars_daily_raw
            (symbol, trade_date, asset_type, open, high, low, close, preclose, volume, amount,
             available_at, pit_basis, source)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1000, 1e6, ?, 'vendor_native', ?)
            """,
            [(s, d, t, p, p, p, p, p, d, src) for s, d, t, p, src in rows],
        )

    reader = LocalDataReader(
        root=tmp_path / "unused",
        lake_root=lake_root,
        enabled=True,
        require_workdisk=False,
        clock=lambda: datetime(2026, 12, 30, 10, 0, tzinfo=UTC),
    )
    try:
        # 1. 000922.SH returns 3 deduplicated rows (NOT 6!), preferring 000922.SH close values
        p_sh = reader.plan_read_through(
            BusinessQuery(
                capability="market_bars",
                parameters={
                    "asset": "000922.SH",
                    "asset_type": "index",
                    "frequency": "daily",
                    "adjustment": "none",
                    "start_date": "2026-12-28",
                    "end_date": "2026-12-30",
                },
            )
        )
        assert p_sh is not None and p_sh.status == "complete"
        assert [r["date"] for r in p_sh.local_result.rows] == [
            "2026-12-28",
            "2026-12-29",
            "2026-12-30",
        ]
        assert [r["close"] for r in p_sh.local_result.rows] == [5600.0, 5610.0, 5620.0]
        assert all(r["asset"] == "000922.SH" for r in p_sh.local_result.rows)

        # 2. 000922.CSI prefers 000922.CSI close values and returns 3 unique rows
        p_csi = reader.plan_read_through(
            BusinessQuery(
                capability="market_bars",
                parameters={
                    "asset": "000922.CSI",
                    "asset_type": "index",
                    "frequency": "daily",
                    "adjustment": "none",
                    "start_date": "2026-12-28",
                    "end_date": "2026-12-30",
                },
            )
        )
        assert p_csi is not None and p_csi.status == "complete"
        assert [r["close"] for r in p_csi.local_result.rows] == [5500.0, 5510.0, 5520.0]
        assert all(r["asset"] == "000922.CSI" for r in p_csi.local_result.rows)

        # 3. H00922.CSI total-return NEVER aliases 000922.SH / 000922.CSI
        assert (
            reader.plan_read_through(
                BusinessQuery(
                    capability="market_bars",
                    parameters={
                        "asset": "H00922.CSI",
                        "asset_type": "index",
                        "frequency": "daily",
                        "adjustment": "none",
                        "start_date": "2026-12-28",
                        "end_date": "2026-12-30",
                    },
                )
            )
            is None
        )

        # 4. 399303.CNI resolves 399303.SZ cleanly with requested asset label
        p_cni = reader.plan_read_through(
            BusinessQuery(
                capability="market_bars",
                parameters={
                    "asset": "399303.CNI",
                    "asset_type": "index",
                    "frequency": "daily",
                    "adjustment": "none",
                    "start_date": "2026-12-28",
                    "end_date": "2026-12-30",
                },
            )
        )
        assert p_cni is not None and p_cni.status == "complete"
        assert [r["date"] for r in p_cni.local_result.rows] == [
            "2026-12-28",
            "2026-12-29",
            "2026-12-30",
        ]
        assert all(r["asset"] == "399303.CNI" for r in p_cni.local_result.rows)

        # 5. GC.CMX deduplicates against COMEXGC preferring GC.CMX
        p_gc = reader.plan_read_through(
            BusinessQuery(
                capability="market_bars",
                parameters={
                    "asset": "GC.CMX",
                    "asset_type": "commodity",
                    "frequency": "daily",
                    "adjustment": "none",
                    "start_date": "2026-12-29",
                    "end_date": "2026-12-30",
                },
            )
        )
        assert p_gc is not None and p_gc.status == "complete"
        assert [r["close"] for r in p_gc.local_result.rows] == [2650.0, 2660.0]

        # 6. SP500 (US) and HSI (HK) do NOT treat CN trading day 2026-12-25 (Christmas) as missing gap
        for gid in ("SP500", "HSI"):
            p_g = reader.plan_read_through(
                BusinessQuery(
                    capability="market_bars",
                    parameters={
                        "asset": gid,
                        "asset_type": "index",
                        "frequency": "daily",
                        "adjustment": "none",
                        "start_date": "2026-12-25",
                        "end_date": "2026-12-30",
                    },
                )
            )
            assert p_g is not None and p_g.status == "complete"
            assert p_g.missing_dates == ()
            assert len(p_g.local_result.rows) == 3

        # 7. read_bars_batch deduplicates across all aliases (.SH/.CSI, .SZ/.CNI, commodities)
        batch = reader.read_bars_batch(
            ["000922.SH", "399303.CNI", "GC.CMX"],
            start_date="2026-12-28",
            end_date="2026-12-30",
            adjust="none",
        )
        assert [r["close"] for r in batch["000922.SH"]] == [5600.0, 5610.0, 5620.0]
        assert [r["date"] for r in batch["399303.CNI"]] == [
            "2026-12-28",
            "2026-12-29",
            "2026-12-30",
        ]
        assert [r["close"] for r in batch["GC.CMX"]] == [2650.0, 2660.0]
    finally:
        reader.close()


def test_datahub_trailing_today_gap_and_storage_only_fallback_preserves_local_rows(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When intraday/trailing-gap patching or upstream returns empty/unavailable, DataHub preserves local lake rows across asset classes."""
    lake_root = tmp_path / "trailing_fallback_lake"
    db = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db, knowledge_path=lake_root / "knowledge" / "k.sqlite3")

    with connect_research(db_path=db) as conn:
        conn.executemany(
            "INSERT INTO trading_calendar (market, trade_date, is_trading_day, source) VALUES ('CN', ?, 1, 'test')",
            [
                ("2026-12-28",),
                ("2026-12-29",),
                ("2026-12-30",),
                ("2026-12-31",),
            ],
        )
        seed_rows = [
            # 000922.SH index (trailing today 2026-12-31 missing)
            ("000922.SH", "2026-12-28", "benchmark", 5590.0, "akshare_csindex"),
            ("000922.SH", "2026-12-29", "benchmark", 5600.0, "akshare_csindex"),
            ("000922.SH", "2026-12-30", "benchmark", 5610.0, "akshare_csindex"),
            # 600519.SH stock (trailing today 2026-12-31 missing)
            ("600519.SH", "2026-12-28", "stock", 1500.0, "akshare"),
            ("600519.SH", "2026-12-29", "stock", 1510.0, "akshare"),
            ("600519.SH", "2026-12-30", "stock", 1520.0, "akshare"),
            # 510300.SH etf (trailing today 2026-12-31 missing)
            ("510300.SH", "2026-12-28", "etf", 4.00, "akshare_sina_etf"),
            ("510300.SH", "2026-12-29", "etf", 4.05, "akshare_sina_etf"),
            ("510300.SH", "2026-12-30", "etf", 4.10, "akshare_sina_etf"),
            # H00922.CSI multi-day trailing gap (missing 2026-12-30 and 2026-12-31)
            ("H00922.CSI", "2026-12-28", "benchmark", 12200.0, "akshare_csindex"),
            ("H00922.CSI", "2026-12-29", "benchmark", 12240.0, "akshare_csindex"),
            # 801010.SI storage-only SW1 index with interior + trailing gap (missing 12-29, 12-31)
            ("801010.SI", "2026-12-28", "sw1", 2700.0, "akshare_sw_daily"),
            ("801010.SI", "2026-12-30", "sw1", 2720.0, "akshare_sw_daily"),
        ]
        conn.executemany(
            """
            INSERT INTO bars_daily_raw
            (symbol, trade_date, asset_type, open, high, low, close, preclose, volume, amount,
             available_at, pit_basis, source)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 1000, 1e6, ?, 'vendor_native', ?)
            """,
            [(s, d, t, p, p, p, p, p, d, src) for s, d, t, p, src in seed_rows],
        )

    # Intraday 2026-12-31 10:17 CST (02:17 UTC)
    reader = LocalDataReader(
        root=tmp_path / "unused_store",
        lake_root=lake_root,
        enabled=True,
        require_workdisk=False,
        clock=lambda: datetime(2026, 12, 31, 2, 17, tzinfo=UTC),
    )
    store = Store(tmp_path / "app-data")
    sid = store.create("fingpt", "trailing-fallback")["id"]
    hub = DataHub(store, local_reader=reader)
    upstream_calls: list[dict[str, Any]] = []

    async def empty_upstream(
        _sid: str,
        query_obj: Any,
        _configuration: str | None = None,
        *,
        business_query: Any = None,
        deadline: float | None = None,
    ) -> Result:
        q_eff = business_query if business_query is not None else query_obj
        params = dict(getattr(q_eff, "parameters", None) or {})
        upstream_calls.append(params)
        return Result(
            rows=[],
            raw=[b"[]"],
            source_url="mock://empty-intraday",
            status="empty",
            provider_id="akshare",
        )

    monkeypatch.setattr(hub, "_fetch_with_execution_health", empty_upstream)
    try:
        # 1. Index, stock, ETF with only today (2026-12-31) missing -> 1 gap probe, NO full-range refetch, preserves all 3 local rows
        for idx, (sym, atype) in enumerate(
            [("000922.SH", "index"), ("600519.SH", "stock"), ("510300.SH", "etf")]
        ):
            upstream_calls.clear()
            res = asyncio.run(
                hub.query(
                    sid,
                    f"intraday-{idx}",
                    BusinessQuery(
                        capability="market_bars",
                        source="auto",
                        parameters={
                            "asset": sym,
                            "asset_type": atype,
                            "frequency": "daily",
                            "adjustment": "none",
                            "start_date": "2026-12-28",
                            "end_date": "2026-12-31",
                        },
                    ),
                )
            )
            assert res["status"] == "complete"
            assert res["row_count"] == 3
            assert res["provider_metadata"]["local_store_trailing_today_unclosed"] is True
            assert res["provider_metadata"]["local_store_unfilled_missing_dates"] == ["2026-12-31"]
            assert any("2026-12-31" in msg for msg in res.get("limitations", []))
            # Only queried the single missing today date, never discarded local history
            assert len(upstream_calls) == 1
            assert upstream_calls[0]["start_date"] == "2026-12-31"

        # 2. Multi-day trailing gap (H00922.CSI missing 12-30 & 12-31) when full upstream ALSO returns empty -> preserves 2 local rows
        upstream_calls.clear()
        res_multi = asyncio.run(
            hub.query(
                sid,
                "multi-trailing",
                BusinessQuery(
                    capability="market_bars",
                    source="auto",
                    parameters={
                        "asset": "H00922.CSI",
                        "asset_type": "index",
                        "frequency": "daily",
                        "adjustment": "none",
                        "start_date": "2026-12-28",
                        "end_date": "2026-12-31",
                    },
                ),
            )
        )
        assert res_multi["status"] == "complete"
        assert res_multi["row_count"] == 2
        assert res_multi["provider_metadata"]["local_store_trailing_gap_fallback"] is True
        assert res_multi["provider_metadata"]["local_store_unfilled_missing_dates"] == [
            "2026-12-30",
            "2026-12-31",
        ]

        # 3. Storage-only SW1 index (801010.SI) with gaps where live authorize rejects -> preserves 2 local rows
        res_sw1 = asyncio.run(
            hub.query(
                sid,
                "sw1-storage-only",
                BusinessQuery(
                    capability="market_bars",
                    source="auto",
                    parameters={
                        "asset": "801010.SI",
                        "asset_type": "index",
                        "frequency": "daily",
                        "adjustment": "none",
                        "start_date": "2026-12-28",
                        "end_date": "2026-12-31",
                    },
                ),
            )
        )
        assert res_sw1["status"] == "complete"
        assert res_sw1["row_count"] == 2
        assert res_sw1["provider_metadata"]["local_store_gap_fallback"] is True

        # 4. refresh=True still bypasses local lake and surfaces upstream empty directly
        res_refresh = asyncio.run(
            hub.query(
                sid,
                "force-refresh",
                BusinessQuery(
                    capability="market_bars",
                    source="akshare",
                    refresh=True,
                    parameters={
                        "asset": "000922.SH",
                        "asset_type": "index",
                        "frequency": "daily",
                        "adjustment": "none",
                        "start_date": "2026-12-28",
                        "end_date": "2026-12-31",
                    },
                ),
            )
        )
        assert res_refresh["status"] == "empty"
        assert res_refresh["row_count"] == 0
    finally:
        asyncio.run(hub.close())
        reader.close()


def test_w5_duckdb_accel_financials_pit_and_screening_sqlite_fallback(tmp_path: Path) -> None:
    """Verify query_financials_pit_accelerated and screen_pit_symbols_accelerated PIT filtering & fallback."""
    from app.research_web.local_store.lake_reader.duckdb_accel import (
        query_financials_pit_accelerated,
        screen_pit_symbols_accelerated,
    )

    lake_root = tmp_path / "w5_fin_accel_lake"
    db_path = lake_root / "lake" / "research.sqlite3"
    kdb_path = lake_root / "knowledge" / "knowledge.sqlite3"
    ensure_databases(db_path=db_path, knowledge_path=kdb_path)

    with connect_research(db_path=db_path, readonly=False) as conn:
        conn.executemany(
            """
            INSERT INTO bars_daily_raw
            (symbol, trade_date, asset_type, open, high, low, close, pe_ttm, pb_mrq, ps_ttm,
             pct_chg, turnover_rate_pct, available_at, pit_basis, source)
            VALUES (?, ?, 'stock', 100, 102, 99, ?, ?, ?, ?, 1.0, 0.5, ?, 'vendor_native', 'baostock')
            """,
            [
                ("600519.SH", "2026-03-20", 1500.0, 22.0, 7.0, 10.0, "2026-03-20"),
                ("600519.SH", "2026-04-30", 1600.0, 25.0, 7.5, 10.5, "2026-04-30"),
                ("601318.SH", "2026-03-20", 50.0, 8.5, 0.9, 0.7, "2026-03-20"),
                ("601318.SH", "2026-04-30", 52.0, 9.0, 1.0, 0.8, "2026-04-30"),
                ("300750.SZ", "2026-04-30", 220.0, 18.0, 4.2, 2.5, "2026-04-30"),
            ],
        )
        conn.executemany(
            """
            INSERT INTO financial_records_pit
            (symbol, business_date, available_at, pit_basis, report_type, metric_key,
             roe_avg, net_profit, np_margin, gp_margin, eps_ttm, yoy_ni, yoy_equity,
             cash_div_ps, source)
            VALUES (?, ?, ?, 'official_release', 'profit', 'summary', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            [
                # 600519.SH: two revisions for 2025-12-31 + a Q1 2026 disclosed on 2026-04-28
                (
                    "600519.SH",
                    "2025-12-31",
                    "2026-03-15",
                    0.30,
                    800e8,
                    0.50,
                    0.91,
                    63.0,
                    0.14,
                    0.11,
                    30.0,
                    "baostock",
                ),
                (
                    "600519.SH",
                    "2025-12-31",
                    "2026-03-25",
                    0.31,
                    820e8,
                    0.51,
                    0.92,
                    65.0,
                    0.15,
                    0.12,
                    31.0,
                    "eastmoney_pit_cpd",
                ),
                (
                    "600519.SH",
                    "2026-03-31",
                    "2026-04-28",
                    0.32,
                    240e8,
                    0.52,
                    0.92,
                    67.0,
                    0.16,
                    0.13,
                    None,
                    "eastmoney_pit_cpd",
                ),
                # 601318.SH: lower ROE, low PE
                (
                    "601318.SH",
                    "2025-12-31",
                    "2026-03-18",
                    0.14,
                    1200e8,
                    0.12,
                    0.25,
                    6.8,
                    0.08,
                    0.06,
                    2.5,
                    "baostock",
                ),
                # 300750.SZ: high ROE, high growth
                (
                    "300750.SZ",
                    "2025-12-31",
                    "2026-03-16",
                    0.24,
                    500e8,
                    0.14,
                    0.26,
                    11.2,
                    0.25,
                    0.20,
                    5.0,
                    "baostock",
                ),
            ],
        )

    with connect_research(db_path=db_path, readonly=True) as conn:
        # 1. Strict PIT cutoff at 2026-03-20 sees ONLY the 2026-03-15 revision (zero look-ahead!)
        fin_pit, eng_pit = query_financials_pit_accelerated(
            db_path,
            conn,
            symbols=["600519.SH"],
            report_types=["profit"],
            as_of_date="2026-03-20",
            use_duckdb=False,
        )
        assert eng_pit == "sqlite_fallback"
        assert len(fin_pit["600519.SH"]) == 1
        assert fin_pit["600519.SH"][0]["business_date"] == "2025-12-31"
        assert fin_pit["600519.SH"][0]["available_at"] == "2026-03-15"
        assert fin_pit["600519.SH"][0]["roe_avg"] == pytest.approx(0.30)

        # 2. Without cutoff, latest revision per (symbol, business_date, report_type) wins, ordered DESC
        fin_all, _ = query_financials_pit_accelerated(
            db_path,
            conn,
            symbols=["600519.SH", "601318.SH"],
            use_duckdb=False,
        )
        assert [r["business_date"] for r in fin_all["600519.SH"]] == ["2026-03-31", "2025-12-31"]
        assert fin_all["600519.SH"][1]["available_at"] == "2026-03-25"
        assert fin_all["600519.SH"][1]["roe_avg"] == pytest.approx(0.31)

        # 3. Multi-symbol PIT screening with ROE & PE filters
        screened, eng_scr = screen_pit_symbols_accelerated(
            db_path,
            conn,
            symbols=["600519.SH", "601318.SH", "300750.SZ"],
            as_of_date="2026-04-30",
            min_roe_avg=0.20,
            max_pe_ttm=26.0,
            use_duckdb=False,
        )
        assert eng_scr == "sqlite_fallback"
        assert [r["symbol"] for r in screened] == ["600519.SH", "300750.SZ"]
        assert screened[0]["roe_avg"] == pytest.approx(0.32)
        assert screened[1]["roe_avg"] == pytest.approx(0.24)
