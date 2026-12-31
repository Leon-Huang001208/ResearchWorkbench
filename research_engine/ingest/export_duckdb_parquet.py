"""Mirror unified Option-A SQLite WAL warehouse tables into ZSTD Parquet and DuckDB views atomically.

Supports:
- Full atomic export via DuckDB native `sqlite_scanner` with automatic explicit-schema PyArrow fallback.
- Optional Hive year-partitioned `bars_daily_raw` export (`hive_partition_bars=True` / `--hive-bars`).
- Incremental `sync_runs` + `data_catalog` + `sync_watermarks` dirty-table & dirty-year export
  (`incremental_dirty=True` / `--incremental-dirty`, with `--full` override), backed by an
  atomically persisted `parquet_export_manifest.json`.
- Zero `pydantic` dependency (compatible with minimal WorkDisk Python `.venv`).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import shutil
import sqlite3
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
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
MANIFEST_FILENAME = "parquet_export_manifest.json"
MANIFEST_SCHEMA_VERSION = 1

_YEAR_RE = re.compile(r"^\d{4}$")
_ISO_DATE_RE = re.compile(r"\b(\d{4})-\d{2}-\d{2}\b")
_GOVERNANCE_TABLE_SET: frozenset[str] = frozenset(GOVERNANCE_TABLES + DQ_TABLES)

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


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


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


# ---------------------------------------------------------------------------
# Incremental Parquet Manifest & `sync_runs` / `data_catalog` Dirty Detection
# ---------------------------------------------------------------------------


def _load_export_manifest(parquet_root: Path) -> dict[str, Any]:
    manifest_path = parquet_root / MANIFEST_FILENAME
    if not manifest_path.is_file():
        return {}
    try:
        parsed = json.loads(manifest_path.read_text(encoding="utf-8"))
        return parsed if isinstance(parsed, dict) else {}
    except (OSError, ValueError) as exc:
        log.warning("parquet_manifest_load_failed path=%s error=%s", manifest_path, exc)
        return {}


def _write_export_manifest_atomic(parquet_root: Path, manifest: dict[str, Any]) -> Path:
    parquet_root.mkdir(parents=True, exist_ok=True)
    manifest_path = parquet_root / MANIFEST_FILENAME
    tmp_path = parquet_root / f"{MANIFEST_FILENAME}.tmp.{os.getpid()}"
    payload = json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True)
    try:
        tmp_path.write_text(payload, encoding="utf-8")
        os.replace(tmp_path, manifest_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
    return manifest_path


def _read_sqlite_catalog_state(sconn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    if not _table_exists(sconn, "data_catalog"):
        return {}
    out: dict[str, dict[str, Any]] = {}
    for row in sconn.execute(
        "SELECT table_name, row_count, min_date, max_date, updated_at FROM data_catalog"
    ).fetchall():
        tname = str(row["table_name"])
        out[tname] = {
            "row_count": int(row["row_count"] or 0),
            "min_date": str(row["min_date"]) if row["min_date"] else None,
            "max_date": str(row["max_date"]) if row["max_date"] else None,
            "updated_at": str(row["updated_at"]) if row["updated_at"] else None,
        }
    return out


def _read_sqlite_watermark_state(sconn: sqlite3.Connection) -> dict[str, dict[str, Any]]:
    """Aggregate `sync_watermarks` per base table name."""
    if not _table_exists(sconn, "sync_watermarks"):
        return {}
    grouped: dict[str, dict[str, Any]] = {}
    for row in sconn.execute(
        "SELECT dataset_key, last_date, row_count, status, updated_at FROM sync_watermarks"
    ).fetchall():
        dkey = str(row["dataset_key"] or "")
        base_table = dkey.split(":", 1)[0].strip()
        if not base_table:
            continue
        entry = grouped.setdefault(
            base_table,
            {"max_updated_at": None, "max_last_date": None, "sum_rows": 0, "keys": 0},
        )
        upd = str(row["updated_at"]) if row["updated_at"] else None
        ld = str(row["last_date"]) if row["last_date"] else None
        if upd and (entry["max_updated_at"] is None or upd > entry["max_updated_at"]):
            entry["max_updated_at"] = upd
        if ld and (entry["max_last_date"] is None or ld > entry["max_last_date"]):
            entry["max_last_date"] = ld
        entry["sum_rows"] += int(row["row_count"] or 0)
        entry["keys"] += 1
    return grouped


def _extract_tables_and_years_from_detail(
    detail_raw: Any,
    known_tables: set[str],
) -> tuple[set[str], set[str]]:
    touched_tables: set[str] = set()
    touched_years: set[str] = set()
    if not detail_raw:
        return touched_tables, touched_years
    parsed: Any = detail_raw
    if isinstance(detail_raw, str):
        try:
            parsed = json.loads(detail_raw)
        except ValueError:
            for yr in _ISO_DATE_RE.findall(detail_raw):
                touched_years.add(yr)
            return touched_tables, touched_years

    def _walk(obj: Any) -> None:
        if isinstance(obj, dict):
            for k, v in obj.items():
                k_str = str(k)
                if k_str in known_tables:
                    touched_tables.add(k_str)
                if k_str in {"tables", "tables_touched", "dirty_tables"} and isinstance(v, list):
                    for item in v:
                        if str(item) in known_tables:
                            touched_tables.add(str(item))
                elif k_str in {"years", "touched_years", "dirty_years"} and isinstance(v, list):
                    for item in v:
                        yr_str = str(item).strip()[:4]
                        if _YEAR_RE.fullmatch(yr_str):
                            touched_years.add(yr_str)
                else:
                    _walk(v)
        elif isinstance(obj, list):
            for item in obj:
                _walk(item)
        elif isinstance(obj, str):
            if obj in known_tables:
                touched_tables.add(obj)
            for yr in _ISO_DATE_RE.findall(obj):
                touched_years.add(yr)

    _walk(parsed)
    return touched_tables, touched_years


def _read_recent_sync_runs_state(
    sconn: sqlite3.Connection,
    *,
    since_ts: str | None,
    known_tables: set[str],
) -> dict[str, Any]:
    """Inspect `sync_runs` rows newer than `since_ts` to identify dirty tables & touched years."""
    if not _table_exists(sconn, "sync_runs"):
        return {
            "latest_run_ts": None,
            "has_new_runs": False,
            "touched_tables": set(),
            "touched_years": set(),
            "unscoped_new_runs": False,
        }

    latest_row = sconn.execute(
        "SELECT MAX(COALESCE(finished_at, started_at)) AS ts FROM sync_runs"
    ).fetchone()
    latest_ts = str(latest_row["ts"]) if (latest_row and latest_row["ts"]) else None

    if since_ts:
        rows = sconn.execute(
            """
            SELECT run_id, pipeline_name, started_at, finished_at, status, rows_written, detail_json
            FROM sync_runs
            WHERE COALESCE(finished_at, started_at) > ?
              AND status IN ('succeeded', 'partial', 'completed')
            ORDER BY started_at ASC
            """,
            (since_ts,),
        ).fetchall()
    else:
        rows = sconn.execute("""
            SELECT run_id, pipeline_name, started_at, finished_at, status, rows_written, detail_json
            FROM sync_runs
            WHERE status IN ('succeeded', 'partial', 'completed')
            ORDER BY started_at ASC
            """).fetchall()

    touched_tables: set[str] = set()
    touched_years: set[str] = set()
    unscoped_new_runs = False
    for r in rows:
        t_set, y_set = _extract_tables_and_years_from_detail(r["detail_json"], known_tables)
        touched_tables.update(t_set)
        touched_years.update(y_set)
        if not t_set and int(r["rows_written"] or 0) > 0:
            unscoped_new_runs = True

    return {
        "latest_run_ts": latest_ts,
        "has_new_runs": bool(rows),
        "touched_tables": touched_tables,
        "touched_years": touched_years,
        "unscoped_new_runs": unscoped_new_runs,
    }


def _scan_bars_year_stats(
    sconn: sqlite3.Connection,
    table: str = "bars_daily_raw",
    *,
    partition_col: str = "trade_date",
) -> dict[str, dict[str, Any]]:
    """Covering-index scan over `bars_daily_raw(trade_date)` returning per-year `(rows, min, max)`."""
    escaped_table = _escape_sql_ident(table)
    escaped_col = _escape_sql_ident(partition_col)
    rows = sconn.execute(
        f"SELECT "
        f'CASE WHEN "{escaped_col}" IS NOT NULL AND length("{escaped_col}") >= 4 '
        f"THEN substr(\"{escaped_col}\", 1, 4) ELSE 'unknown' END AS yr, "
        f'COUNT(*) AS cnt, MIN("{escaped_col}") AS mn, MAX("{escaped_col}") AS mx '
        f'FROM "{escaped_table}" '
        f"GROUP BY yr"
    ).fetchall()
    out: dict[str, dict[str, Any]] = {}
    for r in rows:
        yr = str(r["yr"])
        out[yr] = {
            "rows": int(r["cnt"] or 0),
            "min_date": str(r["mn"]) if r["mn"] else None,
            "max_date": str(r["mx"]) if r["mx"] else None,
        }
    return out


def _detect_dirty_tables(
    sconn: sqlite3.Connection,
    *,
    parquet_root: Path,
    export_list: Sequence[str],
    manifest: dict[str, Any],
    catalog_state: dict[str, dict[str, Any]],
    watermark_state: dict[str, dict[str, Any]],
    runs_state: dict[str, Any],
    use_hive_bars: bool,
) -> tuple[set[str], dict[str, str]]:
    """Return `(dirty_tables, reasons)` comparing SQLite watermarks & `sync_runs` vs manifest."""
    prev_tables = manifest.get("tables") if isinstance(manifest.get("tables"), dict) else {}
    dirty: set[str] = set()
    reasons: dict[str, str] = {}

    # `seed_data_catalog()` bumps `updated_at` identically across all 30+ catalog rows on every
    # `refresh_data_catalog_stats()` call. Track timestamp multiplicity so bulk seed sweeps do
    # not spuriously invalidate clean tables while targeted single-table bumps still trigger.
    updated_at_counts: dict[str, int] = {}
    for cat_entry in catalog_state.values():
        ts = cat_entry.get("updated_at")
        if ts:
            updated_at_counts[ts] = updated_at_counts.get(ts, 0) + 1

    for table in export_list:
        if not _table_exists(sconn, table):
            continue
        layer = LAYER_MAP.get(table, "bronze")
        out_dir = parquet_root / layer
        is_hive = bool(use_hive_bars and table == "bars_daily_raw")
        target_exists = (
            _has_parquet_files(out_dir / "bars_daily_raw_hive")
            if is_hive
            else (out_dir / f"{table}.parquet").is_file()
        )
        if not target_exists:
            dirty.add(table)
            reasons[table] = "parquet_missing"
            continue

        prev_meta = prev_tables.get(table)
        if not isinstance(prev_meta, dict):
            dirty.add(table)
            reasons[table] = "manifest_missing"
            continue

        if bool(prev_meta.get("hive_partitioned", False)) != is_hive:
            dirty.add(table)
            reasons[table] = "hive_mode_changed"
            continue

        # 1. Explicit `sync_runs` mention
        if table in runs_state["touched_tables"]:
            dirty.add(table)
            reasons[table] = "sync_runs_touched"
            continue

        # 2. Governance tables refresh whenever a new sync_run completed
        if table in _GOVERNANCE_TABLE_SET and runs_state["has_new_runs"]:
            dirty.add(table)
            reasons[table] = "governance_new_sync_run"
            continue

        # 3. `data_catalog` watermark / count / date-range change (ignoring bulk seed_data_catalog sweeps)
        cat = catalog_state.get(table)
        if cat is not None:
            cat_ts = cat.get("updated_at")
            targeted_ts_bump = bool(
                cat_ts
                and cat_ts != prev_meta.get("catalog_updated_at")
                and updated_at_counts.get(cat_ts, 0) <= 3
            )
            if (
                targeted_ts_bump
                or cat["row_count"] != prev_meta.get("catalog_row_count")
                or cat["min_date"] != prev_meta.get("catalog_min_date")
                or cat["max_date"] != prev_meta.get("catalog_max_date")
            ):
                dirty.add(table)
                reasons[table] = "data_catalog_changed"
                continue

        # 4. `sync_watermarks` change
        wm = watermark_state.get(table)
        prev_wm = prev_meta.get("watermark")
        if wm is not None and wm != prev_wm:
            dirty.add(table)
            reasons[table] = "sync_watermarks_changed"
            continue

        # 5. Unscoped sync_run or governance/untracked table fallback check: verify row count
        if runs_state["unscoped_new_runs"] or cat is None:
            cnt = int(sconn.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0])
            if cnt != int(prev_meta.get("rows", -1)):
                dirty.add(table)
                reasons[table] = "row_count_changed"
                continue

    return dirty, reasons


def _detect_dirty_bars_years(
    *,
    hive_dir: Path,
    current_year_stats: dict[str, dict[str, Any]],
    prev_table_meta: dict[str, Any] | None,
    runs_touched_years: set[str],
    table_reason: str,
) -> tuple[set[str], set[str], set[str]]:
    """Return `(dirty_years, cached_years, obsolete_years)` for Hive-partitioned `bars_daily_raw`."""
    prev_years_raw = (
        prev_table_meta.get("years")
        if isinstance(prev_table_meta, dict) and isinstance(prev_table_meta.get("years"), dict)
        else {}
    )
    dirty_years: set[str] = set()
    cached_years: set[str] = set()

    for yr, stats in current_year_stats.items():
        part_file = hive_dir / f"year={yr}" / "data_0.parquet"
        prev_yr = prev_years_raw.get(yr)
        if not part_file.is_file() or not isinstance(prev_yr, dict):
            dirty_years.add(yr)
            continue
        if (
            int(prev_yr.get("rows", -1)) != stats["rows"]
            or prev_yr.get("min_date") != stats["min_date"]
            or prev_yr.get("max_date") != stats["max_date"]
        ):
            dirty_years.add(yr)
            continue
        if yr in runs_touched_years:
            dirty_years.add(yr)
            continue
        cached_years.add(yr)

    # If the table was marked dirty (e.g. in-place price/OHLCV edit on the latest year where
    # row count and min/max dates stayed identical), re-export the latest year defensively.
    if not dirty_years and current_year_stats and table_reason != "clean":
        latest_yr = max(current_year_stats.keys())
        dirty_years.add(latest_yr)
        cached_years.discard(latest_yr)

    obsolete_years: set[str] = set()
    if hive_dir.is_dir():
        for child in hive_dir.iterdir():
            if child.is_dir() and child.name.startswith("year="):
                yr_name = child.name[len("year=") :]
                if yr_name not in current_year_stats:
                    obsolete_years.add(yr_name)

    return dirty_years, cached_years, obsolete_years


# ---------------------------------------------------------------------------
# DuckDB Native `sqlite_scanner` + PyArrow Streamer Helpers
# ---------------------------------------------------------------------------


def _ensure_duckdb_sqlite_extension(
    con_duck: Any,
    *,
    allow_install: bool = False,
) -> bool:
    """Ensure DuckDB's `sqlite_scanner` extension is loaded without hanging offline."""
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


