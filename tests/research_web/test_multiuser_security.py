"""Multiuser security, administrator actions, preview parity and team handoff authority."""

from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web.multiuser.accounts import AccountError, AccountStore
from app.research_web.multiuser.gateway import create_gateway
from app.research_web.multiuser.runtime import Backend
from app.research_web.multiuser.security import (
    GatewaySecurityShield,
    SecurityConfig,
    _identifier_fingerprint,
)
from app.research_web.multiuser.team_handoff import TeamHandoff
from app.research_web.store import StoreError

ORIGIN = "https://research.tail123.ts.net"
ADMIN_PW = "AdminPass1234!"
ALICE_PW = "AlicePass1234!"
BOB_PW = "BobPass1234!"


class _FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.value = start

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


class _FakePool:
    def __init__(
        self, running: dict[str, Backend], keys: dict[str, str], primary_user_id: str | None = None
    ):
        self.running = running
        self._keys = dict(keys)
        self.primary_user_id = primary_user_id
        self.service_only = False

    async def backend_for(self, user_id: str) -> Backend:
        return self.running[user_id]

    async def backend_for_readonly(self, user_id: str) -> Backend:
        return self.running[user_id]

    def verify_tenant_key(self, user_id: str, provided_key: str) -> bool:
        expected = self._keys.get(user_id)
        return bool(expected and provided_key == expected)

    async def stop(self, user_id: str) -> None:
        return None

    async def close(self) -> None:
        return None


def _fake_request(path: str, ua: str = "Mozilla/5.0"):
    return SimpleNamespace(
        url=SimpleNamespace(path=path),
        headers={"user-agent": ua},
        client=SimpleNamespace(host="127.0.0.1"),
    )


def _login(client: TestClient, username: str, password: str, *, ip: str = "203.0.113.2") -> str:
    resp = client.post(
        "/api/server/login",
        json={"username": username, "password": password},
        headers={"Origin": ORIGIN, "X-Forwarded-For": ip},
    )
    assert resp.status_code == 200, resp.text
    uid = resp.json()["user"]["id"]
    client.headers["X-RWB-Page-User"] = uid
    return uid


def test_shield_audit_events_redaction_ring_buffer_and_expiry():
    clock = _FakeClock(start=5000.0)
    cfg = SecurityConfig(
        login_account_max_failures=3,
        login_account_lock_seconds=120,
        login_account_hard_failures=6,
        login_account_hard_lock_seconds=600,
        bearer_fail_ip_limit_per_min=2,
        bearer_fail_ban_seconds=300,
        scanner_strike_threshold=2,
        scanner_ban_seconds=450,
        anon_ip_limit_per_min=60,
        anon_ip_burst=1,
    )
    shield = GatewaySecurityShield(cfg, clock=clock)

    # 1. Login failures & lockout keep hash-keyed _account_failures and safe label map.
    for _ in range(2):
        shield.record_login_result("203.0.113.10", "Alice", success=False)
    shield.record_login_result("203.0.113.10", "Alice", success=False)
    acct_hash = _identifier_fingerprint("Alice")
    assert acct_hash in shield._account_failures
    assert shield._fingerprint_labels[acct_hash] == "alice"

    # 2. Bearer failure + IP ban.
    shield.record_bearer_failure("198.51.100.20", path="/mcp/harness?secret=leak")
    shield.record_bearer_failure("198.51.100.20", path="/mcp/harness")

    # 3. Scanner strikes + IP ban.
    d1 = shield.check_request_preflight(_fake_request("/.env"), "192.0.2.30")
    assert not d1.allowed and d1.status_code == 404
    d2 = shield.check_request_preflight(_fake_request("/wp-login.php"), "192.0.2.30")
    assert not d2.allowed and d2.status_code == 404

    # 4. Rate limit event.
    req_api = _fake_request("/api/research/ping")
    assert shield.check_rate_limit(req_api, "203.0.113.40", None).allowed
    limited = shield.check_rate_limit(req_api, "203.0.113.40", None)
    assert not limited.allowed and limited.error_code == "rate_limited"

    snap = shield.snapshot(limit=50)
    assert snap["summary"]["active_bans_count"] == 2
    assert snap["summary"]["locked_accounts_count"] == 1
    assert snap["summary"]["recent_failures_24h"] == 5  # 3 login + 2 bearer
    assert snap["summary"]["rate_limits_24h"] == 1
    assert snap["summary"]["scanner_blocks_24h"] == 2

    ban_ips = {b["ip"]: b for b in snap["active_bans"]}
    assert set(ban_ips) == {"198.51.100.20", "192.0.2.30"}
    assert ban_ips["192.0.2.30"]["remaining_seconds"] == 450
    assert ban_ips["192.0.2.30"]["expires_at"] > 0

    assert snap["locked_accounts"][0]["username"] == "alice"
    assert snap["locked_accounts"][0]["failures"] == 3
    assert snap["locked_accounts"][0]["remaining_seconds"] == 120

    # Newest-first ordering & query string redaction.
    kinds = [evt["kind"] for evt in snap["events"]]
    assert kinds[0] == "rate_limited"
    assert set(kinds) >= {
        "login_failed",
        "login_locked",
        "bearer_failed",
        "ip_banned",
        "scanner_blocked",
        "rate_limited",
    }
    for evt in snap["events"]:
        assert evt["id"] and isinstance(evt["ts"], float)
        if evt["path"]:
            assert "secret=leak" not in evt["path"]

    # 5. Unban IP and unlock account emit audit events & immediately restore access.
    assert shield.unban_ip("198.51.100.20") is True
    assert shield.unban_ip("198.51.100.20") is False
    assert shield.check_bearer_allowed("198.51.100.20").allowed

    assert shield.unlock_account("alice") is True
    assert shield.unlock_account("alice") is False
    assert shield.check_login_allowed("203.0.113.10", "alice").allowed

    after_unlock = shield.snapshot(limit=10)
    assert after_unlock["summary"]["active_bans_count"] == 1
    assert after_unlock["summary"]["locked_accounts_count"] == 0
    assert after_unlock["events"][0]["kind"] == "account_unlocked"
    assert after_unlock["events"][1]["kind"] == "ip_unbanned"

    # 6. Ring buffer caps at 500 events and 24h counters expire after 86400s.
    for i in range(600):
        shield.record_login_result("203.0.113.99", f"user_{i % 20}", success=False)
    assert len(shield._audit_events) == 500
    assert len(shield.snapshot(limit=500)["events"]) == 500

    clock.advance(86401.0)
    aged = shield.snapshot(limit=50)
    assert aged["summary"]["active_bans_count"] == 0
    assert aged["summary"]["recent_failures_24h"] == 0
    assert aged["summary"]["rate_limits_24h"] == 0
    assert aged["summary"]["scanner_blocks_24h"] == 0


def test_shield_24h_user_call_ranking_sorting_cap_and_pruning():
    clock = _FakeClock(start=2000.0)
    shield = GatewaySecurityShield(SecurityConfig(), clock=clock)

    for idx in range(55):
        uname = f"analyst_{idx:02d}"
        for _ in range((idx % 5) + 1):
            shield.record_user_call(uname, "harness")
        if idx % 2 == 0:
            shield.record_user_call(uname, "datahub")
    # Extra calls for top user.
    for _ in range(10):
        shield.record_user_call("alice", "harness")
    for _ in range(5):
        shield.record_user_call("alice", "datahub")

    snap = shield.snapshot()
    ranking = snap["user_call_ranking_24h"]
    assert len(ranking) == 50
    assert ranking[0] == {
        "username": "alice",
        "harness_calls": 10,
        "datahub_calls": 5,
        "total": 15,
    }
    assert all(ranking[i]["total"] >= ranking[i + 1]["total"] for i in range(len(ranking) - 1))

    # Advance 24h + 1s -> old calls pruned, new call survives.
    clock.advance(86401.0)
    shield.record_user_call("bob", "datahub")
    aged_ranking = shield.snapshot()["user_call_ranking_24h"]
    assert aged_ranking == [{"username": "bob", "harness_calls": 0, "datahub_calls": 1, "total": 1}]


