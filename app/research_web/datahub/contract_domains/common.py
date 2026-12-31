"""Shared primitives, constants, and routing helpers for DataHub domain task contracts."""

from __future__ import annotations

import json
import re
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from ..contracts import BusinessQuery
from ..providers import ProviderError, cn_stock_identity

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

_GLOBAL_INDEX_IDS: frozenset[str] = frozenset(
    {"SSE", "CSI300", "CHINEXT", "SP500", "NASDAQ", "DJI", "HSI", "HSCEI", "HSTECH"}
)
_EXTENDED_GLOBAL_INDEX_IDS: frozenset[str] = frozenset({"STAR_ALL", "HXC"})
_SINA_MACRO_QUOTE_IDS: frozenset[str] = frozenset({"FTSE_A50", "USDCNH", "COMEXGC", "DXY"})
_ALL_GLOBAL_QUOTE_IDS: frozenset[str] = (
    _GLOBAL_INDEX_IDS | _EXTENDED_GLOBAL_INDEX_IDS | _SINA_MACRO_QUOTE_IDS
)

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
_OVERSEAS_INDEX = re.compile(r"^[A-Z0-9][A-Z0-9._-]{0,30}\.(?:HI|GI)$")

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

_STOCK_SAMPLE_ROUTES: dict[str, tuple[str, str, set[str], set[str]]] = {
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
_STOCK_RESEARCH_DATASETS: dict[str, str] = {
    "financial_highlights": "stock-financial-highlights",
    "billboard": "stock-billboard",
    "free_float_holders": "stock-free-float-holders",
    "profile": "stock-company-profile",
    "operations": "stock-company-operations",
}

_GS_FACTOR_CATALOG_VIEWS: frozenset[str] = frozenset(
    {"factor_list", "fc_list", "factor_meta", "fund_factor_list"}
)
_GS_FACTOR_VALUE_VIEWS: frozenset[str] = frozenset(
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
_GS_PORTFOLIO_VIEWS: frozenset[str] = frozenset(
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
_GS_ROTATION_VIEWS: frozenset[str] = frozenset(
    {"style", "industry", "style_latest", "industry_citic_latest", "industry_etf_latest"}
)
_GOLD_TIMING_VIEW_MAP: dict[str, str] = {
    "gold_daily": "daily",
    "gold_events": "events",
    "gold_kline": "gold_kline",
}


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


def stock_identity(value: str, *, allow_bj: bool = False) -> None:
    try:
        if cn_stock_identity(value, allow_bj=allow_bj) != value:
            raise ValueError("invalid_asset")
    except ProviderError:
        raise ValueError("invalid_asset") from None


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


class TaskArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    request_id: str = Field(pattern=r"^[A-Za-z0-9_.:-]{1,64}$")


def _target_from(values: dict[str, Any]) -> str | None:
    target = values.get("windcode") or values.get("asset") or values.get("code")
    return str(target) if target is not None else None


def _indexes_list(raw: str | list[str] | None) -> list[str]:
    if raw is None:
        return []
    if isinstance(raw, str):
        return [item.strip() for item in raw.split(",") if item.strip()]
    return [str(item).strip() for item in raw if str(item).strip()]


def _stock_external_query(name: str, selected: str, values: dict[str, Any]) -> BusinessQuery:
    params: dict[str, str | int]

    def params_match(allowed: set[str], required: set[str]) -> None:
        if values.keys() - allowed or required - values.keys():
            raise ValueError("stock_tool_parameter_mismatch")

    def stock_code() -> tuple[str, str]:
        asset = str(values["asset"])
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
                day = str(values["date"])
                if date.fromisoformat(day).isoformat() != day:
                    raise ValueError("invalid_date_range")
                params = {"date": day.replace("-", "")}
            elif selected == "daily_billboard":
                day = str(values["date"])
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


def _prepare_market_activity_params(
    params: dict[str, Any],
    *,
    start: str | None,
    end: str | None,
    today: date | None = None,
) -> dict[str, Any]:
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
