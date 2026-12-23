"""Static full-source catalog, manual probes and business routing."""

import asyncio
import re
import sys
import threading
from datetime import date, datetime, timedelta
from importlib import import_module
from types import ModuleType

import httpx
import pytest
from fastapi.testclient import TestClient
from test_api import NativeFixture

from app.research_web.datahub import BusinessQuery, DataHub
from app.research_web.datahub.catalog import build_catalog
from app.research_web.datahub.external_sources import EXTERNAL_SOURCES
from app.research_web.main import create_app
from app.research_web.service import ResearchService
from app.research_web.store import Store, StoreError


def test_all_catalog_sources_project_into_connection_center(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from app.research_web.datahub import connections

    monkeypatch.setattr(connections.os, "environ", {})
    monkeypatch.setattr(
        connections,
        "default_credential_backend",
        lambda: SimpleNamespace(get_password=lambda *_args: None),
    )
    hub = DataHub(Store(tmp_path))
    center = hub.connection_center()
    catalog_ids = {source["id"] for source in hub.catalog()["sources"]}
    assert {source["id"] for source in center["sources"]} == catalog_ids
    grouped = [source for group in center["groups"] for source in group["items"]]
    assert len(grouped) == len(set(grouped))
    assert set(grouped) == catalog_ids
    archived = next(source for source in center["sources"] if source["id"] == "bea_archive")
    assert archived["group"] == "public"
    assert archived["configuration_supported"] is False


def test_web_search_without_configured_provider_is_unavailable_and_bing_not_integrated():
    from app.research_web.datahub.broker import resolve

    with pytest.raises(StoreError) as caught_bing:
        resolve(
            BusinessQuery(capability="search_web", source="bing", parameters={"query": "CSV"}),
            environ={},
        )
    assert caught_bing.value.code == "data_capability_not_integrated"
    assert caught_bing.value.status == 503

    for source in ("auto", "tavily", "bocha"):
        with pytest.raises(StoreError) as caught:
            resolve(
                BusinessQuery(capability="search_web", source=source, parameters={"query": "CSV"}),
                environ={},
                connection_statuses={},
            )
        assert caught.value.code == "data_capability_unavailable"
        assert caught.value.status == 503


def test_integrated_provider_missing_configuration_is_unavailable():
    from app.research_web.datahub.broker import resolve

    with pytest.raises(StoreError) as caught:
        resolve(
            BusinessQuery(capability="database_schema", source="mysql", parameters={}),
            environ={},
            connection_statuses={},
        )
    assert caught.value.code == "data_capability_unavailable"
    assert caught.value.status == 503


def test_catalog_contains_all_declared_sources_without_constructing_connectors(
    monkeypatch,
    tmp_path,
):
    import app.research_web.datahub.catalog as module

    monkeypatch.setattr(module, "CNSTOCK_ARCHIVE", tmp_path / "missing.db")
    monkeypatch.setattr(module.os, "environ", {})
    monkeypatch.setattr(module, "find_spec", lambda name: object() if name == "akshare" else None)
    catalog = build_catalog()
    assert catalog["summary"] == {
        "capabilities": 23,
        "sources": 28 + len(EXTERNAL_SOURCES),
        "callable_sources": 73,
        "needs_configuration": 19,
        "unavailable": 0,
    }
    ids = {source["id"] for source in catalog["sources"]}
    assert ids == {
        "bea_archive",
        "wind",
        "tinysoft",
        "ifind",
        "akshare",
        "baostock",
        "openbb",
        "tushare",
        "yahoo",
        "chinastock",
        "local_cache",
        "csindex",
        "szse",
        "cninfo",
        "cls",
        "cnstock",
        "zhiqiu_reports",
        "zhiqiu_wechat",
        "zhiqiu_transcript",
        "gsdatabase",
        "eastmoney_fund",
        "eastmoney_market",
        "global_indices",
        "tavily",
        "bocha",
        "bing",
        "mysql",
        "ext_registry",
        *EXTERNAL_SOURCES,
    }
    assert all(source["readiness"]["code_exists"] for source in catalog["sources"])
    assert {source["id"] for source in catalog["sources"] if source["readiness"]["callable"]} == {
        "bea_archive",
        "akshare",
        "cls",
        "eastmoney_fund",
        "eastmoney_market",
        "global_indices",
        "ext_registry",
        *[
            sid
            for sid, item in EXTERNAL_SOURCES.items()
            if any(
                not endpoint.get("auth") and not endpoint.get("specialAuth")
                for endpoint in item.get("endpoints", [])
            )
        ],
    }
    assert len(catalog["business_domains"]) == 10
    assert {item["id"]: item["status"] for item in catalog["business_domains"]} == {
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
    wind = next(source for source in catalog["sources"] if source["id"] == "wind")
    assert wind["readiness"]["integration_completed"] is True
    assert wind["readiness"]["callable"] is False
    tinysoft = next(source for source in catalog["sources"] if source["id"] == "tinysoft")
    assert tinysoft["readiness"]["integration_completed"] is True
    assert tinysoft["readiness"]["dependency_ready"] is False
    assert tinysoft["readiness"]["integration_state"] == "blocked_config"
    assert tinysoft["readiness"]["callable"] is False
    fund = next(cap for cap in catalog["capabilities"] if cap["id"] == "fund_data")
    assert fund["tool_id"] == "get_fund_detail"
    assert "get_fund_detail" in fund["canonical_tools"]
    assert len(fund["canonical_tools"]) == 3
    assert fund["source_count"] == 4 and fund["callable_source_count"] == 1
    tinysoft_bindings = {
        row["capability_id"]: row["implemented"]
        for row in catalog["bindings"]
        if row["source_id"] == "tinysoft"
    }
    assert {key for key, implemented in tinysoft_bindings.items() if implemented} == {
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
    assert tinysoft_bindings["fund_data"] is False
    akshare_bindings = {
        row["capability_id"]: row["implemented"]
        for row in catalog["bindings"]
        if row["source_id"] == "akshare"
    }
    assert {key for key, implemented in akshare_bindings.items() if implemented} == {
        "factor_macro",
        "search_assets",
        "trading_calendar",
        "market_bars",
        "market_snapshot",
        "financials",
        "market_activity",
    }
    mysql = next(source for source in catalog["sources"] if source["id"] == "mysql")
    assert mysql["name"] == "用户 MySQL 数据库"
    assert mysql["readiness"]["integration_state"] == "blocked_config"
    assert {
        item["id"]: item["tool_id"]
        for item in catalog["capabilities"]
        if item["id"] in {"database_schema", "table_query"}
    } == {"database_schema": "get_database_schema", "table_query": "query_database_table"}
    assert sum(len(item["canonical_tools"]) for item in catalog["capabilities"]) == 48


def test_provider_deadlines_are_unified_below_bridge_timeout():
    import app.research_web.datahub.providers_akshare as akshare_provider
    import app.research_web.datahub.providers_cjpy as tinysoft_provider
    from app.research_web.datahub import PROBE_TIMEOUT

    assert akshare_provider.DEADLINE == tinysoft_provider.DEADLINE == 15
    assert akshare_provider.PROBE_DEADLINE < PROBE_TIMEOUT
    assert akshare_provider.DEADLINE < 22


def test_mysql_tools_become_callable_only_with_local_profile_secret_and_dependencies(monkeypatch):
    import app.research_web.datahub.catalog as module

    monkeypatch.setattr(
        module, "find_spec", lambda name: object() if name in {"pymysql", "keyring"} else None
    )
    status = {
        "configured": True,
        "secret_configured": True,
        "credential_store_available": True,
    }
    catalog = build_catalog(environ={}, mysql_status=status)
    mysql = next(source for source in catalog["sources"] if source["id"] == "mysql")
    assert mysql["readiness"]["integration_state"] == "ready"
    assert mysql["readiness"]["callable"] is True
    capabilities = {item["id"]: item for item in catalog["capabilities"]}
    assert capabilities["database_schema"]["callable_source_count"] == 1
    assert capabilities["table_query"]["callable_source_count"] == 1

    blocked = build_catalog(
        environ={}, mysql_status={**status, "credential_store_available": False}
    )
    source = next(item for item in blocked["sources"] if item["id"] == "mysql")
    assert source["readiness"]["callable"] is False
    assert source["readiness"]["integration_state"] == "blocked_config"

    missing_secret = build_catalog(
        environ={},
        mysql_status={
            "configured": True,
            "secret_configured": False,
            "credential_store_available": True,
        },
    )
    source = next(item for item in missing_secret["sources"] if item["id"] == "mysql")
    assert source["readiness"]["callable"] is False
    assert source["readiness"]["integration_state"] == "blocked_config"


def test_tinysoft_rejects_the_public_cjpy_version_with_a_specific_failure(monkeypatch):
    import app.research_web.datahub.catalog as module

    monkeypatch.setattr(
        module,
        "find_spec",
        lambda name: object() if name in {"cjpy", "requests", "urllib3"} else None,
    )
    monkeypatch.setattr(
        module.importlib_metadata,
        "version",
        lambda name: "0.3.6" if name == "cjpy" else "1.0.0",
    )

    catalog = build_catalog(
        environ={},
        connection_statuses={
            "tinysoft": {
                "configured": True,
                "secret_configured": True,
                "credential_store_available": True,
            }
        },
    )
    source = next(item for item in catalog["sources"] if item["id"] == "tinysoft")

    assert source["readiness"]["dependency_ready"] is False
    assert source["readiness"]["integration_state"] == "blocked_dependency"
    assert source["readiness"]["failure_code"] == "dependency_version_mismatch"
    assert source["readiness"]["callable"] is False


def test_tinysoft_requires_the_cjpy_transport_dependencies(monkeypatch):
    import app.research_web.datahub.catalog as module

    monkeypatch.setattr(
        module,
        "find_spec",
        lambda name: object() if name in {"cjpy", "requests"} else None,
    )
    monkeypatch.setattr(module.importlib_metadata, "version", lambda _name: "0.5.2")

    catalog = build_catalog(
        environ={},
        connection_statuses={
            "tinysoft": {
                "configured": True,
                "secret_configured": True,
                "credential_store_available": True,
            }
        },
    )
    source = next(item for item in catalog["sources"] if item["id"] == "tinysoft")

    assert source["readiness"]["dependency_ready"] is False
    assert source["readiness"]["failure_code"] == "blocked_dependency"


def test_tinysoft_accepts_only_the_complete_052_dependency_set(monkeypatch):
    import app.research_web.datahub.catalog as module

    monkeypatch.setattr(
        module,
        "find_spec",
        lambda name: object() if name in {"cjpy", "requests", "urllib3"} else None,
    )
    monkeypatch.setattr(module.importlib_metadata, "version", lambda _name: "0.5.2")

    catalog = build_catalog(
        environ={},
        connection_statuses={
            "tinysoft": {
                "configured": True,
                "secret_configured": True,
                "credential_store_available": True,
            }
        },
    )
    source = next(item for item in catalog["sources"] if item["id"] == "tinysoft")

    assert source["readiness"]["dependency_ready"] is True
    assert source["readiness"]["integration_state"] == "ready"
    assert source["readiness"]["failure_code"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("module_name", "entrypoint", "capability"),
    [
        ("app.research_web.datahub.providers_akshare", "_invoke", "search_assets"),
        ("app.research_web.datahub.providers_cjpy", "_sync_query", "search_assets"),
    ],
)
async def test_provider_timeout_is_bounded_busy_then_recovers(
    monkeypatch, module_name, entrypoint, capability
):
    provider = import_module(module_name)
    started = threading.Event()
    release = threading.Event()
    invoke_count = 0

    class EmptyFrame:
        def to_dict(self, orient):
            assert orient == "records"
            return []

    def blocking_query(*_args, **_kwargs):
        nonlocal invoke_count
        invoke_count += 1
        if invoke_count == 1:
            started.set()
            release.wait(timeout=1)
        if module_name.endswith("providers_akshare"):
            return EmptyFrame(), lambda rows, _query: rows
        return []

    monkeypatch.setattr(provider, "DEADLINE", 0.005)
    monkeypatch.setattr(provider, entrypoint, blocking_query)
    first = await provider.fetch(
        BusinessQuery(capability=capability, source="auto", parameters={"query": ""})
    )
    assert started.is_set()
    assert first.status == "failed"
    assert "deadline" in first.limitations

    second = await provider.fetch(
        BusinessQuery(capability=capability, source="auto", parameters={"query": ""})
    )
    assert second.status == "failed"
    assert "provider_busy" in second.limitations
    assert invoke_count == 1

    release.set()
    monkeypatch.setattr(provider, "DEADLINE", 0.2)
    for _ in range(50):
        await asyncio.sleep(0.005)
        recovered = await provider.fetch(
            BusinessQuery(capability=capability, source="auto", parameters={"query": ""})
        )
        if "provider_busy" not in recovered.limitations:
            break
    assert recovered.status == "empty"
    assert invoke_count == 2


@pytest.mark.asyncio
async def test_akshare_provider_normalizes_business_data_without_legacy_run(
    monkeypatch,
):
    import pandas as pd

    import app.research_web.datahub.providers_akshare as provider

    package = ModuleType("akshare")
    package.stock_zh_a_daily = lambda **kwargs: pd.DataFrame(
        [
            {
                "日期": "2026-09-04",
                "开盘": 10.0,
                "收盘": 10.5,
                "最高": 10.8,
                "最低": 9.9,
                "成交量": 1000,
                "成交额": 10500,
                "换手率": 1.2,
            }
        ]
    )
    monkeypatch.setitem(sys.modules, "akshare", package)
    monkeypatch.setattr(provider, "_invoke", provider.invoke_public)
    result = await provider.fetch(
        BusinessQuery(
            capability="market_bars",
            source="akshare",
            parameters={
                "asset": "600519.SH",
                "start_date": "2026-09-01",
                "end_date": "2026-09-05",
                "frequency": "daily",
                "adjustment": "qfq",
            },
        )
    )
    assert result.status == "complete"
    assert result.provider_id == "akshare"
    assert result.rows == [
        {
            "asset": "600519.SH",
            "date": "2026-09-04",
            "open": 10.0,
            "close": 10.5,
            "high": 10.8,
            "low": 9.9,
            "volume": 1000.0,
            "turnover": 10500.0,
            "turnover_rate_pct": 1.2,
        }
    ]
    assert result.fields["close"] == {"unit": "currency_per_share", "currency": "CNY"}


@pytest.mark.asyncio
async def test_akshare_financials_normalize_boolean_missing_sentinels(monkeypatch):
    import pandas as pd

    import app.research_web.datahub.providers_akshare as provider

    package = ModuleType("akshare")
    package.stock_financial_abstract_ths = lambda **kwargs: pd.DataFrame(
        [
            {
                "报告期": "1998-12-31",
                "净利润": "1.47亿",
                "净利润同比增长率": False,
                "扣非净利润": True,
            }
        ]
    )
    monkeypatch.setitem(sys.modules, "akshare", package)
    monkeypatch.setattr(provider, "_invoke", provider.invoke_public)

    result = await provider.fetch(
        BusinessQuery(
            capability="financials",
            source="akshare",
            parameters={"asset": "600519", "statements": ["indicators"], "periods": 8},
        )
    )

    assert result.status == "complete"
    assert result.rows == [
        {
            "asset": "600519",
            "报告期": "1998-12-31",
            "净利润": "1.47亿",
            "净利润同比增长率": None,
            "扣非净利润": None,
            "report_period": "1998-12-31",
            "revenue": None,
            "net_profit": 147000000.0,
            "roe": None,
            "gross_profit_margin": None,
        }
    ]
    assert (
        provider._normalize_generic(
            [{"provider_boolean": False}],
            BusinessQuery(
                capability="market_activity",
                source="akshare",
                parameters={"asset": "600519", "dataset": "fund_flow"},
            ),
        )[0]["provider_boolean"]
        is False
    )


@pytest.mark.asyncio
async def test_akshare_provider_sanitizes_unexpected_transport_failure(monkeypatch):
    import app.research_web.datahub.providers_akshare as provider

    monkeypatch.setattr(provider, "_invoke", lambda query: (_ for _ in ()).throw(OSError("secret")))
    result = await provider.fetch(
        BusinessQuery(
            capability="search_assets",
            source="akshare",
            parameters={"query": ""},
        )
    )
    assert result.status == "failed"
    assert result.limitations[-1] == "vendor_unreachable"
    assert "secret" not in str(result.limitations)


@pytest.mark.asyncio
async def test_akshare_probe_uses_lightweight_remote_trade_calendar(monkeypatch):
    import app.research_web.datahub.providers_akshare as provider

    calls = []
    package = ModuleType("akshare")

    async def fetch_probe_payload():
        calls.append(provider.PROBE_URL)
        return b'var datelist="fixture";var KLC_TD_SH=datelist;'

    monkeypatch.setitem(sys.modules, "akshare", package)
    monkeypatch.setattr(provider, "_invoke", provider.invoke_public)
    monkeypatch.setattr(provider, "_fetch_probe_payload", fetch_probe_payload)

    result = await provider.probe()

    assert result == {"health": "healthy", "failure_code": None}
    assert calls == [provider.PROBE_URL]


@pytest.mark.asyncio
async def test_akshare_probe_preserves_safe_provider_failure_code(monkeypatch):
    import app.research_web.datahub.providers_akshare as provider

    async def blocked_dependency():
        raise provider.ProviderError("blocked_dependency")

    monkeypatch.setattr(provider, "_probe_remote", blocked_dependency)

    assert await provider.probe() == {
        "health": "unavailable",
        "failure_code": "blocked_dependency",
    }


@pytest.mark.asyncio
async def test_akshare_probe_deadline_cancels_stream_and_releases_shared_capacity(monkeypatch):
    import app.research_web.datahub.providers_akshare as provider

    started = asyncio.Event()

    async def blocked_probe():
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(provider, "_probe_remote", blocked_probe)
    monkeypatch.setattr(provider, "PROBE_DEADLINE", 0.2)
    first_probe = asyncio.create_task(provider.probe())
    await asyncio.wait_for(started.wait(), timeout=1)

    busy_query = await provider.fetch(
        BusinessQuery(capability="search_assets", source="akshare", parameters={})
    )
    assert busy_query.status == "failed"
    assert busy_query.limitations[-1] == "provider_busy"
    assert await first_probe == {"health": "unavailable", "failure_code": "deadline"}

    assert provider._CAPACITY.acquire(blocking=False)
    provider._CAPACITY.release()


def test_business_query_rejects_provider_escape_hatches():
    for parameters in (
        {"url": "https://evil.test"},
        {"headers": {"Authorization": "secret"}},
        {"module": "os"},
        {"path": "/etc/passwd"},
        {"api_key": "secret"},
    ):
        with pytest.raises(ValueError):
            BusinessQuery(capability="search_news", parameters=parameters)
    with pytest.raises(ValueError):
        BusinessQuery(capability="search_news", source="../../evil")
    with pytest.raises(ValueError):
        BusinessQuery(capability="search_news", parameters={"asset": "000001.SZ"})


@pytest.mark.asyncio
async def test_tinysoft_provider_uses_business_contract_without_legacy_lifecycle(
    monkeypatch,
):
    import app.research_web.datahub.providers_cjpy as provider

    package = ModuleType("cjpy")
    base = ModuleType("cjpy.base")

    class Client:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        def _create_session(self):
            return type("Session", (), {"trust_env": True})()

    base.CjClient = Client
    package.base = base
    package.get_market_data = lambda **kwargs: [
        {"证券代码": kwargs["code"], "日期": "2026-09-04", "收盘价": 12.3}
    ]
    monkeypatch.setitem(sys.modules, "cjpy", package)
    monkeypatch.setitem(sys.modules, "cjpy.base", base)
    monkeypatch.setenv("CJ_KEY", "fixture-key")
    result = await provider.fetch(
        BusinessQuery(
            capability="market_bars",
            source="tinysoft",
            parameters={
                "asset": "600000.SH",
                "start_date": "2026-09-01",
                "end_date": "2026-09-04",
            },
        )
    )
    assert result.status == "complete"
    assert result.provider_id == "tinysoft"
    assert result.rows == [{"证券代码": "SH600000", "日期": "2026-09-04", "收盘价": 12.3}]
    assert result.fields["收盘价"] == {"unit": None, "currency": None}
    assert all("fixture-key" not in item.decode() for item in result.raw)


@pytest.mark.asyncio
async def test_tinysoft_snapshot_supplies_a_recent_vendor_date_window(monkeypatch):
    import app.research_web.datahub.providers_cjpy as provider

    package = ModuleType("cjpy")
    base = ModuleType("cjpy.base")
    captured = {}

    class Client:
        def __init__(self, **_kwargs):
            pass

        def _create_session(self):
            return type("Session", (), {"trust_env": True})()

    def market_data(**kwargs):
        captured.update(kwargs)
        return [{"close": 1}, {"close": 2}]

    base.CjClient = Client
    package.base = base
    package.get_market_data = market_data
    monkeypatch.setitem(sys.modules, "cjpy", package)
    monkeypatch.setitem(sys.modules, "cjpy.base", base)

    result = await provider.fetch(
        BusinessQuery(
            capability="market_snapshot",
            source="tinysoft",
            parameters={"assets": ["600000.SH"]},
        ),
        token="fixture-key",
    )

    assert result.status == "complete"
    assert result.rows == [{"close": 2}]
    assert re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", captured["start"])
    assert re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", captured["end"])
    assert date.fromisoformat(captured["end"]) - date.fromisoformat(captured["start"]) == timedelta(
        days=14
    )
    assert date.fromisoformat(captured["end"]) == datetime.now(provider.SHANGHAI_TZ).date()


@pytest.mark.parametrize(
    "parameters",
    [
        {"start_date": "2026-02-30", "end_date": "2026-03-01"},
        {"start_date": "2026-03-02", "end_date": "2026-03-01"},
    ],
)
def test_tinysoft_rejects_invalid_or_reversed_date_ranges(parameters):
    import app.research_web.datahub.providers_cjpy as provider

    with pytest.raises(provider.ProviderError, match="invalid_date_range"):
        provider._required_date_range(parameters)


@pytest.mark.asyncio
async def test_tinysoft_missing_key_is_safe_blocked_config(monkeypatch):
    import app.research_web.datahub.providers_cjpy as provider

    monkeypatch.delenv("CJ_KEY", raising=False)
    result = await provider.fetch(
        BusinessQuery(capability="search_assets", source="tinysoft", parameters={"query": ""})
    )
    assert result.status == "failed"
    assert result.limitations == ["blocked_config"]


@pytest.mark.asyncio
async def test_tinysoft_vendor_errors_are_classified_without_leaking_details(monkeypatch):
    import app.research_web.datahub.providers_cjpy as provider

    class CjRequestError(Exception):
        pass

    monkeypatch.setattr(
        provider,
        "_sync_query",
        lambda *_args: (_ for _ in ()).throw(
            CjRequestError("HTTP 401 response contains secret-token")
        ),
    )
    result = await provider.fetch(
        BusinessQuery(capability="search_assets", source="tinysoft", parameters={}),
        token="secret-token",
    )

    assert result.status == "failed"
    assert result.limitations == ["vendor_auth_failed"]
    assert "secret-token" not in str(result.limitations)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "vendor_row",
    [
        {"debug": "Bearer secret-token"},
        {"Bearer secret-token": "debug"},
        {"nested": {"Bearer secret-token": "debug"}},
    ],
)
async def test_tinysoft_rejects_token_reflected_by_successful_vendor_response(
    monkeypatch, vendor_row
):
    import app.research_web.datahub.providers_cjpy as provider

    package = ModuleType("cjpy")
    base = ModuleType("cjpy.base")

    class Client:
        def __init__(self, **_kwargs):
            pass

        def _create_session(self):
            return type("Session", (), {"trust_env": True})()

    base.CjClient = Client
    package.base = base
    package.get_stocks = lambda **_kwargs: [vendor_row]
    monkeypatch.setitem(sys.modules, "cjpy", package)
    monkeypatch.setitem(sys.modules, "cjpy.base", base)

    result = await provider.fetch(
        BusinessQuery(capability="search_assets", source="tinysoft", parameters={}),
        token="secret-token",
    )

    assert result.status == "failed"
    assert result.limitations == ["credential_reflection"]
    assert result.rows == []
    assert result.raw == []


@pytest.mark.asyncio
async def test_business_query_routes_only_integrated_sources_and_snapshots(tmp_path):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(
            200,
            json={
                "errno": 0,
                "data": {
                    "roll_data": [
                        {"id": 123, "ctime": 1788326831, "content": "基金新闻"},
                        {"id": 124, "ctime": 1788326830, "content": "其他电报"},
                    ]
                },
            },
        )

    store = Store(tmp_path)
    sid = store.create("claw", "catalog")["id"]
    hub = DataHub(store, transport=httpx.MockTransport(respond))
    result = await hub.query(
        sid,
        "business-news",
        BusinessQuery(
            capability="search_news",
            parameters={"query": "基金", "limit": 2},
        ),
    )
    assert result["provider"] == "cls"
    assert result["capability"] == "search_news"
    assert result["row_count"] == 1
    assert result["attempted_sources"] == [{"source": "cls", "status": "selected", "reason": None}]
    assert len(calls) == 1
    with pytest.raises(StoreError, match="指定来源不支持"):
        await hub.query(
            sid,
            "bad-source",
            BusinessQuery(capability="search_news", source="wind", parameters={}),
        )
    with pytest.raises(StoreError, match="口径"):
        await hub.query(
            sid,
            "not-integrated",
            BusinessQuery(
                capability="factor_macro", source="akshare", parameters={"series": "CPI"}
            ),
        )
    await hub.close()


def test_catalog_api_and_manual_probe_are_idempotent_and_sanitized(tmp_path, monkeypatch):
    from test_mcp_runtime_integration import FakeKeyring

    from app.research_web.credential_backend import CredentialBackendError, SystemKeyringBackend

    def unavailable(*_args, **_kwargs):
        raise CredentialBackendError("credential_store_unavailable")

    for operation in ("get_password", "set_password", "delete_password"):
        monkeypatch.setattr(SystemKeyringBackend, operation, unavailable)
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path), mcp_keyring_backend=FakeKeyring())
    external = []

    def respond(request):
        external.append(request.url.host)
        return httpx.Response(
            200,
            json={
                "errno": 0,
                "data": {"roll_data": [{"id": 123, "ctime": 1788326831, "content": "news"}]},
            },
        )

    service.datahub.transport = httpx.MockTransport(respond)
    with TestClient(create_app(service)) as client:
        catalog = client.get("/api/research/data/catalog")
        assert catalog.status_code == 200
        assert external == []
        news = client.get("/api/research/data/capabilities/search_news").json()
        assert news["source_count"] == 9
        assert [
            item["datasets"] for item in news["bindings"] if item["source_id"] == "cnstock"
        ] == [["all", "news", "flash"]]
        assert client.get("/api/research/data/sources/cls").json()["bindings"]
        headers = {"Idempotency-Key": "probe-cls-0001"}
        first = client.post("/api/research/data/sources/cls/probes", headers=headers)
        second = client.post("/api/research/data/sources/cls/probes", headers=headers)
        assert first.status_code == 202
        assert first.json()["id"] == second.json()["id"]
        probe_id = first.json()["id"]
        for _ in range(100):
            value = client.get(f"/api/research/data/probes/{probe_id}").json()
            if value["status"] == "completed":
                break
            asyncio.run(asyncio.sleep(0.01))
        assert value["health"] == "healthy"
        assert value["failure_code"] is None
        assert len(external) == 1 and external[0] == "www.cls.cn"
        serialized = str(value)
        assert "token" not in serialized and "roll_data" not in serialized


