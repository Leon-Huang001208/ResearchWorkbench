"""0-Token Deterministic K-Line Geometry, White-Box Factor & Strict PIT Engine.

Design guarantees:
- 100% real WorkDisk OHLCV / index / macro / ETF share / CSI dividend data
  (custom paths may be injected exclusively via ``DataSourcePaths`` in tests).
- Strict Point-in-Time (PIT) enforcement: whenever ``as_of`` is supplied, ALL
  input series are truncated to ``<= as_of`` (and ``available_at <= as_of`` for
  macro / ETF share series) BEFORE any indicator, pivot, BOS, FVG, Order Block,
  timing zone, or historical accuracy calculation runs. ZERO look-ahead.
- Pure deterministic Polars/NumPy computation (<300ms target, 0 LLM tokens).
"""

from __future__ import annotations

import csv
import logging
import math
import re
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

import numpy as np

try:  # Optional fast path when polars is installed
    import polars as pl
except ImportError:  # pragma: no cover - minimal wheel fallback
    pl = None  # type: ignore[assignment]

try:
    import pandas as pd
except ImportError:  # pragma: no cover
    pd = None  # type: ignore[assignment]

log = logging.getLogger(__name__)

DEFAULT_LAKE_BRONZE_DIR = Path("/Volumes/WorkDisk/Data/RWB/a_share_research_lake/lake/bronze")
DEFAULT_CSI_DIVIDEND_CSV = Path(
    "/Volumes/WorkDisk/Data/RWB/hsscsoy-timing/20261223/csi_dividend_daily.csv"
)

ALL_LAYERS: tuple[str, ...] = (
    "timing_zones",
    "support_resistance",
    "bos_points",
    "fvg_zones",
    "order_blocks",
    "ma200",
)

LAYER_LABELS_ZH: dict[str, str] = {
    "timing_zones": "阶段择时带",
    "support_resistance": "支撑阻力",
    "bos_points": "BOS 结构",
    "fvg_zones": "FVG 缺口",
    "order_blocks": "订单块",
    "ma200": "200日线",
}

LAYER_ALIASES: dict[str, str] = {
    "timing_zones": "timing_zones",
    "timing": "timing_zones",
    "regime": "timing_zones",
    "zones": "timing_zones",
    "support_resistance": "support_resistance",
    "sr": "support_resistance",
    "support": "support_resistance",
    "resistance": "support_resistance",
    "bos_points": "bos_points",
    "bos": "bos_points",
    "structure": "bos_points",
    "fvg_zones": "fvg_zones",
    "fvg": "fvg_zones",
    "gap": "fvg_zones",
    "order_blocks": "order_blocks",
    "ob": "order_blocks",
    "orderblock": "order_blocks",
    "ma200": "ma200",
    "ma": "ma200",
    "200d": "ma200",
}

MACRO_SERIES_IDS: tuple[str, ...] = (
    "CN_BOND_10Y",
    "CN_BOND_10Y_2Y",
    "CN_M1_M2_SCISSORS",
    "CN_CAIXIN_PMI_MFG",
    "CN_MARGIN_BALANCE_TOTAL_YI",
    "US_VIX_INDEX",
)

WELL_KNOWN_INDEX_SUFFIX: dict[str, str] = {
    "000300": "000300.SH",
    "000905": "000905.SH",
    "000852": "000852.SH",
    "000016": "000016.SH",
    "000688": "000688.SH",
    "000922": "H00922.CSI",
    "H00922": "H00922.CSI",
    "CSI_DIVIDEND": "H00922.CSI",
    "CSIDIV": "H00922.CSI",
    "399001": "399001.SZ",
    "399006": "399006.SZ",
}

DIVIDEND_LINKED_SYMBOLS: frozenset[str] = frozenset(
    {"H00922.CSI", "000922.CSI", "000922.SH", "515080.SH", "510880.SH", "515180.SH"}
)

