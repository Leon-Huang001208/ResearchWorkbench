"""Self-contained L1 optional DuckDB Parquet/SQLite accelerator with automatic SQLite fallback.

Strict layer-boundary invariant:
- Lives inside `app/research_web/local_store/lake_reader/` (L1_deterministic_web) and NEVER
  imports `research_engine`.
- Offline-only (`SET autoinstall_known_extensions=false;`), never downloads DuckDB extensions.
- Enforces the 0-byte WAL lesson: only counts `wal_stat.st_size > 0` when checking whether a
  sibling Parquet mirror is fresh relative to `research.sqlite3`.
- Automatically falls back to deterministic pure-SQLite queries whenever `duckdb` is absent,
  disabled, stale, or encounters a runtime error.
"""

from __future__ import annotations

import json
import logging
import math
import os
import sqlite3
import threading
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

try:
    from core.observability import get_logger

    log: Any = get_logger(__name__)
except ImportError:
    log = logging.getLogger(__name__)

_BATCH_SQL_CHUNK_SIZE: int = 400

_MANIFEST_CACHE_LOCK = threading.Lock()
_MANIFEST_CACHE: dict[str, tuple[int, int, dict[str, Any]]] = {}

_BARS_SELECT_COLS = (
    "symbol, trade_date, asset_type, open, high, low, close, preclose, "
    "volume, amount, turnover_rate_pct, pct_chg, pe_ttm, pb_mrq, ps_ttm, "
    "is_st, available_at, pit_basis, source"
)

_VALUATION_XSEC_SQL = """
WITH scoped AS (
    SELECT
        symbol,
        trade_date,
        CAST(close AS DOUBLE) AS close,
        CAST(pe_ttm AS DOUBLE) AS pe_ttm,
        CAST(pb_mrq AS DOUBLE) AS pb_mrq,
        CAST(ps_ttm AS DOUBLE) AS ps_ttm
    FROM {source_expr}
    WHERE (pe_ttm IS NOT NULL OR pb_mrq IS NOT NULL OR ps_ttm IS NOT NULL)
      {where_extra}
),
latest_per_sym AS (
    SELECT
        symbol,
        MAX(trade_date) AS latest_date
    FROM scoped
    GROUP BY symbol
),
windowed AS (
    SELECT
        s.symbol,
        s.trade_date,
        l.latest_date,
        s.close,
        s.pe_ttm,
        s.pb_mrq,
        s.ps_ttm,
        ROW_NUMBER() OVER (PARTITION BY s.symbol ORDER BY s.trade_date DESC) AS rn
    FROM scoped s
    JOIN latest_per_sym l ON l.symbol = s.symbol
),
bounded AS (
    SELECT * FROM windowed WHERE rn <= ?
),
latest_vals AS (
    SELECT
        symbol,
        trade_date AS latest_date,
        close,
        pe_ttm,
        pb_mrq,
        ps_ttm
    FROM bounded
    WHERE rn = 1
),
hist_stats AS (
    SELECT
        b.symbol,
        COUNT(*) AS obs_count,
        CASE
            WHEN lv.pe_ttm IS NOT NULL AND COUNT(b.pe_ttm) > 0
            THEN SUM(CASE WHEN b.pe_ttm IS NOT NULL AND b.pe_ttm <= lv.pe_ttm THEN 1.0 ELSE 0.0 END)
                 * 100.0 / COUNT(b.pe_ttm)
            ELSE NULL
        END AS pe_ttm_hist_pct,
        CASE
            WHEN lv.pb_mrq IS NOT NULL AND COUNT(b.pb_mrq) > 0
            THEN SUM(CASE WHEN b.pb_mrq IS NOT NULL AND b.pb_mrq <= lv.pb_mrq THEN 1.0 ELSE 0.0 END)
                 * 100.0 / COUNT(b.pb_mrq)
            ELSE NULL
        END AS pb_mrq_hist_pct,
        CASE
            WHEN lv.ps_ttm IS NOT NULL AND COUNT(b.ps_ttm) > 0
            THEN SUM(CASE WHEN b.ps_ttm IS NOT NULL AND b.ps_ttm <= lv.ps_ttm THEN 1.0 ELSE 0.0 END)
                 * 100.0 / COUNT(b.ps_ttm)
            ELSE NULL
        END AS ps_ttm_hist_pct
    FROM bounded b
    JOIN latest_vals lv ON lv.symbol = b.symbol
    GROUP BY b.symbol, lv.pe_ttm, lv.pb_mrq, lv.ps_ttm
),
pe_xsec AS (
    SELECT
        symbol,
        CASE
            WHEN COUNT(*) OVER () > 1 THEN PERCENT_RANK() OVER (ORDER BY pe_ttm) * 100.0
            ELSE 50.0
        END AS pe_ttm_xsec_pct
    FROM latest_vals
    WHERE pe_ttm IS NOT NULL AND pe_ttm > 0
),
pb_xsec AS (
    SELECT
        symbol,
        CASE
            WHEN COUNT(*) OVER () > 1 THEN PERCENT_RANK() OVER (ORDER BY pb_mrq) * 100.0
            ELSE 50.0
        END AS pb_mrq_xsec_pct
    FROM latest_vals
    WHERE pb_mrq IS NOT NULL AND pb_mrq > 0
),
ps_xsec AS (
    SELECT
        symbol,
        CASE
            WHEN COUNT(*) OVER () > 1 THEN PERCENT_RANK() OVER (ORDER BY ps_ttm) * 100.0
            ELSE 50.0
        END AS ps_ttm_xsec_pct
    FROM latest_vals
    WHERE ps_ttm IS NOT NULL AND ps_ttm > 0
)
SELECT
    lv.symbol,
    lv.latest_date,
    lv.close,
    lv.pe_ttm,
    lv.pb_mrq,
    lv.ps_ttm,
    hs.obs_count,
    hs.pe_ttm_hist_pct,
    hs.pb_mrq_hist_pct,
    hs.ps_ttm_hist_pct,
    pex.pe_ttm_xsec_pct,
    pbx.pb_mrq_xsec_pct,
    psx.ps_ttm_xsec_pct
FROM latest_vals lv
JOIN hist_stats hs ON hs.symbol = lv.symbol
LEFT JOIN pe_xsec pex ON pex.symbol = lv.symbol
LEFT JOIN pb_xsec pbx ON pbx.symbol = lv.symbol
LEFT JOIN ps_xsec psx ON psx.symbol = lv.symbol
ORDER BY lv.symbol ASC
"""


def _import_duckdb() -> Any | None:
    try:
        import duckdb  # type: ignore[import-not-found]

        return duckdb
    except ImportError:
        return None


def is_duckdb_available() -> bool:
    """Return True when the optional `duckdb` package is importable in this runtime."""
    return _import_duckdb() is not None


def _escape_sql_literal(value: str) -> str:
    return value.replace("'", "''")


def _round_opt(val: Any, digits: int = 4) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(num):
        return None
    return round(num, digits)


def effective_sqlite_mtime_ns(db_path: Path) -> int | None:
    """Return max(db_mtime_ns, non_empty_wal_mtime_ns) honoring the 0-byte WAL lesson."""
    try:
        mtime_ns = int(os.stat(db_path).st_mtime_ns)
    except OSError:
        return None
    wal_path = Path(f"{db_path}-wal")
    try:
        if wal_path.is_file():
            wal_stat = os.stat(wal_path)
            if wal_stat.st_size > 0:
                mtime_ns = max(mtime_ns, int(wal_stat.st_mtime_ns))
    except OSError:
        pass
    return mtime_ns


