"""LakeIngestRun context manager unifying write-lock, sync_runs audit, watermarks, and catalog stats."""

from __future__ import annotations

import logging
import sqlite3
import threading
import types
import uuid
from collections.abc import Iterable
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Literal, Self

from research_engine import DB_PATH, LAKE_ROOT

from ._facade import _facade

log = logging.getLogger(__name__)


class LakeIngestRun:
    """Reusable context manager unifying write-lock, `sync_runs` audit, watermarks & catalog stats.

    Modes:
    - `hold_lock=True` (default): holds `lake_write_lock` and keeps `self.conn` open for the
      entire context block; suited for focused single-writer ingest tasks.
    - `hold_lock=False`: acquires `lake_write_lock` briefly on `__enter__` (insert `running`
      audit row), per `write_transaction()`, and on `__exit__` (flush queued watermarks,
      incremental `refresh_data_catalog_stats`, finalize `sync_runs`); suited for pipelines
      that perform parallel upstream network fetches before short SQLite write bursts.
    """

    def __init__(
        self,
        pipeline_name: str,
        *,
        mode: str = "incremental",
        db_path: Path = DB_PATH,
        lake_root: Path = LAKE_ROOT,
        run_id: str | None = None,
        hold_lock: bool = True,
        lock_timeout_seconds: float = 60.0,
        refresh_catalog: bool = True,
        detail: dict[str, Any] | None = None,
    ) -> None:
        self.pipeline_name = str(pipeline_name)
        self.mode = str(mode)
        self.db_path = Path(db_path)
        self.lake_root = Path(lake_root)
        self.run_id = run_id or f"{self.pipeline_name}:{uuid.uuid4().hex[:12]}"
        self.hold_lock = bool(hold_lock)
        self.lock_timeout_seconds = float(lock_timeout_seconds)
        self.refresh_catalog = bool(refresh_catalog)
        self.started_at: str = _facade().utc_now_iso()
        self.finished_at: str | None = None
        self.status: str = "running"
        self.rows_read: int = 0
        self.rows_written: int = 0
        self.rows_quarantined: int = 0
        self.gaps_detected: int = 0
        self.gaps_resolved: int = 0
        self.detail: dict[str, Any] = dict(detail or {})
        self.conn: sqlite3.Connection | None = None

        self._state_lock = threading.Lock()
        self._status_override: str | None = None
        self._table_deltas: dict[str, int] = {}
        self._table_min_dates: dict[str, str | None] = {}
        self._table_max_dates: dict[str, str | None] = {}
        self._pending_watermarks: dict[str, tuple[str | None, int, str, str]] = {}
        self._lock_cm: Any | None = None
        self._conn_cm: Any | None = None

    def add_rows(
        self,
        table: str | None = None,
        *,
        written: int = 0,
        read: int = 0,
        quarantined: int = 0,
        min_date: str | None = None,
        max_date: str | None = None,
    ) -> None:
        """Record row counters and optional per-table incremental catalog deltas."""
        w = int(written)
        r = int(read)
        q = int(quarantined)
        with self._state_lock:
            self.rows_written += w
            self.rows_read += r
            self.rows_quarantined += q
            if table:
                tbl = str(table)
                self._table_deltas[tbl] = self._table_deltas.get(tbl, 0) + w
                if min_date:
                    prev_min = self._table_min_dates.get(tbl)
                    if prev_min is None or str(min_date) < prev_min:
                        self._table_min_dates[tbl] = str(min_date)
                if max_date:
                    prev_max = self._table_max_dates.get(tbl)
                    if prev_max is None or str(max_date) > prev_max:
                        self._table_max_dates[tbl] = str(max_date)

    def record_gaps(self, *, detected: int = 0, resolved: int = 0) -> None:
        with self._state_lock:
            self.gaps_detected += int(detected)
            self.gaps_resolved += int(resolved)

    def set_watermark(
        self,
        dataset_key: str,
        last_date: str | None,
        row_count: int,
        status: str = "ok",
        detail: str = "",
    ) -> None:
        """Queue a watermark update to be persisted atomically on run completion."""
        with self._state_lock:
            self._pending_watermarks[str(dataset_key)] = (
                last_date,
                int(row_count),
                str(status),
                str(detail),
            )

    def set_status(self, status: str) -> None:
        with self._state_lock:
            self._status_override = str(status)

    def set_detail(self, key: str, value: Any) -> None:
        with self._state_lock:
            self.detail[str(key)] = value

    @contextmanager
    def write_transaction(self):
        """Yield a single-writer SQLite connection, acquiring lock only when `hold_lock=False`."""
        if self.conn is not None:
            yield self.conn
            return
        fac = _facade()
        with (
            fac.lake_write_lock(self.lake_root, timeout_seconds=self.lock_timeout_seconds),
            fac.connect_research(db_path=self.db_path, readonly=False) as conn,
        ):
            yield conn

    def upsert_many(
        self,
        table: str,
        columns: list[str],
        rows: Iterable[tuple[Any, ...]],
        *,
        min_date: str | None = None,
        max_date: str | None = None,
    ) -> int:
        """Upsert rows inside the run's write transaction and track incremental counters."""
        row_list = list(rows)
        if not row_list:
            return 0
        with self.write_transaction() as conn:
            written = _facade().upsert_many(conn, table, columns, row_list)
        self.add_rows(
            table=table,
            written=written,
            read=len(row_list),
            min_date=min_date,
            max_date=max_date,
        )
        return written

    def summary(self) -> dict[str, Any]:
        with self._state_lock:
            return {
                "run_id": self.run_id,
                "pipeline_name": self.pipeline_name,
                "mode": self.mode,
                "status": self.status,
                "started_at": self.started_at,
                "finished_at": self.finished_at,
                "rows_read": self.rows_read,
                "rows_written": self.rows_written,
                "rows_quarantined": self.rows_quarantined,
                "gaps_detected": self.gaps_detected,
                "gaps_resolved": self.gaps_resolved,
                "tables_updated": sorted(self._table_deltas.keys()),
            }

    def _flush_on_conn(self, conn: sqlite3.Connection, *, failed: bool) -> None:
        fac = _facade()
        with self._state_lock:
            watermarks = dict(self._pending_watermarks)
            deltas = dict(self._table_deltas)
            min_dates = dict(self._table_min_dates)
            max_dates = dict(self._table_max_dates)
            detail_snapshot = dict(self.detail)
            status_override = self._status_override
            rows_read = self.rows_read
            rows_written = self.rows_written
            rows_quarantined = self.rows_quarantined
            gaps_detected = self.gaps_detected
            gaps_resolved = self.gaps_resolved

        if not failed:
            for ds_key, (last_date, row_count, wm_status, wm_detail) in watermarks.items():
                fac.update_watermark(conn, ds_key, last_date, row_count, wm_status, wm_detail)
            if self.refresh_catalog and deltas:
                fac.refresh_data_catalog_stats(
                    conn,
                    tables=list(deltas.keys()),
                    incremental_counts=deltas,
                    incremental_min_dates=min_dates,
                    incremental_max_dates=max_dates,
                )

        self.finished_at = fac.utc_now_iso()
        if failed:
            self.status = "failed"
        else:
            self.status = status_override or "succeeded"

        fac.record_sync_run(
            conn,
            run_id=self.run_id,
            pipeline_name=self.pipeline_name,
            mode=self.mode,
            status=self.status,
            started_at=self.started_at,
            finished_at=self.finished_at,
            rows_read=rows_read,
            rows_written=rows_written,
            rows_quarantined=rows_quarantined,
            gaps_detected=gaps_detected,
            gaps_resolved=gaps_resolved,
            detail=detail_snapshot,
        )

    def __enter__(self) -> Self:
        fac = _facade()
        self.started_at = fac.utc_now_iso()
        self.status = "running"
        log.info(
            "lake_ingest_run_start run_id=%s pipeline=%s mode=%s hold_lock=%s",
            self.run_id,
            self.pipeline_name,
            self.mode,
            self.hold_lock,
        )
        if self.hold_lock:
            self._lock_cm = fac.lake_write_lock(
                self.lake_root, timeout_seconds=self.lock_timeout_seconds
            )
            self._lock_cm.__enter__()
            try:
                self._conn_cm = fac.connect_research(db_path=self.db_path, readonly=False)
                self.conn = self._conn_cm.__enter__()
                fac.record_sync_run(
                    self.conn,
                    run_id=self.run_id,
                    pipeline_name=self.pipeline_name,
                    mode=self.mode,
                    status="running",
                    started_at=self.started_at,
                    detail=self.detail,
                )
                self.conn.commit()
            except BaseException:
                if self._conn_cm is not None:
                    self._conn_cm.__exit__(None, None, None)
                    self._conn_cm = None
                    self.conn = None
                self._lock_cm.__exit__(None, None, None)
                self._lock_cm = None
                raise
        else:
            with self.write_transaction() as conn:
                fac.record_sync_run(
                    conn,
                    run_id=self.run_id,
                    pipeline_name=self.pipeline_name,
                    mode=self.mode,
                    status="running",
                    started_at=self.started_at,
                    detail=self.detail,
                )
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: types.TracebackType | None,
    ) -> Literal[False]:
        failed = exc_type is not None
        if exc_type is not None:
            self.set_detail("error_type", exc_type.__name__)
            self.set_detail("error", str(exc_val))

        if self.hold_lock:
            try:
                if self.conn is not None:
                    if failed:
                        try:
                            self.conn.rollback()
                        except sqlite3.Error as rb_exc:
                            log.warning(
                                "lake_ingest_run_rollback_failed run_id=%s error=%s",
                                self.run_id,
                                rb_exc,
                            )
                    self._flush_on_conn(self.conn, failed=failed)
                    self.conn.commit()
            except (sqlite3.Error, OSError, ValueError) as flush_exc:
                log.error(
                    "lake_ingest_run_finalize_failed run_id=%s pipeline=%s error=%s",
                    self.run_id,
                    self.pipeline_name,
                    flush_exc,
                )
                if not failed:
                    raise
            finally:
                if self._conn_cm is not None:
                    self._conn_cm.__exit__(None, None, None)
                    self._conn_cm = None
                    self.conn = None
                if self._lock_cm is not None:
                    self._lock_cm.__exit__(None, None, None)
                    self._lock_cm = None
        else:
            try:
                with self.write_transaction() as conn:
                    self._flush_on_conn(conn, failed=failed)
            except (sqlite3.Error, OSError, ValueError, TimeoutError) as flush_exc:
                log.error(
                    "lake_ingest_run_finalize_failed run_id=%s pipeline=%s error=%s",
                    self.run_id,
                    self.pipeline_name,
                    flush_exc,
                )
                if not failed:
                    raise

        log.info(
            "lake_ingest_run_finish run_id=%s pipeline=%s status=%s rows_written=%d tables=%d",
            self.run_id,
            self.pipeline_name,
            self.status,
            self.rows_written,
            len(self._table_deltas),
        )
        return False
