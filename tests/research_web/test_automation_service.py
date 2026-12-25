from __future__ import annotations

import asyncio
from contextlib import nullcontext
from copy import deepcopy
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.research_web.automation.models import AutomationCreate, AutomationError
from app.research_web.automation.readiness import check_readiness
from app.research_web.automation.service import AutomationService
from app.research_web.market_store import MarketStoreCancelled, OperationOutcome, operation_context
from app.research_web.market_store.models import DatasetIdentity, StoreScope
from app.research_web.store import Store, StoreError


def automation_body(**updates):
    value = {
        "name": "每日公司研究",
        "target_kind": "skill",
        "target_id": "company-research",
        "target_version": 2,
        "target_sha256": "a" * 64,
        "input_template": "研究华安基金，并仅使用锁定资料。",
        "workspace_id": "research",
        "output_formats": ["md"],
        "mcp_tools": [],
        "schedule": {
            "kind": "daily",
            "timezone": "Asia/Shanghai",
            "hour": 9,
            "minute": 0,
        },
        "delivery": {"channel_ids": [], "include_attachments": False},
    }
    value.update(updates)
    return AutomationCreate.model_validate(value)


@pytest.mark.asyncio
async def test_create_locks_resolved_version_and_is_disabled(tmp_path):
    service = AutomationService(
        Store(tmp_path),
        target_resolver=lambda _kind, _id, _version: {
            "version": 2,
            "sha256": "a" * 64,
            "formats": ["md"],
        },
        executor=lambda *_args, **_kwargs: None,
        scheduler=False,
        now=lambda: datetime(2026, 9, 11, tzinfo=UTC),
    )

    created = service.create(automation_body())

    assert created["enabled"] is False
    assert created["target"] == {
        "kind": "skill",
        "id": "company-research",
        "version": 2,
        "sha256": "a" * 64,
    }
    assert created["next_run_at"] is None


@pytest.mark.asyncio
async def test_tick_coalesces_all_missed_times_into_one_latest_run(tmp_path):
    executions = []

    async def execute(automation, run):
        executions.append((automation["id"], run["scheduled_for"]))
        return {"status": "completed", "session_id": "session-1", "summary": "done"}

    service = AutomationService(
        Store(tmp_path),
        target_resolver=lambda *_args: {"version": 2, "sha256": "a" * 64},
        executor=execute,
        scheduler=False,
        now=lambda: datetime(2026, 9, 11, 1, tzinfo=UTC),
    )
    created = service.create(automation_body())
    service.enable(created["id"])
    service.store.data["automations"][created["id"]]["next_run_at"] = "2026-09-01T01:00:00+00:00"
    service.store.save()

    await service.tick(datetime(2026, 9, 11, 2, tzinfo=UTC))
    await service.wait_for_idle()

    runs = service.list_runs()["items"]
    assert len(runs) == 1
    assert len(executions) == 1
    assert runs[0]["trigger"] == "schedule"
    assert service.get(created["id"])["next_run_at"] > "2026-09-11T02:00:00"


@pytest.mark.asyncio
async def test_overlap_is_recorded_without_starting_second_execution(tmp_path):
    gate = __import__("asyncio").Event()

    async def execute(_automation, _run):
        await gate.wait()
        return {"status": "completed", "session_id": "session-1"}

    service = AutomationService(
        Store(tmp_path),
        target_resolver=lambda *_args: {"version": 2, "sha256": "a" * 64},
        executor=execute,
        scheduler=False,
    )
    created = service.create(automation_body())
    first = await service.run(created["id"])
    second = await service.run(created["id"])
    gate.set()
    await service.wait_for_idle()

    assert first["research_status"] == "queued"
    assert second["research_status"] == "skipped_overlap"


@pytest.mark.asyncio
async def test_version_drift_blocks_run_and_manual_retry_keeps_link(tmp_path):
    current_sha = "b" * 64
    service = AutomationService(
        Store(tmp_path),
        target_resolver=lambda *_args: {"version": 2, "sha256": current_sha},
        executor=lambda *_args: None,
        scheduler=False,
    )
    created = service.create(automation_body(target_sha256=current_sha))
    current_sha = "c" * 64

    blocked = await service.run(created["id"])
    retried = await service.retry(blocked["id"])

    assert blocked["research_status"] == "blocked_version"
    assert retried["research_status"] == "blocked_version"
    assert retried["retry_of"] == blocked["id"]


def test_scheduled_run_rejects_mcp_tool_without_unattended_read_permission(tmp_path):
    service = AutomationService(
        Store(tmp_path),
        target_resolver=lambda *_args: {"version": 2, "sha256": "a" * 64},
        executor=lambda *_args: None,
        scheduler=False,
    )
    body = automation_body(
        mcp_tools=[
            {
                "installation_id": "mcp-installation-" + "1" * 32,
                "version": "1.0.0",
                "tool_name": "read_weather",
                "schema_sha256": "b" * 64,
                "risk_tier": "read_only",
                "allow_unattended": False,
            }
        ]
    )

    with pytest.raises(AutomationError, match="无人值守"):
        service.create(body)


def test_create_rejects_missing_or_disabled_delivery_channels(tmp_path):
    class Channels:
        def get(self, channel_id):
            if channel_id == "delivery-disabled":
                return {"id": channel_id, "enabled": False, "configured": True}
            raise AutomationError("交付渠道不存在", "delivery_channel_not_found", 404)

    service = AutomationService(
        Store(tmp_path),
        target_resolver=lambda *_args: {"version": 2, "sha256": "a" * 64},
        executor=lambda *_args: None,
        channel_store=Channels(),
        dispatcher=SimpleNamespace(deliver=None),
        scheduler=False,
    )

    for channel_id in ("delivery-missing", "delivery-disabled"):
        with pytest.raises(AutomationError, match="交付渠道"):
            service.create(
                automation_body(
                    delivery={"channel_ids": [channel_id], "include_attachments": False}
                )
            )


@pytest.mark.asyncio
async def test_delivery_failure_never_changes_completed_research_result(tmp_path):
    class Channels:
        def get(self, _channel_id):
            raise AutomationError("交付渠道不可用", "delivery_channel_not_found", 404)

    service = AutomationService(
        Store(tmp_path),
        target_resolver=lambda *_args: {"version": 2, "sha256": "a" * 64},
        executor=lambda *_args: {
            "status": "completed",
            "session_id": "session-1",
            "summary": "完成",
        },
        channel_store=Channels(),
        dispatcher=SimpleNamespace(deliver=None),
        scheduler=False,
    )
    created = service.create(automation_body())
    service.store.data["automations"][created["id"]]["delivery"] = {
        "channel_ids": ["delivery-missing"],
        "include_attachments": False,
    }

    await service.run(created["id"])
    await service.wait_for_idle()

    run = service.list_runs()["items"][0]
    assert run["research_status"] == "completed"
    assert run["delivery_status"] == "failed"
    assert run["delivery_failure_code"] == "delivery_channel_not_found"


@pytest.mark.asyncio
async def test_service_stop_during_delivery_keeps_completed_research_result(tmp_path):
    entered = asyncio.Event()

    class Channels:
        def get(self, channel_id):
            return {"id": channel_id, "enabled": True, "configured": True}

    class Dispatcher:
        async def deliver(self, _run, _channel, _event):
            entered.set()
            await asyncio.Event().wait()

    service = AutomationService(
        Store(tmp_path),
        target_resolver=lambda *_args: {"version": 2, "sha256": "a" * 64},
        executor=lambda *_args: {"status": "completed", "session_id": "session-1"},
        channel_store=Channels(),
        dispatcher=Dispatcher(),
        scheduler=False,
    )
    created = service.create(
        automation_body(delivery={"channel_ids": ["delivery-1"], "include_attachments": False})
    )

    await service.run(created["id"])
    await entered.wait()
    await service.close()

    run = service.list_runs()["items"][0]
    assert run["research_status"] == "completed"
    assert run["delivery_status"] == "failed"
    assert run["delivery_failure_code"] == "service_stopped"


