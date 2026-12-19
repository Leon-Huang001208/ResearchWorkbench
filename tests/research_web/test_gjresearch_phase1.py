"""Focused Phase 1 tests for ext_gjresearch, derivatives_data domain, hybrid discovery, and large-result offload."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from unittest.mock import Mock, patch

import pytest

from app.research_web.datahub import providers_gjresearch as gj
from app.research_web.datahub import summarize_large_result
from app.research_web.datahub.catalog import build_catalog
from app.research_web.datahub.connections import (
    SINGLE_SECRET_FIELDS,
    SUPPORTED_CONFIGURATION_SOURCES,
)
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.domains import DOMAINS, domain, domain_of
from app.research_web.datahub.external_sources import EXTERNAL_SOURCES, SECRET_SOURCES
from app.research_web.datahub.providers import ProviderError
from app.research_web.datahub.providers_gjresearch import (
    SOURCE,
    extract_mcp_payload,
    fetch,
    normalize_cn_code,
    normalize_hk_code,
)
from app.research_web.datahub.task_contracts import (
    CORE_EXPOSED_TOOLS,
    TASKS,
    browse_business_domains,
    business_query,
    describe_business_tool,
)
from app.research_web.mcp_facade.tools import CONFIGURED_TOOL_ARGUMENTS, TOOL_ARGUMENTS


def test_ext_gjresearch_registered_across_catalog_and_connections() -> None:
    assert SOURCE in EXTERNAL_SOURCES
    assert SOURCE in SECRET_SOURCES
    assert SOURCE in SUPPORTED_CONFIGURATION_SOURCES
    assert SINGLE_SECRET_FIELDS[SOURCE] == ("api_key", "api_key")

    catalog = build_catalog(environ={}, connection_statuses={})
    source_ids = {item["id"] for item in catalog["sources"]}
    assert SOURCE in source_ids
    capability_ids = {item["id"] for item in catalog["capabilities"]}
    assert "derivatives_data" in capability_ids


def test_code_normalization_and_payload_errors() -> None:
    assert normalize_hk_code("00700.HK") == "hk0700"
    assert normalize_hk_code("700.HK") == "hk0700"
    assert normalize_hk_code("hk09988") == "hk9988"
    assert normalize_cn_code("600519") == "600519.SH"
    assert normalize_cn_code("sz000001") == "000001.SZ"

    with pytest.raises(ProviderError, match="gjresearch_hk_code_invalid"):
        normalize_hk_code("INVALID")

    with pytest.raises(ProviderError, match="gjresearch_data_access_denied"):
        extract_mcp_payload(
            {"structuredContent": {"ok": False, "error": {"code": "DATA_ACCESS_DENIED"}}}
        )


def test_gjresearch_pit_and_backtest_fail_closed() -> None:
    query = BusinessQuery(
        capability="bond_data",
        source=SOURCE,
        purpose="backtest",
        as_of="2026-11-30T15:00:00+08:00",
        parameters={"dataset": "bond_market_data", "code": "019666.SH"},
    )
    result = asyncio.run(fetch(query, connections=None))
    assert result.status == "failed"
    assert "gjresearch_historical_semantics_unverified" in result.limitations


def test_eighth_domain_and_read_research_report_contracts() -> None:
    assert len(DOMAINS) >= 8
    deriv = domain("derivatives_data")
    assert {
        "get_futures_kline",
        "get_futures_positions",
        "get_option_chain",
        "get_commodity_spot",
        "get_commodity_fundamentals",
    } == set(deriv.tools)
    assert domain_of("read_research_report") == "financial_docs"
    for tool_name in (*deriv.tools, "read_research_report"):
        assert tool_name in TASKS
        assert tool_name in TOOL_ARGUMENTS

    _, report_query = business_query(
        "read_research_report",
        {
            "request_id": "req-report-1",
            "source": "gjresearch",
            "report_id": "849310980222",
            "report_source": "domestic",
        },
    )
    assert report_query.source == SOURCE
    assert report_query.capability == "search_research"
    assert report_query.parameters["dataset"] == "report_read"

    _, fut_query = business_query(
        "get_futures_kline",
        {
            "request_id": "req-fut-1",
            "asset": "IF2612",
            "start_date": "2026-11-01",
            "end_date": "2026-11-30",
        },
    )
    assert fut_query.source == SOURCE
    assert fut_query.capability == "derivatives_data"
    assert fut_query.parameters["dataset"] == "futures_kline"

    _, hk_kline = business_query(
        "get_stock_kline",
        {
            "request_id": "req-hk-1",
            "price_source": SOURCE,
            "asset": "00700.HK",
            "start_date": "2026-11-01",
            "end_date": "2026-11-30",
        },
    )
    assert hk_kline.source == SOURCE
    assert hk_kline.capability == "market_bars"
    assert hk_kline.parameters["asset"] == "00700.HK"

    _, hk_fin = business_query(
        "get_stock_financials",
        {
            "request_id": "req-hk-fin-1",
            "asset": "00700.HK",
            "dataset": "income_statement",
        },
    )
    assert hk_fin.source == SOURCE
    assert hk_fin.capability == "financials"


def test_hybrid_discovery_and_large_result_offload() -> None:
    assert "rwb_datahub_browse_domains" in CONFIGURED_TOOL_ARGUMENTS
    assert "rwb_datahub_describe_tool" in CONFIGURED_TOOL_ARGUMENTS
    assert "rwb_datahub_execute_tool" in CONFIGURED_TOOL_ARGUMENTS

    browsed = browse_business_domains()
    assert browsed["total_domains"] >= 8
    assert browsed["core_exposed_count"] == len(CORE_EXPOSED_TOOLS)
    assert any(item["id"] == "derivatives_data" for item in browsed["domains"])

    described = describe_business_tool("get_option_chain")
    assert described["domain_id"] == "derivatives_data"
    assert described["input_schema"]["additionalProperties"] is False

    small = summarize_large_result([{"a": 1}, {"a": 2}])
    assert small["truncated_for_context"] is False
    assert len(small["rows"]) == 2

    large_rows = [{"code": f"000{i:03d}.SZ", "close": float(i)} for i in range(250)]
    large = summarize_large_result(large_rows, snapshot_path="/tmp/rows.json")
    assert large["truncated_for_context"] is True
    assert large["total_rows"] == 250
    assert large["snapshot_path"] == "/tmp/rows.json"
    assert len(large["sample_rows"]) == 3


def test_guard_mjs_includes_missing_datahub_tools() -> None:
    guard_path = Path("app/research_web/runtime/guard.mjs")
    text = guard_path.read_text(encoding="utf-8")
    for expected in (
        "...DATAHUB_TOOLS",
        "'rwb_datahub_browse_domains'",
        "'rwb_datahub_describe_tool'",
        "'rwb_datahub_execute_tool'",
    ):
        assert expected in text
    manifest = json.loads(
        Path("app/research_web/runtime/datahub-tools-schema.json").read_text(encoding="utf-8")
    )
    for tool_name in (
        "get_bond_basicinfo",
        "get_stock_risk_metrics",
        "get_stock_quote",
        "get_stock_profile",
        "search_assets",
    ):
        assert tool_name in manifest["tools"]


# Offline checks for the standard stock capabilities over GJ data.query.
HK = {
    "STOCK_CODE": "hk0700",
    "COMP_CODE": "company",
    "SYMBOL_NAME": "腾讯控股",
    "STATUS": "101001000",
    "SECURITYTYPE": "ORD",
    "ISTEMPORARYSYMBOL": "0",
}
US = {
    "SecuCode": "BABA",
    "InnerCode": "123",
    "CompanyCode": "987",
    "ListedState": "1",
    "SecuCategory": "75",
    "SecuMarket": 78,
    "DelistingDate": "0000-00-00",
    "EngName": "Alibaba",
}
DATES = {"start_date": "2026-12-10", "end_date": "2026-12-16"}


def _query(cap, asset, pages, **params):
    if cap != "market_snapshot":
        params["index" if cap == "index_data" else "asset"] = asset
    query = BusinessQuery(capability=cap, source=gj.SOURCE, parameters=params)
    calls = []
    connections = Mock()
    connections.read_source_secret.return_value = "fixture"

    async def upstream(_token, tool, arguments, *, transport):
        assert tool == "capability_execute"
        assert arguments["capability_id"] == "data.query"
        args = arguments["arguments"]
        assert args["query_type"] == "table" and "action" not in args
        assert args["fields"] and "*" not in args["fields"]
        assert len(args["fields"]) == len(set(args["fields"]))
        page = pages[len(calls)]
        calls.append(args)
        body = {"data": page} if isinstance(page, list) else page
        return {"structuredContent": {"result": body}}, b"{}"

    with patch.object(gj, "_call_mcp", upstream):
        result = asyncio.run(gj.fetch(query, connections=connections))
    return result, calls


def test_hk_bars_read_all_pages_sort_and_scale():
    bar = {
        "STOCK_CODE": "hk0700",
        "TRADE_DATE": "20261216",
        "CLOSE": "342.4",
        "AMOUNT": "1.2",
        "CURRENCY_CODE": "HKD",
        "VOLUME": "13",
    }
    first = {
        "data": [bar],
        "meta": {"total_rows": 2, "has_more": True},
        "execution": {"complete": False, "stop_reason": "batch_limit", "continuation": "next"},
    }
    result, calls = _query(
        "market_bars", "00700.HK", [first, [{**bar, "TRADE_DATE": "20261210"}]], **DATES
    )
    assert result.status == "snapshot" and result.pagination_complete
    assert result.limitations == ["historical_pit_not_verified", "provider_native_fields"]
    assert result.pages_fetched == 2 and result.raw_bytes == 4
    assert calls[0]["table"] == "hk_eq_daily_price"
    assert calls[0]["filters"] == [
        {"field": "STOCK_CODE", "operator": "eq", "value": "hk0700"},
        {"field": "TRADE_DATE", "operator": "between", "value": ["20261210", "20261216"]},
    ]
    assert calls[1] == {**calls[0], "continuation": "next"}
    assert [r["date"] for r in result.rows] == ["2026-12-10", "2026-12-16"]
    assert result.rows[0]["amount"] == 1200 and result.rows[0]["volume"] == 13
    assert result.rows[0]["currency"] == "HKD" and result.rows[0]["close"] == 342.4


@pytest.mark.parametrize(
    ("cap", "params"),
    [
        ("company_profile", {}),
        ("company_profile", {"dataset": "concepts"}),
        ("market_bars", DATES),
        ("market_snapshot", {"assets": ["FB.US"], "fields": ["price"]}),
    ],
)
def test_us_rejects_foreign_ticker_before_join(cap, params):
    foreign = dict(US, SecuCode="FB", SecuCategory=74, SecuMarket=280, InnerCode=7122940)
    result, calls = _query(cap, "FB.US", [[foreign], []], **params)
    assert result.status == "failed" and not result.rows
    assert "gjresearch_security_inactive_or_unsupported" in result.limitations
    assert [c["table"] for c in calls] == ["us_secu_main"]


@pytest.mark.parametrize("market", [None, "", "77x"])
def test_us_rejects_unknown_market(market):
    row = {k: v for k, v in US.items() if k != "SecuMarket"}
    if market is not None:
        row["SecuMarket"] = market
    result, _ = _query("company_profile", "BABA.US", [[row]])
    assert result.status == "failed" and not result.rows
    assert "gjresearch_security_inactive_or_unsupported" in result.limitations


@pytest.mark.parametrize(
    ("market", "category"),
    [(76, 201), ("77", 74), (78, 75), (360, 74), (370, 74), (460, 101), (480, 74), (500, 74)],
)
def test_us_selects_domestic_market_before_delisting_date(market, category):
    foreign = dict(US, SecuMarket="280", DelistingDate="invalid", InnerCode="foreign")
    domestic = dict(US, SecuMarket=market, SecuCategory=category)
    result, _ = _query("company_profile", "BABA.US", [[foreign, domestic]])
    assert result.status == "snapshot" and [row["InnerCode"] for row in result.rows] == ["123"]


def test_us_adr_and_concepts_use_security_key():
    master = [{**US, "ListedState": "5", "InnerCode": "old"}, US]
    bar = {"InnerCode": 123, "TradingDay": "2026-12-15", "TurnoverValue": "1.25", "Close": "82.90"}
    result, calls = _query("market_bars", "BABA.US", [master, [bar]], **DATES)
    assert [c["table"] for c in calls] == ["us_secu_main", "us_daily_quote"]
    assert calls[0]["filters"][0]["value"] == "BABA"
    assert calls[1]["filters"][0] == {"field": "InnerCode", "operator": "eq", "value": "123"}
    assert result.rows[0]["amount"] == 12500 and result.rows[0]["currency"] is None
    assert "volume_unit_unverified" in result.limitations
    concept = {
        "InnerCode": "123",
        "ConceptCode": "10",
        "InDate": "2014-09-19",
        "OutDate": "0000-00-00",
    }
    result, calls = _query("company_profile", "BABA.US", [master, [concept]], dataset="concepts")
    assert calls[1]["table"] == "us_concept_component"
    assert calls[1]["filters"][0]["value"] == "123"
    assert result.rows[0]["concept_code"] == "10" and result.rows[0]["out_date"] is None
    assert result.rows[0]["OutDate"] == "0000-00-00"


def test_profiles_keep_company_and_security_identifiers_distinct():
    result, _ = _query("company_profile", "BABA.US", [[US]])
    assert result.rows[0]["company_code"] == "987" and result.rows[0]["name"] == "Alibaba"
    assert "us_company_info_requires_id" in result.limitations
    result, _ = _query("company_profile", "700.HK", [[HK]])
    assert result.rows[0]["asset"] == "00700.HK" and result.rows[0]["name"] == "腾讯控股"


@pytest.mark.parametrize("cap", ["company_profile", "financials"])
@pytest.mark.parametrize(
    "overrides",
    [
        {"STATUS": None, "SYMBOL_NAME": "非现金分派", "ISTEMPORARYSYMBOL": None},
        {"STATUS": "101002000"},
        {"SECURITYTYPE": "WARRANT"},
        {"ISTEMPORARYSYMBOL": 1},
        {"DELIST_DATE": "20240101"},
    ],
)
def test_hk_profile_rejects_non_directory_securities_before_company_join(cap, overrides):
    row = {**HK, "STOCK_CODE": "hk99999", **overrides}
    result, calls = _query(
        cap, "99999.HK", [[row], [{"COMP_CODE": "company", "END_DATE": "20251231"}]]
    )
    assert result.status == "failed" and not result.rows
    assert "gjresearch_security_inactive_or_unsupported" in result.limitations
    assert [c["table"] for c in calls] == ["hk_eq_description"]


def test_financials_sort_distinct_periods_keep_report_variants():
    old = {"COMP_CODE": "company", "END_DATE": "20251231"}
    recent = {**old, "END_DATE": "20260930", "ANNOUNCE_DATE": "20261118", "CURRENCY_CODE": "CNY"}
    pages = [
        [HK],
        [old, recent, {**recent, "STATEMENT_TYPE": "other"}],
        [{"COMP_CODE": "company", "PERIOD_END": "20260930"}],
        [recent],
        [recent],
    ]
    result, calls = _query(
        "financials",
        "00700.HK",
        pages,
        statements=["income_statement", "balance_sheet", "cash_flow", "ratios"],
        periods=1,
    )
    assert [c["table"] for c in calls] == [
        "hk_eq_description",
        "hk_eq_income_stmt",
        "hk_eq_balance_sheet",
        "hk_eq_cashflow",
        "hk_eq_financial_indicator",
    ]
    assert all(
        c["filters"] == [{"field": "COMP_CODE", "operator": "eq", "value": "company"}]
        for c in calls[1:]
    )
    assert len(result.rows) == 5 and all(r["report_period"] == "2026-09-30" for r in result.rows)
    assert result.rows[0]["announcement_date"] == "2026-11-18"
    result, _ = _query(
        "financials",
        "00700.HK",
        [[HK], [recent, old]],
        statements=["indicators"],
        periods=["2025-12-31", "2024-12-31"],
    )
    assert result.status == "partial" and result.missing == ["indicators:2024-12-31"]
    assert result.limitations == [
        "historical_pit_not_verified",
        "provider_native_fields",
        "financial_units_unverified",
    ]
    assert result.rows[0]["report_period"] == "2025-12-31"


@pytest.mark.parametrize(
    ("asset", "pages", "error"),
    [
        ("BABA.US", [[US, US]], "security_ambiguous"),
        ("BABA.US", [[{**US, "ListedState": "5"}]], "security_inactive_or_unsupported"),
        ("BABA.US", [[US], [{"InnerCode": "987"}]], "identity_mismatch"),
        ("00700.HK", [[{"STOCK_CODE": "hk0700", "TRADE_DATE": "20261217"}]], "trade_date_mismatch"),
        ("00700.HK", [{"data": [], "meta": {"has_more": True}}], "incomplete_page"),
    ],
)
def test_invalid_equity_response_fails_closed(asset, pages, error):
    result, _ = _query("market_bars", asset, pages, **DATES)
    assert result.status == "failed" and not result.rows
    assert f"gjresearch_{error}" in result.limitations


@pytest.mark.parametrize(
    "dataset", ["income_statement", "balance_sheet", "cash_flow", "indicators"]
)
@pytest.mark.parametrize(("asset", "period"), [("AAPL.US", "annual"), ("BRK.B.US", "quarter")])
def test_us_financials_explicit_gj_source_preserves_access_checks(dataset, asset, period):
    _, default = business_query(
        "get_stock_financials",
        {"request_id": "us-report", "asset": asset, "dataset": dataset, "period": period},
    )
    assert default.source == "openbb" and default.capability == "external_data"
    query = BusinessQuery.model_validate({**default.model_dump(), "source": SOURCE})
    assert not query.allow_fallback
    denied = asyncio.run(fetch(query, connections=None))
    assert denied.limitations == ["gjresearch_credential_missing"]
    connections = Mock()
    connections.read_source_secret.return_value = "fixture"
    with patch.object(gj, "_call_mcp") as upstream:
        result = asyncio.run(fetch(query, connections=connections))
    upstream.assert_not_called()
    connections.read_source_secret.assert_called_once_with(SOURCE)
    assert result.provider_id == SOURCE and result.status == "failed" and not result.rows
    assert result.limitations == ["gjresearch_us_financials_unsupported"]


@pytest.mark.parametrize(
    "changes",
    [
        None,
        {"symbol": "00700.HK"},
        {"symbol": "600519.SH"},
        {"provider": "cboe"},
        {"period": "monthly"},
        {"limit": True},
        {"extra": 1},
        {"symbol": "BRK..B"},
        {"symbol": "AAPL.US"},
        {"limit": 21},
    ],
)
def test_gj_external_dataset_name_alone_does_not_identify_us_financials(changes):
    params = {"symbol": "AAPL", "provider": "nasdaq", "period": "annual", "limit": 4}
    _, query = business_query(
        "query_external_dataset",
        {
            "request_id": "raw-dataset",
            "source": SOURCE,
            "dataset": "equity_income",
            "arguments_json": {"params": {**params, **changes}} if changes else None,
        },
    )
    with pytest.raises(ProviderError, match="gjresearch_dataset_unknown"):
        gj._build_capability_call(query)


def test_reject_unsupported_requests_and_preserve_empty():
    result, _ = _query("financials", "AAPL.US", [])
    assert "gjresearch_us_financials_unsupported" in result.limitations
    result, _ = _query("market_bars", "00700.HK", [], adjustment="qfq", **DATES)
    assert "gjresearch_daily_unadjusted_only" in result.limitations
    result, _ = _query("market_bars", "BABA.US", [[]], **DATES)
    assert result.status == "empty" and result.pagination_complete


def test_filter_reporting_period_before_limiting_distinct_periods():
    annual = {"COMP_CODE": "company", "END_DATE": "20251231", "REPORT_TYPE": "419007000"}
    quarter = {**annual, "END_DATE": "20260331", "REPORT_TYPE": "419009000"}
    pages = [[HK], [quarter, annual, {**annual, "REPORT_TYPE": "419005000"}]]
    for frequency, expected in (("quarter", quarter), ("annual", annual)):
        result, _ = _query("financials", "00700.HK", pages, period=frequency, periods=1)
        assert [r["REPORT_TYPE"] for r in result.rows] == [expected["REPORT_TYPE"]]


def test_index_daily_dispatch_checks_native_identity():
    row = {
        "INDEX_CODE": "hiHSCI",
        "TRADE_DATE": "20261216",
        "OPEN": 20,
        "HIGH": 22,
        "LOW": 18,
        "CLOSE": 21,
    }
    result, calls = _query("market_bars", "HSCI.HI", [[row]], asset_type="index", **DATES)
    assert result.rows[0]["close"] == 21
    assert calls[0]["filters"][0]["value"] == "hiHSCI"
    result, _ = _query(
        "market_bars", "HSCI.HI", [[{**row, "INDEX_CODE": "hiHSI"}]], asset_type="index", **DATES
    )
    assert result.status == "failed" and not result.rows


def test_snapshot_reports_close_and_missing_fields():
    from datetime import date, timedelta

    stamp = (date.today() - timedelta(days=3)).isoformat()
    row = {"STOCK_CODE": "hk0700", "TRADE_DATE": stamp, "CLOSE": "22", "PRE_CLOSE": "20"}
    result, _ = _query(
        "market_snapshot",
        "00700.HK",
        [[row]],
        assets=["00700.HK"],
        fields=["price", "change_pct", "pe_ttm"],
    )
    assert result.status == "partial" and result.missing == ["00700.HK:pe_ttm"]
    assert result.rows[0]["price"] == 22 and result.rows[0]["trade_date"] == stamp
    assert result.rows[0]["change_pct"] == pytest.approx(10)
    assert result.metadata["realtime"] is False


@pytest.mark.parametrize(
    "code",
    [
        "gjresearch_security_inactive_or_unsupported",
        "gjresearch_security_ambiguous",
        "gjresearch_identity_mismatch",
    ],
)
def test_gj_batch_retains_only_uniform_identity_failures(code):
    nested = ExceptionGroup("nested", [ProviderError(code)])
    assert gj._request_failure(ExceptionGroup("batch", [nested, ProviderError(code)])) == code
    for other in (
        RuntimeError(code),
        ProviderError(code + " private detail"),
        ProviderError("gjresearch_data_access_denied"),
        TimeoutError(),
    ):
        assert gj._request_failure(ExceptionGroup("batch", [other])) == "gjresearch_request_failed"
        mixed = ExceptionGroup("batch", [nested, other])
        assert gj._request_failure(mixed) == "gjresearch_request_failed"
    distinct = [
        ProviderError("gjresearch_security_ambiguous"),
        ProviderError("gjresearch_identity_mismatch"),
    ]
    assert gj._request_failure(ExceptionGroup("mixed", distinct)) == "gjresearch_request_failed"


def test_gj_denial_requires_exact_endpoint_or_structured_code(monkeypatch):
    import httpx

    query = BusinessQuery(
        capability="external_data",
        source=SOURCE,
        parameters={"dataset": "data_query", "arguments_json": "{}"},
    )
    connections = Mock(read_source_secret=Mock(return_value="fixture"))

    def status(code, url=gj.ENDPOINT):
        request = httpx.Request("POST", url)
        return httpx.HTTPStatusError(
            "fixture", request=request, response=httpx.Response(code, request=request)
        )

    denied = "gjresearch_data_access_denied"
    failed = "gjresearch_request_failed"
    for failure, expected in [
        (status(401), "gjresearch_credential_missing"),
        (status(403), denied),
        (ExceptionGroup("wrapped", [ExceptionGroup("nested", [status(403)])]), denied),
        (ExceptionGroup("mixed", [status(403), TimeoutError()]), failed),
        (status(403, gj.ENDPOINT + "/other"), failed),
        (status(429), failed),
        (status(500), failed),
        (httpx.ConnectTimeout("fixture"), failed),
    ]:

        async def reject(*args, exc=failure, **kwargs):
            raise exc

        monkeypatch.setattr(gj, "_call_mcp", reject)
        result = asyncio.run(fetch(query, connections=connections))
        assert result.status == "failed" and result.limitations == [expected]
    with pytest.raises(ProviderError, match=denied):
        extract_mcp_payload(
            {"isError": True, "structuredContent": {"error": {"code": "DATA_ACCESS_DENIED"}}}
        )
    with pytest.raises(ProviderError, match="gjresearch_upstream_failed"):
        extract_mcp_payload({"structuredContent": {"error": {"code": "NOT_DATA_ACCESS_DENIED"}}})
    content = {
        "type": "text",
        "text": json.dumps({"ok": False, "error": {"code": "DATA_ACCESS_DENIED"}}),
    }
    for is_error in (True, False):
        with pytest.raises(ProviderError, match=denied):
            extract_mcp_payload({"isError": is_error, "content": [content]})
    for messages in (
        [content, content],
        [],
        [{"type": "text", "text": "DATA_ACCESS_DENIED"}],
        [{"type": "text", "text": json.dumps({"error": {"code": "UNKNOWN"}})}],
    ):
        with pytest.raises(ProviderError, match="gjresearch_tool_failed"):
            extract_mcp_payload({"isError": True, "content": messages})


@pytest.mark.parametrize(
    "legacy,symbol",
    [
        ("HSI02033V00", "HSHYLV"),
        ("HSI02096V00", "HSTECH2L"),
        ("HSI02287V00", "HSB2LT"),
    ],
)
@pytest.mark.parametrize("use_legacy", [True, False])
def test_verified_hsi_data_paths(legacy, symbol, use_legacy):
    from datetime import date, timedelta

    asset = (legacy if use_legacy else symbol) + ".HI"
    expected = "hi" + symbol
    native = {
        "INDEX_CODE": expected,
        "SYMBOL_CODE": symbol,
        "SYMBOL_NAME": symbol,
    }
    row = {
        "INDEX_CODE": expected,
        "TRADE_DATE": "20261216",
        "OPEN": 10,
        "HIGH": 15,
        "LOW": 8,
        "CLOSE": 12,
        "CURRENCY_CODE": "HKD",
    }
    profile, _ = _query("index_data", asset, [[native]], dataset="basicinfo")
    assert profile.status == "snapshot" and profile.rows[0]["INDEX_CODE"] == expected
    day = (date.today() - timedelta(days=3)).isoformat()
    result, calls = _query("index_data", asset, [[dict(row, TRADE_DATE=day)]], dataset="quotes")
    assert result.status == "snapshot" and result.rows[0]["close"] == 12
    assert result.rows[0]["asset"] == asset and result.rows[0]["currency"] == "HKD"
    assert calls[0]["filters"][0]["value"] == expected
    bars, _ = _query("market_bars", asset, [[row]], asset_type="index", **DATES)
    assert bars.rows[0]["close"] == 12


def test_regional_prices_require_current_identity_before_daily_data():
    asset = "HSUST.HI"
    native = {
        "INDEX_CODE": "hiHSUST",
        "SYMBOL_CODE": "HSUST",
        "SYMBOL_NAME": "恒生港美科技",
        "PUBLISHER": "恒生指数有限公司",
        "EXPIRE_DATE": None,
        "INCOME_PROCESSING_METHOD": "651001001",
    }
    row = {
        "INDEX_CODE": "hiHSUST",
        "TRADE_DATE": "20261216",
        "OPEN": 10,
        "HIGH": 15,
        "LOW": 8,
        "CLOSE": 12,
        "CURRENCY_CODE": "HKD",
    }
    bars, calls = _query("market_bars", asset, [[native], [row]], asset_type="index", **DATES)
    assert [c["table"] for c in calls] == ["hk_eq_idx_description", "hk_eq_idx_daily_price"]
    assert calls[-1]["filters"][0]["value"] == "hiHSUST"
    assert bars.rows[0]["close"] == 12 and bars.rows[0]["asset"] == asset
    bad = dict(native, INDEX_CODE="hiHSUSTN")
    bars, calls = _query("market_bars", asset, [[bad]], asset_type="index", **DATES)
    assert len(calls) == 1 and bars.status == "failed" and not bars.rows


def test_gj_index_incomplete_prices_preserve_observations():
    from datetime import date, timedelta

    symbol = "HSHYLV.HI"
    row = {"INDEX_CODE": "hiHSHYLV", "TRADE_DATE": "20261216", "CLOSE": 12, "CURRENCY_CODE": "HKD"}
    bars, _ = _query(
        "market_bars",
        symbol,
        [
            [
                row,
                dict(row, TRADE_DATE="20261215", HIGH=15, LOW=8),
                dict(row, TRADE_DATE="20261214", OPEN=10, HIGH=15, LOW=8),
            ]
        ],
        asset_type="index",
        **DATES,
    )
    assert bars.status == "partial" and bars.missing == ["open", "high", "low"]
    assert [b["date"] for b in bars.rows] == ["2026-12-14", "2026-12-15", "2026-12-16"]
    assert [(b["open"], b["high"], b["low"], b["close"]) for b in bars.rows] == [
        (10, 15, 8, 12),
        (None, 15, 8, 12),
        (None, None, None, 12),
    ]
    day = date.today() - timedelta(days=3)
    latest = dict(row, TRADE_DATE=day.isoformat())
    quote, _ = _query("index_data", symbol, [[latest]], dataset="quotes")
    assert quote.status == "partial" and quote.rows[0]["currency"] == "HKD"
    assert quote.rows[0]["price"] == 12 and quote.rows[0]["volume"] is None
    full = dict(latest, OPEN=10, HIGH=15, LOW=8)
    older = dict(row, TRADE_DATE=(day - timedelta(days=1)).isoformat())
    quote, _ = _query("index_data", symbol, [[full, older]], dataset="quotes")
    assert quote.status == "snapshot" and not quote.missing
    for bad in [dict(row, CLOSE=None), dict(row, CLOSE="bad"), dict(row, HIGH="bad")]:
        failed, _ = _query("market_bars", symbol, [[bad]], asset_type="index", **DATES)
        assert failed.status == "failed" and not failed.rows
