"""Financial docs and economic/macro domain schemas and BusinessQuery builders."""

from __future__ import annotations

import json
from datetime import date
from typing import Any, Literal

from pydantic import Field, model_validator

from core.observability import get_logger

from ..contracts import (
    CNSTOCK_SOURCE,
    BusinessQuery,
    hk_stock_symbol,
    us_stock_symbol,
)
from ..providers import ProviderError, cn_stock_identity
from ..public_data import public_data_query
from .common import (
    _GOLD_TIMING_VIEW_MAP,
    CN_MACRO_SERIES,
    OFFICIAL_EXTERNAL_MACRO_SERIES,
    US_FRED_MACRO_SERIES,
    TaskArguments,
    _normalize_date,
    _stock_external_query,
    stock_identity,
)

log = get_logger(__name__)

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
    def require_announcement_target(self) -> SearchAnnouncements:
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
    def require_report_target(self) -> SearchResearchReports:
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
    def require_transcript_target(self) -> EarningsTranscript:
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
    def require_wechat_target(self) -> SearchWechatArticles:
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
    arguments_json: str | dict[str, Any] | None = Field(default=None, max_length=16384)

    @model_validator(mode="after")
    def require_economic_target(self) -> EconomicSeries:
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
    def validate_calendar_scope(self) -> EconomicCalendar:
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


def build_docs_and_macro_query(
    name: str,
    values: dict[str, Any],
    *,
    start: str | None,
    end: str | None,
) -> BusinessQuery | None:
    """Build BusinessQuery for financial_docs and economic_data tools."""
    if name == "search_announcements":
        view = values.get("view", "disclosure_list")
        if values.get("article_id") or view == "disclosure_body":
            return _stock_external_query(name, "body", {"article_id": values["article_id"]})
        if view == "zhiqiu" or (view == "disclosure_list" and not values.get("asset")):
            zq_ann: dict[str, Any] = {"dataset": "announcement", "limit": values.get("limit", 20)}
            for k in ("asset", "query", "start_date", "end_date"):
                if k in values:
                    zq_ann[k] = values[k]
            return BusinessQuery(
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
            return BusinessQuery(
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
        return _stock_external_query(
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
            return BusinessQuery(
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
            return BusinessQuery(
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
            return BusinessQuery(
                capability="search_news",
                source="zhiqiu_wechat",
                allow_fallback=False,
                parameters=zq_news,
            )
        values.pop("negative_only", None)
        return BusinessQuery(capability="search_news", source="auto", parameters=values)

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
            return BusinessQuery(
                capability="search_research",
                source=zq_src,
                allow_fallback=False,
                parameters=zq_p,
            )
        values.pop("query", None)
        values.pop("days", None)
        return BusinessQuery(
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
            return BusinessQuery(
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
        return BusinessQuery(
            capability="search_research",
            source="zhiqiu_reports",
            allow_fallback=False,
            parameters=zq_rep,
        )

    if name == "read_research_report":
        read_src = values.pop("source", "zhiqiu")
        if read_src == "gjresearch":
            return BusinessQuery(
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
        return BusinessQuery(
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
            return BusinessQuery(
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
        return BusinessQuery(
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
        return BusinessQuery(
            capability="search_research",
            source="zhiqiu_wechat",
            allow_fallback=False,
            parameters=zq_w,
        )

    if name == "get_economic_series":
        if values.get("series") and values.get("start_date") and values.get("end_date"):
            return _economic_series_query(
                name, values["series"], values["start_date"], values["end_date"]
            )
        if values.get("source") and values.get("dataset"):
            ext_params: dict[str, Any] = {"dataset": values["dataset"]}
            raw_args = values.get("arguments_json")
            if raw_args is not None:
                ext_params["arguments_json"] = (
                    json.dumps(raw_args) if isinstance(raw_args, dict) else raw_args
                )
            return BusinessQuery(
                capability="external_data",
                source=values["source"],
                allow_fallback=False,
                parameters=ext_params,
            )
        params: dict[str, Any] = {"metric_ids": values["metricIdsStr"]}
        if start:
            params["start_date"] = start
        if end:
            params["end_date"] = end
        for key in ("freq", "magnitude", "currency"):
            if key in values:
                params[key] = values[key]
        return BusinessQuery(capability="factor_macro", source="auto", parameters=params)

    if name == "get_economic_calendar":
        scope = values.get("scope", "forexfactory")
        if scope == "official_schedule":
            return BusinessQuery(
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
            return BusinessQuery(
                capability="external_data",
                source="ext_official_schedule",
                allow_fallback=False,
                parameters={
                    "dataset": values.get("source_id") or "china_calendar",
                    "arguments_json": json.dumps(cal_args),
                },
            )
        if scope == "trading_economics":
            return BusinessQuery(
                capability="external_data",
                source="ext_trading_economics",
                allow_fallback=False,
                parameters={"dataset": "calendar"},
            )
        if not start or not end:
            raise ValueError("calendar_dates_required")
        if (date.fromisoformat(end) - date.fromisoformat(start)).days >= 31:
            raise ValueError("workload_too_large")
        return BusinessQuery(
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
            return BusinessQuery(
                capability="quant_factor_data",
                source="mysql",
                allow_fallback=False,
                parameters=gold_params,
            )
        gs_macro_params = {
            "dataset": "gs_macro",
            **{k: v for k, v in values.items() if v is not None},
        }
        return BusinessQuery(
            capability="quant_factor_data",
            source="gsdatabase",
            allow_fallback=False,
            parameters=gs_macro_params,
        )

    return None
