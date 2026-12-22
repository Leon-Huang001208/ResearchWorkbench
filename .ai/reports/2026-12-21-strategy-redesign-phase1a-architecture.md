# 策略模块三席位重构 Phase 1A 架构复核

本记录对应 `feat/strategy-redesign-phase1a` 分支的策略模块三席位重构（宏观与配置 / 框架与轮动 / 持仓与风控）、`pit_cockpit_routes.py` 只读与风控聚合增强、`strategy-hub.mjs` 与 `MarketWorkspace` 解耦及 CI/文档中心同步变更。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"新增 StrategyMacroWorkspace、StrategyFrameworksWorkspace、StrategyJournalWorkspace 三个 React 工作区与 strategy-workspace.css（0 新增设计令牌违规），由独立 strategy-hub.mjs 承接策略三席位并将 MarketWorkspace 回归纯市场三视图，旧版 4 项策略实验路由归档至 SettingsWorkbench 旧版存档且保留原路由直达；不新增进程、壳层入口或鉴权模型。","diagrams":[]} -->

<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 app/research_web/pit_cockpit_routes.py 纯标准库 sqlite3 (mode=ro) 边界内新增 /patterns、/vetoes、/veto-check 三条只读端点并无损扩展 /overview、/industries、/journal 字段；零 research_engine 导入、零新增数据库表或第三方依赖，运行时拓扑保持不变。","diagrams":[]} -->

<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"将 tests/research_web/test_strategy_workspace_v2.py 登记至既有 4 路分片清单（327 -> 328）、ci_pytest_weights.json、ci_scope.py 及对应 Python/JS 合同单测，未改变 CI 作业拓扑、runner 或隔离边界。","diagrams":[]} -->

<!-- architecture-review {"group":"documentation","structure":"unchanged","reason":"刷新 api-reference.json、api-atlas.html、静态文档中心页面（619 操作 / 610 未命名响应操作）、architecture-map.json、readme-review.json、progress-data.json/CHANGELOG.md 与 py_file_index.md，并补充架构与开发映射说明，未改变文档中心结构、构建管线或 CSP 边界。","diagrams":[]} -->
