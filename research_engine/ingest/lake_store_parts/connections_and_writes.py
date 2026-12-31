"""SQLite database initialization, connections, and governance/entity write helpers."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from collections.abc import Iterable
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from research_engine import DB_PATH, KNOWLEDGE_DB_PATH

from ._facade import _facade


def _table_exists_as_table(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT type FROM sqlite_master WHERE name = ?",
        (name,),
    ).fetchone()
    return row is not None and row[0] == "table"


def _ensure_column(conn: sqlite3.Connection, table: str, col: str, ddl_type: str) -> None:
    cols = {r[1] for r in conn.execute(f'PRAGMA table_info("{table}")').fetchall()}
    if col not in cols:
        conn.execute(f'ALTER TABLE "{table}" ADD COLUMN {col} {ddl_type}')


def seed_data_catalog(conn: sqlite3.Connection) -> None:
    """Ensure all standard/extended/governance/DQ tables are registered in data_catalog."""
    fac = _facade()
    now = fac.utc_now_iso()
    conn.executemany(
        """
        INSERT INTO data_catalog
        (table_name, datahub_domain, layer, pit_required, description, schema_version, updated_at)
        VALUES (?, ?, ?, ?, ?, 'v2.0', ?)
        ON CONFLICT(table_name) DO UPDATE SET
            datahub_domain = excluded.datahub_domain,
            layer = excluded.layer,
            pit_required = excluded.pit_required,
            description = excluded.description,
            schema_version = 'v2.0',
            updated_at = excluded.updated_at
        """,
        [(t, dom, layer, pit, desc, now) for t, dom, layer, pit, desc in fac.DATA_CATALOG_SEED],
    )


def refresh_legacy_compat_views(conn: sqlite3.Connection) -> bool:
    """Recreate legacy compatibility views when none of the legacy names are physical tables."""
    fac = _facade()
    if any(fac._table_exists_as_table(conn, name) for name in fac.LEGACY_COMPAT_VIEW_NAMES):
        return False
    for name in fac.LEGACY_COMPAT_VIEW_NAMES:
        row = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='view' AND name=?",
            (name,),
        ).fetchone()
        if row is not None:
            conn.execute(f'DROP VIEW IF EXISTS "{name}"')
    conn.executescript(fac.LEGACY_COMPAT_VIEWS_SQL)
    return True


def ensure_databases(
    db_path: Path | None = None,
    knowledge_path: Path | None = None,
    *,
    create_legacy_views: bool = True,
) -> None:
    """Create/upgrade the unified Option-A database schema and seed governance catalog.

    When called with a custom ``db_path`` (for example, inside an isolated test
    or temporary directory) and ``knowledge_path=None``, derive a sibling
    ``knowledge.sqlite3`` beside ``db_path`` instead of writing to the default
    WorkDisk ``KNOWLEDGE_DB_PATH`` (which fails with PermissionError on Linux CI).
    Similarly, when called with only a custom ``knowledge_path``, do not touch
    the default ``DB_PATH``.
    """
    fac = _facade()
    init_research = db_path is not None or knowledge_path is None
    init_knowledge = knowledge_path is not None or db_path is None

    resolved_db = Path(db_path) if db_path is not None else fac.DB_PATH
    if knowledge_path is not None:
        resolved_knowledge = Path(knowledge_path)
    elif resolved_db == fac.DB_PATH:
        resolved_knowledge = fac.KNOWLEDGE_DB_PATH
    elif resolved_db.parent.name == "lake":
        resolved_knowledge = resolved_db.parent.parent / "knowledge" / "knowledge.sqlite3"
    else:
        resolved_knowledge = resolved_db.parent / "knowledge.sqlite3"
        init_knowledge = True

    if init_research:
        resolved_db.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(resolved_db, timeout=60.0) as conn:
            conn.executescript(fac.UNIFIED_STANDARD_SCHEMA)
            # Upgrade existing macro_series_pit if migrating in-place from V1
            if fac._table_exists_as_table(conn, "macro_series_pit"):
                fac._ensure_column(
                    conn,
                    "macro_series_pit",
                    "pit_basis",
                    "TEXT NOT NULL DEFAULT 'official_release'",
                )
                fac._ensure_column(conn, "macro_series_pit", "frequency", "TEXT")
                fac._ensure_column(conn, "macro_series_pit", "release_lag_days", "INTEGER")
            if create_legacy_views:
                # Refresh views only when legacy names are not physical tables
                fac.refresh_legacy_compat_views(conn)
            fac.seed_data_catalog(conn)
            conn.commit()
    if init_knowledge or (init_research and knowledge_path is None):
        resolved_knowledge.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(resolved_knowledge, timeout=60.0) as conn:
            conn.executescript(fac.KNOWLEDGE_SCHEMA)
            conn.commit()


def _apply_sqlite_perf_pragmas(conn: sqlite3.Connection, *, readonly: bool) -> None:
    """Apply high-throughput SQLite PRAGMAs via shared L0 kernel `core.lake_common`."""
    _facade().apply_sqlite_perf_pragmas(conn, readonly=readonly)


@contextmanager
def connect_research(db_path: Path = DB_PATH, readonly: bool = False):
    fac = _facade()
    if not readonly:
        if not db_path.exists():
            fac.ensure_databases(db_path=db_path)
        conn = sqlite3.connect(db_path, timeout=60.0)
    else:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=60.0)
    fac._apply_sqlite_perf_pragmas(conn, readonly=readonly)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        if not readonly:
            conn.commit()
    finally:
        conn.close()


@contextmanager
def connect_knowledge(db_path: Path = KNOWLEDGE_DB_PATH, readonly: bool = False):
    fac = _facade()
    if not readonly:
        if not db_path.exists():
            fac.ensure_databases(knowledge_path=db_path)
        conn = sqlite3.connect(db_path, timeout=60.0)
    else:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=60.0)
    fac._apply_sqlite_perf_pragmas(conn, readonly=readonly)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        if not readonly:
            conn.commit()
    finally:
        conn.close()


def upsert_many(
    conn: sqlite3.Connection,
    table: str,
    columns: list[str],
    rows: Iterable[tuple[Any, ...]],
) -> int:
    row_list = list(rows)
    if not row_list:
        return 0
    placeholders = ",".join(["?"] * len(columns))
    col_sql = ",".join(columns)
    sql = f"INSERT OR REPLACE INTO {table} ({col_sql}) VALUES ({placeholders})"
    conn.executemany(sql, row_list)
    return len(row_list)


def update_watermark(
    conn: sqlite3.Connection,
    dataset_key: str,
    last_date: str | None,
    row_count: int,
    status: str = "ok",
    detail: str = "",
) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO sync_watermarks
        (dataset_key, last_date, row_count, status, updated_at, detail)
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        (dataset_key, last_date, row_count, status, _facade().utc_now_iso(), detail),
    )


def register_raw_original(
    conn: sqlite3.Connection,
    *,
    dataset_key: str,
    source: str,
    payload_bytes: bytes,
    content_type: str = "application/json",
    storage_relpath: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> str:
    """Record an immutable content-addressed raw payload in `raw_originals`."""
    raw_hash = hashlib.sha256(payload_bytes).hexdigest()
    conn.execute(
        """
        INSERT OR IGNORE INTO raw_originals
        (raw_hash, dataset_key, source, content_type, byte_size, storage_relpath, ingested_at, metadata_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            raw_hash,
            dataset_key,
            source,
            content_type,
            len(payload_bytes),
            storage_relpath,
            _facade().utc_now_iso(),
            json.dumps(metadata or {}, ensure_ascii=False, sort_keys=True),
        ),
    )
    return raw_hash


