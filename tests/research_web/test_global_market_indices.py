"""Global price indices use source-native bars and isolated cache identities."""

import asyncio
import json
from datetime import datetime, timedelta

import httpx
import pytest

from app.research_web.datahub import broker, providers, reliability
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.providers_global_indices import fetch


def chart(symbol="^GSPC"):
    return {
        "chart": {
            "error": None,
            "result": [
                {
                    "meta": {
                        "symbol": symbol,
                        "instrumentType": "INDEX",
                        "currency": "USD",
                        "exchangeTimezoneName": "America/New_York",
                        "regularMarketPrice": 101,
                        "regularMarketTime": 1793966400,
                        "chartPreviousClose": 99,
                    },
                    "timestamp": [1793793600, 1793880000, 1793966400],
                    "indicators": {
                        "quote": [
                            {
                                "open": [98, 99, 100],
                                "high": [100, 102, 103],
                                "low": [97, 98, 99],
                                "close": [99, 100, 101],
                                "volume": [0, 200, 300],
                            }
                        ]
                    },
                }
            ],
        }
    }


def test_native_ohlcv_closed_days_and_partial_are_separate():
    from app.research_web.datahub.providers_global_indices import parse_chart

    row = parse_chart(chart(), "SP500", now=datetime.fromisoformat("2026-11-06T15:00:00-05:00"))
    assert row["daily_bars"][0]["volume"] == 0
    assert len(row["daily_bars"]) == 2
    assert row["partial_daily_bar"]["close"] == 101
    assert row["daily_bars"][-1]["close"] == 100
    assert row["source"]["historical_pit_verified"] is False
    assert row["return_basis"] == "price_index"
    assert row["previous_close"] == 100


@pytest.mark.parametrize("mutation", ["symbol", "etf", "nan", "duplicates", "timezone", "currency"])
def test_untrusted_chart_identity_and_shape_rejected(mutation):
    from app.research_web.datahub.providers_global_indices import GlobalIndexError, parse_chart

    payload = chart()
    data = payload["chart"]["result"][0]
    if mutation == "symbol":
        data["meta"]["symbol"] = "SPY"
    elif mutation == "etf":
        data["meta"]["instrumentType"] = "ETF"
    elif mutation == "nan":
        data["indicators"]["quote"][0]["close"][0] = float("nan")
    elif mutation == "duplicates":
        data["timestamp"][1] = data["timestamp"][0]
    elif mutation == "timezone":
        data["meta"]["exchangeTimezoneName"] = "Asia/Hong_Kong"
    else:
        data["meta"]["currency"] = "HKD"
    with pytest.raises(GlobalIndexError):
        parse_chart(payload, "SP500", now=datetime.fromisoformat("2026-11-09T18:00:00-05:00"))


def test_missing_ohlc_is_not_fabricated():
    from app.research_web.datahub.providers_global_indices import parse_chart

    payload = chart()
    payload["chart"]["result"][0]["indicators"]["quote"][0]["open"][0] = None
    row = parse_chart(payload, "SP500", now=datetime.fromisoformat("2026-11-09T18:00:00-05:00"))
    assert row["daily_bars"][0]["open"] is None
    assert any(gap["code"] == "ohlcv_incomplete" for gap in row["gaps"])


@pytest.mark.asyncio
async def test_fixed_nine_failure_rows_and_legacy_unchanged():
    from app.research_web.datahub.providers_market import MarketProvider
    from app.research_web.market_indices import CORE, TERMINAL, public_catalog, selected_indexes

    calls = []

    async def handle(request):
        calls.append(request.url)
        return httpx.Response(404, json={"chart": {"result": None, "error": {"code": "Not Found"}}})

    async with MarketProvider(transport=httpx.MockTransport(handle)) as provider:
        result = await provider.fetch("indices", index_set="global-v1")
    assert len(calls) == 9
    assert len(result["rows"]) == 9
    assert all(row["price"] is None and row["gaps"] for row in result["rows"])
    assert result["index_set"] == "global-v1"
    assert result["complete"] is False
    assert len(selected_indexes(CORE)) == 12
    assert len(selected_indexes(TERMINAL)) == 24
    assert len(public_catalog()["items"]) == 24


