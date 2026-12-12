"""Tests for R2-D5 must_change_password lifecycle and gateway enforcement."""

from __future__ import annotations

from pathlib import Path

import httpx
from fastapi.testclient import TestClient

from app.research_web.multiuser.accounts import AccountStore
from app.research_web.multiuser.gateway import create_gateway


class _DummyBackend:
    url = "http://127.0.0.1:9999"
    key = "dummy-key"


class _DummyPool:
    primary_user_id: str | None = None

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def health(self) -> dict[str, object]:
        return {"status": "ready"}

    async def backend_for(self, user_id: str) -> _DummyBackend:
        return _DummyBackend()


def _origin_headers() -> dict[str, str]:
    return {"Origin": "http://127.0.0.1:8088"}


def test_must_change_password_enforced_and_cleared_on_password_change(tmp_path: Path):
    accounts = AccountStore(tmp_path)
    admin_u = accounts.create_user("admin", "AdminPass123!", role="admin")
    assert accounts.get_user_governance(admin_u.id)["must_change_password"] is False

    transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"ok": True}))
    app = create_gateway(
        accounts,
        _DummyPool(),
        origin="http://127.0.0.1:8088",
        upstream=httpx.AsyncClient(transport=transport),
        mcp_enabled=False,
    )

    with TestClient(app, base_url="http://127.0.0.1:8088") as client:
        # Admin creates alice with must_change_password=True
        assert (
            client.post(
                "/api/server/login",
                json={"username": "admin", "password": "AdminPass123!"},
                headers=_origin_headers(),
            ).status_code
            == 200
        )
        r_create = client.post(
            "/api/server/users",
            json={
                "username": "alice",
                "password": "InitPass123!",
                "role": "user",
                "must_change_password": True,
            },
            headers=_origin_headers(),
        )
        assert r_create.status_code == 201
        alice_id = r_create.json()["user"]["id"]

        # Verify listed in /api/server/users
        users_resp = client.get("/api/server/users").json()["items"]
        alice_row = next(u for u in users_resp if u["id"] == alice_id)
        assert alice_row["must_change_password"] is True

        # Switch to alice
        client.post("/api/server/logout", headers=_origin_headers())
        assert (
            client.post(
                "/api/server/login",
                json={"username": "alice", "password": "InitPass123!"},
                headers=_origin_headers(),
            ).status_code
            == 200
        )

        # /api/server/me reports must_change_password=True
        me_resp = client.get("/api/server/me")
        assert me_resp.status_code == 200
        assert me_resp.json()["must_change_password"] is True

        # Workspace proxy /api/research/* is blocked with 403 password_change_required
        blocked = client.get("/api/research/overview")
        assert blocked.status_code == 403
        assert blocked.json()["error"]["code"] == "password_change_required"

        # Alice changes her password -> flag auto-clears and workspace unlocks
        r_change = client.post(
            "/api/server/me/password",
            json={"current_password": "InitPass123!", "new_password": "NewStrongPass456!"},
            headers=_origin_headers(),
        )
        assert r_change.status_code == 200
        assert client.get("/api/server/me").json()["must_change_password"] is False
        assert client.get("/api/research/overview").status_code == 200

        # Admin resets alice's password with must_change_password=True -> re-triggers requirement
        client.post("/api/server/logout", headers=_origin_headers())
        client.post(
            "/api/server/login",
            json={"username": "admin", "password": "AdminPass123!"},
            headers=_origin_headers(),
        )
        r_reset = client.post(
            f"/api/server/users/{alice_id}/password",
            json={"password": "ResetPass789!", "must_change_password": True},
            headers=_origin_headers(),
        )
        assert r_reset.status_code == 200
        assert accounts.get_user_governance(alice_id)["must_change_password"] is True
