# RSI Wave 11: Forecast Tracking Ledger, L2/L3 Research Evolution Center & A03–A20 Pre-Live Readiness Ops

- **Date**: 2026-12-31
- **Host platform**: macOS (Mac mini, Apple Silicon)
- **Task type**: Feature development (Web-only, no desktop/sidecar changes)
- **Branch**: `feat/rsi-wave11-forecast-evolution-prelive`

## Summary of Changes

1. **Track 1 — Qualitative & Fundamental Forecast Tracking Ledger**:
   - Added pure-stdlib `app/research_web/research_rsi/forecast_ledger.py` persisting append-only forecasts and settlement records in WAL SQLite (`<store.root>/rsi_forecast_ledger.sqlite3`) with `BEFORE UPDATE`/`BEFORE DELETE` immutability triggers, strict `owner` tenant isolation, symlink/reparse path checks, and honest `None` zero-denominator aggregate metrics.
   - Added V3 editorial `RsiForecastLedgerPanel.tsx` + `rsi-wave11-forecast.css` (`barePx=0`, `bareColor=0`, zero pills/dots/GlassCard/`innerHTML`).
2. **Track 2 — L2 Reusable Asset Registry & L3 Longitudinal Research Progress Center**:
   - Added pure-stdlib `app/research_web/research_rsi/evolution_center.py` (`<store.root>/rsi_evolution_registry.sqlite3` WAL SQLite) providing `register_component`, `distill_from_draft`, `update_component_lifecycle`, `list_components`, and read-only `compute_research_progress` with strict `owner` isolation, idempotent fingerprint version-bumping, adoption audit trails, and honest `None` zero-denominator L3 rates.
   - Added V3 editorial `RsiEvolutionCenterPanel.tsx` + `rsi-wave11-evolution.css` (`barePx=0`, `bareColor=0`).
3. **Track 3 — L1 Pre-Live Readiness Evaluator & Monthly Observation Audit Pack**:
   - Added 100% read-only, pure-stdlib `app/research_web/research_rsi/prelive_readiness.py` (`evaluate_prelive_readiness`, `build_prelive_audit_pack`, `evaluate_draft_prelive`) evaluating all 8 A03–A20 gates fail-closed and generating deterministic JSON + Chinese Markdown monthly audit packs with research-only disclaimer.
   - Added V3 editorial `RsiPreliveReadinessPanel.tsx` + `rsi-wave11-prelive.css` (`barePx=0`, `bareColor=0`).
4. **Thin Route & Lazy UI Integration**:
   - Added `app/research_web/research_rsi/wave11_routes.py` and wired all 8 endpoints in `app/research_web/research_draft_routes.py` (with static `/rsi/forecasts*` and `/rsi/evolution/*` routes strictly registered before `/{draft_id}`), reusing `_drafts()` tenant auth and returning fail-closed 400/403/404/409/422 errors.
   - Mounted all 3 panels in `app/research_web/ui_frontend/src/ResearchRsi.tsx` via `React.lazy` + `Suspense` and dedicated Vite chunk `ws-rsi-wave11` (`vite.config.mjs`, 48.2 KiB; all 41 JS chunks strictly `< 190 KiB`) behind a quiet V3 underline sub-view bar (`研究主流程` | `预测账本` | `进化中心` | `实盘自检`, plus quick links from M6/M7).
   - Added end-to-end HTTP integration suite `tests/research_web/test_rsi_wave11_routes.py` and registered all 4 Wave 11 pytest modules in `scripts/select_ci_pytest_shard.py` (`389 → 393`), `scripts/ci_pytest_weights.json`, `tests/javascript/actions_quota_governance.test.mjs`, and `docs/actions-budget.md`.
5. **Governance & Sync**:
   - Rebuilt `shell-dist/`, synced Documentation Center, API Atlas, `docs/generated/py_file_index.md`, `architecture-map.json`, `04-api.md`, `readme-review.json`, `docs/research-rsi.md`, `docs/research-web-ui.md`, `docs/DEVELOPMENT_MAP.md`, and `docs/AGENT_WORKFLOW.md`.

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 ResearchRsi.tsx 壳层内新增极简下划线子视图切换条与 M6/M7 实盘自检直达入口，通过 React.lazy + Suspense 与 vite.config.mjs 独立分包 ws-rsi-wave11（48.2 KiB，全站 41 份 JS 分包 <190 KiB）懒加载 RsiForecastLedgerPanel、RsiEvolutionCenterPanel 与 RsiPreliveReadinessPanel 及 3 份零裸 px/零裸色值样式表，未新增左栏 Dock 入口、顶层路由或外部前端依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 research_draft_routes.py（/api/research/research-drafts 前缀，且静态路径严格位于 /{draft_id} 之前）通过 research_rsi/wave11_routes.py 挂接 8 条 Wave 11 路由，对接纯标准库 forecast_ledger.py、evolution_center.py（账号隔离 WAL SQLite）与 100% 只读 prelive_readiness.py，同步 architecture-map.json、04-api.md、文档中心与 Python 文件索引，未新增服务进程、端口或第三方依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"在既有四路加权分片清单（select_ci_pytest_shard.py）与权重表（ci_pytest_weights.json）登记 Wave 11 四项离线测试（test_rsi_forecast_ledger.py、test_rsi_evolution_center.py、test_rsi_prelive_readiness.py、test_rsi_wave11_routes.py，全量模块 389→393），同步 actions_quota_governance.test.mjs、docs/actions-budget.md 与 docs/AGENT_WORKFLOW.md，不改变工作流拓扑、执行器或超时。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"sync_all_contracts.py 仅同步只读文档中心元数据，未变更 DataHub 数据源、提供方契约、月度存储 Schema 或工具集。","diagrams":[]} -->
