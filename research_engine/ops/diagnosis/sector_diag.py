"""SW1 sector cycle stage, lookthrough, crowding, and leader resonance diagnosis engine."""

from __future__ import annotations

import json
import logging
import sqlite3
import statistics
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from research_engine import DB_PATH
from research_engine.ingest.lake_store import connect_research
from research_engine.ops.diagnosis.metrics import (
    _compute_price_ladder_and_rr,
    _compute_stock_7dim_quick,
)
from research_engine.ops.diagnosis.registry import (
    SEMANTIC_THEMES,
    _clamp,
    _f,
    _resolve_sw1_spec,
    _table_columns,
    _table_exists,
)

log = logging.getLogger("research_engine.ops.asset_diagnosis")


def _classify_sw1_cycle_stage(
    *,
    ret_20d: float,
    ret_60d: float,
    crowding: float,
    above_ma20: bool,
    above_ma60: bool,
) -> tuple[str, str, dict[str, str]]:
    """Map SW1 quantitative position to plain-Chinese PIT cycle stage & unified semantic color."""
    if crowding >= 1.2 and ret_20d >= 8.0:
        return (
            "过热拥挤期",
            f"近20日大涨 {ret_20d:+.1f}% 且交易拥挤度升至 {crowding:+.2f}，注意高位分化与止盈",
            dict(SEMANTIC_THEMES["warning_overheat"]),
        )
    if above_ma20 and above_ma60 and ret_20d > 2.0 and ret_60d > 0.0:
        return (
            "景气主升期",
            f"站稳双均线且 20/60日同步走强（{ret_20d:+.1f}% / {ret_60d:+.1f}%），拥挤度可控",
            dict(SEMANTIC_THEMES["strong_bull"]),
        )
    if above_ma20 and ret_20d > 0.0 and ret_60d <= 0.0:
        return (
            "左侧筑底修复期",
            f"短期企稳站回 MA20（20日 {ret_20d:+.1f}%），处于中期低位修复初期",
            dict(SEMANTIC_THEMES["neutral"]),
        )
    if (not above_ma20) and (not above_ma60) and ret_20d <= -5.0 and ret_60d <= -8.0:
        return (
            "下行出清期",
            f"双均线空头压制（20日 {ret_20d:+.1f}% / 60日 {ret_60d:+.1f}%），等待右侧企稳信号",
            dict(SEMANTIC_THEMES["veto_danger"]),
        )
    if not above_ma20 and not above_ma60:
        return (
            "弱势磨底期",
            f"中期承压于均线下方（拥挤度 {crowding:+.2f}），以防御观察和精选龙头为主",
            dict(SEMANTIC_THEMES["weak_defensive"]),
        )
    return (
        "震荡轮动期",
        f"行业呈结构轮动特征（20日 {ret_20d:+.1f}% · 拥挤度 {crowding:+.2f}），聚焦低吸不追高",
        dict(SEMANTIC_THEMES["neutral"]),
    )


def _crowding_zh_label(crowding: float) -> str:
    if crowding >= 1.2:
        return "拥挤过热"
    if crowding >= 0.5:
        return "拥挤偏热"
    if crowding <= -1.0:
        return "极低拥挤"
    if crowding <= -0.3:
        return "拥挤偏低"
    return "拥挤中性"


def _clean_sw2_name(raw: str) -> str:
    txt = str(raw or "").strip()
    for suf in ("Ⅲ", "Ⅱ", "II", "III"):
        if txt.endswith(suf):
            txt = txt[: -len(suf)].strip()
    return txt


