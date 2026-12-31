"""Daily post-close A-share equity, index, SW31, ETF, LHB, margin & signal refresh pipeline.

Designed for zero-credential, fault-isolated daily execution at 17:15 Beijing time after
SSE/SZSE full Dragon-Tiger (LHB) & ChinaBond yield curve publication:
1. Broad indices (5) & overseas benchmarks (2) via Tencent fqkline -> `bars_daily_raw`
2. 31 Shenwan Level-1 industries via AKShare SW index hist -> `bars_daily_raw`
3. 20 core ETFs via AKShare Sina ETF hist -> `bars_daily_raw`
4. Full-market A-share latest trading-day snapshot via Sina Market_Center -> `bars_daily_raw`
5. Trailing Dragon-Tiger (LHB) records via AKShare Eastmoney -> `flow_margin_pit`
6. Trailing SSE/SZSE margin balances -> `macro_series_pit`
7. Recompute `market_regime_daily`, latest-day `veto_flags_daily` & dual-profile
   `macro_allocation_signals` (with guaranteed 0-contradiction Decay↔Meta reconciliation)
   + incremental Parquet/DuckDB export.
"""

from __future__ import annotations

import concurrent.futures
import json
import logging
import math
import sqlite3
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from research_engine import DB_PATH, LAKE_ROOT
from research_engine.features.market_regime_and_fan import compute_and_store_market_regime
from research_engine.frameworks.meta_scheduler import (
    _schedule_to_asset_bar,
    diagnose_meta_regime_schedule,
)
from research_engine.ingest.export_duckdb_parquet import export_lake_to_parquet_and_duckdb
from research_engine.ingest.lake_store import (
    LakeIngestRun,
    connect_research,
    lake_write_lock,
    refresh_data_catalog_stats,
    update_watermark,
    upsert_many,
    utc_now_iso,
)
from research_engine.ingest.sync_market import load_universe_config, strip_proxies
from research_engine.ops.decay_monitor import (
    evaluate_strategy_decay,
    reconcile_schedule_with_decay,
    verify_decay_meta_consistency,
)

log = logging.getLogger(__name__)

_HTTP_FETCH_ERRORS: tuple[type[BaseException], ...] = (
    urllib.error.URLError,
    TimeoutError,
    OSError,
    json.JSONDecodeError,
    ValueError,
    KeyError,
    TypeError,
)

_UPSTREAM_FETCH_ERRORS: tuple[type[BaseException], ...] = (
    urllib.error.URLError,
    TimeoutError,
    OSError,
    json.JSONDecodeError,
    ValueError,
    KeyError,
    TypeError,
    AttributeError,
    LookupError,
    RuntimeError,
    ImportError,
)

_STEP_ISOLATION_ERRORS: tuple[type[BaseException], ...] = (
    sqlite3.Error,
    *_UPSTREAM_FETCH_ERRORS,
)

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

BENCHMARK_TENCENT_MAP: tuple[tuple[str, str, str, str], ...] = (
    ("000001.SH", "sh000001", "benchmark", "上证指数"),
    ("000300.SH", "sh000300", "benchmark", "沪深300"),
    ("000905.SH", "sh000905", "benchmark", "中证500"),
    ("000852.SH", "sh000852", "benchmark", "中证1000"),
    ("399006.SZ", "sz399006", "benchmark", "创业板指"),
    ("000680.SH", "sh000680", "benchmark", "科创综指"),
    ("000922.CSI", "sh000922", "benchmark", "中证红利"),
    ("HSI.HK", "hkHSI", "global_index", "恒生指数"),
    ("HSTECH.HK", "hkHSTECH", "global_index", "恒生科技"),
    ("IXIC.US", "us.IXIC", "global_index", "纳斯达克"),
    ("SPX.US", "us.INX", "global_index", "标普500"),
    ("DJI.US", "us.DJI", "global_index", "道琼斯"),
)

# Verified official CSI index pool (total-return + broad/dividend/small-cap) synced via
# keyless `ak.stock_zh_index_hist_csindex` (includes authoritative rolling `pe_ttm`).
CSI_OFFICIAL_INDEX_LIST: tuple[tuple[str, str, str, str, str], ...] = (
    ("H00922.CSI", "H00922", "benchmark", "CSI", "中证红利全收益"),
    ("H00300.CSI", "H00300", "benchmark", "CSI", "沪深300全收益"),
    ("H00905.CSI", "H00905", "benchmark", "CSI", "中证500全收益"),
    ("H00852.CSI", "H00852", "benchmark", "CSI", "中证1000全收益"),
    ("H00016.CSI", "H00016", "benchmark", "CSI", "上证50全收益"),
    ("H30269.CSI", "H30269", "benchmark", "CSI", "中证红利低波动"),
    ("000922.CSI", "000922", "benchmark", "CSI", "中证红利"),
    ("000510.CSI", "000510", "benchmark", "CSI", "中证A500"),
    ("932000.CSI", "932000", "benchmark", "CSI", "中证2000"),
    ("000688.SH", "000688", "benchmark", "SH", "科创50"),
    ("000016.SH", "000016", "benchmark", "SH", "上证50"),
    ("899050.BJ", "899050", "benchmark", "BJ", "北证50"),
)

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