@pytest.mark.asyncio
async def test_start_resumes_pending_delivery_without_rerunning_research(tmp_path):
    delivered = []

    class Channels:
        def get(self, channel_id):
            return {"id": channel_id, "enabled": True, "configured": True}

    class Dispatcher:
        async def deliver(self, run, channel, event):
            delivered.append((run["id"], channel["id"], event["event_id"]))
            return {"status": "delivered", "attempts": 1, "failure_code": None}

    service = AutomationService(
        Store(tmp_path),
        target_resolver=lambda *_args: {"version": 2, "sha256": "a" * 64},
        executor=lambda *_args: pytest.fail("completed research must not rerun"),
        channel_store=Channels(),
        dispatcher=Dispatcher(),
        scheduler=False,
    )
    created = service.create(
        automation_body(delivery={"channel_ids": ["delivery-1"], "include_attachments": False})
    )
    run = service._new_run(
        created["id"], trigger="schedule", scheduled_for=None, retry_of=None, status="completed"
    )
    run.update(session_id="session-existing", delivery_status="pending")
    service.store.save()

    await service.start()
    await service.wait_for_idle()

    restored = service.list_runs()["items"][0]
    assert restored["research_status"] == "completed"
    assert restored["delivery_status"] == "delivered"
    assert delivered == [(run["id"], "delivery-1", f"automation-event-{run['id']}")]


@pytest.mark.asyncio
async def test_start_resumes_confirmed_running_session_and_completes(tmp_path):
    store = Store(tmp_path)
    details = iter(
        [
            {"status": "running", "can_cancel": True},
            {
                "status": "completed",
                "can_cancel": False,
                "messages": [{"role": "assistant", "text": "完成摘要"}],
            },
        ]
    )

    class Research:
        async def detail(self, _session_id):
            return next(details)

    service = AutomationService(
        store,
        research=Research(),
        target_resolver=lambda *_args: {"version": 2, "sha256": "a" * 64},
        scheduler=False,
        sleep=lambda _delay: __import__("asyncio").sleep(0),
    )
    created = service.create(automation_body())
    run = service._new_run(
        created["id"], trigger="manual", scheduled_for=None, retry_of=None, status="running"
    )
    run["session_id"] = "session-existing"
    store.save()

    await service.start()
    await service.wait_for_idle()

    resumed = service.list_runs()["items"][0]
    assert resumed["research_status"] == "completed"
    assert resumed["summary"] == "完成摘要"


@pytest.fixture
def migration_case(tmp_path):
    store = Store(tmp_path)
    manifest = SimpleNamespace(
        model_dump=lambda mode="json": {
            "workflow_id": "weekly-report",
            "name": "周报",
            "version": 3,
            "delivery": {"formats": ["docx"]},
        }
    )
    catalog = SimpleNamespace(
        _exclusive=nullcontext,
        data={
            "workflows": {
                "weekly-report": {
                    "current_version": 3,
                    "schedule": {
                        "kind": "weekly",
                        "enabled": True,
                        "timezone": "Asia/Shanghai",
                        "weekday": 4,
                        "hour": 18,
                        "minute": 0,
                        "next_run_at": "2026-09-11T10:00:00+00:00",
                    },
                }
            }
        },
        manifest=lambda _workflow_id, _version: manifest,
        _save=lambda: None,
    )
    research = SimpleNamespace(report_workflows=SimpleNamespace(catalog=catalog))
    service = AutomationService(
        store, research=research, scheduler=False, now=lambda: datetime(2026, 9, 10, tzinfo=UTC)
    )
    return service, catalog


def test_report_schedule_migration_saves_automation_before_disabling_legacy(migration_case):
    service, catalog = migration_case
    snapshots = []
    catalog._save = lambda: snapshots.append(
        (
            catalog.data["workflows"]["weekly-report"]["schedule"]["enabled"],
            service.list()["items"][0]["enabled"],
        )
    )
    before = deepcopy(catalog.data)
    preview = service.preview_report_schedule_migrations()
    item = preview["items"][0]
    assert (
        item["eligible"]
        and item["automation_next_run_at"]
        == item["legacy_next_run_at"]
        == item["saved_next_run_at"]
    )
    assert catalog.data == before and not service.list()["items"] and not snapshots
    applied = service.apply_report_schedule_migrations(["weekly-report"])

    assert preview["items"][0]["workflow_id"] == "weekly-report"
    automation = service.list()["items"][0]
    assert automation["target"]["version"] == 3
    assert snapshots == [(False, False)]
    assert automation["enabled"] is True
    assert catalog.data["workflows"]["weekly-report"]["schedule"]["enabled"] is False
    assert applied["migrated"][0]["automation_id"] == automation["id"]


def test_transfer_restores_catalog_when_store_stays_unwritable(migration_case, monkeypatch):
    service, catalog = migration_case
    persisted = []

    def unavailable():
        raise OSError("unavailable")

    def save_catalog():
        persisted.append(catalog.data["workflows"]["weekly-report"]["schedule"]["enabled"])
        monkeypatch.setattr(service.store, "save", unavailable)

    catalog._save = save_catalog
    with pytest.raises(AutomationError, match="恢复不完整"):
        service.apply_report_schedule_migrations(["weekly-report"])
    assert persisted == [False, True]
    assert not service.list()["items"]


def test_report_schedule_migration_rolls_back_both_indexes_on_failure(tmp_path):
    store = Store(tmp_path)
    catalog = SimpleNamespace(
        _exclusive=nullcontext,
        data={
            "workflows": {
                "broken": {
                    "current_version": 1,
                    "schedule": {
                        "kind": "weekly",
                        "enabled": True,
                        "timezone": "Asia/Shanghai",
                        "weekday": 0,
                        "hour": 9,
                        "minute": 0,
                    },
                }
            }
        },
        manifest=lambda *_args: (_ for _ in ()).throw(OSError("unavailable")),
        _save=lambda: None,
    )
    before = deepcopy(catalog.data)
    service = AutomationService(
        store,
        research=SimpleNamespace(report_workflows=SimpleNamespace(catalog=catalog)),
        scheduler=False,
    )

    with pytest.raises(AutomationError, match="迁移失败"):
        service.apply_report_schedule_migrations(["broken"])

    assert service.list()["items"] == []
    assert catalog.data == before


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"next_run_at": "2026-09-04T10:00:00+00:00"}, "schedule_time_mismatch"),
        ({"owner_id": "owner"}, "schedule_owner_required"),
        ({"dispatch_mode": "mcp_pull"}, "schedule_external_dispatch"),
        ({"next_run_at": None}, "schedule_migration_invalid"),
        ({"kind": "once", "once_at": "2026-09-01T00:00:00+00:00"}, "schedule_time_mismatch"),
    ],
)
def test_simulation_blocks_unsafe_transfer(migration_case, changes, reason):
    service, catalog = migration_case
    assert service.preview_report_schedule_migrations()["items"][0]["eligible"]
    catalog.data["workflows"]["weekly-report"]["schedule"].update(changes)
    before = deepcopy(catalog.data)
    item = service.preview_report_schedule_migrations()["items"][0]
    assert not item["eligible"] and item["reason"] == reason
    with pytest.raises(AutomationError, match="迁移失败"):
        service.apply_report_schedule_migrations(["weekly-report"])
    assert catalog.data == before and not service.list()["items"]


def test_transfer_crossing_due_time_rolls_back(migration_case):
    service, catalog = migration_case
    before = deepcopy(catalog.data)

    def advance_clock():
        service.now = lambda: datetime(2026, 9, 11, 10, tzinfo=UTC)

    catalog._save = advance_clock
    with pytest.raises(AutomationError, match="迁移失败"):
        service.apply_report_schedule_migrations(["weekly-report"])
    assert catalog.data == before and not service.list()["items"]


