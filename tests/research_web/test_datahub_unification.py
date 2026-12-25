"""Unit tests for M1 DataHub unification, system scopes, and bounded adapters."""

from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from test_api import NativeFixture, isolated_keyring  # noqa: F401 — shared autouse pytest fixture

from app.research_web.datahub import DataHub
from app.research_web.datahub.contracts import BusinessQuery, ToolExecutionRequest
from app.research_web.datahub.providers import Result
from app.research_web.datahub.providers_analytics import fetch as analytics_fetch
from app.research_web.datahub.providers_bond import fetch as bond_fetch
from app.research_web.datahub.providers_event_sources import fetch as event_fetch
from app.research_web.datahub.providers_intel import fetch as intel_fetch
from app.research_web.datahub.providers_market import fetch as market_fetch
from app.research_web.datahub.providers_market_calendar import fetch_official_schedule
from app.research_web.datahub.snapshots import MAX_SYSTEM_SNAPSHOTS, SYSTEM_SCOPES
from app.research_web.main import create_app
from app.research_web.service import ResearchService
from app.research_web.store import Store, StoreError


def test_tool_execution_request_strict_validation():
    req = ToolExecutionRequest.model_validate(
        {"arguments": {"feed": "radar"}, "scope": "intel", "refresh": True}
    )
    assert req.scope == "intel"
    assert req.refresh is True
    with pytest.raises(ValueError):
        ToolExecutionRequest.model_validate({"arguments": {}, "extra": 1})
    with pytest.raises(ValueError):
        ToolExecutionRequest.model_validate({"arguments": {}, "refresh": "yes"})


@pytest.mark.asyncio
async def test_execute_tool_routes_and_auto_injects_request_id(tmp_path):
    def handler(request):
        assert request.url.host == "www.cls.cn"
        return httpx.Response(
            200,
            json={
                "errno": 0,
                "data": {"roll_data": [{"id": 101, "ctime": 1788326831, "content": "市场快讯"}]},
            },
        )

    store = Store(tmp_path)
    sid = store.create("claw", "tool-exec")["id"]
    hub = DataHub(store, transport=httpx.MockTransport(handler))
    try:
        result = await hub.execute_tool(sid, "call-news-1", "get_financial_news", {"limit": 5})
        assert result["status"] == "snapshot"
        assert result["row_count"] == 1
        assert result["sample"][0]["content"] == "市场快讯"
        with pytest.raises(StoreError, match="业务工具参数校验失败"):
            await hub.execute_tool(sid, "call-bad", "get_financial_news", {"limit": 0})
    finally:
        await hub.close()


