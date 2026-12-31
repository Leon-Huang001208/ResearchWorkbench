# Ghost Environment Variables & Legacy UI `.mjs` Sunset Audit

> **Status**: Machine-verified audit updated in Wave 6 Track I (base commit `2661a90c539b15ac33b976f1749b2e59deee10c0`; initial baseline Wave 5 Track F `1389164db70cf0b9e5a5a018bfe1d2c7972fc731`).  
> **Scope**: Full-repository static reference audit of all `app/research_web/ui/*.mjs` (139 top-level + 15 nested = 154 total), legacy `core.*` import guard across `app/research_web/` (`916` Python files), CSS class selector usage (`2,381` classes across `app/research_web/ui/**/*.css`), and `RWB_*` environment variable symbols.

---

## 1. Executive Summary

| Audit Surface | Scanned | Active / Live | Runtime-Orphaned (Test/CI-Pinned) | Provably 0-Ref & Deleted (Wave 6) |
| --- | ---: | ---: | ---: | ---: |
| Top-level `app/research_web/ui/*.mjs` | 139 | 128 (`127` shell + `1` Office add-in) | 11 (`2,335` LOC, `2` `.innerHTML`) | **0** (`0` LOC) |
| Nested `app/research_web/ui/**/*.mjs` | 15 | 10 (`5` server + `5` embed) | 5 (`437` LOC, legacy framework fixtures/views) | **0** (`0` LOC) |
| Legacy `core.*` / retired-pkg imports in `app/research_web/` | 916 `.py` | `12` L0 shared kernel modules | `0` forbidden legacy `core.*` imports | **Enforced (`0` violations)** |
| `app/research_web/ui/**/*.css` selectors | 2,381 classes | 2,149 referenced in `app/research_web/` | 232 unreferenced CSS class selectors | Audit-only (`--json`) |
| Unique `RWB_*` tokens (full repo) | 318 | 58 direct Python runtime readers | 10–13 docs ghosts + 1 CI-only + 68 test-only | Automated via guard CLI |

**Key finding on zero-reference deletion safety (Wave 6 re-verification on `2661a90c539b15ac33b976f1749b2e59deee10c0`)**: Re-running the exhaustive repository-wide reference scan (`app/`, `services/`, `scripts/`, `tests/`, `docs/architecture/`, `.github/`, HTML, and dynamic imports) confirms **0** `app/research_web/ui/**/*.mjs` files currently have zero references. Every single bridge/board module (`asset-page-bridge.mjs`, `skills-reports-bridge.mjs`, `intel-bridge.mjs`, `watchlist-boards.mjs`, `ops-bridge.mjs`, `simulation-bridge.mjs`, `shell-bridge.mjs`) is still actively imported by `app.mjs` or `shell-bridge.mjs` at runtime and covered by JS unit tests, and all 16 runtime-orphaned modules (`2,772` LOC total) remain pinned by `.github/workflows/research-web-bootstrap.yml`, `docs/architecture/research-web/architecture-map.json`, `scripts/check_ui_route_integrity.mjs`, or JS/E2E tests. Under the strict proven-0-ref safety contract, **0 files were deleted** (`0` LOC removed) to prevent silent runtime or CI regressions; all blockers are recorded below and monitored automatically by `scripts/check_legacy_sunset_guard.py`.

---

## 2. `app/research_web/ui/*.mjs` Live vs. Runtime-Orphaned Inventory

### 2.0 Priority Legacy Bridge & Board Blocker Proof (Wave 6 Audit)

The following high-LOC legacy bridge/board modules were specifically audited for Wave 6 retirement readiness. All 7 remain **live at runtime** and therefore **kept untouched**:

