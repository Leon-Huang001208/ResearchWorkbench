# 报告工作台与报告工作流架构复核

本记录对应 PR #556 的报告 UI、外部 Agent 协作和文档预览变更。复核结论基于候选提交中的 `app/research_web/ui_frontend/`、`app/research_web/report_workflow_routes.py` 与 `app/research_web/report_workflows/`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"报告工作台重排导航、编辑器、模板与外部 Agent 协作界面，但仍复用既有 Research Web Shell、同源会话、前端路由和静态资源边界，没有新增进程、存储根或鉴权拓扑。","diagrams":[]} -->

<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"新增 Agent 执行与文档预览能力继续挂接既有报告 run 工作目录、报告工作流服务和同源 API，任务状态与预览产物沿用现有运行生命周期，没有引入新的进程、存储根、部署或权限边界。","diagrams":[]} -->

<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"将报告外部 Agent 与文档预览合同测试登记到既有 Research Web Checks 分片清单，未改变 CI 作业拓扑、runner、超时或测试隔离机制。","diagrams":[]} -->
