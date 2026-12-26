# FinGPT 新建研究空状态页常驻「会话概览」按钮

macOS UI 交互微调（分支 `codex/fingpt-inspector-empty-state`，基于 `origin/master` `2b1d437daf8c578969eedf2b1e670269899d41a5`）。详情见[前端文档](../../docs/research-web-ui.md)。

## 改动要点

- **`app/research_web/ui_frontend/src/ContextPanel.tsx` & `styles/fingpt-terminal.css`**：移除右上角 `.fg-top-tools` 内「会话概览」按钮与 `data-session-inspector` 浮层的 `hasActiveSession` 显隐门控，使新建研究空页也能直接打开「会话概览」查看与修改「研究时点」（`as_of`）；仅在已有 `study?.sessionId` 时懒拉取交付渠道列表，并将 `turnRosterRows` 的单轮兜底限定在 `hasActiveSession` 为真时生效，避免空页误显“第 1 轮已完成”。同时修复 `.fg-overview button { width: 100% }` 压扁 `<input type="date">` 与内联按钮的选择器优先级冲突，改为 `draftAsOf` 本地编辑态（点「完成」/按 `Enter`/点「清除」/关闭浮层提交保存，不再在输入中途关闭）。
- **`app/research_web/ui_frontend/src/FinGPTTerminal.tsx` & `styles/fingpt-terminal.css`**：移除底栏常驻的「深度研究」胶囊，并将 `/deep`（深度研究）与 `/plan`（Plan）统一为发送前按需出现在底栏 `+` 右侧的可关闭模式芯片（默认关闭时底栏仅留 `+`，激活时无多余左图标，触发时保留已输入文本与内联令牌）。
- **`app/research_web/ui_frontend/src/FinGPTHistorySidebar.tsx` & `FinGPTTerminal.tsx`**：移除左侧运行中会话项底部冗余的 `<progress>` 横向进度条，仅保留标题行右侧的 `◌ 工作中` 状态提示。
- **`app/research_web/ui_frontend/src/FinGPTTerminal.tsx` & `styles/fingpt-terminal.css`**：将 `工作了 X 分 Y 秒` 折叠头与展开态对齐 T3 Code 视觉与交互——已完成头去掉多余锤子图标与右侧时间戳（收起 `>`、展开 `⌄`），展开区彻底移除左侧竖线、缩进与内嵌滚动限制；阶段说明改用 `SafeMarkdown` 按正常正文排版渲染，连续混合动作合并为单行摘要（如 `已运行 1 条命令 和 已读取 3 个文件`、`已更改 N 个文件`）并在右侧显示步级时间，完成时间移至回答底栏操作图标旁；右侧用户消息气泡 `.fg-user` 由重黑底白字改为 T3 Code 柔和浅灰底 + 正文色（暗色模式适配 `--selected`），气泡内内联令牌同步恢复为常规浅底配色。
- **`app/research_web/fingpt_harness/{mentions,multi_asset_directory,orchestrator,events}.py`、`tokens.css`、`FinGPTRichComposer.tsx`、`FinGPTTickerCard.tsx`、`FinGPTPlanOutlineCard.tsx`、`FinGPTTerminal.tsx`、`Topbar.tsx`、`AssetSearchBox.tsx`、`AssetWorkspace.tsx`、`global-quick-search.mjs`、`asset-search.mjs`**：
  - 接入 `asset_workspace.directory` 全市场股票/指数与 `MultiAssetDirectory` 全市场 31,397 条 CN ETF/公募基金/在市可转债拼音目录，优化基准指数与龙头 ETF 排序置顶、空 `@` 优先展示会话文件+最近常用标的+自选、多品类轻筛选条，并将该多资产目录同步接通全站 `⌘K` 全局搜索与资产页搜索；
  - 落地 7 大类资产专属图标（股票 K 线 / ETF 堆叠篮子 / 基金抽离扇区 / 指数晴雨表 / 债券息票券 / 商品堆叠金锭 / 期货双向多空）并绑定 `var(--color-up)` 实现与全局「红涨绿跌 / 绿涨红跌」实时联动；
  - 消息气泡内标的令牌升级为可点击直达资产详情页 + 悬停弹出轻量行情快照卡（复用 DataHub 行情工具）；
  - 新增 `/plan` 交互式可编辑研究提纲确认卡（勾选/改字/删增子问题后一键开跑），并为划词工具栏新增 `核验数据` / `反向挑刺` / `提炼要点` 3 项一键分析师动作。
- **`app/research_web/ui_frontend/src/FinGPTCitationCard.tsx`、`FinGPTTerminal.tsx`、`FinGPTTickerCard.tsx`、`styles/fingpt-terminal.css`**：
  - 新增正文 `[S1]`/`[S2]` 引用悬浮溯源卡（`FinGPTCitationCard.tsx`），悬停/聚焦即展示来源标题、口径徽章、访问/截止日期与摘录，支持弹层内一键查看 DataHub 原始快照、打开原文外链或跳转右侧来源栏定位；
  - 新增跨会话「历史研究记忆」自动唤醒：输入 `@标的` 时防抖并发检索历史 FinGPT 会话、内部研报与知识库文档，发现匹配时在输入框上方展示可展开、可关闭的轻提醒条并支持一键挂载为本轮参考上下文；
  - 新增 `/compare` 多标的标准化横向对比工作流（含底栏激活态可关闭「横向对比」芯片，及输入 `>= 2` 只标的时自动浮现的「横向对比 N 只标的」轻建议按钮，发送时自动拼装标准化对比表 + 归一化 `.chart.json` v2 活图 + 核心差异结论指令）；
  - 打磨窄屏 / 移动端（`<= 64rem` iPad 与 `<= 48rem` 手机 Tailscale 远程）响应式布局与 `@media (hover: none)` 触控降级（单行横滑 `@` 分类条、底栏与选区工具栏防溢出折行/夹紧、触控热区放大与表格/Excel 横滑手势防冲突，零新增裸 `px` 与色值）。
- **`tests/research_web/test_fingpt_v3_m2_deep_research_and_mentions.py`、`tests/javascript/research_web_fingpt_v2_m1.test.mjs`、`v2_m2.test.mjs` & `v3_m2.test.mjs`**：更新空状态页会话概览、研究时点交互保存与防压扁 CSS 断言、左侧运行中项无冗余进度条断言、`/deep` 激活态芯片断言、T3 Code 风格展开时间线断言、全市场目录与 `MultiAssetDirectory`（ETF/公募基金/可转债）拼音缩写 `@` 联想单测，以及 `[S1]` 悬浮溯源卡、跨会话历史记忆唤醒与 `/compare` 横向对比工作流单测。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅调整既有 FinGPT 前端组件交互与样式并更新单测与文档，未新增路由、持久化或外部依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"修复既有 mentions.py 对 asset_workspace.directory 的属性接入并新增内部只读缓存辅助模块 multi_asset_directory.py 复用既有已登记东方财富公开只读目录端点，未改变 API 路径、入参、响应结构或外部依赖。","diagrams":[]} -->
