# Swarm Wave 2 六轨全栈升级集成与结构复核报告（2026-12-31）

## 交付范围与平台声明

- **宿主平台**：macOS（Mac mini 24GB），任务类型：功能开发 / 性能优化 / 架构拆分 / 历史代码退役，以及 macOS 本平台联合验收（不冒充 Windows/Linux 实机或跨平台 CI）。
- **分支与合并基线**：`codex/swarm-wave2-overhaul`（基线 `origin/master` `e66d76901`，已含 Wave 1 PR #688）。
- **六轨无冲突合流**：
  1. **`w2-shell-lazy`**：`app/research_web/shell_assets.py`、`ui_frontend/vite.config.mjs` 与 `entry.tsx` 启用 `React.lazy` 工作区代码分割（`shell.js` 压缩至 ~231 KiB，11 个按需 chunk 落入 `shell-dist/chunks/*.js` 并随 wheel 打包校验），解析 4 项未定义 CSS 变量并将全站 `bareColor` Token 债务清零（`0/0`）。
  2. **`w2-lake-duckdb`**：将 `research_engine/ops/briefs` 与 `diagnosis` 拆分为模块化子包并接入 DuckDB 加速（忽略 0 字节 WAL 文件 mtime）、贯通 `LakeIngestRun`、`dim_assets` 搜索缓存，以及只读受限表预览端点 `GET /api/research/data/local-store/datasets/{dataset_id}/preview`。
  3. **`w2-backend-split`**：拆解 `app/research_web/datahub/task_contracts.py`（`contract_domains/` 6 模块）与 `fingpt_harness/compare_prefetch.py`（`compare_metrics.py`、`compare_targets.py`），统一 provider HTTP 调用、引入 `bridge_protocol.py` 并新增只读 `GET /api/research/data/registry`。
  4. **`w2-fe-splits`**：拆解四大前端巨石组件（`SkillsWorkspace` → `src/skills/`、`FinGPTResearchPanel` → `src/fingpt/panel/`、`AssetWorkspace` → `src/assets/`、`types.ts` → `src/types/`），补充 FinGPT 面板窗口化与 DataHub Warehouse 10 行只读预览抽屉。
  5. **`w2-legacy-purge`**：将 iFinD 客户端迁入 `app/research_web/datahub/ifind_client/`，清零 `core_legacy_ratchet`（`0/0`），退役 ~180k 行历史遗留代码与 6 份失效旧单测，并同步依赖卫生基线。
  6. **`w2-ci-speed`**：拆分 `app/research_web/service.py` → `service_capabilities.py` + `service_lifecycle.py`，优化 pytest 夹具与日志开销，扩展 `scripts/ci_scope.py` 并为受管构建缓存 `node_modules`。

## 治理、契约与索引同步

- 在 `docs/architecture/research-web/architecture-map.json` 中登记 `app/research_web/service_capabilities.py`、`app/research_web/service_lifecycle.py` 以及两项新增只读端点 `GET /api/research/data/registry` 与 `GET /api/research/data/local-store/datasets/{dataset_id}/preview`。
- 同步 `docs/architecture/research-web/readme-review.json`（`disposition: "unchanged"`）、模块文档（`docs/research-web-ai-qa.md`、`docs/research-web-installation.md`、`docs/research-web-ui.md`、`docs/architecture/research-web/01-system.md`、`docs/architecture/research-web/04-api.md`、`docs/research-web-datahub.md`、`docs/research-web-fingpt-comparison.md`）、`scripts/ci_scope.py`、`docs/generated/py_file_index.md` 与文档中心生成产物。

<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"将 fingpt_harness/compare_prefetch.py 拆分为 compare_targets.py 与 compare_metrics.py 并保留原入口与导出，未变更 Harness 编排、路由或安全边界。","diagrams":[]} -->
<!-- architecture-review {"group":"dual-runtime","structure":"unchanged","reason":"新增 shell-dist/chunks/*.js 打包校验并在 deploy.py 复用只读缓存 node_modules，保持既有安装入口、单进程 8088 拓扑、Docker 阶段与安全边界不变。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"React.lazy 工作区代码分割、shell-dist/chunks/*.js 白名单校验、四大前端巨石模块化拆分、面板窗口化、Warehouse 预览抽屉与 bareColor 清零均保持既有页面路由与静态交付模式不变。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"将 service.py 拆出 service_capabilities.py 与 service_lifecycle.py 并在 architecture-map.json 登记，同时补充两项无密钥只读端点到 API 清单与 04-api.md，未改变单进程 FastAPI 架构或鉴权边界。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"拆解 task_contracts.py 至 contract_domains/、统一 provider HTTP、迁入 ifind_client/、新增 bridge_protocol.py 及两项只读查询端点（registry 与受限白名单 preview），未变更 DataHub 核心拓扑或凭据边界。","diagrams":[]} -->
<!-- architecture-review {"group":"automations","structure":"unchanged","reason":"仅随 service.py 内部拆出 service_capabilities.py/service_lifecycle.py 保持 ResearchWebService 组合委托不变，自动化调度、投递与渠道拓扑无变化。","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"仅同步拆分前端 UI 组件与清零 CSS Token 裸色值，未变更工作台数据流、场景交接或后端状态机。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"扩展 scripts/ci_scope.py 精确范围、加速 pytest 夹具/日志并移除已退役模块的旧单测，保留四路分片、Project Constraints 与平台验收边界。","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"仅同步 gateway.py 对壳层静态分包与既有路由透传的兼容调整，不改变多用户认证、隔离与私网网关边界。","diagrams":[]} -->
