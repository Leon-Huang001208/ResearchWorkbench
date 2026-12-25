import asyncio
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
import test_api
from test_automation_service import MIN, automation_body

from app.research_web.automation.correction_window import (
    Binding,
    CorrectionWindow,
    Impact,
    Report,
)
from app.research_web.automation.models import AutomationError, AutomationSchedule
from app.research_web.automation.schedule import next_occurrence
from app.research_web.automation.service import AutomationService
from app.research_web.store import Store, StoreError


def test_monthly_schedule_uses_last_day_when_requested_day_is_missing():
    schedule = AutomationSchedule(
        kind="monthly",
        timezone="Asia/Shanghai",
        day=31,
        hour=9,
        minute=30,
    )

    assert next_occurrence(schedule, datetime(2028, 2, 1, tzinfo=UTC)) == datetime(
        2028, 2, 29, 1, 30, tzinfo=UTC
    )


def test_nonexistent_dst_time_moves_to_first_valid_minute():
    schedule = AutomationSchedule(
        kind="daily",
        timezone="America/New_York",
        hour=2,
        minute=30,
    )

    assert next_occurrence(schedule, datetime(2026, 3, 8, 5, tzinfo=UTC)) == datetime(
        2026, 3, 8, 7, tzinfo=UTC
    )


def test_repeated_dst_time_uses_first_occurrence_only():
    schedule = AutomationSchedule(
        kind="daily",
        timezone="America/New_York",
        hour=1,
        minute=30,
    )

    assert next_occurrence(schedule, datetime(2026, 11, 1, 4, tzinfo=UTC)) == datetime(
        2026, 11, 1, 5, 30, tzinfo=UTC
    )
    assert next_occurrence(schedule, datetime(2026, 11, 1, 5, 31, tzinfo=UTC)) == datetime(
        2026, 11, 2, 6, 30, tzinfo=UTC
    )


def test_once_schedule_rejects_naive_timestamp():
    try:
        AutomationSchedule(kind="once", timezone="Asia/Shanghai", once_at="2026-09-11T09:00:00")
    except ValueError as exc:
        assert "once_at" in str(exc)
    else:
        raise AssertionError("naive once_at must be rejected")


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
@pytest.mark.parametrize("mode", ["first", "intent", "retry", "second", "timeout", "retry_timeout"])
async def test_readiness_delivery_checkpoint(tmp_path, monkeypatch, mode):
    from copy import deepcopy

    from app.research_web.automation.delivery import BeforeSendError

    retry = mode in {"intent", "retry", "retry_timeout"}
    sent = []
    saved = []

    async def send(channel, _event):
        sent.append(channel["id"])
        if mode == "second":
            raise BeforeSendError
        if channel["id"] == "a" and (mode.endswith("timeout") or (retry and len(sent) == 1)):
            raise TimeoutError

    app, _, clock = _offline_delivery(tmp_path, send, lambda _: asyncio.sleep(0), ["a", "b"])
    key = clock.decision[2]
    if retry:
        app.delivery_lookup = lambda *_: "not_delivered"
        await app.tick()
        await app.wait_for_idle()
        old = deepcopy(app.store.data["automation_runs"][key]["delivery_receipts"])
        old_attempt = old["a"]["attempt_id"]
        app.delivery_lookup = lambda _r, _c, aid: "not_delivered" if aid == old_attempt else None
        assert old["a"]["status"] == "not_delivered"
        assert sent == ["a", "b"]
    save = app.store.save
    failed = False

    def checkpoint():
        nonlocal failed
        row = app.store.data["automation_runs"].get(key, {})
        receipt = row.get("delivery_receipts", {}).get("a", {})
        sending = receipt.get("status") == "sending"
        if (
            not failed
            and not mode.endswith("timeout")
            and (mode == "intent" or (sending and (mode != "second" or saved)))
        ):
            failed = True
            raise StoreError("offline")
        save()
        if sending:
            saved.append(deepcopy(receipt))

    monkeypatch.setattr(app.store, "save", checkpoint)
    if not retry:
        await app.tick()
        await app.wait_for_idle()
    elif mode == "retry_timeout":
        await app.retry_delivery_target(key, "a")
    else:
        with pytest.raises(StoreError):
            await app.retry_delivery_target(key, "a")
    save()  # A later unrelated write must not commit a rejected retry request.
    row = Store(tmp_path).data["automation_runs"][key]
    assert row["research_status"] == "completed"
    receipts = row["delivery_receipts"]
    if mode.endswith("timeout"):
        assert receipts["a"]["status"] == "unknown" and receipts["a"]["manual_required"]
        assert receipts["a"]["attempt_id"] == saved[0]["attempt_id"]
        assert sent == (["a", "b", "a"] if retry else ["a", "b"])
        return
    assert failed
    assert row["delivery_status"] == ("failed" if mode == "intent" else "pending")
    assert row["delivery_attempts"] == (0 if mode == "first" else 1)
    if retry:
        expected_receipts = (
            {**old, "a": {**old["a"], "retry_requires_action": True}} if mode == "retry" else old
        )
        assert sent == ["a", "b"] and receipts == expected_receipts
        assert row.get("delivery_retry_target") == (
            None if mode == "intent" else {"channel_id": "a", "attempt_id": old["a"]["attempt_id"]}
        )
    elif mode == "second":
        assert sent == ["a"] and receipts == {
            "a": {**saved[0], "status": "paused", "unsent": True, "retry_requires_action": False}
        }
        return
    else:
        assert not sent and not receipts
    for _ in range(2):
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
        await restored.start()
        await restored.wait_for_idle()
        assert sent == (["a", "b", "a"] if mode == "retry" else ["a", "b"])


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
@pytest.mark.parametrize("initial", ["running", "completed", "queued", "before_send"])
@pytest.mark.parametrize("persistent", [False, True])
async def test_restart_after_receipt_save_failure(tmp_path, monkeypatch, initial, persistent):
    sent, lookups, sessions = [], [], []
    checks = []

    def channel(cid):
        checks.append(cid)
        return {"id": cid, "enabled": True, "configured": True}

    async def detail(session_id):
        sessions.append(session_id)
        return {
            "status": "completed",
            "can_cancel": False,
            "messages": [{"role": "assistant", "text": "done"}],
        }

    async def deliver(run, channel, event):
        sent.append(channel["id"])
        return {"status": "delivered", "attempts": 1, "failure_code": None}

    def lookup(run_id, channel_id, attempt):
        lookups.append((run_id, channel_id, attempt, list(sent)))
        return "accepted"

    def service():
        return AutomationService(
            Store(tmp_path),
            research=SimpleNamespace(detail=detail),
            scheduler=False,
            executor=lambda *_: pytest.fail("unexpected research"),
            channel_store=SimpleNamespace(get=channel),
            dispatcher=SimpleNamespace(deliver=deliver),
            delivery_lookup=lookup,
            target_resolver=lambda *_: {"version": 2, "sha256": "a" * 64},
        )

    app = service()
    plan = app.create(
        automation_body(delivery={"channel_ids": ["a", "b"], "include_attachments": False})
    )
    row = app._new_run(
        plan["id"],
        trigger="schedule",
        scheduled_for=None,
        retry_of=None,
        status="completed" if initial == "before_send" else initial,
    )
    row["session_id"] = "s"
    if initial in {"completed", "before_send"}:
        row.update(delivery_status="pending", summary="done")
    app.store.save()
    save = app.store.save

    def fail_receipt():
        status = "sending" if initial == "before_send" else "delivered"
        if row["delivery_receipts"].get("a", {}).get("status") == status:
            if not persistent:
                monkeypatch.setattr(app.store, "save", save)
            raise StoreError("offline")
        save()

    monkeypatch.setattr(app.store, "save", fail_receipt)
    if initial == "queued":
        app.executor = lambda *_: {"status": "completed", "summary": "done"}
        await app._execute(row["id"])
    else:
        await app.start()
    await app.wait_for_idle()
    pending = Store(tmp_path).data["automation_runs"][row["id"]]
    assert sent == ([] if initial == "before_send" else ["a"])
    assert pending["summary"] == "done"
    assert pending["research_status"] == "completed" and pending["failure_code"] is None
    assert pending["delivery_status"] == "pending"
    first = pending["delivery_receipts"].get("a")
    if initial == "before_send":
        assert first is None
    else:
        assert first["status"] == ("sending" if persistent else "delivered")
    checks.clear()
    for _ in range(2):
        restored = service()
        await restored.start()
        await restored.wait_for_idle()
        final = Store(tmp_path).data["automation_runs"][row["id"]]
        assert final["research_status"] == "completed" and final["delivery_status"] == "delivered"
        if first:
            assert final["delivery_receipts"]["a"]["attempt_id"] == first["attempt_id"]
        assert sent == ["a", "b"] and "b" in checks
        assert sessions == (["s"] if initial == "running" else [])
        assert lookups == (
            [(row["id"], "a", first["attempt_id"], ["a"])] if persistent and first else []
        )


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