| File (`app/research_web/ui/`) | LOC | `.innerHTML` | Total Repo Refs | Live Runtime Callers | Remaining Test / Contract Blockers |
| --- | ---: | ---: | ---: | --- | --- |
| `asset-page-bridge.mjs` | 1,793 | 6 | 18 | `app/research_web/ui/app.mjs` | 8 JS unit tests (`research_web_asset_{f9_react,valuation,tabs,datahub,chart_react,overseas_charts,rail_search_react}`, `settings_overlay`) + `docs/research-web-ui.md` |
| `skills-reports-bridge.mjs` | 1,688 | 0 | 14 | `app/research_web/ui/shell-bridge.mjs` | `progress-data.json`, `research_web_phase3_skills_reports.test.mjs`, `research_web_ui_polish_pinned_headers.test.mjs` |
| `intel-bridge.mjs` | 2,163 | 0 | 12 | `app/research_web/ui/shell-bridge.mjs` | `architecture-map.json`, `research_web_phase3_intel.test.mjs`, `research_web_industry_chain.test.mjs` |
| `watchlist-boards.mjs` | 2,042 | 17 | 5 | `app/research_web/ui/app.mjs` | `research_web_watchlist_boards.test.mjs` |
| `ops-bridge.mjs` | 1,113 | 0 | 12 | `app/research_web/ui/shell-bridge.mjs` | `research_web_mcp_login.test.mjs`, `research_web_phase3_ops.test.mjs`, `research_web_ops_shell_polish.test.mjs` |
| `simulation-bridge.mjs` | 957 | 0 | 10 | `app/research_web/ui/shell-bridge.mjs` | `research_web_phase3_simulation.test.mjs`, `research_web_sim_reports_polish.test.mjs` |
| `shell-bridge.mjs` | 3,346 | 0 | 46 | `app/research_web/ui/app.mjs`, `fingpt-host-bridge.mjs` | Central React shell adapter referenced by 10+ JS contract suites |

### 2.1 Live Runtime Modules (128 top-level + 10 nested = 138 files)

- **Main Research Web Shell (`127` top-level `.mjs`)**: Directly or transitively imported from `app/research_web/ui/index.html` -> `app/research_web/ui/app.mjs` (plus `multiuser/gateway_parts/static_shell.py` and `service_manager_parts/state_probing.py`).
  - Lowest-fan-in active leaf modules (retained because imported at runtime): `connection-workspace.mjs` (`app.mjs`), `research-warehouse.mjs` (`app.mjs`), `hot-brief-plans.mjs` / `hot-follows.mjs` / `hot-research-actions.mjs` (`hot-workspace.mjs`).
- **Office Add-in Entrypoint (`1` top-level `.mjs`)**: `app/research_web/ui/office-addin-boot.mjs`, loaded directly by `app/research_web/ui/office-addin.html` and documented in [research-web-ui.md](research-web-ui.md).
- **Nested Live Modules (`10` `.mjs`)**:
  - Multi-user account/session UI (`5`): `ui/server/account-api.mjs`, `ui/server/account-menu.mjs`, `ui/server/account-workspace.mjs`, `ui/server/accounts.mjs`, `ui/server/session.mjs`.
  - Direct framework embed bridge (`5`): `ui/frameworks/common.mjs`, `ui/frameworks/embed-bridge.mjs`, `ui/frameworks/embed-core.mjs`, `ui/frameworks/embed-dashboard.mjs`, `ui/frameworks/embedded.mjs`.

### 2.2 Runtime-Orphaned Top-Level `.mjs` Sunset Candidates (`11` files, `2,335` LOC)

None of the following 11 files are imported by `index.html`, `app.mjs`, `office-addin.html`, or `app/research_web/ui_frontend/`. They are **kept** in Wave 5 solely because the listed non-runtime contracts still reference them:

