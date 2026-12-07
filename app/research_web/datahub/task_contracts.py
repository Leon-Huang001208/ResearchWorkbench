"""Business tools translate fixed contracts, never caller-selected providers."""

from __future__ import annotations

import copy
import json
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.observability import get_logger

from .contracts import (
    BusinessQuery,
    TableFilter,
    TableOrder,
    stock_kline_query,
    stock_quote_query,
)
from .domains import (
    DOMAINS,
    AvailabilityStatus,
    domain,
    domain_of,
    validate_domains,
)
from .providers import ProviderError, cn_stock_identity
from .public_data import public_data_query

log = get_logger(__name__)

_PERIOD_TO_FREQUENCY: dict[str, str] = {
    "1": "1m",
    "1m": "1m",
    "3": "5m",
    "5m": "5m",
    "4": "10m",
    "10m": "10m",
    "5": "15m",
    "15m": "15m",
    "6": "30m",
    "30m": "30m",
    "7": "60m",
    "60m": "60m",
    "8": "120m",
    "120m": "120m",
    "9": "240m",
    "240m": "240m",
    "10": "daily",
    "day": "daily",
    "d": "daily",
    "daily": "daily",
    "日线": "daily",
    "11": "weekly",
    "week": "weekly",
    "w": "weekly",
    "weekly": "weekly",
    "周线": "weekly",
    "12": "monthly",
    "month": "monthly",
    "m": "monthly",
    "monthly": "monthly",
    "月线": "monthly",
    "13": "yearly",
    "14": "quarterly",
    "15": "half_yearly",
}
_GLOBAL_INDEX_IDS = frozenset(
    {"SSE", "CSI300", "CHINEXT", "SP500", "NASDAQ", "DJI", "HSI", "HSCEI", "HSTECH"}
)
_CN_INDEX_PATTERN = re.compile(
    r"^(?:000[0-9]{3}\.SH|93[0-9]{4}\.SH|399[0-9]{3}\.SZ|899[0-9]{3}\.BJ)$"
)
_CN_INDEX_QUOTE_PATTERN = re.compile(r"^(?:000[0-9]{3}\.SH|93[0-9]{4}\.SH|399[0-9]{3}\.SZ)$")


def _single_windcode(value: str | None) -> str | None:
    if value is None:
        return None
    stripped = value.strip()
    if not stripped or "," in stripped or " " in stripped or ";" in stripped or "\n" in stripped:
        raise ValueError("invalid_windcode_single_target_required")
    return stripped


def _normalize_date(value: str | None) -> str | None:
    if value is None:
        return None
    if re.fullmatch(r"[0-9]{8}", value):
        normalized = f"{value[:4]}-{value[4:6]}-{value[6:]}"
    elif re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
        normalized = value
    else:
        raise ValueError("invalid_date_range")
    try:
        if date.fromisoformat(normalized).isoformat() != normalized:
            raise ValueError("invalid_date_range")
    except ValueError as exc:
        raise ValueError("invalid_date_range") from exc
    return normalized


def _normalize_period(value: str | None) -> str:
    if value is None:
        return "daily"
    mapped = _PERIOD_TO_FREQUENCY.get(value.strip().lower()) or _PERIOD_TO_FREQUENCY.get(
        value.strip()
    )
    if mapped is None:
        raise ValueError("invalid_period")
    return mapped


# Declarative macro series routing registry (Phase 2): CN AKShare + US official FRED.
CN_MACRO_SERIES: dict[str, str] = {
    "cn_cpi": "cpi",
    "cn_gdp": "gdp",
    "cn_pmi": "pmi",
    "cn_m2": "m2",
}
US_FRED_MACRO_SERIES: dict[str, str] = {
    "us_dff": "DFF",
    "us_dgs10": "DGS10",
    "us_cpi": "CPIAUCSL",
    "us_unrate": "UNRATE",
}
OFFICIAL_EXTERNAL_MACRO_SERIES: frozenset[str] = frozenset({"us_sofr", "us_tga", "world_cpi"})
OPENBB_FINANCIAL_DATASETS: dict[str, str] = {
    "income_statement": "equity_income",
    "balance_sheet": "equity_balance",
    "cash_flow": "equity_cash",
    "ratios": "equity_ratios",
}
_US_STOCK_ASSET = re.compile(r"^([A-Z][A-Z0-9.\-]{0,15})\.US$")
_HK_STOCK_ASSET = re.compile(r"^0*([0-9]{1,5})\.HK$", re.IGNORECASE)


def hk_stock_symbol(value: str) -> str | None:
    """Recognize canonical Hong Kong equity symbols (e.g. 00700.HK)."""
    match = _HK_STOCK_ASSET.fullmatch(value.strip()) if isinstance(value, str) else None
    if match is None:
        return None
    return f"{match.group(1).zfill(5)}.HK"


def us_stock_symbol(value: str) -> str | None:
    """Return bare US ticker when asset uses explicit ``.US`` suffix, else None."""
    if not isinstance(value, str):
        return None
    match = _US_STOCK_ASSET.fullmatch(value)
    return match.group(1) if match else None


def stock_identity(value):
    try:
        if cn_stock_identity(value) != value:
            raise ValueError("invalid_asset")
    except ProviderError:
        raise ValueError("invalid_asset") from None


class TaskArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    request_id: str = Field(pattern=r"^[A-Za-z0-9_.:-]{1,64}$")


class SearchPoolTool(TaskArguments):
    question: str | None = Field(default=None, max_length=500)
    lang: Literal["中文", "English"] = "中文"
    version: str | None = Field(default=None, max_length=64)
    exchange: Literal["ALL", "SH", "SZ", "BJ"] | None = None
    board: Literal["all", "main", "chinext", "star", "bse"] | None = None
    query: str | None = Field(default=None, max_length=128)
    limit: int | None = Field(default=None, ge=1, le=500)

    @model_validator(mode="after")
    def require_question_or_filter(self):
        has_question = isinstance(self.question, str) and bool(self.question.strip())
        has_filter = (
            (isinstance(self.query, str) and bool(self.query.strip()))
            or self.exchange is not None
            or self.board is not None
        )
        if not has_question and not has_filter:
            raise ValueError("question_or_filter_required")
        return self


