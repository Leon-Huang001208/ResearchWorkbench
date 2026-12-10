"""Focused Phase 1 tests for ext_gjresearch, derivatives_data domain, hybrid discovery, and large-result offload."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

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
