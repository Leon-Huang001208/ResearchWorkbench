"""Zero-cost strict-PIT self-evolution empirical lab (`app.research_web.rsi_evolution_lab`)."""

from .pilot_a_dividend import (
    DEFAULT_DIVIDEND_CSV,
    DEFAULT_RATES_CSV,
    PILOT_A_ID,
    run_pilot_a,
)
from .pilot_b_national_etf import PILOT_ID as PILOT_B_ID
from .pilot_b_national_etf import run_pilot_b
from .routes import router
from .schemas import (
    CaseCardItem,
    EquityCurvePoint,
    FourPanelProof,
    HonestMeta,
    KlinePoint,
    PilotEvolutionResult,
    PitFactorItem,
    RedTeamCritique,
    ReturnHistBin,
    ReturnHistogram,
    RuntimeParams,
    SparklinePoint,
    SplitMetrics,
    SplitWindow,
    TierBarItem,
    TimingWaveItem,
    VersionReport,
    YearlyStabilityItem,
)

__all__ = [
    "DEFAULT_DIVIDEND_CSV",
    "DEFAULT_RATES_CSV",
    "PILOT_A_ID",
    "PILOT_B_ID",
    "CaseCardItem",
    "EquityCurvePoint",
    "FourPanelProof",
    "HonestMeta",
    "KlinePoint",
    "PilotEvolutionResult",
    "PitFactorItem",
    "RedTeamCritique",
    "ReturnHistBin",
    "ReturnHistogram",
    "RuntimeParams",
    "SparklinePoint",
    "SplitMetrics",
    "SplitWindow",
    "TierBarItem",
    "TimingWaveItem",
    "VersionReport",
    "YearlyStabilityItem",
    "router",
    "run_pilot_a",
    "run_pilot_b",
]
