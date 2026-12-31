"""Account-scoped directory loading, authorization and bounded cache regressions."""

import asyncio
import json
import threading
from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web import asset_gj_directory as gj
from app.research_web.asset_directory import TTL, AssetDirectory
from app.research_web.asset_global_directory import MarketDirectory, search_gj_assets
from app.research_web.asset_hsi_regions import REGIONAL
from app.research_web.asset_official_indices import OfficialIndices, parse_directory
from app.research_web.asset_routes import router
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.providers import Result
from tests.research_web.asset_identity_cases import AssetIdentityCases


def test_polyphonic_combinations_keep_original_initial_alongside_alternatives():
    from app.research_web.asset_directory import _pinyin_alias_score

    assert _pinyin_alias_score("单行", "dh") == 270
    assert _pinyin_alias_score("单行", "dx") == 270
    assert _pinyin_alias_score("单行", "ch") == 270


@pytest.mark.asyncio
async def test_directory_timeout_keeps_resident_lease_until_actual_worker_finishes(
    tmp_path, monkeypatch
):
    from app.research_web.datahub import DataHub, providers_cjpy
    from app.research_web.datahub.providers import ProviderError
    from research_workbench_entrypoint.resident.admission import (
        MaintenanceBusy,
        file_lock,
        private_root,
    )

    private_root(tmp_path)
    monkeypatch.setenv("RESEARCH_RESIDENT_HOME", str(tmp_path))
    entered, release = threading.Event(), threading.Event()

    def blocked(*args):
        entered.set()
        release.wait(2)
        return ["SH603986"]

    monkeypatch.setattr(providers_cjpy, "_directory_step", blocked)
    monkeypatch.setattr(providers_cjpy, "DEADLINE", 0.02)
    hub = object.__new__(DataHub)
    hub.directory_fingerprint = lambda: "authorized"
    hub.connections = SimpleNamespace(read_source_secret=lambda source: "synthetic-token")
    hub.directory_tasks = set()
    task = asyncio.create_task(hub.asset_directory())
    try:
        for _ in range(100):
            if entered.is_set():
                break
            await asyncio.sleep(0.001)
        assert entered.is_set()
        await asyncio.sleep(0.04)
        assert not task.done() and providers_cjpy.active_futures()
        with pytest.raises(MaintenanceBusy), file_lock(tmp_path, "admission.lock", exclusive=True):
            pass
    finally:
        release.set()
        with pytest.raises(ProviderError, match="deadline"):
            await task
    with file_lock(tmp_path, "admission.lock", exclusive=True):
        assert not providers_cjpy.active_futures()


def directory_rows(count=6001):
    return [
        {
            "asset": f"{i:06}.SH",
            "code": f"{i:06}",
            "name": "贵州茅台" if i == 6000 else f"测试{i}",
            "exchange": "SH",
            "asset_type": "stock",
        }
        for i in range(count)
    ]


@pytest.mark.asyncio
async def test_standard_polyphonic_stock_initials_match_without_rebuilding_old_cache(tmp_path):
    names = ["招商银行", "重庆银行", "西藏矿业", "平安银行"]

    async def loader():
        return {
            "items": [{**row, "name": name} for row, name in zip(directory_rows(4), names)],
            "total_count": 4,
            "provider": "tinysoft",
        }

    index = AssetDirectory(tmp_path, loader=loader, fingerprint=lambda: "same-account")
    index.search("")
    await index.wait()
    restored = AssetDirectory(tmp_path, loader=loader, fingerprint=lambda: "same-account")
    for query, name in zip(["zsyh", "cqyh", "xzky", "payh"], names):
        assert restored.search(query)["items"][0]["name"] == name
    assert restored.search("zsyx")["items"][0]["name"] == "招商银行"
    await index.close()
    await restored.close()


@pytest.mark.asyncio
async def test_directory_coalesces_cold_load_retains_over5000_and_ranks_pinyin(tmp_path):
    calls = []
    ready = asyncio.Event()

    async def loader():
        calls.append(1)
        await ready.wait()
        return {
            "items": directory_rows(),
            "total_count": 6001,
            "provider": "tinysoft",
            "as_of": "2026-10-22",
            "retrieved_at": "2026-10-22T00:00:00Z",
            "limitations": [],
        }

    index = AssetDirectory(tmp_path, loader=loader, fingerprint=lambda: "authorized-a")
    assert index.search("gzmt")["status"] == "loading"
    index.search("6000")
    await asyncio.sleep(0)
    assert len(calls) == 1 and index.active
    ready.set()
    await index.wait()
    result = index.search("gzmt")
    assert result["status"] == "ready" and result["total_count"] == 6001
    assert result["items"][0]["asset"] == "006000.SH"
    restored = AssetDirectory(tmp_path, loader=loader, fingerprint=lambda: "authorized-a")
    assert restored.search("006000")["items"][0]["name"] == "贵州茅台"
    assert len(calls) == 1
    await index.close()
    await restored.close()


@pytest.mark.asyncio
async def test_directory_loader_cannot_start_during_resident_transaction(tmp_path, monkeypatch):
    import json

    from app.research_web.datahub import DataHub
    from app.research_web.store import StoreError
    from research_workbench_entrypoint.resident.admission import private_root

    private_root(tmp_path)
    (tmp_path / "transaction.json").write_text(json.dumps({"state": "switching"}))
    monkeypatch.setenv("RESEARCH_RESIDENT_HOME", str(tmp_path))
    hub = object.__new__(DataHub)
    calls = []

    async def loader():
        calls.append("supplier")
        return {}

    hub._asset_directory = loader
    with pytest.raises(StoreError) as error:
        await hub.asset_directory()
    assert error.value.code == "deployment_busy"
    assert calls == []


@pytest.mark.asyncio
async def test_directory_stale_keeps_same_authorization_but_configuration_change_hides_old(
    tmp_path,
):
    clock = [0.0]
    revision = ["a"]
    fail = [False]

    async def loader():
        if fail[0]:
            raise ValueError("private upstream content")
        return {
            "items": directory_rows(2),
            "total_count": 2,
            "provider": "tinysoft",
            "limitations": [],
        }

    index = AssetDirectory(
        tmp_path, loader=loader, fingerprint=lambda: revision[0], clock=lambda: clock[0]
    )
    index.search("")
    await index.wait()
    clock[0] = 86401
    fail[0] = True
    stale = index.search("")
    assert stale["status"] == "stale" and len(stale["items"]) == 2
    await index.wait()
    assert index.search("")["failure_code"] == "asset_directory_load_failed"
    revision[0] = "b"
    assert index.search("")["items"] == []
    await index.close()


@pytest.mark.asyncio
async def test_directory_denied_authorization_never_returns_cache_or_starts_loader(tmp_path):
    calls = []

    async def loader():
        calls.append(1)
        return {"items": directory_rows(1), "total_count": 1}

    def denied():
        raise ValueError("private credential diagnostic")

    index = AssetDirectory(tmp_path, loader=loader, fingerprint=denied)
    result = index.search("贵州茅台")
    assert result["status"] == "unavailable" and result["items"] == []
    assert result["failure_code"] == "asset_directory_unauthorized" and calls == []
    await index.close()


@pytest.mark.asyncio
async def test_directory_close_waits_real_loader_and_remains_active(tmp_path):
    entered = asyncio.Event()
    release = asyncio.Event()

    async def loader():
        entered.set()
        await release.wait()
        return {"items": directory_rows(1), "total_count": 1}

    index = AssetDirectory(tmp_path, loader=loader, fingerprint=lambda: "a")
    index.search("")
    await entered.wait()
    closing = asyncio.create_task(index.close())
    await asyncio.sleep(0)
    assert not closing.done() and index.active
    release.set()
    await closing
    assert not index.active


@pytest.mark.asyncio
async def test_datahub_directory_uses_account_secret_and_checks_before_and_after_await(monkeypatch):
    from app.research_web.datahub import DataHub, providers_cjpy
    from app.research_web.store import StoreError

    hub = object.__new__(DataHub)
    hub.directory_tasks = set()
    revision = ["a"]
    reads = []
    fetched = []
    hub.directory_fingerprint = lambda: revision[0]
    hub.connections = SimpleNamespace(
        read_source_secret=lambda source: reads.append(source) or "fake-account-token"
    )

    async def fetch_directory(*, token):
        fetched.append(token)
        revision[0] = "b"
        return {"items": directory_rows(1), "total_count": 1}

    monkeypatch.setattr(providers_cjpy, "fetch_directory", fetch_directory, raising=False)
    with pytest.raises(StoreError, match="配置已变化"):
        await hub.asset_directory()
    assert reads == ["tinysoft"] and fetched == ["fake-account-token"]
    assert hub.directory_tasks == set()


