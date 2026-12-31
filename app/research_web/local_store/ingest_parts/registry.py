"""Dataset registry, bounded defaults, and IngestOutcome model for LocalDataStore."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from ..models import (
    BEA_ARCHIVE_SERIES,
    VALID_DATASET_STATUSES,
    DatasetSyncSpec,
    LocalRecord,
    LocalStoreError,
)

_SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
DEFAULT_DATA_HOME = Path.home() / ".research-workbench" / "research-web"
DEFAULT_ZQ_ARCHIVE_ROOT = Path("/Volumes/WorkDisk/Data/RWB/crawlers-zq-archive-20261127")

# Bounded default universes so sync_all never launches an unbounded 5,580-stock scrape.
DEFAULT_BOUNDED_SYMBOLS: tuple[str, ...] = ("600519.SH", "000001.SZ", "300750.SZ")
DEFAULT_BOUNDED_ETFS: tuple[str, ...] = ("510300.SH", "510050.SH", "159915.SZ")
DEFAULT_BOUNDED_FUNDS: tuple[str, ...] = ("510300", "000001", "110022")
DEFAULT_BOUNDED_INDICES: tuple[str, ...] = ("000001.SH", "000300.SH", "399006.SZ")
DEFAULT_BOUNDED_CN_MACRO: tuple[str, ...] = ("cpi", "gdp", "pmi", "m2")
DEFAULT_BOUNDED_MACRO_SERIES: tuple[str, ...] = (
    "ext_fred:DFF",
    "ext_fred:DGS10",
    "ext_fred:CPIAUCSL",
    "ext_nyfed:rates",
    "ext_treasury:cash",
    "ext_worldbank:inflation",
    "ext_wgc:etf-holdings",
    "ext_wgc:etf-flows",
    "ext_spdr:gld",
    "ext_kapsarc:production",
    "ext_bls:series",
)
DEFAULT_BOUNDED_NEWS_SOURCES: tuple[str, ...] = (
    "cls",
    "ext_wallstreetcn",
    "ext_jin10",
    "ext_fed",
    "ext_eastmoney",
    "ext_aihot",
)
DEFAULT_OVERVIEW_SECTIONS: tuple[str, ...] = (
    "quotes",
    "indices",
    "indices:terminal-v2",
    "indices:global-v1",
    "industry",
    "concept",
    "flows:industry:today",
)

_CNY_STOCK_UNITS = (
    '{"amount":"CNY","close":"CNY","high":"CNY","low":"CNY","open":"CNY",'
    '"price":"CNY","volume":"share"}'
)
_TINYSOFT_UNVERIFIED_UNITS = '{"amount":"CNY","price":"unverified","volume":"share"}'


@dataclass
class IngestOutcome:
    """Normalized ingestion batch outcome before partition splitting and commit."""

    status: str
    records: list[LocalRecord] = field(default_factory=list)
    raw_payloads: dict[str, bytes] = field(default_factory=dict)
    scope_key: str = "*"
    error_code: str | None = None
    error_message: str | None = None
    next_cursor: dict[str, Any] | None = None
    is_partial: bool = False

    def __post_init__(self) -> None:
        if self.status not in VALID_DATASET_STATUSES:
            raise LocalStoreError("invalid_record", f"invalid_ingest_status:{self.status}")


DATASET_REGISTRY: dict[str, DatasetSyncSpec] = {
    # Category 1: market_quotes_indices
    "market_quotes_indices.stock_daily.none": DatasetSyncSpec(
        dataset_id="market_quotes_indices.stock_daily.none",
        category="market_quotes_indices",
        cadence="daily",
        default_source="akshare",
        adjustment="none",
        frequency="daily",
        units_json=_CNY_STOCK_UNITS,
        basis="vendor_native",
        partition_strategy="bars_daily:stock:year",
        table_name="bars_daily",
        description="A股不复权日线（raw）",
        bounded_symbols=DEFAULT_BOUNDED_SYMBOLS,
    ),
    "market_quotes_indices.stock_daily.qfq": DatasetSyncSpec(
        dataset_id="market_quotes_indices.stock_daily.qfq",
        category="market_quotes_indices",
        cadence="daily",
        default_source="akshare",
        adjustment="qfq",
        frequency="daily",
        units_json=_CNY_STOCK_UNITS,
        basis="vendor_native",
        partition_strategy="bars_daily:stock_qfq:year",
        table_name="bars_daily",
        description="A股前复权日线（独立数据集，不与 raw 混写）",
        bounded_symbols=DEFAULT_BOUNDED_SYMBOLS,
    ),
    "market_quotes_indices.stock_daily.hfq": DatasetSyncSpec(
        dataset_id="market_quotes_indices.stock_daily.hfq",
        category="market_quotes_indices",
        cadence="daily",
        default_source="akshare",
        adjustment="hfq",
        frequency="daily",
        units_json=_CNY_STOCK_UNITS,
        basis="vendor_native",
        partition_strategy="bars_daily:stock_hfq:year",
        table_name="bars_daily",
        description="A股后复权日线（独立数据集，不与 raw 混写）",
        bounded_symbols=DEFAULT_BOUNDED_SYMBOLS,
    ),
    "market_quotes_indices.adjustment_factors": DatasetSyncSpec(
        dataset_id="market_quotes_indices.adjustment_factors",
        category="market_quotes_indices",
        cadence="daily",
        default_source="tinysoft",
        adjustment="na",
        frequency="daily",
        units_json='{"factor":"ratio"}',
        basis="derived_reference",
        partition_strategy="adjustment_factors:year",
        table_name="adjustment_factors",
        description="A股复权因子与上市日期对照",
        bounded_symbols=DEFAULT_BOUNDED_SYMBOLS,
    ),
    "market_quotes_indices.stock_minute.1m.none": DatasetSyncSpec(
        dataset_id="market_quotes_indices.stock_minute.1m.none",
        category="market_quotes_indices",
        cadence="minute",
        default_source="akshare_minute",
        adjustment="none",
        frequency="1m",
        units_json='{"amount":"CNY","price":"CNY","volume":"provider_defined"}',
        basis="vendor_native",
        partition_strategy="bars_minute:1m:month",
        table_name="bars_minute",
        description="A股 1 分钟 K 线（不复权）",
        bounded_symbols=DEFAULT_BOUNDED_SYMBOLS,
    ),
    "market_quotes_indices.stock_minute.5m.none": DatasetSyncSpec(
        dataset_id="market_quotes_indices.stock_minute.5m.none",
        category="market_quotes_indices",
        cadence="minute",
        default_source="akshare_minute",
        adjustment="none",
        frequency="5m",
        units_json='{"amount":"CNY","price":"CNY","volume":"provider_defined"}',
        basis="vendor_native",
        partition_strategy="bars_minute:5m:month",
        table_name="bars_minute",
        description="A股 5 分钟 K 线（不复权）",
        bounded_symbols=DEFAULT_BOUNDED_SYMBOLS,
    ),
    "market_quotes_indices.etf_daily.none": DatasetSyncSpec(
        dataset_id="market_quotes_indices.etf_daily.none",
        category="market_quotes_indices",
        cadence="daily",
        default_source="akshare",
        adjustment="none",
        frequency="daily",
        units_json='{"price":"CNY","volume":"provider_defined"}',
        basis="vendor_native",
        partition_strategy="bars_daily:etf:year",
        table_name="bars_daily",
        description="ETF 不复权日线",
        bounded_symbols=DEFAULT_BOUNDED_ETFS,
    ),
    "market_quotes_indices.etf_minute.1m.none": DatasetSyncSpec(
        dataset_id="market_quotes_indices.etf_minute.1m.none",
        category="market_quotes_indices",
        cadence="minute",
        default_source="akshare_minute",
        adjustment="none",
        frequency="1m",
        units_json='{"price":"CNY","volume":"provider_defined"}',
        basis="vendor_native",
        partition_strategy="bars_minute:etf_1m:month",
        table_name="bars_minute",
        description="ETF 1 分钟 K 线（不复权）",
        bounded_symbols=DEFAULT_BOUNDED_ETFS,
    ),
    "market_quotes_indices.index_daily.none": DatasetSyncSpec(
        dataset_id="market_quotes_indices.index_daily.none",
        category="market_quotes_indices",
        cadence="daily",
        default_source="akshare",
        adjustment="none",
        frequency="daily",
        units_json='{"price":"points","volume":"provider_defined"}',
        basis="vendor_native",
        partition_strategy="bars_daily:index:year",
        table_name="bars_daily",
        description="指数不复权日线",
        bounded_symbols=DEFAULT_BOUNDED_INDICES,
    ),
    "market_quotes_indices.market_overview": DatasetSyncSpec(
        dataset_id="market_quotes_indices.market_overview",
        category="market_quotes_indices",
        cadence="daily",
        default_source="eastmoney",
        adjustment="na",
        frequency="daily",
        units_json="{}",
        basis="first_observed",
        partition_strategy="market_snapshots:year",
        table_name="market_snapshots",
        description="全市场行情快照、指数、行业/概念板块、资金流及证券目录",
        bounded_symbols=DEFAULT_OVERVIEW_SECTIONS,
    ),
    "market_quotes_indices.trading_calendar": DatasetSyncSpec(
        dataset_id="market_quotes_indices.trading_calendar",
        category="market_quotes_indices",
        cadence="weekly",
        default_source="akshare",
        adjustment="na",
        frequency="daily",
        units_json="{}",
        basis="official_release",
        partition_strategy="trading_calendar:year",
        table_name="trading_calendar",
        description="A股交易日历",
        bounded_symbols=("CN",),
    ),
    # Category 2: financials_fundamentals
    "financials_fundamentals.financial_statements": DatasetSyncSpec(
        dataset_id="financials_fundamentals.financial_statements",
        category="financials_fundamentals",
        cadence="quarterly",
        default_source="akshare",
        adjustment="na",
        frequency="quarterly",
        units_json='{"net_profit":"CNY","revenue":"CNY"}',
        basis="first_observed",
        partition_strategy="financial_records:year",
        table_name="financial_records",
        description="A股财务摘要、利润表、盈利能力与现金流比率",
        bounded_symbols=DEFAULT_BOUNDED_SYMBOLS,
    ),
    "financials_fundamentals.fund_nav": DatasetSyncSpec(
        dataset_id="financials_fundamentals.fund_nav",
        category="financials_fundamentals",
        cadence="daily",
        default_source="eastmoney_fund",
        adjustment="na",
        frequency="daily",
        units_json='{"cumulative_nav":"CNY/share","unit_nav":"CNY/share"}',
        basis="vendor_native",
        partition_strategy="fund_records:year",
        table_name="fund_records",
        description="公募基金净值、基本资料与披露持仓",
        bounded_symbols=DEFAULT_BOUNDED_FUNDS,
    ),
    # Category 3: macro_edb
    "macro_edb.cn_macro": DatasetSyncSpec(
        dataset_id="macro_edb.cn_macro",
        category="macro_edb",
        cadence="monthly",
        default_source="akshare",
        adjustment="na",
        frequency="monthly",
        units_json='{"value":"provider_native"}',
        basis="first_observed",
        partition_strategy="macro_series:single",
        table_name="macro_series",
        description="中国宏观统计序列（CPI/GDP/PMI/M2）",
        bounded_symbols=DEFAULT_BOUNDED_CN_MACRO,
    ),
    "macro_edb.global_edb": DatasetSyncSpec(
        dataset_id="macro_edb.global_edb",
        category="macro_edb",
        cadence="daily",
        default_source="ext_fred",
        adjustment="na",
        frequency="daily",
        units_json='{"value":"provider_native"}',
        basis="first_observed",
        partition_strategy="macro_series:single",
        table_name="macro_series",
        description="全球官方与大宗 EDB 序列（FRED/NYFed/Treasury/WorldBank/WGC/SPDR/KAPSARC/BLS）",
        bounded_symbols=DEFAULT_BOUNDED_MACRO_SERIES,
    ),
    "macro_edb.bea_archive": DatasetSyncSpec(
        dataset_id="macro_edb.bea_archive",
        category="macro_edb",
        cadence="on_demand",
        default_source="bea_archive",
        adjustment="na",
        frequency="quarterly",
        units_json='{"value":"percent_qoq_saar"}',
        basis="official_archived_release",
        partition_strategy="macro_series:single",
        table_name="macro_series",
        description="BEA 2024Q2 GDP 官方归档发布（含已验证 available_at 与 PIT 标识）",
        bounded_symbols=(BEA_ARCHIVE_SERIES,),
    ),
    # Category 4: news_text_kb
    "news_text_kb.news_telegraph": DatasetSyncSpec(
        dataset_id="news_text_kb.news_telegraph",
        category="news_text_kb",
        cadence="minute",
        default_source="cls",
        adjustment="na",
        frequency="irregular",
        units_json="{}",
        basis="first_observed",
        partition_strategy="text_items:year",
        table_name="text_items",
        description="财联社电报、华尔街见闻、金十、美联储 RSS、东财快讯与 AIHOT",
        bounded_symbols=DEFAULT_BOUNDED_NEWS_SOURCES,
    ),
    "news_text_kb.knowledge_archive": DatasetSyncSpec(
        dataset_id="news_text_kb.knowledge_archive",
        category="news_text_kb",
        cadence="on_demand",
        default_source="local_archive",
        adjustment="na",
        frequency="irregular",
        units_json="{}",
        basis="first_observed",
        partition_strategy="text_items:year",
        table_name="text_items",
        description="本地只读知识同步索引、事件时间线及知丘文本档案（不复制 pdfs 原件）",
        bounded_symbols=("knowledge_sync", "event_timeline", "zq_archive"),
    ),
}

DATASET_SUPPORTED_SOURCES: dict[str, tuple[str, ...]] = {
    "market_quotes_indices.stock_daily.none": (
        "akshare",
        "baostock",
        "wind",
        "ext_finance_mcp",
        "tinysoft",
    ),
    "market_quotes_indices.stock_daily.qfq": ("akshare", "wind", "tinysoft"),
    "market_quotes_indices.stock_daily.hfq": ("akshare", "wind", "tinysoft"),
    "market_quotes_indices.adjustment_factors": ("tinysoft",),
    "market_quotes_indices.stock_minute.1m.none": ("akshare_minute", "tinysoft"),
    "market_quotes_indices.stock_minute.5m.none": ("akshare_minute", "tinysoft"),
    "market_quotes_indices.etf_daily.none": ("akshare",),
    "market_quotes_indices.etf_minute.1m.none": ("akshare_minute",),
    "market_quotes_indices.index_daily.none": ("akshare",),
    "market_quotes_indices.market_overview": ("eastmoney", "akshare", "local_cache"),
    "market_quotes_indices.trading_calendar": ("akshare", "baostock", "tinysoft"),
    "financials_fundamentals.financial_statements": ("akshare", "baostock", "tinysoft", "wind"),
    "financials_fundamentals.fund_nav": ("eastmoney_fund",),
    "macro_edb.cn_macro": ("akshare",),
    "macro_edb.global_edb": (
        "ext_fred",
        "ext_nyfed",
        "ext_treasury",
        "ext_worldbank",
        "ext_wgc",
        "ext_spdr",
        "ext_kapsarc",
        "ext_bls",
    ),
    "macro_edb.bea_archive": ("bea_archive",),
    "news_text_kb.news_telegraph": (
        "cls",
        "ext_wallstreetcn",
        "ext_jin10",
        "ext_fed",
        "ext_eastmoney",
        "ext_aihot",
        "aihot",
    ),
    "news_text_kb.knowledge_archive": ("local_archive",),
}


def get_dataset_spec(dataset_id: str) -> DatasetSyncSpec:
    spec = DATASET_REGISTRY.get(dataset_id)
    if spec is None:
        raise LocalStoreError("unknown_dataset", f"unknown_dataset:{dataset_id}")
    return spec