def test_probe_for_unconfigured_wind_source_never_touches_network(tmp_path):
    calls = []
    hub = DataHub(
        Store(tmp_path),
        transport=httpx.MockTransport(lambda request: calls.append(request)),
    )

    async def run():
        probe = hub.start_probe("wind", "probe-wind-0001")
        await hub.probe_tasks[probe["id"]]
        return hub.probe(probe["id"])

    result = asyncio.run(run())
    assert result["health"] == "unavailable"
    assert result["failure_code"] == "blocked_config"
    assert calls == []


@pytest.mark.parametrize(
    "asset,symbol",
    [
        ("000300.SH", "sh000300"),
        ("399001.SZ", "sz399001"),
        ("600519.SH", "sh600519"),
        ("430047.BJ", "bj430047"),
    ],
)
def test_akshare_explicit_exchange_suffix_wins(asset, symbol):
    from app.research_web.datahub.providers_akshare import _exchange_symbol

    assert _exchange_symbol(asset) == symbol


@pytest.mark.asyncio
async def test_akshare_index_filters_full_history_before_cap_and_uses_points(monkeypatch):
    import pandas as pd

    import app.research_web.datahub.providers_akshare as provider

    package = ModuleType("akshare")

    def index(**kwargs):
        assert kwargs == {"symbol": "sh000300"}
        return pd.DataFrame(
            {
                "date": pd.date_range("2000-01-01", periods=10000).date,
                "close": [4000] * 10000,
                "volume": [100] * 10000,
            }
        )

    package.stock_zh_index_daily = index
    monkeypatch.setitem(sys.modules, "akshare", package)
    monkeypatch.setattr(provider, "_invoke", provider.invoke_public)
    result = await provider.fetch(
        BusinessQuery(
            capability="market_bars",
            source="akshare",
            parameters={
                "asset": "000300.SH",
                "asset_type": "index",
                "start_date": "2026-01-01",
                "end_date": "2026-01-02",
                "frequency": "daily",
                "adjustment": "none",
            },
        )
    )
    assert result.status == "complete"
    assert [row["date"] for row in result.rows] == ["2026-01-01", "2026-01-02"]
    assert all(row["asset"] == "000300.SH" for row in result.rows)
    assert result.fields["close"] == {"unit": "points", "currency": None}


