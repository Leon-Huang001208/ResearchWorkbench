"""Deterministic price ladder, rating, bar loading, and 7-dim stock scoring metrics."""

from __future__ import annotations

import logging
import math
import sqlite3
from collections.abc import Sequence
from typing import Any

from research_engine.ops.briefs.duckdb_accel import (
    compute_bars_cross_section,
    is_duckdb_available,
)
from research_engine.ops.diagnosis.registry import (
    SEMANTIC_THEMES,
    NativeAssetSpec,
    _clamp,
    _dist_pct,
    _f,
    _fmt_dist_text,
    _table_columns,
    _table_exists,
)

log = logging.getLogger("research_engine.ops.asset_diagnosis")


def _compute_price_ladder_and_rr(
    closes: Sequence[float],
    *,
    is_yield: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compute BOLL upper / MA20 / BOLL lower / MA60 + % distances + institutional R/R."""
    vals = [float(x) for x in closes if _f(x) is not None and (is_yield or float(x) > 0)]
    if not vals:
        empty_ladder: dict[str, Any] = {
            "cells": [],
            "boll_upper": None,
            "ma20": None,
            "boll_lower": None,
            "ma60": None,
        }
        empty_rr = {
            "rr_now": None,
            "rr_pullback": None,
            "stop_ref": None,
            "support_ref": None,
            "resistance_ref": None,
            "summary_text": "历史序列不足，暂无法测算点位盈亏比。",
        }
        return empty_ladder, empty_rr

    c0 = vals[-1]
    win20 = vals[-20:]
    ma20 = sum(win20) / len(win20)
    var20 = sum((x - ma20) ** 2 for x in win20) / max(1, len(win20))
    std20 = math.sqrt(max(0.0, var20))
    boll_upper = ma20 + 2.0 * std20
    boll_lower = max(0.0, ma20 - 2.0 * std20) if not is_yield else (ma20 - 2.0 * std20)
    win60 = vals[-60:]
    ma60 = sum(win60) / len(win60)

    digits = 3 if (is_yield or c0 < 20.0) else 2
    d_up = _dist_pct(boll_upper, c0) if not is_yield else round((boll_upper - c0) * 100.0, 1)
    d_m20 = _dist_pct(ma20, c0) if not is_yield else round((ma20 - c0) * 100.0, 1)
    d_lo = _dist_pct(boll_lower, c0) if not is_yield else round((boll_lower - c0) * 100.0, 1)
    d_m60 = _dist_pct(ma60, c0) if not is_yield else round((ma60 - c0) * 100.0, 1)

    def _dist_label(d: float | None) -> str:
        if d is None:
            return "待计算"
        return f"{d:+.1f}bp" if is_yield else _fmt_dist_text(d)

    cells = [
        {
            "key": "boll_upper",
            "label": "布林上轨 · 压力",
            "value": round(boll_upper, digits),
            "dist_pct": d_up,
            "dist_text": _dist_label(d_up),
        },
        {
            "key": "ma20",
            "label": "MA20 · 生命线",
            "value": round(ma20, digits),
            "dist_pct": d_m20,
            "dist_text": _dist_label(d_m20),
        },
        {
            "key": "boll_lower",
            "label": "布林下轨 · 强防守",
            "value": round(boll_lower, digits),
            "dist_pct": d_lo,
            "dist_text": _dist_label(d_lo),
        },
        {
            "key": "ma60",
            "label": "MA60 · 中期牛熊线",
            "value": round(ma60, digits),
            "dist_pct": d_m60,
            "dist_text": _dist_label(d_m60),
        },
    ]
    ladder = {
        "cells": cells,
        "boll_upper": round(boll_upper, digits),
        "ma20": round(ma20, digits),
        "boll_lower": round(boll_lower, digits),
        "ma60": round(ma60, digits),
        "boll_upper_dist_pct": d_up,
        "ma20_dist_pct": d_m20,
        "boll_lower_dist_pct": d_lo,
        "ma60_dist_pct": d_m60,
    }

    if is_yield:
        # For bond yields, rate drop = bond price gain
        summary = (
            f"10Y 利率当前 {c0:.3f}%，20日均值 {ma20:.3f}%（偏离 {(c0 - ma20) * 100:+.1f}bp）；"
            f"布林区间 {boll_lower:.3f}%–{boll_upper:.3f}%"
        )
        rr = {
            "rr_now": None,
            "rr_pullback": None,
            "stop_ref": round(boll_upper, digits),
            "support_ref": round(ma20, digits),
            "resistance_ref": round(boll_lower, digits),
            "summary_text": summary,
        }
        return ladder, rr

    if len(vals) < 5 or std20 <= 1e-9:
        rr = {
            "rr_now": None,
            "rr_pullback": None,
            "stop_ref": round(c0 * 0.95, digits),
            "support_ref": round(ma20, digits),
            "resistance_ref": round(c0 * 1.05, digits),
            "summary_text": f"历史序列偏短（{len(vals)} 个交易日），待补齐 20 日以上日线后计算布林盈亏比",
        }
        return ladder, rr

    below_levels = [x for x in (boll_lower, ma20, ma60) if x < c0 * 0.995]
    stop_ref = (
        boll_lower if boll_lower < c0 * 0.99 else (min(below_levels) if below_levels else c0 * 0.93)
    )
    support_ref = (
        ma20 if (stop_ref < ma20 < c0 * 0.995) else (boll_lower if boll_lower < c0 else ma60)
    )
    resistance_ref = boll_upper

    if resistance_ref <= c0:
        down_pct = max(0.1, (c0 - stop_ref) / max(c0, 1e-6) * 100.0)
        rr_now = None
        rr_pb = None
        summary = (
            f"点位已突破布林上轨（{resistance_ref:.{digits}f}），上方看移动止盈；"
            f"防守底线 {stop_ref:.{digits}f}（-{down_pct:.1f}%）"
        )
    else:
        upside = resistance_ref - c0
        downside = max(c0 - stop_ref, c0 * 0.01)
        rr_now = round(upside / downside, 2)
        rr_pb = (
            round((resistance_ref - support_ref) / max(support_ref - stop_ref, c0 * 0.01), 2)
            if (stop_ref < support_ref < c0 * 0.995 and resistance_ref > support_ref)
            else None
        )
        tier_txt = (
            "赔率充裕" if rr_now >= 2.0 else ("赔率适中" if rr_now >= 1.2 else "追高赔率偏低")
        )
        summary = f"现价盈亏比 {rr_now:.1f}:1（{tier_txt}）"
        if rr_pb is not None:
            summary += f"，回踩支撑 {support_ref:.{digits}f} 升至 {rr_pb:.1f}:1"
        summary += f"，防守止损参考 {stop_ref:.{digits}f}"

    rr = {
        "rr_now": rr_now,
        "rr_pullback": rr_pb,
        "stop_ref": round(stop_ref, digits),
        "support_ref": round(support_ref, digits),
        "resistance_ref": round(resistance_ref, digits),
        "summary_text": summary,
    }
    return ladder, rr


def _resolve_index_composite_rating(
    *,
    tech_info: dict[str, Any],
    close: float,
    ma20: float,
    ma60: float,
    health: dict[str, Any],
    sector_breakdown: Sequence[dict[str, Any]],
    macro_ctx: dict[str, Any],
    is_yield: bool = False,
) -> dict[str, Any]:
    """Upgrade broad-index rating from pure technicals to a transparent 4-dim composite model.

    Weights:
    - Technical trend: 35%
    - Sector structure & constituent breadth: 25%
    - Valuation & ERP (vs 10Y CGB): 25%
    - Fundamental quality (ROE / earnings growth / veto) & futures basis: 15%
    """
    tech_score = float(tech_info.get("score") or 50.0)
    if is_yield or not health.get("total_count"):
        return {
            **tech_info,
            "tech_score": round(tech_score, 1),
            "score_mode": "technical",
            "score_breakdown": {},
        }

    above_ma20 = close >= ma20
    above_ma60 = close >= ma60

    # 1. Sector structure & constituent breadth (25%)
    abv20 = _f(health.get("pct_above_ma20"))
    abv60 = _f(health.get("pct_above_ma60"))
    if abv20 is not None and abv60 is not None:
        breadth_s = 0.6 * abv20 + 0.4 * abv60
    elif abv20 is not None:
        breadth_s = abv20
    else:
        breadth_s = 50.0

    top10_sec = list(sector_breakdown)[:10]
    net_contrib = sum(float(s.get("contrib_20d_pp") or 0.0) for s in top10_sec)
    tot_wt10 = sum(float(s.get("weight_pct") or 0.0) for s in top10_sec)
    pos_wt10 = sum(
        float(s.get("weight_pct") or 0.0)
        for s in top10_sec
        if (s.get("ret_20d_pct") is not None and float(s["ret_20d_pct"]) > 0)
    )
    pos_ratio = (pos_wt10 / tot_wt10) if tot_wt10 > 0 else 0.5
    sector_drive_s = _clamp(50.0 + net_contrib * 7.0 + (pos_ratio - 0.5) * 30.0, 10.0, 95.0)
    sector_breadth_score = round(_clamp(0.6 * breadth_s + 0.4 * sector_drive_s, 10.0, 95.0), 1)

    # 2. Valuation & ERP (25%)
    erp_v = _f(health.get("erp_pct"))
    pe_v = _f(health.get("weighted_pe_ttm"))
    if erp_v is not None:
        val_s = 55.0 + (erp_v - 3.0) * 12.0
        if pe_v is not None:
            if pe_v <= 15.5:
                val_s += 4.0
            elif pe_v >= 45.0:
                val_s -= 8.0
    elif pe_v is not None and pe_v > 0:
        if pe_v <= 14.0:
            val_s = 82.0
        elif pe_v <= 20.0:
            val_s = 68.0
        elif pe_v <= 32.0:
            val_s = 52.0
        elif pe_v <= 50.0:
            val_s = 36.0
        else:
            val_s = 22.0
    else:
        val_s = 50.0
    valuation_score = round(_clamp(val_s, 10.0, 95.0), 1)

    # 3. Fundamental quality & derivatives capital sentiment (15%)
    q_s = 50.0
    roe_v = _f(health.get("weighted_roe_pct"))
    yoy_v = _f(health.get("median_yoy_ni_pct"))
    veto_wt = _f(health.get("vetoed_weight_pct")) or 0.0
    if roe_v is not None:
        if roe_v >= 15.0:
            q_s += 18.0
        elif roe_v >= 10.0:
            q_s += 10.0
        elif roe_v >= 6.0:
            q_s += 3.0
        elif roe_v < 4.0:
            q_s -= 10.0
    if yoy_v is not None:
        q_s += _clamp(yoy_v * 0.6, -15.0, 18.0)
    q_s -= min(20.0, veto_wt * 6.0)
    fut_info = macro_ctx.get("futures") if isinstance(macro_ctx.get("futures"), dict) else None
    basis_pct = _f(fut_info.get("basis_pct")) if fut_info else None
    if basis_pct is not None:
        if basis_pct >= 0.3:
            q_s += 6.0
        elif basis_pct <= -2.0:
            q_s -= 6.0
        elif basis_pct <= -0.5:
            q_s -= 2.0
    quality_capital_score = round(_clamp(q_s, 10.0, 95.0), 1)

    composite = round(
        _clamp(
            0.35 * tech_score
            + 0.25 * sector_breadth_score
            + 0.25 * valuation_score
            + 0.15 * quality_capital_score,
            5.0,
            96.0,
        ),
        1,
    )

    breakdown = {
        "tech_score": round(tech_score, 1),
        "sector_breadth_score": sector_breadth_score,
        "valuation_score": valuation_score,
        "quality_capital_score": quality_capital_score,
        "weights": {
            "tech": 0.35,
            "sector_breadth": 0.25,
            "valuation": 0.25,
            "quality_capital": 0.15,
        },
    }

    tech_tier = str(tech_info.get("tier") or "")
    if composite >= 70.0 and above_ma20 and above_ma60:
        theme = dict(SEMANTIC_THEMES["strong_bull"])
        rating, short_tag = "强势多头 · 顺势超配", "顺势超配"
        action = "趋势、行业宽度与估值共振向好，可沿 20 日均线回踩分批超配"
    elif tech_tier == "warning_overheat" or (tech_score >= 75.0 and valuation_score <= 38.0):
        theme = dict(SEMANTIC_THEMES["warning_overheat"])
        rating, short_tag = "高位偏热 · 持有勿追", "持有勿追"
        action = "短期趋势偏热且估值安全垫偏薄，底仓设移动止盈，等回踩 20 日线低吸"
    elif composite < 38.0 or (
        tech_tier == "veto_danger" and valuation_score < 45.0 and composite < 42.0
    ):
        theme = dict(SEMANTIC_THEMES["weak_defensive"])
        rating, short_tag = "破位下行 · 严格回避", "破位回避"
        action = "趋势破位且缺乏低估安全垫，保持防守观望，等待右侧放量企稳"
    elif (not above_ma60) and valuation_score >= 70.0 and composite >= 45.0:
        theme = dict(SEMANTIC_THEMES["neutral"])
        rating, short_tag = "低估磨底 · 左侧观察", "左侧观察"
        erp_hint = f"（ERP {erp_v:+.1f}%）" if erp_v is not None else ""
        action = f"估值性价比偏高{erp_hint}，但趋势仍弱于牛熊线，待收复 20 日线再右侧介入"
    elif abv20 is not None and abv20 < 40.0 and net_contrib > 0.5:
        theme = dict(SEMANTIC_THEMES["neutral"])
        rating, short_tag = "结构分化 · 聚焦强赛道", "聚焦强赛道"
        action = f"仅 {abv20:.0f}% 成分站 20 日线，指数靠强势权重拉动，聚焦领涨行业不盲追指数"
    elif composite < 48.0:
        theme = dict(SEMANTIC_THEMES["weak_defensive"])
        rating, short_tag = "弱势承压 · 防御低配", "弱势低配"
        action = "行业宽度偏弱且受均线压制，控制仓位，待放量站回 20 日线再加仓"
    else:
        theme = dict(SEMANTIC_THEMES["neutral"])
        rating, short_tag = "箱体震荡 · 均衡标配", "均衡标配"
        action = "估值与行业结构基本均衡，依托 20 日线与布林区间高抛低吸"

    return {
        "score": composite,
        "tech_score": round(tech_score, 1),
        "tier": theme["tier"],
        "rating": rating,
        "short_tag": short_tag,
        "action": action,
        "theme": theme,
        "score_mode": "composite_4dim",
        "score_breakdown": breakdown,
    }


def _resolve_index_5tier_rating(
    *,
    close: float,
    ma20: float,
    ma60: float,
    boll_upper: float,
    boll_lower: float,
    ret_20d_pct: float,
    ret_60d_pct: float,
    pe_pctile: float | None = None,
    is_yield: bool = False,
) -> dict[str, Any]:
    """Deterministic 5-tier trend/allocation rating with unified semantic color."""
    has_band_width = (boll_upper - boll_lower) > max(abs(ma20) * 0.004, 1e-6)
    if is_yield:
        # For bond yields, falling yield = bull market for bond prices
        eff_ret20 = -ret_20d_pct
        eff_ret60 = -ret_60d_pct
        above_ma20 = close < ma20
        above_ma60 = close < ma60
        overstretched = has_band_width and (close <= boll_lower)
        broken_down = has_band_width and (close >= boll_upper) and (eff_ret20 < -3.0)
    else:
        eff_ret20 = ret_20d_pct
        eff_ret60 = ret_60d_pct
        above_ma20 = close >= ma20
        above_ma60 = close >= ma60
        overstretched = (has_band_width and close >= boll_upper * 0.998) or (
            eff_ret20 >= 15.0 and (pe_pctile is None or pe_pctile >= 75.0)
        )
        broken_down = (
            (not above_ma20) and (not above_ma60) and eff_ret20 <= -7.0 and eff_ret60 <= -10.0
        )

    # Score in [0, 100]
    score = 50.0
    score += 14.0 if above_ma20 else -12.0
    score += 14.0 if above_ma60 else -12.0
    score += _clamp(eff_ret20 * 1.1, -18.0, 18.0)
    score += _clamp(eff_ret60 * 0.45, -14.0, 14.0)
    if pe_pctile is not None:
        if pe_pctile <= 30.0:
            score += 8.0
        elif pe_pctile >= 85.0:
            score -= 8.0
    score = round(_clamp(score, 5.0, 96.0), 1)

    if broken_down or score < 30.0:
        theme = dict(SEMANTIC_THEMES["veto_danger"])
        return {
            "score": score,
            "tier": "veto_danger",
            "rating": "破位下行 · 严格回避",
            "short_tag": "破位回避",
            "action": "跌破中期牛熊线且趋势空头排列，保持防守观望，严禁左侧接飞刀",
            "theme": theme,
        }
    if overstretched:
        theme = dict(SEMANTIC_THEMES["warning_overheat"])
        return {
            "score": score,
            "tier": "warning_overheat",
            "rating": "高位偏热 · 持有勿追",
            "short_tag": "持有勿追",
            "action": "短期乖离偏大或触及布林上轨，底仓设移动止盈，等待回踩 MA20 低吸",
            "theme": theme,
        }
    if score >= 68.0 and above_ma20 and above_ma60:
        theme = dict(SEMANTIC_THEMES["strong_bull"])
        return {
            "score": score,
            "tier": "strong_bull",
            "rating": "强势多头 · 顺势超配",
            "short_tag": "顺势超配",
            "action": "均线多头排列且动量占优，可沿 MA20 回踩分批超配",
            "theme": theme,
        }
    if score < 46.0 or (not above_ma20 and not above_ma60):
        theme = dict(SEMANTIC_THEMES["weak_defensive"])
        return {
            "score": score,
            "tier": "weak_defensive",
            "rating": "弱势承压 · 防御低配",
            "short_tag": "弱势低配",
            "action": "运行于双均线下方，控制仓位等待放量站回 MA20 确认右侧信号",
            "theme": theme,
        }
    theme = dict(SEMANTIC_THEMES["neutral"])
    return {
        "score": score,
        "tier": "neutral",
        "rating": "箱体震荡 · 均衡标配",
        "short_tag": "均衡标配",
        "action": "中期趋势震荡拉锯，依托布林下轨与 MA20 区间高抛低吸",
        "theme": theme,
    }


def _load_bars_for_native_asset(
    conn: sqlite3.Connection | None,
    spec: NativeAssetSpec,
    *,
    kline_bars: Sequence[dict[str, Any]] | None = None,
    limit: int = 120,
) -> tuple[list[dict[str, Any]], str]:
    """Return `(ascending_bars, data_source_note)` with keys `{date, close, high, low, volume, amount, pe_ttm, pb_mrq}`."""
    if kline_bars:
        parsed: list[dict[str, Any]] = []
        for bar in kline_bars:
            if not isinstance(bar, dict):
                continue
            dt = str(bar.get("date") or bar.get("trade_date") or bar.get("business_date") or "")
            c = _f(bar.get("close") if bar.get("close") is not None else bar.get("value"))
            if not dt or c is None or (not spec.is_yield and c <= 0):
                continue
            parsed.append(
                {
                    "date": dt[:10],
                    "close": c,
                    "high": _f(bar.get("high")) or c,
                    "low": _f(bar.get("low")) or c,
                    "volume": _f(bar.get("volume")) or 0.0,
                    "amount": _f(bar.get("amount")) or 0.0,
                    "pe_ttm": _f(bar.get("pe_ttm")),
                    "pb_mrq": _f(bar.get("pb_mrq")),
                }
            )
        parsed.sort(key=lambda x: x["date"])
        if parsed:
            return parsed[-limit:], "datahub_injected"

    if conn is None:
        return [], "unavailable"

    # Yield series: macro_series_pit -> bond_daily_raw
    if spec.is_yield:
        if _table_exists(conn, "macro_series_pit"):
            rows = conn.execute(
                """
                SELECT business_date, value FROM macro_series_pit
                WHERE series_id = ? AND value IS NOT NULL
                ORDER BY business_date DESC LIMIT ?
                """,
                (spec.canonical_id, limit),
            ).fetchall()
            if rows:
                return (
                    [
                        {
                            "date": str(r[0])[:10],
                            "close": float(r[1]),
                            "high": float(r[1]),
                            "low": float(r[1]),
                            "volume": 0.0,
                            "amount": 0.0,
                            "pe_ttm": None,
                            "pb_mrq": None,
                        }
                        for r in reversed(rows)
                        if _f(r[1]) is not None
                    ],
                    "pit_macro_series",
                )
        if _table_exists(conn, "bond_daily_raw"):
            rows = conn.execute(
                """
                SELECT trade_date, close FROM bond_daily_raw
                WHERE symbol = ? AND close IS NOT NULL
                ORDER BY trade_date DESC LIMIT ?
                """,
                (spec.canonical_id, limit),
            ).fetchall()
            if rows:
                return (
                    [
                        {
                            "date": str(r[0])[:10],
                            "close": float(r[1]),
                            "high": float(r[1]),
                            "low": float(r[1]),
                            "volume": 0.0,
                            "amount": 0.0,
                            "pe_ttm": None,
                            "pb_mrq": None,
                        }
                        for r in reversed(rows)
                        if _f(r[1]) is not None
                    ],
                    "pit_bond_daily",
                )
        return [], "unavailable"

    # Try bars_daily_raw first
    if _table_exists(conn, "bars_daily_raw"):
        cols = _table_columns(conn, "bars_daily_raw")
        pe_expr = "pe_ttm" if "pe_ttm" in cols else "NULL AS pe_ttm"
        pb_expr = "pb_mrq" if "pb_mrq" in cols else "NULL AS pb_mrq"
        rows = conn.execute(
            f"""
            SELECT trade_date, close, high, low, volume, amount, {pe_expr}, {pb_expr}
            FROM bars_daily_raw
            WHERE symbol = ? AND close IS NOT NULL
            ORDER BY trade_date DESC LIMIT ?
            """,
            (spec.canonical_id, limit),
        ).fetchall()
        if rows:
            return (
                [
                    {
                        "date": str(r["trade_date"])[:10],
                        "close": float(r["close"]),
                        "high": _f(r["high"]) or float(r["close"]),
                        "low": _f(r["low"]) or float(r["close"]),
                        "volume": _f(r["volume"]) or 0.0,
                        "amount": _f(r["amount"]) or 0.0,
                        "pe_ttm": _f(r["pe_ttm"]),
                        "pb_mrq": _f(r["pb_mrq"]),
                    }
                    for r in reversed(rows)
                    if _f(r["close"]) is not None and float(r["close"]) > 0
                ],
                "pit_bars_daily",
            )

    # Try derivatives_daily_raw for futures benchmarks (AU0.FUT / CU0.FUT / SC0.FUT)
    for sym_try in (spec.canonical_id, *spec.fallback_db_symbols):
        if _table_exists(conn, "derivatives_daily_raw"):
            rows = conn.execute(
                """
                SELECT trade_date, close, high, low, volume, amount
                FROM derivatives_daily_raw
                WHERE symbol = ? AND close IS NOT NULL
                ORDER BY trade_date DESC LIMIT ?
                """,
                (sym_try, limit),
            ).fetchall()
            if rows:
                src = "pit_derivatives" if sym_try == spec.canonical_id else f"pit_proxy:{sym_try}"
                return (
                    [
                        {
                            "date": str(r["trade_date"])[:10],
                            "close": float(r["close"]),
                            "high": _f(r["high"]) or float(r["close"]),
                            "low": _f(r["low"]) or float(r["close"]),
                            "volume": _f(r["volume"]) or 0.0,
                            "amount": _f(r["amount"]) or 0.0,
                            "pe_ttm": None,
                            "pb_mrq": None,
                        }
                        for r in reversed(rows)
                        if _f(r["close"]) is not None and float(r["close"]) > 0
                    ],
                    src,
                )
        if _table_exists(conn, "macro_series_pit"):
            rows = conn.execute(
                """
                SELECT business_date, value FROM macro_series_pit
                WHERE series_id = ? AND value IS NOT NULL
                ORDER BY business_date DESC LIMIT ?
                """,
                (sym_try, limit),
            ).fetchall()
            if rows:
                src = "pit_macro_series" if sym_try == spec.canonical_id else f"pit_proxy:{sym_try}"
                return (
                    [
                        {
                            "date": str(r[0])[:10],
                            "close": float(r[1]),
                            "high": float(r[1]),
                            "low": float(r[1]),
                            "volume": 0.0,
                            "amount": 0.0,
                            "pe_ttm": None,
                            "pb_mrq": None,
                        }
                        for r in reversed(rows)
                        if _f(r[1]) is not None and float(r[1]) > 0
                    ],
                    src,
                )

    return [], "unavailable"


def _compute_stock_7dim_quick(
    conn: sqlite3.Connection,
    symbols: Sequence[str],
    *,
    live_quotes: dict[str, dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Compute deterministic 7-dim resonance + MA20/BOLL metrics for a batch of A-share stocks."""
    if not symbols or not _table_exists(conn, "bars_daily_raw"):
        return {}

    unique_syms = sorted(set(symbols))
    placeholders = ",".join("?" for _ in unique_syms)

    # Latest veto flags (use single-symbol MAX(trade_date) index seek instead of full-table scan)
    vetoed: set[str] = set()
    if _table_exists(conn, "veto_flags_daily") and unique_syms:
        try:
            v_dt_row = conn.execute(
                "SELECT MAX(trade_date) FROM veto_flags_daily WHERE symbol = ?",
                (unique_syms[0],),
            ).fetchone()
            v_dt = str(v_dt_row[0]) if (v_dt_row and v_dt_row[0]) else None
            if not v_dt:
                v_dt_row = conn.execute("SELECT MAX(trade_date) FROM veto_flags_daily").fetchone()
                v_dt = str(v_dt_row[0]) if (v_dt_row and v_dt_row[0]) else None
            if v_dt:
                vrows = conn.execute(
                    f"""
                    SELECT symbol FROM veto_flags_daily
                    WHERE is_vetoed = 1
                      AND symbol IN ({placeholders})
                      AND trade_date = ?
                    """,
                    (*unique_syms, v_dt),
                ).fetchall()
                vetoed = {str(r[0]) for r in vrows}
        except sqlite3.Error:
            vetoed = set()

    # Latest ROE / YoY net profit from financial_records_pit (supports both V2 wide columns & legacy EAV rows)
    fin_by_sym: dict[str, dict[str, float]] = {}
    if _table_exists(conn, "financial_records_pit"):
        try:
            fcols = _table_columns(conn, "financial_records_pit")
            if "roe_avg" in fcols and "yoy_ni" in fcols:
                frows_w = conn.execute(
                    f"""
                    SELECT symbol, roe_avg, yoy_ni
                    FROM financial_records_pit
                    WHERE symbol IN ({placeholders})
                      AND (roe_avg IS NOT NULL OR yoy_ni IS NOT NULL)
                    ORDER BY business_date DESC, available_at DESC
                    """,
                    tuple(unique_syms),
                ).fetchall()
                for r in frows_w:
                    s = str(r[0])
                    bucket = fin_by_sym.setdefault(s, {})
                    r_v = _f(r[1])
                    y_v = _f(r[2])
                    if r_v is not None and "roe" not in bucket:
                        bucket["roe"] = r_v * 100.0 if abs(r_v) <= 2.5 else r_v
                    if y_v is not None and "yoy_ni" not in bucket:
                        bucket["yoy_ni"] = y_v * 100.0 if abs(y_v) <= 10.0 else y_v
            if "metric_key" in fcols and "value_num" in fcols:
                frows = conn.execute(
                    f"""
                    SELECT symbol, metric_key, value_num
                    FROM financial_records_pit
                    WHERE symbol IN ({placeholders})
                      AND metric_key IN ('roe', 'roe_ttm', 'net_profit_yoy', 'yoy_ni')
                      AND value_num IS NOT NULL
                    ORDER BY available_at DESC, business_date DESC
                    """,
                    tuple(unique_syms),
                ).fetchall()
                for r in frows:
                    s = str(r[0])
                    mk = str(r[1])
                    val = _f(r[2])
                    if val is None:
                        continue
                    bucket = fin_by_sym.setdefault(s, {})
                    if mk in {"roe", "roe_ttm"} and "roe" not in bucket:
                        bucket["roe"] = val
                    elif mk in {"net_profit_yoy", "yoy_ni"} and "yoy_ni" not in bucket:
                        bucket["yoy_ni"] = val
        except sqlite3.Error:
            fin_by_sym = {}

    bar_cols = _table_columns(conn, "bars_daily_raw")
    low_expr = "low" if "low" in bar_cols else "close AS low"
    amt_expr = "amount" if "amount" in bar_cols else "0 AS amount"
    pe_expr = "pe_ttm" if "pe_ttm" in bar_cols else "NULL AS pe_ttm"
    pb_expr = "pb_mrq" if "pb_mrq" in bar_cols else "NULL AS pb_mrq"

    rows = conn.execute(
        f"""
        SELECT symbol, trade_date, close, {low_expr}, {amt_expr}, {pe_expr}, {pb_expr}
        FROM bars_daily_raw
        WHERE symbol IN ({placeholders}) AND close IS NOT NULL
        ORDER BY symbol, trade_date DESC
        """,
        tuple(unique_syms),
    ).fetchall()

    by_sym: dict[str, list[Any]] = {}
    for r in rows:
        sym = str(r["symbol"])
        lst = by_sym.setdefault(sym, [])
        if len(lst) < 65:
            lst.append(r)

    out: dict[str, dict[str, Any]] = {}
    for sym in unique_syms:
        desc_rows = by_sym.get(sym) or []
        asc_rows = list(reversed(desc_rows))
        closes = [
            float(r["close"])
            for r in asc_rows
            if _f(r["close"]) is not None and float(r["close"]) > 0
        ]
        if not closes:
            continue

        lq = (live_quotes or {}).get(sym) or {}
        live_px = _f(lq.get("price") if lq.get("price") is not None else lq.get("close"))
        live_pct = _f(
            lq.get("change_pct") if lq.get("change_pct") is not None else lq.get("pct_chg")
        )
        as_of = str(lq.get("as_of") or lq.get("trade_date") or asc_rows[-1]["trade_date"])[:10]

        c_prev = closes[-2] if len(closes) >= 2 else closes[-1]
        if live_px is not None and live_px > 0:
            c0 = live_px
            pct_1d = live_pct if live_pct is not None else round((c0 / closes[-1] - 1.0) * 100.0, 2)
            eff_closes = (
                [*closes[:-1], c0]
                if as_of == str(asc_rows[-1]["trade_date"])[:10]
                else [*closes, c0]
            )
            is_live = True
        else:
            c0 = closes[-1]
            pct_1d = (
                round((c0 / c_prev - 1.0) * 100.0, 2) if len(closes) >= 2 and c_prev > 0 else 0.0
            )
            eff_closes = closes
            is_live = False

        ret_20d = (
            round((c0 / eff_closes[-21] - 1.0) * 100.0, 2)
            if len(eff_closes) >= 21 and eff_closes[-21] > 0
            else round((c0 / eff_closes[0] - 1.0) * 100.0, 2)
        )
        win20 = eff_closes[-20:]
        ma20 = sum(win20) / len(win20)
        var20 = sum((x - ma20) ** 2 for x in win20) / max(1, len(win20))
        std20 = math.sqrt(max(0.0, var20))
        boll_lower = max(0.0, ma20 - 2.0 * std20)
        boll_upper = ma20 + 2.0 * std20
        ma60 = sum(eff_closes[-60:]) / len(eff_closes[-60:])

        rets = [
            eff_closes[i] / eff_closes[i - 1] - 1.0
            for i in range(max(1, len(eff_closes) - 20), len(eff_closes))
            if eff_closes[i - 1] > 0
        ]
        mean_r = sum(rets) / max(1, len(rets))
        vol20_pct = (
            math.sqrt(sum((x - mean_r) ** 2 for x in rets) / max(1, len(rets))) * 100.0
            if rets
            else 2.0
        )

        amts = [_f(r["amount"]) or 0.0 for r in asc_rows[-20:]]
        avg_amt = sum(amts) / max(1, len(amts))
        lows: list[float] = [
            low_v for r in asc_rows[-20:] if (low_v := _f(r["low"])) is not None and low_v > 0
        ]
        low20 = min(lows) if lows else c0 * 0.92
        stop_px = round(min(low20, c0 * 0.92), 2)
        upside_target = max(max(win20) * 1.12, boll_upper, c0 * 1.15)
        rr_ratio = round((upside_target - c0) / max(c0 - stop_px, c0 * 0.03), 1)

        pe = (
            _f(lq.get("pe_ttm")) if _f(lq.get("pe_ttm")) is not None else _f(asc_rows[-1]["pe_ttm"])
        )
        pb = (
            _f(lq.get("pb_mrq")) if _f(lq.get("pb_mrq")) is not None else _f(asc_rows[-1]["pb_mrq"])
        )
        fin = fin_by_sym.get(sym) or {}
        roe = fin.get("roe")
        yoy_ni = fin.get("yoy_ni")
        is_vetoed = sym in vetoed

        # 7-dim composite resonance score (0..100)
        s_val = (
            82.0
            if (pe is not None and 0 < pe <= 18)
            else (70.0 if (pe is not None and pe <= 32) else 56.0)
        )
        s_mom = _clamp(58.0 + ret_20d * 1.1, 30.0, 92.0)
        s_trend = 82.0 if (c0 >= ma20 and c0 >= ma60) else (65.0 if c0 >= ma20 * 0.98 else 44.0)
        s_vol = 82.0 if vol20_pct <= 2.3 else (68.0 if vol20_pct <= 3.6 else 52.0)
        s_liq = 82.0 if avg_amt >= 3e8 else (72.0 if avg_amt >= 8e7 else 60.0)
        s_rr = 85.0 if rr_ratio >= 2.5 else (72.0 if rr_ratio >= 1.6 else 56.0)
        if is_vetoed:
            s_fund = 15.0
        elif roe is not None and roe >= 15.0:
            s_fund = 86.0
        elif roe is not None and roe >= 8.0:
            s_fund = 74.0
        else:
            s_fund = 72.0
        comp = round((s_val + s_mom + s_trend + s_vol + s_liq + s_rr + s_fund) / 7.0, 1)

        if is_vetoed:
            theme = dict(SEMANTIC_THEMES["veto_danger"])
            rating, short_tag = "回避 · 排雷否决", "禁止买入"
        elif comp >= 72.0:
            theme = dict(SEMANTIC_THEMES["strong_bull"])
            rating, short_tag = "强烈关注 · 逢低可买", "逢低可买"
        elif comp >= 62.0:
            theme = dict(SEMANTIC_THEMES["warning_overheat"])
            rating, short_tag = "偏多跟踪 · 回踩低吸", "回踩低吸"
        elif comp < 48.0:
            theme = dict(SEMANTIC_THEMES["weak_defensive"])
            rating, short_tag = "弱势回避 · 观望为主", "弱势观望"
        else:
            theme = dict(SEMANTIC_THEMES["neutral"])
            rating, short_tag = "中性观望 · 区间应对", "中性观望"

        out[sym] = {
            "symbol": sym,
            "as_of_date": as_of,
            "is_live": is_live,
            "close": round(c0, 2),
            "pct_chg_1d": round(pct_1d, 2),
            "ret_20d_pct": ret_20d,
            "ma20": round(ma20, 2),
            "ma60": round(ma60, 2),
            "boll_upper": round(boll_upper, 2),
            "boll_lower": round(boll_lower, 2),
            "dist_to_ma20_pct": _dist_pct(c0, ma20),
            "pe_ttm": round(pe, 1) if pe is not None else None,
            "pb_mrq": round(pb, 2) if pb is not None else None,
            "roe_pct": round(roe, 1) if roe is not None else None,
            "yoy_ni_pct": round(yoy_ni, 1) if yoy_ni is not None else None,
            "avg_amt_mn": round(avg_amt / 1e6, 1),
            "ref_stop_loss": stop_px,
            "rr_ratio": rr_ratio,
            "resonance_score": comp,
            "is_vetoed": is_vetoed,
            "rating": rating,
            "short_tag": short_tag,
            "theme": theme,
        }
    return out


__all__ = [
    "_compute_price_ladder_and_rr",
    "_compute_stock_7dim_quick",
    "_load_bars_for_native_asset",
    "_resolve_index_5tier_rating",
    "_resolve_index_composite_rating",
    "compute_bars_cross_section",
    "is_duckdb_available",
]