class StockPriceIndicators(TaskArguments):
    windcode: str | None = Field(default=None, max_length=64)
    indexes: str | list[str] | None = None
    assets: list[str] | None = Field(default=None, min_length=1, max_length=20)
    fields: list[str] | None = None
    refresh: bool = False

    @model_validator(mode="after")
    def require_target_and_indicators(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        has_wind = bool(self.windcode and self.indexes)
        has_assets = bool(self.assets)
        if not (has_wind or has_assets):
            raise ValueError("price_indicators_target_required")
        return self


class PriceIndicators(TaskArguments):
    windcode: str | None = Field(default=None, max_length=64)
    indexes: str | list[str] | None = None
    assets: list[str] | None = Field(default=None, min_length=1, max_length=20)
    index_set: Literal["core-v1", "terminal-v2", "global-v1"] | None = None
    fields: list[str] | None = None
    refresh: bool = False

    @model_validator(mode="after")
    def require_target_and_indicators(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        has_wind = bool(self.windcode and self.indexes)
        has_assets = bool(self.assets)
        has_set = self.index_set is not None
        if not (has_wind or has_assets or has_set):
            raise ValueError("price_indicators_target_required")
        return self


class DomainNLOrStructured(TaskArguments):
    question: str | None = Field(default=None, max_length=500)
    lang: Literal["中文", "English"] = "中文"
    windcode: str | None = Field(default=None, max_length=64)
    asset: str | None = Field(default=None, max_length=64)
    code: str | None = Field(default=None, max_length=64)
    dataset: str | None = Field(default=None, max_length=64)
    start_date: str | None = None
    end_date: str | None = None
    periods: list[str] | None = None
    statements: list[str] | None = None

    @model_validator(mode="after")
    def require_question_or_target(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        has_q = isinstance(self.question, str) and bool(self.question.strip())
        has_target = any(
            isinstance(v, str) and bool(v.strip())
            for v in (self.windcode, self.asset, self.code, self.dataset)
        )
        if not has_q and not has_target:
            raise ValueError("question_or_target_required")
        if self.start_date is not None:
            _normalize_date(self.start_date)
        if self.end_date is not None:
            _normalize_date(self.end_date)
        return self


class IndexStructuredOrNL(DomainNLOrStructured):
    kind: Literal["industry", "concept"] | None = None
    period: Literal["today", "5d", "10d"] | None = None
    board_id: str | None = Field(default=None, pattern=r"^BK[0-9]{4,6}$")

    @model_validator(mode="after")
    def require_question_or_target(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        has_q = isinstance(self.question, str) and bool(self.question.strip())
        has_target = any(
            isinstance(v, str) and bool(v.strip())
            for v in (self.windcode, self.asset, self.code, self.dataset, self.kind, self.board_id)
        )
        if not has_q and not has_target:
            raise ValueError("question_or_target_required")
        return self


class StockKline(TaskArguments):
    asset: str | None = None
    windcode: str | None = None
    view: Literal["history", "sina_recent", "tencent_qfq_recent"] = Field(
        default="history",
        description="history=标准日期区间日线；sina_recent=新浪近端原生样本；tencent_qfq_recent=腾讯近端前复权原生样本。",
    )
    start_date: str | None = Field(default=None, description="history 必填，YYYY-MM-DD。")
    begin_date: str | None = Field(
        default=None, description="Wind 规范起始日，yyyyMMdd 或 YYYY-MM-DD。"
    )
    end_date: str | None = Field(default=None, description="history 必填，YYYY-MM-DD。")
    frequency: Literal["daily"] = "daily"
    period: str | None = Field(default=None, description="Wind 周期代码，如 1/3/5/6/7/10/11/12。")
    adjustment: Literal["none", "qfq", "hfq"] = Field(
        default="none", description="仅 history 使用：none 不复权 / qfq 前复权 / hfq 后复权。"
    )
    aftime: Literal["0", "1"] | None = None
    issusp: Literal["0", "1"] | None = None
    afdate: str | None = None
    count: int | None = Field(default=None, ge=-999, le=999, description="近端样本或Wind条数限制。")

    @model_validator(mode="after")
    def validate_kline_target(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        if not self.asset and not self.windcode:
            raise ValueError("asset_or_windcode_required")
        return self


class StockQuote(TaskArguments):
    assets: list[str] | None = Field(
        default=None, min_length=1, max_length=20, description="sina_source 恰好传一只沪深股票。"
    )
    windcode: str | None = None
    begin: str | None = None
    end: str | None = None
    exchange: Literal["ALL", "SH", "SZ", "BJ"] | None = None
    board: Literal["all", "main", "chinext", "star", "bse"] | None = None
    page: int | None = Field(default=None, ge=1, le=9999)
    fields: list[
        Literal["price", "change_pct", "volume", "turnover", "pe_ttm", "pb", "total_shares"]
    ] = Field(default_factory=lambda: ["price"], description="仅 snapshot 可传，默认仅 price。")
    view: Literal["snapshot", "sina_source"] = Field(
        default="snapshot",
        description="snapshot=标准字段，默认仅价格；sina_source=单股新浪原生文本，不接收 fields。",
    )

    @model_validator(mode="after")
    def validate_quote_target(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        has_pool = self.exchange is not None or self.board is not None or self.page is not None
        if not self.assets and not self.windcode and not has_pool:
            raise ValueError("quote_target_required")
        return self


class StockFinancials(TaskArguments):
    asset: str
    dataset: Literal[
        "summary",
        "income_statement",
        "balance_sheet",
        "profitability",
        "cash_flow",
        "ratios",
        "financial_highlights",
    ] = Field(description="financial_highlights 是东财沪深 A 股主要指标的原生分页。")
    periods: list[str] | int | None = Field(default=None, description="financial_highlights 禁传。")
    period: Literal["annual", "quarter"] = Field(
        default="annual", description="financial_highlights 禁传；美股默认 annual。"
    )
    page: int | None = Field(
        default=None, ge=1, le=9999, description="仅 financial_highlights 可传，默认 1。"
    )


class StockMarketSnapshot(TaskArguments):
    page: int = Field(default=1, ge=1, le=9999)


class StockLimitUpPool(TaskArguments):
    date: str = Field(description="交易日，格式 YYYY-MM-DD。")


class StockAssetPage(TaskArguments):
    asset: str
    page: int = Field(default=1, ge=1, le=9999)


class StockCompanyProfile(TaskArguments):
    asset: str
    dataset: Literal["profile", "operations"]


class StockEquityHolders(TaskArguments):
    asset: str | None = None
    windcode: str | None = None
    code: str | None = None
    dataset: (
        Literal[
            "latest_count",
            "count_history",
            "latest_top10_summary",
            "latest_top10_details",
            "historical_top10_free_float",
        ]
        | None
    ) = None
    page: int | None = Field(default=None, ge=1, le=9999)
    question: str | None = Field(default=None, max_length=500)
    lang: Literal["中文", "English"] = "中文"

    @model_validator(mode="after")
    def require_question_or_structured(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        has_q = isinstance(self.question, str) and bool(self.question.strip())
        has_structured = bool((self.asset or self.windcode or self.code) and self.dataset)
        if not has_q and not has_structured:
            raise ValueError("question_or_structured_holders_required")
        return self


class StockActivityWindow(TaskArguments):
    asset: str
    start_date: str
    end_date: str


class StockDisclosure(TaskArguments):
    dataset: Literal["list", "body"]
    asset: str | None = None
    page: int | None = Field(default=None, ge=1, le=9999)
    article_id: str | None = Field(default=None, pattern=r"^[A-Z]{1,4}[0-9]{8,30}$")


class FundDetail(TaskArguments):
    code: str = Field(pattern=r"^[0-9]{6}$")
    dataset: Literal["nav", "profile", "distributions", "holdings"]
    start_date: str | None = None
    end_date: str | None = None
    year: int | None = Field(default=None, ge=1990)
    limit: int = Field(default=30, ge=1, le=100)


class FundKline(TaskArguments):
    windcode: str | None = None
    code: str | None = Field(default=None, pattern=r"^[0-9]{6}$")
    begin_date: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    period: str | None = None
    count: int | None = Field(default=None, ge=-999, le=999)
    aftime: Literal["0", "1"] | None = None
    issusp: Literal["0", "1"] | None = None
    afdate: str | None = None

    @model_validator(mode="after")
    def validate_fund_kline(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        if not self.windcode and not self.code:
            raise ValueError("fund_code_or_windcode_required")
        return self


class FundQuote(TaskArguments):
    windcode: str | None = None
    code: str | None = Field(default=None, pattern=r"^[0-9]{6}$")
    begin: str | None = None
    end: str | None = None

    @model_validator(mode="after")
    def validate_fund_quote(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        if not self.windcode and not self.code:
            raise ValueError("fund_code_or_windcode_required")
        return self


class IndexQuote(TaskArguments):
    index: str | None = Field(
        default=None,
        description=(
            "沪深指数（000/93开头的.SH、399开头的.SZ）或全球指数代码（如 SSE / SP500 / HSI / HSTECH）；"
            "只取最新快照，传 begin/end 时取沪深分时。"
        ),
    )
    windcode: str | None = None
    begin: str | None = None
    end: str | None = None

    @model_validator(mode="after")
    def validate_index_quote(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        if not self.index and not self.windcode:
            raise ValueError("index_or_windcode_required")
        if (
            self.index is not None
            and not _CN_INDEX_QUOTE_PATTERN.fullmatch(self.index)
            and self.index not in _GLOBAL_INDEX_IDS
        ):
            raise ValueError("invalid_index_identity")
        if (
            self.windcode is not None
            and not _CN_INDEX_QUOTE_PATTERN.fullmatch(self.windcode)
            and self.windcode not in _GLOBAL_INDEX_IDS
        ):
            raise ValueError("invalid_index_identity")
        if (self.index in _GLOBAL_INDEX_IDS or self.windcode in _GLOBAL_INDEX_IDS) and (
            self.begin is not None or self.end is not None
        ):
            raise ValueError("global_index_intraday_unsupported")
        return self


class IndexKline(TaskArguments):
    index: str | None = Field(
        default=None,
        description="沪深指数或全球指数代码，如 000300.SH / SP500 / HSI。",
    )
    windcode: str | None = None
    start_date: str | None = None
    begin_date: str | None = None
    end_date: str | None = None
    period: str | None = None
    count: int | None = Field(default=None, ge=-999, le=999)
    aftime: Literal["0", "1"] | None = None
    issusp: Literal["0", "1"] | None = None
    afdate: str | None = None
    frequency: Literal["daily"] = "daily"
    adjustment: Literal["none"] = "none"

    @model_validator(mode="after")
    def validate_index_kline(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        target = self.index or self.windcode
        if not target:
            raise ValueError("index_or_windcode_required")
        if (
            self.index is not None
            and not _CN_INDEX_PATTERN.fullmatch(self.index)
            and self.index not in _GLOBAL_INDEX_IDS
        ):
            raise ValueError("invalid_index_identity")
        return self


class EconomicSeries(TaskArguments):
    series: Literal[
        "cn_cpi",
        "cn_gdp",
        "cn_pmi",
        "cn_m2",
        "us_dff",
        "us_dgs10",
        "us_cpi",
        "us_unrate",
        "us_sofr",
        "us_tga",
        "world_cpi",
    ] = Field(
        description=(
            "中国宏观（CPI当月同比NATIONAL_SAME/GDP累计同比SUM_SAME/制造业PMI MAKE_INDEX/"
            "M2同比BASIC_CURRENCY_SAME）、美国官方FRED（us_dff/us_dgs10/us_cpi/us_unrate）、"
            "纽约联储SOFR（us_sofr）、美国财政部TGA（us_tga）或世界银行全球CPI（world_cpi）；"
            "返回原生列及字段字典。"
        )
    )
    start_date: str
    end_date: str


class EconomicData(TaskArguments):
    metricIdsStr: str | None = Field(default=None, max_length=500)
    beginDate: str | None = None
    endDate: str | None = None
    freq: str | None = Field(default=None, max_length=16)
    magnitude: str | None = Field(default=None, max_length=16)
    currency: str | None = Field(default=None, max_length=16)
    series: str | None = Field(default=None, max_length=64)
    start_date: str | None = None
    end_date: str | None = None
    source: str | None = Field(default=None, pattern=r"^[a-z0-9_]{1,64}$")
    dataset: str | None = Field(default=None, max_length=128)
    arguments_json: str | dict | None = Field(default=None, max_length=16384)

    @model_validator(mode="after")
    def require_economic_target(self):
        has_edb = isinstance(self.metricIdsStr, str) and bool(self.metricIdsStr.strip())
        has_series = bool(self.series and self.start_date and self.end_date)
        has_ext = bool(self.source and self.dataset)
        if not (has_edb or has_series or has_ext):
            raise ValueError("economic_data_target_required")
        if self.beginDate is not None:
            _normalize_date(self.beginDate)
        if self.endDate is not None:
            _normalize_date(self.endDate)
        if self.start_date is not None:
            _normalize_date(self.start_date)
        if self.end_date is not None:
            _normalize_date(self.end_date)
        return self


class FinancialNews(TaskArguments):
    query: str | None = Field(default=None, max_length=256)
    top_k: int | None = Field(default=None, ge=1, le=100)
    limit: int = Field(
        default=30,
        ge=1,
        le=100,
        description="返回最近电报或财经新闻条数（1–100）；可选关键词筛选。",
    )


class CompanyAnnouncements(TaskArguments):
    query: str | None = Field(default=None, max_length=256)
    top_k: int | None = Field(default=None, ge=1, le=100)
    asset: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    offset: int = Field(default=0, ge=0)

    @model_validator(mode="after")
    def require_query_or_asset(self):
        has_q = isinstance(self.query, str) and bool(self.query.strip())
        if not has_q and not self.asset:
            raise ValueError("query_or_asset_required")
        return self


class IntelFeed(TaskArguments):
    feed: Literal[
        "overview",
        "story_focus",
        "breakfast_focus",
        "event_detail",
        "reports",
        "report_detail",
        "radar",
        "wsc",
        "social",
        "news",
        "announcements",
    ]
    impact: Literal["all", "medium_high", "high"] = "medium_high"
    limit: int = Field(default=20, ge=1, le=50)
    offset: int = Field(default=0, ge=0, le=100000)
    cursor: str | None = Field(default=None, max_length=256)
    code: str | None = Field(default=None, pattern=r"^[0-9]{6}$")
    event_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,160}$")
    report_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,160}$")


class FinancialData(TaskArguments):
    question: str | None = Field(default=None, max_length=500)
    lang: Literal["CNS", "ENS", "中文", "English"] = "中文"
    database: str | None = Field(default=None, min_length=1, max_length=128)
    table: str | None = Field(default=None, min_length=1, max_length=128)
    columns: list[str] | None = Field(default=None, min_length=1, max_length=200)
    filters: list[TableFilter] | None = Field(default=None, max_length=20)
    order_by: list[TableOrder] | None = Field(default=None, max_length=5)
    offset: int = Field(default=0, ge=0, le=100000)
    limit: int = Field(default=100, ge=1, le=5000)
    source: Literal["ext_finance_mcp", "ext_daole", "ext_gjresearch"] | None = None
    dataset: str | None = Field(default=None, max_length=128)
    arguments_json: str | dict | None = Field(default=None, max_length=16384)

    @model_validator(mode="after")
    def require_valid_analytics_target(self):
        has_q = isinstance(self.question, str) and bool(self.question.strip())
        has_db = bool(self.database)
        has_ext = bool(self.source and self.dataset)
        if not (has_q or has_db or has_ext):
            raise ValueError("analytics_target_required")
        if self.table and not self.database:
            raise ValueError("database_required_for_table")
        if self.columns and (not self.database or not self.table):
            raise ValueError("database_and_table_required_for_columns")
        return self


class StockDocuments(TaskArguments):
    asset: str = Field(description="带 .SH 或 .SZ 后缀的沪深 A 股代码")
    start_date: str
    end_date: str
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=10, ge=1, le=50)


class StockNews(TaskArguments):
    asset: str = Field(description="带 .SH 或 .SZ 后缀的沪深 A 股代码")
    limit: int = Field(default=10, ge=1, le=50)


class ResearchReportRead(TaskArguments):
    report_id: str = Field(min_length=1, max_length=160, description="研报唯一编号")
    report_source: Literal["domestic", "foreign"] = Field(
        default="domestic", description="国内研报 domestic（支持全文）或外资研报 foreign（摘要）"
    )


class SearchDerivatives(TaskArguments):
    asset_type: Literal["futures", "options", "all"] = "all"
    underlying: str | None = Field(default=None, max_length=64)
    exchange: str | None = Field(default=None, max_length=32)
    limit: int = Field(default=100, ge=1, le=500)


class FuturesKline(TaskArguments):
    asset: str = Field(min_length=1, max_length=64, description="期货合约代码或主力代码")
    start_date: str | None = None
    end_date: str | None = None
    limit: int = Field(default=200, ge=1, le=500)


class FuturesPositions(TaskArguments):
    asset: str = Field(min_length=1, max_length=64, description="期货合约代码")
    start_date: str | None = None
    end_date: str | None = None
    limit: int = Field(default=200, ge=1, le=500)


class OptionChain(TaskArguments):
    underlying: str | None = Field(default=None, max_length=64, description="期权标的或合约代码")
    trade_date: str | None = Field(default=None, description="交易日 YYYY-MM-DD")
    dataset: Literal["option_chain", "option_iv"] = "option_chain"
    limit: int = Field(default=200, ge=1, le=500)


class CommoditySpot(TaskArguments):
    asset: str | None = Field(default=None, max_length=64, description="大宗商品或黄金现货代码")
    start_date: str | None = None
    end_date: str | None = None
    limit: int = Field(default=200, ge=1, le=500)


class EarningsTranscript(TaskArguments):
    asset: str = Field(
        min_length=1, max_length=32, description="美股或港股代码（如 AAPL.US / 00700.HK）"
    )
    limit: int = Field(default=10, ge=1, le=50)


class CommodityFundamentals(TaskArguments):
    dataset: Literal["worldbank_pink_sheet", "cftc_disaggregated"] = "worldbank_pink_sheet"
    commodity: str | None = Field(default=None, max_length=64, description="商品名称或代码")
    indicator: str | None = Field(default=None, max_length=64, description="官方指标编号")
    limit: int = Field(default=100, ge=1, le=500)


class IndustryChainMetrics(TaskArguments):
    metric: str = Field(
        default="semi_ip",
        min_length=2,
        max_length=40,
        description="供应链指标键（如 semi_ip/computer_ip/elec_orders/semi_ppi/data_center_const 或 FRED 序列号）",
    )
    start_date: str | None = None
    end_date: str | None = None
    limit: int = Field(default=200, ge=1, le=500)


class PredictionMarketOdds(TaskArguments):
    dataset: Literal["markets", "events"] = "markets"
    category: str | None = Field(
        default=None, max_length=64, description="主题或标签（如 macro/fed/earnings）"
    )
    query: str | None = Field(default=None, max_length=120)
    limit: int = Field(default=50, ge=1, le=200)


class GlobalFundFlows(TaskArguments):
    dataset: Literal["weekly_flows"] = "weekly_flows"
    limit: int = Field(default=50, ge=1, le=200)


class EconomicCalendar(TaskArguments):
    start_date: str | None = None
    end_date: str | None = None
    scope: Literal["forexfactory", "official_schedule", "trading_economics"] = "forexfactory"
    source_id: Literal["fed_fomc", "bls_cpi", "bls_jobs"] | None = None

    @model_validator(mode="after")
    def validate_calendar_scope(self):
        if self.scope == "forexfactory":
            if not self.start_date or not self.end_date:
                raise ValueError("calendar_dates_required")
        elif self.scope == "official_schedule" and self.source_id is None:
            raise ValueError("official_schedule_source_id_required")
        return self


class SearchAssets(TaskArguments):
    query: str = Field(min_length=1, max_length=128)
    asset_type: Literal["stock"] = "stock"
    market: Literal["CN"] = "CN"


class TradingCalendar(TaskArguments):
    market: Literal["CN"] = "CN"
    start_date: str
    end_date: str


@dataclass(frozen=True)
class TaskContract:
    """A registered business tool; the catalog domain is derived from ``domains.py``."""

    name: str
    capability: str
    schema: type[TaskArguments]
    description: str
    legacy_domain: str

    @property
    def domain(self) -> str:
        return domain_of(self.name)

    def __iter__(self):
        # Preserve the historical 4-tuple values, including the legacy "shared"
        # catalog prefix, for the existing registration and unpacking callers.
        # ``for name, (domain, _, schema, description) in TASKS.items()``.
        yield self.legacy_domain
        yield self.capability
        yield self.schema
        yield self.description

    def __getitem__(self, index):
        return tuple(self)[index]

    def __len__(self):
        return 4


def _contract(name: str, capability: str, schema: type[TaskArguments], description: str):
    return TaskContract(
        name=name,
        capability=capability,
        schema=schema,
        description=description,
        legacy_domain=(
            "shared" if name in {"search_assets", "get_trading_calendar"} else domain_of(name)
        ),
    )


TASKS = {
    name: _contract(name, capability, schema, description)
    for name, capability, schema, description in (
        # stock_data (19 tools)
        (
            "search_stocks",
            "search_assets",
            SearchPoolTool,
            "按自然语言条件或交易所/板块筛选沪深京股票池，或按关键字检索匹配标的。",
        ),
        (
            "get_stock_price_indicators",
            "market_snapshot",
            StockPriceIndicators,
            "获取指定股票的截面行情与估值指标（支持 windcode+indexes 或 assets+fields）。",
        ),
        (
            "get_stock_kline",
            "market_bars",
            StockKline,
            "默认 history 取沪深（支持 none 不复权 / qfq 前复权 / hfq 后复权）或美股日 K，必填起止日期（支持 start_date/begin_date）；sina_recent 取新浪原生近端日线；tencent_qfq_recent 取腾讯原生近端前复权日线。",
        ),
        (
            "get_stock_quote",
            "market_snapshot",
            StockQuote,
            "默认 snapshot 取最多 20 只沪深 A 股标准行情或按交易所/板块分页快照；传 begin/end 取分钟线（market_intraday）；sina_source 取单股新浪原生报价文本。",
        ),
        (
            "get_stock_basicinfo",
            "company_profile",
            DomainNLOrStructured,
            "获取股票基本档案、上市板块与东财 F10 概况，支持结构化代码或自然语言提问（未配置供应商时显式不可用）。",
        ),
        (
            "get_stock_fundamentals",
            "financials",
            DomainNLOrStructured,
            "获取股票多期财务基本面与业绩指标，支持结构化参数或自然语言提问。",
        ),
        (
            "get_stock_equity_holders",
            "market_activity",
            StockEquityHolders,
            "获取股东户数、最新前十名股东或历史前十大流通股东；支持自然语言提问。",
        ),
        (
            "get_stock_events",
            "market_activity",
            DomainNLOrStructured,
            "获取停复牌、分红送转等股票事件数据（需已配置对应供应商）。",
        ),
        (
            "get_stock_technicals",
            "market_activity",
            DomainNLOrStructured,
            "默认取近 60 个日历日内个股资金流向（dataset='fund_flow'，必填 start_date/end_date）；技术指标（如 MACD/RSI/BOLL）尚待接入；也可传 question 走已配置的金融 MCP 问答。",
        ),
        (
            "get_risk_metrics",
            "risk_metrics",
            DomainNLOrStructured,
            "获取股票波动率、回撤、Beta 等风险度量（需已配置供应商或风险适配器）。",
        ),
        (
            "get_stock_financials",
            "financials",
            StockFinancials,
            "获取 A 股或美股财务数据。financial_highlights 通过 external_data 取东财沪深 A 股主要指标原生分页，接受 page，禁传 period 或 periods。",
        ),
        (
            "get_stock_market_snapshot",
            "external_data",
            StockMarketSnapshot,
            "分页获取新浪沪深 A 股全市场行情快照的原生字段。",
        ),
        (
            "get_stock_limit_up_pool",
            "external_data",
            StockLimitUpPool,
            "获取指定交易日的东财沪深 A 股涨停池。",
        ),
        (
            "get_stock_billboard",
            "external_data",
            StockAssetPage,
            "按证券分页获取东财个股龙虎榜的上榜日期、原因和交易金额。",
        ),
        (
            "get_stock_company_profile",
            "company_profile",
            StockCompanyProfile,
            "获取东财 F10 公司概况或东财归纳的经营要点。",
        ),
        (
            "get_stock_fund_flow",
            "market_activity",
            StockActivityWindow,
            "获取沪深个股资金流；起止相差少于 60 天。",
        ),
        (
            "get_stock_margin_trading",
            "market_activity",
            StockActivityWindow,
            "获取沪深个股融资融券；起止相差少于 60 天。",
        ),
        (
            "search_assets",
            "search_assets",
            SearchAssets,
            "按名称或代码查A股身份；当前不支持基金或指数身份检索，不是条件选股。",
        ),
        (
            "get_trading_calendar",
            "trading_calendar",
            TradingCalendar,
            "查询权威已发布的开市与休市日期，未知日历不能推断。",
        ),
        # fund_data (11 tools)
        (
            "search_funds",
            "fund_data",
            SearchPoolTool,
            "按条件或自然语言筛选基金池（需已配置对应基金供应商）。",
        ),
        (
            "get_fund_price_indicators",
            "fund_data",
            PriceIndicators,
            "获取基金净值/二级市场行情截面指标（需已配置对应基金供应商）。",
        ),
        (
            "get_fund_kline",
            "fund_data",
            FundKline,
            "获取基金日线或历史净值走势；支持 6 位基金代码或 windcode。",
        ),
        (
            "get_fund_quote",
            "fund_data",
            FundQuote,
            "获取基金最新估值、净值快照或场内分钟行情。",
        ),
        (
            "get_fund_info",
            "fund_data",
            DomainNLOrStructured,
            "获取基金基本档案、管理人/托管人与费率结构。",
        ),
        (
            "get_fund_financials",
            "fund_data",
            DomainNLOrStructured,
            "获取基金单位净值、累计净值与分红拆分记录。",
        ),
        (
            "get_fund_holdings",
            "fund_data",
            DomainNLOrStructured,
            "获取基金定期披露的重仓股票与持仓明细。",
        ),
        (
            "get_fund_performance",
            "fund_data",
            DomainNLOrStructured,
            "获取基金阶段收益、业绩排名与风控表现（需已配置供应商）。",
        ),
        (
            "get_fund_holders",
            "fund_data",
            DomainNLOrStructured,
            "获取基金持有人户数与份额结构（需已配置供应商）。",
        ),
        (
            "get_fund_company_info",
            "fund_data",
            DomainNLOrStructured,
            "获取基金管理公司档案与管理规模信息（需已配置供应商）。",
        ),
        (
            "get_fund_detail",
            "fund_data",
            FundDetail,
            "获取基金净值、档案、分红或已披露持仓。",
        ),
        # index_data (7 tools)
        (
            "get_index_price_indicators",
            "index_data",
            PriceIndicators,
            "获取 core-v1/terminal-v2/global-v1 指数集合快照或指定指数行情指标。",
        ),
        (
            "get_index_kline",
            "market_bars",
            IndexKline,
            "获取单个沪深指数或全球指数不复权历史日 K 线；最新点位走 get_index_quote。",
        ),
        (
            "get_index_quote",
            "index_data",
            IndexQuote,
            "获取单个沪深指数或全球指数最新可得快照；传 begin/end 时取沪深指数分钟线。",
        ),
        (
            "get_index_basicinfo",
            "index_data",
            IndexStructuredOrNL,
            "获取指数基本档案或东财行业/概念板块列表及板块成分股（board_id）。",
        ),
        (
            "get_index_fundamentals",
            "index_data",
            IndexStructuredOrNL,
            "获取指数基本面与估值指标（需已配置供应商）。",
        ),
        (
            "get_index_technicals",
            "index_data",
            IndexStructuredOrNL,
            "获取东财行业/概念板块资金流向及指数技术指标。",
        ),
        (
            "get_industry_classification_snapshot",
            "external_data",
            TaskArguments,
            "读取采用新浪分类的沪深行业分组原生列表。",
        ),
        # bond_data (4 tools)
        (
            "get_bond_basicinfo",
            "bond_data",
            DomainNLOrStructured,
            "获取债券基本档案（需已配置债券供应商，未配置时显式不可用）。",
        ),
        (
            "get_bond_issuer_info",
            "bond_data",
            DomainNLOrStructured,
            "获取发债主体基本资料（需已配置债券供应商，未配置时显式不可用）。",
        ),
        (
            "get_bond_market_data",
            "bond_data",
            DomainNLOrStructured,
            "获取债券行情与估值数据（需已配置债券供应商，未配置时显式不可用）。",
        ),
        (
            "get_bond_financial_data",
            "bond_data",
            DomainNLOrStructured,
            "获取发债主体财务数据（需已配置债券供应商，未配置时显式不可用）。",
        ),
        # financial_docs (7 tools)
        (
            "get_company_announcements",
            "external_data",
            CompanyAnnouncements,
            "按关键词、股票代码或日期范围检索上市公司公告。",
        ),
        (
            "get_financial_news",
            "search_news",
            FinancialNews,
            "获取最近 1–100 条财经电报快讯快照，附原始链接与发布时间；支持可选关键词本地筛选与 top_k。",
        ),
        (
            "get_stock_disclosure",
            "external_data",
            StockDisclosure,
            "按沪深 A 股代码分页读取东财公告列表，或按列表中的公告编号读取正文首页 HTML。",
        ),
        (
            "search_announcements",
            "external_data",
            StockDocuments,
            "按沪深 A 股与北京时间发布日查询岗底斯公告列表，范围最多31天，含公告日与发布方。",
        ),
        (
            "get_stock_news",
            "external_data",
            StockNews,
            "按沪深 A 股代码读取 Golddata 当前关联资讯快照，可能包含提及该股票的行业或市场报道。",
        ),
        (
            "search_research_reports",
            "external_data",
            StockDocuments,
            "按沪深 A 股与北京时间发布日查询岗底斯内资研报，范围最多31天，含机构及来源摘要。",
        ),
        (
            "read_research_report",
            "search_research",
            ResearchReportRead,
            "按研报编号读取国内研报全文 Markdown 或外资研报长摘要（通过 GJ-Research MCP）。",
        ),
        (
            "get_earnings_transcript",
            "search_research",
            EarningsTranscript,
            "免密钥检索美股或港股上市公司业绩电话会纪要公开内容。",
        ),
        (
            "get_intel_feed",
            "external_data",
            IntelFeed,
            "读取 Golddata 情报雷达、精选事件、报告、雷达及财经快讯流。",
        ),
        # economic_data (3 tools)
        (
            "get_economic_data",
            "factor_macro",
            EconomicData,
            "获取标准中美/全球宏观序列、官方外部宏观数据集或已配置因子/宏观指标。",
        ),
        (
            "get_economic_series",
            "factor_macro",
            EconomicSeries,
            "获取中国 CPI/GDP/PMI/M2，美国 FRED/NYFed SOFR/财政部 TGA 或世界银行全球 CPI 序列；必填起止日期。",
        ),
        (
            "get_economic_calendar",
            "external_data",
            EconomicCalendar,
            "筛选 Forex Factory 跨市场经济事件或美联储 FOMC / 美国 BLS 官方发布日程。",
        ),
        # analytics_data (1 tool)
        (
            "get_financial_data",
            "table_query",
            FinancialData,
            "受严格参数校验约束的只读单表/库表结构查询、自然语言结构化取数或外部已配置分析数据。",
        ),
        # derivatives_data (5 tools)
        (
            "search_derivatives",
            "derivatives_data",
            SearchDerivatives,
            "搜索期货与期权合约、主力映射、到期日及行权价信息。",
        ),
        (
            "get_futures_kline",
            "derivatives_data",
            FuturesKline,
            "获取股指、国债或商品期货日线行情与结算价。",
        ),
        (
            "get_futures_positions",
            "derivatives_data",
            FuturesPositions,
            "获取期货持仓、会员龙虎榜、仓单及基差数据。",
        ),
        (
            "get_option_chain",
            "derivatives_data",
            OptionChain,
            "获取期权日行情、隐含波动率（IV）、希腊字母与 PCR 数据。",
        ),
        (
            "get_commodity_spot",
            "derivatives_data",
            CommoditySpot,
            "获取大宗商品与黄金现货价格行情数据。",
        ),
        (
            "get_commodity_fundamentals",
            "derivatives_data",
            CommodityFundamentals,
            "免密钥获取全球大宗商品官方价格指标、CFTC 持仓与供需库存数据。",
        ),
        # industry_alt_data (3 tools)
        (
            "get_industry_chain_metrics",
            "industry_alt_data",
            IndustryChainMetrics,
            "免密钥获取 AI 与半导体七层供应链及行业景气度中观指标。",
        ),
        (
            "get_prediction_market_odds",
            "industry_alt_data",
            PredictionMarketOdds,
            "免密钥获取 Polymarket 预测市场事件概率与隐含预期。",
        ),
        (
            "get_global_fund_flows",
            "industry_alt_data",
            GlobalFundFlows,
            "免密钥获取美国 ICI 共同基金与 ETF 资金流公开统计。",
        ),
    )
}

TASK_TOOL_ARGUMENTS = {name: frozenset(task.schema.model_fields) for name, task in TASKS.items()}
validate_domains(tuple(TASKS))


_STOCK_SAMPLE_ROUTES = {
    "market_page": ("ext_sina", "cn-stock-market-page", {"page"}, set()),
    "daily_sample": ("ext_sina", "cn-stock-daily-sample", {"asset", "count"}, {"asset"}),
    "tencent_daily": ("ext_tencent", "cn-stock-qfq-daily", {"asset"}, {"asset"}),
    "sina_quote": ("ext_sina", "cn-stock-quote", {"asset"}, {"asset"}),
    "limit_up": ("ext_eastmoney", "stock-limit-up-pool", {"date"}, {"date"}),
}
_STOCK_RESEARCH_DATASETS = {
    "financial_highlights": "stock-financial-highlights",
    "billboard": "stock-billboard",
    "free_float_holders": "stock-free-float-holders",
    "profile": "stock-company-profile",
    "operations": "stock-company-operations",
}

_BADGE_LABELS: dict[AvailabilityStatus, str] = {
    "available": "公开可用",
    "credential_required": "需配置凭据",
    "qa_only": "仅问答（需金融 MCP）",
    "planned": "规划待接入",
}

_DIRECT_EXTERNAL_TOOL_SOURCES: dict[str, tuple[str, ...]] = {
    "get_stock_market_snapshot": (_STOCK_SAMPLE_ROUTES["market_page"][0],),
    "get_stock_limit_up_pool": (_STOCK_SAMPLE_ROUTES["limit_up"][0],),
    "get_stock_billboard": ("ext_eastmoney",),
    "get_stock_company_profile": ("ext_eastmoney",),
    "get_industry_classification_snapshot": ("ext_sina",),
    "get_stock_disclosure": ("ext_eastmoney",),
    "get_stock_news": ("ext_golddata",),
    "get_intel_feed": ("ext_golddata_intel",),
    "get_economic_calendar": ("ext_forexfactory", "ext_official_schedule", "ext_trading_economics"),
    "get_company_announcements": ("ext_finance_mcp",),
    "search_announcements": ("ext_finance_mcp",),
    "search_research_reports": ("ext_finance_mcp", "ext_gjresearch"),
    "read_research_report": ("ext_gjresearch",),
    "get_earnings_transcript": ("ext_earnings_transcripts",),
    "get_commodity_fundamentals": ("ext_global_commodity",),
    "get_industry_chain_metrics": ("ext_tech_industry",),
    "get_prediction_market_odds": ("ext_polymarket",),
    "get_global_fund_flows": ("ext_ici_fund_flows",),
}

_FUND_TOOL_DATASETS: dict[str, frozenset[str]] = {
    "search_funds": frozenset({"search_funds"}),
    "get_fund_price_indicators": frozenset({"price_indicators"}),
    "get_fund_kline": frozenset({"nav", "kline"}),
    "get_fund_quote": frozenset({"nav", "quote"}),
    "get_fund_info": frozenset({"profile"}),
    "get_fund_financials": frozenset({"nav"}),
    "get_fund_holdings": frozenset({"holdings"}),
    "get_fund_performance": frozenset({"performance"}),
    "get_fund_holders": frozenset({"holders"}),
    "get_fund_company_info": frozenset({"company_info"}),
    "get_fund_detail": frozenset({"nav", "profile", "distributions", "holdings"}),
}

_INDEX_TOOL_DATASETS: dict[str, frozenset[str]] = {
    "get_index_price_indicators": frozenset({"price_indicators", "global-v1"}),
    "get_index_quote": frozenset({"quotes", "daily_quotes", "global-v1"}),
    "get_index_basicinfo": frozenset({"boards", "members", "basicinfo"}),
    "get_index_fundamentals": frozenset({"fundamentals"}),
    "get_index_technicals": frozenset({"flows", "technicals"}),
}


def _is_public_offline_source(source: dict) -> bool:
    readiness = source["readiness"]
    return bool(
        readiness["integration_completed"]
        and readiness["allowed"]
        and source["auth_type"] == "none"
        and source["fee"] in {"free", "unknown"}
        and source["id"] != "openbb"
    )


def _tool_implemented_sources(tool_name: str, static_catalog: dict) -> list[str]:
    from .broker import _EASTMONEY_FUND_DATASETS, DIRECT_CAPABILITY_ROUTES

    task = TASKS[tool_name]
    sources_by_id = {source["id"]: source for source in static_catalog["sources"]}

    def active_binding(binding: dict) -> bool:
        sid = binding["source_id"]
        if not binding["implemented"]:
            return False
        if binding["capability_id"] == "external_data":
            return bool(sources_by_id.get(sid, {}).get("readiness", {}).get("allowed"))
        return binding["capability_id"] in DIRECT_CAPABILITY_ROUTES.get(sid, frozenset())

    def capability_sources(capability_id: str, datasets: frozenset[str] | None = None) -> set[str]:
        found: set[str] = set()
        for binding in static_catalog["bindings"]:
            if binding["capability_id"] != capability_id or not active_binding(binding):
                continue
            if datasets is not None and not (datasets & set(binding["datasets"])):
                continue
            found.add(binding["source_id"])
        return found

    if tool_name in _DIRECT_EXTERNAL_TOOL_SOURCES:
        candidates = {
            sid
            for sid in _DIRECT_EXTERNAL_TOOL_SOURCES[tool_name]
            if sources_by_id.get(sid, {}).get("readiness", {}).get("integration_completed")
            and sources_by_id.get(sid, {}).get("readiness", {}).get("allowed")
        }
        return sorted(candidates)

    if tool_name == "search_stocks":
        candidates = capability_sources("search_assets") & {"eastmoney_market"}
        return sorted(candidates)

    if tool_name == "get_stock_kline":
        candidates = (capability_sources("market_bars") - {"global_indices"}) | {
            _STOCK_SAMPLE_ROUTES["daily_sample"][0],
            _STOCK_SAMPLE_ROUTES["tencent_daily"][0],
            "openbb",
        }
        return sorted(candidates)

    if tool_name == "get_stock_quote":
        candidates = (
            capability_sources("market_snapshot")
            | capability_sources("market_intraday")
            | {_STOCK_SAMPLE_ROUTES["sina_quote"][0]}
        )
        return sorted(candidates)

    if tool_name == "get_stock_financials":
        candidates = capability_sources("financials") | {"ext_eastmoney", "openbb"}
        return sorted(candidates)

    if tool_name == "get_stock_equity_holders":
        candidates = capability_sources(
            "market_activity", frozenset({"holder_data", "holder_details"})
        ) | {"ext_eastmoney"}
        return sorted(candidates)

    if tool_name == "get_stock_events":
        return sorted(capability_sources("market_activity", frozenset({"events"})))

    if tool_name in {"get_stock_technicals", "get_stock_fund_flow"}:
        return sorted(capability_sources("market_activity", frozenset({"fund_flow"})))

    if tool_name == "get_stock_margin_trading":
        return sorted(capability_sources("market_activity", frozenset({"margin_trading"})))

    if task.capability == "fund_data":
        tool_datasets = _FUND_TOOL_DATASETS[tool_name]
        candidates: set[str] = set()
        for binding in static_catalog["bindings"]:
            if binding["capability_id"] != "fund_data" or not active_binding(binding):
                continue
            supported = (
                set(_EASTMONEY_FUND_DATASETS)
                if binding["source_id"] == "eastmoney_fund"
                else set(binding["datasets"])
            )
            if tool_datasets & supported:
                candidates.add(binding["source_id"])
        return sorted(candidates)

    if task.capability == "index_data":
        tool_datasets = _INDEX_TOOL_DATASETS[tool_name]
        candidates = capability_sources("index_data", tool_datasets)
        if tool_name == "get_index_quote":
            candidates |= capability_sources("market_intraday")
        return sorted(candidates)

    if tool_name == "get_index_kline":
        return sorted(capability_sources("market_bars"))

    if tool_name in {"get_economic_data", "get_economic_series"}:
        candidates = capability_sources("factor_macro") | {
            "ext_fred",
            "ext_nyfed",
            "ext_treasury",
            "ext_worldbank",
        }
        if tool_name == "get_economic_series":
            candidates.discard("tinysoft")
            candidates.discard("bea_archive")
        return sorted(candidates)

    if tool_name == "get_financial_data":
        candidates = (
            capability_sources("table_query")
            | capability_sources("database_schema")
            | {"ext_finance_mcp", "ext_daole", "ext_gjresearch"}
        )
        return sorted(candidates)

    return sorted(capability_sources(task.capability))


def tool_availability_detail(tool_name: str, *, _catalog: dict | None = None) -> dict:
    """Derive deterministic 4-state availability metadata for one registered tool."""
    if tool_name not in TASKS:
        raise KeyError("unknown_business_tool")
    from .catalog import build_catalog

    static_catalog = _catalog or build_catalog(environ={}, connection_statuses={})
    sources_by_id = {source["id"]: source for source in static_catalog["sources"]}
    implemented_sources = _tool_implemented_sources(tool_name, static_catalog)
    public_sources = [
        sid
        for sid in implemented_sources
        if sid in sources_by_id and _is_public_offline_source(sources_by_id[sid])
    ]
    credential_sources = [sid for sid in implemented_sources if sid not in public_sources]
    supports_qa = "question" in TASKS[tool_name].schema.model_fields
    if public_sources:
        status: AvailabilityStatus = "available"
    elif credential_sources:
        status = "credential_required"
    elif supports_qa:
        status = "qa_only"
    else:
        status = "planned"
    return {
        "status": status,
        "badge_label": _BADGE_LABELS[status],
        "implemented_sources": implemented_sources,
        "public_sources": public_sources,
        "credential_sources": credential_sources,
        "supports_qa": supports_qa,
    }


def tool_availability(tool_name: str) -> AvailabilityStatus:
    """Return the code-derived 4-state availability for one business tool."""
    return tool_availability_detail(tool_name)["status"]


def _schema_document(schema: type[TaskArguments]) -> dict:
    document = schema.model_json_schema()
    document.setdefault("properties", {})
    document["additionalProperties"] = False
    return document


_DSH_ALLOWED_KEYWORDS = frozenset(
    {
        "type",
        "oneOf",
        "properties",
        "required",
        "additionalProperties",
        "items",
        "enum",
        "const",
        "description",
        "title",
        "default",
        "examples",
    }
)
_DSH_ANNOTATION_KEYWORDS = ("description", "title", "default", "examples")
_DSH_ONE_OF_SIBLINGS = frozenset(
    {"properties", "required", "additionalProperties", "items", "enum", "const"}
)


def _normalize_dsh_node(
    node: Any,
    defs: dict[str, Any],
    *,
    seen_refs: frozenset[str] = frozenset(),
) -> Any:
    if not isinstance(node, dict):
        return copy.deepcopy(node)
    resolved = node
    if "$ref" in node:
        ref = node["$ref"]
        if not isinstance(ref, str) or not ref.startswith("#/$defs/") or ref in seen_refs:
            raise ValueError(f"unsupported_dsh_schema_ref:{ref}")
        def_name = ref.removeprefix("#/$defs/")
        if def_name not in defs:
            raise ValueError(f"missing_dsh_schema_def:{def_name}")
        target = copy.deepcopy(defs[def_name])
        siblings = {k: v for k, v in node.items() if k != "$ref"}
        resolved = {**target, **siblings}
        seen_refs = seen_refs | {ref}

    union_branches = resolved.get("anyOf")
    if union_branches is None:
        union_branches = resolved.get("oneOf")
    if isinstance(union_branches, list):
        flattened: list[dict[str, Any]] = []
        for branch in union_branches:
            normalized_branch = _normalize_dsh_node(branch, defs, seen_refs=seen_refs)
            if (
                isinstance(normalized_branch, dict)
                and "oneOf" in normalized_branch
                and "type" not in normalized_branch
                and not (_DSH_ONE_OF_SIBLINGS & normalized_branch.keys())
            ):
                flattened.extend(normalized_branch["oneOf"])
            else:
                flattened.append(normalized_branch)
        out: dict[str, Any] = {"oneOf": flattened}
        for key in _DSH_ANNOTATION_KEYWORDS:
            if key in resolved:
                out[key] = copy.deepcopy(resolved[key])
        return out

    out = {}
    for key, value in resolved.items():
        if key not in _DSH_ALLOWED_KEYWORDS:
            continue
        if key == "properties" and isinstance(value, dict):
            out["properties"] = {
                prop_key: _normalize_dsh_node(prop_schema, defs, seen_refs=seen_refs)
                for prop_key, prop_schema in value.items()
            }
        elif key == "items":
            out["items"] = _normalize_dsh_node(value, defs, seen_refs=seen_refs)
        else:
            out[key] = copy.deepcopy(value)
    if (
        out.get("type") == "object"
        and "required" in out
        and isinstance(out.get("properties"), dict)
    ):
        props = out["properties"]
        out["required"] = [item for item in out["required"] if item in props]
    return out


def dsh_schema_document(schema: type[TaskArguments]) -> dict[str, Any]:
    """Project a TaskArguments model into DSH's pinned JSON Schema subset."""
    raw = _schema_document(schema)
    defs = raw.pop("$defs", {})
    if not isinstance(defs, dict):
        defs = {}
    document = _normalize_dsh_node(raw, defs)
    properties = document.setdefault("properties", {})
    document["additionalProperties"] = False
    document["required"] = [key for key in document.get("required", []) if key != "request_id"]

    business_fields = set(schema.model_fields) - {"request_id"}
    policy_defaults: dict[str, dict[str, Any]] = {
        "allow_fallback": {"type": "boolean"},
        "purpose": {"type": "string", "enum": ["display", "research", "backtest"]},
        "quality": {"type": "string", "enum": ["strict", "allow_stale"]},
        "as_of": {
            "type": "string",
            "description": "正式回测所需的历史可得时点，必须包含时区；不能用实时响应代替",
        },
    }
    for key, spec in policy_defaults.items():
        if key not in business_fields:
            properties[key] = spec
    if "refresh" not in business_fields:
        properties["refresh"] = {"type": "boolean"}
    if "source" in business_fields:
        properties["datahub_source"] = {
            "type": "string",
            "description": "DataHub 目录来源 ID（默认 auto；仅用于路由覆盖，不替代业务 source 参数）",
        }
    else:
        properties["source"] = {"type": "string", "description": "目录来源 ID；默认 auto"}
    return document


def dsh_tool_definitions() -> dict[str, Any]:
    """Return the deterministic 52-tool DSH manifest derived from TASKS."""
    return {
        "schemaVersion": 1,
        "tools": {
            name: {
                "domain": task.domain,
                "capability": task.capability,
                "description": task.description,
                "business_fields": [
                    field for field in task.schema.model_fields if field != "request_id"
                ],
                "policy_source_field": (
                    "datahub_source" if "source" in task.schema.model_fields else "source"
                ),
                "parameters": dsh_schema_document(task.schema),
            }
            for name, task in TASKS.items()
        },
    }


def export_runtime_tool_manifest(path: Path | None = None) -> dict[str, Any]:
    """Write the checked-in DSH runtime tool manifest deterministically."""
    target = (
        path
        if path is not None
        else Path(__file__).resolve().parents[1] / "runtime" / "datahub-tools-schema.json"
    )
    manifest = dsh_tool_definitions()
    target.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def business_directory(
    tool_names: tuple[str, ...] | list[str] | None = None,
    registered_tools: dict | None = None,
) -> dict:
    """Return the seven-domain catalog with every registered tool and its metadata."""
    from .catalog import build_catalog

    selected = tuple(TASKS) if tool_names is None else tuple(tool_names)
    unknown = sorted(set(selected) - set(TASKS))
    if unknown:
        log.error("business_directory_tool_unknown", tools=",".join(unknown))
        raise ValueError("unknown_business_tool")
    if len(set(selected)) != len(selected):
        raise ValueError("duplicate_business_tool")
    static_catalog = build_catalog(environ={}, connection_statuses={})
    by_domain = {item.id: [] for item in DOMAINS}
    for name in selected:
        task = TASKS[name]
        availability = tool_availability_detail(name, _catalog=static_catalog)["status"]
        registered = (registered_tools or {}).get(name)
        metadata = (
            {
                "name": registered.name,
                "capability": task.capability,
                "description": registered.description,
                "input_schema": registered.input_schema,
                "availability": availability,
            }
            if registered is not None
            else {
                "name": name,
                "capability": task.capability,
                "description": task.description,
                "input_schema": _schema_document(task.schema),
                "availability": availability,
            }
        )
        by_domain[domain_of(name)].append(metadata)
    return {
        "format": "rwb.business_directory.v1",
        "domains": [
            {
                "id": item.id,
                "name": item.name,
                "description": item.description,
                "status": item.status,
                "tools": by_domain[item.id],
            }
            for item in DOMAINS
        ],
    }


def domain_metadata(tool: str) -> dict:
    """Per-tool discovery metadata without changing the tool's input JSON Schema."""

    owner = domain(domain_of(tool))
    return {
        "rwb.business": {
            "domain": owner.id,
            "domain_name": owner.name,
            "domain_status": owner.status,
            "availability": tool_availability(tool),
        }
    }


def _stock_external_query(name: str, selected: str, values: dict) -> BusinessQuery:
    params: dict[str, str | int]

    def params_match(allowed: set[str], required: set[str]) -> None:
        if values.keys() - allowed or required - values.keys():
            raise ValueError("stock_tool_parameter_mismatch")

    def stock_code() -> tuple[str, str]:
        asset = values["asset"]
        stock_identity(asset)
        code, exchange = asset.split(".")
        return code, exchange

    if selected == "industry_classification":
        source, dataset, params = "ext_sina", "cn-stock-industry-raw", {}
    else:
        if selected in _STOCK_SAMPLE_ROUTES:
            source, dataset, allowed, required = _STOCK_SAMPLE_ROUTES[selected]
            params_match(allowed, required)
            if selected == "market_page":
                params = {"page": values.get("page", 1)}
            elif selected == "limit_up":
                day = values["date"]
                if date.fromisoformat(day).isoformat() != day:
                    raise ValueError("invalid_date_range")
                params = {"date": day.replace("-", "")}
            else:
                code, exchange = stock_code()
                symbol = exchange.lower() + code
                params = {"symbol": symbol}
                if selected == "daily_sample":
                    params["count"] = values.get("count", 20)
        elif selected in _STOCK_RESEARCH_DATASETS:
            source, dataset = "ext_eastmoney", _STOCK_RESEARCH_DATASETS[selected]
            code, exchange = stock_code()
            if selected in {"profile", "operations"}:
                params_match({"asset"}, {"asset"})
                params = {"symbol": exchange + code}
            else:
                params = {"code": code, "page": values.get("page", 1)}
        elif selected == "list":
            params_match({"asset", "page"}, {"asset"})
            code, _ = stock_code()
            source, dataset = "ext_eastmoney", "stock-announcement-list"
            params = {"code": code, "page": values.get("page", 1)}
        else:
            params_match({"article_id"}, {"article_id"})
            source, dataset = "ext_eastmoney", "stock-announcement-body"
            params = {"article_id": values["article_id"]}

    log.info("mcp_business_query_validated", tool=name, capability="external_data", source=source)
    return BusinessQuery(
        capability="external_data",
        source=source,
        allow_fallback=False,
        parameters={"dataset": dataset, "arguments_json": json.dumps({"params": params})},
    )


def _alpha_query_for(question: str, lang: str = "中文") -> BusinessQuery:
    return BusinessQuery(
        capability="external_data",
        source="ext_finance_mcp",
        allow_fallback=False,
        parameters={
            "dataset": "alpha_query",
            "arguments_json": json.dumps({"query": question, "lang": lang}, ensure_ascii=False),
        },
    )


def _target_from(values: dict) -> str | None:
    return values.get("windcode") or values.get("asset") or values.get("code")


def _indexes_list(raw: str | list[str] | None) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        return [item.strip() for item in raw.split(",") if item.strip()]
    return [str(item).strip() for item in raw if str(item).strip()]


def _nl_or_structured_params(values: dict, *, default_dataset: str) -> dict:
    params: dict = {}
    target = _target_from(values)
    if target:
        params["asset"] = target
    if values.get("dataset"):
        params["dataset"] = values["dataset"]
    elif not values.get("question"):
        params["dataset"] = default_dataset
    if values.get("question"):
        params["question"] = values["question"]
        params["lang"] = values.get("lang", "中文")
    for key in ("start_date", "end_date", "periods", "statements"):
        if key in values and values[key] is not None:
            params[key] = _normalize_date(values[key]) if "date" in key else values[key]
    return params


def _prepare_market_activity_params(
    params: dict,
    *,
    start: str | None,
    end: str | None,
    today: date | None = None,
) -> dict:
    """Validate and normalize market_activity windows, filling 30-day default for events."""
    if params.get("question"):
        return params
    dataset = params.get("dataset")
    if dataset in {"fund_flow", "margin_trading"}:
        if not start or not end:
            raise ValueError("activity_window_required")
        start_day = date.fromisoformat(start)
        end_day = date.fromisoformat(end)
        if start_day > end_day:
            raise ValueError("invalid_date_range")
        if (end_day - start_day).days >= 60:
            raise ValueError("workload_too_large")
        return params
    if dataset == "events":
        anchor = today or datetime.now(ZoneInfo("Asia/Shanghai")).date()
        if not start and not end:
            end_day = anchor
            start_day = anchor - timedelta(days=29)
        elif not start:
            end_day = date.fromisoformat(end)
            start_day = end_day - timedelta(days=29)
        elif not end:
            start_day = date.fromisoformat(start)
            if start_day > anchor:
                raise ValueError("invalid_date_range")
            end_day = min(anchor, start_day + timedelta(days=29))
        else:
            start_day = date.fromisoformat(start)
            end_day = date.fromisoformat(end)
        if start_day > end_day or end_day > anchor:
            raise ValueError("invalid_date_range")
        if (end_day - start_day).days >= 60:
            raise ValueError("workload_too_large")
        params["start_date"] = start_day.isoformat()
        params["end_date"] = end_day.isoformat()
        return params
    if start or end:
        raise ValueError("holder_history_not_supported")
    return params


def _economic_series_query(
    name: str, series_key: str, start_date: str, end_date: str
) -> BusinessQuery:
    if series_key in US_FRED_MACRO_SERIES:
        query = public_data_query(
            "ext_fred",
            US_FRED_MACRO_SERIES[series_key],
            start_date,
            end_date,
        )
        log.info(
            "mcp_business_query_validated",
            tool=name,
            capability=query.capability,
            source=query.source,
        )
        return query
    if series_key in OFFICIAL_EXTERNAL_MACRO_SERIES:
        start_day = date.fromisoformat(start_date)
        end_day = date.fromisoformat(end_date)
        if series_key in {"us_sofr", "us_tga"} and (end_day - start_day).days > 366:
            raise ValueError("workload_too_large")
        if series_key == "us_sofr":
            ext_source, dataset, arguments_obj = (
                "ext_nyfed",
                "rates",
                {"params": {"start": start_date, "end": end_date}},
            )
        elif series_key == "us_tga":
            ext_source, dataset, arguments_obj = (
                "ext_treasury",
                "cash",
                {
                    "query": {
                        "filter": f"record_date:gte:{start_date},record_date:lte:{end_date}",
                        "page[size]": 100,
                    }
                },
            )
        else:
            ext_source, dataset, arguments_obj = (
                "ext_worldbank",
                "inflation",
                {"query": {"date": f"{start_day.year}:{end_day.year}", "per_page": 100}},
            )
        query = BusinessQuery(
            capability="external_data",
            source=ext_source,
            allow_fallback=False,
            parameters={"dataset": dataset, "arguments_json": json.dumps(arguments_obj)},
            purpose="research",
            quality="strict",
        )
        log.info(
            "mcp_business_query_validated",
            tool=name,
            capability=query.capability,
            source=query.source,
        )
        return query
    if series_key not in CN_MACRO_SERIES:
        raise ValueError("unsupported_macro_series")
    return BusinessQuery(
        capability="factor_macro",
        source="auto",
        parameters={
            "series": CN_MACRO_SERIES[series_key],
            "start_date": start_date,
            "end_date": end_date,
        },
    )


def business_query(name: str, arguments: dict) -> tuple[str, BusinessQuery]:
    task = TASKS.get(name)
    if task is None:
        raise ValueError("unknown_business_tool")
    _, capability, schema, _ = task
    values = schema.model_validate(arguments).model_dump(exclude_none=True)
    request_id = values.pop("request_id")

    for date_key in ("start_date", "end_date", "begin_date", "beginDate", "endDate"):
        if date_key in values:
            values[date_key] = _normalize_date(values[date_key])
    start = values.get("start_date") or values.get("begin_date") or values.get("beginDate")
    end = values.get("end_date") or values.get("endDate")
    if start and end and start > end:
        raise ValueError("invalid_date_range")

    if name == "get_stock_market_snapshot":
        return request_id, _stock_external_query(name, "market_page", values)
    if name == "get_stock_limit_up_pool":
        return request_id, _stock_external_query(name, "limit_up", values)
    if name == "get_stock_billboard":
        return request_id, _stock_external_query(name, "billboard", values)
    if name == "get_stock_company_profile":
        return request_id, _stock_external_query(name, values.pop("dataset"), values)
    if name == "get_industry_classification_snapshot":
        return request_id, _stock_external_query(name, "industry_classification", values)
    if name == "get_stock_disclosure":
        return request_id, _stock_external_query(name, values.pop("dataset"), values)

    if name == "search_stocks":
        if (
            values.get("exchange")
            or values.get("board")
            or (values.get("query") and not values.get("question"))
        ):
            params = {
                key: values[key]
                for key in ("exchange", "board", "query", "limit", "version")
                if key in values
            }
            if values.get("question"):
                params["question"] = values["question"]
                params["lang"] = values.get("lang", "中文")
            return request_id, BusinessQuery(
                capability="search_assets", source="eastmoney_market", parameters=params
            )
        return request_id, _alpha_query_for(values["question"], values.get("lang", "中文"))

    if name == "get_stock_price_indicators":
        windcode = values.get("windcode")
        fields = values.get("fields") or _indexes_list(values.get("indexes")) or ["price"]
        if windcode:
            stock_identity(windcode)
            assets = [windcode]
        elif values.get("assets"):
            assets = values["assets"]
            for asset in assets:
                stock_identity(asset)
        else:
            raise ValueError("price_indicators_target_required")
        params: dict = {"assets": assets, "asset_type": "stock", "fields": fields}
        return request_id, BusinessQuery(
            capability="market_snapshot", source="auto", parameters=params
        )

    if name == "get_stock_basicinfo":
        target = _target_from(values)
        if values.get("question") and not target:
            return request_id, _alpha_query_for(values["question"], values.get("lang", "中文"))
        if target and "." in target:
            stock_identity(target)
        if values.get("question"):
            return request_id, _alpha_query_for(
                f"{target} {values['question']}" if target else values["question"],
                values.get("lang", "中文"),
            )
        params = _nl_or_structured_params(values, default_dataset="profile")
        if target and "asset" not in params:
            params["asset"] = target
        return request_id, BusinessQuery(
            capability="company_profile", source="auto", parameters=params
        )

    if name == "get_stock_fundamentals":
        target = _target_from(values)
        if target and "." in target:
            stock_identity(target)
        if values.get("question") and not values.get("statements"):
            prompt = f"{target} {values['question']}" if target else values["question"]
            return request_id, _alpha_query_for(prompt, values.get("lang", "中文"))
        params = {}
        if target:
            params["asset"] = target
        if values.get("periods"):
            params["periods"] = values["periods"]
        if values.get("statements"):
            params["statements"] = values["statements"]
        if not params.get("statements"):
            params["statements"] = ["indicators"]
        return request_id, BusinessQuery(capability="financials", source="auto", parameters=params)

    if name in {"get_stock_events", "get_stock_technicals"}:
        target = _target_from(values)
        if target and "." in target:
            stock_identity(target)
        if values.get("question") and not values.get("dataset"):
            prompt = f"{target} {values['question']}" if target else values["question"]
            return request_id, _alpha_query_for(prompt, values.get("lang", "中文"))
        default_dataset = "events" if name == "get_stock_events" else "fund_flow"
        params = _nl_or_structured_params(values, default_dataset=default_dataset)
        params = _prepare_market_activity_params(params, start=start, end=end)
        return request_id, BusinessQuery(
            capability="market_activity", source="auto", parameters=params
        )

    if name == "get_risk_metrics":
        target = _target_from(values)
        if target and "." in target:
            stock_identity(target)
        params = {}
        if target:
            params["asset"] = target
        for key in ("question", "start_date", "end_date"):
            if key in values:
                params[key] = values[key]
        if values.get("question"):
            params["lang"] = values.get("lang", "中文")
        return request_id, BusinessQuery(
            capability="risk_metrics", source="auto", parameters=params
        )

    if name == "get_stock_equity_holders":
        if values.get("question") and not values.get("dataset"):
            target = _target_from(values)
            if target and "." in target:
                stock_identity(target)
            prompt = f"{target} {values['question']}" if target else values["question"]
            return request_id, _alpha_query_for(prompt, values.get("lang", "中文"))
        target = _target_from(values)
        if target:
            values["asset"] = target
        values.pop("windcode", None)
        values.pop("code", None)
        selected = values.pop("dataset", None)
        if not selected or "asset" not in values:
            raise ValueError("question_or_structured_holders_required")
        if selected == "historical_top10_free_float":
            return request_id, _stock_external_query(name, "free_float_holders", values)
        values["dataset"] = {
            "latest_count": "holder_count",
            "count_history": "holder_count_history",
            "latest_top10_summary": "holder_data",
            "latest_top10_details": "holder_details",
        }[selected]

    if name in {"get_stock_fund_flow", "get_stock_margin_trading"}:
        values = {
            "asset": values.pop("asset"),
            "dataset": name.removeprefix("get_stock_"),
            **values,
        }

    if name == "get_index_kline":
        target = values.get("index") or values.get("windcode")
        start_val = values.get("start_date") or values.get("begin_date")
        end_val = values.get("end_date")
        if not target or not start_val or not end_val:
            raise ValueError("invalid_date_range")
        if start_val > end_val:
            raise ValueError("invalid_date_range")
        freq = _normalize_period(values.get("period"))
        params = {
            "asset": target,
            "asset_type": "index",
            "start_date": start_val,
            "end_date": end_val,
            "frequency": freq,
            "adjustment": "none",
        }
        for extra_key in ("count", "aftime", "issusp", "afdate"):
            if extra_key in values:
                params[extra_key] = values[extra_key]
        source = "global_indices" if target in _GLOBAL_INDEX_IDS else "auto"
        query = BusinessQuery(capability="market_bars", source=source, parameters=params)
        log.info("mcp_business_query_validated", tool=name, capability=query.capability)
        return request_id, query

    if name == "get_index_quote":
        target = values.get("index") or values.get("windcode")
        if not target:
            raise ValueError("index_or_windcode_required")
        if values.get("begin") or values.get("end"):
            if target in _GLOBAL_INDEX_IDS:
                raise ValueError("global_index_intraday_unsupported")
            if not (values.get("begin") and values.get("end")):
                raise ValueError("intraday_window_required")
            return request_id, BusinessQuery(
                capability="market_intraday",
                source="auto",
                parameters={
                    "asset": target,
                    "asset_type": "index",
                    "begin": values["begin"],
                    "end": values["end"],
                },
            )
        if target in _GLOBAL_INDEX_IDS:
            return request_id, BusinessQuery(
                capability="index_data",
                source="global_indices",
                parameters={"dataset": "quotes", "index": target, "index_set": "global-v1"},
            )
        return request_id, BusinessQuery(
            capability="index_data",
            source="auto",
            parameters={"index": target, "dataset": "quotes"},
        )

    if name == "get_index_price_indicators":
        index_set = values.get("index_set")
        if index_set == "global-v1":
            return request_id, BusinessQuery(
                capability="index_data",
                source="global_indices",
                parameters={"dataset": "quotes", "index_set": "global-v1"},
            )
        if index_set in {"core-v1", "terminal-v2"}:
            return request_id, BusinessQuery(
                capability="index_data",
                source="eastmoney_market",
                parameters={"dataset": "price_indicators", "index_set": index_set},
            )
        if values.get("assets"):
            return request_id, BusinessQuery(
                capability="index_data",
                source="eastmoney_market",
                parameters={"dataset": "price_indicators", "assets": values["assets"]},
            )
        params = {"dataset": "price_indicators", "index": values["windcode"]}
        fields = values.get("fields") or _indexes_list(values.get("indexes"))
        if fields:
            params["fields"] = fields
        return request_id, BusinessQuery(capability="index_data", source="auto", parameters=params)

    if name in {"get_index_basicinfo", "get_index_fundamentals", "get_index_technicals"}:
        params: dict = {}
        if values.get("board_id"):
            params["dataset"] = "members"
            params["board_id"] = values["board_id"]
            params["kind"] = values.get("kind", "industry")
            return request_id, BusinessQuery(
                capability="index_data", source="eastmoney_market", parameters=params
            )
        if name == "get_index_basicinfo" and values.get("kind"):
            params["dataset"] = values.get("dataset") or "boards"
            params["kind"] = values["kind"]
            return request_id, BusinessQuery(
                capability="index_data", source="eastmoney_market", parameters=params
            )
        if name == "get_index_technicals" and (values.get("kind") or values.get("period")):
            params["dataset"] = "flows"
            params["kind"] = values.get("kind", "industry")
            params["period"] = values.get("period", "today")
            return request_id, BusinessQuery(
                capability="index_data", source="eastmoney_market", parameters=params
            )
        if values.get("question"):
            target = _target_from(values)
            prompt = f"{target} {values['question']}" if target else values["question"]
            return request_id, _alpha_query_for(prompt, values.get("lang", "中文"))
        target = _target_from(values)
        if target:
            params["index"] = target
        default_ds = name.removeprefix("get_index_")
        params["dataset"] = values.get("dataset") or default_ds
        return request_id, BusinessQuery(capability="index_data", source="auto", parameters=params)

    if name in {
        "search_funds",
        "get_fund_price_indicators",
        "get_fund_kline",
        "get_fund_quote",
        "get_fund_info",
        "get_fund_financials",
        "get_fund_holdings",
        "get_fund_performance",
        "get_fund_holders",
        "get_fund_company_info",
    }:
        params = {}
        target = _target_from(values)
        if target:
            code6 = target.split(".")[0]
            if code6.isdigit() and len(code6) == 6:
                params["code"] = code6
            else:
                params["query"] = target
        if values.get("question") and not params.get("code"):
            return request_id, _alpha_query_for(values["question"], values.get("lang", "中文"))
        if name == "search_funds":
            params["dataset"] = "search_funds"
            for k in ("query", "question", "lang", "version", "exchange", "board", "limit"):
                if k in values:
                    params[k] = values[k]
        elif name == "get_fund_price_indicators":
            params["dataset"] = "price_indicators"
            if values.get("assets") and "code" not in params:
                params["query"] = ",".join(values["assets"])
        elif name == "get_fund_kline":
            params["dataset"] = "nav" if params.get("code") else "kline"
            start_val = values.get("start_date") or values.get("begin_date")
            end_val = values.get("end_date")
            if start_val and end_val:
                params["start_date"] = start_val
                params["end_date"] = end_val
            if values.get("count"):
                params["limit"] = abs(values["count"])
        elif name == "get_fund_quote":
            params["dataset"] = (
                "nav" if (params.get("code") and not values.get("begin")) else "quote"
            )
        else:
            default_map = {
                "get_fund_info": "profile",
                "get_fund_financials": "nav",
                "get_fund_holdings": "holdings",
                "get_fund_performance": "performance",
                "get_fund_holders": "holders",
                "get_fund_company_info": "company_info",
            }
            ds = values.get("dataset") or default_map[name]
            if values.get("question") and not params.get("code"):
                params["question"] = values["question"]
                params["lang"] = values.get("lang", "中文")
                if values.get("dataset"):
                    params["dataset"] = values["dataset"]
            else:
                params["dataset"] = ds
                if values.get("question"):
                    params["question"] = values["question"]
                    params["lang"] = values.get("lang", "中文")
                if values.get("start_date") and values.get("end_date"):
                    params["start_date"] = values["start_date"]
                    params["end_date"] = values["end_date"]
        return request_id, BusinessQuery(capability="fund_data", source="auto", parameters=params)

    if capability == "bond_data":
        params = {}
        target = _target_from(values)
        if target:
            params["asset"] = target
        default_ds = name.removeprefix("get_")
        params["dataset"] = values.get("dataset") or default_ds
        if values.get("question"):
            params["question"] = values["question"]
            params["lang"] = values.get("lang", "中文")
        for key in ("start_date", "end_date"):
            if key in values:
                params[key] = values[key]
        return request_id, BusinessQuery(capability="bond_data", source="auto", parameters=params)

    if name == "get_intel_feed":
        feed = values.pop("feed")
        return request_id, BusinessQuery(
            capability="external_data",
            source="ext_golddata_intel",
            allow_fallback=False,
            parameters={
                "dataset": feed,
                "arguments_json": json.dumps({"params": values}),
                "limit": values.get("limit", 20),
            },
        )

    if name == "get_company_announcements":
        if values.get("asset") and start and end and not values.get("query"):
            if (date.fromisoformat(end) - date.fromisoformat(start)).days >= 31:
                raise ValueError("workload_too_large")
            stock_identity(values["asset"])
            limit = values.get("top_k") or 20
            arguments_obj = {
                "operation": "查询A股公告列表",
                "arguments": {
                    "securityList": [values["asset"]],
                    "startTime": f"{start} 00:00:00",
                    "endTime": f"{end} 23:59:59",
                    "from": values.get("offset", 0),
                    "size": limit,
                },
            }
        else:
            limit = values.get("top_k") or 20
            inner: dict = {"from": values.get("offset", 0), "size": limit}
            if values.get("query"):
                inner["keyword"] = values["query"]
            if values.get("asset"):
                stock_identity(values["asset"])
                inner["securityList"] = [values["asset"]]
            if start and end:
                if (date.fromisoformat(end) - date.fromisoformat(start)).days >= 31:
                    raise ValueError("workload_too_large")
                inner["startTime"] = f"{start} 00:00:00"
                inner["endTime"] = f"{end} 23:59:59"
            arguments_obj = {"operation": "查询A股公告列表", "arguments": inner}
        return request_id, BusinessQuery(
            capability="external_data",
            source="ext_finance_mcp",
            allow_fallback=False,
            parameters={
                "dataset": "gangtise_documents",
                "arguments_json": json.dumps(arguments_obj),
                "limit": limit,
            },
        )

    if name == "get_economic_data":
        if values.get("series") and values.get("start_date") and values.get("end_date"):
            return request_id, _economic_series_query(
                name, values["series"], values["start_date"], values["end_date"]
            )
        if values.get("source") and values.get("dataset"):
            ext_params: dict = {"dataset": values["dataset"]}
            raw_args = values.get("arguments_json")
            if raw_args is not None:
                ext_params["arguments_json"] = (
                    json.dumps(raw_args) if isinstance(raw_args, dict) else raw_args
                )
            return request_id, BusinessQuery(
                capability="external_data",
                source=values["source"],
                allow_fallback=False,
                parameters=ext_params,
            )
        params = {"metric_ids": values["metricIdsStr"]}
        if start:
            params["start_date"] = start
        if end:
            params["end_date"] = end
        for key in ("freq", "magnitude", "currency"):
            if key in values:
                params[key] = values[key]
        return request_id, BusinessQuery(
            capability="factor_macro", source="auto", parameters=params
        )

    if name == "get_financial_data":
        if values.get("source") and values.get("dataset"):
            ext_params = {"dataset": values["dataset"]}
            raw_args = values.get("arguments_json")
            if raw_args is not None:
                ext_params["arguments_json"] = (
                    json.dumps(raw_args) if isinstance(raw_args, dict) else raw_args
                )
            return request_id, BusinessQuery(
                capability="external_data",
                source=values["source"],
                allow_fallback=False,
                parameters=ext_params,
            )
        if values.get("database") and values.get("table") and values.get("columns"):
            table_params = {
                key: values[key]
                for key in (
                    "database",
                    "table",
                    "columns",
                    "filters",
                    "order_by",
                    "offset",
                    "limit",
                )
                if key in values
            }
            return request_id, BusinessQuery(
                capability="table_query",
                source="mysql",
                allow_fallback=False,
                parameters=table_params,
            )
        if values.get("database"):
            schema_params = {"database": values["database"]}
            if values.get("table"):
                schema_params["table"] = values["table"]
            return request_id, BusinessQuery(
                capability="database_schema",
                source="mysql",
                allow_fallback=False,
                parameters=schema_params,
            )
        return request_id, BusinessQuery(
            capability="external_data",
            source="ext_finance_mcp",
            allow_fallback=False,
            parameters={
                "dataset": "alpha_query",
                "arguments_json": json.dumps(
                    {"query": values["question"], "lang": values.get("lang", "中文")}
                ),
            },
        )

    if capability == "market_bars":
        view = values.pop("view")
        target = values.get("asset") or values.get("windcode")
        if not target:
            raise ValueError("asset_or_windcode_required")
        values["asset"] = target
        values.pop("windcode", None)
        if view != "history":
            if (
                "adjustment" in arguments
                or {"start_date", "begin_date", "end_date"} & values.keys()
            ):
                raise ValueError("stock_tool_parameter_mismatch")
            values.pop("frequency", None)
            values.pop("adjustment", None)
            values.pop("period", None)
            selected = "daily_sample" if view == "sina_recent" else "tencent_daily"
            return request_id, _stock_external_query(name, selected, values)
        start_val = values.get("start_date") or values.get("begin_date")
        end_val = values.get("end_date")
        if "count" in values and not values.get("period"):
            if start_val or end_val:
                pass
            else:
                raise ValueError("stock_tool_parameter_mismatch")
        if not start_val or not end_val:
            raise ValueError("stock_tool_parameter_mismatch")
        us_ticker = us_stock_symbol(target)
        if us_ticker is not None:
            if start_val > end_val:
                raise ValueError("invalid_date_range")
            query = BusinessQuery(
                capability="external_data",
                source="openbb",
                allow_fallback=False,
                parameters={
                    "dataset": "equity_daily",
                    "arguments_json": json.dumps(
                        {
                            "params": {"symbol": us_ticker, "provider": "cboe"},
                            "query": {"start_date": start_val, "end_date": end_val},
                        }
                    ),
                },
                purpose="research",
                quality="strict",
            )
            log.info(
                "mcp_business_query_validated",
                tool=name,
                capability=query.capability,
                source=query.source,
            )
            return request_id, query
        hk_ticker = hk_stock_symbol(target)
        if hk_ticker is not None:
            if start_val > end_val:
                raise ValueError("invalid_date_range")
            query = BusinessQuery(
                capability="market_bars",
                source="ext_gjresearch",
                allow_fallback=False,
                parameters={
                    "asset": hk_ticker,
                    "asset_type": "stock",
                    "start_date": start_val,
                    "end_date": end_val,
                    "frequency": "daily",
                    "adjustment": "none",
                },
                purpose="research",
                quality="strict",
            )
            log.info(
                "mcp_business_query_validated",
                tool=name,
                capability=query.capability,
                source=query.source,
            )
            return request_id, query
        adj = values.get("adjustment", "none")
        freq = _normalize_period(values.get("period"))
        has_wind_only = freq != "daily" or any(k in values for k in ("aftime", "issusp", "afdate"))
        if has_wind_only:
            stock_identity(target)
            if start_val > end_val:
                raise ValueError("invalid_date_range")
            bars_params: dict = {
                "asset": target,
                "asset_type": "stock",
                "start_date": start_val,
                "end_date": end_val,
                "frequency": freq,
                "adjustment": adj,
            }
            for k in ("count", "aftime", "issusp", "afdate"):
                if k in values:
                    bars_params[k] = values[k]
            return request_id, BusinessQuery(
                capability="market_bars", source="auto", parameters=bars_params
            )
        if "count" in values:
            raise ValueError("stock_tool_parameter_mismatch")
        return request_id, stock_kline_query(target, start_val, end_val, adjustment=adj)

    if capability == "market_snapshot":
        target = values.get("windcode")
        if values.get("begin") or values.get("end"):
            if not (values.get("begin") and values.get("end")):
                raise ValueError("intraday_window_required")
            asset = target or ((values.get("assets") or [None])[0])
            if not asset:
                raise ValueError("quote_target_required")
            stock_identity(asset)
            return request_id, BusinessQuery(
                capability="market_intraday",
                source="auto",
                parameters={
                    "asset": asset,
                    "asset_type": "stock",
                    "begin": values["begin"],
                    "end": values["end"],
                },
            )
        if values.get("exchange") or values.get("board") or values.get("page") is not None:
            pool_params: dict = {"asset_type": "stock"}
            for k in ("exchange", "board", "page"):
                if k in values:
                    pool_params[k] = values[k]
            if values.get("assets"):
                pool_params["assets"] = values["assets"]
            return request_id, BusinessQuery(
                capability="market_snapshot", source="eastmoney_market", parameters=pool_params
            )
        assets = [target] if target else values.get("assets")
        if not assets:
            raise ValueError("quote_target_required")
        if values["view"] == "sina_source":
            if len(assets) != 1 or "fields" in arguments:
                raise ValueError("stock_tool_parameter_mismatch")
            return request_id, _stock_external_query(name, "sina_quote", {"asset": assets[0]})
        return request_id, stock_quote_query(assets, values.get("fields"))

    if name == "get_economic_calendar":
        scope = values.get("scope", "forexfactory")
        if scope == "official_schedule":
            return request_id, BusinessQuery(
                capability="external_data",
                source="ext_official_schedule",
                allow_fallback=False,
                parameters={"dataset": values["source_id"]},
            )
        if scope == "trading_economics":
            return request_id, BusinessQuery(
                capability="external_data",
                source="ext_trading_economics",
                allow_fallback=False,
                parameters={"dataset": "calendar"},
            )
        if not start or not end:
            raise ValueError("calendar_dates_required")
        if (date.fromisoformat(end) - date.fromisoformat(start)).days >= 31:
            raise ValueError("workload_too_large")
        return request_id, BusinessQuery(
            capability="external_data",
            source="ext_forexfactory",
            allow_fallback=False,
            parameters={
                "dataset": "economic-calendar",
                "arguments_json": json.dumps({"query": {"start_date": start, "end_date": end}}),
                "limit": 500,
            },
        )

    if name in {
        "search_announcements",
        "search_research_reports",
        "get_stock_news",
    }:
        if start and end and (date.fromisoformat(end) - date.fromisoformat(start)).days >= 31:
            raise ValueError("workload_too_large")
        if "asset" in values:
            stock_identity(values["asset"])
        limit = values.get("limit", 500)
        if name == "get_stock_news":
            source, dataset = "ext_golddata", "stock-news"
            arguments_obj = {"params": {"code": values["asset"].split(".")[0]}}
        else:
            source, dataset = "ext_finance_mcp", "gangtise_documents"
            arguments_obj = {
                "operation": (
                    "查询A股公告列表" if name == "search_announcements" else "查询内资研报列表"
                ),
                "arguments": {
                    "securityList": [values["asset"]],
                    "startTime": f"{start} 00:00:00",
                    "endTime": f"{end} 23:59:59",
                    "from": values["offset"],
                    "size": limit,
                },
            }
        log.info("mcp_business_query_validated", tool=name, capability=capability, source=source)
        return request_id, BusinessQuery(
            capability=capability,
            source=source,
            allow_fallback=False,
            parameters={
                "dataset": dataset,
                "arguments_json": json.dumps(arguments_obj),
                "limit": limit,
            },
        )

    if name == "read_research_report":
        query = BusinessQuery(
            capability="search_research",
            source="ext_gjresearch",
            allow_fallback=False,
            parameters={
                "dataset": "report_read",
                "report_id": values["report_id"],
                "report_source": values.get("report_source", "domestic"),
            },
        )
        log.info(
            "mcp_business_query_validated",
            tool=name,
            capability=query.capability,
            source=query.source,
        )
        return request_id, query

    if name == "get_earnings_transcript":
        query = BusinessQuery(
            capability="search_research",
            source="ext_earnings_transcripts",
            allow_fallback=False,
            parameters={"asset": values["asset"], "limit": values.get("limit", 10)},
        )
        log.info(
            "mcp_business_query_validated",
            tool=name,
            capability=query.capability,
            source=query.source,
        )
        return request_id, query

    if capability == "derivatives_data":
        if name == "get_commodity_fundamentals":
            comm_params = {
                key: value
                for key, value in values.items()
                if key in {"dataset", "commodity", "indicator", "limit"} and value is not None
            }
            query = BusinessQuery(
                capability="derivatives_data",
                source="ext_global_commodity",
                allow_fallback=False,
                parameters=comm_params,
            )
            log.info(
                "mcp_business_query_validated",
                tool=name,
                capability=query.capability,
                source=query.source,
            )
            return request_id, query
        dataset_map = {
            "search_derivatives": "search_derivatives",
            "get_futures_kline": "futures_kline",
            "get_futures_positions": "futures_positions",
            "get_option_chain": values.get("dataset", "option_chain"),
            "get_commodity_spot": "commodity_spot",
        }
        deriv_params = {
            key: value
            for key, value in values.items()
            if key
            in {
                "asset",
                "code",
                "underlying",
                "asset_type",
                "exchange",
                "start_date",
                "end_date",
                "trade_date",
                "limit",
            }
            and value is not None
        }
        deriv_params["dataset"] = dataset_map[name]
        query = BusinessQuery(
            capability="derivatives_data",
            source="ext_gjresearch",
            allow_fallback=False,
            parameters=deriv_params,
        )
        log.info(
            "mcp_business_query_validated",
            tool=name,
            capability=query.capability,
            source=query.source,
        )
        return request_id, query

    if capability == "industry_alt_data":
        source_map = {
            "get_industry_chain_metrics": "ext_tech_industry",
            "get_prediction_market_odds": "ext_polymarket",
            "get_global_fund_flows": "ext_ici_fund_flows",
        }
        alt_params = {
            key: value
            for key, value in values.items()
            if key
            in {
                "dataset",
                "metric",
                "series",
                "category",
                "query",
                "start_date",
                "end_date",
                "limit",
            }
            and value is not None
        }
        query = BusinessQuery(
            capability="industry_alt_data",
            source=source_map[name],
            allow_fallback=False,
            parameters=alt_params,
        )
        log.info(
            "mcp_business_query_validated",
            tool=name,
            capability=query.capability,
            source=query.source,
        )
        return request_id, query

    if capability == "financials":
        if values["dataset"] == "financial_highlights":
            if "period" in arguments or "periods" in values:
                raise ValueError("stock_tool_parameter_mismatch")
            values.pop("period")
            return request_id, _stock_external_query(name, values.pop("dataset"), values)
        if "page" in values:
            raise ValueError("stock_tool_parameter_mismatch")
        us_ticker = us_stock_symbol(values["asset"])
        if us_ticker is not None:
            dataset = values["dataset"]
            openbb_dataset = OPENBB_FINANCIAL_DATASETS.get(dataset)
            if openbb_dataset is None:
                raise ValueError("unsupported_us_financial_dataset")
            periods = values.get("periods")
            limit = 4 if periods is None else periods
            if type(limit) is not int or not 1 <= limit <= 20:
                raise ValueError("financial_period_limit")
            period = values.get("period", "annual")
            query = BusinessQuery(
                capability="external_data",
                source="openbb",
                allow_fallback=False,
                parameters={
                    "dataset": openbb_dataset,
                    "arguments_json": json.dumps(
                        {
                            "params": {
                                "symbol": us_ticker,
                                "provider": "nasdaq",
                                "period": period,
                                "limit": limit,
                            }
                        }
                    ),
                },
                purpose="research",
                quality="strict",
            )
            log.info(
                "mcp_business_query_validated",
                tool=name,
                capability=query.capability,
                source=query.source,
            )
            return request_id, query
        hk_ticker = hk_stock_symbol(values["asset"])
        if hk_ticker is not None:
            dataset = values["dataset"]
            stmt_list = [dataset] if dataset != "summary" else ["income_statement"]
            query = BusinessQuery(
                capability="financials",
                source="ext_gjresearch",
                allow_fallback=False,
                parameters={"asset": hk_ticker, "statements": stmt_list},
                purpose="research",
                quality="strict",
            )
            log.info(
                "mcp_business_query_validated",
                tool=name,
                capability=query.capability,
                source=query.source,
            )
            return request_id, query
        stock_identity(values["asset"])
        dataset = values.pop("dataset")
        values.pop("period", None)
        if dataset in {"balance_sheet", "ratios"}:
            raise ValueError("unsupported_cn_financial_dataset")
        if dataset != "summary":
            values["statements"] = [dataset]
        periods = values.get("periods")
        if dataset in {"profitability", "cash_flow"} and (
            not isinstance(periods, list) or len(periods) != 1
        ):
            raise ValueError("financial_period_required")
        if dataset == "income_statement" and (
            (type(periods) is int and not 1 <= periods <= 8)
            or (isinstance(periods, list) and len(periods) > 8)
        ):
            raise ValueError("financial_period_limit")
    elif capability in {"market_activity"}:
        stock_identity(values["asset"])

    if name == "get_economic_series":
        return request_id, _economic_series_query(
            name, values["series"], values["start_date"], values["end_date"]
        )

    source = "auto"
    if capability == "market_activity":
        page = values.pop("page", None)
        if values["dataset"] == "holder_count_history":
            stock_identity(values["asset"])
            if start or end:
                raise ValueError("holder_history_page_only")
            query = BusinessQuery(
                capability="external_data",
                source="ext_eastmoney",
                allow_fallback=False,
                parameters={
                    "dataset": "stock-holder-count-history",
                    "arguments_json": json.dumps(
                        {"params": {"code": values["asset"].split(".")[0], "page": page or 1}}
                    ),
                },
            )
            log.info("mcp_business_query_validated", tool=name, capability=query.capability)
            return request_id, query
        if page is not None:
            raise ValueError("activity_page_unsupported")
        values = _prepare_market_activity_params(values, start=start, end=end)
        if values["dataset"] == "holder_count":
            values["dataset"], source = "holder_data", "wind"
        elif values["dataset"] in {"holder_data", "holder_details"}:
            source = "tinysoft"
    log.info("mcp_business_query_validated", tool=name, capability=capability)
    return request_id, BusinessQuery(
        capability=capability,
        source=source,
        parameters=values,
    )


# Hybrid tool discovery (Phase 1 #9): high-frequency core tools stay directly
# exposed while long-tail domain tools can be discovered and invoked on demand.
CORE_EXPOSED_TOOLS: frozenset[str] = frozenset(
    {
        "search_assets",
        "get_stock_kline",
        "get_stock_quote",
        "get_stock_financials",
        "get_index_kline",
        "get_fund_detail",
        "get_bond_market_data",
        "get_financial_news",
        "search_research_reports",
        "read_research_report",
        "get_economic_series",
        "get_futures_kline",
        "get_industry_chain_metrics",
    }
)


def browse_business_domains(domain_id: str | None = None) -> dict:
    """Return compact domain and tool summaries for on-demand discovery."""
    selected = (domain(domain_id),) if domain_id is not None else DOMAINS
    items = []
    for item in selected:
        tools_summary = [
            {
                "name": tool_name,
                "core_exposed": tool_name in CORE_EXPOSED_TOOLS,
                "capability": TASKS[tool_name].capability,
                "description": TASKS[tool_name].description,
            }
            for tool_name in item.tools
            if tool_name in TASKS
        ]
        items.append(
            {
                "id": item.id,
                "name": item.name,
                "description": item.description,
                "status": item.status,
                "tool_count": len(tools_summary),
                "tools": tools_summary,
            }
        )
    return {
        "mode": "hybrid_domain_discovery_v1",
        "total_domains": len(DOMAINS),
        "total_tools": len(TASKS),
        "core_exposed_count": len(CORE_EXPOSED_TOOLS),
        "domains": items,
    }


def describe_business_tool(tool_name: str) -> dict:
    """Return full schema and domain metadata for one registered business tool."""
    if tool_name not in TASKS:
        raise KeyError("unknown_business_tool")
    task = TASKS[tool_name]
    owner_id = domain_of(tool_name)
    schema = task.schema.model_json_schema()
    schema["additionalProperties"] = False
    return {
        "name": tool_name,
        "domain_id": owner_id,
        "capability": task.capability,
        "description": task.description,
        "core_exposed": tool_name in CORE_EXPOSED_TOOLS,
        "parameters": sorted(task.schema.model_fields),
        "input_schema": schema,
    }


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="DataHub 63-tool DSH runtime manifest exporter.")
    parser.add_argument("--export-runtime", action="store_true", required=True)
    parser.add_argument("--output", type=Path, default=None)
    cli_args = parser.parse_args()
    if cli_args.export_runtime:
        export_runtime_tool_manifest(cli_args.output)