@pytest.mark.asyncio
async def test_cache_only_reads_and_distinct_account_set_keys(tmp_path):
    from app.research_web.market_service import MarketService

    class Provider:
        calls = 0

        async def fetch(self, section, **kwargs):
            self.calls += 1
            return {
                "rows": [],
                "summary": {},
                "complete": True,
                "pagination_complete": True,
                "index_set": kwargs["index_set"],
                "provider": "yahoo",
            }

        async def close(self):
            pass

    provider = Provider()
    service = MarketService(tmp_path / "one", provider=provider)
    assert service.overview() and provider.calls == 0
    result = await service.refresh(
        ["indices"], index_set="global-v1", idempotency_key="global-test-1"
    )
    import asyncio

    while service.request(result["request_id"])["status"] in {"pending", "running"}:
        await asyncio.sleep(0)
    assert provider.calls == 1
    assert "indices:global-v1" in service.overview()["sections"]
    restored = MarketService(tmp_path / "one")
    assert restored.overview()["sections"]["indices:global-v1"]["index_set"] == "global-v1"
    other = MarketService(tmp_path / "two")
    assert "indices:global-v1" not in other.overview()["sections"]
    await service.close()
    await restored.close()
    await other.close()


def tencent_chart(index_id):
    from app.research_web.datahub.providers_global_indices import TENCENT_SYMBOLS

    symbol = TENCENT_SYMBOLS[index_id]
    qt = [""] * 33
    qt[2:5] = [symbol[2:], "101", "100"]
    qt[30] = {
        "SP500": "2026-11-06 12:00:00",
        "HSI": "2026/11/06 12:00:00",
        "SSE": "20261106120000",
    }[index_id]
    qt[31:33] = ["1", "1"]
    return {
        "code": 0,
        "data": {
            symbol: {
                "qt": {symbol: qt},
                "day": [
                    ["2026-11-04", "98", "99", "100", "97", "0"],
                    ["2026-11-05", "99", "100", "102", "98", "200"],
                    ["2026-11-06", "100", "101", "103", "99", "300"],
                ],
            }
        },
    }


@pytest.mark.parametrize("index_id", ["SSE", "SP500", "HSI"])
def test_tencent_native_fields_and_market_local_timestamp(index_id):
    from app.research_web.datahub.providers_global_indices import parse_tencent_chart

    row = parse_tencent_chart(
        tencent_chart(index_id), index_id, now=datetime.fromisoformat("2026-11-06T20:00:00+00:00")
    )
    assert len(row["daily_bars"]) == (2 if index_id == "SP500" else 3)
    assert row["daily_bars"][0]["open"] == 98
    assert row["daily_bars"][0]["close"] == 99
    assert row["daily_bars"][0]["volume"] == 0
    assert row["source"]["provider"] == "tencent"
    assert row["source"]["volume_unit"] == "source_reported_volume"
    assert row["quote_trade_date"] == "2026-11-06"
    assert row["change_pct"] == 1


@pytest.mark.parametrize("mutation", ["adjusted", "identity", "nonfinite", "reverse"])
def test_tencent_rejects_adjusted_identity_and_bad_bars(mutation):
    from app.research_web.datahub.providers_global_indices import (
        GlobalIndexError,
        parse_tencent_chart,
    )

    payload = tencent_chart("SP500")
    data = payload["data"]["us.INX"]
    if mutation == "adjusted":
        data["qfqday"] = data.pop("day")
    elif mutation == "identity":
        data["qt"]["us.INX"][2] = ".NDX"
    elif mutation == "nonfinite":
        data["day"][0][2] = "nan"
    else:
        data["day"].reverse()
    with pytest.raises(GlobalIndexError):
        parse_tencent_chart(
            payload, "SP500", now=datetime.fromisoformat("2026-11-06T20:00:00+00:00")
        )


