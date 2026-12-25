"""Warehouse-first routing never turns incomplete or unauthorized history into a hit."""

import json
import unittest
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pytest
from test_api import isolated_keyring  # noqa: F401 — shared autouse pytest fixture

from app.research_web.automation.readiness import check_readiness
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.evidence_access import EvidenceAccess, protect_evidence
from app.research_web.datahub.providers import Result
from app.research_web.datahub.readiness import (
    ReadinessEvidence,
    ReadinessReader,
    ReadinessResult,
    query_readiness,
)
from app.research_web.datahub.reference_version import bind_reference, reference_record
from app.research_web.datahub.research_warehouse import BAR_METRICS, SEMANTICS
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
from app.research_web.market_store.models import ReadResult, canonical, digest
from app.research_web.market_store.operation import OperationContext, operation_context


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

    def test_frozen_result_requires_live_read_and_export_after_callbacks(self):
        self.bridge.ingest(
            self.query,
            "wind",
            "a" * 64,
            Result(
                status="complete",
                rows=[{"date": day.isoformat(), "close": 1} for day in self.expected],
            ),
        )
        binding = self.bridge.binding(self.query, "wind", "a" * 64)

        past = self.query.model_copy(
            update={"as_of": datetime(2026, 1, 7, tzinfo=UTC), "purpose": "backtest"}
        )

        def assert_revoked(denied, callback, query):
            revoked = set()

            def revoke(batch):
                revoked.add(denied)
                if callback == "render":
                    return [{"close": fact.value} for fact in batch.facts]
                return {}

            self.bridge.binding = lambda *_: replace(binding, **{callback: revoke})
            self.bridge.service = MarketStoreService(
                self.backend, lambda actor, scope, action: action not in revoked
            )
            with self.assertRaisesRegex(MarketStoreError, "warehouse_access_denied"):
                self.bridge.read(query, "wind", "a" * 64)
            self.assertEqual(revoked, {denied})

        for denied in ("read", "export"):
            for callback, query in (("render", self.query), ("source_metadata", past)):
                with self.subTest(denied=denied, callback=callback):
                    assert_revoked(denied, callback, query)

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