def test_account_store_clear_login_failures(tmp_path: Path):
    now = [1000.0]
    store = AccountStore(tmp_path / "accounts", clock=lambda: now[0])
    store.create_user("alice", ALICE_PW, "user", email="alice@example.com")

    for _ in range(5):
        with pytest.raises(AccountError, match="^invalid_credentials$"):
            store.login("alice", "WrongPass!")
    with pytest.raises(AccountError, match="^login_rate_limited$"):
        store.login("alice", ALICE_PW)

    cleared = store.clear_login_failures("alice")
    assert cleared >= 1
    _tok, acc = store.login("alice", ALICE_PW)
    assert acc.username == "alice"

    # Also works when locked by email login attempts.
    for _ in range(5):
        with pytest.raises(AccountError, match="^invalid_credentials$"):
            store.login("alice@example.com", "WrongPass!")
    with pytest.raises(AccountError, match="^login_rate_limited$"):
        store.login("alice@example.com", ALICE_PW)
    assert store.clear_login_failures("alice") >= 1
    assert store.login("alice@example.com", ALICE_PW)[1].username == "alice"


def test_gateway_security_routes_admin_only_call_ranking_and_unban_unlock(tmp_path: Path):
    clock = _FakeClock(start=10000.0)
    root = tmp_path / "server"
    root.mkdir(mode=0o700)
    accounts = AccountStore(root, clock=clock)
    admin = accounts.create_user("admin", ADMIN_PW, "admin", email="admin@example.com")
    alice = accounts.create_user("alice", ALICE_PW, "user", email="alice@example.com")
    bob = accounts.create_user("bob", BOB_PW, "user", email="bob@example.com")

    keys = {admin.id: "k" * 40, alice.id: "a" * 40, bob.id: "b" * 40}
    running = {
        admin.id: Backend("http://primary.local", keys[admin.id]),
        alice.id: Backend("http://alice.local", keys[alice.id]),
        bob.id: Backend("http://bob.local", keys[bob.id]),
    }
    pool = _FakePool(running, keys, primary_user_id=admin.id)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/research/data/catalog":
            return httpx.Response(
                200,
                json={"sources": [], "bindings": [], "capabilities": []},
            )
        return httpx.Response(200, json={"ok": True})

    upstream = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    cfg = SecurityConfig(
        trusted_proxies=frozenset({"testclient", "127.0.0.1"}),
        login_account_max_failures=3,
        login_account_lock_seconds=300,
        bearer_fail_ip_limit_per_min=2,
        bearer_fail_ban_seconds=600,
    )
    shield = GatewaySecurityShield(cfg, clock=clock)
    app = create_gateway(
        accounts,
        pool,
        origin=ORIGIN,
        upstream=upstream,
        mcp_enabled=True,
        security_shield=shield,
    )
    app.state.mcp_facade.harness.datahub.client = upstream

    with TestClient(app, base_url=ORIGIN) as client:
        # 1. Non-admin (alice) receives 403 on all security endpoints.
        _login(client, "alice", ALICE_PW, ip="203.0.113.10")
        assert client.get("/api/server/security/overview").status_code == 403
        assert (
            client.post(
                "/api/server/security/unban-ip",
                json={"ip": "203.0.113.9"},
                headers={"Origin": ORIGIN},
            ).status_code
            == 403
        )
        assert (
            client.post(
                "/api/server/security/unlock-account",
                json={"username": "bob"},
                headers={"Origin": ORIGIN},
            ).status_code
            == 403
        )

        # Mint PAT for alice, then record verified harness + datahub bridge calls.
        alice_pat = client.post(
            "/api/server/me/mcp-tokens",
            json={"label": "alice-cli"},
            headers={"Origin": ORIGIN},
        ).json()["token"]

        for _ in range(2):
            resp = client.post(
                "/mcp/harness",
                json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
                headers={
                    "Authorization": f"Bearer {alice_pat}",
                    "X-Forwarded-For": "203.0.113.11",
                },
            )
            assert resp.status_code == 200

        # Verified DataHub bridge call via poll + dispatch + result.
        poll_init = client.post(
            "/api/server/data-bridge/poll",
            json={"client_id": "alice-mac", "sources": ["akshare"], "wait_seconds": 0},
            headers={
                "Authorization": f"Bearer {alice_pat}",
                "X-Forwarded-For": "203.0.113.11",
            },
        )
        assert poll_init.status_code == 204

        async def _run_bridge_query():
            dispatch_task = asyncio.create_task(
                app.state.data_bridge.dispatch(
                    alice.id, {"capability": "market_bars", "source": "akshare"}, timeout=5.0
                )
            )
            await asyncio.sleep(0.02)
            # Test internal /api/server/internal/data-bridge/query directly in parallel.
            job = await asyncio.to_thread(
                lambda: client.post(
                    "/api/server/data-bridge/poll",
                    json={"client_id": "alice-mac", "sources": ["akshare"], "wait_seconds": 1.0},
                    headers={
                        "Authorization": f"Bearer {alice_pat}",
                        "X-Forwarded-For": "203.0.113.11",
                    },
                ).json()
            )
            await asyncio.to_thread(
                lambda: client.post(
                    "/api/server/data-bridge/result",
                    json={
                        "client_id": "alice-mac",
                        "job_id": job["job_id"],
                        "ok": True,
                        "result": {"rows": [{"close": 10.0}], "status": "complete"},
                    },
                    headers={
                        "Authorization": f"Bearer {alice_pat}",
                        "X-Forwarded-For": "203.0.113.11",
                    },
                )
            )
            return await dispatch_task

        res = asyncio.run(_run_bridge_query())
        assert res["rows"][0]["close"] == 10.0

        # Also exercise /api/server/internal/data-bridge/query HTTP route directly.
        async def _run_internal_route_query():
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as ac:
                q_task = asyncio.create_task(
                    ac.post(
                        "/api/server/internal/data-bridge/query",
                        json={"query": {"capability": "market_bars", "source": "akshare"}},
                        headers={
                            "X-RWB-Tenant-User": alice.id,
                            "X-RWB-Tenant-Gateway-Key": keys[alice.id],
                        },
                    )
                )
                await asyncio.sleep(0.02)
                p = await ac.post(
                    "/api/server/data-bridge/poll",
                    json={"client_id": "alice-mac", "sources": ["akshare"], "wait_seconds": 1.0},
                    headers={
                        "Authorization": f"Bearer {alice_pat}",
                        "X-Forwarded-For": "203.0.113.11",
                    },
                )
                job = p.json()
                await ac.post(
                    "/api/server/data-bridge/result",
                    json={
                        "client_id": "alice-mac",
                        "job_id": job["job_id"],
                        "ok": True,
                        "result": {"rows": [{"close": 12.0}], "status": "complete"},
                    },
                    headers={
                        "Authorization": f"Bearer {alice_pat}",
                        "X-Forwarded-For": "203.0.113.11",
                    },
                )
                resp_q = await q_task
                assert resp_q.status_code == 200

        asyncio.run(_run_internal_route_query())

        # 2. Trigger bearer IP ban on 203.0.113.77 and account lock on bob.
        first_bad = client.post(
            "/mcp/harness",
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            headers={
                "Authorization": "Bearer rwb_pat_badtoken",
                "X-Forwarded-For": "203.0.113.77",
            },
        )
        assert first_bad.status_code == 401
        second_bad = client.post(
            "/mcp/harness",
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            headers={
                "Authorization": "Bearer rwb_pat_badtoken",
                "X-Forwarded-For": "203.0.113.77",
            },
        )
        assert second_bad.status_code == 429
        assert (
            client.post(
                "/mcp/harness",
                json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                headers={
                    "Authorization": f"Bearer {alice_pat}",
                    "X-Forwarded-For": "203.0.113.77",
                },
            ).status_code
            == 429
        )

        for _ in range(3):
            r = client.post(
                "/api/server/login",
                json={"username": "bob", "password": "WrongPassword!"},
                headers={"Origin": ORIGIN, "X-Forwarded-For": "203.0.113.88"},
            )
            assert r.status_code == 401
        assert (
            client.post(
                "/api/server/login",
                json={"username": "bob", "password": BOB_PW},
                headers={"Origin": ORIGIN, "X-Forwarded-For": "203.0.113.88"},
            ).status_code
            == 429
        )

        # 3. Admin inspects security overview, unbans IP, and unlocks bob.
        _login(client, "admin", ADMIN_PW, ip="203.0.113.2")
        # Primary DataHub proxy call counts as datahub too.
        assert (
            client.post(
                "/api/research/data/tools/stock_quote/execute",
                json={"symbol": "000001.SZ"},
                headers={"Origin": ORIGIN, "X-Forwarded-For": "203.0.113.2"},
            ).status_code
            == 200
        )

        overview = client.get("/api/server/security/overview")
        assert overview.status_code == 200
        data = overview.json()
        assert data["summary"]["active_bans_count"] == 1
        assert data["summary"]["locked_accounts_count"] == 1
        assert data["active_bans"][0]["ip"] == "203.0.113.77"
        assert data["locked_accounts"][0]["username"] == "bob"

        ranking = {row["username"]: row for row in data["user_call_ranking_24h"]}
        assert ranking["alice"]["harness_calls"] == 2
        assert ranking["alice"]["datahub_calls"] == 1
        assert ranking["alice"]["total"] == 3
        assert ranking["admin"]["datahub_calls"] == 1

        # Strict body rejects extra fields.
        assert (
            client.post(
                "/api/server/security/unban-ip",
                json={"ip": "203.0.113.77", "extra": 1},
                headers={"Origin": ORIGIN, "X-Forwarded-For": "203.0.113.2"},
            ).status_code
            == 422
        )

        unban = client.post(
            "/api/server/security/unban-ip",
            json={"ip": "203.0.113.77"},
            headers={"Origin": ORIGIN, "X-Forwarded-For": "203.0.113.2"},
        )
        assert unban.status_code == 200
        assert unban.json()["unbanned"] is True
        assert unban.json()["summary"]["active_bans_count"] == 0

        unlock = client.post(
            "/api/server/security/unlock-account",
            json={"username": "bob"},
            headers={"Origin": ORIGIN, "X-Forwarded-For": "203.0.113.2"},
        )
        assert unlock.status_code == 200
        assert unlock.json()["unlocked"] is True
        assert unlock.json()["summary"]["locked_accounts_count"] == 0

        # Bob can now log in immediately.
        _login(client, "bob", BOB_PW, ip="203.0.113.88")


