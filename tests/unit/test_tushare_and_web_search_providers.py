"""Offline unit tests for Tushare Pro, Tavily, and Bocha DataHub & bridge providers."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from app.research_web.datahub import (
    providers,
    providers_tushare,
    providers_web_search,
)
from app.research_web.datahub.broker import resolve
from app.research_web.datahub.connections import CredentialStoreError
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.providers import ProviderError
from app.research_web.datahub.reliability import TRANSIENT_CODES
from scripts import rwb_data_bridge as bridge_cli


@pytest.mark.asyncio
async def test_tushare_provider_fetch_and_probe() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        api_name = body["api_name"]
        if body.get("token") == "bad-token":
            return httpx.Response(200, json={"code": 40101, "msg": "invalid token", "data": None})
        if api_name == "stock_basic":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "fields": [
                            "ts_code",
                            "symbol",
                            "name",
                            "area",
                            "industry",
                            "market",
                            "exchange",
                            "list_date",
                        ],
                        "items": [
                            [
                                "600519.SH",
                                "600519",
                                "贵州茅台",
                                "贵州",
                                "白酒",
                                "主板",
                                "SSE",
                                "20010827",
                            ],
                            [
                                "000001.SZ",
                                "000001",
                                "平安银行",
                                "深圳",
                                "银行",
                                "主板",
                                "SZSE",
                                "19910403",
                            ],
                        ],
                    },
                },
            )
        if api_name == "trade_cal":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "fields": ["exchange", "cal_date", "is_open"],
                        "items": [["SSE", "20250102", 1], ["SSE", "20250103", 1]],
                    },
                },
            )
        if api_name == "daily":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "fields": [
                            "ts_code",
                            "trade_date",
                            "open",
                            "high",
                            "low",
                            "close",
                            "pre_close",
                            "change",
                            "pct_chg",
                            "vol",
                            "amount",
                        ],
                        "items": [
                            [
                                "600519.SH",
                                "20250103",
                                1500.0,
                                1520.0,
                                1495.0,
                                1510.0,
                                1500.0,
                                10.0,
                                0.67,
                                120.5,
                                18000.0,
                            ],
                            [
                                "600519.SH",
                                "20250102",
                                1490.0,
                                1505.0,
                                1485.0,
                                1500.0,
                                1490.0,
                                10.0,
                                0.67,
                                100.0,
                                15000.0,
                            ],
                        ],
                    },
                },
            )
        if api_name == "fina_indicator":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "fields": [
                            "ts_code",
                            "ann_date",
                            "end_date",
                            "eps",
                            "bps",
                            "roe",
                            "roa",
                            "grossprofit_margin",
                            "netprofit_margin",
                            "debt_to_assets",
                            "current_ratio",
                        ],
                        "items": [
                            [
                                "600519.SH",
                                "20250403",
                                "20241231",
                                68.64,
                                185.2,
                                36.5,
                                28.1,
                                91.9,
                                52.3,
                                19.2,
                                4.1,
                            ]
                        ],
                    },
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(_handler)

    # 1. search_assets filters locally
    res_assets = await providers_tushare.fetch(
        BusinessQuery(capability="search_assets", source="tushare", parameters={"query": "茅台"}),
        token="valid-token",
        transport=transport,
    )
    assert res_assets.status == "complete"
    assert len(res_assets.rows) == 1
    assert res_assets.rows[0]["asset"] == "600519.SH"

    # 2. trading_calendar
    res_cal = await providers_tushare.fetch(
        BusinessQuery(
            capability="trading_calendar",
            source="tushare",
            parameters={"market": "CN", "start_date": "2025-01-02", "end_date": "2025-01-03"},
        ),
        token="valid-token",
        transport=transport,
    )
    assert [r["date"] for r in res_cal.rows] == ["2025-01-02", "2025-01-03"]
    assert all(r["is_open"] is True for r in res_cal.rows)

    # 3. market_bars sorts ascending and converts vol (lots->shares) & amount (kCNY->CNY)
    res_bars = await providers_tushare.fetch(
        BusinessQuery(
            capability="market_bars",
            source="tushare",
            parameters={
                "asset": "600519.SH",
                "start_date": "2025-01-02",
                "end_date": "2025-01-03",
                "adjustment": "none",
                "frequency": "daily",
            },
        ),
        token="valid-token",
        transport=transport,
    )
    assert [r["date"] for r in res_bars.rows] == ["2025-01-02", "2025-01-03"]
    assert res_bars.rows[1]["volume"] == 12050.0
    assert res_bars.rows[1]["turnover"] == 18000000.0

    # 4. financials
    res_fin = await providers_tushare.fetch(
        BusinessQuery(
            capability="financials",
            source="tushare",
            parameters={"asset": "600519.SH", "periods": ["2024-12-31"]},
        ),
        token="valid-token",
        transport=transport,
    )
    assert res_fin.status == "complete"
    assert res_fin.rows[0]["roe"] == 36.5

    # 5. probe healthy + auth rejected + missing token
    ok_probe = await providers_tushare.probe(token="valid-token", transport=transport)
    assert ok_probe["health"] == "healthy"
    bad_probe = await providers_tushare.probe(token="bad-token", transport=transport)
    assert bad_probe == {"health": "unavailable", "failure_code": "vendor_auth_failed"}
    empty_probe = await providers_tushare.probe(token="", transport=transport)
    assert empty_probe == {"health": "unavailable", "failure_code": "blocked_config"}


@pytest.mark.asyncio
async def test_web_search_providers_tavily_and_bocha() -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.tavily.com":
            body = json.loads(request.content.decode("utf-8"))
            if body.get("api_key") == "bad":
                return httpx.Response(401, json={"error": "unauthorized"})
            return httpx.Response(
                200,
                json={
                    "results": [
                        {
                            "title": "Fed Rate Outlook",
                            "url": "https://example.com/fed",
                            "content": "FOMC held rates steady.",
                            "published_date": "2026-12-18",
                            "score": 0.92,
                        },
                        {
                            "title": "Unsafe Link",
                            "url": "javascript:alert(1)",
                            "content": "bad url stripped",
                        },
                    ]
                },
            )
        if request.url.host == "api.bochaai.com":
            if request.headers.get("Authorization") != "Bearer sk-bocha-ok":
                return httpx.Response(403, json={"code": 403, "msg": "forbidden"})
            return httpx.Response(
                200,
                json={
                    "code": 200,
                    "data": {
                        "webPages": {
                            "value": [
                                {
                                    "name": "沪深300估值分析",
                                    "url": "https://finance.example.cn/hs300",
                                    "summary": "沪深300当前PE处于近五年中位附近。",
                                    "siteName": "财经网",
                                    "datePublished": "2026-12-18T08:00:00Z",
                                }
                            ]
                        }
                    },
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(_handler)

    # Tavily fetch + unsafe URL stripped
    res_tavily = await providers_web_search.fetch(
        BusinessQuery(
            capability="search_web",
            source="tavily",
            parameters={"query": "Fed outlook", "limit": 5},
        ),
        api_key="tvly-ok",
        transport=transport,
    )
    assert res_tavily.status == "complete"
    assert res_tavily.rows[0]["url"] == "https://example.com/fed"
    assert res_tavily.rows[1]["url"] == ""

    # Bocha fetch
    res_bocha = await providers_web_search.fetch(
        BusinessQuery(
            capability="search_web",
            source="bocha",
            parameters={"query": "沪深300", "limit": 3},
        ),
        api_key="sk-bocha-ok",
        transport=transport,
    )
    assert res_bocha.status == "complete"
    assert res_bocha.rows[0]["provider"] == "bocha"
    assert res_bocha.rows[0]["site_name"] == "财经网"

    # Probes
    assert (await providers_web_search.probe("tavily", api_key="tvly-ok", transport=transport))[
        "health"
    ] == "healthy"
    assert (await providers_web_search.probe("tavily", api_key="bad", transport=transport)) == {
        "health": "unavailable",
        "failure_code": "vendor_auth_failed",
    }
    assert (await providers_web_search.probe("bocha", api_key="sk-bocha-ok", transport=transport))[
        "health"
    ] == "healthy"
    assert (await providers_web_search.probe("bocha", api_key="wrong", transport=transport)) == {
        "health": "unavailable",
        "failure_code": "vendor_auth_failed",
    }

    # Broker resolution prefers configured bocha/tavily under auto
    res_auto = resolve(
        BusinessQuery(capability="search_web", source="auto", parameters={"query": "A股"}),
        environ={},
        connection_statuses={"bocha": {"configured": True, "secret_configured": True}},
    )
    assert res_auto.provider_id == "bocha"

    # Empty query rejected
    with pytest.raises(ProviderError, match="invalid_query"):
        providers_web_search.validate_supported_query(
            BusinessQuery(capability="search_web", source="tavily", parameters={"query": "   "})
        )


def test_local_bridge_detect_probe_and_execute_tushare_and_bocha(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    executor = bridge_cli.LocalExecutor(mode="standalone", rwb_home=tmp_path / "rwb")
    executor.config_store.save("tushare", {"token": "ts-demo"})
    executor.config_store.save("bocha", {"api_key": "sk-bocha"})
    executor.config_store.save("tavily", {"api_key": "tvly-demo"})

    # Pure-HTTP Tushare does NOT require the third-party `tushare` Python package.
    monkeypatch.setattr(bridge_cli, "_module_available", lambda _name: False)
    detected = set(executor.detect_sources())
    assert {"tushare", "bocha", "tavily"}.issubset(detected)

    def _fake_http(
        url: str, *, method: str = "GET", headers=None, body=None, timeout: float = 10.0
    ):
        if "tushare.pro" in url:
            return (
                200,
                {},
                json.dumps(
                    {
                        "code": 0,
                        "data": {
                            "fields": ["exchange", "cal_date", "is_open"],
                            "items": [["SSE", "20250102", 1]],
                        },
                    }
                ).encode("utf-8"),
            )
        if "bochaai.com" in url:
            return (
                200,
                {},
                json.dumps(
                    {
                        "code": 200,
                        "data": {
                            "webPages": {
                                "value": [
                                    {
                                        "name": "中证500",
                                        "url": "https://example.cn/zz500",
                                        "summary": "行情回顾",
                                        "siteName": "财经",
                                    }
                                ]
                            }
                        },
                    }
                ).encode("utf-8"),
            )
        return 200, {}, json.dumps({"results": [{"title": "OK", "url": "https://a.test"}]}).encode()

    monkeypatch.setattr(bridge_cli, "_http_json_request", _fake_http)

    assert executor.execute_source_probe({"source_id": "tushare"})["health"] == "healthy"
    assert executor.execute_source_probe({"source_id": "bocha"})["health"] == "healthy"
    assert executor.execute_source_probe({"source_id": "tavily"})["health"] == "healthy"

    bocha_res = executor._execute_standalone(
        {"source": "bocha", "capability": "search_web", "parameters": {"query": "中证500"}}
    )
    assert bocha_res["status"] == "complete"
    assert bocha_res["rows"][0]["provider"] == "bocha"


@pytest.mark.asyncio
async def test_tushare_edge_cases_and_transient_codes() -> None:
    # 1. >5,000 stock_basic rows must be filtered BEFORE MAX_ROWS cap, and 920001.BJ must be valid.
    fields = ["ts_code", "symbol", "name", "area", "industry", "market", "exchange", "list_date"]
    many_items = [
        [f"{i:06d}.SZ", f"{i:06d}", f"测试股票{i}", "深圳", "软件", "主板", "SZSE", "20200101"]
        for i in range(5050)
    ]
    many_items.append(
        ["920001.BJ", "920001", "北交新股", "北京", "科技", "北交所", "BSE", "20240601"]
    )

    def _handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        token = body.get("token")
        if token == "rate-limited":
            return httpx.Response(200, json={"code": 40204, "msg": "rate limit", "data": None})
        if token == "perm-denied":
            return httpx.Response(200, json={"code": 40203, "msg": "no points", "data": None})
        if token == "redirect":
            return httpx.Response(307, headers={"Location": "https://evil.example/steal"})
        if token == "html":
            return httpx.Response(200, text="<html>proxy login</html>")
        if body["api_name"] == "stock_basic":
            return httpx.Response(
                200, json={"code": 0, "data": {"fields": fields, "items": many_items}}
            )
        if body["api_name"] == "daily":
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "fields": [
                            "ts_code",
                            "trade_date",
                            "open",
                            "high",
                            "low",
                            "close",
                            "pre_close",
                            "change",
                            "pct_chg",
                            "vol",
                            "amount",
                        ],
                        "items": [
                            [
                                "920001.BJ",
                                "20250102",
                                10.0,
                                11.0,
                                9.5,
                                10.5,
                                10.0,
                                0.5,
                                5.0,
                                50.0,
                                520.0,
                            ]
                        ],
                    },
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(_handler)

    res_bj = await providers_tushare.fetch(
        BusinessQuery(capability="search_assets", source="tushare", parameters={"query": "920001"}),
        token="ok",
        transport=transport,
    )
    assert res_bj.status == "complete"
    assert len(res_bj.rows) == 1
    assert res_bj.rows[0]["asset"] == "920001.BJ"

    res_bars = await providers_tushare.fetch(
        BusinessQuery(
            capability="market_bars",
            source="tushare",
            parameters={
                "asset": "920001.BJ",
                "start_date": "2025-01-02",
                "end_date": "2025-01-02",
            },
        ),
        token="ok",
        transport=transport,
    )
    assert res_bars.status == "complete"
    assert res_bars.fields.get("volume") == {"unit": "share"}
    assert res_bars.fields.get("turnover") == {"unit": "currency", "currency": "CNY"}
    assert res_bars.metadata.get("adjustment") == "none"

    # Runtime upstream errors return Result(status="failed", limitations=[code]) for failover
    res_rate = await providers_tushare.fetch(
        BusinessQuery(capability="search_assets", source="tushare", parameters={"query": "茅台"}),
        token="rate-limited",
        transport=transport,
    )
    assert res_rate.status == "failed"
    assert res_rate.limitations == ["vendor_rate_limited"]
    assert "vendor_rate_limited" in TRANSIENT_CODES

    res_perm = await providers_tushare.fetch(
        BusinessQuery(capability="search_assets", source="tushare", parameters={"query": "茅台"}),
        token="perm-denied",
        transport=transport,
    )
    assert res_perm.status == "failed"
    assert res_perm.limitations == ["vendor_permission_denied"]

    res_redir = await providers_tushare.fetch(
        BusinessQuery(capability="search_assets", source="tushare", parameters={"query": "茅台"}),
        token="redirect",
        transport=transport,
    )
    assert res_redir.status == "failed"
    assert res_redir.limitations == ["vendor_unreachable"]

    res_html = await providers_tushare.fetch(
        BusinessQuery(capability="search_assets", source="tushare", parameters={"query": "茅台"}),
        token="html",
        transport=transport,
    )
    assert res_html.status == "failed"
    assert res_html.limitations == ["vendor_schema_invalid"]


@pytest.mark.asyncio
async def test_web_search_edge_cases_and_credential_store_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.bochaai.com":
            auth = request.headers.get("Authorization", "")
            if auth == "Bearer html":
                return httpx.Response(200, text="<html>captive portal</html>")
            if auth == "Bearer body-401":
                return httpx.Response(200, json={"code": 401, "msg": "bad key"})
            if auth == "Bearer rate":
                return httpx.Response(429, json={"code": 429, "msg": "slow down"})
            return httpx.Response(
                200,
                json={
                    "code": 200,
                    "data": {
                        "webPages": {
                            "value": [
                                {"name": "EmptyHost", "url": "https://", "summary": "bad"},
                                {"name": "OkHost", "url": "https://ok.cn/a", "summary": "good"},
                            ]
                        }
                    },
                },
            )
        return httpx.Response(307, headers={"Location": "https://evil.example"})

    transport = httpx.MockTransport(_handler)

    res_urls = await providers_web_search.fetch(
        BusinessQuery(capability="search_web", source="bocha", parameters={"query": "test"}),
        api_key="ok",
        transport=transport,
    )
    assert res_urls.status == "complete"
    assert res_urls.rows[0]["url"] == ""
    assert res_urls.rows[1]["url"] == "https://ok.cn/a"

    res_401 = await providers_web_search.fetch(
        BusinessQuery(capability="search_web", source="bocha", parameters={"query": "test"}),
        api_key="body-401",
        transport=transport,
    )
    assert res_401.status == "failed"
    assert res_401.limitations == ["vendor_auth_failed"]

    res_rate = await providers_web_search.fetch(
        BusinessQuery(capability="search_web", source="bocha", parameters={"query": "test"}),
        api_key="rate",
        transport=transport,
    )
    assert res_rate.status == "failed"
    assert res_rate.limitations == ["vendor_rate_limited"]

    assert (await providers_web_search.probe("bocha", api_key="html", transport=transport)) == {
        "health": "unavailable",
        "failure_code": "vendor_schema_invalid",
    }
    assert (await providers_web_search.probe("tavily", api_key="redir", transport=transport)) == {
        "health": "unavailable",
        "failure_code": "vendor_unreachable",
    }

    # providers.fetch() and providers.probe() must catch CredentialStoreError cleanly
    class _FailingConnections:
        def read_source_secret(self, _source_id: str) -> str:
            raise CredentialStoreError("credential_missing")

    for sid, cap, params in [
        ("tushare", "search_assets", {"query": "茅台"}),
        ("tavily", "search_web", {"query": "Fed"}),
        ("bocha", "search_web", {"query": "沪深300"}),
    ]:
        probe_res = await providers.probe(sid, connections=_FailingConnections())
        assert probe_res == {"health": "unavailable", "failure_code": "blocked_config"}
        fetch_res = await providers.fetch(
            BusinessQuery(capability=cap, source=sid, parameters=params),
            connections=_FailingConnections(),
        )
        assert fetch_res.status == "failed"
        assert fetch_res.limitations == ["blocked_config"]


def test_local_bridge_security_and_schema_hardening(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    executor = bridge_cli.LocalExecutor(mode="standalone", rwb_home=tmp_path / "rwb")
    executor.config_store.save("tushare", {"token": "ts-demo"})
    executor.config_store.save("bocha", {"api_key": "sk-bocha"})
    executor.config_store.save("tavily", {"api_key": "tvly-demo"})

    # 1. _NoRedirectHandler never follows 3xx redirects
    handler = bridge_cli._NoRedirectHandler()
    assert handler.redirect_request(None, None, 307, "Temp", {}, "https://evil.example") is None  # type: ignore[arg-type]

    # 2. Probes reject HTML 200 captive portal responses (no false healthy)
    monkeypatch.setattr(
        bridge_cli,
        "_http_json_request",
        lambda *_a, **_kw: (200, {}, b"<html>proxy login</html>"),
    )
    assert executor.execute_source_probe({"source_id": "tushare"})["health"] == "unavailable"
    assert (
        executor.execute_source_probe({"source_id": "tushare"})["failure_code"]
        == "vendor_schema_invalid"
    )
    assert (
        executor.execute_source_probe({"source_id": "bocha"})["failure_code"]
        == "vendor_schema_invalid"
    )
    assert (
        executor.execute_source_probe({"source_id": "tavily"})["failure_code"]
        == "vendor_schema_invalid"
    )

    # 3. Bocha HTTP 200 with JSON error code fails both probe and standalone execution
    monkeypatch.setattr(
        bridge_cli,
        "_http_json_request",
        lambda *_a, **_kw: (200, {}, json.dumps({"code": 401, "msg": "invalid key"}).encode()),
    )
    bocha_probe = executor.execute_source_probe({"source_id": "bocha"})
    assert bocha_probe["health"] == "unavailable"
    assert bocha_probe["failure_code"] == "auth_rejected"
    with pytest.raises(RuntimeError, match="vendor_auth_failed"):
        executor._execute_standalone(
            {"source": "bocha", "capability": "search_web", "parameters": {"query": "test"}}
        )

    # 4. Bridge URL sanitization strips empty-host "https://" & "javascript:", rejects bool limit
    monkeypatch.setattr(
        bridge_cli,
        "_http_json_request",
        lambda *_a, **_kw: (
            200,
            {},
            json.dumps(
                {
                    "results": [
                        {"title": "EmptyHost", "url": "https://"},
                        {"title": "JS", "url": "javascript:alert(1)"},
                        {"title": "Valid", "url": "https://finance.example/news"},
                    ]
                }
            ).encode(),
        ),
    )
    tavily_res = executor._execute_standalone(
        {"source": "tavily", "capability": "search_web", "parameters": {"query": "news"}}
    )
    assert [r["url"] for r in tavily_res["rows"]] == ["", "", "https://finance.example/news"]
    with pytest.raises(RuntimeError, match="invalid_query"):
        executor._execute_standalone(
            {
                "source": "tavily",
                "capability": "search_web",
                "parameters": {"query": "news", "limit": True},
            }
        )

    # 5. Bridge Tushare search_assets filters full list beyond MAX_ROWS & tolerates non-numeric vol
    many_stocks = [
        [f"{i:06d}.SZ", f"{i:06d}", f"S{i}", "", "", "主板", "SZSE", ""] for i in range(5010)
    ]
    many_stocks.append(["920001.BJ", "920001", "北交目标", "", "", "北交所", "BSE", ""])

    def _ts_http(url: str, *, method: str = "GET", headers=None, body=None, timeout: float = 10.0):
        api_name = (body or {}).get("api_name")
        if api_name == "stock_basic":
            return (
                200,
                {},
                json.dumps(
                    {
                        "code": 0,
                        "data": {
                            "fields": [
                                "ts_code",
                                "symbol",
                                "name",
                                "area",
                                "industry",
                                "market",
                                "exchange",
                                "list_date",
                            ],
                            "items": many_stocks,
                        },
                    }
                ).encode(),
            )
        return (
            200,
            {},
            json.dumps(
                {
                    "code": 0,
                    "data": {
                        "fields": [
                            "ts_code",
                            "trade_date",
                            "open",
                            "high",
                            "low",
                            "close",
                            "pre_close",
                            "change",
                            "pct_chg",
                            "vol",
                            "amount",
                        ],
                        "items": [["920001.BJ", "20250102", 10, 11, 9, 10.5, 10, 0.5, 5, "--", ""]],
                    },
                }
            ).encode(),
        )

    monkeypatch.setattr(bridge_cli, "_http_json_request", _ts_http)
    found = executor._execute_standalone(
        {"source": "tushare", "capability": "search_assets", "parameters": {"query": "920001"}}
    )
    assert len(found["rows"]) == 1
    assert found["rows"][0]["asset"] == "920001.BJ"

    bars = executor._execute_standalone(
        {
            "source": "tushare",
            "capability": "market_bars",
            "parameters": {
                "asset": "920001.BJ",
                "start_date": "2025-01-02",
                "end_date": "2025-01-02",
            },
        }
    )
    assert bars["rows"][0]["volume"] is None
    assert bars["rows"][0]["turnover"] is None
    assert bars["fields"]["volume"] == {"unit": "share"}
    assert bars["fields"]["turnover"] == {"unit": "currency", "currency": "CNY"}
