"""Declarative single-source-of-truth contract policy layer for DataHub business tools.

Centralizes argument normalization, pre-validation with tool-aware Chinese guidance,
compact MCP catalog serialization, fallback guidance, and MCP initialize instructions
so all MCP facades (``mcp_bridge.py``, ``mcp_facade/harness.py``, etc.) share identical
zero-drift semantics without procedural shadow patches.
"""

from __future__ import annotations

import json
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import ValidationError

from core.observability import get_logger

from .contracts import foreign_equity
from .task_contracts import (
    TASKS,
    business_directory,
    business_query,
    describe_business_tool,
)

log = get_logger(__name__)

# ---------------------------------------------------------------------------
# Code-family regexes & canonical validation error hints
# ---------------------------------------------------------------------------

_CN_BARE_CODE_SUFFIX_RE = re.compile(r"^([0-9]{6})\.(?:SH|SZ|BJ)$", re.IGNORECASE)
_CN_BARE_6DIGIT_RE = re.compile(r"^[0-9]{6}$")
_CN_BARE_INDEX_SH_RE = re.compile(r"^(?:000[0-9]{3}|93[0-9]{4})$")
_CN_BARE_INDEX_SZ_RE = re.compile(r"^399[0-9]{3}$")
_CN_BARE_INDEX_BJ_RE = re.compile(r"^899[0-9]{3}$")
_CN_INDEX_FULL_RE = re.compile(
    r"^(?:000[0-9]{3}\.SH|93[0-9]{4}\.SH|399[0-9]{3}\.SZ|899[0-9]{3}\.BJ)$",
    re.IGNORECASE,
)
_CN_ETF_FULL_RE = re.compile(
    r"^(?:5[168][0-9]{4}\.SH|159[0-9]{3}\.SZ)$",
    re.IGNORECASE,
)
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

_CN_ONLY_OVERSEAS_GUIDANCE = "该接口仅支持沪深 A 股，不支持港美股，请改用联网搜索或兼容性工具。"

_OVERSEAS_QUOTE_GUIDANCE = (
    "A 股快照与港美股请分开查询，港美股请改用 view='tencent_overseas'（不传 fields），"
    "且单次仅限同一市场（全港股或全美股）。"
)

BUSINESS_VALUE_ERROR_HINTS: dict[str, str] = {
    "invalid_date_range": (
        "日期区间无效（start_date 晚于 end_date，或超出数据源支持的历史窗口）。"
        "请使用 YYYY-MM-DD 格式并确保 start_date <= end_date，或缩短区间/改用其他周期与工具。"
    ),
    "calendar_dates_required": (
        "当前日历 scope（forexfactory）必须同时提供 start_date 和 end_date（YYYY-MM-DD，间隔不超过 30 天）；"
        "或改用 scope='china_calendar' / 'trading_economics' / 'official_schedule'。"
    ),
    "workload_too_large": (
        "单次查询时间跨度或工作量超出上限（例如超过 30 天），请缩短 start_date 到 end_date 的跨度后重试。"
    ),
    "conflicting_asset_identity": (
        "asset / index 与 windcode 字段互相冲突，请只提供其中一个标准证券代码（如 600519.SH 或 000300.SH）。"
    ),
    "directory_only_index": (
        "当前指数代码仅用于目录查询（.HSID），不支持直接拉取行情，请先用 search_assets 检索可交易指数代码。"
    ),
    "transcript_asset_required": (
        "使用公开纪要源时必须提供明确标的 asset（例如美股/港股代码），请补充 asset 字段后重试。"
    ),
    "public_transcript_filter_unsupported": (
        "公开纪要源不支持 query / start_date / end_date / report_id 过滤，请仅传 asset 与 limit。"
    ),
    "daily_history_requires_prior_session": (
        "历史日线 end_date 不能为标的所在市场当地当日（A股按北京时间、港股按香港时间、美股按美东时间）；"
        "请将 end_date 改为前一交易日/前一天，或改用 get_stock_quote 获取最新行情。"
    ),
    "future_provider_date": (
        "end_date 晚于标的所在市场当前日期（美股按美东时区计算），请调小 end_date 后重试。"
    ),
    "unsupported_overseas_adjustment": (
        "港股与美股历史 K 线仅支持 adjustment='none'（不复权），请改传 adjustment='none'。"
    ),
    "unsupported_cn_financial_dataset": (
        "A 股财务接口不支持 dataset='balance_sheet' 或 'ratios'；"
        "请改用 dataset='financial_highlights'（主要财务摘要，禁传 period/periods）、"
        "'income_statement'（利润表）、'indicators'（多期财务指标）或单期 'cash_flow'/'profitability'。"
    ),
    "financial_period_required": (
        "A 股 dataset='profitability' 或 'cash_flow' 必须传入单元素报告期列表，例如 periods=['2026-09-30']（不可传整数或多个报告期）。"
    ),
    "financial_period_limit": (
        "periods 数量超出限制：A 股 income_statement 最多 8 期，港美股须为 1–20 的整数。"
    ),
    "stock_tool_parameter_mismatch": (
        "存在互斥参数组合：financial_highlights 禁传 period/periods；"
        "get_stock_kline 在 view='history' 日线禁传 count，view='tencent_qfq_recent' 仅传 asset，view='sina_recent' 禁传 adjustment/起止日期；"
        "page 仅 financial_highlights 可传。"
    ),
    "disclosure_list_filter_unsupported": (
        "search_announcements 的 view='disclosure_list' 按 asset 查询最新公告列表时不支持 start_date/end_date/query，"
        "如需按日期或关键词检索请改用 view='zhiqiu'。"
    ),
    "invalid_index_identity": (
        "指数代码不受支持或缺少交易所后缀：沪深指数须用 000xxx.SH / 93xxxx.SH / 399xxx.SZ / 899xxx.BJ，"
        "全球指数用 SP500 / NASDAQ / HSI 等；980xxx 等国证指数请先调 search_assets 或改用中证行业指数/ETF。"
    ),
    "overseas_stock_daily_only": (
        "港美股 K 线仅支持日频（daily），且不支持 aftime / issusp / afdate / count 字段。"
    ),
    "unsupported_overseas_financial_dataset": (
        "港美股财务接口仅支持 dataset='income_statement'（利润表）、'balance_sheet'（资产负债表）、"
        "'cash_flow'（现金流量表）或 'ratios'（财务比率），不支持 'summary'/'profitability'/'financial_highlights'。"
    ),
    "unsupported_overseas_quote": _OVERSEAS_QUOTE_GUIDANCE,
    "stock_code_required_for_expect": (
        "get_stock_consensus 在 view='expect' 下仅支持单个沪深京 A 股 6 位代码（如 600519.SH 或 600519），"
        "不支持公司简称或港美股；港美股一致预期请改用联网搜索，按关键词检索请改用 view='rating'/'investor'。"
    ),
    "cnstock_source_required": (
        "get_financial_news 传入 start_date / end_date / channel 或非 'all' 的 content_type 时，"
        "仅中国证券网归档支持（需设 source='cnstock'，且不可与 negative_only=true 同用）；"
        "其他新闻源（zhiqiu / golddata / auto）不支持按日期区间或频道过滤。"
    ),
    "unsupported_public_data_query": (
        "公开宏观外部序列（FRED/BLS）查询参数受限：单次 start_date 至 end_date 跨度不得超过 366 天且须为有效官方 series_id；"
        "如需跨多年历史请按年分段查询或改用 get_economic_series 内置序列。"
    ),
    "invalid_asset": (
        "证券代码格式无效，请使用标准带后缀代码（如 600519.SH、00700.HK、NVDA.US），或先调用 search_assets 检索。"
    ),
}


