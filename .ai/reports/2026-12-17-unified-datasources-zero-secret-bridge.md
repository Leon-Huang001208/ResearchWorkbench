# 统一「设置 / 数据源」页与 Zero-Server-Secret 本机桥接配置执行（Phase 1）

日期：2026-12-17。任务：`rwb-unified-datasources-bridge-20261217`；宿主：macOS Mac mini。

## 变更范围与架构边界

- **Zero-Server-Secret 网关路由（`private-multiuser`）**：
  - `app/research_web/multiuser/gateway.py` 新增 `GET /api/server/data-bridge/sources`、`GET/PUT/DELETE /api/server/data-bridge/sources/{source_id}/configuration`、`POST /api/server/data-bridge/sources/{source_id}/probe`，统一带 `Cache-Control: no-store` 且在 `finally` 中即时清零请求体字典；离线或低于 v2.5 客户端分别返回 `409 local_data_bridge_offline` / `409 bridge_upgrade_required`。
  - `app/research_web/multiuser/data_bridge.py` 新增 `_PendingJob.ephemeral_secret` 瞬时擦除、`dispatch_to_devices()`（支持单台定向与全部在线设备并发广播）与 `build_unified_bridge_catalog()`（11 个商业数据源 + 52 个内置公开来源，严禁继承管理员状态）。
  - `scripts/rwb_data_bridge.py` 升级至 v2.5.0，新增 `LocalConnectionConfigStore`（`~/.rwb-bridge/connections/<canonical>.json`，POSIX `0o700`/`0o600` + `O_NOFOLLOW`，Windows 标准库 `ctypes` `advapi32` `SetSecurityInfo(..., WRITE_DAC | READ_CONTROL)` 受保护 DACL）与 `config.list` / `config.save` / `config.delete` / `source.probe` 四个免缓存控制命令。
- **统一设置页 UI（`ui`）**：
  - 新增 `LocalBridgeStatusBar.tsx`（SB-3 细线顶部状态条，零新增裸 `px`/`#hex`、零圆点）并统一 `SettingsWorkbench.tsx` 的 `DataSourcesSettingsTab` / `DataSourceInlineEditor`，普通用户与管理员共用同一套搜索、分组、展开表单、保存/测源/删除操作流与 Wind 卡片桥接指引。
  - `app/research_web/ui/app.mjs` 跳过非主用户的管理员连接拉取，旧 `TenantLocalDataSourcesPanel` 保留兼容导出。

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"沿用既有 multiuser 网关与 LocalDataBridgeHub 内存长轮询通道新增 5 条 /api/server/data-bridge/sources* 路由及本机受保护配置命令，不新增独立进程、数据库表或服务端秘密存储，系统架构图拓扑保持不变。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"统一普通用户与管理员的「设置 / 数据源」React 面板并新增 LocalBridgeStatusBar.tsx 顶栏组件，沿用既有设置中心路由与 Shell 令牌体系，不改变前端模块拓扑或主导航结构。","diagrams":[]} -->