| File (`app/research_web/ui/`) | LOC | `.innerHTML` | Internal UI Callers | Blocking Contracts / References |
| --- | ---: | ---: | --- | --- |
| `asset-controller.mjs` | 330 | 0 | — | `.github/workflows/research-web-bootstrap.yml`, `architecture-map.json`, 4 E2E fixtures, 4 JS unit tests |
| `asset-intraday.mjs` | 104 | 2 | — | `.github/workflows/research-web-bootstrap.yml`, `architecture-map.json`, `tests/e2e/wind_workspace_fixture.mjs` |
| `asset-intraday-option.mjs` | 39 | 0 | `asset-intraday.mjs` | `.github/workflows/research-web-bootstrap.yml`, `architecture-map.json`, `tests/javascript/research_web_asset_intraday.test.mjs`, `wind_workspace_fixture.mjs` |
| `asset-minute-k.mjs` | 136 | 0 | — | `.github/workflows/research-web-bootstrap.yml`, `architecture-map.json`, `tests/javascript/research_web_asset_minute_k.test.mjs`, `wind_workspace_fixture.mjs` |
| `market-calendar.mjs` | 5 | 0 | — | Retired redirect stub (`RETIRED_MARKET_CALENDAR_REDIRECT`); pinned by `scripts/check_ui_route_integrity.mjs`, `research-web-bootstrap.yml`, `research_web_market_calendar.test.mjs` |
| `market-daily-bootstrap.mjs` | 131 | 0 | `market-dashboard.mjs` | `research-web-bootstrap.yml`, `tests/javascript/research_web_market_daily_bootstrap.test.mjs` |
| `market-dashboard.mjs` | 377 | 0 | — | `scripts/check_ui_route_integrity.mjs` (reads file directly!), `research-web-bootstrap.yml`, `research_web_market_calendar.test.mjs`, `research_web_market_dashboard.test.mjs` |
| `market-dashboard-model.mjs` | 148 | 0 | `market-dashboard.mjs`, `market-dashboard-view.mjs` | `research-web-bootstrap.yml`, `tests/javascript/research_web_market_dashboard.test.mjs` |
| `market-dashboard-view.mjs` | 276 | 0 | `market-dashboard.mjs` | `research-web-bootstrap.yml`, `tests/javascript/research_web_market_dashboard.test.mjs` |
| `market-terminal.mjs` | 298 | 0 | `market.mjs` | `research-web-bootstrap.yml`, `tests/javascript/research_web_market_terminal.test.mjs` |
| `market.mjs` | 491 | 0 | `market-dashboard.mjs` | `research-web-bootstrap.yml`, `architecture-map.json`, `research_web_market.test.mjs`, `research_web_market_phase1_ui.test.mjs` |

### 2.3 Nested Legacy Framework `.mjs` Sunset Candidates (`5` files)

Not reachable from any production HTML/Python entrypoint, retained only for legacy E2E fixtures (`tests/e2e/research_web_goldar_v0.mjs`):

- `app/research_web/ui/frameworks/charts/lieflat.mjs`
- `app/research_web/ui/frameworks/dollar.mjs`
- `app/research_web/ui/frameworks/goldar.mjs`
- `app/research_web/ui/frameworks/fixtures/dollar-v1.mjs`
- `app/research_web/ui/frameworks/fixtures/gold-v0.mjs`

---

## 3. Unused / Ghost `RWB_*` Environment Variable Audit

Full-repository scan found **318** unique `RWB_*` tokens across code, scripts, Docker/CI files, tests, and docs.

### 3.1 Ghost `RWB_*` Variables Referenced in Docs / `.ai/reports` with Zero Runtime Readers (`13`)

