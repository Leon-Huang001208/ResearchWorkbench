"""Warehouse-first routing never turns incomplete or unauthorized history into a hit."""

import json
import unittest
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

import pytest
from test_api import isolated_keyring  # noqa: F401 — shared autouse pytest fixture

from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.providers import Result
from app.research_web.datahub.readiness import (
    ReadinessEvidence,
    ReadinessReader,
    ReadinessResult,
    query_readiness,
)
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


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.scope = StoreScope("alice", "personal", "wind", "a" * 64)
        self.dataset = DatasetIdentity(
            "market_bars",
            "000001.SZ",
            "CN",
            "daily",
            "CNY",
            "none",
            "raw",
            "b" * 64,
            ("open", "close"),
        )
        self.backend = InMemoryMarketStore(emit_events=False)
        self.allowed = True
        self.service = MarketStoreService(
            self.backend,
            lambda actor, scope, action: self.allowed
            and (actor, scope, action) == ("alice", self.scope, "read"),
        )
        self.t = datetime(2026, 1, 5, 8, tzinfo=UTC)
        self.period = self.t.date()
        self.minute = timedelta(minutes=1)
        self.lookup = Mock(side_effect=self.receipt)
        self.changes = {}
        self.raw = RawOriginal(b"fixture")
        self.facts = tuple(
            Fact(
                metric,
                self.period,
                "daily",
                "1",
                self.t,
                self.t + self.minute,
                "v1",
                self.raw.sha256,
            )
            for metric in self.dataset.metrics
        )

    def commit(self, *facts):
        self.backend.commit_batch(self.scope, self.dataset, Batch(facts, (self.raw,)))

    def receipt(self, key, cutoff):
        return replace(
            ReadinessEvidence(
                key, self.t, "capture-1", self.t + 2 * self.minute, "validation-1", "dq-v1", True
            ),
            **self.changes,
        )

    def query(self, **kwargs):
        args = {
            "actor": "alice",
            "scope": self.scope,
            "source_id": "wind",
            "dataset": self.dataset,
            "target_period": self.period,
            "as_of": self.t + 2 * self.minute,
            "reader": ReadinessReader(self.service, self.lookup),
        }
        return query_readiness(**{**args, **kwargs})

    def test_non_scalar_facts_block_before_receipt_lookup(self):
        self.commit(
            replace(self.facts[0], value_json="[]"),
            replace(self.facts[1], value_json="{}"),
        )
        self.assertEqual(self.query(), ReadinessResult("blocked", "unexpected_fact"))
        self.lookup.assert_not_called()

    def test_nonempty_object_is_not_a_scalar(self):
        self.commit(replace(self.facts[0], value_json='{"n":1}'), self.facts[1])
        self.assertEqual(self.query().status, "blocked")
        self.lookup.assert_not_called()

    def test_whitespace_is_incomplete(self):
        self.commit(replace(self.facts[0], value_json='"  "'), self.facts[1])
        self.assertEqual(self.query(), ReadinessResult("pending", "incomplete_period"))
        self.lookup.assert_not_called()

    def test_false_and_zero_are_complete_scalars(self):
        self.commit(
            replace(self.facts[0], value_json="false"),
            replace(self.facts[1], value_json="0"),
        )
        self.assertEqual(self.query().status, "ready")

    def test_authorization_cancellation_propagates_without_lookup(self):
        cancelled = MarketStoreCancelled(OperationOutcome(False, True))
        authorize = Mock(side_effect=[cancelled, RuntimeError("unavailable")])
        self.service = MarketStoreService(self.backend, authorize)
        with self.assertRaises(MarketStoreCancelled) as caught:
            self.query()
        self.assertIs(caught.exception, cancelled)
        self.assertEqual(self.query().reason, "access_denied")
        self.lookup.assert_not_called()

    def test_exact_cutoff_and_revalidation_keep_version(self):
        self.commit(*self.facts)
        result = self.query()
        self.assertEqual(
            (result.status, result.known_at, result.ready_at),
            ("ready", self.t + self.minute, self.t + 2 * self.minute),
        )
        self.assertRegex(result.version, "^[0-9a-f]{64}$")
        self.assertEqual(result.evidence_refs, ("capture-1", "validation-1"))
        self.changes = {"validation_ref": "validation-2", "validated_at": self.t + 3 * self.minute}
        self.assertEqual(self.query(as_of=self.t + 3 * self.minute).version, result.version)

    def test_authorization_checked_on_every_read_before_lookup(self):
        self.commit(*self.facts)
        self.assertEqual(self.query().status, "ready")
        self.allowed = False
        self.assertEqual(self.query().reason, "access_denied")
        self.allowed = True
        for args in (
            {"actor": "eve"},
            {"source_id": "auto"},
            {"scope": replace(self.scope, config_digest="d" * 64)},
            {"as_of": self.t.replace(tzinfo=None)},
        ):
            self.assertEqual(self.query(**args).status, "blocked")
        self.assertEqual(self.lookup.call_count, 1)

    def test_incomplete_wrong_day_and_late_ingestion_never_lookup_proof(self):
        self.commit(self.facts[0])
        self.assertEqual(self.query().status, "pending")
        self.commit(self.facts[1])
        self.assertEqual(self.query(as_of=self.t).status, "pending")
        self.assertEqual(self.query(target_period=date(2026, 1, 6)).status, "pending")
        self.lookup.assert_not_called()

    def test_validation_after_cutoff_reveals_no_future_verdict_or_refs(self):
        self.commit(*self.facts)
        self.changes = {"accepted": False}
        pending = self.query(as_of=self.t + self.minute)
        self.assertEqual(
            pending, ReadinessResult("pending", "awaiting_validation", self.t + self.minute)
        )
        self.assertEqual(self.query().status, "blocked")

    def test_invalid_or_absent_receipts_fail_closed(self):
        self.commit(*self.facts)
        for change in (
            {"accepted": 1},
            {"ruleset": ""},
            {"capture_ref": ""},
            {"validated_at": self.t},
            {"validated_at": None},
            {"validation_ref": None},
            {"captured_at": self.t.replace(tzinfo=None)},
        ):
            self.changes = change
            self.assertEqual(self.query().status, "blocked")
        self.lookup.side_effect = [None, RuntimeError("private")]
        self.assertEqual(self.query().reason, "missing_evidence")
        self.assertEqual(self.query(), ReadinessResult("blocked", "reader_failed"))

    def test_revision_requires_matching_evidence(self):
        self.commit(*self.facts)
        old = self.query()
        key = self.lookup.call_args.args[0]
        self.commit(
            replace(
                self.facts[0],
                source_version="v2",
                value_json="2",
                ingested_at=self.t + 2 * self.minute,
            )
        )
        self.changes = {"key": key}
        self.assertEqual(self.query().reason, "evidence_mismatch")
        self.changes = {}
        new = self.query()
        self.assertEqual(new.status, "ready")
        self.assertNotEqual(old.version, new.version)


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


