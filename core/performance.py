"""Pure standard-library financial performance & drawdown primitives.

Shared by `app/research_web/` (reports, event studies) and `research_engine/`
(backtest engine, factor engine, decay monitor) without introducing NumPy/pandas
dependencies into the Web runtime.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence

log = logging.getLogger(__name__)


def drawdown_series(nav_or_prices: Sequence[float]) -> list[float]:
    """Return point-by-point drawdown ratios (`<= 0.0`) aligned with `nav_or_prices`."""
    if not nav_or_prices:
        return []
    peak = float(nav_or_prices[0])
    out: list[float] = []
    for raw in nav_or_prices:
        val = float(raw)
        if not math.isfinite(val) or val <= 0.0:
            out.append(0.0)
            continue
        peak = max(peak, val)
        out.append(val / peak - 1.0 if peak > 0.0 else 0.0)
    return out


def max_drawdown(
    nav_or_prices: Sequence[float],
    *,
    underwater_eps: float = 1e-6,
) -> tuple[float, int]:
    """Return `(max_drawdown_ratio, max_underwater_periods)`.

    `max_drawdown_ratio` is `<= 0.0` (e.g. `-0.25` for a 25% drawdown).
    """
    if not nav_or_prices:
        return 0.0, 0
    peak = float(nav_or_prices[0])
    max_dd = 0.0
    uw = 0
    max_uw = 0
    for raw in nav_or_prices:
        val = float(raw)
        if not math.isfinite(val) or val <= 0.0:
            continue
        peak = max(peak, val)
        dd = val / peak - 1.0 if peak > 0.0 else 0.0
        max_dd = min(max_dd, dd)
        if dd < -underwater_eps:
            uw += 1
            max_uw = max(max_uw, uw)
        else:
            uw = 0
    return max_dd, max_uw


def cagr(total_return: float, years: float) -> float:
    """Compute compound annual growth rate from total return ratio and span in years."""
    if not math.isfinite(total_return) or not math.isfinite(years):
        return 0.0
    if total_return <= -1.0:
        return -1.0
    safe_years = max(float(years), 1e-6)
    return float((1.0 + float(total_return)) ** (1.0 / safe_years) - 1.0)


def annualized_volatility(
    returns: Sequence[float],
    *,
    periods_per_year: float = 242.0,
    ddof: int = 1,
) -> float | None:
    """Compute annualized volatility of periodic returns (ratio, not percent)."""
    clean = [float(r) for r in returns if math.isfinite(float(r))]
    n = len(clean)
    if n <= ddof or n == 0:
        return None
    mean_r = sum(clean) / n
    var = sum((r - mean_r) ** 2 for r in clean) / (n - ddof)
    if var < 0.0:
        return None
    return math.sqrt(var) * math.sqrt(float(periods_per_year))


def sharpe_ratio(
    ann_return: float,
    ann_vol: float | None,
    *,
    risk_free_rate: float = 0.02,
    eps: float = 1e-9,
) -> float:
    """Compute annualized Sharpe ratio from annualized return and volatility."""
    if ann_vol is None or not math.isfinite(ann_vol) or ann_vol <= eps:
        return 0.0
    if not math.isfinite(ann_return):
        return 0.0
    return float((ann_return - risk_free_rate) / ann_vol)


def calmar_ratio(ann_return: float, max_dd: float, *, eps: float = 1e-6) -> float:
    """Compute Calmar ratio (`ann_return / abs(max_dd)`)."""
    if not math.isfinite(ann_return) or not math.isfinite(max_dd):
        return 0.0
    if abs(max_dd) <= eps:
        return 0.0
    return float(ann_return / abs(max_dd))


def summarize_price_series(
    closes: Sequence[float],
    *,
    periods_per_year: float = 252.0,
    min_vol_obs: int = 5,
) -> dict[str, float | None]:
    """Compute trailing 20d/60d/250d returns, max drawdown, and annualized vol (in %)."""
    clean = [float(c) for c in closes if c is not None and math.isfinite(float(c)) and float(c) > 0]
    if len(clean) < 2:
        return {
            "latest_close": clean[-1] if clean else None,
            "ret_20d_pct": None,
            "ret_60d_pct": None,
            "ret_250d_pct": None,
            "max_drawdown_pct": None,
            "annualized_vol_pct": None,
        }
    latest = clean[-1]
    ret_20 = (latest / clean[max(0, len(clean) - 21)] - 1.0) * 100.0 if len(clean) >= 21 else None
    ret_60 = (latest / clean[max(0, len(clean) - 61)] - 1.0) * 100.0 if len(clean) >= 61 else None
    ret_250 = (
        (latest / clean[max(0, len(clean) - 251)] - 1.0) * 100.0 if len(clean) >= 251 else None
    )
    dd_ratio, _ = max_drawdown(clean)
    daily_rets = [clean[i] / clean[i - 1] - 1.0 for i in range(1, len(clean))]
    ann_vol_ratio: float | None = None
    if len(daily_rets) >= min_vol_obs:
        ann_vol_ratio = annualized_volatility(daily_rets, periods_per_year=periods_per_year, ddof=0)
    return {
        "latest_close": round(latest, 4),
        "ret_20d_pct": round(ret_20, 2) if ret_20 is not None else None,
        "ret_60d_pct": round(ret_60, 2) if ret_60 is not None else None,
        "ret_250d_pct": round(ret_250, 2) if ret_250 is not None else None,
        "max_drawdown_pct": round(dd_ratio * 100.0, 2),
        "annualized_vol_pct": (
            round(ann_vol_ratio * 100.0, 2) if ann_vol_ratio is not None else None
        ),
    }


def summarize_nav_series(
    nav_values: Sequence[float],
    *,
    periods_per_year: float = 242.0,
    risk_free_rate: float = 0.02,
    ddof: int = 1,
) -> dict[str, float | int]:
    """Compute core NAV scorecard (total_return, cagr, ann_vol, sharpe, max_dd, calmar, max_uw)."""
    clean = [
        float(v) for v in nav_values if v is not None and math.isfinite(float(v)) and float(v) > 0
    ]
    if len(clean) < 2:
        return {
            "observations": len(clean),
            "total_return": 0.0,
            "cagr": 0.0,
            "ann_vol": 0.0,
            "sharpe": 0.0,
            "max_dd": 0.0,
            "calmar": 0.0,
            "max_underwater_periods": 0,
        }
    rets = [clean[i] / clean[i - 1] - 1.0 for i in range(1, len(clean))]
    years = max(len(clean) / float(periods_per_year), 1e-6)
    total_ret = clean[-1] / clean[0] - 1.0
    ann_ret = cagr(total_ret, years)
    ann_vol = annualized_volatility(rets, periods_per_year=periods_per_year, ddof=ddof) or 0.0
    dd_ratio, max_uw = max_drawdown(clean)
    return {
        "observations": len(clean),
        "total_return": total_ret,
        "cagr": ann_ret,
        "ann_vol": ann_vol,
        "sharpe": sharpe_ratio(ann_ret, ann_vol, risk_free_rate=risk_free_rate),
        "max_dd": dd_ratio,
        "calmar": calmar_ratio(ann_ret, dd_ratio),
        "max_underwater_periods": max_uw,
    }