@pytest.mark.asyncio
@pytest.mark.parametrize("target_kind", ["skill", "workflow", "report_workflow"])
async def test_native_run_reference_is_on_disk_before_monitor_wait(tmp_path, target_kind):
    """Use production create/send, not manually prefilled Run references."""
    monitoring = asyncio.Event()
    blocked = asyncio.Event()
    calls = {"create": 0, "send": 0, "report_start": 0}

    class ReportRuntime:
        catalog = SimpleNamespace(data={"runs": {}})

        async def start_run(self, _workflow_id, *, trigger, version):
            assert trigger == "automation" and version == 2
            calls["report_start"] += 1
            self.catalog.data["runs"]["report-native-1"] = {
                "id": "report-native-1",
                "workflow_id": _workflow_id,
                "version": version,
                "trigger": trigger,
                "status": "running",
                "session_id": None,
            }
            return {"id": "report-native-1", "session_id": None}

        def _run(self, report_id):
            assert report_id == "report-native-1"
            monitoring.set()
            return {
                "id": report_id,
                "workflow_id": "company-research",
                "version": 2,
                "status": "running",
                "session_id": None,
                "trigger": "automation",
            }

    class Research:
        report_workflows = SimpleNamespace(runtime=ReportRuntime())

        async def create(self, mode, _title):
            assert mode == "claw"
            calls["create"] += 1
            return {"id": "claw-native-1"}

        async def send(self, session_id, _text, _key, **_kwargs):
            assert session_id == "claw-native-1"
            persisted = Store(tmp_path).data["automation_runs"]
            assert any(item["session_id"] == session_id for item in persisted.values())
            calls["send"] += 1
            return {"accepted": True}

        async def detail(self, session_id):
            assert session_id == "claw-native-1"
            monitoring.set()
            await blocked.wait()
            return {"status": "running"}

    service = AutomationService(
        Store(tmp_path),
        research=Research(),
        target_resolver=lambda *_args: {"version": 2, "sha256": "a" * 64},
        scheduler=False,
        sleep=lambda _delay: blocked.wait(),
    )
    automation = service.create(automation_body(target_kind=target_kind))
    run = await service.run(automation["id"])
    try:
        await asyncio.wait_for(monitoring.wait(), 2)
        disk_run = Store(tmp_path).data["automation_runs"][run["id"]]
        assert disk_run["research_status"] == "running"
        if target_kind == "report_workflow":
            assert disk_run["report_run_id"] == "report-native-1"
            assert calls == {"create": 0, "send": 0, "report_start": 1}
        else:
            assert disk_run["session_id"] == "claw-native-1"
            assert calls == {"create": 1, "send": 1, "report_start": 0}
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_reference_save_failure_prevents_native_submission_and_rolls_back_memory(tmp_path):
    calls = []
    store = Store(tmp_path)

    class Research:
        async def create(self, *_args):
            calls.append("create")
            return {"id": "claw-created"}

        async def send(self, *_args, **_kwargs):
            calls.append("send")
            return {"accepted": True}

        async def detail(self, *_args):
            return {"status": "completed"}

    service = AutomationService(
        store,
        research=Research(),
        scheduler=False,
        target_resolver=lambda *_args: {"version": 2, "sha256": "a" * 64},
    )
    automation = service.create(automation_body())
    original_save = store.save

    def reject_reference_save():
        if any(row.get("session_id") for row in store.data["automation_runs"].values()):
            raise StoreError("controlled reference write failure")
        original_save()

    store.save = reject_reference_save
    run = await service.run(automation["id"])
    await service.wait_for_idle()
    result = next(item for item in service.list_runs()["items"] if item["id"] == run["id"])
    assert calls == ["create"]
    assert result["session_id"] is None
    assert result["research_status"] == "failed"
    assert result["failure_code"] == "automation_reference_persistence_failed"
    assert Store(tmp_path).data["automation_runs"][run["id"]]["session_id"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("native_status", ["idle", "created", None, "unknown"])
async def test_resume_without_native_execution_evidence_fails_closed(tmp_path, native_status):
    calls = []

    class Research:
        async def detail(self, _session_id):
            calls.append("detail")
            return {"status": native_status}

        async def create(self, *_args):
            pytest.fail("recovery must not create another native session")

        async def send(self, *_args, **_kwargs):
            pytest.fail("recovery must not resubmit an unconfirmed prompt")

    store = Store(tmp_path)
    service = AutomationService(
        store,
        research=Research(),
        scheduler=False,
        sleep=lambda _delay: asyncio.sleep(0),
        target_resolver=lambda *_args: {"version": 2, "sha256": "a" * 64},
    )
    automation = service.create(automation_body())
    run = service._new_run(
        automation["id"],
        trigger="manual",
        scheduled_for=None,
        retry_of=None,
        status="running",
    )
    run["session_id"] = "created-but-unconfirmed"
    store.save()
    try:
        await service.start()
        await asyncio.wait_for(service.wait_for_idle(), 0.2)
        recovered = next(item for item in service.list_runs()["items"] if item["id"] == run["id"])
        assert recovered["research_status"] == "interrupted"
        assert recovered["failure_code"] == "native_submission_unconfirmed"
        assert calls == ["detail"]
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_report_recovery_keeps_report_validation_as_fact_source(tmp_path):
    report_reads = []
    session_reads = []
    store = Store(tmp_path)

    class ReportRuntime:
        def _run(self, report_id):
            report_reads.append(report_id)
            return {
                "id": report_id,
                "workflow_id": "company-research",
                "version": 2,
                "status": "completed",
                "session_id": "claw-report-session",
                "artifacts": [{"id": "validated-report", "name": "report.docx"}],
            }

    class Research:
        report_workflows = SimpleNamespace(runtime=ReportRuntime())

        async def detail(self, session_id):
            session_reads.append(session_id)
            return {"status": "completed", "files": [], "messages": []}

    service = AutomationService(
        store,
        research=Research(),
        scheduler=False,
        target_resolver=lambda *_args: {"version": 2, "sha256": "a" * 64},
    )
    automation = service.create(automation_body(target_kind="report_workflow"))
    run = service._new_run(
        automation["id"],
        trigger="manual",
        scheduled_for=None,
        retry_of=None,
        status="running",
    )
    run.update(report_run_id="owned-report-run", session_id="claw-report-session")
    store.save()
    await service.start()
    await service.wait_for_idle()
    recovered = service.list_runs()["items"][0]
    assert report_reads == ["owned-report-run"]
    assert session_reads == []
    assert recovered["artifacts"] == [{"id": "validated-report", "name": "report.docx"}]


@pytest.mark.asyncio
@pytest.mark.parametrize("changed", [{"workflow_id": "unrelated"}, {"version": 3}])
async def test_report_recovery_rejects_unrelated_run_identity(tmp_path, changed):
    class Runtime:
        def _run(self, run_id):
            return {
                "id": run_id,
                "workflow_id": "company-research",
                "version": 2,
                "status": "completed",
                "session_id": None,
                "artifacts": [],
                **changed,
            }

    store = Store(tmp_path)
    service = AutomationService(
        store,
        research=SimpleNamespace(report_workflows=SimpleNamespace(runtime=Runtime())),
        scheduler=False,
        target_resolver=lambda *_args: {"version": 2, "sha256": "a" * 64},
    )
    automation = service.create(automation_body(target_kind="report_workflow"))
    run = service._new_run(
        automation["id"],
        trigger="manual",
        scheduled_for=None,
        retry_of=None,
        status="running",
    )
    run["report_run_id"] = "referenced-report"
    store.save()
    await service.start()
    await service.wait_for_idle()
    recovered = service.list_runs()["items"][0]
    assert recovered["research_status"] == "interrupted"
    assert recovered["failure_code"] == "automation_reference_conflict"


@pytest.mark.asyncio
@pytest.mark.parametrize("reply", [None, {"accepted": False}])
async def test_unconfirmed_native_admission_does_not_enter_success_monitor(tmp_path, reply):
    calls = []

    class Research:
        async def create(self, *_args):
            calls.append("create")
            return {"id": "unconfirmed-native"}

        async def send(self, *_args, **_kwargs):
            calls.append("send")
            return reply

        async def detail(self, *_args):
            calls.append("detail")
            return {"status": "completed"}

    service = AutomationService(
        Store(tmp_path),
        research=Research(),
        scheduler=False,
        target_resolver=lambda *_args: {"version": 2, "sha256": "a" * 64},
    )
    automation = service.create(automation_body())
    await service.run(automation["id"])
    await service.wait_for_idle()
    run = service.list_runs()["items"][0]
    assert calls == ["create", "send"]
    assert run["research_status"] == "interrupted"
    assert run["failure_code"] == "native_submission_unconfirmed"


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["skill", "report_workflow"])
@pytest.mark.parametrize("reference", [None, "", 3])
async def test_missing_native_identity_never_submits_or_cancels_unknown_work(
    tmp_path, kind, reference
):
    calls = []

    class Runtime:
        catalog = SimpleNamespace(data={"runs": {}})

        async def start_run(self, *_args, **_kwargs):
            calls.append("report_start")
            return {"id": reference, "session_id": None}

        def _run(self, run_id):
            calls.append("report_monitor")
            return {
                "id": run_id,
                "workflow_id": "company-research",
                "version": 2,
                "status": "completed",
                "session_id": None,
                "artifacts": [],
            }

        async def cancel(self, _run_id):
            calls.append("cancel")

    class Research:
        report_workflows = SimpleNamespace(runtime=Runtime())

        async def create(self, *_args):
            calls.append("create")
            return {"id": reference}

        async def send(self, *_args, **_kwargs):
            calls.append("send")
            return {"accepted": True}

        async def detail(self, *_args):
            calls.append("detail")
            return {"status": "completed"}

    service = AutomationService(
        Store(tmp_path),
        research=Research(),
        scheduler=False,
        target_resolver=lambda *_args: {"version": 2, "sha256": "a" * 64},
    )
    automation = service.create(automation_body(target_kind=kind))
    await service.run(automation["id"])
    await service.wait_for_idle()
    assert calls == ["report_start" if kind == "report_workflow" else "create"]
    run = service.list_runs()["items"][0]
    assert run["research_status"] == "failed"
    assert run["failure_code"] == "automation_reference_invalid"