@pytest.mark.asyncio
@pytest.mark.parametrize("bad_payload", [None, [], "invalid"])
async def test_one_malformed_source_retains_other_eight_native_indices(bad_payload):
    from app.research_web.datahub.providers_global_indices import TENCENT_SYMBOLS
    from app.research_web.datahub.providers_market import MarketProvider
    from app.research_web.market_scoring.profiles import profile_for

    symbol_ids = {symbol: index_id for index_id, symbol in TENCENT_SYMBOLS.items()}

    async def handle(request):
        symbol = request.url.params["param"].split(",")[0]
        if symbol_ids[symbol] == "HSTECH":
            return httpx.Response(200, content=json.dumps(bad_payload))
        market = profile_for(symbol_ids[symbol])["market"]
        qt = [""] * 33
        qt[2:5] = [symbol[2:], "101", "100"]
        qt[30] = {"CN": "20261030120000", "US": "2026-10-30 12:00:00", "HK": "2026/10/30 12:00:00"}[
            market
        ]
        qt[31:33] = ["1", "1"]
        bars = [
            [
                (datetime(2026, 10, 9) + timedelta(days=i)).date().isoformat(),
                "99",
                "100" if i < 21 else "101",
                "102",
                "98",
                "0",
            ]
            for i in range(22)
        ]
        return httpx.Response(
            200, json={"code": 0, "data": {symbol: {"qt": {symbol: qt}, "day": bars}}}
        )

    async with MarketProvider(transport=httpx.MockTransport(handle)) as provider:
        result = await provider.fetch("indices", index_set="global-v1")
    assert result["complete"] is False
    assert len(result["rows"]) == 9
    assert result["missing"]["indices"] == 1
    good = [row for row in result["rows"] if row["index_id"] != "HSTECH"]
    assert len(good) == 8
    assert all(
        row["price"] == 101 and len(row["daily_bars"]) == 22 and not row["gaps"] for row in good
    )
    failed = next(row for row in result["rows"] if row["index_id"] == "HSTECH")
    assert failed["price"] is None and not failed["daily_bars"]
    assert failed["gaps"][0]["code"] == "invalid_tencent_schema"


# Overseas stock routing and unadjusted Tencent series invariants.
def query(source="auto", **kwargs):
    params = {
        "asset": "BRK.B.US",
        "asset_type": "stock",
        "frequency": "daily",
        "adjustment": "none",
        "start_date": "2024-01-02",
        "end_date": "2024-01-04",
    }
    return BusinessQuery(capability="market_bars", source=source, parameters={**params, **kwargs})


def transport(ticker="BRK.B.N", currency="USD", bars=None):
    def respond(request):
        symbol = request.url.params["param"].split(",")[0]
        assert symbol in ("usBRK.B", "usBRK.B.N", "hk00700")
        qt = [""] * 76
        qt[0], qt[2], qt[35], qt[75] = "delay", ticker, currency, currency
        day = [["2024-01-03", "10", "11", "12", "9", "500"]] if bars is None else bars
        return httpx.Response(
            200, json={"code": 0, "data": {symbol: {"qt": {symbol: qt}, "day": day}}}
        )

    return httpx.MockTransport(respond)


@pytest.mark.parametrize(
    "asset,ticker,currency,pages",
    [("BRK.B.US", "BRK.B.N", "USD", 2), ("00700.HK", "00700", "HKD", 1)],
)
def test_identity_and_units(asset, ticker, currency, pages):
    result = asyncio.run(
        fetch(query("global_indices", asset=asset), transport=transport(ticker, currency))
    )
    assert result.status == "complete" and result.pages_fetched == pages
    assert result.rows[0]["asset"] == asset and result.rows[0]["currency"] == currency
    assert result.rows[0]["volume"] == 500 and result.rows[0]["close"] == 11
    assert result.metadata["volume_unit"] is None
    assert result.metadata["source_symbol"].endswith(ticker)


