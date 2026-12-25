"""Real receipts through Automation admission and the last pre-business callback."""

from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest
from test_automation_schedule import _gated_service

from app.research_web.automation.delivery import DeliveryDispatcher
from app.research_web.automation.models import AutomationError
from app.research_web.datahub import corroboration, readiness_receipts
from app.research_web.datahub.corroboration import Origin
from app.research_web.datahub.daily_host import DailyHost, daily_provider
from app.research_web.datahub.readiness_receipts import bind_readiness
from app.research_web.market_store import (
    Batch,
    DatasetIdentity,
    Fact,
    InMemoryMarketStore,
    MarketStoreCancelled,
    MarketStoreError,
    MarketStoreService,
    OperationOutcome,
    RawOriginal,
    StoreScope,
)


@pytest.fixture
def pair(tmp_path, monkeypatch):
    app, uid, clock = _gated_service(tmp_path)
    period = clock.now.date()

    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock.now.astimezone(tz)

    for module in (corroboration, readiness_receipts):
        monkeypatch.setattr(module, "datetime", Clock)
    store = InMemoryMarketStore(emit_events=False)
    denied, origins, sent = set(), {}, []
    dataset = DatasetIdentity(
        "market_bars", "000001.SZ", "CN", "daily", "CNY", "none", "raw", "b" * 64, ("close",)
    )

    def bind(source):
        return bind_readiness(
            actor="alice",
            scope=StoreScope("alice", "personal", source, "a" * 64),
            dataset=dataset,
            service=MarketStoreService(store, lambda a, s, op: ("store", s.source) not in denied),
            authorize=lambda a, s, d: ("policy", source) not in denied,
            receipts=lambda *_: (),
        )

    left, right = bind("wind"), bind("baostock")

    def seed(binding, revision, value="2"):
        clock.now += timedelta(seconds=1)
        raw = RawOriginal(f"{binding.scope.source}-{revision}-{value}".encode())
        origins[binding.scope] = Origin(binding.scope.source, "same-period", clock.now, raw)
        fact = Fact("close", period, "daily", value, clock.now, clock.now, revision, raw.sha256)
        store.commit_batch(binding.scope, dataset, Batch((fact,), (raw,)))

    for binding in (left, right):
        seed(binding, "v1")
    clock.epoch = 0
    host = DailyHost(
        left,
        right,
        resolve_origin=lambda a, s, d, p, v: origins[s],
        authorize_evidence=lambda e: e.role not in denied,
        generation=lambda: clock.epoch,
    )

    def issue():
        clock.now += timedelta(seconds=1)
        return host.issue(period)

    def resolve(plan, version, due):
        return (host, period) if (plan, version, due) == (uid, 1, scheduled) else None

    scheduled = datetime.fromisoformat(app.get(uid)["next_run_at"])
    app.readiness_provider = daily_provider(resolve)
    clock.change = lambda: None
    clock.attempts = 0

    class Offline:
        async def deliver_guarded(self, channel, event, before_business):
            clock.attempts += 1
            clock.change()
            before_business()
            sent.append(event["event_id"])

    def execute(plan, run):
        clock.executions.append(run["id"])
        return {"status": "completed"}

    app.executor = execute
    app.dispatcher = DeliveryDispatcher(transport=Offline())
    app.channel_store = SimpleNamespace(
        get=lambda cid: {"id": cid, "enabled": True, "configured": True}
    )
    app.store.data["automations"][uid]["delivery"]["channel_ids"] = ["offline"]
    return SimpleNamespace(
        app=app,
        uid=uid,
        clock=clock,
        period=period,
        host=host,
        seed=seed,
        left=left,
        right=right,
        issue=issue,
        denied=denied,
        sent=sent,
    )


@pytest.mark.asyncio
async def test_correction_and_resign_reuse_primary_run(pair):
    p = pair
    await p.app.tick()
    assert not p.app.list_runs()["items"]
    first = p.issue()
    await p.app.tick()
    await p.app.wait_for_idle()
    assert len(p.sent) == 1
    p.seed(p.right, "v2", "3")
    assert p.issue().conflicts == ("close",)
    with pytest.raises(AutomationError):
        await p.app.run(p.uid)
    p.seed(p.right, "v3")
    with pytest.raises(AutomationError):
        await p.app.run(p.uid)
    corrected = p.issue()
    assert (
        corrected.reference_version != first.reference_version
        and corrected.version == first.version
    )
    row = await p.app.run(p.uid)
    await p.app.wait_for_idle()
    assert p.clock.executions == [row["id"]] and len(p.sent) == 1
    p.seed(p.left, "v2")
    p.issue()
    other = await p.app.run(p.uid)
    await p.app.wait_for_idle()
    assert row["id"] != other["id"]
    assert p.clock.executions == [row["id"], other["id"]] and len(p.sent) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change", ["left", "right", "left_signed", "right_signed", "revoke", "resign"]
)
async def test_last_business_check(pair, change):
    p = pair
    p.issue()

    def mutate():
        if change == "revoke":
            p.denied.add(("store", "baostock"))
        elif change == "resign":
            p.issue()
        else:
            p.seed(p.left if change.startswith("left") else p.right, "v2")
            if change.endswith("signed"):
                assert not p.issue().conflicts

    p.clock.change = mutate
    await p.app.tick()
    await p.app.wait_for_idle()
    (row,) = p.app.list_runs()["items"]
    assert p.clock.attempts == 1 and p.clock.executions == [row["id"]]
    assert row["research_status"] == "completed"
    assert len(p.sent) == int(change == "resign")
    assert row["delivery_status"] == ("delivered" if change == "resign" else "failed")


