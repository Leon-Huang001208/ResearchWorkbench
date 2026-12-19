"""Tests for deleting watchlists and individual watchlist items."""

import pytest
from fastapi.testclient import TestClient

from app.research_web.main import create_app
from app.research_web.service import ResearchService
from app.research_web.store import Store
from tests.research_web.test_asset_workspace import (  # noqa: F401
    NativeFixture,
    isolated_host_credentials,
)


@pytest.fixture
def watchlist_client(tmp_path):
    service = ResearchService(NativeFixture(), Store(tmp_path / "watchlist-delete"))
    app = create_app(service)
    app.state.research = service
    return TestClient(app), service


def test_watchlist_pinyin_is_read_only(watchlist_client):
    client, service = watchlist_client
    url = "/api/research/watchlists"
    wid = client.post(url, json={"name": "测试"}).json()["id"]
    item = {"asset": "09988.HK", "name": "阿里巴巴-W", "asset_type": "stock"}
    assert client.post(f"{url}/{wid}/items", json=item).status_code == 201
    assert client.get(url).json()["items"][0]["items"][0]["pinyin_abbr"] == "albbw"
    assert "pinyin_abbr" not in service.store.data["watchlists"][wid]["items"][0]


def test_delete_watchlist_item_and_watchlist_routes(watchlist_client):
    client, _service = watchlist_client

    created = client.post("/api/research/watchlists", json={"name": "测试板块"})
    assert created.status_code == 201
    wid = created.json()["id"]

    added = client.post(
        f"/api/research/watchlists/{wid}/items",
        json={"asset": "600519.SH", "asset_type": "stock", "name": "贵州茅台"},
    )
    assert added.status_code == 201

    added2 = client.post(
        f"/api/research/watchlists/{wid}/items",
        json={"asset": "000858.SZ", "asset_type": "stock", "name": "五粮液"},
    )
    assert added2.status_code == 201

    # Delete single item (case-insensitive asset match)
    deleted_item = client.delete(f"/api/research/watchlists/{wid}/items/600519.sh")
    assert deleted_item.status_code == 200
    assert deleted_item.json() == {
        "deleted": True,
        "watchlist_id": wid,
        "asset": "600519.SH",
    }

    lists = client.get("/api/research/watchlists").json()["items"]
    assert len(lists) == 1
    assert [row["asset"] for row in lists[0]["items"]] == ["000858.SZ"]

    # Deleting missing item returns 404
    missing_item = client.delete(f"/api/research/watchlists/{wid}/items/600519.SH")
    assert missing_item.status_code == 404

    # Delete whole watchlist
    deleted_list = client.delete(f"/api/research/watchlists/{wid}")
    assert deleted_list.status_code == 200
    assert deleted_list.json() == {"deleted": True, "id": wid}
    assert client.get("/api/research/watchlists").json()["items"] == []

    # Deleting missing watchlist returns 400 (consistent with _uuid_record)
    missing_list = client.delete(f"/api/research/watchlists/{wid}")
    assert missing_list.status_code == 400


def test_delete_watchlist_rolls_back_on_save_failure(watchlist_client, monkeypatch):
    client, service = watchlist_client

    created = client.post("/api/research/watchlists", json={"name": "保护板块"})
    wid = created.json()["id"]
    client.post(
        f"/api/research/watchlists/{wid}/items",
        json={"asset": "600519.SH", "asset_type": "stock", "name": "贵州茅台"},
    )

    def fail_save():
        raise RuntimeError("disk full")

    monkeypatch.setattr(service.store, "save", fail_save)

    with pytest.raises(RuntimeError, match="disk full"):
        service.asset_workspace.delete_watchlist_item(wid, "600519.SH")
    assert len(service.store.data["watchlists"][wid]["items"]) == 1

    with pytest.raises(RuntimeError, match="disk full"):
        service.asset_workspace.delete_watchlist(wid)
    assert wid in service.store.data["watchlists"]


def test_reorder_watchlists_and_items(watchlist_client):
    client, _service = watchlist_client

    w1 = client.post("/api/research/watchlists", json={"name": "板块A"}).json()["id"]
    w2 = client.post("/api/research/watchlists", json={"name": "板块B"}).json()["id"]
    w3 = client.post("/api/research/watchlists", json={"name": "板块C"}).json()["id"]

    reordered_lists = client.put(
        "/api/research/watchlists/order",
        json={"watchlist_ids": [w3, w1, w2]},
    )
    assert reordered_lists.status_code == 200
    assert reordered_lists.json() == {"reordered": True, "watchlist_ids": [w3, w1, w2]}

    listed = client.get("/api/research/watchlists").json()["items"]
    assert [row["id"] for row in listed] == [w3, w1, w2]

    for sym, name in [
        ("600519.SH", "贵州茅台"),
        ("000858.SZ", "五粮液"),
        ("600000.SH", "浦发银行"),
    ]:
        assert (
            client.post(
                f"/api/research/watchlists/{w1}/items",
                json={"asset": sym, "asset_type": "stock", "name": name},
            ).status_code
            == 201
        )

    reordered_items = client.put(
        f"/api/research/watchlists/{w1}/items/order",
        json={"assets": ["600000.sh", "600519.SH"]},
    )
    assert reordered_items.status_code == 200
    assert reordered_items.json() == {
        "reordered": True,
        "watchlist_id": w1,
        "assets": ["600000.SH", "600519.SH", "000858.SZ"],
    }

    listed_after = client.get("/api/research/watchlists").json()["items"]
    assert [row["id"] for row in listed_after] == [w3, w1, w2]
    w1_row = next(row for row in listed_after if row["id"] == w1)
    assert [item["asset"] for item in w1_row["items"]] == [
        "600000.SH",
        "600519.SH",
        "000858.SZ",
    ]

    renamed = client.patch(f"/api/research/watchlists/{w1}", json={"name": "核心持仓"})
    assert renamed.status_code == 200
    assert renamed.json()["name"] == "核心持仓"
    listed_renamed = client.get("/api/research/watchlists").json()["items"]
    assert next(row for row in listed_renamed if row["id"] == w1)["name"] == "核心持仓"


