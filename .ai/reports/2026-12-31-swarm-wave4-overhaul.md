# Swarm Wave 4 六轨全栈打磨、可观测性、多用户治理与巨石拆解集成报告（2026-12-31）

## 交付范围与平台声明

- **宿主平台**：macOS（Mac mini 24GB），任务类型：功能增强 / 架构拆分 / 可观测性 / 多用户治理 / 前端 Token 清债，以及 macOS 本平台联合验收（Windows/Linux 实机与跨平台 CI 保持 `NOT_RUN`，由对应设备接手）。
- **分支与合并基线**：`codex/swarm-wave4-overhaul`（基线 `origin/master` `9adf65e18`，已合入 Wave 3 PR #691 与 RSI Wave 9 PR #689）。
- **六轨无冲突合流（149 个唯一文件，0 跨轨冲突）**：
  1. **`w4-ui-zero-debt`（Track A）**：将全站 CSS `barePx` 债务由 `477` 压降至 `30/30`（`bareColor=0/0`），消除 Vite `Circular chunk` 告警并将 `ws-settings` 细分为 4 个按需子包（`shell.js` ~208 KiB），落地 `WorkspaceErrorBoundary`、`Cmd/Ctrl+K` 命令面板及打印/响应式样式打磨。
  2. **`w4-fe-splits-ux`（Track B）**：拆分前端五大 TSX 巨石组件（`AssetF9View` → `src/assets/f9/`、`EventLabSection` → `src/event-lab/`、`IntelNewsWorkspace` → `src/intel/news/`、`OperationsWorkspace` → `src/operations/`、`PluginsSettingsTab` → `src/settings/plugins/`），并引入 `VirtualList` 与 `useLocalDraft`。
  3. **`w4-providers-mypy`（Track C）**：将余下直接 HTTP DataHub Provider 迁移至统一 `provider_http`，新增滑动窗口熔断器与 FinOps 命中率统计，并修复 `datahub` 与 `research_engine/ops` 全部 `mypy` 类型错误。
  4. **`w4-net-db-obs`（Track D）**：新增 `app/research_web/runtime_telemetry.py`，落地请求追踪、静态/API `ETag/304`、运行时遥测、FinOps 账本、湖缓存抖动与负缓存、慢查询日志及 SSE 心跳保活。
  5. **`w4-multiuser-sec`（Track E）**：新增 `app/research_web/multiuser/collaboration_policy.py`，落地项目级 RBAC、乐观锁、软删除/恢复与审计日志、离职成员交接、`Request-ID` 透传与限流加固，并在 `team_handoff_routes.py` 新增 5 项角色/软删/恢复/回收站/审计接口。
  6. **`w4-be-splits-devex`（Track F）**：拆分后端五大巨石（`automation/service_parts/`、`capabilities/catalog_parts/`、`logic/storage_parts/`、`research_engine/ingest/multi_asset_parts/`、`research_workbench_entrypoint/resident/_deploy_*.py`），加固常驻部署 Git 克隆与 Dockerfile 瘦身，新增 `scripts/README.md` 索引并扩展 `scripts/ci_scope.py`。

## 治理、契约与索引同步

- 在 `docs/architecture/research-web/architecture-map.json` 登记 `app/research_web/runtime_telemetry.py`、`research_workbench_entrypoint/resident/_deploy_{config,env,ops,process}.py` 以及独立私网网关 `team_handoff_routes.py` 新增的 5 项 `/api/server/team-handoff/projects/{team_id}/{project_id}/*` 接口（主 FastAPI 文档中心 OpenAPI 仍为 871 项操作）。
- 在 `docs/documentation-governance.json` 登记 `scripts/README.md`（`current`），并同步 `docs/architecture/research-web/readme-review.json`、各组模块文档、文档中心产物（`docs/manual/*` 与 `outputs/research-web-architecture/*`）、API Atlas 与 `docs/generated/py_file_index.md`。

<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"仅在 fingpt_harness/routes.py 接入 SSE 心跳保活与请求追踪上下文，不改变 Harness 编排、路由契约或安全边界。","diagrams":[]} -->
<!-- architecture-review {"group":"dual-runtime","structure":"unchanged","reason":"将 resident/deploy.py 拆分为 _deploy_{config,env,ops,process}.py、加固常驻 Git 克隆并瘦身 Dockerfile，保持单进程 8088 入口、安装脚本与容器安全边界不变。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"压降 CSS barePx 至 30/30、消除 Vite 循环分包告警、拆分五大 TSX 巨石并新增 WorkspaceErrorBoundary/VirtualList/useLocalDraft，不改变既有前端路由或静态交付架构。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"新增 runtime_telemetry.py、在 main.py 接入请求追踪/ETag/SSE 心跳并将 logic/storage.py 拆分为 logic/storage_parts/，保持既有单进程 FastAPI 拓扑与鉴权边界不变。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"迁移余下 HTTP Provider 至 provider_http、引入滑动窗口熔断器/FinOps 命中率统计与湖缓存抖动/负缓存，不改变 DataHub 拓扑、数据源契约或凭据隔离边界。","diagrams":[]} -->
<!-- architecture-review {"group":"automations","structure":"unchanged","reason":"将 automation/service.py 拆分为 automation/service_parts/ 子模块并保留既有对外服务接口，不改变调度执行或交付安全边界。","diagrams":[]} -->
<!-- architecture-review {"group":"capabilities","structure":"unchanged","reason":"将 capabilities/catalog.py 拆分为 capabilities/catalog_parts/ 子模块并保留原有公开契约，不改变能力审批、原生投影或插件沙箱边界。","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"仅对工作台相关 CSS 样式表执行 Token 降债与打印/响应式打磨，不改变资产工作台路由、数据契约或组件架构边界。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"扩展 scripts/ci_scope.py 覆盖 Wave 4 新子包并登记 scripts/README.md，保持四路分片、Project Constraints 与平台验收边界不变。","diagrams":[]} -->
<!-- architecture-review {"group":"private-multiuser","structure":"unchanged","reason":"新增 collaboration_policy.py 并在既有 team_handoff_routes.py 下扩展 5 项角色/软删/恢复/回收站/审计接口，同时加固 gateway 中间件与限流，沿用原有私网独立网关与会话隔离架构。","diagrams":[]} -->
