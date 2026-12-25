"""Report Workflow API, runtime delegation, scheduling, and migration contracts."""

from __future__ import annotations

import asyncio
import hashlib
import json
import sys
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from reportlab.pdfgen.canvas import Canvas

from app.research_web import report_workflow_routes as routes
from app.research_web.credential_backend import (
    CredentialBackendError,
    SystemKeyringBackend,
    default_credential_backend,
)
from app.research_web.main import create_app
from app.research_web.report_workflows import ReportWorkflowService
from app.research_web.report_workflows import collaboration_acl as acl
from app.research_web.report_workflows import delivery_plans as plans
from app.research_web.report_workflows import migration as migration_module
from app.research_web.report_workflows import runtime as runtime_module
from app.research_web.report_workflows.external_harness import ExternalHarnessCoordinator
from app.research_web.report_workflows.models import (
    WorkbookRefreshResult,
    WorkflowError,
)
from app.research_web.report_workflows.owner import resolve_primary_owner
from app.research_web.report_workflows.runtime import ReportWorkflowRuntime
from app.research_web.service import ResearchService
from app.research_web.store import Store, StoreError


@pytest.fixture(autouse=True)
def isolated_keyring(monkeypatch):
    """Own every synthetic secret in memory; never consult the host keyring."""
    import keyring

    values = {}
    # Offline report fixtures must never import the host Office bridge: importing
    # xlwings alone installs an atexit callback that enumerates real Excel apps.
    monkeypatch.setitem(sys.modules, "xlwings", None)
    monkeypatch.delenv("RESEARCH_CREDENTIAL_HOME", raising=False)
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
    return values


def test_report_fixture_credentials_are_memory_only(isolated_keyring):
    backend = default_credential_backend()
    assert isinstance(backend, SystemKeyringBackend)
    assert backend.get_password("report-fixture", "account") is None
    backend.set_password("report-fixture", "account", "fixture-only-value")
    assert isolated_keyring == {("report-fixture", "account"): "fixture-only-value"}
    assert backend.get_password("report-fixture", "account") == "fixture-only-value"
    backend.delete_password("report-fixture", "account")
    assert isolated_keyring == {}


def test_unavailable_system_keyring_still_fails_closed(monkeypatch):
    import keyring

    def unavailable(*_args):
        raise RuntimeError("fixture-unavailable-private-detail")

    monkeypatch.setattr(keyring, "get_password", unavailable)
    with pytest.raises(CredentialBackendError, match="^credential_store_unavailable$"):
        default_credential_backend().get_password("report-fixture", "account")


class NativeFixture:
    def __init__(self) -> None:
        self.calls: list[tuple[str, dict]] = []

    async def rpc(self, method, payload):
        self.calls.append((method, payload))
        if method == "host.describe":
            return {"version": "fixture", "provider": "fixture", "cwd": None}
        if method == "credentials.describe":
            return {"credentials": {"RESEARCH_DSH_API_KEY": {"configured": True}}}
        if method == "session.list":
            return {"items": []}
        if method == "subagent.list":
            return {"entries": []}
        if method == "skill.list":
            return {"skills": [{"name": "report-production-workflow"}]}
        return {"accepted": True}

    async def history(self, sid):
        return []

    async def close(self):
        return None

    async def frames(self, channel):
        yield {"type": "connected", "channel": channel}
        await asyncio.Event().wait()


class MissingExcelProvider:
    provider_id = "wind_excel"

    @staticmethod
    def readiness():
        return {"ready": False, "code": "xlwings_missing"}


class AvailableExcelProvider:
    provider_id = "ifind_excel"

    @staticmethod
    def readiness():
        return {"ready": True, "code": None}


def _xlsx(path: Path, formula: str = "WSS(A1)") -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr(
            "xl/workbook.xml",
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="Sheet1" sheetId="1" r:id="rId1"/></sheets></workbook>',
        )
        archive.writestr(
            "xl/_rels/workbook.xml.rels",
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
            'Target="worksheets/sheet1.xml"/></Relationships>',
        )
        archive.writestr(
            "xl/worksheets/sheet1.xml",
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            f'<sheetData><row><c r="A1"><f>{formula}</f><v>1</v></c></row></sheetData>'
            "</worksheet>",
        )


def _manifest(workflow_id="weekly-report"):
    return {
        "workflow_id": workflow_id,
        "name": "每周报告",
        "description": "使用固定底稿与模板生成报告",
        "version": 1,
        "providers": [{"provider": "wind_excel", "required": True}],
        "workbook_policies": [
            {
                "workbook": "workbooks/source.xlsx",
                "providers": [{"provider": "wind_excel", "required": True}],
                "required_cells": ["Sheet1!A1"],
            }
        ],
        "blocks": [{"id": "summary", "title": "摘要", "kind": "narrative", "required": True}],
        "delivery": {
            "formats": ["docx", "html", "xlsx"],
            "required_artifacts": [],
        },
    }


@pytest.fixture
def api(tmp_path: Path):
    native = NativeFixture()
    service = ResearchService(native, Store(tmp_path / "state"))
    with TestClient(create_app(service)) as client:
        service.connected = {"mux", "host"}
        yield client, service, native


def _create_version(client: TestClient, tmp_path: Path, workflow_id="weekly-report"):
    created = client.post("/api/research/report-workflows", json=_manifest(workflow_id))
    assert created.status_code == 201, created.text
    workbook = tmp_path / "source.xlsx"
    _xlsx(workbook)
    response = client.post(
        f"/api/research/report-workflows/{workflow_id}/resources",
        data={"path": "workbooks/source.xlsx"},
        files={"file": ("source.xlsx", workbook.read_bytes())},
    )
    assert response.status_code == 201, response.text
    version = client.post(f"/api/research/report-workflows/{workflow_id}/versions")
    assert version.status_code == 201, version.text
    return version.json()


def _record_successful_manual_run(service, workflow_id: str, version: int = 1) -> None:
    run_id = f"manual-pass-{workflow_id}"
    service.report_workflows.runtime._new_run(run_id, workflow_id, version, "manual", "completed")
    service.report_workflows.runtime._update_run(run_id, delivery_status="complete")


