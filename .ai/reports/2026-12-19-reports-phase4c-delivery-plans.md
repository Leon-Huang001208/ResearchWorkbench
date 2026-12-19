# 报告模块第四阶段 4C：可复用多目标交付方案、按目标版本与权限核对及局部重试

2026-12-19，Mac mini，RWB Web 功能开发。依据《报告模块产品设计与改造方案》第 24、30、36 项，交付第四阶段收尾批次（4C）：按报告项目保存可复用多目标交付方案（支持下载打包、个人/本机/团队报告库、知识库与飞书/企微/邮件渠道及完整+底稿/管理层摘要/客户定稿 PDF 内容子集），逐目标核对定稿状态与 4A 细粒度授权并登记不可变交付审计记录，联动更新 3C 六项状态机的 `delivery` 状态，并在部分失败时支持仅重试未成功目标。

## 变更范围

- **后端**（`app/research_web/report_workflows/delivery_plans.py`、`report_workflow_routes.py`）：
  - 新增 `GET/POST/DELETE /api/research/report-workflows/{workflow_id}/delivery-plans*`：保存与管理可复用多目标交付方案，各目标独立配置接收人、渠道、内容子集、格式与定稿要求。
  - 新增 `GET /api/research/report-runs/{run_id}/deliveries`、`POST /api/research/report-runs/{run_id}/deliveries/execute` 与 `POST /api/research/report-runs/{run_id}/deliveries/{delivery_id}/retry-failed`：逐目标执行定稿门禁与 4A `collaboration_acl.evaluate_run_access` 权限校验，成功目标登记版本 SHA-256 与不可变 `delivery_audit_records`，同步刷新 3C `six_states.delivery`；局部重试严格跳过已成功目标（`attempt_count` 不增加）并仅重投未成功目标。无新增第三方依赖。
- **前端**（`ReportDeliveryPlanPanel.tsx`、`ReportsWorkspace.tsx`、`ReportEditor.tsx`、`report-editor-api.ts`）：在配置页挂载可复用多目标交付方案管理，在生产页与编辑器右栏挂载多目标执行与一键「仅重试未成功目标」面板，严格遵循 `UI_STANDARDS.md` 零新增裸值。

## 验证与未验证项

- 本机 macOS 验证：Python 4C 全链路集成测试（覆盖三目标方案保存、未定稿客户 PDF 阻断、无权主体 4A ACL 阻断、模拟客户渠道失败后 `six_states.delivery=partial`、局部重试仅重投失败目标且已成功目标保持 `attempt_count=1`、全部完成后 `six_states.delivery=delivered` 与 4A 不可变审计记录留痕）、API 参数文档与文档中心快照回归（573 操作）、Node 24.19 架构与 4C 契约测试、Design Token 零新增裸值审计、`dev_preview.py build-ui` 与 `18088` 实时挂载探测、Ruff/Black/isort/mypy 与仓库约束门禁。
- 未验证项：Windows / Linux 原生验收与生产真实飞书/企微/邮件外发联调保持 `NOT_RUN`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在现有固定报告配置/生产页与编辑器右栏挂载 ReportDeliveryPlanPanel.tsx（可复用多目标交付方案、执行追踪与局部失败重试），完全沿用既有壳层组件与样式 Token。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"delivery_plans.py 复用既有 ReportWorkflowCatalog、4A collaboration_acl 权限与审计及 3C quality_gates 六项状态机，仅在账号存储根下新增 report-delivery-plans/plans.json，不引入外部服务或新依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 /api/research 前缀下新增 6 个交付方案、多目标执行与局部失败重试端点，沿用同一报告工作流账号权限、OpenAPI 参数文档与 CSRF 边界。","diagrams":[]} -->
