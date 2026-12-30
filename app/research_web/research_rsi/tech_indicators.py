"""Pure-Python strictly causal daily technical indicators for RSI monthly ingest.

Zero external or storage-layer dependencies (stdlib `datetime`/`math` only).
Every indicator output at date `T` depends strictly on bars with `date <= T`
(zero lookahead) and fails closed on invalid parameters or non-finite values.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from datetime import date

from core.observability import get_logger

log = get_logger(__name__)


def _normalize_ohlcv_bars(
    ohlcv_bars: Sequence[tuple[date, float, float, float, float]],
) -> list[tuple[date, float, float, float, float]]:
    by_day: dict[date, tuple[date, float, float, float, float]] = {}
    for d, high, low, close, volume in ohlcv_bars:
        if not isinstance(d, date):
            raise TypeError("invalid_bar_date")
        h_val = float(high)
        l_val = float(low)
        c_val = float(close)
        v_val = float(volume)
        if not (
            math.isfinite(h_val)
            and math.isfinite(l_val)
            and math.isfinite(c_val)
            and math.isfinite(v_val)
        ):
            raise ValueError(f"non_finite_ohlcv_bar:{d.isoformat()}")
        if v_val < 0.0:
            raise ValueError(f"negative_volume:{d.isoformat()}")
        by_day[d] = (d, h_val, l_val, c_val, v_val)
    return [by_day[d] for d in sorted(by_day)]


def _normalize_close_bars(
    close_bars: Sequence[tuple[date, float]],
) -> list[tuple[date, float]]:
    by_day: dict[date, tuple[date, float]] = {}
    for d, close in close_bars:
        if not isinstance(d, date):
            raise TypeError("invalid_bar_date")
        c_val = float(close)
        if not math.isfinite(c_val):
            raise ValueError(f"non_finite_close_bar:{d.isoformat()}")
        by_day[d] = (d, c_val)
    return [by_day[d] for d in sorted(by_day)]


def compute_mfi14_by_day(
    ohlcv_bars: Sequence[tuple[date, float, float, float, float]],
    period: int = 14,
) -> dict[date, float]:
    """Compute standard Money Flow Index from daily `(date, high, low, close, volume)`.

    Preserves exact bit-identical MFI(14) math (`round(..., 8)`) with zero lookahead.
    """
    if isinstance(period, bool) or period < 1:
        raise ValueError(f"invalid_mfi_period:{period}")
    bars = _normalize_ohlcv_bars(ohlcv_bars)
    if len(bars) < period + 1:
        log.debug("mfi_insufficient_bars", bars=len(bars), period=period)
        return {}

    tps = [(h + l + c) / 3.0 for _, h, l, c, _ in bars]
    pos_mf: list[float] = [0.0]
    neg_mf: list[float] = [0.0]
    for i in range(1, len(bars)):
        rmf = tps[i] * bars[i][4]
        if tps[i] > tps[i - 1]:
            pos_mf.append(rmf)
            neg_mf.append(0.0)
        elif tps[i] < tps[i - 1]:
            pos_mf.append(0.0)
            neg_mf.append(rmf)
        else:
            pos_mf.append(0.0)
            neg_mf.append(0.0)

    out: dict[date, float] = {}
    for i in range(period, len(bars)):
        pos_sum = math.fsum(pos_mf[i - period + 1 : i + 1])
        neg_sum = math.fsum(neg_mf[i - period + 1 : i + 1])
        if pos_sum == 0.0 and neg_sum == 0.0:
            mfi = 50.0
        elif neg_sum == 0.0:
            mfi = 100.0
        else:
            mfr = pos_sum / neg_sum
            mfi = 100.0 - 100.0 / (1.0 + mfr)
        out[bars[i][0]] = round(mfi, 8)
    return out


def compute_rsi14_by_day(
    close_bars: Sequence[tuple[date, float]],
    period: int = 14,
) -> dict[date, float]:
    """Compute exact Wilder-smoothed RSI from daily `(date, close)` bars.

    `avg_gain` and `avg_loss` are seeded with the SMA over the first `period` daily
    deltas and updated strictly causally via `(prev * (period - 1) + cur) / period`.
    Returns `100.0` when `avg_loss == 0 and avg_gain > 0`, `50.0` when both are `0`.
    """
    if isinstance(period, bool) or period < 1:
        raise ValueError(f"invalid_rsi_period:{period}")
    bars = _normalize_close_bars(close_bars)
    if len(bars) < period + 1:
        log.debug("rsi_insufficient_bars", bars=len(bars), period=period)
        return {}

    gains: list[float] = []
    losses: list[float] = []
    for i in range(1, len(bars)):
        delta = bars[i][1] - bars[i - 1][1]
        if delta > 0.0:
            gains.append(delta)
            losses.append(0.0)
        elif delta < 0.0:
            gains.append(0.0)
            losses.append(-delta)
        else:
            gains.append(0.0)
            losses.append(0.0)

    def _rsi_from_avgs(avg_gain: float, avg_loss: float) -> float:
        if avg_loss == 0.0 and avg_gain == 0.0:
            return 50.0
        if avg_loss == 0.0:
            return 100.0
        rs = avg_gain / avg_loss
        return 100.0 - 100.0 / (1.0 + rs)

    avg_gain = math.fsum(gains[:period]) / period
    avg_loss = math.fsum(losses[:period]) / period

    out: dict[date, float] = {bars[period][0]: round(_rsi_from_avgs(avg_gain, avg_loss), 6)}
    for idx in range(period, len(gains)):
        avg_gain = (avg_gain * (period - 1) + gains[idx]) / period
        avg_loss = (avg_loss * (period - 1) + losses[idx]) / period
        out[bars[idx + 1][0]] = round(_rsi_from_avgs(avg_gain, avg_loss), 6)
    return out


def compute_macd_hist_by_day(
    close_bars: Sequence[tuple[date, float]],
    fast: int = 12,
    slow: int = 26,
    signal: int = 9,
) -> dict[date, float]:
    """Compute MACD histogram (`dif - dea`) from daily `(date, close)` bars.

    `EMA(fast)` (`alpha = 2/(fast+1)`) and `EMA(slow)` (`alpha = 2/(slow+1)`) are
    seeded by SMA over the first `fast` / `slow` closes; `dif = ema_fast - ema_slow`;
    `dea = EMA(signal)(dif)` seeded by SMA over the first `signal` `dif` values;
    `hist = dif - dea`, rounded to 6 decimals with strictly zero lookahead.
    """
    if (
        isinstance(fast, bool)
        or isinstance(slow, bool)
        or isinstance(signal, bool)
        or fast < 1
        or slow < 1
        or signal < 1
        or fast >= slow
    ):
        raise ValueError(f"invalid_macd_periods:fast={fast},slow={slow},signal={signal}")

    bars = _normalize_close_bars(close_bars)
    min_bars = slow + signal - 1
    if len(bars) < min_bars:
        log.debug(
            "macd_insufficient_bars",
            bars=len(bars),
            min_bars=min_bars,
            fast=fast,
            slow=slow,
            signal=signal,
        )
        return {}

    closes = [c for _, c in bars]
    alpha_fast = 2.0 / (fast + 1.0)
    alpha_slow = 2.0 / (slow + 1.0)
    alpha_signal = 2.0 / (signal + 1.0)

    ema_fast = math.fsum(closes[:fast]) / fast
    for i in range(fast, slow - 1):
        ema_fast = alpha_fast * closes[i] + (1.0 - alpha_fast) * ema_fast

    ema_slow = math.fsum(closes[:slow]) / slow
    ema_fast = alpha_fast * closes[slow - 1] + (1.0 - alpha_fast) * ema_fast
    dif_seed: list[float] = [ema_fast - ema_slow]

    for i in range(slow, slow + signal - 1):
        ema_fast = alpha_fast * closes[i] + (1.0 - alpha_fast) * ema_fast
        ema_slow = alpha_slow * closes[i] + (1.0 - alpha_slow) * ema_slow
        dif_seed.append(ema_fast - ema_slow)

    dea = math.fsum(dif_seed) / signal
    first_idx = slow + signal - 2
    out: dict[date, float] = {bars[first_idx][0]: round(dif_seed[-1] - dea, 6)}

    for i in range(first_idx + 1, len(bars)):
        ema_fast = alpha_fast * closes[i] + (1.0 - alpha_fast) * ema_fast
        ema_slow = alpha_slow * closes[i] + (1.0 - alpha_slow) * ema_slow
        dif = ema_fast - ema_slow
        dea = alpha_signal * dif + (1.0 - alpha_signal) * dea
        out[bars[i][0]] = round(dif - dea, 6)
    return out


def compute_ma_spread_by_day(
    close_bars: Sequence[tuple[date, float]],
    short: int = 20,
    long: int = 60,
) -> dict[date, float]:
    """Compute dual moving-average spread `(SMA(short) / SMA(long)) - 1.0` when `SMA(long) > 0`."""
    if isinstance(short, bool) or isinstance(long, bool) or short < 1 or long < 1 or short >= long:
        raise ValueError(f"invalid_ma_spread_periods:short={short},long={long}")

    bars = _normalize_close_bars(close_bars)
    if len(bars) < long:
        log.debug("ma_spread_insufficient_bars", bars=len(bars), short=short, long=long)
        return {}

    closes = [c for _, c in bars]
    out: dict[date, float] = {}
    for i in range(long - 1, len(bars)):
        sma_short = math.fsum(closes[i - short + 1 : i + 1]) / short
        sma_long = math.fsum(closes[i - long + 1 : i + 1]) / long
        if sma_long > 0.0:
            out[bars[i][0]] = round((sma_short / sma_long) - 1.0, 6)
    return out
