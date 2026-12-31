"""Crash-safe WorkDisk SQLite partition storage and central catalog.

Backward-compatible facade delegating DDL/connection helpers, batch writes/catalog lifecycle,
and read-only PIT/gap/status queries to `app.research_web.local_store.storage_parts`.
"""

from __future__ import annotations

import json
import os
import sqlite3
import stat
import uuid
from contextlib import AbstractContextManager
from pathlib import Path

from core.observability import get_logger

from .models import (
    _CYCLE_RE,
    BEA_ARCHIVE_END_EXCLUSIVE_UTC,
    BEA_ARCHIVE_SERIES,
    BEA_ARCHIVE_START_UTC,
    VALID_DATASET_STATUSES,
    VALID_RUN_STATUSES,
    VALID_TABLE_NAMES,
    DatasetSyncSpec,
    GapReport,
    LocalReadResult,
    LocalRecord,
    LocalStoreError,
    SyncBatchResult,
    WorkDiskStatus,
    canonical_json,
    normalize_date_str,
    parse_utc_datetime,
    sha256_hex,
)
from .storage_parts import (
    _AUDIT_COLUMNS,
    _CATALOG_DDL,
    _PARTITION_DDL,
    _TABLE_ALL_COLS,
    _TABLE_DATE_COL,
    _TABLE_PK_COLS,
    _TABLE_SCOPE_COL,
    DEFAULT_RO_CACHE_KB,
    DEFAULT_RO_MMAP_BYTES,
    LocalStoreQueryMixin,
    LocalStoreWriteMixin,
    _atomic_write_bytes,
    _dir_size_bytes,
    _open_ro_sqlite,
    _open_rw_sqlite,
    _utc_now_iso,
)
from .workdisk import (
    DEFAULT_MIN_FREE_BYTES,
    MANIFEST_FILENAME,
    WorkDiskLock,
    resolve_local_store_root,
    verify_workdisk_root,
)

log = get_logger(__name__)

__all__ = [
    "BEA_ARCHIVE_END_EXCLUSIVE_UTC",
    "BEA_ARCHIVE_SERIES",
    "BEA_ARCHIVE_START_UTC",
    "DEFAULT_MIN_FREE_BYTES",
    "DEFAULT_RO_CACHE_KB",
    "DEFAULT_RO_MMAP_BYTES",
    "MANIFEST_FILENAME",
    "VALID_DATASET_STATUSES",
    "VALID_RUN_STATUSES",
    "VALID_TABLE_NAMES",
    "_AUDIT_COLUMNS",
    "_CATALOG_DDL",
    "_CYCLE_RE",
    "_PARTITION_DDL",
    "_TABLE_ALL_COLS",
    "_TABLE_DATE_COL",
    "_TABLE_PK_COLS",
    "_TABLE_SCOPE_COL",
    "DatasetSyncSpec",
    "GapReport",
    "LocalDataStore",
    "LocalReadResult",
    "LocalRecord",
    "LocalStoreError",
    "SyncBatchResult",
    "WorkDiskLock",
    "WorkDiskStatus",
    "_atomic_write_bytes",
    "_dir_size_bytes",
    "_open_ro_sqlite",
    "_open_rw_sqlite",
    "_utc_now_iso",
    "canonical_json",
    "normalize_date_str",
    "parse_utc_datetime",
    "resolve_local_store_root",
    "sha256_hex",
    "verify_workdisk_root",
]