@pytest.mark.asyncio
async def test_akshare_etf_uses_fund_feed_and_marks_native_volume(monkeypatch):
    import pandas as pd

    import app.research_web.datahub.providers_akshare as provider

    package = ModuleType("akshare")

    def etf(**kwargs):
        assert kwargs == {
            "symbol": "510300",
            "period": "daily",
            "start_date": "20261001",
            "end_date": "20261002",
            "adjust": "",
        }
        return pd.DataFrame([{"日期": "2026-10-01", "收盘": 4.5, "成交量": 123}])

    package.fund_etf_hist_em = etf
    monkeypatch.setitem(sys.modules, "akshare", package)
    monkeypatch.setattr(provider, "_invoke", provider.invoke_public)
    result = await provider.fetch(
        BusinessQuery(
            capability="market_bars",
            source="akshare",
            parameters={
                "asset": "510300.SH",
                "asset_type": "etf",
                "start_date": "2026-10-01",
                "end_date": "2026-10-02",
                "frequency": "daily",
                "adjustment": "none",
            },
        )
    )
    assert result.status == "complete" and result.rows[0]["volume"] == 123
    assert result.fields["volume"]["unit"] == "provider_defined"
    assert "volume_unit_not_verified" in result.limitations
    assert result.fields["close"] == {"unit": "CNY", "currency": "CNY"}