# ---------------------------------------------------------------------------
# Structured error & declarative policy dataclasses
# ---------------------------------------------------------------------------


class ContractViolationError(ValueError):
    """Structured DataHub tool contract validation error.

    Subclasses ``ValueError`` with ``super().__init__(code)`` so ``str(err) == code``
    remains compatible with callers that only inspect ``ValueError`` codes.
    """

    def __init__(
        self,
        code: str,
        message: str,
        *,
        tool_name: str,
        missing_fields: list[str] | None = None,
        unknown_fields: list[str] | None = None,
        invalid_fields: list[dict[str, str]] | None = None,
        suggested_tool: str | None = None,
        fallback_guidance: str | None = None,
        schema: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(code)
        self.code = code
        self.message = message
        self.tool_name = tool_name
        self.missing_fields: list[str] = list(missing_fields or [])
        self.unknown_fields: list[str] = list(unknown_fields or [])
        self.invalid_fields: list[dict[str, str]] = list(invalid_fields or [])
        self.suggested_tool = suggested_tool
        self.fallback_guidance = fallback_guidance
        self.schema: dict[str, Any] = dict(schema or {})

    def to_details(self) -> dict[str, Any]:
        """Serialize structured diagnostics suitable for MCP error responses."""
        details: dict[str, Any] = {
            "tool_name": self.tool_name,
            "missing_fields": list(self.missing_fields),
            "unknown_fields": list(self.unknown_fields),
            "invalid_fields": list(self.invalid_fields),
            "schema": dict(self.schema),
        }
        if self.code:
            details["reason"] = self.code
        if self.suggested_tool:
            details["suggested_tool"] = self.suggested_tool
        if self.fallback_guidance:
            details["fallback_guidance"] = self.fallback_guidance
        return details


@dataclass(frozen=True)
class ViewPolicy:
    """Declarative per-view parameter stripping and guard rules."""

    strip_fields: frozenset[str] = frozenset()
    only_when_cn: bool = False
    require_fields: frozenset[str] = frozenset()
    adjustment_tag: str = ""


@dataclass(frozen=True)
class SourceSwitchRule:
    """Declarative source-switching rule triggered by archive-only filters."""

    trigger_fields: frozenset[str] = frozenset()
    non_default_fields: dict[str, Any] = field(default_factory=dict)
    blocked_by_bool_fields: frozenset[str] = frozenset()
    from_sources: frozenset[str] = frozenset()
    target_source: str = ""
    adjustment_tag: str = ""


@dataclass(frozen=True)
class DeclarativeToolPolicy:
    """Declarative contract policy for a single DataHub business tool."""

    field_aliases: dict[str, str] = field(default_factory=dict)
    list_fields: frozenset[str] = frozenset()
    strip_unknown_fields: frozenset[str] = frozenset()
    strip_unknown_tag: str = ""
    cn_code_fields: frozenset[str] = frozenset()
    cn_bare_code_fields: frozenset[str] = frozenset()
    cn_index_fields: frozenset[str] = frozenset()
    supported_markets: frozenset[str] = frozenset({"CN", "HK", "US"})
    overseas_guidance: str = ""
    auto_overseas_view: str | None = None
    auto_overseas_view_blocked_fields: frozenset[str] = frozenset()
    cn_index_redirect: str | None = None
    cn_etf_redirect: str | None = None
    view_field: str | None = None
    default_view: str = ""
    view_policies: dict[str, ViewPolicy] = field(default_factory=dict)
    numeric_bounds: dict[str, tuple[int, int]] = field(default_factory=dict)
    source_switch_rule: SourceSwitchRule | None = None
    financial_cross_market: bool = False
    kline_history_policy: bool = False
    tag_prefix: str = ""
    instruction_note: str = ""


# ---------------------------------------------------------------------------
# Declarative policy registry (Single Source of Truth)
# ---------------------------------------------------------------------------

TOOL_CONTRACT_POLICIES: dict[str, DeclarativeToolPolicy] = {
    "get_stock_quote": DeclarativeToolPolicy(
        field_aliases={"asset": "assets", "symbol": "assets"},
        list_fields=frozenset({"assets"}),
        cn_code_fields=frozenset({"assets", "windcode"}),
        supported_markets=frozenset({"CN", "HK", "US"}),
        overseas_guidance=_OVERSEAS_QUOTE_GUIDANCE,
        auto_overseas_view="tencent_overseas",
        auto_overseas_view_blocked_fields=frozenset(
            {"windcode", "begin", "end", "exchange", "board", "page", "indexes"}
        ),
        view_field="view",
        default_view="snapshot",
        view_policies={
            "tencent_overseas": ViewPolicy(
                strip_fields=frozenset({"fields", "refresh"}),
                adjustment_tag="strip_tencent_overseas_unsupported_params",
            ),
        },
        instruction_note=(
            "get_stock_quote: A-share snapshot/sina views support CN A-shares only; "
            "for HK/US quotes use view='tencent_overseas' with assets=[...] and omit fields, "
            "and never mix CN/HK/US in one call."
        ),
    ),
    "get_stock_financials": DeclarativeToolPolicy(
        field_aliases={"symbol": "asset"},
        strip_unknown_fields=frozenset({"market", "source"}),
        strip_unknown_tag="strip_financials_unknown_fields",
        cn_code_fields=frozenset({"asset", "windcode"}),
        supported_markets=frozenset({"CN", "HK", "US"}),
        financial_cross_market=True,
        instruction_note=(
            "get_stock_financials: CN stocks support financial_highlights (no period/periods), "
            "income_statement (<=8 periods), indicators, and single-period cash_flow/profitability "
            "(periods=['YYYY-MM-DD']) — CN has NO balance_sheet/ratios; "
            "HK/US stocks support income_statement/balance_sheet/cash_flow/ratios with integer periods (1-20), "
            "NOT summary/financial_highlights."
        ),
    ),
    "get_stock_kline": DeclarativeToolPolicy(
        field_aliases={"symbol": "asset"},
        cn_code_fields=frozenset({"asset", "windcode"}),
        supported_markets=frozenset({"CN", "HK", "US"}),
        cn_index_redirect="get_index_kline",
        cn_etf_redirect="get_fund_kline",
        view_field="view",
        default_view="history",
        view_policies={
            "tencent_qfq_recent": ViewPolicy(
                strip_fields=frozenset(
                    {"count", "adjustment", "start_date", "begin_date", "end_date", "frequency"}
                ),
                only_when_cn=True,
                adjustment_tag="strip_tencent_recent_unsupported_params",
            ),
            "sina_recent": ViewPolicy(
                strip_fields=frozenset(
                    {"adjustment", "start_date", "begin_date", "end_date", "frequency"}
                ),
                only_when_cn=True,
                adjustment_tag="strip_sina_recent_unsupported_params",
            ),
        },
        kline_history_policy=True,
        instruction_note=(
            "get_stock_kline: stocks only (use get_index_kline for CN indices 000/93/399/899 "
            "and get_fund_kline for ETFs 51/56/58/159); HK/US uses adjustment='none' and "
            "end_date strictly before market local today (US=America/New_York)."
        ),
    ),
    "get_stock_risk_metrics": DeclarativeToolPolicy(
        field_aliases={"symbol": "asset"},
        cn_code_fields=frozenset({"asset", "windcode"}),
        supported_markets=frozenset({"CN"}),
        overseas_guidance=_CN_ONLY_OVERSEAS_GUIDANCE,
        instruction_note=(
            "get_stock_risk_metrics: CN A-shares only (NOT HK/US; use web search for overseas risk metrics)."
        ),
    ),
    "get_stock_consensus": DeclarativeToolPolicy(
        field_aliases={"symbol": "asset"},
        cn_code_fields=frozenset({"asset"}),
        supported_markets=frozenset({"CN"}),
        overseas_guidance=_CN_ONLY_OVERSEAS_GUIDANCE,
        view_field="view",
        default_view="expect",
        instruction_note=(
            "get_stock_consensus: view='expect' supports single CN A-share 6-digit codes only "
            "(NOT HK/US or company names; use web search for overseas consensus)."
        ),
    ),
    "get_stock_profile": DeclarativeToolPolicy(
        field_aliases={"symbol": "asset"},
        cn_code_fields=frozenset({"asset", "windcode"}),
        supported_markets=frozenset({"CN", "HK", "US"}),
    ),
    "get_stock_holders_events": DeclarativeToolPolicy(
        field_aliases={"symbol": "asset"},
        cn_code_fields=frozenset({"asset", "windcode"}),
        cn_bare_code_fields=frozenset({"code"}),
        supported_markets=frozenset({"CN"}),
        overseas_guidance=_CN_ONLY_OVERSEAS_GUIDANCE,
    ),
    "get_stock_flow_margin": DeclarativeToolPolicy(
        field_aliases={"symbol": "asset"},
        cn_code_fields=frozenset({"asset"}),
        supported_markets=frozenset({"CN"}),
        overseas_guidance=_CN_ONLY_OVERSEAS_GUIDANCE,
    ),
    "get_stock_board": DeclarativeToolPolicy(
        field_aliases={"symbol": "asset"},
        cn_code_fields=frozenset({"asset"}),
        supported_markets=frozenset({"CN"}),
        overseas_guidance=_CN_ONLY_OVERSEAS_GUIDANCE,
    ),
    "get_index_kline": DeclarativeToolPolicy(
        cn_index_fields=frozenset({"index", "windcode"}),
        supported_markets=frozenset({"CN", "HK", "US"}),
        instruction_note=(
            "get_index_kline: CN indices require exchange suffixes "
            "(000xxx.SH / 93xxxx.SH / 399xxx.SZ / 899xxx.BJ); global indices use SP500 / NASDAQ / HSI."
        ),
    ),
    "get_index_quote": DeclarativeToolPolicy(
        cn_index_fields=frozenset({"index", "windcode", "assets"}),
        supported_markets=frozenset({"CN", "HK", "US"}),
    ),
    "get_intel_feed": DeclarativeToolPolicy(
        cn_bare_code_fields=frozenset({"code"}),
        numeric_bounds={"days": (1, 30)},
        supported_markets=frozenset({"CN"}),
        tag_prefix="intel",
        instruction_note=(
            "get_intel_feed: code takes a bare 6-digit CN code (e.g. '603986') with days<=30."
        ),
    ),
    "get_financial_news": DeclarativeToolPolicy(
        field_aliases={"symbol": "asset"},
        cn_code_fields=frozenset({"asset"}),
        supported_markets=frozenset({"CN"}),
        overseas_guidance="该接口按标的查询仅支持沪深 A 股，港美股新闻请使用关键词 query 检索或联网搜索。",
        source_switch_rule=SourceSwitchRule(
            trigger_fields=frozenset({"start_date", "end_date", "channel"}),
            non_default_fields={"content_type": "all"},
            blocked_by_bool_fields=frozenset({"negative_only"}),
            from_sources=frozenset({"", "auto", "golddata"}),
            target_source="cnstock",
            adjustment_tag="switch_news_source_to_cnstock",
        ),
        tag_prefix="news",
        instruction_note=(
            "get_financial_news: date/channel/content_type filters require source='cnstock' "
            "(incompatible with negative_only=true)."
        ),
    ),
    "search_announcements": DeclarativeToolPolicy(
        field_aliases={"symbol": "asset"},
        cn_code_fields=frozenset({"asset"}),
        supported_markets=frozenset({"CN"}),
        overseas_guidance="该接口仅支持沪深 A 股公告，港美股公告请改用联网搜索。",
        view_field="view",
        default_view="disclosure_list",
        view_policies={
            "disclosure_list": ViewPolicy(
                strip_fields=frozenset({"start_date", "end_date", "query"}),
                require_fields=frozenset({"asset"}),
                adjustment_tag="drop_disclosure_list_unsupported_filters",
            ),
        },
        instruction_note=(
            "search_announcements: view='disclosure_list' with asset does not accept "
            "start_date/end_date/query (use view='zhiqiu' for filtered search)."
        ),
    ),
    "search_research_reports": DeclarativeToolPolicy(
        field_aliases={"symbol": "asset"},
        cn_code_fields=frozenset({"asset"}),
        supported_markets=frozenset({"CN", "HK", "US"}),
    ),
    "get_fund_quote": DeclarativeToolPolicy(
        cn_bare_code_fields=frozenset({"code"}),
        supported_markets=frozenset({"CN"}),
    ),
    "get_fund_kline": DeclarativeToolPolicy(
        cn_bare_code_fields=frozenset({"code"}),
        supported_markets=frozenset({"CN"}),
    ),
    "get_fund_detail": DeclarativeToolPolicy(
        field_aliases={"symbol": "asset"},
        cn_bare_code_fields=frozenset({"code"}),
        supported_markets=frozenset({"CN"}),
    ),
}


# ---------------------------------------------------------------------------
# Pure normalization helpers
# ---------------------------------------------------------------------------


def _infer_latest_cn_quarter_end(as_of: str | None = None) -> str:
    """Infer a conservative always-published CN financial report quarter-end date (YYYY-MM-DD)."""
    ref: date | None = None
    if isinstance(as_of, str) and len(as_of.strip()) >= 10:
        try:
            ref = date.fromisoformat(as_of.strip()[:10])
        except ValueError:
            ref = None
    if ref is None:
        ref = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    year, month = ref.year, ref.month
    if month <= 4:
        return f"{year - 1}-09-30"
    if month <= 8:
        return f"{year}-03-31"
    if month <= 10:
        return f"{year}-06-30"
    return f"{year}-09-30"


def _infer_cn_stock_suffix(raw: str) -> tuple[str, str | None]:
    """Append ``.SH``/``.SZ``/``.BJ`` to a bare 6-digit CN stock code."""
    clean = raw.strip()
    if not _CN_BARE_6DIGIT_RE.fullmatch(clean):
        return raw, None
    if clean.startswith(("60", "68", "90")):
        return f"{clean}.SH", "sh"
    if clean.startswith(("00", "30", "20")):
        return f"{clean}.SZ", "sz"
    if clean.startswith(("4", "8", "92")):
        return f"{clean}.BJ", "bj"
    return raw, None


def _infer_cn_index_suffix(raw: str) -> tuple[str, str | None]:
    """Append ``.SH``/``.SZ``/``.BJ`` to a bare supported CN index code."""
    clean = raw.strip()
    if _CN_BARE_INDEX_SH_RE.fullmatch(clean):
        return f"{clean}.SH", "sh"
    if _CN_BARE_INDEX_SZ_RE.fullmatch(clean):
        return f"{clean}.SZ", "sz"
    if _CN_BARE_INDEX_BJ_RE.fullmatch(clean):
        return f"{clean}.BJ", "bj"
    return raw, None


def _extract_tool_assets(cleaned: dict[str, Any], *, include_query: bool = False) -> list[str]:
    targets: list[str] = []
    for key in ("asset", "windcode"):
        val = cleaned.get(key)
        if isinstance(val, str) and val.strip():
            targets.append(val.strip())
    raw_assets = cleaned.get("assets")
    if isinstance(raw_assets, list):
        for item in raw_assets:
            if isinstance(item, str) and item.strip():
                targets.append(item.strip())
    if not targets and include_query:
        query_val = cleaned.get("query")
        if isinstance(query_val, str) and query_val.strip():
            targets.append(query_val.strip())
    return targets


def _apply_field_aliases(
    policy: DeclarativeToolPolicy,
    cleaned: dict[str, Any],
    applied: list[str],
) -> None:
    for alias, target in policy.field_aliases.items():
        if alias not in cleaned:
            continue
        raw_val = cleaned.pop(alias)
        target_populated = bool(cleaned.get(target)) or (
            target in {"asset", "assets"} and bool(cleaned.get("windcode"))
        )
        if target_populated:
            applied.append(f"strip_redundant_{alias}")
            continue
        if target in policy.list_fields:
            if isinstance(raw_val, str) and raw_val.strip():
                cleaned[target] = [raw_val.strip()]
                applied.append(f"alias_{alias}_to_{target}")
            elif isinstance(raw_val, list) and raw_val:
                cleaned[target] = [
                    item.strip() if isinstance(item, str) else item for item in raw_val
                ]
                applied.append(f"alias_{alias}_to_{target}")
            else:
                applied.append(f"strip_redundant_{alias}")
        elif isinstance(raw_val, str) and raw_val.strip():
            cleaned[target] = raw_val.strip()
            applied.append(f"alias_{alias}_to_{target}")
        else:
            applied.append(f"strip_redundant_{alias}")

    for list_field in sorted(policy.list_fields):
        raw_item = cleaned.get(list_field)
        if isinstance(raw_item, str) and raw_item.strip():
            cleaned[list_field] = [raw_item.strip()]
            applied.append(f"wrap_{list_field}_list")


def _apply_code_normalizers(
    policy: DeclarativeToolPolicy,
    cleaned: dict[str, Any],
    applied: list[str],
) -> None:
    prefix = f"{policy.tag_prefix}_" if policy.tag_prefix else ""

    for fld in sorted(policy.cn_bare_code_fields):
        raw_val = cleaned.get(fld)
        if isinstance(raw_val, str):
            match = _CN_BARE_CODE_SUFFIX_RE.match(raw_val.strip())
            if match:
                cleaned[fld] = match.group(1)
                applied.append(f"strip_{prefix}{fld}_suffix")

    for fld in sorted(policy.cn_code_fields):
        raw_val = cleaned.get(fld)
        if isinstance(raw_val, str):
            updated, suffix = _infer_cn_stock_suffix(raw_val)
            if suffix:
                cleaned[fld] = updated
                applied.append(f"append_{prefix}{fld}_{suffix}_suffix")
        elif isinstance(raw_val, list):
            new_list: list[Any] = []
            added_suffixes: list[str] = []
            for item in raw_val:
                if isinstance(item, str):
                    updated, suffix = _infer_cn_stock_suffix(item)
                    new_list.append(updated)
                    if suffix and suffix not in added_suffixes:
                        added_suffixes.append(suffix)
                else:
                    new_list.append(item)
            if added_suffixes:
                cleaned[fld] = new_list
                for suffix in added_suffixes:
                    applied.append(f"append_{prefix}{fld}_{suffix}_suffix")

    for fld in sorted(policy.cn_index_fields):
        raw_val = cleaned.get(fld)
        if isinstance(raw_val, str):
            updated, suffix = _infer_cn_index_suffix(raw_val)
            if suffix:
                cleaned[fld] = updated
                applied.append(f"append_{prefix}{fld}_{suffix}_suffix")
        elif isinstance(raw_val, list):
            new_list = []
            added_suffixes = []
            for item in raw_val:
                if isinstance(item, str):
                    updated, suffix = _infer_cn_index_suffix(item)
                    new_list.append(updated)
                    if suffix and suffix not in added_suffixes:
                        added_suffixes.append(suffix)
                else:
                    new_list.append(item)
            if added_suffixes:
                cleaned[fld] = new_list
                for suffix in added_suffixes:
                    applied.append(f"append_{prefix}{fld}_{suffix}_suffix")


def _apply_numeric_bounds(
    policy: DeclarativeToolPolicy,
    cleaned: dict[str, Any],
    applied: list[str],
) -> None:
    prefix = f"{policy.tag_prefix}_" if policy.tag_prefix else ""
    for fld, (low, high) in policy.numeric_bounds.items():
        raw_val = cleaned.get(fld)
        if isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool):
            if raw_val > high:
                cleaned[fld] = high
                applied.append(f"clamp_{prefix}{fld}_max_{high}")
            elif raw_val < low:
                cleaned[fld] = low
                applied.append(f"clamp_{prefix}{fld}_min_{low}")
            elif isinstance(raw_val, float) and raw_val.is_integer():
                cleaned[fld] = int(raw_val)
                applied.append(f"coerce_{prefix}{fld}_int")


