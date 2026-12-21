# Logic OS Phase 2 四源共识迁移雷达与全站闭环架构复核

本记录对应 `feat/logic-os-phase2-20261221` 分支的 Logic OS Phase 2 后端雷达与归因引擎（`app/research_web/logic/{radar_engine,attribution_engine}.py`）、跨模块 React 闭环 UI（`LogicRadarPanel.tsx`、`IntelWorkspace.tsx`、`PitCockpitWorkspace.tsx`、`ReportsWorkspace.tsx`）及 CI/文档中心同步变更。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"新增 LogicRadarPanel 四源雷达视图并在 LogicPulseView/LogicThemesView/LogicEntitiesView/IntelWorkspace/PitCockpitWorkspace/ReportsWorkspace 间通过 sessionStorage 轻量交接与既有同源 REST API 打通闭环，严格遵守 UI_STANDARDS 令牌规则，不新增进程、壳层入口或鉴权模型。","diagrams":[]} -->

<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 app/research_web/logic/ 域包新增 radar_engine.py 与 attribution_engine.py、在同账号 logic.sqlite3 扩展 logic_radar_snapshots 与 logic_journal_links 两表，新增 6 条 /api/research/logic/* 路由（写操作均核验 X-Research-User-Action: ?1）并在 pit_cockpit_routes.py 单点只读丰富 journal 响应；零 research_engine/core.pit_time/core.symbols 导入、零新增依赖，拓扑不变。","diagrams":[]} -->

<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"将 tests/research_web/test_logic_os_phase2.py 登记至既有 4 路分片清单（326 -> 327）、ci_pytest_weights.json、ci_scope.py 及对应合同单测，未改变 CI 作业拓扑、runner 或隔离边界。","diagrams":[]} -->

<!-- architecture-review {"group":"documentation","structure":"unchanged","reason":"刷新 api-reference.json、api-atlas.html、静态文档中心页面（616 操作 / 607 未命名响应操作）与 py_file_index.md，并补充架构/开发映射/变更日志说明，未改变文档中心结构、构建管线或 CSP 边界。","diagrams":[]} -->
