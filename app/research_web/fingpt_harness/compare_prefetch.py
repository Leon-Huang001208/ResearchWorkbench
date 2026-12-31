"""Deterministic parallel DataHub prefetcher & quantitative comparator for FinGPT `/compare` Studio V2."""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
from datetime import date, timedelta
from typing import Any
from uuid import uuid4

from core.asset_registry import benchmark_display_names, overseas_index_meta
from core.observability import get_logger

from ..datahub.contract_policy import (
    ContractViolationError,
    prepare_business_tool_arguments,
    validate_business_tool_arguments,
)
from ..datahub.contracts import BusinessQuery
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
DEFAULT_RISK_FREE_RATE_ANNUAL = 0.02

COMPARE_DIMENSIONS: tuple[str, ...] = ("performance", "profitability", "valuation", "risk")
MAX_COMPARE_ASSETS = 6
_PRIMARY_CALL_TIMEOUT_SECONDS = 10.0
_SECONDARY_CALL_TIMEOUT_SECONDS = 7.0
_MAX_CHART_POINTS = 900
_COMMODITY_CHUNK_DAYS = 620
_FLOW_LOOKBACK_CAL_DAYS = 25
_DEBT_CACHE_TTL_SECONDS = 3600.0
_DEBT_CACHE_MAX_ENTRIES = 256
# Bounded in-process cache of DataHub-verified CN `debt_to_asset_pct` per `(symbol, report_key)`
# so live window/benchmark switches do not repeatedly hit THS balance-ratio upstream.
_CN_DEBT_RATIO_CACHE: dict[tuple[str, str], tuple[float, float]] = {}

_GLOBAL_COMMODITY_META: dict[str, tuple[str, str, str, str]] = {
    # symbol: (default_name, market, currency, unit)
    "XAUUSD": ("伦敦金现 (XAU/USD)", "LBMA", "USD", "USD/盎司"),
    "XAGUSD": ("伦敦银现 (XAG/USD)", "LBMA", "USD", "USD/盎司"),
    "WTI": ("WTI 纽约原油", "NYMEX", "USD", "USD/桶"),
    "BRENT": ("布伦特原油", "ICE", "USD", "USD/桶"),
    "LMECU": ("LME 伦铜", "LME", "USD", "USD/吨"),
    "COMEXGC": ("COMEX 黄金", "COMEX", "USD", "USD/盎司"),
    "COMEXSI": ("COMEX 白银", "COMEX", "USD", "USD/盎司"),
    "COMEXHG": ("COMEX 美铜", "COMEX", "USD", "美分/磅"),
}

_SGE_SPOT_SYMBOLS: frozenset[str] = frozenset(
    {"AU9999", "AU9995", "AUTD", "AGTD", "SHAU", "PT9995", "IAU9999"}
)

_CN_FUTURES_META: dict[str, tuple[str, str]] = {
    # symbol: (market, unit)
    "AU0": ("SHFE", "元/克"),
    "AG0": ("SHFE", "元/千克"),
    "CU0": ("SHFE", "元/吨"),
    "SC0": ("INE", "元/桶"),
    "RB0": ("SHFE", "元/吨"),
    "I0": ("DCE", "元/吨"),
    "M0": ("DCE", "元/吨"),
    "LC0": ("GFEX", "元/吨"),
    "IF0": ("CFFEX", "点"),
    "IH0": ("CFFEX", "点"),
    "IC0": ("CFFEX", "点"),
    "IM0": ("CFFEX", "点"),
    "TL0": ("CFFEX", "元"),
    "T0": ("CFFEX", "元"),
    "TF0": ("CFFEX", "元"),
    "TS0": ("CFFEX", "元"),
}

_FX_META: dict[str, tuple[str, str, str]] = {
    # symbol: (name, currency, unit)
    "USDCNH": ("美元/离岸人民币", "CNH", "汇率"),
    "USDCNY": ("美元/在岸人民币", "CNY", "汇率"),
    "DXY": ("美元指数", "USD", "指数点"),
    "EURUSD": ("欧元/美元", "USD", "汇率"),
    "USDJPY": ("美元/日元", "JPY", "汇率"),
    "GBPUSD": ("英镑/美元", "USD", "汇率"),
}

_OVERSEAS_INDEX_META: dict[str, tuple[str, str, list[str], list[str]]] = overseas_index_meta()

_BENCHMARK_DISPLAY_NAMES: dict[str, str] = benchmark_display_names()

_NAMED_SYMBOL_ALTS = "|".join(
    sorted(
        {
            *_GLOBAL_COMMODITY_META.keys(),
            *_SGE_SPOT_SYMBOLS,
            *_CN_FUTURES_META.keys(),
            *_FX_META.keys(),
        },
        key=len,
        reverse=True,
    )
)

_TICKER_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9])("
    r"[0-9]{6}\.(?:SH|SZ|BJ|OF)"
    r"|(?:000[0-9]{3}|9[35][0-9]{4}|[HNL][0-9]{5})\.CSI"
    r"|[A-Z0-9]{4,12}\.(?:CNI|SSI)"
    r"|801[0-9]{3}\.SI"
    r"|[0-9]{4,5}\.HK"
    r"|[A-Z]{1,6}(?:\.[A-Z]{1,2})?\.(?:US|HI|GI)"
    rf"|(?:{_NAMED_SYMBOL_ALTS})"
    r")(?![A-Za-z0-9])",
    re.IGNORECASE,
)
_CN_INDEX_RE = re.compile(
    r"^(?:000[0-9]{3}\.SH|93[0-9]{4}\.SH|399[0-9]{3}\.SZ|899[0-9]{3}\.BJ"
    r"|(?:000[0-9]{3}|9[35][0-9]{4}|[HNL][0-9]{5})\.CSI"
    r"|[A-Z0-9]{4,12}\.(?:CNI|SSI)|801[0-9]{3}\.SI)$",
    re.IGNORECASE,
)
_CN_ETF_RE = re.compile(r"^(?:5[168][0-9]{4}\.SH|159[0-9]{3}\.SZ)$", re.IGNORECASE)
_CN_FUND_OF_RE = re.compile(r"^[0-9]{6}\.OF$", re.IGNORECASE)
_CN_BOND_RE = re.compile(
    r"^(?:(?:110|113|118)[0-9]{3}\.SH|(?:123|127|128)[0-9]{3}\.SZ)$",
    re.IGNORECASE,
)
_LEADING_NUM_RE = re.compile(r"[-+]?\d+(?:,\d{3})*(?:\.\d+)?")


