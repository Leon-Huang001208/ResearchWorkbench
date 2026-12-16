"""Milestone M2 tests: idle hibernation, LRU capacity eviction, and personal server space quota."""

from __future__ import annotations

import asyncio
import importlib
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.research_web.mcp_facade import server as _mcp_facade_server  # noqa: F401
from app.research_web.multiuser import __main__ as cli
from app.research_web.multiuser import quota, runtime
from app.research_web.multiuser.accounts import AccountStore
from app.research_web.multiuser.gateway import create_gateway
from app.research_web.multiuser.runtime import (
    PrimaryStorage,
    RuntimeConfig,
    RuntimeErrorSafe,
    RuntimePool,
)
from tests.research_web import test_multiuser_runtime as _rt

runtime_fake_processes = _rt.fake_processes

ORIGIN = "http://localhost"
ADMIN_PW = "a safe admin password"
ALICE_PW = "a safe alice password"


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


def _base_config(tmp_path: Path, **overrides) -> RuntimeConfig:
    return RuntimeConfig(
        root=tmp_path / "server",
        project=tmp_path,
        source=tmp_path,
        python="/venv/bin/python",
        node="/node/bin/node",
        **overrides,
    )


@pytest.mark.asyncio
async def test_idle_hibernation_sweep_and_wakeup_preserves_disk(
    tmp_path: Path, runtime_fake_processes
):
    cfg = _base_config(tmp_path, max_instances=4, idle_timeout_seconds=10.0)
    pool = RuntimePool(cfg)
    alice = str(uuid4())
    bob = str(uuid4())
    try:
        b_alice = await pool.backend_for(alice)
        b_bob = await pool.backend_for(bob)

        marker = cfg.root / "users" / alice / "research-web" / "notes.md"
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text("keep-my-data", encoding="utf-8")

        # Keep bob busy with an in-flight request; make both look past idle timeout.
        ticket = await pool.request_started(bob, b_bob)
        stale = time.monotonic() - 30.0
        pool._instances[alice].last_activity_mono = stale
        pool._instances[bob].last_activity_mono = stale

        hibernated = await pool.sweep_idle()
        assert hibernated == [alice]
        assert alice not in pool._instances
        assert bob in pool._instances
        assert marker.read_text(encoding="utf-8") == "keep-my-data"

        snaps = pool.runtime_snapshots()
        assert snaps[alice]["runtime_status"] == "hibernated"
        assert snaps[bob]["runtime_status"] == "running"
        assert snaps[bob]["active_requests"] == 1

        # Sub-second wake-up clears hibernated state and resumes cleanly.
        woken = await pool.backend_for(alice)
        assert woken.url == b_alice.url or woken.url.startswith("http://127.0.0.1:")
        assert pool.runtime_snapshots()[alice]["runtime_status"] == "running"

        await pool.request_finished(bob, ticket)
    finally:
        await pool.close()


@pytest.mark.asyncio
async def test_background_reaper_runs_and_cancels_cleanly_on_close(
    tmp_path: Path, runtime_fake_processes
):
    cfg = _base_config(tmp_path, max_instances=2, idle_timeout_seconds=0.05)
    pool = RuntimePool(cfg)
    pool._reaper_interval = 0.02
    alice = str(uuid4())
    try:
        await pool.backend_for(alice)
        assert pool._reaper_task is not None and not pool._reaper_task.done()
        await asyncio.sleep(0.15)
        assert alice not in pool._instances
        assert pool.runtime_snapshots()[alice]["runtime_status"] == "hibernated"
    finally:
        reaper = pool._reaper_task
        await pool.close()
        assert pool._reaper_task is None
        if reaper is not None:
            assert reaper.done()


