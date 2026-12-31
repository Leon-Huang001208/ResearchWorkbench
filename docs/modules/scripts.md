# Module: scripts

[本地研究评测](../research-evaluation.md)由 `scripts/research_evaluation.py` 比较同一批样本的两版观测。`scripts/test_artifact_retention.py` 在临时根超限时停止累计，单独记录缺失的 JUnit，不能将缺失结果认定为通过。

> **2026-12-13 Track A M1 CI 登记**：`scripts/select_ci_pytest_shard.py`（314 → 315）与 `scripts/ci_scope.py`（`app/research_web/local_store/`、`app/research_web/asset_routes.py`、`app/research_web/mcp_facade/`）登记 `tests/research_web/test_v2_lake_dq_and_readthrough.py`。
>
> **2026-12-19 国际大宗商品/衍生品/可转债 CI 登记**：`scripts/select_ci_pytest_shard.py`（323 → 324）、`scripts/ci_pytest_weights.json` 与 `scripts/ci_scope.py`（`app/research_web/asset_routes.py` 及 `app/research_web/datahub/` 相关模块）登记 `tests/research_web/test_commodity_and_derivatives.py`。
>
> **2026-12-25 双源日频 Host CI 登记**：`scripts/select_ci_pytest_shard.py`（`FULL_CI_SELECTORS` 343 → 344）与 `scripts/ci_scope.py`（`app/research_web/automation/`）登记 `tests/research_web/test_datahub_daily_host.py`，同步更新 `tests/unit/test_select_ci_pytest_shard.py` 与 `tests/javascript/actions_quota_governance.test.mjs`。

Published PRs whose refreshed candidate is still prepared may adopt a second
real master advance through the existing prepare operation. The recorded
published PR head, prior candidate ancestry, clean owned worktrees and receipt
identity are rechecked before publication of the new prepared record; repair
counts and previous snapshots are retained.

The optional `backup_fd_clone.mjs` / `backup_fd_clone.py` primitive only copies
from an already-open source FD into a private directory FD on supported Darwin
systems. The fixed standard-library helper accepts no arbitrary command; Node
rechecks full bytes, identities and privacy before reporting success. It neither
falls back nor removes data. The backup caller retains path/race guards, capacity
admission, fsck and actual restore. The snapshot caller now uses the optional
primitive; unsupported/error/unknown and platform limits are explicit
in the [task report](../../.ai/reports/test_report_backup_cow_admission_20261030.md).

Snapshot events are written to the current owned backup point's private logs,
so logging cannot itself alter the captured source worktree. The closed journal
is authenticated as per-point snapshotJournal metadata, outside the deduplicated
payload pool. Its original point is checked before/after actual restoration;
V2 seals include that metadata. Final project-level backup logging is unchanged;
no CLI-selected journal destination or new logging service is added.

The existing delivery status operation accepts explicit --defer-cleanup to
postpone its automatic cleanup after CI passes. Review, CI and merge checks
remain; this is not read-only and does not mark resources cleaned. Default
status/explicit cleanup behavior and their safety checks are retained.

The snapshot integration adds single ordinary-file stream admission in
`backup_capacity.mjs`; it reads the actual destination filesystem's available
capacity and rejects unknown/invalid/insufficient measurements. It does not bound
all Git phases. Optional clone reuse may inherit only the same process and
operation's already-required successful resourcePhase toolchain selection;
generic resolver rules and standalone behavior are not relaxed. No runtime
registry, new CLI interpreter setting or whole-backup certification is introduced.

The trusted pre-spawn rejection hook runs after complete source hashing, directly
before the fixed helper invocation. Its only effect is refusing an invocation;
possibly executed outcomes still require the caller's post-check and cannot be
stream retried. Direct tests use an explicit test-only Python path supplied by
the existing CI environment. No other host runtime path or product setting is
inferred from this test input.

## Responsibility

`scripts` provides operational scripts, database bootstrap, backup/restore, smoke tests, and development governance checks.

---

## Design Rules

- Scripts should be self-documenting
- Provide --help for all scripts
- Make destructive operations explicit
- Add dry-run mode when feasible
- Add or update tests when script behavior changes
- Node-executed `.js` scripts use ESM imports so they remain runnable under the root package's `"type": "module"` scope
- `scripts/dev_preview.py` (`:18088`) mirrors gateway `/api/server/*` multiuser governance, security alerts, local data bridge remote diagnose/clear-cache, team watchlists/reports, and `must_change_password` flows against isolated dev state under `~/.research-workbench-dev`.

---

## Files

### `scripts/ci_scope.py`

Resolves the tiered `Research Web Checks` execution mode from actual Git base/head diffs (`pull_request` only; `push`/`workflow_dispatch` or unreadable diffs fail closed to `full`):
- `docs_only`: documentation/report/generated-index changes only (`docs/`, `.ai/reports/`, `README.md`, `CHANGELOG.md`, including retired `docs/desktop_packaging.md`).
- `js_only`: frontend JS/editorial JS/non-governance JS test changes only (`primary` lane running Node contracts + `services/ai_news` tests without Python pytest; `app/research_web/ui/**/*.css` routes to `scoped` with `tests/research_web/test_static_delivery.py`).
- `scoped`: single `primary` lane running diff-selected Research Web modules (up to `MAX_SCOPED_MODULES = 45`) and unit modules via `scripts/run_ci_pytest_partitions.py`, plus JS/editorial when touched.
- `full`: shared infrastructure/workflows/install/core runtime/capabilities/multiuser changes or unknown/oversized diffs (`4` weighted LPT lanes across `FULL_CI_SELECTORS` + `FULL_UNIT_TESTS`).

