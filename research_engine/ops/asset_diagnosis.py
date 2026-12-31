"""Phase 2 & 3 Deterministic Quant Engine: Native-Index, SW1 Sector & Mixed Watchlist Diagnosis.

Backward-compatible facade re-exporting all registries, helpers, rating calculators,
DuckDB cross-section accelerator, and diagnosis entry points from modular submodules
under ``research_engine.ops.diagnosis``.
"""

from __future__ import annotations

from research_engine.ops.diagnosis.index_diag import (
    _compute_index_lookthrough,
    _latest_macro_series,
    _load_index_macro_and_derivatives,
    diagnose_native_index,
)
from research_engine.ops.diagnosis.metrics import (
    _compute_price_ladder_and_rr,
    _compute_stock_7dim_quick,
    _load_bars_for_native_asset,
    _resolve_index_5tier_rating,
    _resolve_index_composite_rating,
    compute_bars_cross_section,
    is_duckdb_available,
)
from research_engine.ops.diagnosis.registry import (
    _BARE_6_RE,
    _EXCLUDED_SW1_STOCK_KEYWORDS,
    _EXPLICIT_STOCK_RE,
    _INDEX_FUTURES_MAP,
    _NATIVE_ALIAS_MAP,
    _PREFIX_STOCK_RE,
    _SI_CODE_RE,
    _SW1_KEYWORD_MAP,
    DEFAULT_WATCHLIST_QUICK_ADD,
    NATIVE_INDEX_AND_BENCHMARK_SPECS,
    NATIVE_SPEC_BY_ID,
    SEMANTIC_THEMES,
    SW1_SPEC_BY_CODE,
    SW1_SPEC_BY_NAME,
    NativeAssetSpec,
    _clamp,
    _dist_pct,
    _f,
    _fmt_dist_text,
    _resolve_native_spec,
    _resolve_sw1_spec,
    _table_columns,
    _table_exists,
    classify_asset_query,
    log,
)
from research_engine.ops.diagnosis.sector_diag import (
    _classify_sw1_cycle_stage,
    _clean_sw2_name,
    _compute_sw1_lookthrough,
    _crowding_zh_label,
    diagnose_sw1_sector,
)
from research_engine.ops.diagnosis.watchlist import (
    _evaluate_buy_zone_flag,
    evaluate_mixed_watchlist,
)

__all__ = [
    "DEFAULT_WATCHLIST_QUICK_ADD",
    "NATIVE_INDEX_AND_BENCHMARK_SPECS",
    "NATIVE_SPEC_BY_ID",
    "SEMANTIC_THEMES",
    "SW1_SPEC_BY_CODE",
    "SW1_SPEC_BY_NAME",
    "_BARE_6_RE",
    "_EXCLUDED_SW1_STOCK_KEYWORDS",
    "_EXPLICIT_STOCK_RE",
    "_INDEX_FUTURES_MAP",
    "_NATIVE_ALIAS_MAP",
    "_PREFIX_STOCK_RE",
    "_SI_CODE_RE",
    "_SW1_KEYWORD_MAP",
    "NativeAssetSpec",
    "_clamp",
    "_classify_sw1_cycle_stage",
    "_clean_sw2_name",
    "_compute_index_lookthrough",
    "_compute_price_ladder_and_rr",
    "_compute_stock_7dim_quick",
    "_compute_sw1_lookthrough",
    "_crowding_zh_label",
    "_dist_pct",
    "_evaluate_buy_zone_flag",
    "_f",
    "_fmt_dist_text",
    "_latest_macro_series",
    "_load_bars_for_native_asset",
    "_load_index_macro_and_derivatives",
    "_resolve_index_5tier_rating",
    "_resolve_index_composite_rating",
    "_resolve_native_spec",
    "_resolve_sw1_spec",
    "_table_columns",
    "_table_exists",
    "classify_asset_query",
    "compute_bars_cross_section",
    "diagnose_native_index",
    "diagnose_sw1_sector",
    "evaluate_mixed_watchlist",
    "is_duckdb_available",
    "log",
]