def _f(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    try:
        num = float(val)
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


def _fetch_tencent_benchmark_rows(
    lookback_days: int,
) -> tuple[list[tuple[Any, ...]], str | None, list[str]]:
    """Fetch A-share & global benchmarks sequentially from Tencent fqkline (single domain)."""
    rows: list[tuple[Any, ...]] = []
    latest_a_date: str | None = None
    errors: list[str] = []
    for sym, tcode, asset_type, _name in BENCHMARK_TENCENT_MAP:
        try:
            url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={tcode},day,,,{lookback_days},qfq"
            payload = json.loads(_no_proxy_get(url, timeout=10.0).decode("utf-8", errors="replace"))
            node = (payload.get("data") or {}).get(tcode) or {}
            day_rows = node.get("day") or node.get("qfqday") or []
            prev_c: float | None = None
            for item in day_rows:
                if not isinstance(item, list) or len(item) < 5:
                    continue
                dt = str(item[0])[:10]
                o, c, h, lo = _f(item[1]), _f(item[2]), _f(item[3]), _f(item[4])
                v = _f(item[5]) if len(item) > 5 else None
                if c is None or c <= 0:
                    continue
                pct = round((c / prev_c - 1.0) * 100.0, 4) if (prev_c and prev_c > 0) else None
                rows.append(
                    (
                        sym,
                        dt,
                        asset_type,
                        o,
                        h,
                        lo,
                        c,
                        prev_c,
                        v,
                        None,
                        None,
                        pct,
                        None,
                        None,
                        None,
                        0,
                        dt,
                        "exchange_close",
                        "tencent_fqkline",
                        None,
                    )
                )
                prev_c = c
                if sym == "000300.SH" and (latest_a_date is None or dt > latest_a_date):
                    latest_a_date = dt
        except _HTTP_FETCH_ERRORS as exc:
            log.warning("daily_sync_benchmark_failed symbol=%s error=%s", sym, exc)
            errors.append(f"{sym}:{type(exc).__name__}")
    return rows, latest_a_date, errors


def _fetch_comex_gold_sina_rows(lookback_days: int) -> tuple[list[tuple[Any, ...]], list[str]]:
    """Fetch COMEX Gold native futures daily kline from Sina (independent upstream domain)."""
    rows: list[tuple[Any, ...]] = []
    errors: list[str] = []
    try:
        gc_raw = _no_proxy_get(
            "https://stock2.finance.sina.com.cn/futures/api/jsonp.php/var%20x=/GlobalFuturesService.getGlobalFuturesDailyKLine?symbol=GC",
            timeout=10.0,
            headers={"Referer": "https://finance.sina.com.cn"},
        ).decode("utf-8", errors="replace")
        if "[" in gc_raw and "]" in gc_raw:
            gc_arr = json.loads(gc_raw[gc_raw.index("[") : gc_raw.rindex("]") + 1])
            prev_c_gc: float | None = None
            for item in gc_arr[-max(lookback_days, 25) :]:
                dt = str(item.get("date") or "")[:10]
                o = _f(item.get("open"))
                h = _f(item.get("high"))
                lo = _f(item.get("low"))
                c = _f(item.get("close"))
                if not dt or c is None or c <= 0:
                    continue
                pct = (
                    round((c / prev_c_gc - 1.0) * 100.0, 4)
                    if (prev_c_gc and prev_c_gc > 0)
                    else None
                )
                rows.append(
                    (
                        "GC.CMX",
                        dt,
                        "commodity",
                        o,
                        h,
                        lo,
                        c,
                        prev_c_gc,
                        None,
                        None,
                        None,
                        pct,
                        None,
                        None,
                        None,
                        0,
                        dt,
                        "exchange_close",
                        "sina_futures_kline",
                        None,
                    )
                )
                prev_c_gc = c
    except _HTTP_FETCH_ERRORS as exc:
        log.warning("daily_sync_comex_gold_failed error=%s", exc)
        errors.append(f"GC.CMX:{type(exc).__name__}")
    return rows, errors


def sync_benchmarks_and_global_incremental(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    lookback_days: int = 25,
) -> dict[str, Any]:
    """Incrementally sync A-share benchmarks + global indices (Tencent) & COMEX Gold (Sina)."""
    with concurrent.futures.ThreadPoolExecutor(
        max_workers=2, thread_name_prefix="bench-fetch"
    ) as pool:
        f_tencent = pool.submit(_fetch_tencent_benchmark_rows, lookback_days)
        f_sina = pool.submit(_fetch_comex_gold_sina_rows, lookback_days)
        tencent_rows, latest_a_date, tencent_errors = f_tencent.result()
        sina_rows, sina_errors = f_sina.result()

    rows_to_write = tencent_rows + sina_rows
    errors = tencent_errors + sina_errors

    written = 0
    if rows_to_write:
        with lake_write_lock(lake_root), connect_research(db_path=db_path, readonly=False) as conn:
            written = upsert_many(conn, "bars_daily_raw", BAR_COLS, rows_to_write)
            if latest_a_date:
                update_watermark(
                    conn, "bars_daily_raw:benchmarks_daily", latest_a_date, written, "ok"
                )

    return {
        "status": "succeeded" if written > 0 else "empty",
        "rows_written": written,
        "latest_a_share_trade_date": latest_a_date,
        "errors": errors,
    }


def sync_csi_official_indices_incremental(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    lookback_days: int = 25,
    start_date: str | None = None,
    end_date: str | None = None,
    symbols: tuple[tuple[str, str, str, str, str], ...] = CSI_OFFICIAL_INDEX_LIST,
    pause_seconds: float = 0.35,
) -> dict[str, Any]:
    """Incrementally sync or historically backfill core CSI total-return & broad indices.

    Uses keyless official CSI (`ak.stock_zh_index_hist_csindex`), preserving rolling `pe_ttm`
    and converting `成交金额` (亿元) into CNY 元. Never fabricates OHLC when official total-return
    series publish `close` only.
    """
    import akshare as ak

    end_d = end_date or date.today().isoformat()
    start_d = (
        start_date
        or (date.fromisoformat(end_d) - timedelta(days=max(10, lookback_days))).isoformat()
    )
    start_compact = start_d.replace("-", "")
    end_compact = end_d.replace("-", "")

    rows_to_write: list[tuple[Any, ...]] = []
    dim_rows: list[tuple[Any, ...]] = []
    latest_date: str | None = None
    per_symbol: dict[str, int] = {}
    errors: list[str] = []

    strip_proxies()
    for idx_i, (sym, csi_code, asset_type, exchange, default_name) in enumerate(symbols):
        if idx_i > 0 and pause_seconds > 0:
            time.sleep(pause_seconds)
        df = None
        last_exc: BaseException | None = None
        for attempt in range(2):
            try:
                _csindex_fn = (
                    getattr(ak, "index_hist_csindex", None) or ak.stock_zh_index_hist_csindex
                )
                df = _csindex_fn(
                    symbol=csi_code,
                    start_date=start_compact,
                    end_date=end_compact,
                )
                last_exc = None
                break
            except _UPSTREAM_FETCH_ERRORS as exc:
                last_exc = exc
                if attempt == 0:
                    time.sleep(max(1.0, pause_seconds * 3))
        if last_exc is not None or df is None or getattr(df, "empty", True):
            err_tag = f"{type(last_exc).__name__}" if last_exc is not None else "empty"
            log.warning("daily_sync_csi_index_failed symbol=%s error=%s", sym, err_tag)
            errors.append(f"{sym}:{err_tag}")
            continue

        prev_c: float | None = None
        sym_count = 0
        first_dt: str | None = None
        sym_last_dt: str | None = None
        official_name = default_name
        for rec in df.to_dict(orient="records"):
            raw_dt = rec.get("日期") or rec.get("date")
            if raw_dt is None:
                continue
            dt = str(raw_dt).strip()[:10]
            if len(dt) != 10:
                continue
            c = _f(rec.get("收盘") if rec.get("收盘") is not None else rec.get("close"))
            if c is None or c <= 0:
                continue
            o = _f(rec.get("开盘") if rec.get("开盘") is not None else rec.get("open"))
            h = _f(rec.get("最高") if rec.get("最高") is not None else rec.get("high"))
            lo = _f(rec.get("最低") if rec.get("最低") is not None else rec.get("low"))
            close_only = o is None or h is None or lo is None
            o_db = o if o is not None else c
            h_db = h if h is not None else c
            lo_db = lo if lo is not None else c
            extra = json.dumps({"ohlc_basis": "close_only"}) if close_only else None
            v = _f(rec.get("成交量") if rec.get("成交量") is not None else rec.get("volume"))
            amt_yi = _f(
                rec.get("成交金额") if rec.get("成交金额") is not None else rec.get("amount")
            )
            amt_cny = round(amt_yi * 1e8, 2) if amt_yi is not None else None
            pct = _f(rec.get("涨跌幅") if rec.get("涨跌幅") is not None else rec.get("pct_chg"))
            if pct is None and prev_c and prev_c > 0:
                pct = round((c / prev_c - 1.0) * 100.0, 4)
            pe_ttm = _f(
                rec.get("滚动市盈率") if rec.get("滚动市盈率") is not None else rec.get("pe_ttm")
            )
            nm = rec.get("指数中文全称") or rec.get("指数中文简称")
            if isinstance(nm, str) and nm.strip():
                official_name = nm.strip()

            rows_to_write.append(
                (
                    sym,
                    dt,
                    asset_type,
                    o_db,
                    h_db,
                    lo_db,
                    c,
                    prev_c,
                    v,
                    amt_cny,
                    None,
                    pct,
                    pe_ttm,
                    None,
                    None,
                    0,
                    dt,
                    "exchange_close",
                    "akshare_csindex",
                    extra,
                )
            )
            prev_c = c
            sym_count += 1
            if first_dt is None or dt < first_dt:
                first_dt = dt
            if sym_last_dt is None or dt > sym_last_dt:
                sym_last_dt = dt
            if latest_date is None or dt > latest_date:
                latest_date = dt

        if sym_count > 0:
            per_symbol[sym] = sym_count
            dim_rows.append(
                (
                    sym,
                    csi_code,
                    official_name,
                    asset_type,
                    exchange,
                    "total_return_index" if csi_code.startswith("H") else "price_index",
                    None,
                    None,
                    first_dt,
                    None,
                    0,
                    0,
                    "csi_official_core",
                    sym_last_dt or end_d,
                    "akshare_csindex",
                    None,
                )
            )

    written = 0
    if rows_to_write:
        with lake_write_lock(lake_root), connect_research(db_path=db_path, readonly=False) as conn:
            written = upsert_many(conn, "bars_daily_raw", BAR_COLS, rows_to_write)
            if dim_rows:
                upsert_many(conn, "dim_assets", DIM_ASSET_COLS, dim_rows)
            if latest_date:
                update_watermark(
                    conn,
                    "bars_daily_raw:csi_official_indices_daily",
                    latest_date,
                    written,
                    "ok" if not errors else "partial",
                )

    return {
        "status": (
            "succeeded" if written > 0 and not errors else ("partial" if written > 0 else "empty")
        ),
        "rows_written": written,
        "symbols_synced": len(per_symbol),
        "per_symbol": per_symbol,
        "latest_trade_date": latest_date,
        "errors": errors,
    }


def _fetch_sw31_rows(
    ak: Any,
    sw_list: list[tuple[str, str]],
    lookback_days: int,
) -> tuple[list[tuple[Any, ...]], str | None, list[str]]:
    """Fetch 31 Shenwan L1 industries sequentially with per-domain polite pacing."""
    sw_rows_all: list[tuple[Any, ...]] = []
    sw_latest: str | None = None
    errors: list[str] = []
    for sym, _name in sw_list:
        code_raw = sym.split(".")[0]
        try:
            hdf = ak.index_hist_sw(symbol=code_raw, period="day")
            if hdf is None or hdf.empty:
                continue
            hdf = hdf.sort_values("日期").tail(lookback_days + 1).reset_index(drop=True)
            prev_c: float | None = None
            for _, r in hdf.iterrows():
                dt = str(r["日期"])[:10]
                c = _f(r["收盘"])
                if c is None or c <= 0:
                    continue
                pct = round((c / prev_c - 1.0) * 100.0, 4) if (prev_c and prev_c > 0) else None
                sw_rows_all.append(
                    (
                        sym,
                        dt,
                        "sw1",
                        _f(r["开盘"]),
                        _f(r["最高"]),
                        _f(r["最低"]),
                        c,
                        prev_c,
                        _f(r["成交量"]),
                        _f(r["成交额"]),
                        None,
                        pct,
                        None,
                        None,
                        None,
                        0,
                        dt,
                        "exchange_close",
                        "akshare_sw_daily",
                        None,
                    )
                )
                prev_c = c
                if sw_latest is None or dt > sw_latest:
                    sw_latest = dt
        except _UPSTREAM_FETCH_ERRORS as exc:
            log.warning("daily_sync_sw1_failed symbol=%s error=%s", sym, exc)
            errors.append(f"sw1:{sym}:{type(exc).__name__}")
        time.sleep(0.03)
    return sw_rows_all, sw_latest, errors


def _fetch_core_etf_rows(
    ak: Any,
    core_etfs: list[dict[str, Any]],
    lookback_days: int,
) -> tuple[list[tuple[Any, ...]], str | None, list[str]]:
    """Fetch core ETFs sequentially from Sina with per-domain polite pacing."""
    etf_rows_all: list[tuple[Any, ...]] = []
    etf_latest: str | None = None
    errors: list[str] = []
    for etf in core_etfs:
        code = str(etf["code"])
        sina_sym = str(etf["symbol"])
        try:
            df = ak.fund_etf_hist_sina(symbol=sina_sym)
            if df is None or df.empty:
                continue
            df = df.sort_values("date").tail(lookback_days + 1).reset_index(drop=True)
            prev_c: float | None = None
            for _, r in df.iterrows():
                dt = str(r["date"])[:10]
                c = _f(r["close"])
                if c is None or c <= 0:
                    continue
                pct = round((c / prev_c - 1.0) * 100.0, 4) if (prev_c and prev_c > 0) else None
                etf_rows_all.append(
                    (
                        code,
                        dt,
                        "etf",
                        _f(r["open"]),
                        _f(r["high"]),
                        _f(r["low"]),
                        c,
                        prev_c,
                        _f(r["volume"]),
                        _f(r.get("amount")),
                        None,
                        pct,
                        None,
                        None,
                        None,
                        0,
                        dt,
                        "exchange_close",
                        "akshare_sina_etf_daily",
                        None,
                    )
                )
                prev_c = c
                if etf_latest is None or dt > etf_latest:
                    etf_latest = dt
        except _UPSTREAM_FETCH_ERRORS as exc:
            log.warning("daily_sync_etf_failed code=%s error=%s", code, exc)
            errors.append(f"etf:{code}:{type(exc).__name__}")
        time.sleep(0.03)
    return etf_rows_all, etf_latest, errors


def sync_sw31_and_etfs_incremental(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    lookback_days: int = 25,
) -> dict[str, Any]:
    """Incrementally sync 31 Shenwan L1 industries and 20 core ETFs into `bars_daily_raw`."""
    strip_proxies()
    import akshare as ak  # lazy import to keep offline callers lightweight

    with connect_research(db_path=db_path, readonly=True) as conn:
        sw_list = [
            (str(r["symbol"]), str(r["name"]))
            for r in conn.execute(
                "SELECT symbol, name FROM dim_assets WHERE asset_type = 'sw1'"
            ).fetchall()
        ]
    cfg = load_universe_config()
    core_etfs = list(cfg.get("core_etfs") or [])

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=2, thread_name_prefix="sw-etf-fetch"
    ) as pool:
        f_sw = pool.submit(_fetch_sw31_rows, ak, sw_list, lookback_days)
        f_etf = pool.submit(_fetch_core_etf_rows, ak, core_etfs, lookback_days)
        sw_rows_all, sw_latest, sw_errors = f_sw.result()
        etf_rows_all, etf_latest, etf_errors = f_etf.result()

    errors = sw_errors + etf_errors
    written_sw = 0
    written_etf = 0
    with lake_write_lock(lake_root), connect_research(db_path=db_path, readonly=False) as conn:
        if sw_rows_all:
            written_sw = upsert_many(conn, "bars_daily_raw", BAR_COLS, sw_rows_all)
            if sw_latest:
                update_watermark(conn, "bars_daily_raw:sw1_daily", sw_latest, written_sw, "ok")
        if etf_rows_all:
            written_etf = upsert_many(conn, "bars_daily_raw", BAR_COLS, etf_rows_all)
            if etf_latest:
                update_watermark(conn, "bars_daily_raw:etf_daily", etf_latest, written_etf, "ok")

    return {
        "status": "succeeded" if (written_sw or written_etf) else "empty",
        "sw1_rows_written": written_sw,
        "sw1_latest_date": sw_latest,
        "etf_rows_written": written_etf,
        "etf_latest_date": etf_latest,
        "errors": errors[:10],
    }


