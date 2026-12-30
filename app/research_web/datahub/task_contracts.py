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
    CNSTOCK_SOURCE,
    BusinessQuery,
    TableFilter,
    TableOrder,
    foreign_equity,
    hk_stock_symbol,
    stock_kline_query,
    stock_quote_query,
    us_stock_symbol,
)
from .domains import (
    DOMAINS,
    AvailabilityStatus,
    domain,
    domain_of,
    validate_domains,
)
from .overseas_index_identity import REGIONAL_ASSETS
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
_EXTENDED_GLOBAL_INDEX_IDS = frozenset({"STAR_ALL", "HXC"})
_SINA_MACRO_QUOTE_IDS = frozenset({"FTSE_A50", "USDCNH", "COMEXGC", "DXY"})
_ALL_GLOBAL_QUOTE_IDS = _GLOBAL_INDEX_IDS | _EXTENDED_GLOBAL_INDEX_IDS | _SINA_MACRO_QUOTE_IDS
_CSI_INDEX_PATTERN = re.compile(r"^(?:000[0-9]{3}|93[0-9]{4}|95[0-9]{4}|[HNL][0-9]{5})\.CSI$")
_CNI_INDEX_PATTERN = re.compile(r"^[A-Z0-9]{4,12}\.CNI$")
_SSI_INDEX_PATTERN = re.compile(r"^[A-Z0-9]{4,12}\.SSI$")
_SW_INDEX_PATTERN = re.compile(r"^801[0-9]{3}\.SI$")
_CN_INDEX_PATTERN = re.compile(
    r"^(?:000[0-9]{3}\.SH|93[0-9]{4}\.SH|399[0-9]{3}\.SZ|899[0-9]{3}\.BJ"
    r"|(?:000[0-9]{3}|93[0-9]{4}|95[0-9]{4}|[HNL][0-9]{5})\.CSI"
    r"|[A-Z0-9]{4,12}\.(?:CNI|SSI)|801[0-9]{3}\.SI)$"
)
_CN_INDEX_QUOTE_PATTERN = re.compile(
    r"^(?:000[0-9]{3}\.SH|93[0-9]{4}\.SH|399[0-9]{3}\.SZ|899[0-9]{3}\.BJ"
    r"|(?:000[0-9]{3}|93[0-9]{4}|95[0-9]{4}|[HNL][0-9]{5})\.CSI"
    r"|[A-Z0-9]{4,12}\.(?:CNI|SSI)|801[0-9]{3}\.SI)$"
)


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


# Declarative macro series routing registry: CN AKShare + US official FRED/NYFed/Treasury/WorldBank.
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


def stock_identity(value: str, *, allow_bj: bool = False) -> None:
    try:
        if cn_stock_identity(value, allow_bj=allow_bj) != value:
            raise ValueError("invalid_asset")
    except ProviderError:
        raise ValueError("invalid_asset") from None


class TaskArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    request_id: str = Field(pattern=r"^[A-Za-z0-9_.:-]{1,64}$")


# ---------------------------------------------------------------------------
# 1. stock_data (11 tools)
# ---------------------------------------------------------------------------


_OVERSEAS_INDEX = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,30}\.(?:HI|GI)$")


def _asset_market(symbol: str) -> str | None:
    if symbol in {"HSI", "HSTECH", "HSCEI"} or symbol.endswith((".HK", ".HI")):
        return "HK"
    if symbol in {"SP500", "NASDAQ", "DJI"} or symbol.endswith((".US", ".GI")):
        return "US"
    if symbol in {"SSE", "CSI300", "CHINEXT"} or symbol.endswith(
        (".SH", ".SZ", ".BJ", ".CSI", ".CNI", ".SSI", ".SI")
    ):
        return "CN"
    return None


class SearchAssets(TaskArguments):
    query: str | None = Field(default=None, max_length=128, description="证券代码或名称关键字。")
    asset_type: Literal["stock", "index", "futures", "options", "all"] = Field(
        default="stock",
        description="资产类别：stock（沪深京、港美股）、index（指数）、futures（期货合约）、options（期权合约）或 all。",
    )
    market: Literal["CN", "HK", "US", "ALL"] = Field(
        default="CN", description="默认境内。HK、US 和 ALL 查询境外目录，ALL 同查港美。"
    )
    exchange: str | None = Field(
        default=None,
        max_length=32,
        description="交易所筛选：股票支持 ALL/SH/SZ/BJ，衍生品支持 CFFEX/SHFE/DCE/CZCE/INE/GFEX。",
    )
    board: Literal["all", "main", "chinext", "star", "bse"] | None = Field(
        default=None, description="股票板块筛选（all/main/chinext/star/bse）。"
    )
    underlying: str | None = Field(default=None, max_length=64, description="衍生品标的品种代码。")
    limit: int | None = Field(default=None, ge=1, le=500)

    @model_validator(mode="after")
    def require_search_target(self):
        is_deriv = self.asset_type in {"futures", "options"} or self.underlying is not None
        if (self.query or "").strip().upper().endswith(".HSID") and (
            self.market == "CN"
            or self.asset_type not in {"index", "all"}
            or is_deriv
            or self.exchange is not None
            or self.board is not None
        ):
            raise ValueError("asset_search_identity_conflict")
        if is_deriv:
            if self.market not in {"CN", "ALL"} or self.asset_type == "index":
                raise ValueError("invalid_derivatives_market")
            return self
        has_q = isinstance(self.query, str) and bool(self.query.strip())
        has_pool = self.exchange is not None or self.board is not None
        if has_pool and (self.market not in {"CN", "ALL"} or self.asset_type == "index"):
            raise ValueError("invalid_stock_pool")
        symbol = (self.query or "").strip().upper()
        market = (
            "US" if self.market == "US" and symbol in REGIONAL_ASSETS else _asset_market(symbol)
        )
        if market and (self.market not in {market, "ALL"} or (has_pool and market != "CN")):
            raise ValueError("asset_market_mismatch")
        if not has_q and not has_pool:
            raise ValueError("search_target_required")
        if self.exchange is not None and self.exchange not in {"ALL", "SH", "SZ", "BJ"}:
            raise ValueError("invalid_stock_exchange")
        return self


class TradingCalendar(TaskArguments):
    market: Literal["CN", "HK", "US"] = "CN"
    start_date: str
    end_date: str


_QuoteField = Literal["price", "change_pct", "volume", "turnover", "pe_ttm", "pb", "total_shares"]


def _default_quote_fields() -> list[_QuoteField]:
    return ["price"]


