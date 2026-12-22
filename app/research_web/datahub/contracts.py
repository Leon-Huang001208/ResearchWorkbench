"""Business-only queries; no provider endpoints, paths, sessions or credentials."""

import hashlib
import json
import re
from datetime import UTC, date, datetime
from typing import Any, Literal
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.observability import get_logger

from .adjustment_contract import validate_adjustment_parameters

log = get_logger(__name__)


def is_concrete_source(value: object) -> bool:
    """Only a provider identifier can serve as provenance for historical data."""
    return (
        isinstance(value, str)
        and value != "auto"
        and re.fullmatch(r"[a-z][a-z0-9_]{0,63}", value) is not None
    )


SCHEMA_VERSION = "1.0.0"
RAW_STOCK_SEMANTICS = "cn_stock_daily_cny_share_v1"

# Snapshot contract bounds. Kept next to the contract so the asset API and the
# MCP tool cannot diverge on how many assets or which fields they accept.
STOCK_QUOTE_MAX_ASSETS = 20
STOCK_QUOTE_FIELDS = frozenset(
    {
        "price",
        "change_pct",
        "volume",
        "turnover",
        "pe_ttm",
        "pb",
        "total_shares",
    }
)
SOURCES = {
    "fund_nav": "基金净值",
    "cls_telegraph": "财联社电报",
    "fund_profile": "基金基本资料",
    "fund_distributions": "基金分红",
    "fund_holdings": "基金披露持仓",
    "tinysoft": "天软",
    "mysql": "用户 MySQL 数据库",
    "gsdatabase": "国盛金工 GSDatabase",
    "wind": "Wind",
    "akshare": "AKShare",
    "baostock": "BaoStock",
    "openbb": "OpenBB",
    "bea_archive": "BEA 官方发布档案",
    "eastmoney_fund": "东方财富基金",
    "eastmoney_market": "东方财富公开市场行情",
    "global_indices": "全球指数公开行情",
    "cls": "财联社",
    "cnstock": "中国证券网",
    "zhiqiu_reports": "知丘研报",
    "zhiqiu_wechat": "知丘公众号",
    "zhiqiu_transcript": "知丘纪要",
    "ext_golddata_intel": "Golddata 情报雷达",
    "ext_official_schedule": "官方财经与交易所日程",
    "tushare": "Tushare",
    "tavily": "Tavily",
    "bocha": "博查搜索",
}

DataCapabilityId = Literal[
    "external_data",
    "search_assets",
    "trading_calendar",
    "market_bars",
    "market_snapshot",
    "market_intraday",
    "index_data",
    "financials",
    "market_activity",
    "company_profile",
    "risk_metrics",
    "bond_data",
    "derivatives_data",
    "industry_alt_data",
    "quant_factor_data",
    "factor_macro",
    "fund_data",
    "search_news",
    "search_announcements",
    "search_research",
    "search_web",
    "database_schema",
    "table_query",
]

DATA_CAPABILITIES: tuple[DataCapabilityId, ...] = (
    "external_data",
    "search_assets",
    "trading_calendar",
    "market_bars",
    "market_snapshot",
    "market_intraday",
    "index_data",
    "financials",
    "market_activity",
    "company_profile",
    "risk_metrics",
    "bond_data",
    "derivatives_data",
    "industry_alt_data",
    "quant_factor_data",
    "factor_macro",
    "fund_data",
    "search_news",
    "search_announcements",
    "search_research",
    "search_web",
    "database_schema",
    "table_query",
)

