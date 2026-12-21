"""Static DataHub capability/source catalog. Reads configuration only; never imports providers."""

from __future__ import annotations

import importlib.metadata as importlib_metadata
import os
from datetime import datetime
from importlib.util import find_spec
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .adjustment_contract import SERIES
from .contracts import CNSTOCK_SOURCES, DataCapabilityId
from .external_sources import catalog_entries

CNSTOCK_ARCHIVE = Path("/Volumes/WorkDisk/Data/market-pulse/db/market_pulse.sqlite3")

IntegrationState = Literal["ready", "blocked_config", "blocked_dependency", "disabled", "error"]
HealthState = Literal["untested", "checking", "healthy", "degraded", "unavailable"]


class SourceReadiness(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code_exists: bool
    integration_completed: bool
    configured: bool
    dependency_ready: bool
    allowed: bool
    callable: bool
    integration_state: IntegrationState
    health: HealthState = "untested"
    last_checked_at: datetime | None = None
    failure_code: str | None = Field(default=None, pattern=r"^[a-z0-9_]+$")
    duration_ms: int | None = Field(default=None, ge=0)


class DataSourceDescriptor(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    family: Literal["formal", "datahub", "legacy"]
    source_type: Literal[
        "official", "professional", "public", "library", "search", "local", "database"
    ]
    description: str
    auth_type: Literal["none", "api_key", "account", "terminal", "local"]
    config_keys: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)
    markets: list[str] = Field(default_factory=list)
    fee: Literal["free", "account", "possibly_metered", "unknown"]
    limitations: list[str] = Field(default_factory=list)
    readiness: SourceReadiness


class DatasetSemantics(BaseModel):
    """Reviewed adapter scope, not account entitlement or data completeness."""

    model_config = ConfigDict(extra="forbid", strict=True)
    frequencies: list[str] | None = None
    adjustments: list[str] | None = None
    historical_point_in_time: bool | None = None
    units: dict[str, str] | None = None
    currency: str | None = None
    query_defaults: dict[str, str] = Field(default_factory=dict)


class ProviderBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    capability_id: str
    source_id: str
    datasets: list[str]
    priority: int = Field(ge=1)
    markets: list[str] = Field(default_factory=list)
    assets: list[str] = Field(default_factory=list)
    coverage: str
    implemented: bool
    semantics: dict[str, DatasetSemantics] = Field(default_factory=dict)


class DataCapability(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    category: str
    description: str
    tool_id: str
    canonical_tools: list[str] = Field(default_factory=list)
    parameters: list[dict]
    fields: list[str]
    markets: list[str]
    assets: list[str]
    source_count: int = 0
    callable_source_count: int = 0


CAPABILITY_PRIMARY_TOOL: dict[DataCapabilityId, str] = {
    "fund_data": "get_fund_detail",
    "market_bars": "get_stock_kline",
    "market_snapshot": "get_stock_quote",
    "financials": "get_stock_financials",
    "search_news": "get_financial_news",
    "search_assets": "search_assets",
    "trading_calendar": "get_trading_calendar",
    "index_data": "get_index_quote",
    "market_activity": "get_stock_flow_margin",
    "company_profile": "get_stock_profile",
    "risk_metrics": "get_stock_risk_metrics",
    "bond_data": "get_bond_basicinfo",
    "factor_macro": "get_economic_series",
    "external_data": "query_external_dataset",
    "table_query": "query_database_table",
    "search_announcements": "search_announcements",
    "search_research": "search_research_reports",
    "market_intraday": "get_stock_quote",
    "search_web": "web_search",
    "database_schema": "get_database_schema",
    "derivatives_data": "get_futures_kline",
    "industry_alt_data": "get_industry_chain_metrics",
    "quant_factor_data": "search_quant_factors",
}


SourceSpec = tuple[str, str, str, str, str, list[str], list[str], list[str], str, str]
CapabilitySpec = tuple[DataCapabilityId, str, str, str, list[str], list[str], list[str], list[str]]

SOURCE_SPECS: tuple[SourceSpec, ...] = (
    (
        "wind",
        "Wind",
        "formal",
        "professional",
        "terminal",
        [],
        ["xlwings"],
        ["A股"],
        "account",
        "专业终端；当前 DataHub 仅通过本机授权的 Wind Excel 会话读取 A 股数据。",
    ),
    (
        "tinysoft",
        "天软",
        "formal",
        "professional",
        "terminal",
        ["CJ_KEY"],
        ["cjpy"],
        ["A股", "基金目录"],
        "account",
        "已接入沪深北A股目录、行情快照、估值、财务摘要、股东、行业、两融及公告事件；复权仍限既有封闭定义。资金流构成、完整财报及其他登记能力不据此视为已实现。",
    ),
    (
        "ifind",
        "iFinD",
        "legacy",
        "professional",
        "terminal",
        ["IFIND_ACCOUNTS_JSON", "IFIND_USERNAME"],
        ["iFinDPy"],
        ["A股", "宏观"],
        "account",
        "旧适配器，尚未完成 DataHub 查询边界。",
    ),
    (
        "akshare",
        "AKShare",
        "formal",
        "library",
        "none",
        [],
        ["akshare"],
        ["A股", "基金", "宏观"],
        "free",
        "公开聚合库；上游口径与可用性可能变化。",
    ),
    (
        "bea_archive",
        "BEA 官方发布档案",
        "formal",
        "official",
        "none",
        [],
        [],
        ["美国宏观"],
        "unknown",
        "无需账号读取已审核的2024Q2 GDP初值与第二次发布；仅限定历史截止区间，不代表当前终值或完整历史。",
    ),
    (
        "baostock",
        "BaoStock",
        "formal",
        "library",
        "none",
        [],
        ["baostock"],
        ["A股"],
        "free",
        "原始日线、目录/日历及季度末盈利能力快照；不推定单季流量、归母口径或历史修订完整。",
    ),
    (
        "openbb",
        "OpenBB",
        "formal",
        "library",
        "none",
        [],
        ["openbb"],
        ["美股"],
        "free",
        "可选 SDK，独立解释器子进程执行；固定美股日线、报表与 ETF 持仓参考，经第三方 provider 转发。",
    ),
    (
        "tushare",
        "Tushare",
        "datahub",
        "professional",
        "api_key",
        ["TUSHARE_TOKEN"],
        [],
        ["A股"],
        "possibly_metered",
        "纯 HTTP 接口接入 A 股证券目录、交易日历、原始日线与财务指标（积分与权限影响覆盖）。",
    ),
    (
        "yahoo",
        "Yahoo Finance",
        "formal",
        "public",
        "none",
        [],
        ["yfinance"],
        ["美股", "港股", "全球指数"],
        "free",
        "非官方聚合入口；中国市场字段覆盖有限。",
    ),
    (
        "chinastock",
        "ChinaStock",
        "legacy",
        "library",
        "none",
        [],
        [],
        ["A股", "宏观"],
        "unknown",
        "旧聚合适配器，尚未完成 DataHub 查询边界。",
    ),
    (
        "local_cache",
        "本地数据 / 缓存",
        "legacy",
        "local",
        "local",
        [],
        [],
        ["已缓存范围"],
        "free",
        "只读取已授权的会话快照，不跨会话复用。",
    ),
    (
        "csindex",
        "中证指数",
        "formal",
        "official",
        "none",
        [],
        [],
        ["中证指数"],
        "free",
        "官方指数成分与估值页面；尚未迁入按需 DataHub。",
    ),
    (
        "szse",
        "深交所",
        "formal",
        "official",
        "none",
        [],
        [],
        ["深市"],
        "free",
        "现有 SourceSpec 已停用，恢复前不可调用。",
    ),
    (
        "cninfo",
        "巨潮资讯",
        "formal",
        "official",
        "none",
        [],
        [],
        ["A股公告"],
        "free",
        "现有 SourceSpec 已停用，恢复前不可调用。",
    ),
    (
        "cls",
        "财联社",
        "datahub",
        "public",
        "none",
        [],
        [],
        ["中国市场资讯"],
        "free",
        "财联社公开电报。",
    ),
    (
        "cnstock_flash",
        "中国证券网快讯",
        "formal",
        "public",
        "none",
        [],
        [],
        ["中国市场资讯"],
        "free",
        "显式选源读取 Market Pulse 本地归档，非实时，无需登录。",
    ),
    (
        "cnstock_news",
        "中国证券网新闻",
        "formal",
        "public",
        "none",
        [],
        [],
        ["中国市场资讯"],
        "free",
        "显式选源读取 Market Pulse 本地归档，非实时，无需登录。",
    ),
    (
        "zhiqiu_reports",
        "知丘研报",
        "formal",
        "public",
        "account",
        ["ZQ_ACCOUNTS_JSON", "ZQ_ACCOUNTS"],
        [],
        ["A股研报", "一致预期", "企业图谱", "A/H公告与评级"],
        "account",
        "已接入内外资卖方研报检索/详情/原版PDF/AI问答、一致盈利预测、企业知识图谱、产业链产品股、图表检索、晨会、概念日报、分析师覆盖及A/H公告与信用评级；多账号池轮动，不向模型暴露凭据。",
    ),
    (
        "zhiqiu_wechat",
        "知丘公众号",
        "formal",
        "public",
        "account",
        ["ZQ_ACCOUNTS_JSON", "ZQ_ACCOUNTS"],
        [],
        ["公众号文章", "舆情排雷", "快讯与互动易"],
        "account",
        "已接入投研公众号检索与全文、财经快讯、财经新闻、重要舆情/负面排雷、事件预警、交易所互动易问答、焦点资讯及全站热搜；共享知丘多账号池轮动。",
    ),
    (
        "zhiqiu_transcript",
        "知丘纪要",
        "formal",
        "public",
        "account",
        ["ZQ_ACCOUNTS_JSON", "ZQ_ACCOUNTS"],
        [],
        ["会议纪要", "投资者关系", "路演日历"],
        "account",
        "已接入智能会议纪要检索与结构化全文、投资者关系活动记录表（含PDF线索）、券商路演邀请及会议日历；共享知丘多账号池轮动。",
    ),
    (
        "gsdatabase",
        "国盛金工 GSDatabase",
        "formal",
        "public",
        "account",
        ["GSDATABASE_USERNAME", "GSDATABASE_PASSWORD", "GSDATABASE_TOKEN"],
        [],
        ["A股高频因子", "指增组合", "ETF轮动", "风格行业轮动", "宏观配置"],
        "account",
        "已接入国盛证券金工官方 OpenAPI v1 与宏观模块：7 大高频 L2/逐笔因子簇（115 因子）、7 合成信号、275 传统因子、14 个 A 股指增与 ETF 资金流轮动组合持仓权重、16 风格与中信/ETF 行业赔率趋势拥挤度、六周期/美元流动性/外资情绪/多资产 ETF 配置与资产择时；凭据保存在本机凭据库。",
    ),
    (
        "eastmoney_fund",
        "东方财富基金",
        "datahub",
        "public",
        "none",
        [],
        [],
        ["公募基金"],
        "free",
        "净值、基本资料、分红与已披露持仓已完成按需适配。",
    ),
    (
        "eastmoney_market",
        "东方财富公开市场行情",
        "datahub",
        "public",
        "none",
        [],
        [],
        ["A股"],
        "free",
        "沪深北 A 股全市场报价、行业/概念板块、成分股、板块资金流与交易日历公开适配器。",
    ),
    (
        "global_indices",
        "全球指数公开行情",
        "datahub",
        "public",
        "none",
        [],
        [],
        ["A股", "港股", "美股", "全球"],
        "free",
        "腾讯财经九个固定指数及港美个股不复权日线，成交量单位未核实。",
    ),
    (
        "tavily",
        "Tavily",
        "datahub",
        "search",
        "api_key",
        ["TAVILY_API_KEY"],
        [],
        ["公开网页"],
        "possibly_metered",
        "联网搜索 Provider，支持面向 AI 的英文/全球实时网页与研报检索。",
    ),
    (
        "bocha",
        "博查搜索",
        "datahub",
        "search",
        "api_key",
        ["BOCHA_API_KEY"],
        [],
        ["公开网页", "中文资讯"],
        "possibly_metered",
        "联网搜索 Provider，支持中文财经新闻与公开网页检索。",
    ),
    (
        "bing",
        "Bing Search",
        "legacy",
        "search",
        "api_key",
        ["BING_API_KEY"],
        [],
        ["公开网页"],
        "possibly_metered",
        "旧网页搜索占位项（微软独立 Bing Search API 已停服，仅保留历史凭据清理兼容）。",
    ),
    (
        "mysql",
        "用户 MySQL 数据库",
        "datahub",
        "database",
        "account",
        [],
        ["PyMySQL", "keyring"],
        ["用户数据库"],
        "account",
        "用户在本机配置；仅支持受控单表只读查询，required_no_verify 不验证 TLS 证书。",
    ),
)

CAPABILITY_SPECS: tuple[CapabilitySpec, ...] = (
    (
        "external_data",
        "外部数据源",
        "外部资料",
        "查询已整理的外部来源：先读取 catalog，按 source、dataset 和目录参数取数；保留原字段与来源。",
        ["dataset", "arguments_json", "limit"],
        ["provider_native_fields"],
        ["全球"],
        ["多资产"],
    ),
    (
        "search_assets",
        "证券目录",
        "基础资料",
        "识别股票、基金和指数代码。",
        ["query", "market", "asset_type"],
        ["asset_id", "code", "name", "market", "asset_type"],
        ["A股", "基金"],
        ["股票", "基金", "指数"],
    ),
    (
        "trading_calendar",
        "交易日历",
        "市场基础",
        "读取交易日与开闭市标记。",
        ["market", "start_date", "end_date"],
        ["date", "is_open"],
        ["A股"],
        ["市场"],
    ),
    (
        "market_bars",
        "历史行情",
        "行情",
        "读取日线等历史行情及复权口径。",
        ["asset", "asset_type", "start_date", "end_date", "frequency", "adjustment"],
        ["date", "open", "high", "low", "close", "volume"],
        ["A股", "港股", "美股"],
        ["股票", "指数", "ETF"],
    ),
    (
        "market_snapshot",
        "实时快照",
        "行情",
        "读取当前或最近可得行情快照。",
        ["assets", "asset_type", "fields"],
        ["as_of", "price", "change_pct", "volume"],
        ["A股", "港股", "美股"],
        ["股票", "指数", "ETF"],
    ),
    (
        "market_intraday",
        "分时行情",
        "行情",
        "读取单只标的日内分钟级走势与分时报价。",
        ["asset", "asset_type", "begin", "end", "fields"],
        ["time", "price", "volume", "amount"],
        ["A股", "基金", "指数"],
        ["股票", "基金", "指数"],
    ),
    (
        "index_data",
        "指数数据",
        "指数",
        "读取指数行情、成分和估值。",
        ["index", "dataset", "date"],
        ["date", "constituent", "weight", "valuation"],
        ["A股", "全球"],
        ["指数"],
    ),
    (
        "financials",
        "财务数据",
        "财务",
        "读取财务报表与标准化指标。",
        ["asset", "statements", "periods"],
        ["report_period", "field", "value", "unit"],
        ["A股", "港股", "美股"],
        ["股票"],
    ),
    (
        "market_activity",
        "资金与交易事件",
        "市场活动",
        "读取资金流、融资融券、大宗交易和股东信息。",
        ["asset", "dataset", "start_date", "end_date"],
        ["date", "event_type", "value", "unit"],
        ["A股"],
        ["股票", "市场"],
    ),
    (
        "company_profile",
        "公司档案与主营",
        "基础资料",
        "读取公司基本档案、主营构成、行业归属与经营要点。",
        ["asset", "dataset", "question", "lang"],
        ["field", "value", "category"],
        ["A股"],
        ["股票"],
    ),
    (
        "risk_metrics",
        "风险与波动指标",
        "风险分析",
        "读取 Beta、Alpha、波动率、Sharpe 与 VaR 等风险指标。",
        ["asset", "question", "lang", "start_date", "end_date"],
        ["metric", "value", "period"],
        ["A股", "美股"],
        ["股票"],
    ),
    (
        "bond_data",
        "债券数据",
        "债券",
        "读取债券基本档案、发债主体信息、报价估值与主体财务数据。",
        ["asset", "code", "dataset", "question", "lang", "start_date", "end_date"],
        ["bond_code", "field", "value"],
        ["中国债市"],
        ["债券"],
    ),
    (
        "factor_macro",
        "因子与宏观",
        "因子宏观",
        "读取因子表、技术指标和宏观序列。",
        ["series", "assets", "dates", "start_date", "end_date"],
        ["date", "series", "value", "unit"],
        ["A股", "宏观"],
        ["股票", "宏观"],
    ),
    (
        "fund_data",
        "基金数据",
        "基金",
        "读取基金净值、基本资料、分红、持仓或目录。",
        ["dataset", "code", "start_date", "end_date", "year", "limit"],
        ["date", "value", "report_period", "disclosure_date"],
        ["中国公募"],
        ["主动基金", "ETF"],
    ),
    (
        "search_news",
        "新闻与快讯",
        "资讯",
        "按关键词或最新时间读取结构化新闻与电报。",
        ["query", "limit", "start_date", "end_date"],
        ["published_at", "title", "content", "source_url"],
        ["中国市场", "全球"],
        ["新闻"],
    ),
    (
        "search_announcements",
        "公司公告",
        "公告",
        "搜索交易所或法定披露公告。",
        ["asset", "query", "start_date", "end_date"],
        ["published_at", "title", "document_url"],
        ["A股"],
        ["公告"],
    ),
    (
        "search_research",
        "研究资料",
        "研究",
        "搜索研报、公众号和会议纪要。",
        ["query", "document_type", "limit"],
        ["published_at", "title", "summary", "source_url"],
        ["A股"],
        ["研报", "纪要", "公众号"],
    ),
    (
        "search_web",
        "网页搜索",
        "网页",
        "通过已配置的受控搜索供应商检索公开网页。",
        ["query", "limit"],
        ["title", "snippet", "url"],
        ["公开网页"],
        ["网页"],
    ),
    (
        "database_schema",
        "数据库目录",
        "数据源",
        "逐级读取用户 MySQL 数据库、表、视图和列结构。",
        ["database", "table"],
        ["database", "table_name", "table_type", "column_name", "column_type"],
        ["用户数据库"],
        ["数据库"],
    ),
    (
        "table_query",
        "数据库单表查询",
        "数据源",
        "对已核验的库表列执行参数化只读单表查询。",
        ["database", "table", "columns", "filters", "order_by", "offset", "limit"],
        ["用户选择列"],
        ["用户数据库"],
        ["表", "视图"],
    ),
    (
        "derivatives_data",
        "衍生品与大宗商品数据",
        "衍生品与商品",
        "查询期货合约、期货行情与持仓/仓单、期权链与隐含波动率及大宗商品现货与官方供需库存数据。",
        [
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
        ],
        ["code", "trade_date", "close", "volume", "open_interest", "iv"],
        ["中国期货", "中国期权", "全球大宗商品"],
        ["期货", "期权", "大宗商品"],
    ),
    (
        "industry_alt_data",
        "产业链与另类数据",
        "产业链与另类",
        "查询 AI/半导体七层供应链景气度指标、Polymarket 预测市场事件概率及海外基金资金流。",
        ["dataset", "metric", "series", "category", "query", "start_date", "end_date", "limit"],
        ["date", "value", "metric", "probability", "net_flow"],
        ["全球科技链", "海外市场", "预测市场"],
        ["产业链", "另类数据", "资金流"],
    ),
    (
        "quant_factor_data",
        "量化因子与风险模型",
        "量化与因子",
        "强制走索引查询 A 股 488 因子库与 MFE 组合、Barra CNE6 多因子风险模型、深度学习多模型 AI 打分、黄金七因子择时信号与金工论文知识图谱。",
        [
            "dataset",
            "view",
            "query",
            "factor_id",
            "factor_name",
            "asset",
            "model",
            "trade_date",
            "start_date",
            "end_date",
            "limit",
        ],
        ["trade_date", "stock_code", "factor_id", "factor_name", "factor_value", "signal"],
        ["A股", "港股", "黄金", "学术论文"],
        ["量化因子", "风险模型", "AI打分", "择时信号"],
    ),
)

BINDING_SPECS = {
    "search_assets": [
        ("tinysoft", ["stock_list", "fund_list"]),
        ("akshare", ["stock_master"]),
        ("baostock", ["stock_master"]),
        ("eastmoney_market", ["stock_pool"]),
        ("szse", ["listed_companies"]),
        ("tushare", ["stock_basic"]),
        ("chinastock", ["asset_search"]),
        ("local_cache", ["asset_cache"]),
    ],
    "trading_calendar": [
        ("tinysoft", ["trading_days"]),
        ("akshare", ["trading_calendar"]),
        ("baostock", ["trade_dates"]),
        ("eastmoney_market", ["trading_days"]),
        ("tushare", ["trade_cal"]),
    ],
    "market_bars": [
        ("tinysoft", ["daily_quotes"]),
        ("wind", ["daily_quotes"]),
        ("ifind", ["quotes"]),
        ("akshare", ["stock_daily", "index_daily"]),
        ("baostock", ["stock_daily"]),
        ("global_indices", ["global_index_daily", "overseas_stock_daily"]),
        ("tushare", ["daily"]),
        ("yahoo", ["stock_daily"]),
        ("chinastock", ["quotes"]),
        ("local_cache", ["price_cache"]),
    ],
    "market_snapshot": [
        ("tinysoft", ["table_data"]),
        ("wind", ["realtime"]),
        ("ifind", ["quotes"]),
        ("akshare", ["spot"]),
        ("eastmoney_market", ["quotes"]),
        ("yahoo", ["stock_info"]),
        ("chinastock", ["quotes"]),
    ],
    "market_intraday": [
        ("tinysoft", ["minute_bars"]),
        ("wind", ["intraday"]),
        ("akshare", ["minute_bars"]),
    ],
    "index_data": [
        ("csindex", ["index_constituents", "index_valuation"]),
        ("tinysoft", ["daily_quotes"]),
        ("wind", ["quotes"]),
        ("akshare", ["index_daily"]),
        (
            "eastmoney_market",
            ["price_indicators", "basicinfo", "technicals", "boards", "flows", "members"],
        ),
        ("global_indices", ["global-v1"]),
        ("yahoo", ["index_daily"]),
    ],
    "financials": [
        ("tinysoft", ["table_data"]),
        ("wind", ["financial_statements"]),
        ("ifind", ["financials"]),
        ("akshare", ["financials", "income_statement"]),
        ("baostock", ["quarterly_profitability", "quarterly_cash_flow_ratios"]),
        ("tushare", ["fina_indicator"]),
        ("yahoo", ["financials"]),
        ("chinastock", ["financials"]),
    ],
    "market_activity": [
        (
            "tinysoft",
            [
                "margin_trading",
                "holder_data",
                "holder_details",
                "industry",
                "events",
                "chip_turnover",
            ],
        ),
        ("wind", ["fund_flow", "margin_trading", "holder_data"]),
        ("ifind", ["fund_flow", "industry"]),
        ("chinastock", ["fund_flow", "sentiment"]),
        ("akshare", ["fund_flow"]),
    ],
    "company_profile": [
        ("tinysoft", ["profile"]),
        ("wind", ["basicinfo"]),
        ("akshare", ["company_profile"]),
        ("baostock", ["company_basic"]),
    ],
    "risk_metrics": [
        ("wind", ["risk_metrics"]),
    ],
    "bond_data": [
        (
            "wind",
            [
                "bond_basicinfo",
                "bond_issuer_info",
                "bond_market_data",
                "bond_financial_data",
            ],
        ),
        ("akshare", ["bond_spot", "bond_yield"]),
    ],
    "factor_macro": [
        ("tinysoft", list(SERIES)),
        ("ifind", ["macro", "technical"]),
        ("chinastock", ["macro", "technical"]),
        ("akshare", ["cpi", "gdp", "pmi", "m2"]),
        ("bea_archive", ["us_real_gdp_qoq_saar"]),
    ],
    "fund_data": [
        ("eastmoney_fund", ["fund_nav", "fund_profile", "fund_distributions", "fund_holdings"]),
        ("tinysoft", ["fund_list"]),
        ("akshare", ["fund_search", "fund_info"]),
        ("wind", ["fund_info", "fund_nav"]),
    ],
    "search_news": [
        ("cls", ["telegram"]),
        ("cnstock_flash", ["flash"]),
        ("cnstock_news", ["news"]),
        (
            "zhiqiu_wechat",
            [
                "news",
                "news_detail",
                "cast",
                "auto_news",
                "imp_news",
                "event",
                "interaction",
                "focus",
                "hot_search",
            ],
        ),
        ("akshare", ["news"]),
        ("yahoo", ["news"]),
        ("baostock", ["news"]),
    ],
    "search_announcements": [
        ("zhiqiu_reports", ["announcement", "rating"]),
        ("cninfo", ["announcements"]),
        ("szse", ["company_info"]),
    ],
    "search_research": [
        (
            "zhiqiu_reports",
            [
                "report",
                "pdf",
                "report_detail",
                "docqa",
                "expect",
                "graph",
                "product_stocks",
                "hot_products",
                "chart",
                "chart_image",
                "chart_excel",
                "comment",
                "morning",
                "concept_daily",
                "announcement",
                "rating",
                "analyst",
                "rights",
                "dictionaries",
            ],
        ),
        (
            "zhiqiu_transcript",
            ["meeting", "meeting_detail", "investor", "investor_pdf", "conf", "conf_calendar"],
        ),
        (
            "zhiqiu_wechat",
            [
                "news",
                "news_detail",
                "cast",
                "auto_news",
                "imp_news",
                "event",
                "interaction",
                "focus",
                "hot_search",
            ],
        ),
    ],
    "search_web": [
        ("bocha", ["web_search"]),
        ("tavily", ["web_search"]),
        ("bing", ["web_search"]),
    ],
    "database_schema": [("mysql", ["databases", "tables", "columns"])],
    "table_query": [("mysql", ["single_table_select"])],
    "quant_factor_data": [
        (
            "mysql",
            [
                "factor_catalog",
                "factor_values",
                "cne6_risk",
                "ai_scores",
                "gold_timing",
                "quant_papers",
            ],
        ),
        (
            "gsdatabase",
            [
                "gs_factors",
                "gs_portfolios",
                "gs_rotation",
                "gs_macro",
            ],
        ),
    ],
}

INTEGRATED = {
    "eastmoney_fund",
    "eastmoney_market",
    "global_indices",
    "cls",
    *CNSTOCK_SOURCES,
    "tinysoft",
    "akshare",
    "mysql",
    "wind",
    "baostock",
    "bea_archive",
    "openbb",
    "zhiqiu_reports",
    "zhiqiu_wechat",
    "zhiqiu_transcript",
    "gsdatabase",
    "tushare",
    "tavily",
    "bocha",
}
DISABLED = {"szse", "cninfo"}
IMPLEMENTED_BINDINGS = {
    ("bea_archive", "factor_macro"),
    ("baostock", "search_assets"),
    ("baostock", "trading_calendar"),
    ("baostock", "market_bars"),
    ("baostock", "financials"),
    ("tinysoft", "search_assets"),
    ("tinysoft", "trading_calendar"),
    ("tinysoft", "market_bars"),
    ("tinysoft", "market_snapshot"),
    ("tinysoft", "market_intraday"),
    ("tinysoft", "index_data"),
    ("tinysoft", "factor_macro"),
    ("tinysoft", "financials"),
    ("tinysoft", "market_activity"),
    ("akshare", "search_assets"),
    ("akshare", "trading_calendar"),
    ("akshare", "market_bars"),
    ("akshare", "market_snapshot"),
    ("akshare", "financials"),
    ("akshare", "market_activity"),
    ("akshare", "factor_macro"),
    ("wind", "market_bars"),
    ("wind", "market_snapshot"),
    ("wind", "index_data"),
    ("wind", "financials"),
    ("wind", "market_activity"),
    ("eastmoney_market", "search_assets"),
    ("eastmoney_market", "trading_calendar"),
    ("eastmoney_market", "market_snapshot"),
    ("eastmoney_market", "index_data"),
    ("zhiqiu_reports", "search_research"),
    ("zhiqiu_reports", "search_announcements"),
    ("zhiqiu_transcript", "search_research"),
    ("zhiqiu_wechat", "search_research"),
    ("zhiqiu_wechat", "search_news"),
    ("global_indices", "index_data"),
    ("global_indices", "market_bars"),
    ("eastmoney_fund", "fund_data"),
    ("cls", "search_news"),
    *((sid, "search_news") for sid in CNSTOCK_SOURCES),
    ("mysql", "quant_factor_data"),
    ("gsdatabase", "quant_factor_data"),
    ("tushare", "search_assets"),
    ("tushare", "trading_calendar"),
    ("tushare", "market_bars"),
    ("tushare", "financials"),
    ("tavily", "search_web"),
    ("bocha", "search_web"),
}
BINDING_ASSETS = {
    ("baostock", "financials"): ["股票"],
    ("tinysoft", "financials"): ["股票"],
    ("tinysoft", "index_data"): ["指数"],
    ("tinysoft", "market_activity"): ["股票"],
    ("tinysoft", "factor_macro"): ["股票"],
    ("wind", "market_bars"): ["股票"],
    ("wind", "market_snapshot"): ["股票"],
}

# Dataset-specific facts match the reviewed adapters. Unlisted facts stay unknown.
BINDING_SEMANTICS = {
    ("baostock", "financials"): {
        "quarterly_cash_flow_ratios": {
            "historical_point_in_time": False,
            "frequencies": ["quarterly"],
        },
        "quarterly_profitability": {
            "historical_point_in_time": False,
            "currency": "CNY",
            "units": {"netProfit": "CNY", "MBRevenue": "CNY"},
        },
    },
    ("bea_archive", "factor_macro"): {
        "us_real_gdp_qoq_saar": {
            "frequencies": ["quarterly"],
            "historical_point_in_time": True,
            "units": {"value": "percent_qoq_saar"},
        },
    },
    ("baostock", "market_bars"): {
        "stock_daily": {
            "frequencies": ["daily"],
            "adjustments": ["none"],
            "historical_point_in_time": False,
            "units": {
                "open": "currency_per_share",
                "high": "currency_per_share",
                "low": "currency_per_share",
                "close": "currency_per_share",
                "volume": "share",
                "turnover": "currency",
            },
            "currency": "CNY",
            "query_defaults": {"frequency": "daily", "adjustment": "none"},
        },
    },
    ("akshare", "market_bars"): {
        "stock_daily": {
            "frequencies": ["daily", "weekly", "monthly"],
            "adjustments": ["none", "qfq", "hfq"],
            "historical_point_in_time": False,
            "units": {
                "open": "currency_per_share",
                "high": "currency_per_share",
                "low": "currency_per_share",
                "close": "currency_per_share",
                "volume": "share",
                "turnover": "currency",
            },
            "currency": "CNY",
            "query_defaults": {"frequency": "daily", "adjustment": "qfq"},
        },
    },
    ("eastmoney_fund", "fund_data"): {
        "fund_nav": {
            "frequencies": ["daily"],
            "query_defaults": {"frequency": "daily", "adjustment": "none"},
            "adjustments": ["none"],
            "historical_point_in_time": False,
            "units": {"unit_nav": "currency/share", "cumulative_nav": "currency/share"},
        },
    },
    ("tushare", "market_bars"): {
        "daily": {
            "frequencies": ["daily"],
            "adjustments": ["none"],
            "historical_point_in_time": False,
            "currency": "CNY",
            "query_defaults": {"frequency": "daily", "adjustment": "none"},
            "units": {
                "open": "currency_per_share",
                "high": "currency_per_share",
                "low": "currency_per_share",
                "close": "currency_per_share",
                "volume": "share",
                "turnover": "currency",
            },
        },
    },
    ("wind", "market_bars"): {
        "daily_quotes": {
            "frequencies": ["daily"],
            "query_defaults": {"frequency": "daily", "adjustment": "none"},
            "adjustments": ["none", "qfq", "hfq"],
            "historical_point_in_time": False,
            "currency": "CNY",
            "units": {
                "open": "currency_per_share",
                "close": "currency_per_share",
                "volume": "share",
            },
        },
    },
}


def _configured(auth: str, keys: list[str], environ: dict[str, str]) -> bool:
    if auth in {"none", "local"}:
        return True
    if not keys:
        return False
    return any(bool(environ.get(key, "").strip()) for key in keys)


def _dependency_status(source_id: str, dependencies: list[str]) -> tuple[bool, str | None]:
    if source_id in CNSTOCK_SOURCES:
        if not CNSTOCK_ARCHIVE.is_file() or not os.access(CNSTOCK_ARCHIVE, os.R_OK):
            return False, "cnstock_archive_unavailable"
        return True, None
    if not dependencies:
        return True, None
    if source_id in {"wind", "tinysoft", "ifind", "akshare", "mysql", "baostock"}:
        try:
            modules = {
                "wind": ("xlwings",),
                "tinysoft": ("cjpy", "requests", "urllib3"),
                "ifind": ("iFinD", "iFinDPy"),
                "akshare": ("akshare",),
                "baostock": ("baostock",),
                "mysql": ("pymysql", "keyring"),
            }[source_id]
            readiness = [find_spec(module) is not None for module in modules]
            ready = any(readiness) if source_id == "ifind" else all(readiness)
            if not ready:
                return False, "blocked_dependency"
            if source_id == "tinysoft" and importlib_metadata.version("cjpy") != "0.5.2":
                return False, "dependency_version_mismatch"
            return True, None
        except importlib_metadata.PackageNotFoundError:
            return False, "blocked_dependency"
        except (ImportError, AttributeError, ValueError):
            return False, "blocked_dependency"
    return False, "blocked_dependency"


def _dependency_ready(source_id: str, dependencies: list[str]) -> bool:
    """Compatibility helper retained for callers that only need the Boolean projection."""
    return _dependency_status(source_id, dependencies)[0]


def build_catalog(
    *,
    probes: dict[str, dict] | None = None,
    environ=None,
    mysql_status: dict | None = None,
    connection_statuses: dict[str, dict] | None = None,
    local_bridge_status: dict | None = None,
    local_bridge_only: bool | None = None,
) -> dict:
    """Return a fresh JSON-ready catalog without importing or constructing any connector."""
    env = dict(os.environ if environ is None else environ)
    probe_map = probes or {}
    bridge_only = (
        local_bridge_only
        if local_bridge_only is not None
        else (env.get("RWB_TENANT_MODE") == "1" and env.get("RWB_TENANT_PRIMARY") != "1")
    )
    bridge_info: dict | None = None
    if bridge_only:
        if local_bridge_status is not None:
            bridge_info = local_bridge_status
        else:
            from .bridge_client import bridge_status_sync

            bridge_info = bridge_status_sync()
    bridge_connected = bool(bridge_info and bridge_info.get("connected"))
    bridge_sources = (
        frozenset(bridge_info.get("sources") or ())
        if bridge_connected and isinstance(bridge_info, dict)
        else frozenset()
    )
    sources = []
    for source_spec in SOURCE_SPECS:
        sid, name, family, source_type, auth, keys, deps, markets, fee, limitation = source_spec
        integrated = sid in INTEGRATED
        allowed = integrated and sid not in DISABLED
        if bridge_only:
            if sid in DISABLED or not integrated:
                configured = False
                dependency_ready = False
                dependency_failure_code = None
                state: IntegrationState = "disabled"
                probe = probe_map.get(sid, {})
                health = probe.get("health", "untested")
            elif sid in bridge_sources:
                configured = True
                dependency_ready = True
                dependency_failure_code = None
                state = "ready"
                probe = probe_map.get(sid, {})
                health = probe.get("health", "healthy")
            else:
                configured = False
                dependency_ready = False
                dependency_failure_code = (
                    "local_data_bridge_source_unavailable"
                    if bridge_connected
                    else "local_data_bridge_offline"
                )
                state = "blocked_config"
                probe = probe_map.get(sid, {})
                health = "unavailable"
            callable_now = state == "ready" and allowed and health not in {"unavailable"}
        else:
            connection_status = (connection_statuses or {}).get(sid)
            if sid == "mysql" and connection_status is None:
                connection_status = mysql_status
            if sid in {
                "wind",
                "tinysoft",
                "ifind",
                "tushare",
                "zhiqiu_reports",
                "zhiqiu_wechat",
                "zhiqiu_transcript",
                "tavily",
                "bocha",
                "bing",
                "mysql",
                "gsdatabase",
            }:
                configured = bool(connection_status and connection_status.get("configured"))
                if sid != "wind":
                    configured = configured and bool(
                        (connection_status or {}).get("secret_configured")
                    )
            else:
                configured = _configured(auth, keys, env)
            if sid == "openbb":
                from .providers_openbb import interpreter

                dependency_ready, dependency_failure_code = (
                    (True, None) if interpreter() else (False, "blocked_dependency")
                )
            else:
                dependency_ready, dependency_failure_code = _dependency_status(sid, deps)
            if sid == "wind" and (connection_status or {}).get("preferred_adapter") == "client_api":
                dependency_ready = False
            if sid in DISABLED or not integrated:
                state = "disabled"
            elif not configured:
                state = "blocked_config"
            elif not dependency_ready:
                state = "blocked_dependency"
            else:
                state = "ready"
            if connection_status and not connection_status.get("credential_store_available", True):
                state = "blocked_config"
            probe = probe_map.get(sid, {})
            health = probe.get("health", "untested")
            callable_now = state == "ready" and allowed and health not in {"unavailable"}
        sources.append(
            DataSourceDescriptor(
                id=sid,
                name=name,
                family=family,
                source_type=source_type,
                description=limitation,
                auth_type=auth,
                config_keys=keys,
                dependencies=deps,
                markets=markets,
                fee=fee,
                limitations=[
                    limitation,
                    *(["tls_certificate_unverified"] if sid == "mysql" else []),
                ],
                readiness=SourceReadiness(
                    code_exists=True,
                    integration_completed=integrated,
                    configured=configured,
                    dependency_ready=dependency_ready,
                    allowed=allowed,
                    callable=callable_now,
                    integration_state=state,
                    health=health,
                    last_checked_at=probe.get("last_checked_at"),
                    failure_code=probe.get("failure_code")
                    or (dependency_failure_code if integrated else None),
                    duration_ms=probe.get("duration_ms"),
                ),
            ).model_dump(mode="json")
        )
    by_source = {source["id"]: source for source in sources}
    bindings = []
    for capability_id, candidates in BINDING_SPECS.items():
        for priority, (source_id, datasets) in enumerate(candidates, 1):
            source = by_source[source_id]
            implemented = source_id in INTEGRATED and (
                source_id not in {"tinysoft", "akshare", "wind", "baostock", "tushare"}
                or (source_id, capability_id) in IMPLEMENTED_BINDINGS
            )
            bindings.append(
                ProviderBinding(
                    capability_id=capability_id,
                    source_id=source_id,
                    datasets=datasets,
                    priority=priority,
                    markets=(
                        ["沪深A股"]
                        if (source_id, capability_id) == ("tinysoft", "factor_macro")
                        else source["markets"]
                    ),
                    assets=BINDING_ASSETS.get((source_id, capability_id), []),
                    coverage=(
                        "仅复权定义、单只沪深A股上市日期及最多500个指定日的复权因子；两股有限实证，非全证券保证。"
                        if (source_id, capability_id) == ("tinysoft", "factor_macro")
                        else source["description"]
                    ),
                    implemented=implemented,
                    semantics=BINDING_SEMANTICS.get((source_id, capability_id), {}),
                ).model_dump(mode="json")
            )
    external_sources, external_bindings = catalog_entries(connection_statuses, probe_map)
    if bridge_only:
        for ext in external_sources:
            readiness = ext.get("readiness")
            if not isinstance(readiness, dict):
                continue
            sid = ext.get("id")
            integrated = bool(readiness.get("integration_completed"))
            allowed = integrated and sid not in DISABLED
            if not allowed:
                readiness.update(
                    configured=False,
                    dependency_ready=False,
                    allowed=False,
                    callable=False,
                    integration_state="disabled",
                )
            elif sid in bridge_sources:
                readiness.update(
                    configured=True,
                    dependency_ready=True,
                    allowed=True,
                    callable=True,
                    integration_state="ready",
                    health="healthy",
                    failure_code=None,
                )
            else:
                readiness.update(
                    configured=False,
                    dependency_ready=False,
                    allowed=True,
                    callable=False,
                    integration_state="blocked_config",
                    health="unavailable",
                    failure_code=(
                        "local_data_bridge_source_unavailable"
                        if bridge_connected
                        else "local_data_bridge_offline"
                    ),
                )
    sources.extend(external_sources)
    for binding in external_bindings:
        if binding["source_id"] == "ext_gjresearch" and binding["capability_id"] == "external_data":
            binding["datasets"].append("index_constituents")
    for capability, datasets, assets, markets in (
        (
            "search_assets",
            ["hk_eq_description", "us_secu_main", "hk_eq_idx_description"],
            ["股票", "指数"],
            ["港股", "美股"],
        ),
        ("company_profile", ["hk_eq_description", "us_secu_main"], ["股票"], ["港股", "美股"]),
        ("market_snapshot", ["hk_eq_daily_price", "us_daily_quote"], ["股票"], ["港股", "美股"]),
        (
            "index_data",
            ["quotes", "basicinfo", "hk_eq_idx_description", "hk_eq_idx_daily_price"],
            ["指数"],
            ["港股"],
        ),
    ):
        bindings.append(
            ProviderBinding(
                capability_id=capability,
                source_id="ext_gjresearch",
                datasets=datasets,
                priority=10,
                implemented=True,
                markets=markets,
                assets=assets,
                coverage="国金授权目录和日频数据，非实时、非 PIT。",
            ).model_dump(mode="json")
        )
    bindings.extend(external_bindings)
    by_source.update({source["id"]: source for source in external_sources})
    bindings.append(
        ProviderBinding(
            capability_id="external_data",
            source_id="openbb",
            datasets=[
                "equity_daily",
                "equity_income",
                "equity_balance",
                "equity_cash",
                "equity_ratios",
                "etf_top_holdings",
            ],
            priority=1,
            implemented=True,
            markets=["美股"],
            assets=["股票", "ETF"],
            coverage=(
                "固定美股日线、四类基本面报表与 ETF 前十持仓参考；经 OpenBB 第三方 provider 转发，"
                "非原始来源、非 PIT。"
            ),
        ).model_dump(mode="json")
    )
    bindings.append(
        ProviderBinding(
            capability_id="risk_metrics",
            source_id="ext_finance_mcp",
            datasets=["risk_metrics"],
            priority=3,
            implemented=True,
            markets=["沪深A股"],
            assets=["股票"],
            coverage="金融 MCP 风险指标（需配置金融 MCP 令牌）。",
        ).model_dump(mode="json")
    )
    bindings.append(
        ProviderBinding(
            capability_id="bond_data",
            source_id="ext_finance_mcp",
            datasets=["bond_data"],
            priority=2,
            implemented=True,
            markets=["中国债市"],
            assets=["债券"],
            coverage="金融 MCP 债券资料（需配置金融 MCP 令牌）。",
        ).model_dump(mode="json")
    )
    bindings.append(
        ProviderBinding(
            capability_id="bond_data",
            source_id="ext_gjresearch",
            datasets=[
                "bond_basicinfo",
                "bond_issuer_info",
                "bond_market_data",
                "bond_financial_data",
                "convertible_bond",
                "yield_curve",
            ],
            priority=1,
            implemented=True,
            markets=["中国债市"],
            assets=["债券", "可转债"],
            coverage="国金金工 GJ-Research MCP 中债估值、收益率曲线及可转债条款/估值（非 PIT）。",
        ).model_dump(mode="json")
    )
    bindings.append(
        ProviderBinding(
            capability_id="derivatives_data",
            source_id="ext_gjresearch",
            datasets=[
                "search_derivatives",
                "futures_kline",
                "futures_positions",
                "option_chain",
                "option_iv",
                "commodity_spot",
            ],
            priority=1,
            implemented=True,
            markets=["中国期货", "中国期权", "大宗商品"],
            assets=["期货", "期权", "大宗商品"],
            coverage="国金金工 GJ-Research MCP 期货行情/持仓/仓单、期权行情与隐含波动率、黄金现货（非 PIT）。",
        ).model_dump(mode="json")
    )
    bindings.append(
        ProviderBinding(
            capability_id="market_bars",
            source_id="ext_gjresearch",
            datasets=[
                "hk_eq_daily_price",
                "us_daily_quote",
                "hk_eq_idx_daily_price",
                "cn_eq_daily_price",
            ],
            priority=4,
            implemented=True,
            markets=["港股", "美股", "沪深A股"],
            assets=["股票", "指数"],
            coverage="国金金工 GJ-Research MCP 港美个股与港股指数日线及 A 股日线兜底（非 PIT）。",
        ).model_dump(mode="json")
    )
    bindings.append(
        ProviderBinding(
            capability_id="financials",
            source_id="ext_gjresearch",
            datasets=["hk_eq_financials", "cn_eq_financials"],
            priority=4,
            implemented=True,
            markets=["港股", "沪深A股"],
            assets=["股票"],
            coverage="国金金工 GJ-Research MCP 港股三表与财务指标（空白域主源）及 A 股兜底（非 PIT）。",
        ).model_dump(mode="json")
    )
    bindings.append(
        ProviderBinding(
            capability_id="search_news",
            source_id="ext_gjresearch",
            datasets=["cls_news"],
            priority=1,
            implemented=True,
            markets=["中国市场", "全球市场"],
            assets=["新闻"],
            coverage="国金金工 GJ-Research MCP 财联社历史新闻与关键词检索。",
        ).model_dump(mode="json")
    )
    bindings.append(
        ProviderBinding(
            capability_id="search_research",
            source_id="ext_gjresearch",
            datasets=["report_search", "report_read"],
            priority=1,
            implemented=True,
            markets=["中国市场", "海外市场"],
            assets=["研究报告"],
            coverage="国金金工 GJ-Research MCP 国内研报检索/全文 Markdown 读取及外资研报摘要检索。",
        ).model_dump(mode="json")
    )
    bindings.append(
        ProviderBinding(
            capability_id="factor_macro",
            source_id="ext_gjresearch",
            datasets=["cn_macro_data", "global_macro_data"],
            priority=2,
            implemented=True,
            markets=["中国宏观", "全球宏观"],
            assets=["宏观指标"],
            coverage="国金金工 GJ-Research MCP 中国与全球宏观及中观行业视图（非 PIT）。",
        ).model_dump(mode="json")
    )
    bindings.extend(
        [
            ProviderBinding(
                capability_id="financials",
                source_id="ext_sec_edgar",
                datasets=["submissions", "companyfacts"],
                priority=2,
                implemented=True,
                markets=["美股"],
                assets=["股票"],
                coverage="SEC EDGAR 官方免密钥 10-K/10-Q/XBRL 与 13F 披露。",
            ).model_dump(mode="json"),
            ProviderBinding(
                capability_id="search_research",
                source_id="ext_earnings_transcripts",
                datasets=["transcript_lookup"],
                priority=2,
                implemented=True,
                markets=["美股", "港股"],
                assets=["业绩电话会纪要"],
                coverage="免密钥公开美股/港股业绩电话会纪要检索。",
            ).model_dump(mode="json"),
            ProviderBinding(
                capability_id="search_news",
                source_id="ext_fed_text",
                datasets=["fed_speeches", "fed_press_monetary", "ecb_press"],
                priority=2,
                implemented=True,
                markets=["美国", "欧元区"],
                assets=["央行政策文本"],
                coverage="美联储与欧央行官方公开声明、纪要与演讲 RSS。",
            ).model_dump(mode="json"),
            ProviderBinding(
                capability_id="derivatives_data",
                source_id="ext_global_commodity",
                datasets=[
                    "commodity_spot",
                    "fred_commodity",
                    "worldbank_pink_sheet",
                    "cftc_disaggregated",
                ],
                priority=2,
                implemented=True,
                markets=["全球大宗商品"],
                assets=["大宗商品", "贵金属现货"],
                coverage="免密钥全球贵金属/大宗商品现货实时报价与日线（伦敦金/伦敦银/WTI/布伦特/LME铜/COMEX）及 FRED/官方基准序列。",
            ).model_dump(mode="json"),
            ProviderBinding(
                capability_id="derivatives_data",
                source_id="mysql",
                datasets=["commodity_spot"],
                priority=3,
                implemented=True,
                markets=["全球大宗商品"],
                assets=["贵金属现货"],
                coverage="华源金工只读 MySQL goldtiming.gold 伦敦金现 (XAUUSD) 日线备用源。",
            ).model_dump(mode="json"),
            ProviderBinding(
                capability_id="industry_alt_data",
                source_id="ext_tech_industry",
                datasets=["fred_semi_ip", "sec_capex_facts"],
                priority=1,
                implemented=True,
                markets=["全球科技链"],
                assets=["产业链指标"],
                coverage="AI 与半导体七层供应链免密钥公开中观指标。",
            ).model_dump(mode="json"),
            ProviderBinding(
                capability_id="industry_alt_data",
                source_id="ext_polymarket",
                datasets=["markets", "events"],
                priority=1,
                implemented=True,
                markets=["预测市场"],
                assets=["事件概率"],
                coverage="Polymarket 预测市场免密钥公开事件赔率与概率。",
            ).model_dump(mode="json"),
            ProviderBinding(
                capability_id="industry_alt_data",
                source_id="ext_ici_fund_flows",
                datasets=["weekly_flows"],
                priority=1,
                implemented=True,
                markets=["美国基金市场"],
                assets=["基金资金流"],
                coverage="美国 ICI 共同基金与 ETF 公开资金流统计。",
            ).model_dump(mode="json"),
            ProviderBinding(
                capability_id="index_data",
                source_id="ext_sw_crowding",
                datasets=["industry_crowding"],
                priority=3,
                implemented=True,
                markets=["沪深A股"],
                assets=["行业指数"],
                coverage="申万研究官网行业拥挤度与成交占比指标（原看板外部源收口）。",
            ).model_dump(mode="json"),
            ProviderBinding(
                capability_id="search_news",
                source_id="ext_rss_feeds",
                datasets=["feed"],
                priority=3,
                implemented=True,
                markets=["全球市场"],
                assets=["新闻"],
                coverage="受白名单 HTTPS 主机约束的公开财经/央行 RSS 订阅流。",
            ).model_dump(mode="json"),
        ]
    )
    bindings.append(
        ProviderBinding(
            capability_id="company_profile",
            source_id="ext_eastmoney",
            datasets=["stock-company-profile", "stock-company-operations"],
            priority=1,
            implemented=True,
            markets=["沪深A股"],
            assets=["股票"],
            coverage="东方财富 F10 公司概况与经营要点。",
        ).model_dump(mode="json")
    )
    bindings.append(
        ProviderBinding(
            capability_id="market_bars",
            source_id="ext_finance_mcp",
            datasets=["gangtise_raw_daily"],
            priority=3,
            implemented=True,
            markets=["沪深A股"],
            assets=["股票"],
            coverage="岗底斯原始日线；日频不复权、单证券、最多367自然日，单位经有限跨源样本核验；非PIT。",
            semantics={
                "gangtise_raw_daily": DatasetSemantics(
                    frequencies=["daily"],
                    adjustments=["none"],
                    historical_point_in_time=False,
                    currency="CNY",
                    units={
                        "open": "currency_per_share",
                        "high": "currency_per_share",
                        "low": "currency_per_share",
                        "close": "currency_per_share",
                        "volume": "share",
                        "turnover": "currency",
                    },
                )
            },
        ).model_dump(mode="json")
    )
    from .task_contracts import TASKS

    canonical_by_capability: dict[str, list[str]] = {}
    for task_name, task in TASKS.items():
        canonical_by_capability.setdefault(task.capability, []).append(task_name)

    capabilities = []
    for capability_spec in CAPABILITY_SPECS:
        cid, name, category, description, parameters, fields, markets, assets = capability_spec
        linked = [binding for binding in bindings if binding["capability_id"] == cid]
        callable_count = sum(
            binding["implemented"] and by_source[binding["source_id"]]["readiness"]["callable"]
            for binding in linked
        )
        capabilities.append(
            DataCapability(
                id=cid,
                name=name,
                category=category,
                description=description,
                tool_id=CAPABILITY_PRIMARY_TOOL[cid],
                canonical_tools=canonical_by_capability.get(cid, []),
                parameters=[
                    {
                        "name": value,
                        "required": value
                        in {
                            "asset",
                            "assets",
                            "index",
                            "series",
                            "dataset",
                            *({"database"} if cid == "database_schema" else set()),
                            *({"database", "table", "columns"} if cid == "table_query" else set()),
                            *(
                                {"query"}
                                if cid in {"search_assets", "search_research", "search_web"}
                                else set()
                            ),
                        },
                    }
                    for value in parameters
                ],
                fields=fields,
                markets=markets,
                assets=assets,
                source_count=len(linked),
                callable_source_count=callable_count,
            ).model_dump(mode="json")
        )
    summary = {
        "capabilities": len(capabilities),
        "sources": len(sources),
        "callable_sources": sum(source["readiness"]["callable"] for source in sources),
        "needs_configuration": sum(not source["readiness"]["configured"] for source in sources),
        "unavailable": sum(source["readiness"]["health"] == "unavailable" for source in sources),
    }
    from .domains import DOMAINS

    business_domains = [
        {
            "id": item.id,
            "name": item.name,
            "description": item.description,
            "status": item.status,
            "tools": list(item.tools),
        }
        for item in DOMAINS
    ]
    return {
        "summary": summary,
        "capabilities": capabilities,
        "sources": sources,
        "bindings": bindings,
        "business_domains": business_domains,
    }


def catalog_detail(kind: Literal["capability", "source"], item_id: str, **kwargs) -> dict | None:
    catalog = build_catalog(**kwargs)
    key = "capabilities" if kind == "capability" else "sources"
    item = next((row for row in catalog[key] if row["id"] == item_id), None)
    if item is None:
        return None
    if kind == "capability":
        links = [binding for binding in catalog["bindings"] if binding["capability_id"] == item_id]
        return {
            **item,
            "bindings": [
                {
                    **binding,
                    "source": next(
                        source
                        for source in catalog["sources"]
                        if source["id"] == binding["source_id"]
                    ),
                }
                for binding in links
            ],
        }
    links = [binding for binding in catalog["bindings"] if binding["source_id"] == item_id]
    return {
        **item,
        "bindings": [
            {
                **binding,
                "capability": next(
                    cap for cap in catalog["capabilities"] if cap["id"] == binding["capability_id"]
                ),
            }
            for binding in links
        ],
    }
