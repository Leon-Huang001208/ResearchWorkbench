"""Real Store, isolated Host decisions and offline transports only."""

import asyncio
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_automation_schedule import _offline_delivery
from test_automation_service import automation_body

from app.research_web.automation.delivery import BeforeSendError, DeliveryDispatcher
from app.research_web.automation.handoff import Confirmation, Grant, mark_handoff
from app.research_web.automation.models import AutomationError
from app.research_web.automation.service import AutomationService
from app.research_web.store import Store

pytestmark = pytest.mark.asyncio


class Host:
    identity = "team"
    actor = "new"
    approval = "review"
    denied = None
    change = None
    verdict = "not_delivered"

    def __init__(self, root):
        self.root = root
        self.sent = []
        self.executed = []
        self.queries = []

    def grant(self, step):
        self.step = step
        return Grant(
            step, self.actor, self.identity, step.action != self.denied, True, self.approval
        )

    def lookup(self, run, channel, attempt):
        self.queries.append((run, channel, attempt))
        if self.verdict == "timeout":
            raise TimeoutError
        if self.verdict == "bare":
            return "accepted"
        if self.verdict == "wrong":
            return Confirmation(replace(self.step, attempt_id="other"), "accepted")
        return Confirmation(self.step, self.verdict)

    async def deliver_guarded(self, channel, event, check):
        await asyncio.sleep(0)
        if self.change:
            self.change()
        check()
        self.sent.append(channel["id"])

    def execute(self, plan, row):
        self.executed.append(row["id"])
        return {"status": "completed"}

    def open(self):
        return AutomationService(
            Store(self.root),
            scheduler=False,
            executor=self.execute,
            channel_store=SimpleNamespace(
                get=lambda cid: {"id": cid, "enabled": True, "configured": True}
            ),
            dispatcher=DeliveryDispatcher(transport=self),
            target_resolver=lambda *_: {"version": 2, "sha256": "a" * 64},
            handoff_authority=self.grant,
            delivery_lookup=self.lookup,
        )

    def setup(self, channels=(), status="queued"):
        app = self.open()
        plan = app.create(
            automation_body(delivery={"channel_ids": list(channels), "include_attachments": False})
        )
        row = app._new_run(
            plan["id"], trigger="schedule", scheduled_for=None, retry_of=None, status=status
        )
        mark_handoff(app, plan["id"])
        return app, row

    async def restart(self, run):
        app = self.open()
        await asyncio.gather(app.start(), app.start())
        await app.wait_for_idle()
        return app, app._run_row(run)


@pytest.mark.parametrize(
    "mode,reason",
    [
        ("personal", "personal_dependency"),
        ("unknown", "identity_unknown"),
        ("missing", "identity_unknown"),
        ("denied", "permission_required"),
        ("version", "definition_changed"),
    ],
)
async def test_pause(tmp_path, mode, reason):
    host = Host(tmp_path)
    app, row = host.setup()
    if mode == "missing":
        app.handoff_authority = None
    elif mode == "denied":
        host.denied = "research"
    elif mode == "version":
        app._row(row["automation_id"])["definition_version"] += 1
    else:
        host.identity = mode
    await app.start()
    await app.wait_for_idle()
    assert row["handoff_steps"]["research"]["paused"] == reason and not host.executed
    assert row["definition_version"] == 1 and row["research_status"] == "queued"
    if mode == "version":
        return
    host.identity = "team"
    host.denied = None
    for _ in range(2):
        await host.restart(row["id"])
    assert host.executed == [row["id"]]


