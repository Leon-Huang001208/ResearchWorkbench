"""Warehouse-first routing never turns incomplete or unauthorized history into a hit."""

import json
import unittest
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from test_api import isolated_keyring  # noqa: F401 — shared autouse pytest fixture

from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.evidence_access import EvidenceAccess, protect_evidence
from app.research_web.datahub.providers import Result
from app.research_web.market_store import (
    Batch,
    DatasetIdentity,
    Fact,
    InMemoryMarketStore,
    MarketStoreCancelled,
    MarketStoreError,
    MarketStoreService,
    RawOriginal,
    StoreScope,
)
from app.research_web.market_store.operation import OperationContext, operation_context


class WarehouseBridgeTests(unittest.TestCase):
    def setUp(self):
        from app.research_web.datahub.warehouse import WarehouseBinding, WarehouseBridge

        self.allowed = True
        self.backend = InMemoryMarketStore()
        service = MarketStoreService(self.backend, lambda *_: self.allowed)
        self.scope = StoreScope("alice", "personal", "wind", "a" * 64)
        self.dataset = DatasetIdentity(
            "market_bars", "000001.SZ", "CN", "daily", "CNY/share", "none", "raw-v1", "b" * 64
        )
        self.expected = (date(2026, 1, 2), date(2026, 1, 5))

        def normalize(result, previous):
            known = {f.revision_key: f for f in previous.facts}
            facts, originals = [], []
            for row in result.rows:
                original = RawOriginal(json.dumps(row, sort_keys=True).encode())
                new = Fact(
                    "close",
                    date.fromisoformat(row["date"]),
                    "daily",
                    json.dumps(row["close"]),
                    datetime(2026, 1, 6, tzinfo=UTC),
                    datetime(2026, 1, 7, tzinfo=UTC),
                    original.sha256,
                    original.sha256,
                )
                facts.append(known.get(new.revision_key, new))
                originals.append(original)
            return Batch(tuple(facts), tuple(originals))

        self.bridge = WarehouseBridge(
            service,
            lambda query, source, digest: WarehouseBinding(
                "alice", self.scope, self.dataset, self.expected, normalize
            ),
        )
        self.query = BusinessQuery(
            capability="market_bars",
            source="wind",
            parameters={"asset": "000001.SZ", "start_date": "2026-01-02", "end_date": "2026-01-05"},
        )

    def test_requires_complete_expected_calendar_and_current_authority(self):
        self.assertIsNone(self.bridge.read(self.query, "wind", "a" * 64))
        self.bridge.ingest(
            self.query,
            "wind",
            "a" * 64,
            Result(status="complete", rows=[{"date": "2026-01-02", "close": 1}]),
        )
        self.assertIsNone(self.bridge.read(self.query, "wind", "a" * 64))
        self.bridge.ingest(
            self.query,
            "wind",
            "a" * 64,
            Result(status="complete", rows=[{"date": "2026-01-05", "close": 2}]),
        )
        hit = self.bridge.read(self.query, "wind", "a" * 64)
        self.assertEqual([row["close"] for row in hit.rows], [1, 2])
        self.assertTrue(hit.metadata["warehouse_hit"])
        self.allowed = False
        with self.assertRaises(ValueError):
            self.bridge.read(self.query, "wind", "a" * 64)

    def test_configuration_change_and_unknown_pit_cannot_bypass_policy(self):
        with self.assertRaises(ValueError):
            self.bridge.read(self.query, "wind", "c" * 64)
        self.bridge.ingest(
            self.query,
            "wind",
            "a" * 64,
            Result(
                status="complete",
                rows=[{"date": "2026-01-02", "close": 1}, {"date": "2026-01-05", "close": 2}],
            ),
        )
        past = self.query.model_copy(
            update={"as_of": datetime(2026, 1, 5, tzinfo=UTC), "purpose": "backtest"}
        )
        self.assertIsNone(self.bridge.read(past, "wind", "a" * 64))

    def test_repeated_ingestion_preserves_original_revision_and_version(self):
        result = Result(status="complete", rows=[{"date": "2026-01-02", "close": 1}])
        first = self.bridge.ingest(self.query, "wind", "a" * 64, result)
        second = self.bridge.ingest(self.query, "wind", "a" * 64, result)
        self.assertEqual(first, second)

    def test_gap_planner_checks_internal_days_and_refreshes_revisions(self):
        query = self.query.model_copy(
            update={
                "parameters": {**self.query.parameters, "frequency": "daily", "adjustment": "none"}
            }
        )
        self.bridge.ingest(
            query,
            "wind",
            "a" * 64,
            Result(status="complete", rows=[{"date": "2026-01-05", "close": 2}]),
        )
        plans = self.bridge.missing_queries(query, "wind", "a" * 64)
        self.assertEqual(len(plans), 1)
        self.assertEqual(plans[0].parameters["start_date"], "2026-01-02")
        self.assertEqual(plans[0].parameters["end_date"], "2026-01-02")
        self.assertFalse(plans[0].allow_fallback)
        self.assertIsNone(
            self.bridge.missing_queries(
                query.model_copy(update={"refresh": True}), "wind", "a" * 64
            )
        )
        self.allowed = False
        with self.assertRaises(ValueError):
            self.bridge.missing_queries(query, "wind", "a" * 64)


