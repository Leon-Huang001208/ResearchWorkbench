"""Milestone M1 backend and dev_preview parity tests for Admin Panoramic User Console."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.research_web.mcp_facade.harness import HarnessTokenStore
from app.research_web.multiuser import runtime
from app.research_web.multiuser.accounts import (
    DEFAULT_USER_QUOTA_BYTES,
    AccountError,
    AccountStore,
)
from app.research_web.multiuser.gateway import create_gateway
from app.research_web.multiuser.resident_binding import AttachedPool, LegacyBinding
from app.research_web.multiuser.runtime import Backend, RuntimeErrorSafe
from tests.research_web.system_business_cases import SystemBusinessCases
from tests.research_web.test_multiuser_runtime import (  # noqa: F401
    fake_processes as runtime_fake_processes,  # shared fixture
)

ORIGIN = "http://localhost"
ADMIN_PW = "a safe admin password"
ALICE_PW = "a safe alice password"
BOB_PW = "a safe bobby password"


def _login(client: TestClient, username: str, password: str) -> None:
    resp = client.post(
        "/api/server/login",
        json={"username": username, "password": password},
        headers={"Origin": ORIGIN},
    )
    assert resp.status_code == 200, resp.text
    client.headers["X-RWB-Page-User"] = resp.json()["user"]["id"]


class _ConsolePool:
    def __init__(self, root: Path, *, primary_user_id: str, max_instances: int = 10):
        self.config = SimpleNamespace(root=root, max_instances=max_instances, service_only=False)
        self.primary_user_id = primary_user_id
        self.running: dict[str, dict] = {
            primary_user_id: {
                "runtime_status": "running",
                "active_requests": 0,
                "last_used_at": 1000.0,
                "idle_seconds": 5.0,
            }
        }
        self.stopped: list[str] = []

    async def backend_for(self, user_id: str) -> Backend:
        self.running[user_id] = {
            "runtime_status": "running",
            "active_requests": 0,
            "last_used_at": 1000.0,
            "idle_seconds": 0.0,
        }
        return Backend("http://127.0.0.1:19999", f"key-{user_id}")

    async def backend_for_readonly(self, user_id: str) -> Backend:
        if user_id not in self.running:
            raise RuntimeErrorSafe("runtime_not_running")
        return Backend("http://127.0.0.1:19999", f"key-{user_id}")

    def runtime_snapshots(self) -> dict[str, dict]:
        return dict(self.running)

    async def stop(self, user_id: str) -> None:
        self.stopped.append(user_id)
        self.running.pop(user_id, None)

    async def close(self) -> None:
        return None


def test_account_store_m1_migration_touch_revoke_and_delete(tmp_path: Path):
    # Legacy DB without M1/M2/M4 governance columns migrates idempotently.
    legacy_root = tmp_path / "legacy_accounts"
    legacy_root.mkdir(mode=0o700)
    legacy_db = legacy_root / "accounts.sqlite3"
    legacy_db.touch(mode=0o600)
    with sqlite3.connect(legacy_db) as db:
        db.execute("""
            CREATE TABLE accounts (
                id TEXT PRIMARY KEY,
                username TEXT UNIQUE NOT NULL,
                role TEXT NOT NULL CHECK(role IN ('admin', 'user')),
                enabled INTEGER NOT NULL CHECK(enabled IN (0, 1)),
                salt BLOB NOT NULL,
                password_hash BLOB NOT NULL,
                scrypt_n INTEGER NOT NULL,
                scrypt_r INTEGER NOT NULL,
                scrypt_p INTEGER NOT NULL
            )
            """)

    now = [1000.0]
    store = AccountStore(legacy_root, clock=lambda: now[0])
    # Re-opening is idempotent.
    store = AccountStore(legacy_root, clock=lambda: now[0])

    with sqlite3.connect(store.path) as db:
        cols = {row[1] for row in db.execute("PRAGMA table_info(accounts)").fetchall()}
    assert {
        "email",
        "last_active_at",
        "quota_bytes",
        "allow_mcp_harness",
        "allow_custom_models",
        "expires_at",
    }.issubset(cols)

    admin = store.create_user("admin", ADMIN_PW, "admin", email="admin@example.com")
    alice = store.create_user("alice", ALICE_PW, "user", email="alice@example.com")
    # Account.public() invariant must be preserved.
    assert set(alice.public().keys()) == {"id", "username", "role", "enabled", "email"}

    gov = store.get_user_governance(alice.id)
    assert gov == {
        "email": "alice@example.com",
        "last_active_at": None,
        "quota_bytes": DEFAULT_USER_QUOTA_BYTES,
        "allow_mcp_harness": True,
        "allow_custom_models": True,
        "expires_at": None,
        "must_change_password": False,
        "user_group": None,
    }

    # Login records initial last_active_at, and touch_last_active throttles within min_interval.
    tok1, _ = store.login("alice", ALICE_PW)
    tok2, _ = store.login("alice", ALICE_PW)
    assert store.get_user_governance(alice.id)["last_active_at"] == 1000.0

    now[0] = 1020.0
    store.touch_last_active(alice.id, min_interval=60.0)
    assert store.get_user_governance(alice.id)["last_active_at"] == 1000.0

    now[0] = 1065.0
    store.touch_last_active(alice.id, min_interval=60.0)
    assert store.get_user_governance(alice.id)["last_active_at"] == 1065.0

    gov_map = store.list_governance_map()
    assert set(gov_map.keys()) == {admin.id, alice.id}
    assert gov_map[alice.id]["last_active_at"] == 1065.0

    # revoke_all_sessions revokes only target user sessions.
    admin_tok, _ = store.login("admin", ADMIN_PW)
    assert store.active_session_counts() == {admin.id: 1, alice.id: 2}
    revoked = store.revoke_all_sessions(alice.id)
    assert revoked == 2
    assert store.authenticate(tok1) is None
    assert store.authenticate(tok2) is None
    assert store.authenticate(admin_tok) == admin

    # delete_user guards self, primary, last active admin, unknown.
    with pytest.raises(AccountError, match="^cannot_delete_self$") as self_exc:
        store.delete_user(admin.id, admin.id)
    assert self_exc.value.status == 409

    with pytest.raises(AccountError, match="^cannot_delete_primary$") as prim_exc:
        store.delete_user(alice.id, admin.id, primary_user_id=alice.id)
    assert prim_exc.value.status == 409

    other_admin = store.create_user("admin2", ADMIN_PW, "admin")
    with pytest.raises(AccountError, match="^last_active_admin$") as last_exc:
        store.set_enabled(other_admin.id, False)
        store.delete_user(admin.id, other_admin.id)
    assert last_exc.value.status == 409

    with pytest.raises(AccountError, match="^account_not_found$"):
        store.delete_user(str(uuid4()), admin.id)

    # Deleting normal user removes account and cleans sessions.
    store.login("alice", ALICE_PW)
    assert store.delete_user(alice.id, admin.id) is True
    assert [u.id for u in store.list_users()] == [admin.id, other_admin.id]


def test_harness_token_store_revoke_all_and_active_counts(tmp_path: Path):
    now = [1000.0]
    accounts = AccountStore(tmp_path / "accounts", clock=lambda: now[0])
    alice = accounts.create_user("alice", ALICE_PW)
    bob = accounts.create_user("bob", BOB_PW)
    tokens = HarnessTokenStore(accounts)

    t1, _ = tokens.create_token(alice.id, label="dev1")
    t2, _ = tokens.create_token(alice.id, label="dev2", ttl_days=7)
    t_exp, _ = tokens.create_token(alice.id, label="expired", ttl_days=1)
    b1, _ = tokens.create_token(bob.id, label="bob1")

    now[0] += 2 * 86400  # expire t_exp while t2 (7d) and t1 (none) remain active
    assert tokens.active_token_counts() == {alice.id: 2, bob.id: 1}

    revoked = tokens.revoke_all_tokens(alice.id)
    assert revoked == 3  # all non-revoked rows for alice
    assert tokens.active_token_counts() == {bob.id: 1}
    for tok in (t1, t2, t_exp):
        with pytest.raises(AccountError, match="^invalid_mcp_token$"):
            tokens.verify_token(tok, issuer=ORIGIN, resource=ORIGIN + "/mcp/harness")
    assert (
        tokens.verify_token(b1, issuer=ORIGIN, resource=ORIGIN + "/mcp/harness").user_id == bob.id
    )


@pytest.mark.asyncio
async def test_runtime_pool_snapshots_and_hibernate_preserves_disk(
    tmp_path: Path, runtime_fake_processes  # noqa: F811
):
    cfg = runtime.RuntimeConfig(
        tmp_path / "server", tmp_path, tmp_path, "/venv/bin/python", "/node/bin/node"
    )
    pool = runtime.RuntimePool(cfg)
    alice = str(uuid4())
    bob = str(uuid4())
    try:
        backend = await pool.backend_for(alice)
        marker = cfg.root / "users" / alice / "research-web" / "marker.txt"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("persist-me", encoding="utf-8")

        snaps = pool.runtime_snapshots()
        assert snaps[alice]["runtime_status"] == "running"
        assert snaps[alice]["active_requests"] == 0
        assert snaps[alice]["last_used_at"] is not None
        assert snaps[alice]["idle_seconds"] >= 0.0

        # Busy instance cannot be hibernated.
        ticket = await pool.request_started(alice, backend)
        assert pool.runtime_snapshots()[alice]["active_requests"] == 1
        with pytest.raises(RuntimeErrorSafe, match="^runtime_busy$") as busy_exc:
            await pool.hibernate_user(alice)
        assert busy_exc.value.status == 409

        await pool.request_finished(alice, ticket)
        res = await pool.hibernate_user(alice)
        assert res["runtime_status"] == "hibernated"
        assert res["already_stopped"] is False
        assert marker.read_text(encoding="utf-8") == "persist-me"
        assert pool.runtime_snapshots()[alice]["runtime_status"] == "hibernated"

        # Hibernating an already hibernated user is idempotent.
        again = await pool.hibernate_user(alice)
        assert again["runtime_status"] == "hibernated"
        assert again["already_stopped"] is True

        # Hibernating an unstarted user reports stopped.
        unstarted = await pool.hibernate_user(bob)
        assert unstarted["runtime_status"] == "stopped"
        assert unstarted["already_stopped"] is True

        # Waking up clears hibernated flag and resumes cleanly.
        await pool.backend_for(alice)
        assert pool.runtime_snapshots()[alice]["runtime_status"] == "running"
    finally:
        await pool.close()


@pytest.mark.asyncio
async def test_attached_pool_forwards_snapshots_and_protects_primary(tmp_path: Path, monkeypatch):
    accounts = AccountStore(tmp_path / "server")
    admin = accounts.create_user("admin", ADMIN_PW, "admin")
    alice = accounts.create_user("alice", ALICE_PW, "user")
    binding = LegacyBinding(
        admin.id, tmp_path / "legacy", "a" * 40, 8088, 3081, tmp_path / "prod", (1, 2), (3, 4)
    )
    (binding.project / "app/research_web/ui").mkdir(parents=True)
    monkeypatch.setattr(LegacyBinding, "verify", lambda self: {"revision": self.revision})

    class _FakePrivate:
        def __init__(self):
            self.hibernated: list[str] = []

        def runtime_snapshots(self):
            return {
                alice.id: {
                    "runtime_status": "hibernated",
                    "active_requests": 0,
                    "last_used_at": None,
                    "idle_seconds": None,
                }
            }

        async def hibernate_user(self, user_id: str) -> dict:
            self.hibernated.append(user_id)
            return {"ok": True, "user_id": user_id, "runtime_status": "hibernated"}

        async def close(self):
            return None

    private = _FakePrivate()
    attached = AttachedPool(accounts, private, binding, "b" * 40)
    await attached.start()
    snaps = attached.runtime_snapshots()
    assert snaps[admin.id]["runtime_status"] == "running"
    assert snaps[alice.id]["runtime_status"] == "hibernated"

    with pytest.raises(AccountError, match="^primary_account_protected$") as exc:
        await attached.hibernate_user(admin.id)
    assert exc.value.status == 409

    out = await attached.hibernate_user(alice.id)
    assert out["runtime_status"] == "hibernated"
    assert private.hibernated == [alice.id]


def test_gateway_users_panoramic_console_endpoints(tmp_path: Path):
    now = [1000.0]
    root = tmp_path / "server"
    root.mkdir(mode=0o700)
    accounts = AccountStore(root, clock=lambda: now[0])
    admin = accounts.create_user("admin", ADMIN_PW, "admin", email="admin@example.com")
    alice = accounts.create_user("alice", ALICE_PW, "user", email="alice@example.com")
    bob = accounts.create_user("bobby", BOB_PW, "user")

    # Seed some disk files for alice so storage_bytes > 0.
    alice_dir = root / "users" / alice.id / "research-web"
    alice_dir.mkdir(parents=True, mode=0o700)
    (alice_dir / "note.md").write_bytes(b"x" * 2048)

    pool = _ConsolePool(root, primary_user_id=admin.id, max_instances=10)
    pool.running[alice.id] = {
        "runtime_status": "hibernated",
        "active_requests": 0,
        "last_used_at": 900.0,
        "idle_seconds": 100.0,
    }
    upstream = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200)))
    app = create_gateway(
        store := accounts, pool, origin=ORIGIN, upstream=upstream, mcp_enabled=True
    )

    with TestClient(app, base_url=ORIGIN) as client:
        # Alice logs in and registers an MCP token + online local data bridge.
        _login(client, "alice", ALICE_PW)
        me_alice = client.get("/api/server/me")
        assert me_alice.status_code == 200
        assert me_alice.json()["email"] == "alice@example.com"

        # Touch last_active_at after >60s elapsed on authenticated request.
        now[0] = 1090.0
        assert client.get("/api/server/me").status_code == 200
        assert store.get_user_governance(alice.id)["last_active_at"] == 1090.0

        pat_resp = client.post(
            "/api/server/me/mcp-tokens",
            json={"label": "claude-code"},
            headers={"Origin": ORIGIN},
        )
        assert pat_resp.status_code == 201
        alice_pat = pat_resp.json()["token"]
        assert (
            client.post(
                "/api/server/data-bridge/poll",
                json={
                    "client_id": "alice-mac",
                    "host_platform": "darwin",
                    "mode": "rwb",
                    "sources": ["wind", "akshare"],
                    "wait_seconds": 0,
                },
                headers={"Authorization": f"Bearer {alice_pat}"},
            ).status_code
            == 204
        )

        # Non-admin denied on all admin console routes.
        for method, path, body in (
            ("GET", "/api/server/users", None),
            ("POST", "/api/server/users/batch", {"items": [{"username": "x123"}]}),
            ("POST", f"/api/server/users/{bob.id}/force-logout", None),
            ("POST", f"/api/server/users/{bob.id}/mcp-tokens/revoke-all", None),
            ("DELETE", f"/api/server/users/{bob.id}", None),
        ):
            r = client.request(method, path, json=body, headers={"Origin": ORIGIN})
            assert r.status_code == 403

        # Keep Alice's authenticated request. Admin logs in from a separate cookie jar
        # because a same-browser login retires the previous session.
        alice_me = client.build_request("GET", "/api/server/me")
        assert alice_me.headers["cookie"] == me_alice.request.headers["cookie"]
        client.cookies.clear()
        client.headers.pop("X-RWB-Page-User")
        _login(client, "admin", ADMIN_PW)
        users_resp = client.get("/api/server/users")
        assert users_resp.status_code == 200
        data = users_resp.json()
        assert data["primary_user_id"] == admin.id
        assert data["pool"] == {
            "running_count": 1,
            "hibernated_count": 1,
            "max_instances": 10,
            "bridge_online_count": 1,
        }
        by_name = {item["username"]: item for item in data["items"]}
        alice_row = by_name["alice"]
        assert alice_row["email"] == "alice@example.com"
        assert alice_row["active_sessions"] == 1
        assert alice_row["mcp_tokens_count"] == 1
        assert alice_row["last_active_at"] == 1090.0
        assert alice_row["runtime_status"] == "hibernated"
        assert alice_row["data_bridge"]["online"] is True
        assert alice_row["data_bridge"]["platform"] == "darwin"
        assert alice_row["data_bridge"]["sources_count"] == 2
        assert alice_row["data_bridge"]["sources"] == ["wind", "akshare"]
        assert alice_row["storage_bytes"] >= 2048
        assert alice_row["quota_bytes"] == DEFAULT_USER_QUOTA_BYTES
        assert alice_row["allow_mcp_harness"] is True
        assert alice_row["allow_custom_models"] is True
        assert alice_row["expires_at"] is None

        # PATCH email + enabled compatibility.
        patch_email = client.patch(
            f"/api/server/users/{bob.id}",
            json={"email": "bob.new@example.com"},
            headers={"Origin": ORIGIN},
        )
        assert patch_email.status_code == 200
        assert patch_email.json()["user"]["email"] == "bob.new@example.com"

        dup_email = client.patch(
            f"/api/server/users/{bob.id}",
            json={"email": "alice@example.com"},
            headers={"Origin": ORIGIN},
        )
        assert dup_email.status_code == 409

        # Force logout alice (cannot target self -> 409).
        assert (
            client.post(
                f"/api/server/users/{admin.id}/force-logout",
                headers={"Origin": ORIGIN},
            ).status_code
            == 409
        )
        forced = client.post(
            f"/api/server/users/{alice.id}/force-logout",
            headers={"Origin": ORIGIN},
        )
        assert forced.status_code == 200
        assert forced.json()["revoked_sessions"] == 1
        assert store.active_session_count(alice.id) == 0
        assert client.send(alice_me).status_code == 401

        # Revoke all MCP tokens for alice -> blocks subsequent /mcp/harness calls.
        tok_list = client.get(f"/api/server/users/{alice.id}/mcp-tokens")
        assert tok_list.status_code == 200
        assert len(tok_list.json()["items"]) == 1
        rev_all = client.post(
            f"/api/server/users/{alice.id}/mcp-tokens/revoke-all",
            headers={"Origin": ORIGIN},
        )
        assert rev_all.status_code == 200
        assert rev_all.json()["revoked"] == 1
        assert (
            client.post(
                "/mcp/harness",
                json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
                headers={"Authorization": f"Bearer {alice_pat}"},
            ).status_code
            == 401
        )

        # Batch import via CSV (header + comment + auto-temp-pw + duplicate error).
        batch_csv = client.post(
            "/api/server/users/batch",
            json={
                "csv_text": (
                    "username,email,role,password\n"
                    "# comment line\n"
                    "carol,carol@example.com,user,\n"
                    "dave,dave@example.com,admin,CustomPass123\n"
                    "alice,dup@example.com,user,\n"
                )
            },
            headers={"Origin": ORIGIN},
        )
        assert batch_csv.status_code == 200
        batch_data = batch_csv.json()
        assert len(batch_data["created"]) == 2
        assert batch_data["created"][0]["username"] == "carol"
        assert len(batch_data["created"][0]["temporary_password"]) >= 8
        assert batch_data["created"][1]["temporary_password"] == "CustomPass123"
        assert batch_data["errors"] == [
            {"line": 5, "username": "alice", "error": "username_exists"}
        ]

        # Batch import > 100 rows rejected cleanly.
        too_many = client.post(
            "/api/server/users/batch",
            json={"csv_text": "\n".join(f"user_{i}" for i in range(101))},
            headers={"Origin": ORIGIN},
        )
        assert too_many.status_code == 400

        # Delete user guards self & primary, succeeds for carol.
        assert (
            client.delete(
                f"/api/server/users/{admin.id}",
                headers={"Origin": ORIGIN},
            ).status_code
            == 409
        )
        carol_id = batch_data["created"][0]["id"]
        deleted = client.delete(
            f"/api/server/users/{carol_id}",
            headers={"Origin": ORIGIN},
        )
        assert deleted.status_code == 200
        assert deleted.json() == {"deleted": True, "id": carol_id}
        assert carol_id in pool.stopped
        assert all(u.id != carol_id for u in store.list_users())


def test_dev_preview_m1_users_console_parity(tmp_path: Path):
    from fastapi import FastAPI

    from scripts.dev_preview import DevPreviewMiddleware

    inner = FastAPI()

    @inner.get("/api/research/ping")
    async def ping():
        return {"ok": True}

    mw = DevPreviewMiddleware(
        inner,
        web_port=18088,
        runtime_port=13081,
        dev_home=tmp_path / "dev_home",
    )

    with TestClient(mw, base_url="http://127.0.0.1:18088") as client:
        # /api/server/me includes email for admin.
        me = client.get("/api/server/me")
        assert me.status_code == 200
        assert me.json()["email"] == "admin@example.com"

        # Non-admin user ("test") gets 403 on admin user console endpoints.
        client.cookies.set("rwb_dev_user", "dev-user")
        assert client.get("/api/server/users").status_code == 403
        assert client.post("/api/server/users/batch", json={"items": []}).status_code == 403

        # Switch back to admin.
        client.cookies.set("rwb_dev_user", "dev-admin")
        users = client.get("/api/server/users")
        assert users.status_code == 200
        payload = users.json()
        assert payload["primary_user_id"] == "dev-admin"
        assert payload["pool"]["max_instances"] == 10
        assert {u["username"] for u in payload["items"]} == {"admin", "test"}

        # Edit email + force-logout + batch create + revoke-all tokens + delete.
        patched = client.patch(
            "/api/server/users/dev-user",
            json={"email": "test.updated@example.com"},
        )
        assert patched.status_code == 200
        assert patched.json()["user"]["email"] == "test.updated@example.com"

        tok = client.post("/api/server/users/dev-user/mcp-tokens", json={"label": "cursor"})
        assert tok.status_code == 201
        listed = client.get("/api/server/users/dev-user/mcp-tokens")
        assert listed.status_code == 200
        assert len(listed.json()["items"]) == 1

        revoked = client.post("/api/server/users/dev-user/mcp-tokens/revoke-all")
        assert revoked.status_code == 200
        assert revoked.json()["revoked"] == 1

        forced = client.post("/api/server/users/dev-user/force-logout")
        assert forced.status_code == 200
        assert forced.json()["revoked_sessions"] == 1

        batch = client.post(
            "/api/server/users/batch",
            json={"csv_text": "batchone,batchone@example.com,user,\n"},
        )
        assert batch.status_code == 200
        assert len(batch.json()["created"]) == 1
        created_id = batch.json()["created"][0]["id"]

        assert client.delete("/api/server/users/dev-admin").status_code == 409
        assert client.delete(f"/api/server/users/{created_id}").status_code == 200


class TestSystemBusiness(SystemBusinessCases):
    """Scope operational status to the authorized admin view."""