| Env Var | Current References | Disposition |
| --- | --- | --- |
| `RWB_ALPHADESK_QA` | [research-web-ai-qa.md](research-web-ai-qa.md), `tests/research_web/test_claw_projects.py`, `test_model_profiles.py` | **Retire from docs & tests**: legacy AlphaDesk QA toggle has no runtime reader. |
| `RWB_FINGPT_LEGACY_ENGINES_ENABLED` | [05-security-validation.md](architecture/research-web/05-security-validation.md), dated `docs/plans/2026-12-25-fingpt-v*.md`, `.ai/reports/2026-12-25-fingpt-v3-m1.md` | **Retire from active security doc**: superseded by `RWB_EXTERNAL_HARNESS_ENABLED` / `RWB_EXTERNAL_HARNESS_DISABLED`. |
| `RWB_DOSSIER_TEST_PYTHON` | [research-web-dossiers-ui.md](research-web-dossiers-ui.md), `tests/e2e/research_web_dossiers_real_backend.mjs` | **Label as E2E-only**: not read by runtime; keep scoped to E2E harness. |
| `RWB_MARKET_STORE_LIVE_PG` | [research-web-market-store.md](research-web-market-store.md), `tests/research_web/test_market_*_live_postgres.py` | **Label as live-PG test flag**: not read by runtime; keep scoped to opt-in pytest suite. |
| `RWB_OPERATOR_PYTHON` | [research-web-trial-successor-handoff.md](research-web-trial-successor-handoff.md) | **Archive/clarify**: shell placeholder variable in one-time handoff runbook, not read by Python. |
| `RWB_PREDECESSOR_DEV` | [research-web-trial-successor-handoff.md](research-web-trial-successor-handoff.md) | **Archive/clarify**: one-time handoff runbook shell variable. |
| `RWB_PREDECESSOR_INO` | [research-web-trial-successor-handoff.md](research-web-trial-successor-handoff.md) | **Archive/clarify**: one-time handoff runbook shell variable. |
| `RWB_PREDECESSOR_SHA256` | [research-web-trial-successor-handoff.md](research-web-trial-successor-handoff.md) | **Archive/clarify**: one-time handoff runbook shell variable. |
| `RWB_QUALIFIED_SOURCE` | [research-web-trial-successor-handoff.md](research-web-trial-successor-handoff.md) | **Archive/clarify**: one-time handoff runbook shell variable. |
| `RWB_RESIDENT_HOME` | [research-web-trial-successor-handoff.md](research-web-trial-successor-handoff.md) | **Fix drift**: runtime reads `RESEARCH_HOME` / `RESEARCH_RESIDENT_HOME`, never `RWB_RESIDENT_HOME`. |
| `RWB_C1_RUNTIME_TEST` | `.ai/reports/2026-10-05-settings-capability-loop.md` (historical) | Historical report only; no action required. |
| `RWB_HOT_TEST_PYTHON` | `.ai/reports/2026-10-07-hot-events-PROGRESS.md` (historical) | Historical report only; no action required. |
| `RWB_SMOKE_URL` | `.ai/reports/2026-10-05-settings-capability-loop.md` (historical) | Historical report only; no action required. |

### 3.2 CI-Only & Test-Harness-Only `RWB_*` Tokens (`69`)

- **CI-only (`1`)**: `RWB_PACK_CONSTRAINTS` (`.github/workflows/research-web-windows-verify.yml`).
- **Test-only (`68`)**: E2E fixture overrides (`RWB_ALPHAFOUNDRY_*`, `RWB_ASSET_*`, `RWB_AUTH_*`, `RWB_AUTOMATION_*`, `RWB_BUSINESS_NAV*`, `RWB_CONNECTION_WORKBENCH_*`, `RWB_DAILY_OUTPUT`, `RWB_DISCOVERY_BROWSER_LIVE`, `RWB_DOSSIER_HTTP_READY`, `RWB_DSH_TEST_SOURCE`, etc.) and pytest/unit toggles (`RWB_DISABLE_TEST_CATALOG_CLONE`, `RWB_DOCKER_RESOURCE_LIVE`, `RWB_C1_KEYCHAIN_TEST`, `RWB_BACKUP_TEST_PYTHON*`). None should be promoted as user-facing configuration.

### 3.3 Active Runtime Python `RWB_*` Variables Missing `docs/` Coverage (`28` of `58` readers)

The following variables are actively read via `os.environ` / `os.getenv` in runtime or operational scripts, but currently have **0** mentions in `docs/`:

