"""Mirror unified Option-A SQLite WAL warehouse tables into ZSTD Parquet and DuckDB views atomically."""

from __future__ import annotations

import logging
import os
import shutil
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
            except OSError as exc:
                log.debug("parquet_tmp_cleanup_failed path=%s error=%s", tmp_path, exc)
    return total


def _escape_sql_literal(value: str) -> str:
    """Escape a SQL single-quoted string literal safely."""
    return value.replace("'", "''")


def _escape_sql_ident(name: str) -> str:
    """Escape a SQL double-quoted identifier safely."""
    return name.replace('"', '""')


def _duckdb_error_types() -> tuple[type[BaseException], ...]:
    """Return narrow DuckDB + I/O error types for safe fallback handling."""
    base: list[type[BaseException]] = [OSError, RuntimeError, ValueError]
    try:
        import duckdb

        err_cls = getattr(duckdb, "Error", None)
        if isinstance(err_cls, type) and issubclass(err_cls, BaseException):
            base.insert(0, err_cls)
    except ImportError:
        pass
    return tuple(base)


def _cleanup_staging_dir(path: Path) -> None:
    """Remove a temporary staging directory safely."""
    if path.exists():
        try:
            shutil.rmtree(path)
        except OSError as exc:
            log.debug("parquet_staging_dir_cleanup_failed path=%s error=%s", path, exc)


def _atomic_replace_dir(tmp_dir: Path, target_dir: Path) -> None:
    """Swap `tmp_dir` into `target_dir` atomically with rollback on rename failure."""
    backup_dir = target_dir.parent / f"{target_dir.name}.bak.{os.getpid()}"
    _cleanup_staging_dir(backup_dir)
    moved_old = False
    try:
        if target_dir.exists():
            os.replace(target_dir, backup_dir)
            moved_old = True
        os.replace(tmp_dir, target_dir)
    except OSError:
        if moved_old and backup_dir.exists() and not target_dir.exists():
            try:
                os.replace(backup_dir, target_dir)
            except OSError as restore_exc:
                log.error(
                    "parquet_hive_dir_restore_failed backup=%s target=%s error=%s",
                    backup_dir,
                    target_dir,
                    restore_exc,
                )
        raise
    else:
        if moved_old:
            _cleanup_staging_dir(backup_dir)


def _has_parquet_files(directory: Path) -> bool:
    return directory.is_dir() and any(directory.rglob("*.parquet"))


def _dir_parquet_size_bytes(directory: Path) -> int:
    if not directory.is_dir():
        return 0
    return sum(p.stat().st_size for p in directory.rglob("*.parquet") if p.is_file())


def _ensure_duckdb_sqlite_extension(
    con_duck: Any,
    *,
    allow_install: bool = False,
) -> bool:
    """Ensure DuckDB's `sqlite_scanner` extension is loaded without hanging offline.

    Checks `duckdb_extensions()` first with `autoinstall_known_extensions=false` unless
    `allow_install=True`. Returns True when `sqlite` is loaded and ready to ATTACH.
    """
    err_types = _duckdb_error_types()
    try:
        if not allow_install:
            con_duck.execute("SET autoinstall_known_extensions=false;")
        rows = con_duck.execute(
            "SELECT extension_name, installed, loaded "
            "FROM duckdb_extensions() "
            "WHERE extension_name IN ('sqlite', 'sqlite_scanner')"
        ).fetchall()
        is_loaded = any(bool(r[2]) for r in rows)
        is_installed = any(bool(r[1]) for r in rows)
        if is_loaded:
            return True
        if is_installed:
            con_duck.execute("LOAD sqlite;")
            return True
        if allow_install:
            log.info("duckdb_sqlite_extension_installing")
            con_duck.execute("INSTALL sqlite;")
            con_duck.execute("LOAD sqlite;")
            return True
        log.info("duckdb_sqlite_extension_unavailable_fallback_pyarrow")
        return False
    except err_types as exc:
        log.warning("duckdb_sqlite_extension_load_failed error=%s", exc)
        return False


