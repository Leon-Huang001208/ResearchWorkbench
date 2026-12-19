"""Index-set versioning must not contaminate the legacy fixed12 cache contract."""

import asyncio
import json
import subprocess
import sys
from pathlib import Path

import httpx
import pytest

from app.research_web.datahub import overseas_indices as oi
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.providers import ProviderError, Result
from app.research_web.datahub.providers_market import (
    MarketProvider,
    MarketProviderError,
    _Reader,
    parse_index_daily,
)
from app.research_web.market_indices import CORE, TERMINAL, public_catalog, selected_indexes


def test_catalog_identity_and_legacy_scope():
    assert len(selected_indexes(CORE)) == 12
    assert len(selected_indexes(TERMINAL)) == 24
    c = public_catalog()
    assert len({row["asset"] for row in c["items"]}) == 24
    assert {"932000.SH", "000824.SH"} <= set(c["default_pins"])
    assert all(row["return_basis"] == "price_index" for row in c["items"])
    assert all(
        ".csindex.com.cn/" in row["definition_url"]
        for row in c["items"]
        if row["publisher"] == "CSI"
    )
    assert next(x[2] for x in selected_indexes(TERMINAL) if x[0] == "932000.SH") == "2.932000"
    with pytest.raises(ValueError):
        selected_indexes("arbitrary")


@pytest.mark.asyncio
async def test_provider_index_set_is_explicit_and_unknown_rejected_before_network():
    seen = []

    async def handle(request):
        seen.append(request)
        return httpx.Response(200, json={"rc": 0, "data": None})

    async with MarketProvider(transport=httpx.MockTransport(handle)) as provider:
        with pytest.raises(MarketProviderError):
            await provider.fetch("indices", index_set="arbitrary")
        assert not seen
        legacy = await provider.fetch("indices")
        extended = await provider.fetch("indices", index_set=TERMINAL)
    assert legacy["provider_total"] == 12
    assert extended["provider_total"] == 24
    assert extended["index_set"] == TERMINAL
    assert {r["asset"] for r in extended["rows"]} == {x[0] for x in selected_indexes(TERMINAL)}


def test_history_excludes_partial_today_preserves_zero_volume_and_rejects_duplicates():
    bars = parse_index_daily(
        [
            {"day": "2026-10-22", "close": "100", "volume": "0"},
            {"day": "2026-10-23", "close": "101"},
        ],
        "2026-10-23T12:00:00+08:00",
    )
    assert bars == [{"date": "2026-10-22", "close": 100, "volume": 0}]
    with pytest.raises(MarketProviderError):
        parse_index_daily([{"day": "2026-10-22", "close": 100}] * 2, "2026-10-23")
    with pytest.raises(MarketProviderError):
        parse_index_daily([{"day": "2026-10-22", "close": 0}], "2026-10-23")


@pytest.mark.asyncio
@pytest.mark.parametrize("previous,accepted", [(100, True), (101, False)])
async def test_daily_source_success_and_cross_vendor_mismatch(previous, accepted):
    async def handle(request):
        assert request.url.host == "money.finance.sina.com.cn"
        assert request.url.params["symbol"] == "sz399372"
        assert request.url.params["scale"] == "240"
        return httpx.Response(
            200,
            json=[
                {"day": "2026-10-22", "close": "100", "volume": "0"},
                {"day": "2026-10-23", "close": "999"},
            ],
        )

    row = {
        "asset": "399372.SZ",
        "price": 110,
        "previous_close": previous,
        "as_of": "2026-10-23T10:00:00+08:00",
    }
    async with MarketProvider(transport=httpx.MockTransport(handle)) as provider:
        reader = _Reader(provider._client, asyncio.Semaphore(1))
        await provider._index_daily(reader, row)
    assert bool(row["daily_bars"]) is accepted
    if accepted:
        assert row["daily_source"]["provider"] == "sina"
        assert row["daily_source"]["historical_pit_verified"] is False
        assert row["daily_bars"] == [{"date": "2026-10-22", "close": 100, "volume": 0}]
    else:
        assert row["daily_history_status"] == "unavailable"
        assert "daily_source" not in row


