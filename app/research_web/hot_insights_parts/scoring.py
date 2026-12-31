"""Buy-side trading stage classification, crowding direction, and thesis cleaning."""

from __future__ import annotations

from typing import Any

from ..discovery.sources import string
from .taxonomy import _is_boilerplate_reason, _normalize_hypothesis_statement, _safe_float


def _build_trend_points(r1: float | None, r5: float | None, r20: float | None) -> list[float]:
    """Compute exact 4-anchor relative index levels (T-20 -> T-5 -> T-1 -> T0) from real returns."""
    if r5 is None and r20 is None:
        return []
    r20_v = r20 if r20 is not None else (r5 or 0.0)
    r5_v = r5 if r5 is not None else (r1 or 0.0)
    r1_v = r1 if r1 is not None else 0.0
    end = 100.0 * (1.0 + r20_v / 100.0)
    t_m5 = end / max(0.2, 1.0 + r5_v / 100.0)
    t_m1 = end / max(0.2, 1.0 + r1_v / 100.0)
    return [100.0, round(t_m5, 2), round(t_m1, 2), round(end, 2)]


def _crowding_direction_label(
    crowd_pct: float | None, r5: float | None, trend_label: str | None
) -> str | None:
    if crowd_pct is None:
        return None
    r5_v = r5 if r5 is not None else 0.0
    if crowd_pct >= 72:
        if r5_v <= -3.5:
            return "高位出清"
        if r5_v >= 1.5:
            return "拥挤升温"
        return "高位钝化"
    if crowd_pct <= 36:
        if r5_v >= 1.0:
            return "低位吸筹"
        if r5_v <= -3.0:
            return "左侧磨底"
        return "低位蓄势"
    if trend_label == "上行" or r5_v >= 2.5:
        return "中位加速"
    if r5_v <= -3.5:
        return "中位降温"
    return "温和轮动"


def _clean_theme_thesis(
    reason: str,
    recent_change: str,
    chain_steps: list[str],
    milestones: list[dict[str, str]],
    related_events: list[dict[str, Any]],
    hypothesis: str = "",
) -> tuple[str, str]:
    """Return (display_thesis, evidence_note) preferring buy-side logic hypothesis over boilerplate."""
    if reason and not _is_boilerplate_reason(reason):
        return reason, ""
    disclaimer = reason if _is_boilerplate_reason(reason) else ""
    if hypothesis and not _is_boilerplate_reason(hypothesis):
        return _normalize_hypothesis_statement(hypothesis, milestones, chain_steps), disclaimer
    if (
        recent_change
        and not _is_boilerplate_reason(recent_change)
        and "暂无已确认" not in recent_change
    ):
        return recent_change, disclaimer
    if related_events:
        first_ev = related_events[0]
        summary = string(first_ev.get("summary") or first_ev.get("title"), 240)
        if summary:
            return f"最新线索：{summary}", disclaimer
    if milestones:
        for ms in milestones:
            ev = ms.get("event", "").strip()
            if ev and ev not in {"待确认", "待核实", "暂无"} and len(ev) >= 6:
                return f"核心观察：{ev}", disclaimer
    if len(chain_steps) >= 2:
        return f"产业链传导：{' → '.join(chain_steps[:3])}", disclaimer
    if chain_steps:
        return chain_steps[0], disclaimer
    return "主线逻辑持续跟踪中，详见产业链传导与预期差拆解。", disclaimer


