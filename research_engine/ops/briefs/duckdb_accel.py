"""Optional DuckDB-accelerated vectorized cross-section helper with pure-SQLite fallback.

Provides fast vectorized multi-symbol return / moving-average / volatility / rank analytics
over `bars_daily_raw` for `research_engine.ops.briefs` and `research_engine.ops.diagnosis`.

Execution tiers (strictly offline, zero network extension downloads):
1. `duckdb_parquet`: Direct DuckDB vectorized scan over a fresh sibling Parquet mirror
   (`bronze/bars_daily_raw` or `bronze/bars_daily_raw.parquet`) when mtime >= SQLite DB/WAL.
2. `duckdb_sqlite`: Read-only DuckDB `sqlite_scanner` ATTACH when the `sqlite` extension is
   already installed locally (`autoinstall_known_extensions=false`).
3. `duckdb_memory`: Bounded SQLite slice loaded into an in-memory DuckDB relation for
   vectorized window SQL (works with DuckDB core alone, zero extensions required).
4. `sqlite_fallback`: Automatic pure-SQLite + stdlib fallback whenever `duckdb` is absent,
   disabled (`use_duckdb=False`), or raises a runtime error.
"""

from __future__ import annotations

import logging
import math
import os
import sqlite3
import statistics
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from research_engine.ingest.lake_store import connect_research

log = logging.getLogger(__name__)

_CROSS_SECTION_SQL = """
WITH filtered AS (
    SELECT
        symbol,
        trade_date,
        CAST(close AS DOUBLE) AS close,
        CAST(amount AS DOUBLE) AS amount,
        CAST(pct_chg AS DOUBLE) AS pct_chg
    FROM {source_expr}
    WHERE close IS NOT NULL AND close > 0
      {where_extra}
),
ranked AS (
    SELECT
        symbol,
        trade_date,
        close,
        amount,
        pct_chg,
        ROW_NUMBER() OVER (PARTITION BY symbol ORDER BY trade_date DESC) AS rn,
        LEAD(close, 1) OVER (PARTITION BY symbol ORDER BY trade_date DESC) AS prev_close_1,
        LEAD(close, 5) OVER (PARTITION BY symbol ORDER BY trade_date DESC) AS prev_close_5,
        LEAD(close, 20) OVER (PARTITION BY symbol ORDER BY trade_date DESC) AS prev_close_20,
        LEAD(close, 60) OVER (PARTITION BY symbol ORDER BY trade_date DESC) AS prev_close_60
    FROM filtered
),
windowed AS (
    SELECT
        symbol,
        trade_date,
        close,
        amount,
        pct_chg,
        rn,
        prev_close_1,
        prev_close_5,
        prev_close_20,
        prev_close_60,
        CASE
            WHEN prev_close_1 IS NOT NULL AND prev_close_1 > 0
            THEN (close / prev_close_1 - 1.0) * 100.0
            ELSE NULL
        END AS daily_ret_pct
    FROM ranked
    WHERE rn <= ?
),
agg AS (
    SELECT
        symbol,
        MAX(CASE WHEN rn = 1 THEN trade_date END) AS latest_date,
        MAX(CASE WHEN rn = 1 THEN close END) AS latest_close,
        MAX(CASE WHEN rn = 1 THEN pct_chg END) AS latest_pct_chg,
        MAX(CASE WHEN rn = 1 THEN prev_close_1 END) AS c_prev_1,
        MAX(CASE WHEN rn = 1 THEN prev_close_5 END) AS c_prev_5,
        MAX(CASE WHEN rn = 1 THEN prev_close_20 END) AS c_prev_20,
        MAX(CASE WHEN rn = 1 THEN prev_close_60 END) AS c_prev_60,
        COUNT(*) AS bar_count,
        AVG(CASE WHEN rn <= 20 THEN close END) AS ma20_raw,
        COUNT(CASE WHEN rn <= 20 THEN close END) AS ma20_cnt,
        AVG(CASE WHEN rn <= 60 THEN close END) AS ma60_raw,
        COUNT(CASE WHEN rn <= 60 THEN close END) AS ma60_cnt,
        AVG(CASE WHEN rn <= 20 THEN amount END) AS avg_amount_20d,
        STDDEV_SAMP(CASE WHEN rn <= 20 THEN daily_ret_pct END) AS vol_20d_pct
    FROM windowed
    GROUP BY symbol
),
metrics AS (
    SELECT
        symbol,
        latest_date,
        latest_close AS close,
        bar_count,
        CASE
            WHEN c_prev_1 IS NOT NULL AND c_prev_1 > 0
            THEN (latest_close / c_prev_1 - 1.0) * 100.0
            ELSE latest_pct_chg
        END AS ret_1d_pct,
        CASE
            WHEN c_prev_5 IS NOT NULL AND c_prev_5 > 0
            THEN (latest_close / c_prev_5 - 1.0) * 100.0
            ELSE NULL
        END AS ret_5d_pct,
        CASE
            WHEN c_prev_20 IS NOT NULL AND c_prev_20 > 0
            THEN (latest_close / c_prev_20 - 1.0) * 100.0
            ELSE NULL
        END AS ret_20d_pct,
        CASE
            WHEN c_prev_60 IS NOT NULL AND c_prev_60 > 0
            THEN (latest_close / c_prev_60 - 1.0) * 100.0
            ELSE NULL
        END AS ret_60d_pct,
        CASE WHEN ma20_cnt >= 20 THEN ma20_raw ELSE NULL END AS ma20,
        CASE WHEN ma60_cnt >= 60 THEN ma60_raw ELSE NULL END AS ma60,
        avg_amount_20d,
        vol_20d_pct
    FROM agg
),
non_null_ranks AS (
    SELECT
        symbol,
        CASE
            WHEN COUNT(*) OVER () > 1
            THEN PERCENT_RANK() OVER (ORDER BY ret_20d_pct) * 100.0
            ELSE 50.0
        END AS ret_20d_rank_pct
    FROM metrics
    WHERE ret_20d_pct IS NOT NULL
)
SELECT
    m.symbol,
    m.latest_date,
    m.close,
    m.bar_count,
    m.ret_1d_pct,
    m.ret_5d_pct,
    m.ret_20d_pct,
    m.ret_60d_pct,
    m.ma20,
    m.ma60,
    CASE
        WHEN m.ma20 IS NOT NULL AND m.ma20 > 0
        THEN (m.close / m.ma20 - 1.0) * 100.0
        ELSE NULL
    END AS dist_ma20_pct,
    m.avg_amount_20d,
    m.vol_20d_pct,
    r.ret_20d_rank_pct
FROM metrics m
LEFT JOIN non_null_ranks r ON r.symbol = m.symbol
ORDER BY m.symbol ASC
"""