def test_regional_index_watchlist(watchlist_client):
    client, _ = watchlist_client
    wid = client.post("/api/research/watchlists", json={"name": "跨市场"}).json()["id"]
    path = f"/api/research/watchlists/{wid}/items"
    symbols = ["HSI03101V00.HSID", "HSI13101V00.HSID", "HSI23101V00.HSID"]
    for symbol in symbols:
        item = {"asset": symbol, "asset_type": "index", "name": "HSUST"}
        assert client.post(path, json=item).status_code == 201
        assert client.post(path, json=item).status_code == 409
    assert client.delete(f"{path}/{symbols[0]}").status_code == 200
    rows = client.get("/api/research/watchlists").json()["items"][0]["items"]
    assert [row["asset"] for row in rows] == symbols[1:]


@pytest.mark.parametrize("legacy", ["NDX", "US.NDX"])
def test_nasdaq100_watchlist_aliases(watchlist_client, legacy):
    client, service = watchlist_client
    wid = client.post("/api/research/watchlists", json={"name": "美指"}).json()["id"]
    path = f"/api/research/watchlists/{wid}/items"
    item = {"asset": legacy, "asset_type": "index", "name": "纳斯达克100指数"}
    assert client.post(path, json=item).json()["asset"] == "NDX.GI"
    for code in ("NASDAQ", "XNDX.GI", "NDX.US"):
        kind = "stock" if code == "NDX.US" else "index"
        assert (
            client.post(path, json={**item, "asset": code, "asset_type": kind}).status_code == 201
        )

    # Simulate a pre-existing watchlist without migrating stored records.
    service.store.data["watchlists"][wid]["items"][0]["asset"] = legacy
    assert client.post(path, json={**item, "asset": "NDX.GI"}).status_code == 409
    ordered = client.put(f"{path}/order", json={"assets": ["NASDAQ", "NDX.GI"]})
    assert ordered.json()["assets"] == ["NASDAQ", legacy, "XNDX.GI", "NDX.US"]
    assert client.delete(f"{path}/NDX.GI").status_code == 200
    rows = client.get("/api/research/watchlists").json()["items"][0]["items"]
    assert [row["asset"] for row in rows] == ["NASDAQ", "XNDX.GI", "NDX.US"]


@pytest.mark.parametrize("legacy", ["NDX", "US.NDX"])
def test_nasdaq100_alias_keeps_same_named_stock(watchlist_client, legacy):
    client, service = watchlist_client
    wid = client.post("/api/research/watchlists", json={"name": "混合自选"}).json()["id"]
    path = f"/api/research/watchlists/{wid}/items"
    stock = {"asset": legacy, "asset_type": "stock", "name": "同名股票"}
    index = {"asset": legacy, "asset_type": "index", "name": "纳斯达克100指数"}
    assert client.post(path, json=stock).json()["asset"] == legacy
    assert client.post(path, json=index).json()["asset"] == "NDX.GI"
    assert client.put(f"{path}/order", json={"assets": ["NDX.GI", legacy]}).json()["assets"] == [
        "NDX.GI",
        legacy,
    ]
    service.store.data["watchlists"][wid]["items"][0]["asset"] = legacy
    assert client.delete(f"{path}/NDX.GI").status_code == 200
    rows = client.get("/api/research/watchlists").json()["items"][0]["items"]
    assert [(row["asset"], row["asset_type"]) for row in rows] == [(legacy, "stock")]
    assert client.post(path, json=index).status_code == 201
    assert client.delete(f"{path}/{legacy}").status_code == 200
    rows = client.get("/api/research/watchlists").json()["items"][0]["items"]
    assert [(row["asset"], row["asset_type"]) for row in rows] == [("NDX.GI", "index")]
    assert client.delete(f"{path}/{legacy}").status_code == 200


