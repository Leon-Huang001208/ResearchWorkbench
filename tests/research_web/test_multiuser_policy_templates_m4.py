"""Milestone M4 tests: fine-grained governance policies, account expiry, and team shared templates."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web import tenant_policy
from app.research_web.multiuser.accounts import (
    DEFAULT_USER_QUOTA_BYTES,
    AccountError,
    AccountStore,
)
from app.research_web.multiuser.gateway import create_gateway
from app.research_web.multiuser.runtime import Backend
from app.research_web.shared_templates import SharedTemplatesError, SharedTemplatesStore

ORIGIN = "http://localhost"
ADMIN_PW = "AdminPass1234!"
ALICE_PW = "AlicePass1234!"
BOB_PW = "BobPass1234!"


class _FakeClock:
    def __init__(self, start: float = 10000.0) -> None:
        self.value = start

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


class _FakePool:
    def __init__(self, running: dict[str, Backend], *, primary_user_id: str | None = None):
        self.running = running
        self.primary_user_id = primary_user_id
        self.service_only = False

    async def backend_for(self, user_id: str) -> Backend:
        return self.running[user_id]

    async def backend_for_readonly(self, user_id: str) -> Backend:
        return self.running[user_id]

    async def stop(self, user_id: str) -> None:
        return None

    async def close(self) -> None:
        return None


def _login(client: TestClient, username: str, password: str) -> str:
    resp = client.post(
        "/api/server/login",
        json={"username": username, "password": password},
        headers={"Origin": ORIGIN},
    )
    assert resp.status_code == 200, resp.text
    uid = resp.json()["user"]["id"]
    client.headers["X-RWB-Page-User"] = uid
    return uid


def test_account_store_governance_unset_and_expiry_enforcement(tmp_path: Path):
    clock = _FakeClock(start=5000.0)
    store = AccountStore(tmp_path / "accounts", clock=clock)
    alice = store.create_user("alice", ALICE_PW, "user", email="alice@example.com")

    # Initial governance defaults.
    gov0 = store.get_user_governance(alice.id)
    assert gov0["quota_bytes"] == DEFAULT_USER_QUOTA_BYTES
    assert gov0["allow_mcp_harness"] is True
    assert gov0["allow_custom_models"] is True
    assert gov0["expires_at"] is None

    # Update subset with _UNSET preserving others.
    gov1 = store.update_user_governance(
        alice.id,
        quota_bytes=200 * 1024 * 1024,
        allow_mcp_harness=False,
        expires_at=5100.0,
    )
    assert gov1["quota_bytes"] == 200 * 1024 * 1024
    assert gov1["allow_mcp_harness"] is False
    assert gov1["allow_custom_models"] is True
    assert gov1["expires_at"] == 5100.0

    # Partial update preserves expires_at & quota_bytes.
    gov2 = store.update_user_governance(alice.id, allow_custom_models=False)
    assert gov2["quota_bytes"] == 200 * 1024 * 1024
    assert gov2["allow_mcp_harness"] is False
    assert gov2["allow_custom_models"] is False
    assert gov2["expires_at"] == 5100.0

    # Before expiry: login & authenticate succeed.
    token, acc = store.login("alice", ALICE_PW)
    assert acc.id == alice.id
    assert store.authenticate(token) == alice

    # At expiry (now >= expires_at): wrong password still gives 401; valid credentials/session give 403 account_expired.
    clock.advance(100.0)
    with pytest.raises(AccountError, match="^invalid_credentials$") as bad_exc:
        store.login("alice", "WrongPass123!")
    assert bad_exc.value.status == 401

    with pytest.raises(AccountError, match="^account_expired$") as login_exc:
        store.login("alice", ALICE_PW)
    assert login_exc.value.status == 403
    assert "过期" in login_exc.value.message

    with pytest.raises(AccountError, match="^account_expired$") as auth_exc:
        store.authenticate(token)
    assert auth_exc.value.status == 403

    # Explicit None clears expires_at and resets quota_bytes to default.
    gov3 = store.update_user_governance(alice.id, quota_bytes=None, expires_at=None)
    assert gov3["quota_bytes"] == DEFAULT_USER_QUOTA_BYTES
    assert gov3["expires_at"] is None
    assert store.authenticate(token) == alice
    assert store.login("alice", ALICE_PW)[1].id == alice.id

    # Validation checks.
    with pytest.raises(AccountError, match="^invalid_quota$"):
        store.update_user_governance(alice.id, quota_bytes=-1)
    with pytest.raises(AccountError, match="^invalid_expires_at$"):
        store.update_user_governance(alice.id, expires_at=-5.0)
    with pytest.raises(AccountError, match="^account_not_found$"):
        store.update_user_governance("0" * 36, allow_mcp_harness=True)


@pytest.mark.asyncio
async def test_tenant_policy_x_rwb_allow_custom_models_header(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    key_file = tmp_path / "gw.key"
    key_file.write_text("k" * 40, encoding="ascii")
    key_file.chmod(0o600)
    monkeypatch.setenv("RWB_TENANT_GATEWAY_KEY_FILE", str(key_file))

    def make_req(
        path: str,
        method: str,
        body: bytes,
        *,
        allow_custom_header: str | None = None,
    ):
        raw_headers = [(tenant_policy.GATEWAY_HEADER.lower().encode("ascii"), b"k" * 40)]
        if allow_custom_header is not None:
            raw_headers.append(
                (
                    tenant_policy.ALLOW_CUSTOM_MODELS_HEADER.lower().encode("ascii"),
                    allow_custom_header.encode("ascii"),
                )
            )
        sent = False

        async def receive():
            nonlocal sent
            if sent:
                return {"type": "http.request", "body": b"", "more_body": False}
            sent = True
            return {"type": "http.request", "body": body, "more_body": False}

        from starlette.requests import Request

        return Request(
            {
                "type": "http",
                "method": method,
                "path": path,
                "headers": raw_headers,
                "query_string": b"",
            },
            receive,
        )

    custom_payload = json.dumps(
        {
            "provider": "openai-compatible",
            "model": "gpt-test",
            "base_url": "https://api.example.com/v1",
        }
    ).encode("utf-8")
    official_payload = json.dumps(
        {"provider": "deepseek-official", "model": "deepseek-chat"}
    ).encode("utf-8")

    # Header "1" or absent allows custom models.
    assert (
        await tenant_policy.check_request(
            make_req("/api/research/runtime/model", "PUT", custom_payload)
        )
        is None
    )
    assert (
        await tenant_policy.check_request(
            make_req(
                "/api/research/model-profiles", "POST", custom_payload, allow_custom_header="1"
            )
        )
        is None
    )

    # Header "0" enforces restriction on PUT /runtime/model and POST/PUT /model-profiles, allowing /activate & official.
    r1 = await tenant_policy.check_request(
        make_req("/api/research/runtime/model", "PUT", custom_payload, allow_custom_header="0")
    )
    assert r1 is not None and r1.status_code == 403
    r2 = await tenant_policy.check_request(
        make_req("/api/research/model-profiles", "POST", custom_payload, allow_custom_header="0")
    )
    assert r2 is not None and r2.status_code == 403
    r3 = await tenant_policy.check_request(
        make_req(
            "/api/research/model-profiles/prof-1", "PUT", custom_payload, allow_custom_header="0"
        )
    )
    assert r3 is not None and r3.status_code == 403

    assert (
        await tenant_policy.check_request(
            make_req(
                "/api/research/runtime/model", "PUT", official_payload, allow_custom_header="0"
            )
        )
        is None
    )
    assert (
        await tenant_policy.check_request(
            make_req(
                "/api/research/model-profiles/prof-1/activate",
                "POST",
                b"{}",
                allow_custom_header="0",
            )
        )
        is None
    )


def test_shared_templates_store_thread_safety_and_validation(tmp_path: Path):
    clock = _FakeClock(start=2000.0)
    store = SharedTemplatesStore(tmp_path / "shared", clock=clock)
    assert store.list_templates() == []

    # Invalid inputs fail cleanly.
    with pytest.raises(SharedTemplatesError, match="^invalid_template_kind$"):
        store.list_templates(kind="other")
    with pytest.raises(SharedTemplatesError, match="^invalid_template_kind$"):
        store.create_template(kind="bad", title="T", content="C", published_by="admin")
    with pytest.raises(SharedTemplatesError, match="^invalid_request$"):
        store.create_template(kind="skill", title="   ", content="C", published_by="admin")
    with pytest.raises(SharedTemplatesError, match="^invalid_request$"):
        store.create_template(kind="skill", title="T", content="   ", published_by="admin")

    # Concurrent creates remain consistent and atomic.
    def _publish(idx: int) -> str:
        item = store.create_template(
            kind="skill" if idx % 2 == 0 else "report_template",
            title=f"Template {idx}",
            summary=f"Summary {idx}",
            category="宏观" if idx % 2 == 0 else "行业",
            content=f"# Content {idx}",
            published_by="admin",
        )
        return item["id"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        created_ids = list(pool.map(_publish, range(10)))

    assert len(created_ids) == 10
    assert len(store.list_templates()) == 10
    assert len(store.list_templates(kind="skill")) == 5
    assert len(store.list_templates(kind="report_template")) == 5

    target_id = created_ids[0]
    assert store.delete_template(target_id) is True
    assert len(store.list_templates()) == 9
    with pytest.raises(SharedTemplatesError, match="^template_not_found$"):
        store.delete_template(target_id)

    # Symlink safety check.
    store.path.unlink()
    store.path.symlink_to(tmp_path / "outside.json")
    with pytest.raises(SharedTemplatesError, match="^shared_templates_unsafe$"):
        store.list_templates()


def test_gateway_m4_governance_mcp_toggle_custom_models_and_shared_templates(
    tmp_path: Path, monkeypatch
):
    clock = _FakeClock(start=20000.0)
    root = tmp_path / "server"
    root.mkdir(mode=0o700)
    accounts = AccountStore(root, clock=clock)
    admin = accounts.create_user("admin", ADMIN_PW, "admin", email="admin@example.com")
    other_admin = accounts.create_user("admin2", ADMIN_PW, "admin", email="admin2@example.com")
    alice = accounts.create_user("alice", ALICE_PW, "user", email="alice@example.com")
    bob = accounts.create_user("bob", BOB_PW, "user", email="bob@example.com")

    key_file = tmp_path / "gw.key"
    key_file.write_text("k" * 40, encoding="ascii")
    key_file.chmod(0o600)
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_GATEWAY_KEY_FILE", str(key_file))

    running = {
        admin.id: Backend("http://primary.local", "k" * 40),
        other_admin.id: Backend("http://admin2.local", "k" * 40),
        alice.id: Backend("http://alice.local", "k" * 40),
        bob.id: Backend("http://bob.local", "k" * 40),
    }
    pool = _FakePool(running, primary_user_id=admin.id)

    forwarded: list[httpx.Request] = []

    async def upstream(request: httpx.Request) -> httpx.Response:
        forwarded.append(request)
        starlette_req = SimpleNamespace(
            url=SimpleNamespace(path=request.url.path),
            method=request.method,
            headers=request.headers,
            app=SimpleNamespace(state=SimpleNamespace()),
            json=lambda: _async_json(request.content),
        )
        denied = await tenant_policy.check_request(starlette_req)
        if denied is not None:
            return httpx.Response(denied.status_code, content=denied.body)
        return httpx.Response(200, json={"ok": True, "path": request.url.path})

    async def _async_json(raw: bytes):
        return json.loads(raw.decode("utf-8"))

    client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    app = create_gateway(accounts, pool, origin=ORIGIN, upstream=client, mcp_enabled=True)

    with TestClient(app, base_url=ORIGIN) as browser:
        # 1. Primary admin governance guards.
        _login(browser, "admin", ADMIN_PW)
        assert (
            browser.patch(
                f"/api/server/users/{admin.id}/governance",
                json={"allow_mcp_harness": False},
                headers={"Origin": ORIGIN},
            ).status_code
            == 400
        )
        assert (
            browser.patch(
                f"/api/server/users/{admin.id}/governance",
                json={"expires_at": clock() + 3600},
                headers={"Origin": ORIGIN},
            ).status_code
            == 400
        )

        # 2. Admin restricts alice: allow_mcp_harness=False, allow_custom_models=False, quota_mb=250.
        gov_resp = browser.patch(
            f"/api/server/users/{alice.id}/governance",
            json={
                "quota_mb": 250,
                "allow_mcp_harness": False,
                "allow_custom_models": False,
            },
            headers={"Origin": ORIGIN},
        )
        assert gov_resp.status_code == 200
        gov_data = gov_resp.json()
        assert gov_data["allow_mcp_harness"] is False
        assert gov_data["allow_custom_models"] is False
        assert gov_data["quota_bytes"] == 250 * 1024 * 1024

        # 3. Admin publishes shared templates (including >16 KiB content), non-admin cannot publish/delete.
        large_content = "# 行业研报模板\n" + ("核心跟踪指标与财务对比。\n" * 1200)
        assert len(large_content.encode("utf-8")) > 16384
        tpl_skill = browser.post(
            "/api/server/shared-templates",
            json={
                "kind": "skill",
                "title": "A股季报核查技能",
                "summary": "财报科目核查清单",
                "category": "财务分析",
                "content": "# 财报核查\n- 检查毛利率和现金流",
            },
            headers={"Origin": ORIGIN},
        )
        assert tpl_skill.status_code == 201
        skill_id = tpl_skill.json()["item"]["id"]

        tpl_report = browser.post(
            "/api/server/shared-templates",
            json={
                "kind": "report_template",
                "title": "宏观月度观察模板",
                "summary": "月度经济与流动性跟踪",
                "category": "宏观研究",
                "content": large_content,
            },
            headers={"Origin": ORIGIN},
        )
        assert tpl_report.status_code == 201
        report_id = tpl_report.json()["item"]["id"]

        # 4. Alice checks /me, /me/mcp-tokens (DataBridge PAT still allowed!), and /mcp/harness (403).
        _login(browser, "alice", ALICE_PW)
        me_alice = browser.get("/api/server/me").json()
        assert me_alice["permissions"] == {
            "allow_mcp_harness": False,
            "allow_custom_models": False,
            "expires_at": None,
        }

        tok_list = browser.get("/api/server/me/mcp-tokens")
        assert tok_list.status_code == 200
        assert tok_list.json()["allowed"] is False

        # MUST NOT block PAT creation because DataBridge uses the same PAT store!
        created_pat = browser.post(
            "/api/server/me/mcp-tokens",
            json={"label": "databridge-and-harness"},
            headers={"Origin": ORIGIN},
        )
        assert created_pat.status_code == 201
        raw_pat = created_pat.json()["token"]

        # DataBridge poll with the PAT succeeds (204), while /mcp/harness is blocked (403).
        poll_resp = browser.post(
            "/api/server/data-bridge/poll",
            json={"client_id": "alice-mac", "sources": ["akshare"], "wait_seconds": 0},
            headers={"Authorization": f"Bearer {raw_pat}"},
        )
        assert poll_resp.status_code == 204

        harness_post = browser.post(
            "/mcp/harness",
            json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
            headers={"Authorization": f"Bearer {raw_pat}"},
        )
        assert harness_post.status_code == 403
        assert harness_post.json()["error"]["code"] == "mcp_harness_disabled"

        harness_get = browser.get(
            "/mcp/harness",
            headers={"Authorization": f"Bearer {raw_pat}"},
        )
        assert harness_get.status_code == 403
        assert harness_get.json()["error"]["code"] == "mcp_harness_disabled"

        # 5. Custom model toggle: gateway injects X-RWB-Allow-Custom-Models=0 even if browser spoofs 1.
        blocked_model = browser.post(
            "/api/research/model-profiles",
            json={
                "name": "Custom",
                "provider": "openai-compatible",
                "model": "gpt-test",
                "base_url": "https://api.example.com/v1",
            },
            headers={"Origin": ORIGIN, "X-RWB-Allow-Custom-Models": "1"},
        )
        assert blocked_model.status_code == 403
        assert forwarded[-1].headers["x-rwb-allow-custom-models"] == "0"

        # Official model and /activate remain allowed.
        ok_official = browser.put(
            "/api/research/runtime/model",
            json={"provider": "deepseek-official", "model": "deepseek-chat"},
            headers={"Origin": ORIGIN},
        )
        assert ok_official.status_code == 200
        ok_activate = browser.post(
            "/api/research/model-profiles/prof-1/activate",
            json={},
            headers={"Origin": ORIGIN},
        )
        assert ok_activate.status_code == 200

        # 6. Shared templates are readable by all authenticated users, writable only by admin.
        all_tpl = browser.get("/api/server/shared-templates")
        assert all_tpl.status_code == 200
        assert len(all_tpl.json()["items"]) == 2
        only_skills = browser.get("/api/server/shared-templates?kind=skill")
        assert only_skills.status_code == 200
        assert [item["id"] for item in only_skills.json()["items"]] == [skill_id]
        only_reports = browser.get("/api/server/shared-templates?kind=report_template")
        assert [item["id"] for item in only_reports.json()["items"]] == [report_id]
        assert browser.get("/api/server/shared-templates?kind=unknown").status_code == 422

        assert (
            browser.post(
                "/api/server/shared-templates",
                json={"kind": "skill", "title": "X", "content": "Y"},
                headers={"Origin": ORIGIN},
            ).status_code
            == 403
        )
        assert (
            browser.delete(
                f"/api/server/shared-templates/{skill_id}",
                headers={"Origin": ORIGIN},
            ).status_code
            == 403
        )
        # /api/research/report-workflows remains strictly primary-admin-only!
        assert browser.get("/api/research/report-workflows").status_code == 403

        # 7. Bob sees identical shared templates and has allow_custom_models=True (header=1).
        _login(browser, "bob", BOB_PW)
        assert len(browser.get("/api/server/shared-templates").json()["items"]) == 2
        ok_custom_bob = browser.post(
            "/api/research/model-profiles",
            json={
                "name": "BobCustom",
                "provider": "openai-compatible",
                "model": "gpt-test",
                "base_url": "https://api.example.com/v1",
            },
            headers={"Origin": ORIGIN, "X-RWB-Allow-Custom-Models": "0"},
        )
        assert ok_custom_bob.status_code == 200
        assert forwarded[-1].headers["x-rwb-allow-custom-models"] == "1"

        # Non-primary admin still gets 403 on /api/research/report-workflows, can manage shared templates.
        _login(browser, "admin2", ADMIN_PW)
        assert browser.get("/api/research/report-workflows").status_code == 403
        assert (
            browser.delete(
                f"/api/server/shared-templates/{skill_id}",
                headers={"Origin": ORIGIN},
            ).status_code
            == 200
        )

        # 8. Account expiry through gateway: admin sets expiry on alice, clock advances -> 403 everywhere.
        _login(browser, "admin", ADMIN_PW)
        assert (
            browser.patch(
                f"/api/server/users/{alice.id}/governance",
                json={"allow_mcp_harness": True, "expires_at": clock() + 10.0},
                headers={"Origin": ORIGIN},
            ).status_code
            == 200
        )

        _login(browser, "alice", ALICE_PW)
        assert (
            browser.post(
                "/mcp/harness",
                json={"jsonrpc": "2.0", "id": 2, "method": "ping"},
                headers={"Authorization": f"Bearer {raw_pat}"},
            ).status_code
            == 200
        )

        clock.advance(20.0)
        expired_me = browser.get("/api/server/me")
        assert expired_me.status_code == 403
        assert expired_me.json()["error"]["code"] == "account_expired"
        expired_harness = browser.post(
            "/mcp/harness",
            json={"jsonrpc": "2.0", "id": 3, "method": "ping"},
            headers={"Authorization": f"Bearer {raw_pat}"},
        )
        assert expired_harness.status_code == 403
        assert expired_harness.json()["error"]["code"] == "account_expired"
        for bridge_call in (
            lambda: browser.post(
                "/api/server/data-bridge/poll",
                json={"client_id": "alice-mac", "sources": ["akshare"], "wait_seconds": 0},
                headers={"Authorization": f"Bearer {raw_pat}"},
            ),
            lambda: browser.get(
                "/api/server/data-bridge/status",
                headers={"Authorization": f"Bearer {raw_pat}"},
            ),
            lambda: browser.post(
                "/api/server/data-bridge/result",
                json={"client_id": "alice-mac", "job_id": "job-12345678", "ok": True, "result": {}},
                headers={"Authorization": f"Bearer {raw_pat}"},
            ),
            lambda: browser.post(
                "/api/server/data-bridge/disconnect",
                json={"client_id": "alice-mac"},
                headers={"Authorization": f"Bearer {raw_pat}"},
            ),
            lambda: browser.get(
                "/api/server/data-bridge/client-bundle",
                headers={"Authorization": f"Bearer {raw_pat}"},
            ),
        ):
            expired_bridge = bridge_call()
            assert expired_bridge.status_code == 403
            assert expired_bridge.json()["error"]["code"] == "account_expired"
        expired_login = browser.post(
            "/api/server/login",
            json={"username": "alice", "password": ALICE_PW},
            headers={"Origin": ORIGIN},
        )
        assert expired_login.status_code == 403
        assert expired_login.json()["error"]["code"] == "account_expired"

        # Admin clears expiry -> alice recovers immediately (including DataBridge poll).
        _login(browser, "admin", ADMIN_PW)
        assert (
            browser.patch(
                f"/api/server/users/{alice.id}/governance",
                json={"expires_at": None},
                headers={"Origin": ORIGIN},
            ).status_code
            == 200
        )
        _login(browser, "alice", ALICE_PW)
        assert browser.get("/api/server/me").json()["permissions"]["expires_at"] is None
        recovered_poll = browser.post(
            "/api/server/data-bridge/poll",
            json={
                "client_id": "alice-mac",
                "sources": ["akshare"],
                "wait_seconds": 0,
                "reports_mounted": True,
                "reports_root_name": "alice-reports",
            },
            headers={"Authorization": f"Bearer {raw_pat}"},
        )
        assert recovered_poll.status_code == 204
        assert browser.get("/api/server/data-bridge/status").json()["connected"] is True

        # Deleting a user disconnects active data_bridge & invalidates quota_tracker cache.
        _login(browser, "admin", ADMIN_PW)
        del_resp = browser.delete(
            f"/api/server/users/{alice.id}",
            headers={"Origin": ORIGIN},
        )
        assert del_resp.status_code == 200
        import asyncio

        bridge_after = asyncio.run(app.state.data_bridge.status(alice.id))
        assert bridge_after["connected"] is False
        assert bridge_after["reports_mounted"] is False
        assert alice.id not in app.state.quota_tracker._cache


def test_dev_preview_m4_policy_and_shared_templates_parity(tmp_path: Path):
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
        # 1. Seeded templates (1 skill + 1 report_template), permissions in /me & dev-session.mjs.
        me_admin = client.get("/api/server/me").json()
        assert me_admin["permissions"] == {
            "allow_mcp_harness": True,
            "allow_custom_models": True,
            "expires_at": None,
        }
        dev_js = client.get("/server-static/dev-session.mjs").text
        assert "permissions" in dev_js

        seeded = client.get("/api/server/shared-templates").json()["items"]
        assert {item["kind"] for item in seeded} == {"skill", "report_template"}
        assert len(client.get("/api/server/shared-templates?kind=skill").json()["items"]) == 1
        assert (
            len(client.get("/api/server/shared-templates?kind=report_template").json()["items"])
            == 1
        )

        # 2. Admin restricts dev-user (mcp_harness=False, custom_models=False) and publishes a template.
        assert (
            client.patch(
                "/api/server/users/dev-admin/governance",
                json={"allow_mcp_harness": False},
            ).status_code
            == 400
        )
        assert (
            client.patch(
                "/api/server/users/dev-admin/governance",
                json={"expires_at": 9999999999.0},
            ).status_code
            == 400
        )

        gov = client.patch(
            "/api/server/users/dev-user/governance",
            json={"allow_mcp_harness": False, "allow_custom_models": False},
        )
        assert gov.status_code == 200
        assert gov.json()["allow_mcp_harness"] is False
        assert gov.json()["allow_custom_models"] is False

        pub = client.post(
            "/api/server/shared-templates",
            json={
                "kind": "skill",
                "title": "Dev Skill",
                "summary": "Summary",
                "category": "策略",
                "content": "# Dev Skill",
            },
        )
        assert pub.status_code == 201
        pub_id = pub.json()["item"]["id"]

        # 3. Switch to `test` (dev-user): reads templates (200), cannot publish/delete (403),
        #    sees allowed=False on /me/mcp-tokens while POST still mints PAT, custom models blocked (403).
        client.cookies.set("rwb_dev_user", "dev-user")
        me_test = client.get("/api/server/me").json()
        assert me_test["permissions"]["allow_mcp_harness"] is False
        assert me_test["permissions"]["allow_custom_models"] is False

        assert client.get("/api/server/me/mcp-tokens").json()["allowed"] is False
        assert client.post("/api/server/me/mcp-tokens", json={"label": "bridge"}).status_code == 201

        assert (
            client.post(
                "/api/research/model-profiles",
                json={
                    "name": "Custom",
                    "provider": "openai-compatible",
                    "model": "gpt-test",
                    "base_url": "https://api.example.com/v1",
                },
            ).status_code
            == 403
        )
        assert (
            client.put(
                "/api/research/runtime/model",
                json={"provider": "deepseek-official", "model": "deepseek-chat"},
            ).status_code
            == 200
        )
        assert (
            client.post("/api/research/model-profiles/devmp-1/activate", json={}).status_code == 200
        )

        assert len(client.get("/api/server/shared-templates?kind=skill").json()["items"]) == 2
        assert (
            client.post(
                "/api/server/shared-templates",
                json={"kind": "skill", "title": "Nope", "content": "No"},
            ).status_code
            == 403
        )
        assert client.delete(f"/api/server/shared-templates/{pub_id}").status_code == 403

        # 4. Expiry enforcement in dev_preview.py.
        client.cookies.set("rwb_dev_user", "dev-admin")
        assert (
            client.patch(
                "/api/server/users/dev-user/governance",
                json={"expires_at": 100.0},
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/server/login",
                json={"username": "test", "password": "any"},
            ).status_code
            == 403
        )
        client.cookies.set("rwb_dev_user", "dev-user")
        assert client.get("/api/server/me").status_code == 403

        client.cookies.set("rwb_dev_user", "dev-admin")
        assert (
            client.patch(
                "/api/server/users/dev-user/governance",
                json={"expires_at": None},
            ).status_code
            == 200
        )
        assert client.delete(f"/api/server/shared-templates/{pub_id}").status_code == 200
        assert (
            client.post(
                "/api/server/login",
                json={"username": "test", "password": "any"},
            ).status_code
            == 200
        )
