# 常驻服务可选 `local_data_read_enabled`（`RWB_LOCAL_DATA_READ_ENABLED`）持久化与主租户透传

macOS Web。本次交付将 WorkDisk PIT 统一研究湖只读优先命中开关纳入常驻配置单点持久化与生命周期闭环，解决此前经 `LaunchAgent` 或多用户网关拉起 `8088` 后 `RWB_LOCAL_DATA_READ_ENABLED` 被白名单过滤、无法持久化生效的问题：

1. **配置持久化与生命周期闭环（`research_workbench_entrypoint/resident/deploy.py`、`controller.py`）**：
   - `resident/service.json` 新增可选布尔字段 `local_data_read_enabled`（默认 `false`）；
   - `rwb resident deploy` 支持 `--local-data-read` / `--no-local-data-read`（或由部署进程环境变量 `RWB_LOCAL_DATA_READ_ENABLED` 自动采用），变更开关时在同 SHA 重部署下不短路，Phase 2 失败自动回滚同步恢复旧开关；
   - `_start_web_and_runtime` 与 `_start_gateway`（含 `no_launchd=True` 与 `LaunchAgent` plist `EnvironmentVariables`）在 `deploy`、`rollback`、`recover` 全路径自动注入或清理 `RWB_LOCAL_DATA_READ_ENABLED=1`；`status()` 新增 `local_data_read_enabled`。
2. **多租户隔离（`app/research_web/multiuser/runtime.py`）**：
   - `RuntimePool._env()` 严格限定仅 `is_primary=True` 主租户透传 `RWB_LOCAL_DATA_READ_ENABLED=1`，非主租户保持严格隔离。
3. **回归测试与文档**：在 `tests/research_web/test_resident_deploy.py` 新增离线回归覆盖默认值、开关切换不短路、LaunchAgent plist 注入、`status` 输出、主租户/非主租户隔离与 CLI 参数解析。

Product-Progress: not-required — 属于既有常驻部署开关持久化与主租户环境变量白名单补齐，不新增产品模块、独立服务或第三方依赖。

<!-- architecture-review {"group":"dual-runtime","structure":"unchanged","reason":"仅在既有 resident/service.json 与 deploy/rollback/recover 启动环境中增加可选布尔项 local_data_read_enabled 持久化与 RWB_LOCAL_DATA_READ_ENABLED 注入，不改变双运行时进程拓扑、公开安装入口或依赖锁。","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"仅在多用户网关 LaunchAgent/启动环境注入可选 RWB_LOCAL_DATA_READ_ENABLED=1，并在 RuntimePool._env() 严格限定仅 is_primary=True 主租户透传，非主租户隔离边界与网关架构不变。","diagrams":[]} -->