*(Phase 4 on 2026-12-03 retired `DESKTOP_ONLY_PREFIXES`, `DESKTOP_ONLY_FILES`, `is_desktop_only()`, the `mode="skip"` branch, and the deleted `tests/javascript/legacy_fingpt_cutover.test.mjs` entry in `CHECKS_EXPLICIT_JS_TESTS` alongside `src-tauri/`, `desktop/`, `scripts/desktop/`, and `.github/workflows/desktop-{verify,release}.yml`.)*

Also exposes `--write-github-output`, `--write-selectors`, and `--write-unit-selectors`. Legacy `*_only` helper scripts (`research_web_full_ci_selectors.sh`, `mcp_datahub_ci.py`, `run_mcp_datahub_ci.sh`, `fingpt_workspace_ci.py`, `run_fingpt_workspace_ci.sh`, `run_fingpt_source_ci.sh`, `model_profile_ci.py`, `run_model_profile_ci.sh`, `skill_catalog_ci.py`, `run_skill_catalog_ci.sh`, `run_gateway_documentation_ci.sh`, `run_api_documentation_ci.sh`) have been retired; `scripts/documentation_ci_scope.py` remains for `test_documentation_center.py`.

### `scripts/select_ci_pytest_shard.py` & `scripts/ci_pytest_weights.json`

Maintains `FULL_CI_SELECTORS` (278 Linux-safe `tests/research_web/test_*.py` modules including `tests/research_web/test_resident_deploy.py`, excluding macOS-only native SDK, live Docker, and pre-existing baseline exclusions documented in `EXCLUDED_CI_MODULES`) and performs deterministic weighted Longest Processing Time (LPT) bin-packing across `primary`, `secondary`, `tertiary`, and `quaternary`. Splits heavy modules (`tests/research_web/test_api.py` and `tests/research_web/test_event_studies_scoring.py`) at AST class/function node boundaries so no single module dominates a runner lane.

### `scripts/setup_web.py` (`SetupWebInstaller` 离线/缓存补充)

`SetupWebInstaller.__init__` 除显式 `Path.home()` 与缓存目录查找外，可回退同目录或兄弟目录下的 `corepack`/`npm` 而不增加子进程调用；`_python_subprocess_environment()` 在存在时向轮子与依赖安装子进程传递 `PIP_CACHE_DIR`，以配合 `rwb resident deploy` 的本地缓存加速预准备。

### `scripts/run_ci_pytest_partitions.py`

Purpose:
- Schedules the preselected Python pytest scope in `Research Web Checks` across independent local worker processes (defaulting dynamically to CPU count, bounded by `MAX_WORKERS = 16`, or overridden via `RWB_PYTEST_WORKERS` / `--workers`).
- Collects the scope's actual node IDs, deterministically partitions them with a disjoint complete union, and has every worker verify that its collection matches the parent manifest before execution.
- Keeps each worker's basetemp, pytest cache, JUnit XML, result record, and stdout/stderr log under an owner-checked private task temp root. The scheduler holds all worker `Popen` objects and validates their PID, UID, root inode, worker index, schema, plan digest, exact execution IDs, and exact JUnit `rwb_nodeid` mapping before reporting PASS. Collection errors, missing/changed nodes, test failures, worker errors, malformed results, and interruption fail closed; skips remain in JUnit.
- Limits failure `errorClass` to the same fixed built-in/`PartitionError`/`UnknownError` enumeration used by the artifact stager. Unknown identifier-shaped pytest messages become `null`; unknown exception objects become `UnknownError`, so a private failure body or custom class name cannot become public taxonomy.
- On cancellation or startup failure, signals only the worker process groups created by this invocation, waits for each worker, and closes remaining inherited log writers before evidence staging. The existing 10-second wait, 5-second forced-stop wait and failed interruption outcomes remain; unrelated sessions and the stager's identity checks are unchanged.
- Does not infer that remote CI timeouts will pass without remote evidence; remote CI runs with a 25-minute `contracts` job cap.

`tests/unit/test_ci_pytest_partitions.py`, `tests/unit/test_ci_scope.py`, and `tests/unit/test_select_ci_pytest_shard.py` exercise scope routing, LPT sharding, partition integrity, independent worker evidence, visible skip/failure, collection failure, and interruption behavior.

### `scripts/stage_ci_pytest_evidence.py`

Purpose:
- Reads only the fixed Research Web Checks task roots and evidence filenames through owner-checked directory descriptors and `O_NOFOLLOW` file opens (dynamically covering `worker-1..N` artifacts via `source_allowlist_for_workers`).
- Rejects symlink, hardlink, non-regular, replaced, cross-device, or wrong-owner inputs. It verifies source inode/size/timestamps before staging and checks the parent directory identities again before returning.
- Produces a fresh `artifacts/research-web-checks/` directory with sanitized JUnit nodeID properties and per-test durations, manifests, PID/status summaries, and redacted summary logs. JUnit `time` is limited to pytest's millisecond-precision decimal seconds between 0 and 2,700. Group cases by the module in `rwb_nodeid` and sum their durations across all workers to compare module load. For failed workers, it may include only the runner's fixed-schema `phase`, fixed-enumeration exception class (or `null`), and stable error code. The stager rejects arbitrary exception class names and excludes raw result errors, JUnit output bodies, environment, and worker stdout.
- Fails if staging paths already exist, if the output tree is replaced, or if sanitized evidence exceeds the configured cap. Four-runner workflows get 25 MiB per lane, and focused workflows get 100 MiB for the primary lane.