- **Multi-user & Harness Runtime**: `RWB_DEFAULT_USER_QUOTA_MB`, `RWB_IDLE_TIMEOUT_SECONDS`, `RWB_LRU_EVICT`, `RWB_EXTERNAL_HARNESS_ENABLED`, `RWB_EXTERNAL_HARNESS_DISABLED`, `RWB_HARNESS_RATE_LIMIT_PER_MIN`, `RWB_MCP_HARNESS_TOKEN`, `RWB_TENANT_GENERATION`, `RWB_TENANT_MANAGER_INSTANCE`, `RWB_TELEMETRY_LOOP_PROBE_SECONDS`.
- **Feature / Data Routing**: `RWB_DISABLE_REMOTE_AIHOT`, `RWB_RESEARCH_WIKI_ROOT`, `RWB_DEV_PREVIEW_HOME`.
- **Data Bridge & Bot Ops**: `RWB_BRIDGE_CACHE_DIR`, `RWB_BRIDGE_CACHE_MAX_MB`, `RWB_BRIDGE_CLIENT_ID`, `RWB_BRIDGE_CONNECTIONS_DIR`, `RWB_BRIDGE_DEVICE_NAME`, `RWB_BRIDGE_DEVICE_ROLE`, `RWB_BRIDGE_REPORTS_DIR`, `RWB_RESPECT_PROXY_FOR_LAN`, `RWB_FEISHU_CONFIG_PATH`.
- **Docker / Entrypoint / CI Control**: `RWB_BOOTSTRAP_PYTHON_ISSUE`, `RWB_CONTROL_IMAGE_ID`, `RWB_MANAGER_ROOT`, `RWB_WORKTREE`, `RWB_SCOPE_LOCAL`, `RWB_HARNESS_URL`.

*(Note: `RWB_RESIDENT_CLONE_TIMEOUT` and `RWB_RESIDENT_LOOSE_OBJECT_WARN` in `research_workbench_entrypoint/resident/deploy.py` and `RWB_SQLITE_CACHE_KB` / `RWB_SQLITE_MMAP_BYTES` in `core/lake_common.py` are also read via module-constant indirection and should be included in the same ops reference table.)*

---

## 4. Phased Sunset Plan

### Phase 1 — Unpin & Retire the 11 Runtime-Orphaned Top-Level `.mjs` Modules (~2,335 LOC)

1. Remove the 11 orphaned filenames (`asset-controller.mjs`, `asset-intraday*.mjs`, `asset-minute-k.mjs`, `market-calendar.mjs`, `market-daily-bootstrap.mjs`, `market-dashboard*.mjs`, `market-terminal.mjs`, `market.mjs`) from the static asset curl list in `.github/workflows/research-web-bootstrap.yml` (lines 293 & 302).
2. Remove the `market-dashboard.mjs` read and `market-calendar.mjs` stub check from `scripts/check_ui_route_integrity.mjs` (keep the `core.mjs` route redirect assertions), and lower `LEGACY_HOST_RATCHET.mjsInnerHtmlTotalMax` by `2` once `asset-intraday.mjs` is deleted.
3. Migrate or retire the legacy JS unit tests & E2E fixtures importing those 11 files (`tests/javascript/research_web_market*.test.mjs`, `research_web_asset_{intraday,minute_k,loading,workspace}.test.mjs`, `tests/e2e/wind_workspace_fixture.mjs`, `alphafoundry_fixture.mjs`) onto React `ui_frontend/` equivalents.
4. Update `docs/architecture/research-web/architecture-map.json` and regenerate the architecture atlas (`node scripts/build_research_web_api_atlas.mjs`), then delete all 11 files in a single atomic PR.

### Phase 2 — Retire 5 Nested Legacy Framework `.mjs` Files & Clean Ghost Env Docs