# Offline host fixtures. No transport, production channel or external provider.
ORIGIN = {"source_kind": "data", "source_id": "margin", "old_version": "v1"}
REPORT = Report(
    principal_id="owner",
    run_id="report",
    version_sha256="a" * 64,
    approval_digest="b" * 64,
)
B = Binding(
    **REPORT.model_dump(),
    account="team",
    execution_id="run",
    target_id="client",
    channel_id="mail",
    revision="c" * 64,
    opens_at=820,
    closes_at=830,
    expires_at=930,
    required="delivered",
)


def proof(key="c1", **changes):
    fields = dict(
        **REPORT.model_dump(),
        **ORIGIN,
        correction_id=key,
        reason="different period",
        citation_ids=("ref1",),
        evidence_id="ev",
        complete=True,
        result="excluded",
    )
    return Impact(**{**fields, **changes})


@pytest.fixture
def host(tmp_path):
    h = SimpleNamespace(
        now=829, rows=[B], proofs={}, review=False, valid=True, queries=[], reply=None
    )

    def lookup(*args):
        h.queries.append(args)
        return h.reply

    def restart():
        store = Store(tmp_path)
        h.run = store.data["automation_runs"].setdefault(
            "run",
            {
                "id": "run",
                "report_run_id": "report",
                "delivery_targets": {"mail": B.revision},
                "delivery_receipts": {},
            },
        )
        h.window = CorrectionWindow(
            store,
            account="team",
            bindings=lambda *_: h.rows,
            resolve=lambda _, k: h.proofs.get(k),
            authorize=lambda action, actor, _: (
                h.valid if action == "deliver" else h.review and actor == "current"
            ),
            lookup=lookup,
            clock=lambda: h.now,
        )

    h.restart = restart
    restart()
    h.observe = lambda key="c1": h.window.observe("report", key, **ORIGIN)
    h.check = lambda **kwargs: h.window.check("run", "mail", **kwargs)
    return h


