# FinGPT 单章子智能体定向重跑与终稿刷新（Track 3）

macOS 全栈功能开发（分支 `feat/fingpt-chapter-rerun`，基线 `origin/master` `41e12a6e3`）。详情见 [FinGPT 问答说明](../../docs/research-web-ai-qa.md) 与 [Research Web 前端](../../docs/research-web-ui.md)。

## 改动要点

1. **后端单章重跑引擎与 API（`app/research_web/fingpt_harness/{branch_rerun,orchestrator,routes}.py`）**：
   - 新增端点 `POST /api/research/fingpt-harness/sessions/{sid}/branches/{branch_id}/rerun`（请求体 `{ turn_id?, instruction?, refresh_synthesis=true }`），强制核验 `X-Research-User-Action: ?1`（`403`）、会话存在（`404`）、分支/轮次存在（`404`）及无活跃轮次冲突（`409`）。
   - 新增独立模块 `branch_rerun.py`：仅在当前工作区重跑目标章节子智能体（完整保留兄弟章节产物、摘要与状态，透传可选 `instruction` 修订指令），发射 `collab_branch_started`、`collab_branch_progress`、`collab_branch_completed`/`collab_branch_failed` 与标准 `collab_branch_status`/`turn_meta`/`timeline` 事件；成功且 `refresh_synthesis=true` 时运行 Lead Synthesis 融合更新章节与保留兄弟章节并发布 `collab_synthesis`（`reset_answer=true`）与流式终稿刷新；单章失败或 `refresh_synthesis=false` 时完整保留既有终稿正文。
2. **前端客户端与极简无框活动交互（`fingpt-harness-client.mjs`、`fingpt-terminal.mjs`、`fingpt-m2-types.ts`、`FinGPTResearchPanel.tsx`、`FinGPTTerminal.tsx`、`fingpt-terminal.css`）**：
   - 客户端新增 `rerunBranch(sessionId, branchId, opts)` 与 `applyHarnessEvent` 对 `collab_branch_{started,progress,completed,failed}` 及 `collab_synthesis.reset_answer` 的归约支持，接入 `m3` 桥接实现会话无感切换实时流。
   - 右侧「活动」面板子智能体行悬停动作与子智能体详情顶栏新增无框「重跑本章」按钮（会话运行中禁用，支持轻量行内修订输入与「同步刷新终稿」选项），严守 `UI_STANDARDS.md` 零裸 px > 3、零 `#hex`、零灰雾与 `--focus` 焦点环规范。
3. **测试与治理同步**：
   - 新增 `tests/test_fingpt_chapter_rerun.py` 与 `tests/javascript/research_web_fingpt_chapter_rerun.test.mjs`，并同步 `docs/architecture/research-web/architecture-map.json`、`docs/generated/py_file_index.md`、`docs/research-web-ai-qa.md`、`docs/research-web-ui.md` 与 `docs/architecture/research-web/readme-review.json`。

<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"在既有 FinGPT 外置 Harness 编排器与 FastAPI 路由边界内新增单章子智能体定向重跑端点与编排模块 branch_rerun.py，复用现有 SessionLedgerStore、SessionWorkspace、MCP 桥接与 SSE 事件流，不新增服务、进程、数据库或第三方依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"仅在既有 FinGPT 客户端、活动面板子智能体行及详情顶栏新增无框「重跑本章」触发器与行内修订输入，复用既有壳层桥接、样式令牌与 SSE 状态归约，无新增页面路由、依赖或架构边界变更。","diagrams":[]} -->
