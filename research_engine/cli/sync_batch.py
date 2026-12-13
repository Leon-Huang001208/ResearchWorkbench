"""Resumable multi-process A-share market sync CLI (golden-50 / stratified-150 / full-universe)."""

from __future__ import annotations

import argparse
import sqlite3
import time

from research_engine import DB_PATH
from research_engine.ingest.sync_market import (
    load_universe_config,
    sync_benchmarks_sw31_etfs_macro_futures,
    sync_dragon_tiger_years,
    sync_full_stock_universe,
    sync_stocks_parallel,
)


def main() -> None:
    parser = argparse.ArgumentParser(description="Resumable multi-process A-share PIT sync")
    parser.add_argument("--mode", choices=["golden50", "stratified150", "all"], default="stratified150")
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--with-macro-etf", action="store_true")
    parser.add_argument("--with-lhb", action="store_true")
    parser.add_argument("--with-financials-all", action="store_true")
    parser.add_argument("--missing-only", action="store_true")
    args = parser.parse_args()

    if args.with_macro_etf:
        sync_full_stock_universe()
        sync_benchmarks_sw31_etfs_macro_futures()
    if args.with_lhb:
        sync_dragon_tiger_years(2015, 2026)

    if not args.missing_only:
        t0 = time.time()
        cfg = load_universe_config()
        g50 = [x["symbol"] for x in cfg["golden_sample_50"]]
        print(f"=== [1] Parallel sync Golden 50 ({args.workers} workers, bars+fin+holders) ===", flush=True)
        res50 = sync_stocks_parallel(g50, workers=args.workers, sync_financials=True, sync_holders=True, skip_if_synced=True)
        print(
            f"Golden 50 done in {time.time()-t0:.1f}s:",
            {k: (len(v) if k == "failed" else v) for k, v in res50.items()},
            "failed:",
            res50["failed"],
            flush=True,
        )

    if args.mode in ("stratified150", "all"):
        t1 = time.time()
        con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        if args.mode == "stratified150":
            extra = []
            for board, lim in [("MAIN", 50), ("CHINEXT", 22), ("STAR", 14), ("ST", 8), ("BJ", 6)]:
                rows = con.execute(
                    "SELECT symbol FROM stock_universe WHERE board_type = ? AND is_golden_50 = 0 ORDER BY symbol LIMIT ?",
                    (board, lim),
                ).fetchall()
                extra.extend(r[0] for r in rows)
        elif args.missing_only:
            rows_shsz = con.execute(
                """
                SELECT u.symbol FROM stock_universe u
                LEFT JOIN sync_watermarks w ON w.dataset_key = ('stock_bars:' || u.symbol)
                WHERE w.dataset_key IS NULL AND u.exchange IN ('SH', 'SZ')
                ORDER BY u.symbol
                """
            ).fetchall()
            rows_bj = con.execute(
                """
                SELECT u.symbol FROM stock_universe u
                LEFT JOIN sync_watermarks w ON w.dataset_key = ('stock_bars:' || u.symbol)
                WHERE w.dataset_key IS NULL AND u.exchange = 'BJ'
                ORDER BY u.symbol
                """
            ).fetchall()
            extra_shsz = [r[0] for r in rows_shsz]
            extra_bj = [r[0] for r in rows_bj]
        else:
            rows_shsz = con.execute(
                "SELECT symbol FROM stock_universe WHERE is_golden_50 = 0 AND exchange IN ('SH', 'SZ') ORDER BY symbol"
            ).fetchall()
            rows_bj = con.execute(
                "SELECT symbol FROM stock_universe WHERE is_golden_50 = 0 AND exchange = 'BJ' ORDER BY symbol"
            ).fetchall()
            extra_shsz = [r[0] for r in rows_shsz]
            extra_bj = [r[0] for r in rows_bj]
        con.close()
        if args.mode == "stratified150":
            print(f"=== [2] Parallel sync {len(extra)} stocks ({args.workers} workers, mode={args.mode}) ===", flush=True)
            res_ex = sync_stocks_parallel(
                extra,
                workers=args.workers,
                sync_financials=args.with_financials_all,
                sync_holders=False,
                skip_if_synced=True,
            )
            print(
                f"Extra {len(extra)} done in {time.time()-t1:.1f}s:",
                {k: (len(v) if k == "failed" else v) for k, v in res_ex.items()},
                "failed[:10]:",
                res_ex["failed"][:10],
                flush=True,
            )
        else:
            print(f"=== [2a] Parallel sync {len(extra_shsz)} SH/SZ stocks ({args.workers} workers, mode=all) ===", flush=True)
            res_shsz = sync_stocks_parallel(
                extra_shsz,
                workers=args.workers,
                sync_financials=args.with_financials_all,
                sync_holders=False,
                skip_if_synced=True,
            )
            print(
                f"SH/SZ {len(extra_shsz)} done in {time.time()-t1:.1f}s:",
                {k: (len(v) if k == "failed" else v) for k, v in res_shsz.items()},
                "failed[:10]:",
                res_shsz["failed"][:10],
                flush=True,
            )
            t2 = time.time()
            bj_workers = min(2, max(1, args.workers))
            print(f"=== [2b] Polite sync {len(extra_bj)} BJ stocks ({bj_workers} workers) ===", flush=True)
            res_bj = sync_stocks_parallel(
                extra_bj,
                workers=bj_workers,
                sync_financials=False,
                sync_holders=False,
                skip_if_synced=True,
            )
            print(
                f"BJ {len(extra_bj)} done in {time.time()-t2:.1f}s:",
                {k: (len(v) if k == "failed" else v) for k, v in res_bj.items()},
                "failed[:10]:",
                res_bj["failed"][:10],
                flush=True,
            )

    con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    for t in [
        "stock_universe",
        "stock_daily_bars",
        "index_daily_bars",
        "macro_series_pit",
        "financials_pit",
        "dragon_tiger_pit",
        "holder_count_pit",
    ]:
        print(f"  {t}: {con.execute(f'SELECT COUNT(*) FROM {t}').fetchone()[0]}", flush=True)
    print("  distinct stocks with bars:", con.execute("SELECT COUNT(DISTINCT symbol) FROM stock_daily_bars").fetchone()[0], flush=True)
    print(
        "  golden 50 with bars:",
        con.execute(
            "SELECT COUNT(DISTINCT b.symbol) FROM stock_daily_bars b JOIN stock_universe u ON b.symbol=u.symbol WHERE u.is_golden_50=1"
        ).fetchone()[0],
        flush=True,
    )
    con.close()


if __name__ == "__main__":
    main()
