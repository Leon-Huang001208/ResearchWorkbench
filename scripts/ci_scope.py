"""Resolve the tiered Research Web Checks scope from PR diffs."""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import subprocess
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from scripts.select_ci_pytest_shard import FULL_LANES, load_selectors

log = logging.getLogger(__name__)

MAX_SCOPED_MODULES = 48
TEST_PATH = re.compile(r"tests/research_web/test_[a-z0-9_]+\.py")
UNIT_TEST_PATH = re.compile(r"tests/unit/test_[a-z0-9_]+\.py")
CSS_PATH = re.compile(r"app/research_web/ui/[a-z0-9_/-]+\.css")
UI_FRONTEND_SRC_PREFIX = "app/research_web/ui_frontend/src/"

FULL_UNIT_TESTS: tuple[str, ...] = (
    "tests/unit/test_wind_excel_instances.py",
    "tests/unit/test_fingpt_legacy_cutover.py",
    "tests/unit/test_ci_pytest_partitions.py",
    "tests/unit/test_ci_scope.py",
    "tests/unit/test_select_ci_pytest_shard.py",
    "tests/unit/test_research_web_test_env.py",
    "tests/unit/test_ci_pytest_evidence_staging.py",
    "tests/unit/test_pdf_batch_intake.py",
    "tests/unit/test_track_c_p2_chart_specs_and_xhs_audit.py",
    "tests/unit/test_v2_track_d_quant_and_frameworks.py",
    "tests/unit/test_v3_alpha_regime_and_decay.py",
)

FIXTURE_COMMIT_MODULES: frozenset[str] = frozenset(
    {
        "tests/research_web/test_api.py",
        "tests/research_web/test_discovery_routes.py",
        "tests/research_web/test_discovery_tracking.py",
        "tests/research_web/test_fingpt_dsh_fusion.py",
        "tests/research_web/test_model_provider_upgrade.py",
        "tests/research_web/test_report_weekly_historical_acceptance.py",
        "tests/research_web/test_trial_retirement_upgrade.py",
    }
)

GOVERNANCE_JS_TESTS = frozenset(
    {
        "tests/javascript/actions_quota_governance.test.mjs",
        "tests/javascript/contract_reuse.test.mjs",
        "tests/javascript/documentation_governance.test.mjs",
        "tests/javascript/research_web_architecture.test.mjs",
        "tests/javascript/research_web_bootstrap_dispatch.test.mjs",
        "tests/javascript/verification_policy.test.mjs",
    }
)

# JS test files executed by project-constraints.yml (excluding GOVERNANCE_JS_TESTS above).
CONSTRAINTS_JS_TESTS = frozenset(
    {
        "tests/javascript/research_web_tabbit_workflow.test.mjs",
        "tests/javascript/git_safety.test.mjs",
        "tests/javascript/git_backup_lock_recovery.test.mjs",
        "tests/javascript/git_worktree_identity_recovery.test.mjs",
        "tests/javascript/deployed_worktree_retirement.test.mjs",
        "tests/javascript/git_deployed_worktree_proof.test.mjs",
        "tests/javascript/iteration_closeout.test.mjs",
        "tests/javascript/git_safety_amend_prepared.test.mjs",
        "tests/javascript/resource_lifecycle.test.mjs",
        "tests/javascript/project_delivery_runtime.test.mjs",
        "tests/javascript/backup_fd_clone.test.mjs",
        "tests/javascript/backup_snapshot_capacity.test.mjs",
    }
)

# Non-research_web* JS test files explicitly executed by research-web-checks.yml.
CHECKS_EXPLICIT_JS_TESTS = frozenset(
    {
        "tests/javascript/docker_runtime_contract.test.mjs",
        "tests/javascript/incremental_validation_skill.test.mjs",
        "tests/javascript/merged_platform_blueprint.test.mjs",
        "tests/javascript/merged_platform_product_prototype.test.mjs",
        "tests/javascript/project_skill_portfolio.test.mjs",
        "tests/javascript/repository_cross_platform_contract.test.mjs",
        "tests/javascript/verification_delivery_summary.test.mjs",
        "tests/javascript/verification_platform_task_entry.test.mjs",
        "tests/javascript/verification_receipt.test.mjs",
    }
)

# High-risk or shared infrastructure paths that always force the full regression matrix on PRs.
FULL_FORCE_PREFIXES = (
    ".github/",
    ".agents/",
    "requirements/",
    "runtimes/",
    "vendor/",
    "app/cli/",
    "research_workbench_entrypoint/",
    "core/",
    "data_layer/",
    "app/research_web/capabilities/catalog_parts/",
    "app/research_web/capabilities/pack_",
    "app/research_web/capabilities/seed_parts/",
    "app/research_web/datahub/",
    "app/research_web/datahub/wind_client/",
    "app/research_web/datahub/zhiqiu_client/",
    "app/research_web/main_parts/",
    "app/research_web/multiuser/gateway_parts/",
    "app/research_web/runtime/",
    "app/research_web/service_manager_parts/",
    "app/research_web/skills/",
)

FULL_FORCE_PATHS = frozenset(
    {
        "AGENTS.md",
        "pyproject.toml",
        "package.json",
        "setup-web.sh",
        "setup-web.cmd",
        "rwb",
        "rwb.cmd",
        "rwb-docker",
        "scripts/setup_web.py",
        "scripts/ci_scope.py",
        "scripts/contract_reuse.mjs",
        "scripts/select_ci_pytest_shard.py",
        "scripts/ci_pytest_weights.json",
        "scripts/run_ci_pytest_partitions.py",
        "scripts/stage_ci_pytest_evidence.py",
        "scripts/check_doc_sync.py",
        "scripts/check_documentation_governance.mjs",
        "scripts/check_research_architecture.mjs",
        "scripts/generate_py_file_index.py",
        "scripts/plan_verification.mjs",
        "scripts/validate_verification_receipt.mjs",
        "scripts/summarize_verification_delivery.mjs",
        "scripts/project_delivery_runtime.mjs",
        "scripts/git_safety.mjs",
        "tests/conftest.py",
        "tests/research_web/conftest.py",
        "tests/research_web/event_test_support.py",
        "app/research_web/__init__.py",
        "app/research_web/main.py",
        "app/research_web/market_store/__init__.py",
        "app/research_web/market_store/operation.py",
        "app/research_web/service.py",
        "app/research_web/store.py",
        "app/research_web/client.py",
        "app/research_web/service_manager.py",
        "app/research_web/runtime_contract.py",
        "app/research_web/runtime_state.py",
        "app/research_web/process_spec.py",
        "app/research_web/sandbox.py",
        "app/research_web/tenant_policy.py",
        "app/research_web/credential_backend.py",
        "app/research_web/delivery.py",
        "app/research_web/delivery_validation.py",
        "app/research_web/capabilities/catalog.py",
        "app/research_web/capabilities/models.py",
        "app/research_web/capabilities/seeds.py",
        "app/research_web/capabilities/tools.py",
        "app/research_web/capabilities/packages.py",
        "app/research_web/capabilities/methods.py",
        "app/research_web/multiuser/__main__.py",
        "app/research_web/multiuser/gateway.py",
        "app/research_web/multiuser/accounts.py",
        *GOVERNANCE_JS_TESTS,
        *FULL_UNIT_TESTS,
    }
)