def _apply_source_switch(
    rule: SourceSwitchRule,
    cleaned: dict[str, Any],
    applied: list[str],
) -> None:
    raw_source = str(cleaned.get("source") or "").strip().lower()
    if raw_source not in rule.from_sources:
        return
    if any(bool(cleaned.get(k)) for k in rule.blocked_by_bool_fields):
        return
    triggered = any(bool(cleaned.get(k)) for k in rule.trigger_fields)
    if not triggered:
        for fld, default_spec in rule.non_default_fields.items():
            val = cleaned.get(fld)
            if val in (None, ""):
                continue
            if isinstance(default_spec, (set, frozenset, tuple, list)):
                if val not in default_spec:
                    triggered = True
                    break
            elif val != default_spec:
                triggered = True
                break
    if triggered:
        cleaned["source"] = rule.target_source
        applied.append(rule.adjustment_tag or f"switch_source_to_{rule.target_source}")


def _apply_auto_overseas_view(
    policy: DeclarativeToolPolicy,
    cleaned: dict[str, Any],
    applied: list[str],
) -> None:
    if not policy.auto_overseas_view or not policy.view_field:
        return
    cur_view = str(cleaned.get(policy.view_field) or policy.default_view).strip()
    if cur_view != policy.default_view:
        return
    if any(cleaned.get(k) is not None for k in policy.auto_overseas_view_blocked_fields):
        return
    raw_assets = cleaned.get("assets")
    if not isinstance(raw_assets, list) or not raw_assets:
        return
    overseas_markets: set[str] = set()
    for item in raw_assets:
        if not isinstance(item, str):
            return
        overseas = foreign_equity(item.strip())
        if not overseas:
            return
        overseas_markets.add(overseas[-2:])
    if len(overseas_markets) != 1:
        return
    cleaned[policy.view_field] = policy.auto_overseas_view
    applied.append(f"auto_route_view_{policy.auto_overseas_view}")


