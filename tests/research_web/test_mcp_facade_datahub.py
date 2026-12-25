"""Opt-in public DataHub execution reuses real stores/routes, without DSH or network."""

import asyncio
import base64
import hashlib
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from starlette.applications import Starlette
from test_api import isolated_keyring  # noqa: F401 — shared autouse pytest fixture

from app.research_web.client import ExternalExecutionClient
from app.research_web.datahub.routes import router as data_router
from app.research_web.main import create_app
from app.research_web.mcp_facade.authorization_store import AuthorizationStore
from app.research_web.mcp_facade.oauth import OAuthProvider, create_oauth_routes
from app.research_web.mcp_facade.task_contracts import DOMAINS, TASKS
from app.research_web.multiuser.accounts import AccountError, AccountStore
from app.research_web.multiuser.gateway import create_gateway
from app.research_web.multiuser.runtime import RuntimeConfig, RuntimePool
from app.research_web.service import ResearchService
from app.research_web.store import Store, StoreError
from app.research_web.workbench import router

RETIRED_STOCK_TOOLS = {
    "get_stock_market_sample",
    "get_stock_research_data",
    "get_stock_activity",
    "get_industry_snapshot",
}
SCOPES = ["rwb.read", "rwb.data.configured"]
ORIGIN = "http://127.0.0.1:18443"
WK_ORIGIN = "http://127.0.0.1:18181"
PASSWORD = "correct horse battery staple"
VERIFIER = "v" * 43
CHALLENGE = (
    base64.urlsafe_b64encode(hashlib.sha256(VERIFIER.encode()).digest()).rstrip(b"=").decode()
)


def oauth(tmp_path):
    accounts = AccountStore(tmp_path / "accounts")
    user = accounts.create_user("alice", PASSWORD)
    store = AuthorizationStore(accounts, issuer=ORIGIN, weknora_oauth_origin=WK_ORIGIN)
    return accounts, user, store


def grant(store, user, scopes=SCOPES):
    request = store.create_request(
        user_id=user.id,
        client_id="rwb-weknora",
        scopes=scopes,
        redirect_uri=WK_ORIGIN + "/api/v1/mcp-oauth/callback",
        code_challenge=CHALLENGE,
        code_challenge_method="S256",
    )
    code = store.issue_code(request.id, user_id=user.id, material_ids=[])
    return store.exchange_code(
        code,
        client_id="rwb-weknora",
        code_verifier=VERIFIER,
        redirect_uri=WK_ORIGIN + "/api/v1/mcp-oauth/callback",
    )


def test_data_scope_is_explicit_persistent_and_revocable(tmp_path):
    accounts, user, store = oauth(tmp_path)
    readonly = grant(store, user, ["rwb.read"])
    tokens = grant(store, user, list(reversed(SCOPES)))
    reopened = AuthorizationStore(accounts, issuer=ORIGIN, weknora_oauth_origin=WK_ORIGIN)
    record = reopened.verify_access(tokens.access_token, resource=store.resource)
    assert record.scopes == tuple(SCOPES)
    assert reopened.verify_access(readonly.access_token, resource=store.resource).scopes == (
        "rwb.read",
    )
    refreshed = reopened.rotate_refresh(
        tokens.refresh_token, client_id="rwb-weknora", scopes=SCOPES
    )
    assert refreshed.scope == "rwb.read rwb.data.configured"
    reopened.revoke_grant(record.grant_id, user_id=user.id)
    with pytest.raises(AccountError):
        reopened.verify_access(refreshed.access_token, resource=store.resource)


def test_refresh_cannot_upgrade_an_old_readonly_grant(tmp_path):
    _, user, store = oauth(tmp_path)
    tokens = grant(store, user, ["rwb.read"])
    with pytest.raises(AccountError, match="invalid_scope"):
        store.rotate_refresh(tokens.refresh_token, client_id="rwb-weknora", scopes=SCOPES)
    assert store.rotate_refresh(tokens.refresh_token, client_id="rwb-weknora").scope == "rwb.read"


def test_data_scope_requires_base_read_and_registered_weknora_client(tmp_path):
    _, user, store = oauth(tmp_path)
    for client_id, scopes, callback in (
        ("rwb-weknora", ["rwb.data.configured"], WK_ORIGIN + "/api/v1/mcp-oauth/callback"),
        ("rwb-weknora", ["rwb.data.query"], WK_ORIGIN + "/api/v1/mcp-oauth/callback"),
        ("rwb-codex-native", SCOPES, "http://127.0.0.1/callback"),
    ):
        with pytest.raises(AccountError, match="invalid_scope"):
            store.create_request(
                user_id=user.id,
                client_id=client_id,
                scopes=scopes,
                redirect_uri=callback,
                code_challenge=CHALLENGE,
                code_challenge_method="S256",
            )


def test_oauth_http_consent_names_configured_datahub_execution(tmp_path):
    accounts, user, store = oauth(tmp_path)
    session, _ = accounts.login(user.username, PASSWORD)
    with TestClient(
        Starlette(routes=create_oauth_routes(OAuthProvider(store))), base_url=ORIGIN
    ) as client:
        metadata = client.get("/.well-known/oauth-authorization-server").json()
        assert metadata["scopes_supported"] == SCOPES
        response = client.get(
            "/authorize",
            params={
                "client_id": "rwb-weknora",
                "response_type": "code",
                "scope": " ".join(SCOPES),
                "redirect_uri": WK_ORIGIN + "/api/v1/mcp-oauth/callback",
                "code_challenge": CHALLENGE,
                "code_challenge_method": "S256",
            },
            headers={"Cookie": "rwb_session=" + session},
            follow_redirects=False,
        )
        assert response.status_code == 302
        page = client.get(
            response.headers["location"], headers={"Cookie": "rwb_session=" + session}
        )
        assert page.status_code == 200
        assert "DataHub" in page.text and "凭据" in page.text and "快照" in page.text
        assert f"{len(DOMAINS)} 个业务域、{len(TASKS)} 个业务工具" in page.text
        request_id = parse_qs(urlsplit(response.headers["location"]).query)["request_id"][0]
        denied = client.post(
            "/mcp/consent",
            data={"request_id": request_id, "decision": "deny"},
            headers={"Cookie": "rwb_session=" + session, "Origin": ORIGIN},
            follow_redirects=False,
        )
        assert "error=access_denied" in denied.headers["location"]
        assert store.list_grants(user.id) == []
        # A fresh explicit consent must survive the actual SDK code/token and
        # refresh routes, not only AuthorizationStore's direct Python methods.
        fresh = client.get(
            "/authorize",
            params={
                "client_id": "rwb-weknora",
                "response_type": "code",
                "scope": " ".join(reversed(SCOPES)),
                "redirect_uri": WK_ORIGIN + "/api/v1/mcp-oauth/callback",
                "code_challenge": CHALLENGE,
                "code_challenge_method": "S256",
            },
            headers={"Cookie": "rwb_session=" + session},
            follow_redirects=False,
        )
        request_id = parse_qs(urlsplit(fresh.headers["location"]).query)["request_id"][0]
        allowed = client.post(
            "/mcp/consent",
            data={"request_id": request_id, "decision": "allow"},
            headers={"Cookie": "rwb_session=" + session, "Origin": ORIGIN},
            follow_redirects=False,
        )
        code = parse_qs(urlsplit(allowed.headers["location"]).query)["code"][0]
        exchanged = client.post(
            "/token",
            data={
                "grant_type": "authorization_code",
                "client_id": "rwb-weknora",
                "code": code,
                "code_verifier": VERIFIER,
                "redirect_uri": WK_ORIGIN + "/api/v1/mcp-oauth/callback",
            },
        )
        assert exchanged.status_code == 200, exchanged.text
        assert exchanged.json()["scope"] == " ".join(SCOPES)
        refreshed = client.post(
            "/token",
            data={
                "grant_type": "refresh_token",
                "client_id": "rwb-weknora",
                "refresh_token": exchanged.json()["refresh_token"],
                "scope": " ".join(SCOPES),
            },
        )
        assert refreshed.status_code == 200, refreshed.text
        assert refreshed.json()["scope"] == " ".join(SCOPES)


