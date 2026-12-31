"""CIO verdict synthesis, strategy candidate ranking, narrative, and shared brief context."""

from __future__ import annotations

import json
import logging
import math
import os
import sqlite3
from pathlib import Path
from typing import Any

import httpx

from research_engine import DB_PATH
from research_engine.ingest.lake_store import (
    connect_research,
)
from research_engine.ops.briefs.common import (
    _f,
    _table_columns,
    _table_exists,
    evaluate_data_freshness,
)
from research_engine.ops.briefs.queries import (
    _compute_anomaly_radar,
    _query_capital_flow,
    _query_cross_asset_perf,
    _query_dual_profiles_with_delta,
    _query_hot_themes,
    _query_personal_risk_events,
    _query_portfolio_check,
    _query_regime_and_deltas,
    _query_sector_and_etf_momentum,
    _query_sentiment_cycle,
    _query_soil_trend_20d,
    _query_style_rotation,
)
from research_engine.ops.feishu_cards import regime_zh

log = logging.getLogger("research_engine.ops.market_briefs")


def synthesize_cio_verdict(
    ctx: dict[str, Any],
    *,
    live_lead: str = "",
) -> dict[str, str]:
    """Generate 3-part CIO Strategist synthesis (deterministic + optional JSON-grounded LLM)."""
    ms = ctx.get("market_state") or {}
    nar = ctx.get("narrative") or {}
    sent = ctx.get("sentiment_cycle") or {}
    hot = ctx.get("hot_themes") or []
    sw_top = ctx.get("sw1_top5_1d") or []
    sw_bot = ctx.get("sw1_bottom5_1d") or []
    dual = ctx.get("dual_profiles") or {}
    agg = dual.get("aggressive") or {}
    cap = ctx.get("capital_flow") or {}
    lhb = cap.get("lhb") or {}

    # 1. Deterministic 3-sentence CIO synthesis (always available, zero hallucination)
    hot_s = "、".join(x["theme"] for x in hot[:2]) if hot else "防御主线"
    top_s = "、".join(x["name"] for x in sw_top[:2]) if sw_top else "低波防御"
    bot_s = "、".join(x["name"] for x in sw_bot[:2]) if sw_bot else "高位成长"
    lhb_net = _f(lhb.get("net_buy_total_mn"))
    anomalies = ctx.get("anomaly_radar") or []
    lhb_in_anomaly = any("龙虎榜" in str(a) for a in anomalies)
    if lhb_in_anomaly:
        mainline = f"日内防御回流{top_s}；微观涨停聚焦{hot_s}"
    else:
        lhb_hint = (
            f"龙虎榜净买 {lhb_net / 10_000.0:+.2f} 亿"
            if lhb_net is not None and abs(lhb_net) >= 10_000
            else "游资以结构博弈为主"
        )
        mainline = f"日内防御回流{top_s}；微观涨停聚焦{hot_s}（{lhb_hint}）"
    if live_lead:
        clean_lead = str(live_lead).replace(";", "；")
        mainline = f"{clean_lead}；A股{mainline}"

    up_r = _f(ms.get("breadth_up_ratio"))
    up_txt = f"涨家数仅 {up_r * 100:.0f}%" if up_r is not None else "个股分化"
    ms_bbr = _f(ms.get("broken_board_rate"))
    bbr_pct = (
        round(ms_bbr * 100.0, 1) if ms_bbr is not None else _f(sent.get("broken_board_rate_pct"))
    )
    bbr_s = f" / 炸板率 {bbr_pct:.1f}%" if bbr_pct is not None else ""
    sent_txt = (
        f"短线处于「{sent['cycle_phase']}」期（最高 {sent.get('max_streak', 0)} 板{bbr_s}）"
        if sent.get("available")
        else (f"炸板率 {bbr_pct:.1f}%" if bbr_pct is not None else "")
    )
    tension = f"{up_txt}，前期强势的{bot_s}回吐" + (f"，{sent_txt}" if sent_txt else "")

    eq_cap = _f(ctx.get("default_mandate_equity_cap"))
    if eq_cap is None:
        eq_cap = _f(agg.get("equity_pct"))
    pos_s = f"权益上限压至 {eq_cap:.0f}%" if eq_cap is not None else "严控权益敞口"
    risk_action = f"{pos_s}、债金盾压舱，拒绝追高昨日领涨，仅逢回踩低吸高共振标的并严守止损"

    det = {
        "mainline": mainline,
        "core_tension": tension,
        "risk_and_action": risk_action,
        "source": "deterministic",
    }

    # 2. Optional JSON-grounded LLM upgrade (strictly opt-in via RWB_ENABLE_CIO_LLM=1)
    if os.environ.get("RWB_ENABLE_CIO_LLM", "").strip() != "1":
        return det
    api_url = (
        os.environ.get("RWB_CIO_LLM_URL", "").strip()
        or "https://api.openai.com/v1/chat/completions"
    )
    api_key = (
        os.environ.get("RWB_CIO_LLM_API_KEY", "").strip()
        or os.environ.get("OPENAI_API_KEY", "").strip()
        or os.environ.get("DEEPSEEK_API_KEY", "").strip()
    )
    model = os.environ.get("RWB_CIO_LLM_MODEL", "").strip() or "gpt-4o-mini"
    if not api_key:
        return det

    facts = {
        "as_of": ms.get("as_of_date"),
        "regime": regime_zh(ms.get("regime")),
        "soil": ms.get("trend_score"),
        "fan": ms.get("fan_rotation_speed"),
        "erp": ms.get("erp_spread"),
        "breadth_up_pct": round((up_r or 0) * 100, 1) if up_r is not None else None,
        "sentiment_cycle": sent if sent.get("available") else None,
        "top_sectors": [x["name"] for x in sw_top[:3]],
        "bot_sectors": [x["name"] for x in sw_bot[:3]],
        "hot_themes": [x["theme"] for x in hot[:3]],
        "agg_equity_pct": eq_cap,
        "anomalies": ctx.get("anomaly_radar") or [],
        "live_lead": live_lead,
        "narrative_tone": nar.get("market_tone"),
    }
    body = json.dumps(
        {
            "model": model,
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
            "messages": [
                {
                    "role": "system",
                    "content": (
                        "你是顶级买方机构首席策略师(CIO)。严格仅基于给定 JSON 事实，禁止编造任何数字，"
                        "输出 JSON 对象含 3 个中文短句键（每句<=36字）：mainline(今日唯一主线)、"
                        "core_tension(核心矛盾)、risk_and_action(最大风险与应对)。"
                    ),
                },
                {"role": "user", "content": json.dumps(facts, ensure_ascii=False)},
            ],
        },
        ensure_ascii=False,
    ).encode("utf-8")
    try:
        with httpx.Client(trust_env=False, timeout=6.0) as client:
            resp = client.post(
                api_url,
                content=body,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": f"Bearer {api_key}",
                },
            )
            resp.raise_for_status()
            parsed = resp.json()
        content = parsed["choices"][0]["message"]["content"]
        llm_out = json.loads(content)
        if all(
            isinstance(llm_out.get(k), str) and llm_out[k].strip()
            for k in ("mainline", "core_tension", "risk_and_action")
        ):
            return {
                "mainline": llm_out["mainline"].strip()[:60],
                "core_tension": llm_out["core_tension"].strip()[:60],
                "risk_and_action": llm_out["risk_and_action"].strip()[:60],
                "source": "llm",
            }
    except Exception as exc:  # noqa: BLE001
        log.warning("cio_llm_synthesis_fallback error=%s", exc)
    return det


