"""Aligned return/drawdown/volatility/correlation/annual-return calculations & bundle formatters."""

from __future__ import annotations

import math
import re
from datetime import date
from typing import Any

from .compare_targets import (
    _extract_date_str,
    _parse_cn_number,
    _parse_yi_value,
    _safe_float,
)

DEFAULT_RISK_FREE_RATE_ANNUAL = 0.02
_MAX_CHART_POINTS = 900


def _compute_daily_returns(prices: list[float]) -> list[float]:
    returns: list[float] = []
    for idx in range(1, len(prices)):
        prev_p = prices[idx - 1]
        cur_p = prices[idx]
        if prev_p > 0:
            returns.append((cur_p / prev_p) - 1.0)
    return returns


def _compute_pearson_corr(xs: list[float], ys: list[float]) -> float | None:
    n = min(len(xs), len(ys))
    if n < 5:
        return None
    mx = sum(xs[:n]) / n
    my = sum(ys[:n]) / n
    cov = sum((xs[i] - mx) * (ys[i] - my) for i in range(n))
    vx = sum((xs[i] - mx) ** 2 for i in range(n))
    vy = sum((ys[i] - my) ** 2 for i in range(n))
    denom = math.sqrt(max(0.0, vx * vy))
    if denom <= 1e-12:
        return None
    return round(max(-1.0, min(1.0, cov / denom)), 2)


def _compute_series_analytics(
    dates: list[str],
    prices: list[float],
    *,
    rf_annual: float = DEFAULT_RISK_FREE_RATE_ANNUAL,
) -> dict[str, Any]:
    """Compute base=100 NAV curve, period/annualized return, volatility, max drawdown, Sharpe, Calmar, and win rate."""
    if len(dates) < 2 or len(dates) != len(prices) or prices[0] <= 0:
        return {
            "nav_series": [],
            "period_return_pct": None,
            "annualized_return_pct": None,
            "annualized_vol_pct": None,
            "max_drawdown_pct": None,
            "return_drawdown_ratio": None,
            "sharpe_ratio": None,
            "calmar_ratio": None,
            "win_rate_pct": None,
            "last_day_change_pct": None,
        }

    base = prices[0]
    nav_series = [round((p / base) * 100.0, 2) for p in prices]
    total_ratio = prices[-1] / base
    period_return_pct = round((total_ratio - 1.0) * 100.0, 2)

    daily_returns: list[float] = []
    peak = prices[0]
    max_dd = 0.0
    for idx in range(1, len(prices)):
        prev_p = prices[idx - 1]
        cur_p = prices[idx]
        if prev_p > 0:
            daily_returns.append((cur_p / prev_p) - 1.0)
        peak = max(peak, cur_p)
        dd = (cur_p / peak) - 1.0
        max_dd = min(max_dd, dd)

    n_returns = len(daily_returns)
    ann_return_pct: float | None = None
    if n_returns >= 20 and total_ratio > 0:
        ann_return_pct = round(((total_ratio ** (252.0 / n_returns)) - 1.0) * 100.0, 2)
    elif n_returns >= 4:
        ann_return_pct = round((total_ratio - 1.0) * (252.0 / n_returns) * 100.0, 2)

    ann_vol_pct: float | None = None
    sharpe_ratio: float | None = None
    if n_returns >= 2:
        mean_r = sum(daily_returns) / n_returns
        var_r = sum((r - mean_r) ** 2 for r in daily_returns) / (n_returns - 1)
        std_r = math.sqrt(max(0.0, var_r))
        ann_vol_pct = round(std_r * math.sqrt(252.0) * 100.0, 2)
        if n_returns >= 4 and std_r > 1e-12:
            rf_daily = rf_annual / 252.0
            sharpe_ratio = round(((mean_r - rf_daily) / std_r) * math.sqrt(252.0), 2)

    max_dd_pct = round(max_dd * 100.0, 2)
    ret_dd_ratio: float | None = None
    calmar_ratio: float | None = None
    if max_dd_pct < -0.05:
        ret_dd_ratio = round(period_return_pct / abs(max_dd_pct), 2)
        if ann_return_pct is not None:
            calmar_ratio = round(ann_return_pct / abs(max_dd_pct), 2)

    win_rate_pct: float | None = None
    if n_returns >= 1:
        wins = sum(1 for r in daily_returns if r > 0)
        win_rate_pct = round((wins / n_returns) * 100.0, 2)

    last_day_change = round(daily_returns[-1] * 100.0, 2) if daily_returns else None
    return {
        "nav_series": nav_series,
        "period_return_pct": period_return_pct,
        "annualized_return_pct": ann_return_pct,
        "annualized_vol_pct": ann_vol_pct,
        "max_drawdown_pct": max_dd_pct,
        "return_drawdown_ratio": ret_dd_ratio,
        "sharpe_ratio": sharpe_ratio,
        "calmar_ratio": calmar_ratio,
        "win_rate_pct": win_rate_pct,
        "last_day_change_pct": last_day_change,
    }


def _compute_annual_returns(
    aligned_dates: list[str],
    aligned_prices: dict[str, list[float]],
    symbols: list[str],
    *,
    current_year: int | None = None,
) -> list[dict[str, Any]]:
    """Compute calendar-year return breakdown with partial-year annotations across aligned trading dates."""
    if len(aligned_dates) < 2 or not aligned_prices:
        return []

    year_indices: dict[int, list[int]] = {}
    for idx, d in enumerate(aligned_dates):
        try:
            yr = int(d[:4])
        except ValueError:
            continue
        year_indices.setdefault(yr, []).append(idx)

    years = sorted(year_indices.keys())
    if not years:
        return []

    ref_year = current_year if current_year is not None else date.today().year
    first_year = years[0]
    last_year = years[-1]

    out: list[dict[str, Any]] = []
    prev_year_last_idx: int | None = None
    for yr in years:
        idxs = year_indices[yr]
        end_idx = idxs[-1]
        base_idx = prev_year_last_idx if prev_year_last_idx is not None else idxs[0]
        if base_idx == end_idx:
            prev_year_last_idx = end_idx
            continue
        trading_days = len(idxs)
        first_d = aligned_dates[idxs[0]]
        last_d = aligned_dates[end_idx]

        partial_start = yr == first_year and first_d[5:] > "01-15"
        partial_end = yr == last_year and (
            last_d[5:] < "12-25" or (yr == ref_year and last_d[5:] < "12-31")
        )
        is_partial = bool(partial_start or partial_end)
        label_suffix: str | None = None
        if partial_start and not partial_end:
            label_suffix = f"{trading_days}日" if trading_days < 15 else f"{first_d[5:]}起"
        elif partial_end and not partial_start:
            label_suffix = "今年以来" if yr == ref_year else f"至{last_d[5:]}"
        elif partial_start and partial_end:
            if trading_days < 15:
                label_suffix = f"{trading_days}日"
            else:
                label_suffix = f"{first_d[5:]}~{last_d[5:]}"

        values: dict[str, float | None] = {}
        numeric_pairs: list[tuple[str, float]] = []
        for sym in symbols:
            series = aligned_prices.get(sym)
            if not series or end_idx >= len(series) or base_idx >= len(series):
                values[sym] = None
                continue
            p0 = series[base_idx]
            p1 = series[end_idx]
            if p0 > 0:
                ret = round(((p1 / p0) - 1.0) * 100.0, 2)
                values[sym] = ret
                numeric_pairs.append((sym, ret))
            else:
                values[sym] = None
        best_symbols: list[str] = []
        if len(numeric_pairs) >= 2:
            top = max(v for _, v in numeric_pairs)
            cands = [s for s, v in numeric_pairs if abs(v - top) <= 1e-6]
            if 0 < len(cands) < len(numeric_pairs):
                best_symbols = cands
        if numeric_pairs:
            out.append(
                {
                    "year": yr,
                    "trading_days": trading_days,
                    "is_partial": is_partial,
                    "label_suffix": label_suffix,
                    "values": values,
                    "best_symbols": best_symbols,
                }
            )
        prev_year_last_idx = end_idx
    return out


