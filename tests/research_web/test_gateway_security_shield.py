"""Tests for layered gateway security controls (anti-brute-force, anti-scrape, rate limiting)."""

from __future__ import annotations

import asyncio
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.research_web.domain_events import (
    KNOWN_DOMAIN_EVENTS,
    DomainEvent,
    DomainEventBus,
)
from app.research_web.llm_privacy_guard import (
    redact_outbound_llm_payload,
    redact_payload_mapping,
)
from app.research_web.main import create_app
from app.research_web.multiuser.accounts import AccountStore
from app.research_web.multiuser.gateway import create_gateway
from app.research_web.multiuser.security import GatewaySecurityShield, SecurityConfig
from app.research_web.task_backpressure import (
    BackpressureGate,
    BackpressureRegistry,
    BackpressureRejectedError,
    LanePolicy,
)
from scripts import platform_handoff_verify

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


def test_domain_event_bus_typed_events_history_and_fault_isolation():
    bus = DomainEventBus(max_history=3, strict_topics=True)
    assert KNOWN_DOMAIN_EVENTS == {
        "lake.sync.completed",
        "report.published",
        "watchlist.updated",
        "account.offboarded",
    }

    received: list[tuple[str, str, int]] = []
    wildcard_seen: list[str] = []

    def healthy_first(evt: DomainEvent) -> None:
        received.append(("first", evt.event_type, evt.sequence))

    def crashing_middle(evt: DomainEvent) -> None:
        raise RuntimeError(f"boom on {evt.event_type}")

    def healthy_last(evt: DomainEvent) -> None:
        received.append(("last", evt.event_type, evt.sequence))

    bus.subscribe("lake.sync.completed", healthy_first, name="healthy_first")
    bad_handle = bus.subscribe("lake.sync.completed", crashing_middle, name="crashing_middle")
    bus.subscribe("lake.sync.completed", healthy_last, name="healthy_last")
    bus.subscribe("*", lambda evt: wildcard_seen.append(evt.event_type), name="audit_wildcard")

    res = bus.publish(
        "lake.sync.completed",
        {"rows": 1200},
        source="lake_sync",
        correlation_id="corr-1",
        tenant_id="u1",
    )
    assert res.ok is False
    assert res.delivered_count == 3  # healthy_first + healthy_last + wildcard
    assert res.failed_count == 1
    assert res.errors[0].subscriber_name == "crashing_middle"
    assert res.errors[0].error_type == "RuntimeError"
    assert received == [
        ("first", "lake.sync.completed", 1),
        ("last", "lake.sync.completed", 1),
    ]

    # Unsubscribe crashing listener and publish remaining typed domain events.
    assert bad_handle.unsubscribe() is True
    assert bad_handle.unsubscribe() is False
    for topic in ("report.published", "watchlist.updated", "account.offboarded"):
        out = bus.publish(topic, {"ok": True})
        assert out.ok is True
        assert out.delivered_count == 1

    # Bounded ring (max_history=3) evicts oldest event (#1) and retains #2..#4.
    history = bus.recent_events()
    assert [e.event_type for e in history] == [
        "report.published",
        "watchlist.updated",
        "account.offboarded",
    ]
    assert [e.sequence for e in history] == [2, 3, 4]
    assert len(bus.recent_events(event_type="report.published")) == 1
    assert len(bus.recent_events(limit=2)) == 2
    assert wildcard_seen == [
        "lake.sync.completed",
        "report.published",
        "watchlist.updated",
        "account.offboarded",
    ]

    with pytest.raises(ValueError, match="unknown domain event type"):
        bus.publish("unknown.topic", {})


def test_domain_event_bus_async_dispatch_and_thread_safety():
    bus = DomainEventBus(max_history=64)
    seen: list[str] = []

    async def async_ok(evt: DomainEvent) -> None:
        await asyncio.sleep(0)
        seen.append(f"async:{evt.payload['id']}")

    async def async_fail(evt: DomainEvent) -> None:
        await asyncio.sleep(0)
        raise ValueError("async subscriber exploded")

    def sync_ok(evt: DomainEvent) -> None:
        seen.append(f"sync:{evt.payload['id']}")

    bus.subscribe("report.published", async_ok, name="async_ok")
    bus.subscribe("report.published", async_fail, name="async_fail")
    bus.subscribe("report.published", sync_ok, name="sync_ok")

    async_res = asyncio.run(bus.publish_async("report.published", {"id": "r-42"}))
    assert async_res.delivered_count == 2
    assert async_res.failed_count == 1
    assert async_res.errors[0].subscriber_name == "async_fail"
    assert seen == ["async:r-42", "sync:r-42"]

    # Multi-threaded concurrent subscribe/publish/unsubscribe safety.
    thread_bus = DomainEventBus(max_history=50)
    counter = {"hits": 0}
    counter_lock = threading.Lock()

    def _on_evt(_evt: DomainEvent) -> None:
        with counter_lock:
            counter["hits"] += 1

    thread_bus.subscribe("watchlist.updated", _on_evt)
    barrier = threading.Barrier(4)

    def _worker(worker_id: int) -> None:
        barrier.wait()
        handle = thread_bus.subscribe("watchlist.updated", lambda _e: None)
        for idx in range(15):
            thread_bus.publish("watchlist.updated", {"w": worker_id, "i": idx})
        handle.unsubscribe()

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)
        assert not t.is_alive()

    assert counter["hits"] == 60
    snap = thread_bus.snapshot()
    assert snap["total_published"] == 60
    assert snap["history_size"] == 50
    assert snap["subscriber_count"] == 1


