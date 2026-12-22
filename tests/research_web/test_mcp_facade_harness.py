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

        # tools/list works WITHOUT MCP-Protocol-Version header and exposes ONLY DataHub + Skills.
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
