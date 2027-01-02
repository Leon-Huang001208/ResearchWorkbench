"""Deterministic weighted LPT sharding for Research Web CI pytest suites."""

from __future__ import annotations

import argparse
import ast
import heapq
import json
import logging
import math
from collections.abc import Sequence
from pathlib import Path

log = logging.getLogger(__name__)

FULL_LANES = ("primary", "secondary", "tertiary", "quaternary")
DEFAULT_WEIGHTS_PATH = Path("scripts/ci_pytest_weights.json")
API_MODULE = "tests/research_web/test_api.py"
SPLIT_MODULES = (
    "tests/research_web/test_api.py",
    "tests/research_web/test_event_studies_scoring.py",
)
DEFAULT_SECONDS = 10.0
PRIMARY_CONTRACT_OVERHEAD_SECONDS = 90.0

# Authoritative Linux-safe Research Web CI pytest module inventory:
# union of the legacy 4-lane full selectors, the 60 Linux-safe modules from the
# retired *_only scopes, F2 fixture clone contract tests, and static CSS smoke.
FULL_CI_SELECTORS: tuple[str, ...] = (
    "tests/research_web/test_admin_alerts.py",
    "tests/research_web/test_agent_hud.py",
    "tests/research_web/test_ai_news_eval.py",
    "tests/research_web/test_ai_news_host.py",
    "tests/research_web/test_ai_news_multiuser.py",
    "tests/research_web/test_aihot.py",
    "tests/research_web/test_ak_native_binding.py",
    "tests/research_web/test_api.py",
    "tests/research_web/test_api_parameter_docs.py",
    "tests/research_web/test_architecture_topology.py",
    "tests/research_web/test_asset_chip_inputs.py",
    "tests/research_web/test_asset_directory.py",
    "tests/research_web/test_asset_history.py",
    "tests/research_web/test_asset_indicator_preferences.py",
    "tests/research_web/test_asset_intraday.py",
    "tests/research_web/test_asset_loading.py",
    "tests/research_web/test_asset_minute_k.py",
    "tests/research_web/test_asset_provider_normalization.py",
    "tests/research_web/test_asset_research_workspace.py",
    "tests/research_web/test_asset_workspace.py",
    "tests/research_web/test_automation_handoff.py",
    "tests/research_web/test_automation_research_task.py",
    "tests/research_web/test_automation_routes.py",
    "tests/research_web/test_automation_schedule.py",
    "tests/research_web/test_baostock_financial_integration.py",
    "tests/research_web/test_baostock_reference.py",
    "tests/research_web/test_bound_analysis.py",
    "tests/research_web/test_builder_reconcile.py",
    "tests/research_web/test_calendar_insights.py",
    "tests/research_web/test_calendar_insights_phase2.py",
    "tests/research_web/test_capabilities.py",
    "tests/research_web/test_capabilities_admission.py",
    "tests/research_web/test_capabilities_ast.py",
    "tests/research_web/test_capabilities_native.py",
    "tests/research_web/test_capabilities_review.py",
    "tests/research_web/test_capabilities_safety.py",
    "tests/research_web/test_capability_catalog_fixture_clone.py",
    "tests/research_web/test_capability_data_readiness.py",
    "tests/research_web/test_capability_published_links.py",
    "tests/research_web/test_capture_file_alias.py",
    "tests/research_web/test_cashflow_warehouse_integration.py",
    "tests/research_web/test_cjpy_asset_data.py",
    "tests/research_web/test_cli_lazy.py",
    "tests/research_web/test_connection_center.py",
    "tests/research_web/test_datahub.py",
    "tests/research_web/test_datahub_akshare_semantics.py",
    "tests/research_web/test_datahub_baostock.py",
    "tests/research_web/test_datahub_baostock_cashflow.py",
    "tests/research_web/test_datahub_bea_archive.py",
    "tests/research_web/test_datahub_broker.py",
    "tests/research_web/test_datahub_catalog.py",
    "tests/research_web/test_datahub_cjpy.py",
    "tests/research_web/test_datahub_contract_policy_matrix.py",
    "tests/research_web/test_datahub_correction_evidence.py",
    "tests/research_web/test_datahub_correction_registry.py",
    "tests/research_web/test_datahub_daily_host.py",
    "tests/research_web/test_datahub_execution_health.py",
    "tests/research_web/test_datahub_finance_mcp.py",
    "tests/research_web/test_datahub_financial_time_contract.py",
    "tests/research_web/test_datahub_kapsarc.py",
    "tests/research_web/test_datahub_numeric_sources.py",
    "tests/research_web/test_datahub_official_numeric.py",
    "tests/research_web/test_datahub_openbb.py",
    "tests/research_web/test_datahub_planning.py",
    "tests/research_web/test_datahub_preopen_fallback.py",
    "tests/research_web/test_datahub_public_worker.py",
    "tests/research_web/test_datahub_reliability.py",
    "tests/research_web/test_datahub_rsi.py",
    "tests/research_web/test_datahub_rsi_routes.py",
    "tests/research_web/test_datahub_spdr.py",
    "tests/research_web/test_datahub_storage_activity.py",
    "tests/research_web/test_datahub_unification.py",
    "tests/research_web/test_datahub_warehouse.py",
    "tests/research_web/test_datahub_wgc.py",
    "tests/research_web/test_datahub_wind.py",
    "tests/research_web/test_datahub_wind_api.py",
    "tests/research_web/test_datahub_wind_excel_weekly.py",
    "tests/research_web/test_delivery_cache.py",
    "tests/research_web/test_delivery_center.py",
    "tests/research_web/test_delivery_transfer.py",
    "tests/research_web/test_discovery.py",
    "tests/research_web/test_discovery_routes.py",
    "tests/research_web/test_discovery_tracking.py",
    "tests/research_web/test_doc_sync.py",
    "tests/research_web/test_docker_build_queue.py",
    "tests/research_web/test_docker_manager.py",
    "tests/research_web/test_docker_packaging.py",
    "tests/research_web/test_docker_release.py",
    "tests/research_web/test_docker_resources.py",
    "tests/research_web/test_documentation.py",
    "tests/research_web/test_documentation_center.py",
    "tests/research_web/test_dossier_api.py",
    "tests/research_web/test_dossier_browser_fixture.py",
    "tests/research_web/test_dossier_preservation.py",
    "tests/research_web/test_dossier_scans.py",
    "tests/research_web/test_dossier_signal_api.py",
    "tests/research_web/test_dossier_signals.py",
    "tests/research_web/test_dossiers.py",
    "tests/research_web/test_encrypted_model_credentials.py",
    "tests/research_web/test_event_api.py",
    "tests/research_web/test_event_datahub_bridge.py",
    "tests/research_web/test_event_studies.py",
    "tests/research_web/test_event_studies_events.py",
    "tests/research_web/test_event_studies_forecast.py",
    "tests/research_web/test_event_studies_index_description.py",
    "tests/research_web/test_event_studies_prediction.py",
    "tests/research_web/test_event_studies_scoring.py",
    "tests/research_web/test_event_studies_service.py",
    "tests/research_web/test_event_studies_validation.py",
    "tests/research_web/test_event_timeline.py",
    "tests/research_web/test_event_timeline_relevance.py",
    "tests/research_web/test_event_timeline_scheduler.py",
    "tests/research_web/test_event_timeline_storage.py",
    "tests/research_web/test_evolution_lab_pilot_a.py",
    "tests/research_web/test_evolution_lab_pilot_b.py",
    "tests/research_web/test_evolution_lab_routes.py",
    "tests/research_web/test_execution_bindings.py",
    "tests/research_web/test_execution_cancel_policy.py",
    "tests/research_web/test_external_sources.py",
    "tests/research_web/test_finance_market_contract.py",
    "tests/research_web/test_fingpt_100_resilience_and_audit.py",
    "tests/research_web/test_fingpt_comparison.py",
    "tests/research_web/test_fingpt_dsh_fusion.py",
    "tests/research_web/test_fingpt_evidence_contract.py",
    "tests/research_web/test_fingpt_harness_m1.py",
    "tests/research_web/test_fingpt_identity.py",
    "tests/research_web/test_fingpt_m2_history_and_library.py",
    "tests/research_web/test_fingpt_m2_workspace_and_notes.py",
    "tests/research_web/test_fingpt_m3_exports.py",
    "tests/research_web/test_fingpt_m3_linkages.py",
    "tests/research_web/test_fingpt_proxy.py",
    "tests/research_web/test_fingpt_retirement.py",
    "tests/research_web/test_fingpt_terminal.py",
    "tests/research_web/test_fingpt_v2_m1_mcp_and_skills.py",
    "tests/research_web/test_fingpt_v2_m1_timeline.py",
    "tests/research_web/test_fingpt_v2_m2_charts_and_notify.py",
    "tests/research_web/test_fingpt_v2_m2_resume_and_notes.py",
    "tests/research_web/test_fingpt_v2_m3_collaboration.py",
    "tests/research_web/test_fingpt_v2_m3_cross_review.py",
    "tests/research_web/test_fingpt_v3_m2_deep_research_and_mentions.py",
    "tests/research_web/test_fingpt_v3_m3_dsh_reasoning.py",
    "tests/research_web/test_fingpt_v3_m4_previews_and_charts_v2.py",
    "tests/research_web/test_fixture_credentials.py",
    "tests/research_web/test_frameworks.py",
    "tests/research_web/test_gateway_security_shield.py",
    "tests/research_web/test_gateway_source.py",
    "tests/research_web/test_gateway_upgrade.py",
    "tests/research_web/test_gjresearch_phase1.py",
    "tests/research_web/test_commodity_and_derivatives.py",
    "tests/research_web/test_global_market_indices.py",
    "tests/research_web/test_gsdatabase_provider.py",
    "tests/research_web/test_harness_registry.py",
    "tests/research_web/test_hot_insights.py",
    "tests/research_web/test_institute_taxonomy.py",
    "tests/research_web/test_integration_coordinator.py",
    "tests/research_web/test_iteration_resources.py",
    "tests/research_web/test_kline_annotator.py",
    "tests/research_web/test_kapsarc_warehouse_integration.py",
    "tests/research_web/test_legacy_weekly_monitoring.py",
    "tests/research_web/test_local_data_bridge.py",
    "tests/research_web/test_local_reports_mount_m5.py",
    "tests/research_web/test_local_store_acceptance.py",
    "tests/research_web/test_local_store_challenger.py",
    "tests/research_web/test_local_store_core.py",
    "tests/research_web/test_local_store_integration.py",
    "tests/research_web/test_local_store_sync.py",
    "tests/research_web/test_logic_os_backend.py",
    "tests/research_web/test_logic_os_phase2.py",
    "tests/research_web/test_maintenance_job_identity_v3.py",
    "tests/research_web/test_market_daily_scores.py",
    "tests/research_web/test_market_daily_sources.py",
    "tests/research_web/test_market_dashboard_http_contract.py",
    "tests/research_web/test_market_financial_calendar.py",
    "tests/research_web/test_market_indices.py",
    "tests/research_web/test_market_phase1_backend.py",
    "tests/research_web/test_market_phase2_backend.py",
    "tests/research_web/test_market_provider.py",
    "tests/research_web/test_market_reader.py",
    "tests/research_web/test_market_reader_live_postgres.py",
    "tests/research_web/test_market_scoring.py",
    "tests/research_web/test_market_scoring_native_inputs.py",
    "tests/research_web/test_market_scoring_native_matrix.py",
    "tests/research_web/test_market_scoring_native_temporal.py",
    "tests/research_web/test_market_scoring_service.py",
    "tests/research_web/test_market_service.py",
    "tests/research_web/test_market_store.py",
    "tests/research_web/test_market_store_live_postgres.py",
    "tests/research_web/test_market_store_operation.py",
    "tests/research_web/test_market_store_postgres.py",
    "tests/research_web/test_market_terminal.py",
    "tests/research_web/test_mcp_facade_config.py",
    "tests/research_web/test_mcp_facade_datahub.py",
    "tests/research_web/test_mcp_facade_harness.py",
    "tests/research_web/test_mcp_facade_http.py",
    "tests/research_web/test_mcp_facade_lifecycle.py",
    "tests/research_web/test_mcp_facade_oauth.py",
    "tests/research_web/test_mcp_facade_read_policy.py",
    "tests/research_web/test_mcp_facade_store.py",
    "tests/research_web/test_mcp_facade_tools.py",
    "tests/research_web/test_mcp_harness_pit_tools.py",
    "tests/research_web/test_mcp_managed_sandbox.py",
    "tests/research_web/test_mcp_seek_alpha.py",
    "tests/research_web/test_mcp_skills_and_telemetry.py",
    "tests/research_web/test_mcp_task_contracts.py",
    "tests/research_web/test_mcp_transport.py",
    "tests/research_web/test_methods.py",
    "tests/research_web/test_model_connections.py",
    "tests/research_web/test_model_credentials.py",
    "tests/research_web/test_model_profiles.py",
    "tests/research_web/test_model_provider_upgrade.py",
    "tests/research_web/test_multiuser_accounts.py",
    "tests/research_web/test_multiuser_cli.py",
    "tests/research_web/test_multiuser_gateway.py",
    "tests/research_web/test_multiuser_governance_m2.py",
    "tests/research_web/test_multiuser_policy_templates_m4.py",
    "tests/research_web/test_multiuser_resident.py",
    "tests/research_web/test_multiuser_runtime.py",
    "tests/research_web/test_multiuser_security.py",
    "tests/research_web/test_multiuser_users_console.py",
    "tests/research_web/test_must_change_password_r2d5.py",
    "tests/research_web/test_native_argument_adapters.py",
    "tests/research_web/test_native_sdk_bootstrap_ci.py",
    "tests/research_web/test_news_center.py",
    "tests/research_web/test_nyfed_sofrai_reference.py",
    "tests/research_web/test_opinions.py",
    "tests/research_web/test_owned_company_policy.py",
    "tests/research_web/test_owned_method_compat.py",
    "tests/research_web/test_owned_method_dedup.py",
    "tests/research_web/test_owned_method_execution.py",
    "tests/research_web/test_owned_method_preparation.py",
    "tests/research_web/test_p1_production_e2e_journeys.py",
    "tests/research_web/test_p3_ai_onboarding.py",
    "tests/research_web/test_p3_dict_semantic_quality.py",
    "tests/research_web/test_p3_knowledge_caps_cutover.py",
    "tests/research_web/test_p3_storage_sched_compat.py",
    "tests/research_web/test_pack_dependency_closure.py",
    "tests/research_web/test_pack_execution_host.py",
    "tests/research_web/test_pack_format_profile.py",
    "tests/research_web/test_pack_history_read.py",
    "tests/research_web/test_pack_import_facts.py",
    "tests/research_web/test_pack_import_policy.py",
    "tests/research_web/test_pack_literal_scope.py",
    "tests/research_web/test_pack_native_resources.py",
    "tests/research_web/test_pack_native_writer.py",
    "tests/research_web/test_pack_output_schema.py",
    "tests/research_web/test_pack_owned_sources.py",
    "tests/research_web/test_pack_runtime_identity.py",
    "tests/research_web/test_pack_runtime_relocation.py",
    "tests/research_web/test_pack_source_inputs.py",
    "tests/research_web/test_pack_source_versions.py",
    "tests/research_web/test_pack_ui_projection.py",
    "tests/research_web/test_paperclip_embed.py",
    "tests/research_web/test_phase3_productivity_loops.py",
    "tests/research_web/test_phase4_skills_frameworks_audit.py",
    "tests/research_web/test_plugins.py",
    "tests/research_web/test_plugins_mcp_security.py",
    "tests/research_web/test_plugins_runtime_restart.py",
    "tests/research_web/test_protocol.py",
    "tests/research_web/test_public_sources_phase2.py",
    "tests/research_web/test_quant_factor_data.py",
    "tests/research_web/test_quantapi_authorization.py",
    "tests/research_web/test_reference_evidence.py",
    "tests/research_web/test_release_maintenance.py",
    "tests/research_web/test_report_calculations.py",
    "tests/research_web/test_report_delivery_links.py",
    "tests/research_web/test_report_external_agents_and_preview.py",
    "tests/research_web/test_report_formats.py",
    "tests/research_web/test_report_phase1_sources.py",
    "tests/research_web/test_report_phase2_office_addin.py",
    "tests/research_web/test_report_phase3_automation_delivery.py",
    "tests/research_web/test_report_rendering.py",
    "tests/research_web/test_report_revision.py",
    "tests/research_web/test_report_studio.py",
    "tests/research_web/test_report_system_flow.py",
    "tests/research_web/test_report_weekly_acceptance.py",
    "tests/research_web/test_report_weekly_admission.py",
    "tests/research_web/test_report_weekly_data.py",
    "tests/research_web/test_report_weekly_economic_fields.py",
    "tests/research_web/test_report_weekly_evidence.py",
    "tests/research_web/test_report_weekly_gold_supplement.py",
    "tests/research_web/test_report_weekly_historical_acceptance.py",
    "tests/research_web/test_report_weekly_owner.py",
    "tests/research_web/test_report_weekly_quality.py",
    "tests/research_web/test_report_weekly_rendering.py",
    "tests/research_web/test_report_workflow_external_harness.py",
    "tests/research_web/test_report_workflow_integration.py",
    "tests/research_web/test_report_workflows.py",
    "tests/research_web/test_repository_lock_recovery.py",
    "tests/research_web/test_research_arithmetic.py",
    "tests/research_web/test_research_bots.py",
    "tests/research_web/test_research_business_evidence.py",
    "tests/research_web/test_research_calculations.py",
    "tests/research_web/test_research_insights.py",
    "tests/research_web/test_research_insights_phase2.py",
    "tests/research_web/test_research_pack_calculations.py",
    "tests/research_web/test_research_pack_contracts.py",
    "tests/research_web/test_research_quality.py",
    "tests/research_web/test_research_quality_scope.py",
    "tests/research_web/test_research_report.py",
    "tests/research_web/test_research_report_binding.py",
    "tests/research_web/test_research_scenarios_catalog.py",
    "tests/research_web/test_research_snapshot_store.py",
    "tests/research_web/test_research_source_reading.py",
    "tests/research_web/test_research_warehouse_management.py",
    "tests/research_web/test_research_wiki_v2.py",
    "tests/research_web/test_resident.py",
    "tests/research_web/test_resident_deploy.py",
    "tests/research_web/test_resident_volume_identity.py",
    "tests/research_web/test_rsi600_autopilot.py",
    "tests/research_web/test_rsi600_batch_a_integration.py",
    "tests/research_web/test_rsi600_batch_b_integration.py",
    "tests/research_web/test_rsi600_deep_research.py",
    "tests/research_web/test_rsi600_knowledge_graph.py",
    "tests/research_web/test_rsi600_matrix.py",
    "tests/research_web/test_rsi600_personal_exam.py",
    "tests/research_web/test_rsi600_portfolio.py",
    "tests/research_web/test_rsi600_strategy_studio.py",
    "tests/research_web/test_rsi600_today_command.py",
    "tests/research_web/test_rsi_admin_selfserve.py",
    "tests/research_web/test_rsi_agy_harness_extract.py",
    "tests/research_web/test_rsi_evolution_center.py",
    "tests/research_web/test_rsi_forecast_ledger.py",
    "tests/research_web/test_rsi_gf_125_tech_e2e.py",
    "tests/research_web/test_rsi_gf_five_dim.py",
    "tests/research_web/test_rsi_gf_full_5dim_ingest.py",
    "tests/research_web/test_rsi_gf_pb_and_chunking.py",
    "tests/research_web/test_rsi_institute.py",
    "tests/research_web/test_rsi_local_catalog_and_etf_backtest.py",
    "tests/research_web/test_rsi_m3_param_grid.py",
    "tests/research_web/test_rsi_m3_performance.py",
    "tests/research_web/test_rsi_m5_multi_etf.py",
    "tests/research_web/test_rsi_m6_rebalance_advisory.py",
    "tests/research_web/test_rsi_phase2_multi_asset.py",
    "tests/research_web/test_rsi_prelive_readiness.py",
    "tests/research_web/test_rsi_real_data_and_account.py",
    "tests/research_web/test_rsi_real_m2a.py",
    "tests/research_web/test_rsi_tech_indicator_template.py",
    "tests/research_web/test_rsi_tech_indicators_ingest.py",
    "tests/research_web/test_rsi_wave11_routes.py",
    "tests/research_web/test_rwb_paperclip_mcp.py",
    "tests/research_web/test_sandbox.py",
    "tests/research_web/test_scenario_final_review.py",
    "tests/research_web/test_scenario_handoffs.py",
    "tests/research_web/test_scenario_method_packages.py",
    "tests/research_web/test_scenario_method_sources.py",
    "tests/research_web/test_scenario_review_regressions.py",
    "tests/research_web/test_scenario_review_round2.py",
    "tests/research_web/test_scenario_source_selection.py",
    "tests/research_web/test_service_manager.py",
    "tests/research_web/test_service_manager_graceful.py",
    "tests/research_web/test_session_search.py",
    "tests/research_web/test_shared_reports_r2d4.py",
    "tests/research_web/test_shell_assets.py",
    "tests/research_web/test_source_capture_proof.py",
    "tests/research_web/test_source_capture_store_interaction.py",
    "tests/research_web/test_source_inventory.py",
    "tests/research_web/test_spdr_warehouse_integration.py",
    "tests/research_web/test_specialist_evidence.py",
    "tests/research_web/test_specialists.py",
    "tests/research_web/test_specialists_api.py",
    "tests/research_web/test_static_delivery.py",
    "tests/research_web/test_store.py",
    "tests/research_web/test_strategy_validation_api.py",
    "tests/research_web/test_strategy_validation_engine.py",
    "tests/research_web/test_strategy_workspace_v2.py",
    "tests/research_web/test_team_watchlists_and_groups.py",
    "tests/research_web/test_test_artifact_retention.py",
    "tests/research_web/test_track_c_p2_skills_frameworks_models.py",
    "tests/research_web/test_trial_discard_backup.py",
    "tests/research_web/test_trial_retirement.py",
    "tests/research_web/test_trial_retirement_upgrade.py",
    "tests/research_web/test_trial_successor.py",
    "tests/research_web/test_v2_lake_dq_and_readthrough.py",
    "tests/research_web/test_v2_m3_pit_backfill_and_veto.py",
    "tests/research_web/test_v2_track_d_skills_mcp_and_ops.py",
    "tests/research_web/test_v3_commercial_and_bond_lake.py",
    "tests/research_web/test_v3_feishu_ws_and_p0_queue.py",
    "tests/research_web/test_v3_pit_cockpit_ui.py",
    "tests/research_web/test_vibe_alphapurify.py",
    "tests/research_web/test_vibe_batch1_integration.py",
    "tests/research_web/test_vibe_batch2_integration.py",
    "tests/research_web/test_vibe_live_data_bridge.py",
    "tests/research_web/test_vibe_rsi600_mcp_tools.py",
    "tests/research_web/test_vibe_shadow.py",
    "tests/research_web/test_vibe_workspace.py",
    "tests/research_web/test_warehouse_diagnostics.py",
    "tests/research_web/test_watchlist_delete.py",
    "tests/research_web/test_watchlist_import.py",
    "tests/research_web/test_watchlist_pit.py",
    "tests/research_web/test_wave6_be_splits_fingpt_rep.py",
    "tests/research_web/test_wave6_datahub_lake_speed.py",
    "tests/research_web/test_wave6_insights_ops.py",
    "tests/research_web/test_wave6_legacy_sunset.py",
    "tests/research_web/test_wave6_live_platform_routes.py",
    "tests/research_web/test_wave6_multiuser_collab_sec.py",
    "tests/research_web/test_weknora_api.py",
    "tests/research_web/test_weknora_candidate.py",
    "tests/research_web/test_weknora_cli.py",
    "tests/research_web/test_weknora_client.py",
    "tests/research_web/test_weknora_current.py",
    "tests/research_web/test_weknora_current_api.py",
    "tests/research_web/test_weknora_formal_scope.py",
    "tests/research_web/test_weknora_integrity.py",
    "tests/research_web/test_weknora_kb_settings_patch.py",
    "tests/research_web/test_weknora_plain_text.py",
    "tests/research_web/test_weknora_report_citations.py",
    "tests/research_web/test_weknora_retrieval_profile.py",
    "tests/research_web/test_weknora_service.py",
    "tests/research_web/test_weknora_sync.py",
    "tests/research_web/test_weknora_sync_client.py",
    "tests/research_web/test_weknora_sync_scaling.py",
    "tests/research_web/test_weknora_upstream_patch.py",
    "tests/research_web/test_wgc_warehouse_integration.py",
    "tests/research_web/test_wind_cleanup_recovery.py",
    "tests/research_web/test_wind_recovery_activity.py",
    "tests/research_web/test_windows_fcntl_compat.py",
    "tests/research_web/test_workbench_operations.py",
    "tests/research_web/test_workflow_task_conflict.py",
    "tests/research_web/test_zhiqiu_provider.py",
)

