# Research Web 情报中心 4 页重构、全站微光骨架屏与资产/底栏工作台升级报告（2026-12-08）

- **范围**：
  1. **情报中心 4 子页全面重构与研究所分类统一**：
     - Page 1「实时资讯」（`#/intel/discovery`）：对齐 `SkillsWorkspace` 研究所分类体系（总量 3 组 + 产业 6 组 + 其他），重构为贴边双栏拼接终端布局（水平单行分类顶栏 + 滚动自动续载资讯流 + 粘性右侧「重点高热 Top 8 / 自选股动态」），升级极简阅读抽屉（顶栏上下篇键盘连刷 / 一键复制 / 原文直达、去重短电报标题、合并单一 `AI 解读` 与智能提词 `查研报`）。
     - Page 2「热点洞察」（`#/intel/hot`）：新增 `app/research_web/hot_insights.py` 与 `GET /api/research/hot/insights`，复用同一套 `classify_sector` 单归属分类器，重构为与实时资讯对称的贴边双栏终端布局并解除旧 `.hot-reader` 墨色背景污染。
     - Page 3「研究洞察」（`#/intel/search`）：新增 `app/research_web/research_insights.py` 与 `GET /api/research/discovery/research-docs`、`GET /api/research/discovery/research-docs/detail`，聚合卖方研报、自选公告与美股业绩会纪要，提供左右双栏精读与最多 5 份多文档 Harness 对比。
     - Page 4「事件日历」（`#/intel/timeline`）：新增 `app/research_web/calendar_insights.py` 与 `GET /api/research/events/calendar-feed`，聚合全球宏观日历、央行日程与自选大事，提供 7 日计数条与未来 60 天重磅倒计时。
  2. **全站统一微光骨架加载与外观主题同步**：升级共享 `<StateView variant="loading">` 支持 5 种版式骨架（`feed / cards / table / split / detail`），补齐情报中心 4 页与市场、资产、报告、技能（含 MCP）、推演、事件实验室、运维、进展、设置、侧栏导航的加载态骨架；底部全局搜索栏按钮同步跟随外观主题色 `var(--accent)`。
  3. **资产工作台、F9 深度视图、底部行情搜索条与 DataHub 增强**：收敛资产/市场侧栏导航（指数/基金/债券并入市场导航），补齐 F9 视图、K 线指标偏好与 DataHub CJPY/Broker 契约能力。
- **架构影响核查**：新增 4 个只读聚合 GET 端点均沿用既有 FastAPI 路由、DataHub 权威路由、零后台模型调用与安全隔离边界，不改变核心进程拓扑、认证边界或存储结构。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"Upgraded Intelligence Hub 4-page layout, minimalist news reader drawer, global StateView loading skeletons, theme-synced bottom dock search trigger, and Asset F9/K-line UI without altering shell routing boundaries or token governance.","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"Extended DataHub broker, contracts, CJPY asset provider, and MCP task contracts under existing provider routing authority without changing credential isolation or snapshot persistence architecture.","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"Aligned asset indicator preferences and consolidated asset/market navigation entries while preserving workbench query isolation and frozen-read handoff contracts.","diagrams":[]} -->
<!-- architecture-review {"group":"hot","structure":"unchanged","reason":"Added read-only hot_insights.py aggregator and GET /api/research/hot/insights reusing shared classify_sector institute taxonomy without altering local Hot engine lifecycle or credentials.","diagrams":[]} -->
<!-- architecture-review {"group":"discovery","structure":"unchanged","reason":"Added read-only research_insights.py aggregator, GET /api/research/discovery/research-docs and /detail endpoints, and aligned news.py sector classifier to Skill institute buckets without modifying prepare/execute freeze guarantees.","diagrams":[]} -->
<!-- architecture-review {"group":"event-research","structure":"unchanged","reason":"Added read-only calendar_insights.py aggregator and GET /api/research/events/calendar-feed alongside existing EventLab timeline governance without altering event freezing or study persistence.","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"Registered 3 new offline unit test modules (test_calendar_insights.py, test_hot_insights.py, test_research_insights.py) in FULL_CI_SELECTORS (292 -> 295) without adding CI jobs, runners, or timeout changes.","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"Added reviewed OpenAPI query parameter descriptions (anchor, asset, kind) in api_parameter_docs.py for the new read-only Intelligence Hub endpoints without altering request validation or routing boundaries.","diagrams":[]} -->
<!-- architecture-review {"group":"runtime","structure":"unchanged","reason":"Regenerated runtime/datahub-tools-schema.json so get_stock_kline.adjustment (none/qfq/hfq) matches task_contracts.py without adding tools, altering DSH runtime topology, or changing sandbox boundaries.","diagrams":[]} -->
