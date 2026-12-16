# 2026-12-16 资产 K 线工具栏右侧工具组与主图指标 Tight B 下拉收口

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅调整 K 线工具栏内部排版（左侧周期、右侧工具组右对齐）并将 MA/BOLL/裸K 收拢为既有 Tight B 无边框液态下拉，同时将对比/标注浮层改为右缘对齐，不改动模块拓扑、路由、后端契约或依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"仅在 asset-chart.mjs 复用既有 Tight B 下拉与 overlay 状态切换（保留 data-asset-chart-action=\"overlay-*\" 契约），工作台数据流、端点和资产桥接边界均无变更。","diagrams":[]} -->

Product-Progress: not-required — 针对既有资产 K 线工具栏的排版与下拉收口精修，无新增产品模块或用户流程变更。

- **宿主平台与任务类型**：macOS（Mac mini）Web 前端布局/交互精修；验收范围为本机 macOS 静态门禁、前端单测、无头 Chrome 实机截屏与 GitHub macOS/通用 CI；Windows/Linux 保持 `NOT_RUN`。
- **结构决策（`ui`）**：在 [asset-chart.mjs](../../app/research_web/ui/asset-chart.mjs)、[appearance.css](../../app/research_web/ui/appearance.css) 与 [asset-layout.css](../../app/research_web/ui/asset-layout.css) 中新增 `.kline-toolbar-tools` 右对齐容器收纳 `前复权`、`MA/BOLL/裸K`（复用 `renderKlineTightDropdown` 并保留 `data-asset-chart-action="overlay-*"` 与 `.rwb-sr-only` `<select>` 契约）、`对比` 与 `标注`，`对比`/`标注` 面板改为 `right: 0; left: auto` 向内展开。
- **未验证项**：Windows / Linux 原生及 Docker 产品验收保持 `NOT_RUN`。
