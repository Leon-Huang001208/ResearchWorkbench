# Scripts Directory Index

Categorized reference of active automation, verification, build, governance, data-lake, and Git-safety scripts under `scripts/`.

## 1. CI, Verification & Quality Gates

| Script | Purpose |
|---|---|
| `ci_scope.py` | Resolve tiered Research Web Checks scope (`docs_only`, `js_only`, `scoped`, `full`) from PR diffs. |
| `select_ci_pytest_shard.py` | Deterministic weighted LPT sharding for Research Web CI pytest suites (`ci_pytest_weights.json`). |
| `run_ci_pytest_partitions.py` | Execute a pytest selection in exact, isolated CI partitions. |
| `stage_ci_pytest_evidence.py` | Stage redacted CI pytest evidence via owner-bound, no-follow file handles. |
| `update_ci_pytest_weights.py` | Audit and refresh `scripts/ci_pytest_weights.json` from real JUnit XML durations. |
| `test_artifact_retention.py` | Admit, execute, and retire owned pytest temporary roots while preserving real test outcomes. |
| `research_web_test_env.py` | Prepare a project-shared Python test environment without touching resident runtimes. |
| `check_layer_boundaries.py` | AST-based architectural layer and dependency boundary gate. |
| `check_dependency_hygiene.py` | AST-based dependency hygiene and overlap auditor. |
| `check_dep_security_and_drift.py` | Zero-pydantic offline dependency security, hash integrity, and manifest drift auditor. |
| `check_legacy_sunset_guard.py` | Zero-pydantic AST/static guard for legacy `core/` boundary leaks, ghost env flags, and UI sunset hygiene. |
| `check_product_identity.py` | Fail when tracked product code leaks retired names or legacy command prefixes. |
| `check_task_completion.py` | Verify code changes are paired with expected tests and documentation. |
| `check_asset_vendor.mjs` | Verify vendored local chart distributions offline without network installs. |
| `check_ui_route_integrity.mjs` | Zero-browser static guardrail for UI routes, shell chunks, and navigation parity. |
| `check_ui_tokens.mjs` | Enforce CSS design-token compliance and debt ratchets (`app/research_web/ui/.token-debt.json`). |
| `ui_perf_and_compat_smoke.mjs` | Static performance budget, chunk ceiling, and browser/runtime compatibility smoke gate for `shell-dist`. |
| `platform_handoff_verify.py` | Zero-pydantic cross-platform handoff verifier (Windows/Linux/macOS locking, encoding, path & health checks). |
| `contract_reuse.mjs` | Evaluate safe reuse of Web contract verification results across main-branch updates. |
| `delivery_preflight.mjs` | Early read-only preflight feedback against `.agents/verification-policy.json`. |
| `local_node_checks.mjs` | Run the Node test slice of a clean Git-bound verification plan. |
| `plan_verification.mjs` | Generate minimal verification plans from repository diffs and verification policy. |
| `validate_verification_receipt.mjs` | Validate verification receipts against policy requirements and exact commit SHAs. |
| `summarize_verification_delivery.mjs` | Project read-only task and cross-platform verification delivery summaries. |
| `project_delivery_runtime.mjs` | Pinned repository entrypoint for delivery and resource lifecycle contracts. |
| `native_retirement_acceptance.mjs` | Acceptance verification helper for native retirement locking and cutover order. |
| `verify_mcp_harness_pit_e2e.py` | Read-only E2E verifier for `/mcp/harness` `rwb_pit_*` tools. |
| `research_evaluation.py` | Offline assessment of versioned research observations. |
| `ai_news_eval.py` | Zero-inference AIHOT evaluation preparation (stdlib only). |
| `weknora_candidate.py` | Read-only WeKnora candidate, inventory, and frozen-benchmark checker. |
| `benchmark_valuation_gateway.py` | Offline valuation comparison benchmark. |

## 2. Build, Preview & Runtime Operations

| Script | Purpose |
|---|---|
| `setup_web.py` | Create, verify, and diagnose an isolated cross-platform Research Workbench Web environment. |
| `deploy_prod.py` | Zero-pydantic production Docker/native deployment orchestrator with preflight, health verification, and rollback support. |
| `dev_preview.py` | Isolated local Dev Preview (`18088`) supervisor, UI builder (`build-ui`), and ASGI wrapper. |
| `dev_preview.sh` | Shell convenience wrapper for launching the local Dev Preview server. |
| `daemonize.py` | Start a command in a detached POSIX session and record its PID. |
| `rwb_data_bridge.py` | Per-user Local Data Bridge server (Windows / macOS / Linux). |
| `feishu_personal_bot.py` | Feishu Official WebSocket (`pbbp2`) bidirectional research bot runner. |
| `office_addin_sideload.py` | macOS Microsoft Office Add-in sideload CLI (Word / Excel / PowerPoint). |
| `start_all.sh` / `stop_all.sh` | Legacy local multi-process startup/shutdown shell helpers. |
| `watchdog_worker.sh` | Shell watchdog helper for restarting a supervised worker loop. |
| `smiley_face.py` / `SmileyFace.swift` | Standalone macOS desktop UI utility prototypes. |

## 3. Docs, Architecture & Governance