# Offline checks for official denominators and the GJ external_data adapter.
def test_official_denominators_are_not_provider_counts():
    assert oi.index_coverage(None, {})["status"] == "unknown"
    rows = [
        {"Symbol": s, "Asset Type": "EQ", "Entitlement": "U.S. Classic (NASDAQ / PHLX)"}
        for s in ["COMP", "NDX", "XNDX"]
    ]
    selected = oi.nasdaq_classic_rows([*rows, {**rows[0], "Asset Type": "FI"}])
    report = oi.index_coverage(
        [r["Symbol"] for r in selected], {"COMP": "NASDAQ"}, daily=["NASDAQ"]
    )
    assert report["baseline"] == 3
    assert report["missing"]["daily"] == ["NDX", "XNDX"]
    conflict = oi.index_coverage(["COMP", "NDX"], {"COMP": "NASDAQ", "NDX": "NASDAQ"})
    assert conflict["conflicts"] == ["COMP", "NDX"]
    assert not conflict["counts"]["mapped"]


def test_hsi_names_are_candidates_not_evidence():
    row = {
        "regionId": "hongkong",
        "indexCode": "00011.00",
        "indexName": "Composite",
        "indexType": "PI",
    }
    tri = dict(row, indexCode="12000.00", indexName="Total", indexType="TRI_Grs")
    native = {
        "PUBLISHER": "恒生指数有限公司",
        "EXPIRE_DATE": None,
        "INDEX_NAME_EN": "Total",
        "INDEX_CODE": "x",
    }
    report = oi.hsi_catalog_comparison(
        [row, tri, dict(row, regionId="cross")], [native], ["hiHSCI"]
    )
    assert report["verified"]["missing"]["mapped"] == ["12000.00"]
    assert report["candidate_codes"] == {"12000.00": "x"}
    assert report["exact_name_candidates"]["counts"]["daily"] == 0


def test_index_identity_and_current_query_protocol():
    assert oi.gj_index_code("HKEXAI.HI") == "hkHKEXAI"
    assert oi.gj_index_code("HSTECHT.HI") != oi.gj_index_code("HSTECH")
    assert "EXPIRE_DATE" in oi.gj_index_catalog_args()["fields"]
    args = oi.gj_index_daily_args("HSCI.HI", "2026-12-10", "20261216")
    assert args["table"] == "hk_eq_idx_daily_price" and "action" not in args
    assert [x["value"] for x in args["filters"]] == ["hiHSCI", "20261210", "20261216"]
    assert "CURRENCY_CODE" in args["fields"]
    for invalid in ("NDX.GI", "IXIC", "AAPL.US", "HSI.HK", "hiFAKE"):
        with pytest.raises(ProviderError):
            oi.gj_index_code(invalid)
    with pytest.raises(ProviderError, match="ambiguous"):
        oi.gj_index_code("HSCI.HI", [{"SYMBOL_CODE": "hsci", "INDEX_CODE": "other"}])
    with pytest.raises(ProviderError, match="date_invalid"):
        oi.gj_index_daily_args("HSI", "20260230", "20261216")


def request(**args):
    return BusinessQuery(
        capability="external_data",
        source="ext_gjresearch",
        parameters={
            "dataset": "index_constituents",
            "arguments_json": json.dumps({"index": "HSCI.HI", **args}),
            "limit": 1,
        },
    )


def sample(*stocks):
    rows = [
        {
            "INDEX_CODE": "hiHSCI",
            "CON_STOCK_CODE": s,
            "CON_IN_DATE": "20110307",
            "CON_OUT_DATE": "20270106",
            "CSIGN": "1",
            "UPDATE_TIME": "2026-11-24",
        }
        for s in stocks
    ]
    return Result(rows=rows, pagination_complete=True, status="snapshot", provider_total=len(rows))


@pytest.mark.parametrize(
    "args",
    [
        {"page": True},
        {"page": 0},
        {"page": 10000},
        {"page_size": 2},
        {"view": "weights"},
        {"as_of": "20261216"},
        {"index": "NDX.GI"},
        {"table": "other"},
    ],
)
async def test_rejects_unsupported_requests_before_read(monkeypatch, args):
    monkeypatch.setattr(oi.gj, "fetch", lambda *a, **kw: pytest.fail("unexpected read"))
    result = await oi.fetch_index_constituents(request(**args))
    assert result.status == "failed" and not result.rows and result.limitations