def sync_all_a_shares_latest_snapshot(
    *,
    trade_date: str,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    max_pages: int = 80,
) -> dict[str, Any]:
    """Fetch full-market A-share latest closing bars via Sina Market_Center paginated snapshot."""
    rows: list[tuple[Any, ...]] = []
    seen: set[str] = set()
    errors: list[str] = []

    for node in ("hs_a", "bj_a"):
        for page in range(1, max_pages + 1):
            url = (
                "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
                f"Market_Center.getHQNodeData?page={page}&num=100&sort=symbol&asc=1&node={node}"
            )
            try:
                raw = _no_proxy_get(
                    url,
                    timeout=10.0,
                    headers={"Referer": "https://vip.stock.finance.sina.com.cn/mkt/"},
                ).decode("gbk", errors="replace")
                arr = json.loads(raw)
            except _HTTP_FETCH_ERRORS as exc:
                log.warning("sina_spot_page_failed node=%s page=%d error=%s", node, page, exc)
                errors.append(f"{node}:p{page}:{type(exc).__name__}")
                break
            if not isinstance(arr, list) or not arr:
                break
            for item in arr:
                raw_sym = str(item.get("symbol") or "").strip().lower()
                if len(raw_sym) < 8:
                    continue
                prefix, code = raw_sym[:2], raw_sym[2:]
                exch = {"sh": "SH", "sz": "SZ", "bj": "BJ"}.get(prefix)
                if not exch:
                    continue
                sym = f"{code}.{exch}"
                if sym in seen:
                    continue
                close = _f(item.get("trade"))
                if close is None or close <= 0:
                    continue
                open_px = _f(item.get("open")) or close
                high_px = _f(item.get("high")) or close
                low_px = _f(item.get("low")) or close
                preclose = _f(item.get("settlement"))
                vol = _f(item.get("volume"))
                amt = _f(item.get("amount"))
                # Skip suspended zero-volume bars
                if (vol is None or vol <= 0) and (amt is None or amt <= 0):
                    continue
                pct = _f(item.get("changepercent"))
                to_pct = _f(item.get("turnoverratio"))
                pe = _f(item.get("per"))
                pb = _f(item.get("pb"))
                nm = str(item.get("name") or "")
                is_st = 1 if ("ST" in nm.upper() or "退" in nm) else 0
                seen.add(sym)
                rows.append(
                    (
                        sym,
                        trade_date,
                        "stock",
                        open_px,
                        max(high_px, open_px, close),
                        min(low_px, open_px, close),
                        close,
                        preclose,
                        vol,
                        amt,
                        to_pct,
                        pct,
                        pe if (pe is not None and pe > 0) else None,
                        pb if (pb is not None and pb > 0) else None,
                        None,
                        is_st,
                        trade_date,
                        "exchange_close",
                        "sina_market_center_daily",
                        None,
                    )
                )
            if len(arr) < 100:
                break
            time.sleep(0.05)

    written = 0
    if rows:
        with lake_write_lock(lake_root), connect_research(db_path=db_path, readonly=False) as conn:
            written = upsert_many(conn, "bars_daily_raw", BAR_COLS, rows)
            update_watermark(
                conn, "bars_daily_raw:a_share_daily_snapshot", trade_date, written, "ok"
            )

    return {
        "status": "succeeded" if written > 0 else "empty",
        "trade_date": trade_date,
        "stocks_written": written,
        "errors": errors[:10],
    }


