# 报告模块第二阶段 2C：数据绑定确认、跨期智能更新与写作风格规则库

2026-12-19，Mac mini，RWB Web 功能开发。依据《报告模块产品设计与改造方案》第 9、12、15、36 项，交付第二阶段第三批（2C）：集中数据绑定与歧义确认工作台、基于新期次 Excel 底稿的跨期智能更新与正负反转定位，以及写作风格与人工修改长期规则库。

## 变更范围

- **后端**（`app/research_web/report_workflows/smart_update.py`、`smart_templates.py`、`editor.py`、`report_workflow_routes.py`）：
  - 在模板提取中识别嵌入图片图表对象并默认保留原图待关联；新增 `PATCH /api/research/report-templates/{template_id}/bindings` 集中保存槽位/图表/图片绑定确认。
  - 新增 `POST /api/research/report-templates/{template_id}/smart-update` 与 `POST /api/research/report-runs/{run_id}/smart-update/apply-item`：保留上期 `.docx` 原生排版、可编辑原生图表及未确认原图字节；按 `confirm_each`/`classified_default`/`auto` 更新权限执行数值与图表刷新，精确检测指标正负/方向反转并定位受影响正文、标题与图表标题供逐项采纳或忽略。
  - 新增 `GET/POST/PATCH/DELETE /api/research/report-style-rules`：支持手工编写或从修改前后对比自动提炼偏好建议（提炼项初始为 `proposed`，须用户显式确认生效后才在后续期次及外部 Harness Agent 派单时带入 `task.style_rules`）。无新增第三方依赖。
- **前端**（`ReportBindingUpdateModals.tsx`、`ReportStyleRulesPanel.tsx`、`ReportTemplateLibrary.tsx`、`ReportsWorkspace.tsx`、`ReportEditor.tsx`、`report-editor-api.ts`）：在智能模板库接入「绑定确认」与「智能更新」弹窗，在模板库新增「风格与长期规则」视图，在编辑器右栏接入「智能更新核对」卡片（定位/采纳/忽略）及「沉淀本次修改为长期规则」入口。

## 验证与未验证项

- 本机 macOS 验证：真实华安 ETF 周报历史多期 `.docx` + `周报图表.xlsx`/`周报数据.xlsx` 跨期更新与正负反转实测（含原生图表可编辑性与未确认原图字节一致核验）、Python 2C 集成测试与 2B/2A 回归、Node 24.19 前端契约测试、Design Token 零新增裸值审计、`dev_preview.py build-ui` 与 `18088` 实时挂载、Ruff/Black/isort/mypy 与仓库架构约束门禁。
- 未验证项：当期 Wind Excel 实盘重算与日常外部 Agent 实例联调按业务就绪后补验；Windows / Linux 原生验收保持 `NOT_RUN`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在现有报告模板库与编辑器 React 视图中新增数据绑定确认弹窗、跨期智能更新弹窗、风格规则库与右栏更新核对卡片，完全沿用既有壳层组件与样式 Token。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"smart_update.py 复用既有 OfficeDocument 原地编辑与原生图表刷新及 editor._create_editor_run 期次管理，仅在账号存储根下新增 style-rules.json，不引入外部服务或新依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 /api/research 前缀下新增 7 个绑定确认、跨期更新与风格规则端点，沿用同一报告工作流账号权限与 CSRF 边界。","diagrams":[]} -->
