"""P0.1: A-share missing trading day detection, gap backfill, and adjustment factors."""

from __future__ import annotations

import json
import socket
import time
from collections.abc import Callable, Sequence
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from research_engine import DB_PATH, LAKE_ROOT

from .common import ADJ_FACTOR_COLS, BAR_COLS, _f, _facade


def detect_missing_a_share_dates(
    *,
    db_path: Path = DB_PATH,
    lookback_trading_days: int = 15,
    min_stock_count: int = 3000,
    benchmark_symbol: str = "000300.SH",
) -> list[str]:
    """Return recent A-share trading dates where stock bar count is below `min_stock_count`."""
    mas = _facade()
    if not db_path.is_file():
        return []
    with mas.connect_research(db_path=db_path, readonly=True) as conn:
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
    mas = _facade()
    code, exch = symbol.split(".", 1)
    tcode = f"{exch.lower()}{code}"
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={tcode},day,{start_date},{end_date},30,"
    raw = mas._no_proxy_get(url, timeout=10.0).decode("utf-8", errors="replace")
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
    mas = _facade()
    try:
        bs_mod.logout()
    except Exception as exc:  # noqa: BLE001
        mas.log.debug("baostock_reconnect_logout_ignored error=%s", exc)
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
    mas = _facade()
    mas.strip_proxies()
    t0 = time.monotonic()
    mas.ensure_databases(db_path=db_path)

    dates_list = (
        sorted({str(d)[:10] for d in missing_dates if str(d).strip()})
        if missing_dates is not None
        else mas.detect_missing_a_share_dates(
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
        with mas.connect_research(db_path=db_path, readonly=True) as conn:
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
        with mas.connect_research(db_path=db_path, readonly=True) as conn:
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

    run = mas.LakeIngestRun(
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
                b_written = mas.upsert_many(conn, "bars_daily_raw", BAR_COLS, bar_buf)
                total_bars += b_written
            if factor_buf:
                f_written = mas.upsert_many(conn, "adjustment_factors", ADJ_FACTOR_COLS, factor_buf)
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
                                bs_code = mas.to_bs_code(sym)
                                if not bs_code:
                                    continue
                                if idx > 1 and idx % 500 == 0:
                                    mas._baostock_reconnect(bs)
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
                                            mas._baostock_reconnect(bs)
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
                                            mas.log.warning(
                                                "baostock_socket_retry sym=%s error=%s", sym, exc
                                            )
                                            mas._baostock_reconnect(bs)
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
                                mas.log.debug("baostock_logout_ignored error=%s", exc)
                finally:
                    socket.setdefaulttimeout(prev_timeout)

        if bj_syms:
            bj_fn = bj_fetcher or mas._fetch_bj_bars_tencent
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
    mas = _facade()
    mas.strip_proxies()
    t0 = time.monotonic()
    mas.ensure_databases(db_path=db_path)

    with mas.connect_research(db_path=db_path, readonly=True) as conn:
        if end_date is None:
            end_date = mas._latest_benchmark_date(conn)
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

    run = mas.LakeIngestRun(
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
            batch_w = mas.upsert_many(conn, "adjustment_factors", ADJ_FACTOR_COLS, buf)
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
                        bs_code = mas.to_bs_code(sym)
                        if not bs_code:
                            continue
                        if idx > 1 and idx % 500 == 0:
                            mas._baostock_reconnect(bs)
                        for attempt in range(2):
                            try:
                                rs_af = bs.query_adjust_factor(
                                    code=bs_code, start_date=start_date, end_date=end_date
                                )
                                if getattr(rs_af, "error_code", "1") != "0" and attempt == 0:
                                    mas._baostock_reconnect(bs)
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
                                    mas._baostock_reconnect(bs)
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
                        mas.log.debug("baostock_logout_ignored error=%s", exc)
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