def fresh_parquet_source(
    db_path: Path,
    table_name: str,
    *,
    layer: str = "bronze",
) -> tuple[str, bool] | None:
    """Return `(read_parquet_path_or_glob, is_hive)` when a fresh sibling Parquet mirror exists.

    Freshness requires `newest_parquet_mtime_ns >= effective_sqlite_mtime_ns(db_path)` where
    an empty 0-byte `-wal` file is explicitly ignored.
    """
    db_mtime_ns = effective_sqlite_mtime_ns(db_path)
    if db_mtime_ns is None:
        return None

    layer_dir = db_path.parent / layer
    if table_name == "bars_daily_raw":
        for dir_name in ("bars_daily_raw_hive", "bars_daily_raw"):
            pq_dir = layer_dir / dir_name
            if pq_dir.is_dir():
                pq_files = [p for p in pq_dir.rglob("*.parquet") if p.is_file()]
                if pq_files:
                    try:
                        newest = max(int(p.stat().st_mtime_ns) for p in pq_files)
                    except OSError:
                        newest = 0
                    if newest >= db_mtime_ns:
                        return ((pq_dir / "**" / "*.parquet").as_posix(), True)

    pq_file = layer_dir / f"{table_name}.parquet"
    if pq_file.is_file():
        try:
            if int(pq_file.stat().st_mtime_ns) >= db_mtime_ns:
                return (pq_file.as_posix(), False)
        except OSError:
            return None
    return None


def _parquet_source_sql(path_or_glob: str, *, is_hive: bool) -> str:
    escaped = _escape_sql_literal(path_or_glob)
    if is_hive:
        return f"read_parquet('{escaped}', hive_partitioning=true)"
    return f"read_parquet('{escaped}')"


def _read_parquet_manifest(lake_root: Path) -> dict[str, Any] | None:
    manifest_path = lake_root / "lake" / "parquet_export_manifest.json"
    try:
        st = os.stat(manifest_path)
    except OSError:
        return None
    key = str(manifest_path)
    with _MANIFEST_CACHE_LOCK:
        cached = _MANIFEST_CACHE.get(key)
        if cached is not None and cached[0] == int(st.st_mtime_ns) and cached[1] == int(st.st_size):
            return cached[2]
    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        log.debug("parquet_manifest_read_failed", path=key, error=str(exc))
        return None
    if not isinstance(data, dict):
        return None
    with _MANIFEST_CACHE_LOCK:
        _MANIFEST_CACHE[key] = (int(st.st_mtime_ns), int(st.st_size), data)
    return data


def resolve_table_parquet_synced_at(
    lake_root: Path | None,
    table_name: str,
    *,
    layer: str | None = None,
) -> str | None:
    """Return UTC ISO-8601 timestamp of the latest Parquet sync for `table_name`, or None."""
    if lake_root is None:
        return None

    manifest = _read_parquet_manifest(lake_root)
    if isinstance(manifest, dict):
        tables = manifest.get("tables")
        if isinstance(tables, dict):
            entry = tables.get(table_name)
            if isinstance(entry, dict):
                ts = entry.get("exported_at")
                if isinstance(ts, str) and ts.strip():
                    return ts.strip()

    lake_dir = lake_root / "lake"
    candidate_layers = (layer,) if layer else ("bronze", "silver", "gold", "governance")
    latest_mtime_ns = 0
    for lyr in candidate_layers:
        if not lyr:
            continue
        base_dir = lake_dir / lyr
        if table_name == "bars_daily_raw":
            for dir_name in ("bars_daily_raw_hive", "bars_daily_raw"):
                pq_dir = base_dir / dir_name
                if pq_dir.is_dir():
                    for p in pq_dir.rglob("*.parquet"):
                        try:
                            if p.is_file():
                                latest_mtime_ns = max(latest_mtime_ns, int(p.stat().st_mtime_ns))
                        except OSError:
                            continue
        pq_file = base_dir / f"{table_name}.parquet"
        try:
            if pq_file.is_file():
                latest_mtime_ns = max(latest_mtime_ns, int(pq_file.stat().st_mtime_ns))
        except OSError:
            continue

    if latest_mtime_ns > 0:
        return datetime.fromtimestamp(latest_mtime_ns / 1e9, tz=UTC).isoformat(timespec="seconds")
    return None


def _attach_sqlite_ro_if_installed(con_duck: Any, db_path: Path, alias: str = "src_sq") -> bool:
    """Attach SQLite read-only in DuckDB strictly offline (never installs extensions)."""
    if not db_path.is_file():
        return False
    try:
        con_duck.execute("SET autoinstall_known_extensions=false;")
        ext_rows = con_duck.execute(
            "SELECT installed, loaded FROM duckdb_extensions() "
            "WHERE extension_name IN ('sqlite', 'sqlite_scanner')"
        ).fetchall()
        has_sqlite = any(bool(r[0]) or bool(r[1]) for r in ext_rows)
        if not has_sqlite:
            return False
        if not any(bool(r[1]) for r in ext_rows):
            con_duck.execute("LOAD sqlite;")
        escaped = _escape_sql_literal(db_path.as_posix())
        con_duck.execute(f"ATTACH '{escaped}' AS {alias} (TYPE SQLITE, READ_ONLY);")
        return True
    except Exception as exc:  # noqa: BLE001
        log.debug("duckdb_local_sqlite_attach_failed", error=str(exc))
        return False


def _detach_safely(con_duck: Any, alias: str = "src_sq") -> None:
    try:
        con_duck.execute(f"DETACH {alias};")
    except Exception as exc:  # noqa: BLE001
        log.debug("duckdb_local_sqlite_detach_ignored", error=str(exc))


# ---------------------------------------------------------------------------
# 1. Accelerated Multi-Symbol Batch Bars Read
# ---------------------------------------------------------------------------