EXACT_SCOPED_MODULES: dict[str, tuple[str, ...]] = {
    "app/research_web/asset_chip_inputs.py": (
        "tests/research_web/test_asset_chip_inputs.py",
        "tests/research_web/test_asset_loading.py",
    ),
    "app/research_web/asset_indicator_preferences.py": (
        "tests/research_web/test_asset_indicator_preferences.py",
        "tests/research_web/test_asset_loading.py",
    ),
    "app/research_web/asset_intraday.py": (
        "tests/research_web/test_asset_intraday.py",
        "tests/research_web/test_asset_loading.py",
    ),
    "app/research_web/asset_minute_k.py": (
        "tests/research_web/test_asset_minute_k.py",
        "tests/research_web/test_asset_loading.py",
    ),
    "app/research_web/asset_directory.py": (
        "tests/research_web/test_asset_directory.py",
        "tests/research_web/test_asset_loading.py",
    ),
    "app/research_web/asset_history.py": (
        "tests/research_web/test_asset_history.py",
        "tests/research_web/test_asset_loading.py",
        "tests/research_web/test_asset_workspace.py",
        "tests/research_web/test_datahub_cjpy.py",
    ),
    "app/research_web/asset_history_jobs.py": (
        "tests/research_web/test_asset_history.py",
        "tests/research_web/test_asset_workspace.py",
    ),
    "app/research_web/asset_workspace.py": (
        "tests/research_web/test_asset_history.py",
        "tests/research_web/test_asset_indicator_preferences.py",
        "tests/research_web/test_asset_loading.py",
        "tests/research_web/test_asset_workspace.py",
        "tests/research_web/test_datahub_cjpy.py",
        "tests/research_web/test_store.py",
        "tests/research_web/test_watchlist_delete.py",
        "tests/research_web/test_watchlist_import.py",
        "tests/research_web/test_workbench_operations.py",
    ),
    "app/research_web/asset_routes.py": (
        "tests/research_web/test_asset_chip_inputs.py",
        "tests/research_web/test_asset_directory.py",
        "tests/research_web/test_asset_history.py",
        "tests/research_web/test_asset_indicator_preferences.py",
        "tests/research_web/test_asset_intraday.py",
        "tests/research_web/test_asset_loading.py",
        "tests/research_web/test_asset_minute_k.py",
        "tests/research_web/test_asset_workspace.py",
        "tests/research_web/test_commodity_and_derivatives.py",
        "tests/research_web/test_datahub_cjpy.py",
        "tests/research_web/test_local_store_integration.py",
        "tests/research_web/test_logic_os_backend.py",
        "tests/research_web/test_mcp_harness_pit_tools.py",
        "tests/research_web/test_v2_lake_dq_and_readthrough.py",
        "tests/research_web/test_watchlist_delete.py",
        "tests/research_web/test_workbench_operations.py",
    ),
    "app/research_web/asset_research.py": ("tests/research_web/test_asset_research_workspace.py",),
    "app/research_web/market_brief.py": (
        "tests/research_web/test_market_phase1_backend.py",
        "tests/research_web/test_market_phase2_backend.py",
        "tests/research_web/test_market_service.py",
    ),
    "app/research_web/pit_cockpit_routes.py": (
        "tests/research_web/test_v3_pit_cockpit_ui.py",
        "tests/research_web/test_strategy_workspace_v2.py",
        "tests/research_web/test_logic_os_phase2.py",
        "tests/research_web/test_api_parameter_docs.py",
        "tests/research_web/test_documentation.py",
        "tests/research_web/test_documentation_center.py",
        "tests/research_web/test_windows_fcntl_compat.py",
    ),
    "app/research_web/pit_cockpit_queries.py": (
        "tests/research_web/test_v3_pit_cockpit_ui.py",
        "tests/research_web/test_strategy_workspace_v2.py",
        "tests/research_web/test_logic_os_phase2.py",
        "tests/research_web/test_api_parameter_docs.py",
        "tests/research_web/test_documentation.py",
        "tests/research_web/test_documentation_center.py",
        "tests/research_web/test_windows_fcntl_compat.py",
    ),
    "app/research_web/pit_cockpit_backtest.py": (
        "tests/research_web/test_v3_pit_cockpit_ui.py",
        "tests/research_web/test_strategy_workspace_v2.py",
        "tests/research_web/test_logic_os_phase2.py",
        "tests/research_web/test_api_parameter_docs.py",
        "tests/research_web/test_claw_projects.py",
    ),
    "app/research_web/service_lifecycle.py": (
        "tests/research_web/test_api.py",
        "tests/research_web/test_automation_handoff.py",
        "tests/research_web/test_automation_research_task.py",
        "tests/research_web/test_automation_routes.py",
        "tests/research_web/test_automation_schedule.py",
        "tests/research_web/test_automation_service.py",
        "tests/research_web/test_cancel_reconciliation.py",
        "tests/research_web/test_credential_backend.py",
        "tests/research_web/test_delivery.py",
        "tests/research_web/test_discovery_routes.py",
        "tests/research_web/test_discovery_tracking.py",
        "tests/research_web/test_event_api.py",
        "tests/research_web/test_event_recovery.py",
        "tests/research_web/test_fixture_credentials.py",
        "tests/research_web/test_hot_session_recovery.py",
        "tests/research_web/test_mcp_runtime_integration.py",
        "tests/research_web/test_model_connections.py",
        "tests/research_web/test_model_profiles.py",
        "tests/research_web/test_protocol.py",
        "tests/research_web/test_resident.py",
        "tests/research_web/test_session_search.py",
    ),
    "app/research_web/service_capabilities.py": (
        "tests/research_web/test_api.py",
        "tests/research_web/test_capabilities.py",
        "tests/research_web/test_capabilities_admission.py",
        "tests/research_web/test_capability_catalog_fixture_clone.py",
        "tests/research_web/test_datahub.py",
        "tests/research_web/test_datahub_catalog.py",
        "tests/research_web/test_datahub_unification.py",
        "tests/research_web/test_mcp_runtime_integration.py",
        "tests/research_web/test_owned_company_policy.py",
        "tests/research_web/test_owned_method_execution.py",
        "tests/research_web/test_pack_history_read.py",
        "tests/research_web/test_pack_owned_sources.py",
        "tests/research_web/test_plugins.py",
        "tests/research_web/test_protocol.py",
        "tests/research_web/test_release_maintenance.py",
        "tests/research_web/test_report_weekly_admission.py",
    ),
    "app/research_web/watchlist_import.py": (
        "tests/research_web/test_asset_workspace.py",
        "tests/research_web/test_source_capture_store_interaction.py",
        "tests/research_web/test_watchlist_import.py",
    ),
    "app/research_web/architecture_topology.py": (
        "tests/research_web/test_architecture_topology.py",
    ),
    "app/research_web/workbench.py": (
        "tests/research_web/test_api_parameter_docs.py",
        "tests/research_web/test_mcp_facade_datahub.py",
        "tests/research_web/test_scenario_source_selection.py",
        "tests/research_web/test_workbench_operations.py",
    ),
    "app/research_web/schemas_responses.py": (
        "tests/research_web/test_api_parameter_docs.py",
        "tests/research_web/test_workbench_operations.py",
        "tests/research_web/test_protocol.py",
    ),
    "app/research_web/api_parameter_docs.py": (
        "tests/research_web/test_api_parameter_docs.py",
        "tests/research_web/test_documentation.py",
        "tests/research_web/test_p3_dict_semantic_quality.py",
    ),
    "app/research_web/documentation.py": (
        "tests/research_web/test_documentation.py",
        "tests/research_web/test_documentation_center.py",
    ),
    "app/research_web/event_datahub_bridge.py": (
        "tests/research_web/test_event_datahub_bridge.py",
        "tests/research_web/test_event_api.py",
    ),
    "app/research_web/datahub/onboarding_routes.py": (
        "tests/research_web/test_p3_ai_onboarding.py",
        "tests/research_web/test_api_parameter_docs.py",
    ),
    "app/research_web/datahub/rsi_routes.py": (
        "tests/research_web/test_datahub_rsi.py",
        "tests/research_web/test_datahub_rsi_routes.py",
        "tests/research_web/test_api_parameter_docs.py",
    ),
    "app/research_web/datahub/probe_mixin.py": (
        "tests/research_web/test_datahub.py",
        "tests/research_web/test_datahub_catalog.py",
        "tests/research_web/test_datahub_execution_health.py",
        "tests/research_web/test_datahub_reliability.py",
        "tests/research_web/test_asset_directory.py",
    ),
    "app/research_web/datahub/local_readthrough_mixin.py": (
        "tests/research_web/test_datahub.py",
        "tests/research_web/test_datahub_warehouse.py",
        "tests/research_web/test_datahub_storage_activity.py",
        "tests/research_web/test_local_store_integration.py",
        "tests/research_web/test_local_store_acceptance.py",
        "tests/research_web/test_v2_lake_dq_and_readthrough.py",
        "tests/research_web/test_mcp_skills_and_telemetry.py",
    ),
    "app/research_web/datahub/market_session_mixin.py": (
        "tests/research_web/test_datahub.py",
        "tests/research_web/test_datahub_preopen_fallback.py",
        "tests/research_web/test_market_phase1_backend.py",
        "tests/research_web/test_market_phase2_backend.py",
        "tests/research_web/test_market_service.py",
    ),
    "app/research_web/datahub/weekly_report_mixin.py": (
        "tests/research_web/test_datahub.py",
        "tests/research_web/test_datahub_wind_api.py",
        "tests/research_web/test_datahub_wind_excel_weekly.py",
        "tests/research_web/test_report_phase1_sources.py",
        "tests/research_web/test_report_weekly_data.py",
        "tests/research_web/test_report_weekly_acceptance.py",
        "tests/research_web/test_report_weekly_historical_acceptance.py",
        "tests/research_web/test_report_workflow_integration.py",
    ),
    "app/research_web/datahub/provider_http.py": (
        "tests/research_web/test_datahub.py",
        "tests/research_web/test_datahub_reliability.py",
    ),
    "app/research_web/datahub/host_protocol.py": ("tests/research_web/test_datahub.py",),
    "app/research_web/fingpt_retirement.py": (
        "tests/research_web/test_fingpt_retirement.py",
        "tests/research_web/test_fingpt_identity.py",
        "tests/research_web/test_fingpt_proxy.py",
    ),
    "app/research_web/multiuser/fingpt.py": (
        "tests/research_web/test_fingpt_identity.py",
        "tests/research_web/test_fingpt_proxy.py",
        "tests/research_web/test_fingpt_retirement.py",
    ),
    "app/research_web/multiuser/fingpt_config.py": (
        "tests/research_web/test_fingpt_identity.py",
        "tests/research_web/test_fingpt_proxy.py",
    ),
    "app/research_web/multiuser/watchlist_pit.py": (
        "tests/research_web/test_watchlist_pit.py",
        "tests/research_web/test_team_watchlists_and_groups.py",
        "tests/research_web/test_p1_production_e2e_journeys.py",
    ),
    "app/research_web/host_wiring.py": (
        "tests/research_web/test_automation_handoff.py",
        "tests/research_web/test_automation_service.py",
        "tests/research_web/test_datahub_daily_host.py",
        "tests/research_web/test_multiuser_gateway.py",
        "tests/research_web/test_report_phase3_automation_delivery.py",
        "tests/research_web/test_p1_production_e2e_journeys.py",
        "tests/research_web/test_rsi_real_data_and_account.py",
    ),
    "app/research_web/multiuser/team_handoff_routes.py": (
        "tests/research_web/test_multiuser_accounts.py",
        "tests/research_web/test_multiuser_security.py",
        "tests/research_web/test_p1_production_e2e_journeys.py",
    ),
    "app/research_web/multiuser/collaboration_policy.py": (
        "tests/research_web/test_multiuser_accounts.py",
        "tests/research_web/test_multiuser_governance_m2.py",
        "tests/research_web/test_multiuser_security.py",
        "tests/research_web/test_p1_production_e2e_journeys.py",
        "tests/research_web/test_shared_reports_r2d4.py",
        "tests/research_web/test_team_watchlists_and_groups.py",
    ),
    "app/research_web/runtime_telemetry.py": (
        "tests/research_web/test_api.py",
        "tests/research_web/test_datahub_catalog.py",
        "tests/research_web/test_local_store_integration.py",
        "tests/research_web/test_observability_type_contract.py",
        "tests/research_web/test_resident.py",
        "tests/research_web/test_static_delivery.py",
        "tests/research_web/test_strategy_workspace_v2.py",
    ),
    "app/research_web/analytics_routes.py": (
        "tests/research_web/test_event_api.py",
        "tests/research_web/test_p1_production_e2e_journeys.py",
    ),
    "app/research_web/delivery_center.py": (
        "tests/research_web/test_delivery_center.py",
        "tests/research_web/test_p1_production_e2e_journeys.py",
    ),
    "app/research_web/strategy_experiments.py": (
        "tests/research_web/test_strategy_workspace_v2.py",
        "tests/research_web/test_strategy_validation_api.py",
        "tests/research_web/test_report_workflow_external_harness.py",
        "tests/research_web/test_multiuser_gateway.py",
    ),
    "app/research_web/research_insights.py": (
        "tests/research_web/test_discovery_routes.py",
        "tests/research_web/test_research_insights.py",
        "tests/research_web/test_research_insights_phase2.py",
    ),
    "app/research_web/maintenance.py": (
        "tests/research_web/test_docker_release.py",
        "tests/research_web/test_protocol.py",
        "tests/research_web/test_release_maintenance.py",
        "tests/research_web/test_resident.py",
    ),
    "app/research_web/model_profiles.py": (
        "tests/research_web/test_model_profiles.py",
        "tests/research_web/test_model_connections.py",
        "tests/research_web/test_model_credentials.py",
        "tests/research_web/test_encrypted_model_credentials.py",
    ),
    "app/research_web/model_profile_registry.py": (
        "tests/research_web/test_model_profiles.py",
        "tests/research_web/test_model_connections.py",
    ),
    "app/research_web/model_credentials.py": (
        "tests/research_web/test_model_credentials.py",
        "tests/research_web/test_encrypted_model_credentials.py",
        "tests/research_web/test_model_profiles.py",
    ),
    "app/research_web/report_workflow_routes.py": (
        "tests/research_web/test_mcp_facade_datahub.py",
        "tests/research_web/test_report_delivery_links.py",
        "tests/research_web/test_report_external_agents_and_preview.py",
        "tests/research_web/test_report_phase1_sources.py",
        "tests/research_web/test_report_phase2_office_addin.py",
        "tests/research_web/test_report_phase3_automation_delivery.py",
        "tests/research_web/test_report_workflows.py",
        "tests/research_web/test_report_workflow_external_harness.py",
        "tests/research_web/test_report_workflow_integration.py",
    ),
    "app/research_web/calendar_sources.py": (
        "tests/research_web/test_calendar_insights.py",
        "tests/research_web/test_calendar_insights_phase2.py",
        "tests/research_web/test_market_daily_sources.py",
        "tests/research_web/test_market_dashboard_http_contract.py",
        "tests/research_web/test_market_financial_calendar.py",
        "tests/research_web/test_market_phase1_backend.py",
        "tests/research_web/test_market_phase2_backend.py",
    ),
    "app/research_web/report_rendering.py": (
        "tests/research_web/test_multiuser_runtime.py",
        "tests/research_web/test_report_rendering.py",
        "tests/research_web/test_report_weekly_rendering.py",
    ),
    "app/research_web/report_render_script.py": (
        "tests/research_web/test_report_rendering.py",
        "tests/research_web/test_report_weekly_historical_acceptance.py",
        "tests/research_web/test_report_weekly_rendering.py",
    ),
    "app/research_web/report_studio.py": (
        "tests/research_web/test_report_studio.py",
        "tests/research_web/test_report_workflows.py",
    ),
    "app/research_web/report_documents.py": (
        "tests/research_web/test_report_delivery_links.py",
        "tests/research_web/test_report_formats.py",
        "tests/research_web/test_report_weekly_rendering.py",
    ),
    "app/research_web/research_bots.py": (
        "tests/research_web/test_research_bots.py",
        "tests/research_web/test_automation_routes.py",
    ),
    "app/research_web/research_bot_models.py": (
        "tests/research_web/test_research_bots.py",
        "tests/research_web/test_automation_routes.py",
    ),
    "scripts/test_artifact_retention.py": (
        "tests/research_web/test_iteration_resources.py",
        "tests/research_web/test_test_artifact_retention.py",
    ),
    "scripts/documentation_center.py": (
        "tests/research_web/test_documentation_center.py",
        "tests/research_web/test_documentation.py",
    ),
    "scripts/documentation_markdown.py": (
        "tests/research_web/test_documentation_center.py",
        "tests/research_web/test_documentation.py",
    ),
    "scripts/documentation_ci_scope.py": ("tests/research_web/test_documentation_center.py",),
    "scripts/build_documentation_center.mjs": ("tests/research_web/test_documentation_center.py",),
    "scripts/build_research_web_api_atlas.mjs": ("tests/research_web/test_documentation.py",),
    "scripts/sync_all_contracts.py": (
        "tests/research_web/test_documentation_center.py",
        "tests/research_web/test_documentation.py",
    ),
    "scripts/lake_hot_backup.py": (
        "tests/research_web/test_local_store_integration.py",
        "tests/research_web/test_v2_lake_dq_and_readthrough.py",
        "tests/research_web/test_v2_track_d_skills_mcp_and_ops.py",
        "tests/research_web/test_v3_commercial_and_bond_lake.py",
    ),
    "app/research_web/multiuser/share_links.py": (
        "tests/research_web/test_team_watchlists_and_groups.py",
        "tests/research_web/test_wave6_multiuser_collab_sec.py",
    ),
    "app/research_web/multiuser/sso_oauth.py": (
        "tests/research_web/test_team_watchlists_and_groups.py",
        "tests/research_web/test_wave6_multiuser_collab_sec.py",
    ),
    "app/research_web/multiuser/webhook_notify.py": (
        "tests/research_web/test_wave6_multiuser_collab_sec.py",
    ),
    "app/research_web/ai_finops.py": (
        "tests/research_web/test_strategy_workspace_v2.py",
        "tests/research_web/test_wave6_live_platform_routes.py",
    ),
    "app/research_web/decision_attribution.py": (
        "tests/research_web/test_strategy_workspace_v2.py",
        "tests/research_web/test_wave6_live_platform_routes.py",
    ),
    "app/research_web/product_analytics.py": (
        "tests/research_web/test_automation_drafts.py",
        "tests/research_web/test_wave6_live_platform_routes.py",
    ),
    "app/research_web/ai_native_copilot.py": (
        "tests/research_web/test_automation_drafts.py",
        "tests/research_web/test_wave6_live_platform_routes.py",
    ),
    "app/research_web/domain_events.py": (
        "tests/research_web/test_gateway_security_shield.py",
        "tests/research_web/test_wave6_live_platform_routes.py",
    ),
    "app/research_web/task_backpressure.py": (
        "tests/research_web/test_gateway_security_shield.py",
        "tests/research_web/test_wave6_live_platform_routes.py",
    ),
    "app/research_web/llm_privacy_guard.py": (
        "tests/research_web/test_gateway_security_shield.py",
        "tests/research_web/test_wave6_live_platform_routes.py",
    ),
    "app/research_web/wave6_platform_routes.py": (
        "tests/research_web/test_wave6_live_platform_routes.py",
        "tests/research_web/test_api_parameter_docs.py",
        "tests/research_web/test_documentation_center.py",
    ),
    "app/research_web/deprecation_sunset.py": ("tests/research_web/test_wave6_legacy_sunset.py",),
    "app/research_web/static_delivery.py": (
        "tests/research_web/test_wave6_datahub_lake_speed.py",
        "tests/research_web/test_static_delivery.py",
    ),
    "scripts/deploy_prod.py": ("tests/research_web/test_wave6_insights_ops.py",),
    "scripts/check_legacy_sunset_guard.py": ("tests/research_web/test_wave6_legacy_sunset.py",),
    "scripts/check_dep_security_and_drift.py": ("tests/research_web/test_wave6_legacy_sunset.py",),
    "deploy/launchd/com.rwb.lake-hot-backup.plist.example": (
        "tests/research_web/test_wave6_insights_ops.py",
    ),
    "scripts/platform_handoff_verify.py": ("tests/research_web/test_gateway_security_shield.py",),
    "scripts/ui_perf_and_compat_smoke.mjs": ("tests/research_web/test_shell_assets.py",),
    "research_engine/knowledge/pdf_batch_intake.py": (
        "tests/research_web/test_research_wiki_v2.py",
    ),
    "scripts/verify_mcp_harness_pit_e2e.py": ("tests/research_web/test_mcp_harness_pit_tools.py",),
    "scripts/pit_lake_schedule.py": (
        "tests/research_web/test_v2_track_d_skills_mcp_and_ops.py",
        "tests/research_web/test_v3_commercial_and_bond_lake.py",
    ),
    "research_engine/knowledge/chart_spec_extractor.py": (
        "tests/research_web/test_track_c_p2_skills_frameworks_models.py",
    ),
    "research_engine/knowledge/xhs_auditor.py": (
        "tests/research_web/test_track_c_p2_skills_frameworks_models.py",
    ),
    "research_engine/knowledge/p0_l2_queue.py": (
        "tests/research_web/test_v3_feishu_ws_and_p0_queue.py",
    ),
    "scripts/feishu_personal_bot.py": ("tests/research_web/test_v3_feishu_ws_and_p0_queue.py",),
    "scripts/rsi_monthly_ingest.py": (
        "tests/research_web/test_rsi_gf_five_dim.py",
        "tests/research_web/test_rsi_gf_full_5dim_ingest.py",
        "tests/research_web/test_rsi_real_data_and_account.py",
        "tests/research_web/test_rsi_tech_indicators_ingest.py",
    ),
    "deploy/launchd/com.rwb.feishu-personal-bot.plist": (
        "tests/research_web/test_v3_feishu_ws_and_p0_queue.py",
    ),
}