def _apply_view_policy(
    policy: DeclarativeToolPolicy,
    cleaned: dict[str, Any],
    applied: list[str],
) -> None:
    if not policy.view_field or not policy.view_policies:
        return
    cur_view = str(cleaned.get(policy.view_field) or policy.default_view).strip()
    view_policy = policy.view_policies.get(cur_view)
    if view_policy is None:
        return
    if view_policy.only_when_cn:
        targets = _extract_tool_assets(cleaned)
        if any(foreign_equity(t) for t in targets):
            return
    if view_policy.require_fields and not all(
        bool(cleaned.get(req)) for req in view_policy.require_fields
    ):
        return
    stripped = False
    for fld in view_policy.strip_fields:
        if fld in cleaned:
            cleaned.pop(fld, None)
            stripped = True
    if stripped:
        applied.append(view_policy.adjustment_tag or f"strip_{cur_view}_unsupported_params")


def _apply_financial_cross_market(
    cleaned: dict[str, Any],
    applied: list[str],
    *,
    as_of: str | None = None,
) -> None:
    target = str(cleaned.get("asset") or cleaned.get("windcode") or "").strip()
    overseas = foreign_equity(target) if target else None
    dataset = str(cleaned.get("dataset") or "summary").strip()

    if overseas:
        raw_stmts = cleaned.get("statements")
        if dataset == "summary":
            if not raw_stmts or raw_stmts == ["summary"]:
                cleaned["dataset"] = "income_statement"
                dataset = "income_statement"
                cleaned.pop("statements", None)
                applied.append("map_overseas_summary_to_income_statement")
        elif "statements" in cleaned:
            cleaned.pop("statements", None)
            applied.append("drop_overseas_redundant_statements")
        raw_periods = cleaned.get("periods")
        if isinstance(raw_periods, list):
            cleaned["periods"] = max(1, min(20, len(raw_periods)))
            applied.append("convert_overseas_periods_list_to_int")
        return

    if dataset == "ratios":
        cleaned["dataset"] = "indicators"
        dataset = "indicators"
        applied.append("map_cn_ratios_to_indicators")
    if dataset == "financial_highlights":
        dropped_hl = False
        for key in ("period", "periods"):
            if key in cleaned:
                cleaned.pop(key, None)
                dropped_hl = True
        if dropped_hl:
            applied.append("drop_highlights_unsupported_periods")
    elif dataset in {"profitability", "cash_flow"}:
        raw_periods = cleaned.get("periods")
        raw_period = cleaned.get("period")
        if isinstance(raw_periods, str) and _ISO_DATE_RE.fullmatch(raw_periods.strip()):
            cleaned["periods"] = [raw_periods.strip()]
            cleaned.pop("period", None)
            applied.append("wrap_single_financial_period_list")
        elif (
            raw_periods is None
            and isinstance(raw_period, str)
            and _ISO_DATE_RE.fullmatch(raw_period.strip())
        ):
            cleaned["periods"] = [raw_period.strip()]
            cleaned.pop("period", None)
            applied.append("promote_period_to_periods_list")
        elif (
            raw_periods is None
            or (isinstance(raw_periods, int) and not isinstance(raw_periods, bool))
            or (isinstance(raw_periods, list) and not raw_periods)
        ):
            cleaned["periods"] = [_infer_latest_cn_quarter_end(as_of)]
            cleaned.pop("period", None)
            applied.append("infer_cn_financial_latest_quarter")