def _import_duckdb() -> Any | None:
    try:
        import duckdb  # type: ignore[import-not-found]

        return duckdb
    except ImportError:
        return None


def is_duckdb_available() -> bool:
    """Return True when the optional `duckdb` package can be imported."""
    return _import_duckdb() is not None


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


def _resolve_db_path(conn: sqlite3.Connection | None, db_path: Path | None) -> Path | None:
    if db_path is not None:
        return Path(db_path)
    if conn is None:
        return None
    try:
        for row in conn.execute("PRAGMA database_list").fetchall():
            name = str(row[1]) if len(row) > 1 else ""
            file_str = str(row[2]) if len(row) > 2 else ""
            if name == "main" and file_str and file_str != ":memory:":
                return Path(file_str)
    except sqlite3.Error:
        return None
    return None


def _fresh_parquet_glob(db_path: Path) -> str | None:
    """Return a DuckDB `read_parquet(...)` path when a fresh sibling Parquet mirror exists."""
    try:
        db_mtime_ns = os.stat(db_path).st_mtime_ns
    except OSError:
        return None
    wal_path = Path(f"{db_path}-wal")
    try:
        if wal_path.is_file():
            wal_stat = os.stat(wal_path)
            if wal_stat.st_size > 0:
                db_mtime_ns = max(db_mtime_ns, wal_stat.st_mtime_ns)
    except OSError:
        pass

    bronze_dir = db_path.parent / "bronze"
    pq_dir = bronze_dir / "bars_daily_raw"
    if pq_dir.is_dir():
        pq_files = [p for p in pq_dir.rglob("*.parquet") if p.is_file()]
        if pq_files:
            newest_pq = max(p.stat().st_mtime_ns for p in pq_files)
            if newest_pq >= db_mtime_ns:
                return (pq_dir / "**" / "*.parquet").as_posix()

    pq_file = bronze_dir / "bars_daily_raw.parquet"
    if pq_file.is_file():
        try:
            if pq_file.stat().st_mtime_ns >= db_mtime_ns:
                return pq_file.as_posix()
        except OSError:
            return None
    return None


def _escape_sql_literal(value: str) -> str:
    return value.replace("'", "''")