def record_sync_run(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    pipeline_name: str,
    mode: str = "incremental",
    status: str = "running",
    started_at: str | None = None,
    finished_at: str | None = None,
    rows_read: int = 0,
    rows_written: int = 0,
    rows_quarantined: int = 0,
    gaps_detected: int = 0,
    gaps_resolved: int = 0,
    detail: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO sync_runs
        (run_id, pipeline_name, mode, started_at, finished_at, status,
         rows_read, rows_written, rows_quarantined, gaps_detected, gaps_resolved, detail_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            run_id,
            pipeline_name,
            mode,
            started_at or _facade().utc_now_iso(),
            finished_at,
            status,
            int(rows_read),
            int(rows_written),
            int(rows_quarantined),
            int(gaps_detected),
            int(gaps_resolved),
            json.dumps(detail or {}, ensure_ascii=False, sort_keys=True),
        ),
    )


def upsert_checkpoint(
    conn: sqlite3.Connection,
    *,
    checkpoint_key: str,
    dataset_key: str,
    cursor_value: str | None,
    completed_items: int,
    total_items: int,
    status: str = "running",
    detail: dict[str, Any] | None = None,
) -> None:
    conn.execute(
        """
        INSERT OR REPLACE INTO sync_checkpoints
        (checkpoint_key, dataset_key, cursor_value, completed_items, total_items, status, updated_at, detail_json)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            checkpoint_key,
            dataset_key,
            cursor_value,
            int(completed_items),
            int(total_items),
            status,
            _facade().utc_now_iso(),
            json.dumps(detail or {}, ensure_ascii=False, sort_keys=True),
        ),
    )


def record_sync_gap(
    conn: sqlite3.Connection,
    *,
    dataset_key: str,
    symbol: str,
    missing_date: str,
    reason: str = "missing_trading_day",
    run_id: str | None = None,
    detail: str = "",
) -> None:
    conn.execute(
        """
        INSERT INTO sync_gaps
        (dataset_key, symbol, missing_date, reason, state, detected_at, run_id, detail)
        VALUES (?, ?, ?, ?, 'open', ?, ?, ?)
        ON CONFLICT(dataset_key, symbol, missing_date) DO UPDATE SET
            reason = excluded.reason,
            state = 'open',
            detected_at = excluded.detected_at,
            run_id = excluded.run_id,
            detail = excluded.detail
        """,
        (dataset_key, symbol, missing_date, reason, _facade().utc_now_iso(), run_id, detail),
    )


def resolve_sync_gap(
    conn: sqlite3.Connection,
    *,
    dataset_key: str,
    symbol: str,
    missing_date: str,
    state: str = "resolved",
    detail: str | None = None,
) -> int:
    cur = conn.execute(
        """
        UPDATE sync_gaps
        SET state = ?, resolved_at = ?, detail = COALESCE(?, detail)
        WHERE dataset_key = ? AND symbol = ? AND missing_date = ? AND state = 'open'
        """,
        (state, _facade().utc_now_iso(), detail, dataset_key, symbol, missing_date),
    )
    return int(cur.rowcount)
