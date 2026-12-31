"""Canonical native index/benchmark/SW1 registries, shared primitives, and query classifier."""

from __future__ import annotations

import logging
import math
import re
import sqlite3
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.symbols import normalize_a_share_symbol
from research_engine import DB_PATH
from research_engine.ingest.lake_store import connect_research
from research_engine.knowledge.sw31_cycles import SW31_INDUSTRY_SPECS, Sw1IndustryCycleSpec

log = logging.getLogger("research_engine.ops.asset_diagnosis")

SEMANTIC_THEMES: dict[str, dict[str, str]] = {
    "strong_bull": {
        "tier": "strong_bull",
        "hex": "#EF4444",
        "header_template": "red",
        "badge_color": "red",
        "text_color": "red",
        "chart_color": "#EF4444",
    },
    "warning_overheat": {
        "tier": "warning_overheat",
        "hex": "#F59E0B",
        "header_template": "orange",
        "badge_color": "orange",
        "text_color": "orange",
        "chart_color": "#F59E0B",
    },
    "neutral": {
        "tier": "neutral",
        "hex": "#38BDF8",
        "header_template": "blue",
        "badge_color": "blue",
        "text_color": "blue",
        "chart_color": "#38BDF8",
    },
    "weak_defensive": {
        "tier": "weak_defensive",
        "hex": "#64748B",
        "header_template": "grey",
        "badge_color": "grey",
        "text_color": "grey",
        "chart_color": "#64748B",
    },
    "veto_danger": {
        "tier": "veto_danger",
        "hex": "#DC2626",
        "header_template": "red",
        "badge_color": "red",
        "text_color": "red",
        "chart_color": "#DC2626",
    },
}


# ---------------------------------------------------------------------------
# Canonical Native Index & Macro Benchmark Registry
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class NativeAssetSpec:
    canonical_id: str
    display_name: str
    asset_type: str  # index | benchmark
    market: str  # CN | HK | US | GLOBAL | MACRO | COMMODITY | FX
    unit: str  # 点 | % | 美元/盎司 | 元/克 | 汇率 | 元/吨
    is_yield: bool
    aliases: tuple[str, ...]
    tracking_footnote: str
    fallback_db_symbols: tuple[str, ...] = ()


