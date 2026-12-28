"""Resident deployment contracts without host launchd, GitHub writes or model calls."""

import asyncio
import binascii
import io
import json
import os
import stat
import struct
import subprocess
import sys
import zipfile
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs

import pytest

from research_workbench_entrypoint.resident import controller, evidence
from research_workbench_entrypoint.resident.admission import (
    MaintenanceBusy,
    admission,
    file_lock,
    research_admission,
)


@pytest.fixture
def resident(tmp_path, monkeypatch):
    root = tmp_path / "resident"
    root.mkdir(mode=0o700)
    monkeypatch.setenv("RESEARCH_RESIDENT_HOME", str(root))
    return root


@pytest.fixture
def inactive_market():
    # The older worker/history cases require a verified idle market as a
    # precondition; production must still reject a missing or invalid witness.
    return SimpleNamespace(activity_witness=lambda: {"active": False})


def _idle_research(**values):
    """Explicit otherwise-idle service facts; absent production witnesses are unknown."""
    fields = {
        "source_requests": {},
        "event_timeline": SimpleNamespace(active=False),
        "event_collection": SimpleNamespace(active=False),
        "studies": SimpleNamespace(active=False),
        "event_inputs": SimpleNamespace(active=False),
        "report_workflows": SimpleNamespace(
            runtime=SimpleNamespace(tasks={}), catalog=SimpleNamespace(data={"runs": {}})
        ),
    }
    fields.update(values)
    return SimpleNamespace(**fields)


@pytest.fixture
def cold_service(tmp_path, monkeypatch):
    """Construct the real Host without a session, source call or native startup."""
    import keyring

    # Importing the real Office module can register an application-enumerating
    # atexit callback. Isolate that dependency before importing the Host graph.
    monkeypatch.setitem(sys.modules, "xlwings", None)
    monkeypatch.delenv("RESEARCH_CREDENTIAL_HOME", raising=False)
    values = {}
    backend = SimpleNamespace(
        get_password=lambda service, account: values.get((service, account)),
        set_password=lambda service, account, value: values.__setitem__((service, account), value),
        delete_password=lambda service, account: values.pop((service, account), None),
    )

    for method in ("get_password", "set_password", "delete_password"):
        monkeypatch.setattr(keyring, method, getattr(backend, method))

    from app.research_web.service import ResearchService
    from app.research_web.store import Store

    class Native:
        async def close(self):
            pass

        async def rpc(self, *args, **kwargs):
            raise AssertionError("cold Host fixtures must not invoke Native")

    service = ResearchService(
        Native(),
        Store(tmp_path / "cold-host"),
        mcp_keyring_backend=backend,
        delivery_keyring_backend=backend,
    )
    yield service
    asyncio.run(service.close())


def _resident_for_real_service(service):
    from fastapi.testclient import TestClient

    from app.research_web.main import create_app

    app = create_app(service)
    # Do not start the lifespan or substitute the Host's internal activity maps.
    app.state.research = service
    client = TestClient(app)
    try:
        return client.get("/api/research/resident").json()
    finally:
        client.close()


@pytest.fixture
def preview_reports(cold_service):
    catalog = cold_service.report_workflows.catalog
    with catalog._exclusive():
        catalog.data["workflows"]["weekly"] = {"draft_manifest": {"workflow_id": "weekly"}}
        for status, claimed_at in (("dispatched", None), ("awaiting_review", 1.0)):
            catalog.data["runs"][status] = {
                "id": status,
                "workflow_id": "weekly",
                "execution_mode": "external_harness",
                "status": status,
                "session_id": None,
                "claimed_at": claimed_at,
            }
        catalog._save()
    return cold_service


def test_preview_report_waits_preserve_resident_activity(preview_reports, monkeypatch):
    from app.research_web.main import _preview_report_activity

    monkeypatch.setenv("RWB_DEV_PREVIEW", "1")
    monkeypatch.setenv("RWB_DEV_PREVIEW_WEB_PORT", "18088")
    index = preview_reports.report_workflows.catalog.index
    before = index.read_bytes()
    expected = {
        "schema": "preview-report-activity-v1",
        "state": "waiting",
        "runtime_tasks": False,
        "executing_runs": False,
        "persistent_waits": True,
    }
    assert _preview_report_activity(preview_reports, True) == expected
    payload = _resident_for_real_service(preview_reports)
    assert payload["active"] is True
    assert payload["activity_witness"]["checks"]["reports"] is True
    assert payload["report_activity_witness"] == expected
    assert index.read_bytes() == before


def test_editing_report_draft_does_not_block_resident_activity(cold_service, monkeypatch):
    from app.research_web.main import _preview_report_activity

    monkeypatch.setenv("RWB_DEV_PREVIEW", "1")
    monkeypatch.setenv("RWB_DEV_PREVIEW_WEB_PORT", "18088")
    catalog = cold_service.report_workflows.catalog
    with catalog._exclusive():
        catalog.data["workflows"]["draft-wf"] = {"draft_manifest": {"workflow_id": "draft-wf"}}
        catalog.data["runs"]["draft-run"] = {
            "id": "draft-run",
            "workflow_id": "draft-wf",
            "status": "editing",
        }
        catalog._save()
    observed = _preview_report_activity(cold_service, False)
    assert observed == {
        "schema": "preview-report-activity-v1",
        "state": "idle",
        "runtime_tasks": False,
        "executing_runs": False,
        "persistent_waits": False,
    }
    payload = _resident_for_real_service(cold_service)
    assert payload["activity_witness"]["checks"]["reports"] is False
    assert payload["active"] is False
    assert payload["report_activity_witness"] == observed


@pytest.mark.parametrize(
    "status",
    ["queued", "preparing_data", "running", "blocked_approval", "validating", "needs_attention"],
)
def test_preview_waits_never_mask_executing_runs(preview_reports, status):
    from app.research_web.main import _preview_report_activity

    catalog = preview_reports.report_workflows.catalog
    with catalog._exclusive():
        catalog.data["runs"]["live"] = {"id": "live", "workflow_id": "weekly", "status": status}
        catalog._save()
    observed = _preview_report_activity(preview_reports, True)
    assert observed["state"] == "busy"
    assert observed["persistent_waits"] is True
    assert observed["executing_runs"] is True


def test_preview_waits_never_mask_tasks(preview_reports):
    from app.research_web.main import _preview_report_activity

    runtime = preview_reports.report_workflows.runtime
    for registry in (runtime.tasks, runtime.cancellations, preview_reports.report_studio.tasks):
        registry["live"] = object()
        try:
            observed = _preview_report_activity(preview_reports, True)
            assert observed["state"] == "busy"
            assert observed["runtime_tasks"] is True
        finally:
            registry.pop("live")


def test_preview_incomplete_evidence_remains_unknown(preview_reports, monkeypatch):
    from app.research_web.main import _preview_report_activity

    catalog = preview_reports.report_workflows.catalog
    runtime = preview_reports.report_workflows.runtime
    for lock in (runtime.lock, preview_reports.report_studio.lock):
        with monkeypatch.context() as patch:
            patch.setattr(lock, "locked", lambda: True)
            assert _preview_report_activity(preview_reports, True)["state"] == "busy"
            patch.setattr(lock, "locked", lambda: None)
            assert _preview_report_activity(preview_reports, True)["state"] == "unknown"
    for reports in (None, False, 1):
        assert _preview_report_activity(preview_reports, reports)["state"] == "unknown"
    with monkeypatch.context() as patch:
        patch.delattr(preview_reports.report_workflows.runtime, "tasks")
        assert _preview_report_activity(preview_reports, True)["state"] == "unknown"
    with monkeypatch.context() as patch:
        patch.setitem(catalog.data["runs"]["dispatched"], "status", "running")
        assert _preview_report_activity(preview_reports, True)["state"] == "unknown"
    for changes in (
        {"claimed_at": 1.0},
        {"session_id": "live"},
        {"execution_mode": "native"},
        {"status": "future_state"},
        {"id": "other"},
    ):
        with catalog._exclusive():
            row = catalog.data["runs"]["dispatched"]
            before = row.copy()
            row.update(changes)
            catalog._save()
        assert _preview_report_activity(preview_reports, True)["state"] == "unknown"
        with catalog._exclusive():
            catalog.data["runs"]["dispatched"] = before
            catalog._save()
    with catalog._exclusive():
        del catalog.data["runs"]["dispatched"]["claimed_at"]
        catalog._save()
    assert _preview_report_activity(preview_reports, True)["state"] == "unknown"
    monkeypatch.setattr(catalog, "index", catalog.index.with_name("missing.json"))
    assert _preview_report_activity(preview_reports, True)["state"] == "unknown"


@pytest.mark.parametrize(
    ("flag", "port"), [(None, None), (None, "18088"), ("1", None), ("1", "8088"), ("1", "18089")]
)
def test_resident_without_preview_signal_still_busy(preview_reports, monkeypatch, flag, port):
    for key, value in (("RWB_DEV_PREVIEW", flag), ("RWB_DEV_PREVIEW_WEB_PORT", port)):
        if value is None:
            monkeypatch.delenv(key, raising=False)
        else:
            monkeypatch.setenv(key, value)
    payload = _resident_for_real_service(preview_reports)
    assert "report_activity_witness" not in payload
    assert payload["active"] is True
    assert payload["activity_witness"]["checks"]["reports"] is True


def test_real_cold_host_source_state_exists_before_first_source_call(cold_service):
    requests = cold_service.source_requests
    cancelled = cold_service.source_cancellations
    assert requests == cancelled == {}
    actual = _resident_for_real_service(cold_service)
    assert actual["active"] is False
    assert actual["activity_witness"]["checks"]["source_requests"] is False
    for name in ("event_sources", "event_studies", "event_inputs"):
        assert actual["activity_witness"]["checks"][name] is False
    assert cold_service.source_requests == {}
    assert cold_service.source_cancellations == {}
    assert cold_service.source_requests is requests
    assert cold_service.source_cancellations is cancelled


