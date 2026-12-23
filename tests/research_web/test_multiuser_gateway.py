"""Real HTTP contracts for authenticated per-user request routing."""

import asyncio
import json
from dataclasses import replace
from datetime import date, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, call

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web.multiuser.accounts import Account, AccountStore
from app.research_web.multiuser.data_bridge import (
    LocalDataBridgeBroker,
    _DeviceBridgeState,
    _PendingJob,
)
from app.research_web.multiuser.gateway import create_gateway
from app.research_web.multiuser.system_retention_routes import router as retention_router
from app.research_web.multiuser.system_routes import router
from app.research_web.operations import storage_projection
from app.research_web.system_diagnostics import diagnose
from app.research_web.system_retention import Asset, Inventory, RetentionSource, retention_preview
from tests.research_web import test_event_api

host_event_api = test_event_api.event_api


class Pool:
    def __init__(self):
        self.users = []
        self.stopped = []

    async def backend_for(self, user_id):
        from types import SimpleNamespace

        self.users.append(user_id)
        return SimpleNamespace(url="http://127.0.0.1:19999", key=user_id)

    async def stop(self, user_id):
        self.stopped.append(user_id)

    async def close(self):
        pass


@pytest.fixture
def server(tmp_path):
    store = AccountStore(tmp_path / "server")
    admin = store.create_user("admin", "a safe admin password", role="admin")
    alice = store.create_user("alice", "a safe alice password")
    bob = store.create_user("bobby", "a safe bobby password")
    pool = Pool()
    forwarded = []

    async def upstream(request):
        forwarded.append(request)
        if request.url.path.endswith("/messages"):
            return httpx.Response(
                202 if request.headers.get("idempotency-key") else 422,
                json={"accepted": bool(request.headers.get("idempotency-key"))},
            )
        if request.url.path.endswith("/preview"):
            return httpx.Response(
                200,
                text="<p>untrusted</p>",
                headers={"Content-Security-Policy": "sandbox; default-src 'none'"},
            )
        if request.url.path.startswith("/frameworks-embed/"):
            return httpx.Response(
                200,
                text="framework",
                headers={
                    "Content-Security-Policy": "script-src 'self' 'unsafe-inline'; frame-ancestors 'self'"
                },
            )
        if request.url.path.endswith("/events"):

            class Events(httpx.AsyncByteStream):
                async def __aiter__(self):
                    yield b"data: first\n\n"
                    store.set_enabled(alice.id, False)
                    yield b"data: forbidden\n\n"

            return httpx.Response(
                200, stream=Events(), headers={"content-type": "text/event-stream"}
            )
        return httpx.Response(
            200,
            json={"owner": request.headers["x-rwb-tenant-gateway-key"]},
            headers={
                "set-cookie": "native-secret=never-forward",
                "content-type": "application/json",
            },
        )

    client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    app = create_gateway(store, pool, origin="http://localhost", upstream=client)
    with TestClient(app, base_url="http://localhost") as browser:
        yield browser, store, pool, (admin, alice, bob), forwarded


def login(browser, username="alice", password="a safe alice password"):
    response = browser.post(
        "/api/server/login",
        json={"username": username, "password": password},
        headers={"Origin": "http://localhost"},
    )
    if response.status_code == 200:
        browser.headers["X-RWB-Page-User"] = response.json()["user"]["id"]
    return response


@pytest.fixture
def event_gateway(host_event_api, tmp_path, monkeypatch):
    host, service, native = host_event_api
    store = AccountStore(tmp_path / "gateway")
    alice = store.create_user("alice", "a safe alice password")
    pool = Pool()
    key = tmp_path.resolve() / "gateway-key"
    key.write_text(alice.id, encoding="ascii")
    key.chmod(0o600)
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_GATEWAY_KEY_FILE", str(key))
    forwarded = []
    transport = httpx.ASGITransport(app=host.app)

    async def upstream(request):
        forwarded.append(request)
        return await transport.handle_async_request(request)

    async def fetch(source, year, page):
        return (
            "https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm",
            (
                b'<h4>2026 FOMC Meetings</h4><div class="fomc-meeting">'
                b'<div class="fomc-meeting__month">December</div>'
                b'<div class="fomc-meeting__date">8-9</div></div>'
            ),
        )

    monkeypatch.setattr(service.event_timeline, "fetcher", fetch)
    client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    app = create_gateway(store, pool, origin="http://localhost", upstream=client)
    with TestClient(app, base_url="http://localhost") as browser:
        yield browser, service, native, alice, forwarded


@pytest.mark.parametrize("marker", ["?1", None, "true"], ids=["explicit", "missing", "invalid"])
def test_event_action_reaches_real_host_without_credential_forwarding(event_gateway, marker):
    browser, service, native, alice, forwarded = event_gateway
    assert login(browser).status_code == 200
    headers = {
        "Origin": "http://localhost",
        "Authorization": "Bearer untrusted-browser-token",
        "Proxy-Authorization": "Basic untrusted-proxy-token",
        "X-Forwarded-Host": "evil.test",
        "X-RWB-Tenant-Gateway-Key": "untrusted-browser-key",
    }
    if marker is not None:
        headers["X-Research-User-Action"] = marker
    response = browser.post(
        "/api/research/events/sources/refresh",
        json={"source": "fed_fomc", "idempotency_key": "gateway-fomc-refresh"},
        headers=headers,
    )
    assert response.status_code == (200 if marker == "?1" else 403), response.text
    if marker == "?1":
        assert response.json()["payload"]["state"] == "completed", response.text
        assert response.json()["payload"]["checkpoint"]["imported"] == 1
    else:
        assert response.json()["error"]["code"] == "explicit_user_action_required"
        assert not service.event_timeline.records.marker.exists()
    outbound = forwarded[-1]
    assert outbound.headers.get("x-research-user-action") == marker
    assert outbound.headers["x-rwb-tenant-gateway-key"] == alice.id
    for name in ("cookie", "authorization", "proxy-authorization", "x-forwarded-host"):
        assert name not in outbound.headers
    assert service.event_timeline.records.list("source_schedule")["items"] == []
    assert not any(call[0] == "session.prompt" for call in native.calls)


def test_event_action_cannot_bypass_gateway_auth_origin_or_page_identity(event_gateway):
    browser, _, _, _, forwarded = event_gateway
    body = {"source": "fed_fomc", "idempotency_key": "gateway-blocked-refresh"}
    headers = {"Origin": "http://localhost", "X-Research-User-Action": "?1"}
    path = "/api/research/events/sources/refresh"
    assert browser.post(path, json=body, headers=headers).status_code == 401
    assert login(browser).status_code == 200
    assert (
        browser.post(
            path, json=body, headers={**headers, "Origin": "https://evil.test"}
        ).status_code
        == 403
    )
    assert (
        browser.post(
            path, json=body, headers={**headers, "X-RWB-Page-User": "another-account"}
        ).status_code
        == 401
    )
    assert forwarded == []