def test_report_workflow_api_coexists_with_capability_workflows(api, tmp_path):
    client, service, _ = api
    assert service.report_studio.scheduler_task is None
    assert service.report_workflows.runtime.scheduler_task is not None
    assert client.get("/api/research/workflows").status_code == 200
    version = _create_version(client, tmp_path)
    assert version["version"] == 1
    assert client.get("/api/research/report-workflows").json()["items"][0]["id"] == "weekly-report"
    assert (
        client.post("/api/research/report-workflows/weekly-report/versions/1/publish").status_code
        == 200
    )
    detail = client.get("/api/research/report-workflows/weekly-report").json()
    assert detail["current_version"] == 1
    assert detail["status"] == "enabled"
    resources = client.get(
        "/api/research/report-workflows/weekly-report/versions/1/resources"
    ).json()["items"]
    resource = next(item for item in resources if item["path"] == "workbooks/source.xlsx")
    downloaded = client.get(
        "/api/research/report-workflows/weekly-report/versions/1/resources/workbooks/source.xlsx"
    )
    assert downloaded.content and resource["sha256"]
    assert (
        client.post("/api/research/report-workflows/weekly-report/disable").json()["status"]
        == "disabled"
    )
    assert (
        client.post("/api/research/report-workflows/weekly-report/versions/1/rollback").status_code
        == 200
    )
    copied = client.post(
        "/api/research/report-workflows/weekly-report/copy",
        json={"id": "weekly-report-copy", "name": "每周报告副本", "version": 1},
    )
    assert copied.status_code == 201 and copied.json()["status"] == "draft"
    changed = _manifest("weekly-report-copy")
    changed["name"] = "每周报告副本二"
    edited = client.patch(
        "/api/research/report-workflows/weekly-report-copy/draft",
        json={
            "manifest": changed,
            "workflow": {
                "steps": [
                    {
                        "id": "refresh",
                        "type": "workbook_refresh",
                        "tool": "workbook_refresh",
                    }
                ]
            },
        },
    )
    assert edited.status_code == 200 and edited.json()["name"] == "每周报告副本二"
    changed["name"] = ""
    invalid = client.patch(
        "/api/research/report-workflows/weekly-report-copy/draft",
        json={"manifest": changed},
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "invalid_manifest"


def test_weekly_upgrade_is_explicit_unpublished_and_keeps_original_version(api, tmp_path):
    client, service, _ = api
    _create_version(client, tmp_path, "huaan-etf-weekly")
    assert (
        client.post(
            "/api/research/report-workflows/huaan-etf-weekly/versions/1/publish"
        ).status_code
        == 200
    )
    endpoint = "/api/research/report-workflows/huaan-etf-weekly/weekly-production/prepare"
    assert client.post(endpoint).status_code == 409
    service.report_owner_authorizer = lambda: {
        "id": "test-primary",
        "role": "admin",
        "enabled": True,
    }
    response = client.post(endpoint)
    assert response.status_code == 200, response.text
    detail = response.json()
    assert detail["current_version"] == 1
    assert detail["weekly_production"]["enabled"] is False
    assert detail["weekly_production"]["prepared_version"] == 2
    old = service.report_workflows.catalog.manifest("huaan-etf-weekly", 1)
    new = service.report_workflows.catalog.manifest("huaan-etf-weekly", 2)
    assert old.weekly_production is None
    assert new.weekly_production.policy_id == "huaan-etf-weekly-v1"
    assert new.minimum_subagents == 0
    assert new.schedule.weekday == 4 and new.schedule.hour == 15 and new.schedule.minute == 30
    assert new.schedule.enabled is False
    assert (
        client.post("/api/research/report-workflows/another/weekly-production/prepare").status_code
        == 409
    )


def test_provider_probe_is_safe_and_missing_xlwings_blocks_run(api, tmp_path, monkeypatch):
    client, service, native = api

    def deterministic_readiness(provider, timeout_seconds, cancellation_event=None):
        del timeout_seconds, cancellation_event
        readiness = provider.readiness()
        return {
            "status": "ready" if readiness["ready"] else "blocked",
            "code": readiness["code"],
        }

    from app.research_web.report_workflows import workbook as workbook_module

    monkeypatch.setattr(workbook_module, "_run_provider_readiness", deterministic_readiness)
    _create_version(client, tmp_path)
    client.post("/api/research/report-workflows/weekly-report/versions/1/publish")
    service.report_workflows.refresh.providers["wind_excel"] = MissingExcelProvider()
    service.report_workflows.refresh.providers["ifind_excel"] = AvailableExcelProvider()
    providers = client.get("/api/research/report-workflows/providers").json()["items"]
    wind = next(item for item in providers if item["id"] == "wind_excel")
    ifind = next(item for item in providers if item["id"] == "ifind_excel")
    assert wind == {
        "id": "wind_excel",
        "ready": False,
        "integration_state": "blocked_dependency",
        "health": "untested",
        "code": "xlwings_missing",
    }
    assert ifind == {
        "id": "ifind_excel",
        "ready": False,
        "integration_state": "ready",
        "health": "untested",
        "code": "needs_probe",
    }
    probe = client.post(
        "/api/research/report-workflows/providers/wind_excel/probe",
        headers={"Idempotency-Key": "probe-one"},
    )
    assert probe.status_code == 200
    assert probe.json()["ready"] is False
    unverified = client.post(
        "/api/research/report-workflows/providers/ifind_excel/probe",
        headers={"Idempotency-Key": "probe-ifind"},
    )
    assert unverified.status_code == 200
    assert unverified.json()["ready"] is False
    assert unverified.json()["health"] == "unverified"
    assert unverified.json()["code"] == "provider_health_unverified"
    run = client.post("/api/research/report-workflows/weekly-report/runs")
    assert run.status_code == 202
    # The run advances on a background worker; a loaded full suite can take
    # longer than the previous 0.5-second polling window.
    for _ in range(500):
        value = client.get(f"/api/research/report-runs/{run.json()['id']}").json()
        if value["status"] == "blocked_data":
            break
        import time

        time.sleep(0.01)
    assert value["status"] == "blocked_data"
    assert value["failure_code"] in {"provider_not_ready", "xlwings_missing"}
    assert value["session_id"] is None
    assert not any(method == "session.prompt" for method, _ in native.calls)
    assert service.report_workflows.runtime.tasks == {}


def test_refresh_success_delegates_once_to_claw_and_locks_version(api, tmp_path, monkeypatch):
    client, service, _ = api
    _create_version(client, tmp_path)
    client.post("/api/research/report-workflows/weekly-report/versions/1/publish")

    def ready(run_id, workbook, **kwargs):
        run_root = service.report_workflows.runtime.run_path(run_id)
        output = run_root / workbook
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_bytes((tmp_path / "source.xlsx").read_bytes())
        manifest = run_root / "refresh-manifests" / ("a" * 64 + ".json")
        manifest.parent.mkdir()
        manifest.write_text(json.dumps({"status": "ready", "output_sha256": "a" * 64}))
        return WorkbookRefreshResult(
            status="ready", manifest_path=f"refresh-manifests/{manifest.name}"
        )

    monkeypatch.setattr(service.report_workflows.catalog, "refresh_workbook", ready)
    sent = []

    async def fake_create(mode="fingpt", title=None):
        row = service.store.create(mode, title or "report")
        row["created"] = True
        service.store.save()
        return service.summary(row)

    async def fake_send(sid, text, key, **kwargs):
        sent.append((sid, text, key, kwargs))
        return {"accepted": True}

    monkeypatch.setattr(service, "create", fake_create)
    monkeypatch.setattr(service, "send", fake_send)
    monkeypatch.setattr(service.report_workflows.runtime, "_wait_for_delivery", lambda run_id: None)
    run = client.post("/api/research/report-workflows/weekly-report/runs").json()
    for _ in range(50):
        value = client.get(f"/api/research/report-runs/{run['id']}").json()
        if value["status"] == "running":
            break
        import time

        time.sleep(0.01)
    assert value["version"] == 1
    assert value["status"] == "running"
    assert value["session_id"]
    assert len(sent) == 1 and sent[0][3]["capability_id"] == "report-production-workflow"
    session = service.store.session(value["session_id"])
    assert session["report_workflow"]["workflow_id"] == "weekly-report"
    assert session["report_workflow"]["version"] == 1
    run_context = json.loads(
        (
            service.store.directory(value["session_id"]) / "inputs/report-workflow/run-context.json"
        ).read_text()
    )
    assert run_context["dataset_snapshot_sha256"] == value["dataset_snapshot_sha256"]
    assert len(run_context["dataset_snapshot_sha256"]) == 64
    assert "outputs/report_payload.json" in sent[0][1]
    public = service.report_workflows.runtime.public_run(
        {
            "nested": {
                "items": [
                    {
                        "manifest_path": str(tmp_path / "private" / "manifest.json"),
                        "source_path": str(tmp_path / "private" / "source.xlsx"),
                        "url": "/api/research/sessions/session-id/files/artifact-id",
                    }
                ]
            }
        }
    )
    assert public == {
        "nested": {
            "items": [
                {
                    "manifest_path": "private-file",
                    "url": "/api/research/sessions/session-id/files/artifact-id",
                }
            ]
        }
    }
    assert str(tmp_path) not in json.dumps(value, ensure_ascii=False)
    assert str(tmp_path) not in service.report_workflows.catalog.index.read_text()


def test_terminal_claw_payload_is_always_projected_before_delivery_is_accepted(
    api, tmp_path, monkeypatch
):
    client, service, _ = api
    _create_version(client, tmp_path)
    client.post("/api/research/report-workflows/weekly-report/versions/1/publish")
    runtime = service.report_workflows.runtime
    runtime._new_run("projection-run", "weekly-report", 1, "manual", "running")
    runtime._update_run("projection-run", session_id="session-one")
    projected = []

    async def detail(_sid):
        return {
            "status": "completed",
            "can_cancel": False,
            "approvals": [],
            "delivery": {
                "status": "completed",
                "files": [{"id": "report.docx", "format": "docx"}],
                "missing_formats": [],
            },
        }

    async def project(store, sid, formats):
        projected.append((store, sid, formats))
        return {"status": "completed", "files": ["outputs/report.docx"]}

    async def immediate_sleep(_seconds):
        return None

    monkeypatch.setattr(service, "detail", detail)
    monkeypatch.setattr(runtime_module, "render_report_payload", project)
    monkeypatch.setattr(runtime_module.asyncio, "sleep", immediate_sleep)

    asyncio.run(runtime._wait_for_delivery("projection-run"))

    run = runtime._run("projection-run")
    assert projected and projected[0][1:] == (
        "session-one",
        ["docx", "html", "xlsx"],
    )
    assert run["status"] == "completed"
    assert run["delivery_status"] == "complete"
    assert run["projection_status"] == "completed"


def test_delivery_requires_declared_real_subagents(api, tmp_path, monkeypatch):
    client, service, _ = api
    manifest = _manifest()
    manifest["minimum_subagents"] = 2
    created = client.post("/api/research/report-workflows", json=manifest)
    assert created.status_code == 201
    workbook = tmp_path / "source.xlsx"
    _xlsx(workbook)
    client.post(
        "/api/research/report-workflows/weekly-report/resources",
        data={"path": "workbooks/source.xlsx"},
        files={"file": ("source.xlsx", workbook.read_bytes())},
    )
    client.post("/api/research/report-workflows/weekly-report/versions")
    client.post("/api/research/report-workflows/weekly-report/versions/1/publish")
    runtime = service.report_workflows.runtime
    runtime._new_run("subagent-run", "weekly-report", 1, "manual", "running")
    runtime._update_run("subagent-run", session_id="session-one")

    async def detail(_sid):
        return {
            "status": "completed",
            "can_cancel": False,
            "approvals": [],
            "subagents": [{"id": "only-one", "status": "completed"}],
            "delivery": {
                "status": "completed",
                "files": [{"id": "report.docx", "format": "docx"}],
                "missing_formats": [],
            },
        }

    async def immediate_sleep(_seconds):
        return None

    async def project(_store, _sid, _formats):
        return {"status": "completed", "files": ["outputs/report.docx"]}

    monkeypatch.setattr(service, "detail", detail)
    monkeypatch.setattr(runtime_module, "render_report_payload", project)
    monkeypatch.setattr(runtime_module.asyncio, "sleep", immediate_sleep)

    asyncio.run(runtime._wait_for_delivery("subagent-run"))

    run = runtime._run("subagent-run")
    assert run["status"] == "delivery_incomplete"
    assert run["delivery_status"] == "incomplete"
    assert run["subagents"] == [{"id": "only-one", "status": "completed"}]
    assert run["missing"] == ["subagents:2"]


def test_delivery_retry_consumes_late_payload_without_starting_another_claw_session(
    api, tmp_path, monkeypatch
):
    client, service, _ = api
    _create_version(client, tmp_path)
    client.post("/api/research/report-workflows/weekly-report/versions/1/publish")
    runtime = service.report_workflows.runtime
    session = service.store.create("claw", "late report payload")
    output = service.store.directory(session["id"]) / "outputs" / "report_payload.json"
    output.write_text(
        json.dumps(
            {
                "title": "迟到的真实报告",
                "as_of": "2026-09-07",
                "sections": [{"id": "summary", "title": "摘要", "content": "已完成。"}],
            },
            ensure_ascii=False,
        )
    )
    runtime._new_run("late-payload-run", "weekly-report", 1, "manual", "delivery_incomplete")
    runtime._update_run(
        "late-payload-run",
        session_id=session["id"],
        dataset_snapshot_sha256="a" * 64,
        projection_attempted_at=123,
        projection_status="missing_payload",
        delivery_status="incomplete",
    )
    resumed = asyncio.Event()

    async def resume(run_id):
        assert run_id == "late-payload-run"
        resumed.set()

    async def reject_new_session(*_args, **_kwargs):
        raise AssertionError("late payload must not create another Claw session")

    monkeypatch.setattr(runtime, "_resume_delivery", resume)
    monkeypatch.setattr(service, "create", reject_new_session)

    result = asyncio.run(runtime.retry("late-payload-run"))
    asyncio.run(asyncio.sleep(0))

    assert result["status"] == "validating"
    assert result["session_id"] == session["id"]
    assert result["projection_attempted_at"] is None
    assert result["projection_status"] is None
    assert resumed.is_set()


def test_schedule_is_shanghai_non_reentrant_and_catches_up_once(api, tmp_path):
    client, service, _ = api
    _create_version(client, tmp_path)
    client.post("/api/research/report-workflows/weekly-report/versions/1/publish")
    _record_successful_manual_run(service, "weekly-report")
    now = datetime(2026, 9, 6, 4, 0, tzinfo=UTC)
    saved = client.put(
        "/api/research/report-workflows/weekly-report/schedule",
        json={"kind": "weekly", "enabled": True, "weekday": 6, "hour": 11, "minute": 0},
    )
    assert saved.status_code == 200
    service.report_workflows.runtime._set_schedule_due_for_test(
        "weekly-report", now - timedelta(days=14)
    )
    service.report_workflows.runtime._new_run("overlap", "weekly-report", 1, "manual", "running")
    asyncio.run(service.report_workflows.runtime.tick(now))
    runs = service.report_workflows.runtime.runs("weekly-report")
    assert sum(item["trigger"] == "schedule" for item in runs) == 1
    assert (
        next(item for item in runs if item["trigger"] == "schedule")["status"] == "skipped_overlap"
    )
    assert (
        service.report_workflows.runtime.schedule("weekly-report")["next_run_at"] > now.isoformat()
    )


def test_schedule_cannot_be_enabled_before_successful_manual_delivery(api, tmp_path):
    client, _, _ = api
    _create_version(client, tmp_path)
    client.post("/api/research/report-workflows/weekly-report/versions/1/publish")

    response = client.put(
        "/api/research/report-workflows/weekly-report/schedule",
        json={"kind": "weekly", "enabled": True, "weekday": 6, "hour": 11, "minute": 0},
    )

    assert response.status_code == 409
    assert response.json()["error"]["code"] == "manual_run_required"


def test_scheduler_isolates_disabled_workflow_and_continues_due_items(api, tmp_path, monkeypatch):
    client, service, _ = api
    for workflow_id in ("disabled-report", "ready-report"):
        _create_version(client, tmp_path, workflow_id)
        client.post(f"/api/research/report-workflows/{workflow_id}/versions/1/publish")
        _record_successful_manual_run(service, workflow_id)
        client.put(
            f"/api/research/report-workflows/{workflow_id}/schedule",
            json={
                "kind": "weekly",
                "enabled": True,
                "weekday": 6,
                "hour": 11,
                "minute": 0,
            },
        )
    client.post("/api/research/report-workflows/disabled-report/disable")
    now = datetime(2026, 9, 6, 4, 0, tzinfo=UTC)
    for workflow_id in ("disabled-report", "ready-report"):
        service.report_workflows.runtime._set_schedule_due_for_test(
            workflow_id, now - timedelta(days=7)
        )
    called = []

    async def start_run(workflow_id, **kwargs):
        if workflow_id == "disabled-report":
            raise WorkflowError("Workflow 已停用", "workflow_disabled", 409)
        called.append((workflow_id, kwargs))
        return {"id": "scheduled"}

    monkeypatch.setattr(service.report_workflows.runtime, "start_run", start_run)
    asyncio.run(service.report_workflows.runtime.tick(now))

    assert called == [("ready-report", {"trigger": "schedule"})]
    failed_schedule = service.report_workflows.runtime.schedule("disabled-report")
    assert failed_schedule["last_error_code"] == "workflow_disabled"
    assert failed_schedule["enabled"] is False
    assert service.report_workflows.runtime.schedule("ready-report")["last_error_code"] is None


def test_scheduler_isolates_malformed_and_unexpected_failures(api, tmp_path, monkeypatch):
    client, service, _ = api
    for workflow_id in ("malformed-report", "error-report", "later-report"):
        _create_version(client, tmp_path, workflow_id)
        client.post(f"/api/research/report-workflows/{workflow_id}/versions/1/publish")
        _record_successful_manual_run(service, workflow_id)
        client.put(
            f"/api/research/report-workflows/{workflow_id}/schedule",
            json={
                "kind": "weekly",
                "enabled": True,
                "weekday": 6,
                "hour": 11,
                "minute": 0,
            },
        )
    now = datetime(2026, 9, 6, 4, 0, tzinfo=UTC)
    for workflow_id in ("error-report", "later-report"):
        service.report_workflows.runtime._set_schedule_due_for_test(
            workflow_id, now - timedelta(days=7)
        )
    with service.report_workflows.catalog._exclusive():
        malformed = service.report_workflows.catalog._row("malformed-report")["schedule"]
        malformed["next_run_at"] = "not-a-date"
        service.report_workflows.catalog._save()
    called = []

    async def start_run(workflow_id, **kwargs):
        if workflow_id == "error-report":
            raise RuntimeError("private provider detail")
        called.append((workflow_id, kwargs))
        return {"id": "scheduled"}

    monkeypatch.setattr(service.report_workflows.runtime, "start_run", start_run)
    asyncio.run(service.report_workflows.runtime.tick(now))

    assert called == [("later-report", {"trigger": "schedule"})]
    malformed = service.report_workflows.runtime.schedule("malformed-report")
    assert malformed["last_error_code"] == "schedule_invalid"
    assert malformed["enabled"] is False
    failed = service.report_workflows.runtime.schedule("error-report")
    assert failed["last_error_code"] == "schedule_trigger_failed"
    assert "private provider detail" not in json.dumps(failed)


def test_migration_is_dry_run_idempotent_and_keeps_ai_blocked(api, tmp_path):
    client, service, _ = api
    source = tmp_path / "report_projects"
    for name in ("华安ETF周报", "创业板50周报", "华安ETF投资风向标"):
        folder = source / name
        (folder / "templates").mkdir(parents=True)
        (folder / "data").mkdir()
        (folder / "project.yaml").write_text(f"name: {name}\n")
        (folder / "config").mkdir()
        (folder / "config" / "report_config.yaml").write_text(
            "placeholders:\n  market_summary:\n    title: 市场概览\n    type: paragraph\n"
            "charts:\n  performance:\n    title: 市场表现图\n"
        )
        (folder / "templates" / ("deck.pptx" if "风向标" in name else "report.docx")).write_bytes(
            b"template"
        )
        _xlsx(folder / "data" / "source.xlsx", formula="1+1")
    ai = source / "AI周报" / "templates"
    ai.mkdir(parents=True)
    (ai / "report.docx").write_bytes(b"draft")
    primary_history = source / "华安ETF周报" / "generated"
    primary_history.mkdir()
    (primary_history / "weekly.pdf").write_bytes(b"historical-weekly")
    duplicate_root = source / "华安ETF周报 2"
    duplicate = duplicate_root / "templates"
    duplicate.mkdir(parents=True)
    (duplicate / "report.docx").write_bytes(b"different")
    (duplicate_root / "data").mkdir()
    (duplicate_root / "data" / "same.xlsx").write_bytes(
        (source / "华安ETF周报" / "data" / "source.xlsx").read_bytes()
    )
    (duplicate_root / "generated").mkdir()
    (duplicate_root / "generated" / "weekly.pdf").write_bytes(b"conflicting-history")
    (duplicate_root / "outputs").mkdir()
    (duplicate_root / "outputs" / "weekly-copy.pdf").write_bytes(b"historical-weekly")
    (duplicate_root / "runs" / "run-001").mkdir(parents=True)
    (duplicate_root / "runs" / "run-001" / "report.docx").write_bytes(b"historical-run")
    (duplicate_root / ".preview-cache").mkdir()
    (duplicate_root / ".preview-cache" / "large-preview.png").write_bytes(b"preview-only")
    preview_cache = source / "华安ETF周报" / ".preview-cache"
    preview_cache.mkdir()
    (preview_cache / "generated.png").write_bytes(b"cache-only")

    dry = service.report_workflows.migration.migrate(source, dry_run=True)
    assert dry["project_count"] == 4
    assert dry["source"] == "legacy-report-projects"
    huaan_dry = next(item for item in dry["projects"] if item["id"] == "huaan-etf-weekly")
    assert huaan_dry["resource_count"] == 4
    assert huaan_dry["history_count"] == 2
    assert dry["resource_count"] == len(dry["accepted"])
    assert dry["history_count"] == 2
    assert not any(
        part in item["path"].split("/")
        for item in dry["accepted"]
        for part in ("generated", "runs", "jobs", "outputs", ".preview-cache")
    )
    assert any(item["reason"] == "historical_path_content_conflict" for item in dry["quarantined"])
    assert str(tmp_path) not in json.dumps(dry, ensure_ascii=False)
    assert not client.get("/api/research/report-workflows").json()["items"]
    applied = service.report_workflows.migration.migrate(source, dry_run=False)
    again = service.report_workflows.migration.migrate(source, dry_run=False)
    assert applied["project_count"] == again["project_count"] == 4
    assert {item["migration_status"] for item in again["projects"]} == {"already_present"}
    items = client.get("/api/research/report-workflows").json()["items"]
    assert {item["id"] for item in items} == {
        "huaan-etf-weekly",
        "chinext-50-weekly",
        "huaan-etf-compass",
        "ai-weekly",
    }
    assert next(item for item in items if item["id"] == "ai-weekly")["status"] == "needs_attention"
    migrated = client.get("/api/research/report-workflows/huaan-etf-weekly").json()
    blocks = migrated["versions"][0]["manifest"]["blocks"]
    assert [(item["title"], item["kind"]) for item in blocks] == [
        ("市场概览", "narrative"),
        ("市场表现图", "chart"),
    ]
    assert any(item["reason"] == "path_content_conflict" for item in applied["quarantined"])
    assert not any(".preview-cache" in item["path"] for item in applied["accepted"])
    assert str(tmp_path) not in json.dumps(applied, ensure_ascii=False)
    assert str(tmp_path) not in json.dumps(migrated, ensure_ascii=False)
    assert str(tmp_path) not in service.report_workflows.catalog.index.read_text()
    assert source.exists()

    new_history = source / "华安ETF周报" / "generated" / "new.pdf"
    new_history.write_bytes(b"new-history")
    history_update = service.report_workflows.migration.migrate(source, dry_run=False)
    history_project = next(
        item for item in history_update["projects"] if item["id"] == "huaan-etf-weekly"
    )
    assert history_project["migration_status"] == "history_updated"
    migrated = client.get("/api/research/report-workflows/huaan-etf-weekly").json()
    assert any(item["path"] == "generated/new.pdf" for item in migrated["historical_artifacts"])
    assert migrated["migration"]["history_sha256"] == history_project["history_sha256"]
    stable = service.report_workflows.migration.migrate(source, dry_run=False)
    stable_project = next(item for item in stable["projects"] if item["id"] == "huaan-etf-weekly")
    assert stable_project["migration_status"] == "already_present"

    (source / "华安ETF周报" / "templates" / "report.docx").write_bytes(b"changed-template")
    conflict = service.report_workflows.migration.migrate(source, dry_run=False)
    project = next(item for item in conflict["projects"] if item["id"] == "huaan-etf-weekly")
    assert project["migration_status"] == "conflict"
    assert project["status"] == "needs_attention"
    assert any(
        item.get("workflow_id") == "huaan-etf-weekly" and item["reason"] == "source_hash_conflict"
        for item in conflict["quarantined"]
    )
    assert not any(item.get("workflow_id") == "huaan-etf-weekly" for item in conflict["accepted"])
    detail = client.get("/api/research/report-workflows/huaan-etf-weekly").json()
    assert detail["status"] == "needs_attention"


def test_migrated_chinext_v2_excludes_mislabeled_wind_workbook(api, tmp_path):
    client, service, _ = api
    source = tmp_path / "report_projects"
    folder = source / "创业板50周报"
    (folder / "templates").mkdir(parents=True)
    (folder / "data").mkdir()
    (folder / "config").mkdir()
    (folder / "project.yaml").write_text("name: 创业板50周报\n")
    (folder / "config" / "report_config.yaml").write_text(
        "placeholders:\n  market:\n    title: 市场概览\n    type: paragraph\n"
    )
    (folder / "templates" / "report.docx").write_bytes(b"template")
    _xlsx(folder / "data" / "创业板50周报（Wind版）.xlsx", formula='THS_HQ("x")')
    _xlsx(folder / "data" / "创业板50周报（iFind版）.xlsx", formula='THS_HQ("x")')

    service.report_workflows.migration.migrate(source, dry_run=False)
    upgraded = service.report_workflows.migration.upgrade_all_v2()

    assert upgraded == {"upgraded": ["chinext-50-weekly"], "unchanged": []}
    detail = client.get("/api/research/report-workflows/chinext-50-weekly").json()
    assert detail["current_version"] == 2
    manifest = detail["versions"][-1]["manifest"]
    assert [item["workbook"] for item in manifest["workbook_policies"]] == [
        "workbooks/创业板50周报（iFind版）.xlsx"
    ]
    assert manifest["workbook_policies"][0]["timeout_seconds"] == 180
    assert manifest["delivery"]["primary_workbook"] == ("workbooks/创业板50周报（iFind版）.xlsx")
    assert manifest["minimum_subagents"] == 2
    assert manifest["excluded_workbooks"] == ["workbooks/创业板50周报（Wind版）.xlsx"]
    assert any(item["path"] == "mappings/resource-status.yaml" for item in manifest["resources"])
    assert service.report_workflows.migration.upgrade_all_v2() == {
        "upgraded": [],
        "unchanged": ["chinext-50-weekly"],
    }


def test_migrated_huaan_excludes_pre_refresh_backup_workbook(api, tmp_path):
    client, service, _ = api
    source = tmp_path / "report_projects"
    folder = source / "华安ETF周报"
    (folder / "templates").mkdir(parents=True)
    (folder / "data").mkdir()
    (folder / "config").mkdir()
    (folder / "project.yaml").write_text(
        "name: 华安ETF周报\nactive_excel_workbook: 周报数据.xlsx\n"
        "excel_refresh:\n  provider: wind_excel\n"
    )
    (folder / "config" / "report_config.yaml").write_text(
        "placeholders:\n  market:\n    title: 市场概览\n    type: paragraph\n"
    )
    (folder / "templates" / "report.docx").write_bytes(b"template")
    _xlsx(folder / "data" / "周报数据.xlsx", formula='WSS("x")')
    _xlsx(folder / "data" / "周报图表.before_excel_update.xlsx", formula='WSS("x")')

    service.report_workflows.migration.migrate(source, dry_run=False)
    service.report_workflows.migration.upgrade_all_v2()

    detail = client.get("/api/research/report-workflows/huaan-etf-weekly").json()
    manifest = detail["versions"][-1]["manifest"]
    assert manifest["excluded_workbooks"] == ["workbooks/周报图表.before_excel_update.xlsx"]
    assert [item["workbook"] for item in manifest["workbook_policies"]] == [
        "workbooks/周报数据.xlsx"
    ]


def test_migration_rejects_project_and_duplicate_directory_symlinks(api, tmp_path):
    _, service, _ = api
    source = tmp_path / "report_projects"
    primary = source / "华安ETF周报"
    (primary / "templates").mkdir(parents=True)
    (primary / "project.yaml").write_text("name: 华安ETF周报\n")
    (primary / "templates" / "report.docx").write_bytes(b"safe-template")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.docx").write_bytes(b"outside-secret")
    (source / "创业板50周报").symlink_to(outside, target_is_directory=True)
    (source / "华安ETF周报 2").symlink_to(outside, target_is_directory=True)
    (primary / "linked-assets").symlink_to(outside, target_is_directory=True)

    report = service.report_workflows.migration.migrate(source, dry_run=True)

    assert report["project_count"] == 1
    assert any(
        item["path"] == "创业板50周报" and item["reason"] == "unsafe_project_directory"
        for item in report["rejected"]
    )
    assert any(item["reason"] == "unsafe_duplicate_directory" for item in report["quarantined"])
    assert not any(
        item["sha256"] == migration_module._sha256(outside / "secret.docx")
        for item in report["accepted"]
    )


def test_migration_fails_closed_when_source_changes_after_scan(api, tmp_path, monkeypatch):
    _, service, _ = api
    source = tmp_path / "report_projects"
    folder = source / "华安ETF周报"
    (folder / "templates").mkdir(parents=True)
    (folder / "project.yaml").write_text("name: 华安ETF周报\n")
    template = folder / "templates" / "report.docx"
    template.write_bytes(b"scanned-content")
    original_sha256 = migration_module._sha256
    changed = False

    def race(path):
        nonlocal changed
        digest = original_sha256(path)
        if path == template and not changed:
            changed = True
            path.write_bytes(b"changed-after-scan")
        return digest

    monkeypatch.setattr(migration_module, "_sha256", race)
    with pytest.raises(WorkflowError) as caught:
        service.report_workflows.migration.migrate(source, dry_run=False)

    assert caught.value.code == "migration_source_changed"
    assert service.report_workflows.list() == []


def test_migration_rejects_symlink_source(api, tmp_path):
    _, service, _ = api
    actual = tmp_path / "actual"
    actual.mkdir()
    linked = tmp_path / "linked"
    linked.symlink_to(actual, target_is_directory=True)
    with pytest.raises(WorkflowError) as caught:
        service.report_workflows.migration.migrate(linked)
    assert getattr(caught.value, "code", None) == "migration_source_invalid"


def test_migration_api_uses_configured_source_not_request_path(api, tmp_path, monkeypatch):
    client, _, _ = api
    configured = tmp_path / "configured" / "report_projects"
    configured.mkdir(parents=True)
    monkeypatch.setenv("RESEARCH_REPORT_MIGRATION_SOURCE", str(configured))
    response = client.post(
        "/api/research/report-workflows/migrations",
        params={"dry_run": "true", "source": str(tmp_path / "private")},
    )
    assert response.status_code == 200, response.text
    assert response.json()["source"] == "legacy-report-projects"
    assert str(tmp_path) not in response.text


def test_migration_prefers_already_managed_report_projects(api, tmp_path, monkeypatch):
    client, service, _ = api
    monkeypatch.delenv("RESEARCH_REPORT_MIGRATION_SOURCE", raising=False)
    managed = service.store.root / "report-projects"
    assets = managed / "chinext-50-weekly" / "versions" / "1" / "assets"
    (assets / "templates").mkdir(parents=True)
    (assets / "data").mkdir()
    (assets / "project.yaml").write_text("name: 创业板50周报\n")
    (assets / "templates" / "report.docx").write_bytes(b"managed-template")
    _xlsx(assets / "data" / "source.xlsx", formula="1+1")
    history = managed / "chinext-50-weekly" / "history"
    history.mkdir(parents=True)
    (history / "old-report.pdf").write_bytes(b"managed-history")

    dry = client.post("/api/research/report-workflows/migrations?dry_run=true")
    assert dry.status_code == 200, dry.text
    assert dry.json()["source"] == "managed-report-projects"
    assert dry.json()["project_count"] == 1
    assert client.get("/api/research/report-workflows").json()["items"] == []

    applied = client.post("/api/research/report-workflows/migrations?dry_run=false")
    assert applied.status_code == 200, applied.text
    assert applied.json()["source"] == "managed-report-projects"
    detail = client.get("/api/research/report-workflows/chinext-50-weekly").json()
    assert detail["name"] == "创业板50周报"
    assert detail["status"] == "enabled"
    assert any(item["path"].endswith("old-report.pdf") for item in detail["historical_artifacts"])
    assert not list(service.store.root.glob("report-workflow-migration-*"))


def test_operations_include_versioned_report_workflow_runs(api):
    client, service, _ = api
    service.report_workflows.runtime._new_run(
        "versioned-run", "weekly-report", 3, "schedule", "completed"
    )
    service.report_workflows.runtime._update_run(
        "versioned-run",
        refresh_manifests=["refresh-manifests/" + "a" * 64 + ".json"],
        dataset_snapshot="snapshots/report-data.json",
        subagents=[{"id": "agent-1", "status": "completed"}],
        artifacts=[{"name": "report.docx", "size": 4096}],
    )
    response = client.get("/api/research/operations/summary?range=today")
    assert response.status_code == 200, response.text
    reports = response.json()["reports"]
    assert reports["runs"] == 1
    assert reports["outcomes"] == {"completed": 1}
    assert reports["excel_refreshes"] == 1
    assert reports["dataset_snapshots"] == 1
    assert reports["subagents"] == 1
    assert reports["artifact_bytes"] == 4096
    assert reports["projects"] == [{"project_id": "weekly-report", "runs": 1}]
    storage_ids = {
        item["id"] for item in client.get("/api/research/operations/storage").json()["categories"]
    }
    assert "report_workflows" in storage_ids


def test_refresh_manifest_route_flattens_per_workbook_entries(api, monkeypatch):
    client, service, _ = api
    service.report_workflows.runtime._new_run(
        "multi-workbook-run", "weekly-report", 1, "manual", "blocked_data"
    )
    monkeypatch.setattr(
        service.report_workflows.catalog,
        "read_refresh_manifest",
        lambda run_id: {
            "status": "multiple",
            "workbooks": [
                {"workbook": "workbooks/wind.xlsx", "status": "ready"},
                {"workbook": "workbooks/ifind.xlsx", "status": "blocked"},
            ],
        },
    )

    response = client.get("/api/research/report-runs/multi-workbook-run/refresh-manifests")

    assert response.status_code == 200
    assert [item["workbook"] for item in response.json()["items"]] == [
        "workbooks/wind.xlsx",
        "workbooks/ifind.xlsx",
    ]


def test_refresh_cancellation_waits_for_bounded_worker_cleanup(api, monkeypatch):
    _, service, _ = api
    started = threading.Event()
    stopped = threading.Event()

    def refresh(*args, **kwargs):
        started.set()
        cancellation = kwargs["cancellation_event"]
        assert cancellation.wait(timeout=2)
        stopped.set()
        return WorkbookRefreshResult(status="blocked", code="refresh_cancelled")

    monkeypatch.setattr(service.report_workflows.catalog, "refresh_workbook", refresh)

    async def scenario():
        pending = asyncio.create_task(
            service.report_workflows.runtime._refresh_workbook("run-id", "workbooks/source.xlsx")
        )
        assert await asyncio.to_thread(started.wait, 1)
        pending.cancel()
        with pytest.raises(asyncio.CancelledError):
            await pending
        assert stopped.is_set()

    asyncio.run(scenario())


def _open_editor_copy(api, tmp_path):
    from io import BytesIO

    from docx import Document

    client, _, _ = api
    project = "/api/research/report-workflows/weekly-report"
    assert client.post("/api/research/report-workflows", json=_manifest()).status_code == 201
    book = tmp_path / "source.xlsx"
    _xlsx(book)
    doc = Document()
    title = doc.add_heading("原稿", level=1)
    title._p.set("{http://schemas.microsoft.com/office/word/2010/wordml}paraId", "00000001")
    doc.add_paragraph("第二节")
    stream = BytesIO()
    doc.save(stream)
    raw = stream.getvalue()
    for name, data in [
        ("templates/report_template.docx", raw),
        ("workbooks/source.xlsx", book.read_bytes()),
    ]:
        response = client.post(
            project + "/resources", data={"path": name}, files={"file": (Path(name).name, data)}
        )
        assert response.status_code == 201, response.text
    assert client.post(project + "/versions").status_code == 201
    assert client.post(project + "/versions/1/publish").is_success
    response = client.post(project + "/editor", json={"period": "第一期"})
    assert response.status_code == 201, response.text
    run = response.json()
    assert client.post(project + "/editor", json={"period": "第一期"}).json()["id"] == run["id"]
    route = "/api/research/report-runs/" + run["id"]
    url = route + "/editor/report.docx"
    opened = client.get(url).json()
    return client, project, run, route, url, opened, raw, doc, book


@pytest.fixture
def report_mcp(api):
    origin = "http://127.0.0.1:8088"
    client = TestClient(
        api[0].app,
        client=("127.0.0.1", 40000),
        base_url=origin,
        headers={"Origin": origin, "X-RWB-Report-Grant": "12345678-1234-1234-1234-123456789012"},
    )
    yield client
    client.close()


def test_editor_agent_targets_one_version_and_rejects_late_results(api, tmp_path, report_mcp):
    client, _, _, route, url, opened, *_ = _open_editor_copy(api, tmp_path)
    first, second = opened["items"]
    change = {"revision": opened["revision"], "edits": [{"id": second["id"], "value": "涨幅 2%"}]}
    assert client.patch(url, json=change).is_success
    version = client.get(url).json()["revision"]
    grant = "12345678-1234-1234-1234-123456789012"
    body = {
        "revision": version,
        "object_id": second["id"],
        "instruction": "精简",
        "grant_id": grant,
    }
    task = client.post(url + "/agent", json=body).json()
    assert client.post(url + "/agent", json=body).status_code == 409
    queue = "/api/research/report-runs/editor/agent-tasks"
    assert client.get(queue, params={"grant_id": grant}).status_code == 403
    assert report_mcp.get(queue, params={"grant_id": "webhook"}).status_code == 403
    assigned = report_mcp.get(queue, params={"grant_id": grant}).json()["task"]
    assert assigned["original"] == "涨幅 2%" and assigned["task_id"] == task["task_id"]
    assert first["value"] not in json.dumps(assigned, ensure_ascii=False)
    result = {"task_id": task["task_id"], "grant_id": grant, "value": "上涨 2%"}
    target = route + "/agent-result"
    assert client.post(target, json={**result, "grant_id": "webhook"}).status_code == 409
    assert client.post(target, json=result).status_code == 403
    assert (
        report_mcp.post(target, json=result, headers={"Sec-Fetch-Mode": "cors"}).status_code == 403
    )
    assert (
        report_mcp.post(target, json=result, headers={"X-RWB-Report-Grant": ""}).status_code == 403
    )
    assert (
        report_mcp.post(target, json=result, headers={"X-RWB-Report-Grant": "a" * 36}).status_code
        == 403
    )
    assert report_mcp.post(target, json={**result, "value": "上涨 3%"}).status_code == 422
    assert report_mcp.post(target, json={**result, "object_id": first["id"]}).status_code == 422
    assert report_mcp.post(target, json=result).is_success
    assert report_mcp.post(target, json=result).status_code == 409
    revised = client.get(url).json()
    assert [item["value"] for item in revised["items"]] == ["原稿", "上涨 2%"]
    history = revised["run"]["editor"]["versions"]["report.docx"]
    assert len(history) == 3 and history[-1]["origin"] == "harness"
    assert client.post(url + "/agent", json=body).status_code == 409
    body["revision"] = revised["revision"]
    task_id = client.post(url + "/agent", json=body).json()["task_id"]
    assert client.delete(route + "/agent-tasks/" + task_id).is_success
    assert report_mcp.post(target, json={**result, "task_id": task_id}).status_code == 409
    task_id = client.post(url + "/agent", json=body).json()["task_id"]
    assert client.patch(url, json={**change, "revision": revised["revision"]}).is_success
    assert report_mcp.post(target, json={**result, "task_id": task_id}).status_code == 409
    assert client.get(url).json()["items"][1]["value"] == "涨幅 2%"

    negative = {"id": second["id"], "value": "本周收益率为－2.5%"}
    revision = client.get(url).json()["revision"]
    assert client.patch(url, json={"revision": revision, "edits": [negative]}).is_success
    body["revision"] = client.get(url).json()["revision"]
    task_id = client.post(url + "/agent", json=body).json()["task_id"]
    unsigned = {**result, "task_id": task_id, "value": "本周收益率 2.5%"}
    assert (
        report_mcp.post(target, json=unsigned).json()["error"]["code"] == "report_numbers_changed"
    )
    assert report_mcp.post(target, json={**unsigned, "value": "本周收益率－2.5%"}).is_success


def test_editor_webhook_cancel_while_waiting(api, tmp_path, monkeypatch):
    import httpx

    client, project, _, route, url, opened, *_ = _open_editor_copy(api, tmp_path)
    target = "https://agent.example.test/edit"
    schedule = {
        "kind": "manual",
        "enabled": False,
        "dispatch_mode": "webhook",
        "webhook_url": target,
    }
    assert client.put(project + "/schedule", json=schedule).is_success
    hook = client.get(url).json()["webhook"]
    assignment = {
        "revision": opened["revision"],
        "object_id": opened["items"][0]["id"],
        "grant_id": "webhook",
        "instruction": "缩写",
        "webhook_id": hook["id"],
    }
    assert (
        client.post(url + "/agent", json={**assignment, "webhook_id": "a" * 64}).status_code == 409
    )
    task_id = client.post(url + "/agent", json=assignment).json()["task_id"]

    def delayed(transport, request):
        assert str(request.url) == target
        payload = json.loads(request.content)["report_edit"]
        assert payload["original"] == "原稿" and payload["task_id"] == task_id
        assert client.delete(route + "/agent-tasks/" + task_id).is_success
        return httpx.Response(200, json={"task_id": task_id, "value": "迟到"})

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", delayed)
    result = client.post(route + "/agent-result", json={"grant_id": "webhook", "task_id": task_id})
    assert result.status_code == 409
    assert client.get(url).json()["revision"] == opened["revision"]

    def timeout(transport, request):
        raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", timeout)
    task_id = client.post(url + "/agent", json=assignment).json()["task_id"]
    result = client.post(route + "/agent-result", json={"grant_id": "webhook", "task_id": task_id})
    assert result.status_code == 502
    assert "assignment" not in client.get(url).json()["run"]["editor"]
    assert client.get(url).json()["revision"] == opened["revision"]


def test_editor_roundtrip_review_and_period_inheritance(api, tmp_path, report_mcp):
    """Web edits must survive Office uploads and stale reviews must never lock another draft."""
    from io import BytesIO

    from docx import Document

    client, project, run, route, url, opened, raw, doc, book = _open_editor_copy(api, tmp_path)
    base = opened["revision"]
    change = {
        "revision": base,
        "edits": [
            {
                "id": opened["items"][0]["id"],
                "value": "网页稿",
                "bold": True,
                "size": 16,
                "after": 6,
            }
        ],
    }
    assert client.patch(url, json=change).is_success
    assert client.patch(url, json=change).status_code == 409
    latest = client.get(url).json()["revision"]
    doc.paragraphs[0].text = "本机稿"
    doc.paragraphs[1].text = "本机修订"
    stream = BytesIO()
    doc.save(stream)
    upload = {"file": ("report.docx", stream.getvalue())}
    fields = {"revision": latest, "base": base}
    result = client.post(url + "/office", data=fields, files=upload)
    assert result.json()["conflicts"][0]["web"] == "网页稿"
    fields["resolutions"] = json.dumps({opened["items"][0]["id"]: "web"})
    assert client.post(url + "/office", data=fields, files=upload).is_success
    merged = client.get(url).json()
    merged_doc = Document(BytesIO(client.get(url + "/versions/" + merged["revision"]).content))
    assert merged_doc.paragraphs[0].runs[0].bold is True
    assert merged_doc.paragraphs[0].runs[0].font.size.pt == 16
    assert merged_doc.paragraphs[0].paragraph_format.space_after.pt == 6
    assert [v["value"] for v in merged["items"]] == ["网页稿", "本机修订"]
    assert client.get(url + "/versions/" + base).content == raw
    versions = {
        name: edits[-1]["sha"] for name, edits in merged["run"]["editor"]["versions"].items()
    }
    assignment = {
        "revision": merged["revision"],
        "object_id": merged["items"][0]["id"],
        "grant_id": "12345678-1234-1234-1234-123456789012",
        "instruction": "缩写",
    }
    task_id = client.post(url + "/agent", json=assignment).json()["task_id"]
    first = client.post(route + "/editor/submit", json=versions).json()
    assert client.post(url + "/agent", json=assignment).status_code == 409
    assert (
        report_mcp.post(
            route + "/agent-result",
            json={"grant_id": assignment["grant_id"], "task_id": task_id, "value": "迟到"},
        ).status_code
        == 409
    )
    assert client.post(
        route + "/review",
        json={"decision": "reject", "notes": "检查数据", "expected_updated_at": first["updated"]},
    ).is_success
    second = client.post(route + "/editor/submit", json=versions).json()
    approval = {"decision": "approve", "expected_updated_at": first["updated"]}
    assert client.post(route + "/review", json=approval).status_code == 409
    approval["expected_updated_at"] = second["updated"]
    assert client.post(route + "/review", json=approval).is_success
    assert client.post(url + "/agent", json=assignment).status_code == 409
    assert client.patch(url, json=change).status_code == 409
    next_run = client.post(
        project + "/editor", json={"period": "第二期", "source": run["id"]}
    ).json()
    assert next_run["id"] != run["id"]
    assert next_run["editor"]["versions"]["report.docx"][0]["sha"] == merged["revision"]
    assert client.get(url + "/versions/" + base).content == raw

    next_route = "/api/research/report-runs/" + next_run["id"]
    book_url = next_route + "/editor/source.xlsx"
    original = client.get(book_url).json()["revision"]
    _xlsx(book, formula="WSS(B1)")
    fields = {"revision": original, "base": original}
    uploaded = client.post(
        book_url + "/office", data=fields, files={"file": ("source.xlsx", book.read_bytes())}
    )
    assert uploaded.is_success
    fields["revision"] = client.get(book_url).json()["revision"]
    _xlsx(book)
    stale = client.post(
        book_url + "/office", data=fields, files={"file": ("source.xlsx", book.read_bytes())}
    )
    assert stale.status_code == 409
    assert client.get(book_url).json()["items"][0]["formula"] == "WSS(B1)"

    # A legend in the chart cache must be reviewed even when all paragraphs are filled.
    worksheet = tmp_path / "legend.xlsx"
    _xlsx(worksheet)
    with zipfile.ZipFile(worksheet, "a") as archive:
        archive.writestr(
            "xl/charts/chart1.xml",
            '<chartSpace xmlns="http://schemas.openxmlformats.org/drawingml/2006/chart">'
            '<ser><tx><strRef><strCache><pt idx="0"><v>{{报告期}}</v></pt></strCache>'
            "</strRef></tx></ser><ser><tx><v>{{系列名称}}</v></tx></ser></chartSpace>",
        )
    response = client.post(
        next_route + "/editor/legend.xlsx/office",
        data={"revision": "new", "base": "new"},
        files={"file": ("legend.xlsx", worksheet.read_bytes())},
    )
    assert response.is_success
    latest_versions = {
        name: edits[-1]["sha"]
        for name, edits in response.json()["run"]["editor"]["versions"].items()
    }
    blocked = client.post(next_route + "/editor/submit", json=latest_versions)
    assert blocked.status_code == 409 and "legend.xlsx 还有 2 处" in blocked.text


def test_editor_cancelled_run_does_not_block_next_assignment(api, tmp_path, report_mcp):
    client, project, run, route, url, opened, *_ = _open_editor_copy(api, tmp_path)
    versions = {k: v[-1]["sha"] for k, v in run["editor"]["versions"].items()}
    first = client.post(route + "/editor/submit", json=versions).json()
    assert client.post(
        route + "/review",
        json={"decision": "reject", "notes": "修订", "expected_updated_at": first["updated"]},
    ).is_success
    grant = "12345678-1234-1234-1234-123456789012"
    body = {
        "grant_id": grant,
        "instruction": "修改",
        "revision": opened["revision"],
        "object_id": opened["items"][0]["id"],
    }
    assert client.post(url + "/agent", json=body).is_success
    cancelled = client.post(route + "/cancel")
    assert cancelled.is_success and "assignment" not in cancelled.json()["editor"]
    edit = {"id": body["object_id"], "value": "迟到的网页修改"}
    assert (
        client.patch(url, json={"revision": opened["revision"], "edits": [edit]}).status_code == 409
    )
    assert client.post(route + "/editor/submit", json=versions).status_code == 409
    later = client.post(project + "/editor", json={"period": "另一期"}).json()
    later_url = "/api/research/report-runs/" + later["id"] + "/editor/report.docx/agent"
    assert client.post(later_url, json=body).is_success
    task = report_mcp.get(
        "/api/research/report-runs/editor/agent-tasks", params={"grant_id": grant}
    )
    assert task.json()["task"]["run_id"] == later["id"]


def test_editor_rejects_moved_positions_in_native_copies():
    """Identical coordinates or paragraph counts do not prove object identity."""
    from io import BytesIO

    from docx import Document
    from docx.shared import RGBColor
    from openpyxl import Workbook

    from app.research_web.report_workflows.models import WorkflowError
    from app.research_web.report_workflows.office_edits import OfficeDocument

    def snapshot(name, document):
        buffer = BytesIO()
        document.save(buffer)
        return OfficeDocument(name, buffer.getvalue())

    def check_shift(name, document, edit, rearrange):
        original = snapshot(name, document)
        latest = snapshot(name, document)
        edit(latest)
        rearrange(document)
        local = snapshot(name, document)
        with pytest.raises(WorkflowError) as error:
            local.merge_web(original, latest, {})
        assert error.value.code == "object_moved"

    def shift_paragraphs(document):
        # Simulate an insertion at the top and a deletion at the end.
        for paragraph, text in zip(document.paragraphs, ("新增", "甲", "乙"), strict=True):
            paragraph.text = text

    def shift_rows(workbook):
        workbook.active.insert_rows(1)
        workbook.active["A1"] = "新增"

    word = Document()
    for text in ("甲", "乙", "丙"):
        word.add_paragraph(text)
    check_shift(
        "draft.docx",
        word,
        lambda model: model.change("word/document.xml:p2", "乙", bold=True),
        shift_paragraphs,
    )
    book = Workbook()
    book.active.append(["甲", 100])
    book.active.append(["乙", 100])
    check_shift(
        "data.xlsx",
        book,
        lambda model: model.change("xl/worksheets/sheet1.xml:B2", "120"),
        shift_rows,
    )

    def replace_last_paragraph(document):
        document.paragraphs[0].insert_paragraph_before("新增")
        last = document.paragraphs[-1]._p
        last.getparent().remove(last)

    repeated = Document()
    for color in ("FF0000", "0000FF", "00FF00"):
        run = repeated.add_paragraph("待填").runs[0]
        run.font.color.rgb = RGBColor.from_string(color)
    check_shift(
        "draft.docx",
        repeated,
        lambda model: model.change("word/document.xml:p2", "待填", bold=True),
        replace_last_paragraph,
    )

    def replace_last_row(workbook):
        sheet = workbook.active
        sheet.insert_rows(1)
        sheet.delete_rows(4)
        sheet["A1"] = sheet["B1"] = 100

    records = Workbook()
    for record_id in (101, 102, 103):
        records.active.append([record_id, 100])
    check_shift(
        "data.xlsx",
        records,
        lambda model: model.change("xl/worksheets/sheet1.xml:B2", "120"),
        replace_last_row,
    )

    def rewrite_paragraphs(document):
        replace_last_paragraph(document)
        document.paragraphs[1].text = "甲修订"
        document.paragraphs[2].text = "乙修订"

    rewritten = Document()
    for text in ("甲", "乙", "丙"):
        rewritten.add_paragraph(text)
    check_shift(
        "draft.docx",
        rewritten,
        lambda model: model.change("word/document.xml:p2", "网页乙", bold=True),
        rewrite_paragraphs,
    )

    # Excel can recalculate a record ID without changing the formula itself.
    def cached_ids(first):
        data = BytesIO()
        with zipfile.ZipFile(data, "w") as output:
            for name, content in original_book.parts.items():
                if name == "xl/worksheets/sheet1.xml":
                    for value in range(first, first + 3):
                        content = content.replace(b"</f><v></v>", f"</f><v>{value}</v>".encode(), 1)
                output.writestr(name, content)
        return OfficeDocument("data.xlsx", data.getvalue())

    formulas = Workbook()
    for _ in range(3):
        formulas.active.append(["=INDEX(IDs!A:A,ROW())", 100])
    original_book = snapshot("data.xlsx", formulas)
    base, web, native = cached_ids(101), cached_ids(101), cached_ids(100)
    target = "xl/worksheets/sheet1.xml:B2"
    web.change(target, "120")
    with pytest.raises(WorkflowError) as error:
        native.merge_web(base, web, {})
    assert error.value.code == "object_moved"

    def relabel_shifted(document):
        replace_last_paragraph(document)
        document.paragraphs[1].runs[0].text = "乙"
        document.paragraphs[2].runs[0].text = "乙修订"

    relabeled = Document()
    for text, color in zip(("甲", "乙", "丙"), ("FF0000", "0000FF", "00FF00"), strict=True):
        relabeled.add_paragraph(text).runs[0].font.color.rgb = RGBColor.from_string(color)
    check_shift(
        "draft.docx",
        relabeled,
        lambda model: model.change("word/document.xml:p2", "乙", bold=True),
        relabel_shifted,
    )

    def shift_ids(workbook):
        sheet = workbook["IDs"]
        sheet.insert_rows(1)
        sheet.delete_rows(4)
        sheet["A1"] = 100

    ids = formulas.create_sheet("IDs")
    for record_id in (101, 102, 103):
        ids.append([record_id])
    check_shift("data.xlsx", formulas, lambda model: model.change(target, "120"), shift_ids)

    # Chart caches reference the same rows, including identifiers from another sheet.
    def with_chart(workbook):
        data = BytesIO()
        workbook.save(data)
        with zipfile.ZipFile(data, "a") as output:
            output.writestr(
                "xl/charts/chart1.xml",
                '<chartSpace xmlns="http://schemas.openxmlformats.org/drawingml/2006/chart">'
                "<ser><val><numRef><f>Sheet!$B$1:$B$3</f><numCache>"
                '<pt idx="0"><v>100</v></pt><pt idx="1"><v>100</v></pt>'
                '<pt idx="2"><v>100</v></pt></numCache></numRef></val></ser></chartSpace>',
            )
        return OfficeDocument("data.xlsx", data.getvalue())

    base, web = with_chart(formulas), with_chart(formulas)
    web.change("xl/charts/chart1.xml:s1:val:1", "120")
    formulas["IDs"]["A1"] = 99
    with pytest.raises(WorkflowError) as error:
        with_chart(formulas).merge_web(base, web, {})
    assert error.value.code == "object_moved"


def test_editor_refresh_respects_external_workbooks_and_named_ranges():
    from io import BytesIO

    from openpyxl import Workbook
    from openpyxl.workbook.defined_name import DefinedName

    from app.research_web.report_workflows.office_edits import C, OfficeDocument, P, R

    slides = BytesIO()
    with zipfile.ZipFile(slides, "w") as package:
        package.writestr("ppt/presentation.xml", f'<presentation xmlns="{P}"/>')
        package.writestr("ppt/_rels/presentation.xml.rels", "<Relationships/>")
        for index, filename, ref in [
            (1, "first.xlsx", "做图!$A$1:$A$2"),
            (2, "second.xlsx", "做图!$A$1:$A$2"),
            (3, "first.xlsx", "[0]!净值"),
            (4, "first.xlsx", "'做图'!日期"),
            (5, "", "做图!$A$1:$A$2"),
            (6, "", "[0]!净值"),
        ]:
            part = f"chart{index}.xml"
            package.writestr(
                f"ppt/charts/{part}",
                f'<chartSpace xmlns="{C}" xmlns:r="{R}"><chart><ser><val>'
                f"<numRef><f>{ref}</f><numCache>"
                '<pt idx="0"><v>1</v></pt><pt idx="1"><v>2</v></pt>'
                "</numCache></numRef></val></ser></chart>"
                '<externalData r:id="rId1"/></chartSpace>',
            )
            target = (
                f'TargetMode="External" Target="file:///private/path/{filename}"'
                if filename
                else 'Target="../embeddings/embedded.xlsx"'
            )
            package.writestr(
                f"ppt/charts/_rels/{part}.rels",
                f'<Relationships><Relationship Id="rId1" {target}/></Relationships>',
            )
        embedded = BytesIO()
        Workbook().save(embedded)
        package.writestr("ppt/embeddings/embedded.xlsx", embedded.getvalue())
    book = Workbook()
    sheet = book.active
    sheet.title = "做图"
    sheet.append([10, 11, 12])
    sheet.append([20, 21, 22])
    book.defined_names.add(DefinedName("净值", attr_text="'做图'!$B$1:$B$2"))
    sheet.defined_names.add(DefinedName("日期", attr_text="'做图'!$C$1:$C$2"))
    data = BytesIO()
    book.save(data)
    doc = OfficeDocument("report.pptx", slides.getvalue())
    with pytest.raises(WorkflowError) as error:
        doc.refresh(OfficeDocument("wrong.xlsx", data.getvalue()))
    assert error.value.code == "workbook_mismatch"
    assert not doc.dirty
    original = doc.parts.copy()
    assert doc.refresh(OfficeDocument("FIRST.xlsx", data.getvalue())) == {
        "matched": 6,
        "missing": 0,
    }
    after = OfficeDocument("report.pptx", doc.render())
    values = [item["value"] for item in after.items.values()]
    assert values[:8] == ["10", "20", "1", "2", "11", "21", "12", "22"]
    assert values[8:] == ["1", "2", "1", "2"]
    for part in (
        "ppt/charts/chart2.xml",
        "ppt/charts/chart5.xml",
        "ppt/charts/chart6.xml",
        "ppt/embeddings/embedded.xlsx",
    ):
        assert after.parts[part] == original[part]
    assert all("private/path" not in item["source"] for item in after.items.values())


def test_editor_unified_create_five_modes_and_source_validation(api, tmp_path):
    """Unified creation must support scratch, upload, template, research, and history safely."""
    from io import BytesIO

    from docx import Document
    from openpyxl import Workbook

    client = api[0]

    # 1. Scratch mode: auto-creates a published project and structured editable .docx
    scratch_resp = client.post(
        "/api/research/report-runs/editor/create",
        json={
            "mode": "scratch",
            "title": "AI 算力产业链深度跟踪",
            "period": "2026-12-19",
            "prompt": "梳理四季度光模块与液冷资本开支节奏",
            "audience": "投委会",
            "delivery_note": "控制在三节核心结论以内",
            "sections": ["核心结论", "资本开支拆解", "风险提示"],
        },
    )
    assert scratch_resp.status_code == 201, scratch_resp.text
    scratch_run = scratch_resp.json()
    assert scratch_run["editor"]["creation"]["mode"] == "scratch"
    assert scratch_run["artifacts"] == ["report.docx"]

    doc_resp = client.get(f"/api/research/report-runs/{scratch_run['id']}/editor/report.docx")
    assert doc_resp.status_code == 200
    doc_payload = doc_resp.json()
    texts = [item["value"] for item in doc_payload["items"] if item["kind"] == "text"]
    assert any("AI 算力产业链深度跟踪" in text for text in texts)
    assert any("光模块与液冷" in text for text in texts)

    # Finalize the scratch run so history mode can inherit from it
    submit_resp = client.post(
        f"/api/research/report-runs/{scratch_run['id']}/editor/submit",
        json={"report.docx": doc_payload["revision"]},
    )
    assert submit_resp.status_code == 200, submit_resp.text
    submitted = submit_resp.json()
    approve_resp = client.post(
        f"/api/research/report-runs/{scratch_run['id']}/review",
        json={"decision": "approve", "notes": "通过", "expected_updated_at": submitted["updated"]},
    )
    assert approve_resp.status_code == 200, approve_resp.text

    # 2. History mode: inherits finalized run files and records source_run_id
    history_resp = client.post(
        "/api/research/report-runs/editor/create",
        json={
            "mode": "history",
            "workflow_id": scratch_run["workflow"],
            "source": scratch_run["id"],
            "period": "2026-12-26",
            "prompt": "延续上期框架更新最新订单数据",
        },
    )
    assert history_resp.status_code == 201, history_resp.text
    history_run = history_resp.json()
    assert history_run["editor"]["source"] == scratch_run["id"]
    assert history_run["editor"]["creation"]["mode"] == "history"
    assert history_run["editor"]["creation"]["source_run_id"] == scratch_run["id"]

    # 3. Template mode (shared Markdown template -> structured editable .docx)
    tpl_resp = client.post(
        "/api/research/report-runs/editor/create",
        json={
            "mode": "template",
            "title": "基金季报点评",
            "period": "2026-Q4",
            "template_id": "tpl-fund-q4",
            "template_title": "标准基金点评模板",
            "template_content": "# 业绩归因\n聚焦超额收益来源。\n## 持仓变化\n比较前十大重仓调整。",
        },
    )
    assert tpl_resp.status_code == 201, tpl_resp.text
    tpl_run = tpl_resp.json()
    assert tpl_run["editor"]["creation"]["mode"] == "template"
    assert tpl_run["editor"]["creation"]["template_title"] == "标准基金点评模板"
    tpl_doc = client.get(f"/api/research/report-runs/{tpl_run['id']}/editor/report.docx").json()
    tpl_texts = [item["value"] for item in tpl_doc["items"] if item["kind"] == "text"]
    assert any("业绩归因" in text for text in tpl_texts)
    assert any("前十大重仓调整" in text for text in tpl_texts)

    # 4. Research mode: lists account sources, rejects unknown IDs, embeds real dossier
    dossier_resp = client.post(
        "/api/research/dossiers",
        json={
            "title": "宽基 ETF 资金流观察档案",
            "subject": {
                "kind": "theme",
                "key": "broad-etf-flow",
                "label": "宽基 ETF 资金流",
            },
            "idempotency_key": "phase2a-dossier-seed-0001",
        },
    )
    assert dossier_resp.status_code == 201, dossier_resp.text
    dossier = dossier_resp.json()

    sources_resp = client.get("/api/research/report-runs/editor/sources")
    assert sources_resp.status_code == 200, sources_resp.text
    sources_payload = sources_resp.json()
    assert any(
        item["kind"] == "dossier" and item["id"] == dossier["id"]
        for item in sources_payload["items"]
    )

    bogus_resp = client.post(
        "/api/research/report-runs/editor/create",
        json={
            "mode": "research",
            "period": "2026-12-19",
            "research_sources": [{"kind": "dossier", "id": "nonexistent-id"}],
        },
    )
    assert bogus_resp.status_code == 404

    research_resp = client.post(
        "/api/research/report-runs/editor/create",
        json={
            "mode": "research",
            "title": "ETF 资金流专题研究",
            "period": "2026-12-19",
            "research_sources": [{"kind": "dossier", "id": dossier["id"]}],
        },
    )
    assert research_resp.status_code == 201, research_resp.text
    research_run = research_resp.json()
    assert research_run["editor"]["creation"]["mode"] == "research"
    assert research_run["editor"]["creation"]["research_sources"][0]["id"] == dossier["id"]
    res_doc = client.get(
        f"/api/research/report-runs/{research_run['id']}/editor/report.docx"
    ).json()
    res_texts = [item["value"] for item in res_doc["items"] if item["kind"] == "text"]
    assert any("宽基 ETF 资金流观察档案" in text for text in res_texts)

    # 5. Upload mode: parses uploaded .docx + optional .xlsx workbook, rejects bad file types
    sample_doc = Document()
    sample_doc.add_heading("上传旧稿标题", level=1)
    sample_doc.add_paragraph("旧稿正文保留原有段落结构。")
    doc_bytes = BytesIO()
    sample_doc.save(doc_bytes)

    wb = Workbook()
    ws = wb.active
    ws.title = "数据底稿"
    ws.append(["指标", "数值"])
    ws.append(["净流入", 12.5])
    wb_bytes = BytesIO()
    wb.save(wb_bytes)

    bad_upload = client.post(
        "/api/research/report-runs/editor/upload",
        data={"period": "2026-12-19"},
        files={"file": ("notes.pdf", b"%PDF-1.4")},
    )
    assert bad_upload.status_code == 422

    upload_resp = client.post(
        "/api/research/report-runs/editor/upload",
        data={"period": "2026-12-19", "title": "导入旧周报", "prompt": "替换本周数据"},
        files=[
            ("file", ("weekly_old.docx", doc_bytes.getvalue())),
            ("workbook", ("weekly_data.xlsx", wb_bytes.getvalue())),
        ],
    )
    assert upload_resp.status_code == 201, upload_resp.text
    upload_run = upload_resp.json()
    creation = upload_run["editor"]["creation"]
    assert creation["mode"] == "upload"
    assert creation["detected"]["filename"] == "weekly_old.docx"
    assert creation["detected"]["workbook"] == "weekly_data.xlsx"
    assert creation["detected"]["text_count"] >= 2
    assert set(upload_run["artifacts"]) == {"weekly_old.docx", "weekly_data.xlsx"}


def test_smart_templates_extract_crud_and_cross_project_apply(api, tmp_path):
    from io import BytesIO

    from docx import Document
    from openpyxl import Workbook

    client, _, _ = api

    def _make_weekly_docx(period_label: str, ret_pct: str, commentary: str) -> bytes:
        doc = Document()
        doc.add_paragraph("■ A股市场回顾")
        doc.add_paragraph("市场复盘遵循固定机构口径，数据来源为 Wind。")
        doc.add_paragraph(f"{period_label}沪深300指数涨幅为 {ret_pct}，核心宽基成交额温和放大。")
        doc.add_paragraph("※※ 行业点评")
        doc.add_paragraph(commentary)
        buf = BytesIO()
        doc.save(buf)
        return buf.getvalue()

    doc1 = _make_weekly_docx(
        "2026年07月05日",
        "2.35%",
        "本周电子与半导体领涨，算力产业链景气度持续验证。",
    )
    doc2 = _make_weekly_docx(
        "2026年07月12日",
        "1.80%",
        "本周医药生物与消费反弹，红利资产走势相对稳健。",
    )

    wb = Workbook()
    ws = wb.active
    ws.title = "周报核心指标"
    ws.append(["指标", "涨跌幅"])
    ws.append(["沪深300", 2.35])
    ws.append(["上证指数", 1.80])
    wb_buf = BytesIO()
    wb.save(wb_buf)

    # 1. Extract from multi-period docs + workbook
    extract_resp = client.post(
        "/api/research/report-templates/extract",
        files=[
            ("files", ("weekly_20260705.docx", doc1)),
            ("files", ("weekly_20260712.docx", doc2)),
            ("workbooks", ("weekly_data.xlsx", wb_buf.getvalue())),
        ],
    )
    assert extract_resp.status_code == 200, extract_resp.text
    extracted = extract_resp.json()
    assert extracted["multi_period"] is True
    assert extracted["summary"]["sections"] >= 2
    assert extracted["summary"]["fixed"] >= 1
    assert extracted["summary"]["dynamic_numeric"] >= 1
    assert extracted["summary"]["dynamic_narrative"] >= 1
    assert extracted["summary"]["suggested"] + extracted["summary"]["ambiguous"] >= 1
    titles = [sec["title"] for sec in extracted["sections"]]
    assert any("A股市场回顾" in t for t in titles)
    assert any("行业点评" in t for t in titles)

    # Reject empty extract request
    empty_extract = client.post("/api/research/report-templates/extract")
    assert empty_extract.status_code == 422

    # 2. Save primary smart template & a secondary section template for composition
    save_primary = client.post(
        "/api/research/report-templates",
        json={
            "name": "华安ETF周报智能模板",
            "scope": "full",
            "summary": "多期提取的周报结构与口径模板",
            "source_files": extracted["source_files"],
            "dimensions": ["visual", "structure", "data", "analysis", "writing", "production"],
            "sections": extracted["sections"],
            "rules": extracted["rules"],
        },
    )
    assert save_primary.status_code == 201, save_primary.text
    primary_tpl = save_primary.json()
    assert primary_tpl["id"].startswith("tpl-")
    assert primary_tpl["scope"] == "full"

    save_extra = client.post(
        "/api/research/report-templates",
        json={
            "name": "海外与商品补充章节",
            "scope": "section",
            "summary": "跨项目复用的大宗商品章节模板",
            "dimensions": ["structure", "writing"],
            "sections": [
                {
                    "id": "sec-commodity",
                    "title": "大宗商品观察",
                    "level": 1,
                    "role": "dynamic_narrative",
                    "depth": "L3",
                    "items": [
                        {
                            "id": "slot-gold",
                            "section": "大宗商品观察",
                            "label": "黄金走势",
                            "role": "dynamic_narrative",
                            "depth": "L3",
                            "sample": "COMEX黄金受降息预期驱动维持强势。",
                            "pattern": "",
                            "samples": [],
                            "binding_status": "none",
                            "candidates": [],
                        }
                    ],
                }
            ],
            "rules": {},
        },
    )
    assert save_extra.status_code == 201, save_extra.text
    extra_tpl = save_extra.json()

    # 3. List with scope/dimension/query filters & PATCH update
    listed = client.get("/api/research/report-templates", params={"scope": "section", "q": "商品"})
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["items"]] == [extra_tpl["id"]]

    patched = client.patch(
        f"/api/research/report-templates/{primary_tpl['id']}",
        json={"summary": "已校准角色与维度的周报模板"},
    )
    assert patched.status_code == 200
    assert patched.json()["summary"] == "已校准角色与维度的周报模板"

    # 4. Cross-project compose & apply -> creates editable .docx run with provenance
    applied = client.post(
        f"/api/research/report-templates/{primary_tpl['id']}/apply",
        json={
            "title": "2026W29 ETF周报组合初稿",
            "period": "2026-07-19",
            "extra_template_ids": [extra_tpl["id"]],
            "inherit_dimensions": ["structure", "writing", "data"],
            "prompt": "结合最新资金流数据补充点评",
        },
    )
    assert applied.status_code == 201, applied.text
    run = applied.json()
    provenance = run["editor"]["creation"]["smart_template"]
    assert provenance["primary_id"] == primary_tpl["id"]
    assert provenance["extra_ids"] == [extra_tpl["id"]]
    doc = client.get(f"/api/research/report-runs/{run['id']}/editor/report.docx").json()
    texts = [item["value"] for item in doc["items"] if item["kind"] == "text"]
    assert any("A股市场回顾" in t for t in texts)
    assert any("大宗商品观察" in t for t in texts)

    # 5. Extract from an existing history run in a workflow
    hist_extract = client.post(
        "/api/research/report-templates/extract",
        data={"workflow_id": run["workflow"], "run_ids": run["id"]},
    )
    assert hist_extract.status_code == 200, hist_extract.text
    assert hist_extract.json()["summary"]["sections"] >= 2

    # 6. Delete template and verify 404 thereafter
    deleted = client.delete(f"/api/research/report-templates/{extra_tpl['id']}")
    assert deleted.status_code == 200 and deleted.json()["deleted"] is True
    assert client.delete(f"/api/research/report-templates/{extra_tpl['id']}").status_code == 404


