"""Unified lake status summary, asset coverage, open gaps, dim_assets search cache, and table preview."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core import lake_common as _lake_common
from core.observability import get_logger

from ...asset_directory import POLYPHONIC_INITIALS, pinyin_abbr
from ..models import LocalStoreError
from ..workdisk import verify_workdisk_root
from .cache import sqlite_file_fingerprint
from .duckdb_accel import (
    compute_bars_date_bounds_by_type_accelerated,
    resolve_table_parquet_synced_at,
)
from .helpers import (
    _ASSET_COVERAGE_GROUPS,
    _DIM_ASSETS_QUERY_CACHE_MAX,
    _DISK_USAGE_CACHE_TTL_SECONDS,
    _DISK_USAGE_FALLBACK_LOCK,
    _PREVIEW_FALLBACK_ORDER_COLS,
    _PREVIEW_LIMIT_MAX,
    _PREVIEW_LIMIT_MIN,
    _SAFE_SQL_IDENT_RE,
    _infer_preview_column_types,
    _json_safe_cell,
    _utc_now,
)

log = get_logger(__name__)

DATASET_DISPLAY_PRIORITY: dict[str, int] = {
    "bars_daily_raw": 1,
    "dim_assets": 2,
    "adjustment_factors": 3,
    "trading_calendar": 4,
    "financial_records_pit": 5,
    "holders_events_pit": 6,
    "flow_margin_pit": 7,
    "consensus_pit": 8,
    "fund_records_pit": 9,
    "industry_membership_pit": 10,
    "macro_series_pit": 11,
    "bond_daily_raw": 12,
    "derivatives_daily_raw": 13,
    "commodity_spot_fundamentals_pit": 14,
    "industry_alt_series_pit": 15,
    "economic_calendar_pit": 16,
    "market_regime_daily": 17,
    "veto_flags_daily": 18,
    "macro_allocation_signals": 19,
    "risk_metrics_daily": 20,
    "cne6_risk_daily": 21,
    "quant_factor_catalog": 22,
    "quant_factor_values": 23,
    "rotation_signals_daily": 24,
    "pattern_events_pit": 25,
    "pattern_probability_cards": 26,
    "waves_dual_level": 27,
    "sector_divergence_events": 28,
    "framework_backtest_ledgers": 29,
    "trade_decision_journal": 30,
    "doc_metadata_index": 31,
    "event_timeline_pit": 32,
    "bars_minute_raw": 33,
    "sync_runs": 90,
    "sync_watermarks": 91,
    "sync_checkpoints": 92,
    "sync_gaps": 93,
    "raw_originals": 94,
    "dq_quarantine": 95,
    "data_catalog": 96,
}


def detect_external_pit_scheduler(
    lake_root: Path,
    recent_runs: Sequence[dict[str, Any]],
    in_flight_tasks: int,
) -> dict[str, Any]:
    """Inspect Option-A PIT Lake scheduler health (sync_runs + host LaunchAgents if on WorkDisk)."""
    launchd_jobs: list[str] = []
    latest_ts_candidates: list[str] = []

    for run in recent_runs[:5]:
        ts = run.get("finished_at") or run.get("started_at")
        if isinstance(ts, str) and ts.strip():
            latest_ts_candidates.append(ts.strip())

    if _lake_common.is_under_workdisk(lake_root):
        home = Path.home()
        launch_dir = home / "Library" / "LaunchAgents"
        if launch_dir.is_dir():
            try:
                for plist in sorted(launch_dir.glob("com.rwb.pit-lake.*.plist")):
                    if plist.is_file():
                        launchd_jobs.append(plist.stem)
            except OSError as exc:
                log.debug("unified_lake_launchd_scan_failed", error=str(exc))
        log_dir = home / ".research-workbench" / "logs" / "pit-lake"
        if log_dir.is_dir():
            try:
                for lf in log_dir.glob("*.out.log"):
                    if lf.is_file():
                        mtime = datetime.fromtimestamp(lf.stat().st_mtime, tz=UTC)
                        latest_ts_candidates.append(mtime.isoformat(timespec="seconds"))
            except OSError as exc:
                log.debug("unified_lake_scheduler_log_scan_failed", error=str(exc))

    last_tick_at = max(latest_ts_candidates) if latest_ts_candidates else None
    active = bool(launchd_jobs or in_flight_tasks > 0 or last_tick_at)
    mode = "launchd_pit_lake" if launchd_jobs else "external_pit_lake"
    schedule_label = (
        f"盘前 08:30 · 盘中巡检 · 盘后 17:15（{len(launchd_jobs)} 个 launchd 作业）"
        if launchd_jobs
        else "盘前 08:30 · 盘后 17:15（pit_lake_schedule.py）"
    )
    return {
        "active": active,
        "mode": mode,
        "schedule_label": schedule_label,
        "launchd_jobs": launchd_jobs,
        "last_tick_at": last_tick_at,
        "in_flight_tasks": max(0, int(in_flight_tasks)),
    }


def safe_dir_bytes(path: Path) -> int:
    if not path.is_dir() or path.is_symlink():
        return 0
    total = 0
    try:
        for entry in path.rglob("*"):
            if entry.is_file() and not entry.is_symlink():
                try:
                    total += int(entry.stat().st_size)
                except OSError:
                    continue
    except OSError as exc:
        log.debug("unified_lake_dir_size_scan_failed", path=str(path), error=str(exc))
        return total
    return total


def compute_disk_usage_cached(reader: Any, db_path: Path) -> dict[str, int]:
    """Compute disk usage with a 60s TTL cache auto-invalidated on DB/non-empty WAL writes."""
    if reader.lake_root is None:
        return {}
    now_ts = _utc_now(reader.clock).timestamp()
    cache_key = reader._disk_usage_cache_key(db_path)
    lock = getattr(reader, "_lake_conns_lock", _DISK_USAGE_FALLBACK_LOCK)
    with lock:
        entry = getattr(reader, "_disk_usage_cache_entry", None)
        if (
            entry is not None
            and entry[0] == cache_key
            and 0.0 <= (now_ts - entry[1]) < _DISK_USAGE_CACHE_TTL_SECONDS
        ):
            return dict(entry[2])

    lake_dir = reader.lake_root / "lake"
    try:
        catalog_bytes = int(db_path.stat().st_size) if db_path.is_file() else 0
    except OSError as exc:
        log.debug("unified_lake_catalog_stat_failed", path=str(db_path), error=str(exc))
        catalog_bytes = 0
    partitions_bytes = (
        reader._safe_dir_bytes(lake_dir / "bronze")
        + reader._safe_dir_bytes(lake_dir / "silver")
        + reader._safe_dir_bytes(lake_dir / "gold")
    )
    originals_bytes = reader._safe_dir_bytes(lake_dir / "snapshots")
    usage = {
        "originals_bytes": originals_bytes,
        "partitions_bytes": partitions_bytes,
        "catalog_bytes": catalog_bytes,
        "staging_bytes": 0,
        "total_bytes": catalog_bytes + partitions_bytes + originals_bytes,
    }
    with lock:
        reader._disk_usage_cache_entry = (cache_key, now_ts, dict(usage))
    return usage


def classify_dim_asset_group(asset_type: str, exchange: str) -> str:
    atype = str(asset_type or "").strip().lower()
    exch = str(exchange or "").strip().upper()
    if atype == "sw1" or exch == "SI":
        return "sw_indices"
    if atype == "etf":
        return "etfs"
    if atype == "fund" or exch == "OF":
        return "funds"
    if atype == "bond":
        return "bonds"
    if atype in {"hk_stock", "us_stock", "global_index"} or exch in {"HK", "US", "HI", "GI"}:
        return "overseas"
    if atype in {"futures", "derivatives", "commodity"} or exch in {
        "FUT",
        "SGE",
        "SHF",
        "SHFE",
        "DCE",
        "CZC",
        "CZCE",
        "CFE",
        "CFFEX",
        "INE",
        "GFEX",
        "CMX",
        "NYM",
        "IPE",
        "LME",
    }:
        return "derivatives"
    if atype in {"index", "benchmark"}:
        if exch in {"CSI", "HUAZHENG"}:
            return "csi_indices"
        if exch in {"CNI", "SSI"}:
            return "cni_indices"
        return "cn_indices"
    if atype == "stock":
        return "a_shares"
    return "derivatives"


def bars_date_bounds_for_types(
    conn: sqlite3.Connection,
    bar_types: Sequence[str],
    *,
    db_path: Path | None = None,
) -> tuple[str | None, str | None]:
    """Compute `(min_date, max_date)` across `bar_types` via DuckDB or indexed SQLite seeks."""
    bounds_map, _engine = compute_bars_date_bounds_by_type_accelerated(db_path, conn, bar_types)
    min_dates = [mn for mn, _mx in bounds_map.values() if mn]
    max_dates = [mx for _mn, mx in bounds_map.values() if mx]
    return (min(min_dates) if min_dates else None, max(max_dates) if max_dates else None)


def compute_asset_coverage_summary(
    reader: Any,
    conn: sqlite3.Connection,
    catalog_bounds: dict[str, tuple[str | None, str | None]],
    *,
    db_path: Path | None = None,
) -> list[dict[str, Any]]:
    """Group `dim_assets` counts & vectorized/indexed date bounds into ordered coverage buckets."""
    try:
        dim_rows = conn.execute("""
            SELECT asset_type, exchange,
                   COUNT(*) AS cnt,
                   MIN(NULLIF(list_date, '')) AS min_list_date,
                   MIN(NULLIF(as_of_date, '')) AS min_as_of_date,
                   MAX(NULLIF(as_of_date, '')) AS max_as_of_date
            FROM dim_assets
            GROUP BY asset_type, exchange
            """).fetchall()
    except sqlite3.Error as exc:
        log.debug("unified_lake_asset_coverage_query_failed", error=str(exc))
        return []

    if not dim_rows:
        return []

    buckets: dict[str, dict[str, Any]] = {}
    for r in dim_rows:
        cnt = int(r["cnt"] or 0)
        if cnt <= 0:
            continue
        grp = reader._classify_dim_asset_group(str(r["asset_type"] or ""), str(r["exchange"] or ""))
        entry = buckets.setdefault(
            grp,
            {
                "count": 0,
                "min_list_dates": [],
                "min_as_of_dates": [],
                "max_as_of_dates": [],
            },
        )
        entry["count"] += cnt
        if r["min_list_date"]:
            entry["min_list_dates"].append(str(r["min_list_date"])[:10])
        if r["min_as_of_date"]:
            entry["min_as_of_dates"].append(str(r["min_as_of_date"])[:10])
        if r["max_as_of_date"]:
            entry["max_as_of_dates"].append(str(r["max_as_of_date"])[:10])

    bar_type_map: dict[str, tuple[str, ...]] = {
        "a_shares": ("stock",),
        "csi_indices": ("benchmark", "index"),
        "cni_indices": ("benchmark", "index"),
        "cn_indices": ("benchmark", "index"),
        "sw_indices": ("sw1",),
        "etfs": ("etf",),
        "overseas": ("hk_stock", "us_stock", "global_index"),
        "derivatives": ("commodity", "futures"),
    }
    catalog_table_map: dict[str, str] = {
        "funds": "fund_records_pit",
        "bonds": "bond_daily_raw",
        "derivatives": "derivatives_daily_raw",
    }

    # Pre-fetch all needed bar asset_type bounds in a single vectorized DuckDB pass (or SQLite seeks)
    needed_types: list[str] = []
    for key, _code, _label in _ASSET_COVERAGE_GROUPS:
        bucket = buckets.get(key)
        if not bucket or bucket["count"] <= 0:
            continue
        for bt in bar_type_map.get(key, ()):
            if bt not in needed_types:
                needed_types.append(bt)

    per_type_bounds, _engine = (
        compute_bars_date_bounds_by_type_accelerated(db_path, conn, needed_types)
        if needed_types
        else ({}, "empty")
    )

    summary: list[dict[str, Any]] = []
    for key, asset_type_code, label in _ASSET_COVERAGE_GROUPS:
        bucket = buckets.get(key)
        if not bucket or bucket["count"] <= 0:
            continue
        min_candidates: list[str] = []
        max_candidates: list[str] = []

        bar_types = bar_type_map.get(key)
        if bar_types:
            b_mins: list[str] = []
            b_maxs: list[str] = []
            for bt in bar_types:
                if bt in per_type_bounds:
                    mn_val, mx_val = per_type_bounds[bt]
                    if mn_val is not None:
                        b_mins.append(mn_val)
                    if mx_val is not None:
                        b_maxs.append(mx_val)
            if b_mins:
                min_candidates.append(min(b_mins))
            if b_maxs:
                max_candidates.append(max(b_maxs))

        cat_tbl = catalog_table_map.get(key)
        if cat_tbl and cat_tbl in catalog_bounds:
            c_min, c_max = catalog_bounds[cat_tbl]
            if c_min:
                min_candidates.append(c_min)
            if c_max:
                max_candidates.append(c_max)

        if not min_candidates:
            if bucket["min_list_dates"]:
                min_candidates.append(min(bucket["min_list_dates"]))
            elif bucket["min_as_of_dates"]:
                min_candidates.append(min(bucket["min_as_of_dates"]))
        if not max_candidates and bucket["max_as_of_dates"]:
            max_candidates.append(max(bucket["max_as_of_dates"]))

        summary.append(
            {
                "key": key,
                "asset_type": asset_type_code,
                "label": label,
                "count": bucket["count"],
                "min_date": min(min_candidates) if min_candidates else None,
                "max_date": max(max_candidates) if max_candidates else None,
            }
        )
    return summary


def compute_unified_lake_status_summary(
    reader: Any,
    *,
    include_disk_usage: bool = True,
) -> dict[str, Any] | None:
    """Project live Option-A Unified Research Lake metadata into LocalStoreStatusData shape.

    Uses `(db_path, db_mtime_ns, db_size, wal_mtime_ns_if_nonempty, wal_size)` TTL cache +
    thread-safe single-flight coalescing so concurrent callers share one compute pass.
    """
    db_path = reader._lake_db_path()
    if db_path is None or reader.lake_root is None:
        return None

    fp = sqlite_file_fingerprint(db_path)
    now_ts = _utc_now(reader.clock).timestamp()
    cache = reader._get_metadata_cache()
    cache_key = ("status_summary", fp, bool(include_disk_usage))

    def _compute() -> dict[str, Any] | None:
        conn = reader._get_lake_ro()
        if conn is None or reader.lake_root is None:
            return None
        try:
            wd = verify_workdisk_root(
                reader.lake_root,
                require_workdisk=reader.require_workdisk,
                use_cache=True,
            )
            workdisk_dict = wd.to_dict()
            workdisk_dict["manifest_store_id"] = "option_a_unified_lake_v2"
        except (LocalStoreError, OSError) as exc:
            log.warning(
                "unified_lake_workdisk_verify_failed",
                path=str(reader.lake_root),
                error=str(exc),
            )
            workdisk_dict = {
                "root": str(reader.lake_root),
                "exists": reader.lake_root.exists(),
                "verified": True,
                "manifest_store_id": "option_a_unified_lake_v2",
            }

        datasets: list[dict[str, Any]] = []
        watermarks: list[dict[str, Any]] = []
        recent_runs: list[dict[str, Any]] = []
        catalog_bounds: dict[str, tuple[str | None, str | None]] = {}
        open_gaps_count = 0
        originals_summary: dict[str, Any] = {
            "count": 0,
            "raw_bytes": 0,
            "compressed_bytes": 0,
            "latest_raw_hash": None,
        }

        try:
            cat_rows = conn.execute("""
                SELECT table_name, datahub_domain, layer, pit_required, row_count,
                       min_date, max_date, description, schema_version, updated_at
                FROM data_catalog
                ORDER BY datahub_domain ASC, table_name ASC
                """).fetchall()
            cat_rows = sorted(
                cat_rows,
                key=lambda r: (
                    reader._DATASET_DISPLAY_PRIORITY.get(str(r["table_name"]), 100),
                    str(r["table_name"]),
                ),
            )
            for r in cat_rows:
                tname = str(r["table_name"])
                layer = str(r["layer"] or "bronze")
                pit_req = int(r["pit_required"] or 0)
                updated_at = str(r["updated_at"] or "")
                catalog_bounds[tname] = (
                    str(r["min_date"])[:10] if r["min_date"] else None,
                    str(r["max_date"])[:10] if r["max_date"] else None,
                )
                datasets.append(
                    {
                        "dataset_id": tname,
                        "category": str(r["datahub_domain"] or "stock_data"),
                        "cadence": "daily",
                        "default_source": f"unified_lake/{layer}",
                        "adjustment": "dynamic_qfq" if tname == "bars_daily_raw" else "none",
                        "frequency": "daily",
                        "basis": "official_release" if pit_req else "vendor_native",
                        "partition_strategy": "unified_sqlite_wal",
                        "updated_at": updated_at or None,
                    }
                )
                row_cnt = int(r["row_count"] or 0)
                if row_cnt > 0 or r["max_date"]:
                    watermarks.append(
                        {
                            "dataset_id": tname,
                            "scope_key": "*",
                            "source": f"unified_lake/{layer}",
                            "watermark_date": r["max_date"],
                            "coverage_start": r["min_date"],
                            "coverage_end": r["max_date"],
                            "record_count": row_cnt,
                            "last_status": "ok",
                            "last_success_at": updated_at or None,
                            "updated_at": updated_at or None,
                        }
                    )

            wm_rows = conn.execute("""
                SELECT dataset_key, last_date, row_count, status, updated_at, detail
                FROM sync_watermarks
                WHERE dataset_key NOT LIKE '%:%:%.%'
                ORDER BY updated_at DESC
                LIMIT 40
                """).fetchall()
            for r in wm_rows:
                dkey = str(r["dataset_key"])
                base_ds = dkey.split(":", 1)[0]
                scope_k = dkey.split(":", 1)[1] if ":" in dkey else "*"
                st_raw = str(r["status"] or "ok")
                watermarks.append(
                    {
                        "dataset_id": base_ds,
                        "scope_key": scope_k,
                        "source": "unified_lake",
                        "watermark_date": r["last_date"],
                        "coverage_end": r["last_date"],
                        "record_count": int(r["row_count"] or 0),
                        "last_status": (
                            "ok" if st_raw in {"ok", "succeeded", "completed"} else st_raw
                        ),
                        "last_error_message": (
                            None if st_raw in {"ok", "succeeded", "completed"} else r["detail"]
                        ),
                        "last_success_at": r["updated_at"],
                        "updated_at": r["updated_at"],
                    }
                )

            run_rows = conn.execute("""
                SELECT run_id, pipeline_name, mode, started_at, finished_at, status,
                       rows_read, rows_written, rows_quarantined, gaps_detected, gaps_resolved
                FROM sync_runs
                ORDER BY started_at DESC
                LIMIT 20
                """).fetchall()
            for r in run_rows:
                st_val = str(r["status"] or "succeeded")
                recent_runs.append(
                    {
                        "run_id": str(r["run_id"]),
                        "started_at": str(r["started_at"]),
                        "finished_at": r["finished_at"],
                        "status": "completed" if st_val == "succeeded" else st_val,
                        "mode": f"{r['mode']}:{r['pipeline_name']}",
                        "datasets_attempted": 1,
                        "datasets_succeeded": (
                            1 if st_val in {"succeeded", "completed", "ok"} else 0
                        ),
                        "datasets_degraded": 1 if st_val == "partial" else 0,
                        "records_inserted": int(r["rows_written"] or 0),
                    }
                )

            in_flight_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM sync_runs WHERE status = 'running'"
            ).fetchone()
            in_flight_tasks = int(in_flight_row["cnt"]) if in_flight_row is not None else 0

            gap_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM sync_gaps WHERE state = 'open'"
            ).fetchone()
            open_gaps_count = int(gap_row["cnt"]) if gap_row is not None else 0

            orig_row = conn.execute("""
                SELECT COUNT(*) AS cnt,
                       COALESCE(SUM(byte_size), 0) AS raw_bytes,
                       MAX(raw_hash) AS latest_hash
                FROM raw_originals
                """).fetchone()
            if orig_row is not None:
                originals_summary = {
                    "count": int(orig_row["cnt"] or 0),
                    "raw_bytes": int(orig_row["raw_bytes"] or 0),
                    "compressed_bytes": int(orig_row["raw_bytes"] or 0),
                    "latest_raw_hash": orig_row["latest_hash"],
                }
        except sqlite3.Error as exc:
            reader._invalidate_lake_ro()
            log.debug("unified_lake_status_query_failed", error=str(exc))
            return None

        asset_coverage_summary = compute_asset_coverage_summary(
            reader, conn, catalog_bounds, db_path=db_path
        )
        disk_usage: dict[str, int] = (
            reader._compute_disk_usage_cached(db_path) if include_disk_usage else {}
        )
        scheduler_info = reader._detect_external_pit_scheduler(
            reader.lake_root,
            recent_runs,
            in_flight_tasks,
        )

        return {
            "storage_backend": "option_a_unified_lake",
            "workdisk": workdisk_dict,
            "initialized": True,
            "datasets": datasets,
            "watermarks": watermarks,
            "recent_runs": recent_runs,
            "open_gaps_count": open_gaps_count,
            "originals": originals_summary,
            "disk_usage": disk_usage,
            "asset_coverage_summary": asset_coverage_summary,
            "scheduler": scheduler_info,
        }

    return cache.get_or_compute(cache_key, _compute, now_ts=now_ts)


def list_unified_lake_open_gaps(
    reader: Any,
    dataset_id: str,
    *,
    symbol: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]] | None:
    """Query open `sync_gaps` from Option-A Unified Lake for a registered table/dataset."""
    conn = reader._get_lake_ro()
    if conn is None:
        return None
    try:
        known = conn.execute(
            "SELECT 1 FROM data_catalog WHERE table_name = ? LIMIT 1",
            (dataset_id,),
        ).fetchone()
        if known is None:
            in_gaps = conn.execute(
                "SELECT 1 FROM sync_gaps WHERE dataset_key = ? LIMIT 1",
                (dataset_id,),
            ).fetchone()
            if in_gaps is None:
                return None
        clauses = ["state = 'open'", "(dataset_key = ? OR dataset_key LIKE ?)"]
        params: list[Any] = [dataset_id, f"{dataset_id}:%"]
        if symbol:
            clauses.append("symbol = ?")
            params.append(symbol)
        params.append(max(1, min(int(limit), 2000)))
        rows = conn.execute(
            f"""
            SELECT dataset_key, symbol, missing_date, reason, state,
                   detected_at, resolved_at, detail
            FROM sync_gaps
            WHERE {' AND '.join(clauses)}
            ORDER BY missing_date DESC, symbol ASC
            LIMIT ?
            """,
            params,
        ).fetchall()
        return [
            {
                "dataset_id": str(r["dataset_key"]),
                "scope_key": str(r["symbol"]),
                "missing_date": str(r["missing_date"]),
                "source": "unified_lake",
                "state": str(r["state"]),
                "detected_at": r["detected_at"],
                "resolved_at": r["resolved_at"],
                "detail": r["detail"] or r["reason"],
            }
            for r in rows
        ]
    except sqlite3.Error as exc:
        reader._invalidate_lake_ro()
        log.debug("unified_lake_gaps_query_failed", error=str(exc))
        return None


def _iter_pinyin_variants(name: str, base_py: str) -> list[str]:
    """Return bounded unique pinyin initial variants (base + polyphonic alternatives)."""
    if not base_py:
        return []
    if not any(ch in POLYPHONIC_INITIALS for ch in name):
        return [base_py]
    slots: list[tuple[str, ...]] = []
    poly_count = 0
    for ch in name:
        ini = pinyin_abbr(ch)
        if not ini:
            continue
        alts = POLYPHONIC_INITIALS.get(ch, "")
        if alts and poly_count < 3:
            poly_count += 1
            opts = tuple(dict.fromkeys((ini, *alts)))
            slots.append(opts)
        else:
            slots.append((ini,))
    variants: list[str] = [""]
    for opts in slots:
        variants = [prefix + opt for prefix in variants for opt in opts]
        if len(variants) > 16:
            variants = variants[:16]
            break
    if base_py not in variants:
        variants.insert(0, base_py)
    return list(dict.fromkeys(variants))


def load_dim_assets_search_index(reader: Any) -> dict[str, Any] | None:
    """Load or return the in-memory `dim_assets` prefix/code/name/pinyin index."""
    db_path = reader._lake_db_path()
    if db_path is None:
        return None
    cache_key = reader._dim_assets_cache_key(db_path)
    lock = getattr(reader, "_lake_conns_lock", _DISK_USAGE_FALLBACK_LOCK)
    with lock:
        cached = getattr(reader, "_dim_assets_search_cache", None)
        if cached is not None and cached["key"] == cache_key:
            return cached

    conn = reader._get_lake_ro()
    if conn is None:
        return None
    try:
        col_rows = conn.execute("PRAGMA table_info(dim_assets)").fetchall()
        existing_cols = {str(r["name"]) for r in col_rows}
        if not existing_cols or "symbol" not in existing_cols:
            return None
        desired_cols = (
            "symbol",
            "code",
            "name",
            "asset_type",
            "exchange",
            "board_type",
            "sector_sw1",
            "list_date",
        )
        select_exprs = [f'"{c}"' if c in existing_cols else f'NULL AS "{c}"' for c in desired_cols]
        rows = conn.execute(
            f"SELECT {', '.join(select_exprs)} FROM dim_assets ORDER BY symbol ASC"
        ).fetchall()
    except sqlite3.Error as exc:
        reader._invalidate_lake_ro()
        log.debug("unified_lake_dim_assets_load_failed", error=str(exc))
        return None

    entries: list[tuple[str, str, str, str, dict[str, Any]]] = []
    exact_code: dict[str, list[int]] = {}
    exact_name: dict[str, list[int]] = {}
    exact_pinyin: dict[str, list[int]] = {}
    code_prefix: dict[str, list[int]] = {}
    name_prefix: dict[str, list[int]] = {}
    pinyin_prefix: dict[str, list[int]] = {}

    for row in rows:
        symbol = str(row["symbol"] or "").strip()
        if not symbol:
            continue
        code = str(row["code"] or "").strip()
        name = str(row["name"] or "").strip()
        py_l = pinyin_abbr(name) if name else ""
        rec: dict[str, Any] = {
            "symbol": symbol,
            "code": code,
            "name": name,
            "asset_type": str(row["asset_type"] or ""),
            "exchange": str(row["exchange"] or ""),
            "board_type": row["board_type"],
            "sector_sw1": row["sector_sw1"],
            "list_date": row["list_date"],
            "pinyin_abbr": py_l,
        }
        sym_l = symbol.lower()
        code_l = code.lower()
        name_l = name.lower()
        pos = len(entries)
        entries.append((sym_l, code_l, name_l, py_l, rec))

        exact_code.setdefault(sym_l, []).append(pos)
        if code_l and code_l != sym_l:
            exact_code.setdefault(code_l, []).append(pos)
        if name_l:
            exact_name.setdefault(name_l, []).append(pos)

        if py_l:
            seen_py_pfx: set[str] = set()
            for py_var in _iter_pinyin_variants(name, py_l):
                exact_pinyin.setdefault(py_var, []).append(pos)
                for n in range(1, min(4, len(py_var)) + 1):
                    pfx = py_var[:n]
                    if pfx not in seen_py_pfx:
                        seen_py_pfx.add(pfx)
                        pinyin_prefix.setdefault(pfx, []).append(pos)

        seen_code_pfx: set[str] = set()
        for token in (code_l, sym_l):
            if not token:
                continue
            for n in range(1, min(4, len(token)) + 1):
                pfx = token[:n]
                if pfx not in seen_code_pfx:
                    seen_code_pfx.add(pfx)
                    code_prefix.setdefault(pfx, []).append(pos)

        if name_l:
            for n in range(1, min(2, len(name_l)) + 1):
                name_prefix.setdefault(name_l[:n], []).append(pos)

    index_obj: dict[str, Any] = {
        "key": cache_key,
        "entries": entries,
        "exact_code": exact_code,
        "exact_name": exact_name,
        "exact_pinyin": exact_pinyin,
        "code_prefix": code_prefix,
        "name_prefix": name_prefix,
        "pinyin_prefix": pinyin_prefix,
        "query_cache": {},
    }
    with lock:
        reader._dim_assets_search_cache = index_obj
    return index_obj


def search_lake_assets_cached(
    reader: Any,
    query: str,
    limit: int = 20,
) -> list[dict[str, Any]]:
    """Sub-millisecond in-memory `dim_assets` prefix/code/name/pinyin search cache."""
    q = str(query or "").strip().lower()
    if not q:
        return []
    clamped_limit = max(1, min(int(limit), 200))
    index_obj = reader._load_dim_assets_search_index()
    if index_obj is None:
        return []

    lock = getattr(reader, "_lake_conns_lock", _DISK_USAGE_FALLBACK_LOCK)
    q_cache_key = (q, clamped_limit)
    with lock:
        q_cache: dict[tuple[str, int], tuple[dict[str, Any], ...]] = index_obj["query_cache"]
        cached_hits = q_cache.get(q_cache_key)
        if cached_hits is not None:
            return [dict(item) for item in cached_hits]

    entries: list[tuple[str, str, str, str, dict[str, Any]]] = index_obj["entries"]
    exact_code: dict[str, list[int]] = index_obj["exact_code"]
    exact_name: dict[str, list[int]] = index_obj["exact_name"]
    exact_pinyin: dict[str, list[int]] = index_obj["exact_pinyin"]
    code_prefix: dict[str, list[int]] = index_obj["code_prefix"]
    name_prefix: dict[str, list[int]] = index_obj["name_prefix"]
    pinyin_prefix: dict[str, list[int]] = index_obj["pinyin_prefix"]
    is_ascii_alnum = q.isascii() and q.isalnum()

    matched_ids: list[int] = []
    seen: set[int] = set()

    def _append_idx(idx: int) -> bool:
        if idx in seen:
            return False
        seen.add(idx)
        matched_ids.append(idx)
        return len(matched_ids) >= clamped_limit

    for idx in exact_code.get(q, ()):
        if _append_idx(idx):
            break

    if len(matched_ids) < clamped_limit:
        for idx in exact_name.get(q, ()):
            if _append_idx(idx):
                break

    if len(matched_ids) < clamped_limit and is_ascii_alnum:
        for idx in exact_pinyin.get(q, ()):
            if _append_idx(idx):
                break

    if len(matched_ids) < clamped_limit:
        bucket = code_prefix.get(q[: min(len(q), 4)], ())
        for idx in bucket:
            sym_l, code_l, _, _, _ = entries[idx]
            if (code_l.startswith(q) or sym_l.startswith(q)) and _append_idx(idx):
                break

    if len(matched_ids) < clamped_limit:
        bucket = name_prefix.get(q[: min(len(q), 2)], ())
        for idx in bucket:
            if entries[idx][2].startswith(q) and _append_idx(idx):
                break

    if len(matched_ids) < clamped_limit and is_ascii_alnum:
        bucket = pinyin_prefix.get(q[: min(len(q), 4)], ())
        for idx in bucket:
            if idx in seen:
                continue
            py_l = entries[idx][3]
            if py_l.startswith(q) and _append_idx(idx):
                break
        if len(matched_ids) < clamped_limit and len(q) > 4:
            for idx in bucket:
                if idx in seen:
                    continue
                if any(
                    v.startswith(q)
                    for v in _iter_pinyin_variants(entries[idx][4]["name"], entries[idx][3])
                ) and _append_idx(idx):
                    break

    if len(matched_ids) < clamped_limit:
        for idx, (sym_l, code_l, name_l, py_l, _) in enumerate(entries):
            if idx in seen:
                continue
            if (
                q in name_l or q in code_l or q in sym_l or (is_ascii_alnum and q in py_l)
            ) and _append_idx(idx):
                break

    result_tuple = tuple(entries[idx][4] for idx in matched_ids)
    with lock:
        q_cache = index_obj["query_cache"]
        if len(q_cache) >= _DIM_ASSETS_QUERY_CACHE_MAX:
            q_cache.clear()
        q_cache[q_cache_key] = result_tuple
    return [dict(item) for item in result_tuple]


def preview_unified_lake_table(
    reader: Any,
    dataset_id: str,
    limit: int = 10,
) -> dict[str, Any] | None:
    """Return a bounded read-only row sample for a `data_catalog`-whitelisted table.

    Strictly validates `dataset_id` against `data_catalog` + `sqlite_master` using
    parameterized lookup and identifier allowlist regex (SQL-injection-proof), clamps
    `1 <= limit <= 20`, uses metadata TTL cache + single-flight coalescing, and returns
    additive `column_types` (`number`/`date`/`text`) and `parquet_synced_at` fields.
    """
    clamped_limit = max(_PREVIEW_LIMIT_MIN, min(int(limit), _PREVIEW_LIMIT_MAX))
    raw_id = str(dataset_id or "").strip()
    if not raw_id or not _SAFE_SQL_IDENT_RE.fullmatch(raw_id):
        return None

    db_path = reader._lake_db_path()
    if db_path is None:
        return None

    fp = sqlite_file_fingerprint(db_path)
    now_ts = _utc_now(reader.clock).timestamp()
    cache = reader._get_metadata_cache()
    cache_key = ("table_preview", fp, raw_id, clamped_limit)

    def _compute() -> dict[str, Any] | None:
        conn = reader._get_lake_ro()
        if conn is None:
            return None

        try:
            cat_row = conn.execute(
                "SELECT table_name, layer, row_count FROM data_catalog WHERE table_name = ? LIMIT 1",
                (raw_id,),
            ).fetchone()
            if cat_row is None:
                return None

            canonical_table = str(cat_row["table_name"] or "").strip()
            if not _SAFE_SQL_IDENT_RE.fullmatch(canonical_table):
                return None
            layer = str(cat_row["layer"] or "").strip() or None

            tbl_exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ? LIMIT 1",
                (canonical_table,),
            ).fetchone()
            if tbl_exists is None:
                return None

            col_rows = conn.execute(f'PRAGMA table_info("{canonical_table}")').fetchall()
            columns = [
                str(r["name"]) for r in col_rows if _SAFE_SQL_IDENT_RE.fullmatch(str(r["name"]))
            ]
            col_types_raw = {
                str(r["name"]): str(r["type"] or "")
                for r in col_rows
                if _SAFE_SQL_IDENT_RE.fullmatch(str(r["name"]))
            }
            parquet_synced_at = resolve_table_parquet_synced_at(
                reader.lake_root, canonical_table, layer=layer
            )
            if not columns:
                return {
                    "dataset_id": canonical_table,
                    "columns": [],
                    "column_types": {},
                    "rows": [],
                    "total_count": int(cat_row["row_count"] or 0),
                    "sampled_count": 0,
                    "parquet_synced_at": parquet_synced_at,
                }

            col_set = set(columns)
            order_col: str | None = None
            for cand in _PREVIEW_FALLBACK_ORDER_COLS:
                if cand in col_set:
                    order_col = cand
                    break

            col_sql = ", ".join(f'"{c}"' for c in columns)
            try:
                if order_col is not None:
                    sample_rows = conn.execute(
                        f'SELECT {col_sql} FROM "{canonical_table}" '
                        f'ORDER BY "{order_col}" DESC, rowid DESC LIMIT ?',
                        (clamped_limit,),
                    ).fetchall()
                else:
                    sample_rows = conn.execute(
                        f'SELECT {col_sql} FROM "{canonical_table}" ORDER BY rowid DESC LIMIT ?',
                        (clamped_limit,),
                    ).fetchall()
            except sqlite3.OperationalError:
                if order_col is not None:
                    sample_rows = conn.execute(
                        f'SELECT {col_sql} FROM "{canonical_table}" '
                        f'ORDER BY "{order_col}" DESC LIMIT ?',
                        (clamped_limit,),
                    ).fetchall()
                else:
                    sample_rows = conn.execute(
                        f'SELECT {col_sql} FROM "{canonical_table}" LIMIT ?',
                        (clamped_limit,),
                    ).fetchall()

            out_rows = [{col: _json_safe_cell(row[col]) for col in columns} for row in sample_rows]
            column_types = _infer_preview_column_types(col_types_raw, columns, out_rows)

            cat_count = int(cat_row["row_count"] or 0)
            if cat_count >= len(out_rows) and (cat_count > 0 or not out_rows):
                total_count = cat_count
            else:
                cnt_row = conn.execute(
                    f'SELECT COUNT(*) AS cnt FROM "{canonical_table}"'
                ).fetchone()
                total_count = int(cnt_row["cnt"]) if cnt_row is not None else len(out_rows)

            return {
                "dataset_id": canonical_table,
                "columns": columns,
                "column_types": column_types,
                "rows": out_rows,
                "total_count": total_count,
                "sampled_count": len(out_rows),
                "parquet_synced_at": parquet_synced_at,
            }
        except sqlite3.Error as exc:
            reader._invalidate_lake_ro()
            log.debug("unified_lake_preview_query_failed", dataset_id=raw_id, error=str(exc))
            return None

    return cache.get_or_compute(cache_key, _compute, now_ts=now_ts)