_SYMBOL_VALID_RE = re.compile(r"^[A-Z0-9][A-Z0-9._-]{1,30}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_CACHE_LOCK = threading.RLock()
_SYMBOL_BARS_CACHE: OrderedDict[tuple[Any, ...], dict[str, Any] | None] = OrderedDict()
_AUX_CACHE: OrderedDict[tuple[Any, ...], Any] = OrderedDict()
_MAX_SYMBOL_CACHE = 128
_MAX_AUX_CACHE = 32


class KlineAnnotatorError(Exception):
    """Base domain error for the deterministic K-line annotator."""

    def __init__(self, message: str, code: str = "kline_error", status: int = 400) -> None:
        super().__init__(message)
        self.code = code
        self.status = status


class InvalidKlineRequestError(KlineAnnotatorError):
    """Raised when symbol, as_of, lookback, or layer filters are invalid (HTTP 422)."""

    def __init__(self, message: str, code: str = "invalid_kline_request") -> None:
        super().__init__(message, code=code, status=422)


class SymbolNotFoundError(KlineAnnotatorError):
    """Raised when no real OHLCV rows exist for the requested symbol / PIT window (HTTP 404)."""

    def __init__(self, message: str, code: str = "kline_symbol_not_found") -> None:
        super().__init__(message, code=code, status=404)


@dataclass(frozen=True)
class DataSourcePaths:
    """File locations for the real WorkDisk research lake (injectable in unit tests)."""

    bars_daily_raw: Path = DEFAULT_LAKE_BRONZE_DIR / "bars_daily_raw.parquet"
    index_daily_bars: Path = DEFAULT_LAKE_BRONZE_DIR / "index_daily_bars.parquet"
    macro_series_pit: Path = DEFAULT_LAKE_BRONZE_DIR / "macro_series_pit.parquet"
    etf_shares_pit: Path = DEFAULT_LAKE_BRONZE_DIR / "etf_shares_pit.parquet"
    dim_assets: Path = DEFAULT_LAKE_BRONZE_DIR / "dim_assets.parquet"
    csi_dividend_csv: Path = DEFAULT_CSI_DIVIDEND_CSV


DEFAULT_DATA_PATHS = DataSourcePaths()


def clear_data_cache() -> None:
    """Clear in-process mtime-validated caches (useful in tests)."""
    with _CACHE_LOCK:
        _SYMBOL_BARS_CACHE.clear()
        _AUX_CACHE.clear()


def _file_sig(path: Path) -> tuple[str, int, int] | None:
    try:
        st = path.stat()
    except OSError:
        return None
    return (str(path), int(st.st_mtime_ns), int(st.st_size))


def _lru_get(cache: OrderedDict[Any, Any], key: Any) -> tuple[bool, Any]:
    with _CACHE_LOCK:
        if key in cache:
            cache.move_to_end(key)
            return True, cache[key]
    return False, None


def _lru_put(cache: OrderedDict[Any, Any], key: Any, value: Any, max_size: int) -> None:
    with _CACHE_LOCK:
        cache[key] = value
        cache.move_to_end(key)
        while len(cache) > max_size:
            cache.popitem(last=False)


def _finite_round(value: float | None, digits: int = 4) -> float | None:
    if value is None:
        return None
    try:
        fval = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(fval):
        return None
    return round(fval, digits)


def normalize_symbol(raw_symbol: str) -> str:
    """Normalize A-share stock, ETF, and index symbols into canonical ``CODE.EXCH`` form."""
    if not isinstance(raw_symbol, str):
        raise InvalidKlineRequestError("标的代码必须为字符串", "invalid_symbol")
    cleaned = raw_symbol.strip().upper()
    if not cleaned or len(cleaned) > 32 or "/" in cleaned or "\\" in cleaned or ".." in cleaned:
        raise InvalidKlineRequestError(f"非法标的代码：{raw_symbol!r}", "invalid_symbol")
    if not _SYMBOL_VALID_RE.match(cleaned):
        raise InvalidKlineRequestError(f"标的代码格式不支持：{raw_symbol!r}", "invalid_symbol")

    if cleaned in WELL_KNOWN_INDEX_SUFFIX:
        return WELL_KNOWN_INDEX_SUFFIX[cleaned]

    # Prefix exchange formats: SH603919, SH.603919, SZ000001, BJ830799, CSIH00922
    prefix_match = re.match(r"^(SH|SZ|BJ|CSI)[._-]?([A-Z0-9]{5,8})$", cleaned)
    if prefix_match:
        exch, code = prefix_match.group(1), prefix_match.group(2)
        return f"{code}.{exch}"

    # Suffix formats: 603919.SH, 603919.SS, 603919.XSHG, H00922.CSI
    if "." in cleaned:
        parts = cleaned.split(".")
        if len(parts) != 2 or not parts[0] or not parts[1]:
            raise InvalidKlineRequestError(f"非法标的代码：{raw_symbol!r}", "invalid_symbol")
        code, exch = parts[0], parts[1]
        exch_map = {
            "SS": "SH",
            "XSHG": "SH",
            "SH": "SH",
            "XSHE": "SZ",
            "SZ": "SZ",
            "BJ": "BJ",
            "BSE": "BJ",
            "CSI": "CSI",
            "HK": "HK",
            "US": "US",
        }
        mapped_exch = exch_map.get(exch, exch)
        return f"{code}.{mapped_exch}"

    # Bare 6-digit A-share / ETF code inference
    if re.fullmatch(r"\d{6}", cleaned):
        if cleaned.startswith(("5", "6", "9")):
            return f"{cleaned}.SH"
        if cleaned.startswith(("4", "8")):
            return f"{cleaned}.BJ"
        return f"{cleaned}.SZ"

    return cleaned


def validate_as_of(as_of: str | None) -> str | None:
    """Validate optional ``YYYY-MM-DD`` strict PIT cutoff date."""
    if as_of is None:
        return None
    text = as_of.strip()
    if not text:
        return None
    if not _DATE_RE.match(text):
        raise InvalidKlineRequestError(
            f"as_of 日期必须为 YYYY-MM-DD 格式：{as_of!r}", "invalid_as_of"
        )
    try:
        date.fromisoformat(text)
    except ValueError as exc:
        raise InvalidKlineRequestError(
            f"as_of 不是有效日历日期：{as_of!r}", "invalid_as_of"
        ) from exc
    return text


def parse_layers(layers: str | list[str] | tuple[str, ...] | None) -> list[str]:
    """Parse layer filter into canonical layer identifiers, raising 422 on unknown layers."""
    if layers is None:
        return list(ALL_LAYERS)
    raw_items: list[str]
    if isinstance(layers, str):
        text = layers.strip().lower()
        if not text or text == "all":
            return list(ALL_LAYERS)
        raw_items = [part.strip().lower() for part in text.split(",") if part.strip()]
    elif isinstance(layers, (list, tuple)):
        raw_items = [str(item).strip().lower() for item in layers if str(item).strip()]
        if not raw_items or "all" in raw_items:
            return list(ALL_LAYERS)
    else:
        raise InvalidKlineRequestError("layers 参数类型非法", "invalid_layers")

    resolved: list[str] = []
    for item in raw_items:
        canonical = LAYER_ALIASES.get(item)
        if canonical is None:
            raise InvalidKlineRequestError(
                f"未知图层标识：{item!r}；允许值：{', '.join(ALL_LAYERS)}",
                "invalid_layers",
            )
        if canonical not in resolved:
            resolved.append(canonical)
    return resolved


def parse_prompt_instructions(prompt: str | None) -> tuple[list[str], int | None]:
    """Deterministic 0-Token keyword parser for user drawing prompts."""
    if not prompt or not prompt.strip():
        return [], None
    text = prompt.strip().lower()
    matched: list[str] = []

    keyword_rules: list[tuple[str, tuple[str, ...]]] = [
        ("support_resistance", ("支撑", "阻力", "压力", "sr", "support", "resistance")),
        ("fvg_zones", ("缺口", "fvg", "失衡", "gap")),
        ("bos_points", ("bos", "结构", "突破", "跌破", "break")),
        ("order_blocks", ("订单块", "order block", "orderblock", "机构块", "ob+", "ob-")),
        ("timing_zones", ("择时", "阶段", "周期", "宏观", "因子", "timing", "regime")),
        ("ma200", ("200日", "200天", "ma200", "年线", "均线")),
    ]
    for layer_key, words in keyword_rules:
        if any(w in text for w in words):
            matched.append(layer_key)

    # Also match standalone "ob" token without tripping on words like "global"
    if "order_blocks" not in matched and re.search(r"\bob\b", text):
        matched.append("order_blocks")

    lookback_override: int | None = None
    day_match = re.search(r"(?:近|最近|过去)\s*(\d{2,4})\s*(?:日|天|根|bar)", text)
    if day_match:
        val = int(day_match.group(1))
        if 30 <= val <= 1000:
            lookback_override = val
    elif "两年" in text or "2年" in text:
        lookback_override = 500
    elif "一年" in text or "1年" in text:
        lookback_override = 250
    elif "半年" in text:
        lookback_override = 120
    elif "一季" in text or "三个月" in text or "3个月" in text:
        lookback_override = 60

    return matched, lookback_override


# ── Real WorkDisk Data Loaders (Polars primary, Pandas/CSV fallback) ─────────


def _read_parquet_filtered(
    path: Path,
    columns: list[str],
    filter_col: str,
    filter_values: list[str],
) -> list[dict[str, Any]]:
    if not path.is_file():
        return []
    if pl is not None:
        lf = pl.scan_parquet(path)
        schema_names = set(lf.collect_schema().names())
        keep = [c for c in columns if c in schema_names]
        if filter_col not in schema_names or not keep:
            return []
        if len(filter_values) == 1:
            expr = pl.col(filter_col) == filter_values[0]
        else:
            expr = pl.col(filter_col).is_in(filter_values)
        df = lf.select(keep).filter(expr).collect()
        return df.to_dicts()
    if pd is not None:  # pragma: no cover - fallback when polars unavailable
        df_pd = pd.read_parquet(path, columns=columns)
        sub = df_pd[df_pd[filter_col].isin(filter_values)]
        return sub.to_dict(orient="records")
    return []  # pragma: no cover


def _load_asset_meta(symbol: str, paths: DataSourcePaths) -> dict[str, str]:
    sig = _file_sig(paths.dim_assets)
    if sig is None:
        return {}
    cache_key = ("dim_asset", sig, symbol)
    hit, cached = _lru_get(_AUX_CACHE, cache_key)
    if hit:
        return cached
    rows = _read_parquet_filtered(
        paths.dim_assets,
        ["symbol", "name", "asset_type", "sector_sw1", "sector_sw2"],
        "symbol",
        [symbol],
    )
    result: dict[str, str] = {}
    if rows:
        row = rows[0]
        for k in ("name", "asset_type", "sector_sw1", "sector_sw2"):
            v = row.get(k)
            if v is not None and str(v).strip():
                result[k] = str(v).strip()
    _lru_put(_AUX_CACHE, cache_key, result, _MAX_AUX_CACHE)
    return result


def _normalize_bars_rows(
    rows: list[dict[str, Any]],
    *,
    source_name: str,
    default_asset_type: str = "stock",
    default_name: str = "",
) -> dict[str, Any] | None:
    if not rows:
        return None
    by_date: dict[str, dict[str, Any]] = {}
    asset_type = default_asset_type
    name = default_name
    for r in rows:
        td_raw = r.get("trade_date") or r.get("date")
        if td_raw is None:
            continue
        td = str(td_raw)[:10]
        if not _DATE_RE.match(td):
            continue
        try:
            close = float(r["close"])
            if not math.isfinite(close) or close <= 0.0:
                continue
            open_p = float(r["open"]) if r.get("open") is not None else close
            high_p = float(r["high"]) if r.get("high") is not None else max(open_p, close)
            low_p = float(r["low"]) if r.get("low") is not None else min(open_p, close)
            if not (math.isfinite(open_p) and math.isfinite(high_p) and math.isfinite(low_p)):
                continue
            if open_p <= 0.0:
                open_p = close
            high_p = max(high_p, open_p, close)
            low_p = min(low_p, open_p, close)
            vol = float(r["volume"]) if r.get("volume") is not None else 0.0
            if not math.isfinite(vol) or vol < 0.0:
                vol = 0.0
            pct_chg_raw = r.get("pct_chg")
            pct_chg = (
                float(pct_chg_raw)
                if pct_chg_raw is not None and math.isfinite(float(pct_chg_raw))
                else math.nan
            )
            pe_raw = r.get("pe_ttm")
            pe_ttm = (
                float(pe_raw) if pe_raw is not None and math.isfinite(float(pe_raw)) else math.nan
            )
            pb_raw = r.get("pb_mrq")
            pb_mrq = (
                float(pb_raw) if pb_raw is not None and math.isfinite(float(pb_raw)) else math.nan
            )
        except (TypeError, ValueError, KeyError):
            continue
        if r.get("asset_type"):
            asset_type = str(r["asset_type"]).strip()
        if r.get("name"):
            name = str(r["name"]).strip()
        by_date[td] = {
            "trade_date": td,
            "open": open_p,
            "high": high_p,
            "low": low_p,
            "close": close,
            "volume": vol,
            "pct_chg": pct_chg,
            "pe_ttm": pe_ttm,
            "pb_mrq": pb_mrq,
        }
    if not by_date:
        return None
    ordered_dates = sorted(by_date.keys())
    n = len(ordered_dates)
    opens = np.empty(n, dtype=np.float64)
    highs = np.empty(n, dtype=np.float64)
    lows = np.empty(n, dtype=np.float64)
    closes = np.empty(n, dtype=np.float64)
    volumes = np.empty(n, dtype=np.float64)
    pct_chgs = np.empty(n, dtype=np.float64)
    pe_ttms = np.empty(n, dtype=np.float64)
    pb_mrqs = np.empty(n, dtype=np.float64)

    for i, td in enumerate(ordered_dates):
        rec = by_date[td]
        opens[i] = rec["open"]
        highs[i] = rec["high"]
        lows[i] = rec["low"]
        closes[i] = rec["close"]
        volumes[i] = rec["volume"]
        pct_chgs[i] = rec["pct_chg"]
        pe_ttms[i] = rec["pe_ttm"]
        pb_mrqs[i] = rec["pb_mrq"]

    # Fill missing pct_chg causally from prior close
    for i in range(n):
        if not math.isfinite(pct_chgs[i]):
            if i > 0 and closes[i - 1] > 0:
                pct_chgs[i] = (closes[i] - closes[i - 1]) / closes[i - 1] * 100.0
            else:
                pct_chgs[i] = 0.0

    return {
        "dates": ordered_dates,
        "dates_arr": np.array(ordered_dates, dtype="<U10"),
        "open": opens,
        "high": highs,
        "low": lows,
        "close": closes,
        "volume": volumes,
        "pct_chg": pct_chgs,
        "pe_ttm": pe_ttms,
        "pb_mrq": pb_mrqs,
        "asset_type": asset_type,
        "name": name,
        "data_source": source_name,
    }


def _load_csi_dividend_csv(path: Path) -> dict[str, Any] | None:
    sig = _file_sig(path)
    if sig is None:
        return None
    cache_key = ("csi_div_csv", sig)
    hit, cached = _lru_get(_AUX_CACHE, cache_key)
    if hit:
        return cached
    rows: list[dict[str, Any]] = []
    div_yield_map: dict[str, tuple[float, float]] = {}
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                dt = str(row.get("date") or "").strip()[:10]
                if not _DATE_RE.match(dt):
                    continue
                close_s = row.get("csi_div_close") or row.get("close")
                if not close_s:
                    continue
                rows.append(
                    {
                        "trade_date": dt,
                        "open": row.get("open") or close_s,
                        "high": row.get("high") or close_s,
                        "low": row.get("low") or close_s,
                        "close": close_s,
                        "volume": row.get("volume") or 0.0,
                        "asset_type": "benchmark",
                        "name": "中证红利指数",
                    }
                )
                try:
                    dy = (
                        float(row["dividend_yield_pct"])
                        if row.get("dividend_yield_pct")
                        else math.nan
                    )
                    pb = float(row["pb_lf"]) if row.get("pb_lf") else math.nan
                    div_yield_map[dt] = (dy, pb)
                except ValueError:
                    pass
    except OSError as exc:
        log.warning("csi_dividend_csv_read_failed path=%s err=%s", path, exc)
        return None

    parsed = _normalize_bars_rows(
        rows,
        source_name=f"workdisk_csv:{path.name}",
        default_asset_type="benchmark",
        default_name="中证红利指数",
    )
    if parsed is not None:
        ordered = parsed["dates"]
        dy_arr = np.array(
            [div_yield_map.get(d, (math.nan, math.nan))[0] for d in ordered], dtype=np.float64
        )
        pb_arr = np.array(
            [div_yield_map.get(d, (math.nan, math.nan))[1] for d in ordered], dtype=np.float64
        )
        parsed["dividend_yield_pct"] = dy_arr
        parsed["pb_lf"] = pb_arr
    _lru_put(_AUX_CACHE, cache_key, parsed, _MAX_AUX_CACHE)
    return parsed


def _load_symbol_bars(symbol: str, paths: DataSourcePaths) -> dict[str, Any] | None:
    sig_bars = _file_sig(paths.bars_daily_raw)
    sig_idx = _file_sig(paths.index_daily_bars)
    sig_div = _file_sig(paths.csi_dividend_csv)
    cache_key = ("bars", symbol, sig_bars, sig_idx, sig_div)
    hit, cached = _lru_get(_SYMBOL_BARS_CACHE, cache_key)
    if hit:
        return cached

    result: dict[str, Any] | None = None

    # 1. Primary source: bars_daily_raw.parquet (stocks, ETFs, benchmarks)
    if sig_bars is not None:
        rows = _read_parquet_filtered(
            paths.bars_daily_raw,
            [
                "symbol",
                "trade_date",
                "asset_type",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "pct_chg",
                "pe_ttm",
                "pb_mrq",
            ],
            "symbol",
            [symbol],
        )
        if rows:
            result = _normalize_bars_rows(
                rows,
                source_name=f"workdisk_lake:{paths.bars_daily_raw.name}",
            )

    # 2. Secondary source: index_daily_bars.parquet
    if result is None and sig_idx is not None:
        rows = _read_parquet_filtered(
            paths.index_daily_bars,
            [
                "symbol",
                "name",
                "kind",
                "trade_date",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "pct_chg",
            ],
            "symbol",
            [symbol],
        )
        if rows:
            result = _normalize_bars_rows(
                rows,
                source_name=f"workdisk_lake:{paths.index_daily_bars.name}",
                default_asset_type="benchmark",
            )

    # 3. Tertiary source: csi_dividend_daily.csv for CSI Dividend index
    if result is None and symbol in {"H00922.CSI", "000922.CSI", "000922.SH"}:
        result = _load_csi_dividend_csv(paths.csi_dividend_csv)

    if result is not None:
        meta = _load_asset_meta(symbol, paths)
        if meta.get("name") and not result.get("name"):
            result = {**result, "name": meta["name"]}
        if meta.get("asset_type"):
            result = {**result, "asset_type": meta["asset_type"]}
        if meta.get("sector_sw1"):
            result = {**result, "sector_sw1": meta["sector_sw1"]}

    _lru_put(_SYMBOL_BARS_CACHE, cache_key, result, _MAX_SYMBOL_CACHE)
    return result


def _load_macro_pit(paths: DataSourcePaths) -> dict[str, tuple[np.ndarray, np.ndarray]]:
    """Load key macro PIT series keyed by ``series_id -> (avail_dates, values)``."""
    sig = _file_sig(paths.macro_series_pit)
    if sig is None:
        return {}
    cache_key = ("macro_pit", sig)
    hit, cached = _lru_get(_AUX_CACHE, cache_key)
    if hit:
        return cached

    rows = _read_parquet_filtered(
        paths.macro_series_pit,
        ["series_id", "business_date", "available_at", "value"],
        "series_id",
        list(MACRO_SERIES_IDS),
    )
    grouped: dict[str, dict[str, float]] = {}
    for r in rows:
        sid = str(r.get("series_id") or "")
        if not sid:
            continue
        bd = str(r.get("business_date") or "")[:10]
        av = str(r.get("available_at") or bd)[:10]
        if not (_DATE_RE.match(bd) and _DATE_RE.match(av)):
            continue
        # Effective PIT date is max(business_date, available_at) to guarantee zero look-ahead
        eff_date = max(av, bd)
        try:
            val = float(r["value"])
        except (TypeError, ValueError, KeyError):
            continue
        if not math.isfinite(val):
            continue
        grouped.setdefault(sid, {})[eff_date] = val

    out: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    for sid, dmap in grouped.items():
        s_dates = sorted(dmap.keys())
        out[sid] = (
            np.array(s_dates, dtype="<U10"),
            np.array([dmap[d] for d in s_dates], dtype=np.float64),
        )
    _lru_put(_AUX_CACHE, cache_key, out, _MAX_AUX_CACHE)
    return out


def _load_etf_shares_pit(symbol: str, paths: DataSourcePaths) -> dict[str, Any] | None:
    """Load strict PIT ETF share/flow series for ``symbol`` (or ``510300.SH`` broad proxy)."""
    sig = _file_sig(paths.etf_shares_pit)
    if sig is None:
        return None
    cache_key = ("etf_shares", sig, symbol)
    hit, cached = _lru_get(_AUX_CACHE, cache_key)
    if hit:
        return cached

    rows = _read_parquet_filtered(
        paths.etf_shares_pit,
        ["symbol", "trade_date", "available_at", "shares", "est_net_flow_cny", "aum_cny"],
        "symbol",
        [symbol],
    )
    is_proxy = False
    used_symbol = symbol
    if not rows and symbol != "510300.SH":
        rows = _read_parquet_filtered(
            paths.etf_shares_pit,
            ["symbol", "trade_date", "available_at", "shares", "est_net_flow_cny", "aum_cny"],
            "symbol",
            ["510300.SH"],
        )
        is_proxy = True
        used_symbol = "510300.SH"

    if not rows:
        _lru_put(_AUX_CACHE, cache_key, None, _MAX_AUX_CACHE)
        return None

    by_eff: dict[str, tuple[float, float]] = {}
    for r in rows:
        td = str(r.get("trade_date") or "")[:10]
        av = str(r.get("available_at") or td)[:10]
        if not (_DATE_RE.match(td) and _DATE_RE.match(av)):
            continue
        eff = max(av, td)
        try:
            flow = float(r.get("est_net_flow_cny") or 0.0)
            shares = float(r.get("shares") or 0.0)
        except (TypeError, ValueError):
            continue
        if not (math.isfinite(flow) and math.isfinite(shares)):
            continue
        by_eff[eff] = (flow, shares)

    if not by_eff:
        _lru_put(_AUX_CACHE, cache_key, None, _MAX_AUX_CACHE)
        return None

    s_dates = sorted(by_eff.keys())
    flows = np.array([by_eff[d][0] for d in s_dates], dtype=np.float64)
    shares_arr = np.array([by_eff[d][1] for d in s_dates], dtype=np.float64)
    # Causal 20-day rolling cumulative net flow (in 100M CNY / 亿元)
    csum = np.cumsum(flows)
    roll20 = csum.copy()
    if len(flows) > 20:
        roll20[20:] = csum[20:] - csum[:-20]
    roll20_yi = roll20 / 1e8

    result = {
        "symbol": used_symbol,
        "is_proxy": is_proxy,
        "avail_dates": np.array(s_dates, dtype="<U10"),
        "flow_20d_yi": roll20_yi,
        "shares": shares_arr,
    }
    _lru_put(_AUX_CACHE, cache_key, result, _MAX_AUX_CACHE)
    return result


# ── Causal Technical Indicators (Pure NumPy) ─────────────────────────────────


def _sma(values: np.ndarray, window: int) -> np.ndarray:
    n = len(values)
    out = np.full(n, np.nan, dtype=np.float64)
    if n < window or window <= 0:
        return out
    csum = np.cumsum(values, dtype=np.float64)
    out[window - 1] = csum[window - 1] / window
    if n > window:
        out[window:] = (csum[window:] - csum[:-window]) / window
    return out


def _ema(values: np.ndarray, span: int) -> np.ndarray:
    n = len(values)
    out = np.full(n, np.nan, dtype=np.float64)
    if n == 0:
        return out
    alpha = 2.0 / (span + 1.0)
    out[0] = values[0]
    for i in range(1, n):
        out[i] = alpha * values[i] + (1.0 - alpha) * out[i - 1]
    return out


def _wilder_rsi(closes: np.ndarray, period: int = 14) -> np.ndarray:
    """Strictly causal Wilder RSI(14)."""
    n = len(closes)
    out = np.full(n, np.nan, dtype=np.float64)
    if n <= period:
        return out
    deltas = np.diff(closes)
    gains = np.where(deltas > 0.0, deltas, 0.0)
    losses = np.where(deltas < 0.0, -deltas, 0.0)

    avg_gain = float(np.mean(gains[:period]))
    avg_loss = float(np.mean(losses[:period]))
    if avg_loss == 0.0:
        out[period] = 100.0 if avg_gain > 0.0 else 50.0
    else:
        rs = avg_gain / avg_loss
        out[period] = 100.0 - (100.0 / (1.0 + rs))

    for i in range(period, len(deltas)):
        avg_gain = (avg_gain * (period - 1) + float(gains[i])) / period
        avg_loss = (avg_loss * (period - 1) + float(losses[i])) / period
        if avg_loss == 0.0:
            out[i + 1] = 100.0 if avg_gain > 0.0 else 50.0
        else:
            rs = avg_gain / avg_loss
            out[i + 1] = 100.0 - (100.0 / (1.0 + rs))
    return out


def _causal_weekly_rsi(dates: list[str], closes: np.ndarray, period: int = 14) -> np.ndarray:
    """Resample daily bars to ISO weekly bars strictly causally and compute Wilder RSI(14).

    For any day ``t`` inside an in-progress week ``W``, the weekly RSI uses ONLY
    completed prior weeks plus ``close[t]`` as the provisional close of week ``W``.
    Mutating Thursday/Friday bars never changes Tuesday's weekly RSI.
    """
    n = len(closes)
    out = np.full(n, np.nan, dtype=np.float64)
    if n == 0:
        return out

    week_keys = [date.fromisoformat(d).isocalendar()[:2] for d in dates]
    completed_closes: list[float] = []
    # Maintain running Wilder state over completed weekly closes
    wk_gains: list[float] = []
    wk_losses: list[float] = []
    avg_gain: float | None = None
    avg_loss: float | None = None

    for i in range(n):
        c = float(closes[i])
        if i > 0 and week_keys[i] != week_keys[i - 1]:
            # Finalize previous week using closes[i - 1]
            prev_c = float(closes[i - 1])
            if completed_closes:
                delta = prev_c - completed_closes[-1]
                g = max(delta, 0.0)
                lo = max(-delta, 0.0)
                wk_gains.append(g)
                wk_losses.append(lo)
                if len(wk_gains) == period:
                    avg_gain = sum(wk_gains) / period
                    avg_loss = sum(wk_losses) / period
                elif len(wk_gains) > period and avg_gain is not None and avg_loss is not None:
                    avg_gain = (avg_gain * (period - 1) + g) / period
                    avg_loss = (avg_loss * (period - 1) + lo) / period
            completed_closes.append(prev_c)

        # Compute causal in-progress weekly RSI at day i using completed state + c
        if completed_closes:
            delta_now = c - completed_closes[-1]
            g_now = max(delta_now, 0.0)
            l_now = max(-delta_now, 0.0)
            if avg_gain is not None and avg_loss is not None:
                ag = (avg_gain * (period - 1) + g_now) / period
                al = (avg_loss * (period - 1) + l_now) / period
                out[i] = (
                    100.0
                    if al == 0.0 and ag > 0.0
                    else (50.0 if al == 0.0 else 100.0 - 100.0 / (1.0 + ag / al))
                )
            elif len(wk_gains) == period - 1:
                ag = (sum(wk_gains) + g_now) / period
                al = (sum(wk_losses) + l_now) / period
                out[i] = (
                    100.0
                    if al == 0.0 and ag > 0.0
                    else (50.0 if al == 0.0 else 100.0 - 100.0 / (1.0 + ag / al))
                )
    return out


def _macd(closes: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    ema12 = _ema(closes, 12)
    ema26 = _ema(closes, 26)
    dif = ema12 - ema26
    dea = _ema(dif, 9)
    hist = (dif - dea) * 2.0
    return dif, dea, hist


def _atr(highs: np.ndarray, lows: np.ndarray, closes: np.ndarray, period: int = 14) -> np.ndarray:
    n = len(closes)
    tr = np.empty(n, dtype=np.float64)
    if n == 0:
        return tr
    tr[0] = highs[0] - lows[0]
    if n > 1:
        prev_c = closes[:-1]
        tr[1:] = np.maximum(
            highs[1:] - lows[1:],
            np.maximum(np.abs(highs[1:] - prev_c), np.abs(lows[1:] - prev_c)),
        )
    return _sma(tr, period)


# ── Deterministic Geometry Engines ───────────────────────────────────────────


def _detect_swings(
    highs: np.ndarray,
    lows: np.ndarray,
    radius: int = 5,
) -> tuple[list[tuple[int, float]], list[tuple[int, float]]]:
    """Detect causal swing highs & swing lows confirmed at ``idx + radius < n``."""
    n = len(highs)
    swing_highs: list[tuple[int, float]] = []
    swing_lows: list[tuple[int, float]] = []
    if n < 2 * radius + 1:
        radius = max(1, (n - 1) // 2)
    if n < 3:
        return swing_highs, swing_lows

    for i in range(radius, n - radius):
        win_h = highs[i - radius : i + radius + 1]
        win_l = lows[i - radius : i + radius + 1]
        h_val = float(highs[i])
        l_val = float(lows[i])
        if (
            h_val >= float(np.max(win_h))
            and h_val > float(np.min(win_h))
            and (not swing_highs or i - swing_highs[-1][0] >= radius)
        ):
            swing_highs.append((i, h_val))
        if (
            l_val <= float(np.min(win_l))
            and l_val < float(np.max(win_l))
            and (not swing_lows or i - swing_lows[-1][0] >= radius)
        ):
            swing_lows.append((i, l_val))
    return swing_highs, swing_lows


def _detect_support_resistance(
    dates: list[str],
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    volumes: np.ndarray,
    swing_highs: list[tuple[int, float]],
    swing_lows: list[tuple[int, float]],
    *,
    tolerance: float = 0.015,
) -> list[dict[str, Any]]:
    """Cluster swing pivots within 1.5% tolerance, rank by touches + recency, top 3 R & 3 S."""
    n = len(closes)
    if n == 0:
        return []
    current_close = float(closes[-1])
    vol_mean = float(np.mean(volumes[volumes > 0])) if np.any(volumes > 0) else 1.0

    # Collect raw pivots: (index, price, role)
    pivots: list[tuple[int, float, str]] = [(idx, px, "high") for idx, px in swing_highs] + [
        (idx, px, "low") for idx, px in swing_lows
    ]

    # Ensure extreme high/low anchors exist if trend is monotonic
    if n >= 5:
        max_idx = int(np.argmax(highs))
        min_idx = int(np.argmin(lows))
        pivots.append((max_idx, float(highs[max_idx]), "high"))
        pivots.append((min_idx, float(lows[min_idx]), "low"))

    if not pivots:
        return []

    # Sort pivots by price to build deterministic 1.5% clusters
    pivots.sort(key=lambda item: item[1])
    clusters: list[list[tuple[int, float, str]]] = []
    for pivot in pivots:
        placed = False
        for cluster in clusters:
            center = float(np.mean([p[1] for p in cluster]))
            if center > 0 and abs(pivot[1] - center) / center <= tolerance:
                cluster.append(pivot)
                placed = True
                break
        if not placed:
            clusters.append([pivot])

    scored_levels: list[dict[str, Any]] = []
    for cluster in clusters:
        prices = [p[1] for p in cluster]
        indices = [p[0] for p in cluster]
        roles = {p[2] for p in cluster}
        center = float(np.median(prices))
        raw_low = min(prices)
        raw_high = max(prices)
        min_half = center * 0.003
        band_low = min(raw_low, center - min_half)
        band_high = max(raw_high, center + min_half)
        # Clamp band width to +/- 1.5%
        band_low = max(band_low, center * (1.0 - tolerance))
        band_high = min(band_high, center * (1.0 + tolerance))

        # Count distinct bar touches across the lookback window (min 3-bar separation)
        touch_indices: list[int] = []
        for idx in range(n):
            if (
                highs[idx] >= band_low
                and lows[idx] <= band_high
                and (not touch_indices or idx - touch_indices[-1] >= 3)
            ):
                touch_indices.append(idx)

        touches = max(len(touch_indices), len(set(indices)))
        last_idx = max(touch_indices[-1] if touch_indices else 0, max(indices))
        recency = (last_idx + 1) / max(n, 1)
        avg_vol_ratio = (
            float(np.mean([volumes[i] for i in touch_indices])) / vol_mean
            if touch_indices and vol_mean > 0
            else 1.0
        )
        role_reversal_bonus = 12.0 if len(roles) == 2 else 0.0
        proximity_bonus = max(
            0.0,
            10.0 * (1.0 - min(abs(center - current_close) / max(current_close, 1e-9), 0.25) / 0.25),
        )
        strength = min(
            98.0,
            18.0
            + min(math.log1p(touches) * 15.5, 42.0)
            + recency * 15.0
            + min(avg_vol_ratio, 2.5) * 4.5
            + role_reversal_bonus
            + proximity_bonus * 0.7,
        )

        kind = "resistance" if center > current_close else "support"
        scored_levels.append(
            {
                "kind": kind,
                "price": round(center, 4),
                "band_low": round(band_low, 4),
                "band_high": round(band_high, 4),
                "touches": int(touches),
                "last_touch_date": dates[last_idx],
                "strength_score": round(float(strength), 2),
                "_dist": abs(center - current_close) / max(current_close, 1e-9),
            }
        )

    res_list = [x for x in scored_levels if x["kind"] == "resistance"]
    sup_list = [x for x in scored_levels if x["kind"] == "support"]

    # Pick top 3 by strength_score (tie-break closer to current price), then sort by proximity
    res_top = sorted(res_list, key=lambda x: (-x["strength_score"], x["_dist"]))[:3]
    res_top.sort(key=lambda x: x["price"])  # lowest resistance first (nearest)

    sup_top = sorted(sup_list, key=lambda x: (-x["strength_score"], x["_dist"]))[:3]
    sup_top.sort(key=lambda x: -x["price"])  # highest support first (nearest)

    out: list[dict[str, Any]] = []
    for idx, item in enumerate(res_top, start=1):
        label = (
            "近阻力"
            if idx == 1
            else ("强阻力" if item["strength_score"] >= 65.0 or idx == 2 else "上方阻力带")
        )
        out.append(
            {
                "id": f"sr_r{idx}",
                "kind": "resistance",
                "label": label,
                "price": item["price"],
                "band_low": item["band_low"],
                "band_high": item["band_high"],
                "touches": item["touches"],
                "last_touch_date": item["last_touch_date"],
                "strength_score": item["strength_score"],
            }
        )

    for idx, item in enumerate(sup_top, start=1):
        label = "近支撑" if idx == 1 else ("强支撑" if item["strength_score"] >= 65.0 else "支撑带")
        out.append(
            {
                "id": f"sr_s{idx}",
                "kind": "support",
                "label": label,
                "price": item["price"],
                "band_low": item["band_low"],
                "band_high": item["band_high"],
                "touches": item["touches"],
                "last_touch_date": item["last_touch_date"],
                "strength_score": item["strength_score"],
            }
        )
    return out


def _detect_bos_points(
    dates: list[str],
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    radius: int = 5,
    max_points: int = 6,
) -> list[dict[str, Any]]:
    """Detect strictly causal Break of Structure (BOS+ / BOS-) events."""
    n = len(closes)
    if n < 2 * radius + 2:
        return []

    confirmed_highs: list[tuple[int, float]] = []
    confirmed_lows: list[tuple[int, float]] = []
    broken_high_indices: set[int] = set()
    broken_low_indices: set[int] = set()
    events: list[dict[str, Any]] = []

    for t in range(2 * radius, n):
        # Strictly causal: pivot at candidate = t - radius is confirmed at bar t
        cand = t - radius
        win_h = highs[cand - radius : cand + radius + 1]
        win_l = lows[cand - radius : cand + radius + 1]
        if (
            float(highs[cand]) >= float(np.max(win_h))
            and float(highs[cand]) > float(np.min(win_h))
            and (not confirmed_highs or cand - confirmed_highs[-1][0] >= radius)
        ):
            confirmed_highs.append((cand, float(highs[cand])))
        if (
            float(lows[cand]) <= float(np.min(win_l))
            and float(lows[cand]) < float(np.max(win_l))
            and (not confirmed_lows or cand - confirmed_lows[-1][0] >= radius)
        ):
            confirmed_lows.append((cand, float(lows[cand])))

        # Check bullish BOS above latest unbroken confirmed swing high
        if confirmed_highs:
            ref_idx, ref_px = confirmed_highs[-1]
            if (
                ref_idx not in broken_high_indices
                and closes[t] > ref_px
                and closes[t - 1] <= ref_px
            ):
                broken_high_indices.add(ref_idx)
                events.append(
                    {
                        "date": dates[t],
                        "price": round(float(closes[t]), 4),
                        "direction": "bullish",
                        "label": "BOS+ 向上突破",
                        "ref_swing_date": dates[ref_idx],
                        "ref_price": round(ref_px, 4),
                        "_idx": t,
                    }
                )

        # Check bearish BOS below latest unbroken confirmed swing low
        if confirmed_lows:
            ref_idx, ref_px = confirmed_lows[-1]
            if ref_idx not in broken_low_indices and closes[t] < ref_px and closes[t - 1] >= ref_px:
                broken_low_indices.add(ref_idx)
                events.append(
                    {
                        "date": dates[t],
                        "price": round(float(closes[t]), 4),
                        "direction": "bearish",
                        "label": "BOS- 向下跌破",
                        "ref_swing_date": dates[ref_idx],
                        "ref_price": round(ref_px, 4),
                        "_idx": t,
                    }
                )

    recent = events[-max_points:]
    return [
        {
            "id": f"bos_{i}",
            "date": ev["date"],
            "price": ev["price"],
            "direction": ev["direction"],
            "label": ev["label"],
            "ref_swing_date": ev["ref_swing_date"],
            "ref_price": ev["ref_price"],
        }
        for i, ev in enumerate(recent, start=1)
    ]


def _detect_fvg_zones(
    dates: list[str],
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    *,
    min_gap_pct: float = 0.0015,
    max_zones: int = 4,
) -> tuple[list[dict[str, Any]], int, int]:
    """Detect classic 3-candle Fair Value Gaps (FVG) and causal fill dates.

    Returns ``(top_zones, total_fvg_count, filled_fvg_count)``.
    """
    n = len(closes)
    if n < 3:
        return [], 0, 0

    all_fvgs: list[dict[str, Any]] = []
    for i in range(2, n):
        ref_close = max(float(closes[i - 1]), 1e-9)
        if lows[i] > highs[i - 2]:
            gap_low = float(highs[i - 2])
            gap_high = float(lows[i])
            if (gap_high - gap_low) / ref_close >= min_gap_pct:
                filled = False
                filled_date: str | None = None
                for j in range(i + 1, n):
                    if lows[j] <= gap_low:
                        filled = True
                        filled_date = dates[j]
                        break
                all_fvgs.append(
                    {
                        "direction": "bullish",
                        "start_date": dates[i - 1],
                        "end_date": filled_date or dates[-1],
                        "low": round(gap_low, 4),
                        "high": round(gap_high, 4),
                        "filled": filled,
                        "filled_date": filled_date,
                        "label": "看多 FVG（已回补）" if filled else "看多 FVG（未回补）",
                        "_idx": i,
                        "_gap_pct": (gap_high - gap_low) / ref_close,
                    }
                )
        elif highs[i] < lows[i - 2]:
            gap_low = float(highs[i])
            gap_high = float(lows[i - 2])
            if (gap_high - gap_low) / ref_close >= min_gap_pct:
                filled = False
                filled_date = None
                for j in range(i + 1, n):
                    if highs[j] >= gap_high:
                        filled = True
                        filled_date = dates[j]
                        break
                all_fvgs.append(
                    {
                        "direction": "bearish",
                        "start_date": dates[i - 1],
                        "end_date": filled_date or dates[-1],
                        "low": round(gap_low, 4),
                        "high": round(gap_high, 4),
                        "filled": filled,
                        "filled_date": filled_date,
                        "label": "看空 FVG（已回补）" if filled else "看空 FVG（未回补）",
                        "_idx": i,
                        "_gap_pct": (gap_high - gap_low) / ref_close,
                    }
                )

    total_count = len(all_fvgs)
    filled_count = sum(1 for z in all_fvgs if z["filled"])

    # Prioritize unfilled recent FVGs first, then most recent filled FVGs
    unfilled = sorted(
        [z for z in all_fvgs if not z["filled"]], key=lambda x: (-x["_idx"], -x["_gap_pct"])
    )
    filled_list = sorted(
        [z for z in all_fvgs if z["filled"]], key=lambda x: (-x["_idx"], -x["_gap_pct"])
    )
    selected = (unfilled + filled_list)[:max_zones]
    selected.sort(key=lambda x: x["_idx"])

    result = [
        {
            "id": f"fvg_{idx}",
            "direction": z["direction"],
            "start_date": z["start_date"],
            "end_date": z["end_date"],
            "low": z["low"],
            "high": z["high"],
            "filled": z["filled"],
            "filled_date": z["filled_date"],
            "label": z["label"],
        }
        for idx, z in enumerate(selected, start=1)
    ]
    return result, total_count, filled_count


def _detect_order_blocks(
    dates: list[str],
    opens: np.ndarray,
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    volumes: np.ndarray,
    atr14: np.ndarray,
    *,
    max_blocks: int = 3,
) -> list[dict[str, Any]]:
    """Detect Order Blocks: last opposing candle prior to high-volume impulsive break."""
    n = len(closes)
    if n < 22:
        return []
    ma20_vol = _sma(volumes, 20)
    seen_candle_indices: set[int] = set()
    candidates: list[dict[str, Any]] = []

    for t in range(20, n):
        v_ma = ma20_vol[t]
        if not math.isfinite(v_ma) or v_ma <= 0.0:
            continue
        if volumes[t] <= 1.5 * v_ma:
            continue
        body = closes[t] - opens[t]
        body_pct = abs(body) / max(float(opens[t]), 1e-9)
        atr_val = (
            atr14[t] if math.isfinite(atr14[t]) and atr14[t] > 0 else float(highs[t] - lows[t])
        )
        displacement = body_pct >= 0.015 or (highs[t] - lows[t]) >= 1.4 * atr_val
        if not displacement:
            continue

        if body > 0.0 and closes[t] > closes[t - 1]:
            direction = "bullish"
            opposing_idx: int | None = None
            for j in range(t - 1, max(-1, t - 6), -1):
                if closes[j] < opens[j]:
                    opposing_idx = j
                    break
        elif body < 0.0 and closes[t] < closes[t - 1]:
            direction = "bearish"
            opposing_idx = None
            for j in range(t - 1, max(-1, t - 6), -1):
                if closes[j] > opens[j]:
                    opposing_idx = j
                    break
        else:
            continue

        if opposing_idx is None or opposing_idx in seen_candle_indices:
            continue
        seen_candle_indices.add(opposing_idx)

        ob_low = float(lows[opposing_idx])
        ob_high = float(highs[opposing_idx])
        # Find causal mitigation / invalidation date if any
        end_date = dates[-1]
        for k in range(t + 1, n):
            if direction == "bullish" and closes[k] < ob_low:
                end_date = dates[k]
                break
            if direction == "bearish" and closes[k] > ob_high:
                end_date = dates[k]
                break

        candidates.append(
            {
                "direction": direction,
                "date": dates[opposing_idx],
                "end_date": end_date,
                "low": round(ob_low, 4),
                "high": round(ob_high, 4),
                "label": "看多订单块 OB+" if direction == "bullish" else "看空订单块 OB-",
                "_idx": opposing_idx,
                "_active": end_date == dates[-1],
            }
        )

    # Prefer active recent blocks, then most recent historical blocks
    candidates.sort(key=lambda x: (not x["_active"], -x["_idx"]))
    selected = sorted(candidates[:max_blocks], key=lambda x: x["_idx"])
    return [
        {
            "id": f"ob_{idx}",
            "direction": b["direction"],
            "date": b["date"],
            "end_date": b["end_date"],
            "low": b["low"],
            "high": b["high"],
            "label": b["label"],
        }
        for idx, b in enumerate(selected, start=1)
    ]


# ── White-Box Factor & Contiguous Phase Timing Zones ─────────────────────────


def _align_pit_series(
    target_dates: np.ndarray,
    avail_dates: np.ndarray | None,
    values: np.ndarray | None,
) -> np.ndarray:
    """Vectorized strict-PIT forward-fill alignment (``avail_date <= target_date``)."""
    n = len(target_dates)
    out = np.full(n, np.nan, dtype=np.float64)
    if avail_dates is None or values is None or len(avail_dates) == 0:
        return out
    idx = np.searchsorted(avail_dates, target_dates, side="right") - 1
    valid = idx >= 0
    if np.any(valid):
        out[valid] = values[idx[valid]]
    return out


def _build_timing_zones(
    dates: list[str],
    dates_arr: np.ndarray,
    closes: np.ndarray,
    volumes: np.ndarray,
    ma20: np.ndarray,
    ma60: np.ndarray,
    ma200: np.ndarray,
    rsi14: np.ndarray,
    weekly_rsi14: np.ndarray,
    macd_hist: np.ndarray,
    macro_pit: dict[str, tuple[np.ndarray, np.ndarray]],
    etf_pit: dict[str, Any] | None,
    div_yield_aligned: np.ndarray | None,
    symbol: str,
    sector_sw1: str | None,
) -> list[dict[str, Any]]:
    """Compute strictly causal white-box composite score and contiguous timing zones."""
    n = len(dates)
    if n == 0:
        return []

    vol_ma20 = _sma(volumes, 20)

    # Align real PIT macro factors to each bar date (strictly available_at <= dates[t])
    def _m_align(sid: str) -> np.ndarray:
        pair = macro_pit.get(sid)
        if pair is None:
            return np.full(n, np.nan, dtype=np.float64)
        return _align_pit_series(dates_arr, pair[0], pair[1])

    bond10 = _m_align("CN_BOND_10Y")
    m1m2 = _m_align("CN_M1_M2_SCISSORS")
    pmi = _m_align("CN_CAIXIN_PMI_MFG")
    margin_tot = _m_align("CN_MARGIN_BALANCE_TOTAL_YI")
    vix = _m_align("US_VIX_INDEX")

    etf_flow20 = (
        _align_pit_series(dates_arr, etf_pit["avail_dates"], etf_pit["flow_20d_yi"])
        if etf_pit is not None
        else np.full(n, np.nan, dtype=np.float64)
    )

    # Compute per-bar white-box factor contributions around neutral 50.0
    trend_c = np.zeros(n, dtype=np.float64)
    mom_c = np.zeros(n, dtype=np.float64)
    macro_c = np.zeros(n, dtype=np.float64)
    flow_c = np.zeros(n, dtype=np.float64)

    for i in range(n):
        # 1. Trend & Moving Averages (-20 to +20)
        tc = 0.0
        if math.isfinite(ma200[i]) and ma200[i] > 0:
            dist200 = (closes[i] - ma200[i]) / ma200[i]
            tc += max(-12.0, min(12.0, dist200 * 100.0))
        if math.isfinite(ma20[i]) and math.isfinite(ma60[i]) and ma60[i] > 0:
            tc += max(-8.0, min(8.0, ((ma20[i] - ma60[i]) / ma60[i]) * 120.0))
        trend_c[i] = tc

        # 2. Multi-Timeframe Momentum (-15 to +15)
        mc = 0.0
        if math.isfinite(rsi14[i]):
            mc += max(-7.0, min(7.0, (rsi14[i] - 50.0) * 0.25))
        if math.isfinite(weekly_rsi14[i]):
            mc += max(-5.0, min(5.0, (weekly_rsi14[i] - 50.0) * 0.18))
        if math.isfinite(macd_hist[i]):
            mc += 3.0 if macd_hist[i] > 0 else (-3.0 if macd_hist[i] < 0 else 0.0)
        mom_c[i] = mc

        # 3. Real PIT Macro / Liquidity (-10 to +10)
        mac = 0.0
        if math.isfinite(bond10[i]):
            # Low CGB 10Y (< 2.2%) is valuation-supportive for A-shares/dividend
            mac += max(-3.0, min(3.5, (2.2 - bond10[i]) * 4.0))
        if math.isfinite(m1m2[i]):
            mac += max(-3.0, min(3.0, m1m2[i] * 0.6))
        if math.isfinite(pmi[i]):
            mac += max(-2.5, min(2.5, (pmi[i] - 50.0) * 1.2))
        if math.isfinite(vix[i]) and vix[i] > 24.0:
            mac -= min(4.0, (vix[i] - 24.0) * 0.35)
        macro_c[i] = max(-10.0, min(10.0, mac))

        # 4. Real PIT ETF Flow / Dividend / Volume (-10 to +10)
        fc = 0.0
        if math.isfinite(etf_flow20[i]):
            fc += max(-6.0, min(6.0, etf_flow20[i] * 0.15))
        if div_yield_aligned is not None and math.isfinite(div_yield_aligned[i]):
            # Dividend yield > 4.5% adds valuation cushion
            fc += max(-3.0, min(4.0, (div_yield_aligned[i] - 4.5) * 1.8))
        elif math.isfinite(vol_ma20[i]) and vol_ma20[i] > 0 and i > 0:
            v_ratio = volumes[i] / vol_ma20[i]
            ret = closes[i] - closes[i - 1]
            if v_ratio > 1.2:
                fc += 3.0 if ret >= 0 else -3.0
        flow_c[i] = max(-10.0, min(10.0, fc))

    raw_score = np.clip(50.0 + trend_c + mom_c + macro_c + flow_c, 0.0, 100.0)
    # Causal 5-bar EMA smoothing avoids 1-day flicker without any look-ahead
    smooth_score = _ema(raw_score, 5)

    # Strictly causal hysteresis classification
    regimes: list[str] = []
    cur_regime = (
        "bullish"
        if smooth_score[0] >= 58.0
        else ("risk" if smooth_score[0] <= 42.0 else "cautious")
    )
    regimes.append(cur_regime)
    for i in range(1, n):
        s = float(smooth_score[i])
        if cur_regime == "bullish":
            if s < 40.0:
                cur_regime = "risk"
            elif s < 54.0:
                cur_regime = "cautious"
        elif cur_regime == "risk":
            if s > 60.0:
                cur_regime = "bullish"
            elif s > 46.0:
                cur_regime = "cautious"
        else:  # cautious
            if s >= 58.0:
                cur_regime = "bullish"
            elif s <= 42.0:
                cur_regime = "risk"
        regimes.append(cur_regime)

    # Group contiguous identical-regime segments
    segments: list[tuple[int, int, str]] = []
    seg_start = 0
    for i in range(1, n):
        if regimes[i] != regimes[seg_start]:
            segments.append((seg_start, i - 1, regimes[seg_start]))
            seg_start = i
    segments.append((seg_start, n - 1, regimes[seg_start]))

    regime_labels = {
        "bullish": "顺势进攻区",
        "cautious": "震荡观察区",
        "risk": "防御风控区",
    }

    zones: list[dict[str, Any]] = []
    for z_idx, (s_i, e_i, reg) in enumerate(segments, start=1):
        # Evaluate end-of-segment PIT snapshot for white-box breakdown & verdicts
        end_score = float(smooth_score[e_i])
        avg_score = float(np.mean(smooth_score[s_i : e_i + 1]))
        tc_e = float(trend_c[e_i])
        mc_e = float(mom_c[e_i])
        mac_e = float(macro_c[e_i])
        fc_e = float(flow_c[e_i])

        ma200_str = (
            f"{((closes[e_i] - ma200[e_i]) / ma200[e_i] * 100.0):+.2f}%"
            if math.isfinite(ma200[e_i]) and ma200[e_i] > 0
            else "样本<200日"
        )
        rsi_str = (
            f"{rsi14[e_i]:.1f} / {weekly_rsi14[e_i]:.1f}"
            if math.isfinite(rsi14[e_i]) and math.isfinite(weekly_rsi14[e_i])
            else (f"{rsi14[e_i]:.1f} / --" if math.isfinite(rsi14[e_i]) else "--")
        )
        macro_parts: list[str] = []
        if math.isfinite(bond10[e_i]):
            macro_parts.append(f"10Y国债 {bond10[e_i]:.2f}%")
        if math.isfinite(m1m2[e_i]):
            macro_parts.append(f"M1-M2 {m1m2[e_i]:+.2f}%")
        if math.isfinite(pmi[e_i]):
            macro_parts.append(f"财新PMI {pmi[e_i]:.1f}")
        macro_val_str = " · ".join(macro_parts) if macro_parts else "宏观PIT缺省"

        flow_parts: list[str] = []
        if etf_pit is not None and math.isfinite(etf_flow20[e_i]):
            tag = (
                f"{etf_pit['symbol']} 20日净流"
                if not etf_pit["is_proxy"]
                else "300ETF代理 20日净流"
            )
            flow_parts.append(f"{tag} {etf_flow20[e_i]:+.1f}亿")
        if div_yield_aligned is not None and math.isfinite(div_yield_aligned[e_i]):
            flow_parts.append(f"股息率 {div_yield_aligned[e_i]:.2f}%")
        if not flow_parts and math.isfinite(vol_ma20[e_i]) and vol_ma20[e_i] > 0:
            flow_parts.append(f"量比 {volumes[e_i] / vol_ma20[e_i]:.2f}x")
        flow_val_str = " · ".join(flow_parts) if flow_parts else "量能平稳"

        factor_breakdown: list[dict[str, Any]] = [
            {
                "category": "趋势结构",
                "name": "收盘相对 MA200 / 均线排列",
                "value": ma200_str,
                "contrib": round(tc_e, 2),
            },
            {
                "category": "多周期动量",
                "name": "日线 / 因果周线 RSI(14) & MACD",
                "value": rsi_str,
                "contrib": round(mc_e, 2),
            },
            {
                "category": "总量宏观",
                "name": "利率与信用周期 (严格 PIT)",
                "value": macro_val_str,
                "contrib": round(mac_e, 2),
            },
            {
                "category": "资金估值",
                "name": "ETF 申赎净流 / 量能估值 (严格 PIT)",
                "value": flow_val_str,
                "contrib": round(fc_e, 2),
            },
        ]

        # Build concise trigger reason driven by strongest contributors
        sorted_factors = sorted(
            factor_breakdown, key=lambda x: abs(float(x["contrib"])), reverse=True
        )
        top1, top2 = sorted_factors[0], sorted_factors[1]
        trigger_reason = (
            f"{top1['name']}({top1['value']}, {top1['contrib']:+.1f}) 与 "
            f"{top2['name']}({top2['value']}, {top2['contrib']:+.1f}) 共同驱动进入{regime_labels[reg]}"
        )

        # Build 4-division white-box PIT verdicts (总量 / 产业 / 金工 / 红队)
        total_stance = "bullish" if mac_e >= 2.0 else ("cautious" if mac_e <= -1.5 else "neutral")
        total_conf = round(min(0.92, 0.55 + abs(mac_e) * 0.03), 2)
        vix_note = f"，VIX={vix[e_i]:.1f}" if math.isfinite(vix[e_i]) else ""
        margin_note = f"，两融={margin_tot[e_i]:.0f}亿" if math.isfinite(margin_tot[e_i]) else ""
        total_note = f"截至 {dates[e_i]} PIT：{macro_val_str}{vix_note}{margin_note}。"

        ind_stance = (
            "bullish"
            if (tc_e + fc_e) >= 4.0
            else ("cautious" if (tc_e + fc_e) <= -4.0 else "neutral")
        )
        ind_conf = round(min(0.90, 0.52 + abs(tc_e + fc_e) * 0.015), 2)
        sec_label = sector_sw1 or (
            "宽基/红利指数" if symbol in DIVIDEND_LINKED_SYMBOLS else "标的所属板块"
        )
        ind_note = f"{sec_label} 价格结构相对MA200={ma200_str}，{flow_val_str}。"

        quant_stance = (
            "bullish"
            if (tc_e + mc_e) >= 5.0
            else ("cautious" if (tc_e + mc_e) <= -5.0 else "neutral")
        )
        quant_conf = round(min(0.93, 0.56 + abs(tc_e + mc_e) * 0.012), 2)
        quant_note = f"日/周RSI={rsi_str}，区间均值分 {avg_score:.1f}，期末分 {end_score:.1f}。"

        # Red-team counter-evidence check (always surfaces real risks!)
        risk_flags: list[str] = []
        if math.isfinite(rsi14[e_i]) and rsi14[e_i] >= 70.0:
            risk_flags.append(f"日线RSI={rsi14[e_i]:.1f} 偏热")
        elif math.isfinite(rsi14[e_i]) and rsi14[e_i] <= 30.0:
            risk_flags.append(f"日线RSI={rsi14[e_i]:.1f} 弱势超卖需防惯性杀跌")
        if math.isfinite(ma200[e_i]) and closes[e_i] < ma200[e_i]:
            risk_flags.append("仍位于MA200年线下方")
        if math.isfinite(vix[e_i]) and vix[e_i] >= 25.0:
            risk_flags.append(f"海外波动率VIX={vix[e_i]:.1f}偏高")
        if etf_pit is not None and math.isfinite(etf_flow20[e_i]) and etf_flow20[e_i] < -5.0:
            risk_flags.append(f"近20日ETF净流出{etf_flow20[e_i]:.1f}亿")
        if not risk_flags:
            risk_flags.append("暂无极端过热或破位红线，仍需严守近支撑止损纪律")
        red_stance = "cautious" if len(risk_flags) >= 2 or reg == "risk" else "neutral"
        red_conf = round(min(0.88, 0.58 + 0.08 * len(risk_flags)), 2)

        division_verdicts = [
            {
                "division": "total",
                "label": "总量大组",
                "stance": total_stance,
                "confidence": total_conf,
                "pit_note": total_note,
            },
            {
                "division": "industry",
                "label": "产业大组",
                "stance": ind_stance,
                "confidence": ind_conf,
                "pit_note": ind_note,
            },
            {
                "division": "quant",
                "label": "金工大组",
                "stance": quant_stance,
                "confidence": quant_conf,
                "pit_note": quant_note,
            },
            {
                "division": "redteam",
                "label": "红队反证",
                "stance": red_stance,
                "confidence": red_conf,
                "pit_note": "；".join(risk_flags),
            },
        ]

        zones.append(
            {
                "id": f"tz_{z_idx}",
                "start_date": dates[s_i],
                "end_date": dates[e_i],
                "regime": reg,
                "score": round(end_score, 1),
                "label": regime_labels[reg],
                "trigger_reason": trigger_reason,
                "factor_breakdown": factor_breakdown,
                "division_verdicts": division_verdicts,
            }
        )
    return zones


# ── Strict-PIT Historical Accuracy Backtest (<20ms) ──────────────────────────


def _compute_accuracy_stats(
    dates: list[str],
    highs: np.ndarray,
    lows: np.ndarray,
    closes: np.ndarray,
    effective_as_of: str,
    *,
    max_history_bars: int = 750,
    radius: int = 5,
    tolerance: float = 0.015,
) -> dict[str, Any]:
    """Compute honest, strictly causal empirical hit rates on bars ``<= as_of``."""
    total_n = len(closes)
    start_idx = max(0, total_n - max_history_bars)
    h = highs[start_idx:]
    lo = lows[start_idx:]
    c = closes[start_idx:]
    d = dates[start_idx:]
    n = len(c)

    # 1. Causal swing confirmation + support bounce / resistance reject 10d forward trials
    confirmed_lows: list[tuple[int, float]] = []
    confirmed_highs: list[tuple[int, float]] = []
    sup_returns: list[float] = []
    res_returns: list[float] = []
    last_sup_trial = -999
    last_res_trial = -999

    bos_bull_returns: list[float] = []
    bos_bear_returns: list[float] = []
    broken_highs: set[int] = set()
    broken_lows: set[int] = set()

    if n >= 2 * radius + 12:
        for t in range(2 * radius, n):
            cand = t - radius
            win_h = h[cand - radius : cand + radius + 1]
            win_l = lo[cand - radius : cand + radius + 1]
            if (
                float(h[cand]) >= float(np.max(win_h))
                and float(h[cand]) > float(np.min(win_h))
                and (not confirmed_highs or cand - confirmed_highs[-1][0] >= radius)
            ):
                confirmed_highs.append((cand, float(h[cand])))
            if (
                float(lo[cand]) <= float(np.min(win_l))
                and float(lo[cand]) < float(np.max(win_l))
                and (not confirmed_lows or cand - confirmed_lows[-1][0] >= radius)
            ):
                confirmed_lows.append((cand, float(lo[cand])))

            # 10d forward trials strictly inside [0, n-1] (never past as_of)
            if t + 10 < n:
                if t - last_sup_trial >= 10 and confirmed_lows:
                    recent_sup = [px for idx, px in confirmed_lows if t - idx <= 120]
                    if any(
                        px > 0
                        and abs(float(lo[t]) - px) / px <= tolerance
                        and float(c[t]) >= px * (1.0 - tolerance)
                        for px in recent_sup
                    ):
                        fwd10 = (float(c[t + 10]) - float(c[t])) / float(c[t]) * 100.0
                        sup_returns.append(fwd10)
                        last_sup_trial = t

                if t - last_res_trial >= 10 and confirmed_highs:
                    recent_res = [px for idx, px in confirmed_highs if t - idx <= 120]
                    if any(
                        px > 0
                        and abs(float(h[t]) - px) / px <= tolerance
                        and float(c[t]) <= px * (1.0 + tolerance)
                        for px in recent_res
                    ):
                        fwd10 = (float(c[t + 10]) - float(c[t])) / float(c[t]) * 100.0
                        res_returns.append(fwd10)
                        last_res_trial = t

            # 20d forward BOS trials strictly inside [0, n-1]
            if t + 20 < n:
                if confirmed_highs:
                    r_idx, r_px = confirmed_highs[-1]
                    if r_idx not in broken_highs and c[t] > r_px and c[t - 1] <= r_px:
                        broken_highs.add(r_idx)
                        bos_bull_returns.append(
                            (float(c[t + 20]) - float(c[t])) / float(c[t]) * 100.0
                        )
                if confirmed_lows:
                    r_idx, r_px = confirmed_lows[-1]
                    if r_idx not in broken_lows and c[t] < r_px and c[t - 1] >= r_px:
                        broken_lows.add(r_idx)
                        bos_bear_returns.append(
                            (float(c[t + 20]) - float(c[t])) / float(c[t]) * 100.0
                        )

    # 2. FVG empirical fill rate strictly inside <= as_of
    _, fvg_total, fvg_filled = _detect_fvg_zones(d, h, lo, c, max_zones=1)
    fvg_fill_rate = round(fvg_filled / fvg_total * 100.0, 1) if fvg_total > 0 else None

    def _summarize(returns: list[float], *, bullish_win: bool, avg_key: str) -> dict[str, Any]:
        trials = len(returns)
        if trials == 0:
            return {"trials": 0, "win_rate_pct": None, avg_key: None}
        wins = sum(1 for r in returns if (r > 0.0 if bullish_win else r < 0.0))
        return {
            "trials": trials,
            "win_rate_pct": round(wins / trials * 100.0, 1),
            avg_key: round(float(np.mean(returns)), 2),
        }

    sup_stat = _summarize(sup_returns, bullish_win=True, avg_key="avg_fwd_10d_pct")
    res_stat = _summarize(res_returns, bullish_win=False, avg_key="avg_fwd_10d_pct")
    bos_bull_stat = _summarize(bos_bull_returns, bullish_win=True, avg_key="avg_fwd_20d_pct")
    bos_bear_stat = _summarize(bos_bear_returns, bullish_win=False, avg_key="avg_fwd_20d_pct")

    total_trials = (
        sup_stat["trials"] + res_stat["trials"] + bos_bull_stat["trials"] + bos_bear_stat["trials"]
    )
    sample_warn = "当前样本次数偏少，统计方差较大；" if total_trials < 12 else ""
    honesty_note = (
        f"基于截至 {effective_as_of} 的 {n} 根真实日线纯代码严格 PIT 复盘（0 前视、0 虚构）；"
        f"{sample_warn}历史结构胜率仅作概率参考，不构成收益承诺。"
    )

    return {
        "lookback_bars": n,
        "support_bounce": sup_stat,
        "resistance_reject": res_stat,
        "bos_bullish": bos_bull_stat,
        "bos_bearish": bos_bear_stat,
        "fvg_fill_rate_pct": fvg_fill_rate,
        "honesty_note": honesty_note,
    }


# ── Main Orchestrator ────────────────────────────────────────────────────────


def analyze_symbol_kline(
    raw_symbol: str,
    *,
    lookback: int = 250,
    as_of: str | None = None,
    layers: str | list[str] | tuple[str, ...] | None = "all",
    prompt: str | None = None,
    data_paths: DataSourcePaths | None = None,
) -> dict[str, Any]:
    """Run deterministic 0-Token K-line structure + white-box PIT factor analysis."""
    t0 = time.perf_counter()

    if type(lookback) is bool or not isinstance(lookback, int) or not (30 <= lookback <= 1000):
        raise InvalidKlineRequestError("lookback 必须为 30–1000 之间的整数", "invalid_lookback")

    symbol = normalize_symbol(raw_symbol)
    validated_as_of = validate_as_of(as_of)
    explicit_layers = parse_layers(layers)
    prompt_layers, prompt_lookback = parse_prompt_instructions(prompt)

    # Apply prompt-derived lookback only if caller left default and prompt explicitly asked
    effective_lookback = (
        prompt_lookback if (prompt_lookback is not None and lookback == 250) else lookback
    )

    # Determine active layers: if prompt explicitly named specific layers, honor them deterministically
    if prompt_layers:
        active_layers = [k for k in ALL_LAYERS if k in prompt_layers]
    else:
        active_layers = explicit_layers

    paths = data_paths or DEFAULT_DATA_PATHS
    bars = _load_symbol_bars(symbol, paths)
    if bars is None:
        log.info("kline_symbol_missing symbol=%s input=%s", symbol, raw_symbol)
        raise SymbolNotFoundError(f"未在本地研究湖中找到标的 {symbol} 的真实日线数据")

    all_dates: list[str] = bars["dates"]
    all_dates_arr: np.ndarray = bars["dates_arr"]

    # ── STRICT TRUE PIT CUTOFF: slice <= as_of BEFORE any computation ────────
    if validated_as_of is not None:
        cutoff_pos = int(np.searchsorted(all_dates_arr, validated_as_of, side="right"))
        if cutoff_pos == 0:
            raise SymbolNotFoundError(
                f"标的 {symbol} 在 PIT 截止日 {validated_as_of} 及之前无可用日线数据"
            )
    else:
        cutoff_pos = len(all_dates)

    pit_dates = all_dates[:cutoff_pos]
    pit_dates_arr = all_dates_arr[:cutoff_pos]
    pit_open = bars["open"][:cutoff_pos]
    pit_high = bars["high"][:cutoff_pos]
    pit_low = bars["low"][:cutoff_pos]
    pit_close = bars["close"][:cutoff_pos]
    pit_vol = bars["volume"][:cutoff_pos]
    pit_pct_chg = bars["pct_chg"][:cutoff_pos]
    effective_as_of = pit_dates[-1]

    # Compute indicators on warm-up + lookback slice (all strictly <= effective_as_of)
    warmup_keep = min(len(pit_dates), max(effective_lookback + 220, 750))
    w_start = len(pit_dates) - warmup_keep
    w_dates = pit_dates[w_start:]
    w_dates_arr = pit_dates_arr[w_start:]
    w_open = pit_open[w_start:]
    w_high = pit_high[w_start:]
    w_low = pit_low[w_start:]
    w_close = pit_close[w_start:]
    w_vol = pit_vol[w_start:]
    w_pct_chg = pit_pct_chg[w_start:]

    w_ma20 = _sma(w_close, 20)
    w_ma60 = _sma(w_close, 60)
    w_ma200 = _sma(w_close, 200)
    w_rsi14 = _wilder_rsi(w_close, 14)
    w_weekly_rsi14 = _causal_weekly_rsi(w_dates, w_close, 14)
    w_dif, w_dea, w_hist = _macd(w_close)
    w_atr14 = _atr(w_high, w_low, w_close, 14)
    w_vol_ma20 = _sma(w_vol, 20)

    # Slice the active display lookback window (last `effective_lookback` bars <= effective_as_of)
    win_len = min(len(w_dates), effective_lookback)
    s0 = len(w_dates) - win_len
    dates = w_dates[s0:]
    dates_arr = w_dates_arr[s0:]
    opens = w_open[s0:]
    highs = w_high[s0:]
    lows = w_low[s0:]
    closes = w_close[s0:]
    volumes = w_vol[s0:]
    pct_chgs = w_pct_chg[s0:]
    ma20 = w_ma20[s0:]
    ma60 = w_ma60[s0:]
    ma200 = w_ma200[s0:]
    rsi14 = w_rsi14[s0:]
    weekly_rsi14 = w_weekly_rsi14[s0:]
    macd_dif = w_dif[s0:]
    macd_dea = w_dea[s0:]
    macd_hist = w_hist[s0:]
    atr14 = w_atr14[s0:]
    vol_ma20 = w_vol_ma20[s0:]

    # Load optional auxiliary PIT data (strictly truncated <= effective_as_of)
    macro_pit_raw = _load_macro_pit(paths)
    macro_pit: dict[str, tuple[np.ndarray, np.ndarray]] = {}
    for sid, (m_dates, m_vals) in macro_pit_raw.items():
        pos = int(np.searchsorted(m_dates, effective_as_of, side="right"))
        if pos > 0:
            macro_pit[sid] = (m_dates[:pos], m_vals[:pos])

    etf_pit_raw = _load_etf_shares_pit(symbol, paths)
    etf_pit: dict[str, Any] | None = None
    if etf_pit_raw is not None:
        pos = int(np.searchsorted(etf_pit_raw["avail_dates"], effective_as_of, side="right"))
        if pos > 0:
            etf_pit = {
                **etf_pit_raw,
                "avail_dates": etf_pit_raw["avail_dates"][:pos],
                "flow_20d_yi": etf_pit_raw["flow_20d_yi"][:pos],
                "shares": etf_pit_raw["shares"][:pos],
            }

    div_yield_aligned: np.ndarray | None = None
    if symbol in DIVIDEND_LINKED_SYMBOLS:
        csi_div = _load_csi_dividend_csv(paths.csi_dividend_csv)
        if csi_div is not None and "dividend_yield_pct" in csi_div:
            d_pos = int(np.searchsorted(csi_div["dates_arr"], effective_as_of, side="right"))
            if d_pos > 0:
                div_yield_aligned = _align_pit_series(
                    dates_arr,
                    csi_div["dates_arr"][:d_pos],
                    csi_div["dividend_yield_pct"][:d_pos],
                )

    # 1–5. Run deterministic geometry & timing zone engines
    swing_highs, swing_lows = _detect_swings(highs, lows, radius=5)
    support_resistance_all = _detect_support_resistance(
        dates, highs, lows, closes, volumes, swing_highs, swing_lows, tolerance=0.015
    )
    bos_points_all = _detect_bos_points(dates, highs, lows, closes, radius=5, max_points=6)
    fvg_zones_all, _, _ = _detect_fvg_zones(dates, highs, lows, closes, max_zones=4)
    order_blocks_all = _detect_order_blocks(
        dates, opens, highs, lows, closes, volumes, atr14, max_blocks=3
    )
    timing_zones_all = _build_timing_zones(
        dates,
        dates_arr,
        closes,
        volumes,
        ma20,
        ma60,
        ma200,
        rsi14,
        weekly_rsi14,
        macd_hist,
        macro_pit,
        etf_pit,
        div_yield_aligned,
        symbol,
        bars.get("sector_sw1"),
    )

    # 6. Historical empirical accuracy proof (strictly PIT <= effective_as_of)
    accuracy_stats = _compute_accuracy_stats(
        w_dates, w_high, w_low, w_close, effective_as_of, max_history_bars=750
    )

    # Apply layer filter to returned overlay lists
    support_resistance = support_resistance_all if "support_resistance" in active_layers else []
    bos_points = bos_points_all if "bos_points" in active_layers else []
    fvg_zones = fvg_zones_all if "fvg_zones" in active_layers else []
    order_blocks = order_blocks_all if "order_blocks" in active_layers else []
    timing_zones = timing_zones_all if "timing_zones" in active_layers else []

    # Latest indicator snapshot
    latest_close = float(closes[-1])
    latest_ma200 = _finite_round(float(ma200[-1]), 4) if math.isfinite(ma200[-1]) else None
    above_ma200 = (latest_close >= latest_ma200) if latest_ma200 is not None else None
    ma200_dist_pct = (
        round((latest_close - latest_ma200) / latest_ma200 * 100.0, 2)
        if latest_ma200 is not None and latest_ma200 > 0
        else None
    )
    vol_ratio_20d = (
        round(float(volumes[-1] / vol_ma20[-1]), 2)
        if math.isfinite(vol_ma20[-1]) and vol_ma20[-1] > 0
        else None
    )

    latest_indicators = {
        "date": effective_as_of,
        "close": round(latest_close, 4),
        "pct_chg": _finite_round(float(pct_chgs[-1]), 2),
        "rsi14": _finite_round(float(rsi14[-1]), 2),
        "weekly_rsi14": _finite_round(float(weekly_rsi14[-1]), 2),
        "macd_dif": _finite_round(float(macd_dif[-1]), 4),
        "macd_dea": _finite_round(float(macd_dea[-1]), 4),
        "macd_hist": _finite_round(float(macd_hist[-1]), 4),
        "ma20": _finite_round(float(ma20[-1]), 4),
        "ma60": _finite_round(float(ma60[-1]), 4),
        "ma200": latest_ma200,
        "above_ma200": above_ma200,
        "ma200_distance_pct": ma200_dist_pct,
        "vol_ratio_20d": vol_ratio_20d,
    }

    indicators = {
        "latest": latest_indicators,
        "ma200_visible": "ma200" in active_layers,
        "series": {
            "dates": dates,
            "close": [_finite_round(float(v), 4) for v in closes],
            "ma20": [_finite_round(float(v), 4) for v in ma20],
            "ma60": [_finite_round(float(v), 4) for v in ma60],
            "ma200": [_finite_round(float(v), 4) for v in ma200],
            "rsi14": [_finite_round(float(v), 2) for v in rsi14],
            "weekly_rsi14": [_finite_round(float(v), 2) for v in weekly_rsi14],
            "macd_dif": [_finite_round(float(v), 4) for v in macd_dif],
            "macd_dea": [_finite_round(float(v), 4) for v in macd_dea],
            "macd_hist": [_finite_round(float(v), 4) for v in macd_hist],
        },
    }

    # Build transparent deterministic thinking_steps & actionable key_levels_summary
    supports_all = [x for x in support_resistance_all if x["kind"] == "support"]
    resists_all = [x for x in support_resistance_all if x["kind"] == "resistance"]
    unfilled_fvgs = [z for z in fvg_zones_all if not z["filled"]]
    current_tz = timing_zones_all[-1] if timing_zones_all else None

    ma200_phrase = (
        f"收盘 {latest_close:.2f} 位于 MA200({latest_ma200:.2f}) "
        f"{'上方' if above_ma200 else '下方'} {abs(ma200_dist_pct or 0.0):.2f}%"
        if latest_ma200 is not None
        else f"收盘 {latest_close:.2f}（历史样本不足 200 根，暂不计算 MA200）"
    )
    rsi_text = (
        f"{latest_indicators['rsi14']:.1f}" if latest_indicators["rsi14"] is not None else "--"
    )
    wrsi_text = (
        f"{latest_indicators['weekly_rsi14']:.1f}"
        if latest_indicators["weekly_rsi14"] is not None
        else "--"
    )
    hist_text = (
        f"{latest_indicators['macd_hist']:+.4f}"
        if latest_indicators["macd_hist"] is not None
        else "--"
    )

    compute_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    thinking_steps: list[str] = [
        f"扫描近 {win_len} 根真实日线与因果周线结构（PIT 截至 {effective_as_of}，数据源 {bars['data_source']}）",
        f"日线 RSI(14)={rsi_text}、周线 RSI(14)={wrsi_text}、MACD柱={hist_text}，{ma200_phrase}",
        (
            f"识别 {len(supports_all)} 个关键支撑、{len(resists_all)} 个关键阻力、"
            f"{len(unfilled_fvgs)}/{len(fvg_zones_all)} 个未回补 FVG、"
            f"{len(bos_points_all)} 处 BOS 结构突破、{len(order_blocks_all)} 个订单块"
        ),
    ]
    if current_tz is not None:
        thinking_steps.append(
            f"融合总量宏观与资金估值 PIT 因子，划分 {len(timing_zones_all)} 段连续阶段择时带，"
            f"当前处于【{current_tz['label']}】（综合分 {current_tz['score']}/100）"
        )
    if prompt and prompt.strip():
        active_zh = "、".join(LAYER_LABELS_ZH[k] for k in active_layers)
        if prompt_layers:
            thinking_steps.append(f"按指令「{prompt.strip()}」0 Token 确定性筛选图层：{active_zh}")
        else:
            thinking_steps.append(f"指令「{prompt.strip()}」未限定单一图层，展示全部确定性结构图层")

    # Actionable Trend IQ style 3–4 bullets (strictly anchored to real computed coordinates)
    key_levels_summary: list[str] = []
    if supports_all:
        s1 = supports_all[0]
        dist_s1 = (latest_close - s1["price"]) / max(s1["price"], 1e-9) * 100.0
        if len(supports_all) >= 2:
            s2 = supports_all[1]
            key_levels_summary.append(
                f"当前价 {latest_close:.2f} 位于近支撑 {s1['price']:.2f}（{s1['touches']}次测试）上方 {dist_s1:.1f}%；"
                f"若有效跌破 {s1['price']:.2f}，下方易回探支撑带 {s2['price']:.2f}"
            )
        else:
            key_levels_summary.append(
                f"当前价 {latest_close:.2f} 贴近近支撑 {s1['price']:.2f}（区间 {s1['band_low']:.2f}–{s1['band_high']:.2f}）；"
                f"守稳该支撑带前结构偏可控"
            )
    else:
        key_levels_summary.append(
            f"当前价 {latest_close:.2f} 处于近 {win_len} 日低位区间，下方暂无更低历史密集支撑，关注企稳量能确认"
        )

    if resists_all:
        r1 = resists_all[0]
        dist_r1 = (r1["price"] - latest_close) / max(latest_close, 1e-9) * 100.0
        if len(resists_all) >= 2:
            r2 = resists_all[1]
            key_levels_summary.append(
                f"上方近阻力 {r1['price']:.2f}（距现价 +{dist_r1:.1f}%，{r1['touches']}次受阻）；"
                f"放量站上 {r1['price']:.2f} 卖方压力才算松动，进一步看强阻力 {r2['price']:.2f}"
            )
        else:
            key_levels_summary.append(
                f"上方近阻力 {r1['price']:.2f}（区间 {r1['band_low']:.2f}–{r1['band_high']:.2f}）；"
                f"放量突破 {r1['price']:.2f} 后上方阻力空间打开"
            )
    else:
        key_levels_summary.append(
            f"当前价 {latest_close:.2f} 已创近 {win_len} 日新高区间，上方暂无密集成交阻力，关注放量延续与乖离风控"
        )

    # Third bullet: FVG / BOS / MA200 structural cue
    if unfilled_fvgs:
        zf = unfilled_fvgs[-1]
        dir_zh = "看多" if zf["direction"] == "bullish" else "看空"
        key_levels_summary.append(
            f"近端留有未回补{dir_zh} FVG 缺口 [{zf['low']:.2f}–{zf['high']:.2f}]（始于 {zf['start_date']}），"
            f"结合{ma200_phrase}"
        )
    elif bos_points_all:
        lb = bos_points_all[-1]
        key_levels_summary.append(
            f"最近结构信号：{lb['date']} 触发 {lb['label']}（{lb['price']:.2f} 突破前枢轴 {lb['ref_price']:.2f}）；"
            f"{ma200_phrase}"
        )
    else:
        key_levels_summary.append(f"均线位置：{ma200_phrase}，短期关注放量方向选择")

    # Fourth bullet: Regime + honest empirical hit-rate anchor
    if current_tz is not None:
        sb = accuracy_stats["support_bounce"]
        rr = accuracy_stats["resistance_reject"]
        acc_part = ""
        if sb["trials"] > 0 and rr["trials"] > 0:
            acc_part = (
                f"；历史 PIT 实证近支撑 10日反弹胜率 {sb['win_rate_pct']}%（n={sb['trials']}）、"
                f"阻力回落胜率 {rr['win_rate_pct']}%（n={rr['trials']}）"
            )
        elif sb["trials"] > 0:
            acc_part = (
                f"；历史 PIT 实证近支撑 10日反弹胜率 {sb['win_rate_pct']}%（n={sb['trials']}）"
            )
        key_levels_summary.append(
            f"当前阶段【{current_tz['label']}】（综合分 {current_tz['score']}/100）{acc_part}"
        )

    log.info(
        "kline_ai_draw_computed symbol=%s as_of=%s bars=%d ms=%.2f sr=%d bos=%d fvg=%d ob=%d tz=%d",
        symbol,
        effective_as_of,
        win_len,
        compute_ms,
        len(support_resistance),
        len(bos_points),
        len(fvg_zones),
        len(order_blocks),
        len(timing_zones),
    )

    return {
        "symbol": symbol,
        "input_symbol": raw_symbol.strip(),
        "name": bars.get("name") or symbol,
        "asset_type": bars.get("asset_type") or "stock",
        "data_source": bars["data_source"],
        "as_of": effective_as_of,
        "requested_as_of": validated_as_of,
        "lookback": effective_lookback,
        "bars_count": win_len,
        "window_start": dates[0],
        "window_end": dates[-1],
        "latest_close": round(latest_close, 4),
        "latest_date": effective_as_of,
        "engine_mode": "deterministic_zero_token",
        "token_cost": 0,
        "compute_ms": compute_ms,
        "active_layers": active_layers,
        "prompt": prompt.strip() if prompt and prompt.strip() else None,
        "prompt_matched_layers": prompt_layers,
        "support_resistance": support_resistance,
        "bos_points": bos_points,
        "fvg_zones": fvg_zones,
        "order_blocks": order_blocks,
        "indicators": indicators,
        "timing_zones": timing_zones,
        "accuracy_stats": accuracy_stats,
        "thinking_steps": thinking_steps,
        "key_levels_summary": key_levels_summary,
    }