def test_task_backpressure_overload_rejection_recovery_and_snapshot():
    registry = BackpressureRegistry()
    assert set(registry.lanes()) == {"backtest", "export", "probe"}

    # Register a tight lane to verify deterministic concurrency + queue bounds.
    registry.register(LanePolicy("export", max_concurrency=1, max_queue=1, retry_after_seconds=2.5))
    gate = registry.gate("export")

    entered_active = threading.Event()
    release_active = threading.Event()
    queued_started = threading.Event()
    queued_done = threading.Event()

    def _active_holder() -> None:
        with gate.acquire():
            entered_active.set()
            release_active.wait(timeout=5)

    def _queued_worker() -> None:
        entered_active.wait(timeout=5)
        with gate.acquire(timeout=5):
            queued_started.set()
        queued_done.set()

    t1 = threading.Thread(target=_active_holder)
    t2 = threading.Thread(target=_queued_worker)
    t1.start()
    assert entered_active.wait(timeout=5)
    t2.start()

    # Wait briefly until t2 enters the wait queue.
    for _ in range(100):
        if gate.snapshot()["queued"] == 1:
            break
        threading.Event().wait(0.01)

    mid_snap = registry.snapshot()
    assert mid_snap["lanes"]["export"]["active"] == 1
    assert mid_snap["lanes"]["export"]["queued"] == 1
    assert mid_snap["lanes"]["export"]["saturated"] is True
    assert "export" in mid_snap["saturated_lanes"]

    # 3rd caller must be immediately shed with structured BackpressureRejectedError.
    with pytest.raises(BackpressureRejectedError) as exc_info, gate.acquire(timeout=0.5):
        pass
    err = exc_info.value
    assert err.lane == "export"
    assert err.active == 1
    assert err.queued == 1
    assert err.retry_after_seconds >= 2.5
    assert err.to_dict()["code"] == "backpressure_rejected"

    # Release active holder -> queued worker drains and lane recovers to idle.
    release_active.set()
    t1.join(timeout=5)
    t2.join(timeout=5)
    assert queued_started.is_set()
    assert queued_done.is_set()

    recovered = gate.snapshot()
    assert recovered["active"] == 0
    assert recovered["queued"] == 0
    assert recovered["total_accepted"] == 2
    assert recovered["total_completed"] == 2
    assert recovered["total_rejected"] == 1
    assert recovered["saturated"] is False


def test_task_backpressure_async_queue_handoff_and_chaos_recovery():
    async def _scenario() -> None:
        gate = BackpressureGate("backtest", max_concurrency=1, max_queue=1, retry_after_seconds=1.5)
        first_entered = asyncio.Event()
        allow_first_crash = asyncio.Event()
        second_acquired = asyncio.Event()

        async def _crashing_task() -> None:
            with pytest.raises(RuntimeError, match="chaos_backtest_crash"):
                async with gate.acquire_async(timeout=2.0):
                    first_entered.set()
                    await allow_first_crash.wait()
                    raise RuntimeError("chaos_backtest_crash")

        async def _waiting_task() -> None:
            await first_entered.wait()
            async with gate.acquire_async(timeout=2.0):
                second_acquired.set()

        t1 = asyncio.create_task(_crashing_task())
        t2 = asyncio.create_task(_waiting_task())
        await first_entered.wait()
        # Let t2 enqueue.
        for _ in range(50):
            if gate.snapshot()["queued"] == 1:
                break
            await asyncio.sleep(0.005)
        assert gate.snapshot()["queued"] == 1

        # Third concurrent async caller rejected immediately.
        with pytest.raises(BackpressureRejectedError) as exc_info:
            async with gate.acquire_async(timeout=0.2):
                pass
        assert exc_info.value.lane == "backtest"
        assert exc_info.value.active == 1
        assert exc_info.value.queued == 1

        # Crash first task; its lease MUST still hand off to t2 without leaking slots.
        allow_first_crash.set()
        await asyncio.gather(t1, t2)
        assert second_acquired.is_set()
        snap = gate.snapshot()
        assert snap["active"] == 0
        assert snap["queued"] == 0
        assert snap["total_completed"] == 2
        assert snap["total_rejected"] == 1

    asyncio.run(_scenario())


