from __future__ import annotations

import asyncio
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


def _gated_service(root, provider=None):
    clock = SimpleNamespace(now=datetime(2026, 9, 11, tzinfo=UTC), executions=[])

    def execute(_plan, run):
        clock.executions.append(run["id"])
        return {"status": "completed", "suppress_delivery": True}

    service = AutomationService(
        Store(root),
        target_resolver=lambda *_: {"version": 2, "sha256": "a" * 64},
        scheduler=False,
        executor=execute,
        readiness_provider=provider,
        now=lambda: clock.now,
    )
    plan = service.create(automation_body(), readiness_wait_minutes=5, creation_key="controlled")
    enabled = service.enable(plan["id"])
    clock.now = datetime.fromisoformat(enabled["next_run_at"])
    return service, plan["id"], clock


@pytest.mark.asyncio
async def test_readiness_missing_binding_survives_restart_and_expires(tmp_path):
    service, uid, clock = _gated_service(tmp_path)
    await service.tick()
    assert service.get(uid)["readiness"] == {"status": "blocked", "reason": "missing_authority"}
    restored = AutomationService(Store(tmp_path), scheduler=False, now=lambda: clock.now)
    with pytest.raises(AutomationError) as error:
        await restored.run(uid, request_id="anything")
    assert error.value.code == "readiness_missing_authority"
    assert restored.get(uid)["next_run_at"] == clock.now.isoformat()
    clock.now = clock.now.replace(minute=6)
    await restored.tick()
    assert restored.get(uid)["readiness"]["reason"] == "deadline_exceeded"
    assert datetime.fromisoformat(restored.get(uid)["next_run_at"]) > clock.now
    assert restored.list_runs()["items"] == []


@pytest.mark.asyncio
async def test_readiness_switch_and_cancellation(tmp_path, monkeypatch):
    from app.research_web.market_store import MarketStoreCancelled, OperationOutcome

    outcome = OperationOutcome(False, True)

    def cancelled(*_args):
        raise MarketStoreCancelled(outcome)

    service, uid, _ = _gated_service(tmp_path, cancelled)
    monkeypatch.setenv("RESEARCH_AUTOMATIONS_ENABLED", "0")
    await service.tick()
    assert service.get(uid)["readiness"]["reason"] == "inactive_definition"
    monkeypatch.setenv("RESEARCH_AUTOMATIONS_ENABLED", "1")
    with pytest.raises(MarketStoreCancelled) as error:
        await service.run(uid)
    assert error.value.outcome is outcome
    assert service.list_runs()["items"] == []


@pytest.mark.asyncio
async def test_readiness_schedule_manual_and_revision_share_key(tmp_path, monkeypatch):
    service, uid, clock = _gated_service(tmp_path)
    key = "automation-run-" + "a" * 64
    monkeypatch.setattr(service, "_readiness_key", lambda _: ("ready", "verified", key))
    await service.tick()
    first = await service.run(uid, request_id="client-supplied")
    assert first["id"] == key and first["trigger"] == "schedule"
    assert first["definition_snapshot"]["readiness_wait_minutes"] == 5
    await service.wait_for_idle()
    await service.tick()
    assert clock.executions == [key]
    key = "automation-run-" + "b" * 64
    second = await service.run(uid, request_id="client-supplied")
    await service.tick()
    await service.wait_for_idle()
    assert second["trigger"] == "manual"
    assert clock.executions == [first["id"], second["id"]]


@pytest.mark.asyncio
async def test_readiness_rechecks_before_executor_and_before_replay(tmp_path, monkeypatch):
    service, uid, clock = _gated_service(tmp_path)
    decision = ("ready", "verified", "automation-run-" + "c" * 64)
    monkeypatch.setattr(service, "_readiness_key", lambda _: decision)
    await service.run(uid)
    decision = ("blocked", "access_denied", None)
    await service.wait_for_idle()
    assert service.list_runs()["items"][0]["failure_code"] == "readiness_access_denied"
    with pytest.raises(AutomationError) as error:
        await service.run(uid)
    assert error.value.code == "readiness_access_denied"
    assert not clock.executions


@pytest.mark.asyncio
async def test_readiness_no_early_fire_or_stale_version(tmp_path):
    service, uid, clock = _gated_service(tmp_path)
    clock.now = clock.now.replace(hour=0)
    with pytest.raises(AutomationError) as error:
        await service.run(uid, scheduled_for=clock.now.isoformat())
    assert error.value.code == "readiness_not_due"
    with pytest.raises(AutomationError) as error:
        await service.run(uid, expected_version=2)
    assert error.value.code == "automation_version_conflict"
    with pytest.raises(AutomationError) as error:
        service.create(automation_body(), creation_key="controlled")
    assert error.value.code == "draft_confirmation_conflict"
    assert not service.list_runs()["items"]


@pytest.mark.asyncio
async def test_readiness_rearm_keeps_original_due_and_rollback(tmp_path, monkeypatch):
    service, uid, clock = _gated_service(tmp_path)
    jobs = []
    service.scheduler = SimpleNamespace(
        remove_job=lambda _id: None, add_job=lambda *args, **kwargs: jobs.append(kwargs)
    )
    await service.tick()
    assert jobs[-1]["args"] == [uid, clock.now.isoformat()]
    assert jobs[-1]["run_date"] == clock.now.replace(minute=1)
    original = service.get(uid)

    def fail_save():
        raise OSError("offline")

    with monkeypatch.context() as patch:
        patch.setattr(service.store, "save", fail_save)
        clock.now = clock.now.replace(minute=6)
        with pytest.raises(OSError):
            await service.tick()
        assert service.get(uid) == original
    await service.tick()
    assert len(jobs) == 2
    assert service.get(uid)["next_run_at"] != original["next_run_at"]
    assert service.list_runs()["items"] == []


@pytest.mark.asyncio
async def test_readiness_pending_revision_never_consumes_key(tmp_path, monkeypatch):
    service, uid, clock = _gated_service(tmp_path)
    key = "automation-run-" + "a" * 64
    monkeypatch.setattr(service, "_readiness_key", lambda _: ("ready", "verified", key))
    await service.tick()
    await service.wait_for_idle()
    original = service.list_runs()["items"][0]
    key = "automation-run-" + "b" * 64
    with monkeypatch.context() as patch:
        patch.setattr(service, "_active_run", lambda _: original)
        await service.tick()
        assert service.get(uid)["readiness"] == {"status": "pending", "reason": "run_active"}
        assert len(service.list_runs()["items"]) == 1
    await asyncio.gather(service.tick(), service.run(uid))
    await service.wait_for_idle()
    assert clock.executions == [original["id"], key]