class DataHubWarehouseTests(unittest.IsolatedAsyncioTestCase):
    async def test_empty_gap_cannot_publish_complete_empty_window(self):
        from app.research_web.datahub import DataHub
        from app.research_web.datahub.broker import Resolution
        from app.research_web.store import Store

        fixture = WarehouseBridgeTests()
        fixture.setUp()
        query = fixture.query.model_copy(
            update={
                "parameters": {
                    **fixture.query.parameters,
                    "frequency": "daily",
                    "adjustment": "none",
                }
            }
        )
        fixture.bridge.ingest(
            query,
            "wind",
            "a" * 64,
            Result(status="complete", rows=[{"date": "2026-01-02", "close": 1}]),
        )
        with TemporaryDirectory() as directory:
            store = Store(Path(directory))
            sid = store.create("claw", "incomplete gap")["id"]
            hub = DataHub(store, warehouse=fixture.bridge)
            hub.source_configuration_digest = lambda _: "a" * 64
            hub._latest_probes = lambda: {"wind": {"health": "healthy"}}
            hub._authorize_query = lambda _sid, query, **_kwargs: Resolution("wind", query, [])
            requested = []

            async def fetch(query, **_kwargs):
                requested.append(query.parameters["start_date"])
                return Result(status="empty", pagination_complete=True)

            try:
                with patch("app.research_web.datahub.providers.fetch", fetch):
                    result = await hub.query(sid, "empty-gap", query)
                self.assertEqual(requested, ["2026-01-05"])
                self.assertEqual(result["status"], "partial")
                self.assertFalse(result["data_success"])
                self.assertIsNone(fixture.bridge.read(query, "wind", "a" * 64))
                stored = fixture.backend.read_range(
                    fixture.scope, fixture.dataset, *fixture.bridge._window(query)
                )
                self.assertEqual(len(stored.facts), 1)
            finally:
                await hub.close()

    async def test_real_datahub_reads_store_before_fetch_and_preserves_pit_boundary(self):
        from app.research_web.datahub import DataHub
        from app.research_web.datahub.broker import Resolution
        from app.research_web.store import Store, StoreError

        fixture = WarehouseBridgeTests(
            "test_requires_complete_expected_calendar_and_current_authority"
        )
        fixture.setUp()
        with TemporaryDirectory() as directory:
            store = Store(Path(directory))
            sid = store.create("claw", "warehouse")["id"]
            hub = DataHub(store, warehouse=fixture.bridge)
            hub.source_configuration_digest = lambda _: "a" * 64
            hub._latest_probes = lambda: {"wind": {"health": "healthy"}}
            hub._authorize_query = lambda _sid, query, **kwargs: Resolution(
                "wind",
                query.model_copy(update={"source": "wind"}),
                [{"source": "wind", "status": "selected", "reason": None}],
            )
            calls = []

            async def fetch(query, **kwargs):
                calls.append(query.source)
                return Result(
                    status="complete",
                    rows=[{"date": "2026-01-02", "close": 1}, {"date": "2026-01-05", "close": 2}],
                )

            try:
                with patch("app.research_web.datahub.providers.fetch", fetch):
                    first = await hub.query(sid, "initial", fixture.query)
                    second = await hub.query(sid, "from-database", fixture.query)
                    as_of = fixture.query.model_copy(
                        update={"as_of": datetime(2026, 1, 7, tzinfo=UTC), "purpose": "backtest"}
                    )
                    history = await hub.query(sid, "known-at-time", as_of)
                    self.assertTrue(first["provider_metadata"]["warehouse_persisted"])
                    self.assertTrue(second["provider_metadata"]["warehouse_hit"])
                    self.assertTrue(history["provider_metadata"]["historical_point_in_time"])
                    self.assertEqual(calls, ["wind"])
                    fixture.allowed = False
                    with self.assertRaises(StoreError):
                        await hub.query(sid, "revoked", fixture.query)
                    self.assertEqual(calls, ["wind"])
            finally:
                await hub.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["cancelled", "failed", "warehouse"])
