"""Native index & macro benchmark deep diagnosis engine."""

from __future__ import annotations

import json
import logging
import math
import sqlite3
import statistics
from collections.abc import Sequence
from contextlib import ExitStack
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from research_engine import DB_PATH
from research_engine.ingest.lake_store import connect_research
from research_engine.ops.diagnosis.metrics import (
    _compute_price_ladder_and_rr,
    _load_bars_for_native_asset,
    _resolve_index_5tier_rating,
    _resolve_index_composite_rating,
)
from research_engine.ops.diagnosis.registry import (
    _INDEX_FUTURES_MAP,
    SW1_SPEC_BY_NAME,
    NativeAssetSpec,
    _f,
    _resolve_native_spec,
    _table_columns,
    _table_exists,
)

log = logging.getLogger("research_engine.ops.asset_diagnosis")


def _latest_macro_series(
    conn: sqlite3.Connection,
    series_id: str,
    *,
    with_prev_n: int = 0,
) -> tuple[float | None, str | None, float | None]:
    """Return (latest_value, latest_date, delta_vs_prev_n) from `macro_series_pit` safely."""
    if not _table_exists(conn, "macro_series_pit"):
        return (None, None, None)
    try:
        lim = max(1, with_prev_n + 1)
        rows = conn.execute(
            """
            SELECT business_date, value
            FROM macro_series_pit
            WHERE series_id = ? AND value IS NOT NULL
            ORDER BY business_date DESC
            LIMIT ?
            """,
            (series_id, lim),
        ).fetchall()
        if not rows:
            return (None, None, None)
        v0 = _f(rows[0]["value"])
        dt0 = str(rows[0]["business_date"])[:10]
        delta = None
        if with_prev_n > 0 and len(rows) > 1 and v0 is not None:
            v_prev = _f(rows[-1]["value"])
            if v_prev is not None:
                delta = round(v0 - v_prev, 2)
        return (v0, dt0, delta)
    except sqlite3.Error as exc:
        log.warning("macro_series_read_failed series=%s err=%s", series_id, exc)
        return (None, None, None)