def test_dev_preview_m3_security_parity(tmp_path: Path):
    from scripts.dev_preview import DevPreviewMiddleware

    inner = FastAPI()

    @inner.get("/api/research/ping")
    async def ping():
        return {"ok": True}

    mw = DevPreviewMiddleware(
        inner,
        web_port=18088,
        dev_home=tmp_path / "dev_home",
    )

    with TestClient(mw, base_url="http://127.0.0.1:18088") as client:
        # Non-admin user `test` gets 403.
        client.cookies.set("rwb_dev_user", "dev-user")
        assert client.get("/api/server/security/overview").status_code == 403
        assert (
            client.post("/api/server/security/unban-ip", json={"ip": "203.0.113.9"}).status_code
            == 403
        )
        assert (
            client.post(
                "/api/server/security/unlock-account", json={"username": "test"}
            ).status_code
            == 403
        )

        # Admin sees seeded RFC 5737 ban, ranking for admin/test, and 3 redacted events.
        client.cookies.set("rwb_dev_user", "dev-admin")
        overview = client.get("/api/server/security/overview")
        assert overview.status_code == 200
        payload = overview.json()
        assert payload["summary"]["active_bans_count"] == 1
        assert payload["active_bans"][0]["ip"] == "203.0.113.9"
        assert len(payload["events"]) == 3
        ranking = {row["username"]: row for row in payload["user_call_ranking_24h"]}
        assert ranking["admin"]["total"] == 60
        assert ranking["test"]["total"] == 24
        # Ensure no private domain or token strings leaked.
        raw_dump = json.dumps(payload)
        assert "rwb_pat_" not in raw_dump

        # Admin unbans 203.0.113.9.
        unban = client.post("/api/server/security/unban-ip", json={"ip": "203.0.113.9"})
        assert unban.status_code == 200
        assert unban.json()["unbanned"] is True
        assert unban.json()["summary"]["active_bans_count"] == 0

        after = client.get("/api/server/security/overview").json()
        assert after["active_bans"] == []
        assert after["events"][0]["kind"] == "ip_unbanned"

        # Unlock account endpoint works cleanly.
        unlock = client.post("/api/server/security/unlock-account", json={"username": "test"})
        assert unlock.status_code == 200
        assert unlock.json()["ok"] is True