def _latest_completed_cn_session(ref_date: date) -> date:
    """Return the latest completed weekday strictly before `ref_date` (avoids unclosed intraday gaps)."""
    d = ref_date - timedelta(days=1)
    while d.weekday() >= 5:
        d -= timedelta(days=1)
    return d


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
    """Validate and normalize user-provided `/compare` timeframe, dimension, base, and benchmark options."""
    if not isinstance(raw, dict):
        return {
            "window": DEFAULT_COMPARE_WINDOW,
            "window_label": COMPARE_WINDOWS[DEFAULT_COMPARE_WINDOW][1],
            "dimensions": list(COMPARE_DIMENSIONS),
            "start_date": None,
            "end_date": None,
            "benchmark_symbol": None,
            "base_symbol": None,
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
    bm_raw = str(raw.get("benchmark_symbol") or "").strip().upper()
    base_raw = str(raw.get("base_symbol") or "").strip().upper()
    return {
        "window": window,
        "window_label": window_label,
        "dimensions": dims,
        "start_date": start_str if window == "custom" else None,
        "end_date": end_str if window == "custom" else None,
        "benchmark_symbol": bm_raw or None,
        "base_symbol": base_raw or None,
    }


def _infer_market_and_type(symbol: str, market: str = "", asset_type: str = "") -> tuple[str, str]:
    sym = symbol.upper().strip()
    m = market.upper().strip()
    t = asset_type.lower().strip()

    if sym in _GLOBAL_COMMODITY_META:
        _, def_market, _, _ = _GLOBAL_COMMODITY_META[sym]
        return m or def_market, t or "commodity"
    if sym in _SGE_SPOT_SYMBOLS:
        return m or "SGE", t or "commodity"
    if sym in _CN_FUTURES_META:
        def_market, _ = _CN_FUTURES_META[sym]
        return m or def_market, t or "futures"
    if sym in _FX_META:
        return m or "FX", t or "fx"
    if sym in _OVERSEAS_INDEX_META:
        _, def_market, _, _ = _OVERSEAS_INDEX_META[sym]
        return m or def_market, t or "index"
    if _CN_FUND_OF_RE.match(sym):
        return m or "OF", t or "fund"

    if not m:
        if sym.endswith((".SH", ".SZ", ".BJ", ".CSI", ".CNI", ".SSI", ".SI")):
            m = "CN"
        elif sym.endswith((".HK", ".HI")):
            m = "HK"
        elif sym.endswith((".US", ".GI")):
            m = "US"
        elif sym.endswith(".OF"):
            m = "OF"
        else:
            m = "CN"
    if not t:
        if _CN_INDEX_RE.match(sym) or sym.endswith((".HI", ".GI")):
            t = "index"
        elif _CN_ETF_RE.match(sym):
            t = "etf"
        elif _CN_FUND_OF_RE.match(sym):
            t = "fund"
        elif _CN_BOND_RE.match(sym):
            t = "bond"
        else:
            t = "stock"
    return m, t


def _normalize_asset_class(asset_type: str) -> str:
    low = str(asset_type or "stock").strip().lower()
    if low in {"stock", "etf", "fund", "index", "commodity", "fx"}:
        return low
    if low in {"futures", "bond"}:
        return "commodity"
    return "stock"


def _default_currency_and_unit(
    symbol: str,
    market: str,
    asset_type: str,
    asset_class: str,
) -> tuple[str, str]:
    sym = symbol.upper()
    if sym in _GLOBAL_COMMODITY_META:
        _, _, cur, unit = _GLOBAL_COMMODITY_META[sym]
        return cur, unit
    if sym in _SGE_SPOT_SYMBOLS:
        return "CNY", "元/克"
    if sym in _CN_FUTURES_META:
        _, unit = _CN_FUTURES_META[sym]
        return "CNY", unit
    if sym in _FX_META:
        _, cur, unit = _FX_META[sym]
        return cur, unit
    if asset_class == "index":
        cur = "HKD" if market == "HK" else "USD" if market == "US" else "CNY"
        return cur, "点"
    if market == "HK":
        return "HKD", "港元"
    if market == "US":
        return "USD", "USD"
    return "CNY", "元"


def _resolve_compare_profile(assets: list[dict[str, Any]]) -> str:
    classes = {str(a.get("asset_class") or "stock") for a in assets}
    if classes == {"stock"}:
        return "stock"
    if classes <= {"etf", "fund"}:
        return "etf"
    if classes <= {"commodity", "fx"}:
        return "commodity"
    return "mixed"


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
        if not resolved_name:
            if sym in _GLOBAL_COMMODITY_META:
                resolved_name = _GLOBAL_COMMODITY_META[sym][0]
            elif sym in _FX_META:
                resolved_name = _FX_META[sym][0]
            elif sym in _OVERSEAS_INDEX_META:
                resolved_name = _OVERSEAS_INDEX_META[sym][0]
        resolved_market, resolved_type = _infer_market_and_type(
            sym,
            market or (str(fb.get("market") or "") if fb else ""),
            asset_type or (str(fb.get("asset_type") or "") if fb else ""),
        )
        asset_class = _normalize_asset_class(resolved_type)
        out.append(
            {
                "symbol": sym,
                "name": resolved_name or sym,
                "market": resolved_market,
                "asset_type": resolved_type,
                "asset_class": asset_class,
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


def _parse_cn_number(raw: Any, *, scale_units: bool = False) -> float | None:
    """Parse numeric or Chinese-suffixed strings (e.g. '42.15%', '3615.42亿元', '-5600万元', 'False')."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return val if math.isfinite(val) else None
    text = str(raw).strip()
    if not text or text.lower() in {"false", "true", "none", "null", "nan", "--", "---", "无"}:
        return None
    m = _LEADING_NUM_RE.search(text)
    if not m:
        return None
    try:
        num = float(m.group(0).replace(",", ""))
    except ValueError:
        return None
    if not math.isfinite(num):
        return None
    if scale_units:
        if "万亿" in text:
            num *= 1e12
        elif "亿" in text:
            num *= 1e8
        elif "万" in text:
            num *= 1e4
    return num


def _parse_yi_value(raw: Any) -> float | None:
    """Parse a value expressed in Chinese units into 亿元 (or plain float if already numeric)."""
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        val = float(raw)
        return round(val, 2) if math.isfinite(val) else None
    text = str(raw).strip()
    num = _parse_cn_number(text, scale_units=False)
    if num is None:
        return None
    if "万亿" in text:
        return round(num * 1e4, 2)
    if "亿" in text:
        return round(num, 2)
    if "万" in text:
        return round(num / 1e4, 2)
    return round(num, 2)


def _extract_date_str(row: dict[str, Any]) -> str | None:
    for key in (
        "date",
        "trade_date",
        "REPORTDATE",
        "report_date",
        "report_period",
        "end_date",
        "statDate",
        "datetime",
        "as_of",
    ):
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


def _extract_bar_amount(row: dict[str, Any]) -> float | None:
    raw = row.get("turnover") if row.get("turnover") is not None else row.get("amount")
    val = _safe_float(raw)
    return val if (val is not None and val > 0) else None


def _extract_bar_turnover_rate(row: dict[str, Any]) -> float | None:
    val = _safe_float(row.get("turnover_rate_pct"))
    return val if (val is not None and val > 0) else None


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


def _split_date_chunks(
    start_dt: date,
    end_dt: date,
    *,
    max_days: int = _COMMODITY_CHUNK_DAYS,
) -> list[tuple[str, str]]:
    """Split a date span into inclusive <=max_days chunks (guards `limit=500` on commodity/futures)."""
    if start_dt > end_dt:
        return []
    chunks: list[tuple[str, str]] = []
    cur = start_dt
    while cur <= end_dt:
        nxt = min(end_dt, cur + timedelta(days=max_days))
        chunks.append((cur.isoformat(), nxt.isoformat()))
        cur = nxt + timedelta(days=1)
    return chunks


def _resolve_index_kline_candidates(symbol: str, span_days: int) -> list[str]:
    sym = symbol.upper().strip()
    meta = _OVERSEAS_INDEX_META.get(sym)
    if meta is not None:
        _, _, short_cands, long_cands = meta
        return list(long_cands if span_days > 140 else short_cands)
    return [sym]


async def _call_datahub(
    datahub: Any,
    *,
    session_id: str,
    tool_name: str,
    raw_args: dict[str, Any],
    max_rows: int = 1200,
    timeout_seconds: float = _PRIMARY_CALL_TIMEOUT_SECONDS,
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
            timeout=timeout_seconds,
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
    return [i for i in idxs if not (i in seen or seen.add(i))]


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
    pairs = [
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
    by_date = {d: r for d, r in dated}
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
            rs_vals = [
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
    """Concurrently prefetch aligned multi-asset bars, quotes, financials, consensus, flow, fund profiles, and benchmark."""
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
    requested_benchmark = opts.get("benchmark_symbol")
    requested_base = opts.get("base_symbol")

    today = date.today()
    latest_completed_day = _latest_completed_cn_session(today)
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
            kline_end_dt = min(end_dt, latest_completed_day) if end_dt >= today else end_dt
        else:
            end_dt = ceiling_dt
            is_historical_pit = end_dt < today
            kline_end_dt = min(end_dt, latest_completed_day) if end_dt >= today else end_dt
        if start_dt >= kline_end_dt:
            start_dt = kline_end_dt - timedelta(days=31)
        window_label = _format_custom_window_label(
            start_dt.isoformat(),
            end_dt.isoformat() if custom_end_str else None,
        )
    else:
        end_dt = ceiling_dt
        is_historical_pit = end_dt < today
        kline_end_dt = min(end_dt, latest_completed_day) if end_dt >= today else end_dt
        if window == "ytd":
            start_dt = date(kline_end_dt.year, 1, 1)
            if start_dt >= kline_end_dt:
                start_dt = kline_end_dt - timedelta(days=31)
        else:
            start_dt = kline_end_dt - timedelta(days=window_days)

    start_str = start_dt.isoformat()
    kline_end_str = kline_end_dt.isoformat()
    cutoff_str = end_dt.isoformat()
    span_days = max(1, (kline_end_dt - start_dt).days)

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

    def _collect_bars_from_rows(
        rows: list[dict[str, Any]],
        bar_map: dict[str, dict[str, Any]],
        meta: dict[str, Any],
    ) -> None:
        for row in rows:
            d = _extract_date_str(row)
            p = _extract_price(row)
            if d and p is not None and d <= cutoff_str:
                bar_map[d] = {
                    "close": p,
                    "amount": _extract_bar_amount(row),
                    "turnover_rate_pct": _extract_bar_turnover_rate(row),
                    "change_pct": _safe_float(row.get("change_pct")),
                }
            if not meta.get("currency") and isinstance(row.get("currency"), str):
                cur_txt = row["currency"].strip()
                if cur_txt:
                    meta["currency"] = cur_txt
            if not meta.get("unit") and isinstance(row.get("unit"), str):
                unit_txt = row["unit"].strip()
                if unit_txt:
                    meta["unit"] = unit_txt

    async def _fetch_index_bars(
        index_symbol: str,
        display_name: str,
    ) -> tuple[dict[str, dict[str, Any]], dict[str, Any], str]:
        bar_map: dict[str, dict[str, Any]] = {}
        meta: dict[str, Any] = {}
        last_err = "无数据"
        last_provider = ""
        for cand in _resolve_index_kline_candidates(index_symbol, span_days):
            res = await _call_datahub(
                datahub,
                session_id=session_id,
                tool_name="get_index_kline",
                raw_args={"index": cand, "start_date": start_str, "end_date": kline_end_str},
                max_rows=6000,
                timeout_seconds=_PRIMARY_CALL_TIMEOUT_SECONDS,
            )
            if res["ok"]:
                _collect_bars_from_rows(res["rows"], bar_map, meta)
                if bar_map:
                    last_provider = res.get("provider", "")
                    _record_source(
                        f"{display_name}({index_symbol}) 指数日线 ({start_str}~{kline_end_str})",
                        last_provider,
                        res.get("dataset_id", ""),
                        f"{len(bar_map)} 个交易日",
                    )
                    return bar_map, meta, last_provider
            last_err = res.get("error") or last_err
        meta["error"] = last_err
        return bar_map, meta, last_provider

    async def _fetch_kline(
        target: dict[str, Any],
    ) -> tuple[str, dict[str, dict[str, Any]], dict[str, Any], str]:
        sym = target["symbol"]
        atype = target["asset_type"]
        market = target["market"]
        bar_map: dict[str, dict[str, Any]] = {}
        meta: dict[str, Any] = {}

        if atype == "fx":
            gaps.append(f"{target['name']}({sym}) 暂缺历史日线（DataHub 仅提供实时汇率快照）")
            return sym, bar_map, meta, ""

        if atype == "commodity":
            chunks = _split_date_chunks(start_dt, kline_end_dt, max_days=_COMMODITY_CHUNK_DAYS)
            provider = ""
            last_err = "无数据"
            for c_start, c_end in chunks:
                res = await _call_datahub(
                    datahub,
                    session_id=session_id,
                    tool_name="get_commodity_spot",
                    raw_args={
                        "asset": sym,
                        "start_date": c_start,
                        "end_date": c_end,
                        "limit": 500,
                    },
                    max_rows=600,
                    timeout_seconds=_PRIMARY_CALL_TIMEOUT_SECONDS,
                )
                if res["ok"]:
                    _collect_bars_from_rows(res["rows"], bar_map, meta)
                    if res.get("provider"):
                        provider = res["provider"]
                else:
                    last_err = res.get("error") or last_err
            if bar_map:
                _record_source(
                    f"{target['name']}({sym}) 商品日线 ({start_str}~{kline_end_str})",
                    provider,
                    "",
                    f"{len(bar_map)} 个交易日",
                )
            else:
                gaps.append(f"{target['name']}({sym}) 商品行情暂缺（{last_err}）")
            return sym, bar_map, meta, provider

        if atype == "futures":
            chunks = _split_date_chunks(start_dt, kline_end_dt, max_days=_COMMODITY_CHUNK_DAYS)
            provider = ""
            last_err = "无数据"
            for c_start, c_end in chunks:
                res = await _call_datahub(
                    datahub,
                    session_id=session_id,
                    tool_name="get_futures_kline",
                    raw_args={
                        "asset": sym,
                        "start_date": c_start,
                        "end_date": c_end,
                        "limit": 500,
                    },
                    max_rows=600,
                    timeout_seconds=_PRIMARY_CALL_TIMEOUT_SECONDS,
                )
                if res["ok"]:
                    _collect_bars_from_rows(res["rows"], bar_map, meta)
                    if res.get("provider"):
                        provider = res["provider"]
                else:
                    last_err = res.get("error") or last_err
            if bar_map:
                _record_source(
                    f"{target['name']}({sym}) 期货主连日线 ({start_str}~{kline_end_str})",
                    provider,
                    "",
                    f"{len(bar_map)} 个交易日",
                )
            else:
                gaps.append(f"{target['name']}({sym}) 期货行情暂缺（{last_err}）")
            return sym, bar_map, meta, provider

        if atype == "etf":
            # Prefer `period="day"` for CN ETFs to unlock OHLC + turnover + turnover_rate_pct, fallback to NAV
            res = await _call_datahub(
                datahub,
                session_id=session_id,
                tool_name="get_fund_kline",
                raw_args={
                    "windcode": sym,
                    "start_date": start_str,
                    "end_date": kline_end_str,
                    "period": "day",
                },
                max_rows=6000,
                timeout_seconds=_PRIMARY_CALL_TIMEOUT_SECONDS,
            )
            if res["ok"]:
                _collect_bars_from_rows(res["rows"], bar_map, meta)
            if not bar_map:
                res = await _call_datahub(
                    datahub,
                    session_id=session_id,
                    tool_name="get_fund_kline",
                    raw_args={"windcode": sym, "start_date": start_str, "end_date": kline_end_str},
                    max_rows=6000,
                    timeout_seconds=_PRIMARY_CALL_TIMEOUT_SECONDS,
                )
                if res["ok"]:
                    _collect_bars_from_rows(res["rows"], bar_map, meta)
            if bar_map:
                _record_source(
                    f"{target['name']}({sym}) ETF 日线 ({start_str}~{kline_end_str})",
                    res.get("provider", ""),
                    res.get("dataset_id", ""),
                    f"{len(bar_map)} 个交易日",
                )
            else:
                gaps.append(
                    f"{target['name']}({sym}) 历史行情暂缺（{res.get('error') or '无数据'}）"
                )
            return sym, bar_map, meta, res.get("provider", "")

        if atype == "fund":
            code6 = sym.split(".")[0]
            res = await _call_datahub(
                datahub,
                session_id=session_id,
                tool_name="get_fund_kline",
                raw_args={"code": code6, "start_date": start_str, "end_date": kline_end_str},
                max_rows=6000,
                timeout_seconds=_PRIMARY_CALL_TIMEOUT_SECONDS,
            )
            if res["ok"]:
                _collect_bars_from_rows(res["rows"], bar_map, meta)
                if bar_map:
                    _record_source(
                        f"{target['name']}({sym}) 基金净值 ({start_str}~{kline_end_str})",
                        res.get("provider", ""),
                        res.get("dataset_id", ""),
                        f"{len(bar_map)} 个净值日",
                    )
            if not bar_map:
                gaps.append(
                    f"{target['name']}({sym}) 基金净值暂缺（{res.get('error') or '无数据'}）"
                )
            return sym, bar_map, meta, res.get("provider", "")

        if atype == "index":
            bar_map, meta, provider = await _fetch_index_bars(sym, target["name"])
            if not bar_map:
                gaps.append(
                    f"{target['name']}({sym}) 指数行情暂缺（{meta.get('error') or '无数据'}）"
                )
            return sym, bar_map, meta, provider

        # Default: Stock K-line
        res = await _call_datahub(
            datahub,
            session_id=session_id,
            tool_name="get_stock_kline",
            raw_args={
                "asset": sym,
                "start_date": start_str,
                "end_date": kline_end_str,
                "adjustment": "qfq" if market == "CN" else "none",
            },
            max_rows=6000,
            timeout_seconds=_PRIMARY_CALL_TIMEOUT_SECONDS,
        )
        if res["ok"]:
            _collect_bars_from_rows(res["rows"], bar_map, meta)
            if bar_map:
                _record_source(
                    f"{target['name']}({sym}) 日线行情 ({start_str}~{kline_end_str})",
                    res.get("provider", ""),
                    res.get("dataset_id", ""),
                    f"{len(bar_map)} 个交易日",
                )
        if not bar_map:
            gaps.append(f"{target['name']}({sym}) 历史行情暂缺（{res.get('error') or '无数据'}）")
        return sym, bar_map, meta, res.get("provider", "")

    # Single-flight gate for CN akshare/tinysoft upstream calls so we never trip
    # `tinysoft_provider_busy` or `datahub_akshare_incomplete`.
    cn_market_sem = asyncio.Semaphore(1)
    baostock_sem = asyncio.Semaphore(1)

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
        cn_indices = [
            t["symbol"] for t in targets if t["asset_type"] == "index" and t["market"] == "CN"
        ]
        fx_targets = [t["symbol"] for t in targets if t["asset_type"] == "fx"]

        cn_jobs: list[tuple[str, dict[str, Any], str]] = []
        # Single-asset CN quote calls unlock `tinysoft` pe_ttm/pb_mrq/ps_ttm/market_cap,
        # and MUST execute sequentially to avoid tripping `tinysoft_provider_busy`.
        for sym in cn_stocks:
            cn_jobs.append(
                (
                    "get_stock_quote",
                    {
                        "assets": [sym],
                        "indexes": "price,pe_ttm,pb,pb_mrq,ps_ttm,total_shares,market_cap,turnover_rate_pct",
                    },
                    f"{sym} A股实时快照",
                )
            )
        if cn_indices:
            cn_jobs.append(("get_index_quote", {"assets": cn_indices}, "指数实时快照"))

        other_jobs: list[tuple[str, dict[str, Any], str]] = []
        if hk_stocks:
            other_jobs.append(
                (
                    "get_stock_quote",
                    {"assets": hk_stocks, "view": "tencent_overseas"},
                    "港股实时快照",
                )
            )
        if us_stocks:
            other_jobs.append(
                (
                    "get_stock_quote",
                    {"assets": us_stocks, "view": "tencent_overseas"},
                    "美股实时快照",
                )
            )
        for fx_sym in fx_targets:
            other_jobs.append(("get_index_quote", {"index": fx_sym}, f"{fx_sym} 实时汇率快照"))

        def _ingest_quote_result(label: str, res: Any) -> None:
            if isinstance(res, Exception) or not isinstance(res, dict) or not res.get("ok"):
                return
            provider_name = str(res.get("provider") or "")
            _record_source(
                label,
                provider_name,
                res.get("dataset_id", ""),
                f"{len(res['rows'])} 只标的",
            )
            for row in res["rows"]:
                sym = _normalize_symbol_key(
                    row.get("asset")
                    or row.get("symbol")
                    or row.get("index_id")
                    or row.get("code")
                    or ""
                )
                if sym:
                    enriched_row = dict(row)
                    enriched_row["_provider"] = provider_name
                    quote_map[sym] = enriched_row

        async def _run_cn_quotes_seq() -> None:
            async with cn_market_sem:
                for tool, args, label in cn_jobs:
                    res = await _call_datahub(
                        datahub,
                        session_id=session_id,
                        tool_name=tool,
                        raw_args=args,
                        max_rows=50,
                        timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
                    )
                    _ingest_quote_result(label, res)

        async def _run_other_quotes() -> None:
            if not other_jobs:
                return
            results = await asyncio.gather(
                *[
                    _call_datahub(
                        datahub,
                        session_id=session_id,
                        tool_name=tool,
                        raw_args=args,
                        max_rows=50,
                        timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
                    )
                    for tool, args, _ in other_jobs
                ],
                return_exceptions=True,
            )
            for (_, _, label), res in zip(other_jobs, results, strict=False):
                _ingest_quote_result(label, res)

        await asyncio.gather(_run_cn_quotes_seq(), _run_other_quotes())
        return quote_map

    async def _fetch_primary_financials(target: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        """Phase 1 financials: non-akshare/tinysoft sources (`ext_eastmoney` highlights & overseas ratios/cf)."""
        sym = target["symbol"]
        if target["asset_class"] != "stock":
            return sym, {}
        if target["market"] == "CN":
            hl_res = await _call_datahub(
                datahub,
                session_id=session_id,
                tool_name="get_stock_financials",
                raw_args={"asset": sym, "dataset": "financial_highlights"},
                max_rows=40,
                timeout_seconds=_PRIMARY_CALL_TIMEOUT_SECONDS,
            )
            parsed: dict[str, Any] = {}
            if isinstance(hl_res, dict) and hl_res.get("ok"):
                parsed = _extract_cn_financials(hl_res["rows"], cutoff_date=cutoff_str)
                if parsed:
                    _record_source(
                        f"{target['name']}({sym}) 财务摘要",
                        hl_res.get("provider", ""),
                        hl_res.get("dataset_id", ""),
                        f"报告期 {parsed.get('report_date') or '--'}",
                    )
            return sym, parsed

        # Overseas stocks (HK / US)
        ratios_coro = _call_datahub(
            datahub,
            session_id=session_id,
            tool_name="get_stock_financials",
            raw_args={"asset": sym, "dataset": "ratios", "periods": 4},
            max_rows=20,
            timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
        )
        cf_coro = _call_datahub(
            datahub,
            session_id=session_id,
            tool_name="get_stock_financials",
            raw_args={"asset": sym, "dataset": "cash_flow", "periods": 4},
            max_rows=20,
            timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
        )
        ratios_res, cf_res = await asyncio.gather(ratios_coro, cf_coro, return_exceptions=True)
        parsed = {}
        if isinstance(ratios_res, dict) and ratios_res.get("ok"):
            parsed = _extract_overseas_financials(ratios_res["rows"], cutoff_date=cutoff_str)
            if parsed:
                _record_source(
                    f"{target['name']}({sym}) 海外财务比率",
                    ratios_res.get("provider", ""),
                    ratios_res.get("dataset_id", ""),
                    f"报告期 {parsed.get('report_date') or '--'}",
                )
        if isinstance(cf_res, dict) and cf_res.get("ok"):
            cf_parsed = _extract_overseas_cashflow(cf_res["rows"], cutoff_date=cutoff_str)
            if cf_parsed.get("ocf_raw") is not None:
                parsed["ocf_raw"] = cf_parsed["ocf_raw"]
            if (
                cf_parsed.get("ocf_to_net_profit") is not None
                and parsed.get("ocf_to_net_profit") is None
            ):
                parsed["ocf_to_net_profit"] = cf_parsed["ocf_to_net_profit"]
        return sym, parsed

    async def _enrich_cn_financials_secondary(
        target: dict[str, Any],
        parsed: dict[str, Any],
    ) -> dict[str, Any]:
        """Phase 2 CN financial enrichment (`indicators` via akshare + `profitability`/`cash_flow` via baostock)."""
        sym = target["symbol"]
        if target["asset_class"] != "stock" or target["market"] != "CN":
            return parsed

        async with cn_market_sem:
            ind_res = await _call_datahub(
                datahub,
                session_id=session_id,
                tool_name="get_stock_financials",
                raw_args={"asset": sym, "dataset": "indicators", "periods": 8},
                max_rows=16,
                timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
            )
        if isinstance(ind_res, dict) and ind_res.get("ok"):
            ind_supp = _extract_cn_indicators_supplement(ind_res["rows"], cutoff_date=cutoff_str)
            if ind_supp:
                for key in (
                    "debt_to_asset_pct",
                    "bps",
                    "ocf_per_share",
                    "ocf_raw",
                    "gross_margin_pct",
                    "net_margin_pct",
                    "roe_pct",
                ):
                    if ind_supp.get(key) is not None and parsed.get(key) is None:
                        parsed[key] = ind_supp[key]
                _record_source(
                    f"{target['name']}({sym}) 核心财务指标",
                    ind_res.get("provider", ""),
                    ind_res.get("dataset_id", ""),
                    "资产负债率 / 每股净资产 / 现金流",
                )

        # WorkDisk `financial_records_pit` (`eastmoney_pit_cpd`) lacks balance-sheet debt ratio;
        # enrich real `资产负债率` from DataHub `akshare` THS `stock_financial_abstract_ths` with bounded TTL cache.
        if parsed.get("debt_to_asset_pct") is None:
            debt_cache_key = (sym, str(parsed.get("report_date") or cutoff_str))
            now_mono = time.monotonic()
            cached_debt = _CN_DEBT_RATIO_CACHE.get(debt_cache_key)
            if cached_debt is not None and (now_mono - cached_debt[1]) < _DEBT_CACHE_TTL_SECONDS:
                parsed["debt_to_asset_pct"] = cached_debt[0]
            elif callable(getattr(datahub, "execute_internal_business_query", None)):
                ths_query = BusinessQuery(
                    capability="financials",
                    source="akshare",
                    allow_fallback=False,
                    parameters={"asset": sym, "statements": ["indicators"], "periods": 8},
                    refresh=True,
                )
                try:
                    async with cn_market_sem:
                        ths_out = await asyncio.wait_for(
                            datahub.execute_internal_business_query(
                                session_id, f"cmp-ths-{uuid4().hex[:8]}", ths_query
                            ),
                            timeout=_SECONDARY_CALL_TIMEOUT_SECONDS,
                        )
                except (
                    TimeoutError,
                    StoreError,
                    OSError,
                    ValueError,
                    TypeError,
                    RuntimeError,
                ) as exc:
                    log.debug("compare_prefetch_ths_debt_skipped", symbol=sym, error=str(exc))
                    ths_out = None
                if isinstance(ths_out, dict) and str(ths_out.get("status") or "").lower() not in {
                    "failed",
                    "error",
                    "quiet_hours",
                }:
                    ths_rows: list[dict[str, Any]] = []
                    ths_ds_id = str(ths_out.get("dataset_id") or "")
                    if ths_ds_id and callable(getattr(datahub, "rows", None)):
                        try:
                            page = datahub.rows(session_id, ths_ds_id, 0, 16)
                            items = page.get("items") if isinstance(page, dict) else None
                            if isinstance(items, list):
                                ths_rows = [r for r in items if isinstance(r, dict)]
                        except (StoreError, OSError, ValueError, TypeError, RuntimeError):
                            ths_rows = []
                    if not ths_rows and isinstance(ths_out.get("sample"), list):
                        ths_rows = [r for r in ths_out["sample"] if isinstance(r, dict)]
                    if ths_rows:
                        ths_supp = _extract_cn_indicators_supplement(
                            ths_rows, cutoff_date=cutoff_str
                        )
                        debt_val = ths_supp.get("debt_to_asset_pct")
                        if debt_val is not None:
                            parsed["debt_to_asset_pct"] = debt_val
                            if len(_CN_DEBT_RATIO_CACHE) >= _DEBT_CACHE_MAX_ENTRIES:
                                _CN_DEBT_RATIO_CACHE.clear()
                            _CN_DEBT_RATIO_CACHE[debt_cache_key] = (debt_val, now_mono)
                            _record_source(
                                f"{target['name']}({sym}) 资产负债率 (同花顺摘要)",
                                str(ths_out.get("provider") or ths_out.get("source") or "akshare"),
                                ths_ds_id,
                                f"资产负债率 {debt_val:.2f}%",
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
                    timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
                )
                cf_res = await _call_datahub(
                    datahub,
                    session_id=session_id,
                    tool_name="get_stock_financials",
                    raw_args={
                        "asset": sym,
                        "dataset": "cash_flow",
                        "periods": [report_period],
                    },
                    max_rows=10,
                    timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
                )
            if prof_res["ok"]:
                supp = _extract_cn_profitability_supplement(prof_res["rows"])
                for key in ("gross_margin_pct", "net_margin_pct", "roe_pct"):
                    if supp.get(key) is not None and parsed.get(key) is None:
                        parsed[key] = supp[key]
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
            if cf_res["ok"]:
                cf_supp = _extract_cn_cashflow_supplement(cf_res["rows"])
                if cf_supp.get("ocf_to_net_profit") is not None:
                    parsed["ocf_to_net_profit"] = cf_supp["ocf_to_net_profit"]
                    _record_source(
                        f"{target['name']}({sym}) 现金流质量 ({report_period})",
                        cf_res.get("provider", ""),
                        cf_res.get("dataset_id", ""),
                        "收现比 CFOToNP",
                    )

        if not parsed:
            gaps.append(f"{target['name']}({sym}) 财务摘要暂缺")
        return parsed

    async def _fetch_consensus(target: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        sym = target["symbol"]
        if target["asset_class"] != "stock" or target["market"] != "CN":
            return sym, {}
        res = await _call_datahub(
            datahub,
            session_id=session_id,
            tool_name="get_stock_consensus",
            raw_args={"asset": sym, "view": "expect"},
            max_rows=10,
            timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
        )
        if not res["ok"]:
            return sym, {}
        parsed = _extract_consensus_expect(
            res["rows"], cutoff_date=cutoff_str, is_historical_pit=is_historical_pit
        )
        if parsed:
            _record_source(
                f"{target['name']}({sym}) 一致预期",
                res.get("provider", ""),
                res.get("dataset_id", ""),
                f"FY{parsed['fy1']} 一致预期",
            )
        return sym, parsed

    async def _fetch_flow_margin(target: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        """Phase 2 CN flow & margin enrichment, strictly serialized behind `cn_market_sem`."""
        sym = target["symbol"]
        if target["asset_class"] != "stock" or target["market"] != "CN":
            return sym, {}
        flow_start = (kline_end_dt - timedelta(days=_FLOW_LOOKBACK_CAL_DAYS)).isoformat()
        async with cn_market_sem:
            ff_res = await _call_datahub(
                datahub,
                session_id=session_id,
                tool_name="get_stock_flow_margin",
                raw_args={
                    "asset": sym,
                    "dataset": "fund_flow",
                    "start_date": flow_start,
                    "end_date": kline_end_str,
                },
                max_rows=60,
                timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
            )
            mg_res = await _call_datahub(
                datahub,
                session_id=session_id,
                tool_name="get_stock_flow_margin",
                raw_args={
                    "asset": sym,
                    "dataset": "margin_trading",
                    "start_date": flow_start,
                    "end_date": kline_end_str,
                },
                max_rows=60,
                timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
            )
        out: dict[str, Any] = {}
        if isinstance(ff_res, dict) and ff_res.get("ok"):
            valid_nets: list[float] = []
            for row in ff_res["rows"]:
                d = _extract_date_str(row)
                if d and d > cutoff_str:
                    continue
                net = _safe_float(
                    row.get("main_net")
                    if row.get("main_net") is not None
                    else row.get("main_force_inflow")
                )
                if net is not None:
                    valid_nets.append(net)
            if valid_nets:
                out["net_inflow_yi"] = round(sum(valid_nets) / 1e8, 2)
                _record_source(
                    f"{target['name']}({sym}) 主力资金流 ({flow_start}~{kline_end_str})",
                    ff_res.get("provider", ""),
                    ff_res.get("dataset_id", ""),
                    f"{len(valid_nets)} 日累计",
                )
        if isinstance(mg_res, dict) and mg_res.get("ok"):
            dated_mg: list[tuple[str, float]] = []
            for row in mg_res["rows"]:
                d = _extract_date_str(row) or ""
                if d and d > cutoff_str:
                    continue
                bal = _safe_float(
                    row.get("financing_balance")
                    if row.get("financing_balance") is not None
                    else row.get("margin_balance")
                )
                if bal is not None and bal > 0:
                    dated_mg.append((d, bal))
            if dated_mg:
                dated_mg.sort(key=lambda pair: pair[0], reverse=True)
                out["margin_balance_yi"] = round(dated_mg[0][1] / 1e8, 2)
                _record_source(
                    f"{target['name']}({sym}) 融资余额",
                    mg_res.get("provider", ""),
                    mg_res.get("dataset_id", ""),
                    f"截至 {dated_mg[0][0] or kline_end_str}",
                )
        return sym, out

    async def _fetch_fund_profile(target: dict[str, Any]) -> tuple[str, dict[str, Any]]:
        sym = target["symbol"]
        if target["asset_class"] not in {"etf", "fund"}:
            return sym, {}
        code6 = sym.split(".")[0]
        res = await _call_datahub(
            datahub,
            session_id=session_id,
            tool_name="get_fund_detail",
            raw_args={"code": code6, "dataset": "profile"},
            max_rows=50,
            timeout_seconds=_SECONDARY_CALL_TIMEOUT_SECONDS,
        )
        if not res["ok"]:
            return sym, {}
        parsed = _extract_fund_profile(res["rows"])
        if any(v is not None for v in parsed.values()):
            _record_source(
                f"{target['name']}({sym}) 基金概况",
                res.get("provider", ""),
                res.get("dataset_id", ""),
                "规模 / 费率 / 跟踪标的 / 基金经理",
            )
        return sym, parsed

    # Batch read-through from Option-A local lake when prefetching multiple CN A-share/index symbols
    # (eliminates N+1 SQLite queries while preserving exact output schema and per-symbol fallback).
    prefetched_lake_bars: dict[str, tuple[dict[str, dict[str, Any]], dict[str, Any], str]] = {}
    prefetched_lake_benchmark: tuple[dict[str, dict[str, Any]], dict[str, Any], str] | None = None

    def _lake_batch_rows_cover_window(rows: list[dict[str, Any]]) -> bool:
        present = [d for row in rows if (d := _extract_date_str(row)) and d <= cutoff_str]
        if len(present) < 2:
            return False
        try:
            first_dt = date.fromisoformat(min(present))
            last_dt = date.fromisoformat(max(present))
        except ValueError:
            return False
        if (kline_end_dt - last_dt).days > 10:
            return False
        return not (span_days > 20 and (first_dt - start_dt).days > 14 and len(present) < 10)

    async def _try_batch_prefetch_cn_lake() -> None:
        nonlocal prefetched_lake_benchmark
        from ..tenant_policy import local_data_bridge_required

        if local_data_bridge_required():
            return
        local_reader = getattr(datahub, "local_reader", None) or getattr(
            research_service, "local_reader", None
        )
        batch_fn = getattr(local_reader, "read_bars_batch", None)
        if (
            local_reader is None
            or not callable(batch_fn)
            or not getattr(local_reader, "enabled", True)
        ):
            return

        cn_stock_targets = [
            t for t in targets if t["market"] == "CN" and t["asset_type"] == "stock"
        ]
        cn_index_targets = [
            t for t in targets if t["market"] == "CN" and t["asset_type"] == "index"
        ]
        bm_is_cn_index = bool(
            requested_benchmark
            and requested_benchmark.endswith((".SH", ".SZ", ".BJ", ".CSI", ".CNI", ".SI"))
        )
        total_eligible = (
            len(cn_stock_targets) + len(cn_index_targets) + (1 if bm_is_cn_index else 0)
        )
        if total_eligible < 2:
            return

        lake_as_of = cutoff_str if is_historical_pit else None
        try:
            if cn_stock_targets:
                stock_syms = [t["symbol"] for t in cn_stock_targets]
                stock_batch = await asyncio.to_thread(
                    batch_fn,
                    stock_syms,
                    start_str,
                    kline_end_str,
                    adjust="qfq",
                    as_of=lake_as_of,
                    asset_types=("stock",),
                )
                if isinstance(stock_batch, dict):
                    for target in cn_stock_targets:
                        sym = target["symbol"]
                        rows = stock_batch.get(sym)
                        if isinstance(rows, list) and _lake_batch_rows_cover_window(rows):
                            bmap: dict[str, dict[str, Any]] = {}
                            bmeta: dict[str, Any] = {}
                            _collect_bars_from_rows(rows, bmap, bmeta)
                            if bmap:
                                prov = str(rows[-1].get("source") or "unified_lake")
                                _record_source(
                                    f"{target['name']}({sym}) 日线行情 ({start_str}~{kline_end_str})",
                                    prov,
                                    "",
                                    f"{len(bmap)} 个交易日",
                                )
                                prefetched_lake_bars[sym] = (bmap, bmeta, prov)

            index_syms: list[str] = [t["symbol"] for t in cn_index_targets]
            if bm_is_cn_index and requested_benchmark and requested_benchmark not in index_syms:
                index_syms.append(requested_benchmark)
            if index_syms:
                idx_batch = await asyncio.to_thread(
                    batch_fn,
                    index_syms,
                    start_str,
                    kline_end_str,
                    adjust="none",
                    as_of=lake_as_of,
                    asset_types=("benchmark", "sw1", "global_index", "index"),
                )
                if isinstance(idx_batch, dict):
                    for target in cn_index_targets:
                        sym = target["symbol"]
                        rows = idx_batch.get(sym)
                        if isinstance(rows, list) and _lake_batch_rows_cover_window(rows):
                            bmap = {}
                            bmeta = {}
                            _collect_bars_from_rows(rows, bmap, bmeta)
                            if bmap:
                                prov = str(rows[-1].get("source") or "unified_lake")
                                _record_source(
                                    f"{target['name']}({sym}) 指数日线 ({start_str}~{kline_end_str})",
                                    prov,
                                    "",
                                    f"{len(bmap)} 个交易日",
                                )
                                prefetched_lake_bars[sym] = (bmap, bmeta, prov)
                    if bm_is_cn_index and requested_benchmark:
                        bm_rows = idx_batch.get(requested_benchmark)
                        if isinstance(bm_rows, list) and _lake_batch_rows_cover_window(bm_rows):
                            bm_map: dict[str, dict[str, Any]] = {}
                            bm_meta: dict[str, Any] = {}
                            _collect_bars_from_rows(bm_rows, bm_map, bm_meta)
                            if bm_map:
                                bm_name = _BENCHMARK_DISPLAY_NAMES.get(
                                    requested_benchmark, requested_benchmark
                                )
                                prov = str(bm_rows[-1].get("source") or "unified_lake")
                                _record_source(
                                    f"{bm_name}({requested_benchmark}) 指数日线 ({start_str}~{kline_end_str})",
                                    prov,
                                    "",
                                    f"{len(bm_map)} 个交易日",
                                )
                                prefetched_lake_benchmark = (bm_map, bm_meta, prov)
        except (OSError, ValueError, TypeError, RuntimeError) as exc:
            log.warning("compare_prefetch_lake_batch_failed", error=str(exc))

    await _try_batch_prefetch_cn_lake()

    async def _fetch_kline_guarded(
        target: dict[str, Any],
    ) -> tuple[str, dict[str, dict[str, Any]], dict[str, Any], str]:
        sym = target["symbol"]
        if sym in prefetched_lake_bars:
            bmap, bmeta, prov = prefetched_lake_bars[sym]
            return sym, bmap, bmeta, prov
        if target["market"] == "CN" and target["asset_type"] in {"stock", "index", "etf"}:
            async with cn_market_sem:
                return await _fetch_kline(target)
        return await _fetch_kline(target)

    async def _fetch_benchmark_guarded() -> tuple[dict[str, dict[str, Any]], dict[str, Any], str]:
        if not requested_benchmark:
            return {}, {}, ""
        if prefetched_lake_benchmark is not None:
            return prefetched_lake_benchmark
        bm_name = _BENCHMARK_DISPLAY_NAMES.get(requested_benchmark, requested_benchmark)
        if requested_benchmark.endswith((".SH", ".SZ", ".BJ")):
            async with cn_market_sem:
                return await _fetch_index_bars(requested_benchmark, bm_name)
        return await _fetch_index_bars(requested_benchmark, bm_name)

    # Phase 1: Primary K-lines + Benchmark (CN serialized on `cn_market_sem`),
    # concurrently with non-conflicting providers (Eastmoney highlights, overseas financials,
    # Eastmoney fund profile, Zhiqiu consensus).
    (
        kline_results,
        primary_fin_results,
        consensus_results,
        fund_profile_results,
        benchmark_res,
    ) = await asyncio.gather(
        asyncio.gather(*[_fetch_kline_guarded(t) for t in targets], return_exceptions=True),
        asyncio.gather(*[_fetch_primary_financials(t) for t in targets], return_exceptions=True),
        asyncio.gather(*[_fetch_consensus(t) for t in targets], return_exceptions=True),
        asyncio.gather(*[_fetch_fund_profile(t) for t in targets], return_exceptions=True),
        _fetch_benchmark_guarded(),
    )

    fin_map: dict[str, dict[str, Any]] = {}
    for item in primary_fin_results:
        if isinstance(item, tuple) and len(item) == 2 and item[1]:
            fin_map[item[0]] = item[1]

    # Phase 2: Secondary CN vendor enrichments (quotes, indicators/profitability/cash_flow,
    # flow/margin) run strictly AFTER primary K-lines complete and serialized on `cn_market_sem`,
    # eliminating `tinysoft_provider_busy` and `datahub_akshare_incomplete` bursts.
    quote_map = await _fetch_quotes()
    for t in targets:
        if t["asset_class"] == "stock" and t["market"] == "CN":
            enriched = await _enrich_cn_financials_secondary(t, fin_map.get(t["symbol"]) or {})
            if enriched:
                fin_map[t["symbol"]] = enriched

    flow_map: dict[str, dict[str, Any]] = {}
    for t in targets:
        if t["asset_class"] == "stock" and t["market"] == "CN":
            sym_f, flow_data = await _fetch_flow_margin(t)
            if flow_data:
                flow_map[sym_f] = flow_data

    bar_maps: dict[str, dict[str, dict[str, Any]]] = {}
    bar_meta_map: dict[str, dict[str, Any]] = {}
    price_maps: dict[str, dict[str, float]] = {}
    for item in kline_results:
        if isinstance(item, tuple) and len(item) == 4:
            sym, bmap, bmeta, _ = item
            bar_meta_map[sym] = bmeta
            if bmap:
                bar_maps[sym] = bmap
                price_maps[sym] = {d: row["close"] for d, row in bmap.items()}

    consensus_map: dict[str, dict[str, Any]] = {}
    for item in consensus_results:
        if isinstance(item, tuple) and len(item) == 2 and item[1]:
            consensus_map[item[0]] = item[1]

    fund_profile_map: dict[str, dict[str, Any]] = {}
    for item in fund_profile_results:
        if isinstance(item, tuple) and len(item) == 2 and item[1]:
            fund_profile_map[item[0]] = item[1]

    if not price_maps and not quote_map and not fin_map and not fund_profile_map:
        return None

    aligned_dates, aligned_prices, alignment_mode = _align_price_maps(price_maps)
    daily_returns_by_symbol: dict[str, list[float]] = {
        sym: _compute_daily_returns(prices)
        for sym, prices in aligned_prices.items()
        if len(prices) >= 2
    }

    target_symbols = [t["symbol"] for t in targets]
    if requested_base and requested_base in target_symbols:
        base_symbol: str | None = requested_base
    else:
        base_symbol = target_symbols[0] if target_symbols else None
    base_returns = daily_returns_by_symbol.get(base_symbol or "") or []

    sample_idxs = _downsample_indices(len(aligned_dates), _MAX_CHART_POINTS)
    benchmark_payload: dict[str, Any] | None = None
    bm_aligned_prices: list[float | None] = []
    if requested_benchmark:
        bm_bmap, bm_meta, _ = benchmark_res
        bm_name = _BENCHMARK_DISPLAY_NAMES.get(requested_benchmark, requested_benchmark)
        if bm_bmap and aligned_dates:
            bm_pmap = {d: row["close"] for d, row in bm_bmap.items()}
            benchmark_payload, bm_aligned_prices = _align_benchmark_to_dates(
                aligned_dates,
                sample_idxs,
                bm_pmap,
                symbol=requested_benchmark,
                name=bm_name,
            )
            if (
                benchmark_payload is not None
                and benchmark_payload["trading_days"] < len(aligned_dates) * 0.75
            ):
                gaps.append(
                    f"基准 {bm_name}({requested_benchmark}) 数据源仅覆盖 "
                    f"{benchmark_payload['start_date']} 至 {benchmark_payload['end_date']}"
                    f"（{benchmark_payload['trading_days']} 个交易日）"
                )
        if benchmark_payload is None:
            gaps.append(
                f"基准 {bm_name}({requested_benchmark}) 行情暂缺（{bm_meta.get('error') or '无数据'}）"
            )

    nav_by_symbol: dict[str, list[float]] = {}
    asset_summaries: list[dict[str, Any]] = []

    for target in targets:
        sym = target["symbol"]
        asset_class = target["asset_class"]
        is_stock = asset_class == "stock"
        is_fund = asset_class in {"etf", "fund"}

        q = quote_map.get(sym) or {}
        q_provider = str(q.get("_provider") or "").lower()
        fin = fin_map.get(sym) or {}
        cons = consensus_map.get(sym) or {}
        flow = flow_map.get(sym) or {}
        fprof = fund_profile_map.get(sym) or {}
        bmap = bar_maps.get(sym) or {}
        bmeta = bar_meta_map.get(sym) or {}

        display_name = target["name"]
        if display_name == sym and isinstance(q.get("name"), str) and q["name"].strip():
            display_name = q["name"].strip()

        def_currency, def_unit = _default_currency_and_unit(
            sym, target["market"], target["asset_type"], asset_class
        )
        currency = str(q.get("currency") or bmeta.get("currency") or def_currency)
        unit = str(bmeta.get("unit") or def_unit)

        prices = aligned_prices.get(sym) or []
        analytics = (
            _compute_series_analytics(
                aligned_dates, prices, rf_annual=DEFAULT_RISK_FREE_RATE_ANNUAL
            )
            if prices
            else {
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
        )
        if analytics["nav_series"]:
            nav_by_symbol[sym] = analytics["nav_series"]

        fallback_last_close = (
            prices[-1]
            if prices
            else (price_maps[sym][max(price_maps[sym])] if price_maps.get(sym) else None)
        )
        # Note: tinysoft snapshot returns price in `close`, other providers in `price`
        latest_price = (
            _safe_float(q.get("price") if q.get("price") is not None else q.get("close"))
            if q
            else None
        )
        if latest_price is None:
            latest_price = fallback_last_close
        change_pct = _safe_float(q.get("change_pct")) if q else None
        if change_pct is None and bmap:
            latest_bar = bmap.get(max(bmap.keys()))
            if isinstance(latest_bar, dict):
                change_pct = _safe_float(latest_bar.get("change_pct"))
        if change_pct is None:
            change_pct = analytics["last_day_change_pct"]

        # Liquidity metrics computed strictly from real K-line bars
        bar_dates_for_liq = (
            [d for d in aligned_dates if d in bmap] if aligned_dates else sorted(bmap.keys())
        )
        valid_amts = [
            bmap[d]["amount"]
            for d in bar_dates_for_liq
            if isinstance(bmap[d].get("amount"), (int, float)) and bmap[d]["amount"] > 0
        ]
        avg_daily_amount_yi = (
            round((sum(valid_amts) / len(valid_amts)) / 1e8, 2) if valid_amts else None
        )
        valid_trs = [
            bmap[d]["turnover_rate_pct"]
            for d in bar_dates_for_liq
            if isinstance(bmap[d].get("turnover_rate_pct"), (int, float))
            and bmap[d]["turnover_rate_pct"] > 0
        ]
        period_turnover_pct = round(sum(valid_trs) / len(valid_trs), 2) if valid_trs else None

        # Stock-only valuation, consensus & financial quality (strictly None for non-stocks)
        mcap_yi: float | None = None
        pe_ttm: float | None = None
        pb: float | None = None
        ps_ttm: float | None = None
        dividend_yield_pct: float | None = None
        forward_pe: float | None = None
        consensus_growth_pct: float | None = None
        peg: float | None = None
        rev_yi: float | None = None
        np_yi: float | None = None
        ocf_yi: float | None = None
        ocf_to_np: float | None = None
        debt_to_asset_pct: float | None = None

        if is_stock:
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
            if raw_mcap is not None and raw_mcap > 0 and q_provider == "tinysoft":
                # tinysoft returns market_cap in 万元 -> convert to 元
                raw_mcap *= 1e4

            total_share = _safe_float(fin.get("total_share")) or (
                _safe_float(q.get("total_shares")) if q else None
            )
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

            pb = (
                _safe_float(q.get("pb") if q.get("pb") is not None else q.get("pb_mrq"))
                if q
                else None
            )
            if pb is None:
                pb = _safe_float(fin.get("pb"))
            bps = _safe_float(fin.get("bps"))
            if pb is None and latest_price and latest_price > 0 and bps and bps > 0:
                pb = round(latest_price / bps, 2)

            ps_ttm = _safe_float(q.get("ps_ttm")) if q else None
            if ps_ttm is None:
                ps_ttm = _safe_float(fin.get("ps_ttm"))
            rev_ttm = _safe_float(fin.get("revenue_ttm"))
            if ps_ttm is None and raw_mcap and raw_mcap > 0 and rev_ttm and rev_ttm > 0:
                ps_ttm = round(raw_mcap / rev_ttm, 2)

            # Strictly real dividend yield only (never proxied by payout ratio)
            dividend_yield_pct = (
                _safe_float(
                    q.get("dividend_yield_pct") or q.get("dividend_yield") or q.get("dv_ttm")
                )
                if q
                else None
            )
            if dividend_yield_pct is None:
                dividend_yield_pct = _safe_float(fin.get("dividend_yield_pct"))

            # Forward consensus (CN A-shares via zhiqiu_reports)
            if cons:
                ref_price = latest_price or _safe_float(cons.get("consensus_price"))
                eps_fy1 = _safe_float(cons.get("eps_fy1"))
                eps_fy2 = _safe_float(cons.get("eps_fy2"))
                prof_fy1 = _safe_float(cons.get("profit_fy1"))
                prof_fy2 = _safe_float(cons.get("profit_fy2"))
                if ref_price and ref_price > 0 and eps_fy1 and eps_fy1 > 0:
                    forward_pe = round(ref_price / eps_fy1, 2)
                if eps_fy1 and eps_fy1 > 0 and eps_fy2 is not None:
                    consensus_growth_pct = round(((eps_fy2 / eps_fy1) - 1.0) * 100.0, 2)
                elif prof_fy1 and prof_fy1 > 0 and prof_fy2 is not None:
                    consensus_growth_pct = round(((prof_fy2 / prof_fy1) - 1.0) * 100.0, 2)
                if (
                    forward_pe is not None
                    and forward_pe > 0
                    and consensus_growth_pct is not None
                    and consensus_growth_pct > 0
                ):
                    peg = round(forward_pe / consensus_growth_pct, 2)

            rev_raw = _safe_float(fin.get("revenue"))
            np_raw = _safe_float(fin.get("net_profit"))
            rev_yi = round(rev_raw / 1e8, 2) if rev_raw is not None else None
            np_yi = round(np_raw / 1e8, 2) if np_raw is not None else None

            ocf_raw = _safe_float(fin.get("ocf_raw"))
            ocf_ps = _safe_float(fin.get("ocf_per_share"))
            if ocf_raw is not None:
                ocf_yi = round(ocf_raw / 1e8, 2)
            elif ocf_ps is not None and total_share and total_share > 0:
                ocf_yi = round((ocf_ps * total_share) / 1e8, 2)

            ocf_to_np = _safe_float(fin.get("ocf_to_net_profit"))
            if ocf_to_np is None and ocf_yi is not None and np_yi is not None and np_yi > 0:
                ocf_to_np = round(ocf_yi / np_yi, 2)

            debt_to_asset_pct = _safe_float(fin.get("debt_to_asset_pct"))

        corr_vs_base: float | None = None
        if len(base_returns) >= 5 and sym in daily_returns_by_symbol:
            if sym == base_symbol:
                corr_vs_base = 1.0
            else:
                corr_vs_base = _compute_pearson_corr(base_returns, daily_returns_by_symbol[sym])

        excess_return_pct: float | None = None
        beta_vs_bm: float | None = None
        info_ratio_vs_bm: float | None = None
        if benchmark_payload is not None and prices and bm_aligned_prices:
            excess_return_pct, beta_vs_bm, info_ratio_vs_bm = _compute_benchmark_relative_metrics(
                prices,
                bm_aligned_prices,
                bm_total_return_pct=benchmark_payload.get("total_return_pct"),
            )

        asset_summaries.append(
            {
                "symbol": sym,
                "name": display_name,
                "market": target["market"],
                "asset_type": target["asset_type"],
                "asset_class": asset_class,
                "currency": currency,
                "unit": unit,
                "latest_price": round(latest_price, 2) if latest_price is not None else None,
                "change_pct": round(change_pct, 2) if change_pct is not None else None,
                "period_return_pct": analytics["period_return_pct"],
                "annualized_return_pct": analytics["annualized_return_pct"],
                "annualized_vol_pct": analytics["annualized_vol_pct"],
                "max_drawdown_pct": analytics["max_drawdown_pct"],
                "return_drawdown_ratio": analytics["return_drawdown_ratio"],
                "sharpe_ratio": analytics["sharpe_ratio"],
                "calmar_ratio": analytics["calmar_ratio"],
                "win_rate_pct": analytics["win_rate_pct"],
                "corr_vs_base": corr_vs_base,
                "excess_return_pct": excess_return_pct,
                "beta": beta_vs_bm,
                "information_ratio": info_ratio_vs_bm,
                "avg_daily_amount_yi": avg_daily_amount_yi,
                "period_turnover_pct": period_turnover_pct,
                "net_inflow_yi": flow.get("net_inflow_yi") if is_stock else None,
                "margin_balance_yi": flow.get("margin_balance_yi") if is_stock else None,
                "market_cap_yi": mcap_yi,
                "pe_ttm": round(pe_ttm, 2) if pe_ttm is not None else None,
                "pb": round(pb, 2) if pb is not None else None,
                "ps_ttm": round(ps_ttm, 2) if ps_ttm is not None else None,
                "dividend_yield_pct": (
                    round(dividend_yield_pct, 2) if dividend_yield_pct is not None else None
                ),
                "forward_pe": forward_pe,
                "consensus_growth_pct": consensus_growth_pct,
                "peg": peg,
                # DataHub does not expose daily historical PE/PB series -> strictly None (never fabricated)
                "pe_percentile_3y": None,
                "pb_percentile_3y": None,
                "report_date": fin.get("report_date") if is_stock else None,
                "revenue_yi": rev_yi,
                "net_profit_yi": np_yi,
                "revenue_yoy_pct": fin.get("revenue_yoy_pct") if is_stock else None,
                "net_profit_yoy_pct": fin.get("net_profit_yoy_pct") if is_stock else None,
                "gross_margin_pct": fin.get("gross_margin_pct") if is_stock else None,
                "net_margin_pct": fin.get("net_margin_pct") if is_stock else None,
                "roe_pct": fin.get("roe_pct") if is_stock else None,
                "ocf_yi": ocf_yi,
                "ocf_to_net_profit": round(ocf_to_np, 2) if ocf_to_np is not None else None,
                "debt_to_asset_pct": (
                    round(debt_to_asset_pct, 2) if debt_to_asset_pct is not None else None
                ),
                "fund_aum_yi": fprof.get("fund_aum_yi") if is_fund else None,
                "management_fee_pct": fprof.get("management_fee_pct") if is_fund else None,
                "custody_fee_pct": fprof.get("custody_fee_pct") if is_fund else None,
                "total_fee_pct": fprof.get("total_fee_pct") if is_fund else None,
                "tracking_target": fprof.get("tracking_target") if is_fund else None,
                "fund_benchmark": fprof.get("fund_benchmark") if is_fund else None,
                "fund_manager": fprof.get("fund_manager") if is_fund else None,
            }
        )

    compare_profile = _resolve_compare_profile(asset_summaries)
    annual_returns = _compute_annual_returns(
        aligned_dates, aligned_prices, target_symbols, current_year=today.year
    )
    correlation_matrix = _compute_correlation_matrix(target_symbols, daily_returns_by_symbol)

    pairwise_corr: float | None = None
    if len(asset_summaries) == 2:
        peer_asset = next((a for a in asset_summaries if a["symbol"] != base_symbol), None)
        if peer_asset is not None:
            pairwise_corr = peer_asset.get("corr_vs_base")

    sources_label = " / ".join(providers_seen[:3]) if providers_seen else "DataHub"
    chart_spec = _build_compare_chart_spec(
        assets=asset_summaries,
        aligned_dates=aligned_dates,
        sample_idxs=sample_idxs,
        nav_by_symbol=nav_by_symbol,
        base_symbol=base_symbol,
        benchmark=benchmark_payload,
        window_label=window_label,
        alignment_mode=alignment_mode,
        sources_label=sources_label,
    )
    metrics = _build_metric_rows(
        asset_summaries,
        dimensions=dimensions,
        compare_profile=compare_profile,
        has_benchmark=(benchmark_payload is not None),
    )

    chart_rel_path: str | None = None
    bundle_rel_path: str | None = None
    written_files: list[str] = []
    bundle_payload: dict[str, Any] = {
        "version": 2,
        "compare_profile": compare_profile,
        "window": window,
        "window_label": window_label,
        "start_date": start_str if window == "custom" else None,
        "end_date": cutoff_str if (window == "custom" and custom_end_str) else None,
        "dimensions": dimensions,
        "as_of": as_of or cutoff_str,
        "base_symbol": base_symbol,
        "benchmark_symbol": requested_benchmark,
        "risk_free_rate_pct": round(DEFAULT_RISK_FREE_RATE_ANNUAL * 100.0, 2),
        "pairwise_correlation": pairwise_corr,
        "date_range": {
            "start": aligned_dates[0] if aligned_dates else start_str,
            "end": aligned_dates[-1] if aligned_dates else kline_end_str,
            "trading_days": len(aligned_dates),
            "alignment_mode": alignment_mode,
        },
        "assets": asset_summaries,
        "metrics": metrics,
        "annual_returns": annual_returns,
        "correlation_matrix": correlation_matrix,
        "benchmark": benchmark_payload,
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
