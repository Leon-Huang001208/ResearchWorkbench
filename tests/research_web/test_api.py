"""BFF acceptance tests: native transport is replaced only for deterministic regressions."""

import asyncio
import logging
import sys
import time
from functools import cache
from shutil import copytree

import pytest
from fastapi.testclient import TestClient

from app.research_web.capabilities.catalog import CapabilityCatalog
from app.research_web.client import RuntimeFailure
from app.research_web.main import create_app
from app.research_web.service import ResearchService
from app.research_web.store import Store


@pytest.fixture(autouse=True)
def isolated_keyring(monkeypatch):
    """Own one memory vault per test; reject every real credential fallback."""
    import keyring
    import keyring.core

    from app.research_web import credential_backend

    monkeypatch.delenv("RESEARCH_CREDENTIAL_HOME", raising=False)
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "FTP_PROXY", "NO_PROXY"):
        monkeypatch.delenv(name, raising=False)
        monkeypatch.delenv(name.lower(), raising=False)
    monkeypatch.setenv("RESEARCH_FRAMEWORK_COLLECTORS_ENABLED", "0")

    values: dict[tuple[str, str], str] = {}
    real_attempts = []

    class MemoryCredentials:
        def get_password(self, service: str, account: str) -> str | None:
            return values.get((service, account))

        def set_password(self, service: str, account: str, password: str) -> None:
            values[(service, account)] = password

        def delete_password(self, service: str, account: str) -> None:
            values.pop((service, account), None)

    def deny_real_backend(*_args, **_kwargs):
        real_attempts.append("real_credential_backend")
        logging.getLogger(__name__).error("research_test_real_credential_backend_forbidden")
        pytest.fail("test fixture must not access a real credential backend", pytrace=False)

    # Existing aliases and later imports must resolve to the same case-owned vault.
    for module in list(sys.modules.values()):
        if (
            module
            and getattr(module, "__name__", "").startswith("app.research_web")
            and hasattr(module, "default_credential_backend")
        ):
            monkeypatch.setattr(module, "default_credential_backend", MemoryCredentials)
    for backend in (
        credential_backend.SystemKeyringBackend,
        credential_backend.PrivateFileCredentialBackend,
    ):
        monkeypatch.setattr(backend, "__init__", deny_real_backend)
        for method in ("get_password", "set_password", "delete_password"):
            monkeypatch.setattr(backend, method, deny_real_backend)
    monkeypatch.setattr(keyring, "get_keyring", deny_real_backend)
    monkeypatch.setattr(keyring.core, "get_keyring", deny_real_backend)
    # Keep the existing public test facade, sharing storage with explicit backends.
    monkeypatch.setattr(
        keyring, "get_password", lambda service, account: values.get((service, account))
    )
    monkeypatch.setattr(
        keyring,
        "set_password",
        lambda service, account, value: values.__setitem__((service, account), value),
    )
    monkeypatch.setattr(
        keyring, "delete_password", lambda service, account: values.pop((service, account), None)
    )
    try:
        yield values
    finally:
        values.clear()
        assert not real_attempts, "a real credential fallback was attempted during this test"


class NativeFixture:
    def __init__(self):
        self.calls = []
        self.fail_prompt = False
        self.confirm_delete = True
        self.running = set()

    async def rpc(self, method, payload):
        self.calls.append((method, payload))
        if method == "host.describe":
            return {"version": "fixture", "model": "fixture", "provider": "fixture"}
        if method == "credentials.describe":
            return {"credentials": {"RESEARCH_DSH_API_KEY": {"configured": True, "writable": True}}}
        if method == "llm.models":
            return {
                "groups": [
                    {
                        "id": "deepseek-official",
                        "models": [{"id": "deepseek-flash"}, {"id": "new-model"}],
                    }
                ],
                "failures": [],
            }
        if method == "session.prompt" and self.fail_prompt:
            raise RuntimeFailure("connection lost")
        if method == "subagent.list":
            return {"entries": []}
        if method == "session.list":
            return {
                "items": [
                    {"sessionId": session_id, "running": True}
                    for session_id in sorted(self.running)
                ]
            }
        if method == "session.delete":
            return {"deletedSessionIds": [payload["sessionId"]] if self.confirm_delete else []}
        if method == "skill.list":
            return {"skills": []}
        return {"accepted": True}

    async def plugin_json(self, method, path, *, params=None, payload=None):
        self.calls.append(
            (f"plugin:{method}", {"path": path, "params": params, "payload": payload})
        )
        if path == "/research/tabbit/status":
            return {
                "status": "ready",
                "pluginVersion": "0.3.4",
                "browserVersion": "1.13.23",
                "launcherPresent": True,
                "onlineInstances": 1,
                "selectedInstance": "ABCDEF0123456789",
            }
        if path == "/research/tabbit/access":
            return {"accepted": True}
        if path == "/research/tabbit/tabs":
            return {
                "instanceId": "ABCDEF0123456789",
                "tabs": [
                    {
                        "tabId": 7,
                        "title": "Live research page",
                        "url": "https://example.com/live",
                        "active": True,
                        "state": "available",
                    }
                ],
            }
        if path == "/research/tabbit/live-extract":
            return {
                "markers": [
                    {
                        "tabId": tab_id,
                        "title": "Live research page",
                        "marker": f"@[Live research page](rwb-tabbit:{tab_id}-token)",
                    }
                    for tab_id in payload["tabIds"]
                ]
            }
        raise AssertionError(path)

    async def history(self, sid):
        return []

    async def close(self):
        pass

    async def frames(self, channel):
        yield {"type": "connected", "channel": channel}
        await asyncio.Event().wait()


@pytest.fixture(scope="module")
def seed_catalog(tmp_path_factory):
    @cache
    def prepare():
        # Build lazily inside the case's isolated_keyring fixture.
        root = tmp_path_factory.mktemp("seed-capabilities")
        return CapabilityCatalog(root).root

    return prepare


@pytest.fixture
def seeded_store(tmp_path, seed_catalog, isolated_keyring):
    source = seed_catalog()
    try:
        copytree(source, tmp_path / "capabilities")
    except OSError:
        logging.getLogger(__name__).exception("research_test_capability_template_copy_failed")
        raise
    return Store(tmp_path)


@pytest.fixture
def api(tmp_path, request):
    # Other modules import api without registering our local seed fixtures.
    if request.module is sys.modules[__name__]:
        store = request.getfixturevalue("seeded_store")
    else:
        store = Store(tmp_path)
    native = NativeFixture()
    service = ResearchService(native, store)
    with TestClient(create_app(service)) as client:
        service.connected = {"mux", "host"}
        yield client, native, service


def test_release_maintenance_blocks_web_automation_and_report_entries(api):
    client, native, service = api
    client.portal.call(service.maintenance.begin, "a" * 32)
    before = list(native.calls)
    for path in (
        "/api/research/sessions",
        "/api/research/runtime/model/test",
        "/api/research/automations/missing/run",
        "/api/research/report-workflows/missing/run",
    ):
        response = client.post(path, json={})
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "release_maintenance"
    assert native.calls == before
    client.portal.call(service.maintenance.end, "a" * 32)
    assert client.post("/api/research/sessions", json={"mode": "fingpt"}).status_code == 201


def test_release_idle_refuses_any_unverified_hot_state(api):
    client, native, service = api
    hot = service.store.root / "hot"
    hot.mkdir()
    before = list(native.calls)
    assert client.portal.call(service.release_idle) is False
    assert native.calls == before


def test_release_idle_refuses_alias_hot_state(api, tmp_path):
    client, _native, service = api
    (service.store.root / "hot").symlink_to(tmp_path / "missing-hot")
    assert client.portal.call(service.release_idle) is False


def test_release_idle_includes_native_children_and_report_workers(api):
    client, native, service = api
    original = native.rpc

    async def activity(method, payload):
        if method == "session.list":
            return {"items": [{"sessionId": "external-parent", "running": False}]}
        if method == "subagent.list":
            return {"entries": [{"kind": "child", "id": "child", "activity": "running"}]}
        return await original(method, payload)

    native.rpc = activity
    assert client.portal.call(service.release_idle) is False
    native.rpc = original
    stopped = asyncio.Event()

    async def worker():
        await stopped.wait()

    async def spawn():
        service.report_workflows.runtime.tasks["fixture"] = asyncio.create_task(worker())
        return True

    client.portal.call(spawn)
    assert client.portal.call(service.release_idle) is False
    client.portal.call(stopped.set)
    service.report_workflows.runtime.tasks.clear()


@pytest.mark.parametrize("source", ["sdk", "wind_api", "storage", "directory", "plugin"])
def test_release_idle_includes_current_datahub_and_plugin_work(api, monkeypatch, source):
    from types import SimpleNamespace

    from app.research_web.datahub import providers_wind_api, worker_activity

    client, _, service = api
    storage_runner = service.datahub.storage_runner
    directory_task = object()
    monkeypatch.setattr(
        worker_activity, "active_futures", lambda: (object(),) if source == "sdk" else ()
    )
    monkeypatch.setattr(
        providers_wind_api, "activity_witness", lambda: {"active": source == "wind_api"}
    )
    if source == "storage":
        service.datahub.storage_runner = SimpleNamespace(active=True)
    if source == "directory":
        service.datahub.directory_tasks.add(directory_task)
    if source == "plugin":
        service.plugin_inflight = 1
    try:
        assert client.portal.call(service.release_idle) is False
    finally:
        service.datahub.storage_runner = storage_runner
        service.datahub.directory_tasks.discard(directory_task)
        service.plugin_inflight = 0


@pytest.mark.parametrize(
    "witness,expected",
    [({"active": True}, True), ({"active": False}, False), ({"active": 1}, None), ({}, None)],
)
def test_resident_includes_real_wind_api_future_and_unknown_is_not_idle(
    api, monkeypatch, witness, expected
):
    from app.research_web.datahub import providers_cjpy, providers_wind_api

    client, _, _ = api
    monkeypatch.setattr(providers_cjpy, "active_futures", lambda: ())
    monkeypatch.setattr(providers_wind_api, "activity_witness", lambda: witness)
    assert client.get("/api/research/resident").json()["active"] is expected


def test_resident_blocks_during_weekly_data_preparation(api, monkeypatch):
    from app.research_web.datahub import providers_cjpy, providers_wind_api

    client, _, service = api
    monkeypatch.setattr(providers_cjpy, "active_futures", lambda: ())
    monkeypatch.setattr(providers_wind_api, "activity_witness", lambda: {"active": False})
    service.report_workflows.catalog.data["runs"]["preparing"] = {"status": "preparing_data"}
    assert client.get("/api/research/resident").json()["active"] is True
    service.report_workflows.catalog.data["runs"].clear()


@pytest.mark.parametrize(
    "witness,expected",
    [
        ({"active": True}, True),
        ({"active": False}, False),
        ({"active": None}, None),
        ({"active": 1}, None),
        ({}, None),
    ],
)
def test_resident_includes_market_activity_and_rejects_unknown(api, monkeypatch, witness, expected):
    from app.research_web.datahub import providers_cjpy, providers_wind_api

    client, _, service = api
    monkeypatch.setattr(providers_cjpy, "active_futures", lambda: ())
    monkeypatch.setattr(providers_wind_api, "activity_witness", lambda: {"active": False})
    monkeypatch.setattr(service.market, "activity_witness", lambda: witness, raising=False)
    assert client.get("/api/research/resident").json()["active"] is expected


def test_resident_sees_real_sessionless_market_collection(api, monkeypatch):
    from app.research_web.datahub import providers_cjpy, providers_wind_api

    class BlockingMarketProvider:
        def __init__(self):
            self.started = asyncio.Event()
            self.release = asyncio.Event()

        async def fetch(self, _section, **_parameters):
            self.started.set()
            await self.release.wait()
            return {
                "rows": [],
                "summary": {},
                "provider": "fixture",
                "complete": True,
                "pagination_complete": True,
            }

        async def close(self):
            return None

    client, _, service = api
    provider = BlockingMarketProvider()
    service.market.provider = provider
    monkeypatch.setattr(providers_cjpy, "active_futures", lambda: ())
    monkeypatch.setattr(providers_wind_api, "activity_witness", lambda: {"active": False})
    assert client.post(
        "/api/research/market/refresh", json={"sections": ["quotes"]}
    ).status_code in {404, 405}
    result = client.portal.call(service.market.refresh, ["quotes"])
    assert result["status"] in {"pending", "running"}
    client.portal.call(provider.started.wait)
    try:
        assert service.running == {}
        assert client.get("/api/research/resident").json()["active"] is True
    finally:
        client.portal.call(provider.release.set)
        client.portal.call(asyncio.sleep, 0)
    assert client.get("/api/research/resident").json()["active"] is False


def test_create_submit_duplicate_never_replays(api, monkeypatch):
    from datetime import UTC, datetime

    class Clock(datetime):
        current = datetime(2026, 10, 14, 16, 0, tzinfo=UTC)

        @classmethod
        def now(cls, tz=None):
            return cls.current.astimezone(tz)

    monkeypatch.setattr("app.research_web.service.datetime", Clock)
    client, native, _ = api
    created = client.post("/api/research/sessions", json={"mode": "fingpt"})
    assert created.status_code == 201
    sid = created.json()["id"]
    assert created.json()["research_depth"] == "instant"
    endpoint = f"/api/research/sessions/{sid}/messages"
    for day in (14, 15):
        Clock.current = datetime(2026, 10, day, 16, 0, tzinfo=UTC)
        response = client.post(
            endpoint, json={"text": "你好"}, headers={"Idempotency-Key": "abcdefgh"}
        )
        assert response.status_code == 202, response.text
    assert len([call for call in native.calls if call[0] == "session.prompt"]) == 1
    prompt = next(payload for method, payload in native.calls if method == "session.prompt")
    sent_text = prompt["content"][0]["text"]
    assert "UTC=2026-10-14T16:00:00+00:00" in sent_text
    assert "不是资料证据" in sent_text
    assert "不证明交易日、行情日期或网页已被访问" in sent_text
    assert sent_text.index("[RESEARCH_TASK:") < sent_text.index("本次执行时钟")
    assert (
        client.post(
            endpoint, json={"text": "别的问题"}, headers={"Idempotency-Key": "abcdefgh"}
        ).status_code
        == 400
    )