DOMAIN_PREFIX_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "app/research_web/local_store/lake_reader/",
        (
            "test_local_store_",
            "test_static_delivery.py",
            "test_v2_lake_dq_and_readthrough.py",
            "test_datahub_warehouse.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
            "test_windows_fcntl_compat.py",
        ),
    ),
    (
        "app/research_web/local_store/ingest_parts/",
        (
            "test_local_store_",
            "test_static_delivery.py",
            "test_v2_lake_dq_and_readthrough.py",
            "test_datahub_warehouse.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
            "test_windows_fcntl_compat.py",
        ),
    ),
    (
        "app/research_web/local_store/storage_parts/",
        (
            "test_local_store_",
            "test_static_delivery.py",
            "test_v2_lake_dq_and_readthrough.py",
            "test_datahub_warehouse.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
            "test_windows_fcntl_compat.py",
        ),
    ),
    (
        "app/research_web/local_store/",
        (
            "test_local_store_",
            "test_static_delivery.py",
            "test_v2_lake_dq_and_readthrough.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
            "test_wave6_datahub_lake_speed.py",
            "test_windows_fcntl_compat.py",
        ),
    ),
    (
        "app/research_web/mcp_facade/",
        (
            "test_mcp_facade",
            "test_mcp_harness_pit_tools.py",
            "test_fingpt_v2_m1_mcp_and_skills.py",
            "test_fingpt_v3_m2_deep_research_and_mentions.py",
            "test_datahub_rsi_routes.py",
            "test_v2_lake_dq_and_readthrough.py",
            "test_v2_track_d_skills_mcp_and_ops.py",
            "test_mcp_skills_and_telemetry.py",
            "test_mcp_task_contracts.py",
            "test_protocol.py",
            "test_asset_history.py",
            "test_asset_loading.py",
            "test_asset_workspace.py",
            "test_local_reports_mount_m5.py",
            "test_local_store_integration.py",
            "test_multiuser_governance_m2.py",
            "test_multiuser_users_console.py",
            "test_external_sources.py",
            "test_fingpt_proxy.py",
            "test_gjresearch_phase1.py",
            "test_commodity_and_derivatives.py",
            "test_multiuser_runtime.py",
            "test_public_sources_phase2.py",
            "test_report_workflow_external_harness.py",
        ),
    ),
    (
        "app/research_web/event_timeline/",
        (
            "test_event_timeline",
            "test_event_api.py",
            "test_event_datahub_bridge.py",
            "test_calendar_insights",
            "test_market_daily_scores.py",
            "test_market_daily_sources.py",
            "test_market_dashboard_http_contract.py",
            "test_market_financial_calendar.py",
            "test_market_scoring_native_inputs.py",
            "test_model_provider_upgrade.py",
        ),
    ),
    (
        "app/research_web/event_studies/",
        (
            "test_event_studies",
            "test_event_api.py",
            "test_event_datahub_bridge.py",
            "test_market_scoring.py",
            "test_market_scoring_native_matrix.py",
            "test_market_scoring_native_temporal.py",
            "test_market_scoring_service.py",
        ),
    ),
    (
        "app/research_web/market_",
        (
            "test_market_",
            "test_local_store_acceptance.py",
            "test_local_store_integration.py",
            "test_global_market_indices.py",
            "test_ak_native_binding.py",
            "test_asset_history.py",
            "test_baostock_financial_integration.py",
            "test_cashflow_warehouse_integration.py",
            "test_datahub_akshare_semantics.py",
            "test_datahub_bea_archive.py",
            "test_datahub_financial_time_contract.py",
            "test_datahub_numeric_sources.py",
            "test_datahub_official_numeric.py",
            "test_datahub_planning.py",
            "test_datahub_storage_activity.py",
            "test_datahub_warehouse.py",
            "test_event_studies_forecast.py",
            "test_event_studies_index_description.py",
            "test_event_studies_scoring.py",
            "test_event_studies_service.py",
            "test_kapsarc_warehouse_integration.py",
            "test_nyfed_sofrai_reference.py",
            "test_reference_evidence.py",
            "test_research_snapshot_store.py",
            "test_research_warehouse_management.py",
            "test_spdr_warehouse_integration.py",
            "test_wgc_warehouse_integration.py",
            "test_p1_production_e2e_journeys.py",
        ),
    ),
    (
        "app/research_web/dossiers/",
        (
            "test_dossier",
            "test_logic_os_backend.py",
            "test_logic_os_phase2.py",
            "test_model_provider_upgrade.py",
        ),
    ),
    (
        "app/research_web/logic/storage_parts/",
        (
            "test_logic_os_backend.py",
            "test_logic_os_phase2.py",
            "test_discovery_routes.py",
            "test_frameworks.py",
            "test_dossiers.py",
            "test_report_phase1_sources.py",
            "test_report_phase3_automation_delivery.py",
            "test_v3_pit_cockpit_ui.py",
            "test_windows_fcntl_compat.py",
            "test_p1_production_e2e_journeys.py",
        ),
    ),
    (
        "app/research_web/logic/",
        (
            "test_logic_os_backend.py",
            "test_logic_os_phase2.py",
            "test_discovery_routes.py",
            "test_frameworks.py",
            "test_dossiers.py",
            "test_report_phase1_sources.py",
            "test_report_phase3_automation_delivery.py",
            "test_v3_pit_cockpit_ui.py",
            "test_windows_fcntl_compat.py",
            "test_p1_production_e2e_journeys.py",
        ),
    ),
    (
        "app/research_web/discovery/news_parts/",
        (
            "test_news_center.py",
            "test_discovery_routes.py",
            "test_rsi_real_m2a.py",
            "test_rsi_agy_harness_extract.py",
            "test_rsi_gf_pb_and_chunking.py",
        ),
    ),
    (
        "app/research_web/discovery/",
        (
            "test_discovery",
            "test_news_center.py",
            "test_hot_insights.py",
            "test_opinions.py",
            "test_research_insights_phase2.py",
            "test_fingpt_comparison.py",
            "test_research_bots.py",
            "test_scenario_review_regressions.py",
            "test_local_data_bridge.py",
            "test_rsi_real_m2a.py",
            "test_rsi_agy_harness_extract.py",
            "test_rsi_gf_pb_and_chunking.py",
        ),
    ),
    (
        "app/research_web/knowledge_backend/",
        ("test_weknora_", "test_fingpt_identity.py", "test_fingpt_m2_history_and_library.py"),
    ),
    (
        "app/research_web/harness_registry/",
        (
            "test_harness_registry.py",
            "test_fingpt_harness_m1.py",
            "test_fingpt_v2_m1_mcp_and_skills.py",
            "test_fingpt_v3_m3_dsh_reasoning.py",
            "test_report_external_agents_and_preview.py",
            "test_report_workflow_external_harness.py",
            "test_rsi_agy_harness_extract.py",
            "test_rsi_gf_pb_and_chunking.py",
            "test_rsi_institute.py",
        ),
    ),
    (
        "app/research_web/insights_parts/",
        (
            "test_discovery_routes.py",
            "test_research_insights.py",
            "test_research_insights_phase2.py",
        ),
    ),
    (
        "app/research_web/strategy_parts/",
        (
            "test_strategy_workspace_v2.py",
            "test_strategy_validation_api.py",
            "test_report_workflow_external_harness.py",
            "test_multiuser_gateway.py",
        ),
    ),
    (
        "app/research_web/fingpt_harness/export_parts/",
        (
            "test_fingpt_m3_exports.py",
            "test_fingpt_v2_m1_timeline.py",
            "test_fingpt_v2_m2_charts_and_notify.py",
            "test_fingpt_v3_m4_previews_and_charts_v2.py",
            "test_fingpt_harness_m1.py",
        ),
    ),
    (
        "app/research_web/fingpt_harness/event_parts/",
        (
            "test_fingpt_100_resilience_and_audit.py",
            "test_fingpt_harness_m1.py",
            "test_fingpt_m2_history_and_library.py",
            "test_fingpt_m2_workspace_and_notes.py",
            "test_fingpt_m3_exports.py",
            "test_fingpt_m3_linkages.py",
            "test_fingpt_v2_m1_mcp_and_skills.py",
            "test_fingpt_v2_m1_timeline.py",
            "test_fingpt_v2_m2_charts_and_notify.py",
            "test_fingpt_v2_m2_resume_and_notes.py",
            "test_fingpt_v2_m3_collaboration.py",
            "test_fingpt_v2_m3_cross_review.py",
            "test_fingpt_v3_m2_deep_research_and_mentions.py",
            "test_fingpt_v3_m3_dsh_reasoning.py",
            "test_fingpt_v3_m4_previews_and_charts_v2.py",
            "test_session_search.py",
        ),
    ),
    (
        "app/research_web/fingpt_harness/mentions_parts/",
        (
            "test_fingpt_v3_m2_deep_research_and_mentions.py",
            "test_wave6_be_splits_fingpt_rep.py",
        ),
    ),
    (
        "app/research_web/fingpt_harness/mcp_bridge_parts/",
        (
            "test_fingpt_v2_m1_mcp_and_skills.py",
            "test_fingpt_v3_m2_deep_research_and_mentions.py",
            "test_mcp_harness_pit_tools.py",
            "test_vibe_rsi600_mcp_tools.py",
            "test_vibe_batch1_integration.py",
            "test_wave6_be_splits_fingpt_rep.py",
        ),
    ),
    (
        "app/research_web/fingpt_harness/",
        (
            "test_fingpt_100_resilience_and_audit.py",
            "test_fingpt_harness_m1.py",
            "test_fingpt_m2_history_and_library.py",
            "test_fingpt_m2_workspace_and_notes.py",
            "test_fingpt_m3_exports.py",
            "test_fingpt_m3_linkages.py",
            "test_fingpt_v2_m1_mcp_and_skills.py",
            "test_fingpt_v2_m1_timeline.py",
            "test_fingpt_v2_m2_charts_and_notify.py",
            "test_fingpt_v2_m2_resume_and_notes.py",
            "test_fingpt_v2_m3_collaboration.py",
            "test_fingpt_v2_m3_cross_review.py",
            "test_fingpt_v3_m2_deep_research_and_mentions.py",
            "test_fingpt_v3_m3_dsh_reasoning.py",
            "test_datahub_rsi_routes.py",
            "test_fingpt_v3_m4_previews_and_charts_v2.py",
            "test_harness_registry.py",
            "test_fingpt_terminal.py",
            "test_session_search.py",
            "test_v2_lake_dq_and_readthrough.py",
            "test_vibe_batch1_integration.py",
            "test_vibe_rsi600_mcp_tools.py",
            "test_wave6_be_splits_fingpt_rep.py",
        ),
    ),
    ("deploy/weknora/", ("test_weknora_",)),
    (
        "app/research_web/report_workflows/route_parts/",
        (
            "test_report_",
            "test_mcp_facade_datahub.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
            "test_p1_production_e2e_journeys.py",
        ),
    ),
    (
        "app/research_web/report_workflows/office_parts/",
        (
            "test_report_phase2_office_addin.py",
            "test_report_workflows.py",
            "test_report_workflow_integration.py",
            "test_report_workflow_external_harness.py",
            "test_report_external_agents_and_preview.py",
            "test_report_delivery_links.py",
            "test_report_phase3_automation_delivery.py",
        ),
    ),
    (
        "app/research_web/report_workflows/draft_handoff_parts/",
        (
            "test_report_",
            "test_wave6_be_splits_fingpt_rep.py",
        ),
    ),
    (
        "app/research_web/report_workflows/external_harness_parts/",
        (
            "test_report_",
            "test_wave6_be_splits_fingpt_rep.py",
        ),
    ),
    (
        "app/research_web/report_workflows/",
        (
            "test_report_",
            "test_automation_schedule.py",
            "test_datahub_correction_registry.py",
            "test_datahub_wind_api.py",
            "test_datahub_wind_excel_weekly.py",
            "test_fingpt_m2_history_and_library.py",
            "test_fingpt_m3_linkages.py",
            "test_legacy_weekly_monitoring.py",
            "test_mcp_facade_datahub.py",
            "test_model_provider_upgrade.py",
            "test_trial_retirement.py",
            "test_wave6_be_splits_fingpt_rep.py",
            "test_weknora_report_citations.py",
            "test_p1_production_e2e_journeys.py",
        ),
    ),
    (
        "app/research_web/resources/",
        (
            "test_report_",
            "test_research_report",
            "test_bound_analysis.py",
            "test_discovery_tracking.py",
            "test_dossier_api.py",
            "test_dossiers.py",
            "test_fingpt_dsh_fusion.py",
            "test_fingpt_evidence_contract.py",
            "test_owned_company_policy.py",
            "test_owned_method_execution.py",
            "test_pack_owned_sources.py",
            "test_research_business_evidence.py",
            "test_research_calculations.py",
            "test_research_quality.py",
            "test_research_source_reading.py",
            "test_scenario_review_regressions.py",
            "test_scenario_review_round2.py",
            "test_source_capture_proof.py",
            "test_source_capture_store_interaction.py",
        ),
    ),
    ("app/research_web/specialists/", ("test_specialist",)),
    (
        "app/research_web/automation/service_parts/",
        (
            "test_automation_",
            "test_datahub_daily_host.py",
            "test_datahub_warehouse.py",
            "test_fingpt_m3_linkages.py",
            "test_fingpt_v2_m2_charts_and_notify.py",
            "test_report_phase3_automation_delivery.py",
            "test_report_workflow_integration.py",
            "test_research_bots.py",
            "test_api.py",
            "test_capabilities_admission.py",
            "test_discovery.py",
            "test_discovery_tracking.py",
            "test_dossier_scans.py",
            "test_market_phase1_backend.py",
            "test_market_phase2_backend.py",
            "test_multiuser_runtime.py",
            "test_resident_deploy.py",
            "test_store.py",
            "test_trial_retirement.py",
            "test_p1_production_e2e_journeys.py",
        ),
    ),
    (
        "app/research_web/automation/",
        (
            "test_automation_",
            "test_datahub_daily_host.py",
            "test_datahub_warehouse.py",
            "test_fingpt_m3_linkages.py",
            "test_fingpt_v2_m2_charts_and_notify.py",
            "test_report_phase3_automation_delivery.py",
            "test_report_workflow_integration.py",
            "test_research_bots.py",
            "test_api.py",
            "test_capabilities_admission.py",
            "test_discovery.py",
            "test_discovery_tracking.py",
            "test_dossier_scans.py",
            "test_market_phase1_backend.py",
            "test_market_phase2_backend.py",
            "test_multiuser_runtime.py",
            "test_resident_deploy.py",
            "test_store.py",
            "test_trial_retirement.py",
            "test_p1_production_e2e_journeys.py",
        ),
    ),
    (
        "app/research_web/frameworks/",
        (
            "test_frameworks.py",
            "test_fixture_credentials.py",
            "test_logic_os_backend.py",
            "test_logic_os_phase2.py",
            "test_track_c_p2_skills_frameworks_models.py",
        ),
    ),
    (
        "app/research_web/finboard/",
        (
            "test_phase3_productivity_loops.py",
            "test_track_c_p2_skills_frameworks_models.py",
        ),
    ),
    (
        "app/research_web/model_updater/",
        (
            "test_phase3_productivity_loops.py",
            "test_track_c_p2_skills_frameworks_models.py",
            "test_v3_feishu_ws_and_p0_queue.py",
        ),
    ),
    (
        "app/research_web/framework_evolution/",
        (
            "test_phase4_skills_frameworks_audit.py",
            "test_track_c_p2_skills_frameworks_models.py",
        ),
    ),
    (
        "app/research_web/quant_audit/",
        (
            "test_phase4_skills_frameworks_audit.py",
            "test_track_c_p2_skills_frameworks_models.py",
        ),
    ),
    (
        "templates/excel_models/",
        (
            "test_track_c_p2_skills_frameworks_models.py",
            "test_v3_feishu_ws_and_p0_queue.py",
        ),
    ),
    (
        "app/research_web/llm_wiki/",
        (
            "test_research_wiki_v2.py",
            "test_phase3_productivity_loops.py",
            "test_phase4_skills_frameworks_audit.py",
            "test_track_c_p2_skills_frameworks_models.py",
            "test_v3_feishu_ws_and_p0_queue.py",
        ),
    ),
    (
        "app/research_web/research_skills/",
        (
            "test_research_wiki_v2.py",
            "test_phase4_skills_frameworks_audit.py",
            "test_track_c_p2_skills_frameworks_models.py",
            "test_v2_track_d_skills_mcp_and_ops.py",
            "test_v3_feishu_ws_and_p0_queue.py",
        ),
    ),
    ("app/research_web/integrations/", ("test_integration_coordinator.py",)),
    (
        "app/research_web/local_integrations/verifier_parts/",
        (
            "test_local_integrations.py",
            "test_integration_coordinator.py",
            "test_runtime_endpoints.py",
            "test_api.py",
            "test_windows_fcntl_compat.py",
        ),
    ),
    (
        "app/research_web/local_integrations/",
        (
            "test_local_integrations.py",
            "test_integration_coordinator.py",
            "test_runtime_endpoints.py",
            "test_api.py",
            "test_windows_fcntl_compat.py",
        ),
    ),
    (
        "app/research_web/calendar_insights_parts/",
        (
            "test_calendar_insights.py",
            "test_calendar_insights_phase2.py",
            "test_wave6_insights_ops.py",
        ),
    ),
    (
        "app/research_web/hot_insights_parts/",
        (
            "test_hot_insights.py",
            "test_wave6_insights_ops.py",
        ),
    ),
    (
        "app/research_web/calendar_parts/",
        (
            "test_calendar_insights.py",
            "test_calendar_insights_phase2.py",
            "test_market_daily_sources.py",
            "test_market_dashboard_http_contract.py",
            "test_market_financial_calendar.py",
            "test_market_phase1_backend.py",
            "test_market_phase2_backend.py",
        ),
    ),
    (
        "app/research_web/pit_cockpit_parts/",
        (
            "test_v3_pit_cockpit_ui.py",
            "test_strategy_workspace_v2.py",
            "test_logic_os_phase2.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
            "test_documentation_center.py",
            "test_windows_fcntl_compat.py",
        ),
    ),
    ("app/research_web/p3_platform/", ("test_p3_knowledge_caps_cutover.py",)),
    (
        "app/research_web/research_rsi/",
        (
            "test_rsi_",
            "test_rsi600_",
            "test_vibe_live_data_bridge.py",
            "test_claw_projects.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
        ),
    ),
    (
        "app/research_web/rsi_autopilot/",
        (
            "test_agent_hud.py",
            "test_rsi600_autopilot.py",
            "test_rsi600_batch_a_integration.py",
            "test_rsi_institute.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
        ),
    ),
    (
        "app/research_web/rsi_today/",
        (
            "test_rsi600_today_command.py",
            "test_rsi600_batch_a_integration.py",
            "test_vibe_rsi600_mcp_tools.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
        ),
    ),
    (
        "app/research_web/rsi_strategy_studio/",
        (
            "test_rsi600_strategy_studio.py",
            "test_rsi600_batch_a_integration.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
        ),
    ),
    (
        "app/research_web/rsi_knowledge/",
        (
            "test_rsi600_knowledge_graph.py",
            "test_rsi600_batch_a_integration.py",
            "test_vibe_rsi600_mcp_tools.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
        ),
    ),
    (
        "app/research_web/rsi_deep_research/",
        (
            "test_rsi600_deep_research.py",
            "test_rsi600_batch_b_integration.py",
            "test_vibe_live_data_bridge.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
        ),
    ),
    (
        "app/research_web/rsi_portfolio/",
        (
            "test_rsi600_portfolio.py",
            "test_rsi600_batch_b_integration.py",
            "test_vibe_rsi600_mcp_tools.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
        ),
    ),
    (
        "app/research_web/rsi_personal_exam/",
        (
            "test_rsi600_personal_exam.py",
            "test_rsi600_batch_b_integration.py",
            "test_vibe_rsi600_mcp_tools.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
        ),
    ),
    (
        "app/research_web/rsi_matrix/",
        (
            "test_rsi600_matrix.py",
            "test_rsi600_batch_b_integration.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
        ),
    ),
    (
        "app/research_web/rsi_live_bridge/",
        (
            "test_vibe_live_data_bridge.py",
            "test_vibe_batch1_integration.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
        ),
    ),
    (
        "app/research_web/rsi_alphapurify/",
        (
            "test_vibe_alphapurify.py",
            "test_vibe_batch2_integration.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
        ),
    ),
    (
        "app/research_web/rsi_agent_hud/",
        (
            "test_agent_hud.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
        ),
    ),
    (
        "app/research_web/rsi_institute/",
        (
            "test_rsi_institute.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
        ),
    ),
    (
        "app/research_web/paperclip_embed/",
        (
            "test_paperclip_embed.py",
            "test_rwb_paperclip_mcp.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
        ),
    ),
    (
        "app/research_web/rsi_kline_annotator/",
        (
            "test_kline_annotator.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
        ),
    ),
    (
        "app/research_web/rsi_evolution_lab/",
        (
            "test_evolution_lab_pilot_a.py",
            "test_evolution_lab_pilot_b.py",
            "test_evolution_lab_routes.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
        ),
    ),
    (
        "app/research_web/rsi_shadow/",
        (
            "test_vibe_shadow.py",
            "test_vibe_batch2_integration.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
        ),
    ),
    (
        "app/research_web/vibe_workspace/",
        (
            "test_vibe_workspace.py",
            "test_vibe_batch1_integration.py",
            "test_api_parameter_docs.py",
            "test_documentation.py",
        ),
    ),
    (
        "research_engine/ingest/lake_store_parts/",
        (
            "test_mcp_harness_pit_tools.py",
            "test_rsi_phase2_multi_asset.py",
            "test_v2_lake_dq_and_readthrough.py",
            "test_v2_m3_pit_backfill_and_veto.py",
            "test_v3_commercial_and_bond_lake.py",
            "test_v3_pit_cockpit_ui.py",
        ),
    ),
    (
        "research_engine/ingest/multi_asset_parts/",
        (
            "test_mcp_harness_pit_tools.py",
            "test_rsi_phase2_multi_asset.py",
            "test_v2_lake_dq_and_readthrough.py",
            "test_v2_m3_pit_backfill_and_veto.py",
            "test_v3_commercial_and_bond_lake.py",
            "test_v3_pit_cockpit_ui.py",
        ),
    ),
    (
        "research_engine/ingest/",
        (
            "test_mcp_harness_pit_tools.py",
            "test_v2_lake_dq_and_readthrough.py",
            "test_v2_m3_pit_backfill_and_veto.py",
            "test_v3_commercial_and_bond_lake.py",
            "test_v3_pit_cockpit_ui.py",
        ),
    ),
    (
        "research_engine/attribution/",
        (
            "test_mcp_harness_pit_tools.py",
            "test_v2_lake_dq_and_readthrough.py",
            "test_v2_m3_pit_backfill_and_veto.py",
        ),
    ),
    (
        "research_engine/features/",
        (
            "test_mcp_harness_pit_tools.py",
            "test_v2_lake_dq_and_readthrough.py",
            "test_v2_m3_pit_backfill_and_veto.py",
        ),
    ),
    (
        "research_engine/quant/",
        (
            "test_mcp_harness_pit_tools.py",
            "test_v2_track_d_skills_mcp_and_ops.py",
        ),
    ),
    (
        "research_engine/frameworks/",
        (
            "test_mcp_harness_pit_tools.py",
            "test_v2_track_d_skills_mcp_and_ops.py",
        ),
    ),
    (
        "research_engine/backtest/",
        (
            "test_mcp_harness_pit_tools.py",
            "test_v2_track_d_skills_mcp_and_ops.py",
        ),
    ),
    (
        "research_engine/ops/",
        (
            "test_v2_track_d_skills_mcp_and_ops.py",
            "test_v3_feishu_ws_and_p0_queue.py",
        ),
    ),
    (
        "research_engine/knowledge/",
        (
            "test_track_c_p2_skills_frameworks_models.py",
            "test_v2_track_d_skills_mcp_and_ops.py",
            "test_v3_feishu_ws_and_p0_queue.py",
        ),
    ),
    (
        "research_engine/reporting/",
        ("test_v2_track_d_skills_mcp_and_ops.py",),
    ),
    (
        "research_engine/cli/",
        ("test_v2_track_d_skills_mcp_and_ops.py",),
    ),
    (
        "deploy/launchd/",
        ("test_v2_track_d_skills_mcp_and_ops.py",),
    ),
    ("docker/", ("test_docker_", "test_release_maintenance.py", "test_protocol.py")),
    ("integrations/weknora/", ("test_fingpt_",)),
    ("docs/manual/", ("test_documentation_center.py", "test_documentation.py")),
    (
        "outputs/research-web-architecture/",
        ("test_documentation_center.py", "test_documentation.py"),
    ),
)


