"""Pure-stdlib Single Source of Truth (SSOT) for asset families & core benchmark indices.

Strict L0_kernel invariants:
- Pure Python standard library only (zero pydantic, FastAPI, pandas, or upper-layer imports).
- Shared across `app/research_web/datahub/`, `app/research_web/local_store/`,
  `app/research_web/fingpt_harness/`, and `research_engine/ingest/`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from core.lake_common import LAKE_SOURCE_TO_DATAHUB


@dataclass(frozen=True)
class AssetFamilySpec:
    """Canonical definition of an asset family across DataHub and WorkDisk PIT Lake."""

    family_id: str
    asset_type: str
    market: str
    exchange_suffixes: tuple[str, ...]
    datahub_domain: str
    primary_lake_table: str
    lake_tags: tuple[str, ...]
    description: str


@dataclass(frozen=True)
class BenchmarkIndexSpec:
    """Canonical benchmark index metadata shared by DataHub, FinGPT Compare, and Lake ingest."""

    symbol: str
    name: str
    market: str
    exchange: str
    family_id: str
    aliases: tuple[str, ...] = ()
    short_candidates: tuple[str, ...] = ()
    long_candidates: tuple[str, ...] = ()


ASSET_FAMILY_SPECS: tuple[AssetFamilySpec, ...] = (
    AssetFamilySpec(
        family_id="cn_stock",
        asset_type="stock",
        market="CN",
        exchange_suffixes=("SH", "SZ", "BJ"),
        datahub_domain="stock_data",
        primary_lake_table="bars_daily_raw",
        lake_tags=("a_share",),
        description="沪深北 A 股（含主板、科创板、创业板、北交所）",
    ),
    AssetFamilySpec(
        family_id="cn_etf",
        asset_type="etf",
        market="CN",
        exchange_suffixes=("SH", "SZ"),
        datahub_domain="fund_data",
        primary_lake_table="bars_daily_raw",
        lake_tags=("etf", "cn_etf"),
        description="沪深场内 ETF（含宽基、行业主题、QDII、商品及债券 ETF）",
    ),
    AssetFamilySpec(
        family_id="cn_open_fund",
        asset_type="fund",
        market="CN",
        exchange_suffixes=("OF",),
        datahub_domain="fund_data",
        primary_lake_table="fund_records_pit",
        lake_tags=("open_fund",),
        description="场外公募基金与联接基金净值序列",
    ),
    AssetFamilySpec(
        family_id="csi_index",
        asset_type="index",
        market="CN",
        exchange_suffixes=("CSI",),
        datahub_domain="index_data",
        primary_lake_table="bars_daily_raw",
        lake_tags=("csindex_universe", "huazheng_universe"),
        description="中证与华证官方价格/全收益指数",
    ),
    AssetFamilySpec(
        family_id="cni_index",
        asset_type="index",
        market="CN",
        exchange_suffixes=("CNI",),
        datahub_domain="index_data",
        primary_lake_table="bars_daily_raw",
        lake_tags=("cnindex_universe",),
        description="国证与深证系列官方指数",
    ),
    AssetFamilySpec(
        family_id="sw_index",
        asset_type="index",
        market="CN",
        exchange_suffixes=("SI",),
        datahub_domain="index_data",
        primary_lake_table="bars_daily_raw",
        lake_tags=("sw_industry",),
        description="申万一级/二级行业指数",
    ),
    AssetFamilySpec(
        family_id="cn_exchange_index",
        asset_type="index",
        market="CN",
        exchange_suffixes=("SH", "SZ", "BJ"),
        datahub_domain="index_data",
        primary_lake_table="bars_daily_raw",
        lake_tags=("cn_broad_index",),
        description="上交所/深交所/北交所核心宽基指数",
    ),
    AssetFamilySpec(
        family_id="hk_index",
        asset_type="index",
        market="HK",
        exchange_suffixes=("HI",),
        datahub_domain="index_data",
        primary_lake_table="bars_daily_raw",
        lake_tags=("hk_index", "global_index"),
        description="恒生系列港股指数",
    ),
    AssetFamilySpec(
        family_id="us_global_index",
        asset_type="index",
        market="US",
        exchange_suffixes=("GI",),
        datahub_domain="index_data",
        primary_lake_table="bars_daily_raw",
        lake_tags=("global_index",),
        description="美股及全球主要市场基准指数",
    ),
    AssetFamilySpec(
        family_id="hk_us_stock",
        asset_type="stock",
        market="GLOBAL",
        exchange_suffixes=("HK", "US"),
        datahub_domain="stock_data",
        primary_lake_table="bars_daily_raw",
        lake_tags=("hk_stock", "us_stock"),
        description="港股与美股个股（收盘快照与日线）",
    ),
    AssetFamilySpec(
        family_id="cn_bond",
        asset_type="bond",
        market="CN",
        exchange_suffixes=("SH", "SZ", "IB"),
        datahub_domain="bond_data",
        primary_lake_table="bond_daily_raw",
        lake_tags=("convertible_bond", "china_bond"),
        description="境内可转债与中债收益率曲线",
    ),
    AssetFamilySpec(
        family_id="derivatives_commodity",
        asset_type="futures",
        market="GLOBAL",
        exchange_suffixes=("CMX", "NYM", "IPE", "LME", "SGE", "SHF", "DCE", "CZC", "CFE"),
        datahub_domain="derivatives_data",
        primary_lake_table="derivatives_daily_raw",
        lake_tags=("futures_main", "global_commodity"),
        description="国内主力连续期货、上金所现货与国际大宗商品基准",
    ),
)

_FAMILY_BY_ID: dict[str, AssetFamilySpec] = {spec.family_id: spec for spec in ASSET_FAMILY_SPECS}

CORE_BENCHMARK_INDICES: tuple[BenchmarkIndexSpec, ...] = (
    BenchmarkIndexSpec("000300.SH", "沪深300", "CN", "SH", "cn_exchange_index"),
    BenchmarkIndexSpec("000001.SH", "上证指数", "CN", "SH", "cn_exchange_index"),
    BenchmarkIndexSpec("000905.SH", "中证500", "CN", "SH", "cn_exchange_index"),
    BenchmarkIndexSpec("000852.SH", "中证1000", "CN", "SH", "cn_exchange_index"),
    BenchmarkIndexSpec("000016.SH", "上证50", "CN", "SH", "cn_exchange_index"),
    BenchmarkIndexSpec("000688.SH", "科创50", "CN", "SH", "cn_exchange_index"),
    BenchmarkIndexSpec("399001.SZ", "深证成指", "CN", "SZ", "cn_exchange_index"),
    BenchmarkIndexSpec("399006.SZ", "创业板指", "CN", "SZ", "cn_exchange_index"),
    BenchmarkIndexSpec("899050.BJ", "北证50", "CN", "BJ", "cn_exchange_index"),
    BenchmarkIndexSpec("H00922.CSI", "中证红利全收益指数", "CN", "CSI", "csi_index"),
    BenchmarkIndexSpec("000922.CSI", "中证红利指数", "CN", "CSI", "csi_index"),
    BenchmarkIndexSpec("H00300.CSI", "沪深300全收益指数", "CN", "CSI", "csi_index"),
    BenchmarkIndexSpec("H00905.CSI", "中证小盘500全收益指数", "CN", "CSI", "csi_index"),
    BenchmarkIndexSpec("H00852.CSI", "中证1000全收益指数", "CN", "CSI", "csi_index"),
    BenchmarkIndexSpec("H00016.CSI", "上证50全收益指数", "CN", "CSI", "csi_index"),
    BenchmarkIndexSpec("H30269.CSI", "中证红利低波动指数", "CN", "CSI", "csi_index"),
    BenchmarkIndexSpec("000510.CSI", "中证A500指数", "CN", "CSI", "csi_index"),
    BenchmarkIndexSpec("932000.CSI", "中证2000指数", "CN", "CSI", "csi_index"),
    BenchmarkIndexSpec(
        "SP500.GI",
        "标普500",
        "US",
        "GI",
        "us_global_index",
        aliases=("SPX", "SP500"),
        short_candidates=("SP500",),
        long_candidates=("SP500",),
    ),
    BenchmarkIndexSpec(
        "NASDAQ.GI",
        "纳斯达克综合",
        "US",
        "GI",
        "us_global_index",
        aliases=("NASDAQ",),
        short_candidates=("NASDAQ",),
        long_candidates=("NASDAQ",),
    ),
    BenchmarkIndexSpec(
        "DJI.GI",
        "道琼斯工业",
        "US",
        "GI",
        "us_global_index",
        aliases=("DJI",),
        short_candidates=("DJI",),
        long_candidates=("DJI",),
    ),
    BenchmarkIndexSpec(
        "NDX.GI",
        "纳斯达克100",
        "US",
        "GI",
        "us_global_index",
        aliases=("NDX",),
        short_candidates=("NASDAQ",),
        long_candidates=("NASDAQ",),
    ),
    BenchmarkIndexSpec(
        "HSI.HI",
        "恒生指数",
        "HK",
        "HI",
        "hk_index",
        aliases=("HSI",),
        short_candidates=("HSI",),
        long_candidates=("HSI.HI", "HSI"),
    ),
    BenchmarkIndexSpec(
        "HSTECH.HI",
        "恒生科技",
        "HK",
        "HI",
        "hk_index",
        aliases=("HSTECH",),
        short_candidates=("HSTECH",),
        long_candidates=("HSTECH.HI", "HSTECH"),
    ),
    BenchmarkIndexSpec(
        "HSCEI.HI",
        "恒生国企",
        "HK",
        "HI",
        "hk_index",
        aliases=("HSCEI",),
        short_candidates=("HSCEI",),
        long_candidates=("HSCEI.HI", "HSCEI"),
    ),
)

_BENCHMARK_BY_KEY: dict[str, BenchmarkIndexSpec] = {}
for _idx in CORE_BENCHMARK_INDICES:
    _BENCHMARK_BY_KEY[_idx.symbol.upper()] = _idx
    for _alias in _idx.aliases:
        _BENCHMARK_BY_KEY[_alias.upper()] = _idx

_CN_ETF_RE = re.compile(r"^(?:(?:51|56|58)\d{4}\.SH|159\d{3}\.SZ)$")
_CN_CB_RE = re.compile(r"^(?:11\d{4}\.SH|12\d{4}\.SZ)$")
_CN_EXCH_INDEX_RE = re.compile(r"^(?:000\d{3}\.SH|399\d{3}\.SZ|899\d{3}\.BJ)$")
_CN_STOCK_RE = re.compile(r"^(?:6\d{5}\.SH|(?:00|30)\d{4}\.SZ|(?:4|8|9)\d{5}\.BJ)$")


def resolve_benchmark_index(symbol_or_alias: str) -> BenchmarkIndexSpec | None:
    """Resolve canonical symbol or alias (e.g. `SPX`, `HSI`, `H00922.CSI`) to its spec."""
    key = str(symbol_or_alias or "").strip().upper()
    return _BENCHMARK_BY_KEY.get(key)


def classify_asset_symbol(symbol: str) -> AssetFamilySpec:
    """Classify a canonical or aliased symbol into its authoritative `AssetFamilySpec`."""
    sym = str(symbol or "").strip().upper()
    bench = _BENCHMARK_BY_KEY.get(sym)
    if bench is not None:
        return _FAMILY_BY_ID[bench.family_id]
    if sym.endswith(".CSI"):
        return _FAMILY_BY_ID["csi_index"]
    if sym.endswith(".CNI"):
        return _FAMILY_BY_ID["cni_index"]
    if sym.endswith(".SI"):
        return _FAMILY_BY_ID["sw_index"]
    if sym.endswith(".HI"):
        return _FAMILY_BY_ID["hk_index"]
    if sym.endswith(".GI"):
        return _FAMILY_BY_ID["us_global_index"]
    if sym.endswith(".OF"):
        return _FAMILY_BY_ID["cn_open_fund"]
    if sym.endswith((".HK", ".US")):
        return _FAMILY_BY_ID["hk_us_stock"]
    if _CN_ETF_RE.fullmatch(sym):
        return _FAMILY_BY_ID["cn_etf"]
    if _CN_CB_RE.fullmatch(sym) or sym.endswith(".IB"):
        return _FAMILY_BY_ID["cn_bond"]
    if _CN_EXCH_INDEX_RE.fullmatch(sym):
        return _FAMILY_BY_ID["cn_exchange_index"]
    if _CN_STOCK_RE.fullmatch(sym):
        return _FAMILY_BY_ID["cn_stock"]
    if "." in sym:
        suffix = sym.rsplit(".", 1)[-1]
        if suffix in _FAMILY_BY_ID["derivatives_commodity"].exchange_suffixes:
            return _FAMILY_BY_ID["derivatives_commodity"]
    return _FAMILY_BY_ID["cn_stock"]


def overseas_index_meta() -> dict[str, tuple[str, str, list[str], list[str]]]:
    """Build `(display_name, market, short_candidates, long_candidates)` map for overseas indices."""
    out: dict[str, tuple[str, str, list[str], list[str]]] = {}
    for spec in CORE_BENCHMARK_INDICES:
        if spec.market not in {"US", "HK"}:
            continue
        entry = (
            spec.name,
            spec.market,
            list(spec.short_candidates),
            list(spec.long_candidates),
        )
        out[spec.symbol] = entry
        for alias in spec.aliases:
            out[alias] = entry
    return out


def benchmark_display_names() -> dict[str, str]:
    """Return canonical symbol + alias -> display name mapping for core benchmark indices."""
    out: dict[str, str] = {}
    for spec in CORE_BENCHMARK_INDICES:
        out[spec.symbol] = spec.name
        for alias in spec.aliases:
            out[alias] = spec.name
    return out


def registry_summary() -> dict[str, Any]:
    """Return read-only SSOT summary for DataHub introspection & diagnostics."""
    return {
        "schema": "rwb_asset_source_registry_v1",
        "asset_families_count": len(ASSET_FAMILY_SPECS),
        "core_benchmark_indices_count": len(CORE_BENCHMARK_INDICES),
        "lake_source_mappings_count": len(LAKE_SOURCE_TO_DATAHUB),
        "asset_families": [
            {
                "family_id": spec.family_id,
                "asset_type": spec.asset_type,
                "market": spec.market,
                "exchange_suffixes": list(spec.exchange_suffixes),
                "datahub_domain": spec.datahub_domain,
                "primary_lake_table": spec.primary_lake_table,
                "lake_tags": list(spec.lake_tags),
            }
            for spec in ASSET_FAMILY_SPECS
        ],
    }
