"""Top-level pre-market, midday, post-close, and live portfolio brief generators."""

from __future__ import annotations

import json
import logging
import sqlite3
from pathlib import Path
from typing import Any

from research_engine import DB_PATH
from research_engine.ingest.lake_store import (
    connect_research,
    utc_now_iso,
    verify_workdisk_identity,
)
from research_engine.ops.briefs.common import (
    _beijing_now,
    _f,
    _table_columns,
    _table_exists,
    compose_action_discipline,
)
from research_engine.ops.briefs.datahub_feeds import (
    fetch_midday_pulse_via_datahub,
    fetch_overnight_markets_via_datahub,
    fetch_overnight_news,
    fetch_stock_quotes_via_datahub,
    fetch_today_calendar_summary,
)
from research_engine.ops.briefs.queries import (
    _query_overnight_yields,
    _query_portfolio_check,
)
from research_engine.ops.briefs.synthesis import (
    collect_shared_brief_context,
    synthesize_cio_verdict,
)
from research_engine.ops.feishu_cards import (
    DEFAULT_COCKPIT_URL,
    build_daily_post_close_card,
    build_journal_list_card,
    build_midday_card,
    build_pre_market_card,
    regime_zh,
)

log = logging.getLogger("research_engine.ops.market_briefs")


def _render_daily_markdown(brief: dict[str, Any]) -> str:
    as_of = str(brief.get("as_of_date") or "--")
    ms = brief.get("market_state") or {}
    dual = brief.get("dual_profiles") or {}
    agg = dual.get("aggressive") or {}
    bal = dual.get("balanced") or {}
    lines = [
        f"# RWB 盘后全量复盘简报（{as_of}）",
        "",
        f"> **市场土壤**：{regime_zh(ms.get('regime'))} ｜ **土壤分**：{ms.get('trend_score', '--')} ｜ **电风扇**：{ms.get('fan_rotation_speed', '--')} ｜ **泡沫温度**：{ms.get('bubble_temp_score', '--')} ｜ **ERP**：{ms.get('erp_spread', '--')}%",
        f"> **风控与明日纪律**：{brief.get('risk_discipline', '--')}",
        "",
        "## 一、跨资产收盘（今日 / 近 5 日）",
        "| 资产 | 收盘 | 今日 | 近 5 日 |",
        "| :--- | ---: | ---: | ---: |",
    ]
    for x in (brief.get("cross_asset_perf") or [])[:10]:
        d1 = f"{x['pct_chg']:+.2f}%" if x.get("pct_chg") is not None else "--"
        d5 = f"{x['ret5_pct']:+.2f}%" if x.get("ret5_pct") is not None else "--"
        lines.append(f"| {x['name']} | {x.get('close', '--')} | {d1} | {d5} |")

    lines += [
        "",
        "## 二、申万行业强弱（今日 / 5 日）",
        "- **领涨 Top 5**："
        + "、".join(
            f"{x['name']}({x['ret1_pct']:+.2f}%)" for x in (brief.get("sw1_top5_1d") or [])[:5]
        ),
        "- **领跌 Bottom 5**："
        + "、".join(
            f"{x['name']}({x['ret1_pct']:+.2f}%)" for x in (brief.get("sw1_bottom5_1d") or [])[:5]
        ),
        "",
        "## 三、双档配置参考（股 / 债 / 金 / 现）",
        f"- **进攻主档**：股 {agg.get('equity_pct', '--')}% / 债 {agg.get('bond_pct', '--')}% / 金 {agg.get('gold_pct', '--')}% / 现 {agg.get('cash_pct', '--')}%",
        f"- **稳健均衡**：股 {bal.get('equity_pct', '--')}% / 债 {bal.get('bond_pct', '--')}% / 金 {bal.get('gold_pct', '--')}% / 现 {bal.get('cash_pct', '--')}%",
        "",
        "## 四、明日策略观察候选（Top 5）",
    ]
    cands = brief.get("strategy_candidates") or []
    if cands:
        for i, c in enumerate(cands[:5], 1):
            lines.append(
                f"{i}. **{c['name']}** (`{c['symbol']}`) [{c.get('strategy_tag', '')}] · 收 {c['close']} · 20D {c['ret20_pct']:+.1f}% · 参考止损 {c['ref_stop_loss']} — {c.get('highlight', '')}"
            )
    else:
        lines.append("- 当前无满足过滤条件的观察候选。")
    return "\n".join(lines) + "\n"


