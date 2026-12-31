"""Atomic staging-verify-swap publisher and incremental data catalog statistics."""

from __future__ import annotations

import logging
import os
import sqlite3
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from ._facade import _facade

log = logging.getLogger(__name__)


def atomic_swap_database(
    staging_db: Path,
    live_db: Path,
    *,
    backup_dir: Path | None = None,
    keep_backups: int = 1,
    verify_fn: Any | None = None,
) -> dict[str, Any]:
    """Atomically swap a verified staging SQLite DB onto `live_db`, keeping a rollback snapshot.

    Steps:
    1. Checkpoint staging DB WAL so it is a self-contained single file.
    2. Run `PRAGMA quick_check` + optional caller `verify_fn(staging_db)`.
    3. Copy existing `live_db` (if present) into a timestamped rollback snapshot before swapping.
    4. Remove stale `-wal`/`-shm` sidecars of `live_db` after swap via atomic `os.replace`.
    """
    if not staging_db.is_file():
        raise FileNotFoundError(f"staging_db_missing:{staging_db}")

    # 1. Consolidate staging WAL into main file and run integrity check
    with sqlite3.connect(staging_db, timeout=60.0) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        chk = conn.execute("PRAGMA quick_check").fetchone()
        if not chk or str(chk[0]).lower() != "ok":
            raise RuntimeError(f"staging_db_integrity_failed:{chk}")

    if verify_fn is not None:
        verify_fn(staging_db)

    # 2. Preserve rollback snapshot of current live DB (if exists)
    backup_path: Path | None = None
    if live_db.is_file():
        bdir = backup_dir or (live_db.parent / "snapshots")
        bdir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        backup_path = bdir / f"{live_db.stem}.pre_swap_{ts}{live_db.suffix}"
        # Use SQLite online backup API so live readers are never disrupted
        with (
            sqlite3.connect(f"file:{live_db}?mode=ro", uri=True, timeout=60.0) as src_conn,
            sqlite3.connect(backup_path, timeout=60.0) as dst_conn,
        ):
            src_conn.backup(dst_conn)
        # Prune older backups beyond keep_backups
        existing = sorted(bdir.glob(f"{live_db.stem}.pre_swap_*{live_db.suffix}"))
        for old in existing[: max(0, len(existing) - max(1, keep_backups))]:
            try:
                old.unlink()
            except OSError as exc:
                log.debug("lake_backup_prune_failed path=%s error=%s", old, exc)

    # 3. Clean staging sidecars before atomic rename
    for suffix in ("-wal", "-shm"):
        sidecar = Path(f"{staging_db}{suffix}")
        if sidecar.exists():
            try:
                sidecar.unlink()
            except OSError as exc:
                log.debug("lake_staging_sidecar_cleanup_failed path=%s error=%s", sidecar, exc)

    # 4. Atomic replace on same APFS filesystem
    os.replace(staging_db, live_db)
    for suffix in ("-wal", "-shm"):
        live_sidecar = Path(f"{live_db}{suffix}")
        if live_sidecar.exists():
            try:
                live_sidecar.unlink()
            except OSError as exc:
                log.debug("lake_live_sidecar_cleanup_failed path=%s error=%s", live_sidecar, exc)

    # Re-enable WAL mode cleanly on the live DB
    with sqlite3.connect(live_db, timeout=60.0) as conn:
        conn.execute("PRAGMA journal_mode=WAL")

    return {
        "swapped": True,
        "live_db": str(live_db),
        "rollback_snapshot": str(backup_path) if backup_path else None,
        "live_size_bytes": live_db.stat().st_size,
    }


def _column_is_leading_indexed(conn: sqlite3.Connection, table: str, column: str) -> bool:
    """Return True if `table` has an index whose leading column (seqno=0) is `column`."""
    idx_rows = conn.execute(f'PRAGMA index_list("{table}")').fetchall()
    for idx_row in idx_rows:
        idx_name = str(idx_row[1])
        info_rows = conn.execute(f'PRAGMA index_info("{idx_name}")').fetchall()
        if info_rows and str(info_rows[0][2]) == column:
            return True
    return False