def _compute_correlation_matrix(
    symbols: list[str],
    daily_returns_by_symbol: dict[str, list[float]],
) -> dict[str, Any] | None:
    """Compute symmetric N×N daily-return Pearson correlation matrix on aligned trading dates."""
    if len(symbols) < 2:
        return None
    n = len(symbols)
    matrix: list[list[float | None]] = [[None for _ in range(n)] for _ in range(n)]
    has_off_diag = False
    for i in range(n):
        ri = daily_returns_by_symbol.get(symbols[i]) or []
        if len(ri) >= 5:
            matrix[i][i] = 1.0
        for j in range(i + 1, n):
            rj = daily_returns_by_symbol.get(symbols[j]) or []
            c = _compute_pearson_corr(ri, rj) if (len(ri) >= 5 and len(rj) >= 5) else None
            matrix[i][j] = c
            matrix[j][i] = c
            if c is not None:
                has_off_diag = True
    if not has_off_diag:
        return None
    return {"symbols": list(symbols), "matrix": matrix}


def _align_price_maps(
    price_maps: dict[str, dict[str, float]],
) -> tuple[list[str], dict[str, list[float]], str]:
    """Align multi-asset daily price series onto a common trading calendar without lookahead."""
    valid_syms = [sym for sym, pmap in price_maps.items() if len(pmap) >= 2]
    if len(valid_syms) < 2:
        if len(valid_syms) == 1:
            sym = valid_syms[0]
            dates = sorted(price_maps[sym].keys())
            return dates, {sym: [price_maps[sym][d] for d in dates]}, "single_asset"
        return [], {}, "none"

    common_dates = sorted(set.intersection(*(set(price_maps[s].keys()) for s in valid_syms)))
    if len(common_dates) >= 5:
        aligned = {sym: [price_maps[sym][d] for d in common_dates] for sym in valid_syms}
        return common_dates, aligned, "exact_intersection"

    # Cross-market fallback: union calendar clipped to shared span, strictly forward-filled (no lookahead).
    min_common_start = max(min(price_maps[s].keys()) for s in valid_syms)
    max_common_end = min(max(price_maps[s].keys()) for s in valid_syms)
    union_dates = sorted(
        d
        for d in set.union(*(set(price_maps[s].keys()) for s in valid_syms))
        if min_common_start <= d <= max_common_end
    )
    if len(union_dates) < 2:
        return [], {}, "insufficient_overlap"

    aligned_ffill: dict[str, list[float]] = {sym: [] for sym in valid_syms}
    kept_dates: list[str] = []
    last_seen: dict[str, float] = {}
    for d in union_dates:
        for sym in valid_syms:
            if d in price_maps[sym]:
                last_seen[sym] = price_maps[sym][d]
        if len(last_seen) == len(valid_syms):
            kept_dates.append(d)
            for sym in valid_syms:
                aligned_ffill[sym].append(last_seen[sym])
    return kept_dates, aligned_ffill, "ffill_union"


def _downsample_indices(length: int, max_points: int = _MAX_CHART_POINTS) -> list[int]:
    if length <= max_points or max_points < 2:
        return list(range(length))
    step = (length - 1) / (max_points - 1)
    idxs = [round(i * step) for i in range(max_points - 1)]
    idxs.append(length - 1)
    seen: set[int] = set()
    out: list[int] = []
    for i in idxs:
        if i not in seen:
            seen.add(i)
            out.append(i)
    return out


def _align_benchmark_to_dates(
    aligned_dates: list[str],
    sample_idxs: list[int],
    bm_pmap: dict[str, float],
    *,
    symbol: str,
    name: str,
) -> tuple[dict[str, Any] | None, list[float | None]]:
    """Align benchmark prices onto `aligned_dates` without shrinking primary assets or introducing lookahead."""
    if not aligned_dates or len(bm_pmap) < 2:
        return None, []
    bm_dates_sorted = sorted(bm_pmap.keys())
    bm_ptr = 0
    last_bm_price: float | None = None
    bm_aligned: list[float | None] = []
    active_dates: list[str] = []
    active_prices: list[float] = []

    for d in aligned_dates:
        while bm_ptr < len(bm_dates_sorted) and bm_dates_sorted[bm_ptr] <= d:
            last_bm_price = bm_pmap[bm_dates_sorted[bm_ptr]]
            bm_ptr += 1
        bm_aligned.append(last_bm_price)
        if last_bm_price is not None:
            active_dates.append(d)
            active_prices.append(last_bm_price)

    if len(active_prices) < 2 or active_prices[0] <= 0:
        return None, []

    base_p = active_prices[0]
    nav_full: list[float | None] = [
        round((p / base_p) * 100.0, 2) if p is not None else None for p in bm_aligned
    ]
    sampled_nav = [nav_full[i] for i in sample_idxs]
    stats = _compute_series_analytics(active_dates, active_prices)
    return (
        {
            "symbol": symbol,
            "name": name,
            "normalized_series": sampled_nav,
            "total_return_pct": stats["period_return_pct"],
            "max_drawdown_pct": stats["max_drawdown_pct"],
            "start_date": active_dates[0],
            "end_date": active_dates[-1],
            "trading_days": len(active_dates),
        },
        bm_aligned,
    )


