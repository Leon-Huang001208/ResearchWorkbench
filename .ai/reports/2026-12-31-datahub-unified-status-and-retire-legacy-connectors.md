# DataHub Unified Lake Status Wiring & Legacy Connector Retirement (2026-12-31)

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"将 /api/research/data/local-store/{status,datasets/{id}/gaps} 改接直读真实 Option-A 统一数据湖并防护 POST /sync 误建旧目录，同时物理移除已废弃的 core/connectors/、services/market_data_scheduler.py 及 13 个旧单测，收紧 layer-boundaries.json 白名单（6 -> 5），不新增路由、进程或依赖。","diagrams":[]} -->

## Scope & Structure Decision

- **group**: `datahub`
- **structure**: `unchanged`
- **Changes**:
  1. `app/research_web/local_store/unified_lake_reader.py`: added `unified_lake_status_summary()` and `unified_lake_list_open_gaps()` projecting WorkDisk `research.sqlite3` (`data_catalog`, `sync_watermarks`, `sync_runs`, `sync_gaps`, `raw_originals`, and actual lake/parquet byte usage) into `LocalStoreStatusData` / `LocalStoreGapItem`.
  2. `app/research_web/local_store/routes.py`: wired `GET /api/research/data/local-store/status` and `GET /api/research/data/local-store/datasets/{dataset_id}/gaps` to serve Option-A Unified Lake when legacy `market-data` is uninitialized; added `409 unified_lake_managed_externally` guard on `POST /sync` when unified lake is active and legacy sync is disabled so no zombie `market-data` directory is created.
  3. Deleted retired pre-DataHub legacy stack: `core/connectors/` (3 files), `services/market_data_scheduler.py`, 13 dead legacy unit test files under `tests/unit/`, and dead startup/shutdown blocks in `app/api/main.py`; tightened `docs/architecture/research-web/layer-boundaries.json` (`core_legacy_ratchet` 6 -> 5).
  4. Retained `app/research_web/local_store/{ingestors,sync_engine}.py` strictly as opt-in test/compat fixtures (never instantiated in production `8088` unless `RWB_LOCAL_DATA_SYNC_ENABLED=1`) to preserve 52 existing security/PIT/concurrency tests in `test_local_store_*`.

## Verification (Mac mini / macOS)

- `ruff check`, `black --check`, `isort --check-only`, `scripts/check_layer_boundaries.py`, `node .agents/project-constraints.mjs`, `node scripts/check_documentation_governance.mjs`, `python scripts/check_doc_health.py --enforce-ratchet`, `python scripts/generate_py_file_index.py --check`.
- Targeted pytest across `test_v2_lake_dq_and_readthrough.py`, `test_local_store_{core,integration,acceptance,challenger,sync}.py`, `test_cli_lazy.py`, `test_docker_packaging.py`.
- Live WorkDisk 20.1 GiB status projection check.
- Windows / Linux native & CI remain `NOT_RUN`.
