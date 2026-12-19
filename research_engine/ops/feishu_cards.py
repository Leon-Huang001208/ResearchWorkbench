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
    "GREEN_HEALTHY": "🟢 健康",
    "YELLOW_DECAY_WATCH": "🟡 降权观察",
    "RED_SUSPEND": "🔴 红灯熔断",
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


def _footer_actions(cockpit_url: str, note: str) -> list[dict[str, Any]]:
    resolved_url = _resolve_cockpit_url(cockpit_url)
    els: list[dict[str, Any]] = [
        _hr(),
        _md(f"<font color='grey'>{note}</font>"),
    ]
    if resolved_url:
        els.append(
            {
                "tag": "button",
                "text": {"tag": "plain_text", "content": "打开 PIT 投研指挥舱"},
                "type": "primary",
                "size": "small",
                "behaviors": [{"type": "open_url", "default_url": resolved_url}],
            }
        )
    return els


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
) -> dict[str, Any]:
    """Top executive signal card: 10-second market verdict, structure & action."""
    nar = narrative or {}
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
    if struct:
        lines.append(f"**盘面结构**：{struct}")
    if stance:
        lines.append(f"**仓位与纪律**：{stance}")
    return _column_set([_col([_md("\n".join(lines))])], background_style="grey", flex_mode="none")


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
            _col(
                [
                    _md(
                        f"<font color='grey'>股债 ERP</font>\n"
                        f"**{_fmt_num(erp, 2, '%')}**{_fmt_delta(delta.get('erp_spread'), 2)}\n"
                        f"<font color='blue'>{'权益偏优' if (erp is not None and erp >= 1.5) else '股债中性'}</font>"
                    )
                ]
            ),
        ],
        background_style="grey",
        flex_mode="bisect",
    )

    up_ratio = _f(ms.get("breadth_up_ratio"))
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
    """Side-by-side style seesaw KPIs + clean human-readable style factor list."""
    ms = ms or {}
    gvv = _f(ms.get("growth_vs_value_20d"))
    lvs = _f(ms.get("large_vs_small_20d"))
    els: list[dict[str, Any]] = []

    if gvv is not None or lvs is not None:
        g_win = "成长占优" if (gvv or 0) >= 0 else "价值红利占优"
        l_win = "大盘蓝筹占优" if (lvs or 0) >= 0 else "中小盘弹性占优"
        els.append(
            _column_set(
                [
                    _col(
                        [
                            _md(
                                f"<font color='grey'>20日 成长 vs 价值</font>\n"
                                f"**{g_win}**  {_fmt_pct_colored(gvv, 1)}"
                            )
                        ]
                    ),
                    _col(
                        [
                            _md(
                                f"<font color='grey'>20日 大盘 vs 小盘</font>\n"
                                f"**{l_win}**  {_fmt_pct_colored(lvs, 1)}"
                            )
                        ]
                    ),
                ],
                background_style="grey",
                flex_mode="bisect",
            )
        )

    if styles:
        st_dt = str(styles[0].get("trade_date") or "--")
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
                "perf": f"**{_fmt_num(c.get('close'), 2)}**\n20日 {_fmt_pct_colored(c.get('ret20_pct'), 1)}",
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