@pytest.mark.asyncio
async def test_query_system_partition_stores_under_datahub_system_and_prunes(tmp_path):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(
            200,
            json={
                "events": [{"id": "e1", "title": "Fed Speech"}],
                "cache_stale": False,
            },
        )

    store = Store(tmp_path)
    hub = DataHub(store, transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(StoreError, match="系统数据域未登记"):
            await hub.query_system("not_a_scope", "get_intel_feed", {"feed": "radar"})

        first = await hub.query_system("intel", "get_intel_feed", {"feed": "radar"})
        assert first["status"] == "snapshot"
        did = first["dataset_id"]
        assert (tmp_path / ".control" / "datahub_system" / "intel" / did / "manifest.json").exists()
        assert (tmp_path / "datahub_system" / "intel" / did / "rows.json").exists()
        assert not (tmp_path / ".control" / "snapshots" / "intel").exists()

        cached = await hub.query_system("intel", "get_intel_feed", {"feed": "radar"})
        assert cached["cache_hit"] is True
        assert cached["dataset_id"] == did
        assert len(calls) == 1

        # Verify max-64 pruning per scope_key in Snapshots system partition.
        base_query = BusinessQuery(
            capability="external_data",
            source="ext_golddata_intel",
            allow_fallback=False,
            parameters={"dataset": "radar"},
        )
        for i in range(MAX_SYSTEM_SNAPSHOTS + 5):
            hub.snapshots.publish(
                "calendar",
                base_query,
                Result(rows=[{"i": i}], status="snapshot", provider_id="ext_golddata_intel"),
                request_query=base_query,
                authorization_fingerprint=hub.source_configuration_digest("ext_golddata_intel"),
            )
        assert len(hub.snapshots.ids("calendar")) == MAX_SYSTEM_SNAPSHOTS
        assert "intel" in SYSTEM_SCOPES and "calendar" in SYSTEM_SCOPES
    finally:
        await hub.close()


@pytest.mark.asyncio
async def test_intel_provider_preserves_radar_cache_stale_and_enforces_qa_gate(monkeypatch):
    from app.research_web import qa_acceptance

    query = BusinessQuery(
        capability="external_data",
        source="ext_golddata_intel",
        allow_fallback=False,
        parameters={"dataset": "radar"},
    )
    transport = httpx.MockTransport(
        lambda _req: httpx.Response(200, json={"items": [{"id": "r1"}], "cache_stale": True})
    )
    res = await intel_fetch(query, transport=transport)
    assert res.status == "snapshot"
    assert res.metadata["cache_stale"] is True
    assert res.metadata["quality_accepted"] is True

    monkeypatch.setattr(qa_acceptance, "acceptance_enabled", lambda: True)
    blocked = await intel_fetch(query, transport=transport)
    assert blocked.status == "failed"
    assert qa_acceptance.SOURCE_ERROR in blocked.limitations


@pytest.mark.asyncio
async def test_official_schedule_provider_uses_bounded_httpx_transport():
    html = """
    <html><body>
      <h4>2026 FOMC Meetings</h4>
      <div class="fomc-meeting">
        <div class="fomc-meeting__month">March</div>
        <div class="fomc-meeting__date">17-18</div>
      </div>
    </body></html>
    """
    transport = httpx.MockTransport(
        lambda _req: httpx.Response(
            200,
            text=html,
            headers={"content-type": "text/html; charset=utf-8"},
        )
    )
    query = BusinessQuery(
        capability="external_data",
        source="ext_official_schedule",
        allow_fallback=False,
        parameters={"dataset": "fed_fomc"},
    )
    res = await event_fetch(query, transport=transport)
    assert res.provider_id == "ext_official_schedule"
    assert res.status in {"complete", "snapshot", "empty"}

    schedule_payload = await fetch_official_schedule("fed_fomc", transport=transport)
    assert schedule_payload.source_id == "fed_fomc"
    assert schedule_payload.items
    assert schedule_payload.captured_at <= schedule_payload.parsed_at
    assert res.metadata["captured_at"] <= res.metadata["parsed_at"] == res.as_of
    assert res.metadata["raw_sha256"] == schedule_payload.raw_sha256
    assert res.metadata["historical_pit"] is False
    assert res.metadata["coverage"] == "partial_page"
    assert "ready_at" not in res.metadata and "validated_at" not in res.metadata


@pytest.mark.asyncio
async def test_china_schedule_preserves_each_capture_even_when_a_source_fails(monkeypatch):
    import hashlib
    from datetime import UTC, datetime
    from unittest.mock import Mock

    from app.research_web.datahub import providers, providers_market_calendar

    clock = Mock()
    stamps = [datetime(2026, 1, 1, 8, n, tzinfo=UTC) for n in range(4)]
    clock.now.side_effect = stamps
    monkeypatch.setattr(providers_market_calendar, "datetime", clock)
    payload = b'{"result":{"data":[{"SECURITY_NAME":"QA","APPLY_DATE":"2026-01-04"}]}}'

    def respond(request):
        if request.url.host == "datacenter-web.eastmoney.com":
            return httpx.Response(200, content=payload)
        if request.url.host == "www.cls.cn":
            return httpx.Response(200, json={"data": []})
        return httpx.Response(503)

    query = BusinessQuery(
        capability="external_data",
        source="ext_official_schedule",
        allow_fallback=False,
        parameters={
            "dataset": "china_calendar",
            "arguments_json": json.dumps({"start_date": "2026-01-01", "end_date": "2026-01-06"}),
        },
    )
    result = await providers.fetch(query, transport=httpx.MockTransport(respond))
    assert result.status == "partial"
    assert result.pagination_complete is False
    assert result.as_of == stamps[2].isoformat()
    captures = result.metadata["schedule_captures"]
    assert set(captures) == {"cn_ipo_schedule", "cn_industry_summit"}
    assert captures["cn_industry_summit"]["captured_at"] == stamps[0].isoformat()
    assert captures["cn_ipo_schedule"] == {
        "captured_at": stamps[2].isoformat(),
        "parsed_at": stamps[3].isoformat(),
        "raw_sha256": hashlib.sha256(payload).hexdigest(),
    }
    assert result.rows[0]["observed_at"] == stamps[3].isoformat()
    assert result.metadata["historical_pit"] is False


@pytest.mark.asyncio
async def test_china_schedule_latest_instant_and_invalid_sources(monkeypatch):
    from app.research_web.datahub import providers
    from app.research_web.datahub import providers_market_calendar as calendar

    stamps = dict(
        zip(
            calendar.CHINA_CALENDAR_SOURCES,
            ("2026-01-01T18:00:00+08:00", "2026-01-01T11:00:00+00:00", "2026-01-01T06:30:00-04:00"),
            strict=True,
        )
    )

    async def fetch(source, **kwargs):
        return calendar.CalendarCapture(
            source, "2026-01-01T12:00:00Z", (), captured_at=stamps[source]
        )

    monkeypatch.setattr(calendar, "fetch_china_calendar", fetch)
    query = BusinessQuery(
        capability="external_data",
        source="ext_official_schedule",
        allow_fallback=False,
        parameters={"dataset": "china_calendar"},
    )
    result = await providers.fetch(query)
    assert result.as_of == "2026-01-01T11:00:00+00:00"
    assert result.status == "empty" and result.pagination_complete
    stamps.update(dict.fromkeys(stamps, "2026-01-01T11:00:00"))
    result = await providers.fetch(query)
    assert result.status == "failed" and not result.pagination_complete
    assert result.as_of is None and result.pages_fetched == 0
    assert not result.metadata["schedule_captures"]


@pytest.mark.asyncio
async def test_china_schedule_truncation_is_partial(monkeypatch):
    from app.research_web.datahub import providers
    from app.research_web.datahub import providers_market_calendar as calendar

    async def fetch(source, **kwargs):
        event = calendar.CalendarEvent(source, "2026-01-01", "QA", None)
        return calendar.CalendarCapture(source, "2026-01-01T12:00:00Z", (event,))

    monkeypatch.setattr(calendar, "fetch_china_calendar", fetch)
    monkeypatch.setattr(providers, "MAX_ROWS", 1)
    query = BusinessQuery(
        capability="external_data",
        source="ext_official_schedule",
        allow_fallback=False,
        parameters={"dataset": "china_calendar"},
    )
    result = await providers.fetch(query)
    assert result.status == "partial" and not result.pagination_complete
    assert len(result.rows) == 1 and result.provider_total == len(calendar.CHINA_CALENDAR_SOURCES)
    assert result.limitations == ["row_limit"] and not result.metadata["failed_sources"]


@pytest.mark.asyncio
async def test_eastmoney_market_search_and_index_data_via_business_query():
    transport = httpx.MockTransport(
        lambda request: httpx.Response(
            200,
            json={
                "data": {
                    "diff": [
                        {
                            "f12": "600519",
                            "f13": 1,
                            "f14": "贵州茅台",
                            "f2": 1500.0,
                            "f3": 1.2,
                            "f5": 1000,
                            "f6": 1500000.0,
                            "f15": 1510.0,
                            "f16": 1490.0,
                            "f17": 1495.0,
                            "f18": 1482.0,
                        }
                    ],
                    "total": 1,
                }
            },
        )
    )
    q_search = BusinessQuery(
        capability="search_assets",
        source="eastmoney_market",
        parameters={"exchange": "SH", "query": "茅台", "limit": 5},
    )
    res = await market_fetch(q_search, transport=transport)
    assert res.provider_id == "eastmoney_market"
    assert res.rows and res.rows[0]["code"] == "600519"


@pytest.mark.asyncio
async def test_bond_and_analytics_providers_fail_closed_without_credentials():
    bond_res = await bond_fetch(
        BusinessQuery(
            capability="bond_data",
            source="wind",
            parameters={"asset": "240004.IB", "dataset": "bond_basicinfo"},
        )
    )
    assert bond_res.status == "failed"
    assert bond_res.limitations == ["data_source_unavailable"]

    analytics_res = await analytics_fetch(
        BusinessQuery(
            capability="risk_metrics",
            source="openbb",
            parameters={"asset": "600519.SH"},
        )
    )
    assert analytics_res.status == "failed"
    assert analytics_res.limitations == ["data_capability_unavailable"]
    assert json.dumps(analytics_res.limitations)


def test_akshare_rejects_minute_frequencies_and_never_aliases_1m_to_monthly():
    from app.research_web.datahub.providers import ProviderError
    from app.research_web.datahub.providers_akshare import validate_supported_query

    for freq in ("1m", "5m", "15m", "30m", "60m", "120m"):
        q = BusinessQuery(
            capability="market_bars",
            source="akshare",
            parameters={
                "asset": "600519.SH",
                "asset_type": "stock",
                "start_date": "2026-01-01",
                "end_date": "2026-01-10",
                "frequency": freq,
                "adjustment": "none",
            },
        )
        with pytest.raises(ProviderError, match="invalid_frequency"):
            validate_supported_query(q)


def test_catalog_and_broker_implemented_bindings_match_real_adapters():
    from app.research_web.datahub.broker import DIRECT_CAPABILITY_ROUTES
    from app.research_web.datahub.catalog import IMPLEMENTED_BINDINGS, build_catalog

    wind_impl = {cap for src, cap in IMPLEMENTED_BINDINGS if src == "wind"}
    assert wind_impl == {
        "market_bars",
        "market_snapshot",
        "index_data",
        "financials",
        "market_activity",
    }
    assert DIRECT_CAPABILITY_ROUTES["wind"] == wind_impl
    assert ("tinysoft", "company_profile") not in IMPLEMENTED_BINDINGS
    assert "company_profile" not in DIRECT_CAPABILITY_ROUTES["tinysoft"]
    assert "openbb" not in DIRECT_CAPABILITY_ROUTES
    built = build_catalog(environ={}, connection_statuses={})
    assert not any(
        b["source_id"] == "openbb" and b["capability_id"] == "risk_metrics"
        for b in built["bindings"]
    )


@pytest.mark.asyncio
async def test_finance_mcp_configured_bond_and_risk_translate_to_alpha_query():
    from types import SimpleNamespace

    calls = []

    def handler(request):
        if request.method == "GET":
            return httpx.Response(405)
        body = json.loads(request.content)
        if body["method"] == "notifications/initialized":
            return httpx.Response(202)
        if body["method"] == "tools/list":
            result = {
                "tools": [
                    {"name": "alpha_query", "inputSchema": {"type": "object", "properties": {}}}
                ]
            }
        elif body["method"] == "tools/call":
            calls.append(body["params"])
            result = {
                "isError": False,
                "content": [],
                "structuredContent": {"ok": True, "data": {"answer": "ok"}},
            }
        else:
            result = {
                "protocolVersion": "2025-11-25",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "fixture", "version": "1"},
            }
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

    connections = SimpleNamespace(read_source_secret=lambda _s: "finance-token")
    transport = httpx.MockTransport(handler)
    bond_res = await bond_fetch(
        BusinessQuery(
            capability="bond_data",
            source="ext_finance_mcp",
            parameters={"asset": "240004.IB", "dataset": "bond_basicinfo"},
        ),
        transport=transport,
        connections=connections,
    )
    risk_res = await analytics_fetch(
        BusinessQuery(
            capability="risk_metrics",
            source="ext_finance_mcp",
            parameters={"asset": "600519.SH", "question": "近一年最大回撤"},
        ),
        transport=transport,
        connections=connections,
    )
    assert bond_res.status != "failed" and risk_res.status != "failed"
    assert [c["name"] for c in calls] == ["alpha_query", "alpha_query"]