def test_discovery_restart_uses_only_registered_enabled_owners_and_status_is_private(tmp_path):
    store = AccountStore(tmp_path / "server")
    alice = store.create_user("alice", "a safe alice password", role="admin")
    bob = store.create_user("bobby", "a safe bobby password")
    disabled = store.create_user("disabled", "a safe disabled password")
    store.set_enabled(disabled.id, False)

    class RestoringPool(Pool):
        def __init__(self):
            super().__init__()
            self.restored = []
            self.discovery_restoration = {
                alice.id: {"status": "deferred_capacity", "code": "runtime_capacity_exceeded"},
                bob.id: {"status": "restored"},
            }

        async def restore_discovery_tracks(self, user_ids):
            self.restored.extend(user_ids)

    pool = RestoringPool()
    upstream = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200)))
    app = create_gateway(store, pool, origin="http://localhost", upstream=upstream)
    with TestClient(app, base_url="http://localhost") as browser:
        assert set(pool.restored) == {alice.id, bob.id}
        assert browser.get("/api/server/discovery-tracking-status").status_code == 401
        assert login(browser).status_code == 200
        result = browser.get("/api/server/discovery-tracking-status")
        assert result.json() == {"status": "deferred_capacity", "code": "runtime_capacity_exceeded"}
        assert bob.id not in result.text
        assert pool.users == []


def test_anonymous_cannot_read_user_data_or_start_runtime(server):
    browser, _, pool, _, _ = server
    assert browser.get("/api/research/sessions").status_code == 401
    assert browser.get("/", follow_redirects=False).headers["location"] == "/auth"
    assert pool.users == []


def test_report_workflows_require_attached_primary_admin_not_browser_role(server):
    browser, accounts, pool, (admin, _, _), forwarded = server
    pool.primary_user_id = admin.id
    assert login(browser).status_code == 200
    assert (
        browser.get(
            "/api/research/report-workflows",
            headers={
                "X-RWB-User-Role": "admin",
                "X-RWB-Primary-User": admin.id,
            },
        ).status_code
        == 403
    )
    assert not forwarded
    assert not pool.users
    assert login(browser, "admin", "a safe admin password").status_code == 200
    assert browser.get("/api/research/report-workflows").status_code == 200
    secondary = accounts.create_user("otheradmin", "a safe other admin password", "admin")
    assert secondary.id != admin.id
    assert login(browser, "otheradmin", "a safe other admin password").status_code == 200
    assert browser.get("/api/research/report-workflows").status_code == 403


def test_two_users_route_from_cookie_not_owner_or_headers(server):
    browser, _, pool, (_, alice, bob), forwarded = server
    assert login(browser).status_code == 200
    response = browser.get(
        f"/api/research/sessions?owner={bob.id}",
        headers={"X-RWB-Tenant-Gateway-Key": bob.id, "Authorization": "Bearer fake"},
    )
    assert response.json()["owner"] == alice.id
    assert "set-cookie" not in response.headers
    assert "cookie" not in forwarded[-1].headers
    assert "authorization" not in forwarded[-1].headers
    assert pool.users == [alice.id]
    assert login(browser, "bobby", "a safe bobby password").status_code == 200
    assert browser.get("/api/research/sessions").json()["owner"] == bob.id
    assert "cookie" not in forwarded[-1].headers


@pytest.mark.parametrize("header", ["Idempotency-Key", "idempotency-key"])
def test_research_submission_forwards_idempotency_without_browser_credentials(server, header):
    browser, _, _, (_, alice, bob), forwarded = server
    assert login(browser).status_code == 200
    response = browser.post(
        "/api/research/sessions/test-session/messages",
        json={"text": "synthetic test"},
        headers={
            "Origin": "http://localhost",
            header: "test-round-unique-key",
            "Authorization": "Bearer browser-secret",
            "X-RWB-Tenant-Gateway-Key": bob.id,
        },
    )
    assert response.status_code == 202
    upstream = forwarded[-1]
    assert upstream.headers["idempotency-key"] == "test-round-unique-key"
    assert upstream.headers["x-rwb-tenant-gateway-key"] == alice.id
    assert "cookie" not in upstream.headers
    assert "authorization" not in upstream.headers


def test_gateway_does_not_invent_a_missing_idempotency_key(server):
    browser, _, _, _, forwarded = server
    login(browser)
    response = browser.post(
        "/api/research/sessions/test-session/messages",
        json={"text": "synthetic test"},
        headers={"Origin": "http://localhost"},
    )
    assert response.status_code == 422
    assert "idempotency-key" not in forwarded[-1].headers


def test_private_callbacks_and_proxy_targets_are_not_browser_routes(server):
    browser, _, pool, _, _ = server
    login(browser)
    for path in [
        "/api/research/internal/data/query",
        "/rpc",
        "/api/research/internal/../internal/data/query",
    ]:
        assert browser.post(path, json={}, headers={"Origin": "http://localhost"}).status_code in {
            403,
            404,
        }
    assert pool.users == []


def test_csrf_host_and_origin_checked_before_login_or_runtime(server):
    browser, _, pool, _, _ = server
    assert (
        browser.post(
            "/api/server/login", json={"username": "alice", "password": "a safe alice password"}
        ).status_code
        == 403
    )
    assert (
        browser.post(
            "/api/server/login", json={}, headers={"Origin": "https://evil.test"}
        ).status_code
        == 403
    )
    assert browser.get("/api/server/me", headers={"Host": "evil.test"}).status_code == 403
    assert pool.users == []


def test_cookie_and_errors_do_not_expose_password_or_session_token(server):
    browser, _, _, _, _ = server
    response = login(browser)
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert "password" not in response.json()["user"]
    bad = browser.post(
        "/api/server/login",
        json={"username": "alice", "password": "secret", "unknown": "never echo"},
        headers={"Origin": "http://localhost"},
    )
    assert bad.status_code == 422
    assert "secret" not in bad.text and "never echo" not in bad.text


def test_administration_and_revocation(server):
    browser, store, pool, (admin, alice, _), _ = server
    login(browser)
    assert browser.get("/api/server/users").status_code == 403
    old_token = browser.cookies.get("rwb_session")
    login(browser, "admin", "a safe admin password")
    assert browser.get("/api/server/users").status_code == 200
    created = browser.post(
        "/api/server/users",
        json={"username": "carol", "password": "a safe carol password"},
        headers={"Origin": "http://localhost"},
    )
    assert created.status_code == 201
    response = browser.patch(
        f"/api/server/users/{alice.id}",
        json={"enabled": False},
        headers={"Origin": "http://localhost"},
    )
    assert response.status_code == 200
    assert store.authenticate(old_token) is None
    assert pool.stopped == [alice.id]
    assert store.get_user(admin.id).enabled