@pytest.mark.parametrize(
    "initial,action,values,status,expected",
    [
        ([], "add", ["9988.hk"], 201, ["09988.HK"]),
        (["9988.HK"], "add", ["09988.HK"], 409, ["9988.HK"]),
        (["09988.HK"], "add", ["9988.HK"], 409, ["09988.HK"]),
        (["9988.HK"], "delete", ["09988.HK"], 200, []),
        (["09988.HK"], "delete", ["9988.HK"], 200, []),
        (["9988.HK", "09988.HK"], "delete", ["09988.HK"], 200, ["9988.HK"]),
        (["9988.HK", "09988.HK"], "delete", ["9988.HK"], 200, ["09988.HK"]),
        (["9988.HK", "09988.HK"], "order", ["09988.HK"], 200, ["09988.HK", "9988.HK"]),
        (["BABA.US", "9988.HK"], "order", ["09988.HK"], 200, ["9988.HK", "BABA.US"]),
        (["700.HK", "0700.HK"], "delete", ["00700.HK"], 409, ["700.HK", "0700.HK"]),
        (["700.HK", "0700.HK"], "order", ["00700.HK"], 409, ["700.HK", "0700.HK"]),
        (["BRK.A.US"], "add", ["BRK.B.US"], 201, ["BRK.A.US", "BRK.B.US"]),
        (["9988"], "add", ["09988.HK"], 201, ["9988", "09988.HK"]),
        (["0.HK"], "add", ["00000.HK"], 201, ["0.HK", "00000.HK"]),
        (["INDEX:9988.HK"], "delete", ["09988.HK"], 404, ["9988.HK"]),
        (["INDEX:9988.HK"], "add", ["9988.HK"], 409, ["9988.HK"]),
    ],
)
def test_personal_hk_watchlist_aliases(watchlist_client, initial, action, values, status, expected):
    client, service = watchlist_client
    base = "/api/research/watchlists"
    wid = client.post(base, json={"name": "港股"}).json()["id"]
    path = f"{base}/{wid}/items"
    # Simulate historical spellings without applying the current add policy.
    items = service.store.data["watchlists"][wid]["items"]
    for i, raw in enumerate(initial):
        asset = raw.removeprefix("INDEX:")
        kind = "index" if raw.startswith("INDEX:") else "stock"
        items.append(
            {"id": str(i), "asset": asset, "asset_type": kind, "name": raw, "created_at": 1}
        )
    before = client.get(base).json()["items"][0]
    if action == "add":
        response = client.post(
            path, json={"asset": values[0], "asset_type": "stock", "name": "新增"}
        )
    elif action == "delete":
        response = client.delete(f"{path}/{values[0]}")
    else:
        response = client.put(f"{path}/order", json={"assets": values})
    assert response.status_code == status
    after = client.get(base).json()["items"][0]
    assert [r["asset"] for r in after["items"]] == expected
    if status >= 400:
        assert after == before
    if status == 201:
        assert response.json()["asset"] == expected[-1]
    if action == "order" and status == 200:
        assert response.json()["assets"] == expected
    for row in before["items"]:
        if row["asset"] in expected:
            assert row in after["items"]


@pytest.mark.parametrize(
    "old,current",
    [
        ("HSI02033V00.HI", "HSHYLV.HI"),
        ("HSI03101V00.HSID", "HSUST.HI"),
        ("HSI01041V00.HSID", "AHXAH.HI"),
        ("HSI02289V00.HI", "HSTECHSC.HI"),
        ("HSI02287V00.HI", "HSB2LT.HI"),
    ],
)
def test_hsi_watchlist_identity(watchlist_client, old, current):
    client, service = watchlist_client
    base = "/api/research/watchlists"
    wid = client.post(base, json={"name": "恒生"}).json()["id"]
    path = f"{base}/{wid}/items"
    item = {"asset_type": "index", "name": "价格指数"}
    assert client.post(path, json={**item, "asset": old.lower()}).json()["asset"] == current
    assert client.post(path, json={**item, "asset": old}).status_code == 409
    service.store.data["watchlists"][wid]["items"][0]["asset"] = old
    assert client.post(path, json={**item, "asset": current}).status_code == 409
    ordered = client.put(f"{path}/order", json={"assets": [current]})
    assert ordered.json()["assets"] == [old]
    assert client.delete(f"{path}/{current}").json()["asset"] == old
    assert client.post(path, json={**item, "asset": current}).status_code == 201
    assert client.delete(f"{path}/{old}").json()["asset"] == current


def test_hsi_watchlist_distinct_saved_keys(watchlist_client):
    client, service = watchlist_client
    base = "/api/research/watchlists"
    wid = client.post(base, json={"name": "版本"}).json()["id"]
    path = f"{base}/{wid}/items"
    old, current = "HSI02033V00.HI", "HSHYLV.HI"
    returns = ["HSI12033V00.HI", "HSI22033V00.HI"]
    for asset in [current, *returns]:
        item = {"asset_type": "index", "asset": asset, "name": asset}
        assert client.post(path, json=item).status_code == 201
    items = service.store.data["watchlists"][wid]["items"]
    items.append({**items[0], "asset": old, "id": "older"})
    ordered = [old, *returns, current]
    assert client.put(f"{path}/order", json={"assets": ordered}).json()["assets"] == ordered
    assert client.delete(f"{path}/{current}").status_code == 200
    rows = client.get(base).json()["items"][0]["items"]
    assert [r["asset"] for r in rows] == [old, *returns]
