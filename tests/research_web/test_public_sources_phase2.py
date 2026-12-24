"""Focused Phase 2 tests for keyless public sources and the 9th domain industry_alt_data."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from app.research_web.datahub.catalog import build_catalog
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.domains import DOMAINS, domain, domain_of
from app.research_web.datahub.external_sources import EXTERNAL_SOURCES, SECRET_SOURCES
from app.research_web.datahub.providers import ProviderError
from app.research_web.datahub.providers_public_phase2 import (
    PHASE2_PUBLIC_SOURCES,
    fetch,
    normalize_cik,
    validate_public_https_url,
)
from app.research_web.datahub.task_contracts import (
    TASKS,
    browse_business_domains,
    business_query,
    describe_business_tool,
)
from app.research_web.mcp_facade.tools import TOOL_ARGUMENTS


def test_phase2_public_sources_are_keyless_and_registered() -> None:
    for sid in PHASE2_PUBLIC_SOURCES:
        assert sid in EXTERNAL_SOURCES
        assert sid not in SECRET_SOURCES

    catalog = build_catalog(environ={}, connection_statuses={})
    source_ids = {item["id"] for item in catalog["sources"]}
    assert PHASE2_PUBLIC_SOURCES <= source_ids
    capability_ids = {item["id"] for item in catalog["capabilities"]}
    assert "industry_alt_data" in capability_ids


def test_security_gates_ssrf_cik_and_pit_fail_closed() -> None:
    assert normalize_cik("320193") == "0000320193"
    with pytest.raises(ProviderError, match="sec_cik_invalid"):
        normalize_cik("not-a-cik")

    assert (
        validate_public_https_url("https://gamma-api.polymarket.com/markets")
        == "https://gamma-api.polymarket.com/markets"
    )
    with pytest.raises(ProviderError, match="public_source_host_not_allowed"):
        validate_public_https_url("http://127.0.0.1:8088/api")
    with pytest.raises(ProviderError, match="public_source_host_not_allowed"):
        validate_public_https_url("https://evil.example.com/feed.xml")

    pit_query = BusinessQuery(
        capability="industry_alt_data",
        source="ext_polymarket",
        purpose="backtest",
        as_of="2026-11-30T15:00:00+08:00",
        parameters={"dataset": "markets"},
    )
    res = asyncio.run(fetch(pit_query))
    assert res.status == "failed"
    assert "public_source_historical_semantics_unverified" in res.limitations


def test_mocked_public_source_parsing_json_csv_and_rss() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "gamma-api.polymarket.com":
            return httpx.Response(
                200, json=[{"question": "Fed cut?", "outcomePrices": [0.65, 0.35]}]
            )
        if request.url.host == "fred.stlouisfed.org":
            return httpx.Response(200, text="DATE,IPG3344S\n2026-10-01,152.4\n")
        if request.url.host == "www.federalreserve.gov":
            xml = (
                "<rss><channel><item><title>FOMC Statement</title>"
                "<link>https://www.federalreserve.gov/newsevents/pressreleases/monetary.htm</link>"
                "<pubDate>Wed, 02 Dec 2026 19:00:00 GMT</pubDate>"
                "<description>Policy rate unchanged.</description></item></channel></rss>"
            )
            return httpx.Response(200, text=xml)
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)

    pm = asyncio.run(
        fetch(
            BusinessQuery(
                capability="industry_alt_data",
                source="ext_polymarket",
                parameters={"dataset": "markets", "limit": 10},
            ),
            transport=transport,
        )
    )
    assert pm.status == "snapshot"
    assert pm.rows[0]["question"] == "Fed cut?"

    tech = asyncio.run(
        fetch(
            BusinessQuery(
                capability="industry_alt_data",
                source="ext_tech_industry",
                parameters={"metric": "semi_ip", "limit": 10},
            ),
            transport=transport,
        )
    )
    assert tech.status == "snapshot"
    assert tech.rows[0]["IPG3344S"] == "152.4"

    fed = asyncio.run(
        fetch(
            BusinessQuery(
                capability="search_news",
                source="ext_fed_text",
                parameters={"dataset": "fed_press_monetary", "limit": 10},
            ),
            transport=transport,
        )
    )
    assert fed.status == "snapshot"
    assert fed.rows[0]["title"] == "FOMC Statement"


def test_tech_series_most_recent_valid_observations_first():
    def respond(request):
        return httpx.Response(200, text=(
            "observation_date,IPG3344S\n1972-01-01,0.02\n2024-02-01,102\n"
            "2024-01-01,101\n2024-03-01,.\n"
        ))

    _, query = business_query("get_industry_chain_metrics", {
        "request_id": "chain", "metric": "semi_ip", "limit": 2,
    })
    result = asyncio.run(fetch(query, transport=httpx.MockTransport(respond)))
    assert [row["observation_date"] for row in result.rows] == ["2024-02-01", "2024-01-01"]
    assert result.as_of == "2024-02-01" and not result.pagination_complete


def test_ninth_domain_and_phase2_tool_contracts() -> None:
    assert len(DOMAINS) == 10
    alt = domain("industry_alt_data")
    assert alt.status == "available"
    assert alt.tools == (
        "get_industry_chain_metrics",
        "get_prediction_market_odds",
        "get_global_fund_flows",
    )
    assert domain_of("get_earnings_transcript") == "financial_docs"
    assert domain_of("get_commodity_fundamentals") == "derivatives_data"

    for tool_name in (*alt.tools, "get_earnings_transcript", "get_commodity_fundamentals"):
        assert tool_name in TASKS
        assert tool_name in TOOL_ARGUMENTS

    _, q_chain = business_query(
        "get_industry_chain_metrics", {"request_id": "req-chain-1", "metric": "semi_ip"}
    )
    assert q_chain.source == "ext_tech_industry"
    assert q_chain.capability == "industry_alt_data"

    _, q_odds = business_query(
        "get_prediction_market_odds", {"request_id": "req-pm-1", "category": "macro"}
    )
    assert q_odds.source == "ext_polymarket"

    _, q_flows = business_query("get_global_fund_flows", {"request_id": "req-ici-1"})
    assert q_flows.source == "ext_ici_fund_flows"

    _, q_tr = business_query(
        "get_earnings_transcript", {"request_id": "req-tr-1", "asset": "AAPL.US"}
    )
    assert q_tr.source == "ext_earnings_transcripts"

    _, q_comm = business_query(
        "get_commodity_fundamentals",
        {"request_id": "req-comm-1", "dataset": "cftc_disaggregated", "commodity": "GOLD"},
    )
    assert q_comm.source == "ext_global_commodity"

    _, q_cal = business_query(
        "get_economic_calendar",
        {"request_id": "req-cal-te", "scope": "trading_economics"},
    )
    assert q_cal.source == "ext_trading_economics"

    browsed = browse_business_domains()
    assert browsed["total_domains"] == 10
    assert describe_business_tool("get_prediction_market_odds")["domain_id"] == "industry_alt_data"

    guard_text = Path("app/research_web/runtime/guard.mjs").read_text(encoding="utf-8")
    assert "...DATAHUB_TOOLS" in guard_text
    manifest = json.loads(
        Path("app/research_web/runtime/datahub-tools-schema.json").read_text(encoding="utf-8")
    )
    assert "get_industry_chain_metrics" in manifest["tools"]
    assert "get_prediction_market_odds" in manifest["tools"]
    assert "get_global_fund_flows" in manifest["tools"]
