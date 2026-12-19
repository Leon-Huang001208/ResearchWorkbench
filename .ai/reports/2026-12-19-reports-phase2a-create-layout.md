# 报告模块第二阶段 2A：统一五模式新建与编辑器布局记忆

2026-12-19，Mac mini，RWB Web 功能开发。依据《报告模块产品设计与改造方案》第 5、32、33、36 项，交付第二阶段首批（2A）：统一五种报告创建入口与编辑器三种布局及按场景记忆偏好。

## 变更范围

- **后端**（`app/research_web/report_workflows/editor.py`、`app/research_web/report_workflow_routes.py`）：新增 `GET /api/research/report-runs/editor/sources`（汇总当前账号资产观察、研究档案、策略回测与研究框架）、`POST /api/research/report-runs/editor/create`（支持 `scratch`/`template`/`research`/`history` 四种建稿，自动创建并发布专题项目或沿用已有项目，服务端核验成果归属与权限）、`POST /api/research/report-runs/editor/upload`（支持上传 `.docx`/`.pptx`/`.xlsx` 原稿与可选配套 `.xlsx` 底稿，自动识别章节/段落/图表对象摘要并持久化至 `editor.creation`）。使用已锁定 `python-docx` 生成初始草稿，无新增第三方依赖。
- **前端**（`ReportCreateModal.tsx`、`ReportDesk.tsx`、`ReportEditor.tsx`、`ReportsWorkspace.tsx`、`report-editor-api.ts`、`styles/report-editor.css`）：提供统一五模式 `<GlassModal>` 新建弹窗（含模板库「以此创建」与历史期次「新一期」预填）；编辑器新增「三栏」「全屏」「对话预览」三种布局及左右侧栏独立折叠，按文档类型（Word/PPT/Excel）与审阅态在当前账号下持久化偏好。

## 验证与未验证项

- 本机 macOS 验证：Design Token 门禁（`check_ui_tokens.mjs` 0 新增裸值）、`dev_preview.py build-ui` 与 18088 挂载健康检查、Ruff/Black/isort 检查、Node 24.19 报告与布局记忆前端测试、受管 pytest 五模式集成与既有编辑器回归、文档中心与架构约束检查。
- 未验证项：第二阶段 2B（智能模板提取）与 2C（数据绑定确认与华安 ETF 周报跨期更新）按后续批次推进；Windows / Linux 原生验收保持 `NOT_RUN`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在现有报告工作台、模板库与编辑器 React 视图中增加统一新建弹窗和布局偏好持久化，沿用现有壳层组件与样式 Token。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"五模式新建与上传解析复用现有期次目录锁、OfficeDocument 解析和版本快照链路，不新增存储引擎或外部服务。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 /api/research/report-runs/editor 前缀下新增 sources、create、upload 三个端点，沿用同一账号工作流权限边界。","diagrams":[]} -->
