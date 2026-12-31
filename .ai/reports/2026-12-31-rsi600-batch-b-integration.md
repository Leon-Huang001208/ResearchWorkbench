# RSI 600-Question Batch B Integration: Deep Research, Portfolio Decision, Personal Exam & 600-Question Matrix

- **Date**: 2026-12-31
- **Host platform**: macOS (Mac mini, Apple Silicon)
- **Task type**: Feature development (Web-only, no desktop/sidecar changes)
- **Branch**: `feat/rsi600-batch-b-deep-portfolio-personal-matrix`

## Summary of Changes

1. **Track B1 — Pillar 6 Deep Research Center (`app/research_web/rsi_deep_research/`)**:
   - PIT macro 4-cycle identification (`unknown`/`transition` honest handling, resonance/divergence, confirmation lag, localized Investment Clock, 4-stage policy transmission with blocking counter-evidence), 5 industry prosperity templates (financial `NIM/CreditCost/ROE` inventory override), linked 3-statement Bear/Base/Bull + extreme stress test (`abs(assets-(liabilities+equity)) < 1e-4`), deterministic bisection market-implied expectations reverse-solver, dual price ceiling + 4 action gates, and duplicate/supplemental contract net-delta reconciliation.
   - Mounted `/api/research/rsi-deep/*` (7 endpoints) and V3 `DeepResearchCenter.tsx` (`ws-rsi600-deep`).
2. **Track B2 — Pillar 7 Portfolio Ledger, Look-through Risk, Decisions & Attribution (`app/research_web/rsi_portfolio/`)**:
   - Isolated `paper_simulation` and `personal_readonly` accounts with strict `live_execution_enabled=False` DB & HTTP guard, idempotent `receipt_id` deduplication, internal transfer zero fake return, overnight partial-cancel/gap reconciliation, multi-layer look-through risk with explicit `covered_weight`/`unknown_weight`, optimal 3-scenario trim planner, opportunity pool & immutable versioned Decision Memos requiring `strongest_counter_evidence` and full tranche triggers, and XIRR + reconciled layered/Human-vs-AI attribution.
   - Mounted `/api/research/rsi-portfolio/*` (12 endpoints) and V3 `PortfolioDecisionCenter.tsx` (`ws-rsi600-portfolio`).
3. **Track B3 — Pillar 8 Personal Handbook, Revocable Memory Vault, Blind Exam & Workflow Templates (`app/research_web/rsi_personal_exam/`)**:
   - Layered Personal Handbook with non-relaxable `hard_red_line` and scoped expiring non-hard exceptions, revocable Memory Vault where unconfirmed `ai_inference` never activates and revocation propagates to derivations and resists rollback resurrection, 3-pool independent Blind Exam Center with exposure retirement and critical-regression promotion blocking, and NL/structured workflow templates with side-effect-free 3-stage dry-run and selective branching diff.
   - Mounted `/api/research/rsi-personal/*` (20 endpoints) and V3 `PersonalExamHub.tsx` (`ws-rsi600-personal`).
4. **Track B4 — 600-Question Traceability Matrix & Honest Runtime Self-Audit (`app/research_web/rsi_matrix/`)**:
   - Deterministic parser for all Q1–Q600 decisions across all 8 pillars (live `docs/plans/2026-12-28-rwb-rsi.md` parse with graceful 600-row embedded fallback in clean checkouts), `mode=ro` SQLite tenant probes skipping unscoped tables, honest missing-module and safety-boundary disclosures.
   - Mounted `/api/research/rsi-matrix/*` (2 read-only endpoints) and V3 `Rsi600MatrixPanel.tsx` (`ws-rsi600-matrix`).
5. **Shared Integration, Contracts & CI Registration**:
   - Wired all 4 routers in `app/research_web/main_parts/routers.py`, added 15 parameter docs in `app/research_web/api_parameter_docs.py`, added 4 isolated Vite manualChunks in `vite.config.mjs` (every chunk `<190 KiB`), lazy-mounted all 4 workspaces in `ResearchRsi.tsx` under the quiet V3 underline sub-view tabs without adding Dock items.
   - Added `tests/research_web/test_rsi600_batch_b_integration.py` and registered all 5 new pytest files in `scripts/select_ci_pytest_shard.py` (`398 → 403`), `scripts/ci_pytest_weights.json`, `scripts/ci_scope.py`, `docs/actions-budget.md`, `tests/javascript/actions_quota_governance.test.mjs`, and `tests/unit/test_select_ci_pytest_shard.py`.

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"在既有 ResearchRsi.tsx 极简下划线子视图切换条中通过 React.lazy + Suspense 与 4 份独立 Vite 分包（ws-rsi600-deep、ws-rsi600-portfolio、ws-rsi600-personal、ws-rsi600-matrix，全站全部 JS 分包均 <190 KiB）懒加载四套 Batch B V3 极简工作台及 4 份零裸 px/零裸色值样式表（barePx=0/0、bareColor=0/0），未新增左栏 Dock 项、顶层路由或外部前端依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 app/research_web/main_parts/routers.py 中挂接 rsi_deep_research、rsi_portfolio、rsi_personal_exam、rsi_matrix 四组账号隔离 FastAPI 路由（共 41 项接口，复用 resolve_request_principal 失败关闭 403 与纯标准库 WAL SQLite），同步 api_parameter_docs.py、architecture-map.json、04-api.md、文档中心与 Python 文件索引，未新增常驻进程、端口或第三方依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"在既有四路加权分片清单（select_ci_pytest_shard.py）、权重表（ci_pytest_weights.json）与范围映射（ci_scope.py）登记 Batch B 五项离线测试（test_rsi600_{deep_research,portfolio,personal_exam,matrix,batch_b_integration}.py，全量模块 398→403），同步 actions_quota_governance.test.mjs、test_select_ci_pytest_shard.py、docs/actions-budget.md、docs/AGENT_WORKFLOW.md 与 docs/DEVELOPMENT_MAP.md，不改变工作流拓扑、执行器或超时。","diagrams":[]} -->
<!-- architecture-review {"group":"datahub","structure":"unchanged","reason":"sync_all_contracts.py 仅同步只读文档中心元数据，未变更 DataHub 数据源、提供方契约、月度存储 Schema 或工具集。","diagrams":[]} -->
