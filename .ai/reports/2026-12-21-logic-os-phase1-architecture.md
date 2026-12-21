# Logic OS Phase 1 与全站导航轻归位架构复核

本记录对应 `feat/logic-os-phase1-20261221` 分支的 Logic OS Phase 1 后端域包（`app/research_web/logic/`）、纯 React 逻辑工作区、全站导航归位及 CI 登记变更。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"新增纯 React LogicWorkspace 三视图与投料抽屉、双向同步 StockResonancePanel 并扩展 Harness 投委会预设，同时将投研指挥舱与宏观择时无损迁入策略并保留旧链无感重定向；全程复用既有 Research Web Shell、同源会话与静态资源构建边界，未新增进程、存储根或鉴权模型。","diagrams":[]} -->

<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有单账号 Host 内新增 app/research_web/logic/ 域包并挂载 22 条 /api/research/logic/* 路由，按账号落盘 logic.sqlite3 并以纯标准库 mode=ro 读穿 WorkDisk PIT 湖（零 research_engine 导入、零新增依赖），所有写操作沿用既有 X-Research-User-Action: ?1 守卫，服务拓扑与部署边界不变。","diagrams":[]} -->

<!-- architecture-review {"group":"automations","structure":"unchanged","reason":"仅在 service.py/main.py 做单点挂接 self.logic 与 logic_router，未改动自动化调度器、任务生命周期、通道或执行引擎拓扑。","diagrams":[]} -->

<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"asset_routes.py 仅在 GET /api/research/assets/pit-insights 末尾调用 enrich_pit_insights 填充既有预留 wiki_era_slot 并合并七维主观修订，不改变资产观察/DataHub/快照数据流与权限边界。","diagrams":[]} -->

<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"将 tests/research_web/test_logic_os_backend.py 登记至既有 4 路分片清单（325 -> 326）、权重表与 ci_scope.py，未改变 CI 作业拓扑、runner、超时或测试隔离机制。","diagrams":[]} -->

<!-- architecture-review {"group":"documentation","structure":"unchanged","reason":"在 documentation_center.py 与 build_research_web_api_atlas.mjs 将 /api/research/logic 映射至既有「研究框架」域并刷新 api-reference.json 与静态文档中心页面（610 操作 / 678 参数），不改变文档中心页面结构、构建方式或 CSP 边界。","diagrams":[]} -->
