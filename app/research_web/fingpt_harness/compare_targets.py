"""Target/symbol parsing, asset classification, display-name resolution, and row parsers for FinGPT `/compare`."""

from __future__ import annotations

import math
import re
from datetime import date, timedelta
from typing import Any

from core.asset_registry import benchmark_display_names, overseas_index_meta

from .mentions import _FALLBACK_TICKERS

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
_COMMODITY_CHUNK_DAYS = 620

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
