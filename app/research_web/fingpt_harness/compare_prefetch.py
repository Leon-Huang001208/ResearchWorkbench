"""Deterministic parallel DataHub prefetcher & quantitative comparator for FinGPT `/compare` Studio."""

from __future__ import annotations

import asyncio
import json
import math
import re
from datetime import date, timedelta
from typing import Any
from uuid import uuid4

from core.observability import get_logger

from ..datahub.contract_policy import (
    ContractViolationError,
    prepare_business_tool_arguments,
    validate_business_tool_arguments,
)
from ..store import StoreError
from .mentions import _FALLBACK_TICKERS
from .workspace import SessionWorkspace

log = get_logger(__name__)

COMPARE_WINDOWS: dict[str, tuple[int, str]] = {
    "1m": (31, "近1月"),
    "3m": (92, "近3月"),
    "6m": (183, "近6月"),
    "ytd": (0, "今年以来"),
    "1y": (366, "近1年"),
    "3y": (1096, "近3年"),
    "5y": (1827, "近5年"),
    "custom": (0, "自定义区间"),
}
DEFAULT_COMPARE_WINDOW = "1y"

COMPARE_DIMENSIONS: tuple[str, ...] = ("performance", "profitability", "valuation", "risk")
MAX_COMPARE_ASSETS = 6
_PER_CALL_TIMEOUT_SECONDS = 12.0
_MAX_CHART_POINTS = 900

