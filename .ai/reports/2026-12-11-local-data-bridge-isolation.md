# 非主租户全数据源隔离与每用户本机 Data Bridge 交付报告（2026-12-11）

- **范围**：
  1. **服务端全数据源强隔离（`tenant_policy.py`、`datahub/catalog.py`、`datahub/providers.py`、`datahub/providers_wind.py`、`datahub/providers_wind_api.py`、`datahub/probes.py`、`datahub/__init__.py`）**：
     - 对所有非主租户（`RWB_TENANT_MODE=1` 且 `RWB_TENANT_PRIMARY!=1`）启用 `local_data_bridge_required()`：服务端严禁发出任何 DataHub 外部数据查询、凭据读取或宿主桌面终端（Wind/Excel/天软/iFinD/公开源等）调用。
     - 当该用户的本机桥接离线时，全部 DataHub 数据源在目录与探测中均为 `blocked_config` / `unavailable`；仅当本人本机桥接在线并上报可用源列表时，开放对应数据源并全部转发至用户本人电脑执行。
     - 主租户（`RWB_TENANT_PRIMARY=1`）与单用户本地运行保持既有行为不变。
  2. **网关每用户桥接中枢（`multiuser/data_bridge.py`、`gateway.py`、`runtime.py`、`resident_binding.py`、`resident.py`、`__main__.py`、`datahub/bridge_client.py`）**：
     - 复用个人可吊销 Bearer PAT（`mcp_api_tokens`）实现 HTTPS 长轮询（`/api/server/data-bridge/{poll,result,disconnect,status}`），天然穿透多层反向代理且空闲不占用租户后端实例槽位。
     - 租户后端经内部回环接口（`/api/server/internal/data-bridge/{status,query}`）携带 `X-RWB-Tenant-User` 与 `X-RWB-Tenant-Gateway-Key` 回调网关，网关经 `verify_tenant_key()` 恒定时间校验后仅派发至同一 `user_id` 本人的桥接客户端，绝不跨用户共享。
  3. **跨平台单文件本机客户端（`scripts/rwb_data_bridge.py`）与回归测试（`tests/research_web/test_local_data_bridge.py`）**：
     - 仅依赖 Python 标准库（零第三方安装），自动支持完整本地 RWB DataHub 模式（`rwb`）与零安装独立模式（`standalone`），用户可在 Windows/macOS 电脑一键使用自己的 Wind、天软、AkShare、BaoStock 等全部数据源同时服务 Web 端与 `/mcp/harness`。
- **架构影响核查**：复用既有网关进程与 `accounts.sqlite3` 令牌表，未新增服务端进程、数据库或第三方依赖。

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"Added in-memory per-user LocalDataBridgeBroker in multiuser/data_bridge.py and 6 explicit gateway routes (/api/server/data-bridge/* and /api/server/internal/data-bridge/*) reusing existing Bearer PATs and tenant gateway keys without adding processes, databases, or external dependencies.","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"Enforced local_data_bridge_required() across datahub catalog, providers.fetch/probe, Wind adapters, probes, and asset directory so non-primary tenants route 100% of data source queries strictly to their own workstation bridge via bridge_client.py while keeping primary/local behavior intact.","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"Registered tests/research_web/test_local_data_bridge.py in scripts/select_ci_pytest_shard.py and updated selector count assertions (299 -> 300) in test_select_ci_pytest_shard.py and actions_quota_governance.test.mjs.","diagrams":[]} -->
