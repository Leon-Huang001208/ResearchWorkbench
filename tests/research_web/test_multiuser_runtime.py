"""Private server Runtime lifecycle and execution policy contracts."""

import asyncio
import hashlib
import json
import os
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
import pytest
from starlette.requests import Request

from app.research_web import tenant_policy
from app.research_web.mcp_facade.backend import FrozenBackend
from app.research_web.multiuser import runtime
from app.research_web.store import Store, StoreError


def saved_control(root, port, *, name="datahub.json", **overrides):
    folder = root / ".control"
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    value = {"url": f"http://127.0.0.1:{port}", "token": "T" * 43, **overrides}
    if name == "mcp-runtime.json":
        value["version"] = 1
    path = folder / name
    runtime._create_private(path, json.dumps(value).encode())
    return path


def test_resume_reuses_trusted_port_and_never_rewrites_control(tmp_path):
    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    path = saved_control(tmp_path, port)
    before = path.read_bytes()
    reserved = runtime._reserve_web_port(tmp_path)
    try:
        assert reserved.getsockname()[1] == port
        with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_port_unavailable"):
            runtime._reserve_web_port(tmp_path)
        assert path.read_bytes() == before
    finally:
        reserved.close()


def test_resume_rebinds_closed_http_connections_without_waiting_for_time_wait(tmp_path):
    listener = socket.socket()
    listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    port = listener.getsockname()[1]
    control = saved_control(tmp_path, port)
    before = control.read_bytes()
    with socket.create_connection(("127.0.0.1", port), timeout=2) as client:
        peer, _ = listener.accept()
        peer.close()
        assert client.recv(1) == b""
    listener.close()
    reserved = runtime._reserve_web_port(tmp_path)
    try:
        assert reserved.getsockname()[1] == port
        assert control.read_bytes() == before
    finally:
        reserved.close()


def test_resume_never_reuses_an_existing_reusable_listener(tmp_path):
    with socket.socket() as listener:
        listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        saved_control(tmp_path, listener.getsockname()[1])
        with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_port_unavailable"):
            runtime._reserve_web_port(tmp_path)


@pytest.mark.parametrize(
    "case", ["foreign", "token", "permissions", "link", "directory_link", "pending", "mismatch"]
)
def test_resume_rejects_unverified_control_without_modifying_it(tmp_path, case):
    path = saved_control(tmp_path, 23888)
    if case == "foreign":
        path.write_text(json.dumps({"url": "http://192.0.2.1:23888", "token": "T" * 43}))
    elif case == "token":
        path.write_text(json.dumps({"url": "http://127.0.0.1:23888", "token": "bad"}))
    elif case == "permissions":
        path.chmod(0o644)
    elif case == "link":
        target = tmp_path / "outside"
        path.rename(target)
        path.symlink_to(target)
    elif case == "directory_link":
        target = tmp_path / "outside"
        path.parent.rename(target)
        path.parent.symlink_to(target)
    elif case == "pending":
        (path.parent / "origin-transaction.json").write_text("{}")
    elif case == "mismatch":
        saved_control(tmp_path, 23889, name="mcp-runtime.json")
    before = path.read_bytes()
    with pytest.raises(runtime.RuntimeErrorSafe):
        runtime._reserve_web_port(tmp_path)
    assert path.read_bytes() == before


def config(tmp_path):
    return runtime.RuntimeConfig(
        tmp_path / "server", tmp_path, tmp_path, "/venv/bin/python", "/node/bin/node"
    )


@pytest.mark.asyncio
async def test_explicit_four_pair_capacity_retains_existing_users_at_limit(
    tmp_path, fake_processes
):
    from dataclasses import replace

    pool = runtime.RuntimePool(replace(config(tmp_path), max_instances=4))
    users = [str(uuid4()) for _ in range(4)]
    try:
        backends = await asyncio.gather(*(pool.backend_for(user) for user in users))
        assert len({backend.url for backend in backends}) == 4
        with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_capacity_exceeded"):
            await pool.backend_for(str(uuid4()))
        assert await pool.backend_for(users[0]) == backends[0]
        await pool.stop(users[-1])
        assert await pool.backend_for(str(uuid4()))
    finally:
        await pool.close()


@pytest.mark.asyncio
async def test_fake_children_own_listener_ports_until_stopped(tmp_path, fake_processes):
    pool = runtime.RuntimePool(config(tmp_path))
    user = str(uuid4())
    try:
        await pool.backend_for(user)
        ports = [int(child.command[child.command.index("--port") + 1]) for child in fake_processes]
        assert len(ports) == 2 and len(set(ports)) == 2
        for port in ports:
            with socket.socket() as contender, pytest.raises(OSError):
                contender.bind(("127.0.0.1", port))
        await pool.stop(user)
        for port in ports:
            with socket.socket() as contender:
                contender.bind(("127.0.0.1", port))
    finally:
        await pool.close()


