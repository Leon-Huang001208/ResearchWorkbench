# FinGPT 对话区全宽留白滚轮滚动修复

macOS 前端交互修复（分支 `fix/fingpt-margin-scroll`，基线 `origin/master` `b60b2ba66`）。详情见 [Research Web 前端](../../docs/research-web-ui.md)。

## 改动要点

- **全宽滚动容器与全主区非滚动死区滚轮透传（`layout.css`、`messages-timeline.css`、`composer.css`、`responsive.css`、`FinGPTTerminal.tsx`）**：
  - 原先 `.fg-feed` 自身设置了 `max-width: 54rem; margin-inline: auto;` 且受外层 `.fg-main` 与 `.fg-reader` 水平内边距约束，同时顶部标题栏、左侧刻度尺及底部输入栏左右/下方留白均位于 `.fg-feed` 外部，导致这些空白处滚动滚轮/触控板无法驱动对话滚动。
  - ① 样式层由 `.fg-reader` 通过负向 `margin-inline: calc(-1 * var(--fg-main-pad-x, var(--space-5)))` 铺满 `.fg-main` 全部宽度，`.fg-feed` 铺满 `100%` 宽度并通过对称 `padding-inline: max(var(--fg-feed-gutter), calc((100% - var(--fg-feed-max)) / 2))` 居中保持 `54rem`（研究工作台展开时 `67.5rem`）阅读列宽，同时保留零横向滚动条、左侧 T3-Code 对话刻度尺固定定位、底部回底按钮居中及边缘柔化渐变。
  - ② 交互层在 `FinGPTTerminal.tsx` 的 `.fg-main` 上补充 `handleMainWheel`，当滚轮/触控板事件落于 `.fg-feed` 外的非滚动区（顶部标题空条、左侧刻度尺、底部输入区左右/下方留白及未溢出的输入区）时直接平滑透传至 `.fg-feed` 并同步解除自动跟底；弹窗/菜单/下拉列表及已溢出的内部可滚容器（如长草稿编辑器）保持原生优先滚动不穿透。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅调整 FinGPT 对话流滚动容器 .fg-reader/.fg-feed 的 CSS 宽度与对称内边距并在 FinGPTTerminal.tsx 的 .fg-main 上补充非滚动死区滚轮透传，使整个主区空白处均可流畅滚动对话，不改变路由、API 或外部依赖。","diagrams":[]} -->
