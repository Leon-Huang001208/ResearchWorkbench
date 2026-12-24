# 管理首页与只读诊断

从顶栏或「设置 → 管理中心」进入 `#/settings/system`。浏览器以页面账号绑定请求，切换身份、会话失效或收到拒绝时清除旧结果。管理员展开「技术诊断」才会请求独立的 `GET /api/server/system/diagnostics`，该接口需由运行环境另行提供。个人影响查询不依赖诊断可用。

多用户网关挂载 `multiuser.system_impact_routes.router`，提供异步 `app.state.system_impact_source(account_id) -> ImpactSource`，按请求读取当前账号的获准跟踪的运行快照。页面使用 `SystemWorkspace`，传入当前 `userId` 和 `admin={user.role === 'admin'}`。账号或角色改变时重新挂载。管理员展开技术诊断才会请求首批独立诊断路由。

`GET /api/server/system/impact` 要求有效网关账号、唯一匹配的 `X-RWB-Page-User`。缺少提供方返回 503。`ImpactSource.tenant_id` 必须匹配，提供方在定义锁内读取当前账号的 `automation_runs`，不得接受客户端传入的角色、成员或依赖。`permits(account_id, kind, key, action)` 逐对象返回严格布尔值，必须包括当前空间成员和资源授权。无依据返回假。`responsible(run_id)` 仅返回已批准展示的责任人短名，不能授予权限。

|对象|操作|用途|
|---|---|---|
|run|read|决定该运行是否进入列表|
|run|view_responsible|读取责任人|
|run|diagnose|管理员才能下钻关联核验和交付尝试次数|
|report|read|核验报告运行、工作流、锁定版本后提示可查看|
|run|retry|研究失败且当前允许重试时提示，交付失败不重跑研究|

展示研究失败、中断、版本受阻和研究完成后的交付失败。跟踪任务还展示阻断、不完整、无效、断连，以及执行结束但未验收且明确要求处理的记录。正常完成、无变化和无新增材料不告警。报告原因要求运行明确记录 `report_failed`，且报告关联匹配并确实失败。其余未识别原因保留未知。动作是只读提示，执行入口必须重新鉴权。无真实成员服务、任务来源或运行证据时禁止用样例填充。设备容量与卷容量不相加。

网关通过 `backend_for_readonly` 定位已运行的个人租户，登记请求并在结束时释放。内部 POST `/api/research/internal/system-impact` 同时校验网关密钥和进程绑定账号，仅在租户开启 Discovery 跟踪且绑定正式跟踪授权检查时，读取研究空间中仍在本地跟踪索引内、当前定义通过校验且运行快照与当前定义一致的记录。通用自动化保持禁用。读取前后检查首次改密要求，返回前复核会话、账号状态和角色。冷实例、无租户密钥的旧主实例不启动、不读取，返回不可用。

上表描述通用投影支持的权限。个人租户无报告入口，不查询报告目录，不返回报告链接、责任人或重试动作。
