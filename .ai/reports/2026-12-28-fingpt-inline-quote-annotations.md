# FinGPT 划词行内引用 Token 与原位批注流

macOS 全栈功能开发（分支 `feat/fingpt-quote-sidechat`，基线 `origin/master` `c207ee2d1`）。详情见 [FinGPT 问答说明](../../docs/research-web-ai-qa.md) 与 [Research Web 前端](../../docs/research-web-ui.md)。

## 改动要点

1. **后端多引用批注契约与 `quote` 行内 Token 持久化（`app/research_web/fingpt_harness/{events,orchestrator,routes}.py`）**：
   - `FocusSelectionPayload` 扩展可选批注 `note`（`<= 2000` 字符），`StartTurnRequest` 扩展向后兼容的 `focus_selections`（最多 12 条）；`InlineTokenPayload` 与 `VALID_INLINE_TOKEN_KINDS` 新增 `quote` 类型。
   - `build_focus_selection_block` 在单条无批注时保持原定向局部追问契约，在带批注或多条引用时自动编译逐条原文 + 用户批注的结构化契约，并完整落盘至 `turn_meta` 与 `user` 消息记录。
2. **前端极简 2 项划词浮条、原位批注浮框与原生行内引用 Token（`FinGPTRichComposer.tsx`、`FinGPTTerminal.tsx`、`fingpt-terminal.mjs`、`fingpt-m2-types.ts`、`icons.tsx`、`fingpt-terminal.css`）**：
   - 划词浮条收敛为 `引用` 与 `摘录到笔记` 两项；点击 `引用` 原位弹出无内框批注浮框（`添加批注（可选）...` + `取消` / `保存 ↵` / `发送 ⌘↵`）。
   - 保存后以原生行内 `quote` Token（`❞ 批注/原文 ✎`）直接插入 `FinGPTRichComposer` 正文流，支持多条引用与输入正文同行混排、`Backspace`/`Delete` 原子退格删除、点击亮起聚焦框并在正上方原位修改，彻底移除输入框上方独立芯片栏；`UI_STANDARDS.md` 令牌门禁零新增裸 `px`/色值。
3. **测试与治理同步**：
   - 新增 `tests/test_fingpt_inline_quote_annotations.py`，更新 `tests/javascript/research_web_fingpt_v2_m2.test.mjs`，同步 `docs/generated/py_file_index.md`、`docs/research-web-ai-qa.md`、`docs/research-web-ui.md` 与 `docs/architecture/research-web/readme-review.json`。

<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"仅在既有 FinGPT 外置 Harness 的 POST /turns 请求模型、事件归一化与提示词编排边界内扩展 focus_selections 多引用批注与 quote 行内 Token 持久化，不新增路由、进程、数据库表或第三方依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"复用既有 FinGPTRichComposer 行内 Token 编辑器与 FinGPTTerminal 划词链路，将引用批注整合为原生行内 quote Token 与原位浮框，不新增页面路由、右侧页签或外部依赖。","diagrams":[]} -->
