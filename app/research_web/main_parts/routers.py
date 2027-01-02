"""Router assembly helper for ``app.research_web.main``."""

from __future__ import annotations

from fastapi import FastAPI

from ..ai_news_routes import router as ai_news_router
from ..aihot_routes import router as aihot_router
from ..analytics_routes import router as analytics_router
from ..analytics_scores import router as analytics_scores_router
from ..architecture_topology import router as architecture_topology_router
from ..asset_research import router as asset_research_router
from ..asset_routes import router as asset_router
from ..automation.routes import router as automation_router
from ..capabilities.routes import router as capabilities_router
from ..claw_routes import router as claw_router
from ..datahub.execution_routes import router as datahub_execution_router
from ..datahub.governance_routes import router as datahub_governance_router
from ..datahub.onboarding_routes import router as datahub_onboarding_router
from ..datahub.routes import router as datahub_router
from ..datahub.rsi_routes import router as datahub_rsi_router
from ..delivery_center import router as delivery_center_router
from ..discovery.routes import router as discovery_router
from ..documentation import router as documentation_router
from ..dossier_signal_routes import router as dossier_signal_router
from ..dossiers.routes import router as dossiers_router
from ..event_datahub_bridge import router as event_sources_router
from ..event_studies.routes import router as event_studies_router
from ..event_timeline.routes import router as events_router
from ..fingpt_harness.export_routes import router as fingpt_harness_export_router
from ..fingpt_harness.linkage_routes import router as fingpt_harness_linkage_router
from ..fingpt_harness.mcp_bridge import router as local_mcp_harness_router
from ..fingpt_harness.routes import router as fingpt_harness_router
from ..frameworks.routes import router as frameworks_router
from ..harness_registry.routes import router as harness_registry_router
from ..hot_routes import private_router as hot_private_router
from ..hot_routes import router as hot_router
from ..integrations.routes import router as integrations_router
from ..knowledge_backend.routes import router as knowledge_router
from ..local_integrations.routes import router as local_integrations_router
from ..local_store.routes import router as local_store_router
from ..logic.routes import router as logic_router
from ..market_routes import router as market_router
from ..market_scoring.routes import router as market_scores_router
from ..mcp_facade.pit_routes import router as pit_read_router
from ..mcp_registry.routes import router as mcp_registry_router
from ..mcp_runtime.routes import router as mcp_runtime_router
from ..operations import router as operations_router
from ..p3_platform.routes import router as p3_platform_router
from ..paperclip_embed.routes import router as paperclip_embed_router
from ..paperclip_embed.rwb_mcp import router as paperclip_rwb_mcp_router
from ..pit_cockpit_routes import router as pit_cockpit_router
from ..plugin_routes import router as plugin_router
from ..plugins.runtime_restart import router as plugin_runtime_router
from ..portfolio_decisions.routes import router as portfolio_decisions_router
from ..project_task_routes import router as project_task_router
from ..report_routes import router as report_router
from ..report_workflow_routes import router as report_workflow_router
from ..research_bots import router as research_bots_router
from ..research_draft_routes import router as research_draft_router
from ..rsi_agent_hud.routes import router as rsi_agent_hud_router
from ..rsi_alphapurify.routes import router as rsi_alphapurify_router
from ..rsi_autopilot.routes import router as rsi_autopilot_router
from ..rsi_deep_research.routes import router as rsi_deep_research_router
from ..rsi_evolution_lab.routes import router as rsi_evolution_lab_router
from ..rsi_institute.routes import router as rsi_institute_router
from ..rsi_kline_annotator.routes import router as rsi_kline_annotator_router
from ..rsi_knowledge.routes import router as rsi_knowledge_router
from ..rsi_live_bridge.routes import router as rsi_live_bridge_router
from ..rsi_matrix.routes import router as rsi_matrix_router
from ..rsi_personal_exam.routes import router as rsi_personal_exam_router
from ..rsi_portfolio.routes import router as rsi_portfolio_router
from ..rsi_shadow.routes import router as rsi_shadow_router
from ..rsi_strategy_studio.routes import router as rsi_strategy_studio_router
from ..rsi_today.routes import router as rsi_today_router
from ..specialists.routes import router as specialists_router
from ..strategy_experiments import router as strategy_experiments_router
from ..strategy_validation.routes import router as strategy_validation_router
from ..vibe_workspace.routes import router as vibe_workspace_router
from ..wave6_platform_routes import router as wave6_platform_router
from ..workbench import router as workbench_router