async def test_current_members_page_keeps_scheduled_exit(monkeypatch):
    async def fake(query, **kwargs):
        assert query.parameters["dataset"] == "data_query"
        args = json.loads(query.parameters["arguments_json"])
        assert args["table"] == "hk_eq_idx_index_constituent"
        assert args["filters"][-1] == {"field": "CSIGN", "operator": "eq", "value": "1"}
        return sample("hk1788", "hk0700")

    monkeypatch.setattr(oi.gj, "fetch", fake)
    first = await oi.fetch_index_constituents(request(page=1))
    second = await oi.fetch_index_constituents(request(page=2))
    assert first.rows[0]["asset"] == "00700.HK" and first.metadata["has_more"]
    assert second.pagination_complete and second.provider_total == 2
    row = second.rows[0]
    assert row["asset"] == "01788.HK" and row["weight"] is None and row["current"]
    assert row["effective_to"] == "2027-01-06" and row["data_date"] == "2026-11-24"


async def test_last_allowed_page_preserves_total_and_requires_complete_source(monkeypatch):
    source = sample("hk0700")

    async def fake(query, **kwargs):
        args = json.loads(query.parameters["arguments_json"])
        assert args["limit"] == args["batch_size"] == 3000
        return source

    monkeypatch.setattr(oi.gj, "fetch", fake)
    query = request(page=9999, page_size=500)
    query.parameters["limit"] = 500
    result = await oi.fetch_index_constituents(query)
    assert result.status == "empty" and result.rows == []
    assert result.provider_total == 1 and result.metadata["page"] == 9999
    assert result.pagination_complete and not result.metadata["has_more"]

    source = sample("hk0700")
    source.pagination_complete = False
    failed = await oi.fetch_index_constituents(query)
    assert failed.status == "failed" and "gjresearch_index_incomplete" in failed.limitations


async def test_catalog_lookup_and_interval_history(monkeypatch):
    async def fake(query, **kwargs):
        args = json.loads(query.parameters["arguments_json"])
        if args["table"] == "hk_eq_idx_description":
            return Result(
                status="snapshot",
                pagination_complete=True,
                rows=[{"SYMBOL_CODE": "h20437", "INDEX_CODE": "csih20437"}],
            )
        assert args["filters"] == [{"field": "INDEX_CODE", "operator": "eq", "value": "csih20437"}]
        result = sample("sh600000")
        result.rows[0].update(INDEX_CODE="csih20437", CSIGN="0", CON_OUT_DATE="20200101")
        return result

    monkeypatch.setattr(oi.gj, "fetch", fake)
    result = await oi.fetch_index_constituents(request(index="H20437.HI", view="changes"))
    assert result.rows[0]["source_asset"] == "sh600000" and result.rows[0]["asset"] is None
    assert not result.rows[0]["current"]


def test_mismatches_and_truncation_fail_closed():
    _, _, meta = oi.gj_index_constituents_call({"index": "HSCI.HI"})
    wrong = sample("hk0700")
    wrong.rows[0]["INDEX_CODE"] = "hiHSI"
    partial = sample("hk1788")
    partial.pagination_complete = False
    for result in [wrong, partial, sample("hk0700", "hk00700")]:
        with pytest.raises(ProviderError):
            oi.normalize_index_constituents(result, meta)


async def test_retrospective_filters_full_intervals_before_paging(monkeypatch):
    async def fake(query, **kwargs):
        args = json.loads(query.parameters["arguments_json"])
        assert [f["field"] for f in args["filters"]] == ["INDEX_CODE"]
        result = sample("hk0017", "hk9901", "hk1024", "hk0700")
        result.raw = [b"future exits"]
        result.rows[0].update(CSIGN="0", CON_OUT_DATE="20241209")
        for item in result.rows[1:3]:
            item["CON_IN_DATE"] = "20241209"
        return result

    monkeypatch.setattr(oi.gj, "fetch", fake)
    old = await oi.fetch_index_constituents(request(view="retrospective", as_of="20241206"))
    assert old.provider_total == 2 and old.rows[0]["asset"] == "00017.HK"
    result = await oi.fetch_index_constituents(
        request(view="retrospective", as_of="2024-12-09", page=2)
    )
    assert result.provider_total == 3 and result.rows[0]["asset"] == "01024.HK"
    assert result.metadata["revision_after_effective_date"] == 3
    assert not result.raw and result.rows[0]["effective_to"] is None
    assert result.rows[0]["current"] is None and not result.metadata["formal_backtest_eligible"]
    assert not result.metadata["historical_point_in_time"] and result.metadata["has_more"]