def _fetch_bars_batch_sqlite(
    conn: sqlite3.Connection,
    *,
    candidates: Sequence[str],
    start_date: str | None,
    end_date: str | None,
    as_of_day: str | None,
    asset_types: Sequence[str],
    adjust: str,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[tuple[str, float, float]]]]:
    bars_by_lake_sym: dict[str, list[dict[str, Any]]] = {}
    for idx in range(0, len(candidates), _BATCH_SQL_CHUNK_SIZE):
        chunk = candidates[idx : idx + _BATCH_SQL_CHUNK_SIZE]
        placeholders = ",".join("?" for _ in chunk)
        clauses = [f"symbol IN ({placeholders})"]
        sql_params: list[Any] = list(chunk)
        if asset_types:
            type_ph = ",".join("?" for _ in asset_types)
            clauses.append(f"+asset_type IN ({type_ph})")
            sql_params.extend(asset_types)
        if start_date is not None:
            clauses.append("trade_date >= ?")
            sql_params.append(start_date)
        if end_date is not None:
            clauses.append("trade_date <= ?")
            sql_params.append(end_date)
        if as_of_day is not None:
            clauses.append("available_at <= ?")
            sql_params.append(as_of_day)

        rows_db = conn.execute(
            f"""
            SELECT {_BARS_SELECT_COLS}
            FROM bars_daily_raw
            WHERE {' AND '.join(clauses)}
            ORDER BY symbol ASC, trade_date ASC
            """,
            sql_params,
        ).fetchall()
        for row in rows_db:
            row_dict = dict(row)
            bars_by_lake_sym.setdefault(str(row_dict["symbol"]), []).append(row_dict)

    if not bars_by_lake_sym:
        return {}, {}

    factors_by_sym: dict[str, list[tuple[str, float, float]]] = {}
    if adjust in {"qfq", "hfq"}:
        matched_syms = list(bars_by_lake_sym.keys())
        for idx in range(0, len(matched_syms), _BATCH_SQL_CHUNK_SIZE):
            f_chunk = matched_syms[idx : idx + _BATCH_SQL_CHUNK_SIZE]
            f_ph = ",".join("?" for _ in f_chunk)
            f_clauses = [f"symbol IN ({f_ph})"]
            f_params: list[Any] = list(f_chunk)
            if as_of_day is not None:
                f_clauses.append("available_at <= ?")
                f_params.append(as_of_day)
            fac_rows = conn.execute(
                f"""
                SELECT symbol, trade_date, adj_factor, cum_factor
                FROM adjustment_factors
                WHERE {' AND '.join(f_clauses)}
                ORDER BY symbol ASC, trade_date ASC
                """,
                f_params,
            ).fetchall()
            for fr in fac_rows:
                factors_by_sym.setdefault(str(fr["symbol"]), []).append(
                    (
                        str(fr["trade_date"]),
                        float(fr["adj_factor"]),
                        float(fr["cum_factor"]),
                    )
                )
    return bars_by_lake_sym, factors_by_sym


def _rows_to_bars_dict(
    col_names: Sequence[str],
    rows: Sequence[tuple[Any, ...]],
) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        rec = dict(zip(col_names, row, strict=True))
        out.setdefault(str(rec["symbol"]), []).append(rec)
    return out


def fetch_bars_batch_accelerated(
    db_path: Path | None,
    conn: sqlite3.Connection,
    *,
    candidates: Sequence[str],
    start_date: str | None,
    end_date: str | None,
    as_of_day: str | None,
    asset_types: Sequence[str],
    adjust: str,
    use_duckdb: bool = True,
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[tuple[str, float, float]]], str]:
    """Read batched daily bars + adjustment factors via DuckDB Parquet/SQLite with SQLite fallback."""
    if not candidates:
        return {}, {}, "empty"

    duckdb_mod = _import_duckdb() if use_duckdb else None
    if duckdb_mod is not None and db_path is not None:
        bars_pq = fresh_parquet_source(db_path, "bars_daily_raw", layer="bronze")
        adj_pq = (
            fresh_parquet_source(db_path, "adjustment_factors", layer="bronze")
            if adjust in {"qfq", "hfq"}
            else None
        )
        con_duck = None
        attached = False
        try:
            con_duck = duckdb_mod.connect(":memory:")
            con_duck.execute("SET autoinstall_known_extensions=false;")
            source_expr: str | None = None
            adj_expr: str | None = None
            engine_name = ""

            if bars_pq is not None:
                source_expr = _parquet_source_sql(bars_pq[0], is_hive=bars_pq[1])
                engine_name = "duckdb_parquet"
                if adj_pq is not None:
                    adj_expr = _parquet_source_sql(adj_pq[0], is_hive=adj_pq[1])
            elif _attach_sqlite_ro_if_installed(con_duck, db_path, alias="src_sq"):
                attached = True
                source_expr = "src_sq.bars_daily_raw"
                adj_expr = "src_sq.adjustment_factors"
                engine_name = "duckdb_sqlite"

            if source_expr is not None:
                placeholders = ",".join("?" for _ in candidates)
                clauses = [f"symbol IN ({placeholders})"]
                sql_params: list[Any] = list(candidates)
                if asset_types:
                    t_ph = ",".join("?" for _ in asset_types)
                    clauses.append(f"asset_type IN ({t_ph})")
                    sql_params.extend(asset_types)
                if start_date is not None:
                    clauses.append("trade_date >= ?")
                    sql_params.append(start_date)
                if end_date is not None:
                    clauses.append("trade_date <= ?")
                    sql_params.append(end_date)
                if as_of_day is not None:
                    clauses.append("available_at <= ?")
                    sql_params.append(as_of_day)

                cur = con_duck.execute(
                    f"SELECT {_BARS_SELECT_COLS} FROM {source_expr} "
                    f"WHERE {' AND '.join(clauses)} ORDER BY symbol ASC, trade_date ASC",
                    sql_params,
                )
                col_names = [str(d[0]) for d in cur.description]
                bars_by_sym = _rows_to_bars_dict(col_names, cur.fetchall())
                if not bars_by_sym:
                    return {}, {}, engine_name

                factors_by_sym: dict[str, list[tuple[str, float, float]]] = {}
                if adjust in {"qfq", "hfq"}:
                    matched_syms = list(bars_by_sym.keys())
                    if adj_expr is not None:
                        f_ph = ",".join("?" for _ in matched_syms)
                        f_clauses = [f"symbol IN ({f_ph})"]
                        f_params: list[Any] = list(matched_syms)
                        if as_of_day is not None:
                            f_clauses.append("available_at <= ?")
                            f_params.append(as_of_day)
                        f_rows = con_duck.execute(
                            f"SELECT symbol, trade_date, adj_factor, cum_factor FROM {adj_expr} "
                            f"WHERE {' AND '.join(f_clauses)} ORDER BY symbol ASC, trade_date ASC",
                            f_params,
                        ).fetchall()
                        for fr in f_rows:
                            factors_by_sym.setdefault(str(fr[0]), []).append(
                                (str(fr[1]), float(fr[2]), float(fr[3]))
                            )
                    else:
                        # Factors Parquet missing/stale -> fetch small factors slice from SQLite
                        for idx in range(0, len(matched_syms), _BATCH_SQL_CHUNK_SIZE):
                            f_chunk = matched_syms[idx : idx + _BATCH_SQL_CHUNK_SIZE]
                            f_ph = ",".join("?" for _ in f_chunk)
                            f_clauses = [f"symbol IN ({f_ph})"]
                            f_params = list(f_chunk)
                            if as_of_day is not None:
                                f_clauses.append("available_at <= ?")
                                f_params.append(as_of_day)
                            for fr in conn.execute(
                                f"SELECT symbol, trade_date, adj_factor, cum_factor "
                                f"FROM adjustment_factors WHERE {' AND '.join(f_clauses)} "
                                f"ORDER BY symbol ASC, trade_date ASC",
                                f_params,
                            ).fetchall():
                                factors_by_sym.setdefault(str(fr["symbol"]), []).append(
                                    (
                                        str(fr["trade_date"]),
                                        float(fr["adj_factor"]),
                                        float(fr["cum_factor"]),
                                    )
                                )
                return bars_by_sym, factors_by_sym, engine_name
        except Exception as exc:  # noqa: BLE001
            log.debug("duckdb_batch_bars_fallback_sqlite", error=str(exc))
        finally:
            if con_duck is not None:
                if attached:
                    _detach_safely(con_duck, "src_sq")
                try:
                    con_duck.close()
                except Exception as close_exc:  # noqa: BLE001
                    log.debug("duckdb_batch_bars_close_ignored", error=str(close_exc))

    bars_by_sym, factors_by_sym = _fetch_bars_batch_sqlite(
        conn,
        candidates=candidates,
        start_date=start_date,
        end_date=end_date,
        as_of_day=as_of_day,
        asset_types=asset_types,
        adjust=adjust,
    )
    return bars_by_sym, factors_by_sym, "sqlite_fallback"


