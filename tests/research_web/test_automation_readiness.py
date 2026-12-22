"""Offline DataHub contract fixtures and real Automation run deduplication."""

import asyncio
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta, timezone
from unittest.mock import Mock

import pytest

from app.research_web.automation.models import AutomationCreate
from app.research_web.automation.readiness import check_readiness
from app.research_web.automation.service import AutomationService
from app.research_web.market_store import MarketStoreCancelled, OperationOutcome
from app.research_web.market_store.models import DatasetIdentity, StoreScope
from app.research_web.store import Store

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
