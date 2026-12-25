# P1：直接存储旁路收口、文档实时计数同步与 R31.7 可执行文档示例验证

本批闭环 R10/R11/R21 存储旁路、R13 文档导航过期硬编码计数与 R31.7 角色化可执行文档示例校验：

1. **R10/R11/R21 DataHub 统一门面与层边界强门禁**：新增 `app/research_web/datahub/pit_facade.py`，将 `mcp_facade/pit_research_bridge.py`、`logic/pit_bridge.py`、`pit_cockpit_routes.py`、`calendar_sources.py`、`calendar_insights.py`、`market_brief.py`、`discovery/news_center.py` 与 `report_workflows/{periodic_refresh,research_sources}.py` 的 PIT 湖与外部日历读取收口至 DataHub 门面；`discovery/service.py`、`report_studio.py` 与 `/internal/data/business-query` 收口至注册业务工具校验与遥测；在 `scripts/check_layer_boundaries.py` 与 `docs/architecture/research-web/layer-boundaries.json` 增加 `web_no_direct_pit_lake_bypass`（hard_deny）与 `web_no_direct_market_store_bypass`（ratchet）。
2. **R13 文档中心实时计数同步与漂移检查**：更新 `scripts/documentation_center.py` 的 `--sync` 与新增 `--check`，动态计算并同步 `docs/manual/navigation.json`、`docs/manual/pages/reference-api.md` 与 `docs/manual/pages/documentation-version.md` 中的 HTTP 操作、参数、内置能力包与 DataHub 工具计数，重生成静态 HTML 产物。
3. **R31.7 可执行文档示例验证**：在 `tests/research_web/test_documentation_center.py` 中对 `member` 与 `admin` 角色经多用户网关执行文档中的 API 示例并验证管理端点 `403`/`200` 隔离，同时验证已定稿报告更正溯源与撤权拒绝读取。

<!-- architecture-review {"group": "datahub", "structure": "unchanged", "reason": "新增 app/research_web/datahub/pit_facade.py 并在 DataHub 内收口内部业务查询与日历门面，沿用既有 DataHub 与本地 PIT 湖边界，未新增进程、数据库或外部服务。", "diagrams": []} -->
<!-- architecture-review {"group": "inbound-mcp-readonly", "structure": "unchanged", "reason": "pit_research_bridge.py 改经 DataHub pit_facade 读取既有只读 PIT SQLite 视图，入站 MCP 鉴权与暴露工具集未变化。", "diagrams": []} -->
<!-- architecture-review {"group": "research-api", "structure": "unchanged", "reason": "pit_cockpit_routes.py、logic/pit_bridge.py、report_studio.py 与 market_brief.py 改经 DataHub 门面取数，不新增 HTTP 路由或外部存储。", "diagrams": []} -->
<!-- architecture-review {"group": "report-workflows", "structure": "unchanged", "reason": "report_workflows/periodic_refresh.py 与 research_sources.py 仅将 PIT 湖只读入口切换至 DataHub pit_facade，报告工作流状态机与存储拓扑未变。", "diagrams": []} -->
<!-- architecture-review {"group": "discovery", "structure": "unchanged", "reason": "discovery/service.py 改走 DataHub execute_registered_feed 门面，news_center.py 改走 DataHub pit_facade，现有发现缓存与交接契约不变。", "diagrams": []} -->
<!-- architecture-review {"group": "event-research", "structure": "unchanged", "reason": "calendar_sources.py 与 calendar_insights.py 改经 DataHub pit_facade 执行日历外部拉取与只读湖查询并增加非主租户阻断，事件研究表结构与路由未变。", "diagrams": []} -->
<!-- architecture-review {"group": "documentation", "structure": "unchanged", "reason": "documentation_center.py 扩展 --sync/--check 同步 navigation.json 与摘要页实时计数并重生成既有固定白名单 HTML，未增删文档页面或放宽 CSP。", "diagrams": []} -->