`tests/unit/test_ci_pytest_evidence_staging.py` exercises ordinary staging, external symlinks, hardlinks, root symlinks, parent-directory replacement, raw schema-v3 taxonomy rejection, and a real worker failure whose private custom exception name must not reach the artifact.

### `scripts/setup_web.py`

Optional Hot installation consumes only `services/hot/package-lock.json` using the
selected product Node/npm and `npm ci --omit=dev --ignore-scripts --no-audit --no-fund`.
Missing locks or a failed install retain explicit failure; this step neither starts
PostgreSQL nor creates model authorization. It runs inside the existing installation
scope before publishing the manifest. Hot's one-shot report module uses the same
installed Web Python dependencies; schema upgrades remain an explicit stopped Hot setup.

`scripts/build_research_web_api_atlas.mjs` includes the signed-reader periodic report
download in the current API inventory. Regeneration binds the source/map inputs;
generated HTML is navigation evidence, not acceptance of a live report or platform.

Internal `_NativePortOptions` describes only the existing explicit port keywords. Type casts reuse
validated facts; they do not create defaults, broaden accepted input, or change installer errors.

Native public auto-start reexecutes the same script/arguments in the exact marked checkout venv before
creating the product root. The actual manager creates the root under its real lifecycle lease, completes
DSH/build-lock/manifest, and starts through the verified same-lease entry. Outer-home UID/0700 preparation
reuses the existing boundary; Native no-start/check-only do not gain Native creation authority. Old roots/replacements
and observer/lease changes remain refused; no global package or public flag is added.

Docker no-start selection may retain only a missing-product-root observation under the controller's own
outer real lifecycle lease with a pinned private parent, absent Native records/endpoints and no containers.
It publishes the original image/mode metadata without product-root, controls, PID or endpoint creation;
the observation ends with the call and cannot authorize a later start. Standard first start independently
rechecks absence, performs real private mkdir and pins its root inode/descriptor in that same transaction.
Allocation authority expires before up; existing roots/containers never gain the fresh exception. Exact
attempt recovery under the original lease/root/parent/listener/CAS facts retains the initial error with
stable recovery diagnostics, never deletes user data or serializes a witness.

Docker selection publication retains the manifest writer's held-FD identity. A later failure restores
the previous receipt only while both the published bytes and inode still match; same-content inode
replacement fails closed with `docker_install_summary_recovery_unverified` and is not overwritten.

Purpose:

- Implements the shared macOS/Windows Web bootstrap used by `setup-web.sh` and `setup-web.cmd`; `--runtime` defaults
  to Native, while Docker uses the same pinned Web/DSH contract and a separate accepted-image manifest.
- On Native, creates only an installer-owned checkout `.venv`, consumes `requirements/web.lock` with hashes, installs the
  root package without dependencies, and verifies the vendored `cjpy==0.5.2` wheel and transport dependencies.
- Before installing the Python package in `SetupWebInstaller.install()`, builds both `build_qa_assets()`
  (`app/research_web/qa_frontend/` -> `app/research_web/ui/qa-dist/`) and `build_shell_assets()`
  (`app/research_web/ui_frontend/` -> `app/research_web/ui/shell-dist/`). `build_shell_assets()` rejects symlinks/aliases
  on the target path, copies validated `shell_source_files()` into a same-filesystem `.shell-build-*` staging directory,
  runs pinned Node + `npm ci --ignore-scripts --no-audit --no-fund` followed by
  `npm --ignore-scripts run build -- --outDir`, verifies the exact `SHELL_BUNDLE_FILES` (`shell.js`, `shell.css`,
  `THIRD_PARTY_LICENSES.md`) and `source_sha256` manifest `build.json` (`shell_build_manifest()`), and atomically swaps
  the staged output into `app/research_web/ui/shell-dist/` with rollback on failure.
- Clones, checks out and builds the pinned DSH commit with its declared pnpm version; a user-private Corepack shim
  keeps nested DSH build commands independent from global pnpm. The first successful build records a path-specific
  closure attestation that Doctor rechecks on later runs. Clone, checkout, and dirty-worktree verification share
  command-level long-path and line-ending settings, so the same pinned source can be materialized and verified on
  Windows without machine-level Git settings. Windows also uses `core.symlinks=false` for all three operations, so
  Git's regular-file representation of repository symlinks is accepted consistently without weakening checks for
  other tracked changes.
- Rejects unsupported Python/Node versions, unknown managed directories, links/reparse points, mismatched hashes,
  dirty or wrong DSH sources, and incomplete builds. `--repair` is limited to directories bearing this installer's
  ownership marker.
- On Docker, builds an independent candidate tag and checks its immutable image ID and lock/Compose/runtime contract
  before publishing the private accepted-image manifest. Default start waits for both DSH and Web health; `--no-start`
  records only an accepted build. A different old container image requires explicit `--repair`, which rechecks stopped
  ownership before a non-force removal; failed candidates preserve the prior accepted image and data.
  Windows Docker fails closed while credential-directory ACL preparation cannot be proved.
