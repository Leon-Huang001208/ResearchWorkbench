"""Synthetic-only personal valuation fixture and failure-path coverage."""

import asyncio
import json
import secrets
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from app.research_web import valuation
from app.research_web.mcp_facade.harness import HarnessTokenStore
from app.research_web.multiuser.accounts import AccountStore
from app.research_web.multiuser.data_bridge import DataBridgeError, LocalDataBridgeBroker
from app.research_web.multiuser.gateway import _valuation_session, create_gateway
from scripts import rwb_data_bridge as assistant

ORIGIN = "https://rwb.tail1234.ts.net"
PERSONAL = "/api/server/me/valuation/personal"
SHARED = "/api/server/me/valuation/shared"
POLL = "/api/server/data-bridge/poll"
RESULT = "/api/server/data-bridge/result"
QUERY = {"symbol": "600000.SH", "source": "wind"}
DEVICE = {
    "client_id": "synthetic-mac",
    "client_version": assistant.BRIDGE_CLIENT_VERSION,
    "sources": ["wind"],
    "wait_seconds": 0,
}


def synthetic_gateway(tmp_path, grants_factory=lambda users: ()):
    root = tmp_path / "server"
    root.mkdir(mode=0o700)
    accounts = AccountStore(root)
    tokens = HarnessTokenStore(accounts)
    users, headers, bearers = {}, {}, {}
    for name in ("admin", "alice", "bob"):
        password = secrets.token_urlsafe(24)
        user = accounts.create_user(name, password, role="admin" if name == "admin" else "user")
        users[name] = user
        session, _ = accounts.login(name, password)
        headers[name] = {
            "Cookie": f"rwb_session={session}",
            "Origin": ORIGIN,
            "X-RWB-Page-User": user.id,
            "X-RWB-Valuation-Session": _valuation_session(session),
        }
        token, _ = tokens.create_token(user.id)
        bearers[name] = {"Authorization": f"Bearer {token}"}
    app = create_gateway(
        accounts,
        SimpleNamespace(primary_user_id=users["admin"].id),
        origin=ORIGIN,
        mcp_enabled=True,
        valuation_grants=tuple(grants_factory(users)),
    )
    return app, accounts, users, headers, bearers


def reply(job, value=0):
    return {
        "client_id": DEVICE["client_id"],
        "job_id": job["job_id"],
        "ok": True,
        "result": {
            "fields": {"close": {"status": "ok", "value": value}},
            "data_date": None,
            "collected_at": "2026-12-11T08:00:00Z",
        },
    }


async def claim(client, headers, bearer):
    assert (await client.post(POLL, headers=bearer, json=DEVICE)).status_code == 204
    pending = asyncio.create_task(client.post(PERSONAL, headers=headers, json=QUERY))
    response = await client.post(POLL, headers=bearer, json={**DEVICE, "wait_seconds": 3})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    job = response.json()
    assert job["query"] == valuation.personal_query(**QUERY)
    return pending, job


@pytest.mark.asyncio
async def test_gateway_session_and_device_revocation(tmp_path):
    app, accounts, users, headers, bearers = synthetic_gateway(tmp_path)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
        alice = headers["alice"]
        bearer = bearers["alice"]
        uid = users["alice"].id
        response = await client.post(PERSONAL, headers=alice, json=QUERY)
        assert response.json()["error"]["code"] == "local_data_bridge_offline"
        await client.post(POLL, headers=bearer, json={**DEVICE, "client_version": "2.1.0"})
        response = await client.post(PERSONAL, headers=alice, json=QUERY)
        assert response.json()["error"]["code"] == "bridge_upgrade_required"
        wrong_page = {**alice, "X-RWB-Page-User": users["bob"].id}
        assert (await client.post(PERSONAL, headers=wrong_page, json=QUERY)).status_code == 401
        pending, job = await claim(client, alice, bearer)
        accounts.revoke_all_sessions(uid)
        await client.post(RESULT, headers=bearer, json=reply(job, 81726354))
        response = await asyncio.wait_for(pending, 3)
        assert response.status_code == 401 and "81726354" not in response.text
        pending, job = await claim(client, headers["bob"], bearers["bob"])
        HarnessTokenStore(accounts).revoke_all_tokens(users["bob"].id)
        assert (await asyncio.wait_for(pending, 3)).status_code == 403
        late = await client.post(RESULT, headers=bearers["bob"], json=reply(job))
        assert late.status_code == 401
        for state in app.state.data_bridge._users.values():
            assert not state.queue and not state.in_flight


