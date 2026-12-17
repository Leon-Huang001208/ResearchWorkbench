"""Wind-aligned business domains; the domain is the catalog skeleton, not a tool prefix."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass
from types import MappingProxyType
from typing import Literal

from core.observability import get_logger

log = get_logger(__name__)

AvailabilityStatus = Literal["available", "credential_required", "qa_only", "planned"]
DomainStatus = Literal["available", "credential_required", "qa_only", "planned", "reserved"]
_ALLOWED_DOMAIN_STATUSES = frozenset(
    {"available", "credential_required", "qa_only", "planned", "reserved"}
)
_ID = re.compile(r"^[a-z][a-z0-9_]{0,47}$")


@dataclass(frozen=True)
class BusinessDomain:
    """One Wind business directory with an explicit, ordered tool inventory."""

    id: str
    name: str
    description: str
    tools: tuple[str, ...]
    status: DomainStatus

    def __post_init__(self) -> None:
        if not _ID.fullmatch(self.id):
            raise ValueError("invalid_domain_id")
        if not self.name.strip() or not self.description.strip():
            raise ValueError("invalid_domain_metadata")
        if self.status not in _ALLOWED_DOMAIN_STATUSES:
            raise ValueError("invalid_domain_status")
        if len(set(self.tools)) != len(self.tools):
            raise ValueError("duplicate_domain_tool")
        if self.status == "reserved" and self.tools:
            raise ValueError("reserved_domain_has_tools")


DOMAINS: tuple[BusinessDomain, ...] = (
    BusinessDomain(
        id="stock_data",
        name="股票数据",
        description="跨资产检索、股票档案与财务。港美股支持收盘快照和不复权日线。交易日历、分钟线、复权、股东事件、资金两融、涨停龙虎榜、一致预期及风险度量限境内适用标的。",
        tools=(
            "search_assets",
            "get_trading_calendar",
            "get_stock_quote",
            "get_stock_kline",
            "get_stock_profile",
            "get_stock_financials",
            "get_stock_holders_events",
            "get_stock_flow_margin",
            "get_stock_board",
            "get_stock_consensus",
            "get_stock_risk_metrics",
        ),
        status="available",
    ),
    BusinessDomain(
        id="fund_data",
        name="基金数据",
        description="公募基金与场内 ETF 实时/分钟报价、历史净值与日 K 线，以及基金档案、分红拆分与定期持仓明细。",
        tools=(
            "get_fund_quote",
            "get_fund_kline",
            "get_fund_detail",
        ),
        status="available",
    ),
    BusinessDomain(
        id="index_data",
        name="指数与板块数据",
        description="境内指数、板块、行业分类及部分境外指数行情。可映射港指支持国金成分和调整区间，暂无权重。仅有目录身份的指数不保证提供行情。",
        tools=(
            "get_index_quote",
            "get_index_kline",
            "get_index_profile",
            "get_index_constituents",
            "get_industry_classification",
        ),
        status="available",
    ),
    BusinessDomain(
        id="bond_data",
        name="债券数据",
        description="债券行情日线与估值、债券基本档案，以及发债主体资料与主体财务数据。",
        tools=(
            "get_bond_market_data",
            "get_bond_basicinfo",
            "get_bond_issuer_financials",
        ),
        status="available",
    ),
    BusinessDomain(
        id="financial_docs",
        name="公告、资讯与研报",
        description="上市公司公告与披露正文、财经电报与个股关联资讯、情报雷达与事件日报、卖方研报检索与原版 PDF/DocQA 精读、业绩会/路演纪要及投研公众号文章。",
        tools=(
            "search_announcements",
            "get_financial_news",
            "get_intel_feed",
            "search_research_reports",
            "read_research_report",
            "get_earnings_transcript",
            "search_wechat_articles",
        ),
        status="available",
    ),
    BusinessDomain(
        id="economic_data",
        name="宏观与配置数据",
        description="中美与全球官方宏观序列、Wind EDB 指标、跨市场财经日历，以及六周期/流动性/多资产配置与黄金择时信号。",
        tools=(
            "get_economic_series",
            "get_economic_calendar",
            "get_macro_allocation_signals",
        ),
        status="available",
    ),
    BusinessDomain(
        id="analytics_data",
        name="通用结构化取数",
        description="受严格白名单与权限约束的只读数仓库表结构探测、安全单表查询及已配置外部数据集通用调用底座。",
        tools=(
            "get_database_schema",
            "query_database_table",
            "query_external_dataset",
        ),
        status="credential_required",
    ),
    BusinessDomain(
        id="derivatives_data",
        name="衍生品与大宗商品",
        description="期货日线行情与结算价、期货持仓/仓单/基差、期权链与隐含波动率，以及大宗商品现货与官方供需库存。",
        tools=(
            "get_futures_kline",
            "get_futures_positions",
            "get_option_chain",
            "get_commodity_spot",
            "get_commodity_fundamentals",
        ),
        status="available",
    ),
    BusinessDomain(
        id="industry_alt_data",
        name="产业链与另类数据",
        description="AI 与半导体七层供应链及知丘产业链图谱/概念股、预测市场事件概率（Polymarket）及海外基金资金流（ICI）。",
        tools=(
            "get_industry_chain_metrics",
            "get_prediction_market_odds",
            "get_global_fund_flows",
        ),
        status="available",
    ),
    BusinessDomain(
        id="quant_factor_data",
        name="量化因子与风险模型",
        description="统一路由华源金工只读量化数仓与国盛金工 GSDatabase，覆盖多源因子目录检索、日度/高频 L2 因子值与回测、Barra CNE6 风险模型、指增/ETF 轮动与 AI 打分信号及金工论文研报。",
        tools=(
            "search_quant_factors",
            "get_quant_factor_values",
            "get_risk_model",
            "get_quant_portfolios_signals",
            "search_quant_papers",
        ),
        status="credential_required",
    ),
)


def _catalog_index(domain_catalog: Iterable[BusinessDomain]) -> dict[str, BusinessDomain]:
    index: dict[str, BusinessDomain] = {}
    owners: dict[str, str] = {}
    for item in domain_catalog:
        if item.id in index:
            raise ValueError("duplicate_domain_id")
        index[item.id] = item
        for tool in item.tools:
            if tool in owners:
                raise ValueError("duplicate_tool_ownership")
            owners[tool] = item.id
    return index


_BY_ID = MappingProxyType(_catalog_index(DOMAINS))


def _owner_map(
    task_names: Iterable[str] | None = None,
    domain_catalog: Iterable[BusinessDomain] = DOMAINS,
) -> dict[str, str]:
    """Return tool -> domain, rejecting orphans and duplicate ownership."""

    index = _catalog_index(domain_catalog)
    owners: dict[str, str] = {}
    for item in index.values():
        for tool in item.tools:
            owners[tool] = item.id
    if task_names is None:
        return owners
    registered = set(task_names)
    missing = sorted(set(owners) - registered)
    orphaned = sorted(registered - set(owners))
    if missing:
        raise ValueError(f"unknown_domain_tools:{','.join(missing)}")
    if orphaned:
        raise ValueError(f"unowned_business_tools:{','.join(orphaned)}")
    return owners


def validate_domains(
    task_names: Iterable[str],
    domain_catalog: Iterable[BusinessDomain] = DOMAINS,
) -> None:
    """Validate the catalog against the registered tool names."""

    try:
        _owner_map(task_names, domain_catalog)
    except ValueError as exc:
        log.error("business_domain_catalog_invalid", reason=str(exc))
        raise


def domains() -> tuple[BusinessDomain, ...]:
    return DOMAINS


def domain(domain_id: str) -> BusinessDomain:
    try:
        return _BY_ID[domain_id]
    except KeyError:
        raise KeyError("unknown_business_domain") from None


def tools_in(domain_id: str) -> tuple[str, ...]:
    return domain(domain_id).tools


def domain_of(tool: str) -> str:
    try:
        return _owner_map()[tool]
    except KeyError:
        raise KeyError("unknown_business_tool") from None


def domain_availability(domain_id: str) -> AvailabilityStatus:
    """Roll up tool availability states into the domain's effective availability."""
    from .task_contracts import tool_availability

    item = domain(domain_id)
    statuses = [tool_availability(tool_name) for tool_name in item.tools]
    for candidate in ("available", "credential_required", "qa_only", "planned"):
        if candidate in statuses:
            return candidate
    return "planned"
