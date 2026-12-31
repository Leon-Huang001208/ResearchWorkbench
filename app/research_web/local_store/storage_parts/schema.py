"""SQLite DDL schemas, column metadata, and tuned connection helpers for LocalDataStore."""

from __future__ import annotations

import os
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from core.lake_common import apply_sqlite_perf_pragmas
from core.observability import get_logger

from ..models import LocalStoreError

log = get_logger(__name__)

DEFAULT_RO_CACHE_KB: int = 65536
DEFAULT_RO_MMAP_BYTES: int = 256 * 1024 * 1024

_CATALOG_DDL = """
CREATE TABLE IF NOT EXISTS datasets (
    dataset_id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    cadence TEXT NOT NULL,
    default_source TEXT NOT NULL,
    adjustment TEXT NOT NULL,
    frequency TEXT NOT NULL,
    units_json TEXT NOT NULL,
    basis TEXT NOT NULL,
    partition_strategy TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_watermarks (
    dataset_id TEXT NOT NULL,
    scope_key TEXT NOT NULL,
    source TEXT NOT NULL,
    watermark_date TEXT,
    watermark_ts TEXT,
    coverage_start TEXT,
    coverage_end TEXT,
    record_count INTEGER NOT NULL DEFAULT 0,
    last_run_id TEXT,
    last_status TEXT NOT NULL,
    last_error_code TEXT,
    last_error_message TEXT,
    last_success_at TEXT,
    last_attempt_at TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (dataset_id, scope_key, source)
);

CREATE TABLE IF NOT EXISTS sync_runs (
    run_id TEXT PRIMARY KEY,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    mode TEXT NOT NULL,
    datasets_attempted INTEGER NOT NULL DEFAULT 0,
    datasets_succeeded INTEGER NOT NULL DEFAULT 0,
    datasets_degraded INTEGER NOT NULL DEFAULT 0,
    datasets_skipped INTEGER NOT NULL DEFAULT 0,
    records_inserted INTEGER NOT NULL DEFAULT 0,
    records_updated INTEGER NOT NULL DEFAULT 0,
    records_unchanged INTEGER NOT NULL DEFAULT 0,
    summary_json TEXT NOT NULL,
    error_code TEXT,
    error_message TEXT
);
CREATE INDEX IF NOT EXISTS idx_sync_runs_started
    ON sync_runs (started_at DESC);

CREATE TABLE IF NOT EXISTS sync_checkpoints (
    checkpoint_key TEXT PRIMARY KEY,
    run_id TEXT NOT NULL,
    dataset_id TEXT NOT NULL,
    source TEXT NOT NULL,
    cursor_json TEXT NOT NULL,
    status TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_gaps (
    dataset_id TEXT NOT NULL,
    scope_key TEXT NOT NULL,
    missing_date TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT '*',
    state TEXT NOT NULL,
    detected_at TEXT NOT NULL,
    resolved_at TEXT,
    detail TEXT,
    PRIMARY KEY (dataset_id, scope_key, missing_date, source)
);
CREATE INDEX IF NOT EXISTS idx_sync_gaps_ds_state_date
    ON sync_gaps (dataset_id, state, missing_date, scope_key);
CREATE INDEX IF NOT EXISTS idx_sync_gaps_state
    ON sync_gaps (state);

CREATE TABLE IF NOT EXISTS raw_originals (
    raw_hash TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    compression TEXT NOT NULL DEFAULT 'zlib',
    raw_bytes INTEGER NOT NULL,
    compressed_bytes INTEGER NOT NULL,
    rel_path TEXT NOT NULL,
    created_at TEXT NOT NULL
);
"""

_AUDIT_COLUMNS = """
    source TEXT NOT NULL,
    upstream_id TEXT NOT NULL,
    units_json TEXT NOT NULL,
    basis TEXT NOT NULL,
    available_at TEXT,
    ingested_at TEXT NOT NULL,
    raw_hash TEXT NOT NULL,
    record_hash TEXT NOT NULL,
    historical_pit_verified INTEGER NOT NULL DEFAULT 0
"""