def host(tmp_path):
    service = ResearchService(ExternalExecutionClient(), Store(tmp_path / "host"))
    app = FastAPI()
    app.state.research = service
    app.include_router(router)
    app.include_router(data_router)

    @app.exception_handler(StoreError)
    async def error(_request, exc):
        return JSONResponse({"error": {"code": exc.code}}, status_code=exc.status)

    return service, app


def fred_query(series="DFF"):
    return {
        "capability": "external_data",
        "source": "ext_fred",
        "allow_fallback": False,
        "purpose": "research",
        "quality": "strict",
        "refresh": True,
        "parameters": {
            "dataset": "series",
            "arguments_json": '{"params":{"series":"'
            + series
            + '"},"query":{"cosd":"2024-01-02","coed":"2024-01-08"}}',
        },
    }


def test_data_context_creation_uses_store_only_and_is_grant_bound(tmp_path):
    service, app = host(tmp_path)
    with TestClient(app) as client:
        payload = {"grant_id": "00000000-0000-0000-0000-000000000001"}
        one = client.post("/api/research/data/contexts", json=payload)
        two = client.post("/api/research/data/contexts", json=payload)
        assert one.status_code == 201, one.text
        assert two.status_code == 200
        assert one.json()["session_id"] == two.json()["session_id"]
        sid = one.json()["session_id"]
        row = service.store.session(sid)
        assert row["created"] is False and row["source_scope"] == ["datahub"]
        assert row["mcp_data_grant_id"] == payload["grant_id"]
        other = client.post(
            "/api/research/data/contexts", json={"grant_id": "00000000-0000-0000-0000-000000000002"}
        )
        assert other.json()["session_id"] != sid


def test_query_idempotency_rejects_changed_payload_without_second_fetch(tmp_path):
    service, app = host(tmp_path)
    calls = []

    def provider(request):
        calls.append(request)
        return httpx.Response(200, text="observation_date,DFF\n2024-01-02,5.33\n2024-01-03,.\n")

    service.datahub.transport = httpx.MockTransport(provider)
    with TestClient(app) as client:
        sid = service.store.create("fingpt", "DataHub only")["id"]
        body = {"session_id": sid, "section": "market", "query": fred_query()}
        headers = {"Idempotency-Key": "mcp-public-query-0001"}
        first = client.post("/api/research/data/queries", json=body, headers=headers)
        second = client.post("/api/research/data/queries", json=body, headers=headers)
        assert first.status_code == second.status_code == 202
        assert first.json()["id"] == second.json()["id"]
        altered = {**body, "query": fred_query("SOFR")}
        conflict = client.post("/api/research/data/queries", json=altered, headers=headers)
        assert conflict.status_code == 409
        assert conflict.json()["error"]["code"] == "data_query_idempotency_conflict"
        assert len(calls) <= 1


def test_cancel_queued_query_is_terminal_without_replaying_provider(tmp_path):
    service, app = host(tmp_path)
    started = asyncio.Event()

    async def provider(_request):
        started.set()
        await asyncio.Event().wait()

    service.datahub.transport = httpx.MockTransport(provider)
    with TestClient(app) as client:
        sid = service.store.create("fingpt", "DataHub cancel")["id"]
        body = {"session_id": sid, "section": "market", "query": fred_query()}
        first = client.post(
            "/api/research/data/queries", json=body, headers={"Idempotency-Key": "mcp-cancel-0001"}
        )
        query_id = first.json()["id"]
        cancelled = client.post(f"/api/research/data/queries/{query_id}/cancel")
        assert cancelled.status_code == 200
        assert cancelled.json()["status"] == "cancelled"
        assert client.get(f"/api/research/data/queries/{query_id}").json()["status"] == "cancelled"
        replay = client.post(
            "/api/research/data/queries", json=body, headers={"Idempotency-Key": "mcp-cancel-0001"}
        )
        assert replay.json()["id"] == query_id and replay.json()["status"] == "cancelled"


def test_public_query_builder_uses_fixed_provider_contracts_and_rejects_injection():
    from app.research_web.mcp_facade.backend import public_data_query

    fred = public_data_query("ext_fred", "DFF", "2024-01-02", "2024-01-08")
    bls = public_data_query("ext_bls", "CUUR0000SA0", "2024-01-01", "2024-12-31")
    assert fred.source == "ext_fred" and bls.source == "ext_bls"
    assert fred.allow_fallback is False and fred.refresh is True
    assert "registrationkey" not in bls.parameters["arguments_json"]
    for args in (
        ("wind", "DFF", "2024-01-01", "2024-01-08"),
        ("ext_fred", "https://evil.invalid", "2024-01-01", "2024-01-08"),
        ("ext_fred", "DFF", "2024-02-01", "2024-01-08"),
    ):
        with pytest.raises(ValueError):
            public_data_query(*args)


