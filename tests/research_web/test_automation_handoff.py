"""Real Store, isolated Host decisions and offline transports only."""

import asyncio
from dataclasses import replace
from types import SimpleNamespace

import pytest
from test_automation_service import automation_body

from app.research_web.automation.delivery import DeliveryDispatcher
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