| Script | Purpose |
|---|---|
| `check_doc_health.py` | Automated documentation health, index coverage, and size-ratchet checker. |
| `check_doc_sync.py` | Verify source-to-document ownership, generated indexes, and Research Web architecture maps. |
| `check_documentation_governance.mjs` | Validate Markdown classification, authority ownership, links, and stale commands. |
| `check_research_architecture.mjs` | Offline source-to-documentation-to-diagram evidence gate (`scripts/architecture/`). |
| `check_product_progress.mjs` | Validate bundled progress metadata and render its owned changelog section. |
| `build_documentation_center.mjs` | Build the offline HTML Documentation Center bundle. |
| `build_research_web_api_atlas.mjs` | Build the Research Web API atlas from checked architecture inventory. |
| `documentation_center.py` | Render curated offline documentation center pages without network access. |
| `documentation_ci_scope.py` | Static documentation file slice shared by Web CI selectors. |
| `documentation_markdown.py` | Minimal dependency-free Markdown-to-HTML converter for API manual samples. |
| `generate_datahub_tool_docs.py` | Generate structured DataHub tool reference docs from manual pages. |
| `generate_py_file_index.py` | Generate or verify (`--check`) `docs/generated/py_file_index.md`. |
| `sync_all_contracts.py` | One-command contract syncer (`--sync`) and drift verifier (`--check`) covering documentation center, API atlas, Python file index, and layer boundaries. |
| `context_bootstrap.py` | Fast, deterministic context-recovery CLI for AI coding sessions. |

## 4. Data Lake, Ingestion, Database & Report Tooling

| Script | Purpose |
|---|---|
| `pit_lake_schedule.py` | Mac mini L0/L1/L2 multi-frequency PIT lake operations scheduler and `launchd` generator. |
| `lake_hot_backup.py` | Online SQLite PIT data-lake hot backup utility with integrity verification and retention rotation. |
| `backfill_qdii_etf_adjustments.py` | Backfill official share-split adjustment factors for QDII ETFs in the PIT SQLite lake. |
| `run_official_index_structure_ingestion.py` | Run official CSI/CNI index constituent and structure ingestion. |
| `run_wind_index_structure_probe.py` | Build, prime, and read the Wind index structure probe workbook. |
| `rsi_monthly_ingest.py` | Operator CLI for RSI persistent SQLite monthly facts and account bindings. |
| `rsi_grants.py` | Server-side operator CLI for RSI real-PDF extraction grants. |
| `bootstrap_db.py` | Initialize database schema, verify connectivity, and seed minimal configuration. |
| `backup_db.py` / `restore_db.py` | PostgreSQL full backup (with retention) and restore scripts. |
| `view_db.py` | Quick CLI inspector for database events, documents, assertions, and signals. |
| `import_real_data.py` | Import existing real data fixtures into the database. |
| `seed_factor_data.py` | Seed factor data pipeline fixtures. |
| `rebuild_derived_state.py` | Deterministically rebuild derived state from restored factual records. |
| `minimal_reingest_bootstrap.py` | Minimum-viable re-ingestion bootstrap when object storage is unavailable. |
| `backfill_missing_llm_extraction.py` | One-off backfill queuing documents missing LLM extraction. |
| `backfill_pdf_artifacts.py` | Register existing on-disk PDFs into `pdf_artifact_v1`. |
| `cleanup_dedup_orphans.py` | Remove orphaned entries from crawler dedup files absent from the database. |
| `add_event_type_column.py` | SQL migration helper adding `event_type` to `signal_outcome`. |
| `migrate_lsh_theme_data.py` | Dry-run-first migration utility for traceable LSH theme CSV files. |
| `refresh_etf_gap_wind_excel_report.py` | Refresh the Huaan ETF gap report via Excel + Wind add-in. |
| `update_huaan_chart_workbook_excel.py` | Update the Huaan ETF weekly chart workbook via Microsoft Excel. |
| `merge_huaan_layout_with_native_charts.py` | Merge Huaan Word layout with native Office chart objects. |
| `replace_huaan_word_charts_office.py` | Replace Huaan weekly report chart images via native Excel-to-Word paste. |
| `switch_huaan_word_template_to_native_charts.py` | Convert Huaan Word template chart placeholders from images to native charts. |

## 5. Git Safety, Backups & Resource Lifecycle

| Script | Purpose |
|---|---|
| `git_safety.mjs` | macOS Git safety boundary (`check`, `configure`, `delivery`) backed by `scripts/vendor/`. |
| `git_backup_store.mjs` | Private append-only Git backup payload store (v2 isolated storage). |
| `git_backup_lock_recovery.mjs` | Recover stale or interrupted Git backup locks safely. |
| `git_delivery_queue.mjs` | Delivery ticket scheduler coordinating with exclusive repository locks. |
| `git_deployed_worktree_proof.mjs` | Verify deployed worktree provenance under Darwin no-materialization policy. |
| `git_worktree_identity_recovery.mjs` | Reconcile and recover registered Git worktree directory identities. |
| `backup_capacity.mjs` | Single-stream capacity admission gate for Git backup snapshots. |
| `backup_fd_clone.mjs` / `backup_fd_clone.py` | Optional FD-pinned Darwin APFS clone bridge for backup payloads. |
| `resource_lifecycle.mjs` | Bridge to verified project resource lifecycle and retirement contracts. |