@dataclass(frozen=True)
class ScopeDecision:
    mode: str
    lanes: tuple[str, ...]
    targeted_tests: list[str]
    unit_tests: list[str]
    run_js: bool
    run_editorial: bool
    fetch_fixtures: bool


def changed_pr_files(base: str, head: str) -> list[str]:
    if not all(re.fullmatch(r"[0-9a-f]{40}", sha) and sha != "0" * 40 for sha in (base, head)):
        return []
    try:
        # The workflow already checked out both trees and the refresh history.
        if os.environ.get("RWB_SCOPE_LOCAL") != "1":
            fetch = subprocess.run(
                [
                    "git",
                    "-c",
                    "gc.auto=0",
                    "-c",
                    "maintenance.auto=false",
                    "fetch",
                    "--no-tags",
                    "--no-write-fetch-head",
                    "--no-auto-maintenance",
                    "--depth=1",
                    "origin",
                    base,
                    head,
                ],
                capture_output=True,
                check=False,
            )
            if fetch.returncode != 0:
                log.warning("ci_scope_git_fetch_failed returncode=%s", fetch.returncode)
                return []
        diff = subprocess.run(
            ["git", "diff", "--name-status", "--no-renames", "-z", base, head],
            capture_output=True,
            check=False,
        )
        if diff.returncode != 0:
            log.warning("ci_scope_git_diff_failed returncode=%s", diff.returncode)
            return []
        if not diff.stdout.endswith(b"\0"):
            return []
        fields = diff.stdout[:-1].decode("utf-8").split("\0")
        if len(fields) % 2 or any(status not in {"A", "M"} for status in fields[::2]):
            return []
        return fields[1::2]
    except (OSError, UnicodeError) as exc:
        log.warning("ci_scope_git_diff_unavailable error=%s", exc)
        return []