def test_ordinary_task_receives_truthful_capability_and_data_readiness(api, monkeypatch):
    import json

    from app.research_web.datahub import catalog

    dependency_status = catalog._dependency_status
    monkeypatch.setattr(
        catalog,
        "_dependency_status",
        lambda source, dependencies: (
            (False, "blocked_dependency")
            if source in {"baostock", "akshare"}
            else dependency_status(source, dependencies)
        ),
    )

    client, native, service = api
    mc_row = service.capabilities.row("market-commentary")
    mc_row["draft"]["metadata"]["data_requirements"] = []
    mc_row["versions"][str(mc_row["version"])]["metadata"]["data_requirements"] = []
    service.capabilities.save()
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    response = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": "合成任务"},
        headers={"Idempotency-Key": "readiness-context"},
    )
    assert response.status_code == 202
    payload = next(body for name, body in native.calls if name == "session.prompt")
    text = payload["content"][0]["text"]
    raw = text.split("本次工具与能力准入快照：", 1)[1].split("\n", 1)[0]
    context = json.loads(raw)
    skill = next(
        item for item in context["capabilities"] if item["native_name"] == "market-commentary"
    )
    assert skill["admitted"] is False
    assert "data_contract_missing" in skill["missing_codes"]
    calendar = next(
        item for item in context["data_tools"] if item["tool_id"] == "get_trading_calendar"
    )
    assert calendar["callable"] is True
    web = next(item for item in context["data_tools"] if item["tool_id"] == "web_search")
    assert web["callable"] is True
    assert "不要重复" in text
    assert "chinese_font_path" in text


def test_tabbit_status_access_inventory_and_live_message(api):
    client, native, _ = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]

    status = client.get("/api/research/runtime/tabbit")
    assert status.status_code == 200
    assert status.json()["status"] == "ready"
    assert status.json()["web_fetch_enabled"] is False

    denied = client.get(f"/api/research/sessions/{sid}/tabbit-tabs")
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "tabbit_page_access_required"

    grant = client.post(f"/api/research/sessions/{sid}/tabbit-access", json={"decision": "approve"})
    assert grant.status_code == 200
    tabs = client.get(f"/api/research/sessions/{sid}/tabbit-tabs?q=research")
    assert tabs.status_code == 200
    assert tabs.json()["items"][0]["tab_id"] == 7

    response = client.post(
        f"/api/research/sessions/{sid}/messages",
        headers={"Idempotency-Key": "tabbit-message-1"},
        json={
            "text": "总结这个页面",
            "tabbit_tabs": [{"tab_id": 7, "instance_id": "ABCDEF0123456789"}],
            "tabbit_live_confirmed": True,
        },
    )
    assert response.status_code == 202, response.text
    prompt = [call for call in native.calls if call[0] == "session.prompt"][-1][1]
    sent_text = prompt["content"][0]["text"]
    assert "@[Live research page](rwb-tabbit:7-token)" in sent_text


def test_tabbit_live_message_requires_confirmation_and_limits_selection(api):
    client, _, _ = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    client.post(f"/api/research/sessions/{sid}/tabbit-access", json={"decision": "approve"})

    unconfirmed = client.post(
        f"/api/research/sessions/{sid}/messages",
        headers={"Idempotency-Key": "tabbit-message-2"},
        json={
            "text": "总结",
            "tabbit_tabs": [{"tab_id": 7, "instance_id": "ABCDEF0123456789"}],
        },
    )
    assert unconfirmed.status_code == 409
    assert unconfirmed.json()["error"]["code"] == "tabbit_claim_confirmation_required"

    too_many = client.post(
        f"/api/research/sessions/{sid}/messages",
        headers={"Idempotency-Key": "tabbit-message-3"},
        json={
            "text": "总结",
            "tabbit_tabs": [
                {"tab_id": index, "instance_id": "ABCDEF0123456789"} for index in range(9)
            ],
            "tabbit_live_confirmed": True,
        },
    )
    assert too_many.status_code == 422


def test_tabbit_settings_validate_dependency_and_report_restart(api):
    client, _, _ = api
    invalid = client.put(
        "/api/research/runtime/tabbit",
        json={"browser_enabled": False, "web_fetch_enabled": True},
    )
    assert invalid.status_code == 409
    assert invalid.json()["error"]["code"] == "tabbit_web_fetch_requires_browser"

    saved = client.put(
        "/api/research/runtime/tabbit",
        json={
            "browser_enabled": True,
            "web_fetch_enabled": True,
            "instance_id": "ABCDEF0123456789",
        },
    )
    assert saved.status_code == 200
    assert saved.json()["restart_required"] is True


def test_session_soft_delete_restore_is_recoverable_and_never_archives_native_history(api):
    client, native, service = api
    created = client.post("/api/research/sessions", json={}).json()
    sid = created["id"]
    artifact = service.store.directory(sid) / "outputs" / "retained.md"
    artifact.write_text("保留的研究产物", encoding="utf-8")

    deleted = client.delete(f"/api/research/sessions/{sid}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted_at"]
    assert sid not in {item["id"] for item in client.get("/api/research/sessions").json()["items"]}
    deleted_items = client.get("/api/research/sessions?view=deleted").json()["items"]
    assert [item["id"] for item in deleted_items] == [sid]
    assert deleted_items[0]["mode"] == "fingpt"
    assert client.get(f"/api/research/sessions/{sid}").status_code == 410
    assert client.get(f"/api/research/sessions/{sid}").json()["error"]["code"] == "session_deleted"
    assert artifact.read_text(encoding="utf-8") == "保留的研究产物"
    assert not any(call[0] == "workspace.archiveSession" for call in native.calls)

    repeated = client.delete(f"/api/research/sessions/{sid}")
    assert repeated.status_code == 200
    assert repeated.json()["deleted_at"] == deleted.json()["deleted_at"]

    restored = client.post(f"/api/research/sessions/{sid}/restore")
    assert restored.status_code == 200
    assert "deleted_at" not in restored.json()
    assert sid in {item["id"] for item in client.get("/api/research/sessions").json()["items"]}
    assert client.get(f"/api/research/sessions/{sid}").status_code == 200
    assert artifact.read_text(encoding="utf-8") == "保留的研究产物"
    assert client.post(f"/api/research/sessions/{sid}/restore").status_code == 200


def test_session_soft_delete_rejects_busy_and_unknown_sessions(api):
    client, native, service = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    service.store.session(sid)["status"] = "running"
    service.store.save()
    native.running.add(sid)

    busy = client.delete(f"/api/research/sessions/{sid}")
    assert busy.status_code == 409
    assert busy.json()["error"]["code"] == "session_busy"
    assert client.get(f"/api/research/sessions/{sid}").status_code == 200

    unknown = client.delete("/api/research/sessions/00000000-0000-0000-0000-000000000000")
    assert unknown.status_code == 400
    assert unknown.json()["error"]["code"] == "invalid_resource"
    assert client.get("/api/research/sessions?view=unknown").status_code == 422


def test_session_soft_delete_reconciles_stale_cached_running_state(api):
    client, _, service = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    service.store.data["sessions"][sid]["status"] = "running"
    service.store.save()

    response = client.delete(f"/api/research/sessions/{sid}")

    assert response.status_code == 200
    assert response.json()["deleted_at"]
    assert response.json()["status"] == "idle"


def test_deleted_session_can_be_permanently_deleted_with_native_confirmation(api):
    client, native, service = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    artifact = service.store.directory(sid) / "outputs" / "removed.md"
    artifact.write_text("永久删除", encoding="utf-8")
    client.delete(f"/api/research/sessions/{sid}")

    response = client.delete(f"/api/research/sessions/{sid}/permanent")

    assert response.status_code == 200
    assert response.json() == {"id": sid, "purged": True}
    assert ("session.delete", {"sessionId": sid}) in native.calls
    assert not artifact.exists()
    assert sid not in service.store.data["sessions"]
    assert client.get(f"/api/research/sessions/{sid}").status_code == 400


def test_permanent_delete_removes_sealed_capabilities_and_private_datahub_state(api):
    client, _, service = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    session_root = service.store.directory(sid)
    sealed = session_root / "resources" / "capabilities" / "fund-research-workflow" / "2"
    sealed.mkdir(parents=True)
    capability = sealed / "SKILL.md"
    capability.write_text("# sealed capability", encoding="utf-8")
    capability.chmod(0o400)
    sealed.chmod(0o500)

    private_paths = [
        service.store.root / ".control" / "snapshots" / sid,
        service.store.root / ".control" / "calls" / sid,
    ]
    for private in private_paths:
        private.mkdir(parents=True)
        (private / "record.json").write_text("{}", encoding="utf-8")

    deleted = client.delete(f"/api/research/sessions/{sid}")
    assert deleted.status_code == 200, deleted.text

    response = client.delete(f"/api/research/sessions/{sid}/permanent")

    assert response.status_code == 200, response.text
    assert not session_root.exists()
    assert all(not private.exists() for private in private_paths)


def test_expired_deleted_session_is_purged_when_deleted_view_is_loaded(api):
    client, _, service = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    client.delete(f"/api/research/sessions/{sid}")
    service.store.session(sid, include_deleted=True)["deleted_at"] = 0
    service.store.save()

    response = client.get("/api/research/sessions?view=deleted")

    assert response.status_code == 200
    assert response.json()["items"] == []
    assert sid not in service.store.data["sessions"]


def test_expired_deleted_session_cannot_be_restored_before_the_next_purge_cycle(api):
    client, _, service = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    client.delete(f"/api/research/sessions/{sid}")
    service.store.session(sid, include_deleted=True)["deleted_at"] = 0
    service.store.save()

    response = client.post(f"/api/research/sessions/{sid}/restore")

    assert response.status_code == 410
    assert response.json()["error"]["code"] == "session_restore_expired"
    assert service.store.session(sid, include_deleted=True)["deleted_at"] == 0


def test_permanent_delete_requires_soft_delete(api):
    client, _, _ = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]

    response = client.delete(f"/api/research/sessions/{sid}/permanent")

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "session_not_deleted"


def test_permanent_delete_keeps_tombstone_when_dsh_does_not_confirm(api):
    client, native, service = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    artifact = service.store.directory(sid) / "outputs" / "retained.md"
    artifact.write_text("仍可重试", encoding="utf-8")
    client.delete(f"/api/research/sessions/{sid}")
    native.confirm_delete = False

    response = client.delete(f"/api/research/sessions/{sid}/permanent")

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "native_session_delete_unconfirmed"
    assert service.store.session(sid, include_deleted=True)["deleted_at"]
    assert artifact.read_text(encoding="utf-8") == "仍可重试"


@pytest.mark.asyncio
async def test_online_retention_loop_purges_without_opening_deleted_view(tmp_path, monkeypatch):
    import app.research_web.service as service_module

    monkeypatch.setattr(service_module, "SESSION_PURGE_INTERVAL_SECONDS", 0.01)
    service = ResearchService(NativeFixture(), Store(tmp_path))
    row = service.store.create("fingpt", "到期研究")
    service.store.soft_delete(row["id"])
    service.store.session(row["id"], include_deleted=True)["deleted_at"] = 0
    service.store.save()

    task = asyncio.create_task(service._retention_loop())
    try:
        for _ in range(100):
            if row["id"] not in service.store.data["sessions"]:
                break
            await asyncio.sleep(0.01)
        assert row["id"] not in service.store.data["sessions"]
    finally:
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


def test_datahub_read_only_catalog_authenticated_queries_and_upgrade(api):
    import httpx
    from test_datahub import nav_page, nav_row

    from app.research_web.datahub import BusinessQuery

    client, native, service = api
    catalog = client.get("/api/research/data/catalog")
    assert catalog.status_code == 200
    assert len(catalog.json()["capabilities"]) == 23
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    assert client.get(f"/api/research/sessions/{sid}").json()["datasets"] == []
    called = []

    def provider(request):
        called.append(request)
        return httpx.Response(200, json=nav_page([nav_row("2025-12-31")], 1))

    service.datahub.transport = httpx.MockTransport(provider)
    payload = {
        "session_id": sid,
        "call_id": "api-test",
        "query": BusinessQuery(
            capability="fund_data", parameters={"dataset": "nav", "code": "000001"}
        ).model_dump(),
    }
    for path in ("business-query", "cancel"):
        assert client.post(f"/api/research/internal/data/{path}", json=payload).status_code == 403
    assert called == []
    headers = {"X-Research-Data-Key": service.datahub.control["token"]}
    response = client.post(
        "/api/research/internal/data/business-query", json=payload, headers=headers
    )
    assert response.status_code == 200, response.text
    dataset = response.json()
    did = dataset["dataset_id"]
    assert len(called) == 1
    prefix = f"/api/research/sessions/{sid}/datasets/{did}"
    assert client.get(prefix + "/rows?offset=0&limit=1").json()["total"] == 1
    assert client.get(prefix + "/rows?limit=501").status_code in {400, 422}
    detail = client.get(prefix).json()
    assert client.get(detail["files"][0]["url"]).status_code == 200
    assert client.get(f"/api/research/sessions/{sid}/files").json()["items"] == []
    assert len(client.get(f"/api/research/sessions/{sid}").json()["datasets"]) == 1
    source_text = f"请保留这段原文，继续分析 inputs/datasets/{did}/rows.json。"

    async def history_with_original_dataset(requested_sid):
        if requested_sid != sid:
            return []
        return [
            {
                "event": {
                    "seq": 1,
                    "type": "user/message",
                    "data": {
                        "id": "original-user-message",
                        "content": [{"type": "text", "text": source_text}],
                    },
                }
            }
        ]

    native.history = history_with_original_dataset
    service.loaded.discard(sid)
    upgraded = client.post(f"/api/research/sessions/{sid}/upgrade").json()
    new_sid = upgraded["id"]
    copied = client.get(f"/api/research/sessions/{new_sid}/datasets").json()["items"][0]
    assert copied["dataset_id"] != did
    copied_detail = client.get(
        f"/api/research/sessions/{new_sid}/datasets/{copied['dataset_id']}"
    ).json()
    assert copied_detail["origin_dataset_id"] == did
    assert copied_detail["retrieved_at"] == detail["retrieved_at"]
    assert copied_detail["origin_manifest_sha256"] == detail["manifest_sha256"]
    original_draft = "继续研究以下会话：\nuser: " + source_text
    assert upgraded["draft"].startswith(original_draft)
    handoff = upgraded["draft"][len(original_draft) :]
    assert f'"origin_dataset_id": "{did}"' in handoff
    assert f'"dataset_id": "{copied["dataset_id"]}"' in handoff
    assert copied_detail["origin_manifest_sha256"] in handoff
    assert copied_detail["manifest_sha256"] in handoff
    assert copied_detail["retrieved_at"] in handoff
    for item in copied_detail["files"]:
        assert item["path"] in handoff and item["sha256"] in handoff
        assert (service.store.directory(new_sid) / item["path"]).is_file()
    assert f"inputs/datasets/{did}/" not in handoff
    assert str(service.store.directory(sid)) not in handoff
    assert client.get(f"/api/research/sessions/{sid}").json()["messages"][0]["text"] == source_text
    assert client.get(copied_detail["files"][0]["url"]).status_code == 200
    assert client.get(prefix.replace(sid, new_sid)).status_code == 400
    assert len(called) == 1


