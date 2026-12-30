# FinGPT 全链路去雾精修、动态分栏、纯个人笔记与 1:1 学术角标溯源

macOS 前端缺陷修复与视觉精修（分支 `fix/fingpt-trail-header-no-fog`，基线 `origin/master` `b1abb5174`）。详情见 [Research Web 前端](../../docs/research-web-ui.md)。

## 改动要点

1. **修复 `ReportReaderCanvas.tsx` React `#310` Hooks 顺序错误**：
   - 将 `previewFallbackReason` 的 `useMemo` 移至 `if (!file)` 早返回之前，确保 `file` 由空态切换为已加载文档时 Hooks 调用次数严格一致。
2. **FinGPT 全链路无雾视觉精修与控件去重（`fingpt-terminal.css`、`FileTypeIcon.tsx`、`FinGPTHistorySidebar.tsx`、`FinGPTCrossReviewModal.tsx`、`FinGPTExportModal.tsx`、`FinGPTResearchPanel.tsx`、`FinGPTTerminal.tsx`）**：
   - 提升 `.fg-trail-v2 .fg-tl-header.rwb-button[data-variant='ghost']` 选择器权重清除「工作了 XX ⌄」悬停/点击灰底雾与药丸内边距，并移除过程顶栏冗余的「完整轨迹 ↗」入口。
   - 统一清除侧栏、文件、来源、活动、笔记、交叉复核弹窗、导出弹窗及溯源卡中的多余灰雾与边框；优化 `FileTypeIcon.tsx` 的 Markdown 无框矢量图标；移除侧栏相对时间冗余 `is-num`；全屏阅读弹窗将「复制全文 / 导出 / 转为报告」收口至顶栏并补充正文目录导航。
   - 移除居中与全屏表格预览弹窗顶栏重复的 `<Select aria-label="选择工作表">`，统一由 `FinGPTSpreadsheetViewer` 底部工作表标签切换；文件页输入资料行以轻量切换按钮替代常驻勾选框。
3. **动态 `ResearchSplitter` 右栏宽度、边缘铺满与 `.rwb-md-body` 网格防溢出（`workbench.tsx`、`shell.css`）**：
   - 新增 `measureSpaceWidthLimit` 按壳层、左导航与历史侧栏实时宽度动态计算右栏可用上限并监听 `.fg-history` 尺寸变化，移除 960px 固定上限，支持右栏平滑拖拽扩展与边缘铺满。
   - `shell.css` 为 `.message-body`、`.rwb-md-body` 补充 `grid-template-columns: minmax(0, 1fr)` 与子项 `min-width: 0`，避免宽表格/代码块撑破网格列宽。
4. **方案 A 纯个人笔记页签（`FinGPTResearchPanel.tsx`）**：
   - 移除「笔记」页签中重复展示的 `todo.md` 进度块、`AiNoteCard` 及 AI 专题过程笔记分组，使「笔记」专职承载用户个人笔记编辑、上下文注入开关（SW-1）与 `.md`/`.docx` 导出。
5. **会话概览与活动树层级优化（`FinGPTResearchPanel.tsx`、`fingpt-terminal.css`）**：
   - 精修活动/子智能体树层级视觉与来源筛选计数展示，保持与会话概览分工清晰无冗余。
6. **1:1 学术角标溯源与瞬时定位闪亮（`FinGPTTerminal.tsx`、`FinGPTCitationCard.tsx`）**：
   - 将 `[S1, S2]` 组合引用自动拆分为独立 1:1 学术上标角标，并在来源合并时统一对齐 `refs`；悬浮溯源卡采用 `[N]` 标号、可读化元信息与共享格式化函数渲染的结构化 DataHub 快照表格（替代原始 JSON 堆叠）；点击正文引用平滑滚动至右侧来源并触发 1.6s 瞬时高亮闪亮（`focusClearTimerRef` 自动清除，不留常驻高亮）。
7. **回归测试同步（`research_web_fingpt_{m2,v2_m2,v2_m3,v3_m2}.test.mjs`）**：
   - 同步更新文件包含切换按钮、纯个人笔记页签、无重复工作表下拉框、学术角标与溯源卡等回归断言。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"全部改动限于既有 Research Web 前端 React 组件、CSS 样式表与 FinGPT JS 契约测试，修复 Hooks 顺序缺陷并精修 FinGPT 布局/视觉/笔记页签/溯源交互，无新增服务、路由、持久化、依赖或进程边界变更。","diagrams":[]} -->
