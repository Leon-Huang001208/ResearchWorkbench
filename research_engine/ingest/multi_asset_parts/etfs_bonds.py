"""P1.2: Full-market A-share ETFs, exchange fund NAVs, and active convertible bonds."""

from __future__ import annotations

import json
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from research_engine import DB_PATH, LAKE_ROOT

from .common import (
    BAR_COLS,
    BOND_COLS,
    DIM_ASSET_COLS,
    FUND_RECORD_COLS,
    _f,
    _facade,
    _normalize_cn_prefixed_symbol,
)


def sync_all_etfs_and_fund_nav_incremental(
    *,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    trade_date: str | None = None,
    etf_spot_fetcher: Callable[[], Any] | None = None,
    fund_nav_fetcher: Callable[[], Any] | None = None,
) -> dict[str, Any]:
    """Sync all active A-share ETFs (~1,750) into `bars_daily_raw` and exchange ETF NAVs into `fund_records_pit`."""
    mas = _facade()
    mas.strip_proxies()
    t0 = time.monotonic()
    mas.ensure_databases(db_path=db_path)

    with mas.connect_research(db_path=db_path, readonly=True) as conn:
        eff_date = trade_date or mas._latest_benchmark_date(conn)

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
        mas.log.warning("all_etf_sync_failed error=%s", exc)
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
        mas.log.warning("fund_nav_sync_failed error=%s", exc)
        errors.append(f"fund_nav:{type(exc).__name__}")

    written_bars = 0
    written_funds = 0
    with mas.LakeIngestRun(
        "all_etfs_and_fund_nav_daily",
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
            if fund_rows:
                written_funds = mas.upsert_many(
                    conn, "fund_records_pit", FUND_RECORD_COLS, fund_rows
                )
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
    mas = _facade()
    out: list[dict[str, Any]] = []
    for page in range(1, max_pages + 1):
        url = (
            "https://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
            f"Market_Center.getHQNodeData?page={page}&num=80&sort=symbol&asc=1&node=hskzz_z"
        )
        arr: list[dict[str, Any]] | None = None
        for attempt in range(3):
            try:
                raw = mas._no_proxy_get(
                    url,
                    timeout=10.0,
                    headers={"Referer": "https://vip.stock.finance.sina.com.cn/mkt/"},
                ).decode("gbk", errors="replace")
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    arr = parsed
                    break
            except Exception as exc:  # noqa: BLE001
                mas.log.debug(
                    "sina_cb_page_retry page=%d attempt=%d error=%s", page, attempt + 1, exc
                )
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
    mas = _facade()
    mas.strip_proxies()
    t0 = time.monotonic()
    mas.ensure_databases(db_path=db_path)

    with mas.connect_research(db_path=db_path, readonly=True) as conn:
        eff_date = trade_date or mas._latest_benchmark_date(conn)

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
            rows_iter = mas._fetch_sina_cb_rows_paginated()
            if not rows_iter:
                import akshare as ak

                cb_fn = getattr(ak, "bond_cb_realtime_sina", None) or getattr(
                    ak, "bond_zh_hs_cov_spot", None
                )
                df_cb = cb_fn() if callable(cb_fn) else None
                if df_cb is not None and not getattr(df_cb, "empty", True):
                    rows_iter = [dict(r) for _, r in df_cb.iterrows()]
    except Exception as exc:  # noqa: BLE001
        mas.log.warning("convertible_bonds_sync_failed error=%s", exc)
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
    with mas.LakeIngestRun(
        "convertible_bonds_daily",
        mode="incremental",
        db_path=db_path,
        lake_root=lake_root,
        hold_lock=False,
    ) as run:
        written_dim = 0
        with run.write_transaction() as conn:
            if dim_rows:
                written_dim = mas.upsert_many(conn, "dim_assets", DIM_ASSET_COLS, dim_rows)
            if bond_rows:
                written = mas.upsert_many(conn, "bond_daily_raw", BOND_COLS, bond_rows)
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