class DailyComparisonTests(unittest.TestCase):
    def setUp(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        from app.research_web.datahub.corroboration import Origin, compare_daily

        self.compare = compare_daily
        self.t = datetime(2025, 1, 2, 10, tzinfo=UTC)
        self.period = self.t.date()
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
        self.origins = {}
        self.policy = Mock(return_value=True)
        self.read = Mock(return_value=True)
        self.backend = InMemoryMarketStore(emit_events=False)
        self.service = MarketStoreService(self.backend, self.read)

        def make(source):
            scope = StoreScope("alice", "personal", source, "a" * 64)
            origin = Origin(source, "2025-Q1-v1", self.t, RawOriginal(source.encode()))
            self.origins[source] = origin
            return SimpleNamespace(
                actor="alice", scope=scope, dataset=self.dataset, service=self.service
            )

        self.primary = make("wind")
        self.reference = make("baostock")
        self.seed(self.primary, "2")
        self.resolve = Mock(
            side_effect=lambda actor, scope, dataset, period, version: self.origins[scope.source]
        )

    def seed(self, reader, close):
        raw = self.origins[reader.scope.source].original
        facts = tuple(
            Fact(metric, self.period, "daily", value, self.t, self.t, "v1", raw.sha256)
            for metric, value in (("close", close), ("open", "1"))
        )
        self.backend.commit_batch(reader.scope, self.dataset, Batch(facts, (raw,)))

    def run_check(self):
        return self.compare(
            self.primary,
            self.reference,
            target_period=self.period,
            resolve=self.resolve,
            authorize=self.policy,
        )

    def test_numeric_match_binds_exact_fact_and_original(self):
        self.seed(self.reference, "2.0")
        result = self.run_check()
        self.assertEqual(result.conflicts, ())
        self.assertNotEqual(result.reference_version, result.version)
        self.assertEqual(self.resolve.call_args_list[0].args[-1], result.version)
        self.assertEqual(self.resolve.call_args_list[1].args[-1], result.reference_version)
        self.assertEqual(result.capture_ref, self.origins["wind"].original.sha256)
        self.assertEqual(self.read.call_count, 2)

    def test_conflict_only_lists_affected_metric(self):
        self.seed(self.reference, "2.01")
        self.assertEqual(self.run_check().conflicts, ("close",))

    def test_no_evidence_or_wrong_origin_is_not_a_match(self):
        from dataclasses import replace

        with self.assertRaises(MarketStoreError):
            self.run_check()
        self.seed(self.reference, "2")
        original = self.origins["baostock"]
        for changes in (
            {"upstream": "Wind "},
            {"upstream": "unknown"},
            {"revision": "v2"},
            {"original": RawOriginal(b"other")},
            {"captured_at": self.t.replace(hour=11)},
        ):
            self.origins["baostock"] = replace(original, **changes)
            with self.subTest(changes=changes), self.assertRaises(MarketStoreError):
                self.run_check()

    def test_non_numeric_never_matches(self):
        self.seed(self.reference, "true")
        with self.assertRaises(MarketStoreError):
            self.run_check()

    def test_wrong_actor_and_units_denied_before_io(self):
        from dataclasses import replace

        self.reference.actor = "bob"
        with self.assertRaises(MarketStoreError):
            self.run_check()
        self.reference.actor = "alice"
        self.reference.dataset = replace(self.dataset, units="USD")
        with self.assertRaises(MarketStoreError):
            self.run_check()
        self.read.assert_not_called()

    def test_resolver_failure_does_not_disclose_payload(self):
        self.resolve.side_effect = RuntimeError("private detail")
        with self.assertRaisesRegex(MarketStoreError, "^missing_origin$"):
            self.run_check()

    def test_revocation_and_cancellation(self):
        from app.research_web.market_store import MarketStoreCancelled, operation_context

        self.seed(self.reference, "2")
        self.policy.side_effect = [True, True, True, False]
        with self.assertRaisesRegex(MarketStoreError, "warehouse_access_denied"):
            self.run_check()
        with operation_context() as op:
            op.cancel()
            with self.assertRaises(MarketStoreCancelled):
                self.run_check()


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
                    binding = fixture.bridge.binding(as_of, "wind", "a" * 64)

                    def revoke(_batch):
                        fixture.allowed = False
                        return {}

                    fixture.bridge.binding = lambda *_: replace(binding, source_metadata=revoke)
                    with self.assertRaises(StoreError) as denied:
                        await hub.query(sid, "revoked-during-read", as_of)
                    self.assertEqual(denied.exception.code, "warehouse_read_rejected")
                    self.assertFalse(fixture.allowed)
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


DAILY = "independent-daily-numeric-v1"
BAR = "daily-bar-projected-v1"
T = datetime(2026, 1, 5, 10, tzinfo=UTC)


def setup_read(
    rule=DAILY,
    *,
    value="1",
    metrics=None,
    frequency="daily",
    bad_semantics=False,
    source="akshare",
    **changes,
):
    raw = RawOriginal(b"offline")
    scope = StoreScope("ann", "personal-research-v1", source, "a" * 64)
    dataset = DatasetIdentity(
        "market_bars",
        "000001.SZ",
        "CN",
        frequency,
        "CNY",
        "none",
        "raw",
        "b" * 64,
        metrics or (BAR_METRICS[:-1] if rule == BAR else ("open", "close")),
    )
    if rule == BAR:
        full = replace(
            dataset,
            units="OHLC:CNY/share;volume:share;turnover:CNY",
            metrics=BAR_METRICS,
            semantic_digest=SEMANTICS,
        )
        dataset = replace(
            full,
            metrics=dataset.metrics,
            semantic_digest="b" * 64 if bad_semantics else digest(canonical([BAR, full.key])),
        )
    capture = "c" * 64 if rule == BAR else raw.sha256
    facts = tuple(
        Fact(m, T.date(), frequency, value, T, T, capture if rule == BAR else "v1", raw.sha256)
        for m in dataset.metrics
    )
    backend = InMemoryMarketStore(emit_events=False)
    backend.commit_batch(scope, dataset, Batch(facts, (raw,)))
    backend.read_range = Mock(wraps=backend.read_range)
    policy = Mock(return_value=True)

    def lookup(key, cutoff):
        ref = (
            digest(canonical([rule, key.version, capture, T.isoformat(), ()]))
            if rule == BAR
            else "d" * 64
        )
        return replace(ReadinessEvidence(key, T, capture, T, ref, rule, True), **changes)

    reader = ReadinessReader(MarketStoreService(backend, policy), Mock(side_effect=lookup))
    return (
        {
            "actor": "ann",
            "scope": scope,
            "source_id": scope.source,
            "dataset": dataset,
            "target_period": T.date(),
            "as_of": T,
            "reader": reader,
        },
        backend,
        policy,
    )


@pytest.mark.parametrize("rule", [DAILY, BAR])
def test_real_read_and_automation(rule):
    args, backend, _ = setup_read(rule)
    result = check_readiness(**args, deadline=T, query_readiness=query_readiness)
    assert result.status == "ready" and result.fact_id
    backend.read_range.assert_called_once()
    args["reader"].lookup.assert_called_once()


@pytest.mark.parametrize(
    ("rule", "change"),
    [
        (DAILY, {"capture_ref": "f" * 64}),
        (DAILY, {"value": "true"}),
        (DAILY, {"frequency": "weekly"}),
        (DAILY, {"validation_ref": "opaque"}),
        (DAILY, {"validation_ref": RawOriginal(b"offline").sha256}),
        (BAR, {"capture_ref": "e" * 64}),
        (BAR, {"validation_ref": "e" * 64}),
        (BAR, {"metrics": ("close",)}),
        (BAR, {"value": "-1"}),
        (BAR, {"bad_semantics": True}),
        (BAR, {"captured_at": T - timedelta(seconds=1)}),
        (BAR, {"ruleset": "dq-v1"}),
        (BAR, {"value": '"1"'}),
    ],
)
def test_unbound_receipts_block_before_automation(rule, change):
    args, _, _ = setup_read(rule, **change)
    assert query_readiness(**args) == ReadinessResult("blocked", "invalid_validation")
    decision = check_readiness(**args, deadline=T, query_readiness=query_readiness)
    assert decision.status == "blocked" and not decision.fact_id and not decision.evidence_refs


def test_future_verdict_is_not_inspected():
    args, _, _ = setup_read(BAR, validated_at=T + timedelta(seconds=1), validation_ref="unseen")
    assert query_readiness(**args) == ReadinessResult("pending", "awaiting_validation", T)


def test_final_authorization_precedes_verification():
    args, _, policy = setup_read(BAR, validation_ref="untrusted")
    policy.side_effect = [True, True, False]
    assert query_readiness(**args) == ReadinessResult("blocked", "access_denied")


def test_other_host_contract_keeps_opaque_references():
    args, _, _ = setup_read(
        "dq-v1", value="false", capture_ref="capture", validation_ref="verified"
    )
    assert query_readiness(**args).status == "ready"


def test_required_rule_rejects_downgrade():
    args, _, _ = setup_read("dq-v1")
    args["reader"] = replace(args["reader"], required_ruleset=DAILY)
    assert query_readiness(**args) == ReadinessResult("blocked", "invalid_validation")


def test_auto_with_trailing_space_denied_before_read():
    args, backend, _ = setup_read(source="AUTO ")
    assert query_readiness(**args) == ReadinessResult("blocked", "source_mismatch")
    backend.read_range.assert_not_called()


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


def test_warehouse_bridge_wires_recorded_facts_provenance_and_pit_isolation():
    from app.research_web.datahub.warehouse import WarehouseBinding, WarehouseBridge

    scope = StoreScope("alice", "personal", "wind", "c" * 64)
    dataset = DatasetIdentity(
        "market_bars",
        "600519.SH",
        "CN",
        "daily",
        "CNY",
        "none",
        "raw",
        "d" * 64,
        ("close",),
    )
    backend = InMemoryMarketStore(emit_events=False)
    allowed = {"read": True, "export": True}
    service = MarketStoreService(
        backend,
        lambda actor, req, action: actor == "alice" and req == scope and allowed.get(action, True),
    )
    raw_v1 = RawOriginal(b'{"close": 100.0}')
    raw_v2 = RawOriginal(b'{"close": 105.0}')
    t1 = datetime(2026, 1, 2, 9, 0, tzinfo=UTC)
    t2 = datetime(2026, 1, 2, 12, 0, tzinfo=UTC)
    f_v1 = Fact("close", date(2026, 1, 2), "2026-01-02", "100.0", t1, t1, "rev1", raw_v1.sha256)
    f_v2 = Fact("close", date(2026, 1, 2), "2026-01-02", "105.0", t1, t2, "rev2", raw_v2.sha256)
    service.commit_batch("alice", scope, dataset, Batch((f_v1,), (raw_v1,)))
    service.commit_batch("alice", scope, dataset, Batch((f_v2,), (raw_v2,)))

    binding = WarehouseBinding(
        actor="alice",
        scope=scope,
        dataset=dataset,
        expected_dates=(date(2026, 1, 2),),
        normalize=lambda *_args: None,
    )
    bridge = WarehouseBridge(service, lambda *_args: binding)

    # 1. PIT query at t1 carries RecordedFacts provenance with ONLY rev1 (not later-ingested rev2)
    q_t1 = BusinessQuery(
        capability="market_bars",
        parameters={"asset": "600519.SH", "start_date": "2026-01-02", "end_date": "2026-01-02"},
        as_of=t1,
    )
    hit_t1 = bridge.read(q_t1, "wind", "c" * 64)
    assert hit_t1 is not None
    rec_meta = hit_t1.metadata["recorded_facts"]
    assert rec_meta["engine"] == "recorded_facts_v1"
    assert rec_meta["verified_periods"] == ["2026-01-02"]
    assert rec_meta["verified_fact_count"] == 1
    assert rec_meta["fact_identities"] == [f_v1.identity]
    assert rec_meta["latest_ingested_at"] == t1.isoformat()
    assert rec_meta["dataset_version"] == service.version("alice", scope, dataset)

    # 2. Direct single-period read_recorded_facts sees rev2 at t2 and denies when grant revoked
    rr_t2 = bridge.read_recorded_facts(q_t1, "wind", "c" * 64, as_of=t2)
    assert rr_t2 is not None and rr_t2.facts == (f_v2,)

    allowed["read"] = False
    with pytest.raises(MarketStoreError, match="warehouse_access_denied"):
        bridge.read_recorded_facts(q_t1, "wind", "c" * 64, as_of=t2)
