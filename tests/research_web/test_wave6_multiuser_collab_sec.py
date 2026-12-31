"""Wave 6 Track E tests: Share Links, SSO OAuth2 PKCE, Offboarding, IDOR/409, CSP, and Webhook SSRF."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi.testclient import TestClient

from app.research_web.multiuser.accounts import Account, AccountStore
from app.research_web.multiuser.gateway import create_gateway
from app.research_web.multiuser.gateway_parts.idor_guard import (
    IdorAccessError,
    IdorGuard,
    OptimisticLockConflictError,
    ResourceDescriptor,
    WorkspaceRole,
    extract_expected_version,
    optimistic_conflict_response,
    parse_if_match_version,
    verify_optimistic_lock,
)
from app.research_web.multiuser.share_links import ShareLinkStore
from app.research_web.multiuser.sso_oauth import (
    ExternalIdentity,
    SsoStateStore,
    parse_provider_userinfo,
)
from app.research_web.multiuser.webhook_notify import (
    TeamWebhookNotifier,
    WebhookSecurityError,
    _NoRedirectHandler,
    format_team_card,
    is_blocked_ip,
    mask_webhook_url,
    validate_webhook_url,
)

ORIGIN = "https://rwb.tail123.ts.net"


class _StubPool:
    def __init__(self, primary_user_id: str | None = None) -> None:
        self.primary_user_id = primary_user_id
        self.stopped: list[str] = []

    async def stop(self, user_id: str) -> None:
        self.stopped.append(user_id)

    async def close(self) -> None:
        return None


class _FakeKeyring:
    def __init__(self, secrets_map: dict[tuple[str, str], str]) -> None:
        self._secrets = dict(secrets_map)

    def get_password(self, service: str, account: str) -> str | None:
        return self._secrets.get((service, account))


def _make_gateway(tmp_path: Path, *, with_primary: bool = True):
    store = AccountStore(tmp_path / "accounts")
    admin = store.create_user("admin", "AdminPass#2026", "admin", email="admin@corp.test")
    alice = store.create_user("alice", "AlicePass#2026", "user", email="alice@corp.test")
    bob = store.create_user("bob", "BobPass#2026", "user", email="bob@corp.test")
    pool = _StubPool(primary_user_id=admin.id if with_primary else None)
    upstream = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda req: httpx.Response(200, json={"ok": True}))
    )
    app = create_gateway(store, pool, origin=ORIGIN, upstream=upstream, mcp_enabled=False)
    return app, store, pool, admin, alice, bob


def _login_headers(client: TestClient, username: str, password: str) -> dict[str, str]:
    client.cookies.clear()
    resp = client.post(
        "/api/server/login",
        json={"username": username, "password": password},
        headers={"Origin": ORIGIN},
    )
    assert resp.status_code == 200, resp.text
    cookie = resp.cookies.get("rwb_session")
    assert cookie
    client.cookies.clear()
    return {"Cookie": f"rwb_session={cookie}", "Origin": ORIGIN}


def test_share_links_live_crud_rbac_idor_watermark_and_instant_revoke(tmp_path: Path):
    app, _store, _pool, _admin, alice, bob = _make_gateway(tmp_path)
    clock_now = [1_760_000_000.0]
    app.state.share_links = ShareLinkStore(
        tmp_path / "accounts" / "shared" / "share-links",
        signing_secret="wave6-share-link-test-secret-0123456789",
        clock=lambda: clock_now[0],
    )

    with TestClient(app, base_url=ORIGIN) as client:
        alice_hdr = _login_headers(client, "alice", "AlicePass#2026")
        bob_hdr = _login_headers(client, "bob", "BobPass#2026")
        admin_hdr = _login_headers(client, "admin", "AdminPass#2026")

        # 1. Viewer role cannot create share link (RBAC 403)
        viewer_denied = client.post(
            "/api/server/share-links",
            headers=alice_hdr,
            json={
                "resource_kind": "report",
                "resource_id": "rpt-viewer",
                "workspace_id": "team:research",
                "workspace_role": "viewer",
                "snapshot": {"title": "Denied"},
            },
        )
        assert viewer_denied.status_code == 403
        assert viewer_denied.json()["error"]["code"] == "rbac_forbidden"

        # 2. Cross-user personal resource creation is blocked by IDOR guard (403)
        idor_create = client.post(
            "/api/server/share-links",
            headers=bob_hdr,
            json={
                "resource_kind": "report",
                "resource_id": "rpt-alice-private",
                "workspace_id": f"personal:{alice.id}",
                "owner_id": alice.id,
                "snapshot": {"title": "Stolen"},
            },
        )
        assert idor_create.status_code == 403
        assert idor_create.json()["error"]["code"] == "idor_forbidden"

        # 3. Owner creates HMAC-signed share link with TTL & watermark
        created = client.post(
            "/api/server/share-links",
            headers=alice_hdr,
            json={
                "resource_kind": "report",
                "resource_id": "rpt-2026-q4",
                "snapshot": {"title": "半导体季度复盘", "symbols": ["688981.SH"]},
                "ttl_seconds": 600,
                "watermark_label": "内部投研审阅 · alice",
            },
        )
        assert created.status_code == 201, created.text
        item = created.json()["item"]
        token = item["token"]
        link_id = item["link_id"]
        assert token.startswith("rwbsh1.")
        assert item["read_only"] is True
        assert item["watermark_label"] == "内部投研审阅 · alice"

        # 4. Editor on shared workspace can also create a share link
        app.state.workspace_memberships = {bob.id: {"team:semi": "editor"}}
        editor_created = client.post(
            "/api/server/share-links",
            headers=bob_hdr,
            json={
                "resource_kind": "watchlist",
                "resource_id": "wl-semi",
                "workspace_id": "team:semi",
                "snapshot": {"symbols": ["688981.SH", "002371.SZ"]},
                "ttl_seconds": 600,
            },
        )
        assert editor_created.status_code == 201, editor_created.text

        # 5. Public verification works WITHOUT login cookie (query & path forms)
        pub_q = client.get("/api/server/share-links/verify", params={"token": token})
        assert pub_q.status_code == 200, pub_q.text
        pub_body = pub_q.json()
        assert pub_body["ok"] is True
        assert pub_body["read_only"] is True
        assert pub_body["watermark_label"] == "内部投研审阅 · alice"
        assert pub_body["viewer_watermark"]["label"] == "内部投研审阅 · alice"
        assert pub_body["viewer_watermark"]["read_only"] is True
        assert pub_body["snapshot"]["symbols"] == ["688981.SH"]
        assert pub_q.headers["Cache-Control"] == "no-store"

        pub_path = client.get(f"/api/server/share-links/public/{token}")
        assert pub_path.status_code == 200
        assert pub_path.json()["link_id"] == link_id

        # 6. Tampered token rejected with 403
        tampered = token[:-4] + ("ZZZZ" if not token.endswith("ZZZZ") else "YYYY")
        bad_sig = client.get("/api/server/share-links/verify", params={"token": tampered})
        assert bad_sig.status_code == 403
        assert bad_sig.json()["error"]["code"] == "share_link_signature_invalid"

        # 7. IDOR: Bob cannot list Alice's links, inspect her audit, or revoke her link
        assert (
            client.get(
                "/api/server/share-links",
                headers=bob_hdr,
                params={"created_by": alice.id},
            ).status_code
            == 403
        )
        assert (
            client.get(f"/api/server/share-links/{link_id}/audit", headers=bob_hdr).status_code
            == 403
        )
        assert (
            client.post(f"/api/server/share-links/{link_id}/revoke", headers=bob_hdr).status_code
            == 403
        )

        # 8. Alice lists own links & revokes immediately -> verify immediately returns 403
        listed = client.get("/api/server/share-links", headers=alice_hdr)
        assert listed.status_code == 200
        assert [row["link_id"] for row in listed.json()["items"]] == [link_id]

        revoked = client.post(
            f"/api/server/share-links/{link_id}/revoke",
            headers=alice_hdr,
            json={"reason": "manual_close"},
        )
        assert revoked.status_code == 200
        assert revoked.json()["revoked"] is True

        after_revoke = client.get("/api/server/share-links/verify", params={"token": token})
        assert after_revoke.status_code == 403
        assert after_revoke.json()["error"]["code"] == "share_link_revoked"

        # 9. Audit hits accessible to owner & admin
        audit_resp = client.get(f"/api/server/share-links/{link_id}/audit", headers=admin_hdr)
        assert audit_resp.status_code == 200
        outcomes = [hit["outcome"] for hit in audit_resp.json()["items"]]
        assert {"created", "allowed", "invalid_signature", "revoked_by_actor", "revoked"}.issubset(
            set(outcomes)
        )

        # 10. Expiry enforcement on active link
        bob_token = editor_created.json()["item"]["token"]
        clock_now[0] += 601.0
        expired = client.get("/api/server/share-links/verify", params={"token": bob_token})
        assert expired.status_code == 410
        assert expired.json()["error"]["code"] == "share_link_expired"


def test_sso_oauth2_pkce_live_endpoints_and_safe_defaults(tmp_path: Path):
    app, _store, _pool, _admin, alice, _bob = _make_gateway(tmp_path)
    app.state.sso_environ = {}
    app.state.sso_state_store = SsoStateStore(ttl_seconds=300)

    with TestClient(app, base_url=ORIGIN) as client:
        # 1. Safe disabled/unconfigured default when secrets absent
        providers_resp = client.get("/api/server/sso/providers")
        assert providers_resp.status_code == 200
        body = providers_resp.json()
        assert body["enabled"] is False
        by_id = {p["provider_id"]: p for p in body["providers"]}
        assert {"feishu", "dingtalk", "wecom", "oidc"}.issubset(by_id.keys())
        for pid in ("feishu", "dingtalk", "wecom"):
            assert by_id[pid]["configured"] is False
            auth_unconf = client.get(f"/api/server/sso/{pid}/authorize")
            assert auth_unconf.status_code == 503
            assert auth_unconf.json()["error"]["code"] == "sso_not_configured"

        # 2. Configure Feishu / DingTalk / WeCom via keyring (never hardcoded)
        app.state.sso_keyring = _FakeKeyring(
            {
                ("research-workbench-sso", "feishu:client_id"): "cli_feishu_live",
                ("research-workbench-sso", "feishu:client_secret"): "sec_feishu_never_leak",
                ("research-workbench-sso", "dingtalk:client_id"): "cli_dingtalk_live",
                ("research-workbench-sso", "dingtalk:client_secret"): "sec_dingtalk_never_leak",
                ("research-workbench-sso", "wecom:client_id"): "cli_wecom_live",
                ("research-workbench-sso", "wecom:client_secret"): "sec_wecom_never_leak",
            }
        )
        enabled_resp = client.get("/api/server/sso/providers")
        assert enabled_resp.status_code == 200
        assert enabled_resp.json()["enabled"] is True
        assert "sec_feishu_never_leak" not in enabled_resp.text

        # 3. Authorize emits PKCE S256 & never leaks client_secret or code_verifier
        for pid in ("feishu", "dingtalk", "wecom"):
            auth_resp = client.get(
                f"/api/server/sso/{pid}/authorize",
                params={"return_to": "/reports"},
            )
            assert auth_resp.status_code == 200, auth_resp.text
            payload = auth_resp.json()
            assert payload["code_challenge_method"] == "S256"
            assert "code_verifier" not in payload
            assert "never_leak" not in auth_resp.text
            qs = parse_qs(urlparse(payload["authorize_url"]).query)
            assert qs["code_challenge_method"] == ["S256"]
            assert qs["code_challenge"] == [payload["code_challenge"]]
            assert qs["state"] == [payload["state"]]

        # Redirect mode returns 302
        redir = client.get(
            "/api/server/sso/feishu/authorize",
            params={"redirect": "true", "return_to": "/reports"},
            follow_redirects=False,
        )
        assert redir.status_code == 302
        assert redir.headers["location"].startswith("https://open.feishu.cn/")

        # 4. Full PKCE callback flow for Feishu -> issues valid rwb_session cookie
        auth_data = client.get(
            "/api/server/sso/feishu/authorize",
            params={"return_to": "/reports"},
        ).json()
        observed_verifiers: list[str] = []

        def _fake_resolver(spec, code, state_rec, cid, csec):
            assert cid == "cli_feishu_live"
            assert csec == "sec_feishu_never_leak"
            assert code == "auth_code_xyz"
            observed_verifiers.append(state_rec.code_verifier)
            return ExternalIdentity(
                provider_id=spec.provider_id,
                subject="fs_uid_alice_001",
                email="alice@corp.test",
                display_name="Alice",
                email_verified=True,
            )

        app.state.sso_identity_resolver = _fake_resolver
        cb = client.get(
            "/api/server/sso/feishu/callback",
            params={"code": "auth_code_xyz", "state": auth_data["state"]},
            headers={
                "Sec-Fetch-Site": "cross-site",
                "Sec-Fetch-Mode": "navigate",
                "Sec-Fetch-Dest": "document",
            },
        )
        assert cb.status_code == 200, cb.text
        cb_json = cb.json()
        assert cb_json["ok"] is True
        assert cb_json["authenticated"] is True
        assert cb_json["status"] == "linked"
        assert cb_json["matched_by"] == "verified_email"
        assert cb_json["user"]["id"] == alice.id
        assert len(observed_verifiers) == 1 and len(observed_verifiers[0]) >= 43
        sso_cookie = cb.cookies.get("rwb_session")
        assert sso_cookie

        # Session cookie minted by SSO works on /api/server/me
        me_resp = client.get("/api/server/me", headers={"Cookie": f"rwb_session={sso_cookie}"})
        assert me_resp.status_code == 200
        assert me_resp.json()["user"]["username"] == "alice"

        # 5. Replaying single-use state fails with 403
        replay = client.get(
            "/api/server/sso/feishu/callback",
            params={"code": "auth_code_xyz", "state": auth_data["state"]},
        )
        assert replay.status_code == 403
        assert replay.json()["error"]["code"] == "sso_state_invalid"

        # 6. Cross-provider state swap fails with 403
        feishu_auth2 = client.get("/api/server/sso/feishu/authorize").json()
        swap = client.get(
            "/api/server/sso/dingtalk/callback",
            params={"code": "auth_code_xyz", "state": feishu_auth2["state"]},
        )
        assert swap.status_code == 403
        assert swap.json()["error"]["code"] == "sso_state_mismatch"

        # 7. Unmatched external user with auto_provision=False returns 202 and sets NO cookie
        app.state.sso_auto_provision = False
        app.state.sso_identity_resolver = lambda spec, code, sr, cid, csec: ExternalIdentity(
            provider_id=spec.provider_id,
            subject="unknown_sub_999",
            email="stranger@other.test",
            email_verified=True,
        )
        dt_auth = client.get("/api/server/sso/dingtalk/authorize").json()
        pending = client.post(
            "/api/server/sso/dingtalk/callback",
            headers={"Origin": ORIGIN},
            json={"code": "dt_code_1", "state": dt_auth["state"]},
        )
        assert pending.status_code == 202
        assert pending.json()["authenticated"] is False
        assert pending.json()["status"] == "provision_pending"
        assert "rwb_session" not in pending.cookies

    # Verify provider userinfo normalization helper
    feishu_id = parse_provider_userinfo(
        "feishu", {"data": {"union_id": "on_123", "email": "a@b.cn", "name": "张三"}}
    )
    assert feishu_id.subject == "on_123" and feishu_id.email == "a@b.cn"
    ding_id = parse_provider_userinfo("dingtalk", {"unionId": "dt_456", "nick": "李四"})
    assert ding_id.subject == "dt_456" and ding_id.display_name == "李四"
    wecom_id = parse_provider_userinfo("wecom", {"UserId": "wc_789", "biz_mail": "c@d.cn"})
    assert wecom_id.subject == "wc_789" and wecom_id.email == "c@d.cn"


def test_account_offboarding_workflow_disables_revokes_transfers_and_audits(tmp_path: Path):
    app, store, pool, admin, alice, bob = _make_gateway(tmp_path)

    with TestClient(app, base_url=ORIGIN) as client:
        admin_hdr = _login_headers(client, "admin", "AdminPass#2026")
        alice_hdr = _login_headers(client, "alice", "AlicePass#2026")

        # Alice creates a share link and publishes a team report
        sh = client.post(
            "/api/server/share-links",
            headers=alice_hdr,
            json={
                "resource_kind": "report",
                "resource_id": "rpt-alice-handover",
                "snapshot": {"title": "Alice Research"},
                "ttl_seconds": 3600,
            },
        )
        assert sh.status_code == 201
        alice_token = sh.json()["item"]["token"]
        assert (
            client.get("/api/server/share-links/verify", params={"token": alice_token}).status_code
            == 200
        )

        rep = client.post(
            "/api/server/team-reports",
            headers=alice_hdr,
            json={
                "title": "Alice Macro Memo",
                "summary": "Q4 memo",
                "kind": "markdown",
                "content": "# Macro Memo",
            },
        )
        assert rep.status_code == 201
        report_id = rep.json()["item"]["id"]

        # Non-admin cannot offboard
        denied = client.post(
            f"/api/server/users/{alice.id}/offboard",
            headers=alice_hdr,
            json={"successor_user_id": bob.id, "reason": "unauthorized"},
        )
        assert denied.status_code == 403

        # Primary/self offboard rejected with 409
        self_off = client.post(
            f"/api/server/users/{admin.id}/offboard",
            headers=admin_hdr,
            json={"successor_user_id": bob.id, "reason": "oops"},
        )
        assert self_off.status_code == 409

        # Admin offboards Alice -> transfers private ownership metadata to Bob
        off = client.post(
            f"/api/server/users/{alice.id}/offboard",
            headers=admin_hdr,
            json={"successor_user_id": bob.id, "reason": "employee_departure"},
        )
        assert off.status_code == 200, off.text
        data = off.json()
        assert data["ok"] is True
        assert data["account"]["enabled"] is False
        assert data["revoked_sessions"] >= 1
        assert data["revoked_share_links"]["revoked_count"] == 1
        assert alice.id in pool.stopped
        assert data["audit"]["action"] == "account.offboard"
        assert data["audit"]["actor_id"] == admin.id
        custom_handover = data["handover"]["custom_handover"]
        assert custom_handover["from_user_id"] == alice.id
        assert custom_handover["to_user_id"] == bob.id
        assert report_id in custom_handover["transferred_report_ids"]

        # Verify ownership transfer manifest written to disk
        ledger = store.root / "shared" / "ownership_transfers.jsonl"
        assert ledger.is_file()
        records = [
            json.loads(line) for line in ledger.read_text(encoding="utf-8").splitlines() if line
        ]
        assert records[-1]["to_user_id"] == bob.id
        assert records[-1]["private_workspace_owner_transfer"]["successor_owner_id"] == bob.id

        # Alice's existing session is revoked immediately
        assert client.get("/api/server/me", headers=alice_hdr).status_code == 401
        # Alice's share link is revoked immediately
        revoked_check = client.get("/api/server/share-links/verify", params={"token": alice_token})
        assert revoked_check.status_code == 403
        assert revoked_check.json()["error"]["code"] == "share_link_revoked"

        # Immutable audit log is retrievable via admin endpoint
        audit_log = client.get(f"/api/server/users/{alice.id}/audit-log", headers=admin_hdr)
        assert audit_log.status_code == 200
        entries = audit_log.json()["items"]
        assert any(e["action"] == "account.offboard" and e["actor_id"] == admin.id for e in entries)


def test_idor_guard_3hop_rbac_and_optimistic_lock_409(tmp_path: Path):
    alice = Account(id="u-alice", username="alice", role="user", enabled=True)
    bob = Account(id="u-bob", username="bob", role="user", enabled=True)
    admin = Account(id="u-admin", username="admin", role="admin", enabled=True)
    disabled = Account(id="u-off", username="off", role="user", enabled=False)

    alice_res = ResourceDescriptor(
        resource_kind="note",
        resource_id="n-1",
        workspace_id="personal:u-alice",
        owner_id="u-alice",
    )
    # Owner allowed full actions
    assert (
        IdorGuard.authorize(user=alice, resource=alice_res, action="delete").effective_role
        is WorkspaceRole.OWNER
    )
    # Admin allowed oversight
    assert (
        IdorGuard.authorize(user=admin, resource=alice_res, action="read").effective_role
        is WorkspaceRole.OWNER
    )
    # Cross-user IDOR denied
    with pytest.raises(IdorAccessError) as exc_idor:
        IdorGuard.authorize(user=bob, resource=alice_res, action="read")
    assert exc_idor.value.status == 403 and exc_idor.value.code == "idor_forbidden"
    # Workspace mismatch denied
    with pytest.raises(IdorAccessError) as exc_ws:
        IdorGuard.authorize(
            user=alice,
            resource=alice_res,
            action="read",
            expected_workspace_id="personal:u-bob",
        )
    assert exc_ws.value.code == "workspace_resource_mismatch"
    # Disabled account denied
    with pytest.raises(IdorAccessError) as exc_dis:
        IdorGuard.authorize(user=disabled, resource=alice_res, action="read")
    assert exc_dis.value.code == "account_disabled"
    # Unauthenticated returns 401
    with pytest.raises(IdorAccessError) as exc_unauth:
        IdorGuard.authorize(user=None, resource=alice_res, action="read")
    assert exc_unauth.value.status == 401

    # Group workspace RBAC: Editor can edit, cannot delete; Viewer can read, cannot edit
    team_res = ResourceDescriptor(
        resource_kind="watchlist",
        resource_id="wl-1",
        workspace_id="team:macro",
        allowed_groups=("macro",),
    )
    assert (
        IdorGuard.authorize(
            user=bob,
            resource=team_res,
            action="edit",
            workspace_memberships={"team:macro": "editor"},
        ).effective_role
        is WorkspaceRole.EDITOR
    )
    with pytest.raises(IdorAccessError) as exc_del:
        IdorGuard.authorize(
            user=bob,
            resource=team_res,
            action="delete",
            workspace_memberships={"team:macro": "editor"},
        )
    assert exc_del.value.code == "rbac_forbidden"
    assert IdorGuard.authorize(
        user=bob, resource=team_res, action="read", user_group="macro"
    ).allowed
    with pytest.raises(IdorAccessError) as exc_grp:
        IdorGuard.authorize(user=bob, resource=team_res, action="read", user_group="consumer")
    assert exc_grp.value.code == "workspace_access_denied"

    # Optimistic lock parsing & 409 response structure
    assert parse_if_match_version('"4"') == 4
    assert parse_if_match_version('W/"7"') == 7
    assert parse_if_match_version("*") is None
    with pytest.raises(OptimisticLockConflictError) as exc_conflict:
        verify_optimistic_lock(current_version=5, if_match='"3"', resource="watchlist:wl-1")
    resp_409 = optimistic_conflict_response(exc_conflict.value)
    assert resp_409.status_code == 409
    assert resp_409.headers["ETag"] == '"5"'
    body_409 = json.loads(bytes(resp_409.body).decode("utf-8"))
    assert body_409["error"]["code"] == "version_conflict"
    assert body_409["error"]["server_version"] == 5
    assert body_409["error"]["expected_version"] == 3
    with pytest.raises(OptimisticLockConflictError):
        extract_expected_version(if_match='"2"', body_version=3, current_version=2)

    # Live gateway optimistic-lock 409 on team watchlists
    app, _store, _pool, _admin, _alice, _bob = _make_gateway(tmp_path)
    with TestClient(app, base_url=ORIGIN) as client:
        admin_hdr = _login_headers(client, "admin", "AdminPass#2026")
        cr = client.post(
            "/api/server/team-watchlists",
            headers=admin_hdr,
            json={"name": "Core AI", "symbols": ["688981.SH"]},
        )
        assert cr.status_code == 201
        assert cr.headers["ETag"] == '"1"'
        pool_id = cr.json()["item"]["id"]
        assert cr.json()["item"]["version"] == 1

        ok_patch = client.patch(
            f"/api/server/team-watchlists/{pool_id}",
            headers={**admin_hdr, "If-Match": '"1"'},
            json={"name": "Core AI v2"},
        )
        assert ok_patch.status_code == 200
        assert ok_patch.headers["ETag"] == '"2"'
        assert ok_patch.json()["item"]["version"] == 2

        stale_patch = client.patch(
            f"/api/server/team-watchlists/{pool_id}",
            headers={**admin_hdr, "If-Match": '"1"'},
            json={"name": "Stale Overwrite"},
        )
        assert stale_patch.status_code == 409
        assert stale_patch.headers["ETag"] == '"2"'
        err = stale_patch.json()["error"]
        assert err["code"] == "version_conflict"
        assert err["current_version"] == 2
        assert err["server_version"] == 2
        assert err["expected_version"] == 1
        assert err["server_etag"] == '"2"'


def test_strict_security_headers_and_csp_hardening(tmp_path: Path):
    app, _store, _pool, _admin, _alice, _bob = _make_gateway(tmp_path)
    with TestClient(app, base_url=ORIGIN) as client:
        # Standard API endpoints receive hardened CSP + strict-origin-when-cross-origin + nosniff
        for path in ("/api/server/health", "/api/server/sso/providers"):
            resp = client.get(path)
            assert resp.status_code == 200
            assert resp.headers["X-Content-Type-Options"] == "nosniff"
            assert resp.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
            csp = resp.headers["Content-Security-Policy"]
            assert "default-src 'self'" in csp
            assert "object-src 'none'" in csp
            assert "frame-ancestors 'self'" in csp
            assert "base-uri 'self'" in csp
            assert resp.headers.get("X-Request-Id")

        # /auth preserves strictest login protection (no-referrer + frame-ancestors 'none' + base-uri 'self')
        auth_resp = client.get("/auth")
        assert auth_resp.status_code == 200
        assert auth_resp.headers["X-Content-Type-Options"] == "nosniff"
        assert auth_resp.headers["Referrer-Policy"] == "no-referrer"
        auth_csp = auth_resp.headers["Content-Security-Policy"]
        assert "default-src 'self'" in auth_csp
        assert "object-src 'none'" in auth_csp
        assert "frame-ancestors 'none'" in auth_csp
        assert "base-uri 'self'" in auth_csp


def test_webhook_ssrf_guard_card_formatting_and_live_dispatch(tmp_path: Path):
    # 1. All private/loopback/link-local/metadata/ULA/IPv4-mapped/non-http(s) targets blocked
    blocked_urls = [
        "http://127.0.0.1/hook",
        "http://127.0.0.5:8080/hook",
        "http://10.0.0.1/internal",
        "http://10.255.255.10/internal",
        "http://169.254.169.254/latest/meta-data/",
        "http://172.16.0.1/internal",
        "http://192.168.1.10/internal",
        "http://100.64.0.1/tailscale",
        "http://0.0.0.0/hook",
        "http://[::1]/hook",
        "http://[fc00::1]/hook",
        "http://[fd12:3456::1]/hook",
        "http://[fe80::1]/hook",
        "http://[::ffff:127.0.0.1]/hook",
        "http://[::ffff:169.254.169.254]/latest/meta-data/",
        "http://2130706433/decimal-loopback",
        "http://localhost/hook",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://service.internal/hook",
        "file:///etc/passwd",
        "gopher://127.0.0.1:6379/_INFO",
        "ftp://hooks.example.com/file",
        "javascript:alert(1)",
        "https://user:pass@open.feishu.cn/hook",
    ]
    for bad in blocked_urls:
        with pytest.raises(WebhookSecurityError):
            validate_webhook_url(bad, resolve_dns=False)

    assert is_blocked_ip("127.0.0.1") is True
    assert is_blocked_ip("10.1.2.3") is True
    assert is_blocked_ip("169.254.169.254") is True
    assert is_blocked_ip("::1") is True
    assert is_blocked_ip("fc00::1") is True
    assert is_blocked_ip("::ffff:169.254.169.254") is True
    assert is_blocked_ip("93.184.216.34") is False

    # 2. DNS resolution returning a private/metadata IP is blocked before dispatch
    sent_calls: list[tuple[str, dict[str, Any]]] = []

    def _record_rebind_send(url: str, payload: dict[str, Any], timeout: float) -> tuple[bool, str]:
        sent_calls.append((url, payload))
        return True, "http_200"

    rebind_notifier = TeamWebhookNotifier(
        sender=_record_rebind_send,
        resolver=lambda host, port: ["93.184.216.34", "169.254.169.254"],
    )
    with pytest.raises(WebhookSecurityError) as exc_dns:
        rebind_notifier.dispatch(
            webhook_url="https://rebind.attacker.example/hook",
            provider="feishu",
            title="Should Block",
            summary="Must never send",
        )
    assert exc_dns.value.code == "webhook_ssrf_blocked"
    assert sent_calls == []

    # 3. Redirect handler refuses 3xx pivots
    handler = _NoRedirectHandler()
    with pytest.raises(WebhookSecurityError) as exc_redir:
        handler.redirect_request(None, None, 302, "Found", {}, "http://169.254.169.254/")
    assert exc_redir.value.code == "webhook_redirect_blocked"

    # 4. Card formatting for Feishu, DingTalk, WeCom, generic webhook + URL masking
    feishu_card = format_team_card(
        "feishu",
        title="周报已发布",
        summary="消费行业深度已入库",
        actor="alice",
        resource="report:rpt-1",
        fields={"板块": "食品饮料"},
        action_url="https://rwb.example.test/reports/rpt-1",
        severity="success",
    )
    assert feishu_card["msg_type"] == "interactive"
    assert feishu_card["card"]["header"]["template"] == "green"

    ding_card = format_team_card(
        "dingtalk",
        title="周报已发布",
        summary="消费行业深度已入库",
        action_url="https://rwb.example.test/reports/rpt-1",
    )
    assert ding_card["msgtype"] == "actionCard"
    assert ding_card["actionCard"]["singleURL"] == "https://rwb.example.test/reports/rpt-1"

    wecom_card = format_team_card("wecom", title="周报已发布", summary="消费行业深度已入库")
    assert wecom_card["msgtype"] == "markdown"
    assert "周报已发布" in wecom_card["markdown"]["content"]

    masked = mask_webhook_url(
        "https://open.feishu.cn/open-apis/bot/v2/hook/secret-token-abcdef9876"
    )
    assert "secret-token-abc" not in masked

    # 5. Live gateway dispatch route + admin alert config SSRF defense
    app, _store, _pool, _admin, _alice, _bob = _make_gateway(tmp_path)
    dispatched: list[tuple[str, dict[str, Any]]] = []

    def _record_live_send(url: str, payload: dict[str, Any], timeout: float) -> tuple[bool, str]:
        dispatched.append((url, payload))
        return True, "http_200"

    app.state.team_webhook_notifier = TeamWebhookNotifier(
        sender=_record_live_send,
        resolver=lambda host, port: ["93.184.216.34"],
    )

    with TestClient(app, base_url=ORIGIN) as client:
        admin_hdr = _login_headers(client, "admin", "AdminPass#2026")
        alice_hdr = _login_headers(client, "alice", "AlicePass#2026")

        # SSRF blocked on team notifications route
        ssrf_resp = client.post(
            "/api/server/team-notifications/dispatch",
            headers=alice_hdr,
            json={
                "provider": "feishu",
                "webhook_url": "http://169.254.169.254/latest/meta-data/",
                "title": "SSRF Probe",
                "summary": "Blocked",
            },
        )
        assert ssrf_resp.status_code == 400
        assert ssrf_resp.json()["error"]["code"] == "webhook_ssrf_blocked"
        assert dispatched == []

        # SSRF also blocked on admin alert config PUT
        alert_ssrf = client.put(
            "/api/server/security/alerts",
            headers=admin_hdr,
            json={
                "enabled": True,
                "provider": "feishu",
                "webhook_url": "http://127.0.0.1:8088/internal",
            },
        )
        assert alert_ssrf.status_code == 400
        assert alert_ssrf.json()["error"]["code"] == "webhook_ssrf_blocked"

        # Valid public webhook dispatches cleanly
        ok_resp = client.post(
            "/api/server/team-notifications/dispatch",
            headers=alice_hdr,
            json={
                "provider": "feishu",
                "webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/valid-token-12345678",
                "title": "团队研究更新",
                "summary": "新能源月度跟踪完成",
                "event_type": "report_published",
            },
        )
        assert ok_resp.status_code == 200, ok_resp.text
        ok_data = ok_resp.json()
        assert ok_data["ok"] is True
        assert ok_data["sent"] is True
        assert len(dispatched) == 1
        assert dispatched[0][1]["msg_type"] == "interactive"
