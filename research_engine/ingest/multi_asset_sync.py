"""Unified P0 + P1 multi-asset incremental sync & gap backfill for the WorkDisk PIT Research Lake.

Covers:
- P0.1: Automatic missing-trading-day detection & resumable A-share daily bar + adjustment_factor backfill
  (BaoStock for SH/SZ + Tencent fqkline for BJ) so missed snapshots never leave permanent holes.
- P0.2: Domestic futures main continuous contracts (`derivatives_daily_raw`: 8 commodities + 4 stock
  index futures IF0/IH0/IC0/IM0 + 4 treasury bond futures TL0/T0/TF0/TS0) + SGE Gold/Silver & FRED
  WTI/Brent spot fundamentals (`commodity_spot_fundamentals_pit`) + derived spreads (`macro_series_pit`).
- P1.1: Global commodities (`XAUUSD`, `XAGUSD`, `BRENT`, `LMECU`, `WTI`, `GC.CMX`, `COMEXSI`) ->
  `dim_assets`, `bars_daily_raw` (`asset_type='commodity'`), `commodity_spot_fundamentals_pit`.
- P1.2: Full-market A-share ETFs (~1,750 via Sina category snapshot -> `bars_daily_raw`) & exchange
  ETF NAVs (`fund_records_pit`), plus active A-share convertible bonds (~320+ via Sina CB snapshot ->
  `bond_daily_raw` with `bond_type='convertible'`).
- P1.3: Full-market HK & US equities universe import (`dim_assets` from `asset-directory-{hk,us}-stock`)
  and paginated bulk daily closing bars (`bars_daily_raw` with `asset_type='hk_stock' / 'us_stock'`)
  plus resumable historical kline backfill via Tencent fqkline.
"""

from __future__ import annotations

import argparse
import json
import logging
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from research_engine import DB_PATH, LAKE_ROOT
from research_engine.ingest.backfill_macro_industry_pit import (
    MACRO_COLS,
    _derive_spread_and_futures_series,
)
from research_engine.ingest.lake_store import (
    LakeIngestRun,
    connect_research,
    ensure_databases,
    upsert_many,
    utc_now_iso,
)
from research_engine.ingest.multi_asset_parts import (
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
    _baostock_reconnect,
    _default_fred_csv_fetch,
    _default_futures_main_fetch,
    _default_sge_spot_fetch,
    _default_sina_global_kline,
    _default_sina_hk_page,
    _default_sina_us_page,
    _default_tencent_overseas_kline,
    _f,
    _fetch_bj_bars_tencent,
    _fetch_sina_cb_rows_paginated,
    _latest_benchmark_date,
    _no_proxy_get,
    _normalize_cn_prefixed_symbol,
    _shanghai_today,
    backfill_a_share_gap_dates,
    backfill_overseas_equity_history,
    detect_missing_a_share_dates,
    sync_all_etfs_and_fund_nav_incremental,
    sync_convertible_bonds_incremental,
    sync_full_market_hk_us_daily,
    sync_futures_and_spot_incremental,
    sync_global_commodities_incremental,
    sync_overseas_equity_universe,
    sync_recent_adjustment_factors,
)
from research_engine.ingest.sync_market import strip_proxies, to_bs_code

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Combined Scheduled Orchestrators (Post-Close & Pre-Market)
# ---------------------------------------------------------------------------


