"""Feishu Interactive Card JSON 2.0 builders for Research Workbench (V4 Executive Edition).

Design principles (solidified in `CARD_THEME`):
- 5-tier unified semantic color tokens across headers, tags, fonts, and VCharts:
  strong_red (#EF4444) / warn_amber (#F59E0B) / neutral_cyan (#38BDF8) /
  weak_slate (#64748B) / veto_crimson (#DC2626).
- Mobile-first symmetric 2x2 KPI & price-ladder grids (zero 3-col iPhone wrapping).
- Zero inline code backticks, zero bare `--` placeholders, zero raw English regime
  enums, zero 3D emojis.
- VChart standards: `lineWidth: 0` on data labels, deterministic red-up / green-down
  bar color mapping, 4:3 polygonal radar charts.
- Strictly pure-stdlib, enforcing Feishu Card 2.0 limits:
  <= 26,000 UTF-8 bytes, <= 5 tables, row_height in {"low", "middle"}, <= 3 buttons/row.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
from datetime import date, datetime, timedelta, timezone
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
# VChart Builders (all enforce lineWidth: 0 & deterministic red-up/green-down)
# ---------------------------------------------------------------------------


def _analyze_soil_trend_20d(values: list[dict[str, Any]]) -> str:
    """Deterministic 1-line 20D trend takeaway aligned with 28/40/55 regime thresholds."""
    scores = [float(v["score"]) for v in values]
    first_val, last_val = scores[0], scores[-1]
    hi_val, lo_val = max(scores), min(scores)
    diff_20d = last_val - first_val
    recent = scores[-5:] if len(scores) >= 5 else scores
    recent_delta = last_val - recent[0]
    recent_range = max(recent) - min(recent)

    if last_val >= 55.0:
        zone_msg = "站稳主升线 55 上方，多头趋势延续"
    elif last_val >= 40.0:
        if recent_delta >= 3.0:
            zone_msg = "突破震荡中轴 40 并向上试探主升区"
        elif recent_delta <= -3.0:
            zone_msg = "自高位回落至中轴 40 附近，留意承接"
        else:
            zone_msg = "在震荡中轴 40 上方稳步整固"
    elif last_val >= 28.0:
        if recent_range <= 4.5:
            zone_msg = "当前在震荡中轴 40 下方横盘蓄势"
        elif recent_delta >= 3.0:
            zone_msg = "自低位持续修复，逼近震荡中轴 40"
        elif recent_delta <= -3.0:
            zone_msg = "承压回落至防御区上方，控仓防回撤"
        else:
            zone_msg = "在防御线 28 与中轴 40 之间偏弱震荡"
    else:
        zone_msg = "仍处防御线 28 下方防御区，以债金防守为主"

    if diff_20d >= 3.0:
        return (
            f"近20日自 {first_val:.1f} 修复至 {last_val:.1f}"
            f"（高 {hi_val:.1f} / 低 {lo_val:.1f}），{zone_msg}"
        )
    if diff_20d <= -3.0:
        return (
            f"近20日自 {first_val:.1f} 回落至 {last_val:.1f}"
            f"（高 {hi_val:.1f} / 低 {lo_val:.1f}），{zone_msg}"
        )
    return f"近20日在 {lo_val:.1f}–{hi_val:.1f} 区间窄幅拉锯" f"（最新 {last_val:.1f}），{zone_msg}"


def _render_soil_trend_chart(soil_trend_20d: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Bloomberg-style smooth gradient area VChart for trailing 20D market trend score."""
    pts = [p for p in (soil_trend_20d or []) if p.get("date") and _f(p.get("score")) is not None]
    if len(pts) < 4:
        return []
    sliced = pts[-20:]
    values = [{"date": str(p["date"]), "score": round(float(p["score"]), 1)} for p in sliced]
    scores = [v["score"] for v in values]
    y_min = max(0, int((min(scores) - 5) // 10) * 10)
    y_max = min(100, max(60, int((max(scores) + 8) // 10 + 1) * 10))
    last_val = scores[-1]

    mark_lines: list[dict[str, Any]] = []
    if y_min < 28 < y_max:
        mark_lines.append(
            {
                "y": 28,
                "startSymbol": {"visible": False},
                "endSymbol": {"visible": False},
                "label": {
                    "text": "防御线 28",
                    "position": "insideEndTop",
                    "style": {"fill": "#F59E0B", "fontSize": 10, "lineWidth": 0},
                    "labelBackground": {"visible": False},
                },
                "line": {
                    "style": {
                        "stroke": "#F59E0B",
                        "lineDash": [4, 4],
                        "lineWidth": 1,
                        "strokeOpacity": 0.65,
                    }
                },
            }
        )
    if y_min < 40 < y_max:
        mark_lines.append(
            {
                "y": 40,
                "startSymbol": {"visible": False},
                "endSymbol": {"visible": False},
                "label": {
                    "text": "震荡中轴 40",
                    "position": "insideEndTop",
                    "style": {"fill": "#94A3B8", "fontSize": 10, "lineWidth": 0},
                    "labelBackground": {"visible": False},
                },
                "line": {"style": {"stroke": "#94A3B8", "lineDash": [4, 4], "lineWidth": 1}},
            }
        )
    if y_min < 55 <= y_max:
        mark_lines.append(
            {
                "y": 55,
                "startSymbol": {"visible": False},
                "endSymbol": {"visible": False},
                "label": {
                    "text": "主升线 55",
                    "position": "insideEndTop",
                    "style": {"fill": "#EF4444", "fontSize": 10, "lineWidth": 0},
                    "labelBackground": {"visible": False},
                },
                "line": {
                    "style": {
                        "stroke": "#EF4444",
                        "lineDash": [4, 4],
                        "lineWidth": 1,
                        "strokeOpacity": 0.65,
                    }
                },
            }
        )

    # Key wave anchors: 20D high, 20D low, and latest point (guard edge clipping)
    n_pts = len(values)
    hi_val, lo_val = max(scores), min(scores)
    hi_idx = max(i for i, s in enumerate(scores) if s == hi_val)
    lo_idx = max(i for i, s in enumerate(scores) if s == lo_val)
    last_idx = n_pts - 1

    def _edge_offset_x(idx: int) -> int:
        if idx >= n_pts - 2:
            return -18
        if idx <= 1:
            return 16
        return 0

    mark_points: list[dict[str, Any]] = []
    if hi_val - lo_val >= 2.0:
        hi_pt = values[hi_idx]
        mark_points.append(
            {
                "coordinate": {"date": hi_pt["date"], "score": hi_pt["score"]},
                "itemLine": {"visible": False},
                "itemContent": {
                    "type": "text",
                    "offsetX": _edge_offset_x(hi_idx),
                    "offsetY": -12,
                    "autoRotate": False,
                    "text": {
                        "text": f"高 {hi_pt['score']:.1f}",
                        "style": {
                            "fill": "#F87171",
                            "fontSize": 10,
                            "fontWeight": "bold",
                            "lineWidth": 0,
                        },
                    },
                },
            }
        )
        lo_pt = values[lo_idx]
        mark_points.append(
            {
                "coordinate": {"date": lo_pt["date"], "score": lo_pt["score"]},
                "itemLine": {"visible": False},
                "itemContent": {
                    "type": "text",
                    "offsetX": _edge_offset_x(lo_idx),
                    "offsetY": 12 if lo_pt["score"] - y_min >= 4.0 else -12,
                    "autoRotate": False,
                    "text": {
                        "text": f"低 {lo_pt['score']:.1f}",
                        "style": {
                            "fill": "#F59E0B" if lo_pt["score"] < 28.0 else "#94A3B8",
                            "fontSize": 10,
                            "fontWeight": "bold",
                            "lineWidth": 0,
                        },
                    },
                },
            }
        )
    if last_idx not in {hi_idx, lo_idx} or hi_val - lo_val < 2.0:
        last_pt = values[last_idx]
        near_ref_below = any(0.0 <= ref - last_pt["score"] <= 5.5 for ref in (28.0, 40.0, 55.0))
        last_offset_y = 14 if (near_ref_below and last_pt["score"] - y_min >= 4.0) else -12
        mark_points.append(
            {
                "coordinate": {"date": last_pt["date"], "score": last_pt["score"]},
                "itemLine": {"visible": False},
                "itemContent": {
                    "type": "text",
                    "offsetX": -16,
                    "offsetY": last_offset_y,
                    "autoRotate": False,
                    "text": {
                        "text": f"{last_pt['score']:.1f}",
                        "style": {
                            "fill": "#38BDF8",
                            "fontSize": 10,
                            "fontWeight": "bold",
                            "lineWidth": 0,
                        },
                    },
                },
            }
        )

    return [
        {
            "tag": "chart",
            "aspect_ratio": CARD_THEME["chart"]["area_aspect_ratio"],
            "preview": False,
            "chart_spec": {
                "type": "area",
                "color": [CARD_THEME["semantic"]["neutral_cyan"]["hex"]],
                "padding": {"top": 12, "right": 16, "bottom": 8, "left": 8},
                "title": {
                    "visible": True,
                    "text": f"近 20 日大盘趋势走势（最新 {last_val:.1f}）",
                    "textStyle": {"fontSize": 13, "fontWeight": "normal"},
                },
                "data": {"values": values},
                "xField": "date",
                "yField": "score",
                "line": {"style": {"lineWidth": 2.0, "curveType": "monotone"}},
                "area": {
                    "style": {
                        "fill": {
                            "gradient": "linear",
                            "x0": 0,
                            "y0": 0,
                            "x1": 0,
                            "y1": 1,
                            "stops": [
                                {"offset": 0, "color": "rgba(56,189,248,0.28)"},
                                {"offset": 1, "color": "rgba(56,189,248,0.01)"},
                            ],
                        }
                    }
                },
                "point": {"visible": False},
                "label": {"visible": False, "style": {"lineWidth": 0}},
                "crosshair": {
                    "xField": {
                        "visible": True,
                        "line": {
                            "type": "line",
                            "style": {
                                "stroke": "#475569",
                                "lineDash": [3, 3],
                                "lineWidth": 1,
                            },
                        },
                    },
                    "yField": {"visible": False},
                },
                "markLine": mark_lines,
                "markPoint": mark_points,
                "axes": [
                    {
                        "orient": "left",
                        "min": y_min,
                        "max": y_max,
                        "domainLine": {"visible": False},
                        "tick": {"visible": False},
                        "grid": {
                            "visible": True,
                            "style": {"lineDash": [3, 3], "strokeOpacity": 0.18},
                        },
                        "label": {"style": {"fontSize": 10, "fill": "#94A3B8", "lineWidth": 0}},
                    },
                    {
                        "orient": "bottom",
                        "domainLine": {"visible": False},
                        "tick": {"visible": False},
                        "label": {
                            "autoRotate": False,
                            "autoHide": True,
                            "style": {"fontSize": 10, "fill": "#94A3B8", "lineWidth": 0},
                        },
                    },
                ],
            },
        },
        _insight_md(_analyze_soil_trend_20d(values)),
    ]


def _analyze_price_trend_60d(
    values: list[dict[str, Any]],
    *,
    ma20: float | None = None,
    ma60: float | None = None,
    is_yield: bool = False,
) -> str:
    """Deterministic 1-line trajectory takeaway below 60D native index/benchmark/sector chart."""
    closes = [float(v["close"]) for v in values]
    hi_v, lo_v, last_v = max(closes), min(closes), closes[-1]
    digits = 3 if is_yield else 2
    suffix = "%" if is_yield else ""
    if is_yield:
        diff_bp = (last_v - closes[0]) * 100.0
        if diff_bp <= -3.0:
            trend_s = f"区间下行 {diff_bp:+.1f}bp，利率走低利好债市走强"
        elif diff_bp >= 3.0:
            trend_s = f"区间上行 {diff_bp:+.1f}bp，债市短线承压"
        else:
            trend_s = "利率维持窄幅震荡格局"
        return f"区间高 {hi_v:.{digits}f}% / 低 {lo_v:.{digits}f}%（最新 {last_v:.{digits}f}%），{trend_s}"

    if ma20 is not None and ma60 is not None:
        if last_v >= ma20 and last_v >= ma60:
            pos_s = "站稳20日与60日双均线上方，中期多头结构保持"
        elif last_v < ma20 and last_v < ma60:
            pos_s = f"位于20日与60日均线下方，弱势探底待放量收复 {ma20:.{digits}f}"
        elif last_v >= ma60:
            pos_s = f"回踩20日线下方但守住60日牛熊线（{ma60:.{digits}f}），震荡整固"
        else:
            pos_s = f"站上20日线但受制于60日线（{ma60:.{digits}f}），反弹修复中"
    else:
        pct = ((last_v / closes[0]) - 1.0) * 100.0 if closes[0] > 0 else 0.0
        pos_s = (
            f"区间累计走强 {pct:+.1f}%"
            if pct >= 2.0
            else (f"区间累计回落 {pct:+.1f}%" if pct <= -2.0 else "区间窄幅震荡整理")
        )
    return f"区间高 {hi_v:.{digits}f}{suffix} / 低 {lo_v:.{digits}f}{suffix}，{pos_s}"


def _render_price_trend_60d_chart(
    series_60d: list[dict[str, Any]] | None,
    *,
    title: str = "近 60 日走势",
    color: str = "#38BDF8",
    is_yield: bool = False,
    ma20: float | None = None,
    ma60: float | None = None,
) -> list[dict[str, Any]]:
    """Smooth gradient area VChart for 60D native index / benchmark / sector trajectory with wave anchors."""
    pts = [p for p in (series_60d or []) if p.get("date") and _f(p.get("close")) is not None]
    if len(pts) < 4:
        return []
    sliced = pts[-60:]
    # Downsample slightly if > 36 points to keep card UTF-8 payload crisp
    if len(sliced) > 36:
        step = max(1, len(sliced) // 30)
        picked = sliced[::step]
        if picked[-1] is not sliced[-1]:
            picked.append(sliced[-1])
        sliced = picked
    digits = 3 if is_yield else 2
    values = [
        {
            "date": str(p["date"])[5:] if len(str(p["date"])) >= 10 else str(p["date"]),
            "close": round(float(p["close"]), digits),
        }
        for p in sliced
    ]
    closes = [v["close"] for v in values]
    lo, hi = min(closes), max(closes)
    span = max(hi - lo, abs(hi) * 0.01, 0.01)
    pad = span * 0.16
    y_min = round(lo - pad, digits)
    y_max = round(hi + pad, digits)
    suffix = "%" if is_yield else ""

    n_pts = len(values)
    hi_idx = max(i for i, v in enumerate(closes) if v == hi)
    lo_idx = max(i for i, v in enumerate(closes) if v == lo)
    last_idx = n_pts - 1

    def _ox(idx: int) -> int:
        if idx >= n_pts - 2:
            return -22
        if idx <= 1:
            return 20
        return 0

    mark_points: list[dict[str, Any]] = []
    if hi - lo > 1e-6:
        hi_pt = values[hi_idx]
        mark_points.append(
            {
                "coordinate": {"date": hi_pt["date"], "close": hi_pt["close"]},
                "itemLine": {"visible": False},
                "itemContent": {
                    "type": "text",
                    "offsetX": _ox(hi_idx),
                    "offsetY": -11,
                    "autoRotate": False,
                    "text": {
                        "text": f"高 {hi_pt['close']:.{digits}f}{suffix}",
                        "style": {
                            "fill": "#F87171",
                            "fontSize": 10,
                            "fontWeight": "bold",
                            "lineWidth": 0,
                        },
                    },
                },
            }
        )
        lo_pt = values[lo_idx]
        mark_points.append(
            {
                "coordinate": {"date": lo_pt["date"], "close": lo_pt["close"]},
                "itemLine": {"visible": False},
                "itemContent": {
                    "type": "text",
                    "offsetX": _ox(lo_idx),
                    "offsetY": 12,
                    "autoRotate": False,
                    "text": {
                        "text": f"低 {lo_pt['close']:.{digits}f}{suffix}",
                        "style": {
                            "fill": "#34D399",
                            "fontSize": 10,
                            "fontWeight": "bold",
                            "lineWidth": 0,
                        },
                    },
                },
            }
        )
    if last_idx not in {hi_idx, lo_idx}:
        last_pt = values[last_idx]
        mark_points.append(
            {
                "coordinate": {"date": last_pt["date"], "close": last_pt["close"]},
                "itemLine": {"visible": False},
                "itemContent": {
                    "type": "text",
                    "offsetX": -4,
                    "offsetY": -11,
                    "autoRotate": False,
                    "text": {
                        "text": f"{last_pt['close']:.{digits}f}{suffix}",
                        "style": {
                            "fill": color,
                            "fontSize": 10,
                            "fontWeight": "bold",
                            "textAlign": "right",
                            "lineWidth": 0,
                        },
                    },
                },
            }
        )

    return [
        {
            "tag": "chart",
            "aspect_ratio": CARD_THEME["chart"]["area_aspect_ratio"],
            "preview": False,
            "chart_spec": {
                "type": "area",
                "color": [color],
                "padding": {"top": 12, "right": 16, "bottom": 8, "left": 8},
                "title": {
                    "visible": True,
                    "text": f"{title}（最新 {closes[-1]:.{digits}f}{suffix}）",
                    "textStyle": {"fontSize": 12, "fontWeight": "normal"},
                },
                "data": {"values": values},
                "xField": "date",
                "yField": "close",
                "line": {"style": {"lineWidth": 2.0, "curveType": "monotone"}},
                "area": {"style": {"fillOpacity": 0.18}},
                "point": {"visible": False},
                "label": {"visible": False, "style": {"lineWidth": 0}},
                "markPoint": mark_points,
                "crosshair": {
                    "xField": {
                        "visible": True,
                        "line": {
                            "type": "line",
                            "style": {
                                "stroke": "#475569",
                                "lineDash": [3, 3],
                                "lineWidth": 1,
                            },
                        },
                    },
                    "yField": {"visible": False},
                },
                "axes": [
                    {
                        "orient": "left",
                        "min": y_min,
                        "max": y_max,
                        "domainLine": {"visible": False},
                        "tick": {"visible": False},
                        "grid": {
                            "visible": True,
                            "style": {"lineDash": [3, 3], "strokeOpacity": 0.18},
                        },
                        "label": {"style": {"fontSize": 10, "fill": "#94A3B8", "lineWidth": 0}},
                    },
                    {
                        "orient": "bottom",
                        "domainLine": {"visible": False},
                        "tick": {"visible": False},
                        "label": {
                            "autoRotate": False,
                            "autoHide": True,
                            "style": {"fontSize": 10, "fill": "#94A3B8", "lineWidth": 0},
                        },
                    },
                ],
            },
        },
        _insight_md(_analyze_price_trend_60d(values, ma20=ma20, ma60=ma60, is_yield=is_yield)),
    ]


def _render_allocation_donut_chart(dual_or_agg: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Sleek horizontal stacked comparison chart (Aggressive vs Balanced)."""
    raw = dual_or_agg or {}
    if "aggressive" in raw or "balanced" in raw:
        profiles = [
            ("进攻主档", raw.get("aggressive") or {}),
            ("稳健均衡", raw.get("balanced") or {}),
        ]
    else:
        profiles = [("进攻主档", raw)]

    values: list[dict[str, Any]] = []
    for label, p in profiles:
        if not p:
            continue
        for asset, key in (
            ("股票权益", "equity_pct"),
            ("国债利率债", "bond_pct"),
            ("黄金避险", "gold_pct"),
            ("现金缓冲", "cash_pct"),
        ):
            v = _f(p.get(key))
            if v is not None and v > 0:
                values.append({"profile": label, "asset": asset, "pct": round(float(v), 1)})
    if len(values) < 2:
        return []
    return [
        {
            "tag": "chart",
            "aspect_ratio": CARD_THEME["chart"]["area_aspect_ratio"],
            "preview": False,
            "chart_spec": {
                "type": "bar",
                "direction": "horizontal",
                "stack": True,
                "color": CARD_THEME["allocation_palette"][:4],
                "padding": {"top": 10, "right": 14, "bottom": 6, "left": 8},
                "title": {
                    "visible": True,
                    "text": "双档穿透资产结构对比 (%)",
                    "textStyle": {"fontSize": 13, "fontWeight": "normal"},
                },
                "data": {"values": values},
                "yField": "profile",
                "xField": "pct",
                "seriesField": "asset",
                "bar": {"style": {"cornerRadius": 3, "lineWidth": 0}, "width": 20},
                "label": {
                    "visible": True,
                    "position": "inside",
                    "style": {"fontSize": 10, "fill": "#FFFFFF", "lineWidth": 0},
                },
                "tooltip": {"visible": False},
                "crosshair": {"xField": {"visible": False}, "yField": {"visible": False}},
                "legends": {"visible": True, "orient": "bottom", "position": "start"},
                "axes": [
                    {
                        "orient": "left",
                        "domainLine": {"visible": False},
                        "tick": {"visible": False},
                        "label": {"style": {"fontSize": 11, "lineWidth": 0}},
                    },
                    {
                        "orient": "bottom",
                        "min": 0,
                        "max": 100,
                        "visible": False,
                    },
                ],
            },
        }
    ]


def _render_mandate_penetration_bar_chart(
    weights: list[dict[str, Any]] | None,
    *,
    title: str = "100% 原生指数 / 基准穿透结构 (%)",
) -> list[dict[str, Any]]:
    """Horizontal stacked 100% bar chart of native index allocations for Mandate Deep Card."""
    items = [w for w in (weights or []) if (_f(w.get("weight_pct")) or 0) > 0]
    if not items:
        return []
    values = [
        {
            "group": "本周目标",
            "asset": str(w.get("name") or w.get("symbol"))[:10],
            "pct": round(float(w["weight_pct"]), 1),
        }
        for w in items[:6]
    ]
    return [
        {
            "tag": "chart",
            "aspect_ratio": "16:9",
            "preview": False,
            "chart_spec": {
                "type": "bar",
                "direction": "horizontal",
                "stack": True,
                "color": CARD_THEME["allocation_palette"],
                "padding": {"top": 10, "right": 14, "bottom": 6, "left": 8},
                "title": {
                    "visible": True,
                    "text": title,
                    "textStyle": {"fontSize": 12, "fontWeight": "normal"},
                },
                "data": {"values": values},
                "yField": "group",
                "xField": "pct",
                "seriesField": "asset",
                "bar": {"style": {"cornerRadius": 3, "lineWidth": 0}, "width": 22},
                "label": {
                    "visible": True,
                    "position": "inside",
                    "style": {"fontSize": 10, "fill": "#FFFFFF", "lineWidth": 0},
                },
                "tooltip": {"visible": False},
                "crosshair": {"xField": {"visible": False}, "yField": {"visible": False}},
                "legends": {"visible": True, "orient": "bottom", "position": "start"},
                "axes": [
                    {
                        "orient": "left",
                        "domainLine": {"visible": False},
                        "tick": {"visible": False},
                        "label": {"style": {"fontSize": 10, "lineWidth": 0}},
                    },
                    {"orient": "bottom", "min": 0, "max": 100, "visible": False},
                ],
            },
        }
    ]


def _render_margin_trend_bar_chart(margin: dict[str, Any] | None) -> list[dict[str, Any]]:
    """10-day deterministic red/green bar chart for daily margin balance net inflow/outflow (亿元)."""
    pts = (margin or {}).get("trend_10d") or []
    values = [
        {
            "date": str(p["date"]),
            "chg": round(float(p["chg"]), 1),
            "dir": "净流入" if float(p["chg"]) >= 0 else "净流出",
        }
        for p in pts[-10:]
        if p.get("date") and _f(p.get("chg")) is not None
    ]
    if len(values) < 4:
        return []
    up_red = CARD_THEME["bars"]["up_red"]
    down_green = CARD_THEME["bars"]["down_green"]
    bar_colors = [up_red, down_green] if values[0]["dir"] == "净流入" else [down_green, up_red]
    return [
        {
            "tag": "chart",
            "aspect_ratio": CARD_THEME["chart"]["area_aspect_ratio"],
            "preview": False,
            "chart_spec": {
                "type": "bar",
                "color": bar_colors,
                "padding": {"top": 10, "right": 12, "bottom": 8, "left": 8},
                "title": {
                    "visible": True,
                    "text": "近 10 日沪深两融单日净变动（亿元）",
                    "textStyle": {"fontSize": 13, "fontWeight": "normal"},
                },
                "data": {"values": values},
                "xField": "date",
                "yField": "chg",
                "seriesField": "dir",
                "bar": {"style": {"cornerRadius": [3, 3, 0, 0], "lineWidth": 0}},
                "label": {"visible": False, "style": {"lineWidth": 0}},
                "crosshair": {"xField": {"visible": False}, "yField": {"visible": False}},
                "legends": {"visible": False},
                "axes": [
                    {
                        "orient": "left",
                        "domainLine": {"visible": False},
                        "tick": {"visible": False},
                        "grid": {
                            "visible": True,
                            "style": {"lineDash": [3, 3], "strokeOpacity": 0.18},
                        },
                        "label": {"style": {"fontSize": 10, "fill": "#94A3B8", "lineWidth": 0}},
                    },
                    {
                        "orient": "bottom",
                        "domainLine": {"visible": False},
                        "tick": {"visible": False},
                        "label": {
                            "autoRotate": False,
                            "autoHide": True,
                            "style": {"fontSize": 10, "fill": "#94A3B8", "lineWidth": 0},
                        },
                    },
                ],
            },
        }
    ]


def _render_stock_7dim_radar_chart(
    res7: dict[str, Any] | None,
    *,
    color: str = "#F59E0B",
) -> list[dict[str, Any]]:
    """Polygonal 7-dim radar VChart with dynamic prosperity color & outer-ring short scores."""
    dims = (res7 or {}).get("dimensions") or {}
    dim_labels = (
        ("fundamental", "基本面"),
        ("prosperity", "景气"),
        ("capital", "资金"),
        ("policy", "政策"),
        ("sentiment", "情绪"),
        ("technical", "技术"),
        ("macro_risk", "宏观"),
    )
    values = []
    for key, short_zh in dim_labels:
        d_obj = dims.get(key) if isinstance(dims, dict) else None
        sc = _f(d_obj.get("score")) if isinstance(d_obj, dict) else None
        if sc is not None:
            values.append({"dim": f"{short_zh} {round(sc)}", "score": round(sc, 1)})
    if len(values) < 4:
        return []
    return [
        {
            "tag": "chart",
            "aspect_ratio": CARD_THEME["chart"]["radar_aspect_ratio"],
            "preview": False,
            "chart_spec": {
                "type": "radar",
                "color": [color],
                "padding": {"top": 8, "right": 16, "bottom": 8, "left": 16},
                "title": {
                    "visible": True,
                    "text": "7 维共振能力分布（满分 100）",
                    "textStyle": {"fontSize": 12, "fontWeight": "normal", "fill": "#94A3B8"},
                },
                "data": {"values": values},
                "categoryField": "dim",
                "valueField": "score",
                "area": {"visible": True, "style": {"fillOpacity": 0.22}},
                "line": {"style": {"lineWidth": 2}},
                "point": {"visible": False},
                "label": {"visible": False, "style": {"lineWidth": 0}},
                "tooltip": {"visible": False},
                "crosshair": {
                    "categoryField": {"visible": False},
                    "valueField": {"visible": False},
                },
                "axes": [
                    {
                        "orient": "radius",
                        "min": 0,
                        "max": 100,
                        "tick": {"tickStep": 25},
                        "grid": {"smooth": False, "style": {"strokeOpacity": 0.22}},
                        "label": {
                            "visible": True,
                            "style": {"fontSize": 9, "fill": "#64748B", "lineWidth": 0},
                        },
                    },
                    {
                        "orient": "angle",
                        "label": {"style": {"fontSize": 11, "lineWidth": 0}},
                        "grid": {"style": {"strokeOpacity": 0.2}},
                    },
                ],
            },
        }
    ]


def _render_watchlist_quick_actions(
    candidates: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """One-click Feishu callback buttons on one symmetrical row, round-robin balanced across strategies."""
    valid = [c for c in (candidates or []) if c.get("symbol")]
    if not valid:
        return []
    buckets: dict[str, list[dict[str, Any]]] = {}
    for c in valid:
        strat = str(c.get("strategy_tag") or "策略精选").strip() or "策略精选"
        buckets.setdefault(strat, []).append(c)
    cands: list[dict[str, Any]] = []
    keys = list(buckets.keys())
    depth = 0
    while len(cands) < 3:
        progressed = False
        for k in keys:
            grp = buckets[k]
            if depth < len(grp):
                cands.append(grp[depth])
                progressed = True
                if len(cands) >= 3:
                    break
        if not progressed:
            break
        depth += 1
    btns = []
    for c in cands:
        sym = str(c["symbol"])
        nm = str(c.get("name") or sym.split(".")[0])[:5]
        btns.append(
            _button(
                f"诊·{nm}",
                callback_value={"rwb_action": "stock", "symbol": sym},
                size="small",
                weight=1,
            )
        )
    return [_column_set(btns, background_style="default", flex_mode="none")]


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


# ---------------------------------------------------------------------------
# Reusable Rich Visual Sections
# ---------------------------------------------------------------------------


def _render_degraded_banner(
    brief: dict[str, Any] | None,
    *,
    explicit_degraded: bool = False,
    explicit_reason: str = "",
) -> tuple[bool, list[dict[str, Any]]]:
    """Explicit red degraded banner whenever DataHub is unreachable (Topic 0C)."""
    b = brief or {}
    freshness = b.get("data_freshness") or {}
    degraded = bool(
        explicit_degraded
        or b.get("data_degraded")
        or b.get("degraded")
        or freshness.get("degraded")
    )
    if not degraded:
        return False, []
    reason = (
        explicit_reason
        or str(b.get("degraded_reason") or freshness.get("degraded_reason") or "").strip()
        or "DataHub 实时接口暂不可达，已回退研究湖最近已落盘快照"
    )
    return True, [
        _md(
            f"<font color='red'>**[数据降级 · 非实时]** {reason}（严格遵守 DataHub 边界，不裸爬外网）</font>"
        )
    ]


def _render_executive_box(
    narrative: dict[str, Any] | None,
    *,
    switch_note: str = "",
    fallback_discipline: str = "",
    live_label: str = "实时脉搏",
    cio_verdict: dict[str, Any] | None = None,
    anomaly_radar: list[str] | None = None,
) -> dict[str, Any]:
    """Top executive signal card: 3-line scannable CIO verdict + deduped 1-line anomalies."""
    nar = narrative or {}
    cio = cio_verdict or {}
    tone = str(nar.get("market_tone") or "市场常规轮动")
    live = str(nar.get("live_lead") or "").strip()
    struct = str(nar.get("structure_insight") or "").strip()
    stance = str(nar.get("execution_stance") or fallback_discipline or "").strip()

    has_cio = bool(cio.get("mainline") and cio.get("core_tension") and cio.get("risk_and_action"))
    lines: list[str] = []
    if has_cio:
        mainline = str(cio["mainline"]).strip().replace(";", "；")
        tension = str(cio["core_tension"]).strip().replace(";", "；")
        action = str(cio["risk_and_action"]).strip().replace(";", "；")
        lines.append(f"<font color='blue'>**主线**</font>  {mainline}")
        lines.append(f"<font color='orange'>**矛盾**</font>  {tension}")
        lines.append(f"<font color='red'>**策略**</font>  {action}")
    else:
        lines.append(
            f"**核心定性：{tone}**"
            + (f"  <font color='grey'>({switch_note})</font>" if switch_note else "")
        )
        if live:
            lines.append(f"**{live_label}**：{live}")
        if struct:
            lines.append(f"**盘面结构**：{struct}")
        if stance:
            lines.append(f"**仓位与纪律**：{stance}")

    if anomaly_radar:
        mainline_s = str(cio.get("mainline") or "")
        deduped: list[str] = []
        for raw_a in anomaly_radar:
            txt = str(raw_a or "").strip()
            if not txt:
                continue
            if "龙虎榜" in txt and "龙虎榜" in mainline_s:
                continue
            if txt in deduped:
                continue
            deduped.append(txt)
            if len(deduped) >= 2:
                break
        if deduped:
            lines.append(
                f"<font color='grey'>**异动**</font>  <font color='orange'>{' · '.join(deduped)}</font>"
            )

    return _column_set([_col([_md("\n".join(lines))])], background_style="grey", flex_mode="none")


def _render_sentiment_cycle_strip(sent_cycle: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Compact short-term emotion cycle strip (streak height, promotion, broken rate, premium)."""
    sc = sent_cycle or {}
    if not sc.get("available"):
        return []
    phase = str(sc.get("cycle_phase") or "中性")
    phase_clr = {
        "高潮": "red",
        "发酵": "red",
        "启动": "blue",
        "分歧": "orange",
        "退潮": "green",
        "冰点": "grey",
    }.get(phase, "blue")
    ms_h = int(sc.get("max_streak") or 0)
    leaders = "、".join(sc.get("streak_leaders") or [])
    streak_txt = f"{ms_h} 板" + (f"({leaders})" if leaders else "")
    promo = _fmt_num(sc.get("promotion_rate_pct"), 1, "%")
    broken = _fmt_num(sc.get("broken_board_rate_pct"), 1, "%")
    prem = _fmt_pct_colored(sc.get("prev_lu_premium_pct"), 2)
    return [
        _md(
            f"<font color='grey'>短线情绪：</font><font color='{phase_clr}'>**{phase}**</font>"
            f"  ｜  最高连板 **{streak_txt}**"
            f"  ｜  晋级率 **{promo}**"
            f"  ｜  炸板率 **{broken}**"
            f"  ｜  昨涨停溢价 {prem}"
        )
    ]


def _render_personal_risk_events(events: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Bound personal holding + watchlist risk/catalyst scanner (emoji-free, plain-language)."""
    evs = events or []
    if not evs:
        return [
            _md(
                "<font color='grey'>扫雷</font>  <font color='blue'>通过</font> "
                "<font color='grey'>近45日~未来14日无解禁、质押爆仓及业绩变脸雷</font>"
            )
        ]
    lines = ["<font color='grey'>扫雷</font>"]
    for e in evs[:5]:
        tag = (
            "<font color='red'>**风险**</font>"
            if e.get("is_risk")
            else "<font color='blue'>**催化**</font>"
        )
        dt = str(e.get("date") or "")[5:]
        lines.append(
            f"{tag} **{e.get('name')}** · {e.get('event_zh')} <font color='grey'>({dt})</font>"
        )
    return [_md("\n".join(lines))]


def _render_bottom_portfolio_panel(
    bottom_port_line: list[dict[str, Any]],
    personal_risk_events: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Combine bottom portfolio anchor and risk sweep into one tidy grey summary box."""
    risk_els = _render_personal_risk_events(personal_risk_events)
    md_lines: list[str] = []
    for el in [*bottom_port_line, *risk_els]:
        content = str(el.get("content") or "").strip() if isinstance(el, dict) else ""
        if content:
            md_lines.append(content)
    if not md_lines:
        return []
    return [
        _column_set(
            [_col([_md("\n".join(md_lines))], weight=1)],
            background_style="grey",
            flex_mode="none",
        )
    ]


def _render_soil_kpi_columns(
    ms: dict[str, Any],
    delta: dict[str, Any] | None = None,
    *,
    include_breadth_bar: bool = True,
    mode: str = "post_close",
) -> list[dict[str, Any]]:
    """Render a single horizontal 4-column (`flex_mode=flow`) KPI strip tailored by card scenario."""
    delta = delta or {}
    soil = _f(ms.get("trend_score"))
    fan = _f(ms.get("fan_rotation_speed"))
    bub = _f(ms.get("bubble_temp_score"))
    erp = _f(ms.get("erp_spread"))
    vol_ratio = _f(ms.get("volume_expansion_ratio"))
    med_pe = _f(ms.get("median_pe"))
    up_ratio = _f(ms.get("breadth_up_ratio"))
    ma20 = _f(ms.get("pct_above_ma20"))
    ma60 = _f(ms.get("pct_above_ma60"))
    lu = ms.get("limit_up_count")
    ld = ms.get("limit_down_count")
    consec = ms.get("consec_limit_up_count")
    bbr = _f(ms.get("broken_board_rate"))

    soil_lbl, soil_clr = _soil_band(soil)
    fan_lbl, fan_clr = _fan_band(fan)
    bub_lbl, bub_clr = _bubble_band(bub)

    trend_cell = (
        f"<font color='grey'>大盘趋势</font>\n"
        f"{_kpi_hero(_fmt_num(soil, 1), soil_clr)}{_fmt_delta(delta.get('trend_score'), 1)}\n"
        f"<font color='{soil_clr}'>{soil_lbl}</font>"
    )
    fan_cell = (
        f"<font color='grey'>板块轮动</font>\n"
        f"{_kpi_hero(_fmt_num(fan, 1), fan_clr)}{_fmt_delta(delta.get('fan_rotation_speed'), 1)}\n"
        f"<font color='{fan_clr}'>{fan_lbl}</font>"
    )
    bub_cell = (
        f"<font color='grey'>估值温度</font>\n"
        f"{_kpi_hero(_fmt_num(bub, 1), bub_clr)}{_fmt_delta(delta.get('bubble_temp_score'), 1)}\n"
        f"<font color='{bub_clr}'>{bub_lbl}</font>"
    )

    def _ma20_fallback_cell() -> str:
        m20_pct = ma20 * 100.0 if ma20 is not None else None
        m_lbl = (
            "多头占优"
            if (m20_pct or 0) >= 60
            else ("偏弱承压" if (m20_pct or 100) < 40 else "中性均衡")
        )
        m_clr = "red" if (m20_pct or 0) >= 60 else ("green" if (m20_pct or 100) < 40 else "blue")
        return (
            f"<font color='grey'>站上MA20</font>\n"
            f"{_kpi_hero(_fmt_num(m20_pct, 1, '%'), m_clr)}\n"
            f"<font color='{m_clr}'>{m_lbl}</font>"
        )

    def _up_ratio_fallback_cell() -> str:
        up_pct = up_ratio * 100.0 if up_ratio is not None else None
        up_lbl = (
            "多头扩散"
            if (up_pct or 0) >= 60
            else ("偏弱分化" if (up_pct or 100) < 40 else "中性均衡")
        )
        up_clr = "red" if (up_pct or 0) >= 60 else ("green" if (up_pct or 100) < 40 else "blue")
        return (
            f"<font color='grey'>涨家数占比</font>\n"
            f"{_kpi_hero(_fmt_num(up_pct, 1, '%'), up_clr)}\n"
            f"<font color='{up_clr}'>{up_lbl}</font>"
        )

    def _vol_cell(fallback: str) -> str:
        if vol_ratio is None:
            return fallback
        if vol_ratio >= 1.15:
            v_lbl, v_clr = "放量承接", "red"
        elif vol_ratio >= 0.95:
            v_lbl, v_clr = "量能平稳", "blue"
        else:
            v_lbl, v_clr = "缩量观望", "green"
        return (
            f"<font color='grey'>量能水位</font>\n"
            f"{_kpi_hero(f'{vol_ratio:.2f}x', v_clr)}\n"
            f"<font color='{v_clr}'>{v_lbl}</font>"
        )

    def _money_cell(title: str, fallback: str) -> str:
        if lu is None:
            return fallback
        lu_i = int(lu)
        if bbr is not None:
            if bbr >= 0.25:
                m_clr = "orange"
            elif lu_i >= 50:
                m_clr = "red"
            elif lu_i < 25:
                m_clr = "green"
            else:
                m_clr = "blue"
            sub = f"<font color='{m_clr}'>炸板 {bbr * 100.0:.1f}%</font>"
            return f"<font color='grey'>{title}</font>\n{_kpi_hero(f'{lu_i} 涨停', m_clr)}\n{sub}"
        if ld is not None:
            hero_md, m_lbl, m_clr = _limit_heat_band(lu, ld)
            return (
                f"<font color='grey'>{title}</font>\n"
                f"{hero_md}\n"
                f"<font color='{m_clr}'>{m_lbl}</font>"
            )
        hero_clr = "red" if lu_i >= 50 else ("green" if lu_i < 25 else "blue")
        return (
            f"<font color='grey'>{title}</font>\n"
            f"{_kpi_hero(f'{lu_i} 涨停', hero_clr)}\n"
            f"<font color='{hero_clr}'>赚钱效应</font>"
        )

    if mode == "pre_market":
        cells = [
            trend_cell,
            _vol_cell(_ma20_fallback_cell()),
            fan_cell,
            _money_cell("赚钱效应", _ma20_fallback_cell()),
        ]
    elif mode == "weekly":
        if erp is not None:
            erp_clr = "red" if erp >= 1.5 else "blue"
            erp_cell = (
                f"<font color='grey'>股债ERP</font>\n"
                f"{_kpi_hero(_fmt_num(erp, 2, '%'), erp_clr)}{_fmt_delta(delta.get('erp_spread'), 2)}\n"
                f"<font color='{erp_clr}'>"
                f"{'权益偏优' if erp >= 1.5 else '股债中性'}</font>"
            )
        else:
            erp_cell = _up_ratio_fallback_cell()
        if med_pe is not None and med_pe > 0:
            if med_pe < 25.0:
                pe_lbl, pe_clr = "低估区间", "red"
            elif med_pe <= 35.0:
                pe_lbl, pe_clr = "合理区间", "blue"
            else:
                pe_lbl, pe_clr = "偏高区间", "orange"
            pe_cell = (
                f"<font color='grey'>全A估值</font>\n"
                f"{_kpi_hero(f'{med_pe:.1f}x', pe_clr)}\n"
                f"<font color='{pe_clr}'>{pe_lbl}</font>"
            )
        else:
            pe_cell = fan_cell
        cells = [trend_cell, bub_cell, erp_cell, pe_cell]
    else:
        cells = [
            trend_cell,
            fan_cell,
            _vol_cell(bub_cell),
            _money_cell("赚钱效应", _up_ratio_fallback_cell()),
        ]

    els: list[dict[str, Any]] = [
        _column_set(
            [_col([_md(c)], weight=1) for c in cells[:4]],
            background_style="grey",
            flex_mode="flow",
        )
    ]

    if include_breadth_bar:
        sent_zh = SENTIMENT_ZH.get(str(ms.get("sentiment_phase") or "unknown").lower(), "中性")
        ld_txt = str(int(ld)) if ld is not None else "暂无"
        parts = [
            f"<font color='grey'>市场广度：</font>涨家数 **{_fmt_num(up_ratio * 100 if up_ratio is not None else None, 1, '%')}**",
            f"站上20日线 **{_fmt_num(ma20 * 100 if ma20 is not None else None, 1, '%')}**",
            f"站上60日线 **{_fmt_num(ma60 * 100 if ma60 is not None else None, 1, '%')}**",
        ]
        if consec is not None and int(consec) > 0:
            parts.append(f"连板 <font color='red'>**{int(consec)}**</font>")
        parts.append(f"跌停 <font color='green'>**{ld_txt}**</font>")
        parts.append(f"情绪 **{sent_zh}**")
        els.append(_md("  ｜  ".join(parts)))
    return els


def _render_portfolio_compact_or_alert(
    portfolio: dict[str, Any] | None,
    *,
    default_mandate_name: str = "",
    target_equity_pct: float | None = None,
) -> tuple[bool, list[dict[str, Any]], list[dict[str, Any]]]:
    """Topic 1 decoupling: 1-line summary on market briefs, plus top red alert banner when stop < 3% or vetoed."""
    p = portfolio or {}
    positions = p.get("open_positions") or p.get("positions") or []
    summary = p.get("summary") or {}
    target_eq = _f(
        target_equity_pct if target_equity_pct is not None else summary.get("target_equity_pct")
    )
    cap_part = f" · 上限 **{target_eq:.0f}%**" if target_eq is not None else ""

    if not positions:
        return (
            False,
            [],
            [_md(f"<font color='grey'>持仓</font>  <font color='blue'>当前空仓</font>{cap_part}")],
        )

    critical_msgs: list[str] = []
    near_msgs: list[str] = []
    cushions: list[float] = []
    for pos in positions:
        nm = str(pos.get("name") or pos.get("symbol") or "持仓")
        cush = _f(pos.get("stop_cushion_pct"))
        if cush is not None:
            cushions.append(cush)
        is_vetoed = bool(pos.get("is_vetoed"))
        is_breached = (
            bool(pos.get("stop_breached"))
            or str(pos.get("risk_light")) == "red"
            or (cush is not None and cush <= 0.0)
        )
        is_near = (
            bool(pos.get("stop_near"))
            or str(pos.get("risk_light")) == "amber"
            or (cush is not None and 0.0 < cush < 3.0)
        )
        if is_vetoed:
            critical_msgs.append(f"{nm}(排雷否决)")
        elif is_breached:
            critical_msgs.append(f"{nm}(击穿止损 {_fmt_num(cush, 1, '%', signed=True)})")
        elif is_near:
            near_msgs.append(f"{nm}(安全垫 {_fmt_num(cush, 1, '%', signed=True)})")

    top_alert_els: list[dict[str, Any]] = []
    if critical_msgs:
        top_alert_els.append(
            _md(
                f"<font color='red'>**[持仓止损 / 排雷告警]** {'、'.join(critical_msgs[:3])} — 点击底部「持仓账本」立即处置</font>"
            )
        )
    elif near_msgs:
        top_alert_els.append(
            _md(
                f"<font color='red'>**[持仓安全垫不足 3%]** {'、'.join(near_msgs[:3])} — 关注止损防线</font>"
            )
        )

    pnl = _f(summary.get("portfolio_pnl_pct"))
    if pnl is None:
        pnl = _f(summary.get("avg_pnl_pct"))
    min_cush = _f(summary.get("min_stop_cushion_pct"))
    if min_cush is None and cushions:
        min_cush = min(cushions)

    pnl_txt = _fmt_pct_colored(pnl, 1) if pnl is not None else "<font color='grey'>待更新</font>"
    if critical_msgs:
        cush_txt = "<font color='red'>**触线告警**</font>"
    elif min_cush is not None and min_cush < 3.0:
        cush_txt = f"<font color='orange'>{min_cush:+.1f}%</font>"
    elif min_cush is not None:
        cush_txt = f"<font color='blue'>{min_cush:+.1f}%</font>"
    else:
        cush_txt = "<font color='grey'>未设</font>"

    bottom_line = _md(
        f"<font color='grey'>持仓</font>  **{len(positions)}只** · 盈亏 {pnl_txt} · 止损垫 {cush_txt}{cap_part}"
    )
    return bool(critical_msgs), top_alert_els, [bottom_line]


def _render_sector_dual_columns(
    top5: list[dict[str, Any]] | None,
    bot5: list[dict[str, Any]] | None,
    *,
    mode: str = "1d",
    etf_top: list[dict[str, Any]] | None = None,
    etf_bot: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Render grey 2-column Top 5 / Bottom 5 panel with nested right-aligned numeric columns."""
    top_items = list((top5 or [])[:5])
    bot_items = list((bot5 or [])[:5])
    if not top_items and not bot_items:
        return []

    if mode == "20d":
        primary_hdr, primary_key = "20日", "ret20_pct"
    elif mode == "live":
        primary_hdr, primary_key = "早盘", "pct_chg"
    else:
        primary_hdr, primary_key = "今日", "ret1_pct"

    has_5d = any(_f(x.get("ret5_pct")) is not None for x in (*top_items, *bot_items))

    def _fmt_bold_pct(val: Any) -> str:
        fv = _f(val)
        if fv is None:
            return "<font color='grey'>暂无</font>"
        rv = round(fv, 1)
        if abs(rv) < 1e-9:
            return "<font color='grey'>**0.0%**</font>"
        color = "red" if rv > 0 else "green"
        return f"<font color='{color}'>**{rv:+.1f}%**</font>"

    def _fmt_reg_pct(val: Any) -> str:
        fv = _f(val)
        if fv is None:
            return "<font color='grey'>暂无</font>"
        rv = round(fv, 1)
        if abs(rv) < 1e-9:
            return "<font color='grey'>0.0%</font>"
        color = "red" if rv > 0 else "green"
        return f"<font color='{color}'>{rv:+.1f}%</font>"

    def _build_nested_side(items: list[dict[str, Any]], header_md: str) -> dict[str, Any]:
        names = [header_md] + [f"**{_sanitize_text(str(x.get('name') or '未知'))}**" for x in items]
        prim = [f"<font color='grey'>{primary_hdr}</font>"] + [
            _fmt_bold_pct(
                x.get(primary_key) if x.get(primary_key) is not None else x.get("pct_chg")
            )
            for x in items
        ]
        if has_5d:
            sec = ["<font color='grey'>5日</font>"] + [
                _fmt_reg_pct(x.get("ret5_pct")) for x in items
            ]
            cols = [
                {
                    "tag": "column",
                    "width": "weighted",
                    "weight": 5,
                    "vertical_align": "top",
                    "horizontal_align": "left",
                    "elements": [{"tag": "markdown", "content": _sanitize_text("\n".join(names))}],
                },
                {
                    "tag": "column",
                    "width": "weighted",
                    "weight": 3,
                    "vertical_align": "top",
                    "horizontal_align": "right",
                    "elements": [
                        {
                            "tag": "markdown",
                            "text_align": "right",
                            "content": _sanitize_text("\n".join(prim)),
                        }
                    ],
                },
                {
                    "tag": "column",
                    "width": "weighted",
                    "weight": 3,
                    "vertical_align": "top",
                    "horizontal_align": "right",
                    "elements": [
                        {
                            "tag": "markdown",
                            "text_align": "right",
                            "content": _sanitize_text("\n".join(sec)),
                        }
                    ],
                },
            ]
        else:
            cols = [
                {
                    "tag": "column",
                    "width": "weighted",
                    "weight": 6,
                    "vertical_align": "top",
                    "horizontal_align": "left",
                    "elements": [{"tag": "markdown", "content": _sanitize_text("\n".join(names))}],
                },
                {
                    "tag": "column",
                    "width": "weighted",
                    "weight": 4,
                    "vertical_align": "top",
                    "horizontal_align": "right",
                    "elements": [
                        {
                            "tag": "markdown",
                            "text_align": "right",
                            "content": _sanitize_text("\n".join(prim)),
                        }
                    ],
                },
            ]
        return {
            "tag": "column_set",
            "flex_mode": "none",
            "horizontal_spacing": "small",
            "background_style": "default",
            "columns": cols,
        }

    lbl_top = "<font color='red'>**▲ 领涨 Top 5**</font>"
    lbl_bot = "<font color='green'>**▼ 领跌 Bottom 5**</font>"
    inner_elements: list[dict[str, Any]] = []
    if top_items:
        inner_elements.append(_build_nested_side(top_items, lbl_top))
    if bot_items:
        if inner_elements:
            inner_elements.append(_hr())
        inner_elements.append(_build_nested_side(bot_items, lbl_bot))
    els: list[dict[str, Any]] = [
        _column_set(
            [_col(inner_elements, weight=1)],
            background_style="grey",
            flex_mode="none",
        )
    ]

    if etf_top or etf_bot:
        t_str = "  ·  ".join(
            f"**{x['name']}** {_fmt_pct_colored(x.get('ret1_pct'), 1)}" for x in (etf_top or [])[:3]
        )
        b_str = "  ·  ".join(
            f"**{x['name']}** {_fmt_pct_colored(x.get('ret1_pct'), 1)}" for x in (etf_bot or [])[:3]
        )
        els.append(
            _column_set(
                [
                    _col([_md(f"<font color='red'>**核心 ETF 强势**</font>\n{t_str or '暂无'}")]),
                    _col([_md(f"<font color='green'>**核心 ETF 走弱**</font>\n{b_str or '暂无'}")]),
                ],
                background_style="default",
                flex_mode="bisect",
            )
        )
    return els


def _render_hot_themes_table(hot_themes: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Native Card 2.0 table for top limit-up / hot themes (300px mobile-safe, zero clipping)."""
    if not hot_themes:
        return [_md("<font color='grey'>当日暂无显著涨停聚集板块。</font>")]
    rows = []
    for item in hot_themes[:5]:
        top_leaders = [str(x).strip() for x in (item.get("leaders") or [])[:2] if str(x).strip()]
        leaders = "\n".join(top_leaders) if top_leaders else "暂无"
        lu = int(item.get("limit_up") or 0)
        st = int(item.get("strong_cnt") or 0)
        rows.append(
            {
                "theme": f"**{str(item['theme'])[:5]}**",
                "heat": f"<font color='red'>**{lu}板**</font> / {st}强",
                "leaders": leaders,
            }
        )
    return [
        _table(
            columns=[
                {
                    "name": "theme",
                    "display_name": "热门主线",
                    "data_type": "lark_md",
                    "horizontal_align": "left",
                    "width": "84px",
                },
                {
                    "name": "heat",
                    "display_name": "涨停/强股",
                    "data_type": "lark_md",
                    "horizontal_align": "right",
                    "width": "96px",
                },
                {
                    "name": "leaders",
                    "display_name": "领涨龙头",
                    "data_type": "lark_md",
                    "horizontal_align": "left",
                    "width": "120px",
                },
            ],
            rows=rows,
            page_size=5,
            row_height="middle",
        )
    ]


def _render_style_rotation_block(
    styles: list[dict[str, Any]] | None,
    ms: dict[str, Any] | None = None,
    *,
    margin: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Compact style seesaw (with optional weekly margin pulse) + 1-line takeaway."""
    ms = ms or {}
    gvv = _f(ms.get("growth_vs_value_20d"))
    lvs = _f(ms.get("large_vs_small_20d"))
    dvm = _f(ms.get("dividend_vs_micro_20d"))
    els: list[dict[str, Any]] = []

    lines: list[str] = []
    winners: list[str] = []
    if gvv is not None:
        g_lbl = "成长跑赢价值" if gvv >= 0 else "价值跑赢成长"
        g_clr = "red" if gvv >= 0 else "blue"
        winners.append("成长" if gvv >= 0 else "价值")
        lines.append(
            f"<font color='grey'>成长/价值</font>  **{g_lbl}** <font color='{g_clr}'>**+{abs(gvv):.1f}%**</font>"
        )
    if lvs is not None:
        l_lbl = "大盘跑赢小盘" if lvs >= 0 else "小盘跑赢大盘"
        l_clr = "blue" if lvs >= 0 else "red"
        winners.append("大盘" if lvs >= 0 else "中小盘")
        lines.append(
            f"<font color='grey'>大盘/小盘</font>  **{l_lbl}** <font color='{l_clr}'>**+{abs(lvs):.1f}%**</font>"
        )
    if dvm is not None:
        d_lbl = "红利跑赢微盘" if dvm >= 0 else "微盘跑赢红利"
        d_clr = "blue" if dvm >= 0 else "red"
        winners.append("红利" if dvm >= 0 else "微盘")
        lines.append(
            f"<font color='grey'>红利/微盘</font>  **{d_lbl}** <font color='{d_clr}'>**+{abs(dvm):.1f}%**</font>"
        )

    margin_note = ""
    if margin and margin.get("available"):
        pts_5d = (margin.get("trend_10d") or [])[-5:]
        wk_sum = (
            sum(float(p["chg"]) for p in pts_5d if _f(p.get("chg")) is not None) if pts_5d else None
        )
        m_bal = _fmt_yi_smart(margin.get("balance_bn"))
        chg_val = wk_sum if wk_sum is not None else _f(margin.get("change_bn"))
        chg_lbl = "近5日" if wk_sum is not None else "单日"
        chg_clr = (
            "red"
            if (chg_val is not None and chg_val > 0)
            else ("green" if (chg_val is not None and chg_val < 0) else "grey")
        )
        chg_s = _fmt_yi_smart(chg_val, signed=True)
        lines.append(
            f"<font color='grey'>沪深两融</font>  **{m_bal}** · {chg_lbl} <font color='{chg_clr}'>**{chg_s}**</font>"
        )
        if chg_val is not None and abs(chg_val) >= 5.0:
            margin_note = (
                f"；杠杆资金{chg_lbl}净流入 {chg_s}"
                if chg_val > 0
                else f"；杠杆资金{chg_lbl}净流出 {chg_s}"
            )

    if lines:
        els.append(
            _column_set(
                [_col([_md("\n".join(lines))], weight=1)],
                background_style="grey",
                flex_mode="none",
            )
        )
        if winners:
            style_desc = "、".join(winners)
            if "中小盘" in winners and "成长" in winners:
                take = f"近20日偏{style_desc}弹性风格，周内谨防高位拥挤轮切{margin_note}"
            elif "大盘" in winners and "红利" in winners:
                take = f"近20日偏{style_desc}防御风格，市场风险偏好趋保守{margin_note}"
            else:
                take = f"近20日风格偏向{style_desc}，顺应主线回踩布局{margin_note}"
            els.append(_insight_md(take))
        elif margin_note:
            els.append(_insight_md(margin_note.lstrip("；")))

    if styles:
        st_dt = str(styles[0].get("trade_date") or "")
        as_of = str(ms.get("as_of_date") or "")
        is_fresh = True
        if len(st_dt) >= 10 and len(as_of) >= 10:
            try:
                is_fresh = (
                    date.fromisoformat(as_of[:10]) - date.fromisoformat(st_dt[:10])
                ).days <= 5
            except ValueError:
                is_fresh = True
        if is_fresh:
            s_lines = [f"<font color='grey'>高胜率风格因子 Top 5（截至 {st_dt}）：</font>"]
            for idx, s in enumerate(styles[:5], 1):
                s_lines.append(
                    f"{idx}. **{s['style_name']}**  ·  {_style_rating(s.get('composite_score'))}"
                    f"  ·  {_crowd_badge(s.get('crowding_score'))}"
                    f"  <font color='grey'>(综合分 {_fmt_num(s.get('composite_score'), 1)})</font>"
                )
            els.append(_md("\n".join(s_lines)))
    return els


def _render_capital_flow_blocks(
    capital_flow: dict[str, Any] | None,
    *,
    include_lhb_table: bool = True,
    margin_only: bool = False,
) -> list[dict[str, Any]]:
    """Margin & optional LHB summary + 300px 3-col native LHB table + 1-line takeaway."""
    cf = capital_flow or {}
    margin = cf.get("margin") or {}
    lhb = cf.get("lhb") or {}

    if margin.get("available"):
        m_dt = str(margin.get("as_of_date") or "")[5:] or "最新"
        m_bal = _fmt_yi_smart(margin.get("balance_bn"))
        m_chg = _fmt_yi_smart(margin.get("change_bn"), signed=True)
        m_clr = "red" if (_f(margin.get("change_bn")) or 0) >= 0 else "green"
        left_md = (
            f"<font color='grey'>沪深两融余额（{m_dt}）</font>\n"
            f"**{m_bal}**  <font color='{m_clr}'>{m_chg}</font>"
        )
    else:
        left_md = "<font color='grey'>沪深两融余额</font>\n<font color='grey'>暂无最新记录</font>"

    if margin_only:
        els: list[dict[str, Any]] = [
            _column_set([_col([_md(left_md)])], background_style="grey", flex_mode="none")
        ]
        return els

    if lhb.get("available"):
        l_dt = str(lhb.get("as_of_date") or "")[5:] or "最新"
        l_cnt = int(lhb.get("row_count") or 0)
        l_net = _fmt_wan_smart(lhb.get("net_buy_total_mn"), signed=True)
        l_clr = "red" if (_f(lhb.get("net_buy_total_mn")) or 0) >= 0 else "green"
        right_md = (
            f"<font color='grey'>全量龙虎榜（{l_dt} · {l_cnt} 席）</font>\n"
            f"净买合计 <font color='{l_clr}'>**{l_net}**</font>"
        )
    else:
        right_md = "<font color='grey'>全量龙虎榜</font>\n<font color='grey'>当日尚未公布</font>"

    els = [
        _column_set(
            [_col([_md(left_md)]), _col([_md(right_md)])],
            background_style="grey",
            flex_mode="bisect",
        )
    ]

    top_buys = lhb.get("top_net_buy") or []
    if include_lhb_table and top_buys:
        rows = []
        for x in top_buys[:5]:
            rows.append(
                {
                    "name": f"**{str(x['name'])[:5]}**\n{_fmt_pct_colored(x.get('pct_chg'), 1)}",
                    "net": f"<font color='red'>**{_fmt_wan_smart(x.get('net_buy_mn'), signed=True)}**</font>",
                    "tag": str(x.get("tag") or "资金上榜")[:6],
                }
            )
        els.append(
            _table(
                columns=[
                    {
                        "name": "name",
                        "display_name": "龙虎榜净买",
                        "data_type": "lark_md",
                        "horizontal_align": "left",
                        "width": "104px",
                    },
                    {
                        "name": "net",
                        "display_name": "净买额",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "96px",
                    },
                    {
                        "name": "tag",
                        "display_name": "上榜亮点",
                        "data_type": "text",
                        "horizontal_align": "left",
                        "width": "100px",
                    },
                ],
                rows=rows,
                page_size=5,
                row_height="middle",
            )
        )
        top_sells = lhb.get("top_net_sell") or []
        if top_sells:
            s_txt = "  ·  ".join(
                f"{x['name']} <font color='green'>{_fmt_wan_smart(x.get('net_buy_mn'), signed=True)}</font>"
                for x in top_sells[:3]
            )
            els.append(_md(f"<font color='grey'>净卖前三：</font>{s_txt}"))

    etf_flow = cf.get("etf_flow") or {}
    if etf_flow.get("available"):

        def _short_etf_name(raw_nm: str) -> str:
            nm_s = str(raw_nm or "").strip()
            idx = nm_s.upper().find("ETF")
            if idx >= 0:
                return nm_s[: idx + 3]
            return nm_s[:8]

        in_txt = " · ".join(
            f"{_short_etf_name(x['name'])}({x['vol_ratio']:.1f}x/{x['amount_yi']:.0f}亿)"
            for x in (etf_flow.get("top_inflow") or [])[:3]
        )
        out_txt = " · ".join(
            f"{_short_etf_name(x['name'])}({x['vol_ratio']:.1f}x/{x['amount_yi']:.0f}亿)"
            for x in (etf_flow.get("top_outflow") or [])[:2]
        )
        etf_lines: list[str] = []
        if in_txt:
            etf_lines.append(f"<font color='red'>**ETF流入**</font>  {in_txt}")
        if out_txt:
            etf_lines.append(f"<font color='green'>**ETF流出**</font>  {out_txt}")
        if etf_lines:
            els.append(_md("\n".join(etf_lines)))
    cf_insight = _analyze_capital_flow(cf)
    if cf_insight:
        els.append(_insight_md(cf_insight))
    return els


def _render_candidates_table(candidates: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Native Card 2.0 table for veto-filtered Top-5 strategy watchlist candidates (300px mobile-safe)."""
    if not candidates:
        return [_md("<font color='grey'>当前防御状态或无满足流动性/排雷条件的观察候选。</font>")]
    _strategy_short = {
        "低波价值红利": "低波红利",
        "右侧高弹性": "右侧弹性",
        "景气成长精选": "景气成长",
        "动量精选": "动量精选",
        "策略精选": "策略精选",
    }
    rows = []
    for c in candidates[:5]:
        sym_short = str(c.get("symbol") or "代码").split(".")[0]
        name = str(c.get("name") or sym_short)[:6]
        raw_tag = str(c.get("strategy_tag") or "策略精选").strip()
        short_tag = _strategy_short.get(raw_tag, raw_tag[:4])

        sector = str(c.get("sector") or "").strip()[:5]
        pe_ttm = _f(c.get("pe_ttm"))
        rr_ratio = _f(c.get("rr_ratio"))
        stop_px = _f(c.get("ref_stop_loss"))
        highlight = str(c.get("highlight") or "").strip()

        if not sector and "·" in highlight:
            sector = highlight.split("·", 1)[0].strip()[:5]
        industry_line = sector or (highlight[:5] if highlight else "优选")

        has_pe = pe_ttm is not None and 0 < pe_ttm <= 100
        has_stop = stop_px is not None and stop_px > 0
        stop_s = (
            (f"{stop_px:.2f}" if stop_px < 100 else f"{stop_px:.1f}")
            if has_stop and stop_px is not None
            else ""
        )

        if has_pe and has_stop and pe_ttm is not None:
            metric_line = f"PE{pe_ttm:.0f}·损{stop_s}"
        elif has_stop and rr_ratio is not None and rr_ratio > 0:
            metric_line = f"损{stop_s}·{rr_ratio:.1f}:1"
        elif has_stop:
            metric_line = f"参考止损 {stop_s}"
        elif has_pe and pe_ttm is not None:
            if rr_ratio is not None and rr_ratio > 0:
                metric_line = f"PE{pe_ttm:.0f}·{rr_ratio:.1f}:1"
            else:
                metric_line = f"PE {pe_ttm:.0f}"
        elif rr_ratio is not None and rr_ratio > 0:
            metric_line = f"盈亏比 {rr_ratio:.1f}:1"
        elif "·" in highlight:
            metric_line = highlight.split("·", 1)[1].strip()[:11]
        else:
            metric_line = (highlight or "已排雷")[:11]

        rows.append(
            {
                "stock": f"**{name}**\n<font color='blue'>{short_tag}</font>",
                "perf": f"**{_fmt_num(c.get('close'), 2)}**\n{_fmt_pct_colored(c.get('ret20_pct'), 1)}",
                "meta": f"{industry_line}\n<font color='grey'>{metric_line}</font>",
            }
        )
    return [
        _table(
            columns=[
                {
                    "name": "stock",
                    "display_name": "标的/策略",
                    "data_type": "lark_md",
                    "horizontal_align": "left",
                    "width": "96px",
                },
                {
                    "name": "perf",
                    "display_name": "现价/20日",
                    "data_type": "lark_md",
                    "horizontal_align": "right",
                    "width": "80px",
                },
                {
                    "name": "meta",
                    "display_name": "行业 / PE·止损",
                    "data_type": "lark_md",
                    "horizontal_align": "left",
                    "width": "124px",
                },
            ],
            rows=rows,
            page_size=5,
            row_height="middle",
        )
    ]


def _format_calendar_line(raw: str) -> str:
    """Format 'MM-DD  Event' with subtle grey date prefix."""
    txt = str(raw or "").strip()
    if len(txt) >= 7 and txt[2] == "-" and txt[:2].isdigit() and txt[3:5].isdigit():
        return f"· <font color='grey'>{txt[:5]}</font>  {txt[5:].strip()}"
    return f"· {txt}"


def _render_calendar_columns(cal: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Full-width stacked single-column grey container for themes/summits and macro/IPO schedule."""
    cal = cal or {}
    themes = cal.get("themes") or []
    macro = cal.get("macro") or []
    corp = cal.get("corporate") or []
    anchors = cal.get("next_anchors") or []
    if not themes and not macro and not corp:
        if anchors:
            anchor_txt = " · ".join(str(a).strip() for a in anchors[:2] if str(a).strip())
            return [
                _md(f"<font color='grey'>未来 7 日暂无重磅排期 · 下一关键节点：</font>{anchor_txt}")
            ]
        return [_md("<font color='grey'>未来 7 日暂无重磅宏观/产业排期。</font>")]

    col_els: list[dict[str, Any]] = []
    if themes:
        theme_lines = ["<font color='blue'>**定期热点 / 产业峰会**</font>"]
        for t in themes[:5]:
            theme_lines.append(_format_calendar_line(t))
        col_els.append(_md("\n".join(theme_lines)))

    if macro or corp:
        if col_els:
            col_els.append(_hr())
        sched_lines = ["<font color='orange'>**重磅宏观 & 新股排期**</font>"]
        for m in macro[:4]:
            sched_lines.append(_format_calendar_line(m))
        for c in corp[:2]:
            sched_lines.append(_format_calendar_line(c))
        col_els.append(_md("\n".join(sched_lines)))

    return [
        _column_set(
            [_col(col_els, weight=1)],
            background_style="grey",
            flex_mode="none",
        )
    ]


def _humanize_sleep_reason(raw: str) -> str:
    """Translate raw scheduler sleep reasons (English regime codes/lists) into clean Chinese."""
    txt = str(raw or "").strip()
    if not txt:
        return "待市场环境切换至顺风档自动复出"
    for prefix in ("红灯休眠：", "红灯休眠:", "黄灯休眠：", "环境休眠：", "休眠："):
        if txt.startswith(prefix):
            txt = txt[len(prefix) :].strip()

    def _repl_list(m: re.Match[str]) -> str:
        items = re.findall(r"'([^']+)'|\"([^\"]+)\"", m.group(0))
        labels: list[str] = []
        for a, b in items:
            zh = regime_zh(a or b)
            if zh not in labels:
                labels.append(zh)
        return f"「{' / '.join(labels)}」" if labels else m.group(0)

    txt = re.sub(r"\[[^\]]+\]", _repl_list, txt)
    for code, (zh, _, _) in sorted(REGIME_META.items(), key=lambda kv: -len(kv[0])):
        txt = re.sub(rf"\b{re.escape(code)}\b", f"「{zh}」", txt)
    txt = txt.replace("当前土壤 「", "当前「").replace("不满足顺风环境 ", "需切换至")
    txt = txt.replace("」 需切换至", "」，需切换至")
    if "需切换至" in txt and "复出" not in txt:
        txt += "时自动复出"
    return txt


def _round_alloc_to_100(
    eq: float, bond: float, gold: float, cash: float
) -> tuple[int, int, int, int]:
    """Largest-remainder integer rounding guaranteeing eq + bond + gold + cash == 100."""
    vals = [max(0.0, float(v)) for v in (eq, bond, gold, cash)]
    total = sum(vals)
    if total <= 1e-9:
        return (0, 0, 0, 0)
    scaled = [v * 100.0 / total for v in vals]
    floors = [int(x) for x in scaled]
    rem = 100 - sum(floors)
    order = sorted(range(4), key=lambda i: (scaled[i] - floors[i], scaled[i]), reverse=True)
    for i in order[:rem]:
        floors[i] += 1
    return (floors[0], floors[1], floors[2], floors[3])


def _analyze_seven_mandates(
    matrix_rows: list[dict[str, Any]],
    default_mandate_name: str,
    target_eq: float | None,
) -> str:
    """Deterministic 1-line cross-mandate takeaway (non-repetitive with top verdict)."""
    if not matrix_rows:
        return ""
    cross_eqs = [
        float(v)
        for r in matrix_rows
        if "跨资产" in str(r.get("group_zh") or "")
        for v in (_f(r.get("equity_pct")),)
        if v is not None
    ]
    parts: list[str] = []
    if len(cross_eqs) >= 2:
        lo_eq, hi_eq = round(min(cross_eqs)), round(max(cross_eqs))
        parts.append(f"跨资产组权益 {lo_eq}%–{hi_eq}% 控波为主")
    elif target_eq is not None:
        parts.append(f"主组合权益上限 {target_eq:.0f}%")

    tailwinds = [
        str(r.get("short_name") or "")
        for r in matrix_rows
        if str((r.get("wind_light") or {}).get("code") or "") == "tailwind"
        or "顺风" in str((r.get("wind_light") or {}).get("label") or "")
    ]
    ks_rows = [
        str(r.get("short_name") or "") for r in matrix_rows if r.get("kill_switch_triggered")
    ]
    if tailwinds:
        parts.append(f"仅「{'、'.join(tailwinds[:2])}」顺风进攻")
    else:
        parts.append("7 套组合均处中性或防守档，以控波为主")
    if ks_rows:
        parts.append(f"「{'、'.join(ks_rows[:2])}」触风控线建议点进核查")
    return "；".join(p for p in parts if p)


def _analyze_active_frameworks(
    active_matrix: list[dict[str, Any]],
    agg_buf: float,
) -> str:
    """Deterministic 1-line takeaway for active evergreen frameworks."""
    if not active_matrix:
        return f"当前防御空仓待机，预留 {agg_buf:.0f}% 防御缓冲"
    green_cnt = sum(
        1 for x in active_matrix if str(x.get("decay_status") or "GREEN_HEALTHY") == "GREEN_HEALTHY"
    )
    yellow_nms = [
        _short_fw_display_name(str(x.get("short_name") or x.get("name") or ""))
        for x in active_matrix
        if str(x.get("decay_status") or "") == "YELLOW_DECAY_WATCH"
    ]
    top_fw = max(
        active_matrix,
        key=lambda x: _f(x.get("agg_weight_pct")) or 0.0,
    )
    top_nm = _short_fw_display_name(str(top_fw.get("short_name") or top_fw.get("name") or "主策略"))
    base = (
        f"上场 {len(active_matrix)} 套（{green_cnt} 健康"
        + (f" / {len(yellow_nms)} 降权" if yellow_nms else "")
        + f"），「{top_nm}」占主仓并留 {agg_buf:.0f}% 缓冲"
    )
    if yellow_nms:
        return f"{base}；「{yellow_nms[0]}」表现转弱已自动半仓"
    return base


def _analyze_sector_rotation_20d(
    top5: list[dict[str, Any]] | None,
    bot5: list[dict[str, Any]] | None,
) -> str:
    """Deterministic 1-line 20D-vs-5D medium-term sector takeaway for weekly brief."""
    tops = list((top5 or [])[:5])
    bots = list((bot5 or [])[:5])
    if not tops and not bots:
        return ""
    top_nms = "、".join(str(x.get("name") or "") for x in tops[:2] if x.get("name"))
    bot_nms = "、".join(str(x.get("name") or "") for x in bots[:2] if x.get("name"))
    top_pullback = [
        str(x.get("name") or "")
        for x in tops[:3]
        if (_f(x.get("ret5_pct")) or 0.0) < 0.0 and x.get("name")
    ]
    bot_rebound = [
        str(x.get("name") or "")
        for x in bots[:3]
        if (_f(x.get("ret5_pct")) or 0.0) > 0.5 and x.get("name")
    ]
    parts: list[str] = []
    if top_nms:
        if top_pullback:
            parts.append(f"近20日主线{top_nms}领跑（{top_pullback[0]}近5日短线回踩）")
        else:
            parts.append(f"近20日主线{top_nms}延续强势")
    if bot_nms:
        if bot_rebound:
            parts.append(f"{bot_nms}居后但{bot_rebound[0]}近5日现反抽")
        else:
            parts.append(f"{bot_nms}中期持续承压，回避左侧接刀")
    return "；".join(parts)


_FW_SHORT_ALIAS: tuple[tuple[str, str], ...] = (
    ("国债 + 黄金危机避险盾", "国债黄金盾"),
    ("深度价值低波红利左侧", "低波红利"),
    ("成长高弹性波段顺势", "成长波段"),
    ("宏观全天候股债金动态平价", "全天候平价"),
    ("七维共振右侧趋势", "七维共振"),
    ("滚动多因子右侧高弹性主升浪", "多因子右侧主升"),
    ("双创/科技主线高弹性 ETF 右侧主升浪", "双创科技主升"),
    ("极端恐慌冰点左侧反击", "冰点左侧反击"),
    ("中小盘低波非流动性反转", "中小盘低波反转"),
    ("低波收口 + 量价背离启动", "低波收口启动"),
)


def _short_fw_display_name(raw: str) -> str:
    """Shorten evergreen/dormant framework names to clean 4–7 char Chinese labels."""
    txt = str(raw or "").strip()
    for pat, short in _FW_SHORT_ALIAS:
        if pat in txt:
            return short
    cleaned = (
        txt.replace("V3 ", "")
        .replace("LightGBM ", "")
        .replace(" + 5:1 盈亏比", "")
        .replace("股债金动态", "")
        .replace("危机避险盾", "避险盾")
        .replace("框架", "")
        .replace(" + ", "")
        .strip()
    )
    return cleaned[:7] or "策略框架"


def _humanize_kill_switch(raw: str) -> str:
    """Translate raw kill-switch strings to clean Chinese without English tokens/operators."""
    txt = str(raw or "").strip()
    if not txt:
        return ""
    txt = re.sub(r"[（(]\s*regime\s*=\s*bear\s*[）)]", "", txt, flags=re.IGNORECASE)
    txt = re.sub(
        r"电风扇高速期\s*[（(]\s*fan\s*>=\s*(\d+)\s*[）)]",
        r"板块轮动过快（≥ \1）",
        txt,
        flags=re.IGNORECASE,
    )
    txt = re.sub(
        r"[（(]\s*fan\s*>=\s*(\d+)\s*[）)]",
        r"（轮动 ≥ \1）",
        txt,
        flags=re.IGNORECASE,
    )
    txt = txt.replace("电风扇", "板块轮动").replace("泡沫温度", "估值温度")
    txt = txt.replace("MA60", "60日线").replace("MA20", "20日线")
    txt = (
        txt.replace(" 60日线 ", "60日线").replace(" 60日线", "60日线").replace("60日线 ", "60日线")
    )
    txt = (
        txt.replace(" 20日线 ", "20日线").replace(" 20日线", "20日线").replace("20日线 ", "20日线")
    )
    txt = txt.replace(">=", "≥").replace("<=", "≤")
    txt = re.sub(r"\s{2,}", " ", txt).strip()
    return txt


def _render_weekly_executive_box(
    *,
    ms: dict[str, Any],
    delta: dict[str, Any],
    switch_note: str,
    matrix_rows: list[dict[str, Any]],
    default_mandate_name: str,
    target_eq: float | None,
    sw1_top5: list[dict[str, Any]],
    margin: dict[str, Any],
    fallback_discipline: str = "",
) -> dict[str, Any]:
    """Build a true macro/weekly CIO 3-line executive verdict (free of single-day limit-up noise)."""
    soil = _f(ms.get("trend_score"))
    soil_wow = _f(delta.get("trend_score"))
    bub = _f(ms.get("bubble_temp_score"))
    erp = _f(ms.get("erp_spread"))
    med_pe = _f(ms.get("median_pe"))

    # Line 1: Weekly Regime & Valuation Stance
    tone_parts = [switch_note]
    if soil is not None:
        wow_s = f"（较上周 {soil_wow:+.1f}）" if soil_wow is not None else ""
        tone_parts.append(f"大盘趋势 {soil:.1f}{wow_s}")
    val_parts: list[str] = []
    if bub is not None:
        bub_lbl, _ = _bubble_band(bub)
        val_parts.append(f"估值温度 {bub:.1f} {bub_lbl}")
    if erp is not None:
        val_parts.append(f"股债ERP {erp:.2f}% {'权益偏优' if erp >= 1.5 else '股债中性'}")
    elif med_pe is not None and med_pe > 0:
        val_parts.append(f"全A中位PE {med_pe:.1f}x")
    line1 = "，".join(tone_parts) + (f"；{' · '.join(val_parts)}" if val_parts else "")

    # Line 2: Medium-Term Sector & Style + Margin Pulse
    lead_parts: list[str] = []
    top_nms = [str(x.get("name") or "") for x in (sw1_top5 or [])[:2] if x.get("name")]
    if top_nms:
        pullback = any((_f(x.get("ret5_pct")) or 0.0) < 0.0 for x in (sw1_top5 or [])[:2])
        lead_parts.append(
            f"近20日{'、'.join(top_nms)}领涨" + ("（近5日现回踩分化）" if pullback else "延续强势")
        )
    winners: list[str] = []
    gvv = _f(ms.get("growth_vs_value_20d"))
    lvs = _f(ms.get("large_vs_small_20d"))
    dvm = _f(ms.get("dividend_vs_micro_20d"))
    if gvv is not None:
        winners.append("成长" if gvv >= 0 else "价值")
    if lvs is not None:
        winners.append("大盘" if lvs >= 0 else "中小盘")
    if dvm is not None:
        winners.append("红利" if dvm >= 0 else "微盘")
    if winners:
        lead_parts.append(f"风格偏{'·'.join(winners)}")
    if margin and margin.get("available"):
        pts_5d = (margin.get("trend_10d") or [])[-5:]
        wk_sum = (
            sum(float(p["chg"]) for p in pts_5d if _f(p.get("chg")) is not None) if pts_5d else None
        )
        chg_v = wk_sum if wk_sum is not None else _f(margin.get("change_bn"))
        chg_tag = "近5日两融" if wk_sum is not None else "两融"
        if chg_v is not None and abs(chg_v) >= 5.0:
            dir_s = "净流入" if chg_v > 0 else "净流出"
            lead_parts.append(f"{chg_tag}{dir_s} {_fmt_yi_smart(chg_v, signed=True)}")
    line2 = "；".join(lead_parts) if lead_parts else "板块中期轮动延续，留意主线承接与高低切换"

    # Line 3: Weekly Allocation Cap & Action Discipline
    def_row = next((r for r in matrix_rows if r.get("is_default")), None)
    cfg_parts: list[str] = []
    if def_row:
        d_nm = str(def_row.get("short_name") or default_mandate_name or "主组合")
        d_eq = _f(def_row.get("equity_pct"))
        d_shield = (_f(def_row.get("bond_pct")) or 0.0) + (_f(def_row.get("gold_pct")) or 0.0)
        if d_eq is not None and d_shield > 0:
            cfg_parts.append(f"「{d_nm}」权益上限 {d_eq:.0f}%·债金缓冲 {d_shield:.0f}%")
        elif d_eq is not None:
            cfg_parts.append(f"「{d_nm}」权益上限 {d_eq:.0f}%")
    elif target_eq is not None:
        cfg_parts.append(f"权益上限控至 {target_eq:.0f}%")

    tailwinds = [
        str(r.get("short_name") or "")
        for r in matrix_rows
        if str((r.get("wind_light") or {}).get("code") or "") == "tailwind"
        or "顺风" in str((r.get("wind_light") or {}).get("label") or "")
    ]
    if tailwinds:
        cfg_parts.append(f"仅「{'、'.join(tailwinds[:2])}」顺风进攻")

    regime = str(ms.get("regime") or "range_chop")
    if regime in {"bull_main_wave", "bull"}:
        disc = "顺势持有核心主线，回踩均线加仓并上移止损"
    elif regime in {"bear", "panic_ice"}:
        disc = "债金压舱防守为主，严禁逆势抄底博反弹"
    else:
        disc = "周内逢主线回踩低吸，严控单票回撤与追高节奏"
    line3 = (
        "，".join(cfg_parts) + f"；{disc}"
        if cfg_parts
        else (fallback_discipline.replace(";", "；") or disc)
    )

    lines = [
        f"<font color='blue'>**定调**</font>  {line1}",
        f"<font color='orange'>**主线**</font>  {line2}",
        f"<font color='red'>**配置**</font>  {line3}",
    ]
    return _column_set([_col([_md("\n".join(lines))])], background_style="grey", flex_mode="none")


# ---------------------------------------------------------------------------
# 1. Weekly Allocation & 7-Mandate Switchboard Card (Sunday 19:30)
# ---------------------------------------------------------------------------


def build_weekly_allocation_card(
    brief: dict[str, Any],
    *,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build slimmed executive Feishu Card 2.0 for weekly CIO 7-mandate switchboard & frameworks.

    Ultimate slim weekly structure:
    - Main viewport: Weekly Macro Verdict + 4-col Macro KPI + 20D Trend ->
      (1) 7-Mandate Switchboard (compact 2-line stock/bond & gold/cash, 300px) + 4 drilldown buttons ->
      (2) 20D/5D Sectors + Style & Margin Pulse ->
      (3) Next-7D Calendar (shown when non-empty, dynamic numbering).
    - Collapsible bottom drawer: Active Evergreen Frameworks + Strategy Health + Dormant/Suspended + Kill-Switch + Audit.
    - Unified 2-line grey Portfolio + Risk Sweep box + single-line footer.
    """
    as_of = str(brief.get("as_of_date") or "最新")
    as_of_mmdd = as_of[5:] if len(as_of) >= 10 else as_of
    ms = brief.get("market_state") or {}
    delta = brief.get("market_delta_wow") or {}
    freshness = brief.get("data_freshness") or {}
    is_stale = bool(freshness.get("is_stale"))
    regime = str(ms.get("regime") or "range_chop")
    reg_zh = regime_zh(regime)
    prev_reg = str(delta.get("prev_regime") or "")
    switched = bool(prev_reg and prev_reg != regime)
    streak_days = delta.get("regime_streak_days")
    switch_note = (
        f"本周由{regime_zh(prev_reg)}切至{reg_zh}"
        if switched
        else (
            f"延续{reg_zh}第 {streak_days} 交易日"
            if streak_days is not None
            else f"当前维持{reg_zh}"
        )
    )

    is_degraded, degraded_els = _render_degraded_banner(brief)
    dual = brief.get("dual_profiles") or {}
    agg = dual.get("aggressive") or {}
    bal = dual.get("balanced") or {}
    seven_mandates = brief.get("seven_mandates") or brief.get("mandates_switchboard") or {}
    matrix_rows = seven_mandates.get("matrix_rows") or []
    default_mandate_obj = seven_mandates.get("default_mandate") or {}
    default_mandate_name = str(
        default_mandate_obj.get("short_name")
        or _MANDATE_SHORT_ZH.get(str(seven_mandates.get("default_mandate_id") or ""), "")
    )
    target_eq = _f(default_mandate_obj.get("equity_cap_pct"))
    if target_eq is None:
        for mr in matrix_rows:
            if mr.get("is_default"):
                target_eq = _f(mr.get("equity_pct"))
                if not default_mandate_name:
                    default_mandate_name = str(mr.get("short_name") or "")
                break
    if target_eq is None:
        target_eq = _f(agg.get("equity_pct"))

    portfolio = brief.get("portfolio_check") or {}
    has_critical, top_port_alerts, bottom_port_line = _render_portfolio_compact_or_alert(
        portfolio,
        default_mandate_name=default_mandate_name,
        target_equity_pct=target_eq,
    )
    sw1_top_20d = brief.get("sw1_top5") or []
    sw1_bot_20d = brief.get("sw1_bottom5") or []
    margin = (brief.get("capital_flow") or {}).get("margin") or {}

    elements: list[dict[str, Any]] = []
    elements.extend(degraded_els)
    elements.extend(top_port_alerts)
    if is_stale:
        elements.append(
            _md(
                f"<font color='orange'>**[提醒] 数据时效**：{freshness.get('warning_text') or f'行情停留在 {as_of}'}</font>"
            )
        )

    # Top Weekly Executive Verdict + 4-col Macro KPI (WoW) + 20D Trend Chart (with ↳ takeaway)
    elements.append(
        _render_weekly_executive_box(
            ms=ms,
            delta=delta,
            switch_note=switch_note,
            matrix_rows=matrix_rows,
            default_mandate_name=default_mandate_name,
            target_eq=target_eq,
            sw1_top5=sw1_top_20d,
            margin=margin,
            fallback_discipline=str(brief.get("action_discipline") or ""),
        )
    )
    elements.extend(_render_soil_kpi_columns(ms, delta, include_breadth_bar=False, mode="weekly"))
    elements.extend(_render_soil_trend_chart(brief.get("soil_trend_20d")))

    cn_nums = ("一", "二", "三", "四", "五", "六")
    sec_i = 0

    def _next_sec() -> str:
        nonlocal sec_i
        label = cn_nums[sec_i] if sec_i < len(cn_nums) else str(sec_i + 1)
        sec_i += 1
        return label

    # Section 1: CIO 7-Mandate Switchboard (300px 3-col table, zero truncation) + ↳ takeaway + 4 Buttons (2x2)
    elements.append(_hr())
    if matrix_rows:
        elements.append(
            _section_title(
                f"{_next_sec()}、CIO 7 大标准模型组合总控台", "原生指数口径 · 点按钮下钻调仓"
            )
        )
        m_rows: list[dict[str, Any]] = []
        for mr in matrix_rows[:7]:
            wl = mr.get("wind_light") or {}
            wl_color = str(wl.get("badge_color") or wl.get("text_color") or "blue")
            if wl_color == "green":
                wl_color = "blue"
            wl_lbl = str(wl.get("label") or "中性均衡")
            grp_raw = str(mr.get("group_zh") or "")
            grp_short = (
                "跨资产"
                if "跨资产" in grp_raw
                else ("偏股结构" if "偏股" in grp_raw or "权益" in grp_raw else grp_raw[:4])
            )
            sub_mandate = f"<font color='grey'>{grp_short or '标准组合'}</font>"

            m_eq = _f(mr.get("equity_pct"))
            m_bond = _f(mr.get("bond_pct"))
            m_gold = _f(mr.get("gold_pct"))
            m_cash = _f(mr.get("cash_pct"))
            if m_eq is not None and m_bond is not None:
                eq_i, bd_i, gd_i, cs_i = _round_alloc_to_100(
                    m_eq, m_bond, m_gold or 0.0, m_cash or 0.0
                )
                if bd_i == 0 and gd_i == 0 and cs_i == 0:
                    alloc_md = f"**股{eq_i}%**\n<font color='grey'>纯权益轮动</font>"
                else:
                    alloc_md = (
                        f"**股{eq_i} 债{bd_i}**\n" f"<font color='grey'>金{gd_i} 现{cs_i}</font>"
                    )
            else:
                alloc_md = str(mr.get("allocation_summary") or "均衡配置")

            rebal_raw = str(mr.get("rebalance_direction") or "维持").strip()
            if rebal_raw == "首次建仓基准":
                rebal_short = "目标配置"
            elif rebal_raw.startswith("防御减权益"):
                rebal_short = rebal_raw.replace("防御", "")[:9]
            elif rebal_raw.startswith("进攻加权益"):
                rebal_short = rebal_raw.replace("进攻", "")[:9]
            elif rebal_raw.startswith("结构换仓"):
                rebal_short = "结构换仓"
            elif rebal_raw == "仓位维持不变":
                rebal_short = "维持不变"
            else:
                rebal_short = rebal_raw[:8]
            if mr.get("kill_switch_triggered"):
                dir_sub = "<font color='orange'>触风控线</font>"
            else:
                dir_sub = f"<font color='grey'>{rebal_short}</font>"

            m_rows.append(
                {
                    "mandate": f"**{mr.get('short_name') or mr.get('name')}**\n{sub_mandate}",
                    "alloc": alloc_md,
                    "dir": f"<font color='{wl_color}'>**{wl_lbl}**</font>\n{dir_sub}",
                }
            )
        elements.append(
            _table(
                columns=[
                    {
                        "name": "mandate",
                        "display_name": "模型组合",
                        "data_type": "lark_md",
                        "horizontal_align": "left",
                        "width": "96px",
                    },
                    {
                        "name": "alloc",
                        "display_name": "股·债·金·现(%)",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "116px",
                    },
                    {
                        "name": "dir",
                        "display_name": "风向/调仓",
                        "data_type": "lark_md",
                        "horizontal_align": "left",
                        "width": "88px",
                    },
                ],
                rows=m_rows,
                page_size=7,
                row_height="middle",
            )
        )
        m_insight = _analyze_seven_mandates(matrix_rows, default_mandate_name, target_eq)
        if m_insight:
            elements.append(_insight_md(m_insight))
        pinned = seven_mandates.get("pinned_mandates") or [
            {"mandate_id": "macro_tactical", "short_name": "大类战术"},
            {"mandate_id": "global_multi_asset", "short_name": "全球配置"},
            {"mandate_id": "all_weather", "short_name": "全天候"},
            {"mandate_id": "sector_rotation", "short_name": "行业轮动"},
        ]
        pin_btns = [
            _button(
                f"组合·{p.get('short_name') or _MANDATE_SHORT_ZH.get(str(p.get('mandate_id')), '配置')}",
                callback_value={"rwb_action": "mandate", "mandate_id": str(p["mandate_id"])},
            )
            for p in pinned[:4]
            if p.get("mandate_id")
        ]
        elements.extend(_button_rows(pin_btns, max_per_row=2, balanced_four=True))
    else:
        elements.append(
            _section_title(
                f"{_next_sec()}、下周大类资产配置（穿透大类敞口）", "进攻主档 vs 稳健均衡档"
            )
        )
        alloc_rows = [
            {
                "asset": "**股票权益**",
                "agg": f"**{_fmt_num(agg.get('equity_pct'), 1, '%')}**{_fmt_delta((agg.get('delta') or {}).get('equity_pct'), 1)}",
                "bal": f"**{_fmt_num(bal.get('equity_pct'), 1, '%')}**{_fmt_delta((bal.get('delta') or {}).get('equity_pct'), 1)}",
            },
            {
                "asset": "国债 / 利率债",
                "agg": f"{_fmt_num(agg.get('bond_pct'), 1, '%')}{_fmt_delta((agg.get('delta') or {}).get('bond_pct'), 1)}",
                "bal": f"{_fmt_num(bal.get('bond_pct'), 1, '%')}{_fmt_delta((bal.get('delta') or {}).get('bond_pct'), 1)}",
            },
            {
                "asset": "黄金避险",
                "agg": f"{_fmt_num(agg.get('gold_pct'), 1, '%')}{_fmt_delta((agg.get('delta') or {}).get('gold_pct'), 1)}",
                "bal": f"{_fmt_num(bal.get('gold_pct'), 1, '%')}{_fmt_delta((bal.get('delta') or {}).get('gold_pct'), 1)}",
            },
            {
                "asset": "现金缓冲",
                "agg": f"{_fmt_num(agg.get('cash_pct'), 1, '%')}{_fmt_delta((agg.get('delta') or {}).get('cash_pct'), 1)}",
                "bal": f"{_fmt_num(bal.get('cash_pct'), 1, '%')}{_fmt_delta((bal.get('delta') or {}).get('cash_pct'), 1)}",
            },
        ]
        elements.append(
            _table(
                columns=[
                    {
                        "name": "asset",
                        "display_name": "资产大类",
                        "data_type": "lark_md",
                        "horizontal_align": "left",
                        "width": "104px",
                    },
                    {
                        "name": "agg",
                        "display_name": f"进攻 ({_fmt_num(agg.get('risk_multiplier'), 1, 'x')})",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "98px",
                    },
                    {
                        "name": "bal",
                        "display_name": f"均衡 ({_fmt_num(bal.get('risk_multiplier'), 1, 'x')})",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "98px",
                    },
                ],
                rows=alloc_rows,
                page_size=5,
            )
        )

    # Section 2: Medium-Term Sectors (20D/5D), Style Seesaw & Weekly Margin Pulse
    elements.append(_hr())
    elements.append(
        _section_title(f"{_next_sec()}、中期行业主线、风格与资金", "近20日涨跌 · 近5日累计")
    )
    elements.extend(_render_sector_dual_columns(sw1_top_20d, sw1_bot_20d, mode="20d"))
    sec20_insight = _analyze_sector_rotation_20d(sw1_top_20d, sw1_bot_20d)
    if sec20_insight:
        elements.append(_insight_md(sec20_insight))
    elements.extend(
        _render_style_rotation_block(brief.get("style_rotation_top5"), ms, margin=margin)
    )

    # Section 3 (Optional, dynamic numbering): Upcoming 7-Day Themes & Macro Calendar
    up_cal = brief.get("upcoming_calendar") or {}
    if any(up_cal.get(k) for k in ("themes", "macro", "corporate")):
        elements.append(_hr())
        elements.append(
            _section_title(f"{_next_sec()}、下周定期热点与重磅财经日历", "未来 7 日前瞻")
        )
        elements.extend(_render_calendar_columns(up_cal))

    # Collapsible Engine Drawer: Active Frameworks + Strategy Health + Dormant/Suspended + Kill-Switch + Audit
    active_matrix = brief.get("active_frameworks_matrix") or []
    dec_sum = brief.get("decay_summary") or {}
    dormant_groups = brief.get("dormant_breakdown") or {}
    env_sleep = dormant_groups.get("env_dormant") or []
    red_suspend = dormant_groups.get("decay_suspended") or []
    total_fw = int(
        dec_sum.get("frameworks_total") or (len(active_matrix) + len(env_sleep) + len(red_suspend))
    )
    verified = bool((brief.get("decay_meta_consistency") or {}).get("verified"))
    act_green = sum(
        1 for x in active_matrix if str(x.get("decay_status") or "GREEN_HEALTHY") == "GREEN_HEALTHY"
    )
    act_yellow = len(active_matrix) - act_green
    pat_tot = int(dec_sum.get("patterns_total") or 0)
    pat_grn = int(dec_sum.get("patterns_green") or 0)
    agg_buf = float(agg.get("cash_and_shield_weight") or 0.0) * 100.0
    bal_buf = float(bal.get("cash_and_shield_weight") or 0.0) * 100.0

    engine_els: list[dict[str, Any]] = []
    # Plain-language 1-line engine overview
    pat_part = f" · 技术形态 {pat_grn}/{pat_tot} 可用" if pat_tot else ""
    verify_clr = "blue" if verified else "red"
    verify_txt = "仓位核验通过" if verified else "仓位核验异常"
    engine_els.append(
        _md(
            f"<font color='grey'>引擎总览</font>  策略库 **{total_fw}** 套"
            f"（<font color='blue'>{act_green}健康</font>"
            + (f"·<font color='orange'>{act_yellow}降权</font>" if act_yellow else "")
            + f"·{len(env_sleep)}暂休·<font color='red'>{len(red_suspend)}停用</font>）"
            f"{pat_part} · <font color='{verify_clr}'>{verify_txt}</font>"
        )
    )

    kill_lines: list[str] = []
    if active_matrix:
        engine_els.append(_hr())
        act_lines = [
            f"**本周上场（{len(active_matrix)} 套 · 缓冲 进攻{agg_buf:.0f}% / 稳健{bal_buf:.0f}%）**"
        ]
        for item in active_matrix:
            d_st = str(item.get("decay_status") or "GREEN_HEALTHY")
            dot_clr = "orange" if d_st == "YELLOW_DECAY_WATCH" else "blue"
            light = DECAY_LIGHT_BADGE.get(d_st, "<font color='blue'>健康</font>")
            short_nm = _short_fw_display_name(
                str(item.get("short_name") or item.get("name") or "常胜框架")
            )
            dd_v = _f(item.get("oos_max_dd_pct"))
            dd_s = f"{abs(dd_v):.1f}%" if dd_v is not None else "--"
            act_lines.append(
                f"<font color='{dot_clr}'>•</font> **{short_nm}** {light} · "
                f"进攻 **{_fmt_num(item.get('agg_weight_pct'), 1, '%')}** / 稳健 {_fmt_num(item.get('bal_weight_pct'), 1, '%')}\n"
                f"　<font color='grey'>实测年化 {_fmt_num(item.get('oos_cagr_pct'), 1, '%', signed=True)} · "
                f"夏普 {_fmt_num(item.get('oos_sharpe'), 2)} · 最大回撤 {dd_s}</font>"
            )
            ks_clean = _humanize_kill_switch(str(item.get("kill_switch_rule") or ""))
            if ks_clean:
                kill_lines.append(f"· **{short_nm}**：{ks_clean}")
        engine_els.append(_md("\n".join(act_lines)))
        fw_insight = _analyze_active_frameworks(active_matrix, agg_buf)
        if fw_insight:
            engine_els.append(_insight_md(fw_insight))

    if env_sleep:
        engine_els.append(_hr())
        env_lines = [
            f"**行情不合 · 暂休（{len(env_sleep)} 套）**  <font color='grey'>策略健康，待顺风自动复出</font>"
        ]
        for item in env_sleep:
            nm = _short_fw_display_name(
                str(item.get("short_name") or item.get("name") or "休眠策略")
            )
            reason_zh = _humanize_sleep_reason(str(item.get("sleep_reason") or ""))
            dd_v = _f(item.get("oos_max_dd_pct"))
            dd_s = f"{abs(dd_v):.1f}%" if dd_v is not None else "--"
            env_lines.append(
                f"<font color='blue'>•</font> **{nm}**\n"
                f"　<font color='grey'>实测年化 {_fmt_num(item.get('oos_cagr_pct'), 1, '%', signed=True)} · "
                f"夏普 {_fmt_num(item.get('oos_sharpe'), 2)} · 最大回撤 {dd_s}</font>\n"
                f"　<font color='grey'>原因：{reason_zh}</font>"
            )
        engine_els.append(_md("\n".join(env_lines)))

    if red_suspend:
        engine_els.append(_hr())
        red_lines = [
            f"**实测不及格 · 停用（{len(red_suspend)} 套）**  <font color='grey'>夏普 < 0.05 或回撤 > 35% 归零</font>",
        ]
        for item in red_suspend:
            nm = _short_fw_display_name(
                str(item.get("short_name") or item.get("name") or "停用策略")
            )
            dd_v = _f(item.get("oos_max_dd_pct"))
            dd_s = f"{abs(dd_v):.1f}%" if dd_v is not None else "--"
            red_lines.append(
                f"<font color='red'>•</font> **{nm}**\n"
                f"　<font color='grey'>实测年化 {_fmt_num(item.get('oos_cagr_pct'), 1, '%', signed=True)} · "
                f"夏普 {_fmt_num(item.get('oos_sharpe'), 2)} · 最大回撤 {dd_s}</font>"
            )
        engine_els.append(_md("\n".join(red_lines)))

    if kill_lines:
        engine_els.append(_hr())
        engine_els.append(_md("**撤退风控红线**\n" + "\n".join(kill_lines)))

    wiki_audit = brief.get("wiki_audit") or {}
    if wiki_audit or brief.get("written_file"):
        engine_els.append(_hr())
        audit_lines: list[str] = []
        if wiki_audit:
            audit_lines.append(
                f"**研究湖巡检**：SQLite {wiki_audit.get('sqlite_quick_check', '正常')} · "
                f"节点 {wiki_audit.get('nodes_count', 0)} / 边 {wiki_audit.get('edges_count', 0)}"
            )
        if brief.get("written_file"):
            audit_lines.append(f"<font color='grey'>Markdown 留档：{brief['written_file']}</font>")
        engine_els.append(_md("\n".join(audit_lines)))

    elements.append(_hr())
    if active_matrix or env_sleep or red_suspend or kill_lines or wiki_audit:
        elements.append(
            _collapsible(
                f"展开查看：策略引擎明细（{len(active_matrix)}上场·{len(env_sleep)}暂休·{len(red_suspend)}停用）与风控红线",
                engine_els,
                expanded=False,
            )
        )

    # Unified 2-line Grey Bottom Panel (Portfolio + Risk Sweep) & Compact Single-Line Footer
    elements.extend(
        _render_bottom_portfolio_panel(bottom_port_line, brief.get("personal_risk_events"))
    )

    footer_note = f"周度配置 {as_of_mmdd} · PIT 研究湖 · 仅供参考"
    elements.extend(_footer_actions(cockpit_url, footer_note, refresh_tier="weekly"))

    tags: list[tuple[str, str]] = [("周报", "purple"), (reg_zh, regime_tag_color(regime))]
    if is_degraded:
        tags.append(("数据降级", "red"))
    elif is_stale:
        tags.append(("数据滞后", "orange"))
    elif has_critical:
        tags.append(("持仓预警", "red"))

    def_shield_pct: float | None = None
    for mr in matrix_rows:
        if mr.get("is_default"):
            def_shield_pct = (_f(mr.get("bond_pct")) or 0.0) + (_f(mr.get("gold_pct")) or 0.0)
            break
    erp_v = _f(ms.get("erp_spread"))
    sub_parts: list[str] = []
    if target_eq is not None:
        sub_parts.append(f"权益上限 {target_eq:.0f}%")
    if def_shield_pct is not None and def_shield_pct > 0:
        sub_parts.append(f"债金缓冲 {def_shield_pct:.0f}%")
    if erp_v is not None:
        sub_parts.append(f"股债ERP {erp_v:.2f}%")
    elif active_matrix:
        sub_parts.append(f"上场 {len(active_matrix)} 套策略")
    wk_subtitle = " · ".join(sub_parts) if sub_parts else f"上场 {len(active_matrix)} 套策略"
    return _card_shell(
        title=f"RWB 周度配置 · {as_of_mmdd}",
        subtitle=wk_subtitle,
        template="red" if (has_critical or is_degraded) else "purple",
        tags=tags,
        elements=elements,
    )


# ---------------------------------------------------------------------------
# 2. Daily Post-Close Full Review Card (Trading Day 17:15)
# ---------------------------------------------------------------------------


def build_daily_post_close_card(
    brief: dict[str, Any],
    *,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build executive Feishu Card 2.0 for daily post-close review.

    Topic 1 slimming:
    - Compresses dual-profile block into 1-line reference equity cap (full breakdown in weekly).
    - Uses 1-line portfolio summary unless stop-loss alert triggers top banner.
    - Fixes `refresh_tier="daily_post_close"` (previously mismatched `"post_close"`).
    """
    as_of = str(brief.get("as_of_date") or "最新")
    ms = brief.get("market_state") or {}
    delta = brief.get("market_delta_dod") or {}
    freshness = brief.get("data_freshness") or {}
    is_stale = bool(freshness.get("is_stale"))
    regime = str(ms.get("regime") or "range_chop")
    reg_zh = regime_zh(regime)
    prev_reg = str(delta.get("prev_regime") or "")
    streak_days = delta.get("regime_streak_days")
    switch_note = (
        f"今日由{regime_zh(prev_reg)}新切"
        if prev_reg and prev_reg != regime
        else (f"连续第 {streak_days} 交易日" if streak_days is not None else f"维持{reg_zh}")
    )

    is_degraded, degraded_els = _render_degraded_banner(brief)
    dual = brief.get("dual_profiles") or {}
    agg = dual.get("aggressive") or {}
    default_mandate_name = str(brief.get("default_mandate_name") or "")
    target_eq = _f(brief.get("default_mandate_equity_cap")) or _f(agg.get("equity_pct"))

    portfolio = brief.get("portfolio_check") or {}
    has_critical, top_port_alerts, bottom_port_line = _render_portfolio_compact_or_alert(
        portfolio,
        default_mandate_name=default_mandate_name,
        target_equity_pct=target_eq,
    )

    elements: list[dict[str, Any]] = []
    elements.extend(degraded_els)
    elements.extend(top_port_alerts)
    if is_stale:
        elements.append(
            _md(
                f"<font color='orange'>**[提醒] 数据时效**：{freshness.get('warning_text') or f'行情停留在 {as_of}'}</font>"
            )
        )

    # Top Executive Verdict + 2x2 Soil KPI + Short-Term Sentiment Cycle + 20D VChart
    elements.append(
        _render_executive_box(
            brief.get("narrative"),
            switch_note=switch_note,
            fallback_discipline=str(brief.get("risk_discipline") or ""),
            cio_verdict=brief.get("cio_verdict"),
            anomaly_radar=brief.get("anomaly_radar"),
        )
    )
    elements.extend(
        _render_soil_kpi_columns(ms, delta, include_breadth_bar=False, mode="post_close")
    )
    # Compact 2-line Breadth & Short-Term Emotion Grey Panel (zero repetition of broken-board rate)
    up_r = _f(ms.get("breadth_up_ratio"))
    m20_r = _f(ms.get("pct_above_ma20"))
    m60_r = _f(ms.get("pct_above_ma60"))
    consec_v = ms.get("consec_limit_up_count")
    ld_v = ms.get("limit_down_count")
    b_parts: list[str] = []
    if up_r is not None:
        b_parts.append(f"上涨 **{up_r * 100.0:.1f}%**")
    if m20_r is not None:
        b_parts.append(f"MA20 **{m20_r * 100.0:.1f}%**")
    if m60_r is not None:
        b_parts.append(f"MA60 **{m60_r * 100.0:.1f}%**")
    if consec_v is not None and int(consec_v) > 0:
        b_parts.append(f"连板 <font color='red'>**{int(consec_v)}**</font>")
    if ld_v is not None:
        b_parts.append(f"跌停 <font color='green'>**{int(ld_v)}**</font>")

    pulse_lines: list[str] = []
    if b_parts:
        pulse_lines.append("<font color='blue'>**广度**</font>  " + " · ".join(b_parts))
    sc = brief.get("sentiment_cycle") or {}
    if sc.get("available"):
        sc_phase = str(sc.get("cycle_phase") or "中性")
        sc_clr = {
            "高潮": "red",
            "发酵": "red",
            "启动": "blue",
            "分歧": "orange",
            "退潮": "green",
            "冰点": "grey",
        }.get(sc_phase, "blue")
        ms_h = int(sc.get("max_streak") or 0)
        sc_leaders = "/".join((sc.get("streak_leaders") or [])[:2])
        streak_s = f"最高{ms_h}板" + (f"({sc_leaders})" if sc_leaders else "")
        promo_s = _fmt_num(sc.get("promotion_rate_pct"), 1, "%")
        prem_s = _fmt_pct_colored(sc.get("prev_lu_premium_pct"), 2)
        pulse_lines.append(
            f"<font color='orange'>**短线**</font>  <font color='{sc_clr}'>**{sc_phase}**</font>"
            f" · {streak_s} · 晋级 **{promo_s}** · 昨板溢价 {prem_s}"
        )
    if pulse_lines:
        elements.append(
            _column_set(
                [_col([_md("\n".join(pulse_lines))], weight=1)],
                background_style="grey",
                flex_mode="none",
            )
        )
    elements.extend(_render_soil_trend_chart(brief.get("soil_trend_20d")))

    # Section 1: Cross-Asset Closing Table (3-col 116/92/92px = 300px mobile-safe) + 1-line Takeaway
    elements.append(_hr())
    elements.append(_section_title("一、跨资产收盘总览", f"基准收盘：{as_of}"))
    cross = brief.get("cross_asset_perf") or []
    if cross:
        rows = []
        for x in cross[:10]:
            is_y = bool(x.get("is_yield"))
            nm = str(x.get("name") or x.get("symbol")).replace("收益率", "").strip()
            c_px = _fmt_num(x.get("close"), 2, "%" if is_y else "")
            rows.append(
                {
                    "name": f"**{nm}**\n<font color='grey'>{c_px}</font>",
                    "d1": (
                        _fmt_bp_colored(x.get("pct_chg"))
                        if is_y
                        else _fmt_pct_colored(x.get("pct_chg"), 2)
                    ),
                    "d5": (
                        _fmt_bp_colored(x.get("ret5_pct"))
                        if is_y
                        else _fmt_pct_colored(x.get("ret5_pct"), 2)
                    ),
                }
            )
        elements.append(
            _table(
                columns=[
                    {
                        "name": "name",
                        "display_name": "指数/收盘",
                        "data_type": "lark_md",
                        "horizontal_align": "left",
                        "width": "116px",
                    },
                    {
                        "name": "d1",
                        "display_name": "今日",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "92px",
                    },
                    {
                        "name": "d5",
                        "display_name": "近5日",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "92px",
                    },
                ],
                rows=rows,
                page_size=10,
                row_height="middle",
            )
        )
        cross_insight = _analyze_broad_indices(cross)
        if cross_insight:
            elements.append(_insight_md(cross_insight))

    # Section 2: SW1 Intraday Sector Rotation (vertically stacked grey panel) + 1-line 1D vs 5D Takeaway
    elements.append(_hr())
    elements.append(_section_title("二、申万行业轮动", "今日涨跌 · 近5日累计"))
    sw1_top_1d = brief.get("sw1_top5_1d") or []
    sw1_bot_1d = brief.get("sw1_bottom5_1d") or []
    elements.extend(_render_sector_dual_columns(sw1_top_1d, sw1_bot_1d, mode="1d"))
    sec_insight, _ = _analyze_sector_rotation(sw1_top_1d, sw1_bot_1d)
    if sec_insight:
        elements.append(_insight_md(sec_insight))

    # Section 3: Hot Limit-Up Themes Table (300px mobile-safe) + 1-line Takeaway
    elements.append(_hr())
    elements.append(_section_title("三、今日涨停热点主线", "已剔除 ST 与排雷股"))
    hot_themes = brief.get("hot_themes")
    elements.extend(_render_hot_themes_table(hot_themes))
    ht_insight = _analyze_hot_themes(hot_themes)
    if ht_insight:
        elements.append(_insight_md(ht_insight))

    # Section 4: Real-Time Style Seesaw
    elements.append(_hr())
    elements.append(_section_title("四、风格轮动剪刀差", "近20日相对强弱"))
    elements.extend(_render_style_rotation_block(brief.get("style_rotation_top5"), ms))

    # Section 5: Margin & Full LHB Capital Flow (300px 3-col table) + 1-line Takeaway
    elements.append(_hr())
    elements.append(_section_title("五、资金与筹码情绪", "两融余额 + 龙虎榜 + ETF"))
    elements.extend(_render_capital_flow_blocks(brief.get("capital_flow"), include_lhb_table=True))

    # Section 6: Tomorrow Watchlist (300px PE·止损 table) + 1-line Takeaway + Quick Buttons
    elements.append(_hr())
    elements.append(_section_title("六、明日策略观察池（Top 5）", "7维共振 · 已排雷"))
    elements.extend(_render_candidates_table(brief.get("strategy_candidates")))
    cand_insight = _analyze_strategy_candidates(brief.get("strategy_candidates"))
    if cand_insight:
        elements.append(_insight_md(cand_insight))
    elements.extend(_render_watchlist_quick_actions(brief.get("strategy_candidates")))

    # Section 7: Compact Personal Portfolio Summary + Risk Scanner
    elements.append(_hr())
    elements.extend(
        _render_bottom_portfolio_panel(bottom_port_line, brief.get("personal_risk_events"))
    )

    # Collapsible Sync & Archive Details
    detail_els: list[dict[str, Any]] = []
    sync_summary = brief.get("sync_summary") or {}
    if sync_summary:
        detail_els.append(
            _md(
                f"盘后同步：A股/宽基 {sync_summary.get('market_sync_status', '正常')}  ｜  "
                f"债金 {sync_summary.get('bond_sync_status', '正常')}  ｜  "
                f"L1 队列 {sync_summary.get('l1_scheduled', 0)} / L2 队列 {sync_summary.get('l2_scheduled', 0)}"
            )
        )
    if brief.get("written_file"):
        detail_els.append(_md(f"<font color='grey'>Markdown 归档：{brief['written_file']}</font>"))
    if detail_els:
        elements.append(
            _collapsible("展开查看：盘后数据同步与归档路径", detail_els, expanded=False)
        )

    as_of_mmdd = as_of[5:] if len(as_of) >= 10 else as_of
    footer_note = f"盘后复盘 {as_of_mmdd} · PIT 研究湖 · 仅供参考"
    elements.extend(_footer_actions(cockpit_url, footer_note, refresh_tier="daily_post_close"))

    tags: list[tuple[str, str]] = [("盘后", "indigo"), (reg_zh, regime_tag_color(regime))]
    if is_degraded:
        tags.append(("数据降级", "red"))
    elif is_stale:
        tags.append(("数据滞后", "orange"))
    elif has_critical:
        tags.append(("持仓告警", "red"))

    post_subtitle = (
        f"基线 {as_of_mmdd} · 权益上限 {target_eq:.0f}%，收盘复盘"
        if target_eq is not None
        else f"基线 {as_of_mmdd} · 收盘复盘与明日策略"
    )
    return _card_shell(
        title=f"RWB 盘后复盘 · {as_of_mmdd}",
        subtitle=post_subtitle,
        template="red" if (has_critical or is_degraded) else "indigo",
        tags=tags,
        elements=elements,
    )


# ---------------------------------------------------------------------------
# 3. Pre-Market Overnight Briefing Card (Trading Day 08:30)
# ---------------------------------------------------------------------------


def build_pre_market_card(
    brief: dict[str, Any],
    *,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build slimmed executive Feishu Card 2.0 for pre-market overnight briefing.

    Topic 1 slimming:
    - Removes yesterday's limit-up table, yesterday's full LHB table, and yesterday's 20D style table.
    - Focuses on overnight global pricing (with `休市·MM-DD` date badge), overnight flash news,
      7D macro/summit calendar, 10D margin flow chart, today's Top 5 watchlist, and 1-line portfolio anchor.
    """
    trade_date = str(brief.get("trade_date") or "今日")
    ms = brief.get("market_state") or {}
    regime = str(ms.get("regime") or "range_chop")
    reg_zh = regime_zh(regime)

    is_degraded, degraded_els = _render_degraded_banner(brief)
    agg = (brief.get("dual_profiles") or {}).get("aggressive") or {}
    default_mandate_name = str(brief.get("default_mandate_name") or "")
    target_eq = _f(brief.get("default_mandate_equity_cap")) or _f(agg.get("equity_pct"))

    portfolio = brief.get("portfolio_check") or {}
    has_critical, top_port_alerts, bottom_port_line = _render_portfolio_compact_or_alert(
        portfolio,
        default_mandate_name=default_mandate_name,
        target_equity_pct=target_eq,
    )

    elements: list[dict[str, Any]] = []
    elements.extend(degraded_els)
    elements.extend(top_port_alerts)

    # Top Executive Summary + 2x2 Soil Baseline
    elements.append(
        _render_executive_box(
            brief.get("narrative"),
            switch_note=f"承接 {ms.get('as_of_date', '最近')} 土壤底色",
            fallback_discipline=str(brief.get("opening_discipline") or ""),
            live_label="隔夜外盘定调",
            cio_verdict=brief.get("cio_verdict"),
            anomaly_radar=brief.get("anomaly_radar"),
        )
    )
    elements.extend(_render_soil_kpi_columns(ms, include_breadth_bar=False, mode="pre_market"))

    # Section 1: Overnight Global Markets (Table 1/2 <=10 rows so zero iPhone pagination + 1-line yield anchor)
    elements.append(_hr())
    overnight = brief.get("overnight_markets") or []
    norm_dates = [
        str(x.get("as_of") or "").replace("/", "-")[:10] for x in overnight if x.get("as_of")
    ]
    base_dt = max(norm_dates) if norm_dates else str(ms.get("as_of_date") or trade_date)
    elements.append(_section_title("一、隔夜外盘与跨资产定价", f"基准收盘：{base_dt}"))
    if overnight:
        price_items = [x for x in overnight if not x.get("is_yield")]
        yield_items = [x for x in overnight if x.get("is_yield")]

        def _is_multi_day_closed(item: dict[str, Any], d_str: str) -> bool:
            if item.get("market_closed"):
                return True
            if not d_str or not base_dt or d_str >= base_dt:
                return False
            try:
                return (date.fromisoformat(base_dt) - date.fromisoformat(d_str)).days >= 2
            except ValueError:
                return False

        if price_items:
            rows = []
            for x in price_items[:10]:
                d_str = str(x.get("as_of") or "").replace("/", "-")[:10]
                nm = str(x.get("name") or x.get("symbol"))
                if _is_multi_day_closed(x, d_str):
                    mmdd = d_str[5:] if len(d_str) >= 10 else d_str
                    nm = f"{nm} (休·{mmdd})" if mmdd else f"{nm} (休)"
                is_fx = bool(x.get("is_fx"))
                rows.append(
                    {
                        "name": nm,
                        "price": _fmt_num(x.get("price"), 4 if is_fx else 2),
                        "chg": _fmt_pct_colored(x.get("pct_chg"), 2),
                    }
                )
            elements.append(
                _table(
                    columns=[
                        {
                            "name": "name",
                            "display_name": "跨资产基准",
                            "data_type": "text",
                            "horizontal_align": "left",
                            "width": "122px",
                        },
                        {
                            "name": "price",
                            "display_name": "最新价",
                            "data_type": "text",
                            "horizontal_align": "right",
                            "width": "90px",
                        },
                        {
                            "name": "chg",
                            "display_name": "涨跌幅",
                            "data_type": "lark_md",
                            "horizontal_align": "right",
                            "width": "82px",
                        },
                    ],
                    rows=rows,
                    page_size=10,
                )
            )
        if yield_items:
            y_parts: list[str] = []
            for yx in yield_items[:3]:
                ynm = str(yx.get("name") or yx.get("symbol")).replace("收益率", "").strip()
                ypx = _fmt_num(yx.get("price"), 2, "%")
                ybp = _fmt_bp_colored(yx.get("pct_chg"))
                y_parts.append(f"{ynm} **{ypx}** {ybp}")
            elements.append(_md("<font color='grey'>利率锚</font>  " + "  ·  ".join(y_parts)))
        overnight_insight = _analyze_overnight_markets(overnight)
        if overnight_insight:
            elements.append(_insight_md(overnight_insight))
    else:
        elements.append(_md("<font color='grey'>暂无隔夜外盘实时行情（已跳过裸爬外网）。</font>"))

    # Section 2: Overnight Flash News
    elements.append(_hr())
    elements.append(_section_title("二、隔夜重磅快讯与催化", "核心催化精选"))
    headlines = brief.get("overnight_news") or []
    if headlines:
        tag_color_map = {
            "央行": "red",
            "宏观": "orange",
            "政策": "orange",
            "科技": "blue",
            "科技AI": "blue",
            "公司": "grey",
            "海外": "purple",
            "消费": "green",
            "产业": "blue",
            "市场": "grey",
        }
        news_lines = []
        for item in headlines[:5]:
            tag = str(item.get("tag") or "市场")
            t_clr = tag_color_map.get(tag, "blue")
            raw_t = str(item.get("title") or "").strip()
            title_s = (raw_t[:53] + "…") if len(raw_t) > 54 else raw_t
            news_lines.append(f"<font color='{t_clr}'>**[{tag}]**</font> {title_s}")
        elements.append(_md("\n".join(news_lines)))
    else:
        elements.append(_md("<font color='grey'>暂无隔夜要闻抓取结果。</font>"))

    # Section 3: Upcoming 7D Macro & Industry Calendar
    elements.append(_hr())
    elements.append(_section_title("三、近期定期热点与宏观日历", "未来 7 日前瞻"))
    elements.extend(_render_calendar_columns(brief.get("today_calendar")))

    # Section 4: Today's Strategy Watchlist (Table 2/2) + 1-line Insight + Quick Diagnose + Compact Portfolio Box
    elements.append(_hr())
    elements.append(_section_title("四、今日策略观察机会（Top 5）", "7维共振 · 已排雷"))
    elements.extend(_render_candidates_table(brief.get("strategy_candidates")))
    cand_insight = _analyze_strategy_candidates(brief.get("strategy_candidates"))
    if cand_insight:
        elements.append(_insight_md(cand_insight))
    elements.extend(_render_watchlist_quick_actions(brief.get("strategy_candidates")))
    elements.append(_hr())
    elements.extend(
        _render_bottom_portfolio_panel(bottom_port_line, brief.get("personal_risk_events"))
    )

    base_as_of = str(ms.get("as_of_date") or trade_date)
    base_mmdd = base_as_of[5:] if len(base_as_of) >= 10 else base_as_of
    td_mmdd = trade_date[5:] if len(trade_date) >= 10 else trade_date
    footer_note = f"盘前早参 {td_mmdd} · 基线 {base_mmdd} · 仅供参考"
    elements.extend(_footer_actions(cockpit_url, footer_note, refresh_tier="pre_market"))

    tags: list[tuple[str, str]] = [("盘前", "blue"), (reg_zh, regime_tag_color(regime))]
    if is_degraded:
        tags.append(("数据降级", "red"))
    elif has_critical:
        tags.append(("持仓预警", "red"))

    pre_subtitle = (
        f"承接 {base_mmdd} 基线 · 权益上限 {target_eq:.0f}%，控仓轮动"
        if target_eq is not None
        else f"承接 {base_mmdd} 基线 · 隔夜定调与机会前瞻"
    )
    return _card_shell(
        title=f"RWB 盘前早参 · {trade_date[5:] if len(trade_date) >= 10 else trade_date}",
        subtitle=pre_subtitle,
        template="red" if (has_critical or is_degraded) else "blue",
        tags=tags,
        elements=elements,
    )


# ---------------------------------------------------------------------------
# 4. Midday Live Pulse Card (Trading Day 11:35) — 100% Morning Live Data
# ---------------------------------------------------------------------------


def build_midday_card(
    brief: dict[str, Any],
    *,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build executive Feishu Card 2.0 for midday live pulse & stop-loss safety check.

    Topic 1 & Topic 3A:
    - 100% morning live data (removes yesterday limit-up table, yesterday 20D style table, dual profile box).
    - Top 2x2 morning pulse KPI grid + 5 native broad indices table + morning sector diverging bar chart + afternoon discipline.
    """
    as_of = str(brief.get("as_of_time") or "盘中实时")
    pulse = brief.get("market_pulse") or {}
    indices = brief.get("indices") or []
    is_degraded, degraded_els = _render_degraded_banner(brief)

    agg = (brief.get("dual_profiles") or {}).get("aggressive") or {}
    default_mandate_name = str(brief.get("default_mandate_name") or "")
    target_eq = _f(brief.get("default_mandate_equity_cap")) or _f(agg.get("equity_pct"))

    portfolio = brief.get("portfolio_check") or {}
    has_critical, top_port_alerts, bottom_port_line = _render_portfolio_compact_or_alert(
        portfolio,
        default_mandate_name=default_mandate_name,
        target_equity_pct=target_eq,
    )

    elements: list[dict[str, Any]] = []
    elements.extend(degraded_els)
    elements.extend(top_port_alerts)

    # 1. Single-row 4-col flow Morning Pulse KPI Strip (4-char headers, semantic colored hero + line 3)
    ms = brief.get("market_state") or {}
    up_cnt = pulse.get("up_count")
    down_cnt = pulse.get("down_count")
    amt_bn = _f(pulse.get("amount_bn"))
    est_amt_bn = _f(pulse.get("estimated_full_day_bn")) or amt_bn
    vol_vs_yest = _f(pulse.get("volume_vs_yesterday_pct"))
    lu_live = pulse.get("limit_up_count")
    ld_live = pulse.get("limit_down_count")
    is_full = bool(pulse.get("is_full_day_actual"))
    is_base_vol = bool(pulse.get("is_baseline_turnover"))

    amt_val_txt = _fmt_yi_smart(est_amt_bn) if est_amt_bn is not None else "待开盘"
    amt_lbl, amt_clr = _turnover_band(
        est_amt_bn, vol_vs_yest, is_base_vol=is_base_vol, is_full=is_full
    )
    amt_hero = _kpi_hero(amt_val_txt, amt_clr)
    amt_sub = f"<font color='{amt_clr}'>{amt_lbl}</font>"

    pct_up: float | None = None
    if up_cnt is not None and down_cnt is not None and (int(up_cnt) + int(down_cnt)) > 0:
        pct_up = int(up_cnt) / (int(up_cnt) + int(down_cnt)) * 100.0
        b_clr = "red" if pct_up >= 60 else ("green" if pct_up < 40 else "blue")
        b_lbl = "普涨偏暖" if pct_up >= 60 else ("分化承压" if pct_up < 40 else "均衡震荡")
        b_main = _kpi_hero(f"{pct_up:.0f}% 涨", b_clr)
        b_sub = f"<font color='{b_clr}'>{b_lbl}</font>"
    else:
        b_main = _kpi_hero("待统计", "grey")
        b_sub = "<font color='grey'>涨跌分布</font>"

    lu_main, lu_lbl, lu_clr = _limit_heat_band(lu_live, ld_live)
    lu_sub = f"<font color='{lu_clr}'>{lu_lbl}</font>"

    fan = _f(ms.get("fan_rotation_speed"))
    soil = _f(ms.get("trend_score"))
    if fan is not None:
        fan_lbl, fan_clr = _fan_band(fan)
        cell4 = (
            f"<font color='grey'>板块轮动</font>\n"
            f"{_kpi_hero(f'{fan:.1f}', fan_clr)}\n"
            f"<font color='{fan_clr}'>{fan_lbl}</font>"
        )
    else:
        soil_lbl, soil_clr = _soil_band(soil)
        cell4 = (
            f"<font color='grey'>大盘趋势</font>\n"
            f"{_kpi_hero(_fmt_num(soil, 1), soil_clr)}\n"
            f"<font color='{soil_clr}'>{soil_lbl}</font>"
        )

    kpi_cells = [
        f"<font color='grey'>早盘量能</font>\n{amt_hero}\n{amt_sub}",
        f"<font color='grey'>涨跌分布</font>\n{b_main}\n{b_sub}",
        f"<font color='grey'>涨停跌停</font>\n{lu_main}\n{lu_sub}",
        cell4,
    ]
    elements.append(
        _column_set(
            [_col([_md(cell)], weight=1) for cell in kpi_cells],
            background_style="grey",
            flex_mode="flow",
        )
    )

    # 2. Morning 5 Native Broad Indices Table (122/90/82px = 294px mobile-safe) + 1-line Takeaway
    elements.append(_hr())
    elements.append(_section_title("一、核心宽基早盘表现"))
    if indices:
        rows = [
            {
                "name": str(x.get("name") or x.get("symbol")),
                "price": _fmt_num(x.get("price"), 2),
                "chg": _fmt_pct_colored(x.get("pct_chg"), 2),
            }
            for x in indices[:8]
        ]
        elements.append(
            _table(
                columns=[
                    {
                        "name": "name",
                        "display_name": "宽基指数",
                        "data_type": "text",
                        "horizontal_align": "left",
                        "width": "122px",
                    },
                    {
                        "name": "price",
                        "display_name": "早盘现价",
                        "data_type": "text",
                        "horizontal_align": "right",
                        "width": "90px",
                    },
                    {
                        "name": "chg",
                        "display_name": "早盘涨跌",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "82px",
                    },
                ],
                rows=rows,
                page_size=8,
            )
        )
        idx_insight = _analyze_broad_indices(indices)
        if idx_insight:
            elements.append(_insight_md(idx_insight))
    else:
        elements.append(_md("<font color='grey'>早盘宽基实时行情暂未返回。</font>"))

    # 3. Morning SW1 Sector Rotation (vertically stacked grey panel) + 1-line 1D vs 5D Takeaway
    elements.append(_hr())
    sec_is_base = bool(brief.get("sectors_is_baseline"))
    sec_sub = "基线涨跌 · 近5日累计" if sec_is_base else "早盘实时涨跌"
    elements.append(_section_title("二、早盘行业轮动", sec_sub))
    top_sec = brief.get("sectors_top5") or []
    bot_sec = brief.get("sectors_bottom5") or []
    sec_insight, sec_meta = _analyze_sector_rotation(top_sec, bot_sec)
    if top_sec or bot_sec:
        elements.extend(
            _render_sector_dual_columns(top_sec, bot_sec, mode="close" if sec_is_base else "live")
        )
        if sec_insight:
            elements.append(_insight_md(sec_insight))
    else:
        elements.append(_md("<font color='grey'>早盘行业涨跌统计等待开盘数据。</font>"))

    # 4. Afternoon Execution Playbook (3 crisp If-Then lines, zero repetition, zero orphan wraps)
    elements.append(_hr())
    elements.append(_section_title("三、下午应对纪律"))
    idx_pct_by_name = {
        str(x.get("name") or ""): _f(x.get("pct_chg"))
        for x in indices
        if _f(x.get("pct_chg")) is not None
    }
    cyb_pct = idx_pct_by_name.get("创业板指")
    ld_i_chk = int(ld_live or 0) if lu_live is not None else 0

    if has_critical:
        stance_txt = "触发风控红线 · 优先降仓防守，严禁向下摊平"
    elif pct_up is not None and pct_up < 40 and ld_i_chk >= 20:
        stance_txt = f"偏防守分化 · 仅 {pct_up:.0f}% 上涨且 {ld_i_chk} 跌停，亏钱效应扩散"
    elif pct_up is not None and pct_up >= 60 and ld_i_chk < 10:
        stance_txt = f"偏多头进攻 · {pct_up:.0f}% 普涨且跌停极少，做多窗口打开"
    elif fan is not None and fan >= 60:
        stance_txt = f"轮动震荡 · 电风扇偏快（{fan:.0f}），追高易吃面"
    else:
        stance_txt = f"中性震荡 · 当前基线 {regime_zh(ms.get('regime'))}，严守预设纪律"

    cap_txt = f"权益上限 {target_eq:.0f}%" if target_eq is not None else "既定仓位上限"
    if has_critical:
        cond_txt = f"持仓触及止损或排雷红线，立即按纪律减仓，严守{cap_txt}"
    elif cyb_pct is not None and cyb_pct <= -0.5:
        cond_txt = f"创业板未翻红且量能未放大前不加仓，严守{cap_txt}"
    elif pct_up is not None and pct_up >= 60 and (est_amt_bn is None or est_amt_bn >= 15000):
        cond_txt = f"量价配合良好，回踩分时均线可按{cap_txt}分批低吸"
    else:
        cond_txt = f"未见持续放量突破前不追脉冲拉升，严守{cap_txt}"

    action_parts: list[str] = []
    if sec_meta.get("style_tag") == "defensive":
        action_parts.append("红利防御不追高")
    elif sec_meta.get("top_names"):
        action_parts.append(f"强势{'、'.join(sec_meta['top_names'][:2])}只看回踩承接")
    if sec_meta.get("profit_taking"):
        action_parts.append(f"{'、'.join(sec_meta['profit_taking'][:2])}高位回吐等企稳")
    if sec_meta.get("persistent_weak"):
        action_parts.append(f"回避{'、'.join(sec_meta['persistent_weak'][:2])}阴跌")
    elif sec_meta.get("bot_names") and not sec_meta.get("profit_taking"):
        action_parts.append(f"规避{'、'.join(sec_meta['bot_names'][:2])}惯性走弱")
    action_txt = (
        "；".join(action_parts)
        if action_parts
        else str(brief.get("afternoon_discipline") or "跟踪下午量能配合与持仓止损安全垫")
    )

    mid_box_lines = [
        f"<font color='blue'>**定性**</font>  {stance_txt}",
        f"<font color='red'>**条件**</font>  {cond_txt}",
        f"<font color='orange'>**操作**</font>  {action_txt}",
    ]
    elements.append(
        _column_set(
            [_col([_md("\n".join(mid_box_lines))], weight=1)],
            background_style="grey",
            flex_mode="none",
        )
    )
    elements.extend(
        _render_bottom_portfolio_panel(bottom_port_line, brief.get("personal_risk_events"))
    )

    as_of_short = as_of[5:16] if len(as_of) >= 16 else as_of[:16]
    elements.extend(
        _footer_actions(
            cockpit_url,
            f"午盘快报 {as_of_short} · DataHub · 仅供参考",
            refresh_tier="midday",
        )
    )

    tags: list[tuple[str, str]] = [("午盘", "yellow")]
    if is_degraded:
        tags.append(("数据降级", "red"))
    if has_critical:
        tags.append(("止损/排雷警报", "red"))

    vol_prefix = "基线成交" if is_base_vol else ("全天成交" if is_full else "预估全天")
    cap_sub = (
        f"权益上限 {target_eq:.0f}%，半场巡检" if target_eq is not None else "半场脉搏与止损巡检"
    )
    mid_subtitle = (
        f"{vol_prefix} {amt_val_txt} · {cap_sub}"
        if est_amt_bn is not None
        else f"早盘实时追踪 · {cap_sub}"
    )
    return _card_shell(
        title=f"RWB 午盘快报 · {as_of_short}",
        subtitle=mid_subtitle,
        template="red" if (has_critical or is_degraded) else "yellow",
        tags=tags,
        elements=elements,
    )


# ---------------------------------------------------------------------------
# 5. Live Portfolio P&L & Stop-Loss Safety Cushion Card (Topic 2)
# ---------------------------------------------------------------------------


def _coerce_positions_from_raw_journal(
    items: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    """Fallback aggregator when `build_journal_list_card` is called with raw `list_decisions()` rows."""
    chronological = list(reversed(items))
    open_map: dict[str, dict[str, Any]] = {}
    closed: list[dict[str, Any]] = []
    for it in chronological:
        sym = str(it.get("symbol") or "").strip()
        if not sym:
            continue
        act = str(it.get("action") or "").strip().lower()
        env = it.get("snapshot_envelope") or {}
        px = _f(env.get("fill_price") or env.get("planned_price") or it.get("price"))
        stop = _f(it.get("stop_loss_price"))
        dt = str(it.get("trade_date") or "")
        if act == "buy":
            prev = open_map.get(sym)
            if prev and prev.get("avg_cost") and px:
                cnt = int(prev.get("buy_lots") or 1) + 1
                prev["avg_cost"] = round((float(prev["avg_cost"]) * (cnt - 1) + px) / cnt, 4)
                prev["buy_lots"] = cnt
                if stop is not None:
                    prev["stop_loss_price"] = stop
            else:
                open_map[sym] = {
                    "symbol": sym,
                    "name": str(it.get("name") or sym),
                    "sector_sw1": str(it.get("sector_sw1") or ""),
                    "avg_cost": px,
                    "current_price": _f(it.get("current_price") or it.get("latest_close")),
                    "stop_loss_price": stop,
                    "equal_weight": True,
                    "sizing_label": "等权",
                    "unrealized_pnl_pct": None,
                    "stop_cushion_pct": None,
                    "risk_light": "unknown",
                    "buy_lots": 1,
                    "first_buy_date": dt,
                }
        elif act == "sell" and sym in open_map:
            pos = open_map.pop(sym)
            realized = None
            if px and pos.get("avg_cost") and float(pos["avg_cost"]) > 0:
                realized = round((px / float(pos["avg_cost"]) - 1.0) * 100.0, 2)
            closed.append(
                {
                    "symbol": sym,
                    "name": pos["name"],
                    "avg_cost": pos["avg_cost"],
                    "sell_price": px,
                    "realized_pnl_pct": realized,
                    "close_date": dt,
                    "partial": False,
                }
            )
    open_list = list(open_map.values())
    for p in open_list:
        cur = _f(p.get("current_price"))
        cost = _f(p.get("avg_cost"))
        stop = _f(p.get("stop_loss_price"))
        if cur and cost and cost > 0:
            p["unrealized_pnl_pct"] = round((cur / cost - 1.0) * 100.0, 2)
        if cur and stop and stop > 0:
            cush = round((cur / stop - 1.0) * 100.0, 2)
            p["stop_cushion_pct"] = cush
            p["risk_light"] = "red" if cush <= 0 else ("amber" if cush < 3.0 else "green")
    return (
        open_list,
        closed,
        {
            "open_count": len(open_list),
            "closed_count": len(closed),
            "equal_weight_mode": True,
            "portfolio_pnl_pct": None,
            "today_pnl_pct": None,
            "min_stop_cushion_pct": None,
            "worst_risk_light": "empty" if not open_list else "unknown",
            "concentration_warnings": [],
        },
    )


def build_journal_list_card(
    items: list[dict[str, Any]] | None = None,
    *,
    portfolio: dict[str, Any] | None = None,
    closed_trades: list[dict[str, Any]] | None = None,
    risk_events: list[dict[str, Any]] | None = None,
    mandate_reconcile: dict[str, Any] | None = None,
    default_mandate_name: str = "",
    target_equity_cap: float | None = None,
    degraded: bool = False,
    degraded_reason: str = "",
    as_of_time: str = "",
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build Topic 2 Live Portfolio P&L & Stop-Loss Safety Cushion Card (upgraded from journal list)."""
    if portfolio is not None:
        open_positions = list(portfolio.get("open_positions") or portfolio.get("positions") or [])
        closed = list(
            closed_trades if closed_trades is not None else (portfolio.get("closed_trades") or [])
        )
        summary = dict(portfolio.get("summary") or {})
    else:
        open_positions, closed, summary = _coerce_positions_from_raw_journal(items or [])
        if closed_trades is not None:
            closed = list(closed_trades)

    is_degraded, degraded_els = _render_degraded_banner(
        {"degraded": degraded, "degraded_reason": degraded_reason}
    )

    cap_val = _f(target_equity_cap)
    if cap_val is None and mandate_reconcile:
        cap_val = _f((mandate_reconcile.get("target_asset_weights") or {}).get("equity"))
    if cap_val is None:
        cap_val = _f(summary.get("target_equity_pct"))

    # Empty-state experience (Detail #11)
    if not open_positions:
        cap_hint = (
            f"当前默认主组合（{default_mandate_name or '模型组合'}）建议权益上限 **{cap_val:.0f}%**。"
            if cap_val is not None
            else ""
        )
        elements: list[dict[str, Any]] = [
            *degraded_els,
            _column_set(
                [
                    _col(
                        [
                            _md(
                                "<font color='blue'>**当前空仓（现金 100%）**</font>\n"
                                f"{cap_hint}\n"
                                "发送 /rwb buy 300308 120 100股 止损 108 即可建仓并开启实时浮盈亏与止损安全垫监控。"
                            )
                        ]
                    )
                ],
                background_style="grey",
                flex_mode="none",
            ),
        ]
        if closed:
            c_lines = [
                f"• **{c.get('name') or c.get('symbol')}** · 卖出 {_fmt_num(c.get('sell_price'), 2)} · "
                f"实现盈亏 {_fmt_pct_colored(c.get('realized_pnl_pct'), 1)} <font color='grey'>({c.get('close_date', '')})</font>"
                for c in closed[:8]
            ]
            elements.append(
                _collapsible(
                    f"历史已平仓记录（{len(closed)} 笔）",
                    [_md("\n".join(c_lines))],
                    expanded=False,
                )
            )
        elements.extend(
            _footer_actions(
                cockpit_url,
                f"实时持仓监控 · {as_of_time or '按需查询'}",
                extra_buttons=[
                    _button(
                        "实时刷新持仓",
                        callback_value={"rwb_action": "positions"},
                        btn_type="primary",
                    ),
                    _button("自选雷达", callback_value={"rwb_action": "watch"}),
                ],
            )
        )
        return _card_shell(
            title="RWB 持仓风控 · 空仓",
            subtitle="当前空仓（安全 100%）",
            template="red" if is_degraded else "blue",
            tags=[("空仓安全", "blue")] + ([("数据降级", "red")] if is_degraded else []),
            elements=elements,
        )

    # Active open positions view
    worst_light = str(summary.get("worst_risk_light") or "unknown")
    has_red = worst_light == "red" or any(
        p.get("risk_light") == "red" or p.get("stop_breached") or p.get("is_vetoed")
        for p in open_positions
    )
    has_amber = (not has_red) and (
        worst_light == "amber"
        or any(p.get("risk_light") == "amber" or p.get("stop_near") for p in open_positions)
    )
    alert_cnt = sum(
        1
        for p in open_positions
        if p.get("risk_light") in {"red", "amber"}
        or p.get("stop_breached")
        or p.get("stop_near")
        or p.get("is_vetoed")
    )
    if has_red:
        header_tpl = "red"
        header_tag = ("触线告警", "red")
        status_hero, status_sub, status_clr = "触线告警", f"{max(alert_cnt, 1)}只触发", "red"
    elif has_amber:
        header_tpl = "orange"
        header_tag = ("临近预警", "orange")
        status_hero, status_sub, status_clr = "临近预警", f"{max(alert_cnt, 1)}只临近", "orange"
    else:
        header_tpl = "blue"
        header_tag = ("安全运行", "blue")
        status_hero, status_sub, status_clr = "运行安全", f"{len(open_positions)}只·0预警", "blue"

    pnl_pct = _f(summary.get("portfolio_pnl_pct"))
    if pnl_pct is None:
        pnl_pct = _f(summary.get("avg_pnl_pct"))
    today_pct = _f(summary.get("today_pnl_pct"))
    eq_mode = bool(summary.get("equal_weight_mode"))
    basis_lbl = "等权追踪" if eq_mode else "市值加权"

    pnl_clr = (
        "red"
        if (pnl_pct is not None and pnl_pct > 0)
        else ("green" if (pnl_pct is not None and pnl_pct < 0) else "blue")
    )
    pnl_hero_txt = _fmt_num(pnl_pct, 1, "%", signed=True) if pnl_pct is not None else "0.0%"
    if today_pct is not None:
        today_clr = "red" if today_pct > 0 else ("green" if today_pct < 0 else "grey")
        pnl_sub = f"<font color='{today_clr}'>今 {today_pct:+.1f}%</font>"
    else:
        pnl_sub = f"<font color='grey'>{basis_lbl}</font>"

    min_cush = _f(summary.get("min_stop_cushion_pct"))
    if has_red or (min_cush is not None and min_cush <= 0.0):
        cush_lbl, cush_clr = "已破止损", "red"
    elif min_cush is not None and min_cush < 3.0:
        cush_lbl, cush_clr = "临近止损", "orange"
    elif min_cush is not None and min_cush < 6.0:
        cush_lbl, cush_clr = "留有缓冲", "blue"
    elif min_cush is not None:
        cush_lbl, cush_clr = "安全充裕", "blue"
    else:
        cush_lbl, cush_clr = "未设止损", "grey"
    cush_hero_txt = f"{min_cush:+.1f}%" if min_cush is not None else "未设"
    cush_sub_hdr = (
        f"最近止损垫 {min_cush:+.1f}%" if min_cush is not None else f"在持 {len(open_positions)} 只"
    )

    cap_hero_txt = f"{cap_val:.0f}%" if cap_val is not None else "风控"
    mandate_lbl = (
        default_mandate_name
        or (str(mandate_reconcile.get("mandate_name") or "") if mandate_reconcile else "")
        or "大类战术"
    )[:6]

    kpi_cells = [
        f"<font color='grey'>组合盈亏</font>\n{_kpi_hero(pnl_hero_txt, pnl_clr)}\n{pnl_sub}",
        f"<font color='grey'>安全垫距</font>\n{_kpi_hero(cush_hero_txt, cush_clr)}\n<font color='{cush_clr}'>{cush_lbl}</font>",
        f"<font color='grey'>权益上限</font>\n**{cap_hero_txt}**\n<font color='grey'>{mandate_lbl}</font>",
        f"<font color='grey'>风控状态</font>\n{_kpi_hero(status_hero, status_clr)}\n<font color='{status_clr}'>{status_sub}</font>",
    ]
    elements = [
        *degraded_els,
        _column_set(
            [_col([_md(cell)], weight=1) for cell in kpi_cells],
            background_style="grey",
            flex_mode="flow",
        ),
    ]

    def _px_compact(val: float | None) -> str:
        if val is None:
            return "—"
        if abs(val) >= 1000.0:
            return f"{val:.0f}"
        if abs(val) >= 100.0:
            return f"{val:.1f}"
        return f"{val:.2f}"

    # Section 1: Open Positions & Stop-Loss Cushion Table (3-col 114/84/102px = 300px mobile-safe)
    rows: list[dict[str, Any]] = []
    worst_pos: dict[str, Any] | None = None
    trail_cand: dict[str, Any] | None = None
    for p in open_positions[:10]:
        sym = str(p.get("symbol") or "")
        sym_short = sym.split(".")[0]
        nm = str(p.get("name") or sym_short)[:5]
        cur_px = _f(
            p.get("current_price") if p.get("current_price") is not None else p.get("latest_close")
        )
        cost_px = _f(p.get("avg_cost") if p.get("avg_cost") is not None else p.get("cost_price"))
        pnl_v = _f(
            p.get("unrealized_pnl_pct")
            if p.get("unrealized_pnl_pct") is not None
            else p.get("pnl_pct")
        )
        day_v = _f(
            p.get("day_change_pct") if p.get("day_change_pct") is not None else p.get("pct_chg")
        )
        cush_v = _f(p.get("stop_cushion_pct"))
        stop_v = _f(p.get("stop_loss_price"))

        if worst_pos is None:
            worst_pos = {
                "name": nm,
                "cush": cush_v,
                "stop": stop_v,
                "cost": cost_px,
                "pnl": pnl_v,
                "vetoed": bool(p.get("is_vetoed")),
                "breached": bool(p.get("stop_breached") or (cush_v is not None and cush_v <= 0.0)),
            }
        if (
            trail_cand is None
            and pnl_v is not None
            and pnl_v >= 8.0
            and cost_px is not None
            and stop_v is not None
            and stop_v < cost_px
        ):
            trail_cand = {"name": nm, "pnl": pnl_v, "cost": cost_px}

        if p.get("is_vetoed"):
            cush_top = "<font color='red'>**排雷否决**</font>"
        elif cush_v is not None and cush_v <= 0.0:
            cush_top = f"<font color='red'>**{cush_v:+.1f}% 破位**</font>"
        elif cush_v is not None and cush_v < 3.0:
            cush_top = f"<font color='orange'>**{cush_v:+.1f}% 临近**</font>"
        elif cush_v is not None:
            cush_top = f"<font color='blue'>**{cush_v:+.1f}% 安全**</font>"
        else:
            cush_top = "<font color='grey'>未设止损</font>"
        cush_cell = (
            f"{cush_top}\n<font color='grey'>损{_px_compact(stop_v)}</font>"
            if stop_v is not None
            else cush_top
        )

        day_inline = f" {_fmt_pct_colored(day_v, 1)}" if day_v is not None else ""
        stock_cell = f"**{nm}**\n<font color='grey'>{_px_compact(cur_px)}</font>{day_inline}"
        pnl_cell = (
            f"{_fmt_pct_colored(pnl_v, 1)}\n<font color='grey'>本{_px_compact(cost_px)}</font>"
        )

        rows.append({"stock": stock_cell, "pnl": pnl_cell, "cush": cush_cell})

    elements.append(_hr())
    elements.append(_section_title("一、核心持仓与止损安全垫", "按风险从高到低"))
    elements.append(
        _table(
            columns=[
                {
                    "name": "stock",
                    "display_name": "标的/现价",
                    "data_type": "lark_md",
                    "horizontal_align": "left",
                    "width": "114px",
                },
                {
                    "name": "pnl",
                    "display_name": "盈亏/成本",
                    "data_type": "lark_md",
                    "horizontal_align": "right",
                    "width": "84px",
                },
                {
                    "name": "cush",
                    "display_name": "止损/垫距",
                    "data_type": "lark_md",
                    "horizontal_align": "right",
                    "width": "102px",
                },
            ],
            rows=rows,
            page_size=10,
            row_height="middle",
        )
    )

    # Penetration 1-line takeaway right under portfolio table
    if worst_pos and worst_pos.get("vetoed"):
        port_insight = f"警报：{worst_pos['name']}触发排雷否决红线，优先核查公告并评估离场"
    elif worst_pos and worst_pos.get("breached"):
        w_stop = _px_compact(worst_pos.get("stop"))
        w_cush_s = f"（{worst_pos['cush']:+.1f}%）" if worst_pos.get("cush") is not None else ""
        port_insight = f"警报：{worst_pos['name']}已击穿止损 {w_stop}{w_cush_s}，严禁向下摊平"
    else:
        pnl_desc = (
            f"整体浮盈 {pnl_pct:+.1f}%"
            if (pnl_pct is not None and pnl_pct >= 0.5)
            else (
                f"整体微亏 {pnl_pct:+.1f}%"
                if (pnl_pct is not None and pnl_pct > -3.0 and pnl_pct < 0)
                else (
                    f"整体浮亏 {pnl_pct:+.1f}%"
                    if (pnl_pct is not None and pnl_pct <= -3.0)
                    else "整体持平"
                )
            )
        )
        day_desc = ""
        if today_pct is not None:
            if today_pct >= 0.5:
                day_desc = f"（今日反弹 {today_pct:+.1f}% 修复）"
            elif today_pct <= -0.5:
                day_desc = f"（今日回撤 {today_pct:+.1f}% 承压）"
        cush_desc = ""
        if worst_pos and worst_pos.get("cush") is not None:
            w_stop = _px_compact(worst_pos.get("stop"))
            if worst_pos["cush"] < 3.0:
                cush_desc = f"，{worst_pos['name']}距止损 {w_stop} 仅余 {worst_pos['cush']:+.1f}%"
            else:
                cush_desc = f"，距最近止损 {w_stop} 仍有 {worst_pos['cush']:+.1f}% 安全垫"
        port_insight = f"持仓{pnl_desc}{day_desc}{cush_desc}"
    elements.append(_insight_md(port_insight))

    # Section 2: Tail-Session Risk & Position Playbook (dual-trigger If-Then grey box)
    elements.append(_hr())
    elements.append(_section_title("二、尾盘风控与仓位纪律"))
    if has_red:
        action_line = "已触及硬止损或排雷红线，14:50 前按纪律减仓离场，严禁向下摊平"
    elif has_amber:
        w_stop_s = _px_compact(worst_pos.get("stop")) if worst_pos else "预设止损位"
        w_nm = worst_pos["name"] if worst_pos else "预警持仓"
        action_line = f"盯防 {w_nm} 尾盘承接；若 14:45 后有效跌破 **{w_stop_s}** 即按纪律止损"
    elif trail_cand is not None:
        action_line = (
            f"{trail_cand['name']} 浮盈 {trail_cand['pnl']:+.1f}%，建议尾盘将止损上移至成本 "
            f"**{_px_compact(trail_cand['cost'])}** 附近锁定利润"
        )
    elif (
        worst_pos
        and worst_pos.get("stop") is not None
        and worst_pos.get("cost") is not None
        and (worst_pos.get("pnl") or 0.0) < 0.0
    ):
        action_line = (
            f"尾盘持有不动；跌破 **{_px_compact(worst_pos['stop'])}** 按纪律止损，"
            f"反弹突破成本 **{_px_compact(worst_pos['cost'])}** 可上移止损至保本位"
        )
    elif worst_pos and worst_pos.get("stop") is not None:
        action_line = (
            f"尾盘持有不动；守住 **{_px_compact(worst_pos['stop'])}** 防守线即可，"
            "勿情绪化频繁调仓"
        )
    else:
        action_line = "部分持仓尚未设置硬止损，建议及时补设防守线"

    conc_warns = [str(w).strip() for w in (summary.get("concentration_warnings") or []) if w]
    cap_bold = f"**{cap_val:.0f}%**" if cap_val is not None else "模型上限"
    single_cap = min(20, int(cap_val)) if cap_val is not None else 20
    if eq_mode:
        pos_line = (
            f"大类权益上限 {cap_bold}（当前 {len(open_positions)} 只等权追踪，"
            f"建议单票控在 **{single_cap}%** 以内，留足现金缓冲）"
        )
    elif mandate_reconcile and mandate_reconcile.get("summary_text"):
        pos_line = str(mandate_reconcile["summary_text"])
    elif conc_warns:
        pos_line = conc_warns[0]
    else:
        pos_line = f"大类权益上限 {cap_bold}（实盘按市值加权追踪，未触及单票集中度红线）"

    risk_evs = [
        e
        for e in (risk_events or [])
        if e.get("is_risk") or str(e.get("severity") or "").lower() == "high"
    ]
    cat_evs = [e for e in (risk_events or []) if e not in risk_evs]
    if risk_evs:
        ev_names = "、".join(
            f"{e.get('name') or e.get('symbol')}({e.get('event_zh') or '风险'})"
            for e in risk_evs[:2]
        )
        ev_line = f"<font color='red'>预警</font> {ev_names} 触发近期排雷风险，请优先核查公告"
    elif cat_evs:
        cat_names = "、".join(
            f"{e.get('name') or e.get('symbol')}{e.get('event_zh') or '催化'}" for e in cat_evs[:2]
        )
        ev_line = (
            f"<font color='blue'>通过</font> 无解禁/质押/业绩雷；"
            f"另有 <font color='blue'>{cat_names}</font>"
        )
    else:
        ev_line = (
            "<font color='blue'>通过</font> "
            "<font color='grey'>近45日~未来14日无解禁、质押爆仓及业绩变脸雷</font>"
        )

    risk_box_lines = [
        f"<font color='blue'>**操作**</font>  {action_line}",
        f"<font color='red'>**仓位**</font>  {pos_line}",
        f"<font color='orange'>**扫雷**</font>  {ev_line}",
    ]
    elements.append(
        _column_set(
            [_col([_md("\n".join(risk_box_lines))], weight=1)],
            background_style="grey",
            flex_mode="none",
        )
    )

    # Collapsible Closed Trades
    if closed:
        c_lines = [
            f"• **{c.get('name') or c.get('symbol')}** · 成本 {_fmt_num(c.get('avg_cost'), 2)} → 卖出 {_fmt_num(c.get('sell_price'), 2)} · "
            f"实现盈亏 {_fmt_pct_colored(c.get('realized_pnl_pct'), 1)}"
            f"{'（部分平仓）' if c.get('partial') else ''} <font color='grey'>({c.get('close_date', '')})</font>"
            for c in closed[:10]
        ]
        elements.append(
            _collapsible(
                f"展开查看：历史已平仓记录（{len(closed)} 笔）",
                [_md("\n".join(c_lines))],
                expanded=False,
            )
        )

    # Quick-diagnose buttons for top-3 risk-sorted holdings
    elements.extend(_render_watchlist_quick_actions(open_positions[:3]))

    as_of_short = (
        as_of_time[5:16] if len(as_of_time) >= 16 else (as_of_time[:16] if as_of_time else "实时")
    )
    elements.extend(
        _footer_actions(
            cockpit_url,
            f"持仓风控 {as_of_short} · {len(open_positions)} 只在持 · 仅供参考",
            extra_buttons=[
                _button("刷新持仓", callback_value={"rwb_action": "positions"}, btn_type="primary"),
                _button("自选雷达", callback_value={"rwb_action": "watch"}),
                _button("午盘快报", callback_value={"rwb_action": "brief", "tier": "midday"}),
            ],
        )
    )

    pnl_word = "组合浮盈" if (pnl_pct is None or pnl_pct >= 0.0) else "组合浮亏"
    return _card_shell(
        title=f"RWB 持仓风控 · {len(open_positions)} 只",
        subtitle=f"{pnl_word} {_fmt_num(pnl_pct, 1, '%', signed=True)} · {basis_lbl} · {cush_sub_hdr}",
        template="red" if is_degraded else header_tpl,
        tags=[header_tag] + ([("数据降级", "red")] if is_degraded else []),
        elements=elements,
    )


# ---------------------------------------------------------------------------
# 6. Intraday Stop-Loss & Risk Alert Card (Topic 3B)
# ---------------------------------------------------------------------------


def _parse_intraday_exec_time(raw_exec: Any) -> tuple[str, str]:
    """Convert ISO/UTC timestamp to Asia/Shanghai (+08:00) display ``(MM-DD HH:MM, HH:MM)``."""
    text = str(raw_exec or "").strip()
    if not text:
        return "盘中实时", "盘中实时"
    iso_candidate = text.replace(" ", "T")
    if iso_candidate.endswith("Z"):
        iso_candidate = iso_candidate[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(iso_candidate)
        if dt.tzinfo is not None:
            dt = dt.astimezone(timezone(timedelta(hours=8)))
        return dt.strftime("%m-%d %H:%M"), dt.strftime("%H:%M")
    except ValueError:
        clean = text.replace("T", " ")
        if len(clean) >= 16 and clean[4:5] == "-":
            return clean[5:16], clean[11:16]
        return clean[:16], clean[:16]


def _extract_veto_reason_brief(detail: Any, max_len: int = 24) -> str:
    """Extract concise human-readable veto reason text from JSON/list/str payload."""
    if detail is None:
        return ""
    parsed: Any = detail
    if isinstance(detail, str):
        s = detail.strip()
        if not s:
            return ""
        if s.startswith(("[", "{")):
            try:
                parsed = json.loads(s)
            except (ValueError, TypeError):
                parsed = s
        else:
            parsed = s
    parts: list[str] = []
    if isinstance(parsed, list):
        for item in parsed:
            if isinstance(item, dict):
                txt = str(item.get("reason") or item.get("label") or item.get("rule") or "").strip()
            else:
                txt = str(item or "").strip()
            if txt and txt not in parts:
                parts.append(txt)
    elif isinstance(parsed, dict):
        for key in ("reasons", "reason", "label", "detail", "message"):
            val = parsed.get(key)
            if isinstance(val, list):
                for item in val:
                    txt = str(item or "").strip()
                    if txt and txt not in parts:
                        parts.append(txt)
            elif val:
                txt = str(val).strip()
                if txt and txt not in parts:
                    parts.append(txt)
    else:
        txt = str(parsed or "").strip()
        if txt:
            parts.append(txt)
    joined = "、".join(parts[:3])
    if len(joined) > max_len:
        return joined[: max_len - 1].rstrip("、,， ") + "…"
    return joined


def build_intraday_alert_card(
    intraday: dict[str, Any],
    *,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build executive Feishu Card 2.0 for two-tier Intraday Stop-Loss & Veto Alert (v6 / mobile-safe)."""
    alerts = intraday.get("alerts") or []
    checked = int(intraday.get("checked_positions") or 0)
    suppressed_cnt = int(intraday.get("suppressed_count") or 0)
    exec_short, exec_hhmm = _parse_intraday_exec_time(intraday.get("executed_at"))

    def _is_hard(a: dict[str, Any]) -> bool:
        return str(a.get("type") or "") in {"STOP_LOSS_BREACHED", "VETO_TRIGGERED"} or str(
            a.get("severity") or ""
        ).upper() in {"CRITICAL", "HIGH"}

    def _sort_key(a: dict[str, Any]) -> tuple[int, float]:
        atype = str(a.get("type") or "")
        prio = 0 if atype == "VETO_TRIGGERED" else (1 if _is_hard(a) else 2)
        cush = _f(
            a.get("cushion_pct") if a.get("cushion_pct") is not None else a.get("stop_cushion_pct")
        )
        return (prio, cush if cush is not None else 999.0)

    hard_cnt = sum(1 for a in alerts if _is_hard(a))
    near_cnt = max(0, len(alerts) - hard_cnt)
    has_hard = hard_cnt > 0
    header_tpl = "red" if has_hard else "orange"
    tier_tag = ("硬止损击穿", "red") if has_hard else ("安全垫预警", "orange")
    discipline = (
        "已触发硬止损或排雷红线，严禁向下摊平，立即评估止损减仓"
        if has_hard
        else "距止损安全垫不足 3%，紧盯盘中承接并备好止损预案"
    )

    ordered_alerts = sorted(alerts[:10], key=_sort_key)
    rows: list[dict[str, Any]] = []
    diag_targets: list[dict[str, Any]] = []
    seen_syms: set[str] = set()
    veto_notes: list[str] = []
    urgent_note = ""
    for a in ordered_alerts:
        sym = str(a.get("symbol") or "")
        sym_short = sym.split(".")[0]
        nm = str(a.get("name") or sym_short)[:6]
        atype = str(a.get("type") or "")
        close_v = _f(a.get("close") if a.get("close") is not None else a.get("current_price"))
        cost_v = _f(a.get("avg_cost") if a.get("avg_cost") is not None else a.get("cost_price"))
        stop_v = _f(a.get("stop_loss_price"))
        w_v = _f(a.get("weight_pct"))
        cush_v = _f(
            a.get("cushion_pct") if a.get("cushion_pct") is not None else a.get("stop_cushion_pct")
        )
        if cush_v is None and close_v is not None and stop_v and stop_v > 0:
            cush_v = round((close_v / stop_v - 1.0) * 100.0, 2)
        pnl_v = _f(
            a.get("pnl_pct") if a.get("pnl_pct") is not None else a.get("unrealized_pnl_pct")
        )
        if pnl_v is None and close_v is not None and cost_v and cost_v > 0:
            pnl_v = round((close_v / cost_v - 1.0) * 100.0, 2)

        w_suf = f"<font color='grey'>·{w_v:.0f}%</font>" if (w_v is not None and w_v > 0) else ""
        if atype == "VETO_TRIGGERED":
            lvl = f"<font color='red'>**排雷否决**</font>{w_suf}"
            stat_top = "<font color='red'>**强清 0%**</font>"
            v_brief = _extract_veto_reason_brief(a.get("detail") or a.get("veto_reasons"))
            veto_notes.append(f"{nm}（{v_brief}）" if v_brief else f"{nm}（触发一票否决）")
        elif atype == "STOP_LOSS_BREACHED":
            lvl = f"<font color='red'>**跌破止损**</font>{w_suf}"
            cush_col = "green" if (cush_v is None or cush_v < 0) else "orange"
            stat_top = (
                f"<font color='{cush_col}'>**{_fmt_num(cush_v, 1, '%', signed=True)}**</font>"
            )
        else:
            lvl = f"<font color='orange'>**临近止损**</font>{w_suf}"
            cush_col = "green" if (cush_v is not None and cush_v < 0) else "orange"
            stat_top = (
                f"<font color='{cush_col}'>**{_fmt_num(cush_v, 1, '%', signed=True)}**</font>"
            )

        if not urgent_note and atype != "VETO_TRIGGERED":
            act_verb = (
                f"跌破止损 {abs(cush_v):.1f}%"
                if atype == "STOP_LOSS_BREACHED" and cush_v is not None
                else (
                    f"距止损仅剩 {cush_v:.1f}%"
                    if cush_v is not None
                    else ("跌破止损" if _is_hard(a) else "临近止损")
                )
            )
            extra_bits: list[str] = [act_verb]
            if pnl_v is not None:
                extra_bits.append(f"{'浮盈' if pnl_v >= 0 else '浮亏'} {pnl_v:+.1f}%")
            if w_v is not None and w_v > 0:
                extra_bits.append(f"仓位 {w_v:.0f}%")
            urgent_note = f"优先关注 {nm}（{'、'.join(extra_bits)}）"

        if pnl_v is not None:
            if pnl_v > 0:
                pnl_col, pnl_lbl = "red", "浮盈"
            elif pnl_v < 0:
                pnl_col, pnl_lbl = "green", "浮亏"
            else:
                pnl_col, pnl_lbl = "grey", "持平"
            stat_txt = f"{stat_top}\n<font color='{pnl_col}'>{pnl_lbl} {pnl_v:+.1f}%</font>"
        elif cost_v is not None:
            stat_txt = f"{stat_top}\n<font color='grey'>本 {cost_v:.2f}</font>"
        else:
            stat_txt = stat_top

        stop_sub = f"损 {stop_v:.2f}" if stop_v is not None else "红线触发"
        rows.append(
            {
                "stock": f"**{nm}**\n{lvl}",
                "px": f"**{_fmt_num(close_v, 2)}**\n<font color='grey'>{stop_sub}</font>",
                "stat": stat_txt,
            }
        )
        if sym and sym not in seen_syms:
            seen_syms.add(sym)
            diag_targets.append({"symbol": sym, "name": nm})

    cnt_parts: list[str] = []
    if hard_cnt:
        cnt_parts.append(f"{hard_cnt} 硬击穿")
    if near_cnt:
        cnt_parts.append(f"{near_cnt} 临近止损")
    cnt_summary = " · ".join(cnt_parts) if cnt_parts else f"{len(alerts)} 条告警"

    trig_color = "red" if has_hard else "orange"
    elements: list[dict[str, Any]] = [
        _column_set(
            [
                _col(
                    [
                        _md(
                            f"<font color='{trig_color}'>**触发**</font>  在持 **{checked}** 只，命中 **{len(alerts)}** 条（{cnt_summary}）\n"
                            f"<font color='blue'>**纪律**</font>  {discipline}"
                        )
                    ]
                )
            ],
            background_style="grey",
            flex_mode="none",
        )
    ]
    if rows:
        elements.append(
            _table(
                columns=[
                    {
                        "name": "stock",
                        "display_name": "告警标的",
                        "data_type": "lark_md",
                        "horizontal_align": "left",
                        "width": "116px",
                    },
                    {
                        "name": "px",
                        "display_name": "现价 / 止损",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "90px",
                    },
                    {
                        "name": "stat",
                        "display_name": "偏离 / 盈亏",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "94px",
                    },
                ],
                rows=rows,
                page_size=10,
                row_height="middle",
            )
        )

    # Concise action / veto takeaway line below table
    takeaway_parts: list[str] = []
    if veto_notes:
        takeaway_parts.append(f"排雷命中：{'、'.join(veto_notes[:2])}")
    if urgent_note:
        takeaway_parts.append(urgent_note)
    if suppressed_cnt > 0:
        takeaway_parts.append(f"另有 {suppressed_cnt} 条同级告警在 60 分钟静默中")
    if takeaway_parts:
        elements.append(_md(f"<font color='grey'>↳ {'；'.join(takeaway_parts)}</font>"))

    # Balanced even quick-diagnose buttons (avoid 2+1 orphan row on mobile)
    btn_targets = diag_targets[:4] if len(diag_targets) >= 4 else diag_targets[:2]
    if btn_targets:
        q_btns = [
            _button(
                f"诊·{str(t['name'])[:6]}",
                callback_value={"rwb_action": "stock", "symbol": str(t["symbol"])},
            )
            for t in btn_targets
        ]
        elements.extend(_button_rows(q_btns, max_per_row=2, balanced_four=True))

    elements.extend(
        _footer_actions(
            cockpit_url,
            f"盘中风控 {exec_short} · 同级60分钟防轰炸",
            extra_buttons=[
                _button("实时持仓", callback_value={"rwb_action": "positions"}, btn_type="primary"),
                _button("自选雷达", callback_value={"rwb_action": "watch"}),
            ],
        )
    )
    header_tags: list[tuple[str, str]] = [tier_tag]
    if checked > 0:
        header_tags.append((f"在持 {checked} 只", "neutral"))
    return _card_shell(
        title=f"盘中风控告警 · {len(alerts)} 条",
        subtitle=f"{cnt_summary} · 巡检 {exec_hhmm}",
        template=header_tpl,
        tags=header_tags,
        elements=elements,
    )


# ---------------------------------------------------------------------------
# 7. Stock PIT Diagnosis Card (Enhanced with Watchlist Toggle Button)
# ---------------------------------------------------------------------------


def _resolve_stock_decision_theme(
    *,
    comp_score: float | None,
    prosperity_score: float | None,
    is_vetoed: bool,
    tone: str,
    profit_pct: float | None,
    close_val: float | None,
    ma20: float | None,
    boll_lower: float | None,
) -> dict[str, str]:
    """Map stock composite & prosperity score to unambiguous action rating + unified semantic colors."""
    ma20_txt = f"{ma20:.2f}" if ma20 is not None else "MA20"
    boll_l_txt = f"{boll_lower:.2f}" if boll_lower is not None else "布林下轨"
    close_txt = f"{close_val:.2f}" if close_val is not None else "现价"

    if is_vetoed:
        return {
            "rating": "回避 · 禁止买入",
            "short_tag": "禁止买入",
            "header_template": "red",
            "badge_color": "red",
            "text_color": "red",
            "radar_color": CARD_THEME["semantic"]["veto_crimson"]["hex"],
            "action": "触发五大排雷硬红线，强制 0% 仓位规避",
            "position_cap": "0%（禁买）",
            "buy_zone": "无（排雷否决）",
        }
    if tone == "warning" or (profit_pct is not None and profit_pct >= 92):
        return {
            "rating": "持有 / 止盈 · 勿追高",
            "short_tag": "持有勿追",
            "header_template": "orange",
            "badge_color": "orange",
            "text_color": "orange",
            "radar_color": CARD_THEME["semantic"]["warn_amber"]["hex"],
            "action": "高位筹码偏热，设移动止盈，切忌追高接盘",
            "position_cap": "控仓 ≤10%",
            "buy_zone": f"回踩 {ma20_txt} 附近再看",
        }
    is_high_prosp = (comp_score is not None and comp_score >= 72) or (
        comp_score is not None
        and comp_score >= 68
        and prosperity_score is not None
        and prosperity_score >= 72
    )
    if is_high_prosp and tone not in {"bearish", "negative"}:
        zone = (
            f"{ma20_txt} – {close_txt}"
            if (ma20 is not None and close_val is not None and ma20 <= close_val)
            else f"{close_txt} 附近分批"
        )
        return {
            "rating": "强烈关注 · 逢低可买",
            "short_tag": "逢低可买",
            "header_template": "red",
            "badge_color": "red",
            "text_color": "red",
            "radar_color": CARD_THEME["semantic"]["strong_red"]["hex"],
            "action": "景气与多维共振居前，沿均线回踩分批建仓",
            "position_cap": "单票 ≤15%",
            "buy_zone": zone,
        }
    if (comp_score is not None and comp_score >= 62) or tone in {"bullish", "positive"}:
        return {
            "rating": "偏多跟踪 · 回踩低吸",
            "short_tag": "回踩低吸",
            "header_template": "orange",
            "badge_color": "orange",
            "text_color": "red",
            "radar_color": CARD_THEME["semantic"]["warn_amber"]["hex"],
            "action": "中期趋势结构占优，优先等回踩支撑位低吸",
            "position_cap": "单票 ≤12%",
            "buy_zone": f"靠近 {ma20_txt} 附近",
        }
    if (comp_score is not None and comp_score < 48) or tone in {"bearish", "negative"}:
        return {
            "rating": "弱势回避 · 观望为主",
            "short_tag": "弱势观望",
            "header_template": "grey",
            "badge_color": "grey",
            "text_color": "grey",
            "radar_color": CARD_THEME["semantic"]["weak_slate"]["hex"],
            "action": "景气与趋势均偏弱，空仓观望等待右侧放量企稳",
            "position_cap": "观察仓 ≤5%",
            "buy_zone": f"等待放量站稳 {ma20_txt}",
        }
    return {
        "rating": "中性观望 · 区间应对",
        "short_tag": "中性观望",
        "header_template": "blue",
        "badge_color": "blue",
        "text_color": "blue",
        "radar_color": CARD_THEME["semantic"]["neutral_cyan"]["hex"],
        "action": "多空均衡震荡，严守下轨防守位高抛低吸",
        "position_cap": "单票 ≤10%",
        "buy_zone": f"{boll_l_txt} – {ma20_txt}",
    }


def _fmt_level_dist(level: float | None, close_val: float | None) -> str:
    if level is None or close_val is None or close_val <= 0:
        return "<font color='grey'>基准价位</font>"
    dist_pct = (level / close_val - 1.0) * 100.0
    if abs(dist_pct) < 0.05:
        return "<font color='grey'>与现价持平</font>"
    c = "red" if dist_pct > 0 else "green"
    return f"<font color='{c}'>{dist_pct:+.1f}%</font>"


def _compute_stock_rr_summary(
    *,
    close_val: float | None,
    ma20: float | None,
    ma60: float | None,
    boll_upper: float | None,
    boll_lower: float | None,
) -> tuple[str, float | None, float | None]:
    """Compute actionable Risk/Reward ratio at current price and at support pullback."""
    if close_val is None or close_val <= 0:
        return "", None, None
    below_levels = [x for x in (boll_lower, ma20, ma60) if x is not None and x < close_val * 0.995]
    stop_px = (
        boll_lower
        if (boll_lower is not None and boll_lower < close_val * 0.99)
        else (min(below_levels) if below_levels else round(close_val * 0.92, 2))
    )
    support_px = (
        ma20
        if (ma20 is not None and stop_px < ma20 < close_val * 0.995)
        else (boll_lower if (boll_lower is not None and boll_lower < close_val) else ma60)
    )
    if boll_upper is None:
        return (
            f"**防守止损参考**：{stop_px:.2f}（{((stop_px / close_val - 1) * 100):+.1f}%）",
            stop_px,
            support_px,
        )

    if boll_upper <= close_val:
        down_pct = (close_val - stop_px) / close_val * 100.0
        return (
            f"**赔率与风控**：股价已站上布林上轨（{boll_upper:.2f}），上方看移动止盈；跌破 **{stop_px:.2f}**（-{down_pct:.1f}%）硬止损",
            stop_px,
            support_px,
        )

    upside = boll_upper - close_val
    downside = max(close_val - stop_px, 1e-6)
    rr_now = upside / downside
    if rr_now >= 2.0:
        rr_badge = f"<font color='red'>**{rr_now:.1f}:1（赔率充裕）**</font>"
    elif rr_now >= 1.2:
        rr_badge = f"<font color='blue'>**{rr_now:.1f}:1（赔率适中）**</font>"
    else:
        rr_badge = f"<font color='orange'>**{rr_now:.1f}:1（追买偏低）**</font>"

    if (
        support_px is not None
        and stop_px < support_px < close_val * 0.995
        and boll_upper > support_px
    ):
        rr_pb = (boll_upper - support_px) / max(support_px - stop_px, 1e-6)
        return (
            f"现价盈亏比 {rr_badge}，回踩 **{support_px:.2f}** 升至 **{rr_pb:.1f}:1**",
            stop_px,
            support_px,
        )
    return f"现价盈亏比 {rr_badge}", stop_px, support_px


def _clean_stock_copy(raw: str) -> str:
    """Normalize legacy quant wording inside stock diagnosis text to clean plain Chinese."""
    txt = str(raw or "").strip()
    if not txt:
        return ""
    txt = (
        txt.replace("电风扇", "板块轮动")
        .replace("泡沫温度", "估值温度")
        .replace("MA20", "20日线")
        .replace("MA60", "60日线")
        .replace(" 60日线 ", "60日线")
        .replace(" 20日线 ", "20日线")
        .replace("PIT ROE", "ROE")
        .replace("PIT 净利同比", "净利同比")
        .replace("PIT 财报窗口", "最新财报")
    )
    return txt


def _extract_stock_returns(
    data: dict[str, Any],
    metrics: dict[str, Any],
    dims: dict[str, Any],
) -> dict[str, float | None]:
    """Extract 5D/20D/60D stock returns & 60D sector return from metrics or 7-dim evidence."""
    out: dict[str, float | None] = {
        "ret5": _f(
            metrics.get("ret5_pct") if metrics.get("ret5_pct") is not None else data.get("ret5_pct")
        ),
        "ret20": _f(
            metrics.get("ret20_pct")
            if metrics.get("ret20_pct") is not None
            else data.get("ret20_pct")
        ),
        "ret60": _f(
            metrics.get("ret60_pct")
            if metrics.get("ret60_pct") is not None
            else data.get("ret60_pct")
        ),
        "sec60": _f(metrics.get("sector_ret60_pct")),
    }
    sent_ev = (
        str(((dims.get("sentiment") or {}).get("evidence")) or "") if isinstance(dims, dict) else ""
    )
    prosp_ev = (
        str(((dims.get("prosperity") or {}).get("evidence")) or "")
        if isinstance(dims, dict)
        else ""
    )
    if out["ret5"] is None:
        m = re.search(r"5日\s*([+-]?\d+(?:\.\d+)?)%", sent_ev)
        if m:
            out["ret5"] = _f(m.group(1))
    if out["ret20"] is None:
        m = re.search(r"20日\s*([+-]?\d+(?:\.\d+)?)%", sent_ev)
        if m:
            out["ret20"] = _f(m.group(1))
    if out["ret60"] is None:
        m = re.search(r"个股60日\s*([+-]?\d+(?:\.\d+)?)%", prosp_ev)
        if m:
            out["ret60"] = _f(m.group(1))
    if out["sec60"] is None:
        m = re.search(r"行业60日\s*([+-]?\d+(?:\.\d+)?)%", prosp_ev)
        if m:
            out["sec60"] = _f(m.group(1))
    return out


def _analyze_stock_7dim(dims: dict[str, Any] | None) -> str:
    """Deterministic 1-line strong/weak dimension takeaway below the 7-dim radar chart."""
    if not isinstance(dims, dict):
        return ""
    dim_zh = (
        ("fundamental", "基本面"),
        ("prosperity", "景气"),
        ("capital", "资金"),
        ("policy", "政策"),
        ("sentiment", "情绪"),
        ("technical", "技术"),
        ("macro_risk", "宏观"),
    )
    scored: list[tuple[str, float]] = []
    for k, zh in dim_zh:
        d_obj = dims.get(k)
        sc = _f(d_obj.get("score")) if isinstance(d_obj, dict) else None
        if sc is not None:
            scored.append((zh, sc))
    if len(scored) < 3:
        return ""
    scored.sort(key=lambda x: x[1], reverse=True)
    top_s = "、".join(f"{zh}({sc:.0f})" for zh, sc in scored[:3])
    weak_zh, weak_sc = scored[-1]
    weak_lbl = "偏弱" if weak_sc < 58.0 else ("偏低" if weak_sc < 65.0 else "相对居后")
    return f"强项：{top_s}；短板：{weak_zh}({weak_sc:.0f}){weak_lbl}"


def build_stock_diagnosis_card(
    data: dict[str, Any],
    *,
    source: str = "",
    in_watchlist: bool = False,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build executive Feishu Card 2.0 for individual stock 7-dim PIT diagnosis (v6 / Scheme A)."""
    _ = source  # Never leak internal endpoints (e.g. http_8088) into user-facing card footer.
    if not data.get("available"):
        return _card_shell(
            title="个股诊断暂不可用",
            subtitle=str(data.get("reason") or "研究湖未就绪"),
            template="orange",
            tags=[("数据未就绪", "orange")],
            elements=[
                _md(
                    f"当前无法获取 {data.get('symbol', '目标标的')} 的诊断数据（原因：{data.get('reason', '未知')}）。"
                )
            ],
        )

    sym = str(data.get("symbol") or "代码")
    name = str(data.get("name") or sym)
    sector = str(data.get("sector") or "").strip()
    as_of = str(data.get("as_of_date") or "最新")
    as_of_mmdd = as_of[5:] if len(as_of) >= 10 else as_of
    metrics = data.get("key_pit_metrics") or data.get("latest_metrics") or {}
    verdict = data.get("verdict") or {}
    horizons = data.get("three_horizon_verdict") or verdict.get("horizons") or {}
    plan = verdict.get("execution_plan") or data.get("action_and_risk_plan") or {}
    res7 = data.get("seven_dim_resonance") or {}
    dims = res7.get("dimensions") or {}
    veto = data.get("veto_gate") or {}
    is_vetoed = bool(veto.get("is_vetoed"))
    boll = metrics.get("boll") or metrics.get("bollinger") or {}
    close_val = _f(data.get("close") if data.get("close") is not None else metrics.get("close"))
    ma20 = _f(metrics.get("ma20"))
    ma60 = _f(metrics.get("ma60"))
    boll_upper = _f(boll.get("upper"))
    boll_lower = _f(boll.get("lower"))
    comp_score = _f(res7.get("composite_score"))
    prosp_score = (
        _f((dims.get("prosperity") or {}).get("score")) if isinstance(dims, dict) else None
    )
    profit_pct = _f(metrics.get("chip_profit_pct"))
    overhead_pct = _f(metrics.get("chip_overhead_pressure_pct"))
    conc90_pct = _f(metrics.get("chip_conc90_pct"))

    headline = _clean_stock_copy(
        str(
            data.get("headline_status")
            or verdict.get("headline")
            or res7.get("summary_label")
            or "中性观察"
        )
    )
    tone = str(data.get("headline_tone") or res7.get("summary_tone") or "neutral").lower()

    theme = _resolve_stock_decision_theme(
        comp_score=comp_score,
        prosperity_score=prosp_score,
        is_vetoed=is_vetoed,
        tone=tone,
        profit_pct=profit_pct,
        close_val=close_val,
        ma20=ma20,
        boll_lower=boll_lower,
    )
    raw_action = str(plan.get("suggested_action") or "").strip() or theme["action"]
    # Strip backtest-historical R/R parenthetical so it never clashes with live R/R below
    suggested_action = _clean_stock_copy(
        re.sub(r"[（(]历史实证盈亏比[^）)]*[）)]", "", raw_action).strip()
    )
    position_cap = str(plan.get("position_cap") or "").strip() or theme["position_cap"]

    pe_val = _f(metrics.get("pe_ttm"))
    pb_val = _f(metrics.get("pb_mrq"))
    val_hist = data.get("valuation_history") or []
    hist_pes = [
        float(x["pe_ttm"])
        for x in val_hist
        if isinstance(x, dict) and _f(x.get("pe_ttm")) is not None and float(x["pe_ttm"]) > 0
    ]
    pe_pctile = (
        round(sum(1 for p in hist_pes if p <= pe_val) / len(hist_pes) * 100)
        if (pe_val is not None and pe_val > 0 and len(hist_pes) >= 5)
        else None
    )
    holder_hist = data.get("holder_history") or []
    holder_chg = (
        _f(holder_hist[0].get("holder_chg_pct"))
        if holder_hist and isinstance(holder_hist[0], dict)
        else None
    )

    roe_val = _f(metrics.get("latest_pit_roe_pct"))
    yoy_val = _f(metrics.get("latest_pit_yoy_ni_pct"))

    # Top 4-col Flow KPI cells (Scheme A: blue for safe/normal, red for strong, orange for crowded/warn)
    if pe_val is not None and pe_pctile is not None:
        val_sub = f"PE{pe_val:.1f}·2年分位{pe_pctile}%"
    elif pe_val is not None:
        val_sub = f"PE{pe_val:.1f}·PB{_fmt_num(pb_val, 1)}"
    else:
        val_sub = "估值待更新"

    score_clr = (
        "red"
        if (comp_score is not None and comp_score >= 72)
        else (
            "orange"
            if (comp_score is not None and comp_score >= 60)
            else ("blue" if (comp_score is not None and comp_score >= 48) else "grey")
        )
    )
    if roe_val is not None and yoy_val is not None:
        yoy_r = round(yoy_val, 1)
        yoy_s = "平" if abs(yoy_r) < 1e-9 else f"{yoy_r:+.1f}%"
        roe_sub = f"ROE{roe_val:.1f}%·净{yoy_s}"
    elif roe_val is not None:
        roe_sub = f"ROE {roe_val:.1f}%"
    else:
        roe_sub = f"覆盖 {res7.get('scored_count', 0)}/7 维"

    chip_clr = "orange" if (profit_pct is not None and profit_pct >= 88.0) else "blue"
    chip_hero = f"{profit_pct:.1f}%" if profit_pct is not None else "正常"
    if holder_chg is not None:
        h_hint = "集中" if holder_chg <= -3 else ("分散" if holder_chg >= 5 else "")
        chip_sub = f"股东 {holder_chg:+.1f}%{h_hint}"
    elif overhead_pct is not None:
        chip_sub = f"套牢 {overhead_pct:.1f}%"
    elif conc90_pct is not None:
        chip_sub = f"集中度 {conc90_pct:.1f}%"
    else:
        chip_sub = "筹码正常"

    veto_clr = "red" if is_vetoed else "blue"
    veto_hero = "否决" if is_vetoed else "通过"
    veto_sub = (
        f"集中度 {conc90_pct:.1f}%"
        if (not is_vetoed and conc90_pct is not None)
        else ("红线全过" if not is_vetoed else "命中排雷红线")
    )

    top_kpi_cells = [
        (
            f"<font color='grey'>最新收盘</font>\n"
            f"{_kpi_hero(_fmt_num(close_val, 2), 'blue')}\n"
            f"<font color='grey'>{val_sub}</font>"
        ),
        (
            f"<font color='grey'>共振评分</font>\n"
            f"{_kpi_hero(_fmt_num(comp_score, 1), score_clr)}\n"
            f"<font color='grey'>{roe_sub}</font>"
        ),
        (
            f"<font color='grey'>获利筹码</font>\n"
            f"{_kpi_hero(chip_hero, chip_clr)}\n"
            f"<font color='grey'>{chip_sub}</font>"
        ),
        (
            f"<font color='grey'>排雷体检</font>\n"
            f"{_kpi_hero(veto_hero, veto_clr)}\n"
            f"<font color='grey'>{veto_sub}</font>"
        ),
    ]

    # Single-row 4-col Price Ruler (Resistance / Support / Stop / MA60)
    ruler_cells = [
        (
            f"<font color='grey'>压力止盈</font>\n"
            f"**{_fmt_num(boll_upper, 2)}**\n"
            f"{_fmt_level_dist(boll_upper, close_val)} <font color='grey'>上轨</font>"
        ),
        (
            f"<font color='grey'>回踩支撑</font>\n"
            f"**{_fmt_num(ma20, 2)}**\n"
            f"{_fmt_level_dist(ma20, close_val)} <font color='grey'>20日</font>"
        ),
        (
            f"<font color='grey'>防守止损</font>\n"
            f"**{_fmt_num(boll_lower, 2)}**\n"
            f"{_fmt_level_dist(boll_lower, close_val)} <font color='grey'>下轨</font>"
        ),
        (
            f"<font color='grey'>中线生命</font>\n"
            f"**{_fmt_num(ma60, 2)}**\n"
            f"{_fmt_level_dist(ma60, close_val)} <font color='grey'>60日</font>"
        ),
    ]

    rr_line, _, _ = _compute_stock_rr_summary(
        close_val=close_val,
        ma20=ma20,
        ma60=ma60,
        boll_upper=boll_upper,
        boll_lower=boll_lower,
    )

    exec_lines = [
        f"<font color='{theme['text_color']}'>**评级**</font>  <font color='{theme['text_color']}'>**{theme['rating']}**</font>  ·  仓位建议：**{position_cap}**",
        f"<font color='blue'>**定调**</font>  {headline}",
        f"<font color='red'>**策略**</font>  {suggested_action}；理想买点：**{theme['buy_zone']}**",
    ]

    elements: list[dict[str, Any]] = [
        _column_set(
            [_col([_md("\n".join(exec_lines))])], background_style="grey", flex_mode="none"
        ),
        _column_set(
            [_col([_md(c)], weight=1) for c in top_kpi_cells],
            background_style="grey",
            flex_mode="bisect",
        ),
        _hr(),
        _section_title("实战价位标尺", "压力 · 支撑 · 止损（距现价）"),
        _column_set(
            [_col([_md(c)], weight=1) for c in ruler_cells],
            background_style="grey",
            flex_mode="bisect",
        ),
    ]
    if rr_line:
        elements.append(_insight_md(rr_line))

    radar_els = _render_stock_7dim_radar_chart(res7, color=theme["radar_color"])
    elements.extend(radar_els)
    radar_take = _analyze_stock_7dim(dims)
    if radar_els and radar_take:
        elements.append(_insight_md(radar_take))

    rets = _extract_stock_returns(data, metrics, dims)
    patterns = [p for p in (data.get("recent_patterns") or []) if isinstance(p, dict)][:4]

    short_raw = _clean_stock_copy(str(horizons.get("short_term_1_15d") or "暂无数据"))
    med_raw = _clean_stock_copy(str(horizons.get("medium_term_1_6m") or "暂无数据"))
    long_raw = _clean_stock_copy(str(horizons.get("long_term_6m_2y") or "暂无数据"))
    short_h = short_raw.removeprefix("短期").lstrip("：:，, ")
    med_h = med_raw.removeprefix("中期").lstrip("：:，, ")
    long_h = long_raw.removeprefix("长期").lstrip("：:，, ")

    if rets["ret5"] is not None and "近5日" not in short_h:
        short_h = f"近5日 {rets['ret5']:+.1f}%，{short_h}"
    warn_pats = [p for p in patterns if str(p.get("direction") or "") == "warning"]
    if warn_pats:
        wp = warn_pats[0]
        w_dt = str(wp.get("trade_date") or "")[-5:]
        w_nm = str(wp.get("name") or "").replace("(>80)", "").replace("预警", "").strip()
        if w_nm and w_nm[:4] not in short_h:
            short_h += f"（<font color='orange'>{w_dt} {w_nm}预警</font>）"

    if rets["ret60"] is not None and "近60日" not in med_h:
        excess_s = ""
        if rets["sec60"] is not None:
            ex = rets["ret60"] - rets["sec60"]
            if abs(ex) >= 1.0:
                excess_s = f"（{'跑赢' if ex > 0 else '跑输'}行业 {abs(ex):.1f}pp）"
        med_h = f"近60日 {rets['ret60']:+.1f}%{excess_s}，{med_h}"

    elements.extend(
        [
            _hr(),
            _section_title("三维度周期推演", "短期 · 中期 · 长期"),
            _column_set(
                [
                    _col(
                        [
                            _md(
                                f"<font color='blue'>**短期**</font> <font color='grey'>1-15日</font>  {short_h}\n"
                                f"<font color='blue'>**中期**</font> <font color='grey'>1-6月</font>  {med_h}\n"
                                f"<font color='blue'>**长期**</font> <font color='grey'>6月-2年</font>  {long_h}"
                            )
                        ],
                        weight=1,
                    )
                ],
                background_style="grey",
                flex_mode="none",
            ),
        ]
    )

    detail_lines: list[str] = []
    dim_meta = (
        ("fundamental", "基本面"),
        ("prosperity", "景气度"),
        ("capital", "资金筹码"),
        ("policy", "政策催化"),
        ("sentiment", "市场情绪"),
        ("technical", "技术形态"),
        ("macro_risk", "宏观风控"),
    )
    for k, zh in dim_meta:
        d_obj = dims.get(k) if isinstance(dims, dict) else None
        if isinstance(d_obj, dict) and d_obj.get("score") is not None:
            sc_v = float(d_obj["score"])
            ev = _clean_stock_copy(_sanitize_text(str(d_obj.get("evidence") or "").strip()))
            dot_c = "red" if sc_v >= 70 else ("blue" if sc_v >= 55 else "orange")
            detail_lines.append(
                f"<font color='{dot_c}'>•</font> **{zh} {sc_v:.0f}** — {ev}"
                if ev
                else f"<font color='{dot_c}'>•</font> **{zh} {sc_v:.0f}**"
            )
    if patterns:
        detail_lines.append("")
        detail_lines.append("**近期触发形态信号**")
        for p in patterns:
            dt_short = str(p.get("trade_date") or "")[-5:]
            p_dir = str(p.get("direction") or "")
            p_tag = (
                "<font color='orange'>**预警**</font>"
                if p_dir == "warning"
                else ("<font color='red'>**多头**</font>" if p_dir == "bullish" else "**信号**")
            )
            w60 = _f(p.get("hist_60d_win_pct"))
            w_str = f"（60日胜率 {w60:.1f}%）" if w60 is not None else ""
            detail_lines.append(
                f"{p_tag} {p.get('name', '形态信号')} · <font color='grey'>{dt_short}</font>{w_str}"
            )
    if detail_lines:
        elements.append(
            _collapsible(
                "展开查看：7 维量化打分依据与近期形态信号",
                [_md("\n".join(detail_lines))],
                expanded=False,
            )
        )

    if is_vetoed:
        reasons = ", ".join(str(x) for x in (veto.get("reasons") or []))
        elements.insert(
            0,
            _md(
                f"<font color='red'>**[告警] 硬排雷触发**：{reasons or '命中排雷红线'}，强制 0% 仓位！</font>"
            ),
        )

    watch_lbl = "移出自选" if in_watchlist else "加入自选"
    elements.extend(
        _footer_actions(
            cockpit_url,
            f"个股诊断 {as_of_mmdd} · PIT 研究湖 · 仅供参考",
            extra_buttons=[
                _button(
                    "刷新诊断",
                    callback_value={"rwb_action": "stock", "symbol": sym},
                    btn_type="primary",
                ),
                _button(
                    watch_lbl,
                    callback_value={
                        "rwb_action": "watch_toggle",
                        "symbol": sym,
                        "name": name,
                        "asset_type": "stock",
                    },
                ),
                _button("持仓账本", callback_value={"rwb_action": "positions"}),
            ],
        )
    )
    ret_parts: list[str] = []
    if rets["ret20"] is not None:
        ret_parts.append(f"20日 {rets['ret20']:+.1f}%")
    if rets["ret60"] is not None:
        ret_parts.append(f"60日 {rets['ret60']:+.1f}%")
    ret_sub = " / ".join(ret_parts) if ret_parts else f"收盘 {_fmt_num(close_val, 2)}"
    sub_parts = [p for p in (sym, sector, ret_sub) if p]
    header_tags: list[tuple[str, str]] = [
        (theme["short_tag"], theme["badge_color"]),
        ("排雷否决", "red") if is_vetoed else ("排雷通过", "blue"),
    ]
    return _card_shell(
        title=f"{name} · 个股诊断",
        subtitle=" · ".join(sub_parts),
        template=_diagnosis_score_template(comp_score, fallback=theme["header_template"]),
        tags=header_tags,
        elements=elements,
    )


# ---------------------------------------------------------------------------
# 8. Native Index / Macro Benchmark Deep Diagnosis Card (Topic 6)
# ---------------------------------------------------------------------------


def _clean_tracking_footnote(raw: str) -> str:
    """Strip redundant '参考场内流动性跟踪工具' boilerplate from ETF footnote."""
    txt = str(raw or "").strip()
    if not txt:
        return ""
    for prefix in ("参考场内流动性跟踪工具：", "参考场内流动性跟踪工具:"):
        if txt.startswith(prefix):
            txt = txt[len(prefix) :].strip()
    txt = re.sub(r"[（(]仅供交易参考[^）)]*[）)]", "", txt).strip()
    return txt


def build_index_diagnosis_card(
    data: dict[str, Any],
    *,
    in_watchlist: bool = False,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build executive Feishu Card 2.0 for Native Index / Macro Benchmark Deep Diagnosis (v6 / Scheme A)."""
    if not data.get("available"):
        return _card_shell(
            title="指数诊断暂不可用",
            subtitle=str(data.get("reason") or "暂无可用行情"),
            template="orange",
            tags=[("数据未就绪", "orange")],
            elements=[_md(f"当前无法获取 {data.get('symbol', '目标指数')} 的诊断数据。")],
        )

    sym = str(data.get("symbol") or "INDEX")
    name = str(data.get("name") or sym)
    asset_type = str(data.get("asset_type") or "index")
    type_short = "宏观基准" if asset_type == "benchmark" else "指数"
    as_of = str(data.get("as_of_date") or "最新")
    as_of_mmdd = as_of[5:] if len(as_of) >= 10 else as_of
    is_yield = bool(data.get("is_yield"))
    digits = 3 if is_yield else 2
    unit = "%" if is_yield else ""
    theme = dict(data.get("theme") or CARD_THEME["semantic"]["neutral_cyan"])
    rating = str(data.get("rating") or "中性跟踪")
    short_tag = str(data.get("short_tag") or "中性跟踪")
    advice = _clean_stock_copy(str(data.get("action_advice") or "按关键均线与布林区间应对"))

    idx_score = _f(
        data.get("trend_score") if data.get("trend_score") is not None else data.get("score")
    )
    is_weak = (
        (idx_score is not None and idx_score < 45.0)
        or "回避" in rating
        or "破位" in rating
        or "弱势" in rating
    )
    if is_weak:
        rating_clr = "green"
        tag_clr = "grey"
        hex_color = "#64748B"
    elif idx_score is not None and idx_score >= 75.0:
        rating_clr = "red"
        tag_clr = "red"
        hex_color = "#EF4444"
    elif idx_score is not None and idx_score >= 60.0:
        rating_clr = "orange"
        tag_clr = "orange"
        hex_color = "#F59E0B"
    else:
        rating_clr = str(theme.get("text_color") or "blue")
        if rating_clr == "green":
            rating_clr = "blue"
        tag_clr = str(theme.get("badge_color") or "blue")
        hex_color = str(theme.get("hex") or theme.get("chart_color") or "#38BDF8")

    is_degraded, degraded_els = _render_degraded_banner(data)

    close_v = _f(data.get("close"))
    pct_1d = _f(data.get("pct_chg_1d"))
    ret20 = _f(data.get("ret_20d_pct"))
    ret60 = _f(data.get("ret_60d_pct"))
    vol60 = _f(data.get("vol_60d_ann_pct"))
    mdd60 = _f(data.get("max_dd_60d_pct"))
    pe_v = _f(data.get("pe_ttm"))
    pb_v = _f(data.get("pb_mrq"))
    pe_pctile = _f(data.get("pe_percentile"))
    health = data.get("constituent_health") or {}
    sector_breakdown = [
        s
        for s in (data.get("sector_breakdown") or [])
        if isinstance(s, dict) and s.get("sector_name")
    ]
    sector_attr = data.get("sector_attribution") or {}
    macro_ctx = data.get("macro_context") or {}
    has_lookthrough = bool(health.get("total_count")) and not is_yield

    ladder = data.get("price_ladder") or {}
    boll_up = _f(ladder.get("boll_upper"))
    ma20 = _f(ladder.get("ma20"))
    boll_lo = _f(ladder.get("boll_lower"))
    ma60 = _f(ladder.get("ma60"))

    # Top single-row 4-col Flow KPI:
    # - Broad equity index with look-through: Spot | Weighted PE/ERP | Constituent Breadth/ROE | Trend Score
    # - Yield / commodity / overseas benchmark: Spot | 20D Delta | 60D Drawdown/Vol | Valuation or Trend Score
    if close_v is not None and ma60 is not None and ma60 > 0:
        if is_yield:
            diff_bp = (close_v - ma60) * 100.0
            ma60_sub = (
                f"<font color='grey'>高于60日 {abs(diff_bp):.0f}bp</font>"
                if diff_bp >= 0
                else f"<font color='grey'>低于60日 {abs(diff_bp):.0f}bp</font>"
            )
        else:
            rel_ma60 = ((close_v / ma60) - 1.0) * 100.0
            ma60_sub = (
                f"<font color='grey'>高于60日线 {abs(rel_ma60):.1f}%</font>"
                if rel_ma60 >= 0
                else f"<font color='grey'>低于60日线 {abs(rel_ma60):.1f}%</font>"
            )
    else:
        ma60_sub = f"<font color='{rating_clr}'>{short_tag}</font>"

    if has_lookthrough:
        c1_lbl = "最新点位"
        c1_clr = "red" if (pct_1d or 0) > 0.005 else ("green" if (pct_1d or 0) < -0.005 else "blue")
        c1_hero = _kpi_hero(_fmt_num(close_v, digits, unit), c1_clr)
        c1_sub = (
            f"日 {_fmt_pct_colored(pct_1d, 2)}"
            if pct_1d is not None
            else "<font color='grey'>原生点位</font>"
        )

        erp_v = _f(health.get("erp_pct"))
        c2_lbl = "加权估值"
        if pe_v is not None:
            pe_clr = (
                "blue"
                if (erp_v is not None and erp_v >= 4.0)
                else ("orange" if pe_v >= 35.0 else "blue")
            )
            c2_hero = _kpi_hero(f"PE {pe_v:.1f}x", pe_clr)
            sub_parts_v: list[str] = []
            if pb_v is not None:
                sub_parts_v.append(f"PB {pb_v:.2f}")
            if erp_v is not None:
                sub_parts_v.append(f"ERP {erp_v:+.1f}%")
            c2_sub = (
                f"<font color='grey'>{'·'.join(sub_parts_v) if sub_parts_v else '成分加权'}</font>"
            )
        else:
            c2_hero = _kpi_hero(_fmt_num(ret20, 1, "%", signed=True), "blue")
            c2_sub = f"<font color='grey'>60日 {_fmt_num(ret60, 1, '%', signed=True)}</font>"

        abv20 = _f(health.get("pct_above_ma20"))
        abv60 = _f(health.get("pct_above_ma60"))
        w_roe = _f(health.get("weighted_roe_pct"))
        c3_lbl = "成分宽度"
        if abv20 is not None:
            b_clr = "red" if abv20 >= 65.0 else ("green" if abv20 < 35.0 else "blue")
            c3_hero = _kpi_hero(f"{abv20:.0f}% 站20日", b_clr)
            b_sub: list[str] = []
            if abv60 is not None:
                b_sub.append(f"60日{abv60:.0f}%")
            if w_roe is not None:
                b_sub.append(f"ROE{w_roe:.1f}%")
            c3_sub = f"<font color='grey'>{'·'.join(b_sub) if b_sub else '内部宽度'}</font>"
        else:
            c3_hero = _kpi_hero(_fmt_num(mdd60, 1, "%"), "blue")
            c3_sub = f"<font color='grey'>波动 {_fmt_num(vol60, 1, '%')}</font>"

        score_bd = (
            data.get("score_breakdown") if isinstance(data.get("score_breakdown"), dict) else {}
        )
        if score_bd and score_bd.get("tech_score") is not None:
            c4_lbl = "综合评分"
            c4_hero = _kpi_hero(
                f"{idx_score:.0f} 分" if idx_score is not None else "暂无", rating_clr
            )
            t_s = float(score_bd.get("tech_score") or 0)
            v_s = float(score_bd.get("valuation_score") or 0)
            b_s = float(score_bd.get("sector_breadth_score") or 0)
            c4_sub = f"<font color='grey'>技{t_s:.0f}·宽{b_s:.0f}·估{v_s:.0f}</font>"
        else:
            c4_lbl = "趋势评分"
            c4_hero = _kpi_hero(
                f"{idx_score:.0f} 分" if idx_score is not None else "暂无", rating_clr
            )
            c4_sub = ma60_sub
    elif is_yield:
        c1_lbl = "最新利率"
        c1_hero = _kpi_hero(_fmt_num(close_v, digits, unit), "blue")
        c1_sub = (
            f"日 {_fmt_bp_colored(pct_1d)}"
            if pct_1d is not None
            else "<font color='grey'>实时基准</font>"
        )
        c2_lbl = "20日变动"
        c2_hero = _kpi_hero(
            f"{ret20:+.1f}bp" if ret20 is not None else "暂无",
            "red" if (ret20 or 0) > 0 else ("green" if (ret20 or 0) < 0 else "grey"),
        )
        c2_sub = (
            f"<font color='grey'>60日 {f'{ret60:+.1f}bp' if ret60 is not None else '暂无'}</font>"
        )
        c3_lbl = "60日波动"
        c3_hero = _kpi_hero(_fmt_num(vol60, 1, "%"), "blue")
        c3_sub = f"<font color='grey'>回撤 {_fmt_num(mdd60, 1, '%')}</font>"
        score_bd = (
            data.get("score_breakdown") if isinstance(data.get("score_breakdown"), dict) else {}
        )
        if score_bd and score_bd.get("tech_score") is not None:
            c4_lbl = "综合评分"
            c4_hero = _kpi_hero(
                f"{idx_score:.0f} 分" if idx_score is not None else "暂无", rating_clr
            )
            t_s = float(score_bd.get("tech_score") or 0)
            v_s = float(score_bd.get("valuation_score") or 0)
            b_s = float(score_bd.get("sector_breadth_score") or 0)
            c4_sub = f"<font color='grey'>技{t_s:.0f}·宽{b_s:.0f}·估{v_s:.0f}</font>"
        else:
            c4_lbl = "趋势评分"
            c4_hero = _kpi_hero(
                f"{idx_score:.0f} 分" if idx_score is not None else "暂无", rating_clr
            )
            c4_sub = ma60_sub
    else:
        c1_lbl = "最新点位"
        c1_clr = "red" if (pct_1d or 0) > 0.005 else ("green" if (pct_1d or 0) < -0.005 else "blue")
        c1_hero = _kpi_hero(_fmt_num(close_v, digits, unit), c1_clr)
        c1_sub = (
            f"日 {_fmt_pct_colored(pct_1d, 2)}"
            if pct_1d is not None
            else "<font color='grey'>原生点位</font>"
        )
        c2_lbl = "20日涨跌"
        r20_r = round(ret20, 1) if ret20 is not None else None
        c2_clr = "red" if (r20_r or 0) > 0 else ("green" if (r20_r or 0) < 0 else "grey")
        c2_hero = _kpi_hero(
            (
                f"{r20_r:+.1f}%"
                if r20_r is not None and abs(r20_r) >= 1e-9
                else ("0.0%" if r20_r is not None else "暂无")
            ),
            c2_clr,
        )
        c2_sub = f"<font color='grey'>60日 {_fmt_num(ret60, 1, '%', signed=True)}</font>"
        c3_lbl = "60日回撤"
        c3_clr = "green" if (mdd60 is not None and mdd60 <= -10.0) else "blue"
        c3_hero = _kpi_hero(_fmt_num(mdd60, 1, "%"), c3_clr)
        c3_sub = f"<font color='grey'>波动 {_fmt_num(vol60, 1, '%')}</font>"
        if pe_v is not None and pe_pctile is not None:
            c4_lbl = "估值分位"
            c4_clr = "blue" if pe_pctile <= 40 else ("orange" if pe_pctile >= 75 else "blue")
            c4_hero = _kpi_hero(f"PE {pe_v:.1f}x", c4_clr)
            c4_sub = f"<font color='grey'>历史分位 {pe_pctile:.0f}%</font>"
        else:
            c4_lbl = "趋势评分"
            c4_hero = _kpi_hero(
                f"{idx_score:.0f} 分" if idx_score is not None else "暂无", rating_clr
            )
            c4_sub = ma60_sub

    kpi_cells = [
        f"<font color='grey'>{c1_lbl}</font>\n{c1_hero}\n{c1_sub}",
        f"<font color='grey'>{c2_lbl}</font>\n{c2_hero}\n{c2_sub}",
        f"<font color='grey'>{c3_lbl}</font>\n{c3_hero}\n{c3_sub}",
        f"<font color='grey'>{c4_lbl}</font>\n{c4_hero}\n{c4_sub}",
    ]

    # Fuse valuation ERP with technical regime in CIO strategy copy if caller passed raw technical advice
    score_bd_top = (
        data.get("score_breakdown") if isinstance(data.get("score_breakdown"), dict) else {}
    )
    erp_val = _f(health.get("erp_pct")) if has_lookthrough else None
    if has_lookthrough and erp_val is not None and not score_bd_top:
        if is_weak and erp_val >= 4.5:
            advice = (
                f"估值性价比偏高（ERP {erp_val:+.1f}%），但趋势仍弱于牛熊线，"
                f"待收复 20 日线再右侧介入"
            )
        elif (not is_weak) and pe_v is not None and pe_v >= 35.0 and erp_val < 2.0:
            advice = f"趋势偏强但估值偏高（PE {pe_v:.1f}x），顺势跟踪不追高，严守 20 日均线"

    # Build optional 3rd line in top CIO executive box: derivatives/style (CN equity) or macro anchors (gold/bond)
    cio_lines: list[str] = [
        f"<font color='{rating_clr}'>**评级**</font>  <font color='{rating_clr}'>**{rating}**</font>",
        f"<font color='blue'>**策略**</font>  {advice}",
    ]
    fut_info = macro_ctx.get("futures") if isinstance(macro_ctx.get("futures"), dict) else None
    style_info = (
        macro_ctx.get("market_style") if isinstance(macro_ctx.get("market_style"), dict) else None
    )
    margin_info = macro_ctx.get("margin") if isinstance(macro_ctx.get("margin"), dict) else None
    macro_anchors = [str(x) for x in (macro_ctx.get("macro_anchors") or []) if str(x).strip()]

    if fut_info or style_info or margin_info:
        cap_parts: list[str] = []
        if fut_info and fut_info.get("basis_label"):
            fut_short = str(fut_info.get("symbol") or "").split(".")[0]
            oi_s = (
                f"/{fut_info['open_interest_wan']:.1f}万手"
                if fut_info.get("open_interest_wan") is not None
                else ""
            )
            cap_parts.append(f"{fut_short}{fut_info['basis_label']}{oi_s}")
        if style_info and style_info.get("large_vs_small_20d") is not None:
            lvs = float(style_info["large_vs_small_20d"])
            cap_parts.append(f"大盘{'跑赢' if lvs >= 0 else '跑输'}小盘 {abs(lvs):.1f}%")
        if margin_info and margin_info.get("balance_yi") is not None:
            mb = float(margin_info["balance_yi"])
            m_chg = _f(margin_info.get("chg_20d_yi"))
            chg_s = f"(20日{m_chg:+.0f}亿)" if m_chg is not None else ""
            cap_parts.append(f"两融 {mb / 10000.0:.2f}万亿{chg_s}")
        if cap_parts:
            cio_lines.append(f"<font color='blue'>**资金**</font>  {' · '.join(cap_parts)}")
    elif macro_anchors:
        cio_lines.append(f"<font color='blue'>**宏观**</font>  {' · '.join(macro_anchors)}")

    # Single-row 4-col Price Ladder with colored distance from spot
    def _dist_md(lvl: float | None, tag_lbl: str) -> str:
        if lvl is None or close_v is None or close_v <= 0:
            return f"<font color='grey'>{tag_lbl}</font>"
        if is_yield:
            bp = (lvl - close_v) * 100.0
            return f"{_fmt_bp_colored(bp)} <font color='grey'>{tag_lbl}</font>"
        return f"{_fmt_level_dist(lvl, close_v)} <font color='grey'>{tag_lbl}</font>"

    ladder_cells = [
        f"<font color='grey'>压力位</font>\n**{_fmt_num(boll_up, digits, unit)}**\n{_dist_md(boll_up, '上轨')}",
        f"<font color='grey'>20日均线</font>\n**{_fmt_num(ma20, digits, unit)}**\n{_dist_md(ma20, '生命线')}",
        f"<font color='grey'>防守位</font>\n**{_fmt_num(boll_lo, digits, unit)}**\n{_dist_md(boll_lo, '下轨')}",
        f"<font color='grey'>60日均线</font>\n**{_fmt_num(ma60, digits, unit)}**\n{_dist_md(ma60, '牛熊线')}",
    ]

    elements: list[dict[str, Any]] = [
        *degraded_els,
        _column_set(
            [_col([_md("\n".join(cio_lines))])],
            background_style="grey",
            flex_mode="none",
        ),
        _column_set(
            [_col([_md(c)], weight=1) for c in kpi_cells],
            background_style="grey",
            flex_mode="bisect",
        ),
    ]

    # Section 1: Bottom-up SW1 Sector Composition & 20D Attribution (Top 10 directly visible)
    if sector_breakdown:
        top_n = min(10, len(sector_breakdown))
        topn_wt = round(sum(float(s.get("weight_pct") or 0.0) for s in sector_breakdown[:top_n]), 1)
        sec_sub = (
            f"申万一级前{top_n}大合计占 {topn_wt:.1f}% · 权重截至 {str(health.get('weight_as_of') or '')[5:]}"
            if topn_wt > 0
            else "申万一级行业权重与近20日表现"
        )
        sec_rows: list[dict[str, Any]] = []
        for s in sector_breakdown[:10]:
            contrib = _f(s.get("contrib_20d_pp"))
            if contrib is None:
                contrib_md = "<font color='grey'>持平</font>"
            elif contrib > 0.005:
                contrib_md = f"<font color='red'>**+{contrib:.2f}pp**</font>"
            elif contrib < -0.005:
                contrib_md = f"<font color='green'>**{contrib:.2f}pp**</font>"
            else:
                contrib_md = "<font color='grey'>0.00pp</font>"
            sec_rows.append(
                {
                    "sec": f"**{str(s['sector_name'])[:6]}**\n<font color='grey'>{float(s.get('weight_pct') or 0):.1f}% · {int(s.get('member_count') or 0)}只</font>",
                    "r20": _fmt_pct_colored(s.get("ret_20d_pct"), 1, missing="暂无"),
                    "contrib": contrib_md,
                }
            )
        elements.extend(
            [
                _hr(),
                _section_title("行业构成穿透", sec_sub),
                _table(
                    columns=[
                        {
                            "name": "sec",
                            "display_name": "权重行业",
                            "data_type": "lark_md",
                            "horizontal_align": "left",
                            "width": "132px",
                        },
                        {
                            "name": "r20",
                            "display_name": "近20日",
                            "data_type": "lark_md",
                            "horizontal_align": "right",
                            "width": "84px",
                        },
                        {
                            "name": "contrib",
                            "display_name": "指数贡献",
                            "data_type": "lark_md",
                            "horizontal_align": "right",
                            "width": "84px",
                        },
                    ],
                    rows=sec_rows,
                    page_size=10,
                    row_height="middle",
                ),
            ]
        )
        attr_txt = str(sector_attr.get("summary_text") or "").strip()
        if attr_txt.startswith("前5大行业合计占") and "；" in attr_txt:
            attr_txt = attr_txt.split("；", 1)[1].strip()
        if attr_txt:
            elements.append(_insight_md(attr_txt))

    # Section 2: Top Constituents & Constituent Health Check
    constituents = [c for c in (data.get("top_constituents") or []) if c.get("symbol")]
    if constituents:
        elements.append(_hr())
        if has_lookthrough:
            tot_cnt = int(health.get("total_count") or len(constituents))
            veto_cnt = int(health.get("vetoed_count") or 0)
            veto_wt = _f(health.get("vetoed_weight_pct")) or 0.0
            med_yoy = _f(health.get("median_yoy_ni_pct"))
            sub_h_parts = [f"共 {tot_cnt} 股"]
            if veto_cnt > 0:
                sub_h_parts.append(f"排雷触发 {veto_cnt} 股({veto_wt:.1f}%)")
            else:
                sub_h_parts.append("排雷 0 触发")
            if med_yoy is not None:
                sub_h_parts.append(f"净利增速中位 {med_yoy:+.1f}%")
            elements.append(_section_title("权重龙头与成分体检", " · ".join(sub_h_parts)))

            c_rows = []
            for c in constituents[:10]:
                sec_lbl = str(c.get("sector_sw1") or str(c["symbol"]).split(".")[0])[:6]
                pe_c = _f(c.get("pe_ttm"))
                roe_c = _f(c.get("roe_pct"))
                if pe_c is not None and roe_c is not None:
                    val_md = f"PE {pe_c:.0f}x\n<font color='grey'>ROE {roe_c:.0f}%</font>"
                elif pe_c is not None:
                    val_md = f"PE {pe_c:.0f}x"
                elif roe_c is not None:
                    val_md = f"ROE {roe_c:.0f}%"
                else:
                    val_md = "<font color='grey'>核心权重</font>"
                r20_c = (
                    c.get("ret_20d_pct")
                    if c.get("ret_20d_pct") is not None
                    else c.get("pct_chg_1d")
                )
                wt_s = _fmt_num(c.get("weight_pct"), 1, "%", missing="")
                sub_line = f"{sec_lbl}·{wt_s}" if wt_s else sec_lbl
                c_rows.append(
                    {
                        "name": f"**{str(c.get('name') or c['symbol'])[:5]}**\n<font color='grey'>{sub_line}</font>",
                        "r20": _fmt_pct_colored(r20_c, 1, missing="暂无"),
                        "val": val_md,
                    }
                )
            elements.append(
                _table(
                    columns=[
                        {
                            "name": "name",
                            "display_name": "权重龙头",
                            "data_type": "lark_md",
                            "horizontal_align": "left",
                            "width": "136px",
                        },
                        {
                            "name": "r20",
                            "display_name": "近20日",
                            "data_type": "lark_md",
                            "horizontal_align": "right",
                            "width": "80px",
                        },
                        {
                            "name": "val",
                            "display_name": "估值/ROE",
                            "data_type": "lark_md",
                            "horizontal_align": "right",
                            "width": "84px",
                        },
                    ],
                    rows=c_rows,
                    page_size=10,
                    row_height="middle",
                )
            )
        else:
            elements.append(_section_title("核心权重成分龙头", "点下方按钮一键深度诊股"))
            c_rows = [
                {
                    "name": f"**{str(c.get('name') or c['symbol'])[:6]}**\n<font color='grey'>{str(c['symbol']).split('.')[0]}</font>",
                    "wt": _fmt_num(c.get("weight_pct"), 1, "%", missing="核心权重"),
                    "chg": _fmt_pct_colored(c.get("pct_chg_1d"), 2, missing="核心成分"),
                }
                for c in constituents[:5]
            ]
            elements.append(
                _table(
                    columns=[
                        {
                            "name": "name",
                            "display_name": "成分龙头",
                            "data_type": "lark_md",
                            "horizontal_align": "left",
                            "width": "128px",
                        },
                        {
                            "name": "wt",
                            "display_name": "权重",
                            "data_type": "text",
                            "horizontal_align": "right",
                            "width": "80px",
                        },
                        {
                            "name": "chg",
                            "display_name": "日内涨跌",
                            "data_type": "lark_md",
                            "horizontal_align": "right",
                            "width": "92px",
                        },
                    ],
                    rows=c_rows,
                    page_size=5,
                    row_height="middle",
                )
            )
        elements.extend(_render_watchlist_quick_actions(constituents[:3]))

    # Section 3: 60D smooth area chart with wave anchors + 4-col Price Ladder
    elements.append(_hr())
    elements.extend(
        _render_price_trend_60d_chart(
            data.get("series_60d"),
            title=f"{name} 近 60 日走势",
            color=hex_color,
            is_yield=is_yield,
            ma20=ma20,
            ma60=ma60,
        )
    )
    elements.extend(
        [
            _section_title("关键点位标尺", "压力 · 均线 · 防守底线（距现价）"),
            _column_set(
                [_col([_md(c)], weight=1) for c in ladder_cells],
                background_style="grey",
                flex_mode="bisect",
            ),
        ]
    )
    rr_text = str((data.get("risk_reward") or {}).get("summary_text") or "").strip()
    if rr_text:
        elements.append(_insight_md(rr_text))

    # Optional collapsible drill-down for remaining sectors (#11+) and full macro/valuation context
    detail_lines: list[str] = []
    if len(sector_breakdown) > 10:
        rest_wt = round(sum(float(s.get("weight_pct") or 0.0) for s in sector_breakdown[10:]), 1)
        detail_lines.append(
            f"**其余行业分布（第 11–{len(sector_breakdown)} 位，合计占 {rest_wt:.1f}%）**"
        )
        for s in sector_breakdown[10:18]:
            r20_s = _fmt_pct_colored(s.get("ret_20d_pct"), 1, missing="暂无")
            contrib_s = (
                f"{float(s['contrib_20d_pp']):+.2f}pp"
                if s.get("contrib_20d_pp") is not None
                else "持平"
            )
            detail_lines.append(
                f"<font color='blue'>•</font> **{s['sector_name']}** {float(s['weight_pct']):.1f}%（{int(s.get('member_count') or 0)}只）· 20日 {r20_s} · 贡献 {contrib_s}"
            )
    if has_lookthrough:
        if detail_lines:
            detail_lines.append("")
        detail_lines.append("**评分拆解、估值与风险明细**")
        if score_bd_top and score_bd_top.get("tech_score") is not None:
            detail_lines.append(
                f"<font color='blue'>•</font> 四维综合 {idx_score:.1f} 分：趋势 {float(score_bd_top['tech_score']):.0f}(35%) · 行业宽度 {float(score_bd_top['sector_breadth_score']):.0f}(25%) · 估值ERP {float(score_bd_top['valuation_score']):.0f}(25%) · 盈利资金 {float(score_bd_top['quality_capital_score']):.0f}(15%)"
            )
        if health.get("weighted_pe_ttm") is not None:
            erp_s = (
                f" · ERP {float(health['erp_pct']):+.2f}% (10Y {float(health['cn_bond_10y_pct']):.2f}%)"
                if health.get("erp_pct") is not None
                else ""
            )
            detail_lines.append(
                f"<font color='blue'>•</font> 成分加权 PE {float(health['weighted_pe_ttm']):.1f}x · PB {_fmt_num(health.get('weighted_pb_mrq'), 2)} · ROE {_fmt_num(health.get('weighted_roe_pct'), 1, '%')}{erp_s}"
            )
        if style_info:
            st_parts: list[str] = []
            if style_info.get("bubble_temp_score") is not None:
                st_parts.append(f"全市场估值温度 {float(style_info['bubble_temp_score']):.1f}")
            if style_info.get("growth_vs_value_20d") is not None:
                gv = float(style_info["growth_vs_value_20d"])
                st_parts.append(f"成长{'跑赢' if gv >= 0 else '跑输'}价值 {abs(gv):.1f}%")
            if mdd60 is not None and vol60 is not None:
                st_parts.append(f"近60日回撤 {mdd60:.1f}% · 年化波动 {vol60:.1f}%")
            if st_parts:
                detail_lines.append(f"<font color='blue'>•</font> {' · '.join(st_parts)}")
    if detail_lines:
        elements.append(
            _collapsible(
                "展开查看：其余行业分布与宏观估值明细",
                [_md("\n".join(detail_lines))],
                expanded=False,
            )
        )

    # Clean 1-line footnote for high-liquidity on-exchange tracking vehicle
    footnote = _clean_tracking_footnote(str(data.get("tracking_footnote") or ""))
    if footnote:
        elements.append(_md(f"<font color='grey'>场内参考工具：{footnote}</font>"))

    watch_lbl = "移出自选" if in_watchlist else "加入自选"
    elements.extend(
        _footer_actions(
            cockpit_url,
            f"{type_short}诊断 {as_of_mmdd} · PIT 研究湖 · 仅供参考",
            extra_buttons=[
                _button(
                    "刷新诊断",
                    callback_value={"rwb_action": "index", "symbol": sym},
                    btn_type="primary",
                ),
                _button(
                    watch_lbl,
                    callback_value={
                        "rwb_action": "watch_toggle",
                        "symbol": sym,
                        "name": name,
                        "asset_type": asset_type,
                    },
                ),
                _button("自选雷达", callback_value={"rwb_action": "watch"}),
            ],
        )
    )

    tags: list[tuple[str, str]] = [
        (type_short, "blue"),
        (short_tag, tag_clr),
    ]
    if is_degraded:
        tags.append(("数据降级", "red"))

    if is_yield:
        ret_sub = (
            f"20日 {ret20:+.1f}bp / 60日 {ret60:+.1f}bp"
            if (ret20 is not None and ret60 is not None)
            else f"最新 {_fmt_num(close_v, digits, unit)}"
        )
    else:
        r_parts: list[str] = []
        if ret20 is not None:
            r_parts.append(f"20日 {ret20:+.1f}%")
        if ret60 is not None:
            r_parts.append(f"60日 {ret60:+.1f}%")
        ret_sub = " / ".join(r_parts) if r_parts else f"最新 {_fmt_num(close_v, digits, unit)}"

    return _card_shell(
        title=f"{name} · {type_short}诊断",
        subtitle=f"{sym} · {ret_sub}",
        template=_diagnosis_score_template(
            idx_score, fallback=str(theme.get("header_template") or "blue")
        ),
        tags=tags,
        elements=elements,
    )


# ---------------------------------------------------------------------------
# 9. SW1 Sector Deep Diagnosis Card (Topic 4A)
# ---------------------------------------------------------------------------


def build_sector_diagnosis_card(
    data: dict[str, Any],
    *,
    in_watchlist: bool = False,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build executive Feishu Card 2.0 for SW1 Industry / Sector Deep Diagnosis (v6 / Scheme A)."""
    if not data.get("available"):
        return _card_shell(
            title="行业诊断暂不可用",
            subtitle=str(data.get("reason") or "未匹配到申万一级行业"),
            template="orange",
            tags=[("数据未就绪", "orange")],
            elements=[
                _md(
                    f"未识别到行业 {data.get('sector_name', '目标行业')}，请使用申万一级行业标准名称（如 电子、通信、食品饮料、有色金属）。"
                )
            ],
        )

    sec_name = str(data.get("sector_name") or "行业")
    idx_code = str(data.get("index_code") or sec_name)
    as_of = str(data.get("as_of_date") or "最新")
    as_of_mmdd = as_of[5:] if len(as_of) >= 10 else as_of
    cycle_stage = str(data.get("cycle_stage") or "震荡轮动期")
    cycle_reason = _clean_stock_copy(
        str(data.get("cycle_stage_reason") or "结合 20/60 日动量与交易拥挤度定位")
    )
    theme = dict(data.get("theme") or CARD_THEME["semantic"]["neutral_cyan"])
    crowd_score = _f(data.get("crowding_score"))
    crowd_lbl = str(data.get("crowding_label") or "拥挤中性")
    is_overheat = (crowd_score is not None and crowd_score >= 1.0) or "过热" in cycle_stage
    is_weak_stage = any(k in cycle_stage for k in ("下行", "出清", "弱势", "磨底"))

    if is_weak_stage:
        t_color = "green"
        tag_clr = "grey"
        hex_color = "#64748B"
    elif is_overheat:
        t_color = "orange"
        tag_clr = "orange"
        hex_color = "#F59E0B"
    elif "主升" in cycle_stage:
        t_color = "red"
        tag_clr = "red"
        hex_color = "#EF4444"
    else:
        t_color = str(theme.get("text_color") or "blue")
        if t_color == "green":
            t_color = "blue"
        tag_clr = str(theme.get("badge_color") or "blue")
        hex_color = str(theme.get("hex") or theme.get("chart_color") or "#38BDF8")

    close_v = _f(data.get("close"))
    pct_1d = _f(data.get("pct_chg_1d"))
    ret20 = _f(data.get("ret_20d_pct"))
    ret60 = _f(data.get("ret_60d_pct"))
    rank20 = data.get("rank_20d")
    tot_sec = int(data.get("total_sectors") or 31)
    pe_v = _f(data.get("pe_ttm"))
    health = data.get("sector_health") or {}
    subsectors = [
        s
        for s in (data.get("subsector_breakdown") or [])
        if isinstance(s, dict) and s.get("subsector_name")
    ]
    sub_summary = str(data.get("subsector_summary") or "").strip()

    ladder = data.get("price_ladder") or {}
    boll_up = _f(ladder.get("boll_upper"))
    ma20 = _f(ladder.get("ma20"))
    boll_lo = _f(ladder.get("boll_lower"))
    ma60 = _f(ladder.get("ma60"))

    # Fuse cycle stage + crowding risk into crisp 1-line strategy copy
    if is_overheat and "修复" in cycle_stage:
        strategy_line = "短期反弹修复但交易拥挤偏热，不追高，逢回踩低吸细分强龙头"
    elif is_overheat:
        strategy_line = "短期交易拥挤过热，防高位分化与获利回吐，仅留高胜率龙头"
    elif is_weak_stage:
        strategy_line = "中期承压于均线下方，防守观望为主，待放量收复 20 日线再介入"
    elif "主升" in cycle_stage:
        strategy_line = "双均线多头且拥挤度可控，顺势持有细分龙头，严守 20 日线止损"
    else:
        strategy_line = cycle_reason

    crowd_str = f"{crowd_lbl} ({crowd_score:+.2f})" if crowd_score is not None else crowd_lbl
    cio_lines = [
        f"<font color='{t_color}'>**定调**</font>  <font color='{t_color}'>**{cycle_stage}**</font> · {crowd_str}",
        f"<font color='blue'>**策略**</font>  {strategy_line}",
    ]

    # Top single-row 4-col Flow KPI: 20D Return/Rank | Valuation/Growth | Internal Breadth | Crowding/MA20
    r20_clr = "red" if (ret20 or 0) > 0 else ("green" if (ret20 or 0) < 0 else "grey")
    c1_hero = _kpi_hero(_fmt_num(ret20, 1, "%", signed=True), r20_clr)
    rank_s = f"第{rank20}/{tot_sec}" if rank20 is not None else "申万一级"
    day_s = f" · 日 {_fmt_pct_colored(pct_1d, 1)}" if pct_1d is not None else ""
    c1_sub = f"<font color='grey'>{rank_s}</font>{day_s}"

    eff_pe = pe_v if pe_v is not None else _f(health.get("median_pe_ttm"))
    med_pb = _f(health.get("median_pb_mrq"))
    med_yoy = _f(health.get("median_yoy_ni_pct"))
    if eff_pe is not None:
        c2_lbl = "行业估值"
        c2_clr = "orange" if eff_pe >= 55.0 else "blue"
        c2_hero = _kpi_hero(f"PE {eff_pe:.1f}x", c2_clr)
        v_parts: list[str] = []
        if med_pb is not None:
            v_parts.append(f"PB {med_pb:.1f}")
        if med_yoy is not None:
            v_parts.append(f"净利{med_yoy:+.1f}%")
        c2_sub = f"<font color='grey'>{'·'.join(v_parts) if v_parts else '行业估值'}</font>"
    else:
        c2_lbl = "60日趋势"
        r60_clr = "red" if (ret60 or 0) > 0 else ("green" if (ret60 or 0) < 0 else "grey")
        c2_hero = _kpi_hero(_fmt_num(ret60, 1, "%", signed=True), r60_clr)
        c2_sub = (
            f"<font color='grey'>5日 {_fmt_num(data.get('ret_5d_pct'), 1, '%', signed=True)}</font>"
        )

    abv20 = _f(health.get("pct_above_ma20"))
    abv60 = _f(health.get("pct_above_ma60"))
    med_roe = _f(health.get("median_roe_pct"))
    if abv20 is not None:
        c3_lbl = "内部宽度"
        b_clr = "red" if abv20 >= 65.0 else ("green" if abv20 < 35.0 else "blue")
        c3_hero = _kpi_hero(f"{abv20:.0f}% 站20日", b_clr)
        b_parts: list[str] = []
        if abv60 is not None:
            b_parts.append(f"60日{abv60:.0f}%")
        if med_roe is not None:
            b_parts.append(f"ROE{med_roe:.1f}%")
        c3_sub = f"<font color='grey'>{'·'.join(b_parts) if b_parts else '成分宽度'}</font>"
    else:
        c3_lbl = "60日趋势"
        r60_clr = "red" if (ret60 or 0) > 0 else ("green" if (ret60 or 0) < 0 else "grey")
        c3_hero = _kpi_hero(_fmt_num(ret60, 1, "%", signed=True), r60_clr)
        c3_sub = (
            f"<font color='grey'>5日 {_fmt_num(data.get('ret_5d_pct'), 1, '%', signed=True)}</font>"
        )

    c4_lbl = "交易拥挤"
    c4_clr = "orange" if is_overheat else "blue"
    c4_hero = _kpi_hero(crowd_lbl, c4_clr)
    if close_v is not None and ma20 is not None and ma20 > 0:
        rel_ma20 = ((close_v / ma20) - 1.0) * 100.0
        c4_sub = (
            f"<font color='grey'>高于20日线 {abs(rel_ma20):.1f}%</font>"
            if rel_ma20 >= 0
            else f"<font color='grey'>低于20日线 {abs(rel_ma20):.1f}%</font>"
        )
    else:
        c4_sub = f"<font color='grey'>拥挤分 {_fmt_num(crowd_score, 2, signed=True)}</font>"

    kpi_cells = [
        f"<font color='grey'>20日涨跌</font>\n{c1_hero}\n{c1_sub}",
        f"<font color='grey'>{c2_lbl}</font>\n{c2_hero}\n{c2_sub}",
        f"<font color='grey'>{c3_lbl}</font>\n{c3_hero}\n{c3_sub}",
        f"<font color='grey'>{c4_lbl}</font>\n{c4_hero}\n{c4_sub}",
    ]

    elements: list[dict[str, Any]] = [
        _column_set(
            [_col([_md("\n".join(cio_lines))])],
            background_style="grey",
            flex_mode="none",
        ),
        _column_set(
            [_col([_md(c)], weight=1) for c in kpi_cells],
            background_style="grey",
            flex_mode="bisect",
        ),
    ]

    # Section 1: SW2 Sub-sector Look-through (300px 3-col table, every col >= 84px)
    if subsectors:
        tot_cnt = int(
            health.get("total_count") or sum(int(s.get("member_count") or 0) for s in subsectors)
        )
        veto_cnt = int(health.get("vetoed_count") or 0)
        sub_sec_sub = f"申万二级 · 共 {tot_cnt} 股 · 排雷触发 {veto_cnt} 股"
        sub_rows: list[dict[str, Any]] = []
        for s in subsectors[:10]:
            abv_s = _f(s.get("pct_above_ma20"))
            pe_s = _f(s.get("median_pe_ttm"))
            pe_line = f"PE {pe_s:.0f}x" if pe_s is not None else "PE 暂无"
            abv_line = f"\n<font color='grey'>{abv_s:.0f}% 站上</font>" if abv_s is not None else ""
            sub_rows.append(
                {
                    "sub": f"**{str(s['subsector_name'])[:6]}**\n<font color='grey'>{int(s.get('member_count') or 0)} 只</font>",
                    "r20": _fmt_pct_colored(s.get("ret_20d_pct"), 1, missing="暂无"),
                    "pe": f"{pe_line}{abv_line}",
                }
            )
        elements.extend(
            [
                _hr(),
                _section_title("细分赛道穿透", sub_sec_sub),
                _table(
                    columns=[
                        {
                            "name": "sub",
                            "display_name": "细分赛道",
                            "data_type": "lark_md",
                            "horizontal_align": "left",
                            "width": "116px",
                        },
                        {
                            "name": "r20",
                            "display_name": "近20日",
                            "data_type": "lark_md",
                            "horizontal_align": "right",
                            "width": "80px",
                        },
                        {
                            "name": "pe",
                            "display_name": "PE / 站20日",
                            "data_type": "lark_md",
                            "horizontal_align": "right",
                            "width": "104px",
                        },
                    ],
                    rows=sub_rows,
                    page_size=10,
                    row_height="middle",
                ),
            ]
        )
        if sub_summary:
            elements.append(_insight_md(sub_summary))

    # Section 2: Top 10 7-dim Resonance Leaders (directly visible, 300px 3-col table, every col >= 84px)
    leaders = [
        ld for ld in (data.get("top_leaders") or []) if isinstance(ld, dict) and ld.get("symbol")
    ]
    elements.append(_hr())
    top_n_lbl = min(10, len(leaders)) if leaders else 10
    elements.append(
        _section_title(f"{sec_name} · 7 维共振龙头 Top {top_n_lbl}", "已剔除 ST 与排雷一票否决")
    )
    if leaders:
        l_rows = []
        for ld in leaders[:10]:
            sym_s = str(ld.get("symbol") or "").split(".")[0]
            sw2_s = str(ld.get("sector_sw2") or "").strip()[:6]
            tag_s = str(ld.get("rating_tag") or "").strip()[:4]
            meta_s = sw2_s or tag_s or sym_s
            stop_s = f"止损 {_fmt_num(ld.get('ref_stop_loss'), 2)}"
            l_rows.append(
                {
                    "stock": f"**{str(ld.get('name') or sym_s)[:5]}**\n<font color='grey'>{meta_s}</font>",
                    "perf": f"**{_fmt_num(ld.get('close'), 2)}**\n{_fmt_pct_colored(ld.get('ret_20d_pct'), 1)}",
                    "score": f"**{_fmt_num(ld.get('resonance_score'), 0)} 分**\n<font color='grey'>{stop_s}</font>",
                }
            )
        elements.append(
            _table(
                columns=[
                    {
                        "name": "stock",
                        "display_name": "龙头标的",
                        "data_type": "lark_md",
                        "horizontal_align": "left",
                        "width": "116px",
                    },
                    {
                        "name": "perf",
                        "display_name": "现价 / 20日",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "88px",
                    },
                    {
                        "name": "score",
                        "display_name": "7维 / 止损",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "96px",
                    },
                ],
                rows=l_rows,
                page_size=10,
                row_height="middle",
            )
        )
        elements.extend(_render_watchlist_quick_actions(leaders[:3]))
    else:
        elements.append(
            _md("<font color='grey'>当前行业暂无满足流动性与排雷条件的龙头样本。</font>")
        )

    # Section 3: 60D smooth area chart with wave anchors + 4-col Price Ladder
    elements.append(_hr())
    elements.extend(
        _render_price_trend_60d_chart(
            data.get("series_60d"),
            title=f"{sec_name}指数近 60 日走势",
            color=hex_color,
            ma20=ma20,
            ma60=ma60,
        )
    )
    if close_v is not None and any(x is not None for x in (boll_up, ma20, boll_lo, ma60)):

        def _s_dist(lvl: float | None, lbl: str) -> str:
            if lvl is None or close_v <= 0:
                return f"<font color='grey'>{lbl}</font>"
            return f"{_fmt_level_dist(lvl, close_v)} <font color='grey'>{lbl}</font>"

        ladder_cells = [
            f"<font color='grey'>压力位</font>\n**{_fmt_num(boll_up, 2)}**\n{_s_dist(boll_up, '上轨')}",
            f"<font color='grey'>20日均线</font>\n**{_fmt_num(ma20, 2)}**\n{_s_dist(ma20, '生命线')}",
            f"<font color='grey'>防守位</font>\n**{_fmt_num(boll_lo, 2)}**\n{_s_dist(boll_lo, '下轨')}",
            f"<font color='grey'>60日均线</font>\n**{_fmt_num(ma60, 2)}**\n{_s_dist(ma60, '牛熊线')}",
        ]
        elements.extend(
            [
                _section_title("关键点位标尺", "压力 · 均线 · 防守底线（距现价）"),
                _column_set(
                    [_col([_md(c)], weight=1) for c in ladder_cells],
                    background_style="grey",
                    flex_mode="bisect",
                ),
            ]
        )
        rr_text = str((data.get("risk_reward") or {}).get("summary_text") or "").strip()
        if rr_text:
            elements.append(_insight_md(rr_text))

    # Optional collapsible cycle playbook
    pb = data.get("cycle_playbook") or {}
    if pb.get("core_drivers") or pb.get("stage_stock_selection"):
        pb_lines = []
        if pb.get("core_drivers"):
            pb_lines.append(f"<font color='blue'>•</font> **核心驱动**：{pb['core_drivers']}")
        if pb.get("big_cycle"):
            pb_lines.append(f"<font color='blue'>•</font> **大周期**：{pb['big_cycle']}")
        if pb.get("stage_stock_selection"):
            pb_lines.append(
                f"<font color='blue'>•</font> **阶段选股**：{pb['stage_stock_selection']}"
            )
        elements.append(
            _collapsible(
                "展开查看：行业周期研究框架与选股要点", [_md("\n".join(pb_lines))], expanded=False
            )
        )

    watch_lbl = "移出自选" if in_watchlist else "加入自选"
    elements.extend(
        _footer_actions(
            cockpit_url,
            f"行业诊断 {as_of_mmdd} · PIT 研究湖 · 仅供参考",
            extra_buttons=[
                _button(
                    "刷新行业",
                    callback_value={"rwb_action": "sector", "sector": sec_name},
                    btn_type="primary",
                ),
                _button(
                    watch_lbl,
                    callback_value={
                        "rwb_action": "watch_toggle",
                        "symbol": idx_code,
                        "name": sec_name,
                        "asset_type": "sector",
                    },
                ),
                _button("自选雷达", callback_value={"rwb_action": "watch"}),
            ],
        )
    )

    r_sub_parts: list[str] = []
    if ret20 is not None:
        rk_s = f"(第{rank20}/{tot_sec})" if rank20 is not None else ""
        r_sub_parts.append(f"20日 {ret20:+.1f}%{rk_s}")
    if ret60 is not None:
        r_sub_parts.append(f"60日 {ret60:+.1f}%")
    sub_str = " / ".join(r_sub_parts) if r_sub_parts else cycle_stage
    hdr_tpl = (
        "orange"
        if is_overheat
        else _diagnosis_score_template(
            _sector_diagnosis_score(data),
            fallback=str(theme.get("header_template") or "blue"),
        )
    )
    return _card_shell(
        title=f"{sec_name} · 行业诊断",
        subtitle=f"{idx_code} · {sub_str}",
        template=hdr_tpl,
        tags=[("申万行业", "blue"), (cycle_stage[:12], tag_clr)],
        elements=elements,
    )


# ---------------------------------------------------------------------------
# 10. Mixed Watchlist Radar Card (Topic 4B + Topic 6 + Detail #11)
# ---------------------------------------------------------------------------


def _compact_radar_tag(raw: str) -> str:
    """Map verbose sector/index ratings to crisp <=4-char mobile-safe labels."""
    txt = str(raw or "").strip()
    mapping = {
        "左侧筑底修复期": "左侧修复",
        "景气主升期": "景气主升",
        "过热拥挤期": "过热拥挤",
        "下行出清期": "下行出清",
        "弱势磨底期": "弱势磨底",
        "震荡轮动期": "震荡轮动",
    }
    if txt in mapping:
        return mapping[txt]
    return txt[:5] if txt else "常态跟踪"


def _compact_trigger_reason(it: dict[str, Any]) -> str:
    """Crisp single-phrase buy-zone / alert summary without verbose boilerplate."""
    nm = str(it.get("name") or it.get("symbol"))[:6]
    rsn = str(it.get("buy_zone_reason") or "").strip()
    tgt = _f(it.get("target_buy_price"))
    dist_t = _f(it.get("dist_to_target_pct"))
    dist_m = _f(it.get("dist_to_ma20_pct"))
    if "目标" in rsn and tgt is not None:
        d_s = f"({dist_t:+.1f}%)" if dist_t is not None else ""
        return f"{nm}近目标{tgt:.0f}{d_s}"
    if ("MA20" in rsn or "20日" in rsn) and dist_m is not None:
        return f"{nm}回踩20日({dist_m:+.1f}%)"
    if "布林" in rsn or "下轨" in rsn:
        return f"{nm}触及布林下轨"
    if it.get("alert_triggered"):
        ap = _f(it.get("alert_price"))
        return f"{nm}触发预警{f'({ap:.2f})' if ap is not None else ''}"
    clean = _clean_stock_copy(rsn)
    return f"{nm}：{clean[:16]}" if clean else f"{nm}触发关注"


def _short_buy_zone_tag(reason: str) -> str:
    """Compact <=4-char mobile-safe sub-label for watchlist buy-zone rows."""
    txt = str(reason or "")
    if "目标" in txt:
        return "近目标价"
    if "布林" in txt or "下轨" in txt:
        return "触及下轨"
    if "预警" in txt:
        return "达预警位"
    if "MA20" in txt or "20日" in txt:
        return "回踩20日"
    return "触发买点"


def build_watchlist_radar_card(
    data: dict[str, Any] | list[dict[str, Any]],
    *,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build executive Feishu Card 2.0 for Mixed Watchlist Radar (v6 / Scheme A / mobile-safe)."""
    if isinstance(data, list):
        items = list(data)
        payload: dict[str, Any] = {
            "is_empty": len(items) == 0,
            "total_count": len(items),
            "buy_zone_count": sum(1 for x in items if x.get("buy_zone_triggered")),
            "alert_count": sum(1 for x in items if x.get("alert_triggered")),
            "items": items,
            "quick_add_suggestions": [dict(x) for x in DEFAULT_WATCHLIST_QUICK_ADD_ITEMS],
        }
    else:
        payload = dict(data or {})
        items = list(payload.get("items") or [])

    is_degraded, degraded_els = _render_degraded_banner(payload)

    # Empty state with 3 quick-add buttons (Detail #11)
    if not items or payload.get("is_empty"):
        suggestions = payload.get("quick_add_suggestions") or list(
            DEFAULT_WATCHLIST_QUICK_ADD_ITEMS
        )
        quick_btns = [
            _button(
                f"一键加入 {s.get('name', s.get('symbol'))}",
                callback_value={
                    "rwb_action": "watch_toggle",
                    "symbol": str(s["symbol"]),
                    "name": str(s.get("name") or s["symbol"]),
                    "asset_type": str(s.get("asset_type") or "index"),
                    "op": "add",
                },
                btn_type="primary" if idx == 0 else "default",
            )
            for idx, s in enumerate(suggestions[:3])
        ]
        elements: list[dict[str, Any]] = [
            *degraded_els,
            _column_set(
                [
                    _col(
                        [
                            _md(
                                "**自选观察池暂为空**\n"
                                "支持「个股 + 指数 + 宏观基准 + 申万行业」全资产混排盯盘，自动跟踪 20 日线与目标买点。\n"
                                "发送 /rwb 加自选 贵州茅台 或点击下方按钮一键加入核心宽基："
                            )
                        ]
                    )
                ],
                background_style="grey",
                flex_mode="none",
            ),
            *_button_rows(quick_btns, max_per_row=3),
            *_footer_actions(
                cockpit_url,
                "自选雷达 · 发送 /rwb 加自选 增删 · 仅供参考",
                extra_buttons=[
                    _button("实时持仓", callback_value={"rwb_action": "positions"}),
                    _button(
                        "盘前早参",
                        callback_value={"rwb_action": "refresh_brief", "tier": "pre_market"},
                    ),
                ],
            ),
        ]
        return _card_shell(
            title="自选雷达",
            subtitle="尚未添加自选 · 支持一键加入核心宽基",
            template="red" if is_degraded else "blue",
            tags=[("空自选", "grey"), ("全资产混排", "blue")],
            elements=elements,
        )

    up_cnt = sum(1 for x in items if (_f(x.get("pct_chg_1d")) or 0) > 0)
    buy_items = [x for x in items if x.get("buy_zone_triggered")]
    alert_items = [x for x in items if x.get("alert_triggered")]
    buy_cnt = int(payload.get("buy_zone_count") or len(buy_items))
    alert_cnt = int(payload.get("alert_count") or len(alert_items))

    # Build concise active asset-type mix (omit 0-count categories)
    type_counts: dict[str, int] = {}
    for x in items:
        at = str(x.get("asset_type") or "stock")
        type_counts[at] = type_counts.get(at, 0) + 1
    mix_parts = [
        f"{lbl} {type_counts[k]}"
        for k, lbl in (
            ("stock", "个股"),
            ("index", "指数"),
            ("benchmark", "基准"),
            ("sector", "行业"),
        )
        if type_counts.get(k, 0) > 0
    ]
    mix_str = " · ".join(mix_parts)

    if buy_items:
        buy_names = "、".join(str(x.get("name") or x.get("symbol"))[:6] for x in buy_items[:3])
        focus_line = f"<font color='red'>**{buy_names}**</font> 进入理想买点区，点下方一键诊股"
    elif alert_items:
        al_names = "、".join(str(x.get("name") or x.get("symbol"))[:6] for x in alert_items[:3])
        focus_line = f"<font color='orange'>**{al_names}**</font> 触发价格预警，注意核查风控"
    else:
        focus_line = "暂未触发理想买点或预警，继续按 20 日线耐心跟踪"

    cio_lines = [
        f"<font color='blue'>**结构**</font>  {mix_str or f'共 {len(items)} 只混排盯盘'}",
        f"<font color='{'red' if buy_items else ('orange' if alert_items else 'blue')}'>**重点**</font>  {focus_line}",
    ]

    # Streamlined one-screen layout: CIO focus box flows straight into the 300px 3-col radar table
    elements = [
        *degraded_els,
        _column_set(
            [_col([_md("\n".join(cio_lines))])],
            background_style="grey",
            flex_mode="none",
        ),
    ]

    # Mixed Watchlist 300px 3-col mobile-safe table (124 + 80 + 96 = 300px, every col >= 80px)
    rows: list[dict[str, Any]] = []
    for it in items[:15]:
        atype = str(it.get("asset_type") or "stock")
        atype_short = {"stock": "个股", "index": "指数", "benchmark": "基准", "sector": "行业"}.get(
            atype, "标的"
        )
        nm = str(it.get("name") or it.get("symbol"))[:9]
        is_y = bool(it.get("is_yield"))
        px_val = _f(it.get("price"))
        ma20_val = _f(it.get("ma20"))
        tgt_val = _f(it.get("target_buy_price"))
        px_str = _fmt_num(px_val, 3 if is_y else 2, "%" if is_y else "")
        chg_str = (
            _fmt_bp_colored(it.get("pct_chg_1d"))
            if is_y
            else _fmt_pct_colored(it.get("pct_chg_1d"), 2)
        )
        sc = _f(it.get("score"))
        sub_asset = f"{atype_short}·{sc:.0f}分" if sc is not None else atype_short

        # Accurate relative position vs 20D MA and optional target_buy_price
        if px_val is not None and ma20_val is not None and ma20_val > 0:
            d_ma20 = (px_val - ma20_val) * 100.0 if is_y else ((px_val / ma20_val) - 1.0) * 100.0
        else:
            d_ma20 = _f(it.get("dist_to_ma20_pct"))

        dist_tgt = _f(it.get("dist_to_target_pct"))
        if dist_tgt is None and px_val is not None and tgt_val is not None and tgt_val > 0:
            dist_tgt = (px_val - tgt_val) * 100.0 if is_y else ((px_val / tgt_val) - 1.0) * 100.0

        short_tag = _compact_radar_tag(str(it.get("short_tag") or ""))
        if it.get("is_vetoed"):
            zone_str = "<font color='red'>**排雷否决**</font>\n<font color='grey'>禁止买入</font>"
        elif it.get("buy_zone_triggered"):
            bz_sub = _short_buy_zone_tag(str(it.get("buy_zone_reason") or ""))
            zone_str = f"<font color='red'>**可买区**</font>\n<font color='grey'>{bz_sub}</font>"
        elif it.get("alert_triggered"):
            zone_str = (
                "<font color='orange'>**触发预警**</font>\n<font color='grey'>注意风控</font>"
            )
        elif dist_tgt is not None:
            tgt_s = f"距目标 {dist_tgt:+.0f}bp" if is_y else f"距目标 {dist_tgt:+.1f}%"
            zone_str = f"**{short_tag}**\n<font color='grey'>{tgt_s}</font>"
        elif d_ma20 is not None:
            if is_y:
                pos_s = f"上20 {abs(d_ma20):.0f}bp" if d_ma20 >= 0 else f"下20 {abs(d_ma20):.0f}bp"
            else:
                pos_s = f"上20 {abs(d_ma20):.1f}%" if d_ma20 >= 0 else f"下20 {abs(d_ma20):.1f}%"
            zone_str = f"**{short_tag}**\n<font color='grey'>{pos_s}</font>"
        else:
            zone_str = f"**{short_tag}**\n<font color='grey'>常态跟踪</font>"

        rows.append(
            {
                "asset": f"**{nm}**\n<font color='grey'>{sub_asset}</font>",
                "px": f"**{px_str}**\n{chg_str}",
                "zone": zone_str,
            }
        )

    elements.append(
        _table(
            columns=[
                {
                    "name": "asset",
                    "display_name": "自选标的",
                    "data_type": "lark_md",
                    "horizontal_align": "left",
                    "width": "124px",
                },
                {
                    "name": "px",
                    "display_name": "现价 / 日内",
                    "data_type": "lark_md",
                    "horizontal_align": "right",
                    "width": "80px",
                },
                {
                    "name": "zone",
                    "display_name": "信号 / 目标",
                    "data_type": "lark_md",
                    "horizontal_align": "right",
                    "width": "96px",
                },
            ],
            rows=rows,
            page_size=15,
            row_height="middle",
        )
    )

    # Concise ↳ buy-zone / alert summary + 20D momentum cross-check
    insight_parts: list[str] = []
    trig_items = (buy_items + [x for x in alert_items if not x.get("buy_zone_triggered")])[:3]
    if trig_items:
        insight_parts.append(" · ".join(_compact_trigger_reason(it) for it in trig_items))
    r20_cands = [
        (str(it.get("name") or it.get("symbol"))[:6], float(it["ret_20d_pct"]))
        for it in items
        if (not it.get("is_yield")) and _f(it.get("ret_20d_pct")) is not None
    ]
    if len(r20_cands) >= 2:
        r20_sorted = sorted(r20_cands, key=lambda x: x[1], reverse=True)
        lead_str = "、".join(f"{n}({v:+.1f}%)" for n, v in r20_sorted[:2])
        lag_n, lag_v = r20_sorted[-1]
        insight_parts.append(f"20日领涨：{lead_str} · 偏弱：{lag_n}({lag_v:+.1f}%)")
    if insight_parts:
        elements.append(_insight_md("\n".join(insight_parts)))

    # Balanced even quick-diagnose buttons (never 2+1 orphan row on mobile)
    prioritized = sorted(
        items,
        key=lambda x: (
            not bool(x.get("buy_zone_triggered")),
            not bool(x.get("alert_triggered")),
            -(_f(x.get("score")) if _f(x.get("score")) is not None else -1.0),
        ),
    )
    if len(buy_items) == 2:
        btn_items = prioritized[:2]
    elif len(prioritized) >= 4:
        btn_items = prioritized[:4]
    elif len(prioritized) >= 2:
        btn_items = prioritized[:2]
    else:
        btn_items = prioritized[:1]

    diag_btns: list[dict[str, Any]] = []
    for it in btn_items:
        atype = str(it.get("asset_type") or "stock")
        sym = str(it.get("symbol") or "")
        nm = str(it.get("name") or sym.split(".")[0])[:6]
        if atype == "sector":
            cb = {"rwb_action": "sector", "sector": str(it.get("name") or sym)}
        elif atype in {"index", "benchmark"}:
            cb = {"rwb_action": "index", "symbol": sym}
        else:
            cb = {"rwb_action": "stock", "symbol": sym}
        diag_btns.append(_button(f"诊·{nm}", callback_value=cb))
    elements.extend(_button_rows(diag_btns, max_per_row=2, balanced_four=True))

    elements.extend(
        _footer_actions(
            cockpit_url,
            "自选雷达 · 发送 /rwb 加自选 或 删自选 · 仅供参考",
            extra_buttons=[
                _button("刷新雷达", callback_value={"rwb_action": "watch"}, btn_type="primary"),
                _button("实时持仓", callback_value={"rwb_action": "positions"}),
            ],
        )
    )
    return _card_shell(
        title=f"自选雷达 · {len(items)} 只",
        subtitle=f"买点 {buy_cnt} 只 · 预警 {alert_cnt} 只 · 翻红 {up_cnt}/{len(items)}",
        template="red" if is_degraded else ("orange" if (buy_cnt > 0 or alert_cnt > 0) else "blue"),
        tags=[
            ("自选雷达", "blue"),
            (
                f"{buy_cnt} 只可买" if buy_cnt else "全线常态",
                "red" if buy_cnt else "blue",
            ),
        ],
        elements=elements,
    )


# ---------------------------------------------------------------------------
# 11. Independent 7-Mandate Rebalance Diff Card (Topic 7)
# ---------------------------------------------------------------------------


def _clean_mandate_copy(raw: str) -> str:
    """Normalize legacy mandate wording (土壤/电风扇/泡沫/EN codes) to unified plain Chinese."""
    txt = str(raw or "").strip()
    if not txt:
        return ""
    txt = (
        txt.replace("市场土壤分", "大盘趋势")
        .replace("宏观测度与土壤均在常态运行区间", "大盘趋势与估值均处常态区间")
        .replace("土壤允许轮动", "大盘趋势允许轮动")
        .replace("土壤", "大盘趋势")
        .replace("电风扇轮动", "板块轮动")
        .replace("电风扇", "板块轮动")
        .replace("泡沫温度", "估值温度")
        .replace("泡沫 ≥", "估值 ≥")
        .replace("泡沫>=", "估值 ≥")
        .replace("CN, HK, US", "A股/港股/美股")
        .replace("（CN, HK, US）", "（A股/港股/美股）")
        .replace(">=", "≥")
        .replace("<=", "≤")
    )
    return txt


def _mandate_asset_class_zh(symbol: str, name: str) -> str:
    """Short Chinese asset-class sub-label for mandate allocation rows."""
    sym = str(symbol or "").upper()
    nm = str(name or "")
    if "CASH" in sym or "现金" in nm or "货币" in nm:
        return "现金缓冲"
    if "BOND" in sym or "国债" in nm or "债" in nm:
        return "美债防御" if ("US_" in sym or "美" in nm) else "利率债"
    if "GC." in sym or "GOLD" in sym or "黄金" in nm:
        return "黄金避险"
    if sym.endswith(".SI"):
        return "申万行业"
    if sym.endswith(".HK") or "恒生" in nm:
        return "港股宽基"
    if sym.endswith(".US") or "纳斯达克" in nm or "标普" in nm:
        return "美股宽基"
    if "红利" in nm:
        return "红利价值"
    if "科创" in nm or "创业" in nm:
        return "双创成长"
    return "A股宽基"


def _analyze_mandate_allocation(
    *,
    eq_i: int,
    bd_i: int,
    gd_i: int,
    cs_i: int,
    diff_items: list[dict[str, Any]],
    has_prev: bool,
    turnover: float,
    ks_trig: bool,
) -> str:
    """Deterministic 1-line takeaway for the mandate target-weights table."""
    shield = bd_i + gd_i
    if bd_i == 0 and gd_i == 0 and cs_i == 0:
        base = "纯权益 100% 轮动配置，无债金缓冲"
    elif shield > 0 and cs_i == 0:
        base = f"股/债/金按 {eq_i}/{bd_i}/{gd_i} 配比（债金防御占 {shield}%）"
    elif shield > 0:
        base = f"股/债/金/现按 {eq_i}/{bd_i}/{gd_i}/{cs_i} 配比（债金防御占 {shield}%）"
    else:
        base = f"权益 {eq_i}% 配现金缓冲 {cs_i}%"

    if ks_trig:
        return f"{base}；风控红线已触发，自动向防御资产倾斜"
    if has_prev and turnover > 0.05:
        adds = [it for it in diff_items if str(it.get("action") or "") == "加仓"]
        cuts = [it for it in diff_items if str(it.get("action") or "") == "减仓"]
        if not adds and not cuts:
            return f"{base}；变动未达 1% 调仓阈值，维持当前权重不动"
        moves: list[str] = []
        if cuts:
            top_cut = min(cuts, key=lambda x: _f(x.get("delta_pct")) or 0.0)
            moves.append(
                f"重点减仓「{top_cut.get('name')}」{_f(top_cut.get('delta_pct')) or 0.0:+.1f}%"
            )
        if adds:
            top_add = max(adds, key=lambda x: _f(x.get("delta_pct")) or 0.0)
            prefix = "加仓" if moves else "重点加仓"
            moves.append(
                f"{prefix}「{top_add.get('name')}」{_f(top_add.get('delta_pct')) or 0.0:+.1f}%"
            )
        return f"{base}；本期单边换手 {turnover:.1f}%，{'、'.join(moves)}"
    if diff_items:
        ws = [_f(x.get("curr_weight_pct")) or 0.0 for x in diff_items]
        if len(ws) >= 2 and (max(ws) - min(ws)) < 0.5:
            return f"{base}；等权配置 {len(ws)} 个标的（各 {ws[0]:.1f}%），维持当前配置节奏"
        top_it = max(diff_items, key=lambda x: _f(x.get("curr_weight_pct")) or 0.0)
        top_nm = str(top_it.get("name") or top_it.get("symbol") or "核心资产")
        top_w = _f(top_it.get("curr_weight_pct")) or 0.0
        return f"{base}；「{top_nm}」权重居首（{top_w:.1f}%），维持当前配置节奏"
    return base


def build_mandate_allocation_card(
    data: dict[str, Any],
    *,
    is_default: bool = False,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build executive Feishu Card 2.0 for Independent 7-Mandate Allocation & Rebalance Diff.

    Unified v6 / Scheme A standard:
    - Fixes wind_light `badge_color` read bug (red tailwind, blue neutral).
    - Removes '默认' text, '●' dots, green safety colors, and 16:9 empty single-bar chart.
    - Single-row 4-col flow KPI + 300px 3-col mobile-safe table + ↳ takeaway + single-line footer.
    """
    _ = is_default  # Kept in signature for caller compatibility; card stays clean of '默认' text.
    if not data.get("available"):
        return _card_shell(
            title="组合配置深度卡暂不可用",
            subtitle=str(data.get("reason") or "未找到目标组合"),
            template="orange",
            tags=[("数据未就绪", "orange")],
            elements=[
                _md(
                    "支持 7 大标准组合：大类战术、全天候、全球配置、固收+、偏股混合、红利哑铃、行业轮动。"
                )
            ],
        )

    mid = str(data.get("mandate_id") or "equity_mixed")
    name = str(data.get("name") or _MANDATE_SHORT_ZH.get(mid, mid))
    short_name = str(data.get("short_name") or _MANDATE_SHORT_ZH.get(mid, name))
    group_raw = str(data.get("group_zh") or "标准模型组合")
    grp_short = (
        "跨资产"
        if "跨资产" in group_raw
        else ("偏股结构" if ("偏股" in group_raw or "权益" in group_raw) else group_raw[:4])
    )
    as_of = str(data.get("as_of_date") or "最新")
    as_of_mmdd = as_of[5:] if len(as_of) >= 10 else as_of
    reg_zh = str(data.get("regime_zh") or "箱体震荡")
    positioning = str(data.get("positioning") or grp_short).strip()
    formula_clean = _clean_mandate_copy(
        str(data.get("formula_summary") or "原生指数确定性量化配权")
    )

    wl = data.get("wind_light") or {}
    wl_label = str(wl.get("label") or "中性均衡")
    wl_color = str(wl.get("badge_color") or wl.get("text_color") or "blue")
    if wl_color == "green":
        wl_color = "blue"
    badge_clr = wl_color

    ac = data.get("asset_class_weights") or {}
    eq_i, bd_i, gd_i, cs_i = _round_alloc_to_100(
        _f(ac.get("equity")) or 0.0,
        _f(ac.get("bond")) or 0.0,
        _f(ac.get("gold")) or 0.0,
        _f(ac.get("cash")) or 0.0,
    )
    def_i = 100 - eq_i if (eq_i + bd_i + gd_i + cs_i) == 100 else (bd_i + gd_i + cs_i)

    diff = data.get("rebalance_diff") or {}
    diff_items = diff.get("items") or []
    prev_dt = diff.get("prev_snapshot_date")
    has_prev = bool(diff.get("has_prev_snapshot") or prev_dt)
    turnover = _f(diff.get("one_way_turnover_pct")) or 0.0
    raw_dir = str(diff.get("summary_direction") or "维持不变").strip()
    if raw_dir == "首次建仓基准":
        rebal_short, rebal_hero, rebal_clr = "目标配置", "目标配置", "blue"
    elif "减权益" in raw_dir:
        rebal_short = raw_dir.replace("防御", "")
        rebal_hero, rebal_clr = "防御减仓", "green"
    elif "加权益" in raw_dir:
        rebal_short = raw_dir.replace("进攻", "")
        rebal_hero, rebal_clr = "顺势加仓", "red"
    elif "结构换仓" in raw_dir:
        rebal_short, rebal_hero, rebal_clr = "结构换仓", "结构换仓", "orange"
    elif "维持" in raw_dir:
        rebal_short, rebal_hero, rebal_clr = "维持不变", "维持不变", "blue"
    else:
        rebal_short, rebal_hero, rebal_clr = raw_dir[:8], raw_dir[:4], "blue"

    ks = data.get("kill_switch") or {}
    ks_trig = bool(ks.get("triggered"))
    ks_rule = _clean_mandate_copy(str(ks.get("rule") or "严守最大回撤与高轮动降仓底线"))
    ks_reason = _clean_mandate_copy(str(ks.get("reason") or "当前处于常态运行区间"))
    hdev = data.get("holdings_deviation") or {}

    # Top 3-line CIO Executive Box (Positioning / Quant Logic / Risk Status & Redline)
    ks_tag_clr = "red" if ks_trig else "blue"
    ks_prefix = "<font color='red'>**触发防守**</font> — " if ks_trig else ""
    exec_lines = [
        f"<font color='blue'>**定位**</font>  **{name}** · {positioning}（<font color='{wl_color}'>**{wl_label}**</font>）",
        f"<font color='orange'>**逻辑**</font>  {formula_clean}",
        f"<font color='{ks_tag_clr}'>**风控**</font>  {ks_prefix}{ks_reason} <font color='grey'>｜ 红线：{ks_rule}</font>",
    ]

    # Single-row 4-col Flow KPI (Scheme A: blue for normal/safe, red for high-beta/triggered)
    eq_clr = "red" if eq_i >= 60 else "blue"
    def_sub = f"债{bd_i}·金{gd_i}·现{cs_i}" if def_i > 0 else "纯权益配置"
    rebal_sub = f"换手 {turnover:.1f}%" if has_prev else "目标配比"
    soil_v = _f(data.get("soil_score"))
    ks_sub = f"趋势 {soil_v:.1f}" if soil_v is not None else wl_label

    kpi_cells = [
        (
            f"<font color='grey'>股票权益</font>\n"
            f"{_kpi_hero(f'{eq_i}%', eq_clr)}\n"
            f"<font color='grey'>{reg_zh}</font>"
        ),
        (
            f"<font color='grey'>防御缓冲</font>\n"
            f"{_kpi_hero(f'{def_i}%', 'blue')}\n"
            f"<font color='grey'>{def_sub}</font>"
        ),
        (
            f"<font color='grey'>下期调仓</font>\n"
            f"{_kpi_hero(rebal_hero, rebal_clr)}\n"
            f"<font color='grey'>{rebal_sub}</font>"
        ),
        (
            f"<font color='grey'>风控状态</font>\n"
            f"{_kpi_hero('触发防守' if ks_trig else '常态运行', ks_tag_clr)}\n"
            f"<font color='grey'>{ks_sub}</font>"
        ),
    ]

    elements: list[dict[str, Any]] = [
        _column_set(
            [_col([_md("\n".join(exec_lines))])], background_style="grey", flex_mode="none"
        ),
        _column_set(
            [_col([_md(c)], weight=1) for c in kpi_cells],
            background_style="grey",
            flex_mode="flow",
        ),
    ]

    # Section 1: 300px 3-col Current vs Next Rebalance Table + ↳ Takeaway
    elements.append(_hr())
    prev_mmdd = str(prev_dt)[5:] if prev_dt and len(str(prev_dt)) >= 10 else str(prev_dt or "")
    elements.append(
        _section_title(
            "当前权重与下期调仓",
            (
                f"当前({prev_mmdd}) → 下期目标 · 原生指数口径"
                if has_prev and prev_mmdd
                else "原生指数口径"
            ),
        )
    )
    if diff_items:
        t_rows: list[dict[str, Any]] = []
        for it in diff_items[:10]:
            sym = str(it.get("symbol") or "")
            raw_nm = str(it.get("name") or sym)
            disp_nm = "现金货币" if raw_nm == "现金/货币基准" else raw_nm[:8]
            cls_zh = _mandate_asset_class_zh(sym, raw_nm)
            curr_w = _f(it.get("curr_weight_pct"))
            prev_w = _f(it.get("prev_weight_pct"))
            act = str(it.get("action") or "维持").strip()
            delta_v = _f(it.get("delta_pct")) or 0.0
            delta_r = round(delta_v, 1)

            is_cash = sym.upper() == "CASH_CNY" or "现金" in disp_nm
            if act == "加仓":
                act_lbl = "留现" if is_cash else "加仓"
                chg_md = f"<font color='red'>{act_lbl} {delta_r:+.1f}%</font>"
            elif act == "减仓":
                act_lbl = "动用" if is_cash else "减仓"
                chg_md = f"<font color='green'>{act_lbl} {delta_r:+.1f}%</font>"
            else:
                chg_md = "<font color='grey'>维持</font>"

            prev_md = f"{_fmt_num(prev_w, 1, '%')}" if has_prev else "<font color='grey'>—</font>"
            t_rows.append(
                {
                    "asset": f"**{disp_nm}**\n<font color='grey'>{cls_zh}</font>",
                    "prev": prev_md,
                    "next": f"**{_fmt_num(curr_w, 1, '%')}**\n{chg_md}",
                }
            )
        elements.append(
            _table(
                columns=[
                    {
                        "name": "asset",
                        "display_name": "配置标的",
                        "data_type": "lark_md",
                        "horizontal_align": "left",
                        "width": "128px",
                    },
                    {
                        "name": "prev",
                        "display_name": "当前权重",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "80px",
                    },
                    {
                        "name": "next",
                        "display_name": "下期调仓",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "92px",
                    },
                ],
                rows=t_rows,
                page_size=10,
                row_height="middle",
            )
        )
        m_take = _analyze_mandate_allocation(
            eq_i=eq_i,
            bd_i=bd_i,
            gd_i=gd_i,
            cs_i=cs_i,
            diff_items=diff_items,
            has_prev=has_prev,
            turnover=turnover,
            ks_trig=ks_trig,
        )
        if m_take:
            elements.append(_insight_md(m_take))

    # Optional Personal Holdings Deviation Box (shown only when real holdings comparison exists)
    if hdev and hdev.get("summary_text"):
        h_lines = [f"<font color='grey'>持仓对账</font>  {hdev['summary_text']}"]
        for warn in (hdev.get("concentration_warnings") or [])[:2]:
            h_lines.append(f"<font color='orange'>集中度提醒：{warn}</font>")
        elements.append(
            _column_set(
                [_col([_md("\n".join(h_lines))])], background_style="grey", flex_mode="none"
            )
        )

    # Quick-diagnose buttons: prioritize largest rebalance movers (|delta|), then target weight
    delta_by_sym = {
        str(it.get("symbol") or ""): abs(_f(it.get("delta_pct")) or 0.0) for it in diff_items
    }
    underlyings = sorted(
        data.get("diagnosable_underlyings") or [],
        key=lambda u: (
            delta_by_sym.get(str(u.get("symbol") or ""), 0.0),
            _f(u.get("weight_pct")) or 0.0,
        ),
        reverse=True,
    )
    u_btns: list[dict[str, Any]] = []
    for u in underlyings[:3]:
        usym = str(u.get("symbol") or "")
        unm = str(u.get("name") or usym)
        short_u = (
            unm.replace("10Y中国国债", "10Y国债")
            .replace("10Y美国国债", "10Y美债")
            .replace("COMEX黄金", "黄金")
            .replace("纳斯达克", "纳指")[:6]
        )
        utype = str(u.get("asset_type") or "index")
        cb = (
            {"rwb_action": "sector", "sector": unm}
            if utype == "sector"
            else {"rwb_action": "index", "symbol": usym}
        )
        u_btns.append(_button(f"诊·{short_u}", callback_value=cb, size="small", weight=1))
    if u_btns:
        elements.append(_column_set(u_btns, background_style="default", flex_mode="none"))

    footer_note = f"组合配置 {as_of_mmdd} · PIT 研究湖 · 仅供参考"
    elements.extend(
        _footer_actions(
            cockpit_url,
            footer_note,
            extra_buttons=[
                _button(
                    "刷新组合",
                    callback_value={"rwb_action": "mandate", "mandate_id": mid},
                    btn_type="primary",
                ),
                _button(
                    "周报总控台", callback_value={"rwb_action": "refresh_brief", "tier": "weekly"}
                ),
                _button("持仓账本", callback_value={"rwb_action": "positions"}),
            ],
        )
    )
    is_degraded = bool(data.get("data_degraded"))
    hdr_tags: list[tuple[str, str]] = [(grp_short, "purple"), (wl_label, badge_clr)]
    if ks_trig:
        hdr_tags.append(("触风控线", "orange"))
    return _card_shell(
        title=f"RWB 组合 · {short_name}",
        subtitle=f"{grp_short} · 权益 {eq_i}% / 防御 {def_i}% · {rebal_short}",
        template="red" if (ks_trig or is_degraded) else "violet",
        tags=hdr_tags,
        elements=elements,
    )


# ---------------------------------------------------------------------------
# 12. Research / Announcement Intake Summary Card (Topic 4C)
# ---------------------------------------------------------------------------


def _truncate_filename_mid(name: str, max_len: int = 34) -> str:
    """Middle-truncate long filenames while preserving extension."""
    s = str(name or "").strip()
    if len(s) <= max_len:
        return s
    dot = s.rfind(".")
    if 0 < dot < len(s) - 1 and len(s) - dot <= 8:
        ext = s[dot:]
        stem = s[:dot]
        keep = max(8, max_len - len(ext) - 1)
        head = max(5, int(keep * 0.65))
        tail = max(3, keep - head)
        return f"{stem[:head]}…{stem[-tail:]}{ext}"
    return s[: max_len - 1] + "…"


def build_research_intake_card(
    data: dict[str, Any],
    *,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build Topic 4C structured Research / Announcement Intake Summary Card (v6 / Scheme A)."""
    kind = str(data.get("intake_kind") or "text").lower()
    kind_zh = {"pdf": "PDF 研报", "url": "链接速递", "text": "投研笔记"}.get(kind, "投研素材")
    filename = str(data.get("filename") or data.get("source") or "投研资料").strip()
    disp_filename = _truncate_filename_mid(filename, max_len=34)
    report = data.get("report") or {}
    ingested = int(report.get("ingested_files") or 0)
    skipped = int(report.get("skipped_duplicates") or 0)
    filtered_noise = int(report.get("filtered_noise_files") or 0)
    failed = int(report.get("failed_files") or 0)
    atoms = int(report.get("total_atoms") or 0)
    raw_touched = [
        str(n).strip()
        for n in (report.get("touched_nodes") or data.get("touched_nodes") or [])
        if str(n).strip()
    ]
    touched = [n.replace("ind_sw1_", "").replace("_", " ") for n in raw_touched]
    key_points = [str(p).strip() for p in (data.get("key_points") or []) if str(p).strip()][:3]
    linked_symbols = list(data.get("linked_symbols") or [])

    # 5-state Scheme A mapping (no green for success; green reserved strictly for A-share down)
    if failed > 0 and ingested == 0:
        status_lbl, status_clr, header_tpl = "入库失败", "red", "red"
        subtitle = "文件解析异常 · 请检查源文件"
        footer_suffix = "处理异常请重试"
    elif ingested > 0:
        status_lbl, status_clr, header_tpl = "已入库", "blue", "blue"
        sub_parts: list[str] = [f"抽取 {atoms} 条要点" if atoms > 0 else "已成功归档"]
        if touched:
            sub_parts.append(f"关联 {len(touched)} 个主题")
        subtitle = " · ".join(sub_parts)
        footer_suffix = "已纳入知识库"
    elif skipped > 0:
        status_lbl, status_clr, header_tpl = "重复已跳过", "orange", "orange"
        subtitle = "知识库已有相同内容 · 已自动去重"
        footer_suffix = "重复素材已去重"
    elif filtered_noise > 0:
        status_lbl, status_clr, header_tpl = "已过滤噪声", "grey", "grey"
        subtitle = "未达投研价值门槛 · 已自动过滤"
        footer_suffix = "低价值素材已过滤"
    else:
        status_lbl, status_clr, header_tpl = "待处理", "blue", "blue"
        subtitle = "已受理并进入待解析队列"
        footer_suffix = "已受理待归类"

    archive_txt = " · ".join(touched[:4]) if touched else "已暂存待归类"
    raw_ts = data.get("ingested_at") or data.get("executed_at")
    if raw_ts:
        ts_short, _ = _parse_intraday_exec_time(raw_ts)
    else:
        ts_short = datetime.now(timezone(timedelta(hours=8))).strftime("%m-%d %H:%M")
    footer_note = f"投研入库 {ts_short} · {footer_suffix}"

    elements: list[dict[str, Any]] = [
        _column_set(
            [
                _col(
                    [
                        _md(
                            f"<font color='blue'>**来源**</font>  {disp_filename}\n"
                            f"<font color='blue'>**归档**</font>  {archive_txt}"
                        )
                    ]
                )
            ],
            background_style="grey",
            flex_mode="none",
        )
    ]

    if key_points:
        elements.append(_section_title("核心要点速览", f"精选 {len(key_points)} 条"))
        kp_lines = [f"**{idx}.** {pt[:96]}" for idx, pt in enumerate(key_points, 1)]
        elements.append(_md("\n".join(kp_lines)))

    if linked_symbols:
        dedup_syms: list[dict[str, str]] = []
        seen_s: set[str] = set()
        for s in linked_symbols:
            if isinstance(s, dict):
                sym = str(s.get("symbol") or "").strip()
                nm = str(s.get("name") or sym.split(".")[0]).strip()
            else:
                sym = str(s or "").strip()
                nm = sym.split(".")[0]
            if sym and sym not in seen_s:
                seen_s.add(sym)
                dedup_syms.append({"symbol": sym, "name": nm[:6]})
        if dedup_syms:
            elements.append(_section_title("关联标的", "点击一键诊股"))
            if len(dedup_syms) <= 3:
                row_btns = [
                    _button(
                        f"诊·{t['name']}",
                        callback_value={"rwb_action": "stock", "symbol": t["symbol"]},
                        size="small",
                        weight=1,
                    )
                    for t in dedup_syms
                ]
                elements.append(_column_set(row_btns, background_style="default", flex_mode="none"))
            else:
                q_btns = [
                    _button(
                        f"诊·{t['name']}",
                        callback_value={"rwb_action": "stock", "symbol": t["symbol"]},
                    )
                    for t in dedup_syms[:4]
                ]
                elements.extend(_button_rows(q_btns, max_per_row=2, balanced_four=True))
                rem = dedup_syms[4:8]
                if rem:
                    rem_txt = "、".join(t["name"] for t in rem)
                    elements.append(_md(f"<font color='grey'>↳ 另提及：{rem_txt}</font>"))

    elements.extend(
        _footer_actions(
            cockpit_url,
            footer_note,
            extra_buttons=[
                _button("实时持仓", callback_value={"rwb_action": "positions"}, btn_type="primary"),
                _button("自选雷达", callback_value={"rwb_action": "watch"}),
            ],
        )
    )
    return _card_shell(
        title=f"投研入库 · {kind_zh}",
        subtitle=subtitle,
        template=header_tpl,
        tags=[(status_lbl, status_clr)],
        elements=elements,
    )


# ---------------------------------------------------------------------------
# 13. `/rwb` 6-Button Command Hub Card (Topic 5)
# ---------------------------------------------------------------------------


def build_command_hub_card(
    *,
    default_mandate_name: str = "偏股混合",
    open_positions_count: int = 0,
    watchlist_count: int = 0,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build Topic 5 `/rwb` 6-Button Quick Command Hub Card (v6 / mobile 2x3 grid + collapsible manual)."""
    mandate_lbl = str(default_mandate_name or "偏股混合").strip()
    row1 = [
        _button(
            "盘前早参",
            callback_value={"rwb_action": "refresh_brief", "tier": "pre_market"},
            btn_type="primary",
            size="small",
            weight=1,
        ),
        _button(
            "午盘快报",
            callback_value={"rwb_action": "refresh_brief", "tier": "midday"},
            size="small",
            weight=1,
        ),
        _button(
            "盘后复盘",
            callback_value={"rwb_action": "refresh_brief", "tier": "daily_post_close"},
            size="small",
            weight=1,
        ),
    ]
    row2 = [
        _button(
            "周报总控",
            callback_value={"rwb_action": "refresh_brief", "tier": "weekly"},
            size="small",
            weight=1,
        ),
        _button(
            "实时持仓",
            callback_value={"rwb_action": "positions"},
            size="small",
            weight=1,
        ),
        _button(
            "自选雷达",
            callback_value={"rwb_action": "watch"},
            size="small",
            weight=1,
        ),
    ]

    manual_blocks = [
        _md(
            "<font color='blue'>**1. 直发诊断与看板**</font>\n"
            "**600519** / **沪深300** / **电子** / **黄金**  <font color='grey'>直发即出诊断</font>\n"
            "**m** <font color='grey'>入口</font>   **p** <font color='grey'>持仓</font>   **w** <font color='grey'>自选</font>\n"
            "**am** <font color='grey'>盘前</font>   **mid** <font color='grey'>午盘</font>   **pm** <font color='grey'>盘后</font>   **wk** <font color='grey'>周报</font>"
        ),
        _md(
            "<font color='blue'>**2. 自选与 7 大组合**</font>\n"
            "**+ 600519** <font color='grey'>加自选</font>    **- 600519** <font color='grey'>删自选</font>\n"
            "**组合 全天候**  <font color='grey'>查看组合调仓</font>\n"
            "**组合 默认 大类战术**  <font color='grey'>切换默认主组合</font>\n"
            "<font color='grey'>可选：大类战术 · 全天候 · 全球配置 · 固收+ · 偏股混合 · 红利哑铃 · 行业轮动</font>"
        ),
        _md(
            "<font color='blue'>**3. 交易记账（免切中文键盘）**</font>\n"
            "**b 300308 445 100 410**  <font color='grey'>买（代码 价 股数 止损）</font>\n"
            "**sl 600519 1450**  <font color='grey'>修改止损价</font>\n"
            "**s 600519 1580**  <font color='grey'>卖出平仓（价可省略）</font>"
        ),
        _md(
            "<font color='blue'>**4. 投研入库**</font>\n"
            "直接转发 **https://...** 链接或 **PDF 文件** 自动归档\n"
            "<font color='grey'>↳ 原有 /rwb 中文指令（如 /rwb 买 300308 445 100股 止损 410）全部兼容</font>"
        ),
    ]

    elements: list[dict[str, Any]] = [
        _section_title("一键直达", "点击秒推最新卡片"),
        _column_set(row1, background_style="default", flex_mode="none"),
        _column_set(row2, background_style="default", flex_mode="none"),
        _column_set(
            [
                _col(
                    [
                        _md(
                            "<font color='blue'>**诊断**</font>  直发代码或简称（600519 / 沪深300 / 电子）\n"
                            "<font color='blue'>**记账**</font>  b 买入 · sl 改止损 · s 卖出（详看下方）\n"
                            "<font color='blue'>**入库**</font>  直接转发研报链接或 PDF 文件自动归档"
                        )
                    ]
                )
            ],
            background_style="grey",
            flex_mode="none",
        ),
        _collapsible(
            "展开查看：完整指令手册与示例",
            manual_blocks,
            expanded=False,
        ),
        *_footer_actions(
            cockpit_url,
            "发 m / ? 随时呼出 · 直发代码即诊断 · 兼容 /rwb",
            extra_buttons=[],
        ),
    ]
    return _card_shell(
        title="投研快捷入口",
        subtitle=f"主组合 {mandate_lbl} · 在持 {open_positions_count} 只 · 自选 {watchlist_count} 只",
        template="blue",
        tags=[("发 m 呼出", "neutral")],
        elements=elements,
    )


# ---------------------------------------------------------------------------
# 14. Compact Trade Receipt Card (`buy` / `stop` / `sell`, Topic 5)
# ---------------------------------------------------------------------------


def _fmt_cny_compact(val: float | None) -> str:
    if val is None:
        return ""
    av = abs(float(val))
    if av >= 10_000:
        return f"{av / 10_000:.2f} 万"
    return f"{av:,.0f} 元"


def build_trade_receipt_card(
    data: dict[str, Any],
    *,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build Topic 5 compact trade receipt card for buy / stop / sell confirmations (v6)."""
    action = str(data.get("action") or "buy").lower()
    sym = str(data.get("symbol") or "标的")
    sym_code = sym.split(".")[0]
    name = str(data.get("name") or sym_code)[:8]
    price = _f(data.get("price"))
    stop_px = _f(data.get("stop_loss_price"))
    old_stop = _f(data.get("old_stop_loss_price"))
    ref_stop = _f(data.get("suggested_stop_price"))
    shares = _f(data.get("shares"))
    amount = _f(data.get("amount"))
    avg_cost = _f(data.get("avg_cost"))
    realized_pnl = _f(data.get("realized_pnl_pct"))
    is_vetoed = bool(data.get("veto_triggered"))

    raw_ts = data.get("executed_at")
    if raw_ts:
        ts_short, _ = _parse_intraday_exec_time(raw_ts)
    else:
        ts_short = datetime.now(timezone(timedelta(hours=8))).strftime("%m-%d %H:%M")

    if action == "buy":
        title = f"买入回执 · {name}"
        subtitle = f"{sym} · 已计入持仓与风控监控"
        tpl = "blue"
        tag = ("买入建仓", "red")
        deal_amt = (
            amount
            if amount is not None
            else (price * shares if (price is not None and shares is not None) else None)
        )
        if price is not None and shares is not None and deal_amt is not None:
            deal_txt = f"**{price:.2f}** × **{shares:,.0f} 股**（约 {_fmt_cny_compact(deal_amt)}）"
        elif price is not None and deal_amt is not None:
            deal_txt = f"**{price:.2f}** · 约 {_fmt_cny_compact(deal_amt)}"
        else:
            deal_txt = f"**{_fmt_num(price, 2)}** · 等权口径（未填仓位）"

        if stop_px is not None:
            stop_dd = (
                round((stop_px / price - 1.0) * 100.0, 1)
                if (price is not None and price > 0)
                else None
            )
            if stop_dd is not None and stop_dd < 0:
                max_loss = (
                    (price - stop_px) * shares
                    if (price is not None and shares is not None)
                    else (
                        deal_amt * (1.0 - stop_px / price)
                        if (deal_amt is not None and price is not None and price > 0)
                        else None
                    )
                )
                loss_bit = (
                    f" · 触损约亏 {_fmt_cny_compact(max_loss)}"
                    if (max_loss is not None and max_loss > 0)
                    else ""
                )
                stop_txt = f"**{stop_px:.2f}**（回撤 <font color='green'>{stop_dd:+.1f}%</font>{loss_bit}）"
            elif stop_dd is not None:
                stop_txt = f"<font color='orange'>**{stop_px:.2f}**（高于买入价 {stop_dd:+.1f}%，请核对）</font>"
            else:
                stop_txt = f"**{stop_px:.2f}**（已生效）"
        else:
            hint_px = (
                ref_stop
                if (ref_stop is not None and ref_stop > 0)
                else (round(price * 0.92, 2) if (price is not None and price > 0) else None)
            )
            hint_lbl = "参考防守位" if (ref_stop is not None and ref_stop > 0) else "参考 -8% 位"
            if hint_px is not None:
                stop_txt = (
                    f"<font color='orange'>未设止损</font>"
                    f"（{hint_lbl} **{hint_px:.2f}**，发 sl {sym_code} {hint_px:.2f} 补设）"
                )
            else:
                stop_txt = (
                    f"<font color='orange'>未设止损</font>（可随时发 sl {sym_code} 价格 补设）"
                )

        body_lines = [
            f"<font color='blue'>**成交**</font>  {deal_txt}",
            f"<font color='blue'>**止损**</font>  {stop_txt}",
        ]
        if is_vetoed:
            body_lines.append(
                "<font color='red'>**排雷**</font>  该标的当前命中排雷一票否决红线，请务必复核风控！"
            )
    elif action == "stop":
        title = f"止损回执 · {name}"
        subtitle = f"{sym} · 盘中止损防线已更新"
        tpl = "orange"
        tag = ("止损更新", "orange")
        if price is not None and price > 0 and stop_px is not None:
            dd_pct = round((stop_px / price - 1.0) * 100.0, 1)
            dd_col = "green" if dd_pct < 0 else "red"
            shield_txt = f"较参考成本 {price:.2f} 偏离 <font color='{dd_col}'>{dd_pct:+.1f}%</font> · 盘中监控已同步"
        else:
            shield_txt = "盘中止损防线已同步生效"
        body_lines = [
            f"<font color='orange'>**调整**</font>  {_fmt_num(old_stop, 2, missing='未设')} → **{_fmt_num(stop_px, 2)}**",
            f"<font color='blue'>**防线**</font>  {shield_txt}",
        ]
    else:
        title = f"卖出回执 · {name}"
        subtitle = f"{sym} · 已完成平仓结算"
        tpl = "green"
        tag = ("卖出平仓", "green")
        pnl_txt = _fmt_pct_colored(realized_pnl, 2, missing="待核算")
        if price is not None and avg_cost is not None and shares is not None:
            pnl_amt = (price - avg_cost) * shares
            amt_col = "red" if pnl_amt > 0 else ("green" if pnl_amt < 0 else "grey")
            amt_sign = "+" if pnl_amt > 0 else ("-" if pnl_amt < 0 else "")
            pnl_txt = (
                f"{pnl_txt}（<font color='{amt_col}'>{amt_sign}{_fmt_cny_compact(pnl_amt)}</font>）"
            )
        body_lines = [
            f"<font color='blue'>**成交**</font>  卖出 **{_fmt_num(price, 2, missing='市价')}** · 参考成本 **{_fmt_num(avg_cost, 2, missing='未记录')}**",
            f"<font color='blue'>**盈亏**</font>  本笔实现 {pnl_txt}",
        ]

    elements: list[dict[str, Any]] = [
        _column_set(
            [_col([_md("\n".join(body_lines))])], background_style="grey", flex_mode="none"
        ),
        *_footer_actions(
            cockpit_url,
            f"交易回执 {ts_short} · 已同步持仓账本",
            extra_buttons=[
                _button("实时持仓", callback_value={"rwb_action": "positions"}, btn_type="primary"),
                _button(f"诊·{name[:6]}", callback_value={"rwb_action": "stock", "symbol": sym}),
            ],
        ),
    ]
    return _card_shell(
        title=title,
        subtitle=subtitle,
        template=tpl,
        tags=[tag],
        elements=elements,
    )
