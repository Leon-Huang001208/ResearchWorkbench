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
import csv
import io
import json
import logging
import math
import socket
import time
import urllib.request
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime, timedelta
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
from research_engine.ingest.sync_market import strip_proxies, to_bs_code

log = logging.getLogger(__name__)

DEFAULT_RESEARCH_WEB_ROOT = Path.home() / ".research-workbench" / "research-web"

BAR_COLS: list[str] = [
    "symbol",
    "trade_date",
    "asset_type",
    "open",
    "high",
    "low",
    "close",
    "preclose",
    "volume",
    "amount",
    "turnover_rate_pct",
    "pct_chg",
    "pe_ttm",
    "pb_mrq",
    "ps_ttm",
    "is_st",
    "available_at",
    "pit_basis",
    "source",
    "extra_json",
]

DIM_ASSET_COLS: list[str] = [
    "symbol",
    "code",
    "name",
    "asset_type",
    "exchange",
    "board_type",
    "sector_sw1",
    "sector_sw2",
    "list_date",
    "delist_date",
    "is_st",
    "is_golden_50",
    "tag",
    "as_of_date",
    "source",
    "extra_json",
]

ADJ_FACTOR_COLS: list[str] = [
    "symbol",
    "trade_date",
    "adj_factor",
    "cum_factor",
    "ex_div_date",
    "div_cash_ps",
    "bonus_share_ps",
    "split_ratio",
    "factor_contract",
    "available_at",
    "pit_basis",
    "source",
    "extra_json",
]

DERIV_COLS: list[str] = [
    "symbol",
    "trade_date",
    "contract_type",
    "open",
    "high",
    "low",
    "close",
    "settle",
    "volume",
    "open_interest",
    "amount",
    "pct_chg",
    "available_at",
    "pit_basis",
    "source",
    "extra_json",
]

SPOT_COLS: list[str] = [
    "series_id",
    "business_date",
    "available_at",
    "pit_basis",
    "commodity",
    "metric_type",
    "value",
    "unit",
    "extra_json",
    "source",
]

BOND_COLS: list[str] = [
    "symbol",
    "trade_date",
    "bond_type",
    "open",
    "high",
    "low",
    "close",
    "clean_price",
    "dirty_price",
    "ytm",
    "volume",
    "amount",
    "conv_premium_pct",
    "available_at",
    "pit_basis",
    "source",
    "extra_json",
]

FUND_RECORD_COLS: list[str] = [
    "symbol",
    "business_date",
    "available_at",
    "pit_basis",
    "record_type",
    "item_key",
    "unit_nav",
    "acc_nav",
    "shares",
    "payload_json",
    "source",
]

# (canonical_symbol, sina_main_code, name, exchange, category)
DOMESTIC_FUTURES_SPECS: tuple[tuple[str, str, str, str, str], ...] = (
    # Existing 8 commodity main continuous contracts
    ("CU0.FUT", "CU0", "沪铜主连", "SHFE", "commodity_futures"),
    ("AU0.FUT", "AU0", "沪金主连", "SHFE", "commodity_futures"),
    ("RB0.FUT", "RB0", "螺纹钢主连", "SHFE", "commodity_futures"),
    ("JM0.FUT", "JM0", "焦煤主连", "DCE", "commodity_futures"),
    ("JD0.FUT", "JD0", "鸡蛋主连", "DCE", "commodity_futures"),
    ("SC0.FUT", "SC0", "原油主连", "INE", "commodity_futures"),
    ("LH0.FUT", "LH0", "生猪主连", "DCE", "commodity_futures"),
    ("LC0.FUT", "LC0", "碳酸锂主连", "GFEX", "commodity_futures"),
    # P1: 4 Stock Index Futures main continuous contracts
    ("IF0.FUT", "IF0", "沪深300股指主连", "CFFEX", "index_futures"),
    ("IH0.FUT", "IH0", "上证50股指主连", "CFFEX", "index_futures"),
    ("IC0.FUT", "IC0", "中证500股指主连", "CFFEX", "index_futures"),
    ("IM0.FUT", "IM0", "中证1000股指主连", "CFFEX", "index_futures"),
    # P1: 4 Treasury Bond Futures main continuous contracts
    ("TL0.FUT", "TL0", "30年期国债主连", "CFFEX", "bond_futures"),
    ("T0.FUT", "T0", "10年期国债主连", "CFFEX", "bond_futures"),
    ("TF0.FUT", "TF0", "5年期国债主连", "CFFEX", "bond_futures"),
    ("TS0.FUT", "TS0", "2年期国债主连", "CFFEX", "bond_futures"),
)

# (canonical_symbol, sina_symbol, name, exchange, spot_series_id, commodity_tag, unit)
GLOBAL_COMMODITY_SPECS: tuple[tuple[str, str, str, str, str, str, str], ...] = (
    ("XAUUSD", "XAU", "伦敦金现 (XAU/USD)", "LBMA", "GLOBAL_XAUUSD_SPOT", "gold", "usd_oz"),
    ("XAGUSD", "XAG", "伦敦银现 (XAG/USD)", "LBMA", "GLOBAL_XAGUSD_SPOT", "silver", "usd_oz"),
    ("BRENT", "OIL", "布伦特原油", "ICE", "GLOBAL_BRENT_CRUDE_SPOT", "crude_brent", "usd_bbl"),
    ("LMECU", "CAD", "LME 伦铜", "LME", "GLOBAL_LME_COPPER_SPOT", "copper", "usd_ton"),
    ("WTI", "CL", "WTI 纽约原油", "NYMEX", "GLOBAL_WTI_SINA_SPOT", "crude_wti", "usd_bbl"),
    ("GC.CMX", "GC", "COMEX 黄金", "COMEX", "GLOBAL_COMEX_GOLD_FUT", "gold", "usd_oz"),
    ("COMEXSI", "SI", "COMEX 白银", "COMEX", "GLOBAL_COMEX_SILVER_FUT", "silver", "usd_oz"),
    ("COMEXHG", "HG", "COMEX 美铜", "COMEX", "GLOBAL_COMEX_COPPER_FUT", "copper", "usd_lb"),
)