NATIVE_INDEX_AND_BENCHMARK_SPECS: tuple[NativeAssetSpec, ...] = (
    # ---- Native Indices ----
    NativeAssetSpec(
        canonical_id="000001.SH",
        display_name="上证指数",
        asset_type="index",
        market="CN",
        unit="点",
        is_yield=False,
        aliases=("000001.SH", "SH000001", "SSE", "上证指数", "上证", "上证综指", "沪指", "大盘"),
        tracking_footnote="参考场内流动性跟踪工具：上证综指ETF (510210.SH)（仅供交易参考，诊断以原生指数为准）",
    ),
    NativeAssetSpec(
        canonical_id="000016.SH",
        display_name="上证50",
        asset_type="index",
        market="CN",
        unit="点",
        is_yield=False,
        aliases=("000016.SH", "SH000016", "000016", "SSE50", "上证50", "上证50指数"),
        tracking_footnote="参考场内流动性跟踪工具：上证50ETF (510050.SH)（仅供交易参考，诊断以原生指数为准）",
    ),
    NativeAssetSpec(
        canonical_id="000300.SH",
        display_name="沪深300",
        asset_type="index",
        market="CN",
        unit="点",
        is_yield=False,
        aliases=("000300.SH", "SH000300", "000300", "CSI300", "沪深300", "沪深300指数"),
        tracking_footnote="参考场内流动性跟踪工具：沪深300ETF (510300.SH)（仅供交易参考，诊断以原生指数为准）",
    ),
    NativeAssetSpec(
        canonical_id="000905.SH",
        display_name="中证500",
        asset_type="index",
        market="CN",
        unit="点",
        is_yield=False,
        aliases=("000905.SH", "SH000905", "000905", "CSI500", "中证500", "中证500指数"),
        tracking_footnote="参考场内流动性跟踪工具：中证500ETF (510500.SH)（仅供交易参考，诊断以原生指数为准）",
    ),
    NativeAssetSpec(
        canonical_id="000852.SH",
        display_name="中证1000",
        asset_type="index",
        market="CN",
        unit="点",
        is_yield=False,
        aliases=("000852.SH", "SH000852", "000852", "CSI1000", "中证1000", "中证1000指数"),
        tracking_footnote="参考场内流动性跟踪工具：中证1000ETF (512100.SH)（仅供交易参考，诊断以原生指数为准）",
    ),
    NativeAssetSpec(
        canonical_id="399006.SZ",
        display_name="创业板指",
        asset_type="index",
        market="CN",
        unit="点",
        is_yield=False,
        aliases=("399006.SZ", "SZ399006", "399006", "CHINEXT", "创业板指", "创业板", "创指"),
        tracking_footnote="参考场内流动性跟踪工具：创业板ETF (159915.SZ)（仅供交易参考，诊断以原生指数为准）",
    ),
    NativeAssetSpec(
        canonical_id="399673.SZ",
        display_name="创业板50",
        asset_type="index",
        market="CN",
        unit="点",
        is_yield=False,
        aliases=(
            "399673.SZ",
            "SZ399673",
            "399673",
            "CHINEXT50",
            "创业板50",
            "创50",
            "创业板50指数",
        ),
        tracking_footnote="参考场内流动性跟踪工具：创业板50ETF (159949.SZ)（仅供交易参考，诊断以原生指数为准）",
    ),
    NativeAssetSpec(
        canonical_id="000680.SH",
        display_name="科创综指",
        asset_type="index",
        market="CN",
        unit="点",
        is_yield=False,
        aliases=(
            "000680.SH",
            "SH000680",
            "000680",
            "STAR_ALL",
            "科创综指",
            "科创综合",
            "科创综合指数",
        ),
        tracking_footnote="参考场内流动性跟踪工具：科创综指/科创50ETF (588000.SH)（仅供交易参考，诊断以原生指数为准）",
    ),
    NativeAssetSpec(
        canonical_id="000688.SH",
        display_name="科创50",
        asset_type="index",
        market="CN",
        unit="点",
        is_yield=False,
        aliases=("000688.SH", "SH000688", "000688", "STAR50", "科创50", "科创50指数"),
        tracking_footnote="参考场内流动性跟踪工具：科创50ETF (588000.SH)（仅供交易参考，诊断以原生指数为准）",
    ),
    NativeAssetSpec(
        canonical_id="000922.CSI",
        display_name="中证红利",
        asset_type="index",
        market="CN",
        unit="点",
        is_yield=False,
        aliases=(
            "000922.CSI",
            "000922.SH",
            "000922",
            "CSI_DIVIDEND",
            "中证红利",
            "中证红利指数",
            "红利指数",
        ),
        tracking_footnote="参考场内流动性跟踪工具：红利ETF (510880.SH)（仅供交易参考，诊断以原生指数为准）",
    ),
    NativeAssetSpec(
        canonical_id="HSI.HK",
        display_name="恒生指数",
        asset_type="index",
        market="HK",
        unit="点",
        is_yield=False,
        aliases=("HSI.HK", "HKHSI", "HSI", "恒生指数", "恒指", "恒生"),
        tracking_footnote="参考场内流动性跟踪工具：恒生ETF (159920.SZ)（仅供交易参考，诊断以原生指数为准）",
    ),
    NativeAssetSpec(
        canonical_id="HSCEI.HK",
        display_name="恒生国企",
        asset_type="index",
        market="HK",
        unit="点",
        is_yield=False,
        aliases=("HSCEI.HK", "HKHSCEI", "HSCEI", "恒生国企", "国企指数", "恒生中国企业"),
        tracking_footnote="参考场内流动性跟踪工具：H股ETF (510900.SH)（仅供交易参考，诊断以原生指数为准）",
    ),
    NativeAssetSpec(
        canonical_id="HSTECH.HK",
        display_name="恒生科技",
        asset_type="index",
        market="HK",
        unit="点",
        is_yield=False,
        aliases=("HSTECH.HK", "HKHSTECH", "HSTECH", "恒生科技", "恒科", "恒生科技指数"),
        tracking_footnote="参考场内流动性跟踪工具：恒生科技ETF (513180.SH)（仅供交易参考，诊断以原生指数为准）",
    ),
    NativeAssetSpec(
        canonical_id="IXIC.US",
        display_name="纳斯达克",
        asset_type="index",
        market="US",
        unit="点",
        is_yield=False,
        aliases=(
            "IXIC.US",
            "USIXIC",
            "US.IXIC",
            "NASDAQ",
            "IXIC",
            "纳斯达克",
            "纳指",
            "纳斯达克综合",
        ),
        tracking_footnote="参考场内流动性跟踪工具：纳指ETF (513100.SH)（仅供交易参考，诊断以原生指数为准）",
    ),
    NativeAssetSpec(
        canonical_id="SPX.US",
        display_name="标普500",
        asset_type="index",
        market="US",
        unit="点",
        is_yield=False,
        aliases=(
            "SPX.US",
            "USINX",
            "US.INX",
            "SP500",
            "SPX",
            "INX",
            "标普500",
            "标普",
            "标普500指数",
        ),
        tracking_footnote="参考场内流动性跟踪工具：标普500ETF (513500.SH)（仅供交易参考，诊断以原生指数为准）",
    ),
    NativeAssetSpec(
        canonical_id="DJI.US",
        display_name="道琼斯",
        asset_type="index",
        market="US",
        unit="点",
        is_yield=False,
        aliases=("DJI.US", "USDJI", "US.DJI", "DJI", "道琼斯", "道指", "道琼斯工业"),
        tracking_footnote="",
    ),
    NativeAssetSpec(
        canonical_id="HXC.US",
        display_name="纳斯达克金龙",
        asset_type="index",
        market="US",
        unit="点",
        is_yield=False,
        aliases=(
            "HXC.US",
            "USHXC",
            "HXC",
            "纳斯达克金龙",
            "纳指金龙",
            "金龙指数",
            "纳斯达克中国金龙",
            "中概股",
        ),
        tracking_footnote="参考场内流动性跟踪工具：中概互联ETF (513050.SH)（仅供交易参考，诊断以原生指数为准）",
    ),
    # ---- Macro / Commodity / FX Benchmarks ----
    NativeAssetSpec(
        canonical_id="GC.CMX",
        display_name="COMEX黄金",
        asset_type="benchmark",
        market="COMMODITY",
        unit="美元/盎司",
        is_yield=False,
        aliases=("GC.CMX", "COMEXGC", "XAUUSD", "COMEX黄金", "国际金价", "伦敦金", "黄金", "金价"),
        tracking_footnote="参考场内流动性跟踪工具：黄金ETF (518880.SH)（仅供交易参考，诊断以COMEX原生金价为准）",
        fallback_db_symbols=("AU0.FUT", "CN_SGE_GOLD_SPOT"),
    ),
    NativeAssetSpec(
        canonical_id="CN_BOND_10Y",
        display_name="10Y中国国债",
        asset_type="benchmark",
        market="MACRO",
        unit="%",
        is_yield=True,
        aliases=(
            "CN_BOND_10Y",
            "CN10Y",
            "10Y国债",
            "10Y中国国债",
            "十年国债",
            "十年期国债",
            "国债收益率",
            "中债10Y",
        ),
        tracking_footnote="参考场内流动性跟踪工具：十年国债ETF (511260.SH)（利率下行对应债价上涨）",
    ),
    NativeAssetSpec(
        canonical_id="US_BOND_10Y",
        display_name="10Y美债",
        asset_type="benchmark",
        market="MACRO",
        unit="%",
        is_yield=True,
        aliases=("US_BOND_10Y", "US10Y", "10Y美债", "十年美债", "十年期美债", "美债收益率"),
        tracking_footnote="",
    ),
    NativeAssetSpec(
        canonical_id="USDCNH",
        display_name="离岸人民币",
        asset_type="benchmark",
        market="FX",
        unit="汇率",
        is_yield=False,
        aliases=(
            "USDCNH",
            "USD/CNH",
            "CNH",
            "离岸人民币",
            "人民币汇率",
            "离岸汇率",
            "美元兑离岸人民币",
        ),
        tracking_footnote="",
    ),
    NativeAssetSpec(
        canonical_id="FTSE_A50",
        display_name="富时A50",
        asset_type="benchmark",
        market="GLOBAL",
        unit="点",
        is_yield=False,
        aliases=("FTSE_A50", "XIN9", "A50", "富时A50", "富时中国A50", "富时A50期指"),
        tracking_footnote="",
    ),
    NativeAssetSpec(
        canonical_id="AU0.FUT",
        display_name="沪金主连",
        asset_type="benchmark",
        market="COMMODITY",
        unit="元/克",
        is_yield=False,
        aliases=("AU0.FUT", "AU0", "沪金", "沪金主连", "黄金主连"),
        tracking_footnote="参考场内流动性跟踪工具：黄金ETF (518880.SH)",
    ),
    NativeAssetSpec(
        canonical_id="CU0.FUT",
        display_name="沪铜主连",
        asset_type="benchmark",
        market="COMMODITY",
        unit="元/吨",
        is_yield=False,
        aliases=("CU0.FUT", "CU0", "沪铜", "沪铜主连"),
        tracking_footnote="",
    ),
    NativeAssetSpec(
        canonical_id="SC0.FUT",
        display_name="原油主连",
        asset_type="benchmark",
        market="COMMODITY",
        unit="元/桶",
        is_yield=False,
        aliases=("SC0.FUT", "SC0", "原油", "原油主连", "WTI", "布伦特"),
        tracking_footnote="",
    ),
)