def test_real_host_source_registry_busy_and_cancel_lifecycle(cold_service, monkeypatch):
    from app.research_web import research_web_sources as reader

    async def run():
        sid = cold_service.store.create("fingpt", "source lifecycle")["id"]
        requests = cold_service.source_requests
        entered = asyncio.Event()
        release = asyncio.Event()

        async def owned_body_reader(*args, **kwargs):
            # Only the source body boundary is synthetic. Registry admission,
            # registration, cancellation and resident projection remain real.
            entered.set()
            await release.wait()
            return {"content": "fixture"}

        monkeypatch.setattr(reader, "read_source", owned_body_reader)
        task = asyncio.create_task(reader.execute_source(cold_service, sid, "source-call", "list"))
        try:
            await asyncio.wait_for(entered.wait(), 2)
            assert cold_service.source_requests is requests
            assert (sid, "source-call") in requests
            actual = _resident_for_real_service(cold_service)
            assert actual["active"] is True
            assert actual["activity_witness"]["checks"]["source_requests"] is True
            reader.cancel_source(cold_service, sid, "source-call")
            with pytest.raises(asyncio.CancelledError):
                await task
            assert requests == {}
            assert (sid, "source-call") in cold_service.source_cancellations
            assert _resident_for_real_service(cold_service)["active"] is False
        finally:
            release.set()
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    asyncio.run(run())


def test_mutation_fence_is_cross_process_and_released_on_exit(resident):
    with file_lock(resident, "admission.lock", exclusive=True):
        command = (
            "from research_workbench_entrypoint.resident.admission import admission; "
            "\nwith admission(): pass"
        )
        result = subprocess.run([sys.executable, "-c", command], capture_output=True, check=False)
        assert result.returncode != 0
        assert b"MaintenanceBusy" in result.stderr
    with admission():
        pass


def test_inflight_request_prevents_updater_and_journal_fences_after_crash(resident):
    with (
        admission(),
        pytest.raises(MaintenanceBusy),
        file_lock(resident, "admission.lock", exclusive=True),
    ):
        pytest.fail("entered exclusive transaction with an in-flight admission")
    controller.atomic(resident / "transaction.json", {"phase": "switching"})
    with pytest.raises(MaintenanceBusy), admission():
        pytest.fail("crashed update admitted a new mutation")


@pytest.mark.asyncio
async def test_scheduled_research_waits_without_losing_accepted_work(resident):
    called = []

    @research_admission
    async def research():
        called.append(True)
        return "accepted"

    with file_lock(resident, "admission.lock", exclusive=True):
        task = asyncio.create_task(research())
        await asyncio.sleep(0.01)
        assert not called
    assert await asyncio.wait_for(task, timeout=1) == "accepted"
    assert called == [True]


def test_fence_disabled_by_default(monkeypatch):
    monkeypatch.delenv("RESEARCH_RESIDENT_HOME", raising=False)
    with admission():
        pass


def test_http_maintenance_retains_origin_guard_and_read_only_health(resident, monkeypatch):
    from fastapi.testclient import TestClient

    from app.research_web.main import create_app

    monkeypatch.setenv("RESEARCH_RESIDENT_REVISION", "a" * 40)
    client = TestClient(create_app())  # no lifespan or runtime/model access
    controller.atomic(resident / "transaction.json", {"phase": "switching"})
    response = client.post("/api/research/sessions", json={})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "deployment_busy"
    assert client.get("/api/research/resident").json() == {
        "enabled": True,
        "revision": "a" * 40,
        "maintenance": True,
        "active": None,
    }
    assert client.get("/").status_code == 200
    assert (
        client.post(
            "/api/research/sessions", json={}, headers={"Origin": "https://evil.test"}
        ).status_code
        == 403
    )


@pytest.mark.parametrize("pending", [False, True])
def test_resident_activity_includes_real_vendor_futures(monkeypatch, pending, inactive_market):
    from fastapi.testclient import TestClient

    from app.research_web.datahub import providers_cjpy
    from app.research_web.main import create_app

    app = create_app()
    app.state.research = _idle_research(
        running={},
        approvals={},
        questions={},
        store=SimpleNamespace(data={}),
        market=inactive_market,
        asset_workspace=SimpleNamespace(directory=SimpleNamespace(active=False), tasks={}),
        datahub=SimpleNamespace(tasks={}, storage_runner=None, directory_tasks=set()),
    )
    monkeypatch.setattr(providers_cjpy, "active_futures", lambda: (object(),) if pending else ())
    assert TestClient(app).get("/api/research/resident").json()["active"] is pending


@pytest.mark.parametrize("state", ["queued", "running", "cancelling", "draining", "unknown"])
def test_resident_activity_includes_nonterminal_history_jobs(monkeypatch, state, inactive_market):
    from fastapi.testclient import TestClient

    from app.research_web.datahub import providers_cjpy
    from app.research_web.main import create_app

    app = create_app()
    app.state.research = _idle_research(
        running={},
        approvals={},
        questions={},
        store=SimpleNamespace(data={"asset_history_jobs": {"job": {"state": state}}}),
        market=inactive_market,
        asset_workspace=SimpleNamespace(directory=SimpleNamespace(active=False), tasks={}),
        datahub=SimpleNamespace(tasks={}, storage_runner=None, directory_tasks=set()),
    )
    monkeypatch.setattr(providers_cjpy, "active_futures", lambda: ())
    assert TestClient(app).get("/api/research/resident").json()["active"] is True


@pytest.mark.parametrize(
    "jobs",
    [None, [], {"job": None}, {"job": {}}, {"job": {"state": "completed", "status": "running"}}],
)
def test_resident_activity_keeps_unknown_or_conflicting_history_busy(
    monkeypatch, jobs, inactive_market
):
    from fastapi.testclient import TestClient

    from app.research_web.datahub import providers_cjpy
    from app.research_web.main import create_app

    app = create_app()
    app.state.research = _idle_research(
        running={},
        approvals={},
        questions={},
        store=SimpleNamespace(data={"asset_history_jobs": jobs}),
        market=inactive_market,
        asset_workspace=SimpleNamespace(directory=SimpleNamespace(active=False), tasks={}),
        datahub=SimpleNamespace(tasks={}, storage_runner=None, directory_tasks=set()),
    )
    monkeypatch.setattr(providers_cjpy, "active_futures", lambda: ())
    assert TestClient(app).get("/api/research/resident").json()["active"] is True


def test_resident_activity_worker_witness_failure_remains_unknown(monkeypatch, inactive_market):
    from fastapi.testclient import TestClient

    from app.research_web.datahub import providers_cjpy
    from app.research_web.main import create_app

    def unavailable():
        raise RuntimeError("worker_witness_unavailable")

    app = create_app()
    app.state.research = _idle_research(
        running={},
        approvals={},
        questions={},
        store=SimpleNamespace(data={}),
        market=inactive_market,
        asset_workspace=SimpleNamespace(directory=SimpleNamespace(active=False), tasks={}),
        datahub=SimpleNamespace(tasks={}, storage_runner=None, directory_tasks=set()),
    )
    monkeypatch.setattr(providers_cjpy, "active_futures", unavailable)
    assert TestClient(app).get("/api/research/resident").json()["active"] is None


def test_resident_activity_missing_market_witness_remains_unknown(monkeypatch):
    from fastapi.testclient import TestClient

    from app.research_web.datahub import providers_cjpy, providers_wind_api
    from app.research_web.main import create_app

    app = create_app()
    app.state.research = _idle_research(
        running={},
        approvals={},
        questions={},
        store=SimpleNamespace(data={}),
        market=SimpleNamespace(),
        asset_workspace=SimpleNamespace(directory=SimpleNamespace(active=False), tasks={}),
        datahub=SimpleNamespace(tasks={}, storage_runner=None, directory_tasks=set()),
    )
    monkeypatch.setattr(providers_cjpy, "active_futures", lambda: ())
    monkeypatch.setattr(providers_wind_api, "activity_witness", lambda: {"active": False})
    assert TestClient(app).get("/api/research/resident").json()["active"] is None


@pytest.mark.parametrize("busy", [False, True])
@pytest.mark.parametrize("failed_witness", ["sdk", "market"])
def test_resident_known_busy_survives_another_unknown_witness(monkeypatch, busy, failed_witness):
    from fastapi.testclient import TestClient

    from app.research_web.datahub import providers_wind_api, worker_activity
    from app.research_web.main import create_app

    def unknown():
        raise RuntimeError("activity_witness_unavailable")

    sdk = unknown if failed_witness == "sdk" else lambda: (object(),) if busy else ()
    market = unknown if failed_witness == "market" else lambda: {"active": busy}
    monkeypatch.setattr(worker_activity, "active_futures", sdk)
    monkeypatch.setattr(providers_wind_api, "activity_witness", lambda: {"active": False})
    app = create_app()
    app.state.research = _idle_research(
        running={},
        approvals={},
        questions={},
        store=SimpleNamespace(data={}),
        market=SimpleNamespace(activity_witness=market),
        asset_workspace=SimpleNamespace(directory=SimpleNamespace(active=False), tasks={}),
        datahub=SimpleNamespace(tasks={}, storage_runner=None, directory_tasks=set()),
    )
    assert TestClient(app).get("/api/research/resident").json()["active"] is (
        True if busy else None
    )


@pytest.mark.parametrize("busy_kind", ["history", "wind_api", "report", "datahub", "storage"])
def test_resident_accumulates_all_known_activity_without_skipping_witnesses(monkeypatch, busy_kind):
    from fastapi.testclient import TestClient

    from app.research_web.datahub import providers_wind_api, worker_activity
    from app.research_web.main import create_app

    checked = set()

    def sdk():
        checked.add("sdk")
        return ()

    def wind_api():
        checked.add("wind_api")
        return {"active": busy_kind == "wind_api"}

    def unknown_market():
        checked.add("market")
        raise RuntimeError("market_activity_unknown")

    monkeypatch.setattr(worker_activity, "active_futures", sdk)
    monkeypatch.setattr(providers_wind_api, "activity_witness", wind_api)
    app = create_app()
    app.state.research = _idle_research(
        running={},
        approvals={},
        questions={},
        store=SimpleNamespace(
            data={
                "asset_history_jobs": (
                    {"job": {"state": "running"}} if busy_kind == "history" else {}
                )
            }
        ),
        market=SimpleNamespace(activity_witness=unknown_market),
        report_workflows=SimpleNamespace(
            catalog=SimpleNamespace(
                data={"runs": {"run": {"status": "running"}} if busy_kind == "report" else {}}
            ),
            runtime=SimpleNamespace(tasks={}),
        ),
        datahub=SimpleNamespace(
            tasks={"call": SimpleNamespace(done=lambda: False)} if busy_kind == "datahub" else {},
            storage_runner=SimpleNamespace(active=busy_kind == "storage"),
            directory_tasks=set(),
        ),
    )
    assert TestClient(app).get("/api/research/resident").json()["active"] is True
    assert checked == {"sdk", "wind_api", "market"}