def test_unknown_admission_not_retried(api):
    client, native, _ = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    native.fail_prompt = True
    for _ in range(2):
        response = client.post(
            f"/api/research/sessions/{sid}/messages",
            json={"text": "你好"},
            headers={"Idempotency-Key": "abcdefgh"},
        )
        assert response.status_code == 503
    assert len([call for call in native.calls if call[0] == "session.prompt"]) == 1


@pytest.mark.parametrize("extension", ["docx", "pptx"])
def test_office_document_upload_preserves_bytes_and_session_ownership(api, extension):
    from io import BytesIO

    stream = BytesIO()
    if extension == "docx":
        from docx import Document

        document = Document()
        document.add_heading("Word 验收报告", level=0)
        document.add_paragraph("这段内容保持不变。")
        document.save(stream)
    else:
        import zipfile

        # Upload is byte transport, not an Office renderer. Reuse the minimal
        # slide-package fixture shape used by test_report_rendering; this does
        # not certify that PowerPoint opened or edited the fixture.
        with zipfile.ZipFile(stream, "w") as package:
            package.writestr(
                "ppt/slides/slide1.xml",
                '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                "<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>研究概览</a:t>"
                "</a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>",
            )
    body = stream.getvalue()
    client, _, _ = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    response = client.post(
        f"/api/research/sessions/{sid}/uploads",
        files=[("files", (f"中文 验收.{extension}", body, "application/octet-stream"))],
    )
    assert response.status_code == 200, response.text
    item = response.json()["items"][0]
    assert client.get(item["url"]).content == body
    other = client.post("/api/research/sessions", json={}).json()["id"]
    assert client.get(item["url"].replace(sid, other)).status_code == 400


@pytest.mark.parametrize(
    ("extension", "preview_type", "download_type"),
    [
        ("md", "text/plain", "text/markdown"),
        ("html", "text/html", "text/html"),
        ("txt", "text/plain", "text/plain"),
    ],
)
def test_upload_ownership_and_preview_sandbox(api, extension, preview_type, download_type):
    client, _, service = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    uploaded = client.post(
        f"/api/research/sessions/{sid}/uploads",
        files=[("files", (f"../note.{extension}", b"# Notes", download_type))],
    )
    if extension == "md":
        assert uploaded.status_code == 200, uploaded.text
        file = uploaded.json()["items"][0]
    else:
        # HTML/TXT are output formats, not permitted research uploads.
        assert uploaded.status_code == 400, uploaded.text
        output = service.store.directory(sid) / "outputs" / f"note.{extension}"
        output.write_bytes(b"# Notes")
        file = service.store.files(sid)[0]
    preview = client.get(file["preview_url"])
    assert preview.status_code == 200
    assert preview.headers["content-type"].startswith(preview_type)
    assert preview.content == b"# Notes"
    download = client.get(file["url"])
    assert download.headers["content-type"].startswith(download_type)
    assert download.content == preview.content
    assert "sandbox" in preview.headers["content-security-policy"]
    assert "allow-same-origin" not in preview.headers["content-security-policy"]
    other = client.post("/api/research/sessions", json={}).json()["id"]
    assert client.get(file["url"].replace(sid, other)).status_code == 400


def test_document_business_api_generates_download_and_reads_owned_word(api, monkeypatch):
    import sys
    from io import BytesIO
    from pathlib import Path

    from docx import Document

    from app.research_web import sandbox

    client, _, service = api
    native_sandbox = sys.platform == "darwin" and Path("/usr/bin/sandbox-exec").is_file()
    rejected = []
    if not native_sandbox:
        original_run = sandbox.run_script

        def observe_refusal(*args, **kwargs):
            try:
                return original_run(*args, **kwargs)
            except sandbox.SandboxError as exc:
                assert "verified native macOS sandbox" in str(exc)
                rejected.append(True)
                raise

        monkeypatch.setattr(sandbox, "run_script", observe_refusal)

    async def unavailable_native(_session_id, _document):
        return {"outcome": "failed", "code": "native_document_executor_not_ready"}

    monkeypatch.setattr(service.local_integrations, "run_document", unavailable_native)
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    endpoint = f"/api/research/sessions/{sid}/document-operations"
    body = {
        "format": "docx",
        "mode": "file",
        "operation": "generate",
        "content": {
            "title": "Word 验收报告",
            "paragraphs": ["这段内容保持不变。", "报告版本 A。"],
            "tables": [[["项目", "数值"], ["样本", "2"]]],
        },
    }
    response = client.post(endpoint, json=body)
    assert response.status_code == 200, response.text
    result = response.json()
    if not native_sandbox:
        assert rejected == [True]
        assert result == {
            "status": "failed",
            "mode": "file",
            "code": "document_operation_failed",
            "files": [],
        }
        assert service.store.files(sid) == []
        unavailable = client.post(endpoint, json={**body, "mode": "native"}).json()
        assert unavailable["code"] == "native_document_executor_not_ready"
        assert client.post(endpoint, json={**body, "path": "/etc/passwd"}).status_code == 422
        return
    assert result["status"] == "completed", result
    downloaded = client.get(result["output"]["url"])
    assert Document(BytesIO(downloaded.content)).paragraphs[2].text == "报告版本 A。"
    read = client.post(
        endpoint,
        json={
            "format": "docx",
            "mode": "file",
            "operation": "read",
            "file_id": result["output"]["id"],
        },
    ).json()
    assert read["document"]["tables"][0][1][1] == "2"
    unavailable = client.post(endpoint, json={**body, "mode": "native"}).json()
    assert unavailable["status"] == "failed"
    assert unavailable["code"] == "native_document_executor_not_ready"
    assert unavailable["mode"] == "native"
    assert client.post(endpoint, json={**body, "path": "/etc/passwd"}).status_code == 422


def test_cross_origin_and_invalid_credentials_do_not_leak_input(api):
    client, _, _ = api
    assert (
        client.post(
            "/api/research/sessions", json={}, headers={"Origin": "https://evil.test"}
        ).status_code
        == 403
    )
    response = client.put(
        "/api/research/runtime/model", json={"provider": "bad", "api_key": "secret-canary"}
    )
    assert response.status_code == 422
    assert "secret-canary" not in response.text


def test_tailscale_origin_is_opt_in_and_exact(monkeypatch):
    origin = "https://research.tail123abc.ts.net"
    monkeypatch.delenv("RESEARCH_WEB_PRIVATE_ORIGIN", raising=False)
    assert TestClient(create_app(), base_url=origin).get("/").status_code == 400
    monkeypatch.setenv("RESEARCH_WEB_PRIVATE_ORIGIN", origin)
    # No lifespan: these static and rejection checks must not start a runtime.
    client = TestClient(create_app(), base_url=origin)
    assert client.get("/").status_code == 200
    assert client.get("/", headers={"Origin": origin}).status_code == 200
    for host in ("other.tail123abc.ts.net", "research.tail123abc.ts.net.evil.test"):
        assert client.get("/", headers={"Host": host}).status_code == 400
    for foreign in ("https://evil.test", "http://localhost", "null"):
        assert (
            client.post("/api/research/sessions", json={}, headers={"Origin": foreign}).status_code
            == 403
        )
    assert (
        client.get("/", headers={"Origin": origin, "Sec-Fetch-Site": "cross-site"}).status_code
        == 403
    )
    assert (
        client.get(
            "/", headers={"Host": "evil.test", "X-Forwarded-Host": "research.tail123abc.ts.net"}
        ).status_code
        == 400
    )
    assert client.get("/", headers={"Host": "research.tail123abc.ts.net:444"}).status_code == 400
    assert (
        client.get(
            "/", headers={"Host": "research.tail123abc.ts.net:443", "Origin": origin}
        ).status_code
        == 200
    )
    assert client.get("/", headers={"Host": "localhost", "Origin": origin}).status_code == 403
    assert (
        client.get("/", headers={"Host": "localhost", "Origin": "https://localhost"}).status_code
        == 200
    )
    assert client.get("/", headers={"Origin": origin}, follow_redirects=False).status_code == 200
    assert (
        TestClient(create_app(), base_url="http://research.tail123abc.ts.net").get("/").status_code
        == 400
    )


@pytest.mark.parametrize("base", ["http://localhost", "https://research.tail123abc.ts.net"])
@pytest.mark.parametrize("path", ["/", "/#/fingpt", "/#/claw", "/?source=link"])
def test_clicked_entry_navigation_loads_shell_only(monkeypatch, base, path):
    monkeypatch.setenv("RESEARCH_WEB_PRIVATE_ORIGIN", "https://research.tail123abc.ts.net")
    client = TestClient(create_app(), base_url=base)
    response = client.get(
        path,
        headers={
            "Sec-Fetch-Site": "cross-site",
            "Sec-Fetch-Mode": "navigate",
            "Sec-Fetch-Dest": "document",
            "Sec-Fetch-User": "?1",
            "Referer": "https://external.example/article",
        },
    )
    assert response.status_code == 200
    assert 'src="/static/app.mjs"' in response.text
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert response.headers["cache-control"] == "no-store"
    assert "access-control-allow-origin" not in response.headers


@pytest.mark.parametrize(
    "method,path,override",
    [
        ("POST", "/", {}),
        ("GET", "/api/research/runtime", {}),
        ("POST", "/api/research/sessions", {}),
        ("GET", "/static/app.mjs", {}),
        ("GET", "/", {"Sec-Fetch-Mode": "cors"}),
        ("GET", "/", {"Sec-Fetch-Mode": "no-cors", "Sec-Fetch-Dest": "empty"}),
        ("GET", "/", {"Sec-Fetch-Dest": "iframe"}),
        ("GET", "/", {"Sec-Fetch-Dest": "frame"}),
        ("GET", "/", {"Sec-Fetch-User": None}),
        ("GET", "/", {"Sec-Fetch-User": "?0"}),
        ("GET", "/", {"Origin": "https://external.example"}),
        ("GET", "/", {"Origin": "null"}),
    ],
)
def test_clicked_entry_exception_does_not_admit_cross_site_api_or_embedding(
    monkeypatch, method, path, override
):
    monkeypatch.setenv("RESEARCH_WEB_PRIVATE_ORIGIN", "https://research.tail123abc.ts.net")
    client = TestClient(create_app(), base_url="https://research.tail123abc.ts.net")
    headers = {
        "Sec-Fetch-Site": "cross-site",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-User": "?1",
    }
    headers.update(override)
    response = client.request(
        method, path, headers={k: v for k, v in headers.items() if v is not None}
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "origin_denied"


def test_clicked_entry_still_requires_trusted_host_and_https(monkeypatch):
    monkeypatch.setenv("RESEARCH_WEB_PRIVATE_ORIGIN", "https://research.tail123abc.ts.net")
    headers = {
        "Sec-Fetch-Site": "cross-site",
        "Sec-Fetch-Mode": "navigate",
        "Sec-Fetch-Dest": "document",
        "Sec-Fetch-User": "?1",
    }
    for base in (
        "https://evil.test",
        "http://research.tail123abc.ts.net",
        "https://research.tail123abc.ts.net:444",
    ):
        assert TestClient(create_app(), base_url=base).get("/", headers=headers).status_code == 400


@pytest.mark.parametrize(
    "origin",
    [
        "*",
        "https://*.ts.net",
        "http://research.tail123abc.ts.net",
        "https://evil.test",
        "https://research.tail123abc.ts.net/",
        "https://research.tail123abc.ts.net:443",
        "https://user@research.tail123abc.ts.net",
        "https://research.tail123abc.ts.net?token=secret-canary",
        " https://research.tail123abc.ts.net",
    ],
)
def test_invalid_private_origin_fails_closed(monkeypatch, origin):
    monkeypatch.setenv("RESEARCH_WEB_PRIVATE_ORIGIN", origin)
    with pytest.raises(ValueError, match="private_origin_invalid") as error:
        create_app()
    assert "secret-canary" not in str(error.value)


def test_tailscale_same_origin_api_and_local_runtime_still_work(tmp_path, monkeypatch):
    origin = "https://research.tail123abc.ts.net"
    monkeypatch.setenv("RESEARCH_WEB_PRIVATE_ORIGIN", origin)
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    with TestClient(create_app(service), base_url=origin) as client:
        service.connected = {"mux", "host"}
        created = client.post("/api/research/sessions", json={}, headers={"Origin": origin})
        assert created.status_code == 201
        runtime = client.get("/api/research/runtime").json()
        assert runtime["web_access"] == {"mode": "tailscale", "origin": origin}
        assert client.get("http://127.0.0.1:8088/api/research/runtime").status_code == 200
        denied = client.post(
            "/api/research/sessions", json={}, headers={"Origin": "https://evil.test"}
        )
        assert denied.status_code == 403


@pytest.mark.parametrize(
    "service_only, tenant, automation, expected",
    [
        (False, False, "1", "available"),
        (False, False, "0", "disabled_automation"),
        (False, True, "1", "disabled_tenant"),
        (True, True, "1", "disabled_service_only"),
    ],
)
def test_runtime_reports_research_bot_configuration(
    tmp_path, monkeypatch, service_only, tenant, automation, expected
):
    from app.research_web import tenant_policy
    from app.research_web.client import ExternalExecutionClient

    monkeypatch.setenv("RWB_TENANT_MODE", "1" if tenant else "0")
    monkeypatch.setenv("RESEARCH_AUTOMATIONS_ENABLED", automation)
    monkeypatch.setattr(tenant_policy, "_gateway_key", lambda: "test-gateway-key")
    headers = {"X-RWB-Tenant-Gateway-Key": "test-gateway-key"} if tenant else {}
    transport = ExternalExecutionClient() if service_only else NativeFixture()
    service = ResearchService(transport, Store(tmp_path), auto_probe_on_start=False)

    with TestClient(create_app(service)) as client:
        runtime = client.get("/api/research/runtime", headers=headers)
        assert runtime.status_code == 200
        assert runtime.json()["research_bot"] == {
            "configuration": expected,
            "runtime_verification": "NOT_RUN",
        }
        bots = client.get("/api/research/research-bots", headers=headers)
        assert bots.status_code == (200 if expected == "available" else 403)


def test_no_dsh_connection_no_fake_success(api):
    client, _, service = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    service.connected.clear()
    response = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": "问题"},
        headers={"Idempotency-Key": "abcdefgh"},
    )
    assert response.status_code == 503