def test_llm_privacy_guard_redacts_secrets_pii_accounts_and_optional_amounts():
    secret_key = "sk-proj-TestSecretKey1234567890abcd"
    bearer_tok = "rwb_pat_supersecret987654321"
    cn_phone = "13812345678"
    email = "analyst.zhang@example.com"
    cn_id = "11010519900307881X"
    bank_card = "6222 0202 0001 2345 678"
    broker_acct = "8800123456"
    raw_text = (
        f"Authorization: Bearer {bearer_tok}\n"
        f"openai_key={secret_key} password=MySuperSecret99!\n"
        f"联系人手机: {cn_phone}, 邮箱: {email}, 身份证: {cn_id}\n"
        f"资金账号: {broker_acct}, 银行卡: {bank_card}\n"
        f"标的 600519.SH / 000001.SZ / 00700.HK 在 2026-12-31 ROE 为 18.5%，"
        f"持仓市值 ¥1,234,567，买入 50000股，美股仓位 $50,000.25。"
    )

    # Default mode: secrets, PII, and account IDs redacted; amounts preserved.
    cleaned_default, report_default = redact_outbound_llm_payload(raw_text)
    assert report_default.redacted is True
    assert "¥1,234,567" in cleaned_default
    assert "600519.SH" in cleaned_default
    assert "000001.SZ" in cleaned_default
    assert "00700.HK" in cleaned_default
    assert "2026-12-31" in cleaned_default
    assert "18.5%" in cleaned_default
    for sensitive in (
        secret_key,
        bearer_tok,
        "MySuperSecret99!",
        cn_phone,
        email,
        cn_id,
        bank_card,
        broker_acct,
    ):
        assert sensitive not in cleaned_default
        assert sensitive not in repr(report_default)
        assert sensitive not in json.dumps(report_default.to_dict())

    # Strict mode with redact_amounts=True: cash and share amounts also scrubbed.
    cleaned_strict, report_strict = redact_outbound_llm_payload(
        raw_text, redact_amounts=True, redact_account_ids=True
    )
    assert "¥1,234,567" not in cleaned_strict
    assert "$50,000.25" not in cleaned_strict
    assert "50000股" not in cleaned_strict
    assert "[REDACTED_AMOUNT]" in cleaned_strict
    assert report_strict.counts_by_category.get("amount", 0) >= 3
    # Financial identifiers remain unharmed even in strict mode.
    assert "600519.SH" in cleaned_strict
    assert "18.5%" in cleaned_strict

    # Structured payload mapping redaction.
    payload = {
        "messages": [
            {"role": "user", "content": f"账户 {email} 持仓 ¥1,234,567 key={secret_key}"},
        ]
    }
    redacted_payload, map_report = redact_payload_mapping(payload, redact_amounts=True)
    msg = redacted_payload["messages"][0]["content"]
    assert email not in msg
    assert secret_key not in msg
    assert "¥1,234,567" not in msg
    assert "[REDACTED_AMOUNT]" in msg
    assert map_report.total_redactions >= 3


def test_platform_handoff_verify_cli_json_and_cross_platform_checks(tmp_path: Path, monkeypatch):
    report = platform_handoff_verify.run_verification()
    assert report["schema_version"] == 1
    assert report["overall_ok"] is True
    assert report["git"]["available"] is True
    assert len(report["git"]["sha"]) == 40
    checks_by_name = {c["name"]: c for c in report["checks"]}
    assert checks_by_name["python_version"]["ok"] is True
    assert checks_by_name["fcntl_and_locking"]["ok"] is True
    assert checks_by_name["utf8_path_roundtrip"]["ok"] is True
    assert checks_by_name["setup_web_present"]["ok"] is True
    assert checks_by_name["health_url"]["status"] == "skip"

    # CLI --json + --output writes deterministic JSON and exits 0.
    out_file = tmp_path / "handoff-evidence.json"
    rc = platform_handoff_verify.main(["--json", "--output", str(out_file)])
    assert rc == 0
    written = json.loads(out_file.read_text(encoding="utf-8"))
    assert written["overall_ok"] is True
    assert written["git"]["sha"] == report["git"]["sha"]

    # Chaos / failure handling: invalid health URL fails cleanly without crashing.
    bad_report = platform_handoff_verify.run_verification(health_url="ftp://invalid.local/health")
    assert bad_report["overall_ok"] is False
    bad_health = next(c for c in bad_report["checks"] if c["name"] == "health_url")
    assert bad_health["status"] == "fail"
    assert bad_health["detail"]["error"] == "invalid_http_url"

    # Simulated Windows locking probe path verifies msvcrt fallback logic cleanly.
    monkeypatch.setattr(platform_handoff_verify.os, "name", "nt")
    monkeypatch.setattr(
        platform_handoff_verify.importlib.util,
        "find_spec",
        lambda mod: object() if mod == "msvcrt" else None,
    )
    win_lock = platform_handoff_verify._check_locking_compatibility()
    assert win_lock["ok"] is True
    assert win_lock["detail"]["mechanism"] == "msvcrt.locking"