@pytest.mark.asyncio
async def test_lru_eviction_prefers_non_primary_and_protects_busy_slots(
    tmp_path: Path, runtime_fake_processes
):
    primary = str(uuid4())
    user_a = str(uuid4())
    user_b = str(uuid4())
    user_c = str(uuid4())

    cfg = _base_config(
        tmp_path,
        max_instances=2,
        evict_lru_on_capacity=True,
        primary_user_id=primary,
    )
    pool = RuntimePool(cfg)
    try:
        # Even when primary is older than user_a, non-primary user_a is evicted first.
        await pool.backend_for(primary)
        await pool.backend_for(user_a)
        pool._instances[primary].last_activity_mono = time.monotonic() - 500.0
        pool._instances[user_a].last_activity_mono = time.monotonic() - 10.0

        await pool.backend_for(user_b)
        assert primary in pool._instances
        assert user_b in pool._instances
        assert user_a not in pool._instances
        assert pool.runtime_snapshots()[user_a]["runtime_status"] == "hibernated"

        # If all running instances are busy, capacity raises 503 runtime_capacity_exceeded.
        t1 = await pool.request_started(primary, pool._instances[primary].backend)
        t2 = await pool.request_started(user_b, pool._instances[user_b].backend)
        with pytest.raises(RuntimeErrorSafe, match="^runtime_capacity_exceeded$") as exc:
            await pool.backend_for(user_c)
        assert exc.value.status == 503

        await pool.request_finished(primary, t1)
        await pool.request_finished(user_b, t2)
    finally:
        await pool.close()