def is_supporting_doc(name: str) -> bool:
    if name.startswith("docs/manual/"):
        return False
    if name.endswith(".md") and (
        name.startswith(("docs/", ".ai/reports/", ".agents/skills/", ".claude/"))
        or name
        in {
            "README.md",
            "LICENSE.md",
            "CONTRIBUTING.md",
            "CODE_OF_CONDUCT.md",
            "SECURITY.md",
            "CLA.md",
            "scripts/README.md",
        }
    ):
        return True
    if name in {
        "LICENSE",
        "docs/documentation-governance.json",
        "docs/architecture/research-web/readme-review.json",
        "docs/architecture/research-web/visual-review.json",
    }:
        return True
    return name.startswith("docs/architecture/research-web/diagrams/") and name.endswith(".json")


def is_js_only_file(name: str) -> bool:
    if name.startswith("app/research_web/ui/"):
        return not name.endswith((".py", ".css"))
    if name.startswith("services/ai_news/") and not name.endswith(".py"):
        return True
    if not (name.startswith("tests/javascript/") and name.endswith(".test.mjs")):
        return False
    if name in GOVERNANCE_JS_TESTS:
        return False
    return (
        name.startswith("tests/javascript/research_web")
        or name in CONSTRAINTS_JS_TESTS
        or name in CHECKS_EXPLICIT_JS_TESTS
    )