def _load_index_macro_and_derivatives(
    conn: sqlite3.Connection | None,
    spec: NativeAssetSpec,
    *,
    spot_close: float,
) -> dict[str, Any]:
    """Load non-technical derivatives, macro anchors, and style regime from local PIT lake."""
    ctx: dict[str, Any] = {}
    if conn is None:
        return ctx

    # 1. CN broad equity index: stock-index futures basis + market style + margin balance + 10Y yield
    if spec.market == "CN" and not spec.is_yield:
        fut_meta = _INDEX_FUTURES_MAP.get(spec.canonical_id)
        if fut_meta and _table_exists(conn, "derivatives_daily_raw"):
            fut_sym, fut_name = fut_meta
            try:
                frow = conn.execute(
                    """
                    SELECT trade_date, close, open_interest, pct_chg
                    FROM derivatives_daily_raw
                    WHERE symbol = ? AND close IS NOT NULL
                    ORDER BY trade_date DESC LIMIT 1
                    """,
                    (fut_sym,),
                ).fetchone()
                if frow is not None and spot_close > 0:
                    f_close = float(frow["close"])
                    basis_pct = round((f_close / spot_close - 1.0) * 100.0, 2)
                    oi_val = _f(frow["open_interest"])
                    ctx["futures"] = {
                        "symbol": fut_sym,
                        "name": fut_name,
                        "trade_date": str(frow["trade_date"])[:10],
                        "close": round(f_close, 2),
                        "basis_pct": basis_pct,
                        "basis_label": (
                            f"升水 {basis_pct:+.2f}%"
                            if basis_pct > 0.05
                            else (f"贴水 {basis_pct:+.2f}%" if basis_pct < -0.05 else "平水 0.00%")
                        ),
                        "open_interest_wan": round(oi_val / 10000.0, 1) if oi_val else None,
                    }
            except sqlite3.Error as exc:
                log.warning("index_futures_read_failed sym=%s err=%s", fut_sym, exc)

        if _table_exists(conn, "market_regime_daily"):
            try:
                mrow = conn.execute("""
                    SELECT trade_date, regime_label, trend_score, bubble_temp_score,
                           growth_vs_value_20d, large_vs_small_20d, details_json
                    FROM market_regime_daily
                    ORDER BY trade_date DESC LIMIT 1
                    """).fetchone()
                if mrow is not None:
                    details = {}
                    try:
                        details = json.loads(mrow["details_json"] or "{}")
                    except (TypeError, ValueError):
                        details = {}
                    cn10y = _f(details.get("cn_bond_10y"))
                    if cn10y is None:
                        cn10y, _, _ = _latest_macro_series(conn, "CN_BOND_10Y")
                    ctx["market_style"] = {
                        "trade_date": str(mrow["trade_date"])[:10],
                        "bubble_temp_score": (
                            round(float(mrow["bubble_temp_score"]), 1)
                            if _f(mrow["bubble_temp_score"]) is not None
                            else None
                        ),
                        "large_vs_small_20d": (
                            round(float(mrow["large_vs_small_20d"]), 1)
                            if _f(mrow["large_vs_small_20d"]) is not None
                            else None
                        ),
                        "growth_vs_value_20d": (
                            round(float(mrow["growth_vs_value_20d"]), 1)
                            if _f(mrow["growth_vs_value_20d"]) is not None
                            else None
                        ),
                        "cn_bond_10y_pct": round(cn10y, 3) if cn10y is not None else None,
                    }
            except sqlite3.Error as exc:
                log.warning("market_regime_read_failed err=%s", exc)

        margin_val, margin_dt, margin_chg20 = _latest_macro_series(
            conn, "CN_MARGIN_BALANCE_TOTAL_YI", with_prev_n=20
        )
        if margin_val is not None:
            ctx["margin"] = {
                "balance_yi": round(margin_val, 0),
                "as_of": margin_dt,
                "chg_20d_yi": round(margin_chg20, 0) if margin_chg20 is not None else None,
            }

    # 2. Gold benchmarks: US 10Y yield anchor + PBOC gold reserves (USD bn) + SHFE AU0
    elif spec.canonical_id in {"GC.CMX", "XAUUSD", "AU9999.SGE"}:
        us10y, _, us10y_chg = _latest_macro_series(conn, "US_BOND_10Y", with_prev_n=20)
        pboc_res, pboc_dt, _ = _latest_macro_series(conn, "CN_PBOC_GOLD_RESERVES")
        anchors: list[str] = []
        if us10y is not None:
            chg_s = f"（20日 {us10y_chg * 100:+.0f}bp）" if us10y_chg is not None else ""
            anchors.append(f"美债10Y {us10y:.2f}%{chg_s}")
        if pboc_res is not None:
            anchors.append(f"中国黄金储备 {pboc_res:.0f}亿美元（{str(pboc_dt or '')[:7]}）")
        if _table_exists(conn, "derivatives_daily_raw"):
            try:
                arow = conn.execute(
                    "SELECT close, pct_chg FROM derivatives_daily_raw WHERE symbol='AU0.FUT' ORDER BY trade_date DESC LIMIT 1"
                ).fetchone()
                if arow is not None and _f(arow["close"]) is not None:
                    p_s = (
                        f" {float(arow['pct_chg']):+.2f}%"
                        if _f(arow["pct_chg"]) is not None
                        else ""
                    )
                    anchors.append(f"沪金主力 {float(arow['close']):.2f}元/克{p_s}")
            except sqlite3.Error:
                pass
        if anchors:
            ctx["macro_anchors"] = anchors

    # 3. China 10Y Treasury yield: 10Y-2Y term spread + CPI + PMI + T0 futures
    elif spec.canonical_id == "CN_BOND_10Y":
        spread, _, _ = _latest_macro_series(conn, "CN_BOND_10Y_2Y")
        cpi, cpi_dt, _ = _latest_macro_series(conn, "CN_CPI_YOY")
        pmi, pmi_dt, _ = _latest_macro_series(conn, "CN_PMI_MFG")
        anchors = []
        if spread is not None:
            anchors.append(f"10Y-2Y利差 {spread * 100:.0f}bp")
        if cpi is not None:
            anchors.append(f"CPI同比 {cpi:+.1f}%（{str(cpi_dt or '')[:7]}）")
        if pmi is not None:
            anchors.append(f"制造业PMI {pmi:.1f}（{str(pmi_dt or '')[:7]}）")
        if _table_exists(conn, "derivatives_daily_raw"):
            try:
                trow = conn.execute(
                    "SELECT close, pct_chg FROM derivatives_daily_raw WHERE symbol='T0.FUT' ORDER BY trade_date DESC LIMIT 1"
                ).fetchone()
                if trow is not None and _f(trow["close"]) is not None:
                    p_s = (
                        f" {float(trow['pct_chg']):+.2f}%"
                        if _f(trow["pct_chg"]) is not None
                        else ""
                    )
                    anchors.append(f"10Y国债期货T0 {float(trow['close']):.3f}{p_s}")
            except sqlite3.Error:
                pass
        if anchors:
            ctx["macro_anchors"] = anchors

    return ctx