# ---------------------------------------------------------------------------
# 2. Accelerated Coverage / Date-Range Aggregations
# ---------------------------------------------------------------------------


def compute_bars_date_bounds_by_type_accelerated(
    db_path: Path | None,
    conn: sqlite3.Connection,
    bar_types: Sequence[str],
    *,
    use_duckdb: bool = True,
) -> tuple[dict[str, tuple[str | None, str | None]], str]:
    """Compute `(min_trade_date, max_trade_date)` per `asset_type` via DuckDB or indexed SQLite."""
    clean_types = tuple(dict.fromkeys(str(t).strip() for t in bar_types if str(t).strip()))
    if not clean_types:
        return {}, "empty"

    duckdb_mod = _import_duckdb() if use_duckdb else None
    if duckdb_mod is not None and db_path is not None:
        bars_pq = fresh_parquet_source(db_path, "bars_daily_raw", layer="bronze")
        con_duck = None
        attached = False
        try:
            con_duck = duckdb_mod.connect(":memory:")
            con_duck.execute("SET autoinstall_known_extensions=false;")
            source_expr: str | None = None
            engine_name = ""
            if bars_pq is not None:
                source_expr = _parquet_source_sql(bars_pq[0], is_hive=bars_pq[1])
                engine_name = "duckdb_parquet"
            elif _attach_sqlite_ro_if_installed(con_duck, db_path, alias="src_sq"):
                attached = True
                source_expr = "src_sq.bars_daily_raw"
                engine_name = "duckdb_sqlite"

            if source_expr is not None:
                ph = ",".join("?" for _ in clean_types)
                rows = con_duck.execute(
                    f"SELECT asset_type, MIN(trade_date), MAX(trade_date) "
                    f"FROM {source_expr} WHERE asset_type IN ({ph}) GROUP BY asset_type",
                    list(clean_types),
                ).fetchall()
                bounds: dict[str, tuple[str | None, str | None]] = {}
                for row in rows:
                    atype = str(row[0])
                    mn = str(row[1])[:10] if row[1] else None
                    mx = str(row[2])[:10] if row[2] else None
                    bounds[atype] = (mn, mx)
                return bounds, engine_name
        except Exception as exc:  # noqa: BLE001
            log.debug("duckdb_date_bounds_fallback_sqlite", error=str(exc))
        finally:
            if con_duck is not None:
                if attached:
                    _detach_safely(con_duck, "src_sq")
                try:
                    con_duck.close()
                except Exception as close_exc:  # noqa: BLE001
                    log.debug("duckdb_date_bounds_close_ignored", error=str(close_exc))

    # Pure SQLite O(log N) covering-index MIN/MAX seeks per asset_type
    bounds = {}
    for btype in clean_types:
        try:
            mn_row = conn.execute(
                "SELECT MIN(trade_date) AS d FROM bars_daily_raw WHERE asset_type = ?",
                (btype,),
            ).fetchone()
            mx_row = conn.execute(
                "SELECT MAX(trade_date) AS d FROM bars_daily_raw WHERE asset_type = ?",
                (btype,),
            ).fetchone()
        except sqlite3.Error as exc:
            log.debug("unified_lake_bar_bounds_seek_failed", asset_type=btype, error=str(exc))
            continue
        mn = str(mn_row["d"])[:10] if (mn_row and mn_row["d"]) else None
        mx = str(mx_row["d"])[:10] if (mx_row and mx_row["d"]) else None
        if mn is not None or mx is not None:
            bounds[btype] = (mn, mx)
    return bounds, "sqlite_fallback"


# ---------------------------------------------------------------------------
# 3. Accelerated Valuation / Percentile Cross-Section
# ---------------------------------------------------------------------------


def _format_valuation_rows(
    rows: Sequence[tuple[Any, ...]],
    engine: str,
) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        sym = str(row[0])
        out[sym] = {
            "symbol": sym,
            "latest_date": str(row[1]) if row[1] is not None else None,
            "close": _round_opt(row[2], 6),
            "pe_ttm": _round_opt(row[3], 4),
            "pb_mrq": _round_opt(row[4], 4),
            "ps_ttm": _round_opt(row[5], 4),
            "obs_count": int(row[6] or 0),
            "pe_ttm_hist_pct": _round_opt(row[7], 2),
            "pb_mrq_hist_pct": _round_opt(row[8], 2),
            "ps_ttm_hist_pct": _round_opt(row[9], 2),
            "pe_ttm_xsec_pct": _round_opt(row[10], 2),
            "pb_mrq_xsec_pct": _round_opt(row[11], 2),
            "ps_ttm_xsec_pct": _round_opt(row[12], 2),
            "engine": engine,
        }
    return out


def _percent_rank_map(values: dict[str, float]) -> dict[str, float]:
    n = len(values)
    if n == 0:
        return {}
    if n == 1:
        only_key = next(iter(values))
        return {only_key: 50.0}
    ordered = sorted(values.items(), key=lambda kv: kv[1])
    out: dict[str, float] = {}
    i = 0
    while i < n:
        j = i
        while j + 1 < n and ordered[j + 1][1] == ordered[i][1]:
            j += 1
        rank_pct = (i / (n - 1)) * 100.0
        for k in range(i, j + 1):
            out[ordered[k][0]] = round(rank_pct, 2)
        i = j + 1
    return out