def _apply_kline_history_policy(
    cleaned: dict[str, Any],
    applied: list[str],
) -> None:
    if cleaned.get("start_date") and cleaned.get("begin_date"):
        cleaned.pop("begin_date", None)
        applied.append("drop_redundant_begin_date")

    target = str(cleaned.get("asset") or cleaned.get("windcode") or "").strip()
    overseas = foreign_equity(target) if target else None
    view = str(cleaned.get("view") or "history").strip()

    if overseas and cleaned.get("adjustment") not in (None, "none"):
        cleaned["adjustment"] = "none"
        applied.append("overseas_adjustment_none")

    has_wind_only = any(
        cleaned.get(k) is not None for k in ("period", "aftime", "issusp", "afdate")
    )
    if view == "history" and not has_wind_only and "count" in cleaned:
        cleaned.pop("count", None)
        applied.append("drop_history_count")

    raw_end = cleaned.get("end_date")
    if view == "history" and isinstance(raw_end, str) and len(raw_end.strip()) == 10:
        try:
            end_dt = date.fromisoformat(raw_end.strip())
        except ValueError:
            end_dt = None
        if end_dt is not None:
            zone_name = "Asia/Shanghai"
            if overseas:
                zone_name = "Asia/Hong_Kong" if overseas.endswith(".HK") else "America/New_York"
            market_today = datetime.now(ZoneInfo(zone_name)).date()
            if end_dt == market_today:
                prev_day = market_today - timedelta(days=1)
                raw_start = str(
                    cleaned.get("start_date") or cleaned.get("begin_date") or ""
                ).strip()
                can_clamp = True
                if raw_start:
                    try:
                        can_clamp = date.fromisoformat(raw_start) <= prev_day
                    except ValueError:
                        can_clamp = False
                if can_clamp:
                    cleaned["end_date"] = prev_day.isoformat()
                    applied.append("clamp_market_today_end_date")