def _classify_trading_stage(
    *,
    market: dict[str, Any],
    active: bool,
    support_level: str,
    counter_count: int,
    recent_flash_count: int,
    quant_industry: dict[str, Any] | None,
) -> tuple[dict[str, Any], int]:
    """Classify theme into 4 buy-side trading stages + catalyst-start priority score."""
    r5 = market.get("return_5d")
    r20 = market.get("return_20d")
    ex5 = market.get("excess_5d")

    crowd_pct: float | None = None
    crowd_label: str | None = None
    trend_label: str | None = None
    ind_name: str | None = None
    is_crowded = False
    if quant_industry:
        ind_name = string(quant_industry.get("display_name"), 40) or None
        rank_val = _safe_float(quant_industry.get("crowd_rank"))
        cn = _safe_float(quant_industry.get("crowd_norm"))
        if rank_val is not None and 1.0 <= rank_val <= 35.0:
            total_ind = 29.0
            crowd_pct = round(
                max(0.0, min(100.0, (total_ind - rank_val) / (total_ind - 1.0) * 100.0)), 0
            )
            crowd_label = (
                "高拥挤" if rank_val <= 7.0 else "中拥挤" if rank_val <= 19.0 else "低拥挤"
            )
            is_crowded = bool(quant_industry.get("is_crowded")) or rank_val <= 7.0
        elif cn is not None:
            if 0.0 <= cn <= 1.0:
                crowd_pct = round(cn * 100.0, 0)
                crowd_label = (
                    "高拥挤" if crowd_pct >= 75 else "中拥挤" if crowd_pct >= 40 else "低拥挤"
                )
                is_crowded = bool(quant_industry.get("is_crowded")) or crowd_pct >= 78
            else:
                crowd_pct = round(max(0.0, min(100.0, 50.0 + cn * 28.0)), 0)
                crowd_label = "高拥挤" if cn >= 0.55 else "中拥挤" if cn >= -0.25 else "低拥挤"
                is_crowded = bool(quant_industry.get("is_crowded")) or cn >= 0.55
        tn = _safe_float(quant_industry.get("trend_norm"))
        if tn is not None:
            trend_label = "强趋势" if tn >= 0.5 else "震荡" if tn >= -0.5 else "弱趋势"

    if (
        (r5 is not None and r5 <= -4.0)
        or (ex5 is not None and ex5 <= -3.0)
        or (not active and r5 is not None and r5 < -1.5)
    ):
        code, label, tone = "cooling", "回调观察", "slate"
        parts = []
        if r5 is not None:
            parts.append(f"5日回撤{r5:.1f}%")
        if ex5 is not None and ex5 < 0:
            parts.append(f"跑输沪深300 {abs(ex5):.1f}pp")
        if crowd_label:
            parts.append(f"{ind_name or '行业'}{crowd_label}")
        reason = " · ".join(parts) or "短期明显回撤，进入回调消化与重新验证期"
        catalyst_priority = 25 + (10 if crowd_label == "低拥挤" and recent_flash_count > 0 else 0)
    elif (
        (is_crowded and (r5 is None or r5 >= -1.0))
        or (r5 is not None and r5 >= 7.5)
        or (r20 is not None and r20 >= 18.0 and r5 is not None and r5 >= 0.0)
        or (counter_count >= 2 and r5 is not None and r5 >= 3.0)
    ):
        code, label, tone = "high_divergence", "高位分歧", "amber"
        reasons = []
        if is_crowded and ind_name:
            reasons.append(
                f"{ind_name}拥挤度偏高({crowd_pct:.0f}%)"
                if crowd_pct is not None
                else f"{ind_name}拥挤度偏高"
            )
        if r5 is not None and r5 >= 7.5:
            reasons.append(f"5日已涨+{r5:.1f}%")
        if counter_count >= 2:
            reasons.append(f"出现{counter_count}项反证分歧")
        reason = " · ".join(reasons) or "短期涨幅或拥挤度偏高，重点关注反证与兑现风险"
        catalyst_priority = 40
    elif (ex5 is not None and ex5 >= 3.0 and (r5 is None or r5 >= 2.0)) or (
        r5 is not None and r5 > 4.5
    ):
        code, label, tone = "main_trend", "主升趋势", "blue"
        parts = []
        if ex5 is not None and ex5 > 0:
            parts.append(f"5日超额+{ex5:.1f}pp")
        elif r5 is not None:
            parts.append(f"5日+{r5:.1f}%")
        if trend_label:
            parts.append(f"{ind_name or '行业'}{trend_label}")
        if crowd_label:
            parts.append(crowd_label)
        reason = " · ".join(parts) or "趋势延续且拥挤度可控"
        catalyst_priority = 72 + (6 if crowd_label == "低拥挤" else 0)
    else:
        code, label, tone = "catalyst_start", "催化启动", "emerald"
        parts = []
        if recent_flash_count > 0:
            parts.append(f"近24h新增{recent_flash_count}条快讯")
        if ex5 is not None and ex5 > 0:
            parts.append(f"5日超额+{ex5:.1f}pp且涨幅温和")
        elif r5 is not None:
            parts.append(f"5日{'+' if r5 >= 0 else ''}{r5:.1f}%尚温和")
        if crowd_label:
            parts.append(f"{ind_name or '行业'}{crowd_label}")
        reason = " · ".join(parts) or "催化活跃且尚未过热，赔率窗口较佳"
        catalyst_priority = (
            90 + min(10, recent_flash_count * 3) + (5 if crowd_label == "低拥挤" else 0)
        )

    stage = {
        "code": code,
        "label": label,
        "tone": tone,
        "reason": reason,
        "crowding_label": crowd_label,
        "crowding_pct": crowd_pct,
        "crowding_direction": _crowding_direction_label(crowd_pct, r5, trend_label),
        "trend_label": trend_label,
        "industry_name": ind_name,
        "pe": _safe_float(quant_industry.get("pe")) if quant_industry else None,
        "prosperity_score": (
            _safe_float(quant_industry.get("prosperity_score")) if quant_industry else None
        ),
        "quant_as_of": (
            string(quant_industry.get("latest_date") or quant_industry.get("as_of"), 32) or None
            if quant_industry
            else None
        ),
    }
    return stage, catalyst_priority