@pytest.mark.parametrize(
    "busy",
    [
        "idle",
        "directory",
        "block",
        "directory_task",
        "datahub",
        "report",
        "wind",
        "market",
        "missing_directory",
        "missing_directory_tasks",
        "event_timeline",
        "event_collection",
        "studies",
        "event_inputs",
        "missing_event_timeline",
        "missing_event_collection",
        "missing_studies",
        "missing_event_inputs",
    ],
)
def test_resident_preserves_all_activity_witnesses_and_rejects_unknown(monkeypatch, busy):
    from fastapi.testclient import TestClient

    from app.research_web.datahub import providers_cjpy, providers_wind_api
    from app.research_web.main import create_app

    workspace = SimpleNamespace(directory=SimpleNamespace(active=busy == "directory"), tasks={})
    if busy == "block":
        workspace.tasks["block"] = SimpleNamespace(done=lambda: False)
    hub = SimpleNamespace(
        tasks={"query": SimpleNamespace(done=lambda: False)} if busy == "datahub" else {},
        storage_runner=None,
        directory_tasks={object()} if busy == "directory_task" else set(),
    )
    if busy == "missing_directory":
        del workspace.directory
    if busy == "missing_directory_tasks":
        del hub.directory_tasks
    service = _idle_research(
        running={},
        approvals={},
        questions={},
        store=SimpleNamespace(data={}),
        asset_workspace=workspace,
        datahub=hub,
        market=SimpleNamespace(activity_witness=lambda: {"active": busy == "market"}),
        report_workflows=SimpleNamespace(
            runtime=SimpleNamespace(tasks={"report": object()} if busy == "report" else {}),
            catalog=SimpleNamespace(data={"runs": {}}),
        ),
    )
    event_checks = {
        "event_timeline": "event_sources",
        "event_collection": "event_sources",
        "studies": "event_studies",
        "event_inputs": "event_inputs",
    }
    for field in event_checks:
        if busy == field:
            getattr(service, field).active = True
        elif busy == f"missing_{field}":
            delattr(service, field)
    monkeypatch.setattr(providers_cjpy, "active_futures", lambda: ())
    monkeypatch.setattr(providers_wind_api, "activity_witness", lambda: {"active": busy == "wind"})
    app = create_app()
    app.state.research = service
    actual = TestClient(app).get("/api/research/resident").json()
    result = actual["active"]
    assert result is (None if busy.startswith("missing_") else busy != "idle")
    for name in set(event_checks.values()):
        expected = (
            True
            if event_checks.get(busy) == name
            else None if event_checks.get(busy.removeprefix("missing_")) == name else False
        )
        assert actual["activity_witness"]["checks"][name] is expected


def test_lock_symlink_and_hardlink_are_rejected(resident, tmp_path):
    target = tmp_path / "target"
    target.write_text("do not change")
    (resident / "admission.lock").symlink_to(target)
    with pytest.raises(OSError), admission():
        pass
    (resident / "admission.lock").unlink()
    os.link(target, resident / "admission.lock")
    with pytest.raises(RuntimeError, match="resident_lock_unsafe"), admission():
        pass
    assert target.read_text() == "do not change"


def test_compatibility_is_cumulative_and_unknown_paths_require_review():
    assert evidence.compatible(["app/research_web/ui/app.mjs", "docs/a.md"])
    for path in (
        "requirements/web.lock",
        "app/research_web/store.py",
        "services/hot/schema.sql",
        "app/research_web/new_startup.py",
        "research_workbench_entrypoint/resident/controller.py",
    ):
        assert not evidence.compatible(["app/research_web/ui/app.mjs", path])


def test_candidate_staging_uses_public_git_and_binds_both_wheel_versions(resident, monkeypatch):
    home = resident.parent
    project = home / "project"
    project.mkdir()
    (home / "install").mkdir(mode=0o700)
    previous, target = "a" * 40, "b" * 40
    controller.atomic(
        home / "install/manifest.json", {"status": "installed", "code_commit": previous}
    )
    calls, builds = [], []

    def git(_root, *args):
        calls.append(args)
        if args == ("rev-parse", "HEAD"):
            return previous
        if args == ("rev-parse", "FETCH_HEAD"):
            return target
        if args[0] == "diff":
            return "app/research_web/ui/app.mjs"
        return ""

    monkeypatch.setattr(controller, "git", git)
    monkeypatch.setattr(controller, "clean", lambda *_: None)
    monkeypatch.setattr(
        controller,
        "build_wheel",
        lambda _project, source, output: builds.append(output)
        or {"path": str(output / "fixture.whl"), "sha256": "0" * 64},
    )
    result = controller.stage(
        home, {"project": str(project), "repository": "owner/repo"}, target, {}
    )
    assert (
        "fetch",
        "--no-auto-maintenance",
        "https://github.com/owner/repo.git",
        "master",
    ) in calls
    assert builds[0].name == target and builds[1].name == previous
    assert result["previous"] == previous and result["target"] == target


def test_atomic_state_is_private_and_invalid_records_fail_closed(resident):
    path = resident / "state.json"
    controller.atomic(path, {"status": "ready"})
    assert path.stat().st_mode & 0o777 == 0o600
    assert evidence.read_json(path) == {"status": "ready"}
    path.write_text("[]")
    with pytest.raises(evidence.UpdateBlocked):
        evidence.read_json(path)


def test_launchagent_is_after_login_and_uses_pinned_artifact(tmp_path, monkeypatch):
    from research_workbench_entrypoint.resident import volume_identity

    enrollments = []
    monkeypatch.setattr(
        volume_identity,
        "enroll",
        lambda home, **kwargs: enrollments.append((home, kwargs)) or {"status": "enrolled"},
    )
    home = tmp_path / "product"
    home.mkdir(mode=0o700)
    user = tmp_path / "user"
    user.mkdir()
    project = tmp_path / "project"
    project.mkdir()
    common = tmp_path / "common"
    common.mkdir()
    node = home / "toolchain/node-v24.19.0-darwin-arm64/bin/node"
    node.parent.mkdir(parents=True)
    node.write_text("fixture")
    node.chmod(0o700)
    (home / "install").mkdir(mode=0o700)
    controller.atomic(home / "install/manifest.json", {"code_commit": "a" * 40})
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(Path, "home", lambda: user)
    monkeypatch.setattr(controller.shutil, "which", lambda _: "/usr/bin/true")

    def git(_project, *args):
        if "--git-common-dir" in args:
            return str(common)
        return "" if args[0] == "status" else "a" * 40

    monkeypatch.setattr(controller, "git", git)
    commands = []
    monkeypatch.setattr(controller, "run", lambda argv, **_: commands.append(argv))
    assert (
        controller.install(home, project, tmp_path, "https://mini.tail123.ts.net")["status"]
        == "installed"
    )
    import plistlib

    plist = user / "Library/LaunchAgents/com.research-workbench.resident.plist"
    value = plistlib.loads(plist.read_bytes())
    assert value["RunAtLoad"] is True and value["StartInterval"] == 60
    assert value["ProgramArguments"][1] == str(home / "resident/controller.pyz")
    assert "sudo" not in str(value) and "KeepAlive" not in value
    companion = user / "Library/LaunchAgents/com.research-workbench.resident-storage-identity.plist"
    maintenance = plistlib.loads(companion.read_bytes())
    assert maintenance["RunAtLoad"] is True
    assert maintenance["StartInterval"] == 45
    artifact = Path(maintenance["ProgramArguments"][1])
    assert artifact.parent == home / "resident"
    assert artifact.stat().st_mode & 0o777 == 0o600
    assert maintenance["ProgramArguments"][2:] == ["--home", str(home)]
    with zipfile.ZipFile(artifact) as installed:
        assert "resident/volume_identity.py" in installed.namelist()
    assert enrollments == [(home, {"supervisor_locked": True})]
    assert commands[1][:3] == ["/bin/launchctl", "bootstrap", f"gui/{os.getuid()}"]
    assert commands[1][-1] == str(companion)
    assert commands[3][-1] == str(plist)
    assert controller.configured(home)[1]["baseline"] == "a" * 40
    before = (home / "resident/controller.pyz").read_bytes()

    def failed_bootstrap(argv, **_):
        if argv[1] in {"bootstrap", "print"}:
            raise evidence.UpdateBlocked("fixture_bootstrap_failed")

    monkeypatch.setattr(controller, "run", failed_bootstrap)
    with pytest.raises(evidence.UpdateBlocked, match="fixture_bootstrap_failed"):
        controller.install(home, project, tmp_path, "https://mini.tail123.ts.net")
    monkeypatch.setattr(controller, "run", lambda argv, **_: commands.append(argv))
    assert (
        controller.install(home, project, tmp_path, "https://mini.tail123.ts.net")["status"]
        == "installed"
    )
    assert (home / "resident/controller.pyz").read_bytes() == before


