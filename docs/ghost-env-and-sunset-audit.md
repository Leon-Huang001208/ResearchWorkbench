# Ghost Environment Variables & Legacy UI `.mjs` Sunset Audit

> **Status**: Machine-verified baseline audit (Wave 5 Track F, base commit `1389164db70cf0b9e5a5a018bfe1d2c7972fc731`).  
> **Scope**: Full-repository static reference audit of all `app/research_web/ui/*.mjs` (139 top-level + 15 nested = 154 total) and all `RWB_*` environment variable symbols (318 unique tokens).

---

## 1. Executive Summary

| Audit Surface | Scanned | Active / Live | Runtime-Orphaned (Test/CI-Pinned) | Provably 0-Ref & Deleted (Wave 5) |
| --- | ---: | ---: | ---: | ---: |
| Top-level `app/research_web/ui/*.mjs` | 139 | 128 (`127` shell + `1` Office add-in) | 11 (`2,335` LOC, `2` `.innerHTML`) | **0** |
| Nested `app/research_web/ui/**/*.mjs` | 15 | 10 (`5` server + `5` embed) | 5 (legacy framework fixtures/views) | **0** |
| Unique `RWB_*` tokens (full repo) | 318 | 58 direct Python runtime readers | 13 docs/`.ai` ghosts + 1 CI-only + 68 test-only | N/A (doc & sunset backlog) |

**Key finding on zero-reference deletion safety**: Under the strict deletion proof rule (0 references across `app/`, `tests/`, `scripts/`, `docs/`, `ui_frontend/`, `pyproject.toml`, `setup_web.py`, and `.github/`), **0** `app/research_web/ui/*.mjs` files can be deleted without first updating CI/test/architecture manifests. Every runtime-orphaned file is still pinned by at least `.github/workflows/research-web-bootstrap.yml` (static asset curl probe), `docs/architecture/research-web/architecture-map.json`, `scripts/check_ui_route_integrity.mjs`, or JS/E2E tests. Keeping all 139 files avoids silent CI regressions and establishes the exact unblocking sequence below.

---

## 2. `app/research_web/ui/*.mjs` Live vs. Runtime-Orphaned Inventory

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