def test_password_reset_and_logout_revoke_tokens(server):
    browser, store, _, (_, alice, _), _ = server
    login(browser)
    token = browser.cookies.get("rwb_session")
    login(browser, "admin", "a safe admin password")
    response = browser.post(
        f"/api/server/users/{alice.id}/password",
        json={"password": "replacement alice password"},
        headers={"Origin": "http://localhost"},
    )
    assert response.status_code == 200 and store.authenticate(token) is None
    login(browser, "alice", "replacement alice password")
    token = browser.cookies.get("rwb_session")
    assert (
        browser.post("/api/server/logout", headers={"Origin": "http://localhost"}).status_code
        == 200
    )
    assert store.authenticate(token) is None


def test_login_does_not_boot_runtime_and_server_ui_is_separate(server):
    browser, _, pool, _, _ = server
    assert browser.get("/auth").status_code == 200
    login(browser)
    assert browser.get("/account").status_code == 200
    root = browser.get("/")
    assert "/server-static/session.mjs" in root.text
    assert pool.users == []
    assert browser.get("/static/index.html").status_code == 403


def test_invalid_server_origin_rejected_without_network(tmp_path):
    store = AccountStore(tmp_path / "state")
    for origin in [
        "http://example.com",
        "https://evil.test",
        "https://user:pw@unit.tailabc.ts.net",
        "https://unit.tailabc.ts.net/path",
    ]:
        with pytest.raises(ValueError):
            create_gateway(store, Pool(), origin=origin)


def test_mcp_metadata_and_boundaries_preserve_a_tailnet_https_port(tmp_path):
    store = AccountStore(tmp_path / "state")
    origin = "https://research.tail123.ts.net:9543"
    pool = Pool()
    app = create_gateway(
        store,
        pool,
        origin=origin,
        mcp_enabled=True,
        weknora_oauth_origin="http://127.0.0.1:18181",
    )
    with TestClient(app, base_url=origin) as client:
        metadata = client.get("/.well-known/oauth-authorization-server")
        assert metadata.status_code == 200
        assert metadata.json()["issuer"] == origin
        assert metadata.json()["token_endpoint"] == origin + "/token"
        resource = client.get("/.well-known/oauth-protected-resource/mcp")
        assert resource.status_code == 200
        assert resource.json()["resource"] == origin + "/mcp"
        assert client.get("/api/server/health").status_code == 200
        assert (
            client.get(
                "/api/server/health", headers={"Host": "research.tail123.ts.net:9443"}
            ).status_code
            == 403
        )
        assert (
            client.get(
                "/.well-known/oauth-authorization-server",
                headers={"Origin": "https://research.tail123.ts.net:9443"},
            ).status_code
            == 403
        )
    assert pool.users == []


def test_revoked_while_starting_backend_cannot_submit_request(server):
    browser, store, pool, _, forwarded = server
    login(browser)
    token = browser.cookies.get("rwb_session")
    original = pool.backend_for

    async def delayed(user_id):
        result = await original(user_id)
        store.logout(token)
        return result

    pool.backend_for = delayed
    response = browser.post(
        "/api/research/sessions", json={"mode": "claw"}, headers={"Origin": "http://localhost"}
    )
    assert response.status_code == 401
    assert forwarded == []


def test_old_browser_tab_cannot_send_under_new_account(server):
    browser, _, pool, (_, alice, _), _ = server
    login(browser, "bobby", "a safe bobby password")
    assert (
        browser.get("/api/research/sessions", headers={"X-RWB-Page-User": alice.id}).status_code
        == 401
    )
    assert browser.get(f"/api/research/events?rwb_user={alice.id}").status_code == 401
    assert pool.users == []


def test_upstream_preview_sandbox_and_framework_frame_policy_survive(server):
    browser, _, _, _, _ = server
    login(browser)
    preview = browser.get("/api/research/sessions/example/files/example/preview")
    assert preview.headers["Content-Security-Policy"] == "sandbox; default-src 'none'"
    framework = browser.get("/frameworks-embed/example/index.html")
    assert "frame-ancestors 'self'" in framework.headers["Content-Security-Policy"]


def test_stream_revocation_drops_late_chunks(server):
    browser, _, _, _, _ = server
    login(browser)
    response = browser.get("/api/research/sessions/example/events")
    assert "first" in response.text and "forbidden" not in response.text


def test_document_cookie_is_path_scoped_and_does_not_open_other_routes(server):
    browser, _, _, _, _ = server
    assert login(browser).status_code == 200
    page = browser.get("/api/research/documentation/15-inbound-mcp.html")
    assert page.status_code == 200
    cookies = [
        value for value in page.headers.get_list("set-cookie") if "rwb_documentation=" in value
    ]
    assert len(cookies) == 1
    cookie = cookies[0].lower()
    assert "path=/api/research/documentation" in cookie
    assert "samesite=lax" in cookie and "httponly" in cookie
    # Once the Strict session is gone, the path-scoped cookie still serves documents
    # but the browser never sends it to a business route.
    browser.cookies.delete("rwb_session")
    assert browser.get("/api/research/sessions").status_code == 401
    assert browser.get("/api/server/me").status_code == 401
    follow = browser.get(
        "/api/research/documentation/01-deployment.html",
        headers={
            "Sec-Fetch-Site": "cross-site",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-User": "?1",
        },
    )
    assert follow.status_code == 200


def test_sandbox_document_navigation_reaches_the_allowlisted_document(server):
    browser, _, pool, _, _ = server
    assert login(browser).status_code == 200
    token = browser.cookies.get("rwb_session")
    assert token
    browser.cookies.clear()
    headers = {
        "Sec-Fetch-Site": "cross-site",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-User": "?1",
        "Cookie": f"rwb_documentation={token}",
    }
    response = browser.get("/api/research/documentation/01-deployment.html", headers=headers)
    assert response.status_code == 200
    # A different fixed document in the same click chain keeps working.
    response = browser.get("/api/research/documentation/index.html", headers=headers)
    assert response.status_code == 200
    # Cross-site navigation outside the allowlist stays denied.
    for path in ("/api/research/sessions", "/api/server/me", "/api/research/documentation/x.html"):
        assert browser.get(path, headers=headers).status_code == 403
    assert pool.users


def test_document_return_home_reenters_the_normal_session_boundary(server):
    browser, _, pool, _, _ = server
    assert login(browser).status_code == 200
    headers = {
        "Sec-Fetch-Site": "cross-site",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-User": "?1",
    }
    response = browser.get("/", headers=headers)
    assert response.status_code == 200
    assert 'location.replace("/")' in response.text
    assert "set-cookie" not in response.headers
    assert response.headers["cache-control"] == "no-store"
    assert "sandbox" not in response.headers["content-security-policy"]
    assert browser.get("/").status_code == 200
    browser.cookies.clear()
    assert browser.get("/", headers=headers).status_code == 200
    assert browser.get("/", follow_redirects=False).headers["location"] == "/auth"
    assert not pool.users


@pytest.mark.parametrize(
    "override",
    [
        {"Sec-Fetch-Mode": "cors"},
        {"Sec-Fetch-Dest": "iframe"},
        {"Sec-Fetch-User": "?0"},
        {"Origin": "null"},
    ],
)
def test_home_return_does_not_admit_embeds_or_script_fetches(server, override):
    browser, _, _, _, _ = server
    headers = {
        "Sec-Fetch-Site": "cross-site",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-User": "?1",
        **override,
    }
    assert browser.get("/", headers=headers).status_code == 403
    assert browser.get("/api/server/me", headers=headers).status_code == 403


