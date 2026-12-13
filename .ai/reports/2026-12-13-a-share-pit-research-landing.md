# 2026-12-13 A 股全历史严格 PIT 实证引擎、`/mcp/harness` 只读工具与 F9 PIT 实证页交付回执

## 交付范围

- **离线全 A 股严格 PIT 实证引擎 (`research_engine/`)**：覆盖全部 5,584 只在市 A 股（沪/深/北交 `920xxx`，含 ST/*ST 与次新股）的外置 WorkDisk 研究湖数据同步、严格时点（PIT）10 核单遍技术形态/双级主升浪/大跌三分化/跨资产配置流水线、5 册中文研究手册与交互式可视化仪表盘。
- **17 项实证技能与 33 位投资大师 A 股实证附录 (`app/research_web/skills/`)**：交付 `empirical-institute` 技能组与 33 份投资大师实证附录，无破坏既有 builtin 技能分类或能力中心契约。
- **`/mcp/harness` 只读 PIT 工具 (`app/research_web/mcp_facade/`)**：新增纯标准库只读桥接 `pit_research_bridge.py` 并在 `harness.py` 挂载 6 项 `rwb_pit_*` 只读工具。
- **个股 F9「PIT实证」标签页 (`app/research_web/asset_routes.py`、`ui/asset-f9-view.mjs`、`ui/asset-layout.css`)**：新增只读端点 `GET /api/research/assets/pit-insights` 与 F9 第 8 个标签页，复用现有设计 Token（零新增裸值债）。

## 架构结构复核结论

<!-- architecture-review {"group":"inbound-mcp-readonly","structure":"unchanged","reason":"Added pure-stdlib read-only bridge app/research_web/mcp_facade/pit_research_bridge.py and mounted 6 read-only rwb_pit_* tools onto existing /mcp/harness in harness.py without changing OAuth boundaries, tenant isolation, rate limits, or process topology.","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"Added the read-only F9 PIT实证 tab in app/research_web/ui/asset-f9-view.mjs and token-compliant styles in app/research_web/ui/asset-layout.css consuming GET /api/research/assets/pit-insights without introducing frontend dependencies, routes, or token debt.","diagrams":[]} -->
<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"Added read-only GET /api/research/assets/pit-insights to app/research_web/asset_routes.py backed by pure-stdlib pit_research_bridge.py and added empirical-institute skills under app/research_web/skills/ without changing process topology, stores, or startup lifecycle.","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"Extended existing asset F9 view and asset_routes.py with read-only PIT empirical insights (GET /api/research/assets/pit-insights) while preserving all existing watchlist, observation, F5/F9, and handoff contracts.","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"Registered tests/research_web/test_mcp_harness_pit_tools.py in FULL_CI_SELECTORS (313 -> 314) in scripts/select_ci_pytest_shard.py and updated the count assertion in tests/unit/test_select_ci_pytest_shard.py without changing workflow jobs, runners, or timeouts.","diagrams":[]} -->
