# System 只读诊断

多用户网关使用 `from .system_routes import router as system_router` 和 `app.include_router(system_router)`。在现有设备桥锁内只投影当前账号内存快照，不调用会清理过期任务的 `status`。仅提供 `GET /api/server/system/diagnostics`，沿用网关会话管理员检查，只读当前账号设备桥，不接受用户或路径选择。网关在通配代理之前注册诊断路由。所有页面身份值均须匹配当前账号。网关读取前后检查强制改密状态，响应前复核会话、账号启用状态和角色，撤权时丢弃快照。不得加入机器令牌白名单。

快照提供方用不带 `errno` 的 `PermissionError` 表示授权拒绝，返回 403 `access_denied`。带系统错误号的权限错误及其他 `OSError`、`RuntimeError`、`ValueError` 返回 503 `diagnostics_unavailable`。错误响应仅含错误码，保持 `Cache-Control: no-store`。业务来源暂不可用且提供方仍能返回已授权环境快照时，保留 200 和环境信息。

可选异步 `app.state.system_snapshot(user_id)` 仅返回同一账号当前有权查看、仍有效的快照。撤权、过期、未经证实及其他空间的事实必须由提供方排除。默认没有提供方，环境、存储、应用与业务保持未知。禁止将请求体或设备自报作为授权依据。未开放导出、写入、任务分配或维护。

- `assessments` 按桥的 `client_id` 给出独立的 `grant`（approved、revoked、pending）、`capable`、`busy`、`maintenance`。在线无法证明授权。设备序号仅用于本次展示。
- `storage` 按逻辑区域给出 `mounted`、`identity_verified`、`free_bytes` 和可选 `reserve_bytes`。不打开目录、不建库、不做回退。`environment` 取 development、testing、production、sandbox。
- `services` 兼容服务管理器状态中的 web 和 runtime 的 `ready`，可追加调度、连接器等就绪证据。禁止转发原始服务字典、日志或主机信息。
- `business` 按类别提供观测 `state`、可选 `count` 和 `depends_on` 数组，例如 `["bridge", "service.scheduler", "storage.warehouse"]`。可选 `client_id` 关联唯一匹配的本次设备，重复或缺失时标为未知，拒绝按易变序号关联。仅关联显式依赖。`impact[].possible_blockers` 供排查，不能据此认定故障原因。`unknown` 包括缺测和无法解析的依赖。`healthy` 仅描述已提供的检查范围。

快照分流回归见 `tests/research_web/test_system_diagnostic_denial.py`。离线诊断和网关权限回归见 `tests/research_web/test_multiuser_gateway.py`。实际快照、页面和各平台运行证据须分别验收。