@pytest.mark.parametrize(
    "override",
    [
        {"Sec-Fetch-Mode": "cors"},
        {"Sec-Fetch-Dest": "iframe"},
        {"Sec-Fetch-User": "?0"},
        {"Sec-Fetch-User": None},
    ],
)
def test_document_cookie_never_admits_non_navigation_fetches(server, override):
    browser, _, _, _, _ = server
    assert login(browser).status_code == 200
    token = browser.cookies.get("rwb_session")
    browser.cookies.clear()
    headers = {
        "Sec-Fetch-Site": "cross-site",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-User": "?1",
        "Cookie": f"rwb_documentation={token}",
    }
    headers.update(override)
    response = browser.get(
        "/api/research/documentation/01-deployment.html",
        headers={k: v for k, v in headers.items() if v is not None},
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "server_origin_denied"


def test_logout_revokes_the_document_cookie(server):
    browser, _, _, _, _ = server
    assert login(browser).status_code == 200
    token = browser.cookies.get("rwb_session")
    assert token
    response = browser.post(
        "/api/server/logout",
        headers={
            "Origin": "http://localhost",
            "X-RWB-Page-User": browser.headers["X-RWB-Page-User"],
        },
    )
    assert response.status_code == 200
    browser.cookies.clear()
    headers = {
        "Sec-Fetch-Site": "cross-site",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-User": "?1",
        "Cookie": f"rwb_documentation={token}",
    }
    assert browser.get("/api/research/documentation/index.html", headers=headers).status_code == 401


def test_chunked_account_body_is_bounded_before_json_parsing(server):
    browser, _, pool, _, _ = server

    def chunks():
        yield b'{"username":"alice","password":"'
        yield b"x" * 20000
        yield b'"}'

    response = browser.post(
        "/api/server/login",
        content=chunks(),
        headers={"Origin": "http://localhost", "Content-Type": "application/json"},
    )
    assert response.status_code == 413
    assert pool.users == []


def test_admin_revoked_during_slow_body_cannot_create_an_account(server):
    browser, store, _, (admin, _, _), _ = server
    login(browser, "admin", "a safe admin password")

    def body():
        yield b'{"username":"intruder","password":"'
        store.reset_password(admin.id, "replacement admin password")
        yield b'a safe intruder password"}'

    response = browser.post(
        "/api/server/users",
        content=body(),
        headers={"Origin": "http://localhost", "Content-Type": "application/json"},
    )
    assert response.status_code == 401
    assert all(user.username != "intruder" for user in store.list_users())


def test_discovery_tracking_control_protects_primary_and_controls_non_primary(server):
    browser, _store, pool, (admin, alice, _bob), _forwarded = server
    pool.primary_user_id = admin.id
    pool.discovery_restoration = {
        alice.id: {"status": "restored"},
    }

    # Unauthenticated -> 401
    assert (
        browser.post(
            "/api/server/discovery-tracking/control",
            json={"action": "refresh_status"},
            headers={"Origin": "http://localhost", "X-Research-User-Action": "?1"},
        ).status_code
        == 401
    )

    # Non-admin -> 403
    login(browser, "alice", "a safe alice password")
    assert (
        browser.post(
            "/api/server/discovery-tracking/control",
            json={"action": "refresh_status"},
            headers={"Origin": "http://localhost", "X-Research-User-Action": "?1"},
        ).status_code
        == 403
    )

    # Admin without X-Research-User-Action -> 403 discovery_tracking_control_not_admitted
    login(browser, "admin", "a safe admin password")
    missing_action = browser.post(
        "/api/server/discovery-tracking/control",
        json={"action": "refresh_status"},
        headers={"Origin": "http://localhost"},
    )
    assert missing_action.status_code == 403
    assert missing_action.json()["error"]["code"] == "discovery_tracking_control_not_admitted"

    # Extra unknown field -> 422
    assert (
        browser.post(
            "/api/server/discovery-tracking/control",
            json={"action": "refresh_status", "extra": True},
            headers={"Origin": "http://localhost", "X-Research-User-Action": "?1"},
        ).status_code
        == 422
    )

    # Primary/resident account: refresh_status succeeds, pause/resume -> 409 protected
    refreshed_primary = browser.post(
        "/api/server/discovery-tracking/control",
        json={"action": "refresh_status"},
        headers={"Origin": "http://localhost", "X-Research-User-Action": "?1"},
    )
    assert refreshed_primary.status_code == 200
    assert refreshed_primary.json()["status"] == "resident_owned"
    assert refreshed_primary.json()["controlled"] is True
    assert refreshed_primary.json()["paused"] is False

    for blocked_action in ("pause", "resume"):
        protected = browser.post(
            "/api/server/discovery-tracking/control",
            json={"action": blocked_action, "target_user_id": admin.id},
            headers={"Origin": "http://localhost", "X-Research-User-Action": "?1"},
        )
        assert protected.status_code == 409
        assert protected.json()["error"]["code"] == "resident_discovery_protected"

    # Non-primary user: pause & resume update tracked state without touching host resident
    paused = browser.post(
        "/api/server/discovery-tracking/control",
        json={"action": "pause", "target_user_id": alice.id},
        headers={"Origin": "http://localhost", "X-Research-User-Action": "?1"},
    )
    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"
    assert paused.json()["paused"] is True

    resumed = browser.post(
        "/api/server/discovery-tracking/control",
        json={"action": "resume", "target_user_id": alice.id},
        headers={"Origin": "http://localhost", "X-Research-User-Action": "?1"},
    )
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "restored"
    assert resumed.json()["paused"] is False

    # Unknown target user -> 404
    unknown = browser.post(
        "/api/server/discovery-tracking/control",
        json={"action": "pause", "target_user_id": "nonexistent-user"},
        headers={"Origin": "http://localhost", "X-Research-User-Action": "?1"},
    )
    assert unknown.status_code == 404


def test_delivery_channel_delete_and_test_require_primary_admin_at_gateway(server):
    """Per-user isolated delivery-channels are allowed on each user's own backend, while report-workflows remain primary-admin only."""
    browser, _store, pool, (admin, _alice, _bob), forwarded = server
    pool.primary_user_id = admin.id

    login(browser, "alice", "a safe alice password")
    # Isolated per-user delivery channels are forwarded to alice's own backend
    assert (
        browser.delete(
            "/api/research/delivery-channels/ch-1",
            headers={"Origin": "http://localhost"},
        ).status_code
        == 200
    )
    assert (
        browser.post(
            "/api/research/delivery-channels/ch-1/test",
            headers={"Origin": "http://localhost", "X-Research-User-Action": "?1"},
        ).status_code
        == 200
    )
    assert len(forwarded) == 2
    # Report workflows remain strictly primary-admin only
    assert (
        browser.get(
            "/api/research/report-workflows",
            headers={"Origin": "http://localhost"},
        ).status_code
        == 403
    )

    login(browser, "admin", "a safe admin password")
    assert (
        browser.delete(
            "/api/research/delivery-channels/ch-1",
            headers={"Origin": "http://localhost"},
        ).status_code
        == 200
    )


def test_me_password_change_and_revoke_other_sessions(server):
    browser, store, _, (_, alice, _), _ = server
    other_token, _ = store.login("alice", "a safe alice password")
    login(browser)
    current_token = browser.cookies.get("rwb_session")

    me_resp = browser.get("/api/server/me")
    assert me_resp.status_code == 200
    assert me_resp.json()["active_sessions"] == 2

    bad_pw = browser.post(
        "/api/server/me/password",
        json={"current_password": "wrong password", "new_password": "newpass88"},
        headers={"Origin": "http://localhost"},
    )
    assert bad_pw.status_code == 401

    short_pw = browser.post(
        "/api/server/me/password",
        json={"current_password": "a safe alice password", "new_password": "short7!"},
        headers={"Origin": "http://localhost"},
    )
    assert short_pw.status_code == 422

    ok_pw = browser.post(
        "/api/server/me/password",
        json={"current_password": "a safe alice password", "new_password": "newpass88"},
        headers={"Origin": "http://localhost"},
    )
    assert ok_pw.status_code == 200
    assert ok_pw.json() == {"ok": True, "revoked_sessions": 1}
    assert store.authenticate(other_token) is None
    assert store.authenticate(current_token) == alice

    second_token, _ = store.login("alice", "newpass88")
    assert browser.get("/api/server/me").json()["active_sessions"] == 2

    revoked = browser.post(
        "/api/server/me/sessions/revoke-others",
        headers={"Origin": "http://localhost"},
    )
    assert revoked.status_code == 200
    assert revoked.json() == {"ok": True, "revoked": 1, "active_sessions": 1}
    assert store.authenticate(second_token) is None
    assert store.authenticate(current_token) == alice


def test_gateway_supports_login_by_username_or_bound_email(server):
    browser, store, _, _, _ = server
    login(browser, "admin", "a safe admin password")
    created = browser.post(
        "/api/server/users",
        json={
            "username": "analyst_one",
            "password": "a safe analyst password",
            "role": "user",
            "email": "analyst.one@example.com",
        },
        headers={"Origin": "http://localhost"},
    )
    assert created.status_code == 201
    created_user = created.json()["user"]
    assert created_user["username"] == "analyst_one"
    assert created_user["email"] == "analyst.one@example.com"

    by_email = browser.post(
        "/api/server/login",
        json={"username": "ANALYST.ONE@EXAMPLE.COM", "password": "a safe analyst password"},
        headers={"Origin": "http://localhost"},
    )
    assert by_email.status_code == 200
    assert by_email.json()["user"]["id"] == created_user["id"]
    me = browser.get("/api/server/me")
    assert me.status_code == 200
    assert me.json()["user"]["id"] == created_user["id"]
    assert me.json()["user"]["username"] == "analyst_one"
    assert me.json()["user"]["email"] == "analyst.one@example.com"
    assert store.login("analyst_one", "a safe analyst password")[1].id == created_user["id"]


def test_gateway_supports_forwarded_subpath_prefix_and_rejects_invalid_prefixes(server):
    browser, _, _, _, _ = server
    prefixed_headers = {"X-Forwarded-Prefix": "/rwb"}

    redirect_home = browser.get("/", headers=prefixed_headers, follow_redirects=False)
    assert redirect_home.status_code == 303
    assert redirect_home.headers["location"] == "/rwb/auth"

    auth_resp = browser.get("/auth", headers=prefixed_headers)
    assert auth_resp.status_code == 200
    assert '<meta name="rwb-base-path" content="/rwb">' in auth_resp.text
    assert 'href="/rwb/static/appearance.css"' in auth_resp.text
    assert 'src="/rwb/server-static/accounts.mjs"' in auth_resp.text
    assert 'href="/rwb/"' in auth_resp.text

    login_resp = browser.post(
        "/api/server/login",
        json={"username": "alice", "password": "a safe alice password"},
        headers={"Origin": "http://localhost", **prefixed_headers},
    )
    assert login_resp.status_code == 200
    assert "Path=/rwb/" in login_resp.headers["set-cookie"]
    token = login_resp.cookies["rwb_session"]

    # Simulate reverse proxy forwarding the /rwb/ cookie to stripped upstream path '/'.
    index_resp = browser.get("/", headers={**prefixed_headers, "Cookie": f"rwb_session={token}"})
    assert index_resp.status_code == 200
    assert '<meta name="rwb-base-path" content="/rwb">' in index_resp.text
    assert 'href="/rwb/static/styles.css"' in index_resp.text
    assert 'src="/rwb/server-static/session.mjs"' in index_resp.text

    # Invalid / unsafe prefixes fail closed to root path.
    for bad_prefix in ("//evil.com", "/../escape", "/RWB", '/rwb"onload=x'):
        bad_auth = browser.get(
            "/auth",
            headers={"X-Forwarded-Prefix": bad_prefix},
            follow_redirects=False,
        )
        assert bad_auth.status_code == 200
        assert "rwb-base-path" not in bad_auth.text


def test_q19_gateway_three_device_sessions_and_bridge_isolation(server):
    """Q19: Mac mini + MacBook Pro + iPhone browser sessions & per-device revoke isolation."""
    browser, store, _, _, _ = server
    store.create_user("huangyongjia", "a safe hyj password", "user")

    origin_hdr = {"Origin": "http://localhost"}
    # Login from 3 distinct access terminals for huangyongjia (each with its own cookie jar)
    browser.cookies.clear()
    r_mini = browser.post(
        "/api/server/login",
        json={"username": "huangyongjia", "password": "a safe hyj password"},
        headers={
            **origin_hdr,
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Version/18.0 Safari/605.1.15",
        },
    )
    assert r_mini.status_code == 200
    c_mini = r_mini.cookies["rwb_session"]

    browser.cookies.clear()
    r_mbp = browser.post(
        "/api/server/login",
        json={"username": "huangyongjia", "password": "a safe hyj password"},
        headers={
            **origin_hdr,
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) Chrome/131.0.0.0 Safari/537.36",
        },
    )
    assert r_mbp.status_code == 200
    c_mbp = r_mbp.cookies["rwb_session"]

    browser.cookies.clear()
    r_iphone = browser.post(
        "/api/server/login",
        json={"username": "huangyongjia", "password": "a safe hyj password"},
        headers={
            **origin_hdr,
            "User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_1 like Mac OS X) Mobile/15E148 Safari/604.1",
        },
    )
    assert r_iphone.status_code == 200
    c_iphone = r_iphone.cookies["rwb_session"]
    browser.cookies.clear()

    # Note: TestClient shares cookies across calls unless overridden per request; pass explicit Cookie.
    sess_res = browser.get("/api/server/me/sessions", headers={"Cookie": f"rwb_session={c_iphone}"})
    assert sess_res.status_code == 200
    body = sess_res.json()
    assert body["active_sessions"] == 3
    labels = {item["device_label"] for item in body["items"]}
    assert labels == {"iPhone · Safari", "macOS · Chrome", "macOS · Safari"}
    iphone_item = next(item for item in body["items"] if item["is_current"])
    assert iphone_item["device_label"] == "iPhone · Safari"

    # Cannot revoke current iPhone session via DELETE /api/server/me/sessions/{id}
    self_del = browser.delete(
        f"/api/server/me/sessions/{iphone_item['session_id']}",
        headers={**origin_hdr, "Cookie": f"rwb_session={c_iphone}"},
    )
    assert self_del.status_code == 409

    # iPhone revokes Mac mini session; Mac mini loses auth while MacBook Pro stays active.
    mini_item = next(item for item in body["items"] if item["device_label"] == "macOS · Safari")
    del_mini = browser.delete(
        f"/api/server/me/sessions/{mini_item['session_id']}",
        headers={**origin_hdr, "Cookie": f"rwb_session={c_iphone}"},
    )
    assert del_mini.status_code == 200
    assert del_mini.json()["active_sessions"] == 2

    assert (
        browser.get("/api/server/me", headers={"Cookie": f"rwb_session={c_mini}"}).status_code
        == 401
    )
    assert (
        browser.get("/api/server/me", headers={"Cookie": f"rwb_session={c_mbp}"}).status_code == 200
    )

    # Admin account cannot see huangyongjia's sessions.
    r_admin = browser.post(
        "/api/server/login",
        json={"username": "admin", "password": "a safe admin password"},
        headers=origin_hdr,
    )
    assert r_admin.status_code == 200
    c_admin = r_admin.cookies["rwb_session"]
    admin_sess = browser.get(
        "/api/server/me/sessions", headers={"Cookie": f"rwb_session={c_admin}"}
    )
    assert admin_sess.status_code == 200
    admin_ids = {item["session_id"] for item in admin_sess.json()["items"]}
    assert mini_item["session_id"] not in admin_ids
    assert iphone_item["session_id"] not in admin_ids


