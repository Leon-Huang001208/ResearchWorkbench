"""Real run admission with offline checks and a controllable executor."""

import asyncio
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.research_web.automation.conditions import admit_when_ready
from app.research_web.automation.models import AutomationCreate, AutomationError
from app.research_web.automation.service import AutomationService
from app.research_web.market_store import MarketStoreCancelled, OperationOutcome
from app.research_web.market_store.models import canonical, digest
from app.research_web.store import Store

T = datetime(2026, 12, 22, 8, tzinfo=UTC)
END = T + timedelta(minutes=5)


@dataclass(frozen=True)
class Check:
    fact_id: str | None = "a" * 64
    status: str = "ready"
    reason: str = "verified"

    def request_id(self, definition_version):
        return digest(canonical(["readiness", self.fact_id, definition_version]))


class AutomationConditionsCases:
    @pytest.fixture
    def host(self, tmp_path):
        gate = asyncio.Event()
        gate.set()
        started = asyncio.Event()
        calls = []

        async def execute(_plan, run):
            calls.append(run["id"])
            started.set()
            await gate.wait()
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
                    "schedule": {
                        "kind": "daily",
                        "timezone": "Asia/Shanghai",
                        "hour": 9,
                        "minute": 0,
                    },
                    "delivery": {"channel_ids": [], "include_attachments": False},
                }
            )
        )
        app.enable(plan["id"])
        version = app.get(plan["id"])["definition_version"]

        state = SimpleNamespace(
            app=app,
            service=service,
            gate=gate,
            started=started,
            calls=calls,
            plan=plan["id"],
            version=version,
        )

        def submit(check=Check(), *, required=("price",), evaluate=None):
            return admit_when_ready(
                state.app,
                state.plan,
                expected_version=version,
                scheduled_for=T,
                deadline=END,
                required=required,
                evaluate=evaluate or (lambda _: {"price": check}),
            )

        state.submit = submit
        return state

    @pytest.mark.asyncio
    async def test_inflight_revision_rechecks_before_retry(self, host):
        host.gate.clear()
        revised = Check("b" * 64)
        first = await host.submit()
        try:
            await asyncio.wait_for(host.started.wait(), 2)
            assert (await host.submit()).run_id == first.run_id
            assert (await host.submit(revised)).reason == "run_active"
            assert len(host.app.list_runs()["items"]) == 1
        finally:
            host.gate.set()
            await host.app.wait_for_idle()
        assert (
            await host.submit(Check(None, "blocked", "access_denied"))
        ).reason == "access_denied"
        assert len(host.app.list_runs()["items"]) == 1
        a, b = await asyncio.gather(host.submit(revised), host.submit(revised))
        await host.app.wait_for_idle()
        assert {a.status, b.status} == {"submitted", "existing"} and a.run_id == b.run_id
        assert host.calls == [first.run_id, a.run_id]
        host.app = host.service()
        assert (await host.submit(revised)).status == "existing"
        assert len(host.app.list_runs()["items"]) == 2

    @pytest.mark.asyncio
    async def test_all_conditions_and_blocked_precedence(self, host):
        checks = {"price": Check()}

        def evaluate(as_of):
            assert as_of == T
            return checks

        def submit(names=("price", "volume")):
            return host.submit(required=names, evaluate=evaluate)

        assert (await submit()).status == "pending"
        checks["price"] = Check(None, "pending", "waiting")
        checks["volume"] = Check(None, "blocked", "access_denied")
        assert (await submit()).reason == "access_denied"
        checks.update(price=Check(), volume=Check("b" * 64))
        assert (await submit(("volume",))).status == "blocked"
        assert not host.app.list_runs()["items"]
        first = await submit()
        await host.app.wait_for_idle()
        assert (
            first.status == "submitted"
            and (await submit(("volume", "price"))).run_id == first.run_id
        )
        checks["volume"] = Check("c" * 64)
        assert (await submit()).status == "submitted"
        await host.app.wait_for_idle()
        assert len(host.calls) == 2

    @pytest.mark.asyncio
    async def test_single_condition_matches_service_request_id(self, host):
        original = await host.app.run(
            host.plan, request_id=Check().request_id(host.version), expected_version=host.version
        )
        await host.app.wait_for_idle()
        assert (await host.submit()).run_id == original["id"]
        assert host.calls == [original["id"]]

    @pytest.mark.asyncio
    async def test_cancel_and_disabled_definition_never_admit(self, host):
        outcome = OperationOutcome(False, True)
        with pytest.raises(MarketStoreCancelled) as caught:
            await host.submit(evaluate=Mock(side_effect=MarketStoreCancelled(outcome)))
        assert caught.value.outcome is outcome

        def disable(_):
            host.app.disable(host.plan)
            return {"price": Check()}

        assert (await host.submit(evaluate=disable)).reason == "inactive_definition"
        query = Mock()
        assert (await host.submit(evaluate=query)).status == "blocked"
        query.assert_not_called()
        assert not host.app.list_runs()["items"]

    @pytest.mark.asyncio
    async def test_deadline_and_scope_checked_before_admission(self, host):
        for required in [(), ("price", "price")]:
            with pytest.raises(ValueError):
                await host.submit(required=required)
        host.app.now = lambda: T - timedelta(seconds=1)
        query = Mock()
        assert (await host.submit(evaluate=query)).reason == "not_due"
        query.assert_not_called()
        host.app.now = Mock(side_effect=[T, END + timedelta(seconds=1)])
        assert (await host.submit()).reason == "deadline_exceeded"
        host.app.eligibility = lambda _: False
        with pytest.raises(AutomationError):
            await host.submit(evaluate=query)
        query.assert_not_called()
        assert not host.app.list_runs()["items"]

    @pytest.mark.asyncio
    async def test_two_warehouses_recheck_before_revision(self, host):
        from dataclasses import replace

        from app.research_web.automation.readiness import check_readiness
        from app.research_web.datahub.readiness import ReadinessReader, query_readiness
        from tests.research_web.test_datahub_warehouse import ReadinessTests

        left, right = ReadinessTests(), ReadinessTests()
        left.setUp()
        right.setUp()
        right.scope = replace(right.scope, source="second", config_digest="c" * 64)
        left.commit(*left.facts)
        right.commit(right.facts[0])
        cutoff = left.t + 2 * left.minute
        limit = cutoff + timedelta(minutes=5)
        host.app.now = lambda: cutoff

        def evaluate(at):
            return {
                w.scope.source: check_readiness(
                    actor="alice",
                    scope=w.scope,
                    source_id=w.scope.source,
                    dataset=w.dataset,
                    target_period=w.period,
                    as_of=at,
                    deadline=limit,
                    reader=ReadinessReader(w.service, w.lookup),
                    query_readiness=query_readiness,
                )
                for w in (left, right)
            }

        def submit():
            return admit_when_ready(
                host.app,
                host.plan,
                expected_version=host.version,
                scheduled_for=cutoff,
                deadline=limit,
                required=(left.scope.source, right.scope.source),
                evaluate=evaluate,
            )

        assert (await submit()).reason == "incomplete_period"
        right.commit(right.facts[1])
        right.changes = {"validated_at": cutoff + right.minute}
        assert (await submit()).reason == "awaiting_validation"
        right.changes = {}
        right.lookup.side_effect = MarketStoreCancelled(OperationOutcome(False, True))
        with pytest.raises(MarketStoreCancelled):
            await submit()
        assert not host.app.list_runs()["items"]
        right.lookup.side_effect = right.receipt
        host.gate.clear()
        try:
            first = await submit()
            assert first.status == "submitted"
            await asyncio.wait_for(host.started.wait(), 2)
            duplicate = await submit()
            assert (duplicate.status, duplicate.run_id) == ("existing", first.run_id)
            right.commit(
                replace(right.facts[0], source_version="v2", value_json="2", ingested_at=cutoff)
            )
            assert (await submit()).reason == "run_active"
        finally:
            host.gate.set()
            await host.app.wait_for_idle()
        for warehouse in (left, right):
            warehouse.allowed = False
            denied = await submit()
            await host.app.wait_for_idle()
            assert (denied.status, denied.reason) == ("blocked", "access_denied")
            assert [row["id"] for row in host.app.list_runs()["items"]] == [first.run_id]
            assert host.calls == [first.run_id]
            warehouse.allowed = True
        a, b = await asyncio.gather(submit(), submit())
        await host.app.wait_for_idle()
        assert {a.status, b.status} == {"submitted", "existing"}
        assert a.run_id == b.run_id != first.run_id
        host.app = host.service()
        host.app.now = lambda: cutoff
        recovered = await submit()
        await host.app.wait_for_idle()
        assert (recovered.status, recovered.run_id) == ("existing", a.run_id)
        rows = host.app.list_runs()["items"]
        assert len(rows) == 2
        assert {row["id"] for row in rows} == {first.run_id, a.run_id}
        assert host.calls == [first.run_id, a.run_id]
