# 报告模块迭代 Phase 3（定期三路刷新、零 LLM 规则核验、R29/R34 更正 UI 与真渠道交付闭环）架构复核回执

本次 Phase 3 在既有报告工作台、自动化交付渠道与 Logic OS 基础上补齐定期自动化、确定性规则质检、R29/R34 引用更正交互与真渠道受控外发闭环，前后端均零新增第三方依赖（`package.json`、`package-lock.json`、`vite.config.mjs` 与 `shell-dist` 产物集合保持不变），不新增后台守护进程。

- **前端（`ui`）**：新增 `reports/ReportCorrectionCenterModal.tsx` 与 `reports/editor/ReportCitationRulesPanel.tsx`，并在 `ReportDesk.tsx`、`ReportsWorkspace.tsx`、`ReportEditor.tsx`、`reports/editor/ReportClaudeSidebar.tsx`、`reports/ReportSeriesView.tsx`、`ReportDeliveryPlanPanel.tsx`、`report-editor-api.ts` 及 `styles/{reports,report-editor}.css` 完成接线，全部遵守 `UI_STANDARDS.md`（0 新增 `#hex` / `barePx > 3` / 内联 `style={{}}`）。
- **报告后端（`report-workflows`）**：新增 `periodic_refresh.py` 与 `quality_rules_check.py`，扩展 `delivery_plans.py`、`knowledge_views.py` 与 `report_workflow_routes.py` 挂载 6 条接口；严格遵守 `layer-boundaries.json`（零 `reporting/`、`research_engine/` 或 `data_layer/` 导入，PIT 湖只读 `sqlite3 mode=ro` 并在未挂载时静默降级），复用既有 `DeliveryChannelStore` / `DeliveryTransport`、`production_control` 与 `LogicStore`，保持 `correction_impact.py`、`correction_scope.py`、`harness_registry/`、`agent_executors.py` 与 `draft_handoff.py` 100% 未改动。

详见 [Research Web 前端](../../docs/research-web-ui.md) 与 [API 契约](../../docs/architecture/research-web/04-api.md)。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有报告工作台与工作室抽屉内增量挂载 R29/R34 更正弹窗、规则核验面板、三路刷新卡片及 dry_run 推送确认弹窗，零新增 npm 依赖、独立入口或壳层变更。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"在既有 report_workflows 模块内新增 periodic_refresh.py 与 quality_rules_check.py，并在 delivery_plans.py 与 knowledge_views.py 复用既有 DeliveryChannelStore/DeliveryTransport 与 LogicStore，不新增后台守护进程、跨层依赖或新认证边界。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"在既有 FULL_CI_SELECTORS（344→347）、ci_pytest_weights.json 与 ci_scope.py 登记 Reports Phase 1-3 三项离线测试并同步 API 快照（731 ops），不改变 CI 路由或工作流拓扑。","diagrams":[]} -->