TEMP = Asset("private", "temporary", 10, True, True, True, True, True, True)
NOW = Inventory("a", "private", date(2026, 12, 22), (TEMP,))


def preview(*assets, budget=None):
    return retention_preview("a", RetentionSource(replace(NOW, assets=assets, cache_budget=budget)))


def test_retention_protection():
    assert preview(TEMP)["temporary_candidate_bytes"] == 10
    for key in (
        "owner_verified",
        "unreferenced",
        "idle",
        "completed",
        "rebuildable",
        "policy_allows",
    ):
        for value in (False, None, 1):
            assert preview(replace(TEMP, **{key: value}))["protected_bytes"] == 10
    for kind in ("original", "report", "history", "unknown", "log", "failure", "dataset"):
        assert preview(replace(TEMP, kind=kind))["protected_bytes"] == 10


def test_retention_budget():
    cache = replace(TEMP, key="cache", kind="cache")
    for limit in (None, 10, 11):
        assert preview(cache, budget=limit)["protected_bytes"] == 10
    result = preview(cache, TEMP, replace(cache, key="index", kind="index"), budget=9)
    assert result["cache_excess_bytes"] == 1 and result["review_bytes"] == 20
    assert result["temporary_candidate_bytes"] == 10 and result["protected_bytes"] == 0
    for assets in ((TEMP, TEMP), (replace(TEMP, size=True),), (replace(TEMP, size=-1),)):
        with pytest.raises(ValueError):
            preview(*assets)