@pytest.mark.asyncio
async def test_readiness_duplicate_fire_and_changed_definition(tmp_path, monkeypatch):
    from app.research_web.automation.models import AutomationUpdate

    service, uid, clock = _gated_service(tmp_path)
    due = clock.now.isoformat()

    def ready(plan):
        return "ready", "verified", "automation-run-" + str(plan["definition_version"]) * 64

    monkeypatch.setattr(service, "_readiness_key", ready)

    async def twice():
        await asyncio.gather(*(service._scheduled_fire(uid, due) for _ in range(2)))
        await service.wait_for_idle()

    await twice()
    first = await service.run(uid, expected_version=1)
    assert clock.executions == [first["id"]]
    service.update(uid, AutomationUpdate(name="新版日程", expected_version=1))
    with pytest.raises(AutomationError) as stale:
        await service.run(uid, expected_version=1)
    assert stale.value.code == "automation_version_conflict"
    await twice()
    second = await service.run(uid, expected_version=2)
    assert first["id"] != second["id"]
    assert clock.executions == [first["id"], second["id"]]
    assert {r["definition_version"] for r in service.list_runs()["items"]} == {1, 2}


@pytest.mark.asyncio
async def test_readiness_version_drift_while_queued(tmp_path, monkeypatch):
    service, uid, clock = _gated_service(tmp_path)
    key = "automation-run-" + "c" * 64
    monkeypatch.setattr(service, "_readiness_key", lambda _: ("ready", "verified", key))
    await service.tick()
    service.target_resolver = lambda *_: {"version": 3, "sha256": "a" * 64}
    await service.wait_for_idle()
    assert not clock.executions
    assert service.list_runs()["items"][0]["failure_code"] == "blocked_version"
    await service.tick()
    assert (await service.run(uid))["id"] == key
    assert len(service.list_runs()["items"]) == 1
    assert service.get(uid)["readiness"]["status"] == "blocked"


@pytest.mark.asyncio
async def test_readiness_cancelled_queue_restart(tmp_path, monkeypatch):
    from app.research_web.market_store import MarketStoreCancelled, OperationOutcome

    service, uid, clock = _gated_service(tmp_path)
    outcome = OperationOutcome(True, True, "offline")

    def cancel(_):
        raise MarketStoreCancelled(outcome)

    key = "automation-run-" + "d" * 64

    def ready(_):
        return "ready", "verified", key

    monkeypatch.setattr(service, "_readiness_key", ready)
    await service.tick()
    monkeypatch.setattr(service, "_readiness_key", cancel)
    with pytest.raises(MarketStoreCancelled) as error:
        await service.wait_for_idle()
    assert error.value.outcome is outcome
    restored = AutomationService(
        Store(tmp_path),
        scheduler=False,
        now=lambda: clock.now,
        executor=service.executor,
        target_resolver=service.target_resolver,
    )
    monkeypatch.setattr(restored, "_readiness_key", ready)
    await restored.start()
    await restored.wait_for_idle()
    row = await restored.run(uid)
    assert (row["id"], row["research_status"], row["failure_code"]) == (
        key,
        "interrupted",
        "readiness_cancelled",
    )
    assert restored.get(uid)["readiness"]["status"] == "blocked"
    assert len(restored.list_runs()["items"]) == 1 and not clock.executions


@pytest.mark.asyncio
async def test_readiness_cancel_outcome_survives_save_failure(tmp_path, monkeypatch):
    from app.research_web.market_store import MarketStoreCancelled, OperationOutcome

    outcome = OperationOutcome(True, True, "committed")

    def cancel(*_):
        raise MarketStoreCancelled(outcome)

    def fail():
        raise OSError("offline")

    service, uid, _ = _gated_service(tmp_path, cancel)
    monkeypatch.setattr(service.store, "save", fail)
    with pytest.raises(MarketStoreCancelled) as error:
        await service.run(uid)
    assert error.value.outcome is outcome
    assert not service.list_runs()["items"]


def _offline_delivery(root, transport, sleep, channels):
    from app.research_web.automation.delivery import DeliveryDispatcher

    service, uid, clock = _gated_service(root)
    service.dispatcher = DeliveryDispatcher(transport=transport, sleep=sleep)
    service.channel_store = SimpleNamespace(
        get=lambda cid: {"id": cid, "enabled": True, "configured": True}
    )
    service.store.data["automations"][uid]["delivery"]["channel_ids"] = channels
    service.executor = lambda *_: {"status": "completed"}
    clock.decision = ("ready", "verified", "automation-run-" + "a" * 64)

    def ready(_):
        if isinstance(clock.decision, Exception):
            raise clock.decision
        return clock.decision

    service._readiness_key = ready
    return service, uid, clock


@pytest.mark.asyncio
async def test_readiness_retry_boundary(tmp_path):
    from app.research_web.automation.models import AutomationUpdate
    from app.research_web.market_store import MarketStoreCancelled, OperationOutcome

    async def scenario(mode):
        attempts = []
        outcome = OperationOutcome(True, True, "queued")

        async def send(_channel, event):
            attempts.append(event["event_id"])
            if mode == "timeout":
                raise TimeoutError
            if len(attempts) == 1:
                from app.research_web.automation.delivery import BeforeSendError

                raise BeforeSendError

        async def pause(_delay):
            if mode == "revoke":
                clock.decision = ("blocked", "access_denied", None)
            elif mode == "update":
                service.update(uid, AutomationUpdate(name="已更新", expected_version=1))
            elif mode == "cancel":
                clock.decision = MarketStoreCancelled(outcome)

        service, uid, clock = _offline_delivery(tmp_path / mode, send, pause, ["a"])
        await service.tick()
        if mode == "cancel":
            with pytest.raises(MarketStoreCancelled) as error:
                await service.wait_for_idle()
            assert error.value.outcome is outcome
        else:
            await service.wait_for_idle()
        row = service.list_runs()["items"][0]
        assert len(attempts) == (2 if mode == "success" else 1), (mode, attempts)
        assert row["research_status"] == "completed"
        assert row["delivery_status"] == ("delivered" if mode == "success" else "failed")
        assert row["delivery_attempts"] == len(attempts)

    for mode in ("revoke", "update", "cancel", "timeout", "success"):
        await scenario(mode)


