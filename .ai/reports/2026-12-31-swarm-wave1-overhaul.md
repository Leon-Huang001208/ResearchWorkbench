# Swarm Wave 1 五轨全栈优化集成与结构复核报告（2026-12-31）

## 交付范围与平台声明

- **宿主平台**：macOS（Mac mini 24GB），任务类型：功能开发 / 性能优化 / 架构拆分 / 历史代码退役，以及 macOS 本平台联合验收（不冒充 Windows/Linux 实机或跨平台 CI）。
- **分支与合并基线**：`codex/swarm-wave1-perf-arch-ui-legacy`（基线 `origin/master` `426124069`）。
- **五轨无冲突合流**：
  1. **`lake-perf`**：`research_engine/ingest/{lake_store,export_duckdb_parquet,daily_equity_sync}.py` 实现 DuckDB 原生 SQLite 导出、增量目录刷新、`LakeIngestRun` 结构化记录与并行日频同步，新增离线单测 `tests/unit/test_lake_perf_wave1.py`。
  2. **`datahub-speed`**：`app/research_web/local_store/unified_lake_reader.py` 与 `app/research_web/datahub/{local_readthrough_mixin,probe_mixin,market_session_mixin,weekly_report_mixin,provider_http,host_protocol}.py`、`fingpt_harness/compare_prefetch.py` 落地批量本地湖读穿、状态 TTL 缓存、覆盖摘要与共享 HTTP/协议辅助模块，并同步 `scripts/ci_scope.py` 精确范围。
  3. **`ui-center-perf`**：打磨 `ui_frontend/src/datahub-center/`（`WarehouseModule`、`QualityModule`、`SyncJobsModule`、`model.ts`、`datahub-center.css`），通过 `vite.config.mjs`/`entry.tsx`/`workbench.tsx` 压缩壳层包体，并跨 13 份 `app/research_web/ui/*.css` 系统压降 CSS Token 债务。
  4. **`monolith-refactor`**：拆解三座巨石文件——`research_engine/ops/feishu_cards.py` → `research_engine/ops/cards/`（7 模块）、`app/research_web/pit_cockpit_routes.py` → `pit_cockpit_queries.py` + `pit_cockpit_backtest.py`、`ui_frontend/src/SettingsWorkbench.tsx` → `ui_frontend/src/settings/`（8 模块），保持对外导入与路由行为 100% 兼容。
  5. **`legacy-retire`**：退役已无现役引用的 `connectors/`、`storage/` 与死代码 `data_layer/` 模块及 2 份旧仓储单测，清理 `core/` 适配残留，并同步收紧 `docs/architecture/research-web/layer-boundaries.json` 中的 `core_legacy_ratchet`。

## 治理与索引同步

- 在 `docs/architecture/research-web/architecture-map.json` 的 `research-api` 分组登记 `app/research_web/pit_cockpit_queries.py` 与 `app/research_web/pit_cockpit_backtest.py`。
- 更新 `docs/architecture/research-web/readme-review.json`（`disposition: "unchanged"`）、模块文档（`docs/research-web-ai-qa.md`、`docs/research-web-ui.md`、`docs/architecture/research-web/01-system.md`、`docs/research-web-datahub.md`、`docs/research-web-fingpt-comparison.md`）并重新生成 `docs/generated/py_file_index.md`。

<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"fingpt_harness/compare_prefetch.py 仅新增批量本地湖读穿与缓存复用以加速多标的对比预取，未改变 Harness 编排、路由或安全边界。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"DataHub 中心组件交互优化、Vite 壳层分包瘦身、SettingsWorkbench 拆入 src/settings/ 子模块及 CSS Token 降债均保持既有路由、对外组件契约与单进程静态交付模式不变。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"将 pit_cockpit_routes.py 内部查询与回测实现拆入 pit_cockpit_queries.py 和 pit_cockpit_backtest.py 并在 architecture-map.json 登记，未增删或修改任何对外 HTTP 路由、鉴权或数据契约。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"新增 provider_http.py/host_protocol.py 共享辅助模块并在 UnifiedLakeReader 与各 Mixin 内部引入批量湖读穿、覆盖摘要与状态 TTL 缓存，对外 DataHub API、提供方注册与存储 schema 保持不变。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"仅同步优化 app/research_web/ui/report-workspace.css 中的 CSS Token 样式变量，未变更报告工作流状态机、后端路由或导出契约。","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"仅同步压降 asset-workspace.css、scenarios.css、dossiers.css、styles.css 等工作台样式表的 CSS Token 债务，未改动工作台业务路由、状态模型或 API。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"仅在 scripts/ci_scope.py 中补齐 DataHub 新拆出 mixin/helper 与 compare_prefetch 回归的精确范围映射，未修改任何 GitHub Actions 工作流、分片拓扑、执行器或超时配置。","diagrams":[]} -->
