# Data Layer Phase A Performance Hardening (2026-12-30)

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"在既有 LocalDataReader 与离线 WorkDisk SQLite 边界内启用高性能 PRAGMA、线程本地只读连接复用、主键 JOIN 查重及 DuckDB staging 清理，不新增进程、路由、表或依赖。","diagrams":[]} -->

## Scope & Structure Decision

- **group**: `datahub`
- **structure**: `unchanged`
- **Changes**:
  1. `research_engine/ingest/lake_store.py`: `_apply_sqlite_perf_pragmas` sets `cache_size=-131072` (128 MiB), `mmap_size=2147483648` (2 GiB), `temp_store=MEMORY`, `synchronous=NORMAL` (RW) / `query_only=ON` (RO).
  2. `app/research_web/local_store/reader.py`: thread-local RO connection pool keyed by `(path, st_dev, st_ino)` with inode-swap recovery, `close()` cleanup, and nonexistent legacy `market-data` fast-path.
  3. `research_engine/ingest/index_universe_sync.py`: PK-indexed `JOIN dim_assets` deduplication, exact universe `completed_items`, live-verified `2.8s` CSI cadence, and 35s CLI socket timeout.
  4. `research_engine/ingest/export_duckdb_parquet.py`: unconditional `finally` cleanup for staging DuckDB files on export failure.

## Verification (Mac mini / macOS)

- `ruff check`, `black --check`, `isort --check-only`, `scripts/check_layer_boundaries.py`: PASS (`0` violations).
- Targeted pytest (`test_v2_lake_dq_and_readthrough.py` + `test_local_store_{core,integration,acceptance}.py` + `test_v3_commercial_and_bond_lake.py`): `72 passed, 1 skipped`.
- Live 18 GiB WorkDisk SQLite read benchmark (60 queries): `112.1 ms -> 13.1 ms` (`8.6x` faster raw SQL, `5.16 ms/query` end-to-end with dynamic QFQ & calendar).
- Windows / Linux native & CI remain `NOT_RUN`.