@pytest.mark.asyncio
async def test_report_session_discovered_during_monitor_is_checkpointed(tmp_path):
    observed = asyncio.Event()
    blocked = asyncio.Event()

    class Runtime:
        catalog = SimpleNamespace(data={"runs": {}})
        reads = 0

        async def start_run(self, *_args, **_kwargs):
            self.catalog.data["runs"]["report-late-session"] = {
                "id": "report-late-session",
                "workflow_id": "company-research",
                "version": 2,
                "trigger": "automation",
                "status": "running",
                "session_id": None,
            }
            return {"id": "report-late-session", "session_id": None}

        def _run(self, run_id):
            self.reads += 1
            if self.reads == 1:
                return dict(self.catalog.data["runs"][run_id])
            observed.set()
            return {
                "id": run_id,
                "workflow_id": "company-research",
                "version": 2,
                "trigger": "automation",
                "status": "running",
                "session_id": "discovered-claw-session",
            }

    service = AutomationService(
        Store(tmp_path),
        scheduler=False,
        sleep=lambda _delay: blocked.wait(),
        research=SimpleNamespace(report_workflows=SimpleNamespace(runtime=Runtime())),
        target_resolver=lambda *_args: {"version": 2, "sha256": "a" * 64},
    )
    automation = service.create(automation_body(target_kind="report_workflow"))
    run = await service.run(automation["id"])
    try:
        await asyncio.wait_for(observed.wait(), 2)
        disk = Store(tmp_path).data["automation_runs"][run["id"]]
        assert disk["report_run_id"] == "report-late-session"
        assert disk["session_id"] == "discovered-claw-session"
    finally:
        await service.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("foreign", [True, False])
async def test_initial_stale_report_reference_never_cancels_existing_work(tmp_path, foreign):
    cancelled = []
    existing = {
        "id": "old-report",
        "workflow_id": "unrelated" if foreign else "company-research",
        "version": 99 if foreign else 2,
        "trigger": "automation",
        "status": "running",
    }

    class Runtime:
        catalog = SimpleNamespace(data={"runs": {"old-report": existing}})

        async def start_run(self, *_args, **_kwargs):
            return dict(existing)

        def _run(self, _run_id):
            return dict(existing)

        async def cancel(self, run_id):
            cancelled.append(run_id)
            existing["status"] = "cancelled"

    store = Store(tmp_path)
    service = AutomationService(
        store,
        scheduler=False,
        research=SimpleNamespace(report_workflows=SimpleNamespace(runtime=Runtime())),
        target_resolver=lambda *_args: {"version": 2, "sha256": "a" * 64},
    )
    automation = service.create(automation_body(target_kind="report_workflow"))
    save = store.save

    def failed_reference_write():
        if any(row.get("report_run_id") for row in store.data["automation_runs"].values()):
            raise StoreError("controlled checkpoint failure")
        save()

    store.save = failed_reference_write
    await service.run(automation["id"])
    await service.wait_for_idle()
    assert cancelled == []
    assert existing["status"] == "running"
    assert service.list_runs()["items"][0]["failure_code"] == "automation_reference_conflict"


@pytest.mark.asyncio
async def test_initial_checkpoint_failure_stops_only_verified_new_report(tmp_path):
    old = {"id": "old", "workflow_id": "unrelated", "version": 1, "status": "running"}
    cancelled = []

    class Runtime:
        catalog = SimpleNamespace(data={"runs": {"old": old}})

        async def start_run(self, target_id, *, version, trigger):
            row = {
                "id": "new",
                "workflow_id": target_id,
                "version": version,
                "trigger": trigger,
                "status": "queued",
                "session_id": None,
            }
            self.catalog.data["runs"]["new"] = row
            return dict(row)

        def _run(self, run_id):
            return dict(self.catalog.data["runs"][run_id])

        async def cancel(self, run_id):
            cancelled.append(run_id)
            self.catalog.data["runs"][run_id]["status"] = "cancelled"

    store = Store(tmp_path)
    service = AutomationService(
        store,
        scheduler=False,
        research=SimpleNamespace(report_workflows=SimpleNamespace(runtime=Runtime())),
        target_resolver=lambda *_args: {"version": 2, "sha256": "a" * 64},
    )
    automation = service.create(automation_body(target_kind="report_workflow"))
    save = store.save

    def reject_reference_save():
        if any(row.get("report_run_id") for row in store.data["automation_runs"].values()):
            raise StoreError("controlled checkpoint failure")
        save()

    store.save = reject_reference_save
    await service.run(automation["id"])
    await service.wait_for_idle()
    assert cancelled == ["new"]
    assert old["status"] == "running"
    assert service.list_runs()["items"][0]["report_run_id"] is None
    assert (
        service.list_runs()["items"][0]["failure_code"] == "automation_reference_persistence_failed"
    )


@pytest.mark.asyncio
async def test_weekly_transfer_runs_once_for_repeated_tick(migration_case):
    service, catalog = migration_case
    executions = []

    async def execute(automation, run):
        executions.append((automation["target"]["id"], run["scheduled_for"]))
        return {"status": "completed", "summary": "fixture"}

    service.executor = execute
    service.apply_report_schedule_migrations(["weekly-report"])
    assert not catalog.data["workflows"]["weekly-report"]["schedule"]["enabled"]
    due = datetime(2026, 9, 11, 10, tzinfo=UTC)
    await asyncio.gather(service.tick(due), service.tick(due))
    await service.wait_for_idle()
    assert executions == [("weekly-report", due.isoformat())]
    assert len(service.list_runs()["items"]) == 1


T = datetime(2026, 12, 22, 8, tzinfo=UTC)
MIN = timedelta(minutes=1)
SCOPE = StoreScope("owner", "licensed", "src", "c" * 64)
DATA = DatasetIdentity("bars", "stock", "CN", "daily", "CNY", "none", "none", "d" * 64)


@dataclass(frozen=True)
class Result:
    status: str = "ready"
    reason: str = "verified"
    known_at: datetime | None = T
    ready_at: datetime | None = T + 2 * MIN
    version: str | None = "a" * 64
    evidence_refs: tuple[str, ...] = ("capture-1", "validation-1")


def check(result=Result(), **changes):
    args = {
        "actor": "user",
        "scope": SCOPE,
        "source_id": "src",
        "dataset": DATA,
        "target_period": T.date(),
        "as_of": T + 5 * MIN,
        "deadline": T + 6 * MIN,
        "reader": object(),
        "query_readiness": Mock(return_value=result),
    }
    return check_readiness(**(args | changes))