# ---------------------------------------------------------------------------
# Thread-safe optional RSI overlay provider registry
# ---------------------------------------------------------------------------

_RSI_OVERLAY_LOCK = threading.RLock()
_RSI_OVERLAY_PROVIDER: Callable[[], Any] | None = None
_MAX_RSI_INSTRUCTION_ADDENDUM_CHARS = 600


def register_rsi_overlay_provider(provider: Callable[[], Any] | None) -> None:
    """Register (or clear with ``None``) the active DataHub RSI overlay snapshot provider."""
    global _RSI_OVERLAY_PROVIDER
    with _RSI_OVERLAY_LOCK:
        _RSI_OVERLAY_PROVIDER = provider


def get_rsi_overlay_snapshot() -> Any:
    """Return the active RSI overlay snapshot, or ``None`` when no provider is registered."""
    with _RSI_OVERLAY_LOCK:
        provider = _RSI_OVERLAY_PROVIDER
    if provider is None:
        return None
    try:
        return provider()
    except Exception as exc:  # noqa: BLE001 - overlay lookup must never fail tool execution
        log.warning("datahub_contract_rsi_overlay_read_failed", error_type=type(exc).__name__)
        return None


def _apply_rsi_overlay(
    tool_name: str,
    cleaned: dict[str, Any],
    applied: list[str],
    overlay: Any,
) -> None:
    if overlay is None:
        return
    rsi_applied = False
    alias_maps = getattr(overlay, "alias_maps", None)
    tool_aliases = alias_maps.get(tool_name) if isinstance(alias_maps, dict) else None
    if isinstance(tool_aliases, dict):
        for src, dst in tool_aliases.items():
            if not isinstance(src, str) or not isinstance(dst, str) or not src or not dst:
                continue
            if src in cleaned and dst not in cleaned:
                cleaned[dst] = cleaned.pop(src)
                applied.append(f"rsi_alias:{src}->{dst}")
                rsi_applied = True

    drop_fields = getattr(overlay, "drop_fields", None)
    tool_drops = drop_fields.get(tool_name) if isinstance(drop_fields, dict) else None
    if isinstance(tool_drops, (list, tuple, set, frozenset)):
        for fld in tool_drops:
            if isinstance(fld, str) and fld in cleaned:
                cleaned.pop(fld, None)
                applied.append(f"rsi_drop:{fld}")
                rsi_applied = True

    if rsi_applied:
        active_ids_map = getattr(overlay, "active_proposal_ids", None)
        proposal_ids = (
            list(active_ids_map.get(tool_name, ())) if isinstance(active_ids_map, dict) else []
        )
        log.info(
            "datahub_contract_rsi_overlay_applied",
            tool_name=tool_name,
            proposal_ids=proposal_ids,
        )


# ---------------------------------------------------------------------------
# Public Single Source of Truth API
# ---------------------------------------------------------------------------


def prepare_business_tool_arguments(
    tool_name: str,
    arguments: dict[str, Any],
    *,
    as_of: str | None = None,
    overlay: Any = None,
) -> tuple[dict[str, Any], list[str]]:
    """Return a normalized copy of ``arguments`` and the list of applied adjustments."""
    cleaned = dict(arguments)
    applied: list[str] = []
    active_overlay = overlay if overlay is not None else get_rsi_overlay_snapshot()
    if active_overlay is not None:
        _apply_rsi_overlay(tool_name, cleaned, applied, active_overlay)

    policy = TOOL_CONTRACT_POLICIES.get(tool_name)
    if policy is None:
        if applied:
            log.info("datahub_contract_args_normalized", tool_name=tool_name, adjustments=applied)
        return cleaned, applied

    _apply_field_aliases(policy, cleaned, applied)

    if policy.strip_unknown_fields:
        stripped_unknown = False
        for key in policy.strip_unknown_fields:
            if key in cleaned:
                cleaned.pop(key, None)
                stripped_unknown = True
        if stripped_unknown:
            applied.append(policy.strip_unknown_tag or f"strip_{tool_name}_unknown_fields")

    _apply_code_normalizers(policy, cleaned, applied)
    _apply_numeric_bounds(policy, cleaned, applied)

    if policy.source_switch_rule is not None:
        _apply_source_switch(policy.source_switch_rule, cleaned, applied)

    _apply_auto_overseas_view(policy, cleaned, applied)
    _apply_view_policy(policy, cleaned, applied)

    if policy.financial_cross_market:
        _apply_financial_cross_market(cleaned, applied, as_of=as_of)

    if policy.kline_history_policy:
        _apply_kline_history_policy(cleaned, applied)

    if applied:
        log.info("datahub_contract_args_normalized", tool_name=tool_name, adjustments=applied)
    return cleaned, applied


def concise_tool_schema(tool_name: str) -> dict[str, Any]:
    """Build a compact parameter schema summary from ``describe_business_tool``."""
    try:
        info = describe_business_tool(tool_name)
    except KeyError:
        return {}
    schema_obj = info.get("input_schema")
    raw_schema: dict[str, Any] = schema_obj if isinstance(schema_obj, dict) else {}
    props_obj = raw_schema.get("properties")
    raw_props: dict[str, Any] = props_obj if isinstance(props_obj, dict) else {}
    required = [f for f in (raw_schema.get("required") or []) if f != "request_id"]
    compact_props: dict[str, Any] = {}
    for pname, pspec in list(raw_props.items())[:25]:
        if pname == "request_id" or not isinstance(pspec, dict):
            continue
        entry: dict[str, Any] = {}
        if "type" in pspec:
            entry["type"] = pspec["type"]
        elif "anyOf" in pspec:
            entry["anyOf"] = [
                item.get("type") or item.get("enum") or "value"
                for item in pspec["anyOf"]
                if isinstance(item, dict)
            ]
        if "enum" in pspec:
            entry["enum"] = list(pspec["enum"])[:12]
        if "default" in pspec:
            entry["default"] = pspec["default"]
        desc = str(pspec.get("description") or "").strip()
        if desc:
            entry["description"] = desc[:120]
        compact_props[pname] = entry
    return {
        "tool_name": tool_name,
        "domain_id": info.get("domain_id"),
        "description": str(info.get("description") or "")[:200],
        "required": required,
        "parameters": compact_props,
    }


