"""Comprehensive unit & integration tests for P0+P1 multi-asset PIT lake sync and P2 unified reader."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path

import pandas as pd

from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.local_store.reader import LocalDataReader
from research_engine.ingest.backfill_commercial_full_market import (
    run_daily_commercial_and_bond_incremental,
)
from research_engine.ingest.lake_store import (
    connect_research,
    ensure_databases,
    record_sync_gap,
    upsert_many,
)
from research_engine.ingest.multi_asset_sync import (
    BAR_COLS,
    DIM_ASSET_COLS,
    backfill_a_share_gap_dates,
    backfill_overseas_equity_history,
    detect_missing_a_share_dates,
    sync_all_etfs_and_fund_nav_incremental,
    sync_convertible_bonds_incremental,
    sync_full_market_hk_us_daily,
    sync_futures_and_spot_incremental,
    sync_global_commodities_incremental,
    sync_overseas_equity_universe,
)
from scripts.pit_lake_schedule import run_pre_market


def _setup_lake(tmp_path: Path) -> tuple[Path, Path]:
    lake_root = tmp_path / "a_share_research_lake"
    db_path = lake_root / "lake" / "research.sqlite3"
    ensure_databases(db_path=db_path)
    return lake_root, db_path


def test_p0_detect_and_backfill_a_share_gaps_and_adjust_factors(tmp_path: Path) -> None:
    lake_root, db_path = _setup_lake(tmp_path)
    with connect_research(db_path=db_path, readonly=False) as conn:
        # Benchmark has 3 trading days; stocks only have day 1 and day 3 (day 2 is missing)
        bench_rows = [
            (
                "000300.SH",
                dt,
                "benchmark",
                3900.0,
                3950.0,
                3880.0,
                3920.0,
                3900.0,
                1e8,
                1e10,
                None,
                0.5,
                None,
                None,
                None,
                0,
                dt,
                "exchange_close",
                "tencent_fqkline",
                None,
            )
            for dt in ("2026-12-15", "2026-12-16", "2026-12-17")
        ]
        stock_rows = [
            (
                sym,
                dt,
                "stock",
                10.0,
                10.5,
                9.8,
                10.2,
                10.0,
                1000.0,
                10200.0,
                1.0,
                2.0,
                15.0,
                1.5,
                2.0,
                0,
                dt,
                "vendor_native",
                "baostock",
                None,
            )
            for sym in ("600519.SH", "920000.BJ")
            for dt in ("2026-12-15", "2026-12-17")
        ]
        dim_rows = [
            (
                "600519.SH",
                "600519",
                "贵州茅台",
                "stock",
                "SH",
                "MAIN",
                "食品饮料",
                None,
                None,
                None,
                0,
                1,
                None,
                "2026-12-17",
                "test",
                None,
            ),
            (
                "920000.BJ",
                "920000",
                "安徽凤凰",
                "stock",
                "BJ",
                "BJ",
                "汽车",
                None,
                None,
                None,
                0,
                1,
                None,
                "2026-12-17",
                "test",
                None,
            ),
        ]
        upsert_many(conn, "dim_assets", DIM_ASSET_COLS, dim_rows)
        upsert_many(conn, "bars_daily_raw", BAR_COLS, bench_rows + stock_rows)

    missing = detect_missing_a_share_dates(db_path=db_path, min_stock_count=2)
    assert missing == ["2026-12-16"]

    def fake_bs(sym: str, s: str, e: str, inc_af: bool):
        bar = (
            sym,
            "2026-12-16",
            "stock",
            1500.0,
            1520.0,
            1490.0,
            1510.0,
            1500.0,
            50000.0,
            7.5e7,
            0.4,
            0.67,
            25.0,
            8.0,
            10.0,
            0,
            "2026-12-16",
            "vendor_native",
            "baostock_gap_backfill",
            None,
        )
        af = (
            sym,
            "2026-12-16",
            1.02,
            5.10,
            "2026-12-16",
            None,
            None,
            None,
            "baostock_fore_v1",
            "2026-12-16",
            "vendor_native",
            "baostock",
            None,
        )
        return [bar], ([af] if inc_af else [])

    def fake_bj(sym: str, s: str, e: str):
        return [
            (
                sym,
                "2026-12-16",
                "stock",
                20.0,
                21.0,
                19.5,
                20.5,
                20.0,
                2000.0,
                41000.0,
                None,
                2.5,
                None,
                None,
                None,
                0,
                "2026-12-16",
                "exchange_close",
                "tencent_fqkline_bj",
                None,
            )
        ]

    res1 = backfill_a_share_gap_dates(
        db_path=db_path,
        lake_root=lake_root,
        min_stock_count=2,
        bs_fetcher=fake_bs,
        bj_fetcher=fake_bj,
    )
    assert res1["status"] == "succeeded"
    assert res1["bars_written"] == 2
    assert res1["factors_written"] == 1
    assert detect_missing_a_share_dates(db_path=db_path, min_stock_count=2) == []

    # Second run is a no-op
    res2 = backfill_a_share_gap_dates(
        db_path=db_path,
        lake_root=lake_root,
        min_stock_count=2,
        bs_fetcher=fake_bs,
        bj_fetcher=fake_bj,
    )
    assert res2["status"] == "no_gaps"


def test_p0_p1_futures_spot_global_commodities_etfs_cb_and_hk_us(tmp_path: Path) -> None:
    lake_root, db_path = _setup_lake(tmp_path)

    # 1. Domestic futures (commodity + index + bond) & SGE/FRED spot
    def fake_fut(code: str, _start: str) -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "日期": "2026-12-18",
                    "开盘价": 100.0,
                    "最高价": 102.0,
                    "最低价": 99.0,
                    "收盘价": 101.5,
                    "成交量": 12000,
                    "持仓量": 34000,
                    "动态结算价": 101.2,
                }
            ]
        )

    def fake_sge(sym: str) -> pd.DataFrame:
        return pd.DataFrame(
            [{"date": "2026-12-18", "open": 798.0, "close": 792.82, "low": 791.0, "high": 802.0}]
        )

    def fake_fred(_sid: str) -> list[tuple[str, float]]:
        return [("2026-12-18", 81.04)]

    fut_res = sync_futures_and_spot_incremental(
        db_path=db_path,
        lake_root=lake_root,
        futures_fetcher=fake_fut,
        sge_fetcher=fake_sge,
        fred_fetcher=fake_fred,
        today=date(2026, 12, 19),
    )
    assert fut_res["status"] == "succeeded"
    assert fut_res["derivatives_rows_written"] == 16

    # 2. Global commodities (XAUUSD, XAGUSD, BRENT, LMECU, WTI, GC.CMX, COMEXSI, COMEXHG)
    def fake_global(sina_sym: str) -> list[dict[str, str]]:
        return [
            {
                "date": "2026-12-17",
                "open": "3650",
                "high": "3710",
                "low": "3640",
                "close": "3695",
                "volume": "100",
            },
            {
                "date": "2026-12-18",
                "open": "3697",
                "high": "3712",
                "low": "3628",
                "close": "3658",
                "volume": "120",
            },
        ]

    gc_res = sync_global_commodities_incremental(
        db_path=db_path,
        lake_root=lake_root,
        fetcher=fake_global,
        today=date(2026, 12, 19),
    )
    assert gc_res["status"] == "succeeded"
    assert gc_res["bars_written"] == 16

    # 3. All ETFs + Exchange Fund NAV + Convertible Bonds
    def fake_etf_spot() -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "代码": "sh510300",
                    "名称": "沪深300ETF",
                    "最新价": 4.12,
                    "今开": 4.10,
                    "最高": 4.15,
                    "最低": 4.09,
                    "昨收": 4.08,
                    "成交量": 500000,
                    "成交额": 2.06e8,
                    "涨跌幅": 0.98,
                }
            ]
        )

    def fake_fund_nav() -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "基金代码": "510300",
                    "基金简称": "沪深300ETF",
                    "2026-12-18-单位净值": 4.118,
                    "2026-12-18-累计净值": 4.520,
                }
            ]
        )

    def fake_cb_spot() -> pd.DataFrame:
        return pd.DataFrame(
            [
                {
                    "symbol": "sh113052",
                    "name": "兴业转债",
                    "trade": "116.80",
                    "settlement": "116.20",
                    "open": "116.30",
                    "high": "117.10",
                    "low": "116.00",
                    "volume": 80000,
                    "amount": 9.3e6,
                }
            ]
        )

    etf_res = sync_all_etfs_and_fund_nav_incremental(
        db_path=db_path,
        lake_root=lake_root,
        trade_date="2026-12-18",
        etf_spot_fetcher=fake_etf_spot,
        fund_nav_fetcher=fake_fund_nav,
    )
    assert etf_res["etf_bars_written"] == 1
    assert etf_res["fund_nav_rows_written"] == 1

    cb_res = sync_convertible_bonds_incremental(
        db_path=db_path,
        lake_root=lake_root,
        trade_date="2026-12-18",
        cb_spot_fetcher=fake_cb_spot,
    )
    assert cb_res["cb_bars_written"] == 1

    # 4. HK & US universe import + paginated full-market daily snapshot + history backfill
    rw_root = tmp_path / "rw"
    (rw_root / "asset-directory-hk-stock").mkdir(parents=True)
    (rw_root / "asset-directory-us-stock").mkdir(parents=True)
    (rw_root / "asset-directory-hk-stock" / "index.json").write_text(
        json.dumps(
            {
                "as_of": "2026-12-19",
                "items": [
                    {
                        "asset": "00700.HK",
                        "code": "00700",
                        "name": "腾讯控股",
                        "exchange": "HKEX",
                        "market": "HK",
                        "currency": "HKD",
                        "listed_date": "20040616",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    (rw_root / "asset-directory-us-stock" / "index.json").write_text(
        json.dumps(
            {
                "as_of": "2026-12-19",
                "items": [
                    {
                        "asset": "AAPL.US",
                        "code": "AAPL",
                        "name": "苹果",
                        "exchange": "NASDAQ",
                        "market": "US",
                        "listed_date": "1980-12-12",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    uni_res = sync_overseas_equity_universe(
        db_path=db_path, lake_root=lake_root, research_web_root=rw_root
    )
    assert uni_res["hk_stock"] == 1 and uni_res["us_stock"] == 1

    hk_us_res = sync_full_market_hk_us_daily(
        db_path=db_path,
        lake_root=lake_root,
        hk_trade_date="2026-12-18",
        us_trade_date="2026-12-18",
        hk_page_fetcher=lambda p: (
            [
                {
                    "symbol": "00700",
                    "name": "腾讯控股",
                    "engname": "TENCENT",
                    "lasttrade": "420.0",
                    "open": "418.0",
                    "high": "422.0",
                    "low": "417.0",
                    "prevclose": "416.0",
                    "volume": "15000000",
                    "amount": "6300000000",
                    "changepercent": "0.96",
                    "ticktime": "2026-12-18 16:08:00",
                }
            ]
            if p == 1
            else []
        ),
        us_page_fetcher=lambda p: (
            (
                1,
                [
                    {
                        "symbol": "AAPL",
                        "name": "Apple Inc.",
                        "cname": "苹果",
                        "price": "337.76",
                        "open": "331.72",
                        "high": "339.00",
                        "low": "330.10",
                        "preclose": "328.73",
                        "chg": "2.75",
                        "volume": "42000000",
                        "market": "NASDAQ",
                        "pe": "32.5",
                    }
                ],
            )
            if p == 1
            else (1, [])
        ),
    )
    assert hk_us_res["hk_stocks_written"] == 1
    assert hk_us_res["us_stocks_written"] == 1

    hist_res = backfill_overseas_equity_history(
        db_path=db_path,
        lake_root=lake_root,
        symbols=["00700.HK", "AAPL.US"],
        fetcher=lambda sym, _n: [["2026-12-17", "410", "416", "418", "408", "12000000"]],
    )
    assert hist_res["bars_written"] == 2

    # 5. P2 Unified LocalDataReader hits PIT lake directly for HK, US, Commodity, Futures, Bond, Fund NAV
    reader = LocalDataReader(
        lake_root=lake_root,
        enabled=True,
        require_workdisk=False,
        clock=lambda: datetime(2026, 12, 19, 10, 0, tzinfo=UTC),
    )

    # HK stock bars
    p_hk = reader.plan_read_through(
        BusinessQuery(
            capability="market_bars",
            source="auto",
            parameters={
                "asset": "00700.HK",
                "asset_type": "stock",
                "frequency": "daily",
                "adjustment": "none",
                "start_date": "2026-12-17",
                "end_date": "2026-12-18",
            },
        )
    )
    assert p_hk is not None and p_hk.status == "complete"
    assert len(p_hk.local_result.rows) == 2
    assert p_hk.local_result.metadata["unified_lake_hit"] is True
    assert p_hk.local_result.fields["close"]["currency"] == "HKD"

    # US stock bars
    p_us = reader.plan_read_through(
        BusinessQuery(
            capability="market_bars",
            source="auto",
            parameters={
                "asset": "AAPL.US",
                "asset_type": "stock",
                "frequency": "daily",
                "adjustment": "none",
                "start_date": "2026-12-17",
                "end_date": "2026-12-18",
            },
        )
    )
    assert p_us is not None and p_us.status == "complete"
    assert p_us.local_result.fields["close"]["currency"] == "USD"

    # Global commodity XAUUSD
    p_xau = reader.plan_read_through(
        BusinessQuery(
            capability="market_bars",
            source="auto",
            parameters={
                "asset": "XAUUSD",
                "asset_type": "commodity",
                "frequency": "daily",
                "start_date": "2026-12-17",
                "end_date": "2026-12-18",
            },
        )
    )
    assert p_xau is not None and p_xau.status == "complete"
    assert p_xau.local_result.rows[-1]["close"] == 3658.0

    # Futures derivatives_data (both commodity CU0 and financial IF0/TL0)
    p_fut = reader.plan_read_through(
        BusinessQuery(
            capability="derivatives_data",
            source="auto",
            parameters={"asset": "IF0", "start_date": "2026-12-18", "end_date": "2026-12-18"},
        )
    )
    assert p_fut is not None and p_fut.status == "complete"
    assert p_fut.local_result.rows[0]["asset"] == "IF0.FUT"
    assert p_fut.local_result.rows[0]["close"] == 101.5

    # Convertible bond bond_data
    p_cb = reader.plan_read_through(
        BusinessQuery(
            capability="bond_data",
            source="auto",
            parameters={"asset": "113052.SH", "start_date": "2026-12-18", "end_date": "2026-12-18"},
        )
    )
    assert p_cb is not None and p_cb.status == "complete"
    assert p_cb.local_result.rows[0]["bond_type"] == "convertible"
    assert p_cb.local_result.rows[0]["close"] == 116.8

    # Fund NAV fund_data with strict as_of PIT gate
    p_fund = reader.plan_read_through(
        BusinessQuery(
            capability="fund_data",
            source="auto",
            parameters={"code": "510300", "dataset": "fund_nav"},
        )
    )
    assert p_fund is not None and p_fund.status == "complete"
    assert p_fund.local_result.rows[0]["unit_nav"] == 4.118

    # PIT future isolation: as_of before 2026-12-18 must NOT return 2026-12-18 rows
    p_fund_pit = reader.plan_read_through(
        BusinessQuery(
            capability="fund_data",
            source="auto",
            parameters={"code": "510300", "dataset": "fund_nav"},
            as_of=datetime(2026, 12, 17, 15, 0, tzinfo=UTC),
        )
    )
    assert p_fund_pit is None


def test_p0_commercial_sync_resolves_open_sync_gaps(tmp_path: Path, monkeypatch) -> None:
    lake_root, db_path = _setup_lake(tmp_path)
    with connect_research(db_path=db_path, readonly=False) as conn:
        record_sync_gap(
            conn,
            dataset_key="commercial:barra_cne6_risk_daily",
            symbol="__MARKET__",
            missing_date="2026-12-13",
            reason="manual_required_commercial_pat",
        )
        conn.commit()

    import research_engine.ingest.backfill_commercial_full_market as mod

    monkeypatch.setattr(
        mod,
        "sync_bond_and_yield_curve_pit",
        lambda **_kw: {"status": "succeeded"},
    )
    monkeypatch.setattr(
        mod,
        "probe_rwb_commercial_readiness",
        lambda **_kw: {"authorized": True, "harness_url": "http://127.0.0.1:8088"},
    )
    monkeypatch.setattr(mod, "sync_huayuan_cne6_risk", lambda **_kw: {"status": "succeeded"})
    monkeypatch.setattr(mod, "sync_guosheng_rotation", lambda **_kw: {"status": "succeeded"})
    monkeypatch.setattr(
        mod, "sync_zhiqiu_consensus_and_reports", lambda **_kw: {"status": "succeeded"}
    )
    monkeypatch.setattr(
        mod, "sync_tinysoft_margin_full_market", lambda **_kw: {"status": "succeeded"}
    )

    out = run_daily_commercial_and_bond_incremental(
        db_path=db_path,
        lake_root=lake_root,
        dry_run=False,
        export_parquet=False,
        today=date(2026, 12, 19),
    )
    assert out["status"] == "OK"

    with connect_research(db_path=db_path, readonly=True) as conn:
        state = conn.execute(
            "SELECT state FROM sync_gaps WHERE dataset_key = 'commercial:barra_cne6_risk_daily'"
        ).fetchone()[0]
    assert state == "resolved"


def test_p1_pre_market_runs_overseas_sync_hook(tmp_path: Path) -> None:
    _lake_root, db_path = _setup_lake(tmp_path)
    wiki_root = tmp_path / "wiki"
    wiki_root.mkdir()
    called: list[bool] = []

    def fake_overseas(**kwargs):
        called.append(True)
        return {
            "status": "succeeded",
            "stages": {"hk_us_full_market_daily": {"hk_stocks_written": 10}},
        }

    out = run_pre_market(
        db_path=db_path,
        wiki_root=wiki_root,
        dry_run=False,
        enable_live_network=False,
        overseas_sync_fn=fake_overseas,
    )
    assert called == [True]
    assert out["status"] == "OK"
    assert out["overseas_sync"]["status"] == "succeeded"