CAPABILITY_PARAMETERS = {
    "external_data": {"dataset", "arguments_json", "limit"},
    "search_assets": {
        "query",
        "market",
        "asset_type",
        "exchange",
        "board",
        "limit",
        "question",
        "lang",
        "version",
    },
    "trading_calendar": {"market", "start_date", "end_date"},
    "market_bars": {
        "asset",
        "asset_type",
        "start_date",
        "end_date",
        "frequency",
        "adjustment",
        "count",
        "aftime",
        "issusp",
        "afdate",
    },
    "market_snapshot": {
        "assets",
        "asset_type",
        "fields",
        "dataset",
        "page",
        "exchange",
        "board",
        "index_set",
    },
    "market_intraday": {"asset", "asset_type", "begin", "end", "fields"},
    "index_data": {
        "index",
        "dataset",
        "date",
        "index_set",
        "kind",
        "period",
        "board_id",
        "question",
        "lang",
        "fields",
        "assets",
    },
    "financials": {"asset", "statements", "period", "periods", "question", "lang"},
    "market_activity": {
        "asset",
        "dataset",
        "start_date",
        "end_date",
        "dates",
        "page",
        "question",
        "lang",
    },
    "company_profile": {"asset", "dataset", "question", "lang"},
    "risk_metrics": {"asset", "question", "lang", "start_date", "end_date"},
    "bond_data": {"asset", "code", "dataset", "question", "lang", "start_date", "end_date"},
    "factor_macro": {
        "series",
        "assets",
        "dates",
        "start_date",
        "end_date",
        "metric_ids",
        "freq",
        "magnitude",
        "currency",
    },
    "fund_data": {
        "dataset",
        "code",
        "query",
        "question",
        "lang",
        "version",
        "start_date",
        "end_date",
        "year",
        "limit",
        "exchange",
        "board",
    },
    "search_news": {
        "channel",
        "query",
        "entity",
        "limit",
        "start_date",
        "end_date",
        "top_k",
        "dataset",
        "feed_url",
        "negative_only",
        "feel",
    },
    "search_announcements": {
        "asset",
        "query",
        "dataset",
        "market",
        "start_date",
        "end_date",
        "limit",
        "top_k",
        "offset",
    },
    "search_research": {
        "query",
        "question",
        "asset",
        "entity",
        "product",
        "market",
        "brokers",
        "analyst_id",
        "days",
        "negative_only",
        "feel",
        "document_type",
        "dataset",
        "report_id",
        "report_source",
        "start_date",
        "end_date",
        "limit",
    },
    "derivatives_data": {
        "dataset",
        "asset",
        "code",
        "underlying",
        "commodity",
        "indicator",
        "asset_type",
        "exchange",
        "start_date",
        "end_date",
        "trade_date",
        "limit",
    },
    "industry_alt_data": {
        "dataset",
        "metric",
        "series",
        "category",
        "query",
        "start_date",
        "end_date",
        "limit",
    },
    "quant_factor_data": {
        "dataset",
        "view",
        "query",
        "factor_id",
        "factor_name",
        "creator",
        "direction",
        "index_name",
        "asset",
        "symbols",
        "model",
        "category",
        "domain",
        "market",
        "methodology",
        "paper_id",
        "node_type",
        "sort_by",
        "sort_order",
        "schema_name",
        "fc_name",
        "factor_type",
        "factor_table",
        "universe",
        "group_id",
        "portfolio_name",
        "style",
        "industry_type",
        "industry",
        "cycle_type",
        "entity",
        "metrics",
        "cursor",
        "trade_date",
        "start_date",
        "end_date",
        "limit",
    },
    "search_web": {"query", "limit"},
    "database_schema": {"database", "table"},
    "table_query": {
        "database",
        "table",
        "columns",
        "filters",
        "order_by",
        "offset",
        "limit",
        "question",
        "lang",
    },
}

BUSINESS_TOOLS = {
    capability: (
        f"datahub_{capability}" if capability.startswith("search_") else f"datahub_get_{capability}"
    )
    for capability in DATA_CAPABILITIES
}
BUSINESS_TOOLS["table_query"] = "datahub_query_table"


