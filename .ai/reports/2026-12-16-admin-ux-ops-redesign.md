# 后台管理体验、多设备限流与存储清理优化交付报告（2026-12-16）

Product-Progress: not-required — 在既有设置中心（账号/用户管理/运行与用量）与私网多用户网关内补齐展示、限流分桶与安全清理能力，未变更一级导航或版本里程碑。

- **任务 ID**：`rwb-admin-ux-ops-20261216`
- **基线**：`master` `745948ca`
- **宿主与验收范围**：macOS（Mac mini）；涵盖老会话 UA 懒回填、桥接多设备分桶限流、常驻并发槽位计数修复、安全存储清理接口及用户管理/访问终端/运行与用量 React UI 重设计；Windows/Linux 保持 `NOT_RUN`。

## 变更摘要

1. **老会话 UA 懒回填**（`app/research_web/multiuser/accounts.py`、`gateway.py`）：`touch_session` 透传实时 `User-Agent`，在遇到早于升级前登录的 `未知设备 · 浏览器`（`unknown`）会话时自动按真实浏览器补全一次，不再永久显示未知设备。
2. **桥接多设备分桶限流**（`app/research_web/multiuser/security.py`、`scripts/rwb_data_bridge.py`）：将桥接限流默认提升至 `600/min`、`burst=160`，并按用户/PAT 哈希 + `X-RWB-Bridge-Client-Id` 独立分桶，消除多设备并发或行情页集中查询触发的 `rate_limited` 误报。
3. **常驻并发槽位口径修复**（`app/research_web/multiuser/gateway.py`）：在常驻主实例 + `private_pool` 模式下，`_resolve_max_instances()` 计入主账号常驻槽位并透出 `primary_resident` 与 `additional_max_instances`，消除分子含主账号而分母不含主账号的计数偏差。
4. **安全存储清理端点**（`app/research_web/operations.py`、`gateway.py`）：新增 `POST /api/research/operations/storage/cleanup`（强制校验 `X-Research-User-Action: ?1`，豁免 507 写配额），仅清理可再生 `market-cache`/`calendar_cache` 与超过 24 小时的顶层旧 `.log` 文件，严格保护活跃日志、JSON 基线、会话、研报与凭据。
5. **UI 重设计**（`UsersManagementTab.tsx`、`AccountHistoryWorkspace.tsx`、`OperationsWorkspace.tsx`、`settings-panel.css`、`phase3-ops-overlays.css`）：遵循 `UI_STANDARDS.md`（零圆点、零外框、纯令牌），在用户管理列表与抽屉补全存储/终端/数据节点概览与配额编辑并修宽邮箱输入，收紧访问终端列表排版，取消主账号运行与用量页的误导性红条配额告警并增加两步确认清理入口。

## 结构复核

<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","diagrams":[],"reason":"在既有 multiuser/accounts.py、security.py、gateway.py 中优化会话 UA 懒回填、桥接限流分桶与槽位汇总字段，不新增运行进程、外部数据库或跨用户数据流。"} -->
<!-- architecture-review {"group":"operations","structure":"unchanged","diagrams":[],"reason":"在既有 app/research_web/operations.py 运维路由下新增 POST /api/research/operations/storage/cleanup，严格限定可再生缓存与 24h 前旧日志白名单，已登记至 architecture-map.json 与 04-api.md，不改变既有服务或存储拓扑。"} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","diagrams":[],"reason":"复用既有 React 设置中心与运维工作区及标准组件重设计排版并接入清理按钮，不新增一级路由、前端依赖或新的后端代理通道。"} -->
