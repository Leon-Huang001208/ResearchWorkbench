"""Business tools translate fixed contracts, never caller-selected providers."""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.observability import get_logger

from .contract_domains import (
    _ALL_GLOBAL_QUOTE_IDS,
    _CN_INDEX_PATTERN,
    _CN_INDEX_QUOTE_PATTERN,
    _CNI_INDEX_PATTERN,
    _CSI_INDEX_PATTERN,
    _EXTENDED_GLOBAL_INDEX_IDS,
    _GLOBAL_INDEX_IDS,
    _GOLD_TIMING_VIEW_MAP,
    _GS_FACTOR_CATALOG_VIEWS,
    _GS_FACTOR_VALUE_VIEWS,
    _GS_PORTFOLIO_VIEWS,
    _GS_ROTATION_VIEWS,
    _OVERSEAS_INDEX,
    _PERIOD_TO_FREQUENCY,
    _SINA_MACRO_QUOTE_IDS,
    _SSI_INDEX_PATTERN,
    _STOCK_RESEARCH_DATASETS,
    _STOCK_SAMPLE_ROUTES,
    _SW_INDEX_PATTERN,
    CN_MACRO_SERIES,
    OFFICIAL_EXTERNAL_MACRO_SERIES,
    OPENBB_FINANCIAL_DATASETS,
    US_FRED_MACRO_SERIES,
    BondIssuerFinancials,
    CommodityFundamentals,
    CommoditySpot,
    DatabaseSchema,
    DomainNLOrStructured,
    EarningsTranscript,
    EconomicCalendar,
    EconomicSeries,
    FinancialNews,
    FundDetail,
    FundKline,
    FundQuote,
    FuturesKline,
    FuturesPositions,
    GlobalFundFlows,
    IndexConstituents,
    IndexKline,
    IndexProfile,
    IndexQuote,
    IndustryChainMetrics,
    IntelFeed,
    MacroAllocationSignals,
    OptionChain,
    PredictionMarketOdds,
    QuantFactorValues,
    QuantPortfoliosSignals,
    QueryDatabaseTable,
    QueryExternalDataset,
    ReadResearchReport,
    RiskModel,
    SearchAnnouncements,
    SearchAssets,
    SearchQuantFactors,
    SearchQuantPapers,
    SearchResearchReports,
    SearchWechatArticles,
    StockBoard,
    StockConsensus,
    StockFinancials,
    StockFlowMargin,
    StockHoldersEvents,
    StockKline,
    StockProfile,
    StockQuote,
    StockRiskMetrics,
    TaskArguments,
    TradingCalendar,
    _asset_market,
    _default_quote_fields,
    _economic_series_query,
    _indexes_list,
    _normalize_date,
    _normalize_period,
    _prepare_market_activity_params,
    _QuoteField,
    _single_windcode,
    _stock_external_query,
    _target_from,
    build_analytics_alt_quant_query,
    build_docs_and_macro_query,
    build_fund_index_bond_query,
    build_stock_data_query,
    stock_identity,
)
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

# Re-export symbols preserved for callers and compatibility shims.
_PRESERVED_COMPAT_EXPORTS = (
    CNSTOCK_SOURCE,
    TableFilter,
    TableOrder,
    foreign_equity,
    hk_stock_symbol,
    stock_kline_query,
    stock_quote_query,
    us_stock_symbol,
    REGIONAL_ASSETS,
    ProviderError,
    cn_stock_identity,
    public_data_query,
    _PERIOD_TO_FREQUENCY,
    _GLOBAL_INDEX_IDS,
    _EXTENDED_GLOBAL_INDEX_IDS,
    _SINA_MACRO_QUOTE_IDS,
    _ALL_GLOBAL_QUOTE_IDS,
    _CSI_INDEX_PATTERN,
    _CNI_INDEX_PATTERN,
    _SSI_INDEX_PATTERN,
    _SW_INDEX_PATTERN,
    _CN_INDEX_PATTERN,
    _CN_INDEX_QUOTE_PATTERN,
    _OVERSEAS_INDEX,
    CN_MACRO_SERIES,
    US_FRED_MACRO_SERIES,
    OFFICIAL_EXTERNAL_MACRO_SERIES,
    OPENBB_FINANCIAL_DATASETS,
    _STOCK_SAMPLE_ROUTES,
    _STOCK_RESEARCH_DATASETS,
    _GS_FACTOR_CATALOG_VIEWS,
    _GS_FACTOR_VALUE_VIEWS,
    _GS_PORTFOLIO_VIEWS,
    _GS_ROTATION_VIEWS,
    _GOLD_TIMING_VIEW_MAP,
    _QuoteField,
    _default_quote_fields,
    _single_windcode,
    _normalize_period,
    _asset_market,
    _target_from,
    _indexes_list,
    _stock_external_query,
    _prepare_market_activity_params,
    _economic_series_query,
    stock_identity,
)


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


def _contract(
    name: str, capability: str, schema: type[TaskArguments], description: str
) -> TaskContract:
    return TaskContract(
        name=name,
        capability=capability,
        schema=schema,
        description=description,
        legacy_domain=(
            "shared" if name in {"search_assets", "get_trading_calendar"} else domain_of(name)
        ),
    )


TASKS: dict[str, TaskContract] = {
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


def _is_public_offline_source(source: dict[str, Any]) -> bool:
    readiness = source["readiness"]
    return bool(
        readiness["integration_completed"]
        and readiness["allowed"]
        and source["auth_type"] == "none"
        and source["fee"] in {"free", "unknown"}
        and source["id"] != "openbb"
    )


def _tool_implemented_sources(tool_name: str, static_catalog: dict[str, Any]) -> list[str]:
    from .broker import _EASTMONEY_FUND_DATASETS, DIRECT_CAPABILITY_ROUTES

    task = TASKS[tool_name]
    sources_by_id = {source["id"]: source for source in static_catalog["sources"]}

    def active_binding(binding: dict[str, Any]) -> bool:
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


def tool_availability_detail(
    tool_name: str, *, _catalog: dict[str, Any] | None = None
) -> dict[str, Any]:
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


def _schema_document(schema: type[TaskArguments]) -> dict[str, Any]:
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
    registered_tools: dict[str, Any] | None = None,
) -> dict[str, Any]:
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


def domain_metadata(tool: str) -> dict[str, Any]:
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


def business_query(name: str, arguments: dict[str, Any]) -> tuple[str, BusinessQuery]:
    """Validate business tool arguments and dispatch to the owning domain contract builder."""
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

    if (
        query := build_stock_data_query(name, capability, values, arguments, start=start, end=end)
    ) is not None:
        return request_id, query
    if (query := build_fund_index_bond_query(name, capability, values)) is not None:
        return request_id, query
    if (query := build_docs_and_macro_query(name, values, start=start, end=end)) is not None:
        return request_id, query
    if (query := build_analytics_alt_quant_query(name, capability, values)) is not None:
        return request_id, query

    log.info("mcp_business_query_validated", tool=name, capability=capability)
    return request_id, BusinessQuery(
        capability=capability,
        source="auto",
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


def browse_business_domains(domain_id: str | None = None) -> dict[str, Any]:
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


def describe_business_tool(tool_name: str) -> dict[str, Any]:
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