def generate_daily_post_close_brief(
    *,
    db_path: Path = DB_PATH,
    output_dir: Path | None = None,
    sync_summary: dict[str, Any] | None = None,
    ref_date: str | None = None,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Generate structured + Markdown + Feishu Card 2.0 daily post-close review."""
    now = utc_now_iso()
    ctx = collect_shared_brief_context(db_path=db_path, ref_date=ref_date)
    ms = ctx["market_state"]
    as_of = str(ms.get("as_of_date") or now[:10])
    risk_discipline = compose_action_discipline(
        ms,
        regime_headline=str((ctx["meta_schedule"] or {}).get("regime_headline") or ""),
    )

    brief: dict[str, Any] = {
        "available": bool(ms),
        "brief_type": "daily_post_close",
        "as_of_date": as_of,
        "generated_at": now,
        "risk_discipline": risk_discipline,
        "sync_summary": sync_summary or {},
        **ctx,
    }
    markdown = _render_daily_markdown(brief)
    written_file: str | None = None
    if output_dir is not None:
        verify_workdisk_identity(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        out_path = output_dir / f"daily-review-{as_of}.md"
        out_path.write_text(markdown, encoding="utf-8")
        written_file = str(out_path)
    brief["written_file"] = written_file
    brief["markdown"] = markdown
    brief["feishu_card"] = build_daily_post_close_card(brief, cockpit_url=cockpit_url)
    return brief


def generate_pre_market_brief(
    *,
    db_path: Path = DB_PATH,
    output_dir: Path | None = None,
    trade_date: str | None = None,
    enable_live_network: bool = True,
    datahub_client: Any = None,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Generate structured + Feishu Card 2.0 pre-market overnight briefing via DataHub."""
    now = utc_now_iso()
    td = trade_date or _beijing_now().date().isoformat()
    ctx = collect_shared_brief_context(db_path=db_path, ref_date=td)
    ms = ctx["market_state"]

    data_degraded = False
    degraded_reason = ""
    if enable_live_network:
        overnight_markets, data_degraded, degraded_reason = fetch_overnight_markets_via_datahub(
            db_path=db_path, datahub_client=datahub_client
        )
        overnight_news = fetch_overnight_news(limit=5, datahub_client=datahub_client)
        today_calendar = fetch_today_calendar_summary(
            td, datahub_client=datahub_client, db_path=db_path
        )
    else:
        overnight_markets = []
        overnight_news = []
        today_calendar = {"macro": [], "themes": [], "corporate": []}

    overnight_markets.extend(_query_overnight_yields(db_path))

    opening_discipline = compose_action_discipline(
        ms,
        regime_headline=str((ctx["meta_schedule"] or {}).get("regime_headline") or ""),
    )
    nar = dict(ctx.get("narrative") or {})
    if overnight_markets:
        a50 = next((x for x in overnight_markets if x.get("symbol") == "CHA50.SGX"), None)
        hxc = next((x for x in overnight_markets if x.get("name") == "纳斯达克金龙"), None)
        cnh = next((x for x in overnight_markets if x.get("symbol") == "USDCNH"), None)
        us_items = [
            x for x in overnight_markets if x.get("name") in ("纳斯达克", "道琼斯", "标普500")
        ]
        parts_ov: list[str] = []
        cn_parts: list[str] = []
        if a50 and _f(a50.get("pct_chg")) is not None:
            cn_parts.append(f"A50 {_f(a50.get('pct_chg')):+.2f}%")
        if hxc and _f(hxc.get("pct_chg")) is not None:
            cn_parts.append(f"金龙 {_f(hxc.get('pct_chg')):+.2f}%")
        if cnh and _f(cnh.get("price")) is not None:
            cn_parts.append(f"CNH {_f(cnh.get('price')):.4f}")
        if cn_parts:
            parts_ov.append("中国资产风向（" + " / ".join(cn_parts) + "）")
        if us_items:
            us_avg = sum(_f(x.get("pct_chg")) or 0.0 for x in us_items) / len(us_items)
            mood = "偏暖" if us_avg >= 0.4 else ("承压" if us_avg <= -0.4 else "震荡")
            us_txt = " / ".join(
                f"{x['name']} {_f(x.get('pct_chg')) or 0.0:+.2f}%" for x in us_items[:2]
            )
            parts_ov.append(f"美股{mood}（{us_txt}）")
        if parts_ov:
            nar["live_lead"] = "；".join(parts_ov)

    cio = synthesize_cio_verdict(ctx, live_lead=str(nar.get("live_lead") or ""))
    brief: dict[str, Any] = {
        "available": True,
        "brief_type": "pre_market",
        "trade_date": td,
        "as_of_date": str(ms.get("as_of_date") or td),
        "generated_at": now,
        "data_degraded": data_degraded,
        "degraded_reason": degraded_reason,
        "opening_discipline": opening_discipline,
        "overnight_markets": overnight_markets,
        "overnight_news": overnight_news,
        "today_calendar": today_calendar,
        **ctx,
        "narrative": nar,
        "cio_verdict": cio,
    }
    written_file: str | None = None
    if output_dir is not None:
        verify_workdisk_identity(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        out_path = output_dir / f"pre-market-brief-{td}.json"
        out_path.write_text(json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8")
        written_file = str(out_path)
    brief["written_file"] = written_file
    brief["feishu_card"] = build_pre_market_card(brief, cockpit_url=cockpit_url)
    return brief


def generate_midday_brief(
    *,
    db_path: Path = DB_PATH,
    output_dir: Path | None = None,
    enable_live_network: bool = True,
    datahub_client: Any = None,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Generate structured + Feishu Card 2.0 midday pulse & live stop-loss check via DataHub."""
    now = utc_now_iso()
    bj_now = _beijing_now().strftime("%Y-%m-%d %H:%M")

    data_degraded = False
    degraded_reasons: list[str] = []
    if enable_live_network:
        indices, pulse, top_sec, bot_sec, mid_deg, mid_reason = fetch_midday_pulse_via_datahub(
            db_path=db_path, datahub_client=datahub_client
        )
        if mid_deg:
            data_degraded = True
            if mid_reason:
                degraded_reasons.append(mid_reason)
    else:
        indices, pulse, top_sec, bot_sec = [], {}, [], []

    live_pos_quotes: dict[str, dict[str, Any]] = {}
    if enable_live_network and db_path.is_file():
        with connect_research(db_path=db_path, readonly=True) as conn:
            port_raw = _query_portfolio_check(conn)
        pos_syms = [str(p["symbol"]) for p in (port_raw.get("positions") or []) if p.get("symbol")]
        if pos_syms:
            q_map, q_deg, q_reason = fetch_stock_quotes_via_datahub(
                pos_syms, db_path=db_path, datahub_client=datahub_client
            )
            live_pos_quotes.update(q_map)
            # Only flag whole midday market brief as degraded when indices ALSO failed.
            if q_deg and not indices:
                data_degraded = True
                if q_reason:
                    degraded_reasons.append(q_reason)

    ctx = collect_shared_brief_context(db_path=db_path, live_quotes=live_pos_quotes)
    ms = ctx["market_state"]
    if (pulse.get("up_count") is None or pulse.get("amount_bn") is None) and db_path.is_file():
        try:
            with connect_research(db_path=db_path, readonly=True) as conn:
                if _table_exists(conn, "bars_daily_raw") and "pct_chg" in _table_columns(
                    conn, "bars_daily_raw"
                ):
                    has_amt = "amount" in _table_columns(conn, "bars_daily_raw")
                    amt_expr = "ROUND(SUM(amount) / 1e8, 1)" if has_amt else "NULL"
                    row = conn.execute(f"""
                        SELECT
                            SUM(CASE WHEN pct_chg > 0 THEN 1 ELSE 0 END) AS up_c,
                            SUM(CASE WHEN pct_chg < 0 THEN 1 ELSE 0 END) AS dn_c,
                            SUM(CASE WHEN pct_chg >= 9.5 THEN 1 ELSE 0 END) AS lu_c,
                            SUM(CASE WHEN pct_chg <= -9.5 THEN 1 ELSE 0 END) AS ld_c,
                            {amt_expr} AS amt_yi,
                            MAX(trade_date) AS td
                        FROM bars_daily_raw
                        WHERE asset_type = 'stock'
                          AND trade_date = (SELECT MAX(trade_date) FROM bars_daily_raw WHERE asset_type = 'stock')
                        """).fetchone()
                    if row and row[0] is not None:
                        pulse.setdefault("up_count", int(row[0]))
                        pulse.setdefault("down_count", int(row[1] or 0))
                        pulse.setdefault("limit_up_count", int(row[2] or 0))
                        pulse.setdefault("limit_down_count", int(row[3] or 0))
                        amt_yi = _f(row[4])
                        if amt_yi is not None and amt_yi > 0 and pulse.get("amount_bn") is None:
                            pulse["amount_bn"] = amt_yi
                            pulse["estimated_full_day_bn"] = amt_yi
                            pulse["is_baseline_turnover"] = True
                            pulse["turnover_as_of"] = str(row[5] or "")[:10]
        except sqlite3.Error as exc:
            log.debug("midday_breadth_fallback_failed error=%s", exc)

    sectors_is_baseline = False
    if not top_sec and not bot_sec:
        top_sec = list(ctx.get("sw1_top5_1d") or [])
        bot_sec = list(ctx.get("sw1_bottom5_1d") or [])
        if top_sec or bot_sec:
            sectors_is_baseline = True
    afternoon_discipline = compose_action_discipline(ms)
    nar_mid = dict(ctx.get("narrative") or {})
    mid_idx_parts: list[str] = []
    if indices:
        sh = next((x for x in indices if x.get("name") == "上证指数"), indices[0])
        cyb = next((x for x in indices if x.get("name") == "创业板指"), None)
        kc = next((x for x in indices if x.get("name") == "科创综指"), None)
        mid_idx_parts.append(f"{sh['name']} {_f(sh.get('pct_chg')) or 0.0:+.2f}%")
        if cyb:
            mid_idx_parts.append(f"创业板 {_f(cyb.get('pct_chg')) or 0.0:+.2f}%")
        if kc:
            mid_idx_parts.append(f"科创综指 {_f(kc.get('pct_chg')) or 0.0:+.2f}%")
    if mid_idx_parts:
        nar_mid["live_lead"] = " / ".join(mid_idx_parts)

    mid_struct_parts: list[str] = []
    if top_sec or bot_sec:
        up_s = "、".join(x["name"] for x in top_sec[:3])
        dn_s = "、".join(x["name"] for x in bot_sec[:2])
        if up_s and dn_s:
            mid_struct_parts.append(f"早盘领涨集中在{up_s}，{dn_s}承压走弱")
        elif up_s:
            mid_struct_parts.append(f"早盘领涨集中在{up_s}")
    up_c = pulse.get("up_count")
    dn_c = pulse.get("down_count")
    if up_c is not None and dn_c is not None:
        ratio_txt = (
            "普涨回暖" if up_c > dn_c * 1.4 else ("偏弱分化" if dn_c > up_c * 1.4 else "涨跌均衡")
        )
        mid_struct_parts.append(f"涨跌比 {up_c} / {dn_c}（{ratio_txt}）")
    est_bn = _f(pulse.get("estimated_full_day_bn") or pulse.get("amount_bn"))
    if est_bn is not None:
        vol_txt = "万亿活跃" if est_bn >= 10_000 else "温和缩量"
        mid_struct_parts.append(f"量能维持{vol_txt}")
    if mid_struct_parts:
        nar_mid["structure_insight"] = "；".join(mid_struct_parts) + "。"

    brief: dict[str, Any] = {
        "available": True,
        "brief_type": "midday",
        "as_of_time": bj_now,
        "generated_at": now,
        "data_degraded": data_degraded,
        "degraded_reason": "；".join(dict.fromkeys(degraded_reasons)),
        "indices": indices,
        "market_pulse": pulse,
        "sectors_top5": top_sec,
        "sectors_bottom5": bot_sec,
        "sectors_is_baseline": sectors_is_baseline,
        "dual_profiles": ctx["dual_profiles"],
        "default_mandate_id": ctx.get("default_mandate_id"),
        "default_mandate_name": ctx.get("default_mandate_name"),
        "default_mandate_equity_cap": ctx.get("default_mandate_equity_cap"),
        "afternoon_discipline": afternoon_discipline,
        "portfolio_check": ctx["portfolio_check"],
        "personal_risk_events": ctx.get("personal_risk_events") or [],
        "market_state": ms,
        "narrative": nar_mid,
    }
    if output_dir is not None:
        verify_workdisk_identity(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        out_path = output_dir / f"midday-brief-{bj_now[:10]}.json"
        out_path.write_text(json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8")
        brief["written_file"] = str(out_path)
    brief["feishu_card"] = build_midday_card(brief, cockpit_url=cockpit_url)
    return brief


def generate_live_portfolio_brief(
    *,
    db_path: Path = DB_PATH,
    enable_live_network: bool = True,
    datahub_client: Any = None,
    cockpit_url: str = DEFAULT_COCKPIT_URL,
) -> dict[str, Any]:
    """Generate Topic 2 Live Portfolio P&L & Stop-Loss Safety Cushion payload & Feishu Card.

    Used by both trading-day `14:30` automated push (silent skip when 0 open positions)
    and `/rwb positions` / `positions` button callback.
    """
    now = utc_now_iso()
    bj_now = _beijing_now().strftime("%Y-%m-%d %H:%M")
    if not db_path.is_file():
        card = build_journal_list_card(
            [],
            degraded=False,
            as_of_time=bj_now,
            cockpit_url=cockpit_url,
        )
        return {
            "available": False,
            "open_count": 0,
            "portfolio": {"open_positions": [], "closed_trades": [], "summary": {"open_count": 0}},
            "feishu_card": card,
            "as_of_time": bj_now,
            "generated_at": now,
        }

    # First pass to identify open symbols
    with connect_research(db_path=db_path, readonly=True) as conn:
        raw_port = _query_portfolio_check(conn)
        open_syms = [str(p["symbol"]) for p in (raw_port.get("positions") or []) if p.get("symbol")]

    live_quotes: dict[str, dict[str, Any]] = {}
    degraded = False
    degraded_reason = ""
    if enable_live_network and open_syms:
        live_quotes, degraded, degraded_reason = fetch_stock_quotes_via_datahub(
            open_syms, db_path=db_path, datahub_client=datahub_client
        )

    ctx = collect_shared_brief_context(db_path=db_path, live_quotes=live_quotes)
    port = ctx.get("portfolio_check") or {}
    open_positions = port.get("open_positions") or port.get("positions") or []
    closed_trades = port.get("closed_trades") or []

    mandate_reconcile: dict[str, Any] | None = None
    default_mandate_id = str(ctx.get("default_mandate_id") or "equity_mixed")
    default_mandate_name = str(ctx.get("default_mandate_name") or "")
    target_eq = _f(ctx.get("default_mandate_equity_cap"))
    try:
        from research_engine.ops.portfolio_mandates import evaluate_mandate

        m_eval = evaluate_mandate(default_mandate_id, db_path=db_path, holdings=open_positions)
        if m_eval.get("available"):
            default_mandate_name = str(m_eval.get("short_name") or m_eval.get("name") or "")
            target_eq = _f(m_eval.get("equity_cap_pct"))
            mandate_reconcile = m_eval.get("holdings_deviation")
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        log.warning("live_portfolio_mandate_reconcile_failed error=%s", exc)

    card = build_journal_list_card(
        portfolio=port,
        closed_trades=closed_trades,
        risk_events=ctx.get("personal_risk_events"),
        mandate_reconcile=mandate_reconcile,
        default_mandate_name=default_mandate_name,
        target_equity_cap=target_eq,
        degraded=degraded,
        degraded_reason=degraded_reason,
        as_of_time=bj_now,
        cockpit_url=cockpit_url,
    )
    return {
        "available": True,
        "open_count": len(open_positions),
        "closed_count": len(closed_trades),
        "data_degraded": degraded,
        "degraded_reason": degraded_reason,
        "portfolio": port,
        "mandate_reconcile": mandate_reconcile,
        "default_mandate_id": default_mandate_id,
        "default_mandate_name": default_mandate_name,
        "as_of_time": bj_now,
        "generated_at": now,
        "feishu_card": card,
    }
