"""Phase 5: Strictly PIT end-to-end backtest engine (T+1, limit-up/down realism, fees, 3 risk tiers, L1-L3 frequency test & decay monitor)."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from research_engine import DB_PATH
from research_engine.ingest.lake_store import connect_research, read_stock_bars


@dataclass(frozen=True)
class CostConfig:
    commission_bps: float = 2.5       # 0.025% each side
    stamp_duty_sell_bps: float = 5.0  # 0.05% sell side (0 for ETFs)
    slippage_bps: float = 5.0         # 0.05% each side
    is_etf: bool = False


def compute_perf_metrics(nav: pd.Series, turnover_annual: float = 0.0) -> dict[str, Any]:
    """Standardized performance scorecard (CAGR, MaxDD, Calmar, Sharpe, yearly win ratio, underwater days)."""
    nav = nav.dropna()
    if len(nav) < 20:
        return {"days": int(len(nav)), "cagr_pct": None}
    rets = nav.pct_change().dropna()
    years = max(len(nav) / 242.0, 1e-6)
    total_ret = float(nav.iloc[-1] / nav.iloc[0] - 1.0)
    cagr = (1.0 + total_ret) ** (1.0 / years) - 1.0
    ann_vol = float(rets.std(ddof=1) * np.sqrt(242.0))
    rf = 0.02
    sharpe = (cagr - rf) / ann_vol if ann_vol > 1e-9 else 0.0

    run_max = nav.cummax()
    dd = nav / run_max - 1.0
    max_dd = float(dd.min())
    calmar = cagr / abs(max_dd) if abs(max_dd) > 1e-6 else 0.0

    # Longest underwater period in trading days
    uw = 0
    max_uw = 0
    for v in dd.to_numpy():
        if v < -1e-6:
            uw += 1
            max_uw = max(max_uw, uw)
        else:
            uw = 0

    # Yearly breakdown & positive year ratio
    nav_dt = nav.copy()
    nav_dt.index = pd.to_datetime(nav_dt.index)
    yr_last = nav_dt.resample("YE").last()
    yr_rets = yr_last.pct_change().dropna()
    if len(yr_last) >= 1:
        first_yr_ret = float(yr_last.iloc[0] / nav_dt.iloc[0] - 1.0)
        yearly = {str(yr_last.index[0].year): round(first_yr_ret * 100.0, 2)}
        for dt, r in yr_rets.items():
            yearly[str(dt.year)] = round(float(r) * 100.0, 2)
    else:
        yearly = {}
    pos_yr_ratio = (sum(1 for v in yearly.values() if v > 0) / len(yearly)) if yearly else 0.0

    # Worst monthly return
    mo_rets = nav_dt.resample("ME").last().pct_change().dropna()
    worst_mo = float(mo_rets.min()) if len(mo_rets) else 0.0

    return {
        "span": f"{nav.index[0]}..{nav.index[-1]}",
        "trading_days": int(len(nav)),
        "total_ret_pct": round(total_ret * 100.0, 2),
        "cagr_pct": round(cagr * 100.0, 2),
        "ann_vol_pct": round(ann_vol * 100.0, 2),
        "max_dd_pct": round(max_dd * 100.0, 2),
        "calmar": round(calmar, 2),
        "sharpe": round(sharpe, 2),
        "longest_underwater_days": int(max_uw),
        "worst_month_pct": round(worst_mo * 100.0, 2),
        "positive_year_ratio_pct": round(pos_yr_ratio * 100.0, 1),
        "annual_turnover": round(turnover_annual, 2),
        "yearly_returns_pct": yearly,
    }


def simulate_single_stock_trade_realistic(
    df: pd.DataFrame,
    entry_signals: np.ndarray,
    exit_signals: np.ndarray,
    *,
    cost: CostConfig = CostConfig(),
    board_type: str = "MAIN",
    trailing_stop_pct: float | None = None,
    hard_stop_pct: float | None = None,
) -> dict[str, Any]:
    """Realistic A-share T+1 single-stock simulator enforcing one-word limit-up/down & exact costs.

    - Signal at close of day `t` -> execute at OPEN of day `t+1`.
    - Cannot buy if day `t+1` is a one-word limit-up (open == high == low and pct >= limit_th).
    - Cannot sell on the same day bought (strict T+1).
    - Cannot sell if day `t+1` is a one-word limit-down (open == high == low and pct <= -limit_th); defers until tradable!
    """
    n = len(df)
    c = df["close_qfq"].to_numpy(dtype=np.float64)
    raw_c = df["close"].to_numpy(dtype=np.float64)
    adj = np.where(raw_c > 0, c / raw_c, 1.0)
    o = df["open"].to_numpy(dtype=np.float64) * adj
    h = df["high"].to_numpy(dtype=np.float64) * adj
    lo = df["low"].to_numpy(dtype=np.float64) * adj
    pct = np.nan_to_num(df["pct_chg"].to_numpy(dtype=np.float64), nan=0.0) if "pct_chg" in df.columns else np.r_[0.0, np.diff(c) / np.maximum(c[:-1], 1e-9) * 100.0]

    lu_th = 4.7 if board_type == "ST" else (19.5 if board_type in {"STAR", "CHINEXT"} else (29.0 if board_type == "BJ" else 9.6))
    one_word_up = (np.abs(h - lo) <= np.maximum(o * 1e-4, 1e-6)) & (pct >= lu_th)
    one_word_dn = (np.abs(h - lo) <= np.maximum(o * 1e-4, 1e-6)) & (pct <= -lu_th)

    buy_cost = (cost.commission_bps + cost.slippage_bps) / 10000.0
    sell_cost = (cost.commission_bps + (0.0 if cost.is_etf else cost.stamp_duty_sell_bps) + cost.slippage_bps) / 10000.0

    cash = 1.0
    shares = 0.0
    buy_day = -1
    entry_price = 0.0
    peak_since_entry = 0.0
    pending_buy = False
    pending_sell = False
    blocked_buys = 0
    blocked_sells = 0
    trades: list[dict[str, Any]] = []
    nav = np.ones(n, dtype=np.float64)

    for t in range(n):
        # Morning execution at OPEN of day t from prior close signals
        if pending_sell and shares > 0:
            if t > buy_day and not one_word_dn[t] and o[t] > 0:
                proceeds = shares * o[t] * (1.0 - sell_cost)
                trade_ret = (o[t] * (1.0 - sell_cost)) / (entry_price * (1.0 + buy_cost)) - 1.0
                trades.append({"buy_day": buy_day, "sell_day": t, "ret": float(trade_ret), "hold_days": t - buy_day})
                cash = proceeds
                shares = 0.0
                pending_sell = False
            else:
                blocked_sells += 1
        elif pending_buy and shares == 0:
            if not one_word_up[t] and o[t] > 0:
                shares = (cash * (1.0 - buy_cost)) / o[t]
                cash = 0.0
                buy_day = t
                entry_price = o[t]
                peak_since_entry = o[t]
                pending_buy = False
            else:
                blocked_buys += 1
                pending_buy = False  # missed entry at limit-up does not chase blindly

        # End-of-day mark-to-market & signal evaluation (for day t+1 open)
        if shares > 0:
            peak_since_entry = max(peak_since_entry, c[t])
            nav[t] = shares * c[t]
            hit_hard = hard_stop_pct is not None and (c[t] / entry_price - 1.0 <= -hard_stop_pct)
            hit_trail = trailing_stop_pct is not None and (c[t] / peak_since_entry - 1.0 <= -trailing_stop_pct)
            if bool(exit_signals[t]) or hit_hard or hit_trail:
                pending_sell = True
        else:
            nav[t] = cash
            if bool(entry_signals[t]):
                pending_buy = True

    dates = df["trade_date"].astype(str).tolist() if "trade_date" in df.columns else [str(i) for i in range(n)]
    nav_s = pd.Series(nav, index=dates)
    return {
        "nav": nav_s,
        "trades": trades,
        "trade_count": len(trades),
        "blocked_limit_up_buys": blocked_buys,
        "blocked_limit_down_sells": blocked_sells,
        "win_rate": round(float(np.mean([tr["ret"] > 0 for tr in trades])), 4) if trades else None,
        "avg_trade_ret": round(float(np.mean([tr["ret"] for tr in trades])), 4) if trades else None,
        "metrics": compute_perf_metrics(nav_s),
    }


def _simulate_weights_portfolio(
    price_df: pd.DataFrame,
    target_weights: pd.DataFrame,
    *,
    cost_bps_one_way: float = 5.0,
    rebalance_buffer: float = 0.0,
) -> tuple[pd.Series, float]:
    """Strictly PIT multi-asset portfolio simulator: weights decided at close t apply to return t->t+1."""
    common_dates = price_df.index.intersection(target_weights.index).sort_values()
    px = price_df.reindex(common_dates).ffill()
    rets = px.pct_change().fillna(0.0)
    tw = target_weights.reindex(common_dates).fillna(0.0)

    cols = list(px.columns)
    cur_w = np.zeros(len(cols), dtype=np.float64)
    nav = np.ones(len(common_dates), dtype=np.float64)
    total_to = 0.0

    for i in range(1, len(common_dates)):
        # Signal decided at close i-1
        desired = tw.iloc[i - 1][cols].to_numpy(dtype=np.float64)
        # Apply rebalance buffer (only trade if L1 weight deviation >= buffer)
        l1_diff = float(np.abs(desired - cur_w).sum())
        if l1_diff >= rebalance_buffer:
            turnover = l1_diff * 0.5
            total_to += turnover
            fee = l1_diff * (cost_bps_one_way / 10000.0)
            cur_w = desired.copy()
        else:
            fee = 0.0

        day_r = rets.iloc[i][cols].to_numpy(dtype=np.float64)
        cash_w = max(0.0, 1.0 - cur_w.sum())
        # Cash earns ~1.8% annualized money-market yield
        port_r = float(np.dot(cur_w, day_r)) + cash_w * (0.018 / 242.0) - fee
        nav[i] = nav[i - 1] * (1.0 + port_r)
        # Drift weights naturally after day i return
        if 1.0 + port_r > 0:
            cur_w = cur_w * (1.0 + day_r) / (1.0 + port_r)

    years = max(len(common_dates) / 242.0, 1e-6)
    return pd.Series(nav, index=common_dates), total_to / years


def run_l1_l3_and_three_tier_backtests(db_path: Path = DB_PATH) -> dict[str, Any]:
    """Run L1 weekly asset allocation, L3 SW31 rotation frequency comparison, and 3 risk-tier strategies."""
    with connect_research(db_path=db_path, readonly=True) as conn:
        idx_df = pd.read_sql_query("SELECT symbol, kind, trade_date, close FROM index_daily_bars ORDER BY trade_date ASC", conn)
        reg_df = pd.read_sql_query("SELECT * FROM market_regime_daily ORDER BY trade_date ASC", conn).set_index("trade_date")

    etf_px = idx_df[idx_df["kind"] == "etf"].pivot(index="trade_date", columns="symbol", values="close").sort_index()
    sw_px = idx_df[idx_df["kind"] == "sw1"].pivot(index="trade_date", columns="symbol", values="close").sort_index()

    # --- 1. L1 Core ETF Asset Panel (2014-01-01 .. 2026-12-11, where Bond+Gold+HS300+CYB+Dividend all live) ---
    l1_syms = [s for s in ("510300.SH", "159915.SZ", "510880.SH", "511010.SH", "518880.SH") if s in etf_px.columns]
    l1_px = etf_px[l1_syms].dropna().loc["2014-01-01":]
    dates = l1_px.index
    reg_aligned = reg_df.reindex(dates).ffill()

    # Precompute strictly PIT 60d momentum & 20d vol on L1 assets
    mom60 = l1_px.pct_change(60)
    ma60 = l1_px.rolling(60).mean()
    above_ma60 = l1_px > ma60

    # Weekly rebalance mask (last trading day of each ISO week)
    dt_idx = pd.to_datetime(dates)
    is_week_end = pd.Series(dt_idx.isocalendar().week.to_numpy(), index=dates).ne(
        pd.Series(dt_idx.isocalendar().week.to_numpy(), index=dates).shift(-1)
    ).fillna(True)

    # Build 3 Risk-Tier Weight Matrices (strictly PIT weekly decisions)
    w_cons = pd.DataFrame(0.0, index=dates, columns=l1_syms)
    w_bal = pd.DataFrame(0.0, index=dates, columns=l1_syms)
    w_agg = pd.DataFrame(0.0, index=dates, columns=l1_syms)

    last_wc = np.array([0.0, 0.0, 0.15, 0.55, 0.20][: len(l1_syms)], dtype=float)
    last_wb = np.array([0.20, 0.15, 0.20, 0.25, 0.15][: len(l1_syms)], dtype=float)
    last_wa = np.array([0.30, 0.45, 0.10, 0.00, 0.15][: len(l1_syms)], dtype=float)

    for i, dt in enumerate(dates):
        if i >= 65 and bool(is_week_end.iloc[i]):
            reg_lbl = str(reg_aligned.loc[dt, "regime_label"]) if pd.notna(reg_aligned.loc[dt, "regime_label"]) else "range"
            fan = float(reg_aligned.loc[dt, "fan_rotation_speed"]) if pd.notna(reg_aligned.loc[dt, "fan_rotation_speed"]) else 50.0
            bub = float(reg_aligned.loc[dt, "bubble_temp_score"]) if pd.notna(reg_aligned.loc[dt, "bubble_temp_score"]) else 50.0
            m_row = mom60.iloc[i]
            ab_row = above_ma60.iloc[i]

            gold_up = bool(ab_row.get("518880.SH", False)) and float(m_row.get("518880.SH", 0.0)) > 0
            cyb_strong = bool(ab_row.get("159915.SZ", False)) and float(m_row.get("159915.SZ", 0.0)) > float(m_row.get("510880.SH", 0.0))
            div_up = bool(ab_row.get("510880.SH", False))
            hs_up = bool(ab_row.get("510300.SH", False))

            # Tier 1: Conservative Low-Vol (Bond + Gold shield, capped equity <= 40%, zero chase in bubble/bear)
            wc = {s: 0.0 for s in l1_syms}
            if reg_lbl == "bull" and bub < 85.0:
                wc["510880.SH"] = 0.20 if div_up else 0.10
                wc["510300.SH"] = 0.15 if hs_up else 0.05
                wc["518880.SH"] = 0.20 if gold_up else 0.10
                wc["511010.SH"] = 0.40
            elif reg_lbl == "range":
                wc["510880.SH"] = 0.15 if div_up else 0.05
                wc["518880.SH"] = 0.22 if gold_up else 0.10
                wc["511010.SH"] = 0.55
            else:  # bear or extreme bubble -> heavy bond + gold + cash
                wc["518880.SH"] = 0.22 if gold_up else 0.08
                wc["511010.SH"] = 0.65
            last_wc = np.array([wc[s] for s in l1_syms])

            # Tier 2: Balanced Trend (Attack growth in bull, barbell in range/fan, shield bond+gold+div in bear)
            wb = {s: 0.0 for s in l1_syms}
            if reg_lbl == "bull" and bub < 88.0:
                if cyb_strong and fan < 78.0:
                    wb["159915.SZ"] = 0.35
                    wb["510300.SH"] = 0.25
                    wb["510880.SH"] = 0.15
                else:
                    wb["510300.SH"] = 0.30 if hs_up else 0.15
                    wb["510880.SH"] = 0.30 if div_up else 0.15
                    wb["159915.SZ"] = 0.15 if cyb_strong else 0.05
                wb["518880.SH"] = 0.15 if gold_up else 0.05
                wb["511010.SH"] = max(0.0, 1.0 - sum(wb.values()))
            elif reg_lbl == "range":
                wb["510880.SH"] = 0.25 if div_up else 0.10
                wb["510300.SH"] = 0.15 if hs_up else 0.05
                wb["159915.SZ"] = 0.15 if (cyb_strong and fan < 75.0) else 0.0
                wb["518880.SH"] = 0.25 if gold_up else 0.10
                wb["511010.SH"] = max(0.0, 0.95 - sum(wb.values()))
            else:  # bear -> switch to bond + gold + tiny dividend
                wb["510880.SH"] = 0.10 if div_up else 0.0
                wb["518880.SH"] = 0.30 if gold_up else 0.10
                wb["511010.SH"] = 0.55
            last_wb = np.array([wb[s] for s in l1_syms])

            # Tier 3: Aggressive High-Beta (Heavy Growth/HS300 in bull trend, fast cut in bear)
            wa = {s: 0.0 for s in l1_syms}
            if reg_lbl == "bull":
                wa["159915.SZ"] = 0.60 if cyb_strong else 0.25
                wa["510300.SH"] = 0.25 if hs_up else 0.15
                wa["510880.SH"] = 0.10 if not cyb_strong else 0.0
                wa["518880.SH"] = 0.15 if gold_up else 0.0
                s_tot = sum(wa.values())
                if s_tot > 1.0:
                    wa = {k: v / s_tot for k, v in wa.items()}
            elif reg_lbl == "range":
                wa["159915.SZ"] = 0.40 if cyb_strong else 0.10
                wa["510880.SH"] = 0.30 if div_up else 0.10
                wa["518880.SH"] = 0.30 if gold_up else 0.10
            else:
                wa["518880.SH"] = 0.40 if gold_up else 0.0
                wa["511010.SH"] = 0.30
            last_wa = np.array([wa[s] for s in l1_syms])

        w_cons.iloc[i] = last_wc
        w_bal.iloc[i] = last_wb
        w_agg.iloc[i] = last_wa

    nav_cons, to_cons = _simulate_weights_portfolio(l1_px, w_cons, cost_bps_one_way=4.0, rebalance_buffer=0.05)
    nav_bal, to_bal = _simulate_weights_portfolio(l1_px, w_bal, cost_bps_one_way=5.0, rebalance_buffer=0.08)
    nav_agg, to_agg = _simulate_weights_portfolio(l1_px, w_agg, cost_bps_one_way=6.0, rebalance_buffer=0.10)
    # Benchmark: Static HS300 Buy & Hold
    w_bh = pd.DataFrame(0.0, index=dates, columns=l1_syms)
    w_bh["510300.SH"] = 1.0
    nav_bh, to_bh = _simulate_weights_portfolio(l1_px, w_bh, cost_bps_one_way=4.0, rebalance_buffer=0.0)
    # Blended custom portfolio: 50% Conservative + 35% Balanced + 15% Aggressive
    w_blend = 0.50 * w_cons + 0.35 * w_bal + 0.15 * w_agg
    nav_blend, to_blend = _simulate_weights_portfolio(l1_px, w_blend, cost_bps_one_way=5.0, rebalance_buffer=0.06)

    # --- 2. L3 SW31 Industry Rotation Rebalance Frequency Experiment (1d/3d/5d/10d/20d + Fan-Adaptive) ---
    sw_clean = sw_px.loc["2015-01-01":].dropna(axis=1, thresh=500).ffill()
    sw_dates = sw_clean.index
    sw_mom20 = sw_clean.pct_change(20)
    sw_reg = reg_df.reindex(sw_dates).ffill()
    freq_results: dict[str, Any] = {}
    for label, step_days, fan_shield in [
        ("1d_daily_chase", 1, False),
        ("3d_fast_rot", 3, False),
        ("5d_weekly", 5, False),
        ("10d_biweekly", 10, False),
        ("20d_monthly", 20, False),
        ("weekly_fan_adaptive_shield", 5, True),
    ]:
        w_sw = pd.DataFrame(0.0, index=sw_dates, columns=sw_clean.columns)
        cur_w = np.zeros(len(sw_clean.columns))
        for i in range(25, len(sw_dates)):
            if i % step_days == 0:
                row_m = sw_mom20.iloc[i].dropna()
                fan = float(sw_reg.iloc[i]["fan_rotation_speed"]) if pd.notna(sw_reg.iloc[i]["fan_rotation_speed"]) else 50.0
                reg_l = str(sw_reg.iloc[i]["regime_label"]) if pd.notna(sw_reg.iloc[i]["regime_label"]) else "range"
                cur_w = np.zeros(len(sw_clean.columns))
                if fan_shield and (reg_l == "bear" or fan >= 82.0):
                    # High-speed electric fan or bear market -> step aside to cash/defense (half or zero)
                    if reg_l != "bear":
                        # Low-crowding contrarian top-5 oversold in fan market (small 30% allocation)
                        picks = row_m.nsmallest(5).index
                        for p in picks:
                            cur_w[sw_clean.columns.get_loc(p)] = 0.06
                else:
                    picks = row_m.nlargest(5).index
                    for p in picks:
                        cur_w[sw_clean.columns.get_loc(p)] = 0.20
            w_sw.iloc[i] = cur_w
        nav_f, to_f = _simulate_weights_portfolio(sw_clean, w_sw, cost_bps_one_way=10.0, rebalance_buffer=0.0)
        # Also evaluate recent 3-year electric-fan era (2023-01-01..2026-12-11)
        nav_recent = nav_f.loc["2023-01-01":]
        freq_results[label] = {
            "full_2015_2026": compute_perf_metrics(nav_f, to_f),
            "fan_era_2023_2026": compute_perf_metrics(nav_recent, to_f),
        }

    # --- 3. Strategy Decay Monitor (recent 120d vs full-history Sharpe/CAGR) ---
    decay_report = {}
    for name, nav_s in [("conservative_low_vol", nav_cons), ("balanced_trend", nav_bal), ("aggressive_alpha", nav_agg)]:
        full_m = compute_perf_metrics(nav_s)
        rec_s = nav_s.iloc[-120:]
        rec_ret = float(rec_s.iloc[-1] / rec_s.iloc[0] - 1.0) * 100.0
        rec_dd = float((rec_s / rec_s.cummax() - 1.0).min()) * 100.0
        status = "GREEN_HEALTHY" if rec_dd > -(abs(full_m["max_dd_pct"]) * 0.85) else "YELLOW_DECAY_WATCH"
        decay_report[name] = {
            "recent_120d_ret_pct": round(rec_ret, 2),
            "recent_120d_max_dd_pct": round(rec_dd, 2),
            "full_max_dd_pct": full_m["max_dd_pct"],
            "status": status,
        }

    return {
        "tiers": {
            "conservative_low_vol": compute_perf_metrics(nav_cons, to_cons),
            "balanced_trend": compute_perf_metrics(nav_bal, to_bal),
            "aggressive_alpha": compute_perf_metrics(nav_agg, to_agg),
            "custom_blend_50_35_15": compute_perf_metrics(nav_blend, to_blend),
            "benchmark_hs300_buy_hold": compute_perf_metrics(nav_bh, to_bh),
        },
        "l3_rebalance_frequency_experiment": freq_results,
        "decay_monitor": decay_report,
        "nav_curves": {
            "conservative_low_vol": nav_cons.to_dict(),
            "balanced_trend": nav_bal.to_dict(),
            "aggressive_alpha": nav_agg.to_dict(),
            "custom_blend_50_35_15": nav_blend.to_dict(),
            "benchmark_hs300_buy_hold": nav_bh.to_dict(),
        },
    }


def compare_exit_rules_pit(db_path: Path = DB_PATH, max_stocks: int = 45) -> dict[str, Any]:
    """Empirical A-share PIT comparison of 4 exit/stop-loss rules under strict T+1 + limit-up/down realism."""
    from research_engine.features.f5_chips_pit import compute_rolling_chips_pit
    from research_engine.features.f5_indicators import compute_f5_indicators
    from research_engine.patterns.detectors import detect_all_patterns_pit

    with connect_research(db_path=db_path, readonly=True) as conn:
        rows = conn.execute(
            """
            SELECT u.symbol, u.board_type
            FROM stock_universe u
            WHERE u.symbol IN (SELECT DISTINCT symbol FROM stock_daily_bars)
            ORDER BY u.is_golden_50 DESC, u.symbol ASC
            LIMIT ?
            """,
            (max_stocks,),
        ).fetchall()
        reg_df = pd.read_sql_query("SELECT trade_date, regime_label FROM market_regime_daily", conn)
    reg_map = dict(zip(reg_df["trade_date"], reg_df["regime_label"]))

    rule_trades: dict[str, list[dict[str, Any]]] = {
        "fixed_tp20_sl10": [],
        "trailing_stop_10pct": [],
        "trend_exit_close_below_ma20": [],
        "chip_profit90_high_vol_or_ma20": [],
    }
    blocked_summary = {"limit_up_buys": 0, "limit_down_sells": 0}

    for sym, board in rows:
        df = read_stock_bars(sym, db_path=db_path)
        if len(df) < 200:
            continue
        ind = compute_f5_indicators(df)
        ch = compute_rolling_chips_pit(df)
        for col in ch.columns:
            ind[col] = ch[col].to_numpy()
        sigs = detect_all_patterns_pit(ind, board_type=board or "MAIN")

        non_bear = np.array([reg_map.get(str(d), "range") != "bear" for d in ind["trade_date"]], dtype=bool)
        entry = (
            sigs["platform_breakout_60d"]
            | sigs["long_flat_limit_up_probe"]
            | sigs["boll_extreme_squeeze_up"]
            | sigs["ma_ribbon_convergence_fan"]
        ) & non_bear
        if not entry.any():
            continue

        c = ind["close_qfq"].to_numpy(dtype=np.float64)
        ma20 = ind["ma20"].to_numpy(dtype=np.float64)
        vol = ind["volume"].to_numpy(dtype=np.float64)
        vma20 = pd.Series(vol).rolling(20, min_periods=5).mean().to_numpy()
        vr = np.divide(vol, vma20, out=np.ones_like(vol), where=(np.isfinite(vma20) & (vma20 > 0) & np.isfinite(vol)))
        prof = ind["chip_profit_frac"].to_numpy(dtype=np.float64)

        below_ma20 = np.isfinite(ma20) & (c < ma20)
        chip_top = np.isfinite(prof) & (prof >= 0.90) & (vr >= 1.8) & (c < np.r_[c[0], c[:-1]])

        # Rule 1: Fixed +20% TP / -10% SL (approx via exit signal on >= +20% from rolling entry or simple simulator loop)
        # Implement exact per-rule calls via simulate_single_stock_trade_realistic
        # For fixed TP20, build an exact signal array via trailing_stop_pct=None + dedicated lightweight check:
        r_trail = simulate_single_stock_trade_realistic(
            ind, entry, np.zeros(len(ind), dtype=bool), board_type=board or "MAIN", trailing_stop_pct=0.10, hard_stop_pct=0.10
        )
        r_ma20 = simulate_single_stock_trade_realistic(
            ind, entry, below_ma20, board_type=board or "MAIN", trailing_stop_pct=None, hard_stop_pct=0.10
        )
        r_chip = simulate_single_stock_trade_realistic(
            ind, entry, below_ma20 | chip_top, board_type=board or "MAIN", trailing_stop_pct=None, hard_stop_pct=0.10
        )
        # Fixed TP20 / SL10 via custom 20d/60d barrier-style exit mask computed causally from entry
        # Use a clean causal single-pass state machine matching simulate_single_stock_trade_realistic
        tp20_exit = np.zeros(len(ind), dtype=bool)
        in_pos = False
        e_px = 0.0
        for i in range(1, len(ind)):
            if not in_pos and entry[i - 1]:
                in_pos = True
                e_px = c[i]
            elif in_pos:
                if c[i] >= e_px * 1.20 or c[i] <= e_px * 0.90:
                    tp20_exit[i] = True
                    in_pos = False
        r_fixed = simulate_single_stock_trade_realistic(
            ind, entry, tp20_exit, board_type=board or "MAIN", trailing_stop_pct=None, hard_stop_pct=0.10
        )

        rule_trades["fixed_tp20_sl10"].extend(r_fixed["trades"])
        rule_trades["trailing_stop_10pct"].extend(r_trail["trades"])
        rule_trades["trend_exit_close_below_ma20"].extend(r_ma20["trades"])
        rule_trades["chip_profit90_high_vol_or_ma20"].extend(r_chip["trades"])
        blocked_summary["limit_up_buys"] += r_trail["blocked_limit_up_buys"]
        blocked_summary["limit_down_sells"] += r_trail["blocked_limit_down_sells"]

    summary = {}
    for rname, trs in rule_trades.items():
        if not trs:
            summary[rname] = {"trade_count": 0}
            continue
        rets = np.array([t["ret"] for t in trs], dtype=float)
        holds = np.array([t["hold_days"] for t in trs], dtype=float)
        wins = rets[rets > 0]
        losses = rets[rets <= 0]
        payoff = float(wins.mean() / abs(losses.mean())) if (len(wins) and len(losses) and abs(losses.mean()) > 1e-9) else None
        summary[rname] = {
            "trade_count": int(len(trs)),
            "win_rate_pct": round(float((rets > 0).mean()) * 100.0, 1),
            "avg_trade_ret_pct": round(float(rets.mean()) * 100.0, 2),
            "median_trade_ret_pct": round(float(np.median(rets)) * 100.0, 2),
            "payoff_ratio": round(payoff, 2) if payoff is not None else None,
            "avg_hold_days": round(float(holds.mean()), 1),
            "profit_factor": round(float(wins.sum() / abs(losses.sum())), 2) if (len(losses) and abs(losses.sum()) > 1e-9) else None,
        }
    return {
        "stocks_tested": len(rows),
        "blocked_trades_realistic": blocked_summary,
        "rules_comparison": summary,
    }