@pytest.mark.parametrize("mode", ["approval", "actor", "revoke", "transport"])
async def test_send_review(tmp_path, mode):
    host = Host(tmp_path)
    app, row = host.setup(["a"])
    if mode == "approval":
        host.approval = None
    elif mode == "actor":
        host.change = lambda: setattr(host, "actor", "third")
    elif mode == "transport":
        app.dispatcher.transport = None
    else:
        host.change = lambda: setattr(host, "denied", "send")
    await app.start()
    await app.wait_for_idle()
    assert row["delivery_receipts"]["a"]["status"] == "paused" and not host.sent
    host.change = None
    host.approval = "fresh"
    host.denied = None
    for _ in range(2):
        app, row = await host.restart(row["id"])
    assert host.sent == ["a"] and host.executed == [row["id"]]
    assert row["delivery_receipts"]["a"]["approval"] == "fresh"
    with pytest.raises(AutomationError):
        await app.retry(row["id"])


@pytest.mark.parametrize(
    "verdict", ["wrong", "timeout", "bare", "denied", "missing", "unknown", "accepted"]
)
async def test_reconcile(tmp_path, verdict):
    host = Host(tmp_path)
    app, row = host.setup(["a", "b", "c"], "completed")
    row.update(
        delivery_status="failed",
        delivery_receipts={
            cid: {
                "status": status,
                "attempts": 1,
                "actor": "old",
                "approval": "prior",
                "attempt_id": cid,
            }
            for cid, status in zip("abc", ("delivered", "not_delivered", "unknown"), strict=True)
        },
    )
    if verdict == "missing":
        row["delivery_receipts"]["c"].pop("attempt_id")
    if verdict == "denied":
        host.denied = "lookup"
    host.verdict = verdict
    app.store.save()
    app, row = await host.restart(row["id"])
    assert not host.sent and not host.executed
    if verdict in ("missing", "denied"):
        assert not host.queries
    assert row["delivery_receipts"]["c"]["status"] == (
        "delivered" if verdict == "accepted" else "unknown"
    )
    for cid in "ac":
        with pytest.raises(AutomationError):
            await app.retry_delivery_target(row["id"], cid)
    host.denied = None
    host.verdict = "not_delivered"
    results = await asyncio.gather(
        *(app.retry_delivery_target(row["id"], "b") for _ in range(2)), return_exceptions=True
    )
    assert sum(isinstance(x, AutomationError) for x in results) == 1
    assert host.sent == ["b"]
    assert row["delivery_receipts"]["b"]["previous_attempts"][0]["actor"] == "old"
    assert row["delivery_receipts"]["b"]["actor"] == "new"


async def test_resume_reference(tmp_path):
    host = Host(tmp_path)
    app, row = host.setup(status="running")
    row["session_id"] = "existing"
    app.store.save()
    host.denied = "resume"
    app, row = await host.restart(row["id"])
    assert row["handoff_steps"]["resume"]["paused"] == "permission_required"
    host.denied = None

    async def detail(key):
        assert key == "existing"
        return {"status": "completed", "messages": []}

    app.research = SimpleNamespace(detail=detail)
    await app.start()
    await app.wait_for_idle()
    assert row["research_status"] == "completed" and not host.executed


async def test_late_receipt(tmp_path):
    host = Host(tmp_path)
    app, row = host.setup(["a"], "completed")
    row.update(
        delivery_status="pending",
        delivery_retry_target={"channel_id": "a", "attempt_id": "first"},
        delivery_receipts={"a": {"status": "not_delivered", "attempts": 1, "attempt_id": "first"}},
    )
    app.store.save()
    app, row = await host.restart(row["id"])
    assert not host.sent
    host.verdict = "accepted"
    await app.retry_delivery_target(row["id"], "a")
    assert row["delivery_status"] == "delivered" and not host.sent


async def test_connect_transfer(tmp_path):
    host = Host(tmp_path)
    app = host.open()
    plan = app.create(
        automation_body(delivery={"channel_ids": ["a"], "include_attachments": False})
    )
    host.change = lambda: mark_handoff(app, plan["id"])
    row = await app.run(plan["id"])
    await app.wait_for_idle()
    assert not host.sent and app._run_row(row["id"])["delivery_receipts"]["a"]["status"] == "paused"
    host.change = None
    await host.restart(row["id"])
    assert host.sent == ["a"]


