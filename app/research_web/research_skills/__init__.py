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
    "analyze_lhb_rows": (".announcements_lhb", "analyze_lhb_rows"),
    "filter_important_announcements": (".announcements_lhb", "filter_important_announcements"),
    "INVESTMENT_MASTERS": (".investment_masters", "INVESTMENT_MASTERS"),
    "MasterEvaluation": (".investment_masters", "MasterEvaluation"),
    "evaluate_with_investment_masters": (".investment_masters", "evaluate_with_investment_masters"),
    "WyckoffEvent": (".wyckoff", "WyckoffEvent"),
    "detect_wyckoff_events": (".wyckoff", "detect_wyckoff_events"),
}


def __getattr__(name: str) -> Any:
    if name in _LAZY_EXPORTS:
        module_name, attr_name = _LAZY_EXPORTS[name]
        mod = import_module(module_name, __name__)
        return getattr(mod, attr_name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "INVESTMENT_MASTERS",
    "AnnouncementFilterResult",
    "ClassificationResult",
    "LeafRouteDecision",
    "LhbSummary",
    "MasterEvaluation",
    "MeetingMinutesRecord",
    "MeetingQaItem",
    "PdfExtractionResult",
    "WyckoffEvent",
    "analyze_lhb_rows",
    "classify_pdf_value_tier",
    "classify_research_text",
    "clean_extracted_text",
    "compute_file_sha256",
    "detect_wyckoff_events",
    "evaluate_with_investment_masters",
    "extract_pdf_local",
    "filter_important_announcements",
    "infer_change_route",
    "ingest_meeting_minutes_to_intake",
    "parse_meeting_minutes",
    "route_atom_to_leaf_nodes",
    "write_pdf_provenance_card",
]
