# 自动化日程版本影响预检

集成窗口挂载 `multiuser.system_versions_routes.router`。管理员通过 `GET /api/server/system/versions` 查看当前可见的目录型日程。服务端每次调用 `await app.state.system_versions_source(user_id)`，以当前账号的 `AutomationService.list()["items"]` 和同一空间、同一候选目录的只读快照构造 `VersionSource`。未配置或来源故障返回 503，撤权抛 `PermissionError` 返回 403。业务责任人不产生授权。

`permits(user_id, kind, id, "read")` 必须逐项确认 research 空间、automation 日程及具体目标。仅对可读目标调用 `lookup(kind, id, version)`。返回对应 `kind`、`id`、`version` 及按自动化解析规则计算的 `sha256`。确认移除时返回相同身份和 `removed=True`，不带摘要。无证据返回 None。报告工作流使用锁定清单的规范化摘要。禁止用最新版本替换锁定版本。

`unchanged` 仅说明摘要一致。`content_changed` 和 `removed` 表示锁定冲突，`unknown` 表示无法判断。停用日程保留标识。嵌入式研究任务和机器人不走目录解析，不计入此视图。空列表不代表全局兼容。预检不修改日程，不启动调度，不授予执行权限，也不证明数据库可回退。
