"""VChart builders and trend analyzers for Feishu Card 2.0 payloads."""

from __future__ import annotations

from typing import Any

from research_engine.ops.cards.primitives import (
    CARD_THEME,
    _button,
    _column_set,
    _f,
    _insight_md,
)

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