_PARTITION_DDL: dict[str, str] = {
    "bars_daily": f"""
        CREATE TABLE IF NOT EXISTS bars_daily (
            dataset_id TEXT NOT NULL,
            symbol TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            adjustment TEXT NOT NULL,
            asset_type TEXT NOT NULL,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            volume REAL,
            amount REAL,
            turnover_rate_pct REAL,
            extra_json TEXT NOT NULL DEFAULT '{{}}',
            {_AUDIT_COLUMNS},
            PRIMARY KEY (dataset_id, symbol, trade_date, adjustment, source)
        );
        CREATE INDEX IF NOT EXISTS idx_bars_daily_ds_date
            ON bars_daily (dataset_id, trade_date, symbol);
    """,
    "adjustment_factors": f"""
        CREATE TABLE IF NOT EXISTS adjustment_factors (
            dataset_id TEXT NOT NULL,
            symbol TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            factor_contract TEXT NOT NULL,
            listing_date TEXT,
            factor REAL NOT NULL,
            definition_sha256 TEXT NOT NULL,
            extra_json TEXT NOT NULL DEFAULT '{{}}',
            {_AUDIT_COLUMNS},
            PRIMARY KEY (symbol, trade_date, factor_contract, source)
        );
        CREATE INDEX IF NOT EXISTS idx_adj_factors_ds_date
            ON adjustment_factors (dataset_id, trade_date, symbol);
        CREATE INDEX IF NOT EXISTS idx_adj_factors_ds_sym_date
            ON adjustment_factors (dataset_id, symbol, trade_date);
    """,
    "bars_minute": f"""
        CREATE TABLE IF NOT EXISTS bars_minute (
            dataset_id TEXT NOT NULL,
            symbol TEXT NOT NULL,
            bar_ts TEXT NOT NULL,
            cycle TEXT NOT NULL,
            adjustment TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            open REAL,
            high REAL,
            low REAL,
            close REAL,
            volume REAL,
            amount REAL,
            vwap REAL,
            quality_flags_json TEXT NOT NULL DEFAULT '{{}}',
            {_AUDIT_COLUMNS},
            PRIMARY KEY (dataset_id, symbol, bar_ts, cycle, adjustment, source)
        );
        CREATE INDEX IF NOT EXISTS idx_bars_minute_ds_date
            ON bars_minute (dataset_id, trade_date, symbol, bar_ts);
        CREATE INDEX IF NOT EXISTS idx_bars_minute_ds_sym_date
            ON bars_minute (dataset_id, symbol, trade_date, bar_ts);
    """,
    "market_snapshots": f"""
        CREATE TABLE IF NOT EXISTS market_snapshots (
            dataset_id TEXT NOT NULL,
            snapshot_key TEXT NOT NULL,
            business_date TEXT NOT NULL,
            item_key TEXT NOT NULL,
            snapshot_id TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            {_AUDIT_COLUMNS},
            PRIMARY KEY (dataset_id, snapshot_key, business_date, item_key, source)
        );
        CREATE INDEX IF NOT EXISTS idx_market_snapshots_ds_date
            ON market_snapshots (dataset_id, business_date, snapshot_key);
    """,
    "trading_calendar": f"""
        CREATE TABLE IF NOT EXISTS trading_calendar (
            dataset_id TEXT NOT NULL,
            market TEXT NOT NULL,
            trade_date TEXT NOT NULL,
            is_trading_day INTEGER NOT NULL,
            {_AUDIT_COLUMNS},
            PRIMARY KEY (market, trade_date, source)
        );
        CREATE INDEX IF NOT EXISTS idx_trading_calendar_ds_date
            ON trading_calendar (dataset_id, trade_date, market);
        CREATE INDEX IF NOT EXISTS idx_trading_calendar_ds_mkt_date
            ON trading_calendar (dataset_id, market, trade_date);
    """,
    "financial_records": f"""
        CREATE TABLE IF NOT EXISTS financial_records (
            dataset_id TEXT NOT NULL,
            symbol TEXT NOT NULL,
            report_period TEXT NOT NULL,
            statement TEXT NOT NULL,
            metric TEXT NOT NULL,
            business_date TEXT NOT NULL,
            value_text TEXT,
            value_num REAL,
            currency TEXT,
            scale TEXT,
            accounting_standard TEXT,
            consolidation TEXT,
            pub_date TEXT,
            payload_json TEXT NOT NULL DEFAULT '{{}}',
            {_AUDIT_COLUMNS},
            PRIMARY KEY (dataset_id, symbol, report_period, statement, metric, source)
        );
        CREATE INDEX IF NOT EXISTS idx_financial_records_ds_date
            ON financial_records (dataset_id, business_date, symbol);
        CREATE INDEX IF NOT EXISTS idx_financial_records_ds_sym_date
            ON financial_records (dataset_id, symbol, business_date);
    """,
    "fund_records": f"""
        CREATE TABLE IF NOT EXISTS fund_records (
            dataset_id TEXT NOT NULL,
            fund_code TEXT NOT NULL,
            record_type TEXT NOT NULL,
            business_date TEXT NOT NULL,
            item_key TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            {_AUDIT_COLUMNS},
            PRIMARY KEY (dataset_id, fund_code, record_type, business_date, item_key, source)
        );
        CREATE INDEX IF NOT EXISTS idx_fund_records_ds_date
            ON fund_records (dataset_id, business_date, fund_code);
        CREATE INDEX IF NOT EXISTS idx_fund_records_ds_fund_date
            ON fund_records (dataset_id, fund_code, business_date);
    """,
    "macro_series": f"""
        CREATE TABLE IF NOT EXISTS macro_series (
            dataset_id TEXT NOT NULL,
            series_key TEXT NOT NULL,
            reference_period TEXT NOT NULL,
            release_version TEXT NOT NULL,
            business_date TEXT NOT NULL,
            value_num REAL,
            value_text TEXT,
            frequency TEXT,
            aggregation TEXT,
            price_basis TEXT,
            payload_json TEXT NOT NULL DEFAULT '{{}}',
            {_AUDIT_COLUMNS},
            PRIMARY KEY (dataset_id, series_key, reference_period, release_version, source)
        );
        CREATE INDEX IF NOT EXISTS idx_macro_series_ds_key_date
            ON macro_series (dataset_id, series_key, business_date);
    """,
    "text_items": f"""
        CREATE TABLE IF NOT EXISTS text_items (
            dataset_id TEXT NOT NULL,
            item_id TEXT NOT NULL,
            category TEXT NOT NULL,
            symbol TEXT,
            title TEXT NOT NULL,
            publisher TEXT,
            url TEXT,
            business_date TEXT NOT NULL,
            published_at TEXT,
            content_hash TEXT NOT NULL,
            summary TEXT,
            body_zlib BLOB,
            metadata_json TEXT NOT NULL DEFAULT '{{}}',
            {_AUDIT_COLUMNS},
            PRIMARY KEY (dataset_id, item_id, source)
        );
        CREATE INDEX IF NOT EXISTS idx_text_items_ds_date
            ON text_items (dataset_id, business_date, symbol);
        CREATE INDEX IF NOT EXISTS idx_text_items_ds_sym_date
            ON text_items (dataset_id, symbol, business_date);
    """,
}