def _valuation_xsec_sqlite(
    conn: sqlite3.Connection,
    *,
    symbols: Sequence[str] | None,
    asset_types: Sequence[str] | None,
    as_of_date: str | None,
    lookback_bars: int,
) -> dict[str, dict[str, Any]]:
    clauses = ["(pe_ttm IS NOT NULL OR pb_mrq IS NOT NULL OR ps_ttm IS NOT NULL)"]
    params: list[Any] = []
    clean_syms = [str(s).strip().upper() for s in (symbols or ()) if str(s).strip()]
    clean_types = [str(t).strip().lower() for t in (asset_types or ()) if str(t).strip()]
    if clean_syms:
        ph = ",".join("?" for _ in clean_syms)
        clauses.append(f"symbol IN ({ph})")
        params.extend(clean_syms)
    if clean_types:
        ph = ",".join("?" for _ in clean_types)
        clauses.append(f"asset_type IN ({ph})")
        params.extend(clean_types)
    if as_of_date:
        day = str(as_of_date).strip()[:10]
        clauses.append("trade_date <= ?")
        clauses.append("available_at <= ?")
        params.extend([day, day])
    elif lookback_bars > 0 and not clean_syms:
        # Keep broad scans bounded to ~1.6x calendar days when lookback is finite
        cutoff = (date.today() - timedelta(days=int(lookback_bars * 2) + 30)).isoformat()
        clauses.append("trade_date >= ?")
        params.append(cutoff)

    rows = conn.execute(
        f"""
        SELECT symbol, trade_date, close, pe_ttm, pb_mrq, ps_ttm
        FROM bars_daily_raw
        WHERE {' AND '.join(clauses)}
        ORDER BY symbol ASC, trade_date DESC
        """,
        params,
    ).fetchall()

    grouped: dict[str, list[tuple[str, float | None, float | None, float | None, float | None]]] = (
        {}
    )
    for r in rows:
        sym = str(r["symbol"])
        bucket = grouped.setdefault(sym, [])
        if len(bucket) < lookback_bars:
            bucket.append(
                (
                    str(r["trade_date"]),
                    _round_opt(r["close"], 6),
                    _round_opt(r["pe_ttm"], 6),
                    _round_opt(r["pb_mrq"], 6),
                    _round_opt(r["ps_ttm"], 6),
                )
            )

    if not grouped:
        return {}

    pe_pos: dict[str, float] = {}
    pb_pos: dict[str, float] = {}
    ps_pos: dict[str, float] = {}
    prelim: dict[str, dict[str, Any]] = {}

    for sym, series in sorted(grouped.items()):
        latest_date, close, pe, pb, ps = series[0]
        pe_vals = [x[2] for x in series if x[2] is not None]
        pb_vals = [x[3] for x in series if x[3] is not None]
        ps_vals = [x[4] for x in series if x[4] is not None]

        pe_hist = (
            round(sum(1 for v in pe_vals if v <= pe) * 100.0 / len(pe_vals), 2)
            if (pe is not None and pe_vals)
            else None
        )
        pb_hist = (
            round(sum(1 for v in pb_vals if v <= pb) * 100.0 / len(pb_vals), 2)
            if (pb is not None and pb_vals)
            else None
        )
        ps_hist = (
            round(sum(1 for v in ps_vals if v <= ps) * 100.0 / len(ps_vals), 2)
            if (ps is not None and ps_vals)
            else None
        )

        if pe is not None and pe > 0:
            pe_pos[sym] = pe
        if pb is not None and pb > 0:
            pb_pos[sym] = pb
        if ps is not None and ps > 0:
            ps_pos[sym] = ps

        prelim[sym] = {
            "symbol": sym,
            "latest_date": latest_date,
            "close": close,
            "pe_ttm": _round_opt(pe, 4),
            "pb_mrq": _round_opt(pb, 4),
            "ps_ttm": _round_opt(ps, 4),
            "obs_count": len(series),
            "pe_ttm_hist_pct": pe_hist,
            "pb_mrq_hist_pct": pb_hist,
            "ps_ttm_hist_pct": ps_hist,
            "pe_ttm_xsec_pct": None,
            "pb_mrq_xsec_pct": None,
            "ps_ttm_xsec_pct": None,
            "engine": "sqlite_fallback",
        }

    pe_xsec = _percent_rank_map(pe_pos)
    pb_xsec = _percent_rank_map(pb_pos)
    ps_xsec = _percent_rank_map(ps_pos)
    for sym, entry in prelim.items():
        entry["pe_ttm_xsec_pct"] = pe_xsec.get(sym)
        entry["pb_mrq_xsec_pct"] = pb_xsec.get(sym)
        entry["ps_ttm_xsec_pct"] = ps_xsec.get(sym)
    return prelim


def compute_valuation_percentile_cross_section(
    db_path: Path | None,
    conn: sqlite3.Connection,
    *,
    symbols: Sequence[str] | None = None,
    asset_types: Sequence[str] | None = ("stock",),
    as_of_date: str | None = None,
    lookback_bars: int = 750,
    use_duckdb: bool = True,
) -> dict[str, dict[str, Any]]:
    """Compute vectorized PE/PB/PS historical & cross-sectional percentiles with SQLite fallback."""
    eff_lookback = max(1, min(int(lookback_bars), 5000))
    clean_syms = [str(s).strip().upper() for s in (symbols or ()) if str(s).strip()]
    clean_types = [str(t).strip().lower() for t in (asset_types or ()) if str(t).strip()]
    as_of_day = str(as_of_date).strip()[:10] if as_of_date else None

    duckdb_mod = _import_duckdb() if use_duckdb else None
    if duckdb_mod is not None and db_path is not None:
        bars_pq = fresh_parquet_source(db_path, "bars_daily_raw", layer="bronze")
        con_duck = None
        attached = False
        try:
            con_duck = duckdb_mod.connect(":memory:")
            con_duck.execute("SET autoinstall_known_extensions=false;")
            source_expr: str | None = None
            engine_name = ""
            if bars_pq is not None:
                source_expr = _parquet_source_sql(bars_pq[0], is_hive=bars_pq[1])
                engine_name = "duckdb_parquet"
            elif _attach_sqlite_ro_if_installed(con_duck, db_path, alias="src_sq"):
                attached = True
                source_expr = "src_sq.bars_daily_raw"
                engine_name = "duckdb_sqlite"

            where_clauses: list[str] = []
            where_params: list[Any] = []
            if clean_syms:
                ph = ",".join("?" for _ in clean_syms)
                where_clauses.append(f"AND symbol IN ({ph})")
                where_params.extend(clean_syms)
            if clean_types:
                ph = ",".join("?" for _ in clean_types)
                where_clauses.append(f"AND asset_type IN ({ph})")
                where_params.extend(clean_types)
            if as_of_day is not None:
                where_clauses.append("AND trade_date <= ?")
                where_clauses.append("AND available_at <= ?")
                where_params.extend([as_of_day, as_of_day])

            if source_expr is not None:
                sql = _VALUATION_XSEC_SQL.format(
                    source_expr=source_expr,
                    where_extra="\n      ".join(where_clauses),
                )
                rows = con_duck.execute(sql, [*where_params, eff_lookback]).fetchall()
                return _format_valuation_rows(rows, engine_name)
        except Exception as exc:  # noqa: BLE001
            log.debug("duckdb_valuation_xsec_fallback_sqlite", error=str(exc))
        finally:
            if con_duck is not None:
                if attached:
                    _detach_safely(con_duck, "src_sq")
                try:
                    con_duck.close()
                except Exception as close_exc:  # noqa: BLE001
                    log.debug("duckdb_valuation_xsec_close_ignored", error=str(close_exc))

    return _valuation_xsec_sqlite(
        conn,
        symbols=clean_syms or None,
        asset_types=clean_types or None,
        as_of_date=as_of_day,
        lookback_bars=eff_lookback,
    )


# ---------------------------------------------------------------------------
# 4. Accelerated F9 Financial PIT History & Multi-Symbol PIT Screening
# ---------------------------------------------------------------------------

_FIN_PIT_SELECT_COLS = (
    "symbol, business_date, available_at, pit_basis, report_type, "
    "roe_avg, net_profit, np_margin, gp_margin, eps_ttm, "
    "yoy_ni, yoy_equity, cash_div_ps, forecast_type, "
    "forecast_chg_up, forecast_chg_down, source"
)

