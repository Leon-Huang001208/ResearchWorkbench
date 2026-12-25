"""AI Autonomous Data-Source Onboarding package (R1, R2, R19).

Self-contained deterministic engine for:
- Candidate discovery & license/cost/rights auto-triage (`discovery_triage`)
- Structured doc parsing with provenance, semantic mapping & equivalence (`doc_mapping`)
- Tiered implementation planning & L1-L4 layered admission gates (`admission`)
- Ongoing schema/null/latency/unit drift monitoring (`drift_monitor`)
- Lazy SQLite-backed resumable onboarding workspace & explicit default-source approval (`workspace`)
"""

from .admission import (
    IMPLEMENTATION_TIERS,
    ImplementationPlan,
    LayeredVerificationReport,
    LayerGateResult,
    evaluate_layered_gates,
    plan_implementation_tier,
)
from .discovery_triage import (
    COST_TIERS,
    LICENSE_TYPES,
    REDISTRIBUTION_RIGHTS,
    STORAGE_RIGHTS,
    TRIAGE_VERDICTS,
    CandidateSourceSpec,
    CapabilityOffering,
    DecisionQueueItem,
    ResearchGapReport,
    TriageResult,
    analyze_research_gap,
    triage_candidate_source,
)
from .doc_mapping import (
    CandidateFieldMapping,
    DocProvenance,
    EquivalenceReport,
    ParsedDocSpec,
    parse_doc_spec,
    propose_semantic_mappings,
    verify_equivalence,
)
from .drift_monitor import (
    DriftAlert,
    DriftCheckReport,
    check_drift,
)
from .workspace import (
    ONBOARDING_STATES,
    OnboardingError,
    OnboardingWorkspace,
)

__all__ = [
    "COST_TIERS",
    "IMPLEMENTATION_TIERS",
    "LICENSE_TYPES",
    "ONBOARDING_STATES",
    "REDISTRIBUTION_RIGHTS",
    "STORAGE_RIGHTS",
    "TRIAGE_VERDICTS",
    "CandidateFieldMapping",
    "CandidateSourceSpec",
    "CapabilityOffering",
    "DecisionQueueItem",
    "DocProvenance",
    "DriftAlert",
    "DriftCheckReport",
    "EquivalenceReport",
    "ImplementationPlan",
    "LayerGateResult",
    "LayeredVerificationReport",
    "OnboardingError",
    "OnboardingWorkspace",
    "ParsedDocSpec",
    "ResearchGapReport",
    "TriageResult",
    "analyze_research_gap",
    "check_drift",
    "evaluate_layered_gates",
    "parse_doc_spec",
    "plan_implementation_tier",
    "propose_semantic_mappings",
    "triage_candidate_source",
    "verify_equivalence",
]