def _build_where_clause(
    *,
    symbols: Sequence[str] | None,
    asset_types: Sequence[str] | None,
    as_of_date: str | None,
) -> tuple[str, list[Any]]:
    clauses: list[str] = []
    params: list[Any] = []
    if symbols:
        clean_syms = [str(s).strip() for s in symbols if str(s).strip()]
        if clean_syms:
            placeholders = ", ".join("?" for _ in clean_syms)
            clauses.append(f"AND symbol IN ({placeholders})")
            params.extend(clean_syms)
    if asset_types:
        clean_types = [str(t).strip() for t in asset_types if str(t).strip()]
        if clean_types:
            placeholders = ", ".join("?" for _ in clean_types)
            clauses.append(f"AND asset_type IN ({placeholders})")
            params.extend(clean_types)
    if as_of_date:
        clauses.append("AND trade_date <= ?")
        params.append(str(as_of_date).strip()[:10])
    return ("\n      ".join(clauses), params)


def _format_duckdb_rows(rows: Sequence[tuple[Any, ...]], engine: str) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        sym = str(row[0])
        out[sym] = {
            "symbol": sym,
            "latest_date": str(row[1]) if row[1] is not None else None,
            "close": _round_opt(row[2], 6),
            "bar_count": int(row[3] or 0),
            "ret_1d_pct": _round_opt(row[4], 4),
            "ret_5d_pct": _round_opt(row[5], 4),
            "ret_20d_pct": _round_opt(row[6], 4),
            "ret_60d_pct": _round_opt(row[7], 4),
            "ma20": _round_opt(row[8], 6),
            "ma60": _round_opt(row[9], 6),
            "dist_ma20_pct": _round_opt(row[10], 4),
            "avg_amount_20d": _round_opt(row[11], 2),
            "vol_20d_pct": _round_opt(row[12], 4),
            "ret_20d_rank_pct": _round_opt(row[13], 2),
            "engine": engine,
        }
    return out


def _query_via_duckdb(
    duckdb_mod: Any,
    *,
    conn: sqlite3.Connection | None,
    resolved_db_path: Path | None,
    symbols: Sequence[str] | None,
    asset_types: Sequence[str] | None,
    as_of_date: str | None,
    lookback_bars: int,
) -> dict[str, dict[str, Any]] | None:
    where_extra, where_params = _build_where_clause(
        symbols=symbols,
        asset_types=asset_types,
        as_of_date=as_of_date,
    )
    con_duck = duckdb_mod.connect(":memory:")
    try:
        con_duck.execute("SET autoinstall_known_extensions=false;")
        # Tier 1: Direct Parquet scan if a fresh sibling mirror exists
        if resolved_db_path is not None:
            pq_glob = _fresh_parquet_glob(resolved_db_path)
            if pq_glob is not None:
                try:
                    escaped = _escape_sql_literal(pq_glob)
                    sql = _CROSS_SECTION_SQL.format(
                        source_expr=f"read_parquet('{escaped}', hive_partitioning=true)",
                        where_extra=where_extra,
                    )
                    rows = con_duck.execute(sql, [*where_params, lookback_bars]).fetchall()
                    return _format_duckdb_rows(rows, "duckdb_parquet")
                except Exception as exc:  # noqa: BLE001
                    log.debug("duckdb_parquet_cross_section_fallback error=%s", exc)

        # Tier 2: Local pre-installed sqlite_scanner RO ATTACH (never downloads over network)
        if resolved_db_path is not None and resolved_db_path.is_file():
            try:
                ext_rows = con_duck.execute(
                    "SELECT installed, loaded FROM duckdb_extensions() "
                    "WHERE extension_name IN ('sqlite', 'sqlite_scanner')"
                ).fetchall()
                has_sqlite_ext = any(bool(r[0]) or bool(r[1]) for r in ext_rows)
                if has_sqlite_ext:
                    if not any(bool(r[1]) for r in ext_rows):
                        con_duck.execute("LOAD sqlite;")
                    escaped_db = _escape_sql_literal(resolved_db_path.as_posix())
                    con_duck.execute(f"ATTACH '{escaped_db}' AS src_sq (TYPE SQLITE, READ_ONLY);")
                    try:
                        sql = _CROSS_SECTION_SQL.format(
                            source_expr="src_sq.bars_daily_raw",
                            where_extra=where_extra,
                        )
                        rows = con_duck.execute(sql, [*where_params, lookback_bars]).fetchall()
                        return _format_duckdb_rows(rows, "duckdb_sqlite")
                    finally:
                        try:
                            con_duck.execute("DETACH src_sq;")
                        except Exception as detach_exc:  # noqa: BLE001
                            log.debug("duckdb_sqlite_detach_ignored error=%s", detach_exc)
            except Exception as exc:  # noqa: BLE001
                log.debug("duckdb_sqlite_cross_section_fallback error=%s", exc)

        # Tier 3: Bounded SQLite slice -> in-memory DuckDB vectorized window SQL
        raw_rows = _fetch_raw_bars_from_sqlite(
            conn=conn,
            resolved_db_path=resolved_db_path,
            symbols=symbols,
            asset_types=asset_types,
            as_of_date=as_of_date,
        )
        if not raw_rows:
            return {}
        con_duck.execute(
            "CREATE TEMP TABLE mem_bars ("
            "symbol VARCHAR, trade_date VARCHAR, close DOUBLE, amount DOUBLE, pct_chg DOUBLE"
            ")"
        )
        con_duck.executemany("INSERT INTO mem_bars VALUES (?, ?, ?, ?, ?)", raw_rows)
        sql = _CROSS_SECTION_SQL.format(source_expr="mem_bars", where_extra="")
        rows = con_duck.execute(sql, [lookback_bars]).fetchall()
        return _format_duckdb_rows(rows, "duckdb_memory")
    except Exception as exc:  # noqa: BLE001
        log.debug("duckdb_cross_section_failed_fallback_sqlite error=%s", exc)
        return None
    finally:
        try:
            con_duck.close()
        except Exception as close_exc:  # noqa: BLE001
            log.debug("duckdb_close_ignored error=%s", close_exc)


