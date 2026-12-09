"""Unit tests for Guosheng Securities GSDatabase official OpenAPI provider and 4 business tools."""

from __future__ import annotations

import json

import httpx
import pytest

from app.research_web.datahub.broker import resolve
from app.research_web.datahub.catalog import build_catalog
from app.research_web.datahub.connections import MySQLConnectionStore
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.domains import DOMAINS, domain
from app.research_web.datahub.providers import ProviderError
from app.research_web.datahub.providers_gsdatabase import (
    clear_token_cache,
    fetch,
    probe,
)
from app.research_web.datahub.task_contracts import (
    TASKS,
    business_query,
    describe_business_tool,
    tool_availability_detail,
)


class _MemoryKeyring:
    def __init__(self) -> None:
        self.values: dict[tuple[str, str], str] = {}

    def get_password(self, service: str, account: str) -> str | None:
        return self.values.get((service, account))

    def set_password(self, service: str, account: str, secret: str) -> None:
        self.values[(service, account)] = secret

    def delete_password(self, service: str, account: str) -> None:
        self.values.pop((service, account), None)


def _make_store(tmp_path) -> MySQLConnectionStore:
    store = MySQLConnectionStore(tmp_path, keyring_backend=_MemoryKeyring())
    status = store.save_source(
        "gsdatabase",
        {"accounts": [{"id": "default", "username": "test_user", "password": "test_secret"}]},
    )
    assert status["configured"] is True
    assert status["secret_configured"] is True
    assert status["restart_required"] is False
    return store


def test_gsdatabase_tools_contracts_availability_and_broker_resolution():
    assert len(DOMAINS) == 10
    quant = domain("quant_factor_data")
    assert len(quant.tools) == 5
    for tool_name in quant.tools:
        assert tool_name in TASKS
        assert describe_business_tool(tool_name)["domain_id"] == "quant_factor_data"
        detail = tool_availability_detail(tool_name)
        assert detail["status"] == "credential_required"
        assert set(detail["implemented_sources"]) == {"gsdatabase", "mysql"}

    assert describe_business_tool("get_macro_allocation_signals")["domain_id"] == "economic_data"

    _, q_fac = business_query(
        "get_quant_factor_values",
        {
            "request_id": "gs-fac-1",
            "view": "alpha_factor",
            "schema_name": "orderbook_env_rolling",
            "factor_name": "orderbook_env_rolling_综合",
        },
    )
    assert (q_fac.capability, q_fac.source) == ("quant_factor_data", "gsdatabase")
    assert q_fac.parameters["dataset"] == "gs_factors"

    _, q_port = business_query(
        "get_quant_portfolios_signals",
        {
            "request_id": "gs-port-1",
            "view": "portfolio_holdings",
            "portfolio_name": "fc_8811600100",
            "universe": "沪深300_默认",
        },
    )
    assert (q_port.capability, q_port.source) == ("quant_factor_data", "gsdatabase")
    assert q_port.parameters["dataset"] == "gs_portfolios"

    _, q_rot = business_query(
        "get_quant_portfolios_signals",
        {"request_id": "gs-rot-1", "view": "industry", "industry_type": "citic"},
    )
    assert (q_rot.capability, q_rot.source) == ("quant_factor_data", "gsdatabase")
    assert q_rot.parameters["dataset"] == "gs_rotation"

    _, q_mac = business_query(
        "get_macro_allocation_signals",
        {"request_id": "gs-mac-1", "view": "six_cycle"},
    )
    assert (q_mac.capability, q_mac.source) == ("quant_factor_data", "gsdatabase")
    assert q_mac.parameters["dataset"] == "gs_macro"

    ready_status = {
        "gsdatabase": {
            "configured": True,
            "secret_configured": True,
            "credential_store_available": True,
        }
    }
    catalog = build_catalog(environ={}, connection_statuses=ready_status)
    gs_source = next(s for s in catalog["sources"] if s["id"] == "gsdatabase")
    assert gs_source["readiness"]["callable"] is True

    res = resolve(q_fac, environ={}, connection_statuses=ready_status)
    assert res.provider_id == "gsdatabase"


