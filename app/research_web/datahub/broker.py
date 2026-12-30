"""Provider selection and strict translation from stable business requests."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from zoneinfo import ZoneInfo

from core.observability import get_logger

from ..store import StoreError
from .adjustment_contract import validate_adjustment_parameters
from .catalog import build_catalog
from .contracts import CNSTOCK_SOURCE, BusinessQuery
from .providers import ProviderError, cn_stock_identity
from .providers_akshare import validate_supported_query
from .providers_baostock import validate_supported_query as validate_baostock_query
from .providers_tencent_stock import supports as overseas_daily
from .providers_wind import SNAPSHOT_INPUT_FIELDS
from .providers_wind import validate_supported_query as validate_wind_query
from .providers_wind_api import WindAPIQuery

log = get_logger(__name__)

# Declarative capability routing tables (Phase 1 baseline toward full capability matrix).
FINANCIAL_DATASET_FILTERS: dict[str, str] = {
    "income_statement": "income_statement",
    "profitability": "quarterly_profitability",
    "cash_flow": "quarterly_cash_flow_ratios",
}
RAW_DAILY_BAR_EQUIVALENT_SOURCES: frozenset[str] = frozenset(
    {"wind", "akshare", "baostock", "tushare", "ext_finance_mcp"}
)
DIRECT_CAPABILITY_ROUTES: dict[str, frozenset[str]] = {
    "tinysoft": frozenset(
        {
            "search_assets",
            "trading_calendar",
            "market_bars",
            "market_snapshot",
            "market_intraday",
            "index_data",
            "factor_macro",
            "financials",
            "market_activity",
        }
    ),
    "bea_archive": frozenset({"factor_macro"}),
    "baostock": frozenset({"search_assets", "trading_calendar", "market_bars", "financials"}),
    "akshare": frozenset(
        {
            "factor_macro",
            "search_assets",
            "trading_calendar",
            "market_bars",
            "market_snapshot",
            "financials",
            "market_activity",
        }
    ),
    "wind": frozenset(
        {
            "market_bars",
            "market_snapshot",
            "index_data",
            "financials",
            "market_activity",
        }
    ),
    "ext_finance_mcp": frozenset({"market_bars", "risk_metrics", "bond_data"}),
    "ext_gjresearch": frozenset(
        {
            "search_assets",
            "market_snapshot",
            "company_profile",
            "market_bars",
            "index_data",
            "financials",
            "bond_data",
            "derivatives_data",
            "search_news",
            "search_research",
            "factor_macro",
        }
    ),
    "ext_sec_edgar": frozenset({"financials", "search_announcements"}),
    "ext_earnings_transcripts": frozenset({"search_research"}),
    "ext_fed_text": frozenset({"search_news", "factor_macro"}),
    "ext_global_commodity": frozenset({"derivatives_data"}),
    "ext_tech_industry": frozenset({"industry_alt_data"}),
    "ext_polymarket": frozenset({"industry_alt_data"}),
    "ext_ici_fund_flows": frozenset({"industry_alt_data"}),
    "ext_trading_economics": frozenset({"factor_macro"}),
    "ext_sw_crowding": frozenset({"index_data"}),
    "ext_rss_feeds": frozenset({"search_news"}),
    "eastmoney_market": frozenset(
        {"search_assets", "trading_calendar", "market_snapshot", "index_data"}
    ),
    "global_indices": frozenset({"index_data", "market_bars"}),
    "eastmoney_fund": frozenset({"fund_data"}),
    "cls": frozenset({"search_news"}),
    CNSTOCK_SOURCE: frozenset({"search_news"}),
    "zhiqiu_reports": frozenset({"search_research", "search_announcements"}),
    "zhiqiu_transcript": frozenset({"search_research"}),
    "zhiqiu_wechat": frozenset({"search_research", "search_news"}),
    "ext_eastmoney": frozenset({"company_profile"}),
    "mysql": frozenset({"database_schema", "table_query", "quant_factor_data", "derivatives_data"}),
    "gsdatabase": frozenset({"quant_factor_data"}),
    "tushare": frozenset({"search_assets", "trading_calendar", "market_bars", "financials"}),
    "tavily": frozenset({"search_web"}),
    "bocha": frozenset({"search_web"}),
}
_EASTMONEY_FUND_DATASETS = {
    "nav": "nav",
    "profile": "profile",
    "distributions": "distributions",
    "holdings": "holdings",
    "fund_nav": "nav",
    "fund_profile": "profile",
    "fund_distributions": "distributions",
    "fund_holdings": "holdings",
}


@dataclass(frozen=True)
class Resolution:
    provider_id: str
    query: BusinessQuery | WindAPIQuery
    attempted_sources: list[dict]


def resolve_report_weekly(
    query,
    *,
    probes=None,
    connection_statuses=None,
    environ=None,
    report_contract_selected: bool = False,
    report_data_source: str = "wind_client_api",
) -> Resolution:
    """Authorize the private Client API path without broadening public Wind tools.

    A validated published report policy may select its private API independently
    of the ordinary Wind preference. Callers without that trusted context still
    require an explicit global Client API choice. Public bindings never change.
    """
    if not isinstance(query, WindAPIQuery):
        raise StoreError("周报取数合同无效", "weekly_query_invalid", 400)
    if report_data_source not in {"wind_client_api", "wind_excel"} or (
        report_data_source == "wind_excel" and report_contract_selected is not True
    ):
        raise StoreError("Excel 周报必须由受信生产合同选择", "weekly_source_invalid", 409)
    statuses = connection_statuses or {}
    source = next(
        item
        for item in build_catalog(probes=probes, connection_statuses=statuses, environ=environ)[
            "sources"
        ]
        if item["id"] == "wind"
    )
    readiness = source["readiness"]
    if not readiness["allowed"] or not readiness["configured"]:
        raise StoreError("Wind 周报来源未配置或未获允许", "weekly_source_unavailable", 503)
    if (
        statuses.get("wind", {}).get("preferred_adapter") != "client_api"
        and report_contract_selected is not True
    ):
        raise StoreError("周报 API 需显式选择 Client API", "weekly_client_api_not_selected", 409)
    if not statuses.get("wind", {}).get("credential_store_available", True) or (
        readiness["health"] == "unavailable" and report_contract_selected is not True
    ):
        raise StoreError("Wind 周报来源状态不可用", "weekly_source_unavailable", 503)
    # A probe of the ordinary Excel adapter is not a Client API health check.
    # The private path still verifies SDK connection and every vendor response.
    return Resolution(
        "wind",
        query,
        [
            {
                "source": "wind",
                "adapter": "excel" if report_data_source == "wind_excel" else "client_api",
                "status": "selected",
                "reason": "published_report_contract" if report_contract_selected is True else None,
            }
        ],
    )


def _integer(value, name, default, minimum=1, maximum=100):
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, int) or not minimum <= value <= maximum:
        raise StoreError(f"{name} 参数非法")
    return value


def _wind_snapshot_query(query: BusinessQuery) -> BusinessQuery:
    """Translate public price fields without confusing amount with turnover rate."""
    parameters = query.parameters
    fields = parameters.get("fields", [])
    if not isinstance(fields, list) or any(not isinstance(field, str) for field in fields):
        raise StoreError("行情字段非法", "data_not_equivalent", 400)
    native = query.source == "wind" or bool({"code", "trade_date", "close"}.intersection(fields))
    if not native and "turnover" in fields:
        raise StoreError("Wind快照不提供所需成交额", "data_not_equivalent", 400)
    aliases = {"price": "close", "turnover_rate_pct": "turnover"}
    translated = [aliases.get(field, field) for field in fields]
    if any(field not in SNAPSHOT_INPUT_FIELDS for field in translated):
        raise StoreError("Wind快照不支持所需字段", "data_not_equivalent", 400)
    translated_parameters = dict(parameters)
    if "fields" in parameters:
        translated_parameters["fields"] = translated
    return query.model_copy(update={"source": "wind", "parameters": translated_parameters})


def _wind_financial_query(query: BusinessQuery) -> BusinessQuery:
    """Translate equivalent indicator naming without reducing requested periods."""
    parameters = query.parameters
    statements = parameters.get("statements", ["metrics"])
    periods = parameters.get("periods", [])
    valid = (
        statements in (["indicators"], ["metrics"])
        and isinstance(periods, list)
        and len(periods) <= 1
    )
    if valid and periods:
        try:
            valid = (
                isinstance(periods[0], str)
                and date.fromisoformat(periods[0]).isoformat() == periods[0]
            )
        except (ValueError, TypeError):
            valid = False
    if not valid:
        log.warning("datahub_wind_financial_semantics_rejected")
        raise StoreError(
            "Wind 当前仅支持最新一期或明确指定的单期财务指标", "data_not_equivalent", 400
        )
    return query.model_copy(
        update={
            "source": "wind",
            "parameters": {
                **parameters,
                "statements": ["metrics"],
                "periods": list(periods),
            },
        }
    )


def resolve(
    query: BusinessQuery,
    *,
    probes=None,
    environ=None,
    mysql_status=None,
    connection_statuses=None,
    excluded_sources: frozenset[str] = frozenset(),
    storage_read: bool = False,
    defer_workload_limit: bool = False,
) -> Resolution:
    catalog = build_catalog(
        probes=probes,
        environ=environ,
        mysql_status=mysql_status,
        connection_statuses=connection_statuses,
    )
    bindings = [
        binding for binding in catalog["bindings"] if binding["capability_id"] == query.capability
    ]
    if query.capability == "trading_calendar" and query.parameters.get("market") in {"HK", "US"}:
        raise StoreError(
            "港美交易所日历尚未核验，不能套用境内交易日", "overseas_calendar_unverified", 422
        )
    asset = query.parameters.get("asset")
    hk_financials = (
        query.capability == "financials" and isinstance(asset, str) and asset.endswith(".HK")
    )
    if hk_financials:
        bindings = [b for b in bindings if b["source_id"] == "ext_gjresearch"]
    elif query.capability == "financials":
        statements = query.parameters.get("statements")
        if isinstance(statements, list) and len(statements) == 1:
            required_dataset = FINANCIAL_DATASET_FILTERS.get(statements[0])
            if required_dataset is not None:
                # A generic financial-summary binding is not this source-qualified
                # statement contract; never substitute a lookalike summary on failure.
                bindings = [
                    binding for binding in bindings if required_dataset in binding["datasets"]
                ]
    if query.capability == "market_activity" and query.parameters.get("dataset"):
        bindings = [
            binding
            for binding in bindings
            if query.parameters["dataset"] in binding["datasets"]
            or (
                query.source == "akshare"
                and binding["source_id"] == "akshare"
                and not query.allow_fallback
            )
        ]
    if query.capability in {"search_research", "search_news", "search_announcements"}:
        req_dataset = query.parameters.get("dataset")
        if isinstance(req_dataset, str) and req_dataset.strip():
            matched = [b for b in bindings if req_dataset.strip().lower() in b["datasets"]]
            if matched:
                bindings = matched
    binding_by_source = {binding["source_id"]: binding for binding in bindings}
    sources = {source["id"]: source for source in catalog["sources"]}
    if query.capability == "external_data":
        selected = "ext_registry" if query.source == "auto" else query.source
        if selected not in binding_by_source:
            raise StoreError("指定来源不属于外部数据源目录")
        readiness = sources[selected]["readiness"]
        if (
            (
                selected == "ext_finance_mcp"
                or (
                    selected == "ext_alphadesk"
                    and query.parameters.get("dataset") != "skill_library"
                )
                or (
                    selected == "ext_gjresearch"
                    and query.parameters.get("dataset") == "index_constituents"
                )
            )
            and not storage_read
            and (
                not readiness["configured"]
                or not readiness["allowed"]
                or not readiness["dependency_ready"]
            )
        ):
            log.warning("datahub_external_source_unavailable", source=selected)
            raise StoreError(
                "当前没有完成 DataHub 适配且满足配置的数据来源",
                "data_capability_unavailable",
                503,
            )
        return Resolution(
            selected,
            query.model_copy(update={"source": selected}),
            [{"source": selected, "status": "selected", "reason": None}],
        )
    if query.source != "auto":
        if query.source not in sources:
            raise StoreError("指定来源不在静态目录白名单")
        if not any(binding["source_id"] == query.source for binding in bindings):
            raise StoreError("指定来源不支持该数据能力")
        ordered = [query.source]
        if query.allow_fallback:
            ordered.extend(
                binding["source_id"] for binding in bindings if binding["source_id"] != query.source
            )
    else:
        ordered = [
            binding["source_id"] for binding in sorted(bindings, key=lambda row: row["priority"])
        ]
        # Wind's market-activity path validates the dataset first, but an
        # unprobed Excel session still costs a full launch. For that capability
        # only, unprobed Wind goes behind sources that are already ready; other
        # capabilities keep their reviewed priority (their own workload checks
        # are cheaper and are asserted separately).
        if (
            query.capability == "market_activity"
            and "wind" in ordered
            and (probes or {}).get("wind", {}).get("health") not in {"healthy", "degraded"}
        ):
            ordered = [sid for sid in ordered if sid != "wind"] + ["wind"]

    if query.capability == "search_news":
        ordered = (
            [query.source]
            if query.source == CNSTOCK_SOURCE
            else [sid for sid in ordered if sid != CNSTOCK_SOURCE]
        )
    overseas = query.capability == "market_bars" and overseas_daily(query.parameters)
    if overseas and query.source == "auto":
        ordered = [sid for sid in ("ext_gjresearch", "global_indices") if sid in ordered]
    elif overseas:
        ordered = [query.source]
    if (
        query.capability == "market_bars"
        and query.parameters.get("asset_type") == "bond"
        and query.source == "auto"
        and "ext_gjresearch" in ordered
    ):
        ordered = ["ext_gjresearch", *(sid for sid in ordered if sid != "ext_gjresearch")]
    if (
        query.capability in {"company_profile", "search_assets", "market_snapshot", "index_data"}
        and query.source != "ext_gjresearch"
    ):
        ordered = [sid for sid in ordered if sid != "ext_gjresearch"]
    attempts = []
    selected = None
    unsupported_code: str | None = None
    unsupported_source: str | None = None
    for source_id in ordered:
        readiness = sources[source_id]["readiness"]
        reason = None
        if source_id in excluded_sources:
            reason = "runtime_source_exhausted"
        elif not binding_by_source[source_id]["implemented"]:
            reason = "capability_not_integrated"
        elif not readiness["integration_completed"]:
            reason = "not_integrated"
        elif not readiness["configured"]:
            reason = "blocked_config"
        elif not storage_read and not readiness["dependency_ready"]:
            reason = "blocked_dependency"
        elif not readiness["allowed"]:
            reason = "disabled"
        elif not storage_read and readiness["health"] == "unavailable":
            reason = "probe_unavailable"
        if (
            reason is None
            and query.required_semantics is not None
            and source_id not in RAW_DAILY_BAR_EQUIVALENT_SOURCES
        ):
            reason = "price_units_unverified"
            log.info(
                "datahub_required_semantics_skipped",
                source=source_id,
                contract=query.required_semantics,
            )
        if reason is None and source_id == "tinysoft" and query.capability == "market_snapshot":
            assets = query.parameters.get("assets")
            if not isinstance(assets, list) or len(assets) != 1:
                reason = "single_asset_required"
        if (
            reason is None
            and source_id == "tinysoft"
            and query.capability == "market_bars"
            and query.parameters.get("asset_type") == "index"
            and query.source == "auto"
        ):
            # CN index daily bars are verified via akshare (`index_daily`);
            # tinysoft `get_market_data` only carries stock `daily_quotes`.
            reason = "data_not_equivalent"
        if reason is None and excluded_sources and not storage_read:
            # Matching qfq/hfq names do not prove matching factor anchors. Until
            # a canonical merge proof exists, runtime failover is raw daily stock
            # data only; historical adjusted blocks use the warehouse contract.
            reviewed_raw_bars = (
                (
                    source_id in RAW_DAILY_BAR_EQUIVALENT_SOURCES
                    or (overseas and source_id in {"global_indices", "ext_gjresearch"})
                )
                and query.capability == "market_bars"
                and query.parameters.get("asset_type") == "stock"
                and query.parameters.get("adjustment") == "none"
                and query.parameters.get("frequency") in {"1d", "daily", "day"}
            )
            reviewed_cn_index_bars = (
                source_id in {"akshare", "tinysoft"}
                and query.capability == "market_bars"
                and query.parameters.get("asset_type") == "index"
                and query.parameters.get("adjustment", "none") == "none"
                and query.parameters.get("frequency") in {"1d", "daily", "day"}
            )
            reviewed_bond_bars = (
                query.capability == "market_bars"
                and query.parameters.get("asset_type") == "bond"
                and query.parameters.get("adjustment") == "none"
                and query.parameters.get("frequency") in {"1d", "daily", "day"}
                and source_id in {"ext_gjresearch", "tinysoft"}
            )
            from .providers_public_phase2 import resolve_global_commodity

            gold_resolved = resolve_global_commodity(query.parameters.get("asset"))
            reviewed_gold_spot = (
                query.capability == "derivatives_data"
                and query.parameters.get("dataset") == "commodity_spot"
                and gold_resolved is not None
                and gold_resolved[0] == "XAUUSD"
                and source_id in {"ext_global_commodity", "mysql"}
            )
            if not (
                reviewed_raw_bars
                or reviewed_cn_index_bars
                or reviewed_bond_bars
                or reviewed_gold_spot
            ):
                reason = "data_not_equivalent"
        if reason is None and source_id == "ext_finance_mcp" and query.capability == "market_bars":
            from .providers_finance_market import validate_supported_query as validate_finance_query

            try:
                validate_finance_query(query)
            except ProviderError as exc:
                reason = unsupported_code = str(exc)
                unsupported_source = source_id
                log.info("datahub_finance_market_rejected", code=reason)
        if reason is None and source_id == "wind" and query.capability == "market_snapshot":
            try:
                validate_wind_query(_wind_snapshot_query(query), storage_read=storage_read)
            except (ProviderError, StoreError):
                reason = unsupported_code = "data_not_equivalent"
                unsupported_source = source_id
        if reason is None and source_id in {"akshare", "baostock"}:
            try:
                if source_id == "baostock":
                    validate_baostock_query(query, storage_read=storage_read)
                else:
                    validate_supported_query(query, storage_read=storage_read)
            except ProviderError as exc:
                reason = str(exc)
                if unsupported_code is None or reason != "data_not_equivalent":
                    unsupported_code = reason
                    unsupported_source = source_id
                log.warning("datahub_query_semantics_rejected", source=source_id, reason=reason)
        if reason is None and source_id == "bea_archive":
            from .providers_bea_archive import validate_supported_query as validate_bea_query

            try:
                validate_bea_query(query, storage_read=storage_read)
            except ProviderError as exc:
                reason = str(exc)
                if query.source == "bea_archive":
                    unsupported_code, unsupported_source = reason, source_id
                log.info("datahub_bea_query_rejected", reason=reason)
        if reason is None and source_id == "openbb":
            from .providers_openbb import validate as validate_openbb_query

            try:
                validate_openbb_query(query)
            except ProviderError as exc:
                reason = str(exc)
                if query.source == "openbb":
                    unsupported_code, unsupported_source = reason, source_id
                log.info("datahub_openbb_query_rejected", reason=reason)
        if (
            reason is None
            and source_id == "wind"
            and query.capability
            in {
                "market_bars",
                "market_snapshot",
            }
        ):
            try:
                assets = (
                    [query.parameters.get("asset")]
                    if query.capability == "market_bars"
                    else query.parameters.get("assets")
                )
                if not isinstance(assets, list) or not assets:
                    raise ProviderError("data_not_equivalent")
                for asset in assets:
                    cn_stock_identity(asset)
            except ProviderError:
                reason = unsupported_code = "data_not_equivalent"
                unsupported_source = source_id
                log.warning("datahub_wind_stock_identity_rejected")
        if (
            reason is None
            and source_id == "wind"
            and query.capability == "market_bars"
            and (
                storage_read
                or defer_workload_limit
                or query.parameters.get("asset_type", "stock") == "stock"
            )
        ):
            try:
                validate_wind_query(
                    query, storage_read=storage_read, defer_workload_limit=defer_workload_limit
                )
            except ProviderError as exc:
                reason = unsupported_code = str(exc)
                unsupported_source = source_id
                log.warning("datahub_query_semantics_rejected", source=source_id, reason=reason)
        if reason is None and source_id == "tinysoft" and query.capability == "factor_macro":
            try:
                validate_adjustment_parameters(query.parameters)
            except ValueError as exc:
                reason = str(exc)
                unsupported_code = reason
                unsupported_source = source_id
                log.warning("datahub_tinysoft_factor_semantics_rejected", reason=reason)
        if reason is None and source_id == "tushare":
            from .providers_tushare import validate_supported_query as validate_tushare_query

            try:
                validate_tushare_query(query)
            except ProviderError as exc:
                reason = str(exc)
                if query.source == "tushare" or unsupported_code is None:
                    unsupported_code = reason
                    unsupported_source = source_id
                log.info("datahub_tushare_query_rejected", reason=reason)
        if reason is None and source_id in {"tavily", "bocha"}:
            from .providers_web_search import validate_supported_query as validate_web_search_query

            try:
                validate_web_search_query(query)
            except ProviderError as exc:
                reason = str(exc)
                if query.source == source_id or unsupported_code is None:
                    unsupported_code = reason
                    unsupported_source = source_id
                log.info("datahub_web_search_query_rejected", source=source_id, reason=reason)
        if (
            reason is None
            and query.parameters.get("question") is not None
            and source_id
            in {"eastmoney_market", "akshare", "baostock", "tushare", "global_indices"}
        ):
            reason = "data_not_equivalent"
        if reason is None and query.capability == "index_data":
            index_set = query.parameters.get("index_set")
            dataset = query.parameters.get("dataset")
            if (
                (index_set in {"global-v1", "global-extended-v1"} and source_id != "global_indices")
                or (index_set in {"core-v1", "terminal-v2"} and source_id != "eastmoney_market")
                or (
                    dataset
                    in {"price_indicators", "basicinfo", "technicals", "boards", "flows", "members"}
                    and source_id not in {"eastmoney_market", "wind"}
                    and not (source_id == "ext_gjresearch" and dataset == "basicinfo")
                )
                or (
                    source_id == "eastmoney_market"
                    and dataset == "basicinfo"
                    and not query.parameters.get("kind")
                )
                or (
                    source_id == "global_indices"
                    and index_set not in {"global-v1", "global-extended-v1"}
                )
            ):
                reason = "data_not_equivalent"
        if (
            reason is None
            and query.capability == "market_bars"
            and source_id == "global_indices"
            and query.parameters.get("asset_type") != "index"
            and not overseas
        ):
            reason = "data_not_equivalent"
        if (
            reason is None
            and query.capability == "search_assets"
            and (
                query.parameters.get("exchange")
                or query.parameters.get("board")
                or query.parameters.get("question")
            )
            and (source_id != "eastmoney_market" or query.parameters.get("question") is not None)
        ):
            reason = "data_not_equivalent"
        if (
            reason is None
            and query.capability == "market_snapshot"
            and (
                query.parameters.get("exchange")
                or query.parameters.get("board")
                or query.parameters.get("page") is not None
                or not query.parameters.get("assets")
            )
            and source_id != "eastmoney_market"
        ):
            reason = "data_not_equivalent"
        if reason is None and query.capability == "fund_data" and source_id == "eastmoney_fund":
            dataset = query.parameters.get("dataset")
            code = query.parameters.get("code")
            if (
                query.parameters.get("question")
                or dataset not in _EASTMONEY_FUND_DATASETS
                or not isinstance(code, str)
                or not code.isdigit()
                or len(code) != 6
            ):
                reason = "data_not_equivalent"
        if (
            reason is None
            and query.capability == "company_profile"
            and source_id == "ext_eastmoney"
        ):
            dataset = query.parameters.get("dataset")
            if query.parameters.get("question") or dataset not in {
                None,
                "profile",
                "operations",
                "stock-company-profile",
                "stock-company-operations",
            }:
                reason = "data_not_equivalent"
        if (
            reason is None
            and query.capability == "financials"
            and source_id == "ext_sec_edgar"
            and query.source == "auto"
        ):
            statements = query.parameters.get("statements") or []
            if not (
                isinstance(statements, list)
                and statements
                and all(s in {"submissions", "companyfacts"} for s in statements)
            ):
                # SEC EDGAR only serves US XBRL/submissions; never hijack CN/HK `indicators` etc.
                reason = "data_not_equivalent"
        attempts.append(
            {
                "source": source_id,
                "status": "selected" if reason is None else "skipped",
                "reason": reason,
            }
        )
        if reason is None:
            selected = source_id
            break
        if query.source != "auto" and not query.allow_fallback:
            break
    if selected is None:
        has_unconfigured = any(
            attempt["reason"]
            in {"blocked_config", "blocked_dependency", "disabled", "probe_unavailable"}
            for attempt in attempts
        )
        if unsupported_code is not None and not (
            query.source == "auto"
            and unsupported_code == "data_not_equivalent"
            and has_unconfigured
        ):
            message = (
                "BEA 发布档案请求口径不受支持"
                if unsupported_source == "bea_archive"
                else (
                    "天软因子请求口径不受支持"
                    if query.capability == "factor_macro" and unsupported_source == "tinysoft"
                    else (
                        "OpenBB 请求口径不受支持"
                        if unsupported_source == "openbb"
                        else f"{ {'wind': 'Wind', 'baostock': 'BaoStock', 'tushare': 'Tushare', 'tavily': 'Tavily', 'bocha': '博查搜索', 'ext_finance_mcp': '华安金融数据MCP', 'akshare': 'AKShare'}.get(unsupported_source or source_id, 'AKShare')} 请求口径不受支持"
                    )
                )
            )
            raise StoreError(message, unsupported_code, 400)
        has_bridge_offline = any(
            sources[source_id]["readiness"].get("failure_code") == "local_data_bridge_offline"
            for source_id in ordered
        )
        all_bridge_offline = has_bridge_offline and all(
            sources[source_id]["readiness"].get("failure_code") == "local_data_bridge_offline"
            or not binding_by_source[source_id]["implemented"]
            or sources[source_id]["readiness"].get("integration_state") == "disabled"
            for source_id in ordered
        )
        if all_bridge_offline:
            log.info("datahub_local_bridge_offline", capability=query.capability)
            raise StoreError(
                "尚未连接本机数据源，请前往「账号与设备」下载并运行启动包。",
                "local_data_bridge_offline",
                503,
            )
        code = (
            "data_capability_unavailable"
            if any(binding_by_source[source_id]["implemented"] for source_id in ordered)
            else "data_capability_not_integrated"
        )
        log.warning("datahub_source_selection_unavailable", capability=query.capability, code=code)
        raise StoreError("当前没有完成 DataHub 适配且满足配置的数据来源", code, 503)

    parameters = query.parameters
    if query.capability == "fund_data" and selected == "eastmoney_fund":
        dataset = parameters.get("dataset")
        if dataset not in _EASTMONEY_FUND_DATASETS:
            raise StoreError("基金数据 dataset 必须是 nav/profile/distributions/holdings")
        code = parameters.get("code")
        if not isinstance(code, str) or len(code) != 6 or not code.isdigit():
            raise StoreError("基金代码必须是6位数字")
        limit = _integer(parameters.get("limit"), "limit", 30)
        start_date = parameters.get("start_date")
        end_date = parameters.get("end_date")
        if bool(start_date) != bool(end_date):
            raise StoreError("起止日期必须成对")
        if start_date and end_date:
            try:
                start_d, end_d = date.fromisoformat(start_date), date.fromisoformat(end_date)
            except (TypeError, ValueError) as exc:
                raise StoreError("日期范围非法") from exc
            if (
                _EASTMONEY_FUND_DATASETS[dataset] != "nav"
                or start_d > end_d
                or end_d > datetime.now(ZoneInfo("Asia/Shanghai")).date()
            ):
                raise StoreError("日期范围非法或包含未来")
            if (end_d.year - start_d.year, end_d.month, end_d.day) > (
                10,
                start_d.month,
                start_d.day,
            ):
                raise StoreError("日期范围最多十年")
        year = parameters.get("year")
        if year is not None and (
            isinstance(year, bool)
            or not isinstance(year, int)
            or _EASTMONEY_FUND_DATASETS[dataset] != "holdings"
            or not 1990 <= year <= datetime.now(ZoneInfo("Asia/Shanghai")).year
        ):
            raise StoreError("持仓年份非法")
        resolved_query = query.model_copy(
            update={
                "source": "eastmoney_fund",
                "parameters": {
                    **parameters,
                    "dataset": _EASTMONEY_FUND_DATASETS[dataset],
                    "limit": limit,
                },
            }
        )
    elif query.capability == "search_news" and selected == "cls":
        limit = _integer(parameters.get("limit") or parameters.get("top_k"), "limit", 30)
        resolved_query = query.model_copy(
            update={"source": "cls", "parameters": {**parameters, "limit": limit}}
        )
    elif selected == "wind" and query.capability in DIRECT_CAPABILITY_ROUTES["wind"]:
        resolved_query = (
            _wind_financial_query(query)
            if query.capability == "financials"
            else (
                _wind_snapshot_query(query)
                if query.capability == "market_snapshot"
                else query.model_copy(update={"source": "wind"})
            )
        )
    elif query.capability in DIRECT_CAPABILITY_ROUTES.get(selected, frozenset()):
        resolved_query = query.model_copy(update={"source": selected})
    else:
        raise StoreError("所选来源已登记但尚未实现按需查询适配")
    return Resolution(selected, resolved_query, attempts)