def _compute_sw1_lookthrough(
    conn: sqlite3.Connection,
    member_meta: dict[str, tuple[str, str]],
    *,
    as_of_date: str,
) -> dict[str, Any]:
    """Bottom-up SW2 sub-sector breakdown and full-sector constituent health check."""
    if not member_meta:
        return {}
    try:
        syms = list(member_meta.keys())
        ph = ",".join("?" for _ in syms)
        try:
            as_of_dt = date.fromisoformat(as_of_date[:10])
        except ValueError:
            as_of_dt = date.today()
        cutoff_bars = (as_of_dt - timedelta(days=115)).isoformat()
        cutoff_fin = (as_of_dt - timedelta(days=540)).isoformat()

        bars_by_sym: dict[str, list[tuple[float, float | None, float | None]]] = {}
        if _table_exists(conn, "bars_daily_raw"):
            bcols = _table_columns(conn, "bars_daily_raw")
            pe_expr = "pe_ttm" if "pe_ttm" in bcols else "NULL"
            pb_expr = "pb_mrq" if "pb_mrq" in bcols else "NULL"
            brows = conn.execute(
                f"""
                SELECT symbol, close, {pe_expr} AS pe_ttm, {pb_expr} AS pb_mrq
                FROM bars_daily_raw
                WHERE symbol IN ({ph}) AND trade_date >= ? AND close IS NOT NULL AND close > 0
                ORDER BY symbol ASC, trade_date ASC
                """,
                [*syms, cutoff_bars],
            ).fetchall()
            for r in brows:
                bars_by_sym.setdefault(str(r["symbol"]), []).append(
                    (float(r["close"]), _f(r["pe_ttm"]), _f(r["pb_mrq"]))
                )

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
                    pr, py = fin_by_sym.get(s, (None, None))
                    fin_by_sym[s] = (
                        pr if pr is not None else _f(r["roe_avg"]),
                        py if py is not None else _f(r["yoy_ni"]),
                    )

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

        bar_valid = 0
        above20 = 0
        above60 = 0
        pe_vals: list[float] = []
        pb_vals: list[float] = []
        roe_vals: list[float] = []
        yoy_vals: list[float] = []
        sub_agg: dict[str, dict[str, Any]] = {}

        for sym, (nm, raw_sw2) in member_meta.items():
            sw2 = _clean_sw2_name(raw_sw2) or "综合细分"
            series = bars_by_sym.get(sym) or []
            ret20: float | None = None
            is_abv20 = False
            pe_v: float | None = None
            pb_v: float | None = None
            if series:
                bar_valid += 1
                closes = [pt[0] for pt in series]
                c_last = closes[-1]
                pe_v = series[-1][1]
                pb_v = series[-1][2]
                if len(closes) >= 2:
                    b20 = closes[-21] if len(closes) > 20 else closes[0]
                    if b20 > 0:
                        ret20 = (c_last / b20 - 1.0) * 100.0
                ma20_s = sum(closes[-20:]) / min(20, len(closes))
                ma60_s = sum(closes[-60:]) / min(60, len(closes))
                if c_last >= ma20_s:
                    above20 += 1
                    is_abv20 = True
                if c_last >= ma60_s:
                    above60 += 1
                if pe_v is not None and 0 < pe_v < 500:
                    pe_vals.append(pe_v)
                if pb_v is not None and 0 < pb_v < 100:
                    pb_vals.append(pb_v)

            rr_raw, yy_raw = fin_by_sym.get(sym, (None, None))
            if rr_raw is not None:
                rv = rr_raw * 100.0 if abs(rr_raw) <= 2.5 else rr_raw
                if -80.0 < rv < 150.0:
                    roe_vals.append(rv)
            if yy_raw is not None:
                yv = yy_raw * 100.0 if abs(yy_raw) <= 10.0 else yy_raw
                if -500.0 < yv < 1000.0:
                    yoy_vals.append(yv)

            sa = sub_agg.setdefault(
                sw2,
                {
                    "subsector_name": sw2,
                    "member_count": 0,
                    "valid_count": 0,
                    "above20_count": 0,
                    "ret20_vals": [],
                    "pe_vals": [],
                    "best_stock": None,
                    "best_ret20": -9999.0,
                },
            )
            sa["member_count"] += 1
            if series:
                sa["valid_count"] += 1
                if is_abv20:
                    sa["above20_count"] += 1
            if ret20 is not None:
                sa["ret20_vals"].append(ret20)
                if ret20 > sa["best_ret20"]:
                    sa["best_ret20"] = ret20
                    sa["best_stock"] = nm
            if pe_v is not None and 0 < pe_v < 500:
                sa["pe_vals"].append(pe_v)

        # Keep meaningful subsectors (>= 3 stocks when sector has >= 15 stocks, else keep all)
        min_cnt = 3 if len(member_meta) >= 15 else 1
        subsector_breakdown: list[dict[str, Any]] = []
        for sa in sorted(sub_agg.values(), key=lambda x: x["member_count"], reverse=True):
            if sa["member_count"] < min_cnt:
                continue
            r20_med = round(statistics.median(sa["ret20_vals"]), 1) if sa["ret20_vals"] else None
            pe_med = round(statistics.median(sa["pe_vals"]), 1) if sa["pe_vals"] else None
            abv_pct = (
                round(sa["above20_count"] * 100.0 / sa["valid_count"], 1)
                if sa["valid_count"] > 0
                else None
            )
            subsector_breakdown.append(
                {
                    "subsector_name": sa["subsector_name"],
                    "member_count": sa["member_count"],
                    "ret_20d_pct": r20_med,
                    "pct_above_ma20": abv_pct,
                    "median_pe_ttm": pe_med,
                    "lead_stock": sa["best_stock"],
                }
            )

        # Concise 1-line subsector takeaway
        valid_subs = [s for s in subsector_breakdown if s.get("ret_20d_pct") is not None]
        sub_summary = ""
        if len(valid_subs) >= 2:
            by_r = sorted(valid_subs, key=lambda x: float(x["ret_20d_pct"]), reverse=True)
            best = by_r[0]
            worst = by_r[-1]
            sub_summary = (
                f"细分强弱：{best['subsector_name']}({best['ret_20d_pct']:+.1f}%，{best['member_count']}只)领涨；"
                f"{worst['subsector_name']}({worst['ret_20d_pct']:+.1f}%)相对偏弱"
            )
        elif len(valid_subs) == 1:
            only = valid_subs[0]
            sub_summary = f"细分集中于 {only['subsector_name']}（{only['member_count']}只，中位20日 {only['ret_20d_pct']:+.1f}%）"

        sector_health = {
            "total_count": len(member_meta),
            "bar_valid_count": bar_valid,
            "pct_above_ma20": round(above20 * 100.0 / bar_valid, 1) if bar_valid > 0 else None,
            "pct_above_ma60": round(above60 * 100.0 / bar_valid, 1) if bar_valid > 0 else None,
            "median_pe_ttm": round(statistics.median(pe_vals), 1) if pe_vals else None,
            "median_pb_mrq": round(statistics.median(pb_vals), 2) if pb_vals else None,
            "median_roe_pct": round(statistics.median(roe_vals), 1) if roe_vals else None,
            "median_yoy_ni_pct": round(statistics.median(yoy_vals), 1) if yoy_vals else None,
            "vetoed_count": len(vetoed_syms),
        }
        return {
            "sector_health": sector_health,
            "subsector_breakdown": subsector_breakdown,
            "subsector_summary": sub_summary,
        }
    except sqlite3.Error as exc:
        log.warning("sw1_lookthrough_failed err=%s", exc)
        return {}