@pytest.mark.asyncio
async def test_revocations_and_epoch(pair):
    p = pair
    p.issue()
    reader = p.host.reader()
    for denial in (
        "capture",
        "validation",
        ("policy", "wind"),
        ("policy", "baostock"),
        ("store", "wind"),
        ("store", "baostock"),
    ):
        p.denied.add(denial)
        with pytest.raises(AutomationError):
            await p.app.run(p.uid)
        p.denied.clear()
    assert not p.clock.executions and not p.sent
    p.clock.epoch += 1
    assert reader.query(target_period=p.period, as_of=p.clock.now).status == "blocked"
    assert p.host.reader().query(target_period=p.period, as_of=p.clock.now).status == "ready"
    await p.app.run(p.uid)
    p.denied.add("validation")
    await p.app.wait_for_idle()
    assert not p.clock.executions and not p.sent


def test_issuer_denials_and_cancel(pair, monkeypatch):
    p = pair
    p.denied.add(("store", "baostock"))
    with pytest.raises(MarketStoreError):
        p.issue()
    p.denied.clear()
    assert p.host.reader().query(target_period=p.period, as_of=p.clock.now).status == "blocked"

    def cancel(*args):
        raise MarketStoreCancelled(OperationOutcome(False, True))

    monkeypatch.setattr(p.host, "_resolve_origin", cancel)
    with pytest.raises(MarketStoreCancelled):
        p.issue()


@pytest.mark.asyncio
async def test_persisted_reference(pair):
    from app.research_web.datahub.readiness_receipts import BoundReadiness
    from app.research_web.store import Store

    p = pair
    receipt = p.issue()
    admitted = await p.app.run(p.uid)
    await p.app.wait_for_idle()
    row = Store(p.app.store.root).data["automation_runs"][admitted["id"]]
    assert row["reference_revision"] == p.host.reader().reference_revision(receipt.validation_ref)
    plan = p.app.get(p.uid)
    p.issue()
    p.app._recheck_run(plan, row)
    provider = p.app.readiness_provider
    guarded = p.host.reader()
    single = BoundReadiness(**{k: getattr(guarded, k) for k in BoundReadiness.__dataclass_fields__})
    p.app.readiness_provider = lambda *_: (single, p.period)
    with pytest.raises(AutomationError) as error:
        p.app._recheck_run(plan, row)
    assert error.value.code == "readiness_revision_changed"
    p.app.readiness_provider = provider
    p.seed(p.right, "v2")
    p.issue()
    with pytest.raises(AutomationError) as error:
        p.app._recheck_run(plan, row)
    assert error.value.code == "readiness_revision_changed"


def test_service_host_binding(pair, tmp_path):
    from app.research_web.service import ResearchService
    from app.research_web.store import Store

    p = pair
    p.issue()
    due = datetime.fromisoformat(p.app.get(p.uid)["next_run_at"])

    def resolve(uid, version, scheduled):
        return (p.host, p.period) if (uid, version, scheduled) == (p.uid, 1, due) else None

    service = ResearchService(
        SimpleNamespace(supports_embedded_execution=False),
        Store(tmp_path / "host"),
        owned=False,
        local_sync=SimpleNamespace(),
        daily_readiness_resolver=resolve,
    )
    provider = service.automations.readiness_provider
    assert provider(p.uid, 2, due) is None
    reader, period = provider(p.uid, 1, due)
    assert reader.query(target_period=period, as_of=p.clock.now).status == "ready"


def test_default_production_daily_host_wiring(tmp_path):
    """ResearchService wires a real DailyHost + readiness_provider by default (no test injection)."""
    from datetime import UTC

    from app.research_web.datahub.daily_host import DailyHost, DailyReader
    from app.research_web.service import ResearchService
    from app.research_web.store import Store

    service = ResearchService(
        SimpleNamespace(supports_embedded_execution=False),
        Store(tmp_path / "prod-daily"),
        owned=False,
        local_sync=SimpleNamespace(),
    )
    assert isinstance(service.daily_host, DailyHost)
    assert callable(service.automations.readiness_provider)

    now = datetime.now(UTC)
    period = now.date()
    # Unbound plan fails closed (returns None -> blocked/missing_authority).
    assert service.automations.readiness_provider("unbound-plan", 1, now) is None

    # Register a plan on the live ProductionDailyReadinessHost, seed independent primary + reference.
    service.daily_readiness_host.register_plan("daily-plan", version=1)
    reader_before, resolved_period = service.automations.readiness_provider("daily-plan", 1, now)
    assert isinstance(reader_before, DailyReader)
    assert resolved_period == period
    assert reader_before.query(target_period=period, as_of=now).status == "pending"

    captured = now - timedelta(seconds=5)
    service.daily_readiness_host.seed_observation(
        period=period,
        source_role="primary",
        value=3250.5,
        revision="rev-2026-12-25",
        upstream="baostock",
        captured_at=captured,
    )
    service.daily_readiness_host.seed_observation(
        period=period,
        source_role="reference",
        value=3250.5,
        revision="rev-2026-12-25",
        upstream="akshare",
        captured_at=captured,
    )
    receipt = service.daily_readiness_host.issue(period)
    assert receipt.conflicts == ()

    reader_after, _ = service.automations.readiness_provider("daily-plan", 1, now)
    check_at = datetime.now(UTC) + timedelta(seconds=1)
    assert reader_after.query(target_period=period, as_of=check_at).status == "ready"
    assert reader_after.reference_revision(receipt.validation_ref)

    # Warehouse identity change advances generation automatically and invalidates prior readers.
    service.datahub.warehouse.capture_identity = lambda: {
        "id": "a" * 32,
        "owner": "new",
        "enabled": True,
    }
    assert reader_after.query(target_period=period, as_of=check_at).status == "blocked"