def test_prequeue_multiple_and_restart(host):
    h = host
    for key in ["c1", "c2", "c1"]:
        h.observe(key)
    h.proofs["c1"] = proof()
    assert h.check()["action"] == "hold"
    h.restart()
    for reason in ["direct", "derived"]:
        h.proofs["c2"] = proof("c2", result="hit", reason=reason)
        assert h.check()["action"] == "hold"
    h.proofs["c2"] = proof("c2")
    assert h.check()["action"] == "eligible"
    h.observe()
    assert h.check()["action"] == "eligible"


def test_filtered_or_incomplete_never_excludes(host):
    host.observe()
    for value in [
        None,
        [],
        {},
        proof().model_dump(),
        proof(result="unknown"),
        proof(complete=False),
        proof().model_copy(update={"old_version": ""}),
        proof(old_version="other"),
        proof(source_id="other"),
        proof("c2"),
        proof(principal_id="actor"),
        proof(run_id="other"),
        proof(version_sha256="e" * 64),
    ]:
        host.proofs["c1"] = value
        assert host.check()["action"] == "hold"


def test_reapproval_cannot_reuse_old_proof(host):
    host.observe()
    host.proofs["c1"] = proof()
    assert host.check()["action"] == "eligible"
    host.rows = [B.model_copy(update={"approval_digest": "d" * 64})]
    assert host.check()["action"] == "hold"


def test_dispute_current_actor_and_evidence(host):
    h = host
    h.observe()
    h.proofs["c1"] = proof(disputed=True)
    assert h.check()["action"] == "hold"

    def sign(actor="current", reason="checked period"):
        h.window.sign(REPORT, "c1", "ev", actor, reason)

    with pytest.raises(AutomationError):
        sign()
    h.review = True
    with pytest.raises(AutomationError):
        sign("owner")
    with pytest.raises(AutomationError):
        sign(reason=" ")
    sign()
    h.restart()
    assert h.check()["action"] == "eligible"
    h.review = False
    assert h.check()["action"] == "hold"
    h.review = True
    h.proofs["c1"] = proof(disputed=True, evidence_id="new")
    assert h.check()["action"] == "hold"
    h.proofs["c1"] = proof(disputed=True, result="hit")
    with pytest.raises(AutomationError):
        sign()


def test_windows_and_grace(host):
    host.observe()
    host.proofs["c1"] = proof()
    assert host.check()["action"] == "eligible"
    for host.now in [819, 830, 915]:
        assert host.check()["action"] == "manual"
    host.rows = [B.model_copy(update={"grace_until": 950})]
    assert host.check()["action"] == "eligible"
    host.now = 930
    assert host.check()["action"] == "manual"
    host.now = 829
    host.valid = False
    assert host.check()["action"] == "manual"


def test_connection_and_restart_never_reclaim(host):
    h = host
    assert h.check()["action"] == "eligible"
    h.run["delivery_receipts"]["mail"] = {"attempt_id": "first", "status": "sending"}
    assert h.check(active_attempt="wrong")["action"] == "verify"
    assert h.check(active_attempt="first")["action"] == "content_clear"
    h.observe()
    assert h.check(active_attempt="first")["action"] == "hold"
    h.restart()
    h.proofs["c1"] = proof()
    assert h.check()["action"] == "verify"
    assert h.queries == [("run", "mail", "first")]
    assert h.run["delivery_receipts"]["mail"]["status"] == "sending"


def test_legacy_accepted_is_not_delivered(host):
    h = host
    h.run["delivery_receipts"]["mail"] = {"attempt_id": "first", "status": "delivered"}
    h.observe()
    for h.reply in [None, "accepted", "delivered", "signed", "not_delivered"]:
        h.restart()
        result = h.check()
        assert h.queries[-1] == ("run", "mail", "first")
        if h.reply in (None, "not_delivered"):
            assert result["action"] == "verify"
        else:
            assert result == {
                "action": "recorded",
                "attempt_id": "first",
                "evidence": h.reply,
                "complete": h.reply != "accepted",
            }


def test_operations_original_attempt(host):
    target = {
        "account": "team",
        "target_id": "client",
        "revision": B.revision,
        "status": "accepted",
        "attempts": [{"id": "orig", "status": "accepted"}],
    }
    host.run["delivery_targets"]["mail"] = target
    host.observe()
    assert host.check()["action"] == "verify"
    host.reply = "accepted"
    assert host.check() == {
        "action": "recorded",
        "attempt_id": "orig",
        "evidence": "accepted",
        "complete": False,
    }
    host.rows = [B.model_copy(update={"required": "accepted"})]
    assert host.check()["complete"]
    target["status"] = target["attempts"][0]["status"] = "unknown"
    host.reply = "delivered"
    assert host.check()["evidence"] == "delivered"
    assert host.queries == [("run", "mail", "orig")] * 4
    target["status"] = target["attempts"][0]["status"] = "signed"
    assert host.check()["action"] == "verify"
    host.run["delivery_receipts"]["mail"] = {
        "status": "delivered",
        "attempt_id": "second",
    }
    assert host.check()["action"] == "verify"


def test_no_request_fallback(host):
    for rows in [
        [],
        None,
        [B, B.model_copy(update={"target_id": "other"})],
        [B.model_copy(update={"account": "other"})],
        [B.model_copy(update={"revision": "other"})],
        [B.model_copy(update={"execution_id": "other"})],
    ]:
        host.rows = rows
        assert host.check()["action"] == "verify"
    host.rows = [B]
    del host.run["report_run_id"]
    assert host.check()["action"] == "verify"


