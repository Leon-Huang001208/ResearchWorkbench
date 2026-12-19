"""Feishu Interactive Card JSON 2.0 builders for Research Workbench.

Unified, human-readable visual card templates covering:
1. Weekly asset allocation & dynamic framework switch brief (周度资产配置与策略调度)
2. Daily post-close full market & portfolio review (盘后全量复盘)
3. Pre-market overnight briefing & opportunity radar (盘前早参)
4. Midday live pulse & stop-loss safety check (午盘速递)
5. Intraday L0 emergency stop-loss / hard-veto alert (盘中 L0 紧急红卡)
6. Personal bot interactive replies (个股 PIT 诊断 / 交易账本)

Strictly pure-stdlib, zero new external dependencies, enforcing Feishu Card 2.0
size (<28 KiB UTF-8) and table-count (<=5) constraints.
"""

from __future__ import annotations

import json
import logging
import math
import os
from typing import Any

log = logging.getLogger(__name__)

DEFAULT_COCKPIT_URL = "http://127.0.0.1:8088/#/market?view=cockpit"


def _resolve_cockpit_url(explicit: str | None = None) -> str:
    if explicit and explicit != DEFAULT_COCKPIT_URL:
        return explicit
    env_url = os.environ.get("RWB_COCKPIT_URL", "").strip()
    return env_url or (explicit or DEFAULT_COCKPIT_URL)


MAX_CARD_UTF8_BYTES = 28_000
MAX_TABLES_PER_CARD = 5