class Child:
    serial = 10000

    def __init__(self, command, **kwargs):
        type(self).serial += 1
        self.pid = self.serial
        self.command, self.kwargs, self.code = command, kwargs, None

    def poll(self):
        return self.code


@pytest.fixture
def fake_processes(monkeypatch):
    children = []
    listeners = {}

    def spawn(*args, **kwargs):
        child = Child(*args, **kwargs)
        port = int(child.command[child.command.index("--port") + 1])
        listener = socket.socket()
        try:
            listener.bind(("127.0.0.1", port))
            listener.listen(1)
        except BaseException:
            listener.close()
            raise
        # Real children bind after the parent releases its reservation. Holding
        # the fake listener prevents the OS from reusing a live backend's port.
        listeners[child] = listener
        children.append(child)
        return child

    async def ready(*args):
        return None

    async def stop(child):
        listener = listeners.pop(child, None)
        if listener is not None:
            listener.close()
        child.code = 0

    monkeypatch.setattr(runtime.subprocess, "Popen", spawn)
    monkeypatch.setattr(runtime.RuntimePool, "_wait_runtime", ready)
    monkeypatch.setattr(runtime.RuntimePool, "_wait_backend", ready)
    monkeypatch.setattr(runtime.RuntimePool, "_stop_child", staticmethod(stop))
    try:
        yield children
    finally:
        for listener in listeners.values():
            listener.close()


@pytest.mark.asyncio
async def test_resume_across_pool_recreation_preserves_callback_and_rotates_gateway_key(
    tmp_path, fake_processes
):
    settings = config(tmp_path)
    user = str(uuid4())
    first_pool = runtime.RuntimePool(settings)
    first = await first_pool.backend_for(user)
    data = settings.root / "users" / user / "research-web"
    control = saved_control(data, urlsplit(first.url).port)
    before = control.read_bytes()
    await first_pool.close()
    second_pool = runtime.RuntimePool(settings)
    try:
        second = await second_pool.backend_for(user)
        assert second.url == first.url
        assert second.key != first.key
        assert control.read_bytes() == before
    finally:
        await second_pool.close()


@pytest.mark.asyncio
async def test_two_users_isolate_processes_secrets_paths_capacity(
    tmp_path, fake_processes, monkeypatch
):
    monkeypatch.setenv("RESEARCH_WEB_PRIVATE_ORIGIN", "https://personal.tail123.ts.net")
    monkeypatch.setenv("OPENAI_API_KEY", "never-inherit")
    pool = runtime.RuntimePool(config(tmp_path))
    first, second = str(uuid4()), str(uuid4())
    try:
        a, b = await pool.backend_for(first), await pool.backend_for(second)
        assert a.url != b.url and a.key != b.key
        assert await pool.backend_for(first) == a
        with pytest.raises(runtime.RuntimeErrorSafe) as full:
            await pool.backend_for(str(uuid4()))
        assert full.value.code == "runtime_capacity_exceeded" and full.value.status == 503
        assert len(fake_processes) == 4
        for child in fake_processes:
            env = child.kwargs["env"]
            assert "OPENAI_API_KEY" not in env and "RESEARCH_WEB_PRIVATE_ORIGIN" not in env
            assert env["RWB_TENANT_MODE"] == "1"
            assert env["RESEARCH_AUTOMATIONS_ENABLED"] == "0"
            assert env["RWB_DISCOVERY_TRACKING_ENABLED"] == "1"
            # The Host is enabled only behind the managed-package/schema gate;
            # the public /mcp boundary remains closed to tenant consumers.
            assert env["RESEARCH_MCP_RUNTIME_ENABLED"] == "1"
            assert env["RWB_TENANT_USER"] in {first, second}
            assert env["RWB_TENANT_GENERATION"]
            assert env["RESEARCH_RUN_MODE"] == "web-prod"
            assert env["HOME"].startswith(str(tmp_path / "server/users"))
            assert child.kwargs["stdout"] == runtime.subprocess.DEVNULL
            assert child.kwargs["stderr"] == runtime.subprocess.DEVNULL
            assert child.kwargs["start_new_session"] is True
        assert all(
            "never-inherit" not in item.read_text() for item in (tmp_path / "server/logs").iterdir()
        )
        await pool.stop(first)
        assert all(child.code == 0 for child in fake_processes[:2])
        assert all(child.code is None for child in fake_processes[2:])
    finally:
        await pool.close()