@pytest.mark.parametrize(
    "parameters,reason",
    [
        ({"frequency": "weekly", "adjustment": "none"}, "invalid_frequency"),
        ({"frequency": "daily", "adjustment": "qfq"}, "invalid_adjustment"),
    ],
)
@pytest.mark.asyncio
async def test_akshare_index_rejects_unsupported_semantics_before_feed(
    monkeypatch, parameters, reason
):
    import app.research_web.datahub.providers_akshare as provider

    monkeypatch.setitem(sys.modules, "akshare", ModuleType("akshare"))
    monkeypatch.setattr(provider, "_invoke", provider.invoke_public)
    result = await provider.fetch(
        BusinessQuery(
            capability="market_bars",
            source="akshare",
            parameters={"asset": "000300.SH", "asset_type": "index", **parameters},
        )
    )
    assert result.status == "failed" and result.limitations[-1] == reason
    assert result.rows == [] and result.raw == []


@pytest.mark.asyncio
async def test_akshare_index_fallback_is_bounded_and_retains_unknown_volume_unit(monkeypatch):
    import pandas as pd

    import app.research_web.datahub.providers_akshare as provider

    package = ModuleType("akshare")
    calls = []

    def primary(**kwargs):
        calls.append(("primary", kwargs["symbol"]))
        raise ValueError("synthetic vendor failure")

    def alternate(**kwargs):
        calls.append(("alternate", kwargs["symbol"]))
        return pd.DataFrame([{"date": "2026-10-01", "close": 4000, "volume": 123}])

    package.stock_zh_index_daily = primary
    package.stock_zh_index_daily_em = alternate
    monkeypatch.setitem(sys.modules, "akshare", package)
    monkeypatch.setattr(provider, "_invoke", provider.invoke_public)
    result = await provider.fetch(
        BusinessQuery(
            capability="market_bars",
            source="akshare",
            parameters={
                "asset": "000300.SH",
                "asset_type": "index",
                "frequency": "daily",
                "adjustment": "none",
            },
        )
    )
    assert result.status == "complete"
    assert calls == [("primary", "sh000300"), ("alternate", "sh000300")]
    assert result.rows[0]["volume"] == 123
    assert result.fields["volume"]["unit"] == "provider_defined"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "capability,parameters",
    [
        ("market_activity", {"asset": "600519.SH", "dataset": "northbound"}),
        ("market_activity", {"asset": "600519.SH", "dataset": "money_flow"}),
        ("market_snapshot", {"assets": ["600519.SH"], "asset_type": "index"}),
        ("market_snapshot", {"assets": ["510300.SH"], "asset_type": "etf"}),
    ],
)
async def test_akshare_nonequivalent_queries_fail_before_vendor(
    capability, parameters, monkeypatch
):
    import pandas as pd

    import app.research_web.datahub.providers_akshare as provider

    package = ModuleType("akshare")
    calls = []

    def reply(**kwargs):
        calls.append(kwargs)
        return pd.DataFrame([{"date": "2026-10-13", "close": 10}])

    package.stock_individual_fund_flow = reply
    package.stock_zh_a_daily = reply
    monkeypatch.setitem(sys.modules, "akshare", package)
    monkeypatch.setattr(provider, "_invoke", provider.invoke_public)
    result = await provider.fetch(
        BusinessQuery(capability=capability, source="akshare", parameters=parameters)
    )
    assert result.status == "failed" and result.limitations[-1] == "data_not_equivalent"
    assert calls == [] and result.rows == [] and result.raw == []