def _compute_benchmark_relative_metrics(
    asset_prices: list[float],
    bm_aligned: list[float | None],
    *,
    bm_total_return_pct: float | None,
) -> tuple[float | None, float | None, float | None]:
    """Compute excess return (%), Beta, and annualized Information Ratio vs benchmark on exact overlapping dates."""
    if not asset_prices or not bm_aligned or len(asset_prices) != len(bm_aligned):
        return None, None, None
    pairs: list[tuple[float, float]] = [
        (a, b)
        for a, b in zip(asset_prices, bm_aligned, strict=True)
        if a is not None and a > 0 and b is not None and b > 0
    ]
    if len(pairs) < 2:
        return None, None, None

    a_span_ret = ((pairs[-1][0] / pairs[0][0]) - 1.0) * 100.0
    bm_span_ret = (
        bm_total_return_pct
        if bm_total_return_pct is not None
        else ((pairs[-1][1] / pairs[0][1]) - 1.0) * 100.0
    )
    excess_return_pct = round(a_span_ret - bm_span_ret, 2)

    r_a = _compute_daily_returns([p[0] for p in pairs])
    r_b = _compute_daily_returns([p[1] for p in pairs])
    n = min(len(r_a), len(r_b))
    if n < 20:
        return excess_return_pct, None, None

    mean_a = sum(r_a[:n]) / n
    mean_b = sum(r_b[:n]) / n
    cov = sum((r_a[i] - mean_a) * (r_b[i] - mean_b) for i in range(n)) / (n - 1)
    var_b = sum((r_b[i] - mean_b) ** 2 for i in range(n)) / (n - 1)
    beta = round(cov / var_b, 2) if var_b > 1e-12 else None

    diffs = [r_a[i] - r_b[i] for i in range(n)]
    mean_d = sum(diffs) / n
    var_d = sum((d - mean_d) ** 2 for d in diffs) / (n - 1)
    std_d = math.sqrt(max(0.0, var_d))
    ir = round((mean_d / std_d) * math.sqrt(252.0), 2) if std_d > 1e-12 else None
    return excess_return_pct, beta, ir


def _extract_cn_financials(
    rows: list[dict[str, Any]],
    *,
    cutoff_date: str,
) -> dict[str, Any]:
    """Extract latest PIT-compliant CN financial metrics, YoY growth, and exact TTM revenue."""
    dated: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        d = _extract_date_str(row)
        if not d or d > cutoff_date:
            continue
        dated.append((d, row))
    if not dated:
        return {}
    dated.sort(key=lambda item: item[0], reverse=True)
    by_date = dict(dated)
    latest_date, latest = dated[0]

    def _row_rev(r: dict[str, Any] | None) -> float | None:
        if not r:
            return None
        return _safe_float(
            r.get("TOTAL_OPERATE_INCOME") or r.get("revenue") or r.get("total_revenue")
        )

    def _row_np(r: dict[str, Any] | None) -> float | None:
        if not r:
            return None
        return _safe_float(r.get("PARENT_NETPROFIT") or r.get("net_profit") or r.get("net_income"))

    revenue = _row_rev(latest)
    net_profit = _row_np(latest)
    roe = _safe_float(latest.get("WEIGHTAVG_ROE") or latest.get("roe"))
    gross_margin = _safe_float(
        latest.get("XSMLL") or latest.get("gross_margin") or latest.get("gross_profit_margin")
    )
    net_margin = _safe_float(latest.get("XSJLL") or latest.get("net_margin"))
    if net_margin is None and revenue and revenue > 0 and net_profit is not None:
        net_margin = round((net_profit / revenue) * 100.0, 2)

    rev_yoy = _safe_float(latest.get("TOTALOPERATEREVETZ") or latest.get("revenue_yoy"))
    profit_yoy = _safe_float(latest.get("PARENTNETPROFITTZ") or latest.get("net_profit_yoy"))

    prior_year_date = ""
    prev_fy_date = ""
    try:
        yr_int = int(latest_date[:4])
        prior_year_date = f"{yr_int - 1}{latest_date[4:]}"
        prev_fy_date = f"{yr_int - 1}-12-31"
    except ValueError:
        pass

    if rev_yoy is None or profit_yoy is None:
        prior_row = by_date.get(prior_year_date)
        if prior_row is not None:
            prev_rev = _row_rev(prior_row)
            prev_profit = _row_np(prior_row)
            if rev_yoy is None and revenue is not None and prev_rev and prev_rev > 0:
                rev_yoy = round(((revenue / prev_rev) - 1.0) * 100.0, 2)
            if (
                profit_yoy is None
                and net_profit is not None
                and prev_profit
                and abs(prev_profit) > 0
            ):
                profit_yoy = round(((net_profit - prev_profit) / abs(prev_profit)) * 100.0, 2)

    # Exact TTM revenue for keyless PS(TTM) fallback
    revenue_ttm: float | None = None
    if latest_date.endswith("-12-31") and revenue and revenue > 0:
        revenue_ttm = revenue
    elif revenue is not None and prev_fy_date and prior_year_date:
        prev_fy_rev = _row_rev(by_date.get(prev_fy_date))
        prev_ytd_rev = _row_rev(by_date.get(prior_year_date))
        if prev_fy_rev is not None and prev_ytd_rev is not None:
            candidate = revenue + prev_fy_rev - prev_ytd_rev
            if candidate > 0:
                revenue_ttm = candidate

    return {
        "report_date": latest_date,
        "revenue": revenue,
        "revenue_ttm": revenue_ttm,
        "net_profit": net_profit,
        "revenue_yoy_pct": rev_yoy,
        "net_profit_yoy_pct": profit_yoy,
        "gross_margin_pct": round(gross_margin, 2) if gross_margin is not None else None,
        "net_margin_pct": round(net_margin, 2) if net_margin is not None else None,
        "roe_pct": round(roe, 2) if roe is not None else None,
        "bps": _safe_float(latest.get("BPS") or latest.get("bps")),
        "ocf_per_share": _safe_float(latest.get("MGJYXJJE") or latest.get("ocf_per_share")),
    }