def test_shield_embedded_pat_redaction_and_harness_get_rate_limit(tmp_path: Path):
    from app.research_web.multiuser.security import _safe_display_label

    assert _safe_display_label("Bearer rwb_pat_SecretToken_123.abc") == "bearer [redacted]"
    assert _safe_display_label("alice RWB_PAT_MixedCase_99") == "alice [redacted]"
    direct_fp = _safe_display_label("rwb_pat_DirectToken_01")
    assert "rwb_pat_" not in direct_fp
    assert len(direct_fp) == 12

    clock = _FakeClock(start=7000.0)
    cfg = SecurityConfig(
        trusted_proxies=frozenset({"testclient", "127.0.0.1"}),
        anon_ip_limit_per_min=60,
        anon_ip_burst=2,
        user_data_limit_per_min=60,
        user_data_burst=2,
    )
    shield = GatewaySecurityShield(cfg, clock=clock)
    shield.record_login_result("203.0.113.5", "Bearer rwb_pat_LeakedInLogin_99", success=False)
    shield.record_user_call("user rwb_pat_LeakedInCall_88", "harness")
    shield._emit_event(
        now=clock(),
        kind="bearer_failed",
        ip="203.0.113.5",
        path="/mcp/rwb_pat_LeakedInPath_77",
        reason="invalid_mcp_token",
        detail="auth=Bearer rwb_pat_LeakedInDetail_66",
    )
    snap_dump = json.dumps(shield.snapshot(limit=20))
    assert "rwb_pat_" not in snap_dump
    assert "LeakedInLogin" not in snap_dump
    assert "LeakedInCall" not in snap_dump
    assert "LeakedInPath" not in snap_dump
    assert "LeakedInDetail" not in snap_dump

    # Verify GET /mcp/harness enforces shield.check_rate_limit.
    root = tmp_path / "server"
    root.mkdir(mode=0o700)
    accounts = AccountStore(root, clock=clock)
    admin = accounts.create_user("admin", ADMIN_PW, "admin")
    alice = accounts.create_user("alice", ALICE_PW, "user")
    keys = {admin.id: "k" * 40, alice.id: "a" * 40}
    pool = _FakePool(
        {
            admin.id: Backend("http://primary.local", keys[admin.id]),
            alice.id: Backend("http://alice.local", keys[alice.id]),
        },
        keys,
        primary_user_id=admin.id,
    )
    app = create_gateway(accounts, pool, origin=ORIGIN, mcp_enabled=True, security_shield=shield)
    with TestClient(app, base_url=ORIGIN) as client:
        _login(client, "alice", ALICE_PW, ip="203.0.113.90")
        alice_pat = client.post(
            "/api/server/me/mcp-tokens",
            json={"label": "get-rate-limit"},
            headers={"Origin": ORIGIN, "X-Forwarded-For": "203.0.113.90"},
        ).json()["token"]

        for _ in range(2):
            resp = client.get(
                "/mcp/harness",
                headers={
                    "Authorization": f"Bearer {alice_pat}",
                    "X-Forwarded-For": "203.0.113.90",
                },
            )
            assert resp.status_code != 429
        limited = client.get(
            "/mcp/harness",
            headers={
                "Authorization": f"Bearer {alice_pat}",
                "X-Forwarded-For": "203.0.113.90",
            },
        )
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "rate_limited"


# Team handoff uses an isolated project directory and no live channels.
KEY = {
    "team_id": "t",
    "project_id": "p",
    "kind": "knowledge_evidence",
    "object_id": "ref",
    "version": "v1",
}
SCOPE = {"team_id": "t", "project_id": "p"}


class Host:
    def __init__(self, path):
        self.path = path
        self.items = [
            {
                **KEY,
                "visibility": "team",
                "author_id": "departed",
                "owner_id": None,
                "plan_ids": ["first", "second"],
                "sources": [{"document_id": "private-source"}],
            }
        ]
        self.marks = []
        self.denied = set()
        self.visible = True
        self.hook = None
        self.reads = []

    def permission(self, actor_id, action, **key):
        roles = {
            "view": {"lead", "a", "b"},
            "offer": {"lead"},
            "accept": {"a", "b"},
            "decline": {"a", "b"},
            "execute": {"a", "b"},
            "approve": {"reviewer"},
        }
        return actor_id in roles[action] and (actor_id, action) not in self.denied and key == KEY

    def directory(self, **scope):
        return {
            **scope,
            **SCOPE,
            "origin": "site",
            "user_id": "user-" + scope["actor_id"],
            "workspace_id": "w",
            "items": deepcopy(self.items),
        }

    def knowledge(self, index):
        host = self

        class Reader:
            async def list_team_items(self, **scope):
                rows = index(**scope)["items"]
                host.reads.append([r["object_id"] for r in rows])
                if host.hook:
                    host.hook()
                return (
                    [
                        {k: v for k, v in r.items() if k not in ("sources", "visibility")}
                        for r in rows
                    ]
                    if host.visible
                    else []
                )

        return Reader()

    def mark(self, plan_id):
        self.marks.append(plan_id)

    def open(self, actor):
        return TeamHandoff(
            self.path,
            current_actor=lambda: actor,
            directory=self.directory,
            permission=self.permission,
            mark_handoff=self.mark,
            knowledge=self.knowledge,
        )

    def act(self, actor, decision, revision, **kwargs):
        return asyncio.run(
            self.open(actor).decide(
                actor_id=actor, decision=decision, revision=revision, **KEY, **kwargs
            )
        )


@pytest.fixture
def host(tmp_path):
    return Host(tmp_path / "handoff.db")


def test_departed_author_and_reassignment(host):
    lead = host.open("lead")
    (row,) = asyncio.run(lead.inventory(actor_id="lead", **SCOPE))
    assert row["author_id"] == "departed" and "sources" not in row and "plan_ids" not in row
    host.act("lead", "offer", 0, candidate_id="a")
    with pytest.raises(StoreError):
        host.act("b", "accept", 1)
    assert host.act("a", "decline", 1)["state"] == "unassigned"
    host.act("lead", "offer", 2, candidate_id="b")
    host.act("b", "accept", 3)
    assert host.open("lead").read_assignment(actor_id="lead", **KEY) == {
        "state": "accepted",
        "assignee_id": "b",
        "revision": 4,
    }
    assert host.items[0]["author_id"] == "departed"
    assert host.marks == ["first", "second"] * 3


def test_no_delegated_or_cross_project_claim(host):
    with pytest.raises(StoreError):
        host.act("a", "offer", 0)
    host.act("lead", "offer", 0)
    with pytest.raises(StoreError):
        asyncio.run(host.open("a").decide(actor_id="b", decision="accept", revision=1, **KEY))
    with pytest.raises(StoreError):
        asyncio.run(host.open("a").inventory(actor_id="a", team_id="t", project_id="other"))
    with pytest.raises(StoreError):
        host.act("a", "accept", 1, candidate_id="b")


def test_parallel_claim_and_reopen(host):
    host.act("lead", "offer", 0)
    barrier = Barrier(2)
    host.hook = lambda: barrier.wait(timeout=5)

    def claim(actor):
        try:
            return host.act(actor, "accept", 1)["assignee_id"]
        except StoreError as exc:
            return exc.status

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(claim, ["a", "b"]))
    assert results.count(409) == 1
    winner = host.open("lead").read_assignment(actor_id="lead", **KEY)
    assert winner["revision"] == 2 and winner["assignee_id"] in results


def test_review_authority(host):
    host.act("lead", "offer", 0)
    host.act("a", "accept", 1)
    service = host.open("a")
    args = dict(actor_id="a", approver_id="reviewer", revision=2, **KEY)
    assert service.approval_current(**args)
    assert not service.approval_current(**{**args, "revision": 1})
    host.denied.add(("reviewer", "approve"))
    assert not service.approval_current(**args)
    host.denied.add(("a", "execute"))
    with pytest.raises(StoreError):
        service.read_assignment(actor_id="a", **KEY)


def test_partial_marker_failure_aborts(host):
    host.act("lead", "offer", 0)

    def fail(plan_id):
        if plan_id == "second":
            raise OSError("private detail")

    host.mark = fail
    with pytest.raises(StoreError) as error:
        host.act("a", "accept", 1)
    assert error.value.status == 503 and "private" not in str(error.value)
    assert host.open("lead").read_assignment(actor_id="lead", **KEY)["revision"] == 1


@pytest.mark.parametrize(
    "change", ["hidden", "revoked", "version", "source", "late", "private", "missing"]
)
def test_decision_rechecks_single_target(host, change):
    host.items.append({**host.items[0], "object_id": "later"})
    host.act("lead", "offer", 0)

    def mutate():
        if change == "hidden":
            host.visible = False
        if change == "revoked":
            host.denied.add(("a", "execute"))
        if change == "version":
            host.items[0]["version"] = "v2"
        if change == "source":
            host.items[0]["sources"] = []
        if change == "private":
            host.items[0]["visibility"] = "personal"
        if change == "missing":
            host.items.clear()

    host.hook = mutate
    if change == "late":
        host.mark = lambda plan_id: host.denied.add(("a", "execute"))
    with pytest.raises(StoreError):
        host.act("a", "accept", 1)
    assert host.reads == [["ref"], ["ref"]]


