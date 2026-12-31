"""Unit & gateway tests for R2-D4 team shared read-only reports."""

from __future__ import annotations

import base64
from pathlib import Path
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi.testclient import TestClient

from app.research_web.multiuser.accounts import AccountStore
from app.research_web.multiuser.gateway import create_gateway
from app.research_web.shared_reports import SharedReportsError, SharedReportsStore


class _DummyPool:
    primary_user_id: str | None = None

    async def start(self) -> None:
        return None

    async def close(self) -> None:
        return None

    async def health(self) -> dict[str, object]:
        return {"status": "ready"}


def _csrf_headers(client: TestClient) -> dict[str, str]:
    return {"Origin": "http://127.0.0.1:8088"}


def test_shared_reports_store_crud_permissions_and_group_filter(tmp_path: Path):
    store = SharedReportsStore(tmp_path)
    md = store.publish_report(
        title="贵州茅台深度点评",
        summary="批价企稳，现金流稳健",
        symbols=["600519.sh", "000858.SZ"],
        kind="markdown",
        filename="maotai.md",
        content_text="# 贵州茅台\n核心结论。",
        target_groups=["大消费"],
        author_id="u-alice",
        author_username="alice",
    )
    assert md["id"].startswith("trep_")
    assert md["symbols"] == ["600519.SH", "000858.SZ"]
    assert md["target_groups"] == ["大消费"]

    pdf_bytes = b"%PDF-1.4\n1 0 obj\n<<>>\nendobj\n%%EOF\n"
    pdf = store.publish_report(
        title="全市场周报",
        kind="pdf",
        filename="weekly.pdf",
        content_base64=base64.b64encode(pdf_bytes).decode("ascii"),
        author_id="u-bob",
        author_username="bob",
    )
    assert pdf["kind"] == "pdf"
    assert pdf["size"] == len(pdf_bytes)

    # Invalid PDF header rejected
    with pytest.raises(SharedReportsError) as exc_info:
        store.publish_report(
            title="伪造 PDF",
            kind="pdf",
            content_bytes=b"NOT_A_PDF",
            author_id="u-bob",
            author_username="bob",
        )
    assert exc_info.value.status == 422

    # Group visibility: 大科技 only sees unrestricted PDF
    tech_list = store.list_reports(user_group="大科技", is_admin=False)
    assert [it["id"] for it in tech_list] == [pdf["id"]]

    # 大消费 sees both
    consumer_list = store.list_reports(user_group="大消费", is_admin=False)
    assert len(consumer_list) == 2

    # Search by symbol & author
    by_sym = store.list_reports(is_admin=True, symbol="600519.SH")
    assert [it["id"] for it in by_sym] == [md["id"]]
    by_q = store.list_reports(is_admin=True, query="alice")
    assert [it["id"] for it in by_q] == [md["id"]]

    # Non-author non-admin cannot delete
    with pytest.raises(SharedReportsError) as del_err:
        store.delete_report(md["id"], actor_id="u-bob", is_admin=False)
    assert del_err.value.status == 403

    # Author can withdraw own report
    store.delete_report(md["id"], actor_id="u-alice", is_admin=False)
    assert [it["id"] for it in store.list_reports(is_admin=True)] == [pdf["id"]]

    # Admin can withdraw any report
    store.delete_report(pdf["id"], actor_id="u-admin", is_admin=True)
    assert store.list_reports(is_admin=True) == []