def _match_domain_prefix(name: str, full_modules: Sequence[str]) -> list[str]:
    matched: list[str] = []
    for prefix, patterns in DOMAIN_PREFIX_PATTERNS:
        if name.startswith(prefix):
            for module in full_modules:
                basename = Path(module).name
                if any(basename.startswith(pat) or basename == pat for pat in patterns):
                    matched.append(module)
            return matched
    return matched


def _full_decision() -> ScopeDecision:
    return ScopeDecision(
        mode="full",
        lanes=FULL_LANES,
        targeted_tests=[],
        unit_tests=list(FULL_UNIT_TESTS),
        run_js=True,
        run_editorial=True,
        fetch_fixtures=True,
    )


def classify_scope(
    paths: Sequence[str],
    event: str,
    root: Path = Path("."),
) -> ScopeDecision:
    if event != "pull_request" or not paths or any(not name for name in paths):
        return _full_decision()

    if all(is_supporting_doc(name) for name in paths):
        return ScopeDecision(
            mode="docs_only",
            lanes=(),
            targeted_tests=[],
            unit_tests=[],
            run_js=False,
            run_editorial=False,
            fetch_fixtures=False,
        )

    if any(name in FULL_FORCE_PATHS or name.startswith(FULL_FORCE_PREFIXES) for name in paths):
        return _full_decision()

    non_doc_paths = [name for name in paths if not is_supporting_doc(name)]
    if non_doc_paths and all(is_js_only_file(name) for name in non_doc_paths):
        return ScopeDecision(
            mode="js_only",
            lanes=FULL_LANES[:1],
            targeted_tests=[],
            unit_tests=[],
            run_js=True,
            run_editorial=True,
            fetch_fixtures=False,
        )

    try:
        full_modules = load_selectors(root)
    except (OSError, ValueError) as exc:
        log.warning("ci_scope_full_modules_unavailable error=%s", exc)
        return _full_decision()

    full_set = set(full_modules)
    unit_set = set(FULL_UNIT_TESTS)
    selected_web: set[str] = set()
    selected_unit: set[str] = set()
    run_js = False
    run_editorial = False

    for name in non_doc_paths:
        if not (root / name).is_file():
            return _full_decision()
        if CSS_PATH.fullmatch(name):
            run_js = True
            selected_web.add("tests/research_web/test_static_delivery.py")
            continue
        if name.startswith(UI_FRONTEND_SRC_PREFIX) and not name.endswith(".py"):
            run_js = True
            selected_web.add("tests/research_web/test_shell_assets.py")
            selected_web.add("tests/research_web/test_static_delivery.py")
            continue
        if is_js_only_file(name):
            run_js = True
            if name.startswith("services/ai_news/"):
                run_editorial = True
            continue
        if name in EXACT_SCOPED_MODULES:
            selected_web.update(EXACT_SCOPED_MODULES[name])
            if name.startswith("app/research_web/"):
                run_js = True
            if name in {
                "app/research_web/fingpt_retirement.py",
                "app/research_web/multiuser/fingpt.py",
                "app/research_web/multiuser/fingpt_config.py",
            }:
                selected_unit.add("tests/unit/test_fingpt_legacy_cutover.py")
            if name == "research_engine/knowledge/pdf_batch_intake.py":
                selected_unit.add("tests/unit/test_pdf_batch_intake.py")
            if name in {
                "research_engine/knowledge/chart_spec_extractor.py",
                "research_engine/knowledge/xhs_auditor.py",
            }:
                selected_unit.add("tests/unit/test_track_c_p2_chart_specs_and_xhs_audit.py")
            if name == "scripts/sync_all_contracts.py":
                selected_unit.add("tests/unit/test_ci_scope.py")
            continue
        if TEST_PATH.fullmatch(name) and name in full_set:
            selected_web.add(name)
            continue
        if UNIT_TEST_PATH.fullmatch(name) and name in unit_set:
            selected_unit.add(name)
            continue
        domain_matches = _match_domain_prefix(name, full_modules)
        if domain_matches:
            selected_web.update(domain_matches)
            if name.startswith(("app/research_web/llm_wiki/", "app/research_web/research_skills/")):
                selected_unit.add("tests/unit/test_pdf_batch_intake.py")
                selected_unit.add("tests/unit/test_track_c_p2_chart_specs_and_xhs_audit.py")
            if name.startswith(
                (
                    "research_engine/features/",
                    "research_engine/quant/",
                    "research_engine/frameworks/",
                    "research_engine/backtest/",
                    "research_engine/ops/",
                    "research_engine/knowledge/",
                    "research_engine/reporting/",
                    "research_engine/cli/",
                )
            ):
                selected_unit.add("tests/unit/test_v2_track_d_quant_and_frameworks.py")
                selected_unit.add("tests/unit/test_v3_alpha_regime_and_decay.py")
            if name.startswith("app/research_web/"):
                run_js = True
            if name.startswith("app/research_web/discovery/"):
                run_editorial = True
            continue
        return _full_decision()

    if (not selected_web and not selected_unit) or len(selected_web) > MAX_SCOPED_MODULES:
        return _full_decision()
    if any(not (root / mod).is_file() for mod in (*selected_web, *selected_unit)):
        return _full_decision()

    sorted_web = sorted(selected_web)
    sorted_unit = sorted(selected_unit)
    fetch_fixtures = bool(FIXTURE_COMMIT_MODULES & selected_web)
    return ScopeDecision(
        mode="scoped",
        lanes=FULL_LANES[:1],
        targeted_tests=sorted_web,
        unit_tests=sorted_unit,
        run_js=run_js,
        run_editorial=run_editorial,
        fetch_fixtures=fetch_fixtures,
    )