@pytest.mark.asyncio
async def test_readiness_crash_during_second_channel(tmp_path):
    class Crash(BaseException):
        pass

    sent = []

    async def send(channel, _event):
        sent.append(channel["id"])
        if sent == ["a", "b"]:
            raise Crash

    service, _uid, clock = _offline_delivery(tmp_path, send, asyncio.sleep, ["a", "b"])
    await service.tick()
    with pytest.raises(Crash):
        await service.wait_for_idle()
    restored = AutomationService(
        Store(tmp_path),
        scheduler=False,
        now=lambda: clock.now,
        target_resolver=service.target_resolver,
        dispatcher=service.dispatcher,
        channel_store=service.channel_store,
    )
    restored._readiness_key = service._readiness_key
    await restored.start()
    await restored.wait_for_idle()
    assert sent == ["a", "b"], sent
    row = restored.list_runs()["items"][0]
    assert row["delivery_failure_code"] == "delivery_unconfirmed"
    assert row["delivery_receipts"]["a"]["status"] == "delivered"
    assert row["delivery_receipts"]["b"]["status"] == "unknown"
    assert row["research_status"] == "completed"


@pytest.mark.asyncio
async def test_readiness_latest_open_period(tmp_path):
    from datetime import timedelta

    app, uid, clock = _gated_service(tmp_path)
    first = clock.now
    clock.now += timedelta(days=3, seconds=1)
    await app.tick()
    assert app.get(uid)["next_run_at"] == (first + timedelta(days=3)).isoformat(), app.get(uid)[
        "next_run_at"
    ]
    assert app.get(uid)["readiness"]["reason"] == "missing_authority"
    interval = {"kind": "interval", "interval_minutes": 5, "timezone": "UTC"}
    assert app._window_due(
        interval, first, first + timedelta(minutes=5, seconds=1), 5
    ) == first + timedelta(minutes=5)
    assert app._window_due(interval, first, first + timedelta(minutes=17), 5) == first + timedelta(
        minutes=15
    )


@pytest.mark.asyncio
async def test_readiness_start_cancel_rearms_all(tmp_path):
    from app.research_web.market_store import MarketStoreCancelled, OperationOutcome

    outcome = OperationOutcome(False, True)

    def cancel(*_):
        raise MarketStoreCancelled(outcome)

    app, uid, clock = _gated_service(tmp_path, cancel)
    due = clock.now
    clock.now = due.replace(hour=0)
    other = app.create(automation_body())["id"]
    app.enable(other)
    clock.now = due
    jobs = {}
    started = []
    app.scheduler = SimpleNamespace(
        running=False,
        remove_job=lambda key: jobs.pop(key, None),
        add_job=lambda *_, **kw: jobs.update({kw["id"]: kw}),
        start=lambda: started.append(True),
    )
    with pytest.raises(MarketStoreCancelled) as error:
        await app.start()
    assert error.value.outcome is outcome
    await app.wait_for_idle()
    assert started and "automation:" + uid in jobs and "automation:" + other in jobs, jobs
    assert len(clock.executions) == 1


@pytest.mark.asyncio
async def test_readiness_revoked_replay(tmp_path):
    app, uid, clock = _gated_service(tmp_path)
    ready = ("ready", "verified", "automation-run-" + "c" * 64)
    app._readiness_key = lambda _: ready
    run = await app.run(uid)
    app._readiness_key = lambda _: ("blocked", "access_denied", None)
    await app.wait_for_idle()
    app._readiness_key = lambda _: ready
    await app.tick()
    assert app.get(uid)["readiness"]["status"] == "blocked", app.get(uid)["readiness"]
    assert not clock.executions
    assert (await app.run(uid))["id"] == run["id"]
    retried = await app.retry(run["id"])
    await app.wait_for_idle()
    assert retried["id"] == run["id"] and clock.executions == [run["id"]]
    with pytest.raises(AutomationError):
        await app.retry(run["id"])


@pytest.mark.asyncio
async def test_readiness_confirmed_target_only(tmp_path):
    sent = []
    checked = []

    async def send(channel, event):
        sent.append((channel["id"], event["event_id"]))
        if len(sent) == 2:
            raise TimeoutError

    app, _uid, clock = _offline_delivery(tmp_path, send, asyncio.sleep, ["a", "b"])
    verdict = None

    def lookup(run_id, target, attempt):
        checked.append((run_id, target, attempt))
        return verdict

    app.delivery_lookup = lookup
    await app.tick()
    await app.wait_for_idle()
    row = app.list_runs()["items"][0]
    assert row["delivery_failure_code"] == "delivery_unconfirmed"
    assert row["delivery_receipts"]["b"]["manual_required"] is True
    assert checked == [(row["id"], "b", row["delivery_receipts"]["b"]["attempt_id"])]
    await app.retry_delivery_target(row["id"], "b")
    assert len(sent) == 2
    verdict = "not_delivered"
    ready = clock.decision
    clock.decision = ("blocked", "access_denied", None)
    with pytest.raises(AutomationError):
        await app.retry_delivery_target(row["id"], "b")
    assert len(sent) == 2
    clock.decision = ready
    result = await app.retry_delivery_target(row["id"], "b")
    assert result["delivery_status"] == "delivered"
    assert [item[0] for item in sent] == ["a", "b", "b"] and sent[1] == sent[2]
    with pytest.raises(AutomationError):
        await app.retry_delivery_target(row["id"], "b")


@pytest.mark.asyncio
async def test_readiness_accepted_timeout_and_changed_channel(tmp_path):
    sent = []

    async def send(channel, _event):
        sent.append(channel["id"])
        if channel["id"] == "a":
            raise TimeoutError
        from app.research_web.automation.delivery import BeforeSendError

        raise BeforeSendError

    async def pause(_delay):
        app.channel_store.get = lambda cid: {
            "id": cid,
            "enabled": True,
            "configured": True,
            "configuration_revision": "new",
        }

    app, _uid, _clock = _offline_delivery(tmp_path, send, pause, ["a", "b"])
    app.delivery_lookup = lambda *_: "accepted"
    await app.tick()
    await app.wait_for_idle()
    row = app.list_runs()["items"][0]
    assert sent == ["a", "b"] and row["delivery_receipts"]["a"]["status"] == "delivered"
    assert row["delivery_failure_code"] == "delivery_target_changed"