NATIVE_SPEC_BY_ID: dict[str, NativeAssetSpec] = {
    s.canonical_id: s for s in NATIVE_INDEX_AND_BENCHMARK_SPECS
}

_NATIVE_ALIAS_MAP: dict[str, NativeAssetSpec] = {}
for _ns in NATIVE_INDEX_AND_BENCHMARK_SPECS:
    _NATIVE_ALIAS_MAP[_ns.canonical_id.upper()] = _ns
    _NATIVE_ALIAS_MAP[_ns.display_name.upper()] = _ns
    for _al in _ns.aliases:
        _NATIVE_ALIAS_MAP[_al.strip().upper()] = _ns

SW1_SPEC_BY_CODE: dict[str, Sw1IndustryCycleSpec] = {
    s.index_code.upper(): s for s in SW31_INDUSTRY_SPECS
}
SW1_SPEC_BY_NAME: dict[str, Sw1IndustryCycleSpec] = {s.name: s for s in SW31_INDUSTRY_SPECS}

# Unambiguous SW1 keyword aliases (exclude individual stock names like 茅台)
_EXCLUDED_SW1_STOCK_KEYWORDS: frozenset[str] = frozenset({"茅台"})
_SW1_KEYWORD_MAP: dict[str, Sw1IndustryCycleSpec] = {}
for _sw in SW31_INDUSTRY_SPECS:
    _SW1_KEYWORD_MAP[_sw.name] = _sw
    for _kw in _sw.keywords:
        if _kw not in _EXCLUDED_SW1_STOCK_KEYWORDS and _kw not in _NATIVE_ALIAS_MAP:
            _SW1_KEYWORD_MAP.setdefault(_kw, _sw)

