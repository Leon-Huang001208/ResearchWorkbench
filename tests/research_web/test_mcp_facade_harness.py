"""Contract tests for the universal Harness Agent MCP endpoint (/mcp/harness)."""

from __future__ import annotations

import json

import httpx
import pytest
from starlette.testclient import TestClient

from app.research_web.mcp_facade.harness import (
    HARNESS_RATE_LIMIT_PER_MIN,
    SUPPORTED_PROTOCOLS,
    HarnessTokenStore,
)
from app.research_web.multiuser.accounts import AccountError, AccountStore
from app.research_web.multiuser.gateway import create_gateway
from app.research_web.multiuser.runtime import Backend, RuntimeErrorSafe

ORIGIN = "http://localhost"
ADMIN_PW = "a safe admin password"
ALICE_PW = "a safe alice password"


class _FakePool:
    def __init__(self, running: dict[str, Backend], *, primary_user_id: str | None = None):
        self.running = running
        self.primary_user_id = primary_user_id
        self.readonly_calls: list[str] = []

    async def backend_for(self, user_id: str) -> Backend:
        if user_id not in self.running:
            raise RuntimeErrorSafe("runtime_not_running")
        return self.running[user_id]

    async def backend_for_readonly(self, user_id: str) -> Backend:
        self.readonly_calls.append(user_id)
        if user_id not in self.running:
            raise RuntimeErrorSafe("runtime_not_running")
        return self.running[user_id]

    async def stop(self, user_id: str) -> None:
        self.running.pop(user_id, None)

    async def close(self) -> None:
        return None


def _mock_transport(skills_payload: dict | None = None):
    def handler(request: httpx.Request) -> httpx.Response:
        if (
            request.url.path == "/api/research/capabilities"
            and request.url.params.get("kind") == "skill"
        ):
            return httpx.Response(
                200,
                json=skills_payload
                or {
                    "items": [
                        {
                            "id": "company-research",
                            "external_published": True,
                            "version": 1,
                            "catalog_visibility": "public",
                            "name": "Company Research",
                            "description": "Deep company research",
                            "kind": "skill",
                            "enabled": True,
                            "builtin": True,
                            "institute_group": "equity",
                            "skill_scope": "shared",
                            "metadata": {"required_tools": ["get_stock_quote"]},
                        }
                    ]
                },
            )
        if request.url.path == "/api/research/capabilities/company-research":
            return httpx.Response(
                200,
                json={
                    "id": "company-research",
                    "external_published": True,
                    "version": 1,
                    "catalog_visibility": "public",
                    "name": "Company Research",
                    "kind": "skill",
                    "enabled": True,
                    "builtin": True,
                    "current_version": {"instructions": "# Company Research Guide"},
                    "metadata": {"required_tools": ["get_stock_quote"]},
                },
            )
        if request.url.path == "/api/research/data/catalog":
            return httpx.Response(
                200,
                json={
                    "sources": [
                        {
                            "id": "akshare",
                            "name": "AKShare",
                            "fee": "free",
                            "limitations": "",
                            "readiness": {"callable": True, "allowed": True},
                        }
                    ],
                    "bindings": [
                        {
                            "source_id": "akshare",
                            "capability_id": "market_bars",
                            "implemented": True,
                        }
                    ],
                    "capabilities": [{"id": "market_bars", "name": "Market Bars"}],
                },
            )
        return httpx.Response(404, json={"error": {"code": "not_found"}})

    return httpx.MockTransport(handler)


def _build_server(tmp_path, *, alice_running: bool = True, clock=None):
    store = AccountStore(tmp_path / "accounts", clock=clock or (lambda: 1000.0))
    admin = store.create_user("admin", ADMIN_PW, "admin")
    alice = store.create_user("alice", ALICE_PW, "user")
    running = {admin.id: Backend("http://primary.local", "primary-key")}
    if alice_running:
        running[alice.id] = Backend("http://alice.local", "alice-key")
    pool = _FakePool(running, primary_user_id=admin.id)
    upstream = httpx.AsyncClient(transport=_mock_transport())
    app = create_gateway(store, pool, origin=ORIGIN, upstream=upstream, mcp_enabled=True)
    app.state.mcp_facade.harness.datahub.client = upstream
    client = TestClient(app, base_url=ORIGIN)
    return client, store, pool, admin, alice


def _login(client: TestClient, username: str, password: str) -> None:
    resp = client.post(
        "/api/server/login",
        json={"username": username, "password": password},
        headers={"Origin": ORIGIN},
    )
    assert resp.status_code == 200