@pytest.mark.asyncio
async def test_reject_raw_results_and_error_text(tmp_path):
    app, _, _, headers, bearers = synthetic_gateway(tmp_path)
    marker = "private-synthetic-marker"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
        bearer = bearers["alice"]
        for key in ("rows", "metadata", "missing", "error_code", "quota_exceeded"):
            pending, job = await claim(client, headers["alice"], bearer)
            body = reply(job)
            if key in {"quota_exceeded", "error_code"}:
                body.update(
                    ok=False, result=None, error_code=key if key == "quota_exceeded" else marker
                )
            else:
                body["result"][key] = marker
            ack = await client.post(RESULT, headers=bearer, json=body)
            response = await asyncio.wait_for(pending, 3)
            assert marker not in ack.text + response.text
            if key == "quota_exceeded":
                assert ack.status_code == 200 and response.status_code == 429
            else:
                assert ack.status_code == 400
                assert response.json()["error"]["code"] == "invalid_bridge_result"


@pytest.mark.asyncio
async def test_replacement_timeout_and_cancel_do_not_reassign_jobs():
    broker = LocalDataBridgeBroker()
    device = dict(DEVICE, mode="standalone", grant_id="first", host_platform="darwin")
    query = valuation.personal_query(**QUERY)

    async def authorize():
        return None

    with pytest.raises(DataBridgeError, match="permission_denied"):
        await broker.dispatch("alice", query)
    for replacement in ({"client_id": "other-device"}, {"grant_id": "second"}):
        await broker.poll("alice", **device)
        pending = asyncio.create_task(broker.dispatch("alice", query, authorize=authorize))
        await asyncio.sleep(0)
        assert broker._users["alice"].queue
        assert await broker.poll("alice", **{**device, **replacement}) is None
        with pytest.raises(DataBridgeError, match="local_data_bridge_reconnected"):
            await pending
    await broker.poll("alice", **device)
    for cancel in (True, False):
        pending = asyncio.create_task(
            broker.dispatch("alice", query, authorize=authorize, timeout=1)
        )
        job = await broker.poll("alice", **{**device, "wait_seconds": 2})
        assert job
        if cancel:
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
        else:
            with pytest.raises(DataBridgeError, match="local_data_bridge_timeout"):
                await pending
        assert not broker._users["alice"].in_flight and not broker._users["alice"].queue
        with pytest.raises(DataBridgeError, match="bridge_job_not_found"):
            await broker.submit_result("alice", grant_id="first", **reply(job))


def test_standalone_handles_partial_and_reordered_wind_columns(monkeypatch):
    wind = Mock()
    monkeypatch.setattr(assistant, "_module_available", lambda name: name == "WindPy")
    monkeypatch.setattr(
        assistant, "importlib", SimpleNamespace(import_module=lambda _: SimpleNamespace(w=wind))
    )
    query = valuation.personal_query(**QUERY)

    def read(columns, data, symbol=QUERY["symbol"]):
        wind.wss.return_value = SimpleNamespace(
            ErrorCode=0, Codes=[symbol], Fields=columns, Data=data
        )
        result = assistant._personal_valuation(query)
        return valuation.personal_valuation(**QUERY, result=result)["fields"]

    partial = read(["CLOSE", "PB_LF"], [[0], [1.25]])
    assert partial["close"] == {"status": "ok", "value": 0}
    assert partial["pb"] == {"status": "ok", "value": 1.25}
    assert partial["pe_ttm"] == {"status": "missing", "value": None}
    assert partial["pb_mrq"] == {"status": "unsupported", "value": None}
    reordered = read(["PB_LF", "close", "Pe_Ttm"], [[1.25], [0], [-7]])
    assert [reordered[name]["value"] for name in ("close", "pe_ttm", "pb")] == [0, -7, 1.25]
    for columns, data in (
        (["CLOSE", "close"], [[0], [1]]),
        (["CLOSE", "OTHER"], [[0], [1]]),
        (["CLOSE", "PE_TTM"], [[0]]),
        (["CLOSE"], [[0], [1]]),
        (["CLOSE"], [[0, 1]]),
        (["CLOSE"], [[]]),
    ):
        with pytest.raises(assistant._ValuationFailure, match="invalid_bridge_result"):
            read(columns, data)
    with pytest.raises(assistant._ValuationFailure, match="invalid_bridge_result"):
        read(["CLOSE"], [[0]], symbol="600001.SH")


