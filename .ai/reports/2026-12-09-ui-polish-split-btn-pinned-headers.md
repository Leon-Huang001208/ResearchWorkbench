# Research Web 主题主/分体按钮对齐、画布去噪与全工作台吸顶页头报告（2026-12-09）

- **范围**：
  1. **主题主按钮与分体按钮令牌对齐**：
     - 修复 `phase3-skills-reports.css` 中「`+ 新建技能`」分体下拉箭头 `.rwb-skills-split-caret`、`.rwb-skills-btn-primary`、`.rwb-editor-backdrop .rwb-button[data-variant='primary']` 与 `dialog.rwb-dialog.capability-preview-dialog .rwb-dialog-footer .rwb-button[data-variant='primary']`，统一消费 `--action` / `--on-action` / `--action-hover` / `--action-pressed` 与 `--disabled` / `--disabled-text`，并独立设置外侧圆角与可见焦点环。
     - 同步修正 `shell.css` `.rwb-agent-send-btn`、`phase3-simulation.css` 与 `appearance.css` `.framework-bot-launch`，以及 `asset-chart.css`、`conversation-navigation.css`、`questionnaire.css` 中既有主提交按钮的主题令牌消费。
     - 为 `appearance.css` 中 `:root[data-theme='dark'][data-theme-preset='rose'|'grove'|'ocean'|'ember'|'iris']` 显式补齐高对比浅色 `--action-hover` 与 `--action-pressed`，避免暗色预设悬停态回落至浅色模式深色底导致文字不可读。
  2. **主画布背景去噪与空态卡片对比度升级**：
     - 移除 `phase3-skills-reports.css` 中 `.rwb-skills-main` 叠层的重复径向渐变（改为 `background: transparent`），并清理 `workspace-polish.css` 中 `#app .app-shell #main` 的 `var(--text)` 灰斑渐变与浅色条带，保留浅色纯净 `var(--canvas)`、深色轻柔顶部氛围光与 `[data-glass='solid']` 纯色底。
     - 升级 `shell.css` `#app .app-shell #main .rwb-state[data-variant='empty']` 与 `phase3-skills-reports.css` `.rwb-connector-empty` 为 `--surface` 磨砂卡片并强化标题/正文层次对比。
  3. **全工作台吸顶页头与快捷访问条**：
     - 在 `SkillsWorkspace.tsx` 与 `phase3-skills-reports.css` 新增 `.rwb-skills-pinned-head`，将 `.rwb-skills-hero` 与「最近与常用」`.rwb-skill-quick-strip` / 连接器解锁提示 `.rwb-connector-unlock-strip` 固定于滚动区顶部，并保持 `.rwb-skills-create-menu` 在 `z-index: 40` 不被裁剪。
     - 在 `shell.css` 与 `workspace-polish.css` 参数化 `--rwb-page-pad-top` / `--rwb-page-pad-x` 并建立共享 `.rwb-sticky-page-head` 契约（`max-width: none`），覆盖 Skills 子视图（Automations、Plugin、Workflows/Methods/Market）、`ReportsWorkspace`、`MarketWorkspace`、`AssetWorkspace`（含 `<= 68rem` 窄视口自选区 `#main` 整页滚动与 `.asset-wl-toolbar` 吸顶适配）、`IntelWorkspace`（保留 `.intel-page > .intel-page-header` 直接子元素选择器契约，补齐 `.rwb-res-filters` / `.rwb-cal-filters` 吸顶及 `<= 48rem` 顶栏 `.rwb-wl-subnav` 自动换行防溢出）、`SimulationWorkspace`、`EventLabSection`、`OperationsWorkspace`、`ProgressWorkspace` 与 `AccountHistoryWorkspace`，同时重置嵌套 `.capability-workspace-subnav` / `.rwb-subnav` / `.report-workspace-tabs` 的重复粘性叠层。
     - 同步完善 `asset-search.mjs`、`asset-page-bridge.mjs` 与 `watchlist-*.mjs` 的多资产图表/区间统计与最近浏览历史下拉交互，并干净重建 `app/research_web/ui/shell-dist/`。
  4. **交互精修、无框升级与实时资讯 500 修复**：
     - **技能与能力工作台**：右上角收口为单一「导入技能」主按钮与极简拖拽导入弹窗（`.md`/`.zip`）；`source`/`group` 筛选持久化至 URL hash；技能详情绑定工具去重、去序号圈与外框；全站健康状态卡片遵循「正常即无声」隐藏健康绿点；快捷条与图表技术指标移除黄色星标改用主题 `--accent` 分组圆点；空态统一改为无框无图标编辑态。
     - **设置「研发进展」与「运行与用量」**：修复 `progress.mjs` 在 `#/settings/progress` 弹窗内遗漏重绘导致首次空白的问题；两页均重构为无外框 Linear 风格（含复合比例条、行内折叠明细），并统一将吸顶滚动容器改为零负上边距方案彻底消除 Chrome `display: grid` 下 `24px` 吸顶露字。
     - **情报中心与登录体验**：修复 `app/research_web/discovery/reading.py` 中 `StoreError.message` `AttributeError` 与 3 参数 `RuntimeFailure` `TypeError`，恢复 Golddata 超时时对财联社实时资讯的优雅降级（200 OK）；为情报 4 个主搜索栏新增 `localStorage` 持久化历史下拉（`IntelSearchBox`）；浅色模式下左上角 `.brand-mark` 通过 `mask-image` 实时跟随外观 `--accent` 主题色；升级独立登录页 `/auth` 为左对齐精修版（含密码显隐切换），并在 `scripts/dev_preview.py` 补齐开发预览态退出/登录闭环与 `SettingsWorkbench.tsx` 退出错误校验。
- **架构影响核查**：未新增进程、未新增依赖、未更改 API 路由契约或存储格式，未触动 `.agents/skills/source-command-verify-task/`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"Aligned primary/split buttons and dark preset hover tokens to --action/--on-action, removed duplicate radial-gradient canvas smudges, upgraded empty states, progress/operations timelines, zero-negative-margin sticky headers, intel search history, light-mode brand accent tint, and standalone login page, and rebuilt shell-dist without changing shell routing or token budgets.","diagrams":[]} -->
<!-- architecture-review {"group":"workbench","structure":"unchanged","reason":"Aligned legacy asset-chart submit button to --action/--on-action tokens and extended multi-asset chart/range/watchlist and recent-history dropdown rendering while preserving workbench query isolation and frozen-read contracts.","diagrams":[]} -->
<!-- architecture-review {"group":"automations","structure":"unchanged","reason":"Persisted skills source and institute group filters in URL hash via capability-workspace.mjs and capability-controller.mjs and streamlined top-right CTA to import-only modal without changing capability storage, schema, or execution APIs.","diagrams":[]} -->
<!-- architecture-review {"group":"discovery","structure":"unchanged","reason":"Fixed StoreError attribute access and 2-argument RuntimeFailure instantiation in app/research_web/discovery/reading.py so Golddata data_query_deadline timeouts degrade gracefully and preserve CLS 7x24 live news without altering discovery routes or data contracts.","diagrams":[]} -->
