"""PIT-enforced unified Option-A research warehouse (SQLite WAL + ZSTD Parquet + DuckDB).

Design guarantees (Track A / M1 · V2-0.1):
- Canonical symbol normalization across A-shares (SH/SZ/BJ), HK, US, Shenwan indices (.SI), and futures (.FUT).
- Strict physical separation of raw unadjusted daily bars (`bars_daily_raw`) and standalone adjustment factors
  (`adjustment_factors`), with deterministic dynamic forward (`qfq`) and backward (`hfq`) adjustment computation.
- Tiered K-line layout: `bars_daily_raw` holds full-market full-history daily bars; `bars_minute_raw` serves
  near-window on-demand hot caching and watchlist incremental updates only.
- 19 core standard entity tables (+ 6 extended macro/quant domain tables aligned with DataHub 10 domains / 47 tools),
  6 governance tables (`data_catalog`, `sync_runs`, `sync_watermarks`, `sync_checkpoints`, `sync_gaps`,
  `raw_originals`), 1 DQ quarantine table (`dq_quarantine`), plus Gold empirical tables.
- Non-market fact tables enforce `business_date + available_at + pit_basis` aligned with the 5-tier PIT taxonomy.
- Backward-compatible legacy views (`stock_daily_bars`, `stock_universe`, `index_daily_bars`, `dragon_tiger_pit`,
  `financials_pit`, `holder_count_pit`) can be materialized on top of the standard tables so existing read-only
  consumers keep working with zero disruption.
- WorkDisk APFS UUID verification & POSIX flock guard + atomic staging-verify-swap publication with rollback snapshot.

Implementations live in `research_engine.ingest.lake_store_parts` (strictly zero-`pydantic` and
zero-`app.research_web`) and resolve sibling symbols through `_facade()` for monkeypatch parity.
"""

from __future__ import annotations

import logging

from core.lake_common import (
    DISKUTIL_BIN,
    WORKDISK_APFS_UUID,
    WORKDISK_MOUNT_POINT,
    apply_sqlite_perf_pragmas,
    is_under_workdisk,
)
from core.symbols import classify_a_share_board, normalize_canonical_symbol
from research_engine import DB_PATH, KNOWLEDGE_DB_PATH, LAKE_ROOT

from .lake_store_parts import (
    _LAKE_THREAD_LOCKS,
    _LAKE_THREAD_LOCKS_GUARD,
    DATA_CATALOG_SEED,
    DQ_TABLES,
    EXTENDED_ENTITY_TABLES,
    GOLD_TABLES,
    GOVERNANCE_TABLES,
    KNOWLEDGE_SCHEMA,
    LEGACY_COMPAT_VIEW_NAMES,
    LEGACY_COMPAT_VIEWS_SQL,
    RESEARCH_SCHEMA,
    STANDARD_ENTITY_TABLES,
    UNIFIED_STANDARD_SCHEMA,
    VALID_PIT_BASES,
    LakeIngestRun,
    _apply_sqlite_perf_pragmas,
    _column_is_leading_indexed,
    _ensure_column,
    _get_lake_thread_lock,
    _is_finite_number,
    _is_under_workdisk,
    _query_table_date_bounds,
    _table_exists_as_table,
    apply_dynamic_adjustment,
    atomic_swap_database,
    connect_knowledge,
    connect_research,
    ensure_databases,
    lake_write_lock,
    read_index_bars,
    read_stock_bars,
    read_trading_calendar,
    record_sync_gap,
    record_sync_run,
    refresh_data_catalog_stats,
    refresh_legacy_compat_views,
    register_raw_original,
    resolve_sync_gap,
    seed_data_catalog,
    update_watermark,
    upsert_checkpoint,
    upsert_many,
    utc_now_iso,
    validate_pit_basis,
    verify_workdisk_identity,
)

log = logging.getLogger(__name__)

__all__ = [
    "DATA_CATALOG_SEED",
    "DB_PATH",
    "DISKUTIL_BIN",
    "DQ_TABLES",
    "EXTENDED_ENTITY_TABLES",
    "GOLD_TABLES",
    "GOVERNANCE_TABLES",
    "KNOWLEDGE_DB_PATH",
    "KNOWLEDGE_SCHEMA",
    "LAKE_ROOT",
    "LEGACY_COMPAT_VIEWS_SQL",
    "LEGACY_COMPAT_VIEW_NAMES",
    "RESEARCH_SCHEMA",
    "STANDARD_ENTITY_TABLES",
    "UNIFIED_STANDARD_SCHEMA",
    "VALID_PIT_BASES",
    "WORKDISK_APFS_UUID",
    "WORKDISK_MOUNT_POINT",
    "_LAKE_THREAD_LOCKS",
    "_LAKE_THREAD_LOCKS_GUARD",
    "LakeIngestRun",
    "_apply_sqlite_perf_pragmas",
    "_column_is_leading_indexed",
    "_ensure_column",
    "_get_lake_thread_lock",
    "_is_finite_number",
    "_is_under_workdisk",
    "_query_table_date_bounds",
    "_table_exists_as_table",
    "apply_dynamic_adjustment",
    "apply_sqlite_perf_pragmas",
    "atomic_swap_database",
    "classify_a_share_board",
    "connect_knowledge",
    "connect_research",
    "ensure_databases",
    "is_under_workdisk",
    "lake_write_lock",
    "log",
    "normalize_canonical_symbol",
    "read_index_bars",
    "read_stock_bars",
    "read_trading_calendar",
    "record_sync_gap",
    "record_sync_run",
    "refresh_data_catalog_stats",
    "refresh_legacy_compat_views",
    "register_raw_original",
    "resolve_sync_gap",
    "seed_data_catalog",
    "update_watermark",
    "upsert_checkpoint",
    "upsert_many",
    "utc_now_iso",
    "validate_pit_basis",
    "verify_workdisk_identity",
]