@pytest.mark.asyncio
async def test_readiness_window_only_limits_admission(tmp_path):
    from datetime import timedelta

    app, uid, clock = _gated_service(tmp_path)
    due = clock.now
    plan = app.store.data["automations"][uid]
    plan["schedule"] = {"kind": "once", "timezone": "UTC", "once_at": due.isoformat()}

    def missing(*_):
        return None

    app.readiness_provider = missing
    clock.now = due + timedelta(minutes=6)
    assert app._readiness_key(plan)[1] == "deadline_exceeded"
    await app.tick()
    assert not app.get(uid)["enabled"]
    run = {"definition_version": 1, "id": "offline", "scheduled_for": due.isoformat()}
    with pytest.raises(AutomationError) as denied:
        app._recheck_run(app._definition_snapshot(plan), run)
    assert denied.value.code == "readiness_missing_authority"
    app.disable(uid)
    with pytest.raises(AutomationError) as stopped:
        app._recheck_run(app._definition_snapshot(plan), run)
    assert stopped.value.code == "inactive_definition"


@pytest.mark.asyncio
async def test_readiness_pinned_errors(tmp_path, monkeypatch):
    import http.client

    from app.research_web.automation import transport

    async def scenario(mode):
        calls = []
        checks = []

        class Connection(transport._PinnedHTTPSConnection):
            def connect(self):
                calls.append("connect")
                if mode == "connect" and len(calls) == 1:
                    raise ConnectionRefusedError

            def request(self, *args, **kwargs):
                if not calls or calls[-1] != "connect":
                    self.connect()
                calls.append("request")
                if mode == "request":
                    raise OSError

            def getresponse(self):
                if mode == "response":
                    raise OSError

                def read(_):
                    if mode == "read":
                        raise http.client.IncompleteRead(b"")
                    return b"{}"

                return SimpleNamespace(status=200, getheaders=list, read=read)

            def close(self):
                pass

        monkeypatch.setattr(transport, "_PinnedHTTPSConnection", Connection)
        channels = SimpleNamespace(
            get=lambda cid: {"id": cid, "kind": "wecom", "enabled": True, "configured": True},
            configuration=lambda _: {"endpoint": "https://test.example.org/post"},
        )
        sender = transport.DeliveryTransport(channels, resolver=lambda *_: ["93.184.216.34"])
        app, _, _ = _offline_delivery(tmp_path / mode, sender, lambda _: asyncio.sleep(0), ["a"])
        app.channel_store = channels
        app.delivery_lookup = lambda *args: checks.append(args)
        await app.tick()
        await app.wait_for_idle()
        receipt = app.list_runs()["items"][0]["delivery_receipts"]["a"]
        if mode == "connect":
            assert (
                calls == ["connect", "connect", "request"] and receipt["status"] == "delivered"
            ), calls
        else:
            assert (
                calls.count("request") == 1 and len(checks) == 1 and receipt["manual_required"]
            ), (mode, calls, receipt)

    for mode in ("response", "read", "request", "connect"):
        await scenario(mode)


@pytest.mark.asyncio
async def test_readiness_token_gap(tmp_path):
    import httpx

    from app.research_web.automation.transport import DeliveryTransport
    from app.research_web.market_store import MarketStoreCancelled, OperationOutcome

    async def scenario(mode):
        calls = []
        row = {"id": "a", "kind": "feishu_app", "enabled": True, "configured": True}
        outcome = OperationOutcome(True, True, "token")

        async def handler(request):
            calls.append(request.url.path)
            if len(calls) == 1:
                if mode == "change":
                    row["configuration_revision"] = "new"
                if mode == "revoke":
                    clock.decision = ("blocked", "access_denied", None)
                if mode == "cancel":
                    clock.decision = MarketStoreCancelled(outcome)
                return httpx.Response(200, json={"code": 0, "tenant_access_token": "offline"})
            return httpx.Response(200, json={"code": 0})

        channels = SimpleNamespace(
            get=lambda _: dict(row),
            configuration=lambda _: {
                "app_id": "cli_example",
                "secret": "offline",
                "receive_id": "ou_offline",
                "receive_id_type": "open_id",
            },
        )
        app, _, clock = _offline_delivery(
            tmp_path / mode,
            DeliveryTransport(channels, http_transport=httpx.MockTransport(handler)),
            asyncio.sleep,
            ["a"],
        )
        app.channel_store = channels
        await app.tick()
        if mode == "cancel":
            with pytest.raises(MarketStoreCancelled) as err:
                await app.wait_for_idle()
            assert err.value.outcome is outcome
        else:
            await app.wait_for_idle()
        assert len(calls) == (2 if mode == "ok" else 1), (mode, calls)
        receipt = app.list_runs()["items"][0]["delivery_receipts"]["a"]
        assert receipt["status"] == ("delivered" if mode == "ok" else "failed"), receipt

    for mode in ("revoke", "change", "cancel", "ok"):
        await scenario(mode)


@pytest.mark.asyncio
async def test_readiness_disabled_then_next(tmp_path):
    app, uid, clock = _offline_delivery(tmp_path, None, asyncio.sleep, ["a"])
    app.channel_store.get = lambda cid: {"id": cid, "enabled": False, "configured": True}
    due = clock.now
    clock.now = due.replace(hour=0)
    other = app.create(automation_body())["id"]
    app.enable(other)
    clock.now = due
    jobs = {}
    app.scheduler = SimpleNamespace(
        running=False,
        remove_job=lambda key: jobs.pop(key, None),
        add_job=lambda *_, **kw: jobs.update({kw["id"]: kw}),
        start=lambda: None,
    )
    await app.start()
    await app.wait_for_idle()
    assert app.get(uid)["readiness"]["reason"] == "delivery_channel_unavailable"
    assert "automation:" + uid in jobs and "automation:" + other in jobs
    assert [(r["automation_id"], r["research_status"]) for r in app.list_runs()["items"]] == [
        (other, "completed")
    ]


