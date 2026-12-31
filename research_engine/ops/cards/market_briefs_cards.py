"""Pre-market, midday, post-close, and weekly allocation Feishu card builders."""

from __future__ import annotations

from datetime import date
from typing import Any

from research_engine.ops.cards.blocks import (
    _analyze_active_frameworks,
    _analyze_sector_rotation_20d,
    _analyze_seven_mandates,
    _humanize_kill_switch,
    _humanize_sleep_reason,
    _render_bottom_portfolio_panel,
    _render_calendar_columns,
    _render_candidates_table,
    _render_capital_flow_blocks,
    _render_degraded_banner,
    _render_executive_box,
    _render_hot_themes_table,
    _render_portfolio_compact_or_alert,
    _render_sector_dual_columns,
    _render_soil_kpi_columns,
    _render_style_rotation_block,
    _render_weekly_executive_box,
    _round_alloc_to_100,
    _short_fw_display_name,
)
from research_engine.ops.cards.charts import (
    _render_soil_trend_chart,
    _render_watchlist_quick_actions,
)
from research_engine.ops.cards.primitives import (
    _MANDATE_SHORT_ZH,
    DECAY_LIGHT_BADGE,
    DEFAULT_COCKPIT_URL,
    _analyze_broad_indices,
    _analyze_hot_themes,
    _analyze_overnight_markets,
    _analyze_sector_rotation,
    _analyze_strategy_candidates,
    _button,
    _button_rows,
    _card_shell,
    _col,
    _collapsible,
    _column_set,
    _f,
    _fan_band,
    _fmt_bp_colored,
    _fmt_delta,
    _fmt_num,
    _fmt_pct_colored,
    _fmt_yi_smart,
    _footer_actions,
    _hr,
    _insight_md,
    _kpi_hero,
    _limit_heat_band,
    _md,
    _section_title,
    _soil_band,
    _table,
    _turnover_band,
    regime_tag_color,
    regime_zh,
)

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