async def test_native_pause(tmp_path):
    host = Host(tmp_path)
    app, row = host.setup()
    calls = []

    class Research:
        async def create(self, *args):
            calls.append("create")
            host.denied = "submit"
            return {"id": "frozen"}

        async def send(self, sid, *args, **kwargs):
            calls.append(sid)
            return {"accepted": True}

        async def detail(self, sid):
            return {"status": "completed", "messages": []}

    for _ in range(3):
        app = host.open()
        app.executor = app._execute_native
        app.research = Research()
        await app.start()
        await app.wait_for_idle()
        row = app._run_row(row["id"])
        if host.denied:
            assert row["research_status"] == "queued" and calls == ["create"]
            host.denied = None
    assert calls == ["create", "frozen"] and row["research_status"] == "completed"


@pytest.mark.parametrize("pending", [False, True])
async def test_start_skips_deleted_plan_history(tmp_path, pending, monkeypatch):
    host = Host(tmp_path)
    app = host.open()
    plan = app.create(
        automation_body(delivery={"channel_ids": ["a"], "include_attachments": False})
    )
    if pending:
        # Stop after the real completed + pending checkpoint, before dispatch.
        async def defer_delivery(*args):
            return None

        monkeypatch.setattr(app, "_deliver", defer_delivery)
    run = await app.run(plan["id"])
    await app.wait_for_idle()
    original = app._run_row(run["id"])
    assert original["research_status"] == "completed"
    assert original["delivery_status"] == ("pending" if pending else "delivered")
    assert app.delete(plan["id"])["deleted"]
    _, other = host.setup()
    for _ in range(2):
        restored, current = await host.restart(other["id"])
        assert current["research_status"] == "completed"
        assert restored._run_row(run["id"]) == original
        assert plan["id"] not in restored.store.data["automations"]
    assert host.executed == [run["id"], other["id"]]
    assert host.sent == ([] if pending else ["a"])
    assert not host.queries


@pytest.mark.parametrize("change", ["transfer", "approval"])
@pytest.mark.parametrize("verdict", ["accepted", "not_delivered", "timeout"])
async def test_interrupted_retry_only_rechecks_original(tmp_path, change, verdict):
    host = Host(tmp_path)

    async def initial_send(*_):
        host.sent.append("initial")
        raise TimeoutError

    app, uid, clock = _offline_delivery(tmp_path, initial_send, asyncio.sleep, ["a"])
    app.delivery_lookup = lambda *_: "not_delivered"
    await app.tick()
    await app.wait_for_idle()
    row = next(iter(app.store.data["automation_runs"].values()))
    original = row["delivery_receipts"]["a"]["attempt_id"]
    app.dispatcher = DeliveryDispatcher(transport=host)
    app.handoff_authority = host.grant
    if change == "transfer":
        host.change = lambda: mark_handoff(app, uid)
    else:
        mark_handoff(app, uid)
        app.delivery_lookup = host.lookup
        host.change = lambda: setattr(host, "approval", "replacement")
    await app.retry_delivery_target(row["id"], "a")
    assert host.sent == ["initial"]
    blocked = row["delivery_receipts"]["a"]
    assert blocked["retry_requires_action"] and blocked["attempt_id"] == original
    assert blocked["blocked_retries"][0]["unsent"] is True
    assert blocked["blocked_retries"][0]["attempt_id"] != original
    host.change = None
    host.actor = "successor"
    host.queries.clear()
    host.verdict = verdict
    for _ in range(2):
        restored = host.open()
        restored.now = lambda: clock.now
        restored._readiness_key = app._readiness_key
        await restored.start()
        await restored.wait_for_idle()
        row = restored._run_row(row["id"])
        assert host.sent == ["initial"]
        assert host.queries and {q[2] for q in host.queries} == {original}
    receipt = row["delivery_receipts"]["a"]
    assert receipt["attempt_id"] == original
    if verdict == "not_delivered":
        host.approval = None
        await restored.retry_delivery_target(row["id"], "a")
        assert host.sent == ["initial"]
        host.approval = "approved-again"
        await restored.retry_delivery_target(row["id"], "a")
        assert host.sent == ["initial", "a"]
        assert receipt["actor"] == "successor"
    else:
        assert receipt["status"] == ("delivered" if verdict == "accepted" else "unknown")
        with pytest.raises(AutomationError):
            await restored.retry_delivery_target(row["id"], "a")