def test_model_selection_is_restored(tmp_path):
    store = Store(tmp_path)
    store.data["model"] = {"provider": "deepseek-official", "model": "custom-model"}
    store.save()
    assert (
        ResearchService(NativeFixture(), Store(tmp_path)).default_model["model"] == "custom-model"
    )


@pytest.mark.asyncio
async def test_unowned_instance_is_read_only(tmp_path):
    service = ResearchService(NativeFixture(), Store(tmp_path), expected_cwd=tmp_path / "owned")
    with pytest.raises(RuntimeFailure, match="专属"):
        await service.create()
    assert not any(method == "session.create" for method, _ in service.client.calls)


def test_skill_catalog_resumes_native_session_after_runtime_restart(api):
    client, native, _ = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    original = native.rpc
    resumed = False

    async def cold_rpc(method, payload):
        nonlocal resumed
        if method == "session.models":
            assert payload == {"sessionId": sid}
            resumed = True
        if method == "skill.list" and not resumed:
            raise RuntimeFailure("not attached", "session-not-found")
        return await original(method, payload)

    native.rpc = cold_rpc
    response = client.get("/api/research/skills")
    assert response.status_code == 200, response.text
    assert resumed


def test_child_activity_comes_from_native_parent_scoped_history(api):
    client, native, _ = api
    sid = client.post("/api/research/sessions", json={"mode": "claw"}).json()["id"]
    original = native.rpc

    async def child_rpc(method, payload):
        if method == "subagent.list":
            return {
                "entries": [
                    {
                        "kind": "child",
                        "id": "child-1",
                        "mode": "continuable",
                        "label": "行业分析",
                        "activity": "inactive",
                    }
                ]
            }
        if method == "subagent.history":
            assert payload["parentSessionId"] == sid
            assert payload["childSessionId"] == "child-1"
            return {
                "events": [
                    {
                        "event": {
                            "seq": 1,
                            "type": "tool/call",
                            "data": {"callId": "tool-1", "name": "web_search", "arguments": "{}"},
                        }
                    },
                    {
                        "event": {
                            "seq": 2,
                            "type": "turn/end",
                            "data": {
                                "reason": {
                                    "kind": "error",
                                    "error": {"message": "search unavailable"},
                                }
                            },
                        }
                    },
                ],
                "hasMore": False,
            }
        return await original(method, payload)

    native.rpc = child_rpc
    detail = client.get(f"/api/research/sessions/{sid}").json()
    assert detail["subagents"][0]["status"] == "failed"
    assert detail["subagents"][0]["error"] == "search unavailable"
    assert detail["activities"][0]["agent_id"] == "child-1"


def test_active_child_keeps_parent_stoppable_in_detail_and_history(api):
    client, native, service = api
    sid = client.post("/api/research/sessions", json={"mode": "claw"}).json()["id"]
    service.store.session(sid)["status"] = "completed"
    original = native.rpc

    async def child_rpc(method, payload):
        if method == "subagent.list":
            return {
                "entries": [
                    {
                        "kind": "child",
                        "id": "active-child",
                        "mode": "continuable",
                        "label": "分析",
                        "activity": "running",
                    }
                ]
            }
        if method == "subagent.history":
            return {"events": [], "hasMore": False}
        return await original(method, payload)

    native.rpc = child_rpc
    assert client.get(f"/api/research/sessions/{sid}").json()["status"] == "running"
    assert client.get("/api/research/sessions").json()["items"][0]["status"] == "running"


def test_session_list_bounds_child_queries_and_preserves_store_order(api):
    client, native, service = api
    session_ids = []
    for index in range(50):
        row = service.store.create("fingpt", f"研究 {index}")
        row["created"] = True
        row["status"] = "idle"
        row["updated_at"] = index
        session_ids.append(row["id"])
    not_created = service.store.create("fingpt", "未创建研究")
    not_created["updated_at"] = 50
    deleted = service.store.create("fingpt", "已删除研究")
    deleted["created"] = True
    deleted["updated_at"] = 51
    deleted["deleted_at"] = time.time()
    target = session_ids[24]
    service.store.session(target)["status"] = "completed"
    service.store.save()

    original = native.rpc
    active = 0
    max_active = 0
    queried_parents = []

    async def bounded_rpc(method, payload):
        nonlocal active, max_active
        if method == "session.list":
            return {"items": []}
        if method == "subagent.list":
            queried_parents.append(payload["parentSessionId"])
            active += 1
            max_active = max(max_active, active)
            try:
                await asyncio.sleep(0.01)
                entries = (
                    [{"id": "child", "activity": "running"}]
                    if payload["parentSessionId"] == target
                    else []
                )
                return {"entries": entries}
            finally:
                active -= 1
        return await original(method, payload)

    native.rpc = bounded_rpc
    response = client.get("/api/research/sessions?view=all")

    assert response.status_code == 200, response.text
    items = response.json()["items"]
    assert [item["id"] for item in items] == [
        deleted["id"],
        not_created["id"],
        *reversed(session_ids),
    ]
    assert next(item for item in items if item["id"] == target)["status"] == "running"
    assert all(item["status"] == "idle" for item in items if item["id"] != target)
    assert sorted(queried_parents) == sorted(session_ids)
    assert not_created["id"] not in queried_parents
    assert deleted["id"] not in queried_parents
    assert 1 < max_active <= 8


@pytest.mark.asyncio
async def test_session_list_reconciles_only_created_idle_stale_running_rows(
    seeded_store, monkeypatch
):
    native = NativeFixture()
    service = ResearchService(native, seeded_store)
    uncreated = service.store.create("fingpt", "未创建但缓存运行")
    native_running = service.store.create("fingpt", "原生仍在运行")
    child_running = service.store.create("fingpt", "子任务仍在运行")
    eligible = service.store.create("fingpt", "应恢复的陈旧运行会话")
    rows = [uncreated, native_running, child_running, eligible]
    for index, row in enumerate(rows):
        row["status"] = "running"
        row["updated_at"] = index
    for row in (native_running, child_running, eligible):
        row["created"] = True
    service.store.save()

    original = native.rpc

    async def eligibility_rpc(method, payload):
        if method == "session.list":
            return {"items": [{"sessionId": native_running["id"], "running": True}]}
        if method == "subagent.list":
            entries = (
                [{"id": "active-child", "activity": "running"}]
                if payload["parentSessionId"] == child_running["id"]
                else []
            )
            return {"entries": entries}
        return await original(method, payload)

    detail_calls = []

    async def tracked_detail(sid):
        detail_calls.append(sid)
        if sid == uncreated["id"]:
            raise RuntimeFailure("该会话未成功创建，请新建研究", "session_create_failed")
        return {"status": "completed"}

    native.rpc = eligibility_rpc
    monkeypatch.setattr(service, "detail", tracked_detail)
    items = await service.list_sessions()

    assert [item["id"] for item in items] == [row["id"] for row in reversed(rows)]
    statuses = {item["id"]: item["status"] for item in items}
    assert statuses[uncreated["id"]] == "running"
    assert statuses[native_running["id"]] == "running"
    assert statuses[child_running["id"]] == "running"
    assert statuses[eligible["id"]] == "completed"
    assert uncreated["id"] not in detail_calls
    assert native_running["id"] not in detail_calls
    assert child_running["id"] not in detail_calls
    assert detail_calls == [eligible["id"]]


@pytest.mark.asyncio
async def test_session_list_reconciles_stale_running_details_concurrently_in_order(
    seeded_store, monkeypatch
):
    native = NativeFixture()
    service = ResearchService(native, seeded_store)
    session_ids = []
    terminal_statuses = {}
    for index in range(10):
        row = service.store.create("fingpt", f"陈旧运行会话 {index}")
        row["created"] = True
        row["status"] = "running"
        row["updated_at"] = index
        session_ids.append(row["id"])
        terminal_statuses[row["id"]] = "completed" if index % 2 == 0 else "failed"
    service.store.save()

    active = 0
    max_active = 0
    finished = set()
    delay_seconds = 0.04

    async def delayed_detail(sid):
        nonlocal active, max_active
        active += 1
        max_active = max(max_active, active)
        try:
            await asyncio.sleep(delay_seconds)
            return {"status": terminal_statuses[sid]}
        finally:
            active -= 1
            finished.add(sid)

    monkeypatch.setattr(service, "detail", delayed_detail)
    started = time.monotonic()
    items = await service.list_sessions()
    elapsed = time.monotonic() - started

    concurrency_ok = 1 < max_active <= 8
    duration_ok = elapsed < delay_seconds * 6
    assert concurrency_ok and duration_ok, (
        f"max_active={max_active}, elapsed={elapsed:.3f}s, " f"limit={delay_seconds * 6:.3f}s"
    )
    assert 1 < max_active <= 8
    assert [item["id"] for item in items] == list(reversed(session_ids))
    assert [item["status"] for item in items] == [
        terminal_statuses[sid] for sid in reversed(session_ids)
    ]
    assert active == 0
    assert finished == set(session_ids)


@pytest.mark.asyncio
async def test_session_list_isolates_stale_detail_reconciliation_failure(seeded_store, monkeypatch):
    native = NativeFixture()
    service = ResearchService(native, seeded_store)
    rows = [service.store.create("fingpt", f"陈旧运行会话 {index}") for index in range(10)]
    for index, row in enumerate(rows):
        row["created"] = True
        row["status"] = "running"
        row["updated_at"] = index
    service.store.save()

    failed_sid = rows[-1]["id"]
    active = 0
    started = set()
    completed = set()
    cancelled = set()

    async def failing_detail(sid):
        nonlocal active
        active += 1
        started.add(sid)
        try:
            if sid == failed_sid:
                await asyncio.sleep(0.01)
                raise RuntimeFailure("detail reconciliation failed", "detail_reconciliation_failed")
            await asyncio.sleep(0.2)
            completed.add(sid)
            return {"status": "completed"}
        except asyncio.CancelledError:
            cancelled.add(sid)
            raise
        finally:
            active -= 1

    monkeypatch.setattr(service, "detail", failing_detail)
    summaries = await service.list_sessions()
    assert next(row for row in summaries if row["id"] == failed_sid)["history_warning"]
    active_after_failure = active
    completed_after_failure = set(completed)
    await asyncio.sleep(0.3)

    assert len(started) > 1
    assert active_after_failure == 0
    assert completed_after_failure == {row["id"] for row in rows} - {failed_sid}
    assert active == 0
    assert completed == completed_after_failure
    assert cancelled == set()


def test_session_list_isolates_slow_child_lookup_failure(api):
    client, native, service = api
    rows = [service.store.create("fingpt", f"研究 {index}") for index in range(20)]
    for index, row in enumerate(rows):
        row["created"] = True
        row["updated_at"] = index
    service.store.save()
    failed_parent = rows[-1]["id"]
    original = native.rpc
    active = 0
    completed = []

    async def failing_rpc(method, payload):
        nonlocal active
        if method == "session.list":
            return {"items": []}
        if method == "subagent.list":
            parent_id = payload["parentSessionId"]
            active += 1
            try:
                if parent_id == failed_parent:
                    await asyncio.sleep(0.01)
                    raise RuntimeFailure("child lookup failed", "child_lookup_failed")
                await asyncio.sleep(0.1)
                completed.append(parent_id)
                return {"entries": []}
            finally:
                active -= 1
        return await original(method, payload)

    native.rpc = failing_rpc
    response = client.get("/api/research/sessions")
    active_after_response = active
    completed_after_response = list(completed)
    time.sleep(0.4)

    assert response.status_code == 200
    summaries = response.json()["items"]
    assert len(summaries) == len(rows)
    assert next(row for row in summaries if row["id"] == failed_parent)["history_warning"]
    assert active_after_response == 0
    assert set(completed_after_response) == {row["id"] for row in rows} - {failed_parent}
    assert active == 0
    assert completed == completed_after_response


@pytest.mark.asyncio
async def test_model_configuration_serializes_with_session_creation(tmp_path):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    await service.create()
    entered, release = asyncio.Event(), asyncio.Event()
    original = native.rpc

    async def blocked_rpc(method, payload):
        if method == "llm.models" and not release.is_set():
            entered.set()
            await release.wait()
        return await original(method, payload)

    native.rpc = blocked_rpc
    configuring = asyncio.create_task(service.configure_model("deepseek-official", "new-model"))
    await asyncio.wait_for(entered.wait(), 1)
    creating = asyncio.create_task(service.create())
    await asyncio.sleep(0)
    assert len(service.store.data["sessions"]) == 1
    assert service.default_model["model"] != "new-model"
    release.set()
    await asyncio.gather(configuring, creating)
    assert len(service.store.data["sessions"]) == 2
    assert service.store.data["model"]["model"] == "new-model"


@pytest.mark.asyncio
async def test_model_save_checks_activity_without_requiring_historical_execution_mode(tmp_path):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    row = await service.create()
    row["created"] = True
    service.store.save()
    original = native.rpc

    async def historical_rpc(method, payload):
        if method == "subagent.list":
            if payload.get("activityOnly") is not True:
                raise RuntimeFailure("原生子会话状态未知", "protocol_error")
            return {"entries": [{"id": "child", "mode": "unknown", "activity": "inactive"}]}
        return await original(method, payload)

    native.rpc = historical_rpc
    result = await service.configure_model("deepseek-official", "new-model")
    assert result["configured"] is True
    assert service.store.data["model"]["model"] == "new-model"
    assert not any(method.startswith("credentials.") for method, _ in native.calls)


@pytest.mark.asyncio
async def test_model_save_does_not_reselect_existing_sessions(tmp_path):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    old = await service.create()
    native.calls.clear()
    result = await service.configure_model("deepseek-official", "new-model")
    assert result["configured"] is True
    assert not any(method == "session.selectModel" for method, _ in native.calls)
    assert service.store.session(old["id"])["model"] == "deepseek-flash"
    assert (await service.create())["model"] == "new-model"


@pytest.mark.asyncio
async def test_runtime_reachability_does_not_claim_model_application(tmp_path):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    service.connected = {"mux", "host"}
    await service.configure_model("deepseek-official", "new-model")
    assert (await service.runtime())["configuration_saved"] is True
    assert (await service.runtime())["runtime_applied"] is False
    await service.create()
    assert (await service.runtime())["runtime_applied"] is True


