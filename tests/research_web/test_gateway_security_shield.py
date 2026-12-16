"""Tests for layered gateway security controls (anti-brute-force, anti-scrape, rate limiting)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.research_web.multiuser.accounts import AccountStore
from app.research_web.multiuser.gateway import create_gateway
from app.research_web.multiuser.security import GatewaySecurityShield, SecurityConfig

ORIGIN = "https://research.tail123.ts.net"


class _FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.value = start

    def __call__(self) -> float:
        return self.value

    def advance(self, seconds: float) -> None:
        self.value += seconds


class _DummyPool:
    primary_user_id = None
    service_only = False

    def __init__(self) -> None:
        self.backend_calls = 0

    async def backend_for(self, user_id: str, username: str = ""):
        self.backend_calls += 1
        raise AssertionError("blocked request must never wake a tenant backend")

    async def close(self) -> None:
        return None


def _build_app(tmp_path: Path, config: SecurityConfig, clock: _FakeClock, *, mcp: bool = True):
    accounts = AccountStore(tmp_path / "server")
    admin = accounts.create_user("admin", "AdminPass1234!", role="admin")
    alice = accounts.create_user("alice", "AlicePass1234!", role="user")
    pool = _DummyPool()
    shield = GatewaySecurityShield(config, clock=clock)
    app = create_gateway(
        accounts,
        pool,
        origin=ORIGIN,
        mcp_enabled=mcp,
        security_shield=shield,
    )
    return app, accounts, pool, shield, admin, alice


def test_trusted_proxy_client_ip_resolution_and_spoof_resistance(tmp_path: Path):
    clock = _FakeClock()
    shield = GatewaySecurityShield(
        SecurityConfig(trusted_proxies=frozenset({"127.0.0.1", "100.106.81.63"})),
        clock=clock,
    )

    class _FakeClient:
        def __init__(self, host: str) -> None:
            self.host = host

    class _FakeReq:
        def __init__(self, host: str, headers: dict[str, str]) -> None:
            self.client = _FakeClient(host)
            self.headers = headers

    # Trusted proxy chain: attacker spoofed left-most IP, real client is rightmost untrusted hop.
    req_trusted = _FakeReq(
        "127.0.0.1",
        {"x-forwarded-for": "1.1.1.1, 203.0.113.55, 100.106.81.63"},
    )
    assert shield.resolve_client_ip(req_trusted) == "203.0.113.55"

    # Direct untrusted peer attempting to spoof X-Forwarded-For must be ignored.
    req_spoof = _FakeReq(
        "198.51.100.9",
        {"x-forwarded-for": "8.8.8.8", "x-real-ip": "8.8.4.4"},
    )
    assert shield.resolve_client_ip(req_spoof) == "198.51.100.9"


def test_robots_txt_security_headers_and_scanner_crawler_blocking(tmp_path: Path):
    clock = _FakeClock()
    cfg = SecurityConfig(
        trusted_proxies=frozenset({"testclient", "127.0.0.1"}),
        scanner_strike_threshold=3,
        scanner_ban_seconds=900,
    )
    app, _accounts, pool, _shield, _admin, _alice = _build_app(tmp_path, cfg, clock)

    with TestClient(app, base_url=ORIGIN) as client:
        robots = client.get("/robots.txt", headers={"X-Forwarded-For": "203.0.113.10"})
        assert robots.status_code == 200
        assert "Disallow: /" in robots.text
        assert robots.headers["X-Robots-Tag"] == "noindex, nofollow, noarchive, nosnippet"
        assert robots.headers["X-Frame-Options"] == "DENY"
        assert "camera=()" in robots.headers["Permissions-Policy"]

        # Search/AI crawler UA blocked on regular pages but allowed on /robots.txt.
        bot_auth = client.get(
            "/auth",
            headers={
                "User-Agent": "Mozilla/5.0 (compatible; GPTBot/1.0)",
                "X-Forwarded-For": "203.0.113.11",
            },
        )
        assert bot_auth.status_code == 403
        assert bot_auth.json()["error"]["code"] == "crawler_blocked"

        # Vulnerability probe paths return 404 and auto-ban IP after 3 strikes.
        for probe in ("/.env", "/.git/config", "/wp-login.php"):
            r = client.get(probe, headers={"X-Forwarded-For": "203.0.113.20"})
            assert r.status_code == 404
        banned = client.get("/auth", headers={"X-Forwarded-For": "203.0.113.20"})
        assert banned.status_code == 429
        assert int(banned.headers["Retry-After"]) >= 1
        assert pool.backend_calls == 0

        # Scanner UA blocked immediately with 403.
        sqlmap = client.get(
            "/auth",
            headers={"User-Agent": "sqlmap/1.8", "X-Forwarded-For": "203.0.113.21"},
        )
        assert sqlmap.status_code == 403

        # Ban expires cleanly after ban window.
        clock.advance(901)
        recovered = client.get("/api/server/health", headers={"X-Forwarded-For": "203.0.113.20"})
        assert recovered.status_code == 200


def test_login_brute_force_account_lockout_and_ip_rate_limit(tmp_path: Path):
    clock = _FakeClock()
    cfg = SecurityConfig(
        trusted_proxies=frozenset({"testclient", "127.0.0.1"}),
        login_ip_limit_per_min=10,
        login_account_max_failures=3,
        login_account_lock_seconds=120,
    )
    app, _accounts, _pool, _shield, _admin, _alice = _build_app(tmp_path, cfg, clock)

    with TestClient(app, base_url=ORIGIN) as client:
        for _ in range(3):
            r = client.post(
                "/api/server/login",
                json={"username": "alice", "password": "WrongPassword!"},
                headers={"Origin": ORIGIN, "X-Forwarded-For": "203.0.113.30"},
            )
            assert r.status_code == 401

        # 4th attempt is rejected before password check even with the right password and different IP.
        locked = client.post(
            "/api/server/login",
            json={"username": "alice", "password": "AlicePass1234!"},
            headers={"Origin": ORIGIN, "X-Forwarded-For": "203.0.113.31"},
        )
        assert locked.status_code == 429
        assert locked.json()["error"]["code"] == "login_temporarily_locked"
        assert int(locked.headers["Retry-After"]) >= 1

        # After lockout expires, valid login succeeds and resets failure counter.
        clock.advance(121)
        ok = client.post(
            "/api/server/login",
            json={"username": "alice", "password": "AlicePass1234!"},
            headers={"Origin": ORIGIN, "X-Forwarded-For": "203.0.113.31"},
        )
        assert ok.status_code == 200


def test_bearer_pat_brute_force_and_data_scraping_rate_limit_audit(tmp_path: Path, monkeypatch):
    clock = _FakeClock()
    cfg = SecurityConfig(
        trusted_proxies=frozenset({"testclient", "127.0.0.1"}),
        bearer_fail_ip_limit_per_min=3,
        bearer_fail_ban_seconds=300,
        user_data_limit_per_min=10,
        user_data_burst=3,
        high_volume_data_audit_threshold=2,
    )
    app, _accounts, _pool, _shield, _admin, alice = _build_app(tmp_path, cfg, clock, mcp=True)
    raw_pat, _info = app.state.mcp_facade.harness.tokens.create_token(alice.id, label="office-pc")

    audit_events: list[tuple[str, dict]] = []
    import app.research_web.multiuser.security as sec_mod

    orig_warn = sec_mod.log.warning

    def _capture_warn(event: str, **kwargs):
        audit_events.append((event, kwargs))
        return orig_warn(event, **kwargs)

    monkeypatch.setattr(sec_mod.log, "warning", _capture_warn)

    with TestClient(app, base_url=ORIGIN) as client:
        # 3 invalid PAT attempts from an attacker IP trigger temporary ban.
        for _ in range(3):
            bad = client.post(
                "/api/server/data-bridge/poll",
                json={"client_id": "bad-client", "sources": [], "wait_seconds": 0.1},
                headers={
                    "Authorization": "Bearer rwb_pat_invalid_token_value",
                    "X-Forwarded-For": "203.0.113.40",
                },
            )
            assert bad.status_code == 401
        blocked = client.post(
            "/api/server/data-bridge/poll",
            json={"client_id": "bad-client", "sources": [], "wait_seconds": 0.1},
            headers={
                "Authorization": f"Bearer {raw_pat}",
                "X-Forwarded-For": "203.0.113.40",
            },
        )
        assert blocked.status_code == 429

        # Legitimate MCP client on a clean IP works until data burst limit is exceeded,
        # and emits high-volume audit event once threshold is crossed.
        headers = {
            "Authorization": f"Bearer {raw_pat}",
            "User-Agent": "python-httpx/0.27",
            "X-Forwarded-For": "203.0.113.41",
        }
        payload = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
        for _ in range(3):
            resp = client.post("/mcp/harness", json=payload, headers=headers)
            assert resp.status_code == 200
        limited = client.post("/mcp/harness", json=payload, headers=headers)
        assert limited.status_code == 429
        assert limited.json()["error"]["code"] == "rate_limited"
        assert any(evt == "security_high_volume_data_access" for evt, _ in audit_events)


def test_static_assets_use_dedicated_high_burst_bucket(tmp_path: Path):
    clock = _FakeClock()
    cfg = SecurityConfig(
        trusted_proxies=frozenset({"testclient", "127.0.0.1"}),
        anon_ip_burst=5,
        user_api_burst=5,
        static_burst=150,
        static_limit_per_min=1800,
    )
    app, _accounts, _pool, _shield, _admin, _alice = _build_app(tmp_path, cfg, clock, mcp=False)
    with TestClient(app, base_url=ORIGIN) as client:
        # Simulates loading 120 parallel ESM/CSS static assets without hitting 429
        # or consuming the API/anonymous buckets.
        for _ in range(120):
            resp = client.get(
                "/static/theme.js",
                headers={"X-Forwarded-For": "203.0.113.50"},
            )
            assert resp.status_code == 200
        # Login page still loads cleanly right after static burst.
        auth = client.get("/auth", headers={"X-Forwarded-For": "203.0.113.50"})
        assert auth.status_code == 200


def test_bridge_rate_limit_partitions_by_client_id_for_authenticated_and_blocks_anon_bypass():
    clock = _FakeClock()
    cfg = SecurityConfig(
        bridge_limit_per_min=60, bridge_burst=3, anon_ip_limit_per_min=60, anon_ip_burst=2
    )
    shield = GatewaySecurityShield(cfg, clock=clock)

    def _req(path: str, *, bearer: str, cid: str):
        return SimpleNamespace(
            url=SimpleNamespace(path=path),
            headers={"authorization": f"Bearer {bearer}", "x-rwb-bridge-client-id": cid},
            query_params={"client_id": cid},
        )

    # Authenticated user's Device A consumes its own 3-burst budget and hits 429 on 4th call.
    for _ in range(3):
        assert (
            shield.check_rate_limit(
                _req("/api/server/data-bridge/poll", bearer="tokA", cid="mac-mini"),
                "100.64.93.120",
                "user-1",
            ).allowed
            is True
        )
    assert (
        shield.check_rate_limit(
            _req("/api/server/data-bridge/poll", bearer="tokA", cid="mac-mini"),
            "100.64.93.120",
            "user-1",
        ).allowed
        is False
    )

    # Authenticated user's Device B on the SAME IP still has its own independent bucket.
    for _ in range(3):
        assert (
            shield.check_rate_limit(
                _req("/api/server/data-bridge/poll", bearer="tokA", cid="macbook-pro"),
                "100.64.93.120",
                "user-1",
            ).allowed
            is True
        )

    # Unauthenticated caller (user_id=None) CANNOT bypass IP rate limiting by rotating client_id / fake Bearer.
    assert (
        shield.check_rate_limit(
            _req("/api/server/data-bridge/status", bearer="fake-1", cid="rot-1"),
            "198.51.100.9",
            None,
        ).allowed
        is True
    )
    assert (
        shield.check_rate_limit(
            _req("/api/server/data-bridge/status", bearer="fake-2", cid="rot-2"),
            "198.51.100.9",
            None,
        ).allowed
        is True
    )
    assert (
        shield.check_rate_limit(
            _req("/api/server/data-bridge/status", bearer="fake-3", cid="rot-3"),
            "198.51.100.9",
            None,
        ).allowed
        is False
    )

    # Default config gives ample headroom for multi-device bursts without false 429.
    default_cfg = SecurityConfig()
    assert default_cfg.bridge_limit_per_min >= 600
    assert default_cfg.bridge_burst >= 160