def test_tick_rechecks_authorization_and_never_infers_ready():
    pending = Result("pending", "verifying", None, None, None, ())
    denied = replace(pending, status="blocked", reason="denied")
    query = Mock(side_effect=[pending, Result(), denied, PermissionError("private")])
    reader = object()
    args = {
        "query_readiness": query,
        "reader": reader,
        "as_of": (T + 5 * MIN).astimezone(timezone(timedelta(hours=8))),
    }
    first = check(**args)
    assert first.status == "pending" and first.fact_id is None
    with pytest.raises(ValueError):
        first.request_id(1)
    query.assert_called_once_with(
        actor="user",
        scope=SCOPE,
        source_id="src",
        dataset=DATA,
        target_period=T.date(),
        as_of=T + 5 * MIN,
        reader=reader,
    )
    assert check(**args).evidence_refs == Result().evidence_refs
    assert check(**args).reason == "denied"
    assert check(**args).reason == "query_failed"
    assert check(reader=None).status == "blocked"


def test_deadline_and_required_clock():
    assert check(deadline=T + 5 * MIN).status == "ready"
    assert (
        check(Result("pending", "waiting", T, None, None, ()), deadline=T + 5 * MIN).reason
        == "deadline_exceeded"
    )
    query = Mock()
    assert check(deadline=T, query_readiness=query).status == "blocked"
    query.assert_not_called()
    for key in ("as_of", "deadline"):
        with pytest.raises(ValueError):
            check(**{key: T.replace(tzinfo=None)})


def test_inconsistent_results_block_without_request():
    for changes in [
        {"status": "unknown"},
        {"reason": " "},
        {"known_at": None},
        {"ready_at": None},
        {"known_at": T + 3 * MIN},
        {"ready_at": T + 6 * MIN},
        {"known_at": T.replace(tzinfo=None)},
        {"version": "A" * 64},
        {"version": "a" * 63},
        {"version": None},
        {"evidence_refs": ()},
        {"evidence_refs": (" ",)},
        {"evidence_refs": ("x", "x")},
        {"evidence_refs": ["x"]},
        {"status": "pending"},
    ]:
        decision = check(replace(Result(), **changes))
        assert decision.status == "blocked" and decision.fact_id is None, changes
        assert decision.reason == "invalid_evidence"


def test_fact_identity_ignores_revalidation_and_separates_authority():
    original = check()
    assert (
        original.fact_id
        == check(Result(ready_at=T + 4 * MIN, evidence_refs=("new",)), as_of=T + 6 * MIN).fact_id
    )
    assert original.request_id(1) != original.request_id(2)
    for changes in [
        {"actor": "other"},
        {"scope": replace(SCOPE, entitlement_scope="other")},
        {"source_id": "other"},
        {"dataset": replace(DATA, asset="other")},
        {"target_period": (T - timedelta(days=1)).date()},
        {"result": Result(version="b" * 64)},
    ]:
        assert original.fact_id != check(**changes).fact_id


@pytest.mark.asyncio
async def test_concurrent_checks_restart_and_revision(tmp_path):
    service, app, plan, version, executions = offline_plan(tmp_path)

    def submit(snapshot=Result()):
        return app.run(
            plan["id"], request_id=check(snapshot).request_id(version), expected_version=version
        )

    first, second = await asyncio.gather(submit(), submit())
    await app.wait_for_idle()
    assert first["id"] == second["id"] and executions == [first["id"]]
    app = service()
    assert (await submit())["id"] == first["id"]
    revised = await submit(Result(version="b" * 64))
    await app.wait_for_idle()
    assert revised["id"] != first["id"] and executions == [first["id"], revised["id"]]


def test_cancellation_preserves_operation_outcome():
    outcome = OperationOutcome(committed=False, cancelled=True)
    with pytest.raises(MarketStoreCancelled) as caught:
        check(query_readiness=Mock(side_effect=MarketStoreCancelled(outcome)))
    assert caught.value.outcome is outcome


def offline_plan(tmp_path):
    executions = []

    async def execute(_plan, run):
        executions.append(run["id"])
        return {"status": "completed", "session_id": "offline"}

    def service():
        return AutomationService(
            Store(tmp_path),
            target_resolver=lambda *_: {"version": 2, "sha256": "a" * 64},
            executor=execute,
            scheduler=False,
            now=lambda: T,
        )

    app = service()
    plan = app.create(
        AutomationCreate.model_validate(
            {
                "name": "test",
                "target_kind": "skill",
                "target_id": "company-research",
                "target_version": 2,
                "target_sha256": "a" * 64,
                "input_template": "offline",
                "workspace_id": "research",
                "output_formats": ["md"],
                "mcp_tools": [],
                "schedule": {"kind": "daily", "timezone": "Asia/Shanghai", "hour": 9, "minute": 0},
                "delivery": {"channel_ids": [], "include_attachments": False},
            }
        )
    )
    app.enable(plan["id"])
    version = app.get(plan["id"])["definition_version"]
    return service, app, plan, version, executions


@pytest.mark.asyncio
async def test_warehouse_to_automation(tmp_path):
    from app.research_web.datahub.readiness import ReadinessReader, query_readiness
    from tests.research_web.test_datahub_warehouse import ReadinessTests

    warehouse = ReadinessTests()
    warehouse.setUp()
    warehouse.commit(*warehouse.facts)
    service, app, plan, version, executions = offline_plan(tmp_path)
    cutoff = warehouse.t + 2 * MIN

    def tick(at=cutoff):
        return check_readiness(
            actor="alice",
            scope=warehouse.scope,
            source_id=warehouse.scope.source,
            dataset=warehouse.dataset,
            target_period=warehouse.period,
            as_of=at,
            deadline=cutoff,
            reader=ReadinessReader(warehouse.service, warehouse.lookup),
            query_readiness=query_readiness,
        )

    def submit():
        return app.run(plan["id"], request_id=tick().request_id(version), expected_version=version)

    assert tick(cutoff - MIN).status == "pending"
    first, duplicate = await asyncio.gather(submit(), submit())
    await app.wait_for_idle()
    assert duplicate["id"] == first["id"] and executions == [first["id"]]
    app = service()
    warehouse.changes = {"validation_ref": "revalidated"}
    assert (await submit())["id"] == first["id"]
    warehouse.commit(
        replace(warehouse.facts[0], source_version="v2", value_json="2", ingested_at=cutoff)
    )
    revision = await submit()
    await app.wait_for_idle()
    assert revision["id"] != first["id"]
    warehouse.allowed = False
    warehouse.lookup.reset_mock()
    assert tick().reason == "access_denied"
    with pytest.raises(ValueError, match="dependency_not_ready"):
        submit()
    assert tick(cutoff + MIN).reason == "deadline_exceeded"
    warehouse.lookup.assert_not_called()
    assert executions == [first["id"], revision["id"]]
    warehouse.allowed = True

    def revoke_after_read(key, at):
        proof = warehouse.receipt(key, at)
        warehouse.allowed = False
        return proof

    warehouse.lookup.side_effect = revoke_after_read
    decision = tick()
    assert (decision.status, decision.reason) == ("blocked", "access_denied")
    assert decision.version is decision.fact_id is decision.known_at is decision.ready_at is None
    assert decision.evidence_refs == ()
    with pytest.raises(ValueError, match="dependency_not_ready"):
        decision.request_id(version)

    warehouse.allowed = True
    cancelled = MarketStoreCancelled(OperationOutcome(False, True))
    warehouse.lookup.side_effect = cancelled
    with pytest.raises(MarketStoreCancelled) as caught:
        tick()
    assert caught.value is cancelled

    with operation_context() as context:

        def cancel_after_read(key, at):
            proof = warehouse.receipt(key, at)
            context.cancel()
            return proof

        warehouse.lookup.side_effect = cancel_after_read
        with pytest.raises(MarketStoreCancelled):
            tick().request_id(version)
    assert executions == [first["id"], revision["id"]]


