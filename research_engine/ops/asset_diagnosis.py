"""Phase 2 & 3 Deterministic Quant Engine: Native-Index, SW1 Sector & Mixed Watchlist Diagnosis.

Provides pure, deterministic, local-SQLite + injected-DataHub diagnosis engines for:
1. `classify_asset_query(query_text, *, db_path)` -> Smart router for `/rwb 查 <query>`
   returning `("stock"|"index"|"benchmark"|"sector"|"unknown", canonical_id, display_name)`.
2. `diagnose_native_index(symbol_or_alias, *, db_path, live_quote=None, kline_bars=None, constituents=None)`
   -> Full payload for the Native Index / Macro Benchmark Deep Diagnosis Card.
3. `diagnose_sw1_sector(sector_name, *, db_path, live_quote=None)`
   -> Full payload for the SW1 Sector Deep Diagnosis Card (20D/60D return, crowding, PIT cycle stage,
      Top-5 7-dim resonance leaders).
4. `evaluate_mixed_watchlist(items, *, db_path, live_quotes=None)`
   -> Mixed `stock + index + benchmark + sector` watchlist radar evaluation with live/latest price,
      1D%, 7-dim or trend rating, distance to MA20 / target_buy_price, and buy-zone trigger flags.

Design guarantees:
- ZERO imports of `app.research_web` (strictly complies with `layer-boundaries.json`).
- 100% native index / benchmark protagonists; ETFs appear only as optional 1-line liquidity footnotes.
- Unified 5-tier semantic color palette (`#EF4444` / `#F59E0B` / `#38BDF8` / `#64748B` / `#DC2626`).
- Zero bare `"--"` placeholders and zero raw English regime enums in Chinese display fields.
"""

from __future__ import annotations

import json
import logging
import math
import re
import sqlite3
import statistics
from collections.abc import Sequence
from contextlib import ExitStack
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from core.symbols import normalize_a_share_symbol
from research_engine import DB_PATH
from research_engine.ingest.lake_store import connect_research
from research_engine.knowledge.sw31_cycles import SW31_INDUSTRY_SPECS, Sw1IndustryCycleSpec

