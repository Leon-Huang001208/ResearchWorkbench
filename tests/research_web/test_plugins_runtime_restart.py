"""Pool birth-fence concurrency and retired DSH restart contract."""

from __future__ import annotations

import asyncio
import json
import sys
from types import SimpleNamespace
from uuid import uuid4

import pytest
from starlette.requests import Request

from app.research_web.multiuser import runtime
from app.research_web.plugins import PluginError, PluginService
from app.research_web.plugins.proof import sign
from app.research_web.plugins.runtime_restart import ManagerControl, freeze, unfreeze
from app.research_web.plugins.service import _atomic


@pytest.mark.asyncio
async def test_backend_freeze_tracks_births_and_rejects_cross_generation_or_replay(
    tmp_path, monkeypatch
):
    user, generation, manager = str(uuid4()), uuid4().hex, uuid4().hex
    key = "K" * 43
    keyfile = tmp_path / "gateway.key"
    keyfile.write_text(key)
    keyfile.chmod(0o600)
    for name, value in {
        "RWB_TENANT_MODE": "1",
        "RWB_TENANT_USER": user,
        "RWB_TENANT_GENERATION": generation,
        "RWB_TENANT_MANAGER_INSTANCE": manager,
        "RWB_TENANT_GATEWAY_KEY_FILE": str(keyfile),
    }.items():
        monkeypatch.setenv(name, value)
    plugins = PluginService(tmp_path)
    service = SimpleNamespace(
        plugins=plugins,
        lock=asyncio.Lock(),
        plugin_inflight=0,
        plugin_runtime_frozen=False,
        datahub=SimpleNamespace(tasks={}, probe_tasks={}),
        asset_workspace=SimpleNamespace(history_jobs=SimpleNamespace(tasks={})),
        automations=SimpleNamespace(tasks={}),
        mcp_runtime=SimpleNamespace(runtime=SimpleNamespace(operations=set())),
        model_test_lock=asyncio.Lock(),
    )

    async def idle():
        return True

    service._capability_idle = idle
    body = ManagerControl(
        generation=generation, manager_instance=manager, freeze_id=uuid4().hex, dsh_pid=12345
    )
    _atomic(plugins.root / "guard-state.json", {"pid": body.dsh_pid, "freeze_supported": True})

    def request(action="freeze", selected=body, actor=user):
        raw = json.dumps(selected.model_dump()).encode()
        path = "/api/research/internal/plugin-runtime/" + action
        headers = sign(key, "POST", path, raw, actor, "manager")
        value = Request(
            {
                "type": "http",
                "method": "POST",
                "path": path,
                "headers": [
                    (name.lower().encode(), item.encode()) for name, item in headers.items()
                ],
                "query_string": b"",
                "server": ("127.0.0.1", 8088),
                "scheme": "http",
                "app": SimpleNamespace(state=SimpleNamespace(research=service)),
            }
        )
        value._body = raw
        return value

    service.plugin_inflight = 1
    assert (await freeze(body, request()))["status"] == "deferred"
    service.plugin_inflight = 0
    service.mcp_runtime.runtime.operations.add("SDK fixture")
    assert (await freeze(body, request()))["status"] == "deferred"
    service.mcp_runtime.runtime.operations.clear()
    service.plugins.hook_cancellations["fixture"] = asyncio.Event()
    assert (await freeze(body, request()))["status"] == "deferred"
    service.plugins.hook_cancellations.clear()
    task = asyncio.create_task(asyncio.Event().wait())
    service.datahub.tasks["fixture"] = task
    try:
        assert (await freeze(body, request()))["status"] == "deferred"
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        service.datahub.tasks.clear()
    assert not service.plugin_runtime_frozen and not (plugins.root / "runtime-freeze.json").exists()
    stale = body.model_copy(update={"generation": uuid4().hex})
    with pytest.raises(PluginError, match="generation_changed"):
        await freeze(stale, request(selected=stale))
    with pytest.raises(PluginError, match="generation_changed"):
        await freeze(body, request(actor=str(uuid4())))
    signed = request()
    assert (await freeze(body, signed))["status"] == "ready"
    with pytest.raises(PluginError, match="proof_denied"):
        await freeze(body, signed)
    assert service.plugin_runtime_frozen
    assert (await unfreeze(body, request("unfreeze")))["status"] == "ready"
    assert not service.plugin_runtime_frozen and not (plugins.root / "runtime-freeze.json").exists()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "service_only,expected_reason",
    [(False, "builtin_dsh_removed"), (True, "embedded_research_disabled")],
)
async def test_pool_restart_runtime_defers_cleanly_without_dsh_child(
    tmp_path, service_only, expected_reason
):
    config = runtime.RuntimeConfig(
        tmp_path / "server",
        tmp_path,
        None,
        str(sys.executable),
        None,
        service_only=service_only,
    )
    pool = runtime.RuntimePool(config)
    try:
        result = await pool.restart_runtime(
            str(uuid4()),
            runtime.Backend("http://127.0.0.1:19999", "K" * 43, "gen", service_only=service_only),
            "a" * 32,
        )
        assert result == {"status": "deferred", "reason": expected_reason}
    finally:
        await pool.close()
