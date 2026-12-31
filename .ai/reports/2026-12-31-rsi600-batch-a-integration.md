# RSI 600-Question Batch A Integration: Autopilot Hub, Today Command Deck, Strategy Studio & Knowledge Graph

- **Date**: 2026-12-31
- **Host platform**: macOS (Mac mini, Apple Silicon)
- **Task type**: Feature development (Web-only, no desktop/sidecar changes)
- **Branch**: `feat/rsi600-batch-a-autopilot-today-studio-kg`

## Summary of Changes

1. **Track A1 — Autonomous Research Orchestration Hub (`app/research_web/rsi_autopilot/`)**:
   - Pure-stdlib WAL SQLite orchestration engine, budget guard & kill-switch, 9 specialist roles with Q146 COI guard, IC review with verbatim minority opinions, and mandatory human final gate (`auto_live_trading_granted=False`).
   - Mounted `/api/research/rsi-autopilot/*` (8 endpoints) and V3 `AutopilotResearchHub.tsx` (`ws-rsi600-autopilot`).
2. **Track A2 — Today Command Deck (`app/research_web/rsi_today/`)**:
   - Pure-stdlib WAL SQLite decision queue (immutable SQLite audit triggers), event dedup & material-revision resurfacing, live read-only aggregation + Q218 blind-spot disclosure, 1m/5m/deep consistent reading, daily/weekly/monthly cadence, and time-budget deferral.
   - Mounted `/api/research/rsi-today/*` (5 endpoints) and lazy-mounted `TodayCommandDeck.tsx` (`ws-rsi600-today`) inside `TodayWorkspace.tsx` (`#/today`) while preserving all existing controlled props and exports.
3. **Track A3 — Strategy 5-View Studio (`app/research_web/rsi_strategy_studio/`)**:
   - Bidirectional 5-view Strategy IR with immutable SQLite versions, Q90 PIT DAG validator, Factor Factory (`draft`/`shared` tenant isolation + Spearman RankIC/Pearson IC/IC_IR/decay), ML walk-forward evaluator with strict Q116 holdout isolation, and T-1 zero-lookahead Sector Rotation backtest.
   - Mounted `/api/research/rsi-studio/*` (9 endpoints) and V3 `StrategyStudioWorkspace.tsx` (`ws-rsi600-studio`).
4. **Track A4 — Knowledge Graph, Report Intake, Lineage & Obsidian Sync (`app/research_web/rsi_knowledge/`)**:
   - 9-category L0–L3 report intake with Q65 dedup & `full_text_available` guard, Q21/Q22/Q521–Q522 lineage & BFS invalidation, Q162 time-bounded aliases & reversible entity merge, Q165/Q166 multi-hop shock propagation with honest unknown exposure (`None != 0`), and deterministic non-mutating Obsidian export/annotation queue.
   - Mounted `/api/research/rsi-knowledge/*` (18 endpoints) and V3 `KnowledgeGraphWorkspace.tsx` (`ws-rsi600-kg`).
5. **Shared Integration, Contracts & CI Registration**:
   - Wired all 4 routers in `app/research_web/main_parts/routers.py`, added 14 parameter docs in `app/research_web/api_parameter_docs.py`, added 4 isolated Vite manualChunks in `vite.config.mjs` (every chunk `<190 KiB`), mounted `AutopilotResearchHub`/`StrategyStudioWorkspace`/`KnowledgeGraphWorkspace` in `ResearchRsi.tsx` under the quiet V3 underline sub-view tabs without adding Dock items.
   - Added `tests/research_web/test_rsi600_batch_a_integration.py` and registered all 5 new pytest files in `scripts/select_ci_pytest_shard.py` (`393 → 398`), `scripts/ci_pytest_weights.json`, `scripts/ci_scope.py`, `docs/actions-budget.md`, `tests/javascript/actions_quota_governance.test.mjs`, and `tests/unit/test_select_ci_pytest_shard.py`.

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 TodayWorkspace.tsx（#/today）与 ResearchRsi.tsx 极简下划线子视图切换条中通过 React.lazy + Suspense 与 4 份独立 Vite 分包（ws-rsi600-autopilot、ws-rsi600-today、ws-rsi600-studio、ws-rsi600-kg，全站全部 JS 分包均 <190 KiB）懒加载四套 V3 极简工作台及 4 份零裸 px/零裸色值样式表（barePx=0/0、bareColor=0/0），未新增左栏 Dock 项、顶层路由或外部前端依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 app/research_web/main_parts/routers.py 中挂接 rsi_autopilot、rsi_today、rsi_strategy_studio、rsi_knowledge 四组账号隔离 FastAPI 路由（共 40 项接口，复用 resolve_request_principal 失败关闭 403 与纯标准库 WAL SQLite），同步 api_parameter_docs.py、architecture-map.json、04-api.md、文档中心与 Python 文件索引，未新增常驻进程、端口或第三方依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"在既有四路加权分片清单（select_ci_pytest_shard.py）、权重表（ci_pytest_weights.json）与范围映射（ci_scope.py）登记 Batch A 五项离线测试（test_rsi600_{autopilot,today_command,strategy_studio,knowledge_graph,batch_a_integration}.py，全量模块 393→398），同步 actions_quota_governance.test.mjs、test_select_ci_pytest_shard.py、docs/actions-budget.md、docs/AGENT_WORKFLOW.md 与 docs/DEVELOPMENT_MAP.md，不改变工作流拓扑、执行器或超时。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"sync_all_contracts.py 仅同步只读文档中心元数据，未变更 DataHub 数据源、提供方契约、月度存储 Schema 或工具集。","diagrams":[]} -->
