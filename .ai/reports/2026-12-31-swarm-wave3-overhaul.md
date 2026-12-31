# Swarm Wave 3 六轨全栈重构与性能攻坚集成报告（2026-12-31）

## 交付范围与平台声明

- **宿主平台**：macOS（Mac mini 24GB），任务类型：功能重构 / 性能优化 / 架构拆分 / 历史遗留清零，以及 macOS 本平台联合验收（不冒充 Windows/Linux 实机或跨平台 CI）。
- **分支与合并基线**：`codex/swarm-wave3-overhaul`（基线 `origin/master`，已合入 Wave 2 PR #690 `3a863cf03`）。
- **六轨无冲突合流（324 文件，0 跨轨冲突）**：
  1. **`w3-fe-perf-css`（Track A）**：细化 Vite chunk 分包（`shell.js` ~204 KiB，21+ 按需 chunk，最大 chunk ≤ 400 KiB），增加侧栏悬浮预取与 hashed chunk `immutable` 缓存，彻底清零 `LegacyMarkup`（`tsxLegacyHostTotal=0`），并将 CSS `barePx` 债务压降至 `477/477`（`bareColor=0/0`）。
  2. **`w3-fe-megafiles`（Track B）**：拆分前端五大巨石文件（`FinGPTTerminal` → `src/fingpt/terminal/`、`IntelLegacyWorkspace` → `src/intel/legacy/`、`ResearchIntelWorkspace` → `src/intel/research/`、`reports/api` → `src/reports/api/`、`MarketOverviewView` → `src/market/overview/`），并优化 Warehouse 预览抽屉与快速搜索体验。
  3. **`w3-lake-perf`（Track C）**：拆分 `local_store/lake_reader/` 与 `local_store/ingest_parts/`，接入 DuckDB 查询加速、元数据 single-flight 缓存及增量 Parquet 导出，并修正 knowledge SQLite WAL checkpoint 内容签名校验。
  4. **`w3-provider-http`（Track D）**：将 Top-5 HTTP DataHub Provider 迁移至统一 `provider_http`，接线 `bridge_protocol`，并引入事件循环安全的 `AsyncClient` 复用池。
  5. **`w3-backend-arch`（Track E）**：拆分后端七大巨石模块（`multiuser/gateway_parts/`、`service_manager_parts/`、`strategy_parts/`、`insights_parts/`、`discovery/news_parts/`、`fingpt_harness/export_parts/` 等），实现 `service_manager` 懒加载、gateway hashed chunk `immutable` 缓存及 `ci_scope` 精确范围扩展。
  6. **`w3-legacy-zero`（Track F）**：将 Wind 与知丘客户端迁入 `app/research_web/datahub/wind_client/` 与 `zhiqiu_client/`，清零 `web_data_layer_ratchet`（`0/0`）与 `core_legacy_ratchet`（`0/0`），退役遗留 `data_layer/`、`app/api/`、`services/`、`workers/`、`scripts/` 旧脚本及零引用依赖（`zeroImportDeclared=[]`）。

## 治理、契约与索引同步

- 在 `docs/architecture/research-web/architecture-map.json` 登记新增子包 `app/research_web/service_manager_parts/`、`app/research_web/insights_parts/`、`app/research_web/strategy_parts/`，并将 103 项私网网关 API 条目的 `source` 同步至对应的 `app/research_web/multiuser/gateway_parts/*.py`（路由总数与边界保持严格 1:1 不变）。
- 扩展 `scripts/check_research_architecture.mjs` 使其识别经 `gateway.py` 显式导入并注册的 `gateway_parts/*_routes.py` 路由模块与 `gateway_parts/proxy_routes.py` 条件代理契约，继续拒绝未挂载模块与动态路径漂移。
- 修正 `docs/DATA_SOURCES.md` 中知丘客户端与 Facade 相对链接，并同步 `docs/architecture/research-web/readme-review.json`、各组模块文档、API Atlas、文档中心产物与 `docs/generated/py_file_index.md`。

<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"将 fingpt_harness 导出逻辑拆分为 export_parts/ 并保持原有导出接口与 Harness 编排边界不变，未改变安全或路由契约。","diagrams":[]} -->
<!-- architecture-review {"group":"dual-runtime","structure":"unchanged","reason":"仅同步多 chunk 壳层资产不可变缓存头及退役零引用旧依赖，保持安装入口、单进程 8088 拓扑、Docker 阶段与安全边界不变。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"细粒度 Vite 分包、悬浮预取、清零 LegacyMarkup、barePx 压降至 477 及五大 TS/TSX 巨石拆分均保持既有页面路由与静态交付模型不变。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"将 service_manager 拆分为 service_manager_parts/ 并接入懒加载，保持原有公开入口、单进程 FastAPI 拓扑与鉴权边界不变。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"拆分 lake_reader/ 与 ingest_parts/、统一 Top-5 HTTP provider_http 复用池并迁入 wind_client/ 与 zhiqiu_client/，未变更 DataHub 拓扑或凭据隔离边界。","diagrams":[]} -->
<!-- architecture-review {"group":"local-integrations","structure":"unchanged","reason":"仅随 Wind 客户端迁入 datahub/wind_client/ 同步内部导入路径，不改变本机集成探测与执行边界。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"扩展 scripts/ci_scope.py 覆盖 Wave 3 新子包并清理退役遗留单测，保持四路分片、Project Constraints 与平台验收边界不变。","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"将 gateway.py 拆分为 gateway_parts/ 子模块并增加 hashed chunk 不可变缓存，103 条网关路由、鉴权、配额与代理隔离契约完全 1:1 保持不变。","diagrams":[]} -->
<!-- architecture-review {"group":"discovery","structure":"unchanged","reason":"将 research_insights 与 news_center 拆分为 insights_parts/ 与 discovery/news_parts/，对外接口与数据源契约保持不变。","diagrams":[]} -->
<!-- architecture-review {"group":"strategy-validation","structure":"unchanged","reason":"将 strategy_experiments 拆分为 strategy_parts/ 并保持原有策略实验存储、鉴权与评测接口不变。","diagrams":[]} -->
<!-- architecture-review {"group":"documentation","structure":"unchanged","reason":"扩展 check_research_architecture.mjs 识别 gateway.py 显式注册的 gateway_parts 子模块与条件代理契约，保持零未挂载路由与严格契约校验不变。","diagrams":[]} -->