_TABLE_PK_COLS: dict[str, tuple[str, ...]] = {
    "bars_daily": ("dataset_id", "symbol", "trade_date", "adjustment", "source"),
    "adjustment_factors": ("symbol", "trade_date", "factor_contract", "source"),
    "bars_minute": ("dataset_id", "symbol", "bar_ts", "cycle", "adjustment", "source"),
    "market_snapshots": ("dataset_id", "snapshot_key", "business_date", "item_key", "source"),
    "trading_calendar": ("market", "trade_date", "source"),
    "financial_records": ("dataset_id", "symbol", "report_period", "statement", "metric", "source"),
    "fund_records": (
        "dataset_id",
        "fund_code",
        "record_type",
        "business_date",
        "item_key",
        "source",
    ),
    "macro_series": ("dataset_id", "series_key", "reference_period", "release_version", "source"),
    "text_items": ("dataset_id", "item_id", "source"),
}

_TABLE_DATE_COL: dict[str, str] = {
    "bars_daily": "trade_date",
    "adjustment_factors": "trade_date",
    "bars_minute": "trade_date",
    "market_snapshots": "business_date",
    "trading_calendar": "trade_date",
    "financial_records": "business_date",
    "fund_records": "business_date",
    "macro_series": "business_date",
    "text_items": "business_date",
}

_TABLE_SCOPE_COL: dict[str, str] = {
    "bars_daily": "symbol",
    "adjustment_factors": "symbol",
    "bars_minute": "symbol",
    "market_snapshots": "snapshot_key",
    "trading_calendar": "market",
    "financial_records": "symbol",
    "fund_records": "fund_code",
    "macro_series": "series_key",
    "text_items": "symbol",
}