def test_pat_storage_hashed_and_revoked_on_account_security_events(tmp_path):
    now = [1000.0]
    accounts = AccountStore(tmp_path / "accounts", clock=lambda: now[0])
    alice = accounts.create_user("alice", ALICE_PW)
    tokens = HarnessTokenStore(accounts)

    raw, info = tokens.create_token(alice.id, label="claude-code", ttl_days=7)
    assert raw.startswith("rwb_pat_")
    assert info.label == "claude-code"
    assert raw.encode() not in (tmp_path / "accounts" / "accounts.sqlite3").read_bytes()

    verified = tokens.verify_token(raw, issuer=ORIGIN, resource=ORIGIN + "/mcp/harness")
    assert verified.user_id == alice.id
    assert verified.grant_id == info.id

    # Expiry rejects cleanly.
    now[0] += 8 * 86400
    with pytest.raises(AccountError, match="^invalid_mcp_token$"):
        tokens.verify_token(raw, issuer=ORIGIN, resource=ORIGIN + "/mcp/harness")

    # Fresh token revoked on password reset and disable.
    raw2, _ = tokens.create_token(alice.id, label="cursor", ttl_days=30)
    assert (
        tokens.verify_token(raw2, issuer=ORIGIN, resource=ORIGIN + "/mcp/harness").user_id
        == alice.id
    )
    accounts.reset_password(alice.id, "another safe password")
    with pytest.raises(AccountError, match="^invalid_mcp_token$"):
        tokens.verify_token(raw2, issuer=ORIGIN, resource=ORIGIN + "/mcp/harness")

    raw3, _ = tokens.create_token(alice.id, label="codex", ttl_days=30)
    accounts.set_enabled(alice.id, False)
    with pytest.raises(AccountError, match="^invalid_mcp_token$"):
        tokens.verify_token(raw3, issuer=ORIGIN, resource=ORIGIN + "/mcp/harness")


def test_harness_mcp_supports_all_protocols_and_exposes_only_datahub_and_skills(tmp_path):
    client, _, pool, _, alice = _build_server(tmp_path, alice_running=True)
    with client:
        _login(client, "alice", ALICE_PW)
        created = client.post(
            "/api/server/me/mcp-tokens",
            json={"label": "my-harness", "ttl_days": 30},
            headers={"Origin": ORIGIN},
        )
        assert created.status_code == 201
        raw_token = created.json()["token"]
        token_id = created.json()["item"]["id"]
        assert raw_token.startswith("rwb_pat_")

        # Missing/bad bearer fails closed with 401.
        assert (
            client.post(
                "/mcp/harness", json={"jsonrpc": "2.0", "id": 1, "method": "ping"}
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/mcp/harness",
                json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                headers={"Authorization": "Bearer wrong"},
            ).status_code
            == 401
        )

        auth = {"Authorization": f"Bearer {raw_token}"}
        # GET returns 405 Allow: POST after auth.
        get_resp = client.get("/mcp/harness", headers=auth)
        assert get_resp.status_code == 405
        assert get_resp.headers["allow"] == "POST"

        # Negotiates every supported domestic/international MCP protocol version.
        for proto in SUPPORTED_PROTOCOLS:
            init = client.post(
                "/mcp/harness",
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": proto,
                        "capabilities": {},
                        "clientInfo": {"name": "test"},
                    },
                },
                headers=auth,
            )
            assert init.status_code == 200
            assert init.json()["result"]["protocolVersion"] == proto

        # Notification returns 202 with no body.
        notif = client.post(
            "/mcp/harness",
            json={"jsonrpc": "2.0", "method": "notifications/initialized"},
            headers=auth,
        )
        assert notif.status_code == 202

        # tools/list works WITHOUT MCP-Protocol-Version header and exposes tools according to scope.
        listed = client.post(
            "/mcp/harness",
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
            headers=auth,
        )
        assert listed.status_code == 200
        tool_names = {t["name"] for t in listed.json()["result"]["tools"]}
        assert "list_skills" in tool_names
        assert "get_skill_guide" in tool_names
        assert "rwb_datahub_browse_domains" in tool_names
        assert "rwb_datahub_execute_tool" in tool_names
        assert "get_stock_quote" in tool_names
        # Excluded report workflows and private session frozen tools:
        for forbidden in (
            "claim_report_run",
            "update_report_run_status",
            "submit_report_run_artifact",
            "list_report_workflows",
            "rwb_capabilities_list",
            "rwb_dataset_read",
            "rwb_source_read",
        ):
            assert forbidden not in tool_names
            denied = client.post(
                "/mcp/harness",
                json={
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": forbidden, "arguments": {}},
                },
                headers=auth,
            )
            assert denied.status_code == 200
            assert denied.json()["error"]["code"] == -32601

        # Calling list_skills + get_skill_guide + rwb_datahub_browse_domains succeeds on Alice's backend.
        skills_resp = client.post(
            "/mcp/harness",
            json={
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "list_skills", "arguments": {}},
            },
            headers=auth,
        )
        assert skills_resp.status_code == 200
        skills_data = skills_resp.json()["result"]["structuredContent"]
        assert skills_data["total"] == 1
        assert skills_data["skills"][0]["id"] == "company-research"
        assert pool.readonly_calls == [alice.id]

        guide_resp = client.post(
            "/mcp/harness",
            json={
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "get_skill_guide",
                    "arguments": {"skill_id": "company-research"},
                },
            },
            headers=auth,
        )
        assert guide_resp.status_code == 200
        assert (
            "Company Research Guide"
            in guide_resp.json()["result"]["structuredContent"]["instructions"]
        )

        # Revoking token immediately blocks further /mcp/harness calls.
        revoked = client.delete(f"/api/server/me/mcp-tokens/{token_id}", headers={"Origin": ORIGIN})
        assert revoked.status_code == 200
        after_revoke = client.post(
            "/mcp/harness",
            json={"jsonrpc": "2.0", "id": 6, "method": "ping"},
            headers=auth,
        )
        assert after_revoke.status_code == 401


