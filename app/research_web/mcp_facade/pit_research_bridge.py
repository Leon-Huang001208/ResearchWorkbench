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
import re
import sqlite3
from functools import wraps
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ..datahub import pit_facade

log = get_logger(__name__)

DEFAULT_PIT_LAKE_ROOT = pit_facade.DEFAULT_ROOT
_SYMBOL_RE = re.compile(r"^[0-9A-Za-z._-]{2,20}$")
_ST_NAME_PREFIX_RE = re.compile(r"^(?:\*?S?ST|退市)", re.IGNORECASE)


def resolve_lake_root() -> Path:
    return pit_facade.select_root()


def _open_ro(db_path: Path) -> sqlite3.Connection | None:
    pit_facade.check_private_path(db_path)
    if not db_path.is_file():
        return None
    return pit_facade.open_readonly(db_path)


def _lake_unavailable(detail: str = "pit_lake_not_found") -> dict[str, Any]:
    return {"available": False, "reason": detail}


def _lake_read(func):
    @wraps(func)
    def read(*args, **kwargs):
        try:
            return func(*args, **kwargs)
        except pit_facade.LakeDenied:
            log.warning("pit_lake_denied")
            return _lake_unavailable("pit_lake_forbidden")
        except (sqlite3.Error, OSError) as exc:
            log.warning("pit_lake_read_failed", error_type=type(exc).__name__)
            return _lake_unavailable("pit_lake_read_error")

    return read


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


@_lake_read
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

    if regime in {"bull", "bull_main_wave"} and bub < 85:
        cons = {
            "权益(红利+300)": "35%",
            "国债ETF": "40%",
            "黄金ETF": "20%" if gold_up else "10%",
            "现金": "5%" if gold_up else "15%",
        }
        bal = {
            "权益(成长+红利+300)": "68%",
            "国债ETF": "17%",
            "黄金ETF": "15%" if gold_up else "5%",
            "现金": "0%" if gold_up else "10%",
        }
        agg = {
            "权益(高波右侧主升浪)": "90%~96%",
            "黄金ETF": "10%" if gold_up else "0%",
            "现金/债盾": "0%" if gold_up else "10%",
        }
    elif regime in {"range", "range_chop", "rebound_rotation"} and bub < 85:
        is_rebound = regime == "rebound_rotation"
        cons = {
            "权益(红利底仓)": "20%" if is_rebound else "15%",
            "国债ETF": "50%" if is_rebound else "55%",
            "黄金ETF": "22%" if gold_up else "10%",
            "现金": "8%" if gold_up else "20%",
        }
        bal = {
            "权益(红利+细分真龙头哑铃)": "52%" if is_rebound else "45%",
            "国债ETF": "26%" if is_rebound else "30%",
            "黄金ETF": "18%" if gold_up else "10%",
            "现金": "4%" if gold_up else "15%",
        }
        agg = {
            "权益(右侧弹性/主线龙头)": "75%~82%" if is_rebound else "60%",
            "黄金ETF": "15%" if (is_rebound and gold_up) else ("20%" if gold_up else "10%"),
            "现金/债盾": "10%" if is_rebound else ("20%" if gold_up else "30%"),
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
    if pit_facade.private_home() is None and receipt_path.exists():
        try:
            rec = json.loads(receipt_path.read_text(encoding="utf-8"))
            if not isinstance(rec, dict):
                raise TypeError("invalid_pit_receipt")
            decay = rec.get("decay_monitor")
            tiers_summary = rec.get("tiers_summary")
        except (OSError, json.JSONDecodeError, ValueError, TypeError) as exc:
            log.warning("pit_receipt_read_failed", error_type=type(exc).__name__)

    meta_schedule = _read_meta_regime_schedule_from_conn(conn=None, root=root)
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
        "meta_regime_schedule": meta_schedule,
    }


@_lake_read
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


