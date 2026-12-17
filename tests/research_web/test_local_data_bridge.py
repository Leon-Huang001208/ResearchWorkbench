"""Tests for per-user Local Data Bridge and full non-primary tenant data isolation."""

from __future__ import annotations

import asyncio
import json
import logging
import multiprocessing
import os
import secrets
import sqlite3
import threading
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app.research_web import valuation
from app.research_web.datahub import DataHub, probes, providers, providers_wind
from app.research_web.datahub.bridge_client import bridge_execute, bridge_probe, bridge_status
from app.research_web.datahub.catalog import build_catalog
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.providers import ProviderError
from app.research_web.datahub.providers_wind_api import WindAPIQuery, WindClientAPIProvider
from app.research_web.datahub.research_snapshot_store import SnapshotSeries
from app.research_web.datahub.research_warehouse import ResearchWarehouse
from app.research_web.datahub.snapshots import Snapshots
from app.research_web.datahub.warehouse import WarehouseBridge
from app.research_web.multiuser.accounts import AccountStore
from app.research_web.multiuser.data_bridge import DataBridgeError, LocalDataBridgeBroker
from app.research_web.multiuser.gateway import _valuation_session, create_gateway
from app.research_web.multiuser.runtime import Backend
from app.research_web.store import Store, StoreError
from app.research_web.tenant_policy import GATEWAY_HEADER, local_data_bridge_required
from scripts import rwb_data_bridge as assistant
from scripts.rwb_data_bridge import LocalExecutor, run_once

ORIGIN = "https://rwb.tail1234.ts.net"
HOST = "rwb.tail1234.ts.net"


class _FakePool:
    def __init__(self, keys: dict[str, str]):
        self._keys = dict(keys)

    async def backend_for(self, user_id: str) -> Backend:
        return Backend("http://127.0.0.1:19999", self._keys[user_id])

    async def backend_for_readonly(self, user_id: str) -> Backend:
        return Backend("http://127.0.0.1:19999", self._keys[user_id])

    def verify_tenant_key(self, user_id: str, provided_key: str) -> bool:
        expected = self._keys.get(user_id)
        return bool(expected and provided_key == expected)

    async def close(self) -> None:
        return None


def _make_gateway(tmp_path: Path):
    root = tmp_path / "server"
    root.mkdir(mode=0o700)
    accounts = AccountStore(root)
    admin = accounts.create_user("admin", "AdminPass1234!", role="admin")
    alice = accounts.create_user("alice", "AlicePass1234!", role="user")
    bob = accounts.create_user("bob", "BobPass1234!", role="user")
    keys = {
        admin.id: "k" * 40,
        alice.id: "a" * 40,
        bob.id: "b" * 40,
    }
    pool = _FakePool(keys)
    app = create_gateway(accounts, pool, origin=ORIGIN, mcp_enabled=True)
    return app, accounts, pool, keys, admin, alice, bob


def test_broker_strict_user_isolation_and_roundtrip():
    async def _run():
        broker = LocalDataBridgeBroker()
        # Offline initially.
        assert (await broker.status("user-a"))["connected"] is False
        with pytest.raises(DataBridgeError) as offline:
            await broker.dispatch("user-a", {"capability": "market_bars", "source": "wind"})
        assert offline.value.code == "local_data_bridge_offline"

        # User A connects and polls in background.
        poll_task = asyncio.create_task(
            broker.poll(
                "user-a",
                client_id="alice-mac",
                host_platform="darwin",
                mode="rwb",
                sources=["wind", "tinysoft", "akshare"],
                wait_seconds=5.0,
            )
        )
        await asyncio.sleep(0.05)
        st = await broker.status("user-a")
        assert st["connected"] is True
        assert st["sources"] == ["wind", "tinysoft", "akshare"]
        # User B is still completely isolated & offline.
        assert (await broker.status("user-b"))["connected"] is False

        dispatch_task = asyncio.create_task(
            broker.dispatch(
                "user-a",
                {
                    "capability": "market_bars",
                    "source": "wind",
                    "parameters": {"asset": "600519.SH"},
                },
                timeout=5.0,
            )
        )
        job = await poll_task
        assert job is not None
        assert job["query"]["source"] == "wind"

        # User B cannot submit a result for User A's job.
        with pytest.raises(DataBridgeError) as cross:
            await broker.submit_result(
                "user-b",
                client_id="bob-win",
                job_id=job["job_id"],
                ok=True,
                result={"rows": [{"close": 1}]},
            )
        assert cross.value.status == 404

        # User A submits result.
        await broker.submit_result(
            "user-a",
            client_id="alice-mac",
            job_id=job["job_id"],
            ok=True,
            result={"rows": [{"date": "2026-12-10", "close": 1500.0}], "status": "complete"},
        )
        res = await dispatch_task
        assert res["rows"] == [{"date": "2026-12-10", "close": 1500.0}]

        # Disconnect immediately marks offline.
        await broker.disconnect("user-a", client_id="alice-mac")
        assert (await broker.status("user-a"))["connected"] is False

    asyncio.run(_run())


def test_gateway_bridge_routes_auth_and_isolation(tmp_path: Path):
    app, _accounts, _pool, keys, _admin, alice, bob = _make_gateway(tmp_path)
    with TestClient(app, base_url=ORIGIN) as client:
        # Mint PATs for Alice and Bob via admin session.
        login = client.post(
            "/api/server/login",
            json={"username": "admin", "password": "AdminPass1234!"},
            headers={"Origin": ORIGIN},
        )
        assert login.status_code == 200
        alice_pat = client.post(
            f"/api/server/users/{alice.id}/mcp-tokens",
            json={"label": "alice-bridge"},
            headers={"Origin": ORIGIN},
        ).json()["token"]
        bob_pat = client.post(
            f"/api/server/users/{bob.id}/mcp-tokens",
            json={"label": "bob-bridge"},
            headers={"Origin": ORIGIN},
        ).json()["token"]

        # Unauthenticated poll rejected.
        bad = client.post(
            "/api/server/data-bridge/poll",
            json={"client_id": "alice-win", "sources": ["wind"], "wait_seconds": 0},
        )
        assert bad.status_code == 401

        # Alice registers her local bridge (wait_seconds=0 -> 204).
        poll = client.post(
            "/api/server/data-bridge/poll",
            json={
                "client_id": "alice-win",
                "host_platform": "windows",
                "mode": "rwb",
                "sources": ["wind", "tinysoft", "eastmoney_fund"],
                "wait_seconds": 0,
            },
            headers={"Authorization": f"Bearer {alice_pat}"},
        )
        assert poll.status_code == 204

        # Alice's status visible via Bearer PAT.
        st_a = client.get(
            "/api/server/data-bridge/status",
            headers={"Authorization": f"Bearer {alice_pat}"},
        )
        assert st_a.status_code == 200
        assert st_a.json()["connected"] is True
        assert st_a.json()["sources"] == ["wind", "tinysoft", "eastmoney_fund"]

        # Bob's status is isolated and offline.
        st_b = client.get(
            "/api/server/data-bridge/status",
            headers={"Authorization": f"Bearer {bob_pat}"},
        )
        assert st_b.status_code == 200
        assert st_b.json()["connected"] is False

        # Internal tenant callback rejects missing/mismatched gateway key.
        denied = client.get(
            "/api/server/internal/data-bridge/status",
            headers={"X-RWB-Tenant-User": alice.id, GATEWAY_HEADER: keys[bob.id]},
        )
        assert denied.status_code == 403

        # Alice's own tenant backend reads Alice's bridge status.
        ok_internal = client.get(
            "/api/server/internal/data-bridge/status",
            headers={"X-RWB-Tenant-User": alice.id, GATEWAY_HEADER: keys[alice.id]},
        )
        assert ok_internal.status_code == 200
        assert ok_internal.json()["connected"] is True

        # End-to-end query dispatch through gateway between internal tenant and Alice's workstation.
        captured: dict[str, object] = {}

        def _worker():
            # Wait briefly for internal query to enqueue, then poll and reply.
            for _ in range(50):
                resp = client.post(
                    "/api/server/data-bridge/poll",
                    json={
                        "client_id": "alice-win",
                        "host_platform": "windows",
                        "mode": "rwb",
                        "sources": ["wind", "tinysoft"],
                        "wait_seconds": 1.0,
                    },
                    headers={"Authorization": f"Bearer {alice_pat}"},
                )
                if resp.status_code == 200:
                    job = resp.json()
                    captured["job"] = job
                    sub = client.post(
                        "/api/server/data-bridge/result",
                        json={
                            "client_id": "alice-win",
                            "job_id": job["job_id"],
                            "ok": True,
                            "result": {
                                "rows": [{"asset": "600519.SH", "close": 1688.0}],
                                "status": "complete",
                                "provider_id": "wind",
                                "source_url": "wind://local-workstation",
                            },
                        },
                        headers={"Authorization": f"Bearer {alice_pat}"},
                    )
                    captured["submit_status"] = sub.status_code
                    return

        thread = threading.Thread(target=_worker, daemon=True)
        thread.start()
        q_resp = client.post(
            "/api/server/internal/data-bridge/query",
            json={
                "query": {
                    "capability": "market_bars",
                    "source": "wind",
                    "parameters": {"asset": "600519.SH"},
                },
                "timeout_seconds": 5.0,
            },
            headers={"X-RWB-Tenant-User": alice.id, GATEWAY_HEADER: keys[alice.id]},
        )
        thread.join(timeout=5.0)
        assert q_resp.status_code == 200
        assert captured.get("submit_status") == 200
        assert q_resp.json()["result"]["rows"] == [{"asset": "600519.SH", "close": 1688.0}]