@pytest.mark.asyncio
async def test_discovery_restore_only_registered_consented_owners_and_defers_capacity(
    tmp_path, fake_processes
):
    from app.research_web.automation.models import AutomationCreate
    from app.research_web.automation.service import AutomationService, _canonical_sha
    from app.research_web.store import Store

    settings = config(tmp_path)
    pool = runtime.RuntimePool(settings)
    users = [str(uuid4()) for _ in range(4)]
    for user in users:
        user_root = settings.root / "users" / user
        user_root.mkdir(mode=0o700)
        store = Store(user_root / "research-web")
        automation_service = AutomationService(store, scheduler=False)
        saved = automation_service.create(
            AutomationCreate.model_validate(
                {
                    "name": "已批准的发现跟踪",
                    "target_kind": "research_task",
                    "research_task": {
                        "description": "只读证据变化",
                        "model_provider": "deepseek-official",
                        "model_id": "deepseek-flash",
                        "output_requirements": "保留缺口",
                        "approved_data_sources": ["datahub"],
                        "approved_tools": [],
                    },
                    "schedule": {
                        "kind": "daily",
                        "timezone": "Asia/Shanghai",
                        "hour": 9,
                        "minute": 0,
                    },
                }
            )
        )
        store.data["discovery_tracks"] = {
            saved["id"]: {
                "schema": "discovery-tracking-v1",
                "automation_id": saved["id"],
                "definition_sha256": _canonical_sha(automation_service._definition_snapshot(saved)),
            }
        }
        automation_service.enable(saved["id"])
        store.save()
    try:
        result = await pool.restore_discovery_tracks(users[:3])
        assert len(pool._instances) == 2
        assert set(pool._instances) == set(users[:2])
        assert users[3] not in pool.discovery_restoration
        assert pool.discovery_restoration[users[2]]["status"] == "deferred_capacity"
        assert result["items"][-1]["code"] == "runtime_capacity_exceeded"
        assert len(fake_processes) == 4
    finally:
        await pool.close()


@pytest.mark.asyncio
async def test_discovery_restore_never_creates_unconsented_or_symlinked_owner(
    tmp_path, fake_processes
):
    settings = config(tmp_path)
    pool = runtime.RuntimePool(settings)
    absent, unsafe = str(uuid4()), str(uuid4())
    outside = tmp_path / "outside"
    outside.mkdir(mode=0o700)
    (settings.root / "users" / unsafe).symlink_to(outside, target_is_directory=True)
    try:
        await pool.restore_discovery_tracks([absent, unsafe])
        assert fake_processes == []
        assert not (settings.root / "users" / absent).exists()
        assert pool.discovery_restoration[unsafe]["status"] == "blocked"
    finally:
        (settings.root / "users" / unsafe).unlink()
        await pool.close()
    assert all(child.code == 0 for child in fake_processes)


@pytest.mark.asyncio
async def test_invalid_uuid_unsafe_dirs_stale_and_duplicate_fail_closed(tmp_path, fake_processes):
    cfg = config(tmp_path)
    pool = runtime.RuntimePool(cfg)
    try:
        with pytest.raises(runtime.RuntimeErrorSafe, match="user_id_invalid"):
            await pool.backend_for("../../other")
        with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_pool_locked"):
            runtime.RuntimePool(cfg)
        uid = str(uuid4())
        (cfg.root / "users" / uid).symlink_to(tmp_path, target_is_directory=True)
        with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_path_unsafe"):
            await pool.backend_for(uid)
        uid = str(uuid4())
        state = cfg.root / "users" / uid / "state"
        state.parent.mkdir(mode=0o700)
        state.mkdir(mode=0o700)
        (state / "owner.json").write_text("{}")
        with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_stale_owner"):
            await pool.backend_for(uid)
        assert not fake_processes
    finally:
        await pool.close()


@pytest.mark.asyncio
async def test_start_failure_cleans_only_created_children_and_can_retry(
    tmp_path, fake_processes, monkeypatch
):
    pool = runtime.RuntimePool(config(tmp_path))
    uid = str(uuid4())

    async def fail(*args):
        raise runtime.RuntimeErrorSafe("runtime_start_failed", 503)

    monkeypatch.setattr(pool, "_wait_backend", fail)
    try:
        with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_start_failed"):
            await pool.backend_for(uid)
        assert len(fake_processes) == 2 and all(child.code == 0 for child in fake_processes)
        assert not (pool.config.root / "users" / uid / "state/owner.json").exists()
    finally:
        await pool.close()


