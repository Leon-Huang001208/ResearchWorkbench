# 研报模块统一左树导航、通用文档工作室、开放外部 Agent 与 PDF 预览复核

macOS Web。本次交付重构了 Research Web 研报模块的前端工作台与文档工作室交互，并补齐通用文档挂载、开放外部 Agent 执行层及无头 LibreOffice PDF/分页图预览：

1. **前端信息架构与文档工作室（`ui`）**：新增 `ReportNavShell.tsx` 统一左树导航与右画布布局，收敛顶栏并去除嵌套子页；`ReportDesk.tsx`、`ReportsWorkspace.tsx`、`ReportEditor.tsx`、`ReportExternalAgentsModal.tsx` 与 `report-editor.css`/`reports.css` 遵循 `UI_STANDARDS.md` 令牌与组件规范，支持点击任意有效报告直达三栏文档工作室（居中白纸行内编辑、文档大纲、文档编辑/PDF 预览切换及右侧 Cursor 风格外部 Agent 助手）。
2. **后端文档挂载、开放外部 Agent 与 PDF 预览（`report-workflows`）**：`office_edits.py` 扩展支持 `.md/.markdown` 段落级解析与回写；`editor.py` 新增 `/editor/open` 无损挂载已有期次成品或项目模板/大纲底稿；新增 `agent_executors.py`（9 个内置/自动发现外部 Agent + 无限自定义 CLI/桌面端/OpenAI 兼容/Webhook，`shell=False` 与 `0600` 凭据隔离）与 `document_preview.py`（无头 LibreOffice + 临时目录 macOS CJK Fontconfig 配置渲染 PDF 与 144 DPI 分页图）；`report_workflow_routes.py` 挂载 15 条端点并同步 `04-api.md` 与文档中心。
3. **CI 分片登记（`verification-workflow`）**：向 `scripts/select_ci_pytest_shard.py`、`scripts/ci_scope.py`、`scripts/ci_pytest_weights.json` 与 `tests/javascript/actions_quota_governance.test.mjs` 登记 `tests/research_web/test_report_external_agents_and_preview.py`（324 → 325），不新增 CI job、runner 或依赖。

Product-Progress: not-required — 既有研报模块 UI 重构与报告工作流能力完善，复用现有 FastAPI/React 架构、依赖与安装契约。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 Research Web 研报路由下以 ReportNavShell 与 ReportEditor 收敛前端交互，遵循现有壳层、状态模型与 UI_STANDARDS 令牌，不改变前端构建链路或全局布局拓扑。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"在既有 app/research_web/report_workflows/ 包内新增 agent_executors.py 与 document_preview.py 并挂载至既有 report_workflow_routes.py，复用目录锁、凭据隔离与无符号链接校验，不新增独立服务或数据库。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"仅将新增离线测试 test_report_external_agents_and_preview.py 登记至既有 4 路 pytest 分片、精确范围与权重表（324 -> 325），不改动 GitHub workflow 拓扑、runner、依赖或超时。","diagrams":[]} -->
