"""Gate 2B (42 Patterns PIT Truncation Invariance) & Gate 3 (Realistic A-share T+1 / Limit-Up / Limit-Down Backtest)."""

from __future__ import annotations

import numpy as np
import pandas as pd

from research_engine.backtest.engine import CostConfig, simulate_single_stock_trade_realistic
from research_engine.features.f5_chips_pit import compute_rolling_chips_pit
from research_engine.features.f5_indicators import compute_f5_indicators
from research_engine.patterns.detectors import PATTERN_CATALOG, detect_all_patterns_pit


def _synth_df(n: int = 260, seed: int = 123) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    dates = pd.bdate_range("2024-01-02", periods=n)
    p = 15.0
    rows = []
    for dt in dates:
        ret = rng.normal(0.001, 0.032)
        o = round(p * (1.0 + rng.normal(0.0, 0.008)), 3)
        c = round(max(1.0, p * (1.0 + ret)), 3)
        h = round(max(o, c) * (1.0 + abs(rng.normal(0.006, 0.01))), 3)
        lo = round(min(o, c) * (1.0 - abs(rng.normal(0.006, 0.01))), 3)
        vol = float(int(rng.integers(1_000_000, 12_000_000)))
        rows.append(
            {
                "trade_date": dt.strftime("%Y-%m-%d"),
                "open": o,
                "high": h,
                "low": lo,
                "close": c,
                "close_qfq": c,
                "volume": vol,
                "amount": vol * c,
                "turnover_rate_pct": round(float(rng.uniform(0.8, 11.0)), 3),
                "pct_chg": (c / p - 1.0) * 100.0,
            }
        )
        p = c
    return pd.DataFrame(rows)


def test_all_42_patterns_pit_truncation_invariance():
    """Gate 2B: Every single one of the 42 detectors must be 100% invariant when future rows > T_cut are deleted."""
    full = _synth_df(240, seed=314)
    f_ind = compute_f5_indicators(full)
    f_ch = compute_rolling_chips_pit(full)
    for col in f_ch.columns:
        f_ind[col] = f_ch[col].to_numpy()
    full_sigs = detect_all_patterns_pit(f_ind, board_type="MAIN")

    for cut in (120, 180):
        trunc = full.iloc[:cut].copy()
        t_ind = compute_f5_indicators(trunc)
        t_ch = compute_rolling_chips_pit(trunc)
        for col in t_ch.columns:
            t_ind[col] = t_ch[col].to_numpy()
        trunc_sigs = detect_all_patterns_pit(t_ind, board_type="MAIN")

        for spec in PATTERN_CATALOG:
            pid = spec.pattern_id
            assert np.array_equal(full_sigs[pid][:cut], trunc_sigs[pid]), f"PIT future leak in pattern {pid} at cut={cut}"


def test_backtest_t1_and_one_word_limit_realism():
    """Gate 3: Verify T+1 lock, one-word limit-up blocks entry, one-word limit-down defers exit, and exact fee deduction."""
    # Scenario A: One-word limit-up blocks entry
    df_a = pd.DataFrame(
        {
            "trade_date": ["2025-01-02", "2025-01-03", "2025-01-06", "2025-01-07"],
            "open": [10.0, 11.0, 11.5, 12.0],
            "high": [10.2, 11.0, 11.8, 12.2],
            "low": [9.8, 11.0, 11.2, 11.8],
            "close": [10.0, 11.0, 11.6, 12.0],
            "close_qfq": [10.0, 11.0, 11.6, 12.0],
            "pct_chg": [0.0, 10.0, 5.45, 3.45],
        }
    )
    entry = np.array([True, False, False, False])
    exit_ = np.array([False, False, True, False])
    res_a = simulate_single_stock_trade_realistic(df_a, entry, exit_)
    assert res_a["blocked_limit_up_buys"] == 1
    assert res_a["trade_count"] == 0  # blocked at day 1 open -> no position opened

    # Scenario B: Normal buy at day 1 open, one-word limit-down at day 2 blocks exit -> exits at day 3 open with exact fees
    df_b = pd.DataFrame(
        {
            "trade_date": ["2025-01-02", "2025-01-03", "2025-01-06", "2025-01-07"],
            "open": [10.0, 10.0, 9.0, 8.5],
            "high": [10.1, 10.2, 9.0, 8.8],
            "low": [9.9, 9.9, 9.0, 8.4],
            "close": [10.0, 10.0, 9.0, 8.6],
            "close_qfq": [10.0, 10.0, 9.0, 8.6],
            "pct_chg": [0.0, 0.0, -10.0, -4.44],
        }
    )
    entry_b = np.array([True, False, False, False])
    exit_b = np.array([False, True, False, False])  # try to exit at day 2 open (which is one-word limit down!)
    cost = CostConfig(commission_bps=2.5, stamp_duty_sell_bps=5.0, slippage_bps=5.0, is_etf=False)
    res_b = simulate_single_stock_trade_realistic(df_b, entry_b, exit_b, cost=cost)
    assert res_b["blocked_limit_down_sells"] == 1
    assert res_b["trade_count"] == 1
    assert res_b["trades"][0]["buy_day"] == 1
    assert res_b["trades"][0]["sell_day"] == 3  # deferred from day 2 to day 3!
    expected_ret = (8.5 * (1.0 - 0.00125)) / (10.0 * (1.0 + 0.00075)) - 1.0
    assert abs(res_b["trades"][0]["ret"] - expected_ret) < 1e-12
