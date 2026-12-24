# R28 管理员诊断授权拒绝

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"在既有管理员诊断路由区分快照业务拒绝和系统读取故障，继续使用原网关会话和账号内设备桥，不增加服务、存储或跨账号读取路径。","diagrams":[]} -->

`PermissionError` 继承 `OSError`。原路由将观测范围不符、业务范围不符和读取中撤权都报成 503。快照提供方以无系统错误号的 `PermissionError` 表示授权拒绝。文件系统的 `EACCES` 仍按读取故障处理。两类响应保留 `no-store`，正文只含错误码。

在 macOS 基线复现三项误报。将原独立测试的八项参数迁入既有网关测试模块，与实际会话撤销和只读设备桥回归一起核验。生产快照来源须遵循异常约定。本次不更改运行服务、安装依赖或公开路由。