class DatabaseSchemaParameters(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    database: str | None = Field(default=None, min_length=1, max_length=128)
    table: str | None = Field(default=None, min_length=1, max_length=128)

    @model_validator(mode="after")
    def ordered_scope(self):
        if self.table and not self.database:
            raise ValueError("查询表结构前必须指定数据库")
        return self


class TableFilter(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    column: str = Field(min_length=1, max_length=128)
    operator: Literal["eq", "ne", "lt", "lte", "gt", "gte", "in", "between", "is_null", "not_null"]
    value: Any = None

    @model_validator(mode="after")
    def valid_value(self):
        if self.operator == "in" and (
            not isinstance(self.value, list) or not 1 <= len(self.value) <= 100
        ):
            raise ValueError("IN 必须包含 1 到 100 个值")
        if self.operator == "between" and (
            not isinstance(self.value, list) or len(self.value) != 2
        ):
            raise ValueError("BETWEEN 必须包含两个值")
        if self.operator not in {"in", "between", "is_null", "not_null"} and isinstance(
            self.value, (dict, list)
        ):
            raise ValueError("比较值必须是标量")
        return self


class TableOrder(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    column: str = Field(min_length=1, max_length=128)
    direction: Literal["asc", "desc"] = "asc"


class TableQueryParameters(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    database: str = Field(min_length=1, max_length=128)
    table: str = Field(min_length=1, max_length=128)
    columns: list[str] = Field(min_length=1, max_length=200)
    filters: list[TableFilter] = Field(default_factory=list, max_length=20)
    order_by: list[TableOrder] = Field(default_factory=list, max_length=5)
    offset: int = Field(default=0, ge=0, le=100000)
    limit: int = Field(default=500, ge=1, le=5000)


class ToolExecutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    arguments: dict[str, Any] = Field(default_factory=dict)
    session_id: str | None = Field(default=None, pattern=r"^[a-f0-9-]{36}$")
    scope: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{0,31}$")
    source_override: str | None = Field(default=None, pattern=r"^[a-z][a-z0-9_]{0,63}$")
    refresh: bool = False
    call_id: str | None = Field(
        default=None, min_length=1, max_length=256, pattern=r"^[a-zA-Z0-9_.:-]+$"
    )

    @model_validator(mode="after")
    def concrete_source(self):
        if self.source_override == "auto":
            raise ValueError("临时指定来源须使用具体来源，自动选源请省略该字段")
        return self


class InternalCancel(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    call_id: str = Field(min_length=1, max_length=256, pattern=r"^[a-zA-Z0-9_.:-]+$")


CNSTOCK_SOURCE = "cnstock"


class BusinessQuery(BaseModel):
    """Stable DSH-facing request; provider selection stays inside DataHub."""

    model_config = ConfigDict(extra="forbid")

    capability: DataCapabilityId
    source: str = Field(default="auto", min_length=1, max_length=64, pattern=r"^[a-z0-9_]+$")
    allow_fallback: bool = Field(default=False, strict=True)
    parameters: dict[str, Any] = Field(default_factory=dict)
    refresh: bool = Field(default=False, strict=True)
    purpose: Literal["display", "research", "backtest"] = "research"
    quality: Literal["strict", "allow_stale"] = "strict"
    as_of: datetime | None = None
    required_semantics: Literal["cn_stock_daily_cny_share_v1"] | None = None
    limit_before_search: bool = Field(default=False, strict=True, exclude=True)

    @model_validator(mode="after")
    def safe_parameters(self):
        if self.required_semantics is not None:
            from .providers import ProviderError, cn_stock_identity

            if (
                self.capability != "market_bars"
                or self.parameters.get("asset_type") != "stock"
                or self.parameters.get("frequency") != "daily"
                or self.parameters.get("adjustment") != "none"
            ):
                raise ValueError("规范原始日线合同仅支持明确沪深股票daily/none")
            try:
                cn_stock_identity(self.parameters.get("asset"))
            except ProviderError as exc:
                raise ValueError("规范原始日线合同证券身份非法") from exc
        if self.quality == "allow_stale" and self.purpose != "display":
            raise ValueError("只有展示查询可以显式接受陈旧数据")
        if (
            self.capability == "search_news"
            and "channel" in self.parameters
            and self.source != CNSTOCK_SOURCE
        ):
            raise ValueError("cnstock_source_required")
        if self.as_of is not None and self.as_of.tzinfo is None:
            raise ValueError("历史时点必须包含时区")
        if self.as_of is not None and self.as_of > datetime.now(UTC):
            raise ValueError("历史时点不能位于未来")
        if self.purpose == "backtest" and self.as_of is None:
            raise ValueError("正式回测必须明确历史时点")
        if len(self.parameters) > 20:
            raise ValueError("业务参数过多")
        forbidden = {
            "url",
            "headers",
            "credential",
            "credentials",
            "api_key",
            "token",
            "module",
            "path",
        }
        if forbidden.intersection(self.parameters):
            raise ValueError("业务参数不能包含地址、凭据、模块或路径")
        unexpected = set(self.parameters).difference(CAPABILITY_PARAMETERS[self.capability])
        if unexpected:
            raise ValueError("业务参数不属于该数据能力")
        encoded = json.dumps(self.parameters, ensure_ascii=False, sort_keys=True, default=str)
        if len(encoded.encode()) > 32 * 1024:
            raise ValueError("业务参数过大")
        if self.capability == "database_schema":
            DatabaseSchemaParameters.model_validate(self.parameters)
        elif self.capability == "table_query":
            TableQueryParameters.model_validate(self.parameters)
            if self.source not in {"auto", "mysql"}:
                raise ValueError("表查询仅支持已配置的 MySQL 来源")
        elif self.capability == "market_activity":
            days = self.parameters.get("dates")
            if self.parameters.get("dataset") == "chip_turnover":
                if (
                    set(self.parameters) != {"asset", "dataset", "dates"}
                    or not isinstance(days, list)
                    or not 1 <= len(days) <= 32
                    or any(
                        not isinstance(d, str) or date.fromisoformat(d).isoformat() != d
                        for d in days
                    )
                    or days != sorted(set(days))
                ):
                    raise ValueError("筹码换手率仅支持单证券、至多32个唯一有序日期")
            elif "dates" in self.parameters:
                raise ValueError("离散日期仅属于封闭筹码换手率区块")
        elif self.capability == "factor_macro":
            if self.source == "tinysoft":
                validate_adjustment_parameters(self.parameters)
            elif "dates" in self.parameters and self.source != "auto":
                raise ValueError("显式日期因子查询仅支持天软")
        return self

    def fingerprint(self, *, include_refresh=False):
        value = self.model_dump(exclude=set() if include_refresh else {"refresh"})
        # Existing receipts are immutable: default policy retains the v1 digest.
        for key, default in (
            ("purpose", "research"),
            ("quality", "strict"),
            ("as_of", None),
            ("required_semantics", None),
        ):
            if value.get(key) == default:
                value.pop(key, None)
        if self.limit_before_search:
            value["limit_before_search"] = True
        if self.as_of is not None:
            value["as_of"] = self.as_of.isoformat()
        return hashlib.sha256(
            json.dumps(["business-1.0.0", value], sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()


class InternalBusinessQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    session_id: str = Field(pattern=r"^[a-f0-9-]{36}$")
    call_id: str = Field(min_length=1, max_length=256, pattern=r"^[a-zA-Z0-9_.:-]+$")
    query: BusinessQuery


_US_STOCK_ASSET = re.compile(r"^((?=[A-Z0-9.\-]{1,16}\.US$)[A-Z][A-Z0-9]*(?:[.\-][A-Z0-9]+)*)\.US$")
_HK_STOCK_ASSET = re.compile(r"^([0-9]{1,5})\.HK$", re.IGNORECASE)


def hk_stock_symbol(value: str) -> str | None:
    """Recognize canonical Hong Kong equity symbols (e.g. 00700.HK)."""
    match = _HK_STOCK_ASSET.fullmatch(value.strip()) if isinstance(value, str) else None
    if match is None or not int(match.group(1)):
        return None
    return f"{match.group(1).zfill(5)}.HK"


def us_stock_symbol(value: str) -> str | None:
    """Return bare US ticker when asset uses explicit ``.US`` suffix, else None."""
    if not isinstance(value, str):
        return None
    match = _US_STOCK_ASSET.fullmatch(value)
    return match.group(1) if match else None


def foreign_equity(target: str) -> str | None:
    return hk_stock_symbol(target) or (target if us_stock_symbol(target) else None)


def stock_kline_query(
    asset: str,
    start_date: str,
    end_date: str,
    *,
    adjustment: Literal["none", "qfq", "hfq"] = "none",
    source: str = "auto",
    refresh: bool = False,
) -> BusinessQuery:
    """Shared completed daily-stock contract for asset pages and MCP tools."""
    from .providers import ProviderError, cn_stock_identity

    try:
        if adjustment not in {"none", "qfq", "hfq"}:
            raise ValueError("invalid_adjustment")
        foreign = foreign_equity(asset)
        if foreign:
            if adjustment != "none":
                raise ValueError("unsupported_overseas_adjustment")
            asset = foreign
        elif cn_stock_identity(asset, allow_bj=True) != asset:
            raise ValueError("invalid_asset")
        start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
        if start.isoformat() != start_date or end.isoformat() != end_date or start > end:
            raise ValueError("invalid_date_range")
        zone = "Asia/Shanghai"
        if foreign:
            zone = "Asia/Hong_Kong" if asset.endswith(".HK") else "America/New_York"
        today = datetime.now(ZoneInfo(zone)).date()
        if end > today:
            raise ValueError("future_provider_date")
        if end == today:
            raise ValueError("daily_history_requires_prior_session")
    except ProviderError:
        log.warning("stock_kline_contract_rejected", code="invalid_asset")
        raise ValueError("invalid_asset") from None
    except (TypeError, ValueError) as exc:
        log.warning("stock_kline_contract_rejected", error_type=type(exc).__name__)
        raise ValueError(
            str(exc) if isinstance(exc, ValueError) else "invalid_date_range"
        ) from None
    query = BusinessQuery(
        capability="market_bars",
        source=source,
        refresh=refresh,
        allow_fallback=bool(foreign and source == "auto"),
        # The reviewed raw CNY/share guarantee only covers Shanghai and Shenzhen.
        required_semantics=(
            RAW_STOCK_SEMANTICS if asset.endswith((".SH", ".SZ")) and adjustment == "none" else None
        ),
        parameters={
            "asset": asset,
            "asset_type": "stock",
            "start_date": start_date,
            "end_date": end_date,
            "frequency": "daily",
            "adjustment": adjustment,
        },
    )
    log.info("stock_kline_contract_validated", adjustment=adjustment)
    return query


def stock_quote_query(
    assets: list[str] | tuple[str, ...],
    fields: list[str] | tuple[str, ...] | None = None,
    *,
    source: str = "auto",
    refresh: bool = False,
) -> BusinessQuery:
    """Shared snapshot contract for asset pages and the ``get_stock_quote`` tool.

    Same shape as :func:`stock_kline_query`: validate identity and field
    membership here, so callers (asset API, MCP tool, automation) cannot drift
    into different parameter spellings for the same capability.
    """
    from .providers import ProviderError, cn_stock_identity

    try:
        requested = list(assets)
        if not 1 <= len(requested) <= STOCK_QUOTE_MAX_ASSETS:
            raise ValueError("invalid_asset_count")
        if len(set(requested)) != len(requested):
            raise ValueError("invalid_asset")
        identities = []
        markets = set()
        for asset in requested:
            if overseas := foreign_equity(asset):
                identities.append(overseas)
                markets.add(overseas[-2:])
            else:
                if cn_stock_identity(asset, allow_bj=True) != asset:
                    raise ValueError("invalid_asset")
                identities.append(asset)
                markets.add("CN")
        if len(markets) != 1 or len(set(identities)) != len(identities):
            raise ValueError("invalid_asset")
        if source == "auto" and "CN" not in markets:
            source = "ext_gjresearch"
        selected = list(fields) if fields is not None else ["price"]
        if not selected or any(field not in STOCK_QUOTE_FIELDS for field in selected):
            raise ValueError("invalid_quote_field")
        if len(set(selected)) != len(selected):
            raise ValueError("invalid_quote_field")
    except ProviderError:
        log.warning("stock_quote_contract_rejected", code="invalid_asset")
        raise ValueError("invalid_asset") from None
    except (TypeError, ValueError) as exc:
        log.warning("stock_quote_contract_rejected", error_type=type(exc).__name__)
        raise ValueError(
            str(exc)
            if isinstance(exc, ValueError) and str(exc).startswith("invalid_")
            else "invalid_asset"
        ) from None
    query = BusinessQuery(
        capability="market_snapshot",
        source=source,
        refresh=refresh,
        parameters={
            "assets": identities,
            "asset_type": "stock",
            "fields": selected,
        },
    )
    log.info("stock_quote_contract_validated")
    return query