def register_routers(app: FastAPI, *, service_only: bool = False) -> None:
    """Mount all Research Web domain and platform APIRouters in canonical precedence order."""
    app.include_router(aihot_router)
    app.include_router(ai_news_router)
    app.include_router(datahub_router)
    app.include_router(datahub_execution_router)
    app.include_router(datahub_governance_router)
    app.include_router(datahub_onboarding_router)
    app.include_router(datahub_rsi_router)
    app.include_router(delivery_center_router)
    app.include_router(local_store_router)
    app.include_router(knowledge_router)
    app.include_router(dossier_signal_router)
    app.include_router(dossiers_router)
    app.include_router(events_router)
    app.include_router(event_sources_router)
    app.include_router(event_studies_router)
    app.include_router(analytics_scores_router)
    app.include_router(analytics_router)
    app.include_router(market_scores_router)
    app.include_router(asset_router)
    app.include_router(asset_research_router)
    app.include_router(market_router)
    app.include_router(pit_cockpit_router)
    app.include_router(pit_read_router)
    app.include_router(discovery_router)
    app.include_router(capabilities_router)
    app.include_router(specialists_router)
    app.include_router(plugin_router)
    app.include_router(plugin_runtime_router)
    app.include_router(documentation_router)
    app.include_router(frameworks_router)
    app.include_router(logic_router)
    app.include_router(hot_router)
    app.include_router(hot_private_router)
    app.include_router(local_integrations_router)
    app.include_router(integrations_router)
    app.include_router(mcp_registry_router)
    app.include_router(mcp_runtime_router)
    app.include_router(automation_router)
    app.include_router(research_bots_router)
    app.include_router(claw_router)
    app.include_router(project_task_router)
    app.include_router(research_draft_router)
    app.include_router(rsi_autopilot_router)
    app.include_router(rsi_today_router)
    app.include_router(rsi_strategy_studio_router)
    app.include_router(rsi_knowledge_router)
    app.include_router(rsi_deep_research_router)
    app.include_router(rsi_portfolio_router)
    app.include_router(rsi_personal_exam_router)
    app.include_router(rsi_matrix_router)
    app.include_router(rsi_live_bridge_router)
    app.include_router(rsi_alphapurify_router)
    app.include_router(rsi_evolution_lab_router)
    app.include_router(rsi_agent_hud_router)
    app.include_router(rsi_institute_router)
    app.include_router(paperclip_embed_router)
    app.include_router(paperclip_rwb_mcp_router)
    app.include_router(rsi_kline_annotator_router)
    app.include_router(rsi_shadow_router)
    app.include_router(vibe_workspace_router)
    app.include_router(workbench_router)
    app.include_router(operations_router)
    app.include_router(architecture_topology_router)
    app.include_router(p3_platform_router)
    app.include_router(wave6_platform_router)
    app.include_router(portfolio_decisions_router)
    app.include_router(strategy_validation_router)
    app.include_router(strategy_experiments_router)
    app.include_router(harness_registry_router)
    app.include_router(fingpt_harness_router)
    app.include_router(fingpt_harness_export_router)
    app.include_router(fingpt_harness_linkage_router)
    if not service_only:
        app.include_router(local_mcp_harness_router)
    app.include_router(report_workflow_router)
    # Legacy report-project paths remain readable, but the versioned Workflow
    # runtime owns overlapping /report-runs paths.
    app.include_router(report_router)
