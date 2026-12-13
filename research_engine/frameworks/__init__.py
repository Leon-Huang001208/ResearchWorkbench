"""Bottom-up cross-school evergreen investment framework miner, Kill-Switch ablation & Meta-Regime scheduler."""

from research_engine.frameworks.meta_scheduler import (
    MetaRegimeSchedule,
    diagnose_meta_regime_schedule,
    simulate_meta_regime_portfolio,
)
from research_engine.frameworks.strategy_miner import (
    CANDIDATE_FRAMEWORKS,
    CandidateFrameworkSpec,
    FrameworkEvaluation,
    mine_evergreen_frameworks,
    publish_framework_ledgers_to_lake,
)

__all__ = [
    "CANDIDATE_FRAMEWORKS",
    "CandidateFrameworkSpec",
    "FrameworkEvaluation",
    "MetaRegimeSchedule",
    "diagnose_meta_regime_schedule",
    "mine_evergreen_frameworks",
    "publish_framework_ledgers_to_lake",
    "simulate_meta_regime_portfolio",
]