@pytest.mark.asyncio
async def test_readiness_config_crash(tmp_path, monkeypatch):
    from app.research_web.automation.channels import DeliveryChannelStore
    from app.research_web.automation.models import DeliveryChannelPut

    class Crash(BaseException):
        pass

    def crash():
        raise Crash

    vault = {}
    backend = SimpleNamespace(
        get_password=lambda s, a: vault.get((s, a)),
        set_password=lambda s, a, v: vault.update({(s, a): v}),
        delete_password=lambda s, a: vault.pop((s, a), None),
    )
    store = Store(tmp_path)
    channels = DeliveryChannelStore(store, keyring_backend=backend)

    def body(endpoint, uid=None):
        return DeliveryChannelPut(
            id=uid, name="offline", kind="wecom", endpoint="https://example.org/" + endpoint
        )

    old = channels.put(body("old"))
    uid = old["id"]
    monkeypatch.setattr(store, "save", crash)
    with pytest.raises(Crash):
        channels.put(body("new", uid))
    restored = DeliveryChannelStore(Store(tmp_path), keyring_backend=backend)
    value = restored.configuration(uid)["endpoint"]
    assert value.endswith("/old"), value
    restored.put(body("new", uid))
    with pytest.raises(AutomationError):
        restored.configuration_for(old)
    assert restored.configuration(uid)["endpoint"].endswith("/new")
    restored.delete(uid)


@pytest.mark.asyncio
async def test_readiness_retry_crash_consumes_intent(tmp_path):
    class Crash(BaseException):
        pass

    sent = []
    checked = []

    async def send(*_):
        sent.append(1)
        if len(sent) == 2:
            raise Crash
        raise TimeoutError

    def lookup(_run, _target, attempt):
        checked.append(attempt)
        return "not_delivered"

    app, _, clock = _offline_delivery(tmp_path, send, asyncio.sleep, ["a"])
    app.delivery_lookup = lookup
    await app.tick()
    await app.wait_for_idle()
    row = app.list_runs()["items"][0]
    with pytest.raises(Crash):
        await app.retry_delivery_target(row["id"], "a")
    restored = AutomationService(
        Store(tmp_path),
        scheduler=False,
        now=lambda: clock.now,
        target_resolver=app.target_resolver,
        dispatcher=app.dispatcher,
        channel_store=app.channel_store,
        delivery_lookup=lookup,
    )
    restored._readiness_key = app._readiness_key
    await restored.start()
    await restored.wait_for_idle()
    assert len(sent) == 2 and len(set(checked)) == 2, (sent, checked)
    assert restored.list_runs()["items"][0]["delivery_receipts"]["a"]["status"] == "not_delivered"
    await restored.retry_delivery_target(row["id"], "a")
    assert len(sent) == 3


@pytest.mark.asyncio
async def test_readiness_retry_initial_cancel(tmp_path):
    from app.research_web.market_store import MarketStoreCancelled, OperationOutcome

    async def send(*_):
        raise TimeoutError

    app, _, clock = _offline_delivery(tmp_path, send, asyncio.sleep, ["a"])
    app.delivery_lookup = lambda *_: "not_delivered"
    await app.tick()
    await app.wait_for_idle()
    row = app.list_runs()["items"][0]
    outcome = OperationOutcome(True, True, "retry")
    clock.decision = MarketStoreCancelled(outcome)
    with pytest.raises(MarketStoreCancelled) as err:
        await app.retry_delivery_target(row["id"], "a")
    assert err.value.outcome is outcome
    restored = AutomationService(Store(tmp_path), scheduler=False).list_runs()["items"][0]
    assert restored["delivery_failure_code"] == "readiness_cancelled", restored[
        "delivery_failure_code"
    ]
    assert restored["delivery_receipts"] == row["delivery_receipts"]


@pytest.mark.asyncio
async def test_readiness_unproven_connect_errors(tmp_path):
    import httpx

    async def scenario(error):
        calls = []

        async def send(*_):
            calls.append(1)
            raise error("offline")

        app, _, _ = _offline_delivery(
            tmp_path / error.__name__, send, lambda _: asyncio.sleep(0), ["a"]
        )
        await app.tick()
        await app.wait_for_idle()
        receipt = app.list_runs()["items"][0]["delivery_receipts"]["a"]
        assert calls == [1] and receipt["status"] == "unknown" and receipt["manual_required"]

    for error in (
        ConnectionRefusedError,
        httpx.ConnectError,
        httpx.ConnectTimeout,
        httpx.PoolTimeout,
    ):
        await scenario(error)


@pytest.mark.asyncio
async def test_readiness_retry_scope_survives_sending_restart(tmp_path):
    from app.research_web.market_store import MarketStoreCancelled, OperationOutcome

    class Crash(BaseException):
        pass

    sent = []
    checked = []
    outcome = OperationOutcome(False, True)

    async def send(channel, _event):
        sent.append(channel["id"])
        if len(sent) == 2:
            raise Crash
        raise TimeoutError

    def lookup(_run, target, attempt):
        checked.append((target, attempt))
        if len(checked) == 1:
            raise MarketStoreCancelled(outcome)
        return "not_delivered"

    app, _, clock = _offline_delivery(tmp_path, send, asyncio.sleep, ["a", "b"])
    app.delivery_lookup = lookup
    await app.tick()
    with pytest.raises(MarketStoreCancelled) as err:
        await app.wait_for_idle()
    assert err.value.outcome is outcome
    row = app.list_runs()["items"][0]
    assert set(row["delivery_receipts"]) == {"a"}
    with pytest.raises(Crash):
        await app.retry_delivery_target(row["id"], "a")
    restored = AutomationService(
        Store(tmp_path),
        scheduler=False,
        now=lambda: clock.now,
        target_resolver=app.target_resolver,
        dispatcher=app.dispatcher,
        channel_store=app.channel_store,
        delivery_lookup=lookup,
    )
    restored._readiness_key = app._readiness_key
    pending = restored.list_runs()["items"][0]
    assert pending["delivery_receipts"]["a"]["status"] == "sending"
    await restored.start()
    await restored.wait_for_idle()
    assert sent == ["a", "a"], sent
    assert pending["delivery_retry_target"] == {"channel_id": "a"}
    assert checked[0] == checked[1] and checked[2][1] != checked[1][1] and len(checked) == 3
    final = restored.list_runs()["items"][0]
    assert set(final["delivery_receipts"]) == {"a"}
    assert (
        final["delivery_status"] == "failed"
        and final["delivery_receipts"]["a"]["status"] == "not_delivered"
    )
    assert "delivery_retry_target" not in final
    await restored.retry_delivery_target(row["id"], "a")
    assert sent == ["a", "a", "a"]


