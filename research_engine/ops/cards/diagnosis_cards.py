"""Stock, index, and sector PIT diagnosis Feishu card builders."""

from __future__ import annotations

import re
from typing import Any

from research_engine.ops.cards.blocks import (
    _render_degraded_banner,
)
from research_engine.ops.cards.charts import (
    _render_price_trend_60d_chart,
    _render_stock_7dim_radar_chart,
    _render_watchlist_quick_actions,
)
from research_engine.ops.cards.primitives import (
    CARD_THEME,
    DEFAULT_COCKPIT_URL,
    _button,
    _card_shell,
    _col,
    _collapsible,
    _column_set,
    _diagnosis_score_template,
    _f,
    _fmt_bp_colored,
    _fmt_num,
    _fmt_pct_colored,
    _footer_actions,
    _hr,
    _insight_md,
    _kpi_hero,
    _md,
    _sanitize_text,
    _section_title,
    _sector_diagnosis_score,
    _table,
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