_TABLE_ALL_COLS: dict[str, tuple[str, ...]] = {
    "bars_daily": (
        "dataset_id",
        "symbol",
        "trade_date",
        "adjustment",
        "asset_type",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "amount",
        "turnover_rate_pct",
        "extra_json",
        "source",
        "upstream_id",
        "units_json",
        "basis",
        "available_at",
        "ingested_at",
        "raw_hash",
        "record_hash",
        "historical_pit_verified",
    ),
    "adjustment_factors": (
        "dataset_id",
        "symbol",
        "trade_date",
        "factor_contract",
        "listing_date",
        "factor",
        "definition_sha256",
        "extra_json",
        "source",
        "upstream_id",
        "units_json",
        "basis",
        "available_at",
        "ingested_at",
        "raw_hash",
        "record_hash",
        "historical_pit_verified",
    ),
    "bars_minute": (
        "dataset_id",
        "symbol",
        "bar_ts",
        "cycle",
        "adjustment",
        "trade_date",
        "open",
        "high",
        "low",
        "close",
        "volume",
        "amount",
        "vwap",
        "quality_flags_json",
        "source",
        "upstream_id",
        "units_json",
        "basis",
        "available_at",
        "ingested_at",
        "raw_hash",
        "record_hash",
        "historical_pit_verified",
    ),
    "market_snapshots": (
        "dataset_id",
        "snapshot_key",
        "business_date",
        "item_key",
        "snapshot_id",
        "payload_json",
        "source",
        "upstream_id",
        "units_json",
        "basis",
        "available_at",
        "ingested_at",
        "raw_hash",
        "record_hash",
        "historical_pit_verified",
    ),
    "trading_calendar": (
        "dataset_id",
        "market",
        "trade_date",
        "is_trading_day",
        "source",
        "upstream_id",
        "units_json",
        "basis",
        "available_at",
        "ingested_at",
        "raw_hash",
        "record_hash",
        "historical_pit_verified",
    ),
    "financial_records": (
        "dataset_id",
        "symbol",
        "report_period",
        "statement",
        "metric",
        "business_date",
        "value_text",
        "value_num",
        "currency",
        "scale",
        "accounting_standard",
        "consolidation",
        "pub_date",
        "payload_json",
        "source",
        "upstream_id",
        "units_json",
        "basis",
        "available_at",
        "ingested_at",
        "raw_hash",
        "record_hash",
        "historical_pit_verified",
    ),
    "fund_records": (
        "dataset_id",
        "fund_code",
        "record_type",
        "business_date",
        "item_key",
        "payload_json",
        "source",
        "upstream_id",
        "units_json",
        "basis",
        "available_at",
        "ingested_at",
        "raw_hash",
        "record_hash",
        "historical_pit_verified",
    ),
    "macro_series": (
        "dataset_id",
        "series_key",
        "reference_period",
        "release_version",
        "business_date",
        "value_num",
        "value_text",
        "frequency",
        "aggregation",
        "price_basis",
        "payload_json",
        "source",
        "upstream_id",
        "units_json",
        "basis",
        "available_at",
        "ingested_at",
        "raw_hash",
        "record_hash",
        "historical_pit_verified",
    ),
    "text_items": (
        "dataset_id",
        "item_id",
        "category",
        "symbol",
        "title",
        "publisher",
        "url",
        "business_date",
        "published_at",
        "content_hash",
        "summary",
        "body_zlib",
        "metadata_json",
        "source",
        "upstream_id",
        "units_json",
        "basis",
        "available_at",
        "ingested_at",
        "raw_hash",
        "record_hash",
        "historical_pit_verified",
    ),
}


def _utc_now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _atomic_write_bytes(target: Path, data: bytes, temp_path: Path) -> None:
    if target.is_symlink():
        raise LocalStoreError("aborted_workdisk", f"symlink_not_allowed:{target}")
    if temp_path.is_symlink():
        raise LocalStoreError("aborted_workdisk", f"symlink_not_allowed:{temp_path}")
    temp_path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(temp_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | os.O_NOFOLLOW, 0o600)
    try:
        view = memoryview(data)
        written = 0
        while written < len(view):
            written += os.write(fd, view[written:])
        os.fsync(fd)
    except Exception:
        os.close(fd)
        if temp_path.exists():
            temp_path.unlink(missing_ok=True)
        raise
    os.close(fd)
    os.replace(temp_path, target)


def _dir_size_bytes(directory: Path) -> int:
    if not directory.exists() or directory.is_symlink():
        return 0
    total = 0
    stack = [directory]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(Path(entry.path))
                    elif entry.is_file(follow_symlinks=False):
                        total += entry.stat(follow_symlinks=False).st_size
        except OSError:
            continue
    return total


def _open_rw_sqlite(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), isolation_level=None, timeout=10.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=FULL")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


@contextmanager
def _open_ro_sqlite(path: Path) -> Iterator[sqlite3.Connection]:
    """Open a tuned read-only SQLite connection (`mmap_size`, `cache_size`, `temp_store=MEMORY`)."""
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        apply_sqlite_perf_pragmas(
            conn,
            readonly=True,
            cache_kb_env="RWB_SQLITE_RO_CACHE_KB",
            mmap_bytes_env="RWB_SQLITE_RO_MMAP_BYTES",
            default_cache_kb=DEFAULT_RO_CACHE_KB,
            default_mmap_bytes=DEFAULT_RO_MMAP_BYTES,
        )
        yield conn
    finally:
        conn.close()