- macOS public setup accepts `--web-port`, and Native additionally `--runtime-port`; explicit occupied ports fail.
  `--no-start` does not allocate ports or alter control origins. A starting Docker candidate keeps its origin
  transaction under the shared lifecycle lease until manifest/mode publication; exact cleanup and endpoint CAS
  restoration preserve the previous accepted installation on failure. Trusted portless temporary guests may
  fill missing controls with the existing creators, but do not mount credentials or change existing tokens.
- Passes application secrets to neither pip nor Node/Git build commands. Git may retain the host's proxy settings;
  pip and Corepack/Node keep only HTTP(S) proxy protocols across upper- and lower-case variables. Filtering records
  only a bounded count, never a proxy value, and does not mutate the host environment. macOS discovers libc++ headers through `xcrun`, and Windows
  retains only the standard system paths needed for `node-gyp`/MSBuild to discover and run an already installed
  Visual Studio C++ toolchain.

Update this section when:

- The Web prerequisite range, Python lock, CJPY bundle/checkout byte policy, `build_qa_assets()` / `build_shell_assets()`
  frontend build contracts, DSH identity/build/Corepack shim, ownership marker, safe environment or public setup flags change.
- `rwb web doctor`, clean-install CI, or the user-facing installation contract changes.

### `scripts/dev_preview.py` & `scripts/dev_preview.sh`

Purpose:

- Orchestrates an isolated local Research Web Dev Preview stack (`http://127.0.0.1:18088` Web + `127.0.0.1:13081` DSH by default) running concurrently alongside the production resident service (`8088`/`3081`) without touching `~/.research-workbench/**`, production LaunchAgents, or production `app/research_web/main.py` contracts.
- Uses stdlib-only top-level imports and `os.execve` to re-exec into a healthy Python 3.12 interpreter (`--python`/`RWB_DEV_PYTHON`, `<repo>/.venv/bin/python`, or `scripts/research_web_test_env.py --check --json`), explicitly rejecting interpreters inside `~/.research-workbench/current` or `releases/`.
- Enforces fail-closed path and port isolation: rejects `dev_home` inside `~/.research-workbench`, rejects `8088`/`3081`/`8089` or equal Web/DSH ports, enforces `0700` non-symlink private directories under `~/.research-workbench-dev`, sets `RESEARCH_HOME`, `RESEARCH_DATA_HOME`, `RESEARCH_CREDENTIAL_HOME`, `LOG_DIR`, `RESEARCH_WEB_INTERNAL_URL`, and `RESEARCH_RUN_MODE=web-prod` while clearing `RESEARCH_CONFIG_FILE`, `RESEARCH_WEB_PRIVATE_ORIGIN`, and resident/desktop env vars so `.env` overrides never leak into dev subprocesses. When `--private-origin` or `RWB_DEV_PREVIEW_PRIVATE_ORIGIN` is supplied, `validate_dev_private_origin` validates `https://<device>.tail<id>.ts.net[:port]` (normalizing `:443` away) and `dev_app()` derives the portless `RESEARCH_WEB_PRIVATE_ORIGIN` for `create_app()`.
- Provisions DSH via APFS CoW (`/bin/cp -cR`) from the pinned production cache (or explicit `--dsh-source` / `--provision-dsh`), validates Node 24.x (`runtimes/research_web.json`), runs `launch_runtime`, exchanges `bootstrap_token` for `dsh-auth-...` cookie and atomically rewrites `auth.json` before launching `uvicorn`.
- Provides `DevPreviewMiddleware`, a pure ASGI `(scope, receive, send)` wrapper around `app.research_web.main:create_app()` with two stages: Stage 1 (active when `private_origin` is set) validates `Host` in an IPv6-bracket-aware manner, passes loopback hosts through, verifies loopback peer + TLS (`scheme == "https"` or case-insensitive first `X-Forwarded-Proto` token) + exact authority for the target tailnet host (`400 private_transport_denied` / `403 origin_denied` on wrong-port `Origin`), and rewrites `scheme`/`Host`/`Origin` for `inner_app`; Stage 2 selectively buffers only `GET /` (`[DEV :<port>]` tab title without a page overlay), `GET /api/research/resident` (`dev_preview`, `dev_ports`, `dev_home`, and `dev_private_origin`), `GET /api/research/runtime`, and `POST /api/research/runtime/refresh` (`web_access.origin` enrichment) while passing SSE, WebSockets, static files, and `lifespan` through unbuffered.
- Runs `uvicorn --factory --reload` over `app`, `core`, `data_layer`, `services`, `research_workbench_entrypoint`, and `scripts`, plus a `watchfiles` watcher (`_watch`) syncing `app/research_web/ui_frontend/` to `~/.research-workbench-dev/frontend-cache/ui_frontend/` and atomically swapping `app/research_web/ui/shell-dist/` via `app/research_web/.shell-build-*` (keeping `node_modules/` outside the repo and `qa-dist` unbuilt).
- Manages child process groups (`start_new_session=True`, `<dev_home>/run/dev-preview.json`) with command-marker verification before `PGID` termination on `stop`, `restart`, or startup rollback. Exposes `start`, `stop`, `restart`, `status`, `doctor`, `build-ui`, and `logs` via `./scripts/dev_preview.sh`. See [Research Web 双网页开发实时预览指南](../research-web-dev-preview.md) and `tests/scripts/test_dev_preview.py`.

Update this section when:

- Dev Preview CLI subcommands, default ports, isolation guards, DSH/frontend build mechanics, or `DevPreviewMiddleware` markers change.

## Desktop launch and packaging (Retired 2026-12-03)