_real_runtime_wait = runtime.RuntimePool._wait_runtime


@pytest.mark.asyncio
async def test_failed_start_cleanup_isolated(tmp_path, fake_processes, monkeypatch):
    from dataclasses import replace

    pool = runtime.RuntimePool(
        replace(
            config(tmp_path), max_instances=1, idle_timeout_seconds=1, evict_lru_on_capacity=True
        )
    )
    uid = str(uuid4())
    state = pool.config.root / "users" / uid / "state"
    failed = []
    diagnostics = []
    monkeypatch.setattr(runtime.log, "warning", lambda event, **kw: diagnostics.append(kw))

    async def mismatch(entry, *args):
        failed.append(entry)
        runtime._create_private(state / "auth.json", b'{"pid":-1}')
        await _real_runtime_wait(pool, entry, *args)

    monkeypatch.setattr(pool, "_wait_runtime", mismatch)
    with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_auth_identity_invalid"):
        await pool.backend_for(uid)
    owner = (state / "owner.json").read_bytes()
    assert fake_processes[0].code == 0
    assert diagnostics == [
        {
            "fields": ["authority", "cwd", "source_commit", "pid"],
            "publication": "changed_since_spawn",
        }
    ]
    for acquire in (pool.backend_for, pool.backend_for_readonly, pool.hibernate_user):
        with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_start_cleanup_pending"):
            await acquire(uid)
    assert not pool.verify_tenant_key(uid, failed[0].backend.key)
    assert pool.runtime_snapshots()[uid]["runtime_status"] == "cleanup_pending"
    failed[0].last_activity_mono -= 10
    assert await pool.sweep_idle() == []
    with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_capacity_exceeded"):
        await pool.backend_for(str(uuid4()))
    with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_shutdown_incomplete"):
        await pool.close()
    assert len(fake_processes) == 1
    assert (state / "owner.json").read_bytes() == owner
    assert (state / "auth.json").read_bytes() == b'{"pid":-1}'
    with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_pool_locked"):
        runtime.RuntimePool(pool.config)
    # A successful retry uses the original owned stop path, never a new backend.
    (state / "auth.json").unlink()
    await pool.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("publication", ["preexisting_unchanged", "changed_during_read", "unknown"])
async def test_auth_mismatch_reports_only_field_names(tmp_path, monkeypatch, publication):
    pool = runtime.RuntimePool(config(tmp_path))
    entry = runtime._Instance(str(uuid4()), tmp_path, runtime.Backend("unused", ""), [Child(())])
    entry.auth_before_spawn = (1, 2, 3)
    stamps = iter(
        [
            (1, 2, 3),
            {"preexisting_unchanged": (1, 2, 3), "changed_during_read": (4, 5, 6), "unknown": None}[
                publication
            ],
        ]
    )
    monkeypatch.setattr(runtime, "_auth_stamp", lambda path: next(stamps))
    diagnostics = []
    monkeypatch.setattr(runtime.log, "warning", lambda event, **kw: diagnostics.append(kw))
    fresh = {
        "pid": entry.children[0].pid,
        "authority": "127.0.0.1:12345",
        "cwd": str(tmp_path / "runtime/work"),
        "source_commit": runtime.PINNED_DSH_COMMIT,
    }
    records = [dict(fresh, pid=-1), fresh]
    monkeypatch.setattr(runtime, "read_runtime_auth_record", lambda path: records.pop(0))
    try:
        with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_auth_identity_invalid"):
            await pool._wait_runtime(entry, 12345, tmp_path, runtime.time.monotonic() + 2)
        assert records == [fresh]
        assert diagnostics == [{"fields": ["pid"], "publication": publication}]
    finally:
        await pool.close()


@pytest.mark.asyncio
async def test_cancelled_start_blocks_key_during_cleanup_and_can_retry(
    tmp_path, fake_processes, monkeypatch
):
    pool = runtime.RuntimePool(config(tmp_path))
    uid = str(uuid4())
    waiting = asyncio.Event()
    cleaning = asyncio.Event()
    resume = asyncio.Event()
    original_stop = pool._stop_child
    original_wait = pool._wait_backend

    async def wait(entry, deadline):
        waiting.set()
        await asyncio.Future()

    async def uncertain(child):
        cleaning.set()
        await resume.wait()
        raise runtime.RuntimeErrorSafe("runtime_stop_unverified")

    monkeypatch.setattr(pool, "_wait_backend", wait)
    monkeypatch.setattr(pool, "_stop_child", uncertain)
    startup = asyncio.create_task(pool.backend_for(uid))
    await asyncio.wait_for(waiting.wait(), 5)
    backend = pool._instances[uid].backend
    startup.cancel()
    await asyncio.wait_for(cleaning.wait(), 5)
    assert not pool.verify_tenant_key(uid, backend.key)
    resume.set()
    with pytest.raises(asyncio.CancelledError):
        await startup
    with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_start_cleanup_pending"):
        await pool.backend_for(uid)
    assert len(fake_processes) == 2
    monkeypatch.setattr(pool, "_stop_child", original_stop)
    monkeypatch.setattr(pool, "_wait_backend", original_wait)
    try:
        await pool.stop(uid)
        assert all(child.code == 0 for child in fake_processes)
        assert (await pool.backend_for(uid)).generation != backend.generation
    finally:
        await pool.close()


