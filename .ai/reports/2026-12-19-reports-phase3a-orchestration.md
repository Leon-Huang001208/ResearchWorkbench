# 报告模块第三阶段 3A：研究深度（L0–L5）、研究所分工协作与保存为生产流程

2026-12-19，Mac mini，RWB Web 功能开发。依据《报告模块产品设计与改造方案》第 13、16–19、36 项，交付第三阶段首批（3A）：按报告/章节/对象配置 L0–L5 研究深度与默认「遇到缺口主动补查」、主笔按复杂度决策与 13 组研究所分工、Skill/工具/研究框架四档约束、执行中动态追加单章节研究所协作与提升研究深度，以及从成功期次「保存为生产流程」复用。

## 变更范围

- **后端**（`app/research_web/report_workflows/orchestration.py`、`external_harness.py`、`editor.py`、`report_workflow_routes.py`）：
  - 新增 `GET/PUT /api/research/report-workflows/{workflow_id}/orchestration`：持久化 L0–L5 研究深度、缺口策略、主笔与分章研究所分工（复用 `capabilities/institute.py` 13 组目录）及四档能力约束（必用/推荐/可选/禁用，同范围必用/禁用冲突返回 422）。
  - 新增 `GET/POST/PATCH /api/research/report-runs/{run_id}/collaborations*`：支持执行中仅对目标章节追加研究所研究或独立审阅并动态提升研究深度，完整记录实际执行者、所用 Skill、数据源、未解决分歧，以及指定底稿暂不可读时的受影响数值且保留其他章节进度。
  - 新增 `POST /api/research/report-runs/{run_id}/save-as-workflow`：从当前期次提取步骤、分工、深度、Skill/工具与交付格式，新建或回写可复用的固定报告生产流程。
  - `external_harness.py::build_brief` 与 `editor.py::assign_agent` 自动注入编排配置、能力约束与本期动态协作任务。无新增第三方依赖。
- **前端**（`ReportOrchestrationPanel.tsx`、`ReportsWorkspace.tsx`、`ReportEditor.tsx`、`report-editor-api.ts`）：在固定报告配置页挂载研究深度、研究所分工与能力四档约束面板；在生产页与编辑器右栏挂载动态章节协作卡片与「保存为生产流程」弹窗，遵循 `UI_STANDARDS.md` 零新增裸值。

## 验证与未验证项

- 本机 macOS 验证：Python 3A 集成回归测试（覆盖 L0–L5 深度、能力冲突校验、临时追加策略组复核第三章、底稿暂不可读保留其余进度及保存为生产流程）、API 参数文档检查、文档中心快照回归、Node 24.19 前端契约测试、Design Token 零新增裸值审计、`dev_preview.py build-ui` 与 `18088` 实时挂载与 `/orchestration` 实探、Ruff/Black/isort/mypy 与仓库架构约束门禁。
- 未验证项：3B 条件触发防重入/断点续做/预算账本与 3C 八维质检/六态审阅将在后续两批依次交付；Windows / Linux 原生验收保持 `NOT_RUN`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在现有固定报告配置/生产页与编辑器右栏挂载 ReportOrchestrationPanel.tsx（研究深度、研究所分工、能力四档约束、动态协作卡片与保存为生产流程弹窗），完全沿用既有壳层组件与样式 Token。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"orchestration.py 复用既有 ReportWorkflowCatalog 锁与 runs 存储、capabilities/institute.py 13 组目录及 external_harness.py 任务单/建流能力，仅在账号存储根下新增 report-orchestration/workflows.json，不引入外部服务或新依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 /api/research 前缀下新增 6 个编排配置、期次协作与保存为生产流程端点，沿用同一报告工作流账号权限、OpenAPI 参数文档与 CSRF 边界。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"向 scripts/ci_scope.py 补齐主线已存在的 research_engine/ops/ 直接测试导入登记（test_v3_feishu_ws_and_p0_queue.py）以恢复 test_ci_scope.py 门禁通过，不修改任何 GitHub workflow、job、runner 或依赖。","diagrams":[]} -->