`scripts/desktop/` (13 scripts including `backend_launcher.py`, `build_sidecar.py`, `run_preview.js`, `sidecar_launcher.py`, etc.) and `scripts/run_asset_search_e2e.sh` were retired and removed on **2026-12-03** in Phase 4 (`ui-phase4-retirement-20261203`) alongside `src-tauri/` and `desktop/`. See [desktop_packaging 退役说明](../desktop_packaging.md).

---

### `scripts/generate_py_file_index.py`

Purpose:
- Generates Python file index documentation
- Parses source files for classes, functions, imports
- Outputs to docs/generated/py_file_index.md
- `--check` compares the committed index with deterministic generated content without writing files
- Scans the `INCLUDE_DIRS` declared in the script; the list is code-owned and must not be copied into other current documents

Update this section when:
- Parsing logic changes
- Output format changes
- Included directories change

### Documentation governance

- `scripts/check_documentation_governance.mjs` validates that every tracked or untracked Markdown file is classified by `docs/documentation-governance.json`.
- The same check enforces one current authority per topic, current relative links and anchors, retired-command exclusions, and explicit archive banners.
- `scripts/check_doc_sync.py` composes governance, generated-index and Research Web architecture checks, then applies narrow compatibility-module owner mappings.
- Research Web architecture decisions are recorded in the changed task report under `.ai/reports/`, not appended to a permanent review log.

### `scripts/migrate_lsh_theme_data.py`

Purpose:

- Discover the reviewed LSH theme CSV set and route rows only through installed Pack manifests.
- Default to `--dry-run`; `--apply` is explicit and uses the configured database transaction.
- Emit accepted, quarantined, rejected, duplicate and applied counts plus per-file SHA-256 hashes and resumable checkpoints.
- `--resume-from` accepts only a checkpoint whose source hash still matches; a changed file must restart and cannot silently continue at an old row number.
- Preserve all mapped measures from wide rows as separate Observations. Identity collisions with different values are quarantined as `identity_conflict`, never counted as harmless duplicates or overwritten.
- Keep strategy, trading, fund approval, `score_hint` and `driver-summary` inputs frozen/rejected rather than migrating them into facts.

Update this section when:

- LSH discovery, mapping, identity, resume, report or commit semantics change.

### `scripts/check_task_completion.py`

Purpose:
- Verifies source changes have corresponding tests/docs/reports
- Checks git diff and untracked files for changes (via shared `core/utils/git.py`)
- Ensures CHANGELOG is updated

Update this section when:
- Check logic changes
- Required file patterns change
- Failure criteria change

### `scripts/check_doc_sync.py`

Purpose:
- Verifies source changes have corresponding documentation updates
- Maps source directories to required docs
- Ensures generated index is updated
- Detects source changes with NUL-delimited Git output (includes individual untracked files)

Research Web uses the repository-owned `scripts/check_research_architecture.mjs` core,
also invoked by `.agents/project-constraints.mjs` and the existing Project Constraints CI.
`check_doc_sync.py` accepts `--project`, `--base` and repeated `--changed-file`, using
NUL-delimited Git output to include individual untracked files and both sides of renames.
The wrapper passes `--base` to the shared core, and Git errors fail the check.
The shared core checks all required diagrams, current API/source/test references,
canonical links, byte hashes, showcase 9/9 receipts, four viewport containment receipts,
and explicit same-hash user screenshot reviews. The Git baseline distinguishes registered test
paths and newly recorded unchanged-structure decisions in an updated module document. Other
source changes require mapped Markdown and the task review record. Unknown Research Web
source fails.
No global Archify installation or network is required. JSONL diagnostics are written under
`logs/research-architecture-check.jsonl`; Python also uses the project logging facility.
Invalid top-level maps and unsupported HTTP declaration syntax fail closed; literal positional
and `path=` keyword routes are checked. Generated artifact/receipt paths use fixed canonical
filenames. CI checks Git's exit status before consuming NUL-delimited changed filenames.
Full CLI/security/update contracts and fixture tests are documented in
[Research Web documentation gate](../research-web-documentation.md).

Update this section when:
- `DOC_RULES` mapping changes (Phase 4 on 2026-12-03 removed the retired `"app/web/"` mapping)
- Check logic changes
- Required docs change

---

### `scripts/backfill_missing_llm_extraction.py`

Purpose:
- Finds documents in `document_v1` missing corresponding LLM extraction results in `canonical_event`.
- Enqueues them into the ingestion queue via `CrawlOrchestrator._enqueue_items()` so KnowledgePipeline can perform LLM extraction.
- Supports `--dry-run` preview and `--batch` for batch size control.
- Related: `services/crawl_orchestrator.py`, `ingestion/knowledge_pipeline.py`.

Update this section when:
- Backfill query logic changes
- Enqueue batching behavior changes

---

### `scripts/cleanup_dedup_orphans.py`

Purpose:
- Cleans orphan entries from file-based CLS crawler dedup state (`DeduplicationStore`)
- Queries `document_v1` for valid `source_doc_id`s, removes any dedup entries without matching DB rows
- Prevents permanent crawl skip when documents are deleted from DB but dedup file retains IDs
- Supports `--dry-run` preview

Update this section when:
- Dedup state file paths change
- Cleanup logic changes

---

### `scripts/backfill_pdf_artifacts.py`