@pytest.mark.asyncio
async def test_akshare_fund_flow_slices_dates_before_row_limit(monkeypatch):
    import pandas as pd

    import app.research_web.datahub.providers_akshare as provider

    package = ModuleType("akshare")

    def reply(**kwargs):
        assert kwargs == {"stock": "600519", "market": "sh"}
        return pd.DataFrame(
            {
                "日期": pd.date_range("2000-01-01", periods=10000).date,
                "主力净流入-净额": [1] * 10000,
            }
        )

    package.stock_individual_fund_flow = reply
    monkeypatch.setitem(sys.modules, "akshare", package)
    monkeypatch.setattr(provider, "_invoke", provider.invoke_public)
    result = await provider.fetch(
        BusinessQuery(
            capability="market_activity",
            source="akshare",
            parameters={
                "asset": "600519.SH",
                "dataset": "fund_flow",
                "start_date": "2026-10-13",
                "end_date": "2026-10-13",
            },
        )
    )
    assert result.status == "complete" and len(result.rows) == 1
    assert result.rows[0]["日期"] == "2026-10-13"


def test_akshare_stock_snapshot_keeps_explicit_exchange_identity():
    import app.research_web.datahub.providers_akshare as provider

    query = BusinessQuery(
        capability="market_snapshot",
        source="akshare",
        parameters={"assets": ["000001.SH"], "asset_type": "stock"},
    )
    rows = provider._normalize_snapshot([{"代码": "000001", "最新价": 10}], query)
    assert rows[0]["asset"] == "000001.SH"