log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Unified 5-tier semantic theme tokens (aligned with CARD_THEME Detail #12)
# ---------------------------------------------------------------------------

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


def _compute_price_ladder_and_rr(
    closes: Sequence[float],
    *,
    is_yield: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compute BOLL upper / MA20 / BOLL lower / MA60 + % distances + institutional R/R."""
    vals = [float(x) for x in closes if _f(x) is not None and (is_yield or float(x) > 0)]
    if not vals:
        empty_ladder = {
            "cells": [],
            "boll_upper": None,
            "ma20": None,
            "boll_lower": None,
            "ma60": None,
        }
        empty_rr = {
            "rr_now": None,
            "rr_pullback": None,
            "stop_ref": None,
            "support_ref": None,
            "resistance_ref": None,
            "summary_text": "历史序列不足，暂无法测算点位盈亏比。",
        }
        return empty_ladder, empty_rr

    c0 = vals[-1]
    win20 = vals[-20:]
    ma20 = sum(win20) / len(win20)
    var20 = sum((x - ma20) ** 2 for x in win20) / max(1, len(win20))
    std20 = math.sqrt(max(0.0, var20))
    boll_upper = ma20 + 2.0 * std20
    boll_lower = max(0.0, ma20 - 2.0 * std20) if not is_yield else (ma20 - 2.0 * std20)
    win60 = vals[-60:]
    ma60 = sum(win60) / len(win60)

    digits = 3 if (is_yield or c0 < 20.0) else 2
    d_up = _dist_pct(boll_upper, c0) if not is_yield else round((boll_upper - c0) * 100.0, 1)
    d_m20 = _dist_pct(ma20, c0) if not is_yield else round((ma20 - c0) * 100.0, 1)
    d_lo = _dist_pct(boll_lower, c0) if not is_yield else round((boll_lower - c0) * 100.0, 1)
    d_m60 = _dist_pct(ma60, c0) if not is_yield else round((ma60 - c0) * 100.0, 1)

    def _dist_label(d: float | None) -> str:
        if d is None:
            return "待计算"
        return f"{d:+.1f}bp" if is_yield else _fmt_dist_text(d)

    cells = [
        {
            "key": "boll_upper",
            "label": "布林上轨 · 压力",
            "value": round(boll_upper, digits),
            "dist_pct": d_up,
            "dist_text": _dist_label(d_up),
        },
        {
            "key": "ma20",
            "label": "MA20 · 生命线",
            "value": round(ma20, digits),
            "dist_pct": d_m20,
            "dist_text": _dist_label(d_m20),
        },
        {
            "key": "boll_lower",
            "label": "布林下轨 · 强防守",
            "value": round(boll_lower, digits),
            "dist_pct": d_lo,
            "dist_text": _dist_label(d_lo),
        },
        {
            "key": "ma60",
            "label": "MA60 · 中期牛熊线",
            "value": round(ma60, digits),
            "dist_pct": d_m60,
            "dist_text": _dist_label(d_m60),
        },
    ]
    ladder = {
        "cells": cells,
        "boll_upper": round(boll_upper, digits),
        "ma20": round(ma20, digits),
        "boll_lower": round(boll_lower, digits),
        "ma60": round(ma60, digits),
        "boll_upper_dist_pct": d_up,
        "ma20_dist_pct": d_m20,
        "boll_lower_dist_pct": d_lo,
        "ma60_dist_pct": d_m60,
    }

    if is_yield:
        # For bond yields, rate drop = bond price gain
        summary = (
            f"10Y 利率当前 {c0:.3f}%，20日均值 {ma20:.3f}%（偏离 {(c0 - ma20) * 100:+.1f}bp）；"
            f"布林区间 {boll_lower:.3f}%–{boll_upper:.3f}%"
        )
        rr = {
            "rr_now": None,
            "rr_pullback": None,
            "stop_ref": round(boll_upper, digits),
            "support_ref": round(ma20, digits),
            "resistance_ref": round(boll_lower, digits),
            "summary_text": summary,
        }
        return ladder, rr

    if len(vals) < 5 or std20 <= 1e-9:
        rr = {
            "rr_now": None,
            "rr_pullback": None,
            "stop_ref": round(c0 * 0.95, digits),
            "support_ref": round(ma20, digits),
            "resistance_ref": round(c0 * 1.05, digits),
            "summary_text": f"历史序列偏短（{len(vals)} 个交易日），待补齐 20 日以上日线后计算布林盈亏比",
        }
        return ladder, rr

    below_levels = [x for x in (boll_lower, ma20, ma60) if x < c0 * 0.995]
    stop_ref = (
        boll_lower if boll_lower < c0 * 0.99 else (min(below_levels) if below_levels else c0 * 0.93)
    )
    support_ref = (
        ma20 if (stop_ref < ma20 < c0 * 0.995) else (boll_lower if boll_lower < c0 else ma60)
    )
    resistance_ref = boll_upper

    if resistance_ref <= c0:
        down_pct = max(0.1, (c0 - stop_ref) / max(c0, 1e-6) * 100.0)
        rr_now = None
        rr_pb = None
        summary = (
            f"点位已突破布林上轨（{resistance_ref:.{digits}f}），上方看移动止盈；"
            f"防守底线 {stop_ref:.{digits}f}（-{down_pct:.1f}%）"
        )
    else:
        upside = resistance_ref - c0
        downside = max(c0 - stop_ref, c0 * 0.01)
        rr_now = round(upside / downside, 2)
        rr_pb = (
            round((resistance_ref - support_ref) / max(support_ref - stop_ref, c0 * 0.01), 2)
            if (stop_ref < support_ref < c0 * 0.995 and resistance_ref > support_ref)
            else None
        )
        tier_txt = (
            "赔率充裕" if rr_now >= 2.0 else ("赔率适中" if rr_now >= 1.2 else "追高赔率偏低")
        )
        summary = f"现价盈亏比 {rr_now:.1f}:1（{tier_txt}）"
        if rr_pb is not None:
            summary += f"，回踩支撑 {support_ref:.{digits}f} 升至 {rr_pb:.1f}:1"
        summary += f"，防守止损参考 {stop_ref:.{digits}f}"

    rr = {
        "rr_now": rr_now,
        "rr_pullback": rr_pb,
        "stop_ref": round(stop_ref, digits),
        "support_ref": round(support_ref, digits),
        "resistance_ref": round(resistance_ref, digits),
        "summary_text": summary,
    }
    return ladder, rr


def _resolve_index_composite_rating(
    *,
    tech_info: dict[str, Any],
    close: float,
    ma20: float,
    ma60: float,
    health: dict[str, Any],
    sector_breakdown: Sequence[dict[str, Any]],
    macro_ctx: dict[str, Any],
    is_yield: bool = False,
) -> dict[str, Any]:
    """Upgrade broad-index rating from pure technicals to a transparent 4-dim composite model.

    Weights:
    - Technical trend: 35%
    - Sector structure & constituent breadth: 25%
    - Valuation & ERP (vs 10Y CGB): 25%
    - Fundamental quality (ROE / earnings growth / veto) & futures basis: 15%
    """
    tech_score = float(tech_info.get("score") or 50.0)
    if is_yield or not health.get("total_count"):
        return {
            **tech_info,
            "tech_score": round(tech_score, 1),
            "score_mode": "technical",
            "score_breakdown": {},
        }

    above_ma20 = close >= ma20
    above_ma60 = close >= ma60

    # 1. Sector structure & constituent breadth (25%)
    abv20 = _f(health.get("pct_above_ma20"))
    abv60 = _f(health.get("pct_above_ma60"))
    if abv20 is not None and abv60 is not None:
        breadth_s = 0.6 * abv20 + 0.4 * abv60
    elif abv20 is not None:
        breadth_s = abv20
    else:
        breadth_s = 50.0

    top10_sec = list(sector_breakdown)[:10]
    net_contrib = sum(float(s.get("contrib_20d_pp") or 0.0) for s in top10_sec)
    tot_wt10 = sum(float(s.get("weight_pct") or 0.0) for s in top10_sec)
    pos_wt10 = sum(
        float(s.get("weight_pct") or 0.0)
        for s in top10_sec
        if (s.get("ret_20d_pct") is not None and float(s["ret_20d_pct"]) > 0)
    )
    pos_ratio = (pos_wt10 / tot_wt10) if tot_wt10 > 0 else 0.5
    sector_drive_s = _clamp(50.0 + net_contrib * 7.0 + (pos_ratio - 0.5) * 30.0, 10.0, 95.0)
    sector_breadth_score = round(_clamp(0.6 * breadth_s + 0.4 * sector_drive_s, 10.0, 95.0), 1)

    # 2. Valuation & ERP (25%)
    erp_v = _f(health.get("erp_pct"))
    pe_v = _f(health.get("weighted_pe_ttm"))
    if erp_v is not None:
        val_s = 55.0 + (erp_v - 3.0) * 12.0
        if pe_v is not None:
            if pe_v <= 15.5:
                val_s += 4.0
            elif pe_v >= 45.0:
                val_s -= 8.0
    elif pe_v is not None and pe_v > 0:
        if pe_v <= 14.0:
            val_s = 82.0
        elif pe_v <= 20.0:
            val_s = 68.0
        elif pe_v <= 32.0:
            val_s = 52.0
        elif pe_v <= 50.0:
            val_s = 36.0
        else:
            val_s = 22.0
    else:
        val_s = 50.0
    valuation_score = round(_clamp(val_s, 10.0, 95.0), 1)

    # 3. Fundamental quality & derivatives capital sentiment (15%)
    q_s = 50.0
    roe_v = _f(health.get("weighted_roe_pct"))
    yoy_v = _f(health.get("median_yoy_ni_pct"))
    veto_wt = _f(health.get("vetoed_weight_pct")) or 0.0
    if roe_v is not None:
        if roe_v >= 15.0:
            q_s += 18.0
        elif roe_v >= 10.0:
            q_s += 10.0
        elif roe_v >= 6.0:
            q_s += 3.0
        elif roe_v < 4.0:
            q_s -= 10.0
    if yoy_v is not None:
        q_s += _clamp(yoy_v * 0.6, -15.0, 18.0)
    q_s -= min(20.0, veto_wt * 6.0)
    fut_info = macro_ctx.get("futures") if isinstance(macro_ctx.get("futures"), dict) else None
    basis_pct = _f(fut_info.get("basis_pct")) if fut_info else None
    if basis_pct is not None:
        if basis_pct >= 0.3:
            q_s += 6.0
        elif basis_pct <= -2.0:
            q_s -= 6.0
        elif basis_pct <= -0.5:
            q_s -= 2.0
    quality_capital_score = round(_clamp(q_s, 10.0, 95.0), 1)

    composite = round(
        _clamp(
            0.35 * tech_score
            + 0.25 * sector_breadth_score
            + 0.25 * valuation_score
            + 0.15 * quality_capital_score,
            5.0,
            96.0,
        ),
        1,
    )

    breakdown = {
        "tech_score": round(tech_score, 1),
        "sector_breadth_score": sector_breadth_score,
        "valuation_score": valuation_score,
        "quality_capital_score": quality_capital_score,
        "weights": {
            "tech": 0.35,
            "sector_breadth": 0.25,
            "valuation": 0.25,
            "quality_capital": 0.15,
        },
    }

    tech_tier = str(tech_info.get("tier") or "")
    if composite >= 70.0 and above_ma20 and above_ma60:
        theme = dict(SEMANTIC_THEMES["strong_bull"])
        rating, short_tag = "强势多头 · 顺势超配", "顺势超配"
        action = "趋势、行业宽度与估值共振向好，可沿 20 日均线回踩分批超配"
    elif tech_tier == "warning_overheat" or (tech_score >= 75.0 and valuation_score <= 38.0):
        theme = dict(SEMANTIC_THEMES["warning_overheat"])
        rating, short_tag = "高位偏热 · 持有勿追", "持有勿追"
        action = "短期趋势偏热且估值安全垫偏薄，底仓设移动止盈，等回踩 20 日线低吸"
    elif composite < 38.0 or (
        tech_tier == "veto_danger" and valuation_score < 45.0 and composite < 42.0
    ):
        theme = dict(SEMANTIC_THEMES["weak_defensive"])
        rating, short_tag = "破位下行 · 严格回避", "破位回避"
        action = "趋势破位且缺乏低估安全垫，保持防守观望，等待右侧放量企稳"
    elif (not above_ma60) and valuation_score >= 70.0 and composite >= 45.0:
        theme = dict(SEMANTIC_THEMES["neutral"])
        rating, short_tag = "低估磨底 · 左侧观察", "左侧观察"
        erp_hint = f"（ERP {erp_v:+.1f}%）" if erp_v is not None else ""
        action = f"估值性价比偏高{erp_hint}，但趋势仍弱于牛熊线，待收复 20 日线再右侧介入"
    elif abv20 is not None and abv20 < 40.0 and net_contrib > 0.5:
        theme = dict(SEMANTIC_THEMES["neutral"])
        rating, short_tag = "结构分化 · 聚焦强赛道", "聚焦强赛道"
        action = f"仅 {abv20:.0f}% 成分站 20 日线，指数靠强势权重拉动，聚焦领涨行业不盲追指数"
    elif composite < 48.0:
        theme = dict(SEMANTIC_THEMES["weak_defensive"])
        rating, short_tag = "弱势承压 · 防御低配", "弱势低配"
        action = "行业宽度偏弱且受均线压制，控制仓位，待放量站回 20 日线再加仓"
    else:
        theme = dict(SEMANTIC_THEMES["neutral"])
        rating, short_tag = "箱体震荡 · 均衡标配", "均衡标配"
        action = "估值与行业结构基本均衡，依托 20 日线与布林区间高抛低吸"

    return {
        "score": composite,
        "tech_score": round(tech_score, 1),
        "tier": theme["tier"],
        "rating": rating,
        "short_tag": short_tag,
        "action": action,
        "theme": theme,
        "score_mode": "composite_4dim",
        "score_breakdown": breakdown,
    }


def _resolve_index_5tier_rating(
    *,
    close: float,
    ma20: float,
    ma60: float,
    boll_upper: float,
    boll_lower: float,
    ret_20d_pct: float,
    ret_60d_pct: float,
    pe_pctile: float | None = None,
    is_yield: bool = False,
) -> dict[str, Any]:
    """Deterministic 5-tier trend/allocation rating with unified semantic color."""
    has_band_width = (boll_upper - boll_lower) > max(abs(ma20) * 0.004, 1e-6)
    if is_yield:
        # For bond yields, falling yield = bull market for bond prices
        eff_ret20 = -ret_20d_pct
        eff_ret60 = -ret_60d_pct
        above_ma20 = close < ma20
        above_ma60 = close < ma60
        overstretched = has_band_width and (close <= boll_lower)
        broken_down = has_band_width and (close >= boll_upper) and (eff_ret20 < -3.0)
    else:
        eff_ret20 = ret_20d_pct
        eff_ret60 = ret_60d_pct
        above_ma20 = close >= ma20
        above_ma60 = close >= ma60
        overstretched = (has_band_width and close >= boll_upper * 0.998) or (
            eff_ret20 >= 15.0 and (pe_pctile is None or pe_pctile >= 75.0)
        )
        broken_down = (
            (not above_ma20) and (not above_ma60) and eff_ret20 <= -7.0 and eff_ret60 <= -10.0
        )

    # Score in [0, 100]
    score = 50.0
    score += 14.0 if above_ma20 else -12.0
    score += 14.0 if above_ma60 else -12.0
    score += _clamp(eff_ret20 * 1.1, -18.0, 18.0)
    score += _clamp(eff_ret60 * 0.45, -14.0, 14.0)
    if pe_pctile is not None:
        if pe_pctile <= 30.0:
            score += 8.0
        elif pe_pctile >= 85.0:
            score -= 8.0
    score = round(_clamp(score, 5.0, 96.0), 1)

    if broken_down or score < 30.0:
        theme = dict(SEMANTIC_THEMES["veto_danger"])
        return {
            "score": score,
            "tier": "veto_danger",
            "rating": "破位下行 · 严格回避",
            "short_tag": "破位回避",
            "action": "跌破中期牛熊线且趋势空头排列，保持防守观望，严禁左侧接飞刀",
            "theme": theme,
        }
    if overstretched:
        theme = dict(SEMANTIC_THEMES["warning_overheat"])
        return {
            "score": score,
            "tier": "warning_overheat",
            "rating": "高位偏热 · 持有勿追",
            "short_tag": "持有勿追",
            "action": "短期乖离偏大或触及布林上轨，底仓设移动止盈，等待回踩 MA20 低吸",
            "theme": theme,
        }
    if score >= 68.0 and above_ma20 and above_ma60:
        theme = dict(SEMANTIC_THEMES["strong_bull"])
        return {
            "score": score,
            "tier": "strong_bull",
            "rating": "强势多头 · 顺势超配",
            "short_tag": "顺势超配",
            "action": "均线多头排列且动量占优，可沿 MA20 回踩分批超配",
            "theme": theme,
        }
    if score < 46.0 or (not above_ma20 and not above_ma60):
        theme = dict(SEMANTIC_THEMES["weak_defensive"])
        return {
            "score": score,
            "tier": "weak_defensive",
            "rating": "弱势承压 · 防御低配",
            "short_tag": "弱势低配",
            "action": "运行于双均线下方，控制仓位等待放量站回 MA20 确认右侧信号",
            "theme": theme,
        }
    theme = dict(SEMANTIC_THEMES["neutral"])
    return {
        "score": score,
        "tier": "neutral",
        "rating": "箱体震荡 · 均衡标配",
        "short_tag": "均衡标配",
        "action": "中期趋势震荡拉锯，依托布林下轨与 MA20 区间高抛低吸",
        "theme": theme,
    }


def _load_bars_for_native_asset(
    conn: sqlite3.Connection | None,
    spec: NativeAssetSpec,
    *,
    kline_bars: Sequence[dict[str, Any]] | None = None,
    limit: int = 120,
) -> tuple[list[dict[str, Any]], str]:
    """Return `(ascending_bars, data_source_note)` with keys `{date, close, high, low, volume, amount, pe_ttm, pb_mrq}`."""
    if kline_bars:
        parsed: list[dict[str, Any]] = []
        for bar in kline_bars:
            if not isinstance(bar, dict):
                continue
            dt = str(bar.get("date") or bar.get("trade_date") or bar.get("business_date") or "")
            c = _f(bar.get("close") if bar.get("close") is not None else bar.get("value"))
            if not dt or c is None or (not spec.is_yield and c <= 0):
                continue
            parsed.append(
                {
                    "date": dt[:10],
                    "close": c,
                    "high": _f(bar.get("high")) or c,
                    "low": _f(bar.get("low")) or c,
                    "volume": _f(bar.get("volume")) or 0.0,
                    "amount": _f(bar.get("amount")) or 0.0,
                    "pe_ttm": _f(bar.get("pe_ttm")),
                    "pb_mrq": _f(bar.get("pb_mrq")),
                }
            )
        parsed.sort(key=lambda x: x["date"])
        if parsed:
            return parsed[-limit:], "datahub_injected"

    if conn is None:
        return [], "unavailable"

    # Yield series: macro_series_pit -> bond_daily_raw
    if spec.is_yield:
        if _table_exists(conn, "macro_series_pit"):
            rows = conn.execute(
                """
                SELECT business_date, value FROM macro_series_pit
                WHERE series_id = ? AND value IS NOT NULL
                ORDER BY business_date DESC LIMIT ?
                """,
                (spec.canonical_id, limit),
            ).fetchall()
            if rows:
                return (
                    [
                        {
                            "date": str(r[0])[:10],
                            "close": float(r[1]),
                            "high": float(r[1]),
                            "low": float(r[1]),
                            "volume": 0.0,
                            "amount": 0.0,
                            "pe_ttm": None,
                            "pb_mrq": None,
                        }
                        for r in reversed(rows)
                        if _f(r[1]) is not None
                    ],
                    "pit_macro_series",
                )
        if _table_exists(conn, "bond_daily_raw"):
            rows = conn.execute(
                """
                SELECT trade_date, close FROM bond_daily_raw
                WHERE symbol = ? AND close IS NOT NULL
                ORDER BY trade_date DESC LIMIT ?
                """,
                (spec.canonical_id, limit),
            ).fetchall()
            if rows:
                return (
                    [
                        {
                            "date": str(r[0])[:10],
                            "close": float(r[1]),
                            "high": float(r[1]),
                            "low": float(r[1]),
                            "volume": 0.0,
                            "amount": 0.0,
                            "pe_ttm": None,
                            "pb_mrq": None,
                        }
                        for r in reversed(rows)
                        if _f(r[1]) is not None
                    ],
                    "pit_bond_daily",
                )
        return [], "unavailable"

    # Try bars_daily_raw first
    if _table_exists(conn, "bars_daily_raw"):
        cols = _table_columns(conn, "bars_daily_raw")
        pe_expr = "pe_ttm" if "pe_ttm" in cols else "NULL AS pe_ttm"
        pb_expr = "pb_mrq" if "pb_mrq" in cols else "NULL AS pb_mrq"
        rows = conn.execute(
            f"""
            SELECT trade_date, close, high, low, volume, amount, {pe_expr}, {pb_expr}
            FROM bars_daily_raw
            WHERE symbol = ? AND close IS NOT NULL
            ORDER BY trade_date DESC LIMIT ?
            """,
            (spec.canonical_id, limit),
        ).fetchall()
        if rows:
            return (
                [
                    {
                        "date": str(r["trade_date"])[:10],
                        "close": float(r["close"]),
                        "high": _f(r["high"]) or float(r["close"]),
                        "low": _f(r["low"]) or float(r["close"]),
                        "volume": _f(r["volume"]) or 0.0,
                        "amount": _f(r["amount"]) or 0.0,
                        "pe_ttm": _f(r["pe_ttm"]),
                        "pb_mrq": _f(r["pb_mrq"]),
                    }
                    for r in reversed(rows)
                    if _f(r["close"]) is not None and float(r["close"]) > 0
                ],
                "pit_bars_daily",
            )

    # Try derivatives_daily_raw for futures benchmarks (AU0.FUT / CU0.FUT / SC0.FUT)
    for sym_try in (spec.canonical_id, *spec.fallback_db_symbols):
        if _table_exists(conn, "derivatives_daily_raw"):
            rows = conn.execute(
                """
                SELECT trade_date, close, high, low, volume, amount
                FROM derivatives_daily_raw
                WHERE symbol = ? AND close IS NOT NULL
                ORDER BY trade_date DESC LIMIT ?
                """,
                (sym_try, limit),
            ).fetchall()
            if rows:
                src = "pit_derivatives" if sym_try == spec.canonical_id else f"pit_proxy:{sym_try}"
                return (
                    [
                        {
                            "date": str(r["trade_date"])[:10],
                            "close": float(r["close"]),
                            "high": _f(r["high"]) or float(r["close"]),
                            "low": _f(r["low"]) or float(r["close"]),
                            "volume": _f(r["volume"]) or 0.0,
                            "amount": _f(r["amount"]) or 0.0,
                            "pe_ttm": None,
                            "pb_mrq": None,
                        }
                        for r in reversed(rows)
                        if _f(r["close"]) is not None and float(r["close"]) > 0
                    ],
                    src,
                )
        if _table_exists(conn, "macro_series_pit"):
            rows = conn.execute(
                """
                SELECT business_date, value FROM macro_series_pit
                WHERE series_id = ? AND value IS NOT NULL
                ORDER BY business_date DESC LIMIT ?
                """,
                (sym_try, limit),
            ).fetchall()
            if rows:
                src = "pit_macro_series" if sym_try == spec.canonical_id else f"pit_proxy:{sym_try}"
                return (
                    [
                        {
                            "date": str(r[0])[:10],
                            "close": float(r[1]),
                            "high": float(r[1]),
                            "low": float(r[1]),
                            "volume": 0.0,
                            "amount": 0.0,
                            "pe_ttm": None,
                            "pb_mrq": None,
                        }
                        for r in reversed(rows)
                        if _f(r[1]) is not None and float(r[1]) > 0
                    ],
                    src,
                )

    return [], "unavailable"


def _compute_stock_7dim_quick(
    conn: sqlite3.Connection,
    symbols: Sequence[str],
    *,
    live_quotes: dict[str, dict[str, Any]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Compute deterministic 7-dim resonance + MA20/BOLL metrics for a batch of A-share stocks."""
    if not symbols or not _table_exists(conn, "bars_daily_raw"):
        return {}

    unique_syms = sorted(set(symbols))
    placeholders = ",".join("?" for _ in unique_syms)

    # Latest veto flags (use single-symbol MAX(trade_date) index seek instead of full-table scan)
    vetoed: set[str] = set()
    if _table_exists(conn, "veto_flags_daily") and unique_syms:
        try:
            v_dt_row = conn.execute(
                "SELECT MAX(trade_date) FROM veto_flags_daily WHERE symbol = ?",
                (unique_syms[0],),
            ).fetchone()
            v_dt = str(v_dt_row[0]) if (v_dt_row and v_dt_row[0]) else None
            if not v_dt:
                v_dt_row = conn.execute("SELECT MAX(trade_date) FROM veto_flags_daily").fetchone()
                v_dt = str(v_dt_row[0]) if (v_dt_row and v_dt_row[0]) else None
            if v_dt:
                vrows = conn.execute(
                    f"""
                    SELECT symbol FROM veto_flags_daily
                    WHERE is_vetoed = 1
                      AND symbol IN ({placeholders})
                      AND trade_date = ?
                    """,
                    (*unique_syms, v_dt),
                ).fetchall()
                vetoed = {str(r[0]) for r in vrows}
        except sqlite3.Error:
            vetoed = set()

    # Latest ROE / YoY net profit from financial_records_pit (supports both V2 wide columns & legacy EAV rows)
    fin_by_sym: dict[str, dict[str, float]] = {}
    if _table_exists(conn, "financial_records_pit"):
        try:
            fcols = _table_columns(conn, "financial_records_pit")
            if "roe_avg" in fcols and "yoy_ni" in fcols:
                frows_w = conn.execute(
                    f"""
                    SELECT symbol, roe_avg, yoy_ni
                    FROM financial_records_pit
                    WHERE symbol IN ({placeholders})
                      AND (roe_avg IS NOT NULL OR yoy_ni IS NOT NULL)
                    ORDER BY business_date DESC, available_at DESC
                    """,
                    tuple(unique_syms),
                ).fetchall()
                for r in frows_w:
                    s = str(r[0])
                    bucket = fin_by_sym.setdefault(s, {})
                    r_v = _f(r[1])
                    y_v = _f(r[2])
                    if r_v is not None and "roe" not in bucket:
                        bucket["roe"] = r_v * 100.0 if abs(r_v) <= 2.5 else r_v
                    if y_v is not None and "yoy_ni" not in bucket:
                        bucket["yoy_ni"] = y_v * 100.0 if abs(y_v) <= 10.0 else y_v
            if "metric_key" in fcols and "value_num" in fcols:
                frows = conn.execute(
                    f"""
                    SELECT symbol, metric_key, value_num
                    FROM financial_records_pit
                    WHERE symbol IN ({placeholders})
                      AND metric_key IN ('roe', 'roe_ttm', 'net_profit_yoy', 'yoy_ni')
                      AND value_num IS NOT NULL
                    ORDER BY available_at DESC, business_date DESC
                    """,
                    tuple(unique_syms),
                ).fetchall()
                for r in frows:
                    s = str(r[0])
                    mk = str(r[1])
                    val = _f(r[2])
                    if val is None:
                        continue
                    bucket = fin_by_sym.setdefault(s, {})
                    if mk in {"roe", "roe_ttm"} and "roe" not in bucket:
                        bucket["roe"] = val
                    elif mk in {"net_profit_yoy", "yoy_ni"} and "yoy_ni" not in bucket:
                        bucket["yoy_ni"] = val
        except sqlite3.Error:
            fin_by_sym = {}

    bar_cols = _table_columns(conn, "bars_daily_raw")
    low_expr = "low" if "low" in bar_cols else "close AS low"
    amt_expr = "amount" if "amount" in bar_cols else "0 AS amount"
    pe_expr = "pe_ttm" if "pe_ttm" in bar_cols else "NULL AS pe_ttm"
    pb_expr = "pb_mrq" if "pb_mrq" in bar_cols else "NULL AS pb_mrq"

    rows = conn.execute(
        f"""
        SELECT symbol, trade_date, close, {low_expr}, {amt_expr}, {pe_expr}, {pb_expr}
        FROM bars_daily_raw
        WHERE symbol IN ({placeholders}) AND close IS NOT NULL
        ORDER BY symbol, trade_date DESC
        """,
        tuple(unique_syms),
    ).fetchall()

    by_sym: dict[str, list[Any]] = {}
    for r in rows:
        sym = str(r["symbol"])
        lst = by_sym.setdefault(sym, [])
        if len(lst) < 65:
            lst.append(r)

    out: dict[str, dict[str, Any]] = {}
    for sym in unique_syms:
        desc_rows = by_sym.get(sym) or []
        asc_rows = list(reversed(desc_rows))
        closes = [
            float(r["close"])
            for r in asc_rows
            if _f(r["close"]) is not None and float(r["close"]) > 0
        ]
        if not closes:
            continue

        lq = (live_quotes or {}).get(sym) or {}
        live_px = _f(lq.get("price") if lq.get("price") is not None else lq.get("close"))
        live_pct = _f(
            lq.get("change_pct") if lq.get("change_pct") is not None else lq.get("pct_chg")
        )
        as_of = str(lq.get("as_of") or lq.get("trade_date") or asc_rows[-1]["trade_date"])[:10]

        c_prev = closes[-2] if len(closes) >= 2 else closes[-1]
        if live_px is not None and live_px > 0:
            c0 = live_px
            pct_1d = live_pct if live_pct is not None else round((c0 / closes[-1] - 1.0) * 100.0, 2)
            eff_closes = (
                [*closes[:-1], c0]
                if as_of == str(asc_rows[-1]["trade_date"])[:10]
                else [*closes, c0]
            )
            is_live = True
        else:
            c0 = closes[-1]
            pct_1d = (
                round((c0 / c_prev - 1.0) * 100.0, 2) if len(closes) >= 2 and c_prev > 0 else 0.0
            )
            eff_closes = closes
            is_live = False

        ret_20d = (
            round((c0 / eff_closes[-21] - 1.0) * 100.0, 2)
            if len(eff_closes) >= 21 and eff_closes[-21] > 0
            else round((c0 / eff_closes[0] - 1.0) * 100.0, 2)
        )
        win20 = eff_closes[-20:]
        ma20 = sum(win20) / len(win20)
        var20 = sum((x - ma20) ** 2 for x in win20) / max(1, len(win20))
        std20 = math.sqrt(max(0.0, var20))
        boll_lower = max(0.0, ma20 - 2.0 * std20)
        boll_upper = ma20 + 2.0 * std20
        ma60 = sum(eff_closes[-60:]) / len(eff_closes[-60:])

        rets = [
            eff_closes[i] / eff_closes[i - 1] - 1.0
            for i in range(max(1, len(eff_closes) - 20), len(eff_closes))
            if eff_closes[i - 1] > 0
        ]
        mean_r = sum(rets) / max(1, len(rets))
        vol20_pct = (
            math.sqrt(sum((x - mean_r) ** 2 for x in rets) / max(1, len(rets))) * 100.0
            if rets
            else 2.0
        )

        amts = [_f(r["amount"]) or 0.0 for r in asc_rows[-20:]]
        avg_amt = sum(amts) / max(1, len(amts))
        lows = [
            _f(r["low"]) for r in asc_rows[-20:] if _f(r["low"]) is not None and float(r["low"]) > 0
        ]
        low20 = min(lows) if lows else c0 * 0.92
        stop_px = round(min(low20, c0 * 0.92), 2)
        upside_target = max(max(win20) * 1.12, boll_upper, c0 * 1.15)
        rr_ratio = round((upside_target - c0) / max(c0 - stop_px, c0 * 0.03), 1)

        pe = (
            _f(lq.get("pe_ttm")) if _f(lq.get("pe_ttm")) is not None else _f(asc_rows[-1]["pe_ttm"])
        )
        pb = (
            _f(lq.get("pb_mrq")) if _f(lq.get("pb_mrq")) is not None else _f(asc_rows[-1]["pb_mrq"])
        )
        fin = fin_by_sym.get(sym) or {}
        roe = fin.get("roe")
        yoy_ni = fin.get("yoy_ni")
        is_vetoed = sym in vetoed

        # 7-dim composite resonance score (0..100)
        s_val = (
            82.0
            if (pe is not None and 0 < pe <= 18)
            else (70.0 if (pe is not None and pe <= 32) else 56.0)
        )
        s_mom = _clamp(58.0 + ret_20d * 1.1, 30.0, 92.0)
        s_trend = 82.0 if (c0 >= ma20 and c0 >= ma60) else (65.0 if c0 >= ma20 * 0.98 else 44.0)
        s_vol = 82.0 if vol20_pct <= 2.3 else (68.0 if vol20_pct <= 3.6 else 52.0)
        s_liq = 82.0 if avg_amt >= 3e8 else (72.0 if avg_amt >= 8e7 else 60.0)
        s_rr = 85.0 if rr_ratio >= 2.5 else (72.0 if rr_ratio >= 1.6 else 56.0)
        if is_vetoed:
            s_fund = 15.0
        elif roe is not None and roe >= 15.0:
            s_fund = 86.0
        elif roe is not None and roe >= 8.0:
            s_fund = 74.0
        else:
            s_fund = 72.0
        comp = round((s_val + s_mom + s_trend + s_vol + s_liq + s_rr + s_fund) / 7.0, 1)

        if is_vetoed:
            theme = dict(SEMANTIC_THEMES["veto_danger"])
            rating, short_tag = "回避 · 排雷否决", "禁止买入"
        elif comp >= 72.0:
            theme = dict(SEMANTIC_THEMES["strong_bull"])
            rating, short_tag = "强烈关注 · 逢低可买", "逢低可买"
        elif comp >= 62.0:
            theme = dict(SEMANTIC_THEMES["warning_overheat"])
            rating, short_tag = "偏多跟踪 · 回踩低吸", "回踩低吸"
        elif comp < 48.0:
            theme = dict(SEMANTIC_THEMES["weak_defensive"])
            rating, short_tag = "弱势回避 · 观望为主", "弱势观望"
        else:
            theme = dict(SEMANTIC_THEMES["neutral"])
            rating, short_tag = "中性观望 · 区间应对", "中性观望"

        out[sym] = {
            "symbol": sym,
            "as_of_date": as_of,
            "is_live": is_live,
            "close": round(c0, 2),
            "pct_chg_1d": round(pct_1d, 2),
            "ret_20d_pct": ret_20d,
            "ma20": round(ma20, 2),
            "ma60": round(ma60, 2),
            "boll_upper": round(boll_upper, 2),
            "boll_lower": round(boll_lower, 2),
            "dist_to_ma20_pct": _dist_pct(c0, ma20),
            "pe_ttm": round(pe, 1) if pe is not None else None,
            "pb_mrq": round(pb, 2) if pb is not None else None,
            "roe_pct": round(roe, 1) if roe is not None else None,
            "yoy_ni_pct": round(yoy_ni, 1) if yoy_ni is not None else None,
            "avg_amt_mn": round(avg_amt / 1e6, 1),
            "ref_stop_loss": stop_px,
            "rr_ratio": rr_ratio,
            "resonance_score": comp,
            "is_vetoed": is_vetoed,
            "rating": rating,
            "short_tag": short_tag,
            "theme": theme,
        }
    return out


# ---------------------------------------------------------------------------
# 1. Smart Asset Query Router
# ---------------------------------------------------------------------------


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


# ---------------------------------------------------------------------------
# 2. Native Index & Macro Benchmark Deep Diagnosis
# ---------------------------------------------------------------------------


_INDEX_FUTURES_MAP: dict[str, tuple[str, str]] = {
    "000300.SH": ("IF0.FUT", "IF 沪深300主力"),
    "000016.SH": ("IH0.FUT", "IH 上证50主力"),
    "000905.SH": ("IC0.FUT", "IC 中证500主力"),
    "000852.SH": ("IM0.FUT", "IM 中证1000主力"),
}


def _latest_macro_series(
    conn: sqlite3.Connection,
    series_id: str,
    *,
    with_prev_n: int = 0,
) -> tuple[float | None, str | None, float | None]:
    """Return (latest_value, latest_date, delta_vs_prev_n) from `macro_series_pit` safely."""
    if not _table_exists(conn, "macro_series_pit"):
        return (None, None, None)
    try:
        lim = max(1, with_prev_n + 1)
        rows = conn.execute(
            """
            SELECT business_date, value
            FROM macro_series_pit
            WHERE series_id = ? AND value IS NOT NULL
            ORDER BY business_date DESC
            LIMIT ?
            """,
            (series_id, lim),
        ).fetchall()
        if not rows:
            return (None, None, None)
        v0 = _f(rows[0]["value"])
        dt0 = str(rows[0]["business_date"])[:10]
        delta = None
        if with_prev_n > 0 and len(rows) > 1 and v0 is not None:
            v_prev = _f(rows[-1]["value"])
            if v_prev is not None:
                delta = round(v0 - v_prev, 2)
        return (v0, dt0, delta)
    except sqlite3.Error as exc:
        log.warning("macro_series_read_failed series=%s err=%s", series_id, exc)
        return (None, None, None)


def _load_index_macro_and_derivatives(
    conn: sqlite3.Connection | None,
    spec: NativeAssetSpec,
    *,
    spot_close: float,
) -> dict[str, Any]:
    """Load non-technical derivatives, macro anchors, and style regime from local PIT lake."""
    ctx: dict[str, Any] = {}
    if conn is None:
        return ctx

    # 1. CN broad equity index: stock-index futures basis + market style + margin balance + 10Y yield
    if spec.market == "CN" and not spec.is_yield:
        fut_meta = _INDEX_FUTURES_MAP.get(spec.canonical_id)
        if fut_meta and _table_exists(conn, "derivatives_daily_raw"):
            fut_sym, fut_name = fut_meta
            try:
                frow = conn.execute(
                    """
                    SELECT trade_date, close, open_interest, pct_chg
                    FROM derivatives_daily_raw
                    WHERE symbol = ? AND close IS NOT NULL
                    ORDER BY trade_date DESC LIMIT 1
                    """,
                    (fut_sym,),
                ).fetchone()
                if frow is not None and spot_close > 0:
                    f_close = float(frow["close"])
                    basis_pct = round((f_close / spot_close - 1.0) * 100.0, 2)
                    oi_val = _f(frow["open_interest"])
                    ctx["futures"] = {
                        "symbol": fut_sym,
                        "name": fut_name,
                        "trade_date": str(frow["trade_date"])[:10],
                        "close": round(f_close, 2),
                        "basis_pct": basis_pct,
                        "basis_label": (
                            f"升水 {basis_pct:+.2f}%"
                            if basis_pct > 0.05
                            else (f"贴水 {basis_pct:+.2f}%" if basis_pct < -0.05 else "平水 0.00%")
                        ),
                        "open_interest_wan": round(oi_val / 10000.0, 1) if oi_val else None,
                    }
            except sqlite3.Error as exc:
                log.warning("index_futures_read_failed sym=%s err=%s", fut_sym, exc)

        if _table_exists(conn, "market_regime_daily"):
            try:
                mrow = conn.execute("""
                    SELECT trade_date, regime_label, trend_score, bubble_temp_score,
                           growth_vs_value_20d, large_vs_small_20d, details_json
                    FROM market_regime_daily
                    ORDER BY trade_date DESC LIMIT 1
                    """).fetchone()
                if mrow is not None:
                    details = {}
                    try:
                        details = json.loads(mrow["details_json"] or "{}")
                    except (TypeError, ValueError):
                        details = {}
                    cn10y = _f(details.get("cn_bond_10y"))
                    if cn10y is None:
                        cn10y, _, _ = _latest_macro_series(conn, "CN_BOND_10Y")
                    ctx["market_style"] = {
                        "trade_date": str(mrow["trade_date"])[:10],
                        "bubble_temp_score": (
                            round(float(mrow["bubble_temp_score"]), 1)
                            if _f(mrow["bubble_temp_score"]) is not None
                            else None
                        ),
                        "large_vs_small_20d": (
                            round(float(mrow["large_vs_small_20d"]), 1)
                            if _f(mrow["large_vs_small_20d"]) is not None
                            else None
                        ),
                        "growth_vs_value_20d": (
                            round(float(mrow["growth_vs_value_20d"]), 1)
                            if _f(mrow["growth_vs_value_20d"]) is not None
                            else None
                        ),
                        "cn_bond_10y_pct": round(cn10y, 3) if cn10y is not None else None,
                    }
            except sqlite3.Error as exc:
                log.warning("market_regime_read_failed err=%s", exc)

        margin_val, margin_dt, margin_chg20 = _latest_macro_series(
            conn, "CN_MARGIN_BALANCE_TOTAL_YI", with_prev_n=20
        )
        if margin_val is not None:
            ctx["margin"] = {
                "balance_yi": round(margin_val, 0),
                "as_of": margin_dt,
                "chg_20d_yi": round(margin_chg20, 0) if margin_chg20 is not None else None,
            }

    # 2. Gold benchmarks: US 10Y yield anchor + PBOC gold reserves (USD bn) + SHFE AU0
    elif spec.canonical_id in {"GC.CMX", "XAUUSD", "AU9999.SGE"}:
        us10y, _, us10y_chg = _latest_macro_series(conn, "US_BOND_10Y", with_prev_n=20)
        pboc_res, pboc_dt, _ = _latest_macro_series(conn, "CN_PBOC_GOLD_RESERVES")
        anchors: list[str] = []
        if us10y is not None:
            chg_s = f"（20日 {us10y_chg * 100:+.0f}bp）" if us10y_chg is not None else ""
            anchors.append(f"美债10Y {us10y:.2f}%{chg_s}")
        if pboc_res is not None:
            anchors.append(f"中国黄金储备 {pboc_res:.0f}亿美元（{str(pboc_dt or '')[:7]}）")
        if _table_exists(conn, "derivatives_daily_raw"):
            try:
                arow = conn.execute(
                    "SELECT close, pct_chg FROM derivatives_daily_raw WHERE symbol='AU0.FUT' ORDER BY trade_date DESC LIMIT 1"
                ).fetchone()
                if arow is not None and _f(arow["close"]) is not None:
                    p_s = (
                        f" {float(arow['pct_chg']):+.2f}%"
                        if _f(arow["pct_chg"]) is not None
                        else ""
                    )
                    anchors.append(f"沪金主力 {float(arow['close']):.2f}元/克{p_s}")
            except sqlite3.Error:
                pass
        if anchors:
            ctx["macro_anchors"] = anchors

    # 3. China 10Y Treasury yield: 10Y-2Y term spread + CPI + PMI + T0 futures
    elif spec.canonical_id == "CN_BOND_10Y":
        spread, _, _ = _latest_macro_series(conn, "CN_BOND_10Y_2Y")
        cpi, cpi_dt, _ = _latest_macro_series(conn, "CN_CPI_YOY")
        pmi, pmi_dt, _ = _latest_macro_series(conn, "CN_PMI_MFG")
        anchors = []
        if spread is not None:
            anchors.append(f"10Y-2Y利差 {spread * 100:.0f}bp")
        if cpi is not None:
            anchors.append(f"CPI同比 {cpi:+.1f}%（{str(cpi_dt or '')[:7]}）")
        if pmi is not None:
            anchors.append(f"制造业PMI {pmi:.1f}（{str(pmi_dt or '')[:7]}）")
        if _table_exists(conn, "derivatives_daily_raw"):
            try:
                trow = conn.execute(
                    "SELECT close, pct_chg FROM derivatives_daily_raw WHERE symbol='T0.FUT' ORDER BY trade_date DESC LIMIT 1"
                ).fetchone()
                if trow is not None and _f(trow["close"]) is not None:
                    p_s = (
                        f" {float(trow['pct_chg']):+.2f}%"
                        if _f(trow["pct_chg"]) is not None
                        else ""
                    )
                    anchors.append(f"10Y国债期货T0 {float(trow['close']):.3f}{p_s}")
            except sqlite3.Error:
                pass
        if anchors:
            ctx["macro_anchors"] = anchors

    return ctx


def _compute_index_lookthrough(
    conn: sqlite3.Connection | None,
    index_code: str,
    *,
    as_of_date: str,
    cn_bond_10y: float | None = None,
) -> dict[str, Any]:
    """Bottom-up look-through of a broad index into SW1 sectors, constituent health, valuation & top weights."""
    if conn is None or not _table_exists(conn, "industry_membership_pit"):
        return {}
    try:
        eff_row = conn.execute(
            "SELECT MAX(effective_from) FROM industry_membership_pit WHERE index_code = ?",
            (index_code,),
        ).fetchone()
        latest_eff = str(eff_row[0]) if (eff_row and eff_row[0]) else None
        if not latest_eff:
            return {}

        mcols = _table_columns(conn, "industry_membership_pit")
        has_dim = _table_exists(conn, "dim_assets")
        dim_cols = _table_columns(conn, "dim_assets") if has_dim else set()
        sel_name = "d.name" if (has_dim and "name" in dim_cols) else "m.symbol"
        sel_sec = "d.sector_sw1" if (has_dim and "sector_sw1" in dim_cols) else "NULL"
        join_dim = "LEFT JOIN dim_assets d ON d.symbol = m.symbol" if has_dim else ""
        has_wt = "weight" in mcols

        mrows = conn.execute(
            f"""
            SELECT m.symbol, {sel_name} AS name, {sel_sec} AS sector_sw1,
                   {"m.weight" if has_wt else "NULL"} AS weight
            FROM industry_membership_pit m
            {join_dim}
            WHERE m.index_code = ? AND m.effective_from = ?
            ORDER BY COALESCE({"m.weight" if has_wt else "0"}, 0) DESC, m.symbol ASC
            """,
            (index_code, latest_eff),
        ).fetchall()
        if not mrows:
            return {}

        members: list[dict[str, Any]] = []
        for r in mrows:
            sym = str(r["symbol"])
            wt = _f(r["weight"])
            members.append(
                {
                    "symbol": sym,
                    "name": str(r["name"] or sym),
                    "sector_sw1": str(r["sector_sw1"] or "").strip(),
                    "weight_pct": float(wt) if (wt is not None and wt > 0) else 0.0,
                }
            )

        # Fallback SW1 sector lookup from SW2021 rows if dim_assets.sector_sw1 was empty
        missing_sec_syms = [m["symbol"] for m in members if not m["sector_sw1"]]
        if missing_sec_syms and "taxonomy" in mcols and "industry_name" in mcols:
            ph_m = ",".join("?" for _ in missing_sec_syms)
            sw_rows = conn.execute(
                f"""
                SELECT symbol, industry_name
                FROM industry_membership_pit
                WHERE taxonomy = 'SW2021' AND symbol IN ({ph_m})
                """,
                missing_sec_syms,
            ).fetchall()
            sw_map = {str(r["symbol"]): str(r["industry_name"] or "") for r in sw_rows}
            for m in members:
                if not m["sector_sw1"] and m["symbol"] in sw_map:
                    m["sector_sw1"] = sw_map[m["symbol"]]

        # Normalize weights if unpopulated (equal-weight fallback)
        raw_total_wt = sum(m["weight_pct"] for m in members)
        if raw_total_wt <= 0:
            eq_wt = 100.0 / len(members)
            for m in members:
                m["weight_pct"] = eq_wt
            raw_total_wt = 100.0

        syms = [m["symbol"] for m in members]
        ph = ",".join("?" for _ in syms)

        # Compute dynamic lookback date (approx 65 trading days ≈ 115 calendar days)
        try:
            as_of_dt = date.fromisoformat(as_of_date[:10])
        except ValueError:
            as_of_dt = date.today()
        cutoff_bars = (as_of_dt - timedelta(days=115)).isoformat()
        cutoff_fin = (as_of_dt - timedelta(days=540)).isoformat()

        # 1. Batch price/valuation bars for all constituents
        bars_by_sym: dict[str, list[tuple[float, float | None, float | None, float | None]]] = {}
        if _table_exists(conn, "bars_daily_raw"):
            bcols = _table_columns(conn, "bars_daily_raw")
            pe_expr = "pe_ttm" if "pe_ttm" in bcols else "NULL"
            pb_expr = "pb_mrq" if "pb_mrq" in bcols else "NULL"
            pct_expr = "pct_chg" if "pct_chg" in bcols else "NULL"
            brows = conn.execute(
                f"""
                SELECT symbol, close, {pct_expr} AS pct_chg, {pe_expr} AS pe_ttm, {pb_expr} AS pb_mrq
                FROM bars_daily_raw
                WHERE symbol IN ({ph}) AND trade_date >= ? AND close IS NOT NULL AND close > 0
                ORDER BY symbol ASC, trade_date ASC
                """,
                [*syms, cutoff_bars],
            ).fetchall()
            for r in brows:
                bars_by_sym.setdefault(str(r["symbol"]), []).append(
                    (
                        float(r["close"]),
                        _f(r["pct_chg"]),
                        _f(r["pe_ttm"]),
                        _f(r["pb_mrq"]),
                    )
                )

        # 2. Batch latest ROE & YoY Net Income from financial_records_pit
        fin_by_sym: dict[str, tuple[float | None, float | None]] = {}
        if _table_exists(conn, "financial_records_pit"):
            fcols = _table_columns(conn, "financial_records_pit")
            if "roe_avg" in fcols and "yoy_ni" in fcols:
                frows = conn.execute(
                    f"""
                    SELECT symbol, roe_avg, yoy_ni
                    FROM financial_records_pit
                    WHERE symbol IN ({ph}) AND business_date >= ?
                      AND (roe_avg IS NOT NULL OR yoy_ni IS NOT NULL)
                    ORDER BY symbol ASC, business_date DESC
                    """,
                    [*syms, cutoff_fin],
                ).fetchall()
                for r in frows:
                    s = str(r["symbol"])
                    prev_roe, prev_yoy = fin_by_sym.get(s, (None, None))
                    new_roe = prev_roe if prev_roe is not None else _f(r["roe_avg"])
                    new_yoy = prev_yoy if prev_yoy is not None else _f(r["yoy_ni"])
                    fin_by_sym[s] = (new_roe, new_yoy)

        # 3. Latest veto flags (use indexed single-symbol MAX(trade_date) to avoid full-table scan)
        vetoed_syms: set[str] = set()
        if _table_exists(conn, "veto_flags_daily") and syms:
            v_dt_row = conn.execute(
                "SELECT MAX(trade_date) FROM veto_flags_daily WHERE symbol = ?",
                (syms[0],),
            ).fetchone()
            v_dt = str(v_dt_row[0]) if (v_dt_row and v_dt_row[0]) else None
            if v_dt:
                vrows = conn.execute(
                    f"SELECT symbol FROM veto_flags_daily WHERE trade_date = ? AND is_vetoed = 1 AND symbol IN ({ph})",
                    [v_dt, *syms],
                ).fetchall()
                vetoed_syms = {str(r["symbol"]) for r in vrows}

        # 4. Aggregate constituent health, valuation, sector breakdown, and enriched top weights
        above20_cnt = 0
        above60_cnt = 0
        bar_valid_cnt = 0
        pe_w_sum = 0.0
        pe_inv_sum = 0.0
        pb_w_sum = 0.0
        pb_inv_sum = 0.0
        roe_w_sum = 0.0
        roe_val_sum = 0.0
        yoy_vals: list[float] = []
        vetoed_cnt = 0
        vetoed_wt = 0.0

        sec_agg: dict[str, dict[str, Any]] = {}
        enriched_top: list[dict[str, Any]] = []

        for idx_i, m in enumerate(members):
            sym = m["symbol"]
            wt = m["weight_pct"]
            sec = m["sector_sw1"] or "其他"
            series = bars_by_sym.get(sym) or []
            c_last: float | None = None
            pct1: float | None = None
            ret20: float | None = None
            ret60: float | None = None
            pe_v: float | None = None
            pb_v: float | None = None

            if series:
                bar_valid_cnt += 1
                closes = [pt[0] for pt in series]
                c_last = closes[-1]
                pct1 = series[-1][1]
                if pct1 is None and len(closes) >= 2 and closes[-2] > 0:
                    pct1 = (c_last / closes[-2] - 1.0) * 100.0
                pe_v = series[-1][2]
                pb_v = series[-1][3]
                if len(closes) >= 2:
                    b20 = closes[-21] if len(closes) > 20 else closes[0]
                    b60 = closes[-61] if len(closes) > 60 else closes[0]
                    if b20 > 0:
                        ret20 = (c_last / b20 - 1.0) * 100.0
                    if b60 > 0:
                        ret60 = (c_last / b60 - 1.0) * 100.0
                ma20_s = sum(closes[-20:]) / min(20, len(closes))
                ma60_s = sum(closes[-60:]) / min(60, len(closes))
                if c_last >= ma20_s:
                    above20_cnt += 1
                if c_last >= ma60_s:
                    above60_cnt += 1
                if pe_v is not None and 0 < pe_v < 500:
                    pe_w_sum += wt
                    pe_inv_sum += wt / pe_v
                if pb_v is not None and 0 < pb_v < 100:
                    pb_w_sum += wt
                    pb_inv_sum += wt / pb_v

            roe_raw, yoy_raw = fin_by_sym.get(sym, (None, None))
            # financial_records_pit stores roe_avg and yoy_ni as decimal ratios (e.g. 0.2447 -> 24.5%)
            roe_v = (roe_raw * 100.0) if roe_raw is not None else None
            yoy_v = (yoy_raw * 100.0) if yoy_raw is not None else None
            if roe_v is not None and -80.0 < roe_v < 150.0:
                roe_w_sum += wt
                roe_val_sum += wt * roe_v
            if yoy_v is not None and -500.0 < yoy_v < 1000.0:
                yoy_vals.append(yoy_v)

            is_vetoed = sym in vetoed_syms
            if is_vetoed:
                vetoed_cnt += 1
                vetoed_wt += wt

            sa = sec_agg.setdefault(
                sec,
                {
                    "sector_name": sec,
                    "weight_pct": 0.0,
                    "member_count": 0,
                    "r20_w_sum": 0.0,
                    "r20_val_sum": 0.0,
                    "r60_w_sum": 0.0,
                    "r60_val_sum": 0.0,
                },
            )
            sa["weight_pct"] += wt
            sa["member_count"] += 1
            if ret20 is not None:
                sa["r20_w_sum"] += wt
                sa["r20_val_sum"] += wt * ret20
            if ret60 is not None:
                sa["r60_w_sum"] += wt
                sa["r60_val_sum"] += wt * ret60

            if idx_i < 10:
                enriched_top.append(
                    {
                        "symbol": sym,
                        "name": m["name"],
                        "sector_sw1": sec,
                        "weight_pct": round(wt, 2),
                        "close": round(c_last, 2) if c_last is not None else None,
                        "pct_chg_1d": round(pct1, 2) if pct1 is not None else None,
                        "ret_20d_pct": round(ret20, 1) if ret20 is not None else None,
                        "pe_ttm": round(pe_v, 1) if (pe_v is not None and pe_v > 0) else None,
                        "roe_pct": round(roe_v, 1) if roe_v is not None else None,
                        "is_vetoed": is_vetoed,
                    }
                )

        # 5. Fetch official SW1 index 20D/60D returns for top sectors when present
        sw1_idx_returns: dict[str, tuple[float | None, float | None]] = {}
        sw1_codes = [SW1_SPEC_BY_NAME[s].index_code for s in sec_agg if s in SW1_SPEC_BY_NAME]
        if sw1_codes and _table_exists(conn, "bars_daily_raw"):
            ph_sw = ",".join("?" for _ in sw1_codes)
            sw_brows = conn.execute(
                f"""
                SELECT symbol, close
                FROM bars_daily_raw
                WHERE symbol IN ({ph_sw}) AND trade_date >= ? AND close IS NOT NULL AND close > 0
                ORDER BY symbol ASC, trade_date ASC
                """,
                [*sw1_codes, cutoff_bars],
            ).fetchall()
            sw_series: dict[str, list[float]] = {}
            for r in sw_brows:
                sw_series.setdefault(str(r["symbol"]), []).append(float(r["close"]))
            for code_sw, clist in sw_series.items():
                if len(clist) >= 2:
                    c_end = clist[-1]
                    b20 = clist[-21] if len(clist) > 20 else clist[0]
                    b60 = clist[-61] if len(clist) > 60 else clist[0]
                    r20 = round((c_end / b20 - 1.0) * 100.0, 1) if b20 > 0 else None
                    r60 = round((c_end / b60 - 1.0) * 100.0, 1) if b60 > 0 else None
                    sw1_idx_returns[code_sw] = (r20, r60)

        # Build sorted sector_breakdown with attribution contribution
        norm_scale = 100.0 / raw_total_wt if raw_total_wt > 0 else 1.0
        sector_breakdown: list[dict[str, Any]] = []
        for sa in sorted(sec_agg.values(), key=lambda x: x["weight_pct"], reverse=True):
            sname = sa["sector_name"]
            sw_spec = SW1_SPEC_BY_NAME.get(sname)
            sw_code = sw_spec.index_code if sw_spec else ""
            wt_norm = round(sa["weight_pct"] * norm_scale, 1)
            mem_r20 = (sa["r20_val_sum"] / sa["r20_w_sum"]) if sa["r20_w_sum"] > 0 else None
            mem_r60 = (sa["r60_val_sum"] / sa["r60_w_sum"]) if sa["r60_w_sum"] > 0 else None
            idx_r20, idx_r60 = sw1_idx_returns.get(sw_code, (None, None))
            # Display constituent-weighted return inside this index for exact attribution; fall back to SW1 index
            eff_r20 = round(mem_r20, 1) if mem_r20 is not None else idx_r20
            eff_r60 = round(mem_r60, 1) if mem_r60 is not None else idx_r60
            contrib_20d = round(wt_norm * eff_r20 / 100.0, 2) if eff_r20 is not None else None
            sector_breakdown.append(
                {
                    "sector_name": sname,
                    "index_code": sw_code,
                    "weight_pct": wt_norm,
                    "member_count": sa["member_count"],
                    "ret_20d_pct": eff_r20,
                    "ret_60d_pct": eff_r60,
                    "sw1_index_ret_20d_pct": idx_r20,
                    "contrib_20d_pp": contrib_20d,
                }
            )

        # Build concise 1-line sector attribution takeaway
        top5_wt = round(sum(s["weight_pct"] for s in sector_breakdown[:5]), 1)
        valid_contrib = [s for s in sector_breakdown if s.get("contrib_20d_pp") is not None]
        pos_drivers = sorted(
            [s for s in valid_contrib if float(s["contrib_20d_pp"]) > 0.05],
            key=lambda x: float(x["contrib_20d_pp"]),
            reverse=True,
        )[:2]
        neg_drags = sorted(
            [s for s in valid_contrib if float(s["contrib_20d_pp"]) < -0.05],
            key=lambda x: float(x["contrib_20d_pp"]),
        )[:2]
        attr_parts: list[str] = [f"前5大行业合计占 {top5_wt:.1f}%"]
        if pos_drivers:
            d_txt = "、".join(
                f"{s['sector_name']}({s['contrib_20d_pp']:+.2f}pp)" for s in pos_drivers
            )
            attr_parts.append(f"近20日主要拉动：{d_txt}")
        if neg_drags:
            g_txt = "、".join(
                f"{s['sector_name']}({s['contrib_20d_pp']:+.2f}pp)" for s in neg_drags
            )
            attr_parts.append(f"主要拖累：{g_txt}")

        w_pe = round(pe_w_sum / pe_inv_sum, 1) if pe_inv_sum > 0 else None
        w_pb = round(pb_w_sum / pb_inv_sum, 2) if pb_inv_sum > 0 else None
        w_roe = round(roe_val_sum / roe_w_sum, 1) if roe_w_sum > 0 else None
        med_yoy = round(statistics.median(yoy_vals), 1) if yoy_vals else None
        erp_pct = (
            round((100.0 / w_pe) - cn_bond_10y, 2)
            if (w_pe is not None and w_pe > 0 and cn_bond_10y is not None)
            else None
        )

        constituent_health = {
            "total_count": len(members),
            "bar_valid_count": bar_valid_cnt,
            "weight_as_of": latest_eff,
            "pct_above_ma20": (
                round(above20_cnt * 100.0 / bar_valid_cnt, 1) if bar_valid_cnt > 0 else None
            ),
            "pct_above_ma60": (
                round(above60_cnt * 100.0 / bar_valid_cnt, 1) if bar_valid_cnt > 0 else None
            ),
            "weighted_pe_ttm": w_pe,
            "weighted_pb_mrq": w_pb,
            "weighted_roe_pct": w_roe,
            "median_yoy_ni_pct": med_yoy,
            "vetoed_count": vetoed_cnt,
            "vetoed_weight_pct": round(vetoed_wt * norm_scale, 2),
            "erp_pct": erp_pct,
            "cn_bond_10y_pct": round(cn_bond_10y, 3) if cn_bond_10y is not None else None,
        }

        return {
            "sector_breakdown": sector_breakdown,
            "sector_attribution": {
                "top5_weight_pct": top5_wt,
                "top_drivers": pos_drivers,
                "top_drags": neg_drags,
                "summary_text": "；".join(attr_parts),
            },
            "constituent_health": constituent_health,
            "top_constituents": enriched_top,
        }
    except sqlite3.Error as exc:
        log.warning("index_lookthrough_failed code=%s err=%s", index_code, exc)
        return {}


def diagnose_native_index(
    symbol_or_alias: str,
    *,
    db_path: Path = DB_PATH,
    live_quote: dict[str, Any] | None = None,
    kline_bars: Sequence[dict[str, Any]] | None = None,
    constituents: Sequence[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Produce structured payload for the Native Index / Macro Benchmark Deep Diagnosis Card."""
    spec = _resolve_native_spec(symbol_or_alias)
    if spec is None:
        return {
            "available": False,
            "symbol": str(symbol_or_alias or ""),
            "reason": f"unknown_native_index_or_benchmark:{symbol_or_alias!r}",
        }

    with ExitStack() as stack:
        conn: sqlite3.Connection | None = None
        if db_path and Path(db_path).is_file():
            conn = stack.enter_context(connect_research(db_path=Path(db_path), readonly=True))

        bars, source_note = _load_bars_for_native_asset(
            conn, spec, kline_bars=kline_bars, limit=120
        )

        # Merge optional live_quote seamlessly onto bar history
        lq = live_quote if isinstance(live_quote, dict) else {}
        live_px = _f(lq.get("price") if lq.get("price") is not None else lq.get("close"))
        live_pct = _f(
            lq.get("change_pct") if lq.get("change_pct") is not None else lq.get("pct_chg")
        )
        live_date = str(lq.get("as_of") or lq.get("trade_date") or "")[:10]
        live_pe = _f(lq.get("pe_ttm") if lq.get("pe_ttm") is not None else lq.get("pe"))
        live_pb = _f(lq.get("pb_mrq") if lq.get("pb_mrq") is not None else lq.get("pb"))

        if live_px is not None and (spec.is_yield or live_px > 0):
            eff_date = live_date or (bars[-1]["date"] if bars else "实时截面")
            if bars and bars[-1]["date"] == eff_date:
                bars[-1] = {**bars[-1], "close": live_px}
            else:
                bars.append(
                    {
                        "date": eff_date,
                        "close": live_px,
                        "high": _f(lq.get("high")) or live_px,
                        "low": _f(lq.get("low")) or live_px,
                        "volume": _f(lq.get("volume")) or 0.0,
                        "amount": _f(lq.get("amount")) or 0.0,
                        "pe_ttm": live_pe,
                        "pb_mrq": live_pb,
                    }
                )
            source_note = (
                f"{source_note}+live_quote" if source_note != "unavailable" else "live_quote"
            )

        if not bars:
            return {
                "available": False,
                "symbol": spec.canonical_id,
                "name": spec.display_name,
                "asset_type": spec.asset_type,
                "reason": "no_price_history_or_live_quote",
            }

        closes = [float(b["close"]) for b in bars]
        c0 = closes[-1]
        as_of_date = str(bars[-1]["date"])
        digits = 3 if (spec.is_yield or c0 < 20.0) else 2

        if live_pct is not None:
            pct_1d = round(live_pct, 2)
        elif len(closes) >= 2:
            if spec.is_yield:
                pct_1d = round((c0 - closes[-2]) * 100.0, 1)  # bp delta for yields
            else:
                pct_1d = round((c0 / closes[-2] - 1.0) * 100.0, 2)
        else:
            pct_1d = 0.0

        def _ret_n(n: int) -> float:
            if len(closes) < 2:
                return 0.0
            base = closes[-(n + 1)] if len(closes) > n else closes[0]
            if spec.is_yield:
                return round((c0 - base) * 100.0, 1)  # bp change
            return round((c0 / base - 1.0) * 100.0, 2) if base > 0 else 0.0

        ret_5d = _ret_n(5)
        ret_20d = _ret_n(20)
        ret_60d = _ret_n(60)

        # 60D realized volatility & max drawdown
        tail60 = closes[-60:]
        rets60: list[float] = []
        for i in range(1, len(tail60)):
            if spec.is_yield:
                rets60.append(-8.5 * (tail60[i] - tail60[i - 1]) / 100.0)
            elif tail60[i - 1] > 0:
                rets60.append(tail60[i] / tail60[i - 1] - 1.0)
        if rets60:
            mean_r = sum(rets60) / len(rets60)
            var_r = sum((r - mean_r) ** 2 for r in rets60) / max(1, len(rets60) - 1)
            vol_60d_ann_pct = round(math.sqrt(max(0.0, var_r)) * math.sqrt(252.0) * 100.0, 1)
        else:
            vol_60d_ann_pct = 0.0

        peak = tail60[0]
        max_dd = 0.0
        for px in tail60:
            peak = max(peak, px)
            if peak > 0:
                dd = (px / peak - 1.0) * 100.0
                max_dd = min(max_dd, dd)
        max_dd_60d_pct = round(max_dd, 1)

        # Valuation PE/PB & historical percentile when available
        pe_val = live_pe if live_pe is not None else _f(bars[-1].get("pe_ttm"))
        pb_val = live_pb if live_pb is not None else _f(bars[-1].get("pb_mrq"))
        pe_pctile = _f(lq.get("pe_percentile"))
        pb_pctile = _f(lq.get("pb_percentile"))

        if conn is not None and not spec.is_yield and _table_exists(conn, "bars_daily_raw"):
            bcols = _table_columns(conn, "bars_daily_raw")
            if "pe_ttm" in bcols and (pe_val is None or pe_pctile is None):
                vrows = conn.execute(
                    """
                    SELECT pe_ttm, pb_mrq FROM bars_daily_raw
                    WHERE symbol = ? AND pe_ttm IS NOT NULL AND pe_ttm > 0
                    ORDER BY trade_date DESC LIMIT 750
                    """,
                    (spec.canonical_id,),
                ).fetchall()
                hist_pes = [float(r[0]) for r in vrows if _f(r[0]) is not None and float(r[0]) > 0]
                hist_pbs = [float(r[1]) for r in vrows if _f(r[1]) is not None and float(r[1]) > 0]
                if pe_val is None and hist_pes:
                    pe_val = round(hist_pes[0], 1)
                if pb_val is None and hist_pbs:
                    pb_val = round(hist_pbs[0], 2)
                if pe_pctile is None and pe_val is not None and len(hist_pes) >= 10:
                    pe_pctile = round(
                        sum(1 for p in hist_pes if p <= pe_val) * 100.0 / len(hist_pes), 1
                    )
                if pb_pctile is None and pb_val is not None and len(hist_pbs) >= 10:
                    pb_pctile = round(
                        sum(1 for p in hist_pbs if p <= pb_val) * 100.0 / len(hist_pbs), 1
                    )

        # Non-technical macro/derivatives context & bottom-up constituent/sector look-through
        macro_ctx = _load_index_macro_and_derivatives(conn, spec, spot_close=c0)
        cn_bond_10y_ref = _f((macro_ctx.get("market_style") or {}).get("cn_bond_10y_pct"))
        lookthrough = (
            _compute_index_lookthrough(
                conn,
                spec.canonical_id,
                as_of_date=as_of_date,
                cn_bond_10y=cn_bond_10y_ref,
            )
            if (not spec.is_yield and spec.asset_type == "index")
            else {}
        )
        health = lookthrough.get("constituent_health") or {}
        valuation_source = "native_index" if pe_val is not None else ""
        if pe_val is None and health.get("weighted_pe_ttm") is not None:
            pe_val = _f(health.get("weighted_pe_ttm"))
            valuation_source = "constituent_weighted"
        if pb_val is None and health.get("weighted_pb_mrq") is not None:
            pb_val = _f(health.get("weighted_pb_mrq"))

        ladder, rr = _compute_price_ladder_and_rr(closes, is_yield=spec.is_yield)
        tech_rating_info = _resolve_index_5tier_rating(
            close=c0,
            ma20=float(ladder["ma20"]),
            ma60=float(ladder["ma60"]),
            boll_upper=float(ladder["boll_upper"]),
            boll_lower=float(ladder["boll_lower"]),
            ret_20d_pct=ret_20d,
            ret_60d_pct=ret_60d,
            pe_pctile=pe_pctile,
            is_yield=spec.is_yield,
        )
        rating_info = _resolve_index_composite_rating(
            tech_info=tech_rating_info,
            close=c0,
            ma20=float(ladder["ma20"]),
            ma60=float(ladder["ma60"]),
            health=health,
            sector_breakdown=lookthrough.get("sector_breakdown") or [],
            macro_ctx=macro_ctx,
            is_yield=spec.is_yield,
        )

        # Build 4-cell symmetric KPI grid (2x2 mobile layout, zero bare "--")
        chg_label = f"{pct_1d:+.1f}bp" if spec.is_yield else f"{pct_1d:+.2f}%"
        mom20_label = f"{ret_20d:+.1f}bp" if spec.is_yield else f"{ret_20d:+.1f}%"
        mom60_label = f"{ret_60d:+.1f}bp" if spec.is_yield else f"{ret_60d:+.1f}%"
        if pe_val is not None and pe_pctile is not None:
            val_kpi_value = f"PE {pe_val:.1f}x"
            val_kpi_sub = f"历史分位 {pe_pctile:.0f}%" + (
                f" · PB {pb_val:.2f}" if pb_val is not None else ""
            )
        elif pe_val is not None:
            val_kpi_value = f"PE {pe_val:.1f}x"
            val_kpi_sub = f"PB {pb_val:.2f}x" if pb_val is not None else "原生指数估值"
        elif spec.is_yield:
            val_kpi_value = f"{c0:.3f}%"
            val_kpi_sub = f"距 MA60 {(c0 - float(ladder['ma60'])) * 100:+.1f}bp"
        else:
            ma60_val = float(ladder["ma60"]) if ladder.get("ma60") else None
            rel_ma60 = ((c0 / ma60_val) - 1.0) * 100.0 if (ma60_val and ma60_val > 0) else None
            val_kpi_value = f"趋势 {rating_info['score']:.0f}分"
            if rel_ma60 is not None:
                val_kpi_sub = (
                    f"高于60日线 {abs(rel_ma60):.1f}%"
                    if rel_ma60 >= 0
                    else f"低于60日线 {abs(rel_ma60):.1f}%"
                )
            else:
                val_kpi_sub = "原生基准定位"

        kpis = [
            {
                "label": f"最新点位（{spec.unit}）" if not spec.is_yield else "最新收益率",
                "value": f"{c0:.{digits}f}{'%' if spec.is_yield else ''}",
                "sub": f"日变动 {chg_label}",
                "color": "red" if pct_1d > 0 else ("green" if pct_1d < 0 else "grey"),
            },
            {
                "label": "20日 / 60日动量",
                "value": mom20_label,
                "sub": f"60日 {mom60_label} · 5日 {ret_5d:+.1f}{'bp' if spec.is_yield else '%'}",
                "color": "red" if ret_20d > 0 else ("green" if ret_20d < 0 else "grey"),
            },
            {
                "label": "60日波动与回撤",
                "value": f"年化 {vol_60d_ann_pct:.1f}%",
                "sub": f"近60日最大回撤 {max_dd_60d_pct:.1f}%",
                "color": "orange" if vol_60d_ann_pct >= 28.0 else "blue",
            },
            {
                "label": "估值 / 趋势水位" if pe_val is not None else "配置趋势评分",
                "value": val_kpi_value,
                "sub": val_kpi_sub,
                "color": rating_info["theme"]["text_color"],
            },
        ]

        # 60D smooth area chart series (chronological ascending with rolling MA20)
        series_60d: list[dict[str, Any]] = []
        start_idx = max(0, len(bars) - 60)
        for idx in range(start_idx, len(bars)):
            win = closes[max(0, idx - 19) : idx + 1]
            series_60d.append(
                {
                    "date": bars[idx]["date"],
                    "close": round(closes[idx], digits),
                    "ma20": round(sum(win) / len(win), digits),
                }
            )

        # Top constituents (injected preferred, fallback to bottom-up look-through from SQLite)
        top_const: list[dict[str, Any]] = []
        if constituents:
            for citem in list(constituents)[:10]:
                if not isinstance(citem, dict) or not citem.get("symbol"):
                    continue
                top_const.append(
                    {
                        "symbol": str(citem["symbol"]),
                        "name": str(citem.get("name") or citem["symbol"]),
                        "sector_sw1": str(citem.get("sector_sw1") or ""),
                        "weight_pct": _f(citem.get("weight_pct") or citem.get("weight")),
                        "close": _f(citem.get("close") or citem.get("price")),
                        "pct_chg_1d": _f(citem.get("pct_chg_1d") or citem.get("pct_chg")),
                        "ret_20d_pct": _f(citem.get("ret_20d_pct")),
                        "pe_ttm": _f(citem.get("pe_ttm")),
                        "roe_pct": _f(citem.get("roe_pct")),
                        "is_vetoed": bool(citem.get("is_vetoed")),
                    }
                )
        elif lookthrough.get("top_constituents"):
            top_const = list(lookthrough["top_constituents"])

        return {
            "available": True,
            "symbol": spec.canonical_id,
            "name": spec.display_name,
            "asset_type": spec.asset_type,
            "market": spec.market,
            "unit": spec.unit,
            "is_yield": spec.is_yield,
            "as_of_date": as_of_date,
            "close": round(c0, digits),
            "pct_chg_1d": pct_1d,
            "ret_5d_pct": ret_5d,
            "ret_20d_pct": ret_20d,
            "ret_60d_pct": ret_60d,
            "vol_60d_ann_pct": vol_60d_ann_pct,
            "max_dd_60d_pct": max_dd_60d_pct,
            "pe_ttm": pe_val,
            "pb_mrq": pb_val,
            "pe_percentile": pe_pctile,
            "pb_percentile": pb_pctile,
            "valuation_source": valuation_source,
            "rating": rating_info["rating"],
            "short_tag": rating_info["short_tag"],
            "trend_score": rating_info["score"],
            "tech_score": rating_info.get("tech_score", rating_info["score"]),
            "score_mode": rating_info.get("score_mode", "technical"),
            "score_breakdown": rating_info.get("score_breakdown") or {},
            "action_advice": rating_info["action"],
            "theme": rating_info["theme"],
            "kpis": kpis,
            "price_ladder": ladder,
            "risk_reward": rr,
            "series_60d": series_60d,
            "top_constituents": top_const,
            "sector_breakdown": lookthrough.get("sector_breakdown") or [],
            "sector_attribution": lookthrough.get("sector_attribution") or {},
            "constituent_health": health,
            "macro_context": macro_ctx,
            "tracking_footnote": spec.tracking_footnote,
            "source_note": source_note,
            "degraded": "proxy" in source_note,
        }


# ---------------------------------------------------------------------------
# 3. SW1 Sector Deep Diagnosis
# ---------------------------------------------------------------------------


def _classify_sw1_cycle_stage(
    *,
    ret_20d: float,
    ret_60d: float,
    crowding: float,
    above_ma20: bool,
    above_ma60: bool,
) -> tuple[str, str, dict[str, str]]:
    """Map SW1 quantitative position to plain-Chinese PIT cycle stage & unified semantic color."""
    if crowding >= 1.2 and ret_20d >= 8.0:
        return (
            "过热拥挤期",
            f"近20日大涨 {ret_20d:+.1f}% 且交易拥挤度升至 {crowding:+.2f}，注意高位分化与止盈",
            dict(SEMANTIC_THEMES["warning_overheat"]),
        )
    if above_ma20 and above_ma60 and ret_20d > 2.0 and ret_60d > 0.0:
        return (
            "景气主升期",
            f"站稳双均线且 20/60日同步走强（{ret_20d:+.1f}% / {ret_60d:+.1f}%），拥挤度可控",
            dict(SEMANTIC_THEMES["strong_bull"]),
        )
    if above_ma20 and ret_20d > 0.0 and ret_60d <= 0.0:
        return (
            "左侧筑底修复期",
            f"短期企稳站回 MA20（20日 {ret_20d:+.1f}%），处于中期低位修复初期",
            dict(SEMANTIC_THEMES["neutral"]),
        )
    if (not above_ma20) and (not above_ma60) and ret_20d <= -5.0 and ret_60d <= -8.0:
        return (
            "下行出清期",
            f"双均线空头压制（20日 {ret_20d:+.1f}% / 60日 {ret_60d:+.1f}%），等待右侧企稳信号",
            dict(SEMANTIC_THEMES["veto_danger"]),
        )
    if not above_ma20 and not above_ma60:
        return (
            "弱势磨底期",
            f"中期承压于均线下方（拥挤度 {crowding:+.2f}），以防御观察和精选龙头为主",
            dict(SEMANTIC_THEMES["weak_defensive"]),
        )
    return (
        "震荡轮动期",
        f"行业呈结构轮动特征（20日 {ret_20d:+.1f}% · 拥挤度 {crowding:+.2f}），聚焦低吸不追高",
        dict(SEMANTIC_THEMES["neutral"]),
    )


def _crowding_zh_label(crowding: float) -> str:
    if crowding >= 1.2:
        return "拥挤过热"
    if crowding >= 0.5:
        return "拥挤偏热"
    if crowding <= -1.0:
        return "极低拥挤"
    if crowding <= -0.3:
        return "拥挤偏低"
    return "拥挤中性"


def _clean_sw2_name(raw: str) -> str:
    txt = str(raw or "").strip()
    for suf in ("Ⅲ", "Ⅱ", "II", "III"):
        if txt.endswith(suf):
            txt = txt[: -len(suf)].strip()
    return txt


def _compute_sw1_lookthrough(
    conn: sqlite3.Connection,
    member_meta: dict[str, tuple[str, str]],
    *,
    as_of_date: str,
) -> dict[str, Any]:
    """Bottom-up SW2 sub-sector breakdown and full-sector constituent health check."""
    if not member_meta:
        return {}
    try:
        syms = list(member_meta.keys())
        ph = ",".join("?" for _ in syms)
        try:
            as_of_dt = date.fromisoformat(as_of_date[:10])
        except ValueError:
            as_of_dt = date.today()
        cutoff_bars = (as_of_dt - timedelta(days=115)).isoformat()
        cutoff_fin = (as_of_dt - timedelta(days=540)).isoformat()

        bars_by_sym: dict[str, list[tuple[float, float | None, float | None]]] = {}
        if _table_exists(conn, "bars_daily_raw"):
            bcols = _table_columns(conn, "bars_daily_raw")
            pe_expr = "pe_ttm" if "pe_ttm" in bcols else "NULL"
            pb_expr = "pb_mrq" if "pb_mrq" in bcols else "NULL"
            brows = conn.execute(
                f"""
                SELECT symbol, close, {pe_expr} AS pe_ttm, {pb_expr} AS pb_mrq
                FROM bars_daily_raw
                WHERE symbol IN ({ph}) AND trade_date >= ? AND close IS NOT NULL AND close > 0
                ORDER BY symbol ASC, trade_date ASC
                """,
                [*syms, cutoff_bars],
            ).fetchall()
            for r in brows:
                bars_by_sym.setdefault(str(r["symbol"]), []).append(
                    (float(r["close"]), _f(r["pe_ttm"]), _f(r["pb_mrq"]))
                )

        fin_by_sym: dict[str, tuple[float | None, float | None]] = {}
        if _table_exists(conn, "financial_records_pit"):
            fcols = _table_columns(conn, "financial_records_pit")
            if "roe_avg" in fcols and "yoy_ni" in fcols:
                frows = conn.execute(
                    f"""
                    SELECT symbol, roe_avg, yoy_ni
                    FROM financial_records_pit
                    WHERE symbol IN ({ph}) AND business_date >= ?
                      AND (roe_avg IS NOT NULL OR yoy_ni IS NOT NULL)
                    ORDER BY symbol ASC, business_date DESC
                    """,
                    [*syms, cutoff_fin],
                ).fetchall()
                for r in frows:
                    s = str(r["symbol"])
                    pr, py = fin_by_sym.get(s, (None, None))
                    fin_by_sym[s] = (
                        pr if pr is not None else _f(r["roe_avg"]),
                        py if py is not None else _f(r["yoy_ni"]),
                    )

        vetoed_syms: set[str] = set()
        if _table_exists(conn, "veto_flags_daily") and syms:
            v_dt_row = conn.execute(
                "SELECT MAX(trade_date) FROM veto_flags_daily WHERE symbol = ?",
                (syms[0],),
            ).fetchone()
            v_dt = str(v_dt_row[0]) if (v_dt_row and v_dt_row[0]) else None
            if v_dt:
                vrows = conn.execute(
                    f"SELECT symbol FROM veto_flags_daily WHERE trade_date = ? AND is_vetoed = 1 AND symbol IN ({ph})",
                    [v_dt, *syms],
                ).fetchall()
                vetoed_syms = {str(r["symbol"]) for r in vrows}

        bar_valid = 0
        above20 = 0
        above60 = 0
        pe_vals: list[float] = []
        pb_vals: list[float] = []
        roe_vals: list[float] = []
        yoy_vals: list[float] = []
        sub_agg: dict[str, dict[str, Any]] = {}

        for sym, (nm, raw_sw2) in member_meta.items():
            sw2 = _clean_sw2_name(raw_sw2) or "综合细分"
            series = bars_by_sym.get(sym) or []
            ret20: float | None = None
            is_abv20 = False
            pe_v: float | None = None
            pb_v: float | None = None
            if series:
                bar_valid += 1
                closes = [pt[0] for pt in series]
                c_last = closes[-1]
                pe_v = series[-1][1]
                pb_v = series[-1][2]
                if len(closes) >= 2:
                    b20 = closes[-21] if len(closes) > 20 else closes[0]
                    if b20 > 0:
                        ret20 = (c_last / b20 - 1.0) * 100.0
                ma20_s = sum(closes[-20:]) / min(20, len(closes))
                ma60_s = sum(closes[-60:]) / min(60, len(closes))
                if c_last >= ma20_s:
                    above20 += 1
                    is_abv20 = True
                if c_last >= ma60_s:
                    above60 += 1
                if pe_v is not None and 0 < pe_v < 500:
                    pe_vals.append(pe_v)
                if pb_v is not None and 0 < pb_v < 100:
                    pb_vals.append(pb_v)

            rr_raw, yy_raw = fin_by_sym.get(sym, (None, None))
            if rr_raw is not None:
                rv = rr_raw * 100.0 if abs(rr_raw) <= 2.5 else rr_raw
                if -80.0 < rv < 150.0:
                    roe_vals.append(rv)
            if yy_raw is not None:
                yv = yy_raw * 100.0 if abs(yy_raw) <= 10.0 else yy_raw
                if -500.0 < yv < 1000.0:
                    yoy_vals.append(yv)

            sa = sub_agg.setdefault(
                sw2,
                {
                    "subsector_name": sw2,
                    "member_count": 0,
                    "valid_count": 0,
                    "above20_count": 0,
                    "ret20_vals": [],
                    "pe_vals": [],
                    "best_stock": None,
                    "best_ret20": -9999.0,
                },
            )
            sa["member_count"] += 1
            if series:
                sa["valid_count"] += 1
                if is_abv20:
                    sa["above20_count"] += 1
            if ret20 is not None:
                sa["ret20_vals"].append(ret20)
                if ret20 > sa["best_ret20"]:
                    sa["best_ret20"] = ret20
                    sa["best_stock"] = nm
            if pe_v is not None and 0 < pe_v < 500:
                sa["pe_vals"].append(pe_v)

        # Keep meaningful subsectors (>= 3 stocks when sector has >= 15 stocks, else keep all)
        min_cnt = 3 if len(member_meta) >= 15 else 1
        subsector_breakdown: list[dict[str, Any]] = []
        for sa in sorted(sub_agg.values(), key=lambda x: x["member_count"], reverse=True):
            if sa["member_count"] < min_cnt:
                continue
            r20_med = round(statistics.median(sa["ret20_vals"]), 1) if sa["ret20_vals"] else None
            pe_med = round(statistics.median(sa["pe_vals"]), 1) if sa["pe_vals"] else None
            abv_pct = (
                round(sa["above20_count"] * 100.0 / sa["valid_count"], 1)
                if sa["valid_count"] > 0
                else None
            )
            subsector_breakdown.append(
                {
                    "subsector_name": sa["subsector_name"],
                    "member_count": sa["member_count"],
                    "ret_20d_pct": r20_med,
                    "pct_above_ma20": abv_pct,
                    "median_pe_ttm": pe_med,
                    "lead_stock": sa["best_stock"],
                }
            )

        # Concise 1-line subsector takeaway
        valid_subs = [s for s in subsector_breakdown if s.get("ret_20d_pct") is not None]
        sub_summary = ""
        if len(valid_subs) >= 2:
            by_r = sorted(valid_subs, key=lambda x: float(x["ret_20d_pct"]), reverse=True)
            best = by_r[0]
            worst = by_r[-1]
            sub_summary = (
                f"细分强弱：{best['subsector_name']}({best['ret_20d_pct']:+.1f}%，{best['member_count']}只)领涨；"
                f"{worst['subsector_name']}({worst['ret_20d_pct']:+.1f}%)相对偏弱"
            )
        elif len(valid_subs) == 1:
            only = valid_subs[0]
            sub_summary = f"细分集中于 {only['subsector_name']}（{only['member_count']}只，中位20日 {only['ret_20d_pct']:+.1f}%）"

        sector_health = {
            "total_count": len(member_meta),
            "bar_valid_count": bar_valid,
            "pct_above_ma20": round(above20 * 100.0 / bar_valid, 1) if bar_valid > 0 else None,
            "pct_above_ma60": round(above60 * 100.0 / bar_valid, 1) if bar_valid > 0 else None,
            "median_pe_ttm": round(statistics.median(pe_vals), 1) if pe_vals else None,
            "median_pb_mrq": round(statistics.median(pb_vals), 2) if pb_vals else None,
            "median_roe_pct": round(statistics.median(roe_vals), 1) if roe_vals else None,
            "median_yoy_ni_pct": round(statistics.median(yoy_vals), 1) if yoy_vals else None,
            "vetoed_count": len(vetoed_syms),
        }
        return {
            "sector_health": sector_health,
            "subsector_breakdown": subsector_breakdown,
            "subsector_summary": sub_summary,
        }
    except sqlite3.Error as exc:
        log.warning("sw1_lookthrough_failed err=%s", exc)
        return {}


def diagnose_sw1_sector(
    sector_name: str,
    *,
    db_path: Path = DB_PATH,
    live_quote: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Produce structured payload for the SW1 Sector Deep Diagnosis Card."""
    spec = _resolve_sw1_spec(sector_name)
    if spec is None:
        return {
            "available": False,
            "sector_name": str(sector_name or ""),
            "reason": f"unknown_sw1_sector:{sector_name!r}",
        }

    if not db_path or not Path(db_path).is_file():
        return {
            "available": False,
            "index_code": spec.index_code,
            "sector_name": spec.name,
            "reason": f"lake_db_not_found:{db_path}",
        }

    with connect_research(db_path=Path(db_path), readonly=True) as conn:
        if not _table_exists(conn, "bars_daily_raw"):
            return {
                "available": False,
                "index_code": spec.index_code,
                "sector_name": spec.name,
                "reason": "bars_daily_raw_missing",
            }

        rows = conn.execute(
            """
            SELECT trade_date, close, high, low, volume, amount
            FROM bars_daily_raw
            WHERE symbol = ? AND close IS NOT NULL
            ORDER BY trade_date DESC LIMIT 90
            """,
            (spec.index_code,),
        ).fetchall()
        if not rows:
            return {
                "available": False,
                "index_code": spec.index_code,
                "sector_name": spec.name,
                "reason": f"sw1_bars_missing:{spec.index_code}",
            }

        asc = list(reversed(rows))
        closes = [
            float(r["close"]) for r in asc if _f(r["close"]) is not None and float(r["close"]) > 0
        ]
        amts = [_f(r["amount"]) or 0.0 for r in asc]
        dates = [str(r["trade_date"])[:10] for r in asc]

        lq = live_quote if isinstance(live_quote, dict) else {}
        live_px = _f(lq.get("price") if lq.get("price") is not None else lq.get("close"))
        live_pct = _f(
            lq.get("change_pct") if lq.get("change_pct") is not None else lq.get("pct_chg")
        )
        if live_px is not None and live_px > 0:
            closes.append(live_px)
            dates.append(str(lq.get("as_of") or dates[-1])[:10])

        c0 = closes[-1]
        as_of = dates[-1]
        pct_1d = (
            round(live_pct, 2)
            if live_pct is not None
            else (round((c0 / closes[-2] - 1.0) * 100.0, 2) if len(closes) >= 2 else 0.0)
        )
        ret_5d = (
            round((c0 / closes[-6] - 1.0) * 100.0, 2)
            if len(closes) >= 6
            else round((c0 / closes[0] - 1.0) * 100.0, 2)
        )
        ret_20d = (
            round((c0 / closes[-21] - 1.0) * 100.0, 2)
            if len(closes) >= 21
            else round((c0 / closes[0] - 1.0) * 100.0, 2)
        )
        ret_60d = (
            round((c0 / closes[-61] - 1.0) * 100.0, 2)
            if len(closes) >= 61
            else round((c0 / closes[0] - 1.0) * 100.0, 2)
        )

        ladder, rr = _compute_price_ladder_and_rr(closes, is_yield=False)
        ma20 = float(ladder["ma20"])
        ma60 = float(ladder["ma60"])

        # Cross-sectional rank across all SW1 industries in SQLite
        all_sw_rows = conn.execute("""
            SELECT symbol, close FROM bars_daily_raw
            WHERE asset_type = 'sw1' AND close IS NOT NULL
            ORDER BY symbol, trade_date DESC
            """).fetchall()
        sw_by_s: dict[str, list[float]] = {}
        for r in all_sw_rows:
            s = str(r[0])
            lst = sw_by_s.setdefault(s, [])
            if len(lst) < 62 and _f(r[1]) is not None and float(r[1]) > 0:
                lst.append(float(r[1]))
        sw_ret20: list[tuple[str, float]] = []
        sw_ret60: list[tuple[str, float]] = []
        for s, desc_c in sw_by_s.items():
            if len(desc_c) >= 2:
                r20 = (desc_c[0] / desc_c[min(20, len(desc_c) - 1)] - 1.0) * 100.0
                r60 = (desc_c[0] / desc_c[min(60, len(desc_c) - 1)] - 1.0) * 100.0
                sw_ret20.append((s, r20))
                sw_ret60.append((s, r60))
        sw_ret20.sort(key=lambda x: -x[1])
        sw_ret60.sort(key=lambda x: -x[1])
        rank_20d = next((i + 1 for i, (s, _) in enumerate(sw_ret20) if s == spec.index_code), 1)
        rank_60d = next((i + 1 for i, (s, _) in enumerate(sw_ret60) if s == spec.index_code), 1)
        total_sectors = max(len(sw_ret20), 1)

        # Crowding & prosperity from rotation_signals_daily or deterministic turnover fallback
        crowding_score: float | None = None
        prosperity_score: float | None = None
        sector_pe: float | None = None
        if _table_exists(conn, "rotation_signals_daily"):
            rrows = conn.execute("""
                SELECT crowding_score, composite_score, extra_json
                FROM rotation_signals_daily
                WHERE target_type IN ('sw1', 'citic_industry')
                ORDER BY trade_date DESC LIMIT 120
                """).fetchall()
            for r in rrows:
                ex = {}
                if r["extra_json"]:
                    try:
                        ex = json.loads(str(r["extra_json"]))
                    except (TypeError, ValueError):
                        ex = {}
                if str(ex.get("display_name") or "").strip() == spec.name:
                    crowding_score = _f(r["crowding_score"])
                    prosperity_score = _f(ex.get("prosperity_score")) or _f(r["composite_score"])
                    sector_pe = _f(ex.get("pe"))
                    break

        if crowding_score is None:
            avg5 = sum(amts[-5:]) / max(1, len(amts[-5:]))
            avg60 = sum(amts[-60:]) / max(1, len(amts[-60:]))
            amt_ratio = (avg5 / avg60) if avg60 > 0 else 1.0
            crowding_score = round(_clamp((amt_ratio - 1.0) * 1.6 + ret_20d * 0.03, -2.5, 2.5), 2)
        else:
            crowding_score = round(crowding_score, 2)

        crowding_label = _crowding_zh_label(crowding_score)
        cycle_stage, cycle_reason, theme = _classify_sw1_cycle_stage(
            ret_20d=ret_20d,
            ret_60d=ret_60d,
            crowding=crowding_score,
            above_ma20=c0 >= ma20,
            above_ma60=c0 >= ma60,
        )

        # Find non-ST constituent stocks (with SW2 subsector) and score Top-10 7-dim resonance leaders
        member_syms: dict[str, str] = {}
        member_meta: dict[str, tuple[str, str]] = {}
        if _table_exists(conn, "dim_assets"):
            dcols = _table_columns(conn, "dim_assets")
            st_where = "AND COALESCE(is_st, 0) = 0" if "is_st" in dcols else ""
            sw2_expr = "sector_sw2" if "sector_sw2" in dcols else "''"
            if "sector_sw1" in dcols:
                for r in conn.execute(
                    f"SELECT symbol, name, {sw2_expr} FROM dim_assets WHERE asset_type = 'stock' AND sector_sw1 = ? {st_where}",
                    (spec.name,),
                ).fetchall():
                    nm = str(r[1] or r[0])
                    if "ST" not in nm.upper() and "退" not in nm:
                        sym_k = str(r[0])
                        member_syms[sym_k] = nm
                        member_meta[sym_k] = (nm, str(r[2] or ""))
        if not member_syms and _table_exists(conn, "industry_membership_pit"):
            has_dim_sw2 = _table_exists(conn, "dim_assets") and "sector_sw2" in _table_columns(
                conn, "dim_assets"
            )
            sw2_sel = "COALESCE(d.sector_sw2, '')" if has_dim_sw2 else "''"
            for r in conn.execute(
                f"""
                SELECT m.symbol, COALESCE(d.name, m.symbol) AS name, {sw2_sel} AS sector_sw2
                FROM industry_membership_pit m
                LEFT JOIN dim_assets d ON d.symbol = m.symbol
                WHERE m.index_code = ? OR m.industry_name = ?
                """,
                (spec.index_code, spec.name),
            ).fetchall():
                nm = str(r[1] or r[0])
                if "ST" not in nm.upper() and "退" not in nm:
                    sym_k = str(r[0])
                    member_syms[sym_k] = nm
                    member_meta[sym_k] = (nm, str(r[2] or ""))

        sw_lookthrough = _compute_sw1_lookthrough(conn, member_meta, as_of_date=as_of)
        sec_health = sw_lookthrough.get("sector_health") or {}
        if sector_pe is None and sec_health.get("median_pe_ttm") is not None:
            sector_pe = _f(sec_health.get("median_pe_ttm"))

        # Pre-filter to top 80 most liquid symbols in sector for fast deterministic scoring
        scored_leaders: list[dict[str, Any]] = []
        if member_syms:
            cand_syms = list(member_syms.keys())
            if len(cand_syms) > 80:
                ph = ",".join("?" for _ in cand_syms)
                liq_rows = conn.execute(
                    f"""
                    SELECT symbol, AVG(COALESCE(amount, 0)) AS avg_amt
                    FROM bars_daily_raw
                    WHERE symbol IN ({ph})
                      AND trade_date >= (
                          SELECT MIN(trade_date) FROM (
                              SELECT DISTINCT trade_date FROM bars_daily_raw
                              WHERE asset_type = 'stock' ORDER BY trade_date DESC LIMIT 10
                          )
                      )
                    GROUP BY symbol
                    ORDER BY avg_amt DESC
                    LIMIT 80
                    """,
                    tuple(cand_syms),
                ).fetchall()
                if liq_rows:
                    cand_syms = [str(r[0]) for r in liq_rows]

            quick = _compute_stock_7dim_quick(conn, cand_syms)
            for sym, st in quick.items():
                if st["is_vetoed"]:
                    continue
                sw2_lbl = _clean_sw2_name((member_meta.get(sym) or ("", ""))[1])
                scored_leaders.append(
                    {
                        "symbol": sym,
                        "name": member_syms.get(sym, sym),
                        "sector_sw2": sw2_lbl,
                        "close": st["close"],
                        "pct_chg_1d": st["pct_chg_1d"],
                        "ret_20d_pct": st["ret_20d_pct"],
                        "resonance_score": st["resonance_score"],
                        "rr_ratio": st["rr_ratio"],
                        "ref_stop_loss": st["ref_stop_loss"],
                        "pe_ttm": st["pe_ttm"],
                        "roe_pct": st["roe_pct"],
                        "rating_tag": st["short_tag"],
                    }
                )
            scored_leaders.sort(
                key=lambda x: (
                    float(x["resonance_score"]),
                    float(x["ret_20d_pct"]),
                    -float(x["pe_ttm"] or 999.0),
                ),
                reverse=True,
            )

        top_leaders = scored_leaders[:10]

        # 60D smooth area chart series
        series_60d: list[dict[str, Any]] = []
        start_idx = max(0, len(closes) - 60)
        for idx in range(start_idx, len(closes)):
            win = closes[max(0, idx - 19) : idx + 1]
            series_60d.append(
                {
                    "date": dates[idx],
                    "close": round(closes[idx], 2),
                    "ma20": round(sum(win) / len(win), 2),
                }
            )

        rel_ma20 = ((c0 / ma20) - 1.0) * 100.0 if ma20 > 0 else 0.0
        ma20_pos_str = (
            f"高于20日线 {abs(rel_ma20):.1f}%"
            if rel_ma20 >= 0
            else f"低于20日线 {abs(rel_ma20):.1f}%"
        )
        kpis = [
            {
                "label": "20日涨跌与排名",
                "value": f"{ret_20d:+.1f}%",
                "sub": f"全行业第 {rank_20d}/{total_sectors} · 今日 {pct_1d:+.2f}%",
                "color": "red" if ret_20d > 0 else ("green" if ret_20d < 0 else "grey"),
            },
            {
                "label": "60日中期趋势",
                "value": f"{ret_60d:+.1f}%",
                "sub": f"60日第 {rank_60d}/{total_sectors} · 5日 {ret_5d:+.1f}%",
                "color": "red" if ret_60d > 0 else ("green" if ret_60d < 0 else "grey"),
            },
            {
                "label": "交易拥挤度",
                "value": crowding_label,
                "sub": f"拥挤分 {crowding_score:+.2f}"
                + (f" · PE {sector_pe:.1f}x" if sector_pe is not None else ""),
                "color": "orange" if crowding_score >= 0.8 else "blue",
            },
            {
                "label": "行业周期阶段",
                "value": cycle_stage,
                "sub": f"{ma20_pos_str} · 龙头 {len(top_leaders)} 只",
                "color": theme["text_color"],
            },
        ]

        return {
            "available": True,
            "index_code": spec.index_code,
            "sector_name": spec.name,
            "institute_group": spec.institute_group,
            "as_of_date": as_of,
            "close": round(c0, 2),
            "pct_chg_1d": pct_1d,
            "ret_5d_pct": ret_5d,
            "ret_20d_pct": ret_20d,
            "ret_60d_pct": ret_60d,
            "rank_20d": rank_20d,
            "rank_60d": rank_60d,
            "total_sectors": total_sectors,
            "crowding_score": crowding_score,
            "crowding_label": crowding_label,
            "prosperity_score": (
                round(prosperity_score, 2) if prosperity_score is not None else None
            ),
            "pe_ttm": round(sector_pe, 1) if sector_pe is not None else None,
            "cycle_stage": cycle_stage,
            "cycle_stage_reason": cycle_reason,
            "theme": theme,
            "kpis": kpis,
            "price_ladder": ladder,
            "risk_reward": rr,
            "series_60d": series_60d,
            "top_leaders": top_leaders,
            "sector_health": sec_health,
            "subsector_breakdown": sw_lookthrough.get("subsector_breakdown") or [],
            "subsector_summary": sw_lookthrough.get("subsector_summary") or "",
            "cycle_playbook": {
                "core_drivers": spec.core_drivers,
                "big_cycle": spec.big_cycle,
                "small_cycle": spec.small_cycle,
                "lead_lag_months": spec.lead_lag_months,
                "stage_stock_selection": spec.stage_stock_selection,
                "falsification_checklist": list(spec.falsification_checklist),
            },
        }


# ---------------------------------------------------------------------------
# 4. Mixed Watchlist Radar Evaluator (stock + index + benchmark + sector)
# ---------------------------------------------------------------------------


def _evaluate_buy_zone_flag(
    *,
    price: float | None,
    ma20: float | None,
    boll_lower: float | None,
    target_buy_price: float | None,
    alert_price: float | None,
    score: float | None,
    is_vetoed: bool,
    is_yield: bool = False,
) -> tuple[bool, str, bool]:
    """Return `(buy_zone_triggered, buy_zone_reason, alert_triggered)`."""
    if price is None:
        return False, "暂无最新价格", False

    alert_hit = (
        alert_price is not None
        and alert_price > 0
        and ((price >= alert_price) if is_yield else (price <= alert_price))
    )

    if is_vetoed:
        return False, "触发排雷一票否决，禁止买入", alert_hit

    if target_buy_price is not None and target_buy_price > 0:
        if is_yield:
            if price >= target_buy_price - 0.03:
                return True, f"利率触及配置目标区（≥{target_buy_price:.2f}%）", alert_hit
            return False, f"距目标利率 {target_buy_price:.2f}% 尚有空间", alert_hit
        if price <= target_buy_price * 1.015:
            dist = (price / target_buy_price - 1.0) * 100.0
            return (
                True,
                f"已进入目标买点区（目标 {target_buy_price:.2f}，偏离 {dist:+.1f}%）",
                alert_hit,
            )
        dist = (price / target_buy_price - 1.0) * 100.0
        return False, f"高于目标买点 {dist:+.1f}%，继续等待回踩", alert_hit

    if alert_hit and alert_price is not None:
        return True, f"触发自选价格预警位（≤{alert_price:.2f}）", True

    if not is_yield and ma20 is not None and ma20 > 0:
        dist_ma20 = (price / ma20 - 1.0) * 100.0
        near_ma20_pullback = -3.0 <= dist_ma20 <= 1.5
        near_boll_low = boll_lower is not None and boll_lower > 0 and price <= boll_lower * 1.01
        if (near_ma20_pullback or near_boll_low) and (score is None or score >= 55.0):
            hint = "回踩 MA20 支撑区" if near_ma20_pullback else "触及布林下轨支撑区"
            return True, f"{hint}（距 MA20 {dist_ma20:+.1f}%）", alert_hit

    return False, "暂未触发理想买点", alert_hit


def evaluate_mixed_watchlist(
    items: Sequence[dict[str, Any]],
    *,
    db_path: Path = DB_PATH,
    live_quotes: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Evaluate mixed `stock + index + benchmark + sector` watchlist entries."""
    raw_items = [it for it in (items or []) if isinstance(it, dict) and it.get("symbol")]
    if not raw_items:
        return {
            "available": True,
            "is_empty": True,
            "total_count": 0,
            "buy_zone_count": 0,
            "alert_count": 0,
            "counts_by_type": {"stock": 0, "index": 0, "benchmark": 0, "sector": 0},
            "items": [],
            "buy_zone_items": [],
            "quick_add_suggestions": [dict(x) for x in DEFAULT_WATCHLIST_QUICK_ADD],
            "summary_text": "当前自选观察池为空，可一键加入科创综指、恒生科技或纳斯达克开始盯盘。",
        }

    # Normalize & classify every item first
    normalized_entries: list[dict[str, Any]] = []
    stock_syms: list[str] = []
    for it in raw_items:
        raw_sym = str(it["symbol"]).strip()
        exp_type = str(it.get("asset_type") or "").strip().lower()
        if exp_type in {"stock", "index", "benchmark", "sector"}:
            atype = exp_type
            if atype in {"index", "benchmark"}:
                ns = _resolve_native_spec(raw_sym)
                canon = ns.canonical_id if ns else raw_sym.upper()
                disp = str(it.get("name") or (ns.display_name if ns else canon))
            elif atype == "sector":
                sw = _resolve_sw1_spec(raw_sym)
                canon = sw.index_code if sw else raw_sym.upper()
                disp = str(it.get("name") or (sw.name if sw else canon))
            else:
                canon = normalize_a_share_symbol(raw_sym)
                disp = str(it.get("name") or canon)
        else:
            atype, canon, guessed_name = classify_asset_query(raw_sym, db_path=db_path)
            if atype == "unknown":
                atype = "stock"
                canon = normalize_a_share_symbol(raw_sym)
            disp = str(it.get("name") or guessed_name or canon)

        if atype == "stock":
            stock_syms.append(canon)
        normalized_entries.append(
            {
                "raw_symbol": raw_sym,
                "symbol": canon,
                "name": disp,
                "asset_type": atype,
                "target_buy_price": _f(it.get("target_buy_price")),
                "alert_price": _f(it.get("alert_price")),
                "note": str(it.get("note") or "").strip(),
            }
        )

    # Batch evaluate stocks against SQLite once
    stock_metrics: dict[str, dict[str, Any]] = {}
    stock_names: dict[str, str] = {}
    if stock_syms and db_path and Path(db_path).is_file():
        with connect_research(db_path=Path(db_path), readonly=True) as conn:
            stock_metrics = _compute_stock_7dim_quick(conn, stock_syms, live_quotes=live_quotes)
            if _table_exists(conn, "dim_assets"):
                ph = ",".join("?" for _ in stock_syms)
                for r in conn.execute(
                    f"SELECT symbol, name FROM dim_assets WHERE symbol IN ({ph})",
                    tuple(stock_syms),
                ).fetchall():
                    stock_names[str(r[0])] = str(r[1] or r[0])

    evaluated: list[dict[str, Any]] = []
    counts = {"stock": 0, "index": 0, "benchmark": 0, "sector": 0}
    lq_map = live_quotes or {}

    for entry in normalized_entries:
        sym = entry["symbol"]
        atype = entry["asset_type"]
        counts[atype] = counts.get(atype, 0) + 1
        lq = lq_map.get(sym) or lq_map.get(entry["raw_symbol"])

        if atype == "stock":
            st = stock_metrics.get(sym)
            disp = entry["name"] if entry["name"] != sym else stock_names.get(sym, entry["name"])
            if st is not None:
                px = st["close"]
                pct1d = st["pct_chg_1d"]
                ret20d = st.get("ret_20d_pct")
                ma20 = st["ma20"]
                boll_lower = st["boll_lower"]
                score = st["resonance_score"]
                rating = st["rating"]
                short_tag = st["short_tag"]
                theme = st["theme"]
                is_vetoed = bool(st["is_vetoed"])
                as_of = st["as_of_date"]
                is_live = bool(st["is_live"])
            else:
                px = _f((lq or {}).get("price") or (lq or {}).get("close"))
                pct1d = _f((lq or {}).get("change_pct") or (lq or {}).get("pct_chg"))
                ret20d = None
                ma20 = None
                boll_lower = None
                score = None
                rating = "数据待同步"
                short_tag = "待同步"
                theme = dict(SEMANTIC_THEMES["neutral"])
                is_vetoed = False
                as_of = str((lq or {}).get("as_of") or "待同步")[:10]
                is_live = px is not None
            is_yield = False

        elif atype in {"index", "benchmark"}:
            diag = diagnose_native_index(sym, db_path=db_path, live_quote=lq)
            disp = str(diag.get("name") or entry["name"])
            if diag.get("available"):
                px = _f(diag.get("close"))
                pct1d = _f(diag.get("pct_chg_1d"))
                ret20d = _f(diag.get("ret_20d_pct"))
                ma20 = _f((diag.get("price_ladder") or {}).get("ma20"))
                boll_lower = _f((diag.get("price_ladder") or {}).get("boll_lower"))
                score = _f(diag.get("trend_score"))
                rating = str(diag.get("rating") or "箱体震荡")
                short_tag = str(diag.get("short_tag") or "均衡标配")
                theme = dict(diag.get("theme") or SEMANTIC_THEMES["neutral"])
                as_of = str(diag.get("as_of_date") or "最新")
                is_live = "live_quote" in str(diag.get("source_note") or "")
                is_yield = bool(diag.get("is_yield"))
            else:
                px = _f((lq or {}).get("price") or (lq or {}).get("close"))
                pct1d = _f((lq or {}).get("change_pct") or (lq or {}).get("pct_chg"))
                ret20d = None
                ma20 = None
                boll_lower = None
                score = None
                rating = "数据待同步"
                short_tag = "待同步"
                theme = dict(SEMANTIC_THEMES["neutral"])
                as_of = "待同步"
                is_live = False
                is_yield = False
            is_vetoed = False

        else:  # sector
            sdiag = diagnose_sw1_sector(sym, db_path=db_path, live_quote=lq)
            disp = str(sdiag.get("sector_name") or entry["name"])
            if sdiag.get("available"):
                px = _f(sdiag.get("close"))
                pct1d = _f(sdiag.get("pct_chg_1d"))
                ret20d = _f(sdiag.get("ret_20d_pct"))
                ma20 = _f((sdiag.get("price_ladder") or {}).get("ma20"))
                boll_lower = _f((sdiag.get("price_ladder") or {}).get("boll_lower"))
                # Derive 0-100 sector radar score from 20D/60D return & low crowding
                r20 = ret20d or 0.0
                crd = _f(sdiag.get("crowding_score")) or 0.0
                score = round(_clamp(58.0 + r20 * 1.3 - crd * 8.0, 15.0, 95.0), 1)
                rating = str(sdiag.get("cycle_stage") or "震荡轮动期")
                short_tag = rating
                theme = dict(sdiag.get("theme") or SEMANTIC_THEMES["neutral"])
                as_of = str(sdiag.get("as_of_date") or "最新")
                is_live = lq is not None
            else:
                px = None
                pct1d = None
                ret20d = None
                ma20 = None
                boll_lower = None
                score = None
                rating = "数据待同步"
                short_tag = "待同步"
                theme = dict(SEMANTIC_THEMES["neutral"])
                as_of = "待同步"
                is_live = False
            is_vetoed = False
            is_yield = False

        dist_ma20 = (
            _dist_pct(px, ma20)
            if not is_yield
            else (round((px - ma20) * 100.0, 1) if (px is not None and ma20 is not None) else None)
        )
        dist_target = (
            _dist_pct(px, entry["target_buy_price"])
            if (not is_yield and entry["target_buy_price"] is not None)
            else (
                round((px - entry["target_buy_price"]) * 100.0, 1)
                if (is_yield and px is not None and entry["target_buy_price"] is not None)
                else None
            )
        )

        buy_hit, buy_reason, alert_hit = _evaluate_buy_zone_flag(
            price=px,
            ma20=ma20,
            boll_lower=boll_lower,
            target_buy_price=entry["target_buy_price"],
            alert_price=entry["alert_price"],
            score=score,
            is_vetoed=is_vetoed,
            is_yield=is_yield,
        )

        evaluated.append(
            {
                "symbol": sym,
                "name": disp,
                "asset_type": atype,
                "asset_type_zh": {
                    "stock": "个股",
                    "index": "原生指数",
                    "benchmark": "宏观基准",
                    "sector": "申万行业",
                }.get(atype, "标的"),
                "as_of_date": as_of,
                "is_live": is_live,
                "is_yield": is_yield,
                "price": px,
                "pct_chg_1d": pct1d,
                "ret_20d_pct": round(ret20d, 1) if ret20d is not None else None,
                "ma20": ma20,
                "dist_to_ma20_pct": dist_ma20,
                "target_buy_price": entry["target_buy_price"],
                "dist_to_target_pct": dist_target,
                "alert_price": entry["alert_price"],
                "score": score,
                "rating": rating,
                "short_tag": short_tag,
                "theme": theme,
                "is_vetoed": is_vetoed,
                "buy_zone_triggered": buy_hit,
                "buy_zone_reason": buy_reason,
                "alert_triggered": alert_hit,
                "note": entry["note"],
            }
        )

    # Sort: buy-zone triggered first, then alert triggered, then higher score
    evaluated.sort(
        key=lambda x: (
            not bool(x["buy_zone_triggered"]),
            not bool(x["alert_triggered"]),
            -(float(x["score"]) if x["score"] is not None else -1.0),
            x["symbol"],
        )
    )
    buy_zone_items = [x for x in evaluated if x["buy_zone_triggered"]]
    alert_count = sum(1 for x in evaluated if x["alert_triggered"])

    summary = (
        f"共监控 {len(evaluated)} 只自选（个股 {counts['stock']} · 指数 {counts['index']} · "
        f"基准 {counts['benchmark']} · 行业 {counts['sector']}），"
        + (
            f"其中 {len(buy_zone_items)} 只已进入理想买点区"
            if buy_zone_items
            else "今日暂无触发买点标的，继续耐心跟踪"
        )
    )

    return {
        "available": True,
        "is_empty": False,
        "total_count": len(evaluated),
        "buy_zone_count": len(buy_zone_items),
        "alert_count": alert_count,
        "counts_by_type": counts,
        "items": evaluated,
        "buy_zone_items": buy_zone_items,
        "quick_add_suggestions": [dict(x) for x in DEFAULT_WATCHLIST_QUICK_ADD],
        "summary_text": summary,
    }


__all__ = [
    "DEFAULT_WATCHLIST_QUICK_ADD",
    "NATIVE_INDEX_AND_BENCHMARK_SPECS",
    "NATIVE_SPEC_BY_ID",
    "SEMANTIC_THEMES",
    "SW1_SPEC_BY_CODE",
    "SW1_SPEC_BY_NAME",
    "NativeAssetSpec",
    "classify_asset_query",
    "diagnose_native_index",
    "diagnose_sw1_sector",
    "evaluate_mixed_watchlist",
]