def test_datahub_directory_fingerprint_resolves_only_explicit_tinysoft(monkeypatch):
    import app.research_web.datahub as module
    from app.research_web.datahub import DataHub

    seen = []
    hub = object.__new__(DataHub)
    hub.closed = False
    hub._latest_probes = dict
    hub.connections = SimpleNamespace(statuses=lambda: {"tinysoft": {"configured": True}})
    hub.source_configuration_digest = lambda source: f"account-specific-{source}"
    monkeypatch.setattr(
        module,
        "resolve",
        lambda query, **kwargs: seen.append(query) or SimpleNamespace(provider_id="tinysoft"),
    )
    assert hub.directory_fingerprint() == "account-specific-tinysoft"
    assert seen[0].capability == "search_assets" and seen[0].source == "tinysoft"
    assert seen[0].allow_fallback is False


@pytest.mark.asyncio
async def test_datahub_directory_configuration_changed_during_secret_read_never_fetches(
    monkeypatch,
):
    from app.research_web.datahub import DataHub, providers_cjpy
    from app.research_web.store import StoreError

    hub = object.__new__(DataHub)
    hub.directory_tasks = set()
    revision = ["a"]
    fetched = []
    hub.directory_fingerprint = lambda: revision[0]

    def read_secret(source):
        revision[0] = "b"
        return "fake-private-token"

    async def fetch_directory(**kwargs):
        fetched.append(1)
        return {}

    hub.connections = SimpleNamespace(read_source_secret=read_secret)
    monkeypatch.setattr(providers_cjpy, "fetch_directory", fetch_directory, raising=False)
    with pytest.raises(StoreError, match="配置已变化"):
        await hub.asset_directory()
    assert fetched == [] and hub.directory_tasks == set()


@pytest.mark.asyncio
async def test_incomplete_or_oversized_directory_never_replaces_a_valid_cache(tmp_path):
    clock = [0.0]
    value = [{"items": directory_rows(1), "total_count": 1}]

    async def loader():
        return value[0]

    index = AssetDirectory(tmp_path, loader=loader, fingerprint=lambda: "a", clock=lambda: clock[0])
    index.search("")
    await index.wait()
    for replacement in [
        {"items": directory_rows(2), "total_count": 3},
        {"items": directory_rows(20001), "total_count": 20001},
    ]:
        clock[0] += 86401
        value[0] = replacement
        index.search("")
        await index.wait()
        result = index.search("")
        assert result["total_count"] == 1 and result["status"] == "stale"
        assert result["failure_code"] == "asset_directory_load_failed"
    await index.close()


@pytest.mark.asyncio
async def test_untrusted_cache_shape_is_rejected_without_breaking_search(tmp_path):
    parent = tmp_path / "asset-directory"
    parent.mkdir()
    (parent / "index.json").write_text("[]")

    async def loader():
        return {"items": directory_rows(1), "total_count": 1}

    index = AssetDirectory(tmp_path, loader=loader, fingerprint=lambda: "a")
    assert index.search("")["status"] == "loading"
    await index.wait()
    assert index.search("")["status"] == "ready"
    await index.close()


@pytest.mark.asyncio
async def test_unknown_pending_is_never_removed_and_old_cache_stays_readable(tmp_path):
    clock = [0.0]

    async def loader():
        return {"items": directory_rows(1), "total_count": 1}

    index = AssetDirectory(tmp_path, loader=loader, fingerprint=lambda: "a", clock=lambda: clock[0])
    index.search("")
    await index.wait()
    pending = tmp_path / "asset-directory" / ".pending.json"
    pending.write_bytes(b"unknown prior transaction")
    clock[0] = 86401
    assert index.search("")["status"] == "stale"
    await index.wait()
    result = index.search("")
    assert result["status"] == "stale" and result["total_count"] == 1
    assert result["failure_code"] == "asset_directory_load_failed"
    assert pending.read_bytes() == b"unknown prior transaction"
    assert len(list(pending.parent.iterdir())) == 2
    await index.close()


@pytest.mark.asyncio
async def test_directory_rejects_symlink_cache_and_revalidates_auth_after_await(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (tmp_path / "asset-directory").symlink_to(outside, target_is_directory=True)
    revision = ["a"]

    async def loader():
        revision[0] = "b"
        return {"items": directory_rows(1), "total_count": 1, "provider": "tinysoft"}

    index = AssetDirectory(tmp_path, loader=loader, fingerprint=lambda: revision[0])
    index.search("")
    await index.wait()
    assert index.search("")["items"] == []
    assert not list(outside.iterdir())
    await index.close()


# Cross-market search, pagination and account-isolation contracts, without live credentials.
HK = {
    "UID": "a",
    "STOCK_CODE": "hk9988",
    "SYMBOL_NAME": "阿里巴巴-W",
    "STATUS": "101001000",
    "SECURITYTYPE": "ORD",
    "CURRENCY_CODE": "HKD",
}
US = {
    "ID": "a",
    "SecuCode": "BABA",
    "SecuAbbr": "阿里巴巴",
    "EngName": "Alibaba Group",
    "SecuMarket": 78,
    "ListedState": 1,
    "SecuCategory": 75,
    "InnerCode": "42",
}
INDEX = {
    "UID": "idx",
    "INDEX_CODE": "csih20437",
    "SYMBOL_CODE": "h20437",
    "SYMBOL_NAME": "历史指数",
    "EXPIRE_DATE": "20250430",
}


def page(table, rows, **changes):
    meta = {
        "total_rows": len(rows),
        "row_count": len(rows),
        "has_more": False,
        "next_offset": None,
        **changes,
    }
    payload = {"structuredContent": {"result": {"table": table, "meta": meta, "data": rows}}}
    return Result(rows=rows, raw=[json.dumps(payload).encode()], status="snapshot")


@pytest.fixture
def account(tmp_path, monkeypatch):
    async def public_load(part):
        return {"items": parse_directory(part.market, _official_sample(part.market))}

    monkeypatch.setattr(OfficialIndices, "_load", public_load)
    conn = SimpleNamespace(
        root=tmp_path,
        credential_service="one",
        configured=True,
        configuration_revision=lambda source: [1],
    )
    conn.source_status = lambda source: {
        "configured": conn.configured,
        "secret_configured": conn.configured,
    }
    conn.statuses = lambda: {gj.SOURCE: conn.source_status(gj.SOURCE)}

    async def fetch(query, **kwargs):
        args = json.loads(query.parameters["arguments_json"])
        assert query.source == gj.SOURCE and args["batch_size"] == 500 and "limit" not in args
        table = args["table"]
        rows = {
            "hk_eq_description": [
                HK,
                dict(HK, UID="b", STOCK_CODE="hk0700", SYMBOL_NAME="腾讯控股"),
                dict(HK, UID="c", ISTEMPORARYSYMBOL="1"),
            ],
            "us_secu_main": [
                US,
                dict(US, ID="b", SecuCode="AAPL", SecuAbbr="苹果", EngName="Apple Inc."),
                dict(
                    US,
                    ID="f",
                    SecuCode="AAPI",
                    SecuAbbr="Apple iSports Group Inc",
                    EngName="Apple iSports Group Inc",
                    InnerCode="43",
                ),
                dict(US, ID="c", SecuCode="BRK.B", SecuAbbr="伯克希尔", EngName="Berkshire"),
                dict(US, ID="d", ListedState=5),
                dict(US, ID="e", SecuCategory=62),
            ],
            "hk_eq_idx_description": [INDEX],
        }[table]
        return page(table, rows)

    monkeypatch.setattr(gj.providers, "fetch", fetch)

    async def domestic():
        return {
            "items": [
                {
                    "asset": "600519.SH",
                    "code": "600519",
                    "name": "贵州茅台",
                    "asset_type": "stock",
                    "exchange": "SH",
                }
            ]
        }

    hub = SimpleNamespace(
        connections=conn,
        closed=False,
        transport=None,
        directory_tasks=set(),
        _latest_probes=dict,
        directory_fingerprint=lambda: "cn",
        asset_directory=domestic,
    )
    return MarketDirectory(tmp_path, SimpleNamespace(datahub=hub)), conn


@pytest.mark.asyncio
async def test_shared_rank_and_account_scope(account, monkeypatch):
    directory, conn = account
    assert directory.search("albb")["status"] == "loading"
    await directory.wait()
    assert not directory.active
    for text in ("阿里巴巴", "albb"):
        result = directory.search(text)
        assert {r["asset"] for r in result["items"]} == {"09988.HK", "BABA.US"}
    for text, asset in [
        ("gzmt", "600519.SH"),
        ("9988", "09988.HK"),
        ("0700.HK", "00700.HK"),
        ("腾讯", "00700.HK"),
        ("Apple", "AAPL.US"),
        ("brk.b", "BRK.B.US"),
        ("baba.us", "BABA.US"),
        ("道琼斯工业平均指数", "DJI"),
        ("IXIC", "NASDAQ"),
        ("NDX", "NDX.GI"),
        ("恒指", "HSI"),
        ("HSCI", "HSCI.HI"),
    ]:
        assert directory.search(text, 1)["items"][0]["asset"] == asset
    assert directory.search("00011.00")["items"][0]["official_code"] == "00011.00"
    entry = directory.search("历史指数")["items"][0]
    assert (entry["asset"], entry["provider_code"], entry["expire_date"]) == (
        "H20437.HI",
        "csih20437",
        "20250430",
    )
    assert directory.search("阿里巴巴", market="US")["items"][0]["security_type"] == "ADR"
    assert directory.search("BABA", market="HK", asset_type="stock")["items"] == []
    assert len(directory.offline_snapshot()["items"]) == 1
    conn.configured = False
    assert directory.search("阿里巴巴")["items"] == []
    assert directory.search("gzmt")["items"][0]["market"] == "CN"
    conn.configured = True
    conn.credential_service = "two"
    assert directory.search("阿里巴巴")["items"] == []
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "0")
    await directory.wait()
    assert directory.search("阿里巴巴")["items"] == []
    assert not directory.offline_snapshot()["items"]
    await directory.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("issue", ["duplicate", "empty", "gap", "changed_total"])
