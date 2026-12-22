# 资讯中心（AlphaDesk 模式）替换、25 路 DataHub 媒体源登记与左侧图标栏分隔线

macOS 功能开发（分支 `feat/alphadesk-news-center`，基线 `cbf58e9d8`）。在 `#/intel/discovery` 以遵循 `UI_STANDARDS.md` 的 AlphaDesk 风格资讯中心替换既有「实时资讯」默认视图（保留「机构观点」页签），打通每条资讯的「全文」（内置阅读抽屉）、「送入逻辑拆解」（`#/frameworks?intake=1`）与「AI 解读」（预填 FinGPT `#/fingpt?view=ask` 不自动发送），将全部 25 路资讯媒体源统一登记到 DataHub `external_sources.json`（总计 69 源），并在最左侧图标 Dock 与二级侧栏之间补齐 `1px solid var(--line)` 分隔线。无新增第三方 Python/Node 依赖，无数据库迁移，无新常驻进程。

Product-Progress: not-required — 既有情报工作区实时资讯视图升级、DataHub 外部媒体源增补与 FinGPT 预填联动，架构拓扑与部署合同保持不变，文档、API 清单与数据源台账同步更新。

## 变更范围

- **DataHub 外部媒体源**：`app/research_web/datahub/external_sources.json` 增补 12 路新外部媒体源并完善 `ext_cls` / `ext_jin10` / `ext_bls` 端点（`EXTERNAL_SOURCES` 57 → 69，连接中心清单行 67 → 79）；更新 `tests/research_web/test_external_sources.py`。
- **后端多源聚合引擎与接口**：新增 `app/research_web/discovery/news_center.py` 与 `GET /api/research/discovery/news-center`（`app/research_web/discovery/routes.py`），全部 25 路 URL 从 `EXTERNAL_SOURCES` 单源解析，支持 48h 账号原子 SWR 缓存、二元组 Jaccard 事件聚类、24H 半衰期独立信源热度、5 组 29 类分类、规则今日要闻/热词/趋势，非主租户 fail-closed、搜狗微信验证 2h 熔断不绕过、零 LLM 调用；新增 `tests/research_web/test_news_center.py`。
- **前端界面与联动**：新增 `app/research_web/ui_frontend/src/AlphaDeskNewsCenter.tsx`、`app/research_web/ui_frontend/src/styles/news-center.css`，更新 `IntelWorkspace.tsx`、`FinGPTTerminal.tsx`、`styles/shell.css` 与 `styles/workspace-polish.css`。
- **文档、架构清单与 CI 分片**：同步 `architecture-map.json`、`docs/manual/api-reference.json`、`docs/generated/py_file_index.md`、`outputs/research-web-architecture/*`、相关模块文档及 `scripts/{select_ci_pytest_shard.py,ci_pytest_weights.json,ci_scope.py}`。

- **专题研究看板（`#/topics`）与策略方法论（`#/simulation/methods`）**：在 `frameworks/embeds/` 补齐 `aisupply`、`jznc`（附同源只读 `snapshot-shim.js` / `snapshots.json`）及 `gold/app.html`、`dollar/app.html` 完整独立入口，同步在 `FrameworkRegistry` 注册 13 套看板；前端在「报告」与「能力」之间新增一级入口「专题（`#/topics`）」、在「策略」末项新增「方法论（`#/simulation/methods`）」（60 套方法论并一键带入 FinGPT），采用 `appearance.css` 真实 Token 重构独立卡片并自动把 Goldar / AInvest 内嵌左侧栏收至顶部横向条（零双左栏）；向 `external_sources.json` 补齐 `eastmoney` 全球报价/日线端点并新增 `gold-api`、`noaa-enso`、`sge`、`naver-finance` 4 源（`EXTERNAL_SOURCES` 合计 73 源 / 83 清单行）。

## 架构复核结论

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有单侧栏壳层与 React 工作台路由内替换实时资讯视图、新增专题（#/topics）与策略方法论（#/simulation/methods）子页，复用既有 FinGPTTerminal 预填协议与同源 iframe 挂载，不新增壳层进程或独立前端构建链。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"仅在既有 external_sources.json 增补 16 路公开只读外部媒体与专题看板数据源并完善既有源端点，沿用 DataHub 单源连接中心投影与只读授权边界，无新增 Provider 进程、存储表或凭据链路。","diagrams":[]} -->
<!-- architecture-review {"group":"discovery","structure":"unchanged","reason":"在现有 discovery 包与路由前缀下新增只读聚合模块 news_center.py 与 GET /api/research/discovery/news-center，复用按账号隔离存储根维护 48h SWR 缓存并遵守非主租户 fail-closed 边界，无新增调度器、模型调用或跨模块依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"frameworks","structure":"unchanged","reason":"仅在既有 frameworks/embeds 静态挂载目录下增补 aisupply/jznc 静态看板与 gold/dollar 独立交互入口 app.html 并在 FrameworkRegistry 登记，原有 index.html、rwb-framework-v1 桥接契约与 HTTP 路由拓扑保持不变。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"仅将新增的离线单元测试 tests/research_web/test_news_center.py 登记到既有 CI pytest 分片清单、权重表与 discovery 作用域映射，不新增 workflow、job、runner 或修改任何门禁策略。","diagrams":[]} -->
