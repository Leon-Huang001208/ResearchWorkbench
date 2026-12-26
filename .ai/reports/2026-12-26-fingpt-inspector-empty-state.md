# FinGPT 新建研究空状态页常驻「会话概览」按钮

macOS UI 交互微调（分支 `codex/fingpt-inspector-empty-state`，基于 `origin/master` `2b1d437daf8c578969eedf2b1e670269899d41a5`）。详情见[前端文档](../../docs/research-web-ui.md)。

## 改动要点

- **`app/research_web/ui_frontend/src/ContextPanel.tsx` & `styles/fingpt-terminal.css`**：移除右上角 `.fg-top-tools` 内「会话概览」按钮与 `data-session-inspector` 浮层的 `hasActiveSession` 显隐门控，使新建研究空页也能直接打开「会话概览」查看与修改「研究时点」（`as_of`）；仅在已有 `study?.sessionId` 时懒拉取交付渠道列表，并将 `turnRosterRows` 的单轮兜底限定在 `hasActiveSession` 为真时生效，避免空页误显“第 1 轮已完成”。同时修复 `.fg-overview button { width: 100% }` 压扁 `<input type="date">` 与内联按钮的选择器优先级冲突，改为 `draftAsOf` 本地编辑态（点「完成」/按 `Enter`/点「清除」/关闭浮层提交保存，不再在输入中途关闭）。
- **`app/research_web/ui_frontend/src/FinGPTTerminal.tsx` & `styles/fingpt-terminal.css`**：移除底栏常驻的「深度研究」胶囊，并将 `/deep`（深度研究）与 `/plan`（Plan）统一为发送前按需出现在底栏 `+` 右侧的可关闭模式芯片（默认关闭时底栏仅留 `+`，激活时无多余左图标，触发时保留已输入文本与内联令牌）。
- **`app/research_web/ui_frontend/src/FinGPTHistorySidebar.tsx` & `FinGPTTerminal.tsx`**：移除左侧运行中会话项底部冗余的 `<progress>` 横向进度条，仅保留标题行右侧的 `◌ 工作中` 状态提示。
- **`app/research_web/ui_frontend/src/FinGPTTerminal.tsx` & `styles/fingpt-terminal.css`**：将 `工作了 X 分 Y 秒` 折叠头与展开态对齐 T3 Code 视觉与交互——已完成头去掉多余锤子图标与右侧时间戳（收起 `>`、展开 `⌄`），展开区彻底移除左侧竖线、缩进与内嵌滚动限制；阶段说明改用 `SafeMarkdown` 按正常正文排版渲染，连续混合动作合并为单行摘要（如 `已运行 1 条命令 和 已读取 3 个文件`、`已更改 N 个文件`）并在右侧显示步级时间，完成时间移至回答底栏操作图标旁；右侧用户消息气泡 `.fg-user` 由重黑底白字改为 T3 Code 柔和浅灰底 + 正文色（暗色模式适配 `--selected`），气泡内内联令牌同步恢复为常规浅底配色。
- **`tests/javascript/research_web_fingpt_v2_m1.test.mjs`、`v2_m2.test.mjs` & `v3_m2.test.mjs`**：更新空状态页会话概览、研究时点交互保存与防压扁 CSS 断言、左侧运行中项无冗余进度条断言、`/deep` 激活态芯片断言及 T3 Code 风格展开时间线断言。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅调整既有 ContextPanel.tsx 中 FinGPT 会话概览按钮与空态轮次兜底的渲染条件，并更新对应前端单测与 UI 文档，未新增路由、接口、持久化或外部依赖。","diagrams":[]} -->
