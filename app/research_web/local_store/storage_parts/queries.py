"""Read-only partition queries, PIT/BEA filtering, gap detection, and status summary mixin."""

from __future__ import annotations

import json
import sqlite3
import zlib
from collections.abc import Sequence
from datetime import date, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from ..models import (
    BEA_ARCHIVE_END_EXCLUSIVE_UTC,
    BEA_ARCHIVE_SERIES,
    BEA_ARCHIVE_START_UTC,
    VALID_TABLE_NAMES,
    GapReport,
    LocalReadResult,
    LocalStoreError,
    WorkDiskStatus,
    normalize_date_str,
    parse_utc_datetime,
)
from .schema import _TABLE_DATE_COL, _TABLE_SCOPE_COL

if TYPE_CHECKING:
    from contextlib import AbstractContextManager

    from ..workdisk import WorkDiskLock


class LocalStoreQueryMixin:
    """Read-only query, PIT filtering, gap detection, and status methods for `LocalDataStore`."""

    if TYPE_CHECKING:
        root: Path

        @property
        def manifest_path(self) -> Path: ...
        @property
        def catalog_path(self) -> Path: ...
        @property
        def staging_dir(self) -> Path: ...
        @property
        def originals_dir(self) -> Path: ...
        @property
        def partitions_dir(self) -> Path: ...

        def verify_root(self, *, use_cache: bool = False) -> WorkDiskStatus: ...
        def initialize(self) -> WorkDiskStatus: ...
        def _assert_no_symlinks_under_root(self, target: Path) -> None: ...
        def _read_manifest_store_id(self) -> str | None: ...
        def _open_ro(self, path: Path) -> AbstractContextManager[sqlite3.Connection]: ...
        def _open_rw(self, path: Path) -> sqlite3.Connection: ...
        def _now_iso(self) -> str: ...
        def _compute_dir_size(self, directory: Path) -> int: ...
        def _workdisk_lock(self) -> WorkDiskLock: ...

    def _count_partition_rows(
        self,
        dataset_id: str,
        table_name: str,
        *,
        scope_key: str,
        source: str,
    ) -> int:
        """Query exact persisted row count from partition SQLite files for (dataset_id, scope_key, source)."""
        candidates = self._candidate_partition_files(
            table_name=table_name,
            start_date_str=None,
            end_date_str=None,
        )
        scope_col = _TABLE_SCOPE_COL[table_name]
        total = 0
        for tbl, db_path in candidates:
            self._assert_no_symlinks_under_root(db_path)
            clauses = ["dataset_id = ?", "source = ?"]
            params: list[Any] = [dataset_id, source]
            if scope_key != "*":
                clauses.append(f"{scope_col} = ?")
                params.append(scope_key)
            with self._open_ro(db_path) as conn:
                tbl_exists = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                    (tbl,),
                ).fetchone()
                if tbl_exists is None:
                    continue
                row = conn.execute(
                    f"SELECT COUNT(*) AS cnt FROM {tbl} WHERE {' AND '.join(clauses)}",
                    tuple(params),
                ).fetchone()
                if row is not None:
                    total += int(row["cnt"])
        return total

    def get_watermark(self, dataset_id: str, scope_key: str, source: str) -> dict[str, Any] | None:
        self._assert_no_symlinks_under_root(self.catalog_path)
        if not self.catalog_path.exists():
            return None
        with self._open_ro(self.catalog_path) as conn:
            row = conn.execute(
                """
                SELECT * FROM sync_watermarks
                WHERE dataset_id = ? AND scope_key = ? AND source = ?
                """,
                (dataset_id, scope_key, source),
            ).fetchone()
            return dict(row) if row is not None else None

    def get_checkpoint(self, checkpoint_key: str) -> dict[str, Any] | None:
        self._assert_no_symlinks_under_root(self.catalog_path)
        if not self.catalog_path.exists():
            return None
        with self._open_ro(self.catalog_path) as conn:
            row = conn.execute(
                "SELECT * FROM sync_checkpoints WHERE checkpoint_key = ?",
                (checkpoint_key,),
            ).fetchone()
            if row is None:
                return None
            payload = dict(row)
            payload["cursor"] = json.loads(payload["cursor_json"])
            return payload

    def _resolve_table_name(self, dataset_id: str, table_name: str | None) -> str | None:
        if table_name is not None:
            if table_name not in VALID_TABLE_NAMES:
                raise LocalStoreError("invalid_record", f"unsupported_table:{table_name}")
            return table_name
        self._assert_no_symlinks_under_root(self.catalog_path)
        if self.catalog_path.exists():
            with self._open_ro(self.catalog_path) as conn:
                row = conn.execute(
                    "SELECT partition_strategy, category FROM datasets WHERE dataset_id = ?",
                    (dataset_id,),
                ).fetchone()
                if row is not None:
                    strategy = str(row["partition_strategy"])
                    for candidate in VALID_TABLE_NAMES:
                        if candidate in strategy:
                            return candidate
        return None

    def _candidate_partition_files(
        self,
        *,
        table_name: str | None,
        start_date_str: str | None,
        end_date_str: str | None,
    ) -> list[tuple[str, Path]]:
        if not self.partitions_dir.exists():
            self._assert_no_symlinks_under_root(self.partitions_dir)
            return []
        self._assert_no_symlinks_under_root(self.partitions_dir)
        start_year = int(start_date_str[:4]) if start_date_str else None
        end_year = int(end_date_str[:4]) if end_date_str else None
        start_ym = int(start_date_str[:7].replace("-", "")) if start_date_str else None
        end_ym = int(end_date_str[:7].replace("-", "")) if end_date_str else None

        candidates: list[tuple[str, Path]] = []

        def _year_ok(stem_year: int) -> bool:
            if start_year is not None and stem_year < start_year:
                return False
            return not (end_year is not None and stem_year > end_year)

        def _ym_ok(ym_int: int) -> bool:
            if start_ym is not None and ym_int < start_ym:
                return False
            return not (end_ym is not None and ym_int > end_ym)

        if table_name in (None, "bars_daily"):
            daily_dir = self.partitions_dir / "market_bars" / "daily"
            self._assert_no_symlinks_under_root(daily_dir)
            if daily_dir.is_dir():
                for p in sorted(daily_dir.glob("*.sqlite3")):
                    self._assert_no_symlinks_under_root(p)
                    if p.name.startswith("adjustment_factors_"):
                        continue
                    try:
                        yr = int(p.stem.rsplit("_", 1)[-1])
                    except ValueError:
                        yr = None
                    if yr is None or _year_ok(yr):
                        candidates.append(("bars_daily", p))

        if table_name in (None, "adjustment_factors"):
            daily_dir = self.partitions_dir / "market_bars" / "daily"
            self._assert_no_symlinks_under_root(daily_dir)
            if daily_dir.is_dir():
                for p in sorted(daily_dir.glob("adjustment_factors_*.sqlite3")):
                    self._assert_no_symlinks_under_root(p)
                    try:
                        yr = int(p.stem.rsplit("_", 1)[-1])
                    except ValueError:
                        yr = None
                    if yr is None or _year_ok(yr):
                        candidates.append(("adjustment_factors", p))

        if table_name in (None, "bars_minute"):
            minute_dir = self.partitions_dir / "market_bars" / "minute"
            self._assert_no_symlinks_under_root(minute_dir)
            if minute_dir.is_dir():
                for cycle_dir in sorted(minute_dir.iterdir()):
                    self._assert_no_symlinks_under_root(cycle_dir)
                    if not cycle_dir.is_dir():
                        continue
                    for p in sorted(cycle_dir.glob("*.sqlite3")):
                        self._assert_no_symlinks_under_root(p)
                        parts = p.stem.split("_")
                        ym_int: int | None = None
                        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
                            ym_int = int(f"{parts[0]}{parts[1]}")
                        if ym_int is None or _ym_ok(ym_int):
                            candidates.append(("bars_minute", p))

        if table_name in (None, "market_snapshots", "trading_calendar"):
            mb_dir = self.partitions_dir / "market_bars"
            self._assert_no_symlinks_under_root(mb_dir)
            if mb_dir.is_dir():
                for p in sorted(mb_dir.glob("snapshots_*.sqlite3")):
                    self._assert_no_symlinks_under_root(p)
                    try:
                        yr = int(p.stem.rsplit("_", 1)[-1])
                    except ValueError:
                        yr = None
                    if yr is None or _year_ok(yr):
                        if table_name in (None, "market_snapshots"):
                            candidates.append(("market_snapshots", p))
                        if table_name in (None, "trading_calendar"):
                            candidates.append(("trading_calendar", p))

        if table_name in (None, "financial_records", "fund_records"):
            fin_dir = self.partitions_dir / "financials"
            self._assert_no_symlinks_under_root(fin_dir)
            if fin_dir.is_dir():
                for p in sorted(fin_dir.glob("financials_*.sqlite3")):
                    self._assert_no_symlinks_under_root(p)
                    try:
                        yr = int(p.stem.rsplit("_", 1)[-1])
                    except ValueError:
                        yr = None
                    if yr is None or _year_ok(yr):
                        if table_name in (None, "financial_records"):
                            candidates.append(("financial_records", p))
                        if table_name in (None, "fund_records"):
                            candidates.append(("fund_records", p))

        if table_name in (None, "macro_series"):
            macro_db = self.partitions_dir / "macro_edb" / "macro_edb.sqlite3"
            self._assert_no_symlinks_under_root(macro_db)
            if macro_db.is_file():
                candidates.append(("macro_series", macro_db))

        if table_name in (None, "text_items"):
            text_dir = self.partitions_dir / "text_kb"
            self._assert_no_symlinks_under_root(text_dir)
            if text_dir.is_dir():
                for p in sorted(text_dir.glob("text_kb_*.sqlite3")):
                    self._assert_no_symlinks_under_root(p)
                    try:
                        yr = int(p.stem.rsplit("_", 1)[-1])
                    except ValueError:
                        yr = None
                    if yr is None or _year_ok(yr):
                        candidates.append(("text_items", p))

        return candidates

    def _row_to_dict(self, table_name: str, row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        if table_name == "text_items" and item.get("body_zlib") is not None:
            raw_bytes = zlib.decompress(bytes(item["body_zlib"]))
            item["body_text"] = raw_bytes.decode("utf-8", errors="replace")
            del item["body_zlib"]
        return item

    def query_records(
        self,
        dataset_id: str,
        *,
        symbol: str | None = None,
        start_date: date | str | None = None,
        end_date: date | str | None = None,
        as_of: datetime | str | None = None,
        source: str | None = None,
        limit: int = 5000,
        table_name: str | None = None,
    ) -> LocalReadResult:
        """Read records using read-only SQLite connections with PIT & BEA cutoff rules."""
        self.verify_root(use_cache=True)
        if limit <= 0:
            raise LocalStoreError("invalid_record", "limit_must_be_positive")

        start_str = normalize_date_str(start_date, field_name="start_date") if start_date else None
        end_str = normalize_date_str(end_date, field_name="end_date") if end_date else None
        as_of_dt = parse_utc_datetime(as_of)

        resolved_table = self._resolve_table_name(dataset_id, table_name)
        candidates = self._candidate_partition_files(
            table_name=resolved_table,
            start_date_str=start_str,
            end_date_str=end_str,
        )
        if not candidates:
            return LocalReadResult(
                dataset_id=dataset_id,
                records=(),
                total_count=0,
                unknown_available_at_count=0,
                pit_complete=True,
                partitions_read=(),
            )

        collected: list[dict[str, Any]] = []
        partitions_read: list[str] = []
        detected_table = resolved_table

        for tbl, db_path in candidates:
            if db_path.is_symlink():
                raise LocalStoreError("aborted_workdisk", f"partition_is_symlink:{db_path}")
            date_col = _TABLE_DATE_COL[tbl]
            scope_col = _TABLE_SCOPE_COL[tbl]

            clauses = ["dataset_id = ?"]
            params: list[Any] = [dataset_id]
            if symbol is not None:
                clauses.append(f"{scope_col} = ?")
                params.append(symbol)
            if start_str is not None:
                clauses.append(f"{date_col} >= ?")
                params.append(start_str)
            if end_str is not None:
                clauses.append(f"{date_col} <= ?")
                params.append(end_str)
            if source is not None:
                clauses.append("source = ?")
                params.append(source)

            where_sql = " AND ".join(clauses)
            order_sql = f"{date_col} ASC"
            if tbl == "bars_minute":
                order_sql = "bar_ts ASC"
            elif tbl == "macro_series":
                order_sql = "business_date ASC, series_key ASC, release_version ASC"

            with self._open_ro(db_path) as conn:
                tbl_exists = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                    (tbl,),
                ).fetchone()
                if tbl_exists is None:
                    continue
                partitions_read.append(str(db_path))
                query_limit = limit if tbl != "macro_series" else max(limit * 4, 10000)
                rows = conn.execute(
                    f"SELECT * FROM {tbl} WHERE {where_sql} ORDER BY {order_sql} LIMIT ?",
                    (*params, query_limit),
                ).fetchall()
                for row in rows:
                    detected_table = tbl
                    collected.append(self._row_to_dict(tbl, row))

        if as_of_dt is not None:
            collected = self._filter_as_of(
                collected,
                table_name=detected_table,
                as_of_dt=as_of_dt,
            )

        if len(collected) > limit:
            collected = collected[:limit]

        unknown_count = sum(1 for item in collected if item.get("available_at") is None)
        return LocalReadResult(
            dataset_id=dataset_id,
            records=tuple(collected),
            total_count=len(collected),
            unknown_available_at_count=unknown_count,
            pit_complete=(unknown_count == 0),
            partitions_read=tuple(dict.fromkeys(partitions_read)),
        )

    def _filter_as_of(
        self,
        rows: list[dict[str, Any]],
        *,
        table_name: str | None,
        as_of_dt: datetime,
    ) -> list[dict[str, Any]]:
        filtered: list[dict[str, Any]] = []
        for row in rows:
            avail_raw = row.get("available_at")
            if avail_raw is None:
                continue
            avail_dt = parse_utc_datetime(str(avail_raw))
            if avail_dt is None or avail_dt > as_of_dt:
                continue
            if (
                row.get("source") == "bea_archive" or row.get("series_key") == BEA_ARCHIVE_SERIES
            ) and not (BEA_ARCHIVE_START_UTC <= as_of_dt < BEA_ARCHIVE_END_EXCLUSIVE_UTC):
                continue
            filtered.append(row)

        if table_name != "macro_series":
            return filtered

        grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for row in filtered:
            key = (str(row["series_key"]), str(row["reference_period"]))
            grouped.setdefault(key, []).append(row)

        selected: list[dict[str, Any]] = []
        for (series_key, reference_period), candidates in grouped.items():

            def _sort_key(item: dict[str, Any]) -> tuple[datetime, datetime]:
                av = parse_utc_datetime(str(item["available_at"]))
                ing = parse_utc_datetime(str(item["ingested_at"]))
                assert av is not None and ing is not None
                return (av, ing)

            candidates.sort(key=_sort_key, reverse=True)
            top_ts = _sort_key(candidates[0])
            tied = [c for c in candidates if _sort_key(c) == top_ts]
            if len(tied) > 1:
                distinct_vals = {
                    (
                        c.get("value_num"),
                        c.get("value_text"),
                        c.get("payload_json"),
                    )
                    for c in tied
                }
                if len(distinct_vals) > 1:
                    raise LocalStoreError(
                        "ambiguous_revision_order",
                        f"conflicting revisions at same instant for {series_key}/{reference_period}",
                        details={
                            "series_key": series_key,
                            "reference_period": reference_period,
                            "available_at": tied[0].get("available_at"),
                            "ingested_at": tied[0].get("ingested_at"),
                        },
                    )
                tied.sort(key=lambda c: str(c.get("release_version", "")), reverse=True)
            selected.append(tied[0])

        selected.sort(key=lambda r: (str(r["business_date"]), str(r["series_key"])))
        return selected

    def detect_gaps(
        self,
        dataset_id: str,
        scope_key: str,
        expected_dates: Sequence[date | str],
        *,
        source: str | None = None,
        record_to_catalog: bool = True,
        table_name: str | None = None,
    ) -> GapReport:
        """Detect missing expected dates from partition DB truth and optionally record in sync_gaps."""
        self.verify_root(use_cache=not record_to_catalog)
        if not expected_dates:
            raise LocalStoreError("invalid_record", "expected_dates_must_be_non_empty")

        normalized_expected = sorted(
            {normalize_date_str(d, field_name="expected_date") for d in expected_dates}
        )
        start_str = normalized_expected[0]
        end_str = normalized_expected[-1]

        resolved_table = self._resolve_table_name(dataset_id, table_name)
        candidates = self._candidate_partition_files(
            table_name=resolved_table,
            start_date_str=start_str,
            end_date_str=end_str,
        )

        present_dates: set[str] = set()
        for tbl, db_path in candidates:
            date_col = _TABLE_DATE_COL[tbl]
            scope_col = _TABLE_SCOPE_COL[tbl]
            clauses = ["dataset_id = ?", f"{date_col} >= ?", f"{date_col} <= ?"]
            params: list[Any] = [dataset_id, start_str, end_str]
            if scope_key != "*":
                clauses.append(f"{scope_col} = ?")
                params.append(scope_key)
            if source is not None:
                clauses.append("source = ?")
                params.append(source)

            with self._open_ro(db_path) as conn:
                tbl_exists = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
                    (tbl,),
                ).fetchone()
                if tbl_exists is None:
                    continue
                rows = conn.execute(
                    f"SELECT DISTINCT {date_col} AS d FROM {tbl} WHERE {' AND '.join(clauses)}",
                    tuple(params),
                ).fetchall()
                for row in rows:
                    present_dates.add(str(row["d"]))

        present_in_expected = [d for d in normalized_expected if d in present_dates]
        missing = [d for d in normalized_expected if d not in present_dates]

        if record_to_catalog:
            self.verify_root(use_cache=False)
            if not self.manifest_path.exists() or not self.catalog_path.exists():
                self.initialize()
            now_iso = self._now_iso()
            gap_source = source or "*"
            with self._workdisk_lock():
                self.verify_root(use_cache=False)
                self._assert_no_symlinks_under_root(self.catalog_path)
                cconn = self._open_rw(self.catalog_path)
                try:
                    cconn.execute("BEGIN IMMEDIATE")
                    for missing_day in missing:
                        cconn.execute(
                            """
                            INSERT INTO sync_gaps (
                                dataset_id, scope_key, missing_date, source, state, detected_at, resolved_at, detail
                            ) VALUES (?, ?, ?, ?, 'open', ?, NULL, ?)
                            ON CONFLICT (dataset_id, scope_key, missing_date, source) DO UPDATE SET
                                state = 'open',
                                detected_at = excluded.detected_at,
                                resolved_at = NULL,
                                detail = excluded.detail
                            """,
                            (
                                dataset_id,
                                scope_key,
                                missing_day,
                                gap_source,
                                now_iso,
                                "missing in partition store",
                            ),
                        )
                    if present_in_expected:
                        placeholders = ", ".join("?" for _ in present_in_expected)
                        cconn.execute(
                            f"""
                            UPDATE sync_gaps
                            SET state = 'backfilled',
                                resolved_at = ?
                            WHERE dataset_id = ?
                              AND scope_key = ?
                              AND source = ?
                              AND state = 'open'
                              AND missing_date IN ({placeholders})
                            """,
                            (now_iso, dataset_id, scope_key, gap_source, *present_in_expected),
                        )
                    cconn.execute("COMMIT")
                except Exception:
                    cconn.execute("ROLLBACK")
                    raise
                finally:
                    cconn.close()

        return GapReport(
            dataset_id=dataset_id,
            scope_key=scope_key,
            source=source,
            expected_count=len(normalized_expected),
            present_count=len(present_in_expected),
            missing_dates=tuple(missing),
            present_dates=tuple(present_in_expected),
        )

    def list_open_gaps(
        self,
        dataset_id: str,
        *,
        scope_key: str | None = None,
        source: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        self._assert_no_symlinks_under_root(self.catalog_path)
        if not self.catalog_path.exists():
            return []
        clauses = ["dataset_id = ?", "state = 'open'"]
        params: list[Any] = [dataset_id]
        if scope_key is not None:
            clauses.append("scope_key = ?")
            params.append(scope_key)
        if source is not None:
            clauses.append("source = ?")
            params.append(source)
        with self._open_ro(self.catalog_path) as conn:
            rows = conn.execute(
                f"""
                SELECT dataset_id, scope_key, missing_date, source, state, detected_at, detail
                FROM sync_gaps
                WHERE {' AND '.join(clauses)}
                ORDER BY missing_date ASC, scope_key ASC
                LIMIT ?
                """,
                (*params, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def status_summary(self, *, include_disk_usage: bool = True) -> dict[str, Any]:
        """Return sanitized WorkDisk status, dataset coverage, watermarks, runs, and byte usage."""
        workdisk_dict: dict[str, Any]
        try:
            wd_status = self.verify_root(use_cache=True)
            manifest_store_id = self._read_manifest_store_id()
            self._assert_no_symlinks_under_root(self.catalog_path)
            workdisk_dict = wd_status.to_dict()
            workdisk_dict["manifest_store_id"] = manifest_store_id
        except LocalStoreError as exc:
            workdisk_dict = {
                "root": str(self.root),
                "exists": self.root.exists(),
                "verified": False,
                "error_code": exc.code,
                "error_message": exc.message,
            }
            return {
                "workdisk": workdisk_dict,
                "initialized": False,
                "datasets": [],
                "watermarks": [],
                "recent_runs": [],
                "open_gaps_count": 0,
                "originals": {"count": 0, "raw_bytes": 0, "compressed_bytes": 0},
                "disk_usage": {},
            }

        initialized = self.manifest_path.exists() and self.catalog_path.exists()
        datasets: list[dict[str, Any]] = []
        watermarks: list[dict[str, Any]] = []
        recent_runs: list[dict[str, Any]] = []
        open_gaps_count = 0
        originals_summary = {"count": 0, "raw_bytes": 0, "compressed_bytes": 0}

        self._assert_no_symlinks_under_root(self.catalog_path)
        if self.catalog_path.exists():
            with self._open_ro(self.catalog_path) as conn:
                datasets = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM datasets ORDER BY category ASC, dataset_id ASC"
                    ).fetchall()
                ]
                watermarks = [dict(r) for r in conn.execute("""
                        SELECT * FROM sync_watermarks
                        ORDER BY dataset_id ASC, scope_key ASC, source ASC
                        """).fetchall()]
                recent_runs = [
                    dict(r)
                    for r in conn.execute(
                        "SELECT * FROM sync_runs ORDER BY started_at DESC LIMIT 20"
                    ).fetchall()
                ]
                gap_row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM sync_gaps WHERE state = 'open'"
                ).fetchone()
                open_gaps_count = int(gap_row["cnt"]) if gap_row is not None else 0
                orig_row = conn.execute("""
                    SELECT COUNT(*) AS cnt,
                           COALESCE(SUM(raw_bytes), 0) AS raw_bytes,
                           COALESCE(SUM(compressed_bytes), 0) AS compressed_bytes
                    FROM raw_originals
                    """).fetchone()
                if orig_row is not None:
                    originals_summary = {
                        "count": int(orig_row["cnt"]),
                        "raw_bytes": int(orig_row["raw_bytes"]),
                        "compressed_bytes": int(orig_row["compressed_bytes"]),
                    }

        disk_usage: dict[str, int] = {}
        if include_disk_usage and self.root.exists() and not self.root.is_symlink():
            originals_bytes = self._compute_dir_size(self.originals_dir)
            partitions_bytes = self._compute_dir_size(self.partitions_dir)
            staging_bytes = self._compute_dir_size(self.staging_dir)
            catalog_bytes = self.catalog_path.stat().st_size if self.catalog_path.is_file() else 0
            disk_usage = {
                "originals_bytes": originals_bytes,
                "partitions_bytes": partitions_bytes,
                "catalog_bytes": catalog_bytes,
                "staging_bytes": staging_bytes,
                "total_bytes": originals_bytes + partitions_bytes + catalog_bytes + staging_bytes,
            }

        return {
            "workdisk": workdisk_dict,
            "initialized": initialized,
            "datasets": datasets,
            "watermarks": watermarks,
            "recent_runs": recent_runs,
            "open_gaps_count": open_gaps_count,
            "originals": originals_summary,
            "disk_usage": disk_usage,
        }
