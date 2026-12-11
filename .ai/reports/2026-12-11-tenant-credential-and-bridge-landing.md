# 非主租户凭据目录隔离与未连接本机数据源引导修复（2026-12-11）

- **范围**：
  1. **修复非主租户启动死锁（`app/research_web/multiuser/runtime.py`）**：
     - 在 `RuntimePool._start` 与 `_restart` 中为非主租户创建独立私有目录 `users/<user_id>/credentials`（`0o700`，位于 `research-web/` 数据目录之外）并通过 `RESEARCH_CREDENTIAL_HOME` 注入租户子进程环境，复用 `PrivateFileCredentialBackend`，避免后台 LaunchAgent / 锁屏 macOS 下退回系统钥匙串 `SecItemAdd` 弹窗死锁并保障租户凭据物理隔离。
  2. **未连接本机数据源时的明确状态与首次登录引导（`multiuser/gateway.py`、`datahub/broker.py`、`discovery/reading.py`、`ui/app.mjs`、`ui/server/accounts.mjs`、`ui/discovery.mjs`、`ui/global-quick-search.mjs`、`IntelWorkspace.tsx`、`phase3-intel.css`）**：
     - `GET /api/server/data-bridge/status` 补充返回 `required`（主账号 `false`、非主租户 `true`）；浏览器无深链进入且 `required && !connected` 时，每会话自动落地 `#/account` 完成启动包与令牌配置（新登录自动重置会话标记）。
     - `broker.resolve` 与 `discovery.reading.build_feed` 在非主租户桥接离线时返回 `local_data_bridge_offline`（HTTP 503）；实时资讯空态与底部行情栏据此展示温和的 `#/account` 配置引导与「重新检测」。
- **架构影响核查**：复用既有 `PrivateFileCredentialBackend`、`#/account` 页面与 `GET /api/server/data-bridge/status` 端点，未新增进程、数据库或外部依赖。

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"Injected per-tenant 0700 RESEARCH_CREDENTIAL_HOME outside research-web data root in multiuser/runtime.py to avoid macOS Keychain GUI deadlocks, and added required boolean to GET /api/server/data-bridge/status in gateway.py without adding processes or stores.","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"Returned explicit StoreError code local_data_bridge_offline (503) in datahub/broker.py when every implemented enabled candidate source is blocked by offline tenant data bridge, preserving all existing provider routing and isolation contracts.","diagrams":[]} -->
<!-- architecture-review {"group":"discovery","structure":"unchanged","reason":"Returned explicit DiscoveryError code local_data_bridge_offline (503) in discovery/reading.py when all lanes are unavailable due to an offline required tenant data bridge, leaving non-bridge error behavior unchanged.","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"Added session-scoped auto-landing to #/account for unbridged non-primary tenants in ui/app.mjs and calm bridge_offline guidance in discovery.mjs, IntelWorkspace.tsx, phase3-intel.css, and global-quick-search.mjs using existing design tokens with zero new token debt.","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"Aligned 10 retired DataHub tool names in ui/asset-datahub.mjs, ui/asset-news.mjs, and ui/market.mjs to the canonical 47-tool task_contracts.TASKS names and added a static contract test in test_mcp_task_contracts.py without changing routes or architecture.","diagrams":[]} -->
