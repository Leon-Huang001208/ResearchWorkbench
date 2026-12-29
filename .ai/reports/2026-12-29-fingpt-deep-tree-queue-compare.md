# FinGPT Wave-2：`/deep` 二级子任务树、运行中排队消息与一等 `compare_mode`

macOS 功能开发与端到端验收（分支 `feat/fingpt-deep-tree-queue-compare`，基线 `origin/master` `227d142da`）。详见 [Research Web 前端](../../docs/research-web-ui.md) 与 [FinGPT](../../docs/research-web-ai-qa.md)。

## 改动要点

1. **AlphaEngine `/deep` 蓝图卡二级子任务树（`1.1`/`1.2`）端到端透传**
   - 前端（`FinGPTPlanOutlineCard.tsx`、`messages-timeline.css`、`fingpt-m2-types.ts`、`fingpt-harness-client.mjs`、`fingpt-terminal.mjs`）：`parsePlanOutline` 解析并挂载父章下的 `1.1`/`1.2` 与 `- 1.1` 子任务（继续屏蔽 `- 悲观情景：` 等嵌套情景要点）；仅在 `/deep` 卡片默认折叠展示 `N 项 ⌄`，展开后支持勾选、无框原地编辑、悬停移除与 `+ 添加子任务`，确认时透传 `confirmed_outline.chapter_specs[].subtasks`；`/plan` 保持纯净单层。
   - 后端（`routes.py`、`subagents.py`、`prompt_builder.py`）：`ConfirmedOutlineChapterSpecPayload` 接受可选 `subtasks: list[str]`，确认提纲执行时按二级树初始化 `artifacts/todo.md`（fail-safe `try/except OSError`）并注入分章并行子智能体、汇总章节与单 Agent 提示词。
2. **T3-Code 运行中排队追问（Queued Follow-Up Messages）**
   - 前端（`FinGPTTerminal.tsx`、`FinGPTComposer.tsx`、`composer.css`、`dark-overrides.css`）：按会话维护 `queuedBySession`；运行中按 Enter 或点蓝色圆键加入排队而不中断当前轮，在输入区上方右对齐渲染虚线圆角卡片（支持展开全文、`↑ 立即发送` 立即纠偏、`✎` 放回编辑、`×` 移除）；当前轮正常完成（`completed` 且无错误）后自动 FIFO 依次发出下一条，手动停止/失败时保留队列不误触发。
3. **一等后端 `compare_mode: bool` 与会话状态收口**
   - 后端（`routes.py`、`orchestrator.py`、`turn_dispatch.py`、`events.py`、`prompt_builder.py`、`subagents.py`）：`POST /sessions/{sid}/turns` 接受 `compare_mode: bool = False`，持久化至 `turn_meta["compare_mode"]`，在 `build_mode_instructions` 服务端注入标准化横向对比输出指令（对比表、100 基数净值活图与分歧/风险结论），用户正文保持零模板污染。
   - 前端（`FinGPTTerminal.tsx`、`FinGPTComposer.tsx`、`FinGPTMessageRow.tsx`、`fingpt-helpers.ts`、`fingpt-types.ts`、`fingpt-harness-client.mjs`、`fingpt-terminal.mjs`）：`/compare` 与 `/plan`、`/deep` 互斥切换，切会话/新建时自动清空 `compareMode`/`planMode`，编辑历史消息按 `turnMeta.compareMode` 还原状态，统一经 `stripLegacyCompareBoilerplate` 清洗旧历史会话残留的 `[横向对比工作流]` 文本。

## 平台与验收范围

- **宿主平台**：macOS（Mac mini），任务类型为功能开发。
- **本平台验收**：前端 `build-ui`、`check_ui_tokens.mjs`、`project-constraints.mjs`、`check_documentation_governance.mjs`、`generate_py_file_index.py --check`、`check_layer_boundaries.py`、`check_doc_health.py --enforce-ratchet`、`check_dependency_hygiene.py`、`ruff`/`black`/`isort`、全套 FinGPT JS 测试、全套 FinGPT Python pytest 及独立临时端口 Chrome 亮/暗视觉验收。
- **跨平台状态**：Windows / Linux 原生及同平台 CI：`NOT_RUN`（按平台归属交由对应真机处理，不阻断 Mac 本平台任务）。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅在既有 FinGPT 前端工作区、提纲卡、输入区与 harness client 内部扩展二级子任务展示、会话级排队消息与 compareMode 字段透传，不新增页面路由、存储介质或外部依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"仅在既有 fingpt_harness 轮次请求与编排模块中为 confirmed_outline.chapter_specs 增加可选 subtasks 字段并新增可选 compare_mode 布尔参数以服务端拼装提示词，不改变服务边界、端点结构、存储格式或外部依赖。","diagrams":[]} -->