@pytest.mark.asyncio
async def test_model_save_refuses_busy_and_unknown_model_before_credentials(tmp_path):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    native.running.add("active-child")
    with pytest.raises(RuntimeFailure, match="运行"):
        await service.configure_model("deepseek-official", "new-model", "fixture-key")
    assert not any(method == "credentials.set" for method, _ in native.calls)
    native.running.clear()
    native.calls.clear()
    with pytest.raises(RuntimeFailure) as error:
        await service.configure_model("deepseek-official", "unknown", "fixture-key")
    assert error.value.code == "model_unavailable"
    assert not any(method == "credentials.set" for method, _ in native.calls)


@pytest.mark.asyncio
async def test_model_failed_credential_write_restores_saved_default(tmp_path):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    original = native.rpc

    async def rejected(method, payload):
        if method == "credentials.set":
            raise RuntimeFailure("rejected", "credential/rejected")
        return await original(method, payload)

    native.rpc = rejected
    with pytest.raises(RuntimeFailure):
        await service.configure_model("deepseek-official", "new-model", "fixture-key")
    assert service.default_model["model"] == "deepseek-flash"
    assert Store(tmp_path).data.get("model", {}).get("model", "deepseek-flash") == "deepseek-flash"
    assert Store(tmp_path).data.get("model_configuration_uncertain") is True


@pytest.mark.asyncio
async def test_read_only_credential_refusal_preserves_usable_configuration(tmp_path):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    original = native.rpc

    async def read_only(method, payload):
        if method == "credentials.describe":
            return {
                "credentials": {"RESEARCH_DSH_API_KEY": {"configured": True, "writable": False}}
            }
        return await original(method, payload)

    native.rpc = read_only
    with pytest.raises(RuntimeFailure) as error:
        await service.configure_model("deepseek-official", "new-model", "fixture-key")
    assert error.value.code == "model_credentials_read_only"
    assert not service.store.data.get("model_configuration_uncertain")
    assert service.default_model["model"] == "deepseek-flash"
    assert not any(method == "credentials.set" for method, _ in native.calls)


def test_model_unknown_id_and_clear_contract(api):
    client, native, _ = api
    response = client.put(
        "/api/research/runtime/model", json={"model": "unknown", "api_key": "fixture-key"}
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "model_unavailable"
    assert not any(method == "credentials.set" for method, _ in native.calls)
    response = client.put(
        "/api/research/runtime/model", json={"model": "deepseek-flash", "clear_api_key": True}
    )
    assert response.status_code == 200
    assert ("credentials.unset", {"ref": "RESEARCH_DSH_API_KEY"}) in native.calls
    response = client.put(
        "/api/research/runtime/model",
        json={"model": "deepseek-flash", "clear_api_key": True, "api_key": "fixture-key"},
    )
    assert response.status_code == 422


def test_model_masks_are_rejected_before_credential_write(api):
    client, native, _ = api
    for placeholder in ("********", "••••••••", "[REDACTED]"):
        response = client.put(
            "/api/research/runtime/model",
            json={"model": "deepseek-flash", "api_key": placeholder},
        )
        assert response.status_code == 422
        assert response.json()["error"]["code"] == "invalid_request"
        assert not any(method == "credentials.set" for method, _ in native.calls)


def test_empty_credential_blocks_regular_research_before_native_prompt(api):
    client, native, _ = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    original = native.rpc

    async def no_credential(method, payload):
        if method == "credentials.describe":
            return {
                "credentials": {"RESEARCH_DSH_API_KEY": {"configured": False, "writable": True}}
            }
        return await original(method, payload)

    native.rpc = no_credential
    response = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": "非业务测试", "formats": []},
        headers={"Idempotency-Key": "closeout-missing-key"},
    )
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "model_credentials_missing"
    assert not any(method == "session.prompt" for method, _ in native.calls)


@pytest.mark.asyncio
async def test_credential_value_selection_clear_and_cold_recovery_are_instance_local(tmp_path):
    class MemoryNative(NativeFixture):
        def __init__(self):
            super().__init__()
            self.value = None
            self.writes = 0
            self.lose_next_response = False

        async def rpc(self, method, payload):
            if method == "credentials.describe":
                return {
                    "credentials": {
                        "RESEARCH_DSH_API_KEY": {
                            "configured": self.value is not None,
                            "writable": True,
                        }
                    }
                }
            if method == "credentials.set":
                self.value = payload["value"]
                self.writes += 1
                if self.lose_next_response:
                    self.lose_next_response = False
                    raise RuntimeFailure("fixture response lost")
            if method == "credentials.unset":
                self.value = None
            return await super().rpc(method, payload)

    def settings_service(root, native):
        # This regression uses only the existing settings/admission state machine,
        # avoiding unrelated capability catalog construction and vendor access.
        service = object.__new__(ResearchService)
        service.store = Store(root)
        service.client = native
        service.owned = True
        service.expected_cwd = None
        service.lock = asyncio.Lock()
        service.model_test_lock = asyncio.Lock()
        service.running = {}
        service.default_model = service.store.data.get(
            "model", {"provider": "deepseek-official", "model": "deepseek-flash"}
        )
        return service

    native_a, native_b = MemoryNative(), MemoryNative()
    a = settings_service(tmp_path / "a", native_a)
    b = settings_service(tmp_path / "b", native_b)
    old_sid = a.store.create("fingpt", "fixture old session")["id"]
    a.store.session(old_sid)["created"] = True
    a.store.save()
    await a.configure_model("deepseek-official", "deepseek-flash", "synthetic-a")
    await b.configure_model("deepseek-official", "deepseek-flash", "synthetic-b")
    await a.configure_model("deepseek-official", "deepseek-flash")
    assert native_a.value == "synthetic-a" and native_a.writes == 1
    await a.configure_model("deepseek-official", "deepseek-flash", "synthetic-replacement")
    assert native_a.value == "synthetic-replacement"
    assert native_b.value == "synthetic-b"
    native_a.lose_next_response = True
    with pytest.raises(RuntimeFailure) as error:
        await a.configure_model("deepseek-official", "deepseek-flash", "synthetic-unknown")
    assert error.value.code == "model_configuration_uncertain"
    cold = settings_service(tmp_path / "a", native_a)
    with pytest.raises(RuntimeFailure):
        await cold.configure_model("deepseek-official", "deepseek-flash")
    await cold.configure_model("deepseek-official", "deepseek-flash", clear_api_key=True)
    assert native_a.value is None and native_b.value == "synthetic-b"
    cold = settings_service(tmp_path / "a", native_a)
    new_sid = cold.store.create("fingpt", "fixture new session")["id"]
    cold.store.session(new_sid)["created"] = True
    cold.store.save()
    for sid in (old_sid, new_sid):
        with pytest.raises(RuntimeFailure) as error:
            await cold.send(sid, "fixture", "new-submission")
        assert error.value.code == "model_credentials_missing"
    await cold.configure_model("deepseek-official", "deepseek-flash", "synthetic-restored")
    assert native_a.value == "synthetic-restored"
    assert not cold.store.data.get("model_configuration_uncertain")
    assert cold.store.data["model_credential_cleared"] is False
    assert not any(method == "session.prompt" for method, _ in native_a.calls)


@pytest.mark.asyncio
async def test_runtime_reports_actual_credential_source_without_file_assumption(tmp_path):
    native = NativeFixture()
    service = object.__new__(ResearchService)
    service.client = native
    service.store = Store(tmp_path)
    service.default_model = {"provider": "deepseek-official", "model": "deepseek-flash"}
    service.expected_cwd = None
    service.owned = True
    service.connected = {"mux", "host"}
    service.last_runtime_success_at = None
    original = native.rpc

    async def environment_source(method, payload):
        if method == "credentials.describe":
            return {
                "credentials": {
                    "RESEARCH_DSH_API_KEY": {"configured": True, "source": "env", "writable": False}
                }
            }
        return await original(method, payload)

    native.rpc = environment_source
    assert (await service.runtime())["credential_storage"] == "environment"


@pytest.mark.asyncio
async def test_model_backend_failure_preserves_runtime_health_and_unknown_credential(tmp_path):
    native = NativeFixture()
    service = object.__new__(ResearchService)
    service.client = native
    service.store = Store(tmp_path)
    service.default_model = {"provider": "deepseek-official", "model": "deepseek-flash"}
    service.expected_cwd = None
    service.owned = True
    service.connected = {"mux", "host"}
    service.last_runtime_success_at = None
    original = native.rpc

    async def unavailable(method, payload):
        if method == "credentials.describe":
            raise RuntimeFailure("凭据服务不可用", "credential/rejected")
        return await original(method, payload)

    native.rpc = unavailable
    status = await service.runtime()
    assert status["connected"] is True
    assert status["health_check_passed"] is True
    assert status["credential_configured"] is None
    assert status["credential_storage"] == "unknown"
    assert status["credential_code"] == "model_credential_backend_unavailable"


@pytest.mark.asyncio
async def test_model_ambiguous_write_blocks_new_requests(tmp_path):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    original = native.rpc

    async def disconnected(method, payload):
        if method == "credentials.set":
            raise RuntimeFailure("response lost")
        return await original(method, payload)

    native.rpc = disconnected
    with pytest.raises(RuntimeFailure) as error:
        await service.configure_model("deepseek-official", "new-model", "fixture-key")
    assert error.value.code == "model_configuration_uncertain"
    assert (await service.runtime())["runtime_applied"] is False
    with pytest.raises(RuntimeFailure) as error:
        await service.test_model()
    assert error.value.code == "model_configuration_uncertain"


@pytest.mark.asyncio
async def test_model_smoke_requires_native_final_text(tmp_path):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    service.connected = {"mux", "host"}

    async def history(_sid):
        return [
            {
                "event": {
                    "seq": 1,
                    "type": "assistant/message",
                    "data": {
                        "turn": 1,
                        "step": 1,
                        "message": {"content": [{"type": "text", "text": "模型生成测试完成"}]},
                    },
                }
            },
            {"event": {"seq": 2, "type": "turn/end", "data": {"reason": {"kind": "completed"}}}},
        ]

    native.history = history
    assert (await service.test_model())["status"] == "passed"
    assert service.store.data["model_test"]["status"] == "passed"

    async def empty_history(_sid):
        return [
            {"event": {"seq": 2, "type": "turn/end", "data": {"reason": {"kind": "completed"}}}}
        ]

    native.history = empty_history
    assert (await service.test_model())["status"] == "failed"


@pytest.mark.asyncio
async def test_model_cancelled_write_is_uncertain_after_cold_reload(tmp_path):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    entered = asyncio.Event()
    original = native.rpc

    async def suspended(method, payload):
        if method == "credentials.set":
            entered.set()
            await asyncio.Event().wait()
        return await original(method, payload)

    native.rpc = suspended
    task = asyncio.create_task(
        service.configure_model("deepseek-official", "new-model", "fixture-key")
    )
    await entered.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert Store(tmp_path).data.get("model_configuration_uncertain") is True
    assert Store(tmp_path).data.get("model", service.default_model)["model"] == "deepseek-flash"


@pytest.mark.asyncio
async def test_model_test_cannot_admit_during_configuration(tmp_path):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    entered, release = asyncio.Event(), asyncio.Event()
    original = native.rpc

    async def suspended(method, payload):
        if method == "llm.models":
            entered.set()
            await release.wait()
        return await original(method, payload)

    native.rpc = suspended
    task = asyncio.create_task(service.configure_model("deepseek-official", "new-model"))
    await entered.wait()
    try:
        with pytest.raises(RuntimeFailure) as error:
            await asyncio.wait_for(service.test_model(), 0.2)
        assert error.value.code == "model_test_busy"
    finally:
        release.set()
        await task


@pytest.mark.asyncio
async def test_model_smoke_rejects_partial_text_with_empty_final_message(tmp_path):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    service.connected = {"mux", "host"}

    async def history(_sid):
        return [
            {
                "event": {
                    "seq": 1,
                    "type": "assistant/chunk",
                    "data": {
                        "turn": 1,
                        "step": 1,
                        "chunk": {"type": "text-delta", "index": 0, "text": "partial"},
                    },
                }
            },
            {
                "event": {
                    "seq": 2,
                    "type": "assistant/message",
                    "data": {"turn": 1, "step": 2, "message": {"content": []}},
                }
            },
            {"event": {"seq": 3, "type": "turn/end", "data": {"reason": {"kind": "completed"}}}},
        ]

    native.history = history
    assert (await service.test_model())["status"] == "failed"


def test_native_question_reply_requires_ownership_and_complete_answers(api):
    client, native, service = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    other = client.post("/api/research/sessions", json={}).json()["id"]
    service.questions["question-rpc"] = {
        "sessionId": sid,
        "questions": [{"id": "period", "question": "研究期间？"}],
    }
    replies = []

    async def respond(rpc_id, value):
        replies.append((rpc_id, value))
        return {"accepted": True}

    native.respond = respond
    endpoint = f"/api/research/sessions/{sid}/questions/question-rpc"
    body = {"answers": [{"id": "period", "selected": [], "custom": "2025"}]}
    assert client.post(endpoint.replace(sid, other), json=body).status_code == 400
    assert (
        client.post(endpoint, json={"answers": [{"id": "wrong", "custom": "2025"}]}).status_code
        == 400
    )
    assert not replies
    assert client.post(endpoint, json=body).status_code == 200
    assert replies == [("question-rpc", {"sessionId": sid, "answer": body})]
    assert "question-rpc" not in service.questions
    assert client.post(endpoint, json=body).status_code == 400


def test_image_attachment_is_forwarded_as_native_image_not_just_a_path(api):
    import base64

    client, native, _ = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    image_bytes = b"\x89PNG\r\n\x1a\nfixture"
    uploaded = client.post(
        f"/api/research/sessions/{sid}/uploads",
        files=[("files", ("chart.png", image_bytes, "image/png"))],
    ).json()["items"][0]
    response = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": "解读图片", "attachment_ids": [uploaded["id"]]},
        headers={"Idempotency-Key": "image-request"},
    )
    assert response.status_code == 202
    prompt = next(payload for method, payload in native.calls if method == "session.prompt")
    assert prompt["content"][1]["type"] == "image"
    assert base64.b64decode(prompt["content"][1]["data"]) == image_bytes