async def test_legacy_paused_retry_reconciles_before_action(tmp_path):
    host = Host(tmp_path)
    app, row = host.setup(["a"], "completed")
    row["delivery_status"] = "pending"
    row["delivery_receipts"]["a"] = {
        "status": "paused",
        "unsent": True,
        "attempts": 2,
        "attempt_id": "blocked",
        "previous_attempts": [
            {"status": "not_delivered", "attempt_id": "actual", "actor": "original"}
        ],
    }
    app.store.save()
    host.verdict = "accepted"
    for _ in range(2):
        _, row = await host.restart(row["id"])
        assert row["delivery_status"] == "delivered"
    assert host.queries == [(row["id"], "a", "actual")]
    assert not host.sent and not host.executed
    assert row["delivery_receipts"]["a"]["actor"] == "original"


@pytest.mark.parametrize("change", ["transfer", "actor", "approval", "revoke", "late", "stable"])
@pytest.mark.parametrize("crash", [False, True])
async def test_retry_backoff_keeps_first_authority(tmp_path, change, crash):
    class Crash(BaseException):
        pass

    class RetryHost(Host):
        connections = 0

        async def deliver_guarded(self, channel, event, check):
            self.connections += 1
            if self.connections == 1:
                raise BeforeSendError
            await super().deliver_guarded(channel, event, check)

    host = RetryHost(tmp_path)

    async def initial(*_):
        raise TimeoutError

    app, uid, clock = _offline_delivery(tmp_path, initial, asyncio.sleep, ["a"])
    app.delivery_lookup = lambda *_: "not_delivered"
    await app.tick()
    await app.wait_for_idle()
    row = app.list_runs()["items"][0]
    original = row["delivery_receipts"]["a"]["attempt_id"]
    app.handoff_authority = host.grant
    if change != "transfer":
        mark_handoff(app, uid)
        app.delivery_lookup = host.lookup

    async def pause(_):
        if change == "transfer":
            mark_handoff(app, uid)
            app.delivery_lookup = host.lookup
        if change in ("transfer", "actor"):
            host.actor = "successor"
        elif change == "approval":
            host.approval = "replacement"
        elif change == "revoke":
            host.denied = "send"
        host.queries.clear()
        if change not in ("stable", "revoke"):
            host.verdict = "accepted"
        if crash:
            raise Crash

    app.dispatcher = DeliveryDispatcher(transport=host, sleep=pause)
    if crash:
        with pytest.raises(Crash):
            await app.retry_delivery_target(row["id"], "a")
    else:
        await app.retry_delivery_target(row["id"], "a")
    successful = change == "stable" and not crash
    assert host.sent == (["a"] if successful else [])
    disk = Store(tmp_path).data["automation_runs"][row["id"]]["delivery_receipts"]["a"]
    if not successful:
        assert disk["status"] != "sending" and disk["attempt_id"] == original
    host.denied = None
    for _ in range(2):
        restored = host.open()
        restored.now = lambda: clock.now
        restored._readiness_key = app._readiness_key
        await restored.start()
        await restored.wait_for_idle()
        receipt = restored._run_row(row["id"])["delivery_receipts"]["a"]
        assert host.sent == (["a"] if successful else [])
        if not successful:
            assert {q[2] for q in host.queries} == {original}
            assert receipt["status"] == (
                "delivered" if host.verdict == "accepted" else "not_delivered"
            )
    if not successful and host.verdict == "not_delivered":
        await restored.retry_delivery_target(row["id"], "a")
        assert host.sent == ["a"]


