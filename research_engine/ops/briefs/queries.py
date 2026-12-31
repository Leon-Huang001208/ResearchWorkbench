"""Local PIT lake SQLite/DuckDB query routines for multi-frequency market briefs."""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from research_engine.ingest.lake_store import connect_research
from research_engine.ops.briefs.common import (
    CROSS_ASSET_SPECS,
    _beijing_now,
    _clean_theme_name,
    _f,
    _short_lhb_tag,
    _table_columns,
    _table_exists,
)
from research_engine.ops.briefs.duckdb_accel import compute_bars_cross_section
from research_engine.ops.feishu_cards import regime_zh

log = logging.getLogger("research_engine.ops.market_briefs")


def _query_regime_and_deltas(
    conn: sqlite3.Connection,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    if not _table_exists(conn, "market_regime_daily"):
        return {}, {}, {}
    rows = conn.execute(
        "SELECT * FROM market_regime_daily ORDER BY trade_date DESC LIMIT 30"
    ).fetchall()
    if not rows:
        return {}, {}, {}
    cur = dict(rows[0])
    raw_details = cur.get("details_json")
    details: dict[str, Any] = {}
    if isinstance(raw_details, str) and raw_details.strip():
        try:
            loaded = json.loads(raw_details)
            if isinstance(loaded, dict):
                details = loaded
        except ValueError:
            details = {}
    ms = {
        "as_of_date": str(cur["trade_date"]),
        "regime": str(cur["regime_label"]),
        "trend_score": _f(cur.get("trend_score")),
        "breadth_up_ratio": _f(cur.get("breadth_up_ratio")),
        "pct_above_ma20": _f(cur.get("pct_above_ma20")),
        "pct_above_ma60": _f(cur.get("pct_above_ma60")),
        "limit_up_count": cur.get("limit_up_count"),
        "limit_down_count": cur.get("limit_down_count"),
        "sentiment_phase": str(cur.get("sentiment_phase") or "unknown"),
        "fan_rotation_speed": _f(cur.get("fan_rotation_speed")),
        "bubble_temp_score": _f(cur.get("bubble_temp_score")),
        "erp_spread": _f(cur.get("erp_spread")),
        "growth_vs_value_20d": _f(cur.get("growth_vs_value_20d")),
        "large_vs_small_20d": _f(cur.get("large_vs_small_20d")),
        "volume_expansion_ratio": _f(details.get("volume_expansion_ratio")),
        "consec_limit_up_count": (
            int(details["consec_limit_up_count"])
            if details.get("consec_limit_up_count") is not None
            else None
        ),
        "broken_limit_up_count": (
            int(details["broken_limit_up_count"])
            if details.get("broken_limit_up_count") is not None
            else None
        ),
        "broken_board_rate": _f(details.get("broken_board_rate")),
        "median_pe": _f(details.get("median_pe")),
    }

    # Backfill live breadth / limit-up-down / MA20-MA60 / ERP / Dividend-vs-Micro from local bars
    as_of_dt = ms["as_of_date"]
    need_breadth = ms["breadth_up_ratio"] is None or (
        (ms.get("limit_up_count") or 0) == 0 and (ms.get("limit_down_count") or 0) == 0
    )
    need_ma = ms["pct_above_ma20"] is None or ms["pct_above_ma60"] is None
    need_erp = ms["erp_spread"] is None
    if _table_exists(conn, "bars_daily_raw"):
        bar_cols = _table_columns(conn, "bars_daily_raw")
        if need_breadth and "pct_chg" in bar_cols:
            has_hi_close = "high" in bar_cols and "close" in bar_cols
            broken_expr = (
                "SUM(CASE WHEN pct_chg < 9.5 AND close > 0 AND high > 0 "
                "AND (1.0 + pct_chg / 100.0) > 0 "
                "AND high >= (close / (1.0 + pct_chg / 100.0)) * 1.095 "
                "THEN 1 ELSE 0 END) AS broken_c"
                if has_hi_close
                else "0 AS broken_c"
            )
            brow = conn.execute(
                f"""
                SELECT
                    COUNT(*) AS tot,
                    SUM(CASE WHEN pct_chg > 0 THEN 1 ELSE 0 END) AS up_c,
                    SUM(CASE WHEN pct_chg >= 9.5 THEN 1 ELSE 0 END) AS lu_c,
                    SUM(CASE WHEN pct_chg <= -9.5 THEN 1 ELSE 0 END) AS ld_c,
                    {broken_expr}
                FROM bars_daily_raw
                WHERE asset_type = 'stock' AND trade_date = ? AND pct_chg IS NOT NULL
                """,
                (as_of_dt,),
            ).fetchone()
            if brow and (brow["tot"] or 0) > 0:
                if ms["breadth_up_ratio"] is None:
                    ms["breadth_up_ratio"] = round(float(brow["up_c"] or 0) / float(brow["tot"]), 4)
                if (ms.get("limit_up_count") or 0) == 0 and (ms.get("limit_down_count") or 0) == 0:
                    lu_val = int(brow["lu_c"] or 0)
                    ld_val = int(brow["ld_c"] or 0)
                    ms["limit_up_count"] = lu_val
                    ms["limit_down_count"] = ld_val
                    if has_hi_close and (ms.get("broken_limit_up_count") or 0) == 0:
                        brk_val = int(brow["broken_c"] or 0)
                        ms["broken_limit_up_count"] = brk_val
                        denom = lu_val + brk_val
                        if denom > 0:
                            ms["broken_board_rate"] = round(brk_val / denom, 4)
        if need_ma:
            td_rows = conn.execute(
                """
                SELECT DISTINCT trade_date FROM bars_daily_raw
                WHERE asset_type = 'stock' AND trade_date <= ?
                ORDER BY trade_date DESC LIMIT 60
                """,
                (as_of_dt,),
            ).fetchall()
            if len(td_rows) >= 20:
                d20 = str(td_rows[19][0])
                d60 = str(td_rows[-1][0])
                ma_row = conn.execute(
                    """
                    WITH cur_px AS (
                        SELECT symbol, close FROM bars_daily_raw
                        WHERE asset_type = 'stock' AND trade_date = ? AND close > 0
                    ),
                    ma_agg AS (
                        SELECT
                            symbol,
                            AVG(CASE WHEN trade_date >= ? THEN close END) AS ma20,
                            COUNT(CASE WHEN trade_date >= ? THEN 1 END) AS c20,
                            AVG(close) AS ma60,
                            COUNT(*) AS c60
                        FROM bars_daily_raw
                        WHERE asset_type = 'stock' AND trade_date >= ? AND trade_date <= ? AND close > 0
                        GROUP BY symbol
                    )
                    SELECT
                        SUM(CASE WHEN m.c20 >= 15 THEN 1 ELSE 0 END) AS n20,
                        SUM(CASE WHEN m.c20 >= 15 AND c.close > m.ma20 THEN 1 ELSE 0 END) AS a20,
                        SUM(CASE WHEN m.c60 >= 45 THEN 1 ELSE 0 END) AS n60,
                        SUM(CASE WHEN m.c60 >= 45 AND c.close > m.ma60 THEN 1 ELSE 0 END) AS a60
                    FROM cur_px c JOIN ma_agg m ON m.symbol = c.symbol
                    """,
                    (as_of_dt, d20, d20, d60, as_of_dt),
                ).fetchone()
                if ma_row:
                    if ms["pct_above_ma20"] is None and (ma_row["n20"] or 0) > 0:
                        ms["pct_above_ma20"] = round(
                            float(ma_row["a20"] or 0) / float(ma_row["n20"]), 4
                        )
                    if ms["pct_above_ma60"] is None and (ma_row["n60"] or 0) > 0:
                        ms["pct_above_ma60"] = round(
                            float(ma_row["a60"] or 0) / float(ma_row["n60"]), 4
                        )

        # Backfill median_pe & ERP = (100 / median_pe) - CN_BOND_10Y (matches market_regime_and_fan.py)
        if (need_erp or ms["median_pe"] is None) and "pe_ttm" in bar_cols:
            pe_row = conn.execute(
                """
                WITH vals AS (
                    SELECT pe_ttm FROM bars_daily_raw
                    WHERE asset_type = 'stock' AND trade_date = ? AND pe_ttm > 0 AND pe_ttm < 200
                    ORDER BY pe_ttm
                )
                SELECT (SELECT pe_ttm FROM vals LIMIT 1 OFFSET (SELECT COUNT(*) / 2 FROM vals)) AS med_pe
                """,
                (as_of_dt,),
            ).fetchone()
            med_pe = _f(pe_row["med_pe"]) if pe_row else None
            if med_pe and med_pe > 0 and ms["median_pe"] is None:
                ms["median_pe"] = round(med_pe, 2)
            if need_erp and med_pe and med_pe > 0:
                bond10 = None
                if _table_exists(conn, "macro_series_pit"):
                    br = conn.execute(
                        """
                        SELECT value FROM macro_series_pit
                        WHERE series_id = 'CN_BOND_10Y' AND business_date <= ? AND value IS NOT NULL
                        ORDER BY business_date DESC LIMIT 1
                        """,
                        (as_of_dt,),
                    ).fetchone()
                    bond10 = _f(br["value"]) if br else None
                if bond10 is not None:
                    ms["erp_spread"] = round((100.0 / med_pe) - bond10, 2)

        # Always compute local free daily 20D Dividend vs Micro-Cap style seesaw
        div_rows = conn.execute(
            """
            SELECT trade_date, close FROM bars_daily_raw
            WHERE symbol = '510880.SH' AND trade_date <= ? AND close > 0
            ORDER BY trade_date DESC LIMIT 21
            """,
            (as_of_dt,),
        ).fetchall()
        if len(div_rows) >= 21:
            div_ret20 = (float(div_rows[0]["close"]) / float(div_rows[20]["close"]) - 1.0) * 100.0
            d20_start = str(div_rows[20]["trade_date"])
            micro_ret20: float | None = None
            if "amount" in bar_cols and "turnover_rate_pct" in bar_cols:
                st_cond = "AND COALESCE(is_st, 0) = 0" if "is_st" in bar_cols else ""
                m_rows = conn.execute(
                    f"""
                    WITH small400 AS (
                        SELECT symbol, close AS c_now
                        FROM bars_daily_raw
                        WHERE asset_type = 'stock' AND trade_date = ?
                          AND close > 0 AND amount > 0 AND turnover_rate_pct > 0.05
                          {st_cond}
                        ORDER BY (amount / turnover_rate_pct) ASC
                        LIMIT 400
                    ),
                    prev_px AS (
                        SELECT symbol, close AS c_prev
                        FROM bars_daily_raw
                        WHERE asset_type = 'stock' AND trade_date = ? AND close > 0
                    )
                    SELECT AVG((s.c_now / p.c_prev - 1.0) * 100.0) AS avg_ret, COUNT(*) AS cnt
                    FROM small400 s JOIN prev_px p ON p.symbol = s.symbol
                    WHERE (s.c_now / p.c_prev - 1.0) BETWEEN -0.6 AND 2.0
                    """,
                    (as_of_dt, d20_start),
                ).fetchone()
                if m_rows and (m_rows["cnt"] or 0) >= 30 and _f(m_rows["avg_ret"]) is not None:
                    micro_ret20 = float(m_rows["avg_ret"])
            if micro_ret20 is None:
                z_rows = conn.execute(
                    """
                    SELECT close FROM bars_daily_raw
                    WHERE symbol = '000852.SH' AND trade_date <= ? AND close > 0
                    ORDER BY trade_date DESC LIMIT 21
                    """,
                    (as_of_dt,),
                ).fetchall()
                if len(z_rows) >= 21:
                    micro_ret20 = (
                        float(z_rows[0]["close"]) / float(z_rows[20]["close"]) - 1.0
                    ) * 100.0
            if micro_ret20 is not None:
                ms["dividend_vs_micro_20d"] = round(div_ret20 - micro_ret20, 2)

    streak = 1
    for r in rows[1:]:
        if str(r["regime_label"]) == ms["regime"]:
            streak += 1
        else:
            break

    def _diff(prev_row: dict[str, Any] | None) -> dict[str, Any]:
        if not prev_row:
            return {"regime_streak_days": streak}
        out: dict[str, Any] = {
            "prev_date": str(prev_row["trade_date"]),
            "prev_regime": str(prev_row["regime_label"]),
            "regime_streak_days": streak,
        }
        for key in (
            "trend_score",
            "fan_rotation_speed",
            "bubble_temp_score",
            "erp_spread",
            "pct_above_ma20",
        ):
            a = _f(cur.get(key))
            b = _f(prev_row.get(key))
            if a is not None and b is not None:
                out[key] = round(a - b, 4)
        return out

    prev_1d = dict(rows[1]) if len(rows) > 1 else None
    prev_5d = dict(rows[min(5, len(rows) - 1)]) if len(rows) > 1 else None
    return ms, _diff(prev_1d), _diff(prev_5d)


def _query_dual_profiles_with_delta(
    conn: sqlite3.Connection,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return (latest_meta_schedule, dual_profiles_with_delta)."""
    if not _table_exists(conn, "macro_allocation_signals"):
        return {}, {}
    rows = conn.execute(
        "SELECT trade_date, signals_json FROM macro_allocation_signals ORDER BY trade_date DESC LIMIT 2"
    ).fetchall()
    if not rows or not rows[0]["signals_json"]:
        return {}, {}
    try:
        latest = json.loads(rows[0]["signals_json"])
    except (json.JSONDecodeError, TypeError, ValueError):
        return {}, {}
    prev: dict[str, Any] = {}
    if len(rows) > 1 and rows[1]["signals_json"]:
        try:
            prev = json.loads(rows[1]["signals_json"])
        except (json.JSONDecodeError, TypeError, ValueError):
            prev = {}

    profs = latest.get("profiles") or {}
    prev_profs = prev.get("profiles") or {}

    def _extract_profile(key: str, fallback_key: str) -> dict[str, Any]:
        p = profs.get(key) or profs.get(fallback_key) or {}
        if not p and key == "aggressive":
            p = {
                "equity_pct": round(
                    (1.0 - float(latest.get("cash_and_shield_weight", 1.0))) * 100.0, 1
                ),
                "bond_pct": 0.0,
                "gold_pct": 0.0,
                "cash_pct": round(float(latest.get("cash_and_shield_weight", 1.0)) * 100.0, 1),
                "risk_multiplier": 1.0,
                "cash_and_shield_weight": float(latest.get("cash_and_shield_weight", 1.0)),
                "active_frameworks": latest.get("active_frameworks") or [],
                "dormant_frameworks": latest.get("dormant_frameworks") or [],
            }
        pp = prev_profs.get(key) or prev_profs.get(fallback_key) or {}
        delta_map: dict[str, float] = {}
        for fld in ("equity_pct", "bond_pct", "gold_pct", "cash_pct"):
            a, b = _f(p.get(fld)), _f(pp.get(fld))
            if a is not None and b is not None:
                delta_map[fld] = round(a - b, 1)
        out = dict(p)
        out["delta"] = delta_map
        return out

    dual = {
        "aggressive": _extract_profile("aggressive", "right_side_high_beta"),
        "balanced": _extract_profile("balanced", "steady_balanced"),
    }
    return latest, dual


def _query_cross_asset_perf(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    has_bars = _table_exists(conn, "bars_daily_raw")
    has_bond = _table_exists(conn, "bond_daily_raw")
    has_macro = _table_exists(conn, "macro_series_pit")
    bar_specs_syms = [sym for sym, _, kind in CROSS_ASSET_SPECS if kind == "bars"]
    bars_xsec = (
        compute_bars_cross_section(conn, symbols=bar_specs_syms, lookback_days=25)
        if has_bars and bar_specs_syms
        else {}
    )
    out: list[dict[str, Any]] = []
    for sym, name, src_kind in CROSS_ASSET_SPECS:
        if src_kind == "yield":
            if not has_macro:
                continue
            yrows = conn.execute(
                """
                SELECT business_date, value FROM macro_series_pit
                WHERE series_id = ? AND value IS NOT NULL
                ORDER BY business_date DESC LIMIT 10
                """,
                (sym,),
            ).fetchall()
            vals = [float(r["value"]) for r in yrows if _f(r["value"]) is not None]
            if not vals:
                continue
            bp1 = round((vals[0] - vals[1]) * 100.0, 1) if len(vals) >= 2 else None
            bp5 = round((vals[0] - vals[5]) * 100.0, 1) if len(vals) >= 6 else None
            out.append(
                {
                    "symbol": sym,
                    "name": name,
                    "as_of": str(yrows[0]["business_date"]),
                    "close": round(vals[0], 2),
                    "pct_chg": bp1,
                    "ret5_pct": bp5,
                    "ret20_pct": None,
                    "is_yield": True,
                }
            )
            continue

        if src_kind == "bars" and sym in bars_xsec:
            rec = bars_xsec[sym]
            c0 = _f(rec.get("close"))
            if c0 is None or c0 <= 0:
                continue
            ret1 = (
                round(float(rec["ret_1d_pct"]), 2)
                if int(rec.get("bar_count") or 0) >= 2 and rec.get("ret_1d_pct") is not None
                else None
            )
            ret5 = round(float(rec["ret_5d_pct"]), 2) if rec.get("ret_5d_pct") is not None else None
            ret20 = (
                round(float(rec["ret_20d_pct"]), 2) if rec.get("ret_20d_pct") is not None else None
            )
            out.append(
                {
                    "symbol": sym,
                    "name": name,
                    "as_of": str(rec.get("latest_date") or ""),
                    "close": round(c0, 3 if c0 < 20 else 2),
                    "pct_chg": ret1,
                    "ret5_pct": ret5,
                    "ret20_pct": ret20,
                    "is_yield": False,
                }
            )
            continue

        rows: list[Any] = []
        if src_kind == "bond" and has_bond:
            rows = conn.execute(
                "SELECT trade_date, close FROM bond_daily_raw WHERE symbol = ? AND close IS NOT NULL ORDER BY trade_date DESC LIMIT 25",
                (sym,),
            ).fetchall()
        elif has_bars:
            rows = conn.execute(
                "SELECT trade_date, close FROM bars_daily_raw WHERE symbol = ? AND close IS NOT NULL ORDER BY trade_date DESC LIMIT 25",
                (sym,),
            ).fetchall()
        if not rows:
            continue
        closes = [
            float(r["close"]) for r in rows if _f(r["close"]) is not None and float(r["close"]) > 0
        ]
        if not closes:
            continue
        c0 = closes[0]
        ret1 = None
        if len(closes) >= 2 and closes[1] > 0:
            ret1 = round((c0 / closes[1] - 1.0) * 100.0, 2)
        ret5 = (
            round((c0 / closes[5] - 1.0) * 100.0, 2) if len(closes) >= 6 and closes[5] > 0 else None
        )
        ret20 = (
            round((c0 / closes[20] - 1.0) * 100.0, 2)
            if len(closes) >= 21 and closes[20] > 0
            else None
        )
        out.append(
            {
                "symbol": sym,
                "name": name,
                "as_of": str(rows[0]["trade_date"]),
                "close": round(c0, 3 if c0 < 20 else 2),
                "pct_chg": ret1,
                "ret5_pct": ret5,
                "ret20_pct": ret20,
                "is_yield": False,
            }
        )
    return out


def _query_sector_and_etf_momentum(conn: sqlite3.Connection) -> dict[str, list[dict[str, Any]]]:
    """Compute 1D / 5D / 20D momentum for SW1 31 industries and 20 core ETFs."""
    res: dict[str, list[dict[str, Any]]] = {
        "sw1_top5_20d": [],
        "sw1_bottom5_20d": [],
        "sw1_top5_1d": [],
        "sw1_bottom5_1d": [],
        "etf_top3_1d": [],
        "etf_bottom3_1d": [],
    }
    name_map: dict[str, str] = {}
    if _table_exists(conn, "dim_assets"):
        for r in conn.execute(
            "SELECT symbol, name FROM dim_assets WHERE asset_type IN ('sw1', 'etf')"
        ).fetchall():
            name_map[str(r["symbol"])] = str(r["name"])

    def _rank_group(asset_type: str) -> list[dict[str, Any]]:
        if _table_exists(conn, "bars_daily_raw"):
            xsec = compute_bars_cross_section(
                conn,
                asset_types=(asset_type,),
                lookback_days=25,
            )
            items: list[dict[str, Any]] = []
            for sym, rec in xsec.items():
                if int(rec.get("bar_count") or 0) < 2 or rec.get("ret_1d_pct") is None:
                    continue
                r1 = round(float(rec["ret_1d_pct"]), 2)
                r5 = (
                    round(float(rec["ret_5d_pct"]), 2)
                    if rec.get("ret_5d_pct") is not None
                    else None
                )
                r20 = (
                    round(float(rec["ret_20d_pct"]), 2)
                    if rec.get("ret_20d_pct") is not None
                    else None
                )
                items.append(
                    {
                        "symbol": sym,
                        "name": name_map.get(sym) or sym,
                        "as_of": str(rec.get("latest_date") or ""),
                        "ret1_pct": r1,
                        "ret5_pct": r5,
                        "ret20_pct": r20,
                    }
                )
            return items
        if _table_exists(conn, "index_daily_bars"):
            rows = conn.execute(
                """
                SELECT symbol, name, trade_date, close FROM index_daily_bars
                WHERE kind = ? AND close IS NOT NULL
                ORDER BY symbol, trade_date DESC
                """,
                (asset_type,),
            ).fetchall()
        else:
            return []

        by_s: dict[str, list[Any]] = {}
        for r in rows:
            sym = str(r["symbol"])
            lst = by_s.setdefault(sym, [])
            if len(lst) < 25:
                lst.append(r)
        items = []
        for sym, lst in by_s.items():
            cs = [
                float(x["close"])
                for x in lst
                if _f(x["close"]) is not None and float(x["close"]) > 0
            ]
            if len(cs) < 2:
                continue
            r1 = round((cs[0] / cs[1] - 1.0) * 100.0, 2)
            r5 = round((cs[0] / cs[5] - 1.0) * 100.0, 2) if len(cs) >= 6 else None
            r20 = round((cs[0] / cs[20] - 1.0) * 100.0, 2) if len(cs) >= 21 else None
            row0 = dict(lst[0])
            nm = name_map.get(sym) or (str(row0["name"]) if "name" in row0 else sym)
            items.append(
                {
                    "symbol": sym,
                    "name": nm,
                    "as_of": str(lst[0]["trade_date"]),
                    "ret1_pct": r1,
                    "ret5_pct": r5,
                    "ret20_pct": r20,
                }
            )
        return items

    sw_items = _rank_group("sw1")
    sw_20 = [x for x in sw_items if x["ret20_pct"] is not None]
    if sw_20:
        sw_20.sort(key=lambda x: float(x["ret20_pct"]), reverse=True)
        res["sw1_top5_20d"] = sw_20[:5]
        res["sw1_bottom5_20d"] = list(reversed(sw_20[-5:]))
    if sw_items:
        sw_1 = sorted(sw_items, key=lambda x: float(x["ret1_pct"]), reverse=True)
        res["sw1_top5_1d"] = sw_1[:5]
        res["sw1_bottom5_1d"] = list(reversed(sw_1[-5:]))

    etf_items = _rank_group("etf")
    if etf_items:
        etf_1 = sorted(etf_items, key=lambda x: float(x["ret1_pct"]), reverse=True)
        res["etf_top3_1d"] = etf_1[:3]
        res["etf_bottom3_1d"] = list(reversed(etf_1[-3:]))
    return res


def _query_style_rotation(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    if not _table_exists(conn, "rotation_signals_daily"):
        return []
    rows = conn.execute("""
        SELECT trade_date, target_code, odds_score, trend_score, crowding_score, composite_score, extra_json
        FROM rotation_signals_daily
        WHERE target_type = 'style'
          AND trade_date = (SELECT MAX(trade_date) FROM rotation_signals_daily WHERE target_type = 'style')
        ORDER BY composite_score DESC
        LIMIT 5
        """).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        extra: dict[str, Any] = {}
        if r["extra_json"]:
            try:
                extra = json.loads(r["extra_json"])
            except (json.JSONDecodeError, ValueError, TypeError):
                extra = {}
        out.append(
            {
                "trade_date": str(r["trade_date"]),
                "code": str(r["target_code"]),
                "style_name": str(extra.get("style_name") or r["target_code"]),
                "composite_score": _f(r["composite_score"]),
                "crowding_score": _f(r["crowding_score"]),
            }
        )
    return out


def _query_capital_flow(conn: sqlite3.Connection) -> dict[str, Any]:
    margin_info: dict[str, Any] = {"available": False}
    if _table_exists(conn, "macro_series_pit"):
        for sid, note in (
            ("CN_MARGIN_BALANCE_TOTAL_YI", "沪深合计"),
            ("CN_MARGIN_BALANCE_SH_YI", "上交所"),
        ):
            mrows = conn.execute(
                """
                SELECT business_date, value FROM macro_series_pit
                WHERE series_id = ? AND value IS NOT NULL
                ORDER BY business_date DESC LIMIT 12
                """,
                (sid,),
            ).fetchall()
            if mrows:
                v0 = _f(mrows[0]["value"])
                v1 = _f(mrows[1]["value"]) if len(mrows) > 1 else None
                if v0 is not None:
                    asc = list(reversed(mrows))
                    trend_10d: list[dict[str, Any]] = []
                    for idx_m in range(1, len(asc)):
                        cur_v = _f(asc[idx_m]["value"])
                        prv_v = _f(asc[idx_m - 1]["value"])
                        if cur_v is not None and prv_v is not None:
                            dt_m = str(asc[idx_m]["business_date"])
                            trend_10d.append(
                                {
                                    "date": dt_m[5:] if len(dt_m) >= 10 else dt_m,
                                    "chg": round(cur_v - prv_v, 1),
                                }
                            )
                    margin_info = {
                        "available": True,
                        "series_id": sid,
                        "as_of_date": str(mrows[0]["business_date"]),
                        "balance_bn": round(v0, 2),
                        "change_bn": round(v0 - v1, 2) if v1 is not None else None,
                        "source_note": note,
                        "trend_10d": trend_10d[-10:],
                    }
                    break

    lhb_info: dict[str, Any] = {"available": False}
    if _table_exists(conn, "flow_margin_pit"):
        latest_dt_row = conn.execute(
            "SELECT MAX(business_date) FROM flow_margin_pit WHERE record_type = 'lhb'"
        ).fetchone()
        latest_dt = str(latest_dt_row[0]) if latest_dt_row and latest_dt_row[0] else None
        if latest_dt:
            fm_cols = _table_columns(conn, "flow_margin_pit")
            pct_sel = "pct_chg" if "pct_chg" in fm_cols else "NULL AS pct_chg"
            rsn_sel = "reason" if "reason" in fm_cols else "'' AS reason"
            int_sel = "interpretation" if "interpretation" in fm_cols else "'' AS interpretation"
            lrows = conn.execute(
                f"""
                SELECT symbol, name, {pct_sel}, net_buy, {rsn_sel}, {int_sel}
                FROM flow_margin_pit
                WHERE record_type = 'lhb' AND business_date = ?
                """,
                (latest_dt,),
            ).fetchall()
            if lrows:
                by_sym: dict[str, dict[str, Any]] = {}
                total_net = 0.0
                for r in lrows:
                    nb = _f(r["net_buy"]) or 0.0
                    total_net += nb
                    sym = str(r["symbol"])
                    pct = _f(r["pct_chg"])
                    interp = str(r["interpretation"] or "").strip()
                    reason = str(r["reason"] or "").strip()
                    tag = _short_lhb_tag(interp, reason)
                    ent = by_sym.setdefault(
                        sym,
                        {
                            "symbol": sym,
                            "name": str(r["name"] or sym),
                            "pct_chg": pct,
                            "net_buy": 0.0,
                            "tag": tag,
                        },
                    )
                    ent["net_buy"] += nb
                    if tag and (not ent["tag"] or "机构" in tag):
                        ent["tag"] = tag
                ranked = sorted(by_sym.values(), key=lambda x: x["net_buy"], reverse=True)
                sells = sorted(
                    [x for x in by_sym.values() if x["net_buy"] < 0],
                    key=lambda x: x["net_buy"],
                )
                lhb_info = {
                    "available": True,
                    "as_of_date": latest_dt,
                    "row_count": len(lrows),
                    "stock_count": len(by_sym),
                    "net_buy_total_mn": round(total_net / 1e4, 1),
                    "top_net_buy": [
                        {
                            "symbol": x["symbol"],
                            "name": x["name"],
                            "pct_chg": x["pct_chg"],
                            "net_buy_mn": round(x["net_buy"] / 1e4, 1),
                            "tag": x["tag"] or "资金博弈",
                        }
                        for x in ranked[:5]
                    ],
                    "top_net_sell": [
                        {
                            "symbol": x["symbol"],
                            "name": x["name"],
                            "pct_chg": x["pct_chg"],
                            "net_buy_mn": round(x["net_buy"] / 1e4, 1),
                            "tag": x["tag"] or "资金兑现",
                        }
                        for x in sells[:3]
                    ],
                }

    etf_flow = _query_etf_capital_flow(conn)
    return {"margin": margin_info, "lhb": lhb_info, "etf_flow": etf_flow}


def _query_etf_capital_flow(conn: sqlite3.Connection) -> dict[str, Any]:
    """Estimate institutional ETF volume surge & directional flow from local 20D ETF bars."""
    if not _table_exists(conn, "bars_daily_raw"):
        return {"available": False, "top_inflow": [], "top_outflow": []}
    bar_cols = _table_columns(conn, "bars_daily_raw")
    if "amount" not in bar_cols:
        return {"available": False, "top_inflow": [], "top_outflow": []}
    name_map: dict[str, str] = {}
    if _table_exists(conn, "dim_assets"):
        for r in conn.execute("SELECT symbol, name FROM dim_assets WHERE asset_type = 'etf'"):
            name_map[str(r["symbol"])] = str(r["name"] or r["symbol"])
    rows = conn.execute("""
        SELECT symbol, trade_date, close, amount
        FROM bars_daily_raw
        WHERE asset_type = 'etf' AND close > 0 AND amount IS NOT NULL
        ORDER BY symbol, trade_date DESC
        """).fetchall()
    by_s: dict[str, list[Any]] = {}
    for r in rows:
        lst = by_s.setdefault(str(r["symbol"]), [])
        if len(lst) < 22:
            lst.append(r)
    inflows: list[dict[str, Any]] = []
    outflows: list[dict[str, Any]] = []
    latest_dt = ""
    for sym, lst in by_s.items():
        if len(lst) < 5:
            continue
        c0 = _f(lst[0]["close"])
        c1 = _f(lst[1]["close"])
        a0 = _f(lst[0]["amount"])
        if not c0 or not c1 or c1 <= 0 or a0 is None or a0 <= 0:
            continue
        dt0 = str(lst[0]["trade_date"])
        latest_dt = max(latest_dt, dt0)
        hist_amts: list[float] = [
            amt for x in lst[1:21] if (amt := _f(x["amount"])) is not None and amt > 0
        ]
        avg_a = sum(hist_amts) / len(hist_amts) if hist_amts else a0
        ratio = round(a0 / avg_a, 2) if avg_a > 0 else 1.0
        pct = round((c0 / c1 - 1.0) * 100.0, 2)
        amt_yi = round(a0 / 1e8, 1)
        ent = {
            "symbol": sym,
            "name": name_map.get(sym, sym),
            "pct_chg": pct,
            "amount_yi": amt_yi,
            "vol_ratio": ratio,
            "score": amt_yi * ratio,
        }
        if pct >= 0:
            inflows.append(ent)
        else:
            outflows.append(ent)
    inflows.sort(key=lambda x: (x["vol_ratio"] >= 1.15, x["score"]), reverse=True)
    outflows.sort(key=lambda x: (x["vol_ratio"] >= 1.15, x["score"]), reverse=True)
    return {
        "available": bool(inflows or outflows),
        "as_of_date": latest_dt,
        "top_inflow": inflows[:3],
        "top_outflow": outflows[:3],
    }


def _query_sentiment_cycle(conn: sqlite3.Connection) -> dict[str, Any]:
    """Compute short-term A-share sentiment cycle: streak height, promotion, broken board & premium."""
    empty = {"available": False}
    if not _table_exists(conn, "bars_daily_raw"):
        return empty
    bar_cols = _table_columns(conn, "bars_daily_raw")
    if "pct_chg" not in bar_cols:
        return empty
    dt_rows = conn.execute("""
        SELECT DISTINCT trade_date FROM bars_daily_raw
        WHERE asset_type = 'stock'
        ORDER BY trade_date DESC LIMIT 8
        """).fetchall()
    if len(dt_rows) < 2:
        return empty
    dates_desc = [str(r[0]) for r in dt_rows]
    d0, d1 = dates_desc[0], dates_desc[1]
    d_oldest = dates_desc[-1]

    name_map: dict[str, str] = {}
    if _table_exists(conn, "dim_assets"):
        for r in conn.execute("SELECT symbol, name FROM dim_assets WHERE asset_type = 'stock'"):
            name_map[str(r["symbol"])] = str(r["name"] or r["symbol"])

    high_sel = "high" if "high" in bar_cols else "NULL AS high"
    pre_sel = "preclose" if "preclose" in bar_cols else "NULL AS preclose"
    st_cond = "AND COALESCE(is_st, 0) = 0" if "is_st" in bar_cols else ""
    rows = conn.execute(
        f"""
        SELECT symbol, trade_date, close, {high_sel}, {pre_sel}, pct_chg
        FROM bars_daily_raw
        WHERE asset_type = 'stock' AND trade_date >= ? AND trade_date <= ?
          AND pct_chg IS NOT NULL {st_cond}
        """,
        (d_oldest, d0),
    ).fetchall()
    if not rows:
        return empty

    lu_by_date: dict[str, set[str]] = {d: set() for d in dates_desc}
    today_pct: dict[str, float] = {}
    touched_lu_today = 0
    sealed_lu_today = 0

    for r in rows:
        sym = str(r["symbol"])
        nm = name_map.get(sym, sym)
        if "ST" in nm.upper() or "退" in nm:
            continue
        dt = str(r["trade_date"])
        pct = _f(r["pct_chg"])
        if pct is None:
            continue
        is_20pct = sym.startswith(("300", "301", "688", "689"))
        lu_thresh = 19.5 if is_20pct else 9.5
        if pct >= lu_thresh and dt in lu_by_date:
            lu_by_date[dt].add(sym)
        if dt == d0:
            today_pct[sym] = pct
            hi = _f(r["high"])
            pre = _f(r["preclose"])
            touched = pct >= lu_thresh or (
                hi is not None
                and pre is not None
                and pre > 0
                and (hi / pre - 1.0) * 100.0 >= lu_thresh
            )
            if touched:
                touched_lu_today += 1
                if pct >= lu_thresh:
                    sealed_lu_today += 1

    # Max consecutive limit-up streak ending today
    today_lu = lu_by_date.get(d0, set())
    prev_lu = lu_by_date.get(d1, set())
    streaks: list[tuple[int, str]] = []
    for sym in today_lu:
        s_len = 0
        for d in dates_desc:
            if sym in lu_by_date[d]:
                s_len += 1
            else:
                break
        streaks.append((s_len, name_map.get(sym, sym)))
    streaks.sort(key=lambda t: t[0], reverse=True)
    max_streak = streaks[0][0] if streaks else 0
    streak_leaders = [nm for ln, nm in streaks if ln == max_streak][:2] if max_streak >= 2 else []

    # Yesterday limit-up promotion rate & today's average premium
    promoted = len(today_lu & prev_lu)
    promo_rate = round((promoted / len(prev_lu)) * 100.0, 1) if prev_lu else None
    prev_lu_rets = [today_pct[s] for s in prev_lu if s in today_pct]
    prev_lu_prem = round(sum(prev_lu_rets) / len(prev_lu_rets), 2) if prev_lu_rets else None
    broken_rate = (
        round(((touched_lu_today - sealed_lu_today) / touched_lu_today) * 100.0, 1)
        if touched_lu_today > 0
        else None
    )

    # Synthesize short-term cycle phase
    if max_streak >= 5 and (prev_lu_prem or 0) >= 2.0 and (broken_rate or 0) < 30:
        phase = "高潮"
    elif (broken_rate or 0) >= 40 or (prev_lu_prem is not None and prev_lu_prem <= -1.0):
        phase = "退潮"
    elif (broken_rate or 0) >= 30 and (prev_lu_prem or 0) < 1.0:
        phase = "分歧"
    elif len(today_lu) < 25 and max_streak <= 2:
        phase = "冰点"
    elif (prev_lu_prem or 0) >= 1.0 and max_streak >= 3:
        phase = "发酵"
    else:
        phase = "启动"

    consec_cnt = sum(1 for ln, _ in streaks if ln >= 2)
    broken_cnt = max(0, touched_lu_today - sealed_lu_today)
    return {
        "available": True,
        "as_of_date": d0,
        "limit_up_non_st": len(today_lu),
        "consec_limit_up_count": consec_cnt,
        "broken_limit_up_count": broken_cnt,
        "max_streak": max_streak,
        "streak_leaders": streak_leaders,
        "promotion_rate_pct": promo_rate,
        "broken_board_rate_pct": broken_rate,
        "prev_lu_premium_pct": prev_lu_prem,
        "cycle_phase": phase,
    }


def _query_soil_trend_20d(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Fetch last 20 trading days of market soil score for native Feishu VChart."""
    if not _table_exists(conn, "market_regime_daily"):
        return []
    rows = conn.execute("""
        SELECT trade_date, trend_score, fan_rotation_speed
        FROM market_regime_daily
        WHERE trend_score IS NOT NULL
        ORDER BY trade_date DESC LIMIT 20
        """).fetchall()
    out: list[dict[str, Any]] = []
    for r in reversed(rows):
        dt = str(r["trade_date"])
        sc = _f(r["trend_score"])
        if sc is None:
            continue
        out.append(
            {
                "date": dt[5:] if len(dt) >= 10 else dt,
                "score": round(sc, 1),
                "fan": round(_f(r["fan_rotation_speed"]) or 0.0, 1),
            }
        )
    return out


def _query_personal_risk_events(
    conn: sqlite3.Connection,
    symbols: list[str],
    *,
    as_of_date: str | None = None,
) -> list[dict[str, Any]]:
    """Query recent/upcoming risk & catalyst events bound to personal holdings + watchlist."""
    if not symbols or not _table_exists(conn, "event_timeline_pit"):
        return []
    uniq = list(dict.fromkeys(s for s in symbols if s))[:15]
    placeholders = ",".join("?" for _ in uniq)
    name_map: dict[str, str] = {}
    if _table_exists(conn, "dim_assets"):
        for r in conn.execute(
            f"SELECT symbol, name FROM dim_assets WHERE symbol IN ({placeholders})", uniq
        ):
            name_map[str(r["symbol"])] = str(r["name"] or r["symbol"])

    # Look back 45 days / forward 14 days around as_of_date
    ref_d = (
        date.fromisoformat(as_of_date[:10])
        if as_of_date and len(as_of_date) >= 10
        else _beijing_now().date()
    )
    d_min = (ref_d - timedelta(days=45)).isoformat()
    d_max = (ref_d + timedelta(days=14)).isoformat()

    event_zh_map = {
        "unlock": "限售解禁",
        "high_pledge": "高比例质押",
        "earnings_shock_down": "业绩下修/预警",
        "earnings_shock_up": "业绩预增催化",
        "high_dividend": "高股息分红",
        "social_security_buy": "社保新进/增持",
        "national_team_buy": "汇金/国家队持仓",
    }
    rows = conn.execute(
        f"""
        SELECT symbol, event_type, business_date, title, severity
        FROM event_timeline_pit
        WHERE symbol IN ({placeholders})
          AND business_date >= ? AND business_date <= ?
        ORDER BY
            CASE WHEN event_type IN ('unlock', 'high_pledge', 'earnings_shock_down') THEN 0 ELSE 1 END,
            business_date DESC
        LIMIT 8
        """,
        (*uniq, d_min, d_max),
    ).fetchall()
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for r in rows:
        sym = str(r["symbol"])
        etype = str(r["event_type"] or "")
        if (sym, etype) in seen:
            continue
        seen.add((sym, etype))
        is_risk = etype in {"unlock", "high_pledge", "earnings_shock_down"}
        out.append(
            {
                "symbol": sym,
                "name": name_map.get(sym, sym),
                "event_type": etype,
                "event_zh": event_zh_map.get(etype, etype),
                "date": str(r["business_date"] or "")[:10],
                "is_risk": is_risk,
                "title": str(r["title"] or "")[:36],
            }
        )
    return out[:6]


def _compute_anomaly_radar(ctx: dict[str, Any], conn: sqlite3.Connection) -> list[str]:
    """Diff-first anomaly detector highlighting only genuine shifts vs yesterday / last week."""
    alerts: list[str] = []
    ms = ctx.get("market_state") or {}
    dod = ctx.get("market_delta_dod") or {}
    wow = ctx.get("market_delta_wow") or {}
    cap = ctx.get("capital_flow") or {}
    sent = ctx.get("sentiment_cycle") or {}
    port = ctx.get("portfolio_check") or {}

    _regime_short = {
        "bull_main_wave": "主升",
        "rebound_rotation": "反弹",
        "range_chop": "箱体",
        "weak_bear": "弱势",
        "bear_defense": "防御",
        "bubble_overheat": "过热",
        "bull": "主升",
        "range": "箱体",
        "bear": "防御",
    }

    def _short_reg(code: str) -> str:
        return _regime_short.get(code.lower(), regime_zh(code)[:4])

    cur_reg = str(ms.get("regime") or "")
    prev_d_reg = str(dod.get("prev_regime") or "")
    prev_w_reg = str(wow.get("prev_regime") or "")
    if prev_d_reg and cur_reg and prev_d_reg != cur_reg:
        alerts.append(f"土壤切换：{_short_reg(prev_d_reg)}→{_short_reg(cur_reg)}")
    elif prev_w_reg and cur_reg and prev_w_reg != cur_reg:
        alerts.append(f"土壤切换：{_short_reg(prev_w_reg)}→{_short_reg(cur_reg)}")

    d_soil = _f(dod.get("trend_score"))
    if d_soil is not None and abs(d_soil) >= 3.0:
        alerts.append(f"土壤分单日 {d_soil:+.1f}")

    # SW1 5D rank jump detector
    if _table_exists(conn, "bars_daily_raw"):
        try:
            name_map: dict[str, str] = {}
            if _table_exists(conn, "dim_assets"):
                for r in conn.execute("SELECT symbol, name FROM dim_assets WHERE asset_type='sw1'"):
                    name_map[str(r["symbol"])] = str(r["name"] or r["symbol"])
            sw_rows = conn.execute("""
                SELECT symbol, trade_date, close FROM bars_daily_raw
                WHERE asset_type = 'sw1' AND close > 0
                ORDER BY symbol, trade_date DESC
                """).fetchall()
            by_sw: dict[str, list[float]] = {}
            for r in sw_rows:
                lst = by_sw.setdefault(str(r["symbol"]), [])
                if len(lst) < 12:
                    lst.append(float(r["close"]))
            cur5 = {s: (v[0] / v[5] - 1.0) for s, v in by_sw.items() if len(v) >= 11 and v[5] > 0}
            prv5 = {s: (v[5] / v[10] - 1.0) for s, v in by_sw.items() if len(v) >= 11 and v[10] > 0}
            if len(cur5) >= 15 and len(prv5) >= 15:
                r_cur = {
                    s: i
                    for i, (s, _) in enumerate(
                        sorted(cur5.items(), key=lambda x: x[1], reverse=True), 1
                    )
                }
                r_prv = {
                    s: i
                    for i, (s, _) in enumerate(
                        sorted(prv5.items(), key=lambda x: x[1], reverse=True), 1
                    )
                }
                jumps = [(r_prv[s] - r_cur[s], s) for s in cur5 if s in r_prv]
                jumps.sort(reverse=True)
                if jumps and jumps[0][0] >= 10:
                    j_val, j_sym = jumps[0]
                    alerts.append(
                        f"{name_map.get(j_sym, j_sym)} 5日动量跃升 {j_val} 位(第{r_cur[j_sym]})"
                    )
        except sqlite3.Error:
            pass

    margin = cap.get("margin") or {}
    m_chg = _f(margin.get("change_bn"))
    if m_chg is not None and abs(m_chg) >= 100.0:
        alerts.append(f"两融单日 {m_chg:+.1f} 亿")
    lhb = cap.get("lhb") or {}
    l_net = _f(lhb.get("net_buy_total_mn"))
    if l_net is not None and abs(l_net) >= 80_000.0:
        alerts.append(f"龙虎榜净买 {l_net / 10_000.0:+.2f} 亿")

    if sent.get("available"):
        br = _f(sent.get("broken_board_rate_pct"))
        pm = _f(sent.get("prev_lu_premium_pct"))
        if br is not None and br >= 40.0:
            alerts.append(f"炸板率 {br:.1f}% 承压")
        elif pm is not None and pm <= -1.0:
            alerts.append(f"昨涨停溢价 {pm:+.2f}%")

    for p in port.get("positions") or []:
        if p.get("is_vetoed"):
            alerts.append(f"持仓 {p.get('name')} 触发排雷否决")
        elif p.get("stop_breached"):
            alerts.append(f"持仓 {p.get('name')} 跌破止损 {p.get('stop_loss_price')}")

    return alerts[:3]


def _query_portfolio_check(
    conn: sqlite3.Connection,
    *,
    live_quotes: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    veto_total = 0
    if _table_exists(conn, "veto_flags_daily"):
        vrow = conn.execute(
            "SELECT COUNT(*) FROM veto_flags_daily WHERE is_vetoed = 1 AND trade_date = (SELECT MAX(trade_date) FROM veto_flags_daily)"
        ).fetchone()
        veto_total = int(vrow[0]) if vrow and vrow[0] is not None else 0

    if not _table_exists(conn, "trade_decision_journal"):
        return {"veto_total_count": veto_total, "positions": []}

    open_buys = conn.execute("""
        SELECT j.entry_id, j.symbol, j.trade_date, j.framework_id, j.stop_loss_price, j.snapshot_7d_json
        FROM trade_decision_journal j
        INNER JOIN (
            SELECT symbol, MAX(entry_id) AS latest_id
            FROM trade_decision_journal
            WHERE action IN ('buy', 'sell')
            GROUP BY symbol
        ) latest ON j.entry_id = latest.latest_id
        WHERE j.action = 'buy'
        ORDER BY j.trade_date DESC
        LIMIT 30
        """).fetchall()

    # Load latest HS300 close for excess-return benchmark
    hs300_latest: float | None = None
    if _table_exists(conn, "bars_daily_raw"):
        hrow = conn.execute(
            "SELECT close FROM bars_daily_raw WHERE symbol = '000300.SH' AND close > 0 ORDER BY trade_date DESC LIMIT 1"
        ).fetchone()
        hs300_latest = _f(hrow["close"]) if hrow else None

    positions: list[dict[str, Any]] = []
    sector_counts: dict[str, int] = {}
    pnl_list: list[float] = []
    excess_list: list[float] = []
    dim_cols = _table_columns(conn, "dim_assets") if _table_exists(conn, "dim_assets") else set()
    for row in open_buys:
        sym = str(row["symbol"])
        entry_dt = str(row["trade_date"] or "")
        stop_px = _f(row["stop_loss_price"])
        name = sym
        sector = ""
        if dim_cols:
            sec_q = "name, sector_sw1" if "sector_sw1" in dim_cols else "name, '' AS sector_sw1"
            drow = conn.execute(
                f"SELECT {sec_q} FROM dim_assets WHERE symbol = ? LIMIT 1", (sym,)
            ).fetchone()
            if drow:
                if drow["name"]:
                    name = str(drow["name"])
                sector = str(drow["sector_sw1"] or "")
        if sector:
            sector_counts[sector] = sector_counts.get(sector, 0) + 1

        cost_px = None
        snap_raw = dict(row).get("snapshot_7d_json")
        if snap_raw:
            try:
                snap = json.loads(snap_raw)
                cost_px = _f(snap.get("fill_price") or snap.get("planned_price"))
            except (json.JSONDecodeError, TypeError, ValueError):
                cost_px = None

        latest_close = None
        pct_chg = None
        price_date = None
        if live_quotes and sym in live_quotes:
            q = live_quotes[sym]
            latest_close = _f(q.get("price"))
            pct_chg = _f(q.get("pct_chg"))
            price_date = str(q.get("as_of") or "")
        elif _table_exists(conn, "bars_daily_raw"):
            bar_cols = _table_columns(conn, "bars_daily_raw")
            sel = "trade_date, close, pct_chg" if "pct_chg" in bar_cols else "trade_date, close"
            brows = conn.execute(
                f"SELECT {sel} FROM bars_daily_raw WHERE symbol = ? AND asset_type = 'stock' ORDER BY trade_date DESC LIMIT 2",
                (sym,),
            ).fetchall()
            if brows:
                latest_close = _f(brows[0]["close"])
                price_date = str(brows[0]["trade_date"])
                pct_chg = _f(brows[0]["pct_chg"]) if "pct_chg" in bar_cols else None
                if pct_chg is None and len(brows) >= 2:
                    c1 = _f(brows[1]["close"])
                    if latest_close and c1 and c1 > 0:
                        pct_chg = round((latest_close / c1 - 1.0) * 100.0, 2)

        pnl_pct = None
        excess_pct = None
        if latest_close and cost_px and cost_px > 0:
            pnl_pct = round((latest_close / cost_px - 1.0) * 100.0, 2)
            pnl_list.append(pnl_pct)
            if hs300_latest and entry_dt and _table_exists(conn, "bars_daily_raw"):
                h0 = conn.execute(
                    "SELECT close FROM bars_daily_raw WHERE symbol = '000300.SH' AND trade_date <= ? AND close > 0 ORDER BY trade_date DESC LIMIT 1",
                    (entry_dt,),
                ).fetchone()
                if h0 and _f(h0["close"]):
                    hs_ret = (hs300_latest / float(h0["close"]) - 1.0) * 100.0
                    excess_pct = round(pnl_pct - hs_ret, 2)
                    excess_list.append(excess_pct)

        is_vetoed = False
        veto_reasons = ""
        if _table_exists(conn, "veto_flags_daily"):
            vr = conn.execute(
                "SELECT is_vetoed, veto_reasons_json FROM veto_flags_daily WHERE symbol = ? ORDER BY trade_date DESC LIMIT 1",
                (sym,),
            ).fetchone()
            if vr and int(vr["is_vetoed"]) == 1:
                is_vetoed = True
                veto_reasons = str(vr["veto_reasons_json"] or "")

        cushion = None
        stop_breached = False
        stop_near = False
        if latest_close is not None and stop_px is not None and stop_px > 0:
            cushion = round((latest_close / stop_px - 1.0) * 100.0, 2)
            stop_breached = latest_close <= stop_px
            stop_near = (not stop_breached) and cushion < 3.0

        positions.append(
            {
                "symbol": sym,
                "name": name,
                "sector": sector,
                "entry_date": entry_dt,
                "cost_price": cost_px,
                "pnl_pct": pnl_pct,
                "excess_hs300_pct": excess_pct,
                "price_date": price_date,
                "latest_close": latest_close,
                "pct_chg": pct_chg,
                "stop_loss_price": stop_px,
                "stop_cushion_pct": cushion,
                "stop_breached": stop_breached,
                "stop_near": stop_near,
                "is_vetoed": is_vetoed,
                "veto_reasons": veto_reasons,
            }
        )

    top_sec, top_sec_pct = ("", 0.0)
    if sector_counts and positions:
        top_sec, top_cnt = max(sector_counts.items(), key=lambda kv: kv[1])
        top_sec_pct = round((top_cnt / len(positions)) * 100.0, 0)
    return {
        "veto_total_count": veto_total,
        "positions": positions,
        "summary": {
            "avg_pnl_pct": round(sum(pnl_list) / len(pnl_list), 2) if pnl_list else None,
            "avg_excess_hs300_pct": (
                round(sum(excess_list) / len(excess_list), 2) if excess_list else None
            ),
            "top_sector": top_sec,
            "top_sector_pct": top_sec_pct,
            "concentration_warning": len(positions) >= 2 and top_sec_pct >= 50.0,
        },
    }


def _query_hot_themes(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    """Aggregate latest trading day's limit-up / hot-sector themes (excluding ST & vetoed stocks)."""
    if not _table_exists(conn, "bars_daily_raw") or not _table_exists(conn, "dim_assets"):
        return []
    bar_cols = _table_columns(conn, "bars_daily_raw")
    dim_cols = _table_columns(conn, "dim_assets")
    if "pct_chg" not in bar_cols or "sector_sw1" not in dim_cols:
        return []
    max_dt_row = conn.execute(
        "SELECT MAX(trade_date) FROM bars_daily_raw WHERE asset_type = 'stock'"
    ).fetchone()
    if not max_dt_row or not max_dt_row[0]:
        return []
    as_of = str(max_dt_row[0])

    vetoed: set[str] = set()
    if _table_exists(conn, "veto_flags_daily"):
        for r in conn.execute(
            "SELECT symbol FROM veto_flags_daily WHERE is_vetoed = 1 AND trade_date = (SELECT MAX(trade_date) FROM veto_flags_daily)"
        ).fetchall():
            vetoed.add(str(r[0]))

    sec_col = (
        "COALESCE(NULLIF(d.sector_sw2, ''), d.sector_sw1)"
        if "sector_sw2" in dim_cols
        else "d.sector_sw1"
    )
    st_filter = "AND COALESCE(d.is_st, 0) = 0" if "is_st" in dim_cols else ""
    rows = conn.execute(
        f"""
        SELECT b.symbol, d.name, {sec_col} AS theme, b.pct_chg
        FROM bars_daily_raw b
        JOIN dim_assets d ON d.symbol = b.symbol
        WHERE b.asset_type = 'stock'
          AND b.trade_date = ?
          AND b.pct_chg IS NOT NULL
          AND {sec_col} IS NOT NULL
          AND {sec_col} != ''
          {st_filter}
        """,
        (as_of,),
    ).fetchall()
    if not rows:
        return []
    buckets: dict[str, dict[str, Any]] = {}
    for r in rows:
        sym = str(r["symbol"])
        nm = str(r["name"] or sym)
        if sym in vetoed or "ST" in nm.upper() or "退" in nm:
            continue
        theme = _clean_theme_name(str(r["theme"]))
        pct = _f(r["pct_chg"])
        if not theme or pct is None:
            continue
        ent = buckets.setdefault(
            theme, {"theme": theme, "as_of": as_of, "limit_up": 0, "strong_cnt": 0, "leaders": []}
        )
        if pct >= 9.5:
            ent["limit_up"] += 1
        if pct >= 5.0:
            ent["strong_cnt"] += 1
            ent["leaders"].append((pct, nm))

    ranked = [v for v in buckets.values() if v["limit_up"] > 0 or v["strong_cnt"] >= 2]
    ranked.sort(key=lambda x: (x["limit_up"], x["strong_cnt"]), reverse=True)
    out: list[dict[str, Any]] = []
    for item in ranked[:5]:
        top_leaders = [
            nm for _, nm in sorted(item["leaders"], key=lambda t: t[0], reverse=True)[:2]
        ]
        out.append(
            {
                "theme": item["theme"],
                "as_of": as_of,
                "limit_up": item["limit_up"],
                "strong_cnt": item["strong_cnt"],
                "leaders": top_leaders,
            }
        )
    return out


def _query_overnight_yields(db_path: Path) -> list[dict[str, Any]]:
    if not db_path.is_file():
        return []
    out: list[dict[str, Any]] = []
    with connect_research(db_path=db_path, readonly=True) as conn:
        if not _table_exists(conn, "macro_series_pit"):
            return []
        for sid, label in (("US_BOND_10Y", "10Y美债收益率"), ("CN_BOND_10Y", "10Y国债收益率")):
            rows = conn.execute(
                "SELECT business_date, value FROM macro_series_pit WHERE series_id = ? AND value IS NOT NULL ORDER BY business_date DESC LIMIT 2",
                (sid,),
            ).fetchall()
            if not rows:
                continue
            v0 = _f(rows[0]["value"])
            v1 = _f(rows[1]["value"]) if len(rows) > 1 else None
            if v0 is None:
                continue
            bp = round((v0 - v1) * 100.0, 1) if v1 is not None else None
            out.append(
                {
                    "symbol": sid,
                    "name": label,
                    "price": round(v0, 2),
                    "pct_chg": bp,
                    "as_of": str(rows[0]["business_date"]),
                    "is_yield": True,
                }
            )
    return out