def _attach_sqlite_readonly(
    con_duck: Any,
    db_path: Path,
    alias: str = "src_sqlite",
    *,
    allow_install: bool = False,
) -> bool:
    """Attach a SQLite database read-only via DuckDB `sqlite_scanner`."""
    if not _ensure_duckdb_sqlite_extension(con_duck, allow_install=allow_install):
        return False
    err_types = _duckdb_error_types()
    escaped_path = _escape_sql_literal(db_path.as_posix())
    escaped_alias = _escape_sql_ident(alias)
    try:
        con_duck.execute(
            f"ATTACH '{escaped_path}' AS \"{escaped_alias}\" (TYPE SQLITE, READ_ONLY);"
        )
        return True
    except err_types as exc:
        log.warning(
            "duckdb_sqlite_attach_failed db_path=%s alias=%s error=%s",
            db_path,
            alias,
            exc,
        )
        return False


def _detach_sqlite_safely(con_duck: Any, alias: str = "src_sqlite") -> None:
    """Detach a previously attached SQLite database cleanly before closing DuckDB."""
    err_types = _duckdb_error_types()
    escaped_alias = _escape_sql_ident(alias)
    try:
        con_duck.execute(f'DETACH "{escaped_alias}";')
    except err_types as exc:
        log.debug("duckdb_sqlite_detach_ignored alias=%s error=%s", alias, exc)


def _export_sqlite_table_via_duckdb(
    con_duck: Any,
    alias: str,
    table: str,
    pq_path: Path,
) -> int:
    """Fast native DuckDB `sqlite_scanner` -> ZSTD Parquet atomic export."""
    pq_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = pq_path.with_suffix(f".parquet.tmp.{os.getpid()}")
    escaped_alias = _escape_sql_ident(alias)
    escaped_table = _escape_sql_ident(table)
    escaped_tmp = _escape_sql_literal(tmp_path.as_posix())
    try:
        row = con_duck.execute(
            f'COPY (SELECT * FROM "{escaped_alias}"."{escaped_table}") '
            f"TO '{escaped_tmp}' (FORMAT PARQUET, COMPRESSION ZSTD);"
        ).fetchone()
        nrows = int(row[0]) if row and row[0] is not None else 0
        os.replace(tmp_path, pq_path)
        return nrows
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError as exc:
                log.debug("duckdb_parquet_tmp_cleanup_failed path=%s error=%s", tmp_path, exc)


def _export_sqlite_table_hive_via_duckdb(
    con_duck: Any,
    alias: str,
    table: str,
    hive_dir: Path,
    *,
    partition_col: str = "trade_date",
) -> int:
    """Fast native DuckDB `sqlite_scanner` -> Hive year-partitioned ZSTD Parquet atomic export."""
    hive_dir.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = hive_dir.parent / f"{hive_dir.name}.tmp.{os.getpid()}"
    _cleanup_staging_dir(tmp_dir)
    escaped_alias = _escape_sql_ident(alias)
    escaped_table = _escape_sql_ident(table)
    escaped_col = _escape_sql_ident(partition_col)
    escaped_tmp_dir = _escape_sql_literal(tmp_dir.as_posix())
    try:
        row = con_duck.execute(
            f"COPY ("
            f"SELECT *, "
            f'CASE WHEN "{escaped_col}" IS NOT NULL '
            f'AND length(CAST("{escaped_col}" AS VARCHAR)) >= 4 '
            f'THEN substr(CAST("{escaped_col}" AS VARCHAR), 1, 4) '
            f"ELSE 'unknown' END AS year "
            f'FROM "{escaped_alias}"."{escaped_table}"'
            f") TO '{escaped_tmp_dir}' "
            f"(FORMAT PARQUET, COMPRESSION ZSTD, PARTITION_BY (year), OVERWRITE_OR_IGNORE);"
        ).fetchone()
        nrows = int(row[0]) if row and row[0] is not None else 0
        if nrows == 0 or not _has_parquet_files(tmp_dir):
            empty_part = tmp_dir / "year=0000" / "data_0.parquet"
            empty_part.parent.mkdir(parents=True, exist_ok=True)
            escaped_empty = _escape_sql_literal(empty_part.as_posix())
            con_duck.execute(
                f'COPY (SELECT * FROM "{escaped_alias}"."{escaped_table}" LIMIT 0) '
                f"TO '{escaped_empty}' (FORMAT PARQUET, COMPRESSION ZSTD);"
            )
        _atomic_replace_dir(tmp_dir, hive_dir)
        return nrows
    finally:
        _cleanup_staging_dir(tmp_dir)