def test_fund_flow_guest_maps_live_fifteen_field_kline(monkeypatch):
    """Regression: the live endpoint sends 15 fields in f51..f65 order."""
    import json

    import app.research_web.datahub.providers_akshare as provider

    line = (
        "2026-11-26,288492400.0,-165478.0,-288326912.0,341643120.0,-53150720.0,"
        "6.08,-0.00,-6.07,7.20,-1.12,1469.00,-0.40,0.00,0.00"
    )
    payload = {
        "rc": 0,
        "data": {"code": "600519", "market": 1, "name": "贵州茅台", "klines": [line]},
    }

    class Reply:
        status_code = 200

        def iter_bytes(self):
            yield json.dumps(payload).encode()

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

    class Client:
        def __init__(self, **_kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            return False

        def stream(self, *_args, **_kwargs):
            return Reply()

    monkeypatch.setattr(provider.httpx, "Client", Client)
    frame, _normalizer = provider._fund_flow_guest(
        BusinessQuery(
            capability="market_activity",
            source="akshare",
            parameters={
                "asset": "600519.SH",
                "dataset": "fund_flow",
                "start_date": "2026-11-26",
                "end_date": "2026-11-26",
            },
        )
    )
    row = frame.to_dict(orient="records")[0]
    assert row["主力净流入-净额"] == 288492400.0
    assert row["小单净流入-净额"] == -165478.0
    assert row["超大单净流入-净占比"] == -1.12
    assert row["收盘价"] == 1469.0


@pytest.mark.parametrize(
    "capability,parameters,expected_code",
    [
        ("risk_metrics", {"asset": "600519.SH"}, "data_capability_unavailable"),
        ("factor_macro", {"series": "adjustment_metadata"}, "data_capability_unavailable"),
    ],
)
def test_unavailable_business_source_has_stable_code(
    capability, parameters, expected_code, monkeypatch
):
    from app.research_web.datahub import catalog
    from app.research_web.datahub.broker import resolve
    from app.research_web.store import StoreError

    monkeypatch.setattr(catalog, "find_spec", lambda _name: None)
    with pytest.raises(StoreError) as failure:
        resolve(
            BusinessQuery(capability=capability, parameters=parameters),
            environ={},
            connection_statuses={},
        )
    assert failure.value.code == expected_code and failure.value.status == 503


@pytest.mark.parametrize(
    "available,status,missing",
    [
        ({"600000.SH", "920185.BJ"}, "complete", []),
        ({"600000.SH"}, "partial", ["920185.BJ"]),
        (set(), "empty", ["600000.SH", "920185.BJ"]),
    ],
)
def test_mixed_stock_quote_coverage(monkeypatch, available, status, missing):
    import pandas as pd

    from app.research_web.datahub.contracts import stock_quote_query
    from app.research_web.datahub.providers_akshare import invoke_public

    def daily(*, symbol, **kwargs):
        asset = f"{symbol[2:]}.{symbol[:2].upper()}"
        return pd.DataFrame([{"date": "2026-10-13", "close": 10}] if asset in available else [])

    package = ModuleType("akshare")
    package.stock_zh_a_daily = daily
    monkeypatch.setitem(sys.modules, "akshare", package)
    result = invoke_public(stock_quote_query(["600000.SH", "920185.BJ"]))
    assert {row["asset"] for row in result.rows} == available
    assert (result.status, result.missing) == (status, missing)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "rows,status,reason",
    [
        ([], "empty", None),
        ([{"ORG_PROFILE": "公司简介"}], "snapshot", None),
        ([{"ORG_PROFILE": "公司简介", "SECURITY_CODE": "920185"}], "snapshot", None),
        ([{"ORG_PROFILE": " "}], "failed", "stock_source_payload_invalid"),
        ([{"ORG_PROFILE": None}], "failed", "stock_source_payload_invalid"),
        (
            [{"ORG_PROFILE": "其他公司", "SECURITY_CODE": "600000"}],
            "failed",
            "stock_identity_mismatch",
        ),
    ],
)
async def test_stock_profile_identity_and_content(rows, status, reason):
    from app.research_web.datahub.providers_external import fetch
    from app.research_web.datahub.task_contracts import business_query

    def handle(request):
        assert request.url.params["code"] == "BJ" + "920185"
        return httpx.Response(200, json={"jbzl": rows})

    _, query = business_query("get_stock_profile", {"request_id": "bj", "asset": "920185.BJ"})
    result = await fetch(query, transport=httpx.MockTransport(handle))
    assert result.status == status
    assert result.rows == (rows if status == "snapshot" else [])
    if reason:
        assert result.limitations == [reason]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "asset,expected",
    [("600000.SH", "sh600000"), ("000001.SZ", "sz000001"), ("920185.BJ", "bj920185")],
)
async def test_akshare_stock_snapshot_preserves_exchange_in_feed_and_result(
    monkeypatch, asset, expected
):
    import pandas as pd

    import app.research_web.datahub.providers_akshare as provider

    package = ModuleType("akshare")

    def reply(**kwargs):
        assert kwargs["symbol"] == expected
        return pd.DataFrame([{"date": "2026-10-13", "close": 10, "volume": 1}])

    package.stock_zh_a_daily = reply
    monkeypatch.setitem(sys.modules, "akshare", package)
    monkeypatch.setattr(provider, "_invoke", provider.invoke_public)
    result = await provider.fetch(
        BusinessQuery(
            capability="market_snapshot",
            source="akshare",
            parameters={"assets": [asset], "asset_type": "stock"},
        )
    )
    assert result.status == "complete" and result.rows[0]["asset"] == asset
    assert result.fields["price"] == {"unit": "CNY", "currency": "CNY"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "payload,reason",
    [
        ([{"unknown_date": "2026-10-13", "flow": 1}], "data_not_equivalent"),
        ([{"日期": "invalid", "flow": 1}], "invalid_provider_date"),
        ([{"日期": "2026-10-13", "flow": 1}] * 5001, "row_limit"),
    ],
)
async def test_akshare_fund_flow_unverifiable_or_excessive_rows_fail_closed(
    monkeypatch, payload, reason
):
    import pandas as pd

    import app.research_web.datahub.providers_akshare as provider

    package = ModuleType("akshare")
    package.stock_individual_fund_flow = lambda **_kwargs: pd.DataFrame(payload)
    monkeypatch.setitem(sys.modules, "akshare", package)
    monkeypatch.setattr(provider, "_invoke", provider.invoke_public)
    result = await provider.fetch(
        BusinessQuery(
            capability="market_activity",
            source="akshare",
            parameters={
                "asset": "600519.SH",
                "dataset": "fund_flow",
                "start_date": "2026-10-13",
                "end_date": "2026-10-13",
            },
        )
    )
    assert result.status == "failed" and result.limitations[-1] == reason
    assert result.rows == [] and result.raw == []