def test_each_claw_turn_appends_the_visible_language_contract_last(api):
    client, native, _ = api
    sid = client.post("/api/research/sessions", json={"mode": "claw"}).json()["id"]

    response = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": "分析市场", "tool_ids": ["research_run_script"]},
        headers={"Idempotency-Key": "language-contract"},
    )

    assert response.status_code == 202
    prompt = next(payload for method, payload in native.calls if method == "session.prompt")
    text = prompt["content"][0]["text"]
    assert text.index("用户选择的研究工具意图") < text.index("使用 DSH 原生子 Agent")
    assert text.rstrip().endswith("不得直接以英文回答透传。")
    assert "所有可见过程说明、工具调用前后说明、提问、错误解释、总结和最终答复" in text


def test_upgraded_empty_instance_uses_catalog_default_without_rewriting_saved_model(tmp_path):
    empty = ResearchService(NativeFixture(), Store(tmp_path / "empty"))
    assert empty.default_model == {"provider": "deepseek-official", "model": "deepseek-flash"}
    old = Store(tmp_path / "old")
    old.data["model"] = {"provider": "deepseek-official", "model": "deepseek-v4-flash"}
    old.save()
    preserved = ResearchService(NativeFixture(), old)
    assert preserved.default_model["model"] == "deepseek-v4-flash"


def test_claw_project_api_preserves_workspace_and_requires_explicit_reference(api):
    client, native, service = api
    project = client.post("/api/research/claw/projects", json={"name": "投研项目"}).json()
    source = client.post(
        "/api/research/sessions", json={"mode": "claw", "project_id": project["id"]}
    ).json()
    target = client.post(
        "/api/research/sessions", json={"mode": "claw", "project_id": project["id"]}
    ).json()
    assert source["workspace_id"] == "research"
    assert source["project_id"] == project["id"]
    path = service.store.directory(source["id"]) / "outputs" / "evidence.md"
    path.write_text("项目证据", encoding="utf-8")
    detail = client.get(f"/api/research/claw/projects/{project['id']}").json()
    file = detail["files"][0]
    response = client.post(
        f"/api/research/sessions/{target['id']}/file-references",
        json={
            "source_session_id": source["id"],
            "file_id": file["id"],
            "expected_sha256": file["sha256"],
        },
    )
    assert response.status_code == 201
    assert client.get(response.json()["url"]).content.decode() == "项目证据"
    assert not [call for call in native.calls if call[0] == "session.prompt"]
    client.patch(f"/api/research/claw/projects/{project['id']}", json={"archived": True})
    blocked = client.post(
        "/api/research/sessions", json={"mode": "claw", "project_id": project["id"]}
    )
    assert blocked.status_code == 409
    assert len(client.get(f"/api/research/claw/projects/{project['id']}").json()["sessions"]) == 2


def test_mode_projects_and_navigation_api_persist_without_model_calls(api):
    client, native, service = api
    url = "/api/research/projects?mode=fingpt"
    project = client.post(url, json={"name": "独立项目"}).json()
    assert project["id"] not in {
        row["id"] for row in client.get("/api/research/claw/projects").json()["items"]
    }
    session = client.post(
        "/api/research/sessions", json={"mode": "fingpt", "project_id": project["id"]}
    ).json()
    assert session["mode"] == "fingpt"
    assert session["project_id"] == project["id"]
    detail = f"/api/research/projects/{project['id']}?mode=fingpt"
    assert client.get(detail).json()["sessions"][0]["id"] == session["id"]
    endpoint = "/api/research/navigation/fingpt"
    body = {
        "revision": 0,
        "pinned": [{"kind": "session", "id": session["id"]}],
        "project_order": [project["id"]],
    }
    saved = client.patch(endpoint, json=body)
    assert saved.status_code == 200
    assert saved.json()["revision"] == 1
    assert client.patch(endpoint, json=body).status_code == 409
    assert client.get(endpoint).json() == saved.json()
    assert Store(service.store.root).data["session_navigation"]["fingpt"]["revision"] == 1
    assert (
        client.put(
            f"/api/research/sessions/{session['id']}/project", json={"project_id": "default"}
        ).status_code
        == 200
    )
    assert client.patch(detail, json={"archived": True}).status_code == 200
    assert (
        client.post(
            "/api/research/sessions", json={"mode": "fingpt", "project_id": project["id"]}
        ).status_code
        == 409
    )
    assert client.get("/api/research/navigation/claw").json()["pinned"] == []
    assert client.get("/api/research/navigation/unknown").status_code == 422
    assert client.get("/api/research/projects?mode=unknown").status_code == 422
    assert client.patch(endpoint, json={**body, "revision": True}).status_code == 422
    assert client.patch(endpoint, json={**body, "extra": True}).status_code == 422
    assert client.patch(endpoint, json={"revision": 1, "pinned": []}).status_code == 422
    assert not [call for call in native.calls if call[0] == "session.prompt"]


def test_native_automation_proposal_is_authenticated_and_user_confirmation_is_disabled(api):
    client, _, service = api
    sid = client.post("/api/research/sessions", json={"mode": "claw"}).json()["id"]
    body = {
        "name": "每日公司研究",
        "target_kind": "skill",
        "target_id": "company-research",
        "target_version": 1,
        "input_template": "研究公司",
        "schedule": {"kind": "daily", "timezone": "Asia/Shanghai", "hour": 9, "minute": 0},
    }
    assert (
        client.post(
            "/api/research/internal/data/automation-draft", json={"session_id": sid, "body": body}
        ).status_code
        == 403
    )
    response = client.post(
        "/api/research/internal/data/automation-draft",
        json={"session_id": sid, "body": body},
        headers={"X-Research-Data-Key": service.datahub.control["token"]},
    )
    assert response.status_code == 201
    draft = response.json()
    assert client.get("/api/research/automations").json()["items"] == []
    endpoint = f"/api/research/sessions/{sid}/automation-drafts/{draft['id']}/confirm"
    first = client.post(endpoint, json=draft["body"])
    second = client.post(endpoint, json=draft["body"])
    assert first.status_code == second.status_code == 201
    assert first.json()["id"] == second.json()["id"]
    assert first.json()["enabled"] is False
    assert len(client.get("/api/research/automations").json()["items"]) == 1


@pytest.mark.asyncio
async def test_runtime_reports_docker_encrypted_storage_without_returning_key(tmp_path):
    native = NativeFixture()
    original = native.rpc

    async def encrypted(method, payload):
        if method == "credentials.describe":
            return {
                "credentials": {
                    "RESEARCH_DSH_API_KEY": {
                        "configured": True,
                        "source": "docker-encrypted-file",
                        "writable": True,
                        "value": "synthetic-must-not-be-returned",
                    }
                }
            }
        return await original(method, payload)

    native.rpc = encrypted
    service = ResearchService(native, Store(tmp_path))
    service.connected = {"mux", "host"}
    result = await service.runtime()
    assert result["credential_storage"] == "docker_encrypted_file"
    assert result["credential_configured"] is True
    assert result["credential_code"] is None
    assert "synthetic-must-not-be-returned" not in str(result)


def test_fingpt_terminal_uses_dsh_with_all_datahub_tools(api, monkeypatch):
    from app.research_web.datahub.task_contracts import TASKS

    client, native, service = api
    monkeypatch.setenv("RWB_ALPHADESK_QA", "1")
    payload = {
        "mode": "fingpt",
        "source_scope": ["datahub", "uploads"],
        "fingpt_terminal": True,
        "research_mode": "quick",
    }
    for patch in (
        {"mode": "claw", "research_mode": None},
        {"source_scope": ["web", "datahub"]},
        {"source_scope": ["uploads"]},
    ):
        assert client.post("/api/research/sessions", json={**payload, **patch}).status_code == 422
    result = client.post("/api/research/sessions", json=payload)
    assert result.status_code == 201, result.text
    row = result.json()
    sid = row["id"]
    assert row["execution_engine"] == "dsh" and row["fingpt_terminal"] is True
    assert Store(service.store.root).session(sid)["fingpt_terminal"] is True
    assert client.get(f"/api/research/sessions/{sid}").json()["fingpt_terminal"] is True
    admission = service.native_admission(sid, tool_name="agent_step")
    assert admission["admitted"]
    allowed = set(admission["visible_tools"])
    assert set(TASKS) <= allowed
    assert {"skill", "subagent", "research_read_knowledge", "query_external_dataset"} <= allowed
    for excluded in ("web_search", "web_fetch", "tabbit_browser", "mcp__unregistered", "specialist_run"):
        assert excluded not in allowed
        assert not service.native_admission(sid, tool_name=excluded)["admitted"]
    response = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": "核对上市公告", "tool_ids": ["search_announcements"]},
        headers={"Idempotency-Key": "fingpt-terminal-turn"},
    )
    assert response.status_code == 202, response.text
    prompts = [msg["content"][0]["text"] for method, msg in native.calls if method == "session.prompt"]
    assert len(prompts) == 1
    assert "FinGPT 搜索终端" in prompts[0] and "search_announcements" in prompts[0]


def test_fingpt_locked_sources_deny_online_search_and_dataset_reuse(api, monkeypatch):
    client, _, service = api
    created = client.post(
        "/api/research/sessions", json={"mode": "fingpt", "source_scope": ["uploads"]}
    )
    assert created.status_code == 201
    sid = created.json()["id"]
    monkeypatch.setattr(service.datahub, "catalog", lambda: {"sources": []})
    monkeypatch.setattr(service.datahub.snapshots, "ids", lambda _: ["a" * 36])
    monkeypatch.setattr(
        service.datahub,
        "detail",
        lambda *_: pytest.fail("excluded datasets must not be inspected or admitted"),
    )
    assert service.native_admission(sid, tool_name="datahub_search_web")["admitted"] is False
    assert service.native_admission(sid, tool_name="web_search")["admitted"] is False
    assert service.native_admission(sid, tool_name="get_stock_kline")["admitted"] is False
    assert service.native_admission(sid, tool_name="research_run_script")["read_paths"] == []
    response = client.post(
        f"/api/research/sessions/{sid}/uploads",
        files={"files": ("a.md", b"allowed", "text/markdown")},
    )
    assert response.status_code == 200
    other = client.post(
        "/api/research/sessions", json={"mode": "fingpt", "source_scope": ["datahub"]}
    ).json()["id"]
    assert service.native_admission(other, tool_name="datahub_search_web")["admitted"] is False
    assert service.native_admission(other, tool_name="web_search")["admitted"] is False
    response = client.post(
        f"/api/research/sessions/{other}/uploads",
        files={"files": ("a.md", b"denied", "text/markdown")},
    )
    assert response.status_code == 409


