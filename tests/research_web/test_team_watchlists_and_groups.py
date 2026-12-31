"""Unit tests for user groups and team shared read-only watchlists (R2-D3)."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.research_web.multiuser.accounts import AccountStore
from app.research_web.multiuser.gateway import create_gateway
from app.research_web.multiuser.watchlist_runs import RunKey, WatchlistRuns
from app.research_web.shared_templates import SharedTemplatesStore
from app.research_web.shared_watchlists import SharedWatchlistsError, SharedWatchlistsStore
from tests.research_web.test_multiuser_gateway import Pool, login


def test_user_group_persistence_and_template_group_filtering(tmp_path: Path):
    store = AccountStore(tmp_path / "accounts")
    user = store.create_user("alice", "password1234", "user")
    gov = store.update_user_governance(user.id, user_group="权益组")
    assert gov["user_group"] == "权益组"
    assert store.get_user_governance(user.id)["user_group"] == "权益组"

    tpl_store = SharedTemplatesStore(tmp_path / "shared")
    tpl_store.create_template(
        kind="skill",
        title="全员模板",
        content="# All",
        published_by="admin",
    )
    tpl_store.create_template(
        kind="skill",
        title="权益组专属",
        content="# Equity",
        target_groups=["权益组"],
        published_by="admin",
    )
    tpl_store.create_template(
        kind="skill",
        title="固收组专属",
        content="# FI",
        target_groups=["固收组"],
        published_by="admin",
    )

    eq_titles = [
        t["title"] for t in tpl_store.list_templates("skill", user_group="权益组", is_admin=False)
    ]
    assert set(eq_titles) == {"全员模板", "权益组专属"}
    fi_titles = [
        t["title"] for t in tpl_store.list_templates("skill", user_group="固收组", is_admin=False)
    ]
    assert set(fi_titles) == {"全员模板", "固收组专属"}
    admin_titles = [t["title"] for t in tpl_store.list_templates("skill", is_admin=True)]
    assert len(admin_titles) == 3


def test_shared_watchlists_crud_and_group_visibility(tmp_path: Path):
    wl = SharedWatchlistsStore(tmp_path / "shared")
    p_all = wl.create_watchlist(
        name="晨会核心池",
        symbols=["600519.sh", {"symbol": "000858.sz", "name": "五粮液"}],
        created_by="admin",
    )
    p_eq = wl.create_watchlist(
        name="权益重点跟踪",
        symbols=["300750.sz"],
        target_groups=["权益组"],
        created_by="admin",
    )
    assert [s["symbol"] for s in p_all["symbols"]] == ["600519.SH", "000858.SZ"]

    eq_visible = [p["id"] for p in wl.list_watchlists(user_group="权益组", is_admin=False)]
    assert set(eq_visible) == {p_all["id"], p_eq["id"]}

    other_visible = [p["id"] for p in wl.list_watchlists(user_group="固收组", is_admin=False)]
    assert other_visible == [p_all["id"]]

    updated = wl.update_watchlist(p_eq["id"], name="权益核心池")
    assert updated["name"] == "权益核心池"
    wl.delete_watchlist(p_eq["id"])
    assert len(wl.list_watchlists(is_admin=True)) == 1


@pytest.fixture
def team(tmp_path):
    accounts = AccountStore(tmp_path / "server")
    user = accounts.create_user("alice", "a safe alice password")
    accounts.update_user_governance(user.id, user_group="team")
    pools = SharedWatchlistsStore(accounts.root / "shared")
    pool = pools.create_watchlist(name="test", symbols=["a", "b"], target_groups=["team"])
    token, _ = accounts.login("alice", "a safe alice password")
    return accounts, pools, pool["id"], user.id, token


def test_frozen_retry_and_revocation(team):
    accounts, pools, pid, uid, token = team
    key = RunKey(purpose="report", execution_id="job")

    def run(freeze=True):
        return WatchlistRuns(accounts, pools).run(token, uid, pid, key, freeze=freeze)

    with ThreadPoolExecutor(max_workers=3) as executor:
        snapshots = list(executor.map(run, [True] * 3))
    assert snapshots[0] == snapshots[1] == snapshots[2]
    pools.update_watchlist(pid, symbols=["b"])
    assert run() == run(False) == snapshots[0]
    assert len(run()["symbols"]) == 2
    new = WatchlistRuns(accounts, pools).run(
        token, uid, pid, RunKey(purpose="report", execution_id="new"), freeze=True
    )
    assert len(new["symbols"]) == 1 and new["member_version"] != run()["member_version"]
    other = accounts.create_user("bobby", "a safe bobby password")
    accounts.update_user_governance(other.id, user_group="team")
    second, _ = accounts.login("bobby", "a safe bobby password")
    with pytest.raises(SharedWatchlistsError, match="run_not_found"):
        WatchlistRuns(accounts, pools).run(second, other.id, pid, key, freeze=False)
    accounts.update_user_governance(uid, user_group="other")
    for freeze in (True, False):
        with pytest.raises(SharedWatchlistsError, match="watchlist_not_found"):
            run(freeze)
    accounts.update_user_governance(uid, user_group="team")
    pools.update_watchlist(pid, target_groups=["other"])
    with pytest.raises(SharedWatchlistsError, match="watchlist_not_found"):
        run()
    pools.delete_watchlist(pid)
    with pytest.raises(SharedWatchlistsError, match="watchlist_not_found"):
        run(False)
    accounts.logout(token)
    with pytest.raises(SharedWatchlistsError, match="login_required"):
        run()


def test_gateway_routes(team):
    accounts, _, pid, uid, _ = team
    app = create_gateway(accounts, Pool(), origin="http://localhost")
    url = f"/api/server/team-watchlists/{pid}/runs"
    body = {"purpose": "experiment", "execution_id": "sample"}
    with TestClient(
        app, base_url="http://localhost", headers={"Origin": "http://localhost"}
    ) as client:
        assert client.get(url + "/experiment/sample").status_code == 401
        assert login(client).status_code == 200
        assert client.post(url, json={**body, "actor_id": uid}).status_code == 422
        assert client.post(url, json=body, headers={"X-RWB-Page-User": "other"}).status_code == 401
        result = client.post(url, json=body)
        assert result.status_code == 200, result.text
        assert client.get(url + "/experiment/sample").json() == result.json()
        assert client.get(url + "/report/sample").status_code == 404
        accounts.set_enabled(uid, False)
        assert client.post(url, json=body).status_code == 401


def test_corrupt_snapshot_is_never_replaced(team):
    accounts, pools, pid, uid, token = team
    runs = WatchlistRuns(accounts, pools)
    key = RunKey(purpose="report", execution_id="sample")
    original = runs.run(token, uid, pid, key, freeze=True)
    path = next(pools.root.glob("run-*.json"))
    for damaged in ({}, {**original, "symbols": "A"}, {**original, "symbols": [{"name": 1}]}):
        payload = json.dumps(damaged)
        path.write_text(payload)
        for freeze in (False, True):
            with pytest.raises(SharedWatchlistsError, match="watchlist_run_unavailable") as exc:
                runs.run(token, uid, pid, key, freeze=freeze)
            assert exc.value.status == 503
            assert path.read_text() == payload


def test_missing_file_and_invalid_time_cannot_refreeze(team):
    accounts, pools, pid, uid, token = team
    runs = WatchlistRuns(accounts, pools)
    key = RunKey(purpose="report", execution_id="past")
    original = runs.run(token, uid, pid, key, freeze=True)
    path = next(pools.root.glob("run-*.json"))
    pools.update_watchlist(pid, symbols=["new"])
    for field in ("frozen_at", "pool_updated_at"):
        for value in (None, "0", -1, True, float("inf")):
            path.write_text(json.dumps({**original, field: value}))
            with pytest.raises(SharedWatchlistsError, match="watchlist_run_unavailable"):
                runs.run(token, uid, pid, key, freeze=False)
    path.unlink()
    for freeze in (False, True):
        with pytest.raises(SharedWatchlistsError, match="watchlist_run_unavailable"):
            runs.run(token, uid, pid, key, freeze=freeze)
    assert not path.exists()


def test_cross_tenant_watchlist_idor_request_id_and_csv_sanitization(team):
    from app.research_web.multiuser.collaboration_policy import sanitize_csv_cell

    accounts, _pools, pid, alice_id, _alice_token = team
    outsider = accounts.create_user("outsider", "a safe outsider password")
    accounts.update_user_governance(outsider.id, user_group="other-team")

    app = create_gateway(accounts, Pool(), origin="http://localhost")
    url = f"/api/server/team-watchlists/{pid}/runs"
    body = {"purpose": "experiment", "execution_id": "tenant-check"}

    with TestClient(
        app, base_url="http://localhost", headers={"Origin": "http://localhost"}
    ) as client:
        # Alice freezes her team's watchlist run with a traced X-Request-Id
        assert login(client).status_code == 200
        created = client.post(url, json=body, headers={"X-Request-Id": "wl-trace-01"})
        assert created.status_code == 200
        assert created.headers["X-Request-Id"] == "wl-trace-01"

        # Outsider from another user_group logs in and attempts cross-tenant IDOR read & freeze
        client.post("/api/server/logout")
        resp_out = client.post(
            "/api/server/login",
            json={"username": "outsider", "password": "a safe outsider password"},
        )
        assert resp_out.status_code == 200
        client.headers["X-RWB-Page-User"] = outsider.id

        idor_post = client.post(url, json=body, headers={"X-Request-Id": "wl-idor-02"})
        assert idor_post.status_code == 404
        assert idor_post.headers["X-Request-Id"] == "wl-idor-02"

        idor_get = client.get(url + "/experiment/tenant-check")
        assert idor_get.status_code == 404

        # Forged X-RWB-Page-User pointing to Alice is rejected (401)
        spoof = client.get(
            url + "/experiment/tenant-check",
            headers={"X-RWB-Page-User": alice_id},
        )
        assert spoof.status_code == 401

    # Watchlist CSV export cell sanitization neutralizes Excel formula injection
    assert sanitize_csv_cell('=HYPERLINK("http://evil")').startswith("'")
    assert sanitize_csv_cell("600519.SH") == "600519.SH"
