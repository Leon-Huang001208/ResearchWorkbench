# 常驻服务可选 `openbb_python`（`RWB_OPENBB_PYTHON`）持久化与状态可见性

macOS Web。本次交付将可选外部 OpenBB Python 解释器配置纳入常驻单点配置与生命周期闭环，解决此前经 `LaunchAgent` 重启或后续无环境变量滚动部署后 `RWB_OPENBB_PYTHON` 丢失导致美股财报返回 `missing_dependency` 的问题：

1. **配置持久化与校验（`research_workbench_entrypoint/resident/deploy.py`、`controller.py`）**：
   - `resident/service.json` 新增可选 `openbb_python` 字段（默认 `""`，不写死任何宿主机路径）；
   - `rwb resident deploy` 支持 `--openbb-python <绝对可执行路径>`（空串 `""` 显式清除）或部署进程环境变量 `RWB_OPENBB_PYTHON` 自动持久化，相对/不存在/不可执行/含控制字符路径 fail-closed 返回 `resident_openbb_python_invalid`；
   - `_start_web_and_runtime` 与 `_start_gateway`（含 `no_launchd=True` 与 `LaunchAgent` plist `EnvironmentVariables`）在 `deploy`、`rollback`、`recover` 全路径自动读取并注入/清理 `RWB_OPENBB_PYTHON`；`status()` 新增 `openbb_python_configured` 与 `openbb_python_ready`。
2. **多租户隔离与无路径诊断（`app/research_web/multiuser/runtime.py`、`service_manager.py`）**：
   - `RuntimePool._environment()` 仅在 `is_primary=True` 时透传 `RWB_OPENBB_PYTHON`，非主租户继续严格隔离；
   - `WebServiceManager.doctor()` 新增严格无路径、无凭据的 `openbb_runtime`（`configured` / `ready` / `source`）。
3. **回归测试与文档**：在 `tests/research_web/test_resident_deploy.py` 新增离线回归覆盖持久化、LaunchAgent plist、清除、非法路径拒绝、`status`、无路径 `doctor` 及多租户隔离。

Product-Progress: not-required — 属于既有常驻部署配置持久化与运维诊断补齐，不新增产品模块、独立服务或第三方依赖。

<!-- architecture-review {"group":"dual-runtime","structure":"unchanged","reason":"仅在既有 resident/service.json、deploy/rollback/recover 启动环境与 WebServiceManager.doctor() 中增加可选 openbb_python 持久化与无路径就绪诊断，不改变双运行时进程拓扑、公开安装入口或依赖锁。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"仅在 WebServiceManager.doctor() 增加 path-free 的 openbb_runtime 诊断字段，不新增 HTTP 路由、外部依赖或凭据接口。","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"仅在多用户网关 LaunchAgent/启动环境注入可选 RWB_OPENBB_PYTHON，并在 RuntimePool._environment() 严格限定仅 is_primary=True 主租户透传，非主租户隔离边界与网关架构不变。","diagrams":[]} -->
