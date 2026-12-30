# FinGPT 提纲确认卡「可选口径补充」逐题步进问答

macOS 功能开发与本地/Chrome 视觉验收（分支 `feat/fingpt-outline-step-questions`，基线 `origin/master` `bce6b3b23`）。详见 [Research Web 前端](../../docs/research-web-ui.md)。

## 改动要点

1. **逐题步进卡片交互（`FinGPTPlanOutlineCard.tsx`、`messages-timeline.css`）**：
   - 将原「点击问题把 `问题1：...问题5：` 全部塞入底部单个文本框」改为独立逐题步进组件：默认收起保持卡片紧凑，展开后一次仅展示当前 1 题，配 `Q1`..`QN` 可点击进度页签（已答题带勾选标记）、`1 / N` 计数与 `‹`/`›` 翻页。
   - 每题拥有独立无重框输入区，按 `Enter` 自动跳下一题（末题完成后自动收起并更新标题为 `可选口径补充 · 已答 M / N 项`），`Shift+Enter` 换行，支持 `跳过` / `清空`，并在答完任意一题时同步启用「再改一版」。
   - 问题解析新增 `cleanQuestionText`，剥离行内裸反引号（如 `` `688825.SH` `` → `688825.SH`）；确认执行或「再改一版」时按 `问题N（原题）：用户回答` 结构化拼装并与底部自由补充要求合并透传至 `confirmedOutline.supplementNote`。
2. **全卡去雾、去框、去胶囊与焦点样式修复**：
   - 移除章节行与子任务行悬停灰雾、移除 `N 项 ^` 胶囊底色，将章节行内编辑、子任务编辑/新增、章节新增、模板命名输入框与 `保存`/`添加`/`取消` 按钮统一收口为无框发丝底线输入与纯文字动作。
   - 为卡片内全部 `input`/`textarea`（含 `.fg-plan-outline-note`、`.fg-plan-q-input`、`.fg-plan-outline-editor`、`.fg-plan-subtask-input`、`.fg-plan-subtask-add-input`、`.fg-plan-outline-add-input`、`.fg-plan-outline-tpl-input`）增加高特异性焦点覆盖规则，彻底屏蔽 `workspace-polish.css` 全局 `input/textarea:focus` 叠加的多余外框与阴影。
3. **输入占位对齐与对比表格首列防孤字折行（`FinGPTTerminal.tsx`、`layout.css`）**：
   - 待确认提纲期间底部输入区占位文案自动随卡片主按钮文案对齐（`/deep` 提示「开始研究」，`/plan` 提示「开始执行」）。
   - 为 `.rwb-md-table th:first-child, .rwb-md-table td:first-child` 补充 `min-width: 6.5rem`（纯 `rem`，零新增裸 `px`），避免对比表 4–6 字维度标签在右侧长段落挤压下出现 `核心产 / 品` 孤字折行。
4. **回归测试（`tests/javascript/research_web_fingpt_v3_m4.test.mjs`）**：
   - 新增逐题步进、反引号剥离、`Enter` 跳转、`跳过`、`完成` 自动收起、启用「再改一版」及结构化提交断言。

## 平台与验收范围

- **宿主平台**：macOS（Mac mini），任务类型为功能开发。
- **本平台验收**：`build-ui`、`check_ui_tokens.mjs`、`project-constraints.mjs`、`check_documentation_governance.mjs`、`check_doc_health.py --enforce-ratchet`、`check_dependency_hygiene.py`、全量 FinGPT & Shell JS 测试及 `18088` Chrome 亮/暗模式真机视觉截图。
- **跨平台状态**：Windows / Linux 原生及同平台 CI：`NOT_RUN`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅在既有 FinGPTPlanOutlineCard.tsx 与 messages-timeline.css 中重构提纲卡内待确认问题的局部交互态与焦点样式，不新增路由、后端接口、存储介质或外部依赖。","diagrams":[]} -->
