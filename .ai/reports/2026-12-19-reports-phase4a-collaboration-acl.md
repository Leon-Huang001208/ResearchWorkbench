# 报告模块第四阶段 4A：细粒度共享权限、分章协作与并发合稿

2026-12-19，Mac mini，RWB Web 功能开发。依据《报告模块产品设计与改造方案》第 28–30 项，交付第四阶段首批（4A）：个人默认私有与团队/项目默认成员共享策略、分享默认仅阅读 + 14 项细粒度操作授权与即时撤权、主笔分章派单同步授权、多人/Agent 并发修改冲突候选保留与原地合稿写回，以及供 4B/4C 复用的统一权限校验与 Agent 引用边界引擎。

## 变更范围

- **后端**（`app/research_web/report_workflows/collaboration_acl.py`、`report_workflow_routes.py`）：
  - 新增 `GET/PUT /api/research/report-workflows/{workflow_id}/access-policy`：配置空间类型（`personal`/`team`/`project`）、所有者、管理员个人内容访问规则与成员清单。
  - 新增 `GET /api/research/report-runs/{run_id}/collaboration`、`POST /api/research/report-runs/{run_id}/shares`、`POST /api/research/report-runs/{run_id}/shares/{grant_id}/revoke` 与 `POST /api/research/report-runs/{run_id}/access-check`：默认分享仅授予 `read` 权限，支持全组读者/策略研究员/数据复核人/联合主笔预设与自定义 15 项操作，严格隔离敏感资源（底稿公式与内部批注）；撤回后检索、预览与 Agent 引用即时拦截并保留既有交付/下载审计记录。
  - 新增 `POST /api/research/report-runs/{run_id}/chapters` 与 `POST /api/research/report-runs/{run_id}/conflicts{,/{conflict_id}/merge}`：主笔分章派单同步授予章节操作权，并发修改保留各方候选版本供有权编辑者选版合并并原地写回 `.docx`。无新增第三方依赖。
- **前端**（`ReportAccessCollabPanel.tsx`、`ReportsWorkspace.tsx`、`ReportEditor.tsx`、`report-editor-api.ts`）：在固定报告配置页挂载空间权限策略，在生产页与编辑器右栏挂载共享权限、分章协作、合稿冲突与权限实测面板，严格遵循 `UI_STANDARDS.md` 零新增裸值。

## 验证与未验证项

- 本机 macOS 验证：Python 4A 全链路集成测试（覆盖个人私有拦截、全组读者引用客户版成功且底稿公式拒访、数据复核人核对底稿通过、撤权后引用即时失效、分章派单自动授权与多人/Agent 冲突原地合稿写回）、API 参数文档与文档中心快照回归（559 操作）、Node 24.19 架构与 4A 契约测试、Design Token 零新增裸值审计、`dev_preview.py build-ui` 与 `18088` 实时挂载探测、Ruff/Black/isort/mypy 与仓库约束门禁。
- 未验证项：第四阶段 4B（统一报告库、知识库自动入库与跨期观点验证）与 4C（可复用多目标交付方案与局部重试）随后推进；Windows / Linux 原生验收保持 `NOT_RUN`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在现有固定报告配置/生产页与编辑器右栏挂载 ReportAccessCollabPanel.tsx（空间策略、细粒度共享授权、分章协作、合稿冲突与权限实测），完全沿用既有壳层组件与样式 Token。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"collaboration_acl.py 复用既有 ReportWorkflowCatalog 锁、OfficeDocument 原地读写与 editor._save 版本记录，仅在账号存储根下新增 report-collaboration/acl.json，不引入外部服务或新依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 /api/research 前缀下新增 9 个空间权限策略、细粒度共享/撤权、权限校验、分章协作与并发合稿端点，沿用同一报告工作流账号权限、OpenAPI 参数文档与 CSRF 边界。","diagrams":[]} -->