def test_storage_agent_artifact_can_advance_with_same_installed_plist(tmp_path, monkeypatch):
    from research_workbench_entrypoint.resident import volume_launch

    home = tmp_path / "rwb"
    home.mkdir(mode=0o700)
    user = tmp_path / "login"
    user.mkdir()
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(Path, "home", lambda: user)
    monkeypatch.setattr(
        volume_launch.volume_identity, "enroll", lambda *a, **kw: {"status": "enrolled"}
    )
    monkeypatch.setattr(controller, "run", lambda *a, **kw: "")
    content = volume_launch._artifact()
    monkeypatch.setattr(volume_launch, "_artifact", lambda: content)
    first = volume_launch.register(home, {"python": sys.executable})
    plist = user / "Library/LaunchAgents" / (volume_launch.LABEL + ".plist")
    prior_plist = plist.read_bytes()
    active = home / "resident/storage-identity.pyz"
    assert active.read_bytes() == content

    expanded = content + b"new release witness"
    monkeypatch.setattr(volume_launch, "_artifact", lambda: expanded)
    second = volume_launch.register(home, {"python": sys.executable})
    assert first["artifact_sha256"] != second["artifact_sha256"]
    assert active.read_bytes() == expanded
    assert plist.read_bytes() == prior_plist
    prior = active.parent / f"storage-identity-{first['artifact_sha256']}.pyz"
    assert prior.read_bytes() == content


def test_legacy_storage_enrollment_uses_source_without_upgrading_supervisor(tmp_path, monkeypatch):
    home = tmp_path / "product"
    root = home / "resident"
    root.mkdir(parents=True, mode=0o700)
    old = root / "controller.pyz"
    old.write_bytes(b"immutable prior controller")
    config = {"artifact": str(old), "python": sys.executable}
    monkeypatch.setattr(controller, "configured", lambda path: (root, config))
    registrations = []

    def register(path, supplied_config, **kwargs):
        registrations.append((path, supplied_config, kwargs))
        return {"status": "enrolled"}

    from research_workbench_entrypoint.resident import volume_launch

    monkeypatch.setattr(volume_launch, "register", register)
    assert controller.main(["enroll-storage-identity", "--home", str(home)]) == 0
    assert registrations == [(home, config, {})]
    assert old.read_bytes() == b"immutable prior controller"


def test_repair_storage_identity_does_not_run_upgrade_tick(tmp_path, monkeypatch):
    from research_workbench_entrypoint.resident import volume_identity

    home = tmp_path / "product"
    repairs = []
    monkeypatch.setattr(
        volume_identity, "rebind", lambda path: repairs.append(path) or {"status": "rebound"}
    )
    assert controller.main(["repair-storage-identity", "--home", str(home)]) == 0
    assert repairs == [home]


def test_disable_defers_instead_of_terminating_inflight_transaction(resident, monkeypatch):
    commands = []
    monkeypatch.setattr(controller, "run", lambda argv, **_: commands.append(argv))
    with file_lock(resident, "supervisor.lock", exclusive=True):
        assert controller.main(["disable", "--home", str(resident.parent)]) == 0
    assert commands == []
    controller.atomic(resident / "transaction.json", {"phase": "switching"})
    assert controller.main(["disable", "--home", str(resident.parent)]) == 1
    assert commands == []
    assert (resident / "transaction.json").exists()


def test_boot_recovery_precedes_github_and_failed_recovery_never_updates(resident, monkeypatch):
    home = resident.parent
    controller.atomic(resident / "transaction.json", {"phase": "switching"})
    monkeypatch.setattr(controller, "configured", lambda _: (resident, {}))
    monkeypatch.setattr(controller, "environment", lambda *_: None)
    calls = []

    def bridge(_home, _config, operation):
        calls.append(operation)
        return {"status": "blocked"}

    monkeypatch.setattr(controller, "bridge", bridge)
    result = controller.tick(home)
    assert result["status"] == "blocked"
    assert calls == ["recover"]


def test_offline_check_keeps_current_service_running(resident, monkeypatch):
    config = {"gh": "/gh", "source_common": "/common", "repository": "owner/repo"}
    monkeypatch.setattr(controller, "configured", lambda _: (resident, config))
    monkeypatch.setattr(controller, "environment", lambda *_: None)
    calls = []
    monkeypatch.setattr(
        controller,
        "bridge",
        lambda *_: calls.append("ensure") or {"status": "ready", "sha": "a" * 40},
    )
    monkeypatch.setattr(
        controller.GitHubEvidence,
        "latest",
        lambda _: (_ for _ in ()).throw(evidence.UpdateBlocked("offline")),
    )
    result = controller.tick(resident.parent)
    assert result["status"] == "waiting" and result["deployed"] == "a" * 40
    assert calls == ["ensure"]


