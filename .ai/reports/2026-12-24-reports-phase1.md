# 报告模块迭代 Phase 1 架构复核回执

本次 Phase 1 仅在既有报告工作台前后端边界内完成模块拆解、治理降噪与跨模块只读素材汇总，未新增外部服务、后台守护进程、持久化目录或顶层依赖。

- **前端（`ui`）**：拆解 `ReportsWorkspace.tsx`（5,131 → 762 行）与 `ReportCreateModal.tsx`，收敛期次 6 大治理面板为「4 步主线 + 按需展开高级策略」，`ReportDesk.tsx` 移除重复外部 Agent 弹窗并指向 `#/settings` 共享外置 Harness；新增 `ReportHandoffInboxModal.tsx` 对接 R29 两段式预览落稿并在 404 时平滑回退既有新建流程。所有 URL Hash 路由与现有 `data-*` 测试契约保持兼容，令牌门禁 0 新增违规。
- **后端（`report-workflows`）**：新增只读聚合模块 `app/research_web/report_workflows/research_sources.py` 并接入既有 `GET /api/research/report-runs/editor/sources`（新增可选 `kind`/`q` 参数）与 `POST /api/research/report-runs/editor/create`，在 100% 保留旧 4 类来源的前提下扩展 `fingpt`、`logic`、`market`、`intel`（明确区分 `knowledge_original` 与 `capture_snapshot`）与 `strategy`（`sqlite3 mode=ro`、零 `research_engine` 导入、持仓仅含代码/名称/方向且外盘未挂载静默降级）。未改动 `harness_registry/`、`agent_executors.py` 或 `draft_handoff.py`。

详见 [Research Web 前端](../../docs/research-web-ui.md) 与 [API 契约](../../docs/architecture/research-web/04-api.md)。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有报告前端壳层内拆解 ReportsWorkspace 与 ReportCreateModal 并新增 reports/ 子视图组件与 R29 交接弹窗，沿用原有 Hash 路由、Design Tokens 与 report-editor-api 请求通道，未引入新的前端依赖、顶层路由或独立宿主服务。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"在既有 report_workflows 模块内新增只读跨模块素材聚合器 research_sources.py，复用原有 /api/research/report-runs/editor/sources 与 /editor/create 路由、账号隔离存储及 pit_lake 只读边界，不新增持久化目录、后台任务或跨层依赖。","diagrams":[]} -->
