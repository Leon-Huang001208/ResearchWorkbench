"""Tests for the Host receipt callback before readiness history validation."""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.research_web.datahub.evidence_access import EvidenceAccess, protect_evidence
from app.research_web.market_store import MarketStoreCancelled, MarketStoreError
from app.research_web.market_store.operation import OperationContext, operation_context


@dataclass(frozen=True)
class Reader:
    receipts: object


@pytest.fixture
def history():
    now = datetime(2026, 1, 5, tzinfo=UTC)
    key = SimpleNamespace(
        actor="alice",
        scope_key="scope",
        dataset_key="dataset",
        target_period=now.date(),
        version="a" * 64,
    )

    def entry(n):
        proof = SimpleNamespace(key=key, capture_ref="capture", validation_ref=f"check-{n}")
        return SimpleNamespace(recorded_at=now + timedelta(hours=n), evidence=proof)

    return key, (entry(2), entry(1))


def guard(entries, authorize, generation=lambda: 1):
    reader = Reader(lambda *_: entries)
    return protect_evidence(reader, authorize=authorize, generation=generation).receipts


def test_cutoff_and_current_permissions(history):
    key, entries = history
    policy = Mock(return_value=True)
    read = guard(entries, policy)
    before = entries[1].recorded_at - timedelta(seconds=1)
    assert read(key, before) is entries
    policy.assert_not_called()
    assert read(key, entries[1].recorded_at) is entries
    assert [call.args[0] for call in policy.call_args_list] == [
        EvidenceAccess("alice", "scope", "dataset", key.target_period, key.version, role, ref)
        for role, ref in [("capture", "capture"), ("validation", "check-1")]
    ]
    policy.return_value = False
    with pytest.raises(MarketStoreError):
        read(key, entries[1].recorded_at)


@pytest.mark.parametrize("denied", ["capture", "check-2"])
def test_no_fallback(history, denied):
    key, entries = history
    read = guard(entries, lambda item: item.ref != denied)
    with pytest.raises(MarketStoreError):
        read(key, entries[0].recorded_at)


def test_equal_refs_require_both_roles(history):
    key, entries = history
    entries[0].evidence.validation_ref = "capture"
    read = guard(entries, lambda item: item.role == "capture")
    with pytest.raises(MarketStoreError):
        read(key, entries[0].recorded_at)


@pytest.mark.parametrize("epochs", [(1, 2), (True, True), (1, True), (-1, -1)])
def test_invalid_or_changed_generation(history, epochs):
    key, entries = history
    read = guard(entries, lambda _: True, Mock(side_effect=epochs))
    with pytest.raises(MarketStoreError):
        read(key, entries[0].recorded_at)


@pytest.mark.parametrize("result", [1, None, RuntimeError("sensitive")])
def test_fail_closed(history, result):
    key, entries = history
    read = guard(entries, Mock(side_effect=[result]))
    with pytest.raises(MarketStoreError, match="^warehouse_access_denied$"):
        read(key, entries[0].recorded_at)


def test_wrong_version_before_authorization(history):
    key, entries = history
    policy = Mock(return_value=True)
    entries[0].evidence.key = SimpleNamespace(version="b" * 64)
    with pytest.raises(MarketStoreError):
        guard(entries, policy)(key, entries[0].recorded_at)
    policy.assert_not_called()


@pytest.mark.parametrize("granted", [True, False])
def test_cancel_between_roles(history, granted):
    key, entries = history
    ctx = OperationContext()

    def allow(_):
        ctx.cancel()
        return granted

    policy = Mock(side_effect=allow)
    with operation_context(ctx), pytest.raises(MarketStoreCancelled):
        guard(entries, policy)(key, entries[0].recorded_at)
    policy.assert_called_once()


@pytest.fixture
def revisions():
    from app.research_web.market_store import DatasetIdentity, Fact, StoreScope

    scope = StoreScope("alice", "personal", "wind", "a" * 64)
    dataset = DatasetIdentity(
        "market_bars", "000001.SZ", "CN", "daily", "CNY", "none", "raw", "b" * 64, ("close",)
    )
    t = datetime(2026, 1, 5, tzinfo=UTC)
    facts = tuple(
        Fact("close", t.date(), "daily", str(i), t, t + timedelta(hours=i), f"v{i}", "c" * 64)
        for i in (1, 2)
    )
    return scope, dataset, facts


def test_later_ingestion_preserves_prior_selection(revisions):
    from app.research_web.datahub.recorded_facts import RecordedFacts
    from app.research_web.market_store import InMemoryMarketStore

    scope, dataset, (old, new) = revisions
    store = Mock(spec=InMemoryMarketStore)
    store.history.return_value = (new, old)
    view = RecordedFacts(store)
    for fact in (old, new):
        assert view.read_range(
            scope, dataset, fact.business_date, fact.business_date, as_of=fact.ingested_at
        ).facts == (fact,)


@pytest.mark.parametrize("case", ["ok", "late", "digest", "limit", "missing"])
def test_postgres_cutoff_before_ranking(revisions, case):
    from app.research_web.datahub.recorded_facts import RecordedFacts
    from app.research_web.market_store import PostgresMarketStore
    from app.research_web.market_store.models import fact_document
    from app.research_web.market_store.postgres import MAX_RESULT_BYTES

    scope, dataset, (old, new) = revisions
    conn = Mock(autocommit=False)
    cursor = conn.cursor.return_value
    cursor.fetchone.return_value = (1, MAX_RESULT_BYTES + 1 if case == "limit" else 1000)
    fact = new if case == "late" else old
    cursor.fetchall.return_value = (
        []
        if case == "missing"
        else [("bad" if case == "digest" else fact.identity, fact_document(fact))]
    )
    view = RecordedFacts(PostgresMarketStore(lambda: conn))

    def read():
        return view.read_range(
            scope, dataset, old.business_date, old.business_date, as_of=old.ingested_at
        )

    if case == "ok":
        assert read().facts == (old,)
        conn.commit.assert_called_once()
    else:
        with pytest.raises(MarketStoreError):
            read()
        conn.rollback.assert_called_once()
        conn.commit.assert_not_called()
    calls = cursor.execute.call_args_list
    assert calls[0].args == ("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY",)
    assert len(calls) == (2 if case == "limit" else 3)
    for query, params in (c.args for c in calls[1:]):
        assert "available_at<=%s AND ingested_at<=%s" in query.split(") selected")[0]
        assert params[:5] == (
            scope.key,
            dataset.key,
            old.business_date,
            old.ingested_at,
            old.ingested_at,
        )
