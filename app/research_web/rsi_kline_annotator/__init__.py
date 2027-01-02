"""Deterministic K-Line Structure Annotation & White-Box PIT Penetration Engine.

Provides 0-Token, strictly Point-in-Time (PIT) geometry and factor analytics
over real WorkDisk market lake data (bars, indices, macro, ETF shares, CSI
dividend), plus FastAPI routes under ``/api/research/f5-kline``.
"""

from __future__ import annotations

from .engine import (
    ALL_LAYERS,
    DEFAULT_CSI_DIVIDEND_CSV,
    DEFAULT_DATA_PATHS,
    DEFAULT_LAKE_BRONZE_DIR,
    DataSourcePaths,
    InvalidKlineRequestError,
    KlineAnnotatorError,
    SymbolNotFoundError,
    analyze_symbol_kline,
    clear_data_cache,
    normalize_symbol,
    parse_layers,
    parse_prompt_instructions,
)
from .routes import router

__all__ = [
    "ALL_LAYERS",
    "DEFAULT_CSI_DIVIDEND_CSV",
    "DEFAULT_DATA_PATHS",
    "DEFAULT_LAKE_BRONZE_DIR",
    "DataSourcePaths",
    "InvalidKlineRequestError",
    "KlineAnnotatorError",
    "SymbolNotFoundError",
    "analyze_symbol_kline",
    "clear_data_cache",
    "normalize_symbol",
    "parse_layers",
    "parse_prompt_instructions",
    "router",
]