class LocalDataStore(LocalStoreWriteMixin, LocalStoreQueryMixin):
    """WorkDisk-isolated SQLite partition + content-addressed zlib original store."""

    def __init__(
        self,
        root: Path | str | None = None,
        *,
        require_workdisk: bool | None = None,
        min_free_bytes: int = DEFAULT_MIN_FREE_BYTES,
    ) -> None:
        self.root = resolve_local_store_root(root)
        self.require_workdisk = require_workdisk
        self.min_free_bytes = min_free_bytes

    @property
    def manifest_path(self) -> Path:
        return self.root / MANIFEST_FILENAME

    @property
    def catalog_path(self) -> Path:
        return self.root / "catalog.sqlite3"

    @property
    def staging_dir(self) -> Path:
        return self.root / "staging"

    @property
    def originals_dir(self) -> Path:
        return self.root / "originals"

    @property
    def partitions_dir(self) -> Path:
        return self.root / "partitions"

    # Monkeypatch-preserving hooks routed through module globals on `storage`
    def _open_ro(self, path: Path) -> AbstractContextManager[sqlite3.Connection]:
        return _open_ro_sqlite(path)

    def _open_rw(self, path: Path) -> sqlite3.Connection:
        return _open_rw_sqlite(path)

    def _write_bytes(self, target: Path, data: bytes, temp_path: Path) -> None:
        _atomic_write_bytes(target, data, temp_path)

    def _now_iso(self) -> str:
        return _utc_now_iso()

    def _compute_dir_size(self, directory: Path) -> int:
        return _dir_size_bytes(directory)

    def _workdisk_lock(self) -> WorkDiskLock:
        return WorkDiskLock(self.root)

    def verify_root(self, *, use_cache: bool = False) -> WorkDiskStatus:
        return verify_workdisk_root(
            self.root,
            require_workdisk=self.require_workdisk,
            min_free_bytes=self.min_free_bytes,
            use_cache=use_cache,
        )

    def _assert_no_symlinks_under_root(self, target: Path) -> None:
        """Ensure every existing path component from self.root down to target is not a symlink."""
        try:
            rel = target.relative_to(self.root)
        except ValueError as exc:
            raise LocalStoreError(
                "aborted_workdisk",
                f"path_outside_store_root:{target}",
                details={"path": str(target), "root": str(self.root)},
            ) from exc
        current = self.root
        try:
            root_st = current.lstat()
            if stat.S_ISLNK(root_st.st_mode):
                raise LocalStoreError("aborted_workdisk", f"symlink_not_allowed:{current}")
        except FileNotFoundError:
            pass
        for part in rel.parts:
            current = current / part
            try:
                st = current.lstat()
            except FileNotFoundError:
                continue
            except OSError as exc:
                raise LocalStoreError(
                    "aborted_workdisk",
                    f"lstat_failed:{current}",
                    details={"path": str(current), "error": str(exc)},
                ) from exc
            if stat.S_ISLNK(st.st_mode):
                raise LocalStoreError("aborted_workdisk", f"symlink_not_allowed:{current}")

    def _read_manifest_store_id(self) -> str | None:
        self._assert_no_symlinks_under_root(self.manifest_path)
        if not self.manifest_path.exists():
            return None
        try:
            payload = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except LocalStoreError:
            raise
        except Exception as exc:
            raise LocalStoreError("aborted_workdisk", f"manifest_corrupted:{exc}") from exc
        if not isinstance(payload, dict) or payload.get("schema_version") != 1:
            raise LocalStoreError("aborted_workdisk", "manifest_invalid_schema")
        store_id = str(payload.get("store_id", "")).strip()
        if not store_id:
            raise LocalStoreError("aborted_workdisk", "manifest_missing_store_id")
        return store_id

    def _cleanup_staging(self) -> None:
        self._assert_no_symlinks_under_root(self.staging_dir)
        if not self.staging_dir.is_dir():
            return
        try:
            with os.scandir(self.staging_dir) as entries:
                for entry in entries:
                    if entry.is_symlink():
                        continue
                    if entry.is_file(follow_symlinks=False):
                        Path(entry.path).unlink(missing_ok=True)
        except OSError:
            pass

    def initialize(self) -> WorkDiskStatus:
        """Verify WorkDisk, create directory layout, manifest, and catalog schema."""
        self.verify_root(use_cache=False)

        for directory in (
            self.root,
            self.staging_dir,
            self.originals_dir,
            self.partitions_dir,
            self.partitions_dir / "market_bars",
            self.partitions_dir / "market_bars" / "daily",
            self.partitions_dir / "market_bars" / "minute",
            self.partitions_dir / "financials",
            self.partitions_dir / "macro_edb",
            self.partitions_dir / "text_kb",
        ):
            self._assert_no_symlinks_under_root(directory)
            directory.mkdir(parents=True, exist_ok=True)
            self._assert_no_symlinks_under_root(directory)

        with self._workdisk_lock():
            self.verify_root(use_cache=False)
            self._cleanup_staging()

            store_id = self._read_manifest_store_id()
            if store_id is None:
                store_id = str(uuid.uuid4())
                manifest_payload = canonical_json(
                    {
                        "schema_version": 1,
                        "store_id": store_id,
                        "created_at": self._now_iso(),
                    }
                ).encode("utf-8")
                tmp_manifest = self.staging_dir / f"manifest-{uuid.uuid4().hex}.tmp"
                self._assert_no_symlinks_under_root(tmp_manifest)
                self._write_bytes(
                    self.manifest_path,
                    manifest_payload,
                    tmp_manifest,
                )

            self._assert_no_symlinks_under_root(self.catalog_path)
            conn = self._open_rw(self.catalog_path)
            try:
                conn.executescript(_CATALOG_DDL)
            finally:
                conn.close()

        refreshed = self.verify_root(use_cache=False)
        log.info(
            "local_store_initialized",
            root=str(self.root),
            store_id=store_id,
            workdisk_required=refreshed.is_workdisk_required,
        )
        return WorkDiskStatus(
            root=refreshed.root,
            exists=refreshed.exists,
            is_mount=refreshed.is_mount,
            is_workdisk_required=refreshed.is_workdisk_required,
            volume_uuid=refreshed.volume_uuid,
            filesystem_type=refreshed.filesystem_type,
            mount_point=refreshed.mount_point,
            total_bytes=refreshed.total_bytes,
            free_bytes=refreshed.free_bytes,
            verified=refreshed.verified,
            from_cache=refreshed.from_cache,
            manifest_store_id=store_id,
            message="initialized",
        )

    def _ensure_initialized_locked(self) -> None:
        if not self.manifest_path.exists() or not self.catalog_path.exists():
            raise LocalStoreError(
                "aborted_workdisk",
                "store_not_initialized",
                details={"root": str(self.root)},
            )

    def partition_path_for(self, record: LocalRecord) -> Path:
        """Compute deterministic SQLite partition file path for a LocalRecord."""
        t = record.table_name
        year = record.business_year
        if t == "bars_daily":
            asset_type = str(record.fields.get("asset_type", "market")).lower()
            category = asset_type if asset_type in {"stock", "etf", "index"} else "market"
            return self.partitions_dir / "market_bars" / "daily" / f"{category}_{year}.sqlite3"
        if t == "adjustment_factors":
            return (
                self.partitions_dir / "market_bars" / "daily" / f"adjustment_factors_{year}.sqlite3"
            )
        if t == "bars_minute":
            cycle = str(record.fields["cycle"])
            if not _CYCLE_RE.fullmatch(cycle):
                raise LocalStoreError("invalid_record", f"invalid_cycle:{cycle}")
            ym = record.business_year_month
            return self.partitions_dir / "market_bars" / "minute" / cycle / f"{ym}.sqlite3"
        if t in {"market_snapshots", "trading_calendar"}:
            return self.partitions_dir / "market_bars" / f"snapshots_{year}.sqlite3"
        if t in {"financial_records", "fund_records"}:
            return self.partitions_dir / "financials" / f"financials_{year}.sqlite3"
        if t == "macro_series":
            return self.partitions_dir / "macro_edb" / "macro_edb.sqlite3"
        if t == "text_items":
            return self.partitions_dir / "text_kb" / f"text_kb_{year}.sqlite3"
        raise LocalStoreError("invalid_record", f"unsupported_table:{t}")

    def _original_rel_path(self, raw_hash: str) -> Path:
        return Path("originals") / raw_hash[:2] / f"{raw_hash}.zlib"

    def _original_abs_path(self, raw_hash: str) -> Path:
        return self.root / self._original_rel_path(raw_hash)
