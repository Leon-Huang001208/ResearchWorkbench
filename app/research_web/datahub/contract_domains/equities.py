"""Stock-data domain schemas and BusinessQuery builders (11 tools)."""

from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import Field, model_validator

from core.observability import get_logger

from ..contracts import (
    BusinessQuery,
    foreign_equity,
    hk_stock_symbol,
    stock_kline_query,
    stock_quote_query,
    us_stock_symbol,
)
from ..overseas_index_identity import REGIONAL_ASSETS
from .common import (
    OPENBB_FINANCIAL_DATASETS,
    TaskArguments,
    _asset_market,
    _indexes_list,
    _normalize_period,
    _prepare_market_activity_params,
    _single_windcode,
    _stock_external_query,
    _target_from,
    stock_identity,
)

log = get_logger(__name__)

_QuoteField = Literal["price", "change_pct", "volume", "turnover", "pe_ttm", "pb", "total_shares"]


def _default_quote_fields() -> list[_QuoteField]:
    return ["price"]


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
    def require_search_target(self) -> SearchAssets:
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
    def validate_quote_target(self) -> StockQuote:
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
    def validate_kline_target(self) -> StockKline:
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
    def validate_profile_target(self) -> StockProfile:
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
    def validate_financials_target(self) -> StockFinancials:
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
    def require_target(self) -> StockHoldersEvents:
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
    def validate_board_args(self) -> StockBoard:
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
    def require_consensus_target(self) -> StockConsensus:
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
    def require_risk_target(self) -> StockRiskMetrics:
        if self.windcode is not None:
            _single_windcode(self.windcode)
        has_q = isinstance(self.question, str) and bool(self.question.strip())
        if not has_q and not (self.asset or self.windcode):
            raise ValueError("question_or_target_required")
        return self


