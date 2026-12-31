"""Feishu Card 2.0 theme constants, formatting helpers, layout primitives, and validator."""

from __future__ import annotations

import json
import logging
import math
import os
import re
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_COCKPIT_URL = "http://127.0.0.1:8088/#/market?view=cockpit"
MAX_CARD_UTF8_BYTES = 26_000
MAX_TABLES_PER_CARD = 5
MAX_BUTTONS_PER_ROW = 3
VALID_ROW_HEIGHTS: tuple[str, ...] = ("low", "middle")

CARD_THEME: dict[str, Any] = {
    "semantic": {
        "strong_red": {
            "hex": "#EF4444",
            "header_template": "red",
            "badge_color": "red",
            "text_color": "red",
        },
        "warn_amber": {
            "hex": "#F59E0B",
            "header_template": "orange",
            "badge_color": "orange",
            "text_color": "orange",
        },
        "neutral_cyan": {
            "hex": "#38BDF8",
            "header_template": "blue",
            "badge_color": "blue",
            "text_color": "blue",
        },
        "weak_slate": {
            "hex": "#64748B",
            "header_template": "grey",
            "badge_color": "grey",
            "text_color": "grey",
        },
        "veto_crimson": {
            "hex": "#DC2626",
            "header_template": "red",
            "badge_color": "red",
            "text_color": "red",
        },
    },
    "bars": {
        "up_red": "#EF4444",
        "down_green": "#10B981",
    },
    "allocation_palette": ["#3B82F6", "#06B6D4", "#F59E0B", "#64748B", "#8B5CF6", "#EC4899"],
    "chart": {
        "label_line_width": 0,
        "radar_aspect_ratio": "4:3",
        "area_aspect_ratio": "16:9",
    },
    "grid": {
        "kpi_cells": 4,
        "mobile_layout": "2x2",
        "max_buttons_per_row": MAX_BUTTONS_PER_ROW,
    },
    "limits": {
        "max_utf8_bytes": MAX_CARD_UTF8_BYTES,
        "max_tables": MAX_TABLES_PER_CARD,
        "valid_row_heights": VALID_ROW_HEIGHTS,
    },
}

REGIME_META: dict[str, tuple[str, str, str]] = {
    "bull_main_wave": ("右侧主升浪", "green", "green"),
    "bull": ("右侧主升浪", "green", "green"),
    "rebound_rotation": ("结构反弹轮动", "blue", "blue"),
    "range_chop": ("箱体震荡", "wathet", "turquoise"),
    "range": ("箱体震荡", "wathet", "turquoise"),
    "bubble_overheat": ("泡沫过热警戒", "orange", "orange"),
    "bear_defensive": ("熊市防御", "red", "red"),
    "bear": ("熊市防御", "red", "red"),
}

_RAW_REGIME_ENUMS: tuple[str, ...] = (
    "bull_main_wave",
    "rebound_rotation",
    "range_chop",
    "bubble_overheat",
    "bear_defensive",
)
_RAW_REGIME_RE = re.compile(r"\b(" + "|".join(re.escape(k) for k in _RAW_REGIME_ENUMS) + r")\b")
_BARE_DASH_RE = re.compile(r"(?<![A-Za-z0-9_/-])--(?![A-Za-z0-9_/-])")
_EMOJI_3D_RE = re.compile(
    r"[\U0001F300-\U0001FAFF\u2600-\u27BF\u23E9-\u23FF\u25AA\u25AB\u25B6\u25C0\u25FB-\u25FE\uFE0F]"
)

SENTIMENT_ZH: dict[str, str] = {
    "ice": "冰点",
    "start": "启动",
    "ferment": "发酵",
    "climax": "高潮",
    "ebb": "退潮",
    "unknown": "中性",
}

DECAY_LIGHT_BADGE: dict[str, str] = {
    "GREEN_HEALTHY": "<font color='blue'>健康</font>",
    "YELLOW_DECAY_WATCH": "<font color='orange'>降权</font>",
    "RED_SUSPEND": "<font color='red'>熔断</font>",
}

_MANDATE_SHORT_ZH: dict[str, str] = {
    "macro_tactical": "大类战术",
    "all_weather": "全天候",
    "global_multi_asset": "全球配置",
    "fixed_income_plus": "固收+",
    "equity_mixed": "偏股混合",
    "dividend_barbell": "红利哑铃",
    "sector_rotation": "行业轮动",
}

DEFAULT_WATCHLIST_QUICK_ADD_ITEMS: tuple[dict[str, str], ...] = (
    {"symbol": "000680.SH", "name": "科创综指", "asset_type": "index"},
    {"symbol": "HSTECH.HK", "name": "恒生科技", "asset_type": "index"},
    {"symbol": "IXIC.US", "name": "纳斯达克", "asset_type": "index"},
)


def _resolve_cockpit_url(explicit: str | None = None) -> str:
    if explicit and explicit != DEFAULT_COCKPIT_URL:
        return explicit
    env_url = os.environ.get("RWB_COCKPIT_URL", "").strip()
    return env_url or (explicit or DEFAULT_COCKPIT_URL)


def _diagnosis_score_template(score: float | None, *, fallback: str = "blue") -> str:
    """Unified 4-tier header template for stock/index/sector diagnosis (distinct from alert red)."""
    if score is not None:
        if score >= 75.0:
            return "carmine"
        if score >= 60.0:
            return "orange"
        if score >= 45.0:
            return "blue"
        return "grey"
    fb = str(fallback or "blue").strip().lower()
    if fb in {"red", "carmine"}:
        return "carmine"
    if fb in {"orange", "yellow"}:
        return "orange"
    if fb == "grey":
        return "grey"
    return "blue"