def test_standalone_minimizes_before_submit_and_never_retries(monkeypatch, caplog):
    marker = "private-synthetic-marker"
    wind = Mock()
    wind.wss.return_value = SimpleNamespace(
        ErrorCode=0,
        Codes=[QUERY["symbol"]],
        Fields=["CLOSE", "PE_TTM", "PB_LF"],
        Data=[[0], [marker], [1.2]],
        metadata=marker,
    )
    monkeypatch.setattr(assistant, "_module_available", lambda name: name == "WindPy")
    monkeypatch.setattr(
        assistant, "importlib", SimpleNamespace(import_module=lambda _: SimpleNamespace(w=wind))
    )
    client = Mock()
    client.poll.return_value = (
        200,
        {"job_id": "synthetic-job", "query": valuation.personal_query(**QUERY)},
    )
    client.submit_result.side_effect = RuntimeError(marker)
    executor = SimpleNamespace(mode="standalone", detect_sources=lambda: ["wind"])
    assert assistant.run_once(client, executor)
    wind.wss.assert_called_once_with(QUERY["symbol"], "close,pe_ttm,pb_lf")
    client.submit_result.assert_called_once()
    result = client.submit_result.call_args.kwargs["result"]
    assert marker not in json.dumps(result) + caplog.text
    assert result["data_date"] is None
    assert result["fields"]["pb_mrq"]["status"] == "unsupported"
    assert result["fields"]["close"] == {"status": "ok", "value": 0}
    assert result["fields"]["pe_ttm"]["status"] == "missing"
    valuation.personal_valuation(**QUERY, result=result)
    wind.wss.side_effect = RuntimeError(marker)
    client.submit_result.reset_mock()
    assert assistant.run_once(client, executor)
    client.submit_result.assert_called_once_with(
        job_id="synthetic-job", ok=False, error_code="source_unavailable"
    )
    assert marker not in caplog.text


@pytest.mark.asyncio
async def test_same_user_relogin_retires_only_replaced_session(tmp_path):
    app, accounts, _, _, _ = synthetic_gateway(tmp_path)
    password = secrets.token_urlsafe(24)
    user = accounts.create_user("carol", password)
    token, _ = HarnessTokenStore(accounts).create_token(user.id)
    bearer = {"Authorization": f"Bearer {token}"}
    other, _ = accounts.login("carol", password)
    origin = {"Origin": ORIGIN}
    login = "/api/server/login"
    credentials = {"username": "carol", "password": password}
    key = "X-RWB-Valuation-Session"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
        assert (await client.post(login, headers=origin, json=credentials)).status_code == 200
        me = await client.get("/api/server/me")
        assert me.headers["cache-control"] == "no-store"
        first = me.json()["valuation_session"]
        old = client.cookies["rwb_session"]
        assert old not in me.text and accounts.authenticate(first) is None
        page = {**origin, "X-RWB-Page-User": user.id}
        for invalid in (page, {**page, key: "f" * 64}, {**page, key: _valuation_session(other)}):
            assert (await client.post(PERSONAL, headers=invalid, json=QUERY)).status_code == 401
        wrong = {**credentials, "password": secrets.token_urlsafe(24)}
        assert (await client.post(login, headers=origin, json=wrong)).status_code == 401
        assert accounts.authenticate(old) == user
        prior = {**page, key: first}
        pending, job = await claim(client, prior, bearer)
        assert (await client.post(login, headers=origin, json=credentials)).status_code == 200
        assert accounts.authenticate(old) is None and accounts.authenticate(other) == user
        second = (await client.get("/api/server/me")).json()["valuation_session"]
        assert second != first
        await client.post(RESULT, headers=bearer, json=reply(job, 69172532))
        response = await asyncio.wait_for(pending, 3)
        assert response.status_code == 401 and "69172532" not in response.text
        assert (await client.post(PERSONAL, headers=prior, json=QUERY)).status_code == 401
        params = {"symbol": QUERY["symbol"]}
        assert (await client.get(SHARED, headers=prior, params=params)).status_code == 401
        current = {**page, key: second}
        assert (await client.get(SHARED, headers=current, params=params)).status_code == 200
        assert (await client.post(POLL, headers=bearer, json=DEVICE)).status_code == 204