def run_post_close_multi_asset_incremental(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    trade_date: str | None = None,
    include_a_share_gap_backfill: bool = True,
    max_gap_backfill_stocks: int | None = None,
    include_adjust_factors: bool = True,
    include_futures_and_spot: bool = True,
    include_global_commodities: bool = True,
    include_all_etfs: bool = True,
    include_convertible_bonds: bool = True,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Post-close (17:15) fault-isolated P0+P1 multi-asset incremental orchestrator."""
    t0 = time.monotonic()
    if dry_run:
        return {
            "status": "DRY_RUN",
            "planned": [
                "a_share_gap_backfill",
                "futures_and_spot",
                "global_commodities",
                "all_etfs_and_nav",
                "convertible_bonds",
            ],
        }

    stages: dict[str, Any] = {}
    with LakeIngestRun(
        "post_close_multi_asset",
        mode="incremental",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
        refresh_catalog=False,
    ) as run:
        if include_a_share_gap_backfill:
            try:
                stages["a_share_gap_backfill"] = backfill_a_share_gap_dates(
                    db_path=db_path,
                    lake_root=lake_root,
                    include_adjust_factors=include_adjust_factors,
                    max_stocks=max_gap_backfill_stocks,
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("post_close_a_share_gap_backfill_failed error=%s", exc)
                stages["a_share_gap_backfill"] = {"status": "failed_isolated", "error": str(exc)}

        if include_futures_and_spot:
            try:
                stages["futures_and_spot"] = sync_futures_and_spot_incremental(
                    db_path=db_path, lake_root=lake_root
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("post_close_futures_spot_failed error=%s", exc)
                stages["futures_and_spot"] = {"status": "failed_isolated", "error": str(exc)}

        if include_global_commodities:
            try:
                stages["global_commodities"] = sync_global_commodities_incremental(
                    db_path=db_path, lake_root=lake_root
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("post_close_global_commodities_failed error=%s", exc)
                stages["global_commodities"] = {"status": "failed_isolated", "error": str(exc)}

        if include_all_etfs:
            try:
                stages["all_etfs_and_nav"] = sync_all_etfs_and_fund_nav_incremental(
                    db_path=db_path, lake_root=lake_root, trade_date=trade_date
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("post_close_all_etfs_failed error=%s", exc)
                stages["all_etfs_and_nav"] = {"status": "failed_isolated", "error": str(exc)}

        if include_convertible_bonds:
            try:
                stages["convertible_bonds"] = sync_convertible_bonds_incremental(
                    db_path=db_path, lake_root=lake_root, trade_date=trade_date
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("post_close_cb_failed error=%s", exc)
                stages["convertible_bonds"] = {"status": "failed_isolated", "error": str(exc)}

        total_stage_rows = 0
        failed_stages = 0
        for st in stages.values():
            if not isinstance(st, dict):
                continue
            if str(st.get("status") or "").startswith("failed"):
                failed_stages += 1
            for k in (
                "bars_written",
                "factors_written",
                "derivatives_rows_written",
                "spot_rows_written",
                "derived_macro_rows_written",
                "etf_bars_written",
                "fund_nav_rows_written",
                "cb_bars_written",
            ):
                total_stage_rows += int(st.get(k) or 0)
        if total_stage_rows > 0:
            run.add_rows(written=total_stage_rows, read=total_stage_rows)
        run.set_status("partial" if failed_stages else "succeeded")
        run.set_detail(
            "stages", {k: v.get("status") for k, v in stages.items() if isinstance(v, dict)}
        )

    return {
        "status": "succeeded",
        "run_id": run.run_id,
        "stages": stages,
        "elapsed_seconds": round(time.monotonic() - t0, 2),
        "executed_at": utc_now_iso(),
    }


def run_pre_market_overseas_incremental(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    research_web_root: Path | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Pre-market (08:30 after US close) overseas equities & global commodities incremental sync."""
    t0 = time.monotonic()
    if dry_run:
        return {
            "status": "DRY_RUN",
            "planned": [
                "global_indices_daily",
                "global_commodities",
                "overseas_universe",
                "hk_us_full_market_daily",
            ],
        }

    stages: dict[str, Any] = {}
    from .index_universe_sync import sync_global_indices_daily_incremental

    with LakeIngestRun(
        "pre_market_overseas",
        mode="incremental",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
        refresh_catalog=False,
    ) as run:
        for name, fn in (
            (
                "global_indices_daily",
                lambda: sync_global_indices_daily_incremental(db_path=db_path, lake_root=lake_root),
            ),
            (
                "global_commodities",
                lambda: sync_global_commodities_incremental(db_path=db_path, lake_root=lake_root),
            ),
            (
                "overseas_universe",
                lambda: sync_overseas_equity_universe(
                    db_path=db_path, lake_root=lake_root, research_web_root=research_web_root
                ),
            ),
            (
                "hk_us_full_market_daily",
                lambda: sync_full_market_hk_us_daily(db_path=db_path, lake_root=lake_root),
            ),
        ):
            try:
                stages[name] = fn()
            except Exception as exc:  # noqa: BLE001
                log.warning("pre_market_stage_failed stage=%s error=%s", name, exc)
                stages[name] = {"status": "failed_isolated", "error": str(exc)}

        total_stage_rows = 0
        failed_stages = 0
        for st in stages.values():
            if not isinstance(st, dict):
                continue
            if str(st.get("status") or "").startswith("failed"):
                failed_stages += 1
            for k in (
                "rows_written",
                "bars_written",
                "spot_rows_written",
                "written",
                "hk_stocks_written",
                "us_stocks_written",
            ):
                total_stage_rows += int(st.get(k) or 0)
        if total_stage_rows > 0:
            run.add_rows(written=total_stage_rows, read=total_stage_rows)
        run.set_status("partial" if failed_stages else "succeeded")
        run.set_detail(
            "stages", {k: v.get("status") for k, v in stages.items() if isinstance(v, dict)}
        )

    return {
        "status": "succeeded",
        "run_id": run.run_id,
        "stages": stages,
        "elapsed_seconds": round(time.monotonic() - t0, 2),
        "executed_at": utc_now_iso(),
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="PIT Research Lake P0+P1 multi-asset sync CLI")
    parser.add_argument(
        "--mode",
        choices=(
            "post_close",
            "pre_market",
            "backfill_a_share_gaps",
            "adjust_factors",
            "futures_spot",
            "global_commodities",
            "etfs_cb",
            "hk_us_daily",
        ),
        required=True,
    )
    parser.add_argument("--db-path", type=Path, default=DB_PATH)
    parser.add_argument("--lake-root", type=Path, default=LAKE_ROOT)
    parser.add_argument("--max-stocks", type=int, default=None)
    parser.add_argument("--lookback-days", type=int, default=60)
    args = parser.parse_args(argv)

    if args.mode == "post_close":
        out = run_post_close_multi_asset_incremental(
            db_path=args.db_path,
            lake_root=args.lake_root,
            max_gap_backfill_stocks=args.max_stocks,
        )
    elif args.mode == "pre_market":
        out = run_pre_market_overseas_incremental(db_path=args.db_path, lake_root=args.lake_root)
    elif args.mode == "backfill_a_share_gaps":
        out = backfill_a_share_gap_dates(
            db_path=args.db_path, lake_root=args.lake_root, max_stocks=args.max_stocks
        )
    elif args.mode == "adjust_factors":
        out = sync_recent_adjustment_factors(
            db_path=args.db_path, lake_root=args.lake_root, max_stocks=args.max_stocks
        )
    elif args.mode == "futures_spot":
        out = sync_futures_and_spot_incremental(
            db_path=args.db_path, lake_root=args.lake_root, lookback_days=args.lookback_days
        )
    elif args.mode == "global_commodities":
        out = sync_global_commodities_incremental(
            db_path=args.db_path, lake_root=args.lake_root, lookback_days=args.lookback_days
        )
    elif args.mode == "etfs_cb":
        out = {
            "etfs": sync_all_etfs_and_fund_nav_incremental(
                db_path=args.db_path, lake_root=args.lake_root
            ),
            "cb": sync_convertible_bonds_incremental(
                db_path=args.db_path, lake_root=args.lake_root
            ),
        }
    else:
        out = {
            "universe": sync_overseas_equity_universe(
                db_path=args.db_path, lake_root=args.lake_root
            ),
            "daily": sync_full_market_hk_us_daily(db_path=args.db_path, lake_root=args.lake_root),
        }

    print(json.dumps(out, ensure_ascii=False, indent=2))
    return 0


__all__ = [
    "ADJ_FACTOR_COLS",
    "BAR_COLS",
    "BOND_COLS",
    "DB_PATH",
    "DEFAULT_RESEARCH_WEB_ROOT",
    "DERIV_COLS",
    "DIM_ASSET_COLS",
    "DOMESTIC_FUTURES_SPECS",
    "FUND_RECORD_COLS",
    "GLOBAL_COMMODITY_SPECS",
    "LAKE_ROOT",
    "MACRO_COLS",
    "SPOT_COLS",
    "LakeIngestRun",
    "_baostock_reconnect",
    "_default_fred_csv_fetch",
    "_default_futures_main_fetch",
    "_default_sge_spot_fetch",
    "_default_sina_global_kline",
    "_default_sina_hk_page",
    "_default_sina_us_page",
    "_default_tencent_overseas_kline",
    "_derive_spread_and_futures_series",
    "_f",
    "_fetch_bj_bars_tencent",
    "_fetch_sina_cb_rows_paginated",
    "_latest_benchmark_date",
    "_no_proxy_get",
    "_normalize_cn_prefixed_symbol",
    "_shanghai_today",
    "backfill_a_share_gap_dates",
    "backfill_overseas_equity_history",
    "connect_research",
    "detect_missing_a_share_dates",
    "ensure_databases",
    "log",
    "main",
    "run_post_close_multi_asset_incremental",
    "run_pre_market_overseas_incremental",
    "strip_proxies",
    "sync_all_etfs_and_fund_nav_incremental",
    "sync_convertible_bonds_incremental",
    "sync_full_market_hk_us_daily",
    "sync_futures_and_spot_incremental",
    "sync_global_commodities_incremental",
    "sync_overseas_equity_universe",
    "sync_recent_adjustment_factors",
    "to_bs_code",
    "upsert_many",
    "utc_now_iso",
]


if __name__ == "__main__":
    raise SystemExit(main())
