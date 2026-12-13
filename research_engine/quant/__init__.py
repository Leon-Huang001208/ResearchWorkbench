"""Daily/weekly multi-factor evaluation engine, factor shelf, and quant paper reproduction pipeline."""

from research_engine.quant.factor_engine import (
    FACTOR_REGISTRY,
    FactorEvaluationResult,
    MultiFactorModelReport,
    compute_factor_cross_section_metrics,
    evaluate_all_factors_on_lake,
    neutralize_factor_cross_section,
    optional_ml_backend_status,
    publish_factor_catalog_to_lake,
    run_rolling_multifactor_models,
)
from research_engine.quant.paper_reproduction import (
    PAPER_REPRODUCTION_SPECS,
    PaperReproductionResult,
    reproduce_quant_papers_six_step,
)

__all__ = [
    "FACTOR_REGISTRY",
    "PAPER_REPRODUCTION_SPECS",
    "FactorEvaluationResult",
    "MultiFactorModelReport",
    "PaperReproductionResult",
    "compute_factor_cross_section_metrics",
    "evaluate_all_factors_on_lake",
    "neutralize_factor_cross_section",
    "optional_ml_backend_status",
    "publish_factor_catalog_to_lake",
    "reproduce_quant_papers_six_step",
    "run_rolling_multifactor_models",
]