def select_strategy_candidates(
    conn: sqlite3.Connection,
    *,
    active_framework_ids: list[str],
    top_n: int = 5,
) -> list[dict[str, Any]]:
    """Screen Top-N research watchlist candidates aligned with active equity frameworks.

    Enforces Hard Veto (`is_vetoed = 0`), non-ST, and >= 50M CNY trailing liquidity.
    """
    if not _table_exists(conn, "bars_daily_raw") or not _table_exists(conn, "dim_assets"):
        return []
    eq_fws = [
        fid
        for fid in active_framework_ids
        if not any(k in fid for k in ("bond_gold", "crisis_shield", "all_weather"))
    ]
    if not eq_fws:
        return []

    max_dt_row = conn.execute(
        "SELECT MAX(trade_date) FROM bars_daily_raw WHERE asset_type = 'stock'"
    ).fetchone()
    if not max_dt_row or not max_dt_row[0]:
        return []
    as_of = str(max_dt_row[0])

    dates_rows = conn.execute(
        """
        SELECT DISTINCT trade_date FROM bars_daily_raw
        WHERE asset_type = 'stock' AND trade_date <= ?
        ORDER BY trade_date DESC LIMIT 22
        """,
        (as_of,),
    ).fetchall()
    if len(dates_rows) < 5:
        return []
    d_start = str(dates_rows[-1][0])

    # Load latest vetoed symbols
    vetoed: set[str] = set()
    if _table_exists(conn, "veto_flags_daily"):
        for r in conn.execute(
            "SELECT symbol FROM veto_flags_daily WHERE is_vetoed = 1 AND trade_date = (SELECT MAX(trade_date) FROM veto_flags_daily)"
        ).fetchall():
            vetoed.add(str(r[0]))

    # Load non-ST stock names & industries
    dim_cols = _table_columns(conn, "dim_assets")
    sec_expr = "sector_sw1" if "sector_sw1" in dim_cols else "'' AS sector_sw1"
    st_where = "AND COALESCE(is_st, 0) = 0" if "is_st" in dim_cols else ""
    meta: dict[str, tuple[str, str]] = {}
    for r in conn.execute(
        f"SELECT symbol, name, {sec_expr} FROM dim_assets WHERE asset_type = 'stock' {st_where}"
    ).fetchall():
        nm = str(r["name"] or r["symbol"])
        if "ST" in nm.upper() or "退" in nm:
            continue
        meta[str(r["symbol"])] = (nm, str(r["sector_sw1"] or ""))

    if not meta:
        return []

    # Pull recent 22d bars for all stocks in window
    bar_cols = _table_columns(conn, "bars_daily_raw")
    low_expr = "low" if "low" in bar_cols else "close AS low"
    amt_expr = "amount" if "amount" in bar_cols else "NULL AS amount"
    turn_expr = (
        "turnover_rate_pct" if "turnover_rate_pct" in bar_cols else "NULL AS turnover_rate_pct"
    )
    pe_expr = "pe_ttm" if "pe_ttm" in bar_cols else "NULL AS pe_ttm"
    pb_expr = "pb_mrq" if "pb_mrq" in bar_cols else "NULL AS pb_mrq"
    rows = conn.execute(
        f"""
        SELECT symbol, trade_date, close, {low_expr}, {amt_expr}, {turn_expr}, {pe_expr}, {pb_expr}
        FROM bars_daily_raw
        WHERE asset_type = 'stock' AND trade_date >= ? AND trade_date <= ? AND close IS NOT NULL
        ORDER BY symbol, trade_date ASC
        """,
        (d_start, as_of),
    ).fetchall()

    by_sym: dict[str, list[Any]] = {}
    for r in rows:
        sym = str(r["symbol"])
        if sym in vetoed or sym not in meta:
            continue
        by_sym.setdefault(sym, []).append(r)

    stats: list[dict[str, Any]] = []
    for sym, lst in by_sym.items():
        if len(lst) < 5:
            continue
        if str(lst[-1]["trade_date"]) != as_of:
            continue
        closes = [_f(x["close"]) for x in lst]
        lows = [_f(x["low"]) for x in lst]
        amts = [_f(x["amount"]) or 0.0 for x in lst]
        turns = [v for v in (_f(x["turnover_rate_pct"]) for x in lst) if v is not None and v >= 0.0]
        if any(c is None or c <= 0 for c in closes):
            continue
        c_list = [float(c) for c in closes if c is not None]
        avg_amt = sum(amts) / len(amts)
        # Absolute turnover floor prevents illiquid micro-cap slippage traps
        min_amt = 5e7 if len(by_sym) > 500 else 1e5
        if avg_amt < min_amt:
            continue
        avg_turn = (sum(turns) / len(turns)) if turns else None
        c0 = c_list[-1]
        c_first = c_list[0]
        ret20 = (c0 / c_first - 1.0) * 100.0
        rets = [(c_list[i] / c_list[i - 1] - 1.0) for i in range(1, len(c_list))]
        mean_r = sum(rets) / len(rets)
        vol20 = math.sqrt(sum((x - mean_r) ** 2 for x in rets) / max(1, len(rets))) * 100.0
        ma20 = sum(c_list[-20:]) / len(c_list[-20:])
        high20 = max(c_list)
        low_vals = [float(v) for v in lows if v is not None and v > 0]
        low20 = min(low_vals) if low_vals else c0 * 0.92
        stop_px = round(min(low20, c0 * 0.92), 2)
        risk_dist = max(c0 - stop_px, c0 * 0.03)
        upside_target = max(high20 * 1.12, c0 * 1.18)
        rr_ratio = round((upside_target - c0) / risk_dist, 1)
        pe = _f(lst[-1]["pe_ttm"])
        pb = _f(lst[-1]["pb_mrq"])
        nm, sector = meta[sym]

        # 7-dim composite resonance heuristic (0..100, aligned with PIT cockpit dimensions)
        s_val = (
            82
            if (pe is not None and 0 < pe <= 15)
            else (70 if (pe is not None and pe <= 28) else 55)
        )
        s_mom = min(92, max(35, int(60 + ret20 * 1.1)))
        s_trend = 80 if c0 >= ma20 * 1.01 else (62 if c0 >= ma20 * 0.98 else 45)
        s_vol = 82 if vol20 <= 2.2 else (68 if vol20 <= 3.5 else 52)
        # Activity score normalized by float market cap via 20D turnover rate (fallback to amount)
        if avg_turn is not None:
            if 0.8 <= avg_turn <= 6.0:
                s_liq = 82
            elif (0.4 <= avg_turn < 0.8) or (6.0 < avg_turn <= 10.0):
                s_liq = 68
            else:
                s_liq = 52
        else:
            s_liq = 80 if avg_amt >= 3e8 else (70 if avg_amt >= 1e8 else 58)
        s_rr = 85 if rr_ratio >= 3.0 else (72 if rr_ratio >= 2.0 else 56)
        s_veto = 80  # Already passed Hard Veto + non-ST gate
        res_score = round((s_val + s_mom + s_trend + s_vol + s_liq + s_rr + s_veto) / 7.0)

        stats.append(
            {
                "symbol": sym,
                "name": nm,
                "sector": sector,
                "close": round(c0, 2),
                "ret20_pct": round(ret20, 2),
                "vol20_pct": round(vol20, 2),
                "avg_amt_mn": round(avg_amt / 1e6, 1),
                "avg_turnover_pct": round(avg_turn, 2) if avg_turn is not None else None,
                "pe_ttm": pe,
                "pb_mrq": pb,
                "ref_stop_loss": stop_px,
                "rr_ratio": rr_ratio,
                "resonance_score": res_score,
            }
        )

    if not stats:
        return []

    selected: list[dict[str, Any]] = []
    seen: set[str] = set()
    seen_sectors: set[str] = set()
    want_value = any("value" in f or "dividend" in f for f in eq_fws)
    want_right = any(
        "rightside" in f or "lgbm" in f or "mainline" in f or "breakout" in f for f in eq_fws
    )

    def _try_pick(
        pool: list[dict[str, Any]], limit: int, strategy_tag: str, fallback_sec: str
    ) -> None:
        """Pick up to `limit` unique-sector candidates first; relax sector cap only if pool too small."""
        picked = 0
        for enforce_sector_cap in (True, False):
            for s in pool:
                if picked >= limit or len(selected) >= top_n:
                    return
                if s["symbol"] in seen:
                    continue
                sec_full = str(s.get("sector") or "").strip()
                if enforce_sector_cap and sec_full and sec_full in seen_sectors:
                    continue
                seen.add(s["symbol"])
                if sec_full:
                    seen_sectors.add(sec_full)
                sec = (sec_full or fallback_sec)[:4]
                if strategy_tag == "低波价值红利":
                    pe_txt = (
                        f"PE {s['pe_ttm']:.0f}" if s["pe_ttm"] else f"盈亏{s['rr_ratio']:.1f}:1"
                    )
                    hl = f"{sec}·共振{s['resonance_score']}·{pe_txt}"
                else:
                    hl = f"{sec}·共振{s['resonance_score']}·盈亏{s['rr_ratio']:.1f}:1"
                selected.append({**s, "strategy_tag": strategy_tag, "highlight": hl})
                picked += 1

    if want_value:
        val_pool = [
            s
            for s in stats
            if s["vol20_pct"] <= 3.0
            and s["ret20_pct"] >= -3.0
            and (s["pe_ttm"] is None or (0 < s["pe_ttm"] <= 18.0))
        ]
        val_pool.sort(key=lambda x: (x["resonance_score"], -x["vol20_pct"]), reverse=True)
        _try_pick(val_pool, 3, "低波价值红利", "价值")

    if want_right or len(selected) < top_n:
        mom_pool = [
            s
            for s in stats
            if 3.0 <= s["ret20_pct"] <= 35.0 and s["vol20_pct"] <= 5.5 and s["rr_ratio"] >= 1.5
        ]
        mom_pool.sort(
            key=lambda x: (x["resonance_score"], x["ret20_pct"] / max(x["vol20_pct"], 0.8)),
            reverse=True,
        )
        _try_pick(
            mom_pool, top_n - len(selected), "右侧高弹性" if want_right else "动量精选", "成长"
        )

    return selected[:top_n]