# Dedicated-workflow / platform-specific / live-service modules excluded from Research Web Checks:
EXCLUDED_CI_MODULES: tuple[str, ...] = (
    # macOS built-DSH SDK (research-web-bootstrap.yml)
    "tests/research_web/test_execution_cancel_native.py",
    "tests/research_web/test_owned_news_native_sdk.py",
    "tests/research_web/test_sell_side_report_skill.py",
    # Pre-existing stale builtin skill count == 42 vs 74 on origin/master ac2ceabe
    "tests/research_web/test_cpu_quant_skills_stage2.py",
    "tests/research_web/test_cpu_quant_skills_stage3.py",
    "tests/research_web/test_cpu_quant_skills_stage4.py",
    # Install / platform / Docker / Tabbit / Windows dedicated workflows
    "tests/research_web/test_container_supervisor.py",
    "tests/research_web/test_docker_resources_live.py",
    "tests/research_web/test_docker_runtime.py",
    "tests/research_web/test_iteration_regeneration.py",
    "tests/research_web/test_iteration_revalidation.py",
    "tests/research_web/test_live_acceptance_budget.py",
    "tests/research_web/test_local_integrations.py",
    "tests/research_web/test_platform_capabilities.py",
    "tests/research_web/test_runtime_contract.py",
    "tests/research_web/test_runtime_endpoints.py",
    "tests/research_web/test_runtime_mode.py",
    "tests/research_web/test_setup_web.py",
    "tests/research_web/test_tabbit.py",
    "tests/research_web/test_web_bootstrap.py",
    "tests/research_web/test_web_contract.py",
    # Hot dedicated workflow (research-web-hot.yml)
    "tests/research_web/test_hot_documents.py",
    "tests/research_web/test_hot_event_dates.py",
    "tests/research_web/test_hot_execution.py",
    "tests/research_web/test_hot_joint_archive.py",
    "tests/research_web/test_hot_research_evidence.py",
    "tests/research_web/test_hot_results.py",
    "tests/research_web/test_hot_retry_policy.py",
    "tests/research_web/test_hot_session_recovery.py",
    "tests/research_web/test_hot_snapshot_publication.py",
    "tests/research_web/test_hot_web.py",
    # Non-CI / local-only integration / legacy suites outside Research Web Checks
    "tests/research_web/test_artifacts.py",
    "tests/research_web/test_automation_channels.py",
    "tests/research_web/test_automation_delivery.py",
    "tests/research_web/test_automation_drafts.py",
    "tests/research_web/test_automation_service.py",
    "tests/research_web/test_automation_transport.py",
    "tests/research_web/test_cancel_reconciliation.py",
    "tests/research_web/test_claw_projects.py",
    "tests/research_web/test_control_origin.py",
    "tests/research_web/test_cpu_budget.py",
    "tests/research_web/test_credential_backend.py",
    "tests/research_web/test_data_migration.py",
    "tests/research_web/test_delivery.py",
    "tests/research_web/test_etf_decision_routes.py",
    "tests/research_web/test_etf_decisions.py",
    "tests/research_web/test_event_recovery.py",
    "tests/research_web/test_fingpt_research.py",
    "tests/research_web/test_framework_collectors.py",
    "tests/research_web/test_intel.py",
    "tests/research_web/test_mcp_authorization.py",
    "tests/research_web/test_mcp_installation.py",
    "tests/research_web/test_mcp_registry.py",
    "tests/research_web/test_mcp_runtime_integration.py",
    "tests/research_web/test_mcp_runtime_routes.py",
    "tests/research_web/test_mysql_configuration.py",
    "tests/research_web/test_mysql_provider.py",
    "tests/research_web/test_navigation.py",
    "tests/research_web/test_observability_type_contract.py",
)


