# 报告模块第四阶段 4B：统一报告库、知识库增量入库与跨期观点验证复盘

2026-12-19，Mac mini，RWB Web 功能开发。依据《报告模块产品设计与改造方案》第 25–27 项及第 30 项权限一致性要求，交付第四阶段第二批（4B）：统一报告库多维检索（严格复用 4A 权限引擎）、定稿可配置自动/手动增量入库与结构化提取、可量化与定性研究观点分离登记、到期验证与错误归因复盘，以及「最早判断溯源」时间线查询。

## 变更范围

- **后端**（`app/research_web/report_workflows/knowledge_views.py`、`report_workflow_routes.py`）：
  - 新增 `GET/PUT /api/research/report-workflows/{workflow_id}/knowledge-policy` 与 `POST /api/research/report-runs/{run_id}/knowledge-ingest`：配置定稿自动入库范围（正式报告/章节/图表数据/研究观点/研究方法；草稿/批注/底稿独立开关），默认阻止未定稿入库（HTTP 409），从 `.docx`/`.md` 增量提取章节、图表引用与研究观点并保留原件版本 SHA-256 及后续修订说明。
  - 新增 `GET /api/research/report-library/search`：按空间、标的、行业、标签、作者、项目、报告期与关键词组合检索，默认优先展示每期最新正式版本，并复用 `collaboration_acl.evaluate_run_access` 确保撤权后报告库与观点溯源同步拒访。
  - 新增 `GET /api/research/report-viewpoints`、`GET /api/research/report-viewpoints/trace`、`PATCH /api/research/report-viewpoints/{viewpoint_id}` 与 `POST /api/research/report-viewpoints/{viewpoint_id}/verify`：自动区分可量化与定性待确认观点，输出样本/可量化/到期/胜率/归因评分卡与「最早判断溯源」时间线（含原句、版本、证据与后续更正说明）。无新增第三方依赖。
- **前端**（`ReportKnowledgeInsightsPanel.tsx`、`ReportDesk.tsx`、`ReportsWorkspace.tsx`、`ReportEditor.tsx`、`report-editor-api.ts`）：在配置页挂载知识库入库策略，在生产页与编辑器右栏挂载一键增量入库与观点提取，在报告库挂载统一多维检索与跨期观点验证溯源面板，严格遵循 `UI_STANDARDS.md` 零新增裸值。

## 验证与未验证项

- 本机 macOS 验证：Python 4B 全链路集成测试（覆盖草稿入库默认阻断、两期周报定稿入库并自动区分可量化与定性观点、到期验证与更正说明留痕、「最早在哪一期判断宽基 ETF 净流入放缓」时间线溯源、以及 4A 共享与撤权后报告库和观点溯源同步生效）、API 参数文档与文档中心快照回归（567 操作）、Node 24.19 架构与 4B 契约测试、Design Token 零新增裸值审计、`dev_preview.py build-ui` 与 `18088` 实时挂载探测、Ruff/Black/isort/mypy 与仓库约束门禁。
- 未验证项：第四阶段收尾批次 4C（可复用多目标交付方案与局部重试）随后推进；Windows / Linux 原生验收保持 `NOT_RUN`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在现有报告配置/生产页、编辑器右栏与报告库（ReportDesk）挂载 ReportKnowledgeInsightsPanel.tsx，完全沿用既有壳层组件与样式 Token。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"knowledge_views.py 复用既有 ReportWorkflowCatalog、4A collaboration_acl 权限引擎与 OfficeDocument 解析，仅在账号存储根下新增 report-knowledge/store.json，不引入外部服务或新依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 /api/research 前缀下新增 8 个知识库入库策略、增量提取、统一报告库检索与跨期观点验证溯源端点，沿用同一报告工作流账号权限、OpenAPI 参数文档与 CSRF 边界。","diagrams":[]} -->