Purpose:
- Scans `data/crawlers/zq/pdfs/` for existing PDF files not yet registered in `pdf_artifact_v1`
- Computes SHA-256 hash for each file, creates `PDFArtifactV1DB` records with `parse_status='pending'`
- Skip files already registered (hash-based dedup)
- Registered PDFs are automatically picked up by `CrawlScheduler` → `PDFConversionService` within 5 minutes
- Supports `--dry-run` preview

Update this section when:
- PDF root directory changes
- Registration fields change

---

### `scripts/seed_factor_data.py`

Purpose:

- Seeds factor data pipeline from market data (AKShare) or Wind WSD
- **Phase 1**: Ingests `stock_master` + `stock_daily_bar` via AKShare (with rate limiting, retry, checkpoint) or Wind WSD (single-call full time series per stock)
- **Phase 2**: Registers 10 factor definitions (momentum, reversal, liquidity, risk), computes factor values per trading day, runs evaluation cycle via `FactorComputationService`
- **Phase 3**: Ingests financial data via AKShare, registers 8 financial factor definitions (VALUE/QUALITY/GROWTH/RISK), computes quarterly factor values
- Supports `--skip-ingest`, `--stock-count`, `--symbols`, `--source`, `--delay`, `--max-retries`, `--resume`, `--date-start`, `--date-end`, `--skip-financials`, `--no-akshare-direct` CLI options

Key features:

- **双数据源**: `--source akshare` (默认)、`--source wind` (Wind Excel 插件 WSD)、`--source auto` (Wind 优先，不可用时自动降级 AKShare)
- **限流处理**: AKShare 请求间延迟 (`--delay`, 默认 2s)、指数退避重试 (`--max-retries`, 默认 3 次)、限流关键词检测 (频率/rate limit/429/throttle)
- **断点续传**: JSON checkpoint 每 10 只保存 (`--resume` 恢复), Wind/auto 模式自动生成 checkpoint
- **Wind WSD 集成**: `ingest_daily_bars_from_wind()` 单次 WSD 调用获取完整时间序列 (比 AKShare 逐只请求更高效)
- `_fetch_akshare_hist_with_retry()`: 带指数退避重试的 AKShare stock_zh_a_hist 封装
- `_normalize_akshare_hist()`: AKShare DataFrame → stock_daily_bar dict 转换
- `_wsd_to_daily_bars()`: Wind WSD list[list] → stock_daily_bar dict 转换
- `_is_wind_available()`: Wind 终端可用性检测
- `_save_checkpoint()` / `_load_checkpoint()`: JSON 断点持久化/恢复
- Type boundaries: financial rows and forward-return inputs normalize pandas/DB scalar values through explicit optional float/date conversion before arithmetic, keeping recovery/seed flows compatible with strict mypy checks.

Update this section when:

- Factor definitions change
- Factor computation formula changes
- Data source fallback behavior changes
- Rate limiting or retry strategy changes
- Checkpoint/resume mechanism changes
- New `--source` or data ingestion methods are added

---

### `scripts/update_huaan_chart_workbook_excel.py`

Purpose:

- Uses Microsoft Excel via `xlwings` to update `report_projects/华安ETF周报/data/周报图表.xlsx`.
- Rebinds gold and crude-oil chart series to the left-side Wind data ranges.
- Removes duplicate right-side copied data ranges from the workbook sheets.
- Saves a backup under `report_projects/华安ETF周报/data/backups/` before writing.

Operational notes:

- Requires a local Excel/xlwings environment.
- The script intentionally uses Excel rather than ZIP-level XLSX mutation because Excel is stricter about chart XML and relationship consistency.
- It logs workbook open/save and chart-series updates through `core.observability`.

Update this section when:

- Huaan workbook sheet names, chart source ranges, or backup behavior changes.
- Excel automation behavior or dependencies change.

---

### `scripts/run_official_index_structure_ingestion.py`

Purpose:

- Runs CSI/CNI official constituent ingestion into `index_component_snapshot`.
- Defaults to CSI `000300/000905/000852` and CNI `399001/399006`.
- Supports `--provider CSI|CNI|all` and repeated `--index-code`.
- Supports `--discover-active --max-count N` to read active index codes from official provider catalogs; `--max-count 0` removes the cap.
- Uses `services.official_index_structure_ingestion`, which temporarily clears proxy environment variables around AKShare official downloads.

Update this section when:

- Default index universe changes.
- Provider options change.
- Official ingestion output or error handling changes.

---

### `scripts/run_wind_index_structure_probe.py`

Purpose:

- Builds and optionally primes the fixed Wind Excel probe workbook for index/ETF structure fields.
- Supports hidden Excel calculation with `--prime`, cached result output with `--read`, and database persistence with `--persist`.
- `--skip-build` reads an existing workbook cache without overwriting freshly calculated values.

Update this section when:

- Probe workbook sheets or formula catalog changes.
- CLI options change.
- Persistence mapping changes.

---

### `scripts/switch_huaan_word_template_to_native_charts.py`

Purpose:

- Updates `report_projects/华安ETF周报/templates/report_template.docx` so selected chart placeholders become native Word chart drawings.
- Copies chart XML from `report_projects/华安ETF周报/data/周报图表.xlsx` where configured.
- Updates DOCX relationships and content types, then writes a backup under `report_projects/华安ETF周报/templates/backups/`.

Operational notes:

- This script mutates the DOCX package structure and should be run only after the workbook chart XML is known good.
- It logs backup and relationship replacement details through `core.observability`.

Update this section when:

- Huaan Word template media targets, chart relationship ids, chart XML parts, or backup behavior changes.
- DOCX chart replacement semantics change.