@pytest.mark.asyncio
async def test_health_probe_requires_authenticated_owned_connected_runtime():
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            valid = self.headers.get(tenant_policy.GATEWAY_HEADER) == "health-secret"
            self.send_response(200 if valid else 403)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(
                json.dumps(
                    {"health_check_passed": True, "owned_runtime": True, "connected": True}
                ).encode()
            )

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}"
        assert await runtime._probe_backend(runtime.Backend(url, "health-secret"))
        assert not await runtime._probe_backend(runtime.Backend(url, "wrong"))
    finally:
        server.shutdown()
        thread.join(2)
        server.server_close()


def request(path, method="GET", headers=(), body=b""):
    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(
        {
            "type": "http",
            "method": method,
            "path": path,
            "headers": list(headers),
            "query_string": b"",
            "app": SimpleNamespace(
                state=SimpleNamespace(
                    research=SimpleNamespace(
                        datahub=SimpleNamespace(authenticate=lambda token: token == "data-secret")
                    )
                )
            ),
        },
        receive,
    )


@pytest.mark.asyncio
async def test_tenant_requires_gateway_key_and_rejects_native_and_ssrf(tmp_path, monkeypatch):
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    token = tmp_path / "gateway.key"
    token.write_text("g" * 43)
    token.chmod(0o600)
    monkeypatch.setenv("RWB_TENANT_GATEWAY_KEY_FILE", str(token))
    headers = [(tenant_policy.GATEWAY_HEADER.lower().encode(), b"g" * 43)]
    assert (await tenant_policy.check_request(request("/api/research/sessions"))).status_code == 403
    assert (
        await tenant_policy.check_request(request("/api/research/sessions", headers=headers))
        is None
    )
    assert (
        await tenant_policy.check_request(
            request("/api/research/internal/data/skill-preflight", headers=headers)
        )
    ).status_code == 403
    data = [(b"x-research-data-key", b"data-secret")]
    assert (
        await tenant_policy.check_request(
            request(
                "/api/research/internal/data/skill-preflight",
                "POST",
                data,
                b'{"tool_name":"agent_step"}',
            )
        )
        is None
    )
    assert (
        await tenant_policy.check_request(
            request(
                "/api/research/internal/data/skill-preflight",
                "POST",
                data,
                b'{"native_name":"unreviewed"}',
            )
        )
    ).status_code == 403
    assert (
        await tenant_policy.check_request(
            request("/api/research/internal/data/automation-action", headers=data)
        )
    ).status_code == 403
    for path in [
        "/api/research/runtime/tabbit",
        "/api/research/local-integrations",
        "/api/research/mcp",
        "/api/research/hot",
        "/api/research/report-projects",
        "/api/research/automation-runs",
        "/api/research/automation-runs/fixture/retry",
        "/api/research/data/sources/wind/configuration",
    ]:
        assert (
            await tenant_policy.check_request(request(path, headers=headers))
        ).status_code == 403
    bad = json.dumps({"provider": "openai-compatible", "base_url": "http://127.0.0.1"}).encode()
    restricted_headers = [
        *headers,
        (tenant_policy.ALLOW_CUSTOM_MODELS_HEADER.lower().encode(), b"0"),
    ]
    assert (
        await tenant_policy.check_request(
            request("/api/research/runtime/model", "PUT", restricted_headers, bad)
        )
    ).status_code == 403
    good = json.dumps(
        {"provider": "deepseek-official", "model": "deepseek-flash", "api_key": "not-logged"}
    ).encode()
    assert (
        await tenant_policy.check_request(
            request("/api/research/runtime/model", "PUT", restricted_headers, good)
        )
        is None
    )
    with pytest.raises(StoreError) as denied:
        tenant_policy.enforce_document_mode("native")
    assert denied.value.status == 403
    tenant_policy.enforce_document_mode("file")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("native_name", "kind"),
    [
        ("research-pack-event-review", "research-pack"),
        ("owned-method-fixture", "owned-method"),
    ],
)
async def test_tenant_pack_completion_requires_datahub_auth_after_preflight(
    monkeypatch, native_name, kind
):
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    data_headers = [(b"x-research-data-key", b"data-secret")]
    preflight = request(
        "/api/research/internal/data/skill-preflight",
        "POST",
        data_headers,
        json.dumps({"native_name": native_name, "session_id": "session-1"}).encode(),
    )
    preflight.app.state.research.capabilities = SimpleNamespace(
        list=lambda: {
            "items": [
                {
                    "native_name": "research-pack-event-review",
                    "builtin": True,
                    "enabled": True,
                }
            ]
        }
    )
    preflight.app.state.research.plugins = SimpleNamespace(
        native_authorized=lambda name, _session: name == "owned-method-fixture"
    )
    assert await tenant_policy.check_request(preflight) is None

    path = "/api/research/internal/data/pack-completion"
    body = json.dumps({"kind": kind, "session_id": "session-1"}).encode()
    assert await tenant_policy.check_request(request(path, "POST", data_headers, body)) is None
    for headers in ((), [(b"x-research-data-key", b"wrong")]):
        denied = await tenant_policy.check_request(request(path, "POST", headers, body))
        assert denied.status_code == 403
        assert json.loads(denied.body)["error"]["code"] == "tenant_backend_auth_denied"


