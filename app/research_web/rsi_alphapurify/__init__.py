"""AlphaPurify-grade Polars factor purification, white-box quantile backtesting & exposures."""

from __future__ import annotations

from .exposures import compute_factor_exposures
from .purifier import (
    PURIFICATION_FAMILIES,
    PURIFICATION_METHODS,
    list_purification_methods,
    purify_factor_panel,
)
from .routes import router
from .whitebox_backtest import (
    build_reference_factor_panel,
    inspect_whitebox_snapshot,
    run_whitebox_quantile_backtest,
)

__all__ = [
    "PURIFICATION_FAMILIES",
    "PURIFICATION_METHODS",
    "build_reference_factor_panel",
    "compute_factor_exposures",
    "inspect_whitebox_snapshot",
    "list_purification_methods",
    "purify_factor_panel",
    "router",
    "run_whitebox_quantile_backtest",
]