@pytest.mark.parametrize("change", ["direct", "restart", "approval", "lookup", "send"])
async def test_retry_lookup_transfer(tmp_path, change):
    host = Host(tmp_path)

    async def initial(*_):
        raise TimeoutError

    app, uid, clock = _offline_delivery(tmp_path, initial, asyncio.sleep, ["a"])
    app.delivery_lookup = lambda *_: "not_delivered"
    await app.tick()
    await app.wait_for_idle()
    row = next(iter(app.store.data["automation_runs"].values()))
    original = row["delivery_receipts"]["a"]["attempt_id"]
    if change == "restart":
        row.update(
            delivery_status="pending",
            delivery_retry_target={"channel_id": "a", "attempt_id": original},
        )
        app.store.save()
        app = host.open()
        app.now = lambda: clock.now
        app._readiness_key = lambda _: clock.decision
    if change in ("approval", "lookup", "send"):
        mark_handoff(app, uid)

    def switch(*args):
        if change in ("direct", "restart"):
            mark_handoff(app, uid)
            host.actor = "successor"
            return "not_delivered"
        evidence = host.lookup(*args)
        if change in ("approval", "send"):
            host.approval = "new"
        else:
            host.denied = "lookup"
        return evidence

    def authorize(step):
        grant = host.grant(step)
        if change == "send" and step.action == "lookup":
            return replace(grant, approval=None)
        return grant

    app.delivery_lookup = switch
    app.handoff_authority = authorize
    app.dispatcher = DeliveryDispatcher(transport=host)
    if change == "restart":
        await app.start()
        await app.wait_for_idle()
    else:
        await app.retry_delivery_target(row["id"], "a")
    assert not host.sent
    receipt = app._run_row(row["id"])["delivery_receipts"]["a"]
    assert receipt["attempt_id"] == original
    assert receipt["status"] == ("not_delivered" if change == "send" else "unknown")
    host.denied = None
    for _ in range(2):
        restored = host.open()
        restored.now = lambda: clock.now
        restored._readiness_key = app._readiness_key
        await restored.start()
        await restored.wait_for_idle()
        assert not host.sent and {q[2] for q in host.queries} == {original}
    await restored.retry_delivery_target(row["id"], "a")
    assert host.sent == ["a"]


@pytest.mark.parametrize("change", ["approval", "denied"])
async def test_initial_backoff_resume(tmp_path, change):
    host = Host(tmp_path)
    app, row = host.setup(["a"])
    snapshots = []

    async def fail(*_):
        raise BeforeSendError

    async def pause(_):
        snapshots.append(
            Store(tmp_path).data["automation_runs"][row["id"]]["delivery_receipts"]["a"]
        )
        if change == "approval":
            host.approval = None
        else:
            host.actor = "next"
            host.denied = "send"

    host.deliver_guarded = fail
    app.dispatcher.sleep = pause
    await app.start()
    await app.wait_for_idle()
    assert len(snapshots) == 1 and not host.sent
    for receipt in (snapshots[0], row["delivery_receipts"]["a"]):
        assert receipt["status"] == "paused" and receipt["unsent"] is True
        assert receipt["retry_requires_action"] is False
    del host.deliver_guarded
    host.approval = "fresh"
    host.denied = None
    for _ in range(2):
        app, row = await host.restart(row["id"])
    assert host.sent == ["a"] and not host.queries and host.executed == [row["id"]]
    assert row["delivery_receipts"]["a"]["approval"] == "fresh"