@_lake_read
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
            SELECT trade_date, open, high, low, close, close_qfq, volume, turnover_rate_pct, pct_chg, pe_ttm, pb_mrq, ps_ttm, is_st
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
            "SELECT * FROM market_regime_daily WHERE trade_date <= ? ORDER BY trade_date DESC LIMIT 1",
            (latest_date,),
        ).fetchone()
        fin_rows = conn.execute(
            """
            SELECT stat_date, available_at, report_type, roe_avg, yoy_ni, eps_ttm, cash_div_ps, forecast_type, forecast_chg_up
            FROM financials_pit
            WHERE symbol = ? AND available_at <= ?
            ORDER BY available_at DESC, stat_date DESC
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
            WHERE symbol = ? AND trade_date <= ?
            ORDER BY trade_date DESC
            LIMIT 15
            """,
            (sym, latest_date),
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
            WHERE e.symbol = ? AND e.trade_date >= ? AND e.trade_date <= ?
            ORDER BY e.trade_date DESC, c.barrier_success_prob DESC
            LIMIT 16
            """,
            (sym, min_recent, latest_date),
        ).fetchall()
        # Latest chip metrics from most recent pattern event or wave snapshot
        last_evt = conn.execute(
            "SELECT trade_date, chip_profit_frac, chip_conc90, details_json FROM pattern_events_pit WHERE symbol = ? AND trade_date <= ? ORDER BY trade_date DESC LIMIT 1",
            (sym, latest_date),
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
        sector_name = str(u["sector_sw1"]).strip() if (u and u["sector_sw1"]) else ""
        sw_rows: list[sqlite3.Row] = []
        if sector_name:
            sw_rows = conn.execute(
                """
                SELECT trade_date, close
                FROM index_daily_bars
                WHERE kind = 'sw1' AND name = ? AND trade_date <= ?
                ORDER BY trade_date DESC
                LIMIT 65
                """,
                (sector_name, latest_date),
            ).fetchall()
        veto_row = None
        try:
            veto_row = conn.execute(
                """
                SELECT trade_date, is_vetoed, veto_reasons_json
                FROM veto_flags_daily
                WHERE symbol = ? AND trade_date <= ?
                ORDER BY trade_date DESC
                LIMIT 1
                """,
                (sym, latest_date),
            ).fetchone()
        except sqlite3.Error:
            veto_row = None
    finally:
        conn.close()

    closes = [
        float(b["close_qfq"] if b["close_qfq"] is not None else b["close"])
        for b in bars
        if (b["close_qfq"] if b["close_qfq"] is not None else b["close"]) is not None
        and float(b["close_qfq"] if b["close_qfq"] is not None else b["close"]) > 0
    ]
    raw_close_candidate = next(
        (float(b["close"]) for b in bars if b["close"] is not None and float(b["close"]) > 0),
        None,
    )
    if not closes or raw_close_candidate is None:
        return {
            "available": True,
            "found": False,
            "symbol": sym,
            "reason": "symbol_bars_invalid",
        }
    close_now = raw_close_candidate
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
                log.warning(
                    "pit_event_details_parse_failed", symbol=sym, error_type=type(exc).__name__
                )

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
    board_type = str(u["board_type"]) if (u and u["board_type"]) else "MAIN"
    stock_name = str(u["name"]) if (u and u["name"]) else sym
    is_st_flag = (
        bool(bars[0]["is_st"])
        or board_type.upper() == "ST"
        or bool(_ST_NAME_PREFIX_RE.match(stock_name.strip()))
    )
    bubble_temp = (
        round(float(reg["bubble_temp_score"]), 1)
        if (reg and reg["bubble_temp_score"] is not None)
        else None
    )

    def _clamp(val: float) -> int:
        return max(5, min(98, round(val)))

    def _stance_for_score(score: int | None) -> str:
        if score is None:
            return "unknown"
        if score >= 65:
            return "bullish"
        if score <= 42:
            return "bearish"
        return "neutral"

    def _ret_pct(series: list[float], lag: int) -> float | None:
        if len(series) <= lag or series[lag] <= 0:
            return None
        return (series[0] / series[lag] - 1.0) * 100.0

    ret5 = _ret_pct(closes, 5)
    ret20 = _ret_pct(closes, 20)
    ret60 = _ret_pct(closes, 60)
    sw_closes = [float(x["close"]) for x in sw_rows if x["close"] is not None]
    sw_ret20 = _ret_pct(sw_closes, 20)
    sw_ret60 = _ret_pct(sw_closes, 60)

    # 01 fundamental
    dim01_score: int | None = None
    dim01_notes: list[str] = []
    if latest_roe is not None or latest_yoy is not None or pe is not None or pb is not None:
        s = 54.0
        if latest_roe is not None:
            s += (
                14
                if latest_roe >= 15
                else (6 if latest_roe >= 8 else (-12 if latest_roe < 0 else -2))
            )
            dim01_notes.append(f"PIT ROE {latest_roe:.1f}%")
        if latest_yoy is not None:
            s += (
                14
                if latest_yoy >= 20
                else (
                    7
                    if latest_yoy >= 5
                    else (-14 if latest_yoy < -15 else -5 if latest_yoy < 0 else 1)
                )
            )
            dim01_notes.append(f"PIT 净利同比 {latest_yoy:+.1f}%")
        if pe is not None and pe > 0:
            s += 6 if pe <= 25 else (-8 if pe >= 80 else 0)
            dim01_notes.append(f"PE {pe:.1f}")
        elif pe is not None and pe < 0:
            s -= 12
            dim01_notes.append(f"PE {pe:.1f}(亏损)")
        if pb is not None and pb > 0:
            dim01_notes.append(f"PB {pb:.2f}")
        if is_st_flag:
            s -= 18
            dim01_notes.append("ST风险警示")
        dim01_score = _clamp(s)

    # 02 prosperity
    dim02_score: int | None = None
    dim02_notes: list[str] = []
    if sw_ret20 is not None or sw_ret60 is not None or ret60 is not None:
        s = 52.0
        if sw_ret20 is not None:
            s += 12 if sw_ret20 >= 8 else (5 if sw_ret20 >= 0 else (-12 if sw_ret20 <= -8 else -5))
            dim02_notes.append(f"{sector_name}20日 {sw_ret20:+.1f}%")
        if sw_ret60 is not None:
            s += 10 if sw_ret60 >= 15 else (4 if sw_ret60 >= 0 else -8)
            dim02_notes.append(f"行业60日 {sw_ret60:+.1f}%")
        if ret60 is not None:
            s += 12 if ret60 >= 15 else (5 if ret60 >= 0 else (-12 if ret60 <= -15 else -4))
            dim02_notes.append(f"个股60日 {ret60:+.1f}%")
        dim02_score = _clamp(s)

    # 03 capital
    latest_hld_chg = (
        round(float(hld_rows[0]["holder_chg_pct"]), 2)
        if (hld_rows and hld_rows[0]["holder_chg_pct"] is not None)
        else None
    )
    dim03_score: int | None = None
    dim03_notes: list[str] = []
    if chip_prof is not None or chip_over is not None or latest_hld_chg is not None or lhb_30d > 0:
        s = 54.0
        if chip_prof is not None:
            s += (
                10
                if 45.0 <= chip_prof <= 85.0
                else (-8 if chip_prof >= 92.0 else (-10 if chip_prof <= 15.0 else 0))
            )
            dim03_notes.append(f"获利筹码 {chip_prof:.1f}%")
        if chip_over is not None:
            s += 12 if chip_over <= 20.0 else (-16 if chip_over >= 38.0 else -4)
            dim03_notes.append(f"套牢压制 {chip_over:.1f}%")
        if chip_conc is not None:
            s += 6 if chip_conc <= 15.0 else 0
            dim03_notes.append(f"90%集中度 {chip_conc:.1f}%")
        if latest_hld_chg is not None:
            s += 8 if latest_hld_chg <= -3.0 else (-6 if latest_hld_chg >= 5.0 else 0)
            dim03_notes.append(f"股东户数 {latest_hld_chg:+.1f}%")
        if lhb_30d > 0:
            dim03_notes.append(f"近30日龙虎榜 {lhb_30d} 次")
        dim03_score = _clamp(s)

    # 04 policy / events
    dim04_score: int | None = None
    dim04_notes: list[str] = []
    latest_fin = fin_rows[0] if fin_rows else None
    latest_wave = (waves_info.get("trend_waves") or [None])[0]
    if latest_fin is not None or latest_wave is not None or is_st_flag:
        s = 54.0
        if latest_fin is not None:
            f_type = str(latest_fin["forecast_type"] or "")
            if any(k in f_type for k in ("预增", "略增", "扭亏", "续盈")):
                s += 14
            elif any(k in f_type for k in ("预减", "略减", "首亏", "续亏")):
                s -= 14
            dim04_notes.append(f"PIT 财报窗口 {latest_fin['available_at']}")
            if f_type:
                dim04_notes.append(f"预告 {f_type}")
        if latest_wave and latest_wave.get("drivers"):
            drivers_str = " / ".join(str(x) for x in latest_wave["drivers"][:2])
            wave_dir = latest_wave.get("direction")
            wave_prefix = (
                "主升归因"
                if wave_dir == "up"
                else ("回撤归因" if wave_dir == "down" else "波段归因")
            )
            dim04_notes.append(f"{wave_prefix} {drivers_str}")
            if wave_dir == "up":
                s += 6
            elif wave_dir == "down":
                s -= 6
        if is_st_flag:
            s -= 22
            dim04_notes.append("ST 特别处理/退市风险约束")
        dim04_score = _clamp(s)

    # 05 sentiment
    dim05_score: int | None = None
    dim05_notes: list[str] = []
    recent60_closes = closes[: min(60, len(closes))]
    pct60 = None
    if len(recent60_closes) >= 2:
        hi60 = max(recent60_closes)
        lo60 = min(recent60_closes)
        if hi60 > lo60:
            pct60 = round(((recent60_closes[0] - lo60) / (hi60 - lo60)) * 100.0)
    if ret5 is not None or ret20 is not None or pct60 is not None:
        s = 52.0
        if ret5 is not None:
            s += 10 if ret5 >= 4 else (4 if ret5 >= 0 else (-10 if ret5 <= -6 else -3))
            dim05_notes.append(f"5日 {ret5:+.1f}%")
        if ret20 is not None:
            s += 12 if ret20 >= 10 else (6 if ret20 >= 2 else (-12 if ret20 <= -10 else -4))
            dim05_notes.append(f"20日 {ret20:+.1f}%")
        if pct60 is not None:
            s += 8 if 40 <= pct60 <= 85 else (-5 if pct60 > 95 else (-7 if pct60 < 20 else 0))
            dim05_notes.append(f"60日分位 {pct60}%")
        if fan is not None:
            if fan >= 80:
                s -= 10
            dim05_notes.append(f"电风扇 {fan:.0f}")
        dim05_score = _clamp(s)

    # 06 technical
    dim06_score: int | None = None
    dim06_notes: list[str] = []
    if len(closes) >= 20:
        s = 52.0
        if close_now >= ma20_raw and close_now >= ma60_raw:
            s += 18
            dim06_notes.append(f"站稳 MA20({ma20_raw:.2f})/MA60({ma60_raw:.2f})")
        elif close_now >= ma20_raw:
            s += 8
            dim06_notes.append(f"站上 MA20({ma20_raw:.2f})")
        else:
            s -= 12
            dim06_notes.append(f"弱于 MA20({ma20_raw:.2f})")
        if bull_pats:
            top_pat = bull_pats[0]
            s += 14
            dim06_notes.append(
                f"形态 {top_pat['name']}(60日胜率{top_pat['hist_60d_win_pct'] if top_pat['hist_60d_win_pct'] is not None else '—'}%)"
            )
        if warn_pats:
            top_warn = warn_pats[0]
            s -= 16
            dim06_notes.append(f"预警 {top_warn['name']}")
        if short_overbought:
            s -= 8
            dim06_notes.append("触及布林上轨")
        dim06_score = _clamp(s)

    # 07 macro_risk
    dim07_score: int | None = None
    dim07_notes: list[str] = []
    max_dd60 = None
    if len(recent60_closes) >= 15:
        chron = list(reversed(recent60_closes))
        peak = chron[0]
        dd_min = 0.0
        for px in chron:
            peak = max(peak, px)
            if peak > 0:
                dd_min = min(dd_min, (px - peak) / peak * 100.0)
        max_dd60 = round(dd_min, 1)
    if max_dd60 is not None or reg is not None:
        s = 70.0
        if regime == "bull":
            s += 10
        elif regime == "bear":
            s -= 26
        dim07_notes.append(f"大盘 {regime}")
        if bubble_temp is not None:
            if bubble_temp >= 85:
                s -= 20
            dim07_notes.append(f"泡沫温度 {bubble_temp:.0f}")
        if max_dd60 is not None:
            s += (
                10
                if max_dd60 >= -8
                else (2 if max_dd60 >= -15 else (-20 if max_dd60 <= -28 else -10))
            )
            dim07_notes.append(f"60日最大回撤 {max_dd60:.1f}%")
        if is_st_flag:
            s -= 18
            dim07_notes.append("ST 波动与退市底线预警")
        elif board_type.upper() == "BJ":
            s -= 4
            dim07_notes.append("北交所 30% 涨跌幅流动性约束")
        dim07_score = _clamp(s)

    pit_dim_rows = [
        ("fundamental", dim01_score, " · ".join(dim01_notes) or "PIT 财务/估值暂缺"),
        ("prosperity", dim02_score, " · ".join(dim02_notes) or "PIT 行业景气序列暂缺"),
        ("capital", dim03_score, " · ".join(dim03_notes) or "PIT 筹码与股东户数暂缺"),
        ("policy", dim04_score, " · ".join(dim04_notes) or "PIT 财报/波段催化暂缺"),
        ("sentiment", dim05_score, " · ".join(dim05_notes) or "PIT 近期量价情绪暂缺"),
        ("technical", dim06_score, " · ".join(dim06_notes) or "PIT 均线与形态序列暂缺"),
        ("macro_risk", dim07_score, " · ".join(dim07_notes) or "PIT 系统性风险样本暂缺"),
    ]
    pit_dimensions: dict[str, dict[str, Any]] = {}
    scored_vals: list[int] = []
    for dim_id, sc, ev in pit_dim_rows:
        if sc is not None:
            scored_vals.append(sc)
        pit_dimensions[dim_id] = {
            "id": dim_id,
            "score": sc,
            "stance": _stance_for_score(sc),
            "evidence": ev,
            "source": "pit_lake",
            "as_of_date": latest_date,
        }
    composite_pit = round(sum(scored_vals) / len(scored_vals)) if scored_vals else None
    latest_era_id = next(
        (w.get("era_id") for w in waves_info.get("trend_waves", []) if w.get("era_id")),
        None,
    )
    wiki_era_slot = {
        "status": "reserved",
        "slot": "research_wiki_era",
        "symbol": sym,
        "sector": sector_name,
        "era_id": latest_era_id,
        "era_label": None,
        "regime_shift_flag": False,
        "summary": None,
        "note": "预留右脑 research-wiki Era 逻辑与 Regime_Shift 摘录插槽（待 Track C 知识图谱挂载）",
    }

    veto_gate = {
        "is_vetoed": bool(veto_row["is_vetoed"]) if veto_row is not None else False,
        "as_of_date": str(veto_row["trade_date"]) if veto_row is not None else latest_date,
        "reasons": (
            json.loads(veto_row["veto_reasons_json"])
            if (veto_row is not None and veto_row["veto_reasons_json"])
            else []
        ),
        "position_rule": (
            "一票否决硬红线触发：强制 0% 仓位禁止入场"
            if (veto_row is not None and bool(veto_row["is_vetoed"]))
            else "通过五大排雷硬红线"
        ),
    }
    meta_schedule = _read_meta_regime_schedule_from_conn(conn=None, root=root)

    return {
        "available": True,
        "found": True,
        "symbol": sym,
        "name": stock_name,
        "board": board_type,
        "is_st": is_st_flag,
        "sector": sector_name,
        "as_of_date": latest_date,
        "close": round(close_now, 2),
        "headline_status": headline,
        "headline_tone": tone,
        "veto_gate": veto_gate,
        "meta_regime_schedule": meta_schedule,
        "market_context": {
            "regime": regime,
            "sentiment_phase": reg["sentiment_phase"] if reg else "unknown",
            "fan_rotation_speed": fan,
            "bubble_temp_score": bubble_temp,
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
        "seven_dim_resonance": {
            "as_of_date": latest_date,
            "composite_score": composite_pit,
            "scored_count": len(scored_vals),
            "total_count": 7,
            "summary_label": headline,
            "summary_tone": tone,
            "dimensions": pit_dimensions,
        },
        "wiki_era_slot": wiki_era_slot,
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


@_lake_read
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


@_lake_read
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
            base60 = closes[min(60, len(closes) - 1)]
            ret60 = (closes[0] / base60 - 1.0) * 100.0 if base60 > 0 else 0.0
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


@_lake_read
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


def _read_meta_regime_schedule_from_conn(
    *,
    conn: sqlite3.Connection | None,
    root: Path,
) -> dict[str, Any] | None:
    """Pure-stdlib reader for latest Meta-Regime dynamic framework schedule."""
    own_conn = conn is None
    db_conn = conn or _open_ro(root / "lake" / "research.sqlite3")
    if db_conn is None:
        return None
    try:
        try:
            sig = db_conn.execute("""
                SELECT trade_date, regime_label, equity_weight, bond_weight, gold_weight, cash_weight, signals_json
                FROM macro_allocation_signals
                ORDER BY trade_date DESC
                LIMIT 1
                """).fetchone()
            if sig is not None and sig["signals_json"]:
                parsed = json.loads(sig["signals_json"])
                if isinstance(parsed, dict) and parsed.get("active_frameworks") is not None:
                    return parsed
        except (sqlite3.Error, json.JSONDecodeError, TypeError, ValueError):
            pass

        # Fallback: compute lightweight schedule directly from market_regime_daily + framework_backtest_ledgers
        try:
            reg = db_conn.execute(
                "SELECT * FROM market_regime_daily ORDER BY trade_date DESC LIMIT 1"
            ).fetchone()
            ledgers = db_conn.execute("""
                SELECT framework_id, as_of_date, oos_cagr, oos_sharpe, oos_max_dd, quant_audit_pass, details_json
                FROM framework_backtest_ledgers
                WHERE quant_audit_pass = 1
                ORDER BY oos_sharpe DESC
                """).fetchall()
        except sqlite3.Error:
            return None

        if reg is None or not ledgers:
            return None

        regime = str(reg["regime_label"] or "range").lower()
        fan = float(reg["fan_rotation_speed"]) if reg["fan_rotation_speed"] is not None else 50.0
        bub = float(reg["bubble_temp_score"]) if reg["bubble_temp_score"] is not None else 50.0
        active: list[dict[str, Any]] = []
        dormant: list[dict[str, Any]] = []
        for row in ledgers:
            details = {}
            if row["details_json"]:
                try:
                    details = json.loads(row["details_json"])
                except (json.JSONDecodeError, TypeError):
                    details = {}
            if not details.get("selected_evergreen", True):
                continue
            fid = str(row["framework_id"])
            name = str(details.get("name") or fid)
            school = str(details.get("school") or "")
            is_shield = any(k in fid for k in ("all_weather", "bond_gold", "dividend", "fcf"))
            is_defensive = regime in {"bear", "bear_defensive", "bubble_overheat"} or bub >= 85.0
            if is_defensive and not is_shield:
                dormant.append(
                    {
                        "framework_id": fid,
                        "name": name,
                        "school": school,
                        "status": "RED_DORMANT",
                        "suggested_weight": 0.0,
                        "sleep_reason": f"红灯休眠：土壤={regime}, 泡沫温度={bub:.1f}",
                    }
                )
            elif fan >= 80.0 and any(
                k in fid for k in ("trend", "breakout", "growth", "rotation", "cycle")
            ):
                dormant.append(
                    {
                        "framework_id": fid,
                        "name": name,
                        "school": school,
                        "status": "RED_DORMANT",
                        "suggested_weight": 0.0,
                        "sleep_reason": f"红灯休眠：电风扇轮动速度 {fan:.1f} >= 80",
                    }
                )
            else:
                active.append(
                    {
                        "framework_id": fid,
                        "name": name,
                        "school": school,
                        "status": "GREEN_ACTIVE",
                        "suggested_weight": 0.0,
                        "oos_cagr_pct": row["oos_cagr"],
                        "oos_sharpe": row["oos_sharpe"],
                        "oos_max_dd_pct": row["oos_max_dd"],
                    }
                )

        max_budget = (
            0.90
            if regime in {"bull", "bull_main_wave"} and bub < 85.0
            else (
                0.75
                if regime == "rebound_rotation" and bub < 85.0
                else (0.65 if regime in {"range", "range_chop"} and bub < 85.0 else 0.40)
            )
        )
        focused = active[:6]
        if focused:
            per_w = round(min(0.30, max_budget / len(focused)), 4)
            for item in focused:
                item["suggested_weight"] = per_w
        tot_w = round(sum(float(x["suggested_weight"]) for x in focused), 4)
        return {
            "as_of_date": str(reg["trade_date"]),
            "soil_diagnosis": {
                "as_of_date": str(reg["trade_date"]),
                "regime": regime,
                "fan_rotation_speed": round(fan, 1),
                "bubble_temp_score": round(bub, 1),
            },
            "active_frameworks": focused,
            "dormant_frameworks": dormant,
            "total_active_weight": tot_w,
            "cash_and_shield_weight": round(max(0.0, 1.0 - tot_w), 4),
            "regime_headline": f"Meta-Regime 动态调度（土壤={regime}，激活 {len(focused)} 套 / 休眠 {len(dormant)} 套）",
        }
    finally:
        if own_conn:
            db_conn.close()


@_lake_read
def pit_dynamic_frameworks(*, include_all_candidates: bool = False) -> dict[str, Any]:
    """Read curated evergreen frameworks, Kill-Switch ablation & Meta-Regime schedule from PIT lake."""
    root = resolve_lake_root()
    conn = _open_ro(root / "lake" / "research.sqlite3")
    if conn is None:
        return _lake_unavailable()
    try:
        try:
            rows = conn.execute("""
                SELECT ledger_id, framework_id, as_of_date, oos_cagr, oos_sharpe, oos_max_dd,
                       quant_audit_pass, details_json, updated_at
                FROM framework_backtest_ledgers
                ORDER BY quant_audit_pass DESC, oos_sharpe DESC
                """).fetchall()
        except sqlite3.Error as exc:
            log.warning("framework_ledgers_unavailable", error_type=type(exc).__name__)
            return _lake_unavailable("framework_ledgers_unavailable")
        schedule = _read_meta_regime_schedule_from_conn(conn=conn, root=root)
    finally:
        conn.close()

    items: list[dict[str, Any]] = []
    for r in rows:
        details = {}
        if r["details_json"]:
            try:
                details = json.loads(r["details_json"])
            except (json.JSONDecodeError, TypeError):
                details = {}
        is_selected = bool(details.get("selected_evergreen", False))
        if not include_all_candidates and not is_selected:
            continue
        items.append(
            {
                "framework_id": r["framework_id"],
                "name": details.get("name", r["framework_id"]),
                "school": details.get("school", ""),
                "as_of_date": r["as_of_date"],
                "selected_evergreen": is_selected,
                "selection_reason": details.get("selection_reason", ""),
                "quant_audit_passed": bool(r["quant_audit_pass"]),
                "oos_cagr_pct": r["oos_cagr"],
                "oos_sharpe": r["oos_sharpe"],
                "oos_max_dd_pct": r["oos_max_dd"],
                "with_kill_switch": details.get("with_kill_switch", {}),
                "always_invested": details.get("always_invested", {}),
                "kill_switch_ablation": details.get("kill_switch_ablation", {}),
                "cash_period_ratio_pct": details.get("cash_period_ratio_pct"),
                "four_dim_manual": details.get("four_dim_manual", {}),
                "updated_at": r["updated_at"],
            }
        )
    return {
        "available": True,
        "total_ledgers": len(rows),
        "returned": len(items),
        "meta_regime_schedule": schedule,
        "frameworks": items,
    }


@_lake_read
def pit_quant_factors(
    *,
    status: str | None = None,
    category: str | None = None,
    limit: int = 30,
) -> dict[str, Any]:
    """Read evaluated daily/weekly quant factor shelf from `quant_factor_catalog`."""
    root = resolve_lake_root()
    conn = _open_ro(root / "lake" / "research.sqlite3")
    if conn is None:
        return _lake_unavailable()
    try:
        clauses = ["1=1"]
        params: list[Any] = []
        if status:
            clauses.append("quant_audit_status = ?")
            params.append(status)
        if category:
            clauses.append("category = ?")
            params.append(category)
        lim = max(1, min(int(limit), 100))
        try:
            rows = conn.execute(
                f"""
                SELECT factor_id, factor_name, category, formula_desc,
                       oos_ic, oos_rank_ic, oos_icir, quant_audit_status, updated_at, metadata_json
                FROM quant_factor_catalog
                WHERE {' AND '.join(clauses)}
                ORDER BY oos_icir DESC, factor_id ASC
                LIMIT ?
                """,
                [*params, lim],
            ).fetchall()
        except sqlite3.Error as exc:
            log.warning("quant_factor_catalog_unavailable", error_type=type(exc).__name__)
            return _lake_unavailable("quant_factor_catalog_unavailable")
    finally:
        conn.close()

    items: list[dict[str, Any]] = []
    for r in rows:
        meta = {}
        if r["metadata_json"]:
            try:
                meta = json.loads(r["metadata_json"])
            except (json.JSONDecodeError, TypeError):
                meta = {}
        items.append(
            {
                "factor_id": r["factor_id"],
                "factor_name": r["factor_name"],
                "category": r["category"],
                "formula_desc": r["formula_desc"],
                "oos_ic": r["oos_ic"],
                "oos_rank_ic": r["oos_rank_ic"],
                "oos_icir": r["oos_icir"],
                "quant_audit_status": r["quant_audit_status"],
                "neutral_rank_ic_mean": meta.get("neutral_rank_ic_mean"),
                "neutral_icir": meta.get("neutral_icir"),
                "monotonicity_spearman": meta.get("monotonicity_spearman"),
                "annual_turnover": meta.get("annual_turnover"),
                "cash_period_ratio_pct": meta.get("cash_period_ratio_pct"),
                "updated_at": r["updated_at"],
            }
        )
    return {"available": True, "returned": len(items), "items": items}
