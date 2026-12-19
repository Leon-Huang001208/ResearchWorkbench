"""Feishu Interactive Card JSON 2.0 builders for Research Workbench (V3 Executive Edition).

Design principles:
- Zero inline code backticks around metrics or Chinese text (clean dark/light rendering).
- Executive-first layout: 10-second plain-Chinese market diagnosis + stance at the top.
- Zero dense text walls: side-by-side grey column cards for comparisons (gainers vs losers,
  aggressive vs balanced, margin vs LHB, themes vs macro calendar) and native Card 2.0
  tables (<=5 per card) for multi-column data (cross-asset, hot themes, LHB, candidates).
- Human-friendly units (亿元 / 万亿) and plain-Chinese translations for crowding & regimes.
- Strictly pure-stdlib, enforcing Feishu Card 2.0 UTF-8 (<28 KiB) & table (<=5) limits.
"""

from __future__ import annotations

import json
import logging
import math
import os
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_COCKPIT_URL = "http://127.0.0.1:8088/#/market?view=cockpit"
MAX_CARD_UTF8_BYTES = 28_000
MAX_TABLES_PER_CARD = 5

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

SENTIMENT_ZH: dict[str, str] = {
    "ice": "冰点",
    "start": "启动",
    "ferment": "发酵",
    "climax": "高潮",
    "ebb": "退潮",
    "unknown": "中性",
}

DECAY_LIGHT_BADGE: dict[str, str] = {
    "GREEN_HEALTHY": "<font color='green'>● 健康</font>",
    "YELLOW_DECAY_WATCH": "<font color='orange'>● 降权</font>",
    "RED_SUSPEND": "<font color='red'>● 熔断</font>",
}


def _resolve_cockpit_url(explicit: str | None = None) -> str:
    if explicit and explicit != DEFAULT_COCKPIT_URL:
        return explicit
    env_url = os.environ.get("RWB_COCKPIT_URL", "").strip()
    return env_url or (explicit or DEFAULT_COCKPIT_URL)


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


def _fmt_num(val: Any, digits: int = 1, suffix: str = "", signed: bool = False) -> str:
    num = _f(val)
    if num is None:
        return "--"
    fmt = f"{num:+.{digits}f}" if signed else f"{num:.{digits}f}"
    return f"{fmt}{suffix}"


def _fmt_wan_smart(wan_val: Any, *, signed: bool = False) -> str:
    """Format 万元 values cleanly: >= 10,000 万 -> 亿元."""
    num = _f(wan_val)
    if num is None:
        return "--"
    if abs(num) >= 10_000.0:
        yi = num / 10_000.0
        return f"{yi:+.2f} 亿" if signed else f"{yi:.2f} 亿"
    return f"{num:+,.0f} 万" if signed else f"{num:,.0f} 万"


def _fmt_yi_smart(yi_val: Any, *, signed: bool = False) -> str:
    """Format 亿元 values cleanly: >= 10,000 亿 -> 万亿."""
    num = _f(yi_val)
    if num is None:
        return "--"
    if abs(num) >= 10_000.0:
        wy = num / 10_000.0
        return f"{wy:+.2f} 万亿" if signed else f"{wy:.2f} 万亿"
    return f"{num:+.1f} 亿" if signed else f"{num:,.1f} 亿"


def _fmt_pct_colored(val: Any, digits: int = 2, *, invert: bool = False) -> str:
    """A-share convention: red for gain, green for drop."""
    num = _f(val)
    if num is None:
        return "<font color='grey'>--</font>"
    text = f"{num:+.{digits}f}%"
    if abs(num) < 1e-9:
        return f"<font color='grey'>{text}</font>"
    is_up = num > 0
    if invert:
        is_up = not is_up
    color = "red" if is_up else "green"
    return f"<font color='{color}'>{text}</font>"


def _fmt_bp_colored(val: Any) -> str:
    """Format bond yield delta in basis points (bp)."""
    num = _f(val)
    if num is None:
        return "<font color='grey'>--</font>"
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


def _soil_band(score: float | None) -> tuple[str, str]:
    if score is None:
        return "未知", "grey"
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
        return "未知", "grey"
    if speed >= 80:
        return "过快·禁追高", "red"
    if speed >= 70:
        return "偏快·控节奏", "orange"
    if speed >= 50:
        return "正常轮动", "blue"
    return "主线聚焦", "green"


def _bubble_band(temp: float | None) -> tuple[str, str]:
    if temp is None:
        return "未知", "grey"
    if temp >= 85:
        return "过热锁仓", "red"
    if temp >= 70:
        return "偏热警惕", "orange"
    if temp >= 40:
        return "中性健康", "blue"
    return "低位安全", "green"


def _crowd_badge(val: Any) -> str:
    num = _f(val)
    if num is None:
        return "<font color='grey'>拥挤度未知</font>"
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
    return {"tag": "markdown", "content": content}


def _hr() -> dict[str, Any]:
    return {"tag": "hr"}


def _section_title(title: str, note: str = "") -> dict[str, Any]:
    suffix = f"  <font color='grey'>{note}</font>" if note else ""
    return _md(f"**{title}**{suffix}")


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


def _table(
    columns: list[dict[str, Any]],
    rows: list[dict[str, Any]],
    *,
    page_size: int = 10,
    row_height: str = "low",
) -> dict[str, Any]:
    return {
        "tag": "table",
        "page_size": max(1, min(int(page_size), 20)),
        "row_height": row_height,
        "header_style": {
            "text_align": "left",
            "text_size": "notation",
            "background_style": "grey",
            "text_color": "grey",
            "bold": True,
            "lines": 1,
        },
        "columns": columns,
        "rows": rows,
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
            "title": {"tag": "plain_text", "content": title},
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
) -> list[dict[str, Any]]:
    resolved_url = _resolve_cockpit_url(cockpit_url)
    els: list[dict[str, Any]] = [
        _hr(),
        _md(f"<font color='grey'>{note}</font>"),
    ]
    btn_cols: list[dict[str, Any]] = []
    if resolved_url:
        btn_cols.append(
            _col(
                [
                    {
                        "tag": "button",
                        "text": {"tag": "plain_text", "content": "打开 PIT 投研指挥舱"},
                        "type": "primary",
                        "size": "small",
                        "width": "fill",
                        "behaviors": [{"type": "open_url", "default_url": resolved_url}],
                    }
                ],
                weight=2,
            )
        )
    if refresh_tier or refresh_symbol:
        refresh_label = "刷新诊断" if refresh_symbol else "刷新简报"
        refresh_payload = (
            {"rwb_action": "stock", "symbol": refresh_symbol}
            if refresh_symbol
            else {"rwb_action": "refresh_brief", "tier": refresh_tier}
        )
        btn_cols.append(
            _col(
                [
                    {
                        "tag": "button",
                        "text": {"tag": "plain_text", "content": refresh_label},
                        "type": "default",
                        "size": "small",
                        "width": "fill",
                        "behaviors": [{"type": "callback", "value": refresh_payload}],
                    }
                ],
                weight=1,
            )
        )
        btn_cols.append(
            _col(
                [
                    {
                        "tag": "button",
                        "text": {"tag": "plain_text", "content": "持仓账本"},
                        "type": "default",
                        "size": "small",
                        "width": "fill",
                        "behaviors": [{"type": "callback", "value": {"rwb_action": "positions"}}],
                    }
                ],
                weight=1,
            )
        )
    if btn_cols:
        els.append(_column_set(btn_cols, background_style="default", flex_mode="none"))
    return els


