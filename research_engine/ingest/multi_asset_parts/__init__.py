"""Cohesive zero-pydantic submodules backing research_engine.ingest.multi_asset_sync."""

from __future__ import annotations

from .a_share_gaps import (
    _baostock_reconnect,
    _fetch_bj_bars_tencent,
    backfill_a_share_gap_dates,
    detect_missing_a_share_dates,
    sync_recent_adjustment_factors,
)
from .common import (
    ADJ_FACTOR_COLS,
    BAR_COLS,
    BOND_COLS,
    DEFAULT_RESEARCH_WEB_ROOT,
    DERIV_COLS,
    DIM_ASSET_COLS,
    DOMESTIC_FUTURES_SPECS,
    FUND_RECORD_COLS,
    GLOBAL_COMMODITY_SPECS,
    SPOT_COLS,
    _f,
    _facade,
    _latest_benchmark_date,
    _no_proxy_get,
    _normalize_cn_prefixed_symbol,
    _shanghai_today,
)
from .etfs_bonds import (
    _fetch_sina_cb_rows_paginated,
    sync_all_etfs_and_fund_nav_incremental,
    sync_convertible_bonds_incremental,
)
from .futures_commodities import (
    _default_fred_csv_fetch,
    _default_futures_main_fetch,
    _default_sge_spot_fetch,
    _default_sina_global_kline,
    sync_futures_and_spot_incremental,
    sync_global_commodities_incremental,
)
from .overseas_equities import (
    _default_sina_hk_page,
    _default_sina_us_page,
    _default_tencent_overseas_kline,
    backfill_overseas_equity_history,
    sync_full_market_hk_us_daily,
    sync_overseas_equity_universe,
)

__all__ = [
    "ADJ_FACTOR_COLS",
    "BAR_COLS",
    "BOND_COLS",
    "DEFAULT_RESEARCH_WEB_ROOT",
    "DERIV_COLS",
    "DIM_ASSET_COLS",
    "DOMESTIC_FUTURES_SPECS",
    "FUND_RECORD_COLS",
    "GLOBAL_COMMODITY_SPECS",
    "SPOT_COLS",
    "_baostock_reconnect",
    "_default_fred_csv_fetch",
    "_default_futures_main_fetch",
    "_default_sge_spot_fetch",
    "_default_sina_global_kline",
    "_default_sina_hk_page",
    "_default_sina_us_page",
    "_default_tencent_overseas_kline",
    "_f",
    "_facade",
    "_fetch_bj_bars_tencent",
    "_fetch_sina_cb_rows_paginated",
    "_latest_benchmark_date",
    "_no_proxy_get",
    "_normalize_cn_prefixed_symbol",
    "_shanghai_today",
    "backfill_a_share_gap_dates",
    "backfill_overseas_equity_history",
    "detect_missing_a_share_dates",
    "sync_all_etfs_and_fund_nav_incremental",
    "sync_convertible_bonds_incremental",
    "sync_full_market_hk_us_daily",
    "sync_futures_and_spot_incremental",
    "sync_global_commodities_incremental",
    "sync_overseas_equity_universe",
    "sync_recent_adjustment_factors",
]