def test_phase2c_bindings_sign_flip_smart_update_and_style_rules(api, tmp_path):
    import hashlib
    from io import BytesIO
    from zipfile import ZipFile

    from docx import Document
    from openpyxl import Workbook

    client, _, _ = api

    # Build a previous-period .docx containing prose numbers, directional heading, and an embedded PNG image
    doc = Document()
    doc.add_paragraph("■ ETF资金流向概览")
    doc.add_paragraph("宽基ETF资金持续净流入")
    doc.add_paragraph("本周宽基ETF合计净流入 12.50 亿元，交投活跃度提升。")
    doc.add_paragraph("沪深300指数本周上涨 2.35%，领跑主要宽基。")
    # Minimal 1x1 PNG bytes embedded inside docx package
    png_bytes = (
        b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89\x00\x00\x00\nIDATx\x9cc\x00\x01"
        b"\x00\x00\x05\x00\x01\r\n-\xb4\x00\x00\x00\x00IEND\xaeB`\x82"
    )
    png_path = tmp_path / "pasted_chart.png"
    png_path.write_bytes(png_bytes)
    doc.add_picture(str(png_path))
    prev_doc_buf = BytesIO()
    doc.save(prev_doc_buf)
    prev_doc_bytes = prev_doc_buf.getvalue()

    def _make_wb(flow_val: float, hs300_val: float) -> bytes:
        wb = Workbook()
        ws = wb.active
        ws.title = "周报数据"
        ws.append(["指标", "数值"])
        ws.append(["宽基ETF净流向", flow_val])
        ws.append(["沪深300涨跌幅", hs300_val])
        buf = BytesIO()
        wb.save(buf)
        return buf.getvalue()

    prev_wb = _make_wb(12.50, 2.35)
    # Next period: flow flips from +12.50 (净流入) to -4.20 (净流出!), HS300 stays positive at +3.10
    next_wb = _make_wb(-4.20, 3.10)

    # 1. Extract template from previous doc + workbook -> detects embedded image & numeric candidates
    ext = client.post(
        "/api/research/report-templates/extract",
        files=[
            ("files", ("etf_prev.docx", prev_doc_bytes)),
            ("workbooks", ("etf_data.xlsx", prev_wb)),
        ],
    )
    assert ext.status_code == 200, ext.text
    ext_data = ext.json()
    image_charts = ext_data["rules"]["data"]["image_charts"]
    assert len(image_charts) == 1
    assert image_charts[0]["binding_status"] == "image_unlinked"

    saved = client.post(
        "/api/research/report-templates",
        json={
            "name": "ETF周报2C模板",
            "scope": "full",
            "source_files": ext_data["source_files"],
            "sections": ext_data["sections"],
            "rules": ext_data["rules"],
        },
    )
    assert saved.status_code == 201, saved.text
    tpl = saved.json()

    # Locate the two numeric prose slots
    all_slots = [slot for sec in tpl["sections"] for slot in sec["items"]]
    flow_slot = next(s for s in all_slots if "12.50" in s["sample"])
    hs300_slot = next(s for s in all_slots if "2.35" in s["sample"])

    # 2. Confirm bindings for both numeric slots & explicitly keep embedded image untouched
    bind_resp = client.patch(
        f"/api/research/report-templates/{tpl['id']}/bindings",
        json={
            "decisions": [
                {
                    "target_kind": "slot",
                    "target_id": flow_slot["id"],
                    "action": "confirm",
                    "binding_kind": "excel_cell",
                    "workbook": "etf_data.xlsx",
                    "sheet": "周报数据",
                    "coord": "B2",
                    "matched_token": "12.50 亿元",
                    "metric_label": "宽基ETF资金流向",
                },
                {
                    "target_kind": "slot",
                    "target_id": hs300_slot["id"],
                    "action": "confirm",
                    "binding_kind": "excel_cell",
                    "workbook": "etf_data.xlsx",
                    "sheet": "周报数据",
                    "coord": "B3",
                    "matched_token": "2.35%",
                    "metric_label": "沪深300涨跌幅",
                },
                {
                    "target_kind": "image",
                    "target_id": image_charts[0]["id"],
                    "action": "keep_image",
                    "note": "保留原图待后续人工核对",
                },
            ]
        },
    )
    assert bind_resp.status_code == 200, bind_resp.text
    bound_tpl = bind_resp.json()
    assert bound_tpl["rules"]["data"]["binding_counts"]["confirmed"] == 2
    assert bound_tpl["rules"]["data"]["binding_counts"]["keep_image"] == 1

    # 3. Propose a long-term style rule from manual edit diff -> must start as 'proposed' (not active yet!)
    propose_resp = client.post(
        "/api/research/report-style-rules",
        json={
            "mode": "propose_from_diff",
            "section_scope": "ETF资金流向概览",
            "before_text": "总体来看，近期市场波动较大，本周宽基ETF整体保持净流入态势，投资者情绪略有波动。",
            "after_text": "本周宽基ETF净流入 12.50 亿元，较上周环比提升，警惕短线资金获利回吐风险。",
            "template_ids": [tpl["id"]],
        },
    )
    assert propose_resp.status_code == 201, propose_resp.text
    proposed_rule = propose_resp.json()
    assert proposed_rule["status"] == "proposed"

    # Before confirming the rule, smart update must NOT apply it
    su_resp = client.post(
        f"/api/research/report-templates/{tpl['id']}/smart-update",
        data={
            "period": "2026-07-19",
            "title": "ETF周报-2026W29",
            "update_mode": "classified_default",
        },
        files=[
            ("source_doc", ("etf_prev.docx", prev_doc_bytes)),
            ("workbooks", ("etf_data.xlsx", next_wb)),
        ],
    )
    assert su_resp.status_code == 201, su_resp.text
    su_run = su_resp.json()
    su_meta = su_run["editor"]["smart_update"]
    assert su_meta["applied_rules"] == []
    assert len(su_meta["updated_numbers"]) == 2
    assert len(su_meta["sign_flips"]) == 1
    assert su_meta["preserved_images"][0]["preserved"] is True

    # Under classified_default:
    # - Non-flipped HS300 number (2.35% -> 3.10%) auto-applied
    # - Flipped flow paragraph & heading ("宽基ETF资金持续净流入") flagged as pending impact items!
    opened = client.get(f"/api/research/report-runs/{su_run['id']}/editor/etf_prev.docx").json()
    texts = [item["value"] for item in opened["items"] if item["kind"] == "text"]
    assert any("3.10%" in t for t in texts)
    assert any("12.50" in t and "净流入" in t for t in texts)  # held pending confirmation
    pending_impacts = [imp for imp in su_meta["impact_items"] if imp["status"] == "pending"]
    assert len(pending_impacts) >= 2
    assert any(
        "净流出" in imp["suggested"] and "4.20" in imp["suggested"] for imp in pending_impacts
    )
    assert any(imp["kind"] == "heading" and "净流出" in imp["suggested"] for imp in pending_impacts)

    # Verify embedded image bytes inside updated .docx remained 100% identical
    dl = client.get(f"/api/research/report-runs/{su_run['id']}/artifacts/etf_prev.docx")
    assert dl.status_code == 200
    with ZipFile(BytesIO(dl.content)) as zf:
        media_files = [n for n in zf.namelist() if n.startswith("word/media/")]
        assert len(media_files) == 1
        assert (
            hashlib.sha256(zf.read(media_files[0])).hexdigest()
            == hashlib.sha256(png_bytes).hexdigest()
        )

    # 4. Accept pending sign-flip impacts via apply-item endpoint -> writes updated text cleanly
    accept_resp = client.post(
        f"/api/research/report-runs/{su_run['id']}/smart-update/apply-item",
        json={
            "revision": opened["revision"],
            "item_ids": [imp["id"] for imp in pending_impacts],
            "action": "accept",
        },
    )
    assert accept_resp.status_code == 200, accept_resp.text
    assert accept_resp.json()["smart_update"]["pending_count"] == 0
    reopened = client.get(f"/api/research/report-runs/{su_run['id']}/editor/etf_prev.docx").json()
    reopened_texts = [item["value"] for item in reopened["items"] if item["kind"] == "text"]
    assert any("净流出 4.20 亿元" in t for t in reopened_texts)
    assert any("宽基ETF资金持续净流出" in t for t in reopened_texts)

    # 5. Confirm the proposed style rule -> now takes effect on next update & external harness assign!
    confirm_rule = client.patch(
        f"/api/research/report-style-rules/{proposed_rule['id']}",
        json={"status": "confirmed"},
    )
    assert confirm_rule.status_code == 200 and confirm_rule.json()["status"] == "confirmed"

    # Assign an external harness agent edit on this run -> inherits confirmed style rule automatically
    first_para = next(
        item for item in reopened["items"] if item["kind"] == "text" and "净流出" in item["value"]
    )
    assign_resp = client.post(
        f"/api/research/report-runs/{su_run['id']}/editor/etf_prev.docx/agent",
        json={
            "revision": reopened["revision"],
            "object_id": first_para["id"],
            "instruction": "优化措辞",
            "grant_id": "12345678-1234-1234-1234-123456789012",
        },
    )
    assert assign_resp.status_code == 201, assign_resp.text
    task = assign_resp.json()
    assert any(r["id"] == proposed_rule["id"] for r in task.get("style_rules") or [])

    # Cleanup style rule delete
    del_rule = client.delete(f"/api/research/report-style-rules/{proposed_rule['id']}")
    assert del_rule.status_code == 200 and del_rule.json()["deleted"] is True