@pytest.mark.asyncio
@pytest.mark.parametrize("nested_refresh", [False, True])
async def test_system_execution_health_preserved_and_zero_write_index_set_not_loaded(
    tmp_path, nested_refresh
):
    calls = []

    def handler(request):
        calls.append(str(request.url))
        return httpx.Response(
            200,
            json={
                "data": {
                    "diff": [
                        {
                            "f12": "000300",
                            "f13": 1,
                            "f14": "沪深300",
                            "f2": 3900.0,
                            "f3": 0.5,
                            "f5": 100,
                            "f6": 1000.0,
                            "f15": 3910.0,
                            "f16": 3890.0,
                            "f17": 3895.0,
                            "f18": 3880.0,
                        }
                    ],
                    "total": 1,
                }
            },
        )

    store = Store(tmp_path)
    hub = DataHub(store, transport=httpx.MockTransport(handler))
    try:
        before = hub.query_system(
            "market", "get_index_quote", {"index_set": "core-v1"}, refresh=False
        )
        res_before = await before
        assert res_before["status"] == "not_loaded"
        assert res_before["data_success"] is False
        assert res_before["dataset_id"] is None
        assert res_before["provider_metadata"]["payload"]["status"] == "not_loaded"
        assert res_before["provider_metadata"]["payload"]["index_set"] == "core-v1"
        assert calls == []
        assert not (tmp_path / ".control" / "datahub_system").exists()
        assert not (tmp_path / ".control" / "datahub_system_calls").exists()
        assert not (tmp_path / "datahub_system").exists()

        refreshed = await hub.query_system(
            "market",
            "get_index_quote",
            {"index_set": "core-v1", "refresh": nested_refresh},
            refresh=not nested_refresh,
        )
        assert refreshed["dataset_id"] is not None
        calls_after_refresh = len(calls)
        assert calls_after_refresh > 0

        # System execution health must NOT be evicted by _latest_execution_health().
        health = hub._latest_execution_health()
        assert "eastmoney_market" in health

        # Verify Snapshots.read_system_raw returns SHA-256 verified bytes and detects tampering.
        raw_bytes = hub.snapshots.read_system_raw("market", refreshed["dataset_id"])
        assert raw_bytes
        raw_path = (
            tmp_path
            / ".control"
            / "datahub_system"
            / "market"
            / refreshed["dataset_id"]
            / "raw-0001.bin"
        )
        raw_path.write_bytes(b"corrupted")
        with pytest.raises(StoreError, match="hash"):
            hub.snapshots.read_system_raw("market", refreshed["dataset_id"])

        # Subsequent refresh=False returns cached snapshot without hitting upstream.
        cached = await hub.query_system(
            "market", "get_index_quote", {"index_set": "core-v1"}, refresh=False
        )
        assert cached["cache_hit"] is True
        assert cached["dataset_id"] == refreshed["dataset_id"]
        assert len(calls) == calls_after_refresh
    finally:
        await hub.close()


def _offline_app(tmp_path):
    service = ResearchService(NativeFixture(), Store(tmp_path))
    service.datahub.transport = httpx.MockTransport(
        lambda _request: httpx.Response(503, json={"error": "offline_test_transport"})
    )
    return create_app(service)