def _render_soil_trend_chart(soil_trend_20d: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Bloomberg-style smooth gradient area VChart for trailing 20D market soil score."""
    pts = [p for p in (soil_trend_20d or []) if p.get("date") and _f(p.get("score")) is not None]
    if len(pts) < 4:
        return []
    sliced = pts[-20:]
    values = [{"date": str(p["date"]), "score": round(float(p["score"]), 1)} for p in sliced]
    scores = [v["score"] for v in values]
    y_min = max(0, int((min(scores) - 8) // 10) * 10)
    y_max = min(100, max(60, int((max(scores) + 12) // 10 + 1) * 10))
    last_val = scores[-1]

    mark_lines: list[dict[str, Any]] = []
    if y_min < 40 < y_max:
        mark_lines.append(
            {
                "y": 40,
                "label": {
                    "text": "震荡中轴 40",
                    "position": "insideEndTop",
                    "style": {"fill": "#94A3B8", "fontSize": 10},
                },
                "line": {"style": {"stroke": "#94A3B8", "lineDash": [4, 4], "lineWidth": 1}},
            }
        )
    if y_min < 55 <= y_max:
        mark_lines.append(
            {
                "y": 55,
                "label": {
                    "text": "主升线 55",
                    "position": "insideEndTop",
                    "style": {"fill": "#F43F5E", "fontSize": 10},
                },
                "line": {
                    "style": {
                        "stroke": "#F43F5E",
                        "lineDash": [4, 4],
                        "lineWidth": 1,
                        "strokeOpacity": 0.65,
                    }
                },
            }
        )

    return [
        {
            "tag": "chart",
            "aspect_ratio": "16:9",
            "chart_spec": {
                "type": "area",
                "color": ["#38BDF8"],
                "padding": {"top": 12, "right": 14, "bottom": 8, "left": 8},
                "title": {
                    "visible": True,
                    "text": f"近 20 日市场土壤分走势（最新 {last_val:.1f}）",
                    "textStyle": {"fontSize": 13, "fontWeight": "normal"},
                },
                "data": {"values": values},
                "xField": "date",
                "yField": "score",
                "line": {"style": {"lineWidth": 2.2, "curveType": "monotone"}},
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
                "label": {"visible": False},
                "markLine": mark_lines,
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
                        "label": {"style": {"fontSize": 10, "fill": "#94A3B8"}},
                    },
                    {
                        "orient": "bottom",
                        "domainLine": {"visible": False},
                        "tick": {"visible": False},
                        "label": {
                            "autoRotate": False,
                            "autoHide": True,
                            "style": {"fontSize": 10, "fill": "#94A3B8"},
                        },
                    },
                ],
            },
        }
    ]


def _render_allocation_donut_chart(dual_or_agg: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Sleek 2-bar horizontal stacked comparison chart (Aggressive vs Balanced)."""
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
            "aspect_ratio": "16:9",
            "chart_spec": {
                "type": "bar",
                "direction": "horizontal",
                "stack": True,
                "color": ["#3B82F6", "#06B6D4", "#F59E0B", "#64748B"],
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
                "bar": {"style": {"cornerRadius": 3}, "width": 20},
                "label": {
                    "visible": True,
                    "position": "inside",
                    "style": {"fontSize": 10, "fill": "#FFFFFF", "lineWidth": 0},
                },
                "legends": {"visible": True, "orient": "bottom", "position": "start"},
                "axes": [
                    {
                        "orient": "left",
                        "domainLine": {"visible": False},
                        "tick": {"visible": False},
                        "label": {"style": {"fontSize": 11}},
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


def _render_sector_diverging_bar_chart(
    top5: list[dict[str, Any]] | None,
    bot5: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """Red/green diverging horizontal bar chart for SW1 daily gainers vs losers."""
    items: list[dict[str, Any]] = []
    for x in (top5 or [])[:5]:
        v = _f(x.get("ret1_pct"))
        if v is not None:
            items.append({"name": str(x["name"]), "pct": round(v, 2), "dir": "领涨"})
    for x in reversed((bot5 or [])[:5]):
        v = _f(x.get("ret1_pct"))
        if v is not None:
            items.append({"name": str(x["name"]), "pct": round(v, 2), "dir": "领跌"})
    if len(items) < 4:
        return []
    bar_colors = ["#EF4444", "#10B981"] if items[0]["dir"] == "领涨" else ["#10B981", "#EF4444"]
    return [
        {
            "tag": "chart",
            "aspect_ratio": "16:9",
            "chart_spec": {
                "type": "bar",
                "direction": "horizontal",
                "color": bar_colors,
                "padding": {"top": 10, "right": 26, "bottom": 6, "left": 8},
                "title": {
                    "visible": True,
                    "text": "申万行业日内强弱分化 (%)",
                    "textStyle": {"fontSize": 13, "fontWeight": "normal"},
                },
                "data": {"values": items},
                "yField": "name",
                "xField": "pct",
                "seriesField": "dir",
                "bar": {"style": {"cornerRadius": 3}, "width": 11},
                "label": {
                    "visible": True,
                    "position": "outside",
                    "style": {"fontSize": 10, "fill": "#94A3B8", "lineWidth": 0},
                },
                "legends": {"visible": False},
                "axes": [
                    {
                        "orient": "left",
                        "domainLine": {"visible": False},
                        "tick": {"visible": False},
                        "label": {"style": {"fontSize": 10}},
                    },
                    {
                        "orient": "bottom",
                        "domainLine": {"visible": False},
                        "tick": {"visible": False},
                        "grid": {
                            "visible": True,
                            "style": {"lineDash": [3, 3], "strokeOpacity": 0.16},
                        },
                        "label": {"style": {"fontSize": 10, "fill": "#94A3B8"}},
                    },
                ],
            },
        }
    ]


def _render_margin_trend_bar_chart(margin: dict[str, Any] | None) -> list[dict[str, Any]]:
    """10-day red/green bar chart for daily margin balance net inflow/outflow (亿元)."""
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
    bar_colors = ["#EF4444", "#10B981"] if values[0]["dir"] == "净流入" else ["#10B981", "#EF4444"]
    return [
        {
            "tag": "chart",
            "aspect_ratio": "16:9",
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
                "bar": {"style": {"cornerRadius": [3, 3, 0, 0]}},
                "label": {"visible": False},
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
                        "label": {"style": {"fontSize": 10, "fill": "#94A3B8"}},
                    },
                    {
                        "orient": "bottom",
                        "domainLine": {"visible": False},
                        "tick": {"visible": False},
                        "label": {
                            "autoRotate": False,
                            "autoHide": True,
                            "style": {"fontSize": 10, "fill": "#94A3B8"},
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
            "aspect_ratio": "4:3",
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
                "label": {"visible": False},
                "axes": [
                    {
                        "orient": "radius",
                        "min": 0,
                        "max": 100,
                        "tick": {"tickStep": 25},
                        "grid": {"smooth": False, "style": {"strokeOpacity": 0.22}},
                        "label": {"visible": True, "style": {"fontSize": 9, "fill": "#64748B"}},
                    },
                    {
                        "orient": "angle",
                        "label": {"style": {"fontSize": 11}},
                        "grid": {"style": {"strokeOpacity": 0.2}},
                    },
                ],
            },
        }
    ]


def _render_watchlist_quick_actions(
    candidates: list[dict[str, Any]] | None,
) -> list[dict[str, Any]]:
    """One-click Feishu callback buttons for instant PIT diagnosis on top watchlist stocks."""
    cands = [c for c in (candidates or []) if c.get("symbol")][:3]
    if not cands:
        return []
    cols = []
    for c in cands:
        sym = str(c["symbol"])
        nm = str(c.get("name") or sym.split(".")[0])[:6]
        cols.append(
            _col(
                [
                    {
                        "tag": "button",
                        "text": {"tag": "plain_text", "content": f"诊股 · {nm}"},
                        "type": "default",
                        "size": "small",
                        "width": "fill",
                        "behaviors": [
                            {
                                "type": "callback",
                                "value": {"rwb_action": "stock", "symbol": sym},
                            }
                        ],
                    }
                ]
            )
        )
    return [_column_set(cols, background_style="default", flex_mode="bisect")]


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
        "title": {"tag": "plain_text", "content": title},
        "subtitle": {"tag": "plain_text", "content": subtitle},
    }
    if tags:
        header["text_tag_list"] = [
            {
                "tag": "text_tag",
                "text": {"tag": "plain_text", "content": label[:18]},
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
    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "table_count": table_count,
        "utf8_bytes": byte_len,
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
                    parts = [str(row.get(c["name"], "--")) for c in cols]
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


def _render_executive_box(
    narrative: dict[str, Any] | None,
    *,
    switch_note: str = "",
    fallback_discipline: str = "",
    live_label: str = "实时脉搏",
    cio_verdict: dict[str, Any] | None = None,
    anomaly_radar: list[str] | None = None,
) -> dict[str, Any]:
    """Top executive signal card: 10-second verdict, CIO synthesis & diff-first anomalies."""
    nar = narrative or {}
    cio = cio_verdict or {}
    tone = str(nar.get("market_tone") or "市场常规轮动")
    live = str(nar.get("live_lead") or "").strip()
    struct = str(nar.get("structure_insight") or "").strip()
    stance = str(nar.get("execution_stance") or fallback_discipline or "").strip()

    lines = [
        f"**核心定性：{tone}**"
        + (f"  <font color='grey'>({switch_note})</font>" if switch_note else "")
    ]
    if live:
        lines.append(f"**{live_label}**：{live}")
    if cio.get("mainline") and cio.get("core_tension") and cio.get("risk_and_action"):
        cio_tag = "AI-CIO" if cio.get("source") == "llm" else "CIO 研判"
        lines.append(f"**{cio_tag} · 主线**：{cio['mainline']}")
        lines.append(f"**核心矛盾**：{cio['core_tension']}")
        lines.append(f"**风控与应对**：{cio['risk_and_action']}")
    else:
        if struct:
            lines.append(f"**盘面结构**：{struct}")
        if stance:
            lines.append(f"**仓位与纪律**：{stance}")

    if anomaly_radar:
        anom_str = "；".join(str(a) for a in anomaly_radar[:3])
        lines.append(f"<font color='orange'>**关键异动**：{anom_str}</font>")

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
    """Bound personal holding + watchlist risk/catalyst scanner."""
    evs = events or []
    if not evs:
        return [
            _md(
                "<font color='grey'>持仓/观察池专属扫雷：</font><font color='green'>● 无近期解禁 / 高质押 / 业绩下修预警</font>"
            )
        ]
    lines = ["**持仓 / 观察池专属事件扫雷**"]
    for e in evs[:5]:
        tag = (
            "<font color='red'>[风险]</font>"
            if e.get("is_risk")
            else "<font color='blue'>[催化]</font>"
        )
        dt = str(e.get("date") or "")[5:]
        lines.append(
            f"{tag} **{e.get('name')}** · {e.get('event_zh')} <font color='grey'>({dt})</font>"
        )
    return [_md("\n".join(lines))]


def _render_soil_kpi_columns(
    ms: dict[str, Any],
    delta: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    delta = delta or {}
    soil = _f(ms.get("trend_score"))
    fan = _f(ms.get("fan_rotation_speed"))
    bub = _f(ms.get("bubble_temp_score"))
    erp = _f(ms.get("erp_spread"))
    soil_lbl, soil_clr = _soil_band(soil)
    fan_lbl, fan_clr = _fan_band(fan)
    bub_lbl, bub_clr = _bubble_band(bub)

    up_ratio = _f(ms.get("breadth_up_ratio"))
    if erp is not None:
        fourth_col = _col(
            [
                _md(
                    f"<font color='grey'>股债 ERP</font>\n"
                    f"**{_fmt_num(erp, 2, '%')}**{_fmt_delta(delta.get('erp_spread'), 2)}\n"
                    f"<font color='{'red' if erp >= 1.5 else 'blue'}'>{'权益偏优' if erp >= 1.5 else '股债中性'}</font>"
                )
            ]
        )
    else:
        up_pct = up_ratio * 100.0 if up_ratio is not None else None
        up_lbl = (
            "多头扩散"
            if (up_pct or 0) >= 60
            else ("偏弱分化" if (up_pct or 100) < 40 else "中性均衡")
        )
        up_clr = "red" if (up_pct or 0) >= 60 else ("green" if (up_pct or 100) < 40 else "blue")
        fourth_col = _col(
            [
                _md(
                    f"<font color='grey'>涨家数占比</font>\n"
                    f"**{_fmt_num(up_pct, 1, '%')}**\n"
                    f"<font color='{up_clr}'>{up_lbl}</font>"
                )
            ]
        )

    kpi_row = _column_set(
        [
            _col(
                [
                    _md(
                        f"<font color='grey'>市场土壤分</font>\n"
                        f"**{_fmt_num(soil, 1)}**{_fmt_delta(delta.get('trend_score'), 1)}\n"
                        f"<font color='{soil_clr}'>{soil_lbl}</font>"
                    )
                ]
            ),
            _col(
                [
                    _md(
                        f"<font color='grey'>轮动速度</font>\n"
                        f"**{_fmt_num(fan, 1)}**{_fmt_delta(delta.get('fan_rotation_speed'), 1)}\n"
                        f"<font color='{fan_clr}'>{fan_lbl}</font>"
                    )
                ]
            ),
            _col(
                [
                    _md(
                        f"<font color='grey'>泡沫温度</font>\n"
                        f"**{_fmt_num(bub, 1)}**{_fmt_delta(delta.get('bubble_temp_score'), 1)}\n"
                        f"<font color='{bub_clr}'>{bub_lbl}</font>"
                    )
                ]
            ),
            fourth_col,
        ],
        background_style="grey",
        flex_mode="bisect",
    )

    ma20 = _f(ms.get("pct_above_ma20"))
    ma60 = _f(ms.get("pct_above_ma60"))
    lu = ms.get("limit_up_count")
    ld = ms.get("limit_down_count")
    sent_zh = SENTIMENT_ZH.get(str(ms.get("sentiment_phase") or "unknown").lower(), "中性")

    breadth_bar = _md(
        f"<font color='grey'>市场广度：</font>涨家数 **{_fmt_num(up_ratio * 100 if up_ratio is not None else None, 1, '%')}**"
        f"  ｜  站上20日线 **{_fmt_num(ma20 * 100 if ma20 is not None else None, 1, '%')}**"
        f"  ｜  站上60日线 **{_fmt_num(ma60 * 100 if ma60 is not None else None, 1, '%')}**"
        f"  ｜  涨停 <font color='red'>**{lu if lu is not None else '--'}**</font> / 跌停 <font color='green'>**{ld if ld is not None else '--'}**</font>"
        f"  ｜  情绪 **{sent_zh}**"
    )
    return [kpi_row, breadth_bar]


def _render_sector_dual_columns(
    top5: list[dict[str, Any]] | None,
    bot5: list[dict[str, Any]] | None,
    *,
    mode: str = "1d",
    etf_top: list[dict[str, Any]] | None = None,
    etf_bot: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Render side-by-side gainers vs losers cards (one industry per line, clean alignment)."""
    top5 = top5 or []
    bot5 = bot5 or []
    if not top5 and not bot5:
        return []

    def _fmt_lines(items: list[dict[str, Any]], header: str) -> str:
        lines = [header]
        for idx, x in enumerate(items[:5], 1):
            if mode == "20d":
                p_main = _fmt_pct_colored(x.get("ret20_pct"), 1)
                sub_v = x.get("ret5_pct")
                sub = f" <font color='grey'>(5日 {sub_v:+.1f}%)</font>" if sub_v is not None else ""
            elif mode == "live":
                p_main = _fmt_pct_colored(x.get("pct_chg"), 1)
                sub = ""
            else:
                p_main = _fmt_pct_colored(x.get("ret1_pct"), 1)
                sub_v = x.get("ret5_pct")
                sub = f" <font color='grey'>(5日 {sub_v:+.1f}%)</font>" if sub_v is not None else ""
            lines.append(f"{idx}. **{x['name']}**  {p_main}{sub}")
        return "\n".join(lines)

    lbl_top = "<font color='red'>**▲ 领涨 Top 5**</font>"
    lbl_bot = "<font color='green'>**▼ 领跌 Bottom 5**</font>"
    els: list[dict[str, Any]] = [
        _column_set(
            [
                _col([_md(_fmt_lines(top5, lbl_top))]),
                _col([_md(_fmt_lines(bot5, lbl_bot))]),
            ],
            background_style="grey",
            flex_mode="bisect",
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
                    _col([_md(f"<font color='red'>**核心 ETF 强势**</font>\n{t_str or '--'}")]),
                    _col([_md(f"<font color='green'>**核心 ETF 走弱**</font>\n{b_str or '--'}")]),
                ],
                background_style="default",
                flex_mode="bisect",
            )
        )
    return els


def _render_hot_themes_table(hot_themes: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Native Card 2.0 table for top limit-up / hot themes (zero text wall)."""
    if not hot_themes:
        return [_md("<font color='grey'>当日暂无显著涨停聚集板块。</font>")]
    rows = []
    for item in hot_themes[:5]:
        leaders = "、".join(item.get("leaders") or []) or "--"
        lu = int(item.get("limit_up") or 0)
        st = int(item.get("strong_cnt") or 0)
        rows.append(
            {
                "theme": f"**{item['theme']}**",
                "heat": f"<font color='red'>**{lu} 涨停**</font> / {st} 强股",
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
                    "width": "auto",
                },
                {
                    "name": "heat",
                    "display_name": "热度结构",
                    "data_type": "lark_md",
                    "horizontal_align": "right",
                    "width": "auto",
                },
                {
                    "name": "leaders",
                    "display_name": "领涨龙头（已排雷/剔ST）",
                    "data_type": "text",
                    "horizontal_align": "left",
                    "width": "auto",
                },
            ],
            rows=rows,
            page_size=5,
        )
    ]


def _render_style_rotation_block(
    styles: list[dict[str, Any]] | None,
    ms: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """3-column local daily real-time style seesaw (Growth/Value, Large/Small, Dividend/Micro)."""
    ms = ms or {}
    gvv = _f(ms.get("growth_vs_value_20d"))
    lvs = _f(ms.get("large_vs_small_20d"))
    dvm = _f(ms.get("dividend_vs_micro_20d"))
    els: list[dict[str, Any]] = []

    cols: list[dict[str, Any]] = []
    if gvv is not None:
        g_win = "成长占优" if gvv >= 0 else "价值红利占优"
        cols.append(
            _col(
                [
                    _md(
                        f"<font color='grey'>20日 成长 vs 价值</font>\n"
                        f"**{g_win}**\n{_fmt_pct_colored(gvv, 1)}"
                    )
                ]
            )
        )
    if lvs is not None:
        l_win = "大盘蓝筹占优" if lvs >= 0 else "中小盘占优"
        cols.append(
            _col(
                [
                    _md(
                        f"<font color='grey'>20日 大盘 vs 小盘</font>\n"
                        f"**{l_win}**\n{_fmt_pct_colored(lvs, 1)}"
                    )
                ]
            )
        )
    if dvm is not None:
        d_win = "红利防御占优" if dvm >= 0 else "微盘弹力占优"
        cols.append(
            _col(
                [
                    _md(
                        f"<font color='grey'>20日 红利 vs 微盘</font>\n"
                        f"**{d_win}**\n{_fmt_pct_colored(dvm, 1)}"
                    )
                ]
            )
        )
    if cols:
        els.append(_column_set(cols, background_style="grey", flex_mode="bisect"))

    # Show commercial style factors only when fresh (<= 5 calendar days behind as_of_date)
    if styles:
        st_dt = str(styles[0].get("trade_date") or "")
        as_of = str(ms.get("as_of_date") or "")
        is_fresh = True
        if len(st_dt) >= 10 and len(as_of) >= 10:
            try:
                from datetime import date as _d

                is_fresh = (_d.fromisoformat(as_of[:10]) - _d.fromisoformat(st_dt[:10])).days <= 5
            except ValueError:
                is_fresh = True
        if is_fresh:
            lines = [f"<font color='grey'>高胜率风格因子 Top 5（截至 {st_dt}）：</font>"]
            for idx, s in enumerate(styles[:5], 1):
                lines.append(
                    f"{idx}. **{s['style_name']}**  ·  {_style_rating(s.get('composite_score'))}"
                    f"  ·  {_crowd_badge(s.get('crowding_score'))}"
                    f"  <font color='grey'>(综合分 {_fmt_num(s.get('composite_score'), 1)})</font>"
                )
            els.append(_md("\n".join(lines)))
    return els


def _render_capital_flow_blocks(
    capital_flow: dict[str, Any] | None,
    *,
    include_lhb_table: bool = True,
) -> list[dict[str, Any]]:
    """Top dual KPI card (Margin + LHB summary) + native LHB table with human units (亿元)."""
    cf = capital_flow or {}
    margin = cf.get("margin") or {}
    lhb = cf.get("lhb") or {}

    if margin.get("available"):
        m_dt = str(margin.get("as_of_date") or "--")[5:]
        m_bal = _fmt_yi_smart(margin.get("balance_bn"))
        m_chg = _fmt_yi_smart(margin.get("change_bn"), signed=True)
        m_clr = "red" if (_f(margin.get("change_bn")) or 0) >= 0 else "green"
        left_md = (
            f"<font color='grey'>沪深两融余额（{m_dt}）</font>\n"
            f"**{m_bal}**  <font color='{m_clr}'>{m_chg}</font>"
        )
    else:
        left_md = "<font color='grey'>沪深两融余额</font>\n<font color='grey'>暂无最新记录</font>"

    if lhb.get("available"):
        l_dt = str(lhb.get("as_of_date") or "--")[5:]
        l_cnt = int(lhb.get("row_count") or 0)
        l_net = _fmt_wan_smart(lhb.get("net_buy_total_mn"), signed=True)
        l_clr = "red" if (_f(lhb.get("net_buy_total_mn")) or 0) >= 0 else "green"
        right_md = (
            f"<font color='grey'>全量龙虎榜（{l_dt} · {l_cnt} 席）</font>\n"
            f"净买合计 <font color='{l_clr}'>**{l_net}**</font>"
        )
    else:
        right_md = "<font color='grey'>全量龙虎榜</font>\n<font color='grey'>当日尚未公布</font>"

    els: list[dict[str, Any]] = [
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
                    "name": f"**{x['name']}**",
                    "net": f"<font color='red'>**{_fmt_wan_smart(x.get('net_buy_mn'), signed=True)}**</font>",
                    "chg": _fmt_pct_colored(x.get("pct_chg"), 1),
                    "tag": str(x.get("tag") or "资金上榜"),
                }
            )
        els.append(
            _table(
                columns=[
                    {
                        "name": "name",
                        "display_name": "龙虎榜净买前五",
                        "data_type": "lark_md",
                        "horizontal_align": "left",
                        "width": "auto",
                    },
                    {
                        "name": "net",
                        "display_name": "净买额",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "auto",
                    },
                    {
                        "name": "chg",
                        "display_name": "当日涨跌",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "auto",
                    },
                    {
                        "name": "tag",
                        "display_name": "资金/上榜亮点",
                        "data_type": "text",
                        "horizontal_align": "left",
                        "width": "auto",
                    },
                ],
                rows=rows,
                page_size=5,
            )
        )
        top_sells = lhb.get("top_net_sell") or []
        if top_sells:
            s_txt = "  ·  ".join(
                f"{x['name']} <font color='green'>{_fmt_wan_smart(x.get('net_buy_mn'), signed=True)}</font>"
                for x in top_sells[:3]
            )
            els.append(_md(f"<font color='grey'>净卖前三参考：</font>{s_txt}"))

    etf_flow = cf.get("etf_flow") or {}
    if etf_flow.get("available"):
        in_txt = "、".join(
            f"{x['name']}({x['vol_ratio']:.1f}x/{x['amount_yi']:.0f}亿)"
            for x in (etf_flow.get("top_inflow") or [])[:3]
        )
        out_txt = "、".join(
            f"{x['name']}({x['vol_ratio']:.1f}x/{x['amount_yi']:.0f}亿)"
            for x in (etf_flow.get("top_outflow") or [])[:2]
        )
        els.append(
            _md(
                f"<font color='grey'>核心 ETF 资金放量：</font>"
                f"<font color='red'>流入</font> {in_txt or '--'}  ｜  "
                f"<font color='green'>流出</font> {out_txt or '--'}"
            )
        )
    return els


def _render_dual_profile_cards(dual: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Side-by-side Aggressive vs Balanced allocation cards (no backticks)."""
    dual = dual or {}
    agg = dual.get("aggressive") or {}
    bal = dual.get("balanced") or {}
    if not agg and not bal:
        return []

    def _fmt_card(p: dict[str, Any], title: str) -> str:
        return (
            f"**{title}**\n"
            f"股票 **{_fmt_num(p.get('equity_pct'), 1, '%')}**  ·  国债 {_fmt_num(p.get('bond_pct'), 1, '%')}\n"
            f"黄金 {_fmt_num(p.get('gold_pct'), 1, '%')}  ·  现金 {_fmt_num(p.get('cash_pct'), 1, '%')}"
        )

    return [
        _column_set(
            [
                _col(
                    [
                        _md(
                            _fmt_card(
                                agg, f"进攻主档 ({_fmt_num(agg.get('risk_multiplier'), 1, 'x')})"
                            )
                        )
                    ]
                ),
                _col(
                    [
                        _md(
                            _fmt_card(
                                bal, f"稳健均衡 ({_fmt_num(bal.get('risk_multiplier'), 1, 'x')})"
                            )
                        )
                    ]
                ),
            ],
            background_style="grey",
            flex_mode="bisect",
        )
    ]


def _render_candidates_table(candidates: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    """Native Card 2.0 table for veto-filtered Top-5 strategy watchlist candidates."""
    if not candidates:
        return [_md("<font color='grey'>当前防御状态或无满足流动性/排雷条件的观察候选。</font>")]
    rows = []
    for c in candidates[:5]:
        sym_short = str(c.get("symbol") or "--").split(".")[0]
        tag = str(c.get("strategy_tag") or "策略精选")
        rows.append(
            {
                "stock": f"**{c.get('name', sym_short)}** <font color='grey'>{sym_short}</font>\n<font color='blue'>{tag}</font>",
                "perf": f"**{_fmt_num(c.get('close'), 2)}**\n{_fmt_pct_colored(c.get('ret20_pct'), 1)}",
                "meta": f"{c.get('highlight') or '--'}\n<font color='grey'>参考止损 {_fmt_num(c.get('ref_stop_loss'), 2)}</font>",
            }
        )
    return [
        _table(
            columns=[
                {
                    "name": "stock",
                    "display_name": "标的与所属策略",
                    "data_type": "lark_md",
                    "horizontal_align": "left",
                    "width": "auto",
                },
                {
                    "name": "perf",
                    "display_name": "现价 / 20日",
                    "data_type": "lark_md",
                    "horizontal_align": "right",
                    "width": "auto",
                },
                {
                    "name": "meta",
                    "display_name": "量化特征与止损参考",
                    "data_type": "lark_md",
                    "horizontal_align": "left",
                    "width": "auto",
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
        return f"• <font color='grey'>{txt[:5]}</font>  {txt[5:].strip()}"
    return f"• {txt}"


def _render_calendar_columns(cal: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Side-by-side recurring themes/summits vs noise-filtered macro/IPO calendar cards."""
    cal = cal or {}
    themes = cal.get("themes") or []
    macro = cal.get("macro") or []
    corp = cal.get("corporate") or []
    if not themes and not macro and not corp:
        return [_md("<font color='grey'>未来 7 日暂无高重要度公开日历事件。</font>")]

    left_lines = ["<font color='blue'>**定期热点 / 产业峰会**</font>"]
    if themes:
        for t in themes[:5]:
            left_lines.append(_format_calendar_line(t))
    else:
        left_lines.append("<font color='grey'>暂无重点产业峰会</font>")

    right_lines = ["<font color='orange'>**重磅宏观 & 新股排期**</font>"]
    for m in macro[:4]:
        right_lines.append(_format_calendar_line(m))
    for c in corp[:2]:
        right_lines.append(_format_calendar_line(c))
    if not macro and not corp:
        right_lines.append("<font color='grey'>暂无重点宏观/新股排期</font>")

    return [
        _column_set(
            [_col([_md("\n".join(left_lines))]), _col([_md("\n".join(right_lines))])],
            background_style="grey",
            flex_mode="bisect",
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
    import re as _re

    def _repl_list(m: _re.Match[str]) -> str:
        items = _re.findall(r"'([^']+)'|\"([^\"]+)\"", m.group(0))
        labels: list[str] = []
        for a, b in items:
            zh = regime_zh(a or b)
            if zh not in labels:
                labels.append(zh)
        return f"「{' / '.join(labels)}」" if labels else m.group(0)

    txt = _re.sub(r"\[[^\]]+\]", _repl_list, txt)
    for code, (zh, _, _) in sorted(REGIME_META.items(), key=lambda kv: -len(kv[0])):
        txt = _re.sub(rf"\b{_re.escape(code)}\b", f"「{zh}」", txt)
    txt = txt.replace("当前土壤 「", "当前「").replace("不满足顺风环境 ", "需切换至")
    if "需切换至" in txt and "复出" not in txt:
        txt += "时自动复出"
    return txt


def _render_portfolio_section(
    portfolio: dict[str, Any] | None,
) -> tuple[bool, list[dict[str, Any]]]:
    if not portfolio:
        return False, [
            _md(
                "**个人持仓与排雷**：暂无持仓登记（飞书发送 /rwb buy 代码 价格 --stop 止损价 即可录入）"
            )
        ]
    positions = portfolio.get("positions") or []
    veto_total = int(portfolio.get("veto_total_count") or 0)
    veto_hits = [p for p in positions if p.get("is_vetoed")]
    stop_hits = [p for p in positions if p.get("stop_breached")]
    has_critical = bool(veto_hits or stop_hits)
    summary = portfolio.get("summary") or {}

    meta_parts = [f"在持 {len(positions)} 只", f"全市场排雷 {veto_total} 股"]
    if summary.get("avg_pnl_pct") is not None:
        meta_parts.append(f"均浮盈 {_fmt_num(summary.get('avg_pnl_pct'), 1, '%', signed=True)}")
    if summary.get("avg_excess_hs300_pct") is not None:
        meta_parts.append(
            f"超额沪深300 {_fmt_num(summary.get('avg_excess_hs300_pct'), 1, '%', signed=True)}"
        )
    if summary.get("target_equity_pct") is not None:
        meta_parts.append(f"模型权益目标 {_fmt_num(summary.get('target_equity_pct'), 0, '%')}")
    if veto_hits:
        meta_parts.append(f"<font color='red'>持仓踩雷 {len(veto_hits)} 只</font>")
    else:
        meta_parts.append("持仓 0 踩雷")

    header = f"**个人持仓与归因对账**  <font color='grey'>{' · '.join(meta_parts)}</font>"
    if not positions:
        return False, [_md(f"{header}\n<font color='grey'>当前无活跃持仓记录。</font>")]

    lines = [header]
    if summary.get("concentration_warning"):
        lines.append(
            f"<font color='orange'>**[提醒] 行业集中度偏高**：{summary.get('top_sector')} 占比达 {summary.get('top_sector_pct', 0):.0f}%，注意分散风险</font>"
        )
    for p in positions[:6]:
        sym_short = str(p.get("symbol") or "--").split(".")[0]
        name = p.get("name") or sym_short
        px = _fmt_num(p.get("latest_close"), 2)
        chg = _fmt_pct_colored(p.get("pct_chg"), 2)
        stop_px = _fmt_num(p.get("stop_loss_price"), 2)
        cushion = _f(p.get("stop_cushion_pct"))
        pnl_part = (
            f"  ｜  浮盈 {_fmt_pct_colored(p.get('pnl_pct'), 1)}"
            if p.get("pnl_pct") is not None
            else ""
        )
        if p.get("is_vetoed"):
            badge = "<font color='red'>**[告警] 命中排雷一票否决**</font>"
        elif p.get("stop_breached"):
            badge = f"<font color='red'>**[告警] 跌破止损 ({_fmt_num(cushion, 1, '%', signed=True)})**</font>"
        elif p.get("stop_near"):
            badge = f"<font color='orange'>**[提醒] 逼近止损 ({_fmt_num(cushion, 1, '%', signed=True)})**</font>"
        else:
            badge = (
                f"<font color='green'>安全垫 {_fmt_num(cushion, 1, '%', signed=True)}</font>"
                if cushion is not None
                else "<font color='grey'>未设止损</font>"
            )
        lines.append(
            f"• **{name}** <font color='grey'>{sym_short}</font>  现价 **{px}** ({chg}){pnl_part}  ｜  止损 {stop_px}  ｜  {badge}"
        )
    return has_critical, [
        _column_set([_col([_md("\n".join(lines))])], background_style="grey", flex_mode="none")
    ]


# ---------------------------------------------------------------------------
# 1. Weekly Allocation & Dynamic Framework Card (Sunday 19:30)
# ---------------------------------------------------------------------------


def build_weekly_allocation_card(
    brief: dict[str, Any],
    *,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build executive Feishu Card 2.0 for weekly asset allocation & framework switching."""
    as_of = str(brief.get("as_of_date") or "--")
    ms = brief.get("market_state") or {}
    delta = brief.get("market_delta_wow") or {}
    freshness = brief.get("data_freshness") or {}
    is_stale = bool(freshness.get("is_stale"))
    regime = str(ms.get("regime") or "range_chop")
    reg_zh = regime_zh(regime)
    prev_reg = str(delta.get("prev_regime") or "")
    switched = bool(prev_reg and prev_reg != regime)
    switch_note = (
        f"本周由{regime_zh(prev_reg)}切至{reg_zh}"
        if switched
        else f"延续{reg_zh}第 {delta.get('regime_streak_days', '--')} 交易日"
    )

    portfolio = brief.get("portfolio_check") or {}
    has_critical, portfolio_els = _render_portfolio_section(portfolio)

    elements: list[dict[str, Any]] = []
    if is_stale:
        elements.append(
            _md(
                f"<font color='orange'>**[提醒] 数据时效**：{freshness.get('warning_text') or f'行情停留在 {as_of}'}</font>"
            )
        )

    # Top Executive Signal Box + 4-column Soil Thermometer + Sentiment Cycle + 20D Soil VChart
    elements.append(
        _render_executive_box(
            brief.get("narrative"),
            switch_note=switch_note,
            fallback_discipline=str(brief.get("action_discipline") or ""),
            cio_verdict=brief.get("cio_verdict"),
            anomaly_radar=brief.get("anomaly_radar"),
        )
    )
    elements.extend(_render_soil_kpi_columns(ms, delta))
    elements.extend(_render_sentiment_cycle_strip(brief.get("sentiment_cycle")))
    elements.extend(_render_soil_trend_chart(brief.get("soil_trend_20d")))

    # Section 1: Dual-profile Asset Allocation Table (Table 1/5) + Allocation Donut VChart
    elements.append(_hr())
    elements.append(
        _section_title("一、下周大类资产配置（穿透大类敞口）", "进攻主档 vs 稳健均衡档")
    )
    dual = brief.get("dual_profiles") or {}
    agg = dual.get("aggressive") or {}
    bal = dual.get("balanced") or {}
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
                    "width": "auto",
                },
                {
                    "name": "agg",
                    "display_name": f"进攻主档 ({_fmt_num(agg.get('risk_multiplier'), 1, 'x')})",
                    "data_type": "lark_md",
                    "horizontal_align": "right",
                    "width": "auto",
                },
                {
                    "name": "bal",
                    "display_name": f"稳健均衡 ({_fmt_num(bal.get('risk_multiplier'), 1, 'x')})",
                    "data_type": "lark_md",
                    "horizontal_align": "right",
                    "width": "auto",
                },
            ],
            rows=alloc_rows,
            page_size=5,
        )
    )
    elements.extend(_render_allocation_donut_chart(dual))

    # Section 2: Active Evergreen Frameworks Matrix with OOS Quant Metrics (Table 2/5)
    elements.append(_hr())
    active_matrix = brief.get("active_frameworks_matrix") or []
    elements.append(
        _section_title(
            f"二、激活常胜框架矩阵（策略风险预算 · 运行 {len(active_matrix)} 套）",
            "含样本外 OOS 年化 / 夏普 / 回撤",
        )
    )
    fw_rows: list[dict[str, Any]] = []
    kill_lines: list[str] = []
    for item in active_matrix:
        light = DECAY_LIGHT_BADGE.get(
            str(item.get("decay_status") or "GREEN_HEALTHY"),
            "<font color='green'>● 健康</font>",
        )
        raw_nm = str(item.get("short_name") or item.get("name") or "--")
        compact_nm = (
            raw_nm.replace(" + 5:1 盈亏比", "")
            .replace("股债金动态", "")
            .replace(" + ", "")
            .strip()[:11]
        )
        oos_txt = (
            f"**{_fmt_num(item.get('oos_cagr_pct'), 1, '%', signed=True)}**\n"
            f"<font color='grey'>SR {_fmt_num(item.get('oos_sharpe'), 2)} · DD {_fmt_num(item.get('oos_max_dd_pct'), 0, '%')}</font>"
        )
        fw_rows.append(
            {
                "name": f"**{compact_nm}**\n{light}",
                "weights": f"**{_fmt_num(item.get('agg_weight_pct'), 1, '%')}**\n<font color='grey'>均衡 {_fmt_num(item.get('bal_weight_pct'), 1, '%')}</font>",
                "oos": oos_txt,
            }
        )
        ks = str(item.get("kill_switch_rule") or "").strip()
        if ks:
            kill_lines.append(f"• **{compact_nm}**：{ks}")

    agg_buf = float(agg.get("cash_and_shield_weight") or 0.0) * 100.0
    bal_buf = float(bal.get("cash_and_shield_weight") or 0.0) * 100.0
    fw_rows.append(
        {
            "name": "**未分配防御缓冲**\n<font color='grey'>合计 = 100%</font>",
            "weights": f"**{agg_buf:.1f}%**\n<font color='grey'>均衡 {bal_buf:.1f}%</font>",
            "oos": "<font color='grey'>无回撤垫</font>",
        }
    )
    elements.append(
        _table(
            columns=[
                {
                    "name": "name",
                    "display_name": "策略与状态",
                    "data_type": "lark_md",
                    "horizontal_align": "left",
                    "width": "auto",
                },
                {
                    "name": "weights",
                    "display_name": "进攻 / 均衡",
                    "data_type": "lark_md",
                    "horizontal_align": "right",
                    "width": "auto",
                },
                {
                    "name": "oos",
                    "display_name": "OOS 年化 / 绩效",
                    "data_type": "lark_md",
                    "horizontal_align": "right",
                    "width": "auto",
                },
            ],
            rows=fw_rows,
            page_size=8,
            row_height="middle",
        )
    )

    # Section 3: Sector Rotation (Dual Cards) + Hot Themes (Table 3/5) + Style Rotation
    elements.append(_hr())
    elements.append(_section_title("三、行业轮动（20日 / 本周5日）、热点与风格"))
    elements.extend(
        _render_sector_dual_columns(brief.get("sw1_top5"), brief.get("sw1_bottom5"), mode="20d")
    )
    elements.extend(_render_hot_themes_table(brief.get("hot_themes")))
    elements.extend(_render_style_rotation_block(brief.get("style_rotation_top5"), ms))

    # Section 4: Margin & Full LHB Capital Flow (Table 4/5)
    elements.append(_hr())
    elements.append(_section_title("四、两融与全量龙虎榜资金风向"))
    elements.extend(_render_capital_flow_blocks(brief.get("capital_flow"), include_lhb_table=True))

    # Section 5: Next Week Recurring Themes & Macro Calendar
    up_cal = brief.get("upcoming_calendar") or {}
    if any(up_cal.get(k) for k in ("themes", "macro", "corporate")):
        elements.append(_hr())
        elements.append(_section_title("五、下周定期热点与重磅财经日历", "未来 7 日前瞻"))
        elements.extend(_render_calendar_columns(up_cal))

    # Section 6: Top-5 Strategy Watchlist (Table 5/5) + One-Click Diagnose Buttons
    elements.append(_hr())
    elements.append(_section_title("六、下周激活策略精选观察池", "7维共振 + 盈亏比 · 均过排雷门"))
    elements.extend(_render_candidates_table(brief.get("strategy_candidates")))
    elements.extend(_render_watchlist_quick_actions(brief.get("strategy_candidates")))

    # Section 7: Unified Decay Summary (3-Column KPI Strip) + Collapsible Quant Details
    elements.append(_hr())
    dec_sum = brief.get("decay_summary") or {}
    dormant_groups = brief.get("dormant_breakdown") or {}
    env_sleep = dormant_groups.get("env_dormant") or []
    red_suspend = dormant_groups.get("decay_suspended") or []
    total_fw = int(
        dec_sum.get("frameworks_total") or (len(active_matrix) + len(env_sleep) + len(red_suspend))
    )
    verified = bool((brief.get("decay_meta_consistency") or {}).get("verified"))
    elements.append(
        _section_title(
            f"七、策略库健康与休眠汇总（共 {total_fw} 套）",
            f"闭环校验：{'PASS · 0矛盾' if verified else 'FAIL'}",
        )
    )
    act_green = sum(
        1 for x in active_matrix if str(x.get("decay_status") or "GREEN_HEALTHY") == "GREEN_HEALTHY"
    )
    act_yellow = len(active_matrix) - act_green
    act_sub = f"<font color='green'>● 健康 {act_green}</font>" + (
        f"  <font color='orange'>● 降权 {act_yellow}</font>" if act_yellow else ""
    )
    elements.append(
        _column_set(
            [
                _col(
                    [
                        _md(
                            f"<font color='grey'>激活运行</font>\n**{len(active_matrix)} 套**\n{act_sub}"
                        )
                    ]
                ),
                _col(
                    [
                        _md(
                            f"<font color='grey'>环境暂休</font>\n"
                            f"**{len(env_sleep)} 套**\n"
                            f"<font color='green'>● 策略健康 · 待顺风</font>"
                        )
                    ]
                ),
                _col(
                    [
                        _md(
                            f"<font color='grey'>衰减熔断</font>\n"
                            f"**{len(red_suspend)} 套**\n"
                            f"<font color='red'>● 强制归零</font>"
                        )
                    ]
                ),
            ],
            background_style="grey",
            flex_mode="bisect",
        )
    )

    panel_a_els: list[dict[str, Any]] = []
    if env_sleep:
        env_lines = [
            "**A. 环境暂休**  <font color='grey'>策略本身健康，市场切至顺风档自动复出</font>"
        ]
        for item in env_sleep:
            nm = str(item.get("short_name") or item.get("name") or "--")
            reason_zh = _humanize_sleep_reason(str(item.get("sleep_reason") or ""))
            env_lines.append(
                f"<font color='green'>●</font> **{nm}**\n"
                f"　<font color='grey'>OOS 年化 {_fmt_num(item.get('oos_cagr_pct'), 1, '%', signed=True)} · "
                f"夏普 {_fmt_num(item.get('oos_sharpe'), 2)} · 回撤 {_fmt_num(item.get('oos_max_dd_pct'), 1, '%')}</font>\n"
                f"　<font color='grey'>暂休原因：{reason_zh}</font>"
            )
        panel_a_els.append(_md("\n".join(env_lines)))
    if red_suspend:
        if panel_a_els:
            panel_a_els.append(_hr())
        red_lines = [
            "**B. 样本外衰减熔断**  <font color='grey'>权益夏普 < 0.05 或回撤 > 35% 强制归零</font>",
        ]
        for item in red_suspend:
            nm = str(item.get("short_name") or item.get("name") or "--")
            red_lines.append(
                f"<font color='red'>●</font> **{nm}**\n"
                f"　<font color='grey'>OOS 年化 {_fmt_num(item.get('oos_cagr_pct'), 1, '%', signed=True)} · "
                f"夏普 {_fmt_num(item.get('oos_sharpe'), 2)} · 回撤 {_fmt_num(item.get('oos_max_dd_pct'), 1, '%')}</font>"
            )
        panel_a_els.append(_md("\n".join(red_lines)))
    if kill_lines:
        if panel_a_els:
            panel_a_els.append(_hr())
        panel_a_els.append(_md("**C. 激活策略风控底线（Kill-Switch）**\n" + "\n".join(kill_lines)))
    if panel_a_els:
        elements.append(
            _collapsible(
                f"展开查看：休眠与熔断策略完整 OOS 明细（{len(env_sleep) + len(red_suspend)} 套）与风控底线",
                panel_a_els,
                expanded=False,
            )
        )

    panel_b_els = list(portfolio_els)
    panel_b_els.extend(_render_personal_risk_events(brief.get("personal_risk_events")))
    panel_b_els.append(_hr())
    panel_b_els.append(
        _md(
            f"**形态概率卡健康（{dec_sum.get('patterns_total', 0)} 张）**："
            f"<font color='green'>●</font> 健康 {dec_sum.get('patterns_green', 0)}  ｜  "
            f"<font color='orange'>●</font> 降权 {dec_sum.get('patterns_yellow', 0)}  ｜  "
            f"<font color='red'>●</font> 熔断 {dec_sum.get('patterns_red', 0)}"
        )
    )
    wiki_audit = brief.get("wiki_audit") or {}
    if wiki_audit:
        panel_b_els.append(
            _md(
                f"**研究湖与 Wiki 巡检**：SQLite {wiki_audit.get('sqlite_quick_check', '--')}  ｜  "
                f"节点 {wiki_audit.get('nodes_count', '--')} / 边 {wiki_audit.get('edges_count', '--')}"
            )
        )
    if brief.get("written_file"):
        panel_b_els.append(_md(f"<font color='grey'>Markdown 留档：{brief['written_file']}</font>"))
    elements.append(
        _collapsible(
            "展开查看：个人持仓复检、形态卡衰减与系统巡检",
            panel_b_els,
            expanded=has_critical,
        )
    )

    footer_note = f"数据截至 {as_of}  ｜  RWB PIT 量化研究湖  ｜  仅作投研决策参考"
    elements.extend(_footer_actions(cockpit_url, footer_note, refresh_tier="weekly"))

    tags = [("周报", "blue"), (reg_zh, regime_tag_color(regime))]
    if is_stale:
        tags.append(("数据滞后", "orange"))
    if has_critical:
        tags.append(("持仓预警", "red"))

    return _card_shell(
        title=f"RWB 周度配置 · 截至 {as_of[5:] if len(as_of) >= 10 else as_of}",
        subtitle=f"进攻权益 {_fmt_num(agg.get('equity_pct'), 1, '%')} / 均衡权益 {_fmt_num(bal.get('equity_pct'), 1, '%')} · 激活 {len(active_matrix)} 套常胜框架",
        template=regime_template(regime, stale=is_stale, has_critical=has_critical),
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
    """Build executive Feishu Card 2.0 for daily post-close review."""
    as_of = str(brief.get("as_of_date") or "--")
    ms = brief.get("market_state") or {}
    delta = brief.get("market_delta_dod") or {}
    freshness = brief.get("data_freshness") or {}
    is_stale = bool(freshness.get("is_stale"))
    regime = str(ms.get("regime") or "range_chop")
    reg_zh = regime_zh(regime)
    prev_reg = str(delta.get("prev_regime") or "")
    switch_note = (
        f"今日由{regime_zh(prev_reg)}新切"
        if prev_reg and prev_reg != regime
        else f"连续第 {delta.get('regime_streak_days', '--')} 交易日"
    )

    portfolio = brief.get("portfolio_check") or {}
    has_critical, portfolio_els = _render_portfolio_section(portfolio)

    elements: list[dict[str, Any]] = []
    if is_stale:
        elements.append(
            _md(
                f"<font color='orange'>**[提醒] 数据时效**：{freshness.get('warning_text') or f'行情停留在 {as_of}'}</font>"
            )
        )

    # Top Executive Verdict + 4-column Soil Thermometer + Short-Term Sentiment Cycle + 20D VChart
    elements.append(
        _render_executive_box(
            brief.get("narrative"),
            switch_note=switch_note,
            fallback_discipline=str(brief.get("risk_discipline") or ""),
            cio_verdict=brief.get("cio_verdict"),
            anomaly_radar=brief.get("anomaly_radar"),
        )
    )
    elements.extend(_render_soil_kpi_columns(ms, delta))
    elements.extend(_render_sentiment_cycle_strip(brief.get("sentiment_cycle")))
    elements.extend(_render_soil_trend_chart(brief.get("soil_trend_20d")))

    # Section 1: Cross-Asset Closing Table (Table 1/4, native indices only, single page)
    elements.append(_hr())
    elements.append(_section_title("一、跨资产收盘总览", f"基准收盘：{as_of}"))
    cross = brief.get("cross_asset_perf") or []
    if cross:
        rows = []
        for x in cross[:15]:
            is_y = bool(x.get("is_yield"))
            rows.append(
                {
                    "name": str(x.get("name") or x.get("symbol")),
                    "close": _fmt_num(x.get("close"), 2, "%" if is_y else ""),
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
                        "display_name": "指数 / 基准",
                        "data_type": "text",
                        "horizontal_align": "left",
                        "width": "auto",
                    },
                    {
                        "name": "close",
                        "display_name": "收盘",
                        "data_type": "text",
                        "horizontal_align": "right",
                        "width": "auto",
                    },
                    {
                        "name": "d1",
                        "display_name": "今日",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "auto",
                    },
                    {
                        "name": "d5",
                        "display_name": "近5日",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "auto",
                    },
                ],
                rows=rows,
                page_size=15,
            )
        )

    # Section 2: Sector Rotation & Core ETFs (Side-by-Side Cards)
    elements.append(_hr())
    elements.append(_section_title("二、申万行业轮动与核心 ETF", "今日涨跌 · 括号为近5日累计"))
    elements.extend(
        _render_sector_dual_columns(
            brief.get("sw1_top5_1d"),
            brief.get("sw1_bottom5_1d"),
            mode="1d",
            etf_top=brief.get("etf_top3_1d"),
            etf_bot=brief.get("etf_bottom3_1d"),
        )
    )
    elements.extend(
        _render_sector_diverging_bar_chart(brief.get("sw1_top5_1d"), brief.get("sw1_bottom5_1d"))
    )

    # Section 3: Hot Limit-Up Themes Table (Table 2/4)
    elements.append(_hr())
    elements.append(_section_title("三、今日涨停热点主线", "已自动过滤 ST 与排雷股"))
    elements.extend(_render_hot_themes_table(brief.get("hot_themes")))

    # Section 4: Real-Time 3-Way Style Seesaw
    elements.append(_hr())
    elements.append(
        _section_title("四、风格轮动剪刀差", "20日实时 · 成长/价值 · 大盘/小盘 · 红利/微盘")
    )
    elements.extend(_render_style_rotation_block(brief.get("style_rotation_top5"), ms))

    # Section 5: Margin & Full LHB Capital Flow (Table 3/4)
    elements.append(_hr())
    elements.append(_section_title("五、资金与筹码情绪", "两融余额 + 全量龙虎榜"))
    elements.extend(_render_capital_flow_blocks(brief.get("capital_flow"), include_lhb_table=True))

    # Section 6: Dual Profile Quick Cards + Top-5 Strategy Watchlist (Table 4/4) + Quick Buttons
    elements.append(_hr())
    elements.append(
        _section_title("六、双档配置与明日策略观察池", "7维共振 + 盈亏比 · 仅作研究观察")
    )
    elements.extend(_render_dual_profile_cards(brief.get("dual_profiles")))
    elements.extend(_render_candidates_table(brief.get("strategy_candidates")))
    elements.extend(_render_watchlist_quick_actions(brief.get("strategy_candidates")))

    # Section 7: Personal Portfolio Reconciliation & Bound Risk Scanner
    elements.append(_hr())
    elements.extend(portfolio_els)
    elements.extend(_render_personal_risk_events(brief.get("personal_risk_events")))

    # Collapsible Sync & Archive Details
    detail_els: list[dict[str, Any]] = []
    sync_summary = brief.get("sync_summary") or {}
    if sync_summary:
        detail_els.append(
            _md(
                f"盘后同步：A股/宽基 {sync_summary.get('market_sync_status', '--')}  ｜  "
                f"债金 {sync_summary.get('bond_sync_status', '--')}  ｜  "
                f"L1 队列 {sync_summary.get('l1_scheduled', 0)} / L2 队列 {sync_summary.get('l2_scheduled', 0)}"
            )
        )
    if brief.get("written_file"):
        detail_els.append(_md(f"<font color='grey'>Markdown 归档：{brief['written_file']}</font>"))
    if detail_els:
        elements.append(
            _collapsible("展开查看：盘后数据同步与归档路径", detail_els, expanded=False)
        )

    footer_note = f"盘后收盘截至 {as_of}  ｜  RWB PIT 量化研究湖"
    elements.extend(_footer_actions(cockpit_url, footer_note, refresh_tier="post_close"))

    tags = [("盘后", "blue"), (reg_zh, regime_tag_color(regime))]
    if is_stale:
        tags.append(("数据滞后", "orange"))
    if has_critical:
        tags.append(("持仓告警", "red"))

    return _card_shell(
        title=f"RWB 盘后复盘 · {as_of[5:] if len(as_of) >= 10 else as_of}",
        subtitle=f"{(brief.get('narrative') or {}).get('market_tone') or reg_zh}",
        template=regime_template(regime, stale=is_stale, has_critical=has_critical),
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
    """Build executive Feishu Card 2.0 for pre-market overnight briefing."""
    trade_date = str(brief.get("trade_date") or "--")
    ms = brief.get("market_state") or {}
    regime = str(ms.get("regime") or "range_chop")
    reg_zh = regime_zh(regime)

    portfolio = brief.get("portfolio_check") or {}
    has_critical, portfolio_els = _render_portfolio_section(portfolio)

    elements: list[dict[str, Any]] = []

    # Top Executive Summary + Soil Baseline + Sentiment Cycle
    elements.append(
        _render_executive_box(
            brief.get("narrative"),
            switch_note=f"承接 {ms.get('as_of_date', '--')} 土壤底色",
            fallback_discipline=str(brief.get("opening_discipline") or ""),
            live_label="隔夜外盘定调",
            cio_verdict=brief.get("cio_verdict"),
            anomaly_radar=brief.get("anomaly_radar"),
        )
    )
    elements.extend(_render_soil_kpi_columns(ms))
    elements.extend(_render_sentiment_cycle_strip(brief.get("sentiment_cycle")))

    # Section 1: Overnight Global Markets (Table 1/4, clean 3-column, no date column)
    elements.append(_hr())
    overnight = brief.get("overnight_markets") or []
    norm_dates = [
        str(x.get("as_of") or "").replace("/", "-")[:10] for x in overnight if x.get("as_of")
    ]
    base_dt = max(norm_dates) if norm_dates else str(ms.get("as_of_date") or "--")
    elements.append(_section_title("一、隔夜外盘与跨资产定价", f"基准收盘：{base_dt}"))
    if overnight:
        rows = []
        for x in overnight[:12]:
            d_str = str(x.get("as_of") or "").replace("/", "-")[:10]
            nm = str(x.get("name") or x.get("symbol"))
            if d_str and base_dt and d_str != base_dt:
                nm = f"{nm} ({d_str[5:]})"
            is_y = bool(x.get("is_yield"))
            is_fx = bool(x.get("is_fx"))
            rows.append(
                {
                    "name": nm,
                    "price": _fmt_num(x.get("price"), 4 if is_fx else 2, "%" if is_y else ""),
                    "chg": (
                        _fmt_bp_colored(x.get("pct_chg"))
                        if is_y
                        else _fmt_pct_colored(x.get("pct_chg"), 2)
                    ),
                }
            )
        elements.append(
            _table(
                columns=[
                    {
                        "name": "name",
                        "display_name": "海外 / 原生基准",
                        "data_type": "text",
                        "horizontal_align": "left",
                        "width": "auto",
                    },
                    {
                        "name": "price",
                        "display_name": "最新价",
                        "data_type": "text",
                        "horizontal_align": "right",
                        "width": "auto",
                    },
                    {
                        "name": "chg",
                        "display_name": "涨跌幅",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "auto",
                    },
                ],
                rows=rows,
                page_size=12,
            )
        )

    # Section 2: Overnight Flash News (No timestamps, clean topic tags)
    elements.append(_hr())
    elements.append(_section_title("二、隔夜重磅快讯与催化", "已去重同人发言与调研水讯"))
    headlines = brief.get("overnight_news") or []
    if headlines:
        tag_color_map = {
            "央行": "red",
            "宏观": "orange",
            "政策": "orange",
            "科技AI": "blue",
            "海外": "purple",
            "消费": "green",
            "产业": "blue",
            "市场": "grey",
        }
        news_lines = []
        for idx, item in enumerate(headlines[:5], 1):
            tag = str(item.get("tag") or "市场")
            t_clr = tag_color_map.get(tag, "blue")
            title_s = str(item.get("title") or "").strip()[:76]
            news_lines.append(f"{idx}. <font color='{t_clr}'>**[{tag}]**</font> {title_s}")
        elements.append(_md("\n".join(news_lines)))
    else:
        elements.append(_md("<font color='grey'>暂无隔夜要闻抓取结果。</font>"))

    # Section 3: Upcoming Recurring Themes & Macro Calendar (Dual Cards)
    elements.append(_hr())
    elements.append(_section_title("三、近期定期热点与宏观日历", "未来 7 日前瞻"))
    elements.extend(_render_calendar_columns(brief.get("today_calendar")))

    # Section 4: Slim Previous-Session Pulse (1-line sectors + 3-col real-time style seesaw + hot themes)
    elements.append(_hr())
    elements.append(
        _section_title(
            "四、昨收主线延续与实时风格", f"截至 {ms.get('as_of_date', '--')} · 完整行业榜见盘后卡"
        )
    )
    sw_top = brief.get("sw1_top5_1d") or []
    sw_bot = brief.get("sw1_bottom5_1d") or []
    if sw_top or sw_bot:
        t_s = "、".join(
            f"{x['name']}({_fmt_pct_colored(x.get('ret1_pct'), 1)})" for x in sw_top[:3]
        )
        b_s = "、".join(
            f"{x['name']}({_fmt_pct_colored(x.get('ret1_pct'), 1)})" for x in sw_bot[:3]
        )
        elements.append(
            _md(f"<font color='grey'>昨收行业：</font>强 {t_s or '--'}  ｜  弱 {b_s or '--'}")
        )
    elements.extend(_render_hot_themes_table(brief.get("hot_themes")))
    elements.extend(_render_style_rotation_block(brief.get("style_rotation_top5"), ms))

    # Section 5: Margin & LHB (Table 3/4) + 10D Margin Flow Bar Chart
    elements.append(_hr())
    elements.append(_section_title("五、资金风向", "两融余额 + 昨收全量龙虎榜"))
    elements.extend(_render_capital_flow_blocks(brief.get("capital_flow"), include_lhb_table=True))
    elements.extend(_render_margin_trend_bar_chart((brief.get("capital_flow") or {}).get("margin")))

    # Section 6: Today's Strategy Watchlist (Table 4/4) + Quick Buttons + Portfolio Defense
    elements.append(_hr())
    elements.append(
        _section_title("六、今日策略观察机会（Top 5）", "7维共振 + 盈亏比 · 均过排雷门")
    )
    elements.extend(_render_candidates_table(brief.get("strategy_candidates")))
    elements.extend(_render_watchlist_quick_actions(brief.get("strategy_candidates")))
    elements.extend(portfolio_els)
    elements.extend(_render_personal_risk_events(brief.get("personal_risk_events")))

    footer_note = (
        f"盘前早参 · {trade_date}  ｜  数据基线 {ms.get('as_of_date', '--')}  ｜  仅作投研参考"
    )
    elements.extend(_footer_actions(cockpit_url, footer_note, refresh_tier="pre_market"))

    tags = [("盘前", "indigo"), (reg_zh, regime_tag_color(regime))]
    if has_critical:
        tags.append(("持仓预警", "red"))

    return _card_shell(
        title=f"RWB 盘前早参 · {trade_date[5:] if len(trade_date) >= 10 else trade_date}",
        subtitle=f"{(brief.get('narrative') or {}).get('market_tone') or reg_zh}",
        template="red" if has_critical else "indigo",
        tags=tags,
        elements=elements,
    )


# ---------------------------------------------------------------------------
# 4. Midday Live Pulse Card (Trading Day 11:35)
# ---------------------------------------------------------------------------


def build_midday_card(
    brief: dict[str, Any],
    *,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build executive Feishu Card 2.0 for midday live pulse & stop-loss safety check."""
    as_of = str(brief.get("as_of_time") or "--")
    pulse = brief.get("market_pulse") or {}
    indices = brief.get("indices") or []
    portfolio = brief.get("portfolio_check") or {}
    has_critical, portfolio_els = _render_portfolio_section(portfolio)

    elements: list[dict[str, Any]] = []

    # 1. Midday Pulse 3-Column KPIs
    up_cnt = pulse.get("up_count")
    down_cnt = pulse.get("down_count")
    amt_bn = _f(pulse.get("amount_bn"))
    est_amt_bn = _f(pulse.get("estimated_full_day_bn"))
    is_full = bool(pulse.get("is_full_day_actual"))
    amt_label = "沪深全天成交" if is_full else "早盘成交额"
    est_label = "量能状态" if is_full else "推演全天量能"
    est_val = (
        ("万亿活跃" if (amt_bn or 0) >= 10_000 else "温和成交")
        if is_full
        else _fmt_yi_smart(est_amt_bn)
    )
    elements.append(
        _column_set(
            [
                _col(
                    [
                        _md(
                            f"<font color='grey'>涨跌家数</font>\n"
                            f"<font color='red'>**{up_cnt if up_cnt is not None else '--'}**</font> / "
                            f"<font color='green'>**{down_cnt if down_cnt is not None else '--'}**</font>"
                        )
                    ]
                ),
                _col([_md(f"<font color='grey'>{amt_label}</font>\n**{_fmt_yi_smart(amt_bn)}**")]),
                _col([_md(f"<font color='grey'>{est_label}</font>\n**{est_val}**")]),
            ],
            background_style="grey",
            flex_mode="bisect",
        )
    )
    elements.append(
        _render_executive_box(
            brief.get("narrative"),
            switch_note=f"午间实盘 · {as_of[:16]}",
            fallback_discipline=str(brief.get("afternoon_discipline") or ""),
            live_label="早盘实况",
        )
    )

    # 2. Broad Indices Live Table (Table 1/2)
    elements.append(_hr())
    elements.append(_section_title("一、早盘宽基实时表现"))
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
                        "display_name": "指数",
                        "data_type": "text",
                        "horizontal_align": "left",
                        "width": "auto",
                    },
                    {
                        "name": "price",
                        "display_name": "现价",
                        "data_type": "text",
                        "horizontal_align": "right",
                        "width": "auto",
                    },
                    {
                        "name": "chg",
                        "display_name": "涨跌幅",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "auto",
                    },
                ],
                rows=rows,
                page_size=8,
            )
        )

    # 3. Morning Sectors (Dual Cards) + Continuing Hot Themes (Table 2/2) + Style/Position
    elements.append(_hr())
    elements.append(_section_title("二、板块轮动、热点主线与参考仓位"))
    elements.extend(
        _render_sector_dual_columns(
            brief.get("sectors_top5"), brief.get("sectors_bottom5"), mode="live"
        )
    )
    elements.extend(_render_hot_themes_table(brief.get("hot_themes")))
    elements.extend(
        _render_style_rotation_block(brief.get("style_rotation_top5"), brief.get("market_state"))
    )
    elements.extend(_render_dual_profile_cards(brief.get("dual_profiles")))

    # 4. Portfolio Live Safety Check
    elements.append(_hr())
    elements.extend(portfolio_els)

    elements.extend(
        _footer_actions(
            cockpit_url,
            f"午盘速递 · {as_of}  ｜  盘中数据含延迟仅供参考",
            refresh_tier="midday",
        )
    )

    tags = [("午盘", "turquoise")]
    if has_critical:
        tags.append(("止损/排雷警报", "red"))

    return _card_shell(
        title=f"RWB 午盘速递 · {as_of[5:16] if len(as_of) >= 16 else as_of[:16]}",
        subtitle=f"{amt_label} {_fmt_yi_smart(amt_bn)} · 实时止损安全垫监控",
        template="red" if has_critical else "turquoise",
        tags=tags,
        elements=elements,
    )


# ---------------------------------------------------------------------------
# 5. Intraday L0 Alert, Stock PIT Diagnosis & Journal List Cards
# ---------------------------------------------------------------------------


def build_intraday_alert_card(
    intraday: dict[str, Any],
    *,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    alerts = intraday.get("alerts") or []
    checked = int(intraday.get("checked_positions") or 0)
    exec_at = str(intraday.get("executed_at") or "--")[:19].replace("T", " ")

    lines = [f"共监控在持标的 **{checked}** 只，本次触发 **{len(alerts)} 条硬风控告警**："]
    for a in alerts[:10]:
        sym = a.get("symbol", "--")
        dt = a.get("trade_date", "--")
        atype = str(a.get("type") or "")
        if atype == "STOP_LOSS_BREACHED":
            lines.append(
                f"• <font color='red'>**[跌破止损]**</font>  {sym} ({dt})：现价 **{_fmt_num(a.get('close'), 2)}** ≤ 止损位 **{_fmt_num(a.get('stop_loss_price'), 2)}**"
            )
        elif atype == "STOP_LOSS_NEAR":
            lines.append(
                f"• <font color='orange'>**[逼近止损]**</font>  {sym} ({dt})：现价 **{_fmt_num(a.get('close'), 2)}** 距止损 {_fmt_num(a.get('stop_loss_price'), 2)} 仅 {_fmt_num(a.get('cushion_pct'), 2, '%')}"
            )
        else:
            lines.append(
                f"• <font color='red'>**[排雷否决]**</font>  {sym} ({dt})：{a.get('detail') or a.get('reasons') or '--'}（强制 0% 仓位）"
            )

    elements = [
        _column_set([_col([_md("\n".join(lines))])], background_style="grey", flex_mode="none")
    ]
    elements.extend(_footer_actions(cockpit_url, f"L0 零成本风控巡检 · {exec_at} UTC"))
    return _card_shell(
        title=f"RWB 盘中风控告警 · {len(alerts)} 条",
        subtitle="止损跌破 / 排雷一票否决即时提醒",
        template="red",
        tags=[("紧急风控", "red")],
        elements=elements,
    )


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
            "radar_color": "#DC2626",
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
            "radar_color": "#F59E0B",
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
            "radar_color": "#EF4444",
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
            "radar_color": "#F59E0B",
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
            "radar_color": "#64748B",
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
        "radar_color": "#38BDF8",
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
        rr_badge = f"<font color='orange'>**{rr_now:.1f}:1（现价追买偏低）**</font>"

    parts = [f"**现价盈亏比**：{rr_badge}"]
    if (
        support_px is not None
        and stop_px < support_px < close_val * 0.995
        and boll_upper > support_px
    ):
        rr_pb = (boll_upper - support_px) / max(support_px - stop_px, 1e-6)
        parts.append(f"回踩支撑 **{support_px:.2f}** 升至 **{rr_pb:.1f}:1**")
    parts.append(f"硬止损 **{stop_px:.2f}**")
    return "  ｜  ".join(parts), stop_px, support_px


def build_stock_diagnosis_card(
    data: dict[str, Any],
    *,
    source: str = "",
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    if not data.get("available"):
        return _card_shell(
            title="个股 PIT 诊断暂不可用",
            subtitle=str(data.get("reason") or "pit_lake_not_found"),
            template="orange",
            tags=[("数据未就绪", "orange")],
            elements=[
                _md(
                    f"当前无法获取 {data.get('symbol', '--')} 的 PIT 诊断（原因：{data.get('reason', 'unknown')}）。"
                )
            ],
        )

    sym = str(data.get("symbol") or "--")
    name = str(data.get("name") or sym)
    sector = str(data.get("sector") or "").strip()
    as_of = str(data.get("as_of_date") or "--")
    metrics = data.get("key_pit_metrics") or data.get("latest_metrics") or {}
    verdict = data.get("verdict") or {}
    horizons = data.get("three_horizon_verdict") or verdict.get("horizons") or {}
    plan = verdict.get("execution_plan") or {}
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

    headline = str(
        data.get("headline_status")
        or verdict.get("headline")
        or res7.get("summary_label")
        or "中性观察"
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
    suggested_action = str(plan.get("suggested_action") or "").strip() or theme["action"]
    position_cap = str(plan.get("position_cap") or "").strip() or theme["position_cap"]

    # Valuation 2Y PE percentile + latest shareholder trend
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
    veto_cell = (
        "<font color='red'>**● 一票否决**</font>"
        if is_vetoed
        else "<font color='green'>**● 通过**</font>"
    )

    if pe_val is not None and pe_pctile is not None:
        val_sub = f"PE {pe_val:.1f}（2年分位 {pe_pctile}%）"
    else:
        val_sub = f"PE {_fmt_num(pe_val, 1)} · PB {_fmt_num(pb_val, 2)}"

    roe_sub = (
        f"ROE {roe_val:.1f}% · 净利 {yoy_val:+.1f}%"
        if roe_val is not None and yoy_val is not None
        else (f"ROE {roe_val:.1f}%" if roe_val is not None else "PIT 实证评分")
    )
    chip_main = f"**获利 {profit_pct:.1f}%**" if profit_pct is not None else "**正常**"
    chip_parts: list[str] = []
    if holder_chg is not None:
        h_hint = "集中" if holder_chg <= -3 else ("分散" if holder_chg >= 5 else "")
        chip_parts.append(f"股东 {holder_chg:+.1f}%{h_hint}")
    if overhead_pct is not None:
        chip_parts.append(f"套牢 {overhead_pct:.1f}%")
    elif conc90_pct is not None:
        chip_parts.append(f"集中度 {conc90_pct:.1f}%")
    chip_sub = " · ".join(chip_parts) if chip_parts else "筹码分布正常"
    veto_sub = (
        f"90%集中度 {conc90_pct:.1f}%"
        if (not is_vetoed and conc90_pct is not None)
        else ("五大红线全绿" if not is_vetoed else "命中硬排雷红线")
    )

    rr_line, _, _ = _compute_stock_rr_summary(
        close_val=close_val,
        ma20=ma20,
        ma60=ma60,
        boll_upper=boll_upper,
        boll_lower=boll_lower,
    )

    # 1. Top executive decision banner -> 2. 4-cell KPI -> 3. Actionable price ladder + R/R
    # -> 4. Dynamic-color 7-dim radar -> 5. 3-horizon verdict -> 6. Collapsible evidence
    elements: list[dict[str, Any]] = [
        _column_set(
            [
                _col(
                    [
                        _md(
                            f"<font color='{theme['text_color']}'>●</font> **操作评级**：<font color='{theme['text_color']}'>**{theme['rating']}**</font>  ｜  **仓位上限**：**{position_cap}**\n"
                            f"**核心定调**：{headline}\n"
                            f"**执行计划**：{suggested_action}  ｜  **理想买点**：{theme['buy_zone']}"
                        )
                    ]
                )
            ],
            background_style="grey",
            flex_mode="none",
        ),
        _column_set(
            [
                _col(
                    [
                        _md(
                            f"<font color='grey'>最新收盘</font>\n"
                            f"**{_fmt_num(close_val, 2)}**\n"
                            f"<font color='grey'>{val_sub}</font>"
                        )
                    ]
                ),
                _col(
                    [
                        _md(
                            f"<font color='grey'>7维共振分</font>\n"
                            f"**{_fmt_num(comp_score, 1)}** <font color='grey'>({res7.get('scored_count', 0)}/7)</font>\n"
                            f"<font color='grey'>{roe_sub}</font>"
                        )
                    ]
                ),
                _col(
                    [
                        _md(
                            f"<font color='grey'>筹码与股东</font>\n"
                            f"{chip_main}\n"
                            f"<font color='grey'>{chip_sub}</font>"
                        )
                    ]
                ),
                _col(
                    [
                        _md(
                            f"<font color='grey'>排雷门</font>\n"
                            f"{veto_cell}\n"
                            f"<font color='grey'>{veto_sub}</font>"
                        )
                    ]
                ),
            ],
            background_style="default",
        ),
        _hr(),
        _section_title("实战价位标尺", "压力 · 支撑 · 止损（含距现价幅度）"),
        _column_set(
            [
                _col(
                    [
                        _md(
                            f"<font color='grey'>压力 / 止盈位</font>\n"
                            f"**{_fmt_num(boll_upper, 2)}**\n"
                            f"{_fmt_level_dist(boll_upper, close_val)} <font color='grey'>BOLL上轨</font>"
                        )
                    ]
                ),
                _col(
                    [
                        _md(
                            f"<font color='grey'>支撑 / 低吸位</font>\n"
                            f"**{_fmt_num(ma20, 2)}**\n"
                            f"{_fmt_level_dist(ma20, close_val)} <font color='grey'>MA20</font>"
                        )
                    ]
                ),
                _col(
                    [
                        _md(
                            f"<font color='grey'>防守 / 硬止损</font>\n"
                            f"**{_fmt_num(boll_lower, 2)}**\n"
                            f"{_fmt_level_dist(boll_lower, close_val)} <font color='grey'>BOLL下轨</font>"
                        )
                    ]
                ),
                _col(
                    [
                        _md(
                            f"<font color='grey'>中线生命线</font>\n"
                            f"**{_fmt_num(ma60, 2)}**\n"
                            f"{_fmt_level_dist(ma60, close_val)} <font color='grey'>MA60</font>"
                        )
                    ]
                ),
            ],
            background_style="grey",
        ),
    ]
    if rr_line:
        elements.append(_md(rr_line))

    elements.extend(
        [
            *_render_stock_7dim_radar_chart(res7, color=theme["radar_color"]),
            _hr(),
            _section_title("三维度周期推演"),
            _md(
                f"<font color='blue'>[短期 1-15日]</font> {horizons.get('short_term_1_15d', '暂无数据')}\n"
                f"<font color='blue'>[中期 1-6月]</font> {horizons.get('medium_term_1_6m', '暂无数据')}\n"
                f"<font color='blue'>[长期 6月-2年]</font> {horizons.get('long_term_6m_2y', '暂无数据')}"
            ),
        ]
    )

    # Collapsible 7-dim evidence & recent technical patterns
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
            ev = str(d_obj.get("evidence") or "").strip()
            for raw_k, meta_v in sorted(
                REGIME_META.items(), key=lambda kv: len(kv[0]), reverse=True
            ):
                ev = ev.replace(raw_k, meta_v[0])
            dot_c = "red" if sc_v >= 70 else ("blue" if sc_v >= 55 else "orange")
            detail_lines.append(
                f"<font color='{dot_c}'>●</font> **{zh} {sc_v:.0f}** — {ev}"
                if ev
                else f"<font color='{dot_c}'>●</font> **{zh} {sc_v:.0f}**"
            )
    patterns = [p for p in (data.get("recent_patterns") or []) if isinstance(p, dict)][:4]
    if patterns:
        detail_lines.append("")
        detail_lines.append("**近期触发形态信号**")
        for p in patterns:
            dt_short = str(p.get("trade_date") or "")[-5:]
            p_dir = str(p.get("direction") or "")
            p_tag = (
                "<font color='orange'>[预警]</font>"
                if p_dir == "warning"
                else ("<font color='red'>[多头]</font>" if p_dir == "bullish" else "[信号]")
            )
            w60 = _f(p.get("hist_60d_win_pct"))
            w_str = f"（60日胜率 {w60:.1f}%）" if w60 is not None else ""
            detail_lines.append(f"{p_tag} {p.get('name', '--')} · {dt_short}{w_str}")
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

    elements.extend(
        _footer_actions(
            cockpit_url,
            f"截至 {as_of}  ｜  数据源：{source or 'PIT研究湖'}",
            refresh_symbol=sym if sym != "--" else "",
        )
    )
    sub_parts = [p for p in (sector, f"收盘 {_fmt_num(close_val, 2)}", f"截至 {as_of}") if p]
    header_tags: list[tuple[str, str]] = [
        (theme["short_tag"], theme["badge_color"]),
        ("排雷否决", "red") if is_vetoed else ("排雷通过", "green"),
    ]
    return _card_shell(
        title=f"{name} ({sym}) · PIT 综合诊断",
        subtitle=" · ".join(sub_parts),
        template=theme["header_template"],
        tags=header_tags,
        elements=elements,
    )


def build_journal_list_card(
    items: list[dict[str, Any]],
    *,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    if not items:
        return _card_shell(
            title="RWB 个人持仓与交易账本",
            subtitle="当前暂无记录",
            template="wathet",
            tags=[("空仓/未录入", "grey")],
            elements=[
                _md("暂无记录。发送 /rwb buy 300308 120 --stop 108 即可录入一笔带止损防线的决策。")
            ],
        )
    rows: list[dict[str, Any]] = []
    for it in items[:10]:
        env = it.get("snapshot_envelope") or {}
        px = env.get("fill_price") or env.get("planned_price")
        rows.append(
            {
                "dt": str(it.get("trade_date") or "--"),
                "sym": f"**{str(it.get('action') or '').upper()}** {it.get('symbol', '--')}",
                "px": _fmt_num(px, 2),
                "stop": _fmt_num(it.get("stop_loss_price"), 2),
            }
        )
    elements: list[dict[str, Any]] = [
        _table(
            columns=[
                {
                    "name": "dt",
                    "display_name": "日期",
                    "data_type": "text",
                    "horizontal_align": "left",
                    "width": "auto",
                },
                {
                    "name": "sym",
                    "display_name": "方向与代码",
                    "data_type": "lark_md",
                    "horizontal_align": "left",
                    "width": "auto",
                },
                {
                    "name": "px",
                    "display_name": "价格",
                    "data_type": "text",
                    "horizontal_align": "right",
                    "width": "auto",
                },
                {
                    "name": "stop",
                    "display_name": "止损位",
                    "data_type": "text",
                    "horizontal_align": "right",
                    "width": "auto",
                },
            ],
            rows=rows,
            page_size=10,
        )
    ]
    elements.extend(_footer_actions(cockpit_url, f"展示最近 {len(rows)} 条交易账本记录"))
    return _card_shell(
        title="RWB 个人持仓与交易账本",
        subtitle=f"最近 {len(rows)} 条记录",
        template="blue",
        tags=[(f"{len(items)} 条记录", "blue")],
        elements=elements,
    )
