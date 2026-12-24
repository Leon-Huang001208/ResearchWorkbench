# 双源日频签发和计划复核

账号服务端按计划 ID、定义版本和到期时间解析 `(DailyHost, period)`，通过 `ResearchService(daily_readiness_resolver=...)` 注入。默认缺绑定阻断。每对来源和数据集独立建 Host，宿主提供原件解析、证据授权和随权限及数据变化递增的 generation。可信采集端显式调用 `issue`，查询只读。回执与参考记录仅保存在进程内，重启后需重新签发才能继续。

运行首次保存时写入参考范围和事实版本的摘要。主源去重键保持不变。执行、重放和投递前重查时，摘要变化或双源绑定降级均阻断。事实不变的重签不阻断。没有配置生产账户、真实调度或外发。

离线测试使用真实仓库、回执、计划服务和最后一次投递前回调。修改前 9 项中参考换版重签误发 1 项，修复后 10 项通过，另有服务构造测试通过。测试入口为 `test_datahub_daily_host`。

<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"账号内装配已有日频校验、证据授权与参考核版，沿用既有仓库，不新增外部数据源和公共路由。","diagrams":[]} -->
<!-- architecture-review {"group":"automations","structure":"unchanged","reason":"通过既有 readiness_provider 注入账号读路径，现有 Store 同步保存参考事实摘要，不增加执行器或投递通道。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"ResearchService 仅新增可选 daily_readiness_resolver 参数装配既有 AutomationService.readiness_provider，不新增 HTTP 路由或会话状态。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"仅在既有 FULL_CI_SELECTORS 与 ci_scope.py（automation/ 前缀）注册 test_datahub_daily_host.py 并更新分片计数断言，不改变 CI 路由或工作流拓扑。","diagrams":[]} -->