@pytest.mark.asyncio
async def test_readiness_channel_test_refusal_502(tmp_path, monkeypatch):
    from app.research_web.automation import transport
    from app.research_web.automation.channels import DeliveryChannelStore

    class Refusal(transport._PinnedHTTPSConnection):
        def connect(self):
            raise ConnectionRefusedError

        def request(self, *args, **kwargs):
            raise AssertionError("unexpected request")

    monkeypatch.setattr(transport, "_PinnedHTTPSConnection", Refusal)
    store = Store(tmp_path)
    channels = DeliveryChannelStore(store, keyring_backend=SimpleNamespace())
    store.data["delivery_channels"]["a"] = {"id": "a", "name": "test", "kind": "wecom"}
    monkeypatch.setattr(
        channels, "configuration_for", lambda _: {"endpoint": "https://test.example.org/post"}
    )
    sender = transport.DeliveryTransport(channels, resolver=lambda *_: ["93.184.216.34"])
    with pytest.raises(AutomationError) as err:
        await channels.test("a", transport=sender)
    assert (err.value.status, err.value.code) == (502, "delivery_channel_test_failed")


@pytest.mark.asyncio
async def test_readiness_smtp_login_gap(tmp_path):
    import threading

    from app.research_web.automation.transport import DeliveryTransport
    from app.research_web.market_store import MarketStoreCancelled
    from app.research_web.market_store.operation import operation_context

    async def scenario(mode):
        calls = []
        owner = threading.get_ident()

        class SMTP:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                calls.append("close")

            def starttls(self, **kwargs):
                calls.append("tls")

            def login(self, *_):
                assert threading.get_ident() != owner
                calls.append("login")
                if mode == "revoke":
                    clock.decision = ("blocked", "access_denied", None)
                if mode == "cancel":
                    context.cancel()

            def send_message(self, _message):
                calls.append("send")

        channels = SimpleNamespace(
            get=lambda cid: {"id": cid, "kind": "smtp", "enabled": True, "configured": True},
            configuration=lambda _: {
                "smtp_host": "smtp.example.test",
                "smtp_port": 587,
                "smtp_username": "offline",
                "secret": "sample",
                "sender": "a@example.test",
                "recipients": ["b@example.test"],
            },
        )
        sender = DeliveryTransport(channels, smtp_factory=lambda *args, **kwargs: SMTP())
        app, _, clock = _offline_delivery(tmp_path / mode, sender, asyncio.sleep, ["a"])
        app.channel_store = channels
        ready = app._readiness_key

        def check(plan):
            assert threading.get_ident() == owner
            return ready(plan)

        app._readiness_key = check
        with operation_context() as context:
            context.record_committed("offline")
            await app.tick()
            if mode == "cancel":
                with pytest.raises(MarketStoreCancelled) as err:
                    await app.wait_for_idle()
                assert err.value.outcome == context.outcome
            else:
                await app.wait_for_idle()
        assert calls == ["tls", "login"] + (["send"] if mode == "ok" else []) + ["close"], (
            mode,
            calls,
        )
        row = app.list_runs()["items"][0]
        assert row["delivery_status"] == ("delivered" if mode == "ok" else "failed")
        if mode != "ok":
            assert row["delivery_failure_code"] == (
                "readiness_cancelled" if mode == "cancel" else "readiness_access_denied"
            )

    for mode in ("revoke", "cancel", "ok"):
        await scenario(mode)


@pytest.mark.asyncio
async def test_readiness_ordinary_transport_policy(tmp_path, monkeypatch):
    from app.research_web.automation import transport
    from app.research_web.automation.delivery import DeliveryDispatcher

    async def scenario(mode):
        calls = []
        delays = []

        class Connection(transport._PinnedHTTPSConnection):
            def connect(self):
                calls.append("connect")
                if mode == "refused":
                    raise ConnectionRefusedError

            def request(self, *args, **kwargs):
                calls.append("post")

            def getresponse(self):
                if mode == "lost":
                    raise OSError
                return SimpleNamespace(status=503, getheaders=list, read=lambda _: b"")

        monkeypatch.setattr(transport, "_PinnedHTTPSConnection", Connection)
        channels = SimpleNamespace(
            get=lambda cid: {"id": cid, "kind": "wecom", "enabled": True, "configured": True},
            configuration=lambda _: {"endpoint": "https://test.example.org/post"},
        )
        sender = transport.DeliveryTransport(channels, resolver=lambda *_: ["93.184.216.34"])

        async def pause(delay):
            delays.append(delay)

        app = AutomationService(
            Store(tmp_path / mode),
            scheduler=False,
            target_resolver=lambda *_: {"version": 2, "sha256": "a" * 64},
            executor=lambda *_: {"status": "completed"},
            channel_store=channels,
            dispatcher=DeliveryDispatcher(transport=sender, sleep=pause),
        )
        uid = app.create(automation_body())["id"]
        app.store.data["automations"][uid]["delivery"]["channel_ids"] = ["a"]
        await app.run(uid)
        await app.wait_for_idle()
        row = app.list_runs()["items"][0]
        assert row["research_status"] == "completed" and row["delivery_status"] == "failed"
        if mode == "refused":
            assert calls == ["connect"] * 4 and delays == [5, 30, 120]
            assert row["delivery_failure_code"] == "delivery_failed"
        else:
            assert calls == ["connect", "post"] and delays == [], (mode, calls, delays)
            assert row["delivery_failure_code"] == "delivery_unconfirmed"

    for mode in ("refused", "lost", "503"):
        await scenario(mode)


@pytest.mark.asyncio
async def test_readiness_legacy_account_rollback(tmp_path, monkeypatch):
    import json

    from app.research_web.automation.channels import KEYRING_SERVICE, DeliveryChannelStore
    from app.research_web.automation.models import DeliveryChannelPut

    uid = "delivery-offline"
    account = f"channel:{uid}:configuration"
    raw = json.dumps({"endpoint": "https://example.org/old", "secret": "offline"})
    vault = {(KEYRING_SERVICE, account): raw}
    backend = SimpleNamespace(
        get_password=lambda s, a: vault.get((s, a)),
        set_password=lambda s, a, v: vault.update({(s, a): v}),
        delete_password=lambda s, a: vault.pop((s, a), None),
    )
    store = Store(tmp_path)
    channels = DeliveryChannelStore(store, keyring_backend=backend)
    old = {
        "id": uid,
        "name": "old",
        "kind": "webhook",
        "configured": True,
        "enabled": True,
        "credential_ref": {"service": KEYRING_SERVICE, "account": account},
    }
    store.data["delivery_channels"][uid] = old
    store.save()
    body = DeliveryChannelPut(
        id=uid, name="new", kind="webhook", endpoint="https://example.org/new"
    )

    def fail():
        raise OSError("offline")

    with monkeypatch.context() as patch:
        patch.setattr(store, "save", fail)
        with pytest.raises(OSError):
            channels.put(body)
    assert channels.get(uid) == old and vault == {(KEYRING_SERVICE, account): raw}
    restored = DeliveryChannelStore(Store(tmp_path), keyring_backend=backend)
    assert restored.configuration(uid)["endpoint"].endswith("/old")
    new = restored.put(body)
    assert new["credential_ref"]["account"] != account and (KEYRING_SERVICE, account) not in vault
    assert restored.configuration(uid)["secret"] == "offline"
    assert restored.configuration(uid)["endpoint"].endswith("/new")
    with pytest.raises(AutomationError):
        restored.configuration_for(old)