class BoundReceiptTests(unittest.TestCase):
    def setUp(self):
        from collections import namedtuple
        from unittest.mock import Mock

        from app.research_web.datahub.readiness_receipts import ReceiptHistory, bind_readiness

        self.scope = StoreScope("alice", "personal", "wind", "a" * 64)
        self.dataset = DatasetIdentity(
            "market_bars", "000001.SZ", "CN", "daily", "CNY", "none", "raw", "b" * 64
        )
        self.period = date(2026, 1, 2)
        self.t = datetime(2026, 1, 2, 8, tzinfo=UTC)
        self.limit = self.t.replace(hour=12)
        key_type = namedtuple("Key", "actor scope_key dataset_key target_period version")
        proof_type = namedtuple(
            "Proof", "key captured_at capture_ref validated_at validation_ref ruleset accepted"
        )
        self.key = key_type("alice", self.scope.key, self.dataset.key, self.period, "c" * 64)
        self.proof = proof_type(
            self.key, self.t, "capture", self.t.replace(hour=9), "check", "rules-v1", True
        )
        self.history = ReceiptHistory()
        self.policy = Mock(return_value=True)
        self.load = Mock(side_effect=self.history.read)
        self.backend = InMemoryMarketStore(emit_events=False)
        self.access = Mock(return_value=True)
        self.reader = bind_readiness(
            actor="alice",
            scope=self.scope,
            dataset=self.dataset,
            service=MarketStoreService(self.backend, self.access),
            authorize=self.policy,
            receipts=self.load,
        )

    def test_actual_recording_time_and_scope_partition(self):
        self.history.record(self.proof)
        self.assertIsNone(self.reader.lookup(self.key, self.limit))
        now = datetime.now(UTC)
        self.assertEqual(self.reader.lookup(self.key, now), self.proof)
        self.assertIsNone(self.reader.lookup(self.key._replace(version="d" * 64), now))
        self.assertIsNone(
            self.reader.lookup(self.key._replace(target_period=date(2026, 1, 3)), now)
        )

    def test_clock_regression_invalidates_old_pass(self):
        with patch("app.research_web.datahub.readiness_receipts.datetime") as clock:
            clock.now.side_effect = [self.limit, self.limit.replace(hour=11)]
            self.history.record(self.proof)
            with self.assertRaises(MarketStoreError):
                self.history.record(
                    self.proof._replace(
                        accepted=False,
                        validation_ref="reject",
                        validated_at=self.t.replace(hour=10),
                    )
                )
        with self.assertRaises(MarketStoreError):
            self.reader.lookup(self.key, self.limit)

    def test_later_rejection_supersedes_pass_only_when_visible(self):
        from app.research_web.datahub.readiness_receipts import RecordedValidation

        denied = self.proof._replace(
            accepted=False, validated_at=self.t.replace(hour=10), validation_ref="reject"
        )
        first = RecordedValidation(self.proof.validated_at, self.proof)
        self.load.side_effect = None
        self.load.return_value = (RecordedValidation(self.limit, denied), first, first)
        self.assertEqual(self.reader.lookup(self.key, self.t.replace(hour=11)), self.proof)
        self.assertIs(self.reader.lookup(self.key, self.limit).accepted, False)

    def test_conflicts_malformed_and_wrong_version_rejected(self):
        from app.research_web.datahub.readiness_receipts import RecordedValidation

        self.load.side_effect = None
        first = RecordedValidation(self.proof.validated_at, self.proof)
        for change in (
            {"accepted": False},
            {"accepted": 1},
            {"key": self.key._replace(version="d" * 64)},
            {"capture_ref": "other"},
            {"validation_ref": ""},
            {"ruleset": None},
            {"validated_at": self.limit.replace(hour=13)},
            {"validated_at": self.t.replace(tzinfo=None)},
        ):
            with self.subTest(change=change), self.assertRaises(MarketStoreError):
                self.load.return_value = (
                    first,
                    RecordedValidation(self.limit, self.proof._replace(**change)),
                )
                self.reader.lookup(self.key, self.limit)
        self.load.return_value = (
            first,
            RecordedValidation(first.recorded_at, self.proof._replace(accepted=False)),
        )
        with self.assertRaises(MarketStoreError):
            self.reader.lookup(self.key, self.limit)

    def test_binding_denies_other_principals_and_datasets_before_io(self):
        from dataclasses import replace

        for change in ({"actor": "eve"}, {"scope_key": "d" * 64}, {"dataset_key": "e" * 64}):
            with self.assertRaises(MarketStoreError):
                self.reader.lookup(self.key._replace(**change), self.limit)
        with self.assertRaises(MarketStoreError):
            self.reader.service.read_range(
                "alice",
                self.scope,
                replace(self.dataset, asset="000002.SZ"),
                self.period,
                self.period,
                as_of=self.limit,
            )
        self.access.assert_not_called()
        self.load.assert_not_called()

    def test_read_access_recheck_binds_identity_before_any_policy(self):
        from unittest.mock import ANY

        other = StoreScope("alice", "personal", "wind", "d" * 64)
        with patch.object(self.reader.store, "require_read_access", create=True) as check:
            for actor, scope in (
                ("eve", self.scope),
                ("alice", other),
                (ANY, self.scope),
                ("alice", ANY),
            ):
                with self.assertRaisesRegex(MarketStoreError, "^warehouse_access_denied$"):
                    self.reader.service.require_read_access(actor, scope)
            check.assert_not_called()
            self.policy.assert_not_called()

    def test_read_access_recheck_brackets_store_policy_and_propagates_cancellation(self):
        from app.research_web.market_store import MarketStoreCancelled, OperationOutcome

        recheck = self.reader.service.require_read_access
        with patch.object(self.reader.store, "require_read_access", create=True) as check:
            self.policy.return_value = 1
            with self.assertRaisesRegex(MarketStoreError, "^warehouse_access_denied$"):
                recheck("alice", self.scope)
            check.assert_not_called()
            self.policy.side_effect = [True, False]
            with self.assertRaisesRegex(MarketStoreError, "^warehouse_access_denied$"):
                recheck("alice", self.scope)
            check.assert_called_once_with("alice", self.scope)
            self.policy.side_effect = None
            self.policy.return_value = True
            recheck("alice", self.scope)
            self.assertEqual(check.call_count, 2)
            check.side_effect = MarketStoreError("warehouse_access_denied")
            with self.assertRaisesRegex(MarketStoreError, "^warehouse_access_denied$"):
                recheck("alice", self.scope)
            outcome = OperationOutcome(False, True)
            check.side_effect = MarketStoreCancelled(outcome)
            with self.assertRaises(MarketStoreCancelled) as raised:
                recheck("alice", self.scope)
            self.assertIs(raised.exception.outcome, outcome)
        self.load.assert_not_called()

    def test_current_authority_before_and_after_reads(self):
        def read():
            return self.reader.service.read_range(
                "alice", self.scope, self.dataset, self.period, self.period, as_of=self.limit
            )

        self.policy.return_value = 1
        with self.assertRaises(MarketStoreError):
            read()
        self.access.assert_not_called()
        self.policy.return_value = True
        self.access.return_value = False
        with self.assertRaises(MarketStoreError):
            read()
        self.access.return_value = True
        self.policy.side_effect = [True, False, True, False]
        with self.assertRaises(MarketStoreError):
            read()
        with self.assertRaises(MarketStoreError):
            self.reader.lookup(self.key, self.limit)
        self.load.assert_called_once()

    def test_cancellation_and_backend_failure(self):
        from app.research_web.market_store import MarketStoreCancelled, OperationOutcome

        outcome = OperationOutcome(False, True)
        for callback in (self.load, self.policy):
            callback.side_effect = MarketStoreCancelled(outcome)
            with self.assertRaises(MarketStoreCancelled) as raised:
                self.reader.lookup(self.key, self.limit)
            self.assertIs(raised.exception.outcome, outcome)
            callback.side_effect = None
        self.load.side_effect = RuntimeError("private-fixture")
        with self.assertRaisesRegex(MarketStoreError, "^invalid_receipt_history$"):
            self.reader.lookup(self.key, self.limit)


if __name__ == "__main__":
    unittest.main()