_TICKER_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9])("
    r"[0-9]{6}\.(?:SH|SZ|BJ)"
    r"|[0-9]{4,5}\.HK"
    r"|[A-Z]{1,6}(?:\.[A-Z]{1,2})?\.US"
    r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_CN_INDEX_RE = re.compile(
    r"^(?:000[0-9]{3}\.SH|93[0-9]{4}\.SH|399[0-9]{3}\.SZ|899[0-9]{3}\.BJ)$",
    re.IGNORECASE,
)
_CN_ETF_RE = re.compile(r"^(?:5[168][0-9]{4}\.SH|159[0-9]{3}\.SZ)$", re.IGNORECASE)


def _parse_iso_date_str(raw: Any) -> str | None:
    if isinstance(raw, date):
        return raw.isoformat()
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return None


def _format_custom_window_label(start_str: str | None, end_str: str | None) -> str:
    if start_str and end_str:
        if start_str[:4] == end_str[:4]:
            return f"{start_str} ~ {end_str[5:]}"
        return f"{start_str[2:]} ~ {end_str[2:]}"
    if start_str:
        return f"{start_str} 至今"
    return COMPARE_WINDOWS["custom"][1]


def normalize_compare_options(raw: Any) -> dict[str, Any]:
    """Validate and normalize user-provided `/compare` timeframe and dimension options."""
    if not isinstance(raw, dict):
        return {
            "window": DEFAULT_COMPARE_WINDOW,
            "window_label": COMPARE_WINDOWS[DEFAULT_COMPARE_WINDOW][1],
            "dimensions": list(COMPARE_DIMENSIONS),
            "start_date": None,
            "end_date": None,
        }
    window_raw = str(raw.get("window") or DEFAULT_COMPARE_WINDOW).strip().lower()
    start_str = _parse_iso_date_str(raw.get("start_date"))
    end_str = _parse_iso_date_str(raw.get("end_date"))
    if start_str:
        window = "custom"
    elif window_raw in COMPARE_WINDOWS and window_raw != "custom":
        window = window_raw
    else:
        window = DEFAULT_COMPARE_WINDOW
    dims_raw = raw.get("dimensions")
    dims: list[str] = []
    if isinstance(dims_raw, list):
        for item in dims_raw:
            key = str(item or "").strip().lower()
            if key in COMPARE_DIMENSIONS and key not in dims:
                dims.append(key)
    if not dims:
        dims = list(COMPARE_DIMENSIONS)
    window_label = (
        _format_custom_window_label(start_str, end_str)
        if window == "custom"
        else COMPARE_WINDOWS[window][1]
    )
    return {
        "window": window,
        "window_label": window_label,
        "dimensions": dims,
        "start_date": start_str if window == "custom" else None,
        "end_date": end_str if window == "custom" else None,
    }


def _infer_market_and_type(symbol: str, market: str = "", asset_type: str = "") -> tuple[str, str]:
    sym = symbol.upper()
    m = market.upper().strip()
    t = asset_type.lower().strip()
    if not m:
        if sym.endswith((".SH", ".SZ", ".BJ")):
            m = "CN"
        elif sym.endswith(".HK"):
            m = "HK"
        elif sym.endswith(".US"):
            m = "US"
        else:
            m = "CN"
    if not t:
        if _CN_INDEX_RE.match(sym):
            t = "index"
        elif _CN_ETF_RE.match(sym):
            t = "etf"
        else:
            t = "stock"
    return m, t


def _lookup_fallback_by_symbol(symbol: str) -> dict[str, Any] | None:
    upper = symbol.upper()
    for entry in _FALLBACK_TICKERS:
        if str(entry.get("symbol") or "").upper() == upper:
            return entry
    return None


def resolve_compare_targets(
    referenced_tickers: list[dict[str, Any]] | None,
    prompt: str,
    *,
    max_assets: int = MAX_COMPARE_ASSETS,
) -> list[dict[str, Any]]:
    """Resolve 2–6 structured comparison targets from `@` ticker anchors and explicit prompt mentions."""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add(symbol: str, *, name: str = "", market: str = "", asset_type: str = "") -> None:
        sym = str(symbol or "").strip().upper()
        if not sym or sym in seen or len(out) >= max_assets:
            return
        seen.add(sym)
        fb = _lookup_fallback_by_symbol(sym)
        resolved_name = name.strip() or (str(fb.get("name") or "") if fb else "")
        resolved_market, resolved_type = _infer_market_and_type(
            sym,
            market or (str(fb.get("market") or "") if fb else ""),
            asset_type or (str(fb.get("asset_type") or "") if fb else ""),
        )
        out.append(
            {
                "symbol": sym,
                "name": resolved_name or sym,
                "market": resolved_market,
                "asset_type": resolved_type,
            }
        )

    for item in referenced_tickers or []:
        if not isinstance(item, dict):
            continue
        _add(
            str(item.get("symbol") or ""),
            name=str(item.get("name") or ""),
            market=str(item.get("market") or ""),
            asset_type=str(item.get("asset_type") or ""),
        )

    text = str(prompt or "")
    if len(out) < max_assets and text:
        for match in _TICKER_TOKEN_RE.finditer(text):
            _add(match.group(1))
            if len(out) >= max_assets:
                break

    if len(out) < 2 and text:
        hits: list[tuple[int, dict[str, Any]]] = []
        for entry in _FALLBACK_TICKERS:
            name = str(entry.get("name") or "").strip()
            sym = str(entry.get("symbol") or "").upper()
            if not name or len(name) < 2 or sym in seen:
                continue
            pos = text.find(name)
            if pos >= 0:
                hits.append((pos, entry))
        hits.sort(key=lambda pair: pair[0])
        for _, entry in hits:
            _add(
                str(entry.get("symbol") or ""),
                name=str(entry.get("name") or ""),
                market=str(entry.get("market") or ""),
                asset_type=str(entry.get("asset_type") or ""),
            )
            if len(out) >= max_assets:
                break

    return out


def _safe_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _extract_date_str(row: dict[str, Any]) -> str | None:
    for key in ("date", "trade_date", "REPORTDATE", "report_date", "datetime", "as_of"):
        val = row.get(key)
        if not val:
            continue
        s = str(val).strip()
        if len(s) >= 10 and s[4] == "-" and s[7] == "-":
            return s[:10]
        if len(s) == 8 and s.isdigit():
            return f"{s[:4]}-{s[4:6]}-{s[6:8]}"
    return None


def _extract_price(row: dict[str, Any]) -> float | None:
    for key in ("close", "unit_nav", "cumulative_nav", "nav", "price", "adj_close"):
        val = _safe_float(row.get(key))
        if val is not None and val > 0:
            return val
    return None


def _normalize_symbol_key(raw: Any) -> str:
    s = str(raw or "").strip().upper()
    if "." in s:
        return s
    if len(s) == 6 and s.isdigit():
        if s.startswith(("6", "5", "9")):
            return f"{s}.SH"
        if s.startswith(("0", "1", "2", "3")):
            return f"{s}.SZ"
        if s.startswith(("4", "8")):
            return f"{s}.BJ"
    return s


async def _call_datahub(
    datahub: Any,
    *,
    session_id: str,
    tool_name: str,
    raw_args: dict[str, Any],
    max_rows: int = 1200,
) -> dict[str, Any]:
    """Execute one DataHub business tool with contract normalization and bounded timeout."""
    call_id = f"cmp-{uuid4().hex[:10]}"
    try:
        cleaned, _ = prepare_business_tool_arguments(tool_name, dict(raw_args))
        validate_business_tool_arguments(tool_name, cleaned, call_id=call_id)
    except ContractViolationError as exc:
        log.warning("compare_prefetch_contract_rejected", tool=tool_name, code=exc.code)
        return {"ok": False, "error": exc.message, "rows": [], "provider": ""}
    except (ValueError, TypeError, KeyError) as exc:
        log.warning("compare_prefetch_prepare_failed", tool=tool_name, error=str(exc))
        return {"ok": False, "error": str(exc), "rows": [], "provider": ""}

    try:
        outcome = await asyncio.wait_for(
            datahub.execute_tool(session_id, call_id, tool_name, cleaned),
            timeout=_PER_CALL_TIMEOUT_SECONDS,
        )
    except TimeoutError:
        log.warning("compare_prefetch_timeout", tool=tool_name, args=cleaned)
        return {"ok": False, "error": "请求超时", "rows": [], "provider": ""}
    except (StoreError, OSError, ValueError, TypeError, RuntimeError) as exc:
        log.warning("compare_prefetch_tool_error", tool=tool_name, error=str(exc))
        return {"ok": False, "error": str(exc), "rows": [], "provider": ""}

    if not isinstance(outcome, dict):
        return {"ok": False, "error": "返回结构异常", "rows": [], "provider": ""}

    status_low = str(outcome.get("status") or "").lower()
    err_code = str(outcome.get("error_code") or outcome.get("failure_code") or "")
    if (
        outcome.get("data_success") is False
        or status_low in {"failed", "error", "quiet_hours"}
        or err_code
    ):
        err_text = str(outcome.get("error") or outcome.get("message") or err_code or "数据不可用")
        return {
            "ok": False,
            "error": err_text,
            "rows": [],
            "provider": str(outcome.get("provider") or outcome.get("source") or ""),
        }

    dataset_id = str(outcome.get("dataset_id") or "")
    rows: list[dict[str, Any]] = []
    if dataset_id and callable(getattr(datahub, "rows", None)):
        page_size = min(100, max(1, max_rows))
        offset = 0
        try:
            while len(rows) < max_rows:
                page = datahub.rows(session_id, dataset_id, offset, page_size)
                items = page.get("items") if isinstance(page, dict) else None
                if not isinstance(items, list) or not items:
                    break
                batch = [r for r in items if isinstance(r, dict)]
                rows.extend(batch)
                total_available = page.get("total")
                if len(items) < page_size or (
                    isinstance(total_available, int) and offset + len(items) >= total_available
                ):
                    break
                offset += len(items)
        except (StoreError, OSError, ValueError, TypeError, RuntimeError) as exc:
            log.warning(
                "compare_prefetch_rows_read_failed",
                tool=tool_name,
                dataset_id=dataset_id,
                error=str(exc),
            )
    if not rows and isinstance(outcome.get("sample"), list):
        rows = [r for r in outcome["sample"] if isinstance(r, dict)]

    return {
        "ok": bool(rows),
        "rows": rows,
        "provider": str(outcome.get("provider") or outcome.get("source") or ""),
        "dataset_id": dataset_id,
        "as_of": str(outcome.get("as_of") or ""),
        "error": "" if rows else "未返回数据行",
    }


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
) -> dict[str, Any]:
    """Compute base=100 NAV curve, period return, annualized volatility, max drawdown, and efficiency ratio."""
    if len(dates) < 2 or len(dates) != len(prices) or prices[0] <= 0:
        return {
            "nav_series": [],
            "period_return_pct": None,
            "annualized_vol_pct": None,
            "max_drawdown_pct": None,
            "return_drawdown_ratio": None,
            "last_day_change_pct": None,
        }

    base = prices[0]
    nav_series = [round((p / base) * 100.0, 2) for p in prices]
    period_return_pct = round(((prices[-1] / base) - 1.0) * 100.0, 2)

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

    ann_vol_pct: float | None = None
    if len(daily_returns) >= 2:
        mean_r = sum(daily_returns) / len(daily_returns)
        var_r = sum((r - mean_r) ** 2 for r in daily_returns) / (len(daily_returns) - 1)
        ann_vol_pct = round(math.sqrt(max(0.0, var_r)) * math.sqrt(252.0) * 100.0, 2)

    max_dd_pct = round(max_dd * 100.0, 2)
    ret_dd_ratio: float | None = None
    if max_dd_pct < -0.05:
        ret_dd_ratio = round(period_return_pct / abs(max_dd_pct), 2)

    last_day_change = round(daily_returns[-1] * 100.0, 2) if daily_returns else None
    return {
        "nav_series": nav_series,
        "period_return_pct": period_return_pct,
        "annualized_vol_pct": ann_vol_pct,
        "max_drawdown_pct": max_dd_pct,
        "return_drawdown_ratio": ret_dd_ratio,
        "last_day_change_pct": last_day_change,
    }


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
    # Deduplicate preserving order
    seen: set[int] = set()
    return [i for i in idxs if not (i in seen or seen.add(i))]