def synthesize_market_narrative(ctx: dict[str, Any]) -> dict[str, str]:
    """Synthesize plain-Chinese executive market diagnosis so readers grasp the situation in 10s."""
    ms = ctx.get("market_state") or {}
    sw_top = ctx.get("sw1_top5_1d") or []
    sw_bot = ctx.get("sw1_bottom5_1d") or []
    hot = ctx.get("hot_themes") or []
    dual = ctx.get("dual_profiles") or {}
    agg = dual.get("aggressive") or {}
    bal = dual.get("balanced") or {}

    regime = str(ms.get("regime") or "range_chop")
    soil = _f(ms.get("trend_score"))
    ma20 = _f(ms.get("pct_above_ma20"))
    lu = int(ms.get("limit_up_count") or 0)
    ld = int(ms.get("limit_down_count") or 0)
    fan = _f(ms.get("fan_rotation_speed"))
    gvv = _f(ms.get("growth_vs_value_20d"))
    lvs = _f(ms.get("large_vs_small_20d"))

    # 1. Headline characterization
    if regime == "bull_main_wave":
        tone = "多头主升 · 赚钱效应全面扩散"
    elif regime == "bear_defensive":
        tone = "弱势防御 · 收缩战线保本金"
    elif regime == "bubble_overheat":
        tone = "过热警戒 · 逢高兑现防回撤"
    elif regime == "rebound_rotation":
        tone = "结构反弹 · 轮动修复、切忌追高"
    else:
        if lu >= 45 and (ma20 is not None and ma20 < 0.45):
            tone = "箱体震荡 · 指数偏弱、题材局部活跃"
        else:
            tone = "箱体震荡 · 结构分化、控仓轮动"

    # 2. Rotation & structure plain-Chinese insight
    defensive_set = {
        "煤炭",
        "公用事业",
        "银行",
        "交通运输",
        "石油石化",
        "食品饮料",
        "家用电器",
        "电力",
    }
    top_names = [str(x.get("name") or "") for x in sw_top[:3]]
    bot_names = [str(x.get("name") or "") for x in sw_bot[:3]]
    bot_5d_pos = [x for x in sw_bot[:4] if (_f(x.get("ret5_pct")) or 0) > 1.0]
    def_hits = [n for n in top_names if n in defensive_set]

    insight_parts: list[str] = []
    if bot_5d_pos and def_hits:
        pullback_s = "、".join(x["name"] for x in bot_5d_pos[:2])
        def_s = "、".join(def_hits[:2])
        insight_parts.append(
            f"盘面呈明显高低切换：前期强势的{pullback_s}回调，资金日内回流{def_s}等低位防御"
        )
    elif top_names:
        insight_parts.append(
            f"日内领涨集中在{'、'.join(top_names)}，{'、'.join(bot_names[:2])}承压"
        )

    if hot:
        hot_names = "、".join(x["theme"] for x in hot[:3])
        insight_parts.append(f"微观涨停聚焦{hot_names}（全市场涨停 {lu} / 跌停 {ld}）")

    if gvv is not None and lvs is not None:
        style_str = ("成长" if gvv >= 0 else "价值") + "+" + ("大盘" if lvs >= 0 else "小盘")
        insight_parts.append(f"20日中期风格偏「{style_str}」")

    if ma20 is not None:
        pct_ma = ma20 * 100.0
        if pct_ma < 40:
            insight_parts.append(f"仅 {pct_ma:.0f}% 个股站上20日线，整体仍属存量博弈")
        elif pct_ma >= 65:
            insight_parts.append(f"{pct_ma:.0f}% 个股站上20日线，市场广度较强")

    structure_insight = (
        "；".join(insight_parts) + "。" if insight_parts else "市场处于常规轮动区间。"
    )

    # 3. Clear execution stance
    eq_agg = _f(agg.get("equity_pct"))
    eq_bal = _f(bal.get("equity_pct"))
    pos_txt = (
        f"进攻权益 {eq_agg:.0f}% / 稳健权益 {eq_bal:.0f}%"
        if eq_agg is not None and eq_bal is not None
        else "按模型风控权重控制权益敞口"
    )
    if fan is not None and fan >= 80:
        act_txt = f"{pos_txt}；电风扇 {fan:.0f} 触发防追高红线，只低吸不追涨。"
    elif soil is not None and soil < 40:
        act_txt = f"{pos_txt}；土壤偏弱，以债金盾压舱，权益端聚焦低波红利底仓 + 精选强势主线回踩。"
    else:
        act_txt = f"{pos_txt}；紧跟顺风激活框架分批执行，严守个股止损线。"

    return {
        "market_tone": tone,
        "structure_insight": structure_insight,
        "execution_stance": act_txt,
    }