@pytest.mark.asyncio
@pytest.mark.parametrize("resume", [True, False])
@pytest.mark.parametrize("checkpoint", ["sending", "delivered", "cancel", "completion"])
@pytest.mark.parametrize("persistent", [False, True])
async def test_recovery_delivery_checkpoint_isolated(
    tmp_path, monkeypatch, resume, checkpoint, persistent
):
    sent = []
    research = []
    failures = []

    async def detail(session_id):
        research.append(session_id)
        return {"status": "completed", "messages": [{"role": "assistant", "text": "完成"}]}

    def execute(*_):
        research.append("new")
        return {"status": "completed", "summary": "完成"}

    async def deliver(run, channel, event):
        if checkpoint == "completion":
            stored = service().list_runs()["items"][0]
            assert stored["research_status"] == "completed"
            assert stored["delivery_status"] == "pending"
        sent.append(channel["id"])
        if checkpoint == "cancel":
            raise asyncio.CancelledError
        return {"status": "delivered", "attempts": 1}

    def service():
        return AutomationService(
            Store(tmp_path),
            scheduler=False,
            research=SimpleNamespace(detail=detail),
            executor=execute,
            channel_store=SimpleNamespace(
                get=lambda cid: {"id": cid, "enabled": True, "configured": True}
            ),
            dispatcher=SimpleNamespace(deliver=deliver),
            target_resolver=lambda *_: {"version": 2, "sha256": "a" * 64},
        )

    app = service()
    plan = app.create(
        automation_body(delivery={"channel_ids": ["a"], "include_attachments": False})
    )
    if resume:
        row = app._new_run(
            plan["id"], trigger="schedule", scheduled_for=None, retry_of=None, status="running"
        )
        row["session_id"] = "existing"
        app.store.save()
    save = app.store.save

    def fault():
        for run in app.store.data["automation_runs"].values():
            state = run.get("delivery_receipts", {}).get("a", {}).get("status")
            if checkpoint == "completion":
                match = run["research_status"] == "completed" and not failures
            elif checkpoint == "cancel":
                match = persistent and run.get("delivery_failure_code") == "service_stopped"
            else:
                match = state == checkpoint and not failures
            if match or (persistent and failures):
                failures.append(state)
                raise StoreError("offline", "storage_unavailable", 503)
        save()

    monkeypatch.setattr(app.store, "save", fault)
    if resume:
        await app.start()
    else:
        await app.run(plan["id"])
    if checkpoint == "cancel":
        with pytest.raises(asyncio.CancelledError):
            await app.wait_for_idle()
    elif checkpoint == "completion" and persistent:
        with pytest.raises(StoreError):
            await app.wait_for_idle()
    else:
        await app.wait_for_idle()
    assert not app.tasks
    assert app.list_runs()["items"][0]["research_status"] == "completed"
    disk = service().list_runs()["items"][0]
    if checkpoint == "completion":
        assert failures == [None] * (2 if persistent else 1)
        assert sent == ([] if persistent else ["a"])
        if persistent:
            assert disk["research_status"] == "running"
            for _ in range(2):
                restored = service()
                await restored.start()
                await restored.wait_for_idle()
                item = restored.list_runs()["items"][0]
                assert item["research_status"] == ("completed" if resume else "interrupted")
                assert sent == (["a"] if resume else [])
                assert research == (["existing", "existing"] if resume else ["new"])
            return
        assert disk["research_status"] == "completed" and disk["summary"] == "完成"
        assert disk["delivery_status"] == "delivered"
        restored = service()
        await restored.start()
        await restored.wait_for_idle()
        assert sent == ["a"] and research == (["existing"] if resume else ["new"])
        return
    assert disk["research_status"] == "completed" and disk["summary"] == "完成"
    if checkpoint == "cancel":
        assert disk["delivery_status"] == ("pending" if persistent else "failed")
        if not persistent:
            assert disk["delivery_failure_code"] == "service_stopped"
    else:
        assert disk["delivery_status"] == "pending"
    assert len(sent) == int(checkpoint != "sending")
    for _ in range(2):
        restored = service()
        await restored.start()
        await restored.wait_for_idle()
        item = restored.list_runs()["items"][0]
        assert item["research_status"] == "completed"
        if persistent and checkpoint != "sending":
            assert item["delivery_receipts"]["a"]["manual_required"] is True
        if checkpoint == "sending" or (checkpoint == "delivered" and not persistent):
            assert item["delivery_status"] == "delivered"
        assert len(sent) == 1
        assert research == (["existing"] if resume else ["new"])


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["webhook", "feishu_app"])
@pytest.mark.parametrize("change", ["cancel", "revoke", "revision", "allow"])
async def test_business_connection_guard(tmp_path, monkeypatch, kind, change):
    import threading

    from test_automation_schedule import _offline_delivery

    from app.research_web.automation import transport

    loop = asyncio.get_running_loop()
    opened, closed = asyncio.Event(), asyncio.Event()
    release = threading.Event()
    revision = ["old"]
    requests = []

    class Connection(transport._PinnedHTTPSConnection):
        def connect(self):
            self.token = kind == "feishu_app" and not requests
            if not self.token:
                loop.call_soon_threadsafe(opened.set)
                assert release.wait(5)

        def request(self, *args, **kwargs):
            requests.append("token" if self.token else "business")

        def getresponse(self):
            return SimpleNamespace(
                status=200,
                getheaders=list,
                read=lambda _: b'{"code":0,"tenant_access_token":"offline"}',
            )

        def close(self):
            if not getattr(self, "token", True):
                loop.call_soon_threadsafe(closed.set)

    monkeypatch.setattr(transport, "_PinnedHTTPSConnection", Connection)
    channels = SimpleNamespace(
        get=lambda cid: {
            "id": cid,
            "configured": True,
            "enabled": True,
            "kind": kind,
            "configuration_revision": revision[0],
        },
        configuration=lambda _: {
            "endpoint": "https://test.example.org/post",
            "secret": "offline",
            "app_id": "offline",
            "receive_id": "offline",
        },
    )
    sender = transport.DeliveryTransport(channels, resolver=lambda *_: ["93.184.216.34"])
    app, _, clock = _offline_delivery(tmp_path, sender, asyncio.sleep, ["a"])
    app.channel_store = channels
    await app.tick()
    try:
        await asyncio.wait_for(opened.wait(), 5)
        if change == "cancel":
            task = next(iter(app.tasks.values()))
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        elif change == "revoke":
            clock.decision = ("blocked", "access_denied", None)
        elif change == "revision":
            revision[0] = "new"
    finally:
        release.set()
    await asyncio.wait_for(closed.wait(), 5)
    await app.wait_for_idle()
    assert requests == (["token"] if kind == "feishu_app" else []) + (
        ["business"] if change == "allow" else []
    )


@pytest.mark.asyncio
async def test_retry_start_exclusion(tmp_path):
    from test_automation_schedule import _offline_delivery

    from app.research_web.automation.delivery import BeforeSendError

    paused, release = asyncio.Event(), asyncio.Event()
    calls = []
    checked = []

    async def send(channel, _event):
        calls.append(channel["id"])
        if len(calls) == 2:
            raise TimeoutError
        if len(calls) == 3:
            raise BeforeSendError

    async def pause(_):
        paused.set()
        await release.wait()

    app, _, _ = _offline_delivery(tmp_path, send, pause, ["a", "b"])

    def lookup(_run, _channel, attempt):
        checked.append(attempt)
        return "not_delivered"

    app.delivery_lookup = lookup
    await app.tick()
    await app.wait_for_idle()
    rid = app.list_runs()["items"][0]["id"]
    job = asyncio.create_task(app.retry_delivery_target(rid, "b"))
    try:
        await asyncio.wait_for(paused.wait(), 5)
        prior = list(checked)
        await app.start()
        other = app.tasks.get(rid)
        if other is not None and other is not job:
            await other
        denied = False
        try:
            await app.retry_delivery_target(rid, "b")
        except AutomationError:
            denied = True
    finally:
        release.set()
        await job
    assert (calls, checked, denied) == (["a", "b", "b", "b"], prior, True)
    assert rid not in app.tasks


