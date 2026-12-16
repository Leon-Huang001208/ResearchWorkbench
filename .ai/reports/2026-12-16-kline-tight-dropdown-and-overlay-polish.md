# 2026-12-16 资产 K 线工具栏 Tight B 下拉、浅色分时与外观设置保活修复

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅将资产 K 线工具栏复权/多日下拉与对比/标注浮层对齐全站无框 Tight B 液态规范、补齐 CHART_THEMES.mode 浅色分时配色与单栏右栏防压扁规则，不改变模块拓扑、路由、后端契约或依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"仅修正设置浮层覆盖资产页时 asset-page-bridge.mjs 的 isAssetDetail/getRoute 判定与 asset-f9-view.mjs 键盘守卫，并将多日分时初始值改为 1 日，沿用原有资产桥接与工作台边界，无新增端点或数据流变化。","diagrams":[]} -->

Product-Progress: not-required — 针对既有资产看盘 K 线工具栏、单栏右栏、浅色分时对比度与外观设置浮层保活的缺陷修复与视觉一致性收口，无新增产品模块或用户流程变更。

- **宿主平台与任务类型**：macOS（Mac mini）Web 前端精修与缺陷修复；验收范围为本机 macOS 静态门禁、前端单测、无头 Chrome 实机截屏与 GitHub macOS/通用 CI；Windows/Linux 保持 `NOT_RUN`。
- **结构决策（`ui` / `workbench`）**：
  - `ui`：在 [asset-chart.mjs](../../app/research_web/ui/asset-chart.mjs) 与 [appearance.css](../../app/research_web/ui/appearance.css) 中以 `.kline-tight-dropdown` 实现与 `UI_STANDARDS.md` Tight B 一致的无框液态滑块下拉（保留 `.rwb-sr-only` 原生 `<select>` 契约供无障碍与 E2E 复用，`position: fixed` 对齐触发器 0px 覆盖以避免 `.kline-period-group` 横向滚动裁切，取消 `多日` 占位并默认显示 `1日`）；为 `CHART_THEMES.light` / `dark` 显式补齐 `mode` 字段，修复浅色模式下分时价曲线与读数误用深色 `#f1f5f9` 的问题；在 [asset-layout.css](../../app/research_web/ui/asset-layout.css) 中将 `.rwb-wr-body.is-single .rwb-wr-left` 与 `.rwb-wr-pane` 固定为 `flex: 0 0 auto` 消除 `均价/量比` 与涨跌幅条重叠。
  - `workbench`：在 [asset-page-bridge.mjs](../../app/research_web/ui/asset-page-bridge.mjs) 与 [asset-f9-view.mjs](../../app/research_web/ui/asset-f9-view.mjs) 中复用 `settings-overlay-guard.mjs` 的 `isSettingsOverlayRoute`，使外观设置浮层打开并触发主题 `refreshTheme({ allowBackground: true })` 时保留背景资产页的 `isAssetDetail()` 与 `rwb-asset-pinned-on` 顶部栏（同时屏蔽设置弹窗打开时的 F5/F9 快捷键），避免关闭前背景看盘布局突变；在 [asset-datahub.mjs](../../app/research_web/ui/asset-datahub.mjs) 将初始 `multidayCount` 统一调整为 `1`。
- **验证证据**：
  - `node scripts/check_ui_tokens.mjs`、`node scripts/check_documentation_governance.mjs --project .`、`node .agents/project-constraints.mjs --project .` 全部通过；
  - `tests/javascript/research_web*.test.mjs` 全量前端单测通过；
  - 无头 Chrome 对 `http://127.0.0.1:18088/#/assets?asset=000858.SZ` 完成深/浅色常态、下拉展开、单栏右栏无重叠、打开外观设置切主题保活及浅色分时图 8 组实机截屏核验。
- **未验证项**：Windows / Linux 原生及 Docker 产品验收保持 `NOT_RUN`。