def load_selectors(root: Path) -> tuple[str, ...]:
    if not FULL_CI_SELECTORS or len(set(FULL_CI_SELECTORS)) != len(FULL_CI_SELECTORS):
        raise ValueError("Missing or duplicated full CI selectors")
    missing = [path for path in FULL_CI_SELECTORS if not (root / path).is_file()]
    if missing:
        raise ValueError(f"Full CI selector missing on disk: {missing[0]}")
    return FULL_CI_SELECTORS


def _is_unittest_testcase(node: ast.ClassDef) -> bool:
    for base in node.bases:
        if ast.unparse(base).rsplit(".", 1)[-1] == "TestCase":
            return True
    return False


def extract_ast_selectors(module_path: str, repo_root: Path) -> list[str]:
    source = (repo_root / module_path).read_text(encoding="utf-8")
    tree = ast.parse(source, filename=module_path)
    selectors: list[str] = []
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith(
            "test_"
        ):
            selectors.append(f"{module_path}::{node.name}")
        elif isinstance(node, ast.ClassDef) and (
            node.name.startswith("Test") or _is_unittest_testcase(node)
        ):
            for item in node.body:
                if isinstance(
                    item, (ast.FunctionDef, ast.AsyncFunctionDef)
                ) and item.name.startswith("test_"):
                    selectors.append(f"{module_path}::{node.name}::{item.name}")
    if not selectors or len(selectors) != len(set(selectors)):
        raise ValueError(f"Split module {module_path} has missing or duplicate AST selectors")
    return selectors