def test_report_edit_tools_use_only_primary_admin_and_authenticated_grant(tmp_path):
    client, store, pool, admin, alice = _build_server(tmp_path)
    tokens = HarnessTokenStore(store)
    owner, grant = tokens.create_token(admin.id)
    other, _ = tokens.create_token(alice.id)
    sent = []

    def handler(request):
        sent.append(request)
        return httpx.Response(200, json={"task": None})

    def call(token, name, args):
        response = client.post(
            "/mcp/harness",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": args},
            },
            headers={"Authorization": f"Bearer {token}"},
        )
        return response.json()

    with client:
        upstream = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client.app.state.mcp_facade.harness.datahub.client = upstream
        assert call(other, "get_report_edit_task", {})["error"]["code"] == -32601
        args = {"run_id": "a" * 32, "task_id": "b" * 32, "value": "新稿"}
        assert call(other, "apply_report_edit", args)["error"]["code"] == -32601
        assert not pool.readonly_calls
        assert call(owner, "get_report_edit_task", {})["result"]["isError"] is False
        assert sent[0].url.params["grant_id"] == grant.id
        assert sent[0].headers["X-RWB-Report-Grant"] == grant.id
        assert call(owner, "apply_report_edit", {**args, "grant_id": "webhook"})["result"][
            "isError"
        ]
        assert call(owner, "apply_report_edit", args)["result"]["isError"] is False
        assert len(sent) == 2 and sent[1].url.host == "primary.local"
        assert sent[1].headers["X-RWB-Report-Grant"] == grant.id
        assert sent[1].url.path == "/api/research/report-runs/" + args["run_id"] + "/agent-result"
        assert json.loads(sent[1].content) == {
            "grant_id": grant.id,
            "task_id": args["task_id"],
            "value": "新稿",
        }
        client.portal.call(upstream.aclose)


def test_harness_mcp_strategy_b_never_falls_back_to_primary_backend(tmp_path):
    client, _, pool, admin, alice = _build_server(tmp_path, alice_running=False)
    with client:
        _login(client, "alice", ALICE_PW)
        raw_token = client.post(
            "/api/server/me/mcp-tokens",
            json={"label": "isolated"},
            headers={"Origin": ORIGIN},
        ).json()["token"]

        resp = client.post(
            "/mcp/harness",
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "list_skills", "arguments": {}},
            },
            headers={"Authorization": f"Bearer {raw_token}"},
        )
        assert resp.status_code == 200
        result = resp.json()["result"]
        assert result["isError"] is True
        err = json.loads(result["content"][0]["text"])
        assert err["error"]["code"] == "runtime_not_running"
        # Strictly queried ONLY Alice's backend, NEVER touched admin's primary backend!
        assert pool.readonly_calls == [alice.id]
        assert admin.id not in pool.readonly_calls


def test_harness_mcp_enforces_per_token_rate_limit(tmp_path, monkeypatch):
    assert HARNESS_RATE_LIMIT_PER_MIN == 240
    monkeypatch.setenv("RWB_HARNESS_RATE_LIMIT_PER_MIN", "12")
    now = [1000.0]
    client, _, _, _, _ = _build_server(tmp_path, alice_running=True, clock=lambda: now[0])
    with client:
        _login(client, "alice", ALICE_PW)
        raw_token = client.post(
            "/api/server/me/mcp-tokens",
            json={"label": "rate-test"},
            headers={"Origin": ORIGIN},
        ).json()["token"]
        auth = {"Authorization": f"Bearer {raw_token}"}
        for i in range(12):
            r = client.post(
                "/mcp/harness", json={"jsonrpc": "2.0", "id": i, "method": "ping"}, headers=auth
            )
            assert r.status_code == 200
        limited = client.post(
            "/mcp/harness", json={"jsonrpc": "2.0", "id": 999, "method": "ping"}, headers=auth
        )
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "rate_limited"


