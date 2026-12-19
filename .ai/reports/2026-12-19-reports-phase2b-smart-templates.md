# 报告模块第二阶段 2B：智能模板提取、六维模板库与跨项目组合

2026-12-19，Mac mini，RWB Web 功能开发。依据《报告模块产品设计与改造方案》第 10、11、36 项，交付第二阶段第二批（2B）：单/多期历史报告与 Excel 底稿联合智能模板提取、三级粒度六维可复用模板库、模板槽位纠偏及跨项目组合建稿。

## 变更范围

- **后端**（`app/research_web/report_workflows/smart_templates.py`、`app/research_web/report_workflow_routes.py`）：新增智能模板分析与存储引擎（兼容 Word/PPT 标题与中文周报章节标记 `■`/`※※`、区分固定原文 `L0`/动态数值 `L2`/动态叙述 `L3`、联合 Excel 底稿识别图表外链 `auto_bound` 及数值候选 `suggested`/`ambiguous`、账号隔离落盘于 `report-templates/index.json`），并挂载 6 个路由：`GET/POST/PATCH/DELETE /api/research/report-templates`、`POST /api/research/report-templates/extract`、`POST /api/research/report-templates/{template_id}/apply`（跨项目组合应用委托 `editor.create_draft` 生成可编辑 `.docx` 初稿）。无新增第三方依赖。
- **前端**（`ReportTemplateLibrary.tsx`、`ReportsWorkspace.tsx`、`ReportCreateModal.tsx`、`report-editor-api.ts`、`styles/report-editor.css`）：在模板库视图提供智能模板库与团队只读模板双入口，支持按三级粒度与六维（视觉/结构/数据/分析/写作/生产）筛选、从历史期次或上传文件提取、弹窗内槽位角色纠偏、跨项目勾选章节/副模板组合建稿；统一新建弹窗「使用模板」接入智能模板来源。

## 验证与未验证项

- 本机 macOS 验证：三期真实华安 ETF 周报 `.docx` 与 `周报图表.xlsx`/`周报数据.xlsx` 联合提取实测（准确识别 14 章节、固定/动态槽位与图表/数值候选）、Python 集成测试与既有 2A 回归、Node 24.19 报告模板前端契约测试、Design Token 零新增裸值审计、`dev_preview.py build-ui` 与 `18088` 实时挂载探测、Ruff/Black/isort/mypy 与仓库架构约束门禁。
- 未验证项：第二阶段 2C（数据绑定确认工作台、跨期智能更新与写作风格规则继承）按下一批推进；Windows / Linux 原生验收保持 `NOT_RUN`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在现有报告工作台模板视图与新建弹窗内新增智能模板库 React 组件和严格 Token 样式，沿用既有壳层导航与 GlassModal/SegmentedControl 控件。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"智能模板引擎复用既有 OfficeDocument 解析与 editor.create_draft 建稿链路，仅在账号存储根下保存 report-templates/index.json，不新增外部服务或第三方依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 /api/research 前缀下新增 report-templates 六个路由，沿用同一报告工作流账号访问权限边界。","diagrams":[]} -->