def test_conflicting_correction_stays_closed(host):
    host.observe()
    with pytest.raises(AutomationError):
        host.window.observe("report", "c1", **{**ORIGIN, "source_id": "other"})
    host.restart()
    host.proofs["c1"] = proof()
    assert host.check()["action"] == "hold"


def test_failed_save_cannot_release(host, monkeypatch):
    host.observe()
    host.proofs["c1"] = proof()

    def fail():
        raise OSError

    monkeypatch.setattr(host.window.store, "save", fail)
    with pytest.raises(OSError):
        host.check()
    host.restart()
    host.proofs.clear()
    assert host.check()["action"] == "hold"


def test_report_hold_spans_channels(host):
    host.run["delivery_targets"]["chat"] = B.revision
    other = B.model_copy(update={"target_id": "other", "channel_id": "chat"})
    host.window.bindings = lambda _, cid: [B if cid == "mail" else other]
    host.observe()
    host.proofs["c1"] = proof(result="hit")
    for cid in ["mail", "chat"]:
        assert host.window.check("run", cid)["action"] == "hold"
    host.proofs["c1"] = proof()
    assert host.window.check("run", "chat")["action"] == "eligible"


def test_wrong_account_and_provider_failure(host):
    host.observe()
    host.proofs["c1"] = proof()
    host.window.account = "different"
    host.rows = [B.model_copy(update={"account": "different"})]
    assert host.check()["action"] == "hold"
    host.restart()
    host.rows = [B]

    def unavailable(*args):
        raise TimeoutError

    host.window.resolve = unavailable
    assert host.check()["action"] == "hold"
    host.run["delivery_receipts"]["mail"] = {"attempt_id": "orig", "status": "unknown"}
    host.window.lookup = unavailable
    assert host.check() == {"action": "verify", "attempt_id": "orig"}


def test_offline_owner_does_not_repeat_after_timeout(host):
    sent = []

    def owner():
        if host.check()["action"] != "eligible":
            return
        host.run["delivery_receipts"]["mail"] = {"attempt_id": "orig", "status": "sending"}
        host.window.store.save()
        if host.check(active_attempt="orig")["action"] == "content_clear":
            sent.append((B.target_id, B.version_sha256))

    host.observe()
    owner()
    assert sent == []
    host.proofs["c1"] = proof()
    owner()
    host.observe("second")
    host.proofs["second"] = proof("second")
    for host.reply in [None, "accepted", "delivered"]:
        host.restart()
        host.observe("second")
        owner()
    assert sent == [("client", B.version_sha256)]
    assert host.queries == [("run", "mail", "orig")] * 3