@pytest.mark.asyncio
async def test_cancelled_start_retires_created_children(tmp_path, fake_processes, monkeypatch):
    pool = runtime.RuntimePool(config(tmp_path))
    reached = asyncio.Event()

    async def wait_forever(*_args):
        reached.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(pool, "_wait_backend", wait_forever)
    task = asyncio.create_task(pool.backend_for(str(uuid4())))
    await reached.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert len(fake_processes) == 2 and all(child.code == 0 for child in fake_processes)
    assert not pool._instances
    await pool.close()


@pytest.mark.asyncio
async def test_reaped_leader_with_live_group_retains_ownership(tmp_path, monkeypatch):
    child = Child(("fixture",))
    child.code = 0
    monkeypatch.setattr(os, "killpg", lambda *_: None)
    with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_stop_unverified"):
        await runtime.RuntimePool._stop_child(child)


@pytest.mark.asyncio
async def test_failed_stop_preserves_owner_and_lock_for_retry(
    tmp_path, fake_processes, monkeypatch
):
    pool = runtime.RuntimePool(config(tmp_path))
    uid = str(uuid4())
    await pool.backend_for(uid)
    original = pool._stop_child

    async def uncertain(_child):
        raise runtime.RuntimeErrorSafe("runtime_stop_unverified")

    monkeypatch.setattr(pool, "_stop_child", uncertain)
    with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_shutdown_incomplete"):
        await pool.close()
    state = pool.config.root / "users" / uid / "state"
    assert (state / "owner.json").exists() and (state / "gateway.key").exists()
    with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_pool_locked"):
        runtime.RuntimePool(pool.config)
    monkeypatch.setattr(pool, "_stop_child", original)
    await pool.close()


def test_tenant_launcher_forces_private_home_and_disables_host_plugins(tmp_path, monkeypatch):
    from app.research_web import launch_runtime

    source = tmp_path / "source"
    (source / "apps/cli/lib").mkdir(parents=True)
    (source / "apps/cli/lib/bin.js").write_text("// fixture")
    data = tmp_path / "data"
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RESEARCH_MCP_RUNTIME_ENABLED", "1")
    monkeypatch.setattr(
        launch_runtime.subprocess, "check_output", lambda *_a, **_k: launch_runtime.PINNED_COMMIT
    )
    _, env, _ = launch_runtime.prepare(source, data, "/node", 13081)
    overlay = (data / "runtime/overlay.yml").read_text()
    assert env["HOME"] == str(data / "runtime/home")
    assert "tenantMode: true" in overlay and "tabbitBrowserEnabled: false" in overlay
    assert "tabbitWebFetchEnabled: false" in overlay
    assert launch_runtime.load_mcp_runtime_bindings(data) == []


