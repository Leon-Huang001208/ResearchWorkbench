"""P0.2 + P1.1 + P1.4: Domestic futures, SGE/FRED spot fundamentals, and global commodities."""

from __future__ import annotations

import csv
import io
import json
import time
from collections.abc import Callable, Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from research_engine import DB_PATH, LAKE_ROOT

from .common import (
    BAR_COLS,
    DERIV_COLS,
    DIM_ASSET_COLS,
    DOMESTIC_FUTURES_SPECS,
    GLOBAL_COMMODITY_SPECS,
    SPOT_COLS,
    _f,
    _facade,
)


def _default_futures_main_fetch(sina_code: str, start_yyyymmdd: str) -> Any:
    import akshare as ak

    return ak.futures_main_sina(symbol=sina_code, start_date=start_yyyymmdd)


def _default_sge_spot_fetch(symbol: str) -> Any:
    import akshare as ak

    return ak.spot_hist_sge(symbol=symbol)


def _default_fred_csv_fetch(series_id: str) -> list[tuple[str, float]]:
    mas = _facade()
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}"
    raw = mas._no_proxy_get(url, timeout=15.0).decode("utf-8", errors="replace")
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
    mas = _facade()
    mas.strip_proxies()
    t0 = time.monotonic()
    mas.ensure_databases(db_path=db_path)
    ref_today = today or mas._shanghai_today()
    today_str = ref_today.isoformat()
    start_yyyymmdd = (ref_today - timedelta(days=max(7, int(lookback_days)))).strftime("%Y%m%d")

    fut_fn = futures_fetcher or mas._default_futures_main_fetch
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
            mas.log.warning("futures_main_sync_failed symbol=%s error=%s", canonical, exc)
            errors.append(f"fut:{canonical}:{type(exc).__name__}")
        if futures_fetcher is None:
            time.sleep(0.05)

    # SGE Gold & Silver spot
    if include_spot:
        sge_fn = sge_fetcher or mas._default_sge_spot_fetch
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
                mas.log.warning("sge_spot_sync_failed symbol=%s error=%s", sge_sym, exc)
                errors.append(f"sge:{sge_sym}:{type(exc).__name__}")

    # FRED WTI & Brent spot
    if include_fred:
        fred_fn = fred_fetcher or mas._default_fred_csv_fetch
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
                mas.log.warning("fred_spot_sync_failed series=%s error=%s", fred_id, exc)
                errors.append(f"fred:{fred_id}:{type(exc).__name__}")

    written_dim = 0
    written_deriv = 0
    written_spot = 0
    written_macro = 0
    with mas.LakeIngestRun(
        "futures_and_spot_daily",
        mode="incremental",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
    ) as run:
        with run.write_transaction() as conn:
            if dim_rows:
                written_dim = mas.upsert_many(conn, "dim_assets", DIM_ASSET_COLS, dim_rows)
            if deriv_rows:
                written_deriv = mas.upsert_many(
                    conn, "derivatives_daily_raw", DERIV_COLS, deriv_rows
                )
            if spot_rows:
                written_spot = mas.upsert_many(
                    conn, "commodity_spot_fundamentals_pit", SPOT_COLS, spot_rows
                )
            # Re-derive futures->spot/macro mirrors so `commodity_spot_fundamentals_pit` stays in sync
            d_macro, d_spot = mas._derive_spread_and_futures_series(conn, ref_today)
            if d_macro:
                written_macro = mas.upsert_many(
                    conn,
                    "macro_series_pit",
                    mas.MACRO_COLS,
                    [tuple(r.get(c) for c in mas.MACRO_COLS) for r in d_macro],
                )
            if d_spot:
                written_spot += mas.upsert_many(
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


def _default_sina_global_kline(sina_sym: str) -> list[dict[str, Any]]:
    mas = _facade()
    url = (
        "https://stock2.finance.sina.com.cn/futures/api/jsonp.php/"
        f"var%20x=/GlobalFuturesService.getGlobalFuturesDailyKLine?symbol={sina_sym}"
    )
    raw = mas._no_proxy_get(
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
    mas = _facade()
    mas.strip_proxies()
    t0 = time.monotonic()
    mas.ensure_databases(db_path=db_path)
    ref_today = today or mas._shanghai_today()
    today_str = ref_today.isoformat()
    fn = fetcher or mas._default_sina_global_kline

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
            mas.log.warning("global_commodity_sync_failed symbol=%s error=%s", canonical, exc)
            errors.append(f"{canonical}:{type(exc).__name__}")
        if fetcher is None:
            time.sleep(0.05)

    written_bars = 0
    written_spot = 0
    with mas.LakeIngestRun(
        "global_commodities_daily",
        mode="incremental",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
    ) as run:
        written_dim = 0
        with run.write_transaction() as conn:
            if dim_rows:
                written_dim = mas.upsert_many(conn, "dim_assets", DIM_ASSET_COLS, dim_rows)
            if bar_rows:
                written_bars = mas.upsert_many(conn, "bars_daily_raw", BAR_COLS, bar_rows)
            if spot_rows:
                written_spot = mas.upsert_many(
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