def test_report_resolver_rechecks_live_evidence_before_send(host):
    from dataclasses import replace

    from app.research_web.report_workflows import correction_scope as scope

    original = scope.Report(**REPORT.model_dump())
    old = scope.Source("data", "margin", "v1")
    other = scope.Source("data", "margin", "v2")
    leaf = scope.Citation("ref", other, ())
    clean = scope.CorrectionEvidence(original, "current", "c1", old, (leaf,), "clean", True, True)
    snapshots = {"c1": clean}
    calls = []

    def load(actor, report, key):
        calls.append((actor, report, key))
        return snapshots.get(key)

    resolver = scope.CorrectionResolver("current", load)

    def resolve(report, key):
        result = resolver.resolve(scope.Report(**report.model_dump()), key)
        if result.result == "unknown":
            return None
        fields = vars(result).copy()
        binding = fields.pop("report")
        return Impact(**vars(binding), **fields)

    host.window.resolve = resolve
    host.observe()
    assert host.check()["action"] == "eligible"
    assert calls == [("current", original, "c1")]
    host.run["delivery_receipts"]["mail"] = {"status": "sending", "attempt_id": "a"}
    for snapshot in (
        replace(clean, citations=(replace(leaf, source=old),)),
        replace(clean, citations=(replace(leaf, upstream=(old,)),)),
        replace(clean, citations=(replace(leaf, upstream=None),)),
        replace(clean, citations=()),
        replace(clean, authorized=False),
        replace(clean, report=replace(original, approval_digest="d" * 64)),
        replace(clean, corrected=replace(old, source_version="v0")),
    ):
        snapshots["c1"] = replace(snapshot, evidence_id=f"changed-{len(calls)}")
        assert host.check(active_attempt="a")["action"] == "hold"
    snapshots["c1"] = clean
    host.observe("c2")
    assert host.check(active_attempt="a")["action"] == "hold"
    snapshots["c2"] = replace(clean, correction_id="c2", disputed=True, evidence_id="second")
    assert host.check(active_attempt="a")["action"] == "hold"
    host.review = True
    host.window.sign(REPORT, "c2", "second", "current", "Verified the original period")
    host.restart()
    host.window.resolve = resolve
    assert host.check(active_attempt="a")["action"] == "content_clear"
    snapshots["c2"] = replace(snapshots["c2"], authorized=False)
    assert host.check(active_attempt="a")["action"] == "hold"
    assert not host.queries


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode",
    [
        "clear",
        "direct",
        "derived",
        "permission",
        "bytes",
        "approval",
        "binding",
        "second",
        "missing",
        "unbound",
        "unguarded",
        "restart",
        "unknown",
        "accepted",
        "reload",
        "offline",
    ],
)
async def test_report_host_presend_and_restart(tmp_path, mode):
    import hashlib
    import json

    import httpx

    from app.research_web.automation.correction_window import report_window
    from app.research_web.automation.service import _canonical_sha
    from app.research_web.automation.transport import DeliveryTransport
    from app.research_web.report_workflows import correction_scope as scope
    from app.research_web.report_workflows.catalog import ReportWorkflowService
    from app.research_web.report_workflows.runtime import ReportWorkflowRuntime

    posts, checkpoints, queries = [], [], []
    channel = {"id": "mail", "enabled": True, "configured": True, "kind": "feishu"}

    def post(request):
        posts.append(request.url)
        return httpx.Response(204)

    def configure(_):
        nonlocal evidence
        saved = Store(tmp_path)
        checkpoints.append(saved)
        if mode == "direct":
            evidence = replace(evidence, citations=(replace(leaf, source=old),))
        if mode == "derived":
            evidence = replace(evidence, citations=(replace(leaf, upstream=(old,)),))
        if mode == "permission":
            evidence = replace(evidence, authorized=False)
        if mode == "bytes":
            output.write_bytes(b"changed")
        if mode == "approval":
            with catalog._exclusive():
                catalog.data["runs"]["report"]["finalization_binding"]["changed"] = True
                catalog._save()
        if mode == "binding":
            rows[0] = rows[0].model_copy(update={"target_id": "other"})
        if mode == "second":
            app.correction_window.observe("report", "c2", **ORIGIN)
        return {"endpoint": "https://notify.example.test/hook"}

    transport = DeliveryTransport(
        SimpleNamespace(configuration_for=configure), http_transport=httpx.MockTransport(post)
    )
    app, _, clock = _offline_delivery(tmp_path, transport, asyncio.sleep, ["mail"])
    if mode == "unguarded":
        app.dispatcher.transport = transport.__call__
    app.channel_store.get = lambda _: channel
    app.executor = lambda *_: {"status": "completed", "report_run_id": "report"}
    key = clock.decision[2]
    sid = "a" * 36
    app.store.data["sessions"][sid] = {"id": sid}
    output = app.store.directory(sid) / "outputs/research-report.json"
    output.parent.mkdir(parents=True)
    output.write_bytes(b"{}")
    version = hashlib.sha256(output.read_bytes()).hexdigest()
    approval = {"canonical_sha256": version}
    digest = hashlib.sha256(json.dumps(approval, sort_keys=True).encode()).hexdigest()
    catalog = ReportWorkflowService(tmp_path)
    with catalog._exclusive():
        catalog.data["runs"]["report"] = {
            "id": "report",
            "session_id": sid,
            "status": "completed",
            "finalization_status": "finalized",
            "finalization_binding": approval,
        }
        catalog._save()
    rows = [
        B.model_copy(
            update={
                "execution_id": key,
                "revision": _canonical_sha(channel),
                "version_sha256": version,
                "approval_digest": digest,
            }
        )
    ]
    report = scope.Report("owner", "report", version, digest)
    old = scope.Source("data", "margin", "v1")
    leaf = scope.Citation("ref", scope.Source("data", "margin", "v2"), ())
    evidence = scope.CorrectionEvidence(report, "current", "c1", old, (leaf,), "clean", True, True)

    def lookup(*args):
        queries.append(args)
        return "accepted" if mode == "accepted" else None

    def connect(store):
        return report_window(
            store,
            runtime=ReportWorkflowRuntime(None, ReportWorkflowService(tmp_path), None),
            account="team",
            actor="current",
            bindings=lambda *_: rows,
            load=lambda *args: evidence if args[-1] == "c1" else None,
            authorize=lambda *_: True,
            lookup=lookup,
            clock=lambda: 825,
        )

    window = connect(app.store)
    if mode != "offline":
        window.observe("report", "c1", **ORIGIN)
    app.correction_window = None if mode in ("missing", "reload") else window
    if mode == "unbound":
        rows.clear()
    await app.tick()
    await app.wait_for_idle()
    run = Store(tmp_path).data["automation_runs"][key]
    assert run["research_status"] == "completed"
    if mode in ("missing", "unbound", "unguarded", "reload"):
        assert not posts and not checkpoints and not run["delivery_receipts"]
        assert run["delivery_status"] == "pending"
        if mode != "reload":
            return
    else:
        assert len(checkpoints) == 1
        snapshot = checkpoints[0]
        receipt = snapshot.data["automation_runs"][key]["delivery_receipts"]["mail"]
        assert receipt["status"] == "sending" and receipt["attempts"] == 1
        if mode not in ("clear", "restart", "unknown", "accepted", "offline"):
            assert not posts and run["delivery_receipts"]["mail"]["failure_code"].startswith(
                "correction_"
            )
            return
        assert len(posts) == 1 and run["delivery_status"] == "delivered"
        if mode == "clear":
            return
        # Recreate a process exit before the final acknowledgement was saved.
        if mode == "unknown":
            receipt["status"] = "unknown"
        snapshot.save()
    for _ in range(2):
        store = Store(tmp_path)
        restored = AutomationService(
            store,
            scheduler=False,
            now=app.now,
            target_resolver=app.target_resolver,
            channel_store=app.channel_store,
            dispatcher=app.dispatcher,
            correction_window=None if mode == "offline" else connect(store),
        )
        restored._readiness_key = app._readiness_key
        await restored.start()
        await restored.wait_for_idle()
        actual = Store(tmp_path).data["automation_runs"][key]
        assert len(posts) == 1 and len(checkpoints) == 1
        if mode == "reload":
            assert actual["delivery_status"] == "delivered"
        else:
            assert (
                actual["delivery_receipts"]["mail"] == receipt
                and actual["delivery_status"] == "pending"
            )
    if mode not in ("offline", "reload"):
        assert queries == [(key, "mail", receipt["attempt_id"])] * 2
    else:
        assert not queries