def _year_where_sql(year_str: str, partition_col: str) -> str:
    escaped_col = _escape_sql_ident(partition_col)
    if _YEAR_RE.fullmatch(year_str):
        next_yr = f"{int(year_str) + 1:04d}"
        return f"\"{escaped_col}\" >= '{year_str}-01-01' AND \"{escaped_col}\" < '{next_yr}-01-01'"
    return f'("{escaped_col}" IS NULL OR length(CAST("{escaped_col}" AS VARCHAR)) < 4)'


def _export_hive_year_via_duckdb(
    con_duck: Any,
    alias: str,
    table: str,
    hive_dir: Path,
    year_str: str,
    *,
    partition_col: str = "trade_date",
) -> int:
    """Atomically export a single Hive year partition via DuckDB native `sqlite_scanner`."""
    part_path = hive_dir / f"year={year_str}" / "data_0.parquet"
    part_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = part_path.with_suffix(f".parquet.tmp.{os.getpid()}")
    escaped_alias = _escape_sql_ident(alias)
    escaped_table = _escape_sql_ident(table)
    escaped_tmp = _escape_sql_literal(tmp_path.as_posix())
    where_sql = _year_where_sql(year_str, partition_col)
    try:
        row = con_duck.execute(
            f'COPY (SELECT * FROM "{escaped_alias}"."{escaped_table}" WHERE {where_sql}) '
            f"TO '{escaped_tmp}' (FORMAT PARQUET, COMPRESSION ZSTD);"
        ).fetchone()
        nrows = int(row[0]) if row and row[0] is not None else 0
        os.replace(tmp_path, part_path)
        return nrows
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError as exc:
                log.debug("duckdb_hive_year_tmp_cleanup_failed path=%s error=%s", tmp_path, exc)