async def test_page_integrity(issue):
    async def fetch(query):
        offset = json.loads(query.parameters["arguments_json"])["offset"]
        if not offset:
            return page(
                "hk_eq_description",
                [HK],
                total_rows=2,
                has_more=True,
                next_offset=2 if issue == "gap" else 1,
            )
        rows = [] if issue == "empty" else [dict(HK, UID="a" if issue == "duplicate" else "b")]
        return page("hk_eq_description", rows, total_rows=3 if issue == "changed_total" else 2)

    with pytest.raises(ValueError, match="directory_page"):
        await gj.load_pages("HK.stock", fetch)


@pytest.mark.asyncio
async def test_provider_reuses_complete_cache_and_stale_scope(account, monkeypatch):
    directory, conn = account
    directory.search("BABA.US")
    await directory.wait()
    query = BusinessQuery(
        capability="search_assets",
        source=gj.SOURCE,
        parameters={"market": "US", "asset_type": "stock", "query": "阿里"},
    )
    result = await search_gj_assets(query, connections=conn)
    assert (
        result.status == "snapshot"
        and result.rows[0]["asset"] == "BABA.US"
        and not result.pages_fetched
    )
    part = directory.partitions["US.stock"]
    cached = dict(part.record, items=[dict(row, currency="USD") for row in part.record["items"]])
    assert all(row["currency"] is None for row in part.validate_items(cached))
    part.clock = lambda: part.record["loaded_at"] + TTL + 1

    async def failure():
        raise ValueError("directory_page_gap")

    monkeypatch.setattr(part, "loader", failure)
    assert directory.search("BABA.US")["status"] == "stale"
    await directory.wait()
    result = directory.search("BABA.US", asset_type="stock")
    assert (
        result["items"][0]["asset"] == "BABA.US"
        and result["failure_code"] == "asset_directory_load_failed"
    )
    conn.configured = False
    assert not (await search_gj_assets(query, connections=conn)).rows
    await directory.close()


def test_route_market_filter_and_conflict(account):
    directory, _ = account
    app = FastAPI()
    app.include_router(router)
    app.state.research = SimpleNamespace(asset_workspace=SimpleNamespace(directory=directory))
    with TestClient(app) as client:
        url = "/api/research/assets/search"
        assert client.get(url, params={"q": "BABA.US", "market": "HK"}).status_code == 422
        assert client.get(url, params={"market": "XX"}).status_code == 422
        assert client.get(url, params={"q": "a" * 121}).status_code == 422
        assert client.get(url, params={"q": "a" * 120, "asset_type": "index"}).status_code == 200
        resp = client.get(url, params={"market": "US", "asset_type": "index", "q": "标普 500"})
        assert resp.json()["items"][0]["asset"] == "SP500"


@pytest.mark.parametrize("key", ["HK.stock", "US.stock"])
@pytest.mark.parametrize(
    "value,reason",
    [
        (None, None),
        ("", None),
        ("00000000", None),
        ("0000-00-00", None),
        ("20200101", "delist_date"),
        ("2099-01-01", None),
        ("20261217", "delist_date"),
        ("2026-12-18", "delist_date"),
        ("20261219", None),
        ("20250230", "invalid_delist_date"),
        (0, "invalid_delist_date"),
    ],
)
def test_gj_delisting_matches_profile(monkeypatch, key, value, reason):
    from collections import Counter
    from datetime import datetime

    from app.research_web.datahub import gjresearch_equities as eq

    class Clock:
        @staticmethod
        def now(zone):
            return datetime(2026, 12, 18, 12, tzinfo=zone)

    monkeypatch.setattr(eq, "datetime", Clock)

    hk = key == "HK.stock"
    row = dict(HK, DELIST_DATE=value) if hk else dict(US, DelistingDate=value)
    asset = "09988.HK" if hk else "BABA.US"
    excluded = Counter()
    item = gj._normalize(key, row, excluded)
    if reason is None:
        assert item["asset"] == eq._profile([row], hk, asset)["asset"] == asset
        assert not excluded
    else:
        assert item is None and excluded == {reason: 1}
        error = "date_invalid" if reason == "invalid_delist_date" else "inactive_or_unsupported"
        with pytest.raises(gj.providers.ProviderError, match=error):
            eq._profile([row], hk, asset)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "key,priority",
    [("HK.stock", False), ("US.stock", False), ("US.stock", True), ("HK.index", False)],
)
async def test_gj_delisting_retires_only_legacy_stock_cache(account, key, priority):
    import hashlib

    directory, conn = account
    part = gj.GJDirectory(conn.root, key, conn, priority=priority)
    try:
        part.snapshot()
        await part.wait()
        assert part.snapshot(refresh=False)["items"]
        scope = gj._revision(conn, key)
        with gj._epoch_directory(conn.root, scope) as parent:
            epoch = gj._epoch(parent, create=False)
        partition = b"priority" if priority else b"full"
        legacy = hashlib.sha256(scope.encode() + partition + epoch).hexdigest()
        assert (part.fingerprint() == legacy) == (key == "HK.index")
    finally:
        await asyncio.gather(directory.close(), part.close())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "key,priority", [("HK.stock", False), ("US.stock", False), ("US.stock", True)]
)
async def test_gj_delisting_local_midnight(account, monkeypatch, key, priority):
    from datetime import UTC, datetime, timedelta

    from app.research_web.datahub import gjresearch_equities as eq

    directory, conn = account
    hk = key == "HK.stock"
    asset = "09988.HK" if hk else "BABA.US"
    row = dict(HK, DELIST_DATE="20261218") if hk else dict(US, DelistingDate="2026-12-18")
    other = dict(HK, UID="b", STOCK_CODE="hk0700") if hk else dict(US, ID="b", SecuCode="AAPL")
    now = datetime(2026, 12, 17, 16, tzinfo=UTC) if hk else datetime(2026, 12, 18, 5, tzinfo=UTC)
    now -= timedelta(seconds=1)

    class Clock:
        @staticmethod
        def now(zone):
            return now.astimezone(zone)

    async def fetch(query, **kwargs):
        return page(gj.TABLES[key][0], [row, other])

    monkeypatch.setattr(eq, "datetime", Clock)
    monkeypatch.setattr(gj.providers, "fetch", fetch)
    part = gj.GJDirectory(conn.root, key, conn, priority=priority)
    cold = gj.GJDirectory(conn.root, key, conn, priority=priority)
    try:
        part.snapshot()
        await part.wait()
        assert eq._profile([row], hk, asset)["asset"] == asset
        assert part.snapshot(refresh=False)["total_count"] == 2
        now += timedelta(seconds=1)
        with pytest.raises(gj.providers.ProviderError, match="inactive_or_unsupported"):
            eq._profile([row], hk, asset)
        for cache in (part, cold):
            result = cache.snapshot(refresh=False)
            assert result["total_count"] == result["coverage"]["included"] == 1
            assert result["items"][0]["asset"] == ("00700.HK" if hk else "AAPL.US")
            assert result["coverage"]["excluded"]["delist_date"] == 1
            assert cache.snapshot(refresh=False) == result
            monkeypatch.setattr(
                cache, "clock", lambda cache=cache: cache.record["loaded_at"] + 86401
            )
            assert cache.snapshot(refresh=False) == {**result, "status": "stale"}
    finally:
        await asyncio.gather(directory.close(), part.close(), cold.close())


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "excluded", [{"delist_date": "1"}, {"delist_date": -1}, {"delist_date": True}, ["delist_date"]]
)
async def test_gj_rejects_corrupt_delisting_counts_on_disk(account, excluded):
    directory, conn = account
    part = gj.GJDirectory(conn.root, "HK.stock", conn)
    cold = gj.GJDirectory(conn.root, "HK.stock", conn)
    try:
        part.snapshot()
        await part.wait()
        path = part.root / "index.json"
        record = json.loads(path.read_text(encoding="utf-8"))
        record["items"][0]["delisting_date"] = "2000-01-01"
        record["coverage"]["excluded"] = excluded
        path.write_text(json.dumps(record), encoding="utf-8")
        assert cold.snapshot(refresh=False)["items"] == []
        assert cold.record is None
        cold.snapshot()
        await cold.wait()
        assert cold.snapshot(refresh=False)["items"]
    finally:
        await asyncio.gather(directory.close(), part.close(), cold.close())