def _fetch_lhb_rows(
    ak: Any,
    start_s: str,
    end_s: str,
) -> tuple[list[tuple[Any, ...]], str | None, list[str]]:
    """Fetch Eastmoney Dragon-Tiger (LHB) rows (independent Eastmoney domain)."""
    lhb_rows: list[tuple[Any, ...]] = []
    lhb_latest: str | None = None
    errors: list[str] = []
    try:
        df = ak.stock_lhb_detail_em(start_date=start_s, end_date=end_s)
        if df is not None and not df.empty:
            for _, r in df.iterrows():
                code = str(r.get("代码", "")).zfill(6)
                exch = (
                    "SH"
                    if code.startswith(("6", "90"))
                    else ("BJ" if code.startswith(("92", "8", "4")) else "SZ")
                )
                sym = f"{code}.{exch}"
                dt = str(r.get("上榜日", ""))[:10]
                if len(dt) != 10:
                    continue
                reason = str(r.get("上榜原因", "") or "unknown").strip()
                lhb_rows.append(
                    (
                        sym,
                        dt,
                        dt,
                        "exchange_post_close",
                        "lhb",
                        reason[:120],
                        str(r.get("名称", "")),
                        _f(r.get("收盘价")),
                        _f(r.get("涨跌幅")),
                        _f(r.get("龙虎榜净买额")),
                        _f(r.get("龙虎榜买入额")),
                        _f(r.get("龙虎榜卖出额")),
                        _f(r.get("龙虎榜成交额")),
                        _f(r.get("市场总成交额")),
                        _f(r.get("净买额占总成交比")),
                        _f(r.get("换手率")),
                        _f(r.get("流通市值")),
                        None,
                        None,
                        reason,
                        str(r.get("解读", "")),
                        None,
                        "akshare_em_lhb_daily",
                    )
                )
                if lhb_latest is None or dt > lhb_latest:
                    lhb_latest = dt
    except _UPSTREAM_FETCH_ERRORS as exc:
        log.warning("daily_sync_lhb_failed error=%s", exc)
        errors.append(f"lhb:{type(exc).__name__}")
    return lhb_rows, lhb_latest, errors


