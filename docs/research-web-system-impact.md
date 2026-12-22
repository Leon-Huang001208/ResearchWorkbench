# 管理首页与只读诊断

总控在多用户网关挂载 `multiuser.system_impact_routes.router`，提供异步 `app.state.system_impact_source(account_id) -> ImpactSource`，按请求读取当前账号的自动化运行快照和报告目录运行快照。页面使用 `SystemWorkspace`，传入当前 `userId` 和 `admin={user.role === 'admin'}`。账号或角色改变时重新挂载。管理员展开技术诊断才会请求首批独立诊断路由。

`GET /api/server/system/impact` 要求有效网关账号、唯一匹配的 `X-RWB-Page-User`。缺少提供方返回 503。`ImpactSource.tenant_id` 必须匹配，提供方在各自存储锁内读取当前账号的 `automation_runs` 和报告工作流 `catalog.data['runs']`，不得接受客户端传入的角色、成员或依赖。`permits(account_id, kind, key, action)` 逐对象返回严格布尔值，必须包括当前空间成员和资源授权。无依据返回假。`responsible(run_id)` 仅返回已批准展示的责任人短名，不能授予权限。

|对象|操作|用途|
|---|---|---|
|run|read|决定该运行是否进入列表|
|run|view_responsible|读取责任人|
|run|diagnose|管理员才能下钻关联核验和交付尝试次数|
|report|read|核验报告运行、工作流、锁定版本后提示可查看|
|run|retry|研究失败且当前允许重试时提示，交付失败不重跑研究|

只展示研究失败、中断、版本受阻和研究完成后的交付失败。报告原因要求运行明确记录 `report_failed`，且报告关联匹配并确实失败。其余未识别原因保留未知。动作是只读提示，执行入口必须重新鉴权。无真实成员服务、任务来源或运行证据时禁止用样例填充。设备容量与卷容量不相加。