@pytest.mark.asyncio
@pytest.mark.parametrize("recover", [False, True])
@pytest.mark.parametrize("verdict", ["accepted", "delivered", "missing", "error", "not_delivered"])
async def test_recheck_retry_receipt(tmp_path, recover, verdict):
    from test_automation_schedule import _offline_delivery

    calls = []
    checked = []

    async def send(*_):
        calls.append(1)
        if len(calls) == 1:
            raise TimeoutError

    app, _, clock = _offline_delivery(tmp_path, send, asyncio.sleep, ["a"])
    app.delivery_lookup = lambda *_: "not_delivered"
    await app.tick()
    await app.wait_for_idle()
    row = next(iter(app.store.data["automation_runs"].values()))
    attempt = row["delivery_receipts"]["a"]["attempt_id"]

    def lookup(_run, _cid, key):
        checked.append(key)
        if verdict == "error":
            raise OSError
        return verdict

    app.delivery_lookup = None if verdict == "missing" else lookup
    if recover:
        row.update(
            delivery_status="pending",
            delivery_retry_target={"channel_id": "a", "attempt_id": attempt},
        )
        app.store.save()
        restored = AutomationService(
            Store(tmp_path),
            scheduler=False,
            now=lambda: clock.now,
            target_resolver=app.target_resolver,
            dispatcher=app.dispatcher,
            channel_store=app.channel_store,
            delivery_lookup=app.delivery_lookup,
        )
        restored._readiness_key = app._readiness_key
        app = restored
        await app.start()
        await app.wait_for_idle()
    else:
        await app.retry_delivery_target(row["id"], "a")
    receipt = app.list_runs()["items"][0]["delivery_receipts"]["a"]
    assert len(calls) == (2 if verdict == "not_delivered" else 1)
    assert checked == ([] if verdict == "missing" else [attempt])
    if verdict in ("missing", "error"):
        assert receipt["manual_required"] and receipt["status"] == "unknown"
    else:
        assert receipt["status"] == "delivered"


@pytest.mark.asyncio
async def test_smtp_partial_refusal(tmp_path):
    from unittest.mock import MagicMock

    from test_automation_schedule import _offline_delivery

    from app.research_web.automation.transport import DeliveryTransport

    smtp = MagicMock()
    smtp.__enter__.return_value = smtp
    smtp.send_message.return_value = {"b@example.test": (550, b"refused")}
    channels = SimpleNamespace(
        get=lambda cid: {"id": cid, "kind": "smtp", "configured": True, "enabled": True},
        configuration=lambda _: {
            "smtp_host": "smtp.example.test",
            "smtp_port": 587,
            "sender": "offline@example.test",
            "recipients": ["a@example.test", "b@example.test"],
        },
    )
    app, _, _ = _offline_delivery(
        tmp_path,
        DeliveryTransport(channels, smtp_factory=lambda *_args, **_kw: smtp),
        asyncio.sleep,
        ["a"],
    )
    app.channel_store = channels
    await app.tick()
    await app.wait_for_idle()
    row = app.list_runs()["items"][0]
    assert (
        row["delivery_status"] == "failed"
        and row["delivery_failure_code"] == "smtp_partial_refusal"
    )
    app.delivery_lookup = lambda *_: "not_delivered"
    await app.retry_delivery_target(row["id"], "a")
    assert row["delivery_receipts"]["a"]["manual_required"] is True
    assert smtp.send_message.call_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("changed", [False, True, "legacy"])
async def test_ordinary_unsent_revision(tmp_path, changed):
    sent = []
    revision = {"a": "1", "b": "1"}

    async def deliver(_run, channel, _event):
        sent.append(channel["id"])
        return {"status": "delivered", "attempts": 1, "failure_code": None}

    def service():
        return AutomationService(
            Store(tmp_path),
            scheduler=False,
            channel_store=SimpleNamespace(
                get=lambda cid: {
                    "id": cid,
                    "enabled": True,
                    "configured": True,
                    "configuration_revision": revision[cid],
                }
            ),
            dispatcher=SimpleNamespace(deliver=deliver),
            target_resolver=lambda *_: {"version": 2, "sha256": "a" * 64},
        )

    app = service()
    plan = app.create(
        automation_body(delivery={"channel_ids": ["a", "b"], "include_attachments": False})
    )
    row = app._new_run(
        plan["id"], trigger="schedule", scheduled_for=None, retry_of=None, status="completed"
    )
    row.update(
        delivery_status="pending", delivery_receipts={"a": {"status": "delivered", "attempts": 1}}
    )
    if changed == "legacy":
        row.pop("delivery_targets")
    app.store.save()
    if changed is True:
        revision["b"] = "2"
    restored = service()
    await restored.start()
    await restored.wait_for_idle()
    assert sent == ([] if changed else ["b"])
    if changed:
        assert (
            restored.list_runs()["items"][0]["delivery_failure_code"] == "delivery_target_changed"
        )