isolated_keyring = test_api.isolated_keyring


class TestReportComposition:
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "mode",
        [
            "missing",
            "account",
            "owner",
            "unbound",
            "duplicate",
            "inventory",
            "revoked",
            "wrong_attempt",
            "wrong_binding",
            "future",
            "accepted",
            "valid",
            "unavailable",
            "swapped",
            "alternate",
            "multi",
            "early",
        ],
    )
    async def test_production_report_authority(self, tmp_path, mode):
        import hashlib
        import json
        import time

        import httpx

        from app.research_web.automation.correction_window import AttemptProof, ReportAuthority
        from app.research_web.automation.service import _canonical_sha
        from app.research_web.service import ResearchService

        key = "automation-run-" + "a" * 64
        channel = {"id": "mail", "enabled": True, "configured": True, "kind": "feishu"}
        sid = "b" * 36
        version = hashlib.sha256(b"{}").hexdigest()
        approval = {"canonical_sha256": version}
        now = time.time()
        binding = B.model_copy(
            update={
                "execution_id": key,
                "revision": _canonical_sha(channel),
                "version_sha256": version,
                "approval_digest": hashlib.sha256(json.dumps(approval).encode()).hexdigest(),
                "opens_at": now - 60,
                "closes_at": now + 300,
                "expires_at": now + 600,
            }
        )
        rows = [] if mode == "unbound" else [binding] * (2 if mode == "duplicate" else 1)
        calls, posts = [], []
        allowed = True

        other = {**channel, "id": "other"}
        second = binding.model_copy(
            update={
                "channel_id": "other",
                "target_id": "client2",
                "revision": _canonical_sha(other),
            }
        )
        alternate = False

        def frozen(_, execution, cid):
            nonlocal alternate
            if cid == "other":
                return [second]
            if mode == "alternate" and calls:
                alternate = not alternate
                if alternate:
                    return [binding.model_copy(update={"required": "accepted"})]
            return rows

        def receipt(original, attempt):
            calls.append((original, attempt))
            if mode == "unavailable":
                raise OSError("offline")
            return AttemptProof(
                binding=(
                    binding.model_copy(update={"target_id": "different"})
                    if mode == "wrong_binding"
                    else original
                ),
                attempt_id="other" if mode == "wrong_attempt" else attempt,
                evidence_id="proof",
                status="accepted" if mode in ("accepted", "alternate") else "delivered",
                started_at=now if mode == "early" else time.time(),
                received_at=now + 500 if mode == "future" else time.time(),
            )

        def configure(_):
            nonlocal allowed
            allowed = mode != "revoked"
            return {"endpoint": "https://notify.example.test/hook"}

        def compose():
            store = Store(tmp_path)
            source = ReportAuthority(
                store=store,
                account="other" if mode == "account" else "team",
                actor="owner",
                frozen=frozen,
                corrections=lambda _: None if mode == "inventory" else (),
                load=lambda *_: None,
                authorize=lambda *_: allowed,
                receipt=receipt,
            )
            service = ResearchService(
                test_api.NativeFixture(),
                store,
                report_authority=None if mode == "missing" else source,
            )
            service.report_owner_authorizer = lambda: {
                "id": "different" if mode == "owner" else "owner",
                "role": "admin",
                "enabled": True,
            }
            app = service.automations
            app.scheduler = False
            app.now = lambda: datetime(2026, 9, 11, tzinfo=UTC)
            app.target_resolver = lambda *_: {"version": 2, "sha256": "a" * 64}
            app._readiness_key = lambda _: ("ready", "verified", key)
            app.channel_store.get = lambda cid: other if cid == "other" else channel
            app.channel_store.configuration_for = configure
            app.dispatcher.transport.http_transport = httpx.MockTransport(
                lambda request: posts.append(request.url) or httpx.Response(204)
            )
            return service, app

        service, app = compose()
        app.store.data["sessions"][sid] = {"id": sid}
        output = app.store.directory(sid) / "outputs/research-report.json"
        output.parent.mkdir(parents=True)
        output.write_bytes(b"{}")
        catalog = service.report_workflows.catalog
        with catalog._exclusive():
            catalog.data["runs"]["report"] = {
                "id": "report",
                "session_id": sid,
                "owner_id": "owner",
                "trigger": "automation",
                "workflow_id": "company-research",
                "version": 2,
                "status": "completed",
                "finalization_status": "finalized",
                "finalization_binding": approval,
            }
            catalog._save()
        app.now = lambda: datetime(2026, 9, 11, tzinfo=UTC)
        plan = app.create(
            automation_body(target_kind="report_workflow"),
            readiness_wait_minutes=5,
            creation_key="host",
        )
        enabled = app.enable(plan["id"])
        app.store.data["automations"][plan["id"]]["delivery"]["channel_ids"] = (
            ["mail", "other"] if mode == "multi" else ["mail"]
        )
        app.now = lambda: datetime.fromisoformat(enabled["next_run_at"])
        app.executor = lambda *_: {
            "status": "completed",
            "report_run_id": "report",
            "session_id": sid,
        }
        await app.tick()
        await app.wait_for_idle()
        run = Store(tmp_path).data["automation_runs"][key]
        assert run["research_status"] == "completed"
        if mode in ("missing", "account", "owner", "unbound", "duplicate", "inventory"):
            assert (
                run["delivery_status"] == "pending"
                and not run["delivery_receipts"]
                and not posts
                and not calls
            )
            return
        original = run["delivery_receipts"]["mail"]
        if mode == "multi":
            assert len(posts) == 2 and len(calls) == 2
            assert calls == [
                (b, run["delivery_receipts"][b.channel_id]["attempt_id"]) for b in (binding, second)
            ]
            for _ in range(2):
                _, restored = compose()
                await restored.start()
                await restored.wait_for_idle()
                actual = Store(tmp_path).data["automation_runs"][key]
                assert (
                    actual["delivery_receipts"] == run["delivery_receipts"]
                    and actual["delivery_status"] == "pending"
                )
            assert len(posts) == 2 and calls == calls[:2] * 3
            return
        if mode == "alternate":
            assert app.correction_window.check(key, "mail")["action"] == "verify"
            assert len(calls) == len(posts) == 1
            return
        if mode == "revoked":
            assert not posts and original["failure_code"] == "correction_manual"
            return
        assert (
            len(posts) == 1
            and run["delivery_status"] == "pending"
            and original["status"] == "unknown"
        )
        assert calls == [(binding, original["attempt_id"])]
        if mode == "swapped":
            rows[0] = binding.model_copy(update={"target_id": "new"})
        for _ in range(2):
            _, restored = compose()
            await restored.start()
            await restored.wait_for_idle()
            actual = Store(tmp_path).data["automation_runs"][key]
            assert len(posts) == 1 and actual["delivery_receipts"]["mail"] == original
            assert actual["delivery_status"] == "pending"
        assert calls == [(binding, original["attempt_id"])] * (1 if mode == "swapped" else 3)
        result = restored.correction_window.check(key, "mail")
        if mode in ("accepted", "valid"):
            assert result["action"] == "recorded" and result["complete"] == (mode == "valid")
        else:
            assert result["action"] == "verify"


