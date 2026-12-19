"""Offline deterministic tests for global commodities, GJ-Research derivatives/bonds, and multi-asset watchlists."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from app.research_web.asset_routes import ObservationRequest, WatchlistItem
from app.research_web.datahub.broker import resolve
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.gjresearch_derivatives import (
    fetch_bond,
    fetch_derivatives,
    normalize_cn_bond_code,
    resolve_futures_contract,
    resolve_sge_spot,
)
from app.research_web.datahub.providers import ProviderError, Result
from app.research_web.datahub.providers_public_phase2 import (
    ALLOWED_PUBLIC_HOSTS,
    fetch,
    resolve_global_commodity,
)
from app.research_web.datahub.providers_quant_mysql import _query_gold_spot_kline
from app.research_web.datahub.task_contracts import business_query

phase2_fetch = fetch


def test_global_commodity_symbol_resolution_and_routing() -> None:
    resolved = resolve_global_commodity("伦敦金")
    assert resolved is not None
    assert resolved[0] == "XAUUSD"
    assert resolved[1] == "XAU"
    assert resolved[5] == "USD"

    for alias, expected in (
        ("XAUUSD", "XAUUSD"),
        ("XAU", "XAUUSD"),
        ("XAGUSD", "XAGUSD"),
        ("伦敦银", "XAGUSD"),
        ("WTI", "WTI"),
        ("CL", "WTI"),
        ("BRENT", "BRENT"),
        ("OIL", "BRENT"),
        ("LMECU", "LMECU"),
        ("伦铜", "LMECU"),
        ("COMEXGC", "COMEXGC"),
        ("GC", "COMEXGC"),
    ):
        hit = resolve_global_commodity(alias)
        assert hit is not None and hit[0] == expected

    assert resolve_global_commodity("AU9999") is None

    _, q_xau = business_query("get_commodity_spot", {"request_id": "r-xau", "asset": "XAUUSD"})
    assert q_xau.source == "ext_global_commodity"
    assert q_xau.allow_fallback is True
    assert q_xau.parameters["dataset"] == "commodity_spot"

    _, q_wti = business_query("get_commodity_spot", {"request_id": "r-wti", "asset": "WTI"})
    assert q_wti.source == "ext_global_commodity"
    assert q_wti.allow_fallback is False

    _, q_sge = business_query("get_commodity_spot", {"request_id": "r-sge", "asset": "AU9999"})
    assert q_sge.source == "ext_gjresearch"
    assert q_sge.allow_fallback is False

    _, q_mysql = business_query(
        "get_commodity_spot",
        {"request_id": "r-mysql", "asset": "XAUUSD", "source": "mysql"},
    )
    assert q_mysql.source == "mysql"
    assert q_mysql.allow_fallback is False


def test_global_commodity_sina_daily_and_realtime_merge() -> None:
    assert "hq.sinajs.cn" in ALLOWED_PUBLIC_HOSTS
    assert "stock2.finance.sina.com.cn" in ALLOWED_PUBLIC_HOSTS

    seen_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_urls.append(str(request.url))
        if request.url.host == "stock2.finance.sina.com.cn":
            body = (
                '/*<script>*/\nvar _rwb=([{"date":"2026-12-17","open":"3659.0","high":"3719.0",'
                '"low":"3652.91","close":"3694.65","volume":"0"},'
                '{"date":"2026-12-18","open":"3697.62","high":"3712.34",'
                '"low":"3627.87","close":"3658.02","volume":"0"}]);'
            )
            return httpx.Response(200, text=body)
        if request.url.host == "hq.sinajs.cn":
            # Weekend overnight mirror of Friday's close -> must enrich 2026-12-18 without duplicating a Saturday bar
            hq = 'var hq_str_hf_XAU="3658.02,3694.650,3658.02,3658.42,3712.34,3627.87,05:54:00,3694.65,3697.62,0,0,0,2026-12-19,伦敦金（现货黄金）";\n'
            return httpx.Response(200, content=hq.encode("gb18030"))
        raise AssertionError(f"unexpected url: {request.url}")

    query = BusinessQuery(
        capability="derivatives_data",
        source="ext_global_commodity",
        parameters={"dataset": "commodity_spot", "asset": "XAUUSD", "limit": 50},
    )
    result = asyncio.run(phase2_fetch(query, transport=httpx.MockTransport(handler)))
    assert result.status == "snapshot"
    assert len(result.rows) == 2
    assert result.rows[-1]["asset"] == "XAUUSD"
    assert result.rows[-1]["date"] == "2026-12-18"
    assert result.rows[-1]["close"] == pytest.approx(3658.02)
    assert result.rows[-1]["pre_close"] == pytest.approx(3694.65)
    assert result.rows[-1]["currency"] == "USD"
    assert result.rows[-1]["realtime"] is True
    assert result.rows[-1]["quote_time"] == "05:54:00"
    assert len(seen_urls) == 2


def test_commodity_fundamentals_defaults_to_fred_csv() -> None:
    _, q_default = business_query("get_commodity_fundamentals", {"request_id": "r-fund-1"})
    assert q_default.source == "ext_global_commodity"
    assert q_default.parameters["dataset"] == "fred_commodity"

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "fred.stlouisfed.org"
        assert request.url.params.get("id") == "DCOILWTICO"
        csv_body = "observation_date,DCOILWTICO\n2026-12-14,79.19\n2026-12-15,77.73\n"
        return httpx.Response(200, text=csv_body)

    query = BusinessQuery(
        capability="derivatives_data",
        source="ext_global_commodity",
        parameters={"dataset": "fred_commodity", "indicator": "CRUDE_WTI", "limit": 10},
    )
    result = asyncio.run(phase2_fetch(query, transport=httpx.MockTransport(handler)))
    assert result.status == "snapshot"
    assert len(result.rows) == 2
    assert result.rows[-1]["DCOILWTICO"] == "77.73"


def test_gjresearch_sge_futures_and_bond_indexed_queries() -> None:
    assert resolve_sge_spot("AU9999")[:2] == ("AU9999", "sgeAu9999")
    assert resolve_sge_spot("AUTD")[:2] == ("AUTD", "sgeAu(T+D)")
    assert resolve_sge_spot("SHAU")[:2] == ("SHAU", "sgeSHAU")

    assert resolve_futures_contract("AU0")[:4] == (
        "AU0",
        "shfAU",
        "cn_futures_daily_price_commodity",
        "FUTURE_CODE",
    )
    assert resolve_futures_contract("IF0")[:4] == (
        "IF0",
        "cfeIF",
        "cn_futures_index_daily_price",
        "INDEX_CODE",
    )
    assert resolve_futures_contract("TL0")[:4] == (
        "TL0",
        "cfeTL",
        "cn_futures_daily_price_bond",
        "FUTURE_CODE",
    )
    assert resolve_futures_contract("IF2612")[:4] == (
        "IF2612",
        "cfeIF2612",
        "cn_futures_index_daily_price",
        "INDEX_CODE",
    )
    assert normalize_cn_bond_code("113052.SH") == ("113052.SH", "sh113052")
    assert normalize_cn_bond_code("127045.SZ") == ("127045.SZ", "sz127045")

    captured: list[dict[str, Any]] = []

    async def fake_call(params: dict[str, Any]) -> tuple[dict[str, Any], bytes]:
        captured.append(params)
        tbl = params["table"]
        assert "*" not in params["fields"]
        assert params["filters"]
        if tbl == "cn_gold_spot_daily_price":
            rows = [
                {
                    "SPOT_CODE": "sgeAu9999",
                    "TRADE_DATE": "20261218",
                    "OPEN": "798.99",
                    "HIGH": "802.00",
                    "LOW": "791.48",
                    "CLOSE": "792.82",
                    "VOLUME": "5260.36",
                    "PCT_CHG": "-0.5831",
                }
            ]
        elif tbl == "cn_futures_index_daily_price":
            rows = [
                {
                    "INDEX_CODE": "cfeIF",
                    "TRADE_DATE": "20261218",
                    "PRE_SETTLE_PRICE": "3890.0",
                    "OPEN": "3926.0",
                    "HIGH": "3941.6",
                    "LOW": "3883.0",
                    "CLOSE": "3913.2",
                    "SETTLE_PRICE": "3899.6",
                    "VOLUME": "52804",
                    "INVENTORY": "100000",
                    "PRICE_CHANGE": "23.2",
                }
            ]
        elif tbl == "cn_bond_daily_price":
            rows = [
                {
                    "BOND_CODE": "sh113052",
                    "TRADE_DATE": "20261216",
                    "CURRENCY_CODE": "CNY",
                    "PRE_CLOSE": "110.50",
                    "OPEN": "111.084",
                    "HIGH": "111.094",
                    "LOW": "110.858",
                    "CLOSE": "110.863",
                    "PRICE_CHANGE": "0.363",
                    "PRICE_PCTCHANGE": "0.3285",
                    "VOLUME": "497718",
                    "AMOUNT": "552308.634",
                }
            ]
        else:
            rows = []
        payload = {
            "result": {
                "table": tbl,
                "data": rows,
                "meta": {"has_more": False, "total_rows": len(rows)},
                "execution": {"complete": True},
            }
        }
        return payload, json.dumps(payload).encode()

    spot_res = asyncio.run(
        fetch_derivatives(
            BusinessQuery(
                capability="derivatives_data",
                source="ext_gjresearch",
                parameters={
                    "dataset": "commodity_spot",
                    "asset": "AU9999",
                    "start_date": "2026-12-01",
                    "end_date": "2026-12-18",
                },
            ),
            Result(provider_id="ext_gjresearch"),
            fake_call,
        )
    )
    assert spot_res.status == "snapshot"
    assert spot_res.rows[0]["asset"] == "AU9999"
    assert spot_res.rows[0]["close"] == pytest.approx(792.82)
    assert spot_res.rows[0]["unit"] == "元/克"

    fut_res = asyncio.run(
        fetch_derivatives(
            BusinessQuery(
                capability="derivatives_data",
                source="ext_gjresearch",
                parameters={
                    "dataset": "futures_kline",
                    "asset": "IF0",
                    "start_date": "2026-12-01",
                    "end_date": "2026-12-18",
                },
            ),
            Result(provider_id="ext_gjresearch"),
            fake_call,
        )
    )
    assert fut_res.status == "snapshot"
    assert fut_res.rows[0]["asset"] == "IF0"
    assert fut_res.rows[0]["close"] == pytest.approx(3913.2)
    assert captured[1]["filters"][0] == {
        "field": "INDEX_CODE",
        "operator": "eq",
        "value": "cfeIF",
    }

    bond_res = asyncio.run(
        fetch_bond(
            BusinessQuery(
                capability="market_bars",
                source="ext_gjresearch",
                parameters={
                    "asset": "113052.SH",
                    "asset_type": "bond",
                    "start_date": "2026-12-01",
                    "end_date": "2026-12-18",
                },
            ),
            Result(provider_id="ext_gjresearch"),
            fake_call,
        )
    )
    assert bond_res.status == "snapshot"
    assert bond_res.rows[0]["asset"] == "113052.SH"
    assert bond_res.rows[0]["close"] == pytest.approx(110.863)
    assert captured[2]["filters"][0] == {
        "field": "BOND_CODE",
        "operator": "eq",
        "value": "sh113052",
    }


def test_mysql_gold_spot_normalization_and_broker_failover() -> None:
    class FakeCursor:
        def execute(self, sql: str, values: list[Any]) -> None:
            assert "goldtiming" in sql and "gold" in sql

        def fetchall(self) -> list[dict[str, Any]]:
            return [
                {
                    "bar_date": "2026-12-18",
                    "bid_open": 3695.695,
                    "bid_high": 3712.215,
                    "bid_low": 3627.470,
                    "bid_close": 3657.095,
                }
            ]

    rows, url, meta = _query_gold_spot_kline(FakeCursor(), {"asset": "XAUUSD", "limit": 5})
    assert url == "mysql://goldtiming/gold"
    assert meta["asset"] == "XAUUSD"
    assert rows[0]["close"] == pytest.approx(3657.095)
    assert rows[0]["currency"] == "USD"

    with pytest.raises(ProviderError, match="mysql_commodity_spot_unsupported"):
        _query_gold_spot_kline(FakeCursor(), {"asset": "WTI"})

    statuses = {
        "ext_gjresearch": {
            "configured": True,
            "secret_configured": True,
            "authorization_verified": True,
            "allowed": True,
        },
        "tinysoft": {
            "configured": True,
            "secret_configured": True,
            "allowed": True,
        },
        "mysql": {
            "configured": True,
            "secret_configured": True,
            "allowed": True,
        },
    }
    probes = {
        "ext_gjresearch": {"health": "healthy"},
        "tinysoft": {"health": "healthy"},
        "mysql": {"health": "healthy"},
        "ext_global_commodity": {"health": "healthy"},
    }
    bond_res = resolve(
        BusinessQuery(
            capability="market_bars",
            source="auto",
            parameters={
                "asset": "113052.SH",
                "asset_type": "bond",
                "start_date": "2026-12-01",
                "end_date": "2026-12-18",
            },
        ),
        probes=probes,
        connection_statuses=statuses,
    )
    assert bond_res.provider_id == "ext_gjresearch"

    gold_fb = resolve(
        BusinessQuery(
            capability="derivatives_data",
            source="ext_global_commodity",
            allow_fallback=True,
            parameters={"dataset": "commodity_spot", "asset": "XAUUSD"},
        ),
        probes=probes,
        connection_statuses=statuses,
        excluded_sources={"ext_global_commodity"},
    )
    assert gold_fb.provider_id == "mysql"


def test_watchlist_accepts_commodity_futures_bond_while_observation_stays_strict() -> None:
    for sym, kind, name in (
        ("XAUUSD", "commodity", "伦敦金现 (XAU/USD)"),
        ("AU0", "futures", "沪金主连 AU0"),
        ("113052.SH", "bond", "兴业转债"),
    ):
        item = WatchlistItem(asset=sym, asset_type=kind, name=name)
        assert item.asset == sym
        assert item.asset_type == kind

    with pytest.raises(ValidationError):
        ObservationRequest(asset="XAUUSD", asset_type="commodity")  # type: ignore[arg-type]


def test_review_fixes_pit_aliases_dates_bond_ib_and_tool_sources() -> None:
    from app.research_web.datahub.gjresearch_derivatives import is_cn_exchange_bond_code
    from app.research_web.datahub.providers_quant_mysql import _execute_quant_sync
    from app.research_web.datahub.task_contracts import tool_availability_detail

    # 1. mysql only appears on get_commodity_spot, never leaks to search_assets / futures / options
    assert "mysql" in tool_availability_detail("get_commodity_spot")["implemented_sources"]
    for other in (
        "search_assets",
        "get_futures_kline",
        "get_futures_positions",
        "get_option_chain",
    ):
        assert "mysql" not in tool_availability_detail(other)["implemented_sources"]

    # 2. Chinese alias canonicalizes to XAUUSD and passes MySQL failover & explicit source=mysql
    _, q_cn = business_query("get_commodity_spot", {"request_id": "r-cn-gold", "asset": "伦敦金现"})
    assert q_cn.parameters["asset"] == "XAUUSD"
    assert q_cn.source == "ext_global_commodity"
    assert q_cn.allow_fallback is True

    # 3. MySQL commodity_spot fails closed on as_of / backtest / required_semantics
    for bad_q in (
        BusinessQuery(
            capability="derivatives_data",
            source="mysql",
            as_of="2026-12-18T15:00:00+08:00",
            parameters={"dataset": "commodity_spot", "asset": "XAUUSD"},
        ),
        BusinessQuery(
            capability="derivatives_data",
            source="mysql",
            purpose="backtest",
            as_of="2026-12-18T15:00:00+08:00",
            parameters={"dataset": "commodity_spot", "asset": "XAUUSD"},
        ),
    ):
        with pytest.raises(ProviderError, match="mysql_historical_semantics_unverified"):
            _execute_quant_sync(bad_q, configuration=None, password="")

    # 4. Interbank .IB bond codes are not hijacked by exchange-only bond handler
    assert is_cn_exchange_bond_code("113052.SH") is True
    assert is_cn_exchange_bond_code("240004.IB") is False
    assert is_cn_exchange_bond_code(None) is False

    # 5. Invalid dates & invalid Sina hq date are handled safely, and FRED takes tail rows
    bad_date_res = asyncio.run(
        phase2_fetch(
            BusinessQuery(
                capability="derivatives_data",
                source="ext_global_commodity",
                parameters={
                    "dataset": "commodity_spot",
                    "asset": "XAUUSD",
                    "start_date": "2026-12-19",
                    "end_date": "2026-12-10",
                },
            )
        )
    )
    assert bad_date_res.status == "failed"
    assert "commodity_date_range_invalid" in bad_date_res.limitations

    def invalid_hq_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "stock2.finance.sina.com.cn":
            return httpx.Response(
                200,
                text='var _rwb=([{"date":"2026-12-18","open":"3690","high":"3700","low":"3650","close":"3658"}]);',
            )
        hq = 'var hq_str_hf_XAU="3658.02,0,3658,3658.4,3700,3650,05:54:00,3690,3690,0,0,0,0000-00-00,伦敦金";\n'
        return httpx.Response(200, content=hq.encode("gb18030"))

    res_hq = asyncio.run(
        phase2_fetch(
            BusinessQuery(
                capability="derivatives_data",
                source="ext_global_commodity",
                parameters={"dataset": "commodity_spot", "asset": "XAUUSD", "limit": 5},
            ),
            transport=httpx.MockTransport(invalid_hq_handler),
        )
    )
    assert res_hq.status == "snapshot"
    assert len(res_hq.rows) == 1
    assert res_hq.rows[0]["realtime"] is False

    def tail_fred_handler(request: httpx.Request) -> httpx.Response:
        csv_body = (
            "observation_date,DCOILWTICO\n1986-01-02,25.56\n2026-12-14,79.19\n2026-12-15,77.73\n"
        )
        return httpx.Response(200, text=csv_body)

    res_fred = asyncio.run(
        phase2_fetch(
            BusinessQuery(
                capability="derivatives_data",
                source="ext_global_commodity",
                parameters={"dataset": "fred_commodity", "indicator": "CRUDE_WTI", "limit": 2},
            ),
            transport=httpx.MockTransport(tail_fred_handler),
        )
    )
    assert res_fred.status == "snapshot"
    assert [r["observation_date"] for r in res_fred.rows] == ["2026-12-14", "2026-12-15"]


def test_providers_fetch_routes_mysql_commodity_spot_to_quant_mysql(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.research_web.datahub import providers, providers_gjresearch, providers_quant_mysql

    called: list[str] = []

    async def fake_gjresearch_fetch(query, *, transport=None, connections=None):
        called.append(f"gj:{query.source}:{query.parameters.get('asset')}")
        return Result(provider_id="ext_gjresearch", status="snapshot", rows=[{"asset": "AU9999"}])

    async def fake_quant_mysql_fetch(query, configuration, password):
        called.append(f"mysql:{query.parameters.get('asset')}:{configuration}:{password}")
        return Result(
            provider_id="mysql",
            status="snapshot",
            source_url="mysql://goldtiming/gold",
            rows=[{"date": "2026-12-18", "asset": "XAUUSD", "close": 3657.095}],
        )

    class FakeConnections:
        def credentials(self):
            return ("cfg-obj", "pw-token")

    monkeypatch.setattr(providers_gjresearch, "fetch", fake_gjresearch_fetch)
    monkeypatch.setattr(providers_quant_mysql, "fetch", fake_quant_mysql_fetch)

    mysql_res = asyncio.run(
        providers.fetch(
            BusinessQuery(
                capability="derivatives_data",
                source="mysql",
                allow_fallback=False,
                parameters={"dataset": "commodity_spot", "asset": "XAUUSD", "limit": 5},
            ),
            connections=FakeConnections(),
        )
    )
    assert mysql_res.status == "snapshot"
    assert mysql_res.provider_id == "mysql"
    assert mysql_res.source_url == "mysql://goldtiming/gold"
    assert mysql_res.rows[0]["close"] == pytest.approx(3657.095)

    auto_res = asyncio.run(
        providers.fetch(
            BusinessQuery(
                capability="derivatives_data",
                source="auto",
                allow_fallback=False,
                parameters={"dataset": "commodity_spot", "asset": "AU9999"},
            ),
            connections=FakeConnections(),
        )
    )
    assert auto_res.provider_id == "ext_gjresearch"
    assert called == ["mysql:XAUUSD:cfg-obj:pw-token", "gj:auto:AU9999"]
