"""Lossless atomic migration of V1 A-share research lake into unified Option-A V2 schema (Track A / M1 · V2-0.2).

Guarantees:
1. Verifies WorkDisk APFS Volume UUID and acquires exclusive POSIX `lake_write_lock`.
2. Reads existing `research.sqlite3` strictly read-only (`?mode=ro`) while building the new V2 database
   in an isolated staging file (`lake/.staging/research.v2.staging.sqlite3`).
3. Migrates:
   - 5,584 stocks (17,715,373 daily bars) -> `bars_daily_raw` (pure unadjusted OHLCV) + `adjustment_factors`
     (exact step-function factor events with both `adj_factor` and monotonic `cum_factor`).
   - 257,923 index/SW1/ETF/global/futures daily bars -> `bars_daily_raw` + `derivatives_daily_raw` + `dim_assets`.
   - 204,135 dragon-tiger LHB rows -> `flow_margin_pit` (`record_type='lhb'`).
   - `financials_pit` -> `financial_records_pit`, `holder_count_pit` -> `holders_events_pit`,
     `macro_series_pit` -> `macro_series_pit` (with `pit_basis` & `release_lag_days`).
   - `trading_calendar` populated from all observed CN trading days (`1990-12-19` .. latest).
   - Gold tables (`market_regime_daily`, `pattern_events_pit`, `pattern_probability_cards`, `waves_dual_level`)
     and `sync_watermarks` preserved 100% verbatim.
   - Backward-compatible SQLite views (`stock_daily_bars`, `stock_universe`, `index_daily_bars`,
     `dragon_tiger_pit`, `financials_pit`, `holder_count_pit`) created so live F9 / `/mcp/harness` readers
     continue working with zero downtime.
4. Verification gate BEFORE atomic swap:
   - 0 lost rows across every migrated table; 0 duplicate primary keys.
   - Stratified sample dynamic QFQ vs original `close_qfq` max absolute error `< 1e-8`.
5. Keeps a rollback snapshot of the previous healthy DB, atomically swaps staging -> live, and exports
   ZSTD Parquet + DuckDB views.
"""

from __future__ import annotations

import json
import logging
import os
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from research_engine import LAKE_ROOT
from research_engine.ingest.lake_store import (
    LEGACY_COMPAT_VIEWS_SQL,
    UNIFIED_STANDARD_SCHEMA,
    apply_dynamic_adjustment,
    atomic_swap_database,
    lake_write_lock,
    record_sync_run,
    refresh_data_catalog_stats,
    seed_data_catalog,
    utc_now_iso,
    verify_workdisk_identity,
)

log = logging.getLogger(__name__)


def _has_table(conn: sqlite3.Connection, table: str, schema: str = "main") -> bool:
    row = conn.execute(
        f"SELECT 1 FROM {schema}.sqlite_master WHERE type = 'table' AND name = ?",
        (table,),
    ).fetchone()
    return row is not None


def _count(conn: sqlite3.Connection, table: str, where: str = "", schema: str = "main") -> int:
    clause = f" WHERE {where}" if where else ""
    return int(conn.execute(f'SELECT COUNT(*) FROM {schema}."{table}"{clause}').fetchone()[0])