@pytest.fixture
def gateway(tmp_path):
    accounts, user, auth = oauth(tmp_path)
    service, backend_app = host(tmp_path)
    state = SimpleNamespace(calls=[], lookups=[], fail_bls=False)

    def provider(request):
        state.calls.append(request)
        if request.url.host == "api.bls.gov":
            return httpx.Response(403, text="public endpoint refused this request")
        return httpx.Response(200, text="observation_date,DFF\n2024-01-02,5.33\n2024-01-03,.\n")

    service.datahub.transport = httpx.MockTransport(provider)

    class Pool:
        async def backend_for_readonly(self, uid):
            assert uid == user.id
            state.lookups.append(uid)
            return SimpleNamespace(url="http://account.invalid", key="")

        async def backend_for(self, _uid):
            raise AssertionError("MCP must not cold-start DSH or schedulers")

        async def close(self):
            await service.datahub.close()

    app = create_gateway(
        accounts, Pool(), origin=ORIGIN, mcp_enabled=True, weknora_oauth_origin=WK_ORIGIN
    )
    facade = app.state.mcp_facade
    asyncio.run(facade.client.aclose())
    facade.client = httpx.AsyncClient(
        transport=httpx.ASGITransport(app=backend_app), trust_env=False
    )
    facade.backend.client = facade.datahub.client = facade.client
    with TestClient(app, base_url=ORIGIN) as client:
        yield SimpleNamespace(
            client=client,
            store=facade.store,
            user=user,
            service=service,
            datahub=facade.datahub,
            state=state,
            auth=auth,
        )


def mcp(env, token, name=None, **arguments):
    params = {"name": name, "arguments": arguments} if name else None
    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call" if name else "tools/list"}
    if params is not None:
        body["params"] = params
    response = env.client.post(
        "/mcp",
        json=body,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": "2025-11-25",
        },
    )
    assert response.status_code == 200, response.text
    return response.json()["result"]


def content(result):
    assert not result.get("isError"), result
    return result.get("structuredContent") or json.loads(result["content"][0]["text"])


def query_args(request_id="fred-example-1", source="ext_fred", series_id="DFF"):
    return {
        "request_id": request_id,
        "source": source,
        "series_id": series_id,
        "start_date": "2024-01-02",
        "end_date": "2024-01-08",
    }


def completed(env, token, query_id):
    for _ in range(30):
        value = content(mcp(env, token, "rwb_datahub_status", query_id=query_id))
        if value["status"] != "running":
            return value
    raise AssertionError("query did not finish")


def test_mcp_public_query_reuses_datahub_and_preserves_frozen_evidence(gateway):
    env = gateway
    query_only_token = grant(env.store, env.user, ["rwb.read", "rwb.data.query"]).access_token
    assert len(mcp(env, query_only_token)["tools"]) == 6
    token = grant(env.store, env.user, SCOPES).access_token
    tools = mcp(env, token)["tools"]
    assert len(tools) == 66
    assert not next(t for t in tools if t["name"] == "get_economic_series")["annotations"][
        "readOnlyHint"
    ]
    series_args = {
        "request_id": "fred-example-1",
        "series": "us_dff",
        "start_date": "2024-01-02",
        "end_date": "2024-01-08",
    }
    one = content(mcp(env, token, "get_economic_series", **series_args))
    two = content(mcp(env, token, "get_economic_series", **series_args))
    assert one["id"] == two["id"]
    conflict = mcp(env, token, "get_economic_series", **{**series_args, "series": "us_cpi"})
    assert conflict["isError"] and "idempotency_conflict" in conflict["content"][0]["text"]
    result = completed(env, token, one["id"])
    assert result["status"] == "completed"
    assert result["data_success"] is True
    assert result["result"]["items"] == [
        {"observation_date": "2024-01-02", "DFF": "5.33"},
        {"observation_date": "2024-01-03", "DFF": "."},
    ]
    manifest = result["result"]["manifest"]
    assert manifest["provider"] == "ext_fred"
    assert manifest["limitations"] and manifest["files"]
    assert result["result"]["rows_sha256"]
    assert len(env.state.calls) == 1
    assert env.service.store.session(one["session_id"])["created"] is False


def test_old_readonly_token_cannot_discover_or_execute_query_tools(gateway):
    env = gateway
    token = grant(env.store, env.user, ["rwb.read"]).access_token
    assert {t["name"] for t in mcp(env, token)["tools"]} == {
        "rwb_capabilities_list",
        "rwb_datasets_list",
        "rwb_dataset_read",
        "rwb_source_read",
    }
    denied = mcp(
        env,
        token,
        "get_economic_series",
        request_id="readonly-denied",
        series="us_dff",
        start_date="2024-01-02",
        end_date="2024-01-08",
    )
    assert denied["isError"] and "access_denied" in denied["content"][0]["text"]
    assert env.state.lookups == [] and env.state.calls == []


def test_resource_metadata_advertises_optional_scope_without_requiring_it(gateway):
    env = gateway
    metadata = env.client.get("/.well-known/oauth-protected-resource/mcp").json()
    assert metadata["scopes_supported"] == SCOPES
    readonly = grant(env.store, env.user, ["rwb.read"]).access_token
    assert len(mcp(env, readonly)["tools"]) == 4


def test_query_results_are_grant_bound_and_revocation_withholds_bytes(gateway, monkeypatch):
    env = gateway
    scopes = SCOPES
    pair = grant(env.store, env.user, scopes)
    token = pair.access_token
    other = grant(env.store, env.user, scopes).access_token
    series_args = {
        "series": "us_dff",
        "start_date": "2024-01-02",
        "end_date": "2024-01-08",
    }
    first = content(
        mcp(env, token, "get_economic_series", request_id="fred-example-1", **series_args)
    )
    completed(env, token, first["id"])
    other_query = content(
        mcp(env, other, "get_economic_series", request_id="other-1", **series_args)
    )
    assert other_query["session_id"] != first["session_id"]
    denied = mcp(env, other, "rwb_datahub_status", query_id=first["id"])
    assert denied["isError"] and "access_denied" in denied["content"][0]["text"]
    grant_id = env.store.verify_access(token, resource=env.store.resource).grant_id
    original = env.datahub._get

    async def read_then_revoke(*args, **kwargs):
        raw = await original(*args, **kwargs)
        env.store.revoke_grant(grant_id, user_id=env.user.id)
        return raw

    monkeypatch.setattr(env.datahub, "_get", read_then_revoke)
    denied = mcp(env, token, "rwb_datahub_status", query_id=first["id"])
    assert denied["isError"] and "access_denied" in denied["content"][0]["text"]
    assert "structuredContent" not in denied