_EXPLICIT_STOCK_RE = re.compile(r"^(\d{6})\.(SH|SZ|BJ)$", re.IGNORECASE)
_PREFIX_STOCK_RE = re.compile(r"^(SH|SZ|BJ)(\d{6})$", re.IGNORECASE)
_BARE_6_RE = re.compile(r"^(\d{6})$")
_SI_CODE_RE = re.compile(r"^(\d{6})\.SI$", re.IGNORECASE)

DEFAULT_WATCHLIST_QUICK_ADD: tuple[dict[str, str], ...] = (
    {"symbol": "000680.SH", "name": "科创综指", "asset_type": "index"},
    {"symbol": "HSTECH.HK", "name": "恒生科技", "asset_type": "index"},
    {"symbol": "IXIC.US", "name": "纳斯达克", "asset_type": "index"},
)


# ---------------------------------------------------------------------------
# Internal Helpers
# ---------------------------------------------------------------------------


def _f(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    try:
        out = float(val)
        return out if math.isfinite(out) else None
    except (TypeError, ValueError):
        return None


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def _table_exists(conn: sqlite3.Connection, name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type IN ('table', 'view') AND name = ?",
        (name,),
    ).fetchone()
    return row is not None


def _table_columns(conn: sqlite3.Connection, name: str) -> set[str]:
    if not _table_exists(conn, name):
        return set()
    try:
        return {str(r[1]) for r in conn.execute(f'PRAGMA table_info("{name}")').fetchall()}
    except sqlite3.Error:
        return set()


def _resolve_native_spec(symbol_or_alias: str) -> NativeAssetSpec | None:
    key = str(symbol_or_alias or "").strip().upper()
    if not key:
        return None
    if key in _NATIVE_ALIAS_MAP:
        return _NATIVE_ALIAS_MAP[key]
    compact = key.replace(" ", "").replace("-", "_")
    if compact in _NATIVE_ALIAS_MAP:
        return _NATIVE_ALIAS_MAP[compact]
    return None


def _resolve_sw1_spec(sector_query: str) -> Sw1IndustryCycleSpec | None:
    cleaned = str(sector_query or "").strip()
    if not cleaned:
        return None
    upper = cleaned.upper()
    if upper in SW1_SPEC_BY_CODE:
        return SW1_SPEC_BY_CODE[upper]
    if f"{upper}.SI" in SW1_SPEC_BY_CODE:
        return SW1_SPEC_BY_CODE[f"{upper}.SI"]
    if cleaned in SW1_SPEC_BY_NAME:
        return SW1_SPEC_BY_NAME[cleaned]
    if cleaned in _SW1_KEYWORD_MAP:
        return _SW1_KEYWORD_MAP[cleaned]
    # Substring fallback on industry name / keywords (length >= 2)
    if len(cleaned) >= 2:
        for spec in SW31_INDUSTRY_SPECS:
            if cleaned in spec.name or spec.name in cleaned:
                return spec
        for kw, spec in _SW1_KEYWORD_MAP.items():
            if len(kw) >= 2 and (cleaned in kw or kw in cleaned):
                return spec
    return None


def _dist_pct(level: float | None, ref_price: float | None) -> float | None:
    if level is None or ref_price is None or ref_price <= 0:
        return None
    return round((level / ref_price - 1.0) * 100.0, 2)


def _fmt_dist_text(dist: float | None) -> str:
    if dist is None:
        return "待计算"
    if abs(dist) < 0.05:
        return "与现价持平"
    return f"{dist:+.1f}%"


def classify_asset_query(
    query_text: str,
    *,
    db_path: Path = DB_PATH,
) -> tuple[str, str, str]:
    """Deterministic smart router for `/rwb 查 <query>`.

    Returns `(asset_type, canonical_id, display_name)` where `asset_type` is one of:
    `"stock"`, `"index"`, `"benchmark"`, `"sector"`, or `"unknown"` when unresolved.
    """
    cleaned = str(query_text or "").strip()
    if not cleaned:
        return ("unknown", "", "")
    upper = cleaned.upper()

    # 1. Explicit SW1 .SI code (e.g. 801770.SI)
    m_si = _SI_CODE_RE.fullmatch(upper)
    if m_si:
        spec_sw = SW1_SPEC_BY_CODE.get(upper)
        if spec_sw:
            return ("sector", spec_sw.index_code, spec_sw.name)
        return ("sector", upper, upper)

    # 2. Exact Native Index / Macro Benchmark alias (handles 000001.SH, 000680, STAR_ALL, HSI, GC.CMX, 10Y国债, etc.)
    native = _resolve_native_spec(cleaned)
    if native is not None:
        return (native.asset_type, native.canonical_id, native.display_name)

    # 3. Exact SW1 industry name (e.g. 通信, 食品饮料, 有色金属, 电子)
    if cleaned in SW1_SPEC_BY_NAME:
        sw = SW1_SPEC_BY_NAME[cleaned]
        return ("sector", sw.index_code, sw.name)

    # 4. Explicit suffixed/prefixed A-share stock code (e.g. 600519.SH, sz000001, 300308.SZ)
    explicit_stock_sym: str | None = None
    m_suf = _EXPLICIT_STOCK_RE.fullmatch(upper)
    m_pre = _PREFIX_STOCK_RE.fullmatch(upper)
    if m_suf:
        explicit_stock_sym = f"{m_suf.group(1)}.{m_suf.group(2)}"
    elif m_pre:
        explicit_stock_sym = f"{m_pre.group(2)}.{m_pre.group(1)}"

    with ExitStack() as stack:
        conn: sqlite3.Connection | None = None
        try:
            if db_path and Path(db_path).is_file():
                conn = stack.enter_context(connect_research(db_path=Path(db_path), readonly=True))

            if explicit_stock_sym is not None:
                disp = explicit_stock_sym
                if conn is not None and _table_exists(conn, "dim_assets"):
                    row = conn.execute(
                        "SELECT name FROM dim_assets WHERE symbol = ? LIMIT 1",
                        (explicit_stock_sym,),
                    ).fetchone()
                    if row and row[0]:
                        disp = str(row[0])
                return ("stock", explicit_stock_sym, disp)

            # 5. Exact stock match in SQLite dim_assets (by code, symbol, or exact Chinese name)
            if conn is not None and _table_exists(conn, "dim_assets"):
                row = conn.execute(
                    """
                    SELECT symbol, name, asset_type FROM dim_assets
                    WHERE asset_type = 'stock'
                      AND (symbol = ? OR code = ? OR name = ?)
                    LIMIT 1
                    """,
                    (upper, cleaned, cleaned),
                ).fetchone()
                if row is not None:
                    return ("stock", str(row["symbol"]), str(row["name"] or row["symbol"]))

                # Partial Chinese stock name match (e.g. "茅台" -> "贵州茅台") if unambiguous
                if not cleaned.isascii() and len(cleaned) >= 2 and cleaned not in _SW1_KEYWORD_MAP:
                    like_rows = conn.execute(
                        """
                        SELECT symbol, name FROM dim_assets
                        WHERE asset_type = 'stock' AND name LIKE ?
                        ORDER BY LENGTH(name) ASC, symbol ASC
                        LIMIT 3
                        """,
                        (f"%{cleaned}%",),
                    ).fetchall()
                    if like_rows:
                        return ("stock", str(like_rows[0]["symbol"]), str(like_rows[0]["name"]))

            # 6. SW1 sector keyword match (e.g. 半导体 -> 电子, 白酒 -> 食品饮料, 军工 -> 国防军工)
            sw_kw = _SW1_KEYWORD_MAP.get(cleaned)
            if sw_kw is not None:
                return ("sector", sw_kw.index_code, sw_kw.name)

            # 7. Bare 6-digit A-share stock code fallback (even when DB is sparse/empty)
            m_bare = _BARE_6_RE.fullmatch(upper)
            if m_bare:
                code = m_bare.group(1)
                norm = normalize_a_share_symbol(code)
                disp = norm
                if conn is not None and _table_exists(conn, "dim_assets"):
                    row = conn.execute(
                        "SELECT name FROM dim_assets WHERE symbol = ? LIMIT 1",
                        (norm,),
                    ).fetchone()
                    if row and row[0]:
                        disp = str(row[0])
                return ("stock", norm, disp)

            # 8. Fuzzy SW1 industry match (e.g. "有色金属板块" / "通信行业")
            sw_fuzzy = _resolve_sw1_spec(cleaned)
            if sw_fuzzy is not None:
                return ("sector", sw_fuzzy.index_code, sw_fuzzy.name)

        except sqlite3.Error as exc:
            log.warning("classify_asset_query_db_error query=%r error=%s", cleaned, exc)

    return ("unknown", cleaned, cleaned)


_INDEX_FUTURES_MAP: dict[str, tuple[str, str]] = {
    "000300.SH": ("IF0.FUT", "IF 沪深300主力"),
    "000016.SH": ("IH0.FUT", "IH 上证50主力"),
    "000905.SH": ("IC0.FUT", "IC 中证500主力"),
    "000852.SH": ("IM0.FUT", "IM 中证1000主力"),
}