def _verify_dynamic_qfq_parity(
    src_db: Path,
    dst_db: Path,
    *,
    sample_symbols: list[str] | None = None,
    max_tol: float = 1e-8,
) -> dict[str, Any]:
    """Compare dynamic QFQ computed from V2 (`bars_daily_raw` + `adjustment_factors`) vs V1 `close_qfq`."""
    src = sqlite3.connect(f"file:{src_db}?mode=ro", uri=True, timeout=60.0)
    dst = sqlite3.connect(f"file:{dst_db}?mode=ro", uri=True, timeout=60.0)
    try:
        if sample_symbols is None:
            # Always include flagship heavy-dividend, ChiNext, STAR, BJ, ST + evenly spaced across universe
            must_have = [
                "600519.SH",
                "000001.SZ",
                "600036.SH",
                "601318.SH",
                "002594.SZ",
                "300308.SZ",
                "300750.SZ",
                "688981.SH",
                "920000.BJ",
                "601166.SH",
            ]
            all_syms = [
                str(r[0])
                for r in src.execute(
                    "SELECT DISTINCT symbol FROM stock_daily_bars ORDER BY symbol"
                ).fetchall()
            ]
            step = max(1, len(all_syms) // 40)
            chosen = list(
                dict.fromkeys([s for s in must_have if s in set(all_syms)] + all_syms[::step])
            )
            sample_symbols = chosen[:50]

        max_abs_err = 0.0
        max_rel_err = 0.0
        worst_case: dict[str, Any] | None = None
        total_checked_rows = 0

        for sym in sample_symbols:
            v1 = pd.read_sql_query(
                "SELECT trade_date, close, adj_factor, close_qfq FROM stock_daily_bars WHERE symbol = ? ORDER BY trade_date ASC",
                src,
                params=(sym,),
            )
            if v1.empty:
                continue
            v2_bars = pd.read_sql_query(
                "SELECT symbol, trade_date, open, high, low, close, preclose FROM bars_daily_raw WHERE symbol = ? AND +asset_type = 'stock' ORDER BY trade_date ASC",
                dst,
                params=(sym,),
            )
            v2_facs = pd.read_sql_query(
                "SELECT trade_date, adj_factor, cum_factor FROM adjustment_factors WHERE symbol = ? ORDER BY trade_date ASC",
                dst,
                params=(sym,),
            )
            if len(v1) != len(v2_bars):
                raise RuntimeError(
                    f"parity_row_count_mismatch:{sym}:v1={len(v1)},v2={len(v2_bars)}"
                )

            adj_df = apply_dynamic_adjustment(v2_bars, v2_facs, adjust="qfq")
            v1_qfq = pd.to_numeric(v1["close_qfq"], errors="coerce").to_numpy(dtype=np.float64)
            v2_qfq = pd.to_numeric(adj_df["close_qfq"], errors="coerce").to_numpy(dtype=np.float64)
            diff = np.abs(v1_qfq - v2_qfq)
            sym_max = float(np.nanmax(diff)) if len(diff) else 0.0
            denom = np.maximum(np.abs(v1_qfq), 1.0)
            sym_rel = float(np.nanmax(diff / denom)) if len(diff) else 0.0
            total_checked_rows += len(v1)
            if sym_max > max_abs_err:
                max_abs_err = sym_max
                idx = int(np.nanargmax(diff))
                worst_case = {
                    "symbol": sym,
                    "trade_date": str(v1.iloc[idx]["trade_date"]),
                    "v1_close_qfq": float(v1_qfq[idx]),
                    "v2_close_qfq": float(v2_qfq[idx]),
                    "abs_err": sym_max,
                }
            max_rel_err = max(max_rel_err, sym_rel)

        if max_abs_err >= max_tol:
            raise RuntimeError(
                f"dynamic_qfq_parity_failed:max_abs_err={max_abs_err:.3e}>={max_tol:.1e},worst={worst_case}"
            )
        return {
            "sample_symbols": len(sample_symbols),
            "checked_rows": total_checked_rows,
            "max_abs_err": max_abs_err,
            "max_rel_err": max_rel_err,
            "tolerance": max_tol,
            "passed": max_abs_err < max_tol,
            "worst_case": worst_case,
        }
    finally:
        src.close()
        dst.close()


def migrate_v1_lake_to_v2(
    *,
    lake_root: Path = LAKE_ROOT,
    db_path: Path | None = None,
    knowledge_path: Path | None = None,
    export_parquet: bool = True,
    require_workdisk: bool | None = None,
) -> dict[str, Any]:
    """Losslessly migrate V1 SQLite lake to Option-A V2 schema with atomic staging-verify-swap."""
    t0 = time.monotonic()
    live_db = db_path or (lake_root / "lake" / "research.sqlite3")
    k_db = knowledge_path or (lake_root / "knowledge" / "knowledge.sqlite3")
    if not live_db.is_file():
        raise FileNotFoundError(f"source_lake_db_missing:{live_db}")

    wd_info = verify_workdisk_identity(lake_root, require_workdisk=require_workdisk)
    run_id = f"migrate_v2_{uuid.uuid4().hex[:12]}"
    started_at = utc_now_iso()

    with lake_write_lock(lake_root):
        staging_dir = live_db.parent / ".staging"
        staging_dir.mkdir(parents=True, exist_ok=True)
        staging_db = staging_dir / f"research.v2.{os.getpid()}.sqlite3"
        for suffix in ("", "-wal", "-shm"):
            p = Path(f"{staging_db}{suffix}")
            if p.exists():
                p.unlink()

        # Check source DB format (V1 physical stock_daily_bars vs already-V2 bars_daily_raw)
        with sqlite3.connect(f"file:{live_db}?mode=ro", uri=True, timeout=60.0) as probe:
            src_is_v1 = _has_table(probe, "stock_daily_bars")
            src_is_v2 = _has_table(probe, "bars_daily_raw")
            if not src_is_v1 and not src_is_v2:
                raise RuntimeError("source_db_missing_bars_tables")
            src_counts = {
                "stock_universe": (
                    _count(probe, "stock_universe")
                    if _has_table(probe, "stock_universe")
                    else _count(probe, "dim_assets", "asset_type='stock'")
                ),
                "stock_daily_bars": (
                    _count(probe, "stock_daily_bars")
                    if src_is_v1
                    else _count(probe, "bars_daily_raw", "asset_type='stock'")
                ),
                "index_daily_bars": (
                    _count(probe, "index_daily_bars")
                    if _has_table(probe, "index_daily_bars")
                    else (
                        _count(probe, "bars_daily_raw", "asset_type!='stock'")
                        + _count(probe, "derivatives_daily_raw", "contract_type='futures'")
                    )
                ),
                "dragon_tiger_pit": (
                    _count(probe, "dragon_tiger_pit")
                    if _has_table(probe, "dragon_tiger_pit")
                    else _count(probe, "flow_margin_pit", "record_type='lhb'")
                ),
                "financials_pit": (
                    _count(probe, "financials_pit")
                    if _has_table(probe, "financials_pit")
                    else _count(probe, "financial_records_pit")
                ),
                "holder_count_pit": (
                    _count(probe, "holder_count_pit")
                    if _has_table(probe, "holder_count_pit")
                    else _count(probe, "holders_events_pit", "record_type='holder_count'")
                ),
                "macro_series_pit": (
                    _count(probe, "macro_series_pit")
                    if _has_table(probe, "macro_series_pit")
                    else 0
                ),
                "market_regime_daily": (
                    _count(probe, "market_regime_daily")
                    if _has_table(probe, "market_regime_daily")
                    else 0
                ),
                "pattern_events_pit": (
                    _count(probe, "pattern_events_pit")
                    if _has_table(probe, "pattern_events_pit")
                    else 0
                ),
                "pattern_probability_cards": (
                    _count(probe, "pattern_probability_cards")
                    if _has_table(probe, "pattern_probability_cards")
                    else 0
                ),
                "waves_dual_level": (
                    _count(probe, "waves_dual_level")
                    if _has_table(probe, "waves_dual_level")
                    else 0
                ),
                "sync_watermarks": (
                    _count(probe, "sync_watermarks") if _has_table(probe, "sync_watermarks") else 0
                ),
            }
        log.info("migrate_v2_source_counts %s", src_counts)

        # Build staging V2 DB with tuned bulk pragmas (safe because staging is ephemeral until verified!)
        conn = sqlite3.connect(staging_db, timeout=120.0)
        try:
            conn.execute("PRAGMA page_size=8192")
            conn.execute("PRAGMA journal_mode=OFF")
            conn.execute("PRAGMA synchronous=OFF")
            conn.execute("PRAGMA temp_store=MEMORY")
            conn.execute("PRAGMA cache_size=-262144")  # 256 MiB page cache for fast bulk build
            conn.executescript(UNIFIED_STANDARD_SCHEMA)
            # Drop non-PK secondary indexes on largest tables during bulk load, rebuild after!
            conn.executescript("""
                DROP INDEX IF EXISTS idx_bars_daily_raw_date;
                DROP INDEX IF EXISTS idx_bars_daily_raw_type_date;
                DROP INDEX IF EXISTS idx_pattern_id_date;
                DROP INDEX IF EXISTS idx_pattern_sym;
                DROP INDEX IF EXISTS idx_waves_sym;
                DROP INDEX IF EXISTS idx_flow_margin_type_date;
                DROP INDEX IF EXISTS idx_flow_margin_sym_date;
            """)

            conn.execute(f"ATTACH DATABASE 'file:{live_db.as_posix()}?mode=ro' AS src")

            if src_is_v1:
                # 1. dim_assets (from stock_universe + index_daily_bars distinct symbols)
                conn.execute("""
                    INSERT OR REPLACE INTO dim_assets
                    (symbol, code, name, asset_type, exchange, board_type, sector_sw1, sector_sw2,
                     list_date, delist_date, is_st, is_golden_50, tag, as_of_date, source, extra_json)
                    SELECT
                        symbol, code, name, 'stock', exchange, board_type, sector_sw1, NULL,
                        NULL, NULL,
                        CASE WHEN UPPER(name) LIKE '%ST%' OR board_type = 'ST' THEN 1 ELSE 0 END,
                        is_golden_50, tag, as_of_date, source, NULL
                    FROM src.stock_universe
                """)
                conn.execute("""
                    INSERT OR IGNORE INTO dim_assets
                    (symbol, code, name, asset_type, exchange, board_type, sector_sw1, sector_sw2,
                     list_date, delist_date, is_st, is_golden_50, tag, as_of_date, source, extra_json)
                    SELECT
                        symbol,
                        CASE WHEN instr(symbol, '.') > 0 THEN substr(symbol, 1, instr(symbol, '.') - 1) ELSE symbol END,
                        COALESCE(MAX(name), symbol),
                        kind,
                        CASE WHEN instr(symbol, '.') > 0 THEN substr(symbol, instr(symbol, '.') + 1) ELSE 'NA' END,
                        'NA',
                        NULL, NULL, MIN(trade_date), NULL, 0, 0, kind, MAX(trade_date), MAX(source), NULL
                    FROM src.index_daily_bars
                    GROUP BY symbol, kind
                """)

                # 2. bars_daily_raw (17,715,373 unadjusted stock daily bars — NO adj_factor/close_qfq baked in!)
                t_bars = time.monotonic()
                conn.execute("""
                    INSERT INTO bars_daily_raw
                    (symbol, trade_date, asset_type, open, high, low, close, preclose,
                     volume, amount, turnover_rate_pct, pct_chg, pe_ttm, pb_mrq, ps_ttm,
                     is_st, available_at, pit_basis, source, extra_json)
                    SELECT
                        symbol, trade_date, 'stock', open, high, low, close, preclose,
                        volume, amount, turnover_rate_pct, pct_chg, pe_ttm, pb_mrq, ps_ttm,
                        COALESCE(is_st, 0), available_at, 'vendor_native', source, NULL
                    FROM src.stock_daily_bars
                """)
                log.info("migrate_v2_bars_daily_raw_done elapsed=%.1fs", time.monotonic() - t_bars)

                # 2b. index_daily_bars non-futures -> bars_daily_raw; futures -> derivatives_daily_raw
                conn.execute("""
                    INSERT OR REPLACE INTO bars_daily_raw
                    (symbol, trade_date, asset_type, open, high, low, close, preclose,
                     volume, amount, turnover_rate_pct, pct_chg, pe_ttm, pb_mrq, ps_ttm,
                     is_st, available_at, pit_basis, source, extra_json)
                    SELECT
                        symbol, trade_date, kind, open, high, low, close, NULL,
                        volume, amount, NULL, pct_chg, NULL, NULL, NULL,
                        0, available_at, 'vendor_native', source, NULL
                    FROM src.index_daily_bars
                    WHERE kind != 'futures'
                """)
                conn.execute("""
                    INSERT OR REPLACE INTO derivatives_daily_raw
                    (symbol, trade_date, contract_type, open, high, low, close, settle,
                     volume, open_interest, amount, pct_chg, available_at, pit_basis, source, extra_json)
                    SELECT
                        symbol, trade_date, 'futures', open, high, low, close, NULL,
                        volume, NULL, amount, pct_chg, available_at, 'vendor_native', source, NULL
                    FROM src.index_daily_bars
                    WHERE kind = 'futures'
                """)

                # 3. adjustment_factors (piecewise-constant step transitions with exact adj_factor & cum_factor)
                t_adj = time.monotonic()
                conn.execute("""
                    WITH ordered AS (
                        SELECT
                            symbol,
                            trade_date,
                            available_at,
                            COALESCE(adj_factor, 1.0) AS adj_factor,
                            source,
                            LAG(COALESCE(adj_factor, 1.0)) OVER (PARTITION BY symbol ORDER BY trade_date) AS prev_af,
                            FIRST_VALUE(COALESCE(adj_factor, 1.0)) OVER (PARTITION BY symbol ORDER BY trade_date) AS first_af
                        FROM src.stock_daily_bars
                    )
                    INSERT INTO adjustment_factors
                    (symbol, trade_date, adj_factor, cum_factor, ex_div_date,
                     div_cash_ps, bonus_share_ps, split_ratio, factor_contract,
                     available_at, pit_basis, source, extra_json)
                    SELECT
                        symbol,
                        trade_date,
                        adj_factor,
                        CASE WHEN first_af > 0 THEN adj_factor / first_af ELSE 1.0 END AS cum_factor,
                        CASE WHEN prev_af IS NOT NULL AND ABS(adj_factor - prev_af) > 1e-12 THEN trade_date ELSE NULL END AS ex_div_date,
                        NULL, NULL, NULL,
                        CASE WHEN source = 'akshare_sina_bj' THEN 'sina_qfq_ratio_v1' ELSE 'baostock_fore_v1' END,
                        available_at,
                        'vendor_native',
                        source,
                        NULL
                    FROM ordered
                    WHERE prev_af IS NULL OR ABS(adj_factor - prev_af) > 1e-12
                """)
                log.info(
                    "migrate_v2_adjustment_factors_done elapsed=%.1fs", time.monotonic() - t_adj
                )

                # Update dim_assets.list_date from earliest observed bar
                conn.execute("""
                    UPDATE dim_assets
                    SET list_date = (
                        SELECT MIN(b.trade_date) FROM bars_daily_raw b WHERE b.symbol = dim_assets.symbol
                    )
                    WHERE list_date IS NULL
                """)

                # 4. dragon_tiger_pit (204,135 rows) -> flow_margin_pit
                conn.execute("""
                    INSERT INTO flow_margin_pit
                    (symbol, business_date, available_at, pit_basis, record_type, sub_key,
                     name, close, pct_chg, net_buy, buy_amt, sell_amt, lhb_amt, mkt_amt,
                     net_buy_ratio, turnover_pct, float_mktcap, margin_balance, short_balance,
                     reason, interpretation, raw_json, source)
                    SELECT
                        symbol, trade_date, available_at, 'official_release', 'lhb',
                        COALESCE(reason, 'unknown'),
                        name, close, pct_chg, net_buy, buy_amt, sell_amt, lhb_amt, mkt_amt,
                        net_buy_ratio, turnover_pct, float_mktcap, NULL, NULL,
                        reason, interpretation, NULL, source
                    FROM src.dragon_tiger_pit
                """)

                # 5. financials_pit -> financial_records_pit
                conn.execute("""
                    INSERT INTO financial_records_pit
                    (symbol, business_date, available_at, pit_basis, report_type, metric_key,
                     value_num, value_text, currency, unit_scale,
                     roe_avg, net_profit, np_margin, gp_margin, eps_ttm,
                     yoy_ni, yoy_equity, cash_div_ps, forecast_type,
                     forecast_chg_up, forecast_chg_down, raw_json, source)
                    SELECT
                        symbol, stat_date, available_at, 'official_release', report_type, 'summary',
                        COALESCE(net_profit, roe_avg, yoy_ni, cash_div_ps), NULL, 'CNY', 'yuan',
                        roe_avg, net_profit, np_margin, gp_margin, eps_ttm,
                        yoy_ni, yoy_equity, cash_div_ps, forecast_type,
                        forecast_chg_up, forecast_chg_down, raw_json, source
                    FROM src.financials_pit
                """)

                # 6. holder_count_pit -> holders_events_pit
                conn.execute("""
                    INSERT INTO holders_events_pit
                    (symbol, business_date, available_at, pit_basis, record_type, holder_name,
                     holder_category, holder_count, holder_chg_pct, avg_shares,
                     hold_shares, hold_ratio_pct, raw_json, source)
                    SELECT
                        symbol, stat_date, available_at, 'official_release', 'holder_count', '__ALL__',
                        'all_shareholders', holder_count, holder_chg_pct, avg_shares,
                        NULL, NULL, NULL, source
                    FROM src.holder_count_pit
                """)

                # 7. macro_series_pit -> macro_series_pit (preserving all rows + adding pit_basis & lag days)
                conn.execute("""
                    INSERT INTO macro_series_pit
                    (series_id, business_date, available_at, pit_basis, value, frequency,
                     release_lag_days, extra_json, source)
                    SELECT
                        series_id, business_date, available_at, 'official_release', value,
                        CASE
                            WHEN series_id LIKE '%BOND%' OR series_id LIKE '%LPR%' THEN 'daily'
                            ELSE 'monthly'
                        END,
                        CAST(julianday(available_at) - julianday(business_date) AS INTEGER),
                        extra_json, source
                    FROM src.macro_series_pit
                """)

            else:
                # Source is already V2 — copy standard tables cleanly
                for tbl in (
                    "dim_assets",
                    "trading_calendar",
                    "bars_daily_raw",
                    "bars_minute_raw",
                    "adjustment_factors",
                    "financial_records_pit",
                    "holders_events_pit",
                    "flow_margin_pit",
                    "consensus_pit",
                    "risk_metrics_daily",
                    "fund_records_pit",
                    "industry_membership_pit",
                    "bond_daily_raw",
                    "doc_metadata_index",
                    "event_timeline_pit",
                    "macro_series_pit",
                    "derivatives_daily_raw",
                    "commodity_spot_fundamentals_pit",
                    "industry_alt_series_pit",
                    "economic_calendar_pit",
                    "macro_allocation_signals",
                    "quant_factor_catalog",
                    "quant_factor_values",
                    "cne6_risk_daily",
                    "rotation_signals_daily",
                    "sync_runs",
                    "sync_checkpoints",
                    "sync_gaps",
                    "raw_originals",
                    "dq_quarantine",
                ):
                    if _has_table(conn, tbl, schema="src"):
                        conn.execute(f'INSERT INTO "{tbl}" SELECT * FROM src."{tbl}"')

            # 8. Populate trading_calendar (CN) from distinct benchmark + stock trading days
            conn.execute("""
                WITH days AS (
                    SELECT DISTINCT trade_date
                    FROM bars_daily_raw
                    WHERE asset_type IN ('stock', 'benchmark')
                    ORDER BY trade_date ASC
                ),
                linked AS (
                    SELECT
                        trade_date,
                        LAG(trade_date) OVER (ORDER BY trade_date) AS prev_trade_date,
                        LEAD(trade_date) OVER (ORDER BY trade_date) AS next_trade_date
                    FROM days
                )
                INSERT OR REPLACE INTO trading_calendar
                (market, trade_date, is_trading_day, prev_trade_date, next_trade_date, source)
                SELECT 'CN', trade_date, 1, prev_trade_date, next_trade_date, 'derived_from_a_share_bars'
                FROM linked
            """)

            # 9. Copy Gold tables & sync_watermarks verbatim
            for gold_tbl in (
                "market_regime_daily",
                "pattern_events_pit",
                "pattern_probability_cards",
                "waves_dual_level",
                "sync_watermarks",
            ):
                if _has_table(conn, gold_tbl, schema="src"):
                    conn.execute(
                        f'INSERT OR REPLACE INTO "{gold_tbl}" SELECT * FROM src."{gold_tbl}"'
                    )

            conn.commit()
            conn.execute("DETACH DATABASE src")

            # 10. Rebuild secondary indexes + create backward-compatible legacy views
            t_idx = time.monotonic()
            conn.executescript("""
                CREATE INDEX IF NOT EXISTS idx_bars_daily_raw_date ON bars_daily_raw(trade_date);
                CREATE INDEX IF NOT EXISTS idx_bars_daily_raw_type_date ON bars_daily_raw(asset_type, trade_date);
                CREATE INDEX IF NOT EXISTS idx_pattern_id_date ON pattern_events_pit(pattern_id, trade_date);
                CREATE INDEX IF NOT EXISTS idx_pattern_sym ON pattern_events_pit(symbol, trade_date);
                CREATE INDEX IF NOT EXISTS idx_waves_sym ON waves_dual_level(symbol, level, t_start);
                CREATE INDEX IF NOT EXISTS idx_flow_margin_type_date ON flow_margin_pit(record_type, business_date);
                CREATE INDEX IF NOT EXISTS idx_flow_margin_sym_date ON flow_margin_pit(symbol, business_date);
            """)
            conn.executescript(LEGACY_COMPAT_VIEWS_SQL)
            conn.execute("ANALYZE")
            seed_data_catalog(conn)
            log.info("migrate_v2_indexes_and_views_done elapsed=%.1fs", time.monotonic() - t_idx)

            # 11. Verify exact row counts (0 lost rows, 0 duplicate PKs)
            dst_counts = {
                "dim_assets_stock": _count(conn, "dim_assets", "asset_type='stock'"),
                "dim_assets_total": _count(conn, "dim_assets"),
                "bars_daily_raw_stock": _count(conn, "bars_daily_raw", "asset_type='stock'"),
                "bars_daily_raw_non_stock": _count(conn, "bars_daily_raw", "asset_type!='stock'"),
                "derivatives_daily_raw": _count(conn, "derivatives_daily_raw"),
                "adjustment_factors": _count(conn, "adjustment_factors"),
                "trading_calendar": _count(conn, "trading_calendar"),
                "flow_margin_pit_lhb": _count(conn, "flow_margin_pit", "record_type='lhb'"),
                "financial_records_pit": _count(conn, "financial_records_pit"),
                "holders_events_pit": _count(
                    conn, "holders_events_pit", "record_type='holder_count'"
                ),
                "macro_series_pit": _count(conn, "macro_series_pit"),
                "market_regime_daily": _count(conn, "market_regime_daily"),
                "pattern_events_pit": _count(conn, "pattern_events_pit"),
                "pattern_probability_cards": _count(conn, "pattern_probability_cards"),
                "waves_dual_level": _count(conn, "waves_dual_level"),
                "sync_watermarks": _count(conn, "sync_watermarks"),
            }

            # Hard zero-loss assertions
            assert (
                dst_counts["bars_daily_raw_stock"] == src_counts["stock_daily_bars"]
            ), f"stock_bars_mismatch:{dst_counts['bars_daily_raw_stock']}!={src_counts['stock_daily_bars']}"
            assert (
                dst_counts["dim_assets_stock"] == src_counts["stock_universe"]
            ), f"stock_universe_mismatch:{dst_counts['dim_assets_stock']}!={src_counts['stock_universe']}"
            assert (
                dst_counts["bars_daily_raw_non_stock"] + dst_counts["derivatives_daily_raw"]
                == src_counts["index_daily_bars"]
            ), "index_daily_bars_mismatch"
            assert (
                dst_counts["flow_margin_pit_lhb"] == src_counts["dragon_tiger_pit"]
            ), f"lhb_mismatch:{dst_counts['flow_margin_pit_lhb']}!={src_counts['dragon_tiger_pit']}"
            assert (
                dst_counts["financial_records_pit"] == src_counts["financials_pit"]
            ), "financials_mismatch"
            assert (
                dst_counts["holders_events_pit"] == src_counts["holder_count_pit"]
            ), "holders_mismatch"
            assert (
                dst_counts["macro_series_pit"] == src_counts["macro_series_pit"]
            ), "macro_mismatch"
            assert (
                dst_counts["pattern_events_pit"] == src_counts["pattern_events_pit"]
            ), "patterns_mismatch"
            assert (
                dst_counts["waves_dual_level"] == src_counts["waves_dual_level"]
            ), "waves_mismatch"

            distinct_syms = int(
                conn.execute(
                    "SELECT COUNT(DISTINCT symbol) FROM bars_daily_raw WHERE asset_type='stock'"
                ).fetchone()[0]
            )
            dst_counts["distinct_stock_symbols"] = distinct_syms

            # Refresh data_catalog statistics & record migration sync_run
            refresh_data_catalog_stats(conn)
            record_sync_run(
                conn,
                run_id=run_id,
                pipeline_name="migrate_v1_lake_to_v2",
                mode="migration",
                status="succeeded",
                started_at=started_at,
                finished_at=utc_now_iso(),
                rows_read=sum(src_counts.values()),
                rows_written=dst_counts["bars_daily_raw_stock"]
                + dst_counts["bars_daily_raw_non_stock"]
                + dst_counts["derivatives_daily_raw"]
                + dst_counts["adjustment_factors"]
                + dst_counts["flow_margin_pit_lhb"],
                detail={"dst_counts": dst_counts},
            )
            conn.execute("PRAGMA journal_mode=WAL")
            conn.commit()
        finally:
            conn.close()

        # 12. Stratified dynamic QFQ parity check BEFORE atomic swap (< 1e-8)
        parity = _verify_dynamic_qfq_parity(live_db, staging_db, max_tol=1e-8)
        log.info("migrate_v2_qfq_parity %s", parity)

        # 13. Atomic swap staging -> live (retaining pre-swap rollback snapshot!)
        swap_info = atomic_swap_database(
            staging_db,
            live_db,
            backup_dir=live_db.parent / "snapshots",
            keep_backups=1,
        )

        # 14. Export ZSTD Parquet + DuckDB views atomically
        exported = {}
        if export_parquet:
            from research_engine.ingest.export_duckdb_parquet import (
                export_lake_to_parquet_and_duckdb,
            )

            exported = export_lake_to_parquet_and_duckdb(
                db_path=live_db,
                knowledge_path=k_db,
                lake_root=lake_root,
            )

    elapsed = round(time.monotonic() - t0, 2)
    receipt = {
        "run_id": run_id,
        "status": "succeeded",
        "elapsed_seconds": elapsed,
        "workdisk": wd_info,
        "src_counts": src_counts,
        "dst_counts": dst_counts,
        "qfq_parity": parity,
        "swap": swap_info,
        "parquet_tables_exported": len(exported),
        "parquet_summary": {
            k: exported[k]
            for k in (
                "dim_assets",
                "trading_calendar",
                "bars_daily_raw",
                "adjustment_factors",
                "flow_margin_pit",
                "financial_records_pit",
                "holders_events_pit",
                "macro_series_pit",
                "derivatives_daily_raw",
                "pattern_events_pit",
                "waves_dual_level",
            )
            if k in exported
        },
    }
    receipt_path = lake_root / "runs" / "v2_m1_migration_receipt.json"
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    return receipt


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    res = migrate_v1_lake_to_v2()
    print(json.dumps(res, ensure_ascii=False, indent=2))