REGIONAL_SCOPES = (
    (("01041.00", "11041.00", "21041.00"), ("HK",)),
    (("01044.00",), ("HK",)),
    (("01045.00", "11045.00", "21045.00"), ("HK",)),
    (("01047.00", "11047.00", "21047.00"), ("HK",)),
    (("02000.00", "12000.00", "22000.00"), ("HK",)),
    (("02005.00", "12005.00", "22005.00"), ("HK",)),
    (("02013.00", "12013.00", "22013.00"), ("HK",)),
    (("02024.00", "12024.00", "22024.00"), ("HK",)),
    (("02073.00", "12073.00", "22073.00"), ("HK",)),
    (("02081.00", "12081.00", "22081.00"), ("HK",)),
    (("02086.00", "12086.00", "22086.00"), ("HK",)),
    (("02089.00", "12089.00", "22089.00"), ("HK",)),
    (("02094.00", "12094.00", "22094.00"), ("HK",)),
    (("02113.00", "12113.00", "22113.00"), ("HK",)),
    (("02114.00", "12114.00", "22114.00"), ("HK",)),
    (("02121.00", "12121.00", "22121.00"), ("HK",)),
    (("02136.00", "12136.00", "22136.00"), ("HK",)),
    (("02137.00", "12137.00", "22137.00"), ("HK",)),
    (("02162.00", "12162.00", "22162.00"), ("HK",)),
    (("02165.00", "12165.00", "22165.00"), ("HK",)),
    (("02168.00",), ("HK",)),
    (("02169.00",), ("HK",)),
    (("02192.00",), ("HK",)),
    (("02272.00", "12272.00", "22272.00"), ("HK",)),
    (("02273.00", "12273.00", "22273.00"), ("HK",)),
    (("02274.00", "12274.00", "22274.00"), ("HK",)),
    (("02282.00", "12282.00", "22282.00"), ("HK",)),
    (("03100.00", "13100.00", "23100.00"), ("HK", "US")),
    (("03101.00", "13101.00", "23101.00"), ("HK", "US")),
    (("03102.00", "13102.00", "23102.00"), ("HK", "US")),
    (("03103.00", "13103.00", "23103.00"), ("HK", "US")),
    (("03104.00", "13104.00", "23104.00"), ("HK", "US")),
    (("03105.00", "13105.00", "23105.00"), ("HK", "US")),
    (("03106.00", "13106.00", "23106.00"), ("HK", "US")),
    (("03107.00", "13107.00", "23107.00"), ("HK", "US")),
    (("03108.00", "13108.00", "23108.00"), ("HK", "US")),
    (("03109.00", "13109.00", "23109.00"), ("HK", "US")),
    (("03110.00", "13110.00", "23110.00"), ("US",)),
    (("03400.00",), ("HK",)),
    (("03401.00",), ("HK",)),
    (("03402.00",), ("HK",)),
    (("03403.00",), ("HK",)),
)


def _official_sample(market):
    if market in ("HK", "HS"):
        rows = [
            {
                "indexCode": code,
                "indexName": "Demo " + code,
                "indexType": "PI",
                "regionId": "hongkong",
            }
            for code in ("00001.00", "00011.00", "00014.00", "02083.00", "00001.01")
        ]
        rows.append(dict(rows[0], regionId="crossmarket"))
        rows.extend(
            {
                "indexCode": code,
                "indexName": identity.name,
                "indexShortName": identity.short,
                "indexType": identity.version,
                "indexSeriesCode": identity.series,
                "regionId": identity.region,
            }
            for code, identity in REGIONAL.items()
        )
        return json.dumps({"code": "0", "data": rows}).encode()
    from openpyxl import Workbook

    book = Workbook()
    sheet = book.active
    sheet.title = "Index Directory"
    sheet.append(["Symbol", "Name", "Asset Type", "Entitlement", "Currency"])
    for code in ("COMP", "NDX", "ABAQ", "XCMP", "XNDX", "NDXT"):
        sheet.append([code, "Demo " + code, "EQ", "U.S. Classic (NASDAQ / PHLX)", "USD"])
    sheet.append(["OTHER", "Other", "EQ", "other", "USD"])
    out = BytesIO()
    book.save(out)
    return out.getvalue()


@pytest.mark.asyncio
async def test_official_search_identity_and_aliases(account):
    directory, _ = account
    directory.search("Demo", asset_type="index")
    await directory.wait()
    result = directory.search("Demo", asset_type="index")
    assert result["directories"]["HK.official"]["total_count"] == 5
    assert result["directories"]["US.official"]["total_count"] == 6
    hits = {item["asset"]: item for item in result["items"]}
    assert len(hits) == len(result["items"]) == 11
    for asset in ("HSI", "HSCEI", "HSTECH", "HSCI.HI"):
        assert hits[asset]["index_type"] == "PI"
    assert "currency" not in hits["HSCI.HI"] and not hits["HSCI.HI"]["directory_only"]
    for asset in ("NASDAQ", "NDX.GI", "NDXT.GI", "XCMP.GI", "XNDX.GI"):
        assert hits[asset]["currency"] == "USD"
        assert hits[asset]["entitlement"] == "U.S. Classic (NASDAQ / PHLX)"
        if asset != "NASDAQ":
            assert hits[asset]["directory_only"] and hits[asset]["provider"] == "nasdaq_directory"
    for asset in ("HSI", "HSCEI", "HSTECH", "NASDAQ"):
        assert hits[asset]["provider"] == "global_indices" and hits[asset]["source_symbol"]
    assert hits["HSI"]["official_code"] == "00001.00"
    assert hits["NASDAQ"]["official_code"] == "COMP"
    assert hits["NDX.GI"]["directory_only"]
    for text, asset in [("00001.01", "HSI00001V01.HI"), ("ABAQ", "ABAQ.GI")]:
        item = directory.search(text, 1, asset_type="index")["items"][0]
        assert item["asset"] == asset and item["directory_only"]
        assert "provider_code" not in item and "source_symbol" not in item
    await directory.close()


@pytest.mark.asyncio
async def test_business_official_index_search_matches_web(account, monkeypatch):
    directory, conn = account
    for market, code in (("US", "ABAQ.GI"), ("US", "NDX.GI"), ("HK", "HSI00001V01.HI")):
        params = {"market": market, "asset_type": "index", "query": code}
        query = BusinessQuery(capability="search_assets", source=gj.SOURCE, parameters=params)
        directory.search(**params)
        await directory.wait()
        result = await search_gj_assets(query, connections=conn)
        assert result.rows == directory.search(**params)["items"]
        assert result.rows[0]["asset"] == code and result.rows[0]["directory_only"]
        assert result.rows[0]["provider"] in ("hang_seng_indexes", "nasdaq_directory")
        assert result.pagination_complete and not result.limitations
    await directory.close()

    async def unavailable(part):
        raise TimeoutError()

    monkeypatch.setattr(OfficialIndices, "_load", unavailable)
    result = await search_gj_assets(query, connections=conn)
    assert not result.pagination_complete
    assert any(code.startswith("HK.official:") for code in result.limitations)


