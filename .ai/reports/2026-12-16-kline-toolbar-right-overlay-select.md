# 2026-12-16 资产 K 线工具栏右侧工具组与全站 Select 精雕规范升级

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅调整 K 线工具栏内部排版（右侧工具组右对齐、MA/BOLL/裸K 下拉收拢、对比/标注右缘展开）并将全站 Select/下拉浮层（UI_STANDARDS、tokens、appearance、settings-panel、specimen）统一为下方 4px 轻浮精雕规范（光学折射边、雾化聚焦、磁吸滑块、触发器微滚字、纯明暗零装饰），不改动模块拓扑、路由、后端契约或依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"仅在 asset-chart.mjs、components.tsx 与 SettingsWorkbench.tsx 中升级下拉展开定位、双向过渡与触发器微滚字，保留既有 data-asset-chart-action=\"overlay-*\" 与 .rwb-sr-only select 契约，工作台数据流、端点和资产桥接边界均无变更。","diagrams":[]} -->

Product-Progress: not-required — 既有资产 K 线工具栏排版与全站 Select 交互视觉规范升级，无新增产品模块或用户流程变更。

- **宿主平台与任务类型**：macOS（Mac mini）Web 前端设计规范与交互精修；验收范围为本机 macOS 构建、静态门禁、前端单测、无头 Chrome 实机验收与 GitHub macOS/通用 CI；Windows/Linux 保持 `NOT_RUN`。
- **结构决策（`ui` / `workbench`）**：
  - 在 [asset-chart.mjs](../../app/research_web/ui/asset-chart.mjs)、[appearance.css](../../app/research_web/ui/appearance.css) 与 [asset-layout.css](../../app/research_web/ui/asset-layout.css) 中新增 `.kline-toolbar-tools` 右对齐容器收纳 `前复权`、`MA/BOLL/裸K`（保留 `data-asset-chart-action="overlay-*"` 与 `.rwb-sr-only` `<select>` 契约）、`对比` 与 `标注`，`对比`/`标注` 面板改为 `right: 0; left: auto` 向内展开。
  - 在 [UI_STANDARDS.md](../../UI_STANDARDS.md)、[tokens.css](../../app/research_web/ui/tokens.css)（新增 `--glass-menu-shadow`、`--glass-glider-ease`）、[appearance.css](../../app/research_web/ui/appearance.css)、[settings-panel.css](../../app/research_web/ui_frontend/src/styles/settings-panel.css)、[components.tsx](../../app/research_web/ui_frontend/src/components.tsx)、[SettingsWorkbench.tsx](../../app/research_web/ui_frontend/src/SettingsWorkbench.tsx) 与 [ui-standards-specimen.html](../../app/research_web/ui/ui-standards-specimen.html) 同步统一全站 Select 为下方 `4px` 轻浮精雕规范（触发器常驻微雾 + `180°` 旋转箭头 + 切值微滚字、同心 `padding: 4px`/`--radius-menu: 10px` 光学折射边、双向雾化聚焦入退场、磁吸阻尼滑块与纯明暗零装饰）。
- **未验证项**：Windows / Linux 原生及 Docker 产品验收保持 `NOT_RUN`。