def _query_table_date_bounds(
    conn: sqlite3.Connection,
    table: str,
    date_col: str,
) -> tuple[str | None, str | None]:
    """Query MIN and MAX separately so SQLite can satisfy both via O(log N) B-tree endpoints."""
    min_row = conn.execute(f'SELECT MIN("{date_col}") FROM "{table}"').fetchone()
    max_row = conn.execute(f'SELECT MAX("{date_col}") FROM "{table}"').fetchone()
    min_d = str(min_row[0]) if min_row and min_row[0] is not None else None
    max_d = str(max_row[0]) if max_row and max_row[0] is not None else None
    return min_d, max_d


def refresh_data_catalog_stats(
    conn: sqlite3.Connection,
    tables: Sequence[str] | None = None,
    incremental_counts: dict[str, int] | None = None,
    *,
    incremental_max_dates: dict[str, str | None] | None = None,
    incremental_min_dates: dict[str, str | None] | None = None,
) -> dict[str, int]:
    """Update row_count / min_date / max_date in `data_catalog` for standard tables.

    When `incremental_counts` is provided for a table (e.g. `{"bars_daily_raw": 5200}`),
    updates `row_count` incrementally (`existing + delta`) and refreshes date bounds
    without running a full-table `COUNT(*)` scan over 66M-row tables.
    """
    fac = _facade()
    fac.seed_data_catalog(conn)
    inc_counts = {str(k): int(v) for k, v in (incremental_counts or {}).items()}
    inc_max = dict(incremental_max_dates or {})
    inc_min = dict(incremental_min_dates or {})

    if tables is not None:
        target_tables: list[str] = list(dict.fromkeys([str(t) for t in tables]))
        for tbl in inc_counts:
            if tbl not in target_tables:
                target_tables.append(tbl)
    elif inc_counts:
        target_tables = list(inc_counts.keys())
    else:
        target_tables = [t for t, *_ in fac.DATA_CATALOG_SEED]

    counts: dict[str, int] = {}
    now = fac.utc_now_iso()
    for tbl in target_tables:
        if not fac._table_exists_as_table(conn, tbl):
            continue
        cols = {r[1] for r in conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()}
        date_col = (
            "trade_date"
            if "trade_date" in cols
            else ("business_date" if "business_date" in cols else None)
        )

        if tbl in inc_counts:
            existing_row = conn.execute(
                "SELECT row_count, min_date, max_date FROM data_catalog WHERE table_name = ?",
                (tbl,),
            ).fetchone()
            prev_cnt = int(existing_row[0] or 0) if existing_row else 0
            min_d = str(existing_row[1]) if existing_row and existing_row[1] is not None else None
            max_d = str(existing_row[2]) if existing_row and existing_row[2] is not None else None
            cnt = max(0, prev_cnt + inc_counts[tbl])
            cand_min = inc_min.get(tbl)
            cand_max = inc_max.get(tbl)
            if cand_min is not None and (min_d is None or str(cand_min) < min_d):
                min_d = str(cand_min)
            if cand_max is not None and (max_d is None or str(cand_max) > max_d):
                max_d = str(cand_max)
            # Only probe SQLite date bounds in incremental mode when O(log N) leading-indexed
            if (
                date_col
                and cnt > 0
                and (min_d is None or max_d is None)
                and fac._column_is_leading_indexed(conn, tbl, date_col)
            ):
                idx_min, idx_max = fac._query_table_date_bounds(conn, tbl, date_col)
                if min_d is None:
                    min_d = idx_min
                if max_d is None:
                    max_d = idx_max
        else:
            cnt = int(conn.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0])
            min_d = max_d = None
            if date_col and cnt > 0:
                min_d, max_d = fac._query_table_date_bounds(conn, tbl, date_col)

        conn.execute(
            """
            UPDATE data_catalog
            SET row_count = ?, min_date = ?, max_date = ?, updated_at = ?
            WHERE table_name = ?
            """,
            (cnt, min_d, max_d, now, tbl),
        )
        counts[tbl] = cnt
    return counts