@pytest.mark.asyncio
@pytest.mark.parametrize("end_date", ["2026-11-24", "2026-11-30"], ids=["covered", "stale"])
async def test_index_daily_uses_bounded_sina_feed_when_sdk_is_unreachable(monkeypatch, end_date):
    import app.research_web.datahub.providers_akshare as provider

    package = ModuleType("akshare")

    def unavailable(**_kwargs):
        raise ValueError("upstream failure")

    def response(request):
        assert request.url.host == "money.finance.sina.com.cn"
        assert request.url.params["symbol"] == "sh000300"
        assert request.url.params["scale"] == "240"
        return httpx.Response(
            200,
            json=[
                {
                    "day": "2026-11-23",
                    "open": "3900",
                    "close": "4000",
                    "high": "4050",
                    "low": "3850",
                    "volume": "123",
                },
                {
                    "day": "2026-11-24",
                    "open": "4000",
                    "close": "4100",
                    "high": "4150",
                    "low": "3950",
                    "volume": "456",
                },
            ],
        )

    package.stock_zh_index_daily = unavailable
    package.stock_zh_index_daily_em = unavailable
    monkeypatch.setitem(sys.modules, "akshare", package)
    monkeypatch.setattr(provider, "_invoke", provider.invoke_public)
    client = httpx.Client(transport=httpx.MockTransport(response))
    monkeypatch.setattr(
        provider.httpx,
        "stream",
        lambda method, url, **opts: client.stream(method, url, params=opts["params"]),
    )
    with client:
        result = await provider.fetch(
            BusinessQuery(
                capability="market_bars",
                source="akshare",
                parameters={
                    "asset": "000300.SH",
                    "asset_type": "index",
                    "frequency": "daily",
                    "adjustment": "none",
                    "start_date": "2026-11-24",
                    "end_date": end_date,
                },
            )
        )
    if end_date == "2026-11-30":
        assert result.status == "failed"
        assert not result.rows
        return
    assert result.status == "complete"
    assert [(row["date"], row["close"]) for row in result.rows] == [("2026-11-24", 4100)]
    assert result.metadata["upstream_id"] == "sina"
    assert "money.finance.sina.com.cn" in result.source_url
    assert result.fields["volume"]["unit"] == "provider_defined"


