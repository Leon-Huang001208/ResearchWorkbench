# FinGPT 前后端架构模块化重构与 T3-Code 对话刻度尺升级

macOS 功能重构与架构治理（分支 `refactor/fingpt-architecture`，基线 `origin/fix/table-copy-tooltip-and-editing-idle` `08a3a4806`）。详情见 [Research Web 前端](../../docs/research-web-ui.md) 与 [FinGPT](../../docs/research-web-ai-qa.md)。

## 改动要点

1. **FinGPT TSX 前端模块化拆分与 T3-Code 左侧对话刻度尺（`FinGPTTerminal.tsx` + `src/fingpt/*`）**：
   - 将巨石组件 `app/research_web/ui_frontend/src/FinGPTTerminal.tsx`（`6,886` → `3,201` 行，减少 `53.5%`）拆分为 13 个高内聚子模块：`fingpt-types.ts`、`fingpt-helpers.ts`、`FinGPTAutocompleteList.tsx`、`FinGPTCollabPopover.tsx`、`FinGPTComposer.tsx`、`FinGPTFullscreenReader.tsx`、`FinGPTLegacyDesk.tsx`、`FinGPTMarkdown.tsx`、`FinGPTMemoryRecallBar.tsx`、`FinGPTMessageRow.tsx`、`FinGPTQuotePopover.tsx`、`FinGPTResearchTrail.tsx` 与 `FinGPTTurnRail.tsx`，同时移除不可达的旧 AlphaDesk 死分支，完整保留 `TerminalModel`/`FinGPTTerminal` 导出、零 `dangerouslySetInnerHTML` 及全部 `data-*`/ARIA/CSS 契约。
   - 新增 `FinGPTTurnRail.tsx`，实现 T3-Code 风格左侧对话刻度尺（`.fg-turn-rail.fg-rail`、`.fg-rail-tick`、`data-active="true"`、`aria-current="location"`、`data-wave-dist="0|1|2|3"` 磁吸波浪联动与上下边界限幅的 `.fg-rail-card` Q&A 预览卡，支持 1 轮及以上显示并在未回复时省略答复段）。
2. **FinGPT CSS 分域模块化与死样式清理（`fingpt-terminal.css` + `src/styles/fingpt/*`）**：
   - 将 `app/research_web/ui_frontend/src/styles/fingpt-terminal.css` 拆分为 9 个分域样式表（`layout.css`、`history-sidebar.css`、`messages-timeline.css`、`composer.css`、`research-panel.css`、`collab-handoff.css`、`reader-modals.css`、`responsive.css`、`dark-overrides.css`），清理 99 个确认死亡选择器（`12,862` → `11,554` 行），并补齐 T3-Code 左侧对话刻度尺及 Q&A 预览卡的亮/暗双主题与减弱动效样式；全量 `0` 新增裸 `px > 3px`、`0` 新增裸 `#hex`。
3. **壳层 `app.mjs` 解耦（`app/research_web/ui/app.mjs` + `fingpt-host-bridge.mjs`）**：
   - 将 FinGPT 宿主桥接与输入区胶水代码独立抽离至 `app/research_web/ui/fingpt-host-bridge.mjs`，将 `app/research_web/ui/app.mjs` 从 `260,104 B` 缩减至 `225,227 B`（`-34.06 KiB`，远低于 `262,144 B` 预算上限），严格保留 `[data-rwb-react-fingpt]` 挂载隔离与全部对外契约。
4. **外置 Harness 编排器内部拆分（`app/research_web/fingpt_harness/orchestrator.py` + 6 个内部模块）**：
   - 将 `orchestrator.py`（`4,095` → `1,098` 行）按职责拆分为 6 个内部模块：`event_bus.py`、`harness_resolution.py`、`prompt_builder.py`、`resume_handoff.py`、`turn_dispatch.py`、`turn_streaming.py`，全部采用项目日志设施 `get_logger(__name__)` 并保持 `FinGPTHarnessOrchestrator` 全部对外方法、HTTP/SSE 协议与存储布局 100% 兼容，同步更新 `docs/generated/py_file_index.md`。

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"将既有 FinGPT 前端 TSX、CSS 与 app.mjs 宿主桥接代码按职责拆分为同包内部子模块并升级左侧对话刻度尺组件与样式，不新增路由、外部依赖、持久化或独立进程边界。","diagrams":[]} -->
<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"将既有 app/research_web/fingpt_harness/orchestrator.py 按内部职责拆分为同包 6 个辅助模块（event_bus/harness_resolution/prompt_builder/resume_handoff/turn_dispatch/turn_streaming），完整保留既有 FinGPTHarnessOrchestrator 接口、HTTP/SSE 路由、MCP 桥接与会话账本存储结构，无新增服务、持久化表或外部依赖。","diagrams":[]} -->