def diagnose_sw1_sector(
    sector_name: str,
    *,
    db_path: Path = DB_PATH,
    live_quote: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Produce structured payload for the SW1 Sector Deep Diagnosis Card."""
    spec = _resolve_sw1_spec(sector_name)
    if spec is None:
        return {
            "available": False,
            "sector_name": str(sector_name or ""),
            "reason": f"unknown_sw1_sector:{sector_name!r}",
        }

    if not db_path or not Path(db_path).is_file():
        return {
            "available": False,
            "index_code": spec.index_code,
            "sector_name": spec.name,
            "reason": f"lake_db_not_found:{db_path}",
        }

    with connect_research(db_path=Path(db_path), readonly=True) as conn:
        if not _table_exists(conn, "bars_daily_raw"):
            return {
                "available": False,
                "index_code": spec.index_code,
                "sector_name": spec.name,
                "reason": "bars_daily_raw_missing",
            }

        rows = conn.execute(
            """
            SELECT trade_date, close, high, low, volume, amount
            FROM bars_daily_raw
            WHERE symbol = ? AND close IS NOT NULL
            ORDER BY trade_date DESC LIMIT 90
            """,
            (spec.index_code,),
        ).fetchall()
        if not rows:
            return {
                "available": False,
                "index_code": spec.index_code,
                "sector_name": spec.name,
                "reason": f"sw1_bars_missing:{spec.index_code}",
            }

        asc = list(reversed(rows))
        closes = [
            float(r["close"]) for r in asc if _f(r["close"]) is not None and float(r["close"]) > 0
        ]
        amts = [_f(r["amount"]) or 0.0 for r in asc]
        dates = [str(r["trade_date"])[:10] for r in asc]

        lq = live_quote if isinstance(live_quote, dict) else {}
        live_px = _f(lq.get("price") if lq.get("price") is not None else lq.get("close"))
        live_pct = _f(
            lq.get("change_pct") if lq.get("change_pct") is not None else lq.get("pct_chg")
        )
        if live_px is not None and live_px > 0:
            closes.append(live_px)
            dates.append(str(lq.get("as_of") or dates[-1])[:10])

        c0 = closes[-1]
        as_of = dates[-1]
        pct_1d = (
            round(live_pct, 2)
            if live_pct is not None
            else (round((c0 / closes[-2] - 1.0) * 100.0, 2) if len(closes) >= 2 else 0.0)
        )
        ret_5d = (
            round((c0 / closes[-6] - 1.0) * 100.0, 2)
            if len(closes) >= 6
            else round((c0 / closes[0] - 1.0) * 100.0, 2)
        )
        ret_20d = (
            round((c0 / closes[-21] - 1.0) * 100.0, 2)
            if len(closes) >= 21
            else round((c0 / closes[0] - 1.0) * 100.0, 2)
        )
        ret_60d = (
            round((c0 / closes[-61] - 1.0) * 100.0, 2)
            if len(closes) >= 61
            else round((c0 / closes[0] - 1.0) * 100.0, 2)
        )

        ladder, rr = _compute_price_ladder_and_rr(closes, is_yield=False)
        ma20 = float(ladder["ma20"])
        ma60 = float(ladder["ma60"])

        # Cross-sectional rank across all SW1 industries in SQLite
        all_sw_rows = conn.execute("""
            SELECT symbol, close FROM bars_daily_raw
            WHERE asset_type = 'sw1' AND close IS NOT NULL
            ORDER BY symbol, trade_date DESC
            """).fetchall()
        sw_by_s: dict[str, list[float]] = {}
        for r in all_sw_rows:
            s = str(r[0])
            lst = sw_by_s.setdefault(s, [])
            if len(lst) < 62 and _f(r[1]) is not None and float(r[1]) > 0:
                lst.append(float(r[1]))
        sw_ret20: list[tuple[str, float]] = []
        sw_ret60: list[tuple[str, float]] = []
        for s, desc_c in sw_by_s.items():
            if len(desc_c) >= 2:
                r20 = (desc_c[0] / desc_c[min(20, len(desc_c) - 1)] - 1.0) * 100.0
                r60 = (desc_c[0] / desc_c[min(60, len(desc_c) - 1)] - 1.0) * 100.0
                sw_ret20.append((s, r20))
                sw_ret60.append((s, r60))
        sw_ret20.sort(key=lambda x: -x[1])
        sw_ret60.sort(key=lambda x: -x[1])
        rank_20d = next((i + 1 for i, (s, _) in enumerate(sw_ret20) if s == spec.index_code), 1)
        rank_60d = next((i + 1 for i, (s, _) in enumerate(sw_ret60) if s == spec.index_code), 1)
        total_sectors = max(len(sw_ret20), 1)

        # Crowding & prosperity from rotation_signals_daily or deterministic turnover fallback
        crowding_score: float | None = None
        prosperity_score: float | None = None
        sector_pe: float | None = None
        if _table_exists(conn, "rotation_signals_daily"):
            rrows = conn.execute("""
                SELECT crowding_score, composite_score, extra_json
                FROM rotation_signals_daily
                WHERE target_type IN ('sw1', 'citic_industry')
                ORDER BY trade_date DESC LIMIT 120
                """).fetchall()
            for r in rrows:
                ex = {}
                if r["extra_json"]:
                    try:
                        ex = json.loads(str(r["extra_json"]))
                    except (TypeError, ValueError):
                        ex = {}
                if str(ex.get("display_name") or "").strip() == spec.name:
                    crowding_score = _f(r["crowding_score"])
                    prosperity_score = _f(ex.get("prosperity_score")) or _f(r["composite_score"])
                    sector_pe = _f(ex.get("pe"))
                    break

        if crowding_score is None:
            avg5 = sum(amts[-5:]) / max(1, len(amts[-5:]))
            avg60 = sum(amts[-60:]) / max(1, len(amts[-60:]))
            amt_ratio = (avg5 / avg60) if avg60 > 0 else 1.0
            crowding_score = round(_clamp((amt_ratio - 1.0) * 1.6 + ret_20d * 0.03, -2.5, 2.5), 2)
        else:
            crowding_score = round(crowding_score, 2)

        crowding_label = _crowding_zh_label(crowding_score)
        cycle_stage, cycle_reason, theme = _classify_sw1_cycle_stage(
            ret_20d=ret_20d,
            ret_60d=ret_60d,
            crowding=crowding_score,
            above_ma20=c0 >= ma20,
            above_ma60=c0 >= ma60,
        )

        # Find non-ST constituent stocks (with SW2 subsector) and score Top-10 7-dim resonance leaders
        member_syms: dict[str, str] = {}
        member_meta: dict[str, tuple[str, str]] = {}
        if _table_exists(conn, "dim_assets"):
            dcols = _table_columns(conn, "dim_assets")
            st_where = "AND COALESCE(is_st, 0) = 0" if "is_st" in dcols else ""
            sw2_expr = "sector_sw2" if "sector_sw2" in dcols else "''"
            if "sector_sw1" in dcols:
                for r in conn.execute(
                    f"SELECT symbol, name, {sw2_expr} FROM dim_assets WHERE asset_type = 'stock' AND sector_sw1 = ? {st_where}",
                    (spec.name,),
                ).fetchall():
                    nm = str(r[1] or r[0])
                    if "ST" not in nm.upper() and "退" not in nm:
                        sym_k = str(r[0])
                        member_syms[sym_k] = nm
                        member_meta[sym_k] = (nm, str(r[2] or ""))
        if not member_syms and _table_exists(conn, "industry_membership_pit"):
            has_dim_sw2 = _table_exists(conn, "dim_assets") and "sector_sw2" in _table_columns(
                conn, "dim_assets"
            )
            sw2_sel = "COALESCE(d.sector_sw2, '')" if has_dim_sw2 else "''"
            for r in conn.execute(
                f"""
                SELECT m.symbol, COALESCE(d.name, m.symbol) AS name, {sw2_sel} AS sector_sw2
                FROM industry_membership_pit m
                LEFT JOIN dim_assets d ON d.symbol = m.symbol
                WHERE m.index_code = ? OR m.industry_name = ?
                """,
                (spec.index_code, spec.name),
            ).fetchall():
                nm = str(r[1] or r[0])
                if "ST" not in nm.upper() and "退" not in nm:
                    sym_k = str(r[0])
                    member_syms[sym_k] = nm
                    member_meta[sym_k] = (nm, str(r[2] or ""))

        sw_lookthrough = _compute_sw1_lookthrough(conn, member_meta, as_of_date=as_of)
        sec_health = sw_lookthrough.get("sector_health") or {}
        if sector_pe is None and sec_health.get("median_pe_ttm") is not None:
            sector_pe = _f(sec_health.get("median_pe_ttm"))

        # Pre-filter to top 80 most liquid symbols in sector for fast deterministic scoring
        scored_leaders: list[dict[str, Any]] = []
        if member_syms:
            cand_syms = list(member_syms.keys())
            if len(cand_syms) > 80:
                ph = ",".join("?" for _ in cand_syms)
                liq_rows = conn.execute(
                    f"""
                    SELECT symbol, AVG(COALESCE(amount, 0)) AS avg_amt
                    FROM bars_daily_raw
                    WHERE symbol IN ({ph})
                      AND trade_date >= (
                          SELECT MIN(trade_date) FROM (
                              SELECT DISTINCT trade_date FROM bars_daily_raw
                              WHERE asset_type = 'stock' ORDER BY trade_date DESC LIMIT 10
                          )
                      )
                    GROUP BY symbol
                    ORDER BY avg_amt DESC
                    LIMIT 80
                    """,
                    tuple(cand_syms),
                ).fetchall()
                if liq_rows:
                    cand_syms = [str(r[0]) for r in liq_rows]

            quick = _compute_stock_7dim_quick(conn, cand_syms)
            for sym, st in quick.items():
                if st["is_vetoed"]:
                    continue
                sw2_lbl = _clean_sw2_name((member_meta.get(sym) or ("", ""))[1])
                scored_leaders.append(
                    {
                        "symbol": sym,
                        "name": member_syms.get(sym, sym),
                        "sector_sw2": sw2_lbl,
                        "close": st["close"],
                        "pct_chg_1d": st["pct_chg_1d"],
                        "ret_20d_pct": st["ret_20d_pct"],
                        "resonance_score": st["resonance_score"],
                        "rr_ratio": st["rr_ratio"],
                        "ref_stop_loss": st["ref_stop_loss"],
                        "pe_ttm": st["pe_ttm"],
                        "roe_pct": st["roe_pct"],
                        "rating_tag": st["short_tag"],
                    }
                )
            scored_leaders.sort(
                key=lambda x: (
                    float(x["resonance_score"]),
                    float(x["ret_20d_pct"]),
                    -float(x["pe_ttm"] or 999.0),
                ),
                reverse=True,
            )

        top_leaders = scored_leaders[:10]

        # 60D smooth area chart series
        series_60d: list[dict[str, Any]] = []
        start_idx = max(0, len(closes) - 60)
        for idx in range(start_idx, len(closes)):
            win = closes[max(0, idx - 19) : idx + 1]
            series_60d.append(
                {
                    "date": dates[idx],
                    "close": round(closes[idx], 2),
                    "ma20": round(sum(win) / len(win), 2),
                }
            )

        rel_ma20 = ((c0 / ma20) - 1.0) * 100.0 if ma20 > 0 else 0.0
        ma20_pos_str = (
            f"高于20日线 {abs(rel_ma20):.1f}%"
            if rel_ma20 >= 0
            else f"低于20日线 {abs(rel_ma20):.1f}%"
        )
        kpis = [
            {
                "label": "20日涨跌与排名",
                "value": f"{ret_20d:+.1f}%",
                "sub": f"全行业第 {rank_20d}/{total_sectors} · 今日 {pct_1d:+.2f}%",
                "color": "red" if ret_20d > 0 else ("green" if ret_20d < 0 else "grey"),
            },
            {
                "label": "60日中期趋势",
                "value": f"{ret_60d:+.1f}%",
                "sub": f"60日第 {rank_60d}/{total_sectors} · 5日 {ret_5d:+.1f}%",
                "color": "red" if ret_60d > 0 else ("green" if ret_60d < 0 else "grey"),
            },
            {
                "label": "交易拥挤度",
                "value": crowding_label,
                "sub": f"拥挤分 {crowding_score:+.2f}"
                + (f" · PE {sector_pe:.1f}x" if sector_pe is not None else ""),
                "color": "orange" if crowding_score >= 0.8 else "blue",
            },
            {
                "label": "行业周期阶段",
                "value": cycle_stage,
                "sub": f"{ma20_pos_str} · 龙头 {len(top_leaders)} 只",
                "color": theme["text_color"],
            },
        ]

        return {
            "available": True,
            "index_code": spec.index_code,
            "sector_name": spec.name,
            "institute_group": spec.institute_group,
            "as_of_date": as_of,
            "close": round(c0, 2),
            "pct_chg_1d": pct_1d,
            "ret_5d_pct": ret_5d,
            "ret_20d_pct": ret_20d,
            "ret_60d_pct": ret_60d,
            "rank_20d": rank_20d,
            "rank_60d": rank_60d,
            "total_sectors": total_sectors,
            "crowding_score": crowding_score,
            "crowding_label": crowding_label,
            "prosperity_score": (
                round(prosperity_score, 2) if prosperity_score is not None else None
            ),
            "pe_ttm": round(sector_pe, 1) if sector_pe is not None else None,
            "cycle_stage": cycle_stage,
            "cycle_stage_reason": cycle_reason,
            "theme": theme,
            "kpis": kpis,
            "price_ladder": ladder,
            "risk_reward": rr,
            "series_60d": series_60d,
            "top_leaders": top_leaders,
            "sector_health": sec_health,
            "subsector_breakdown": sw_lookthrough.get("subsector_breakdown") or [],
            "subsector_summary": sw_lookthrough.get("subsector_summary") or "",
            "cycle_playbook": {
                "core_drivers": spec.core_drivers,
                "big_cycle": spec.big_cycle,
                "small_cycle": spec.small_cycle,
                "lead_lag_months": spec.lead_lag_months,
                "stage_stock_selection": spec.stage_stock_selection,
                "falsification_checklist": list(spec.falsification_checklist),
            },
        }