@pytest.mark.parametrize(
    "kwargs,error",
    [
        ({"ticker": "BRK.N"}, "stock_identity_mismatch"),
        ({"currency": "HKD"}, "currency_mismatch"),
        ({"bars": [["2024-01-03", 10, 11, 9, 8, 1]]}, "invalid_ohlcv"),
        ({"bars": [["2024-01-03", 10, 11, 12, 9, 1]] * 2}, "invalid_series_dates"),
    ],
)
def test_reject_unrelated_or_corrupt_data(kwargs, error):
    result = asyncio.run(fetch(query("global_indices"), transport=transport(**kwargs)))
    assert result.status == "failed" and result.limitations == [error] and not result.rows


_BUYBACK = {
    "cqr": "2025-12-23",
    "FHcontent": "",
    "HGcontent": "回购105.10万股，均价604.979港元",
    "paixiri": "",
    "hgcgContent": "",
    "ggContent": "",
}
_DAY = ["2025-12-23", "613.500", "602.000", "614.500", "601.500", "15623392.000"]


def _stock_series(bars, asset="00700.HK", ticker="00700", currency="HKD"):
    request = query("global_indices", asset=asset, start_date="2025-12-23", end_date="2026-06-10")
    return asyncio.run(fetch(request, transport=transport(ticker, currency, bars)))


def test_hk_raw_day_with_notes():
    # Mix an ordinary row with the two observed note shapes in a synthetic series.
    dividend = dict(
        _BUYBACK,
        cqr="2026-06-10",
        FHcontent="末期息0.13125美元",
        HGcontent="",
        paixiri="2026-07-06",
    )
    raw = [_DAY, ["2025-12-24", 610, 612, 620, 605, 100], ["2026-06-10", 500, 510, 520, 490, 200]]
    expected = _stock_series(raw)
    actual = _stock_series([[*_DAY, _BUYBACK], raw[1], [*raw[2], dividend]])
    assert actual.status == expected.status == "complete"
    assert len(actual.rows) == 3 and actual.rows == expected.rows
    assert actual.metadata["trade_date"] == "2026-06-10"
    assert actual.metadata["currency"] == "HKD" and actual.metadata["adjustment"] == "none"


@pytest.mark.parametrize(
    "tail",
    [
        [None],
        [_BUYBACK, ""],
        [dict(_BUYBACK, cqr="2025-12-24")],
        [dict(_BUYBACK, unknown="")],
        [{k: v for k, v in _BUYBACK.items() if k != "ggContent"}],
        [dict(_BUYBACK, HGcontent=[])],
        [dict(_BUYBACK, paixiri="2025-02-29")],
    ],
)
def test_hk_invalid_note(tail):
    result = _stock_series([[*_DAY, *tail]])
    assert result.status == "failed" and result.limitations == ["invalid_series_shape"]
    assert not result.rows


def test_hk_note_keeps_market_identity_and_prices_strict():
    bars = [[*_DAY, _BUYBACK]]
    assert _stock_series(bars, ticker="09988").limitations == ["stock_identity_mismatch"]
    assert _stock_series(bars, "BRK.B.US", "BRK.B.N", "USD").limitations == ["invalid_series_shape"]
    assert _stock_series([[*_DAY[:-1], -1, _BUYBACK]]).limitations == ["invalid_ohlcv"]


def test_authorized_fallback(monkeypatch):
    catalog = broker.build_catalog(environ={}, connection_statuses={})
    for source in catalog["sources"]:
        if source["id"] == "ext_gjresearch":
            source["readiness"].update(
                configured=True,
                allowed=True,
                dependency_ready=True,
                integration_completed=True,
                health="healthy",
            )
    monkeypatch.setattr(broker, "build_catalog", lambda **kw: catalog)

    async def read(candidate):
        if candidate.provider_id == "ext_gjresearch":
            return providers.Result(status="failed", limitations=["vendor_unreachable"])
        return await fetch(candidate.query, transport=transport())

    result, selected = asyncio.run(
        reliability.execute(
            resolve=lambda excluded: broker.resolve(query(), excluded_sources=excluded),
            fetch=read,
            source_id=lambda candidate: candidate.provider_id,
        )
    )
    assert selected.provider_id == "global_indices" and result.status == "complete"
    assert result.attempted_sources[0]["failure_code"] == "vendor_unreachable"
    assert broker.resolve(query("global_indices")).provider_id == "global_indices"