---

### Recent Changes

- **2026-12-03 (Phase 4)**: 随桌面端与历史 `app/web/` 整体退役，移除 `scripts/desktop/`（13 个脚本）与 `scripts/run_asset_search_e2e.sh`；更新 `scripts/ci_scope.py`（移除 `DESKTOP_ONLY_*` / `mode="skip"` 与 `legacy_fingpt_cutover.test.mjs`）、`scripts/check_doc_sync.py`（移除 `app/web/` 规则）并重生成 `docs/generated/py_file_index.md`。

### Other `scripts/*.py`

`scripts/git_safety.mjs`同时拥有项目受管交付与资源收尾编排：修补feature tip须证明其干净、同任务且已进入候选；合并及CI通过后调用`research_workbench_entrypoint/iteration_resources.py`与`iteration_cache.py`，复用原Docker资源清理和原Git安全备份。资源ledger/证据/回执保留在common Git私有目录，受管缓存合计20GiB，状态失败不冒充cleaned。近处回归为`iteration_closeout.test.mjs`与`test_iteration_resources.py`；无产品路由、依赖或后台定时器变更。

Purpose:
- Database bootstrap and migration
- Backup and restore operations
- Smoke tests and verification
- Data import and export
- Operational utilities

Typing notes:
- Backup/restore scripts narrow subprocess commands and pipe handles before use.
- Recovery scripts coerce ORM `Column`-typed fields such as document ids, content hashes, and signal ids into runtime strings at service/reporting boundaries.
- Derived-state rebuild scripts must construct `TimingModelScore` with complete contract fields and keep active weights outside the score object.

Update this section when:
- New scripts are added
- Script behavior changes
- Operational workflow changes
- Backup/restore behavior changes

---

## 个股估值试点

`scripts/rwb_data_bridge.py` 领取个人估值任务后，先向网关确认任务仍然有效。只有收到 HTTP 200 且 `ok` 为 `true` 才查询本人来源。确认后断线仍可能产生费用。助手只提交一次结果或错误码，丢失回执时不重发，也不记录厂商异常原文。