def test_phase3a_orchestration_depth_collaboration_and_save_as_workflow(api):
    """Phase 3A: L0-L5 depths, 4-tier capability constraints, mid-run section collaboration & workflow reuse."""
    client, _, _ = api

    # 1. Create a base fixed report workflow
    wf_id = "etf-weekly-p3a"
    created_wf = client.post(
        "/api/research/report-workflows/quick-create",
        json={
            "workflow_id": wf_id,
            "name": "华安 ETF 周报（3A 编排测试）",
            "description": "验证研究深度、研究所分工与动态追加协作",
            "institute_group": "quant",
            "skill_ids": ["etf-fund-flows"],
            "datahub_tools": ["get_fund_nav"],
            "delivery_formats": ["docx", "md"],
            "publish": True,
        },
    )
    assert created_wf.status_code == 201, created_wf.text

    # 2. Fetch default orchestration config -> 6 depth tiers + 13 institute groups
    default_orch = client.get(f"/api/research/report-workflows/{wf_id}/orchestration")
    assert default_orch.status_code == 200
    body = default_orch.json()
    assert body["config"]["default_depth"] == "L3"
    assert body["config"]["gap_policy"] == "fill_gaps_on_demand"
    assert body["config"]["collaboration_mode"] == "lead_decides"
    assert len(body["depth_tiers"]) == 6
    assert len(body["institute_groups"]) == 13

    # 3. Conflict validation: same capability required + disabled in same scope -> 422
    conflict_resp = client.put(
        f"/api/research/report-workflows/{wf_id}/orchestration",
        json={
            "default_depth": "L3",
            "gap_policy": "fill_gaps_on_demand",
            "collaboration_mode": "lead_decides",
            "capability_constraints": [
                {"id": "web-search", "kind": "tool", "tier": "required", "scope": "report"},
                {"id": "web-search", "kind": "tool", "tier": "disabled", "scope": "report"},
            ],
        },
    )
    assert conflict_resp.status_code == 422

    # 4. Save valid L0-L5 section depths, institute division & 4-tier capability constraints
    saved_orch = client.put(
        f"/api/research/report-workflows/{wf_id}/orchestration",
        json={
            "default_depth": "L3",
            "gap_policy": "fill_gaps_on_demand",
            "section_depths": [
                {"section_id": "disclaimer", "section_title": "免责声明", "depth": "L0"},
                {"section_id": "chapter_3", "section_title": "第三章 资金流向分析", "depth": "L3"},
            ],
            "collaboration_mode": "fixed_division",
            "lead_agent": {"name": "codex-lead", "institute_group": "quant"},
            "section_assignments": [
                {
                    "section_id": "chapter_3",
                    "section_title": "第三章 资金流向分析",
                    "institute_group": "quant",
                    "executor": "codex-quant",
                    "role": "author",
                }
            ],
            "capability_constraints": [
                {
                    "id": "excel-contribution-audit",
                    "kind": "tool",
                    "tier": "required",
                    "scope": "report",
                },
                {
                    "id": "etf-fund-flows",
                    "kind": "skill",
                    "tier": "recommended",
                    "scope": "report",
                },
                {
                    "id": "external-web-search",
                    "kind": "tool",
                    "tier": "disabled",
                    "scope": "section",
                    "section_id": "disclaimer",
                },
            ],
        },
    )
    assert saved_orch.status_code == 200, saved_orch.text

    # 5. Dispatch a run & verify brief includes orchestration directives
    dispatched = client.post(
        f"/api/research/report-workflows/{wf_id}/dispatch",
        json={"period_label": "2026-W51", "agent_name": "codex-lead"},
    )
    assert dispatched.status_code == 201, dispatched.text
    run_id = dispatched.json()["run"]["id"]

    brief_resp = client.get(f"/api/research/report-runs/{run_id}/brief")
    assert brief_resp.status_code == 200
    brief = brief_resp.json()
    assert "研究深度、研究所分工与能力约束" in brief["clipboard_prompt"]
    assert "excel-contribution-audit" in brief["clipboard_prompt"]
    assert "external-web-search" in brief["clipboard_prompt"]
    assert brief["orchestration"]["config"]["lead_agent"]["name"] == "codex-lead"

    # 6. Item 18 acceptance scenario: mid-run ad-hoc ask strategy group to review Chapter 3
    add_collab = client.post(
        f"/api/research/report-runs/{run_id}/collaborations",
        json={
            "section_id": "chapter_3",
            "section_title": "第三章 资金流向分析",
            "institute_group": "strategy",
            "executor": "claude-strategy",
            "role": "independent_review",
            "depth": "L5",
            "instruction": "复核第三章“风险偏好下降”归因，补充反证并说明分歧",
            "elevate_section_depth": True,
        },
    )
    assert add_collab.status_code == 201, add_collab.text
    collab_data = add_collab.json()
    collab_id = collab_data["collaboration"]["id"]
    assert collab_data["elevated_depths"]["chapter_3"] == "L5"
    assert len(collab_data["items"]) == 1

    # 7. Record execution evidence, unresolved divergence & partial workbook unavailability
    upd_collab = client.patch(
        f"/api/research/report-runs/{run_id}/collaborations/{collab_id}",
        json={
            "status": "completed",
            "actual_executor": "claude-strategy-sonnet",
            "skills_used": ["flows-positioning-analysis", "expectation-gap-analysis"],
            "data_sources": ["周报数据.xlsx", "DataHub:get_fund_nav"],
            "evidence_summary": "宽基净流入+12亿，行业主题净流出-4亿",
            "conclusion": "行业主题转净流出为主因，不能简单归因于全面风险偏好下降",
            "divergences": [
                {
                    "topic": "宽基与行业主题资金是否发生直接切换",
                    "viewpoint_a": "金工组认为主要受指数权重股被动申购驱动",
                    "viewpoint_b": "策略组认为存在主动资金从高估值主题切换至宽基",
                    "resolved": False,
                }
            ],
            "missing_sources": ["周报补充估值底稿.xlsx"],
            "affected_objects": [
                {
                    "object_id": "word/document.xml:p18",
                    "label": "行业估值分位对比",
                    "reason": "底稿暂不可读，已标注受影响数值并保留其余章节进度",
                }
            ],
        },
    )
    assert upd_collab.status_code == 200, upd_collab.text
    upd_body = upd_collab.json()
    assert upd_body["summary"]["unresolved_divergences"] == 1
    assert upd_body["summary"]["affected_objects"] == 1
    assert upd_body["collaboration"]["preserved_other_sections"] is True
    assert upd_body["collaboration"]["actual_executor"] == "claude-strategy-sonnet"

    # 8. Item 19: Save this run as a reusable production workflow
    saved_flow = client.post(
        f"/api/research/report-runs/{run_id}/save-as-workflow",
        json={
            "mode": "create_workflow",
            "workflow_id": "etf-weekly-reusable-v1",
            "name": "ETF 周报复核复用流程",
            "publish": True,
            "include_orchestration": True,
            "include_steps": True,
        },
    )
    assert saved_flow.status_code == 201, saved_flow.text
    flow_body = saved_flow.json()
    assert flow_body["target_workflow_id"] == "etf-weekly-reusable-v1"
    assert "flows-positioning-analysis" in flow_body["extracted_skills"]
    # Verify copied orchestration carries elevated L5 depth and strategy independent reviewer
    copied_orch = client.get(
        "/api/research/report-workflows/etf-weekly-reusable-v1/orchestration"
    ).json()
    assert any(
        s["section_id"] == "chapter_3" and s["depth"] == "L5"
        for s in copied_orch["config"]["section_depths"]
    )
    assert any(
        a["institute_group"] == "strategy" and a["independent_review"] is True
        for a in copied_orch["config"]["section_assignments"]
    )


