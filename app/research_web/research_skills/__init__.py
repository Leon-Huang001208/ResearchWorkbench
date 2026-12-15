"""Vertical research skills refactored onto ResearchWorkbench DataHub and research-wiki contracts."""

from __future__ import annotations

from importlib import import_module
from typing import Any

from .kb_classify import (
    ClassificationResult,
    LeafRouteDecision,
    classify_research_text,
    infer_change_route,
    route_atom_to_leaf_nodes,
)
from .meeting_minutes_intake import (
    MeetingMinutesRecord,
    MeetingQaItem,
    ingest_meeting_minutes_to_intake,
    parse_meeting_minutes,
)
from .mineru_pdf_intake import (
    PdfExtractionResult,
    classify_pdf_value_tier,
    clean_extracted_text,
    compute_file_sha256,
    extract_pdf_local,
    write_pdf_provenance_card,
)

_LAZY_EXPORTS: dict[str, tuple[str, str]] = {
    "AnnouncementFilterResult": (".announcements_lhb", "AnnouncementFilterResult"),
    "LhbSummary": (".announcements_lhb", "LhbSummary"),
    "analyze_lhb_from_unified_store": (".announcements_lhb", "analyze_lhb_from_unified_store"),
    "analyze_lhb_rows": (".announcements_lhb", "analyze_lhb_rows"),
    "filter_announcements_from_unified_store": (
        ".announcements_lhb",
        "filter_announcements_from_unified_store",
    ),
    "filter_important_announcements": (".announcements_lhb", "filter_important_announcements"),
    "INVESTMENT_MASTERS": (".investment_masters", "INVESTMENT_MASTERS"),
    "MasterEvaluation": (".investment_masters", "MasterEvaluation"),
    "evaluate_masters_from_unified_store": (
        ".investment_masters",
        "evaluate_masters_from_unified_store",
    ),
    "evaluate_with_investment_masters": (".investment_masters", "evaluate_with_investment_masters"),
    "WyckoffEvent": (".wyckoff", "WyckoffEvent"),
    "detect_wyckoff_events": (".wyckoff", "detect_wyckoff_events"),
    "detect_wyckoff_from_unified_store": (".wyckoff", "detect_wyckoff_from_unified_store"),
    "LakePitHealth": (".unified_store_adapter", "LakePitHealth"),
    "UnifiedStoreAdapter": (".unified_store_adapter", "UnifiedStoreAdapter"),
    "WikiContextHit": (".unified_store_adapter", "WikiContextHit"),
    "normalize_a_share_symbol": (".unified_store_adapter", "normalize_a_share_symbol"),
    "CAPABILITY_REGISTRATION_MANIFEST": (".report_skills", "CAPABILITY_REGISTRATION_MANIFEST"),
    "REPORT_SKILL_REGISTRY": (".report_skills", "REPORT_SKILL_REGISTRY"),
    "ReportSection": (".report_skills", "ReportSection"),
    "ReportSkillSpec": (".report_skills", "ReportSkillSpec"),
    "StructuredResearchReport": (".report_skills", "StructuredResearchReport"),
    "generate_earnings_comment_report": (".report_skills", "generate_earnings_comment_report"),
    "generate_etf_index_report": (".report_skills", "generate_etf_index_report"),
    "generate_fund_six_module_report": (".report_skills", "generate_fund_six_module_report"),
    "reopen_report_skill": (".report_skills", "reopen_report_skill"),
    "generate_report_skill": (".report_skills", "generate_report_skill"),
    "generate_stock_review_report": (".report_skills", "generate_stock_review_report"),
    "list_report_skills": (".report_skills", "list_report_skills"),
    "FeishuBotIntakeAdapter": (".intake_pipeline", "FeishuBotIntakeAdapter"),
    "HotFolderIntakePipeline": (".intake_pipeline", "HotFolderIntakePipeline"),
    "IntakeBatchReport": (".intake_pipeline", "IntakeBatchReport"),
    "IntakeFileReceipt": (".intake_pipeline", "IntakeFileReceipt"),
    "WeChatExportAdapter": (".intake_pipeline", "WeChatExportAdapter"),
    "bot_integration_readiness": (".intake_pipeline", "bot_integration_readiness"),
    "is_noise_text": (".intake_pipeline", "is_noise_text"),
    "watch_hot_folder": (".intake_pipeline", "watch_hot_folder"),
}


def __getattr__(name: str) -> Any:
    if name in _LAZY_EXPORTS:
        module_name, attr_name = _LAZY_EXPORTS[name]
        mod = import_module(module_name, __name__)
        return getattr(mod, attr_name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "CAPABILITY_REGISTRATION_MANIFEST",
    "INVESTMENT_MASTERS",
    "REPORT_SKILL_REGISTRY",
    "AnnouncementFilterResult",
    "ClassificationResult",
    "FeishuBotIntakeAdapter",
    "HotFolderIntakePipeline",
    "IntakeBatchReport",
    "IntakeFileReceipt",
    "LakePitHealth",
    "LeafRouteDecision",
    "LhbSummary",
    "MasterEvaluation",
    "MeetingMinutesRecord",
    "MeetingQaItem",
    "PdfExtractionResult",
    "ReportSection",
    "ReportSkillSpec",
    "StructuredResearchReport",
    "UnifiedStoreAdapter",
    "WeChatExportAdapter",
    "WikiContextHit",
    "WyckoffEvent",
    "analyze_lhb_from_unified_store",
    "analyze_lhb_rows",
    "bot_integration_readiness",
    "classify_pdf_value_tier",
    "classify_research_text",
    "clean_extracted_text",
    "compute_file_sha256",
    "detect_wyckoff_events",
    "detect_wyckoff_from_unified_store",
    "evaluate_masters_from_unified_store",
    "evaluate_with_investment_masters",
    "extract_pdf_local",
    "filter_announcements_from_unified_store",
    "filter_important_announcements",
    "generate_earnings_comment_report",
    "generate_etf_index_report",
    "generate_fund_six_module_report",
    "generate_report_skill",
    "generate_stock_review_report",
    "infer_change_route",
    "ingest_meeting_minutes_to_intake",
    "is_noise_text",
    "list_report_skills",
    "normalize_a_share_symbol",
    "parse_meeting_minutes",
    "reopen_report_skill",
    "route_atom_to_leaf_nodes",
    "watch_hot_folder",
    "write_pdf_provenance_card",
]