def _render_calendar_columns(cal: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Side-by-side recurring themes/summits vs macro/IPO calendar cards."""
    cal = cal or {}
    themes = cal.get("themes") or []
    macro = cal.get("macro") or []
    corp = cal.get("corporate") or []
    if not themes and not macro and not corp:
        return [_md("<font color='grey'>未来 7 日暂无高重要度公开日历事件。</font>")]

    left_lines = ["<font color='blue'>**定期热点 / 产业峰会**</font>"]
    if themes:
        for t in themes[:5]:
            left_lines.append(f"• {t}")
    else:
        left_lines.append("<font color='grey'>暂无重点产业峰会</font>")

    right_lines = ["<font color='orange'>**重磅宏观 & 新股排期**</font>"]
    for m in macro[:4]:
        right_lines.append(f"• {m}")
    for c in corp[:2]:
        right_lines.append(f"• {c}")
    if not macro and not corp:
        right_lines.append("<font color='grey'>暂无重点宏观/新股排期</font>")

    return [
        _column_set(
            [_col([_md("\n".join(left_lines))]), _col([_md("\n".join(right_lines))])],
            background_style="grey",
            flex_mode="bisect",
        )
    ]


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

    header = (
        f"**个人持仓与排雷防线**  <font color='grey'>在持 {len(positions)} 只 · 全市场排雷 {veto_total} 股 · "
        + (f"<font color='red'>持仓踩雷 {len(veto_hits)} 只</font>" if veto_hits else "持仓 0 踩雷")
        + "</font>"
    )
    if not positions:
        return False, [_md(f"{header}\n<font color='grey'>当前无活跃持仓记录。</font>")]

    lines = [header]
    for p in positions[:6]:
        sym_short = str(p.get("symbol") or "--").split(".")[0]
        name = p.get("name") or sym_short
        px = _fmt_num(p.get("latest_close"), 2)
        chg = _fmt_pct_colored(p.get("pct_chg"), 2)
        stop_px = _fmt_num(p.get("stop_loss_price"), 2)
        cushion = _f(p.get("stop_cushion_pct"))
        if p.get("is_vetoed"):
            badge = "<font color='red'>**🚨 命中排雷一票否决**</font>"
        elif p.get("stop_breached"):
            badge = f"<font color='red'>**🚨 跌破止损 ({_fmt_num(cushion, 1, '%', signed=True)})**</font>"
        elif p.get("stop_near"):
            badge = f"<font color='orange'>**⚠️ 逼近止损 ({_fmt_num(cushion, 1, '%', signed=True)})**</font>"
        else:
            badge = (
                f"<font color='green'>安全垫 {_fmt_num(cushion, 1, '%', signed=True)}</font>"
                if cushion is not None
                else "<font color='grey'>未设止损</font>"
            )
        lines.append(
            f"• **{name}** <font color='grey'>{sym_short}</font>  现价 **{px}** ({chg})  ｜  止损 {stop_px}  ｜  {badge}"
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
                f"<font color='orange'>⚠️ **数据时效提醒**：{freshness.get('warning_text') or f'行情停留在 {as_of}'}</font>"
            )
        )

    # Top Executive Signal Box + 4-column Soil Thermometer
    elements.append(
        _render_executive_box(
            brief.get("narrative"),
            switch_note=switch_note,
            fallback_discipline=str(brief.get("action_discipline") or ""),
        )
    )
    elements.extend(_render_soil_kpi_columns(ms, delta))

    # Section 1: Dual-profile Asset Allocation Table (Table 1/5)
    elements.append(_hr())
    elements.append(_section_title("一、下周大类资产配置", "进攻主档 vs 稳健均衡档穿透对比"))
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

    # Section 2: Active Evergreen Frameworks Matrix with OOS Quant Metrics (Table 2/5)
    elements.append(_hr())
    active_matrix = brief.get("active_frameworks_matrix") or []
    elements.append(
        _section_title(
            f"二、激活常胜框架矩阵（运行 {len(active_matrix)} 套）",
            "含样本外 OOS 年化 / 夏普 / 回撤",
        )
    )
    fw_rows: list[dict[str, Any]] = []
    kill_lines: list[str] = []
    for item in active_matrix:
        light = DECAY_LIGHT_BADGE.get(str(item.get("decay_status") or "GREEN_HEALTHY"), "🟢 健康")
        oos_txt = (
            f"年化 {_fmt_num(item.get('oos_cagr_pct'), 1, '%', signed=True)}\n"
            f"夏普 {_fmt_num(item.get('oos_sharpe'), 2)} · DD {_fmt_num(item.get('oos_max_dd_pct'), 1, '%')}"
        )
        fw_rows.append(
            {
                "name": f"**{item.get('short_name') or item.get('name')}**\n<font color='grey'>{item.get('school', '')} · {light}</font>",
                "weights": f"进攻 **{_fmt_num(item.get('agg_weight_pct'), 1, '%')}**\n均衡 {_fmt_num(item.get('bal_weight_pct'), 1, '%')}",
                "oos": oos_txt,
            }
        )
        ks = str(item.get("kill_switch_rule") or "").strip()
        if ks:
            kill_lines.append(f"• **{item.get('short_name') or item.get('name')}**：{ks}")

    agg_buf = float(agg.get("cash_and_shield_weight") or 0.0) * 100.0
    bal_buf = float(bal.get("cash_and_shield_weight") or 0.0) * 100.0
    fw_rows.append(
        {
            "name": "**未分配现金/债金缓冲**\n<font color='grey'>与上述策略加总 = 100%</font>",
            "weights": f"进攻 **{agg_buf:.1f}%**\n均衡 {bal_buf:.1f}%",
            "oos": "无回撤防御垫",
        }
    )
    elements.append(
        _table(
            columns=[
                {
                    "name": "name",
                    "display_name": "策略与健康灯",
                    "data_type": "lark_md",
                    "horizontal_align": "left",
                    "width": "auto",
                },
                {
                    "name": "weights",
                    "display_name": "双档权重",
                    "data_type": "lark_md",
                    "horizontal_align": "right",
                    "width": "auto",
                },
                {
                    "name": "oos",
                    "display_name": "OOS 量化绩效",
                    "data_type": "text",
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

    # Section 6: Top-5 Strategy Watchlist (Table 5/5)
    elements.append(_hr())
    elements.append(_section_title("六、下周激活策略精选观察池", "均过排雷门 · 仅作研究观察"))
    elements.extend(_render_candidates_table(brief.get("strategy_candidates")))

    # Section 7: Unified Decay Summary + Collapsible Quant Details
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
        _md(
            f"**七、策略衰减与休眠汇总**  <font color='grey'>闭环校验：{'PASS · 0矛盾' if verified else 'FAIL'}</font>\n"
            f"常胜库共 **{total_fw}** 套 ＝ 激活运行 **{len(active_matrix)}** 套 ＋ 环境暂休 **{len(env_sleep)}** 套 ＋ 衰减熔断 **{len(red_suspend)}** 套\n"
            f"健康灯：🟢 健康 **{dec_sum.get('frameworks_green', 0)}**  ｜  🟡 黄灯降权 **{dec_sum.get('frameworks_yellow', 0)}**  ｜  🔴 红灯熔断 **{dec_sum.get('frameworks_red', 0)}**"
        )
    )

    panel_a_els: list[dict[str, Any]] = []
    if env_sleep:
        env_lines = ["**A. 市场环境/电风扇暂休（策略健康，条件改善自动复出）**"]
        for item in env_sleep:
            light = DECAY_LIGHT_BADGE.get(str(item.get("decay_status") or "GREEN_HEALTHY"), "🟢")
            env_lines.append(
                f"• **{item.get('name')}**（{light}）· 年化 {_fmt_num(item.get('oos_cagr_pct'), 2, '%')} / 夏普 {_fmt_num(item.get('oos_sharpe'), 2)} / MaxDD {_fmt_num(item.get('oos_max_dd_pct'), 2, '%')}\n"
                f"  <font color='grey'>休眠原因：{item.get('sleep_reason', '--')}</font>"
            )
        panel_a_els.append(_md("\n".join(env_lines)))
    if red_suspend:
        red_lines = [
            "**B. 样本外衰减红灯熔断（强制归零）**",
            "<font color='grey'>权益红灯阈值：OOS 夏普 < 0.05 / 年化 ≤ -3% / MaxDD > 35%；债金阈值：夏普 < 0 / MaxDD > 16%</font>",
        ]
        for item in red_suspend:
            red_lines.append(
                f"• 🔴 **{item.get('name')}** · 年化 {_fmt_num(item.get('oos_cagr_pct'), 2, '%')} / 夏普 {_fmt_num(item.get('oos_sharpe'), 2)} / MaxDD {_fmt_num(item.get('oos_max_dd_pct'), 2, '%')}"
            )
        panel_a_els.append(_md("\n".join(red_lines)))
    if kill_lines:
        panel_a_els.append(_md("**C. 激活框架 Kill-Switch 风控底线**\n" + "\n".join(kill_lines)))
    if panel_a_els:
        elements.append(
            _collapsible(
                f"展开查看：休眠与衰减框架完整 OOS 量化明细（{len(env_sleep) + len(red_suspend)} 套）与风控底线",
                panel_a_els,
                expanded=False,
            )
        )

    panel_b_els = list(portfolio_els)
    panel_b_els.append(
        _md(
            f"**形态概率卡衰减（{dec_sum.get('patterns_total', 0)} 张）**："
            f"🟢 {dec_sum.get('patterns_green', 0)}  ｜  🟡 {dec_sum.get('patterns_yellow', 0)}  ｜  🔴 {dec_sum.get('patterns_red', 0)}"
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
    elements.extend(_footer_actions(cockpit_url, footer_note))

    tags = [(reg_zh, regime_tag_color(regime))]
    if is_stale:
        tags.append(("数据滞后", "orange"))
    if has_critical:
        tags.append(("持仓预警", "red"))

    return _card_shell(
        title=f"🧭 RWB 周度大类资产配置与策略调度（截至 {as_of}）",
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
                f"<font color='orange'>⚠️ **数据时效提醒**：{freshness.get('warning_text') or f'行情停留在 {as_of}'}</font>"
            )
        )

    # Top Executive Verdict + 4-column Soil Thermometer
    elements.append(
        _render_executive_box(
            brief.get("narrative"),
            switch_note=switch_note,
            fallback_discipline=str(brief.get("risk_discipline") or ""),
        )
    )
    elements.extend(_render_soil_kpi_columns(ms, delta))

    # Section 1: Cross-Asset Closing Table (Table 1/4)
    elements.append(_hr())
    elements.append(_section_title("一、跨资产收盘总览", f"基准收盘：{as_of}"))
    cross = brief.get("cross_asset_perf") or []
    if cross:
        rows = [
            {
                "name": str(x.get("name") or x.get("symbol")),
                "close": _fmt_num(x.get("close"), 2),
                "d1": _fmt_pct_colored(x.get("pct_chg"), 2),
                "d5": _fmt_pct_colored(x.get("ret5_pct"), 2),
            }
            for x in cross[:10]
        ]
        elements.append(
            _table(
                columns=[
                    {
                        "name": "name",
                        "display_name": "指数 / 资产",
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
                page_size=10,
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

    # Section 3: Hot Limit-Up Themes Table (Table 2/4)
    elements.append(_hr())
    elements.append(_section_title("三、今日涨停热点主线", "已自动过滤 ST 与排雷股"))
    elements.extend(_render_hot_themes_table(brief.get("hot_themes")))

    # Section 4: Style Rotation & Crowding (Directly Visible)
    elements.append(_hr())
    elements.append(_section_title("四、风格轮动与拥挤度"))
    elements.extend(_render_style_rotation_block(brief.get("style_rotation_top5"), ms))

    # Section 5: Margin & Full LHB Capital Flow (Table 3/4)
    elements.append(_hr())
    elements.append(_section_title("五、资金与筹码情绪", "两融余额 + 全量龙虎榜"))
    elements.extend(_render_capital_flow_blocks(brief.get("capital_flow"), include_lhb_table=True))

    # Section 6: Dual Profile Quick Cards + Top-5 Strategy Watchlist (Table 4/4)
    elements.append(_hr())
    elements.append(_section_title("六、双档配置与明日策略观察池", "仅作研究观察非交易指令"))
    elements.extend(_render_dual_profile_cards(brief.get("dual_profiles")))
    elements.extend(_render_candidates_table(brief.get("strategy_candidates")))

    # Section 7: Personal Portfolio & Veto Check
    elements.append(_hr())
    elements.extend(portfolio_els)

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
    elements.extend(_footer_actions(cockpit_url, footer_note))

    tags = [(reg_zh, regime_tag_color(regime))]
    if is_stale:
        tags.append(("数据滞后", "orange"))
    if has_critical:
        tags.append(("持仓告警", "red"))

    return _card_shell(
        title=f"📊 RWB 盘后全量复盘（{as_of}）",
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

    # Top Executive Summary + Soil Baseline
    elements.append(
        _render_executive_box(
            brief.get("narrative"),
            switch_note=f"承接 {ms.get('as_of_date', '--')} 土壤底色",
            fallback_discipline=str(brief.get("opening_discipline") or ""),
            live_label="隔夜外盘定调",
        )
    )
    elements.extend(_render_soil_kpi_columns(ms))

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
        for x in overnight[:8]:
            d_str = str(x.get("as_of") or "").replace("/", "-")[:10]
            nm = str(x.get("name") or x.get("symbol"))
            if d_str and base_dt and d_str != base_dt:
                nm = f"{nm} ({d_str[5:]})"
            rows.append(
                {
                    "name": nm,
                    "price": _fmt_num(x.get("price"), 2),
                    "chg": _fmt_pct_colored(x.get("pct_chg"), 2),
                }
            )
        elements.append(
            _table(
                columns=[
                    {
                        "name": "name",
                        "display_name": "海外 / 基准资产",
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
                page_size=8,
            )
        )

    # Section 2: Overnight Flash News
    elements.append(_hr())
    elements.append(_section_title("二、隔夜重磅快讯与催化"))
    headlines = brief.get("overnight_news") or []
    if headlines:
        news_lines = []
        for idx, item in enumerate(headlines[:5], 1):
            tm = str(item.get("time") or "")[-8:-3] if item.get("time") else ""
            title_s = str(item.get("title") or "").strip()[:74]
            tm_tag = f"<font color='grey'>{tm}</font>  " if tm else ""
            news_lines.append(f"{idx}. {tm_tag}{title_s}")
        elements.append(_md("\n".join(news_lines)))
    else:
        elements.append(_md("<font color='grey'>暂无隔夜要闻抓取结果。</font>"))

    # Section 3: Upcoming Recurring Themes & Macro Calendar (Dual Cards)
    elements.append(_hr())
    elements.append(_section_title("三、近期定期热点与宏观日历", "未来 7 日前瞻"))
    elements.extend(_render_calendar_columns(brief.get("today_calendar")))

    # Section 4: Previous Session Sector Rotation, Hot Themes (Table 2/4) & Style
    elements.append(_hr())
    elements.append(
        _section_title("四、昨收行业轮动、热点主线与风格", f"截至 {ms.get('as_of_date', '--')}")
    )
    elements.extend(
        _render_sector_dual_columns(
            brief.get("sw1_top5_1d"), brief.get("sw1_bottom5_1d"), mode="1d"
        )
    )
    elements.extend(_render_hot_themes_table(brief.get("hot_themes")))
    elements.extend(_render_style_rotation_block(brief.get("style_rotation_top5"), ms))

    # Section 5: Margin & LHB (Table 3/4)
    elements.append(_hr())
    elements.append(_section_title("五、资金风向", "两融余额 + 昨收全量龙虎榜"))
    elements.extend(_render_capital_flow_blocks(brief.get("capital_flow"), include_lhb_table=True))

    # Section 6: Today's Strategy Watchlist (Table 4/4) + Portfolio Defense
    elements.append(_hr())
    elements.append(_section_title("六、今日策略观察机会（Top 5）", "均过排雷门 · 仅作研究观察"))
    elements.extend(_render_candidates_table(brief.get("strategy_candidates")))
    elements.extend(portfolio_els)

    footer_note = (
        f"盘前早参 · {trade_date}  ｜  数据基线 {ms.get('as_of_date', '--')}  ｜  仅作投研参考"
    )
    elements.extend(_footer_actions(cockpit_url, footer_note))

    tags = [("盘前早参", "indigo"), (reg_zh, regime_tag_color(regime))]
    if has_critical:
        tags.append(("持仓预警", "red"))

    return _card_shell(
        title=f"🌅 RWB 盘前早参与机会雷达（{trade_date}）",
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

    elements.extend(_footer_actions(cockpit_url, f"午盘速递 · {as_of}  ｜  盘中数据含延迟仅供参考"))

    tags = [("午盘速递", "turquoise")]
    if has_critical:
        tags.append(("止损/排雷警报", "red"))

    return _card_shell(
        title=f"☀️ RWB 午盘速递与持仓体检（{as_of[:16]}）",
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
                f"• 🚨 **跌破止损**  {sym} ({dt})：现价 **{_fmt_num(a.get('close'), 2)}** ≤ 止损位 **{_fmt_num(a.get('stop_loss_price'), 2)}**"
            )
        elif atype == "STOP_LOSS_NEAR":
            lines.append(
                f"• ⚠️ **逼近止损**  {sym} ({dt})：现价 **{_fmt_num(a.get('close'), 2)}** 距止损 {_fmt_num(a.get('stop_loss_price'), 2)} 仅 {_fmt_num(a.get('cushion_pct'), 2, '%')}"
            )
        else:
            lines.append(
                f"• 🚨 **排雷一票否决**  {sym} ({dt})：{a.get('detail') or a.get('reasons') or '--'}（强制 0% 仓位）"
            )

    elements = [
        _column_set([_col([_md("\n".join(lines))])], background_style="grey", flex_mode="none")
    ]
    elements.extend(_footer_actions(cockpit_url, f"L0 零成本风控巡检 · {exec_at} UTC"))
    return _card_shell(
        title=f"🚨 RWB 盘中风控告警（触发 {len(alerts)} 条）",
        subtitle="止损跌破 / 排雷一票否决即时提醒",
        template="red",
        tags=[("紧急风控", "red")],
        elements=elements,
    )


def build_stock_diagnosis_card(
    data: dict[str, Any],
    *,
    source: str = "",
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    if not data.get("available"):
        return _card_shell(
            title="🔍 个股 PIT 诊断暂不可用",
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
    as_of = str(data.get("as_of_date") or "--")
    metrics = data.get("latest_metrics") or {}
    verdict = data.get("verdict") or {}
    horizons = verdict.get("horizons") or {}
    plan = verdict.get("execution_plan") or {}
    res7 = data.get("seven_dim_resonance") or {}
    veto = data.get("veto_gate") or {}
    is_vetoed = bool(veto.get("is_vetoed"))
    boll = metrics.get("bollinger") or {}

    veto_cell = (
        "<font color='red'>**🚨 一票否决**</font>"
        if is_vetoed
        else "<font color='green'>**🟢 通过**</font>"
    )
    elements: list[dict[str, Any]] = [
        _column_set(
            [
                _col(
                    [
                        _md(
                            f"<font color='grey'>最新收盘</font>\n**{_fmt_num(metrics.get('close'), 2)}**"
                        )
                    ]
                ),
                _col(
                    [
                        _md(
                            f"<font color='grey'>7维共振分</font>\n**{_fmt_num(res7.get('composite_score'), 1)}** <font color='grey'>({res7.get('scored_count', 0)}/7)</font>"
                        )
                    ]
                ),
                _col([_md(f"<font color='grey'>排雷门状态</font>\n{veto_cell}")]),
            ],
            background_style="grey",
        ),
        _md(
            f"**核心定调**：{verdict.get('headline', '--')}\n"
            f"**操作建议**：{plan.get('suggested_action', '--')}  ｜  **仓位上限**：{plan.get('position_cap', '--')}"
        ),
        _hr(),
        _md(
            f"**三维度推演**\n"
            f"• **短期(1-15日)**：{horizons.get('short_term_1_15d', '--')}\n"
            f"• **中期(1-6月)**：{horizons.get('medium_term_1_6m', '--')}\n"
            f"• **长期(6月-2年)**：{horizons.get('long_term_6m_2y', '--')}\n"
            f"• **支撑/止损参考**：MA20 {_fmt_num(metrics.get('ma20'), 2)}  ｜  MA60 {_fmt_num(metrics.get('ma60'), 2)}  ｜  BOLL下轨 {_fmt_num(boll.get('lower'), 2)}"
        ),
    ]
    if is_vetoed:
        reasons = ", ".join(str(x) for x in (veto.get("reasons") or []))
        elements.insert(
            0,
            _md(
                f"<font color='red'>🚨 **硬排雷触发**：{reasons or '命中排雷红线'}，强制 0% 仓位！</font>"
            ),
        )

    elements.extend(
        _footer_actions(cockpit_url, f"截至 {as_of}  ｜  数据源：{source or 'PIT研究湖'}")
    )
    return _card_shell(
        title=f"🔍 {name}（{sym}）PIT 综合诊断",
        subtitle=f"截至 {as_of} · 收盘 {_fmt_num(metrics.get('close'), 2)}",
        template="red" if is_vetoed else "blue",
        tags=[("排雷否决", "red") if is_vetoed else ("排雷通过", "green")],
        elements=elements,
    )


def build_journal_list_card(
    items: list[dict[str, Any]],
    *,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    if not items:
        return _card_shell(
            title="📒 个人持仓与交易决策账本",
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
        title="📒 个人持仓与交易决策账本",
        subtitle=f"最近 {len(rows)} 条记录",
        template="blue",
        tags=[(f"{len(items)} 条记录", "blue")],
        elements=elements,
    )