def test_unavailable_is_not_empty(host):
    service = host.open("lead")
    service.directory = None
    with pytest.raises(StoreError) as error:
        asyncio.run(service.inventory(actor_id="lead", **SCOPE))
    assert error.value.status == 503
    host.visible = False
    assert asyncio.run(host.open("lead").inventory(actor_id="lead", **SCOPE)) == []


def test_denied_before_knowledge_and_non_boolean_grant(host):
    host.permission = lambda **kwargs: 1
    with pytest.raises(StoreError):
        host.act("a", "accept", 0)
    assert not host.reads
    assert host.open("a").index(actor_id="a", **SCOPE)["items"] == []


def test_reassignment_during_approval(host):
    host.act("lead", "offer", 0)
    host.act("a", "accept", 1)
    service = host.open("a")

    def changed(**query):
        if query["action"] == "approve":
            host.act("lead", "offer", 2)
        return host.permission(**query)

    service.permission = changed
    assert not service.approval_current(actor_id="a", approver_id="reviewer", revision=2, **KEY)


@pytest.mark.parametrize("failure", ["factory", "read", "cancel", "denied"])
def test_handoff_knowledge_interruption_preserves_offer(host, failure):
    host.act("lead", "offer", 0)
    marks = list(host.marks)

    def interrupt(*args):
        if failure == "cancel":
            raise asyncio.CancelledError
        if failure == "denied":
            raise StoreError("拒绝", "handoff_denied", 403)
        raise OSError("private backend detail")

    if failure == "factory":
        host.knowledge = interrupt
    else:
        host.hook = interrupt
    with pytest.raises(asyncio.CancelledError if failure == "cancel" else StoreError) as error:
        host.act("a", "accept", 1)
    if failure != "cancel":
        assert error.value.status == (403 if failure == "denied" else 503)
        assert "private backend detail" not in str(error.value)
    assert host.marks == marks
    assert host.open("lead").read_assignment(actor_id="lead", **KEY) == {
        "state": "offered",
        "assignee_id": None,
        "revision": 1,
    }


def test_team_handoff_gateway_routes_rbac_and_private_note_isolation(tmp_path):
    accounts = AccountStore(tmp_path / "accounts")
    admin = accounts.create_user("lead_admin", ADMIN_PW, role="admin")
    alice = accounts.create_user("alice_author", ALICE_PW, role="user")
    bob = accounts.create_user("bob_recipient", BOB_PW, role="user")
    charlie = accounts.create_user("charlie_peer", "CharliePass123!", role="user")
    outsider = accounts.create_user("outsider_user", "OutsiderPass123!", role="user")
    accounts.update_user_governance(alice.id, user_group="research-alpha")
    accounts.update_user_governance(bob.id, user_group="research-alpha")
    accounts.update_user_governance(charlie.id, user_group="research-alpha")
    accounts.update_user_governance(outsider.id, user_group="other-team")
    # Simulate original author Alice already leaving the team (disabled)
    accounts.set_enabled(alice.id, False)

    pool = _FakePool({}, {})
    gateway = create_gateway(accounts, pool, origin=ORIGIN)

    def _client_for(username: str, password: str, ip: str) -> tuple[TestClient, str]:
        c = TestClient(gateway, base_url=ORIGIN)
        uid = _login(c, username, password, ip=ip)
        return c, uid

    admin_client, _ = _client_for("lead_admin", ADMIN_PW, "203.0.113.10")
    bob_client, bob_id = _client_for("bob_recipient", BOB_PW, "203.0.113.11")
    charlie_client, _ = _client_for("charlie_peer", "CharliePass123!", "203.0.113.12")
    outsider_client, _ = _client_for("outsider_user", "OutsiderPass123!", "203.0.113.13")
    anon_client = TestClient(gateway, base_url=ORIGIN)

    base = "/api/server/team-handoff/projects/research-alpha/proj-weekly"
    post_headers = {"Origin": ORIGIN}

    # 1. Unauthenticated request rejected with 401
    assert anon_client.get(base + "/inventory").status_code == 401

    # 2. Unauthorized regular user cannot initiate project checklist (403)
    unauth_create = charlie_client.post(
        base + "/checklist",
        headers=post_headers,
        json={
            "items": [
                {
                    "kind": "report_workflow",
                    "object_id": "wf-weekly",
                    "version": "v1",
                    "author_id": alice.id,
                    "owner_id": alice.id,
                    "visibility": "team",
                    "plan_ids": ["plan-1"],
                }
            ]
        },
    )
    assert unauth_create.status_code == 403
    assert unauth_create.json()["code"] == "handoff_denied"

    # 3. Admin initiates checklist after Alice departed; private notes are strictly stripped & never leak
    created = admin_client.post(
        base + "/checklist",
        headers=post_headers,
        json={
            "items": [
                {
                    "kind": "report_workflow",
                    "object_id": "wf-weekly",
                    "version": "v1",
                    "author_id": alice.id,
                    "owner_id": alice.id,
                    "visibility": "team",
                    "plan_ids": ["plan-1"],
                },
                {
                    "kind": "private_note",
                    "object_id": "alice-secret-thesis",
                    "version": "v1",
                    "author_id": alice.id,
                    "owner_id": alice.id,
                    "visibility": "team",
                    "plan_ids": [],
                },
                {
                    "kind": "research_note",
                    "object_id": "alice-private-draft",
                    "version": "v1",
                    "author_id": alice.id,
                    "owner_id": alice.id,
                    "visibility": "private",
                    "plan_ids": [],
                },
            ]
        },
    )
    assert created.status_code == 201, created.text
    cdata = created.json()
    assert cdata["excluded_private_count"] == 2
    assert len(cdata["items"]) == 1
    assert cdata["items"][0]["object_id"] == "wf-weekly"
    assert "alice-secret-thesis" not in created.text
    assert "alice-private-draft" not in created.text

    # 4. Outsider from another team cannot view inventory or pending items (403)
    assert outsider_client.get(base + "/inventory").status_code == 403
    assert outsider_client.get(base + "/pending").status_code == 403

    # 5. Pending lists unassigned item; admin offers specifically to Bob
    pending_before = bob_client.get(base + "/pending", params={"state": "unassigned"})
    assert pending_before.status_code == 200
    assert len(pending_before.json()["items"]) == 1
    assert pending_before.json()["items"][0]["state"] == "unassigned"

    # Unauthorized peer Charlie cannot offer someone else's item
    charlie_offer = charlie_client.post(
        base + "/items/report_workflow/wf-weekly/offer",
        headers=post_headers,
        json={"version": "v1", "revision": 0, "candidate_id": bob_id},
    )
    assert charlie_offer.status_code == 403

    offer = admin_client.post(
        base + "/items/report_workflow/wf-weekly/offer",
        headers=post_headers,
        json={"version": "v1", "revision": 0, "candidate_id": bob_id},
    )
    assert offer.status_code == 200, offer.text
    assert offer.json()["state"] == "offered"
    assert offer.json()["candidate_id"] == bob_id

    # 6. Non-designated peer Charlie CANNOT claim Bob's offered item
    charlie_steal = charlie_client.post(
        base + "/items/report_workflow/wf-weekly/accept",
        headers=post_headers,
        json={"version": "v1", "revision": 1},
    )
    assert charlie_steal.status_code in (403, 409)

    # 7. Bob sees item in pending?mine_only=true, declines -> returns to unassigned queue
    mine = bob_client.get(base + "/pending", params={"state": "offered", "mine_only": "true"})
    assert mine.status_code == 200
    assert len(mine.json()["items"]) == 1

    decline = bob_client.post(
        base + "/items/report_workflow/wf-weekly/decline",
        headers=post_headers,
        json={"version": "v1", "revision": 1},
    )
    assert decline.status_code == 200, decline.text
    assert decline.json()["state"] == "unassigned"
    assert decline.json()["revision"] == 2

    # 8. Admin re-offers to Bob, Bob accepts -> verified assignment & empty pending list
    reoffer = admin_client.post(
        base + "/items/report_workflow/wf-weekly/offer",
        headers=post_headers,
        json={"version": "v1", "revision": 2, "candidate_id": bob_id},
    )
    assert reoffer.status_code == 200
    accept = bob_client.post(
        base + "/items/report_workflow/wf-weekly/accept",
        headers=post_headers,
        json={"version": "v1", "revision": 3},
    )
    assert accept.status_code == 200, accept.text
    assert accept.json()["state"] == "accepted"
    assert accept.json()["assignee_id"] == bob_id

    assignment = bob_client.get(
        base + "/items/report_workflow/wf-weekly/assignment", params={"version": "v1"}
    )
    assert assignment.status_code == 200
    assert assignment.json() == {"state": "accepted", "assignee_id": bob_id, "revision": 4}
    assert bob_client.get(base + "/pending").json()["items"] == []
    assert admin.id != bob_id


