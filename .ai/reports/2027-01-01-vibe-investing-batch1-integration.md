# Vibe Investing Upgrade Batch 1 Integration: Persistent Workspace, RSI-600 MCP Bridge, Live Data Bridge & Select-to-Ask

- **Date**: 2027-01-01
- **Host platform**: macOS (Mac mini, Apple Silicon)
- **Task type**: Feature development (Web-only, no desktop/sidecar changes)
- **Branch**: `feat/vibe-investing-batch1-workspace-mcp-live`

## Summary of Changes

1. **Track V1 — Persistent Workspace Canvas, Sandboxed HTML Dashboard & On-Demand Skill Router (`app/research_web/vibe_workspace/`)**:
   - SQLite WAL `vibe_workspaces.sqlite3` + symlink/traversal-safe per-tenant workspace artifacts (`read_only=True` `.py` scripts), parallel subagent cards with verbatim steering, deterministic zero-CDN graphite/amber HTML dashboard compiler (`csp_sandbox="allow-scripts"`), and 7-skill on-demand router with token budget savings.
   - Mounted `/api/research/vibe-workspace/*` (11 endpoints) and lazy `VibeWorkspaceSplitPane.tsx` (`ws-vibe-workspace`).
2. **Track V2 — RSI-600 16-Tool Local MCP Bridge (`app/research_web/fingpt_harness/mcp_bridge_parts/rsi600_tools.py` & `local_router.py`)**:
   - Registered and dispatched all 16 tenant-isolated `rwb_rsi_*` tools through `/mcp/harness` (`tools/list` + `tools/call`) with `owner_scoped=True`, `live_execution_enabled=False`, and fail-closed `owner_required` enforcement.
3. **Track V3 — Read-Only Local Real Data Bridge (`app/research_web/rsi_live_bridge/`)**:
   - Strict `?mode=ro` SQLite + `pit_facade` read-only adapters for company valuation prefill (preserving legitimate `0.0` financials), T-1 zero-lookahead sector rotation panels, and human-confirmed forecast settlement hints (`auto_settled=False`, `requires_human_confirm=True`).
   - Mounted `/api/research/rsi-live-bridge/*` (4 endpoints) and lazy `LiveDataBridgeBar.tsx` (`ws-vibe-bridge`) inside `DeepResearchCenter.tsx`, `StrategyStudioWorkspace.tsx`, and `RsiForecastLedgerPanel.tsx`.
4. **Track V4 — Select-to-Ask Event Bus & Floating Popover (`app/research_web/ui_frontend/src/vibe/`)**:
   - Zero-dependency `selectToAskBus.ts` + `SelectToAskPopover.tsx` (`ws-vibe-s2a`) wired from `DeepResearchCenter.tsx`, `StrategyStudioWorkspace.tsx`, and `PortfolioDecisionCenter.tsx` directly into `FinGPTTerminal.tsx` & `FinGPTWorkspace.tsx` composers.
5. **CI Registration & Contracts**:
   - Added `tests/research_web/test_vibe_batch1_integration.py` and registered all 4 new pytest files in `select_ci_pytest_shard.py` (`404 → 408`), `ci_pytest_weights.json`, `ci_scope.py`, `docs/actions-budget.md`, `actions_quota_governance.test.mjs`, and `test_select_ci_pytest_shard.py`.

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 FinGPTTerminal/FinGPTWorkspace 与 RSI 工作台（DeepResearchCenter、StrategyStudioWorkspace、RsiForecastLedgerPanel、PortfolioDecisionCenter）中通过 React.lazy + Suspense 及 3 份独立 Vite 分包（ws-vibe-workspace、ws-vibe-bridge、ws-vibe-s2a，均 <190 KiB）挂载持久化工作空间分栏、只读真数桥接条与划选即问浮层，3 份新样式表满足 barePx=0/0、bareColor=0/0 与双轨减动效，未新增左栏 Dock 项、顶层路由或外部前端依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 app/research_web/main_parts/routers.py 中挂接 vibe_workspace 与 rsi_live_bridge 两组账号隔离 FastAPI 路由（共 15 项接口，复用 resolve_request_principal 失败关闭 403、Cache-Control: private, no-store 与纯标准库 SQLite），同步 api_parameter_docs.py、architecture-map.json、04-api.md、文档中心与 Python 文件索引，未新增常驻进程、端口或第三方依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"alphadesk-qa","structure":"unchanged","reason":"在既有 FinGPT 本地 /mcp/harness 路由器（local_router.py 与 token_registry.py）接入 rsi600_tools.py 全部 16 项租户隔离 RSI-600 工具的 tools/list 与 tools/call 分发（严格 owner_scoped=True、live_execution_enabled=False 与失败关闭 owner_required），不改变会话编排、外部 PAT 协议或进程边界。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"在既有四路加权分片清单（select_ci_pytest_shard.py）、权重表（ci_pytest_weights.json）与范围映射（ci_scope.py）登记 Batch 1 四项离线测试（test_vibe_{workspace,rsi600_mcp_tools,live_data_bridge,batch1_integration}.py，全量模块 404→408），同步 actions_quota_governance.test.mjs、test_select_ci_pytest_shard.py、docs/actions-budget.md 与 docs/research-web-fingpt-comparison.md，不改变工作流拓扑、执行器或超时。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"sync_all_contracts.py 仅同步只读文档中心元数据，未变更 DataHub 数据源、提供方契约、月度存储 Schema 或工具集。","diagrams":[]} -->
