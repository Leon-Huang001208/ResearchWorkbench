"""DataHub governance package: storage licensing (R4.2), data dictionary & L0-L5 maturity (R14), semantic master-data & calendars & NL disclosure (R15), and 10-D quality & gap reconciliation (R6.2/R18)."""

from __future__ import annotations

from pathlib import Path

from .data_dictionary import (
    CANONICAL_DICTIONARY_FIELDS,
    STAGE_LABELS,
    STAGE_ORDER,
    DataDictionaryError,
    DictionaryDomain,
    DictionaryField,
    MaturityRecord,
    MaturityStage,
    MaturityTransitionError,
    SourceMaturityStateMachine,
    StandardDataDictionary,
)
from .quality_engine import (
    QUALITY_DIMENSIONS,
    SCENARIO_PRESETS,
    SCORING_VERSION,
    AnomalyErrorClassifier,
    BarObservation,
    GapItem,
    GapReconciliationEngine,
    QualityGovernanceError,
    ScenarioPresetName,
    ScenarioQualityScorer,
    UniverseMember,
)
from .semantic_master import (
    DEFAULT_SEMANTIC_MAPPINGS,
    DEFAULT_SUBJECT_SEEDS,
    AmbiguityDisclosure,
    MarketCode,
    NLAmbiguityResolver,
    SemanticFieldMapping,
    SemanticGovernanceError,
    SemanticMappingRegistry,
    SubjectIdentityRegistry,
    SubjectRecord,
    TradingCalendarVerifier,
)
from .storage_license import (
    DEFAULT_STORAGE_POLICIES,
    RedistributionScope,
    StorageClass,
    StorageLicenseError,
    StorageLicensePolicy,
    StorageLicenseRegistry,
    WriteBackDecision,
    WriteBackTarget,
)


class GovernanceFacade:
    """Unified lazy-initialized facade bundling all DataHub governance engines."""

    def __init__(self, db_path: Path | None = None) -> None:
        # Strict lazy SQLite initialization: ZERO filesystem I/O in __init__.
        self.db_path = Path(db_path) if db_path is not None else None
        self.storage_licenses = StorageLicenseRegistry(self.db_path)
        self.dictionary = StandardDataDictionary()
        self.maturity = SourceMaturityStateMachine(self.db_path)
        self.subjects = SubjectIdentityRegistry(self.db_path)
        self.semantics = SemanticMappingRegistry()
        self.calendar = TradingCalendarVerifier()
        self.nl_resolver = NLAmbiguityResolver(self.db_path)
        self.quality_scorer = ScenarioQualityScorer()
        self.anomaly_classifier = AnomalyErrorClassifier()
        self.gap_engine = GapReconciliationEngine(self.calendar)


__all__ = [
    "CANONICAL_DICTIONARY_FIELDS",
    "DEFAULT_SEMANTIC_MAPPINGS",
    "DEFAULT_STORAGE_POLICIES",
    "DEFAULT_SUBJECT_SEEDS",
    "QUALITY_DIMENSIONS",
    "SCENARIO_PRESETS",
    "SCORING_VERSION",
    "STAGE_LABELS",
    "STAGE_ORDER",
    "AmbiguityDisclosure",
    "AnomalyErrorClassifier",
    "BarObservation",
    "DataDictionaryError",
    "DictionaryDomain",
    "DictionaryField",
    "GapItem",
    "GapReconciliationEngine",
    "GovernanceFacade",
    "MarketCode",
    "MaturityRecord",
    "MaturityStage",
    "MaturityTransitionError",
    "NLAmbiguityResolver",
    "QualityGovernanceError",
    "RedistributionScope",
    "ScenarioPresetName",
    "ScenarioQualityScorer",
    "SemanticFieldMapping",
    "SemanticGovernanceError",
    "SemanticMappingRegistry",
    "SourceMaturityStateMachine",
    "StandardDataDictionary",
    "StorageClass",
    "StorageLicenseError",
    "StorageLicensePolicy",
    "StorageLicenseRegistry",
    "SubjectIdentityRegistry",
    "SubjectRecord",
    "TradingCalendarVerifier",
    "UniverseMember",
    "WriteBackDecision",
    "WriteBackTarget",
]