def _fetch_margin_rows(
    ak: Any,
    start_s: str,
    end_s: str,
) -> tuple[list[tuple[Any, ...]], str | None, list[str]]:
    """Fetch SSE/SZSE margin balances (exchange domains, sequential SZSE date lookup)."""
    margin_rows: list[tuple[Any, ...]] = []
    margin_latest: str | None = None
    errors: list[str] = []
    sh_map: dict[str, float] = {}
    sz_map: dict[str, float] = {}
    try:
        sh_df = ak.stock_margin_sse(start_date=start_s, end_date=end_s)
        if sh_df is not None and not sh_df.empty:
            for _, r in sh_df.iterrows():
                raw_d = str(r.get("信用交易日期", "")).replace("-", "").strip()
                if len(raw_d) == 8 and raw_d.isdigit():
                    dt = f"{raw_d[:4]}-{raw_d[4:6]}-{raw_d[6:8]}"
                    rz = _f(r.get("融资余额")) or 0.0
                    rq = _f(r.get("融券余量金额")) or 0.0
                    tot_yi = round((rz + rq) / 1e8, 4)
                    if tot_yi > 0:
                        sh_map[dt] = tot_yi
    except _UPSTREAM_FETCH_ERRORS as exc:
        log.warning("daily_sync_margin_sse_failed error=%s", exc)
        errors.append(f"margin_sse:{type(exc).__name__}")

    try:
        for dt in sorted(sh_map.keys())[-5:]:
            try:
                sz_df = ak.stock_margin_szse(date=dt.replace("-", ""))
                if sz_df is not None and not sz_df.empty:
                    r = sz_df.iloc[0]
                    val = _f(r.get("融资融券余额"))
                    if val is not None and val > 0:
                        sz_map[dt] = round(val / 1e8, 4) if val > 1e6 else round(val, 4)
            except _UPSTREAM_FETCH_ERRORS as exc:
                log.debug("daily_sync_margin_szse_day_skipped date=%s error=%s", dt, exc)
                continue
    except _UPSTREAM_FETCH_ERRORS as exc:
        log.warning("daily_sync_margin_szse_failed error=%s", exc)
        errors.append(f"margin_szse:{type(exc).__name__}")

    for dt, sh_yi in sorted(sh_map.items()):
        avail = (date.fromisoformat(dt) + timedelta(days=1)).isoformat()
        margin_rows.append(
            (
                "CN_MARGIN_BALANCE_SH_YI",
                dt,
                avail,
                "official_t_plus_1",
                sh_yi,
                "daily",
                1,
                None,
                "akshare_sse_margin",
            )
        )
        if dt in sz_map:
            sz_yi = sz_map[dt]
            margin_rows.append(
                (
                    "CN_MARGIN_BALANCE_SZ_YI",
                    dt,
                    avail,
                    "official_t_plus_1",
                    sz_yi,
                    "daily",
                    1,
                    None,
                    "akshare_szse_margin",
                )
            )
            margin_rows.append(
                (
                    "CN_MARGIN_BALANCE_TOTAL_YI",
                    dt,
                    avail,
                    "official_t_plus_1",
                    round(sh_yi + sz_yi, 4),
                    "daily",
                    1,
                    None,
                    "akshare_sse_szse_margin",
                )
            )
        if margin_latest is None or dt > margin_latest:
            margin_latest = dt
    return margin_rows, margin_latest, errors


def sync_lhb_and_margin_incremental(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    lookback_calendar_days: int = 14,
) -> dict[str, Any]:
    """Incrementally sync trailing Eastmoney full LHB (`flow_margin_pit`) & SSE/SZSE margin balances."""
    strip_proxies()
    import akshare as ak

    today = (datetime.now(UTC) + timedelta(hours=8)).date()
    start_s = (today - timedelta(days=lookback_calendar_days)).strftime("%Y%m%d")
    end_s = today.strftime("%Y%m%d")

    with concurrent.futures.ThreadPoolExecutor(
        max_workers=2, thread_name_prefix="lhb-margin-fetch"
    ) as pool:
        f_lhb = pool.submit(_fetch_lhb_rows, ak, start_s, end_s)
        f_margin = pool.submit(_fetch_margin_rows, ak, start_s, end_s)
        lhb_rows, lhb_latest, lhb_errors = f_lhb.result()
        margin_rows, margin_latest, margin_errors = f_margin.result()

    errors = lhb_errors + margin_errors
    lhb_written = 0
    margin_written = 0
    lhb_cols = [
        "symbol",
        "business_date",
        "available_at",
        "pit_basis",
        "record_type",
        "sub_key",
        "name",
        "close",
        "pct_chg",
        "net_buy",
        "buy_amt",
        "sell_amt",
        "lhb_amt",
        "mkt_amt",
        "net_buy_ratio",
        "turnover_pct",
        "float_mktcap",
        "margin_balance",
        "short_balance",
        "reason",
        "interpretation",
        "raw_json",
        "source",
    ]
    macro_cols = [
        "series_id",
        "business_date",
        "available_at",
        "pit_basis",
        "value",
        "frequency",
        "release_lag_days",
        "extra_json",
        "source",
    ]
    with lake_write_lock(lake_root), connect_research(db_path=db_path, readonly=False) as conn:
        if lhb_rows:
            lhb_written = upsert_many(conn, "flow_margin_pit", lhb_cols, lhb_rows)
            if lhb_latest:
                update_watermark(conn, "flow_margin_pit:lhb_daily", lhb_latest, lhb_written, "ok")
        if margin_rows:
            margin_written = upsert_many(conn, "macro_series_pit", macro_cols, margin_rows)
            if margin_latest:
                update_watermark(
                    conn, "macro_series_pit:margin_daily", margin_latest, margin_written, "ok"
                )

    return {
        "status": "succeeded" if (lhb_written or margin_written) else "empty",
        "lhb_rows_written": lhb_written,
        "lhb_latest_date": lhb_latest,
        "margin_rows_written": margin_written,
        "margin_latest_date": margin_latest,
        "errors": errors[:10],
    }