在仓库根目录运行 `python -B -m scripts.benchmark_valuation_gateway --rounds 3` 可复测管理员独用和 1、2、4 人共享或个人查询。脚本在临时目录中使用合成账户、模拟来源与进程内 ASGI 网关。对照管理员延迟、任务积压与来源调用次数时，需同时标注样本量。该实验不能推算生产可承载人数或真实 Wind 计费。详见[撤权与容量验证](../architecture/research-web/05-security-validation.md#估值试点的撤权与容量)。

## Required Tests

- Script behavior tests when feasible
- Dry-run mode tests
- Error path tests

---

## Required Documentation Updates

When files in this module change, check:
- `docs/modules/scripts.md`
- `docs/REFERENCE.md` (only when user-facing commands change)
- `docs/backup_restore.md` (when backup/restore changes)
- `docs/CHANGELOG.md` (only for user-visible behavior)
- `docs/generated/py_file_index.md` with `--check`; regenerate only when public Python structure changed


## 2026-10-24：Git pending 收尾恢复

Git管理面新增 closeout-recover：默认预览不fetch；执行绑定预览、v2备份实际恢复、原引用审计/完整性及资源预算，追加epoch而保留原pending证明。只处理原证明/备份覆盖的特定Codex树快照消失，未知删除仍拒绝。不新增产品服务、HTTP、依赖、研究引擎或租户权限，常驻活动任务门不变。 Python revalidate只观察退休目录/剩余任务对象，并经原ManagedCaches检查20GiB合计预算，不重放目录或卷删除；实际恢复、CI和Mac安装另证，Windows/Linux原生仍交接对应设备。步骤见AGENT_WORKFLOW的pending finalization重新核验。

已正式完成的其他任务分支/worktree退休仅作为另一种独立证据接纳：唯一精确managed归属、同仓库/remote、CI与独评、最终证明和资源回执均complete、旧提交至声明tip/最终候选/主线祖先链成立；四原件字节与哈希固定到epoch。pending/未知owner、目录重现、归属不唯一仍拒绝，不递归调用他任务status或操作其资源。preview同时禁止Git隐式lazy fetch及replace映射；fsck失败输出退出码/信号与输出摘要哈希，不输出对象内容。

`scripts/setup_web.py` 在项目 wheel 安装前，依次调用 `build_qa_assets()` 与 `build_shell_assets()`，以锁定 Node 和 npm 从隔离构建目录（`.qa-build-*` / `.shell-build-*`）生成并核对 AlphaDesk 问答组件与 Research Web 壳层前端（`app/research_web/ui_frontend/` -> `app/research_web/ui/shell-dist/`，含 `source_sha256` 清单 `build.json`）静态资源。

- 2026-12-03：`scripts/select_ci_pytest_shard.py` 登记 5 份 `tests/research_web/test_local_store_*.py` 模块（总数 285）；`scripts/ci_scope.py` 新增 `app/research_web/local_store/` 域映射并在 `app/research_web/market_` 补充 `test_local_store_` 覆盖。
- 2026-12-03：`scripts/documentation_center.py` 保持默认 `build` 路径 100% 标准库只读构建，并新增显式 `--sync <root>` 子命令以从实态 `create_app().openapi()`（`454` 操作 / `433` 参数 / `9` 命名 2xx 响应 / `445` 未登记，含 `local-store` 3 条路由与 UI Phase 2 新增路由）、`app.research_web.datahub.domains` / `task_contracts`（生成 `docs/manual/datahub-tools-catalog.json`）及 `seed_packages()` + `builtin_initial_status()` + `data_preflight()`（同步 `docs/manual/skill-reference.md`）生成单一真源快照；同时在 `build` 中改为基于 `datahub-tools-catalog.json` 与 `skill-reference.md` 渲染四态工具徽章和逐项 Skill 5A 状态徽章、动态计算 `api-manual.html` 缺口计数并修复侧栏锚点。`scripts/documentation_ci_scope.py` 同步纳入 `docs/manual/datahub-tools-catalog.json`。
- 2026-12-03（Phase 2）：`scripts/documentation_center.py` 在保持默认 `build` 路径 100% 标准库只读执行的前提下，在 `sync_skill_reference_readiness` 同步更新 `kind`、`name`、`category`、`inputs`、`required_tools`、`default_formats`、`data_requirements`、`procedure` 与 `steps`（消除 `skill-reference.md` 中的旧 `datahub_*` 依赖），并在工具元数据栏与侧栏增加 `./rwb data` CLI 入口跳转。
- 2026-12-08：`scripts/select_ci_pytest_shard.py` 登记 `test_calendar_insights.py`、`test_hot_insights.py` 与 `test_research_insights.py`（`FULL_CI_SELECTORS` 292 → 295）。
- 2026-12-10：`scripts/select_ci_pytest_shard.py` 登记 `test_gsdatabase_provider.py`、`test_quant_factor_data.py` 与 `test_zhiqiu_provider.py`（`FULL_CI_SELECTORS` 295 → 298）。
- 2026-12-11：`scripts/rwb_data_bridge.py` 新增本机 `~/.rwb-bridge.env` 只读环境加载与独立天软 `cjpy`（`CJ_KEY`）识别及查询执行，配合账号页一键下载的跨平台桥接启动包使用。
- 2026-12-11：`scripts/select_ci_pytest_shard.py` 登记 `test_gateway_security_shield.py`（`FULL_CI_SELECTORS` 300 → 301）。
- 2026-12-18：`scripts/rwb_data_bridge.py` 升级至 `v2.6.1`，`_sync_venv_dependencies` 支持从鉴权端点 `/api/server/data-bridge/cjpy.whl` 下载并校验 SHA-256 后离线安装天软 `cjpy`（`--no-index --no-deps`），`LocalExecutor` 新增 `bridge.prefs.pick_dir` 调用系统原生文件夹选择弹窗回填本地研报目录（拒绝符号链接），并中文化 Wind / 天软诊断提示文案。
- 2026-12-18：`scripts/rwb_data_bridge.py` 升级至 `v2.6.2`，`_sync_venv_dependencies` 新增 `_filter_missing_packages` 增量探测已导入模块，跳过已存在的 `required_packages` / `optional_packages` 且安装缺失包时不强制 `-U` 全量升级传递依赖，避免远程自更新触发网关超时。
- 2026-12-18：`scripts/rwb_data_bridge.py` 补齐 `bocha`（博查搜索）凭据配置与 `tushare` / `tavily` / `bocha` 纯 HTTP 本机探测、探活与查询执行，移除 `tushare` 对第三方 Python SDK 的依赖门槛。

- 2026-12-19：`scripts/pit_lake_schedule.py` 在 `run_pre_market` 接入海外港美股与国际商品增量（`research_engine/ingest/multi_asset_sync.py`），`daily_post_close` 同步执行 A 股缺口自动回补、16 个期货主连/现货、全量 ETF/净值与活跃可转债增量。
- 2026-12-21：`scripts/select_ci_pytest_shard.py`、`scripts/ci_scope.py` 与 `scripts/ci_pytest_weights.json` 登记 `tests/research_web/test_logic_os_backend.py`（全量模块 `325 -> 326`）及 `app/research_web/logic/` 域映射；`scripts/check_ui_route_integrity.mjs`、`scripts/documentation_center.py` 与 `scripts/build_research_web_api_atlas.mjs` 同步 Logic OS 路由与文档指南映射。
- 2026-12-21（Phase 2）：`scripts/select_ci_pytest_shard.py`、`scripts/ci_scope.py` 与 `scripts/ci_pytest_weights.json` 登记 `tests/research_web/test_logic_os_phase2.py`（全量模块 `326 -> 327`）及 `pit_cockpit_routes.py`/`logic/`/`dossiers/`/`frameworks/` 映射。
- 2026-12-31（Wave 5）：新增 `scripts/sync_all_contracts.py`、`scripts/lake_hot_backup.py`、`scripts/platform_handoff_verify.py` 与 `scripts/ui_perf_and_compat_smoke.mjs`，扩展 `scripts/ci_scope.py` 覆盖 Wave 5 拆分包及新增模块/脚本（并补齐 `asset_routes.py` 对 `test_local_store_integration.py` 的直接导入映射），同步更新 `scripts/README.md`。
- 2026-12-31（Wave 6）：新增零 pydantic 运维与安全守卫 CLI `scripts/deploy_prod.py`、`scripts/check_legacy_sunset_guard.py` 与 `scripts/check_dep_security_and_drift.py`，扩展 `scripts/select_ci_pytest_shard.py`/`scripts/ci_pytest_weights.json`（全量模块 `383 -> 389`）与 `scripts/ci_scope.py` 覆盖全部 Wave 6 新增模块、子包与测试，同步更新 `scripts/README.md`。
