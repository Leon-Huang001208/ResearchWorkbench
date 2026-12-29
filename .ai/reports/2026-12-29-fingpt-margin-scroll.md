# FinGPT 对话区全宽留白滚轮滚动修复

macOS 前端交互修复（分支 `fix/fingpt-margin-scroll`，基线 `origin/master` `b60b2ba66`）。详情见 [Research Web 前端](../../docs/research-web-ui.md)。

## 改动要点

- **全宽滚动容器与对称内容居中（`layout.css`、`messages-timeline.css`、`composer.css`、`responsive.css`）**：
  - 原先 `.fg-feed` 自身设置了 `max-width: 54rem; margin-inline: auto;` 且受外层 `.fg-main` 与 `.fg-reader` 水平内边距约束，导致收起左侧历史栏或宽屏下正文两侧大面积空白区域位于滚动容器之外，鼠标/触控板在两侧留白处滚动无法驱动对话滚动。
  - 改为由 `.fg-reader` 通过负向 `margin-inline: calc(-1 * var(--fg-main-pad-x, var(--space-5)))` 铺满 `.fg-main` 全部宽度，`.fg-feed` 铺满 `100%` 宽度并通过对称 `padding-inline: max(var(--fg-feed-gutter), calc((100% - var(--fg-feed-max)) / 2))` 居中保持 `54rem`（研究工作台展开时 `67.5rem`）阅读列宽，同时保留零横向滚动条、左侧 T3-Code 对话刻度尺固定定位、底部回底按钮居中及边缘柔化渐变。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅调整 FinGPT 对话流滚动容器 .fg-reader/.fg-feed 的 CSS 宽度与对称内边距，使正文左右留白区域可响应滚轮/触控板滚动，不改变组件结构、路由、API 或外部依赖。","diagrams":[]} -->
