# Vibe Investing Upgrade Batch 2 Integration: Polars AlphaPurify, Shadow Account & Left-Rail Convergence

- **Date**: 2027-01-01
- **Host platform**: macOS (Mac mini, Apple Silicon)
- **Task type**: Feature development (Web-only, no desktop/sidecar changes)
- **Branch**: `feat/vibe-investing-batch2-polars-shadow-converge` (stacked on `feat/vibe-investing-batch1-workspace-mcp-live`)

## Summary of Changes

1. **Authorized Dependency Lock (`requirements/web.in` & `requirements/web.lock`)**:
   - Added `polars>=1.20` (explicitly authorized by user A1) and regenerated `requirements/web.lock` with `uv pip compile --universal --python-version 3.12 --generate-hashes --no-strip-markers` (`polars==2.2.0` + `polars-runtime-32==2.2.0`, SHA-256 hashes verified).
   - Verified `scripts/check_dep_security_and_drift.py` PASS (`py_issues=0`, `node_issues=0`) and documented install contract compatibility in `docs/research-web-installation.md`.
2. **Track V5 — Polars AlphaPurify Factor Purification, White-Box Backtest & Exposures (`app/research_web/rsi_alphapurify/`)**:
   - 44 Polars+NumPy factor purification methods across 5 families, T-1 quantile backtest with dynamic intra-period weight drift & exact `(date, quantile)` white-box constituent attribution (`|Δ| < 1e-6`), and Pearson/Spearman correlation matrices + Fama-MacBeth attribution.
   - Mounted `/api/research/rsi-alphapurify/*` (4 endpoints) with fail-closed `403` and `Cache-Control: private, no-store`; lazy chunk `ws-vibe-alphapurify`.
3. **Track V6 — Shadow Account Replay & 30/90-Day Cash Calendar (`app/research_web/rsi_shadow/`)**:
   - UTF-8/UTF-8-SIG/GBK/GB18030 broker CSV import with SHA-256 deduplication, SQLite `CHECK (live_execution_enabled = 0)` + strict `owner` tenant scoping, first-divergence detection, 5 single-variable counterfactual rule replays (rejecting multi-rule overrides), and 30/90-day cash calendar shortfall math.
   - Mounted `/api/research/rsi-shadow/*` (4 endpoints) with fail-closed `403` and `Cache-Control: private, no-store`; lazy chunk `ws-vibe-shadow`.
4. **Track V7 & Integration — Left-Rail Domain Convergence & `ResearchRsi.tsx` Slimming**:
   - Added `DomainModuleShell.tsx` + `registerVibeExtensions.ts` (`ws-vibe-convergence`), registering `strategy.alphapurify` and `portfolio.shadow` via `React.lazy`.
   - Converged Knowledge Graph, Strategy Studio / Polars AlphaPurify, Portfolio Decision / Shadow Account, and F9 Deep Valuation into existing left-rail modules (`LogicWorkspace`, `StrategyFrameworksWorkspace`, `SimulationWorkspace`, `AssetF9View`).
   - Slimmed `ResearchRsi.tsx` from 11 crowded tabs to 6 crisp core tabs (`研究主流程 | 自主投研 | 预测账本 | 进化中心 | 实盘自检 | 600问总览`) plus 4 quiet direct links to the converged left-rail modules (retaining backward-compatible `?w11=` routing).
5. **CI Registration & Contracts**:
   - Added `tests/research_web/test_vibe_batch2_integration.py` and registered all 3 new pytest files in `select_ci_pytest_shard.py` (`408 → 411`), `ci_pytest_weights.json`, `ci_scope.py`, `docs/actions-budget.md`, `actions_quota_governance.test.mjs`, and `test_select_ci_pytest_shard.py`.

<!-- architecture-review {"group":"ui","structure":"unchanged","reason":"新增 DomainModuleShell 与 registerVibeExtensions 懒加载扩展注册表（ws-vibe-convergence）及 ws-vibe-alphapurify、ws-vibe-shadow 共 3 份独立分包（均 <190 KiB），在既有 LogicWorkspace、StrategyFrameworksWorkspace、SimulationWorkspace 与 AssetF9View 中以静默下划线页签收敛 600 问/Batch 2 能力，并将 ResearchRsi 精简为 6 个核心页签与 4 条左栏直达链接；不新增左栏 Dock 项、顶层路由或外部前端依赖。","diagrams":[]} -->
<!-- architecture-review {"group":"research-api","structure":"unchanged","reason":"在既有 app/research_web/main_parts/routers.py 中挂接 rsi_alphapurify（4 项）与 rsi_shadow（4 项）两组账号隔离 FastAPI 路由（均复用 resolve_request_principal 失败关闭 403 与 Cache-Control: private, no-store；rsi_shadow SQLite 强约束 CHECK (live_execution_enabled = 0)），同步 architecture-map.json、04-api.md、文档中心与 Python 文件索引，未新增常驻进程或端口。","diagrams":[]} -->
<!-- architecture-review {"group":"packaging","structure":"unchanged","reason":"经用户明确授权在 requirements/web.in 新增 polars>=1.20 并以 uv pip compile 重编 requirements/web.lock（锁定 polars==2.2.0 与 polars-runtime-32==2.2.0 SHA-256 哈希），已核对 setup-web.sh、setup-web.cmd、scripts/setup_web.py 与 research-web-bootstrap.yml 沿用原干净安装合同，未改变安装入口或桌面打包边界。","diagrams":[]} -->
<!-- architecture-review {"group":"capabilities","structure":"unchanged","reason":"同步刷新 app/research_web/capabilities/pack-runtime-lock.json 的 lock_sha256 以匹配更新后的 requirements/web.lock（仅新增 polars==2.2.0 / polars-runtime-32==2.2.0），组合包 7 项核心依赖版本、策略校验与技能目录结构均未变更。","diagrams":[]} -->
<!-- architecture-review {"group":"verification-workflow","structure":"unchanged","reason":"新增 test_vibe_alphapurify.py、test_vibe_shadow.py 与 test_vibe_batch2_integration.py 三项离线回归，登记至 select_ci_pytest_shard.py（408→411）、ci_pytest_weights.json、ci_scope.py、docs/actions-budget.md、actions_quota_governance.test.mjs 与 test_select_ci_pytest_shard.py，不改变工作流拓扑、执行器或作业时限。","diagrams":[]} -->
<!-- architecture-review {"group":"operations","structure":"unchanged","reason":"仅将 app/research_web/architecture_topology.py 中 build_architecture_git_history 的只读 git log 子进程超时由 2.0s 放宽至 8.0s 以消除并行 CI 冷启动抖动，未新增或修改运行观测路由、存储或系统拓扑边界。","diagrams":[]} -->