def _compute_index_lookthrough(
    conn: sqlite3.Connection | None,
    index_code: str,
    *,
    as_of_date: str,
    cn_bond_10y: float | None = None,
) -> dict[str, Any]:
    """Bottom-up look-through of a broad index into SW1 sectors, constituent health, valuation & top weights."""
    if conn is None or not _table_exists(conn, "industry_membership_pit"):
        return {}
    try:
        eff_row = conn.execute(
            "SELECT MAX(effective_from) FROM industry_membership_pit WHERE index_code = ?",
            (index_code,),
        ).fetchone()
        latest_eff = str(eff_row[0]) if (eff_row and eff_row[0]) else None
        if not latest_eff:
            return {}

        mcols = _table_columns(conn, "industry_membership_pit")
        has_dim = _table_exists(conn, "dim_assets")
        dim_cols = _table_columns(conn, "dim_assets") if has_dim else set()
        sel_name = "d.name" if (has_dim and "name" in dim_cols) else "m.symbol"
        sel_sec = "d.sector_sw1" if (has_dim and "sector_sw1" in dim_cols) else "NULL"
        join_dim = "LEFT JOIN dim_assets d ON d.symbol = m.symbol" if has_dim else ""
        has_wt = "weight" in mcols

        mrows = conn.execute(
            f"""
            SELECT m.symbol, {sel_name} AS name, {sel_sec} AS sector_sw1,
                   {"m.weight" if has_wt else "NULL"} AS weight
            FROM industry_membership_pit m
            {join_dim}
            WHERE m.index_code = ? AND m.effective_from = ?
            ORDER BY COALESCE({"m.weight" if has_wt else "0"}, 0) DESC, m.symbol ASC
            """,
            (index_code, latest_eff),
        ).fetchall()
        if not mrows:
            return {}

        members: list[dict[str, Any]] = []
        for r in mrows:
            sym = str(r["symbol"])
            wt = _f(r["weight"])
            members.append(
                {
                    "symbol": sym,
                    "name": str(r["name"] or sym),
                    "sector_sw1": str(r["sector_sw1"] or "").strip(),
                    "weight_pct": float(wt) if (wt is not None and wt > 0) else 0.0,
                }
            )

        # Fallback SW1 sector lookup from SW2021 rows if dim_assets.sector_sw1 was empty
        missing_sec_syms = [m["symbol"] for m in members if not m["sector_sw1"]]
        if missing_sec_syms and "taxonomy" in mcols and "industry_name" in mcols:
            ph_m = ",".join("?" for _ in missing_sec_syms)
            sw_rows = conn.execute(
                f"""
                SELECT symbol, industry_name
                FROM industry_membership_pit
                WHERE taxonomy = 'SW2021' AND symbol IN ({ph_m})
                """,
                missing_sec_syms,
            ).fetchall()
            sw_map = {str(r["symbol"]): str(r["industry_name"] or "") for r in sw_rows}
            for m in members:
                if not m["sector_sw1"] and m["symbol"] in sw_map:
                    m["sector_sw1"] = sw_map[m["symbol"]]

        # Normalize weights if unpopulated (equal-weight fallback)
        raw_total_wt = sum(m["weight_pct"] for m in members)
        if raw_total_wt <= 0:
            eq_wt = 100.0 / len(members)
            for m in members:
                m["weight_pct"] = eq_wt
            raw_total_wt = 100.0

        syms = [m["symbol"] for m in members]
        ph = ",".join("?" for _ in syms)

        # Compute dynamic lookback date (approx 65 trading days ≈ 115 calendar days)
        try:
            as_of_dt = date.fromisoformat(as_of_date[:10])
        except ValueError:
            as_of_dt = date.today()
        cutoff_bars = (as_of_dt - timedelta(days=115)).isoformat()
        cutoff_fin = (as_of_dt - timedelta(days=540)).isoformat()

        # 1. Batch price/valuation bars for all constituents
        bars_by_sym: dict[str, list[tuple[float, float | None, float | None, float | None]]] = {}
        if _table_exists(conn, "bars_daily_raw"):
            bcols = _table_columns(conn, "bars_daily_raw")
            pe_expr = "pe_ttm" if "pe_ttm" in bcols else "NULL"
            pb_expr = "pb_mrq" if "pb_mrq" in bcols else "NULL"
            pct_expr = "pct_chg" if "pct_chg" in bcols else "NULL"
            brows = conn.execute(
                f"""
                SELECT symbol, close, {pct_expr} AS pct_chg, {pe_expr} AS pe_ttm, {pb_expr} AS pb_mrq
                FROM bars_daily_raw
                WHERE symbol IN ({ph}) AND trade_date >= ? AND close IS NOT NULL AND close > 0
                ORDER BY symbol ASC, trade_date ASC
                """,
                [*syms, cutoff_bars],
            ).fetchall()
            for r in brows:
                bars_by_sym.setdefault(str(r["symbol"]), []).append(
                    (
                        float(r["close"]),
                        _f(r["pct_chg"]),
                        _f(r["pe_ttm"]),
                        _f(r["pb_mrq"]),
                    )
                )

        # 2. Batch latest ROE & YoY Net Income from financial_records_pit
        fin_by_sym: dict[str, tuple[float | None, float | None]] = {}
        if _table_exists(conn, "financial_records_pit"):
            fcols = _table_columns(conn, "financial_records_pit")
            if "roe_avg" in fcols and "yoy_ni" in fcols:
                frows = conn.execute(
                    f"""
                    SELECT symbol, roe_avg, yoy_ni
                    FROM financial_records_pit
                    WHERE symbol IN ({ph}) AND business_date >= ?
                      AND (roe_avg IS NOT NULL OR yoy_ni IS NOT NULL)
                    ORDER BY symbol ASC, business_date DESC
                    """,
                    [*syms, cutoff_fin],
                ).fetchall()
                for r in frows:
                    s = str(r["symbol"])
                    prev_roe, prev_yoy = fin_by_sym.get(s, (None, None))
                    new_roe = prev_roe if prev_roe is not None else _f(r["roe_avg"])
                    new_yoy = prev_yoy if prev_yoy is not None else _f(r["yoy_ni"])
                    fin_by_sym[s] = (new_roe, new_yoy)

        # 3. Latest veto flags (use indexed single-symbol MAX(trade_date) to avoid full-table scan)
        vetoed_syms: set[str] = set()
        if _table_exists(conn, "veto_flags_daily") and syms:
            v_dt_row = conn.execute(
                "SELECT MAX(trade_date) FROM veto_flags_daily WHERE symbol = ?",
                (syms[0],),
            ).fetchone()
            v_dt = str(v_dt_row[0]) if (v_dt_row and v_dt_row[0]) else None
            if v_dt:
                vrows = conn.execute(
                    f"SELECT symbol FROM veto_flags_daily WHERE trade_date = ? AND is_vetoed = 1 AND symbol IN ({ph})",
                    [v_dt, *syms],
                ).fetchall()
                vetoed_syms = {str(r["symbol"]) for r in vrows}

        # 4. Aggregate constituent health, valuation, sector breakdown, and enriched top weights
        above20_cnt = 0
        above60_cnt = 0
        bar_valid_cnt = 0
        pe_w_sum = 0.0
        pe_inv_sum = 0.0
        pb_w_sum = 0.0
        pb_inv_sum = 0.0
        roe_w_sum = 0.0
        roe_val_sum = 0.0
        yoy_vals: list[float] = []
        vetoed_cnt = 0
        vetoed_wt = 0.0

        sec_agg: dict[str, dict[str, Any]] = {}
        enriched_top: list[dict[str, Any]] = []

        for idx_i, m in enumerate(members):
            sym = m["symbol"]
            wt = m["weight_pct"]
            sec = m["sector_sw1"] or "其他"
            series = bars_by_sym.get(sym) or []
            c_last: float | None = None
            pct1: float | None = None
            ret20: float | None = None
            ret60: float | None = None
            pe_v: float | None = None
            pb_v: float | None = None

            if series:
                bar_valid_cnt += 1
                closes = [pt[0] for pt in series]
                c_last = closes[-1]
                pct1 = series[-1][1]
                if pct1 is None and len(closes) >= 2 and closes[-2] > 0:
                    pct1 = (c_last / closes[-2] - 1.0) * 100.0
                pe_v = series[-1][2]
                pb_v = series[-1][3]
                if len(closes) >= 2:
                    b20 = closes[-21] if len(closes) > 20 else closes[0]
                    b60 = closes[-61] if len(closes) > 60 else closes[0]
                    if b20 > 0:
                        ret20 = (c_last / b20 - 1.0) * 100.0
                    if b60 > 0:
                        ret60 = (c_last / b60 - 1.0) * 100.0
                ma20_s = sum(closes[-20:]) / min(20, len(closes))
                ma60_s = sum(closes[-60:]) / min(60, len(closes))
                if c_last >= ma20_s:
                    above20_cnt += 1
                if c_last >= ma60_s:
                    above60_cnt += 1
                if pe_v is not None and 0 < pe_v < 500:
                    pe_w_sum += wt
                    pe_inv_sum += wt / pe_v
                if pb_v is not None and 0 < pb_v < 100:
                    pb_w_sum += wt
                    pb_inv_sum += wt / pb_v

            roe_raw, yoy_raw = fin_by_sym.get(sym, (None, None))
            # financial_records_pit stores roe_avg and yoy_ni as decimal ratios (e.g. 0.2447 -> 24.5%)
            roe_v = (roe_raw * 100.0) if roe_raw is not None else None
            yoy_v = (yoy_raw * 100.0) if yoy_raw is not None else None
            if roe_v is not None and -80.0 < roe_v < 150.0:
                roe_w_sum += wt
                roe_val_sum += wt * roe_v
            if yoy_v is not None and -500.0 < yoy_v < 1000.0:
                yoy_vals.append(yoy_v)

            is_vetoed = sym in vetoed_syms
            if is_vetoed:
                vetoed_cnt += 1
                vetoed_wt += wt

            sa = sec_agg.setdefault(
                sec,
                {
                    "sector_name": sec,
                    "weight_pct": 0.0,
                    "member_count": 0,
                    "r20_w_sum": 0.0,
                    "r20_val_sum": 0.0,
                    "r60_w_sum": 0.0,
                    "r60_val_sum": 0.0,
                },
            )
            sa["weight_pct"] += wt
            sa["member_count"] += 1
            if ret20 is not None:
                sa["r20_w_sum"] += wt
                sa["r20_val_sum"] += wt * ret20
            if ret60 is not None:
                sa["r60_w_sum"] += wt
                sa["r60_val_sum"] += wt * ret60

            if idx_i < 10:
                enriched_top.append(
                    {
                        "symbol": sym,
                        "name": m["name"],
                        "sector_sw1": sec,
                        "weight_pct": round(wt, 2),
                        "close": round(c_last, 2) if c_last is not None else None,
                        "pct_chg_1d": round(pct1, 2) if pct1 is not None else None,
                        "ret_20d_pct": round(ret20, 1) if ret20 is not None else None,
                        "pe_ttm": round(pe_v, 1) if (pe_v is not None and pe_v > 0) else None,
                        "roe_pct": round(roe_v, 1) if roe_v is not None else None,
                        "is_vetoed": is_vetoed,
                    }
                )

        # 5. Fetch official SW1 index 20D/60D returns for top sectors when present
        sw1_idx_returns: dict[str, tuple[float | None, float | None]] = {}
        sw1_codes = [SW1_SPEC_BY_NAME[s].index_code for s in sec_agg if s in SW1_SPEC_BY_NAME]
        if sw1_codes and _table_exists(conn, "bars_daily_raw"):
            ph_sw = ",".join("?" for _ in sw1_codes)
            sw_brows = conn.execute(
                f"""
                SELECT symbol, close
                FROM bars_daily_raw
                WHERE symbol IN ({ph_sw}) AND trade_date >= ? AND close IS NOT NULL AND close > 0
                ORDER BY symbol ASC, trade_date ASC
                """,
                [*sw1_codes, cutoff_bars],
            ).fetchall()
            sw_series: dict[str, list[float]] = {}
            for r in sw_brows:
                sw_series.setdefault(str(r["symbol"]), []).append(float(r["close"]))
            for code_sw, clist in sw_series.items():
                if len(clist) >= 2:
                    c_end = clist[-1]
                    b20 = clist[-21] if len(clist) > 20 else clist[0]
                    b60 = clist[-61] if len(clist) > 60 else clist[0]
                    r20 = round((c_end / b20 - 1.0) * 100.0, 1) if b20 > 0 else None
                    r60 = round((c_end / b60 - 1.0) * 100.0, 1) if b60 > 0 else None
                    sw1_idx_returns[code_sw] = (r20, r60)

        # Build sorted sector_breakdown with attribution contribution
        norm_scale = 100.0 / raw_total_wt if raw_total_wt > 0 else 1.0
        sector_breakdown: list[dict[str, Any]] = []
        for sa in sorted(sec_agg.values(), key=lambda x: x["weight_pct"], reverse=True):
            sname = sa["sector_name"]
            sw_spec = SW1_SPEC_BY_NAME.get(sname)
            sw_code = sw_spec.index_code if sw_spec else ""
            wt_norm = round(sa["weight_pct"] * norm_scale, 1)
            mem_r20 = (sa["r20_val_sum"] / sa["r20_w_sum"]) if sa["r20_w_sum"] > 0 else None
            mem_r60 = (sa["r60_val_sum"] / sa["r60_w_sum"]) if sa["r60_w_sum"] > 0 else None
            idx_r20, idx_r60 = sw1_idx_returns.get(sw_code, (None, None))
            # Display constituent-weighted return inside this index for exact attribution; fall back to SW1 index
            eff_r20 = round(mem_r20, 1) if mem_r20 is not None else idx_r20
            eff_r60 = round(mem_r60, 1) if mem_r60 is not None else idx_r60
            contrib_20d = round(wt_norm * eff_r20 / 100.0, 2) if eff_r20 is not None else None
            sector_breakdown.append(
                {
                    "sector_name": sname,
                    "index_code": sw_code,
                    "weight_pct": wt_norm,
                    "member_count": sa["member_count"],
                    "ret_20d_pct": eff_r20,
                    "ret_60d_pct": eff_r60,
                    "sw1_index_ret_20d_pct": idx_r20,
                    "contrib_20d_pp": contrib_20d,
                }
            )

        # Build concise 1-line sector attribution takeaway
        top5_wt = round(sum(s["weight_pct"] for s in sector_breakdown[:5]), 1)
        valid_contrib = [s for s in sector_breakdown if s.get("contrib_20d_pp") is not None]
        pos_drivers = sorted(
            [s for s in valid_contrib if float(s["contrib_20d_pp"]) > 0.05],
            key=lambda x: float(x["contrib_20d_pp"]),
            reverse=True,
        )[:2]
        neg_drags = sorted(
            [s for s in valid_contrib if float(s["contrib_20d_pp"]) < -0.05],
            key=lambda x: float(x["contrib_20d_pp"]),
        )[:2]
        attr_parts: list[str] = [f"前5大行业合计占 {top5_wt:.1f}%"]
        if pos_drivers:
            d_txt = "、".join(
                f"{s['sector_name']}({s['contrib_20d_pp']:+.2f}pp)" for s in pos_drivers
            )
            attr_parts.append(f"近20日主要拉动：{d_txt}")
        if neg_drags:
            g_txt = "、".join(
                f"{s['sector_name']}({s['contrib_20d_pp']:+.2f}pp)" for s in neg_drags
            )
            attr_parts.append(f"主要拖累：{g_txt}")

        w_pe = round(pe_w_sum / pe_inv_sum, 1) if pe_inv_sum > 0 else None
        w_pb = round(pb_w_sum / pb_inv_sum, 2) if pb_inv_sum > 0 else None
        w_roe = round(roe_val_sum / roe_w_sum, 1) if roe_w_sum > 0 else None
        med_yoy = round(statistics.median(yoy_vals), 1) if yoy_vals else None
        erp_pct = (
            round((100.0 / w_pe) - cn_bond_10y, 2)
            if (w_pe is not None and w_pe > 0 and cn_bond_10y is not None)
            else None
        )

        constituent_health = {
            "total_count": len(members),
            "bar_valid_count": bar_valid_cnt,
            "weight_as_of": latest_eff,
            "pct_above_ma20": (
                round(above20_cnt * 100.0 / bar_valid_cnt, 1) if bar_valid_cnt > 0 else None
            ),
            "pct_above_ma60": (
                round(above60_cnt * 100.0 / bar_valid_cnt, 1) if bar_valid_cnt > 0 else None
            ),
            "weighted_pe_ttm": w_pe,
            "weighted_pb_mrq": w_pb,
            "weighted_roe_pct": w_roe,
            "median_yoy_ni_pct": med_yoy,
            "vetoed_count": vetoed_cnt,
            "vetoed_weight_pct": round(vetoed_wt * norm_scale, 2),
            "erp_pct": erp_pct,
            "cn_bond_10y_pct": round(cn_bond_10y, 3) if cn_bond_10y is not None else None,
        }

        return {
            "sector_breakdown": sector_breakdown,
            "sector_attribution": {
                "top5_weight_pct": top5_wt,
                "top_drivers": pos_drivers,
                "top_drags": neg_drags,
                "summary_text": "；".join(attr_parts),
            },
            "constituent_health": constituent_health,
            "top_constituents": enriched_top,
        }
    except sqlite3.Error as exc:
        log.warning("index_lookthrough_failed code=%s err=%s", index_code, exc)
        return {}


