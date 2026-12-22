import json
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from app.research_web.multiuser.accounts import AccountStore
from app.research_web.multiuser.gateway import create_gateway
from app.research_web.multiuser.watchlist_runs import RunKey, WatchlistRuns, register_watchlist_runs
from app.research_web.shared_watchlists import SharedWatchlistsError, SharedWatchlistsStore
from tests.research_web.test_multiuser_gateway import Pool, login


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
    # Standalone module before the integration window registers it ahead of the proxy.
    if not any(getattr(r, "path", "").endswith("/{pool_id}/runs") for r in app.routes):
        proxy = app.router.routes.pop()
        register_watchlist_runs(app, accounts, app.state.shared_watchlists)
        app.router.routes.append(proxy)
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
    runs.run(token, uid, pid, key, freeze=True)
    path = next(pools.root.glob("run-*.json"))
    path.write_text("{}")
    for freeze in (False, True):
        with pytest.raises(SharedWatchlistsError, match="watchlist_run_unavailable"):
            runs.run(token, uid, pid, key, freeze=freeze)
    assert path.read_text() == "{}"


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