def test_provider_403_is_reported_without_successful_snapshot(gateway):
    env = gateway
    token = grant(env.store, env.user, SCOPES).access_token
    query = content(
        mcp(
            env,
            token,
            "get_economic_series",
            request_id="bls-1",
            source="ext_bls",
            dataset="series",
            arguments_json=json.dumps(
                {"body": {"seriesid": ["CUUR0000SA0"], "startyear": "2024", "endyear": "2024"}}
            ),
        )
    )
    result = completed(env, token, query["id"])
    assert result["status"] == "failed" or result.get("dataset", {}).get("status") == "failed"
    assert result["data_success"] is False
    assert len(env.state.calls) == 1
    assert env.state.calls[0].url.host == "api.bls.gov"


def _wait_for_datahub_query(client, query_id):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        response = client.get(f"/api/research/data/queries/{query_id}")
        assert response.status_code == 200, response.text
        status = response.json()
        if status["status"] != "running":
            return status
        time.sleep(0.01)
    raise AssertionError("DataHub query still running after 5 seconds")


def test_actual_service_only_app_allows_datahub_but_not_embedded_execution(tmp_path, monkeypatch):
    """Exercise create_app's real middleware/lifespan, not a bare router fixture."""
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    service = ResearchService(ExternalExecutionClient(), Store(tmp_path / "actual-host"))
    calls = []

    def provider(request):
        calls.append(request)
        return httpx.Response(200, text="observation_date,DFF\n2024-01-02,5.33\n")

    service.datahub.transport = httpx.MockTransport(provider)
    with TestClient(create_app(service)) as client:
        context = client.post("/api/research/data/contexts", json={"grant_id": str(uuid4())})
        assert context.status_code == 201, context.text
        sid = context.json()["session_id"]
        body = {"session_id": sid, "section": "market", "query": fred_query()}
        submitted = client.post(
            "/api/research/data/queries",
            json=body,
            headers={"Idempotency-Key": "actual-app-datahub-0001"},
        )
        assert submitted.status_code == 202, submitted.text
        query_id = submitted.json()["id"]
        status = _wait_for_datahub_query(client, query_id)
        assert status["status"] == "completed" and status["dataset"]["row_count"] == 1
        assert (
            client.post(f"/api/research/data/queries/{query_id}/cancel").json()["status"]
            == "completed"
        )
        assert len(calls) == 1
        assert service.store.session(sid)["created"] is False
        for method, path in (
            ("POST", "/api/research/sessions"),
            ("PUT", "/api/research/runtime/model"),
            ("PUT", "/api/research/data/sources/ext_fred/configuration"),
        ):
            denied = client.request(method, path, json={})
            assert (
                denied.status_code == 403
                and denied.json()["error"]["code"] == "embedded_research_disabled"
            )


@pytest.mark.asyncio
async def test_real_service_only_launcher_reaches_datahub_without_dsh(tmp_path):
    """Real RuntimePool → process spec → uvicorn → create_app, with no provider network."""
    project = Path(__file__).resolve().parents[2]
    root = tmp_path / "launcher"
    user = str(uuid4())
    pool = RuntimePool(
        RuntimeConfig(
            root=root,
            project=project,
            source=None,
            python=sys.executable,
            node=None,
            max_instances=1,
            service_only=True,
        )
    )
    try:
        backend = await pool.backend_for(user)
        assert backend.service_only and backend.runtime_pid is None
        owner = json.loads((root / "users" / user / "state" / "owner.json").read_text())
        assert owner["execution_mode"] == "external" and len(owner["pids"]) == 1
        headers = {"X-RWB-Tenant-Gateway-Key": backend.key, "Origin": backend.url}
        async with httpx.AsyncClient(
            base_url=backend.url, headers=headers, trust_env=False, timeout=15
        ) as client:
            context = await client.post(
                "/api/research/data/contexts", json={"grant_id": str(uuid4())}
            )
            assert context.status_code == 201, context.text
            sid = context.json()["session_id"]
            # Unsupported catalog source fails inside DataHub before any HTTP
            # Provider request; this is a launcher/route test, not live data proof.
            query = fred_query()
            query["source"] = "not_registered"
            body = {"session_id": sid, "section": "market", "query": query}
            submitted = await client.post(
                "/api/research/data/queries",
                json=body,
                headers={"Idempotency-Key": "real-launcher-query-0001"},
            )
            assert submitted.status_code == 202, submitted.text
            query_id = submitted.json()["id"]
            for _ in range(30):
                response = await client.get(f"/api/research/data/queries/{query_id}")
                assert response.status_code == 200, response.text
                status = response.json()
                if status["status"] != "running":
                    break
                await asyncio.sleep(0.01)
            assert status["status"] == "failed" and status["failure_code"] == "query_failed"
            cancelled = await client.post(f"/api/research/data/queries/{query_id}/cancel")
            assert cancelled.status_code == 200 and cancelled.json()["id"] == query_id
            denied = await client.post("/api/research/sessions", json={})
            assert denied.status_code == 403
    finally:
        await pool.close()


def test_configured_scope_needs_fresh_explicit_authorization(gateway):
    env = gateway
    pair = grant(env.store, env.user, ["rwb.read"])
    assert len(mcp(env, pair.access_token)["tools"]) == 4
    denied_catalog = mcp(env, pair.access_token, "rwb_datahub_catalog")
    assert denied_catalog.get("isError") is True
    denied_status = mcp(env, pair.access_token, "rwb_datahub_status", query_id=str(uuid4()))
    assert denied_status.get("isError") is True
    with pytest.raises(AccountError, match="invalid_scope"):
        env.store.rotate_refresh(pair.refresh_token, client_id="rwb-weknora", scopes=SCOPES)