def test_deep_options_survive_reload_and_require_verified_tool_model(api, monkeypatch):
    client, native, service = api
    created = client.post(
        "/api/research/sessions",
        json={"mode": "fingpt", "research_depth": "deep", "source_scope": ["uploads"]},
    )
    assert created.status_code == 201
    sid = created.json()["id"]
    restored = Store(service.store.root).session(sid)
    assert restored["research_depth"] == "deep"
    assert restored["source_scope"] == ["uploads"]
    monkeypatch.setattr(service, "_model_tools_verified", lambda *_: False)
    response = client.post(
        f"/api/research/sessions/{sid}/messages",
        json={"text": "研究风险"},
        headers={"Idempotency-Key": "deep-reject"},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "deep_research_tools_unverified"
    assert not any(call[0] == "session.prompt" for call in native.calls)


@pytest.mark.asyncio
async def test_claw_history_failure_isolated_and_unknown_child_never_read(tmp_path):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    service.connected = {"mux", "host"}
    parent = await service.create("claw", "可读父对话")
    other = await service.create("claw", "目录异常")
    original = native.rpc

    async def catalog(method, payload):
        if method == "subagent.list":
            assert payload.get("activityOnly") is True
            if payload["parentSessionId"] == other["id"]:
                raise RuntimeFailure("目录异常", "protocol_error")
            return {
                "entries": [
                    {"id": "old-child", "kind": "child", "mode": "unknown", "activity": "inactive"}
                ]
            }
        if method == "subagent.history":
            raise AssertionError("未知模式不得读取子会话")
        return await original(method, payload)

    native.rpc = catalog
    summaries = await service.list_sessions()
    assert len(summaries) == 2
    assert next(row for row in summaries if row["id"] == other["id"])["history_warning"]
    detail = await service.detail(parent["id"])
    assert detail["subagents"][0]["status"] == "unavailable"
    assert detail["subagents"][0]["mode"] == "unknown"


@pytest.mark.asyncio
async def test_research_task_selects_model_without_changing_global_application(tmp_path):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    await service.create("claw")
    application = dict(service.store.data["model_application"])
    result = await service.create_automation_research_session(
        "每日收盘点评",
        {
            "schema_version": 1,
            "description": "核对缺失并交付",
            "model_provider": "deepseek-official",
            "model_id": "new-model",
            "output_requirements": "真实 Markdown 文件",
            "approved_data_sources": ["uploads"],
            "approved_tools": ["research_run_script"],
        },
    )
    assert result["model"] == "new-model"
    assert service.default_model["model"] == "deepseek-flash"
    assert service.store.data["model_application"] == application
    scope = service.native_admission(result["id"], tool_name="rwb_run_automation")
    assert scope["visible_tools"] == ["todo_write", "research_run_script"]
    assert not scope["admitted"]
    assert {"code": "automation_tool_not_approved"} in scope["missing"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text", ["增加", "不要先跑一次", "解释一下试跑功能", "我不需要试跑", "先跑一次另一个任务"]
)
async def test_trial_rejects_ambiguous_negated_and_wrong_task_requests(seeded_store, text):
    from app.research_web.store import StoreError

    native = NativeFixture()
    service = ResearchService(native, seeded_store)
    session = await service.create("claw")
    sid = session["id"]
    service.store.session(sid)["automation_trial_context"] = {"automation_id": "task-a"}
    service.automations.get = lambda _id: {"id": "task-a", "name": "每日收盘点评"}

    async def history(_sid):
        return [
            {
                "event": {
                    "seq": 1,
                    "type": "user/message",
                    "time": 1,
                    "data": {"content": [{"type": "text", "text": text}]},
                }
            }
        ]

    native.history = history
    with pytest.raises(StoreError, match="明确"):
        await service.run_automation_from_chat(sid, "task-a")
    assert not service.store.data.get("automation_trial_requests")


@pytest.mark.asyncio
async def test_trial_replay_single_run_and_wrong_task_cannot_reuse_request(tmp_path):
    from app.research_web.store import StoreError

    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    sid = (await service.create("claw"))["id"]
    service.store.session(sid)["automation_trial_context"] = {"automation_id": "task-a"}
    service.automations.get = lambda aid: {"id": aid, "name": "每日收盘点评"}
    runs = {}

    async def run(aid, **kwargs):
        assert kwargs["trigger"] == "manual"
        runs["run-a"] = {"id": "run-a", "automation_id": aid}
        return runs["run-a"]

    service.automations.run = run
    service.automations._run_row = lambda rid: runs[rid]
    service.automations._public = lambda row: dict(row)

    async def history(_sid):
        return [
            {
                "event": {
                    "seq": 2,
                    "type": "user/message",
                    "time": 1,
                    "data": {"content": [{"type": "text", "text": "先跑一次"}]},
                }
            }
        ]

    native.history = history
    first = await service.run_automation_from_chat(sid, "task-a")
    assert first["source_session_id"] == sid
    assert (await service.run_automation_from_chat(sid, "task-a"))["id"] == first["id"]
    assert len(runs) == 1
    with pytest.raises(StoreError):
        await service.run_automation_from_chat(sid, "task-b")


def test_confirmation_union_schema_and_malformed_json_fail_closed(api):
    from app.research_web.automation.models import AutomationCreate, AutomationUpdate

    client, _native, service = api
    sid = client.post("/api/research/sessions", json={"mode": "claw"}).json()["id"]
    body = AutomationCreate(
        name="研究",
        target_kind="skill",
        target_id="company-research",
        target_version=1,
        input_template="研究目标",
        schedule={"kind": "daily", "timezone": "Asia/Shanghai", "hour": 9, "minute": 0},
    )
    create = service.automation_drafts.prepare(sid, body)
    saved = service.automations.create(body)
    update = service.automation_drafts.prepare_update(
        sid, saved["id"], AutomationUpdate(expected_version=1, name="更新")
    )
    for draft in (create, update):
        endpoint = f"/api/research/sessions/{sid}/automation-drafts/{draft['id']}/confirm"
        assert (
            client.post(
                endpoint, content="{", headers={"Content-Type": "application/json"}
            ).status_code
            == 422
        )
        assert client.post(endpoint, json={"unexpected": True}).status_code == 422
        assert service.automation_drafts._get(sid, draft["id"])["status"] == "proposed"
    schema = client.get("/openapi.json").json()["paths"][
        "/api/research/sessions/{sid}/automation-drafts/{draft_id}/confirm"
    ]["post"]["requestBody"]["content"]["application/json"]["schema"]
    assert {item["$ref"].rsplit("/", 1)[-1] for item in schema["anyOf"]} == {
        "AutomationCreate",
        "AutomationUpdate",
    }


@pytest.mark.asyncio
async def test_source_conversation_survives_soft_deleted_trial_execution(tmp_path):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    source = (await service.create("claw"))["id"]
    execution = (await service.create("claw"))["id"]
    service.store.data["automation_runs"]["run-retained"] = {
        "id": "run-retained",
        "source_session_id": source,
        "session_id": execution,
        "research_status": "completed",
        "summary": "已保存摘要",
    }
    service.store.soft_delete(execution)
    result = await service.detail(source)
    assert result["id"] == source
    assert result["automation_runs"][0]["summary"] == "已保存摘要"
    assert result["automation_runs"][0]["result_error"] == "session_deleted"


def test_question_failed_reply_keeps_pending_then_success_clears_and_rejects_replay(api):
    client, native, service = api
    sid = client.post("/api/research/sessions", json={"mode": "claw"}).json()["id"]
    request = {"sessionId": sid, "questions": [{"id": "time", "question": "时间？"}]}
    service.questions["question-retry"] = request
    replies = []

    async def respond(qid, value):
        replies.append((qid, value))
        if len(replies) == 1:
            raise RuntimeFailure("暂时不可用", "reply_unavailable")
        return {"accepted": True}

    native.respond = respond
    endpoint = f"/api/research/sessions/{sid}/questions/question-retry"
    body = {"answers": [{"id": "time", "custom": "15:30", "selected": []}]}
    assert client.post(endpoint, json=body).status_code == 503
    assert service.questions["question-retry"] is request
    assert client.post(endpoint, json=body).status_code == 200
    assert "question-retry" not in service.questions
    assert client.post(endpoint, json=body).status_code == 400
    assert len(replies) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "prior,context,allowed",
    [
        ("是否先跑一次？", "task-a", True),
        ("是否先跑一次？", "task-b", False),
        ("解释试跑功能需要注意什么？", "task-a", False),
        ("你要了解为什么不需要试跑吗？", "task-a", False),
        ("是否试跑另一项任务？", "task-a", False),
    ],
)
async def test_contextual_trial_answer_requires_pending_matching_question(
    seeded_store, prior, context, allowed
):
    from app.research_web.store import StoreError

    native = NativeFixture()
    service = ResearchService(native, seeded_store)
    sid = (await service.create("claw"))["id"]
    service.store.session(sid)["automation_trial_context"] = {"automation_id": context}
    service.automations.get = lambda aid: {"id": aid, "name": "每日收盘点评"}

    async def history(_sid):
        return [
            {
                "event": {
                    "seq": 1,
                    "type": "assistant/message",
                    "time": 1,
                    "data": {
                        "turn": 1,
                        "step": 1,
                        "message": {"content": [{"type": "text", "text": prior}]},
                    },
                }
            },
            {
                "event": {
                    "seq": 2,
                    "type": "user/message",
                    "time": 2,
                    "data": {"content": [{"type": "text", "text": "需要"}]},
                }
            },
        ]

    native.history = history
    runs = {}

    async def run(aid, **kwargs):
        runs["run-context"] = {"id": "run-context", "automation_id": aid}
        return runs["run-context"]

    service.automations.run = run
    service.automations._run_row = lambda rid: runs[rid]
    if allowed:
        assert (await service.run_automation_from_chat(sid, "task-a"))["source_session_id"] == sid
    else:
        with pytest.raises(StoreError):
            await service.run_automation_from_chat(sid, "task-a")
        assert not runs


@pytest.mark.asyncio
async def test_needs_cannot_answer_trial_question_after_intervening_user_cancel(tmp_path):
    from app.research_web.store import StoreError

    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    sid = (await service.create("claw"))["id"]
    service.store.session(sid)["automation_trial_context"] = {"automation_id": "task-a"}
    service.automations.get = lambda aid: {"id": aid, "name": "每日收盘点评"}

    async def history(_sid):
        return [
            {
                "event": {
                    "seq": 1,
                    "type": "assistant/message",
                    "time": 1,
                    "data": {
                        "turn": 1,
                        "step": 1,
                        "message": {"content": [{"type": "text", "text": "是否先跑一次？"}]},
                    },
                }
            },
            {
                "event": {
                    "seq": 2,
                    "type": "user/message",
                    "time": 2,
                    "data": {"content": [{"type": "text", "text": "取消试跑，先讨论模型"}]},
                }
            },
            {
                "event": {
                    "seq": 3,
                    "type": "user/message",
                    "time": 3,
                    "data": {"content": [{"type": "text", "text": "需要"}]},
                }
            },
        ]

    native.history = history

    async def run(*_args, **_kwargs):
        pytest.fail("stale question must not authorize a run")

    service.automations.run = run
    with pytest.raises(StoreError):
        await service.run_automation_from_chat(sid, "task-a")


@pytest.mark.asyncio
async def test_history_tolerance_never_authorizes_unverified_child_execution(tmp_path):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    service.connected = {"mux", "host"}
    sid = (await service.create("claw"))["id"]
    original = native.rpc

    async def broken(method, payload):
        if method == "subagent.list":
            raise RuntimeFailure("目录无法验证", "protocol_error")
        return await original(method, payload)

    native.rpc = broken
    detail = await service.detail(sid)
    assert detail["history_warning"] and detail["execution_restricted"] is True
    with pytest.raises(RuntimeFailure):
        await service.send(sid, "继续研究", "unsafe", formats=[])
    assert not any(method == "session.prompt" for method, _ in native.calls)


@pytest.mark.asyncio
async def test_needs_answers_task_bound_explicit_trial_invitation(tmp_path):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    sid = (await service.create("claw"))["id"]
    service.store.session(sid)["automation_trial_context"] = {"automation_id": "task-a"}
    service.automations.get = lambda aid: {"id": aid, "name": "每日收盘点评"}
    runs = {}

    async def run(aid, **_):
        runs["r"] = {"id": "r", "automation_id": aid}
        return runs["r"]

    service.automations.run = run
    service.automations._run_row = lambda rid: runs[rid]
    service.automations._public = lambda row: dict(row)

    async def history(_):
        return [
            {
                "event": {
                    "seq": 1,
                    "type": "assistant/message",
                    "time": 1,
                    "data": {
                        "turn": 1,
                        "step": 1,
                        "message": {
                            "content": [
                                {
                                    "type": "text",
                                    "text": "同一任务 task-a 的更新草稿。\n\n若你想改完立刻验证新要求是否被正确执行，明确说一声，我再复用真实任务 ID 发起手动试跑。",
                                }
                            ]
                        },
                    },
                }
            },
            {
                "event": {
                    "seq": 2,
                    "type": "user/message",
                    "time": 2,
                    "data": {"content": [{"type": "text", "text": "需要"}]},
                }
            },
        ]

    native.history = history
    assert (await service.run_automation_from_chat(sid, "task-a"))["id"] == "r"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "choice,accepted",
    [
        ("照旧再跑一次 v2（Recommended）", True),
        ("需要", True),
        ("暂停手动重跑，等计划执行", False),
        ("先把 v2 要求改简，再跑", False),
        ("不试跑", False),
        ("只解释试跑机制", False),
        ("先讨论试跑，不执行", False),
        ("需要修改后再试跑", False),
        ("照旧再跑一次 v3（Recommended）", False),
    ],
)
@pytest.mark.parametrize(
    "question,bound",
    [
        ("是否试跑「每日收盘点评」（任务 task-a，定义 v2）？", True),
        ("是否试跑「每日收盘点评」（任务 task-b，定义 v2）？", False),
        ("是否试跑「每日收盘点评」（任务 task-a，定义 v3）？", False),
        ("每日收盘点评（新版） v2试跑失败，接下来怎么做？", False),
        ("每日收盘点评保持停用；现在仅试跑周报 v2，是否继续？", False),
        ("是否运行一次 task-b（另一个任务）？", False),
        ("每日收盘点评 v3试跑失败，接下来怎么做？", False),
        ("每日收盘点评V3试跑失败，接下来怎么做？", False),
        ("v2试跑失败，接下来怎么做？", False),
    ],
)
async def test_native_question_answer_supersedes_earlier_trial_request(
    seeded_store, choice, accepted, question, bound
):
    from app.research_web.store import StoreError

    native = NativeFixture()
    service = ResearchService(native, seeded_store)
    sid = (await service.create("claw"))["id"]
    service.store.session(sid)["automation_trial_context"] = {
        "automation_id": "task-a",
        "definition_version": 2,
    }
    service.questions["q"] = {
        "sessionId": sid,
        "questions": [{"id": "next", "question": question, "options": []}],
    }

    async def history(_):
        return [
            {
                "event": {
                    "seq": 3,
                    "type": "user/message",
                    "time": 1,
                    "data": {"content": [{"type": "text", "text": "再跑一次"}]},
                }
            }
        ]

    native.history = history

    async def respond(*_):
        return {"accepted": True}

    native.respond = respond
    service.automations.get = lambda aid: {
        "id": aid,
        "name": "每日收盘点评",
        "definition_version": 2,
    }
    await service.answer(sid, "q", [{"id": "next", "selected": [choice], "custom": ""}])
    runs = {}

    async def run(aid, **_):
        runs["r"] = {"id": "r", "automation_id": aid}
        return runs["r"]

    service.automations.run = run
    service.automations._run_row = lambda rid: runs[rid]
    service.automations._public = lambda row: dict(row)
    if accepted and bound:
        assert (await service.run_automation_from_chat(sid, "task-a"))["id"] == "r"
        assert (await service.run_automation_from_chat(sid, "task-a"))["id"] == "r"
        assert len(runs) == 1
    else:
        with pytest.raises(StoreError):
            await service.run_automation_from_chat(sid, "task-a")
        assert not runs


@pytest.mark.parametrize("running", [False, True])
def test_history_read_keeps_unknown_child_mode_without_guessing_execution(api, running):
    client, native, _ = api
    sid = client.post("/api/research/sessions", json={"mode": "fingpt"}).json()["id"]
    original = native.rpc

    async def historical(method, payload):
        if method == "subagent.list":
            if payload.get("activityOnly") is not True:
                raise RuntimeFailure("原生子会话状态未知", "protocol_error")
            return {
                "entries": [
                    {
                        "id": "historical-child",
                        "kind": "child",
                        "mode": "unknown",
                        "activity": "running" if running else "inactive",
                    }
                ]
            }
        if method == "subagent.history":
            pytest.fail("unknown mode must never be guessed to open child history")
        return await original(method, payload)

    native.rpc = historical
    listing = client.get("/api/research/sessions")
    assert listing.status_code == 200, listing.text
    row = next(row for row in listing.json()["items"] if row["id"] == sid)
    assert (row["status"] == "running") is running
    detail = client.get(f"/api/research/sessions/{sid}")
    assert detail.status_code == 200, detail.text
    assert detail.json()["can_cancel"] is running
    child = detail.json()["subagents"][0]
    assert child["status"] == ("running" if running else "unavailable")
    assert "模式未知" in child["error"]


@pytest.mark.asyncio
async def test_legacy_automation_detail_keeps_existing_context_contract(tmp_path):
    service = ResearchService(NativeFixture(), Store(tmp_path))
    legacy = await service.create("claw", purpose="automation")
    detail = await service.detail(legacy["id"])
    assert "execution_context" not in detail


@pytest.mark.asyncio
async def test_service_error_override_is_redacted_in_public_detail(tmp_path):
    service = ResearchService(NativeFixture(), Store(tmp_path))
    session = await service.create("claw")
    service.errors[session["id"]] = (
        'Authorization: Basic c3VwZXJzZWNyZXQ=\nCookie: session=supersecret; csrf=othersecret\npassword="two word secret" credentials=supersecret'
    )
    detail = await service.detail(session["id"])
    for secret in ("c3VwZXJzZWNyZXQ=", "supersecret", "othersecret", "two word secret"):
        assert secret not in detail["error"]