def build_stock_data_query(
    name: str,
    capability: str,
    values: dict[str, Any],
    arguments: dict[str, Any],
    *,
    start: str | None,
    end: str | None,
) -> BusinessQuery | None:
    """Build BusinessQuery for stock_data tools; return None if tool belongs to another domain."""
    if name == "search_assets":
        is_deriv = values.get("asset_type") in {"futures", "options"} or "underlying" in values
        if is_deriv:
            deriv_params: dict[str, Any] = {
                k: v
                for k, v in values.items()
                if k in {"asset_type", "underlying", "exchange", "limit"} and v is not None
            }
            deriv_params["dataset"] = "search_derivatives"
            return BusinessQuery(
                capability="derivatives_data",
                source="ext_gjresearch",
                allow_fallback=False,
                parameters=deriv_params,
            )
        if values.get("exchange") or values.get("board"):
            pool_params = {
                k: values[k] for k in ("exchange", "board", "query", "limit") if k in values
            }
            return BusinessQuery(
                capability="search_assets",
                source="eastmoney_market",
                parameters=pool_params,
            )
        return BusinessQuery(
            capability="search_assets",
            source="auto" if values["market"] == "CN" else "ext_gjresearch",
            parameters=values,
        )

    if name == "get_trading_calendar":
        if values["market"] != "CN":
            return BusinessQuery(
                capability="trading_calendar", source="ext_gjresearch", parameters=values
            )
        log.info("mcp_business_query_validated", tool=name, capability=capability)
        return BusinessQuery(capability=capability, source="auto", parameters=values)

    if name == "get_stock_profile":
        target = values.get("asset") or values.get("windcode")
        assert target is not None
        if foreign := foreign_equity(target):
            if values["dataset"] != "profile":
                raise ValueError("unsupported_overseas_profile_dataset")
            return BusinessQuery(
                capability="company_profile",
                source="ext_gjresearch",
                parameters={"asset": foreign, "dataset": "profile"},
            )
        return _stock_external_query(name, values.get("dataset", "profile"), {"asset": target})

    if name == "get_stock_board":
        board_ds = values.pop("dataset")
        pool_routes = {
            "limit_up_pool": "limit_up",
            "broken_limit_pool": "broken_limit",
            "limit_down_pool": "limit_down",
            "prev_limit_up_pool": "prev_limit_up",
        }
        if board_ds in pool_routes:
            return _stock_external_query(name, pool_routes[board_ds], {"date": values["date"]})
        if board_ds == "daily_billboard":
            return _stock_external_query(
                name,
                "daily_billboard",
                {
                    "date": values["date"],
                    "page": values.get("page", 1),
                    "page_size": values.get("page_size", 100),
                },
            )
        return _stock_external_query(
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
        return BusinessQuery(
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
        return BusinessQuery(capability="risk_metrics", source="auto", parameters=params)

    if name == "get_stock_holders_events":
        target = _target_from(values)
        assert target is not None
        selected = values.pop("dataset")
        values["asset"] = target
        values.pop("windcode", None)
        values.pop("code", None)
        if selected == "historical_top10_free_float":
            return _stock_external_query(
                name, "free_float_holders", {"asset": target, "page": values.get("page", 1)}
            )
        if selected == "events":
            stock_identity(target)
            ev_params = _prepare_market_activity_params(
                {"asset": target, "dataset": "events"}, start=start, end=end
            )
            return BusinessQuery(capability="market_activity", source="auto", parameters=ev_params)
        values["dataset"] = {
            "latest_count": "holder_count",
            "count_history": "holder_count_history",
            "latest_top10_summary": "holder_data",
            "latest_top10_details": "holder_details",
        }[selected]
        stock_identity(values["asset"])
        page = values.pop("page", None)
        if values["dataset"] == "holder_count_history":
            if start or end:
                raise ValueError("holder_history_page_only")
            return BusinessQuery(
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
        source = "auto"
        if values["dataset"] == "holder_count":
            values["dataset"], source = "holder_data", "wind"
        elif values["dataset"] in {"holder_data", "holder_details"}:
            source = "tinysoft"
        log.info("mcp_business_query_validated", tool=name, capability=capability)
        return BusinessQuery(capability=capability, source=source, parameters=values)

    if name == "get_stock_flow_margin":
        stock_identity(values["asset"])
        flow_params = _prepare_market_activity_params(values, start=start, end=end)
        return BusinessQuery(capability="market_activity", source="auto", parameters=flow_params)

    if name == "get_stock_kline":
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
            return _stock_external_query(name, selected, values)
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
                return daily
            us_ticker = us_stock_symbol(overseas)
            if not us_ticker:
                raise ValueError("invalid_price_source")
            return BusinessQuery(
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
            return BusinessQuery(capability="market_bars", source="auto", parameters=bars_params)
        if "count" in values:
            raise ValueError("stock_tool_parameter_mismatch")
        return stock_kline_query(target, start_val, end_val, adjustment=adj)

    if name == "get_stock_quote":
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
            return query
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
            return stock_quote_query(targets, fields, refresh=values["refresh"])
        if values.get("view") == "sina_market_page":
            return _stock_external_query(name, "market_page", {"page": values.get("page", 1)})
        target = values.get("windcode")
        if values.get("begin") or values.get("end"):
            if not (values.get("begin") and values.get("end")):
                raise ValueError("intraday_window_required")
            asset = target or ((values.get("assets") or [None])[0])
            if not asset:
                raise ValueError("quote_target_required")
            stock_identity(asset)
            return BusinessQuery(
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
            quote_pool_params: dict[str, Any] = {"asset_type": "stock"}
            for k in ("exchange", "board", "page"):
                if k in values:
                    quote_pool_params[k] = values[k]
            if values.get("assets"):
                quote_pool_params["assets"] = values["assets"]
            return BusinessQuery(
                capability="market_snapshot",
                source="eastmoney_market",
                parameters=quote_pool_params,
            )
        assets = [target] if target else values.get("assets")
        if not assets:
            raise ValueError("quote_target_required")
        if values.get("view") == "sina_source":
            if len(assets) != 1 or "fields" in arguments:
                raise ValueError("stock_tool_parameter_mismatch")
            return _stock_external_query(name, "sina_quote", {"asset": assets[0]})
        if values.get("indexes"):
            for asset in assets:
                stock_identity(asset)
            fields = _indexes_list(values.get("indexes")) or ["price"]
            return BusinessQuery(
                capability="market_snapshot",
                source="auto",
                parameters={"assets": assets, "asset_type": "stock", "fields": fields},
            )
        return stock_quote_query(assets, values.get("fields"))

    if name == "get_stock_financials":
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
                ob_params = {
                    "symbol": us_ticker,
                    "provider": "nasdaq",
                    "period": values["period"],
                    "limit": periods,
                }
                return BusinessQuery(
                    capability="external_data",
                    source="openbb",
                    parameters={
                        "dataset": OPENBB_FINANCIAL_DATASETS[statement],
                        "arguments_json": json.dumps({"params": ob_params}),
                    },
                )
            fin_params: dict[str, Any] = {"asset": overseas, "statements": [statement]}
            if "periods" in values:
                fin_params["periods"] = periods
            if "period" in arguments:
                fin_params["period"] = values["period"]
            return BusinessQuery(
                capability="financials", source="ext_gjresearch", parameters=fin_params
            )
        if dataset == "indicators" or values.get("statements"):
            if "." in target:
                stock_identity(target)
            fin_params = {"asset": target}
            if values.get("periods"):
                fin_params["periods"] = values["periods"]
            fin_params["statements"] = values.get("statements") or ["indicators"]
            return BusinessQuery(capability="financials", source="auto", parameters=fin_params)
        if dataset == "financial_highlights":
            if "period" in arguments or "periods" in values:
                raise ValueError("stock_tool_parameter_mismatch")
            values.pop("period", None)
            values.pop("dataset", None)
            return _stock_external_query(name, "financial_highlights", values)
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
        return BusinessQuery(capability="financials", source="auto", parameters=values)

    return None