def test_harness_mcp_rate_limit_env_is_clamped(monkeypatch):
    from app.research_web.mcp_facade.harness import (
        HARNESS_RATE_LIMIT_MAX_PER_MIN,
        _resolve_harness_rate_limit_per_min,
    )

    monkeypatch.delenv("RWB_HARNESS_RATE_LIMIT_PER_MIN", raising=False)
    assert _resolve_harness_rate_limit_per_min() == 240
    monkeypatch.setenv("RWB_HARNESS_RATE_LIMIT_PER_MIN", "99999")
    assert _resolve_harness_rate_limit_per_min() == HARNESS_RATE_LIMIT_MAX_PER_MIN
    monkeypatch.setenv("RWB_HARNESS_RATE_LIMIT_PER_MIN", "0")
    assert _resolve_harness_rate_limit_per_min() == 1
    monkeypatch.setenv("RWB_HARNESS_RATE_LIMIT_PER_MIN", "not-a-number")
    assert _resolve_harness_rate_limit_per_min() == 240


def test_project_tasks_through_personal_gateway(tmp_path):
    import asyncio
    from types import SimpleNamespace
    from uuid import uuid4

    from fastapi import FastAPI
    from fastapi.responses import JSONResponse

    from app.research_web.project_task_routes import router
    from app.research_web.store import Store, StoreError

    client, accounts, pool, admin, alice = _build_server(tmp_path)
    tokens = HarnessTokenStore(accounts)
    owner, grant = tokens.create_token(alice.id)
    other, _ = tokens.create_token(alice.id)
    foreign, _ = tokens.create_token(admin.id)
    app = FastAPI()
    store = Store(tmp_path / "alice")
    sid = store.create("fingpt", "合成会话")["id"]
    import hashlib

    path = store.directory(sid) / "inputs" / "sample.txt"
    path.write_bytes(b"a" * (96 * 1024 + 1))
    selected = {
        "session_id": sid,
        "file_id": store.files(sid)[0]["id"],
        "sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
    }
    app.state.research = SimpleNamespace(store=store, lock=asyncio.Lock())
    app.include_router(router)

    @app.exception_handler(StoreError)
    async def handle(request, exc):
        return JSONResponse({"error": {"code": exc.code}}, status_code=exc.status)

    pool.running[alice.id] = Backend("http://127.0.0.1:9999", "synthetic")
    pool.running.pop(admin.id)
    key = str(uuid4())
    with TestClient(app) as web:
        response = web.post(
            "/api/research/project-tasks",
            json={
                "request_id": key,
                "session_id": sid,
                "project_id": "default",
                "files": [selected],
                "goal": "目标",
                "as_of": "今日",
                "deliverable": "摘要",
                "grant_id": grant.id,
            },
        )
        assert response.status_code == 413
        assert not store.data.get("external_project_tasks")
        body = json.loads(response.request.content)
        path.write_bytes(b"a" * (96 * 1024))
        body["files"][0]["sha256"] = hashlib.sha256(path.read_bytes()).hexdigest()
        response = web.post("/api/research/project-tasks", json=body)
        assert response.status_code == 201, response.text
        assert (
            web.get(
                "/api/research/project-tasks/queue", headers={"X-RWB-Report-Grant": grant.id}
            ).status_code
            == 403
        )
        with client:
            upstream = httpx.AsyncClient(transport=httpx.ASGITransport(app=app))
            client.app.state.mcp_facade.harness.datahub.client = upstream

            def call(token, name, args):
                return client.post(
                    "/mcp/harness",
                    headers={"Authorization": f"Bearer {token}"},
                    json={
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": name, "arguments": args},
                    },
                )

            args = {"task_id": key}
            batch = client.post(
                "/mcp/harness",
                headers={"Authorization": f"Bearer {owner}"},
                json=[
                    {
                        "jsonrpc": "2.0",
                        "id": 1,
                        "method": "tools/call",
                        "params": {"name": "claim_project_task", "arguments": args},
                    }
                ],
            )
            assert batch.status_code == 400
            assert batch.json()["error"]["message"] == "claim_requires_single_request"
            assert store.data["external_project_tasks"][key]["status"] == "waiting"
            assert call(foreign, "list_project_tasks", {}).json()["result"]["isError"]
            assert call(other, "list_project_tasks", {}).json()["result"]["structuredContent"] == {
                "items": []
            }
            assert call(other, "claim_project_task", args).json()["result"]["isError"]
            assert call(other, "claim_project_task", {**args, "grant_id": grant.id}).json()[
                "result"
            ]["isError"]
            assert (
                call(owner, "claim_project_task", args).json()["result"]["structuredContent"][
                    "goal"
                ]
                == "目标"
            )
            result = {**args, "submission_id": str(uuid4()), "result": "成果" * 5000}
            assert (
                call(owner, "submit_project_result", result).json()["result"]["structuredContent"][
                    "status"
                ]
                == "received"
            )
            review_url = f"/api/research/project-tasks/{key}/review"
            decision = {"submission_id": result["submission_id"], "decision": "accepted"}
            assert web.post(review_url, json=decision).json()["status"] == "accepted"
            assert web.post(review_url, json=decision).status_code == 200
            assert (
                call(owner, "submit_project_result", result).json()["result"]["structuredContent"][
                    "status"
                ]
                == "received"
            )
            store.soft_delete(sid)
            denied = call(owner, "submit_project_result", result).json()["result"]
            assert denied["isError"] and result["submission_id"] not in str(denied)
            store.restore(sid)
            restored = call(owner, "submit_project_result", result).json()["result"]
            assert restored["structuredContent"]["submission_id"] == result["submission_id"]
            assert store.data["external_project_tasks"][key]["status"] == "accepted"
            assert tokens.revoke_token(alice.id, grant.id)
            assert call(owner, "submit_project_result", result).status_code == 401
            client.portal.call(upstream.aclose)
        assert (
            web.get("/api/research/project-tasks", params={"session_id": sid}).json()["items"][0][
                "result"
            ]
            == "成果" * 5000
        )

        root = "/api/research/project-tasks"
        assert web.post(f"{root}/{key}/manual-package").status_code == 409
        manual = str(uuid4())
        assert (
            web.post(root, json={**body, "request_id": manual, "grant_id": None}).status_code == 201
        )
        url = f"{root}/{manual}"
        result = {"submission_id": str(uuid4()), "result": "人工提交"}
        assert web.post(url + "/manual-result", json=result).status_code == 409
        package = web.post(url + "/manual-package").json()
        assert package["task"]["id"] == manual
        assert package["task"]["files"][0]["sha256"] == body["files"][0]["sha256"]
        assert "grant_id" not in str(package) and "session_id" not in str(package)
        assert web.post(url + "/manual-package").json() == package
        assert web.post(url + "/assign", json={"grant_id": grant.id}).status_code == 409
        assert web.post(url + "/manual-result", json=result).json()["status"] == "received"
        assert web.post(url + "/manual-result", json=result).status_code == 200
        assert (
            web.post(url + "/manual-result", json={**result, "result": "更改"}).status_code == 409
        )
        decision["submission_id"] = result["submission_id"]
        assert web.post(url + "/review", json=decision).json()["status"] == "accepted"
        assert web.post(url + "/manual-package").status_code == 409


