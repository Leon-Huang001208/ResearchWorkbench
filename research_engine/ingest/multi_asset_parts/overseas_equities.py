"""P1.3: Full-market HK & US equities universe, paginated daily snapshot, and kline backfill."""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from research_engine import DB_PATH, LAKE_ROOT

from .common import BAR_COLS, DIM_ASSET_COLS, _f, _facade


def sync_overseas_equity_universe(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    research_web_root: Path | None = None,
) -> dict[str, Any]:
    """Import full-market HK (~2,800) & US (~21,500) stock catalogs from asset-directory into `dim_assets`."""
    mas = _facade()
    mas.ensure_databases(db_path=db_path)
    root = research_web_root or mas.DEFAULT_RESEARCH_WEB_ROOT
    today_str = mas._shanghai_today().isoformat()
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
            mas.log.warning("overseas_universe_read_failed path=%s error=%s", idx_path, exc)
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
    with mas.LakeIngestRun(
        "overseas_equity_universe",
        mode="incremental",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
    ) as run:
        if dim_rows:
            with run.write_transaction() as conn:
                written = mas.upsert_many(conn, "dim_assets", DIM_ASSET_COLS, dim_rows)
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
    mas = _facade()
    url = (
        "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
        f"Market_Center.getHKStockData?page={page}&num={page_size}&sort=symbol&asc=1&node=qbgg_hk&_s_r_a=init"
    )
    raw = mas._no_proxy_get(
        url, timeout=12.0, headers={"Referer": "https://vip.stock.finance.sina.com.cn/mkt/"}
    ).decode("gbk", errors="replace")
    arr = json.loads(raw)
    return arr if isinstance(arr, list) else []


def _default_sina_us_page(page: int, page_size: int = 60) -> tuple[int, list[dict[str, Any]]]:
    mas = _facade()
    url = (
        "https://stock.finance.sina.com.cn/usstock/api/jsonp.php/"
        f"IO.XSRV2.CallbackList['x']/US_CategoryService.getList?page={page}&num={page_size}&sort=&asc=0&market=&id="
    )
    raw = mas._no_proxy_get(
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
    mas = _facade()
    mas.strip_proxies()
    t0 = time.monotonic()
    mas.ensure_databases(db_path=db_path)

    with mas.connect_research(db_path=db_path, readonly=True) as conn:
        eff_hk_date = hk_trade_date or mas._latest_benchmark_date(conn, "HSI.HK")
        eff_us_date = us_trade_date or mas._latest_benchmark_date(conn, "SPX.US")

    mkt_set = {str(m).strip().upper() for m in markets}
    errors: list[str] = []
    hk_written = 0
    us_written = 0
    hk_bars: list[tuple[Any, ...]] = []
    hk_dims: list[tuple[Any, ...]] = []
    us_bars: list[tuple[Any, ...]] = []
    us_dims: list[tuple[Any, ...]] = []

    if "HK" in mkt_set:
        hk_fn = hk_page_fetcher or mas._default_sina_hk_page
        seen_hk: set[str] = set()
        for page in range(1, max(1, int(max_hk_pages)) + 1):
            try:
                arr = hk_fn(page)
            except Exception as exc:  # noqa: BLE001
                mas.log.warning("sina_hk_page_failed page=%d error=%s", page, exc)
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
        us_fn = us_page_fetcher or mas._default_sina_us_page
        seen_us: set[str] = set()
        total_reported = 0
        for page in range(1, max(1, int(max_us_pages)) + 1):
            try:
                total_cnt, arr = us_fn(page)
                if total_cnt > 0:
                    total_reported = total_cnt
            except Exception as exc:  # noqa: BLE001
                mas.log.warning("sina_us_page_failed page=%d error=%s", page, exc)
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

    with mas.LakeIngestRun(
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
                    hk_dim_w = mas.upsert_many(conn, "dim_assets", DIM_ASSET_COLS, hk_dims)
                if hk_bars:
                    hk_written = mas.upsert_many(conn, "bars_daily_raw", BAR_COLS, hk_bars)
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
                    us_dim_w = mas.upsert_many(conn, "dim_assets", DIM_ASSET_COLS, us_dims)
                if us_bars:
                    us_written = mas.upsert_many(conn, "bars_daily_raw", BAR_COLS, us_bars)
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
    mas = _facade()
    code, exch = symbol.split(".", 1)
    candidates = (
        [f"hk{code.zfill(5)}"] if exch == "HK" else [f"us{code}.OQ", f"us{code}.N", f"us{code}"]
    )
    for tcode in candidates:
        url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={tcode},day,,,{lookback_days},qfq"
        raw = mas._no_proxy_get(url, timeout=10.0).decode("utf-8", errors="replace")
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
    mas = _facade()
    mas.strip_proxies()
    t0 = time.monotonic()
    mas.ensure_databases(db_path=db_path)
    fn = fetcher or mas._default_tencent_overseas_kline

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
    with mas.LakeIngestRun(
        "overseas_equity_history_backfill",
        mode="backfill",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
        detail={"symbols_requested": len(symbols)},
    ) as run:
        if bar_rows:
            with run.write_transaction() as conn:
                written = mas.upsert_many(conn, "bars_daily_raw", BAR_COLS, bar_rows)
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