def test_gateway_team_reports_endpoints_and_local_publish(tmp_path: Path):
    accounts = AccountStore(tmp_path)
    admin_u = accounts.create_user("admin", "AdminPass123!", role="admin")
    alice = accounts.create_user("alice", "AlicePass123!", role="user")
    bob = accounts.create_user("bob", "BobPass123!", role="user")
    accounts.update_user_governance(alice.id, user_group="大消费")
    accounts.update_user_governance(bob.id, user_group="大科技")

    transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"ok": True}))
    app = create_gateway(
        accounts,
        _DummyPool(),
        origin="http://127.0.0.1:8088",
        upstream=httpx.AsyncClient(transport=transport),
        mcp_enabled=False,
    )
    app.state.data_bridge.call_reports_task = AsyncMock(
        return_value={
            "kind": "markdown",
            "name": "Q3点评.md",
            "rel_path": "2026/Q3点评.md",
            "content": "# Q3 业绩超预期\n- 营收同比增长 18%",
        }
    )

    with TestClient(app, base_url="http://127.0.0.1:8088") as client:
        # Unauthenticated blocked
        assert client.get("/api/server/team-reports").status_code == 401

        # Alice logs in and publishes a local report via local_rel_path
        r_login = client.post(
            "/api/server/login",
            json={"username": "alice", "password": "AlicePass123!"},
            headers=_csrf_headers(client),
        )
        assert r_login.status_code == 200

        r_pub = client.post(
            "/api/server/team-reports",
            json={
                "title": "Q3 业绩点评",
                "symbols": ["600519.SH"],
                "target_groups": ["大消费"],
                "local_rel_path": "2026/Q3点评.md",
            },
            headers=_csrf_headers(client),
        )
        assert r_pub.status_code == 201
        rep_id = r_pub.json()["item"]["id"]

        # Read detail & raw download
        r_get = client.get(f"/api/server/team-reports/{rep_id}")
        assert r_get.status_code == 200
        assert "营收同比增长 18%" in r_get.json()["content"]

        r_raw = client.get(f"/api/server/team-reports/{rep_id}?raw=1&download=1")
        assert r_raw.status_code == 200
        assert "attachment;" in r_raw.headers["content-disposition"]
        assert r_raw.headers["x-content-type-options"] == "nosniff"

        # Switch to Bob (大科技): cannot see 大消费-only report, cannot delete it
        client.post("/api/server/logout", headers=_csrf_headers(client))
        client.post(
            "/api/server/login",
            json={"username": "bob", "password": "BobPass123!"},
            headers=_csrf_headers(client),
        )
        assert client.get("/api/server/team-reports").json()["items"] == []
        assert client.get(f"/api/server/team-reports/{rep_id}").status_code == 404
        assert (
            client.delete(
                f"/api/server/team-reports/{rep_id}", headers=_csrf_headers(client)
            ).status_code
            == 403
        )

        # Admin can see all groups and withdraw
        client.post("/api/server/logout", headers=_csrf_headers(client))
        client.post(
            "/api/server/login",
            json={"username": admin_u.username, "password": "AdminPass123!"},
            headers=_csrf_headers(client),
        )
        assert len(client.get("/api/server/team-reports").json()["items"]) == 1
        r_del = client.delete(f"/api/server/team-reports/{rep_id}", headers=_csrf_headers(client))
        assert r_del.status_code == 200
        assert client.get("/api/server/team-reports").json()["items"] == []


def test_shared_reports_cross_tenant_idor_request_id_and_magic_bytes(tmp_path: Path):
    from app.research_web.multiuser.collaboration_policy import (
        UploadValidationError,
        validate_upload_magic_bytes,
    )

    accounts = AccountStore(tmp_path)
    alice = accounts.create_user("alice", "AlicePass123!", role="user")
    bob = accounts.create_user("bob", "BobPass123!", role="user")
    accounts.update_user_governance(alice.id, user_group="团队甲")
    accounts.update_user_governance(bob.id, user_group="团队乙")

    transport = httpx.MockTransport(lambda req: httpx.Response(200, json={"ok": True}))
    app = create_gateway(
        accounts,
        _DummyPool(),
        origin="http://127.0.0.1:8088",
        upstream=httpx.AsyncClient(transport=transport),
        mcp_enabled=False,
    )
    pdf_bytes = b"%PDF-1.5\n%valid\n%%EOF\n"
    assert validate_upload_magic_bytes("alpha.pdf", pdf_bytes).ok is True
    with pytest.raises(UploadValidationError):
        validate_upload_magic_bytes("alpha.pdf", b"#!/bin/sh\nrm -rf /")

    with TestClient(app, base_url="http://127.0.0.1:8088") as client:
        client.post(
            "/api/server/login",
            json={"username": "alice", "password": "AlicePass123!"},
            headers=_csrf_headers(client),
        )
        pub = client.post(
            "/api/server/team-reports",
            json={
                "title": "甲组内部纪要",
                "kind": "pdf",
                "filename": "alpha.pdf",
                "content_base64": base64.b64encode(pdf_bytes).decode("ascii"),
                "target_groups": ["团队甲"],
            },
            headers={**_csrf_headers(client), "X-Request-Id": "rep-trace-77"},
        )
        assert pub.status_code == 201
        assert pub.headers["X-Request-Id"] == "rep-trace-77"
        rep_id = pub.json()["item"]["id"]

        client.post("/api/server/logout", headers=_csrf_headers(client))
        client.post(
            "/api/server/login",
            json={"username": "bob", "password": "BobPass123!"},
            headers=_csrf_headers(client),
        )
        # Cross-tenant IDOR: Bob cannot view, download raw, or delete Team A's report
        r_view = client.get(
            f"/api/server/team-reports/{rep_id}", headers={"X-Request-Id": "rep-idor-88"}
        )
        assert r_view.status_code == 404
        assert r_view.headers["X-Request-Id"] == "rep-idor-88"
        assert client.get(f"/api/server/team-reports/{rep_id}?raw=1&download=1").status_code == 404
        assert (
            client.delete(
                f"/api/server/team-reports/{rep_id}", headers=_csrf_headers(client)
            ).status_code
            == 403
        )
