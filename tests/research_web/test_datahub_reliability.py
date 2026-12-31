"""Deterministic runtime fallback and backward-compatible query contracts."""

import asyncio
import hashlib
import json
import tempfile
import unittest
from concurrent.futures import Future
from pathlib import Path
from unittest.mock import patch

from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.providers import ProviderError, Result


class QueryPolicyTests(unittest.TestCase):
    def test_default_policy_preserves_existing_business_fingerprint(self):
        query = BusinessQuery(capability="market_bars", parameters={"asset": "000001.SZ"})
        legacy = {
            "capability": "market_bars",
            "source": "auto",
            "allow_fallback": False,
            "parameters": {"asset": "000001.SZ"},
        }
        expected = hashlib.sha256(
            json.dumps(["business-1.0.0", legacy], sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()
        self.assertEqual(query.fingerprint(), expected)

    def test_display_policy_changes_fingerprint_and_cannot_relax_research(self):
        query = BusinessQuery(capability="financials", purpose="display", quality="allow_stale")
        self.assertEqual(query.purpose, "display")
        self.assertNotEqual(
            query.fingerprint(), BusinessQuery(capability="financials").fingerprint()
        )
        with self.assertRaises(ValueError):
            BusinessQuery(capability="financials", purpose="backtest", quality="allow_stale")


class ExecutionTests(unittest.IsolatedAsyncioTestCase):
    async def test_openbb_capacity_is_a_structured_failure(self):
        from app.research_web.datahub.reliability import execute

        async def fetch(source):
            raise ProviderError("datahub_busy")

        result, source = await execute(
            resolve=lambda excluded: "openbb", fetch=fetch, source_id=str, allow_fallback=False
        )
        self.assertEqual(source, "openbb")
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.limitations, ["datahub_busy"])
        self.assertEqual(len(result.attempted_sources), 1)

    async def test_repeated_close_cancellation_waits_before_draining_other_owners(self):
        from types import SimpleNamespace

        from app.research_web.datahub import DataHub
        from app.research_web.store import Store

        entered, release = asyncio.Event(), asyncio.Event()
        calls = []

        async def sdk(_sources):
            entered.set()
            await release.wait()

        async def wind():
            calls.append("wind_api")

        async def storage():
            calls.append("storage")

        with tempfile.TemporaryDirectory() as root:
            hub = DataHub(Store(Path(root)))
            hub.storage_runner = SimpleNamespace(close=storage)
            with (
                patch("app.research_web.datahub.worker_activity.drain_sources", sdk),
                patch("app.research_web.datahub.providers_wind_api.wait_for_idle", wind),
            ):
                closing = asyncio.create_task(hub.close())
                await entered.wait()
                for _ in range(2):
                    closing.cancel()
                    await asyncio.sleep(0)
                self.assertFalse(closing.done())
                self.assertEqual(calls, [])
                release.set()
                with self.assertRaises(asyncio.CancelledError):
                    await closing
            self.assertEqual(calls, ["wind_api", "storage"])

    async def test_close_drains_independent_resources_even_when_sdk_witness_fails(self):
        from types import SimpleNamespace

        from app.research_web.datahub import DataHub
        from app.research_web.store import Store

        calls = []

        async def sdk(sources):
            calls.append(("sdk", tuple(sources)))
            raise ProviderError("provider_cleanup_unconfirmed")

        async def wind():
            calls.append(("wind_api",))

        async def storage():
            calls.append(("storage",))

        with tempfile.TemporaryDirectory() as root:
            hub = DataHub(Store(Path(root)))
            hub.storage_runner = SimpleNamespace(close=storage)
            with (
                patch("app.research_web.datahub.worker_activity.drain_sources", sdk),
                patch("app.research_web.datahub.providers_wind_api.wait_for_idle", wind),
                self.assertRaisesRegex(ProviderError, "provider_cleanup_unconfirmed"),
            ):
                await hub.close()
        self.assertEqual(len([call for call in calls if call[0] == "sdk"]), 5)
        self.assertIn(("wind_api",), calls)
        self.assertIn(("storage",), calls)

    async def test_deadline_drains_storage_without_turning_into_user_cancel(self):
        import time

        from app.research_web.datahub.reliability import execute
        from app.research_web.datahub.storage_activity import StorageRunner

        runner = StorageRunner()

        async def fetch(_candidate):
            await runner.run(time.sleep, 0.04)
            return Result(status="complete")

        try:
            result, _ = await execute(
                resolve=lambda _: "one", fetch=fetch, source_id=lambda value: value, budget=0.005
            )
            self.assertEqual(result.status, "failed")
            self.assertEqual(result.limitations, ["deadline"])
            self.assertFalse(runner.active)
        finally:
            await runner.close()

    async def test_shared_deadline_bounds_all_attempts(self):
        from app.research_web.datahub.reliability import execute

        calls = []

        async def fetch(candidate):
            calls.append(candidate)
            await asyncio.sleep(0.1)
            return Result(status="complete")

        result, _ = await execute(
            resolve=lambda _: "one", fetch=fetch, source_id=lambda value: value, budget=0.01
        )
        self.assertEqual(result.status, "failed")
        self.assertEqual(result.limitations, ["deadline"])
        self.assertEqual(calls, ["one"])

    async def test_failed_result_switches_source_and_keeps_audit(self):
        from app.research_web.datahub.reliability import execute

        called = []

        async def fetch(candidate):
            called.append(candidate)
            return (
                Result(status="failed", limitations=["vendor_unreachable"])
                if candidate == "one"
                else Result(status="complete", rows=[{"value": 1}])
            )

        def resolve(excluded):
            return next((s for s in ["one", "two"] if s not in excluded), None)

        result, selected = await execute(
            resolve=resolve, fetch=fetch, source_id=lambda value: value
        )
        self.assertEqual(called, ["one", "two"])
        self.assertEqual(selected, "two")
        self.assertEqual(result.status, "complete")
        self.assertEqual([a["source"] for a in result.attempted_sources], called)

    async def test_cancellation_and_sensitive_failure_never_trigger_retry(self):
        from app.research_web.datahub.reliability import execute

        for failure in [asyncio.CancelledError(), ProviderError("credential_reflected")]:
            calls = []

            async def fetch(candidate, calls=calls, failure=failure):
                calls.append(candidate)
                raise failure

            with self.assertRaises(type(failure)):
                await execute(resolve=lambda _: "one", fetch=fetch, source_id=lambda value: value)
            self.assertEqual(calls, ["one"])

    async def test_empty_is_a_valid_terminal_result(self):
        from app.research_web.datahub.reliability import execute

        calls = []

        async def fetch(candidate):
            calls.append(candidate)
            return Result(status="empty", pagination_complete=True)

        result, _ = await execute(
            resolve=lambda _: "one", fetch=fetch, source_id=lambda value: value
        )
        self.assertEqual(result.status, "empty")
        self.assertEqual(calls, ["one"])

    async def test_no_reissue_when_resolver_returns_an_exhausted_source(self):
        from app.research_web.datahub.reliability import execute

        calls = []

        async def fetch(candidate):
            calls.append(candidate)
            return Result(status="failed", limitations=["provider_busy"])

        result, _ = await execute(
            resolve=lambda _: "one", fetch=fetch, source_id=lambda value: value
        )
        self.assertEqual(calls, ["one"])
        self.assertEqual(result.status, "failed")


class HealthTests(unittest.TestCase):
    def test_late_completion_cannot_recover_open_circuit_or_steal_probe(self):
        from app.research_web.datahub.reliability import CircuitBreaker

        now = [0.0]
        health = CircuitBreaker(clock=lambda: now[0], threshold=1, cooldown=10)
        key = ("fixture", "financials", "config")
        late = health.begin(key)
        health.record(key, accepted=False, code="provider_timeout", epoch=health.begin(key))
        now[0] = 11
        probe = health.begin(key)
        health.record(key, accepted=True, code=None, epoch=late)
        self.assertFalse(health.available(key))
        with self.assertRaisesRegex(ProviderError, "provider_busy"):
            health.begin(key)
        health.record(key, accepted=False, code=None, epoch=probe)
        self.assertFalse(health.available(key))
        now[0] = 22
        health.record(key, accepted=True, code=None, epoch=health.begin(key))
        self.assertTrue(health.available(key))
        self.assertFalse(health.snapshot()[0]["probing"])

    def test_full_table_preserves_active_probe_and_allows_other_capabilities(self):
        from app.research_web.datahub.reliability import CircuitBreaker

        now = [0.0]
        health = CircuitBreaker(clock=lambda: now[0], threshold=1, cooldown=10)
        key = ("fixture", "financials", "config")
        other = ("fixture", "market_bars", "config")
        with patch("app.research_web.datahub.reliability.HEALTH_LIMIT", 1):
            health.record(key, accepted=False, code="provider_timeout")
            now[0] = 11
            probe = health.begin(key)
            health.record(other, accepted=True, code=None, epoch=health.begin(other))
            self.assertFalse(health.available(key))
            self.assertEqual(len(health.snapshot()), 1)
            health.record(key, accepted=True, code=None, epoch=probe)
            health.record(other, accepted=False, code="provider_timeout")
            self.assertFalse(health.available(other))

    def test_circuit_is_configuration_scoped_and_recovers_after_cooldown(self):
        from app.research_web.datahub.reliability import CircuitBreaker

        now = [0.0]
        health = CircuitBreaker(clock=lambda: now[0], threshold=2, cooldown=10)
        key = ("source", "market_bars", "config-1")
        health.record(key, accepted=False, code="vendor_unreachable")
        self.assertTrue(health.available(key))
        health.record(key, accepted=False, code="vendor_unreachable")
        self.assertFalse(health.available(key))
        self.assertTrue(health.available(("source", "market_bars", "config-2")))
        now[0] = 11
        self.assertTrue(health.available(key))
        health.record(key, accepted=True, code=None)
        self.assertEqual(health.snapshot()[0]["failures"], 0)


class WorkerWitnessTests(unittest.IsolatedAsyncioTestCase):
    async def test_akshare_and_wind_workers_remain_active_until_real_completion(self):
        from app.research_web.datahub import worker_activity

        for source in ("akshare", "wind"):
            future = Future()
            with patch.object(
                worker_activity, "source_futures", lambda _, future=future: (future,)
            ):
                task = asyncio.create_task(worker_activity.drain_sources({source}))
                await asyncio.sleep(0)
                self.assertFalse(task.done())
                task.cancel()
                await asyncio.sleep(0)
                task.cancel()
                await asyncio.sleep(0)
                self.assertFalse(task.done())
                future.set_result(None)
                await task

    async def test_cleanup_uncertainty_is_not_reported_as_idle(self):
        from app.research_web.datahub import providers_wind, worker_activity

        with patch.object(providers_wind, "_WIND_POISONED", True), self.assertRaises(ProviderError):
            worker_activity.active_futures()


class DataHubExecutionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        from app.research_web.datahub import DataHub
        from app.research_web.datahub.broker import Resolution
        from app.research_web.store import Store, StoreError

        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = Store(Path(self.directory.name))
        self.sid = self.store.create("claw", "runtime execution")["id"]
        self.hub = DataHub(self.store)
        self.hub.source_configuration_digest = lambda _: "a" * 64
        self.hub._latest_probes = lambda: {"wind": {"health": "healthy"}}

        def authorize(sid, query, **kwargs):
            excluded = kwargs.get("excluded_sources", frozenset())
            candidates = [query.source] if query.source != "auto" else ["tinysoft", "wind"]
            for source in candidates:
                if source not in excluded:
                    return Resolution(
                        source,
                        query.model_copy(update={"source": source}),
                        [{"source": source, "status": "selected", "reason": None}],
                    )
            raise StoreError("没有可用来源", "data_capability_unavailable", 503)

        self.hub._authorize_query = authorize

    async def asyncTearDown(self):
        await self.hub.close()

    async def test_probe_rejects_partial_missing_and_changed_configuration(self):
        from app.research_web.datahub.reliability import CircuitBreaker
        from app.research_web.store import StoreError

        now = [0.0]
        health = self.hub.runtime_health = CircuitBreaker(
            clock=lambda: now[0], threshold=1, cooldown=10
        )
        key = ("tinysoft", "financials", "a" * 64)
        health.record(key, accepted=False, code="provider_timeout")
        query = BusinessQuery(capability="financials", source="tinysoft", refresh=True)
        initial = self.hub._authorize_query(self.sid, query)
        rows = [{"metric": 1}]
        for result in (
            Result(status="partial", rows=rows),
            Result(status="complete", rows=rows, missing=["field"]),
        ):
            now[0] += 11
            with patch("app.research_web.datahub.providers.fetch", return_value=result):
                await self.hub._execute_business(self.sid, result.status, query, initial)
            self.assertFalse(health.available(key))

        async def changed(*args, **kwargs):
            self.hub.source_configuration_digest = lambda _: "b" * 64
            return Result(status="complete", rows=rows)

        now[0] += 11
        with (
            patch("app.research_web.datahub.providers.fetch", changed),
            self.assertRaises(StoreError) as error,
        ):
            await self.hub._execute_business(self.sid, "changed", query, initial)
        self.assertEqual(error.exception.code, "data_source_authorization_changed")
        self.assertFalse(health.available(key))
        self.assertTrue(health.available(("tinysoft", "financials", "b" * 64)))

    async def test_recovery_allows_one_probe_and_requires_complete_rows(self):
        from app.research_web.datahub.reliability import CircuitBreaker

        now = [0.0]
        health = self.hub.runtime_health = CircuitBreaker(
            clock=lambda: now[0], threshold=1, cooldown=10
        )
        key = ("tinysoft", "market_bars", "a" * 64)
        health.record(key, accepted=False, code="provider_timeout")
        now[0] = 11
        entered, release = asyncio.Event(), asyncio.Event()
        calls = []

        async def fetch(query, **_kwargs):
            calls.append(query.source)
            if len(calls) == 1:
                entered.set()
                await release.wait()
                return Result(status="empty")
            return Result(status="complete", rows=[{"date": "2026-01-02", "close": 1}])

        def request(call_id, asset):
            query = BusinessQuery(
                capability="market_bars",
                refresh=True,
                parameters={
                    "asset": asset,
                    "asset_type": "stock",
                    "frequency": "1d",
                    "adjustment": "none",
                },
            )
            return self.hub.query(self.sid, call_id, query)

        with patch("app.research_web.datahub.providers.fetch", fetch):
            first = asyncio.create_task(request("trial", "000001.SZ"))
            try:
                await asyncio.wait_for(entered.wait(), timeout=2)
                other = await request("concurrent", "000002.SZ")
            finally:
                release.set()
                await first
            self.assertEqual(other["provider"], "wind")
            self.assertFalse(health.available(key))
            now[0] = 22
            recovered = await request("recovered", "000003.SZ")
            self.assertEqual(recovered["provider"], "tinysoft")
            self.assertEqual(calls, ["tinysoft", "wind", "tinysoft"])
            self.assertTrue(health.available(key))
            self.assertEqual(
                next(s for s in health.snapshot() if s["source"] == "tinysoft")["failures"], 0
            )

    def _expired_probe(self):
        from app.research_web.datahub.reliability import CircuitBreaker

        now = [0.0]
        health = self.hub.runtime_health = CircuitBreaker(
            clock=lambda: now[0], threshold=1, cooldown=10
        )
        key = ("tinysoft", "financials", "a" * 64)
        health.record(key, accepted=False, code="provider_timeout")
        now[0] = 11
        query = BusinessQuery(capability="financials", source="tinysoft", refresh=True)
        return health, key, query, self.hub._authorize_query(self.sid, query)

    async def test_probe_cannot_swallow_cancellation(self):
        health, key, query, initial = self._expired_probe()
        entered = asyncio.Event()

        async def fetch(*args, **kwargs):
            entered.set()
            try:
                await asyncio.Future()
            except asyncio.CancelledError:
                return Result(status="complete", rows=[{"metric": 1}])

        with patch("app.research_web.datahub.providers.fetch", fetch):
            task = asyncio.create_task(
                self.hub._execute_business(self.sid, "cancel", query, initial)
            )
            await asyncio.wait_for(entered.wait(), 2)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertFalse(health.available(key))

    async def test_deadline_before_dispatch_preserves_expired_probe(self):
        health, key, query, initial = self._expired_probe()
        before = health.snapshot()
        self.hub.query_deadlines[self.sid, "predispatch"] = 101.0
        with patch("app.research_web.datahub.time") as clock:
            clock.monotonic.return_value = 100.0

            def slow_digest(source):
                clock.monotonic.return_value = 102.0
                return key[2]

            self.hub.source_configuration_digest = slow_digest
            with patch.object(self.hub, "_fetch_with_execution_health") as fetch:
                result, _ = await self.hub._execute_business(
                    self.sid, "predispatch", query, initial
                )
            fetch.assert_not_called()
        self.assertEqual(result.status, "failed")
        self.assertEqual(health.snapshot(), before)
        self.assertTrue(health.available(key))

    async def test_probe_rejects_late_complete_result(self):
        health, key, query, initial = self._expired_probe()
        self.hub.query_deadlines[self.sid, "late"] = 101.0
        with patch("app.research_web.datahub.time") as clock:
            clock.monotonic.return_value = 100.0

            async def fetch(*args, **kwargs):
                clock.monotonic.return_value = 102.0
                return Result(status="complete", rows=[{"metric": 1}])

            with patch("app.research_web.datahub.providers.fetch", fetch):
                result, _ = await self.hub._execute_business(self.sid, "late", query, initial)
        self.assertEqual(result.status, "failed")
        self.assertFalse(health.available(key))
        self.assertEqual(health.snapshot()[0]["last_failure_code"], "deadline")

    async def test_probe_deadline_includes_final_configuration_read(self):
        health, key, query, initial = self._expired_probe()
        self.hub.query_deadlines[self.sid, "config"] = 101.0
        with patch("app.research_web.datahub.time") as clock:
            clock.monotonic.return_value = 100.0

            def slow_digest(source):
                clock.monotonic.return_value = 102.0
                return "a" * 64

            async def fetch(*args, **kwargs):
                self.hub.source_configuration_digest = slow_digest
                return Result(status="complete", rows=[{"metric": 1}])

            with patch.object(self.hub, "_fetch_with_execution_health", fetch):
                result, _ = await self.hub._execute_business(self.sid, "config", query, initial)
        self.assertFalse(health.available(key))
        self.assertEqual(result.status, "failed")
        self.assertEqual(health.snapshot()[0]["last_failure_code"], "deadline")

    async def test_probe_deadline_includes_outer_authorization(self):
        health, key, query, initial = self._expired_probe()
        self.hub.query_deadlines[self.sid, "outer"] = 101.0
        with patch("app.research_web.datahub.time") as clock:
            clock.monotonic.return_value = 100.0
            reads = []

            def digest(source):
                reads.append(source)
                if len(reads) == 2:
                    clock.monotonic.return_value = 102.0
                return "a" * 64

            async def fetch(*args, **kwargs):
                self.hub.source_configuration_digest = digest
                return Result(status="complete", rows=[{"metric": 1}])

            with patch.object(self.hub, "_fetch_with_execution_health", fetch):
                result, _ = await self.hub._execute_business(self.sid, "outer", query, initial)
        self.assertEqual(reads, ["tinysoft", "tinysoft"])
        self.assertFalse(health.available(key))
        self.assertEqual(result.status, "failed")
        self.assertEqual(health.snapshot()[0]["last_failure_code"], "deadline")

    async def test_gap_returned_failures_open_circuit(self):
        day = "2025-01-02"
        query = BusinessQuery(capability="financials")
        key = ("tinysoft", "financials", "a" * 64)
        reply = Result(status="failed", limitations=["vendor_unreachable"])
        with patch("app.research_web.datahub.providers.fetch", return_value=reply) as fetch:
            for attempt in range(4):
                result = await self.hub._stitch_local_gaps(
                    self.sid,
                    f"gap-{attempt}",
                    query,
                    Result(status="partial", provider_id="tinysoft"),
                    ((day, day),),
                    missing_dates=(day,),
                )
                self.assertIsNone(result)
        state = self.hub.runtime_health.snapshot()[0]
        self.assertEqual(state["failures"], 3)
        self.assertEqual(state["last_failure_code"], "vendor_unreachable")
        self.assertFalse(self.hub.runtime_health.available(key))
        self.assertEqual(fetch.await_count, 3)

    async def test_gap_probe_requires_exact_dates_and_source(self):
        from app.research_web.datahub.reliability import CircuitBreaker

        first, last = "2025-01-02", "2025-01-03"
        query = BusinessQuery(capability="financials")
        key = ("tinysoft", "financials", "a" * 64)
        for source, dates, valid in (
            ("wind", (first, last), False),
            ("tinysoft", (first,), False),
            ("tinysoft", (first, first, last), False),
            ("tinysoft", (first, last), True),
        ):
            with self.subTest(source=source, dates=dates):
                now = [0.0]
                health = self.hub.runtime_health = CircuitBreaker(
                    clock=lambda now=now: now[0], threshold=1, cooldown=10
                )
                health.record(key, accepted=False, code="provider_timeout")
                now[0] = 11
                reply = Result(
                    status="complete", provider_id=source, rows=[{"date": d} for d in dates]
                )
                with patch("app.research_web.datahub.providers.fetch", return_value=reply) as fetch:
                    result = await self.hub._stitch_local_gaps(
                        self.sid,
                        "trial",
                        query,
                        Result(status="partial", provider_id="tinysoft"),
                        ((first, last),),
                        missing_dates=(first, last),
                    )
                fetch.assert_awaited_once()
                self.assertEqual(result is not None, valid)
                self.assertEqual(health.available(key), valid)
                self.assertFalse(health.snapshot()[0]["probing"])

    async def test_gap_cancel_drains_and_reports_parent_commits(self):
        from types import SimpleNamespace

        first, last = "2025-01-02", "2025-01-06"
        version = "b" * 64
        query = BusinessQuery(capability="financials")
        entered, draining, release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        touched = set()

        async def drain(sources):
            touched.update(sources)
            draining.set()
            await release.wait()

        async def fetch(request, **kwargs):
            if request.parameters["start_date"] == first:
                return Result(status="complete", rows=[{"date": first}])
            entered.set()
            await asyncio.Event().wait()

        async def run(fn, *args):
            return fn(*args)

        async def read(sid, query, resolution, *, call_id, **kwargs):
            self.hub.warehouse = SimpleNamespace(
                missing_queries=lambda q, *_: [q],
                ingest=lambda *_: version,
                read=lambda *_: Result(status="complete", rows=[{"date": first}]),
            )
            return (
                await self.hub._stitch_local_gaps(
                    sid,
                    call_id,
                    query,
                    Result(status="partial", provider_id="tinysoft"),
                    ((first, first), (last, last)),
                    missing_dates=(first, last),
                ),
                resolution,
            )

        with (
            patch.object(self.hub, "warehouse", None),
            patch.object(self.hub, "_local_store_read", read),
            patch.object(self.hub, "_storage", return_value=SimpleNamespace(run=run)),
            patch("app.research_web.datahub.providers.fetch", fetch),
            patch("app.research_web.datahub.worker_activity.drain_sources", drain),
        ):
            task = asyncio.create_task(self.hub._query(self.sid, "parent", query))
            try:
                await asyncio.wait_for(entered.wait(), 3)
                task.cancel()
                await asyncio.wait_for(draining.wait(), 3)
                self.assertFalse(task.done())
            finally:
                release.set()
                if not draining.is_set():
                    task.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await task
        receipt = self.hub.snapshots.receipt(self.sid, "parent")
        self.assertEqual(receipt["status"], "cancelled")
        self.assertIn("tinysoft", touched)
        self.assertEqual(receipt["warehouse_versions"], [version])
        self.assertTrue(receipt["warehouse_committed"])
        self.assertFalse(self.hub.execution_sources)
        self.assertFalse(self.hub.execution_commits)

    async def test_gap_cancellation_inherits_parent_deadline(self):
        query = BusinessQuery(capability="financials", source="auto")
        dates = ("2025-01-02", "2025-01-06", "2025-01-09")
        calls = []
        self.hub.query_deadlines[self.sid, "parent"] = 101.0
        with patch("app.research_web.datahub.time") as clock:
            clock.monotonic.return_value = 100.0

            async def fetch(request, **kwargs):
                calls.append(
                    (request.source, request.allow_fallback, request.parameters["start_date"])
                )
                if len(calls) == 1:
                    clock.monotonic.return_value = 100.5
                    return Result(status="complete", rows=[{"date": dates[0], "metric": 1}])
                clock.monotonic.return_value = 102.0
                raise asyncio.CancelledError

            with (
                patch("app.research_web.datahub.providers.fetch", fetch),
                self.assertRaises(asyncio.CancelledError),
            ):
                await self.hub._stitch_local_gaps(
                    self.sid,
                    "parent",
                    query,
                    Result(status="partial", provider_id="tinysoft"),
                    tuple((day, day) for day in dates),
                    missing_dates=dates,
                )
        self.assertEqual(calls, [("tinysoft", False, day) for day in dates[:2]])
        state = self.hub.runtime_health.snapshot()[0]
        self.assertEqual(state["last_failure_code"], "deadline")
        self.assertEqual(state["failures"], 1)

    async def test_raised_timeout_and_cancelled_probe_keep_fixed_source_paused(self):
        from app.research_web.datahub.reliability import CircuitBreaker
        from app.research_web.store import StoreError

        now = [0.0]
        health = self.hub.runtime_health = CircuitBreaker(
            clock=lambda: now[0], threshold=1, cooldown=10
        )
        key = ("tinysoft", "financials", "a" * 64)
        query = BusinessQuery(capability="financials", source="tinysoft", refresh=True)
        calls = []

        async def fetch(request, **_kwargs):
            calls.append(request.source)
            if len(calls) == 1:
                raise ProviderError("provider_timeout")
            raise asyncio.CancelledError

        with patch("app.research_web.datahub.providers.fetch", fetch):
            first = await self.hub.query(self.sid, "timeout", query)
            self.assertEqual(first["status"], "failed")
            self.assertFalse(health.available(key))
            with self.assertRaises(StoreError) as blocked:
                await self.hub.query(self.sid, "blocked", query)
            self.assertEqual(blocked.exception.code, "data_capability_unavailable")
            now[0] = 11
            initial = self.hub._authorize_query(self.sid, query)
            with self.assertRaises(asyncio.CancelledError):
                await self.hub._execute_business(self.sid, "cancel-trial", query, initial)
            self.assertFalse(health.available(key))
            now[0] = 22
            self.assertTrue(health.available(key))
            self.assertEqual(calls, ["tinysoft", "tinysoft"])

    async def test_foreground_deadline_returns_while_storage_keeps_real_capacity(self):
        import threading
        from types import SimpleNamespace

        from app.research_web.datahub.storage_activity import StorageRunner
        from app.research_web.store import StoreError

        entered, release = threading.Event(), threading.Event()

        def slow_read(*_args):
            entered.set()
            release.wait(2)

        self.hub.warehouse = SimpleNamespace(read=slow_read)
        self.hub.storage_runner = StorageRunner()
        with (
            patch("app.research_web.datahub.TOTAL_DEADLINE", 0.01),
            self.assertRaises(StoreError) as error,
        ):
            await self.hub.query(
                self.sid, "bounded-storage", BusinessQuery(capability="market_bars", source="wind")
            )
        self.assertTrue(entered.is_set())
        self.assertEqual(error.exception.code, "data_query_deadline")
        self.assertTrue(self.hub.storage_runner.active)
        owned = self.hub.tasks[(self.sid, "bounded-storage")]
        self.assertFalse(owned.done())
        release.set()
        await asyncio.gather(owned, return_exceptions=True)
        self.assertFalse(self.hub.storage_runner.active)
        receipt = self.hub.snapshots.receipt(self.sid, "bounded-storage")
        self.assertEqual(receipt["failure_code"], "deadline")

    async def test_index_circuit_does_not_block_stock_daily_bars(self):
        calls = []

        async def fetch(query, **_kwargs):
            asset_type = query.parameters["asset_type"]
            calls.append(asset_type)
            if asset_type == "index":
                return Result(status="failed", limitations=["vendor_unreachable"])
            return Result(status="complete", rows=[{"date": "2026-11-30", "close": 1500}])

        def bars(asset, asset_type):
            return BusinessQuery(
                capability="market_bars",
                source="akshare",
                refresh=True,
                parameters={
                    "asset": asset,
                    "asset_type": asset_type,
                    "frequency": "daily",
                    "adjustment": "none",
                },
            )

        with patch("app.research_web.datahub.providers.fetch", fetch):
            for attempt in range(3):
                result = await self.hub.query(
                    self.sid, f"index-fail-{attempt}", bars("000300.SH", "index")
                )
                self.assertEqual(result["status"], "failed")
            result = await self.hub.query(self.sid, "stock-after-index", bars("600519.SH", "stock"))
        self.assertEqual(result["row_count"], 1)
        self.assertEqual(calls, ["index", "index", "index", "stock"])

    async def test_runtime_failure_uses_backup_and_preserves_idempotency(self):
        calls = []

        async def fetch(query, **_kwargs):
            calls.append(query.source)
            return (
                Result(status="failed", limitations=["vendor_unreachable"])
                if query.source == "tinysoft"
                else Result(status="complete", rows=[{"date": "2026-01-02", "close": 1}])
            )

        query = BusinessQuery(
            capability="market_bars",
            parameters={
                "asset": "000001.SZ",
                "asset_type": "stock",
                "frequency": "1d",
                "adjustment": "none",
            },
        )
        with patch("app.research_web.datahub.providers.fetch", fetch):
            result = await self.hub.query(self.sid, "fallback", query)
            repeated = await self.hub.query(self.sid, "fallback", query)
        self.assertEqual(calls, ["tinysoft", "wind"])
        self.assertEqual(result["provider"], "wind")
        self.assertTrue(result["data_success"])
        self.assertEqual(result["dataset_id"], repeated["dataset_id"])
        self.assertEqual(len(result["provider_metadata"]["execution_attempts"]), 2)

    async def test_explicit_source_and_historical_time_are_never_silently_changed(self):
        from app.research_web.store import StoreError

        calls = []

        async def fetch(query, **_kwargs):
            calls.append(query.source)
            return Result(status="failed", limitations=["vendor_unreachable"])

        with patch("app.research_web.datahub.providers.fetch", fetch):
            result = await self.hub.query(
                self.sid, "fixed", BusinessQuery(capability="financials", source="wind")
            )
            self.assertFalse(result["data_success"])
            with self.assertRaises(StoreError) as error:
                await self.hub.query(
                    self.sid,
                    "pit",
                    BusinessQuery(capability="financials", as_of="2020-01-01T00:00:00Z"),
                )
        self.assertEqual(calls, ["wind"])
        self.assertEqual(error.exception.code, "data_pit_unavailable")


class ProviderCircuitBreakerTests(unittest.TestCase):
    def test_policy_validation_rejects_invalid_thresholds(self):
        from app.research_web.datahub.reliability import ProviderCircuitBreaker

        with self.assertRaises(ValueError):
            ProviderCircuitBreaker(failure_threshold=0)
        with self.assertRaises(ValueError):
            ProviderCircuitBreaker(window_seconds=0)
        with self.assertRaises(ValueError):
            ProviderCircuitBreaker(cooldown_seconds=-1)
        with self.assertRaises(ValueError):
            ProviderCircuitBreaker(half_open_max_probes=0)
        with self.assertRaises(ValueError):
            ProviderCircuitBreaker(max_entries=0)
        breaker = ProviderCircuitBreaker()
        with self.assertRaises(ValueError):
            breaker.allow_request("   ")

    def test_sliding_window_expires_old_failures_and_trips_on_burst(self):
        from app.research_web.datahub.reliability import ProviderCircuitBreaker

        now = [0.0]
        breaker = ProviderCircuitBreaker(
            failure_threshold=3,
            window_seconds=10.0,
            cooldown_seconds=20.0,
            clock=lambda: now[0],
        )
        breaker.record_failure("tushare", "market_bars", code="provider_timeout")
        now[0] = 4.0
        breaker.record_failure("tushare", "market_bars", code="provider_timeout")
        self.assertEqual(breaker.state("tushare", "market_bars"), "closed")
        self.assertTrue(breaker.allow_request("tushare", "market_bars"))

        # Advance past first failure's window (t=0 expires at t=11 with window=10)
        now[0] = 11.0
        breaker.record_failure("tushare", "market_bars", code="vendor_unreachable")
        self.assertEqual(breaker.state("tushare", "market_bars"), "closed")
        snap = breaker.snapshot()["tushare:market_bars"]
        self.assertEqual(snap["failures_in_window"], 2)

        # One more failure within window trips the circuit to open
        now[0] = 12.0
        breaker.record_failure("tushare", "market_bars", code="vendor_unreachable")
        self.assertEqual(breaker.state("tushare", "market_bars"), "open")
        self.assertFalse(breaker.allow_request("tushare", "market_bars"))
        # Capability isolation: financials remains closed
        self.assertTrue(breaker.allow_request("tushare", "financials"))
        with self.assertRaisesRegex(ProviderError, "provider_busy"):
            breaker.acquire("tushare", "market_bars")

    def test_open_cooldown_half_open_probe_reopen_and_recovery(self):
        from app.research_web.datahub.reliability import ProviderCircuitBreaker

        now = [100.0]
        breaker = ProviderCircuitBreaker(
            failure_threshold=2,
            window_seconds=30.0,
            cooldown_seconds=15.0,
            half_open_max_probes=1,
            clock=lambda: now[0],
        )
        breaker.record_failure("tavily", code="vendor_rate_limited")
        breaker.record_failure("tavily", code="vendor_rate_limited")
        self.assertEqual(breaker.state("tavily"), "open")
        self.assertGreater(breaker.snapshot()["tavily"]["remaining_cooldown_seconds"], 0.0)

        # Cooldown elapses -> half-open admits exactly one probe
        now[0] = 115.0
        self.assertEqual(breaker.state("tavily"), "half_open")
        self.assertTrue(breaker.allow_request("tavily"))
        is_probe = breaker.acquire("tavily")
        self.assertTrue(is_probe)
        self.assertFalse(breaker.allow_request("tavily"))
        with self.assertRaisesRegex(ProviderError, "provider_busy"):
            breaker.acquire("tavily")

        # Probe fails -> reopens immediately for another cooldown
        breaker.record_failure("tavily", code="provider_timeout")
        self.assertEqual(breaker.state("tavily"), "open")
        self.assertFalse(breaker.allow_request("tavily"))

        # Next cooldown elapses -> probe succeeds -> recovered to closed
        now[0] = 130.0
        self.assertTrue(breaker.acquire("tavily"))
        breaker.record_success("tavily")
        self.assertEqual(breaker.state("tavily"), "closed")
        self.assertTrue(breaker.allow_request("tavily"))
        snap = breaker.snapshot()["tavily"]
        self.assertEqual(snap["failures_in_window"], 0)
        self.assertEqual(snap["in_flight_probes"], 0)
        self.assertIsNone(snap["last_error"])

    def test_eviction_preserves_open_circuits_and_reset_clears_state(self):
        from app.research_web.datahub.reliability import ProviderCircuitBreaker

        now = [0.0]
        breaker = ProviderCircuitBreaker(
            failure_threshold=1,
            window_seconds=60.0,
            cooldown_seconds=30.0,
            max_entries=2,
            clock=lambda: now[0],
        )
        breaker.record_failure("p1", code="provider_timeout")  # open
        now[0] = 1.0
        breaker.record_success("p2")  # closed idle
        now[0] = 2.0
        breaker.record_success("p3")  # evicts closed p2, preserves open p1
        snap = breaker.snapshot()
        self.assertIn("p1", snap)
        self.assertIn("p3", snap)
        self.assertNotIn("p2", snap)
        breaker.reset("p1")
        self.assertEqual(breaker.state("p1"), "closed")
        breaker.reset()
        self.assertEqual(breaker.snapshot(), {})

    def test_thread_safety_under_concurrent_updates(self):
        import threading

        from app.research_web.datahub.reliability import ProviderCircuitBreaker

        breaker = ProviderCircuitBreaker(failure_threshold=100, window_seconds=60.0)
        errors: list[BaseException] = []

        def worker(idx: int) -> None:
            try:
                for step in range(50):
                    if step % 2 == 0:
                        breaker.record_success(f"prov-{idx % 4}", "bars")
                    else:
                        breaker.record_failure(f"prov-{idx % 4}", "bars", code="provider_timeout")
                _ = breaker.snapshot()
            except BaseException as exc:  # noqa: BLE001
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(errors, [])
        snap = breaker.snapshot()
        total_succ = sum(v["total_successes"] for v in snap.values())
        total_fail = sum(v["total_failures"] for v in snap.values())
        self.assertEqual(total_succ, 200)
        self.assertEqual(total_fail, 200)


class DataHubHitRateTrackerTests(unittest.TestCase):
    def test_empty_snapshot_and_validation(self):
        from app.research_web.datahub.reliability import DataHubHitRateTracker

        tracker = DataHubHitRateTracker()
        snap = tracker.snapshot()
        self.assertEqual(snap["local_hits"], 0)
        self.assertEqual(snap["upstream_calls"], 0)
        self.assertEqual(snap["total_requests"], 0)
        self.assertEqual(snap["lake_hit_rate"], 0.0)
        self.assertEqual(snap["by_capability"], {})
        self.assertEqual(snap["by_source"], {})

        with self.assertRaises(ValueError):
            tracker.record_local_hit("market_bars", count=0)
        with self.assertRaises(ValueError):
            tracker.record_upstream_call("market_bars", count=-1)
        with self.assertRaises(ValueError):
            DataHubHitRateTracker(max_keys=0)

    def test_hit_rate_breakdown_by_capability_and_source(self):
        from app.research_web.datahub.reliability import DataHubHitRateTracker

        tracker = DataHubHitRateTracker()
        tracker.record_local_hit("market_bars", "workdisk_lake", count=3)
        tracker.record_upstream_call("market_bars", "tushare", count=1)
        tracker.record_upstream_call("financials", "wind", count=2)
        tracker.record_local_hit(capability="financials", source="workdisk_lake", count=2)

        snap = tracker.snapshot()
        self.assertEqual(snap["local_hits"], 5)
        self.assertEqual(snap["upstream_calls"], 3)
        self.assertEqual(snap["total_requests"], 8)
        self.assertEqual(snap["lake_hit_rate"], 0.625)

        self.assertEqual(snap["by_capability"]["market_bars"]["local_hits"], 3)
        self.assertEqual(snap["by_capability"]["market_bars"]["upstream_calls"], 1)
        self.assertEqual(snap["by_capability"]["market_bars"]["lake_hit_rate"], 0.75)
        self.assertEqual(snap["by_capability"]["financials"]["lake_hit_rate"], 0.5)

        self.assertEqual(snap["by_source"]["workdisk_lake"]["local_hits"], 5)
        self.assertEqual(snap["by_source"]["workdisk_lake"]["lake_hit_rate"], 1.0)
        self.assertEqual(snap["by_source"]["tushare"]["upstream_calls"], 1)
        self.assertEqual(snap["by_source"]["tushare"]["lake_hit_rate"], 0.0)
        self.assertEqual(snap["by_source"]["wind"]["upstream_calls"], 2)

        tracker.reset()
        self.assertEqual(tracker.snapshot()["total_requests"], 0)

    def test_thread_safe_hit_rate_counting(self):
        import threading

        from app.research_web.datahub.reliability import DataHubHitRateTracker

        tracker = DataHubHitRateTracker()

        def worker(idx: int) -> None:
            for _ in range(100):
                if idx % 2 == 0:
                    tracker.record_local_hit("market_bars", "workdisk_lake")
                else:
                    tracker.record_upstream_call("market_bars", "tushare")

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(6)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        snap = tracker.snapshot()
        self.assertEqual(snap["local_hits"], 300)
        self.assertEqual(snap["upstream_calls"], 300)
        self.assertEqual(snap["lake_hit_rate"], 0.5)


class DirectHttpProviderMigrationTests(unittest.IsolatedAsyncioTestCase):
    def test_every_direct_httpx_provider_uses_provider_http(self):
        datahub_dir = Path(__file__).resolve().parents[2] / "app" / "research_web" / "datahub"
        direct_http_files = [
            path.name
            for path in sorted(datahub_dir.glob("providers_*.py"))
            if "httpx.AsyncClient(" in path.read_text(encoding="utf-8")
        ]
        self.assertTrue(direct_http_files)
        missing = [
            name
            for name in direct_http_files
            if "provider_http" not in (datahub_dir / name).read_text(encoding="utf-8")
        ]
        self.assertEqual(missing, [])

    async def test_migrated_providers_retry_transient_503_via_provider_http(self):
        import httpx

        from app.research_web.datahub import providers_intel, providers_tushare

        tushare_attempts = 0

        def tushare_handler(_request: httpx.Request) -> httpx.Response:
            nonlocal tushare_attempts
            tushare_attempts += 1
            if tushare_attempts == 1:
                return httpx.Response(503, json={"msg": "temporary"})
            return httpx.Response(
                200,
                json={
                    "code": 0,
                    "data": {
                        "fields": ["exchange", "cal_date", "is_open"],
                        "items": [["SSE", "20250102", 1]],
                    },
                },
            )

        res = await providers_tushare.fetch(
            BusinessQuery(
                capability="trading_calendar",
                source="tushare",
                parameters={"market": "CN", "start_date": "2025-01-02", "end_date": "2025-01-02"},
            ),
            token="test-tok",
            transport=httpx.MockTransport(tushare_handler),
        )
        self.assertEqual(res.status, "complete")
        self.assertEqual(tushare_attempts, 2)

        intel_attempts = 0

        def intel_handler(_request: httpx.Request) -> httpx.Response:
            nonlocal intel_attempts
            intel_attempts += 1
            if intel_attempts == 1:
                return httpx.Response(503, json={"error": "retry"})
            return httpx.Response(200, json={"data": {"items": [{"id": "1"}]}})

        intel_res = await providers_intel.fetch(
            BusinessQuery(
                capability="external_data",
                source="ext_golddata_intel",
                parameters={"dataset": "radar"},
            ),
            transport=httpx.MockTransport(intel_handler),
        )
        self.assertEqual(intel_res.status, "snapshot")
        self.assertEqual(intel_attempts, 2)


class LiveDataHubReliabilityWiringTests(unittest.IsolatedAsyncioTestCase):
    async def test_live_hit_rate_tracker_circuit_breaker_and_reliability_route(self):
        from types import SimpleNamespace

        from fastapi.testclient import TestClient

        from app.research_web.datahub import DataHub
        from app.research_web.datahub.broker import Resolution
        from app.research_web.datahub.reliability import ProviderCircuitBreaker
        from app.research_web.main import create_app
        from app.research_web.store import Store, StoreError

        now = [100.0]

        class _FakeLocalReader:
            def __init__(self) -> None:
                self.serve = True

            def read_for_business_query(self, query, **_kwargs):
                if not self.serve:
                    return None
                return Result(
                    status="complete",
                    rows=[{"date": "2026-01-02", "close": 12.34}],
                    provider_id="baostock",
                    metadata={
                        "local_store_hit": True,
                        "local_store_sources": ["baostock"],
                    },
                )

        with tempfile.TemporaryDirectory() as root:
            store = Store(Path(root))
            sid = store.create("claw", "live-reliability")["id"]
            local_reader = _FakeLocalReader()
            hub = DataHub(
                store,
                monotonic_clock=lambda: now[0],
                local_reader=local_reader,
            )
            self.addAsyncCleanup(hub.close)
            hub.source_configuration_digest = lambda _: "a" * 64
            hub._latest_probes = lambda: {"wind": {"health": "healthy"}}
            # Use low threshold to exercise live breaker trip/fallback/recovery deterministically.
            hub.provider_breaker = ProviderCircuitBreaker(
                failure_threshold=2,
                window_seconds=60.0,
                cooldown_seconds=30.0,
                half_open_max_probes=1,
                clock=lambda: now[0],
            )
            # Keep legacy runtime_health threshold high so ProviderCircuitBreaker drives the trip.
            hub.runtime_health.threshold = 99

            def authorize(_sid, query, **kwargs):
                excluded = kwargs.get("excluded_sources", frozenset())
                candidates = (
                    [query.source] if query.source != "auto" else ["baostock", "tinysoft", "wind"]
                )
                for src in candidates:
                    if src not in excluded:
                        return Resolution(
                            src,
                            query.model_copy(update={"source": src}),
                            [{"source": src, "status": "selected", "reason": None}],
                        )
                raise StoreError("没有可用来源", "data_capability_unavailable", 503)

            hub._authorize_query = authorize

            # 1. Local lake read hit recorded in hit_rate_tracker
            bar_query = BusinessQuery(
                capability="market_bars",
                parameters={
                    "asset": "000001.SZ",
                    "asset_type": "stock",
                    "frequency": "1d",
                    "adjustment": "none",
                },
            )
            local_res = await hub.query(sid, "call-local-1", bar_query)
            self.assertEqual(local_res["provider"], "baostock")
            snap1 = hub.reliability_snapshot()
            self.assertEqual(snap1["hit_rate"]["local_hits"], 1)
            self.assertEqual(snap1["hit_rate"]["upstream_calls"], 0)
            self.assertEqual(snap1["hit_rate"]["lake_hit_rate"], 1.0)

            # 2. Upstream failures trip ProviderCircuitBreaker and fail over on auto
            local_reader.serve = False
            fail_calls: list[str] = []

            async def failing_then_fallback(query, **_kwargs):
                fail_calls.append(query.source)
                if query.source == "baostock":
                    raise ProviderError("vendor_unreachable")
                return Result(status="complete", rows=[{"date": "2026-01-03", "close": 13.0}])

            with patch("app.research_web.datahub.providers.fetch", failing_then_fallback):
                # Call 1: baostock fails (1/2) -> tinysoft succeeds
                r1 = await hub.query(
                    sid,
                    "call-up-1",
                    bar_query.model_copy(
                        update={
                            "refresh": True,
                            "parameters": {**bar_query.parameters, "asset": "000002.SZ"},
                        }
                    ),
                )
                self.assertEqual(r1["provider"], "tinysoft")
                self.assertEqual(hub.provider_breaker.state("baostock", "market_bars"), "closed")

                # Call 2: baostock fails (2/2 -> OPEN) -> tinysoft succeeds
                r2 = await hub.query(
                    sid,
                    "call-up-2",
                    bar_query.model_copy(
                        update={
                            "refresh": True,
                            "parameters": {**bar_query.parameters, "asset": "000003.SZ"},
                        }
                    ),
                )
                self.assertEqual(r2["provider"], "tinysoft")
                self.assertEqual(hub.provider_breaker.state("baostock", "market_bars"), "open")

                # Call 3: baostock is OPEN so candidate() skips it immediately -> direct tinysoft!
                fail_calls.clear()
                r3 = await hub.query(
                    sid,
                    "call-up-3",
                    bar_query.model_copy(
                        update={
                            "refresh": True,
                            "parameters": {**bar_query.parameters, "asset": "000004.SZ"},
                        }
                    ),
                )
                self.assertEqual(r3["provider"], "tinysoft")
                self.assertEqual(fail_calls, ["tinysoft"])

            # 3. Cooldown elapses -> half-open probe succeeds -> breaker recovers to closed
            now[0] += 35.0

            async def recovered_fetch(query, **_kwargs):
                return Result(status="complete", rows=[{"date": "2026-01-04", "close": 14.0}])

            with patch("app.research_web.datahub.providers.fetch", recovered_fetch):
                r4 = await hub.query(
                    sid,
                    "call-up-4",
                    bar_query.model_copy(
                        update={
                            "refresh": True,
                            "parameters": {**bar_query.parameters, "asset": "000005.SZ"},
                        }
                    ),
                )
                self.assertEqual(r4["provider"], "baostock")
            self.assertEqual(hub.provider_breaker.state("baostock", "market_bars"), "closed")

            # 4. Verify GET /api/research/data/reliability returns exact JSON contract
            app = create_app()
            app.state.research = SimpleNamespace(datahub=hub)
            client = TestClient(app)
            resp = client.get("/api/research/data/reliability")
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            self.assertEqual(set(body.keys()), {"hit_rate", "circuit_breakers"})
            self.assertEqual(body["hit_rate"]["local_hits"], 1)
            self.assertEqual(body["hit_rate"]["upstream_calls"], 4)
            self.assertEqual(body["hit_rate"]["total_requests"], 5)
            self.assertAlmostEqual(body["hit_rate"]["lake_hit_rate"], 0.2)
            self.assertIn("baostock:market_bars", body["circuit_breakers"])
            self.assertEqual(body["circuit_breakers"]["baostock:market_bars"]["state"], "closed")
            self.assertEqual(body["circuit_breakers"]["baostock:market_bars"]["total_failures"], 2)
            self.assertEqual(body["circuit_breakers"]["baostock:market_bars"]["total_successes"], 1)


if __name__ == "__main__":
    unittest.main()
