# 报告模块第三阶段 3C：八维自动质检、六项独立状态机与审阅三视图

2026-12-19，Mac mini，RWB Web 功能开发。依据《报告模块产品设计与改造方案》第 22、23、36 项，交付第三阶段收尾批次（3C）：8 维可配置质量检查与正文/底稿方向冲突定位、问题原地采纳修复与非阻断缺项带说明接受、绑定文件 SHA-256 版本的 6 项独立状态机（修复历史允许 `blocked_data` 静默定稿缺陷），以及版本差异与原位批注审阅视图。

## 变更范围

- **后端**（`app/research_web/report_workflows/quality_gates.py`、`external_harness.py`、`report_workflow_routes.py`）：
  - 新增 `GET/PUT /api/research/report-workflows/{workflow_id}/quality-policy`：配置数据准确性、时效性、内容一致性、研究逻辑、来源引用、写作质量、视觉排版与文件完整性 8 项规则及审阅定稿模式。
  - 新增 `POST /api/research/report-runs/{run_id}/quality-check` 与 `POST /api/research/report-runs/{run_id}/quality-issues/{issue_id}/resolve`：对 `.docx`/`.xlsx` 执行文件完整性、方向冲突（如正文净流入 vs 底稿净流出）、占位符、重复段落与可选缺项检查并精确定位 `object_id`；支持一键原地修复写回或对非阻断缺项登记接受理由放行，严格拒绝跳过 `blocker`（HTTP 409）。
  - 新增 `GET /api/research/report-runs/{run_id}/review-pack` 与 `POST/PATCH /api/research/report-runs/{run_id}/annotations*`：输出 6 项独立状态（数据核验、内容质量、文件质量、人工审阅、正式定稿、实际交付）、修订差异对比与原位段落批注前后文复核记录。
  - 在 `external_harness.py::review_run` 定稿路径接入 `assert_can_finalize`，严格阻断 `data_status=blocked_data` 或存在未解决 `blocker` 的期次定稿。无新增第三方依赖。
- **前端**（`ReportQualityReviewPanel.tsx`、`ReportsWorkspace.tsx`、`ReportEditor.tsx`、`report-editor-api.ts`）：在固定报告配置页挂载 8 维质检配置，在生产页与编辑器右栏挂载 6 项独立状态条、一键运行 8 维质检及「问题 / 差异 / 批注」审阅切换，严格遵循 `UI_STANDARDS.md` 零新增裸值。

## 验证与未验证项

- 本机 macOS 验证：Python 3C 集成测试（覆盖 8 维质检配置、正文净流入 vs 底稿净流出冲突定位、阻断定稿拦截、阻断项禁止豁免、原位批注、采纳修复写回与差异视图、附录可选缺项带说明接受与 6 项状态定稿）、API 参数文档与文档中心快照回归（550 操作）、Node 24.19 架构与 3C 契约测试、Design Token 零新增裸值审计、`dev_preview.py build-ui` 与 `18088` 实时挂载探测、Ruff/Black/isort/mypy 与仓库约束门禁。
- 未验证项：第四阶段实时协作、细粒度权限、知识库观点跨期验证与批量多渠道交付待后续推进；Windows / Linux 原生验收保持 `NOT_RUN`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在现有固定报告配置/生产页与编辑器右栏挂载 ReportQualityReviewPanel.tsx（8 维质检配置、6 项独立状态条与问题/差异/批注审阅视图），完全沿用既有壳层组件与样式 Token。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"quality_gates.py 复用既有 ReportWorkflowCatalog 锁、OfficeDocument 原地读写与 editor._save 版本记录，仅在账号存储根下新增 report-quality-gates/policies.json，不引入外部服务或新依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 /api/research 前缀下新增 7 个质检策略、自动检查、问题处理、审阅包与原位批注端点，沿用同一报告工作流账号权限、OpenAPI 参数文档与 CSRF 边界。","diagrams":[]} -->