def test_project_discovery_matches_call_scope(tmp_path):
    import asyncio
    from dataclasses import replace

    from app.research_web.mcp_facade.models import SCOPE

    client, accounts, _, _, alice = _build_server(tmp_path)
    tokens = HarnessTokenStore(accounts)
    token, _ = tokens.create_token(alice.id)
    record = tokens.verify_token(token, issuer="synthetic", resource="synthetic")
    gateway = client.app.state.mcp_facade.harness
    names = {"list_project_tasks", "claim_project_task", "submit_project_result"}

    async def check():
        for identity, allowed in [(record, True), (replace(record, scopes=(SCOPE,)), False)]:
            request = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
            response = await gateway._dispatch_one(identity, request)
            visible = {tool["name"] for tool in response["result"]["tools"]}
            assert visible & names == (names if allowed else set())
            assert {"list_skills", "get_skill_guide"} <= visible
            assert not {"get_report_edit_task", "apply_report_edit"} & visible
            for name in names:
                call = {
                    **request,
                    "method": "tools/call",
                    "params": {"name": name, "arguments": {"grant_id": "invalid"}},
                }
                response = await gateway._dispatch_one(identity, call)
                if allowed:
                    assert response["result"]["isError"]
                else:
                    assert response["error"]["code"] == -32601

    asyncio.run(check())


@pytest.mark.parametrize(
    "change", ["revoke", "expire", "unavailable", "account_expired", "harness_disabled"]
)
def test_project_grant_rechecked_after_backend_resolution(tmp_path, monkeypatch, change):
    from unittest.mock import AsyncMock
    from uuid import uuid4

    now = [1000.0]
    client, accounts, _, _, alice = _build_server(tmp_path, clock=lambda: now[0])
    tokens = HarnessTokenStore(accounts)
    token, grant = tokens.create_token(alice.id, ttl_days=1)
    datahub = client.app.state.mcp_facade.harness.datahub
    resolve = datahub._backend
    forward = AsyncMock(return_value={})

    async def resolve_and_invalidate(user_id):
        backend = await resolve(user_id)
        if change == "revoke":
            assert tokens.revoke_token(alice.id, grant.id)
        elif change == "expire":
            now[0] = grant.expires_at
        elif change == "account_expired":
            accounts.update_user_governance(alice.id, expires_at=now[0])
        elif change == "harness_disabled":
            accounts.update_user_governance(alice.id, allow_mcp_harness=False)
        else:

            def unavailable():
                raise AccountError("account_store_failed", 503)

            monkeypatch.setattr(accounts, "_connection", unavailable)
        return backend

    monkeypatch.setattr(datahub, "_backend", resolve_and_invalidate)
    monkeypatch.setattr(datahub, "_request", forward)
    with client:
        response = client.post(
            "/mcp/harness",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "claim_project_task", "arguments": {"task_id": str(uuid4())}},
            },
        )
    forward.assert_not_awaited()
    result = response.json()["result"]
    assert result["isError"]
    expected = "temporarily_unavailable" if change == "unavailable" else "invalid_mcp_token"
    assert json.loads(result["content"][0]["text"])["error"]["code"] == expected