def test_legacy_data_query_alias_remains_accepted_without_escalation(gateway):
    from app.research_web.mcp_facade.backend import public_data_query

    env = gateway
    # Discovery metadata advertises only the 2 primary scopes, while client registration
    # still accepts legacy rwb.data.query grants/refreshes.
    assert (
        env.client.get("/.well-known/oauth-authorization-server").json()["scopes_supported"]
        == SCOPES
    )
    assert (
        env.client.get("/.well-known/oauth-protected-resource/mcp").json()["scopes_supported"]
        == SCOPES
    )
    loaded = asyncio.run(OAuthProvider(env.store).get_client("rwb-weknora"))
    assert loaded is not None and "rwb.data.query" in (loaded.scope or "").split()

    accounts = env.store.accounts
    session, _ = accounts.login(env.user.username, PASSWORD)
    legacy_scopes = ["rwb.read", "rwb.data.query"]
    auth_resp = env.client.get(
        "/authorize",
        params={
            "client_id": "rwb-weknora",
            "response_type": "code",
            "scope": " ".join(legacy_scopes),
            "redirect_uri": WK_ORIGIN + "/api/v1/mcp-oauth/callback",
            "code_challenge": CHALLENGE,
            "code_challenge_method": "S256",
        },
        headers={"Cookie": "rwb_session=" + session},
        follow_redirects=False,
    )
    assert auth_resp.status_code == 302
    consent_page = env.client.get(
        auth_resp.headers["location"], headers={"Cookie": "rwb_session=" + session}
    )
    assert consent_page.status_code == 200
    assert (
        "FRED" in consent_page.text
        and "BLS" in consent_page.text
        and "快照" in consent_page.text
        and "DataHub" not in consent_page.text
    )
    request_id = parse_qs(urlsplit(auth_resp.headers["location"]).query)["request_id"][0]
    allowed = env.client.post(
        "/mcp/consent",
        data={"request_id": request_id, "decision": "allow"},
        headers={"Cookie": "rwb_session=" + session, "Origin": ORIGIN},
        follow_redirects=False,
    )
    code = parse_qs(urlsplit(allowed.headers["location"]).query)["code"][0]
    exchanged = env.client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "client_id": "rwb-weknora",
            "code": code,
            "code_verifier": VERIFIER,
            "redirect_uri": WK_ORIGIN + "/api/v1/mcp-oauth/callback",
        },
    )
    assert exchanged.status_code == 200, exchanged.text
    pair = exchanged.json()
    assert pair["scope"] == "rwb.read rwb.data.query"

    refreshed = env.client.post(
        "/token",
        data={
            "grant_type": "refresh_token",
            "client_id": "rwb-weknora",
            "refresh_token": pair["refresh_token"],
            "scope": "rwb.read rwb.data.query",
        },
    )
    assert refreshed.status_code == 200, refreshed.text
    legacy_pair = refreshed.json()
    assert legacy_pair["scope"] == "rwb.read rwb.data.query"

    # Legacy grant exposes exactly 6 tools (4 base + status + cancel), not catalog or 52 tasks.
    listed_names = {t["name"] for t in mcp(env, legacy_pair["access_token"])["tools"]}
    assert listed_names == {
        "rwb_capabilities_list",
        "rwb_datasets_list",
        "rwb_dataset_read",
        "rwb_source_read",
        "rwb_datahub_status",
        "rwb_datahub_cancel",
    }
    assert mcp(env, legacy_pair["access_token"], "rwb_datahub_catalog").get("isError") is True
    assert (
        mcp(
            env,
            legacy_pair["access_token"],
            "get_economic_series",
            request_id="legacy-blocked-1",
            series="us_dff",
            start_date="2024-01-02",
            end_date="2024-01-08",
        ).get("isError")
        is True
    )
    # Cannot silently escalate legacy rwb.data.query grant to rwb.data.configured via refresh.
    with pytest.raises(AccountError, match="invalid_scope"):
        env.store.rotate_refresh(
            legacy_pair["refresh_token"], client_id="rwb-weknora", scopes=SCOPES
        )
    escalate_http = env.client.post(
        "/token",
        data={
            "grant_type": "refresh_token",
            "client_id": "rwb-weknora",
            "refresh_token": legacy_pair["refresh_token"],
            "scope": " ".join(SCOPES),
        },
    )
    assert escalate_http.status_code == 400 and escalate_http.json()["error"] == "invalid_scope"

    # Existing public external_data query under this legacy grant remains readable/cancellable.
    legacy_record = env.store.verify_access(
        legacy_pair["access_token"], resource=env.store.resource
    )

    async def submit_and_finish_public_query():
        result = await env.datahub._submit_business_query(
            legacy_record,
            "legacy-existing-fred",
            public_data_query("ext_fred", "DFF", "2024-01-02", "2024-01-08"),
        )
        for _ in range(30):
            current = await env.datahub.status(legacy_record, result["id"])
            if current["status"] != "running":
                break
            await asyncio.sleep(0.01)
        return result

    submitted = asyncio.run(submit_and_finish_public_query())
    status = completed(env, legacy_pair["access_token"], submitted["id"])
    assert status["status"] == "completed" and status["data_success"] is True
    cancelled = content(
        mcp(env, legacy_pair["access_token"], "rwb_datahub_cancel", query_id=submitted["id"])
    )
    assert cancelled["id"] == submitted["id"]


def test_configured_catalog_reuses_account_readiness_without_fetch(gateway):
    from app.research_web.mcp_facade.config import RESPONSE_BYTES

    env = gateway
    token = grant(env.store, env.user, SCOPES).access_token
    assert len(mcp(env, token)["tools"]) == 66
    raw_response = env.client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "rwb_datahub_catalog", "arguments": {}},
        },
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/json, text/event-stream",
            "MCP-Protocol-Version": "2025-11-25",
        },
    )
    assert raw_response.status_code == 200, raw_response.text
    assert len(raw_response.content) < RESPONSE_BYTES
    catalog = content(raw_response.json()["result"])
    sources = {item["id"] for item in catalog["sources"]}
    assert "ext_worldbank" in sources
    assert "ext_finance_mcp" not in sources
    assert all(
        item["readiness"]["callable"] and item["readiness"]["allowed"]
        for item in catalog["sources"]
    )
    assert [item["id"] for item in catalog["business_domains"]] == [
        "stock_data",
        "fund_data",
        "index_data",
        "bond_data",
        "financial_docs",
        "economic_data",
        "analytics_data",
        "derivatives_data",
        "industry_alt_data",
        "quant_factor_data",
    ]
    assert catalog["business_directory_format"] == "rwb.business_directory.v1"
    catalog_tools = {
        tool["name"] for domain in catalog["business_domains"] for tool in domain["tools"]
    }
    assert catalog_tools == set(TASKS)
    assert catalog_tools.isdisjoint(RETIRED_STOCK_TOOLS)
    assert env.state.calls == []