@pytest.mark.asyncio
async def test_regional_index_search(account):
    directory, conn = account
    directory.search(".HSID", asset_type="index")
    await directory.wait()
    scopes = {code: markets for codes, markets in REGIONAL_SCOPES for code in codes}
    assert set(REGIONAL) == set(scopes) and len(scopes) == 110
    for market, count in (("ALL", 110), ("HK", 107), ("US", 33)):
        result = directory.search(".HSID", 1, market=market, asset_type="index")
        assert result["matched_count"] == count and len(result["items"]) == 1
        assert result["directories"]["HS.official"]["total_count"] == count
    for word in ("dummy", "totalreturn"):
        assert not directory.search(word, asset_type="index")["items"]
    assert not directory.search("HSUST", asset_type="stock")["items"]
    assert REGIONAL["11047.00"].short == "HSCMS TRI" and REGIONAL["01047.00"].short == "HSMHSUS"
    assert REGIONAL["13100.00"].series == REGIONAL["23100.00"].series == "dummy"
    for codes, markets in REGIONAL_SCOPES:
        for code, version in zip(codes, ("PI", "TRI_Grs", "TRI_Net"), strict=False):
            assert REGIONAL[code].family == codes[0] and REGIONAL[code].version == version
    for code, markets in scopes.items():
        region = "overseas" if markets == ("US",) else "cross"
        short, version = REGIONAL[code].short, REGIONAL[code].version
        asset = "HSI" + code.replace(".", "V") + ".HSID"
        row = directory.search(asset)["items"][0]
        assert row["official_code"] == code and row["index_type"] == version
        assert row["region_id"] == region and row["directory_only"] == (code not in MAPPED)
        canonical = MAPPED[code][0] + ".HI" if code in MAPPED else asset
        assert row["asset"] == canonical
        assert not {"exchange", "provider_code", "currency", "source_symbol"}.intersection(row)
        for text in (short, code, row["name"]):
            assert directory.search(text, 1)["items"] == [row]
        for market in ("HK", "US", "ALL"):
            allowed = market == "ALL" or market in markets
            assert row["search_markets"] == list(markets)
            assert directory.search(asset, market=market)["items"] == ([row] if allowed else [])
            if code in MAPPED:
                assert directory.search(canonical, market=market)["items"] == (
                    [row] if allowed else []
                )
        assert not directory.search(code, market="CN", asset_type="index")["items"]
    params = {"market": "ALL", "query": "HSUST", "asset_type": "index"}
    query = BusinessQuery(capability="search_assets", source=gj.SOURCE, parameters=params)
    result = await search_gj_assets(query, connections=conn)
    assert result.rows == directory.search(**params)["items"]
    assert result.provider_total == 3 and result.pagination_complete
    conn.configured = False
    denied = await search_gj_assets(query, connections=conn)
    assert not denied.rows and denied.limitations == ["asset_directory_unauthorized"]
    await directory.close()


MAPPED = {
    "03101.00": ("HSUST", "hiHSUST"),
    "03102.00": ("HSUSB", "hiHSUSB"),
    "02094.00": ("HSSSHTS", "hiHSSSHTS"),
    "02162.00": ("SCCEA", "hiSCCEA"),
    "03100.00": ("HSCNE", "hiHSCNE"),
    "01041.00": ("AHXAH", "hiAHXAH"),
}


def test_regional_price_sources():
    from app.research_web.asset_global_directory import _merge
    from app.research_web.datahub.overseas_indices import gj_index_code
    from app.research_web.datahub.providers import ProviderError
    from app.research_web.datahub.task_contracts import business_query

    official = {
        "HS.official": {"items": parse_directory("HS", _official_sample("HS")), "status": "ready"}
    }
    for code, (symbol, native) in MAPPED.items():
        canonical = symbol + ".HI"
        _, query = business_query(
            "search_assets",
            {"request_id": "r", "asset_type": "index", "market": "US", "query": canonical},
        )
        assert query.source == gj.SOURCE
        raw = {
            "SYMBOL_CODE": symbol,
            "INDEX_CODE": native,
            "INCOME_PROCESSING_METHOD": 651001001,
            "PUBLISHER": "恒生指数有限公司",
            "EXPIRE_DATE": None,
        }
        assert gj_index_code(canonical, [raw]) == gj_index_code(native, [raw]) == native
        for rows in (
            [],
            [raw, raw],
            [dict(raw, SYMBOL_CODE="OTHER")],
            [dict(raw, INDEX_CODE=native + "N")],
            [dict(raw, INCOME_PROCESSING_METHOD="651001002")],
            [dict(raw, EXPIRE_DATE="20261201")],
            [dict(raw, PUBLISHER="OTHER")],
        ):
            with pytest.raises(ProviderError):
                gj_index_code(canonical, rows)
        row = {
            "asset": canonical,
            "code": symbol,
            "market": "HK",
            "asset_type": "index",
            "provider": gj.SOURCE,
            "provider_code": native,
            "publisher": raw["PUBLISHER"],
            "return_basis_code": "651001001",
            "aliases": [native],
            "name": "价格" + symbol,
            "pinyin_abbr": "",
            "directory_only": True,
        }
        vendor = {"HK.index": {"items": [row], "status": "ready"}}
        legacy = "HSI" + code.replace(".", "V") + ".HSID"
        for sources in (vendor, {**official, **vendor}, {**vendor, **official}):
            for text in (canonical, legacy, code, REGIONAL[code].name, row["name"]):
                hits = _merge(text, 10, ["HK.index"], sources)["items"]
                assert [x["asset"] for x in hits].count(canonical) == 1
                assert hits[0]["provider_code"] == native and not hits[0]["directory_only"]
                assert hits[0]["index_type"] == "PI" and hits[0]["search_markets"] == list(
                    REGIONAL[code].markets
                )
        row["provider_code"] += "N"
        hits = _merge(canonical, 10, ["HK.index"], {**vendor, **official})["items"]
        assert [x["provider"] for x in hits] == ["hang_seng_indexes"]


def test_regional_contract_routes_only_search():
    from app.research_web.datahub.task_contracts import business_query

    asset = "HSI03101V00.HSID"
    params = {"request_id": "r", "query": asset, "asset_type": "index", "market": "ALL"}
    for market in ("HK", "US", "ALL"):
        _, query = business_query("search_assets", dict(params, market=market))
        assert query.source == gj.SOURCE and query.parameters["query"] == asset
    for invalid in (
        {"market": "CN"},
        {"asset_type": "stock"},
        {"asset_type": "options"},
        {"asset_type": "all", "exchange": "ALL"},
        {"asset_type": "all", "board": "main"},
    ):
        with pytest.raises(ValueError):
            business_query("search_assets", {**params, **invalid})
    for tool in ("quote", "profile", "kline", "constituents"):
        for field in ("windcode", "index"):
            with pytest.raises(ValueError):
                business_query("get_index_" + tool, {"request_id": "r", field: asset})
    for batch in (
        {"assets": ["000300.SH", asset]},
        {"windcode": "000300.SH", "indexes": [asset.lower()]},
        {"windcode": "000300.SH", "indexes": asset},
    ):
        with pytest.raises(ValueError, match="directory_only_index"):
            business_query("get_index_quote", {"request_id": "r", **batch})


def test_regional_identity_isolated():
    original = json.loads(_official_sample("HK"))
    rows = original["data"]
    original_row = next(row for row in rows if row["indexCode"] == "13105.00")
    remaining = [row for row in rows if row is not original_row]
    cases = [remaining, rows + [original_row]]
    for patch in (
        {"regionId": "hongkong"},
        {"indexType": "PI"},
        {"indexShortName": "HSUST"},
        {"indexSeriesCode": "hsush"},
        {"indexName": "Renamed before confirmation"},
    ):
        cases.append(remaining + [dict(original_row, **patch)])
    for case in cases:
        broken = json.dumps(dict(original, data=case))
        assert {x["code"] for x in parse_directory("HS", broken)} == set(REGIONAL) - {
            "03105.00",
            "13105.00",
            "23105.00",
        }
        assert len(parse_directory("HK", broken)) == 5


@pytest.mark.asyncio
async def test_regional_partial_scoped(account, monkeypatch):
    directory, conn = account
    sample = json.loads(_official_sample("HS"))
    sample["data"] = [r for r in sample["data"] if r["indexCode"] != "03403.00"]

    async def load(part):
        return {
            "items": parse_directory(
                part.market,
                json.dumps(sample) if part.market == "HS" else _official_sample(part.market),
            )
        }

    monkeypatch.setattr(OfficialIndices, "_load", load)
    asset = "HSI03101V00.HSID"
    directory.search(asset)
    await directory.wait()
    assert directory.search(asset, market="US")["complete"]
    hk = directory.search(asset, market="HK")
    assert hk["items"] and not hk["complete"] and hk["limitations"] == ["HS.official:partial"]
    assert not directory.search("HSI03403V00.HSID")["items"]
    query = BusinessQuery(
        capability="search_assets",
        source=gj.SOURCE,
        parameters={"query": asset, "market": "HK", "asset_type": "index"},
    )
    result = await search_gj_assets(query, connections=conn)
    assert (
        result.status == "partial" and not result.pagination_complete and result.rows == hk["items"]
    )
    await directory.close()