@pytest.fixture
def retirement_checkout(resident, tmp_path, monkeypatch, request):
    control = tmp_path / "source-repository"
    installed = tmp_path / "installed-release"
    control.mkdir()
    env = {**os.environ, "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull}

    def git(*args):
        return subprocess.check_output(
            ["/usr/bin/git", "-C", str(control), *args], env=env, text=True
        ).strip()

    layout = getattr(request, "param", "linked")
    git("init", "--quiet")
    git("remote", "add", "origin", "git@github.com:owner/repo.git")
    (control / "scripts").mkdir()
    entrypoint = "// legacy\n" if layout == "legacy" else "// worktree-retirement\n"
    (control / "scripts/git_safety.mjs").write_text(entrypoint)
    (control / "scripts/native_retirement_acceptance.mjs").write_text("// native helper\n")
    (control / "scripts/git_deployed_worktree_proof.mjs").write_text("// proof helper\n")
    (control / "scripts/backup_fd_clone.py").write_text("# metadata helper\n")
    (control / ".agents").mkdir()
    (control / ".agents/deployed-worktree-retirement.json").write_text("{}")
    git("add", ".")
    git(
        "-c",
        "user.name=Tester",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-qm",
        "fixture",
    )
    revision = git("rev-parse", "HEAD")
    if layout == "separate":
        subprocess.run(
            ["/usr/bin/git", "clone", "--quiet", "--no-local", str(control), str(installed)],
            env=env,
            check=True,
        )
        subprocess.run(
            [
                "/usr/bin/git",
                "-C",
                str(installed),
                "remote",
                "set-url",
                "origin",
                "https://github.com/owner/repo.git",
            ],
            env=env,
            check=True,
        )
        subprocess.run(
            ["/usr/bin/git", "-C", str(installed), "switch", "--quiet", "--detach", revision],
            env=env,
            check=True,
        )
    else:
        git("worktree", "add", "--quiet", "--detach", str(installed), revision)
    # A dirty controlling checkout must never supply executable source.
    (control / "scripts/git_safety.mjs").write_text("// dirty controlling script\n")
    node = tmp_path / "node"
    node.touch(mode=0o700)
    config = {
        "project": str(installed),
        "source_common": str(control / ".git"),
        "node": str(node),
        "gh": "/gh",
        "repository": "owner/repo",
        "private_origin": "https://rwb.example.invalid",
    }
    home = resident.parent
    controller.atomic(
        home / "install/manifest.json", {"status": "installed", "code_commit": revision}
    )
    controller.atomic(resident / "accepted.json", {"target": revision, "previous": "a" * 40})
    monkeypatch.setattr(controller, "configured", lambda _: (resident, config))
    monkeypatch.setattr(controller, "environment", lambda *_: None)
    monkeypatch.setattr(controller.GitHubEvidence, "latest", lambda _: revision)
    return config, installed, control, revision


@pytest.mark.parametrize(
    ("status", "cleanup_status", "reason", "retirement_checkout"),
    [
        ("ready", "cleanup_pending", "WORKTREE_BUSY", "linked"),
        ("ready", "cleanup_pending", "BACKUP_STORE_LOCKED", "separate"),
        ("deployed", "complete", None, "separate"),
    ],
    indirect=["retirement_checkout"],
)
def test_native_retirement_after_accepted_runtime_result(
    resident, retirement_checkout, monkeypatch, status, cleanup_status, reason
):
    config, installed, control, revision = retirement_checkout
    calls = []
    previous = "a" * 40
    if status == "deployed":
        controller.atomic(resident / "candidate.json", {"target": revision, "previous": previous})
        monkeypatch.setattr(controller.GitHubEvidence, "qualify", lambda *_: {})

    def bridge(_home, _config, operation):
        if operation == "ensure":
            return {"status": "ready", "sha": revision if status == "ready" else previous}
        assert operation == "deploy" and status == "deployed"
        return {"status": "deployed", "sha": revision}

    monkeypatch.setattr(controller, "bridge", bridge)
    actual_run = subprocess.run

    def run(argv, **kwargs):
        if argv[0] != config["node"]:
            return actual_run(argv, **kwargs)
        with file_lock(resident, "supervisor.lock", exclusive=True):
            state = evidence.read_json(resident / "state.json")
            assert state["status"] == status and state["deployed"] == revision
        calls.append((argv, kwargs["cwd"]))
        if cleanup_status == "complete":
            return SimpleNamespace(
                returncode=0, stdout='{"status":"complete","items":[]}', stderr=""
            )
        if reason == "BACKUP_STORE_LOCKED":
            return SimpleNamespace(
                returncode=1, stdout="", stderr='{"status":"BLOCKED","code":"BACKUP_STORE_LOCKED"}'
            )
        return SimpleNamespace(
            returncode=2,
            stdout='{"status":"cleanup_pending","items":[{"taskId":"old-task","status":"blocked","code":"WORKTREE_BUSY"}]}',
            stderr="",
        )

    monkeypatch.setattr(subprocess, "run", run)
    result = controller.tick(resident.parent)
    assert calls == [
        (
            [
                config["node"],
                str(installed / "scripts/git_safety.mjs"),
                "worktree-retirement",
                "--project",
                str(control),
                "--resident-root",
                str(resident),
                "--apply",
            ],
            installed,
        )
    ]
    assert result == evidence.read_json(resident / "state.json")
    debt = evidence.read_json(resident / "worktree-retirement.json")
    assert debt["status"] == cleanup_status and debt["revision"] == revision
    if reason:
        assert debt["reason"] == reason
        if reason == "WORKTREE_BUSY":
            assert debt["blocked"] == [{"taskId": "old-task", "code": reason, "status": "blocked"}]
    else:
        assert "reason" not in debt and debt["items"] == 0


@pytest.mark.parametrize("retirement_checkout", ["separate"], indirect=True)
@pytest.mark.parametrize(
    "cause",
    [
        "unaccepted",
        "foreign-control-origin",
        "foreign-release-origin",
        "changed-script",
        "quarantined",
        "masked-helper",
    ],
)
def test_native_retirement_rejects_unverified_source(
    resident, retirement_checkout, monkeypatch, cause
):
    config, installed, control, revision = retirement_checkout
    if cause == "unaccepted":
        controller.atomic(resident / "accepted.json", {"target": "b" * 40})
    elif cause in {"foreign-control-origin", "foreign-release-origin"}:
        checkout = control if cause == "foreign-control-origin" else installed
        subprocess.run(
            [
                "/usr/bin/git",
                "-C",
                str(checkout),
                "remote",
                "set-url",
                "origin",
                "https://github.com/other/repo.git",
            ],
            check=True,
        )
    elif cause == "quarantined":
        controller.atomic(resident / "quarantine.json", {"sha": revision})
    elif cause == "masked-helper":
        helper = "scripts/native_retirement_acceptance.mjs"
        subprocess.run(
            ["/usr/bin/git", "-C", str(installed), "update-index", "--assume-unchanged", helper],
            check=True,
        )
        (installed / helper).write_text("// modified helper hidden from git status\n")
    else:
        (installed / "scripts/git_safety.mjs").write_text("// changed worktree-retirement\n")
    monkeypatch.setattr(controller, "bridge", lambda *_: {"status": "ready", "sha": revision})
    actual_run = subprocess.run

    def run(argv, **kwargs):
        assert argv[0] != config["node"]
        return actual_run(argv, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    assert controller.tick(resident.parent)["status"] == "ready"
    path = resident / "worktree-retirement.json"
    if cause in {"unaccepted", "quarantined"}:
        assert not path.exists()
    else:
        assert evidence.read_json(path)["status"] == "cleanup_pending"


@pytest.mark.parametrize("retirement_checkout", ["legacy"], indirect=True)
def test_accepted_legacy_resident_skips_unavailable_retirement(
    resident, retirement_checkout, monkeypatch
):
    config, _installed, _control, revision = retirement_checkout
    monkeypatch.setattr(controller, "bridge", lambda *_: {"status": "ready", "sha": revision})
    actual_run = subprocess.run

    def run(argv, **kwargs):
        assert argv[0] != config["node"]
        return actual_run(argv, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    assert controller.tick(resident.parent)["status"] == "ready"
    assert not (resident / "worktree-retirement.json").exists()


def github_fixture(tmp_path, monkeypatch, *, tree_mismatch=False, review_head=None):
    common = tmp_path / "common"
    delivery = common / "leon-engineering/deliveries"
    review = common / "leon-engineering/git-safety/reviews"
    delivery.mkdir(parents=True)
    review.mkdir(parents=True)
    head, target = "a" * 40, "b" * 40
    (delivery / "task.json").write_text(
        json.dumps(
            {
                "remoteCommit": target,
                "integrationCommit": head,
                "status": "cleaned",
                "mode": "pr",
                "ci": {"status": "passed"},
                "verification": {"status": "passed"},
                "pullRequest": {"number": 123},
            }
        )
    )
    (review / "task.json").write_text(
        json.dumps({"status": "PASS", "reviewedCommit": review_head or head})
    )
    instance = evidence.GitHubEvidence(Path("/gh"), "owner/repo", common)

    def api(endpoint):
        if endpoint.startswith("pulls/"):
            return {
                "merged": True,
                "merge_commit_sha": target,
                "head": {"sha": head},
                "base": {"ref": "master"},
            }
        if endpoint.startswith("git/commits/"):
            tree = "wrong" if tree_mismatch and endpoint.endswith(head) else "tree"
            return {"tree": {"sha": tree}}
        if "/jobs?" in endpoint:
            return {
                "jobs": [
                    {"id": 7, "name": "checks", "conclusion": "success", "labels": ["macos-14"]}
                ]
            }
        return {"workflow_runs": [{"id": 1, "status": "completed", "conclusion": "success"}]}

    monkeypatch.setattr(instance, "api", api)

    def download(argv):
        assert argv == [
            "/gh",
            "api",
            "repos/owner/repo/actions/runs/1/logs",
            "-H",
            "Cache-Control: no-cache",
        ]
        return log_archive("[command]/usr/bin/git log -1 --format=%H\n2026-10-15T00:00:00Z " + head)

    monkeypatch.setattr(evidence, "run_archive", download)
    return instance, target


def log_archive(body, name="0_checks.txt"):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(name, body)
    return stream.getvalue()


def test_regular_evidence_commands_keep_original_bounded_timeout(monkeypatch):
    calls = []

    def command(argv, **kwargs):
        calls.append(kwargs)
        return subprocess.CompletedProcess(argv, 0, "{}", "")

    monkeypatch.setattr(evidence.subprocess, "run", command)
    assert evidence.run(["/gh", "api", "fixture"]) == "{}"
    assert calls[0]["timeout"] == 30


def test_ci_log_timeout_still_blocks_eligibility(tmp_path, monkeypatch):
    instance, target = github_fixture(tmp_path, monkeypatch)

    def command(_argv):
        raise evidence.UpdateBlocked("resident_command_unavailable")

    monkeypatch.setattr(evidence, "run_archive", command)
    with pytest.raises(evidence.UpdateBlocked, match="resident_command_unavailable"):
        instance.qualify(target)


@pytest.mark.parametrize(
    "body",
    [
        "partial log without checkout",
        "git log -1 --format=%H\nnot-a-sha",
        "git log -1 --format=%H\n" + "a" * 40 + "\ngit log -1 --format=%H\n" + "c" * 40,
    ],
)
def test_archive_log_missing_or_ambiguous_checkout_is_rejected(tmp_path, monkeypatch, body):
    instance, target = github_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(evidence, "run_archive", lambda *args, **kwargs: log_archive(body))
    with pytest.raises(evidence.UpdateBlocked, match="resident_ci_checkout_unverified"):
        instance.qualify(target)


def test_full_log_output_still_has_eight_mb_bound(monkeypatch):
    monkeypatch.setattr(
        evidence.subprocess,
        "run",
        lambda *args, **kwargs: subprocess.CompletedProcess(args, 0, "x" * 8_000_001, ""),
    )
    with pytest.raises(evidence.UpdateBlocked, match="resident_command_failed"):
        evidence.run(["/gh", "run", "view", "--log"], timeout=120)


def test_eligibility_requires_matching_review_and_actual_ci_tree(tmp_path, monkeypatch):
    instance, target = github_fixture(tmp_path, monkeypatch)
    assert instance.qualify(target)["sha"] == target


def test_green_ci_for_other_tree_is_rejected(tmp_path, monkeypatch):
    instance, target = github_fixture(tmp_path, monkeypatch, tree_mismatch=True)
    with pytest.raises(evidence.UpdateBlocked, match="resident_ci_tree_mismatch"):
        instance.qualify(target)


def test_stale_review_is_rejected(tmp_path, monkeypatch):
    instance, target = github_fixture(tmp_path, monkeypatch, review_head="c" * 40)
    with pytest.raises(evidence.UpdateBlocked, match="resident_reviewed_delivery_missing"):
        instance.qualify(target)


@pytest.fixture
def transaction(resident, monkeypatch):
    from app.research_web import service_manager

    home = resident.parent
    project = home / "project"
    project.mkdir()
    config = {
        "project": str(project),
        "node": "/node",
        "web_port": 8088,
        "runtime_port": 3081,
        "private_origin": "https://mini.tail123.ts.net",
    }
    candidate = {"previous": "a" * 40, "target": "b" * 40, "manifest": {"code_commit": "a" * 40}}
    for field in ("old_wheel", "new_wheel"):
        path = resident / "artifacts" / field / "test.whl"
        path.parent.mkdir(parents=True)
        path.write_bytes(field.encode())
        candidate[field] = {"path": str(path), "sha256": controller.digest(path)}
    controller.atomic(resident / "candidate.json", candidate)
    (home / "research-web").mkdir(mode=0o700)
    controller.atomic(home / "research-web/index.json", {"automation_runs": {}})
    (home / "install").mkdir(mode=0o700)
    controller.atomic(home / "install/manifest.json", candidate["manifest"])
    data = home / "research-web/keep.txt"
    data.write_text("research and settings remain")
    events = []
    state = {"sha": candidate["previous"], "active": False, "fail": True, "rollback_fail": False}

    class Manager:
        @contextmanager
        def _installation_start_scope(self):
            events.append("lease_acquired")
            yield "same-lease"
            events.append("lease_released")

        def _service_probes(self):
            return [SimpleNamespace(role="runtime")]

        def _active_research_read_only(self, _):
            return ["active-session"] if state["active"] else []

        def _stop_locked(self):
            assert (resident / "transaction.json").is_file()
            events.append("stop")

        def _start_installed(self, lease, **_):
            assert lease == "same-lease"
            events.append("start:" + state["sha"])
            if state["sha"] == candidate["target"] and state["fail"]:
                raise RuntimeError("injected startup failure")
            if state["sha"] == candidate["previous"] and state["rollback_fail"]:
                raise RuntimeError("injected rollback failure")

        def status(self):
            return {
                "services": {
                    role: {"running": True, "healthy": True, "port": port}
                    for role, port in (("web", 8088), ("runtime", 3081))
                }
            }

    monkeypatch.setattr(service_manager, "WebServiceManager", lambda **_: Manager())
    monkeypatch.setattr(controller, "configured", lambda _: (resident, config))
    monkeypatch.setattr(controller, "environment", lambda *_: None)
    monkeypatch.setattr(controller, "clean", lambda *_: None)
    monkeypatch.setattr(controller, "wait_ports", lambda *_: None)

    def git(_root, *arguments):
        if arguments[:1] == ("switch",):
            state["sha"] = arguments[-1]
            events.append("checkout:" + state["sha"])
        return state["sha"]

    monkeypatch.setattr(controller, "git", git)
    monkeypatch.setattr(
        controller, "run", lambda arguments, **_: events.append("pip:" + arguments[-1])
    )

    class Response:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def read(self, *_):
            return json.dumps(
                {
                    "enabled": True,
                    "revision": state["sha"],
                    "active": state.get("host_active", False),
                }
            ).encode()

    class Opener:
        def open(self, url, **_):
            response = Response()
            if not url.endswith("resident"):
                response.read = lambda *_: b"<!doctype html>"
            return response

    import urllib.request

    monkeypatch.setattr(urllib.request, "build_opener", lambda *_: Opener())
    return home, resident, state, events, candidate, data


def test_candidate_failure_restores_code_wheel_manifest_and_preserves_data(transaction):
    home, root, state, events, candidate, data = transaction
    result = controller.bridge_main(home, "deploy")
    assert result == {"status": "rolled_back", "sha": candidate["previous"]}
    assert state["sha"] == candidate["previous"]
    assert events.count("stop") == 2
    assert "pip:" + candidate["old_wheel"]["path"] in events
    assert evidence.read_json(home / "install/manifest.json") == candidate["manifest"]
    assert not (root / "transaction.json").exists()
    assert evidence.read_json(root / "quarantine.json")["sha"] == candidate["target"]
    assert data.read_text() == "research and settings remain"


def test_active_native_research_never_stops_or_writes_journal(transaction):
    home, root, state, events, *_ = transaction
    state["active"] = True
    assert controller.bridge_main(home, "deploy")["status"] == "deferred"
    assert "stop" not in events
    assert not (root / "transaction.json").exists()


def test_queued_automation_defers_even_when_native_idle(transaction):
    home, _root, _state, events, *_ = transaction
    controller.atomic(
        home / "research-web/index.json", {"automation_runs": {"r": {"research_status": "queued"}}}
    )
    assert controller.bridge_main(home, "deploy")["status"] == "deferred"
    assert "stop" not in events


def test_pending_host_admission_defers_even_when_native_idle(transaction):
    home, root, state, events, *_ = transaction
    state["host_active"] = True
    assert controller.bridge_main(home, "deploy")["status"] == "deferred"
    assert "stop" not in events
    assert not (root / "transaction.json").exists()


def test_failed_recovery_leaves_durable_journal_and_fence(transaction):
    home, root, state, _events, candidate, _ = transaction
    state["rollback_fail"] = True
    controller.atomic(root / "transaction.json", {**candidate, "phase": "switching"})
    with pytest.raises(RuntimeError, match="injected rollback failure"):
        controller.bridge_main(home, "recover")
    assert (root / "transaction.json").exists()
    with pytest.raises(MaintenanceBusy), admission():
        pytest.fail("failed rollback admitted mutations")


def test_interrupted_update_recovers_previous_without_starting_candidate(transaction):
    home, root, state, events, candidate, _ = transaction
    state["sha"] = candidate["target"]
    controller.atomic(root / "transaction.json", {**candidate, "phase": "switching"})
    assert controller.bridge_main(home, "recover")["status"] == "rolled_back"
    assert "start:" + candidate["target"] not in events
    assert state["sha"] == candidate["previous"]


@pytest.fixture
def host_review(tmp_path, monkeypatch):
    from research_workbench_entrypoint.resident import host_metadata

    actual_common = str(tmp_path / "common")
    config = {"source_common": actual_common}
    target = "b" * 40
    blobs = dict(host_metadata.HOST_BLOBS)
    blobs.update({path: "c" * 40 for path in host_metadata.CONTROL_FILES})
    calls = []

    def git(_root, *args):
        calls.append(args)
        if args == ("rev-parse", "--path-format=absolute", "--git-common-dir"):
            return actual_common
        if args[0] == "rev-parse":
            return blobs[args[1].split(":", 1)[1]]
        return ""

    monkeypatch.setattr(controller, "git", git)
    monkeypatch.setattr(controller, "clean", lambda *args: calls.append(("clean", *args)))
    return host_metadata, config, target, blobs, calls


def test_explicit_host_review_binds_approved_blobs_without_expanding_auto_policy(host_review):
    module, config, target, blobs, calls = host_review
    paths = [*module.HOST_BLOBS, *module.CONTROL_FILES, "docs/review.md"]
    result = module.review(Path("fixture"), config, module.PREVIOUS, target, paths)
    assert result["profile"] == module.PROFILE and result["target"] == target
    assert result["blobs"] == blobs
    assert ("merge-base", "--is-ancestor", module.REVIEWED_HOST, target) in calls
    assert not evidence.compatible(paths)


@pytest.mark.parametrize(
    "path", ["requirements/web.lock", "app/research_web/store.py", "unknown.py"]
)
def test_host_review_rejects_unknown_mutations(host_review, path):
    module, config, target, _blobs, _calls = host_review
    with pytest.raises(evidence.UpdateBlocked, match="resident_host_metadata_scope_changed"):
        module.review(Path("fixture"), config, module.PREVIOUS, target, [path])


def test_host_review_rejects_new_host_content_or_wrong_source_common(host_review):
    module, config, target, blobs, _calls = host_review
    blobs[next(iter(module.HOST_BLOBS))] = "d" * 40
    with pytest.raises(evidence.UpdateBlocked, match="resident_host_metadata_content_changed"):
        module.review(Path("fixture"), config, module.PREVIOUS, target, list(module.HOST_BLOBS))
    with pytest.raises(evidence.UpdateBlocked, match="resident_host_metadata_base_mismatch"):
        module.review(Path("fixture"), config, "e" * 40, target, [])
    config["source_common"] = "/another-repository"
    with pytest.raises(evidence.UpdateBlocked, match="resident_host_metadata_base_mismatch"):
        module.review(Path("fixture"), config, module.PREVIOUS, target, [])


@pytest.fixture
def host_upgrade(resident, monkeypatch):
    from research_workbench_entrypoint.resident import host_metadata as h

    home = resident.parent
    target = "b" * 40
    config = {
        "project": str(home / "production"),
        "source_common": str(home / "common"),
        "repository": "owner/repo",
        "gh": "/usr/bin/true",
        "baseline": "a" * 40,
        "artifact_sha256": "f" * 64,
    }
    controller.atomic(resident / "config.json", config)
    (home / "research-web").mkdir(mode=0o700)
    controller.atomic(home / "research-web/index.json", {"sessions": {}, "claw_projects": {}})
    state = {"sha": h.PREVIOUS, "status": "deployed", "latest": target, "qualified": 0}
    reviewed = {"profile": h.PROFILE, "previous": h.PREVIOUS, "target": target, "blobs": {}}
    calls = []
    monkeypatch.setattr(sys, "platform", "darwin")
    monkeypatch.setattr(
        controller, "configured", lambda _: (resident, evidence.read_json(resident / "config.json"))
    )
    monkeypatch.setattr(controller, "environment", lambda *_: None)
    monkeypatch.setattr(h, "review", lambda *_: reviewed)
    monkeypatch.setattr(
        controller,
        "git",
        lambda _root, *args: target if args == ("rev-parse", "FETCH_HEAD") else "",
    )

    class Github:
        def __init__(self, *_):
            pass

        def latest(self):
            return state["latest"]

        def qualify(self, sha):
            assert sha == target
            state["qualified"] += 1
            return {"sha": sha, "head": "c" * 40, "pull_request": 123}

    monkeypatch.setattr(h, "GitHubEvidence", Github)

    def stage(_home, _config, sha, _proof, *, compatibility_profile):
        assert sha == target and compatibility_profile == h.PROFILE
        calls.append("stage")
        return {}

    monkeypatch.setattr(controller, "stage", stage)

    def bridge(_home, _config, operation):
        calls.append(operation)
        if operation == "ensure":
            return {"status": "ready", "sha": state["sha"]}
        if state["status"] == "deployed":
            state["sha"] = target
            controller.atomic(
                resident / "accepted.json",
                {"previous": h.PREVIOUS, "target": target, "compatibility_review": reviewed},
            )
        if state.get("busy_without_sha"):
            return {"status": "deferred", "reason": "resident_busy"}
        return {"status": state["status"], "sha": state["sha"]}

    monkeypatch.setattr(controller, "bridge", bridge)
    return h, home, resident, target, state, config, calls


def test_host_upgrade_reuses_qualified_transaction_then_refreshes_only_baseline(host_upgrade):
    h, home, root, target, state, config, calls = host_upgrade
    assert h.upgrade(home, h.PREVIOUS, target)["status"] == "deployed"
    assert calls == ["ensure", "stage", "deploy", "ensure"]
    assert state["qualified"] == 2
    assert evidence.read_json(root / "config.json") == {**config, "baseline": target}
    audit = evidence.read_json(root / "baseline-reviews" / f"{target}.json")
    assert audit["previous_baseline"] == config["baseline"]
    # Resume after a successful transaction must not stop or deploy a second time.
    calls.clear()
    assert h.upgrade(home, h.PREVIOUS, target)["status"] == "deployed"
    assert calls == ["ensure", "ensure"]


@pytest.mark.parametrize("status", ["deferred", "rolled_back"])
def test_host_upgrade_does_not_refresh_baseline_when_transaction_not_deployed(host_upgrade, status):
    h, home, root, target, state, config, calls = host_upgrade
    state["status"] = status
    assert h.upgrade(home, h.PREVIOUS, target)["status"] == status
    assert evidence.read_json(root / "config.json") == config
    assert not (root / "baseline-reviews").exists()
    assert calls == ["ensure", "stage", "deploy"]


def test_host_upgrade_rejects_master_movement_or_pending_recovery(host_upgrade):
    h, home, root, target, state, config, calls = host_upgrade
    state["latest"] = "d" * 40
    with pytest.raises(evidence.UpdateBlocked, match="resident_master_moved"):
        h.upgrade(home, h.PREVIOUS, target)
    assert "stage" not in calls and "deploy" not in calls
    controller.atomic(root / "transaction.json", {"phase": "switching"})
    with pytest.raises(evidence.UpdateBlocked, match="resident_recovery_required"):
        h.upgrade(home, h.PREVIOUS, target)
    assert evidence.read_json(root / "config.json") == config


def test_host_upgrade_rejects_quarantine_and_no_force_option(host_upgrade):
    h, home, root, target, _state, _config, calls = host_upgrade
    controller.atomic(root / "quarantine.json", {"sha": target})
    with pytest.raises(evidence.UpdateBlocked, match="resident_failed_candidate_requires_retry"):
        h.upgrade(home, h.PREVIOUS, target)
    assert "stage" not in calls
    with pytest.raises(SystemExit):
        controller.main(["upgrade-host-metadata", "--force"])


def test_metadata_shape_is_read_only_and_rejects_non_dictionary_namespaces(resident):
    from research_workbench_entrypoint.resident import host_metadata as h

    path = resident.parent / "research-web/index.json"
    controller.atomic(path, {"sessions": {"original": {}}, "claw_projects": {"keep": {}}})
    before = path.read_bytes()
    assert h.metadata_shape(resident.parent)["claw_projects"] == 1
    assert path.read_bytes() == before
    controller.atomic(
        path,
        {"session_navigation": {"claw": {"revision": True, "pinned": [], "project_order": []}}},
    )
    with pytest.raises(evidence.UpdateBlocked, match="resident_host_metadata_shape_changed"):
        h.metadata_shape(resident.parent)
    controller.atomic(path, {"sessions": {}, "fingpt_projects": []})
    with pytest.raises(evidence.UpdateBlocked, match="resident_host_metadata_shape_changed"):
        h.metadata_shape(resident.parent)


def test_host_review_rejects_dirty_unqualified_control_source(host_review, monkeypatch):
    module, config, target, _blobs, _calls = host_review

    def dirty(*_):
        raise evidence.UpdateBlocked("resident_checkout_changed")

    monkeypatch.setattr(controller, "clean", dirty)
    with pytest.raises(evidence.UpdateBlocked, match="resident_checkout_changed"):
        module.review(Path("fixture"), config, module.PREVIOUS, target, [])


def test_staging_never_builds_wheels_until_explicit_profile_review_passes(resident, monkeypatch):
    from research_workbench_entrypoint.resident import host_metadata as h

    home = resident.parent
    config = {"project": str(home / "production"), "repository": "owner/repo"}
    controller.atomic(
        home / "install/manifest.json", {"status": "installed", "code_commit": h.PREVIOUS}
    )
    calls = []

    def git(_root, *args):
        if args == ("rev-parse", "HEAD"):
            return h.PREVIOUS
        if args == ("rev-parse", "FETCH_HEAD"):
            return "b" * 40
        if args[0] == "diff":
            return "app/research_web/navigation.py"
        return ""

    monkeypatch.setattr(controller, "git", git)
    monkeypatch.setattr(controller, "clean", lambda *_: None)
    monkeypatch.setattr(controller, "build_wheel", lambda *_: calls.append("wheel"))
    with pytest.raises(evidence.UpdateBlocked, match="resident_compatibility_review_required"):
        controller.stage(home, config, "b" * 40, {})
    with pytest.raises(evidence.UpdateBlocked, match="resident_compatibility_profile_unknown"):
        controller.stage(home, config, "b" * 40, {}, compatibility_profile="all-files")

    def reject(*_):
        raise evidence.UpdateBlocked("resident_host_metadata_content_changed")

    monkeypatch.setattr(h, "review", reject)
    with pytest.raises(evidence.UpdateBlocked, match="resident_host_metadata_content_changed"):
        controller.stage(home, config, "b" * 40, {}, compatibility_profile=h.PROFILE)
    assert calls == []
    assert not (resident / "candidate.json").exists()


def test_expected_upgrade_revisions_cannot_be_silently_ignored_by_automatic_tick(resident):
    with pytest.raises(SystemExit):
        controller.main(["tick", "--home", str(resident.parent), "--expected-target", "b" * 40])


def test_busy_bridge_keeps_confirmed_previous_revision_and_deferral_reason(host_upgrade):
    h, home, root, target, state, config, _calls = host_upgrade
    state.update(status="deferred", busy_without_sha=True)
    result = h.upgrade(home, h.PREVIOUS, target)
    assert result["deployed"] == h.PREVIOUS
    assert result["reason"] == "resident_busy"
    assert evidence.read_json(root / "config.json") == config


def test_archive_keeps_checkout_after_long_line(tmp_path, monkeypatch):
    instance, target = github_fixture(tmp_path, monkeypatch)
    body = (
        "git log -1 --format=%H\n"
        + "a" * 40
        + "\n"
        + "x" * 70_000
        + "\ngit log -1 --format=%H\n"
        + "c" * 40
    )
    monkeypatch.setattr(evidence, "run_archive", lambda *_: log_archive(body))
    with pytest.raises(evidence.UpdateBlocked, match="resident_ci_checkout_unverified"):
        instance.qualify(target)


@pytest.mark.parametrize(
    "raw",
    [
        b"not a ZIP",
        log_archive("log")[:-15],
        log_archive(b"\xff"),
        log_archive("log", "wrong.txt"),
        log_archive("log", "../0_checks.txt"),
    ],
)
def test_archive_invalid_data_is_rejected(raw):
    with pytest.raises(evidence.UpdateBlocked, match="resident_ci_archive_invalid"):
        evidence.archive_job_logs(raw, [{"id": 7, "name": "checks"}])


def test_archive_binary_download_retains_timeout_and_bound(monkeypatch):
    def command(argv, **kwargs):
        assert kwargs["timeout"] == 120
        assert "text" not in kwargs
        return subprocess.CompletedProcess(argv, 0, b"x" * 8_000_001, b"")

    monkeypatch.setattr(evidence.subprocess, "run", command)
    with pytest.raises(evidence.UpdateBlocked, match="resident_command_failed"):
        evidence.run_archive(["/gh", "api", "logs"])


@pytest.mark.parametrize("compression", [zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED])
def test_archive_rejects_forged_prefix_length_and_crc(compression):
    prefix = b"a" * 64
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", compression) as archive:
        archive.writestr("0_checks.txt", prefix + b"hidden checkout" * 10)
    raw = bytearray(stream.getvalue())
    crc = binascii.crc32(prefix)
    struct.pack_into("<I", raw, 14, crc)
    struct.pack_into("<I", raw, 22, len(prefix))
    central = raw.index(b"PK\x01\x02")
    struct.pack_into("<I", raw, central + 16, crc)
    struct.pack_into("<I", raw, central + 24, len(prefix))
    with pytest.raises(evidence.UpdateBlocked, match="resident_ci_archive_invalid"):
        evidence.archive_job_logs(bytes(raw), [{"id": 7, "name": "checks"}])


def test_archive_rejects_symbolic_link_member():
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        entry = zipfile.ZipInfo("0_checks.txt")
        entry.create_system = 3
        entry.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(entry, "target")
    with pytest.raises(evidence.UpdateBlocked, match="resident_ci_archive_invalid"):
        evidence.archive_job_logs(stream.getvalue(), [{"id": 7, "name": "checks"}])


def test_fresh_github_metadata_requests_revalidation(monkeypatch, tmp_path):
    seen = []

    def command(argv):
        seen.append(argv)
        return '{"sha":"' + "a" * 40 + '"}'

    monkeypatch.setattr(evidence, "run", command)
    assert evidence.GitHubEvidence(Path("/gh"), "owner/repo", tmp_path).latest() == "a" * 40
    assert seen == [
        ["/gh", "api", "repos/owner/repo/commits/master", "-H", "Cache-Control: no-cache"]
    ]


@pytest.mark.parametrize("second", ["missing", "ambiguous", "matching", "different"])
def test_each_successful_job_requires_its_own_unique_matching_checkout(
    tmp_path, monkeypatch, second
):
    instance, target = github_fixture(tmp_path, monkeypatch)
    original = instance.api

    def api(endpoint):
        if "/jobs?" in endpoint:
            return {
                "jobs": [
                    {"id": 7, "name": "checks", "conclusion": "success", "labels": ["macos-14"]},
                    {"id": 8, "name": "second", "conclusion": "success", "labels": ["macos-14"]},
                ]
            }
        return original(endpoint)

    body = "git log -1 --format=%H\n" + "a" * 40 + "\n"
    other = {
        "missing": "complete but no checkout\n",
        "matching": body,
        "ambiguous": body + "git log -1 --format=%H\n" + "c" * 40 + "\n",
        "different": "git log -1 --format=%H\n" + "c" * 40 + "\n",
    }[second]
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("0_checks.txt", body)
        archive.writestr("1_second.txt", other)
    monkeypatch.setattr(instance, "api", api)
    monkeypatch.setattr(evidence, "run_archive", lambda *_: stream.getvalue())
    if second == "matching":
        assert instance.qualify(target)["sha"] == target
    else:
        with pytest.raises(evidence.UpdateBlocked, match="resident_ci_checkout_unverified"):
            instance.qualify(target)


def test_archive_accepts_complete_large_ci_log_without_losing_checkout():
    body = "x" * 8_045_256 + "\ngit log -1 --format=%H\n" + "a" * 40
    assert evidence.archive_job_logs(log_archive(body), [{"id": 7, "name": "checks"}]) == {7: body}


def test_archive_rejects_log_above_new_fixed_capacity():
    with pytest.raises(evidence.UpdateBlocked, match="resident_ci_archive_invalid"):
        evidence.archive_job_logs(log_archive("x" * 16_000_001), [{"id": 7, "name": "checks"}])


def test_verified_pr244_sized_job_retains_full_tail_and_bound():
    from research_workbench_entrypoint.resident import maintenance_evidence as maintenance

    # The real PR244 job is 16,527,303 bytes; checkout facts may be at its tail.
    tail = "\ngit log -1 --format=%H\n" + "c" * 40 + "\n"
    body = "x" * (16_527_303 - len(tail)) + tail
    assert maintenance.archive_job_logs(log_archive(body), [{"id": 7, "name": "checks"}])[7] == body
    with pytest.raises(evidence.UpdateBlocked, match="resident_ci_archive_invalid"):
        maintenance.archive_job_logs(
            log_archive("x" * (20_000_000 + 1)), [{"id": 7, "name": "checks"}]
        )


def test_business_index_reader_accepts_large_owned_json_without_relaxing_metadata(tmp_path):
    from research_workbench_entrypoint.resident import maintenance_evidence as maintenance

    path = tmp_path / "index.json"
    path.write_text(json.dumps({"sessions": {}, "padding": "x" * 20_000_000}))
    with pytest.raises(evidence.UpdateBlocked):
        evidence.read_json(path)
    assert maintenance.read_business_index(path)["sessions"] == {}
    with path.open("wb") as stream:
        stream.truncate(64 * 1024 * 1024 + 1)
    with pytest.raises(evidence.UpdateBlocked, match="business_index_invalid"):
        maintenance.read_business_index(path)


def test_unfinished_gateway_relocation_blocks_native_maintenance(resident):
    run = resident.parent / "server/run"
    run.mkdir(parents=True)
    (run / "gateway-source-rehome.json").symlink_to(run / "missing")
    with pytest.raises(evidence.UpdateBlocked, match="gateway_source_recovery_required"):
        controller.configured(resident.parent)


@pytest.fixture
def reviewed_evidence(tmp_path, monkeypatch):
    from research_workbench_entrypoint.resident import maintenance_evidence as maintenance

    legacy, target = github_fixture(tmp_path, monkeypatch)
    reader = maintenance.ReviewedGitHubEvidence(Path("/gh"), "owner/repo", legacy.common)
    head, merge_checkout = "a" * 40, "c" * 40
    branch = "codex/reviewed-upgrade"
    passed = {"status": "completed", "conclusion": "success"}
    runs, job_sets, logs = {}, {}, {}
    trees = {target: "same", merge_checkout: "same"}

    def add_run(workflow, commit, event, steps, number, *, labels=()):
        branch_name = branch if event == "pull_request" else "master"
        checkout = merge_checkout if event == "pull_request" else target
        run = dict(
            passed,
            id=number,
            run_attempt=2,
            path=f".github/workflows/{workflow}",
            head_sha=commit,
            event=event,
            head_branch=branch_name,
            pull_requests=[],
        )
        runs[workflow, commit, event] = [run]
        jobs = [
            dict(
                passed,
                id=number * 10 + index,
                name=name,
                run_id=number,
                run_attempt=2,
                head_sha=commit,
                labels=list(labels),
                steps=[dict(passed, name=step) for step in ("Checkout", *required)],
            )
            for index, (name, required) in enumerate(steps.items())
        ]
        job_sets[number] = jobs
        git = "/opt/homebrew/bin/git" if "macos-15" in labels else "/usr/bin/git"
        logs[number] = {
            name: (
                "2026-12-01T00:00:00Z ##[group]Run actions/checkout@v4\n"
                + (
                    f"2026-12-01T00:00:01Z [command]{git} checkout "
                    "--progress --force refs/remotes/pull/123/merge\n"
                    if event == "pull_request"
                    else ""
                )
                + f"2026-12-01T00:00:02Z [command]{git} log -1 --format=%H\n"
                + f"2026-12-01T00:00:03Z {checkout}\n"
                + "2026-12-01T00:00:04Z ##[group]Run next step\n"
            )
            for name in steps
        }
        return run

    constraints, checks, bootstrap = maintenance.WORKFLOWS
    add_run(constraints, head, "pull_request", {"check": ("Enforce project constraints",)}, 1)
    full = add_run(checks, target, "push", maintenance._FULL_STEPS, 2)
    add_run(bootstrap, head, "pull_request", maintenance._BOOTSTRAP_STEPS, 3, labels=["macos-15"])

    def api(endpoint):
        if endpoint.startswith("pulls/"):
            return {**legacy.api(endpoint), "head": {"sha": head, "ref": branch}}
        if endpoint.startswith("git/commits/"):
            return {"tree": {"sha": trees[endpoint.rsplit("/", 1)[-1]]}}
        if endpoint.startswith("actions/workflows/"):
            workflow, query = endpoint.removeprefix("actions/workflows/").split("/runs?")
            params = parse_qs(query)
            return {
                "workflow_runs": runs.get((workflow, params["head_sha"][0], params["event"][0]), [])
            }
        prefix, run, label, attempt, jobs = endpoint.rsplit("/", 4)
        assert (prefix, label, attempt, jobs) == (
            "actions/runs",
            "attempts",
            "2",
            "jobs?per_page=100",
        )
        job_records = job_sets[int(run)]
        return {"total_count": len(job_records), "jobs": job_records}

    def download(argv):
        path = argv[2].split("/")
        assert path[3:5] == ["actions", "runs"]
        assert path[-3:] == ["attempts", "2", "logs"]
        stream = io.BytesIO()
        with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
            for index, (name, body) in enumerate(logs[int(path[5])].items()):
                archive.writestr(f"{index}_{name}.txt", body)
        return stream.getvalue()

    monkeypatch.setattr(reader, "api", api)
    monkeypatch.setattr(maintenance, "run_archive", download)
    return SimpleNamespace(
        reader=reader,
        target=target,
        head=head,
        full=full,
        runs=runs,
        jobs=job_sets,
        logs=logs,
        trees=trees,
        add_run=add_run,
        bootstrap=bootstrap,
        bootstrap_steps=maintenance._BOOTSTRAP_STEPS,
    )


def test_reviewed_evidence_binds_full_master_and_reuses_same_pr_bootstrap(reviewed_evidence):
    f = reviewed_evidence
    proof = f.reader.qualify(f.target)
    assert proof["sha"] == f.target and proof["head"] == f.head and proof["pull_request"] == 123
    constraints, checks, bootstrap = proof["ci"]
    assert constraints["checkout"] == bootstrap["checkout"] == "c" * 40
    assert checks["event"] == "push" and checks["branch"] == "master"
    assert checks["checkout"] == checks["head_sha"] == f.target
    assert checks["attempt"] == 2
    assert set(checks["jobs"]) == {
        "scope",
        "checks",
        "contracts-primary",
        "contracts-secondary",
        "contracts-tertiary",
        "contracts-quaternary",
    }


@pytest.mark.parametrize(
    ("case", "code"),
    [
        ("targeted_pr", "resident_ci_missing"),
        ("dispatch", "resident_ci_missing"),
        ("other_branch", "resident_ci_missing"),
        ("other_commit", "resident_ci_missing"),
        ("wrong_workflow", "resident_ci_missing"),
        ("latest_failed", "resident_ci_pending_or_failed"),
        ("missing_lane", "resident_ci_jobs_incomplete"),
        ("stale_job_attempt", "resident_ci_job_unverified"),
        ("skipped_contract", "resident_ci_steps_incomplete"),
        ("wrong_checkout", "resident_ci_checkout_mismatch"),
        ("forged_later_step", "resident_ci_checkout_unverified"),
        ("wrong_constraints_pr", "resident_ci_pr_checkout_unverified"),
        ("checkout_advice_only", "resident_ci_pr_checkout_unverified"),
        ("checkout_ref_in_later_step", "resident_ci_pr_checkout_unverified"),
        ("wrong_constraints_tree", "resident_ci_tree_mismatch"),
        ("wrong_review", "resident_reviewed_delivery_missing"),
    ],
)
def test_reviewed_evidence_rejects_incomplete_or_mismatched_proof(reviewed_evidence, case, code):
    f = reviewed_evidence
    if case == "targeted_pr":
        f.full.update(event="pull_request")
    elif case == "dispatch":
        f.full.update(event="workflow_dispatch")
    elif case == "other_branch":
        f.full.update(head_branch="testing")
    elif case == "other_commit":
        f.full.update(head_sha=f.head)
    elif case == "wrong_workflow":
        f.full.update(path=".github/workflows/other.yml")
    elif case == "latest_failed":
        matching = next(items for items in f.runs.values() if items == [f.full])
        matching.append(dict(f.full, id=99, conclusion="failure"))
    elif case == "missing_lane":
        f.jobs[2].pop()
    elif case == "stale_job_attempt":
        f.jobs[2][0].update(run_attempt=1)
    elif case == "skipped_contract":
        primary = next(job for job in f.jobs[2] if job["name"] == "contracts-primary")
        next(
            step for step in primary["steps"] if step["name"] == "Run Research Web Python contracts"
        ).update(conclusion="skipped")
    elif case == "wrong_checkout":
        f.logs[2] = {name: body.replace(f.target, f.head) for name, body in f.logs[2].items()}
    elif case == "forged_later_step":
        body = f.logs[2]["checks"]
        f.logs[2]["checks"] = "\n".join(
            [*body.splitlines()[:1], *body.splitlines()[-1:], *body.splitlines()[1:-1]]
        )
    elif case == "wrong_constraints_pr":
        f.logs[1]["check"] = f.logs[1]["check"].replace("pull/123/merge", "pull/999/merge")
    elif case == "checkout_advice_only":
        f.logs[1]["check"] = f.logs[1]["check"].replace(
            "[command]/usr/bin/git checkout --progress --force refs/remotes/pull/123/merge",
            "Note: switching to 'refs/remotes/pull/123/merge'.",
        )
    elif case == "checkout_ref_in_later_step":
        start, checkout, *remaining = f.logs[1]["check"].splitlines()
        f.logs[1]["check"] = "\n".join([start, *remaining, checkout])
    elif case == "wrong_constraints_tree":
        f.trees["c" * 40] = "different"
    elif case == "wrong_review":
        review = f.reader.common / "leon-engineering/git-safety/reviews/task.json"
        review.write_text(json.dumps({"status": "PASS", "reviewedCommit": f.target}))
    with pytest.raises(evidence.UpdateBlocked, match=code):
        f.reader.qualify(f.target)


@pytest.mark.parametrize("event", ["push", "workflow_dispatch"])
def test_reviewed_evidence_bootstrap_fallback_requires_exact_mac_job(reviewed_evidence, event):
    f = reviewed_evidence
    f.logs[3]["Clean Web install (macos-15)"] = f.logs[3]["Clean Web install (macos-15)"].replace(
        "c" * 40, "d" * 40
    )
    f.trees["d" * 40] = "different"
    f.add_run(f.bootstrap, f.target, event, f.bootstrap_steps, 4, labels=["macos-14"])
    with pytest.raises(evidence.UpdateBlocked, match="resident_macos_ci_missing"):
        f.reader.qualify(f.target)
    f.jobs[4][0]["labels"] = ["macos-15"]
    assert f.reader.qualify(f.target)["ci"][-1]["event"] == event