def test_security_headers_and_csp_audit_on_main_app_and_gateway(tmp_path: Path):
    # 1. Single-user main app security headers & CSP audit (no lifespan needed).
    main_client = TestClient(create_app())
    main_resp = main_client.get("/")
    assert main_resp.status_code == 200
    assert main_resp.headers["X-Content-Type-Options"] == "nosniff"
    assert main_resp.headers["Referrer-Policy"] == "no-referrer"
    assert main_resp.headers["Cache-Control"] == "no-store"
    main_csp = main_resp.headers["Content-Security-Policy"]
    assert "default-src 'self'" in main_csp
    assert "object-src 'none'" in main_csp
    assert "frame-ancestors 'none'" in main_csp

    # 2. Multi-user gateway security headers & CSP audit.
    clock = _FakeClock()
    cfg = SecurityConfig(trusted_proxies=frozenset({"testclient", "127.0.0.1"}))
    gw_app, _accounts, _pool, _shield, _admin, _alice = _build_app(tmp_path, cfg, clock, mcp=False)
    with TestClient(gw_app, base_url=ORIGIN) as gw_client:
        auth_resp = gw_client.get("/auth", headers={"X-Forwarded-For": "203.0.113.77"})
        assert auth_resp.status_code == 200
        assert auth_resp.headers["X-Content-Type-Options"] == "nosniff"
        assert auth_resp.headers["Referrer-Policy"] == "no-referrer"
        assert auth_resp.headers["Cache-Control"] == "no-store"
        assert auth_resp.headers["X-Frame-Options"] == "DENY"
        assert "camera=()" in auth_resp.headers["Permissions-Policy"]
        gw_csp = auth_resp.headers["Content-Security-Policy"]
        assert "default-src 'self'" in gw_csp
        assert "object-src 'none'" in gw_csp
        assert "frame-ancestors 'none'" in gw_csp


def test_offline_chaos_fault_injection_end_to_end_resilience():
    """Verify combined backpressure + event-bus fault isolation + privacy redaction."""
    bus = DomainEventBus(max_history=16)
    registry = BackpressureRegistry(
        {"probe": LanePolicy("probe", max_concurrency=1, max_queue=0, retry_after_seconds=1.0)}
    )
    sanitized_alerts: list[str] = []

    def _broken_sink(_evt: DomainEvent) -> None:
        raise ConnectionError("downstream webhook offline")

    def _audit_sink(evt: DomainEvent) -> None:
        cleaned, rep = redact_outbound_llm_payload(
            str(evt.payload.get("diagnostic", "")),
            redact_amounts=True,
        )
        assert rep.redacted is True
        sanitized_alerts.append(cleaned)

    bus.subscribe("lake.sync.completed", _broken_sink, name="broken_sink")
    bus.subscribe("lake.sync.completed", _audit_sink, name="audit_sink")

    # Fault injected inside guarded task must release backpressure slot cleanly.
    with pytest.raises(RuntimeError, match="disk_io_fault"), registry.acquire("probe"):
        raise RuntimeError("disk_io_fault token=Bearer rwb_pat_chaosleak99999 amount=¥9,876,543")

    assert registry.gate("probe").snapshot()["active"] == 0

    # Subsequent task succeeds immediately and publishes event despite broken subscriber.
    with registry.acquire("probe"):
        pub = bus.publish(
            "lake.sync.completed",
            {
                "status": "degraded_recovered",
                "diagnostic": "recovered after Bearer rwb_pat_chaosleak99999 holding ¥9,876,543",
            },
        )
    assert pub.delivered_count == 1
    assert pub.failed_count == 1
    assert len(sanitized_alerts) == 1
    assert "rwb_pat_chaosleak99999" not in sanitized_alerts[0]
    assert "¥9,876,543" not in sanitized_alerts[0]
    assert "[REDACTED_TOKEN]" in sanitized_alerts[0]
    assert "[REDACTED_AMOUNT]" in sanitized_alerts[0]
    assert registry.gate("probe").snapshot()["active"] == 0
    assert registry.gate("probe").snapshot()["total_completed"] == 2