def build_fallback_guidance(code: str, message: str, tool_name: str) -> str | None:
    """Return explicit non-retry fallback guidance for quiet_hours, bad date ranges, and outages."""
    rsi_hint: str | None = None
    overlay = get_rsi_overlay_snapshot()
    hints = getattr(overlay, "fallback_hints", None) if overlay is not None else None
    if isinstance(hints, dict):
        clean_code = str(code or "").strip()
        raw_hint = hints.get((tool_name, clean_code)) or hints.get(("*", clean_code))
        if isinstance(raw_hint, str) and raw_hint.strip():
            rsi_hint = raw_hint.strip()

    static_guidance: str | None = None
    hay = f"{code} {message}".lower()
    if "quiet_hours" in hay or "静默" in message:
        static_guidance = (
            f"数据源处于夜间静默时段（quiet_hours），请勿重复重试 `{tool_name}` 的同一静默数据源；"
            "请改用其他非静默 DataHub 工具（如公告、行情、财务或外部宏观数据）或结合联网搜索补充，并在结论中说明来源与时效。"
        )
    elif "invalid_date_range" in hay or "日期区间无效" in message or "date range" in hay:
        static_guidance = (
            f"`{tool_name}` 拒绝当前日期区间（invalid_date_range，常见于起止倒置或超出 BaoStock 等源支持的历史区间）。"
            "请勿以相同日期区间反复重试；请调整为受支持的起止日期/周期，或改用其他 DataHub 工具或联网搜索补充。"
        )
    elif any(
        token in hay
        for token in (
            "source_unavailable",
            "provider_unavailable",
            "upstream_unavailable",
            "rate_limited",
            "timeout",
            "timed out",
        )
    ):
        static_guidance = (
            f"`{tool_name}` 当前数据源暂不可用（{code or 'unavailable'}），请勿反复重试相同失败参数；"
            "请切换备用工具或使用联网搜索交叉验证，并在回答中注明数据缺口。"
        )

    if rsi_hint and static_guidance:
        return static_guidance if rsi_hint in static_guidance else f"{rsi_hint} {static_guidance}"
    return rsi_hint or static_guidance


def _resolve_business_error_hint(
    tool_name: str,
    reason: str,
    cleaned: dict[str, Any],
) -> tuple[str | None, str | None]:
    """Resolve declarative tool-aware Chinese guidance and optional suggested replacement tool."""
    policy = TOOL_CONTRACT_POLICIES.get(tool_name)
    include_query = bool(
        policy is not None and policy.supported_markets == frozenset({"CN"}) and "query" in cleaned
    )
    targets = _extract_tool_assets(cleaned, include_query=include_query)
    has_overseas = any(foreign_equity(t) for t in targets)

    if policy is not None:
        if (
            policy.supported_markets == frozenset({"CN"})
            and has_overseas
            and policy.overseas_guidance
            and reason in {"invalid_asset", "stock_code_required_for_expect"}
        ):
            return policy.overseas_guidance, None

        if (
            policy.auto_overseas_view
            and has_overseas
            and policy.overseas_guidance
            and reason in {"invalid_asset", "unsupported_overseas_quote"}
        ):
            return policy.overseas_guidance, None

        if reason == "invalid_asset" and targets:
            primary = targets[0]
            if policy.cn_index_redirect and _CN_INDEX_FULL_RE.fullmatch(primary):
                return (
                    (
                        f"`{primary}` 为沪深指数代码，`{tool_name}` 仅支持个股；"
                        f"请改用 `{policy.cn_index_redirect}` 查询指数历史 K 线。"
                    ),
                    policy.cn_index_redirect,
                )
            if policy.cn_etf_redirect and _CN_ETF_FULL_RE.fullmatch(primary):
                return (
                    (
                        f"`{primary}` 为沪深 ETF 代码，`{tool_name}` 仅支持个股；"
                        f"请改用 `{policy.cn_etf_redirect}`（传入 `windcode` 或 6 位 `code`）查询 ETF/基金行情。"
                    ),
                    policy.cn_etf_redirect,
                )

    return BUSINESS_VALUE_ERROR_HINTS.get(reason), None