def _write_github_output(decision: ScopeDecision, output_path: Path) -> None:
    payload = asdict(decision)
    with output_path.open("a", encoding="utf-8") as handle:
        handle.write(f"mode={decision.mode}\n")
        handle.write(f"lanes={json.dumps(list(decision.lanes), separators=(',', ':'))}\n")
        handle.write(
            f"targeted_tests={json.dumps(payload['targeted_tests'], separators=(',', ':'))}\n"
        )
        handle.write(f"unit_tests={json.dumps(payload['unit_tests'], separators=(',', ':'))}\n")
        handle.write(f"run_js={str(decision.run_js).lower()}\n")
        handle.write(f"run_editorial={str(decision.run_editorial).lower()}\n")
        handle.write(f"fetch_fixtures={str(decision.fetch_fixtures).lower()}\n")


def _write_selectors_from_env(env_var: str) -> int:
    try:
        raw = os.environ[env_var]
        selectors = json.loads(raw)
        if not isinstance(selectors, list):
            raise TypeError(f"{env_var} must be a JSON list")
        for item in selectors:
            if not isinstance(item, str) or not (
                TEST_PATH.fullmatch(item) or UNIT_TEST_PATH.fullmatch(item)
            ):
                raise ValueError(f"Invalid selector: {item!r}")
            if not Path(item).is_file():
                raise ValueError(f"Missing selector file: {item}")
        if selectors:
            print("\n".join(selectors))
        return 0
    except (KeyError, ValueError, TypeError) as exc:
        log.error("ci_selectors_invalid env_var=%s error=%s", env_var, exc)
        return 1