def _sector_diagnosis_score(data: dict[str, Any]) -> float | None:
    """Extract or derive a 0..100 score for sector diagnosis header coloring."""
    for key in ("score", "trend_score", "prosperity_score", "composite_score"):
        val = _f(data.get(key))
        if val is not None:
            return val
    rank = _f(data.get("rank_20d"))
    total = _f(data.get("total_sectors"))
    if rank is not None and total is not None and total > 1:
        pct = max(0.0, min(1.0, 1.0 - (rank - 1.0) / (total - 1.0)))
        return round(pct * 100.0, 1)
    return None


def regime_zh(label: str | None) -> str:
    key = str(label or "").strip().lower()
    return REGIME_META.get(key, (str(label or "未知状态"), "blue", "blue"))[0]


def regime_template(label: str | None, *, stale: bool = False, has_critical: bool = False) -> str:
    if has_critical:
        return "red"
    if stale:
        return "orange"
    key = str(label or "").strip().lower()
    return REGIME_META.get(key, ("", "blue", "blue"))[1]


def regime_tag_color(label: str | None) -> str:
    key = str(label or "").strip().lower()
    return REGIME_META.get(key, ("", "blue", "blue"))[2]


def _f(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    try:
        out = float(val)
        return out if math.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def _sanitize_text(text: str, *, fallback_dash: str = "暂无") -> str:
    """Ensure card visible strings contain zero raw English regime enums, zero 3D emojis, zero bare `--`."""
    out = str(text or "")
    if not out:
        return out
    out = _RAW_REGIME_RE.sub(lambda m: regime_zh(m.group(1)), out)
    out = _EMOJI_3D_RE.sub("", out)
    out = _BARE_DASH_RE.sub(fallback_dash, out)
    return out


def _fmt_num(
    val: Any,
    digits: int = 1,
    suffix: str = "",
    signed: bool = False,
    *,
    missing: str = "暂无",
) -> str:
    num = _f(val)
    if num is None:
        return missing
    fmt = f"{num:+.{digits}f}" if signed else f"{num:.{digits}f}"
    return f"{fmt}{suffix}"


def _fmt_wan_smart(wan_val: Any, *, signed: bool = False, missing: str = "暂无") -> str:
    """Format 万元 values cleanly: >= 10,000 万 -> 亿元."""
    num = _f(wan_val)
    if num is None:
        return missing
    if abs(num) >= 10_000.0:
        yi = num / 10_000.0
        return f"{yi:+.2f} 亿" if signed else f"{yi:.2f} 亿"
    return f"{num:+,.0f} 万" if signed else f"{num:,.0f} 万"


def _fmt_yi_smart(yi_val: Any, *, signed: bool = False, missing: str = "暂无") -> str:
    """Format 亿元 values cleanly: >= 10,000 亿 -> 万亿."""
    num = _f(yi_val)
    if num is None:
        return missing
    if abs(num) >= 10_000.0:
        wy = num / 10_000.0
        return f"{wy:+.2f} 万亿" if signed else f"{wy:.2f} 万亿"
    return f"{num:+.1f} 亿" if signed else f"{num:,.1f} 亿"


def _fmt_pct_colored(
    val: Any,
    digits: int = 2,
    *,
    invert: bool = False,
    missing: str = "暂无",
) -> str:
    """A-share convention: red for gain, green for drop; zero after rounding renders grey."""
    num = _f(val)
    if num is None:
        return f"<font color='grey'>{missing}</font>"
    rounded = round(num, digits)
    if abs(rounded) < 1e-9:
        return f"<font color='grey'>{0.0:.{digits}f}%</font>"
    text = f"{rounded:+.{digits}f}%"
    is_up = rounded > 0
    if invert:
        is_up = not is_up
    color = "red" if is_up else "green"
    return f"<font color='{color}'>{text}</font>"


def _fmt_bp_colored(val: Any, *, missing: str = "暂无") -> str:
    """Format bond yield delta in basis points (bp)."""
    num = _f(val)
    if num is None:
        return f"<font color='grey'>{missing}</font>"
    text = f"{num:+.1f}bp"
    if abs(num) < 1e-9:
        return f"<font color='grey'>{text}</font>"
    color = "red" if num > 0 else "green"
    return f"<font color='{color}'>{text}</font>"


def _fmt_delta(val: Any, digits: int = 1, suffix: str = "") -> str:
    num = _f(val)
    if num is None:
        return ""
    if abs(num) < 1e-9:
        return " <font color='grey'>持平</font>"
    color = "red" if num > 0 else "green"
    return f" <font color='{color}'>{num:+.{digits}f}{suffix}</font>"


def _kpi_hero(val_text: str, color: str) -> str:
    """Render a semantically colored bold hero KPI value."""
    clr = str(color or "").strip()
    if clr and clr not in {"default", "black", "white"}:
        return f"<font color='{clr}'>**{val_text}**</font>"
    return f"**{val_text}**"


def _insight_md(text: str) -> dict[str, Any]:
    """Render a crisp single-line penetration takeaway (`↳ ...`) under a data block."""
    return _md(f"<font color='blue'>**↳**</font> {text}")


def _soil_band(score: float | None) -> tuple[str, str]:
    if score is None:
        return "待更新", "grey"
    if score >= 70:
        return "强势多头", "red"
    if score >= 55:
        return "温和偏多", "red"
    if score >= 40:
        return "震荡中性", "blue"
    if score >= 28:
        return "偏弱震荡", "orange"
    return "弱势防御", "green"


def _fan_band(speed: float | None) -> tuple[str, str]:
    if speed is None:
        return "待更新", "grey"
    if speed >= 75:
        return "极快·禁追高", "red"
    if speed >= 60:
        return "偏快·少追高", "orange"
    if speed >= 40:
        return "良性轮动", "blue"
    return "主线聚焦", "green"


def _bubble_band(temp: float | None) -> tuple[str, str]:
    if temp is None:
        return "待更新", "grey"
    if temp >= 85:
        return "过热锁仓", "red"
    if temp >= 70:
        return "偏热警惕", "orange"
    if temp >= 40:
        return "中性健康", "blue"
    return "低位安全", "blue"


def _turnover_band(
    est_amt_bn: float | None,
    vol_vs_yest: float | None,
    *,
    is_base_vol: bool = False,
    is_full: bool = False,
) -> tuple[str, str]:
    """Return `(label, color)` for market turnover KPI (amount in 亿元)."""
    if vol_vs_yest is not None:
        if vol_vs_yest >= 15:
            return f"放量 {vol_vs_yest:+.0f}%", "red"
        if vol_vs_yest >= 5:
            return f"温放 {vol_vs_yest:+.0f}%", "red"
        if vol_vs_yest <= -15:
            return f"缩量 {vol_vs_yest:+.0f}%", "green"
        if vol_vs_yest <= -5:
            return f"微缩 {vol_vs_yest:+.0f}%", "green"
        return f"平量 {vol_vs_yest:+.0f}%", "blue"
    if est_amt_bn is None:
        return "待开盘", "grey"
    prefix = "基线" if is_base_vol else ("全天" if is_full else "预估")
    if est_amt_bn >= 22000.0:
        return f"{prefix}巨量", "orange"
    if est_amt_bn >= 15000.0:
        return f"{prefix}活跃", "red"
    if est_amt_bn >= 10000.0:
        return f"{prefix}温和", "blue"
    return f"{prefix}缩量", "green"


def _limit_heat_band(lu: Any, ld: Any) -> tuple[str, str, str]:
    """Return `(hero_lark_md, label, color)` with red limit-up / green limit-down."""
    if lu is None:
        return _kpi_hero("待统计", "grey"), "短线温度", "grey"
    lu_i = int(lu)
    ld_i = int(ld or 0)
    hero_md = f"<font color='red'>**{lu_i}**</font> <font color='grey'>/</font> <font color='green'>**{ld_i}**</font>"
    if ld_i >= 25:
        return hero_md, "亏钱扩散", "orange"
    if ld_i >= 15:
        return hero_md, "分化加剧", "orange"
    if lu_i >= 70 and ld_i < 10:
        return hero_md, "短线亢奋", "red"
    if lu_i >= 45 and ld_i < 12:
        return hero_md, "情绪活跃", "red"
    if lu_i < 25:
        return hero_md, "短线冰点", "green"
    return hero_md, "情绪温和", "blue"


_DEFENSIVE_SW1: frozenset[str] = frozenset(
    {"银行", "煤炭", "石油石化", "公用事业", "交通运输", "食品饮料", "家用电器", "电力"}
)
_GROWTH_SW1: frozenset[str] = frozenset(
    {"电子", "计算机", "通信", "传媒", "电力设备", "国防军工", "汽车", "机械设备", "医药生物"}
)
_CYCLICAL_SW1: frozenset[str] = frozenset(
    {"有色金属", "钢铁", "基础化工", "建筑材料", "建筑装饰", "房地产", "非银金融"}
)


def _analyze_overnight_markets(overnight: list[dict[str, Any]]) -> str:
    """Synthesize a crisp 1-line overnight risk-appetite takeaway from real cross-asset quotes."""
    if not overnight:
        return ""
    by_tag: dict[str, float] = {}
    for item in overnight:
        nm = str(item.get("name") or item.get("symbol") or "")
        pct = _f(item.get("pct_chg"))
        if pct is None:
            continue
        if "A50" in nm:
            by_tag["a50"] = pct
        elif "金龙" in nm or "HXC" in nm:
            by_tag["hxc"] = pct
        elif "标普" in nm:
            by_tag["spx"] = pct
        elif "纳斯达克" in nm and "金龙" not in nm:
            by_tag["ndx"] = pct
        elif "人民币" in nm or "CNH" in nm:
            by_tag["cnh"] = pct
        elif "黄金" in nm:
            by_tag["gold"] = pct
        elif "原油" in nm:
            by_tag["oil"] = pct

    cn_vals = [by_tag[k] for k in ("a50", "hxc") if k in by_tag]
    us_vals = [by_tag[k] for k in ("spx", "ndx") if k in by_tag]
    cn_avg = (sum(cn_vals) / len(cn_vals)) if cn_vals else None
    us_avg = (sum(us_vals) / len(us_vals)) if us_vals else None
    tone_val = cn_avg if cn_avg is not None else us_avg
    if tone_val is None:
        return ""

    if tone_val >= 0.6:
        tone = "外围偏暖"
        tail = "利好早盘情绪修复"
    elif tone_val >= 0.1:
        tone = "外围微暖"
        tail = "早盘无外部拖累"
    elif tone_val <= -0.6:
        tone = "外围承压"
        tail = "早盘谨防低开分歧"
    elif tone_val <= -0.1:
        tone = "外围微弱"
        tail = "开盘关注承接力度"
    else:
        tone = "外围平稳"
        tail = "盘面回归内生节奏"

    drivers: list[str] = []
    if "a50" in by_tag and "hxc" in by_tag:
        if by_tag["a50"] > 0 and by_tag["hxc"] > 0:
            drivers.append("A50 与金龙同步收红")
        elif by_tag["a50"] < 0 and by_tag["hxc"] < 0:
            drivers.append("A50 与金龙双双走弱")
        else:
            drivers.append(f"A50 {by_tag['a50']:+.1f}%/金龙 {by_tag['hxc']:+.1f}% 分化")
    elif "a50" in by_tag:
        drivers.append(f"A50 {'收红' if by_tag['a50'] >= 0 else '回落'} {by_tag['a50']:+.1f}%")
    elif us_avg is not None:
        drivers.append(f"美股{'走强' if us_avg >= 0 else '承压'}")

    if "cnh" in by_tag:
        if by_tag["cnh"] <= -0.15:
            drivers.append("离岸汇率走强")
        elif by_tag["cnh"] >= 0.25:
            drivers.append("离岸汇率承压")
        else:
            drivers.append("离岸汇率企稳")
    elif "gold" in by_tag and abs(by_tag["gold"]) >= 0.8:
        drivers.append("黄金走强显避险" if by_tag["gold"] > 0 else "黄金回落")

    body = "、".join(drivers[:2])
    return f"{tone}：{body}，{tail}" if body else f"{tone}，{tail}"


def _analyze_broad_indices(indices: list[dict[str, Any]]) -> str:
    """Synthesize a crisp 1-line style-scissor + HK-linkage takeaway for broad indices."""
    if not indices:
        return ""
    pct_by_name = {
        str(x.get("name") or ""): _f(x.get("pct_chg"))
        for x in indices
        if _f(x.get("pct_chg")) is not None
    }
    sh = pct_by_name.get("上证指数")
    sz = pct_by_name.get("深证成指")
    cyb = pct_by_name.get("创业板指")
    star = pct_by_name.get("科创综指")
    hsi = pct_by_name.get("恒生指数")
    hstech = pct_by_name.get("恒生科技")
    a_vals = [v for v in (sh, sz, cyb, star) if v is not None]
    g_vals = [v for v in (cyb, star) if v is not None]
    g_avg = (sum(g_vals) / len(g_vals)) if g_vals else None
    hk_vals = [v for v in (hsi, hstech) if v is not None]
    hk_avg = (sum(hk_vals) / len(hk_vals)) if hk_vals else None

    if sh is not None and cyb is not None and sh >= 0 and cyb <= -0.5:
        spread = sh - cyb
        core = f"权重护盘、成长杀跌（上证强于创业板 {spread:.1f}pp）"
    elif sh is not None and cyb is not None and cyb >= 0.5 and (cyb - sh) >= 0.5:
        spread = cyb - sh
        core = f"成长领涨进攻（创业板强于上证 {spread:.1f}pp）"
    elif a_vals and all(v > 0.2 for v in a_vals):
        core = "A股宽基普涨修复，做多情绪一致"
    elif a_vals and all(v < -0.2 for v in a_vals):
        core = "A股宽基普跌承压，防御为主"
    elif a_vals:
        core = "宽基窄幅震荡分化，方向待量能确认"
    else:
        return ""

    hk_note = ""
    if hk_avg is not None:
        hk_lead = "恒科领涨" if (hstech is not None and hstech >= 1.0) else "港股"
        if (
            (hk_avg >= 0.25 or (hsi is not None and hsi >= 0.5))
            and g_avg is not None
            and g_avg <= -0.3
        ):
            hk_note = f"；{hk_lead}独立走强修复"
        elif hk_avg >= 0.8 and a_vals and sum(a_vals) > 0:
            hk_note = "；港A共振走强"
        elif hk_avg <= -0.8:
            hk_note = "；港股同步承压拖累风偏"
    return f"{core}{hk_note}"


def _analyze_sector_rotation(
    top_sec: list[dict[str, Any]],
    bot_sec: list[dict[str, Any]],
) -> tuple[str, dict[str, Any]]:
    """Analyze SW1 rotation style + 1D vs 5D divergence (`高位回吐` vs `延续阴跌`)."""
    top_names = [str(x.get("name") or "") for x in (top_sec or []) if x.get("name")]
    bot_names = [str(x.get("name") or "") for x in (bot_sec or []) if x.get("name")]
    if not top_names and not bot_names:
        return "", {}

    def_cnt = sum(1 for n in top_names[:5] if n in _DEFENSIVE_SW1)
    gro_cnt = sum(1 for n in top_names[:5] if n in _GROWTH_SW1)
    cyc_cnt = sum(1 for n in top_names[:5] if n in _CYCLICAL_SW1)

    if def_cnt >= 3:
        style_tag = "defensive"
        lead_txt = "高股息防御领涨，资金避险切换"
    elif gro_cnt >= 3:
        style_tag = "growth"
        lead_txt = "科技成长领涨，风险偏好抬升"
    elif cyc_cnt >= 3:
        style_tag = "cyclical"
        lead_txt = "顺周期领涨，博弈政策与涨价"
    else:
        style_tag = "mixed"
        lead_txt = "领涨风格偏分散，电风扇轮动特征明显"

    profit_taking: list[str] = []
    persistent_weak: list[str] = []
    for item in (bot_sec or [])[:5]:
        nm = str(item.get("name") or "")
        r5 = _f(item.get("ret5_pct"))
        if not nm or r5 is None:
            continue
        if r5 > 0.5:
            profit_taking.append(nm)
        elif r5 <= -1.5:
            persistent_weak.append(nm)

    oversold_bounce: list[str] = []
    for item in (top_sec or [])[:5]:
        nm = str(item.get("name") or "")
        r5 = _f(item.get("ret5_pct"))
        if nm and r5 is not None and r5 <= -1.5:
            oversold_bounce.append(nm)

    details: list[str] = []
    if profit_taking:
        details.append(f"{'、'.join(profit_taking[:2])}属高位回吐（5日仍红）")
    if persistent_weak:
        details.append(f"{'、'.join(persistent_weak[:2])}延续阴跌")
    elif oversold_bounce:
        details.append(f"{'、'.join(oversold_bounce[:2])}属超跌反抽")

    summary = f"{lead_txt}；{'，'.join(details)}" if details else lead_txt
    return summary, {
        "style_tag": style_tag,
        "top_names": top_names,
        "bot_names": bot_names,
        "profit_taking": profit_taking,
        "persistent_weak": persistent_weak,
        "oversold_bounce": oversold_bounce,
    }


def _analyze_hot_themes(hot_themes: list[dict[str, Any]] | None) -> str:
    """Synthesize a crisp 1-line concentration takeaway under Top 5 hot limit-up themes."""
    items = [x for x in (hot_themes or [])[:5] if isinstance(x, dict) and x.get("theme")]
    if not items:
        return ""
    top_names = [str(x["theme"]) for x in items[:2]]
    top_lu = sum(int(x.get("limit_up") or 0) for x in items[:2])
    total_lu = sum(int(x.get("limit_up") or 0) for x in items)
    if len(top_names) >= 2:
        focus = f"涨停主线聚焦{top_names[0]}与{top_names[1]}（前二合计 {top_lu} 板）"
    else:
        focus = f"涨停主线聚焦{top_names[0]}（{top_lu} 板）"
    if top_lu >= 10 and total_lu > 0 and (top_lu / total_lu) >= 0.55:
        tail = "主线辨识度高，聚焦核心前排"
    else:
        tail = "题材热点偏分散，只看前排承接不追后排"
    return f"{focus}，{tail}"


def _analyze_capital_flow(capital_flow: dict[str, Any] | None) -> str:
    """Synthesize a crisp 1-line capital-flow takeaway (margin + LHB + ETF volume)."""
    cf = capital_flow or {}
    margin = cf.get("margin") or {}
    lhb = cf.get("lhb") or {}
    etf_flow = cf.get("etf_flow") or {}

    parts: list[str] = []
    if margin.get("available"):
        m_chg = _f(margin.get("change_bn"))
        if m_chg is not None:
            m_dir = "稳增" if m_chg >= 5.0 else ("回落" if m_chg <= -5.0 else "平稳")
            parts.append(f"两融{m_dir} {_fmt_yi_smart(m_chg, signed=True)}")
    if lhb.get("available"):
        l_net = _f(lhb.get("net_buy_total_mn"))
        top_buys = lhb.get("top_net_buy") or []
        inst_cnt = sum(1 for x in top_buys[:5] if "机构" in str(x.get("tag") or ""))
        if l_net is not None:
            inst_note = f"（前五含 {inst_cnt} 席机构）" if inst_cnt > 0 else ""
            l_dir = "净买" if l_net >= 0 else "净卖"
            parts.append(f"龙虎榜{l_dir} {_fmt_wan_smart(l_net, signed=True)}{inst_note}")
    if etf_flow.get("available"):
        in_list = etf_flow.get("top_inflow") or []
        out_list = etf_flow.get("top_outflow") or []
        if in_list and not out_list:
            parts.append("核心宽基ETF放量流入")
        elif in_list and out_list:
            parts.append("宽基ETF资金有进有出、调仓分化")
        elif out_list:
            parts.append("宽基ETF呈放量流出")
    return "，".join(parts) if parts else ""


def _analyze_strategy_candidates(candidates: list[dict[str, Any]] | None) -> str:
    """Synthesize a crisp 1-line style & risk/reward takeaway under Top 5 strategy candidates."""
    items = [x for x in (candidates or [])[:5] if isinstance(x, dict)]
    if not items:
        return ""
    _strategy_short = {
        "低波价值红利": "低波红利",
        "右侧高弹性": "右侧弹性",
        "景气成长精选": "景气成长",
        "动量精选": "动量精选",
        "策略精选": "策略精选",
    }
    counts: dict[str, int] = {}
    max_rr: float | None = None
    max_score: float | None = None
    for x in items:
        raw_st = str(
            x.get("strategy_tag") or x.get("strategy_label") or x.get("strategy") or "策略精选"
        ).strip()
        st = _strategy_short.get(raw_st, raw_st[:4])
        counts[st] = counts.get(st, 0) + 1
        rr = _f(x.get("rr_ratio"))
        if rr is not None and (max_rr is None or rr > max_rr):
            max_rr = rr
        sc = _f(x.get("resonance_score"))
        if sc is not None and (max_score is None or sc > max_score):
            max_score = sc
    ordered = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    if len(ordered) >= 2:
        mix_txt = (
            f"{ordered[0][0]}占优（{ordered[0][1]}只）辅以{ordered[1][0]}（{ordered[1][1]}只）"
        )
    else:
        mix_txt = f"全数聚焦{ordered[0][0]}（{ordered[0][1]}只）"
    if max_rr is not None and max_rr > 0:
        metric_txt = f"，最高盈亏比 {max_rr:.1f}:1"
    elif max_score is not None:
        metric_txt = f"，最高共振分 {round(max_score)}"
    else:
        metric_txt = ""
    return f"{mix_txt}{metric_txt}，优先回踩低吸不追高"


def _crowd_badge(val: Any) -> str:
    num = _f(val)
    if num is None:
        return "<font color='grey'>拥挤度待更新</font>"
    if num <= -1.2:
        return "<font color='green'>极低拥挤</font>"
    if num <= -0.3:
        return "<font color='green'>拥挤偏低</font>"
    if num < 0.8:
        return "<font color='grey'>拥挤中性</font>"
    return "<font color='orange'>拥挤偏热</font>"


def _style_rating(score: Any) -> str:
    num = _f(score)
    if num is None:
        return "关注"
    if num >= 3.0:
        return "<font color='red'>**强偏多**</font>"
    if num >= 2.0:
        return "<font color='red'>偏多</font>"
    return "关注"


# ---------------------------------------------------------------------------
# Card 2.0 Layout Primitives
# ---------------------------------------------------------------------------


def _md(content: str) -> dict[str, Any]:
    return {"tag": "markdown", "content": _sanitize_text(content)}


def _hr() -> dict[str, Any]:
    return {"tag": "hr"}


def _section_title(title: str, note: str = "") -> dict[str, Any]:
    suffix = f"  <font color='grey'>{_sanitize_text(note)}</font>" if note else ""
    return _md(f"**{_sanitize_text(title)}**{suffix}")


def _col(elements: list[dict[str, Any]], weight: int = 1) -> dict[str, Any]:
    return {
        "tag": "column",
        "width": "weighted",
        "weight": weight,
        "vertical_align": "top",
        "elements": elements,
    }


def _column_set(
    columns: list[dict[str, Any]],
    *,
    background_style: str = "default",
    flex_mode: str = "bisect",
) -> dict[str, Any]:
    return {
        "tag": "column_set",
        "flex_mode": flex_mode,
        "background_style": background_style,
        "horizontal_spacing": "small",
        "columns": columns,
    }


def _kpi_grid_2x2(
    cells: list[str],
    *,
    background_style: str = "grey",
) -> list[dict[str, Any]]:
    """Mobile-first symmetric 2x2 grid (two 2-column rows) preventing 3-col 2+1 iPhone wrap."""
    padded = list(cells[:4])
    while len(padded) < 4:
        padded.append("<font color='grey'>指标</font>\n**暂无**")
    return [
        _column_set(
            [_col([_md(padded[0])]), _col([_md(padded[1])])],
            background_style=background_style,
            flex_mode="bisect",
        ),
        _column_set(
            [_col([_md(padded[2])]), _col([_md(padded[3])])],
            background_style=background_style,
            flex_mode="bisect",
        ),
    ]


def _button(
    label: str,
    *,
    callback_value: dict[str, Any] | None = None,
    open_url: str | None = None,
    btn_type: str = "default",
    size: str = "small",
    weight: int = 1,
) -> dict[str, Any]:
    behaviors: list[dict[str, Any]] = []
    if open_url:
        behaviors.append({"type": "open_url", "default_url": open_url})
    elif callback_value is not None:
        behaviors.append({"type": "callback", "value": callback_value})
    return _col(
        [
            {
                "tag": "button",
                "text": {"tag": "plain_text", "content": _sanitize_text(label)[:20]},
                "type": btn_type,
                "size": size,
                "width": "fill",
                "behaviors": behaviors,
            }
        ],
        weight=weight,
    )


def _button_rows(
    buttons: list[dict[str, Any]],
    *,
    max_per_row: int = MAX_BUTTONS_PER_ROW,
    balanced_four: bool = True,
) -> list[dict[str, Any]]:
    """Arrange button columns strictly obeying <= 3 buttons/row (4 buttons -> 2x2)."""
    if not buttons:
        return []
    cap = max(1, min(int(max_per_row), MAX_BUTTONS_PER_ROW))
    chunks: list[list[dict[str, Any]]] = []
    if len(buttons) == 4 and balanced_four:
        chunks = [buttons[:2], buttons[2:4]]
    else:
        for i in range(0, len(buttons), cap):
            chunks.append(buttons[i : i + cap])
    return [_column_set(row, background_style="default", flex_mode="bisect") for row in chunks]


def _table(
    columns: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    *,
    page_size: int = 10,
    row_height: str = "low",
) -> dict[str, Any]:
    safe_height = row_height if row_height in VALID_ROW_HEIGHTS else "low"
    clean_rows: list[dict[str, Any]] = []
    for row in rows:
        clean_rows.append(
            {k: _sanitize_text(str(v)) if isinstance(v, str) else v for k, v in row.items()}
        )
    return {
        "tag": "table",
        "page_size": max(1, min(int(page_size), 20)),
        "row_height": safe_height,
        "header_style": {
            "text_align": "left",
            "text_size": "notation",
            "background_style": "grey",
            "text_color": "grey",
            "bold": True,
            "lines": 1,
        },
        "columns": columns,
        "rows": clean_rows,
    }


def _collapsible(
    title: str,
    elements: list[dict[str, Any]],
    *,
    expanded: bool = False,
) -> dict[str, Any]:
    return {
        "tag": "collapsible_panel",
        "expanded": bool(expanded),
        "background_color": "grey",
        "header": {
            "title": {"tag": "plain_text", "content": _sanitize_text(title)},
            "vertical_align": "center",
            "icon": {
                "tag": "standard_icon",
                "token": "down-small-ccm_outlined",
                "size": "16px 16px",
            },
            "icon_position": "right",
            "icon_expanded_angle": -180,
        },
        "border": {"color": "grey", "corner_radius": "6px"},
        "vertical_spacing": "8px",
        "padding": "8px 12px 8px 12px",
        "elements": elements,
    }


def _footer_actions(
    cockpit_url: str,
    note: str,
    *,
    refresh_tier: str = "",
    refresh_symbol: str = "",
    extra_buttons: list[dict[str, Any]] | None = None,
    include_positions_btn: bool = True,
    include_watchlist_btn: bool = True,
) -> list[dict[str, Any]]:
    """Compact footer note + symmetrical 1-row native Feishu action buttons (no web cockpit URL)."""
    del cockpit_url  # Retained in signature for backward compatibility; web URL button removed.
    els: list[dict[str, Any]] = [
        _hr(),
        _md(f"<font color='grey'>{_sanitize_text(note)}</font>"),
    ]
    btns: list[dict[str, Any]] = []
    if extra_buttons is not None:
        btns.extend(extra_buttons)
    elif refresh_tier or refresh_symbol:
        refresh_label = "刷新诊断" if refresh_symbol else "刷新简报"
        refresh_payload = (
            {"rwb_action": "stock", "symbol": refresh_symbol}
            if refresh_symbol
            else {"rwb_action": "refresh_brief", "tier": refresh_tier}
        )
        btns.append(_button(refresh_label, callback_value=refresh_payload, size="small", weight=1))
        if include_positions_btn:
            btns.append(
                _button(
                    "持仓账本",
                    callback_value={"rwb_action": "positions"},
                    size="small",
                    weight=1,
                )
            )
        if include_watchlist_btn:
            btns.append(
                _button(
                    "自选雷达",
                    callback_value={"rwb_action": "watch"},
                    size="small",
                    weight=1,
                )
            )
    if btns:
        if len(btns) <= MAX_BUTTONS_PER_ROW:
            els.append(_column_set(btns, background_style="default", flex_mode="none"))
        else:
            els.extend(_button_rows(btns, max_per_row=MAX_BUTTONS_PER_ROW))
    return els


# ---------------------------------------------------------------------------
# Card Shell, Limit Enforcement & Automated Compliance Validator
# ---------------------------------------------------------------------------


def _card_shell(
    *,
    title: str,
    subtitle: str,
    template: str,
    tags: list[tuple[str, str]],
    elements: list[dict[str, Any]],
) -> dict[str, Any]:
    header: dict[str, Any] = {
        "template": template,
        "title": {"tag": "plain_text", "content": _sanitize_text(title)},
        "subtitle": {"tag": "plain_text", "content": _sanitize_text(subtitle)},
    }
    if tags:
        header["text_tag_list"] = [
            {
                "tag": "text_tag",
                "text": {"tag": "plain_text", "content": _sanitize_text(label)[:18]},
                "color": color,
            }
            for label, color in tags[:3]
        ]
    card: dict[str, Any] = {
        "schema": "2.0",
        "config": {
            "update_multi": True,
            "wide_screen_mode": True,
        },
        "header": header,
        "body": {
            "direction": "vertical",
            "padding": "12px 14px 12px 14px",
            "vertical_spacing": "10px",
            "elements": elements,
        },
    }
    return _enforce_card_limits(card)


def _count_tables(node: Any) -> int:
    if isinstance(node, dict):
        cnt = 1 if node.get("tag") == "table" else 0
        for v in node.values():
            cnt += _count_tables(v)
        return cnt
    if isinstance(node, list):
        return sum(_count_tables(x) for x in node)
    return 0


def _enforce_card_limits(card: dict[str, Any]) -> dict[str, Any]:
    encoded = json.dumps(card, ensure_ascii=False).encode("utf-8")
    if len(encoded) <= MAX_CARD_UTF8_BYTES:
        return card
    elements = list((card.get("body") or {}).get("elements") or [])
    for idx in range(len(elements) - 1, -1, -1):
        if elements[idx].get("tag") == "collapsible_panel":
            elements[idx] = _md(
                "<font color='grey'>（部分折叠明细因飞书卡片容量限制已精简，完整版见 WorkDisk Markdown 归档）</font>"
            )
            card["body"]["elements"] = elements
            if len(json.dumps(card, ensure_ascii=False).encode("utf-8")) <= MAX_CARD_UTF8_BYTES:
                return card
    for idx in range(len(elements) - 1, -1, -1):
        if elements[idx].get("tag") == "chart":
            elements.pop(idx)
            card["body"]["elements"] = elements
            if len(json.dumps(card, ensure_ascii=False).encode("utf-8")) <= MAX_CARD_UTF8_BYTES:
                return card
    return card


def _collect_visible_strings(node: Any, out: list[str]) -> None:
    """Collect user-visible text strings from a Feishu Card 2.0 payload."""
    if isinstance(node, dict):
        tag = node.get("tag")
        if tag == "markdown":
            out.append(str(node.get("content") or ""))
            return
        if tag == "plain_text":
            out.append(str(node.get("content") or ""))
            return
        if tag == "table":
            for col in node.get("columns") or []:
                if isinstance(col, dict) and col.get("display_name"):
                    out.append(str(col["display_name"]))
            for row in node.get("rows") or []:
                if isinstance(row, dict):
                    for v in row.values():
                        if isinstance(v, str):
                            out.append(v)
            return
        for k, v in node.items():
            if k in {"behaviors", "value", "default_url", "chart_spec"}:
                continue
            _collect_visible_strings(v, out)
    elif isinstance(node, list):
        for item in node:
            _collect_visible_strings(item, out)


def _inspect_layout_constraints(
    node: Any,
    *,
    invalid_row_heights: list[str],
    max_btns_holder: list[int],
) -> None:
    if isinstance(node, dict):
        tag = node.get("tag")
        if tag == "table":
            rh = str(node.get("row_height") or "low")
            if rh not in VALID_ROW_HEIGHTS:
                invalid_row_heights.append(rh)
        elif tag == "column_set":
            cols = node.get("columns") or []
            btn_cnt = 0
            for c in cols:
                if isinstance(c, dict):
                    for el in c.get("elements") or []:
                        if isinstance(el, dict) and el.get("tag") == "button":
                            btn_cnt += 1
            max_btns_holder[0] = max(max_btns_holder[0], btn_cnt)
        for v in node.values():
            _inspect_layout_constraints(
                v, invalid_row_heights=invalid_row_heights, max_btns_holder=max_btns_holder
            )
    elif isinstance(node, list):
        for item in node:
            _inspect_layout_constraints(
                item, invalid_row_heights=invalid_row_heights, max_btns_holder=max_btns_holder
            )


def validate_feishu_card_payload(card: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    if card.get("schema") != "2.0":
        errors.append("schema_not_2_0")
    if not isinstance(card.get("header"), dict):
        errors.append("missing_header")
    body = card.get("body")
    if not isinstance(body, dict) or not isinstance(body.get("elements"), list):
        errors.append("missing_body_elements")
    table_count = _count_tables(card)
    if table_count > MAX_TABLES_PER_CARD:
        errors.append(f"too_many_tables:{table_count}>{MAX_TABLES_PER_CARD}")
    byte_len = len(json.dumps(card, ensure_ascii=False).encode("utf-8"))
    if byte_len > MAX_CARD_UTF8_BYTES:
        errors.append(f"card_too_large:{byte_len}>{MAX_CARD_UTF8_BYTES}")

    invalid_heights: list[str] = []
    max_btns = [0]
    _inspect_layout_constraints(card, invalid_row_heights=invalid_heights, max_btns_holder=max_btns)
    if isinstance(body, dict) and isinstance(body.get("elements"), list):
        for el in body["elements"]:
            if (
                isinstance(el, dict)
                and el.get("tag") == "collapsible_panel"
                and _count_tables(el) > 0
            ):
                errors.append("table_inside_collapsible_panel")
    if invalid_heights:
        errors.append(f"invalid_row_height:{','.join(invalid_heights)}")
    if max_btns[0] > MAX_BUTTONS_PER_ROW:
        errors.append(f"too_many_buttons_in_row:{max_btns[0]}>{MAX_BUTTONS_PER_ROW}")

    visible_texts: list[str] = []
    _collect_visible_strings(card, visible_texts)
    joined_visible = "\n".join(visible_texts)
    if _BARE_DASH_RE.search(joined_visible):
        errors.append("bare_dash_placeholder_found")
    if _RAW_REGIME_RE.search(joined_visible):
        errors.append("raw_english_regime_enum_found")
    if _EMOJI_3D_RE.search(joined_visible):
        errors.append("emoji_3d_found")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "table_count": table_count,
        "utf8_bytes": byte_len,
        "max_buttons_in_row": max_btns[0],
    }


def extract_card_fallback_text(card: dict[str, Any]) -> str:
    lines: list[str] = []
    hdr = card.get("header") or {}
    t = ((hdr.get("title") or {}).get("content") or "").strip()
    sub = ((hdr.get("subtitle") or {}).get("content") or "").strip()
    if t:
        lines.append(t)
    if sub:
        lines.append(sub)

    def _walk(node: Any) -> None:
        if isinstance(node, dict):
            tag = node.get("tag")
            if tag == "markdown":
                txt = str(node.get("content") or "").strip()
                if txt:
                    lines.append(txt)
                return
            if tag == "table":
                cols = node.get("columns") or []
                for row in (node.get("rows") or [])[:8]:
                    parts = [str(row.get(c["name"], "暂无")) for c in cols]
                    lines.append(" | ".join(parts))
                return
            if tag == "collapsible_panel":
                ptitle = ((node.get("header") or {}).get("title") or {}).get("content")
                if ptitle:
                    lines.append(f"[{ptitle}]")
                _walk(node.get("elements") or [])
                return
            for v in node.values():
                _walk(v)
        elif isinstance(node, list):
            for x in node:
                _walk(x)

    _walk((card.get("body") or {}).get("elements") or [])
    return "\n".join(lines)[:3800]