@pytest.mark.asyncio
async def test_regional_single_request(tmp_path, monkeypatch):
    requests = []

    async def download(part):
        requests.append(part.market)
        return _official_sample("HK")

    monkeypatch.setattr(OfficialIndices, "_download", download)
    hk = OfficialIndices(tmp_path, "HK")
    regional = OfficialIndices(tmp_path, "HS", shared=hk)
    hk.snapshot()
    regional.snapshot()
    await asyncio.gather(hk.wait(), regional.wait())
    assert requests == ["HK"]
    assert hk.snapshot()["total_count"] == 5 and regional.snapshot()["total_count"] == 110
    await asyncio.gather(hk.close(), regional.close())


def test_official_metadata_requires_exact_identity():
    from app.research_web.asset_global_directory import _merge

    def lookup(row=None, key="US.official"):
        snapshots = {key: {"status": "ready", "items": [row]}} if row else {}
        return _merge("NDX.GI", 1, ["US.index"], snapshots)["items"][0]

    original = lookup()
    row = next(r for r in parse_directory("US", _official_sample("US")) if r["code"] == "NDX")
    assert "currency" not in original and "entitlement" not in original
    assert lookup(dict(row, currency="EUR"))["currency"] == "EUR"
    assert "currency" not in lookup(dict(row, currency=" "))
    assert lookup(dict(row, market="HK")) == original
    assert lookup(dict(row, provider="unrelated")) == original
    assert lookup(dict(row, official_code="OTHER")) == original
    assert lookup(dict(row, code="OTHER")) == original
    assert lookup(dict(row, asset="XNDX.GI")) == original
    assert lookup(row, "HK.official") == original
    assert lookup() == original
    conflict = dict(row, code="COMP", official_code="COMP", asset="NASDAQ", currency="EUR")
    snapshots = {"US.official": {"status": "ready", "items": [conflict]}}
    assert _merge("NASDAQ", 1, ["US.index"], snapshots)["items"][0]["currency"] == "USD"


def test_official_directory_rejects_ambiguous_or_partial_data():
    payload = json.loads(_official_sample("HK"))
    payload["data"].append(payload["data"][0])
    with pytest.raises(ValueError, match="invalid_official_directory"):
        parse_directory("HK", json.dumps(payload))
    payload["data"] = payload["data"][:1]
    with pytest.raises(ValueError, match="incomplete_official_directory"):
        parse_directory("HK", json.dumps(payload))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "key,priority", [("HK.stock", False), ("US.stock", False), ("US.stock", True)]
)
@pytest.mark.parametrize(
    "error", ["gjresearch_data_access_denied", "gjresearch_credential_missing", "timeout", "empty"]
)
async def test_gj_refresh_authorization_scope(account, monkeypatch, key, priority, error):
    directory, conn = account
    clock = [100.0]
    readers = []

    def reader(prefer=priority, root=conn.root, table=key):
        part = gj.GJDirectory(root, table, conn, priority=prefer)
        part.clock = lambda: clock[0]
        readers.append(part)
        return part

    other = conn.root / "other"
    other.mkdir()
    target = reader()
    opposite = not priority if key == "US.stock" else priority
    sibling = reader(opposite)
    warm = reader()
    racing = reader(opposite)
    separate = reader(root=other)
    independent = reader(False, table="HK.index")
    started, release = asyncio.Event(), asyncio.Event()
    original = gj.providers.fetch

    async def fetch(query, **kwargs):
        if any(asyncio.current_task() is item.task for item in directory.partitions.values()):
            raise TimeoutError
        if asyncio.current_task() is racing.task:
            started.set()
            await release.wait()
        if asyncio.current_task() is target.task and clock[0] > 100:
            if error == "timeout":
                raise TimeoutError
            if error == "empty":
                return page(gj.TABLES[key][0], [], total_rows=1)
            return Result(limitations=[error])
        return await original(query, **kwargs)

    monkeypatch.setattr(gj.providers, "fetch", fetch)

    def visible(part):
        return bool(part.snapshot(refresh=False)["items"])

    try:
        for part in (target, sibling, separate, independent):
            part.snapshot()
            await part.wait()
            assert visible(part)
        assert visible(warm)
        clock[0] += TTL + 1
        racing.snapshot()
        await asyncio.wait_for(started.wait(), 2)
        assert target.snapshot()["status"] == "stale"
        await target.wait()
        transient = error in ("timeout", "empty")
        for part in (target, warm, reader(), sibling):
            assert visible(part) is transient
        assert visible(separate) and visible(independent)
        if not transient:
            assert target.snapshot()["failure_code"] == "asset_directory_unauthorized"
            assert not target.active
            assert not warm.offline_snapshot()["items"]
            assert not directory.search("阿里巴巴", market=key[:2], asset_type="stock")["items"]
            await directory.close()
        release.set()
        await racing.wait()
        assert visible(racing) is transient
        assert visible(reader()) is transient
        recovered = reader()
        recovered.snapshot()
        await recovered.wait()
        assert visible(recovered) and visible(reader())
        if key == "US.stock":
            assert visible(reader(opposite)) is transient
    finally:
        release.set()
        await asyncio.gather(directory.close(), *(part.close() for part in readers))


@pytest.mark.asyncio
async def test_gj_epoch_write_failure_and_unsafe_marker_hide_cache(account, monkeypatch):
    directory, conn = account
    part = gj.GJDirectory(conn.root, "HK.stock", conn)
    warm = gj.GJDirectory(conn.root, "HK.stock", conn)
    try:
        part.snapshot()
        await part.wait()
        assert warm.snapshot(refresh=False)["items"]
        part.clock = lambda: 10**10

        async def denied(*args, **kwargs):
            return Result(limitations=["gjresearch_data_access_denied"])

        original_replace = gj.os.replace

        def no_replace(src, dst, **kwargs):
            if dst == "epoch":
                raise OSError("synthetic rename failure")
            return original_replace(src, dst, **kwargs)

        with monkeypatch.context() as patch:
            patch.setattr(gj.providers, "fetch", denied)
            patch.setattr(gj.os, "replace", no_replace)
            assert part.snapshot()["status"] == "stale"
            await part.wait()
        for candidate in (warm, part, gj.GJDirectory(conn.root, "HK.stock", conn)):
            assert candidate.snapshot(refresh=False)["status"] == "unavailable"
        (marker,) = conn.root.glob(".gj-directory-*/epoch")
        assert len(list(marker.parent.glob("pending-*"))) == 1
        assert not warm.snapshot()["items"]
        await warm.wait()
        assert warm.snapshot(refresh=False)["items"]
        marker.unlink()
        assert not warm.snapshot(refresh=False)["items"]
        marker.symlink_to(part.root / "index.json")
        assert warm.snapshot()["status"] == "unavailable"
        assert not warm.active
    finally:
        await asyncio.gather(directory.close(), part.close(), warm.close())


@pytest.mark.asyncio
async def test_gj_delayed_denial_only_invalidates_original_configuration(account, monkeypatch):
    directory, conn = account
    part = gj.GJDirectory(conn.root, "HK.stock", conn)
    other = gj.GJDirectory(conn.root, "HK.stock", conn)
    try:
        part.snapshot()
        await part.wait()
        part.clock = lambda: 10**10
        old_scope = gj._revision(conn, "HK.stock")

        async def denied(*args, **kwargs):
            conn.configuration_revision = lambda source: [2]
            return Result(limitations=["gjresearch_data_access_denied"])

        with monkeypatch.context() as patch:
            patch.setattr(gj.providers, "fetch", denied)
            assert part.snapshot()["items"]
            await part.wait()
        assert not other.snapshot(refresh=False)["items"]
        assert not (conn.root / f'.gj-directory-{gj._revision(conn,"HK.stock")}').exists()
        conn.configuration_revision = lambda source: [1]
        assert gj._revision(conn, "HK.stock") == old_scope
        assert not other.snapshot(refresh=False)["items"]
    finally:
        await asyncio.gather(directory.close(), part.close(), other.close())


@pytest.mark.asyncio
async def test_gj_first_denial_recovers_without_legacy_fingerprint(account, monkeypatch):
    directory, conn = account
    part = gj.GJDirectory(conn.root, "US.stock", conn, priority=True)
    clock = [100.0]
    part.clock = lambda: clock[0]
    try:

        async def denied(*args, **kwargs):
            return Result(limitations=["gjresearch_data_access_denied"])

        with monkeypatch.context() as patch:
            patch.setattr(gj.providers, "fetch", denied)
            part.snapshot()
            await part.wait()
            assert part.snapshot()["failure_code"] == "asset_directory_unauthorized"
            assert not part.active
        clock[0] += 31
        assert not part.snapshot()["items"]
        await part.wait()
        assert part.snapshot(refresh=False)["items"]
        revisions = iter([[1], [2]])
        conn.configuration_revision = lambda source: next(revisions)
        assert part.snapshot(refresh=False)["items"]
        assert next(revisions) == [2]
    finally:
        await asyncio.gather(directory.close(), part.close())