def test_retention_history():
    old = replace(NOW, day=NOW.day - timedelta(days=7), assets=(replace(TEMP, size=13),))
    empty = replace(NOW, day=NOW.day - timedelta(days=90), assets=())
    assert retention_preview("a", RetentionSource(NOW, (old, empty)))["growth_bytes"] == {
        "7": -3,
        "30": None,
        "90": 10,
    }
    for row in (replace(old, tenant_id="b"), replace(old, scope="else")):
        with pytest.raises(PermissionError):
            retention_preview("a", RetentionSource(NOW, (row,)))
    with pytest.raises(ValueError):
        retention_preview("a", RetentionSource(NOW, (old, old)))


def test_retention_projection(tmp_path):
    root = tmp_path / "private"
    cache = root / "market-cache" / "private"
    report = root / "report-projects" / "private"
    for p in (cache, report):
        p.parent.mkdir(parents=True)
        p.write_bytes(b"keep")
    ops = storage_projection(SimpleNamespace(store=SimpleNamespace(root=root)))
    assert ops["cleanable"]["reclaimable_bytes"] == 4
    usage = {
        "originals_bytes": 5,
        "partitions_bytes": 0,
        "catalog_bytes": 1,
        "staging_bytes": 2,
        "total_bytes": 8,
    }
    source = RetentionSource(replace(NOW, assets=()), operations=ops, disk_usage=usage)
    result = retention_preview("a", source)
    assert result["estimates"]["operations"]["report_projects"] == 4
    assert result["estimates"]["warehouse"]["staging_bytes"] == 2
    assert result["temporary_candidate_bytes"] == 0 and "private" not in json.dumps(result)
    assert cache.read_bytes() == report.read_bytes() == b"keep"
    with pytest.raises(ValueError):
        retention_preview("a", replace(source, disk_usage={**usage, "total_bytes": 0}))


def test_retention_route():
    app = FastAPI()
    app.include_router(retention_router)
    user = Account("a", "private", "user", True)

    @app.middleware("http")
    async def auth(request, call_next):
        request.state.user = user
        return await call_next(request)

    read = AsyncMock(
        side_effect=[
            RetentionSource(NOW),
            PermissionError("private"),
            RetentionSource(replace(NOW, tenant_id="b")),
            None,
        ]
    )
    app.state.system_retention_source = read
    url = "/api/server/system/retention"
    headers = {"X-RWB-Page-User": "a"}
    with TestClient(app) as client:
        assert client.get(url, headers=headers).status_code == 403
        user = replace(user, role="admin")
        assert client.get(url).status_code == 401
        assert client.get(url + "?rwb_user=b&rwb_user=a", headers=headers).status_code == 401
        assert client.get(url, headers=list(headers.items()) * 2).status_code == 401
        read.assert_not_awaited()
        for code in (200, 403, 403, 503):
            response = client.get(url, headers=headers)
            assert response.status_code == code and response.headers["cache-control"] == "no-store"
            assert "private" not in response.text
        assert client.post(url, headers=headers).status_code == 405
    assert read.await_count == 4


