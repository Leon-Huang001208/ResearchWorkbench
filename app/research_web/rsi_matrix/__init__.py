"""600-Question RSI Traceability Matrix & Honest Live Runtime Self-Audit.

Provides deterministic Q1–Q600 catalog parsing (with graceful embedded fallback
for minimal wheel installs), read-only tenant-scoped runtime module/DB auditing,
and FastAPI routes under ``/api/research/rsi-matrix``.
"""

from __future__ import annotations

from .audit_runner import (
    HONEST_BOUNDARY_DISCLOSURES,
    WORKDISK_EXPECTED_ROOT,
    query_rsi600_questions,
    run_live_rsi600_audit,
)
from .catalog import (
    DEFAULT_RSI_DOC_REL_PATH,
    PILLAR_BY_ID,
    PILLARS,
    CatalogLoadResult,
    PillarSpec,
    QuestionEntry,
    load_rsi600_catalog,
    map_question_to_pillar,
    resolve_rsi_doc_path,
)
from .routes import router

__all__ = [
    "DEFAULT_RSI_DOC_REL_PATH",
    "HONEST_BOUNDARY_DISCLOSURES",
    "PILLARS",
    "PILLAR_BY_ID",
    "WORKDISK_EXPECTED_ROOT",
    "CatalogLoadResult",
    "PillarSpec",
    "QuestionEntry",
    "load_rsi600_catalog",
    "map_question_to_pillar",
    "query_rsi600_questions",
    "resolve_rsi_doc_path",
    "router",
    "run_live_rsi600_audit",
]