def _extract_cn_financials(
    rows: list[dict[str, Any]],
    *,
    cutoff_date: str,
) -> dict[str, Any]:
    """Extract latest PIT-compliant CN financial metrics and deterministic YoY growth from financial_highlights."""
    dated: list[tuple[str, dict[str, Any]]] = []
    for row in rows:
        d = _extract_date_str(row)
        if not d or d > cutoff_date:
            continue
        dated.append((d, row))
    if not dated:
        return {}
    dated.sort(key=lambda item: item[0], reverse=True)
    latest_date, latest = dated[0]

    revenue = _safe_float(
        latest.get("TOTAL_OPERATE_INCOME") or latest.get("revenue") or latest.get("total_revenue")
    )
    net_profit = _safe_float(
        latest.get("PARENT_NETPROFIT") or latest.get("net_profit") or latest.get("net_income")
    )
    roe = _safe_float(latest.get("WEIGHTAVG_ROE") or latest.get("roe"))
    gross_margin = _safe_float(
        latest.get("XSMLL") or latest.get("gross_margin") or latest.get("gross_profit_margin")
    )
    net_margin = _safe_float(latest.get("XSJLL") or latest.get("net_margin"))
    if net_margin is None and revenue and revenue > 0 and net_profit is not None:
        net_margin = round((net_profit / revenue) * 100.0, 2)

    rev_yoy = _safe_float(latest.get("TOTALOPERATEREVETZ") or latest.get("revenue_yoy"))
    profit_yoy = _safe_float(latest.get("PARENTNETPROFITTZ") or latest.get("net_profit_yoy"))

    # Match exact prior-year same reporting period (YYYY-1 + MM-DD) for deterministic YoY
    if rev_yoy is None or profit_yoy is None:
        try:
            prior_year_date = f"{int(latest_date[:4]) - 1}{latest_date[4:]}"
        except ValueError:
            prior_year_date = ""
        prior_row = next((r for d, r in dated if d == prior_year_date), None)
        if prior_row is not None:
            prev_rev = _safe_float(
                prior_row.get("TOTAL_OPERATE_INCOME") or prior_row.get("revenue")
            )
            prev_profit = _safe_float(
                prior_row.get("PARENT_NETPROFIT") or prior_row.get("net_profit")
            )
            if rev_yoy is None and revenue is not None and prev_rev and prev_rev > 0:
                rev_yoy = round(((revenue / prev_rev) - 1.0) * 100.0, 2)
            if (
                profit_yoy is None
                and net_profit is not None
                and prev_profit
                and abs(prev_profit) > 0
            ):
                profit_yoy = round(((net_profit - prev_profit) / abs(prev_profit)) * 100.0, 2)

    return {
        "report_date": latest_date,
        "revenue": revenue,
        "net_profit": net_profit,
        "revenue_yoy_pct": rev_yoy,
        "net_profit_yoy_pct": profit_yoy,
        "gross_margin_pct": round(gross_margin, 2) if gross_margin is not None else None,
        "net_margin_pct": round(net_margin, 2) if net_margin is not None else None,
        "roe_pct": round(roe, 2) if roe is not None else None,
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
        # Ratios APIs sometimes return decimals (0.28) vs percentages (28.0)
        if abs(val) <= 1.5:
            return round(val * 100.0, 2)
        return round(val, 2)

    return {
        "report_date": latest_date or None,
        "revenue": _pick("revenue", "total_revenue", "totalRevenue"),
        "net_profit": _pick("net_income", "netIncome", "net_profit"),
        "revenue_yoy_pct": _pct(_pick("revenue_growth", "revenueGrowth", "revenue_yoy")),
        "net_profit_yoy_pct": _pct(_pick("net_income_growth", "netIncomeGrowth", "net_profit_yoy")),
        "gross_margin_pct": _pct(_pick("gross_margin", "grossProfitMargin", "gross_profit_margin")),
        "net_margin_pct": _pct(_pick("net_margin", "netProfitMargin", "net_profit_margin")),
        "roe_pct": _pct(_pick("roe", "returnOnEquity", "return_on_equity")),
        "pe_ttm": _pick("pe_ratio", "priceEarningsRatio", "pe_ttm"),
        "pb": _pick("pb_ratio", "priceToBookRatio", "pb"),
    }


def _build_compare_chart_spec(
    *,
    assets: list[dict[str, Any]],
    aligned_dates: list[str],
    nav_by_symbol: dict[str, list[float]],
    window_label: str,
    alignment_mode: str,
    sources_label: str,
) -> dict[str, Any] | None:
    """Build RWB v2 multi-view InteractiveChartSpec (normalized NAV curve + return/drawdown bar view)."""
    chart_assets = [
        a for a in assets if a["symbol"] in nav_by_symbol and nav_by_symbol[a["symbol"]]
    ]
    if not chart_assets or len(aligned_dates) < 2:
        return None

    sample_idxs = _downsample_indices(len(aligned_dates), _MAX_CHART_POINTS)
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

    date_span = f"{aligned_dates[0]} 至 {aligned_dates[-1]}"
    align_note = "跨市场日历前值对齐" if alignment_mode == "ffill_union" else "共同交易日精确对齐"
    short_names = " vs ".join(bar_categories[:4]) + (
        f" 等 {len(bar_categories)} 只" if len(bar_categories) > 4 else ""
    )
    footnote = f"口径：{window_label}（{date_span}，{align_note}，基期=100）· 来源：{sources_label or 'DataHub'}"

    # View 3: Relative Strength (A / B normalized to 100; for 3+ assets, each peer vs anchor asset 0)
    rs_view: dict[str, Any] | None = None
    if len(chart_assets) >= 2:
        base_asset = chart_assets[0]
        base_sym = base_asset["symbol"]
        base_label = base_asset["name"] if base_asset["name"] != base_sym else base_sym
        base_nav = nav_by_symbol[base_sym]
        rs_series: list[dict[str, Any]] = []
        if len(chart_assets) == 2:
            peer = chart_assets[1]
            peer_sym = peer["symbol"]
            peer_label = peer["name"] if peer["name"] != peer_sym else peer_sym
            peer_nav = nav_by_symbol[peer_sym]
            rs_vals = [
                round((base_nav[i] / peer_nav[i]) * 100.0, 2) if peer_nav[i] > 0 else None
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
            for peer in chart_assets[1:]:
                peer_sym = peer["symbol"]
                peer_label = peer["name"] if peer["name"] != peer_sym else peer_sym
                peer_nav = nav_by_symbol[peer_sym]
                rs_vals = [
                    round((peer_nav[i] / base_nav[i]) * 100.0, 2) if base_nav[i] > 0 else None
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
            "subtitle": f"{window_label}（{date_span}）· 基期=100",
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
        "subtitle": f"{window_label} · {date_span} · 基期=100",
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
) -> list[dict[str, Any]]:
    """Build structured comparison matrix rows with best-in-row semantic direction."""
    all_specs: list[tuple[str, str, str, str, str, str | None]] = [
        # (dimension, key, label, format, unit, better: 'high' | 'low' | None)
        ("performance", "period_return_pct", "区间涨跌幅", "signed_pct", "%", "high"),
        ("performance", "change_pct", "最新涨跌幅", "signed_pct", "%", "high"),
        (
            "risk",
            "max_drawdown_pct",
            "区间最大回撤",
            "signed_pct",
            "%",
            "high",
        ),  # closer to 0 (less negative) is better
        ("risk", "annualized_vol_pct", "年化波动率", "pct", "%", "low"),
        ("risk", "return_drawdown_ratio", "收益/回撤比", "ratio", "x", "high"),
        ("risk", "corr_vs_base", "与基准相关性", "corr", "", None),
        ("valuation", "market_cap_yi", "总市值", "number_yi", "亿", None),
        ("valuation", "pe_ttm", "PE (TTM)", "ratio", "x", "low"),
        ("valuation", "pb", "PB", "ratio", "x", "low"),
        ("profitability", "revenue_yi", "最新营收", "number_yi", "亿", "high"),
        ("profitability", "revenue_yoy_pct", "营收同比", "signed_pct", "%", "high"),
        ("profitability", "net_profit_yi", "归母净利润", "number_yi", "亿", "high"),
        ("profitability", "net_profit_yoy_pct", "净利同比", "signed_pct", "%", "high"),
        ("profitability", "gross_margin_pct", "毛利率", "pct", "%", "high"),
        ("profitability", "net_margin_pct", "净利率", "pct", "%", "high"),
        ("profitability", "roe_pct", "ROE", "pct", "%", "high"),
    ]
    active_dims = set(dimensions)
    rows: list[dict[str, Any]] = []
    for dim, key, label, fmt, unit, better in all_specs:
        if dim not in active_dims:
            continue
        values: dict[str, float | None] = {}
        numeric_pairs: list[tuple[str, float]] = []
        for asset in assets:
            sym = asset["symbol"]
            raw_v = asset.get(key)
            val = _safe_float(raw_v)
            values[sym] = val
            if val is not None:
                # For PE/PB, only positive multiples are considered "best lowest"
                if key in {"pe_ttm", "pb"} and val <= 0:
                    continue
                numeric_pairs.append((sym, val))
        # Omit entirely empty optional rows when no asset returned data
        if not numeric_pairs and key in {
            "market_cap_yi",
            "pb",
            "gross_margin_pct",
            "pe_ttm",
            "corr_vs_base",
        }:
            continue
        best_symbols: list[str] = []
        if better and len(numeric_pairs) >= 2:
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


async def run_compare_prefetch(
    *,
    research_service: Any,
    workspace: SessionWorkspace | None,
    session_id: str,
    referenced_tickers: list[dict[str, Any]] | None,
    prompt: str,
    compare_options: dict[str, Any] | None = None,
    as_of: str | None = None,
) -> dict[str, Any] | None:
    """Concurrently prefetch aligned market bars, quotes, and financials for `/compare` Studio."""
    datahub = getattr(research_service, "datahub", None) if research_service is not None else None
    if datahub is None or not callable(getattr(datahub, "execute_tool", None)):
        return None

    targets = resolve_compare_targets(referenced_tickers, prompt)
    if len(targets) < 2:
        return None

    opts = normalize_compare_options(compare_options)
    window = opts["window"]
    window_days, window_label = COMPARE_WINDOWS[window]
    dimensions = opts["dimensions"]
    custom_start_str = opts.get("start_date")
    custom_end_str = opts.get("end_date")

    today = date.today()
    if as_of:
        try:
            ceiling_dt = min(date.fromisoformat(as_of), today)
        except ValueError:
            ceiling_dt = today
    else:
        ceiling_dt = today

    if window == "custom" and custom_start_str:
        start_dt = date.fromisoformat(custom_start_str)
        if custom_end_str:
            end_dt = min(date.fromisoformat(custom_end_str), ceiling_dt)
            is_historical_pit = end_dt < today
            kline_end_dt = min(end_dt, today - timedelta(days=1)) if end_dt >= today else end_dt
        else:
            end_dt = ceiling_dt
            is_historical_pit = end_dt < today
            kline_end_dt = min(end_dt, today - timedelta(days=1))
        if start_dt >= kline_end_dt:
            start_dt = kline_end_dt - timedelta(days=31)
        window_label = _format_custom_window_label(
            start_dt.isoformat(),
            end_dt.isoformat() if custom_end_str else None,
        )
    else:
        end_dt = ceiling_dt
        is_historical_pit = end_dt < today
        kline_end_dt = min(end_dt, today - timedelta(days=1))
        if window == "ytd":
            start_dt = date(kline_end_dt.year, 1, 1)
            if start_dt >= kline_end_dt:
                start_dt = kline_end_dt - timedelta(days=31)
        else:
            start_dt = kline_end_dt - timedelta(days=window_days)

    start_str = start_dt.isoformat()
    kline_end_str = kline_end_dt.isoformat()
    cutoff_str = end_dt.isoformat()

    providers_seen: list[str] = []
    sources_meta: list[dict[str, Any]] = []
    gaps: list[str] = []

    def _record_source(title: str, provider: str, dataset_id: str = "", excerpt: str = "") -> None:
        if provider and provider not in providers_seen:
            providers_seen.append(provider)
        sources_meta.append(
            {
                "source_kind": "datahub",
                "title": title,
                "provider": provider or "DataHub",
                "dataset_id": dataset_id or None,
                "excerpt": excerpt,
            }
        )

    async def _fetch_kline(target: dict[str, Any]) -> tuple[str, dict[str, float], str]:
        sym = target["symbol"]
        atype = target["asset_type"]
        market = target["market"]
        if atype in {"etf", "fund"}:
            tool = "get_fund_kline"
            args = {"windcode": sym, "start_date": start_str, "end_date": kline_end_str}
        elif atype == "index":
            tool = "get_index_kline"
            args = {"index": sym, "start_date": start_str, "end_date": kline_end_str}
        else:
            tool = "get_stock_kline"
            args = {
                "asset": sym,
                "start_date": start_str,
                "end_date": kline_end_str,
                "adjustment": "qfq" if market == "CN" else "none",
            }
        res = await _call_datahub(
            datahub,
            session_id=session_id,
            tool_name=tool,
            raw_args=args,
            max_rows=6000,
        )
        pmap: dict[str, float] = {}
        if res["ok"]:
            for row in res["rows"]:
                d = _extract_date_str(row)
                p = _extract_price(row)
                if d and p is not None and d <= cutoff_str:
                    pmap[d] = p
            if pmap:
                _record_source(
                    f"{target['name']}({sym}) 日线行情 ({start_str}~{kline_end_str})",
                    res["provider"],
                    res.get("dataset_id", ""),
                    f"{len(pmap)} 个交易日",
                )
        if not pmap:
            gaps.append(f"{target['name']}({sym}) 历史行情暂缺（{res.get('error') or '无数据'}）")
        return sym, pmap, res.get("provider", "")

    async def _fetch_quotes() -> dict[str, dict[str, Any]]:
        if is_historical_pit:
            return {}
        quote_map: dict[str, dict[str, Any]] = {}
        cn_stocks = [
            t["symbol"] for t in targets if t["market"] == "CN" and t["asset_type"] == "stock"
        ]
        hk_stocks = [
            t["symbol"] for t in targets if t["market"] == "HK" and t["asset_type"] == "stock"
        ]
        us_stocks = [
            t["symbol"] for t in targets if t["market"] == "US" and t["asset_type"] == "stock"
        ]
        cn_indices = [t["symbol"] for t in targets if t["asset_type"] == "index"]

        jobs: list[tuple[str, dict[str, Any], str]] = []
        if cn_stocks:
            jobs.append(("get_stock_quote", {"assets": cn_stocks}, "A股实时快照"))
        if hk_stocks:
            jobs.append(
                (
                    "get_stock_quote",
                    {"assets": hk_stocks, "view": "tencent_overseas"},
                    "港股实时快照",
                )
            )
        if us_stocks:
            jobs.append(
                (
                    "get_stock_quote",
                    {"assets": us_stocks, "view": "tencent_overseas"},
                    "美股实时快照",
                )
            )
        if cn_indices:
            jobs.append(("get_index_quote", {"assets": cn_indices}, "指数实时快照"))

        results = await asyncio.gather(
            *[
                _call_datahub(
                    datahub, session_id=session_id, tool_name=tool, raw_args=args, max_rows=50
                )
                for tool, args, _ in jobs
            ],
            return_exceptions=True,
        )
        for (_, _, label), res in zip(jobs, results, strict=False):
            if isinstance(res, Exception) or not isinstance(res, dict) or not res.get("ok"):
                continue
            _record_source(
                label,
                res.get("provider", ""),
                res.get("dataset_id", ""),
                f"{len(res['rows'])} 只标的",
            )
            for row in res["rows"]:
                sym = _normalize_symbol_key(
                    row.get("asset") or row.get("symbol") or row.get("code") or ""
                )
                if sym:
                    quote_map[sym] = row
        return quote_map

    baostock_sem = asyncio.Semaphore(1)

    async def _fetch_financials(target: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        sym = target["symbol"]
        if target["asset_type"] != "stock":
            return sym, {}
        if target["market"] == "CN":
            res = await _call_datahub(
                datahub,
                session_id=session_id,
                tool_name="get_stock_financials",
                raw_args={"asset": sym, "dataset": "financial_highlights"},
                max_rows=40,
            )
            parsed: dict[str, Any] = {}
            if res["ok"]:
                parsed = _extract_cn_financials(res["rows"], cutoff_date=cutoff_str)
                if parsed:
                    _record_source(
                        f"{target['name']}({sym}) 财务摘要",
                        res.get("provider", ""),
                        res.get("dataset_id", ""),
                        f"报告期 {parsed.get('report_date') or '--'}",
                    )
            report_period = str(parsed.get("report_date") or "").strip()
            if report_period:
                async with baostock_sem:
                    prof_res = await _call_datahub(
                        datahub,
                        session_id=session_id,
                        tool_name="get_stock_financials",
                        raw_args={
                            "asset": sym,
                            "dataset": "profitability",
                            "periods": [report_period],
                        },
                        max_rows=10,
                    )
                if prof_res["ok"]:
                    supp = _extract_cn_profitability_supplement(prof_res["rows"])
                    if (
                        supp.get("gross_margin_pct") is not None
                        and parsed.get("gross_margin_pct") is None
                    ):
                        parsed["gross_margin_pct"] = supp["gross_margin_pct"]
                    if (
                        supp.get("net_margin_pct") is not None
                        and parsed.get("net_margin_pct") is None
                    ):
                        parsed["net_margin_pct"] = supp["net_margin_pct"]
                    if supp.get("roe_pct") is not None and parsed.get("roe_pct") is None:
                        parsed["roe_pct"] = supp["roe_pct"]
                    if supp.get("eps_ttm") is not None:
                        parsed["eps_ttm"] = supp["eps_ttm"]
                    if supp.get("total_share") is not None:
                        parsed["total_share"] = supp["total_share"]
                    _record_source(
                        f"{target['name']}({sym}) 盈利能力与股本 ({report_period})",
                        prof_res.get("provider", ""),
                        prof_res.get("dataset_id", ""),
                        "毛利率 / EPS(TTM) / 总股本",
                    )
            if parsed:
                return sym, parsed
            gaps.append(f"{target['name']}({sym}) 财务摘要暂缺")
            return sym, {}
        res = await _call_datahub(
            datahub,
            session_id=session_id,
            tool_name="get_stock_financials",
            raw_args={"asset": sym, "dataset": "ratios", "periods": 4},
            max_rows=20,
        )
        if res["ok"]:
            parsed = _extract_overseas_financials(res["rows"], cutoff_date=cutoff_str)
            if parsed:
                _record_source(
                    f"{target['name']}({sym}) 海外财务比率",
                    res.get("provider", ""),
                    res.get("dataset_id", ""),
                    f"报告期 {parsed.get('report_date') or '--'}",
                )
                return sym, parsed
        return sym, {}

    # Serialize CN market-bar/snapshot calls to respect DataHub's single-flight akshare gate,
    # while running financials and overseas market calls concurrently.
    cn_market_sem = asyncio.Semaphore(1)

    async def _fetch_kline_guarded(target: dict[str, Any]) -> tuple[str, dict[str, float], str]:
        if target["market"] == "CN" and target["asset_type"] in {"stock", "index"}:
            async with cn_market_sem:
                return await _fetch_kline(target)
        return await _fetch_kline(target)

    async def _fetch_quotes_guarded() -> dict[str, dict[str, Any]]:
        async with cn_market_sem:
            return await _fetch_quotes()

    kline_coros = [_fetch_kline_guarded(t) for t in targets]
    fin_coros = [_fetch_financials(t) for t in targets]
    kline_results, quote_map, fin_results = await asyncio.gather(
        asyncio.gather(*kline_coros, return_exceptions=True),
        _fetch_quotes_guarded(),
        asyncio.gather(*fin_coros, return_exceptions=True),
    )

    price_maps: dict[str, dict[str, float]] = {}
    for item in kline_results:
        if isinstance(item, tuple) and len(item) == 3:
            sym, pmap, _ = item
            if pmap:
                price_maps[sym] = pmap

    fin_map: dict[str, dict[str, Any]] = {}
    for item in fin_results:
        if isinstance(item, tuple) and len(item) == 2:
            sym, parsed = item
            if parsed:
                fin_map[sym] = parsed

    if not price_maps and not quote_map and not fin_map:
        return None

    aligned_dates, aligned_prices, alignment_mode = _align_price_maps(price_maps)
    daily_returns_by_symbol: dict[str, list[float]] = {
        sym: _compute_daily_returns(prices)
        for sym, prices in aligned_prices.items()
        if len(prices) >= 2
    }
    base_symbol = targets[0]["symbol"] if targets else None
    base_returns = daily_returns_by_symbol.get(base_symbol or "") or []
    nav_by_symbol: dict[str, list[float]] = {}
    asset_summaries: list[dict[str, Any]] = []

    for target in targets:
        sym = target["symbol"]
        q = quote_map.get(sym) or {}
        fin = fin_map.get(sym) or {}
        display_name = target["name"]
        if display_name == sym and isinstance(q.get("name"), str) and q["name"].strip():
            display_name = q["name"].strip()

        prices = aligned_prices.get(sym) or []
        analytics = (
            _compute_series_analytics(aligned_dates, prices)
            if prices
            else {
                "nav_series": [],
                "period_return_pct": None,
                "annualized_vol_pct": None,
                "max_drawdown_pct": None,
                "return_drawdown_ratio": None,
                "last_day_change_pct": None,
            }
        )
        if analytics["nav_series"]:
            nav_by_symbol[sym] = analytics["nav_series"]

        fallback_last_close = (
            prices[-1]
            if prices
            else (price_maps[sym][max(price_maps[sym])] if price_maps.get(sym) else None)
        )
        latest_price = _safe_float(q.get("price")) if q else None
        if latest_price is None:
            latest_price = fallback_last_close
        change_pct = _safe_float(q.get("change_pct")) if q else None
        if change_pct is None:
            change_pct = analytics["last_day_change_pct"]

        raw_mcap = (
            _safe_float(
                q.get("market_cap")
                or q.get("total_market_cap")
                or q.get("total_mv")
                or q.get("market_value")
                or q.get("mktcap")
            )
            if q
            else None
        )
        total_share = _safe_float(fin.get("total_share"))
        if (
            (raw_mcap is None or raw_mcap <= 0)
            and latest_price
            and latest_price > 0
            and total_share
            and total_share > 0
        ):
            raw_mcap = latest_price * total_share
        mcap_yi = round(raw_mcap / 1e8, 2) if raw_mcap and raw_mcap > 0 else None

        pe_ttm = _safe_float(q.get("pe_ttm")) if q else None
        if pe_ttm is None:
            pe_ttm = _safe_float(fin.get("pe_ttm"))
        eps_ttm = _safe_float(fin.get("eps_ttm"))
        if pe_ttm is None and latest_price and latest_price > 0 and eps_ttm and eps_ttm > 0:
            pe_ttm = round(latest_price / eps_ttm, 2)
        pb = _safe_float(q.get("pb")) if q else None
        if pb is None:
            pb = _safe_float(fin.get("pb"))

        corr_vs_base: float | None = None
        if len(base_returns) >= 5 and sym in daily_returns_by_symbol:
            if sym == base_symbol:
                corr_vs_base = 1.0
            else:
                corr_vs_base = _compute_pearson_corr(base_returns, daily_returns_by_symbol[sym])

        rev_raw = _safe_float(fin.get("revenue"))
        np_raw = _safe_float(fin.get("net_profit"))

        asset_summaries.append(
            {
                "symbol": sym,
                "name": display_name,
                "market": target["market"],
                "asset_type": target["asset_type"],
                "currency": str(
                    q.get("currency")
                    or (
                        "HKD"
                        if target["market"] == "HK"
                        else "USD" if target["market"] == "US" else "CNY"
                    )
                ),
                "latest_price": round(latest_price, 2) if latest_price is not None else None,
                "change_pct": round(change_pct, 2) if change_pct is not None else None,
                "period_return_pct": analytics["period_return_pct"],
                "annualized_vol_pct": analytics["annualized_vol_pct"],
                "max_drawdown_pct": analytics["max_drawdown_pct"],
                "return_drawdown_ratio": analytics["return_drawdown_ratio"],
                "corr_vs_base": corr_vs_base,
                "market_cap_yi": mcap_yi,
                "pe_ttm": round(pe_ttm, 2) if pe_ttm is not None else None,
                "pb": round(pb, 2) if pb is not None else None,
                "report_date": fin.get("report_date"),
                "revenue_yi": round(rev_raw / 1e8, 2) if rev_raw is not None else None,
                "net_profit_yi": round(np_raw / 1e8, 2) if np_raw is not None else None,
                "revenue_yoy_pct": fin.get("revenue_yoy_pct"),
                "net_profit_yoy_pct": fin.get("net_profit_yoy_pct"),
                "gross_margin_pct": fin.get("gross_margin_pct"),
                "net_margin_pct": fin.get("net_margin_pct"),
                "roe_pct": fin.get("roe_pct"),
            }
        )

    pairwise_corr: float | None = None
    if len(asset_summaries) == 2:
        pairwise_corr = asset_summaries[1].get("corr_vs_base")

    sources_label = " / ".join(providers_seen[:3]) if providers_seen else "DataHub"
    chart_spec = _build_compare_chart_spec(
        assets=asset_summaries,
        aligned_dates=aligned_dates,
        nav_by_symbol=nav_by_symbol,
        window_label=window_label,
        alignment_mode=alignment_mode,
        sources_label=sources_label,
    )
    metrics = _build_metric_rows(asset_summaries, dimensions=dimensions)

    chart_rel_path: str | None = None
    bundle_rel_path: str | None = None
    written_files: list[str] = []
    bundle_payload: dict[str, Any] = {
        "version": 1,
        "window": window,
        "window_label": window_label,
        "start_date": start_str if window == "custom" else None,
        "end_date": cutoff_str if (window == "custom" and custom_end_str) else None,
        "dimensions": dimensions,
        "as_of": as_of or cutoff_str,
        "base_symbol": base_symbol,
        "pairwise_correlation": pairwise_corr,
        "date_range": {
            "start": aligned_dates[0] if aligned_dates else start_str,
            "end": aligned_dates[-1] if aligned_dates else kline_end_str,
            "trading_days": len(aligned_dates),
            "alignment_mode": alignment_mode,
        },
        "assets": asset_summaries,
        "metrics": metrics,
        "chart_path": None,
        "chart_spec": chart_spec,
        "providers": providers_seen,
        "gaps": gaps[:8],
    }
    if workspace is not None:
        try:
            artifacts_dir = workspace.root / "artifacts"
            artifacts_dir.mkdir(parents=True, exist_ok=True)
            if chart_spec is not None:
                chart_rel_path = "artifacts/compare_nav.chart.json"
                (workspace.root / chart_rel_path).write_text(
                    json.dumps(chart_spec, ensure_ascii=False, indent=2),
                    encoding="utf-8",
                )
                written_files.append(chart_rel_path)
                bundle_payload["chart_path"] = chart_rel_path

            bundle_rel_path = "artifacts/compare_bundle.json"
            (workspace.root / bundle_rel_path).write_text(
                json.dumps(bundle_payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            written_files.append(bundle_rel_path)
        except OSError as exc:
            log.warning(
                "compare_prefetch_artifact_write_failed", session_id=session_id, error=str(exc)
            )

    bundle_payload["bundle_path"] = bundle_rel_path
    return {
        "compare_bundle": bundle_payload,
        "sources": sources_meta,
        "written_files": written_files,
        "prompt_block": format_compare_bundle_for_prompt(bundle_payload),
    }


def _fmt_metric_cell(val: float | None, fmt: str, unit: str) -> str:
    if val is None:
        return "--"
    if fmt == "signed_pct":
        return f"{val:+.2f}%"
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
    """Format the verified pre-fetched comparison bundle into a concise grounded prompt block."""
    assets = bundle.get("assets") or []
    metrics = bundle.get("metrics") or []
    if not assets:
        return ""
    dr = bundle.get("date_range") or {}
    asset_labels = ", ".join(f"{a['name']}({a['symbol']})" for a in assets)
    lines = [
        "【工作台已并行预取的同口径对比实证数据包（已直接渲染于前端对比看板与归一化活图）】",
        f"- 统计窗口：{bundle.get('window_label') or bundle.get('window')}（{dr.get('start') or '--'} 至 {dr.get('end') or '--'}，共 {dr.get('trading_days') or 0} 个对齐交易日）",
        f"- 覆盖标的：{asset_labels}",
    ]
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
        f"{a['latest_price']:.2f}" if isinstance(a.get("latest_price"), (int, float)) else "--"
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

    gaps = bundle.get("gaps") or []
    if gaps:
        lines.append("")
        lines.append(f"- 预取数据缺口（请按需补查或如实标注，严禁编造）：{'；'.join(gaps)}")

    lines.extend(
        [
            "",
            "【请基于上述已核验数据直接展开高价值深度对比】",
            "- 不要机械复述上表每一个数字，而是聚焦：(1) 走势与业绩分化的核心驱动归因；(2) 商业模式、护城河、产品/客户结构与竞争位次对比；(3) 估值与赔率（当前预期隐含什么假设）；(4) 明确的风险排序与适用配置结论。",
            "- 若上表中关键估值或细分经营指标为 `--`，请主动调用 DataHub 补充对应指标或基于公开披露核验。",
        ]
    )
    return "\n".join(lines)