def test_phase3b_conditional_dedup_recovery_and_budget_ledger(api):
    """Phase 3B: Friday 17:00-17:45 late workbook, duplicate ready dedup, fallback handoff & budget cap."""
    client, _, _ = api

    wf_id = "huaan-etf-weekly-p3b"
    created = client.post(
        "/api/research/report-workflows/quick-create",
        json={
            "workflow_id": wf_id,
            "name": "华安 ETF 周报（3B 调度与预算测试）",
            "delivery_formats": ["docx", "md"],
            "steps": [
                {"id": "refresh_workbook", "title": "刷新底稿", "stage": "data"},
                {"id": "strategy_analysis", "title": "策略归因分析", "stage": "analysis"},
            ],
            "publish": True,
        },
    )
    assert created.status_code == 201, created.text

    # 1. Configure combined trigger conditions (schedule + file_arrived), auto_diagnose_switch & budget cap
    pol_resp = client.put(
        f"/api/research/report-workflows/{wf_id}/production-control",
        json={
            "combine_mode": "all",
            "trigger_conditions": [
                {
                    "id": "cond_1700",
                    "kind": "schedule",
                    "label": "周五 17:00 定时",
                    "required": True,
                    "dedup_window_seconds": 3600,
                },
                {
                    "id": "cond_wb",
                    "kind": "file_arrived",
                    "label": "周报数据底稿到齐",
                    "required": True,
                    "target_ref": "workbooks/周报数据.xlsx",
                    "dedup_window_seconds": 3600,
                },
            ],
            "recovery_policy": {
                "mode": "auto_diagnose_switch",
                "max_retries": 2,
                "fallback_executors": [
                    {
                        "executor": "claude-strategy-fallback",
                        "model": "claude-sonnet",
                        "note": "策略分析备选接力",
                    }
                ],
                "require_human_on_scope_change": True,
            },
            "model_policy": {
                "preset": "quality_first",
                "primary_model": "gpt-5",
                "fallback_models": ["claude-sonnet"],
                "auto_route_by_complexity": True,
            },
            "budget_policy": {
                "max_cost_usd": 1.0,
                "max_duration_seconds": 600,
                "protect_core_first": True,
            },
        },
    )
    assert pol_resp.status_code == 200, pol_resp.text

    # 2. 17:00 schedule arrives before workbook -> prepares template, defers workbook-dependent steps
    sig_1700 = client.post(
        f"/api/research/report-workflows/{wf_id}/signals",
        json={
            "period_label": "2026-W51",
            "condition_kind": "schedule",
            "signal_key": "2026-W51-1700",
            "source_note": "17:00 到达计划时间，底稿尚未更新",
        },
    )
    assert sig_1700.status_code == 200, sig_1700.text
    s1 = sig_1700.json()
    run_id = s1["run_id"]
    assert s1["action"] == "prepared_waiting_data"
    assert s1["update_count"] == 0
    assert len(s1["deferred_steps"]) == 1

    # 3. 17:20 workbook ready arrives TWICE -> reuses same run, updates ONCE, deduplicates second
    sig_1720_a = client.post(
        f"/api/research/report-workflows/{wf_id}/signals",
        json={
            "period_label": "2026-W51",
            "condition_kind": "file_arrived",
            "target_ref": "workbooks/周报数据.xlsx",
            "signal_key": "wb-sha-v1",
            "source_note": "17:20 底稿首次就绪通知",
        },
    )
    assert sig_1720_a.status_code == 200
    s2 = sig_1720_a.json()
    assert s2["run_id"] == run_id
    assert s2["action"] == "triggered_update"
    assert s2["update_count"] == 1
    assert s2["deduplicated"] is False

    sig_1720_b = client.post(
        f"/api/research/report-workflows/{wf_id}/signals",
        json={
            "period_label": "2026-W51",
            "condition_kind": "file_arrived",
            "target_ref": "workbooks/周报数据.xlsx",
            "signal_key": "wb-sha-v1-dup",
            "source_note": "17:20 重复就绪通知",
        },
    )
    assert sig_1720_b.status_code == 200
    s3 = sig_1720_b.json()
    assert s3["run_id"] == run_id
    assert s3["action"] == "deduplicated_noop"
    assert s3["deduplicated"] is True
    assert s3["update_count"] == 1
    assert s3["dedup_count"] == 1

    # 4. Record initial actual + unknown usage, then simulate 17:35 strategy interruption -> switch fallback
    u1 = client.post(
        f"/api/research/report-runs/{run_id}/usage",
        json={
            "step_id": "refresh_workbook",
            "section_id": "sec_flows",
            "executor": "codex-lead",
            "model": "gpt-5",
            "tool": "excel_refresh",
            "input_tokens": 2000,
            "output_tokens": 500,
            "cost_usd": 0.45,
            "cost_basis": "actual",
            "duration_seconds": 40.0,
        },
    )
    assert u1.status_code == 200 and u1.json()["accepted"] is True

    u_unk = client.post(
        f"/api/research/report-runs/{run_id}/usage",
        json={
            "step_id": "external_lookup",
            "executor": "external-tool",
            "model": "external",
            "cost_basis": "unknown",
            "duration_seconds": 5.0,
            "coverage_note": "外部执行者未回传费用",
        },
    )
    assert u_unk.status_code == 200 and u_unk.json()["budget"]["unknown_cost_entries"] == 1

    # Scope/required tool change escalates to human without blocking other steps
    esc = client.post(
        f"/api/research/report-runs/{run_id}/recovery/diagnose",
        json={
            "step_id": "strategy_analysis",
            "section_id": "sec_flows",
            "error_code": "required_tool_unavailable",
            "failed_executor": "codex-strategy",
            "replaces_required_tool": True,
        },
    )
    assert esc.status_code == 200
    assert esc.json()["action"] == "needs_human_decision"
    assert esc.json()["event"]["other_steps_unblocked"] is True

    # Normal interruption switches to fallback executor & preserves cumulative cost
    rec = client.post(
        f"/api/research/report-runs/{run_id}/recovery/diagnose",
        json={
            "step_id": "strategy_analysis",
            "section_id": "sec_flows",
            "error_code": "upstream_timeout",
            "error_message": "策略分析超时中断",
            "failed_executor": "codex-strategy",
        },
    )
    assert rec.status_code == 200
    rec_body = rec.json()
    assert rec_body["action"] == "switched_and_resumed"
    assert rec_body["event"]["next_executor"] == "claude-strategy-fallback"
    assert rec_body["event"]["cumulative_cost_usd"] == 0.45

    # Brief includes recovery handoff and budget status
    brief = client.get(f"/api/research/report-runs/{run_id}/brief").json()
    assert "生产调度、恢复策略与预算约束" in brief["clipboard_prompt"]
    assert "claude-strategy-fallback" in brief["clipboard_prompt"]

    # 5. 17:45 workbook correction queues targeted partial recalc only
    corr = client.post(
        f"/api/research/report-workflows/{wf_id}/signals",
        json={
            "period_label": "2026-W51",
            "condition_kind": "file_arrived",
            "target_ref": "workbooks/周报数据.xlsx",
            "signal_key": "wb-sha-v2-fix",
            "is_correction": True,
            "affected_targets": ["图3_宽基资金流", "第三章_资金流向结论"],
            "source_note": "17:45 更正宽基净流入一行",
        },
    )
    assert corr.status_code == 200
    assert corr.json()["action"] == "partial_recalc_queued"
    assert "图3_宽基资金流" in corr.json()["affected_recalc_targets"]

    # 6. Budget guard: retry cost hits >85% -> defers optional research; hitting $1.00 pauses new paid calls
    u2 = client.post(
        f"/api/research/report-runs/{run_id}/usage",
        json={
            "step_id": "strategy_analysis",
            "section_id": "sec_flows",
            "executor": "claude-strategy-fallback",
            "model": "claude-sonnet",
            "cost_usd": 0.45,
            "cost_basis": "estimated",
            "duration_seconds": 30.0,
            "is_retry": True,
        },
    )
    assert u2.status_code == 200 and u2.json()["budget"]["total_cost_usd"] == 0.9

    opt_defer = client.post(
        f"/api/research/report-runs/{run_id}/usage",
        json={
            "step_id": "optional_deep_dive",
            "executor": "claude-strategy-fallback",
            "model": "claude-sonnet",
            "cost_usd": 0.2,
            "cost_basis": "estimated",
            "is_optional_research": True,
        },
    )
    assert opt_defer.status_code == 200
    assert opt_defer.json()["accepted"] is False
    assert opt_defer.json()["status"] == "deferred_optional_research"

    u3 = client.post(
        f"/api/research/report-runs/{run_id}/usage",
        json={
            "step_id": "core_summary",
            "executor": "claude-strategy-fallback",
            "model": "claude-sonnet",
            "cost_usd": 0.15,
            "cost_basis": "actual",
            "duration_seconds": 15.0,
        },
    )
    assert u3.status_code == 200 and u3.json()["budget"]["paid_calls_paused"] is True

    u4_blocked = client.post(
        f"/api/research/report-runs/{run_id}/usage",
        json={
            "step_id": "extra_paid_call",
            "executor": "claude-strategy-fallback",
            "model": "claude-sonnet",
            "cost_usd": 0.1,
            "cost_basis": "actual",
            "paid_call": True,
        },
    )
    assert u4_blocked.status_code == 200
    assert u4_blocked.json()["accepted"] is False
    assert u4_blocked.json()["status"] == "paused_budget_exceeded"
    assert u4_blocked.json()["existing_draft_preserved"] is True

    final_budget = client.get(f"/api/research/report-runs/{run_id}/budget").json()
    assert final_budget["budget"]["retry_cost_usd"] == 0.45
    assert final_budget["dedup_count"] == 1
    assert final_budget["update_count"] == 1


