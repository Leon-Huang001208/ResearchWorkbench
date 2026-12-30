"""Reusable visual section blocks shared across Feishu executive cards."""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from research_engine.ops.cards.primitives import (
    REGIME_META,
    SENTIMENT_ZH,
    _analyze_capital_flow,
    _bubble_band,
    _col,
    _column_set,
    _crowd_badge,
    _f,
    _fan_band,
    _fmt_delta,
    _fmt_num,
    _fmt_pct_colored,
    _fmt_wan_smart,
    _fmt_yi_smart,
    _hr,
    _insight_md,
    _kpi_hero,
    _limit_heat_band,
    _md,
    _sanitize_text,
    _soil_band,
    _style_rating,
    _table,
    regime_zh,
)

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