def local_changed_files(base_ref: str = "HEAD", root: Path = Path(".")) -> list[str]:
    """Return changed tracked files against `base_ref` for fast local verification planning."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "diff", "--name-only", base_ref],
            check=True,
            capture_output=True,
            text=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        log.warning("ci_scope_local_diff_failed base=%s error=%s", base_ref, exc)
        return []
    return [line.strip() for line in proc.stdout.splitlines() if line.strip()]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--write-github-output", action="store_true")
    group.add_argument("--write-selectors", action="store_true")
    group.add_argument("--write-unit-selectors", action="store_true")
    group.add_argument(
        "--local-diff",
        action="store_true",
        help="Print JSON scope decision for local git diff against --base.",
    )
    parser.add_argument("--base", default="HEAD", help="Git ref for --local-diff (default: HEAD)")
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    args = parser.parse_args(argv)

    if args.write_selectors:
        return _write_selectors_from_env("RWB_CI_TARGETED_TESTS")
    if args.write_unit_selectors:
        return _write_selectors_from_env("RWB_CI_UNIT_TESTS")
    if args.local_diff:
        files = local_changed_files(args.base, root=args.repo_root)
        decision = classify_scope(files, "pull_request", root=args.repo_root)
        payload = asdict(decision)
        payload["changed_files"] = files
        print(json.dumps(payload, indent=2, ensure_ascii=False))
        return 0

    event = os.environ.get("GITHUB_EVENT_NAME", "")
    files = (
        changed_pr_files(os.environ.get("BASE_SHA", ""), os.environ.get("HEAD_SHA", ""))
        if event == "pull_request"
        else []
    )
    decision = classify_scope(files, event, root=args.repo_root)
    print(
        f"Research Web verification mode: {decision.mode} "
        f"(lanes={list(decision.lanes)}, web={len(decision.targeted_tests)}, unit={len(decision.unit_tests)})"
    )
    output_env = os.environ.get("GITHUB_OUTPUT")
    if not output_env:
        log.error("ci_scope_missing_github_output")
        return 1
    _write_github_output(decision, Path(output_env))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