@pytest.mark.parametrize(
    "change",
    [
        "revoke",
        "expire",
        "account_disabled",
        "account_expired",
        "harness_disabled",
        "scope",
        "unavailable",
    ],
)
def test_skill_result_rechecks_authority_after_read(tmp_path, monkeypatch, change):
    from app.research_web.mcp_facade.models import SCOPE

    now = [1000.0]
    client, accounts, _, _, alice = _build_server(tmp_path, clock=lambda: now[0])
    tokens = HarnessTokenStore(accounts)
    token, grant = tokens.create_token(alice.id, ttl_days=1)
    datahub = client.app.state.mcp_facade.harness.datahub
    read = datahub._request

    async def invalidate_after_read(*args, **kwargs):
        result = await read(*args, **kwargs)
        if change == "revoke":
            assert tokens.revoke_token(alice.id, grant.id)
        elif change == "expire":
            now[0] = grant.expires_at
        elif change == "account_disabled":
            accounts.set_enabled(alice.id, False)
        elif change == "account_expired":
            accounts.update_user_governance(alice.id, expires_at=now[0])
        elif change == "harness_disabled":
            accounts.update_user_governance(alice.id, allow_mcp_harness=False)
        elif change == "scope":
            with accounts._connection() as db:
                db.execute("UPDATE mcp_api_tokens SET scopes=? WHERE id=?", (SCOPE, grant.id))
        else:

            def unavailable():
                raise AccountError("account_store_failed", 503)

            monkeypatch.setattr(accounts, "_connection", unavailable)
        return result

    monkeypatch.setattr(datahub, "_request", invalidate_after_read)
    with client:
        response = client.post(
            "/mcp/harness",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "jsonrpc": "2.0",
                "id": "guide",
                "method": "tools/call",
                "params": {
                    "name": "get_skill_guide",
                    "arguments": {"skill_id": "company-research"},
                },
            },
        )
    expected = "temporarily_unavailable" if change == "unavailable" else "invalid_mcp_token"
    assert response.json() == {
        "jsonrpc": "2.0",
        "id": "guide",
        "error": {"code": -32001, "message": expected},
    }
    assert "Company Research" not in response.text


def test_skill_batch_rechecks_before_encoding_without_replacing_other_replies(
    tmp_path, monkeypatch
):
    client, accounts, _, _, alice = _build_server(tmp_path)
    tokens = HarnessTokenStore(accounts)
    token, grant = tokens.create_token(alice.id)
    gateway = client.app.state.mcp_facade.harness
    dispatch = gateway._dispatch_one

    async def revoke_on_ping(record, item):
        reply = await dispatch(record, item)
        if item.get("method") == "ping" and "id" in item:
            assert tokens.revoke_token(alice.id, grant.id)
        return reply

    monkeypatch.setattr(gateway, "_dispatch_one", revoke_on_ping)
    request = {"jsonrpc": "2.0", "id": 4, "method": "tools/call"}
    with client:
        response = client.post(
            "/mcp/harness",
            headers={"Authorization": f"Bearer {token}"},
            json=[
                {**request, "params": {"name": "list_skills"}},
                {"jsonrpc": "2.0", "method": "ping"},
                {
                    **request,
                    "id": 5,
                    "params": {
                        "name": "get_skill_guide",
                        "arguments": {"skill_id": "company-research"},
                    },
                },
                {**request, "id": 6, "params": {"name": "get_skill_guide"}},
                {**request, "method": "ping"},
            ],
        )
    listing, guide, malformed, ping = response.json()
    assert [item["id"] for item in response.json()] == [4, 5, 6, 4]
    for item in (listing, guide):
        assert item["error"] == {"code": -32001, "message": "invalid_mcp_token"}
        assert "result" not in item
    assert malformed["result"]["isError"]
    assert ping["result"] == {}
    assert "Company Research" not in response.text