def test_retrospective_rejects_unsupported_dates_and_ambiguous_members():
    args = {"view": "retrospective", "index": "HSCI.HI", "as_of": "20241209"}
    for override in (
        {"as_of": None},
        {"as_of": "20241205"},
        {"as_of": "20991231"},
        {"index": "HKEXAI.HI"},
    ):
        with pytest.raises(ProviderError):
            oi.gj_index_constituents_call({**args, **override})
    _, _, meta = oi.gj_index_constituents_call(args)
    ambiguous = sample("hk0700")
    ambiguous.rows[0].update(CSIGN="0", CON_OUT_DATE=None)
    with pytest.raises(ProviderError, match="gjresearch_index_interval_invalid"):
        oi.normalize_index_constituents(ambiguous, meta)
    for result in (sample(), sample("retired"), sample("hk0700", "hk00700")):
        with pytest.raises(ProviderError):
            oi.normalize_index_constituents(result, meta)


@pytest.mark.parametrize(
    "code,symbol",
    [
        ("02033", "HSHYLV"),
        ("02053", "HSMCHYI"),
        ("02055", "HSSCHKY"),
        ("02222", "HSIT"),
        ("02223", "HSITI"),
        ("02238", "HSSEHDE"),
        ("02096", "HSTECH2L"),
        ("02284", "HSBIO2L"),
        ("02285", "HSBIOS"),
        ("02286", "HSB2SI"),
        ("02287", "HSB2LT"),
        ("02288", "HSCEISC"),
        ("02289", "HSTECHSC"),
    ],
)
def test_hsi_verified_price_aliases(code, symbol):
    row = {
        "regionId": "hongkong",
        "indexCode": code + ".00",
        "indexShortName": symbol,
        "indexType": "PI",
        "indexName": "Sample",
    }
    assert oi.hsi_catalog_comparison([row], [], ["hi" + symbol])["verified"]["counts"]["daily"] == 1
    assert (
        oi.hsi_catalog_comparison([dict(row, indexType="TRI_Net")], [], [])["verified"]["counts"][
            "mapped"
        ]
        == 0
    )
    asset = f"HSI{code}V00.HI"
    expected = "hi" + symbol
    assert oi.gj_index_code(asset) == oi.gj_index_code(symbol + ".HI") == expected
    _, payload, meta = oi.gj_index_constituents_call({"index": asset})
    assert payload["arguments"]["filters"][0]["value"] == expected
    member = sample("hk0700")
    member.rows[0]["INDEX_CODE"] = expected
    assert oi.normalize_index_constituents(member, meta).rows[0]["asset"] == "00700.HK"
    with pytest.raises(ProviderError, match="ambiguous"):
        oi.gj_index_code(asset, [{"SYMBOL_CODE": symbol, "INDEX_CODE": "other"}])
    with pytest.raises(ProviderError, match="history_unverified"):
        oi.gj_index_constituents_call(
            {"index": asset, "view": "retrospective", "as_of": "20241209"}
        )


def test_hsi_unverified_variants_are_separate():
    for code in (
        "12033V00",
        "22033V00",
        "02033V01",
        "02290V00",
        "02096V01",
        "12287V00",
        "22287V00",
    ):
        with pytest.raises(ProviderError, match="unknown"):
            oi.gj_index_code(f"HSI{code}.HI")


def test_public_index_identities_do_not_load_gj_provider():
    snippet = (
        "import sys; "
        "from app.research_web import asset_workspace, asset_official_indices; "
        "assert 'app.research_web.datahub.providers_gjresearch' not in sys.modules"
    )
    subprocess.run(
        [sys.executable, "-c", snippet],
        cwd=Path(__file__).resolve().parents[2],
        check=True,
        timeout=30,
    )
