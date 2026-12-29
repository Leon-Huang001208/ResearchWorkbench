# FinGPT 对话区全宽留白滚轮滚动修复

macOS 前端交互修复（分支 `fix/fingpt-margin-scroll`，基线 `origin/master` `b60b2ba66`）。详情见 [Research Web 前端](../../docs/research-web-ui.md)。

## 改动要点

- **全宽滚动容器与全主区非滚动死区滚轮透传（`layout.css`、`messages-timeline.css`、`composer.css`、`responsive.css`、`FinGPTTerminal.tsx`）**：
  - 原先 `.fg-feed` 自身设置了 `max-width: 54rem; margin-inline: auto;` 且受外层 `.fg-main` 与 `.fg-reader` 水平内边距约束，同时顶部标题栏、左侧刻度尺及底部输入栏左右/下方留白均位于 `.fg-feed` 外部，导致这些空白处滚动滚轮/触控板无法驱动对话滚动。
  - ① 样式层由 `.fg-reader` 通过负向 `margin-inline: calc(-1 * var(--fg-main-pad-x, var(--space-5)))` 铺满 `.fg-main` 全部宽度，`.fg-feed` 铺满 `100%` 宽度并通过对称 `padding-inline: max(var(--fg-feed-gutter), calc((100% - var(--fg-feed-max)) / 2))` 居中保持 `54rem`（研究工作台展开时 `67.5rem`）阅读列宽，同时保留零横向滚动条、左侧 T3-Code 对话刻度尺固定定位、底部回底按钮居中及边缘柔化渐变。
  - ② 交互层在 `FinGPTTerminal.tsx` 的 `.fg-main` 上补充 `handleMainWheel`，当滚轮/触控板事件落于 `.fg-feed` 外的非滚动区（顶部标题空条、左侧刻度尺、底部输入区左右/下方留白及未溢出的输入区）时直接平滑透传至 `.fg-feed` 并同步解除自动跟底；弹窗/菜单/下拉列表及已溢出的内部可滚容器（如长草稿编辑器）保持原生优先滚动不穿透。
- **单 Agent `confirmed_outline` 持久化与 `/plan` / `/deep` 提纲交互精修（`turn_dispatch.py`、`fingpt-harness-client.mjs`、`FinGPTPlanOutlineCard.tsx`、`FinGPTComposer.tsx`、`FinGPTMessageRow.tsx`、`FinGPTTerminal.tsx`）**：
  - `turn_dispatch.py::start_turn_flow` 在单 Agent 路径同步将 `norm_outline` 写入 `turn_meta["confirmed_outline"]`，并经 `fingpt-harness-client.mjs::projectTurnMeta` 透传至前端，配合可折叠已确认提纲用户气泡还原章节清单。
  - `/plan` 模式移除用户气泡冗余 `Plan` 胶囊、底栏芯片标签统一中文 `提纲规划`、单轮模式提纲卡头标为 `单轮直出`、`再改一版` 在未改动且无补充要求时禁用防误触；可选待确认问题默认折叠为 `可选口径补充 · N 项（不填将按默认执行）`，章节行悬停收敛为 3 枚轻图标，提纲待确认期间底部输入框自动显示引导提示。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅调整 FinGPT 对话流滚动容器 .fg-reader/.fg-feed 样式、主区滚轮透传、确认提纲气泡/提纲卡交互与 client turnMeta 投影字段，不改变路由、API 或外部依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"仅在既有 app/research_web/fingpt_harness/turn_dispatch.py::start_turn_flow 的 turn_meta 中补充持久化既有 confirmed_outline 字段，不改变执行器架构、HTTP/SSE 接口、存储结构或外部依赖。","diagrams":[]} -->