async def test_backtest_unsuccessful_receipts_keep_source(tmp_path, monkeypatch, outcome):
    import asyncio
    from types import SimpleNamespace

    from app.research_web.datahub import DataHub
    from app.research_web.store import Store, StoreError

    hub = DataHub(Store(tmp_path))
    try:
        original = BusinessQuery(
            capability="market_bars", purpose="backtest", as_of="2025-01-06T00:00:00Z"
        )
        locked = original.model_copy(update={"source": "wind"})
        fingerprint = original.fingerprint(include_refresh=True)
        error, expected = {
            "cancelled": (asyncio.CancelledError(), asyncio.CancelledError),
            "failed": (RuntimeError("failure"), RuntimeError),
            "warehouse": (MarketStoreError("warehouse_calendar_invalid"), StoreError),
        }[outcome]

        def fail(*args, **kwargs):
            raise error

        monkeypatch.setattr(hub, "_authorize_query", fail)
        with pytest.raises(expected):
            await hub._query("cli", "locked", locked, request_fingerprint=fingerprint)
        receipt = hub.snapshots.receipt("cli", "locked")
        assert receipt["locked_source"] == "wind" and receipt["fingerprint"] == fingerprint
        seen = []

        def authorize(sid, query, **kwargs):
            seen.append(query.source)
            return SimpleNamespace(provider_id=query.source)

        monkeypatch.setattr(hub, "_authorize_query", authorize)
        with pytest.raises(StoreError, match="不自动重发"):
            await hub.query("cli", "locked", original, _system_scope=True)
        assert seen == ["wind"]
    finally:
        await hub.close()


if __name__ == "__main__":
    unittest.main()


@dataclass(frozen=True)
class Reader:
    receipts: object
    authorize: object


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
    reader = Reader(lambda *_: entries, lambda *_: True)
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
    with pytest.raises(MarketStoreError, match="warehouse_access_denied"):
        read = guard(entries, lambda _: True, Mock(side_effect=epochs))
        read(key, entries[0].recorded_at)


def test_final_authorization_cannot_release_revoked_evidence(history):
    key, entries = history
    epoch = 1
    reader = Reader(lambda *_: entries, lambda *_: True)
    protected = protect_evidence(reader, authorize=lambda _: True, generation=lambda: epoch)
    args = (key.actor, key.scope_key, key.dataset_key)
    assert protected.authorize(*args) is True
    assert protected.receipts(key, entries[0].recorded_at) is entries
    epoch += 1
    assert protected.authorize(*args) is False
    with pytest.raises(MarketStoreError, match="warehouse_access_denied"):
        protected.receipts(key, entries[0].recorded_at)
    rebound = protect_evidence(reader, authorize=lambda _: True, generation=lambda: epoch)
    assert rebound.authorize(*args) is True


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


@pytest.mark.parametrize("granted", [True, False, None])
def test_cancel_between_roles(history, granted):
    key, entries = history
    ctx = OperationContext()

    def allow(_):
        ctx.cancel()
        if granted is None:
            raise RuntimeError("policy unavailable")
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