def test_phase3c_eight_dim_quality_gates_six_states_and_inline_annotations(api):
    """Phase 3C: 8-dim check locates prose-vs-workbook conflict, blocks finalize, fixes in place & tracks 6 states."""
    from io import BytesIO

    from docx import Document

    client, _, _ = api

    wf_id = "huaan-etf-weekly-p3c"
    created = client.post(
        "/api/research/report-workflows/quick-create",
        json={
            "workflow_id": wf_id,
            "name": "华安 ETF 周报（3C 质检与六态测试）",
            "delivery_formats": ["docx"],
            "publish": True,
        },
    )
    assert created.status_code == 201, created.text

    # 1. Verify default 8-dimension quality policy & save custom review mode
    pol_get = client.get(f"/api/research/report-workflows/{wf_id}/quality-policy")
    assert pol_get.status_code == 200
    assert len(pol_get.json()["dimensions"]) == 8
    pol_put = client.put(
        f"/api/research/report-workflows/{wf_id}/quality-policy",
        json={
            "review_mode": "independent_agent",
            "agent_auto_check": True,
            "rules": pol_get.json()["policy"]["rules"],
        },
    )
    assert pol_put.status_code == 200
    assert pol_put.json()["policy"]["review_mode"] == "independent_agent"

    # 2. Upload a real .docx draft containing a direction conflict ("净流入" vs workbook -4.2 亿元)
    doc = Document()
    doc.add_paragraph("■ ETF 资金流向分析")
    doc.add_paragraph("本周宽基ETF合计净流入 4.20 亿元，市场情绪回暖。")
    buf = BytesIO()
    doc.save(buf)

    uploaded = client.post(
        "/api/research/report-runs/editor/upload",
        data={"period": "2026-W51", "workflow_id": wf_id, "title": "华安ETF周报3C测试"},
        files={
            "file": (
                "report.docx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert uploaded.status_code == 201, uploaded.text
    uploaded_body = uploaded.json()
    run_id = uploaded_body["id"]

    # 3. Run 8-dim quality check -> detects direction conflict blocker + non-blocking appendix gap
    qc = client.post(
        f"/api/research/report-runs/{run_id}/quality-check",
        json={
            "filename": "report.docx",
            "workbook": "周报数据.xlsx",
            "expected_metrics": [
                {
                    "label": "宽基ETF资金流向",
                    "keyword": "宽基ETF",
                    "expected_sign": "negative",
                    "workbook_value": -4.2,
                    "unit": "亿元",
                    "source_ref": "周报数据.xlsx!资金流!C5",
                }
            ],
            "optional_missing_metrics": ["附录可选换手率指标"],
        },
    )
    assert qc.status_code == 200, qc.text
    qc_body = qc.json()
    assert qc_body["six_states"]["content_quality"] == "blocked"
    assert qc_body["six_states"]["can_finalize"] is False
    blocker = next(it for it in qc_body["issues"] if it["dimension"] == "content_consistency")
    warning = next(it for it in qc_body["issues"] if it["dimension"] == "data_accuracy")
    assert blocker["block_finalization"] is True
    assert "净流出" in blocker["suggested_text"]
    assert warning["block_finalization"] is False

    # 4. Submit for review -> approving while blocker is open must be strictly rejected (409)
    rev_map_1 = {
        name: edits[-1]["sha"] for name, edits in uploaded_body["editor"]["versions"].items()
    }
    sub = client.post(
        f"/api/research/report-runs/{run_id}/editor/submit",
        json=rev_map_1,
    )
    assert sub.status_code == 200, sub.text
    updated_at = sub.json()["updated"]

    blocked_approve = client.post(
        f"/api/research/report-runs/{run_id}/review",
        json={
            "decision": "approve",
            "notes": "尝试带阻断项定稿",
            "expected_updated_at": updated_at,
        },
    )
    assert blocked_approve.status_code == 409

    # Blocker cannot be waived with accept_with_note
    waive_blocker = client.post(
        f"/api/research/report-runs/{run_id}/quality-issues/{blocker['id']}/resolve",
        json={"action": "accept_with_note", "acceptance_note": "试图跳过阻断项"},
    )
    assert waive_blocker.status_code == 409

    # 5. Add inline annotation on conflicting paragraph, apply in-place fix, verify diff & resolve annotation
    ann_resp = client.post(
        f"/api/research/report-runs/{run_id}/annotations",
        json={
            "filename": "report.docx",
            "object_id": blocker["object_id"],
            "label": blocker["location_label"],
            "comment": "请将净流入修正为净流出以匹配底稿 -4.2 亿元",
            "author": "审阅人A",
        },
    )
    assert ann_resp.status_code == 201, ann_resp.text
    ann_id = ann_resp.json()["annotation"]["id"]
    assert "净流入" in ann_resp.json()["annotation"]["before_text"]

    # Reject back to editing to apply in-place fix cleanly
    rej = client.post(
        f"/api/research/report-runs/{run_id}/review",
        json={
            "decision": "reject",
            "notes": "退回修复冲突",
            "expected_updated_at": ann_resp.json()["annotation"]["updated_at"],
        },
    )
    assert rej.status_code == 200

    fix_resp = client.post(
        f"/api/research/report-runs/{run_id}/quality-issues/{blocker['id']}/resolve",
        json={"action": "apply_fix"},
    )
    assert fix_resp.status_code == 200, fix_resp.text
    assert fix_resp.json()["issue"]["status"] == "fixed"
    assert fix_resp.json()["six_states"]["content_quality"] == "passed"

    # Resolve inline annotation -> captures after_text & after_revision
    ann_upd = client.patch(
        f"/api/research/report-runs/{run_id}/annotations/{ann_id}",
        json={"status": "resolved", "verification_note": "已复核修正为净流出"},
    )
    assert ann_upd.status_code == 200
    assert "净流出" in ann_upd.json()["annotation"]["after_text"]

    # 6. Accept non-blocking optional missing metric with documented note -> preserves record
    accept_warn = client.post(
        f"/api/research/report-runs/{run_id}/quality-issues/{warning['id']}/resolve",
        json={
            "action": "accept_with_note",
            "acceptance_note": "正文未引用该附录可选指标，本期带说明定稿",
        },
    )
    assert accept_warn.status_code == 200
    assert accept_warn.json()["six_states"]["data_check"] == "warning_accepted"
    assert accept_warn.json()["six_states"]["can_finalize"] is True

    # Review pack shows revision diff, resolved annotation, and all 6 states ready
    pack = client.get(
        f"/api/research/report-runs/{run_id}/review-pack",
        params={"filename": "report.docx"},
    ).json()
    assert len(pack["diff"]["changes"]) >= 1
    assert any("净流出" in c["after"] for c in pack["diff"]["changes"])

    # 7. Resubmit and finalize -> succeeds and updates six_states to approved/finalized
    rev_map_2 = dict(pack["six_states"]["bound_revisions"])
    sub2 = client.post(
        f"/api/research/report-runs/{run_id}/editor/submit",
        json=rev_map_2,
    )
    assert sub2.status_code == 200, sub2.text
    approve2 = client.post(
        f"/api/research/report-runs/{run_id}/review",
        json={
            "decision": "approve",
            "notes": "核对通过，附带附录可选缺项说明定稿",
            "expected_updated_at": sub2.json()["updated"],
        },
    )
    assert approve2.status_code == 200, approve2.text
    final_pack = client.get(f"/api/research/report-runs/{run_id}/review-pack").json()
    assert final_pack["six_states"]["human_review"] == "approved"
    assert final_pack["six_states"]["finalization"] == "finalized"
    assert final_pack["six_states"]["data_check"] == "warning_accepted"


def test_phase4a_fine_grained_acl_chapter_collab_and_conflict_merge(api) -> None:
    """Phase 4A: personal private default, 15-action ACL, group/verifier boundary, revocation, chapters & merge."""
    from io import BytesIO

    from docx import Document

    client, _, _ = api
    wf_id = "huaan-etf-weekly-p4a"
    created = client.post(
        "/api/research/report-workflows/quick-create",
        json={
            "workflow_id": wf_id,
            "name": "华安ETF周报-4A协作权限测试",
            "delivery_formats": ["docx"],
            "publish": True,
        },
    )
    assert created.status_code == 201, created.text

    # 1. Default space policy is personal/private
    pol_get = client.get(f"/api/research/report-workflows/{wf_id}/access-policy")
    assert pol_get.status_code == 200
    assert pol_get.json()["policy"]["space_type"] == "personal"
    assert len(pol_get.json()["permissions"]) == 15

    pol_put = client.put(
        f"/api/research/report-workflows/{wf_id}/access-policy",
        json={
            "space_type": "personal",
            "owner_id": "lead_huang",
            "admin_personal_access": "explicit_only",
            "default_member_actions": ["read"],
            "members": [],
        },
    )
    assert pol_put.status_code == 200

    # 2. Upload real .docx with Chapter 3 content
    doc = Document()
    doc.add_paragraph("■ 第三章 宽基 ETF 资金流向")
    doc.add_paragraph("第三章结论：宽基 ETF 资金净流入持续放缓，结构分化显著。")
    buf = BytesIO()
    doc.save(buf)

    uploaded = client.post(
        "/api/research/report-runs/editor/upload",
        data={"period": "2026-W52", "workflow_id": wf_id, "title": "华安ETF周报4A测试"},
        files={
            "file": (
                "report.docx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert uploaded.status_code == 201, uploaded.text
    run_id = uploaded.json()["id"]

    # Unshared reader on personal report is strictly denied
    denied_private = client.post(
        f"/api/research/report-runs/{run_id}/access-check",
        json={
            "principal_id": "reader_wang",
            "principal_groups": ["group:etf_readers"],
            "action": "read",
            "resource_scope": "customer_pdf",
        },
    )
    assert denied_private.status_code == 200
    assert denied_private.json()["allowed"] is False

    # 3. Share customer_pdf with group_reader (default read + explicit agent_cite)
    share_group = client.post(
        f"/api/research/report-runs/{run_id}/shares",
        json={
            "principal_type": "group",
            "principal_id": "group:etf_readers",
            "principal_label": "全组读者",
            "role_preset": "group_reader",
            "actions": ["read", "agent_cite"],
            "resource_scope": "customer_pdf",
            "filename": "report.docx",
            "version_mode": "pinned_version",
        },
    )
    assert share_group.status_code == 201, share_group.text
    group_grant_id = share_group.json()["grant"]["id"]

    # Default share without actions only grants read
    share_default_only = client.post(
        f"/api/research/report-runs/{run_id}/shares",
        json={
            "principal_type": "user",
            "principal_id": "guest_chen",
            "role_preset": "group_reader",
            "actions": [],
            "resource_scope": "customer_pdf",
        },
    )
    assert share_default_only.status_code == 201
    assert share_default_only.json()["grant"]["actions"] == ["read"]

    # Group reader can cite customer_pdf Chapter 3 text, but is denied workbook formulas
    cite_ok = client.post(
        f"/api/research/report-runs/{run_id}/access-check",
        json={
            "principal_id": "reader_wang",
            "principal_groups": ["group:etf_readers"],
            "action": "agent_cite",
            "resource_scope": "customer_pdf",
            "query": "净流入持续放缓",
        },
    )
    assert cite_ok.status_code == 200
    assert cite_ok.json()["allowed"] is True
    assert len(cite_ok.json()["visible_excerpts"]) >= 1
    assert "净流入持续放缓" in cite_ok.json()["visible_excerpts"][0]["text"]

    workbook_denied = client.post(
        f"/api/research/report-runs/{run_id}/access-check",
        json={
            "principal_id": "reader_wang",
            "principal_groups": ["group:etf_readers"],
            "action": "workbook_use",
            "resource_scope": "workbook",
        },
    )
    assert workbook_denied.status_code == 200
    assert workbook_denied.json()["allowed"] is False

    # 4. Data verifier granted workbook_use on workbook -> allowed
    share_verifier = client.post(
        f"/api/research/report-runs/{run_id}/shares",
        json={
            "principal_type": "user",
            "principal_id": "verifier_zhao",
            "principal_label": "数据复核人赵工",
            "role_preset": "data_verifier",
            "actions": [],
            "resource_scope": "workbook",
        },
    )
    assert share_verifier.status_code == 201
    verifier_ok = client.post(
        f"/api/research/report-runs/{run_id}/access-check",
        json={
            "principal_id": "verifier_zhao",
            "action": "workbook_use",
            "resource_scope": "workbook",
        },
    )
    assert verifier_ok.status_code == 200
    assert verifier_ok.json()["allowed"] is True

    # 5. Revoke group_reader -> subsequent agent_cite immediately blocked & excerpts empty
    revoked = client.post(
        f"/api/research/report-runs/{run_id}/shares/{group_grant_id}/revoke",
        json={"reason": "撤回测试"},
    )
    assert revoked.status_code == 200
    assert revoked.json()["grant"]["status"] == "revoked"

    after_revoke = client.post(
        f"/api/research/report-runs/{run_id}/access-check",
        json={
            "principal_id": "reader_wang",
            "principal_groups": ["group:etf_readers"],
            "action": "agent_cite",
            "resource_scope": "customer_pdf",
            "query": "净流入持续放缓",
        },
    )
    assert after_revoke.status_code == 200
    assert after_revoke.json()["allowed"] is False
    assert after_revoke.json()["visible_excerpts"] == []

    # 6. Lead author chapter assignment auto-grants scoped section edit permission
    ch_resp = client.post(
        f"/api/research/report-runs/{run_id}/chapters",
        json={
            "title": "第三章 宽基 ETF 资金流向",
            "owner": "strategy_lin",
            "collaborators": ["assistant_wu"],
            "assigned_agent": "strategy-agent",
            "reviewer": "lead_huang",
            "due_at": "2026-12-19T17:30:00+08:00",
            "progress_pct": 60,
            "status": "in_progress",
            "granted_actions": ["read", "edit", "annotate"],
        },
    )
    assert ch_resp.status_code == 201
    ch_check = client.post(
        f"/api/research/report-runs/{run_id}/access-check",
        json={
            "principal_id": "strategy_lin",
            "action": "edit",
            "resource_scope": "section",
            "section_ref": "第三章 宽基 ETF 资金流向",
        },
    )
    assert ch_check.status_code == 200
    assert ch_check.json()["allowed"] is True

    # 7. Concurrent edit conflict -> merge writes back cleanly into real .docx
    target_oid = cite_ok.json()["visible_excerpts"][0]["object_id"]
    conf_resp = client.post(
        f"/api/research/report-runs/{run_id}/conflicts",
        json={
            "filename": "report.docx",
            "object_id": target_oid,
            "section_label": "第三章结论",
            "candidates": [
                {
                    "author": "strategy_lin",
                    "author_kind": "human",
                    "text": "第三章结论（人工稿）：宽基 ETF 资金转为小幅净流出，行业主题承接明显。",
                },
                {
                    "author": "strategy-agent",
                    "author_kind": "agent",
                    "text": "第三章结论（Agent稿）：宽基 ETF 资金净流入放缓至低位。",
                },
            ],
        },
    )
    assert conf_resp.status_code == 201
    conf_id = conf_resp.json()["conflict"]["id"]
    cand_id = conf_resp.json()["conflict"]["candidates"][0]["id"]

    merge_resp = client.post(
        f"/api/research/report-runs/{run_id}/conflicts/{conf_id}/merge",
        json={
            "selected_candidate_id": cand_id,
            "merged_by": "lead_huang",
            "apply_to_document": True,
        },
    )
    assert merge_resp.status_code == 200, merge_resp.text
    assert merge_resp.json()["conflict"]["status"] == "merged"
    assert merge_resp.json()["conflict"]["merged_revision"]
    # Verify real .docx updated by owner reading back
    owner_read = client.post(
        f"/api/research/report-runs/{run_id}/access-check",
        json={
            "principal_id": "lead_huang",
            "action": "read",
            "resource_scope": "report_body",
            "query": "小幅净流出",
        },
    ).json()
    assert owner_read["allowed"] is True
    assert any("小幅净流出" in ex["text"] for ex in owner_read["visible_excerpts"])


def test_phase4b_unified_library_kb_ingest_viewpoint_verification_and_acl_trace(api) -> None:
    """Phase 4B: configurable KB ingest, quantifiable vs qualitative viewpoints, earliest trace, and unified 4A ACL."""
    from io import BytesIO

    from docx import Document

    client, _, _ = api
    wf_id = "huaan-etf-weekly-p4b"
    created = client.post(
        "/api/research/report-workflows/quick-create",
        json={
            "workflow_id": wf_id,
            "name": "华安ETF周报-4B知识库与观点验证",
            "delivery_formats": ["docx"],
            "publish": True,
        },
    )
    assert created.status_code == 201, created.text

    # Configure space owner (personal default private) & knowledge policy
    client.put(
        f"/api/research/report-workflows/{wf_id}/access-policy",
        json={
            "space_type": "personal",
            "owner_id": "lead_huang",
            "admin_personal_access": "explicit_only",
            "default_member_actions": ["read"],
            "members": [],
        },
    )
    kpol = client.put(
        f"/api/research/report-workflows/{wf_id}/knowledge-policy",
        json={
            "auto_ingest_on_finalize": True,
            "ingest_scopes": ["formal_report", "sections", "charts_data", "viewpoints", "methods"],
            "include_drafts": False,
            "default_symbols": ["510300.SH", "宽基ETF"],
            "default_sector": "ETF资金流向",
            "default_tags": ["周报", "资金面"],
        },
    )
    assert kpol.status_code == 200

    # Upload period 1 (2026-W20) with quantifiable & qualitative viewpoints
    doc1 = Document()
    doc1.add_paragraph("■ 资金流向展望")
    doc1.add_paragraph("我们判断未来四周宽基 ETF 周均净流入低于此前四周，整体净流入放缓。")
    doc1.add_paragraph("近期资金面偏弱，短线情绪偏谨慎。")
    buf1 = BytesIO()
    doc1.save(buf1)
    up1 = client.post(
        "/api/research/report-runs/editor/upload",
        data={"period": "2026-W20", "workflow_id": wf_id, "title": "华安ETF周报W20"},
        files={
            "file": (
                "report.docx",
                buf1.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up1.status_code == 201, up1.text
    run1_id = up1.json()["id"]

    # Draft ingest blocked by default unless include_drafts or manual_override
    blocked_draft = client.post(
        f"/api/research/report-runs/{run1_id}/knowledge-ingest",
        json={"filename": "report.docx", "manual_override": False},
    )
    assert blocked_draft.status_code == 409

    # Finalize period 1 and ingest cleanly
    rev1 = {n: v[-1]["sha"] for n, v in up1.json()["editor"]["versions"].items()}
    sub1 = client.post(f"/api/research/report-runs/{run1_id}/editor/submit", json=rev1)
    assert sub1.status_code == 200
    app1 = client.post(
        f"/api/research/report-runs/{run1_id}/review",
        json={
            "decision": "approve",
            "notes": "W20定稿",
            "expected_updated_at": sub1.json()["updated"],
        },
    )
    assert app1.status_code == 200

    ing1 = client.post(
        f"/api/research/report-runs/{run1_id}/knowledge-ingest",
        json={
            "filename": "report.docx",
            "author": "主笔黄工",
            "chart_ref": "图3 宽基ETF周度净流入",
            "method_used": "ETF资金面四因子框架",
        },
    )
    assert ing1.status_code == 200, ing1.text
    vps1 = ing1.json()["viewpoints"]
    quant_vp = next(v for v in vps1 if "未来四周" in v["quote"])
    qual_vp = next(v for v in vps1 if "近期资金面偏弱" in v["quote"])
    assert quant_vp["classification"] == "quantifiable"
    assert qual_vp["classification"] == "qualitative_pending"

    # Upload & finalize period 2 (2026-W24) repeating slowdown theme
    doc2 = Document()
    doc2.add_paragraph("■ 资金流向复盘")
    doc2.add_paragraph(
        "延续此前判断，未来四周宽基 ETF 周均净流入仍低于此前四周，净流入放缓趋势确认。"
    )
    buf2 = BytesIO()
    doc2.save(buf2)
    up2 = client.post(
        "/api/research/report-runs/editor/upload",
        data={"period": "2026-W24", "workflow_id": wf_id, "title": "华安ETF周报W24"},
        files={
            "file": (
                "report.docx",
                buf2.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up2.status_code == 201
    run2_id = up2.json()["id"]
    rev2 = {n: v[-1]["sha"] for n, v in up2.json()["editor"]["versions"].items()}
    sub2 = client.post(f"/api/research/report-runs/{run2_id}/editor/submit", json=rev2)
    app2 = client.post(
        f"/api/research/report-runs/{run2_id}/review",
        json={
            "decision": "approve",
            "notes": "W24定稿",
            "expected_updated_at": sub2.json()["updated"],
        },
    )
    assert app2.status_code == 200
    assert (
        client.post(
            f"/api/research/report-runs/{run2_id}/knowledge-ingest",
            json={"filename": "report.docx", "author": "主笔黄工"},
        ).status_code
        == 200
    )

    # Verify earliest quantifiable viewpoint + attach post-publication correction note
    ver = client.post(
        f"/api/research/report-viewpoints/{quant_vp['id']}/verify",
        json={
            "outcome": "matured_correct",
            "actual_value": "周均净流入 +12.4 亿元",
            "benchmark_value": "此前四周周均 +31.8 亿元",
            "attribution": "correct_call",
            "review_note": "到期核算与原口径完全一致",
            "correction_note": "W20 后附口径勘误：剔除某单只货币ETF申赎干扰后结论不变",
        },
    )
    assert ver.status_code == 200
    assert ver.json()["viewpoint"]["status"] == "matured_correct"
    assert len(ver.json()["viewpoint"]["correction_notes"]) == 1

    # Earliest-origin trace for owner returns W20 first with verification & correction notes
    trace_owner = client.get(
        "/api/research/report-viewpoints/trace",
        params={"query": "净流入放缓", "symbol": "宽基ETF", "principal_id": "lead_huang"},
    )
    assert trace_owner.status_code == 200
    tb = trace_owner.json()
    assert tb["earliest_match"]["period"] == "2026-W20"
    assert tb["earliest_match"]["verification"]["outcome"] == "matured_correct"
    assert len(tb["earliest_match"]["correction_notes"]) == 1
    assert tb["scorecard"]["hit_rate"] == 1.0

    # Unified ACL (Item 30): share run1 with group:etf_readers -> visible in both library & trace; revoke -> gone in both
    sh = client.post(
        f"/api/research/report-runs/{run1_id}/shares",
        json={
            "principal_type": "group",
            "principal_id": "group:etf_readers",
            "role_preset": "group_reader",
            "actions": ["read", "agent_cite"],
            "resource_scope": "customer_pdf",
        },
    )
    assert sh.status_code == 201
    gid = sh.json()["grant"]["id"]

    lib_before = client.get(
        "/api/research/report-library/search",
        params={
            "query": "宽基",
            "symbol": "510300.SH",
            "principal_id": "reader_wang",
            "principal_groups": "group:etf_readers",
        },
    ).json()
    assert lib_before["total"] == 1
    assert lib_before["items"][0]["run_id"] == run1_id

    trace_before = client.get(
        "/api/research/report-viewpoints/trace",
        params={
            "query": "净流入放缓",
            "principal_id": "reader_wang",
            "principal_groups": "group:etf_readers",
        },
    ).json()
    assert trace_before["earliest_match"]["run_id"] == run1_id

    # Revoke share -> both report library & viewpoint trace immediately return empty!
    assert (
        client.post(
            f"/api/research/report-runs/{run1_id}/shares/{gid}/revoke",
            json={"reason": "4B统一权限撤权验收"},
        ).status_code
        == 200
    )
    lib_after = client.get(
        "/api/research/report-library/search",
        params={
            "query": "宽基",
            "symbol": "510300.SH",
            "principal_id": "reader_wang",
            "principal_groups": "group:etf_readers",
        },
    ).json()
    assert lib_after["total"] == 0
    trace_after = client.get(
        "/api/research/report-viewpoints/trace",
        params={
            "query": "净流入放缓",
            "principal_id": "reader_wang",
            "principal_groups": "group:etf_readers",
        },
    ).json()
    assert trace_after["earliest_match"] is None
    assert trace_after["timeline"] == []


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ("none", "registered"),
        ("approval", "changed"),
        ("file", "changed"),
        ("legacy", "reapproval"),
        ("duplicate", "reapproval"),
        ("unreadable", "reapproval"),
        ("ambiguous_history", "reapproval"),
        ("duplicate_retry", "changed"),
    ],
)
def test_delivery_missing_pins_approval_and_existing_files(monkeypatch, change, expected):
    from types import SimpleNamespace

    from app.research_web.report_workflows import delivery_plans as plans

    monkeypatch.setattr(plans, "_authorized", lambda *_: True)
    monkeypatch.setattr(plans, "_verify_file", lambda *_: True)
    manager = SimpleNamespace(runtime=SimpleNamespace(public_run=lambda row: row))
    row = {
        "id": "run",
        "finalization_status": "finalized",
        "finalization_binding": {"canonical_sha256": "a" * 64},
        "artifacts": [{"name": "report.docx", "sha256": "b" * 64}],
    }
    target = {
        "id": "target",
        "channel": "personal_library",
        "version_mode": "pinned_version",
        "formats": ["pdf", "docx"],
    }
    ex = {
        "targets_snapshot": [target],
        "results": [],
        "plan_id": None,
        "plan_require_finalized": True,
    }
    if change == "duplicate":
        row["artifacts"].append({"name": "second.docx", "sha256": "f" * 64})
    if change == "unreadable":
        row["artifacts"][0].pop("sha256")

        def unavailable(*args):
            raise OSError("unavailable")

        monkeypatch.setattr(plans, "_verify_file", unavailable)
    plans._evaluate(manager, row, "owner", ex, None, set(), 1)
    first = ex["results"][0]
    if change in ("duplicate", "unreadable"):
        row["artifacts"] = [{"name": "report.docx", "sha256": "d" * 64}]
        monkeypatch.setattr(plans, "_verify_file", lambda *_: True)
    else:
        assert first["status"] == "missing"
    if change == "ambiguous_history":
        first["manifest"].pop("missing_formats", None)
        first["manifest"]["files"] = []
    if change == "duplicate_retry":
        row["artifacts"].append({"name": "second.docx", "sha256": "f" * 64})
    if change == "approval":
        row["finalization_binding"]["canonical_sha256"] = "c" * 64
    if change == "file":
        row["artifacts"][0]["sha256"] = "d" * 64
    if change == "legacy":
        ex["results"][0]["manifest"] = None
    row["artifacts"].append({"name": "report.pdf", "sha256": "e" * 64})
    plans._evaluate(manager, row, "owner", ex, None, set(), 2)
    result = ex["results"][0]
    assert result["status"] == expected
    if change in ("duplicate", "unreadable"):
        assert first["status"] == "reapproval"
        assert result["attempt_count"] == 1
    if change == "none":
        assert len(result["manifest"]["files"]) == 2
        assert result["attempts"][0]["manifest"]["files"] == [row["artifacts"][0]]


def test_phase4c_reusable_delivery_plans_acl_check_and_selective_retry(api) -> None:
    """Phase 4C: reusable multi-target delivery plan, finalization & 4A ACL enforcement, and selective retry."""
    from io import BytesIO

    from docx import Document

    client, service, _ = api
    service.report_owner_authorizer = lambda: {"id": "lead_huang", "role": "admin", "enabled": True}
    wf_id = "huaan-etf-weekly-p4c"
    created = client.post(
        "/api/research/report-workflows/quick-create",
        json={
            "workflow_id": wf_id,
            "name": "华安ETF周报-4C多目标交付测试",
            "delivery_formats": ["docx"],
            "publish": True,
        },
    )
    assert created.status_code == 201, created.text

    # Configure space owner for 4A ACL
    client.put(
        f"/api/research/report-workflows/{wf_id}/access-policy",
        json={
            "space_type": "personal",
            "owner_id": "lead_huang",
            "admin_personal_access": "explicit_only",
            "default_member_actions": ["read"],
            "members": [],
        },
    )

    # 1. Save reusable 3-target delivery plan (Item 24 example)
    plan_resp = client.post(
        f"/api/research/report-workflows/{wf_id}/delivery-plans",
        json={
            "name": "周五周报三目标交付方案",
            "description": "个人完整报告与底稿、管理层一页摘要、客户已定稿 PDF",
            "targets": [
                {
                    "id": "tgt_personal_full",
                    "label": "个人完整报告+底稿",
                    "recipient": "lead_huang",
                    "channel": "personal_library",
                    "content_profile": "full_with_workbook",
                    "formats": ["docx", "xlsx"],
                },
                {
                    "id": "tgt_exec_summary",
                    "label": "管理层飞书摘要",
                    "recipient": "exec_group",
                    "channel": "feishu",
                    "content_profile": "executive_summary",
                    "formats": ["md", "html"],
                },
                {
                    "id": "tgt_client_pdf",
                    "label": "客户已定稿 PDF",
                    "recipient": "client_list",
                    "channel": "email",
                    "content_profile": "customer_final_pdf",
                    "formats": ["pdf"],
                    "require_finalized": True,
                },
            ],
        },
    )
    assert plan_resp.status_code == 201, plan_resp.text
    plan_id = plan_resp.json()["plan"]["id"]

    # 2. Upload draft period (not yet finalized)
    doc = Document()
    doc.add_paragraph("■ 华安 ETF 周报核心摘要")
    doc.add_paragraph("本周宽基 ETF 资金保持稳健配置节奏。")
    buf = BytesIO()
    doc.save(buf)
    up = client.post(
        "/api/research/report-runs/editor/upload",
        data={"period": "2026-W53", "workflow_id": wf_id, "title": "华安ETF周报4C"},
        files={
            "file": (
                "report.docx",
                buf.getvalue(),
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            )
        },
    )
    assert up.status_code == 201, up.text
    run_id = up.json()["id"]

    # 3. Executing on unfinalized draft blocks customer_final_pdf; unprivileged reader is blocked by 4A ACL
    draft_exec = client.post(
        f"/api/research/report-runs/{run_id}/deliveries/execute",
        json={"plan_id": plan_id, "principal_id": "lead_huang"},
    )
    assert draft_exec.status_code == 201
    draft_by_id = {r["target_id"]: r for r in draft_exec.json()["execution"]["results"]}
    assert draft_by_id["tgt_client_pdf"]["status"] == "blocked_not_finalized"
    assert draft_by_id["tgt_personal_full"]["status"] == "missing"
    assert "XLSX" in draft_by_id["tgt_personal_full"]["message"]

    acl_exec = client.post(
        f"/api/research/report-runs/{run_id}/deliveries/execute",
        json={"plan_id": plan_id, "principal_id": "unshared_guest"},
    )
    assert acl_exec.status_code == 403

    # Only the actual Word file is eligible for registration.
    revs = {n: v[-1]["sha"] for n, v in up.json()["editor"]["versions"].items()}
    sub = client.post(f"/api/research/report-runs/{run_id}/editor/submit", json=revs)
    assert sub.status_code == 200
    app = client.post(
        f"/api/research/report-runs/{run_id}/review",
        json={
            "decision": "approve",
            "notes": "4C定稿",
            "expected_updated_at": sub.json()["updated"],
        },
    )
    assert app.status_code == 200

    url = f"/api/research/report-runs/{run_id}/deliveries"
    results = client.post(url + "/execute", json={"plan_id": plan_id}).json()["execution"][
        "results"
    ]
    assert [r["status"] for r in results] == ["missing"] * 3
    assert "PDF" in results[-1]["message"]
    assert all(not r["delivered_files"] for r in results)
    target = {
        "id": "internal",
        "label": "正文",
        "recipient": "lead_huang",
        "channel": "personal_library",
        "content_profile": "report_only",
        "formats": ["docx"],
    }
    second = {**target, "id": "second", "label": "备阅"}
    assert client.post(url + "/execute", json={"targets": [target, target]}).status_code == 422
    assert (
        client.post(
            url + "/execute", json={"targets": [{**target, "formats": ["exe"]}]}
        ).status_code
        == 422
    )
    ex = client.post(
        url + "/execute", json={"targets": [target, second], "fail_target_ids": ["second"]}
    ).json()["execution"]
    assert [r["status"] for r in ex["results"]] == ["registered", "failed"]
    assert ex["results"][0]["manifest"]["files"][0]["sha256"] == next(iter(revs.values()))
    assert ex["counts"]["delivered"] == 0
    retry = url + "/" + ex["id"] + "/retry-failed"
    rb = client.post(retry, json={}).json()
    assert rb["retried_target_ids"] == ["second"]
    assert [len(r["attempts"]) for r in rb["execution"]["results"]] == [1, 2]
    assert client.post(retry, json={}).json()["retried_target_ids"] == []
    grouped = client.post(
        url + "/execute",
        json={
            "targets": [
                {**target, "group_id": "g"},
                {**second, "group_id": "g", "formats": ["pdf"]},
            ]
        },
    ).json()["execution"]
    assert [r["status"] for r in grouped["results"]] == ["paused", "missing"]
    assert (
        client.post(url + "/execute", json={"targets": [{**target, "expires_at": 1}]}).json()[
            "execution"
        ]["results"][0]["status"]
        == "expired"
    )
    assert client.get(url).json()["latest_finalized_run_id"] == run_id
    plans = f"/api/research/report-workflows/{wf_id}/delivery-plans"
    definition = {"name": "收件范围测试", "targets": [target]}
    saved = client.post(plans, json=definition).json()["plan"]["id"]
    failed = client.post(
        url + "/execute", json={"plan_id": saved, "fail_target_ids": ["internal"]}
    ).json()["execution"]
    assert failed["results"][0]["status"] == "failed"
    assert (
        client.post(
            plans,
            json={**definition, "plan_id": saved, "targets": [{**target, "recipient": "new"}]},
        ).status_code
        == 201
    )
    recheck = client.post(url + "/" + failed["id"] + "/retry-failed", json={}).json()["execution"]
    assert recheck["results"][0]["status"] == "reapproval"
    assert recheck["results"][0]["recipient"] == "lead_huang"
    assert (
        client.post(
            url + "/execute",
            json={"targets": [{**target, "channel": "email", "version_mode": "latest_finalized"}]},
        ).status_code
        == 422
    )
    assert (
        client.post(url + "/execute", json={"targets": [{**target, "channel": "email"}]}).json()[
            "execution"
        ]["results"][0]["status"]
        == "reapproval"
    )
    assert client.get(url).status_code == 200
    service.report_owner_authorizer = lambda: {
        "id": "unshared_guest",
        "role": "admin",
        "enabled": True,
    }
    assert client.get(url).status_code == 403
    assert (
        client.post(retry, json={"is_admin": True, "principal_id": "lead_huang"}).status_code == 403
    )
    service.report_owner_authorizer = lambda: {"id": "lead_huang", "role": "admin", "enabled": True}
    manager = service.report_workflows
    from app.research_web.report_workflows import delivery_plans

    store = delivery_plans._load_store(manager)
    legacy = {
        **ex,
        "id": "legacy",
        "results": [{**r, "status": "delivered"} for r in ex["results"]],
    }
    legacy.pop("principal")
    for result in legacy["results"]:
        result.pop("attempts")
        result.pop("manifest")
    store["executions"]["legacy"] = legacy
    delivery_plans._save_store(manager, store)
    old = next(e for e in client.get(url).json()["executions"] if e["id"] == "legacy")
    assert old["counts"]["registered"] == 2 and old["counts"]["delivered"] == 0
    assert client.post(url + "/legacy/retry-failed", json={}).status_code == 409
    path, _ = manager.harness.artifact_file(run_id, next(iter(revs)))
    path.write_bytes(b"replacement")
    history = client.get(url).json()["executions"]
    previous = next(e for e in history if e["id"] == ex["id"])
    assert previous["results"][0]["status"] == "changed"
    assert previous["results"][0]["manifest"] == ex["results"][0]["manifest"]

    # Delete plan works cleanly
    del_resp = client.delete(f"/api/research/report-workflows/{wf_id}/delivery-plans/{plan_id}")
    assert del_resp.status_code == 200


@pytest.fixture
def submitted(tmp_path):
    service = NS(store=Store(tmp_path))
    catalog = ReportWorkflowService(tmp_path)
    runtime = ReportWorkflowRuntime(service, catalog, None)
    manager = NS(
        catalog=catalog,
        service=service,
        runtime=runtime,
        harness=ExternalHarnessCoordinator(service, catalog, runtime),
    )
    service.report_workflows = manager
    request = NS(app=NS(state=NS(research=service)))
    principal = "bd0c7ff9-1017-4bd5-87dd-077415b66c75"
    service.report_owner_authorizer = lambda: {"id": principal, "role": "admin", "enabled": True}
    manager.require_weekly_owner = lambda: resolve_primary_owner(service)
    cat = manager.catalog
    rid = "f" * 32
    name = "approved.pdf"
    out = cat.root / "runs" / rid / "outputs"
    out.mkdir(parents=True)
    doc = Canvas(str(out / name))
    doc.drawString(80, 700, "Synthetic R27")
    doc.save()
    body = (out / name).read_bytes()
    with cat._exclusive():
        cat.data["workflows"]["weekly"] = {"id": "weekly"}
        cat.data["runs"][rid] = {
            "id": rid,
            "workflow_id": "weekly",
            "execution_mode": "external_harness",
            "status": "awaiting_review",
            "artifacts": [{"name": name, "valid": True}],
        }
        cat._save()
    run = manager.harness.review_run(rid, decision="approve")["run"]
    assert manager.harness.verify_external_finalization(run)
    app = FastAPI()
    app.include_router(routes.router)
    app.state.research = service

    @app.exception_handler(StoreError)
    async def denied(request, exc):
        return JSONResponse({"code": exc.code}, status_code=exc.status)

    client = TestClient(app)
    url = "/api/research/report-runs/" + rid + "/deliveries"

    def post(payload, key, action="execute", status=None, endpoint=None):
        res = client.post(
            (endpoint or url) + "/" + action,
            json=payload,
            headers={"Idempotency-Key": key} if key else {},
        )
        assert res.status_code == (status or (201 if action == "execute" else 200)), (
            res.status_code,
            res.text[:300],
        )
        return res.json()

    local = {"id": "L", "recipient": "owner", "label": "local", "formats": ["pdf"]}
    # A default personal policy does not grant its owner rights to an administrator.
    post({"targets": [local], "is_admin": True}, "unbound", status=403)
    acl.save_workflow_access_policy("weekly", acl.AccessPolicyUpdate(owner_id=principal), request)
    return NS(
        post=post, client=client, url=url, local=local, request=request, file=out / name, body=body
    )


def test_concurrent_registration_and_retry(submitted):
    s = submitted
    payload = {"targets": [s.local, dict(s.local, id="F")], "fail_target_ids": ["F"]}
    with ThreadPoolExecutor(2) as pool:
        pair = list(pool.map(lambda _: s.post(payload, "same"), range(2)))
    ex = pair[0]["execution"]
    assert pair[1]["execution"] == ex
    assert len(s.client.get(s.url).json()["executions"]) == 1
    retry = ex["id"] + "/retry-failed"
    with ThreadPoolExecutor(2) as pool:
        attempts = list(
            pool.map(lambda _: s.post({"fail_target_ids": ["F"]}, "attempt", retry), range(2))
        )
    assert sorted(len(r["retried_target_ids"]) for r in attempts) == [0, 1]
    assert all(r["execution"]["retry_count"] == 1 for r in attempts)
    s.post({}, "attempt", retry, 409)
    ok = s.post({}, "recover", retry)
    assert ok["retried_target_ids"] == ["F"]
    assert [r["attempt_count"] for r in ok["execution"]["results"]] == [1, 3]
    assert s.post({}, "recover", retry)["retried_target_ids"] == []
    noop = s.post({}, "noop", retry)
    assert noop["execution"]["retry_count"] == 2 and not noop["retried_target_ids"]
    assert s.post({}, "noop", retry)["replayed"]
    s.post(dict(payload, note="changed"), "same", status=409)
    assert s.post(payload, "new")["execution"]["id"] != ex["id"]
    assert s.post(payload, None)["execution"]["id"] != s.post(payload, None)["execution"]["id"]
    assert s.post(payload, "same")["replayed"]


@pytest.mark.parametrize("delete", [False, True])
def test_saved_plan_after_recovery(submitted, delete):
    s = submitted
    path = "/api/research/report-workflows/weekly/delivery-plans"
    plan = {"plan_id": "dplan_a", "name": "synthetic", "targets": [s.local]}
    assert s.client.post(path, json=plan).status_code == 201
    payload = {"plan_id": "dplan_a", "fail_target_ids": ["L"]}
    ex = s.post(payload, "plan")["execution"]
    retry = ex["id"] + "/retry-failed"
    assert s.post({}, "restore", retry)["retried_target_ids"] == ["L"]
    assert s.post({}, "restore", retry)["replayed"]
    if delete:
        assert s.client.delete(path + "/dplan_a").is_success
        s.post(payload, "fresh", status=404)
    else:
        plan["targets"][0]["recipient"] = "second"
        assert s.client.post(path, json=plan).status_code == 201
    s.post(payload, "plan", status=409)
    s.post({}, "restore", retry, 409)
    history = s.client.get(s.url).json()["executions"]
    assert len(history) == 1 and history[0]["retry_count"] == 1
    assert history[0]["results"][0]["attempt_count"] == 2


def test_recheck_source_and_owner(submitted):
    s = submitted
    payload = {"targets": [s.local], "fail_target_ids": ["L"]}
    ex = s.post(payload, "same")["execution"]
    retry = ex["id"] + "/retry-failed"
    s.post({}, "restore", retry)
    s.file.write_bytes(s.body + b"changed")
    s.post(payload, "same", status=409)
    s.post({}, "restore", retry, 409)
    s.file.write_bytes(s.body)
    acl.save_workflow_access_policy("weekly", acl.AccessPolicyUpdate(owner_id="other"), s.request)
    s.post(payload, "same", status=403)
    s.post({}, "restore", retry, 403)
    s.post(dict(payload, principal_id="other", is_admin=True), "forged", status=403)


def test_invalid_submission_key(submitted):
    s = submitted
    for values in [[" "], ["x" * 129], ["a", "b"]]:
        response = s.client.post(
            s.url + "/execute",
            json={"targets": [s.local]},
            headers=[("Idempotency-Key", v) for v in values],
        )
        assert response.status_code == 422
    assert not s.client.get(s.url).json()["executions"]


def test_corrupt_index_preserved(submitted):
    s = submitted
    payload = {"targets": [s.local]}
    s.post(payload, "index")
    path = plans._store_path(s.request.app.state.research.report_workflows)
    damaged = b'{"plans":{},"executions":{},"submissions":[]}'
    path.write_bytes(damaged)
    s.post(payload, "index", status=503)
    assert path.read_bytes() == damaged


@pytest.mark.parametrize("delete", [False, True])
def test_changed_plan_before_recovery(submitted, delete):
    s = submitted
    path = "/api/research/report-workflows/weekly/delivery-plans"
    plan = {"plan_id": "dplan_a", "name": "synthetic", "targets": [s.local]}
    assert s.client.post(path, json=plan).status_code == 201
    payload = {"plan_id": "dplan_a", "fail_target_ids": ["L"]}
    ex = s.post(payload, "create")["execution"]
    retry = ex["id"] + "/retry-failed"
    failed = {"fail_target_ids": ["L"]}
    s.post(failed, "failed", retry)
    if delete:
        assert s.client.delete(path + "/dplan_a").is_success
    else:
        plan["targets"][0]["recipient"] = "second"
        assert s.client.post(path, json=plan).status_code == 201
    s.post(failed, "failed", retry, 409)
    for key in ("fresh", None):
        s.post({}, key, retry, 409)
    history = s.client.get(s.url).json()["executions"]
    assert len(history) == 1 and history[0]["retry_count"] == 1
    assert history[0]["results"][0]["attempt_count"] == 2


def test_supplement_requires_new_retry_key(submitted):
    s = submitted
    cat = s.request.app.state.research.report_workflows.catalog
    rid = "c" * 32
    url = s.url.replace("f" * 32, rid)
    with cat._exclusive():
        cat.data["runs"][rid] = {
            "id": rid,
            "workflow_id": "weekly",
            "execution_mode": "external_harness",
            "status": "completed",
            "artifacts": [],
        }
        cat._save()
    ex = s.post({"targets": [s.local]}, "create", endpoint=url)["execution"]
    assert ex["results"][0]["status"] == "missing"
    retry = ex["id"] + "/retry-failed"
    s.post({}, "check", retry, endpoint=url)
    out = cat.root / "runs" / rid / "outputs"
    out.mkdir(parents=True)
    (out / s.file.name).write_bytes(s.body)
    with cat._exclusive():
        cat.data["runs"][rid]["artifacts"] = [
            {"name": s.file.name, "valid": True, "sha256": hashlib.sha256(s.body).hexdigest()}
        ]
        cat._save()
    assert s.post({}, "check", retry, endpoint=url)["replayed"]
    restored = s.post({}, "added", retry, endpoint=url)
    assert restored["retried_target_ids"] == ["L"]
    assert restored["execution"]["results"][0]["status"] == "registered"


@pytest.mark.asyncio
async def test_correction_requires_own_durable_receipt(submitted, tmp_path, monkeypatch):
    from copy import deepcopy

    from app.research_web.automation.attempt_dispatcher import AttemptDispatcher
    from app.research_web.automation.models import AutomationCreate
    from app.research_web.automation.service import AutomationService, _canonical_sha
    from app.research_web.report_workflows.delivery_corrections import correction_plan
    from app.research_web.report_workflows.delivery_presend import LiveDelivery, check_pdf
    from app.research_web.report_workflows.delivery_tracking import approve, track
    from app.research_web.report_workflows.delivery_window import CorrectionWindows

    s = submitted
    manager = s.request.app.state.research.report_workflows
    catalog = manager.catalog
    target = dict(
        s.local, channel="email", recipient="reader", content_profile="customer_final_pdf"
    )
    calls = []
    channel = {"id": "delivery-a", "revision": "v1", "configured": True, "enabled": True}
    key = channel["id"]

    async def transport(_, event):
        calls.append(event["event_id"])

    def reopen():
        return AutomationService(
            Store(tmp_path / "receipts"),
            scheduler=False,
            target_resolver=lambda *_: {"version": 2, "sha256": "a" * 64},
            channel_store=NS(get=lambda _: channel),
            dispatcher=NS(deliver=None),
            attempts_dispatcher=AttemptDispatcher(transport=transport),
        )

    service = reopen()
    auto = service.create(
        AutomationCreate.model_validate(
            {
                "name": "correction",
                "target_kind": "skill",
                "target_id": "company-research",
                "target_version": 2,
                "target_sha256": "a" * 64,
                "input_template": "synthetic",
                "workspace_id": "research",
                "output_formats": ["md"],
                "schedule": {"kind": "daily", "timezone": "Asia/Shanghai", "hour": 9, "minute": 0},
                "delivery": {"channel_ids": [key], "include_attachments": False},
            }
        )
    )

    def register(rid, pdf):
        url = f"/api/research/report-runs/{rid}/deliveries"
        ex = s.post({"targets": [target]}, "same-key", endpoint=url)["execution"]
        result = ex["results"][0]
        assert result["status"] == "reapproval"
        manifest = result["manifest"]
        row = service._new_run(
            auto["id"], trigger="schedule", scheduled_for=None, retry_of=None, status="completed"
        )
        event = {
            "event_id": "automation-event-" + row["id"],
            "status": "completed",
            "session_url": None,
            "summary": "",
        }
        identity = {"account": "A", "target_id": target["id"], "revision": channel["revision"]}
        row.pop("delivery_receipts")
        row.update(
            report_run_id=rid,
            delivery_status="pending",
            delivery_event_sha256=_canonical_sha(event),
            delivery_targets={key: {**identity, "status": "pending", "attempts": []}},
        )
        scope = {
            **identity,
            "execution_id": row["id"],
            "channel_id": key,
            "members": ["reader"],
            "sources": {"src": "allow"},
            "license_digest": "d" * 64,
            "event_sha256": row["delivery_event_sha256"],
            "required": "delivered",
            "expires_at": time.time() + 3600,
            "manifest": manifest,
        }
        version = {
            "account": "A",
            "workflow": "weekly",
            "period": "p",
            "run_id": rid,
            "approval_digest": manifest["approval_digest"],
            "blocks": {"body": manifest["files"][0]["sha256"]},
            "original": "available",
        }
        return NS(
            id=row["id"],
            scope=scope,
            version=version,
            event=event,
            plan=ex["targets_snapshot"][0],
            pdf=pdf,
        )

    def check(v, approval):
        return check_pdf(
            approval,
            v.event,
            v.pdf.name,
            attempt_id=None,
            read=v.pdf.read_bytes,
            track=track,
            resolve=lambda: LiveDelivery(
                v.scope,
                service._run_row(v.id),
                catalog.data["runs"][v.version["run_id"]],
                True,
                True,
                v.plan,
            ),
        )

    async def dispatch(v, approval):
        assert check(v, approval) == "ready"
        row = service._run_row(v.id)
        await service._deliver_attempts(row["definition_snapshot"], row)
        return row["delivery_targets"][key]["attempts"][-1]["id"]

    old = register("f" * 32, s.file)
    original = approve(old.scope, time.time())
    prior = await dispatch(old, original)
    assert service.record_delivery_receipt(old.id, key, prior, "delivered")
    snapshot = deepcopy(service._run_row(old.id))
    evidence = track(original, old.scope, snapshot, old.id, time.time())
    assert evidence["complete"]
    history = {
        "account": "A",
        "target_id": target["id"],
        "run_id": old.version["run_id"],
        "approval_digest": old.version["approval_digest"],
        "medium": "attachment",
        "evidence": evidence["evidence"],
    }

    rid = "b" * 32
    pdf = catalog.root / "runs" / rid / "outputs" / s.file.name
    pdf.parent.mkdir(parents=True)
    doc = Canvas(str(pdf))
    doc.drawString(80, 700, "Corrected R27")
    doc.save()
    with catalog._exclusive():
        catalog.data["runs"][rid] = {
            "id": rid,
            "workflow_id": "weekly",
            "execution_mode": "external_harness",
            "status": "awaiting_review",
            "artifacts": [{"name": pdf.name, "valid": True}],
        }
        catalog._save()
    manager.harness.review_run(rid, decision="approve")
    new = register(rid, pdf)
    assert check(new, original) == "reapproval"
    approved = approve(new.scope, time.time())

    def outstanding():
        record = {
            "approval": approved,
            "scope": new.scope,
            "execution": service._run_row(new.id),
            "automatic": True,
        }
        plan = correction_plan(
            old.version,
            new.version,
            [history],
            {},
            executions={target["id"]: record},
            execution_ids={target["id"]: new.id},
            now=time.time(),
        )
        assert plan["targets"][0]["action"] == ("verify" if plan["outstanding"] else "completed")
        return plan["outstanding"]

    with monkeypatch.context() as patch:
        patch.setitem(new.scope, "sources", {})
        assert check(new, approved) == "blocked"
    current = await dispatch(new, approved)
    row = service._run_row(new.id)
    await service._deliver_attempts(row["definition_snapshot"], row)
    assert track(approved, new.scope, row, new.id, time.time())["evidence"] == "accepted"
    assert check(new, approved) == "verify" and outstanding() == [target["id"]]
    assert not service.record_delivery_receipt(new.id, key, prior, "delivered")
    assert not service.record_delivery_receipt(old.id, key, current, "delivered")

    def fail():
        raise OSError("receipt write failed")

    with monkeypatch.context() as patch:
        patch.setattr(service.store, "save", fail)
        with pytest.raises(OSError, match="receipt write failed"):
            service.record_delivery_receipt(new.id, key, current, "delivered")
    assert outstanding() == [target["id"]]
    service = reopen()
    assert outstanding() == [target["id"]] and check(new, approved) == "verify"
    CorrectionWindows(manager, lambda *_: "reviewer").open_window(
        rid, hashlib.sha256(pdf.read_bytes()).hexdigest(), "review", basis="pending"
    )
    service = reopen()
    assert outstanding() == [target["id"]]
    path = f"/api/research/report-runs/{rid}/deliveries"
    live = s.client.get(path).json()["executions"][0]
    assert live["results"][0]["reason_code"] == "delivery_correction_hold"
    assert (
        s.post({}, "hold", live["id"] + "/retry-failed", 409, endpoint=path)["code"]
        == "delivery_correction_hold"
    )
    assert service.record_delivery_receipt(new.id, key, current, "delivered")
    assert not service.record_delivery_receipt(new.id, key, current, "delivered")
    service = reopen()
    assert not outstanding() and check(new, approved) == "hold"
    assert service._run_row(old.id) == snapshot
    assert calls == [old.event["event_id"], new.event["event_id"]]


@pytest.mark.parametrize("key", ["", "supplement"])
def test_supplement_live_counts_and_history(submitted, monkeypatch, key):
    s = submitted
    manager = s.request.app.state.research.report_workflows
    cat = manager.catalog
    rid = "c" * 32
    url = s.url.replace("f" * 32, rid)
    output = cat.root / "runs" / rid / "outputs"
    output.mkdir(parents=True)

    def artifact(name, raw):
        (output / name).write_bytes(raw)
        return {"name": name, "valid": True, "sha256": hashlib.sha256(raw).hexdigest()}

    now = time.time()
    monkeypatch.setattr(plans, "time", NS(time=lambda: now))
    with cat._exclusive():
        cat.data["runs"][rid] = {
            "id": rid,
            "workflow_id": "weekly",
            "execution_mode": "external_harness",
            "status": "completed",
            "artifacts": [artifact("initial.pdf", s.body)],
        }
        cat._save()
    targets = [{**s.local, "expires_at": now + 30}, {**s.local, "id": "add", "formats": ["md"]}]
    ex = s.post({"targets": targets}, key, endpoint=url)["execution"]
    assert [r["status"] for r in ex["results"]] == ["registered", "missing"]
    with cat._exclusive():
        cat.data["runs"][rid]["artifacts"].append(artifact("add.md", b"synthetic attachment"))
        cat._save()
    now += 60
    retry = ex["id"] + "/retry-failed"
    response = s.post({}, key, retry, endpoint=url)
    assert response["retried_target_ids"] == ["add"]
    live = response["execution"]
    assert live == s.client.get(url).json()["executions"][0]
    assert [r["status"] for r in live["results"]] == ["expired", "registered"]
    assert live["results"][0]["reason_code"] == "expired"
    assert live["counts"] == {
        "registered": 1,
        "blocked": 1,
        "delivered": 0,
        "failed": 0,
        "total": 2,
    }
    stored = plans._load_store(manager)["executions"][ex["id"]]
    assert stored["results"][0]["attempts"] == ex["results"][0]["attempts"]
    assert stored["results"][0]["status"] == "registered"
    assert stored["results"][1]["attempt_count"] == 2
    assert "reason_code" not in stored["results"][0]
    if key:
        s.post({}, key, retry, 409, endpoint=url)
        assert plans._load_store(manager)["executions"][ex["id"]] == stored


def test_hold_survives_catalog_restart(submitted, tmp_path):
    from app.research_web.report_workflows.delivery_window import CorrectionWindows

    s = submitted
    manager = s.request.app.state.research.report_workflows
    rid = "f" * 32
    rev = hashlib.sha256(s.body).hexdigest()
    payload = {"targets": [s.local, {**s.local, "id": "F"}], "fail_target_ids": ["F"]}
    ex = s.post(payload, "original")["execution"]
    before = plans._load_store(manager)
    original = manager.catalog
    w = CorrectionWindows(manager, lambda *_: "reviewer")
    w.open_window(rid, rev, "changed", basis="review")
    for minor in [False, True]:
        if minor:
            w.review_window(
                rid, rev, "changed", impact="minor", basis="format", expected_sequence=1
            )
        manager.catalog = ReportWorkflowService(tmp_path)
        manager.runtime = ReportWorkflowRuntime(manager.service, manager.catalog, None)
        manager.harness = ExternalHarnessCoordinator(
            manager.service, manager.catalog, manager.runtime
        )
        w = CorrectionWindows(manager, lambda *_: "reviewer")
        assert manager.catalog is not original
        retry = ex["id"] + "/retry-failed"
        for key in ("", "retry"):
            assert s.post({}, key, retry, 409)["code"] == "delivery_correction_hold"
        assert s.post(payload, "original", status=409)["code"] == "delivery_correction_hold"
        current = s.client.get(s.url).json()["executions"][0]
        assert current["counts"]["blocked"] == 2
        for old, result in zip(ex["results"], current["results"], strict=True):
            assert (
                result["status"] == "paused" and result["reason_code"] == "delivery_correction_hold"
            )
            assert old["attempts"] == result["attempts"]
        assert plans._load_store(manager) == before


def test_skip_list_requires_delivery_evidence(submitted):
    s = submitted
    manager = s.request.app.state.research.report_workflows
    payload = {
        "targets": [{**s.local, "id": name} for name in ("legacy", "confirmed", "add")],
        "fail_target_ids": ["add"],
    }
    ex = s.post(payload, "initial")["execution"]
    store = plans._load_store(manager)
    legacy, confirmed, _ = store["executions"][ex["id"]]["results"]
    legacy.update(status="delivered", attempts=[], attempt_count=0)
    confirmed.update(status="delivered")
    confirmed["attempts"][-1].update(status="delivered")
    plans._save_store(manager, store)
    for replay in (False, True):
        response = s.post({}, "retry", ex["id"] + "/retry-failed")
        assert response["replayed"] is replay
        live = response["execution"]
        assert live == s.client.get(s.url).json()["executions"][0]
        assert live["counts"]["delivered"] == 1
        assert response["skipped_delivered_ids"] == ["confirmed"]
        assert plans._load_store(manager)["executions"][ex["id"]]["results"][0] == legacy