def _fetch_raw_bars_from_sqlite(
    *,
    conn: sqlite3.Connection | None,
    resolved_db_path: Path | None,
    symbols: Sequence[str] | None,
    asset_types: Sequence[str] | None,
    as_of_date: str | None,
) -> list[tuple[Any, ...]]:
    def _run_on_conn(c: sqlite3.Connection) -> list[tuple[Any, ...]]:
        col_rows = c.execute("PRAGMA table_info(bars_daily_raw)").fetchall()
        cols = {str(r[1]) for r in col_rows}
        if not {"symbol", "trade_date", "close"}.issubset(cols):
            return []
        amt_expr = "amount" if "amount" in cols else "NULL AS amount"
        pct_expr = "pct_chg" if "pct_chg" in cols else "NULL AS pct_chg"
        effective_asset_types = asset_types if "asset_type" in cols else None
        where_extra, where_params = _build_where_clause(
            symbols=symbols,
            asset_types=effective_asset_types,
            as_of_date=as_of_date,
        )
        sql = (
            f"SELECT symbol, trade_date, close, {amt_expr}, {pct_expr} "
            "FROM bars_daily_raw "
            f"WHERE close IS NOT NULL AND close > 0 {where_extra} "
            "ORDER BY symbol ASC, trade_date DESC"
        )
        return [tuple(r) for r in c.execute(sql, where_params).fetchall()]

    if conn is not None:
        return _run_on_conn(conn)
    if resolved_db_path is None or not resolved_db_path.is_file():
        return []
    with connect_research(db_path=resolved_db_path, readonly=True) as ro_conn:
        return _run_on_conn(ro_conn)