def recompute_daily_regime_veto_and_signals(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    export_parquet: bool = True,
) -> dict[str, Any]:
    """Recompute `market_regime_daily`, latest-day `veto_flags_daily` & dual-profile `macro_allocation_signals`."""
    # 1. Recompute V3 multi-broad-index hysteresis market regime
    reg_df = compute_and_store_market_regime(db_path=db_path, export_parquet=False)
    if reg_df.empty:
        return {"status": "skipped_empty_regime"}

    latest_date = str(reg_df.index[-1])
    latest_row = reg_df.iloc[-1]

    # 2. Fast latest-day veto_flags_daily update (carry forward prior structural flags + check latest price/liquidity)
    veto_written = 0
    with connect_research(db_path=db_path, readonly=True) as conn:
        prev_veto_dt_row = conn.execute(
            "SELECT MAX(trade_date) FROM veto_flags_daily WHERE trade_date < ?",
            (latest_date,),
        ).fetchone()
        prev_veto_map: dict[str, list[str]] = {}
        if prev_veto_dt_row and prev_veto_dt_row[0]:
            for r in conn.execute(
                "SELECT symbol, veto_reasons_json FROM veto_flags_daily WHERE trade_date = ? AND is_vetoed = 1",
                (str(prev_veto_dt_row[0]),),
            ).fetchall():
                try:
                    reasons = json.loads(r["veto_reasons_json"] or "[]")
                except (json.JSONDecodeError, TypeError, ValueError):
                    reasons = []
                # Carry forward structural flags (ST/investigation/pledge/audit)
                carry = [
                    str(x)
                    for x in reasons
                    if str(x)
                    in {
                        "INVESTIGATION_OR_DELIST_WARNING",
                        "HIGH_PLEDGE_LIQUIDATION_RISK",
                        "NON_STANDARD_AUDIT_OPINION",
                    }
                ]
                if carry:
                    prev_veto_map[str(r["symbol"])] = carry

        today_bars = conn.execute(
            "SELECT symbol, close, amount, pct_chg, high, low FROM bars_daily_raw WHERE asset_type = 'stock' AND trade_date = ?",
            (latest_date,),
        ).fetchall()

    veto_rows: list[tuple[Any, ...]] = []
    for b in today_bars:
        sym = str(b["symbol"])
        reasons = list(prev_veto_map.get(sym) or [])
        c = _f(b["close"])
        amt = _f(b["amount"])
        if c is not None and c < 1.0 and "FACE_VALUE_DELIST_RISK" not in reasons:
            reasons.append("FACE_VALUE_DELIST_RISK")
        if amt is not None and amt < 5e6 and "LIQUIDITY_DROUGHT" not in reasons:
            reasons.append("LIQUIDITY_DROUGHT")
        is_v = 1 if reasons else 0
        veto_rows.append(
            (
                sym,
                latest_date,
                latest_date,
                "exchange_close",
                is_v,
                json.dumps(reasons, ensure_ascii=False),
                "daily_incremental_veto",
            )
        )

    if veto_rows:
        with lake_write_lock(lake_root), connect_research(db_path=db_path, readonly=False) as conn:
            veto_written = upsert_many(
                conn,
                "veto_flags_daily",
                [
                    "symbol",
                    "trade_date",
                    "available_at",
                    "pit_basis",
                    "is_vetoed",
                    "veto_reasons_json",
                    "source",
                ],
                veto_rows,
            )

    # 3. Recompute dual-profile Meta-Regime schedule & persist into `macro_allocation_signals`
    decay = evaluate_strategy_decay(db_path=db_path)
    decay_by_id = {str(f["framework_id"]): f for f in (decay.get("frameworks") or [])}
    selected_ids = list(decay_by_id.keys())
    sharpes = {fid: float(d.get("oos_sharpe") or 0.0) for fid, d in decay_by_id.items()}

    reg_kwargs: dict[str, Any] = {
        "as_of_date": latest_date,
        "regime": str(latest_row["regime_label"]),
        "trend_score": _f(latest_row.get("trend_score")),
        "fan_rotation_speed": _f(latest_row.get("fan_rotation_speed")),
        "bubble_temp_score": _f(latest_row.get("bubble_temp_score")),
        "breadth_up_ratio": _f(latest_row.get("breadth_up_ratio")),
        "growth_vs_value_20d": _f(latest_row.get("growth_vs_value_20d")),
        "erp_spread": _f(latest_row.get("erp_spread")),
        "sentiment_phase": str(latest_row.get("sentiment_phase") or "unknown"),
        "selected_framework_ids": selected_ids or None,
        "framework_sharpes": sharpes,
        "decay_states": decay_by_id,
    }
    agg_sched = diagnose_meta_regime_schedule(**reg_kwargs, profile="right_side_high_beta")
    bal_sched = diagnose_meta_regime_schedule(**reg_kwargs, profile="steady_balanced")

    agg_bar = _schedule_to_asset_bar(agg_sched)
    bal_bar = _schedule_to_asset_bar(bal_sched)
    payload = reconcile_schedule_with_decay(agg_sched.to_dict(), decay_by_id)
    payload["profiles"] = {
        "aggressive": agg_bar,
        "balanced": bal_bar,
        "right_side_high_beta": agg_bar,
        "steady_balanced": bal_bar,
    }
    consistency = verify_decay_meta_consistency(payload, decay)
    payload["decay_meta_consistency"] = consistency

    eq_w = round(float(agg_bar["equity_pct"]) / 100.0, 4)
    bond_w = round(float(agg_bar["bond_pct"]) / 100.0, 4)
    gold_w = round(float(agg_bar["gold_pct"]) / 100.0, 4)
    cash_w = round(max(0.0, 1.0 - eq_w - bond_w - gold_w), 4)

    with lake_write_lock(lake_root), connect_research(db_path=db_path, readonly=False) as conn:
        upsert_many(
            conn,
            "macro_allocation_signals",
            [
                "trade_date",
                "business_date",
                "available_at",
                "pit_basis",
                "regime_label",
                "equity_weight",
                "bond_weight",
                "gold_weight",
                "cash_weight",
                "signals_json",
                "source",
            ],
            [
                (
                    latest_date,
                    latest_date,
                    latest_date,
                    "derived_reference",
                    str(latest_row["regime_label"]),
                    eq_w,
                    bond_w,
                    gold_w,
                    cash_w,
                    json.dumps(payload, ensure_ascii=False),
                    "v3_daily_dual_profile_meta_scheduler",
                )
            ],
        )
        try:
            refresh_data_catalog_stats(
                conn,
                tables=["market_regime_daily", "veto_flags_daily", "macro_allocation_signals"],
                incremental_counts={
                    "veto_flags_daily": veto_written,
                    "macro_allocation_signals": 1,
                },
                incremental_max_dates={
                    "market_regime_daily": latest_date,
                    "veto_flags_daily": latest_date,
                    "macro_allocation_signals": latest_date,
                },
            )
        except (sqlite3.Error, ValueError, OSError) as exc:
            log.warning("daily_sync_catalog_refresh_failed error=%s", exc)

    exported = False
    if export_parquet:
        try:
            export_lake_to_parquet_and_duckdb(
                db_path=db_path,
                lake_root=lake_root,
                tables=[
                    "bars_daily_raw",
                    "dim_assets",
                    "flow_margin_pit",
                    "macro_series_pit",
                    "market_regime_daily",
                    "veto_flags_daily",
                    "macro_allocation_signals",
                    "sync_watermarks",
                    "sync_checkpoints",
                    "sync_runs",
                    "data_catalog",
                ],
            )
            exported = True
        except _STEP_ISOLATION_ERRORS as exc:
            log.warning("daily_sync_parquet_export_failed error=%s", exc)

    return {
        "status": "succeeded",
        "as_of_date": latest_date,
        "regime_label": str(latest_row["regime_label"]),
        "trend_score": _f(latest_row.get("trend_score")),
        "veto_rows_written": veto_written,
        "decay_meta_verified": bool(consistency.get("verified")),
        "parquet_exported": exported,
    }