def test_collaboration_policy_rbac_optimistic_lock_csv_and_magic_bytes():
    import io
    import zipfile

    from app.research_web.multiuser.collaboration_policy import (
        OptimisticLockConflictError,
        UploadValidationError,
        WorkspaceRole,
        assert_optimistic_version,
        can_admin,
        can_edit,
        can_perform,
        can_read,
        sanitize_csv_cell,
        sanitize_csv_row,
        validate_upload_magic_bytes,
    )

    # 1. Owner / Editor / Viewer matrix
    assert (
        can_read(WorkspaceRole.OWNER)
        and can_edit(WorkspaceRole.OWNER)
        and can_admin(WorkspaceRole.OWNER)
    )
    assert (
        can_read(WorkspaceRole.EDITOR)
        and can_edit(WorkspaceRole.EDITOR)
        and not can_admin(WorkspaceRole.EDITOR)
    )
    assert (
        can_read(WorkspaceRole.VIEWER)
        and not can_edit(WorkspaceRole.VIEWER)
        and not can_admin(WorkspaceRole.VIEWER)
    )
    assert not can_read(None) and not can_edit("unknown") and not can_admin("viewer")
    assert can_perform("owner", "soft_delete") and not can_perform("editor", "soft_delete")
    assert can_perform("editor", "accept") and not can_perform("viewer", "accept")
    assert can_perform("viewer", "read") and not can_perform("owner", "unknown_op")

    # 2. Optimistic lock assertion (None is backward-compatible; stale raises 409 payload)
    assert assert_optimistic_version(3, None) == 3
    assert assert_optimistic_version(3, 3) == 3
    with pytest.raises(OptimisticLockConflictError) as conflict_err:
        assert_optimistic_version(3, 2, resource="checklist:t/p")
    assert conflict_err.value.status == 409
    payload = conflict_err.value.to_payload()
    assert payload["code"] == "version_conflict"
    assert payload["current_version"] == 3
    assert payload["expected_version"] == 2
    assert payload["resource"] == "checklist:t/p"

    # 3. CSV formula sanitization
    for dangerous in (
        "=cmd|' /C calc'!A0",
        "+SUM(1,2)",
        "-2+3",
        "@SUM(A1)",
        "\t=1",
        "\r=1",
        " =1+1",
    ):
        sanitized = sanitize_csv_cell(dangerous)
        assert sanitized.startswith("'")
        assert sanitize_csv_cell(sanitized) == sanitized
    assert sanitize_csv_cell("600519.SH") == "600519.SH"
    assert sanitize_csv_cell("贵州茅台") == "贵州茅台"
    assert sanitize_csv_cell(None) == ""
    assert sanitize_csv_row(["=1+1", "normal", "+2"]) == ["'=1+1", "normal", "'+2"]

    # 4. Magic-byte upload validation (valid & spoofed payloads)
    assert validate_upload_magic_bytes("report.pdf", b"%PDF-1.7\n...").detected_type == "pdf"
    assert (
        validate_upload_magic_bytes("chart.png", b"\x89PNG\r\n\x1a\n\x00\x00").detected_type
        == "png"
    )
    assert validate_upload_magic_bytes("photo.jpg", b"\xff\xd8\xff\xe0JFIF").detected_type == "jpeg"
    assert validate_upload_magic_bytes("bundle.zip", b"PK\x03\x04\x14\x00").detected_type == "zip"
    assert (
        validate_upload_magic_bytes("notes.md", "# 投研笔记\nOK".encode()).detected_type == "text"
    )
    assert (
        validate_upload_magic_bytes(
            "bom.csv", b"\xef\xbb\xbfsymbol,price\n600519.SH,1500"
        ).detected_type
        == "text"
    )

    docx_buf = io.BytesIO()
    with zipfile.ZipFile(docx_buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("word/document.xml", "<w:document/>")
    docx_bytes = docx_buf.getvalue()
    assert validate_upload_magic_bytes("memo.docx", docx_bytes).detected_type == "docx"
    assert validate_upload_magic_bytes("memo_head.docx", docx_bytes[:32]).detected_type == "docx"

    xlsx_buf = io.BytesIO()
    with zipfile.ZipFile(xlsx_buf, "w") as zf:
        zf.writestr("[Content_Types].xml", "<Types/>")
        zf.writestr("xl/workbook.xml", "<workbook/>")
    xlsx_bytes = xlsx_buf.getvalue()
    assert validate_upload_magic_bytes("model.xlsx", xlsx_bytes).detected_type == "xlsx"

    # Cross-OOXML spoofing and binary disguise rejected
    with pytest.raises(UploadValidationError) as bad_docx:
        validate_upload_magic_bytes("spoofed.docx", xlsx_bytes)
    assert bad_docx.value.code == "invalid_ooxml_archive"

    with pytest.raises(UploadValidationError) as bad_pdf:
        validate_upload_magic_bytes("fake.pdf", b"<html><script>alert(1)</script></html>")
    assert bad_pdf.value.code == "magic_byte_mismatch"

    with pytest.raises(UploadValidationError) as bad_csv:
        validate_upload_magic_bytes("evil.csv", b"MZ\x90\x00\x03\x00\x00\x00")
    assert bad_csv.value.code == "magic_byte_mismatch"

    with pytest.raises(UploadValidationError) as bad_utf8:
        validate_upload_magic_bytes("broken.txt", b"\xff\xfe\xfd\x80\x81")
    assert bad_utf8.value.code == "invalid_utf8_text"

    with pytest.raises(UploadValidationError) as bad_ext:
        validate_upload_magic_bytes("payload.exe", b"MZ\x90\x00")
    assert bad_ext.value.code == "unsupported_file_type"

    assert validate_upload_magic_bytes("empty.pdf", b"", raise_on_error=False).ok is False


def test_team_handoff_rbac_optimistic_lock_soft_delete_restore_audit_and_idor(tmp_path):
    accounts = AccountStore(tmp_path / "accounts")
    admin = accounts.create_user("lead_admin", ADMIN_PW, role="admin")
    editor = accounts.create_user("ed_user", ALICE_PW, role="user")
    viewer = accounts.create_user("view_user", BOB_PW, role="user")
    outsider = accounts.create_user("outsider_b", "OutsiderPass123!", role="user")
    accounts.update_user_governance(editor.id, user_group="team-a")
    accounts.update_user_governance(viewer.id, user_group="team-a")
    accounts.update_user_governance(outsider.id, user_group="team-b")

    gateway = create_gateway(accounts, _FakePool({}, {}), origin=ORIGIN)

    def _cli(username: str, password: str, ip: str) -> TestClient:
        c = TestClient(gateway, base_url=ORIGIN)
        _login(c, username, password, ip=ip)
        return c

    owner_cli = _cli("lead_admin", ADMIN_PW, "203.0.113.21")
    editor_cli = _cli("ed_user", ALICE_PW, "203.0.113.22")
    viewer_cli = _cli("view_user", BOB_PW, "203.0.113.23")
    outsider_cli = _cli("outsider_b", "OutsiderPass123!", "203.0.113.24")

    base = "/api/server/team-handoff/projects/team-a/proj-1"
    hdr = {"Origin": ORIGIN}

    # 1. Owner assigns explicit Editor & Viewer roles; Editor/Viewer/Outsider cannot alter roles
    assert (
        owner_cli.put(
            base + f"/roles/{editor.id}", headers=hdr, json={"role": "editor"}
        ).status_code
        == 200
    )
    assert (
        owner_cli.put(
            base + f"/roles/{viewer.id}", headers=hdr, json={"role": "viewer"}
        ).status_code
        == 200
    )
    assert (
        editor_cli.put(
            base + f"/roles/{viewer.id}", headers=hdr, json={"role": "owner"}
        ).status_code
        == 403
    )
    assert (
        owner_cli.put(
            base + f"/roles/{outsider.id}", headers=hdr, json={"role": "viewer"}
        ).status_code
        == 403
    )

    # 2. Checklist creation returns optimistic-lock version=1; stale expected_version gets 409
    item_payload = {
        "kind": "report_workflow",
        "object_id": "wf-q4",
        "version": "v1",
        "author_id": editor.id,
        "owner_id": admin.id,
        "visibility": "team",
        "plan_ids": ["p1"],
    }
    first = owner_cli.post(base + "/checklist", headers=hdr, json={"items": [item_payload]})
    assert first.status_code == 201
    assert first.json()["version"] == 1

    stale = owner_cli.post(
        base + "/checklist",
        headers=hdr,
        json={"items": [item_payload], "expected_version": 0},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "version_conflict"
    assert stale.json()["current_version"] == 1
    assert stale.json()["expected_version"] == 0

    fresh = owner_cli.post(
        base + "/checklist",
        headers=hdr,
        json={"items": [item_payload], "expected_version": 1},
    )
    assert fresh.status_code == 201
    assert fresh.json()["version"] == 2

    # 3. Viewer can read inventory & audit, but is strictly denied write/accept/decline/delete
    assert viewer_cli.get(base + "/inventory").status_code == 200
    assert viewer_cli.get(base + "/audit").status_code == 200
    assert (
        owner_cli.post(
            base + "/items/report_workflow/wf-q4/offer",
            headers=hdr,
            json={"version": "v1", "revision": 0, "candidate_id": viewer.id},
        ).status_code
        == 403
    )

    # 4. Offer to Editor with stale expected_version -> 409 version_conflict; valid succeeds
    stale_offer = owner_cli.post(
        base + "/items/report_workflow/wf-q4/offer",
        headers=hdr,
        json={"version": "v1", "revision": 0, "candidate_id": editor.id, "expected_version": 9},
    )
    assert stale_offer.status_code == 409
    assert stale_offer.json()["code"] == "version_conflict"
    assert stale_offer.json()["current_version"] == 0
    assert stale_offer.json()["expected_version"] == 9

    ok_offer = owner_cli.post(
        base + "/items/report_workflow/wf-q4/offer",
        headers=hdr,
        json={"version": "v1", "revision": 0, "candidate_id": editor.id, "expected_version": 0},
    )
    assert ok_offer.status_code == 200
    assert (
        viewer_cli.post(
            base + "/items/report_workflow/wf-q4/accept",
            headers=hdr,
            json={"version": "v1", "revision": 1},
        ).status_code
        == 403
    )
    assert (
        editor_cli.post(
            base + "/items/report_workflow/wf-q4/accept",
            headers=hdr,
            json={"version": "v1", "revision": 1, "expected_version": 1},
        ).status_code
        == 200
    )

    # 5. Soft-delete (Owner only) + optimistic-lock check + restore
    assert editor_cli.delete(base + "/items/report_workflow/wf-q4", headers=hdr).status_code == 403
    assert viewer_cli.delete(base + "/items/report_workflow/wf-q4", headers=hdr).status_code == 403
    # Item lock_version is 2 after 2 checklist saves; stale expected_version=1 returns 409
    stale_del = owner_cli.delete(
        base + "/items/report_workflow/wf-q4",
        headers=hdr,
        params={"expected_version": 1, "reason": "obsolete"},
    )
    assert stale_del.status_code == 409
    assert stale_del.json()["code"] == "version_conflict"
    assert stale_del.json()["current_version"] == 2

    deleted = owner_cli.delete(
        base + "/items/report_workflow/wf-q4",
        headers=hdr,
        params={"expected_version": 2, "reason": "archived"},
    )
    assert deleted.status_code == 200
    assert deleted.json()["deleted_at"] is not None
    assert deleted.json()["version"] == 3
    assert owner_cli.get(base + "/inventory").json()["items"] == []
    assert len(owner_cli.get(base + "/deleted").json()["items"]) == 1

    # Restore with stale expected_version -> 409; valid restores item back to inventory
    stale_restore = owner_cli.post(
        base + "/items/report_workflow/wf-q4/restore",
        headers=hdr,
        json={"expected_version": 2},
    )
    assert stale_restore.status_code == 409
    assert stale_restore.json()["code"] == "version_conflict"

    restored = owner_cli.post(
        base + "/items/report_workflow/wf-q4/restore",
        headers=hdr,
        json={"expected_version": 3},
    )
    assert restored.status_code == 200
    assert restored.json()["deleted_at"] is None
    assert restored.json()["version"] == 4
    assert len(owner_cli.get(base + "/inventory").json()["items"]) == 1

    # 6. Structured audit log captures all actions with actor_id/resource/action/timestamp
    audit_resp = owner_cli.get(base + "/audit")
    assert audit_resp.status_code == 200
    entries = audit_resp.json()["entries"]
    actions = {e["action"] for e in entries}
    assert {
        "role.update",
        "checklist.save",
        "item.offer",
        "item.accept",
        "item.soft_delete",
        "item.restore",
    }.issubset(actions)
    for entry in entries:
        assert entry["actor_id"] and entry["resource"] and entry["action"] and entry["timestamp"]

    # 7. Cross-tenant IDOR matrix: Team B outsider denied across ALL read & write endpoints
    assert outsider_cli.get(base + "/inventory").status_code == 403
    assert outsider_cli.get(base + "/pending").status_code == 403
    assert outsider_cli.get(base + "/deleted").status_code == 403
    assert outsider_cli.get(base + "/audit").status_code == 403
    assert (
        outsider_cli.get(
            base + "/items/report_workflow/wf-q4/assignment", params={"version": "v1"}
        ).status_code
        == 403
    )
    assert (
        outsider_cli.post(
            base + "/checklist", headers=hdr, json={"items": [item_payload]}
        ).status_code
        == 403
    )
    assert (
        outsider_cli.delete(base + "/items/report_workflow/wf-q4", headers=hdr).status_code == 403
    )
    assert (
        outsider_cli.post(base + "/items/report_workflow/wf-q4/restore", headers=hdr).status_code
        == 403
    )
    # Cross-user page header spoofing denied with 401
    assert (
        outsider_cli.get(base + "/inventory", headers={"X-RWB-Page-User": editor.id}).status_code
        == 401
    )


def test_gateway_x_request_id_propagation_and_tiered_sliding_window_limiter(tmp_path):
    from app.research_web.multiuser.collaboration_policy import REQUEST_ID_PATTERN
    from app.research_web.multiuser.security import (
        TieredSlidingWindowLimiter,
        classify_rate_limit_tier,
    )

    # 1. Tier classification & sliding-window per-(ip, user, tier) isolation
    assert classify_rate_limit_tier("/api/server/login") == "auth"
    assert classify_rate_limit_tier("/api/research/reports/1/export") == "export"
    assert classify_rate_limit_tier("/api/research/fingpt/sessions") == "ai"
    assert classify_rate_limit_tier("/api/research/assets/list") == "default"

    clock = _FakeClock(start=3000.0)
    limiter = TieredSlidingWindowLimiter(
        {"auth": (2, 60.0), "export": (2, 60.0), "ai": (3, 60.0), "default": (5, 60.0)},
        clock=clock,
    )
    assert limiter.check("203.0.113.1", "u1", "export").allowed
    assert limiter.check("203.0.113.1", "u1", "export").allowed
    blocked = limiter.check("203.0.113.1", "u1", "export")
    assert not blocked.allowed and blocked.status_code == 429 and (blocked.retry_after or 0) >= 1
    # Same IP+user in a different tier and different user in same tier remain unaffected
    assert limiter.check("203.0.113.1", "u1", "ai").allowed
    assert limiter.check("203.0.113.1", "u2", "export").allowed
    # Window slides cleanly after 61s
    clock.advance(61.0)
    assert limiter.check("203.0.113.1", "u1", "export").allowed

    shield = GatewaySecurityShield(
        SecurityConfig(trusted_proxies=frozenset({"testclient", "127.0.0.1"})),
        clock=clock,
    )
    assert shield.check_tiered_rate_limit("203.0.113.5", "u1", "export", limit=1).allowed
    sec_limited = shield.check_tiered_rate_limit(
        "203.0.113.5", "u1", "export", path="/api/research/export", username="alice", limit=1
    )
    assert not sec_limited.allowed and sec_limited.status_code == 429
    assert shield.snapshot(limit=5)["events"][0]["kind"] == "rate_limited"

    # 2. Gateway X-Request-Id preserve / mint / sanitize + upstream tenant 8088 forwarding
    accounts = AccountStore(tmp_path / "accounts", clock=clock)
    alice = accounts.create_user("alice", ALICE_PW, role="user")
    seen_upstream_ids: list[str | None] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_upstream_ids.append(request.headers.get("x-request-id"))
        return httpx.Response(200, json={"ok": True})

    upstream = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    pool = _FakePool({alice.id: Backend("http://alice.local", "a" * 40)}, {alice.id: "a" * 40})
    app = create_gateway(accounts, pool, origin=ORIGIN, upstream=upstream, security_shield=shield)

    with TestClient(app, base_url=ORIGIN) as client:
        # Unauthenticated rejection still echoes a valid X-Request-Id
        unauth = client.get("/api/server/me", headers={"X-Request-Id": "valid_req.123-abc"})
        assert unauth.status_code == 401
        assert unauth.headers["X-Request-Id"] == "valid_req.123-abc"

        _login(client, "alice", ALICE_PW, ip="203.0.113.8")

        # Valid X-Request-Id preserved end-to-end to tenant 8088 and echoed back
        r1 = client.get(
            "/api/research/ping",
            headers={"X-Request-Id": "trace-8089.to-8088_01"},
        )
        assert r1.status_code == 200
        assert r1.headers["X-Request-Id"] == "trace-8089.to-8088_01"
        assert seen_upstream_ids[-1] == "trace-8089.to-8088_01"

        # Missing X-Request-Id mints a valid ID and forwards it upstream
        r2 = client.get("/api/research/ping")
        assert r2.status_code == 200
        minted = r2.headers["X-Request-Id"]
        assert REQUEST_ID_PATTERN.fullmatch(minted)
        assert seen_upstream_ids[-1] == minted

        # Invalid/oversized X-Request-Id is replaced (never echoed or forwarded raw)
        bad_id = "bad id/with spaces;" + ("x" * 70)
        r3 = client.get("/api/research/ping", headers={"X-Request-Id": bad_id})
        assert r3.status_code == 200
        sanitized = r3.headers["X-Request-Id"]
        assert sanitized != bad_id
        assert REQUEST_ID_PATTERN.fullmatch(sanitized)
        assert seen_upstream_ids[-1] == sanitized


def test_gateway_boundary_middleware_enforces_tiered_rate_limit_with_429_and_retry_after(tmp_path):
    from app.research_web.multiuser.security import TieredSlidingWindowLimiter

    clock = _FakeClock(start=6000.0)
    accounts = AccountStore(tmp_path / "accounts", clock=clock)
    alice = accounts.create_user("alice", ALICE_PW, role="user")

    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True})

    upstream = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    pool = _FakePool({alice.id: Backend("http://alice.local", "a" * 40)}, {alice.id: "a" * 40})
    shield = GatewaySecurityShield(
        SecurityConfig(trusted_proxies=frozenset({"testclient", "127.0.0.1"})),
        clock=clock,
    )
    shield._tiered_limiter = TieredSlidingWindowLimiter(
        {"auth": (10, 60.0), "export": (2, 60.0), "ai": (2, 60.0), "default": (20, 60.0)},
        clock=clock,
    )
    app = create_gateway(accounts, pool, origin=ORIGIN, upstream=upstream, security_shield=shield)

    with TestClient(app, base_url=ORIGIN) as client:
        _login(client, "alice", ALICE_PW, ip="203.0.113.55")
        hdr = {"X-Forwarded-For": "203.0.113.55"}

        # First 2 export requests succeed; 3rd trips tiered sliding window -> 429 + Retry-After
        assert client.get("/api/research/reports/1/export", headers=hdr).status_code == 200
        assert client.get("/api/research/reports/1/export", headers=hdr).status_code == 200
        blocked = client.get("/api/research/reports/1/export", headers=hdr)
        assert blocked.status_code == 429
        assert blocked.json()["error"]["code"] == "rate_limited"
        retry_after = int(blocked.headers.get("retry-after", "0"))
        assert 1 <= retry_after <= 60

        # Same user on a different tier ("default") remains unaffected
        assert client.get("/api/research/assets/list", headers=hdr).status_code == 200

        # Sliding window expiry restores access cleanly
        clock.advance(61.0)
        assert client.get("/api/research/reports/1/export", headers=hdr).status_code == 200