@pytest.mark.parametrize(
    "tool", ["list_project_tasks", "claim_project_task", "submit_project_result"]
)
@pytest.mark.parametrize("change", ["expire", "revoke"])
def test_project_response_rechecks_grant_before_encoding(tmp_path, monkeypatch, tool, change):
    from uuid import uuid4

    now = [1000.0]
    client, accounts, _, _, alice = _build_server(tmp_path, clock=lambda: now[0])
    tokens = HarnessTokenStore(accounts)
    token, grant = tokens.create_token(alice.id, ttl_days=1)
    gateway = client.app.state.mcp_facade.harness
    calls = []

    async def complete_once(*args, **kwargs):
        calls.append(tool)
        if change == "expire":
            now[0] = grant.expires_at
        else:
            assert tokens.revoke_token(alice.id, grant.id)
        if tool == "submit_project_result":
            body = kwargs["body"]
            return {
                "id": body["task_id"],
                "submission_id": body["submission_id"],
                "status": "received",
            }
        return {"id": "private-task", "status": "received"}

    monkeypatch.setattr(gateway.datahub, "_request", complete_once)
    args = {} if tool == "list_project_tasks" else {"task_id": str(uuid4())}
    if tool == "submit_project_result":
        args.update(submission_id=str(uuid4()), result="synthetic")
    call = {
        "jsonrpc": "2.0",
        "id": 7,
        "method": "tools/call",
        "params": {"name": tool, "arguments": args},
    }
    ping = {"jsonrpc": "2.0", "id": 7, "method": "ping"}
    single = tool == "claim_project_task"
    with client:
        response = client.post(
            "/mcp/harness",
            headers={"Authorization": f"Bearer {token}"},
            json=call if single else [call, ping],
        )
    assert calls == [tool]
    denied = {"jsonrpc": "2.0", "id": 7, "error": {"code": -32001, "message": "invalid_mcp_token"}}
    assert response.json() == (
        denied if single else [denied, {"jsonrpc": "2.0", "id": 7, "result": {}}]
    )


@pytest.mark.parametrize("field", ["id", "submission_id", "status", "error", "missing"])
def test_project_receipt_must_match_submission(tmp_path, monkeypatch, field):
    from uuid import uuid4

    client, accounts, _, _, alice = _build_server(tmp_path)
    token, _ = HarnessTokenStore(accounts).create_token(alice.id)
    args = {"task_id": str(uuid4()), "submission_id": str(uuid4()), "result": "synthetic"}
    receipt = {"id": args["task_id"], "submission_id": args["submission_id"], "status": "received"}
    if field == "missing":
        receipt.clear()
    else:
        receipt[field] = "failed" if field in ("status", "error") else str(uuid4())

    async def complete(*args, **kwargs):
        return receipt

    monkeypatch.setattr(client.app.state.mcp_facade.harness.datahub, "_request", complete)
    with client:
        response = client.post(
            "/mcp/harness",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "submit_project_result", "arguments": args},
            },
        )
    result = response.json()["result"]
    assert result["isError"] and "structuredContent" not in result
    assert "project_receipt_invalid" in result["content"][0]["text"]
    assert args["submission_id"] not in response.text