def test_business_tools_list_is_grouped_by_domain_without_scope_changes(gateway):
    env = gateway
    token = grant(env.store, env.user, SCOPES).access_token
    listed = mcp(env, token)
    tools = {tool["name"]: tool for tool in listed["tools"]}
    assert len(tools) == 66
    assert set(tools).isdisjoint(RETIRED_STOCK_TOOLS)
    assert "rwb_datahub_query" not in tools
    assert "rwb_datahub_business_query" not in tools
    assert {"rwb_datahub_status", "rwb_datahub_cancel", "rwb_datahub_catalog"} <= set(tools)
    assert tools["get_stock_kline"]["_meta"]["rwb.business"]["domain"] == "stock_data"
    assert tools["get_fund_detail"]["_meta"]["rwb.business"]["domain"] == "fund_data"
    assert tools["get_index_quote"]["_meta"]["rwb.business"]["domain"] == "index_data"
    assert tools["get_index_kline"]["_meta"]["rwb.business"]["domain"] == "index_data"
    assert tools["get_bond_basicinfo"]["_meta"]["rwb.business"]["domain"] == "bond_data"
    assert tools["get_financial_news"]["_meta"]["rwb.business"]["domain"] == "financial_docs"
    assert tools["get_intel_feed"]["_meta"]["rwb.business"]["domain"] == "financial_docs"
    assert tools["get_economic_series"]["_meta"]["rwb.business"]["domain"] == "economic_data"
    assert tools["query_database_table"]["_meta"]["rwb.business"]["domain"] == "analytics_data"
    groups = listed["_meta"]["rwb.business_domains"]
    assert [item["id"] for item in groups] == [
        "stock_data",
        "fund_data",
        "index_data",
        "bond_data",
        "financial_docs",
        "economic_data",
        "analytics_data",
        "derivatives_data",
        "industry_alt_data",
        "quant_factor_data",
    ]
    grouped = {tool["name"]: item["id"] for item in groups for tool in item["tools"]}
    assert set(grouped) == set(TASKS)
    assert grouped["get_stock_board"] == "stock_data"
    assert grouped["get_stock_profile"] == "stock_data"
    assert grouped["get_index_constituents"] == "index_data"
    assert grouped["get_industry_classification"] == "index_data"
    assert grouped["search_announcements"] == "financial_docs"
    assert grouped["get_intel_feed"] == "financial_docs"
    assert grouped["search_assets"] == "stock_data"
    assert len(next(item for item in groups if item["id"] == "bond_data")["tools"]) == 3
    assert len(next(item for item in groups if item["id"] == "analytics_data")["tools"]) == 3
    assert env.state.calls == []


def test_old_readonly_listing_has_no_business_directory(gateway):
    env = gateway
    token = grant(env.store, env.user, ["rwb.read"]).access_token
    listed = mcp(env, token)
    assert len(listed["tools"]) == 4
    assert "_meta" not in listed or "rwb.business_domains" not in listed["_meta"]


def test_stock_source_views_preserve_omission_through_mcp_sdk(gateway, monkeypatch):
    env = gateway
    calls = []

    async def record_query(record, request_id, query):
        calls.append((record.grant_id, request_id, query.model_dump_json()))
        return {"id": "stock-source-view-fixture"}

    monkeypatch.setattr(env.datahub, "_submit_business_query", record_query)
    token = grant(env.store, env.user, SCOPES).access_token
    asset = "002242.SZ"
    cases = (
        (
            "get_stock_quote",
            {"assets": [asset], "view": "sina_source"},
            {"fields": ["price"]},
            "ext_sina",
            "cn-stock-quote",
            {"symbol": "sz002242"},
        ),
        (
            "get_stock_kline",
            {"asset": asset, "view": "sina_recent"},
            {"adjustment": "none"},
            "ext_sina",
            "cn-stock-daily-sample",
            {"symbol": "sz002242", "count": 20},
        ),
        (
            "get_stock_kline",
            {"asset": asset, "view": "tencent_qfq_recent"},
            {"adjustment": "none"},
            "ext_tencent",
            "cn-stock-qfq-daily",
            {"symbol": "sz002242"},
        ),
        (
            "get_stock_financials",
            {"asset": asset, "dataset": "financial_highlights"},
            {"period": "annual"},
            "ext_eastmoney",
            "stock-financial-highlights",
            {"code": "002242", "page": 1},
        ),
    )
    for index, (name, arguments, forbidden, source, dataset, params) in enumerate(cases):
        request_id = f"stock-view-{index}"
        current = mcp(env, token, name, request_id=request_id, **arguments)
        assert content(current) == {"id": "stock-source-view-fixture"}
        assert calls[-1][1] == request_id
        query = json.loads(calls[-1][2])
        assert (query["source"], query["capability"]) == (source, "external_data")
        assert query["allow_fallback"] is False
        assert query["parameters"]["dataset"] == dataset
        assert json.loads(query["parameters"]["arguments_json"]) == {"params": params}
        assert mcp(env, token, name, request_id=request_id, **arguments, **forbidden)["isError"]

    for name, arguments in (
        ("get_stock_quote", {"assets": [asset], "fields": None}),
        (
            "get_stock_kline",
            {
                "asset": asset,
                "start_date": "2025-01-01",
                "end_date": "2025-01-03",
                "adjustment": None,
            },
        ),
        ("get_stock_financials", {"asset": asset, "dataset": "summary", "period": None}),
    ):
        assert mcp(env, token, name, request_id="invalid-null", **arguments)["isError"]
    assert len(calls) == len(cases)


def test_configured_scope_rejects_direct_calls_to_hidden_raw_and_retired_tools(gateway):
    env = gateway
    token = grant(env.store, env.user, SCOPES).access_token
    for name, arguments in (
        *((name, {"request_id": "retired"}) for name in sorted(RETIRED_STOCK_TOOLS)),
        ("rwb_datahub_query", query_args()),
        (
            "rwb_datahub_business_query",
            {
                "request_id": "blocked-source",
                "query": {
                    "capability": "external_data",
                    "source": "ext_eastmoney",
                    "parameters": {"dataset": "stock-company-operations"},
                },
            },
        ),
    ):
        response = env.client.post(
            "/mcp",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": name,
                    "arguments": arguments,
                },
            },
            headers={
                "Authorization": "Bearer " + token,
                "Accept": "application/json, text/event-stream",
                "MCP-Protocol-Version": "2025-11-25",
            },
        )
        assert response.status_code == 200
        assert "tool_not_found" in response.text
    assert env.state.calls == []


