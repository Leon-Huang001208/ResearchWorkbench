# 策略模块第四席位（ETF 组合模拟）Phase 2 架构复核

本记录对应 `feat/strategy-redesign-phase2` 分支的策略模块 Phase 2 交付：新增第四现役席位「ETF 组合模拟（`#/simulation/etf`）」与宏观页一键带入联动、将旧版工程 JSON 纸面回测无损归档至 `#/simulation/etf-legacy`，并在 `app/research_web/pit_cockpit_routes.py` 新增纯只读 PIT 湖 ETF 目录与组合回测接口及文档中心同步变更。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 strategy-hub.mjs 与 React 壳层内新增 StrategyEtfSimWorkspace.tsx 及 strategy-workspace.css 样式（0 新增设计令牌违规），将策略侧栏扩展至四席位（宏观与配置/框架与轮动/持仓与风控/ETF 组合模拟），并将旧版工程 JSON 纸面回测无损迁至 #/simulation/etf-legacy（含 #/workbench/etf-paper 重定向与 SettingsWorkbench 旧版存档入口），同时在 StrategyMacroWorkspace.tsx 增加一键带入模拟动作；不新增进程、壳层入口或鉴权模型。","diagrams":[]} -->

<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 app/research_web/pit_cockpit_routes.py 纯标准库 sqlite3 (mode=ro) 与零磁盘写入边界内新增 GET /api/research/pit-cockpit/etf-universe 与 POST /api/research/pit-cockpit/etf-backtest 两条只读端点，实现三层复权总回报、严格内连接对齐、再平衡与费率拖累及 6 大历史危机压力测试；零 research_engine 导入、零新增数据库表或第三方依赖，运行时拓扑保持不变。","diagrams":[]} -->

<!-- architecture-review {"group":"documentation","structure":"unchanged","reason":"同步刷新 api-reference.json、api-atlas.html、静态文档中心页面（621 操作 / 612 未命名响应操作）、architecture-map.json、readme-review.json、progress-data.json/CHANGELOG.md、py_file_index.md 及 ARCHITECTURE.md / DEVELOPMENT_MAP.md / 04-api.md / research-web-ui.md，未改变文档中心结构、构建管线或 CSP 边界。","diagrams":[]} -->