@pytest.mark.parametrize(
    "stage,change",
    [
        (stage, change)
        for stage in ("before_submit", "after_save", "after_review")
        for change in ("expiry", "revocation", "account_expiry", "harness_off")
    ]
    + [("before_submit", "task_cancel")],
)
def test_project_late_receipt_and_recovery(tmp_path, stage, change):
    import asyncio
    from copy import deepcopy
    from types import SimpleNamespace
    from uuid import uuid4

    from fastapi import FastAPI
    from fastapi.responses import JSONResponse

    from app.research_web.project_task_routes import router
    from app.research_web.store import Store, StoreError

    now = [1000.0]
    client, accounts, pool, admin, alice = _build_server(tmp_path, clock=lambda: now[0])
    tokens = HarnessTokenStore(accounts)
    owner, grant = tokens.create_token(alice.id, ttl_days=1)
    pool.running.pop(admin.id)
    pool.running[alice.id] = Backend("http://127.0.0.1:9999", "synthetic")
    app = FastAPI()
    store = Store(tmp_path / "local")
    app.state.research = SimpleNamespace(store=store, lock=asyncio.Lock())
    app.include_router(router)

    @app.exception_handler(StoreError)
    async def handle(request, exc):
        return JSONResponse({"error": {"code": exc.code}}, status_code=exc.status)

    sid = store.create("fingpt", "合成委托")["id"]
    key, receipt = str(uuid4()), str(uuid4())
    root = "/api/research/project-tasks"
    url = f"{root}/{key}"
    draft = {
        "request_id": key,
        "session_id": sid,
        "project_id": "default",
        "goal": "核对",
        "as_of": "今天",
        "deliverable": "摘要",
        "grant_id": grant.id,
    }
    submission = {"task_id": key, "submission_id": receipt, "result": "合成成果"}
    decision = {"submission_id": receipt, "decision": "accepted"}
    expected = {"id": key, "submission_id": receipt, "status": "received"}
    forwards = []
    pending = False

    def invalidate():
        if change == "expiry":
            now[0] = grant.expires_at
        elif change == "revocation":
            assert tokens.revoke_token(alice.id, grant.id)
        elif change == "account_expiry":
            accounts.update_user_governance(alice.id, expires_at=now[0])
        else:
            accounts.update_user_governance(alice.id, allow_mcp_harness=False)

    def snapshot(status, count):
        row = store.data["external_project_tasks"][key]
        assert row["status"] == status and len(row["events"]) == count
        assert Store(store.root).data["external_project_tasks"][key] == row
        return deepcopy(row)

    async def on_reply(response):
        nonlocal pending
        if response.request.url.path.endswith("/submit"):
            forwards.append(response.status_code)
            if pending:
                assert response.status_code == 200
                pending = False
                invalidate()

    def call(name, args, token=owner):
        return client.post(
            "/mcp/harness",
            headers={"Authorization": f"Bearer {token}"},
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": args},
            },
        )

    def send(token=owner):
        return call("submit_project_result", submission, token)

    def check_error(response, code):
        assert response.status_code == 200 and receipt not in response.text
        result = response.json()["result"]
        assert result["isError"] is True and "structuredContent" not in result
        assert json.loads(result["content"][0]["text"])["error"]["code"] == code

    def reissue(token, grant_id):
        new_key, new_receipt = str(uuid4()), str(uuid4())
        assert (
            web.post(root, json=dict(draft, request_id=new_key, grant_id=grant_id)).status_code
            == 201
        )
        claim = call("claim_project_task", {"task_id": new_key}, token)
        assert claim.json()["result"]["structuredContent"]["id"] == new_key
        sent = call(
            "submit_project_result",
            dict(submission, task_id=new_key, submission_id=new_receipt),
            token,
        )
        assert sent.json()["result"]["structuredContent"] == dict(
            expected, id=new_key, submission_id=new_receipt
        )
        assert (
            Store(store.root).data["external_project_tasks"][new_key]["submission_id"]
            == new_receipt
        )

    with TestClient(app) as web, client:
        upstream = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), event_hooks={"response": [on_reply]}
        )
        client.app.state.mcp_facade.harness.datahub.client = upstream
        try:
            assert web.post(root, json=draft).status_code == 201
            assert (
                call("claim_project_task", {"task_id": key}).json()["result"]["structuredContent"][
                    "id"
                ]
                == key
            )
            if change == "task_cancel":
                assert web.post(url + "/revoke").status_code == 200
                revoked = snapshot("revoked", 3)
                assert revoked["grant_id"] is None and "result" not in revoked
                check_error(send(), "task_unavailable")
                assert snapshot("revoked", 3) == revoked
                reissue(owner, grant.id)
                assert snapshot("revoked", 3) == revoked
                return
            if stage == "after_review":
                assert send().json()["result"]["structuredContent"] == expected
                assert web.post(url + "/review", json=decision).status_code == 200
            if stage == "before_submit":
                invalidate()
            else:
                pending = True
                late = send()
                assert late.json() == {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "error": {"code": -32001, "message": "invalid_mcp_token"},
                }
            state, count = {
                "before_submit": ("claimed", 2),
                "after_save": ("received", 3),
                "after_review": ("accepted", 4),
            }[stage]
            before = snapshot(state, count)
            assert forwards == [200] * (count - 2)
            denied = send()
            assert set(denied.json()) == {"error"}
            if change in ("expiry", "revocation"):
                assert denied.status_code == 401 and receipt not in denied.text
                assert denied.json()["error"]["code"] == "unauthorized"
            else:
                assert denied.status_code == 403 and receipt not in denied.text
                assert denied.json()["error"]["code"] == (
                    "account_expired" if change == "account_expiry" else "mcp_harness_disabled"
                )
            assert forwards == [200] * (count - 2) and snapshot(state, count) == before
            if change in ("account_expiry", "harness_off"):
                if change == "account_expiry":
                    accounts.update_user_governance(alice.id, expires_at=now[0] + 3600)
                else:
                    accounts.update_user_governance(alice.id, allow_mcp_harness=True)
                assert send().json()["result"]["structuredContent"] == expected
                saved = snapshot(
                    "accepted" if stage == "after_review" else "received", max(3, count)
                )
                if stage != "before_submit":
                    assert saved == before
                assert send().json()["result"]["structuredContent"] == expected
                assert snapshot(saved["status"], max(3, count)) == saved
            else:
                replacement, new_grant = tokens.create_token(alice.id)
                check_error(send(replacement), "task_unavailable")
                assert snapshot(state, count) == before
                if stage == "before_submit":
                    assert (
                        web.post(url + "/assign", json={"grant_id": new_grant.id}).status_code
                        == 409
                    )
                    assert web.post(url + "/revoke").status_code == 200
                    revoked = snapshot("revoked", 3)
                    assert revoked["grant_id"] is None and "result" not in revoked
                    check_error(send(replacement), "task_unavailable")
                    reissue(replacement, new_grant.id)
                    assert snapshot("revoked", 3) == revoked
                else:
                    assert web.post(url + "/review", json=decision).status_code == 200
                    assert snapshot("accepted", 4)["submission_id"] == receipt
        finally:
            client.portal.call(upstream.aclose)