def test_business_kline_uses_original_query_status_and_gangtise_binding(gateway, monkeypatch):
    env = gateway
    token = grant(env.store, env.user, SCOPES).access_token
    described = {item["name"]: item for item in mcp(env, token)["tools"]}
    macro_schema = described["get_economic_series"]["inputSchema"]
    assert {"start_date", "end_date"} <= set(macro_schema["properties"])
    assert "cn_cpi" in macro_schema["properties"]["series"]["description"]
    from app.research_web.datahub import catalog

    monkeypatch.setattr(catalog, "_dependency_status", lambda *_: (False, "fixture_unavailable"))
    monkeypatch.setattr(
        env.service.datahub.connections,
        "statuses",
        lambda: {"ext_finance_mcp": {"secret_configured": True}},
    )
    monkeypatch.setattr(
        env.service.datahub.connections,
        "read_source_secret",
        lambda source: "fixture-finance-token",
    )
    calls = []

    def provider(request):
        if request.method == "GET":
            return httpx.Response(405)
        body = json.loads(request.content)
        if body["method"] == "notifications/initialized":
            return httpx.Response(202)
        result = {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "serverInfo": {"name": "fixture", "version": "1"},
        }
        if body["method"] == "tools/list":
            result = {
                "tools": [
                    {"name": "gangtise_query", "inputSchema": {"type": "object", "properties": {}}}
                ]
            }
        if body["method"] == "tools/call":
            calls.append(body["params"])
            result = {
                "isError": False,
                "content": [],
                "structuredContent": {
                    "ok": True,
                    "data": {
                        "code": "000000",
                        "status": True,
                        "data": {
                            "total": 1,
                            "fieldList": [
                                "securityCode",
                                "tradeDate",
                                "open",
                                "high",
                                "low",
                                "close",
                                "volume",
                                "amount",
                            ],
                            "list": [["600519.SH", "2026-01-05", 10, 12, 9, 11, 100, 1100]],
                        },
                    },
                },
            }
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

    env.service.datahub.transport = httpx.MockTransport(provider)
    value = content(
        mcp(
            env,
            token,
            "get_stock_kline",
            request_id="business-kline-1",
            asset="600519.SH",
            start_date="2026-01-05",
            end_date="2026-01-05",
        )
    )
    result = completed(env, token, value["id"])
    assert result["status"] == "completed"
    assert result["result"]["manifest"]["provider"] == "ext_finance_mcp"
    assert result["data_success"] is True
    assert result["result"]["items"][0]["turnover"] == 1100
    assert calls[0]["name"] == "gangtise_query"
    assert calls[0]["arguments"]["operation"] == "查询A股日K线"
    again = content(
        mcp(
            env,
            token,
            "get_stock_kline",
            request_id="business-kline-1",
            asset="600519.SH",
            start_date="2026-01-05",
            end_date="2026-01-05",
        )
    )
    assert again["id"] == value["id"]
    assert len(calls) == 1


def test_business_financial_news_uses_cls_telegraph_and_canonical_fields(gateway):
    env = gateway
    token = grant(env.store, env.user, SCOPES).access_token
    calls = []

    def provider(request):
        calls.append(str(request.url))
        return httpx.Response(
            200,
            json={
                "errno": 0,
                "data": {
                    "roll_data": [
                        {
                            "id": 987654,
                            "ctime": 1788326831,
                            "content": "<p>央行开展逆回购操作</p>",
                        }
                    ]
                },
            },
        )

    env.service.datahub.transport = httpx.MockTransport(provider)
    value = content(
        mcp(
            env,
            token,
            "get_financial_news",
            request_id="business-news-1",
            limit=5,
        )
    )
    result = completed(env, token, value["id"])
    assert result["status"] == "completed"
    assert result["data_success"] is True
    assert result["result"]["manifest"]["provider"] == "cls"
    item = result["result"]["items"][0]
    assert item["id"] == "987654"
    assert item["content"] == "央行开展逆回购操作"
    assert item["doc_type"] == "news_flash"
    assert item["source"] == "cls"
    assert item["source_url"] == "https://www.cls.cn/detail/987654"
    assert set(result["result"]["manifest"]["fields"]) >= {
        "id",
        "content",
        "published_at",
        "source_url",
        "doc_type",
        "source",
    }
    assert len(calls) == 1


@pytest.mark.parametrize(
    "tool,operation,id_key,date_key",
    [
        ("search_announcements", "查询A股公告列表", "announcementId", "announcementDate"),
        ("search_research_reports", "查询内资研报列表", "reportId", "reportDate"),
    ],
)
def test_phase6_documents_freeze_a_single_verified_page(gateway, tool, operation, id_key, date_key):
    env = gateway
    token = grant(env.store, env.user, SCOPES).access_token
    env.service.datahub.connections.save_source("ext_finance_mcp", {"api_key": "fixture"})
    calls = []

    def provider(request):
        if request.method == "GET":
            return httpx.Response(405)
        body = json.loads(request.content)
        if body["method"] == "notifications/initialized":
            return httpx.Response(202)
        response = {
            "protocolVersion": "2025-11-25",
            "capabilities": {},
            "serverInfo": {"name": "fixture", "version": "1"},
        }
        if body["method"] == "tools/list":
            response = {
                "tools": [
                    {"name": "gangtise_query", "inputSchema": {"type": "object", "properties": {}}}
                ]
            }
        if body["method"] == "tools/call":
            calls.append(body["params"]["arguments"])
            row = {
                id_key: "123",
                date_key: "2026-11-28",
                "publishTime": "2026-11-27 17:50:51",
                "title": "Fixture",
                "securityCode": "600519.SH",
                "securityList": [{"securityCode": "600519.SH"}],
            }
            response = {
                "content": [],
                "structuredContent": {
                    "ok": True,
                    "data": {"code": 200, "data": {"total": 5, "list": [row]}},
                },
            }
        return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": response})

    env.service.datahub.transport = httpx.MockTransport(provider)
    extra = {"view": "gangtise"} if tool == "search_announcements" else {"source": "gangtise"}
    query = content(
        mcp(
            env,
            token,
            tool,
            request_id="phase6-documents",
            asset="600519.SH",
            start_date="2026-11-27",
            end_date="2026-11-27",
            offset=1,
            limit=1,
            **extra,
        )
    )
    value = completed(env, token, query["id"])
    manifest = value["result"]["manifest"]
    assert value["data_success"] is True
    assert manifest["provider_total"] == 5
    assert manifest["pagination_complete"] is False
    assert manifest["provider_metadata"]["next_offset"] == 2
    assert value["result"]["items"][0]["document_date"] == "2026-11-28"
    assert calls == [
        {
            "operation": operation,
            "arguments": {
                "securityList": ["600519.SH"],
                "startTime": "2026-11-27 00:00:00",
                "endTime": "2026-11-27 23:59:59",
                "from": 1,
                "size": 1,
            },
        }
    ]