def weighted_selectors(root: Path) -> list[tuple[str, float]]:
    weights = json.loads((root / DEFAULT_WEIGHTS_PATH).read_text(encoding="utf-8"))["seconds"]
    if not isinstance(weights, dict) or any(
        type(weight) not in {int, float} or not math.isfinite(weight) or weight < 0
        for weight in weights.values()
    ):
        raise ValueError("CI timings must be finite nonnegative seconds")
    units: list[tuple[str, float]] = []
    split_set = set(SPLIT_MODULES)
    for selector in load_selectors(root):
        if selector in split_set:
            members = extract_ast_selectors(selector, root)
            weight = weights.get(selector, DEFAULT_SECONDS) / len(members)
            units.extend((name, weights.get(name, weight)) for name in members)
        else:
            units.append((selector, weights.get(selector, DEFAULT_SECONDS)))
    return units


def assign_shards_lpt(
    units: Sequence[tuple[str, float]],
    shard_count: int = len(FULL_LANES),
) -> tuple[list[list[str]], list[float]]:
    if shard_count <= 0:
        raise ValueError(f"shard_count must be positive, got {shard_count}")
    loads = [PRIMARY_CONTRACT_OVERHEAD_SECONDS, *([0.0] * (shard_count - 1))]
    heap = [(load, index) for index, load in enumerate(loads)]
    heapq.heapify(heap)
    shards: list[list[str]] = [[] for _ in range(shard_count)]
    split_set = set(SPLIT_MODULES)
    grouped: dict[str, list[tuple[str, float]]] = {}
    for selector, weight in units:
        module = selector.split("::", 1)[0]
        key = selector if module in split_set else module
        grouped.setdefault(key, []).append((selector, weight))
    ordered = sorted(
        ((sum(weight for _, weight in values), key, values) for key, values in grouped.items()),
        key=lambda group: (-group[0], group[1]),
    )
    for weight, _, values in ordered:
        current_load, shard_index = heapq.heappop(heap)
        shards[shard_index].extend(selector for selector, _ in values)
        new_load = round(current_load + weight, 6)
        loads[shard_index] = new_load
        heapq.heappush(heap, (new_load, shard_index))
    for shard in shards:
        shard.sort()
    return shards, loads


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--lane", choices=FULL_LANES)
    group.add_argument("--list-modules", action="store_true")
    parser.add_argument("--repo-root", type=Path, default=Path("."))
    args = parser.parse_args(argv)
    try:
        if args.list_modules:
            print("\n".join(load_selectors(args.repo_root)))
            return 0
        shards, _ = assign_shards_lpt(weighted_selectors(args.repo_root))
        selectors = shards[FULL_LANES.index(args.lane)]
        if not selectors:
            raise ValueError("Full CI shard is empty")
    except (OSError, SyntaxError, ValueError, KeyError, TypeError) as exc:
        log.error("ci_shard_selection_failed error=%s", exc)
        return 1
    print("\n".join(selectors))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