def test_cli_serve_defaults_and_flags_for_idle_timeout_and_lru(tmp_path: Path, monkeypatch):
    root = tmp_path / "server"
    store = AccountStore(root)
    store.create_user("admin", ADMIN_PW, "admin")
    source = tmp_path / "source"
    entry = source / "apps/cli/lib/bin.js"
    entry.parent.mkdir(parents=True)
    entry.write_text("// built CLI")
    node = tmp_path / "node"
    node.write_text("#!/bin/sh\n")
    node.chmod(0o700)

    captured: list[RuntimeConfig] = []

    class FakePool:
        def __init__(self, config):
            captured.append(config)

        async def close(self):
            return None

    gateway_mod = importlib.import_module("app.research_web.multiuser.gateway")
    monkeypatch.setattr(cli.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(runtime, "RuntimePool", FakePool)
    monkeypatch.setattr(gateway_mod, "create_gateway", lambda *_a, **_k: object())
    monkeypatch.setitem(sys.modules, "uvicorn", SimpleNamespace(run=lambda *_a, **_k: None))

    base_argv = [
        "serve",
        "--root",
        str(root),
        "--origin",
        "http://127.0.0.1:8089",
        "--source",
        str(source),
        "--node",
        str(node),
    ]
    assert cli.main(base_argv) == 0
    assert captured[-1].idle_timeout_seconds == 1800.0
    assert captured[-1].evict_lru_on_capacity is True

    monkeypatch.setenv("RWB_IDLE_TIMEOUT_SECONDS", "420")
    monkeypatch.setenv("RWB_LRU_EVICT", "0")
    assert cli.main(base_argv) == 0
    assert captured[-1].idle_timeout_seconds == 420.0
    assert captured[-1].evict_lru_on_capacity is False

    assert (
        cli.main([*base_argv, "--idle-timeout", "90", "--lru-evict", "--max-instances", "10"]) == 0
    )
    assert captured[-1].idle_timeout_seconds == 90.0
    assert captured[-1].evict_lru_on_capacity is True
    assert captured[-1].max_instances == 10


def test_quota_directory_resolution_cache_and_summary(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("RWB_DEFAULT_USER_QUOTA_MB", "10")
    assert quota.default_user_quota_bytes() == 10 * 1024 * 1024
    assert quota.resolve_user_quota_bytes(None) == 10 * 1024 * 1024
    assert quota.resolve_user_quota_bytes(quota.DEFAULT_USER_QUOTA_BYTES) == 10 * 1024 * 1024
    assert quota.resolve_user_quota_bytes(200 * 1024 * 1024) == 200 * 1024 * 1024

    primary_id = str(uuid4())
    user_id = str(uuid4())
    primary_root = tmp_path / "legacy_primary"
    primary_root.mkdir()
    (primary_root / "a.bin").write_bytes(b"a" * 100)

    pool_root = tmp_path / "pool"
    user_dir = pool_root / "users" / user_id
    user_dir.mkdir(parents=True)
    (user_dir / "b.bin").write_bytes(b"b" * 250)

    fake_pool = SimpleNamespace(
        primary_user_id=primary_id,
        config=SimpleNamespace(
            root=pool_root,
            primary_storage=PrimaryStorage(primary_id, primary_root, 8088, lambda: None, lambda: 0),
        ),
    )
    assert quota.resolve_user_storage_dir(fake_pool, primary_id) == primary_root
    assert quota.resolve_user_storage_dir(fake_pool, user_id) == user_dir

    quota.invalidate()
    assert quota.measure_user_storage_bytes(user_dir, user_id=user_id) == 250
    (user_dir / "c.bin").write_bytes(b"c" * 50)
    # Cached within TTL until invalidated.
    assert quota.measure_user_storage_bytes(user_dir, user_id=user_id) == 250
    quota.invalidate(user_id)
    assert quota.measure_user_storage_bytes(user_dir, user_id=user_id) == 300

    assert quota.quota_summary(100, 1000)["quota_status"] == "normal"
    assert quota.quota_summary(800, 1000)["quota_status"] == "warning"
    assert quota.quota_summary(1000, 1000)["quota_status"] == "exceeded"


def test_gateway_hibernate_governance_and_quota_enforcement(
    tmp_path: Path, monkeypatch, runtime_fake_processes
):
    monkeypatch.setenv("RWB_DEFAULT_USER_QUOTA_MB", "1")  # 1 MiB default for test
    root = tmp_path / "server"
    root.mkdir(mode=0o700)
    accounts = AccountStore(root)
    admin = accounts.create_user("admin", ADMIN_PW, "admin", email="admin@example.com")
    alice = accounts.create_user("alice", ALICE_PW, "user", email="alice@example.com")

    cfg = _base_config(
        root.parent / "pool_root",
        max_instances=10,
        idle_timeout_seconds=1800.0,
        evict_lru_on_capacity=True,
        primary_user_id=admin.id,
    )
    # Place pool root cleanly under tmp_path.
    cfg = replace(cfg, root=tmp_path / "runtime_pool")
    pool = RuntimePool(cfg)

    forwarded: list[httpx.Request] = []

    async def upstream(request: httpx.Request) -> httpx.Response:
        forwarded.append(request)
        return httpx.Response(200, json={"ok": True})

    client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    app = create_gateway(accounts, pool, origin=ORIGIN, upstream=client, mcp_enabled=True)

    with TestClient(app, base_url=ORIGIN) as browser:
        # 1. Seed 900 KiB for alice -> warning (>= 80% of 1 MiB).
        alice_user_dir = cfg.root / "users" / alice.id
        alice_user_dir.mkdir(mode=0o700, exist_ok=True)
        alice_files = alice_user_dir / "research-web"
        alice_files.mkdir(mode=0o700, exist_ok=True)
        (alice_files / "seed.bin").write_bytes(b"x" * (900 * 1024))

        _login(browser, "alice", ALICE_PW)
        me_alice = browser.get("/api/server/me")
        assert me_alice.status_code == 200
        me_data = me_alice.json()
        assert me_data["storage_used_bytes"] == 900 * 1024
        assert me_data["storage_quota_bytes"] == 1024 * 1024
        assert me_data["quota_status"] == "warning"

        # Non-admin denied on hibernate and governance endpoints.
        assert (
            browser.post(
                f"/api/server/users/{alice.id}/hibernate",
                headers={"Origin": ORIGIN},
            ).status_code
            == 403
        )
        assert (
            browser.patch(
                f"/api/server/users/{alice.id}/governance",
                json={"quota_mb": 200},
                headers={"Origin": ORIGIN},
            ).status_code
            == 403
        )

        # 2. Content-Length exceeding remaining 124 KiB is rejected upfront with 507.
        over_cl = browser.post(
            "/api/research/sessions",
            content=b"a" * (200 * 1024),
            headers={"Origin": ORIGIN, "Content-Type": "application/octet-stream"},
        )
        assert over_cl.status_code == 507
        assert over_cl.json()["error"] == "storage_quota_exceeded"
        assert over_cl.json()["used_bytes"] == 900 * 1024
        assert over_cl.json()["quota_bytes"] == 1024 * 1024
        assert len(forwarded) == 0

        # 3. Chunked upload (no Content-Length) exceeding remaining budget is rejected with 507.
        async def chunked_gen():
            yield b"a" * (70 * 1024)
            yield b"b" * (70 * 1024)

        # Test via ASGI transport directly so Content-Length is genuinely omitted (chunked).
        async def run_chunked():
            cookie_val = browser.cookies.get("rwb_session")
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as ac:
                resp = await ac.post(
                    "/api/research/sessions",
                    content=chunked_gen(),
                    headers={
                        "Origin": ORIGIN,
                        "Cookie": f"rwb_session={cookie_val}",
                        "X-RWB-Page-User": alice.id,
                    },
                )
                return resp

        chunked_resp = asyncio.run(run_chunked())
        assert chunked_resp.status_code == 507
        assert chunked_resp.json()["error"] == "storage_quota_exceeded"
        assert len(forwarded) == 0

        # 4. Small write within remaining budget succeeds and invalidates cache.
        ok_write = browser.post(
            "/api/research/sessions",
            json={"title": "small"},
            headers={"Origin": ORIGIN},
        )
        assert ok_write.status_code == 200
        assert len(forwarded) == 1

        # 5. Exceed disk quota directly -> any mutating write returns 507, while DELETE & read POST pass.
        (alice_files / "fill.bin").write_bytes(b"y" * (200 * 1024))
        app.state.quota_tracker.invalidate(alice.id)
        blocked = browser.put(
            "/api/research/sessions/s1",
            json={"title": "blocked"},
            headers={"Origin": ORIGIN},
        )
        assert blocked.status_code == 507
        assert blocked.json()["error"] == "storage_quota_exceeded"

        read_post = browser.post(
            "/api/research/data/tools/stock_quote/execute",
            json={"symbol": "000001.SZ"},
            headers={"Origin": ORIGIN},
        )
        assert read_post.status_code == 200
        del_resp = browser.delete(
            "/api/research/sessions/s1",
            headers={"Origin": ORIGIN},
        )
        assert del_resp.status_code == 200

        # 6. Admin inspects /api/server/users, hibernates alice, and updates quota via PATCH /governance.
        _login(browser, "admin", ADMIN_PW)
        users_resp = browser.get("/api/server/users")
        assert users_resp.status_code == 200
        users_json = users_resp.json()
        assert users_json["pool"]["idle_timeout_seconds"] == 1800.0
        assert users_json["pool"]["lru_evict"] is True
        alice_row = next(u for u in users_json["items"] if u["id"] == alice.id)
        assert alice_row["storage_bytes"] >= 1100 * 1024
        assert alice_row["quota_status"] == "exceeded"
        assert alice_row["runtime_status"] == "running"

        # Busy alice returns 409 runtime_busy on hibernate.
        ticket = asyncio.run(pool.request_started(alice.id, pool._instances[alice.id].backend))
        busy_hib = browser.post(
            f"/api/server/users/{alice.id}/hibernate",
            headers={"Origin": ORIGIN},
        )
        assert busy_hib.status_code == 409
        assert busy_hib.json()["error"]["code"] == "runtime_busy"
        asyncio.run(pool.request_finished(alice.id, ticket))

        # Idle alice hibernates cleanly (200) and stop keeps working.
        hib = browser.post(
            f"/api/server/users/{alice.id}/hibernate",
            headers={"Origin": ORIGIN},
        )
        assert hib.status_code == 200
        hib_data = hib.json()
        assert hib_data["runtime_status"] == "hibernated"
        assert hib_data["snapshot"]["runtime_status"] == "hibernated"
        assert (alice_files / "seed.bin").exists()

        assert (
            browser.post(
                f"/api/server/users/{alice.id}/stop",
                headers={"Origin": ORIGIN},
            ).status_code
            == 200
        )

        # Invalid quota_mb rejected (422).
        assert (
            browser.patch(
                f"/api/server/users/{alice.id}/governance",
                json={"quota_mb": 10},
                headers={"Origin": ORIGIN},
            ).status_code
            == 422
        )

        # Raise alice quota to 50 MB -> unblocks writes!
        gov_resp = browser.patch(
            f"/api/server/users/{alice.id}/governance",
            json={"quota_mb": 50},
            headers={"Origin": ORIGIN},
        )
        assert gov_resp.status_code == 200
        gov_data = gov_resp.json()
        assert gov_data["quota_bytes"] == 50 * 1024 * 1024
        assert gov_data["quota_status"] == "normal"

        _login(browser, "alice", ALICE_PW)
        assert (
            browser.post(
                "/api/research/sessions",
                json={"title": "after-expansion"},
                headers={"Origin": ORIGIN},
            ).status_code
            == 200
        )


def test_dev_preview_m2_governance_parity(tmp_path: Path):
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
        me = client.get("/api/server/me")
        assert me.status_code == 200
        me_json = me.json()
        assert me_json["storage_quota_bytes"] == 524288000
        assert me_json["storage_used_bytes"] == 24 * 1024 * 1024
        assert me_json["quota_status"] == "normal"

        users = client.get("/api/server/users").json()
        assert users["pool"]["idle_timeout_seconds"] == 1800.0
        assert users["pool"]["lru_evict"] is True

        # Non-admin denied.
        client.cookies.set("rwb_dev_user", "dev-user")
        assert client.post("/api/server/users/dev-user/hibernate").status_code == 403
        assert (
            client.patch(
                "/api/server/users/dev-user/governance", json={"quota_mb": 1024}
            ).status_code
            == 403
        )

        # Admin hibernates dev-user & updates quota_mb.
        client.cookies.set("rwb_dev_user", "dev-admin")
        assert client.post("/api/server/users/dev-admin/hibernate").status_code == 409
        hib = client.post("/api/server/users/dev-user/hibernate")
        assert hib.status_code == 200
        assert hib.json()["runtime_status"] == "hibernated"

        assert (
            client.patch("/api/server/users/dev-user/governance", json={"quota_mb": 10}).status_code
            == 422
        )
        gov = client.patch("/api/server/users/dev-user/governance", json={"quota_mb": 1024})
        assert gov.status_code == 200
        assert gov.json()["quota_bytes"] == 1024 * 1024 * 1024

        client.cookies.set("rwb_dev_user", "dev-user")
        me_user = client.get("/api/server/me").json()
        assert me_user["storage_quota_bytes"] == 1024 * 1024 * 1024


def test_quota_tracker_atomic_reservation_and_concurrent_gateway_writes(
    tmp_path: Path, monkeypatch, runtime_fake_processes
):
    # 1. Unit-level atomic reservation & chunked release.
    user_dir = tmp_path / "u_unit"
    user_dir.mkdir()
    (user_dir / "existing.bin").write_bytes(b"a" * 900)
    tracker = quota.StorageQuotaTracker()
    ok1, used1 = tracker.try_reserve("u1", user_dir, 80, 1000)
    assert ok1 is True and used1 == 980
    ok2, used2 = tracker.try_reserve("u1", user_dir, 80, 1000)
    assert ok2 is False and used2 == 980
    ok3, used3 = tracker.reserve_chunk("u1", user_dir, 20, 1000)
    assert ok3 is True and used3 == 1000
    ok4, used4 = tracker.reserve_chunk("u1", user_dir, 1, 1000)
    assert ok4 is False and used4 == 1000
    tracker.release("u1", 100)
    ok5, used5 = tracker.try_reserve("u1", user_dir, 80, 1000)
    assert ok5 is True and used5 == 980
    tracker.release("u1", 80)

    # 2. Gateway-level concurrent near-quota writes (Content-Length & chunked).
    monkeypatch.setenv("RWB_DEFAULT_USER_QUOTA_MB", "1")
    root = tmp_path / "server"
    root.mkdir(mode=0o700)
    accounts = AccountStore(root)
    admin = accounts.create_user("admin", ADMIN_PW, "admin")
    alice = accounts.create_user("alice", ALICE_PW, "user")

    cfg = replace(
        _base_config(
            root.parent / "pool_root",
            max_instances=10,
            idle_timeout_seconds=1800.0,
            evict_lru_on_capacity=True,
            primary_user_id=admin.id,
        ),
        root=tmp_path / "runtime_pool",
    )
    pool = RuntimePool(cfg)

    async def _run_concurrent():
        first_entered = asyncio.Event()
        release_first = asyncio.Event()

        async def upstream(request: httpx.Request) -> httpx.Response:
            if not first_entered.is_set():
                first_entered.set()
                await release_first.wait()
            return httpx.Response(200, json={"ok": True})

        client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
        app = create_gateway(accounts, pool, origin=ORIGIN, upstream=client, mcp_enabled=True)
        async with app.router.lifespan_context(app):
            alice_user_dir = cfg.root / "users" / alice.id
            alice_user_dir.mkdir(mode=0o700, exist_ok=True)
            alice_files = alice_user_dir / "research-web"
            alice_files.mkdir(mode=0o700, exist_ok=True)
            (alice_files / "seed.bin").write_bytes(b"x" * (900 * 1024))
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as ac:
                login_resp = await ac.post(
                    "/api/server/login",
                    json={"username": "alice", "password": ALICE_PW},
                    headers={"Origin": ORIGIN},
                )
                assert login_resp.status_code == 200
                headers = {"Origin": ORIGIN, "X-RWB-Page-User": alice.id}

                # Launch first 80 KiB write and wait until it holds the reservation upstream.
                t1 = asyncio.create_task(
                    ac.post(
                        "/api/research/sessions",
                        content=b"a" * (80 * 1024),
                        headers={**headers, "Content-Type": "application/octet-stream"},
                    )
                )
                await asyncio.wait_for(first_entered.wait(), timeout=2.0)

                # Second concurrent 80 KiB write would push 900 + 80 + 80 = 1060 > 1024 KiB -> 507!
                r2 = await ac.post(
                    "/api/research/sessions",
                    content=b"b" * (80 * 1024),
                    headers={**headers, "Content-Type": "application/octet-stream"},
                )
                assert r2.status_code == 507
                assert r2.json()["error"] == "storage_quota_exceeded"

                release_first.set()
                r1 = await t1
                assert r1.status_code == 200

                # Once r1 finishes and releases in finally, a fresh 80 KiB write succeeds again.
                assert app.state.quota_tracker._reserved.get(alice.id, 0) == 0
                r3 = await ac.post(
                    "/api/research/sessions",
                    content=b"c" * (80 * 1024),
                    headers={**headers, "Content-Type": "application/octet-stream"},
                )
                assert r3.status_code == 200
                assert app.state.quota_tracker._reserved.get(alice.id, 0) == 0

                # Concurrent chunked transfers (no Content-Length) near quota.
                chunk_barrier = asyncio.Event()

                async def slow_chunks():
                    yield b"d" * (80 * 1024)
                    chunk_barrier.set()
                    await asyncio.sleep(0.05)
                    yield b"e" * (10 * 1024)

                async def second_chunks():
                    await asyncio.wait_for(chunk_barrier.wait(), timeout=2.0)
                    yield b"f" * (80 * 1024)

                res_a, res_b = await asyncio.gather(
                    ac.post("/api/research/sessions", content=slow_chunks(), headers=headers),
                    ac.post("/api/research/sessions", content=second_chunks(), headers=headers),
                )
                statuses = sorted([res_a.status_code, res_b.status_code])
                assert statuses == [200, 507]
                assert app.state.quota_tracker._reserved.get(alice.id, 0) == 0

    asyncio.run(_run_concurrent())


def test_gateway_quota_exempts_primary_account_and_delivery_channel_test(
    tmp_path: Path, monkeypatch, runtime_fake_processes
):
    monkeypatch.setenv("RWB_DEFAULT_USER_QUOTA_MB", "1")
    root = tmp_path / "server"
    root.mkdir(mode=0o700)
    accounts = AccountStore(root)
    admin = accounts.create_user("admin", ADMIN_PW, "admin", email="admin@example.com")
    alice = accounts.create_user("alice", ALICE_PW, "user", email="alice@example.com")

    cfg = _base_config(
        tmp_path / "runtime_pool",
        max_instances=10,
        idle_timeout_seconds=1800.0,
        evict_lru_on_capacity=True,
        primary_user_id=admin.id,
    )
    cfg = replace(cfg, root=tmp_path / "runtime_pool")
    pool = RuntimePool(cfg)

    async def upstream(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True, "path": request.url.path})

    client = httpx.AsyncClient(transport=httpx.MockTransport(upstream))
    app = create_gateway(accounts, pool, origin=ORIGIN, upstream=client, mcp_enabled=True)

    with TestClient(app, base_url=ORIGIN) as browser:
        admin_user_dir = cfg.root / "users" / admin.id
        admin_user_dir.mkdir(mode=0o700, exist_ok=True)
        admin_files = admin_user_dir / "research-web"
        admin_files.mkdir(mode=0o700, exist_ok=True)
        (admin_files / "system_data.bin").write_bytes(b"p" * (1200 * 1024))
        alice_user_dir = cfg.root / "users" / alice.id
        alice_user_dir.mkdir(mode=0o700, exist_ok=True)
        alice_files = alice_user_dir / "research-web"
        alice_files.mkdir(mode=0o700, exist_ok=True)
        (alice_files / "fill.bin").write_bytes(b"a" * (1200 * 1024))

        # Non-primary user over quota: mutating write still returns 507, but delivery channel test passes.
        _login(browser, "alice", ALICE_PW)
        blocked = browser.put(
            "/api/research/sessions/s1",
            json={"title": "blocked"},
            headers={"Origin": ORIGIN},
        )
        assert blocked.status_code == 507
        assert blocked.json()["error"] == "storage_quota_exceeded"

        channel_test = browser.post(
            "/api/research/delivery-channels/feishu-1/test",
            json={},
            headers={"Origin": ORIGIN},
        )
        assert channel_test.status_code == 200

        cleanup_post = browser.post(
            "/api/research/operations/storage/cleanup",
            json={"scope": "caches_and_logs"},
            headers={"Origin": ORIGIN},
        )
        assert cleanup_post.status_code == 200

        # Primary account over default 1 MiB resident data dir is NOT blocked on writes or channel tests.
        _login(browser, "admin", ADMIN_PW)
        admin_channel_test = browser.post(
            "/api/research/delivery-channels/feishu-1/test",
            json={},
            headers={"Origin": ORIGIN},
        )
        assert admin_channel_test.status_code == 200
        admin_write = browser.put(
            "/api/research/sessions/s1",
            json={"title": "primary-ok"},
            headers={"Origin": ORIGIN},
        )
        assert admin_write.status_code == 200