@pytest.mark.asyncio
async def test_report_authorization_after_connect(monkeypatch):
    from app.research_web.automation import transport

    seen = []

    class Connection(transport._PinnedHTTPSConnection):
        def connect(self):
            seen.append("connected")

        def request(self, *args, **kwargs):
            seen.append("request")

    monkeypatch.setattr(transport, "_PinnedHTTPSConnection", Connection)
    sender = transport.DeliveryTransport(
        SimpleNamespace(configuration=lambda _: {"endpoint": "https://test.example.org/post"}),
        resolver=lambda *_: ["93.184.216.34"],
    )
    loop = asyncio.get_running_loop()

    def reject():
        assert loop is asyncio.get_running_loop()
        seen.append("revoked")
        raise AutomationError("已撤销", "correction_manual", 409)

    with pytest.raises(AutomationError):
        await sender.deliver_guarded(
            {"kind": "wecom", "id": "mail"}, {"title": "report", "summary": "ok"}, reject
        )
    assert seen == ["connected", "revoked"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "mode",
    [
        "joint",
        "mixed",
        "changed",
        "absent",
        "mismatch",
        "once",
        "twice",
        "prior",
        "guarded",
        "retry_scope",
        "no_revision",
        "bad_history",
        "old_storage",
        "old_cross",
        "attempt_cross",
        "old_mixed",
        "old_missing",
        "old_changed",
        "cancelled",
    ],
)
async def test_delivery_history_compat_recovery(tmp_path, mode):
    from copy import deepcopy

    from app.research_web.automation.attempt_dispatcher import AttemptDispatcher
    from app.research_web.automation.models import AutomationCreate
    from app.research_web.automation.service import _canonical_sha

    a, b, c = ("delivery-a", "delivery-b", "delivery-c")
    sent = []

    async def transport(channel, event):
        sent.append(("attempts", channel["id"], event["event_id"]))

    async def deliver(run, channel, event):
        sent.append(("receipts", channel["id"], event["event_id"]))
        return {"status": "delivered", "attempts": 1, "failure_code": None}

    def channel(k):
        return {
            "id": k,
            "enabled": True,
            "configured": True,
            "revision": None if mode == "no_revision" else "v2" if mode == "changed" else "v1",
        }

    def open_service():
        return AutomationService(
            Store(tmp_path),
            scheduler=False,
            executor=lambda *_: pytest.fail("research rerun"),
            target_resolver=lambda *_: {"version": 2, "sha256": "a" * 64},
            channel_store=SimpleNamespace(get=channel),
            dispatcher=SimpleNamespace(deliver=deliver),
            attempts_dispatcher=(
                None if mode == "absent" else AttemptDispatcher(transport=transport)
            ),
        )

    def seed(s, channels):
        for family in ("receipts", "attempts"):
            plan = s.create(
                AutomationCreate.model_validate(
                    {
                        "name": family,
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
                        "delivery": {"channel_ids": channels, "include_attachments": False},
                    }
                )
            )
            row = s._new_run(
                plan["id"],
                trigger="schedule",
                scheduled_for=None,
                retry_of=None,
                status="completed",
            )
            row["delivery_status"] = "pending"
            ch_a, ch_b, ch_c = channels
            if family == "receipts":
                row["delivery_receipts"] = {
                    ch_a: {"status": "delivered", "attempts": 1, "attempt_id": "first"},
                    ch_b: {"status": "sending", "attempts": 1, "attempt_id": "second"},
                }
            else:
                row.pop("delivery_receipts")
                row["delivery_event_sha256"] = _canonical_sha(
                    {
                        "event_id": "automation-event-" + row["id"],
                        "status": "completed",
                        "session_url": None,
                        "summary": "",
                    }
                )
                row["delivery_targets"] = {
                    k: {
                        "revision": "v1",
                        "status": state,
                        "attempts": [{"id": k, "status": state}] if k != ch_c else [],
                    }
                    for k, state in zip(channels, ("accepted", "unknown", "pending"), strict=True)
                }
        s.store.save()

    s = open_service()
    if not s.store.data["automation_runs"]:
        seed(s, [a, b, c])
    rows = s.store.data["automation_runs"]
    old = next(r for r in rows.values() if "delivery_receipts" in r)
    new = next(r for r in rows.values() if "delivery_event_sha256" in r)
    targets = new["delivery_targets"]
    if mode == "mixed":
        new["delivery_receipts"] = {}
    if mode == "mismatch":
        new["summary"] = "changed"
    if mode == "guarded":
        new["definition_snapshot"]["readiness_wait_minutes"] = 10
    if mode == "retry_scope":
        new["delivery_retry_target"] = {"channel_id": a}
    if mode == "bad_history":
        targets[c]["attempts"] = deepcopy(targets[a]["attempts"])
    if mode == "prior":
        new.update(delivery_status="failed", delivery_failure_code="delivery_failed")
    if mode == "old_storage":
        old.update(delivery_status="failed", delivery_failure_code="storage_unavailable")
    if mode == "old_cross":
        old.update(delivery_status="unknown", delivery_failure_code="delivery_history_missing")
    if mode == "attempt_cross":
        new.update(delivery_status="failed", delivery_failure_code="delivery_unconfirmed")
    if mode == "old_mixed":
        old["delivery_targets"] = deepcopy(targets)
    if mode == "cancelled":
        new.update(delivery_status="failed", delivery_failure_code="service_stopped")
    if mode == "old_missing":
        old.pop("delivery_targets")
    if mode == "old_changed":
        old["delivery_targets"][c] = "0" * 64
    baseline = deepcopy(targets)
    original = deepcopy(old["delivery_receipts"][a])
    s.store.save()
    failures = []
    if mode in ("once", "twice"):
        save = s.store.save

        def fault():
            if targets[c]["status"] == "accepted" and len(failures) < (2 if mode == "twice" else 1):
                failures.append(1)
                raise StoreError("offline", "storage_unavailable", 503)
            save()

        s.store.save = fault
        if mode == "twice":
            with pytest.raises(StoreError):
                await s._resume_delivery(new["id"])
        else:
            await s._resume_delivery(new["id"])
        assert len(failures) == (2 if mode == "twice" else 1)
    for _ in range(2):
        s = open_service()
        await s.start()
        await s.wait_for_idle()
    s = open_service()
    old = s._run_row(old["id"])
    new = s._run_row(new["id"])
    assert old["research_status"] == new["research_status"] == "completed"
    assert old["delivery_receipts"][a] == original
    if mode == "old_mixed":
        assert not any(f == "receipts" for f, _, _ in sent)
        assert old["delivery_receipts"][b]["status"] == "sending"
        assert c not in old["delivery_receipts"]
        assert old["delivery_failure_code"] == "delivery_unconfirmed"
        return
    assert old["delivery_receipts"][b]["status"] == "unknown"
    if mode in ("old_missing", "old_changed"):
        assert not any(f == "receipts" for f, _, _ in sent)
        assert old["delivery_receipts"][c]["failure_code"] == "delivery_target_changed"
        assert old["delivery_receipts"][c]["manual_required"] is True
        return
    assert old["delivery_receipts"][c]["status"] == "delivered"
    assert old["delivery_targets"][c] == _canonical_sha(channel(c))
    assert [k for family, k, _ in sent if family == "receipts"] == [c]
    assert not s.record_delivery_receipt(old["id"], a, original["attempt_id"], "signed")
    with pytest.raises(AutomationError):
        await s.retry_delivery(old["id"], a, original["attempt_id"])
    with pytest.raises(AutomationError):
        await s.retry_delivery_target(new["id"], a)
    actual = [(k, e) for family, k, e in sent if family == "attempts"]
    targets = new["delivery_targets"]
    assert targets[a] == baseline[a] and targets[b] == baseline[b]
    if mode in ("joint", "once", "twice", "prior", "old_storage", "old_cross", "attempt_cross"):
        assert actual == [(c, "automation-event-" + new["id"])]
        assert targets[c]["status"] == ("unknown" if mode == "twice" else "accepted")
        assert "delivery_receipts" not in new
        assert new["delivery_status"] == "unknown"
    else:
        assert not actual
        assert not targets[c]["attempts"] or mode == "bad_history"
    if mode == "joint":
        attempt = targets[b]["attempts"][-1]["id"]
        assert not s.record_delivery_receipt(new["id"], b, "stale", "not_delivered")
        assert s.record_delivery_receipt(new["id"], b, attempt, "not_delivered")
        summary = new["summary"]
        new["summary"] = "changed"
        with pytest.raises(AutomationError):
            await s.retry_delivery(new["id"], b, attempt)
        assert targets[b]["status"] == "not_delivered"
        new["summary"] = summary
        await s.retry_delivery(new["id"], b, attempt)
        with pytest.raises(AutomationError):
            await s.retry_delivery(new["id"], b, attempt)
        assert [k for family, k, _ in sent if family == "attempts"] == [c, b]
        assert open_service()._run_row(new["id"])["delivery_status"] == "accepted"
