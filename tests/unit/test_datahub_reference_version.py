"""Offline contract for Host-bound independent daily reference versions."""

from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.research_web.datahub.reference_version import bind_reference, reference_record
from app.research_web.market_store import (
    DatasetIdentity,
    Fact,
    MarketStoreCancelled,
    MarketStoreError,
    StoreScope,
)
from app.research_web.market_store.models import ReadResult, canonical, digest
from app.research_web.market_store.operation import operation_context


@dataclass(frozen=True)
class Binding:
    actor: str
    scope: StoreScope
    dataset: DatasetIdentity
    authorize: object
    receipts: object
    require_read_access: object
    read_range: object


@pytest.fixture
def pair():
    t = datetime(2026, 1, 2, tzinfo=UTC)
    period = t.date()
    ds = DatasetIdentity("bars", "ABC", "CN", "daily", "CNY", "none", "raw", "a" * 64)

    def make(source):
        return Binding(
            "alice",
            StoreScope("alice", "personal", source, "b" * 64),
            ds,
            Mock(return_value=True),
            Mock(),
            Mock(return_value=None),
            Mock(),
        )

    a, b = make("first"), make("second")
    f = Fact("close", period, "daily", "2", t, t, "v1", "c" * 64)
    b.read_range.return_value = ReadResult((f,), (), t)
    comparison = SimpleNamespace(
        version="d" * 64,
        reference_version=digest(canonical([f.identity])),
        conflicts=(),
        capture_ref="e" * 64,
        captured_at=t,
        validated_at=t,
        validation_ref="f" * 64,
    )
    record = reference_record(a, b, period, comparison)
    entry = SimpleNamespace(evidence=record.evidence, recorded_at=t)
    a.receipts.return_value = (entry,)
    resolve = Mock(return_value=record)
    generation = Mock(return_value=1)
    reader = bind_reference(a, b, resolve=resolve, generation=generation)
    return SimpleNamespace(
        a=a,
        b=b,
        reader=reader,
        entry=entry,
        resolve=resolve,
        generation=generation,
        record=record,
        f=f,
        t=t,
        read=lambda: reader.receipts(record.evidence.key, t),
        allowed=lambda: reader.authorize(a.actor, a.scope, a.dataset),
    )


def test_one_read_exact_cutoff(pair):
    assert pair.read() is pair.a.receipts.return_value
    b = pair.b
    b.read_range.assert_called_once_with(
        b.actor, b.scope, b.dataset, pair.t.date(), pair.t.date(), as_of=pair.t
    )
    pair.resolve.assert_called_once_with(pair.record.evidence.validation_ref)


def test_same_value_new_revision(pair):
    pair.b.read_range.return_value = ReadResult((replace(pair.f, source_version="v2"),), (), pair.t)
    with pytest.raises(MarketStoreError):
        pair.read()


def test_new_value(pair):
    pair.b.read_range.return_value = ReadResult((replace(pair.f, value_json="3"),), (), pair.t)
    with pytest.raises(MarketStoreError):
        pair.read()


def test_missing_record(pair):
    pair.resolve.return_value = None
    with pytest.raises(MarketStoreError):
        pair.read()
    pair.b.read_range.assert_not_called()


def test_wrong_scope(pair):
    pair.resolve.return_value = replace(pair.record, scope_key=pair.a.scope.key)
    with pytest.raises(MarketStoreError):
        pair.read()


def test_wrong_proof(pair):
    pair.entry.evidence = replace(pair.entry.evidence, capture_ref="0" * 64)
    with pytest.raises(MarketStoreError):
        pair.read()


def test_no_ruleset_downgrade(pair):
    pair.entry.evidence = replace(pair.entry.evidence, ruleset="other")
    with pytest.raises(MarketStoreError):
        pair.read()


def test_latest_negative_blocks(pair):
    older = SimpleNamespace(recorded_at=pair.t - timedelta(seconds=1), evidence=pair.entry.evidence)
    pair.entry.evidence = replace(pair.entry.evidence, accepted=False)
    pair.a.receipts.return_value = (pair.entry, older)
    with pytest.raises(MarketStoreError):
        pair.read()
    pair.resolve.assert_not_called()


def test_preserve_history(pair):
    future = SimpleNamespace(recorded_at=pair.t + timedelta(seconds=1), evidence=None)
    pair.a.receipts.return_value = (future, pair.entry, pair.entry)
    assert pair.read() is pair.a.receipts.return_value


def test_incomplete_snapshot(pair):
    pair.b.read_range.return_value = ReadResult((pair.f,), ("close",), pair.t)
    with pytest.raises(MarketStoreError):
        pair.read()


def test_wrong_cutoff(pair):
    pair.b.read_range.return_value = ReadResult((pair.f,), (), pair.t + timedelta(seconds=1))
    with pytest.raises(MarketStoreError):
        pair.read()


def test_epoch_change(pair):
    assert pair.allowed()
    pair.generation.return_value = 2
    assert not pair.allowed()
    with pytest.raises(MarketStoreError):
        pair.read()


def test_revoke_during_read(pair):
    pair.b.require_read_access.side_effect = [None, MarketStoreError("secret")]
    with pytest.raises(MarketStoreError, match="invalid_reference_receipt"):
        pair.read()


def test_primary_denied(pair):
    pair.a.authorize.return_value = False
    assert not pair.allowed()
    pair.b.require_read_access.assert_not_called()


def test_cancel_resolver(pair):
    with operation_context() as op:
        pair.resolve.side_effect = lambda ref: op.cancel()
        with pytest.raises(MarketStoreCancelled):
            pair.read()
    pair.b.read_range.assert_not_called()


def test_cancel_after_read(pair):
    with operation_context() as op:
        pair.b.read_range.side_effect = lambda *args, **kwargs: op.cancel()
        with pytest.raises(MarketStoreCancelled):
            pair.read()


def test_invalid_binding(pair):
    for b in (
        replace(pair.b, actor="eve"),
        replace(pair.b, scope=replace(pair.b.scope, source="AUTO ")),
        replace(pair.b, scope=pair.a.scope),
        replace(pair.b, dataset=replace(pair.b.dataset, units="USD")),
    ):
        with pytest.raises(MarketStoreError):
            bind_reference(pair.a, b, resolve=pair.resolve, generation=pair.generation)


def test_epoch_change_in_history_stops_before_resolve(pair):
    def history(*args):
        pair.generation.return_value = 2
        return (pair.entry,)

    pair.a.receipts.side_effect = history
    with pytest.raises(MarketStoreError):
        pair.read()
    pair.resolve.assert_not_called()


def test_epoch_change_in_reference_read(pair):
    def read(*args, **kwargs):
        pair.generation.return_value = 2
        return pair.b.read_range.return_value

    pair.b.read_range.side_effect = read
    with pytest.raises(MarketStoreError):
        pair.read()
