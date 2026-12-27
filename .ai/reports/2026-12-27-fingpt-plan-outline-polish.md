# FinGPT Plan 提纲确认卡重构、冗余报告头清除与有序列表编号修复

macOS 前端交互与视觉迭代（分支 `codex/fingpt-plan-outline-polish`，基线同步最新 `origin/master` `b0de7f084`）。详情见[前端文档](../../docs/research-web-ui.md)。

## 改动要点

- **清除冗余旧版报告头（`app/research_web/ui_frontend/src/FinGPTTerminal.tsx`）**：
  - 完整移除 `answerBody` 中包裹正文顶部的 `<section className="fg-report"><header>...</header></section>`（避免每轮重复提问标题及误导性的「最终报告 / 全屏 / Markdown / 导出」条）；
  - 仅在回答未完成/中断时保留一行轻量 `.fg-draft-status` 提示；「全屏阅读」入口统一收归回答底栏 `···` 菜单。
- **Plan 提纲确认卡解析与视觉重构（`app/research_web/ui_frontend/src/FinGPTPlanOutlineCard.tsx`、`styles/fingpt-terminal.css`）**：
  - 新增分段语义解析 `parsePlanOutline`，识别 Markdown 标题、加粗标题与纯文本分段标题，仅提取 `研究提纲` 章节，过滤 `轻量核查`、`数据来源/取数方案`（含多工具调用名）、`关键口径与边界约束` 与 `1.1` 子段落，并独立提取 `待您确认的问题`；
  - 视觉按 `UI_STANDARDS.md` 升级为无框发丝线分层、定制圆角勾选框（`--surface` 反差对勾）、自然换行点击原地编辑、悬停显示 `×`、可折叠「+ 添加章节」、Scheme-A 柔槽补充回复框（提交时随确认提纲合并发送）、SW-1 `深度研究` 开关、高反差实心「开始研究」按钮及提交后一行回执（0 新增裸 `px` / 裸色值）。
- **Markdown 有序列表 `start` 修复（`app/research_web/ui_frontend/src/workspace-utils.tsx`）**：
  - `SafeMarkdown` 解析 `<ol>` 时透传起始序号 `start={startNum !== 1 ? startNum : undefined}`，修复章节间穿插 `1.1` 段落后序号被重置回 `1.` 的问题。
- **回归测试（`tests/javascript/research_web_fingpt_v3_m4.test.mjs`）**：
  - 新增端到端挂载回归用例，覆盖冗余报告头移除、`···` 内全屏阅读、`<ol start="2">`、提纲去噪过滤与补充回复合并提交。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅在既有 FinGPT React 终端组件、Markdown 渲染工具与样式表内重构 /plan 提纲确认卡并移除冗余报告头，不新增路由、后端接口、持久化表或第三方依赖。","diagrams":[]} -->