def test_retention_authenticated_gateway(server):
    browser, _, pool, (admin, _, _), forwarded = server
    url = "/api/server/system/retention"
    assert browser.get(url).status_code == 401
    assert login(browser).status_code == 200
    assert browser.get(url).status_code == 403
    assert login(browser, "admin", "a safe admin password").status_code == 200
    assert browser.get(url).status_code == 503
    read = AsyncMock(return_value=RetentionSource(replace(NOW, tenant_id=admin.id)))
    browser.app.state.system_retention_source = read
    response = browser.get(url)
    assert response.status_code == 200 and response.json()["temporary_candidate_bytes"] == 10
    assert response.headers["cache-control"] == "no-store"
    read.assert_awaited_once_with(admin.id)
    assert not pool.users and not forwarded


def test_retention_gateway_session_revoked(server):
    browser, accounts, pool, (admin, _, _), forwarded = server
    assert login(browser, "admin", "a safe admin password").status_code == 200

    async def read(user_id):
        assert user_id == admin.id
        accounts.revoke_all_sessions(user_id)
        return RetentionSource(replace(NOW, tenant_id=user_id))

    browser.app.state.system_retention_source = read
    response = browser.get("/api/server/system/retention")
    assert response.status_code == 401 and "inventory_bytes" not in response.text
    assert not pool.users and not forwarded


def test_retention_gateway_password_change(server):
    browser, accounts, _, (admin, _, _), _ = server
    assert login(browser, "admin", "a safe admin password").status_code == 200

    async def read(user_id):
        accounts.update_user_governance(user_id, must_change_password=True)
        return RetentionSource(replace(NOW, tenant_id=user_id))

    source = AsyncMock(side_effect=read)
    browser.app.state.system_retention_source = source
    for _ in range(2):
        response = browser.get("/api/server/system/retention")
        assert response.status_code == 403 and "inventory_bytes" not in response.text
    source.assert_awaited_once_with(admin.id)


def test_retention_gateway_disabled(server):
    browser, accounts, _, _, _ = server
    accounts.create_user("second", "a safe secondary password", role="admin")
    assert login(browser, "admin", "a safe admin password").status_code == 200

    async def read(user_id):
        accounts.set_enabled(user_id, False)
        return RetentionSource(replace(NOW, tenant_id=user_id))

    browser.app.state.system_retention_source = read
    response = browser.get("/api/server/system/retention")
    assert response.status_code == 401 and "inventory_bytes" not in response.text


def test_retention_gateway_admin_role_changed(server, monkeypatch):
    browser, accounts, _, _, _ = server
    assert login(browser, "admin", "a safe admin password").status_code == 200
    authenticate = accounts.authenticate

    async def read(user_id):
        def demoted(token, **kwargs):
            return replace(authenticate(token, **kwargs), role="user")

        monkeypatch.setattr(accounts, "authenticate", demoted)
        return RetentionSource(replace(NOW, tenant_id=user_id))

    browser.app.state.system_retention_source = read
    response = browser.get("/api/server/system/retention")
    assert response.status_code == 401 and "inventory_bytes" not in response.text


def test_retention_gateway_cached_estimate(server, tmp_path, monkeypatch):
    from app.research_web.multiuser import quota

    browser, accounts, pool, (admin, alice, _), forwarded = server
    pool.root = tmp_path
    tracker = browser.app.state.quota_tracker
    url = "/api/server/system/retention"
    assert login(browser, "admin", "a safe admin password").status_code == 200
    accounts.update_user_governance(admin.id, quota_bytes=100 * 1024**2)

    def forbid_scan(root):
        pytest.fail("preview must not scan storage")

    def prime(user_id, size):
        with monkeypatch.context() as context:
            context.setattr(quota, "_scan_directory_bytes", lambda root: size)
            tracker.get_used_bytes(user_id, pool, use_cache=False)

    monkeypatch.setattr(quota, "_scan_directory_bytes", forbid_scan)
    prime(alice.id, 999)
    assert browser.get(url).status_code == 503
    prime(admin.id, 0)
    assert browser.get(url).status_code == 503
    prime(admin.id, 123)
    response = browser.get(url)
    assert response.status_code == 200
    data = response.json()
    assert data["estimates"]["account"] == {
        "storage_used_bytes": 123,
        "storage_quota_bytes": 100 * 1024**2,
    }
    assert data["inventory_bytes"] is None and data["temporary_candidate_bytes"] is None
    assert all(value is None for value in data["growth_bytes"].values())
    assert admin.id not in response.text and str(tmp_path) not in response.text
    pool.root = tmp_path / "other"
    assert browser.get(url).status_code == 503
    pool.root = tmp_path
    browser.app.state.system_retention_source = AsyncMock(return_value=None)
    assert browser.get(url).status_code == 503
    browser.app.state.system_retention_source = AsyncMock(side_effect=PermissionError)
    assert browser.get(url).status_code == 403
    del browser.app.state.system_retention_source
    with monkeypatch.context() as clock:
        clock.setattr(quota, "time", SimpleNamespace(monotonic=lambda: float("inf")))
        assert browser.get(url).status_code == 503
    assert not pool.users and not forwarded


def test_gateway_system_diagnostics(server):
    browser, accounts, _, (_, alice, _), forwarded = server
    url = "/api/server/system/diagnostics"
    assert browser.get(url).status_code == 401
    assert login(browser).status_code == 200
    assert browser.get(url).status_code == 403
    assert login(browser, "admin", "a safe admin password").status_code == 200
    assert browser.get(url, headers={"X-RWB-Page-User": alice.id}).status_code == 401
    assert browser.get(url, params={"rwb_user": alice.id}).status_code == 401
    result = browser.get(url)
    assert result.status_code == 200
    assert "no-store" in result.headers["cache-control"]
    assert {"environment", "storage", "business"} <= set(result.json()["unknown"])
    admin_id = accounts.authenticate(browser.cookies["rwb_session"]).id
    assert browser.get(url, params={"rwb_user": [alice.id, admin_id]}).status_code == 401
    headers = [("X-RWB-Page-User", admin_id), ("X-RWB-Page-User", alice.id)]
    assert browser.get(url, headers=headers).status_code == 401

    async def require_change(user_id):
        accounts.update_user_governance(user_id, must_change_password=True)
        return {"environment": "production"}

    browser.app.state.system_snapshot = require_change
    blocked = browser.get(url)
    assert blocked.status_code == 403 and "production" not in blocked.text
    browser.app.state.system_snapshot = AsyncMock()
    assert browser.get(url).status_code == 403
    browser.app.state.system_snapshot.assert_not_awaited()
    accounts.update_user_governance(admin_id, must_change_password=False)

    async def revoke_during_snapshot(user_id):
        accounts.logout(browser.cookies["rwb_session"])
        return {"environment": "production"}

    browser.app.state.system_snapshot = revoke_during_snapshot
    denied = browser.get(url)
    assert denied.status_code == 401 and "production" not in denied.text
    assert browser.get(url).status_code == 401
    assert not forwarded


URL = "/api/server/system/diagnostics"


