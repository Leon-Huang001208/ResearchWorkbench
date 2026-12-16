# 第 19 问 · 同一用户多设备协同交付报告（2026-12-16）

Product-Progress: not-required — 在既有账号、设置与本地研报页内增强多设备桥接列表与访问终端管理，未改变一级导航模块或产品版本里程碑。

- **任务 ID**：`rwb-q19-multi-device-20261216`
- **基线**：`master` `8fcaec88`
- **宿主与验收范围**：macOS（Mac mini）；涵盖多设备并发桥接、能力路由、访问终端明细与单台撤销、React 多设备与移动端适配及离线回归；Windows 专有数据节点（Wind/Office）保持 `NOT_RUN`。

## 变更摘要

1. **多设备桥接注册表与按能力路由**（`app/research_web/multiuser/data_bridge.py`、`gateway.py`）：
   - 将每用户单槽位升级为最多 8 台并发在线设备注册表，消除同账号多机（如 Mac mini + MacBook Pro）运行 `rwb_data_bridge.py` 互踢。
   - 支持设备名称（`device_name`）与角色（`primary` / `data` / `compute`）、按数据源与研报挂载自动选路、显式 `client_id` 定向调用（目标离线返回 `bridge_device_offline`，绝不暗中切管理员或其他账号）、单台断开连接，以及 `executed_by` 溯源返回。
   - 保持既有 `personal_valuation` 单绑定 fail-closed 安全不变量与全部旧字段向后兼容。
2. **访问终端明细与单台撤销**（`app/research_web/multiuser/accounts.py`、`gateway.py`）：
   - 经用户明确授权，在 `sessions` 表无损增量新增 `session_id` / `device_label` / `device_type` / `last_seen_at` 非敏感元数据列（不存原始 UA 或密文）。
   - 新增 `GET /api/server/me/sessions` 与 `DELETE /api/server/me/sessions/{session_id}`，清晰区分 Mac mini / MacBook Pro / iPhone 等访问终端并支持单台下线。
3. **助手客户端升级 v2.4.0**（`scripts/rwb_data_bridge.py`）：
   - 持久化稳定设备 ID 至 `~/.rwb-bridge/device-id`，新增 `--device-name` / `--device-role`，本地缓存命中回报 `local_cache_cached_at` / `local_cache_age_seconds` / `local_cache_ttl_seconds`。
4. **React 多设备与 iPhone 响应式视图**（`AccountHistoryWorkspace.tsx`、`SettingsWorkbench.tsx`、`ReportsWorkspace.tsx`、`phase3-ops-overlays.css`）：
   - 账号/设置页展示多台在线数据节点（单台测源/清缓存/断开）、访问终端列表（单台下线）与连接诊断；本地研报页标注来源设备并支持多挂载设备切换；遵循 `UI_STANDARDS.md` 零圆点与移动端触控规范。

## 结构复核

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","diagrams":[],"reason":"在既有私网多用户网关与 LocalDataBridgeBroker 内扩展每用户多设备注册表与访问终端会话元数据列，不新增独立运行进程、外部数据库、研究引擎或跨用户数据边，既有网关与租户隔离拓扑不变。"} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","diagrams":[],"reason":"复用既有 React 账号/设置/本地研报工作区与标准组件展示多台在线节点与访问终端明细，不新增路由页、外部前端依赖或新的后端代理链路。"} -->
