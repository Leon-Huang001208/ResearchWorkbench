# FinGPT T3-Code 级交互精修、运行中断/切模/纠偏闭环、多底座协同重塑与常驻空闲语义修复

macOS 功能开发与精修（分支 `fix/table-copy-tooltip-and-editing-idle`，基线 `origin/master` `9d2a31ccb`）。详情见 [Research Web 前端](../../docs/research-web-ui.md) 与 [研究协议、执行状态与恢复](../../docs/architecture/research-web/02-research-runtime.md)。

## 改动要点

1. **Markdown 表格复制按钮去重提示与重复按钮修复（`workspace-utils.tsx`、`table-enhance.mjs`）**：
   - 移除 `.rwb-md-table-copy` 上重复的 `data-tooltip`，并在 `table-enhance.mjs` 中跳过已由 React 包装的表格，消除重复「复制表格」按钮与悬停气泡遮挡。
2. **FinGPT 极简布局、行内富上下文、代码双栏阅读与全屏阅读体验（`FinGPTHistorySidebar.tsx`、`FinGPTRichComposer.tsx`、`FinGPTTerminal.tsx`、`FinGPTCodeViewer.tsx`、`FinGPTResearchPanel.tsx`、`FinGPTMaterialModal.tsx`、`FinGPTCitationCard.tsx`、`ContextPanel.tsx`、`app.mjs`、`fingpt-terminal.css`）**：
   - 左侧历史栏去掉 `≡` 筛选、手动专题浮窗与「今天 / 近 7 天 / 更早」时间分组，首屏加载显示 3 行骨架屏；底部统一折叠「快速查询」与「已归档」。
   - 行内 `@标的 / 📎文件 / ↺历史记忆 / 引用选段` 与输入框粘贴/拖放图片实现统一单链路隔离（修复旧 `app.mjs` 壳层双重粘贴与抖动）及配对气泡回显；修复 IME 与清空输入后的 placeholder 恢复；Lucide `Quote`/`Pencil` 图标与全站统一无雾化图标（清理 `fillOpacity`）。
   - 新增零依赖 `FinGPTCodeViewer.tsx` 与右侧文件阅读器内嵌可拖拽分割条及行号 `+` 划词引用；右侧最大化面板（`data-wide="true"`）消除左侧双分隔线；来源面板收口为单行标题；「添加研究材料」弹窗采用无框主题色点亮列表并回填报告库真实中文标题（`draft_manifest.name`）。
   - 回答底栏将「全屏阅读」常驻，「转为报告 / 摘录笔记」收进更多，「重新回答」改为回填输入框由用户确认再发；全屏阅读采用三栏锁高滚动、目录精准跳转、独立来源抽屉、Top Layer `<dialog>` 内引用悬浮卡居中定位及来源平滑定位-短暂点亮-还原反馈。
3. **T3-Code 1:1 运行中断、切换模型上下文交接、运行中引导（`/steer`）与稳定性闭环（`orchestrator.py`、`routes.py`、`events.py`、`fingpt-harness-client.mjs`、`fingpt-terminal.mjs`、`FinGPTTerminal.tsx`）**：
   - 发送区统一单圆键 5 态（运行中空输入红圆 `■`、运行中已输入蓝圆 `↪` 引导、中断/失败空输入蓝圆 `▶` 断点续跑、空闲可发蓝圆 `↑`、空闲禁用灰圆 `↑`）。
   - 完整持久化并按时间线呈现 `⊙ 运行已中断`（紧随 `↪ 引导` 时自动收敛不重复）、`⇄ 上下文交接 [旧底座/模型] → [新底座/模型]`（含发前预览）、`↪ 引导 · 等待读取 → ↪ 引导`、失败错误卡片及无合成气泡的断点静默续跑；`/steer` 端到端透传 `focus_selections`、`inline_tokens` 与图片附件。
   - 修复 `orchestrator.py` 中 `ws.read_todo_progress()` 缺失导致的 HTTP 500 崩溃、`steerTurn`/`resumeTurn` 缺失实时 SSE 流包装、`resume_from_checkpoint` 跨底座判定误比对已写字段、及服务重启后侧栏残留幽灵 `运行中` 的问题。
4. **「多底座协同」重塑与暗色模式全屏核验（`FinGPTTerminal.tsx`、`fingpt-terminal.css`）**：
   - 移除浮层毛玻璃灰雾、勾选框与原生 `<select>`，采用主题色微亮选中行、无框内联模型触发器与缩进展开模型抽屉、纯净底栏协同条；修正暗色模式下 `.fg-collab-worker-group.is-active` 选中行左半部重影接缝，并通过 Chrome 亮/暗双主题实测验收。
5. **报告静置编辑草稿空闲判定与治理同步（`app/research_web/main.py`、`library_picker.py`、`knowledge_views.py`）**：
   - 将报告工作流静态草稿状态 `editing` 纳入 `_TERMINAL_REPORTS`，在无活跃任务与锁时不阻断 `rwb resident deploy`；同步 JS/Python 回归测试与相关文档。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 FinGPT React 组件、桥接层与样式令牌内完成交互精修、单圆键状态机、多底座协同浮层重塑与暗色模式修正，未新增路由、外部依赖或独立进程边界。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"沿用既有 /api/research/fingpt-harness 路由、orchestrator 账本与 /api/research/resident 活动见证；/steer 仅扩展既有 focus_selections/inline_tokens 可选字段并修复既有断点/中断状态持久化缺陷，editing 加入 _TERMINAL_REPORTS 保持活跃任务失败关闭语义不变，无新增服务、持久化表或依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"仅在既有 app/research_web/fingpt_harness/{orchestrator,routes,events,library_picker}.py 中补齐 /steer 的 focus_selections 与 inline_tokens 透传、修复中断续跑 todo 解析与跨底座交接判定、将无活跃任务的陈旧 running 会话归一为 interrupted 并在报告选材器展示 draft_manifest.name，不改变执行器架构、持久化表或外部依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"report-workflows","structure":"unchanged","reason":"仅在 app/research_web/report_workflows/knowledge_views.py 的既有报告库条目视图中补充读取 draft_manifest.name 作为可读中文标题兜底，不改变报告工作流状态机、接口路径或存储结构。","diagrams":[]} -->
