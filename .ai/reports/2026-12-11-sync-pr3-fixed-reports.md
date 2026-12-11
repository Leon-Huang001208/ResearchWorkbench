# 固定报告工作台与外部 Harness 编排升级同步报告（2026-12-11）

- **范围**：
  1. **固定报告双栏工作台前端（`ReportsWorkspace.tsx`、`styles/reports.css`、`report-operations.mjs`、`report-workspace.mjs`、`shell-bridge.mjs`、`skills-reports-bridge.mjs`）**：
     - 独立拆分 `reports.css`，重构固定报告左侧列表（统一 `appearance.css` 无放大镜搜索框、搜索栏下行内新建、`PATCH /rename` 行内改名、`PUT /order` 拖拽排序、`DELETE` 二次确认弹窗）与主工作区（步骤编排/调度/产物预览/审阅定稿）。
     - 顶栏面包屑固定为 `报告 / 固定报告`，通过前端详情缓存与 `createReportPageController` 页内切换彻底消除左侧切报告时的整页刷新与骨架闪烁，同时将 `app.mjs` 控制在 `261,149` 字节（`<= 256 KiB`），完整保留 `#430`–`#438` 能力。
  2. **固定报告外部 Harness 工作流与入站 MCP 工具（`report_workflows/external_harness.py`、`manager.py`、`models.py`、`runtime.py`、`report_workflow_routes.py`、`mcp_facade/{backend,tools}.py`）**：
     - 新增到期巡检、快捷新建、排序、改名、删除、外部执行简报（`/brief`）、派发/认领（`/dispatch`, `/claim`）、状态更新、产物上传/回传/预览与人工审阅定稿等 15 条 API 路由与入站 MCP 固定报告工具，补全 8 个 OpenAPI 参数中文说明并同步文档中心 SSOT（492 操作）。
  3. **CI 分片登记（`scripts/select_ci_pytest_shard.py`、`scripts/ci_scope.py`）**：
     - 登记新增 `tests/research_web/test_report_workflow_external_harness.py` 至全量分片清单（303 → 304）与精确域映射。
- **架构影响核查**：复用既有 FastAPI `/api/research` 路由、入站 MCP Facade 与 React 壳层，未新增进程、端口、数据库表或外部依赖。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"Refactored ReportsWorkspace.tsx with dedicated reports.css, extracted createReportPageController into report-operations.mjs to keep app.mjs <= 256 KiB, locked topbar breadcrumb, and preserved existing Skills/MCP marketplace contracts.","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"Added external_harness.py orchestration (quick-create, rename, drag-reorder, delete, due inspection, brief, dispatch/claim, artifact ingest/preview, review) under existing report_workflows package and /api/research/report-workflows|/report-runs prefixes.","diagrams":[]} -->
<!-- architecture-review {"group":"inbound-mcp-readonly","structure":"unchanged","reason":"Exposed fixed-report workflow tools in mcp_facade/backend.py and mcp_facade/tools.py within existing MCP authentication, scope, and file-boundary policies.","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"Registered 15 new report-workflow/run routes in architecture-map.json, documented 8 OpenAPI parameters in api_parameter_docs.py, and synced api-reference.json (492 operations) without altering auth or process boundaries.","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"Registered tests/research_web/test_report_workflow_external_harness.py into scripts/select_ci_pytest_shard.py (303 -> 304), ci_scope.py, and count assertions without adding workflows, jobs, runners, or timeouts.","diagrams":[]} -->