@pytest.mark.asyncio
async def test_gj_short_write_never_publishes_staging(account, monkeypatch):
    directory, conn = account
    part = gj.GJDirectory(conn.root, "HK.stock", conn)
    try:
        with monkeypatch.context() as patch:
            patch.setattr(gj.os, "write", lambda fd, data: 0)
            assert part.snapshot()["status"] == "unavailable"
            assert not part.active
        part.snapshot()
        await part.wait()
        assert part.snapshot(refresh=False)["items"]
        part.clock = lambda: 10**10
        with monkeypatch.context() as patch:
            patch.setattr(gj.os, "write", lambda fd, data: 0)
            assert part.snapshot()["status"] == "stale"
            await part.wait()
        assert part.snapshot(refresh=False)["items"]
        assert not list(conn.root.glob(".gj-directory-*/pending-*"))
        assert not list(conn.root.glob(".gj-directory-*/staging-*"))
    finally:
        await asyncio.gather(directory.close(), part.close())


def _us_search(text):
    return BusinessQuery(
        capability="search_assets",
        source=gj.SOURCE,
        parameters={"market": "US", "asset_type": "stock", "query": text},
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("ticker", ["META", "BRK.B"])
async def test_us_exact_cold(account, monkeypatch, ticker):
    _, conn = account
    calls = []

    async def fetch(query, **kwargs):
        args = json.loads(query.parameters["arguments_json"])
        calls.append(args["filters"])
        if args["filters"][0]["field"] == "SecuCategory":
            raise TimeoutError("full scan exceeds the shared deadline")
        row = dict(US, SecuCode=ticker) if ticker in args["filters"][0]["value"] else US
        return page("us_secu_main", [row])

    monkeypatch.setattr(gj.providers, "fetch", fetch)
    result = await search_gj_assets(_us_search(ticker.lower() + ".us"), connections=conn)
    assert calls == [[{"field": "SecuCode", "operator": "in", "value": [ticker]}]]
    assert result.status == "snapshot" and result.rows[0]["asset"] == ticker + ".US"
    assert result.pagination_complete and result.pages_fetched == result.provider_total == 1
    assert result.metadata["directories"]["US.stock"]["coverage"]["scope"] == "exact"
    assert not list(conn.root.glob("asset-directory-us-*/index.json"))


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "case",
    [
        "empty",
        "ambiguous",
        "expired",
        "mismatch",
        "gap",
        "large",
        "denied",
        "changed",
        "false_empty",
        "budget",
    ],
)
async def test_us_exact_integrity(account, monkeypatch, case):
    _, conn = account
    offsets = []

    async def fetch(query, **kwargs):
        args = json.loads(query.parameters["arguments_json"])
        offsets.append(args["offset"])
        table = "us_secu_main"
        row = dict(US, SecuCode="META")
        if case == "denied":
            return Result(limitations=["gjresearch_data_access_denied"])
        if case == "changed":
            conn.configuration_revision = lambda source: [2]
        if case == "budget":
            return page(
                table,
                [dict(row, ID=str(len(offsets)))],
                total_rows=5,
                has_more=True,
                next_offset=len(offsets),
            )
        if case in ("empty", "false_empty"):
            result = page(table, [], total_rows=int(case == "false_empty"))
            result.status = "empty"
            return result
        if case == "ambiguous":
            if not args["offset"]:
                return page(table, [row], total_rows=2, has_more=True, next_offset=1)
            return page(table, [dict(row, ID="b", InnerCode="43")], total_rows=2)
        if case == "expired":
            row["DelistingDate"] = "2000-01-01"
        if case == "mismatch":
            return page(table, [row, dict(US, ID="b", ListedState=5)])
        if case == "gap":
            return page(table, [row], total_rows=2)
        if case == "large":
            return page(table, [row], total_rows=70201, has_more=True, next_offset=1)
        return page(table, [row])

    monkeypatch.setattr(gj.providers, "fetch", fetch)
    result = await search_gj_assets(_us_search("META.US"), connections=conn)
    assert offsets == {"ambiguous": [0, 1], "budget": [0, 1, 2, 3]}.get(case, [0])
    assert not result.rows
    if case in ("empty", "ambiguous", "expired"):
        assert result.status == "empty" and result.pagination_complete
        if case == "ambiguous":
            assert result.metadata["directories"]["US.stock"]["coverage"]["ambiguous"] == [
                "META.US"
            ]
    else:
        assert not result.pagination_complete
        failure = "unauthorized" if case in ("denied", "changed") else "load_failed"
        assert result.limitations == ["asset_directory_" + failure]


@pytest.mark.asyncio
async def test_us_exact_cache_scope(account, monkeypatch):
    directory, conn = account
    directory.search("BABA.US")
    await directory.wait()
    full = directory.partitions["US.stock"]
    priority = directory.partitions["US.priority"]
    cached = {part.root / "index.json" for part in (full, priority)}
    before = {path: path.read_bytes() for path in cached}
    calls = []

    async def fetch(query, **kwargs):
        calls.append(json.loads(query.parameters["arguments_json"])["filters"][0]["value"])
        if len(calls) == 2:
            return Result(limitations=["gjresearch_data_access_denied"])
        return page("us_secu_main", [dict(US, SecuCode="META")])

    monkeypatch.setattr(gj.providers, "fetch", fetch)
    result = await search_gj_assets(_us_search("BABA.US"), connections=conn)
    assert result.rows[0]["asset"] == "BABA.US" and not calls
    assert (await search_gj_assets(_us_search("META.US"), connections=conn)).status == "empty"
    assert not calls
    restore = gj.GJDirectory._restore

    def stale(part, revision):
        restore(part, revision)
        if part.record:
            part.record["loaded_at"] -= TTL + 1

    monkeypatch.setattr(gj.GJDirectory, "_restore", stale)
    result = await search_gj_assets(_us_search("META.US"), connections=conn)
    assert result.rows[0]["asset"] == "META.US" and calls == [["META"]]
    assert {path: path.read_bytes() for path in cached} == before
    denied = await search_gj_assets(_us_search("META.US"), connections=conn)
    assert denied.limitations == ["asset_directory_unauthorized"]
    assert not any(part.snapshot(refresh=False)["items"] for part in (full, priority))
    await directory.close()


@pytest.mark.asyncio
async def test_us_exact_empty_only_for_verified_filter():
    async def fetch(query):
        result = page("us_secu_main", [])
        result.status = "empty"
        return result

    for tickers in (None, gj.US_PRIORITY):
        with pytest.raises(ValueError, match="directory_page_failed"):
            await gj.load_pages("US.stock", fetch, tickers=tickers)


@pytest.mark.asyncio
async def test_us_fuzzy_keeps_directory_fallback(account, monkeypatch):
    _, conn = account
    calls = []

    async def fetch(query, **kwargs):
        args = json.loads(query.parameters["arguments_json"])
        calls.append(args["filters"][0]["value"])
        row = dict(US, SecuCode="META", EngName="Meta Platforms") if len(calls) == 2 else US
        return page("us_secu_main", [row])

    monkeypatch.setattr(gj.providers, "fetch", fetch)
    result = await search_gj_assets(_us_search("Meta"), connections=conn)
    assert result.rows[0]["asset"] == "META.US"
    assert calls == [gj.US_PRIORITY, [74, 75]]


@pytest.mark.asyncio
@pytest.mark.parametrize("replacement", [False, True])
async def test_us_exact_cross_midnight(account, monkeypatch, replacement):
    _, conn = account
    today = "2026-12-17"
    old = dict(US, SecuCode="META", DelistingDate="2026-12-18")
    new = dict(US, SecuCode="META", ID="b", InnerCode="43")

    async def fetch(query, **kwargs):
        nonlocal today
        offset = json.loads(query.parameters["arguments_json"])["offset"]
        if replacement and offset == 0:
            return page("us_secu_main", [old], total_rows=2, has_more=True, next_offset=1)
        today = "2026-12-18"
        return page("us_secu_main", [new if replacement else old], total_rows=offset + 1)

    monkeypatch.setattr(gj.gjresearch_equities, "exchange_day", lambda hk: today)
    monkeypatch.setattr(gj.providers, "fetch", fetch)
    result = await search_gj_assets(_us_search("META.US"), connections=conn)
    assert [row["inner_code"] for row in result.rows] == (["43"] if replacement else [])
    view = result.metadata["directories"]["US.stock"]
    assert view["total_count"] == view["coverage"]["included"] == int(replacement)
    assert view["coverage"]["excluded"] == {"delist_date": 1}
    assert not view["coverage"]["ambiguous"]