def _run_isolated_step(step_name: str, fn: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """Execute one sync step with structured timing logs and isolated error capture."""
    t_step = time.monotonic()
    try:
        res = fn()
        log.info(
            "daily_equity_sync_step_done step=%s status=%s elapsed_s=%.2f",
            step_name,
            res.get("status") if isinstance(res, dict) else "unknown",
            time.monotonic() - t_step,
        )
        return res
    except _STEP_ISOLATION_ERRORS as exc:
        log.warning(
            "daily_equity_sync_step_failed step=%s error_type=%s error=%s elapsed_s=%.2f",
            step_name,
            type(exc).__name__,
            exc,
            time.monotonic() - t_step,
        )
        return {
            "status": "failed_isolated",
            "error": f"{type(exc).__name__}:{exc}",
        }


def _record_step_metrics(run: LakeIngestRun, steps: dict[str, Any], target_dt: str | None) -> None:
    """Fold per-step write counts into `LakeIngestRun` for fast incremental catalog refresh."""
    bench = steps.get("benchmarks_and_global")
    if isinstance(bench, dict) and int(bench.get("rows_written") or 0) > 0:
        run.add_rows(
            "bars_daily_raw",
            written=int(bench["rows_written"]),
            read=int(bench["rows_written"]),
            max_date=bench.get("latest_a_share_trade_date") or target_dt,
        )

    csi = steps.get("csi_official_indices")
    if isinstance(csi, dict) and int(csi.get("rows_written") or 0) > 0:
        run.add_rows(
            "bars_daily_raw",
            written=int(csi["rows_written"]),
            read=int(csi["rows_written"]),
            max_date=csi.get("latest_trade_date") or target_dt,
        )

    full_idx = steps.get("full_index_universe_daily")
    if isinstance(full_idx, dict):
        bar_w = int(full_idx.get("bars_written") or full_idx.get("rows_written") or 0)
        if bar_w > 0:
            run.add_rows("bars_daily_raw", written=bar_w, read=bar_w, max_date=target_dt)
        dim_w = int(full_idx.get("dim_assets_written") or 0)
        if dim_w > 0:
            run.add_rows("dim_assets", written=dim_w, read=dim_w)

    ext_csi = steps.get("extended_csi_total_return")
    if isinstance(ext_csi, dict) and int(ext_csi.get("rows_written") or 0) > 0:
        run.add_rows(
            "bars_daily_raw",
            written=int(ext_csi["rows_written"]),
            read=int(ext_csi["rows_written"]),
            max_date=ext_csi.get("latest_trade_date") or target_dt,
        )

    cbond = steps.get("chinabond_yield_curve")
    if isinstance(cbond, dict) and int(cbond.get("rows_written") or 0) > 0:
        run.add_rows(
            "macro_series_pit",
            written=int(cbond["rows_written"]),
            read=int(cbond["rows_written"]),
            max_date=cbond.get("latest_date") or target_dt,
        )

    sw_etf = steps.get("sw31_and_etfs")
    if isinstance(sw_etf, dict):
        sw_w = int(sw_etf.get("sw1_rows_written") or 0)
        etf_w = int(sw_etf.get("etf_rows_written") or 0)
        if sw_w + etf_w > 0:
            latest_sw_etf = max(
                [d for d in (sw_etf.get("sw1_latest_date"), sw_etf.get("etf_latest_date")) if d],
                default=target_dt,
            )
            run.add_rows(
                "bars_daily_raw",
                written=sw_w + etf_w,
                read=sw_w + etf_w,
                max_date=latest_sw_etf,
            )

    snap = steps.get("a_shares_snapshot")
    if isinstance(snap, dict) and int(snap.get("stocks_written") or 0) > 0:
        run.add_rows(
            "bars_daily_raw",
            written=int(snap["stocks_written"]),
            read=int(snap["stocks_written"]),
            max_date=snap.get("trade_date") or target_dt,
        )

    lhb_m = steps.get("lhb_and_margin")
    if isinstance(lhb_m, dict):
        lhb_w = int(lhb_m.get("lhb_rows_written") or 0)
        if lhb_w > 0:
            run.add_rows(
                "flow_margin_pit",
                written=lhb_w,
                read=lhb_w,
                max_date=lhb_m.get("lhb_latest_date") or target_dt,
            )
        margin_w = int(lhb_m.get("margin_rows_written") or 0)
        if margin_w > 0:
            run.add_rows(
                "macro_series_pit",
                written=margin_w,
                read=margin_w,
                max_date=lhb_m.get("margin_latest_date") or target_dt,
            )

    recomp = steps.get("recompute_signals")
    if isinstance(recomp, dict):
        veto_w = int(recomp.get("veto_rows_written") or 0)
        if veto_w > 0:
            run.add_rows(
                "veto_flags_daily",
                written=veto_w,
                read=veto_w,
                max_date=recomp.get("as_of_date") or target_dt,
            )


def run_daily_equity_and_signal_incremental(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    dry_run: bool = True,
    export_parquet: bool = True,
    max_workers: int = 5,
) -> dict[str, Any]:
    """Run full fault-isolated daily A-share market sync + regime/veto/signal refresh.

    Parallelizes independent upstream-domain fetch lanes via `ThreadPoolExecutor` while
    preserving per-domain politeness (same upstream host serialized inside its lane) and
    single-writer SQLite transactions (`lake_write_lock`).
    """
    t0 = time.monotonic()
    if dry_run:
        return {
            "status": "dry_run_plan_only",
            "steps": [
                "benchmarks_and_global_tencent",
                "csi_official_indices",
                "full_index_universe_daily",
                "extended_csi_total_return",
                "chinabond_yield_curve",
                "sw31_and_core_etfs",
                "all_a_shares_sina_snapshot",
                "lhb_and_margin_incremental",
                "multi_asset_post_close_sync",
                "recompute_regime_veto_signals",
            ],
            "executed_at": utc_now_iso(),
        }
    if not db_path.is_file():
        return {"status": "skipped_lake_missing", "db_path": str(db_path)}

    strip_proxies()
    worker_count = max(1, int(max_workers))
    steps: dict[str, Any] = {}

    with LakeIngestRun(
        pipeline_name="daily_equity_sync",
        mode="incremental",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
        refresh_catalog=True,
    ) as run:
        # Phase 1: Discover latest A-share trading date via fast Tencent/Sina benchmarks
        bench = _run_isolated_step(
            "benchmarks_and_global",
            lambda: sync_benchmarks_and_global_incremental(db_path=db_path, lake_root=lake_root),
        )
        steps["benchmarks_and_global"] = bench
        target_dt = bench.get("latest_a_share_trade_date") if isinstance(bench, dict) else None

        # Phase 2: Parallelize independent upstream-domain lanes
        # Each lane serializes requests to its own upstream domain for politeness;
        # all SQLite writes acquire `lake_write_lock` for strict single-writer safety.
        def _lane_csi_and_indices() -> dict[str, Any]:
            lane_out: dict[str, Any] = {}
            lane_out["csi_official_indices"] = _run_isolated_step(
                "csi_official_indices",
                lambda: sync_csi_official_indices_incremental(db_path=db_path, lake_root=lake_root),
            )
            try:
                from .index_universe_sync import (
                    sync_extended_csi_total_return_incremental,
                    sync_full_index_universe_daily_snapshot,
                )
            except ImportError as exc:
                log.warning("daily_equity_sync_index_universe_import_failed error=%s", exc)
                lane_out["full_index_universe_daily"] = {
                    "status": "failed_isolated",
                    "error": f"{type(exc).__name__}:{exc}",
                }
                return lane_out

            lane_out["full_index_universe_daily"] = _run_isolated_step(
                "full_index_universe_daily",
                lambda: sync_full_index_universe_daily_snapshot(
                    db_path=db_path, lake_root=lake_root, trade_date_override=target_dt
                ),
            )
            lane_out["extended_csi_total_return"] = _run_isolated_step(
                "extended_csi_total_return",
                lambda: sync_extended_csi_total_return_incremental(
                    db_path=db_path, lake_root=lake_root
                ),
            )
            return lane_out

        def _lane_chinabond() -> dict[str, Any]:
            def _run_chinabond() -> dict[str, Any]:
                from .index_universe_sync import sync_chinabond_yield_curve_incremental

                return sync_chinabond_yield_curve_incremental(db_path=db_path, lake_root=lake_root)

            return {
                "chinabond_yield_curve": _run_isolated_step("chinabond_yield_curve", _run_chinabond)
            }

        def _lane_sw_and_sina_equities() -> dict[str, Any]:
            lane_out: dict[str, Any] = {}
            lane_out["sw31_and_etfs"] = _run_isolated_step(
                "sw31_and_etfs",
                lambda: sync_sw31_and_etfs_incremental(db_path=db_path, lake_root=lake_root),
            )
            if target_dt:
                lane_out["a_shares_snapshot"] = _run_isolated_step(
                    "a_shares_snapshot",
                    lambda: sync_all_a_shares_latest_snapshot(
                        trade_date=target_dt,
                        db_path=db_path,
                        lake_root=lake_root,
                    ),
                )
            else:
                lane_out["a_shares_snapshot"] = {"status": "skipped_no_trade_date"}
            return lane_out

        def _lane_lhb_and_margin() -> dict[str, Any]:
            return {
                "lhb_and_margin": _run_isolated_step(
                    "lhb_and_margin",
                    lambda: sync_lhb_and_margin_incremental(db_path=db_path, lake_root=lake_root),
                )
            }

        def _lane_multi_asset() -> dict[str, Any]:
            def _run_multi() -> dict[str, Any]:
                from research_engine.ingest.multi_asset_sync import (
                    run_post_close_multi_asset_incremental,
                )

                return run_post_close_multi_asset_incremental(
                    db_path=db_path,
                    lake_root=lake_root,
                    trade_date=target_dt,
                    dry_run=False,
                )

            return {
                "multi_asset_post_close": _run_isolated_step("multi_asset_post_close", _run_multi)
            }

        lanes: list[tuple[str, Callable[[], dict[str, Any]]]] = [
            ("csi_index_domain", _lane_csi_and_indices),
            ("chinabond_domain", _lane_chinabond),
            ("sw_sina_equity_domain", _lane_sw_and_sina_equities),
            ("eastmoney_margin_domain", _lane_lhb_and_margin),
            ("multi_asset_domain", _lane_multi_asset),
        ]

        with concurrent.futures.ThreadPoolExecutor(
            max_workers=min(worker_count, len(lanes)),
            thread_name_prefix="daily-sync-lane",
        ) as pool:
            future_map = {pool.submit(lane_fn): lane_name for lane_name, lane_fn in lanes}
            for fut in concurrent.futures.as_completed(future_map):
                lane_name = future_map[fut]
                try:
                    lane_result = fut.result()
                    steps.update(lane_result)
                except _STEP_ISOLATION_ERRORS as exc:
                    log.warning(
                        "daily_equity_sync_lane_failed lane=%s error_type=%s error=%s",
                        lane_name,
                        type(exc).__name__,
                        exc,
                    )
                    steps[lane_name] = {
                        "status": "failed_isolated",
                        "error": f"{type(exc).__name__}:{exc}",
                    }

        # Phase 3: Derived regime / veto / allocation recompute & incremental export
        steps["recompute_signals"] = _run_isolated_step(
            "recompute_signals",
            lambda: recompute_daily_regime_veto_and_signals(
                db_path=db_path,
                lake_root=lake_root,
                export_parquet=export_parquet,
            ),
        )

        ok_count = sum(
            1 for v in steps.values() if isinstance(v, dict) and v.get("status") == "succeeded"
        )
        status = (
            "succeeded" if ok_count == len(steps) else ("partial" if ok_count > 0 else "failed")
        )
        _record_step_metrics(run, steps, target_dt)
        run.set_status(status)
        run.set_detail("latest_a_share_trade_date", target_dt)
        run.set_detail(
            "step_statuses",
            {k: v.get("status") if isinstance(v, dict) else "unknown" for k, v in steps.items()},
        )
        run_id = run.run_id

    return {
        "status": status,
        "run_id": run_id,
        "latest_a_share_trade_date": target_dt,
        "elapsed_seconds": round(time.monotonic() - t0, 2),
        "steps": steps,
        "executed_at": utc_now_iso(),
    }
