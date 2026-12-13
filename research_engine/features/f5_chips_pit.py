"""Exact 1:1 Python port of RWB F5 chip distribution model (`rwb-chip-turnover-1`).

Provides:
1. `estimate_chips_exact(...)`: exact 1:1 parity with `app/research_web/ui/asset-chips.mjs`.
2. `compute_rolling_chips_pit(...)`: fast strictly-PIT rolling chip metrics for full history.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

CHIP_MODEL_VERSION = "rwb-chip-turnover-1"


@dataclass(frozen=True)
class ChipKernel:
    l: float
    h: float
    m: float
    mean: float
    atom: bool
    algorithm: str

    def cdf(self, x: float, strict: bool = False) -> float:
        if self.atom:
            return float(x > self.l) if strict else float(x >= self.l)
        if x <= self.l:
            return 0.0
        if x >= self.h:
            return 1.0
        if self.algorithm == "uniform":
            return (x - self.l) / (self.h - self.l)
        if x <= self.m:
            return (x - self.l) ** 2 / ((self.h - self.l) * (self.m - self.l))
        return 1.0 - (self.h - x) ** 2 / ((self.h - self.l) * (self.h - self.m))

    def moment(self, x: float, strict: bool = False) -> float:
        if self.atom:
            cond = (x > self.l) if strict else (x >= self.l)
            return self.mean if cond else 0.0
        if x <= self.l:
            return 0.0
        if x >= self.h:
            return self.mean
        if self.algorithm == "uniform":
            return (x - self.l) * (x + self.l) / (2.0 * (self.h - self.l))
        if x <= self.m:
            u = x - self.l
            return 2.0 * (self.l * u * u / 2.0 + u ** 3 / 3.0) / ((self.h - self.l) * (self.m - self.l))
        u = self.h - x
        return self.mean - 2.0 * (self.h * u * u / 2.0 - u ** 3 / 3.0) / ((self.h - self.l) * (self.h - self.m))


def _make_kernel(low: float, high: float, vwap: float, algorithm: str) -> ChipKernel:
    if high == low:
        m = low
    elif algorithm == "uniform":
        m = (low + high) / 2.0
    else:
        m = max(low, min(high, vwap))
    mean = m if algorithm == "uniform" else (low + high + m) / 3.0
    return ChipKernel(l=low, h=high, m=m, mean=mean, atom=(low == high), algorithm=algorithm)


def _peak_of(cohorts: list[tuple[ChipKernel, float, int]], algorithm: str) -> float:
    events: dict[float, list[float]] = {}

    def add_evt(x: float, slope: float, intercept: float) -> None:
        if x in events:
            events[x][0] += slope
            events[x][1] += intercept
        else:
            events[x] = [slope, intercept]

    for k, weight, _ in cohorts:
        if k.atom:
            width = min(0.01, k.l / 2.0)
            a = weight / (width * width)
            add_evt(k.l - width, a, -a * (k.l - width))
            add_evt(k.l, -2.0 * a, 2.0 * a * k.l)
            add_evt(k.l + width, a, -a * (k.l + width))
            continue
        if algorithm == "uniform":
            d = weight / (k.h - k.l)
            add_evt(k.l, 0.0, d)
            add_evt(k.h, 0.0, -d)
            continue
        if k.m > k.l:
            a = 2.0 * weight / ((k.h - k.l) * (k.m - k.l))
            add_evt(k.l, a, -a * k.l)
            add_evt(k.m, -a, a * k.l)
        if k.h > k.m:
            a = -2.0 * weight / ((k.h - k.l) * (k.h - k.m))
            add_evt(k.m, a, -a * k.h)
            add_evt(k.h, -a, a * k.h)

    slope = 0.0
    intercept = 0.0
    best = -math.inf
    price: float | None = None

    def consider(x: float) -> None:
        nonlocal best, price
        density = max(0.0, slope * x + intercept)
        if price is None or density > best + max(1e-12, abs(best) * 1e-12):
            best = density
            price = x

    for x in sorted(events.keys()):
        a, b = events[x]
        consider(x)
        slope += a
        intercept += b
        consider(x)
    return price if price is not None else cohorts[0][0].mean


def estimate_chips_exact(
    rows: list[dict[str, Any]],
    *,
    algorithm: str = "triangle",
    decay: float = 1.0,
    peak_upper_pct: float = 10.0,
    peak_lower_pct: float = 10.0,
    age_short: int = 2,
    age_middle: int = 10,
    age_long: int = 100,
    partial_window: bool = False,
) -> dict[str, Any]:
    """Exact 1:1 implementation matching `estimateChips` in `asset-chips.mjs`."""
    if len(rows) < 5:
        return {"status": "unavailable", "reason": "chip_history_short"}

    cohorts: list[tuple[ChipKernel, float, int]] = []
    survival = 1.0
    n = len(rows)
    for i in range(n - 1, -1, -1):
        b = rows[i]
        turn_pct = float(b["turnover_rate_pct"])
        rate = min(1.0, turn_pct / 100.0 * decay)
        weight = survival if (not partial_window and i == 0) else survival * rate
        survival *= 1.0 - rate
        if weight > 0:
            low = float(b["low"])
            high = float(b["high"])
            vwap = float(b["vwap"]) if b.get("vwap") is not None else (low + high + 2.0 * float(b["close"])) / 4.0
            cohorts.append((_make_kernel(low, high, vwap, algorithm), weight, n - 1 - i))

    if not cohorts:
        b0 = rows[0]
        low0, high0 = float(b0["low"]), float(b0["high"])
        vwap0 = float(b0["vwap"]) if b0.get("vwap") is not None else (low0 + high0 + 2.0 * float(b0["close"])) / 4.0
        cohorts.append((_make_kernel(low0, high0, vwap0, algorithm), 1.0, n - 1))

    total = sum(w for _, w, _ in cohorts)
    cohorts = [(k, w / total, age) for k, w, age in cohorts]

    low_all = min(k.l for k, _, _ in cohorts)
    high_all = max(k.h for k, _, _ in cohorts)

    def cdf(x: float, strict: bool = False) -> float:
        val = sum(w * k.cdf(x, strict) for k, w, _ in cohorts)
        return max(0.0, min(1.0, val))

    def quantile(q: float) -> float:
        lo, hi = low_all, high_all
        for _ in range(52):
            mid = (lo + hi) / 2.0
            if cdf(mid) < q:
                lo = mid
            else:
                hi = mid
        return (lo + hi) / 2.0

    peak = _peak_of(cohorts, algorithm)
    peak_lower = peak * (1.0 - peak_lower_pct / 100.0)
    peak_upper = peak * (1.0 + peak_upper_pct / 100.0)

    def age_group(age: int) -> int:
        return 3 if age < age_short else (2 if age < age_middle else (1 if age < age_long else 0))

    ages = [0.0, 0.0, 0.0, 0.0]
    average_cost = 0.0
    mean_age = 0.0
    peak_mass = 0.0
    peak_cost = 0.0
    for k, w, age in cohorts:
        g = age_group(age)
        mass = max(0.0, k.cdf(peak_upper) - k.cdf(peak_lower, True))
        ages[g] += w
        average_cost += w * k.mean
        mean_age += w * age
        peak_mass += w * mass
        peak_cost += w * (k.moment(peak_upper) - k.moment(peak_lower, True))

    c05, c95 = quantile(0.05), quantile(0.95)
    c15, c85 = quantile(0.15), quantile(0.85)
    ref_close = float(rows[-1]["close"])
    profitable = cdf(ref_close, True)
    at_or_below = cdf(ref_close, False)
    return {
        "status": "ready",
        "modelVersion": CHIP_MODEL_VERSION,
        "averageCost": average_cost,
        "peak": peak,
        "peakLower": peak_lower,
        "peakUpper": peak_upper,
        "profitFraction": profitable,
        "lockedFraction": 1.0 - at_or_below,
        "atCostFraction": max(0.0, at_or_below - profitable),
        "cost90": [c05, c95],
        "cost70": [c15, c85],
        "concentration90": (c95 - c05) / (c95 + c05) if (c95 + c05) > 0 else 0.0,
        "concentration70": (c85 - c15) / (c85 + c15) if (c85 + c15) > 0 else 0.0,
        "ageFractions": ages,
        "meanAge": mean_age,
        "peakFraction": peak_mass,
        "peakAverageCost": (peak_cost / peak_mass) if peak_mass > 0 else None,
        "referenceClose": ref_close,
    }


def compute_rolling_chips_pit(
    df: pd.DataFrame,
    *,
    decay: float = 1.0,
    max_lookback: int = 250,
    survival_eps: float = 1e-4,
) -> pd.DataFrame:
    """Fast strictly-PIT rolling chip metrics (prefix-causal: day t uses ONLY 0..t).

    Uses vectorized numpy triangular CDF evaluation on surviving cohorts up to
    `max_lookback` days (with turnover decay stopping early when residual < survival_eps).
    """
    n = len(df)
    out = pd.DataFrame(index=df.index)
    cols = [
        "chip_avg_cost",
        "chip_peak_price",
        "chip_profit_frac",
        "chip_locked_frac",
        "chip_conc90",
        "chip_conc70",
        "chip_peak_frac",
        "chip_overhead_pressure",  # locked chips within +5%..+30% above close
    ]
    for c in cols:
        out[c] = np.nan
    if n < 5:
        return out

    lows = df["low"].to_numpy(dtype=np.float64)
    highs = df["high"].to_numpy(dtype=np.float64)
    closes = df["close"].to_numpy(dtype=np.float64)
    if "amount" in df.columns and "volume" in df.columns:
        vol = df["volume"].to_numpy(dtype=np.float64)
        amt = df["amount"].to_numpy(dtype=np.float64)
        fallback_vwap = (lows + highs + 2.0 * closes) / 4.0
        raw_vwap = np.divide(amt, vol, out=fallback_vwap.copy(), where=(np.isfinite(vol) & (vol > 0) & np.isfinite(amt)))
        # Handle share vs lot unit differences gracefully by clamping inside [low, high]
        vwaps = np.where((raw_vwap >= lows * 0.99) & (raw_vwap <= highs * 1.01), np.clip(raw_vwap, lows, highs), (lows + highs + 2.0 * closes) / 4.0)
    else:
        vwaps = (lows + highs + 2.0 * closes) / 4.0

    if "turnover_rate_pct" in df.columns:
        turns = np.nan_to_num(df["turnover_rate_pct"].to_numpy(dtype=np.float64), nan=1.0)
        turns = np.where(turns <= 0, 0.5, turns)
    else:
        turns = np.full(n, 2.0, dtype=np.float64)

    means = (lows + highs + vwaps) / 3.0
    rates = np.clip(turns / 100.0 * decay, 0.0, 1.0)

    avg_cost_arr = np.full(n, np.nan)
    peak_arr = np.full(n, np.nan)
    profit_arr = np.full(n, np.nan)
    locked_arr = np.full(n, np.nan)
    conc90_arr = np.full(n, np.nan)
    conc70_arr = np.full(n, np.nan)
    peak_frac_arr = np.full(n, np.nan)
    overhead_arr = np.full(n, np.nan)

    def _vec_cdf_many(xs: np.ndarray, l_s: np.ndarray, h_s: np.ndarray, m_s: np.ndarray, w_s: np.ndarray) -> np.ndarray:
        """Evaluate exact triangular-kernel CDF at all points `xs` (shape M,) in one vectorized BLAS matvec."""
        x = xs[:, None]          # (M, 1)
        l = l_s[None, :]         # (1, K)
        h = h_s[None, :]
        m = m_s[None, :]
        span = h - l
        atom = span <= 1e-12
        c = np.zeros((len(xs), len(l_s)), dtype=np.float64)
        # Above h or atom with x >= l
        c = np.where(atom, (x >= l).astype(np.float64), np.where(x >= h, 1.0, 0.0))
        left = (~atom) & (x > l) & (x <= m) & (m > l)
        right = (~atom) & (x > m) & (x < h) & (h > m)
        if left.any():
            denom_l = np.where(left, span * (m - l), 1.0)
            c = np.where(left, ((x - l) ** 2) / denom_l, c)
        if right.any():
            denom_r = np.where(right, span * (h - m), 1.0)
            c = np.where(right, 1.0 - ((h - x) ** 2) / denom_r, c)
        return np.clip(c @ w_s, 0.0, 1.0)

    # Pre-allocate reusable survival scratch buffer
    w_buf = np.empty(max_lookback, dtype=np.float64)
    n_grid = 33  # 32-bin grid (fast & accurate for peak + q05/q15/q85/q95)

    for t in range(4, n):
        start = max(0, t - max_lookback + 1)
        r_slice = rates[start : t + 1]
        k_len = len(r_slice)
        surv = 1.0
        eff_start = 0
        for j in range(k_len - 1, -1, -1):
            if j == 0:
                w_buf[j] = surv
            else:
                rj = r_slice[j]
                w_buf[j] = surv * rj
                surv *= 1.0 - rj
                if surv < survival_eps:
                    eff_start = j
                    break
        w = w_buf[eff_start:k_len]
        sl = slice(start + eff_start, t + 1)
        w_sum = float(w.sum())
        if w_sum <= 0.0:
            continue
        w_norm = w / w_sum

        l_s = lows[sl]
        h_s = highs[sl]
        m_s = vwaps[sl]
        mean_s = means[sl]

        avg_cost = float(np.dot(w_norm, mean_s))
        ref_c = closes[t]
        lo_all = float(l_s.min())
        hi_all = float(h_s.max())

        if hi_all > lo_all + 1e-9:
            grid = np.linspace(lo_all, hi_all, n_grid)
            # Batch-evaluate grid + [ref_c, ref_c*1.03, ref_c*1.30] in a single vectorized matvec!
            eval_xs = np.empty(n_grid + 3, dtype=np.float64)
            eval_xs[:n_grid] = grid
            eval_xs[n_grid] = ref_c
            eval_xs[n_grid + 1] = ref_c * 1.03
            eval_xs[n_grid + 2] = ref_c * 1.30
            all_cdfs = _vec_cdf_many(eval_xs, l_s, h_s, m_s, w_norm)
            cdfs = all_cdfs[:n_grid]
            prof = float(all_cdfs[n_grid])
            c_up03 = float(all_cdfs[n_grid + 1])
            c_up30 = float(all_cdfs[n_grid + 2])

            diffs = np.diff(cdfs)
            pk_idx = int(np.argmax(diffs))
            pk_price = float((grid[pk_idx] + grid[pk_idx + 1]) * 0.5)
            q05, q15, q85, q95 = (float(v) for v in np.interp((0.05, 0.15, 0.85, 0.95), cdfs, grid))
            pk_lo_hi = _vec_cdf_many(np.array([pk_price * 0.90, pk_price * 1.10]), l_s, h_s, m_s, w_norm)
            pk_frac = max(0.0, float(pk_lo_hi[1] - pk_lo_hi[0]))
        else:
            scalars = _vec_cdf_many(np.array([ref_c, ref_c * 1.03, ref_c * 1.30]), l_s, h_s, m_s, w_norm)
            prof, c_up03, c_up30 = float(scalars[0]), float(scalars[1]), float(scalars[2])
            pk_price = lo_all
            q05 = q15 = q85 = q95 = lo_all
            pk_frac = 1.0

        avg_cost_arr[t] = avg_cost
        peak_arr[t] = pk_price
        profit_arr[t] = prof
        locked_arr[t] = max(0.0, 1.0 - prof)
        conc90_arr[t] = (q95 - q05) / (q95 + q05) if (q95 + q05) > 0 else 0.0
        conc70_arr[t] = (q85 - q15) / (q85 + q15) if (q85 + q15) > 0 else 0.0
        peak_frac_arr[t] = pk_frac
        overhead_arr[t] = max(0.0, c_up30 - c_up03)

    out["chip_avg_cost"] = avg_cost_arr
    out["chip_peak_price"] = peak_arr
    out["chip_profit_frac"] = profit_arr
    out["chip_locked_frac"] = locked_arr
    out["chip_conc90"] = conc90_arr
    out["chip_conc70"] = conc70_arr
    out["chip_peak_frac"] = peak_frac_arr
    out["chip_overhead_pressure"] = overhead_arr
    return out