def test_hsi_exact_alias_merge():
    from app.research_web.asset_global_directory import _merge

    payload = json.loads(_official_sample("HK"))
    payload["data"].extend(
        {
            "indexCode": code,
            "indexName": "Sample " + code,
            "indexType": kind,
            "regionId": "hongkong",
            "indexShortName": short,
        }
        for code, kind, short in [
            ("02287.00", "PI", "HSB2LT"),
            ("02033.00", "PI", "HSHYLV"),
            ("12033.00", "TRI_Grs", "HSHYLV TRI"),
            ("22033.00", "TRI_Net", "HSHYLV NTRI"),
        ]
    )
    items = parse_directory("HK", json.dumps(payload).encode())
    assert [r["asset"] for r in items[-3:]] == ["HSHYLV.HI", "HSI12033V00.HI", "HSI22033V00.HI"]
    native = {
        "asset": "HSHYLV.HI",
        "code": "HSHYLV",
        "market": "HK",
        "asset_type": "index",
        "provider": "ext_gjresearch",
        "provider_code": "hiHSHYLV",
        "return_basis_code": "651001001",
        "publisher": "恒生指数有限公司",
        "name": "恒生港股通高股息低波动指数",
        "aliases": ["hiHSHYLV"],
        "pinyin_abbr": "",
        "directory_only": True,
    }
    published = {"HK.official": {"items": items, "status": "ready"}}
    for text in ("HSI02287V00.HI", "02287.00", "HSB2LT.HI"):
        result = _merge(text, 10, ["HK.index"], published)
        assert [r["asset"] for r in result["items"]] == ["HSB2LT.HI"]
    vendor = {"HK.index": {"items": [native], "status": "ready"}}
    for sources in [published, vendor, {**published, **vendor}, {**vendor, **published}]:
        for text in ("HSHYLV.HI", "HSI02033V00.HI", "02033.00"):
            result = _merge(text, 10, ["HK.index"], sources)
            assert [r["asset"] for r in result["items"]] == ["HSHYLV.HI"]
            assert result["items"][0]["official_code"] == "02033.00"
    assert native["directory_only"] and "official_code" not in native
    for conflict in [
        {"provider_code": "hiHSHYLVDV"},
        {"return_basis_code": "651001002"},
        {"expire_date": "20261215"},
    ]:
        stale = {"HK.index": {"items": [dict(native, **conflict)], "status": "ready"}}
        result = _merge("HSHYLV.HI", 10, ["HK.index"], {**published, **stale})
        assert [r["provider"] for r in result["items"]] == ["hang_seng_indexes"]
    for conflict in [{"indexType": "TRI_Net"}, {"indexShortName": "HSHYLVN"}]:
        altered = json.loads(json.dumps(payload))
        altered["data"][-3].update(conflict)
        with pytest.raises(ValueError, match="hsi_price_identity_mismatch"):
            parse_directory("HK", json.dumps(altered).encode())


class TestAssetIdentity(AssetIdentityCases):
    """Resolve assets using authorized account and product evidence."""


def test_pinyin_abbr_full_gb2312_l2_and_financial_gbk_coverage():
    from app.research_web.asset_directory import (
        _EXTRA_PINYIN_INITIALS,
        INITIALS,
        _pinyin_alias_score,
        pinyin_abbr,
    )

    l1_chars = set()
    l2_chars = set()
    for b1 in range(0xB0, 0xF8):
        for b2 in range(0xA1, 0xFF):
            try:
                ch = bytes([b1, b2]).decode("gb2312")
            except UnicodeDecodeError:
                continue
            code = b1 * 256 + b2 - 65536
            ini = next((initial for low, high, initial in INITIALS if low <= code <= high), "")
            if ini:
                l1_chars.add(ch)
            else:
                l2_chars.add(ch)

    assert len(l1_chars) == 3755
    assert len(l2_chars) == 3008
    assert not (l1_chars & set(_EXTRA_PINYIN_INITIALS))
    assert l2_chars.issubset(set(_EXTRA_PINYIN_INITIALS))
    for ch in l2_chars:
        got = pinyin_abbr(ch)
        assert len(got) == 1 and "a" <= got <= "z"

    expected = {
        "天孚通信": "tftx",
        "泸州老窖": "lzlj",
        "深圳能源": "szny",
        "天齐锂业": "tqly",
        "协鑫能科": "xxnk",
        "珀莱雅": "ply",
        "睿创微纳": "rcwn",
        "华友钴业": "hygy",
        "洛阳钼业": "lymy",
        "中证红利全收益": "zzhlqsy",
        "东莞控股": "dgkg",
        "中晟高科": "zsgk",
        "瑞鹄模具": "rhmj",
        "峰岹科技": "ftkj",
        "峆一药业": "hyyy",
        "芯碁微装": "xqwz",
        "片仔癀": "pzh",
        "中国天楹": "zgty",
        "魅视科技": "mskj",
        "铖昌科技": "cckj",
        "双鹭药业": "slyy",
        "炜冈科技": "wgkj",
        "东方钽业": "dfty",
        "钒钛股份": "ftgf",
        "翔鹭钨业": "xlwy",
    }
    for name, abbr in expected.items():
        assert pinyin_abbr(name) == abbr, f"{name} -> {pinyin_abbr(name)!r} != {abbr!r}"

    assert _pinyin_alias_score("东莞控股", "dgkg") == 270
    assert _pinyin_alias_score("东莞控股", "dwkg") == 270
    assert _pinyin_alias_score("中晟高科", "zsgk") == 270
    assert _pinyin_alias_score("中晟高科", "zcgk") == 270
    assert _pinyin_alias_score("瑞鹄模具", "rhmj") == 270
    assert _pinyin_alias_score("瑞鹄模具", "rgmj") == 270


@pytest.mark.asyncio
async def test_assets_search_route_supports_gb2312_l2_pinyin(tmp_path):
    cn_rows = [
        {
            "asset": "300394.SZ",
            "code": "300394",
            "name": "天孚通信",
            "exchange": "SZ",
            "asset_type": "stock",
        },
        {
            "asset": "000568.SZ",
            "code": "000568",
            "name": "泸州老窖",
            "exchange": "SZ",
            "asset_type": "stock",
        },
        {
            "asset": "000027.SZ",
            "code": "000027",
            "name": "深圳能源",
            "exchange": "SZ",
            "asset_type": "stock",
        },
        {
            "asset": "002466.SZ",
            "code": "002466",
            "name": "天齐锂业",
            "exchange": "SZ",
            "asset_type": "stock",
        },
        {
            "asset": "002015.SZ",
            "code": "002015",
            "name": "协鑫能科",
            "exchange": "SZ",
            "asset_type": "stock",
        },
        {
            "asset": "603605.SH",
            "code": "603605",
            "name": "珀莱雅",
            "exchange": "SH",
            "asset_type": "stock",
        },
        {
            "asset": "688002.SH",
            "code": "688002",
            "name": "睿创微纳",
            "exchange": "SH",
            "asset_type": "stock",
        },
        {
            "asset": "000828.SZ",
            "code": "000828",
            "name": "东莞控股",
            "exchange": "SZ",
            "asset_type": "stock",
        },
    ]

    async def loader():
        return {"items": cn_rows, "total_count": len(cn_rows), "provider": "tinysoft"}

    dir_root = tmp_path / "dir"
    dir_root.mkdir()
    directory = AssetDirectory(dir_root, loader=loader, fingerprint=lambda: "acct-pinyin")
    directory.search("")
    await directory.wait()
    try:
        app = FastAPI()
        app.include_router(router)
        app.state.research = SimpleNamespace(asset_workspace=SimpleNamespace(directory=directory))
        with TestClient(app) as client:
            for query, expected_asset in [
                ("tftx", "300394.SZ"),
                ("lzlj", "000568.SZ"),
                ("szny", "000027.SZ"),
                ("tqly", "002466.SZ"),
                ("xxnk", "002015.SZ"),
                ("ply", "603605.SH"),
                ("rcwn", "688002.SH"),
                ("dgkg", "000828.SZ"),
                ("dwkg", "000828.SZ"),
            ]:
                resp = client.get("/api/research/assets/search", params={"q": query, "limit": 5})
                assert resp.status_code == 200
                items = resp.json()["items"]
                assert items and items[0]["asset"] == expected_asset, (query, items)
    finally:
        await directory.close()
