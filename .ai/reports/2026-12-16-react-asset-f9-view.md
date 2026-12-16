# 2026-12-16 资产 F9 深度资料工作台原生 React 迁移

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"将资产 F9 深度资料工作台从原生 innerHTML 控制器（asset-f9-view.mjs）迁移为原生 React 组件 AssetF9View.tsx（配纯逻辑模块 asset-f9-model.ts 与全 Token 样式 asset-f9.css），经 AssetWorkspace.tsx、asset-page-bridge.mjs、shell-bridge.mjs 与 app.mjs 完成受控桥接，并在 [data-rwb-react-f9=\"true\"] 挂载时自动隔离旧版 createAssetF9Controller DOM 覆写与按键双触发（保留旧导出供既有契约单测兼容）；全面复用标准组件库、ECharts 原地主题同步、AbortController 切股竞态取消与 .rwb-settings-modal 快捷键保护，不改动后端路由、拓扑、权限边界或依赖。","diagrams":[]} -->

Product-Progress: not-required — 资产工作台既有 F9 深度资料视图（固定信息顶栏、9 类多资产专题、七维共振弹窗与 PIT 实证页）原生 React 迁移与 UI_STANDARDS 对齐，无新增产品模块、后端接口或依赖变更。

- **宿主平台与任务类型**：macOS（Mac mini）Web 前端原生 React 迁移（功能开发 / UI 重构）；验收范围为本机 macOS UI 构建、UI Token 预算门禁、路由完整性守门、文档治理检查、项目约束检查及全量相关前端单测（含 `RWB_REQUIRE_SHELL_DIST=1` 及无 `shell-dist/` 预构建跳过路径）；Windows / Linux 保持 `NOT_RUN`。
- **核心改动**：
  - 新增 `app/research_web/ui_frontend/src/asset-f9-model.ts`、`app/research_web/ui_frontend/src/AssetF9View.tsx` 与 `app/research_web/ui_frontend/src/styles/asset-f9.css`，经 `entry.tsx` 导出 `AssetF9View`；零 `.innerHTML`、零 `dangerouslySetInnerHTML`、零手写内联 `<svg>`、零状态圆点、零新增裸 `px > 3px` 或裸 `#hex`，完整复用 `Button`、`TightSelect`、`Badge`、`StatusBanner`、`StateView`、`RefreshButton`、`GlassModal`、`ShellIcon` 与 `sanitizeHref`。
  - 原生实现全部 F9 能力：F5/F9 固定顶栏与自选板块下拉（含行内新建）、股票 9 页签（速览/财务/资金/股东/资讯/公告/资料/研报/PIT实证）与 ETF/基金/指数/债券/期货/商品多资产自适应页签、财务报告期 `TightSelect` 筛选、财务/两融双轴 ECharts 原地更新与主题同步、七维共振 `GlassModal`（含 PIT 回填与右脑 `research-wiki` Era 插槽）、PIT `AbortController` 切股取消与静默刷新，以及带 `.rwb-settings-modal` 守卫的 `F9` / `F5` / `Escape` 快捷键。
  - 更新 `AssetWorkspace.tsx`、`workspace-types.ts`、`asset-page-bridge.mjs`、`shell-bridge.mjs`、`app.mjs` 与 `asset-f9-view.mjs`：通过 `[data-rwb-react-f9="true"]` 隔离旧版控制器 DOM 覆写与双触发，保持 `asset-f9-view.mjs` 全部导出与既有单测零回归，`app.mjs` 保持 256 KiB 以内。
  - 新增 `tests/javascript/research_web_asset_f9_react.test.mjs`（规范 `RWB_REQUIRE_SHELL_DIST` 预构建跳过守卫），覆盖静态规范、旧控制器隔离、全页签交互、快捷键与设置弹窗守卫、XSS 链接拦截、ECharts 原地更新、多资产适配与 PIT `AbortController` 竞态取消。
- **未验证项**：Windows / Linux 原生与 Docker 产品验收保持 `NOT_RUN`。