def test_secondary_tenant_unconfigured_bridge_is_offline(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock

    for name in (
        "RWB_DATA_BRIDGE_URL",
        "RWB_DATA_BRIDGE_HOST",
        "RWB_TENANT_USER",
        "RWB_TENANT_MODE",
        "RWB_TENANT_PRIMARY",
    ):
        monkeypatch.delenv(name, raising=False)
    host = AsyncMock(side_effect=AssertionError("unexpected host fallback"))
    for module in (
        "event_sources",
        "external",
        "intel",
        "public_phase2",
        "wind",
        "gjresearch",
        "cjpy",
    ):
        monkeypatch.setattr(f"app.research_web.datahub.providers_{module}.fetch", host)
    tools = (
        "get_economic_calendar",
        "get_industry_classification",
        "get_intel_feed",
        "get_stock_board",
        "get_stock_financials",
        "get_stock_profile",
        "search_announcements",
        "get_stock_quote",
        "get_index_constituents",
    )
    runtime = Path(__file__).resolve().parents[2] / "app/research_web/runtime"
    examples = json.loads((runtime / "datahub-tools-docs.json").read_text(encoding="utf-8"))[
        "tools"
    ]
    with TestClient(_offline_app(tmp_path)) as client:
        sid = client.post("/api/research/sessions", json={}).json()["id"]
        headers = {"X-Research-Data-Key": client.app.state.research.datahub.control["token"]}
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
        monkeypatch.setenv("RWB_TENANT_PRIMARY", "0")
        for i, tool in enumerate(tools):
            args = json.loads(examples[tool]["example"])["arguments"]
            args.pop("request_id")
            body = {
                "session_id": sid,
                "call_id": f"offline-{i}",
                "tool_name": tool,
                "arguments": args,
            }
            path = "/api/research/internal/data/business-query"
            if not i:
                assert client.post(path, json=body).status_code == 403
            response = client.post(path, headers=headers, json=body)
            assert response.status_code == 503, tool
            payload = response.json()
            assert set(payload) == {"error"} and set(payload["error"]) == {"code", "message"}
            expected = (
                "data_capability_unavailable"
                if tool == "get_index_constituents"
                else "local_data_bridge_offline"
            )
            assert payload["error"]["code"] == expected, tool
        host.assert_not_called()


def test_acceptance_all_domains_and_tools_fail_closed_execute(tmp_path):
    expected_domains = [
        "stock_data",
        "fund_data",
        "index_data",
        "bond_data",
        "financial_docs",
        "economic_data",
        "analytics_data",
        "derivatives_data",
        "industry_alt_data",
        "quant_factor_data",
    ]
    sample_by_domain = {
        "stock_data": "search_assets",
        "fund_data": "get_fund_quote",
        "index_data": "get_index_quote",
        "bond_data": "get_bond_basicinfo",
        "financial_docs": "get_intel_feed",
        "economic_data": "get_economic_series",
        "analytics_data": "get_database_schema",
        "derivatives_data": "get_futures_kline",
        "industry_alt_data": "get_industry_chain_metrics",
        "quant_factor_data": "search_quant_factors",
    }

    with TestClient(_offline_app(tmp_path)) as client:
        listing = client.get("/api/research/data/tools")
        assert listing.status_code == 200
        domains = listing.json()["domains"]
        assert [item["id"] for item in domains] == expected_domains
        expected_domain_statuses = {
            "stock_data": "available",
            "fund_data": "available",
            "index_data": "available",
            "bond_data": "available",
            "financial_docs": "available",
            "economic_data": "available",
            "analytics_data": "credential_required",
            "derivatives_data": "available",
            "industry_alt_data": "available",
            "quant_factor_data": "credential_required",
        }
        assert {item["id"]: item["status"] for item in domains} == expected_domain_statuses
        all_tools = [tool["name"] for item in domains for tool in item["tools"]]
        assert len(all_tools) == 48

        for domain_id, tool_name in sample_by_domain.items():
            detail = client.get(f"/api/research/data/tools/{tool_name}")
            assert detail.status_code == 200, tool_name
            assert detail.json()["domain"]["id"] == domain_id
            assert detail.json()["tool"]["name"] == tool_name

        # Unconfigured Wind / OpenBB / MySQL / offline FinanceMCP tools fail closed over HTTP.
        fail_codes = {
            "data_source_unavailable",
            "data_capability_unavailable",
            "wind_not_logged_in",
            "finance_mcp_request_failed",
        }
        for tool_name, arguments in (
            ("get_bond_basicinfo", {"windcode": "240004.IB"}),
            ("get_database_schema", {"database": "unconfigured_db", "table": "t_quote"}),
            (
                "query_external_dataset",
                {
                    "source": "ext_finance_mcp",
                    "dataset": "alpha_query",
                    "arguments_json": {"query": "A股最新净利润前十"},
                },
            ),
            ("get_stock_risk_metrics", {"windcode": "600519.SH"}),
        ):
            resp = client.post(
                f"/api/research/data/tools/{tool_name}/execute",
                json={"scope": "market", "arguments": arguments},
            )
            if resp.status_code == 200:
                body = resp.json()
                assert body["data_success"] is False
                assert body["status"] == "failed"
                assert set(body["limitations"]) & fail_codes
            else:
                assert resp.status_code in {409, 422, 503}
                assert resp.json()["error"]["code"] in fail_codes


def test_acceptance_retired_routes_and_resident_market_witness(tmp_path):
    with TestClient(_offline_app(tmp_path)) as client:
        for path in ("overview", "radar", "news?code=600519", "announcements?code=600519"):
            assert client.get(f"/api/research/intel/{path}").status_code == 404

        assert (
            client.post("/api/research/market/refresh", json={"sections": ["quotes"]}).status_code
            == 404
        )
        for path in (
            "/api/research/market/refresh/req-1",
            "/api/research/market/quotes",
            "/api/research/market/quotes/export",
            "/api/research/market/indices/catalog",
            "/api/research/market/analysis",
            "/api/research/market/financial-calendar",
        ):
            assert client.get(path).status_code == 404, path

        witness = client.get("/api/research/market")
        assert witness.status_code == 200
        payload = witness.json()
        assert set(payload) == {"inflight", "market_state"}
        assert "sections" not in payload


def test_acceptance_frontend_uses_datahub_exclusively_without_retired_routes():
    root = Path(__file__).resolve().parents[2]
    ui_dir = root / "app" / "research_web" / "ui"
    runtime_dir = root / "app" / "research_web" / "runtime"
    assert (ui_dir / "datahub-client.mjs").is_file()

    bootstrap_yml = (root / ".github" / "workflows" / "research-web-bootstrap.yml").read_text(
        encoding="utf-8"
    )
    assert "datahub-client.mjs" in bootstrap_yml

    retired_pattern = re.compile(
        r"/api/research/intel\b|/market/(?:quotes|refresh|analysis|indices/catalog|financial-calendar)\b"
    )
    for folder in (ui_dir, runtime_dir):
        for path in sorted(folder.glob("*.mjs")):
            content = path.read_text(encoding="utf-8")
            assert not retired_pattern.search(content), path.name


def test_acceptance_documentation_center_serves_all_domains_and_guides(tmp_path):
    domain_pages = [
        "reference-datahub-tools-stock.html",
        "reference-datahub-tools-fund.html",
        "reference-datahub-tools-index.html",
        "reference-datahub-tools-bond.html",
        "reference-datahub-tools-docs.html",
        "reference-datahub-tools-economic.html",
        "reference-datahub-tools-analytics.html",
        "reference-datahub-tools-derivatives.html",
        "reference-datahub-tools-industry-alt.html",
        "reference-datahub-tools-quant-factor.html",
    ]
    with TestClient(_offline_app(tmp_path)) as client:
        index_resp = client.get("/api/research/documentation/index.html?theme=light")
        assert index_resp.status_code == 200
        assert "design-weknora-datahub.html" in index_resp.text
        assert "reference-data-sources.html" in index_resp.text
        assert "reference-datahub-tools.html" in index_resp.text

        for name in ("design-weknora-datahub.html", "reference-data-sources.html"):
            resp = client.get(f"/api/research/documentation/{name}")
            assert resp.status_code == 200, name

        for page in domain_pages:
            resp = client.get(f"/api/research/documentation/{page}")
            assert resp.status_code == 200, page
            assert "reference-datahub-tools.html" in resp.text
            main_body = resp.text.split('<main id="content">', 1)[1].split("</main>", 1)[0]
            tool_links = re.findall(r'href="(reference-datahub-tools-[a-z0-9-]+\.html)"', main_body)
            assert tool_links, page
            sample_tool = next(link for link in tool_links if link not in domain_pages)
            assert client.get(f"/api/research/documentation/{sample_tool}").status_code == 200


@pytest.mark.asyncio
async def test_cls_telegraph_filters_keyword_case_insensitively_and_caps_top_k(tmp_path):
    captured_params = []

    def handler(request):
        captured_params.append(dict(request.url.params))
        return httpx.Response(
            200,
            json={
                "errno": 0,
                "data": {
                    "roll_data": [
                        {"id": 1, "ctime": 1788326831, "title": "早盘快讯", "content": "市场震荡"},
                        {
                            "id": 2,
                            "ctime": 1788326832,
                            "title": "公司动态",
                            "content": "<p>贵州MAOTAI发布公告</p>",
                        },
                        {
                            "id": 3,
                            "ctime": 1788326833,
                            "title": "maotai 跟踪",
                            "content": "白酒板块走强",
                        },
                        {
                            "id": 4,
                            "ctime": 1788326834,
                            "title": "公司动态",
                            "content": "maotai 分红方案",
                        },
                    ]
                },
            },
        )

    store = Store(tmp_path)
    sid = store.create("claw", "news-filter")["id"]
    hub = DataHub(store, transport=httpx.MockTransport(handler))
    try:
        res = await hub.execute_tool(
            sid,
            "call-news-filter",
            "get_financial_news",
            {"query": "Maotai", "limit": 10, "top_k": 2},
        )
        assert captured_params[-1]["rn"] == "100"
        assert res["status"] == "snapshot"
        assert res["row_count"] == 2
        assert [row["id"] for row in res["sample"]] == ["2", "3"]
        assert any("本地不区分大小写过滤" in msg for msg in res["limitations"])

        no_match = await hub.execute_tool(
            sid,
            "call-news-empty",
            "get_financial_news",
            {"query": "不存在关键词XYZ", "limit": 5},
        )
        assert no_match["status"] == "empty"
        assert no_match["row_count"] == 0

        pre_sliced = await hub.query(
            sid,
            "call-news-pre-slice",
            BusinessQuery(
                capability="search_news",
                source="cls",
                allow_fallback=False,
                limit_before_search=True,
                parameters={"query": "Maotai", "limit": 1},
            ),
        )
        assert captured_params[-1]["rn"] == "1"
        assert pre_sliced["status"] == "empty"
        assert pre_sliced["row_count"] == 0

        default_bq = BusinessQuery(
            capability="search_news",
            source="cls",
            allow_fallback=False,
            parameters={"query": "Maotai", "limit": 1},
        )
        pre_slice_bq = BusinessQuery(
            capability="search_news",
            source="cls",
            allow_fallback=False,
            limit_before_search=True,
            parameters={"query": "Maotai", "limit": 1},
        )
        assert "limit_before_search" not in default_bq.model_dump()
        assert default_bq.fingerprint() != pre_slice_bq.fingerprint()
    finally:
        await hub.close()


@pytest.mark.asyncio
async def test_execute_tool_and_query_system_preserve_business_source_and_forward_overrides(
    tmp_path,
):
    from datetime import UTC, datetime

    seen_queries = []
    store = Store(tmp_path)
    sid = store.create("claw", "overrides")["id"]
    hub = DataHub(store)
    try:

        async def fake_query(scope_or_sid, call_id, query, *, _system_scope=False):
            seen_queries.append((scope_or_sid, call_id, query, _system_scope))
            return {"status": "snapshot", "source": query.source, "dataset_id": "d1"}

        hub.query = fake_query  # type: ignore[method-assign]

        # When overrides omits `source`, business_query's resolved `source` (e.g. bea_archive) stays intact.
        res = await hub.execute_tool(
            sid,
            "call-econ-1",
            "get_economic_series",
            {"source": "bea_archive", "dataset": "nipa"},
            overrides={"refresh": True},
        )
        assert res["source"] == "bea_archive"
        assert seen_queries[-1][2].source == "bea_archive"
        assert seen_queries[-1][2].refresh is True

        # Explicit `as_of` and `purpose` overrides are validated and attached.
        await hub.execute_tool(
            sid,
            "call-kline-pit",
            "get_stock_kline",
            {"asset": "600519.SH", "start_date": "2025-01-02", "end_date": "2025-01-03"},
            overrides={
                "source": "wind",
                "allow_fallback": False,
                "purpose": "backtest",
                "quality": "strict",
                "as_of": "2025-01-06T00:00:00Z",
            },
        )
        q = seen_queries[-1][2]
        assert q.source == "wind"
        assert q.purpose == "backtest"
        assert q.as_of == datetime(2025, 1, 6, 0, 0, tzinfo=UTC)

        with pytest.raises(StoreError, match="覆盖字段"):
            await hub.execute_tool(
                sid,
                "call-bad-override",
                "get_stock_kline",
                {"asset": "600519.SH", "start_date": "2025-01-02", "end_date": "2025-01-03"},
                overrides={"purpose": "backtest"},
            )

        assert "cli" in SYSTEM_SCOPES
        await hub.query_system(
            "cli",
            "get_financial_news",
            {"limit": 3},
            overrides={"source": "cls", "purpose": "display", "quality": "allow_stale"},
        )
        cli_q = seen_queries[-1]
        assert cli_q[0] == "cli"
        assert cli_q[3] is True
        assert cli_q[2].source == "cls"
        assert cli_q[2].quality == "allow_stale"
    finally:
        await hub.close()


def test_internal_tool_query_forwards_overrides_and_accepts_canonical_search_activities(
    tmp_path, monkeypatch
):
    from app.research_web.datahub.routes import NativeSearchActivity

    for title in (
        "web_search",
        "search_research_reports",
        "search_announcements",
        "get_financial_news",
        "search_wechat_articles",
        "get_intel_feed",
        "datahub_search_web",
        "datahub_search_research",
    ):
        activity = NativeSearchActivity(id="a1", title=title, status="completed", detail="{}")
        assert activity.title == title

    service = ResearchService(NativeFixture(), Store(tmp_path))
    recorded = []

    async def fake_execute_tool(sid, call_id, tool_name, arguments, *, overrides=None):
        recorded.append((sid, call_id, tool_name, arguments, overrides))
        return {"status": "snapshot", "source": (overrides or {}).get("source", "auto")}

    monkeypatch.setattr(service.datahub, "execute_tool", fake_execute_tool)

    with TestClient(create_app(service)) as client:
        sid = client.post("/api/research/sessions", json={}).json()["id"]
        headers = {"X-Research-Data-Key": service.datahub.control["token"]}

        r1 = client.post(
            "/api/research/internal/data/business-query",
            headers=headers,
            json={
                "session_id": sid,
                "call_id": "c-1",
                "tool_name": "get_economic_series",
                "arguments": {"source": "bea_archive", "dataset": "nipa"},
                "refresh": True,
            },
        )
        assert r1.status_code == 200
        assert recorded[-1] == (
            sid,
            "c-1",
            "get_economic_series",
            {"source": "bea_archive", "dataset": "nipa"},
            {"refresh": True},
        )

        r2 = client.post(
            "/api/research/internal/data/business-query",
            headers=headers,
            json={
                "session_id": sid,
                "call_id": "c-2",
                "tool_name": "get_stock_kline",
                "arguments": {
                    "asset": "600519.SH",
                    "start_date": "2025-01-02",
                    "end_date": "2025-01-03",
                },
                "source": "wind",
                "allow_fallback": False,
                "purpose": "backtest",
                "quality": "strict",
                "as_of": "2025-01-06T00:00:00Z",
            },
        )
        assert r2.status_code == 200
        assert recorded[-1] == (
            sid,
            "c-2",
            "get_stock_kline",
            {"asset": "600519.SH", "start_date": "2025-01-02", "end_date": "2025-01-03"},
            {
                "source": "wind",
                "allow_fallback": False,
                "purpose": "backtest",
                "quality": "strict",
                "as_of": "2025-01-06T00:00:00Z",
            },
        )


def test_http_source_override_is_strict_and_request_scoped(tmp_path, monkeypatch):
    app = _offline_app(tmp_path)
    seen = []

    async def capture(scope, call_id, query, *, _system_scope=False):
        seen.append((scope, _system_scope, query.source, query.allow_fallback, query.refresh))
        return {"provider": query.source, "status": "complete"}

    url = "/api/research/data/tools/get_stock_kline/execute"
    args = {"asset": "600519.SH", "start_date": "2025-01-02", "end_date": "2025-01-03"}
    with TestClient(app) as client:
        sid = client.post("/api/research/sessions", json={}).json()["id"]
        monkeypatch.setattr(app.state.research.datahub, "query", capture)
        for target, scope in (({"session_id": sid}, sid), ({"scope": "cli"}, "cli")):
            body = {**target, "arguments": args}
            response = client.post(url, json={**body, "source_override": "wind", "refresh": True})
            assert response.status_code == 200, response.text
            assert response.json()["provider"] == "wind"
            assert seen[-1] == (scope, scope == "cli", "wind", False, True)
            assert client.post(url, json=body).status_code == 200
            assert seen[-1] == (scope, scope == "cli", "auto", False, False)
            conflict = client.post(
                "/api/research/data/tools/get_economic_series/execute",
                json={
                    **target,
                    "arguments": {"source": "bea_archive", "dataset": "nipa"},
                    "source_override": "wind",
                },
            )
            assert conflict.status_code == 400
            assert conflict.json()["error"]["code"] == "data_source_conflict"
        for invalid in ("", "bad-id", "auto", 42):
            assert client.post(url, json={**body, "source_override": invalid}).status_code == 422
        assert len(seen) == 4


@pytest.mark.asyncio
async def test_strict_source_rejects_mislabeled_local_or_cached_results(tmp_path):
    from types import SimpleNamespace

    hub = DataHub(Store(tmp_path))
    try:
        query = BusinessQuery(capability="trading_calendar", source="baostock")
        initial = object()
        for provider in (None, "akshare"):
            hub.local_reader = SimpleNamespace(
                read_for_business_query=lambda q, source=provider: Result(
                    provider_id=source, status="complete"
                )
            )
            assert await hub._local_store_read("cli", query, initial, system_scope=True) == (
                None,
                initial,
            )
        with pytest.raises(StoreError) as denied:
            hub._authorize_query("cli", query, cached=True, provider="akshare", system_scope=True)
        assert denied.value.code == "data_cache_source_mismatch"
    finally:
        await hub.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("route", ["local", "replay", "primary"])
async def test_auto_is_not_a_historical_source(tmp_path, monkeypatch, route):
    from types import SimpleNamespace

    hub = DataHub(Store(tmp_path))
    try:
        query = BusinessQuery(capability="market_bars", parameters={"asset": "600519.SH"})
        meta = {
            "unified_lake_hit": True,
            "local_store_sources": ["baostock", "auto"],
            "local_source_digests": {"baostock": "a" * 64, "auto": "a" * 64},
        }
        monkeypatch.setattr(hub, "source_configuration_digest", lambda _: "a" * 64)
        if route == "local":
            result = Result(provider_id="baostock", status="complete", metadata=meta)
            hub.local_reader = SimpleNamespace(read_for_business_query=lambda *a, **kw: result)
            monkeypatch.setattr(
                hub,
                "_authorize_query",
                lambda *a, **kw: pytest.fail("invalid evidence reached broker"),
            )
            assert await hub._local_store_read("cli", query, None, system_scope=True) == (
                None,
                None,
            )
        else:
            monkeypatch.setattr(
                "app.research_web.datahub.resolve",
                lambda *a, **kw: pytest.fail("invalid evidence reached broker"),
            )
            with pytest.raises(StoreError) as denied:
                hub._authorize_query(
                    "cli",
                    query,
                    cached=True,
                    provider="auto" if route == "primary" else "baostock",
                    authorization_fingerprint="a" * 64,
                    cached_metadata=meta,
                    system_scope=True,
                )
            assert denied.value.code == "data_cache_source_unknown"
    finally:
        await hub.close()


@pytest.mark.asyncio
async def test_mixed_local_sources_recheck_each_authorization(tmp_path, monkeypatch):
    from types import SimpleNamespace

    hub = DataHub(Store(tmp_path))
    try:
        query = BusinessQuery(
            capability="market_bars",
            parameters={
                "asset": "600519.SH",
                "asset_type": "stock",
                "frequency": "daily",
                "adjustment": "none",
                "start_date": "2025-01-02",
                "end_date": "2025-01-03",
            },
        )
        result = Result(
            provider_id="baostock",
            status="complete",
            metadata={"unified_lake_hit": True, "local_store_sources": ["akshare", "baostock"]},
        )
        hub.local_reader = SimpleNamespace(
            read_for_business_query=lambda q, allowed_sources=None: (
                result if allowed_sources is None else None
            )
        )
        seen = []
        original = hub._authorize_query

        def authorize(sid, q, **kwargs):
            seen.append(q.source)
            return SimpleNamespace(provider_id=q.source)

        monkeypatch.setattr(hub, "_authorize_query", authorize)
        hit, _ = await hub._local_store_read("cli", query, None, system_scope=True)
        assert hit is result and seen == ["akshare", "baostock"]
        fingerprints = result.metadata["local_source_digests"]
        monkeypatch.setattr(
            hub,
            "source_configuration_digest",
            lambda source: "revoked" if source == "akshare" else fingerprints[source],
        )
        assert await hub._local_store_read("cli", query, None, system_scope=True) == (None, None)
        monkeypatch.setattr(hub, "_authorize_query", original)
        with pytest.raises(StoreError) as denied:
            hub._authorize_query(
                "cli",
                query,
                provider="baostock",
                cached=True,
                authorization_fingerprint=fingerprints["baostock"],
                cached_metadata=result.metadata,
                system_scope=True,
            )
        assert denied.value.code == "data_cache_authorization_changed"
    finally:
        await hub.close()


@pytest.mark.asyncio
async def test_gap_stitch_requires_all_missing_dates_from_same_provider(tmp_path, monkeypatch):
    from types import SimpleNamespace

    hub = DataHub(Store(tmp_path))
    try:
        query = BusinessQuery(capability="market_bars")
        local = Result(provider_id="baostock", rows=[{"date": "2025-01-02"}])
        first, last = "2025-01-03", "2025-01-06"
        resolution = SimpleNamespace(provider_id="baostock")
        monkeypatch.setattr(hub, "_authorize_query", lambda *args, **kwargs: resolution)

        async def execute(sid, call_id, q, initial, **kwargs):
            assert q.source == "baostock" and not q.allow_fallback
            return reply, resolution

        monkeypatch.setattr(hub, "_execute_business", execute)
        rows = [{"date": first}, {"date": last}]
        for reply in (
            Result(status="empty"),
            Result(status="complete", rows=rows[:1]),
            Result(status="complete", rows=rows, provider_id="akshare"),
        ):
            assert (
                await hub._stitch_local_gaps(
                    "cli", "gap", query, local, ((first, last),), missing_dates=(first, last)
                )
                is None
            )
        reply = Result(status="complete", rows=rows, provider_id="baostock")
        result = await hub._stitch_local_gaps(
            "cli", "gap", query, local, ((first, last),), missing_dates=(first, last)
        )
        assert result.status == "complete" and len(result.rows) == 3
    finally:
        await hub.close()


@pytest.mark.asyncio
async def test_backtest_locks_resolved_source_before_storage(tmp_path, monkeypatch):
    from types import SimpleNamespace

    hub = DataHub(Store(tmp_path))
    try:
        monkeypatch.setattr(
            hub, "_authorize_query", lambda *a, **k: SimpleNamespace(provider_id="wind")
        )

        async def run(sid, call_id, q, **kwargs):
            return q

        monkeypatch.setattr(hub, "_query", run)
        query = BusinessQuery(
            capability="market_bars",
            purpose="backtest",
            as_of="2025-01-06T00:00:00Z",
            allow_fallback=True,
        )
        resolved = await hub.query("cli", "backtest-source", query, _system_scope=True)
        assert (
            resolved.source == "wind"
            and not resolved.allow_fallback
            and resolved.as_of == query.as_of
        )
        assert query.source == "auto"
        receipt = hub.snapshots.receipt("cli", "backtest-source")
        assert receipt["fingerprint"] == query.fingerprint(include_refresh=True)
        assert receipt["locked_source"] == "wind"
        hub.snapshots.receipt(
            "cli",
            "backtest-source",
            {**receipt, "status": "completed", "dataset_id": "first", "cache_hit": False},
        )
        seen = []

        def authorize(sid, request, **kwargs):
            seen.append(request.source)
            return SimpleNamespace(
                provider_id="akshare" if request.source == "auto" else request.source
            )

        monkeypatch.setattr(hub, "_authorize_query", authorize)
        monkeypatch.setattr(hub, "detail", lambda *args: {"provider": "wind"})
        monkeypatch.setattr(hub, "short", lambda sid, manifest, **kwargs: manifest)
        replay = await hub.query("cli", "backtest-source", query, _system_scope=True)
        assert replay["provider"] == "wind" and seen == ["wind", "wind"]
        with pytest.raises(StoreError):
            await hub.query(
                "cli",
                "backtest-source",
                query.model_copy(update={"source": "akshare"}),
                _system_scope=True,
            )
    finally:
        await hub.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("adjustment", ["qfq", "hfq"])
async def test_lake_adjustment_replay_authorizes_raw_baostock(tmp_path, adjustment):
    from types import SimpleNamespace

    hub = DataHub(Store(tmp_path))
    try:
        query = BusinessQuery(
            capability="market_bars",
            parameters={
                "asset": "600519.SH",
                "asset_type": "stock",
                "frequency": "daily",
                "adjustment": adjustment,
                "start_date": "2025-01-02",
                "end_date": "2025-01-03",
            },
        )
        meta = {
            "unified_lake_hit": True,
            "local_store_hit": True,
            "local_store_dataset_id": f"unified_lake.bars_daily_raw.{adjustment}",
            "local_store_sources": ["baostock"],
        }
        result = Result(provider_id="baostock", status="complete", metadata=meta)
        hub.local_reader = SimpleNamespace(
            read_for_business_query=lambda q, **kwargs: result if not kwargs else None
        )
        hit, _ = await hub._local_store_read("cli", query, None, system_scope=True)
        assert hit is result
        resolved = hub._authorize_query(
            "cli",
            query,
            cached=True,
            provider="baostock",
            cached_metadata=result.metadata,
            authorization_fingerprint=result.metadata["local_source_digests"]["baostock"],
            storage_read=True,
            system_scope=True,
        )
        assert resolved.provider_id == "baostock"
        assert query.parameters["adjustment"] == adjustment
    finally:
        await hub.close()


def test_http_wind_override_skips_akshare_calendar_on_warehouse_miss(tmp_path, monkeypatch):
    from app.research_web.datahub import providers, providers_akshare
    from app.research_web.datahub.broker import Resolution
    from app.research_web.datahub.research_warehouse import ResearchWarehouse
    from app.research_web.datahub.storage_activity import StorageRunner

    app = _offline_app(tmp_path)
    calls = []
    warehouse = ResearchWarehouse(tmp_path, keyring=None)
    monkeypatch.setattr(warehouse, "_profile", lambda: {"enabled": True})
    monkeypatch.setattr(warehouse, "_stored_calendar", lambda *args: None)
    monkeypatch.setattr(warehouse, "missing_queries", lambda *args: None)
    monkeypatch.setattr(warehouse, "ingest", lambda *args: None)

    def authorize(sid, query, **kwargs):
        return Resolution(query.source, query, [])

    async def calendar(query):
        calls.append((query.source, query.capability))
        return Result(status="failed")

    async def bars(query, **kwargs):
        calls.append((query.source, query.capability))
        return Result(
            status="complete",
            rows=[{"date": "2025-01-02", "close": 10}],
            provider_id=query.source,
        )

    with TestClient(app) as client:
        hub = app.state.research.datahub
        monkeypatch.setattr(hub, "warehouse", warehouse)
        if hub.storage_runner is None:
            monkeypatch.setattr(hub, "storage_runner", StorageRunner())
        monkeypatch.setattr(hub, "_latest_probes", lambda: {"wind": {"health": "healthy"}})
        monkeypatch.setattr(hub, "_authorize_query", authorize)
        monkeypatch.setattr(providers_akshare, "fetch", calendar)
        monkeypatch.setattr(providers, "fetch", bars)
        response = client.post(
            "/api/research/data/tools/get_stock_kline/execute",
            json={
                "session_id": client.post("/api/research/sessions", json={}).json()["id"],
                "source_override": "wind",
                "refresh": True,
                "arguments": {
                    "asset": "600519.SH",
                    "start_date": "2025-01-02",
                    "end_date": "2025-01-02",
                    "adjustment": "none",
                },
            },
        )
        assert response.status_code == 200, response.text
        assert calls == [("wind", "market_bars")]
        assert response.json()["provider"] == "wind"


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["auto", "akshare"])
async def test_warehouse_calendar_fetch_for_permitted_source(tmp_path, monkeypatch, source):
    from unittest.mock import AsyncMock, Mock

    from app.research_web.datahub import providers_akshare
    from app.research_web.datahub.research_warehouse import ResearchWarehouse

    warehouse = ResearchWarehouse(tmp_path, keyring=None)
    monkeypatch.setattr(warehouse, "_profile", lambda: {"enabled": True})
    fetch = AsyncMock(return_value=Result(status="failed"))
    monkeypatch.setattr(providers_akshare, "fetch", fetch)
    query = BusinessQuery(
        capability="market_bars",
        source=source,
        parameters={
            "asset": "600519.SH",
            "asset_type": "stock",
            "frequency": "daily",
            "adjustment": "none",
            "start_date": "2025-01-02",
            "end_date": "2025-01-02",
        },
    )
    await warehouse.prepare(
        query,
        runner=Mock(run=AsyncMock(return_value=None)),
        authorize=Mock(),
        configuration_digest=lambda _: "a" * 64,
        touch_source=Mock(),
    )
    fetch.assert_awaited_once()
    assert fetch.await_args.args[0].source == "akshare"