@pytest.mark.asyncio
async def test_gsdatabase_provider_all_four_datasets_and_probe(tmp_path):
    clear_token_cache()
    store = _make_store(tmp_path)
    seen_paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        seen_paths.append(path)
        if path == "/api/auth/login":
            body = json.loads(request.content.decode("utf-8"))
            assert body["username"] == "test_user"
            return httpx.Response(200, json={"token": "tok-123", "username": "test_user"})
        assert request.headers.get("Authorization") == "Bearer tok-123"
        if path == "/api/auth/me":
            return httpx.Response(200, json={"username": "test_user", "company": "华安基金"})
        if path == "/api/v1/catalog":
            return httpx.Response(
                200, json={"code": 0, "data": {"datasets": [{"id": "factor_list"}]}}
            )
        if path.startswith("/api/datasets/") and path.endswith("/dates"):
            return httpx.Response(200, json={"dates": ["20261205", "20261208"]})
        if path == "/api/v1/data/alpha_factor":
            assert request.url.params.get("start_date") == "20261208"
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "fields": ["date", "symbol", "value"],
                        "items": [["20261208", "000001.SZ", 0.543]],
                        "has_more": False,
                    },
                },
            )
        if path == "/api/v1/data/fund_portfolio_holdings":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "fields": ["date", "symbol", "weight", "name"],
                        "items": [["20261204", "159209.SZ", 0.1, "招商中证全指红利质量ETF"]],
                        "has_more": False,
                    },
                },
            )
        if path == "/api/v1/data/macro_industry_rotation":
            assert request.url.params.get("industry_type") == "citic"
            assert request.url.params.get("trade_date") == "20261208"
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "fields": ["date", "industry_type", "industry", "industry_name"],
                        "items": [["20261208", "citic", "zx_elec", "电子"]],
                        "has_more": False,
                    },
                },
            )
        if path == "/api/macro/multi_asset/latest":
            return httpx.Response(
                200,
                json={
                    "as_of": "2026-12-04",
                    "rows": [
                        {
                            "entity_key": "combined",
                            "display_name": "生息+弹性+避险策略",
                            "category": "strategy",
                            "code": "",
                            "values": {
                                "nav": {"value": 4.38, "date": "2026-12-04", "chg_1w": 0.01}
                            },
                        }
                    ],
                },
            )
        raise AssertionError(f"Unexpected path: {path}")

    transport = httpx.MockTransport(handler)

    probe_res = await probe(transport=transport, connections=store)
    assert probe_res["health"] == "healthy"
    assert probe_res["details"]["dataset_count"] == 1

    r_fac = await fetch(
        BusinessQuery(
            capability="quant_factor_data",
            source="gsdatabase",
            parameters={
                "dataset": "gs_factors",
                "view": "alpha_factor",
                "schema_name": "orderbook_env_rolling",
                "factor_name": "orderbook_env_rolling_综合",
                "limit": 5,
            },
        ),
        transport=transport,
        connections=store,
    )
    assert r_fac.status == "complete"
    assert r_fac.rows[0]["symbol"] == "000001.SZ"

    r_port = await fetch(
        BusinessQuery(
            capability="quant_factor_data",
            source="gsdatabase",
            parameters={
                "dataset": "gs_portfolios",
                "view": "fund_portfolio_holdings",
                "portfolio_name": "ETF资金流轮动",
                "universe": "ETF资金流轮动_TOP10",
                "limit": 5,
            },
        ),
        transport=transport,
        connections=store,
    )
    assert r_port.rows[0]["symbol"] == "159209.SZ"

    r_rot = await fetch(
        BusinessQuery(
            capability="quant_factor_data",
            source="gsdatabase",
            parameters={"dataset": "gs_rotation", "view": "industry", "industry_type": "citic"},
        ),
        transport=transport,
        connections=store,
    )
    assert r_rot.rows[0]["industry_name"] == "电子"

    r_mac = await fetch(
        BusinessQuery(
            capability="quant_factor_data",
            source="gsdatabase",
            parameters={"dataset": "gs_macro", "view": "multi_asset"},
        ),
        transport=transport,
        connections=store,
    )
    assert r_mac.rows[0]["nav"] == 4.38
    assert r_mac.as_of == "2026-12-04"

    # Fail-closed on backtest/PIT requests
    with pytest.raises(ProviderError, match="pit_not_certified"):
        await fetch(
            BusinessQuery(
                capability="quant_factor_data",
                source="gsdatabase",
                purpose="backtest",
                as_of="2026-12-01T15:00:00+08:00",
                parameters={"dataset": "gs_macro", "view": "multi_asset"},
            ),
            transport=transport,
            connections=store,
        )

    # Token cached across requests (only 1 login call)
    assert seen_paths.count("/api/auth/login") == 1