def _f(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    try:
        num = float(str(val).replace(",", "").strip())
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _no_proxy_get(
    url: str, *, timeout: float = 12.0, headers: dict[str, str] | None = None
) -> bytes:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    hdrs = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with opener.open(req, timeout=timeout) as resp:
        return resp.read()


def _shanghai_today() -> date:
    return (datetime.now(UTC) + timedelta(hours=8)).date()


def _latest_benchmark_date(
    conn: Any,
    symbol: str = "000300.SH",
    fallback: str | None = None,
) -> str:
    row = conn.execute(
        "SELECT MAX(trade_date) FROM bars_daily_raw WHERE symbol = ?",
        (symbol,),
    ).fetchone()
    if row and row[0]:
        return str(row[0])[:10]
    return fallback or _shanghai_today().isoformat()


# ---------------------------------------------------------------------------
# P0.1: A-share Missing Trading Day Detection, Gap Backfill & Adjust Factors
# ---------------------------------------------------------------------------


def detect_missing_a_share_dates(
    *,
    db_path: Path = DB_PATH,
    lookback_trading_days: int = 15,
    min_stock_count: int = 3000,
    benchmark_symbol: str = "000300.SH",
) -> list[str]:
    """Return recent A-share trading dates where stock bar count is below `min_stock_count`."""
    if not db_path.is_file():
        return []
    with connect_research(db_path=db_path, readonly=True) as conn:
        bench_dates = [
            str(r[0])[:10]
            for r in conn.execute(
                """
                SELECT trade_date
                FROM bars_daily_raw
                WHERE symbol = ?
                ORDER BY trade_date DESC
                LIMIT ?
                """,
                (benchmark_symbol, max(1, int(lookback_trading_days))),
            ).fetchall()
        ]
        if not bench_dates:
            return []
        min_dt = min(bench_dates)
        counts = {
            str(r[0])[:10]: int(r[1])
            for r in conn.execute(
                """
                SELECT trade_date, COUNT(DISTINCT symbol)
                FROM bars_daily_raw
                WHERE asset_type = 'stock' AND trade_date >= ?
                GROUP BY trade_date
                """,
                (min_dt,),
            ).fetchall()
        }
    return sorted(dt for dt in bench_dates if counts.get(dt, 0) < int(min_stock_count))


def _fetch_bj_bars_tencent(symbol: str, start_date: str, end_date: str) -> list[tuple[Any, ...]]:
    """Fetch recent daily bars for a BJ stock via Tencent fqkline."""
    code, exch = symbol.split(".", 1)
    tcode = f"{exch.lower()}{code}"
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={tcode},day,{start_date},{end_date},30,"
    raw = _no_proxy_get(url, timeout=10.0).decode("utf-8", errors="replace")
    payload = json.loads(raw)
    node = (payload.get("data") or {}).get(tcode) or {}
    day_rows = node.get("day") or node.get("qfqday") or []
    out: list[tuple[Any, ...]] = []
    prev_c: float | None = None
    for item in day_rows:
        if not isinstance(item, list) or len(item) < 5:
            continue
        dt = str(item[0])[:10]
        if dt < start_date or dt > end_date:
            continue
        o, c, h, lo = _f(item[1]), _f(item[2]), _f(item[3]), _f(item[4])
        vol = _f(item[5]) if len(item) > 5 else None
        if o is None or c is None or h is None or lo is None or c <= 0:
            continue
        pct = round((c / prev_c - 1.0) * 100.0, 4) if (prev_c and prev_c > 0) else None
        out.append(
            (
                symbol,
                dt,
                "stock",
                o,
                max(h, o, c),
                min(lo, o, c),
                c,
                prev_c,
                vol,
                None,
                None,
                pct,
                None,
                None,
                None,
                0,
                dt,
                "exchange_close",
                "tencent_fqkline_bj",
                None,
            )
        )
        prev_c = c
    return out


def _baostock_reconnect(bs_mod: Any) -> bool:
    """Safely drop and re-establish a BaoStock TCP session after timeout or batch rotation."""
    try:
        bs_mod.logout()
    except Exception as exc:  # noqa: BLE001
        log.debug("baostock_reconnect_logout_ignored error=%s", exc)
    time.sleep(0.3)
    lg = bs_mod.login()
    return getattr(lg, "error_code", "1") == "0"


def backfill_a_share_gap_dates(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    missing_dates: Sequence[str] | None = None,
    lookback_trading_days: int = 15,
    min_stock_count: int = 3000,
    include_adjust_factors: bool = True,
    skip_existing: bool = True,
    max_stocks: int | None = None,
    batch_size: int = 200,
    symbols_override: Sequence[str] | None = None,
    bs_fetcher: (
        Callable[[str, str, str, bool], tuple[list[tuple[Any, ...]], list[tuple[Any, ...]]]] | None
    ) = None,
    bj_fetcher: Callable[[str, str, str], list[tuple[Any, ...]]] | None = None,
) -> dict[str, Any]:
    """Backfill missing full-market A-share daily bars & adjustment factors into the PIT lake."""
    strip_proxies()
    t0 = time.monotonic()
    ensure_databases(db_path=db_path)

    dates_list = (
        sorted({str(d)[:10] for d in missing_dates if str(d).strip()})
        if missing_dates is not None
        else detect_missing_a_share_dates(
            db_path=db_path,
            lookback_trading_days=lookback_trading_days,
            min_stock_count=min_stock_count,
        )
    )
    if not dates_list:
        return {
            "status": "no_gaps",
            "missing_dates": [],
            "bars_written": 0,
            "factors_written": 0,
            "stocks_processed": 0,
            "elapsed_seconds": round(time.monotonic() - t0, 2),
        }

    start_date = dates_list[0]
    end_date = dates_list[-1]
    target_set = set(dates_list)

    if symbols_override is not None:
        all_symbols = sorted({str(s).strip().upper() for s in symbols_override if str(s).strip()})
    else:
        with connect_research(db_path=db_path, readonly=True) as conn:
            all_symbols = [str(r[0]) for r in conn.execute("""
                    SELECT DISTINCT symbol FROM dim_assets
                    WHERE asset_type = 'stock' AND exchange IN ('SH', 'SZ', 'BJ')
                    ORDER BY symbol
                    """).fetchall()]
            if not all_symbols:
                all_symbols = [
                    str(r[0])
                    for r in conn.execute(
                        "SELECT DISTINCT symbol FROM bars_daily_raw WHERE asset_type = 'stock' ORDER BY symbol"
                    ).fetchall()
                ]
    if max_stocks is not None and max_stocks > 0:
        all_symbols = all_symbols[: int(max_stocks)]

    if skip_existing and target_set and all_symbols:
        placeholders = ",".join("?" for _ in target_set)
        with connect_research(db_path=db_path, readonly=True) as conn:
            already_complete = {
                str(r[0])
                for r in conn.execute(
                    f"""
                    SELECT symbol FROM bars_daily_raw
                    WHERE asset_type = 'stock' AND trade_date IN ({placeholders})
                    GROUP BY symbol
                    HAVING COUNT(DISTINCT trade_date) >= ?
                    """,
                    (*sorted(target_set), len(target_set)),
                ).fetchall()
            }
        all_symbols = [s for s in all_symbols if s not in already_complete]

    sh_sz_syms = [s for s in all_symbols if s.endswith((".SH", ".SZ"))]
    bj_syms = [s for s in all_symbols if s.endswith(".BJ")]

    total_bars = 0
    total_factors = 0
    stocks_done = 0
    errors: list[str] = []

    run = LakeIngestRun(
        "a_share_gap_backfill",
        mode="backfill",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
        detail={"missing_dates": dates_list},
    )

    def _flush(bar_buf: list[tuple[Any, ...]], factor_buf: list[tuple[Any, ...]]) -> None:
        nonlocal total_bars, total_factors
        if not bar_buf and not factor_buf:
            return
        b_written = 0
        f_written = 0
        with run.write_transaction() as conn:
            if bar_buf:
                b_written = upsert_many(conn, "bars_daily_raw", BAR_COLS, bar_buf)
                total_bars += b_written
            if factor_buf:
                f_written = upsert_many(conn, "adjustment_factors", ADJ_FACTOR_COLS, factor_buf)
                total_factors += f_written
        if b_written > 0:
            b_dates = [str(r[1])[:10] for r in bar_buf if r[1]]
            run.add_rows(
                "bars_daily_raw",
                written=b_written,
                read=len(bar_buf),
                min_date=min(b_dates) if b_dates else start_date,
                max_date=max(b_dates) if b_dates else end_date,
            )
        if f_written > 0:
            f_dates = [str(r[1])[:10] for r in factor_buf if r[1]]
            run.add_rows(
                "adjustment_factors",
                written=f_written,
                read=len(factor_buf),
                min_date=min(f_dates) if f_dates else start_date,
                max_date=max(f_dates) if f_dates else end_date,
            )
        bar_buf.clear()
        factor_buf.clear()

    bar_buf: list[tuple[Any, ...]] = []
    factor_buf: list[tuple[Any, ...]] = []

    with run:
        if sh_sz_syms:
            if bs_fetcher is not None:
                for sym in sh_sz_syms:
                    try:
                        b_rows, f_rows = bs_fetcher(
                            sym, start_date, end_date, include_adjust_factors
                        )
                        bar_buf.extend(r for r in b_rows if str(r[1])[:10] in target_set)
                        factor_buf.extend(f_rows)
                        stocks_done += 1
                    except Exception as exc:  # noqa: BLE001
                        errors.append(f"{sym}:{type(exc).__name__}")
                    if len(bar_buf) >= batch_size * max(1, len(target_set)):
                        _flush(bar_buf, factor_buf)
            else:
                import baostock as bs

                prev_timeout = socket.getdefaulttimeout()
                socket.setdefaulttimeout(15.0)
                try:
                    lg = bs.login()
                    if getattr(lg, "error_code", "1") != "0":
                        errors.append(f"baostock_login:{getattr(lg, 'error_msg', 'failed')}")
                    else:
                        try:
                            # Query factor start slightly before start_date to catch ex-div steps cleanly
                            af_start = (
                                date.fromisoformat(start_date) - timedelta(days=5)
                            ).isoformat()
                            for idx, sym in enumerate(sh_sz_syms, 1):
                                bs_code = to_bs_code(sym)
                                if not bs_code:
                                    continue
                                if idx > 1 and idx % 500 == 0:
                                    _baostock_reconnect(bs)
                                for attempt in range(2):
                                    try:
                                        rs = bs.query_history_k_data_plus(
                                            bs_code,
                                            "date,code,open,high,low,close,preclose,volume,amount,turn,pctChg,peTTM,pbMRQ,psTTM,isST",
                                            start_date=start_date,
                                            end_date=end_date,
                                            frequency="d",
                                            adjustflag="3",
                                        )
                                        if getattr(rs, "error_code", "1") != "0" and attempt == 0:
                                            _baostock_reconnect(bs)
                                            continue
                                        while rs.error_code == "0" and rs.next():
                                            rec = dict(zip(rs.fields, rs.get_row_data()))
                                            dt = str(rec.get("date") or "")[:10]
                                            if dt not in target_set:
                                                continue
                                            o, h, lo, c = (
                                                _f(rec.get("open")),
                                                _f(rec.get("high")),
                                                _f(rec.get("low")),
                                                _f(rec.get("close")),
                                            )
                                            vol = _f(rec.get("volume"))
                                            amt = _f(rec.get("amount"))
                                            if (
                                                o is None
                                                or h is None
                                                or lo is None
                                                or c is None
                                                or c <= 0
                                            ):
                                                continue
                                            if (vol is None or vol <= 0) and (
                                                amt is None or amt <= 0
                                            ):
                                                continue
                                            bar_buf.append(
                                                (
                                                    sym,
                                                    dt,
                                                    "stock",
                                                    o,
                                                    max(h, o, c),
                                                    min(lo, o, c),
                                                    c,
                                                    _f(rec.get("preclose")),
                                                    vol,
                                                    amt,
                                                    _f(rec.get("turn")),
                                                    _f(rec.get("pctChg")),
                                                    _f(rec.get("peTTM")),
                                                    _f(rec.get("pbMRQ")),
                                                    _f(rec.get("psTTM")),
                                                    int(_f(rec.get("isST")) or 0),
                                                    dt,
                                                    "vendor_native",
                                                    "baostock_gap_backfill",
                                                    None,
                                                )
                                            )
                                        if include_adjust_factors:
                                            rs_af = bs.query_adjust_factor(
                                                code=bs_code,
                                                start_date=af_start,
                                                end_date=end_date,
                                            )
                                            while rs_af.error_code == "0" and rs_af.next():
                                                af_rec = rs_af.get_row_data()
                                                if len(af_rec) < 3:
                                                    continue
                                                af_dt = str(af_rec[1] or "")[:10]
                                                fore_af = _f(af_rec[2])
                                                back_af = _f(af_rec[3]) if len(af_rec) > 3 else None
                                                if not af_dt or fore_af is None or fore_af <= 0:
                                                    continue
                                                cum_af = (
                                                    back_af
                                                    if (back_af is not None and back_af > 0)
                                                    else fore_af
                                                )
                                                factor_buf.append(
                                                    (
                                                        sym,
                                                        af_dt,
                                                        fore_af,
                                                        cum_af,
                                                        af_dt,
                                                        None,
                                                        None,
                                                        None,
                                                        "baostock_fore_v1",
                                                        af_dt,
                                                        "vendor_native",
                                                        "baostock",
                                                        None,
                                                    )
                                                )
                                        stocks_done += 1
                                        break
                                    except (TimeoutError, OSError) as exc:
                                        if attempt == 0:
                                            log.warning(
                                                "baostock_socket_retry sym=%s error=%s", sym, exc
                                            )
                                            _baostock_reconnect(bs)
                                            continue
                                        errors.append(f"{sym}:{type(exc).__name__}")
                                    except Exception as exc:  # noqa: BLE001
                                        errors.append(f"{sym}:{type(exc).__name__}")
                                        break
                                if idx % max(1, int(batch_size)) == 0:
                                    _flush(bar_buf, factor_buf)
                        finally:
                            try:
                                bs.logout()
                            except Exception as exc:  # noqa: BLE001
                                log.debug("baostock_logout_ignored error=%s", exc)
                finally:
                    socket.setdefaulttimeout(prev_timeout)

        if bj_syms:
            bj_fn = bj_fetcher or _fetch_bj_bars_tencent
            for idx, sym in enumerate(bj_syms, 1):
                try:
                    rows = bj_fn(sym, start_date, end_date)
                    bar_buf.extend(r for r in rows if str(r[1])[:10] in target_set)
                    stocks_done += 1
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{sym}:{type(exc).__name__}")
                if idx % max(1, int(batch_size)) == 0:
                    _flush(bar_buf, factor_buf)
                if bj_fetcher is None:
                    time.sleep(0.02)

        _flush(bar_buf, factor_buf)

        if total_bars > 0:
            run.set_watermark("bars_daily_raw:a_share_gap_backfill", end_date, total_bars, "ok")
        if total_factors > 0:
            run.set_watermark("adjustment_factors:a_share_daily", end_date, total_factors, "ok")
        run.set_status("succeeded" if (total_bars > 0 or total_factors > 0) else "empty")
        run.set_detail("stocks_processed", stocks_done)
        run.set_detail("error_count", len(errors))

    return {
        "status": "succeeded" if (total_bars > 0 or total_factors > 0) else "empty",
        "run_id": run.run_id,
        "missing_dates": dates_list,
        "bars_written": total_bars,
        "factors_written": total_factors,
        "stocks_processed": stocks_done,
        "error_count": len(errors),
        "errors": errors[:15],
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }


def sync_recent_adjustment_factors(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    start_date: str | None = None,
    end_date: str | None = None,
    max_stocks: int | None = None,
    batch_size: int = 250,
    factor_fetcher: Callable[[str, str, str], list[tuple[Any, ...]]] | None = None,
) -> dict[str, Any]:
    """Incrementally update `adjustment_factors` from its current max date to `end_date`."""
    strip_proxies()
    t0 = time.monotonic()
    ensure_databases(db_path=db_path)

    with connect_research(db_path=db_path, readonly=True) as conn:
        if end_date is None:
            end_date = _latest_benchmark_date(conn)
        if start_date is None:
            row = conn.execute("SELECT MAX(trade_date) FROM adjustment_factors").fetchone()
            start_date = (
                str(row[0])[:10]
                if (row and row[0])
                else (date.fromisoformat(end_date) - timedelta(days=14)).isoformat()
            )
        symbols = [str(r[0]) for r in conn.execute("""
                SELECT DISTINCT symbol FROM dim_assets
                WHERE asset_type = 'stock' AND exchange IN ('SH', 'SZ')
                ORDER BY symbol
                """).fetchall()]

    if start_date > end_date:
        return {
            "status": "up_to_date",
            "window": f"{start_date}..{end_date}",
            "factors_written": 0,
            "elapsed_seconds": round(time.monotonic() - t0, 2),
        }

    if max_stocks is not None and max_stocks > 0:
        symbols = symbols[: int(max_stocks)]

    buf: list[tuple[Any, ...]] = []
    written = 0
    errors: list[str] = []

    run = LakeIngestRun(
        "recent_adjustment_factors",
        mode="incremental",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
        detail={"window": f"{start_date}..{end_date}"},
    )

    def _flush() -> None:
        nonlocal written
        if not buf:
            return
        with run.write_transaction() as conn:
            batch_w = upsert_many(conn, "adjustment_factors", ADJ_FACTOR_COLS, buf)
        written += batch_w
        if batch_w > 0:
            af_dates = [str(r[1])[:10] for r in buf if r[1]]
            run.add_rows(
                "adjustment_factors",
                written=batch_w,
                read=len(buf),
                min_date=min(af_dates) if af_dates else start_date,
                max_date=max(af_dates) if af_dates else end_date,
            )
        buf.clear()

    with run:
        if factor_fetcher is not None:
            for idx, sym in enumerate(symbols, 1):
                try:
                    buf.extend(factor_fetcher(sym, start_date, end_date))
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{sym}:{type(exc).__name__}")
                if idx % max(1, int(batch_size)) == 0:
                    _flush()
        else:
            import baostock as bs

            prev_timeout = socket.getdefaulttimeout()
            socket.setdefaulttimeout(15.0)
            try:
                lg = bs.login()
                if getattr(lg, "error_code", "1") != "0":
                    err_msg = f"baostock_login:{getattr(lg, 'error_msg', 'failed')}"
                    run.set_status("failed")
                    run.set_detail("error", err_msg)
                    return {
                        "status": "failed",
                        "run_id": run.run_id,
                        "error": err_msg,
                        "factors_written": 0,
                    }
                try:
                    for idx, sym in enumerate(symbols, 1):
                        bs_code = to_bs_code(sym)
                        if not bs_code:
                            continue
                        if idx > 1 and idx % 500 == 0:
                            _baostock_reconnect(bs)
                        for attempt in range(2):
                            try:
                                rs_af = bs.query_adjust_factor(
                                    code=bs_code, start_date=start_date, end_date=end_date
                                )
                                if getattr(rs_af, "error_code", "1") != "0" and attempt == 0:
                                    _baostock_reconnect(bs)
                                    continue
                                while rs_af.error_code == "0" and rs_af.next():
                                    rec = rs_af.get_row_data()
                                    if len(rec) < 3:
                                        continue
                                    af_dt = str(rec[1] or "")[:10]
                                    fore_af = _f(rec[2])
                                    back_af = _f(rec[3]) if len(rec) > 3 else None
                                    if not af_dt or fore_af is None or fore_af <= 0:
                                        continue
                                    cum_af = (
                                        back_af
                                        if (back_af is not None and back_af > 0)
                                        else fore_af
                                    )
                                    buf.append(
                                        (
                                            sym,
                                            af_dt,
                                            fore_af,
                                            cum_af,
                                            af_dt,
                                            None,
                                            None,
                                            None,
                                            "baostock_fore_v1",
                                            af_dt,
                                            "vendor_native",
                                            "baostock",
                                            None,
                                        )
                                    )
                                break
                            except (TimeoutError, OSError) as exc:
                                if attempt == 0:
                                    _baostock_reconnect(bs)
                                    continue
                                errors.append(f"{sym}:{type(exc).__name__}")
                            except Exception as exc:  # noqa: BLE001
                                errors.append(f"{sym}:{type(exc).__name__}")
                                break
                        if idx % max(1, int(batch_size)) == 0:
                            _flush()
                finally:
                    try:
                        bs.logout()
                    except Exception as exc:  # noqa: BLE001
                        log.debug("baostock_logout_ignored error=%s", exc)
            finally:
                socket.setdefaulttimeout(prev_timeout)

        _flush()
        run.set_watermark("adjustment_factors:a_share_daily", end_date, written, "ok")
        run.set_status("succeeded")
        run.set_detail("stocks_checked", len(symbols))
        run.set_detail("error_count", len(errors))

    return {
        "status": "succeeded",
        "run_id": run.run_id,
        "window": f"{start_date}..{end_date}",
        "stocks_checked": len(symbols),
        "factors_written": written,
        "error_count": len(errors),
        "errors": errors[:10],
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }


# ---------------------------------------------------------------------------
# P0.2 + P1.4: Domestic Commodity / Index / Bond Futures & SGE/FRED Spot
# ---------------------------------------------------------------------------


def _default_futures_main_fetch(sina_code: str, start_yyyymmdd: str) -> Any:
    import akshare as ak

    return ak.futures_main_sina(symbol=sina_code, start_date=start_yyyymmdd)


def _default_sge_spot_fetch(symbol: str) -> Any:
    import akshare as ak

    return ak.spot_hist_sge(symbol=symbol)


def _default_fred_csv_fetch(series_id: str) -> list[tuple[str, float]]:
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    raw = _no_proxy_get(url, timeout=15.0).decode("utf-8", errors="replace")
    out: list[tuple[str, float]] = []
    reader = csv.reader(io.StringIO(raw))
    next(reader, None)
    for row in reader:
        if len(row) < 2:
            continue
        dt = str(row[0]).strip()[:10]
        val = _f(row[1])
        if len(dt) == 10 and val is not None:
            out.append((dt, val))
    return out


def sync_futures_and_spot_incremental(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    lookback_days: int = 30,
    include_spot: bool = True,
    include_fred: bool = True,
    specs: Sequence[tuple[str, str, str, str, str]] = DOMESTIC_FUTURES_SPECS,
    futures_fetcher: Callable[[str, str], Any] | None = None,
    sge_fetcher: Callable[[str], Any] | None = None,
    fred_fetcher: Callable[[str], list[tuple[str, float]]] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Sync all 16 domestic futures mains (`derivatives_daily_raw`) + SGE/FRED spot fundamentals."""
    strip_proxies()
    t0 = time.monotonic()
    ensure_databases(db_path=db_path)
    ref_today = today or _shanghai_today()
    today_str = ref_today.isoformat()
    start_yyyymmdd = (ref_today - timedelta(days=max(7, int(lookback_days)))).strftime("%Y%m%d")

    fut_fn = futures_fetcher or _default_futures_main_fetch
    dim_rows: list[tuple[Any, ...]] = []
    deriv_rows: list[tuple[Any, ...]] = []
    spot_rows: list[tuple[Any, ...]] = []
    errors: list[str] = []
    latest_fut_date: str | None = None

    for canonical, sina_code, name, exchange, category in specs:
        dim_rows.append(
            (
                canonical,
                sina_code,
                name,
                "futures",
                exchange,
                "NA",
                None,
                None,
                None,
                None,
                0,
                0,
                category,
                today_str,
                "akshare_futures_main_sina",
                json.dumps({"sina_code": sina_code, "category": category}, ensure_ascii=False),
            )
        )
        try:
            df = fut_fn(sina_code, start_yyyymmdd)
            if df is None or getattr(df, "empty", True):
                continue
            prev_c: float | None = None
            for _, r in df.iterrows():
                dt = str(r.get("日期") or r.get("date") or "")[:10]
                c = _f(r.get("收盘价") if "收盘价" in r else r.get("close"))
                if len(dt) != 10 or c is None or c <= 0:
                    continue
                o = _f(r.get("开盘价") if "开盘价" in r else r.get("open")) or c
                h = _f(r.get("最高价") if "最高价" in r else r.get("high")) or c
                lo = _f(r.get("最低价") if "最低价" in r else r.get("low")) or c
                settle = _f(r.get("动态结算价") if "动态结算价" in r else r.get("settle"))
                if settle is not None and settle <= 0:
                    settle = None
                vol = _f(r.get("成交量") if "成交量" in r else r.get("volume"))
                oi = _f(r.get("持仓量") if "持仓量" in r else r.get("open_interest"))
                pct = round((c / prev_c - 1.0) * 100.0, 4) if (prev_c and prev_c > 0) else None
                deriv_rows.append(
                    (
                        canonical,
                        dt,
                        "futures",
                        o,
                        max(h, o, c),
                        min(lo, o, c),
                        c,
                        settle,
                        vol,
                        oi,
                        None,
                        pct,
                        dt,
                        "exchange_close",
                        "akshare_futures_main_sina",
                        json.dumps({"category": category}, ensure_ascii=False),
                    )
                )
                prev_c = c
                if latest_fut_date is None or dt > latest_fut_date:
                    latest_fut_date = dt
        except Exception as exc:  # noqa: BLE001
            log.warning("futures_main_sync_failed symbol=%s error=%s", canonical, exc)
            errors.append(f"fut:{canonical}:{type(exc).__name__}")
        if futures_fetcher is None:
            time.sleep(0.05)

    # SGE Gold & Silver spot
    if include_spot:
        sge_fn = sge_fetcher or _default_sge_spot_fetch
        for sge_sym, sid, comm, unit, src_tag in (
            ("Au99.99", "CN_SGE_GOLD_SPOT", "gold", "cny_gram", "akshare_sge_gold"),
            ("Ag(T+D)", "CN_SGE_SILVER_SPOT", "silver", "cny_kg", "akshare_sge_silver"),
        ):
            try:
                sdf = sge_fn(sge_sym)
                if sdf is None or getattr(sdf, "empty", True):
                    continue
                tail_df = sdf.tail(max(30, int(lookback_days)))
                for _, r in tail_df.iterrows():
                    dt = str(r.get("date") or r.get("日期") or "")[:10]
                    val = _f(r.get("close") if "close" in r else r.get("收盘价"))
                    if len(dt) != 10 or val is None or val <= 0 or dt > today_str:
                        continue
                    spot_rows.append(
                        (
                            sid,
                            dt,
                            dt,
                            "exchange_close",
                            comm,
                            "spot_price",
                            val,
                            unit,
                            json.dumps({"sge_symbol": sge_sym}),
                            src_tag,
                        )
                    )
            except Exception as exc:  # noqa: BLE001
                log.warning("sge_spot_sync_failed symbol=%s error=%s", sge_sym, exc)
                errors.append(f"sge:{sge_sym}:{type(exc).__name__}")

    # FRED WTI & Brent spot
    if include_fred:
        fred_fn = fred_fetcher or _default_fred_csv_fetch
        cutoff_str = (ref_today - timedelta(days=max(45, int(lookback_days) * 2))).isoformat()
        for fred_id, sid, comm in (
            ("DCOILWTICO", "GLOBAL_WTI_CRUDE_SPOT", "crude_wti"),
            ("DCOILBRENTEU", "GLOBAL_BRENT_FRED_SPOT", "crude_brent"),
        ):
            try:
                pts = fred_fn(fred_id)
                for dt, val in pts:
                    if dt < cutoff_str or dt > today_str:
                        continue
                    spot_rows.append(
                        (
                            sid,
                            dt,
                            dt,
                            "official_release",
                            comm,
                            "spot_price",
                            val,
                            "usd_bbl",
                            json.dumps({"fred_series": fred_id}),
                            f"fred:{fred_id}",
                        )
                    )
            except Exception as exc:  # noqa: BLE001
                log.warning("fred_spot_sync_failed series=%s error=%s", fred_id, exc)
                errors.append(f"fred:{fred_id}:{type(exc).__name__}")

    written_dim = 0
    written_deriv = 0
    written_spot = 0
    written_macro = 0
    with LakeIngestRun(
        "futures_and_spot_daily",
        mode="incremental",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
    ) as run:
        with run.write_transaction() as conn:
            if dim_rows:
                written_dim = upsert_many(conn, "dim_assets", DIM_ASSET_COLS, dim_rows)
            if deriv_rows:
                written_deriv = upsert_many(conn, "derivatives_daily_raw", DERIV_COLS, deriv_rows)
            if spot_rows:
                written_spot = upsert_many(
                    conn, "commodity_spot_fundamentals_pit", SPOT_COLS, spot_rows
                )
            # Re-derive futures->spot/macro mirrors so `commodity_spot_fundamentals_pit` stays in sync
            d_macro, d_spot = _derive_spread_and_futures_series(conn, ref_today)
            if d_macro:
                written_macro = upsert_many(
                    conn,
                    "macro_series_pit",
                    MACRO_COLS,
                    [tuple(r.get(c) for c in MACRO_COLS) for r in d_macro],
                )
            if d_spot:
                written_spot += upsert_many(
                    conn,
                    "commodity_spot_fundamentals_pit",
                    SPOT_COLS,
                    [tuple(r.get(c) for c in SPOT_COLS) for r in d_spot],
                )
        if written_dim > 0:
            run.add_rows("dim_assets", written=written_dim, read=len(dim_rows), max_date=today_str)
        if written_deriv > 0:
            d_dates = [str(r[2])[:10] for r in deriv_rows if r[2]]
            run.add_rows(
                "derivatives_daily_raw",
                written=written_deriv,
                read=len(deriv_rows),
                min_date=min(d_dates) if d_dates else latest_fut_date,
                max_date=max(d_dates) if d_dates else latest_fut_date,
            )
            if latest_fut_date:
                run.set_watermark(
                    "derivatives_daily_raw:domestic_futures_main",
                    latest_fut_date,
                    written_deriv,
                    "ok",
                )
        if written_spot > 0:
            s_dates = [str(r[1])[:10] for r in spot_rows if r[1]]
            run.add_rows(
                "commodity_spot_fundamentals_pit",
                written=written_spot,
                read=len(spot_rows) + len(d_spot),
                min_date=min(s_dates) if s_dates else (latest_fut_date or today_str),
                max_date=max(s_dates) if s_dates else (latest_fut_date or today_str),
            )
            run.set_watermark(
                "commodity_spot_fundamentals_pit:daily_spot",
                latest_fut_date or today_str,
                written_spot,
                "ok",
            )
        if written_macro > 0:
            m_dates = [
                str(r.get("business_date") or "")[:10] for r in d_macro if r.get("business_date")
            ]
            run.add_rows(
                "macro_series_pit",
                written=written_macro,
                read=len(d_macro),
                min_date=min(m_dates) if m_dates else today_str,
                max_date=max(m_dates) if m_dates else today_str,
            )
        run.set_status("succeeded" if (written_deriv or written_spot) else "empty")
        run.set_detail("error_count", len(errors))

    return {
        "status": "succeeded" if (written_deriv or written_spot) else "empty",
        "run_id": run.run_id,
        "dim_assets_upserted": written_dim,
        "derivatives_rows_written": written_deriv,
        "spot_rows_written": written_spot,
        "derived_macro_rows_written": written_macro,
        "latest_futures_date": latest_fut_date,
        "errors": errors[:15],
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }


# ---------------------------------------------------------------------------
# P1.1: Global Commodities (XAUUSD, XAGUSD, BRENT, LMECU, WTI, GC.CMX, COMEXSI)
# ---------------------------------------------------------------------------


def _default_sina_global_kline(sina_sym: str) -> list[dict[str, Any]]:
    url = (
        "https://stock2.finance.sina.com.cn/futures/api/jsonp.php/"
        f"var%20x=/GlobalFuturesService.getGlobalFuturesDailyKLine?symbol={sina_sym}"
    )
    raw = _no_proxy_get(
        url, timeout=12.0, headers={"Referer": "https://finance.sina.com.cn"}
    ).decode("utf-8", errors="replace")
    if "[" not in raw or "]" not in raw:
        return []
    arr = json.loads(raw[raw.index("[") : raw.rindex("]") + 1])
    return arr if isinstance(arr, list) else []


def sync_global_commodities_incremental(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    lookback_days: int = 90,
    specs: Sequence[tuple[str, str, str, str, str, str, str]] = GLOBAL_COMMODITY_SPECS,
    fetcher: Callable[[str], list[dict[str, Any]]] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Sync global precious metals & commodities into `dim_assets`, `bars_daily_raw`, and spot table."""
    strip_proxies()
    t0 = time.monotonic()
    ensure_databases(db_path=db_path)
    ref_today = today or _shanghai_today()
    today_str = ref_today.isoformat()
    fn = fetcher or _default_sina_global_kline

    dim_rows: list[tuple[Any, ...]] = []
    bar_rows: list[tuple[Any, ...]] = []
    spot_rows: list[tuple[Any, ...]] = []
    errors: list[str] = []
    latest_date: str | None = None

    for canonical, sina_sym, name, exchange, spot_sid, comm_tag, unit in specs:
        dim_rows.append(
            (
                canonical,
                sina_sym,
                name,
                "commodity",
                exchange,
                "NA",
                None,
                None,
                None,
                None,
                0,
                0,
                comm_tag,
                today_str,
                "sina_global_futures",
                json.dumps({"sina_symbol": sina_sym, "unit": unit}, ensure_ascii=False),
            )
        )
        try:
            arr = fn(sina_sym)
            if not arr:
                continue
            window = arr[-max(30, int(lookback_days)) :] if lookback_days > 0 else arr
            prev_c: float | None = None
            for item in window:
                if not isinstance(item, dict):
                    continue
                dt = str(item.get("date") or "")[:10]
                c = _f(item.get("close"))
                if len(dt) != 10 or c is None or c <= 0:
                    continue
                o = _f(item.get("open")) or c
                h = _f(item.get("high")) or c
                lo = _f(item.get("low")) or c
                vol = _f(item.get("volume"))
                pct = round((c / prev_c - 1.0) * 100.0, 4) if (prev_c and prev_c > 0) else None
                bar_rows.append(
                    (
                        canonical,
                        dt,
                        "commodity",
                        o,
                        max(h, o, c),
                        min(lo, o, c),
                        c,
                        prev_c,
                        vol,
                        None,
                        None,
                        pct,
                        None,
                        None,
                        None,
                        0,
                        dt,
                        "exchange_close",
                        "sina_global_futures",
                        json.dumps({"sina_symbol": sina_sym, "unit": unit}),
                    )
                )
                spot_rows.append(
                    (
                        spot_sid,
                        dt,
                        dt,
                        "exchange_close",
                        comm_tag,
                        "spot_price",
                        c,
                        unit,
                        json.dumps({"symbol": canonical, "sina_symbol": sina_sym}),
                        "sina_global_futures",
                    )
                )
                prev_c = c
                if latest_date is None or dt > latest_date:
                    latest_date = dt
        except Exception as exc:  # noqa: BLE001
            log.warning("global_commodity_sync_failed symbol=%s error=%s", canonical, exc)
            errors.append(f"{canonical}:{type(exc).__name__}")
        if fetcher is None:
            time.sleep(0.05)

    written_bars = 0
    written_spot = 0
    with LakeIngestRun(
        "global_commodities_daily",
        mode="incremental",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
    ) as run:
        written_dim = 0
        with run.write_transaction() as conn:
            if dim_rows:
                written_dim = upsert_many(conn, "dim_assets", DIM_ASSET_COLS, dim_rows)
            if bar_rows:
                written_bars = upsert_many(conn, "bars_daily_raw", BAR_COLS, bar_rows)
            if spot_rows:
                written_spot = upsert_many(
                    conn, "commodity_spot_fundamentals_pit", SPOT_COLS, spot_rows
                )
        if written_dim > 0:
            run.add_rows("dim_assets", written=written_dim, read=len(dim_rows), max_date=today_str)
        if written_bars > 0:
            b_dates = [str(r[1])[:10] for r in bar_rows if r[1]]
            run.add_rows(
                "bars_daily_raw",
                written=written_bars,
                read=len(bar_rows),
                min_date=min(b_dates) if b_dates else latest_date,
                max_date=max(b_dates) if b_dates else latest_date,
            )
            if latest_date:
                run.set_watermark(
                    "bars_daily_raw:global_commodities", latest_date, written_bars, "ok"
                )
        if written_spot > 0:
            s_dates = [str(r[1])[:10] for r in spot_rows if r[1]]
            run.add_rows(
                "commodity_spot_fundamentals_pit",
                written=written_spot,
                read=len(spot_rows),
                min_date=min(s_dates) if s_dates else latest_date,
                max_date=max(s_dates) if s_dates else latest_date,
            )
        run.set_status("succeeded" if written_bars > 0 else "empty")
        run.set_detail("error_count", len(errors))

    return {
        "status": "succeeded" if written_bars > 0 else "empty",
        "run_id": run.run_id,
        "bars_written": written_bars,
        "spot_rows_written": written_spot,
        "latest_date": latest_date,
        "errors": errors,
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }


# ---------------------------------------------------------------------------
# P1.2: Full-Market A-Share ETFs + Exchange Fund NAV & Active Convertible Bonds
# ---------------------------------------------------------------------------


def _normalize_cn_prefixed_symbol(raw_sym: str) -> tuple[str, str, str] | None:
    s = str(raw_sym or "").strip().lower()
    if len(s) >= 8 and s[:2] in {"sh", "sz", "bj"}:
        exch = s[:2].upper()
        code = s[2:]
        return f"{code}.{exch}", code, exch
    return None


def sync_all_etfs_and_fund_nav_incremental(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    trade_date: str | None = None,
    etf_spot_fetcher: Callable[[], Any] | None = None,
    fund_nav_fetcher: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    """Sync all active A-share ETFs (~1,750) into `bars_daily_raw` and exchange ETF NAVs into `fund_records_pit`."""
    strip_proxies()
    t0 = time.monotonic()
    ensure_databases(db_path=db_path)

    with connect_research(db_path=db_path, readonly=True) as conn:
        eff_date = trade_date or _latest_benchmark_date(conn)

    dim_rows: list[tuple[Any, ...]] = []
    bar_rows: list[tuple[Any, ...]] = []
    fund_rows: list[tuple[Any, ...]] = []
    errors: list[str] = []

    try:
        if etf_spot_fetcher is not None:
            df_etf = etf_spot_fetcher()
        else:
            import akshare as ak

            df_etf = ak.fund_etf_category_sina(symbol="ETF基金")
        if df_etf is not None and not getattr(df_etf, "empty", True):
            for _, r in df_etf.iterrows():
                parsed = _normalize_cn_prefixed_symbol(r.get("代码") or r.get("symbol") or "")
                if parsed is None:
                    continue
                sym, code, exch = parsed
                name = str(r.get("名称") or r.get("name") or sym).strip()
                close = _f(r.get("最新价") if "最新价" in r else r.get("trade"))
                if close is None or close <= 0:
                    continue
                open_px = _f(r.get("今开") if "今开" in r else r.get("open"))
                high_px = _f(r.get("最高") if "最高" in r else r.get("high"))
                low_px = _f(r.get("最低") if "最低" in r else r.get("low"))
                preclose = _f(r.get("昨收") if "昨收" in r else r.get("settlement"))
                vol = _f(r.get("成交量") if "成交量" in r else r.get("volume"))
                amt = _f(r.get("成交额") if "成交额" in r else r.get("amount"))
                pct = _f(r.get("涨跌幅") if "涨跌幅" in r else r.get("changepercent"))
                if open_px is None or open_px <= 0:
                    open_px = close
                if high_px is None or high_px <= 0:
                    high_px = close
                if low_px is None or low_px <= 0:
                    low_px = close
                dim_rows.append(
                    (
                        sym,
                        code,
                        name,
                        "etf",
                        exch,
                        "NA",
                        None,
                        None,
                        None,
                        None,
                        0,
                        0,
                        "all_etf",
                        eff_date,
                        "akshare_sina_etf_category",
                        None,
                    )
                )
                if (vol is None or vol <= 0) and (amt is None or amt <= 0):
                    continue
                bar_rows.append(
                    (
                        sym,
                        eff_date,
                        "etf",
                        open_px,
                        max(high_px, open_px, close),
                        min(low_px, open_px, close),
                        close,
                        preclose,
                        vol,
                        amt,
                        None,
                        pct,
                        None,
                        None,
                        None,
                        0,
                        eff_date,
                        "exchange_close",
                        "akshare_sina_etf_category",
                        None,
                    )
                )
    except Exception as exc:  # noqa: BLE001
        log.warning("all_etf_sync_failed error=%s", exc)
        errors.append(f"etf_spot:{type(exc).__name__}")

    # Exchange ETF NAVs -> fund_records_pit
    try:
        if fund_nav_fetcher is not None:
            df_nav = fund_nav_fetcher()
        else:
            import akshare as ak

            nav_fn = getattr(ak, "fund_exchange_nav_em", None) or getattr(
                ak, "fund_etf_fund_daily_em", None
            )
            df_nav = nav_fn() if callable(nav_fn) else None
        if df_nav is not None and not getattr(df_nav, "empty", True):
            cols = list(df_nav.columns)
            unit_col = next((c for c in cols if "单位净值" in str(c)), None)
            acc_col = next((c for c in cols if "累计净值" in str(c)), None)
            code_col = next((c for c in cols if "代码" in str(c)), None)
            name_col = next((c for c in cols if "简称" in str(c) or "名称" in str(c)), None)
            # Extract business date from column header if present (e.g., "2026-12-18-单位净值")
            nav_date = eff_date
            if unit_col and len(str(unit_col)) >= 10 and str(unit_col)[:4].isdigit():
                nav_date = str(unit_col)[:10]
            if code_col and unit_col:
                for _, r in df_nav.iterrows():
                    raw_code = str(r.get(code_col) or "").strip().zfill(6)
                    if len(raw_code) != 6 or not raw_code.isdigit():
                        continue
                    exch = "SH" if raw_code.startswith(("5", "6")) else "SZ"
                    sym = f"{raw_code}.{exch}"
                    u_nav = _f(r.get(unit_col))
                    a_nav = _f(r.get(acc_col)) if acc_col else None
                    if u_nav is None or u_nav <= 0:
                        continue
                    fund_rows.append(
                        (
                            sym,
                            nav_date,
                            nav_date,
                            "official_release",
                            "nav",
                            "default",
                            u_nav,
                            a_nav,
                            None,
                            json.dumps(
                                {
                                    "name": str(r.get(name_col) or "") if name_col else "",
                                    "code": raw_code,
                                },
                                ensure_ascii=False,
                            ),
                            "akshare_fund_exchange_nav_em",
                        )
                    )
    except Exception as exc:  # noqa: BLE001
        log.warning("fund_nav_sync_failed error=%s", exc)
        errors.append(f"fund_nav:{type(exc).__name__}")

    written_bars = 0
    written_funds = 0
    with LakeIngestRun(
        "all_etfs_and_fund_nav_daily",
        mode="incremental",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
    ) as run:
        written_dim = 0
        with run.write_transaction() as conn:
            if dim_rows:
                written_dim = upsert_many(conn, "dim_assets", DIM_ASSET_COLS, dim_rows)
            if bar_rows:
                written_bars = upsert_many(conn, "bars_daily_raw", BAR_COLS, bar_rows)
            if fund_rows:
                written_funds = upsert_many(conn, "fund_records_pit", FUND_RECORD_COLS, fund_rows)
        if written_dim > 0:
            run.add_rows("dim_assets", written=written_dim, read=len(dim_rows), max_date=eff_date)
        if written_bars > 0:
            run.add_rows(
                "bars_daily_raw",
                written=written_bars,
                read=len(bar_rows),
                min_date=eff_date,
                max_date=eff_date,
            )
            run.set_watermark("bars_daily_raw:all_etf_daily", eff_date, written_bars, "ok")
        if written_funds > 0:
            run.add_rows(
                "fund_records_pit",
                written=written_funds,
                read=len(fund_rows),
                min_date=eff_date,
                max_date=eff_date,
            )
            run.set_watermark("fund_records_pit:etf_nav_daily", eff_date, written_funds, "ok")
        run.set_status("succeeded" if (written_bars or written_funds) else "empty")
        run.set_detail("error_count", len(errors))

    return {
        "status": "succeeded" if (written_bars or written_funds) else "empty",
        "run_id": run.run_id,
        "trade_date": eff_date,
        "etf_dim_upserted": len(dim_rows),
        "etf_bars_written": written_bars,
        "fund_nav_rows_written": written_funds,
        "errors": errors,
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }


def _fetch_sina_cb_rows_paginated(max_pages: int = 12) -> list[dict[str, Any]]:
    """Fetch active A-share convertible bonds via Sina Market_Center with per-page retries."""
    out: list[dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        url = (
            "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
            f"Market_Center.getHQNodeData?page={page}&num=80&sort=symbol&asc=1&node=hskzz_z"
        )
        arr: list[dict[str, Any]] | None = None
        for attempt in range(3):
            try:
                raw = _no_proxy_get(
                    url,
                    timeout=10.0,
                    headers={"Referer": "https://vip.stock.finance.sina.com.cn/mkt/"},
                ).decode("gbk", errors="replace")
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    arr = parsed
                    break
            except Exception as exc:  # noqa: BLE001
                log.debug("sina_cb_page_retry page=%d attempt=%d error=%s", page, attempt + 1, exc)
                time.sleep(0.4 * (attempt + 1))
        if not arr:
            break
        out.extend(item for item in arr if isinstance(item, dict))
        if len(arr) < 80:
            break
        time.sleep(0.05)
    return out


def sync_convertible_bonds_incremental(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    trade_date: str | None = None,
    cb_spot_fetcher: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    """Sync all active A-share convertible bonds into `dim_assets` and `bond_daily_raw`."""
    strip_proxies()
    t0 = time.monotonic()
    ensure_databases(db_path=db_path)

    with connect_research(db_path=db_path, readonly=True) as conn:
        eff_date = trade_date or _latest_benchmark_date(conn)

    dim_rows: list[tuple[Any, ...]] = []
    bond_rows: list[tuple[Any, ...]] = []
    errors: list[str] = []

    rows_iter: list[dict[str, Any]] = []
    try:
        if cb_spot_fetcher is not None:
            df_cb = cb_spot_fetcher()
            if df_cb is not None and not getattr(df_cb, "empty", True):
                rows_iter = [dict(r) for _, r in df_cb.iterrows()]
        else:
            rows_iter = _fetch_sina_cb_rows_paginated()
            if not rows_iter:
                import akshare as ak

                cb_fn = getattr(ak, "bond_cb_realtime_sina", None) or getattr(
                    ak, "bond_zh_hs_cov_spot", None
                )
                df_cb = cb_fn() if callable(cb_fn) else None
                if df_cb is not None and not getattr(df_cb, "empty", True):
                    rows_iter = [dict(r) for _, r in df_cb.iterrows()]
    except Exception as exc:  # noqa: BLE001
        log.warning("convertible_bonds_sync_failed error=%s", exc)
        errors.append(f"cb_spot:{type(exc).__name__}")

    for r in rows_iter:
        parsed = _normalize_cn_prefixed_symbol(r.get("symbol") or r.get("代码") or "")
        if parsed is None:
            continue
        sym, code, exch = parsed
        name = str(r.get("name") or r.get("名称") or sym).strip()
        trade = _f(r.get("trade") if "trade" in r else r.get("最新价"))
        settle = _f(r.get("settlement") if "settlement" in r else r.get("昨收"))
        close = trade if (trade is not None and trade > 0) else settle
        if close is None or close <= 0:
            continue
        open_px = _f(r.get("open") if "open" in r else r.get("今开"))
        high_px = _f(r.get("high") if "high" in r else r.get("最高"))
        low_px = _f(r.get("low") if "low" in r else r.get("最低"))
        vol = _f(r.get("volume") if "volume" in r else r.get("成交量"))
        amt = _f(r.get("amount") if "amount" in r else r.get("成交额"))
        if open_px is None or open_px <= 0:
            open_px = close
        if high_px is None or high_px <= 0:
            high_px = close
        if low_px is None or low_px <= 0:
            low_px = close
        dim_rows.append(
            (
                sym,
                code,
                name,
                "bond",
                exch,
                "NA",
                None,
                None,
                None,
                None,
                0,
                0,
                "convertible_bond",
                eff_date,
                "akshare_bond_cb_sina",
                None,
            )
        )
        if (vol is None or vol <= 0) and (amt is None or amt <= 0):
            continue
        bond_rows.append(
            (
                sym,
                eff_date,
                "convertible",
                open_px,
                max(high_px, open_px, close),
                min(low_px, open_px, close),
                close,
                close,
                close,
                None,
                vol,
                amt,
                _f(r.get("conv_premium_pct")),
                eff_date,
                "exchange_close",
                "akshare_bond_cb_sina",
                json.dumps({"name": name, "settlement": settle}, ensure_ascii=False),
            )
        )

    written = 0
    with LakeIngestRun(
        "convertible_bonds_daily",
        mode="incremental",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
    ) as run:
        written_dim = 0
        with run.write_transaction() as conn:
            if dim_rows:
                written_dim = upsert_many(conn, "dim_assets", DIM_ASSET_COLS, dim_rows)
            if bond_rows:
                written = upsert_many(conn, "bond_daily_raw", BOND_COLS, bond_rows)
        if written_dim > 0:
            run.add_rows("dim_assets", written=written_dim, read=len(dim_rows), max_date=eff_date)
        if written > 0:
            run.add_rows(
                "bond_daily_raw",
                written=written,
                read=len(bond_rows),
                min_date=eff_date,
                max_date=eff_date,
            )
            run.set_watermark("bond_daily_raw:convertible_bonds_daily", eff_date, written, "ok")
        run.set_status("succeeded" if written > 0 else "empty")
        run.set_detail("error_count", len(errors))

    return {
        "status": "succeeded" if written > 0 else "empty",
        "run_id": run.run_id,
        "trade_date": eff_date,
        "cb_dim_upserted": len(dim_rows),
        "cb_bars_written": written,
        "errors": errors,
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }


# ---------------------------------------------------------------------------
# P1.3: Full-Market HK & US Equities Universe + Paginated Daily Snapshot + Backfill
# ---------------------------------------------------------------------------


def sync_overseas_equity_universe(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    research_web_root: Path | None = None,
) -> dict[str, Any]:
    """Import full-market HK (~2,800) & US (~21,500) stock catalogs from asset-directory into `dim_assets`."""
    ensure_databases(db_path=db_path)
    root = research_web_root or DEFAULT_RESEARCH_WEB_ROOT
    today_str = _shanghai_today().isoformat()
    dim_rows: list[tuple[Any, ...]] = []
    counts = {"hk_stock": 0, "us_stock": 0}

    for folder, asset_type, default_exch in (
        ("asset-directory-hk-stock", "hk_stock", "HKEX"),
        ("asset-directory-us-stock", "us_stock", "US"),
    ):
        idx_path = root / folder / "index.json"
        if not idx_path.is_file():
            continue
        try:
            payload = json.loads(idx_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            log.warning("overseas_universe_read_failed path=%s error=%s", idx_path, exc)
            continue
        as_of = (
            str(payload.get("as_of") or today_str)[:10] if isinstance(payload, dict) else today_str
        )
        items = payload.get("items", []) if isinstance(payload, dict) else payload
        for item in items:
            if not isinstance(item, dict):
                continue
            sym = str(item.get("asset") or "").strip().upper()
            code = str(item.get("code") or sym.split(".")[0]).strip()
            name = str(item.get("name") or sym).strip()
            if not sym or not code:
                continue
            exch = str(item.get("exchange") or default_exch).strip().upper() or default_exch
            listed = str(item.get("listed_date") or "").strip() or None
            if listed and len(listed) == 8 and listed.isdigit():
                listed = f"{listed[:4]}-{listed[4:6]}-{listed[6:8]}"
            dim_rows.append(
                (
                    sym,
                    code,
                    name,
                    asset_type,
                    exch,
                    "NA",
                    None,
                    None,
                    listed,
                    None,
                    0,
                    0,
                    str(item.get("security_type") or "ORD"),
                    as_of,
                    "rwb_asset_directory",
                    json.dumps(
                        {
                            "market": item.get("market"),
                            "currency": item.get("currency"),
                            "provider_code": item.get("provider_code"),
                        },
                        ensure_ascii=False,
                    ),
                )
            )
            counts[asset_type] += 1

    written = 0
    with LakeIngestRun(
        "overseas_equity_universe",
        mode="incremental",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
    ) as run:
        if dim_rows:
            with run.write_transaction() as conn:
                written = upsert_many(conn, "dim_assets", DIM_ASSET_COLS, dim_rows)
            if written > 0:
                run.add_rows(
                    "dim_assets",
                    written=written,
                    read=len(dim_rows),
                    max_date=today_str,
                )
            run.set_watermark("dim_assets:overseas_equities", today_str, written, "ok")
        run.set_status("succeeded" if written > 0 else "empty")

    return {
        "status": "succeeded" if written > 0 else "empty",
        "run_id": run.run_id,
        "written": written,
        **counts,
    }


def _default_sina_hk_page(page: int, page_size: int = 80) -> list[dict[str, Any]]:
    url = (
        "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
        f"Market_Center.getHKStockData?page={page}&num={page_size}&sort=symbol&asc=1&node=qbgg_hk&_s_r_a=init"
    )
    raw = _no_proxy_get(
        url, timeout=12.0, headers={"Referer": "https://vip.stock.finance.sina.com.cn/mkt/"}
    ).decode("gbk", errors="replace")
    arr = json.loads(raw)
    return arr if isinstance(arr, list) else []


def _default_sina_us_page(page: int, page_size: int = 60) -> tuple[int, list[dict[str, Any]]]:
    url = (
        "https://stock.finance.sina.com.cn/usstock/api/jsonp.php/"
        f"IO.XSRV2.CallbackList['x']/US_CategoryService.getList?page={page}&num={page_size}&sort=&asc=0&market=&id="
    )
    raw = _no_proxy_get(
        url, timeout=12.0, headers={"Referer": "https://finance.sina.com.cn/"}
    ).decode("gbk", errors="replace")
    if "{" not in raw or "}" not in raw:
        return 0, []
    obj = json.loads(raw[raw.index("{") : raw.rindex("}") + 1])
    total = int(obj.get("count") or 0)
    data = obj.get("data") or []
    return total, data if isinstance(data, list) else []


def sync_full_market_hk_us_daily(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    hk_trade_date: str | None = None,
    us_trade_date: str | None = None,
    markets: Sequence[str] = ("HK", "US"),
    max_hk_pages: int = 60,
    max_us_pages: int = 350,
    hk_page_fetcher: Callable[[int], list[dict[str, Any]]] | None = None,
    us_page_fetcher: Callable[[int], tuple[int, list[dict[str, Any]]]] | None = None,
    page_sleep_seconds: float = 0.04,
) -> dict[str, Any]:
    """Fetch full-market HK & US daily closing snapshots via paginated Sina bulk APIs."""
    strip_proxies()
    t0 = time.monotonic()
    ensure_databases(db_path=db_path)

    with connect_research(db_path=db_path, readonly=True) as conn:
        eff_hk_date = hk_trade_date or _latest_benchmark_date(conn, "HSI.HK")
        eff_us_date = us_trade_date or _latest_benchmark_date(conn, "SPX.US")

    mkt_set = {str(m).strip().upper() for m in markets}
    errors: list[str] = []
    hk_written = 0
    us_written = 0
    hk_bars: list[tuple[Any, ...]] = []
    hk_dims: list[tuple[Any, ...]] = []
    us_bars: list[tuple[Any, ...]] = []
    us_dims: list[tuple[Any, ...]] = []

    if "HK" in mkt_set:
        hk_fn = hk_page_fetcher or _default_sina_hk_page
        seen_hk: set[str] = set()
        for page in range(1, max(1, int(max_hk_pages)) + 1):
            try:
                arr = hk_fn(page)
            except Exception as exc:  # noqa: BLE001
                log.warning("sina_hk_page_failed page=%d error=%s", page, exc)
                errors.append(f"hk:p{page}:{type(exc).__name__}")
                break
            if not arr:
                break
            for item in arr:
                if not isinstance(item, dict):
                    continue
                code = str(item.get("symbol") or "").strip().zfill(5)
                if not code or not code.isdigit():
                    continue
                sym = f"{code}.HK"
                if sym in seen_hk:
                    continue
                close = _f(item.get("lasttrade"))
                if close is None or close <= 0:
                    continue
                open_px = _f(item.get("open")) or close
                high_px = _f(item.get("high")) or close
                low_px = _f(item.get("low")) or close
                preclose = _f(item.get("prevclose"))
                vol = _f(item.get("volume"))
                amt = _f(item.get("amount"))
                pct = _f(item.get("changepercent"))
                tick_dt = str(item.get("ticktime") or "").strip()
                bar_date = (
                    tick_dt[:10]
                    if (len(tick_dt) >= 10 and tick_dt[4] == "-" and tick_dt[7] == "-")
                    else eff_hk_date
                )
                name = str(item.get("name") or item.get("engname") or sym).strip()
                seen_hk.add(sym)
                hk_dims.append(
                    (
                        sym,
                        code,
                        name,
                        "hk_stock",
                        "HKEX",
                        "NA",
                        None,
                        None,
                        None,
                        None,
                        0,
                        0,
                        "hk_equity",
                        bar_date,
                        "sina_hk_market_center",
                        json.dumps(
                            {"engname": item.get("engname"), "currency": "HKD"}, ensure_ascii=False
                        ),
                    )
                )
                if (vol is None or vol <= 0) and (amt is None or amt <= 0):
                    continue
                hk_bars.append(
                    (
                        sym,
                        bar_date,
                        "hk_stock",
                        open_px,
                        max(high_px, open_px, close),
                        min(low_px, open_px, close),
                        close,
                        preclose,
                        vol,
                        amt,
                        None,
                        pct,
                        None,
                        None,
                        None,
                        0,
                        bar_date,
                        "exchange_close",
                        "sina_hk_market_center",
                        json.dumps({"currency": "HKD"}),
                    )
                )
            if len(arr) < 40:
                break
            if hk_page_fetcher is None and page_sleep_seconds > 0:
                time.sleep(page_sleep_seconds)

    if "US" in mkt_set:
        us_fn = us_page_fetcher or _default_sina_us_page
        seen_us: set[str] = set()
        total_reported = 0
        for page in range(1, max(1, int(max_us_pages)) + 1):
            try:
                total_cnt, arr = us_fn(page)
                if total_cnt > 0:
                    total_reported = total_cnt
            except Exception as exc:  # noqa: BLE001
                log.warning("sina_us_page_failed page=%d error=%s", page, exc)
                errors.append(f"us:p{page}:{type(exc).__name__}")
                break
            if not arr:
                break
            for item in arr:
                if not isinstance(item, dict):
                    continue
                ticker = str(item.get("symbol") or "").strip().upper()
                if not ticker:
                    continue
                sym = ticker if ticker.endswith(".US") else f"{ticker}.US"
                if sym in seen_us:
                    continue
                close = _f(item.get("price"))
                if close is None or close <= 0:
                    continue
                open_px = _f(item.get("open")) or close
                high_px = _f(item.get("high")) or close
                low_px = _f(item.get("low")) or close
                preclose = _f(item.get("preclose"))
                vol = _f(item.get("volume"))
                pct = _f(item.get("chg"))
                pe = _f(item.get("pe"))
                mkt = str(item.get("market") or "US").strip().upper() or "US"
                name = str(item.get("cname") or item.get("name") or sym).strip()
                seen_us.add(sym)
                us_dims.append(
                    (
                        sym,
                        ticker,
                        name,
                        "us_stock",
                        mkt,
                        "NA",
                        str(item.get("category") or "") or None,
                        None,
                        None,
                        None,
                        0,
                        0,
                        "us_equity",
                        eff_us_date,
                        "sina_us_category",
                        json.dumps(
                            {
                                "engname": item.get("name"),
                                "currency": "USD",
                                "mktcap": _f(item.get("mktcap")),
                            },
                            ensure_ascii=False,
                        ),
                    )
                )
                if vol is None or vol <= 0:
                    continue
                us_bars.append(
                    (
                        sym,
                        eff_us_date,
                        "us_stock",
                        open_px,
                        max(high_px, open_px, close),
                        min(low_px, open_px, close),
                        close,
                        preclose,
                        vol,
                        None,
                        None,
                        pct,
                        pe if (pe is not None and pe > 0) else None,
                        None,
                        None,
                        0,
                        eff_us_date,
                        "exchange_close",
                        "sina_us_category",
                        json.dumps({"currency": "USD", "market": mkt}),
                    )
                )
            if len(arr) < 30 or (total_reported > 0 and page * len(arr) >= total_reported):
                break
            if us_page_fetcher is None and page_sleep_seconds > 0:
                time.sleep(page_sleep_seconds)

    with LakeIngestRun(
        "hk_us_full_market_daily",
        mode="incremental",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
        detail={"markets": sorted(mkt_set)},
    ) as run:
        if hk_bars or hk_dims:
            hk_dim_w = 0
            with run.write_transaction() as conn:
                if hk_dims:
                    hk_dim_w = upsert_many(conn, "dim_assets", DIM_ASSET_COLS, hk_dims)
                if hk_bars:
                    hk_written = upsert_many(conn, "bars_daily_raw", BAR_COLS, hk_bars)
            if hk_dim_w > 0:
                run.add_rows(
                    "dim_assets", written=hk_dim_w, read=len(hk_dims), max_date=eff_hk_date
                )
            if hk_written > 0:
                hk_dates = [str(r[1])[:10] for r in hk_bars if r[1]]
                max_hk_dt = max(hk_dates) if hk_dates else eff_hk_date
                run.add_rows(
                    "bars_daily_raw",
                    written=hk_written,
                    read=len(hk_bars),
                    min_date=min(hk_dates) if hk_dates else eff_hk_date,
                    max_date=max_hk_dt,
                )
                run.set_watermark("bars_daily_raw:hk_stock_daily", max_hk_dt, hk_written, "ok")

        if us_bars or us_dims:
            us_dim_w = 0
            with run.write_transaction() as conn:
                if us_dims:
                    us_dim_w = upsert_many(conn, "dim_assets", DIM_ASSET_COLS, us_dims)
                if us_bars:
                    us_written = upsert_many(conn, "bars_daily_raw", BAR_COLS, us_bars)
            if us_dim_w > 0:
                run.add_rows(
                    "dim_assets", written=us_dim_w, read=len(us_dims), max_date=eff_us_date
                )
            if us_written > 0:
                us_dates = [str(r[1])[:10] for r in us_bars if r[1]]
                run.add_rows(
                    "bars_daily_raw",
                    written=us_written,
                    read=len(us_bars),
                    min_date=min(us_dates) if us_dates else eff_us_date,
                    max_date=max(us_dates) if us_dates else eff_us_date,
                )
                run.set_watermark("bars_daily_raw:us_stock_daily", eff_us_date, us_written, "ok")

        run.set_status("succeeded" if (hk_written > 0 or us_written > 0) else "empty")
        run.set_detail("error_count", len(errors))

    return {
        "status": "succeeded" if (hk_written > 0 or us_written > 0) else "empty",
        "run_id": run.run_id,
        "hk_trade_date": eff_hk_date,
        "us_trade_date": eff_us_date,
        "hk_stocks_written": hk_written,
        "us_stocks_written": us_written,
        "error_count": len(errors),
        "errors": errors[:15],
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }


def _default_tencent_overseas_kline(symbol: str, lookback_days: int = 250) -> list[list[Any]]:
    code, exch = symbol.split(".", 1)
    candidates = (
        [f"hk{code.zfill(5)}"] if exch == "HK" else [f"us{code}.OQ", f"us{code}.N", f"us{code}"]
    )
    for tcode in candidates:
        url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={tcode},day,,,{lookback_days},qfq"
        raw = _no_proxy_get(url, timeout=10.0).decode("utf-8", errors="replace")
        payload = json.loads(raw)
        node = (payload.get("data") or {}).get(tcode) or {}
        rows = node.get("qfqday") or node.get("day") or []
        if rows:
            return rows
    return []


def backfill_overseas_equity_history(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    symbols: Sequence[str],
    lookback_days: int = 250,
    fetcher: Callable[[str, int], list[list[Any]]] | None = None,
) -> dict[str, Any]:
    """Backfill multi-month daily history for target HK/US stocks via Tencent fqkline."""
    strip_proxies()
    t0 = time.monotonic()
    ensure_databases(db_path=db_path)
    fn = fetcher or _default_tencent_overseas_kline

    bar_rows: list[tuple[Any, ...]] = []
    errors: list[str] = []
    for raw_sym in symbols:
        sym = str(raw_sym).strip().upper()
        if not sym.endswith((".HK", ".US")):
            continue
        asset_type = "hk_stock" if sym.endswith(".HK") else "us_stock"
        currency = "HKD" if asset_type == "hk_stock" else "USD"
        try:
            items = fn(sym, int(lookback_days))
            prev_c: float | None = None
            for item in items:
                if not isinstance(item, list) or len(item) < 5:
                    continue
                dt = str(item[0])[:10]
                o, c, h, lo = _f(item[1]), _f(item[2]), _f(item[3]), _f(item[4])
                vol = _f(item[5]) if len(item) > 5 else None
                if len(dt) != 10 or o is None or c is None or h is None or lo is None or c <= 0:
                    continue
                pct = round((c / prev_c - 1.0) * 100.0, 4) if (prev_c and prev_c > 0) else None
                bar_rows.append(
                    (
                        sym,
                        dt,
                        asset_type,
                        o,
                        max(h, o, c),
                        min(lo, o, c),
                        c,
                        prev_c,
                        vol,
                        None,
                        None,
                        pct,
                        None,
                        None,
                        None,
                        0,
                        dt,
                        "exchange_close",
                        "tencent_fqkline_overseas",
                        json.dumps({"currency": currency}),
                    )
                )
                prev_c = c
        except Exception as exc:  # noqa: BLE001
            errors.append(f"{sym}:{type(exc).__name__}")
        if fetcher is None:
            time.sleep(0.05)

    written = 0
    with LakeIngestRun(
        "overseas_equity_history_backfill",
        mode="backfill",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
        detail={"symbols_requested": len(symbols)},
    ) as run:
        if bar_rows:
            with run.write_transaction() as conn:
                written = upsert_many(conn, "bars_daily_raw", BAR_COLS, bar_rows)
            if written > 0:
                b_dates = [str(r[1])[:10] for r in bar_rows if r[1]]
                run.add_rows(
                    "bars_daily_raw",
                    written=written,
                    read=len(bar_rows),
                    min_date=min(b_dates) if b_dates else None,
                    max_date=max(b_dates) if b_dates else None,
                )
        run.set_status("succeeded" if written > 0 else "empty")
        run.set_detail("error_count", len(errors))

    return {
        "status": "succeeded" if written > 0 else "empty",
        "run_id": run.run_id,
        "symbols_requested": len(symbols),
        "bars_written": written,
        "errors": errors[:15],
        "elapsed_seconds": round(time.monotonic() - t0, 2),
    }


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


if __name__ == "__main__":
    raise SystemExit(main())