def test_catalog_and_providers_enforce_full_isolation_for_non_primary_tenant(monkeypatch):
    # Non-primary tenant with offline bridge: ZERO sources callable (even public ones!).
    offline_catalog = build_catalog(
        environ={"RWB_TENANT_MODE": "1"},
        local_bridge_status={"connected": False, "sources": []},
    )
    callable_offline = [
        src["id"] for src in offline_catalog["sources"] if src["readiness"]["callable"]
    ]
    assert callable_offline == []

    # Non-primary tenant with online bridge reporting wind + tinysoft + akshare: ONLY those 3 are callable.
    online_catalog = build_catalog(
        environ={"RWB_TENANT_MODE": "1"},
        local_bridge_status={"connected": True, "sources": ["wind", "tinysoft", "akshare"]},
    )
    callable_online = sorted(
        src["id"] for src in online_catalog["sources"] if src["readiness"]["callable"]
    )
    assert callable_online == ["akshare", "tinysoft", "wind"]

    # Primary tenant keeps normal host catalog (public sources remain callable without bridge).
    primary_catalog = build_catalog(
        environ={"RWB_TENANT_MODE": "1", "RWB_TENANT_PRIMARY": "1"},
        connection_statuses={},
    )
    callable_primary = {
        src["id"] for src in primary_catalog["sources"] if src["readiness"]["callable"]
    }
    assert "eastmoney_fund" in callable_primary
    assert "cls" in callable_primary

    # Non-primary tenant providers.fetch / probes / wind_api NEVER hit host adapters.
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.delenv("RWB_TENANT_PRIMARY", raising=False)
    monkeypatch.delenv("RWB_DATA_BRIDGE_URL", raising=False)
    assert local_data_bridge_required() is True

    async def _check_blocked():
        for source, cap, params in (
            (
                "wind",
                "market_bars",
                {"asset": "600519.SH", "start_date": "2026-12-01", "end_date": "2026-12-05"},
            ),
            (
                "tinysoft",
                "market_bars",
                {"asset": "600519.SH", "start_date": "2026-12-01", "end_date": "2026-12-05"},
            ),
            ("cls", "search_news", {"query": "ETF"}),
            ("eastmoney_fund", "fund_data", {"code": "510300"}),
        ):
            q = BusinessQuery(capability=cap, source=source, parameters=params)
            with pytest.raises(ProviderError) as exc:
                await providers.fetch(q)
            assert exc.value.args[0] == "local_data_bridge_unconfigured"

        with pytest.raises(ProviderError) as wind_exc:
            await providers_wind.fetch(
                BusinessQuery(
                    capability="market_bars",
                    source="wind",
                    parameters={
                        "asset": "600519.SH",
                        "start_date": "2026-12-01",
                        "end_date": "2026-12-05",
                    },
                )
            )
        assert wind_exc.value.args[0] == "local_data_bridge_unconfigured"

        p1 = await providers.probe("tinysoft")
        assert p1 == {"health": "unavailable", "failure_code": "local_data_bridge_offline"}
        p2 = await probes.probe_source("wind", {}, lambda _s: None)
        assert p2 == {"health": "unavailable", "failure_code": "local_data_bridge_offline"}

    asyncio.run(_check_blocked())

    # WindClientAPIProvider also refuses host SDK in non-primary tenant.
    api_provider = WindClientAPIProvider()
    with pytest.raises(ProviderError) as api_exc:
        api_provider._fetch_sync(
            WindAPIQuery(
                kind="calendar",
                market="CN",
                start_date="2026-12-01",
                end_date="2026-12-05",
                cutoff="2026-12-05T15:00:00+08:00",
            ),
            {"wind_calendar": "SSE"},
        )
    assert api_exc.value.args[0] == "local_data_bridge_required"


def test_gj_bridge_rejects_standalone_discovery_as_business_rows():
    from app.research_web.datahub.bridge_client import _decode_result
    from app.research_web.datahub.task_contracts import business_query

    for name, arguments in (
        ("get_index_constituents", {"index": "HSCI.HI"}),
        ("search_assets", {"market": "HK", "query": "腾讯"}),
        (
            "get_stock_kline",
            {
                "asset": "09988.HK",
                "adjustment": "none",
                "start_date": "20261210",
                "end_date": "20261216",
            },
        ),
    ):
        _, query = business_query(name, {"request_id": "bridge-check", **arguments})
        payload = {
            "provider_id": "ext_gjresearch",
            "metadata": {"adapter": "mcp_standalone"},
            "status": "complete",
            "rows": [{"name": "data_query", "inputSchema": {}}],
        }
        with pytest.raises(ProviderError, match="local_data_bridge_invalid_response"):
            _decode_result(payload, query)

    normalized = {"provider_id": "ext_gjresearch", "rows": [{"asset": "09988.HK"}]}
    assert _decode_result(normalized, query).rows == normalized["rows"]