@pytest.mark.asyncio
async def test_owned_bootstrap_auth_exchange_replaces_token_without_logging(tmp_path):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            self.send_response(303 if self.path == "/?token=" + "t" * 43 else 403)
            self.send_header("Set-Cookie", "dsh-auth-fixture=secret; HttpOnly")
            self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    pool = runtime.RuntimePool(config(tmp_path))
    try:
        state = pool.config.root / "state"
        state.mkdir(mode=0o700)
        root = pool.config.root / "data"
        child = Child(("fixture",))
        port = server.server_address[1]
        record = {
            "authority": f"127.0.0.1:{port}",
            "cwd": str(root / "runtime/work"),
            "source_commit": runtime.PINNED_DSH_COMMIT,
            "pid": child.pid,
            "version": "fixture",
            "bootstrap_token": "t" * 43,
        }
        runtime._create_private(state / "auth.json", json.dumps(record).encode())
        entry = runtime._Instance(
            str(uuid4()), state, runtime.Backend("http://unused", "g" * 43), [child]
        )
        await pool._wait_runtime(entry, port, root, runtime.time.monotonic() + 3)
        final = json.loads((state / "auth.json").read_text())
        assert final["cookie"] == "dsh-auth-fixture=secret" and "bootstrap_token" not in final
        assert (state / "auth.json").stat().st_mode & 0o777 == 0o600
    finally:
        await pool.close()
        server.shutdown()
        thread.join(2)
        server.server_close()


@pytest.mark.asyncio
async def test_native_document_execution_denied_before_store_lookup(monkeypatch):
    from app.research_web.report_rendering import execute_document_operation

    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    with pytest.raises(StoreError) as denied:
        await execute_document_operation(
            None, "unowned", {"format": "docx", "operation": "generate", "mode": "native"}
        )
    assert denied.value.status == 403


@pytest.mark.asyncio
async def test_leader_exit_during_stop_does_not_hide_live_descendants(monkeypatch):
    child = Child(("fixture",))
    states = iter([None, 0])
    child.poll = lambda: next(states)

    def vanished(_pid):
        raise ProcessLookupError

    monkeypatch.setattr(os, "getpgid", vanished)
    monkeypatch.setattr(os, "killpg", lambda *_: None)
    with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_stop_unverified"):
        await runtime.RuntimePool._stop_child(child)


@pytest.mark.asyncio
async def test_deployment_slot_wins_after_native_exists_check_without_spawn_or_dispose(
    tmp_path, fake_processes, monkeypatch
):
    pool = runtime.RuntimePool(config(tmp_path))
    uid = str(uuid4())
    original = pool._record
    owner = pool.config.root / "users" / uid / "state/owner.json"

    def publish_before_record(entry, *, create=False):
        if create:
            owner.mkdir(mode=0o700)
            (owner / "reservation").write_text("operator-owned test slot")
        return original(entry, create=create)

    async def forbidden_dispose(*_):
        pytest.fail("native must not dispose an operator-owned slot")

    monkeypatch.setattr(pool, "_record", publish_before_record)
    monkeypatch.setattr(pool, "_dispose", forbidden_dispose)
    try:
        with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_start_failed"):
            await pool.backend_for(uid)
        assert fake_processes == [] and not pool._instances
        assert (owner / "reservation").read_text() == "operator-owned test slot"
        assert not (owner.parent / "gateway.key").exists()
    finally:
        await pool.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("attached", [False, True])