def test_phase6_news_and_calendar_reuse_frozen_results(gateway):
    env = gateway
    token = grant(env.store, env.user, SCOPES).access_token
    responses = {
        "http://47.92.168.126/vibe-research/api/news?code=600519": {
            "data": [
                {
                    "关键词": "600519",
                    "新闻标题": "Fixture news",
                    "新闻链接": "https://example.com/news",
                }
            ]
        },
        "https://nfs.faireconomy.media/ff_calendar_thisweek.json": [
            {"date": "2026-11-29T05:15:00-05:00", "country": "All", "title": "Fixture OPEC"},
            {"date": "2026-12-04T10:30:00-05:00", "country": "EUR", "title": "Fixture speech"},
        ],
    }
    env.service.datahub.transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json=responses[str(request.url)])
    )
    news = content(
        mcp(env, token, "get_financial_news", request_id="phase6-news", asset="600519.SH")
    )
    news_value = completed(env, token, news["id"])
    assert news_value["data_success"] is True
    assert news_value["result"]["items"][0]["url"] == "https://example.com/news"
    for start, end, expected_status, expected_count in (
        ("2026-11-29", "2026-11-30", "snapshot", 1),
        ("2026-12-04", "2026-12-06", "partial", 1),
        ("2026-11-01", "2026-11-02", "partial", 0),
    ):
        calendar = content(
            mcp(
                env,
                token,
                "get_economic_calendar",
                request_id="phase6-calendar-" + start,
                start_date=start,
                end_date=end,
            )
        )
        result = completed(env, token, calendar["id"])["result"]
        assert result["manifest"]["status"] == expected_status
        assert len(result["items"]) == expected_count
        if expected_count:
            assert result["items"][0]["scheduled_at"].endswith("-05:00")


def test_business_economic_series_routes_us_fred_through_frozen_snapshot(gateway):
    env = gateway
    token = grant(env.store, env.user, SCOPES).access_token
    calls = []

    def provider(request):
        calls.append(str(request.url))
        return httpx.Response(
            200,
            text="observation_date,DFF\n2024-01-02,5.33\n2024-01-03,5.33\n",
            headers={"content-type": "text/csv"},
        )

    env.service.datahub.transport = httpx.MockTransport(provider)
    value = content(
        mcp(
            env,
            token,
            "get_economic_series",
            request_id="business-fred-1",
            series="us_dff",
            start_date="2024-01-02",
            end_date="2024-01-03",
        )
    )
    result = completed(env, token, value["id"])
    assert result["status"] == "completed"
    assert result["data_success"] is True
    assert result["result"]["manifest"]["provider"] == "ext_fred"
    assert len(result["result"]["items"]) == 2
    assert result["result"]["items"][0]["DFF"] == "5.33"
    assert len(calls) == 1
    assert "id=DFF" in calls[0]


@pytest.mark.parametrize(
    "change",
    [
        "period",
        "number",
        "status",
        "before",
        "late",
        "valid",
        "expiry_before",
        "expiry_late",
        "legacy_omitted",
    ],
)
def test_fixed_report_submission_contract(gateway, monkeypatch, change):
    from app.research_web.report_workflow_routes import router as reports
    from app.research_web.report_workflows.manager import ReportWorkflowManager

    env = gateway
    manager = env.service.report_workflows
    manager.harness.quick_create_workflow(
        workflow_id="test-report", name="合成研究任务", delivery_formats=["md"], manager=manager
    )
    token = grant(env.store, env.user).access_token
    record = env.store.verify_access(token, resource=env.store.resource)
    host_app = FastAPI()
    host_app.state.research = env.service
    host_app.include_router(reports)
    upstream = httpx.AsyncClient(transport=httpx.ASGITransport(app=host_app), trust_env=False)
    monkeypatch.setattr(env.datahub, "client", upstream)
    mode = None
    sent = []
    request = env.datahub._request

    def revoke():
        if change in ("expiry_before", "expiry_late"):
            monkeypatch.setattr(env.store.accounts, "_now", lambda: record.expires_at)
        else:
            env.store.revoke_grant(record.grant_id, user_id=env.user.id)

    async def resolve(uid):
        assert uid == env.user.id
        if mode in ("before", "expiry_before"):
            revoke()
        return SimpleNamespace(url="http://127.0.0.1:9999", key=None)

    async def receive(*args, **kwargs):
        result = await request(*args, **kwargs)
        if not mode:
            return result
        sent.append(result["receipt"].copy())
        if mode == "period":
            result["run"]["id"] = prior
        elif mode == "number":
            result["receipt"]["submission_id"] = "part-1"
        elif mode == "status":
            result["receipt"]["status"] = "approved"
        elif mode in ("late", "expiry_late"):
            revoke()
        return result

    monkeypatch.setattr(env.datahub.pool, "backend_for_readonly", resolve)
    monkeypatch.setattr(env.datahub, "_request", receive)

    def claim(period):
        key = manager.harness.create_dispatched_run("test-report", period_label=period)["run"]["id"]
        reply = content(mcp(env, token, "claim_report_run", workflow_id="test-report", run_id=key))
        assert reply["run"]["id"] == key
        return key

    def submit(key, part, text):
        kwargs = {"run_id": key, "filename": "r.md", "content": text, "append": True}
        if part is not None:
            kwargs["submission_id"] = part
        return mcp(env, token, "submit_report_run_artifact", **kwargs)

    try:
        prior = claim("2026-01")
        part_prior = None if change == "legacy_omitted" else "part-2"
        assert content(submit(prior, part_prior, "X"))["receipt"]["replayed"] is False
        current = claim("2026-02")
        assert prior != current
        part_first = None if change == "legacy_omitted" else "part-1"
        assert content(submit(current, part_first, "A"))["receipt"]["replayed"] is False
        mode = change
        part_second = None if change == "legacy_omitted" else "part-2"
        reply = submit(current, part_second, "B")
        mode = None
        assert len(sent) == (0 if change in ("before", "expiry_before") else 1)
        if change in ("valid", "legacy_omitted"):
            assert content(reply)["receipt"] == {
                "submission_id": None if change == "legacy_omitted" else "part-2",
                "replayed": False,
                "status": "received",
            }
        else:
            assert reply.get("isError") and not reply.get("structuredContent")
            code = (
                "access_denied"
                if change in ("late", "before", "expiry_late", "expiry_before")
                else "report_receipt_invalid"
            )
            assert code in reply["content"][0]["text"]
            assert current not in str(reply) and prior not in str(reply)
        host_app.state.research = SimpleNamespace(store=env.service.store)
        reopened = ReportWorkflowManager(host_app.state.research)
        host_app.state.research.report_workflows = reopened
        if change not in ("before", "late", "expiry_before", "expiry_late", "legacy_omitted"):
            assert content(submit(current, "part-2", "B"))["receipt"]["replayed"] is True
        assert reopened.harness.artifact_file(prior, "r.md")[0].read_bytes() == b"X"
        assert reopened.harness.artifact_file(current, "r.md")[0].read_bytes() == (
            b"A" if change in ("before", "expiry_before") else b"AB"
        )
    finally:
        env.client.portal.call(upstream.aclose)