1. Retire `tests/e2e/research_web_goldar_v0.mjs` (superseded by direct embed views `embed-core.mjs` / `embed-dashboard.mjs`) and delete the 5 nested `ui/frameworks/{charts/lieflat,dollar,goldar,fixtures/*}.mjs` files.
2. Scrub `RWB_ALPHADESK_QA` from [research-web-ai-qa.md](research-web-ai-qa.md) and its 2 pytest fixtures; replace `RWB_FINGPT_LEGACY_ENGINES_ENABLED` in [05-security-validation.md](architecture/research-web/05-security-validation.md) with `RWB_EXTERNAL_HARNESS_ENABLED` / `RWB_EXTERNAL_HARNESS_DISABLED`; fix `RWB_RESIDENT_HOME` -> `RESEARCH_HOME` in [research-web-trial-successor-handoff.md](research-web-trial-successor-handoff.md).
3. Publish a single authoritative operational environment variable table covering the 28 undocumented active runtime `RWB_*` variables (plus `RWB_RESIDENT_*` and `RWB_SQLITE_*`).

### Phase 3 — Shell Consolidation (`app.mjs` -> `ui_frontend/` React Bundle)

1. Continue migrating remaining domain workspaces out of `app/research_web/ui/*.mjs` into `app/research_web/ui_frontend/src/` while ratcheting `LEGACY_HOST_RATCHET.mjsInnerHtmlTotalMax` downward on every PR.
2. Once `app/research_web/ui/index.html` boots `shell-dist/shell.js` directly without `app.mjs` legacy bridges, retire the remaining legacy `.mjs` modules in module-sized waves.

---

## 5. Wave 6 Automated Sunset, Hygiene & Compatibility Guardrails

1. **RFC 8594 / RFC 9745 API Deprecation & Sunset Registry (`app/research_web/deprecation_sunset.py`)**:
   - Provides `DeprecationSunsetRegistry`, `DeprecatedEndpointSpec`, `DeprecationSunsetMiddleware` (pure ASGI 3.0), and `build_default_registry()`.
   - Emits `Deprecation` (`@<unix-epoch>` or `true`), `Sunset` (RFC 9110 IMF-fixdate GMT), and `Link: <successor>; rel="successor-version"` without clobbering existing `Link` headers.
   - Records thread-safe per-endpoint hit counters and computes a 14-day zero-traffic retirement readiness summary (`ready_for_removal` | `quiet_awaiting_sunset` | `active_traffic` | `observing_zero_traffic`).
2. **Static Sunset & Dead-Config Guard (`scripts/check_legacy_sunset_guard.py`, zero-pydantic)**:
   - Hard-enforces **0** legacy `core.*` submodule imports (`core.adapters`, `core.connectors`, `core.crawlers`, `core.ingestion`, `core.model_gateway`, `core.services`, `core.source_registry`, `core.utils`, or any unallowlisted `core.*`) and **0** retired top-level legacy package imports inside `app/research_web/` (`916` files scanned, `0` violations verified on `2661a90c539b15ac33b976f1749b2e59deee10c0`).
   - Reports ghost `RWB_*` env flags, undocumented runtime `RWB_*` flags, unreferenced CSS class selectors (`232` / `2,381`), provably 0-ref `.mjs` files (`0`), and runtime-orphaned `.mjs` files (`16`) in `--json` mode.
3. **Offline Dependency Drift & Hygiene Audit (`scripts/check_dep_security_and_drift.py`, zero-pydantic)**:
   - Verifies `requirements/web.in` (`33` direct specs) vs `requirements/web.lock` (`104` hash-pinned entries) consistency, strict `==` + `--hash=sha256:` pinning, `# via -r requirements/web.in` provenance, offline security floors, and `package.json` / `package-lock.json` integrity (`3` workspace/app manifests, `0` issues) with zero network access.
4. **Enhanced Playwright Perf & Cross-Device Smoke (`scripts/ui_perf_and_compat_smoke.mjs`)**:
   - Auto-discovers local Playwright (`playwright` / `playwright-core`) and Chromium/Chrome binaries across Node resolution, repo `node_modules`, DSH benchmarks, npx cache, Playwright browser caches, and OS app paths.
   - Adds `--dry-run` mode, 10-switch SPA JS Heap growth check (`<15%` growth budget), mobile `390x844` horizontal overflow check, and `@media print` clean-page audit.