def test_named_human_trial_prompt_directs_run_without_repeated_confirmation(api):
    client, native, _service = api
    session = client.post("/api/research/sessions", json={"mode": "claw"}).json()
    text = "先跑一次每日收盘点评·全页面验收"
    response = client.post(
        f"/api/research/sessions/{session['id']}/messages",
        headers={"Idempotency-Key": "named-human-trial"},
        json={"text": text},
    )
    assert response.status_code == 202, response.text
    prompt = next(
        payload for method, payload in reversed(native.calls) if method == "session.prompt"
    )["content"][0]["text"]
    assert text in prompt
    assert "目标唯一且任务已保存时直接调用 rwb_run_automation" in prompt
    assert "不重复要求确认" in prompt
    assert "仅在目标任务不明确或主动询问用户是否要试跑时" in prompt
    assert "是否试跑「任务名称」（任务 完整任务ID，定义 v当前版本）？" in prompt
    assert "含混回复必须调用 ask_user_question 提供可选项" in prompt
    assert "不能仅在正文列选项或要求用户复制格式" in prompt
    assert "不能只把规范问题写在聊天正文" in prompt
    assert "不得先问是否允许提问或是否要我提出问题" in prompt
    assert "需要澄清或邀请试跑就直接调用 ask_user_question" in prompt


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["claw", "fingpt"])
async def test_pending_native_question_overrides_running_summary_without_opening_session(
    tmp_path, mode
):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path))
    first = await service.create(mode, "等待回答")
    other = await service.create(mode, "正在执行")
    native.running.update([first["id"], other["id"]])
    service.questions["native-question"] = {
        "sessionId": "native-child",
        "ownerSessionId": first["id"],
        "questions": [{"id": "parameter", "question": "研究参数？", "options": []}],
    }
    rows = {row["id"]: row for row in await service.list_sessions()}
    assert rows[first["id"]]["status"] == "waiting_input"
    assert rows[other["id"]]["status"] == "running"
    service.connected = {"host", "mux"}
    detail = await service.detail(first["id"])
    assert detail["status"] == "waiting_input"
    assert detail["questions"][0]["items"][0]["id"] == "parameter"
    assert detail["can_cancel"] is True
    service.questions.clear()
    rows = {row["id"]: row for row in await service.list_sessions()}
    assert rows[first["id"]]["status"] == "running"


def test_bot_native_session_rejects_public_followup(api):
    client, _native, service = api
    sid = client.post("/api/research/sessions", json={"mode": "claw"}).json()["id"]
    row = service.store.session(sid)
    row.update(purpose="automation", automation_research_scope={"bot": {}})
    response = client.post(
        f"/api/research/sessions/{sid}/messages",
        headers={"Idempotency-Key": "bot-followup"},
        json={"text": "尝试添加第二条任务"},
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "bot_followup_denied"
    assert f"{sid}:bot-followup" not in service.store.data["receipts"]


def test_bot_mutations_require_explicit_action_and_owned_runtime(api):
    client, _native, service = api
    path = "/api/research/research-bots"
    body = {
        "name": "研究机器人",
        "objective": "核对证据",
        "model_provider": "deepseek-official",
        "model_id": "deepseek-flash",
    }
    assert client.post(path, json=body).json()["error"]["code"] == "explicit_user_action_required"
    service.owned = False
    rejected = client.post(path, json=body, headers={"X-Research-User-Action": "?1"})
    assert rejected.json()["error"]["code"] == "read_only_runtime"
    assert service.automations.list(research_bot=True)["items"] == []


def test_data_only_and_mcp_contexts_are_hidden_without_hiding_financial_tasks(api):
    client, _, service = api
    claw = service.store.create("claw", "Claw business task")
    financial = service.store.create("fingpt", "Scoped financial research")
    financial["execution_engine"] = "alphadesk"
    retained = service.store.create("fingpt", "Retained data")
    retained["data_only"] = True
    mcp = service.store.create("fingpt", "MCP data context")
    mcp["mcp_data_grant_id"] = "test-grant"
    service.store.save()
    response = client.get("/api/research/sessions")
    assert response.status_code == 200
    assert {row["id"] for row in response.json()["items"]} == {claw["id"], financial["id"]}


def test_fingpt_desk_bff_uses_real_worker_and_datahub_library(api, monkeypatch):
    """Keep the mounted app, Node worker, DataHub and snapshots real. Supply test model frames."""
    import json

    from app.research_web import qa_model

    client, native, service = api
    seen = []
    monkeypatch.delenv("RWB_ALPHADESK_QA", raising=False)

    async def connection(_service, _row):
        return "offline", "test", None, "test"

    async def stream(_client, _connection, params, emit):
        seen.append(params)
        system = params["messages"][0]["content"]
        if "调度官" in system:
            return {
                "content": json.dumps({
                    "title":"离线样例",
                    "sub_questions":[{"question":f"问题{i}", "tools":[]} for i in range(3)]
                }),
                "toolCalls":[],
            }
        if "复核员" in system:
            return {"content":'{"sufficient":true,"gaps":[]}',"toolCalls":[]}
        if "一个子问题" in system:
            if params.get("phase")=="note" and "当前子问题：问题1" in str(params["messages"]):
                import httpx
                raise httpx.ReadTimeout("offline phase test")
            return {"content":"这是核对后的测试笔记。","toolCalls":[]}
        if "制定写作计划" in system:
            return {"content":'{"sections":[{"title":"核心观点"}]}',"toolCalls":[]}
        if "快速问答" in system:
            assert "annualizedVolatility" in str(params["messages"])
            assert not params.get("tools")
        text="# 本轮结论\n\n## 一、核心观点\n\n可读的正文。"
        await emit(text)
        return {"content":text,"toolCalls":[]}

    monkeypatch.setattr(qa_model,"connection",connection)
    monkeypatch.setattr(qa_model,"stream_model",stream)
    created = client.post("/api/research/sessions",json={
        "mode":"fingpt","source_scope":["datahub","uploads"],"fingpt_terminal":True,
        "fingpt_engine":"alphadesk","title":"测试研究",
    })
    assert created.status_code==201,created.text
    sid=created.json()["id"]
    assert created.json()["execution_engine"]=="alphadesk"
    path=f"/api/research/sessions/{sid}"
    for i, mode in enumerate(("quick","deep","agent")):
        payload={"text":f"离线分析第{i+1}轮","research_mode":mode}
        if i==0:
            payload["desk_skill"]={"id":"portfolio-check","arguments":{"returns":[0.1,-0.02,0.01],"periods":252}}
        headers={"Idempotency-Key":f"desk-smoke-{mode}"}
        response=client.post(path+"/messages",json=payload,headers=headers)
        assert response.status_code==202,response.text
        for _ in range(120):
            detail=client.get(path).json()
            if detail.get("status")!="running":
                break
            time.sleep(.05)
        assert detail["status"]=="completed",str(detail.get("qa_events",[])[-2:])[:300]
        assert detail["messages"][-1]["text"].endswith("可读的正文。")
        assert len(detail["messages"])==2*(i+1)
        assert detail["delivery"]["status"]=="not_required"
        if i==0:
            assert any(e["data"].get("id")=="calculation" for e in detail["qa_events"])
            assert "annualizedVolatility" in str(seen[-1])
        if i==1:
            assert any(e["data"].get("id")=="report_writing_plan" for e in detail["qa_events"])
        if i==2:
            assert [e["data"].get("id") for e in detail["qa_events"]].count("work_note")==3
            assert [e["data"].get("id") for e in detail["qa_events"]].count("phase_gap")==2
            assert "未形成完整笔记" in str(seen[-1])
            artifact_names = {
                e["data"]["content"]["name"]
                for e in detail["qa_events"] if e["data"].get("id")=="file_op"
            }
            assert {"研究笔记-1.md","研究笔记-2.md","研究笔记-3.md","最终报告.md","todo-3.md"}<=artifact_names
            archive = service.store.directory(sid) / ".control"
            files = list(archive.glob("FinGPT-*/最终报告.md"))
            assert len(files)==1 and files[0].read_text().endswith("可读的正文。")
            assert (files[0].parent/"todo-3.md").read_text().count("[x]")==3
            assert not any(item["name"] in artifact_names for item in detail["files"])
        count=len(seen)
        assert client.post(path+"/messages",json=payload,headers=headers).status_code==202
        assert len(seen)==count
    assert not any(m=="session.prompt" for m,_ in native.calls)
    service.qa.cache.clear()
    assert len(client.get(path).json()["messages"])==6
    assert client.delete(path).status_code==200
    assert client.get(path).status_code==410
    assert client.post(path+"/restore",json={}).status_code==200
    assert client.get(path).json()["execution_engine"]=="alphadesk"


def test_fingpt_private_preview_keeps_supplement_local(tmp_path, monkeypatch):
    from app.research_web.datahub.external_sources import local_research_allowed

    preview = "https://research.tail123abc.ts.net"
    monkeypatch.setenv("RESEARCH_WEB_PRIVATE_ORIGIN", preview)
    monkeypatch.setenv("RWB_DEV_PREVIEW", "1")
    monkeypatch.setenv("RWB_DEV_PREVIEW_PRIVATE_ORIGIN", preview + ":18088")
    assert not local_research_allowed()
    service = ResearchService(NativeFixture(), Store(tmp_path), auto_probe_on_start=False)

    def allowed(client, origin, **headers):
        result = client.get(origin + "/api/research/data/catalog", headers=headers)
        assert result.status_code == 200
        source = next(row for row in result.json()["sources"] if row["id"] == "ext_alphadesk")
        return source["readiness"]["allowed"]

    with TestClient(create_app(service), client=("127.0.0.1", 50001)) as client:
        local = "http://127.0.0.1"
        assert not allowed(client, preview)
        assert allowed(client, local)
        assert not allowed(client, local, **{"X-Forwarded-Proto": "https"})
        assert not allowed(client, preview)
        monkeypatch.delenv("RWB_DEV_PREVIEW")
        assert not allowed(client, local)
    assert not local_research_allowed()


def test_fingpt_agent_reaches_real_datahub_and_completes_a_continued_report(api, monkeypatch):
    """Exercise session to worker, SSE parser, DataHub and files with two offline upstreams."""
    import json

    import httpx

    from app.research_web import qa_model

    client, _, service = api
    sources_seen = []
    phases = []

    def data_transport(req):
        assert req.url.host == "www.cls.cn"
        sources_seen.append(req.url.params["name"])
        return httpx.Response(200, json={
            "errno": 0, "data": {"roll_data": [
                {"id": 12, "ctime": 1788326831, "title": "离线样本一", "content": "测试行业第一条记录"},
                {"id": 13, "ctime": 1788326832, "content": "测试行业第二条记录"},
            ]},
        })

    def response(delta, reason="stop"):
        payload = {"choices": [{"delta": delta, "finish_reason": reason}]}
        return httpx.Response(200, text="data: " + json.dumps(payload) + "\n\ndata: [DONE]\n\n")

    def model_transport(req):
        body = json.loads(req.content)
        messages = body["messages"]
        system = messages[0]["content"]
        if "调度官" in system:
            phases.append("plan")
            return response({"content": json.dumps({"title":"测试行业",
                "sub_questions":[{"question": q, "tools":["get_financial_news"]} for q in ("资料检索","口径","风险")]})})
        if "一个子问题" in system:
            if any(m["role"] == "tool" for m in messages):
                rows = json.loads(next(m["content"] for m in messages if m["role"]=="tool"))
                assert [x["row_offset"] for x in rows["来源"]] == [0, 1]
                phases.append("evidence")
                return response({"content": "第二条快讯为工作笔记提供依据 [S2]。"})
            if "当前子问题：资料检索" in str(messages):
                phases.append("lookup")
                return response({"tool_calls": [{
                    "type": "function", "index": 0, "id": "call_1",
                    "function": {"name": "get_financial_news", "arguments": json.dumps({"limit": 2})},
                }]}, "tool_calls")
            return response({"content":"按本轮条件保留缺口。"})
        if "复核员" in system:
            phases.append("review")
            return response({"content": '{"sufficient":true}'})
        assert "[S2]" in str(messages)
        assert not body.get("tools")
        if "上一段报告" in messages[-1]["content"]:
            phases.append("continuation")
            return response({"content":"\n\n## 二、风险因素提示\n样本有限。\n\n## 三、来源\n- [S2] 对应第二条快讯。"})
        phases.append("report")
        return response({"content":"<think>hidden-fixture</think># 测试研究报告\n\n## 一、核心观点\n核对了第二条资料 [S2]。"},"length")

    async def model_connection(*_):
        return "https://model.example.test/chat/completions", "fixture", None, "openai-compatible"

    service.datahub.transport = httpx.MockTransport(data_transport)
    monkeypatch.setattr(qa_model, "connection", model_connection)
    monkeypatch.setattr(qa_model, "model_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(model_transport)))
    created = client.post("/api/research/sessions", json={
        "mode":"fingpt", "research_mode":"agent", "source_scope":["datahub","uploads"],
        "fingpt_terminal":True, "fingpt_engine":"alphadesk",
    })
    assert created.status_code == 201
    sid = created.json()["id"]
    path = f"/api/research/sessions/{sid}"
    res = client.post(path+"/messages", json={"text":"AI应用的前景如何", "research_mode":"agent"},
                      headers={"Idempotency-Key":"agent-document-check"})
    assert res.status_code == 202
    for _ in range(120):
        detail = client.get(path).json()
        if detail["status"] != "running":
            break
        time.sleep(0.05)
    assert detail["status"] == "completed", (phases, detail.get("qa_events", [])[-2:])
    assert phases == ["plan","lookup","evidence","review","report","continuation"]
    assert sources_seen == ["telegraphList"]
    assert "hidden-fixture" not in json.dumps(detail)
    refs = next(e["data"]["content"] for e in detail["qa_events"] if e["event"]=="answer_source")
    assert [row["id"] for row in refs] == ["S1", "S2"]
    assert refs[1]["title"] == "测试行业第二条记录"
    assert refs[1]["url"] == "https://www.cls.cn/detail/13"
    dataset = refs[1]["evidence_id"].removeprefix("dataset:")
    snapshot = client.get(f"{path}/datasets/{dataset}/rows?offset=1&limit=1").json()
    assert snapshot["items"][0]["content"] == refs[1]["title"]
    answer = detail["messages"][-1]["text"]
    assert answer.startswith("# 测试研究报告") and answer.endswith("对应第二条快讯。")
    archive = service.store.directory(sid) / ".control"
    report, = archive.glob("FinGPT-*/最终报告.md")
    assert report.read_text() == answer
    assert len(list(report.parent.glob("研究笔记-*.md"))) == 3
