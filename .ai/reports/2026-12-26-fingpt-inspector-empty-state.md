# FinGPT 新建研究空状态页常驻「会话概览」按钮

macOS UI 交互微调（分支 `codex/fingpt-inspector-empty-state`，基于 `origin/master` `2b1d437daf8c578969eedf2b1e670269899d41a5`）。详情见[前端文档](../../docs/research-web-ui.md)。

## 改动要点

- **`app/research_web/ui_frontend/src/ContextPanel.tsx` & `styles/fingpt-terminal.css`**：移除右上角 `.fg-top-tools` 内「会话概览」按钮与 `data-session-inspector` 浮层的 `hasActiveSession` 显隐门控，使新建研究空页也能直接打开「会话概览」查看与修改「研究时点」（`as_of`）；仅在已有 `study?.sessionId` 时懒拉取交付渠道列表，并将 `turnRosterRows` 的单轮兜底限定在 `hasActiveSession` 为真时生效，避免空页误显“第 1 轮已完成”。同时修复 `.fg-overview button { width: 100% }` 压扁 `<input type="date">` 与内联按钮的选择器优先级冲突，改为 `draftAsOf` 本地编辑态（点「完成」/按 `Enter`/点「清除」/关闭浮层提交保存，不再在输入中途关闭）。
- **`tests/javascript/research_web_fingpt_v2_m1.test.mjs`**：更新空状态页用例，核验右上角「会话概览」按钮、「研究时点」日期编辑器交互保存与 CSS 防压扁守卫，并确认未开始会话时不虚构轮次与协作区块。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅调整既有 ContextPanel.tsx 中 FinGPT 会话概览按钮与空态轮次兜底的渲染条件，并更新对应前端单测与 UI 文档，未新增路由、接口、持久化或外部依赖。","diagrams":[]} -->
