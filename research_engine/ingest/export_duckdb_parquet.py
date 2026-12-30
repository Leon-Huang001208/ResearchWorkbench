"""Mirror unified Option-A SQLite WAL warehouse tables into ZSTD Parquet and DuckDB views atomically."""

from __future__ import annotations

import logging
import os
import sqlite3
from pathlib import Path
from typing import Any

import pandas as pd

from research_engine import DB_PATH, KNOWLEDGE_DB_PATH, LAKE_ROOT
from research_engine.ingest.lake_store import (
    DQ_TABLES,
    EXTENDED_ENTITY_TABLES,
    GOLD_TABLES,
    GOVERNANCE_TABLES,
    STANDARD_ENTITY_TABLES,
    connect_knowledge,
    connect_research,
)

log = logging.getLogger(__name__)

PARQUET_ROOT = LAKE_ROOT / "lake"
DUCKDB_PATH = LAKE_ROOT / "lake" / "research.duckdb"
KNOWLEDGE_DUCKDB_PATH = LAKE_ROOT / "knowledge" / "knowledge.duckdb"

# Layer placement for all Option-A tables
LAYER_MAP: dict[str, str] = {
    # 19 core standard entity tables
    "dim_assets": "bronze",
    "trading_calendar": "bronze",
    "bars_daily_raw": "bronze",
    "bars_minute_raw": "bronze",
    "adjustment_factors": "bronze",
    "financial_records_pit": "bronze",
    "holders_events_pit": "bronze",
    "flow_margin_pit": "bronze",
    "consensus_pit": "bronze",
    "risk_metrics_daily": "silver",
    "fund_records_pit": "bronze",
    "industry_membership_pit": "bronze",
    "bond_daily_raw": "bronze",
    "doc_metadata_index": "bronze",
    "event_timeline_pit": "bronze",
    "macro_series_pit": "bronze",
    "derivatives_daily_raw": "bronze",
    "commodity_spot_fundamentals_pit": "bronze",
    "industry_alt_series_pit": "bronze",
    # 6 extended domain tables
    "economic_calendar_pit": "bronze",
    "macro_allocation_signals": "silver",
    "quant_factor_catalog": "silver",
    "quant_factor_values": "silver",
    "cne6_risk_daily": "silver",
    "rotation_signals_daily": "silver",
    # 6 governance + 1 DQ quarantine
    "data_catalog": "governance",
    "sync_runs": "governance",
    "sync_watermarks": "governance",
    "sync_checkpoints": "governance",
    "sync_gaps": "governance",
    "raw_originals": "governance",
    "dq_quarantine": "governance",
    # Gold empirical tables
    "market_regime_daily": "silver",
    "pattern_events_pit": "silver",
    "waves_dual_level": "gold",
    "pattern_probability_cards": "gold",
    "sector_divergence_events": "gold",
    "veto_flags_daily": "gold",
    "framework_backtest_ledgers": "gold",
    "trade_decision_journal": "gold",
}

ALL_EXPORT_TABLES: tuple[str, ...] = (
    STANDARD_ENTITY_TABLES + EXTENDED_ENTITY_TABLES + GOVERNANCE_TABLES + DQ_TABLES + GOLD_TABLES
)


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def _sqlite_decl_to_arrow(decl_type: str) -> Any:
    """Map SQLite declared column affinity to a concrete PyArrow type (never pa.null())."""
    import pyarrow as pa

    upper = str(decl_type or "").strip().upper()
    if "INT" in upper:
        return pa.int64()
    if any(tok in upper for tok in ("REAL", "FLOA", "DOUB", "NUM", "DEC")):
        return pa.float64()
    if "BLOB" in upper:
        return pa.binary()
    return pa.string()


def _sqlite_arrow_schema(sconn: sqlite3.Connection, table: str) -> Any:
    """Build an explicit PyArrow schema from `PRAGMA table_info` to avoid chunk-1 null-type drift."""
    import pyarrow as pa

    cols = sconn.execute(f'PRAGMA table_info("{table}")').fetchall()
    fields = [pa.field(str(row[1]), _sqlite_decl_to_arrow(str(row[2] or ""))) for row in cols]
    return pa.schema(fields) if fields else None