def test_bridge_client_decodes_result_and_sets_metadata(tmp_path: Path, monkeypatch):
    key_file = tmp_path / "gateway.key"
    key_file.write_text("x" * 40, encoding="ascii")
    os.chmod(key_file, 0o600)
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.delenv("RWB_TENANT_PRIMARY", raising=False)
    monkeypatch.setenv("RWB_TENANT_USER", "user-1")
    monkeypatch.setenv("RWB_TENANT_GATEWAY_KEY_FILE", str(key_file))
    monkeypatch.setenv("RWB_DATA_BRIDGE_URL", "http://127.0.0.1:8089")
    monkeypatch.setenv("RWB_DATA_BRIDGE_HOST", HOST)

    def _handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["host"] == HOST
        assert request.headers[GATEWAY_HEADER] == "x" * 40
        assert request.headers["X-RWB-Tenant-User"] == "user-1"
        if request.url.path == "/api/server/internal/data-bridge/status":
            return httpx.Response(200, json={"connected": True, "sources": ["wind", "cls"]})
        if request.url.path == "/api/server/internal/data-bridge/query":
            body = json.loads(request.content)
            assert body["query"]["source"] == "cls"
            return httpx.Response(
                200,
                json={
                    "result": {
                        "rows": [{"title": "Local Headline"}],
                        "status": "complete",
                        "provider_id": "cls",
                        "source_url": "https://www.cls.cn/telegraph",
                    }
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(_handler)
    real_async_client = httpx.AsyncClient

    def _patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    async def _run():
        with patch(
            "app.research_web.datahub.bridge_client.httpx.AsyncClient", side_effect=_patched_client
        ):
            st = await bridge_status()
            assert st["connected"] is True
            assert st["sources"] == ["wind", "cls"]

            pr = await bridge_probe("cls")
            assert pr == {"health": "healthy", "failure_code": None}
            pr_miss = await bridge_probe("tinysoft")
            assert pr_miss == {
                "health": "unavailable",
                "failure_code": "local_data_bridge_source_unavailable",
            }

            res = await bridge_execute(
                BusinessQuery(capability="search_news", source="cls", parameters={"query": "ETF"})
            )
            assert res.status == "complete"
            assert res.rows == [{"title": "Local Headline"}]
            assert res.metadata["via_local_data_bridge"] is True

    asyncio.run(_run())


def test_client_script_run_once_executes_and_submits():
    class _FakeHTTP:
        def __init__(self):
            self.submitted = None

        def poll(self, *, mode, sources, wait_seconds):
            return 200, {
                "job_id": "job_12345678",
                "query": {"capability": "search_news", "source": "cls", "parameters": {"limit": 1}},
            }

        def submit_result(self, *, job_id, ok, result=None, error_code=None):
            self.submitted = (job_id, ok, result, error_code)
            return 200, {"ok": True}

    class _FakeExec(LocalExecutor):
        def __init__(self):
            self.mode = "standalone"

        def detect_sources(self):
            return ["cls"]

        def execute(self, query_payload):
            return {"rows": [{"title": "ok"}], "status": "complete", "provider_id": "cls"}

    fake_http = _FakeHTTP()
    processed = run_once(fake_http, _FakeExec(), wait_seconds=1.0)
    assert processed is True
    assert fake_http.submitted == (
        "job_12345678",
        True,
        {"rows": [{"title": "ok"}], "status": "complete", "provider_id": "cls"},
        None,
    )


def test_asset_directory_blocked_for_non_primary_tenant(tmp_path: Path, monkeypatch):
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.delenv("RWB_TENANT_PRIMARY", raising=False)
    from app.research_web.store import Store

    service = DataHub(Store(tmp_path / "rw"))
    with pytest.raises(StoreError) as exc:
        asyncio.run(service._asset_directory())
    assert exc.value.code == "local_data_bridge_required"


def test_client_bundle_endpoint_and_local_env_loader(tmp_path: Path, monkeypatch):
    import io
    import zipfile

    from scripts.rwb_data_bridge import load_local_env_file

    # Local env loader reads KEY=VALUE without overriding existing environment variables.
    env_file = tmp_path / ".rwb-bridge.env"
    env_file.write_text(
        "# comment\nRWB_BRIDGE_TOKEN=rwb_pat_from_file\nCJ_KEY=my_cj_key\n", encoding="utf-8"
    )
    monkeypatch.delenv("RWB_BRIDGE_TOKEN", raising=False)
    monkeypatch.setenv("CJ_KEY", "already_set")
    load_local_env_file(env_file)
    assert os.environ["RWB_BRIDGE_TOKEN"] == "rwb_pat_from_file"
    assert os.environ["CJ_KEY"] == "already_set"

    app, _accounts, _pool, _keys, _admin, _alice, _bob = _make_gateway(tmp_path)
    with TestClient(app, base_url=ORIGIN) as client:
        # Unauthenticated download denied.
        anon = client.get("/api/server/data-bridge/client-bundle")
        assert anon.status_code == 401

        login = client.post(
            "/api/server/login",
            json={"username": "alice", "password": "AlicePass1234!"},
            headers={"Origin": ORIGIN},
        )
        assert login.status_code == 200

        resp = client.get(
            "/api/server/data-bridge/client-bundle",
            headers={"X-Forwarded-Prefix": "/rwb"},
        )
        assert resp.status_code == 200
        status_resp = client.get("/api/server/data-bridge/status")
        assert status_resp.status_code == 200
        assert status_resp.json()["required"] is True
        assert status_resp.json()["connected"] is False
        assert resp.headers["content-type"] == "application/zip"
        with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
            names = set(zf.namelist())
            assert "rwb-local-data-bridge/rwb_data_bridge.py" in names
            assert "rwb-local-data-bridge/start-windows.bat" in names
            assert "rwb-local-data-bridge/start-macos.command" in names
            assert "rwb-local-data-bridge/README.txt" in names
            assert "rwb-local-data-bridge/wheels/cjpy-0.5.2-py3-none-any.whl" in names
            bat_text = zf.read("rwb-local-data-bridge/start-windows.bat").decode("utf-8")
            assert f"{ORIGIN}/rwb" in bat_text

        # Creating a personal token without ttl_days defaults to permanent (expires_at is None).
        tok_resp = client.post(
            "/api/server/me/mcp-tokens",
            json={"label": "office-pc"},
            headers={"Origin": ORIGIN},
        )
        assert tok_resp.status_code == 201
        tok_body = tok_resp.json()
        assert tok_body["token"].startswith("rwb_pat_")
        assert tok_body["item"]["expires_at"] is None


@pytest.mark.asyncio
async def test_bridge_offline_returns_explicit_code_in_broker_and_discovery(monkeypatch):
    from app.research_web.client import RuntimeFailure
    from app.research_web.datahub import bridge_client, broker
    from app.research_web.datahub.contracts import BusinessQuery
    from app.research_web.discovery.models import DiscoveryError
    from app.research_web.discovery.reading import build_feed
    from app.research_web.store import StoreError

    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.delenv("RWB_TENANT_PRIMARY", raising=False)
    monkeypatch.setattr(
        bridge_client, "bridge_status", lambda **_k: {"connected": False, "sources": []}
    )

    query = BusinessQuery(capability="search_news", parameters={"limit": 10})
    with pytest.raises(StoreError) as exc:
        broker.resolve(query)
    assert exc.value.code == "local_data_bridge_offline"
    assert exc.value.status == 503

    async def failing_reader(*_args, **_kwargs):
        raise RuntimeFailure("offline", "local_data_bridge_offline")

    with pytest.raises(DiscoveryError) as disc_exc:
        await build_feed(failing_reader, None, "medium", "2026-12-11T00:00:00Z", 20)
    assert disc_exc.value.code == "local_data_bridge_offline"
    assert disc_exc.value.status == 503


@pytest.mark.asyncio
async def test_bridge_version_diagnostics_clear_cache_and_autostart_bundle(tmp_path):
    import io
    import zipfile

    from app.research_web.multiuser.data_bridge import (
        BRIDGE_LATEST_VERSION,
        LocalDataBridgeBroker,
        build_client_bundle_zip,
    )
    from scripts.rwb_data_bridge import LocalExecutor, LocalQueryCache

    broker = LocalDataBridgeBroker()
    await broker.poll(
        "user-old",
        client_id="old-mac-01",
        client_version="1.0.0",
        host_platform="darwin",
        mode="standalone",
        sources=["cls"],
        wait_seconds=0.0,
    )
    old_status = await broker.status("user-old")
    assert old_status["connected"] is True
    assert old_status["client_version"] == "1.0.0"
    assert old_status["latest_version"] == BRIDGE_LATEST_VERSION
    assert old_status["update_available"] is True

    await broker.poll(
        "user-new",
        client_id="new-mac-01",
        client_version=BRIDGE_LATEST_VERSION,
        host_platform="darwin",
        mode="standalone",
        sources=["cls"],
        wait_seconds=0.0,
    )
    new_status = await broker.status("user-new")
    assert new_status["update_available"] is False

    # Verify executor remote control tasks: bridge.diagnose & bridge.clear_cache
    cache = LocalQueryCache(tmp_path / "cache")
    cache.put(
        {"capability": "market_bars", "source": "cls", "parameters": {}},
        {"status": "complete", "rows": [{"x": 1}]},
    )
    executor = LocalExecutor(mode="standalone", cache=cache)
    diag = executor.execute({"capability": "bridge.diagnose"})
    assert diag["ok"] is True
    assert diag["client_version"] == BRIDGE_LATEST_VERSION
    assert "wind" in diag["diagnostics"] and "tinysoft" in diag["diagnostics"]
    assert diag["cache_stats"]["entries"] == 1

    cleared = executor.execute({"capability": "bridge.clear_cache"})
    assert cleared["ok"] is True
    assert cleared["cleared"] == 1
    assert cleared["cache_stats"]["entries"] == 0

    # Verify starter zip includes macOS & Windows autostart scripts
    project_root = Path(__file__).resolve().parents[2]
    zip_bytes = build_client_bundle_zip("https://example.com/rwb", project_root)
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        names = set(zf.namelist())
        assert "rwb-local-data-bridge/enable-autostart-macos.command" in names
        assert "rwb-local-data-bridge/disable-autostart-macos.command" in names
        assert "rwb-local-data-bridge/enable-autostart-windows.bat" in names
        assert "rwb-local-data-bridge/disable-autostart-windows.bat" in names


# Synthetic personal valuation jobs and failure paths.
PERSONAL = "/api/server/me/valuation/personal"
SHARED = "/api/server/me/valuation/shared"
POLL = "/api/server/data-bridge/poll"
CONFIRM = "/api/server/data-bridge/confirm"
RESULT = "/api/server/data-bridge/result"
QUERY = {"symbol": "600000.SH", "source": "wind"}
DEVICE = {
    "client_id": "synthetic-mac",
    "client_version": assistant.BRIDGE_CLIENT_VERSION,
    "sources": ["wind"],
    "wait_seconds": 0,
}


def _allow(pilot, user_id, grant_id):
    pilot.allow_personal(user_id, grant_id, datetime.now(UTC) + timedelta(minutes=10))


async def _issue_bridge_bearer(client, page, pilot=None):
    response = await client.post(
        "/api/server/me/mcp-tokens", headers=page, json={"label": "synthetic-bridge"}
    )
    assert response.status_code == 201
    if pilot is not None:
        _allow(pilot, page["X-RWB-Page-User"], response.json()["item"]["id"])
    return {"Authorization": f"Bearer {response.json()['token']}"}


async def synthetic_gateway(tmp_path, grants_factory=lambda users: (), *, pilot=...):
    if pilot is ...:
        pilot = valuation.ValuationPilot()
    root = tmp_path / "server"
    root.mkdir(mode=0o700)
    accounts = AccountStore(root)
    users, headers, bearers = {}, {}, {}
    for name in ("admin", "alice", "bob"):
        password = secrets.token_urlsafe(24)
        user = accounts.create_user(name, password, role="admin" if name == "admin" else "user")
        users[name] = user
        session, _ = accounts.login(name, password)
        headers[name] = {
            "Cookie": f"rwb_session={session}",
            "Origin": ORIGIN,
            "X-RWB-Page-User": user.id,
            "X-RWB-Valuation-Session": _valuation_session(session),
        }
    for grant in grants_factory(users):
        pilot.publish(grant)
    app = create_gateway(
        accounts,
        SimpleNamespace(primary_user_id=users["admin"].id),
        origin=ORIGIN,
        mcp_enabled=True,
        valuation_pilot=pilot,
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
        for name, page in headers.items():
            bearers[name] = await _issue_bridge_bearer(
                client, page, pilot if name != "admin" else None
            )
    return app, accounts, users, headers, bearers


def reply(job, value=0):
    return {
        "client_id": DEVICE["client_id"],
        "job_id": job["job_id"],
        "ok": True,
        "result": {
            "fields": {"close": {"status": "ok", "value": value}},
            "data_date": None,
            "collected_at": "2026-12-11T08:00:00Z",
        },
    }


async def confirm_job(client, bearer, job):
    body = {"client_id": DEVICE["client_id"], "job_id": job["job_id"]}
    return await client.post(CONFIRM, headers=bearer, json=body)


async def claim(client, headers, bearer, *, confirm=True):
    assert (await client.post(POLL, headers=bearer, json=DEVICE)).status_code == 204
    pending = asyncio.create_task(client.post(PERSONAL, headers=headers, json=QUERY))
    response = await client.post(POLL, headers=bearer, json={**DEVICE, "wait_seconds": 3})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    job = response.json()
    assert job["query"] == valuation.personal_query(**QUERY)
    if confirm:
        ack = await confirm_job(client, bearer, job)
        assert ack.status_code == 200 and ack.json() == {"ok": True}
    return pending, job


@pytest.mark.asyncio
async def test_personal_pilot_is_required_even_with_a_valid_device(tmp_path):
    app, _, _, headers, bearers = await synthetic_gateway(tmp_path, pilot=None)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
        for _ in range(2):  # First offline, then online with a valid personal token.
            denied = await client.post(PERSONAL, headers=headers["alice"], json=QUERY)
            assert (
                denied.status_code == 403 and denied.json()["error"]["code"] == "permission_denied"
            )
            assert (
                await client.post(POLL, headers=bearers["alice"], json=DEVICE)
            ).status_code == 204


@pytest.mark.asyncio
async def test_personal_grant_replacement_does_not_revive_existing_job(tmp_path):
    pilot = valuation.ValuationPilot()
    app, _, users, headers, bearers = await synthetic_gateway(tmp_path, pilot=pilot)
    page, bearer, uid = headers["alice"], bearers["alice"], users["alice"].id
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
        other = await _issue_bridge_bearer(client, page)
        assert (await client.post(POLL, headers=other, json=DEVICE)).status_code == 204
        assert (await client.post(PERSONAL, headers=page, json=QUERY)).status_code == 403
        for confirmed in (False, True):
            pending, job = await claim(client, page, bearer, confirm=confirmed)
            grant_id = app.state.data_bridge.personal_binding(uid)[0]
            pilot.revoke_personal(uid, grant_id)
            _allow(pilot, uid, grant_id)
            if not confirmed:
                assert (await confirm_job(client, bearer, job)).status_code in {403, 404}
            await client.post(RESULT, headers=bearer, json=reply(job, 4853971261))
            denied = await asyncio.wait_for(pending, 3)
            assert denied.status_code == 403 and "4853971261" not in denied.text
        state = app.state.data_bridge._users[uid]
        assert not state.in_flight and not state.queue


@pytest.mark.asyncio
async def test_personal_disconnect_retires_claim_before_and_after_confirmation(tmp_path):
    app, _, users, headers, bearers = await synthetic_gateway(tmp_path)
    bearer = bearers["alice"]
    disconnect = asyncio.Event()
    observed = asyncio.Event()

    async def gateway(scope, receive, send):
        if scope["path"] != PERSONAL:
            return await app(scope, receive, send)
        body_complete = False

        async def receive_page():
            nonlocal body_complete
            if not body_complete:
                message = await receive()
                body_complete = not message.get("more_body", False)
                return message
            # Keep the ASGI coroutine alive. Cancelling the client task skips
            # the HTTP middleware's handling of a real disconnect message.
            await disconnect.wait()
            observed.set()
            return {"type": "http.disconnect"}

        await app(scope, receive_page, send)

    transport = httpx.ASGITransport(app=gateway)
    async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as client:
        for confirmed, marker in ((False, 5426813972), (True, 6952741836)):
            disconnect.clear()
            observed.clear()
            pending, job = await claim(client, headers["alice"], bearer, confirm=confirmed)
            disconnect.set()
            response = await asyncio.wait_for(pending, 3)
            assert observed.is_set() and response.status_code == 499
            state = app.state.data_bridge._users[users["alice"].id]
            assert not state.queue and not state.in_flight
            assert (await confirm_job(client, bearer, job)).status_code == 404
            late = await client.post(RESULT, headers=bearer, json=reply(job, marker))
            assert late.status_code == 404 and str(marker) not in response.text + late.text
            assert len(state.personal_starts) == int(confirmed)


@pytest.mark.asyncio
async def test_only_single_use_confirmations_consume_personal_budget(tmp_path):
    app, _, _, headers, bearers = await synthetic_gateway(tmp_path)
    page, bearer = headers["alice"], bearers["alice"]
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
        assert (await client.post(POLL, headers=bearer, json=DEVICE)).status_code == 204
        for index in range(10):
            pending = asyncio.create_task(client.post(PERSONAL, headers=page, json=QUERY))
            poll = await client.post(POLL, headers=bearer, json={**DEVICE, "wait_seconds": 3})
            assert poll.status_code == 200
            job = poll.json()
            if index == 0:
                busy = await client.post(PERSONAL, headers=page, json=QUERY)
                assert (
                    busy.status_code == 429
                    and busy.json()["error"]["code"] == "local_data_bridge_busy"
                )
                assert (await confirm_job(client, bearers["bob"], job)).status_code == 404
                assert (
                    await client.post(RESULT, headers=bearer, json=reply(job))
                ).status_code == 404
            assert (await confirm_job(client, bearer, job)).status_code == 200
            if index == 0:
                assert (await confirm_job(client, bearer, job)).status_code == 404
            assert (await client.post(RESULT, headers=bearer, json=reply(job))).status_code == 200
            assert (await asyncio.wait_for(pending, 3)).status_code == 200
        limited = await client.post(PERSONAL, headers=page, json=QUERY)
        assert limited.status_code == 429 and limited.json()["error"]["code"] == "rate_limited"
        assert (await client.post(POLL, headers=bearer, json=DEVICE)).status_code == 204


@pytest.mark.asyncio
async def test_gateway_session_and_device_revocation(tmp_path):
    app, accounts, users, headers, bearers = await synthetic_gateway(tmp_path)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
        alice = headers["alice"]
        bearer = bearers["alice"]
        uid = users["alice"].id
        response = await client.post(PERSONAL, headers=alice, json=QUERY)
        assert response.json()["error"]["code"] == "local_data_bridge_offline"
        await client.post(POLL, headers=bearer, json={**DEVICE, "client_version": "2.2.0"})
        response = await client.post(PERSONAL, headers=alice, json=QUERY)
        assert response.json()["error"]["code"] == "bridge_upgrade_required"
        old = {**DEVICE, "client_version": "2.2.0", "wait_seconds": 2}
        ordinary = asyncio.create_task(app.state.data_bridge.dispatch(uid, {"capability": "probe"}))
        legacy = await client.post(POLL, headers=bearer, json=old)
        assert legacy.json()["query"] == {"capability": "probe"}
        result = {**reply(legacy.json()), "result": {"ok": True}}
        assert (await client.post(RESULT, headers=bearer, json=result)).status_code == 200
        assert await asyncio.wait_for(ordinary, 3) == {"ok": True}
        wrong_page = {**alice, "X-RWB-Page-User": users["bob"].id}
        assert (await client.post(PERSONAL, headers=wrong_page, json=QUERY)).status_code == 401
        pending, job = await claim(client, alice, bearer)
        accounts.revoke_all_sessions(uid)
        await client.post(RESULT, headers=bearer, json=reply(job, 81726354))
        response = await asyncio.wait_for(pending, 3)
        assert response.status_code == 401 and "81726354" not in response.text
        pending, job = await claim(client, headers["bob"], bearers["bob"])
        revoked = await client.post(
            f"/api/server/users/{users['bob'].id}/mcp-tokens/revoke-all", headers=headers["admin"]
        )
        assert revoked.status_code == 200
        assert revoked.json() == {"ok": True, "revoked": 1}
        assert (await asyncio.wait_for(pending, 3)).status_code == 403
        late = await client.post(RESULT, headers=bearers["bob"], json=reply(job))
        assert late.status_code == 401
        for state in app.state.data_bridge._users.values():
            assert not state.queue and not state.in_flight


@pytest.mark.asyncio
async def test_reject_raw_results_and_error_text(tmp_path):
    app, _, _, headers, bearers = await synthetic_gateway(tmp_path)
    marker = "private-synthetic-marker"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
        bearer = bearers["alice"]
        for key in ("rows", "metadata", "missing", "error_code", "quota_exceeded"):
            pending, job = await claim(client, headers["alice"], bearer)
            body = reply(job)
            if key in {"quota_exceeded", "error_code"}:
                body.update(
                    ok=False, result=None, error_code=key if key == "quota_exceeded" else marker
                )
            else:
                body["result"][key] = marker
            ack = await client.post(RESULT, headers=bearer, json=body)
            response = await asyncio.wait_for(pending, 3)
            assert marker not in ack.text + response.text
            if key == "quota_exceeded":
                assert ack.status_code == 200 and response.status_code == 429
            else:
                assert ack.status_code == 400
                assert response.json()["error"]["code"] == "invalid_bridge_result"


@pytest.mark.asyncio
async def test_replacement_timeout_and_cancel_do_not_reassign_jobs():
    broker = LocalDataBridgeBroker()
    device = dict(DEVICE, mode="standalone", grant_id="first", host_platform="darwin")
    query = valuation.personal_query(**QUERY)

    async def authorize():
        return None

    with pytest.raises(DataBridgeError, match="permission_denied"):
        await broker.dispatch("alice", query)
    for replacement in ({"client_id": "other-device"}, {"grant_id": "second"}):
        await broker.poll("alice", **device)
        pending = asyncio.create_task(broker.dispatch("alice", query, authorize=authorize))
        await asyncio.sleep(0)
        assert broker._users["alice"].queue
        assert await broker.poll("alice", **{**device, **replacement}) is None
        with pytest.raises(DataBridgeError, match="local_data_bridge_reconnected"):
            await pending
    await broker.poll("alice", **device)
    for cancel in (True, False):
        pending = asyncio.create_task(
            broker.dispatch("alice", query, authorize=authorize, timeout=1)
        )
        job = await broker.poll("alice", **{**device, "wait_seconds": 2})
        assert job
        if cancel:
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
        else:
            with pytest.raises(DataBridgeError, match="local_data_bridge_timeout"):
                await pending
        assert not broker._users["alice"].in_flight and not broker._users["alice"].queue
        with pytest.raises(DataBridgeError, match="bridge_job_not_found"):
            await broker.confirm(
                "alice", client_id=DEVICE["client_id"], grant_id="first", job_id=job["job_id"]
            )
        with pytest.raises(DataBridgeError, match="bridge_job_not_found"):
            await broker.submit_result("alice", grant_id="first", **reply(job))


def test_standalone_handles_partial_and_reordered_wind_columns(monkeypatch):
    wind = Mock()
    monkeypatch.setattr(assistant, "_module_available", lambda name: name == "WindPy")
    monkeypatch.setattr(
        assistant, "importlib", SimpleNamespace(import_module=lambda _: SimpleNamespace(w=wind))
    )
    query = valuation.personal_query(**QUERY)

    def read(columns, data, symbol=QUERY["symbol"]):
        wind.wss.return_value = SimpleNamespace(
            ErrorCode=0, Codes=[symbol], Fields=columns, Data=data
        )
        result = assistant._personal_valuation(query)
        return valuation.personal_valuation(**QUERY, result=result)["fields"]

    partial = read(["CLOSE", "PB_LF"], [[0], [1.25]])
    assert partial["close"] == {"status": "ok", "value": 0}
    assert partial["pb"] == {"status": "ok", "value": 1.25}
    assert partial["pe_ttm"] == {"status": "missing", "value": None}
    assert partial["pb_mrq"] == {"status": "unsupported", "value": None}
    reordered = read(["PB_LF", "close", "Pe_Ttm"], [[1.25], [0], [-7]])
    assert [reordered[name]["value"] for name in ("close", "pe_ttm", "pb")] == [0, -7, 1.25]
    for columns, data in (
        (["CLOSE", "close"], [[0], [1]]),
        (["CLOSE", "OTHER"], [[0], [1]]),
        (["CLOSE", "PE_TTM"], [[0]]),
        (["CLOSE"], [[0], [1]]),
        (["CLOSE"], [[0, 1]]),
        (["CLOSE"], [[]]),
    ):
        with pytest.raises(assistant._ValuationFailure, match="invalid_bridge_result"):
            read(columns, data)
    with pytest.raises(assistant._ValuationFailure, match="invalid_bridge_result"):
        read(["CLOSE"], [[0]], symbol="600001.SH")


def test_standalone_minimizes_before_submit_and_never_retries(monkeypatch, caplog):
    marker = "private-synthetic-marker"
    wind = Mock()
    wind.wss.return_value = SimpleNamespace(
        ErrorCode=0,
        Codes=[QUERY["symbol"]],
        Fields=["CLOSE", "PE_TTM", "PB_LF"],
        Data=[[0], [marker], [1.2]],
        metadata=marker,
    )
    monkeypatch.setattr(assistant, "_module_available", lambda name: name == "WindPy")
    monkeypatch.setattr(
        assistant, "importlib", SimpleNamespace(import_module=lambda _: SimpleNamespace(w=wind))
    )
    client = Mock()
    client.poll.return_value = (
        200,
        {"job_id": "synthetic-job", "query": valuation.personal_query(**QUERY)},
    )
    client.submit_result.side_effect = RuntimeError(marker)
    executor = SimpleNamespace(mode="standalone", detect_sources=lambda: ["wind"])
    cache_write = Mock()
    monkeypatch.setattr(assistant.LocalQueryCache, "put", cache_write)
    assistant.LocalQueryCache.put(marker)
    cache_write.assert_called_once_with(marker)
    cache_write.reset_mock()
    client.confirm.return_value = (404, {})
    assistant.run_once(client, executor)
    client.confirm.assert_called_once_with(job_id="synthetic-job")
    wind.wss.assert_not_called()
    client.submit_result.assert_not_called()
    client.confirm.return_value = (200, {"ok": True})
    assert assistant.run_once(client, executor)
    wind.wss.assert_called_once_with(QUERY["symbol"], "close,pe_ttm,pb_lf")
    client.submit_result.assert_called_once()
    result = client.submit_result.call_args.kwargs["result"]
    assert marker not in json.dumps(result) + caplog.text
    assert result["data_date"] is None
    assert result["fields"]["pb_mrq"]["status"] == "unsupported"
    assert result["fields"]["close"] == {"status": "ok", "value": 0}
    assert result["fields"]["pe_ttm"]["status"] == "missing"
    valuation.personal_valuation(**QUERY, result=result)
    wind.wss.side_effect = RuntimeError(marker)
    client.submit_result.reset_mock()
    assert assistant.run_once(client, executor)
    client.submit_result.assert_called_once_with(
        job_id="synthetic-job", ok=False, error_code="source_unavailable"
    )
    assert not cache_write.called
    assert marker not in caplog.text


@pytest.mark.asyncio
async def test_same_user_relogin_retires_only_replaced_session(tmp_path):
    pilot = valuation.ValuationPilot()
    app, accounts, _, _, _ = await synthetic_gateway(tmp_path, pilot=pilot)
    password = secrets.token_urlsafe(24)
    user = accounts.create_user("carol", password)
    other, _ = accounts.login("carol", password)
    origin = {"Origin": ORIGIN}
    login = "/api/server/login"
    credentials = {"username": "carol", "password": password}
    key = "X-RWB-Valuation-Session"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
        assert (await client.post(login, headers=origin, json=credentials)).status_code == 200
        me = await client.get("/api/server/me")
        assert me.headers["cache-control"] == "no-store"
        first = me.json()["valuation_session"]
        old = client.cookies["rwb_session"]
        assert old not in me.text and accounts.authenticate(first) is None
        page = {**origin, "X-RWB-Page-User": user.id}
        bearer = await _issue_bridge_bearer(client, page, pilot)
        for invalid in (page, {**page, key: "f" * 64}, {**page, key: _valuation_session(other)}):
            assert (await client.post(PERSONAL, headers=invalid, json=QUERY)).status_code == 401
        wrong = {**credentials, "password": secrets.token_urlsafe(24)}
        assert (await client.post(login, headers=origin, json=wrong)).status_code == 401
        assert accounts.authenticate(old) == user
        prior = {**page, key: first}
        pending, job = await claim(client, prior, bearer)
        assert (await client.post(login, headers=origin, json=credentials)).status_code == 200
        assert accounts.authenticate(old) is None and accounts.authenticate(other) == user
        second = (await client.get("/api/server/me")).json()["valuation_session"]
        assert second != first
        await client.post(RESULT, headers=bearer, json=reply(job, 69172532))
        response = await asyncio.wait_for(pending, 3)
        assert response.status_code == 401 and "69172532" not in response.text
        assert (await client.post(PERSONAL, headers=prior, json=QUERY)).status_code == 401
        params = {"symbol": QUERY["symbol"]}
        assert (await client.get(SHARED, headers=prior, params=params)).status_code == 401
        current = {**page, key: second}
        assert (await client.get(SHARED, headers=current, params=params)).status_code == 200
        assert (await client.post(POLL, headers=bearer, json=DEVICE)).status_code == 204


def _retention_hits(root, logs, marker):
    # SQLite INTEGER values are binary on disk. Check decoded rows as well as raw files.
    needle = str(marker)
    hits = set()
    if needle in logs:
        hits.add("logs")
    for path in root.rglob("*"):
        if path.is_symlink() or not path.is_file():
            continue
        content = path.read_bytes()
        if needle.encode() in content:
            hits.add("files")
        if content.startswith(b"SQLite format 3\0"):
            with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
                if any(needle in row for row in db.iterdump()):
                    hits.add("sqlite")
    return hits


@pytest.mark.asyncio
async def test_personal_valuation_is_delivered_once_only_to_requesting_page(
    tmp_path, monkeypatch, caplog
):
    app, _, users, headers, bearers = await synthetic_gateway(tmp_path)
    markers = {"alice": 8172635492, "bob": 9138426735}
    control = 7625391841
    caplog.set_level(logging.DEBUG)
    logging.getLogger(__name__).info("synthetic control %d", control)
    # Asset observations persist through Store.save. Exercise that exact write on a
    # temporary store before monitoring every Store instance used by the gateway.
    store = Store(tmp_path / "control")
    store.data["asset_observations"]["sample"] = {"close": control}
    save = Mock(wraps=store.save)
    monkeypatch.setattr(Store, "save", save)
    store.save()
    save.assert_called_once_with()
    save.reset_mock()
    save.side_effect = AssertionError("unexpected observation write")
    with closing(sqlite3.connect(tmp_path / "control.sqlite")) as db:
        db.execute("CREATE TABLE sample (value INTEGER)")
        db.execute("INSERT INTO sample VALUES (?)", (control,))
        db.commit()
    control_hits = _retention_hits(tmp_path, caplog.text, control)
    assert control_hits == {"logs", "files", "sqlite"}

    writes = {"Store.save": save}
    for owner, method in (
        (WarehouseBridge, "ingest"),
        (ResearchWarehouse, "ingest"),
        (SnapshotSeries, "ingest"),
        (Snapshots, "publish"),
    ):
        spy = Mock()
        monkeypatch.setattr(owner, method, spy)
        getattr(owner, method)(control)
        spy.assert_called_once_with(control)
        spy.reset_mock()
        writes[f"{owner.__name__}.{method}"] = spy
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
        shared = await client.get(
            SHARED, params={"symbol": QUERY["symbol"]}, headers=headers["alice"]
        )
        assert shared.json()["status"] == "denied"
        requests = await asyncio.gather(
            *(claim(client, headers[name], bearers[name]) for name in markers)
        )
        for name, (pending, job) in zip(markers, requests, strict=True):
            body = reply(job, markers[name])
            other = "bob" if name == "alice" else "alice"
            assert (await client.post(RESULT, headers=bearers[other], json=body)).status_code == 404
            assert (await client.post(RESULT, headers=bearers[name], json=body)).status_code == 200
            response = await asyncio.wait_for(pending, 3)
            assert response.headers["cache-control"] == "no-store"
            assert response.headers["x-accel-buffering"] == "no"
            assert response.json()["fields"]["close"]["value"] == markers[name]
            assert str(markers[other]) not in response.text
            assert (await client.post(RESULT, headers=bearers[name], json=body)).status_code == 404
            state = app.state.data_bridge._users[users[name].id]
            assert not state.queue and not state.in_flight
    assert not [name for name, spy in writes.items() if spy.called]
    for marker in markers.values():
        hits = _retention_hits(tmp_path, caplog.text, marker)
        assert not hits


def _run_first_gateway(tmp_path, sender):
    async def run():
        app, _, users, headers, bearers = await synthetic_gateway(tmp_path)
        page, bearer = headers["alice"], bearers["alice"]
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url=ORIGIN) as client:
            pending, completed = await claim(client, page, bearer)
            body = reply(completed, 5193782641)
            assert (await client.post(RESULT, headers=bearer, json=body)).status_code == 200
            delivered = await asyncio.wait_for(pending, 3)
            assert delivered.json()["fields"]["close"]["value"] == 5193782641
            pending, abandoned = await claim(client, page, bearer)
            pending.cancel()
            with pytest.raises(asyncio.CancelledError):
                await pending
            late = reply(abandoned, 6392841752)
            assert (await client.post(RESULT, headers=bearer, json=late)).status_code == 404
            # Only synthetic credentials and task IDs cross the pipe, never via argv or disk.
            grant_id = app.state.data_bridge.personal_binding(users["alice"].id)[0]
            sender.send((users["admin"].id, page, bearer, grant_id, completed, abandoned))

    with sender:
        asyncio.run(run())


@pytest.mark.asyncio
async def test_personal_valuation_cannot_replay_after_process_restart(tmp_path):
    context = multiprocessing.get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    with receiver, sender:
        process = context.Process(target=_run_first_gateway, args=(tmp_path, sender))
        process.start()
        sender.close()
        try:
            assert receiver.poll(60), "first gateway stalled"
            admin, page, bearer, grant_id, completed, abandoned = receiver.recv()
            process.join(15)
            assert process.exitcode == 0
        finally:
            if process.is_alive():
                process.kill()
                process.join()
            process.close()

    pilot = valuation.ValuationPilot()
    _allow(pilot, page["X-RWB-Page-User"], grant_id)
    app = create_gateway(
        AccountStore(tmp_path / "server"),
        SimpleNamespace(primary_user_id=admin),
        valuation_pilot=pilot,
        origin=ORIGIN,
        mcp_enabled=True,
    )
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ORIGIN) as client:
        stale = await client.post(PERSONAL, headers=page, json=QUERY)
        assert stale.status_code == 401 and stale.json()["error"]["code"] == "session_revoked"
        me = await client.get("/api/server/me", headers=page)
        assert me.status_code == 200
        page["X-RWB-Valuation-Session"] = me.json()["valuation_session"]
        pending, fresh = await claim(client, page, bearer)
        for job, marker in ((completed, 5193782641), (abandoned, 6392841752)):
            assert (await confirm_job(client, bearer, job)).status_code == 404
            rejected = await client.post(RESULT, headers=bearer, json=reply(job, marker))
            assert rejected.status_code == 404
            assert rejected.json()["error"]["code"] == "bridge_job_not_found"
            assert str(marker) not in rejected.text
        assert (await client.post(RESULT, headers=bearer, json=reply(fresh))).status_code == 200
        assert (await asyncio.wait_for(pending, 3)).json()["fields"]["close"]["value"] == 0
    for marker in (5193782641, 6392841752):
        assert not _retention_hits(tmp_path, "", marker)


@pytest.mark.asyncio
async def test_q19_multi_device_coexistence_capability_routing_and_disconnect(tmp_path):
    """Q19: Same user runs Mac mini + MacBook Pro bridges concurrently without kicking each other."""
    from app.research_web.multiuser.data_bridge import DataBridgeError, LocalDataBridgeBroker

    broker = LocalDataBridgeBroker()
    # Device 1: Mac mini (primary node, akshare + cls, no reports mounted)
    await broker.poll(
        "huangyongjia",
        client_id="mac-mini-01",
        device_name="Mac-mini",
        device_role="primary",
        client_version="2.4.0",
        host_platform="darwin",
        mode="rwb",
        sources=["akshare", "cls"],
        reports_mounted=False,
        wait_seconds=0.0,
    )
    # Device 2: MacBook Pro (data node, eastmoney_fund + reports mounted)
    await broker.poll(
        "huangyongjia",
        client_id="mbp-01",
        device_name="MacBook-Pro",
        device_role="data",
        client_version="2.4.0",
        host_platform="darwin",
        mode="standalone",
        sources=["eastmoney_fund", "cls"],
        reports_mounted=True,
        reports_root_name="MBP-Reports",
        wait_seconds=0.0,
    )

    st = await broker.status("huangyongjia")
    assert st["connected"] is True
    assert st["device_count"] == 2
    assert st["primary_client_id"] == "mac-mini-01"
    assert st["reports_mounted"] is True
    assert st["reports_root_name"] == "MBP-Reports"
    assert st["sources"] == ["akshare", "cls", "eastmoney_fund"]
    assert {d["client_id"] for d in st["devices"]} == {"mac-mini-01", "mbp-01"}

    # Source routing: eastmoney_fund query must route to mbp-01, NOT mac-mini-01.
    poll_mbp = asyncio.create_task(
        broker.poll(
            "huangyongjia",
            client_id="mbp-01",
            device_name="MacBook-Pro",
            device_role="data",
            client_version="2.4.0",
            host_platform="darwin",
            mode="standalone",
            sources=["eastmoney_fund", "cls"],
            reports_mounted=True,
            reports_root_name="MBP-Reports",
            wait_seconds=3.0,
        )
    )
    await asyncio.sleep(0.02)
    dispatch_em = asyncio.create_task(
        broker.dispatch_with_device(
            "huangyongjia",
            {
                "capability": "fund_nav",
                "source": "eastmoney_fund",
                "parameters": {"code": "000001"},
            },
            timeout=3.0,
        )
    )
    job_em = await poll_mbp
    assert job_em is not None
    await broker.submit_result(
        "huangyongjia",
        client_id="mbp-01",
        job_id=job_em["job_id"],
        ok=True,
        result={"rows": [{"nav": 1.23}], "status": "complete"},
    )
    res_em, exec_em = await dispatch_em
    assert res_em["rows"] == [{"nav": 1.23}]
    assert exec_em["client_id"] == "mbp-01"
    assert exec_em["device_name"] == "MacBook-Pro"

    # Reports routing: automatically targets mounted mbp-01 and attaches executed_by.
    poll_mbp_rep = asyncio.create_task(
        broker.poll(
            "huangyongjia",
            client_id="mbp-01",
            device_name="MacBook-Pro",
            device_role="data",
            client_version="2.4.0",
            host_platform="darwin",
            mode="standalone",
            sources=["eastmoney_fund", "cls"],
            reports_mounted=True,
            reports_root_name="MBP-Reports",
            wait_seconds=3.0,
        )
    )
    await asyncio.sleep(0.02)
    rep_task = asyncio.create_task(
        broker.call_reports_task("huangyongjia", "reports.list", {"subpath": ""}, timeout=3.0)
    )
    rep_job = await poll_mbp_rep
    assert rep_job is not None
    await broker.submit_result(
        "huangyongjia",
        client_id="mbp-01",
        job_id=rep_job["job_id"],
        ok=True,
        result={"mounted": True, "root_name": "MBP-Reports", "subpath": "", "entries": []},
    )
    rep_res = await rep_task
    assert rep_res["executed_by"]["client_id"] == "mbp-01"
    assert rep_res["executed_by"]["device_name"] == "MacBook-Pro"

    # Explicit target_client_id offline fails closed without silent fallback to another device.
    with pytest.raises(DataBridgeError) as offline_err:
        await broker.dispatch(
            "huangyongjia",
            {"capability": "bridge.diagnose"},
            target_client_id="missing-win-01",
        )
    assert offline_err.value.code == "bridge_device_offline"

    # Disconnect only mbp-01: mac-mini-01 remains online, reports now explicitly unmounted.
    assert await broker.disconnect("huangyongjia", client_id="mbp-01") is True
    st_after = await broker.status("huangyongjia")
    assert st_after["connected"] is True
    assert st_after["device_count"] == 1
    assert st_after["primary_client_id"] == "mac-mini-01"
    assert st_after["reports_mounted"] is False
    with pytest.raises(DataBridgeError) as no_rep:
        await broker.call_reports_task("huangyongjia", "reports.list", {})
    assert no_rep.value.code == "reports_dir_not_mounted"
    assert no_rep.value.status == 400


def test_q19_bridge_client_persistent_id_and_cache_transparency(tmp_path):
    """Q19: v2.4.0 client persists stable device-id and reports cache age/TTL metadata."""
    from scripts.rwb_data_bridge import LocalQueryCache, _default_client_id

    id_file = tmp_path / "device-id"
    first = _default_client_id(device_id_file=id_file)
    second = _default_client_id(device_id_file=id_file)
    assert first == second
    assert id_file.is_file()

    cache = LocalQueryCache(tmp_path / "cache")
    query = {"capability": "market_bars", "source": "cls", "parameters": {"limit": 5}}
    cache.put(query, {"status": "complete", "rows": [{"id": "1"}]})
    hit = cache.get(query)
    assert hit is not None
    meta = hit["metadata"]
    assert meta["local_cache_hit"] is True
    assert isinstance(meta["local_cache_cached_at"], float)
    assert meta["local_cache_age_seconds"] >= 0.0
    assert meta["local_cache_ttl_seconds"] > 0.0
    assert meta["stale_warning"] is False


def test_windows_bridge_starter_batch_is_cmd_and_powershell_safe():
    """start-windows.bat must not contain unescaped ')' inside cmd blocks or broken PS quoting."""
    import io
    import re
    import zipfile

    from app.research_web.multiuser.data_bridge import build_client_bundle_zip

    project_root = Path(__file__).resolve().parents[2]
    zip_bytes = build_client_bundle_zip("https://example.com/rwb", project_root)
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        bat = zf.read("rwb-local-data-bridge/start-windows.bat").decode("utf-8")
        autostart_on = zf.read("rwb-local-data-bridge/enable-autostart-windows.bat").decode("utf-8")
        autostart_off = zf.read("rwb-local-data-bridge/disable-autostart-windows.bat").decode(
            "utf-8"
        )

    # No broken Start-Process trailing empty argument or cmd-broken backslash-quote escaping
    assert ", ''" not in bat
    assert '\\"' not in bat
    # Probes usable python and falls back to py -3 instead of blind `where python`
    assert "where python" not in bat
    assert "py -3 -c" in bat
    assert "%BASE_PY% -m venv" in bat
    assert "py -3" in autostart_on and "py -3" in autostart_off
    # Deletes stale PID file, stops on PS errors, avoids stdin-sensitive timeout /t, verifies alive
    assert 'del /f /q "%PID_FILE%"' in bat
    assert "$ErrorActionPreference = 'Stop'" in bat
    assert "Start-Sleep -Seconds 2" in bat
    assert "timeout /t" not in bat
    assert "Get-Process -Id" in bat
    assert ":start_failed" in bat
    assert "bridge.err.log" in bat

    # Walk parenthesized cmd.exe blocks and verify no unescaped ')' appears inside echo/commands
    depth = 0
    for lineno, raw_line in enumerate(bat.splitlines(), start=1):
        stripped = raw_line.strip()
        if stripped.startswith(")"):
            assert depth > 0, f"Unmatched closing ')' on line {lineno}: {raw_line}"
            depth -= 1
            if stripped.endswith("("):
                depth += 1
            continue
        if depth > 0 and stripped.endswith("("):
            inner = stripped[:-1]
            assert ")" not in inner, f"Unescaped ')' inside cmd block line {lineno}: {raw_line}"
            depth += 1
            continue
        if depth > 0:
            # Remove double-quoted segments (cmd.exe treats ')' inside quotes safely on non-echo)
            # and strictly forbid any unescaped ')' in echo lines.
            if stripped.lower().startswith("echo"):
                assert (
                    ")" not in stripped
                ), f"Unescaped ')' in echo inside cmd block line {lineno}: {raw_line}"
            else:
                outside_quotes = re.sub(r'"[^"]*"', "", stripped)
                if re.match(r"^for\b.*\bin\s*\([^)]*\)\s+do\b", outside_quotes, re.IGNORECASE):
                    outside_quotes = re.sub(
                        r"\bin\s*\([^)]*\)\s+do\b", "in do", outside_quotes, flags=re.IGNORECASE
                    )
                assert (
                    ")" not in outside_quotes
                ), f"Unescaped ')' inside cmd block line {lineno}: {raw_line}"
        elif stripped.endswith("("):
            depth += 1
    assert depth == 0, f"Unclosed cmd.exe '(' block (remaining depth={depth})"


def test_local_connection_config_store_all_11_commercial_sources_and_zero_plaintext(tmp_path):
    """LocalConnectionConfigStore persists all 11 commercial sources privately and redacts summaries."""
    import stat

    from scripts.rwb_data_bridge import LocalConnectionConfigStore, LocalExecutor

    conn_dir = tmp_path / "connections"
    store = LocalConnectionConfigStore(conn_dir)
    executor = LocalExecutor(mode="standalone", cache=None, reports_dir=None, config_store=store)

    # 1. Wind
    wind_summary = executor.execute(
        {
            "capability": "config.save",
            "task": "config.save",
            "source_id": "wind",
            "payload": {"preferred_adapter": "client_api"},
        }
    )["configuration"]
    assert wind_summary["configured"] is True
    assert wind_summary["preferred_adapter"] == "client_api"

    # 2. Single-secret commercial sources (tinysoft, ext_ths, ext_finance_mcp, ext_gjresearch, ext_daole, ext_tikhub, ext_cicc)
    for src, field_name, secret_val in (
        ("tinysoft", "token", "cj-secret-123"),
        ("ext_ths", "api_key", "ths-refresh-456"),
        ("ext_finance_mcp", "api_key", "huaan-mcp-789"),
        ("ext_gjresearch", "api_key", "gj-mcp-012"),
        ("ext_daole", "api_key", "daole-key-345"),
        ("ext_tikhub", "api_key", "tikhub-key-678"),
        ("ext_cicc", "api_key", '{"app_id":"a1","app_secret":"s1"}'),
    ):
        saved = executor.execute(
            {
                "capability": "config.save",
                "task": "config.save",
                "source_id": src,
                "payload": {field_name: secret_val},
            }
        )
        assert saved["ok"] is True
        cfg = saved["configuration"]
        assert cfg["configured"] is True
        assert cfg["secret_configured"] is True
        assert secret_val not in json.dumps(saved)
        assert store.read_single_secret(src) == secret_val

    # 3. MySQL
    mysql_saved = executor.execute(
        {
            "capability": "config.save",
            "task": "config.save",
            "source_id": "mysql",
            "payload": {
                "label": "华源金工",
                "host": "db.example.com",
                "port": 3306,
                "user": "reader",
                "password": "mysql-secret-value",
                "charset": "utf8mb4",
                "tls_mode": "required_no_verify",
            },
        }
    )
    assert mysql_saved["configuration"]["configured"] is True
    assert mysql_saved["configuration"]["host"] == "db.example.com"
    assert "mysql-secret-value" not in json.dumps(mysql_saved)

    # 4. GSDatabase & Zhiqiu (with alias zhiqiu_reports -> zhiqiu and password preservation)
    gs_saved = executor.execute(
        {
            "capability": "config.save",
            "task": "config.save",
            "source_id": "gsdatabase",
            "payload": {
                "accounts": [
                    {"id": "default", "username": "gs_user", "password": "gs-secret-value"}
                ]
            },
        }
    )
    assert gs_saved["configuration"]["configured"] is True
    assert "gs-secret-value" not in json.dumps(gs_saved)

    zq_saved = executor.execute(
        {
            "capability": "config.save",
            "task": "config.save",
            "source_id": "zhiqiu_reports",
            "payload": {
                "accounts": [{"id": "acc1", "username": "zq_u1", "password": "zq-secret-value"}]
            },
        }
    )
    assert zq_saved["source_id"] == "zhiqiu"
    assert zq_saved["configuration"]["configured"] is True
    assert "zq-secret-value" not in json.dumps(zq_saved)

    # Update username without resending password -> existing local password preserved
    zq_updated = executor.execute(
        {
            "capability": "config.save",
            "task": "config.save",
            "source_id": "zhiqiu_reports",
            "payload": {"accounts": [{"id": "acc1", "username": "zq_u1_new"}]},
        }
    )
    assert zq_updated["configuration"]["accounts"][0]["secret_configured"] is True
    assert store.read_secret_record("zhiqiu")["accounts"][0]["password"] == "zq-secret-value"

    # POSIX file & dir permissions enforced (0700 / 0600)
    if os.name == "posix":
        assert stat.S_IMODE(conn_dir.lstat().st_mode) == 0o700
        assert stat.S_IMODE((conn_dir / "tinysoft.json").lstat().st_mode) == 0o600

    # Update ext_ths using UI field name refresh_token (regression check)
    ths_refresh_saved = executor.execute(
        {
            "capability": "config.save",
            "task": "config.save",
            "source_id": "ext_ths",
            "payload": {"refresh_token": "ths-refresh-updated-789"},
        }
    )
    assert ths_refresh_saved["configuration"]["configured"] is True
    assert "ths-refresh-updated-789" not in json.dumps(ths_refresh_saved)
    assert store.read_single_secret("ext_ths") == "ths-refresh-updated-789"

    # List summaries never leak any secret
    listed = executor.execute({"capability": "config.list", "task": "config.list"})
    serialized_list = json.dumps(listed)
    for leaked in (
        "cj-secret-123",
        "ths-refresh-456",
        "ths-refresh-updated-789",
        "mysql-secret-value",
        "gs-secret-value",
        "zq-secret-value",
    ):
        assert leaked not in serialized_list

    # Delete removes local credential
    deleted = executor.execute(
        {"capability": "config.delete", "task": "config.delete", "source_id": "tinysoft"}
    )
    assert deleted["deleted"] is True
    assert store.get_summary("tinysoft")["configured"] is False


@pytest.mark.asyncio
async def test_gateway_zero_server_secret_unified_sources_offline_online_and_broadcast(tmp_path):
    """Unified /api/server/data-bridge/sources* enforces Zero-Server-Secret, offline block, and multi-device broadcast."""
    from app.research_web.multiuser.data_bridge import build_unified_bridge_catalog
    from scripts.rwb_data_bridge import LocalConnectionConfigStore, LocalExecutor

    # 1. Offline catalog exposes full 11 commercial + built-in public catalog with zero admin inheritance
    offline_status = {"connected": False, "device_count": 0, "devices": [], "sources": []}
    offline_catalog = build_unified_bridge_catalog(offline_status)
    assert offline_catalog["zero_server_secret"] is True
    assert offline_catalog["platform"]["execution_mode"] == "local_bridge"
    assert offline_catalog["platform"]["os"] == "offline"
    ids = {src["id"] for src in offline_catalog["sources"]}
    for required_commercial in (
        "wind",
        "tinysoft",
        "zhiqiu_reports",
        "gsdatabase",
        "mysql",
        "ext_ths",
        "ext_finance_mcp",
        "ext_gjresearch",
        "ext_daole",
        "ext_tikhub",
        "ext_cicc",
    ):
        assert required_commercial in ids
    for src in offline_catalog["sources"]:
        assert src.get("warnings") == []
        assert src["callable"] is False
        if src["auth_kind"] != "none":
            assert src["configured"] is False
            assert src["secret_configured"] is False
        elif src.get("integration_completed") is not False and src.get("bucket") != "not_delivered":
            assert src["probe_status"] == "unavailable"
            assert src["error_code"] == "local_data_bridge_offline"

    # 2. Broker enforces 409 offline on config.save and wipes ephemeral secrets after handoff
    broker = LocalDataBridgeBroker()
    with pytest.raises(DataBridgeError) as off_exc:
        await broker.dispatch_to_devices(
            "bob",
            {
                "capability": "config.save",
                "task": "config.save",
                "source_id": "ext_ths",
                "payload": {"api_key": "ephemeral-top-secret"},
            },
            ephemeral_secret=True,
        )
    assert off_exc.value.code == "local_data_bridge_offline"
    assert off_exc.value.status == 409

    # 3. Old client (<2.5.0) rejected cleanly with bridge_upgrade_required (409)
    await broker.poll(
        "bob",
        client_id="old-win-01",
        client_version="2.4.0",
        device_name="Old-Win",
        host_platform="windows",
        mode="standalone",
        sources=["eastmoney_fund"],
        wait_seconds=0.0,
    )
    with pytest.raises(DataBridgeError) as old_exc:
        await broker.dispatch_to_devices(
            "bob",
            {
                "capability": "config.save",
                "task": "config.save",
                "source_id": "ext_ths",
                "payload": {"api_key": "k1"},
            },
            target_client_id="old-win-01",
            ephemeral_secret=True,
        )
    assert old_exc.value.code == "bridge_upgrade_required"
    assert old_exc.value.status == 409
    await broker.disconnect("bob", client_id="old-win-01")

    # 4. Two v2.5.0 devices online -> broadcast syncs both and wipes server memory immediately on handoff
    exec_a = LocalExecutor(
        mode="standalone", config_store=LocalConnectionConfigStore(tmp_path / "dev_a")
    )
    exec_b = LocalExecutor(
        mode="standalone", config_store=LocalConnectionConfigStore(tmp_path / "dev_b")
    )
    await broker.poll(
        "bob",
        client_id="mac-pro-01",
        client_version="2.5.0",
        device_name="MacBook-Pro",
        device_role="primary",
        host_platform="darwin",
        mode="standalone",
        sources=["eastmoney_fund"],
        wait_seconds=0.0,
    )
    await broker.poll(
        "bob",
        client_id="win-vdi-02",
        client_version="2.5.0",
        device_name="Office-Win11",
        device_role="data",
        host_platform="windows",
        mode="standalone",
        sources=["eastmoney_fund"],
        wait_seconds=0.0,
    )

    secret_marker = "never-persist-on-server-secret-xyz"
    save_task = asyncio.create_task(
        broker.dispatch_to_devices(
            "bob",
            {
                "capability": "config.save",
                "task": "config.save",
                "source_id": "ext_finance_mcp",
                "payload": {"api_key": secret_marker},
            },
            broadcast=True,
            ephemeral_secret=True,
        )
    )
    job_a, job_b = await asyncio.gather(
        broker.poll(
            "bob",
            client_id="mac-pro-01",
            client_version="2.5.0",
            host_platform="darwin",
            mode="standalone",
            sources=["eastmoney_fund"],
            wait_seconds=2.0,
        ),
        broker.poll(
            "bob",
            client_id="win-vdi-02",
            client_version="2.5.0",
            host_platform="windows",
            mode="standalone",
            sources=["eastmoney_fund"],
            wait_seconds=2.0,
        ),
    )
    assert job_a is not None and job_b is not None
    # Immediately after handoff, in-flight job query dict in broker RAM must be wiped!
    for dev_state in broker._users["bob"].devices.values():
        for pending in dev_state.in_flight.values():
            assert pending.query == {}

    res_a = exec_a.execute(job_a["query"])
    res_b = exec_b.execute(job_b["query"])
    await broker.submit_result(
        "bob", client_id="mac-pro-01", job_id=job_a["job_id"], ok=True, result=res_a
    )
    await broker.submit_result(
        "bob", client_id="win-vdi-02", job_id=job_b["job_id"], ok=True, result=res_b
    )

    outcome = await save_task
    assert len(outcome["synced_devices"]) == 2
    assert outcome["failed_devices"] == []
    assert secret_marker not in json.dumps(outcome)
    assert exec_a.config_store.read_single_secret("ext_finance_mcp") == secret_marker
    assert exec_b.config_store.read_single_secret("ext_finance_mcp") == secret_marker


def test_macos_bridge_starter_scripts_are_bash_valid_executable_and_prefer_python310_plus(tmp_path):
    """macOS starter bundle scripts must pass bash -n, keep 0755, prefer Python 3.10+, and avoid CLT stub."""
    import io
    import os
    import subprocess
    import zipfile

    from app.research_web.multiuser.data_bridge import build_client_bundle_zip

    project_root = Path(__file__).resolve().parents[2]
    zip_bytes = build_client_bundle_zip(
        "https://example.com/rwb",
        project_root,
        preset_token="rwb_pat_macos_test_token_001",
    )
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        for name in (
            "rwb-local-data-bridge/start-macos.command",
            "rwb-local-data-bridge/stop-macos.command",
            "rwb-local-data-bridge/enable-autostart-macos.command",
            "rwb-local-data-bridge/disable-autostart-macos.command",
        ):
            info = zf.getinfo(name)
            assert info.create_system == 3
            assert (info.external_attr >> 16) & 0o777 == 0o755
            script = zf.read(name).decode("utf-8")
            script_file = tmp_path / Path(name).name
            script_file.write_text(script, encoding="utf-8")
            if os.name != "nt":
                checked = subprocess.run(
                    ["bash", "-n", str(script_file)], check=False, capture_output=True, text=True
                )
                assert checked.returncode == 0, f"{name} bash -n failed: {checked.stderr}"

        preset_info = zf.getinfo("rwb-local-data-bridge/.rwb-bridge.preset.env")
        assert preset_info.create_system == 3
        assert (preset_info.external_attr >> 16) & 0o777 == 0o600

        mac_start = zf.read("rwb-local-data-bridge/start-macos.command").decode("utf-8")
        mac_on = zf.read("rwb-local-data-bridge/enable-autostart-macos.command").decode("utf-8")
        mac_off = zf.read("rwb-local-data-bridge/disable-autostart-macos.command").decode("utf-8")
        win_start = zf.read("rwb-local-data-bridge/start-windows.bat").decode("utf-8")

    for text in (mac_start, mac_on, mac_off):
        assert "/opt/homebrew/bin/python3.12" in text
        assert "xcode-select -p" in text
        assert "sys.version_info >= (3, 10)" in text
        assert "[错误]" in text
    assert "--merge-preset-env" in mac_start
    assert "--merge-preset-env" in win_start
    # Never fall back to raw cp/copy onto a potentially dangling symlink target
    assert 'cp "$PRESET_ENV"' not in mac_start
    assert 'copy /y "%PRESET_ENV%"' not in win_start


def test_merge_preset_env_updates_url_and_token_while_preserving_user_keys(tmp_path):
    """--merge-preset-env updates only non-empty URL/token, preserves user keys, and refuses symlinks."""
    import io
    import os
    import stat
    from contextlib import redirect_stdout

    from scripts.rwb_data_bridge import _merge_preset_env_file
    from scripts.rwb_data_bridge import main as bridge_main

    preset = tmp_path / ".rwb-bridge.preset.env"
    preset.write_text(
        "RWB_BRIDGE_URL=https://new.example.com/rwb\n"
        "RWB_BRIDGE_TOKEN=rwb_pat_new_secret_token_999\n"
        "IGNORED_KEY=should_not_be_copied\n",
        encoding="utf-8",
    )
    # 1. Creating a brand-new target env file works with 0o600 permissions and no secret echo
    fresh_env = tmp_path / "fresh.env"
    buf = io.StringIO()
    with redirect_stdout(buf):
        assert bridge_main(["--merge-preset-env", str(preset), str(fresh_env)]) == 0
    fresh_out = buf.getvalue()
    assert "rwb_pat_new_secret_token_999" not in fresh_out
    assert json.loads(fresh_out)["preserved_existing"] is False
    assert "RWB_BRIDGE_TOKEN=rwb_pat_new_secret_token_999" in fresh_env.read_text(encoding="utf-8")
    if os.name != "nt":
        assert stat.S_IMODE(fresh_env.stat().st_mode) == 0o600

    # 2. Updating an existing env file preserves user keys/comments and deduplicates keys
    env_file = tmp_path / ".rwb-bridge.env"
    env_file.write_text(
        "# user custom settings\n"
        "RWB_BRIDGE_URL=https://old.example.com\n"
        "RWB_BRIDGE_URL=https://dup.example.com\n"
        "CJ_KEY=keep_my_tinysoft_key\n"
        "RWB_BRIDGE_TOKEN=rwb_pat_old_token_000\n"
        "TUSHARE_TOKEN=keep_my_tushare_token\n"
        "RWB_BRIDGE_REPORTS_DIR=/Users/alice/Reports\n",
        encoding="utf-8",
    )

    buf2 = io.StringIO()
    with redirect_stdout(buf2):
        rc = bridge_main(["--merge-preset-env", str(preset), str(env_file)])
    assert rc == 0
    stdout_text = buf2.getvalue()
    assert "rwb_pat_new_secret_token_999" not in stdout_text
    assert "rwb_pat_old_token_000" not in stdout_text
    assert json.loads(stdout_text)["preserved_existing"] is True
    merged = env_file.read_text(encoding="utf-8")
    assert merged.count("RWB_BRIDGE_URL=") == 1
    assert "RWB_BRIDGE_URL=https://new.example.com/rwb" in merged
    assert "RWB_BRIDGE_TOKEN=rwb_pat_new_secret_token_999" in merged
    assert "rwb_pat_old_token_000" not in merged
    assert "CJ_KEY=keep_my_tinysoft_key" in merged
    assert "TUSHARE_TOKEN=keep_my_tushare_token" in merged
    assert "RWB_BRIDGE_REPORTS_DIR=/Users/alice/Reports" in merged
    assert "# user custom settings" in merged
    assert "IGNORED_KEY" not in merged
    if os.name != "nt":
        assert stat.S_IMODE(env_file.stat().st_mode) == 0o600

    # 3. Empty preset values must not overwrite existing valid token
    empty_preset = tmp_path / ".rwb-bridge.empty.env"
    empty_preset.write_text("RWB_BRIDGE_URL=\nRWB_BRIDGE_TOKEN=\n", encoding="utf-8")
    empty_res = _merge_preset_env_file(empty_preset, env_file)
    assert empty_res["ok"] is False
    assert empty_res["error"] == "preset_env_empty"
    assert "RWB_BRIDGE_TOKEN=rwb_pat_new_secret_token_999" in env_file.read_text(encoding="utf-8")

    # 4. Refuse existing symlink target, dangling symlink target, and symlink preset
    if os.name != "nt":
        outside = tmp_path / "outside.env"
        outside.write_text("KEEP=1\n", encoding="utf-8")
        link = tmp_path / "link.env"
        link.symlink_to(outside)
        denied = _merge_preset_env_file(preset, link)
        assert denied["ok"] is False
        assert denied["error"] == "target_env_unsafe"
        assert outside.read_text(encoding="utf-8") == "KEEP=1\n"

        dangling_target = tmp_path / "missing_outside.env"
        dangling_link = tmp_path / "dangling.env"
        dangling_link.symlink_to(dangling_target)
        denied_dangling = _merge_preset_env_file(preset, dangling_link)
        assert denied_dangling["ok"] is False
        assert denied_dangling["error"] == "target_env_unsafe"
        assert not dangling_target.exists()

        preset_link = tmp_path / "preset_link.env"
        preset_link.symlink_to(preset)
        denied_preset = _merge_preset_env_file(preset_link, fresh_env)
        assert denied_preset["ok"] is False
        assert denied_preset["error"] == "preset_env_invalid"
