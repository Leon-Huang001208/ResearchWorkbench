# FinGPT 新建研究空状态页常驻「会话概览」按钮

macOS UI 交互微调（分支 `codex/fingpt-inspector-empty-state`，基于 `origin/master` `2b1d437daf8c578969eedf2b1e670269899d41a5`）。详情见[前端文档](../../docs/research-web-ui.md)。

## 改动要点

- **`app/research_web/ui_frontend/src/ContextPanel.tsx` & `styles/fingpt-terminal.css`**：移除右上角 `.fg-top-tools` 内「会话概览」按钮与 `data-session-inspector` 浮层的 `hasActiveSession` 显隐门控，使新建研究空页也能直接打开「会话概览」查看与修改「研究时点」（`as_of`）；仅在已有 `study?.sessionId` 时懒拉取交付渠道列表，并将 `turnRosterRows` 的单轮兜底限定在 `hasActiveSession` 为真时生效，避免空页误显“第 1 轮已完成”。同时修复 `.fg-overview button { width: 100% }` 压扁 `<input type="date">` 与内联按钮的选择器优先级冲突，改为 `draftAsOf` 本地编辑态（点「完成」/按 `Enter`/点「清除」/关闭浮层提交保存，不再在输入中途关闭）。
- **`app/research_web/ui_frontend/src/FinGPTTerminal.tsx` & `styles/fingpt-terminal.css`**：移除底栏常驻的「深度研究」胶囊，并将 `/deep`（深度研究）与 `/plan`（Plan）统一为发送前按需出现在底栏 `+` 右侧的可关闭模式芯片（默认关闭时底栏仅留 `+`，激活时无多余左图标，触发时保留已输入文本与内联令牌）。
- **`app/research_web/ui_frontend/src/FinGPTHistorySidebar.tsx` & `FinGPTTerminal.tsx`**：移除左侧运行中会话项底部冗余的 `<progress>` 横向进度条，仅保留标题行右侧的 `◌ 工作中` 状态提示。
- **`app/research_web/ui_frontend/src/FinGPTTerminal.tsx` & `styles/fingpt-terminal.css`**：将 `工作了 X 分 Y 秒` 折叠头与展开态对齐 T3 Code 视觉与交互——已完成头去掉多余锤子图标与右侧时间戳（收起 `>`、展开 `⌄`），展开区彻底移除左侧竖线、缩进与内嵌滚动限制；阶段说明改用 `SafeMarkdown` 按正常正文排版渲染，连续混合动作合并为单行摘要（如 `已运行 1 条命令 和 已读取 3 个文件`、`已更改 N 个文件`）并在右侧显示步级时间，完成时间移至回答底栏操作图标旁；右侧用户消息气泡 `.fg-user` 由重黑底白字改为 T3 Code 柔和浅灰底 + 正文色（暗色模式适配 `--selected`），气泡内内联令牌同步恢复为常规浅底配色。
- **`app/research_web/fingpt_harness/{mentions,multi_asset_directory,orchestrator}.py`、`FinGPTRichComposer.tsx` & `FinGPTTerminal.tsx`**：修复 `@` 标的联想未接入 `research_service.asset_workspace.directory`（全市场 31,295 条 A/港/美股与指数拼音缩写目录）的断层；新增 `multi_asset_directory.py`（复用已登记只读东方财富 `fundcode_search.js` 与 `RPT_BOND_CB_LIST`，按账号落地 0600 原子缓存 24h TTL）接入全市场 1,658 只场内 ETF、29,437 只公募基金与 303 只在市可转债拼音名录，同步接入用户自选表及主流商品现货/国内期货主力基准目录与 6 位代码直达合成；前端放宽 `@`/`$` 触发边界支持中文后直接输入（如 `分析一下@gzmt`，同时保持避开邮箱），并支持中文 IME 拼写期间实时弹出候选、右侧展示具体资产类别徽章（`股票`/`ETF`/`基金`/`指数`/`债券`/`商品`/`期货`）。
- **`tests/research_web/test_fingpt_v3_m2_deep_research_and_mentions.py`、`tests/javascript/research_web_fingpt_v2_m1.test.mjs`、`v2_m2.test.mjs` & `v3_m2.test.mjs`**：更新空状态页会话概览、研究时点交互保存与防压扁 CSS 断言、左侧运行中项无冗余进度条断言、`/deep` 激活态芯片断言、T3 Code 风格展开时间线断言，以及全市场目录与 `MultiAssetDirectory`（ETF/公募基金/可转债）拼音缩写 `@` 联想单测。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅调整既有 FinGPT 前端组件交互与样式并更新单测与文档，未新增路由、持久化或外部依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"修复既有 mentions.py 对 asset_workspace.directory 的属性接入并新增内部只读缓存辅助模块 multi_asset_directory.py 复用既有已登记东方财富公开只读目录端点，未改变 API 路径、入参、响应结构或外部依赖。","diagrams":[]} -->