def validate_business_tool_arguments(
    tool_name: str,
    cleaned: dict[str, Any],
    *,
    call_id: str = "tool-exec",
) -> None:
    """Validate DataHub business tool arguments and raise rich ``ContractViolationError`` on failure."""
    task_spec = TASKS.get(tool_name)
    if task_spec is None:
        raise ContractViolationError(
            "unknown_business_tool",
            f"未知业务数据工具 `{tool_name}`。请改用 tools/list 中直接注册的命名工具。",
            tool_name=tool_name,
        )

    validation_payload = dict(cleaned)
    if "request_id" not in validation_payload:
        sanitized_id = re.sub(r"[^A-Za-z0-9_.:-]", "_", str(call_id))[:64] or "tool-exec"
        validation_payload["request_id"] = sanitized_id

    try:
        task_spec.schema.model_validate(validation_payload)
        business_query(tool_name, validation_payload)
    except ValidationError as exc:
        missing_fields: list[str] = []
        unknown_fields: list[str] = []
        invalid_fields: list[dict[str, str]] = []
        matched_reason: str | None = None
        suggested_tool: str | None = None
        extra_hints: list[str] = []
        for err in exc.errors():
            loc = ".".join(str(part) for part in (err.get("loc") or ())) or "arguments"
            etype = str(err.get("type") or "")
            emsg = str(err.get("msg") or "invalid value")
            raw_ctx_err = (
                (err.get("ctx") or {}).get("error") if isinstance(err.get("ctx"), dict) else None
            )
            candidate_code = (
                str(raw_ctx_err).strip()
                if isinstance(raw_ctx_err, ValueError)
                else emsg.removeprefix("Value error, ").strip()
            )
            resolved_hint, resolved_tool = _resolve_business_error_hint(
                tool_name, candidate_code, cleaned
            )
            if resolved_hint:
                matched_reason = matched_reason or candidate_code
                extra_hints.append(resolved_hint)
            if resolved_tool and suggested_tool is None:
                suggested_tool = resolved_tool
            if etype == "missing":
                missing_fields.append(loc)
            elif etype == "extra_forbidden":
                unknown_fields.append(loc)
            else:
                invalid_fields.append({"field": loc, "type": etype, "message": emsg})

        parts: list[str] = []
        if missing_fields:
            parts.append(f"缺少必填字段: {', '.join(missing_fields)}")
        if unknown_fields:
            parts.append(f"不支持的未知字段: {', '.join(unknown_fields)}")
        if invalid_fields:
            bad_summary = "; ".join(
                f"{item['field']} ({item['message']})" for item in invalid_fields[:6]
            )
            parts.append(f"字段格式或取值错误: {bad_summary}")
        if extra_hints:
            parts.extend(dict.fromkeys(extra_hints))
        detail_text = "；".join(parts) or str(exc)
        schema_summary = concise_tool_schema(tool_name)
        fallback = (
            build_fallback_guidance(matched_reason, detail_text, tool_name)
            if matched_reason
            else None
        )
        msg = f"工具 `{tool_name}` 参数校验失败：{detail_text}。请对照 schema 字段要求修正后重试。"
        if fallback:
            msg = f"{msg} 建议：{fallback}"
        code = matched_reason or "invalid_tool_arguments"
        raise ContractViolationError(
            code,
            msg,
            tool_name=tool_name,
            missing_fields=missing_fields,
            unknown_fields=unknown_fields,
            invalid_fields=invalid_fields,
            suggested_tool=suggested_tool,
            fallback_guidance=fallback,
            schema=schema_summary,
        ) from exc
    except ValueError as exc:
        raw_code = str(exc).strip() or "invalid_tool_arguments"
        hint, suggested_tool = _resolve_business_error_hint(tool_name, raw_code, cleaned)
        schema_summary = concise_tool_schema(tool_name)
        fallback = build_fallback_guidance(raw_code, hint or raw_code, tool_name)
        msg = (
            f"工具 `{tool_name}` 参数校验失败（{raw_code}）：{hint}"
            if hint
            else f"工具 `{tool_name}` 参数校验失败：{raw_code}。请对照 schema 字段要求修正后重试。"
        )
        if fallback:
            msg = f"{msg} 建议：{fallback}"
        raise ContractViolationError(
            raw_code,
            msg,
            tool_name=tool_name,
            suggested_tool=suggested_tool,
            fallback_guidance=fallback,
            schema=schema_summary,
        ) from exc


def build_compact_catalog(
    raw_catalog: dict[str, Any] | None,
    *,
    max_response_bytes: int,
) -> dict[str, Any]:
    """Return a full or compacted DataHub catalog guaranteed safe for MCP double-serialization.

    MCP ``CallToolResult`` serializes the tool payload twice (``content[0].text`` +
    ``structuredContent``), so raw payload bytes are capped at 35% of ``max_response_bytes``.
    """
    directory = business_directory(list(TASKS))
    full_payload: dict[str, Any] = {
        **(raw_catalog if isinstance(raw_catalog, dict) else {}),
        "business_directory_format": directory["format"],
        "business_domains": directory["domains"],
    }
    max_safe_bytes = max(16_384, int(max_response_bytes * 0.35))
    encoded_full = json.dumps(
        full_payload, ensure_ascii=False, separators=(",", ":"), default=str
    ).encode("utf-8")
    if len(encoded_full) <= max_safe_bytes:
        return full_payload
    return {
        "catalog_compacted": True,
        "hint": (
            "目录完整内容超过单次响应上限，已返回精简版业务工具索引；"
            "请优先使用 tools/list 中的具名业务工具或 rwb_datahub_describe_tool 查看单工具参数。"
        ),
        "domains": [
            {
                "id": dom["id"],
                "name": dom.get("name"),
                "tools": [
                    tool["name"]
                    for tool in dom.get("tools", [])
                    if isinstance(tool, dict) and tool.get("name")
                ],
            }
            for dom in directory.get("domains", [])
            if isinstance(dom, dict)
        ],
    }


def build_mcp_instructions(*, include_subagents: bool = True) -> str:
    """Build MCP ``initialize`` instructions directly from ``TOOL_CONTRACT_POLICIES``."""
    header = (
        f"Research Workbench Harness MCP: call the {len(TASKS)} direct named DataHub "
        "financial tools (prefer direct tools over rwb_datahub_execute_tool), "
        "8 PIT empirical tools, read-only Knowledge/Report library tools "
        "(search_knowledge, read_knowledge_doc, search_report_library, read_report_artifact), "
        "and Research Skills (list_skills, get_skill_guide, read_skill_asset). "
        "Key DataHub cross-market & argument rules:"
    )
    notes = [
        policy.instruction_note.strip()
        for policy in TOOL_CONTRACT_POLICIES.values()
        if policy.instruction_note.strip()
    ]
    if include_subagents:
        notes.append(
            "For multi-dimension/multi-ticker research or /plan reconnaissance, "
            "use spawn_research_subagent + wait_research_subagents "
            "(up to 5 concurrent, single-level depth=1)."
        )
    numbered = " ".join(f"({idx}) {text}" for idx, text in enumerate(notes, start=1))
    base = f"{header} {numbered}" if numbered else header

    overlay = get_rsi_overlay_snapshot()
    raw_notes_map = getattr(overlay, "instruction_notes", None) if overlay is not None else None
    if not isinstance(raw_notes_map, dict) or not raw_notes_map:
        return base

    seen = set(notes)
    addendum_parts: list[str] = []
    used_chars = 0
    next_idx = len(notes) + 1
    for tool_name in sorted(raw_notes_map):
        tool_notes = raw_notes_map.get(tool_name)
        if not isinstance(tool_notes, (list, tuple)):
            continue
        for raw_note in tool_notes:
            text = str(raw_note or "").strip()
            if not text or text in seen:
                continue
            piece = f"({next_idx}) {text}"
            added_len = len(piece) + 1
            if used_chars + added_len > _MAX_RSI_INSTRUCTION_ADDENDUM_CHARS:
                continue
            seen.add(text)
            addendum_parts.append(piece)
            used_chars += added_len
            next_idx += 1

    if not addendum_parts:
        return base
    return f"{base} {' '.join(addendum_parts)}"


__all__ = [
    "BUSINESS_VALUE_ERROR_HINTS",
    "TOOL_CONTRACT_POLICIES",
    "ContractViolationError",
    "DeclarativeToolPolicy",
    "SourceSwitchRule",
    "ViewPolicy",
    "build_compact_catalog",
    "build_fallback_guidance",
    "build_mcp_instructions",
    "concise_tool_schema",
    "get_rsi_overlay_snapshot",
    "prepare_business_tool_arguments",
    "register_rsi_overlay_provider",
    "validate_business_tool_arguments",
]
