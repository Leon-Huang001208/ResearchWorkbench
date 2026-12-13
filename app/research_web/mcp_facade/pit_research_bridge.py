"""Read-only stdlib SQLite WAL bridge exposing the A-share PIT Research Lake to RWB MCP Harness & F5/F9 UI.

Design guarantees:
- Pure Python stdlib (`sqlite3`, `json`, `math`, `os`, `pathlib`) — adds ZERO dependencies to RWB web runtime.
- Strictly read-only (`mode=ro`) and fail-closed when the external lake is unmounted or uninitialized.
- Strictly Point-in-Time: reads precomputed PIT tables (`market_regime_daily`, `pattern_probability_cards`,
  `pattern_events_pit`, `waves_dual_level`, `financials_pit`, `holder_count_pit`, `dragon_tiger_pit`,
  `wisdom_verification_cards`) without any look-ahead leakage.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
from pathlib import Path
from typing import Any

from core.observability import get_logger

log = get_logger(__name__)

DEFAULT_PIT_LAKE_ROOT = Path("/Volumes/WorkDisk/Data/RWB/a_share_research_lake")
_SYMBOL_RE = re.compile(r"^[0-9A-Za-z._-]{2,20}$")


def resolve_lake_root() -> Path:
    env_root = os.environ.get("RWB_PIT_LAKE_ROOT", "").strip()
    return Path(env_root) if env_root else DEFAULT_PIT_LAKE_ROOT


def _open_ro(db_path: Path) -> sqlite3.Connection | None:
    if not db_path.exists():
        return None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
        conn.row_factory = sqlite3.Row
        return conn
    except sqlite3.Error as exc:
        log.warning("pit_lake_open_failed", path=str(db_path), error=str(exc))
        return None


def _lake_unavailable(detail: str = "pit_lake_not_found") -> dict[str, Any]:
    return {
        "available": False,
        "reason": detail,
        "lake_root": str(resolve_lake_root()),
    }


def _normalize_symbol(symbol: str) -> str:
    s = str(symbol or "").strip().upper()
    if not s or not _SYMBOL_RE.fullmatch(s):
        raise ValueError("invalid_symbol")
    if "." not in s and len(s) == 6 and s.isdigit():
        if s.startswith(("60", "68", "90")):
            return f"{s}.SH"
        if s.startswith(("00", "30", "20")):
            return f"{s}.SZ"
        if s.startswith(("92", "8", "4")):
            return f"{s}.BJ"
    return s


def pit_allocate() -> dict[str, Any]:
    """L1-L3 weekly macro regime, electric-fan rotation speed, style seesaw & 3-tier allocation guidance."""
    root = resolve_lake_root()
    conn = _open_ro(root / "lake" / "research.sqlite3")
    if conn is None:
        return _lake_unavailable()
    try:
        r = conn.execute(
            "SELECT * FROM market_regime_daily ORDER BY trade_date DESC LIMIT 1"
        ).fetchone()
        if r is None:
            return _lake_unavailable("market_regime_empty")

        etf_rows = conn.execute("""
            SELECT symbol, name, trade_date, close
            FROM index_daily_bars
            WHERE kind = 'etf' AND symbol IN ('510300.SH','159915.SZ','510880.SH','511010.SH','518880.SH')
            ORDER BY symbol, trade_date DESC
            """).fetchall()
    finally:
        conn.close()

    by_etf: dict[str, list[sqlite3.Row]] = {}
    for row in etf_rows:
        lst = by_etf.setdefault(row["symbol"], [])
        if len(lst) < 65:
            lst.append(row)

    etf_trends: dict[str, Any] = {}
    for sym, rows in by_etf.items():
        if len(rows) >= 21:
            closes = [float(x["close"]) for x in rows if x["close"] is not None]
            if len(closes) >= 21:
                ma60 = sum(closes[:60]) / min(60, len(closes))
                ret20 = (closes[0] / closes[20] - 1.0) * 100.0 if closes[20] > 0 else 0.0
                etf_trends[sym] = {
                    "name": rows[0]["name"],
                    "as_of": rows[0]["trade_date"],
                    "close": round(closes[0], 4),
                    "above_ma60": bool(closes[0] > ma60),
                    "ret20_pct": round(ret20, 2),
                }

    regime = str(r["regime_label"])
    fan = float(r["fan_rotation_speed"]) if r["fan_rotation_speed"] is not None else 50.0
    bub = float(r["bubble_temp_score"]) if r["bubble_temp_score"] is not None else 50.0
    g_vs_v = float(r["growth_vs_value_20d"]) if r["growth_vs_value_20d"] is not None else 0.0
    gold_up = etf_trends.get("518880.SH", {}).get("above_ma60", False)

    if regime == "bull" and bub < 85:
        cons = {
            "权益(红利+300)": "35%",
            "国债ETF": "40%",
            "黄金ETF": "20%" if gold_up else "10%",
            "现金": "5%" if gold_up else "15%",
        }
        bal = {
            "权益(成长+红利+300)": "70%",
            "国债ETF": "15%",
            "黄金ETF": "15%" if gold_up else "5%",
            "现金": "0%" if gold_up else "10%",
        }
        agg = {
            "权益(高弹性成长/主线)": "85%",
            "黄金ETF": "15%" if gold_up else "0%",
            "现金": "0%" if gold_up else "15%",
        }
    elif regime == "range":
        cons = {
            "权益(红利底仓)": "15%",
            "国债ETF": "55%",
            "黄金ETF": "22%" if gold_up else "10%",
            "现金": "8%" if gold_up else "20%",
        }
        bal = {
            "权益(红利+细分真龙头哑铃)": "45%",
            "国债ETF": "30%",
            "黄金ETF": "20%" if gold_up else "10%",
            "现金": "5%" if gold_up else "15%",
        }
        agg = {
            "权益(精选波段龙头)": "60%",
            "黄金ETF": "25%" if gold_up else "10%",
            "现金": "15%" if gold_up else "30%",
        }
    else:
        cons = {
            "权益": "0%~5%",
            "国债ETF": "65%",
            "黄金ETF": "22%" if gold_up else "8%",
            "现金": "10%~25%",
        }
        bal = {
            "权益(仅高股息防御)": "10%",
            "国债ETF": "55%",
            "黄金ETF": "25%" if gold_up else "10%",
            "现金": "10%~25%",
        }
        agg = {
            "权益": "0%~15% 严格空仓/轻仓",
            "国债ETF": "30%",
            "黄金ETF": "35%" if gold_up else "0%",
            "现金": "35%~55%",
        }

    receipt_path = root / "runs" / "latest_pipeline_receipt.json"
    decay = None
    tiers_summary = None
    if receipt_path.exists():
        try:
            rec = json.loads(receipt_path.read_text(encoding="utf-8"))
            decay = rec.get("decay_monitor")
            tiers_summary = rec.get("tiers_summary")
        except (OSError, json.JSONDecodeError, ValueError, TypeError) as exc:
            log.warning("pit_receipt_read_failed", path=str(receipt_path), error=str(exc))

    return {
        "available": True,
        "as_of_date": r["trade_date"],
        "market_state": {
            "regime": regime,
            "trend_score": (
                round(float(r["trend_score"]), 1) if r["trend_score"] is not None else None
            ),
            "sentiment_phase": r["sentiment_phase"],
            "fan_rotation_speed": round(fan, 1),
            "fan_assessment": (
                "高速电风扇无主线期(严禁高频追涨行业轮动，宜低吸或退守宽基/红利/债)"
                if fan >= 78
                else "正常主线可跟踪区间"
            ),
            "bubble_temp_score": round(bub, 1),
            "erp_spread": round(float(r["erp_spread"]), 2) if r["erp_spread"] is not None else None,
            "growth_vs_value_20d_pct": round(g_vs_v, 2),
            "style_seesaw": (
                "成长显著占优"
                if g_vs_v >= 4.0
                else ("价值/红利显著占优(避险跷跷板)" if g_vs_v <= -4.0 else "成长与价值均衡拉锯")
            ),
        },
        "weekly_allocation_guidance": {
            "稳健低波类": cons,
            "平衡波段类": bal,
            "高波进攻类": agg,
        },
        "core_etf_trends": etf_trends,
        "decay_monitor": decay,
        "tiers_backtest_summary": tiers_summary,
    }


def pit_query_stock_waves(
    symbol: str, *, limit_trend: int = 24, limit_short: int = 16
) -> dict[str, Any]:
    """Query strictly PIT dual-level wave attribution timeline for any listed A-share."""
    sym = _normalize_symbol(symbol)
    root = resolve_lake_root()
    conn = _open_ro(root / "lake" / "research.sqlite3")
    if conn is None:
        return _lake_unavailable()
    try:
        u = conn.execute(
            "SELECT symbol, name, board_type, sector_sw1, tag FROM stock_universe WHERE symbol = ?",
            (sym,),
        ).fetchone()
        rows = conn.execute(
            """
            SELECT level, direction, t_start, t_end, trading_days, start_price, end_price,
                   ret_total, ret_market_beta, ret_industry_beta, ret_alpha,
                   regime_at_start, era_id, dominant_drivers_json, capital_type,
                   is_signal_led, confidence
            FROM waves_dual_level
            WHERE symbol = ?
            ORDER BY t_start DESC
            """,
            (sym,),
        ).fetchall()
    finally:
        conn.close()

    if not rows:
        return {
            "available": True,
            "symbol": sym,
            "found": False,
            "total_waves": 0,
            "trend_waves": [],
            "short_impulse_waves": [],
        }

    def _fmt(r: sqlite3.Row) -> dict[str, Any]:
        return {
            "level": r["level"],
            "direction": r["direction"],
            "t_start": r["t_start"],
            "t_end": r["t_end"],
            "trading_days": int(r["trading_days"]),
            "ret_total_pct": round(float(r["ret_total"]) * 100.0, 1),
            "ret_market_beta_pct": (
                round(float(r["ret_market_beta"]) * 100.0, 1)
                if r["ret_market_beta"] is not None
                else None
            ),
            "ret_industry_beta_pct": (
                round(float(r["ret_industry_beta"]) * 100.0, 1)
                if r["ret_industry_beta"] is not None
                else None
            ),
            "ret_alpha_pct": (
                round(float(r["ret_alpha"]) * 100.0, 1) if r["ret_alpha"] is not None else None
            ),
            "regime_at_start": r["regime_at_start"],
            "era_id": r["era_id"],
            "capital_type": r["capital_type"],
            "signal_led": bool(r["is_signal_led"]),
            "confidence": round(float(r["confidence"]), 2) if r["confidence"] is not None else None,
            "drivers": json.loads(r["dominant_drivers_json"]) if r["dominant_drivers_json"] else [],
        }

    trend = [_fmt(r) for r in rows if r["level"] == "trend"][:limit_trend]
    short = [_fmt(r) for r in rows if r["level"] == "short"][:limit_short]
    return {
        "available": True,
        "found": True,
        "symbol": sym,
        "name": u["name"] if u else sym,
        "board": u["board_type"] if u else "MAIN",
        "sector": u["sector_sw1"] if u else "",
        "total_waves": len(rows),
        "trend_waves": trend,
        "short_impulse_waves": short,
    }


def pit_diagnose_stock(symbol: str) -> dict[str, Any]:
    """L4 single-stock short/medium/long PIT diagnosis card + recent patterns + valuation/holder history."""
    sym = _normalize_symbol(symbol)
    root = resolve_lake_root()
    conn = _open_ro(root / "lake" / "research.sqlite3")
    if conn is None:
        return _lake_unavailable()
    try:
        u = conn.execute(
            "SELECT symbol, name, board_type, sector_sw1, tag FROM stock_universe WHERE symbol = ?",
            (sym,),
        ).fetchone()
        bars = conn.execute(
            """
            SELECT trade_date, open, high, low, close, close_qfq, volume, turnover_rate_pct, pct_chg, pe_ttm, pb_mrq, ps_ttm
            FROM stock_daily_bars
            WHERE symbol = ?
            ORDER BY trade_date DESC
            LIMIT 260
            """,
            (sym,),
        ).fetchall()
        if not bars:
            return {
                "available": True,
                "found": False,
                "symbol": sym,
                "reason": "symbol_bars_not_synced",
            }

        latest_date = str(bars[0]["trade_date"])
        reg = conn.execute(
            "SELECT * FROM market_regime_daily ORDER BY trade_date DESC LIMIT 1"
        ).fetchone()
        fin_rows = conn.execute(
            """
            SELECT stat_date, available_at, report_type, roe_avg, yoy_ni, eps_ttm, cash_div_ps, forecast_type, forecast_chg_up
            FROM financials_pit
            WHERE symbol = ? AND available_at <= ?
            ORDER BY available_at DESC
            LIMIT 24
            """,
            (sym, latest_date),
        ).fetchall()
        hld_rows = conn.execute(
            """
            SELECT stat_date, available_at, holder_count, holder_chg_pct, avg_shares
            FROM holder_count_pit
            WHERE symbol = ? AND available_at <= ?
            ORDER BY stat_date DESC
            LIMIT 12
            """,
            (sym, latest_date),
        ).fetchall()
        lhb_rows = conn.execute(
            """
            SELECT trade_date, net_buy, turnover_pct, reason, interpretation
            FROM dragon_tiger_pit
            WHERE symbol = ?
            ORDER BY trade_date DESC
            LIMIT 15
            """,
            (sym,),
        ).fetchall()
        # Recent triggered pattern events (last 10 trading days) joined with global probability cards
        recent_dates = [str(b["trade_date"]) for b in bars[:10]]
        min_recent = recent_dates[-1]
        pat_rows = conn.execute(
            """
            SELECT e.trade_date, e.pattern_id, e.category, e.direction,
                   e.chip_profit_frac, e.chip_conc90, e.details_json,
                   c.pattern_name, c.sample_count, c.win_rate_20d, c.win_rate_60d,
                   c.barrier_success_prob, c.barrier_fail_prob, c.oos_stability_pass
            FROM pattern_events_pit e
            LEFT JOIN pattern_probability_cards c ON e.pattern_id = c.pattern_id
            WHERE e.symbol = ? AND e.trade_date >= ?
            ORDER BY e.trade_date DESC, c.barrier_success_prob DESC
            LIMIT 16
            """,
            (sym, min_recent),
        ).fetchall()
        # Latest chip metrics from most recent pattern event or wave snapshot
        last_evt = conn.execute(
            "SELECT trade_date, chip_profit_frac, chip_conc90, details_json FROM pattern_events_pit WHERE symbol = ? ORDER BY trade_date DESC LIMIT 1",
            (sym,),
        ).fetchone()
        # Downsampled quarterly valuation history (strictly PIT)
        val_hist = conn.execute(
            """
            SELECT trade_date, close, pe_ttm, pb_mrq, ps_ttm
            FROM stock_daily_bars
            WHERE symbol = ? AND (substr(trade_date, 9, 2) IN ('28','29','30','31') OR trade_date = ?)
            ORDER BY trade_date DESC
            LIMIT 60
            """,
            (sym, latest_date),
        ).fetchall()
    finally:
        conn.close()

    closes = [float(b["close_qfq"] or b["close"]) for b in bars if (b["close_qfq"] or b["close"])]
    close_now = float(bars[0]["close"])
    close_qfq_now = closes[0]
    ma20 = sum(closes[:20]) / min(20, len(closes))
    ma60 = sum(closes[:60]) / min(60, len(closes))
    std20 = (sum((x - ma20) ** 2 for x in closes[:20]) / max(1, min(20, len(closes)))) ** 0.5
    # Convert qfq MA/BOLL back to raw display scale
    raw_scale = close_now / close_qfq_now if close_qfq_now > 0 else 1.0
    ma20_raw = ma20 * raw_scale
    ma60_raw = ma60 * raw_scale
    b_up_raw = (ma20 + 2.0 * std20) * raw_scale
    b_lo_raw = (ma20 - 2.0 * std20) * raw_scale

    # Latest PIT ROE & YOY
    latest_roe = None
    latest_yoy = None
    for f in fin_rows:
        if latest_roe is None and f["report_type"] == "profit" and f["roe_avg"] is not None:
            latest_roe = round(float(f["roe_avg"]) * 100.0, 1)
        if latest_yoy is None and f["report_type"] == "growth" and f["yoy_ni"] is not None:
            latest_yoy = round(float(f["yoy_ni"]) * 100.0, 1)

    pe = float(bars[0]["pe_ttm"]) if bars[0]["pe_ttm"] is not None else None
    pb = float(bars[0]["pb_mrq"]) if bars[0]["pb_mrq"] is not None else None
    ps = float(bars[0]["ps_ttm"]) if bars[0]["ps_ttm"] is not None else None

    chip_prof = None
    chip_conc = None
    chip_over = None
    if last_evt is not None:
        if last_evt["chip_profit_frac"] is not None:
            chip_prof = round(float(last_evt["chip_profit_frac"]) * 100.0, 1)
        if last_evt["chip_conc90"] is not None:
            chip_conc = round(float(last_evt["chip_conc90"]) * 100.0, 1)
        if last_evt["details_json"]:
            try:
                ov = json.loads(last_evt["details_json"]).get("chip_overhead")
                if ov is not None:
                    chip_over = round(float(ov) * 100.0, 1)
            except (json.JSONDecodeError, ValueError, TypeError, AttributeError) as exc:
                log.warning("pit_event_details_parse_failed", symbol=sym, error=str(exc))

    regime = str(reg["regime_label"]) if reg else "range"
    fan = (
        round(float(reg["fan_rotation_speed"]), 1)
        if (reg and reg["fan_rotation_speed"] is not None)
        else None
    )
    recent_30d_cutoff = str(bars[min(22, len(bars) - 1)]["trade_date"])
    lhb_30d = sum(1 for x in lhb_rows if str(x["trade_date"]) >= recent_30d_cutoff)

    recent_patterns = []
    seen_pid = set()
    for p in pat_rows:
        if p["pattern_id"] in seen_pid:
            continue
        seen_pid.add(p["pattern_id"])
        recent_patterns.append(
            {
                "trade_date": p["trade_date"],
                "pattern_id": p["pattern_id"],
                "name": p["pattern_name"] or p["pattern_id"],
                "category": p["category"],
                "direction": p["direction"],
                "sample_count": int(p["sample_count"]) if p["sample_count"] is not None else 0,
                "hist_20d_win_pct": (
                    round(float(p["win_rate_20d"]) * 100.0, 1)
                    if p["win_rate_20d"] is not None
                    else None
                ),
                "hist_60d_win_pct": (
                    round(float(p["win_rate_60d"]) * 100.0, 1)
                    if p["win_rate_60d"] is not None
                    else None
                ),
                "barrier_success_pct": (
                    round(float(p["barrier_success_prob"]) * 100.0, 1)
                    if p["barrier_success_prob"] is not None
                    else None
                ),
                "barrier_fail_pct": (
                    round(float(p["barrier_fail_prob"]) * 100.0, 1)
                    if p["barrier_fail_prob"] is not None
                    else None
                ),
                "oos_stable": bool(p["oos_stability_pass"]),
            }
        )

    short_overbought = close_now >= b_up_raw * 0.995
    short_oversold = close_now <= b_lo_raw * 1.005
    short_verdict = (
        "短期接近/突破布林上轨过热，谨防获利盘兑现"
        if short_overbought
        else (
            "短期回落至布林下轨超卖区，等待放量阳线或底背离确认"
            if short_oversold
            else (
                "短期站上布林中轨偏强运行"
                if close_now >= ma20_raw
                else "短期受压于布林中轨下方，宜观望等待"
            )
        )
    )
    med_trap = (chip_over is not None and chip_over >= 38.0) and (close_now < ma60_raw)
    med_bull = (close_now >= ma60_raw) and (chip_over is None or chip_over <= 25.0)
    med_verdict = (
        "中期站稳 MA60 且上方套牢压力轻，具备波段顺势基础"
        if med_bull
        else (
            "中期上方套牢筹码沉重（易触发解套抛压/死亡循环），须等缩量换手出清"
            if med_trap
            else "中期箱体震荡蓄势期，按上下沿纪律观察"
        )
    )
    long_good = (latest_roe is not None and latest_roe >= 12.0) and (
        pe is not None and 0 < pe <= 35.0
    )
    long_verdict = (
        f"长期基本面与估值有锚（ROE {latest_roe}% / PE {pe:.1f}），具备底仓研究价值"
        if long_good
        else f"长期估值/盈利偏博弈或周期波动（ROE {latest_roe if latest_roe is not None else '—'}% / 净利同比 {latest_yoy if latest_yoy is not None else '—'}% / PE {round(pe,1) if pe else '—'}）"
    )

    bull_pats = [p for p in recent_patterns if p["direction"] == "bullish"]
    warn_pats = [p for p in recent_patterns if p["direction"] == "warning"]
    if warn_pats or (short_overbought and (chip_prof or 0) >= 88.0):
        headline = "超买过热/筹码拥挤（警惕卖点或移动止盈）"
        tone = "warning"
        action = "分批锁利，推荐执行 -10% 移动止盈（历史实证盈亏比 2.77）"
        pos_cap = "降仓至轻仓"
    elif med_trap or regime == "bear":
        headline = "情绪退潮/上方套牢沉重（坚决等待不接飞刀）"
        tone = "danger"
        action = f"观望等待：直到① 放量站稳 MA60({ma60_raw:.2f}) ② 上方套牢压力回落至 25% 以下 ③ 大盘脱离熊市"
        pos_cap = "0% 观望"
    elif bull_pats and med_bull and not short_overbought:
        headline = "高概率右侧买点/趋势共振"
        tone = "success"
        action = f"可分批右侧参与，移动止盈 -10% / 逻辑证伪止损位 {max(ma20_raw * 0.96, close_now * 0.90):.2f}"
        pos_cap = "标准波段仓(单票 ≤ 10%~15%)" if long_good else "轻中仓博弈(单票 ≤ 6%~8%)"
    else:
        headline = "箱体震荡行情（耐心等待更优节点）"
        tone = "neutral"
        action = f"耐心观察：关注放量站稳中轨({ma20_raw:.2f})或回踩下轨({b_lo_raw:.2f})企稳"
        pos_cap = "观望/维持底仓"

    waves_info = pit_query_stock_waves(sym, limit_trend=12, limit_short=10)
    return {
        "available": True,
        "found": True,
        "symbol": sym,
        "name": u["name"] if u else sym,
        "board": u["board_type"] if u else "MAIN",
        "sector": u["sector_sw1"] if u else "",
        "as_of_date": latest_date,
        "close": round(close_now, 2),
        "headline_status": headline,
        "headline_tone": tone,
        "market_context": {
            "regime": regime,
            "sentiment_phase": reg["sentiment_phase"] if reg else "unknown",
            "fan_rotation_speed": fan,
        },
        "three_horizon_verdict": {
            "short_term_1_15d": short_verdict,
            "medium_term_1_6m": med_verdict,
            "long_term_6m_2y": long_verdict,
        },
        "key_pit_metrics": {
            "pe_ttm": round(pe, 2) if pe is not None else None,
            "pb_mrq": round(pb, 2) if pb is not None else None,
            "ps_ttm": round(ps, 2) if ps is not None else None,
            "latest_pit_roe_pct": latest_roe,
            "latest_pit_yoy_ni_pct": latest_yoy,
            "chip_profit_pct": chip_prof,
            "chip_overhead_pressure_pct": chip_over,
            "chip_conc90_pct": chip_conc,
            "ma20": round(ma20_raw, 2),
            "ma60": round(ma60_raw, 2),
            "boll": {
                "lower": round(b_lo_raw, 2),
                "mid": round(ma20_raw, 2),
                "upper": round(b_up_raw, 2),
            },
            "recent_30d_lhb_hits": int(lhb_30d),
        },
        "recent_patterns": recent_patterns,
        "action_and_risk_plan": {
            "suggested_action": action,
            "position_cap": pos_cap,
        },
        "waves": {
            "total_waves": waves_info.get("total_waves", 0),
            "trend_waves": waves_info.get("trend_waves", []),
            "short_impulse_waves": waves_info.get("short_impulse_waves", []),
        },
        "valuation_history": [
            {
                "trade_date": v["trade_date"],
                "close": round(float(v["close"]), 2) if v["close"] is not None else None,
                "pe_ttm": round(float(v["pe_ttm"]), 2) if v["pe_ttm"] is not None else None,
                "pb_mrq": round(float(v["pb_mrq"]), 2) if v["pb_mrq"] is not None else None,
                "ps_ttm": round(float(v["ps_ttm"]), 2) if v["ps_ttm"] is not None else None,
            }
            for v in reversed(val_hist)
        ],
        "holder_history": [
            {
                "stat_date": h["stat_date"],
                "available_at": h["available_at"],
                "holder_count": int(h["holder_count"]) if h["holder_count"] is not None else None,
                "holder_chg_pct": (
                    round(float(h["holder_chg_pct"]), 2)
                    if h["holder_chg_pct"] is not None
                    else None
                ),
            }
            for h in hld_rows
        ],
        "disclaimer": "本模块基于本地严格 PIT 实证仓统计概率，仅供投研参考，不构成收益承诺。",
    }


def pit_pattern_probabilities(
    *,
    category: str | None = None,
    direction: str | None = None,
    pattern_id: str | None = None,
    query: str | None = None,
) -> dict[str, Any]:
    """Query the 42 PIT technical pattern / BOLL / chip / F5-indicator probability cards."""
    root = resolve_lake_root()
    conn = _open_ro(root / "lake" / "research.sqlite3")
    if conn is None:
        return _lake_unavailable()
    try:
        clauses = ["1=1"]
        params: list[Any] = []
        if category:
            clauses.append("category = ?")
            params.append(category)
        if direction:
            clauses.append("direction = ?")
            params.append(direction)
        if pattern_id:
            clauses.append("pattern_id = ?")
            params.append(pattern_id)
        if query:
            clauses.append("(pattern_name LIKE ? OR pattern_id LIKE ?)")
            like = f"%{query.strip()}%"
            params.extend([like, like])
        rows = conn.execute(
            f"SELECT * FROM pattern_probability_cards WHERE {' AND '.join(clauses)} ORDER BY barrier_success_prob DESC",
            params,
        ).fetchall()
    finally:
        conn.close()

    items = []
    for r in rows:
        items.append(
            {
                "pattern_id": r["pattern_id"],
                "pattern_name": r["pattern_name"],
                "category": r["category"],
                "direction": r["direction"],
                "sample_count": int(r["sample_count"]),
                "stock_count": int(r["stock_count"]),
                "era_span": r["era_span"],
                "win_rate_20d_pct": (
                    round(float(r["win_rate_20d"]) * 100.0, 1)
                    if r["win_rate_20d"] is not None
                    else None
                ),
                "win_rate_60d_pct": (
                    round(float(r["win_rate_60d"]) * 100.0, 1)
                    if r["win_rate_60d"] is not None
                    else None
                ),
                "avg_ret_60d_pct": (
                    round(float(r["avg_ret_60d"]) * 100.0, 2)
                    if r["avg_ret_60d"] is not None
                    else None
                ),
                "barrier_success_pct": (
                    round(float(r["barrier_success_prob"]) * 100.0, 1)
                    if r["barrier_success_prob"] is not None
                    else None
                ),
                "barrier_fail_pct": (
                    round(float(r["barrier_fail_prob"]) * 100.0, 1)
                    if r["barrier_fail_prob"] is not None
                    else None
                ),
                "barrier_dissipation_pct": (
                    round(float(r["barrier_dissipation_prob"]) * 100.0, 1)
                    if r["barrier_dissipation_prob"] is not None
                    else None
                ),
                "payoff_ratio": (
                    round(float(r["payoff_ratio"]), 2) if r["payoff_ratio"] is not None else None
                ),
                "oos_stable": bool(r["oos_stability_pass"]),
                "regime_matrix": (
                    json.loads(r["regime_matrix_json"]) if r["regime_matrix_json"] else {}
                ),
                "seven_dim_lift": (
                    json.loads(r["seven_dim_lift_json"]) if r["seven_dim_lift_json"] else {}
                ),
            }
        )
    return {"available": True, "total": len(items), "items": items}


def pit_industry_cycles() -> dict[str, Any]:
    """Query 31 SW1 industry latest momentum/trends + commodity cycle lead-lag playbook summary."""
    root = resolve_lake_root()
    conn = _open_ro(root / "lake" / "research.sqlite3")
    if conn is None:
        return _lake_unavailable()
    try:
        rows = conn.execute("""
            SELECT symbol, name, trade_date, close
            FROM index_daily_bars
            WHERE kind = 'sw1'
            ORDER BY symbol, trade_date DESC
            """).fetchall()
    finally:
        conn.close()

    by_sw: dict[str, list[sqlite3.Row]] = {}
    for r in rows:
        lst = by_sw.setdefault(r["symbol"], [])
        if len(lst) < 65:
            lst.append(r)

    sw_list = []
    for sym, rlist in by_sw.items():
        closes = [float(x["close"]) for x in rlist if x["close"] is not None]
        if len(closes) >= 21:
            ret20 = (closes[0] / closes[20] - 1.0) * 100.0 if closes[20] > 0 else 0.0
            ret60 = (closes[0] / closes[min(60, len(closes) - 1)] - 1.0) * 100.0
            ma60 = sum(closes[:60]) / min(60, len(closes))
            sw_list.append(
                {
                    "symbol": sym,
                    "name": rlist[0]["name"],
                    "as_of": rlist[0]["trade_date"],
                    "ret20_pct": round(ret20, 2),
                    "ret60_pct": round(ret60, 2),
                    "above_ma60": bool(closes[0] > ma60),
                }
            )
    sw_list.sort(key=lambda x: x["ret20_pct"], reverse=True)
    return {
        "available": True,
        "sw1_count": len(sw_list),
        "sw1_momentum_ranked": sw_list,
    }


def pit_wisdom_audit(
    *,
    source_type: str | None = None,
    grade: str | None = None,
    query: str | None = None,
    limit: int = 30,
) -> dict[str, Any]:
    """Query verified broker reports, 33 investment masters, 10 classic books, and XHS social KOL audit cards."""
    root = resolve_lake_root()
    conn = _open_ro(root / "knowledge" / "knowledge.sqlite3")
    if conn is None:
        return _lake_unavailable("knowledge_db_not_found")
    try:
        clauses = ["1=1"]
        params: list[Any] = []
        if source_type:
            clauses.append("source_type = ?")
            params.append(source_type)
        if grade:
            clauses.append("conclusion_grade = ?")
            params.append(grade)
        if query:
            like = f"%{query.strip()}%"
            clauses.append("(title LIKE ? OR author_or_broker LIKE ? OR logic_chain LIKE ?)")
            params.extend([like, like, like])
        lim = max(1, min(int(limit), 100))
        total = int(
            conn.execute(
                f"SELECT COUNT(*) FROM wisdom_verification_cards WHERE {' AND '.join(clauses)}",
                params,
            ).fetchone()[0]
        )
        rows = conn.execute(
            f"""
            SELECT card_id, source_type, title, author_or_broker, published_at,
                   sector_or_topic, logic_chain, pit_test_result_json, framework_grade, conclusion_grade
            FROM wisdom_verification_cards
            WHERE {' AND '.join(clauses)}
            ORDER BY updated_at DESC, card_id ASC
            LIMIT ?
            """,
            [*params, lim],
        ).fetchall()
    finally:
        conn.close()

    items = [
        {
            "card_id": r["card_id"],
            "source_type": r["source_type"],
            "title": r["title"],
            "author_or_broker": r["author_or_broker"],
            "published_at": r["published_at"],
            "sector_or_topic": r["sector_or_topic"],
            "logic_chain": r["logic_chain"],
            "pit_test_result": (
                json.loads(r["pit_test_result_json"]) if r["pit_test_result_json"] else {}
            ),
            "framework_grade": r["framework_grade"],
            "conclusion_grade": r["conclusion_grade"],
        }
        for r in rows
    ]
    return {"available": True, "total_matching": total, "returned": len(items), "items": items}