def _compute_cross_section_sqlite_fallback(
    raw_rows: Sequence[tuple[Any, ...]],
    *,
    lookback_bars: int,
) -> dict[str, dict[str, Any]]:
    grouped: dict[str, list[tuple[str, float, float | None, float | None]]] = {}
    for row in raw_rows:
        sym = str(row[0])
        bucket = grouped.setdefault(sym, [])
        if len(bucket) >= lookback_bars:
            continue
        close_v = _round_opt(row[2], 12)
        if close_v is None or close_v <= 0:
            continue
        amt_v = _round_opt(row[3], 6)
        pct_v = _round_opt(row[4], 6)
        bucket.append((str(row[1]), close_v, amt_v, pct_v))

    out: dict[str, dict[str, Any]] = {}
    ret20_pairs: list[tuple[str, float]] = []
    for sym in sorted(grouped.keys()):
        series = grouped[sym]
        if not series:
            continue
        latest_date, latest_close, _, latest_pct_chg = series[0]
        n = len(series)

        def _ret(
            offset: int,
            *,
            _series: list[tuple[str, float, float | None, float | None]] = series,
            _n: int = n,
            _latest: float = latest_close,
        ) -> float | None:
            if _n > offset and _series[offset][1] > 0:
                return (_latest / _series[offset][1] - 1.0) * 100.0
            return None

        ret_1d = _ret(1)
        if ret_1d is None:
            ret_1d = latest_pct_chg
        ret_5d = _ret(5)
        ret_20d = _ret(20)
        ret_60d = _ret(60)

        closes_20 = [pt[1] for pt in series[:20]]
        ma20 = (sum(closes_20) / len(closes_20)) if len(closes_20) >= 20 else None
        closes_60 = [pt[1] for pt in series[:60]]
        ma60 = (sum(closes_60) / len(closes_60)) if len(closes_60) >= 60 else None
        dist_ma20 = ((latest_close / ma20 - 1.0) * 100.0) if (ma20 and ma20 > 0) else None

        amts_20 = [pt[2] for pt in series[:20] if pt[2] is not None]
        avg_amt_20 = (sum(amts_20) / len(amts_20)) if amts_20 else None

        daily_rets_20: list[float] = []
        for idx in range(min(20, n - 1)):
            c_cur = series[idx][1]
            c_prev = series[idx + 1][1]
            if c_prev > 0:
                daily_rets_20.append((c_cur / c_prev - 1.0) * 100.0)
        vol_20 = statistics.stdev(daily_rets_20) if len(daily_rets_20) >= 2 else None

        if ret_20d is not None:
            ret20_pairs.append((sym, ret_20d))

        out[sym] = {
            "symbol": sym,
            "latest_date": latest_date,
            "close": _round_opt(latest_close, 6),
            "bar_count": n,
            "ret_1d_pct": _round_opt(ret_1d, 4),
            "ret_5d_pct": _round_opt(ret_5d, 4),
            "ret_20d_pct": _round_opt(ret_20d, 4),
            "ret_60d_pct": _round_opt(ret_60d, 4),
            "ma20": _round_opt(ma20, 6),
            "ma60": _round_opt(ma60, 6),
            "dist_ma20_pct": _round_opt(dist_ma20, 4),
            "avg_amount_20d": _round_opt(avg_amt_20, 2),
            "vol_20d_pct": _round_opt(vol_20, 4),
            "ret_20d_rank_pct": None,
            "engine": "sqlite_fallback",
        }

    # Exact PERCENT_RANK() parity with SQL: count(v < val) / (N - 1) * 100 when N > 1 else 50.0
    n_valid = len(ret20_pairs)
    if n_valid == 1:
        out[ret20_pairs[0][0]]["ret_20d_rank_pct"] = 50.0
    elif n_valid > 1:
        sorted_vals = sorted(val for _, val in ret20_pairs)
        first_pos: dict[float, int] = {}
        for idx, val in enumerate(sorted_vals):
            first_pos.setdefault(val, idx)
        for sym, val in ret20_pairs:
            out[sym]["ret_20d_rank_pct"] = _round_opt(first_pos[val] * 100.0 / (n_valid - 1), 2)

    return out


def compute_bars_cross_section(
    conn: sqlite3.Connection | None = None,
    *,
    db_path: Path | None = None,
    symbols: Sequence[str] | None = None,
    asset_types: Sequence[str] | None = None,
    as_of_date: str | None = None,
    lookback_days: int = 90,
    use_duckdb: bool = True,
) -> dict[str, dict[str, Any]]:
    """Compute vectorized multi-symbol cross-section metrics with DuckDB or SQLite fallback.

    Returns a dict keyed by `symbol` with latest close, 1D/5D/20D/60D returns, MA20/MA60,
    MA20 distance, 20D avg amount, 20D return volatility, 20D cross-sectional percentile rank,
    and the execution `engine` tag (`duckdb_parquet` | `duckdb_sqlite` | `duckdb_memory` |
    `sqlite_fallback`).
    """
    if symbols is not None and len(symbols) == 0:
        return {}
    lookback_bars = max(2, int(lookback_days))
    resolved_db_path = _resolve_db_path(conn, db_path)

    if use_duckdb:
        duckdb_mod = _import_duckdb()
        if duckdb_mod is not None:
            duck_res = _query_via_duckdb(
                duckdb_mod,
                conn=conn,
                resolved_db_path=resolved_db_path,
                symbols=symbols,
                asset_types=asset_types,
                as_of_date=as_of_date,
                lookback_bars=lookback_bars,
            )
            if duck_res is not None:
                return duck_res

    try:
        raw_rows = _fetch_raw_bars_from_sqlite(
            conn=conn,
            resolved_db_path=resolved_db_path,
            symbols=symbols,
            asset_types=asset_types,
            as_of_date=as_of_date,
        )
    except sqlite3.Error as exc:
        log.debug("sqlite_cross_section_query_failed error=%s", exc)
        return {}

    return _compute_cross_section_sqlite_fallback(raw_rows, lookback_bars=lookback_bars)


__all__ = [
    "compute_bars_cross_section",
    "is_duckdb_available",
]