def diagnose_native_index(
    symbol_or_alias: str,
    *,
    db_path: Path = DB_PATH,
    live_quote: dict[str, Any] | None = None,
    kline_bars: Sequence[dict[str, Any]] | None = None,
    constituents: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Produce structured payload for the Native Index / Macro Benchmark Deep Diagnosis Card."""
    spec = _resolve_native_spec(symbol_or_alias)
    if spec is None:
        return {
            "available": False,
            "symbol": str(symbol_or_alias or ""),
            "reason": f"unknown_native_index_or_benchmark:{symbol_or_alias!r}",
        }

    with ExitStack() as stack:
        conn: sqlite3.Connection | None = None
        if db_path and Path(db_path).is_file():
            conn = stack.enter_context(connect_research(db_path=Path(db_path), readonly=True))

        bars, source_note = _load_bars_for_native_asset(
            conn, spec, kline_bars=kline_bars, limit=120
        )

        # Merge optional live_quote seamlessly onto bar history
        lq = live_quote if isinstance(live_quote, dict) else {}
        live_px = _f(lq.get("price") if lq.get("price") is not None else lq.get("close"))
        live_pct = _f(
            lq.get("change_pct") if lq.get("change_pct") is not None else lq.get("pct_chg")
        )
        live_date = str(lq.get("as_of") or lq.get("trade_date") or "")[:10]
        live_pe = _f(lq.get("pe_ttm") if lq.get("pe_ttm") is not None else lq.get("pe"))
        live_pb = _f(lq.get("pb_mrq") if lq.get("pb_mrq") is not None else lq.get("pb"))

        if live_px is not None and (spec.is_yield or live_px > 0):
            eff_date = live_date or (bars[-1]["date"] if bars else "实时截面")
            if bars and bars[-1]["date"] == eff_date:
                bars[-1] = {**bars[-1], "close": live_px}
            else:
                bars.append(
                    {
                        "date": eff_date,
                        "close": live_px,
                        "high": _f(lq.get("high")) or live_px,
                        "low": _f(lq.get("low")) or live_px,
                        "volume": _f(lq.get("volume")) or 0.0,
                        "amount": _f(lq.get("amount")) or 0.0,
                        "pe_ttm": live_pe,
                        "pb_mrq": live_pb,
                    }
                )
            source_note = (
                f"{source_note}+live_quote" if source_note != "unavailable" else "live_quote"
            )

        if not bars:
            return {
                "available": False,
                "symbol": spec.canonical_id,
                "name": spec.display_name,
                "asset_type": spec.asset_type,
                "reason": "no_price_history_or_live_quote",
            }

        closes = [float(b["close"]) for b in bars]
        c0 = closes[-1]
        as_of_date = str(bars[-1]["date"])
        digits = 3 if (spec.is_yield or c0 < 20.0) else 2

        if live_pct is not None:
            pct_1d = round(live_pct, 2)
        elif len(closes) >= 2:
            if spec.is_yield:
                pct_1d = round((c0 - closes[-2]) * 100.0, 1)  # bp delta for yields
            else:
                pct_1d = round((c0 / closes[-2] - 1.0) * 100.0, 2)
        else:
            pct_1d = 0.0

        def _ret_n(n: int) -> float:
            if len(closes) < 2:
                return 0.0
            base = closes[-(n + 1)] if len(closes) > n else closes[0]
            if spec.is_yield:
                return round((c0 - base) * 100.0, 1)  # bp change
            return round((c0 / base - 1.0) * 100.0, 2) if base > 0 else 0.0

        ret_5d = _ret_n(5)
        ret_20d = _ret_n(20)
        ret_60d = _ret_n(60)

        # 60D realized volatility & max drawdown
        tail60 = closes[-60:]
        rets60: list[float] = []
        for i in range(1, len(tail60)):
            if spec.is_yield:
                rets60.append(-8.5 * (tail60[i] - tail60[i - 1]) / 100.0)
            elif tail60[i - 1] > 0:
                rets60.append(tail60[i] / tail60[i - 1] - 1.0)
        if rets60:
            mean_r = sum(rets60) / len(rets60)
            var_r = sum((r - mean_r) ** 2 for r in rets60) / max(1, len(rets60) - 1)
            vol_60d_ann_pct = round(math.sqrt(max(0.0, var_r)) * math.sqrt(252.0) * 100.0, 1)
        else:
            vol_60d_ann_pct = 0.0

        peak = tail60[0]
        max_dd = 0.0
        for px in tail60:
            peak = max(peak, px)
            if peak > 0:
                dd = (px / peak - 1.0) * 100.0
                max_dd = min(max_dd, dd)
        max_dd_60d_pct = round(max_dd, 1)

        # Valuation PE/PB & historical percentile when available
        pe_val = live_pe if live_pe is not None else _f(bars[-1].get("pe_ttm"))
        pb_val = live_pb if live_pb is not None else _f(bars[-1].get("pb_mrq"))
        pe_pctile = _f(lq.get("pe_percentile"))
        pb_pctile = _f(lq.get("pb_percentile"))

        if conn is not None and not spec.is_yield and _table_exists(conn, "bars_daily_raw"):
            bcols = _table_columns(conn, "bars_daily_raw")
            if "pe_ttm" in bcols and (pe_val is None or pe_pctile is None):
                vrows = conn.execute(
                    """
                    SELECT pe_ttm, pb_mrq FROM bars_daily_raw
                    WHERE symbol = ? AND pe_ttm IS NOT NULL AND pe_ttm > 0
                    ORDER BY trade_date DESC LIMIT 750
                    """,
                    (spec.canonical_id,),
                ).fetchall()
                hist_pes = [float(r[0]) for r in vrows if _f(r[0]) is not None and float(r[0]) > 0]
                hist_pbs = [float(r[1]) for r in vrows if _f(r[1]) is not None and float(r[1]) > 0]
                if pe_val is None and hist_pes:
                    pe_val = round(hist_pes[0], 1)
                if pb_val is None and hist_pbs:
                    pb_val = round(hist_pbs[0], 2)
                if pe_pctile is None and pe_val is not None and len(hist_pes) >= 10:
                    pe_pctile = round(
                        sum(1 for p in hist_pes if p <= pe_val) * 100.0 / len(hist_pes), 1
                    )
                if pb_pctile is None and pb_val is not None and len(hist_pbs) >= 10:
                    pb_pctile = round(
                        sum(1 for p in hist_pbs if p <= pb_val) * 100.0 / len(hist_pbs), 1
                    )

        # Non-technical macro/derivatives context & bottom-up constituent/sector look-through
        macro_ctx = _load_index_macro_and_derivatives(conn, spec, spot_close=c0)
        cn_bond_10y_ref = _f((macro_ctx.get("market_style") or {}).get("cn_bond_10y_pct"))
        lookthrough = (
            _compute_index_lookthrough(
                conn,
                spec.canonical_id,
                as_of_date=as_of_date,
                cn_bond_10y=cn_bond_10y_ref,
            )
            if (not spec.is_yield and spec.asset_type == "index")
            else {}
        )
        health = lookthrough.get("constituent_health") or {}
        valuation_source = "native_index" if pe_val is not None else ""
        if pe_val is None and health.get("weighted_pe_ttm") is not None:
            pe_val = _f(health.get("weighted_pe_ttm"))
            valuation_source = "constituent_weighted"
        if pb_val is None and health.get("weighted_pb_mrq") is not None:
            pb_val = _f(health.get("weighted_pb_mrq"))

        ladder, rr = _compute_price_ladder_and_rr(closes, is_yield=spec.is_yield)
        tech_rating_info = _resolve_index_5tier_rating(
            close=c0,
            ma20=float(ladder["ma20"]),
            ma60=float(ladder["ma60"]),
            boll_upper=float(ladder["boll_upper"]),
            boll_lower=float(ladder["boll_lower"]),
            ret_20d_pct=ret_20d,
            ret_60d_pct=ret_60d,
            pe_pctile=pe_pctile,
            is_yield=spec.is_yield,
        )
        rating_info = _resolve_index_composite_rating(
            tech_info=tech_rating_info,
            close=c0,
            ma20=float(ladder["ma20"]),
            ma60=float(ladder["ma60"]),
            health=health,
            sector_breakdown=lookthrough.get("sector_breakdown") or [],
            macro_ctx=macro_ctx,
            is_yield=spec.is_yield,
        )

        # Build 4-cell symmetric KPI grid (2x2 mobile layout, zero bare "--")
        chg_label = f"{pct_1d:+.1f}bp" if spec.is_yield else f"{pct_1d:+.2f}%"
        mom20_label = f"{ret_20d:+.1f}bp" if spec.is_yield else f"{ret_20d:+.1f}%"
        mom60_label = f"{ret_60d:+.1f}bp" if spec.is_yield else f"{ret_60d:+.1f}%"
        if pe_val is not None and pe_pctile is not None:
            val_kpi_value = f"PE {pe_val:.1f}x"
            val_kpi_sub = f"历史分位 {pe_pctile:.0f}%" + (
                f" · PB {pb_val:.2f}" if pb_val is not None else ""
            )
        elif pe_val is not None:
            val_kpi_value = f"PE {pe_val:.1f}x"
            val_kpi_sub = f"PB {pb_val:.2f}x" if pb_val is not None else "原生指数估值"
        elif spec.is_yield:
            val_kpi_value = f"{c0:.3f}%"
            val_kpi_sub = f"距 MA60 {(c0 - float(ladder['ma60'])) * 100:+.1f}bp"
        else:
            ma60_val = float(ladder["ma60"]) if ladder.get("ma60") else None
            rel_ma60 = ((c0 / ma60_val) - 1.0) * 100.0 if (ma60_val and ma60_val > 0) else None
            val_kpi_value = f"趋势 {rating_info['score']:.0f}分"
            if rel_ma60 is not None:
                val_kpi_sub = (
                    f"高于60日线 {abs(rel_ma60):.1f}%"
                    if rel_ma60 >= 0
                    else f"低于60日线 {abs(rel_ma60):.1f}%"
                )
            else:
                val_kpi_sub = "原生基准定位"

        kpis = [
            {
                "label": f"最新点位（{spec.unit}）" if not spec.is_yield else "最新收益率",
                "value": f"{c0:.{digits}f}{'%' if spec.is_yield else ''}",
                "sub": f"日变动 {chg_label}",
                "color": "red" if pct_1d > 0 else ("green" if pct_1d < 0 else "grey"),
            },
            {
                "label": "20日 / 60日动量",
                "value": mom20_label,
                "sub": f"60日 {mom60_label} · 5日 {ret_5d:+.1f}{'bp' if spec.is_yield else '%'}",
                "color": "red" if ret_20d > 0 else ("green" if ret_20d < 0 else "grey"),
            },
            {
                "label": "60日波动与回撤",
                "value": f"年化 {vol_60d_ann_pct:.1f}%",
                "sub": f"近60日最大回撤 {max_dd_60d_pct:.1f}%",
                "color": "orange" if vol_60d_ann_pct >= 28.0 else "blue",
            },
            {
                "label": "估值 / 趋势水位" if pe_val is not None else "配置趋势评分",
                "value": val_kpi_value,
                "sub": val_kpi_sub,
                "color": rating_info["theme"]["text_color"],
            },
        ]

        # 60D smooth area chart series (chronological ascending with rolling MA20)
        series_60d: list[dict[str, Any]] = []
        start_idx = max(0, len(bars) - 60)
        for idx in range(start_idx, len(bars)):
            win = closes[max(0, idx - 19) : idx + 1]
            series_60d.append(
                {
                    "date": bars[idx]["date"],
                    "close": round(closes[idx], digits),
                    "ma20": round(sum(win) / len(win), digits),
                }
            )

        # Top constituents (injected preferred, fallback to bottom-up look-through from SQLite)
        top_const: list[dict[str, Any]] = []
        if constituents:
            for citem in list(constituents)[:10]:
                if not isinstance(citem, dict) or not citem.get("symbol"):
                    continue
                top_const.append(
                    {
                        "symbol": str(citem["symbol"]),
                        "name": str(citem.get("name") or citem["symbol"]),
                        "sector_sw1": str(citem.get("sector_sw1") or ""),
                        "weight_pct": _f(citem.get("weight_pct") or citem.get("weight")),
                        "close": _f(citem.get("close") or citem.get("price")),
                        "pct_chg_1d": _f(citem.get("pct_chg_1d") or citem.get("pct_chg")),
                        "ret_20d_pct": _f(citem.get("ret_20d_pct")),
                        "pe_ttm": _f(citem.get("pe_ttm")),
                        "roe_pct": _f(citem.get("roe_pct")),
                        "is_vetoed": bool(citem.get("is_vetoed")),
                    }
                )
        elif lookthrough.get("top_constituents"):
            top_const = list(lookthrough["top_constituents"])

        return {
            "available": True,
            "symbol": spec.canonical_id,
            "name": spec.display_name,
            "asset_type": spec.asset_type,
            "market": spec.market,
            "unit": spec.unit,
            "is_yield": spec.is_yield,
            "as_of_date": as_of_date,
            "close": round(c0, digits),
            "pct_chg_1d": pct_1d,
            "ret_5d_pct": ret_5d,
            "ret_20d_pct": ret_20d,
            "ret_60d_pct": ret_60d,
            "vol_60d_ann_pct": vol_60d_ann_pct,
            "max_dd_60d_pct": max_dd_60d_pct,
            "pe_ttm": pe_val,
            "pb_mrq": pb_val,
            "pe_percentile": pe_pctile,
            "pb_percentile": pb_pctile,
            "valuation_source": valuation_source,
            "rating": rating_info["rating"],
            "short_tag": rating_info["short_tag"],
            "trend_score": rating_info["score"],
            "tech_score": rating_info.get("tech_score", rating_info["score"]),
            "score_mode": rating_info.get("score_mode", "technical"),
            "score_breakdown": rating_info.get("score_breakdown") or {},
            "action_advice": rating_info["action"],
            "theme": rating_info["theme"],
            "kpis": kpis,
            "price_ladder": ladder,
            "risk_reward": rr,
            "series_60d": series_60d,
            "top_constituents": top_const,
            "sector_breakdown": lookthrough.get("sector_breakdown") or [],
            "sector_attribution": lookthrough.get("sector_attribution") or {},
            "constituent_health": health,
            "macro_context": macro_ctx,
            "tracking_footnote": spec.tracking_footnote,
            "source_note": source_note,
            "degraded": "proxy" in source_note,
        }