def _extract_cn_indicators_supplement(
    rows: list[dict[str, Any]],
    *,
    cutoff_date: str,
) -> dict[str, Any]:
    """Extract debt_to_asset_pct, BPS, OCF per share / OCF, and margin backups from `indicators`."""
    dated: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        d = _extract_date_str(row) or ""
        if d and d > cutoff_date:
            continue
        dated.append((d, row))
    if not dated:
        return {}
    dated.sort(key=lambda item: item[0], reverse=True)
    _, latest = dated[0]

    def _pick_pct(*keys: str) -> float | None:
        for k in keys:
            raw = latest.get(k)
            val = _parse_cn_number(raw, scale_units=False)
            if val is not None:
                return round(val, 2)
        return None

    debt_to_asset = _pick_pct("资产负债率", "debt_to_assets", "debt_to_asset_pct")
    if debt_to_asset is None:
        total_assets = _parse_cn_number(latest.get("total_assets"), scale_units=True)
        equity = _parse_cn_number(latest.get("equity"), scale_units=True)
        if total_assets and total_assets > 0 and equity is not None:
            debt_to_asset = round((1.0 - (equity / total_assets)) * 100.0, 2)

    bps = None
    for k in ("每股净资产", "bps", "BPS"):
        val = _parse_cn_number(latest.get(k), scale_units=False)
        if val is not None and val > 0:
            bps = val
            break

    ocf_per_share = None
    for k in ("每股经营现金流", "ocf_per_share", "ocfps"):
        val = _parse_cn_number(latest.get(k), scale_units=False)
        if val is not None:
            ocf_per_share = val
            break

    ocf_raw = None
    for k in ("operating_cash_flow", "ocf", "NET_CASH_FLOWS_OPER_ACT"):
        val = _parse_cn_number(latest.get(k), scale_units=True)
        if val is not None:
            ocf_raw = val
            break

    gross_margin = _pick_pct("销售毛利率", "gross_profit_margin", "grossprofit_margin")
    net_margin = _pick_pct("销售净利率", "net_profit_margin", "netprofit_margin")
    roe = _pick_pct("净资产收益率", "roe")

    return {
        "debt_to_asset_pct": debt_to_asset,
        "bps": bps,
        "ocf_per_share": ocf_per_share,
        "ocf_raw": ocf_raw,
        "gross_margin_pct": gross_margin,
        "net_margin_pct": net_margin,
        "roe_pct": roe,
    }