def test_internal_business_query_validates_capability_and_records_tool_telemetry(
    tmp_path, monkeypatch
):
    from unittest.mock import AsyncMock

    from app.research_web.datahub.contracts import BusinessQuery

    service = ResearchService(NativeFixture(), Store(tmp_path))
    monkeypatch.setattr(
        service.datahub,
        "query",
        AsyncMock(
            return_value={
                "status": "complete",
                "data_success": True,
                "source": "cls",
                "row_count": 1,
            }
        ),
    )
    with TestClient(create_app(service)) as client:
        sid = client.post("/api/research/sessions", json={}).json()["id"]
        headers = {"X-Research-Data-Key": service.datahub.control["token"]}

        ok = client.post(
            "/api/research/internal/data/business-query",
            headers=headers,
            json={
                "session_id": sid,
                "call_id": "legacy-fund-nav",
                "query": BusinessQuery(
                    capability="fund_data",
                    parameters={"dataset": "nav", "code": "000001"},
                ).model_dump(),
            },
        )
        assert ok.status_code == 200, ok.text
        assert "get_fund_kline" in service.datahub.get_tool_telemetry()

        # Unregistered capability is rejected fail-closed at DataHub boundary.
        bad = client.post(
            "/api/research/internal/data/business-query",
            headers=headers,
            json={
                "session_id": sid,
                "call_id": "bad-cap",
                "query": {
                    "capability": "raw_bypass_storage",
                    "source": "auto",
                    "parameters": {},
                },
            },
        )
        assert bad.status_code == 422