def test_default_production_r34_correction_resolver_wiring(tmp_path, monkeypatch):
    """ResearchService wires real CorrectionResolver/Registry/Lineage/Sealing on startup (R34)."""
    import hashlib
    import json
    import time
    from datetime import date, timedelta
    from types import SimpleNamespace

    from app.research_web import analytics_impact
    from app.research_web.automation.correction_window import Binding, CorrectionWindow
    from app.research_web.datahub.correction_evidence import TrustedCorrection
    from app.research_web.datahub.correction_registry import CorrectionRegistry, source_id
    from app.research_web.market_store import DatasetIdentity, Fact, RawOriginal, StoreScope
    from app.research_web.report_workflows import correction_impact, delivery_window
    from app.research_web.report_workflows.correction_scope import CorrectionResolver
    from app.research_web.report_workflows.delivery_access import DeliveryLinks, Retention
    from app.research_web.report_workflows.models import WorkflowError
    from app.research_web.service import ResearchService

    service = ResearchService(
        SimpleNamespace(supports_embedded_execution=False),
        Store(tmp_path / "prod-r34"),
        owned=False,
        local_sync=SimpleNamespace(),
    )
    service.report_owner_authorizer = lambda: {"id": "owner-1", "role": "admin", "enabled": True}
    # Rebuild production correction host with deterministic owner id to verify default wiring.
    assert isinstance(service.correction_registry, CorrectionRegistry)
    assert isinstance(service.correction_windows, delivery_window.CorrectionWindows)
    assert isinstance(service.correction_resolver, CorrectionResolver)
    assert isinstance(service.automations.correction_window, CorrectionWindow)

    # Set up finalized report with canonical JSON + pinned PDF artifact.
    sid = "c" * 36
    run_id = "a" * 32
    exec_id = "exec-r34-1"
    channel_id = "mail-ch"
    now = time.time()
    canonical_bytes = b'{"margin": 0.31}'
    version_sha = hashlib.sha256(canonical_bytes).hexdigest()
    pdf_bytes = b"%PDF-1.4\nMorning Brief\n"
    pdf_sha = hashlib.sha256(pdf_bytes).hexdigest()
    approval_binding = {
        "canonical_sha256": version_sha,
        "artifacts": [{"name": "morning.pdf", "sha256": pdf_sha}],
    }
    approval_digest = hashlib.sha256(
        json.dumps(approval_binding, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()
    ).hexdigest()

    service.store.data["sessions"][sid] = {"id": sid}
    out_dir = service.store.directory(sid) / "outputs"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "research-report.json").write_bytes(canonical_bytes)
    (out_dir / "morning.pdf").write_bytes(pdf_bytes)

    catalog = service.report_workflows.catalog
    with catalog._exclusive():
        catalog.data["runs"][run_id] = {
            "id": run_id,
            "session_id": sid,
            "owner_id": "owner-1",
            "trigger": "automation",
            "workflow_id": "morning-brief",
            "version": 1,
            "status": "completed",
            "execution_mode": "native",
            "execution_purpose": "formal",
            "finalization_status": "finalized",
            "finalization_binding": approval_binding,
            "artifacts": [{"name": "morning.pdf", "sha256": pdf_sha, "valid": True}],
            "collaboration": {
                "grants": [
                    {
                        "id": "grant-b",
                        "principal_type": "user",
                        "principal_id": "reader-b",
                        "status": "active",
                        "resource_scope": "customer_pdf",
                        "version_mode": "pinned_version",
                        "filename": "morning.pdf",
                        "pinned_revision": pdf_sha,
                        "actions": ["read", "download"],
                    }
                ]
            },
        }
        catalog._save()

    service.store.data["automation_runs"][exec_id] = {
        "id": exec_id,
        "automation_id": "auto-r34",
        "definition_version": 1,
        "definition_snapshot": {
            "target": {"kind": "report_workflow", "id": "morning-brief", "version": 1}
        },
        "research_status": "completed",
        "report_run_id": run_id,
        "session_id": sid,
        "delivery_targets": {channel_id: "rev-ch-1"},
        "delivery_receipts": {},
    }
    service.store.save()

    host = service.production_correction_host
    actor = host.report_authority.actor
    # Align owner_id with the resolved default actor.
    with catalog._exclusive():
        catalog.data["runs"][run_id]["owner_id"] = actor
        catalog._save()
    service.report_owner_authorizer = lambda: {"id": actor, "role": "admin", "enabled": True}

    binding = Binding(
        principal_id=actor,
        run_id=run_id,
        version_sha256=version_sha,
        approval_digest=approval_digest,
        account=host.account,
        execution_id=exec_id,
        target_id="tgt-c",
        channel_id=channel_id,
        revision="rev-ch-1",
        opens_at=now - 60,
        closes_at=now + 300,
        expires_at=now + 900,
        grace_until=now + 600,
        required="accepted",
    )
    host.register_binding(binding)

    # Issue a controlled link for reader-b BEFORE the correction arrives.
    monkeypatch.setattr(service.report_workflows.runtime, "public_run", lambda r: dict(r))
    links = DeliveryLinks(
        service.report_workflows,
        lambda _r, _p, _f: Retention(original=now + 3600, summary=now + 3600, audit=now + 3600),
    )
    token = links.issue(run_id, "grant-b", "reader-b", now + 1800)
    assert links.download(token, "reader-b") == pdf_bytes

    # Seed old (31%) and corrected (13%) DataHub facts plus an unrelated FX fact.
    scope = StoreScope(actor, "personal-research-v1", "wind", "d" * 64)
    ds_margin = DatasetIdentity(
        "fundamentals",
        "600519.SH",
        "CN",
        "quarterly",
        "ratio",
        "none",
        "raw",
        "e" * 64,
        ("gross_margin",),
    )
    ds_fx = DatasetIdentity(
        "macro", "USDCNY", "CN", "daily", "rate", "none", "raw", "f" * 64, ("fx",)
    )
    t0 = datetime.now(UTC) - timedelta(minutes=10)
    t1 = datetime.now(UTC) - timedelta(minutes=5)
    raw_old = RawOriginal(b"margin=0.31")
    raw_new = RawOriginal(b"margin=0.13")
    raw_fx = RawOriginal(b"usdcny=7.20")
    old_rec = host.register_fact(
        scope,
        ds_margin,
        Fact("gross_margin", date(2026, 9, 30), "quarterly", "0.31", t0, t0, "v1", raw_old.sha256),
        raw_old,
        t0,
    )
    new_rec = host.register_fact(
        scope,
        ds_margin,
        Fact("gross_margin", date(2026, 9, 30), "quarterly", "0.13", t1, t1, "v2", raw_new.sha256),
        raw_new,
        t1,
    )
    fx_rec = host.register_fact(
        scope,
        ds_fx,
        Fact("fx", date(2026, 12, 24), "daily", "7.20", t0, t0, "fx-v1", raw_fx.sha256),
        raw_fx,
        t0,
    )
    corr_event = TrustedCorrection("corr-gm-1", old_rec, new_rec, t1)
    host.register_correction(scope, corr_event)
    corrected_sid = source_id(old_rec)

    # Case 1: Direct citation hit -> Automation pauses (hold) AND controlled link is sealed (403).
    cit_store = correction_impact._load_store(service.report_workflows)
    cit_store.setdefault("citations", {})[run_id] = [
        {
            "citation_id": "cit-gm",
            "source_kind": "datahub",
            "source_id": corrected_sid,
            "source_version": "v1",
            "target_kind": "table",
        }
    ]
    correction_impact._save_store(service.report_workflows, cit_store)
    host.bind_citation_record(run_id, "cit-gm", old_rec)

    observed = host.observe_correction(
        run_id,
        "corr-gm-1",
        source_kind="datahub",
        source_id=corrected_sid,
        old_version="v1",
    )
    assert pdf_sha in observed["sealed_revisions"]
    assert service.automations.correction_window.check(exec_id, channel_id)["action"] == "hold"
    with pytest.raises(WorkflowError) as sealed_err:
        links.download(token, "reader-b")
    assert sealed_err.value.code == "delivery_link_unavailable"

    # Case 2: Derived Analytics lineage hit -> still holds via analytics_impact.citation_lineage.
    cit_store["citations"][run_id] = [
        {
            "citation_id": "cit-derived",
            "source_kind": "analytics",
            "source_id": "score-1",
            "source_version": "s1",
            "target_kind": "chart",
        }
    ]
    correction_impact._save_store(service.report_workflows, cit_store)
    ctx = analytics_impact.CalculationContext("personal", t1, "cn", snapshot="snap-1")
    root_in = analytics_impact.BoundInput(
        analytics_impact.Dependency(
            ctx, analytics_impact.CalculationKey("600519.SH", "2026Q3", "score", "v1", "pit")
        ),
        ("analytics", "score-1", "s1"),
    )
    leaf_in = analytics_impact.BoundInput(
        analytics_impact.Dependency(
            ctx, analytics_impact.CalculationKey("600519.SH", "2026Q3", "margin", "v1", "pit")
        ),
        ("datahub", corrected_sid, "v1"),
    )
    host.bind_citation_lineage(
        run_id,
        "cit-derived",
        root_in,
        {
            root_in: analytics_impact.InputProof((leaf_in,), complete=True, leaf=False),
            leaf_in: analytics_impact.InputProof((), complete=True, leaf=True),
        },
        ctx,
    )
    assert service.automations.correction_window.check(exec_id, channel_id)["action"] == "hold"

    # Case 3: Unverified Knowledge citation fails closed -> hold.
    cit_store["citations"][run_id] = [
        {
            "citation_id": "cit-kb",
            "source_kind": "knowledge_evidence",
            "source_id": "a" * 64 + ":" + "b" * 64,
            "source_version": "k1",
            "target_kind": "paragraph",
        }
    ]
    correction_impact._save_store(service.report_workflows, cit_store)
    assert service.automations.correction_window.check(exec_id, channel_id)["action"] == "hold"

    # Case 4: Proven unrelated citation (FX only) -> auto-resume ("eligible") when approval active & within window!
    cit_store["citations"][run_id] = [
        {
            "citation_id": "cit-fx",
            "source_kind": "datahub",
            "source_id": source_id(fx_rec),
            "source_version": "fx-v1",
            "target_kind": "paragraph",
        }
    ]
    correction_impact._save_store(service.report_workflows, cit_store)
    host.bind_citation_record(run_id, "cit-fx", fx_rec)
    assert service.automations.correction_window.check(exec_id, channel_id)["action"] == "eligible"

    # Reviewing controlled link as "minor" moves it from sealed to notice-readable.
    state_after, seq_after = service.correction_windows.review_window(
        run_id, pdf_sha, "corr-gm-1", impact="minor", basis="仅排版脚注更正", expected_sequence=1
    )
    assert state_after == "notice"
    banner, notice_seq = links.notice(token, "reader-b")
    assert banner == delivery_window.NOTICE and notice_seq == seq_after
    assert links.download(token, "reader-b", shown_sequence=notice_seq) == pdf_bytes

    # Case 5: Grace-window expiry & approval revocation -> "manual" (never auto-extending).
    expired_binding = binding.model_copy(
        update={"opens_at": now - 900, "closes_at": now - 300, "grace_until": now - 60}
    )
    host.register_binding(expired_binding)
    assert service.automations.correction_window.check(exec_id, channel_id)["action"] == "manual"

    host.register_binding(binding)
    host.set_approval_revoked(approval_digest, True)
    assert service.automations.correction_window.check(exec_id, channel_id)["action"] == "manual"