def _extract_cn_profitability_supplement(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Extract gross margin, EPS TTM, and total share count from baostock profitability rows."""
    if not rows:
        return {}
    row = rows[0]
    gp = _safe_float(row.get("gpMargin"))
    np_m = _safe_float(row.get("npMargin"))
    roe = _safe_float(row.get("roeAvg"))
    eps_ttm = _safe_float(row.get("epsTTM"))
    total_share = _safe_float(row.get("totalShare"))

    def _ratio_to_pct(val: float | None) -> float | None:
        if val is None:
            return None
        return round(val * 100.0, 2) if abs(val) <= 2.5 else round(val, 2)

    return {
        "gross_margin_pct": _ratio_to_pct(gp),
        "net_margin_pct": _ratio_to_pct(np_m),
        "roe_pct": _ratio_to_pct(roe),
        "eps_ttm": eps_ttm,
        "total_share": total_share,
    }


def _extract_cn_cashflow_supplement(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Extract OCF/Net Profit ratio (`CFOToNP`) from baostock cash_flow rows."""
    if not rows:
        return {}
    row = rows[0]
    cfo_to_np = _safe_float(row.get("CFOToNP") or row.get("cfo_to_np"))
    return {
        "ocf_to_net_profit": round(cfo_to_np, 2) if cfo_to_np is not None else None,
    }


def _extract_overseas_financials(
    rows: list[dict[str, Any]],
    *,
    cutoff_date: str,
) -> dict[str, Any]:
    """Extract best-effort overseas financial ratios/highlights without fabricating unavailable values."""
    dated: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        d = _extract_date_str(row) or ""
        if d and d > cutoff_date:
            continue
        dated.append((d, row))
    if not dated:
        return {}
    dated.sort(key=lambda item: item[0], reverse=True)
    latest_date, latest = dated[0]

    def _pick(*keys: str) -> float | None:
        for k in keys:
            val = _safe_float(latest.get(k))
            if val is not None:
                return val
        return None

    def _pct(val: float | None) -> float | None:
        if val is None:
            return None
        if abs(val) <= 1.5:
            return round(val * 100.0, 2)
        return round(val, 2)

    return {
        "report_date": latest_date or None,
        "revenue": _pick("revenue", "total_revenue", "totalRevenue"),
        "net_profit": _pick("net_income", "netIncome", "net_profit"),
        "revenue_yoy_pct": _pct(_pick("revenue_growth", "revenueGrowth", "revenue_yoy")),
        "net_profit_yoy_pct": _pct(_pick("net_income_growth", "netIncomeGrowth", "net_profit_yoy")),
        "gross_margin_pct": _pct(
            _pick("gross_margin", "grossProfitMargin", "gross_profit_margin", "GROSS_PROFIT_MARGIN")
        ),
        "net_margin_pct": _pct(
            _pick("net_margin", "netProfitMargin", "net_profit_margin", "NET_PROFIT_RATE")
        ),
        "roe_pct": _pct(_pick("roe", "ROE", "returnOnEquity", "return_on_equity")),
        "pe_ttm": _pick("pe_ratio", "priceEarningsRatio", "pe_ttm"),
        "pb": _pick("pb_ratio", "priceToBookRatio", "pb"),
        "ps_ttm": _pick("ps_ratio", "priceToSalesRatio", "ps_ttm"),
        "bps": _pick("bps", "BPS", "bookValuePerShare"),
        "debt_to_asset_pct": _pct(_pick("DEBT_TO_ASSETS", "debt_to_assets", "debtToAssets")),
        # Strictly true dividend yield only — NEVER proxy with DIV_PAYOUT_RATIO
        "dividend_yield_pct": _pct(
            _pick("dividend_yield_pct", "dividend_yield", "dividendYield", "dv_ttm")
        ),
    }


def _extract_overseas_cashflow(
    rows: list[dict[str, Any]],
    *,
    cutoff_date: str,
) -> dict[str, Any]:
    dated: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        d = _extract_date_str(row) or ""
        if d and d > cutoff_date:
            continue
        dated.append((d, row))
    if not dated:
        return {}
    dated.sort(key=lambda item: item[0], reverse=True)
    _, latest = dated[0]
    ocf = _safe_float(
        latest.get("NET_CASH_FLOWS_OPER_ACT")
        or latest.get("operating_cash_flow")
        or latest.get("operatingCashFlow")
    )
    np_cs = _safe_float(latest.get("NET_PROFIT_CS") or latest.get("net_income"))
    ocf_to_np = (
        round(ocf / np_cs, 2) if (ocf is not None and np_cs is not None and np_cs > 0) else None
    )
    return {
        "ocf_raw": ocf,
        "ocf_to_net_profit": ocf_to_np,
    }


def _extract_fund_profile(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Parse Eastmoney `get_fund_detail(dataset='profile')` field/value rows cleanly."""
    kv: dict[str, str] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        if "field" in row:
            field_name = str(row.get("field") or "").strip()
            val = row.get("value")
            if field_name and val is not None and str(val).strip():
                kv[field_name] = str(val).strip()
        else:
            for k, v in row.items():
                if v is not None and str(v).strip():
                    kv[str(k).strip()] = str(v).strip()

    def _clean_text(*keys: str) -> str | None:
        for k in keys:
            raw = kv.get(k)
            if not raw:
                continue
            txt = raw.strip()
            if txt in {"--", "---", "无", "暂无", "None", "null"}:
                continue
            return txt
        return None

    aum_yi = _parse_yi_value(kv.get("净资产规模") or kv.get("aum") or kv.get("fund_aum_yi"))
    mgmt_fee = _parse_cn_number(kv.get("管理费率") or kv.get("management_fee_pct"))
    custody_fee = _parse_cn_number(kv.get("托管费率") or kv.get("custody_fee_pct"))
    sales_fee = _parse_cn_number(kv.get("销售服务费率") or kv.get("sales_fee_pct"))

    fee_parts = [f for f in (mgmt_fee, custody_fee, sales_fee) if f is not None]
    total_fee = (
        round(sum(fee_parts), 2) if (mgmt_fee is not None or custody_fee is not None) else None
    )

    return {
        "fund_aum_yi": aum_yi,
        "management_fee_pct": round(mgmt_fee, 2) if mgmt_fee is not None else None,
        "custody_fee_pct": round(custody_fee, 2) if custody_fee is not None else None,
        "total_fee_pct": total_fee,
        "tracking_target": _clean_text("跟踪标的", "tracking_target"),
        "fund_benchmark": _clean_text("业绩比较基准", "fund_benchmark"),
        "fund_manager": _clean_text("基金经理人", "基金经理", "fund_manager"),
    }


def _extract_consensus_expect(
    rows: list[dict[str, Any]],
    *,
    cutoff_date: str,
    is_historical_pit: bool,
) -> dict[str, Any]:
    """Extract FY1/FY2 consensus EPS & net profit from `get_stock_consensus(view='expect')`."""
    if not rows:
        return {}
    row = rows[0]
    calc_date = _extract_date_str({"date": row.get("calc_date")})
    if is_historical_pit and calc_date and calc_date > cutoff_date:
        return {}

    try:
        cutoff_year = int(cutoff_date[:4])
    except ValueError:
        cutoff_year = date.today().year

    def _clean_year_map(raw: Any) -> dict[int, float]:
        out: dict[int, float] = {}
        if not isinstance(raw, dict):
            return out
        for k, v in raw.items():
            num = _safe_float(v)
            if num is None:
                continue
            m = re.search(r"(20\d{2})", str(k))
            if not m:
                continue
            out[int(m.group(1))] = num
        return out

    eps_map = _clean_year_map(row.get("eps_consensus"))
    profit_map = _clean_year_map(row.get("profit_consensus"))

    eps_years = sorted(y for y in eps_map if y >= cutoff_year)
    profit_years = sorted(y for y in profit_map if y >= cutoff_year)
    fy1 = eps_years[0] if eps_years else (profit_years[0] if profit_years else None)
    if fy1 is None:
        return {}
    fy2 = fy1 + 1

    return {
        "fy1": fy1,
        "eps_fy1": eps_map.get(fy1),
        "eps_fy2": eps_map.get(fy2),
        "profit_fy1": profit_map.get(fy1),
        "profit_fy2": profit_map.get(fy2),
        "consensus_price": _safe_float(row.get("price")),
        "calc_date": calc_date,
    }


def _build_compare_chart_spec(
    *,
    assets: list[dict[str, Any]],
    aligned_dates: list[str],
    sample_idxs: list[int],
    nav_by_symbol: dict[str, list[float]],
    base_symbol: str | None,
    benchmark: dict[str, Any] | None,
    window_label: str,
    alignment_mode: str,
    sources_label: str,
) -> dict[str, Any] | None:
    """Build RWB v2 multi-view InteractiveChartSpec (normalized NAV + optional benchmark, return/drawdown, relative strength)."""
    chart_assets = [
        a for a in assets if a["symbol"] in nav_by_symbol and nav_by_symbol[a["symbol"]]
    ]
    if not chart_assets or len(aligned_dates) < 2:
        return None

    sampled_dates = [aligned_dates[i] for i in sample_idxs]

    nav_series_specs: list[dict[str, Any]] = []
    bar_categories: list[str] = []
    bar_returns: list[float | None] = []
    bar_drawdowns: list[float | None] = []

    for asset in chart_assets:
        sym = asset["symbol"]
        label = asset["name"] if asset["name"] != sym else sym
        nav_vals = nav_by_symbol[sym]
        sampled_vals = [nav_vals[i] for i in sample_idxs]
        ret = asset.get("period_return_pct")
        badge = f"{ret:+.1f}%" if isinstance(ret, (int, float)) else None
        spec_item: dict[str, Any] = {
            "name": label,
            "data": sampled_vals,
        }
        if badge:
            spec_item["badge"] = badge
        nav_series_specs.append(spec_item)
        bar_categories.append(label)
        bar_returns.append(asset.get("period_return_pct"))
        bar_drawdowns.append(asset.get("max_drawdown_pct"))

    if benchmark is not None and isinstance(benchmark.get("normalized_series"), list):
        bm_ret = benchmark.get("total_return_pct")
        bm_item: dict[str, Any] = {
            "name": f"{benchmark['name']} (基准)",
            "data": list(benchmark["normalized_series"]),
            "is_benchmark": True,
            "style": "dashed",
        }
        if isinstance(bm_ret, (int, float)):
            bm_item["badge"] = f"{bm_ret:+.1f}%"
        nav_series_specs.append(bm_item)

    date_span = f"{aligned_dates[0]} 至 {aligned_dates[-1]}"
    align_note = "跨市场日历前值对齐" if alignment_mode == "ffill_union" else "共同交易日精确对齐"
    short_names = " vs ".join(bar_categories[:4]) + (
        f" 等 {len(bar_categories)} 只" if len(bar_categories) > 4 else ""
    )
    bm_note = f" · 叠加基准：{benchmark['name']}" if benchmark is not None else ""
    footnote = f"口径：{window_label}（{date_span}，{align_note}，基期=100{bm_note}）· 来源：{sources_label or 'DataHub'}"

    # View 3: Relative Strength anchored on chosen `base_symbol`
    rs_view: dict[str, Any] | None = None
    if len(chart_assets) >= 2:
        anchor_asset = next(
            (a for a in chart_assets if a["symbol"] == base_symbol),
            chart_assets[0],
        )
        base_sym = anchor_asset["symbol"]
        base_label = anchor_asset["name"] if anchor_asset["name"] != base_sym else base_sym
        base_nav = nav_by_symbol[base_sym]
        peers = [a for a in chart_assets if a["symbol"] != base_sym]
        rs_series: list[dict[str, Any]] = []
        if len(chart_assets) == 2 and peers:
            peer = peers[0]
            peer_sym = peer["symbol"]
            peer_label = peer["name"] if peer["name"] != peer_sym else peer_sym
            peer_nav = nav_by_symbol[peer_sym]
            rs_vals: list[float | None] = [
                (
                    round((base_nav[i] / peer_nav[i]) * 100.0, 2)
                    if (
                        i < len(base_nav)
                        and i < len(peer_nav)
                        and math.isfinite(base_nav[i])
                        and math.isfinite(peer_nav[i])
                        and peer_nav[i] > 0
                    )
                    else None
                )
                for i in sample_idxs
            ]
            last_rs = next((v for v in reversed(rs_vals) if v is not None), None)
            rs_item: dict[str, Any] = {"name": f"{base_label} / {peer_label}", "data": rs_vals}
            if last_rs is not None:
                rs_item["badge"] = f"{last_rs - 100.0:+.1f}%"
            rs_series.append(rs_item)
            rs_subtitle = (
                f"{base_label} 相对 {peer_label} 强弱比值（基期=100，>100 代表 {base_label} 跑赢）"
            )
        else:
            for peer in peers:
                peer_sym = peer["symbol"]
                peer_label = peer["name"] if peer["name"] != peer_sym else peer_sym
                peer_nav = nav_by_symbol[peer_sym]
                rs_vals = [
                    (
                        round((peer_nav[i] / base_nav[i]) * 100.0, 2)
                        if (
                            i < len(peer_nav)
                            and i < len(base_nav)
                            and math.isfinite(peer_nav[i])
                            and math.isfinite(base_nav[i])
                            and base_nav[i] > 0
                        )
                        else None
                    )
                    for i in sample_idxs
                ]
                last_rs = next((v for v in reversed(rs_vals) if v is not None), None)
                rs_item = {"name": f"{peer_label} / {base_label}", "data": rs_vals}
                if last_rs is not None:
                    rs_item["badge"] = f"{last_rs - 100.0:+.1f}%"
                rs_series.append(rs_item)
            rs_subtitle = (
                f"各标的相对 {base_label} 强弱比值（基期=100，>100 代表跑赢 {base_label}）"
            )
        if rs_series:
            rs_view = {
                "id": "relative_strength",
                "label": "相对强弱",
                "type": "line",
                "subtitle": rs_subtitle,
                "x_axis": {"categories": sampled_dates},
                "y_axis": {"label": "相对比值", "unit": ""},
                "series": rs_series,
                "reference_lines": [{"value": 100, "label": "基期 100", "style": "dashed"}],
            }

    views: list[dict[str, Any]] = [
        {
            "id": "nav",
            "label": "归一化走势",
            "type": "line",
            "subtitle": f"{window_label}（{date_span}）· 基期=100{bm_note}",
            "x_axis": {"categories": sampled_dates},
            "y_axis": {"label": "净值指数", "unit": ""},
            "series": nav_series_specs,
            "reference_lines": [{"value": 100, "label": "基期 100", "style": "dashed"}],
        },
        {
            "id": "return_drawdown",
            "label": "收益与回撤",
            "type": "bar",
            "subtitle": f"{window_label} 区间涨跌幅 vs 最大回撤（%）",
            "show_data_labels": True,
            "x_axis": {"categories": bar_categories},
            "y_axis": {"label": "幅度", "unit": "%"},
            "series": [
                {"name": "区间涨跌幅", "data": bar_returns, "unit": "%"},
                {"name": "最大回撤", "data": bar_drawdowns, "unit": "%"},
            ],
            "reference_lines": [{"value": 0, "label": "0%", "style": "dashed"}],
        },
    ]
    if rs_view is not None:
        views.append(rs_view)

    return {
        "version": 2,
        "type": "line",
        "title": f"{short_names} 相对走势对比",
        "subtitle": f"{window_label} · {date_span} · 基期=100{bm_note}",
        "default_view": "nav",
        "x_axis": {"categories": sampled_dates},
        "y_axis": {"label": "净值指数", "unit": ""},
        "series": nav_series_specs,
        "reference_lines": [{"value": 100, "label": "基期 100", "style": "dashed"}],
        "views": views,
        "footnote": footnote,
    }


def _build_metric_rows(
    assets: list[dict[str, Any]],
    *,
    dimensions: list[str],
    compare_profile: str,
    has_benchmark: bool = False,
) -> list[dict[str, Any]]:
    """Build asset-class-adaptive grouped comparison matrix rows with best-in-row direction."""
    has_stock = any(a.get("asset_class") == "stock" for a in assets)
    has_fund = any(a.get("asset_class") in {"etf", "fund"} for a in assets)
    has_liquidity = any(
        _safe_float(a.get("avg_daily_amount_yi")) is not None
        or _safe_float(a.get("period_turnover_pct")) is not None
        for a in assets
    )
    market_group_label = (
        "行情与波动" if (compare_profile == "commodity" and not has_liquidity) else "行情与流动性"
    )

    # (group, group_label, dimension, key, label, format, unit, better, omit_if_empty, scope)
    # scope: 'all' | 'stock' | 'fund' | 'benchmark'
    all_specs: list[tuple[str, str, str, str, str, str, str, str | None, bool, str]] = [
        # Group 1: Market & Liquidity
        (
            "market_liquidity",
            market_group_label,
            "performance",
            "period_return_pct",
            "区间涨跌幅",
            "signed_pct",
            "%",
            "high",
            False,
            "all",
        ),
        (
            "market_liquidity",
            market_group_label,
            "performance",
            "change_pct",
            "最新涨跌幅",
            "signed_pct",
            "%",
            "high",
            False,
            "all",
        ),
        (
            "market_liquidity",
            market_group_label,
            "performance",
            "avg_daily_amount_yi",
            "日均成交额",
            "number_yi",
            "亿",
            "high",
            True,
            "all",
        ),
        (
            "market_liquidity",
            market_group_label,
            "performance",
            "period_turnover_pct",
            "区间日均换手率",
            "pct",
            "%",
            None,
            True,
            "all",
        ),
        (
            "market_liquidity",
            market_group_label,
            "performance",
            "net_inflow_yi",
            "近20日主力净流入",
            "signed_yi",
            "亿",
            "high",
            True,
            "stock",
        ),
        (
            "market_liquidity",
            market_group_label,
            "performance",
            "margin_balance_yi",
            "融资余额",
            "number_yi",
            "亿",
            None,
            True,
            "stock",
        ),
        # Group 2: Risk & Sharpe
        (
            "risk",
            "风险与夏普",
            "risk",
            "max_drawdown_pct",
            "区间最大回撤",
            "signed_pct",
            "%",
            "high",
            False,
            "all",
        ),
        (
            "risk",
            "风险与夏普",
            "risk",
            "annualized_vol_pct",
            "年化波动率",
            "pct",
            "%",
            "low",
            False,
            "all",
        ),
        (
            "risk",
            "风险与夏普",
            "risk",
            "sharpe_ratio",
            "年化夏普 (Rf=2%)",
            "ratio",
            "",
            "high",
            True,
            "all",
        ),
        (
            "risk",
            "风险与夏普",
            "risk",
            "calmar_ratio",
            "卡玛比率",
            "ratio",
            "x",
            "high",
            True,
            "all",
        ),
        (
            "risk",
            "风险与夏普",
            "risk",
            "return_drawdown_ratio",
            "收益/回撤比",
            "ratio",
            "x",
            "high",
            False,
            "all",
        ),
        (
            "risk",
            "风险与夏普",
            "risk",
            "win_rate_pct",
            "日上涨胜率",
            "pct",
            "%",
            "high",
            True,
            "all",
        ),
        (
            "risk",
            "风险与夏普",
            "risk",
            "corr_vs_base",
            "与基准相关性",
            "corr",
            "",
            None,
            True,
            "all",
        ),
        (
            "risk",
            "风险与夏普",
            "risk",
            "excess_return_pct",
            "超额收益 (vs 基准)",
            "signed_pct",
            "%",
            "high",
            False,
            "benchmark",
        ),
        (
            "risk",
            "风险与夏普",
            "risk",
            "beta",
            "Beta (vs 基准)",
            "ratio",
            "",
            None,
            False,
            "benchmark",
        ),
        (
            "risk",
            "风险与夏普",
            "risk",
            "information_ratio",
            "信息比率 (IR)",
            "ratio",
            "",
            "high",
            False,
            "benchmark",
        ),
        # Group 3: Valuation & Forward Consensus (stocks only)
        (
            "valuation",
            "估值与预期",
            "valuation",
            "market_cap_yi",
            "总市值",
            "number_yi",
            "亿",
            None,
            True,
            "stock",
        ),
        (
            "valuation",
            "估值与预期",
            "valuation",
            "pe_ttm",
            "PE (TTM)",
            "ratio",
            "x",
            "low",
            True,
            "stock",
        ),
        (
            "valuation",
            "估值与预期",
            "valuation",
            "pb",
            "PB",
            "ratio",
            "x",
            "low",
            True,
            "stock",
        ),
        (
            "valuation",
            "估值与预期",
            "valuation",
            "ps_ttm",
            "PS (TTM)",
            "ratio",
            "x",
            "low",
            True,
            "stock",
        ),
        (
            "valuation",
            "估值与预期",
            "valuation",
            "dividend_yield_pct",
            "股息率",
            "pct",
            "%",
            "high",
            True,
            "stock",
        ),
        (
            "valuation",
            "估值与预期",
            "valuation",
            "forward_pe",
            "远期 PE (一致预期)",
            "ratio",
            "x",
            "low",
            True,
            "stock",
        ),
        (
            "valuation",
            "估值与预期",
            "valuation",
            "consensus_growth_pct",
            "一致预期增速",
            "signed_pct",
            "%",
            "high",
            True,
            "stock",
        ),
        (
            "valuation",
            "估值与预期",
            "valuation",
            "peg",
            "PEG",
            "ratio",
            "x",
            "low",
            True,
            "stock",
        ),
        # Group 4: Profitability & Cashflow Quality (stocks only)
        (
            "quality",
            "盈利与现金流质量",
            "profitability",
            "revenue_yi",
            "最新营收",
            "number_yi",
            "亿",
            "high",
            False,
            "stock",
        ),
        (
            "quality",
            "盈利与现金流质量",
            "profitability",
            "revenue_yoy_pct",
            "营收同比",
            "signed_pct",
            "%",
            "high",
            False,
            "stock",
        ),
        (
            "quality",
            "盈利与现金流质量",
            "profitability",
            "net_profit_yi",
            "归母净利润",
            "number_yi",
            "亿",
            "high",
            False,
            "stock",
        ),
        (
            "quality",
            "盈利与现金流质量",
            "profitability",
            "net_profit_yoy_pct",
            "净利同比",
            "signed_pct",
            "%",
            "high",
            False,
            "stock",
        ),
        (
            "quality",
            "盈利与现金流质量",
            "profitability",
            "gross_margin_pct",
            "毛利率",
            "pct",
            "%",
            "high",
            True,
            "stock",
        ),
        (
            "quality",
            "盈利与现金流质量",
            "profitability",
            "net_margin_pct",
            "净利率",
            "pct",
            "%",
            "high",
            True,
            "stock",
        ),
        (
            "quality",
            "盈利与现金流质量",
            "profitability",
            "roe_pct",
            "ROE",
            "pct",
            "%",
            "high",
            True,
            "stock",
        ),
        (
            "quality",
            "盈利与现金流质量",
            "profitability",
            "ocf_yi",
            "经营现金流",
            "number_yi",
            "亿",
            "high",
            True,
            "stock",
        ),
        (
            "quality",
            "盈利与现金流质量",
            "profitability",
            "ocf_to_net_profit",
            "收现比 (OCF/净利)",
            "ratio",
            "x",
            "high",
            True,
            "stock",
        ),
        (
            "quality",
            "盈利与现金流质量",
            "profitability",
            "debt_to_asset_pct",
            "资产负债率",
            "pct",
            "%",
            "low",
            True,
            "stock",
        ),
        # Group 5: Fund / ETF Profile (etf/fund only)
        (
            "fund_profile",
            "基金概况",
            "valuation",
            "fund_aum_yi",
            "基金规模",
            "number_yi",
            "亿",
            "high",
            True,
            "fund",
        ),
        (
            "fund_profile",
            "基金概况",
            "valuation",
            "total_fee_pct",
            "综合费率",
            "pct",
            "%",
            "low",
            True,
            "fund",
        ),
        (
            "fund_profile",
            "基金概况",
            "valuation",
            "management_fee_pct",
            "管理费率",
            "pct",
            "%",
            "low",
            True,
            "fund",
        ),
        (
            "fund_profile",
            "基金概况",
            "valuation",
            "tracking_target",
            "跟踪标的",
            "text",
            "",
            None,
            True,
            "fund",
        ),
        (
            "fund_profile",
            "基金概况",
            "valuation",
            "fund_manager",
            "基金经理",
            "text",
            "",
            None,
            True,
            "fund",
        ),
    ]

    active_dims = set(dimensions)
    rows: list[dict[str, Any]] = []
    positive_only_low_keys = {"pe_ttm", "pb", "ps_ttm", "forward_pe", "peg"}

    for group, group_label, dim, key, label, fmt, unit, better, omit_if_empty, scope in all_specs:
        if dim not in active_dims:
            continue
        if scope == "stock" and not has_stock:
            continue
        if scope == "fund" and not has_fund:
            continue
        if scope == "benchmark" and not has_benchmark:
            continue

        values: dict[str, float | str | None] = {}
        numeric_pairs: list[tuple[str, float]] = []
        has_any_text = False
        for asset in assets:
            sym = asset["symbol"]
            raw_v = asset.get(key)
            if fmt == "text":
                txt = str(raw_v).strip() if isinstance(raw_v, str) and raw_v.strip() else None
                values[sym] = txt
                if txt is not None:
                    has_any_text = True
            else:
                val = _safe_float(raw_v)
                values[sym] = val
                if val is not None:
                    if key in positive_only_low_keys and val <= 0:
                        continue
                    numeric_pairs.append((sym, val))

        if omit_if_empty:
            if fmt == "text" and not has_any_text:
                continue
            if fmt != "text" and not numeric_pairs:
                continue

        best_symbols: list[str] = []
        if fmt != "text" and better and len(numeric_pairs) >= 2:
            target_val = (
                max(v for _, v in numeric_pairs)
                if better == "high"
                else min(v for _, v in numeric_pairs)
            )
            candidates = [sym for sym, v in numeric_pairs if abs(v - target_val) <= 1e-6]
            if 0 < len(candidates) < len(numeric_pairs):
                best_symbols = candidates

        rows.append(
            {
                "key": key,
                "group": group,
                "group_label": group_label,
                "dimension": dim,
                "label": label,
                "format": fmt,
                "unit": unit,
                "better": better,
                "values": values,
                "best_symbols": best_symbols,
            }
        )
    return rows


def _fmt_metric_cell(val: float | str | None, fmt: str, unit: str) -> str:
    if val is None:
        return "--"
    if fmt == "text":
        return str(val)
    if not isinstance(val, (int, float)):
        return str(val)
    if fmt == "signed_pct":
        return f"{val:+.2f}%"
    if fmt == "signed_yi":
        return f"{val:+.2f}{unit}"
    if fmt == "pct":
        return f"{val:.2f}%"
    if fmt == "ratio":
        return f"{val:.2f}{unit}"
    if fmt == "number_yi":
        return f"{val:.2f}{unit}"
    if fmt == "corr":
        return f"{val:.2f}"
    return f"{val:.2f}{unit}"


def format_compare_bundle_for_prompt(bundle: dict[str, Any]) -> str:
    """Format the verified V2 pre-fetched comparison bundle into a concise grounded prompt block."""
    assets = bundle.get("assets") or []
    metrics = bundle.get("metrics") or []
    if not assets:
        return ""
    dr = bundle.get("date_range") or {}
    profile = str(bundle.get("compare_profile") or "stock")
    asset_labels = ", ".join(
        f"{a['name']}({a['symbol']}, {a.get('asset_class') or a.get('asset_type') or 'stock'}, {a.get('currency') or 'CNY'})"
        for a in assets
    )
    lines = [
        "【工作台已并行预取的同口径对比实证数据包 V2（已直接渲染于前端对比看板与活图）】",
        f"- 对比模式：{profile} · 统计窗口：{bundle.get('window_label') or bundle.get('window')}（{dr.get('start') or '--'} 至 {dr.get('end') or '--'}，共 {dr.get('trading_days') or 0} 个对齐交易日）",
        f"- 覆盖标的：{asset_labels}",
    ]
    if bundle.get("base_symbol"):
        lines.append(f"- 相对强弱与相关性锚定标的：`{bundle['base_symbol']}`")
    benchmark = bundle.get("benchmark")
    if isinstance(benchmark, dict) and benchmark.get("symbol"):
        bm_ret = benchmark.get("total_return_pct")
        bm_dd = benchmark.get("max_drawdown_pct")
        ret_txt = f"{bm_ret:+.2f}%" if isinstance(bm_ret, (int, float)) else "--"
        dd_txt = f"{bm_dd:+.2f}%" if isinstance(bm_dd, (int, float)) else "--"
        lines.append(
            f"- 叠加市场基准：{benchmark.get('name')}({benchmark['symbol']}) · 区间收益 {ret_txt} / 最大回撤 {dd_txt}"
        )
    if bundle.get("chart_path"):
        lines.append(
            f"- 已落盘交互活图：`{bundle['chart_path']}`（前端已内置于顶部对比看板，无需重复输出同一张基期=100走势图，亦无需重新拉取相同区间日线 K 线）"
        )
    if bundle.get("bundle_path"):
        lines.append(f"- 完整结构化对比数据：`{bundle['bundle_path']}`")

    # Compact verified markdown table
    header = "| 指标 | " + " | ".join(f"{a['name']}({a['symbol']})" for a in assets) + " |"
    sep = "| --- | " + " | ".join("---:" for _ in assets) + " |"
    lines.append("")
    lines.append(header)
    lines.append(sep)
    price_cells = [
        (
            f"{a['latest_price']:.2f} {a.get('unit') or ''}".strip()
            if isinstance(a.get("latest_price"), (int, float))
            else "--"
        )
        for a in assets
    ]
    lines.append("| 最新价 | " + " | ".join(price_cells) + " |")
    for row in metrics:
        vals = row.get("values") or {}
        cells = [
            _fmt_metric_cell(vals.get(a["symbol"]), row["format"], row.get("unit", ""))
            for a in assets
        ]
        lines.append(f"| {row['label']} | " + " | ".join(cells) + " |")

    annual_returns = bundle.get("annual_returns") or []
    if len(annual_returns) >= 2:
        lines.append("")
        lines.append("【分年度收益概览】")
        for yr_row in annual_returns:
            vals = yr_row.get("values") or {}
            parts = [
                f"{a['name']} {_fmt_metric_cell(vals.get(a['symbol']), 'signed_pct', '%')}"
                for a in assets
            ]
            lines.append(f"- {yr_row['year']}年：{' | '.join(parts)}")

    corr_mat = bundle.get("correlation_matrix")
    if isinstance(corr_mat, dict) and isinstance(corr_mat.get("symbols"), list):
        syms = corr_mat["symbols"]
        mat = corr_mat.get("matrix") or []
        if len(syms) >= 3 and len(mat) == len(syms):
            pairs: list[str] = []
            for i in range(len(syms)):
                for j in range(i + 1, len(syms)):
                    c = mat[i][j] if j < len(mat[i]) else None
                    if isinstance(c, (int, float)):
                        pairs.append(f"{syms[i]}↔{syms[j]}={c:.2f}")
            if pairs:
                lines.append("")
                lines.append(f"- 日收益相关性矩阵：{'；'.join(pairs[:15])}")

    gaps = bundle.get("gaps") or []
    if gaps:
        lines.append("")
        lines.append(f"- 预取数据缺口（请按需补查或如实标注，严禁编造）：{'；'.join(gaps)}")

    lines.extend(
        [
            "",
            "【请基于上述已核验数据直接展开高价值深度对比】",
            "- 不要机械复述或整段粘贴上表，而是精炼引用关键指标聚焦：(1) 走势/分年度与基准超额的核心驱动归因；(2) 风险调整收益（夏普/卡玛/胜率）、流动性与相关性分散价值；(3) 估值预期差与盈利/现金流质量（非股票标的按自身资产类别口径分析，不硬套股票财务指标）；(4) 明确的风险排序与配置结论。",
            "- 若上表中关键指标为 `--`，请主动调用 DataHub 补充对应指标或基于公开披露核验，严禁编造。",
        ]
    )
    return "\n".join(lines)