_FIN_PIT_DEDUP_SQL = """
WITH filtered AS (
    SELECT
        symbol,
        business_date,
        available_at,
        pit_basis,
        report_type,
        CAST(roe_avg AS DOUBLE) AS roe_avg,
        CAST(net_profit AS DOUBLE) AS net_profit,
        CAST(np_margin AS DOUBLE) AS np_margin,
        CAST(gp_margin AS DOUBLE) AS gp_margin,
        CAST(eps_ttm AS DOUBLE) AS eps_ttm,
        CAST(yoy_ni AS DOUBLE) AS yoy_ni,
        CAST(yoy_equity AS DOUBLE) AS yoy_equity,
        CAST(cash_div_ps AS DOUBLE) AS cash_div_ps,
        forecast_type,
        CAST(forecast_chg_up AS DOUBLE) AS forecast_chg_up,
        CAST(forecast_chg_down AS DOUBLE) AS forecast_chg_down,
        source,
        ROW_NUMBER() OVER (
            PARTITION BY symbol, business_date, report_type
            ORDER BY available_at DESC, source DESC
        ) AS rev_rn
    FROM {source_expr}
    WHERE {where_sql}
),
dedup AS (
    SELECT
        symbol, business_date, available_at, pit_basis, report_type,
        roe_avg, net_profit, np_margin, gp_margin, eps_ttm,
        yoy_ni, yoy_equity, cash_div_ps, forecast_type,
        forecast_chg_up, forecast_chg_down, source,
        ROW_NUMBER() OVER (
            PARTITION BY symbol
            ORDER BY business_date DESC, report_type ASC
        ) AS sym_rn
    FROM filtered
    WHERE rev_rn = 1
)
SELECT
    symbol, business_date, available_at, pit_basis, report_type,
    roe_avg, net_profit, np_margin, gp_margin, eps_ttm,
    yoy_ni, yoy_equity, cash_div_ps, forecast_type,
    forecast_chg_up, forecast_chg_down, source
FROM dedup
WHERE sym_rn <= ?
ORDER BY symbol ASC, business_date DESC, report_type ASC
"""


def _format_financial_pit_row(row: Sequence[Any], engine: str) -> dict[str, Any]:
    return {
        "symbol": str(row[0]),
        "business_date": str(row[1]),
        "available_at": str(row[2]),
        "pit_basis": str(row[3] or "official_release"),
        "report_type": str(row[4]),
        "roe_avg": _round_opt(row[5], 6),
        "net_profit": _round_opt(row[6], 4),
        "np_margin": _round_opt(row[7], 6),
        "gp_margin": _round_opt(row[8], 6),
        "eps_ttm": _round_opt(row[9], 6),
        "yoy_ni": _round_opt(row[10], 6),
        "yoy_equity": _round_opt(row[11], 6),
        "cash_div_ps": _round_opt(row[12], 6),
        "forecast_type": str(row[13]) if row[13] is not None else None,
        "forecast_chg_up": _round_opt(row[14], 4),
        "forecast_chg_down": _round_opt(row[15], 4),
        "source": str(row[16] or ""),
        "engine": engine,
    }


def _query_financials_pit_sqlite(
    conn: sqlite3.Connection,
    *,
    clean_syms: Sequence[str],
    clean_rtypes: Sequence[str],
    start_day: str | None,
    end_day: str | None,
    as_of_day: str | None,
    limit_per_symbol: int,
) -> dict[str, list[dict[str, Any]]]:
    raw_by_key: dict[tuple[str, str, str], tuple[Any, ...]] = {}
    for idx in range(0, len(clean_syms), _BATCH_SQL_CHUNK_SIZE):
        chunk = clean_syms[idx : idx + _BATCH_SQL_CHUNK_SIZE]
        ph = ",".join("?" for _ in chunk)
        clauses = [f"symbol IN ({ph})"]
        params: list[Any] = list(chunk)
        if clean_rtypes:
            r_ph = ",".join("?" for _ in clean_rtypes)
            clauses.append(f"report_type IN ({r_ph})")
            params.extend(clean_rtypes)
        if start_day is not None:
            clauses.append("business_date >= ?")
            params.append(start_day)
        if end_day is not None:
            clauses.append("business_date <= ?")
            params.append(end_day)
        if as_of_day is not None:
            clauses.append("available_at <= ?")
            params.append(as_of_day)

        rows = conn.execute(
            f"SELECT {_FIN_PIT_SELECT_COLS} FROM financial_records_pit "
            f"WHERE {' AND '.join(clauses)} "
            f"ORDER BY symbol ASC, business_date DESC, report_type ASC, available_at DESC, source DESC",
            params,
        ).fetchall()
        for r in rows:
            tup = tuple(r)
            dedup_key = (str(tup[0]), str(tup[1]), str(tup[4]))
            if dedup_key not in raw_by_key:
                raw_by_key[dedup_key] = tup

    grouped: dict[str, list[tuple[Any, ...]]] = {}
    for tup in raw_by_key.values():
        grouped.setdefault(str(tup[0]), []).append(tup)

    out: dict[str, list[dict[str, Any]]] = {}
    for sym in sorted(grouped):
        items = grouped[sym]
        items.sort(key=lambda t: (str(t[1]), str(t[4])), reverse=False)
        # business_date DESC, report_type ASC
        items.sort(key=lambda t: str(t[4]))
        items.sort(key=lambda t: str(t[1]), reverse=True)
        out[sym] = [
            _format_financial_pit_row(t, "sqlite_fallback") for t in items[:limit_per_symbol]
        ]
    return out


def query_financials_pit_accelerated(
    db_path: Path | None,
    conn: sqlite3.Connection,
    *,
    symbols: Sequence[str],
    report_types: Sequence[str] | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    as_of_date: str | None = None,
    limit_per_symbol: int = 40,
    use_duckdb: bool = True,
) -> tuple[dict[str, list[dict[str, Any]]], str]:
    """Query F9 PIT financial history via DuckDB Parquet/SQLite with automatic SQLite fallback."""
    clean_syms = list(dict.fromkeys(str(s).strip().upper() for s in symbols if str(s).strip()))
    if not clean_syms:
        return {}, "empty"

    clean_rtypes = list(
        dict.fromkeys(str(t).strip().lower() for t in (report_types or ()) if str(t).strip())
    )
    start_day = str(start_date).strip()[:10] if start_date else None
    end_day = str(end_date).strip()[:10] if end_date else None
    as_of_day = str(as_of_date).strip()[:10] if as_of_date else None
    eff_limit = max(1, min(int(limit_per_symbol), 500))

    duckdb_mod = _import_duckdb() if use_duckdb else None
    if duckdb_mod is not None and db_path is not None:
        fin_pq = fresh_parquet_source(db_path, "financial_records_pit", layer="bronze")
        con_duck = None
        attached = False
        try:
            con_duck = duckdb_mod.connect(":memory:")
            con_duck.execute("SET autoinstall_known_extensions=false;")
            source_expr: str | None = None
            engine_name = ""
            if fin_pq is not None:
                source_expr = _parquet_source_sql(fin_pq[0], is_hive=fin_pq[1])
                engine_name = "duckdb_parquet"
            elif _attach_sqlite_ro_if_installed(con_duck, db_path, alias="src_sq"):
                attached = True
                source_expr = "src_sq.financial_records_pit"
                engine_name = "duckdb_sqlite"

            if source_expr is not None:
                ph = ",".join("?" for _ in clean_syms)
                clauses = [f"symbol IN ({ph})"]
                sql_params: list[Any] = list(clean_syms)
                if clean_rtypes:
                    r_ph = ",".join("?" for _ in clean_rtypes)
                    clauses.append(f"report_type IN ({r_ph})")
                    sql_params.extend(clean_rtypes)
                if start_day is not None:
                    clauses.append("business_date >= ?")
                    sql_params.append(start_day)
                if end_day is not None:
                    clauses.append("business_date <= ?")
                    sql_params.append(end_day)
                if as_of_day is not None:
                    clauses.append("available_at <= ?")
                    sql_params.append(as_of_day)

                sql = _FIN_PIT_DEDUP_SQL.format(
                    source_expr=source_expr,
                    where_sql=" AND ".join(clauses),
                )
                rows = con_duck.execute(sql, [*sql_params, eff_limit]).fetchall()
                out: dict[str, list[dict[str, Any]]] = {}
                for row in rows:
                    rec = _format_financial_pit_row(row, engine_name)
                    out.setdefault(rec["symbol"], []).append(rec)
                return out, engine_name
        except Exception as exc:  # noqa: BLE001
            log.debug("duckdb_financials_pit_fallback_sqlite", error=str(exc))
        finally:
            if con_duck is not None:
                if attached:
                    _detach_safely(con_duck, "src_sq")
                try:
                    con_duck.close()
                except Exception as close_exc:  # noqa: BLE001
                    log.debug("duckdb_financials_pit_close_ignored", error=str(close_exc))

    result = _query_financials_pit_sqlite(
        conn,
        clean_syms=clean_syms,
        clean_rtypes=clean_rtypes,
        start_day=start_day,
        end_day=end_day,
        as_of_day=as_of_day,
        limit_per_symbol=eff_limit,
    )
    return result, "sqlite_fallback"


