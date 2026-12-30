"""Portfolio journal, intraday alert, watchlist radar, mandate, intake, hub, and trade receipt card builders."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any

from research_engine.ops.cards.blocks import (
    _render_degraded_banner,
    _round_alloc_to_100,
)
from research_engine.ops.cards.charts import (
    _render_watchlist_quick_actions,
)
from research_engine.ops.cards.diagnosis_cards import (
    _clean_stock_copy,
)
from research_engine.ops.cards.primitives import (
    _MANDATE_SHORT_ZH,
    DEFAULT_COCKPIT_URL,
    DEFAULT_WATCHLIST_QUICK_ADD_ITEMS,
    _button,
    _button_rows,
    _card_shell,
    _col,
    _collapsible,
    _column_set,
    _f,
    _fmt_bp_colored,
    _fmt_num,
    _fmt_pct_colored,
    _footer_actions,
    _hr,
    _insight_md,
    _kpi_hero,
    _md,
    _section_title,
    _table,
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
