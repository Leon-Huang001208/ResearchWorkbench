"""Unified CLI for A-share PIT Research Engine: allocate / diagnose / query-stock / update / decay-check."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from research_engine import DB_PATH, KNOWLEDGE_DB_PATH
from research_engine.features.f5_chips_pit import compute_rolling_chips_pit
from research_engine.features.f5_indicators import compute_f5_indicators
from research_engine.ingest.lake_store import connect_research, read_stock_bars
from research_engine.patterns.detectors import PATTERN_BY_ID, detect_all_patterns_pit


def cmd_allocate(db_path: Path = DB_PATH) -> dict[str, Any]:
    """L1-L3 Weekly Macro, Asset Allocation & Three-Tier Portfolio Guidance."""
    with connect_research(db_path=db_path, readonly=True) as conn:
        reg = pd.read_sql_query("SELECT * FROM market_regime_daily ORDER BY trade_date DESC LIMIT 1", conn)
        etf = pd.read_sql_query(
            "SELECT symbol, name, trade_date, close FROM index_daily_bars WHERE kind='etf' ORDER BY symbol, trade_date",
            conn,
        )
    if reg.empty:
        return {"error": "market_regime_daily is empty; run sync & compute first"}
    r = reg.iloc[0]
    regime = str(r["regime_label"])
    fan = float(r["fan_rotation_speed"]) if pd.notna(r["fan_rotation_speed"]) else 50.0
    bub = float(r["bubble_temp_score"]) if pd.notna(r["bubble_temp_score"]) else 50.0
    sent = str(r["sentiment_phase"])
    g_vs_v = float(r["growth_vs_value_20d"]) if pd.notna(r["growth_vs_value_20d"]) else 0.0

    # Check gold & bond trend strictly up to latest available bar
    etf_trends = {}
    for sym, grp in etf.groupby("symbol"):
        if len(grp) >= 60:
            c = grp["close"].to_numpy(dtype=float)
            ma60 = float(np.mean(c[-60:]))
            ret20 = float(c[-1] / c[-21] - 1.0) * 100.0 if len(c) > 21 else 0.0
            etf_trends[sym] = {"name": str(grp.iloc[-1]["name"]), "above_ma60": bool(c[-1] > ma60), "ret20_pct": round(ret20, 2)}

    gold_up = etf_trends.get("518880.SH", {}).get("above_ma60", False)
    if regime == "bull" and bub < 85:
        cons = {"权益(红利+300)": "35%", "国债ETF": "40%", "黄金ETF": "20%" if gold_up else "10%", "现金": "5%" if gold_up else "15%"}
        bal = {"权益(成长+红利+300)": "70%", "国债ETF": "15%", "黄金ETF": "15%" if gold_up else "5%", "现金": "0%" if gold_up else "10%"}
        agg = {"权益(高弹性成长/主线)": "85%", "黄金ETF": "15%" if gold_up else "0%", "现金": "0%" if gold_up else "15%"}
    elif regime == "range":
        cons = {"权益(红利底仓)": "15%", "国债ETF": "55%", "黄金ETF": "22%" if gold_up else "10%", "现金": "8%" if gold_up else "20%"}
        bal = {"权益(红利+细分真龙头哑铃)": "45%", "国债ETF": "30%", "黄金ETF": "20%" if gold_up else "10%", "现金": "5%" if gold_up else "15%"}
        agg = {"权益(精选波段龙头)": "60%", "黄金ETF": "25%" if gold_up else "10%", "现金": "15%" if gold_up else "30%"}
    else:
        cons = {"权益": "0%~5%", "国债ETF": "65%", "黄金ETF": "22%" if gold_up else "8%", "现金": "10%~25%"}
        bal = {"权益(仅高股息防御)": "10%", "国债ETF": "55%", "黄金ETF": "25%" if gold_up else "10%", "现金": "10%~25%"}
        agg = {"权益": "0%~15% 严格空仓/轻仓", "国债ETF": "30%", "黄金ETF": "35%" if gold_up else "0%", "现金": "35%~55%"}

    fan_note = "高速电风扇无主线期(严禁高频追涨行业轮动，宜低吸或退守宽基/红利/债)" if fan >= 78 else "正常主线可跟踪区间"
    seesaw_note = "成长显著占优" if g_vs_v >= 4.0 else ("价值/红利显著占优(避险跷跷板)" if g_vs_v <= -4.0 else "成长与价值均衡拉锯")

    return {
        "as_of_date": str(r["trade_date"]),
        "market_state": {
            "regime": regime,
            "trend_score": round(float(r["trend_score"]), 1),
            "sentiment_phase": sent,
            "fan_rotation_speed": round(fan, 1),
            "fan_assessment": fan_note,
            "bubble_temp_score": round(bub, 1),
            "erp_spread": round(float(r["erp_spread"]), 2) if pd.notna(r["erp_spread"]) else None,
            "growth_vs_value_20d_pct": round(g_vs_v, 2),
            "style_seesaw": seesaw_note,
        },
        "weekly_allocation_guidance": {
            "稳健低波类": cons,
            "平衡波段类": bal,
            "高波进攻类": agg,
        },
        "core_etf_trends": etf_trends,
    }


def cmd_diagnose(symbol: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    """L4 Multi-Agent Three-Horizon (Short/Medium/Long) Practical Diagnosis Card (Strictly PIT)."""
    symbol = symbol.strip().upper()
    df = read_stock_bars(symbol, db_path=db_path)
    if df.empty or len(df) < 60:
        return {"error": f"Insufficient bars for {symbol} in local lake"}

    with connect_research(db_path=db_path, readonly=True) as conn:
        u = conn.execute("SELECT * FROM stock_universe WHERE symbol = ?", (symbol,)).fetchone()
        reg = conn.execute("SELECT * FROM market_regime_daily ORDER BY trade_date DESC LIMIT 1").fetchone()
        cards_df = pd.read_sql_query("SELECT * FROM pattern_probability_cards", conn).set_index("pattern_id")
        fin_df = pd.read_sql_query(
            "SELECT * FROM financials_pit WHERE symbol = ? ORDER BY available_at DESC LIMIT 12",
            conn,
            params=(symbol,),
        )
        lhb_cnt = conn.execute(
            "SELECT COUNT(*) FROM dragon_tiger_pit WHERE symbol = ? AND trade_date >= date('now', '-30 day')",
            (symbol,),
        ).fetchone()[0]

    board = u["board_type"] if u else "MAIN"
    name = u["name"] if u else symbol
    sector = u["sector_sw1"] if u else "未知"

    ind = compute_f5_indicators(df)
    ch = compute_rolling_chips_pit(df)
    for c in ch.columns:
        ind[c] = ch[c].to_numpy()
    sigs = detect_all_patterns_pit(ind, board_type=board)

    last = ind.iloc[-1]
    as_of = str(last["trade_date"])
    close = float(last["close"])
    close_qfq = float(last["close_qfq"])
    atr = float(last["panel_atr_atr"]) if pd.notna(last["panel_atr_atr"]) else close * 0.03
    k_val = float(last["panel_kdj_k"]) if pd.notna(last["panel_kdj_k"]) else 50.0
    rsi6 = float(last["panel_rsi_rsi1"]) if pd.notna(last["panel_rsi_rsi1"]) else 50.0
    b_up = float(last["panel_boll_upper"]) if pd.notna(last["panel_boll_upper"]) else close * 1.1
    b_mid = float(last["panel_boll_middle"]) if pd.notna(last["panel_boll_middle"]) else close
    b_lo = float(last["panel_boll_lower"]) if pd.notna(last["panel_boll_lower"]) else close * 0.9
    prof = float(last["chip_profit_frac"]) if pd.notna(last["chip_profit_frac"]) else 0.5
    over = float(last["chip_overhead_pressure"]) if pd.notna(last["chip_overhead_pressure"]) else 0.2
    conc90 = float(last["chip_conc90"]) if pd.notna(last["chip_conc90"]) else 0.2
    pe = float(last["pe_ttm"]) if pd.notna(last["pe_ttm"]) else None
    pb = float(last["pb_mrq"]) if pd.notna(last["pb_mrq"]) else None

    # Active patterns triggered in last 5 trading days
    recent_patterns = []
    for pid, mask in sigs.items():
        if mask[-5:].any():
            spec = PATTERN_BY_ID[pid]
            c_info = cards_df.loc[pid].to_dict() if pid in cards_df.index else {}
            recent_patterns.append(
                {
                    "pattern_id": pid,
                    "name": spec.name,
                    "direction": spec.direction,
                    "hist_60d_win_pct": round(float(c_info["win_rate_60d"]) * 100.0, 1) if pd.notna(c_info.get("win_rate_60d")) else None,
                    "barrier_success_pct": round(float(c_info["barrier_success_prob"]) * 100.0, 1) if pd.notna(c_info.get("barrier_success_prob")) else None,
                    "sample_count": int(c_info["sample_count"]) if pd.notna(c_info.get("sample_count")) else 0,
                }
            )

    # Latest PIT fundamental growth & ROE
    latest_yoy = None
    latest_roe = None
    if not fin_df.empty:
        g_sub = fin_df[fin_df["report_type"] == "growth"].dropna(subset=["yoy_ni"])
        if not g_sub.empty:
            latest_yoy = round(float(g_sub.iloc[0]["yoy_ni"]) * 100.0, 1)
        p_sub = fin_df[fin_df["report_type"] == "profit"].dropna(subset=["roe_avg"])
        if not p_sub.empty:
            latest_roe = round(float(p_sub.iloc[0]["roe_avg"]) * 100.0, 1)

    regime = str(reg["regime_label"]) if reg else "range"
    sent_phase = str(reg["sentiment_phase"]) if reg else "unknown"

    # Short / Medium / Long horizon assessments
    short_overbought = (k_val >= 80 or rsi6 >= 80 or close >= b_up * 0.995)
    short_oversold = (k_val <= 22 or rsi6 <= 20 or close <= b_lo * 1.005)
    short_verdict = (
        "短期超买过热，严禁追高，警惕回踩获利盘兑现" if short_overbought
        else ("短期超卖进入博弈区，需等放量阳线或底背离确认" if short_oversold
              else ("短期偏强运行(站上布林中轨)" if close >= b_mid else "短期偏弱震荡(压制于布林中轨下方)，宜观望等待"))
    )

    ma60 = float(last["ma60"]) if pd.notna(last["ma60"]) else close
    med_bull = (close > ma60) and (over <= 0.25)
    med_trap = (over >= 0.38) and (close < ma60)
    med_verdict = (
        "中期趋势健康且上方套牢筹码轻，具备波段持有/顺势基础" if med_bull
        else ("中期上方套牢峰沉重(易引发解套抛压/阴跌循环)，须等筹码充分换手出清" if med_trap
              else ("中期箱体震荡蓄势期(筹码较集中)，按上下沿或等待放量突破确认" if conc90 <= 0.16 else "中期方向未明，维持箱体震荡观察"))
    )

    long_good = (latest_roe is not None and latest_roe >= 12.0) and (pe is not None and 0 < pe <= 35.0)
    long_verdict = (
        f"长期基本面与估值有锚(ROE={latest_roe}%, PE={pe:.1f})，具备核心底仓价值" if long_good
        else f"长期估值/盈利质量中性或偏博弈(ROE={latest_roe}%, YOY={latest_yoy}%, PE={round(pe,1) if pe else 'N/A'})，建议按波段或周期节奏操作"
    )

    # Top-level 7-state classification
    bull_pats = [p for p in recent_patterns if p["direction"] == "bullish"]
    warn_pats = [p for p in recent_patterns if p["direction"] == "warning"]
    if warn_pats or (short_overbought and prof >= 0.88):
        headline = "超买过热/筹码拥挤（警惕卖点或分批锁利）"
        action = "减仓/移动止盈，跌破 MA10 或布林中轨强制离场"
        pos_cap = "降仓至轻仓"
    elif med_trap or regime == "bear":
        headline = "情绪退潮/上方套牢沉重（坚决等待不接飞刀）"
        action = f"观望等待：直到① 放量重新站稳 MA60({ma60:.2f}) ② 上方套牢压制回落至 25% 以下 ③ 大盘转入非熊市"
        pos_cap = "0% 观望"
    elif bull_pats and med_bull and not short_overbought:
        headline = "高概率右侧买点/趋势共振"
        stop_px = round(max(b_mid * 0.97, close - 2.0 * atr), 2)
        action = f"可分批右侧参与，逻辑证伪止损位 {stop_px}（约 2×ATR 或跌破布林中轨）"
        pos_cap = "标准波段仓(单票 ≤ 10%~15%)" if long_good else "轻中仓博弈(单票 ≤ 6%~8%)"
    elif conc90 <= 0.15 and over <= 0.25 and not short_overbought:
        headline = "低位箱体/筹码单峰潜伏观察"
        action = f"轻仓左侧观察，或等放量突破箱体上沿/布林上轨({b_up:.2f})确认右侧信号"
        pos_cap = "轻仓试探(≤ 5%)"
    else:
        headline = "箱体震荡行情（宜继续等待更优节点）"
        action = f"耐心等待：关注放量站稳布林中轨({b_mid:.2f})且触发高胜率突破形态，或回踩下轨({b_lo:.2f})止跌"
        pos_cap = "观望/维持底仓"

    return {
        "symbol": symbol,
        "name": name,
        "board": board,
        "sector": sector,
        "as_of_date": as_of,
        "close": round(close, 2),
        "headline_status": headline,
        "market_context": {"regime": regime, "sentiment_phase": sent_phase},
        "three_horizon_verdict": {
            "short_term_1_15d": short_verdict,
            "medium_term_1_6m": med_verdict,
            "long_term_6m_2y": long_verdict,
        },
        "key_pit_metrics": {
            "pe_ttm": round(pe, 2) if pe else None,
            "pb_mrq": round(pb, 2) if pb else None,
            "latest_pit_roe_pct": latest_roe,
            "latest_pit_yoy_ni_pct": latest_yoy,
            "chip_profit_pct": round(prof * 100.0, 1),
            "chip_overhead_pressure_pct": round(over * 100.0, 1),
            "chip_conc90_pct": round(conc90 * 100.0, 1),
            "kdj_k": round(k_val, 1),
            "rsi6": round(rsi6, 1),
            "boll": {"lower": round(b_lo, 2), "mid": round(b_mid, 2), "upper": round(b_up, 2)},
            "recent_30d_lhb_hits": int(lhb_cnt),
        },
        "recent_5d_triggered_patterns": recent_patterns,
        "action_and_risk_plan": {
            "suggested_action": action,
            "position_cap": pos_cap,
            "atr_14": round(atr, 3),
        },
        "disclaimer": "本诊断基于严格 PIT 历史统计概率，仅供投研决策参考，不构成收益承诺。",
    }


def cmd_query_stock(symbol: str, db_path: Path = DB_PATH) -> dict[str, Any]:
    """Query full-history PIT wave attribution timeline for any single stock."""
    symbol = symbol.strip().upper()
    with connect_research(db_path=db_path, readonly=True) as conn:
        u = conn.execute("SELECT * FROM stock_universe WHERE symbol = ?", (symbol,)).fetchone()
        wdf = pd.read_sql_query(
            "SELECT * FROM waves_dual_level WHERE symbol = ? ORDER BY t_start ASC",
            conn,
            params=(symbol,),
        )
    if wdf.empty:
        return {"symbol": symbol, "error": "No attributed waves found yet"}
    waves = []
    for _, r in wdf.iterrows():
        waves.append(
            {
                "level": r["level"],
                "direction": r["direction"],
                "period": f"{r['t_start']} -> {r['t_end']} ({int(r['trading_days'])}d)",
                "ret_total_pct": round(float(r["ret_total"]) * 100.0, 1),
                "ret_alpha_pct": round(float(r["ret_alpha"]) * 100.0, 1) if pd.notna(r["ret_alpha"]) else None,
                "regime_at_start": r["regime_at_start"],
                "capital_type": r["capital_type"],
                "signal_led": bool(r["is_signal_led"]),
                "drivers": json.loads(r["dominant_drivers_json"]) if r["dominant_drivers_json"] else [],
            }
        )
    return {
        "symbol": symbol,
        "name": u["name"] if u else symbol,
        "board": u["board_type"] if u else "MAIN",
        "sector": u["sector_sw1"] if u else "",
        "total_waves": len(waves),
        "trend_waves": [w for w in waves if w["level"] == "trend"],
        "short_impulse_waves": [w for w in waves if w["level"] == "short"][-12:],
    }


def cmd_decay_check(db_path: Path = DB_PATH) -> dict[str, Any]:
    """Read latest pipeline receipt decay monitor or recompute fresh backtest decay status."""
    from research_engine import LAKE_ROOT
    from research_engine.backtest.engine import run_l1_l3_and_three_tier_backtests

    receipt_path = LAKE_ROOT / "runs" / "latest_pipeline_receipt.json"
    if receipt_path.exists():
        data = json.loads(receipt_path.read_text(encoding="utf-8"))
        if data.get("decay_monitor"):
            return {"source": str(receipt_path), "decay_monitor": data["decay_monitor"], "tiers_summary": data.get("tiers_summary")}
    bt = run_l1_l3_and_three_tier_backtests(db_path=db_path)
    return {"source": "recomputed_live", "decay_monitor": bt["decay_monitor"], "tiers_summary": bt["tiers"]}


def cmd_update(max_stocks: int | None = None, workers: int = 6) -> dict[str, Any]:
    """Incremental market/macro/LHB sync + full Phase 2-6 pipeline refresh + DuckDB/Parquet export."""
    from research_engine.cli.run_pipeline import run_all_phases_after_sync
    from research_engine.ingest.sync_market import (
        sync_benchmarks_sw31_etfs_macro_futures,
        sync_dragon_tiger_years,
        sync_stocks_parallel,
    )

    sync_benchmarks_sw31_etfs_macro_futures()
    sync_dragon_tiger_years(2025, 2026)
    with connect_research(readonly=True) as conn:
        syms = [r[0] for r in conn.execute("SELECT DISTINCT symbol FROM stock_daily_bars ORDER BY symbol").fetchall()]
    if max_stocks:
        syms = syms[:max_stocks]
    if syms:
        sync_stocks_parallel(syms, workers=workers, sync_financials=False, sync_holders=False, skip_if_synced=False)
    return run_all_phases_after_sync()


def main() -> None:
    parser = argparse.ArgumentParser(description="A-share PIT Research Engine CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("allocate")
    p_diag = sub.add_parser("diagnose")
    p_diag.add_argument("symbol")
    p_q = sub.add_parser("query-stock")
    p_q.add_argument("symbol")
    sub.add_parser("decay-check")
    p_upd = sub.add_parser("update")
    p_upd.add_argument("--max-stocks", type=int, default=None)
    args = parser.parse_args()
    if args.cmd == "allocate":
        res = cmd_allocate()
    elif args.cmd == "diagnose":
        res = cmd_diagnose(args.symbol)
    elif args.cmd == "query-stock":
        res = cmd_query_stock(args.symbol)
    elif args.cmd == "decay-check":
        res = cmd_decay_check()
    else:
        res = cmd_update(max_stocks=args.max_stocks)
    print(json.dumps(res, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