_PIT_SCREEN_SQL = """
WITH latest_bars AS (
    SELECT
        symbol,
        trade_date,
        CAST(close AS DOUBLE) AS close,
        CAST(pe_ttm AS DOUBLE) AS pe_ttm,
        CAST(pb_mrq AS DOUBLE) AS pb_mrq,
        CAST(ps_ttm AS DOUBLE) AS ps_ttm,
        CAST(pct_chg AS DOUBLE) AS pct_chg,
        CAST(turnover_rate_pct AS DOUBLE) AS turnover_rate_pct,
        ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY trade_date DESC) AS rn
    FROM {bars_expr}
    WHERE {bars_where}
),
latest_fin AS (
    SELECT
        symbol,
        business_date,
        available_at,
        CAST(roe_avg AS DOUBLE) AS roe_avg,
        CAST(net_profit AS DOUBLE) AS net_profit,
        CAST(np_margin AS DOUBLE) AS np_margin,
        CAST(gp_margin AS DOUBLE) AS gp_margin,
        CAST(eps_ttm AS DOUBLE) AS eps_ttm,
        CAST(yoy_ni AS DOUBLE) AS yoy_ni,
        CAST(yoy_equity AS DOUBLE) AS yoy_equity,
        ROW_NUMBER() OVER (
            PARTITION BY symbol
            ORDER BY business_date DESC, available_at DESC, source DESC
        ) AS rn
    FROM {fin_expr}
    WHERE {fin_where}
)
SELECT
    b.symbol,
    b.trade_date,
    b.close,
    b.pe_ttm,
    b.pb_mrq,
    b.ps_ttm,
    b.pct_chg,
    b.turnover_rate_pct,
    f.business_date,
    f.available_at,
    f.roe_avg,
    f.net_profit,
    f.np_margin,
    f.gp_margin,
    f.eps_ttm,
    f.yoy_ni,
    f.yoy_equity
FROM latest_bars b
LEFT JOIN latest_fin f ON f.symbol = b.symbol AND f.rn = 1
WHERE b.rn = 1
  {screen_where}
ORDER BY
    CASE WHEN f.roe_avg IS NULL THEN 1 ELSE 0 END ASC,
    f.roe_avg DESC,
    CASE WHEN b.pe_ttm IS NULL THEN 1 ELSE 0 END ASC,
    b.pe_ttm ASC,
    b.symbol ASC
LIMIT ?
"""


def _format_screen_row(row: Sequence[Any], engine: str) -> dict[str, Any]:
    return {
        "symbol": str(row[0]),
        "trade_date": str(row[1]) if row[1] is not None else None,
        "close": _round_opt(row[2], 6),
        "pe_ttm": _round_opt(row[3], 4),
        "pb_mrq": _round_opt(row[4], 4),
        "ps_ttm": _round_opt(row[5], 4),
        "pct_chg": _round_opt(row[6], 4),
        "turnover_rate_pct": _round_opt(row[7], 4),
        "fin_business_date": str(row[8]) if row[8] is not None else None,
        "fin_available_at": str(row[9]) if row[9] is not None else None,
        "roe_avg": _round_opt(row[10], 6),
        "net_profit": _round_opt(row[11], 4),
        "np_margin": _round_opt(row[12], 6),
        "gp_margin": _round_opt(row[13], 6),
        "eps_ttm": _round_opt(row[14], 6),
        "yoy_ni": _round_opt(row[15], 6),
        "yoy_equity": _round_opt(row[16], 6),
        "engine": engine,
    }


def _screen_pit_symbols_sqlite(
    conn: sqlite3.Connection,
    *,
    clean_syms: Sequence[str],
    clean_types: Sequence[str],
    as_of_day: str | None,
    min_roe_avg: float | None,
    min_pe_ttm: float | None,
    max_pe_ttm: float | None,
    max_pb_mrq: float | None,
    min_yoy_ni: float | None,
    report_type: str,
    eff_limit: int,
) -> list[dict[str, Any]]:
    bar_clauses = ["1=1"]
    bar_params: list[Any] = []
    if clean_syms:
        ph = ",".join("?" for _ in clean_syms)
        bar_clauses.append(f"symbol IN ({ph})")
        bar_params.extend(clean_syms)
    if clean_types:
        ph = ",".join("?" for _ in clean_types)
        bar_clauses.append(f"asset_type IN ({ph})")
        bar_params.extend(clean_types)
    if as_of_day is not None:
        bar_clauses.append("trade_date <= ?")
        bar_clauses.append("available_at <= ?")
        bar_params.extend([as_of_day, as_of_day])

    bar_rows = conn.execute(
        f"""
        SELECT symbol, trade_date, close, pe_ttm, pb_mrq, ps_ttm, pct_chg, turnover_rate_pct
        FROM bars_daily_raw
        WHERE {' AND '.join(bar_clauses)}
        ORDER BY symbol ASC, trade_date DESC
        """,
        bar_params,
    ).fetchall()

    latest_bars: dict[str, tuple[Any, ...]] = {}
    for r in bar_rows:
        sym = str(r["symbol"])
        if sym not in latest_bars:
            latest_bars[sym] = tuple(r)
    if not latest_bars:
        return []

    matched_syms = sorted(latest_bars.keys())
    latest_fin: dict[str, tuple[Any, ...]] = {}
    for idx in range(0, len(matched_syms), _BATCH_SQL_CHUNK_SIZE):
        chunk = matched_syms[idx : idx + _BATCH_SQL_CHUNK_SIZE]
        ph = ",".join("?" for _ in chunk)
        fin_clauses = [f"symbol IN ({ph})", "report_type = ?"]
        fin_params: list[Any] = [*chunk, report_type]
        if as_of_day is not None:
            fin_clauses.append("available_at <= ?")
            fin_params.append(as_of_day)
        fin_rows = conn.execute(
            f"""
            SELECT symbol, business_date, available_at, roe_avg, net_profit,
                   np_margin, gp_margin, eps_ttm, yoy_ni, yoy_equity
            FROM financial_records_pit
            WHERE {' AND '.join(fin_clauses)}
            ORDER BY symbol ASC, business_date DESC, available_at DESC, source DESC
            """,
            fin_params,
        ).fetchall()
        for fr in fin_rows:
            sym = str(fr["symbol"])
            if sym not in latest_fin:
                latest_fin[sym] = tuple(fr)

    candidates: list[tuple[Any, ...]] = []
    for sym in matched_syms:
        b = latest_bars[sym]
        f = latest_fin.get(sym)
        pe_val = _round_opt(b[3], 8)
        pb_val = _round_opt(b[4], 8)
        roe_val = _round_opt(f[3], 8) if f is not None else None
        yoy_val = _round_opt(f[8], 8) if f is not None else None

        if min_roe_avg is not None and (roe_val is None or roe_val < min_roe_avg):
            continue
        if min_pe_ttm is not None and (pe_val is None or pe_val < min_pe_ttm):
            continue
        if max_pe_ttm is not None and (pe_val is None or pe_val > max_pe_ttm):
            continue
        if max_pb_mrq is not None and (pb_val is None or pb_val > max_pb_mrq):
            continue
        if min_yoy_ni is not None and (yoy_val is None or yoy_val < min_yoy_ni):
            continue

        fin_tail = f[1:] if f is not None else (None,) * 9
        candidates.append((*b, *fin_tail))

    candidates.sort(
        key=lambda row: (
            1 if row[10] is None else 0,
            -(float(row[10]) if row[10] is not None else 0.0),
            1 if row[3] is None else 0,
            float(row[3]) if row[3] is not None else 0.0,
            str(row[0]),
        )
    )
    return [_format_screen_row(r, "sqlite_fallback") for r in candidates[:eff_limit]]