async def test_service_only_cold_web_and_frozen_mcp_read(tmp_path, attached):
    project = Path(__file__).resolve().parents[2]
    root = tmp_path / "server"
    user = str(uuid4())
    shadow_root = root / "users" / user / "research-web"
    runtime_root = shadow_root
    primary_storage = None
    guard = None
    if attached:
        legacy = tmp_path / "legacy"
        legacy.mkdir(mode=0o700)
        runtime_root = legacy / "research-web"
        runtime_root.mkdir(mode=0o700)
        with runtime._reserve_port() as reservation:
            port = reservation.getsockname()[1]
        saved_control(runtime_root, port)
        guard = os.open(os.devnull, os.O_RDONLY)
        primary_storage = runtime.PrimaryStorage(
            user, runtime_root, port, lambda: None, lambda: guard
        )
    settings = runtime.RuntimeConfig(
        root,
        project,
        None,
        sys.executable,
        None,
        service_only=True,
        primary_storage=primary_storage,
    )
    pool = runtime.RuntimePool(settings)
    try:
        if not attached:
            for path in (root / "users" / user, runtime_root):
                path.mkdir(mode=0o700)
        store = Store(runtime_root)
        old = store.create("fingpt", "Historical research")
        sid = old["id"]
        body = b"approved synthetic research source"
        (store.directory(sid) / "inputs" / "evidence.txt").write_bytes(body)
        registered = store.files(sid)[0]
        (store.directory(sid) / "inputs" / "unregistered.txt").write_text("unregistered")
        material = SimpleNamespace(
            context_id=sid,
            object_id=registered["id"],
            kind="source",
            sha256=hashlib.sha256(body).hexdigest(),
        )
        with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_not_running"):
            await pool.backend_for_readonly(user)
        backend = await pool.backend_for(user)
        if attached:
            assert not shadow_root.exists()
            assert urlsplit(backend.url).port == port
        state = root / "users" / user / "state"
        owner = json.loads((state / "owner.json").read_bytes())
        assert owner["execution_mode"] == "external" and len(owner["pids"]) == 1
        assert backend.runtime_pid is None and not (state / "auth.json").exists()
        assert await pool.backend_for_readonly(user) == backend
        assert (await pool.restart_runtime(user, backend))["status"] == "deferred"
        headers = {tenant_policy.GATEWAY_HEADER: backend.key}
        async with httpx.AsyncClient(base_url=backend.url, trust_env=False, timeout=8) as client:
            assert (await client.get("/api/research/data/catalog")).status_code == 403
            assert (
                await client.get("/api/research/data/catalog", headers=headers)
            ).status_code == 200
            status = (await client.get("/api/research/runtime", headers=headers)).json()
            assert status["execution_mode"] == "external" and status["connected"] is False
            history = (await client.get("/api/research/sessions", headers=headers)).json()
            assert history["items"][0]["id"] == sid
            assert history["items"][0]["execution_restricted"] is True
            readiness = await client.get(
                "/api/research/capabilities/document-reading", headers=headers
            )
            assert readiness.status_code == 200
            assert readiness.json()["readiness"]["admitted"] is False
            assert readiness.json()["readiness"]["model_tools"] == "unverified"
            before = (runtime_root / "index.json").read_bytes()
            detail = await client.get(f"/api/research/sessions/{sid}", headers=headers)
            assert detail.json()["history_warning"]
            assert [item["id"] for item in detail.json()["files"]] == [registered["id"]]
            reconciling = await client.get(
                f"/api/research/discovery/handoffs/{sid}", headers=headers
            )
            assert reconciling.status_code == 403
            assert (runtime_root / "index.json").read_bytes() == before
            denied = await client.post(f"/api/research/sessions/{sid}/messages", headers=headers)
            assert denied.status_code == 403
            assert denied.json()["error"]["code"] == "embedded_research_disabled"
            pit_path = "/api/research/internal/pit/read"
            pit_body = {"user_id": user, "name": "rwb_pit_allocate", "arguments": {}}
            assert (await client.post(pit_path, json=pit_body)).status_code == 403
            pit_denied = await client.post(pit_path, headers=headers, json=pit_body)
            assert pit_denied.status_code == 403
            assert pit_denied.json()["error"]["code"] == "embedded_research_disabled"
            evidence = await FrozenBackend(pool, client).read(user, material)
            assert evidence["text"].encode() == body
            with pytest.raises(runtime.RuntimeErrorSafe, match="runtime_not_running"):
                await pool.backend_for_readonly(str(uuid4()))
    finally:
        try:
            await pool.close()
        finally:
            if guard is not None:
                os.close(guard)
    assert not (state / "owner.json").exists()


@pytest.mark.asyncio
async def test_non_primary_tenant_uses_private_credential_home_outside_data_root(
    tmp_path, fake_processes, monkeypatch
):
    from app.research_web.credential_backend import (
        PrivateFileCredentialBackend,
        default_credential_backend,
    )

    pool = runtime.RuntimePool(config(tmp_path))
    alice, bob = str(uuid4()), str(uuid4())
    try:
        await pool.backend_for(alice)
        await pool.backend_for(bob)
        envs = {
            item.kwargs["env"]["RWB_TENANT_USER"]: item.kwargs["env"]
            for item in fake_processes
            if "RWB_TENANT_USER" in item.kwargs.get("env", {})
        }
        alice_cred = Path(envs[alice]["RESEARCH_CREDENTIAL_HOME"])
        bob_cred = Path(envs[bob]["RESEARCH_CREDENTIAL_HOME"])
        assert alice_cred == tmp_path / "server/users" / alice / "credentials"
        assert bob_cred == tmp_path / "server/users" / bob / "credentials"
        assert alice_cred != bob_cred
        assert not str(alice_cred).startswith(envs[alice]["RESEARCH_DATA_HOME"])
        assert (alice_cred.stat().st_mode & 0o777) == 0o700
        monkeypatch.setenv("RESEARCH_CREDENTIAL_HOME", str(alice_cred))
        backend = default_credential_backend()
        assert isinstance(backend, PrivateFileCredentialBackend)
        backend.set_password("rwb-test", "tenant-key", "secret-val")
        assert backend.get_password("rwb-test", "tenant-key") == "secret-val"
    finally:
        await pool.close()