@pytest.mark.parametrize("verdict", ["accepted", "not_delivered"])
async def test_exhausted_retry_original(tmp_path, verdict):
    host = Host(tmp_path)
    app, row = host.setup(["a", "b"])
    row.update(
        research_status="completed",
        delivery_status="failed",
        delivery_receipts={
            "a": {"status": "not_delivered", "attempts": 1, "attempt_id": "original"},
            "b": {"status": "delivered", "attempts": 1, "attempt_id": "done"},
        },
    )
    attempts = []

    async def fail(*_):
        attempts.append(row["delivery_receipts"]["a"]["attempt_id"])
        raise BeforeSendError

    host.deliver_guarded = fail
    app.dispatcher.sleep = lambda _: asyncio.sleep(0)
    await app.retry_delivery_target(row["id"], "a")
    assert len(set(attempts)) == 4
    receipt = Store(tmp_path).data["automation_runs"][row["id"]]["delivery_receipts"]["a"]
    assert receipt["attempt_id"] == "original" and receipt["status"] == "not_delivered"
    assert receipt["retry_requires_action"] and receipt["attempts"] == 5
    assert [item["attempt_id"] for item in receipt["blocked_retries"]] == attempts
    del host.deliver_guarded
    host.verdict = verdict
    host.queries.clear()
    for _ in range(2):
        app, row = await host.restart(row["id"])
    assert {q[2] for q in host.queries} == {"original"} and not host.sent
    if verdict == "not_delivered":
        await app.retry_delivery_target(row["id"], "a")
        assert host.sent == ["a"]
    assert row["delivery_status"] == "delivered" and not host.executed


async def test_initial_backoff_crash(tmp_path):
    class Crash(BaseException):
        pass

    async def fail(*_):
        raise BeforeSendError

    async def crash(_):
        raise Crash

    app, _, clock = _offline_delivery(tmp_path, fail, crash, ["a"])
    await app.tick()
    with pytest.raises(Crash):
        await app.wait_for_idle()
    host = Host(tmp_path)
    for _ in range(2):
        restored = host.open()
        restored.now = lambda: clock.now
        restored._readiness_key = app._readiness_key
        await restored.start()
        await restored.wait_for_idle()
    assert host.sent == ["a"] and not host.queries and not host.executed


@pytest.mark.parametrize("mode", ["single", "transfer", "mixed", "unknown", "retry"])
async def test_close_delivery_backoff(tmp_path, mode):
    host = Host(tmp_path)
    entered = asyncio.Event()
    channels = ["done", "uncertain", "a", "later"] if mode == "mixed" else ["a"]

    async def pause(_):
        entered.set()
        await asyncio.Event().wait()

    async def send(channel, _):
        cid = channel["id"]
        if cid == "done":
            host.sent.append(cid)
            return
        if cid == "uncertain" or mode == "retry":
            raise TimeoutError
        if mode == "unknown":
            await pause(0)
        raise BeforeSendError

    app, uid, clock = _offline_delivery(tmp_path, send, pause, channels)
    if mode == "retry":
        app.delivery_lookup = lambda *_: "not_delivered"
    await app.tick()
    if mode == "retry":
        await app.wait_for_idle()
        rid = app.list_runs()["items"][0]["id"]

        async def fail(*_):
            raise BeforeSendError

        app.dispatcher.transport = fail
        job = asyncio.create_task(app.retry_delivery_target(rid, "a"))
    await asyncio.wait_for(entered.wait(), 5)
    if mode == "transfer":
        mark_handoff(app, uid)
        host.actor = "successor"
        host.approval = None
    await app.close()
    if mode == "retry":
        assert job.cancelled()
    row = next(iter(Store(tmp_path).data["automation_runs"].values()))
    receipt = row["delivery_receipts"]["a"]
    if mode == "unknown":
        assert receipt["status"] == "sending"
    elif mode == "retry":
        assert receipt["status"] == "not_delivered" and receipt["retry_requires_action"]
    else:
        assert receipt["status"] == "paused" and receipt["unsent"] is True
        assert row["delivery_status"] == "pending"
    for i in range(2):
        restored = host.open()
        restored.now = lambda: clock.now
        restored._readiness_key = app._readiness_key
        await restored.start()
        await restored.wait_for_idle()
        if mode == "transfer" and i == 0:
            assert not host.sent
            host.approval = "fresh"
    expected = {"mixed": ["done", "a", "later"], "unknown": [], "retry": []}
    assert host.sent == expected.get(mode, ["a"]) and not host.executed
    receipts = restored._run_row(row["id"])["delivery_receipts"]
    if mode == "transfer":
        assert receipts["a"]["actor"] == "successor" and receipts["a"]["approval"] == "fresh"
    if mode == "mixed":
        assert receipts["uncertain"]["status"] == "unknown"