def _stream_sqlite_table_to_parquet(
    sconn: sqlite3.Connection,
    table: str,
    pq_path: Path,
    chunksize: int = 250_000,
) -> int:
    """Stream arbitrarily large SQLite tables to ZSTD Parquet atomically in bounded memory."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    pq_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = pq_path.with_suffix(f".parquet.tmp.{os.getpid()}")
    writer: pq.ParquetWriter | None = None
    schema: pa.Schema | None = _sqlite_arrow_schema(sconn, table)
    total = 0
    try:
        for chunk in pd.read_sql_query(f'SELECT * FROM "{table}"', sconn, chunksize=chunksize):
            if chunk.empty:
                continue
            if schema is not None:
                tbl = pa.Table.from_pandas(chunk, schema=schema, preserve_index=False, safe=False)
            else:
                tbl = pa.Table.from_pandas(chunk, preserve_index=False)
                schema = tbl.schema
            if writer is None:
                writer = pq.ParquetWriter(str(tmp_path), schema, compression="zstd")
            writer.write_table(tbl)
            total += len(chunk)
        if writer is None:
            empty_df = pd.read_sql_query(f'SELECT * FROM "{table}" LIMIT 0', sconn)
            if schema is not None:
                empty_tbl = pa.Table.from_pandas(
                    empty_df, schema=schema, preserve_index=False, safe=False
                )
                pq.write_table(empty_tbl, str(tmp_path), compression="zstd")
            else:
                empty_df.to_parquet(tmp_path, index=False, compression="zstd")
        else:
            writer.close()
            writer = None
        os.replace(tmp_path, pq_path)
    finally:
        if writer is not None:
            writer.close()
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
    return total


def _register_duckdb_compat_views(con_duck: Any) -> None:
    """Register dynamic backward-compatible views in DuckDB (using fast ASOF JOIN for adjustment_factors)."""
    con_duck.execute("""
        CREATE OR REPLACE VIEW stock_universe AS
        SELECT symbol, code, name, exchange, board_type,
               sector_sw1, tag, is_golden_50, as_of_date, source
        FROM dim_assets
        WHERE asset_type = 'stock';
    """)
    con_duck.execute("""
        CREATE OR REPLACE VIEW stock_daily_bars AS
        WITH factor_bounds AS (
            SELECT
                symbol,
                arg_min(cum_factor, trade_date) AS first_cum_factor,
                arg_max(cum_factor, trade_date) AS latest_cum_factor
            FROM adjustment_factors
            GROUP BY symbol
        )
        SELECT
            b.symbol,
            b.trade_date,
            b.available_at,
            b.open,
            b.high,
            b.low,
            b.close,
            b.preclose,
            b.volume,
            b.amount,
            b.turnover_rate_pct,
            b.pct_chg,
            b.pe_ttm,
            b.pb_mrq,
            b.ps_ttm,
            b.is_st,
            COALESCE(
                COALESCE(a.cum_factor, f.first_cum_factor) / NULLIF(f.latest_cum_factor, 0.0),
                1.0
            ) AS adj_factor,
            b.close * COALESCE(
                COALESCE(a.cum_factor, f.first_cum_factor) / NULLIF(f.latest_cum_factor, 0.0),
                1.0
            ) AS close_qfq,
            b.source
        FROM bars_daily_raw b
        ASOF LEFT JOIN adjustment_factors a
            ON b.symbol = a.symbol AND b.trade_date >= a.trade_date
        LEFT JOIN factor_bounds f
            ON b.symbol = f.symbol
        WHERE b.asset_type = 'stock';
    """)
    con_duck.execute("""
        CREATE OR REPLACE VIEW index_daily_bars AS
        SELECT
            b.symbol,
            COALESCE(d.name, b.symbol) AS name,
            b.asset_type AS kind,
            b.trade_date,
            b.available_at,
            b.open,
            b.high,
            b.low,
            b.close,
            b.volume,
            b.amount,
            b.pct_chg,
            b.source
        FROM bars_daily_raw b
        LEFT JOIN dim_assets d ON d.symbol = b.symbol
        WHERE b.asset_type != 'stock'
        UNION ALL
        SELECT
            f.symbol,
            COALESCE(d.name, f.symbol) AS name,
            'futures' AS kind,
            f.trade_date,
            f.available_at,
            f.open,
            f.high,
            f.low,
            f.close,
            f.volume,
            f.amount,
            f.pct_chg,
            f.source
        FROM derivatives_daily_raw f
        LEFT JOIN dim_assets d ON d.symbol = f.symbol
        WHERE f.contract_type = 'futures';
    """)
    con_duck.execute("""
        CREATE OR REPLACE VIEW financials_pit AS
        SELECT
            symbol,
            business_date AS stat_date,
            available_at,
            report_type,
            roe_avg,
            net_profit,
            np_margin,
            gp_margin,
            eps_ttm,
            yoy_ni,
            yoy_equity,
            cash_div_ps,
            forecast_type,
            forecast_chg_up,
            forecast_chg_down,
            raw_json,
            source
        FROM financial_records_pit;
    """)
    con_duck.execute("""
        CREATE OR REPLACE VIEW holder_count_pit AS
        SELECT
            symbol,
            business_date AS stat_date,
            available_at,
            holder_count,
            holder_chg_pct,
            avg_shares,
            source
        FROM holders_events_pit
        WHERE record_type = 'holder_count';
    """)
    con_duck.execute("""
        CREATE OR REPLACE VIEW dragon_tiger_pit AS
        SELECT
            symbol,
            business_date AS trade_date,
            available_at,
            name,
            close,
            pct_chg,
            net_buy,
            buy_amt,
            sell_amt,
            lhb_amt,
            mkt_amt,
            net_buy_ratio,
            turnover_pct,
            float_mktcap,
            reason,
            interpretation,
            source
        FROM flow_margin_pit
        WHERE record_type = 'lhb';
    """)


def _cleanup_staging_duckdb(path: Path) -> None:
    """Remove temporary DuckDB staging file and any WAL/tmp sidecars safely."""
    for candidate in (path, Path(f"{path}.wal")):
        try:
            if candidate.exists():
                candidate.unlink()
        except OSError as exc:
            log.debug("duckdb_staging_cleanup_failed path=%s error=%s", candidate, exc)


def export_lake_to_parquet_and_duckdb(
    db_path: Path = DB_PATH,
    knowledge_path: Path = KNOWLEDGE_DB_PATH,
    *,
    lake_root: Path | None = None,
    tables: list[str] | None = None,
) -> dict[str, Any]:
    """Export standard + governance + Gold tables to ZSTD Parquet and atomically publish DuckDB views."""
    import duckdb

    root = lake_root or db_path.parent.parent
    parquet_root = root / "lake"
    duckdb_path = parquet_root / "research.duckdb"
    knowledge_duckdb_path = root / "knowledge" / "knowledge.duckdb"
    staging_duckdb = parquet_root / f"research.duckdb.tmp.{os.getpid()}"
    _cleanup_staging_duckdb(staging_duckdb)

    exported: dict[str, dict[str, Any]] = {}
    selected = set(tables) if tables else None
    con_duck = duckdb.connect(str(staging_duckdb))
    published_main = False
    try:
        with connect_research(db_path=db_path, readonly=True) as sconn:
            has_v2 = _table_exists(sconn, "bars_daily_raw")
            export_list = (
                list(ALL_EXPORT_TABLES)
                if has_v2
                else [
                    "stock_universe",
                    "stock_daily_bars",
                    "index_daily_bars",
                    "macro_series_pit",
                    "financials_pit",
                    "holder_count_pit",
                    "dragon_tiger_pit",
                    "market_regime_daily",
                    "pattern_events_pit",
                    "waves_dual_level",
                    "pattern_probability_cards",
                    "sync_watermarks",
                ]
            )
            for table in export_list:
                if not _table_exists(sconn, table):
                    continue
                layer = LAYER_MAP.get(table, "bronze")
                out_dir = parquet_root / layer
                out_dir.mkdir(parents=True, exist_ok=True)
                pq_path = out_dir / f"{table}.parquet"
                if selected is None or table in selected or not pq_path.exists():
                    nrows = _stream_sqlite_table_to_parquet(sconn, table, pq_path)
                else:
                    nrows = int(
                        con_duck.execute(
                            f"SELECT COUNT(*) FROM read_parquet('{pq_path.as_posix()}')"
                        ).fetchone()[0]
                    )
                con_duck.execute(
                    f"CREATE OR REPLACE VIEW {table} AS SELECT * FROM read_parquet('{pq_path.as_posix()}')"
                )
                exported[table] = {
                    "layer": layer,
                    "rows": int(nrows),
                    "parquet_kb": round(pq_path.stat().st_size / 1024.0, 1),
                }
            if has_v2:
                _register_duckdb_compat_views(con_duck)

        if knowledge_path.exists():
            kpq = root / "knowledge" / "wisdom_verification_cards.parquet"
            kpq.parent.mkdir(parents=True, exist_ok=True)
            with connect_knowledge(db_path=knowledge_path, readonly=True) as kconn:
                krows = _stream_sqlite_table_to_parquet(kconn, "wisdom_verification_cards", kpq)
            con_duck.execute(
                f"CREATE OR REPLACE VIEW wisdom_verification_cards AS SELECT * FROM read_parquet('{kpq.as_posix()}')"
            )
            staging_kduck = knowledge_duckdb_path.with_suffix(f".duckdb.tmp.{os.getpid()}")
            _cleanup_staging_duckdb(staging_kduck)
            kduck = duckdb.connect(str(staging_kduck))
            published_knowledge = False
            try:
                kduck.execute(
                    f"CREATE OR REPLACE VIEW wisdom_verification_cards AS SELECT * FROM read_parquet('{kpq.as_posix()}')"
                )
                kduck.close()
                os.replace(staging_kduck, knowledge_duckdb_path)
                published_knowledge = True
            finally:
                try:
                    kduck.close()
                except Exception as exc:  # noqa: BLE001
                    log.debug("duckdb_knowledge_close_ignored error=%s", exc)
                if not published_knowledge:
                    _cleanup_staging_duckdb(staging_kduck)
            exported["wisdom_verification_cards"] = {
                "layer": "knowledge",
                "rows": int(krows),
                "parquet_kb": round(kpq.stat().st_size / 1024.0, 1),
            }
        con_duck.close()
        os.replace(staging_duckdb, duckdb_path)
        published_main = True
    finally:
        try:
            con_duck.close()
        except Exception as exc:  # noqa: BLE001
            log.debug("duckdb_main_close_ignored error=%s", exc)
        if not published_main:
            _cleanup_staging_duckdb(staging_duckdb)

    return exported