def screen_pit_symbols_accelerated(
    db_path: Path | None,
    conn: sqlite3.Connection,
    *,
    symbols: Sequence[str] | None = None,
    asset_types: Sequence[str] | None = ("stock",),
    as_of_date: str | None = None,
    min_roe_avg: float | None = None,
    min_pe_ttm: float | None = None,
    max_pe_ttm: float | None = None,
    max_pb_mrq: float | None = None,
    min_yoy_ni: float | None = None,
    report_type: str = "profit",
    limit: int = 100,
    use_duckdb: bool = True,
) -> tuple[list[dict[str, Any]], str]:
    """Multi-symbol PIT valuation + financial screening via DuckDB with SQLite fallback."""
    clean_syms = list(
        dict.fromkeys(str(s).strip().upper() for s in (symbols or ()) if str(s).strip())
    )
    clean_types = list(
        dict.fromkeys(str(t).strip().lower() for t in (asset_types or ()) if str(t).strip())
    )
    as_of_day = str(as_of_date).strip()[:10] if as_of_date else None
    clean_rtype = str(report_type or "profit").strip().lower() or "profit"
    eff_limit = max(1, min(int(limit), 1000))

    duckdb_mod = _import_duckdb() if use_duckdb else None
    if duckdb_mod is not None and db_path is not None:
        bars_pq = fresh_parquet_source(db_path, "bars_daily_raw", layer="bronze")
        fin_pq = fresh_parquet_source(db_path, "financial_records_pit", layer="bronze")
        con_duck = None
        attached = False
        try:
            con_duck = duckdb_mod.connect(":memory:")
            con_duck.execute("SET autoinstall_known_extensions=false;")
            bars_expr: str | None = None
            fin_expr: str | None = None
            engine_name = ""
            if bars_pq is not None and fin_pq is not None:
                bars_expr = _parquet_source_sql(bars_pq[0], is_hive=bars_pq[1])
                fin_expr = _parquet_source_sql(fin_pq[0], is_hive=fin_pq[1])
                engine_name = "duckdb_parquet"
            elif _attach_sqlite_ro_if_installed(con_duck, db_path, alias="src_sq"):
                attached = True
                bars_expr = "src_sq.bars_daily_raw"
                fin_expr = "src_sq.financial_records_pit"
                engine_name = "duckdb_sqlite"

            if bars_expr is not None and fin_expr is not None:
                bar_clauses = ["1=1"]
                bar_params: list[Any] = []
                if clean_syms:
                    ph = ",".join("?" for _ in clean_syms)
                    bar_clauses.append(f"symbol IN ({ph})")
                    bar_params.extend(clean_syms)
                if clean_types:
                    ph = ",".join("?" for _ in clean_types)
                    bar_clauses.append(f"asset_type IN ({ph})")
                    bar_params.extend(clean_types)
                if as_of_day is not None:
                    bar_clauses.append("trade_date <= ?")
                    bar_clauses.append("available_at <= ?")
                    bar_params.extend([as_of_day, as_of_day])

                fin_clauses = ["report_type = ?"]
                fin_params: list[Any] = [clean_rtype]
                if clean_syms:
                    ph = ",".join("?" for _ in clean_syms)
                    fin_clauses.append(f"symbol IN ({ph})")
                    fin_params.extend(clean_syms)
                if as_of_day is not None:
                    fin_clauses.append("available_at <= ?")
                    fin_params.append(as_of_day)

                screen_clauses: list[str] = []
                screen_params: list[Any] = []
                if min_roe_avg is not None:
                    screen_clauses.append("AND f.roe_avg IS NOT NULL AND f.roe_avg >= ?")
                    screen_params.append(float(min_roe_avg))
                if min_pe_ttm is not None:
                    screen_clauses.append("AND b.pe_ttm IS NOT NULL AND b.pe_ttm >= ?")
                    screen_params.append(float(min_pe_ttm))
                if max_pe_ttm is not None:
                    screen_clauses.append("AND b.pe_ttm IS NOT NULL AND b.pe_ttm <= ?")
                    screen_params.append(float(max_pe_ttm))
                if max_pb_mrq is not None:
                    screen_clauses.append("AND b.pb_mrq IS NOT NULL AND b.pb_mrq <= ?")
                    screen_params.append(float(max_pb_mrq))
                if min_yoy_ni is not None:
                    screen_clauses.append("AND f.yoy_ni IS NOT NULL AND f.yoy_ni >= ?")
                    screen_params.append(float(min_yoy_ni))

                sql = _PIT_SCREEN_SQL.format(
                    bars_expr=bars_expr,
                    bars_where=" AND ".join(bar_clauses),
                    fin_expr=fin_expr,
                    fin_where=" AND ".join(fin_clauses),
                    screen_where="\n  ".join(screen_clauses),
                )
                rows = con_duck.execute(
                    sql,
                    [*bar_params, *fin_params, *screen_params, eff_limit],
                ).fetchall()
                return [_format_screen_row(r, engine_name) for r in rows], engine_name
        except Exception as exc:  # noqa: BLE001
            log.debug("duckdb_pit_screen_fallback_sqlite", error=str(exc))
        finally:
            if con_duck is not None:
                if attached:
                    _detach_safely(con_duck, "src_sq")
                try:
                    con_duck.close()
                except Exception as close_exc:  # noqa: BLE001
                    log.debug("duckdb_pit_screen_close_ignored", error=str(close_exc))

    rows_sq = _screen_pit_symbols_sqlite(
        conn,
        clean_syms=clean_syms,
        clean_types=clean_types,
        as_of_day=as_of_day,
        min_roe_avg=min_roe_avg,
        min_pe_ttm=min_pe_ttm,
        max_pe_ttm=max_pe_ttm,
        max_pb_mrq=max_pb_mrq,
        min_yoy_ni=min_yoy_ni,
        report_type=clean_rtype,
        eff_limit=eff_limit,
    )
    return rows_sq, "sqlite_fallback"
