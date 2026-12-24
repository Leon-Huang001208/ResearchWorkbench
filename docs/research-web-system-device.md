# System 设备授权诊断

由集成窗口在诊断路由完成会话及管理员检查后调用 `bridge, assessments = await observe_devices(broker, user.id, list_tokens=facade.harness.tokens.list_tokens, read_policy=read_policy)`。将两份结果一起交给 `diagnose(bridge, {**snapshot, "assessments": assessments})`，替换旧的单独桥读取。不得混用不同请求的设备行和评估。没有提供方时保留只读连接事实，授权未知。

`async read_policy(binding)` 仅在当前请求内使用。服务端按当前账号、空间、设备连接及具体任务复核，返回绑定原连接的 `DevicePolicy` 或 `None`。组件兼容、会话、许可、任务范围、执行位置和资源须有独立证据。所需来源由可信任务定义给出。切勿记录绑定或授权元数据，禁止将中间字典直接发给前端。服务不可用或权限异常时由提供方转换为通用 `RuntimeError` 或 `PermissionError`，路由按不可用处理。

读取桥内存时持锁，读取外部策略和授权元数据时释放锁，再次持锁核对连接代次、授权和能力。过期或明确撤销的授权显示失效。缺少记录、重复记录、未核实的许可或连接更换均不能判为可用。设备上报的来源只可用于排除不具备所需能力的设备。此结果仅供诊断，执行侧须重新鉴权。不会切换设备、确认任务、派发、重试或写回令牌使用时间。