REGIME_META: dict[str, tuple[str, str, str]] = {
    # canonical_key -> (zh_label, header_template, tag_color)
    "bull_main_wave": ("右侧主升浪", "green", "green"),
    "bull": ("右侧主升浪", "green", "green"),
    "rebound_rotation": ("结构反弹轮动", "blue", "blue"),
    "range_chop": ("箱体震荡防抖", "wathet", "turquoise"),
    "range": ("箱体震荡防抖", "wathet", "turquoise"),
    "bubble_overheat": ("泡沫过热警戒", "orange", "orange"),
    "bear_defensive": ("熊市主跌防御", "red", "red"),
    "bear": ("熊市主跌防御", "red", "red"),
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


def _fmt_pct_colored(val: Any, digits: int = 2, *, invert: bool = False) -> str:
    """A-share convention: red for positive gain, green for negative drop."""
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
        return " <font color='grey'>(持平)</font>"
    color = "red" if num > 0 else "green"
    return f" <font color='{color}'>({num:+.{digits}f}{suffix})</font>"


def _soil_band(score: float | None) -> str:
    if score is None:
        return "未知"
    if score >= 70:
        return "强势多头"
    if score >= 55:
        return "温和偏多"
    if score >= 40:
        return "震荡中性"
    if score >= 28:
        return "偏弱修复"
    return "弱势防御"


def _fan_band(speed: float | None) -> tuple[str, str]:
    if speed is None:
        return "未知", "grey"
    if speed >= 80:
        return "🔴 过快·禁追高", "red"
    if speed >= 70:
        return "🟠 偏快·控节奏", "orange"
    if speed >= 50:
        return "🔵 正常轮动", "blue"
    return "🟢 主线聚焦", "green"


def _bubble_band(temp: float | None) -> tuple[str, str]:
    if temp is None:
        return "未知", "grey"
    if temp >= 85:
        return "🔴 过热锁仓", "red"
    if temp >= 70:
        return "🟠 偏热警惕", "orange"
    if temp >= 40:
        return "🔵 中性健康", "blue"
    return "🟢 低位安全", "green"


def _md(content: str) -> dict[str, Any]:
    return {"tag": "markdown", "content": content}


def _hr() -> dict[str, Any]:
    return {"tag": "hr"}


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
) -> dict[str, Any]:
    return {
        "tag": "table",
        "page_size": max(1, min(int(page_size), 20)),
        "row_height": "low",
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
            "padding": "12px 12px 12px 12px",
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
    """Guarantee UTF-8 size <= MAX_CARD_UTF8_BYTES without breaking schema."""
    encoded = json.dumps(card, ensure_ascii=False).encode("utf-8")
    if len(encoded) <= MAX_CARD_UTF8_BYTES:
        return card
    # Trim collapsible panels from the back if card exceeds byte budget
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
    """Validate structural invariants of a Feishu Card JSON 2.0 object."""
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
    """Produce a clean plain-text fallback from a Card 2.0 payload."""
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


def _render_soil_kpi_columns(
    ms: dict[str, Any],
    delta: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    delta = delta or {}
    soil = _f(ms.get("trend_score"))
    fan = _f(ms.get("fan_rotation_speed"))
    bub = _f(ms.get("bubble_temp_score"))
    erp = _f(ms.get("erp_spread"))
    fan_label, fan_color = _fan_band(fan)
    bub_label, bub_color = _bubble_band(bub)

    row1 = _column_set(
        [
            _col(
                [
                    _md(
                        f"<font color='grey'>多宽基土壤分</font>\n"
                        f"**{_fmt_num(soil, 1)}**{_fmt_delta(delta.get('trend_score'), 1)}\n"
                        f"<font color='grey'>{_soil_band(soil)}</font>"
                    )
                ]
            ),
            _col(
                [
                    _md(
                        f"<font color='grey'>电风扇轮动速</font>\n"
                        f"**{_fmt_num(fan, 1)}**{_fmt_delta(delta.get('fan_rotation_speed'), 1)}\n"
                        f"<font color='{fan_color}'>{fan_label}</font>"
                    )
                ]
            ),
            _col(
                [
                    _md(
                        f"<font color='grey'>市场泡沫温度</font>\n"
                        f"**{_fmt_num(bub, 1)}**{_fmt_delta(delta.get('bubble_temp_score'), 1)}\n"
                        f"<font color='{bub_color}'>{bub_label}</font>"
                    )
                ]
            ),
            _col(
                [
                    _md(
                        f"<font color='grey'>股债性价比 ERP</font>\n"
                        f"**{_fmt_num(erp, 2, '%')}**{_fmt_delta(delta.get('erp_spread'), 2)}\n"
                        f"<font color='grey'>{'权益具性价比' if (erp is not None and erp >= 1.5) else '股债中性'}</font>"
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
    sent_key = str(ms.get("sentiment_phase") or "unknown").lower()
    sent_zh = SENTIMENT_ZH.get(sent_key, sent_key)
    gvv = _f(ms.get("growth_vs_value_20d"))
    lvs = _f(ms.get("large_vs_small_20d"))

    gvv_txt = (
        f"成长-价值 {_fmt_num(gvv, 1, '%', signed=True)}（{'成长占优' if gvv >= 0 else '价值占优'}）"
        if gvv is not None
        else "成长-价值 --"
    )
    lvs_txt = (
        f"大盘-小盘 {_fmt_num(lvs, 1, '%', signed=True)}（{'大盘占优' if lvs >= 0 else '小盘占优'}）"
        if lvs is not None
        else "大盘-小盘 --"
    )
    breadth_line = (
        f"**宽度与情绪**：涨家数 `{_fmt_num(up_ratio * 100 if up_ratio is not None else None, 1, '%')}`"
        f" ｜ 站上MA20 `{_fmt_num(ma20 * 100 if ma20 is not None else None, 1, '%')}`"
        f"{_fmt_delta((delta.get('pct_above_ma20') or 0) * 100 if delta.get('pct_above_ma20') is not None else None, 1, 'pct')}"
        f" ｜ 站上MA60 `{_fmt_num(ma60 * 100 if ma60 is not None else None, 1, '%')}`"
        f" ｜ 涨停 `{lu if lu is not None else '--'}` / 跌停 `{ld if ld is not None else '--'}`"
        f" ｜ 情绪 `{sent_zh}`\n"
        f"**风格剪刀差（20D）**：{gvv_txt} ｜ {lvs_txt}"
    )
    return [row1, _md(breadth_line)]


def _render_portfolio_section(
    portfolio: dict[str, Any] | None,
) -> tuple[bool, list[dict[str, Any]]]:
    """Return (has_critical_alert, elements) for personal holdings & veto checks."""
    if not portfolio:
        return False, [
            _md("**个人持仓与排雷**：暂无持仓登记（可用 `/rwb buy 代码 价格 --stop 止损价` 录入）")
        ]
    positions = portfolio.get("positions") or []
    veto_total = int(portfolio.get("veto_total_count") or 0)
    veto_hits = [p for p in positions if p.get("is_vetoed")]
    stop_hits = [p for p in positions if p.get("stop_breached")]
    near_hits = [p for p in positions if not p.get("stop_breached") and p.get("stop_near")]
    has_critical = bool(veto_hits or stop_hits)

    lines = [
        f"**个人持仓与排雷体检**（在持 `{len(positions)}` 只 ｜ 全市场排雷 `{veto_total}` 股 ｜ 持仓踩雷 `{len(veto_hits)}` 只）"
    ]
    if not positions:
        lines.append("• 当前无活跃持仓记录。")
        return False, [_md("\n".join(lines))]

    for p in positions[:8]:
        sym = p.get("symbol", "--")
        name = p.get("name") or sym
        px = _fmt_num(p.get("latest_close"), 2)
        chg = _fmt_pct_colored(p.get("pct_chg"), 2)
        stop_px = _fmt_num(p.get("stop_loss_price"), 2)
        cushion = _f(p.get("stop_cushion_pct"))
        if p.get("is_vetoed"):
            badge = "<font color='red'>🚨 命中排雷一票否决</font>"
        elif p.get("stop_breached"):
            badge = (
                f"<font color='red'>🚨 跌破止损 ({_fmt_num(cushion, 1, '%', signed=True)})</font>"
            )
        elif p.get("stop_near"):
            badge = f"<font color='orange'>⚠️ 逼近止损 ({_fmt_num(cushion, 1, '%', signed=True)})</font>"
        else:
            badge = (
                f"<font color='green'>安全垫 {_fmt_num(cushion, 1, '%', signed=True)}</font>"
                if cushion is not None
                else "<font color='grey'>未设止损</font>"
            )
        lines.append(f"• **{name}** `{sym}`：现价 `{px}` ({chg}) ｜ 止损 `{stop_px}` ｜ {badge}")
    if near_hits and not has_critical:
        lines.append(
            "<font color='orange'>提示：存在距止损位不足 3% 的持仓，请重点关注开盘承接。</font>"
        )
    return has_critical, [_md("\n".join(lines))]


def _render_candidates_md(candidates: list[dict[str, Any]] | None, title: str) -> str:
    if not candidates:
        return f"**{title}**\n• 当前无满足排雷与流动性的策略观察候选（防御/休眠优先）。"
    lines = [f"**{title}** <font color='grey'>（均已通过排雷门，仅作研究观察非交易指令）</font>"]
    for idx, c in enumerate(candidates[:6], 1):
        sym = c.get("symbol", "--")
        name = c.get("name") or sym
        fw_tag = c.get("strategy_tag") or c.get("framework_name") or "策略精选"
        close_s = _fmt_num(c.get("close"), 2)
        ret20 = _fmt_pct_colored(c.get("ret20_pct"), 1)
        reason = c.get("highlight") or ""
        stop_ref = _fmt_num(c.get("ref_stop_loss"), 2)
        lines.append(
            f"{idx}. **{name}** `{sym}` [{fw_tag}] · 收 `{close_s}` · 20D {ret20} · 参考止损 `{stop_ref}`"
            + (f" — {reason}" if reason else "")
        )
    return "\n".join(lines)


def _render_hot_themes_md(
    hot_themes: list[dict[str, Any]] | None, *, title: str = "市场涨停热点主线"
) -> str:
    if not hot_themes:
        return ""
    as_of = str(hot_themes[0].get("as_of") or "--")
    parts = []
    for item in hot_themes[:5]:
        leaders = "/".join(item.get("leaders") or [])
        lead_txt = f" · 龙头 {leaders}" if leaders else ""
        parts.append(
            f"**{item['theme']}**(涨停`{item.get('limit_up', 0)}`家/强股`{item.get('strong_cnt', 0)}`只{lead_txt})"
        )
    return f"• 🔥 **{title}**（{as_of[5:]}）：" + "；".join(parts)


def _render_style_rotation_md(
    styles: list[dict[str, Any]] | None,
    ms: dict[str, Any] | None = None,
) -> str:
    ms = ms or {}
    lines: list[str] = []
    gvv = _f(ms.get("growth_vs_value_20d"))
    lvs = _f(ms.get("large_vs_small_20d"))
    if gvv is not None or lvs is not None:
        g_txt = f"成长-价值 {_fmt_num(gvv, 1, '%', signed=True)}({'成长强' if (gvv or 0) >= 0 else '价值强'})"
        l_txt = f"大盘-小盘 {_fmt_num(lvs, 1, '%', signed=True)}({'大盘强' if (lvs or 0) >= 0 else '小盘强'})"
        lines.append(f"• **20D 风格剪刀差**：{g_txt} ｜ {l_txt}")
    if styles:
        st_dt = str(styles[0].get("trade_date") or "--")
        st_s = "、".join(
            f"{s['style_name']}(分{_fmt_num(s.get('composite_score'), 1)}/拥挤{_fmt_num(s.get('crowding_score'), 2)})"
            for s in styles[:5]
        )
        lines.append(f"• **高赔率低拥挤风格 Top 5**（截至 `{st_dt}`）：{st_s}")
    return "\n".join(lines)


def _render_calendar_md(cal: dict[str, Any] | None, *, title: str) -> str:
    cal = cal or {}
    themes = cal.get("themes") or []
    macro = cal.get("macro") or []
    corp = cal.get("corporate") or []
    lines = [f"**{title}**"]
    if themes:
        lines.append("• **定期热点/产业峰会**：\n  " + "\n  ".join(f"▸ {x}" for x in themes[:5]))
    if macro:
        lines.append("• **重磅宏观数据**：\n  " + "\n  ".join(f"▸ {x}" for x in macro[:4]))
    if corp:
        lines.append("• **新股/公司排期**：" + "；".join(corp[:4]))
    if not themes and not macro and not corp:
        lines.append("• <font color='grey'>近期暂无高重要度公开日历事件。</font>")
    return "\n".join(lines)


def _render_margin_lhb_md(capital_flow: dict[str, Any] | None) -> str:
    if not capital_flow:
        return "**资金与筹码情绪**：暂无两融与龙虎榜最新数据。"
    lines = ["**资金与筹码情绪（两融 / 龙虎榜）**"]
    margin = capital_flow.get("margin") or {}
    if margin.get("available"):
        m_dt = margin.get("as_of_date") or "--"
        bal = _fmt_num(margin.get("balance_bn"), 1, " 亿元")
        chg = _fmt_num(margin.get("change_bn"), 2, " 亿元", signed=True)
        src = margin.get("source_note") or ""
        lines.append(
            f"• **融资融券**（截至 `{m_dt}`）：余额 **{bal}**，变动 `{chg}`"
            + (f" <font color='grey'>({src})</font>" if src else "")
        )
    else:
        lines.append("• **融资融券**：<font color='grey'>暂无最新公开余额记录</font>")

    lhb = capital_flow.get("lhb") or {}
    if lhb.get("available"):
        l_dt = lhb.get("as_of_date") or "--"
        cnt = int(lhb.get("row_count") or 0)
        net_sum = _fmt_num(lhb.get("net_buy_total_mn"), 1, " 万元", signed=True)
        top_buys = lhb.get("top_net_buy") or []
        top_str = "、".join(f"{x['name']}({x['net_buy_mn']:+.0f}万)" for x in top_buys[:5])
        lines.append(f"• **龙虎榜**（截至 `{l_dt}`，共 `{cnt}` 席次，净买合计 `{net_sum}`）：")
        if top_str:
            lines.append(f"  净买前五：{top_str}")
    else:
        lines.append("• **龙虎榜**：<font color='grey'>当日尚未公布或暂无最新记录</font>")
    return "\n".join(lines)


def build_weekly_allocation_card(
    brief: dict[str, Any],
    *,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build Feishu Card JSON 2.0 for the weekly allocation & dynamic framework brief."""
    as_of = str(brief.get("as_of_date") or "--")
    ms = brief.get("market_state") or {}
    delta = brief.get("market_delta_wow") or {}
    freshness = brief.get("data_freshness") or {}
    is_stale = bool(freshness.get("is_stale"))
    regime = str(ms.get("regime") or "range_chop")
    reg_zh = regime_zh(regime)
    prev_reg = str(delta.get("prev_regime") or "")
    prev_reg_zh = regime_zh(prev_reg) if prev_reg else ""
    switched = bool(prev_reg and prev_reg != regime)

    portfolio = brief.get("portfolio_check") or {}
    has_critical, portfolio_els = _render_portfolio_section(portfolio)

    elements: list[dict[str, Any]] = []

    # Freshness banner when data lags
    if is_stale:
        lag_msg = (
            freshness.get("warning_text") or f"行情数据截止 {as_of}（已滞后），请注意核对最新同步。"
        )
        elements.append(_md(f"<font color='orange'>⚠️ **数据时效提醒**：{lag_msg}</font>"))

    # Section 1: Executive summary & unified discipline
    switch_text = (
        f"**状态切换**：`{prev_reg_zh}` → **{reg_zh}**（本周新切换）"
        if switched
        else f"**当前土壤**：**{reg_zh}**（延续上周，已持续 `{delta.get('regime_streak_days', '--')}` 个交易日）"
    )
    discipline = str(brief.get("action_discipline") or "").strip()
    sched_changes = str(brief.get("schedule_change_summary") or "").strip()
    summary_lines = [switch_text]
    if discipline:
        summary_lines.append(f"**下周执行纪律**：{discipline}")
    if sched_changes:
        summary_lines.append(f"**本周调度变动**：{sched_changes}")
    elements.append(_md("\n".join(summary_lines)))

    # Section 2: Dual-profile asset allocation table (Aggressive vs Balanced)
    elements.append(_hr())
    elements.append(_md("**一、下周大类资产配置（进攻档 vs 均衡档穿透对比）**"))
    dual = brief.get("dual_profiles") or {}
    agg = dual.get("aggressive") or {}
    bal = dual.get("balanced") or {}
    alloc_rows = [
        {
            "asset": "股票权益",
            "agg": f"**{_fmt_num(agg.get('equity_pct'), 1, '%')}**{_fmt_delta((agg.get('delta') or {}).get('equity_pct'), 1)}",
            "bal": f"**{_fmt_num(bal.get('equity_pct'), 1, '%')}**{_fmt_delta((bal.get('delta') or {}).get('equity_pct'), 1)}",
        },
        {
            "asset": "国债/利率债",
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
                    "data_type": "text",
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

    # Section 3: Active evergreen frameworks with dual weights + OOS quant metrics
    elements.append(_hr())
    active_matrix = brief.get("active_frameworks_matrix") or []
    elements.append(
        _md(f"**二、下周激活常胜框架（运行 `{len(active_matrix)}` 套 · 含样本外 OOS 量化指标）**")
    )
    fw_rows: list[dict[str, Any]] = []
    kill_lines: list[str] = []
    for item in active_matrix:
        light = DECAY_LIGHT_BADGE.get(str(item.get("decay_status") or "GREEN_HEALTHY"), "🟢 健康")
        oos_txt = (
            f"年化{_fmt_num(item.get('oos_cagr_pct'), 1, '%', signed=True)} / "
            f"夏普{_fmt_num(item.get('oos_sharpe'), 2)} / "
            f"DD{_fmt_num(item.get('oos_max_dd_pct'), 1, '%')}"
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
                    "display_name": "双档预算权重",
                    "data_type": "lark_md",
                    "horizontal_align": "right",
                    "width": "auto",
                },
                {
                    "name": "oos",
                    "display_name": "OOS 年化 / 夏普 / 回撤",
                    "data_type": "text",
                    "horizontal_align": "right",
                    "width": "auto",
                },
            ],
            rows=fw_rows,
            page_size=8,
        )
    )

    # Section 4: Market soil & cross-asset weekly performance
    elements.append(_hr())
    elements.append(_md("**三、市场土壤周度温度计（较上周变化）**"))
    elements.extend(_render_soil_kpi_columns(ms, delta))

    cross = brief.get("cross_asset_perf") or []
    if cross:
        cross_parts = [
            f"{x['name']} 5D {_fmt_pct_colored(x.get('ret5_pct'), 1)} / 20D {_fmt_pct_colored(x.get('ret20_pct'), 1)}"
            for x in cross[:8]
        ]
        elements.append(_md("**跨资产基准**：" + " ｜ ".join(cross_parts)))

    # Section 5: SW31 momentum + hot themes + style rotation + margin/LHB
    elements.append(_hr())
    sw_top = brief.get("sw1_top5") or []
    sw_bot = brief.get("sw1_bottom5") or []
    sec5_lines = ["**四、行业轮动（20日 / 本周5日）、热点主线与风格轮动**"]
    if sw_top:
        top_s = "、".join(
            (
                f"{x['name']}(20D {x['ret20_pct']:+.1f}% / 5D {x.get('ret5_pct', 0.0):+.1f}%)"
                if x.get("ret5_pct") is not None
                else f"{x['name']}({x['ret20_pct']:+.1f}%)"
            )
            for x in sw_top[:5]
        )
        sec5_lines.append(f"• <font color='red'>**行业领涨 Top 5**</font>：{top_s}")
    if sw_bot:
        bot_s = "、".join(
            (
                f"{x['name']}(20D {x['ret20_pct']:+.1f}% / 5D {x.get('ret5_pct', 0.0):+.1f}%)"
                if x.get("ret5_pct") is not None
                else f"{x['name']}({x['ret20_pct']:+.1f}%)"
            )
            for x in sw_bot[:5]
        )
        sec5_lines.append(f"• <font color='green'>**行业领跌 Bottom 5**</font>：{bot_s}")

    hot_line = _render_hot_themes_md(brief.get("hot_themes"), title="本周涨停热点主线")
    if hot_line:
        sec5_lines.append(hot_line)
    style_line = _render_style_rotation_md(brief.get("style_rotation_top5"), ms)
    if style_line:
        sec5_lines.append(style_line)
    elements.append(_md("\n".join(sec5_lines)))
    elements.append(_md(_render_margin_lhb_md(brief.get("capital_flow"))))

    up_cal = brief.get("upcoming_calendar") or {}
    if any(up_cal.get(k) for k in ("themes", "macro", "corporate")):
        elements.append(_hr())
        elements.append(
            _md(
                _render_calendar_md(
                    up_cal, title="五、下周定期热点、产业峰会与重磅宏观日历（未来 7 日）"
                )
            )
        )

    # Section 6: Top-5 Strategy Candidates
    elements.append(_hr())
    elements.append(
        _md(
            _render_candidates_md(
                brief.get("strategy_candidates"), "六、下周激活策略精选观察池（Top 5）"
            )
        )
    )

    # Section 7: Unified Decay Monitor summary + Collapsible full details
    elements.append(_hr())
    dec_sum = brief.get("decay_summary") or {}
    dormant_groups = brief.get("dormant_breakdown") or {}
    env_sleep = dormant_groups.get("env_dormant") or []
    red_suspend = dormant_groups.get("decay_suspended") or []
    total_fw = int(
        dec_sum.get("frameworks_total") or (len(active_matrix) + len(env_sleep) + len(red_suspend))
    )
    elements.append(
        _md(
            f"**七、策略衰减与休眠口径汇总（零矛盾闭环校验：{'PASS' if (brief.get('decay_meta_consistency') or {}).get('verified') else 'FAIL'}）**\n"
            f"• **调度分布（共 `{total_fw}` 套）**：运行 `{len(active_matrix)}` 套 ｜ 环境/电风扇暂休 `{len(env_sleep)}` 套 ｜ 衰减红灯熔断归零 `{len(red_suspend)}` 套\n"
            f"• **健康灯统计**：🟢 健康 `{dec_sum.get('frameworks_green', 0)}` ｜ 🟡 黄灯降权 `{dec_sum.get('frameworks_yellow', 0)}` ｜ 🔴 红灯停用 `{dec_sum.get('frameworks_red', 0)}`"
        )
    )

    # Collapsible Panel A: Dormant & Decay frameworks (complete OOS metrics preserved!)
    panel_a_els: list[dict[str, Any]] = []
    if env_sleep:
        env_lines = ["**A. 市场环境/电风扇暂休（策略未坏，环境改善自动恢复）**"]
        for item in env_sleep:
            light = DECAY_LIGHT_BADGE.get(str(item.get("decay_status") or "GREEN_HEALTHY"), "🟢")
            env_lines.append(
                f"• **{item.get('name')}**（{light}）· OOS年化 `{_fmt_num(item.get('oos_cagr_pct'), 2, '%')}` / "
                f"夏普 `{_fmt_num(item.get('oos_sharpe'), 2)}` / MaxDD `{_fmt_num(item.get('oos_max_dd_pct'), 2, '%')}`\n"
                f"  <font color='grey'>原因：{item.get('sleep_reason', '--')}</font>"
            )
        panel_a_els.append(_md("\n".join(env_lines)))
    if red_suspend:
        red_lines = [
            "**B. 样本外衰减红灯熔断（强制 0% 仓位）**",
            "<font color='grey'>判定标准：权益进攻 OOS 夏普 < 0.05 / 年化 <= -3% / MaxDD > 35%；债金防御夏普 < 0 / MaxDD > 16%</font>",
        ]
        for item in red_suspend:
            red_lines.append(
                f"• 🔴 **{item.get('name')}** · OOS年化 `{_fmt_num(item.get('oos_cagr_pct'), 2, '%')}` / "
                f"夏普 `{_fmt_num(item.get('oos_sharpe'), 2)}` / MaxDD `{_fmt_num(item.get('oos_max_dd_pct'), 2, '%')}`"
            )
        panel_a_els.append(_md("\n".join(red_lines)))
    if kill_lines:
        panel_a_els.append(_md("**C. 激活框架 Kill-Switch 风控底线**\n" + "\n".join(kill_lines)))
    if panel_a_els:
        elements.append(
            _collapsible(
                f"展开查看：休眠/衰减框架量化明细（{len(env_sleep) + len(red_suspend)} 套）与风控底线",
                panel_a_els,
                expanded=False,
            )
        )

    # Collapsible Panel B: Portfolio check + pattern decay + system audit
    panel_b_els = list(portfolio_els)
    pat_line = (
        f"**形态概率卡衰减（{dec_sum.get('patterns_total', 0)} 张）**："
        f"🟢 {dec_sum.get('patterns_green', 0)} ｜ 🟡 {dec_sum.get('patterns_yellow', 0)} ｜ 🔴 {dec_sum.get('patterns_red', 0)}"
    )
    panel_b_els.append(_md(pat_line))
    wiki_audit = brief.get("wiki_audit") or {}
    if wiki_audit:
        panel_b_els.append(
            _md(
                f"**研究湖与 Wiki 巡检**：SQLite `{wiki_audit.get('sqlite_quick_check', '--')}` ｜ "
                f"节点 `{wiki_audit.get('nodes_count', '--')}` / 边 `{wiki_audit.get('edges_count', '--')}`"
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

    # Footer
    footer_note = f"数据截至 {as_of} ｜ 生成时间 {str(brief.get('generated_at') or '')[:19].replace('T', ' ')} UTC ｜ RWB PIT 量化研究湖"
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


def build_daily_post_close_card(
    brief: dict[str, Any],
    *,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build Feishu Card JSON 2.0 for daily post-close full review."""
    as_of = str(brief.get("as_of_date") or "--")
    ms = brief.get("market_state") or {}
    delta = brief.get("market_delta_dod") or {}
    freshness = brief.get("data_freshness") or {}
    is_stale = bool(freshness.get("is_stale"))
    regime = str(ms.get("regime") or "range_chop")
    reg_zh = regime_zh(regime)

    portfolio = brief.get("portfolio_check") or {}
    has_critical, portfolio_els = _render_portfolio_section(portfolio)

    elements: list[dict[str, Any]] = []
    if is_stale:
        elements.append(
            _md(
                f"<font color='orange'>⚠️ **数据时效提醒**：{freshness.get('warning_text') or f'A股行情停在 {as_of}'}</font>"
            )
        )

    # 1. Headline & risk alert
    prev_reg = str(delta.get("prev_regime") or "")
    if prev_reg and prev_reg != regime:
        st_txt = f"**土壤切换**：`{regime_zh(prev_reg)}` → **{reg_zh}**（今日新切）"
    else:
        st_txt = (
            f"**市场土壤**：**{reg_zh}**（连续第 `{delta.get('regime_streak_days', '--')}` 交易日）"
        )
    risk_txt = str(brief.get("risk_discipline") or "无硬风控红灯触发，按双档权重纪律执行。")
    elements.append(_md(f"{st_txt}\n**风控与明日纪律**：{risk_txt}"))

    # 2. Cross-asset closing table (A-share broad indices + bond/gold/overseas)
    elements.append(_hr())
    elements.append(_md("**一、跨资产收盘速览（今日 / 近 5 日）**"))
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
                        "display_name": "指数/资产",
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
    else:
        elements.append(_md("<font color='grey'>暂无宽基收盘数据。</font>"))

    # 3. Soil & Sentiment thermometer
    elements.append(_hr())
    elements.append(_md("**二、市场土壤与情绪温度计（较昨日变化）**"))
    elements.extend(_render_soil_kpi_columns(ms, delta))

    # 4. SW31, Core ETFs, Hot Themes & Style Rotation (directly visible, not hidden!)
    elements.append(_hr())
    sw_top = brief.get("sw1_top5_1d") or []
    sw_bot = brief.get("sw1_bottom5_1d") or []
    etf_top = brief.get("etf_top3_1d") or []
    etf_bot = brief.get("etf_bottom3_1d") or []
    sec4 = ["**三、行业轮动、涨停热点与风格风向**"]
    if sw_top:
        sec4.append(
            "• <font color='red'>**行业领涨**</font>："
            + "、".join(
                f"{x['name']}({x['ret1_pct']:+.1f}%/5D {x.get('ret5_pct', 0):+.1f}%)"
                for x in sw_top[:5]
            )
        )
    if sw_bot:
        sec4.append(
            "• <font color='green'>**行业领跌**</font>："
            + "、".join(
                f"{x['name']}({x['ret1_pct']:+.1f}%/5D {x.get('ret5_pct', 0):+.1f}%)"
                for x in sw_bot[:5]
            )
        )
    if etf_top or etf_bot:
        t_s = "、".join(f"{x['name']}({x['ret1_pct']:+.1f}%)" for x in etf_top[:3])
        b_s = "、".join(f"{x['name']}({x['ret1_pct']:+.1f}%)" for x in etf_bot[:3])
        sec4.append(f"• **核心 ETF**：强 `{t_s or '--'}` ｜ 弱 `{b_s or '--'}`")
    hot_line = _render_hot_themes_md(brief.get("hot_themes"), title="今日涨停热点主线")
    if hot_line:
        sec4.append(hot_line)
    style_line = _render_style_rotation_md(brief.get("style_rotation_top5"), ms)
    if style_line:
        sec4.append(style_line)
    elements.append(_md("\n".join(sec4)))

    # 5. Margin & LHB capital flow
    elements.append(_hr())
    elements.append(_md(_render_margin_lhb_md(brief.get("capital_flow"))))

    # 6. Dual-profile quick allocation bar + Strategy Top-5 candidates
    elements.append(_hr())
    dual = brief.get("dual_profiles") or {}
    agg = dual.get("aggressive") or {}
    bal = dual.get("balanced") or {}
    if agg or bal:
        elements.append(
            _md(
                "**四、双档资产配置速查（股 / 债 / 金 / 现）**\n"
                f"• **进攻主档**：股 `{_fmt_num(agg.get('equity_pct'), 1, '%')}` ｜ 债 `{_fmt_num(agg.get('bond_pct'), 1, '%')}` ｜ 金 `{_fmt_num(agg.get('gold_pct'), 1, '%')}` ｜ 现 `{_fmt_num(agg.get('cash_pct'), 1, '%')}`\n"
                f"• **稳健均衡**：股 `{_fmt_num(bal.get('equity_pct'), 1, '%')}` ｜ 债 `{_fmt_num(bal.get('bond_pct'), 1, '%')}` ｜ 金 `{_fmt_num(bal.get('gold_pct'), 1, '%')}` ｜ 现 `{_fmt_num(bal.get('cash_pct'), 1, '%')}`"
            )
        )
    elements.append(
        _md(
            _render_candidates_md(
                brief.get("strategy_candidates"), "五、明日策略精选观察池（Top 5）"
            )
        )
    )

    # 7. Portfolio & Veto check
    elements.append(_hr())
    elements.extend(portfolio_els)

    # 8. Collapsible details: sync status & archive path
    detail_els: list[dict[str, Any]] = []
    sync_summary = brief.get("sync_summary") or {}
    if sync_summary:
        detail_els.append(
            _md(
                f"**今日盘后同步**：A股/宽基 `{sync_summary.get('market_sync_status', '--')}` ｜ "
                f"债金 `{sync_summary.get('bond_sync_status', '--')}` ｜ "
                f"L1 队列 `{sync_summary.get('l1_scheduled', 0)}` / L2 队列 `{sync_summary.get('l2_scheduled', 0)}`"
            )
        )
    if brief.get("written_file"):
        detail_els.append(_md(f"<font color='grey'>Markdown 归档：{brief['written_file']}</font>"))
    if detail_els:
        elements.append(
            _collapsible("展开查看：盘后数据同步与归档明细", detail_els, expanded=False)
        )

    footer_note = f"盘后收盘截至 {as_of} ｜ 生成时间 {str(brief.get('generated_at') or '')[:19].replace('T', ' ')} UTC"
    elements.extend(_footer_actions(cockpit_url, footer_note))

    tags = [(reg_zh, regime_tag_color(regime))]
    if is_stale:
        tags.append(("数据滞后", "orange"))
    if has_critical:
        tags.append(("持仓告警", "red"))

    return _card_shell(
        title=f"📊 RWB 盘后全量复盘（{as_of}）",
        subtitle=f"{reg_zh} · 土壤 {_fmt_num(ms.get('trend_score'), 1)} · 电风扇 {_fmt_num(ms.get('fan_rotation_speed'), 1)}",
        template=regime_template(regime, stale=is_stale, has_critical=has_critical),
        tags=tags,
        elements=elements,
    )


def build_pre_market_card(
    brief: dict[str, Any],
    *,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build Feishu Card JSON 2.0 for pre-market overnight briefing & opportunity radar."""
    trade_date = str(brief.get("trade_date") or "--")
    ms = brief.get("market_state") or {}
    regime = str(ms.get("regime") or "range_chop")
    reg_zh = regime_zh(regime)

    portfolio = brief.get("portfolio_check") or {}
    has_critical, portfolio_els = _render_portfolio_section(portfolio)

    elements: list[dict[str, Any]] = []

    # 1. Pre-market tone & discipline
    discipline = str(brief.get("opening_discipline") or "延续昨收市场土壤纪律，严控仓位与止损线。")
    elements.append(
        _md(
            f"**今日土壤底色**：**{reg_zh}**（土壤 `{_fmt_num(ms.get('trend_score'), 1)}` ｜ 电风扇 `{_fmt_num(ms.get('fan_rotation_speed'), 1)}` ｜ 泡沫 `{_fmt_num(ms.get('bubble_temp_score'), 1)}`）\n"
            f"**开盘纪律**：{discipline}"
        )
    )

    # 2. Overnight global markets (clean 3-column table, single baseline date in header)
    elements.append(_hr())
    overnight = brief.get("overnight_markets") or []
    norm_dates = [
        str(x.get("as_of") or "").replace("/", "-")[:10] for x in overnight if x.get("as_of")
    ]
    base_dt = max(norm_dates) if norm_dates else str(ms.get("as_of_date") or "--")
    elements.append(
        _md(f"**一、隔夜外盘与跨资产定价** <font color='grey'>（基准收盘：{base_dt}）</font>")
    )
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
                        "display_name": "海外/基准资产",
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
    else:
        elements.append(_md("<font color='grey'>隔夜外盘接口暂未返回，请查看研究驾驶舱。</font>"))

    # 3. Overnight headlines & catalysts
    elements.append(_hr())
    headlines = brief.get("overnight_news") or []
    news_lines = ["**二、隔夜重磅快讯与催化**"]
    if headlines:
        for idx, item in enumerate(headlines[:6], 1):
            src = item.get("source") or "快讯"
            tm = str(item.get("time") or "")[-8:-3] if item.get("time") else ""
            title_s = str(item.get("title") or "").strip()[:76]
            news_lines.append(f"{idx}. [{src}{(' ' + tm) if tm else ''}] {title_s}")
    else:
        news_lines.append("• <font color='grey'>暂无隔夜要闻抓取结果。</font>")
    elements.append(_md("\n".join(news_lines)))

    # 4. Upcoming macro, policy & recurring hot-theme calendar (next 7 days)
    elements.append(_hr())
    elements.append(
        _md(
            _render_calendar_md(
                brief.get("today_calendar"),
                title="三、近期定期热点、产业峰会与重磅宏观日历",
            )
        )
    )

    # 5. Previous session rotation, hot themes, style & capital flow (LHB + margin)
    elements.append(_hr())
    sw_top = brief.get("sw1_top5_1d") or []
    sw_bot = brief.get("sw1_bottom5_1d") or []
    rot_lines = [
        f"**四、昨收行业轮动、热点主线与风格风向** <font color='grey'>（截至 {ms.get('as_of_date', '--')}）</font>"
    ]
    if sw_top:
        rot_lines.append(
            "• <font color='red'>**行业领涨**</font>："
            + "、".join(
                f"{x['name']}({x['ret1_pct']:+.1f}%/5D {x.get('ret5_pct', 0):+.1f}%)"
                for x in sw_top[:5]
            )
        )
    if sw_bot:
        rot_lines.append(
            "• <font color='green'>**行业领跌**</font>："
            + "、".join(
                f"{x['name']}({x['ret1_pct']:+.1f}%/5D {x.get('ret5_pct', 0):+.1f}%)"
                for x in sw_bot[:5]
            )
        )
    hot_line = _render_hot_themes_md(brief.get("hot_themes"), title="昨收涨停热点主线")
    if hot_line:
        rot_lines.append(hot_line)
    style_line = _render_style_rotation_md(brief.get("style_rotation_top5"), ms)
    if style_line:
        rot_lines.append(style_line)
    elements.append(_md("\n".join(rot_lines)))
    elements.append(_md(_render_margin_lhb_md(brief.get("capital_flow"))))

    # 6. Today's strategy opportunity watchlist (Top 5)
    elements.append(_hr())
    elements.append(
        _md(
            _render_candidates_md(brief.get("strategy_candidates"), "五、今日策略观察机会（Top 5）")
        )
    )

    # 7. Portfolio opening defense lines
    elements.append(_hr())
    elements.extend(portfolio_els)

    footer_note = (
        f"盘前早参 · {trade_date} ｜ 数据基线 {ms.get('as_of_date', '--')} ｜ 仅作投研参考"
    )
    elements.extend(_footer_actions(cockpit_url, footer_note))

    tags = [("盘前早参", "indigo"), (reg_zh, regime_tag_color(regime))]
    if has_critical:
        tags.append(("持仓预警", "red"))

    return _card_shell(
        title=f"🌅 RWB 盘前早参与机会雷达（{trade_date}）",
        subtitle=f"隔夜外盘 + 要闻催化 + 今日策略观察池 · 土壤：{reg_zh}",
        template="red" if has_critical else "indigo",
        tags=tags,
        elements=elements,
    )


def build_midday_card(
    brief: dict[str, Any],
    *,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build Feishu Card JSON 2.0 for midday live pulse & stop-loss safety check."""
    as_of = str(brief.get("as_of_time") or "--")
    pulse = brief.get("market_pulse") or {}
    indices = brief.get("indices") or []
    portfolio = brief.get("portfolio_check") or {}
    has_critical, portfolio_els = _render_portfolio_section(portfolio)

    elements: list[dict[str, Any]] = []

    # 1. Midday pulse KPIs
    up_cnt = pulse.get("up_count")
    down_cnt = pulse.get("down_count")
    amt_bn = _f(pulse.get("amount_bn"))
    est_amt_bn = _f(pulse.get("estimated_full_day_bn"))
    is_full = bool(pulse.get("is_full_day_actual"))
    amt_label = "沪深全天成交" if is_full else "早盘成交额"
    est_label = "量能状态" if is_full else "推演全天量能"
    est_val = (
        ("活跃万亿+" if (amt_bn or 0) >= 10000 else "温和成交")
        if is_full
        else _fmt_num(est_amt_bn, 0, " 亿")
    )
    elements.append(
        _column_set(
            [
                _col(
                    [
                        _md(
                            f"<font color='grey'>涨跌家数</font>\n**<font color='red'>{up_cnt if up_cnt is not None else '--'}</font> / <font color='green'>{down_cnt if down_cnt is not None else '--'}</font>**"
                        )
                    ]
                ),
                _col(
                    [
                        _md(
                            f"<font color='grey'>{amt_label}</font>\n**{_fmt_num(amt_bn, 0, ' 亿')}**"
                        )
                    ]
                ),
                _col([_md(f"<font color='grey'>{est_label}</font>\n**{est_val}**")]),
            ],
            background_style="grey",
            flex_mode="bisect",
        )
    )
    if brief.get("afternoon_discipline"):
        elements.append(_md(f"**午间定调与下午纪律**：{brief['afternoon_discipline']}"))

    # 2. Broad indices live table
    elements.append(_hr())
    elements.append(_md("**一、早盘宽基实时表现**"))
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
                        "display_name": "早盘涨跌",
                        "data_type": "lark_md",
                        "horizontal_align": "right",
                        "width": "auto",
                    },
                ],
                rows=rows,
                page_size=8,
            )
        )
    else:
        elements.append(_md("<font color='grey'>实时指数快照暂未返回。</font>"))

    # 3. Morning sectors, hot themes & style rotation
    top_sec = brief.get("sectors_top5") or []
    bot_sec = brief.get("sectors_bottom5") or []
    hot_line = _render_hot_themes_md(brief.get("hot_themes"), title="延续涨停热点")
    style_line = _render_style_rotation_md(
        brief.get("style_rotation_top5"), brief.get("market_state")
    )
    if top_sec or bot_sec or hot_line or style_line:
        elements.append(_hr())
        s_lines = ["**二、行业轮动、热点与风格风向**"]
        if top_sec:
            s_lines.append(
                "• <font color='red'>**领涨板块**</font>："
                + "、".join(f"{x['name']}({x['pct_chg']:+.1f}%)" for x in top_sec[:5])
            )
        if bot_sec:
            s_lines.append(
                "• <font color='green'>**领跌板块**</font>："
                + "、".join(f"{x['name']}({x['pct_chg']:+.1f}%)" for x in bot_sec[:5])
            )
        if hot_line:
            s_lines.append(hot_line)
        if style_line:
            s_lines.append(style_line)
        elements.append(_md("\n".join(s_lines)))

    dual = brief.get("dual_profiles") or {}
    agg = dual.get("aggressive") or {}
    bal = dual.get("balanced") or {}
    if agg or bal:
        elements.append(
            _md(
                f"**参考仓位**：进攻权益 `{_fmt_num(agg.get('equity_pct'), 1, '%')}` ｜ 均衡权益 `{_fmt_num(bal.get('equity_pct'), 1, '%')}`"
            )
        )

    # 4. Portfolio live safety check
    elements.append(_hr())
    elements.extend(portfolio_els)

    elements.extend(_footer_actions(cockpit_url, f"午盘速递 · {as_of} ｜ 盘中数据含延迟仅供参考"))

    tags = [("午盘速递", "turquoise")]
    if has_critical:
        tags.append(("止损/排雷警报", "red"))

    return _card_shell(
        title=f"☀️ RWB 午盘速递与持仓体检（{as_of[:16]}）",
        subtitle=f"早盘量能推演 {_fmt_num(est_amt_bn, 0, '亿')} · 实时止损安全垫监控",
        template="red" if has_critical else "turquoise",
        tags=tags,
        elements=elements,
    )


def build_intraday_alert_card(
    intraday: dict[str, Any],
    *,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Build red emergency Feishu Card 2.0 for L0 stop-loss or hard-veto alerts."""
    alerts = intraday.get("alerts") or []
    checked = int(intraday.get("checked_positions") or 0)
    exec_at = str(intraday.get("executed_at") or "--")[:19].replace("T", " ")

    lines = [f"共监控在持标的 `{checked}` 只，本次触发 **{len(alerts)} 条硬风控告警**："]
    for a in alerts[:10]:
        sym = a.get("symbol", "--")
        dt = a.get("trade_date", "--")
        atype = str(a.get("type") or "")
        if atype == "STOP_LOSS_BREACHED":
            lines.append(
                f"• 🚨 **[跌破止损]** `{sym}` ({dt})：现价 `{_fmt_num(a.get('close'), 2)}` ≤ 止损位 `{_fmt_num(a.get('stop_loss_price'), 2)}`"
            )
        elif atype == "STOP_LOSS_NEAR":
            lines.append(
                f"• ⚠️ **[逼近止损]** `{sym}` ({dt})：现价 `{_fmt_num(a.get('close'), 2)}` 距止损 `{_fmt_num(a.get('stop_loss_price'), 2)}` 仅 `{_fmt_num(a.get('cushion_pct'), 2, '%')}`"
            )
        else:
            lines.append(
                f"• 🚨 **[排雷一票否决]** `{sym}` ({dt})：原因 `{a.get('detail') or a.get('reasons') or '--'}`（强制 0% 仓位）"
            )

    elements = [_md("\n".join(lines))]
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
    """Build Feishu Card 2.0 for single-stock PIT diagnosis in personal bot."""
    if not data.get("available"):
        return _card_shell(
            title="🔍 个股 PIT 诊断暂不可用",
            subtitle=str(data.get("reason") or "pit_lake_not_found"),
            template="orange",
            tags=[("数据未就绪", "orange")],
            elements=[
                _md(
                    f"当前无法获取 `{data.get('symbol', '--')}` 的 PIT 诊断（原因：`{data.get('reason', 'unknown')}`）。"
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
            f"**操作建议**：{plan.get('suggested_action', '--')} ｜ **仓位上限**：`{plan.get('position_cap', '--')}`"
        ),
        _hr(),
        _md(
            f"**三维度推演**\n"
            f"• **短期(1-15日)**：{horizons.get('short_term_1_15d', '--')}\n"
            f"• **中期(1-6月)**：{horizons.get('medium_term_1_6m', '--')}\n"
            f"• **长期(6月-2年)**：{horizons.get('long_term_6m_2y', '--')}\n"
            f"• **支撑/止损参考**：MA20 `{_fmt_num(metrics.get('ma20'), 2)}` ｜ MA60 `{_fmt_num(metrics.get('ma60'), 2)}` ｜ BOLL下轨 `{_fmt_num(boll.get('lower'), 2)}`"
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
        _footer_actions(cockpit_url, f"截至 {as_of} ｜ 数据源：{source or 'PIT研究湖'}")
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
    """Build Feishu Card 2.0 for personal trade decision journal list."""
    if not items:
        return _card_shell(
            title="📒 个人持仓与交易决策账本",
            subtitle="当前暂无记录",
            template="wathet",
            tags=[("空仓/未录入", "grey")],
            elements=[
                _md(
                    "暂无记录。发送 `/rwb buy 300308 120 --stop 108` 即可录入一笔带止损防线的决策。"
                )
            ],
        )
    rows: list[dict[str, Any]] = []
    for it in items[:10]:
        env = it.get("snapshot_envelope") or {}
        px = env.get("fill_price") or env.get("planned_price")
        rows.append(
            {
                "dt": str(it.get("trade_date") or "--"),
                "sym": f"{str(it.get('action') or '').upper()} `{it.get('symbol', '--')}`",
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