class StockQuote(TaskArguments):
    assets: list[str] | None = Field(
        default=None,
        min_length=1,
        max_length=50,
        description="标准 snapshot 最多 20 只同市场股票；view=tencent_overseas 最多 50 只同市场港股（如 00700.HK）或美股（如 AAPL.US）。",
    )
    windcode: str | None = Field(default=None, max_length=64)
    indexes: str | list[str] | None = Field(
        default=None, description="截面指标列表（与 fields 等效）。"
    )
    begin: str | None = Field(default=None, description="分时起始时间（传 begin/end 取分钟线）。")
    end: str | None = Field(default=None, description="分时结束时间。")
    exchange: Literal["ALL", "SH", "SZ", "BJ"] | None = None
    board: Literal["all", "main", "chinext", "star", "bse"] | None = None
    page: int | None = Field(default=None, ge=1, le=9999)
    fields: list[_QuoteField] = Field(
        default_factory=_default_quote_fields, description="仅 snapshot 可传，默认仅 price。"
    )
    view: Literal["snapshot", "sina_source", "sina_market_page", "tencent_overseas"] = Field(
        default="snapshot",
        description=(
            "snapshot=标准快照/交易所池；sina_source=单股新浪原生报价；"
            "sina_market_page=新浪沪深全市场分页快照；"
            "tencent_overseas=腾讯公开接口批量港股/美股快照（单次最多 50 只同市场标的）。"
        ),
    )
    refresh: bool = False

    @model_validator(mode="after")
    def validate_quote_target(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        if self.view == "tencent_overseas":
            if not self.assets:
                raise ValueError("quote_target_required")
            if (
                self.windcode is not None
                or self.begin is not None
                or self.end is not None
                or self.exchange is not None
                or self.board is not None
                or self.page is not None
                or self.indexes is not None
            ):
                raise ValueError("unsupported_overseas_quote")
            return self
        if self.assets and len(self.assets) > 20:
            raise ValueError("invalid_asset_count")
        if self.view == "sina_market_page":
            return self
        has_pool = self.exchange is not None or self.board is not None or self.page is not None
        if not self.assets and not self.windcode and not has_pool:
            raise ValueError("quote_target_required")
        return self


class StockKline(TaskArguments):
    price_source: Literal["auto", "ext_gjresearch", "global_indices", "nasdaq", "cboe"] = Field(
        default="auto", description="港美股不复权日线来源，Nasdaq/Cboe 仅美股。指定来源不回退。"
    )
    asset: str | None = None
    windcode: str | None = None
    view: Literal["history", "sina_recent", "tencent_qfq_recent"] = Field(
        default="history",
        description="history=标准日期区间日线；sina_recent=新浪近端原生样本；tencent_qfq_recent=腾讯近端前复权原生样本。",
    )
    start_date: str | None = Field(default=None, description="history 必填，YYYY-MM-DD。")
    begin_date: str | None = Field(default=None, description="兼容起始日，yyyyMMdd 或 YYYY-MM-DD。")
    end_date: str | None = Field(default=None, description="history 必填，YYYY-MM-DD。")
    frequency: Literal["daily"] = "daily"
    period: str | None = Field(default=None, description="周期代码，如 1/3/5/6/7/10/11/12。")
    adjustment: Literal["none", "qfq", "hfq"] = Field(
        default="none", description="仅 history 使用：none 不复权 / qfq 前复权 / hfq 后复权。"
    )
    aftime: Literal["0", "1"] | None = None
    issusp: Literal["0", "1"] | None = None
    afdate: str | None = None
    count: int | None = Field(default=None, ge=-999, le=999, description="近端样本或条数限制。")

    @model_validator(mode="after")
    def validate_kline_target(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        if not self.asset and not self.windcode:
            raise ValueError("asset_or_windcode_required")
        return self


class StockProfile(TaskArguments):
    asset: str | None = None
    windcode: str | None = None
    dataset: Literal["profile", "operations"] = Field(
        default="profile", description="profile=公司概况，operations=境内经营要点。"
    )

    @model_validator(mode="after")
    def validate_profile_target(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        if not self.asset and not self.windcode:
            raise ValueError("asset_or_windcode_required")
        return self


class StockFinancials(TaskArguments):
    asset: str | None = None
    windcode: str | None = None
    dataset: Literal[
        "summary",
        "income_statement",
        "balance_sheet",
        "profitability",
        "cash_flow",
        "ratios",
        "financial_highlights",
        "indicators",
    ] = Field(
        default="summary",
        description="financial_highlights 为东财沪深 A 股主要指标原生分页；indicators 为多期财务指标。",
    )
    periods: list[str] | int | None = Field(
        default=None, description="港美股可传 1 至 20 期。financial_highlights 禁传。"
    )
    period: Literal["annual", "quarter"] = Field(
        default="annual", description="financial_highlights 禁传；美股默认 annual。"
    )
    statements: list[str] | None = Field(
        default=None, description="可选显式财务报表列表。港美股每次限一张表。"
    )
    page: int | None = Field(
        default=None, ge=1, le=9999, description="仅 financial_highlights 可传，默认 1。"
    )

    @model_validator(mode="after")
    def validate_financials_target(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        if not self.asset and not self.windcode:
            raise ValueError("asset_or_windcode_required")
        return self


class StockHoldersEvents(TaskArguments):
    asset: str | None = None
    windcode: str | None = None
    code: str | None = None
    dataset: Literal[
        "latest_count",
        "count_history",
        "latest_top10_summary",
        "latest_top10_details",
        "historical_top10_free_float",
        "events",
    ] = Field(
        default="latest_top10_summary",
        description="股东户数/前十大股东/历史前十大流通股东，或 events（停复牌与分红送转事件）。",
    )
    page: int | None = Field(default=None, ge=1, le=9999)
    start_date: str | None = None
    end_date: str | None = None

    @model_validator(mode="after")
    def require_target(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        if not (self.asset or self.windcode or self.code):
            raise ValueError("asset_or_windcode_required")
        return self


class StockFlowMargin(TaskArguments):
    asset: str = Field(description="带 .SH/.SZ/.BJ 后缀的沪深京股票代码。")
    dataset: Literal["fund_flow", "margin_trading"] = Field(
        default="fund_flow", description="fund_flow=个股资金流向；margin_trading=融资融券。"
    )
    start_date: str
    end_date: str


class StockBoard(TaskArguments):
    dataset: Literal[
        "limit_up_pool",
        "broken_limit_pool",
        "limit_down_pool",
        "prev_limit_up_pool",
        "billboard",
        "daily_billboard",
    ] = Field(
        description=(
            "limit_up_pool=东财指定交易日涨停池；broken_limit_pool=炸板池；"
            "limit_down_pool=跌停池；prev_limit_up_pool=昨日涨停今日表现；"
            "billboard=东财个股龙虎榜；daily_billboard=指定交易日全市场龙虎榜。"
        )
    )
    date: str | None = Field(
        default=None,
        description=(
            "limit_up_pool / broken_limit_pool / limit_down_pool / prev_limit_up_pool / "
            "daily_billboard 必填，格式 YYYY-MM-DD。"
        ),
    )
    asset: str | None = Field(
        default=None, description="billboard 必填，如 600519.SH。其余数据集不接受 asset。"
    )
    page: int = Field(
        default=1, ge=1, le=9999, description="billboard / daily_billboard 分页页码。"
    )
    page_size: int | None = Field(
        default=None,
        ge=1,
        le=200,
        description="仅 daily_billboard 可选，默认 100，最大 200。",
    )

    @model_validator(mode="after")
    def validate_board_args(self):
        date_datasets = {
            "limit_up_pool",
            "broken_limit_pool",
            "limit_down_pool",
            "prev_limit_up_pool",
            "daily_billboard",
        }
        if self.dataset in date_datasets:
            if not self.date:
                err = (
                    "limit_up_date_required"
                    if self.dataset == "limit_up_pool"
                    else f"{self.dataset}_date_required"
                )
                raise ValueError(err)
            if self.asset is not None:
                raise ValueError(f"{self.dataset}_asset_unsupported")
        if self.dataset == "billboard" and not self.asset:
            raise ValueError("billboard_asset_required")
        if self.page_size is not None and self.dataset != "daily_billboard":
            raise ValueError("page_size_unsupported")
        return self


class StockConsensus(TaskArguments):
    view: Literal["expect", "rating", "analyst", "interaction", "investor"] = Field(
        default="expect",
        description=(
            "expect=卖方一致预期/盈利预测（asset 或未传 asset 时的 query 须为单个六位代码，可带 .SH、.SZ 或 .BJ，不支持港美股）"
            "；rating=评级与目标价变动；analyst=分析师档案；interaction=互动易问答；investor=调研纪要。"
        ),
    )
    asset: str | None = Field(default=None, description="股票代码（如 600519.SH 或 600519）。")
    query: str | None = Field(default=None, max_length=256, description="搜索关键字或分析师姓名。")
    brokers: str | None = Field(default=None, max_length=256, description="券商名称筛选。")
    analyst_id: str | None = Field(default=None, max_length=64, description="知丘分析师 ID。")
    start_date: str | None = None
    end_date: str | None = None
    limit: int = Field(default=20, ge=1, le=50)

    @model_validator(mode="after")
    def require_consensus_target(self):
        if self.view == "expect":
            # The provider sends one six-digit code. Never substitute a keyword for an asset.
            target = (self.asset if self.asset is not None else self.query or "").strip().upper()
            if not re.fullmatch(r"[0-9]{6}(?:\.(?:SH|SZ|BJ))?", target):
                raise ValueError("stock_code_required_for_expect")
            if target.endswith((".SH", ".SZ")):
                stock_identity(target)
            elif target.endswith(".BJ") and not re.fullmatch(
                r"(?:920|[48][0-9]{2})[0-9]{3}\.BJ", target
            ):
                raise ValueError("invalid_asset")
        if not (self.asset or self.query or self.analyst_id):
            raise ValueError("consensus_target_required")
        return self


class StockRiskMetrics(TaskArguments):
    asset: str | None = None
    windcode: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    question: str | None = Field(default=None, max_length=500)
    lang: Literal["中文", "English"] = "中文"

    @model_validator(mode="after")
    def require_risk_target(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        has_q = isinstance(self.question, str) and bool(self.question.strip())
        if not has_q and not (self.asset or self.windcode):
            raise ValueError("question_or_target_required")
        return self


# ---------------------------------------------------------------------------
# 2. fund_data (3 tools)
# ---------------------------------------------------------------------------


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


class FundDetail(TaskArguments):
    code: str | None = Field(default=None, pattern=r"^[0-9]{6}$")
    asset: str | None = Field(default=None, max_length=32, description="支持 510300.SH/000001.OF。")
    windcode: str | None = Field(default=None, max_length=32)
    dataset: Literal["profile", "nav", "distributions", "holdings"] = Field(
        default="profile",
        description="profile=基金档案/管理人/费率；nav=历史净值；distributions=分红拆分；holdings=定期重仓持仓。",
    )
    start_date: str | None = None
    end_date: str | None = None
    year: int | None = Field(default=None, ge=1990)
    limit: int = Field(default=30, ge=1, le=100)

    @model_validator(mode="after")
    def validate_fund_target(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        if not (self.code or self.asset or self.windcode):
            raise ValueError("fund_code_or_windcode_required")
        return self


# ---------------------------------------------------------------------------
# 3. index_data (5 tools)
# ---------------------------------------------------------------------------


class IndexQuote(TaskArguments):
    index: str | None = Field(
        default=None,
        description="沪深指数（000/93.SH、399.SZ）、全球指数代码（SSE/SP500/HSI/HSTECH/STAR_ALL/HXC/FTSE_A50/USDCNH/COMEXGC/DXY）或目录中的 .HI/.GI 指数。",
    )
    windcode: str | None = None
    assets: list[str] | None = Field(default=None, min_length=1, max_length=20)
    index_set: (
        Literal["core-v1", "terminal-v2", "global-v1", "global-extended-v1", "macro-tape-v1"] | None
    ) = Field(
        default=None,
        description="批量指数看板集合（core-v1/terminal-v2/global-v1/global-extended-v1/macro-tape-v1）。",
    )
    begin: str | None = Field(default=None, description="传 begin/end 时取沪深指数分时。")
    end: str | None = None
    fields: list[str] | None = None
    indexes: str | list[str] | None = None
    refresh: bool = False

    @model_validator(mode="after")
    def validate_index_quote(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        has_single = bool(self.index or self.windcode)
        has_batch = bool(self.index_set or self.assets)
        if not has_single and not has_batch:
            raise ValueError("index_quote_target_required")
        if (has_batch and has_single) or (self.assets and self.index_set):
            raise ValueError("conflicting_index_targets")
        if any(
            _OVERSEAS_INDEX.fullmatch(item) or item in _ALL_GLOBAL_QUOTE_IDS
            for item in self.assets or []
        ):
            raise ValueError("global_index_single_or_set_required")
        if (
            self.index is not None
            and not _CN_INDEX_QUOTE_PATTERN.fullmatch(self.index)
            and not _OVERSEAS_INDEX.fullmatch(self.index)
            and self.index not in _ALL_GLOBAL_QUOTE_IDS
        ):
            raise ValueError("invalid_index_identity")
        if (
            self.windcode is not None
            and not self.indexes
            and not _CN_INDEX_QUOTE_PATTERN.fullmatch(self.windcode)
            and not _OVERSEAS_INDEX.fullmatch(self.windcode)
            and self.windcode not in _ALL_GLOBAL_QUOTE_IDS
        ):
            raise ValueError("invalid_index_identity")
        if (self.index in _ALL_GLOBAL_QUOTE_IDS or self.windcode in _ALL_GLOBAL_QUOTE_IDS) and (
            self.begin is not None or self.end is not None
        ):
            raise ValueError("global_index_intraday_unsupported")
        return self


class IndexKline(TaskArguments):
    index: str | None = Field(
        default=None,
        description="沪深指数、全球指数代码或目录中的 .HI/.GI 指数，如 000300.SH / SP500 / HSI。",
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
            and not _OVERSEAS_INDEX.fullmatch(self.index)
            and self.index not in (_GLOBAL_INDEX_IDS | _EXTENDED_GLOBAL_INDEX_IDS)
        ):
            raise ValueError("invalid_index_identity")
        return self


class IndexConstituents(TaskArguments):
    index: str = Field(description="指数代码，如 HSI、SP500 或目录中的 .HI/.GI 指数。")
    as_of: str | None = Field(
        default=None, description="成分有效日，非信息可得时点。缺历史时拒绝替代。"
    )
    view: Literal["members", "weights", "changes", "retrospective", "etf_reference"] = "members"
    fund: Literal["SPY", "IVV", "VOO", "QQQ", "DIA", "IWM"] | None = Field(
        default=None, description="仅 etf_reference 必填。基金前十持仓参考，非指数成分或权重。"
    )
    page: int = Field(default=1, ge=1, le=9999)
    page_size: int = Field(default=100, ge=1, le=500)

    @model_validator(mode="after")
    def validate_index(self):
        if self.view == "etf_reference":
            from .providers_openbb import ETF_REFERENCES

            if self.as_of is not None or self.fund not in ETF_REFERENCES.get(self.index, ()):
                raise ValueError("invalid_etf_reference")
        elif self.fund is not None:
            raise ValueError("unexpected_fund")
        if self.view == "retrospective" and not self.as_of:
            raise ValueError("effective_date_required")
        if not (
            self.index in _GLOBAL_INDEX_IDS
            or _OVERSEAS_INDEX.fullmatch(self.index)
            or _CN_INDEX_PATTERN.fullmatch(self.index)
        ):
            raise ValueError("invalid_index_identity")
        return self


class IndexProfile(TaskArguments):
    dataset: Literal["boards", "members", "flows", "basicinfo", "technicals"] | None = Field(
        default=None,
        description="boards=行业/概念板块列表；members=板块成分股；flows=板块资金流；basicinfo=指数档案；technicals=指数技术指标。",
    )
    index: str | None = None
    windcode: str | None = None
    kind: Literal["industry", "concept"] | None = None
    period: Literal["today", "5d", "10d"] | None = None
    board_id: str | None = Field(default=None, pattern=r"^BK[0-9]{4,6}$")

    @model_validator(mode="after")
    def require_profile_target(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        if not any(
            v is not None
            for v in (self.index, self.windcode, self.kind, self.board_id, self.period)
        ):
            raise ValueError("index_profile_target_required")
        return self


# ---------------------------------------------------------------------------
# 4. bond_data (3 tools)
# ---------------------------------------------------------------------------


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


class BondIssuerFinancials(TaskArguments):
    asset: str | None = None
    windcode: str | None = None
    code: str | None = None
    dataset: Literal["bond_issuer_info", "bond_financial_data"] = Field(
        default="bond_issuer_info",
        description="bond_issuer_info=发债主体基本资料；bond_financial_data=发债主体财务数据。",
    )
    start_date: str | None = None
    end_date: str | None = None
    question: str | None = Field(default=None, max_length=500)
    lang: Literal["中文", "English"] = "中文"

    @model_validator(mode="after")
    def require_bond_issuer_target(self):
        if self.windcode is not None:
            _single_windcode(self.windcode)
        has_q = isinstance(self.question, str) and bool(self.question.strip())
        if not has_q and not (self.asset or self.windcode or self.code):
            raise ValueError("question_or_target_required")
        return self


# ---------------------------------------------------------------------------
# 5. financial_docs (7 tools)
# ---------------------------------------------------------------------------


class SearchAnnouncements(TaskArguments):
    view: Literal["disclosure_list", "disclosure_body", "zhiqiu", "gangtise"] = Field(
        default="disclosure_list",
        description="disclosure_list 按股票分页时不支持关键词或日期，仅传关键词走知丘。disclosure_body=东财正文。zhiqiu=知丘公告，代码限沪深 A 股。gangtise=岗底斯公告。",
    )
    asset: str | None = Field(default=None, description="沪深 A 股代码，如 600519.SH。")
    query: str | None = Field(default=None, max_length=256, description="公告标题或关键词。")
    page: int | None = Field(default=None, ge=1, le=9999)
    article_id: str | None = Field(
        default=None,
        pattern=r"^[A-Z]{1,4}[0-9]{8,30}$",
        description="东财公告编号（传此项自动读取正文）。",
    )
    start_date: str | None = None
    end_date: str | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=50)

    @model_validator(mode="after")
    def require_announcement_target(self):
        if self.article_id:
            return self
        if self.view == "disclosure_body":
            raise ValueError("article_id_required")
        if self.view == "zhiqiu" and self.asset is not None:
            try:
                cn_stock_identity(self.asset)
            except ProviderError:
                raise ValueError("invalid_asset") from None
        if (
            self.view == "disclosure_list"
            and self.asset
            and (self.start_date is not None or self.end_date is not None or self.query is not None)
        ):
            raise ValueError("disclosure_list_filter_unsupported")
        has_q = isinstance(self.query, str) and bool(self.query.strip())
        if not self.asset and not has_q:
            raise ValueError("query_or_asset_required")
        return self


class FinancialNews(TaskArguments):
    query: str | None = Field(default=None, max_length=256)
    asset: str | None = Field(
        default=None,
        description="沪深 A 股代码。中国证券网按六位代码匹配文本，其他来源走 Golddata。",
    )
    channel: str | None = Field(
        default=None, min_length=1, max_length=64, description="中国证券网归档频道全名。"
    )
    start_date: str | None = Field(default=None, description="中国证券网归档起始日期，含当日。")
    end_date: str | None = Field(default=None, description="中国证券网归档截止日期，含当日。")
    content_type: Literal["all", "news", "flash"] = Field(
        default="all",
        description="中国证券网归档类型，all 合并新闻和快讯，news 仅新闻，flash 仅快讯。",
    )
    source: Literal["auto", "zhiqiu", "golddata", "cnstock"] = Field(
        default="auto",
        description="auto=公开快讯/个股资讯自动路由；zhiqiu=知丘重要新闻/舆情；golddata=个股资讯。cnstock=中国证券网本地新闻和快讯归档。",
    )
    negative_only: bool = Field(default=False, description="仅筛选负面舆情（路由至知丘）。")
    top_k: int | None = Field(default=None, ge=1, le=100)
    limit: int = Field(default=30, ge=1, le=100, description="返回条数（1–100）。")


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
        "zhiqiu_event",
        "zhiqiu_morning",
        "zhiqiu_concept_daily",
        "zhiqiu_hot_search",
    ]
    impact: Literal["all", "medium_high", "high"] = "medium_high"
    query: str | None = Field(default=None, max_length=256, description="知丘情报流可选关键词。")
    days: int | None = Field(default=None, ge=1, le=30, description="知丘热搜/事件回溯天数。")
    limit: int = Field(default=20, ge=1, le=50)
    offset: int = Field(default=0, ge=0, le=100000)
    cursor: str | None = Field(default=None, max_length=256)
    code: str | None = Field(default=None, pattern=r"^[0-9]{6}$")
    event_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,160}$")
    report_id: str | None = Field(default=None, pattern=r"^[A-Za-z0-9_-]{1,160}$")


class SearchResearchReports(TaskArguments):
    source: Literal["zhiqiu", "gangtise"] = Field(
        default="zhiqiu",
        description="zhiqiu=知丘 184 家券商卖方研报（默认，支持原版 PDF 编号）；gangtise=岗底斯内资研报。",
    )
    query: str | None = Field(default=None, max_length=256, description="研报关键词/主题。")
    asset: str | None = Field(default=None, description="股票代码（如 600519.SH）。")
    brokers: str | None = Field(default=None, max_length=256, description="券商名称过滤（知丘）。")
    negative_only: bool = Field(default=False, description="仅看偏负面观点（知丘）。")
    start_date: str | None = None
    end_date: str | None = None
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=20, ge=1, le=50)

    @model_validator(mode="after")
    def require_report_target(self):
        has_q = isinstance(self.query, str) and bool(self.query.strip())
        if not (has_q or self.asset or self.brokers):
            raise ValueError("report_query_or_asset_required")
        if self.source == "gangtise" and not (self.asset and self.start_date and self.end_date):
            raise ValueError("gangtise_report_requires_asset_and_dates")
        return self


class ReadResearchReport(TaskArguments):
    report_id: str = Field(
        min_length=1, max_length=160, description="研报编号或知丘 attach_obj_id。"
    )
    source: Literal["zhiqiu", "gjresearch"] = Field(
        default="zhiqiu",
        description="zhiqiu=知丘研报详情/原版 PDF/DocQA 智能问答/图表；gjresearch=国金研报全文。",
    )
    view: Literal["detail", "pdf", "docqa", "chart", "comment"] = Field(
        default="detail",
        description="仅 source='zhiqiu' 使用：detail=正文详情；pdf=下载原版 PDF；docqa=研报 AI 问答；chart=研报图表；comment=点评。",
    )
    question: str | None = Field(
        default=None, max_length=500, description="view='docqa' 时向知丘 AI 提问。"
    )
    report_source: Literal["domestic", "foreign"] = Field(
        default="domestic",
        description="仅 source='gjresearch' 使用：domestic 全文或 foreign 摘要。",
    )


class EarningsTranscript(TaskArguments):
    source: Literal["auto", "zhiqiu", "public"] = Field(
        default="auto",
        description="auto=港美股 meeting 未传 report_id 时尝试公开页面摘录，其他走知丘。public 仅支持 meeting 的 asset 和 limit。知丘可按关键词检索。",
    )
    view: Literal["meeting", "meeting_detail", "conf", "conf_calendar", "cast"] = Field(
        default="meeting",
        description="meeting=业绩会/路演纪要检索；meeting_detail=纪要全文；conf=会议列表；conf_calendar=会议日历，仅按 start_date 和 limit 查询。cast=播客。",
    )
    asset: str | None = Field(
        default=None, max_length=32, description="证券代码（如 600519.SH / AAPL.US / 00700.HK）。"
    )
    query: str | None = Field(default=None, max_length=256, description="会议/纪要搜索关键词。")
    report_id: str | None = Field(
        default=None, max_length=160, description="view='meeting_detail' 时的纪要编号。"
    )
    start_date: str | None = None
    end_date: str | None = None
    limit: int = Field(default=10, ge=1, le=50)

    @model_validator(mode="after")
    def require_transcript_target(self):
        if self.source == "public" and self.view != "meeting":
            raise ValueError("public_transcript_view_unsupported")
        if self.view == "conf_calendar" and any(
            value is not None for value in (self.asset, self.end_date, self.query, self.report_id)
        ):
            raise ValueError("conf_calendar_filter_unsupported")
        if self.view == "meeting_detail" and not self.report_id:
            raise ValueError("report_id_required_for_meeting_detail")
        if self.view not in {"conf", "conf_calendar"} and not (
            self.asset or self.query or self.report_id
        ):
            raise ValueError("transcript_target_required")
        return self


class SearchWechatArticles(TaskArguments):
    view: Literal["news", "news_detail", "auto_news", "imp_news", "focus"] = Field(
        default="news",
        description="news=投研公众号文章检索；news_detail=正文全文；auto_news=财经快讯；imp_news=重要新闻；focus=每日精选。",
    )
    query: str | None = Field(default=None, max_length=256)
    report_id: str | None = Field(
        default=None, max_length=160, description="view='news_detail' 时的文章编号。"
    )
    negative_only: bool = False
    start_date: str | None = None
    end_date: str | None = None
    limit: int = Field(default=20, ge=1, le=50)

    @model_validator(mode="after")
    def require_wechat_target(self):
        if self.view == "news_detail" and not self.report_id:
            raise ValueError("report_id_required_for_news_detail")
        if self.view != "focus" and not (self.query or self.report_id):
            raise ValueError("wechat_query_or_id_required")
        return self


# ---------------------------------------------------------------------------
# 6. economic_data (3 tools)
# ---------------------------------------------------------------------------


class EconomicSeries(TaskArguments):
    series: str | None = Field(
        default=None,
        max_length=64,
        description="标准宏观念序列：cn_cpi/cn_gdp/cn_pmi/cn_m2/us_dff/us_dgs10/us_cpi/us_unrate/us_sofr/us_tga/world_cpi。",
    )
    start_date: str | None = None
    end_date: str | None = None
    metricIdsStr: str | None = Field(default=None, max_length=500, description="Wind EDB 指标 ID。")
    beginDate: str | None = None
    endDate: str | None = None
    freq: str | None = Field(default=None, max_length=16)
    magnitude: str | None = Field(default=None, max_length=16)
    currency: str | None = Field(default=None, max_length=16)
    source: str | None = Field(
        default=None, pattern=r"^[a-z0-9_]{1,64}$", description="官方外部宏观数据源 ID。"
    )
    dataset: str | None = Field(default=None, max_length=128)
    arguments_json: str | dict | None = Field(default=None, max_length=16384)

    @model_validator(mode="after")
    def require_economic_target(self):
        has_series = bool(self.series and self.start_date and self.end_date)
        has_edb = isinstance(self.metricIdsStr, str) and bool(self.metricIdsStr.strip())
        has_ext = bool(self.source and self.dataset)
        if not (has_series or has_edb or has_ext):
            raise ValueError("economic_data_target_required")
        for key in ("beginDate", "endDate", "start_date", "end_date"):
            val = getattr(self, key)
            if val is not None:
                _normalize_date(val)
        return self


class EconomicCalendar(TaskArguments):
    start_date: str | None = None
    end_date: str | None = None
    scope: Literal["forexfactory", "official_schedule", "trading_economics", "china_calendar"] = (
        "forexfactory"
    )
    source_id: (
        Literal[
            "fed_fomc",
            "bls_cpi",
            "bls_jobs",
            "cn_macro_lpr",
            "cn_industry_summit",
            "cn_ipo_schedule",
        ]
        | None
    ) = None

    @model_validator(mode="after")
    def validate_calendar_scope(self):
        if self.scope == "forexfactory":
            if not self.start_date or not self.end_date:
                raise ValueError("calendar_dates_required")
        elif self.scope == "official_schedule":
            if self.source_id not in {"fed_fomc", "bls_cpi", "bls_jobs"}:
                raise ValueError("official_schedule_source_id_required")
        elif (
            self.scope == "china_calendar"
            and self.source_id is not None
            and self.source_id not in {"cn_macro_lpr", "cn_industry_summit", "cn_ipo_schedule"}
        ):
            raise ValueError("china_calendar_source_id_invalid")
        return self


class MacroAllocationSignals(TaskArguments):
    view: Literal[
        "six_cycle",
        "usd_liquidity",
        "foreign_sentiment",
        "multi_asset",
        "implied_cycle",
        "timing",
        "modules",
        "gold_daily",
        "gold_events",
        "gold_kline",
    ] = Field(
        default="six_cycle",
        description="国盛六周期/美元流动性/外资情绪/多资产配置/隐含周期/择时，或华源黄金择时（gold_daily/gold_events/gold_kline）。",
    )
    cycle_type: str | None = None
    entity: str | None = None
    metrics: str | None = None
    trade_date: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    cursor: str | None = None
    limit: int | None = None


# ---------------------------------------------------------------------------
# 7. analytics_data (3 tools — Option 1A)
# ---------------------------------------------------------------------------


class DatabaseSchema(TaskArguments):
    database: str | None = Field(default=None, min_length=1, max_length=128)
    table: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def validate_schema_scope(self):
        if self.table and not self.database:
            raise ValueError("database_required_for_table")
        return self


class QueryDatabaseTable(TaskArguments):
    database: str = Field(min_length=1, max_length=128)
    table: str = Field(min_length=1, max_length=128)
    columns: list[str] = Field(min_length=1, max_length=200)
    filters: list[TableFilter] | None = Field(default=None, max_length=20)
    order_by: list[TableOrder] | None = Field(default=None, max_length=5)
    offset: int = Field(default=0, ge=0, le=100000)
    limit: int = Field(default=100, ge=1, le=5000)


class QueryExternalDataset(TaskArguments):
    source: Literal[
        "ext_daole",
        "ext_gjresearch",
        "ext_finance_mcp",
        "ext_alphadesk",
        "zhiqiu_reports",
        "zhiqiu_wechat",
        "zhiqiu_transcript",
    ] = Field(description="已配置的受管外部数据源 ID。")
    dataset: str = Field(min_length=1, max_length=128, description="目标数据源内的原生数据集名称。")
    arguments_json: str | dict | None = Field(
        default=None, max_length=16384, description="数据集原生参数字典或 JSON 字符串。"
    )


# ---------------------------------------------------------------------------
# 8. derivatives_data (5 tools)
# ---------------------------------------------------------------------------


class FuturesKline(TaskArguments):
    asset: str = Field(min_length=1, max_length=64, description="期货合约代码或主力代码。")
    start_date: str | None = None
    end_date: str | None = None
    limit: int = Field(default=200, ge=1, le=500)


class FuturesPositions(TaskArguments):
    asset: str = Field(min_length=1, max_length=64, description="期货合约代码。")
    start_date: str | None = None
    end_date: str | None = None
    limit: int = Field(default=200, ge=1, le=500)


class OptionChain(TaskArguments):
    underlying: str | None = Field(default=None, max_length=64, description="期权标的或合约代码。")
    trade_date: str | None = Field(default=None, description="交易日 YYYY-MM-DD。")
    dataset: Literal["option_chain", "option_iv"] = "option_chain"
    limit: int = Field(default=200, ge=1, le=500)


class CommoditySpot(TaskArguments):
    asset: str | None = Field(
        default=None,
        max_length=64,
        description="大宗商品或黄金现货代码（如 XAUUSD/XAGUSD/WTI/BRENT/LMECU/AU9999/AUTD/SHAU/PT9995）。",
    )
    source: Literal["auto", "ext_global_commodity", "ext_gjresearch", "mysql"] = Field(
        default="auto",
        description="auto=按品种自动路由（国际现货走公开源、伦敦金现可回退华源MySQL、上金所走国金）；也可显式指定来源。",
    )
    start_date: str | None = None
    end_date: str | None = None
    limit: int = Field(default=200, ge=1, le=500)


class CommodityFundamentals(TaskArguments):
    dataset: Literal["fred_commodity", "worldbank_pink_sheet", "cftc_disaggregated"] = (
        "fred_commodity"
    )
    commodity: str | None = Field(default=None, max_length=64, description="商品名称或代码。")
    indicator: str | None = Field(
        default=None,
        max_length=64,
        description="官方指标编号（如 CRUDE_BRENT/CRUDE_WTI/COPPER/IRON_ORE 或 FRED 序列号）。",
    )
    start_date: str | None = None
    end_date: str | None = None
    limit: int = Field(default=100, ge=1, le=500)


# ---------------------------------------------------------------------------
# 9. industry_alt_data (3 tools)
# ---------------------------------------------------------------------------


class IndustryChainMetrics(TaskArguments):
    source: Literal["tech_industry", "zhiqiu"] = Field(
        default="tech_industry",
        description="tech_industry=AI/半导体七层供应链景气度；zhiqiu=知丘产业链图谱与概念股。",
    )
    view: Literal["graph", "product_stocks", "hot_products"] = Field(
        default="graph",
        description="仅 source='zhiqiu' 使用：graph=产业链图谱；product_stocks=细分产品概念股；hot_products=热门产业链产品。",
    )
    metric: str = Field(
        default="semi_ip",
        min_length=2,
        max_length=40,
        description="仅 source='tech_industry' 使用（如 semi_ip/computer_ip/elec_orders/semi_ppi/data_center_const）。",
    )
    query: str | None = Field(default=None, max_length=128, description="知丘产业链实体或产品名。")
    product: str | None = Field(default=None, max_length=128, description="细分产品名称。")
    start_date: str | None = None
    end_date: str | None = None
    limit: int = Field(default=200, ge=1, le=500)


class PredictionMarketOdds(TaskArguments):
    dataset: Literal["markets", "events"] = "markets"
    category: str | None = Field(
        default=None, max_length=64, description="主题或标签（如 macro/fed/earnings）。"
    )
    query: str | None = Field(default=None, max_length=120)
    limit: int = Field(default=50, ge=1, le=200)


class GlobalFundFlows(TaskArguments):
    dataset: Literal["weekly_flows"] = "weekly_flows"
    limit: int = Field(default=50, ge=1, le=200)


# ---------------------------------------------------------------------------
# 10. quant_factor_data (5 tools — vendor-neutral unified Huayuan + Guosheng)
# ---------------------------------------------------------------------------


class SearchQuantFactors(TaskArguments):
    source: Literal["mysql", "gsdatabase"] = Field(
        default="mysql",
        description="mysql=华源金工 488 个 A 股因子目录；gsdatabase=国盛金工 L2 高频因子簇/合成信号/ETF 资金流因子目录。",
    )
    view: Literal["factor_list", "fc_list", "factor_meta", "fund_factor_list"] | None = Field(
        default=None, description="国盛因子目录视图（传入时自动路由至 gsdatabase）。"
    )
    query: str | None = None
    creator: str | None = None
    direction: int | None = None
    schema_name: str | None = None
    fc_name: str | None = None
    factor_type: Literal["financial", "trading", "barra"] | None = None
    factor_name: str | None = None
    limit: int | None = None


class QuantFactorValues(TaskArguments):
    source: Literal["auto", "mysql", "gsdatabase"] = Field(
        default="auto",
        description="auto=按 view 自动路由；mysql=华源因子值与 MFE 组合；gsdatabase=国盛高频因子与回测。",
    )
    view: Literal[
        "values",
        "mfe_portfolio",
        "mfe_profit",
        "mfe_turnover",
        "alpha_factor",
        "fc_factor",
        "legacy_factor",
        "fund_factor",
        "factor_performance",
        "factor_ic_daily",
        "factor_backtest_daily",
    ] = Field(
        default="values",
        description="华源视图：values/mfe_portfolio/mfe_profit/mfe_turnover；国盛视图：alpha_factor/fc_factor/legacy_factor/fund_factor/factor_performance/factor_ic_daily/factor_backtest_daily。",
    )
    factor_name: str | None = None
    factor_id: int | None = None
    index_name: str | None = None
    schema_name: str | None = None
    fc_name: str | None = None
    factor_type: Literal["financial", "trading", "barra"] | None = None
    factor_table: str | None = None
    universe: str | None = None
    group_id: str | None = None
    asset: str | None = None
    symbols: str | None = None
    trade_date: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    sort_order: Literal["desc", "asc"] = "desc"
    cursor: str | None = None
    limit: int | None = None


class RiskModel(TaskArguments):
    view: Literal[
        "info",
        "exposure",
        "return",
        "cov",
        "specific_return",
        "specific_risk",
        "barra_factor_return",
    ] = Field(
        default="exposure",
        description="华源 Barra CNE6（info/exposure/return/cov/specific_return/specific_risk）或国盛 Barra 因子收益（barra_factor_return）。",
    )
    asset: str | None = None
    factor_name: str | None = None
    category: str | None = None
    trade_date: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    cursor: str | None = None
    limit: int | None = None


class QuantPortfoliosSignals(TaskArguments):
    view: Literal[
        "ai_scores",
        "overview",
        "portfolio_list",
        "portfolio_performance",
        "portfolio_backtest_daily",
        "portfolio_holdings",
        "fund_portfolio_list",
        "fund_portfolio_performance",
        "fund_portfolio_backtest_daily",
        "fund_portfolio_holdings",
        "style",
        "industry",
        "style_latest",
        "industry_citic_latest",
        "industry_etf_latest",
    ] = Field(
        default="overview",
        description="ai_scores=华源深度学习 AI 打分；portfolio_*/fund_portfolio_*/overview=国盛指增与 ETF 轮动组合；style*/industry*=国盛风格与行业轮动图谱。",
    )
    model: Literal[
        "pred_alpha",
        "score_v4_new",
        "score_version5",
        "score_1d",
        "score_hk",
        "scores",
        "score_v4",
        "indextiming",
    ] = "pred_alpha"
    portfolio_name: str | None = None
    universe: str | None = None
    style: str | None = None
    industry_type: Literal["citic", "etf"] = "citic"
    industry: str | None = None
    asset: str | None = None
    symbols: str | None = None
    trade_date: str | None = None
    start_date: str | None = None
    end_date: str | None = None
    sort_order: Literal["desc", "asc"] = "desc"
    cursor: str | None = None
    limit: int | None = None


class SearchQuantPapers(TaskArguments):
    view: Literal["papers", "concepts", "graph", "gs_reports"] = Field(
        default="papers",
        description="papers/concepts/graph=华源 4,190 篇金工论文与知识图谱；gs_reports=国盛因子簇 PDF 研报清单。",
    )
    query: str | None = None
    domain: str | None = None
    market: str | None = None
    methodology: str | None = None
    paper_id: str | None = None
    node_type: str | None = None
    schema_name: str | None = Field(
        default=None,
        description="国盛因子簇库名（view=gs_reports 时必填，如 corr_alpha_set1）。",
    )
    factor_name: str | None = None
    sort_by: Literal["date", "citations"] = "date"
    limit: int | None = None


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
        # 1. stock_data (11 tools)
        (
            "search_assets",
            "search_assets",
            SearchAssets,
            "按名称、代码跨市场检索沪深京和港美股票及指数，按交易所或板块检索境内股票池，或按 asset_type='futures'/'options' 搜索期货与期权合约。",
        ),
        (
            "get_trading_calendar",
            "trading_calendar",
            TradingCalendar,
            "按 CN、HK 或 US 查询来源已发布的开市与休市日期，未知日历不能推断。",
        ),
        (
            "get_stock_quote",
            "market_snapshot",
            StockQuote,
            "按来源覆盖查询港美股快照（含腾讯免密钥批量港美快照 view=tencent_overseas），获取沪深 A 股单只/批量截面快照与估值指标、按交易所/板块分页快照、分时分钟线（begin/end），或新浪原生报价与全市场分页快照。",
        ),
        (
            "get_stock_kline",
            "market_bars",
            StockKline,
            "获取沪深 A 股（支持 none/qfq/hfq）、港股或美股历史日 K 线，及新浪/腾讯近端日线样本。",
        ),
        (
            "get_stock_profile",
            "company_profile",
            StockProfile,
            "查询沪深及港美上市公司基本档案、上市板块与东财 F10 概况及经营要点。",
        ),
        (
            "get_stock_financials",
            "financials",
            StockFinancials,
            "获取 A 股、港股或美股财务报表、多期指标及东财沪深 A 股主要财务指标分页。",
        ),
        (
            "get_stock_holders_events",
            "market_activity",
            StockHoldersEvents,
            "获取股东户数及历史变化、最新/历史前十大股东，以及停复牌、分红送转等公司事件。",
        ),
        (
            "get_stock_flow_margin",
            "market_activity",
            StockFlowMargin,
            "获取沪深个股资金流向（fund_flow）与融资融券（margin_trading），窗口少于 60 天。",
        ),
        (
            "get_stock_board",
            "external_data",
            StockBoard,
            "获取东财沪深 A 股指定交易日涨停池（limit_up_pool）、炸板池（broken_limit_pool）、跌停池（limit_down_pool）、昨日涨停表现（prev_limit_up_pool）、全市场龙虎榜（daily_billboard）或个股龙虎榜（billboard）。",
        ),
        (
            "get_stock_consensus",
            "search_research",
            StockConsensus,
            "通过知丘获取卖方一致预期/盈利预测、券商评级变动、分析师档案、互动易问答与公司调研纪要。",
        ),
        (
            "get_stock_risk_metrics",
            "risk_metrics",
            StockRiskMetrics,
            "获取股票波动率、回撤、Beta 等风险度量（需已配置供应商）。",
        ),
        # 2. fund_data (3 tools)
        (
            "get_fund_quote",
            "fund_data",
            FundQuote,
            "获取公募基金最新净值/估值快照或场内 ETF 分钟行情。",
        ),
        (
            "get_fund_kline",
            "fund_data",
            FundKline,
            "获取公募基金历史净值走势或场内 ETF 日/分钟 K 线。",
        ),
        (
            "get_fund_detail",
            "fund_data",
            FundDetail,
            "获取公募基金基本档案/管理人/费率（profile）、历史净值（nav）、分红拆分（distributions）及定期重仓持仓（holdings）。",
        ),
        # 3. index_data (5 tools)
        (
            "get_index_quote",
            "index_data",
            IndexQuote,
            "获取沪深/全球单个指数最新快照、沪深指数分时（begin/end），或 core-v1/terminal-v2/global-v1 指数看板集合。",
        ),
        (
            "get_index_kline",
            "market_bars",
            IndexKline,
            "获取单个沪深指数或全球指数不复权历史日 K 线。",
        ),
        (
            "get_index_profile",
            "index_data",
            IndexProfile,
            "获取指数档案、东财行业/概念板块列表（boards）、板块成分股（members）及板块资金流向（flows）。",
        ),
        (
            "get_index_constituents",
            "external_data",
            IndexConstituents,
            "查询港股指数成分、调整或事后还原，另可显式查美股 ETF 前十持仓参考。无正式权重或 PIT。",
        ),
        (
            "get_industry_classification",
            "external_data",
            TaskArguments,
            "获取采用新浪分类的沪深行业分组原生列表。",
        ),
        # 4. bond_data (3 tools)
        (
            "get_bond_market_data",
            "bond_data",
            DomainNLOrStructured,
            "获取可转债/国债行情日线（公开可用）及债券行情与估值数据。",
        ),
        (
            "get_bond_basicinfo",
            "bond_data",
            DomainNLOrStructured,
            "获取债券基本档案、票面利率与到期条款（需已配置债券供应商）。",
        ),
        (
            "get_bond_issuer_financials",
            "bond_data",
            BondIssuerFinancials,
            "获取发债主体基本资料（bond_issuer_info）与主体财务数据（bond_financial_data）。",
        ),
        # 5. financial_docs (7 tools)
        (
            "search_announcements",
            "search_announcements",
            SearchAnnouncements,
            "统一检索上市公司公告与披露正文：默认走东财公开分页与正文，支持切换知丘公告或岗底斯公告。",
        ),
        (
            "get_financial_news",
            "search_news",
            FinancialNews,
            "获取实时财经电报与快讯、传 asset 读取个股关联资讯（Golddata），或切换知丘重要新闻与负面舆情筛选。显式选择中国证券网可查本地历史新闻或快讯。",
        ),
        (
            "get_intel_feed",
            "external_data",
            IntelFeed,
            "读取 Golddata 情报雷达/事件/快讯流，以及知丘重要事件、早报、题材日报与市场热搜。",
        ),
        (
            "search_research_reports",
            "search_research",
            SearchResearchReports,
            "检索卖方研究报告：默认走知丘 184 家券商研报库（返回原版 PDF 编号），也支持岗底斯内资研报。",
        ),
        (
            "read_research_report",
            "search_research",
            ReadResearchReport,
            "精读研报：支持知丘正文详情、原版 PDF 下载、DocQA 智能问答与图表抽取，以及国金研报全文/外资摘要。",
        ),
        (
            "get_earnings_transcript",
            "search_research",
            EarningsTranscript,
            "查询上市公司纪要与会议日历。港美股公开来源仅返回页面摘录，关键词和日期检索请指定知丘。",
        ),
        (
            "search_wechat_articles",
            "search_research",
            SearchWechatArticles,
            "通过知丘检索并读取投研公众号文章正文、每日精选、财经自动快讯及重要新闻。",
        ),
        # 6. economic_data (3 tools)
        (
            "get_economic_series",
            "factor_macro",
            EconomicSeries,
            "获取中国 CPI/GDP/PMI/M2、美国 FRED/NYFed SOFR/财政部 TGA、世界银行全球 CPI，以及 Wind EDB 或官方外部宏观数据集。",
        ),
        (
            "get_economic_calendar",
            "external_data",
            EconomicCalendar,
            "筛选 Forex Factory 跨市场经济事件、美联储 FOMC / 美国 BLS 官方发布日程或 Trading Economics 日历。",
        ),
        (
            "get_macro_allocation_signals",
            "quant_factor_data",
            MacroAllocationSignals,
            "获取国盛六周期、隐含周期、美元流动性、外资情绪、多资产配置择时信号，以及华源黄金七因子日度择时与伦敦金日 K。",
        ),
        # 7. analytics_data (3 tools — Option 1A)
        (
            "get_database_schema",
            "database_schema",
            DatabaseSchema,
            "探测受管只读 MySQL 数仓的数据库、数据表与列结构定义。",
        ),
        (
            "query_database_table",
            "table_query",
            QueryDatabaseTable,
            "受严格白名单与参数校验约束的只读 MySQL 单表查询。",
        ),
        (
            "query_external_dataset",
            "external_data",
            QueryExternalDataset,
            "受控调用道乐、国金金工、金融数据 MCP、知丘及本机 AlphaDesk 独有研究数据。用 catalog 查询数据集。",
        ),
        # 8. derivatives_data (5 tools)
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
        # 9. industry_alt_data (3 tools)
        (
            "get_industry_chain_metrics",
            "industry_alt_data",
            IndustryChainMetrics,
            "获取 AI 与半导体七层供应链景气度中观指标（免密钥），或切换知丘产业链图谱、细分产品概念股与热门产品。",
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
        # 10. quant_factor_data (5 tools)
        (
            "search_quant_factors",
            "quant_factor_data",
            SearchQuantFactors,
            "统一检索华源金工 488 个 A 股因子目录（mysql）与国盛金工 L2 高频因子簇/合成信号/ETF 资金流因子目录（gsdatabase）。",
        ),
        (
            "get_quant_factor_values",
            "quant_factor_data",
            QuantFactorValues,
            "统一查询华源 A 股因子取值与 MFE 组合（mysql），以及国盛高频 L2/传统/ETF 因子日度值、IC 与分组回测净值（gsdatabase）。",
        ),
        (
            "get_risk_model",
            "quant_factor_data",
            RiskModel,
            "查询华源 Barra CNE6 51 个风格与行业风险因子（暴露/收益/协方差/特质风险）及国盛 Barra 因子收益。",
        ),
        (
            "get_quant_portfolios_signals",
            "quant_factor_data",
            QuantPortfoliosSignals,
            "统一查询华源深度学习 AI 选股打分与指数择时，以及国盛 A 股指增/ETF 轮动组合持仓绩效与风格/行业轮动图谱。",
        ),
        (
            "search_quant_papers",
            "quant_factor_data",
            SearchQuantPapers,
            "检索华源 4,190 篇金工论文、概念标签与知识图谱，或国盛高频因子簇 PDF 研报清单。",
        ),
    )
}

TASK_TOOL_ARGUMENTS = {name: frozenset(task.schema.model_fields) for name, task in TASKS.items()}
validate_domains(tuple(TASKS))


_STOCK_SAMPLE_ROUTES = {
    "market_page": ("ext_sina", "cn-stock-market-page", {"page"}, set()),
    "daily_sample": ("ext_sina", "cn-stock-daily-sample", {"asset", "count"}, {"asset"}),
    "tencent_daily": ("ext_tencent", "cn-stock-qfq-daily", {"asset"}, {"asset"}),
    "tencent_overseas": ("ext_tencent", "overseas-stock-quote-batch", {"codes"}, {"codes"}),
    "sina_quote": ("ext_sina", "cn-stock-quote", {"asset"}, {"asset"}),
    "limit_up": ("ext_eastmoney", "stock-limit-up-pool", {"date"}, {"date"}),
    "broken_limit": ("ext_eastmoney", "stock-broken-limit-pool", {"date"}, {"date"}),
    "limit_down": ("ext_eastmoney", "stock-limit-down-pool", {"date"}, {"date"}),
    "prev_limit_up": ("ext_eastmoney", "stock-prev-limit-up-pool", {"date"}, {"date"}),
    "daily_billboard": (
        "ext_eastmoney",
        "stock-daily-billboard",
        {"date", "page", "page_size"},
        {"date"},
    ),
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
    "get_stock_board": ("ext_eastmoney",),
    "get_stock_profile": ("ext_eastmoney", "ext_gjresearch"),
    "get_index_constituents": ("ext_gjresearch", "openbb"),
    "get_stock_consensus": ("zhiqiu_reports", "zhiqiu_wechat", "zhiqiu_transcript"),
    "get_industry_classification": ("ext_sina",),
    "search_announcements": ("ext_eastmoney", "zhiqiu_reports", "ext_finance_mcp"),
    "get_intel_feed": ("ext_golddata_intel", "zhiqiu_reports", "zhiqiu_wechat"),
    "search_research_reports": ("zhiqiu_reports", "ext_finance_mcp"),
    "read_research_report": ("zhiqiu_reports", "ext_gjresearch"),
    "get_earnings_transcript": ("ext_earnings_transcripts", "zhiqiu_transcript", "zhiqiu_wechat"),
    "search_wechat_articles": ("zhiqiu_wechat",),
    "get_economic_calendar": ("ext_forexfactory", "ext_official_schedule", "ext_trading_economics"),
    "query_external_dataset": (
        "ext_daole",
        "ext_gjresearch",
        "ext_finance_mcp",
        "ext_alphadesk",
        "zhiqiu_reports",
        "zhiqiu_wechat",
        "zhiqiu_transcript",
    ),
    "get_commodity_fundamentals": ("ext_global_commodity",),
    "get_industry_chain_metrics": ("ext_tech_industry", "zhiqiu_reports"),
    "get_prediction_market_odds": ("ext_polymarket",),
    "get_global_fund_flows": ("ext_ici_fund_flows",),
}

_FUND_TOOL_DATASETS: dict[str, frozenset[str]] = {
    "get_fund_kline": frozenset({"nav", "kline"}),
    "get_fund_quote": frozenset({"nav", "quote"}),
    "get_fund_detail": frozenset({"nav", "profile", "distributions", "holdings"}),
}

_INDEX_TOOL_DATASETS: dict[str, frozenset[str]] = {
    "get_index_quote": frozenset(
        {
            "quotes",
            "daily_quotes",
            "price_indicators",
            "global-v1",
            "global-extended-v1",
            "macro-tape-v1",
        }
    ),
    "get_index_profile": frozenset({"boards", "members", "flows", "basicinfo", "technicals"}),
}

_GS_FACTOR_CATALOG_VIEWS = frozenset({"factor_list", "fc_list", "factor_meta", "fund_factor_list"})
_GS_FACTOR_VALUE_VIEWS = frozenset(
    {
        "alpha_factor",
        "fc_factor",
        "legacy_factor",
        "fund_factor",
        "factor_performance",
        "factor_ic_daily",
        "factor_backtest_daily",
    }
)
_GS_PORTFOLIO_VIEWS = frozenset(
    {
        "overview",
        "portfolio_list",
        "portfolio_performance",
        "portfolio_backtest_daily",
        "portfolio_holdings",
        "fund_portfolio_list",
        "fund_portfolio_performance",
        "fund_portfolio_backtest_daily",
        "fund_portfolio_holdings",
    }
)
_GS_ROTATION_VIEWS = frozenset(
    {"style", "industry", "style_latest", "industry_citic_latest", "industry_etf_latest"}
)
_GOLD_TIMING_VIEW_MAP = {
    "gold_daily": "daily",
    "gold_events": "events",
    "gold_kline": "gold_kline",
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

    if tool_name == "search_assets":
        return sorted(
            capability_sources("search_assets")
            | (capability_sources("derivatives_data") - {"mysql"})
        )

    if tool_name == "get_stock_kline":
        candidates = capability_sources("market_bars") | {
            _STOCK_SAMPLE_ROUTES["daily_sample"][0],
            _STOCK_SAMPLE_ROUTES["tencent_daily"][0],
            "openbb",
        }
        return sorted(candidates)

    if tool_name == "get_stock_quote":
        candidates = (
            capability_sources("market_snapshot")
            | capability_sources("market_intraday")
            | {_STOCK_SAMPLE_ROUTES["sina_quote"][0], _STOCK_SAMPLE_ROUTES["tencent_overseas"][0]}
        )
        return sorted(candidates)

    if tool_name == "get_stock_financials":
        candidates = capability_sources("financials") | {"ext_eastmoney", "openbb"}
        return sorted(candidates)

    if tool_name == "get_stock_holders_events":
        candidates = capability_sources(
            "market_activity", frozenset({"holder_data", "holder_details", "events"})
        ) | {"ext_eastmoney"}
        return sorted(candidates)

    if tool_name == "get_stock_flow_margin":
        return sorted(
            capability_sources("market_activity", frozenset({"fund_flow", "margin_trading"}))
        )

    if tool_name == "get_financial_news":
        return sorted(capability_sources("search_news") | {"ext_golddata"})

    if task.capability == "fund_data":
        tool_datasets = _FUND_TOOL_DATASETS[tool_name]
        candidates = set()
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
        if tool_name == "get_fund_quote":
            candidates |= capability_sources("market_intraday")
        elif tool_name == "get_fund_kline":
            candidates |= capability_sources("market_bars") - {"ext_gjresearch", "global_indices"}
        return sorted(candidates)

    if task.capability == "index_data":
        tool_datasets = _INDEX_TOOL_DATASETS[tool_name]
        candidates = capability_sources("index_data", tool_datasets)
        if tool_name == "get_index_quote":
            candidates |= capability_sources("market_intraday")
        return sorted(candidates)

    if tool_name == "get_index_kline":
        return sorted(capability_sources("market_bars"))

    if tool_name == "get_economic_series":
        candidates = capability_sources("factor_macro") | {
            "ext_fred",
            "ext_nyfed",
            "ext_treasury",
            "ext_worldbank",
        }
        return sorted(candidates)

    if tool_name == "get_bond_market_data":
        return sorted(capability_sources("bond_data") | capability_sources("market_bars"))

    if task.capability == "derivatives_data":
        if tool_name == "get_commodity_spot":
            return sorted(capability_sources("derivatives_data"))
        return sorted(capability_sources("derivatives_data") - {"mysql"})

    if task.capability == "quant_factor_data":
        return sorted(capability_sources("quant_factor_data") & {"mysql", "gsdatabase"})

    return sorted(capability_sources(task.capability))


def tool_availability_detail(tool_name: str, *, _catalog: dict | None = None) -> dict:
    """Derive deterministic 4-state availability metadata for one registered tool."""
    if tool_name not in TASKS:
        raise KeyError("unknown_business_tool")
    from .catalog import build_catalog

    static_catalog = _catalog or build_catalog(environ={}, connection_statuses={})
    sources_by_id = {source["id"]: source for source in static_catalog["sources"]}
    implemented_sources = _tool_implemented_sources(tool_name, static_catalog)
    # Portable documentation must not inherit the build host's loopback access.
    if _catalog is None and "ext_alphadesk" in implemented_sources:
        implemented_sources.remove("ext_alphadesk")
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
    """Return the deterministic DSH runtime tool manifest derived from TASKS."""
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
    """Return the ten-domain catalog with every registered tool and its metadata."""
    from .catalog import build_catalog

    selected = tuple(TASKS) if tool_names is None else tuple(tool_names)
    unknown = sorted(set(selected) - set(TASKS))
    if unknown:
        log.error("business_directory_tool_unknown", tools=",".join(unknown))
        raise ValueError("unknown_business_tool")
    if len(set(selected)) != len(selected):
        raise ValueError("duplicate_business_tool")
    static_catalog = build_catalog(environ={}, connection_statuses={})
    by_domain: dict[str, list[dict[str, object]]] = {item.id: [] for item in DOMAINS}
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
        stock_identity(asset, allow_bj=selected == "profile")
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
            elif selected == "tencent_overseas":
                params = {"codes": values["codes"]}
            elif selected in {"limit_up", "broken_limit", "limit_down", "prev_limit_up"}:
                day = values["date"]
                if date.fromisoformat(day).isoformat() != day:
                    raise ValueError("invalid_date_range")
                params = {"date": day.replace("-", "")}
            elif selected == "daily_billboard":
                day = values["date"]
                if date.fromisoformat(day).isoformat() != day:
                    raise ValueError("invalid_date_range")
                params = {
                    "trade_date": day,
                    "page": values.get("page", 1),
                    "page_size": values.get("page_size", 100),
                }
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


def _target_from(values: dict) -> str | None:
    return values.get("windcode") or values.get("asset") or values.get("code")


def _indexes_list(raw: str | list[str] | None) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        return [item.strip() for item in raw.split(",") if item.strip()]
    return [str(item).strip() for item in raw if str(item).strip()]


def _prepare_market_activity_params(
    params: dict,
    *,
    start: str | None,
    end: str | None,
    today: date | None = None,
) -> dict:
    """Validate and normalize market_activity windows, filling 30-day default for events."""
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
        if not start:
            end_day = date.fromisoformat(end) if end else anchor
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
        arguments_obj: dict[str, dict[str, str | int]]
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

    # Regional publisher IDs are for directory lookup only, including in mixed batches.
    if name.startswith("get_index_"):
        for field in ("index", "windcode", "assets", "indexes"):
            target = values.get(field, [])
            targets = target if isinstance(target, list) else [target]
            if any(".HSID" in item.upper() for item in targets):
                raise ValueError("directory_only_index")

    # Reject ambiguous identities before selecting a market-specific route.
    if name in {
        "get_stock_kline",
        "get_stock_profile",
        "get_stock_financials",
        "get_index_quote",
        "get_index_kline",
        "get_index_profile",
    }:
        symbol = values.get("asset") or values.get("index")
        if symbol and values.get("windcode", symbol) != symbol:
            raise ValueError("conflicting_asset_identity")

    # 1. stock_data
    if name == "search_assets":
        is_deriv = values.get("asset_type") in {"futures", "options"} or "underlying" in values
        if is_deriv:
            deriv_params = {
                k: v
                for k, v in values.items()
                if k in {"asset_type", "underlying", "exchange", "limit"} and v is not None
            }
            deriv_params["dataset"] = "search_derivatives"
            return request_id, BusinessQuery(
                capability="derivatives_data",
                source="ext_gjresearch",
                allow_fallback=False,
                parameters=deriv_params,
            )
        if values.get("exchange") or values.get("board"):
            pool_params = {
                k: values[k] for k in ("exchange", "board", "query", "limit") if k in values
            }
            return request_id, BusinessQuery(
                capability="search_assets",
                source="eastmoney_market",
                parameters=pool_params,
            )
        return request_id, BusinessQuery(
            capability="search_assets",
            source="auto" if values["market"] == "CN" else "ext_gjresearch",
            parameters=values,
        )

    if name == "get_trading_calendar" and values["market"] != "CN":
        return request_id, BusinessQuery(
            capability="trading_calendar", source="ext_gjresearch", parameters=values
        )

    if name == "get_stock_profile":
        target = values.get("asset") or values.get("windcode")
        assert target is not None
        if foreign := foreign_equity(target):
            if values["dataset"] != "profile":
                raise ValueError("unsupported_overseas_profile_dataset")
            return request_id, BusinessQuery(
                capability="company_profile",
                source="ext_gjresearch",
                parameters={"asset": foreign, "dataset": "profile"},
            )
        return request_id, _stock_external_query(
            name, values.get("dataset", "profile"), {"asset": target}
        )

    if name == "get_stock_board":
        board_ds = values.pop("dataset")
        pool_routes = {
            "limit_up_pool": "limit_up",
            "broken_limit_pool": "broken_limit",
            "limit_down_pool": "limit_down",
            "prev_limit_up_pool": "prev_limit_up",
        }
        if board_ds in pool_routes:
            return request_id, _stock_external_query(
                name, pool_routes[board_ds], {"date": values["date"]}
            )
        if board_ds == "daily_billboard":
            return request_id, _stock_external_query(
                name,
                "daily_billboard",
                {
                    "date": values["date"],
                    "page": values.get("page", 1),
                    "page_size": values.get("page_size", 100),
                },
            )
        return request_id, _stock_external_query(
            name, "billboard", {"asset": values["asset"], "page": values.get("page", 1)}
        )

    if name == "get_stock_consensus":
        view = values.pop("view")
        target_source = (
            "zhiqiu_wechat"
            if view == "interaction"
            else "zhiqiu_transcript" if view == "investor" else "zhiqiu_reports"
        )
        zq_params: dict[str, Any] = {"dataset": view}
        for k in ("asset", "query", "brokers", "analyst_id", "start_date", "end_date", "limit"):
            if k in values:
                zq_params[k] = values[k]
        return request_id, BusinessQuery(
            capability="search_research",
            source=target_source,
            allow_fallback=False,
            parameters=zq_params,
        )

    if name == "get_stock_risk_metrics":
        target = _target_from(values)
        if target and "." in target:
            stock_identity(target)
        params: dict[str, Any] = {}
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

    if name == "get_stock_holders_events":
        target = _target_from(values)
        assert target is not None
        selected = values.pop("dataset")
        values["asset"] = target
        values.pop("windcode", None)
        values.pop("code", None)
        if selected == "historical_top10_free_float":
            return request_id, _stock_external_query(
                name, "free_float_holders", {"asset": target, "page": values.get("page", 1)}
            )
        if selected == "events":
            stock_identity(target)
            ev_params = _prepare_market_activity_params(
                {"asset": target, "dataset": "events"}, start=start, end=end
            )
            return request_id, BusinessQuery(
                capability="market_activity", source="auto", parameters=ev_params
            )
        values["dataset"] = {
            "latest_count": "holder_count",
            "count_history": "holder_count_history",
            "latest_top10_summary": "holder_data",
            "latest_top10_details": "holder_details",
        }[selected]

    if name == "get_stock_flow_margin":
        stock_identity(values["asset"])
        flow_params = _prepare_market_activity_params(values, start=start, end=end)
        return request_id, BusinessQuery(
            capability="market_activity", source="auto", parameters=flow_params
        )

    # 3. index_data
    if name == "get_industry_classification":
        return request_id, _stock_external_query(name, "industry_classification", values)

    if name == "get_index_constituents":
        if values["view"] == "etf_reference":
            values.pop("view")
            log.info("datahub_etf_reference_query", fund=values["fund"])
            return request_id, BusinessQuery(
                capability="external_data",
                source="openbb",
                parameters={
                    "dataset": "etf_top_holdings",
                    "arguments_json": json.dumps({"params": values}),
                },
            )
        if "as_of" in values:
            values["as_of"] = _normalize_date(values["as_of"])
        log.info("datahub_index_constituents_query", view=values["view"], page=values["page"])
        return request_id, BusinessQuery(
            capability="external_data",
            source="ext_gjresearch",
            parameters={
                "dataset": "index_constituents",
                "arguments_json": json.dumps(values),
                "limit": values["page_size"],
            },
        )

    if name == "get_index_kline":
        target = values.get("index") or values.get("windcode")
        start_val = values.get("start_date") or values.get("begin_date")
        end_val = values.get("end_date")
        if not target or not start_val or not end_val or start_val > end_val:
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
        source = (
            "global_indices"
            if target in (_GLOBAL_INDEX_IDS | _EXTENDED_GLOBAL_INDEX_IDS)
            else "auto"
        )
        if _OVERSEAS_INDEX.fullmatch(target):
            source = "ext_gjresearch"
        if source == "ext_gjresearch" and (
            freq != "daily" or {"aftime", "issusp", "afdate", "count"} & values.keys()
        ):
            raise ValueError("global_index_daily_only")
        return request_id, BusinessQuery(capability="market_bars", source=source, parameters=params)

    if name == "get_index_quote":
        index_set = values.get("index_set")
        if index_set == "macro-tape-v1":
            return request_id, BusinessQuery(
                capability="index_data",
                source="global_indices",
                refresh=values["refresh"],
                parameters={"dataset": "macro_tape", "index_set": "global-extended-v1"},
            )
        if index_set in {"global-v1", "global-extended-v1"}:
            return request_id, BusinessQuery(
                capability="index_data",
                source="global_indices",
                refresh=values["refresh"],
                parameters={"dataset": "quotes", "index_set": index_set},
            )
        if index_set in {"core-v1", "terminal-v2"}:
            return request_id, BusinessQuery(
                capability="index_data",
                source="eastmoney_market",
                refresh=values["refresh"],
                parameters={"dataset": "price_indicators", "index_set": index_set},
            )
        if values.get("assets"):
            return request_id, BusinessQuery(
                capability="index_data",
                source="eastmoney_market",
                refresh=values["refresh"],
                parameters={"dataset": "price_indicators", "assets": values["assets"]},
            )
        target = values.get("index") or values.get("windcode")
        assert target is not None
        if _OVERSEAS_INDEX.fullmatch(target):
            if values.get("begin") or values.get("end"):
                raise ValueError("global_index_intraday_unsupported")
            params = {"dataset": "quotes", "index": target}
            fields = values.get("fields") or _indexes_list(values.get("indexes"))
            if fields:
                params["fields"] = fields
            return request_id, BusinessQuery(
                capability="index_data",
                source="ext_gjresearch",
                refresh=values["refresh"],
                parameters=params,
            )
        if values.get("indexes") or values.get("fields"):
            params = {"dataset": "price_indicators", "index": target}
            fields = values.get("fields") or _indexes_list(values.get("indexes"))
            if fields:
                params["fields"] = fields
            return request_id, BusinessQuery(
                capability="index_data",
                source="auto",
                refresh=values["refresh"],
                parameters=params,
            )
        if values.get("begin") or values.get("end"):
            if target in _ALL_GLOBAL_QUOTE_IDS:
                raise ValueError("global_index_intraday_unsupported")
            if not (values.get("begin") and values.get("end")):
                raise ValueError("intraday_window_required")
            return request_id, BusinessQuery(
                capability="market_intraday",
                source="auto",
                refresh=values["refresh"],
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
                refresh=values["refresh"],
                parameters={"dataset": "quotes", "index": target, "index_set": "global-v1"},
            )
        if target in _EXTENDED_GLOBAL_INDEX_IDS:
            return request_id, BusinessQuery(
                capability="index_data",
                source="global_indices",
                refresh=values["refresh"],
                parameters={
                    "dataset": "quotes",
                    "index": target,
                    "index_set": "global-extended-v1",
                },
            )
        if target in _SINA_MACRO_QUOTE_IDS:
            dataset = "sina_macro_quotes" if target in {"FTSE_A50", "USDCNH"} else "macro_tape"
            return request_id, BusinessQuery(
                capability="index_data",
                source="global_indices",
                refresh=values["refresh"],
                parameters={
                    "dataset": dataset,
                    "index": target,
                    "index_set": "global-extended-v1",
                },
            )
        if (
            _CSI_INDEX_PATTERN.fullmatch(target)
            or _CNI_INDEX_PATTERN.fullmatch(target)
            or _SSI_INDEX_PATTERN.fullmatch(target)
            or _SW_INDEX_PATTERN.fullmatch(target)
        ):
            today_cn = datetime.now(ZoneInfo("Asia/Shanghai")).date()
            start_cn = today_cn - timedelta(days=20)
            return request_id, BusinessQuery(
                capability="market_bars",
                source="auto",
                refresh=values["refresh"],
                parameters={
                    "asset": target,
                    "asset_type": "index",
                    "start_date": start_cn.isoformat(),
                    "end_date": today_cn.isoformat(),
                    "frequency": "daily",
                    "adjustment": "none",
                },
            )
        return request_id, BusinessQuery(
            capability="index_data",
            source="auto",
            refresh=values["refresh"],
            parameters={"index": target, "dataset": "quotes"},
        )

    if name == "get_index_profile":
        ds = values.get("dataset")
        if (values.get("index") or values.get("windcode")) and (
            {"board_id", "kind", "period"} & values.keys() or ds in {"boards", "flows"}
        ):
            raise ValueError("conflicting_index_targets")
        if ds == "members" and not values.get("board_id"):
            raise ValueError("board_id_required")
        if values.get("board_id") or ds == "members":
            return request_id, BusinessQuery(
                capability="index_data",
                source="eastmoney_market",
                parameters={
                    "dataset": "members",
                    "board_id": values["board_id"],
                    "kind": values.get("kind", "industry"),
                },
            )
        if ds == "flows" or values.get("period"):
            return request_id, BusinessQuery(
                capability="index_data",
                source="eastmoney_market",
                parameters={
                    "dataset": "flows",
                    "kind": values.get("kind", "industry"),
                    "period": values.get("period", "today"),
                },
            )
        if values.get("kind") or ds == "boards":
            return request_id, BusinessQuery(
                capability="index_data",
                source="eastmoney_market",
                parameters={"dataset": "boards", "kind": values.get("kind", "industry")},
            )
        target = values.get("index") or values.get("windcode")
        params = {"dataset": ds or "basicinfo"}
        if target:
            params["index"] = target
            if _OVERSEAS_INDEX.fullmatch(target) or (
                target in _GLOBAL_INDEX_IDS and _asset_market(target) != "CN"
            ):
                return request_id, BusinessQuery(
                    capability="index_data", source="ext_gjresearch", parameters=params
                )
        return request_id, BusinessQuery(capability="index_data", source="auto", parameters=params)

    # 2. fund_data
    if name == "get_fund_detail":
        target = values.get("code") or values.get("asset") or values.get("windcode")
        assert target is not None
        code6 = str(target).split(".")[0]
        if not (code6.isdigit() and len(code6) == 6):
            raise ValueError("invalid_fund_code")
        fund_params: dict[str, Any] = {
            "code": code6,
            "dataset": values.get("dataset", "profile"),
            "limit": values.get("limit", 30),
        }
        for key in ("start_date", "end_date", "year"):
            if key in values:
                fund_params[key] = values[key]
        return request_id, BusinessQuery(
            capability="fund_data", source="auto", parameters=fund_params
        )

    if name in {"get_fund_kline", "get_fund_quote"}:
        params = {}
        target = _target_from(values)
        if target:
            code6 = target.split(".")[0]
            if code6.isdigit() and len(code6) == 6:
                params["code"] = code6
            else:
                params["query"] = target
        if name == "get_fund_kline":
            etf_symbol = str(target or "").strip().upper()
            req_period = str(values.get("period") or "").strip()
            start_val = values.get("start_date") or values.get("begin_date")
            end_val = values.get("end_date")
            if (
                re.fullmatch(r"(?:5[168][0-9]{4}\.SH|159[0-9]{3}\.SZ)", etf_symbol)
                and req_period in {"1m", "5m", "15m", "30m", "60m", "120m", "day"}
                and start_val
                and end_val
            ):
                return request_id, BusinessQuery(
                    capability="market_bars",
                    source="auto",
                    parameters={
                        "asset": etf_symbol,
                        "asset_type": "etf",
                        "start_date": start_val,
                        "end_date": end_val,
                        "frequency": req_period,
                        "adjustment": "none",
                    },
                )
            params["dataset"] = "nav" if params.get("code") else "kline"
            if start_val and end_val:
                params["start_date"] = start_val
                params["end_date"] = end_val
            if values.get("count"):
                params["limit"] = abs(values["count"])
        else:
            etf_symbol = str(target or "").strip().upper()
            if (
                values.get("begin")
                and values.get("end")
                and re.fullmatch(r"(?:5[168][0-9]{4}\.SH|159[0-9]{3}\.SZ)", etf_symbol)
            ):
                return request_id, BusinessQuery(
                    capability="market_intraday",
                    source="auto",
                    parameters={
                        "asset": etf_symbol,
                        "asset_type": "etf",
                        "begin": values["begin"],
                        "end": values["end"],
                    },
                )
            params["dataset"] = (
                "nav" if (params.get("code") and not values.get("begin")) else "quote"
            )
        return request_id, BusinessQuery(capability="fund_data", source="auto", parameters=params)

    # 4. bond_data
    if capability == "bond_data":
        params = {}
        target = _target_from(values)
        if target:
            params["asset"] = target
        bond_sym = str(target or "").strip().upper()
        if (
            name == "get_bond_market_data"
            and not values.get("question")
            and values.get("start_date")
            and values.get("end_date")
            and re.fullmatch(r"(?:11[0-9]{4}\.SH|12[0-9]{4}\.SZ|01[0-9]{4}\.SH)", bond_sym)
        ):
            return request_id, BusinessQuery(
                capability="market_bars",
                source="auto",
                parameters={
                    "asset": bond_sym,
                    "asset_type": "bond",
                    "start_date": values["start_date"],
                    "end_date": values["end_date"],
                    "frequency": "day",
                    "adjustment": "none",
                },
            )
        default_ds = (
            values.get("dataset")
            if name == "get_bond_issuer_financials"
            else name.removeprefix("get_")
        )
        params["dataset"] = values.get("dataset") or default_ds
        if values.get("question"):
            params["question"] = values["question"]
            params["lang"] = values.get("lang", "中文")
        for key in ("start_date", "end_date"):
            if key in values:
                params[key] = values[key]
        return request_id, BusinessQuery(capability="bond_data", source="auto", parameters=params)

    # 5. financial_docs
    if name == "search_announcements":
        view = values.get("view", "disclosure_list")
        if values.get("article_id") or view == "disclosure_body":
            return request_id, _stock_external_query(
                name, "body", {"article_id": values["article_id"]}
            )
        if view == "zhiqiu" or (view == "disclosure_list" and not values.get("asset")):
            zq_ann: dict[str, Any] = {"dataset": "announcement", "limit": values.get("limit", 20)}
            for k in ("asset", "query", "start_date", "end_date"):
                if k in values:
                    zq_ann[k] = values[k]
            return request_id, BusinessQuery(
                capability="search_announcements",
                source="zhiqiu_reports",
                allow_fallback=False,
                parameters=zq_ann,
            )
        if view == "gangtise":
            if start and end and (date.fromisoformat(end) - date.fromisoformat(start)).days >= 31:
                raise ValueError("workload_too_large")
            inner: dict[str, Any] = {
                "from": values.get("offset", 0),
                "size": values.get("limit", 20),
            }
            if values.get("asset"):
                stock_identity(values["asset"])
                inner["securityList"] = [values["asset"]]
            if values.get("query"):
                inner["keyword"] = values["query"]
            if start and end:
                inner["startTime"] = f"{start} 00:00:00"
                inner["endTime"] = f"{end} 23:59:59"
            return request_id, BusinessQuery(
                capability="external_data",
                source="ext_finance_mcp",
                allow_fallback=False,
                parameters={
                    "dataset": "gangtise_documents",
                    "arguments_json": json.dumps(
                        {"operation": "查询A股公告列表", "arguments": inner}
                    ),
                    "limit": values.get("limit", 20),
                },
            )
        return request_id, _stock_external_query(
            name, "list", {"asset": values["asset"], "page": values.get("page", 1)}
        )

    if name == "get_financial_news":
        news_source = values.pop("source", "auto")
        content_type = values.pop("content_type")
        if news_source == CNSTOCK_SOURCE:
            if values.pop("negative_only", False):
                raise ValueError("cnstock_negative_only_unsupported")
            if "asset" in values:
                asset = values.pop("asset")
                stock_identity(asset)
                values["entity"] = asset.split(".")[0]
            return request_id, BusinessQuery(
                capability="search_news",
                source=news_source,
                allow_fallback=False,
                parameters={"dataset": content_type, **values},
            )
        if content_type != "all" or values.keys() & {"channel", "start_date", "end_date"}:
            raise ValueError("cnstock_source_required")
        if values.get("asset") or news_source == "golddata":
            if not values.get("asset"):
                raise ValueError("stock_news_asset_required")
            stock_identity(values["asset"])
            return request_id, BusinessQuery(
                capability="external_data",
                source="ext_golddata",
                allow_fallback=False,
                parameters={
                    "dataset": "stock-news",
                    "arguments_json": json.dumps(
                        {"params": {"code": values["asset"].split(".")[0]}}
                    ),
                    "limit": min(values.get("limit", 20), 50),
                },
            )
        if news_source == "zhiqiu" or values.get("negative_only"):
            zq_news: dict[str, Any] = {
                "dataset": "imp_news",
                "limit": min(values.get("limit", 20), 50),
            }
            if values.get("query"):
                zq_news["query"] = values["query"]
            if values.get("negative_only"):
                zq_news["negative_only"] = True
            return request_id, BusinessQuery(
                capability="search_news",
                source="zhiqiu_wechat",
                allow_fallback=False,
                parameters=zq_news,
            )
        values.pop("negative_only", None)
        return request_id, BusinessQuery(capability="search_news", source="auto", parameters=values)

    if name == "get_intel_feed":
        feed = values.pop("feed")
        zhiqiu_intel_map = {
            "zhiqiu_event": ("zhiqiu_wechat", "event"),
            "zhiqiu_hot_search": ("zhiqiu_wechat", "hot_search"),
            "zhiqiu_morning": ("zhiqiu_reports", "morning"),
            "zhiqiu_concept_daily": ("zhiqiu_reports", "concept_daily"),
        }
        if feed in zhiqiu_intel_map:
            zq_src, zq_ds = zhiqiu_intel_map[feed]
            zq_p: dict[str, Any] = {"dataset": zq_ds, "limit": min(values.get("limit", 20), 50)}
            for k in ("query", "days"):
                if k in values:
                    zq_p[k] = values[k]
            return request_id, BusinessQuery(
                capability="search_research",
                source=zq_src,
                allow_fallback=False,
                parameters=zq_p,
            )
        values.pop("query", None)
        values.pop("days", None)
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

    if name == "search_research_reports":
        report_src = values.pop("source", "zhiqiu")
        if report_src == "gangtise":
            if start and end and (date.fromisoformat(end) - date.fromisoformat(start)).days >= 31:
                raise ValueError("workload_too_large")
            stock_identity(values["asset"])
            limit = values.get("limit", 20)
            arguments_obj = {
                "operation": "查询内资研报列表",
                "arguments": {
                    "securityList": [values["asset"]],
                    "startTime": f"{start} 00:00:00",
                    "endTime": f"{end} 23:59:59",
                    "from": values.get("offset", 0),
                    "size": limit,
                },
            }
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
        zq_rep: dict[str, Any] = {"dataset": "report", "limit": values.get("limit", 20)}
        for k in ("query", "asset", "brokers", "negative_only", "start_date", "end_date"):
            if k in values and values[k] is not False:
                zq_rep[k] = values[k]
        return request_id, BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            allow_fallback=False,
            parameters=zq_rep,
        )

    if name == "read_research_report":
        read_src = values.pop("source", "zhiqiu")
        if read_src == "gjresearch":
            return request_id, BusinessQuery(
                capability="search_research",
                source="ext_gjresearch",
                allow_fallback=False,
                parameters={
                    "dataset": "report_read",
                    "report_id": values["report_id"],
                    "report_source": values.get("report_source", "domestic"),
                },
            )
        view = values.get("view", "detail")
        ds_map = {
            "detail": "report_detail",
            "pdf": "pdf",
            "docqa": "docqa",
            "chart": "chart",
            "comment": "comment",
        }
        zq_read: dict[str, Any] = {
            "dataset": ds_map[view],
            "report_id": values["report_id"],
        }
        if values.get("question"):
            zq_read["question"] = values["question"]
        return request_id, BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            allow_fallback=False,
            parameters=zq_read,
        )

    if name == "get_earnings_transcript":
        t_src = values.get("source", "auto")
        view = values.get("view", "meeting")
        asset_val = values.get("asset") or ""
        is_us_or_hk = bool(us_stock_symbol(asset_val) or hk_stock_symbol(asset_val))
        if t_src == "public" or (
            t_src == "auto" and view == "meeting" and not values.get("report_id") and is_us_or_hk
        ):
            if not asset_val:
                raise ValueError("transcript_asset_required")
            if any(key in values for key in ("query", "start_date", "end_date", "report_id")):
                raise ValueError("public_transcript_filter_unsupported")
            return request_id, BusinessQuery(
                capability="search_research",
                source="ext_earnings_transcripts",
                allow_fallback=False,
                parameters={"asset": asset_val, "limit": values.get("limit", 10)},
            )
        zq_src = "zhiqiu_wechat" if view == "cast" else "zhiqiu_transcript"
        zq_t: dict[str, Any] = {"dataset": view, "limit": values.get("limit", 10)}
        for k in ("asset", "query", "report_id", "start_date", "end_date"):
            if k in values:
                zq_t[k] = values[k]
        return request_id, BusinessQuery(
            capability="search_research",
            source=zq_src,
            allow_fallback=False,
            parameters=zq_t,
        )

    if name == "search_wechat_articles":
        view = values.pop("view")
        zq_w: dict[str, Any] = {"dataset": view, "limit": values.get("limit", 20)}
        for k in ("query", "report_id", "negative_only", "start_date", "end_date"):
            if k in values and values[k] is not False:
                zq_w[k] = values[k]
        return request_id, BusinessQuery(
            capability="search_research",
            source="zhiqiu_wechat",
            allow_fallback=False,
            parameters=zq_w,
        )

    # 6. economic_data
    if name == "get_economic_series":
        if values.get("series") and values.get("start_date") and values.get("end_date"):
            return request_id, _economic_series_query(
                name, values["series"], values["start_date"], values["end_date"]
            )
        if values.get("source") and values.get("dataset"):
            ext_params: dict[str, Any] = {"dataset": values["dataset"]}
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

    if name == "get_economic_calendar":
        scope = values.get("scope", "forexfactory")
        if scope == "official_schedule":
            return request_id, BusinessQuery(
                capability="external_data",
                source="ext_official_schedule",
                allow_fallback=False,
                parameters={"dataset": values["source_id"]},
            )
        if scope == "china_calendar":
            cal_args: dict[str, Any] = {"scope": "china_calendar"}
            if start:
                cal_args["start_date"] = start
            if end:
                cal_args["end_date"] = end
            return request_id, BusinessQuery(
                capability="external_data",
                source="ext_official_schedule",
                allow_fallback=False,
                parameters={
                    "dataset": values.get("source_id") or "china_calendar",
                    "arguments_json": json.dumps(cal_args),
                },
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

    if name == "get_macro_allocation_signals":
        view = values["view"]
        if view in _GOLD_TIMING_VIEW_MAP:
            gold_params: dict[str, Any] = {
                "dataset": "gold_timing",
                "view": _GOLD_TIMING_VIEW_MAP[view],
            }
            for k in ("start_date", "end_date", "limit"):
                if k in values:
                    gold_params[k] = values[k]
            return request_id, BusinessQuery(
                capability="quant_factor_data",
                source="mysql",
                allow_fallback=False,
                parameters=gold_params,
            )
        gs_macro_params = {
            "dataset": "gs_macro",
            **{k: v for k, v in values.items() if v is not None},
        }
        return request_id, BusinessQuery(
            capability="quant_factor_data",
            source="gsdatabase",
            allow_fallback=False,
            parameters=gs_macro_params,
        )

    # 7. analytics_data (Option 1A: 3 clean single-purpose tools)
    if name == "get_database_schema":
        schema_params = {k: values[k] for k in ("database", "table") if k in values}
        return request_id, BusinessQuery(
            capability="database_schema",
            source="mysql",
            allow_fallback=False,
            parameters=schema_params,
        )

    if name == "query_database_table":
        table_params = {
            k: values[k]
            for k in ("database", "table", "columns", "filters", "order_by", "offset", "limit")
            if k in values
        }
        return request_id, BusinessQuery(
            capability="table_query",
            source="mysql",
            allow_fallback=False,
            parameters=table_params,
        )

    if name == "query_external_dataset":
        ext_source = values["source"]
        ds_name = values["dataset"]
        raw_args = values.get("arguments_json")
        if ext_source in {"zhiqiu_reports", "zhiqiu_wechat", "zhiqiu_transcript"}:
            parsed_args: dict[str, Any] = {}
            if isinstance(raw_args, dict):
                parsed_args = dict(raw_args)
            elif isinstance(raw_args, str) and raw_args.strip():
                loaded = json.loads(raw_args)
                if not isinstance(loaded, dict):
                    raise ValueError("invalid_arguments_json")  # noqa: TRY004
                parsed_args = loaded
            return request_id, BusinessQuery(
                capability="search_research",
                source=ext_source,
                allow_fallback=False,
                parameters={"dataset": ds_name, **parsed_args},
            )
        ext_params = {"dataset": ds_name}
        if raw_args is not None:
            ext_params["arguments_json"] = (
                json.dumps(raw_args) if isinstance(raw_args, dict) else raw_args
            )
        return request_id, BusinessQuery(
            capability="external_data",
            source=ext_source,
            allow_fallback=False,
            parameters=ext_params,
        )

    # 8. derivatives_data
    if capability == "derivatives_data":
        if name == "get_commodity_fundamentals":
            comm_params = {
                key: value
                for key, value in values.items()
                if key in {"dataset", "commodity", "indicator", "start_date", "end_date", "limit"}
                and value is not None
            }
            return request_id, BusinessQuery(
                capability="derivatives_data",
                source="ext_global_commodity",
                allow_fallback=False,
                parameters=comm_params,
            )
        dataset_map = {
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
        if name == "get_commodity_spot":
            from .providers_public_phase2 import resolve_global_commodity

            explicit_src = str(values.get("source") or "auto").strip()
            spot_asset = deriv_params.get("asset") or deriv_params.get("code")
            resolved_global = resolve_global_commodity(spot_asset)
            if resolved_global is not None:
                deriv_params["asset"] = resolved_global[0]
            if explicit_src != "auto":
                spot_source = explicit_src
                allow_fb = False
            elif resolved_global is not None:
                spot_source = "ext_global_commodity"
                allow_fb = resolved_global[0] == "XAUUSD"
            else:
                spot_source = "ext_gjresearch"
                allow_fb = False
            return request_id, BusinessQuery(
                capability="derivatives_data",
                source=spot_source,
                allow_fallback=allow_fb,
                parameters=deriv_params,
            )
        return request_id, BusinessQuery(
            capability="derivatives_data",
            source="ext_gjresearch",
            allow_fallback=False,
            parameters=deriv_params,
        )

    # 9. industry_alt_data
    if capability == "industry_alt_data":
        if name == "get_industry_chain_metrics" and values.get("source") == "zhiqiu":
            zq_chain: dict[str, Any] = {
                "dataset": values.get("view", "graph"),
                "limit": min(values.get("limit", 20), 50),
            }
            if values.get("query"):
                zq_chain["query"] = values["query"]
            if values.get("product"):
                zq_chain["product"] = values["product"]
            return request_id, BusinessQuery(
                capability="search_research",
                source="zhiqiu_reports",
                allow_fallback=False,
                parameters=zq_chain,
            )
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
        return request_id, BusinessQuery(
            capability="industry_alt_data",
            source=source_map[name],
            allow_fallback=False,
            parameters=alt_params,
        )

    # 10. quant_factor_data (vendor-neutral routing between Huayuan mysql & Guosheng gsdatabase)
    if capability == "quant_factor_data":
        if name == "search_quant_factors":
            req_src = values.pop("source", "mysql")
            use_gs = (
                req_src == "gsdatabase"
                or values.get("view") in _GS_FACTOR_CATALOG_VIEWS
                or any(k in values for k in ("schema_name", "fc_name", "factor_type"))
            )
            if use_gs:
                gs_params = {
                    "dataset": "gs_factors",
                    "view": values.get("view") or "factor_list",
                    **{k: v for k, v in values.items() if k != "view" and v is not None},
                }
                return request_id, BusinessQuery(
                    capability="quant_factor_data",
                    source="gsdatabase",
                    allow_fallback=False,
                    parameters=gs_params,
                )
            mysql_params = {
                "dataset": "factor_catalog",
                **{
                    k: v
                    for k, v in values.items()
                    if k in {"query", "creator", "direction", "limit"} and v is not None
                },
            }
            return request_id, BusinessQuery(
                capability="quant_factor_data",
                source="mysql",
                allow_fallback=False,
                parameters=mysql_params,
            )

        if name == "get_quant_factor_values":
            req_src = values.pop("source", "auto")
            view = values.get("view", "values")
            use_gs = req_src == "gsdatabase" or view in _GS_FACTOR_VALUE_VIEWS
            if use_gs:
                gs_params = {
                    "dataset": "gs_factors",
                    **{k: v for k, v in values.items() if v is not None},
                }
                return request_id, BusinessQuery(
                    capability="quant_factor_data",
                    source="gsdatabase",
                    allow_fallback=False,
                    parameters=gs_params,
                )
            mysql_params = {
                "dataset": "factor_values",
                **{k: v for k, v in values.items() if v is not None},
            }
            return request_id, BusinessQuery(
                capability="quant_factor_data",
                source="mysql",
                allow_fallback=False,
                parameters=mysql_params,
            )

        if name == "get_risk_model":
            view = values.get("view", "exposure")
            if view == "barra_factor_return":
                return request_id, BusinessQuery(
                    capability="quant_factor_data",
                    source="gsdatabase",
                    allow_fallback=False,
                    parameters={
                        "dataset": "gs_factors",
                        **{k: v for k, v in values.items() if v is not None},
                    },
                )
            return request_id, BusinessQuery(
                capability="quant_factor_data",
                source="mysql",
                allow_fallback=False,
                parameters={
                    "dataset": "cne6_risk",
                    **{k: v for k, v in values.items() if v is not None},
                },
            )

        if name == "get_quant_portfolios_signals":
            view = values.get("view", "overview")
            if view == "ai_scores":
                ai_params = {
                    "dataset": "ai_scores",
                    **{
                        k: v
                        for k, v in values.items()
                        if k
                        in {
                            "model",
                            "asset",
                            "trade_date",
                            "start_date",
                            "end_date",
                            "sort_order",
                            "limit",
                        }
                        and v is not None
                    },
                }
                return request_id, BusinessQuery(
                    capability="quant_factor_data",
                    source="mysql",
                    allow_fallback=False,
                    parameters=ai_params,
                )
            if view in _GS_ROTATION_VIEWS:
                rot_params = {
                    "dataset": "gs_rotation",
                    **{k: v for k, v in values.items() if k != "model" and v is not None},
                }
                return request_id, BusinessQuery(
                    capability="quant_factor_data",
                    source="gsdatabase",
                    allow_fallback=False,
                    parameters=rot_params,
                )
            port_params = {
                "dataset": "gs_portfolios",
                **{
                    k: v
                    for k, v in values.items()
                    if k not in {"model", "industry_type"} and v is not None
                },
            }
            return request_id, BusinessQuery(
                capability="quant_factor_data",
                source="gsdatabase",
                allow_fallback=False,
                parameters=port_params,
            )

        if name == "search_quant_papers":
            view = values.get("view", "papers")
            if view == "gs_reports":
                gs_rep_params = {
                    "dataset": "gs_factors",
                    "view": "reports",
                    **{
                        k: v
                        for k, v in values.items()
                        if k in {"schema_name", "query", "factor_name", "limit"} and v is not None
                    },
                }
                return request_id, BusinessQuery(
                    capability="quant_factor_data",
                    source="gsdatabase",
                    allow_fallback=False,
                    parameters=gs_rep_params,
                )
            return request_id, BusinessQuery(
                capability="quant_factor_data",
                source="mysql",
                allow_fallback=False,
                parameters={
                    "dataset": "quant_papers",
                    **{
                        k: v
                        for k, v in values.items()
                        if k not in {"factor_name", "schema_name"} and v is not None
                    },
                },
            )

    # Stock kline (market_bars)
    if capability == "market_bars":
        view = values.pop("view")
        price_source = values.pop("price_source")
        target = values.get("asset") or values.get("windcode")
        if not target:
            raise ValueError("asset_or_windcode_required")
        values["asset"] = target
        values.pop("windcode", None)
        overseas = foreign_equity(target)
        if price_source != "auto" and not overseas:
            raise ValueError("invalid_price_source")
        if view != "history":
            if overseas:
                raise ValueError("unsupported_overseas_view")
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
        if not start_val or not end_val:
            raise ValueError("stock_tool_parameter_mismatch")
        if overseas:
            if _normalize_period(values.get("period")) != "daily" or (
                {"aftime", "issusp", "afdate", "count"} & values.keys()
            ):
                raise ValueError("overseas_stock_daily_only")
            daily = stock_kline_query(
                overseas, start_val, end_val, adjustment=values["adjustment"], source=price_source
            )
            if price_source not in {"cboe", "nasdaq"}:
                return request_id, daily
            us_ticker = us_stock_symbol(overseas)
            if not us_ticker:
                raise ValueError("invalid_price_source")
            return request_id, BusinessQuery(
                capability="external_data",
                source="openbb",
                parameters={
                    "dataset": "equity_daily",
                    "arguments_json": json.dumps(
                        {
                            "params": {"symbol": us_ticker, "provider": price_source},
                            "query": {"start_date": start_val, "end_date": end_val},
                        }
                    ),
                },
            )
        adj = values.get("adjustment", "none")
        freq = _normalize_period(values.get("period"))
        has_wind_only = freq != "daily" or any(k in values for k in ("aftime", "issusp", "afdate"))
        if has_wind_only:
            stock_identity(target)
            if start_val > end_val:
                raise ValueError("invalid_date_range")
            bars_params: dict[str, Any] = {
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

    # Stock quote (market_snapshot)
    if capability == "market_snapshot":
        if values.get("view") == "tencent_overseas":
            if "fields" in arguments:
                raise ValueError("stock_tool_parameter_mismatch")
            raw_assets = list(values.get("assets") or [])
            if not 1 <= len(raw_assets) <= 50:
                raise ValueError("invalid_asset_count")
            tencent_codes: list[str] = []
            seen_codes: set[str] = set()
            markets: set[str] = set()
            for asset in raw_assets:
                overseas = foreign_equity(asset)
                if not overseas:
                    raise ValueError("invalid_asset")
                market = overseas[-2:]
                markets.add(market)
                ticker = overseas[:-3]
                code = f"hk{ticker}" if market == "HK" else f"us{ticker.replace('-', '.')}"
                if code in seen_codes:
                    raise ValueError("invalid_asset")
                seen_codes.add(code)
                tencent_codes.append(code)
            if len(markets) != 1:
                raise ValueError("invalid_asset")
            query = _stock_external_query(
                name, "tencent_overseas", {"codes": ",".join(tencent_codes)}
            )
            if values.get("refresh"):
                query = query.model_copy(update={"refresh": True})
            return request_id, query
        targets = list(values.get("assets", []))
        if values.get("windcode"):
            targets.append(values["windcode"])
        if any(foreign_equity(asset) for asset in targets):
            if (
                values["view"] != "snapshot"
                or {"begin", "end", "exchange", "board", "page"} & values.keys()
                or (values.get("windcode") and values.get("assets"))
                or (values.get("indexes") and "fields" in arguments)
            ):
                raise ValueError("unsupported_overseas_quote")
            fields = _indexes_list(values.get("indexes")) or values["fields"]
            return request_id, stock_quote_query(targets, fields, refresh=values["refresh"])
        if values.get("view") == "sina_market_page":
            return request_id, _stock_external_query(
                name, "market_page", {"page": values.get("page", 1)}
            )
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
            pool_params = {"asset_type": "stock"}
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
        if values.get("view") == "sina_source":
            if len(assets) != 1 or "fields" in arguments:
                raise ValueError("stock_tool_parameter_mismatch")
            return request_id, _stock_external_query(name, "sina_quote", {"asset": assets[0]})
        if values.get("indexes"):
            for asset in assets:
                stock_identity(asset)
            fields = _indexes_list(values.get("indexes")) or ["price"]
            return request_id, BusinessQuery(
                capability="market_snapshot",
                source="auto",
                parameters={"assets": assets, "asset_type": "stock", "fields": fields},
            )
        return request_id, stock_quote_query(assets, values.get("fields"))

    # Stock financials
    if capability == "financials":
        target = values.get("asset") or values.get("windcode")
        assert target is not None
        values["asset"] = target
        values.pop("windcode", None)
        dataset = values.get("dataset", "summary")
        if overseas := foreign_equity(target):
            if "page" in values or ("statements" in values and dataset != "summary"):
                raise ValueError("stock_tool_parameter_mismatch")
            statements = values.get("statements", [dataset])
            if len(statements) != 1:
                raise ValueError("single_financial_statement_required")
            statement = statements[0]
            if statement == "summary" and hk_stock_symbol(overseas):
                statement = "income_statement"
            if statement == "indicators":
                statement = "ratios"
            if statement not in OPENBB_FINANCIAL_DATASETS:
                raise ValueError("unsupported_overseas_financial_dataset")
            periods = values.get("periods", 4)
            if type(periods) is not int or not 1 <= periods <= 20:
                raise ValueError("financial_period_limit")
            if us_ticker := us_stock_symbol(overseas):
                params = {
                    "symbol": us_ticker,
                    "provider": "nasdaq",
                    "period": values["period"],
                    "limit": periods,
                }
                return request_id, BusinessQuery(
                    capability="external_data",
                    source="openbb",
                    parameters={
                        "dataset": OPENBB_FINANCIAL_DATASETS[statement],
                        "arguments_json": json.dumps({"params": params}),
                    },
                )
            fin_params: dict[str, Any] = {"asset": overseas, "statements": [statement]}
            if "periods" in values:
                fin_params["periods"] = periods
            if "period" in arguments:
                fin_params["period"] = values["period"]
            return request_id, BusinessQuery(
                capability="financials", source="ext_gjresearch", parameters=fin_params
            )
        if dataset == "indicators" or values.get("statements"):
            if "." in target:
                stock_identity(target)
            fin_params = {"asset": target}
            if values.get("periods"):
                fin_params["periods"] = values["periods"]
            fin_params["statements"] = values.get("statements") or ["indicators"]
            return request_id, BusinessQuery(
                capability="financials", source="auto", parameters=fin_params
            )
        if dataset == "financial_highlights":
            if "period" in arguments or "periods" in values:
                raise ValueError("stock_tool_parameter_mismatch")
            values.pop("period", None)
            values.pop("dataset", None)
            return request_id, _stock_external_query(name, "financial_highlights", values)
        if "page" in values:
            raise ValueError("stock_tool_parameter_mismatch")
        stock_identity(target)
        values.pop("dataset", None)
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
        return request_id, BusinessQuery(capability="financials", source="auto", parameters=values)

    # Stock holders (market_activity remaining branch)
    source = "auto"
    if capability == "market_activity":
        stock_identity(values["asset"])
        page = values.pop("page", None)
        if values["dataset"] == "holder_count_history":
            if start or end:
                raise ValueError("holder_history_page_only")
            return request_id, BusinessQuery(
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


CORE_EXPOSED_TOOLS: frozenset[str] = frozenset(
    {
        "search_assets",
        "get_stock_kline",
        "get_stock_quote",
        "get_stock_financials",
        "get_stock_consensus",
        "get_index_kline",
        "get_fund_detail",
        "get_bond_market_data",
        "get_financial_news",
        "search_research_reports",
        "read_research_report",
        "get_economic_series",
        "get_futures_kline",
        "get_industry_chain_metrics",
        "search_quant_factors",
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

    parser = argparse.ArgumentParser(
        description=f"Export the DataHub DSH manifest for {len(TASKS)} business tools."
    )
    parser.add_argument("--export-runtime", action="store_true", required=True)
    parser.add_argument("--output", type=Path, default=None)
    cli_args = parser.parse_args()
    if cli_args.export_runtime:
        export_runtime_tool_manifest(cli_args.output)
