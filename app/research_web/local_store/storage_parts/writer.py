"""Write, commit, catalog lifecycle, and originals persistence mixin for LocalDataStore."""

from __future__ import annotations

import sqlite3
import uuid
import zlib
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from core.observability import get_logger

from ..models import (
    VALID_DATASET_STATUSES,
    VALID_RUN_STATUSES,
    VALID_TABLE_NAMES,
    DatasetSyncSpec,
    LocalRecord,
    LocalStoreError,
    SyncBatchResult,
    WorkDiskStatus,
    canonical_json,
    sha256_hex,
)
from .schema import (
    _PARTITION_DDL,
    _TABLE_ALL_COLS,
    _TABLE_PK_COLS,
    _TABLE_SCOPE_COL,
)

if TYPE_CHECKING:
    from contextlib import AbstractContextManager

    from ..workdisk import WorkDiskLock

log = get_logger(__name__)


class LocalStoreWriteMixin:
    """Crash-safe write/commit/catalog methods mixed into `LocalDataStore`."""

    if TYPE_CHECKING:
        root: Path

        @property
        def manifest_path(self) -> Path: ...
        @property
        def catalog_path(self) -> Path: ...
        @property
        def staging_dir(self) -> Path: ...

        def verify_root(self, *, use_cache: bool = False) -> WorkDiskStatus: ...
        def initialize(self) -> WorkDiskStatus: ...
        def _assert_no_symlinks_under_root(self, target: Path) -> None: ...
        def _cleanup_staging(self) -> None: ...
        def _ensure_initialized_locked(self) -> None: ...
        def partition_path_for(self, record: LocalRecord) -> Path: ...
        def _original_rel_path(self, raw_hash: str) -> Path: ...
        def _open_ro(self, path: Path) -> AbstractContextManager[sqlite3.Connection]: ...
        def _open_rw(self, path: Path) -> sqlite3.Connection: ...
        def _write_bytes(self, target: Path, data: bytes, temp_path: Path) -> None: ...
        def _now_iso(self) -> str: ...
        def _workdisk_lock(self) -> WorkDiskLock: ...
        def _count_partition_rows(
            self,
            dataset_id: str,
            table_name: str,
            *,
            scope_key: str,
            source: str,
        ) -> int: ...

    def _store_or_verify_originals_locked(
        self,
        records: Sequence[LocalRecord],
        raw_payloads: dict[str, bytes],
        source: str,
        now_iso: str,
    ) -> list[tuple[str, str, str, int, int, str, str]]:
        """Persist content-addressed zlib originals atomically and return raw_originals rows."""
        needed_hashes = list(dict.fromkeys(rec.raw_hash for rec in records))
        for raw_hash, raw_bytes in raw_payloads.items():
            norm_hash = raw_hash.strip().lower()
            if not isinstance(raw_bytes, (bytes, bytearray)):
                raise LocalStoreError("invalid_record", "raw_payload_must_be_bytes")
            actual_hash = sha256_hex(bytes(raw_bytes))
            if actual_hash != norm_hash:
                raise LocalStoreError(
                    "invalid_record",
                    "raw_payload_hash_mismatch",
                    details={"expected": norm_hash, "actual": actual_hash},
                )

        normalized_payloads = {k.strip().lower(): bytes(v) for k, v in raw_payloads.items()}
        catalog_rows: list[tuple[str, str, str, int, int, str, str]] = []

        for raw_hash in needed_hashes:
            rel_path = self._original_rel_path(raw_hash)
            abs_path = self.root / rel_path
            self._assert_no_symlinks_under_root(abs_path)

            if abs_path.exists():
                compressed = abs_path.read_bytes()
                try:
                    decompressed = zlib.decompress(compressed)
                except zlib.error as exc:
                    raise LocalStoreError(
                        "original_corrupted",
                        f"corrupted_zlib_original:{raw_hash}",
                    ) from exc
                if sha256_hex(decompressed) != raw_hash:
                    raise LocalStoreError(
                        "original_corrupted",
                        f"original_sha256_mismatch:{raw_hash}",
                    )
                raw_len = len(decompressed)
                comp_len = len(compressed)
            else:
                if raw_hash not in normalized_payloads:
                    raise LocalStoreError(
                        "original_missing",
                        f"missing_raw_original:{raw_hash}",
                    )
                raw_bytes = normalized_payloads[raw_hash]
                compressed = zlib.compress(raw_bytes, level=6)
                self._assert_no_symlinks_under_root(abs_path.parent)
                abs_path.parent.mkdir(parents=True, exist_ok=True)
                self._assert_no_symlinks_under_root(abs_path)
                tmp_path = self.staging_dir / f"{raw_hash}-{uuid.uuid4().hex}.zlib.tmp"
                self._assert_no_symlinks_under_root(tmp_path)
                self._write_bytes(abs_path, compressed, tmp_path)
                raw_len = len(raw_bytes)
                comp_len = len(compressed)

            catalog_rows.append(
                (
                    raw_hash,
                    source,
                    "zlib",
                    raw_len,
                    comp_len,
                    rel_path.as_posix(),
                    now_iso,
                )
            )
        return catalog_rows

    def _record_values_for_insert(self, rec: LocalRecord) -> tuple[Any, ...]:
        cols = _TABLE_ALL_COLS[rec.table_name]
        values: list[Any] = []
        for col in cols:
            if col == "dataset_id":
                values.append(rec.dataset_id)
            elif col == "source":
                values.append(rec.source)
            elif col == "upstream_id":
                values.append(rec.upstream_id)
            elif col == "units_json":
                values.append(rec.units_json)
            elif col == "basis":
                values.append(rec.basis)
            elif col == "available_at":
                values.append(rec.available_at)
            elif col == "ingested_at":
                values.append(rec.ingested_at)
            elif col == "raw_hash":
                values.append(rec.raw_hash)
            elif col == "record_hash":
                values.append(rec.record_hash)
            elif col == "historical_pit_verified":
                values.append(rec.historical_pit_verified)
            else:
                values.append(rec.fields.get(col))
        return tuple(values)

    def _upsert_partition_record(self, conn: sqlite3.Connection, rec: LocalRecord) -> str:
        """Check existing PK and perform idempotent upsert inside active transaction.

        Returns one of: 'inserted', 'updated', 'unchanged'.
        """
        table = rec.table_name
        pk_cols = _TABLE_PK_COLS[table]
        pk_vals = rec.primary_key_tuple()
        where_clause = " AND ".join(f"{col} = ?" for col in pk_cols)
        existing = conn.execute(
            f"SELECT record_hash FROM {table} WHERE {where_clause}",
            pk_vals,
        ).fetchone()

        all_cols = _TABLE_ALL_COLS[table]
        placeholders = ", ".join("?" for _ in all_cols)
        col_list = ", ".join(all_cols)
        conflict_cols = ", ".join(pk_cols)
        update_cols = [c for c in all_cols if c not in pk_cols]
        update_set = ", ".join(f"{c} = excluded.{c}" for c in update_cols)
        sql = (
            f"INSERT INTO {table} ({col_list}) VALUES ({placeholders}) "
            f"ON CONFLICT ({conflict_cols}) DO UPDATE SET {update_set} "
            f"WHERE excluded.record_hash != {table}.record_hash"
        )
        conn.execute(sql, self._record_values_for_insert(rec))
        if existing is None:
            return "inserted"
        if existing["record_hash"] != rec.record_hash:
            return "updated"
        return "unchanged"

    def _commit_partition_records_locked(
        self,
        partition_path: Path,
        table_name: str,
        records: Sequence[LocalRecord],
    ) -> tuple[int, int, int]:
        self._assert_no_symlinks_under_root(partition_path)
        conn = self._open_rw(partition_path)
        inserted = 0
        updated = 0
        unchanged = 0
        try:
            conn.executescript(_PARTITION_DDL[table_name])
            conn.execute("BEGIN IMMEDIATE")
            try:
                for rec in records:
                    outcome = self._upsert_partition_record(conn, rec)
                    if outcome == "inserted":
                        inserted += 1
                    elif outcome == "updated":
                        updated += 1
                    else:
                        unchanged += 1
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        finally:
            conn.close()
        return inserted, updated, unchanged

    def upsert_dataset_spec(self, spec: DatasetSyncSpec) -> None:
        """Register or update a dataset specification in catalog.sqlite3."""
        self.verify_root(use_cache=False)
        if not self.manifest_path.exists() or not self.catalog_path.exists():
            self.initialize()
        now_iso = self._now_iso()
        with self._workdisk_lock():
            self.verify_root(use_cache=False)
            self._assert_no_symlinks_under_root(self.catalog_path)
            conn = self._open_rw(self.catalog_path)
            try:
                conn.execute("BEGIN IMMEDIATE")
                self._upsert_dataset_in_tx(conn, spec, now_iso)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def _upsert_dataset_in_tx(
        self, conn: sqlite3.Connection, spec: DatasetSyncSpec, now_iso: str
    ) -> None:
        conn.execute(
            """
            INSERT INTO datasets (
                dataset_id, category, cadence, default_source, adjustment, frequency,
                units_json, basis, partition_strategy, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (dataset_id) DO UPDATE SET
                category = excluded.category,
                cadence = excluded.cadence,
                default_source = excluded.default_source,
                adjustment = excluded.adjustment,
                frequency = excluded.frequency,
                units_json = excluded.units_json,
                basis = excluded.basis,
                partition_strategy = excluded.partition_strategy,
                updated_at = excluded.updated_at
            """,
            (
                spec.dataset_id,
                spec.category,
                spec.cadence,
                spec.default_source,
                spec.adjustment,
                spec.frequency,
                spec.units_json,
                spec.basis,
                spec.partition_strategy,
                now_iso,
                now_iso,
            ),
        )

    def start_run(self, *, mode: str = "incremental", run_id: str | None = None) -> str:
        """Create a new running row in catalog.sqlite3 sync_runs."""
        self.verify_root(use_cache=False)
        if not self.manifest_path.exists() or not self.catalog_path.exists():
            self.initialize()
        rid = run_id or f"run-{uuid.uuid4().hex[:16]}"
        now_iso = self._now_iso()
        with self._workdisk_lock():
            self.verify_root(use_cache=False)
            self._assert_no_symlinks_under_root(self.catalog_path)
            conn = self._open_rw(self.catalog_path)
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    INSERT INTO sync_runs (
                        run_id, started_at, finished_at, status, mode,
                        datasets_attempted, datasets_succeeded, datasets_degraded, datasets_skipped,
                        records_inserted, records_updated, records_unchanged,
                        summary_json, error_code, error_message
                    ) VALUES (?, ?, NULL, 'running', ?, 0, 0, 0, 0, 0, 0, 0, '{}', NULL, NULL)
                    """,
                    (rid, now_iso, mode),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()
        return rid

    def finish_run(
        self,
        run_id: str,
        *,
        status: str,
        datasets_attempted: int = 0,
        datasets_succeeded: int = 0,
        datasets_degraded: int = 0,
        datasets_skipped: int = 0,
        summary: dict[str, Any] | None = None,
        error_code: str | None = None,
        error_message: str | None = None,
    ) -> None:
        """Finalize a sync_runs row with outcome counts and summary JSON."""
        if status not in VALID_RUN_STATUSES:
            raise LocalStoreError("invalid_record", f"invalid_run_status:{status}")
        self.verify_root(use_cache=False)
        now_iso = self._now_iso()
        with self._workdisk_lock():
            self.verify_root(use_cache=False)
            self._assert_no_symlinks_under_root(self.catalog_path)
            conn = self._open_rw(self.catalog_path)
            try:
                conn.execute("BEGIN IMMEDIATE")
                conn.execute(
                    """
                    UPDATE sync_runs SET
                        finished_at = ?,
                        status = ?,
                        datasets_attempted = ?,
                        datasets_succeeded = ?,
                        datasets_degraded = ?,
                        datasets_skipped = ?,
                        summary_json = ?,
                        error_code = ?,
                        error_message = ?
                    WHERE run_id = ?
                    """,
                    (
                        now_iso,
                        status,
                        datasets_attempted,
                        datasets_succeeded,
                        datasets_degraded,
                        datasets_skipped,
                        canonical_json(summary or {}),
                        error_code,
                        error_message,
                        run_id,
                    ),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def reconcile_interrupted_runs(self) -> int:
        """Mark orphaned running sync_runs/sync_checkpoints as aborted, clean staging, and reconcile counts."""
        self.verify_root(use_cache=False)
        self._assert_no_symlinks_under_root(self.catalog_path)
        if not self.catalog_path.exists():
            return 0
        now_iso = self._now_iso()
        with self._workdisk_lock():
            self.verify_root(use_cache=False)
            self._cleanup_staging()
            self._assert_no_symlinks_under_root(self.catalog_path)
            conn = self._open_rw(self.catalog_path)
            try:
                conn.execute("BEGIN IMMEDIATE")
                cur = conn.execute(
                    """
                    UPDATE sync_runs
                    SET status = 'aborted',
                        finished_at = COALESCE(finished_at, ?),
                        error_code = COALESCE(error_code, 'interrupted_run_reconciled'),
                        error_message = COALESCE(error_message, 'reconciled orphaned running state')
                    WHERE status = 'running'
                    """,
                    (now_iso,),
                )
                reconciled = int(cur.rowcount or 0)
                conn.execute(
                    """
                    UPDATE sync_checkpoints
                    SET status = 'aborted',
                        updated_at = ?
                    WHERE status = 'in_progress'
                    """,
                    (now_iso,),
                )
                wm_rows = conn.execute("""
                    SELECT w.dataset_id, w.scope_key, w.source, d.partition_strategy
                    FROM sync_watermarks w
                    LEFT JOIN datasets d ON d.dataset_id = w.dataset_id
                    """).fetchall()
                for wm in wm_rows:
                    strategy = str(wm["partition_strategy"] or "")
                    tbl_name = next(
                        (cand for cand in VALID_TABLE_NAMES if cand in strategy),
                        None,
                    )
                    if tbl_name is None:
                        continue
                    true_cnt = self._count_partition_rows(
                        str(wm["dataset_id"]),
                        tbl_name,
                        scope_key=str(wm["scope_key"]),
                        source=str(wm["source"]),
                    )
                    conn.execute(
                        """
                        UPDATE sync_watermarks
                        SET record_count = ?, updated_at = ?
                        WHERE dataset_id = ? AND scope_key = ? AND source = ?
                        """,
                        (
                            true_cnt,
                            now_iso,
                            str(wm["dataset_id"]),
                            str(wm["scope_key"]),
                            str(wm["source"]),
                        ),
                    )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()
        if reconciled:
            log.warning("local_store_reconciled_interrupted_runs", count=reconciled)
        return reconciled

    def save_checkpoint(
        self,
        *,
        checkpoint_key: str,
        run_id: str,
        dataset_id: str,
        source: str,
        cursor: dict[str, Any],
        status: str = "in_progress",
    ) -> None:
        self.verify_root(use_cache=False)
        if not self.manifest_path.exists() or not self.catalog_path.exists():
            self.initialize()
        now_iso = self._now_iso()
        with self._workdisk_lock():
            self.verify_root(use_cache=False)
            self._assert_no_symlinks_under_root(self.catalog_path)
            conn = self._open_rw(self.catalog_path)
            try:
                conn.execute("BEGIN IMMEDIATE")
                self._upsert_checkpoint_in_tx(
                    conn,
                    {
                        "checkpoint_key": checkpoint_key,
                        "run_id": run_id,
                        "dataset_id": dataset_id,
                        "source": source,
                        "cursor": cursor,
                        "status": status,
                    },
                    now_iso,
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
            finally:
                conn.close()

    def _upsert_checkpoint_in_tx(
        self, conn: sqlite3.Connection, checkpoint: dict[str, Any], now_iso: str
    ) -> None:
        cursor_json = (
            checkpoint["cursor_json"]
            if "cursor_json" in checkpoint
            else canonical_json(checkpoint.get("cursor", {}))
        )
        conn.execute(
            """
            INSERT INTO sync_checkpoints (
                checkpoint_key, run_id, dataset_id, source, cursor_json, status, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (checkpoint_key) DO UPDATE SET
                run_id = excluded.run_id,
                dataset_id = excluded.dataset_id,
                source = excluded.source,
                cursor_json = excluded.cursor_json,
                status = excluded.status,
                updated_at = excluded.updated_at
            """,
            (
                str(checkpoint["checkpoint_key"]),
                str(checkpoint.get("run_id", "")),
                str(checkpoint["dataset_id"]),
                str(checkpoint["source"]),
                cursor_json,
                str(checkpoint.get("status", "in_progress")),
                now_iso,
            ),
        )

    def commit_batch(
        self,
        dataset_spec: DatasetSyncSpec,
        records: Sequence[LocalRecord],
        raw_payloads: dict[str, bytes],
        *,
        scope_key: str = "*",
        source: str,
        status: str = "succeeded",
        error_code: str | None = None,
        error_message: str | None = None,
        checkpoint: dict[str, Any] | None = None,
        run_id: str | None = None,
    ) -> SyncBatchResult:
        """Crash-safe single-partition commit: Lock -> Verify -> Originals -> Partition TX -> Catalog TX."""
        if status not in VALID_DATASET_STATUSES:
            raise LocalStoreError("invalid_record", f"invalid_dataset_status:{status}")
        if not isinstance(source, str) or not source.strip():
            raise LocalStoreError("invalid_record", "source_required")
        source = source.strip()

        deduped_by_pk: dict[tuple[str, ...], LocalRecord] = {}
        partition_paths: set[Path] = set()
        for rec in records:
            if rec.dataset_id != dataset_spec.dataset_id:
                raise LocalStoreError(
                    "invalid_record",
                    f"dataset_id_mismatch:{rec.dataset_id} != {dataset_spec.dataset_id}",
                )
            if rec.table_name != dataset_spec.table_name:
                raise LocalStoreError(
                    "invalid_record",
                    f"table_name_mismatch:{rec.table_name} != {dataset_spec.table_name}",
                )
            if rec.source != source:
                raise LocalStoreError(
                    "invalid_record",
                    f"source_mismatch:{rec.source} != {source}",
                )
            partition_paths.add(self.partition_path_for(rec))
            pk = rec.primary_key_tuple()
            if pk in deduped_by_pk:
                if deduped_by_pk[pk].record_hash != rec.record_hash:
                    raise LocalStoreError(
                        "invalid_record",
                        "conflicting_duplicate_primary_key_in_batch",
                        details={"dataset_id": dataset_spec.dataset_id, "pk": list(pk)},
                    )
                continue
            deduped_by_pk[pk] = rec

        if len(partition_paths) > 1:
            raise LocalStoreError(
                "partition_boundary_error",
                f"batch spans {len(partition_paths)} partition files; split by partition before commit",
                details={"partitions": [str(p) for p in sorted(partition_paths)]},
            )

        deduped_records = list(deduped_by_pk.values())
        target_partition = next(iter(partition_paths)) if partition_paths else None

        self.verify_root(use_cache=False)
        if not self.manifest_path.exists() or not self.catalog_path.exists():
            self.initialize()

        now_iso = self._now_iso()
        inserted = 0
        updated = 0
        unchanged = 0
        originals_rows: list[tuple[str, str, str, int, int, str, str]] = []

        with self._workdisk_lock():
            self.verify_root(use_cache=False)
            self._ensure_initialized_locked()

            if deduped_records:
                originals_rows = self._store_or_verify_originals_locked(
                    deduped_records,
                    raw_payloads,
                    source,
                    now_iso,
                )

            if target_partition is not None and deduped_records:
                try:
                    inserted, updated, unchanged = self._commit_partition_records_locked(
                        target_partition,
                        dataset_spec.table_name,
                        deduped_records,
                    )
                except Exception:
                    self._cleanup_staging()
                    raise

            batch_dates = sorted({rec.business_date for rec in deduped_records})
            batch_min_date = batch_dates[0] if batch_dates else None
            batch_max_date = batch_dates[-1] if batch_dates else None
            batch_ts_candidates: list[str] = []
            for rec in deduped_records:
                if rec.table_name == "bars_minute":
                    batch_ts_candidates.append(str(rec.fields["bar_ts"]))
                elif rec.table_name == "text_items" and rec.fields.get("published_at"):
                    batch_ts_candidates.append(str(rec.fields["published_at"]))
                else:
                    batch_ts_candidates.append(str(rec.ingested_at))
            batch_max_ts = max(batch_ts_candidates) if batch_ts_candidates else None

            effective_status = status
            if deduped_records and inserted == 0 and updated == 0 and status == "succeeded":
                effective_status = "unchanged"

            self._assert_no_symlinks_under_root(self.catalog_path)
            cconn = self._open_rw(self.catalog_path)
            try:
                cconn.execute("BEGIN IMMEDIATE")
                self._upsert_dataset_in_tx(cconn, dataset_spec, now_iso)

                for row in originals_rows:
                    cconn.execute(
                        """
                        INSERT INTO raw_originals (
                            raw_hash, source, compression, raw_bytes, compressed_bytes, rel_path, created_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT (raw_hash) DO NOTHING
                        """,
                        row,
                    )

                existing_wm = cconn.execute(
                    """
                    SELECT * FROM sync_watermarks
                    WHERE dataset_id = ? AND scope_key = ? AND source = ?
                    """,
                    (dataset_spec.dataset_id, scope_key, source),
                ).fetchone()

                cov_start = existing_wm["coverage_start"] if existing_wm else None
                cov_end = existing_wm["coverage_end"] if existing_wm else None
                wm_date = existing_wm["watermark_date"] if existing_wm else None
                wm_ts = existing_wm["watermark_ts"] if existing_wm else None
                last_success_at = existing_wm["last_success_at"] if existing_wm else None

                if batch_min_date is not None:
                    cov_start = (
                        min(cov_start, batch_min_date) if cov_start is not None else batch_min_date
                    )
                if batch_max_date is not None:
                    cov_end = (
                        max(cov_end, batch_max_date) if cov_end is not None else batch_max_date
                    )

                is_success_status = effective_status in {"succeeded", "unchanged", "partial"}
                if is_success_status:
                    if batch_max_date is not None:
                        wm_date = (
                            max(wm_date, batch_max_date) if wm_date is not None else batch_max_date
                        )
                    if batch_max_ts is not None:
                        wm_ts = max(wm_ts, batch_max_ts) if wm_ts is not None else batch_max_ts
                    last_success_at = now_iso

                rec_count = self._count_partition_rows(
                    dataset_spec.dataset_id,
                    dataset_spec.table_name,
                    scope_key=scope_key,
                    source=source,
                )

                cconn.execute(
                    """
                    INSERT INTO sync_watermarks (
                        dataset_id, scope_key, source, watermark_date, watermark_ts,
                        coverage_start, coverage_end, record_count, last_run_id,
                        last_status, last_error_code, last_error_message,
                        last_success_at, last_attempt_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT (dataset_id, scope_key, source) DO UPDATE SET
                        watermark_date = excluded.watermark_date,
                        watermark_ts = excluded.watermark_ts,
                        coverage_start = excluded.coverage_start,
                        coverage_end = excluded.coverage_end,
                        record_count = excluded.record_count,
                        last_run_id = excluded.last_run_id,
                        last_status = excluded.last_status,
                        last_error_code = excluded.last_error_code,
                        last_error_message = excluded.last_error_message,
                        last_success_at = excluded.last_success_at,
                        last_attempt_at = excluded.last_attempt_at,
                        updated_at = excluded.updated_at
                    """,
                    (
                        dataset_spec.dataset_id,
                        scope_key,
                        source,
                        wm_date,
                        wm_ts,
                        cov_start,
                        cov_end,
                        rec_count,
                        run_id,
                        effective_status,
                        error_code,
                        error_message,
                        last_success_at,
                        now_iso,
                        now_iso,
                    ),
                )

                if checkpoint is not None:
                    cp_payload = dict(checkpoint)
                    cp_payload.setdefault("dataset_id", dataset_spec.dataset_id)
                    cp_payload.setdefault("source", source)
                    cp_payload.setdefault("run_id", run_id or "")
                    self._upsert_checkpoint_in_tx(cconn, cp_payload, now_iso)

                if run_id is not None:
                    cconn.execute(
                        """
                        UPDATE sync_runs SET
                            records_inserted = records_inserted + ?,
                            records_updated = records_updated + ?,
                            records_unchanged = records_unchanged + ?
                        WHERE run_id = ?
                        """,
                        (inserted, updated, unchanged, run_id),
                    )

                if batch_dates:
                    placeholders = ", ".join("?" for _ in batch_dates)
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
                        (now_iso, dataset_spec.dataset_id, scope_key, source, *batch_dates),
                    )
                    per_scope_dates: dict[str, set[str]] = {}
                    scope_col = _TABLE_SCOPE_COL[dataset_spec.table_name]
                    for rec in deduped_records:
                        rec_scope = rec.fields.get(scope_col)
                        if isinstance(rec_scope, str) and rec_scope.strip():
                            per_scope_dates.setdefault(rec_scope.strip(), set()).add(
                                rec.business_date
                            )
                    for rec_scope, dates_set in per_scope_dates.items():
                        if rec_scope == scope_key:
                            continue
                        sorted_dates = sorted(dates_set)
                        sym_placeholders = ", ".join("?" for _ in sorted_dates)
                        cconn.execute(
                            f"""
                            UPDATE sync_gaps
                            SET state = 'backfilled',
                                resolved_at = ?
                            WHERE dataset_id = ?
                              AND scope_key = ?
                              AND source = ?
                              AND state = 'open'
                              AND missing_date IN ({sym_placeholders})
                            """,
                            (
                                now_iso,
                                dataset_spec.dataset_id,
                                rec_scope,
                                source,
                                *sorted_dates,
                            ),
                        )

                cconn.execute("COMMIT")
            except Exception:
                cconn.execute("ROLLBACK")
                raise
            finally:
                cconn.close()

        log.info(
            "local_store_batch_committed",
            dataset_id=dataset_spec.dataset_id,
            scope_key=scope_key,
            source=source,
            status=effective_status,
            inserted=inserted,
            updated=updated,
            unchanged=unchanged,
        )
        return SyncBatchResult(
            dataset_id=dataset_spec.dataset_id,
            scope_key=scope_key,
            source=source,
            status=effective_status,
            partition_path=str(target_partition) if target_partition is not None else None,
            inserted=inserted,
            updated=updated,
            unchanged=unchanged,
            originals_written=len(originals_rows),
            coverage_start=cov_start,
            coverage_end=cov_end,
            watermark_date=wm_date,
            watermark_ts=wm_ts,
            run_id=run_id,
            error_code=error_code,
            error_message=error_message,
        )