@pytest.mark.asyncio
async def test_readiness_smtp_cancel_task_during_login():
    import threading

    from app.research_web.automation.transport import DeliveryTransport

    loop = asyncio.get_running_loop()
    entered = asyncio.Event()
    closed = asyncio.Event()
    release = threading.Event()
    calls = []

    class SMTP:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            loop.call_soon_threadsafe(closed.set)

        def starttls(self, **kwargs):
            calls.append("tls")

        def login(self, *_):
            calls.append("login")
            loop.call_soon_threadsafe(entered.set)
            assert release.wait(5)

        def send_message(self, _message):
            calls.append("send")

    channels = SimpleNamespace(
        configuration=lambda _: {
            "smtp_host": "smtp.example.test",
            "smtp_port": 587,
            "smtp_username": "offline",
            "secret": "sample",
            "sender": "a@example.test",
            "recipients": ["b@example.test"],
        }
    )
    sender = DeliveryTransport(channels, smtp_factory=lambda *args, **kwargs: SMTP())
    task = asyncio.create_task(sender({"id": "a", "kind": "smtp"}, {"status": "completed"}))
    try:
        await asyncio.wait_for(entered.wait(), 5)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    finally:
        release.set()
    await asyncio.wait_for(closed.wait(), 5)
    assert calls == ["tls", "login"], calls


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


def test_report_schedule_migration_saves_automation_before_disabling_legacy(tmp_path):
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
    service = AutomationService(store, research=research, scheduler=False)

    preview = service.preview_report_schedule_migrations()
    applied = service.apply_report_schedule_migrations(["weekly-report"])

    assert preview["items"][0]["workflow_id"] == "weekly-report"
    automation = service.list()["items"][0]
    assert automation["target"]["version"] == 3
    assert automation["enabled"] is True
    assert catalog.data["workflows"]["weekly-report"]["schedule"]["enabled"] is False
    assert applied["migrated"][0]["automation_id"] == automation["id"]