class TestSubjectIdentity:
    """Synthetic master data, independent of current market listings."""

    @pytest.fixture(autouse=True)
    def setup_identity(self):
        from app.research_web.datahub.subject_identity import (
            Evidence,
            Identifier,
            Issuance,
            Subject,
        )

        self.start = datetime.fromisoformat("2020-01-01T00:00:00+08:00")
        self.at = datetime.fromisoformat("2021-01-01T00:00:00+08:00")
        self.company = Subject("company", "1")
        self.stock = Subject("security", "1")
        self.bond = Subject("security", "2")
        self.other = Subject("company", "2")

        def proof(key):
            return Evidence("registry", key, self.start, self.start)

        self.rows = [
            Identifier(self.company, "name", "示例", proof("name")),
            Identifier(self.company, "alias", "样本", proof("alias")),
            Identifier(self.stock, "code", "001.X", proof("stock")),
            Identifier(self.bond, "code", "002.X", proof("bond")),
        ]
        self.links = [
            Issuance(self.company, self.stock, proof("a")),
            Issuance(self.company, self.bond, proof("b")),
        ]

    def lookup(self, query, **kwargs):
        from app.research_web.datahub.subject_identity import resolve_subject

        args = {
            "at": self.at,
            "identifiers": self.rows,
            "issuances": self.links,
            "authorized": lambda proof: proof.source == "registry",
            "covered": True,
        }
        return resolve_subject(query, **(args | kwargs))

    def test_alias_and_typed_id_preserve_evidence(self):
        result = self.lookup("样本")
        assert result.status == "matched"
        assert result.matches == (self.rows[1],)
        assert result.issuances == tuple(self.links)
        assert result.related == tuple(self.rows[2:])
        assert self.lookup(self.company).matches == tuple(self.rows[:2])
        assert self.lookup(self.stock) == self.lookup("001.x")
        assert self.lookup(self.stock).related == tuple(self.rows[:2])

    def test_rename_and_code_reuse(self):
        from dataclasses import replace

        old = self.rows[2]
        self.rows[2] = replace(old, evidence=replace(old.evidence, valid_to=self.at))
        self.rows.append(
            replace(
                old,
                subject=self.bond,
                evidence=replace(old.evidence, record_id="new", valid_from=self.at),
            )
        )
        self.rows[0] = replace(
            self.rows[0], evidence=replace(self.rows[0].evidence, valid_to=self.at)
        )
        assert self.lookup("001.X", at=self.start).matches[0].subject == self.stock
        assert self.lookup("001.X", at=self.at).matches[0].subject == self.bond
        assert self.lookup("示例").status == "no_match"
        assert self.lookup(self.stock).status == "no_match"
        assert self.lookup(self.company).issuances == (self.links[1],)

    def test_independent_bitemporal_relationship(self):
        from dataclasses import replace

        edge = self.links[0]
        for proof in [
            replace(edge.evidence, known_at=self.at),
            replace(edge.evidence, valid_from=self.at),
        ]:
            self.links[0] = replace(edge, evidence=proof)
            assert not self.lookup(self.stock, at=self.start).issuances
            assert self.lookup(self.stock).issuances == (self.links[0],)
        self.links[0] = replace(edge, evidence=replace(edge.evidence, valid_to=self.at))
        assert not self.lookup(self.stock).issuances
        assert self.lookup(self.stock).status == "matched"

    def test_homonyms_and_conflicting_issuers(self):
        from dataclasses import replace

        self.rows.append(
            replace(
                self.rows[0],
                subject=self.other,
                evidence=replace(self.rows[0].evidence, record_id="other"),
            )
        )
        assert self.lookup("示例").status == "ambiguous"
        assert not self.lookup("示例").issuances
        assert self.lookup(self.stock).status == "matched"
        self.links.append(
            replace(
                self.links[0],
                company=self.other,
                evidence=replace(self.links[0].evidence, record_id="conflict"),
            )
        )
        for query in (self.stock, self.company, self.other):
            result = self.lookup(query)
            assert result.status == "ambiguous" and not result.issuances and not result.related
        assert self.lookup(self.bond).status == "matched"

    def test_record_permission_is_rechecked(self):
        for denied in [{"a"}, {"name", "alias"}]:
            result = self.lookup(
                self.stock, authorized=lambda proof, blocked=denied: proof.record_id not in blocked
            )
            assert result.status == "matched" and not result.related and not result.issuances
        assert self.lookup(
            self.stock, authorized=lambda proof: proof.record_id != "stock"
        ) == self.lookup("unknown")
        assert self.lookup(self.stock).issuances == (self.links[0],)

    def test_unavailable_or_failed_authority(self):
        def fail(proof):
            if proof.record_id == "b":
                raise PermissionError
            return True

        for kwargs in [
            {"covered": False},
            {"identifiers": []},
            {"authorized": fail},
            {"authorized": lambda _: "yes"},
        ]:
            result = self.lookup(self.company, **kwargs)
            assert result.status == "insufficient_evidence"
            assert not result.matches and not result.issuances and not result.related

    def test_invalid_evidence_and_input(self):
        from dataclasses import replace

        for kwargs in [
            {"source": " "},
            {"record_id": ""},
            {"valid_to": self.start},
            {"known_at": datetime(2020, 1, 1)},
        ]:
            with pytest.raises(ValueError):
                replace(self.rows[0].evidence, **kwargs)
        with pytest.raises(ValueError):
            self.lookup(" ")
        with pytest.raises(ValueError):
            self.lookup("示例", at=datetime(2020, 1, 1))
        with pytest.raises(ValueError):
            replace(self.links[0], security=self.company)

    def test_fold_uses_absolute_time(self):
        from dataclasses import replace
        from zoneinfo import ZoneInfo

        first = datetime(2026, 11, 1, 1, 45, tzinfo=ZoneInfo("America/New_York"))
        second = first.replace(minute=30, fold=1)
        edge = self.links[0]
        future = replace(edge.evidence, known_at=second)
        self.links[0] = replace(edge, evidence=future)
        assert not self.lookup(self.stock, at=first).issuances
        assert self.lookup(self.stock, at=second).issuances == (self.links[0],)
        interval = replace(edge.evidence, valid_from=first, valid_to=second)
        assert interval.visible(first) and not interval.visible(second)
        with pytest.raises(ValueError):
            replace(interval, valid_from=second, valid_to=first)

    def test_missing_permission_mapping_discards_partial_results(self):
        permissions = dict.fromkeys(["name", "alias", "stock", "bond", "a"], True)
        result = self.lookup(self.company, authorized=lambda proof: permissions[proof.record_id])
        assert result.status == "insufficient_evidence"
        assert not result.matches and not result.issuances and not result.related
