"""Dual-level historical wave segmentation (Label-only!) + Market/Industry Beta stripping."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

# Board-specific regime thresholds (5% ST / 10% MAIN / 20% STAR&CHINEXT / 30% BJ)
TREND_THRESHOLDS = {
    "ST": (0.22, 0.18, 12),       # (up_pct, down_pct, min_days)
    "MAIN": (0.30, 0.25, 15),
    "CHINEXT": (0.35, 0.28, 15),
    "STAR": (0.35, 0.28, 15),
    "BJ": (0.45, 0.32, 12),
}

SHORT_THRESHOLDS = {
    "ST": (0.12, 0.10, 3, 18),    # (up_pct, down_pct, min_days, max_days)
    "MAIN": (0.20, 0.18, 3, 20),
    "CHINEXT": (0.28, 0.22, 3, 20),
    "STAR": (0.28, 0.22, 3, 20),
    "BJ": (0.38, 0.28, 3, 20),
}


@dataclass
class WaveSegment:
    symbol: str
    board_type: str
    level: str          # trend | short
    direction: str      # up | down
    t_start: str
    t_end: str
    trading_days: int
    start_price: float
    end_price: float
    ret_total: float
    max_drawdown_in_wave: float


def segment_trend_waves(
    df: pd.DataFrame,
    symbol: str,
    board_type: str = "MAIN",
) -> list[WaveSegment]:
    """Segment major trend waves via ZigZag (STRICTLY LABEL-ONLY, never used as input feature)."""
    if len(df) < 30:
        return []
    up_th, dn_th, min_days = TREND_THRESHOLDS.get(board_type, TREND_THRESHOLDS["MAIN"])
    prices = df["close_qfq"].to_numpy(dtype=np.float64)
    dates = df["trade_date"].astype(str).tolist()
    n = len(prices)
    # Skip first 10 IPO anomalous bars if total history > 60
    start_offset = 10 if n > 60 else 0

    pivots: list[tuple[int, str]] = []  # (idx, 'low' | 'high')
    state = 0  # 0=init, 1=seeking_high, -1=seeking_low
    ext_idx = start_offset
    ext_price = prices[start_offset]

    for i in range(start_offset + 1, n):
        p = prices[i]
        if p <= 0 or not np.isfinite(p):
            continue
        if state == 0:
            if p >= ext_price * (1.0 + up_th):
                pivots.append((ext_idx, "low"))
                state = 1
                ext_idx, ext_price = i, p
            elif p <= ext_price * (1.0 - dn_th):
                pivots.append((ext_idx, "high"))
                state = -1
                ext_idx, ext_price = i, p
            elif p < ext_price:
                ext_idx, ext_price = i, p
        elif state == 1:
            if p > ext_price:
                ext_idx, ext_price = i, p
            elif p <= ext_price * (1.0 - dn_th):
                pivots.append((ext_idx, "high"))
                state = -1
                ext_idx, ext_price = i, p
        else:
            if p < ext_price:
                ext_idx, ext_price = i, p
            elif p >= ext_price * (1.0 + up_th):
                pivots.append((ext_idx, "low"))
                state = 1
                ext_idx, ext_price = i, p

    if state != 0:
        pivots.append((ext_idx, "high" if state == 1 else "low"))

    waves: list[WaveSegment] = []
    for k in range(len(pivots) - 1):
        i0, kind0 = pivots[k]
        i1, kind1 = pivots[k + 1]
        if i1 - i0 < min_days or kind0 == kind1:
            continue
        p0, p1 = float(prices[i0]), float(prices[i1])
        if p0 <= 0:
            continue
        ret = p1 / p0 - 1.0
        direction = "up" if ret >= 0 else "down"
        sub = prices[i0 : i1 + 1]
        run_max = np.maximum.accumulate(sub)
        mdd = float(np.min(sub / run_max - 1.0)) if len(sub) > 1 else 0.0
        waves.append(
            WaveSegment(
                symbol=symbol,
                board_type=board_type,
                level="trend",
                direction=direction,
                t_start=dates[i0],
                t_end=dates[i1],
                trading_days=int(i1 - i0),
                start_price=p0,
                end_price=p1,
                ret_total=float(ret),
                max_drawdown_in_wave=mdd,
            )
        )
    return waves


def segment_short_impulse_waves(
    df: pd.DataFrame,
    symbol: str,
    board_type: str = "MAIN",
) -> list[WaveSegment]:
    """Capture short-term sharp rallies / limit-up sprints and sharp crashes (3..20 trading days)."""
    if len(df) < 25:
        return []
    up_th, dn_th, min_d, max_d = SHORT_THRESHOLDS.get(board_type, SHORT_THRESHOLDS["MAIN"])
    prices = df["close_qfq"].to_numpy(dtype=np.float64)
    dates = df["trade_date"].astype(str).tolist()
    n = len(prices)
    waves: list[WaveSegment] = []
    i = 10 if n > 60 else 0
    while i < n - min_d:
        win_end = min(n, i + max_d + 1)
        sub = prices[i:win_end]
        p0 = prices[i]
        if p0 <= 0 or not np.isfinite(p0):
            i += 1
            continue
        rel_max_idx = int(np.argmax(sub))
        rel_min_idx = int(np.argmin(sub))
        max_ret = sub[rel_max_idx] / p0 - 1.0
        min_ret = sub[rel_min_idx] / p0 - 1.0

        if rel_max_idx >= min_d and max_ret >= up_th:
            end_i = i + rel_max_idx
            seg = prices[i : end_i + 1]
            mdd = float(np.min(seg / np.maximum.accumulate(seg) - 1.0))
            waves.append(
                WaveSegment(
                    symbol=symbol,
                    board_type=board_type,
                    level="short",
                    direction="up",
                    t_start=dates[i],
                    t_end=dates[end_i],
                    trading_days=int(end_i - i),
                    start_price=float(p0),
                    end_price=float(prices[end_i]),
                    ret_total=float(max_ret),
                    max_drawdown_in_wave=mdd,
                )
            )
            i = end_i + 1
            continue
        if rel_min_idx >= min_d and min_ret <= -dn_th:
            end_i = i + rel_min_idx
            waves.append(
                WaveSegment(
                    symbol=symbol,
                    board_type=board_type,
                    level="short",
                    direction="down",
                    t_start=dates[i],
                    t_end=dates[end_i],
                    trading_days=int(end_i - i),
                    start_price=float(p0),
                    end_price=float(prices[end_i]),
                    ret_total=float(min_ret),
                    max_drawdown_in_wave=float(min_ret),
                )
            )
            i = end_i + 1
            continue
        i += 1
    return waves


def compute_interval_return(series_by_date: pd.Series, t_start: str, t_end: str) -> float | None:
    if series_by_date.empty:
        return None
    sub = series_by_date.loc[(series_by_date.index >= t_start) & (series_by_date.index <= t_end)]
    if len(sub) < 2:
        return None
    p0, p1 = float(sub.iloc[0]), float(sub.iloc[-1])
    if p0 <= 0:
        return None
    return p1 / p0 - 1.0