def test_device_states_require_separate_evidence():
    trusted = {"grant": "approved", "capable": True, "busy": False, "maintenance": False}
    changes = [
        {},
        {"capable": False},
        {"busy": True},
        {},
        {"maintenance": True},
        {"grant": "pending"},
        {"grant": "revoked", "maintenance": True},
        {"grant": None},
        {"busy": 1},
    ]
    devices = [
        {"client_id": str(i), "connected": i != 3, "grant": "approved", "capable": True}
        for i in range(len(changes))
    ]
    result = diagnose(
        {"connected": True, "devices": devices},
        {"assessments": {str(i): trusted | change for i, change in enumerate(changes)}},
    )
    assert [d["state"] for d in result["devices"]] == [
        "available",
        "restricted",
        "busy",
        "offline",
        "maintenance",
        "pending",
        "revoked",
        "unknown",
        "unknown",
    ]
    assert diagnose({"devices": devices}, {})["devices"][0]["state"] == "unknown"


def test_zones_require_identity_before_reporting_capacity():
    base = {"free_bytes": 3, "reserve_bytes": 4, "mounted": True, "identity_verified": True}
    zones = diagnose(
        {},
        {
            "storage": {
                "cache": base,
                "warehouse": base | {"mounted": False},
                "core": base | {"identity_verified": False},
                "logs": base | {"identity_verified": 1},
                "backup": base | {"free_bytes": 4},
            }
        },
    )["storage"]
    assert zones["cache"] == {"state": "low_space", "free_bytes": 3}
    assert zones["warehouse"] == {"state": "offline", "free_bytes": None}
    assert zones["core"] == {"state": "mismatch", "free_bytes": None}
    assert zones["logs"]["state"] == "unknown"
    assert zones["backup"]["state"] == "verified"


def test_explicit_dependencies_only_and_unknown_is_not_failure():
    result = diagnose(
        {"connected": False},
        {
            "services": {"scheduler": {"ready": False}},
            "business": {
                "dataset": {
                    "state": "delayed",
                    "count": 36,
                    "depends_on": ["bridge", "service.connector"],
                },
                "report": {"state": "waiting", "depends_on": ["service.scheduler"]},
                "history": {"state": "accessible", "depends_on": []},
            },
        },
    )
    assert result["health"] == "attention"
    assert result["impact"][0] == {
        "kind": "dataset",
        "count": 36,
        "observed": "delayed",
        "possible_blockers": ["bridge"],
    }
    assert result["impact"][1]["possible_blockers"] == ["service.scheduler"]
    assert result["impact"][2]["possible_blockers"] == []
    assert "business.dataset" in result["unknown"]
    assert "business.history" not in result["unknown"]


def test_missing_evidence_and_environment():
    assert diagnose({}, {})["health"] == "unknown"
    for env in ("testing", "production", "development", "sandbox"):
        report = diagnose(
            {"connected": True, "devices": [{"client_id": "a", "connected": True}]},
            {
                "environment": env,
                "assessments": {
                    "a": {"grant": "approved", "capable": True, "maintenance": False, "busy": False}
                },
                "storage": {"core": {"mounted": True, "identity_verified": True}},
                "services": {"runtime": {"ready": True}, "web": {"ready": True}},
                "business": {"history": {"state": "accessible", "depends_on": ["storage.core"]}},
            },
        )
        assert report["health"] == "healthy"
        assert report["facts"]["environment"] == env


def test_private_fields_and_malformed_data_never_echo():
    secret = "private.invalid/path?token=hidden"
    report = diagnose(
        {
            "devices": [
                None,
                {
                    "client_id": secret,
                    "device_name": secret,
                    "host_platform": secret,
                    "disk_free_bytes": True,
                },
            ]
        },
        {
            "environment": secret,
            "storage": {secret: {}, "core": []},
            "services": {"web": {"ready": "false", "log": secret}},
            "business": {"report": {"state": secret, "count": False, "depends_on": [[secret]]}},
        },
    )
    assert secret not in json.dumps(report)
    assert report["impact"][0]["count"] is None
    assert report["facts"]["service.web"] == "unknown"


def test_gateway_scope_and_redaction(monkeypatch):
    app = FastAPI()
    broker = LocalDataBridgeBroker()
    state = broker._state_unlocked("current")
    stale = _DeviceBridgeState(client_id="private-name", connected=True, last_seen_monotonic=-1000)
    prune = Mock(side_effect=AssertionError("must not prune"))
    monkeypatch.setattr(broker, "_prune_expired_unlocked", prune)
    state.active_personal_client_id = stale.client_id
    state.devices[stale.client_id] = stale
    app.state.data_bridge = broker
    snapshot = AsyncMock(return_value={"environment": "testing"})
    app.state.system_snapshot = snapshot
    app.include_router(router)

    @app.middleware("http")
    async def session(request, call_next):
        role = request.headers.get("x-test-role")
        request.state.user = SimpleNamespace(id="current", role=role) if role else None
        return await call_next(request)

    with asyncio.Runner() as runner, TestClient(app) as client:
        job = _PendingJob("pending", {"capability": "fixture"}, runner.get_loop().create_future())
        stale.queue.append(job)
        before = vars(stale).copy()
        assert client.get(URL).status_code == 401
        assert client.get(URL, headers={"x-test-role": "member"}).status_code == 403
        assert (
            client.get(URL + "?rwb_user=other", headers={"x-test-role": "admin"}).status_code == 401
        )
        snapshot.assert_not_awaited()
        assert client.post(URL).status_code == 405
        response = client.get(URL + "?user_id=other", headers={"x-test-role": "admin"})
        assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
        assert "private-name" not in response.text
        assert response.json()["devices"][0]["state"] == "offline"
        repeat = client.get(URL, headers={"x-test-role": "admin"})
        assert repeat.json() == response.json()
        prune.assert_not_called()
        assert vars(stale) == before and state.devices[stale.client_id] is stale
        assert state.active_personal_client_id == stale.client_id
        assert list(stale.queue) == [job] and not stale.in_flight
        assert (
            not job.future.done() and not job.confirmed and job.query == {"capability": "fixture"}
        )
        assert set(broker._users) == {"current"}
        assert snapshot.await_args_list == [call("current"), call("current")]
        snapshot.side_effect = OSError("private-name")
        error = client.get(URL, headers={"x-test-role": "admin"})
        assert error.status_code == 503 and error.json() == {"code": "diagnostics_unavailable"}


def test_business_device_link_survives_reordering_and_rejects_ambiguity():
    device = {"client_id": "private-client", "connected": True}
    snapshot = {
        "assessments": {"private-client": {"grant": "revoked"}},
        "business": {
            "analysis": {"client_id": "private-client", "state": "waiting", "depends_on": []}
        },
    }
    result = diagnose({"connected": True, "devices": [{}, device]}, snapshot)
    assert result["impact"][0]["possible_blockers"] == ["device.1"]
    assert "private-client" not in json.dumps(result)
    ambiguous = diagnose({"devices": [device, device]}, snapshot)
    assert ambiguous["impact"][0]["possible_blockers"] == []
    assert "business.analysis" in ambiguous["unknown"]
