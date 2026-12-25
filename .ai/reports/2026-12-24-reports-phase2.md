# 报告模块迭代 Phase 2（方案一：原生 Office 插件 + 极简 A4 阅读器）架构复核回执

本次 Phase 2 采用方案一：前后端均零新增第三方依赖（`package.json`、`package-lock.json`、`vite.config.mjs` 与 `shell-dist` 产物集合 100% 保持不变），在既有报告工作台与 FastAPI 壳层内新增原生 Microsoft Office Add-in（Word / Excel / PowerPoint）并将 Web 端 `ReportEditor` 简化为 A4 印刷阅读器 + 纸面内联修订 + 纯净 Claude 风格侧栏。

- **前端（`ui`）**：在 `src/entry.tsx` 导出 `mountOfficeAddin` 并新增静态入口 `app/research_web/ui/office-addin.{html,mjs}`、`src/office-addin/{office-host-bridge.ts,OfficeAddinApp.tsx}` 与 `src/styles/office-addin.css`；将 `ReportEditor.tsx` 瘦身至 284 行并抽离 `reports/editor/{ReportReaderCanvas,ReportClaudeSidebar}`，全量采用 Design Tokens（0 新增 `barePx > 3` / `#hex`）。
- **主路由壳层（`research-api`）**：在 `app/research_web/main.py` 挂载 `GET /office-addin` 与 `GET /office-addin/` 静态侧栏页面并配置受限 Office 兼容 CSP（仅允许 `appsforoffice.microsoft.com` / `ajax.aspnetcdn.com` 与 Office `frame-ancestors`），不改变任何既有认证或反跨站约束。
- **报告后端（`report-workflows`）**：新增 `app/research_web/report_workflows/office_companion.py` 与 `scripts/office_addin_sideload.py`，挂载 7 条 `/api/research/office-addin/*` 与 `/api/research/report-runs/{run_id}/{companion/apply-operations,open-in-office}` 接口，复用既有 `office_edits.py` 无损 `.docx` 写回、`revisions/` SHA-256 快照与 `X-Research-User-Action: ?1` / 定稿锁定，零 `reporting/` 或 `research_engine/` 导入。未改动 `harness_registry/`、`agent_executors.py` 或 `draft_handoff.py`。

详见 [Research Web 前端](../../docs/research-web-ui.md) 与 [API 契约](../../docs/architecture/research-web/04-api.md)。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"复用既有 shell-dist 打包产物集合与 Design Tokens，仅在 entry.tsx 导出 mountOfficeAddin 并新增 office-addin 静态入口与 reports/editor 极简阅读器/侧栏组件，零新增 npm 依赖或独立前端构建服务。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 main.py 壳层新增只读静态路由 /office-addin 与 /office-addin/ 及路由级 Office CSP 放行，未引入新认证模式、网关进程或持久化存储。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"在既有 report_workflows 模块内新增 office_companion.py 复用 office_edits.py 与 catalog 运行账本提供统一 Office/Web 伴侣流式接口与清单生成，不新增外部服务、后台守护进程或跨层依赖。","diagrams":[]} -->