async def test_default_production_handoff_authority_wiring(tmp_path):
    """ResearchService wires real TeamHandoff + handoff_authority on startup (R33.1/R33.2/R33.3)."""
    import time

    from app.research_web.automation.handoff import Step
    from app.research_web.multiuser.team_handoff import TeamHandoff
    from app.research_web.service import ResearchService

    service = ResearchService(
        SimpleNamespace(supports_embedded_execution=False),
        Store(tmp_path / "prod-handoff"),
        owned=False,
        local_sync=SimpleNamespace(),
    )
    assert isinstance(service.team_handoff, TeamHandoff)
    assert service.automations.handoff_authority is service.handoff_authority
    assert service.report_workflows.handoff_authority is service.handoff_authority

    cap_sel = service.capabilities.selection("company-research", 1)
    plan = service.automations.create(
        automation_body(
            target_version=1,
            target_sha256=cap_sel["sha256"],
            delivery={"channel_ids": [], "include_attachments": False},
        )
    )
    item_key = {
        "team_id": "team-alpha",
        "project_id": "proj-weekly",
        "kind": "report_workflow",
        "object_id": "wf-weekly",
        "version": "1",
    }
    service.production_handoff.register_project(
        team_id="team-alpha",
        project_id="proj-weekly",
        items=[
            {
                **item_key,
                "visibility": "team",
                "author_id": "alice",
                "owner_id": "alice",
                "plan_ids": [plan["id"]],
            },
            # Private note must never enter team inventory.
            {
                **item_key,
                "object_id": "private-note",
                "visibility": "personal",
                "author_id": "alice",
                "owner_id": "alice",
                "plan_ids": [],
            },
        ],
    )
    service.production_handoff.grant_permission("lead", ["view", "offer", "approve"], **item_key)
    service.production_handoff.grant_permission("bob", ["view", "accept", "execute"], **item_key)

    service.production_handoff.set_actor("lead")
    inventory = await service.team_handoff.inventory(
        actor_id="lead", team_id="team-alpha", project_id="proj-weekly"
    )
    assert [row["object_id"] for row in inventory] == ["wf-weekly"]
    offered = await service.team_handoff.decide(
        actor_id="lead", decision="offer", revision=0, candidate_id="bob", **item_key
    )
    assert offered["state"] == "offered"
    assert service.store.data["automations"][plan["id"]].get("team_handoff") is True

    service.production_handoff.set_actor("bob")
    accepted = await service.team_handoff.decide(
        actor_id="bob", decision="accept", revision=1, **item_key
    )
    assert accepted["state"] == "accepted" and accepted["assignee_id"] == "bob"

    service.production_handoff.bind_plan_handoff(
        plan["id"],
        execution_scope="team",
        independent=True,
        approver_id="lead",
        approval_id="appr-team-1",
        revision=accepted["revision"],
        expires_at=time.time() + 3600,
        **item_key,
    )

    step_send = Step(plan["id"], 1, "run-1", "send", "ch-1", "rev-1", None)
    grant = service.automations.handoff_authority(step_send)
    assert grant is not None and grant.authorized is True and grant.approval == "appr-team-1"

    # Revoking the approver must immediately drop send approval continuity.
    service.production_handoff.revoke_actor("lead")
    revoked_grant = service.automations.handoff_authority(step_send)
    assert revoked_grant is not None and revoked_grant.approval is None

    # Personal execution scope must never grant continuous team execution.
    service.production_handoff.bind_plan_handoff(
        plan["id"],
        execution_scope="personal",
        independent=False,
        approver_id="lead",
        approval_id="appr-personal",
        revision=accepted["revision"],
        **item_key,
    )
    personal_grant = service.automations.handoff_authority(step_send)
    assert personal_grant is not None and personal_grant.identity == "personal"
    assert personal_grant.approval is None
