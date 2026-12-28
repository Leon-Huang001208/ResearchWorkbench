# FinGPT 过程顶栏去雾与 Excel 预览工作表切换去重

macOS 前端视觉精修（分支 `fix/fingpt-trail-header-no-fog`，基线 `origin/master` `b1abb5174`）。详情见 [Research Web 前端](../../docs/research-web-ui.md)。

## 改动要点

- **彻底去除「工作了 XX ⌄」与「完整轨迹 ↗」灰底雾与药丸内边距（`fingpt-terminal.css`）**：
  - 原因：`workspace-polish.css` 中 `#app .app-shell #main :is(.rwb-btn-ghost, .rwb-button[data-variant='ghost']):hover:not(:disabled)` 权重 `(2,5,0)` 覆盖了 `.fg-tl-header` 原先的 `(2,4,0)` 规则并附带了水平药丸内边距，`.fg-tl-open-activity:hover` 亦设置了 `var(--hover)`。
  - 修复：提升 `.fg-trail-v2 .fg-tl-header.rwb-button[data-variant='ghost']` 常态及 `:is(:hover, :focus, :focus-visible, :active):not(:disabled)` 规则权重至 `(2,7,0)`，清空 `background`、`border`、`border-radius`、`box-shadow` 与水平 `padding`，同步清除 `.fg-tl-open-activity:hover` 底色，确保整行全程透明、与下方任务清单严格左对齐。
- **移除文件预览弹窗顶栏重复的「选择工作表」灰雾下拉框（`FinGPTResearchPanel.tsx`、`research_web_fingpt_m2.test.mjs`）**：
  - `FinGPTFilePreviewModal` 与全屏预览弹窗在 `previewData.kind === 'table'` 时始终渲染 `FinGPTSpreadsheetViewer`（多 Sheet 表格底部自带原生 Excel 工作表标签栏 `[data-sheet-tabs="true"]`），因此移除两处顶栏重复的 `<Select aria-label="选择工作表">`，统一由底部标签页切换，并更新 `research_web_fingpt_m2.test.mjs` 断言确认顶栏不再出现重复下拉框且底部标签可正常切换。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅调整既有 FinGPT 前端样式选择器权重并移除弹窗顶栏与底部工作表标签重复的 Select 控件，无新增组件、路由、依赖或设计令牌变更。","diagrams":[]} -->