def test_report_schedule_migration_rolls_back_both_indexes_on_failure(tmp_path):
    store = Store(tmp_path)
    catalog = SimpleNamespace(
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
@pytest.mark.parametrize("seconds", [299, 300, 301])
async def test_readiness_real_scheduler_revision(tmp_path, seconds):
    from app.research_web.automation.service import ScheduledReader
    from app.research_web.datahub.readiness import ReadinessReader
    from tests.research_web.test_datahub_warehouse import ReadinessTests

    warehouse = ReadinessTests()
    warehouse.setUp()

    def provider(uid, version, due):
        assert (uid, version, due) == (plan_id, 1, original)
        return (
            ScheduledReader(
                "alice",
                warehouse.scope,
                warehouse.dataset,
                ReadinessReader(warehouse.service, warehouse.lookup),
            ),
            warehouse.period,
        )

    app, plan_id, clock = _gated_service(tmp_path, provider)
    original = clock.now
    entered, release = asyncio.Event(), asyncio.Event()

    async def execute(plan, row):
        clock.executions.append(row["id"])
        entered.set()
        await release.wait()
        return {"status": "completed", "suppress_delivery": True}

    app.executor = execute

    async def fire():
        await asyncio.gather(
            *(app._scheduled_fire(plan_id, original.isoformat()) for _ in range(2))
        )

    await fire()
    assert app.get(plan_id)["readiness"]["status"] == "pending" and not app.list_runs()["items"]
    warehouse.commit(*warehouse.facts)
    await fire()
    await asyncio.wait_for(entered.wait(), 3)
    try:
        warehouse.commit(
            replace(
                warehouse.facts[0],
                source_version="v2",
                value_json="2",
                ingested_at=warehouse.t + 2 * MIN,
            )
        )
        clock.now = original + MIN
        await fire()
        assert app.get(plan_id)["readiness"] == {"status": "pending", "reason": "run_active"}
        assert len(app.list_runs()["items"]) == 1
    finally:
        release.set()
        await app.wait_for_idle()
    clock.now = original + timedelta(seconds=seconds)
    await fire()
    await app.wait_for_idle()
    if seconds <= 300:
        await asyncio.gather(app.run(plan_id), app.tick())
    else:
        assert app.get(plan_id)["readiness"]["reason"] == "deadline_exceeded"
    restored = AutomationService(
        Store(tmp_path),
        scheduler=False,
        now=lambda: clock.now,
        readiness_provider=provider,
        target_resolver=lambda *_: {"version": 2, "sha256": "a" * 64},
        executor=execute,
    )
    await restored.start()
    await restored.wait_for_idle()
    runs = restored.list_runs()["items"]
    assert len(runs) == len(clock.executions) == (2 if seconds <= 300 else 1)
    assert all(row["research_status"] == "completed" for row in runs)
    assert {row["id"] for row in runs} == set(clock.executions)


@pytest.mark.asyncio
async def test_readiness_ordinary_restart_does_not_repeat_partial_delivery(tmp_path):
    class Crash(BaseException):
        pass

    sent = []

    async def deliver(run, channel, event):
        sent.append(channel["id"])
        if channel["id"] == "b":
            raise Crash
        return {"status": "delivered", "attempts": 1, "failure_code": None}

    def service():
        return AutomationService(
            Store(tmp_path),
            scheduler=False,
            executor=lambda *_: pytest.fail("unexpected research"),
            channel_store=SimpleNamespace(
                get=lambda cid: {"id": cid, "enabled": True, "configured": True}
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
    with pytest.raises(Crash):
        await app._deliver(row["definition_snapshot"], row)
    for _ in range(2):
        restored = service()
        await asyncio.gather(restored.start(), restored.start())
        await restored.wait_for_idle()
        run = restored.list_runs()["items"][0]
        assert (
            run["delivery_status"] == "failed"
            and run["delivery_failure_code"] == "delivery_unconfirmed"
        )
        assert run["delivery_receipts"]["a"]["status"] == "delivered"
        assert run["delivery_receipts"]["b"]["manual_required"] is True
        assert sent == ["a", "b"]
    # Old snapshots cannot distinguish not-yet-sent from accepted without an ack.
    legacy = restored.store.data["automation_runs"][row["id"]]
    legacy.pop("delivery_receipts")
    legacy.update(delivery_status="pending", delivery_failure_code=None)
    restored.store.save()
    restored = service()
    await restored.start()
    await restored.wait_for_idle()
    assert restored.list_runs()["items"][0]["delivery_failure_code"] == "delivery_unconfirmed"
    assert sent == ["a", "b"]


@pytest.mark.asyncio
@pytest.mark.parametrize("startup", [False, True])
async def test_failed_date_job_rearms_and_allows_peer(tmp_path, monkeypatch, startup):
    service, uid, clock = _gated_service(tmp_path)
    due = clock.now.isoformat()
    peer = service.create(automation_body(), readiness_wait_minutes=5)
    service.enable(peer["id"])
    service.store.data["automations"][peer["id"]]["next_run_at"] = due
    jobs = {}
    service.scheduler = SimpleNamespace(
        running=True,
        remove_job=lambda key: jobs.pop(key, None),
        get_job=jobs.get,
        add_job=lambda callback, *args, **kw: jobs.update({kw["id"]: (callback, kw)}),
    )
    save = service.store.save

    def fail_once():
        if not service.store.data["automations"][uid].get("readiness"):
            return save()
        monkeypatch.setattr(service.store, "save", save)
        raise OSError("offline")

    monkeypatch.setattr(service.store, "save", fail_once)
    with pytest.raises(OSError):
        if startup:
            await service.start()
        else:
            await service._scheduled_fire(uid, due)
    assert service.get(peer["id"])["readiness"]["reason"] == "missing_authority"
    callback, job = jobs.pop("automation:" + uid)
    assert job["args"] == [uid, due] and job["run_date"] > clock.now
    clock.now = job["run_date"]
    await callback(*job["args"])
    assert service.get(uid)["readiness"]["reason"] == "missing_authority"
    assert not clock.executions


@pytest.mark.asyncio
async def test_running_save_failure_releases_revision(tmp_path, monkeypatch):
    service, _uid, clock = _gated_service(tmp_path)
    key = "automation-run-" + "a" * 64
    monkeypatch.setattr(service, "_readiness_key", lambda _: ("ready", "verified", key))
    await service.tick()
    save = service.store.save

    def fail_once():
        monkeypatch.setattr(service.store, "save", save)
        raise StoreError("offline")

    monkeypatch.setattr(service.store, "save", fail_once)
    await asyncio.gather(service.tasks[key], return_exceptions=True)
    assert key not in service.tasks and not clock.executions
    assert Store(tmp_path).data["automation_runs"][key]["research_status"] == "failed"
    key = "automation-run-" + "b" * 64
    await service.tick()
    await service.wait_for_idle()
    assert clock.executions == [key]


@pytest.mark.asyncio
async def test_date_callback_respects_maintenance_and_latest_eligibility(tmp_path):
    service, uid, clock = _gated_service(tmp_path)
    jobs = {}
    service.scheduler = SimpleNamespace(
        remove_job=lambda key: jobs.pop(key, None),
        get_job=jobs.get,
        add_job=lambda callback, *args, **kw: jobs.update({kw["id"]: (callback, kw)}),
    )
    service.research = SimpleNamespace(maintenance=SimpleNamespace(transaction=True))
    due = clock.now.isoformat()
    await service._scheduled_fire(uid, due)
    callback, job = jobs.pop("automation:" + uid)
    assert job["args"] == [uid, due] and job["run_date"] > clock.now
    assert not service.get(uid).get("readiness") and not clock.executions
    service.research.maintenance.transaction = False
    clock.now = job["run_date"]

    async def collection_failure(now):
        service.eligibility = lambda _: False
        raise RuntimeError("offline")

    service.collection_tick = collection_failure
    with pytest.raises(RuntimeError, match="offline"):
        await callback(*job["args"])
    assert not jobs and not clock.executions


@pytest.mark.asyncio
async def test_date_job_rearms_new_period_after_second_save_fails(tmp_path, monkeypatch):
    service, uid, clock = _gated_service(tmp_path)
    due = clock.now
    latest = due + timedelta(days=3)
    clock.now = latest + timedelta(seconds=1)
    jobs = {}
    service.scheduler = SimpleNamespace(
        remove_job=lambda key: jobs.pop(key, None),
        get_job=jobs.get,
        add_job=lambda callback, *args, **kw: jobs.update({kw["id"]: (callback, kw)}),
    )
    save = service.store.save
    writes = 0

    def fail_second():
        nonlocal writes
        writes += 1
        if writes == 2:
            raise StoreError("offline")
        return save()

    monkeypatch.setattr(service.store, "save", fail_second)
    with pytest.raises(StoreError):
        await service._scheduled_fire(uid, due.isoformat())
    assert Store(tmp_path).data["automations"][uid]["next_run_at"] == latest.isoformat()
    callback, job = jobs.pop("automation:" + uid)
    assert job["args"] == [uid, latest.isoformat()] and job["run_date"] > clock.now
    clock.now = job["run_date"]
    await callback(*job["args"])
    assert service.get(uid)["readiness"]["reason"] == "missing_authority"
    assert writes == 3 and not clock.executions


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
    elif persistent:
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
    assert disk["delivery_status"] == ("pending" if persistent else "failed")
    if not persistent:
        assert disk["delivery_failure_code"] == (
            "service_stopped" if checkpoint == "cancel" else "storage_unavailable"
        )
    assert len(sent) == int(checkpoint != "sending")
    for _ in range(2):
        restored = service()
        await restored.start()
        await restored.wait_for_idle()
        item = restored.list_runs()["items"][0]
        assert item["research_status"] == "completed"
        if persistent and checkpoint != "sending":
            assert item["delivery_receipts"]["a"]["manual_required"] is True
        if persistent and checkpoint == "sending":
            assert item["delivery_status"] == "delivered"
        assert len(sent) == int(persistent or checkpoint != "sending")
        assert research == (["existing"] if resume else ["new"])


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["webhook", "feishu_app"])
@pytest.mark.parametrize("change", ["cancel", "revoke", "revision", "allow"])
async def test_business_connection_guard(tmp_path, monkeypatch, kind, change):
    import threading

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