def _stream_hive_year_to_parquet(
    sconn: sqlite3.Connection,
    table: str,
    hive_dir: Path,
    year_str: str,
    *,
    partition_col: str = "trade_date",
    chunksize: int = 250_000,
) -> int:
    """Atomically stream a single Hive year partition via explicit-schema PyArrow writer."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    part_path = hive_dir / f"year={year_str}" / "data_0.parquet"
    part_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = part_path.with_suffix(f".parquet.tmp.{os.getpid()}")
    schema: pa.Schema | None = _sqlite_arrow_schema(sconn, table)
    where_sql = _year_where_sql(year_str, partition_col)
    writer: pq.ParquetWriter | None = None
    total = 0
    try:
        for chunk in pd.read_sql_query(
            f'SELECT * FROM "{table}" WHERE {where_sql}', sconn, chunksize=chunksize
        ):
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
        os.replace(tmp_path, part_path)
    finally:
        if writer is not None:
            writer.close()
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError as exc:
                log.debug("pyarrow_hive_year_tmp_cleanup_failed path=%s error=%s", tmp_path, exc)
    return total


def _export_hive_years_incremental(
    *,
    con_duck: Any,
    sqlite_attached: bool,
    sqlite_alias: str,
    sconn: sqlite3.Connection,
    table: str,
    hive_dir: Path,
    dirty_years: set[str],
    obsolete_years: set[str],
) -> tuple[int, str]:
    """Re-export ONLY `dirty_years` partitions inside an existing Hive directory."""
    err_types = _duckdb_error_types()
    engines_used: set[str] = set()
    rows_exported = 0

    for yr in sorted(dirty_years):
        exported_yr = False
        if sqlite_attached:
            try:
                rows_exported += _export_hive_year_via_duckdb(
                    con_duck, sqlite_alias, table, hive_dir, yr
                )
                engines_used.add("duckdb_sqlite")
                exported_yr = True
            except err_types as exc:
                log.warning(
                    "duckdb_hive_year_export_fallback_pyarrow table=%s year=%s error=%s",
                    table,
                    yr,
                    exc,
                )
        if not exported_yr:
            rows_exported += _stream_hive_year_to_parquet(sconn, table, hive_dir, yr)
            engines_used.add("pyarrow_stream")

    for old_yr in sorted(obsolete_years):
        _cleanup_staging_dir(hive_dir / f"year={old_yr}")

    engine_label = (
        next(iter(engines_used))
        if len(engines_used) == 1
        else ("mixed" if engines_used else "cached_clean")
    )
    return rows_exported, engine_label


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


def _stat_db_fingerprint(db_path: Path) -> list[int]:
    """Return `[db_mtime_ns, db_size, wal_mtime_ns_if_nonempty, wal_size]` (0-byte WAL safe)."""
    fp = [0, 0, 0, 0]
    try:
        st = os.stat(db_path)
        fp[0] = int(st.st_mtime_ns)
        fp[1] = int(st.st_size)
        wal_path = Path(f"{db_path}-wal")
        if wal_path.is_file():
            wst = os.stat(wal_path)
            if wst.st_size > 0:
                fp[2] = int(wst.st_mtime_ns)
                fp[3] = int(wst.st_size)
    except OSError:
        pass
    return fp


def _knowledge_content_sig_on_conn(kconn: sqlite3.Connection) -> dict[str, Any] | None:
    """Compute lightweight logical signature `(rows, max_rowid, max_ts)` on `wisdom_verification_cards`."""
    try:
        if not _table_exists(kconn, "wisdom_verification_cards"):
            return None
        cols = {
            str(r[1])
            for r in kconn.execute('PRAGMA table_info("wisdom_verification_cards")').fetchall()
        }
        ts_col = next(
            (c for c in ("updated_at", "verified_at", "created_at") if c in cols),
            None,
        )
        if ts_col is not None:
            row = kconn.execute(
                f'SELECT COUNT(*), COALESCE(MAX(rowid), 0), MAX("{ts_col}") '
                'FROM "wisdom_verification_cards"'
            ).fetchone()
            return {
                "rows": int(row[0] or 0),
                "max_rowid": int(row[1] or 0),
                "max_ts": str(row[2]) if row[2] is not None else None,
            }
        row = kconn.execute(
            'SELECT COUNT(*), COALESCE(MAX(rowid), 0) FROM "wisdom_verification_cards"'
        ).fetchone()
        return {
            "rows": int(row[0] or 0),
            "max_rowid": int(row[1] or 0),
            "max_ts": None,
        }
    except sqlite3.Error as exc:
        log.debug("knowledge_content_sig_failed error=%s", exc)
        return None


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
    incremental_dirty: bool = False,
    full: bool = False,
) -> dict[str, Any]:
    """Export standard + governance + Gold tables to ZSTD Parquet and atomically publish DuckDB views.

    When `incremental_dirty=True` (and `full=False`), inspects `sync_runs`, `data_catalog`,
    and `sync_watermarks` against `parquet_export_manifest.json` and only re-exports dirty
    tables (and for Hive year-partitioned `bars_daily_raw`, only touched years!).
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
    effective_incremental = bool(incremental_dirty and not full)

    exported: dict[str, dict[str, Any]] = {}
    selected = set(tables) if tables else None
    con_duck = duckdb.connect(str(staging_duckdb))
    published_main = False
    main_sqlite_attached = False
    knowledge_sqlite_attached = False
    close_errors = _duckdb_error_types()
    export_ts = _utc_now_iso()

    prev_manifest = _load_export_manifest(parquet_root)
    prev_tables_manifest = (
        prev_manifest.get("tables") if isinstance(prev_manifest.get("tables"), dict) else {}
    )
    next_tables_manifest: dict[str, dict[str, Any]] = {
        k: dict(v) for k, v in prev_tables_manifest.items() if isinstance(v, dict)
    }
    latest_run_ts: str | None = None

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
            catalog_state = _read_sqlite_catalog_state(sconn)
            watermark_state = _read_sqlite_watermark_state(sconn)
            since_ts = (
                str(prev_manifest.get("last_sync_run_ts") or prev_manifest.get("exported_at") or "")
                or None
            )
            runs_state = _read_recent_sync_runs_state(
                sconn, since_ts=since_ts, known_tables=set(export_list)
            )
            latest_run_ts = runs_state["latest_run_ts"]

            dirty_tables: set[str] | None = None
            dirty_reasons: dict[str, str] = {}
            if effective_incremental:
                dirty_tables, dirty_reasons = _detect_dirty_tables(
                    sconn,
                    parquet_root=parquet_root,
                    export_list=export_list,
                    manifest=prev_manifest,
                    catalog_state=catalog_state,
                    watermark_state=watermark_state,
                    runs_state=runs_state,
                    use_hive_bars=use_hive_bars,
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
                    cat_meta = catalog_state.get(table)
                    wm_meta = watermark_state.get(table)

                    if is_hive_table:
                        hive_dir = out_dir / "bars_daily_raw_hive"
                        hive_glob = _escape_sql_literal(f"{hive_dir.as_posix()}/**/*.parquet")
                        prev_meta = prev_tables_manifest.get(table)
                        need_export = (
                            (selected is None or table in selected)
                            and (dirty_tables is None or table in dirty_tables)
                        ) or not _has_parquet_files(hive_dir)

                        years_exported: list[str] = []
                        years_cached: list[str] = []
                        year_manifest_entries: dict[str, dict[str, Any]] = {}

                        if need_export:
                            cur_year_stats = _scan_bars_year_stats(sconn, table)
                            can_inc_years = (
                                effective_incremental
                                and _has_parquet_files(hive_dir)
                                and isinstance(prev_meta, dict)
                                and bool(prev_meta.get("hive_partitioned", False))
                                and isinstance(prev_meta.get("years"), dict)
                                and bool(cur_year_stats)
                            )
                            if can_inc_years:
                                d_yrs, c_yrs, obs_yrs = _detect_dirty_bars_years(
                                    hive_dir=hive_dir,
                                    current_year_stats=cur_year_stats,
                                    prev_table_meta=prev_meta,
                                    runs_touched_years=runs_state["touched_years"],
                                    table_reason=dirty_reasons.get(table, "dirty"),
                                )
                                _rows_written, engine_used = _export_hive_years_incremental(
                                    con_duck=con_duck,
                                    sqlite_attached=main_sqlite_attached,
                                    sqlite_alias="src_sqlite",
                                    sconn=sconn,
                                    table=table,
                                    hive_dir=hive_dir,
                                    dirty_years=d_yrs,
                                    obsolete_years=obs_yrs,
                                )
                                nrows = sum(v["rows"] for v in cur_year_stats.values())
                                years_exported = sorted(d_yrs)
                                years_cached = sorted(c_yrs)
                                prev_yr_map = (
                                    prev_meta.get("years", {})
                                    if isinstance(prev_meta, dict)
                                    else {}
                                )
                                for yr, st in cur_year_stats.items():
                                    prev_exp_ts = (
                                        prev_yr_map.get(yr, {}).get("exported_at")
                                        if isinstance(prev_yr_map.get(yr), dict)
                                        else None
                                    )
                                    year_manifest_entries[yr] = {
                                        **st,
                                        "exported_at": (
                                            export_ts if yr in d_yrs else (prev_exp_ts or export_ts)
                                        ),
                                    }
                            else:
                                nrows, engine_used = _export_table_with_fallback(
                                    con_duck=con_duck,
                                    sqlite_attached=main_sqlite_attached,
                                    sqlite_alias="src_sqlite",
                                    sconn=sconn,
                                    table=table,
                                    pq_path=pq_path,
                                    hive_dir=hive_dir,
                                )
                                years_exported = sorted(cur_year_stats.keys())
                                for yr, st in cur_year_stats.items():
                                    year_manifest_entries[yr] = {**st, "exported_at": export_ts}
                        else:
                            nrows = int(
                                con_duck.execute(
                                    f"SELECT COUNT(*) FROM read_parquet('{hive_glob}', hive_partitioning=true)"
                                ).fetchone()[0]
                            )
                            engine_used = "cached_clean" if effective_incremental else "cached"
                            if isinstance(prev_meta, dict) and isinstance(
                                prev_meta.get("years"), dict
                            ):
                                year_manifest_entries = {
                                    str(k): dict(v)
                                    for k, v in prev_meta["years"].items()
                                    if isinstance(v, dict)
                                }
                                years_cached = sorted(year_manifest_entries.keys())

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
                            "skipped_incremental": bool(effective_incremental and not need_export),
                            "years_exported": years_exported,
                            "years_cached": years_cached,
                        }
                        prev_exp_at = (
                            prev_meta.get("exported_at") if isinstance(prev_meta, dict) else None
                        )
                        next_tables_manifest[table] = {
                            "layer": layer,
                            "rows": int(nrows),
                            "hive_partitioned": True,
                            "exported_at": export_ts if need_export else (prev_exp_at or export_ts),
                            "catalog_updated_at": cat_meta["updated_at"] if cat_meta else None,
                            "catalog_row_count": cat_meta["row_count"] if cat_meta else None,
                            "catalog_min_date": cat_meta["min_date"] if cat_meta else None,
                            "catalog_max_date": cat_meta["max_date"] if cat_meta else None,
                            "watermark": wm_meta,
                            "years": year_manifest_entries,
                        }
                        continue

                    need_export = (
                        (selected is None or table in selected)
                        and (dirty_tables is None or table in dirty_tables)
                    ) or not pq_path.exists()
                    if need_export:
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
                        engine_used = "cached_clean" if effective_incremental else "cached"

                    escaped_pq = _escape_sql_literal(pq_path.as_posix())
                    con_duck.execute(
                        f"CREATE OR REPLACE VIEW {table} AS SELECT * FROM read_parquet('{escaped_pq}')"
                    )
                    exported[table] = {
                        "layer": layer,
                        "rows": int(nrows),
                        "parquet_kb": round(pq_path.stat().st_size / 1024.0, 1),
                        "engine": engine_used,
                        "skipped_incremental": bool(effective_incremental and not need_export),
                    }
                    prev_meta = prev_tables_manifest.get(table)
                    prev_exp_at = (
                        prev_meta.get("exported_at") if isinstance(prev_meta, dict) else None
                    )
                    next_tables_manifest[table] = {
                        "layer": layer,
                        "rows": int(nrows),
                        "hive_partitioned": False,
                        "exported_at": export_ts if need_export else (prev_exp_at or export_ts),
                        "catalog_updated_at": cat_meta["updated_at"] if cat_meta else None,
                        "catalog_row_count": cat_meta["row_count"] if cat_meta else None,
                        "catalog_min_date": cat_meta["min_date"] if cat_meta else None,
                        "catalog_max_date": cat_meta["max_date"] if cat_meta else None,
                        "watermark": wm_meta,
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
            k_fp = _stat_db_fingerprint(knowledge_path)
            prev_k = prev_tables_manifest.get("wisdom_verification_cards")
            prev_k_fp = prev_k.get("db_fingerprint") if isinstance(prev_k, dict) else None
            prev_k_sig = prev_k.get("content_sig") if isinstance(prev_k, dict) else None
            cur_k_sig: dict[str, Any] | None = prev_k_sig if isinstance(prev_k_sig, dict) else None
            k_need_export = True
            if effective_incremental and kpq.is_file():
                if isinstance(prev_k_fp, list) and prev_k_fp == k_fp:
                    k_need_export = False
                else:
                    # Handle WAL checkpoint (or mtime bump) with zero logical row mutation
                    with connect_knowledge(db_path=knowledge_path, readonly=True) as kconn_chk:
                        cur_k_sig = _knowledge_content_sig_on_conn(kconn_chk)
                    if (
                        isinstance(prev_k_sig, dict)
                        and cur_k_sig is not None
                        and cur_k_sig == prev_k_sig
                    ):
                        k_need_export = False
                        k_fp = _stat_db_fingerprint(knowledge_path)
                    else:
                        try:
                            k_mtime = max(k_fp[0], k_fp[2])
                            if k_mtime > 0 and int(os.stat(kpq).st_mtime_ns) >= k_mtime:
                                k_need_export = False
                        except OSError:
                            k_need_export = True

            if k_need_export:
                with connect_knowledge(db_path=knowledge_path, readonly=True) as kconn:
                    cur_k_sig = _knowledge_content_sig_on_conn(kconn)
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
                k_fp = _stat_db_fingerprint(knowledge_path)
            else:
                escaped_kpq_cnt = _escape_sql_literal(kpq.as_posix())
                krows = int(
                    con_duck.execute(
                        f"SELECT COUNT(*) FROM read_parquet('{escaped_kpq_cnt}')"
                    ).fetchone()[0]
                )
                k_engine = "cached_clean"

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
                "skipped_incremental": bool(effective_incremental and not k_need_export),
            }
            prev_k_ts = prev_k.get("exported_at") if isinstance(prev_k, dict) else None
            next_tables_manifest["wisdom_verification_cards"] = {
                "layer": "knowledge",
                "rows": int(krows),
                "hive_partitioned": False,
                "exported_at": export_ts if k_need_export else (prev_k_ts or export_ts),
                "db_fingerprint": k_fp,
                "content_sig": cur_k_sig,
            }

        con_duck.close()
        os.replace(staging_duckdb, duckdb_path)
        published_main = True

        manifest_payload: dict[str, Any] = {
            "schema_version": MANIFEST_SCHEMA_VERSION,
            "exported_at": export_ts,
            "last_sync_run_ts": latest_run_ts,
            "hive_partition_bars": use_hive_bars,
            "incremental_dirty": effective_incremental,
            "tables": next_tables_manifest,
        }
        _write_export_manifest_atomic(parquet_root, manifest_payload)

        log.info(
            "parquet_duckdb_export_complete tables=%d hive_bars=%s incremental=%s duckdb_path=%s",
            len(exported),
            use_hive_bars,
            effective_incremental,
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


def _build_cli_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Export Option-A SQLite WAL research lake to ZSTD Parquet & DuckDB views."
    )
    parser.add_argument(
        "--db-path", type=Path, default=DB_PATH, help="Source research.sqlite3 path"
    )
    parser.add_argument(
        "--knowledge-path",
        type=Path,
        default=KNOWLEDGE_DB_PATH,
        help="Source knowledge.sqlite3 path",
    )
    parser.add_argument(
        "--lake-root",
        type=Path,
        default=None,
        help="Lake root directory (defaults to db_path.parent.parent)",
    )
    parser.add_argument(
        "--tables",
        type=str,
        default=None,
        help="Comma-separated list of tables to export",
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--incremental-dirty",
        action="store_true",
        help="Only re-export tables (and Hive bars years) dirty since last manifest.",
    )
    mode_group.add_argument(
        "--full",
        action="store_true",
        help="Force full re-export of all tables (overrides --incremental-dirty).",
    )
    hive_group = parser.add_mutually_exclusive_group()
    hive_group.add_argument(
        "--hive-bars",
        dest="hive_bars",
        action="store_true",
        default=None,
        help="Export bars_daily_raw as Hive year-partitioned Parquet.",
    )
    hive_group.add_argument(
        "--no-hive-bars",
        dest="hive_bars",
        action="store_false",
        help="Export bars_daily_raw as a single ZSTD Parquet file.",
    )
    parser.add_argument(
        "--no-duckdb-sqlite",
        action="store_true",
        help="Skip DuckDB sqlite_scanner ATTACH and stream via explicit-schema PyArrow.",
    )
    parser.add_argument("--json", action="store_true", help="Print export summary as JSON.")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = _build_cli_parser()
    args = parser.parse_args(argv)
    table_list = (
        [t.strip() for t in str(args.tables).split(",") if t.strip()] if args.tables else None
    )
    summary = export_lake_to_parquet_and_duckdb(
        db_path=args.db_path,
        knowledge_path=args.knowledge_path,
        lake_root=args.lake_root,
        tables=table_list,
        use_duckdb_sqlite=not args.no_duckdb_sqlite,
        hive_partition_bars=args.hive_bars,
        incremental_dirty=bool(args.incremental_dirty and not args.full),
        full=bool(args.full),
    )
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