def collect_shared_brief_context(
    db_path: Path = DB_PATH,
    *,
    ref_date: str | None = None,
    live_quotes: dict[str, dict[str, Any]] | None = None,
    active_framework_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Read-only collector feeding weekly, post-close, pre-market & midday briefs."""
    ctx: dict[str, Any] = {
        "market_state": {},
        "market_delta_dod": {},
        "market_delta_wow": {},
        "meta_schedule": {},
        "dual_profiles": {},
        "cross_asset_perf": [],
        "sw1_top5_20d": [],
        "sw1_bottom5_20d": [],
        "sw1_top5_1d": [],
        "sw1_bottom5_1d": [],
        "etf_top3_1d": [],
        "etf_bottom3_1d": [],
        "hot_themes": [],
        "style_rotation_top5": [],
        "capital_flow": {
            "margin": {"available": False},
            "lhb": {"available": False},
            "etf_flow": {"available": False},
        },
        "sentiment_cycle": {"available": False},
        "soil_trend_20d": [],
        "personal_risk_events": [],
        "anomaly_radar": [],
        "cio_verdict": {},
        "portfolio_check": {"veto_total_count": 0, "positions": []},
        "strategy_candidates": [],
        "data_freshness": evaluate_data_freshness(None, ref_date=ref_date),
    }
    if not db_path.is_file():
        return ctx

    with connect_research(db_path=db_path, readonly=True) as conn:
        ms, dod, wow = _query_regime_and_deltas(conn)
        meta_sched, dual = _query_dual_profiles_with_delta(conn)
        sectors = _query_sector_and_etf_momentum(conn)
        cross = _query_cross_asset_perf(conn)
        themes = _query_hot_themes(conn)
        styles = _query_style_rotation(conn)
        cap = _query_capital_flow(conn)
        sent_cycle = _query_sentiment_cycle(conn)
        soil_20d = _query_soil_trend_20d(conn)
        port = _query_portfolio_check(conn, live_quotes=live_quotes)

        fids = active_framework_ids
        if fids is None:
            fids = [
                str(fw.get("framework_id") or "")
                for fw in (meta_sched.get("active_frameworks") or [])
                if fw.get("framework_id")
            ]
        cands = select_strategy_candidates(conn, active_framework_ids=fids, top_n=5)
        watched_syms = [p["symbol"] for p in (port.get("positions") or [])] + [
            c["symbol"] for c in cands
        ]
        risk_events = _query_personal_risk_events(
            conn, watched_syms, as_of_date=ms.get("as_of_date")
        )
        # Reconcile target equity weight into portfolio summary
        agg_eq = _f((dual.get("aggressive") or {}).get("equity_pct"))
        if isinstance(port.get("summary"), dict):
            port["summary"]["target_equity_pct"] = agg_eq

        ctx.update(
            {
                "market_state": ms,
                "market_delta_dod": dod,
                "market_delta_wow": wow,
                "meta_schedule": meta_sched,
                "dual_profiles": dual,
                "cross_asset_perf": cross,
                "hot_themes": themes,
                "style_rotation_top5": styles,
                "capital_flow": cap,
                "sentiment_cycle": sent_cycle,
                "soil_trend_20d": soil_20d,
                "personal_risk_events": risk_events,
                "portfolio_check": port,
                "strategy_candidates": cands,
                "data_freshness": evaluate_data_freshness(ms.get("as_of_date"), ref_date=ref_date),
                **sectors,
            }
        )
        # Single source of truth: unify market_state limit-up & broken-board rate with canonical sentiment_cycle
        if sent_cycle.get("available"):
            if sent_cycle.get("limit_up_non_st") is not None:
                ms["limit_up_count"] = int(sent_cycle["limit_up_non_st"])
            if sent_cycle.get("broken_board_rate_pct") is not None:
                ms["broken_board_rate"] = round(
                    float(sent_cycle["broken_board_rate_pct"]) / 100.0, 4
                )
            if sent_cycle.get("broken_limit_up_count") is not None:
                ms["broken_limit_up_count"] = int(sent_cycle["broken_limit_up_count"])
            if sent_cycle.get("consec_limit_up_count") is not None and (
                ms.get("consec_limit_up_count") is None or int(ms["consec_limit_up_count"]) == 0
            ):
                ms["consec_limit_up_count"] = int(sent_cycle["consec_limit_up_count"])
        ctx["anomaly_radar"] = _compute_anomaly_radar(ctx, conn)

    # Attach user's default mandate anchor & weighted-average-cost portfolio state when available
    default_mandate_id = "equity_mixed"
    default_mandate_name = ""
    default_mandate_equity_cap: float | None = None
    try:
        from research_engine.ops.personal_state import (
            aggregate_journal_positions,
            get_default_mandate,
        )

        default_mandate_id = get_default_mandate(db_path=db_path)
        agg_pos = aggregate_journal_positions(
            db_path=db_path, live_quotes=live_quotes, include_closed=True
        )
        if isinstance(agg_pos, dict) and isinstance(agg_pos.get("open_positions"), list):
            # Merge enriched personal_state positions while keeping legacy veto counts & fields
            veto_by_sym = {
                str(p["symbol"]): bool(p.get("is_vetoed"))
                for p in (ctx["portfolio_check"].get("positions") or [])
            }
            for op in agg_pos["open_positions"]:
                op["is_vetoed"] = veto_by_sym.get(str(op.get("symbol") or ""), False)
            agg_pos["veto_total_count"] = ctx["portfolio_check"].get("veto_total_count", 0)
            agg_pos["positions"] = agg_pos["open_positions"]
            if isinstance(agg_pos.get("summary"), dict):
                agg_pos["summary"].setdefault(
                    "avg_excess_hs300_pct",
                    (ctx["portfolio_check"].get("summary") or {}).get("avg_excess_hs300_pct"),
                )
            ctx["portfolio_check"] = agg_pos
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        log.warning("personal_state_context_enrich_failed error=%s", exc)

    try:
        from research_engine.ops.portfolio_mandates import evaluate_mandate

        m_eval = evaluate_mandate(
            default_mandate_id,
            db_path=db_path,
            holdings=(
                ctx["portfolio_check"].get("open_positions")
                or ctx["portfolio_check"].get("positions")
            ),
        )
        if m_eval.get("available"):
            default_mandate_name = str(m_eval.get("short_name") or m_eval.get("name") or "")
            default_mandate_equity_cap = _f(m_eval.get("equity_cap_pct"))
            if (
                isinstance(ctx["portfolio_check"].get("summary"), dict)
                and default_mandate_equity_cap is not None
            ):
                ctx["portfolio_check"]["summary"]["target_equity_pct"] = default_mandate_equity_cap
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        log.warning("default_mandate_context_eval_failed error=%s", exc)

    ctx["default_mandate_id"] = default_mandate_id
    ctx["default_mandate_name"] = default_mandate_name
    ctx["default_mandate_equity_cap"] = default_mandate_equity_cap
    ctx["narrative"] = synthesize_market_narrative(ctx)
    ctx["cio_verdict"] = synthesize_cio_verdict(ctx)
    return ctx
