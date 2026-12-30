# Data Layer Phase B: L0 Shared Kernel & UnifiedLakeReader Split (2026-12-30)

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"将跨 Web/离线引擎重复维护的 WorkDisk 身份、SQLite PRAGMA、来源映射表下沉至纯标准库 L0 内核 core/lake_common.py，并将 LocalDataReader 内部 Option-A 读穿逻辑拆出为 unified_lake_reader.py，保持外部契约、路由、依赖与边界不变。","diagrams":[]} -->
<!-- architecture-review {"group":"dual-runtime","structure":"unchanged","reason":"Dockerfile 同步将纯标准库 core/lake_common.py 加入既有 core/ 拷贝闭包，不新增镜像层、依赖、端口或运行节点。","diagrams":[]} -->

## Scope & Structure Decision

- **group**: `datahub`
- **structure**: `unchanged`
- **Delivered Changes**:
  1. `core/lake_common.py` (new pure-stdlib L0 kernel): single source of truth for `WORKDISK_MOUNT_POINT`, `WORKDISK_APFS_UUID`, `DISKUTIL_BIN`, `DEFAULT_UNIFIED_LAKE_ROOT`, `LAKE_SOURCE_TO_DATAHUB`, `is_under_workdisk`, `safe_float`, `strip_proxies`, `apply_sqlite_perf_pragmas`. Shared cleanly by both `app/research_web/local_store/` and `research_engine/ingest/` (verified zero-pydantic import in WorkDisk minimal `.venv`).
  2. `app/research_web/local_store/unified_lake_reader.py` (extracted from `reader.py`): isolates the active Option-A Unified Research Lake read-through engine (`UnifiedLakeReaderMixin`, thread-local RO connection pool, dynamic QFQ/HFQ, bars & non-bar read-through) from legacy partitioned `market-data` store code. `reader.py` shrinks from 3,159 lines to 1,461 lines while preserving 100% public/test compatibility re-exports.
  3. Wired `research_engine/ingest/{lake_store,index_universe_sync}.py` and `app/research_web/local_store/workdisk.py` to consume `core/lake_common.py`.

## Verified Pre-DataHub Legacy Stack Audit (Read-Only Inventory)

All items below remain quarantined under `L_legacy_frozen` / `core_legacy_ratchet` in `docs/architecture/research-web/layer-boundaries.json` and are NOT destructively deleted without explicit removal authorization (because dedicated legacy unit tests still cover them):

| Legacy Area | Files / Size | Active Prod References | Test Coverage | Recommendation |
| :--- | :--- | :--- | :--- | :--- |
| `core/connectors/` | 3 files (1,637 lines) | `services/market_data_scheduler.py` only | 12 files under `tests/unit/test_connectors/` + `test_cli_lazy.py` | Candidate for dedicated destructive retirement PR once legacy API scheduler is retired |
| `services/market_data_scheduler.py` | 571 lines | `app/api/main.py` (legacy API entrypoint, not `app/research_web/main.py`) | `tests/unit/test_market_data_scheduler_index_structure.py` | Retire together with `core/connectors/` |
| `app/research_web/local_store/{ingestors,sync_engine}.py` | 2 files (4,743 lines) | `app/cli/commands/local_data.py`, `local_store/routes.py`, `service.py` (targets nonexistent `/Volumes/WorkDisk/Data/RWB/market-data`) | 4 files (`test_local_store_{acceptance,challenger,integration,sync}.py`) | Short-circuited at runtime in `LocalDataReader._store_ready()`; retire in dedicated PR if `/api/research/data/local-store/sync` and `rwb local-data` are deprecated |
| `services/crawl_scheduler.py` & `crawl_orchestrator.py` | 1,722 lines | `app/api/main.py`, `app/api/routes/{scheduler,system}.py`, `app/cli/commands/ingest.py`, `services/resource_monitor_service.py` | 2 unit tests | Keep frozen unless legacy `app/api/` crawl subsystem is retired |

## Verification (Mac mini / macOS)

- `ruff check`, `black --check`, `isort --check-only`, `scripts/check_layer_boundaries.py`, `project-constraints.mjs`, `check_documentation_governance.mjs`, `check_doc_health.py --enforce-ratchet`, `generate_py_file_index.py --check`.
- Targeted pytest across `test_v2_lake_dq_and_readthrough.py`, `test_local_store_{core,integration,acceptance,challenger,sync}.py`, `test_v3_commercial_and_bond_lake.py`, `test_backfill_qdii_etf_adjustments.py`.
- WorkDisk minimal `.venv` zero-pydantic import check for `core.lake_common` and `research_engine.ingest.*`.
- Windows / Linux native & CI remain `NOT_RUN`.