def _stream_sqlite_table_to_hive_parquet(
    sconn: sqlite3.Connection,
    table: str,
    hive_dir: Path,
    *,
    partition_col: str = "trade_date",
    chunksize: int = 250_000,
) -> int:
    """Explicit-schema PyArrow streamer writing Hive year-partitioned ZSTD Parquet atomically."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    hive_dir.parent.mkdir(parents=True, exist_ok=True)
    tmp_dir = hive_dir.parent / f"{hive_dir.name}.tmp.{os.getpid()}"
    _cleanup_staging_dir(tmp_dir)
    schema: pa.Schema | None = _sqlite_arrow_schema(sconn, table)
    writers: dict[str, pq.ParquetWriter] = {}
    total = 0
    try:
        for chunk in pd.read_sql_query(f'SELECT * FROM "{table}"', sconn, chunksize=chunksize):
            if chunk.empty:
                continue
            raw_years = chunk[partition_col].fillna("").astype(str).str.slice(0, 4)
            years = raw_years.where(raw_years.str.len() == 4, "unknown")
            for yr, grp in chunk.groupby(years, sort=False):
                yr_str = str(yr)
                if schema is not None:
                    tbl = pa.Table.from_pandas(grp, schema=schema, preserve_index=False, safe=False)
                else:
                    tbl = pa.Table.from_pandas(grp, preserve_index=False)
                    schema = tbl.schema
                writer = writers.get(yr_str)
                if writer is None:
                    part_path = tmp_dir / f"year={yr_str}" / "data_0.parquet"
                    part_path.parent.mkdir(parents=True, exist_ok=True)
                    writer = pq.ParquetWriter(str(part_path), schema, compression="zstd")
                    writers[yr_str] = writer
                writer.write_table(tbl)
                total += len(grp)

        for writer in writers.values():
            writer.close()
        writers.clear()

        if total == 0:
            empty_df = pd.read_sql_query(f'SELECT * FROM "{table}" LIMIT 0', sconn)
            empty_part = tmp_dir / "year=0000" / "data_0.parquet"
            empty_part.parent.mkdir(parents=True, exist_ok=True)
            if schema is not None:
                empty_tbl = pa.Table.from_pandas(
                    empty_df, schema=schema, preserve_index=False, safe=False
                )
                pq.write_table(empty_tbl, str(empty_part), compression="zstd")
            else:
                empty_df.to_parquet(empty_part, index=False, compression="zstd")

        _atomic_replace_dir(tmp_dir, hive_dir)
    finally:
        for writer in writers.values():
            try:
                writer.close()
            except OSError as exc:
                log.debug("hive_writer_close_failed error=%s", exc)
        _cleanup_staging_dir(tmp_dir)
    return total


def _export_table_with_fallback(
    *,
    con_duck: Any,
    sqlite_attached: bool,
    sqlite_alias: str,
    sconn: sqlite3.Connection,
    table: str,
    pq_path: Path,
    hive_dir: Path | None = None,
) -> tuple[int, str]:
    """Export one table via DuckDB native sqlite_scanner with clean PyArrow streamer fallback."""
    err_types = _duckdb_error_types()
    if sqlite_attached:
        try:
            if hive_dir is not None:
                nrows = _export_sqlite_table_hive_via_duckdb(
                    con_duck, sqlite_alias, table, hive_dir
                )
            else:
                nrows = _export_sqlite_table_via_duckdb(con_duck, sqlite_alias, table, pq_path)
            return nrows, "duckdb_sqlite"
        except err_types as exc:
            log.warning(
                "duckdb_native_export_fallback_pyarrow table=%s hive=%s error=%s",
                table,
                hive_dir is not None,
                exc,
            )

    if hive_dir is not None:
        nrows = _stream_sqlite_table_to_hive_parquet(sconn, table, hive_dir)
    else:
        nrows = _stream_sqlite_table_to_parquet(sconn, table, pq_path)
    return nrows, "pyarrow_stream"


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
    use_duckdb_sqlite: bool = True,
    allow_sqlite_install: bool = False,
    hive_partition_bars: bool | None = None,
) -> dict[str, Any]:
    """Export standard + governance + Gold tables to ZSTD Parquet and atomically publish DuckDB views.

    Uses DuckDB native `sqlite_scanner` (`ATTACH ... (TYPE SQLITE, READ_ONLY)` + `COPY ... TO ...
    (FORMAT PARQUET, COMPRESSION ZSTD)`) when available, with automatic fallback to the explicit-
    schema PyArrow streamer. When `hive_partition_bars=True` (or `RWB_EXPORT_HIVE_BARS=1`),
    `bars_daily_raw` is exported as year-partitioned Hive Parquet while preserving backward-
    compatible `bars_daily_raw` DuckDB view and legacy compat views.
    """
    import duckdb

    root = lake_root or db_path.parent.parent
    parquet_root = root / "lake"
    duckdb_path = parquet_root / "research.duckdb"
    knowledge_duckdb_path = root / "knowledge" / "knowledge.duckdb"
    staging_duckdb = parquet_root / f"research.duckdb.tmp.{os.getpid()}"
    _cleanup_staging_duckdb(staging_duckdb)

    if hive_partition_bars is None:
        use_hive_bars = os.environ.get("RWB_EXPORT_HIVE_BARS", "").strip().lower() in {
            "1",
            "true",
            "yes",
        }
    else:
        use_hive_bars = bool(hive_partition_bars)

    effective_allow_install = bool(
        allow_sqlite_install
        or os.environ.get("RWB_DUCKDB_ALLOW_SQLITE_INSTALL", "").strip().lower()
        in {"1", "true", "yes"}
    )

    exported: dict[str, dict[str, Any]] = {}
    selected = set(tables) if tables else None
    con_duck = duckdb.connect(str(staging_duckdb))
    published_main = False
    main_sqlite_attached = False
    knowledge_sqlite_attached = False
    close_errors = _duckdb_error_types()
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
            if use_duckdb_sqlite:
                main_sqlite_attached = _attach_sqlite_readonly(
                    con_duck,
                    db_path,
                    alias="src_sqlite",
                    allow_install=effective_allow_install,
                )

            try:
                for table in export_list:
                    if not _table_exists(sconn, table):
                        continue
                    layer = LAYER_MAP.get(table, "bronze")
                    out_dir = parquet_root / layer
                    out_dir.mkdir(parents=True, exist_ok=True)
                    pq_path = out_dir / f"{table}.parquet"
                    is_hive_table = bool(use_hive_bars and table == "bars_daily_raw")

                    if is_hive_table:
                        hive_dir = out_dir / "bars_daily_raw_hive"
                        hive_glob = _escape_sql_literal(f"{hive_dir.as_posix()}/**/*.parquet")
                        if (
                            selected is None
                            or table in selected
                            or not _has_parquet_files(hive_dir)
                        ):
                            nrows, engine_used = _export_table_with_fallback(
                                con_duck=con_duck,
                                sqlite_attached=main_sqlite_attached,
                                sqlite_alias="src_sqlite",
                                sconn=sconn,
                                table=table,
                                pq_path=pq_path,
                                hive_dir=hive_dir,
                            )
                        else:
                            nrows = int(
                                con_duck.execute(
                                    f"SELECT COUNT(*) FROM read_parquet('{hive_glob}', hive_partitioning=true)"
                                ).fetchone()[0]
                            )
                            engine_used = "cached"
                        con_duck.execute(
                            f"CREATE OR REPLACE VIEW {table} AS "
                            f"SELECT * EXCLUDE (year) FROM read_parquet('{hive_glob}', hive_partitioning=true)"
                        )
                        con_duck.execute(
                            f"CREATE OR REPLACE VIEW {table}_hive AS "
                            f"SELECT * FROM read_parquet('{hive_glob}', hive_partitioning=true)"
                        )
                        exported[table] = {
                            "layer": layer,
                            "rows": int(nrows),
                            "parquet_kb": round(_dir_parquet_size_bytes(hive_dir) / 1024.0, 1),
                            "hive_partitioned": True,
                            "engine": engine_used,
                        }
                        continue

                    if selected is None or table in selected or not pq_path.exists():
                        nrows, engine_used = _export_table_with_fallback(
                            con_duck=con_duck,
                            sqlite_attached=main_sqlite_attached,
                            sqlite_alias="src_sqlite",
                            sconn=sconn,
                            table=table,
                            pq_path=pq_path,
                        )
                    else:
                        escaped_pq = _escape_sql_literal(pq_path.as_posix())
                        nrows = int(
                            con_duck.execute(
                                f"SELECT COUNT(*) FROM read_parquet('{escaped_pq}')"
                            ).fetchone()[0]
                        )
                        engine_used = "cached"
                    escaped_pq = _escape_sql_literal(pq_path.as_posix())
                    con_duck.execute(
                        f"CREATE OR REPLACE VIEW {table} AS SELECT * FROM read_parquet('{escaped_pq}')"
                    )
                    exported[table] = {
                        "layer": layer,
                        "rows": int(nrows),
                        "parquet_kb": round(pq_path.stat().st_size / 1024.0, 1),
                        "engine": engine_used,
                    }
            finally:
                if main_sqlite_attached:
                    _detach_sqlite_safely(con_duck, alias="src_sqlite")
                    main_sqlite_attached = False

            if has_v2:
                _register_duckdb_compat_views(con_duck)

        if knowledge_path.exists():
            kpq = root / "knowledge" / "wisdom_verification_cards.parquet"
            kpq.parent.mkdir(parents=True, exist_ok=True)
            with connect_knowledge(db_path=knowledge_path, readonly=True) as kconn:
                if use_duckdb_sqlite:
                    knowledge_sqlite_attached = _attach_sqlite_readonly(
                        con_duck,
                        knowledge_path,
                        alias="src_knowledge",
                        allow_install=effective_allow_install,
                    )
                try:
                    krows, k_engine = _export_table_with_fallback(
                        con_duck=con_duck,
                        sqlite_attached=knowledge_sqlite_attached,
                        sqlite_alias="src_knowledge",
                        sconn=kconn,
                        table="wisdom_verification_cards",
                        pq_path=kpq,
                    )
                finally:
                    if knowledge_sqlite_attached:
                        _detach_sqlite_safely(con_duck, alias="src_knowledge")
                        knowledge_sqlite_attached = False
            escaped_kpq = _escape_sql_literal(kpq.as_posix())
            con_duck.execute(
                f"CREATE OR REPLACE VIEW wisdom_verification_cards AS SELECT * FROM read_parquet('{escaped_kpq}')"
            )
            staging_kduck = knowledge_duckdb_path.with_suffix(f".duckdb.tmp.{os.getpid()}")
            _cleanup_staging_duckdb(staging_kduck)
            kduck = duckdb.connect(str(staging_kduck))
            published_knowledge = False
            try:
                kduck.execute(
                    f"CREATE OR REPLACE VIEW wisdom_verification_cards AS SELECT * FROM read_parquet('{escaped_kpq}')"
                )
                kduck.close()
                os.replace(staging_kduck, knowledge_duckdb_path)
                published_knowledge = True
            finally:
                try:
                    kduck.close()
                except close_errors as exc:
                    log.debug("duckdb_knowledge_close_ignored error=%s", exc)
                if not published_knowledge:
                    _cleanup_staging_duckdb(staging_kduck)
            exported["wisdom_verification_cards"] = {
                "layer": "knowledge",
                "rows": int(krows),
                "parquet_kb": round(kpq.stat().st_size / 1024.0, 1),
                "engine": k_engine,
            }
        con_duck.close()
        os.replace(staging_duckdb, duckdb_path)
        published_main = True
        log.info(
            "parquet_duckdb_export_complete tables=%d hive_bars=%s duckdb_path=%s",
            len(exported),
            use_hive_bars,
            duckdb_path,
        )
    finally:
        if main_sqlite_attached:
            _detach_sqlite_safely(con_duck, alias="src_sqlite")
        if knowledge_sqlite_attached:
            _detach_sqlite_safely(con_duck, alias="src_knowledge")
        try:
            con_duck.close()
        except close_errors as exc:
            log.debug("duckdb_main_close_ignored error=%s", exc)
        if not published_main:
            _cleanup_staging_duckdb(staging_duckdb)

    return exported
