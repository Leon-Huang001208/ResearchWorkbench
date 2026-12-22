"""Actual provider evidence stays separate from probes, cached data and authority."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from app.research_web.datahub import DataHub, providers_zhiqiu
from app.research_web.datahub.broker import Resolution
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.providers import ProviderError, Result
from app.research_web.datahub.storage_activity import StorageRunner
from app.research_web.store import Store, StoreError


class ExecutionHealthTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_host_admission_does_not_reenter_execution_projection(self):
        from app.research_web.service import ResearchService

        calls = []

        def readiness(_capability, catalog):
            calls.append(catalog)
            return {"admitted": True}

        requirements = [{"capability": "financials", "dataset": "financials"}]
        host = SimpleNamespace(
            store=self.store,
            _task_capabilities=lambda _sid: ({}, [{"id": "fixture-capability"}]),
            _effective_records=lambda _refs: [{"metadata": {"data_requirements": requirements}}],
            capabilities=SimpleNamespace(data_readiness=readiness),
        )
        host._validate_data_query_scope = ResearchService._validate_data_query_scope.__get__(host)
        hub = DataHub(
            self.store, admission=lambda *args: ResearchService._data_query_admission(host, *args)
        )
        host.datahub = hub
        hub.probes["fixture-healthy"] = {
            "source_id": "akshare",
            "status": "completed",
            "health": "healthy",
            "configuration_digest": hub.source_configuration_digest("akshare"),
            "completed_at": "2026-10-28T00:00:00+00:00",
            "retained_until": hub._monotonic() + 30,
        }
        try:
            hub._record_execution_health(
                self.sid,
                self.query,
                hub.source_configuration_digest("akshare"),
                Result(status="complete", rows=[{"metric": 1}]),
            )
            catalog = hub.catalog()
            evidence = next(row for row in catalog["sources"] if row["id"] == "akshare")[
                "execution_evidence"
            ]
            self.assertEqual(len(evidence), 1)
            self.assertEqual(len(calls), 1)
            requirements[0]["capability"] = "market_bars"
            with self.assertRaises(StoreError) as denied:
                hub._authorize_query(self.sid, self.query)
            self.assertEqual(denied.exception.code, "data_outside_declared_scope")
            source = next(row for row in hub.catalog()["sources"] if row["id"] == "akshare")
            self.assertEqual(source["execution_evidence"], [])
            self.assertEqual(len(calls), 3)
        finally:
            await hub.close()

    async def test_local_external_inventory_never_verifies_remote_source(self):
        for parameters in ({}, {"dataset": "catalog"}):
            query = BusinessQuery(
                capability="external_data", source="ext_fred", parameters=parameters
            )
            result = await self.hub._fetch_with_execution_health(self.sid, query, self.digest)
            self.assertTrue(result.rows)
            self.assertEqual(self.hub._latest_execution_health(), {})

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.store = Store(Path(self.temporary.name))
        self.sid = self.store.create("claw", "execution health")["id"]
        self.clock, self.digest, self.allowed = 0.0, "a" * 64, True
        self.hub = DataHub(
            self.store,
            monotonic_clock=lambda: self.clock,
            probe_ttl_seconds=30,
            max_retained_probes=2,
        )
        self.hub.source_configuration_digest = lambda _: self.digest
        self.query = BusinessQuery(
            capability="financials", source="akshare", parameters={"asset": "000001.SZ"}
        )

        def authorize(sid, query, **kwargs):
            if not self.allowed:
                raise StoreError("revoked", "data_capability_unavailable", 503)
            return Resolution(query.source, query, [])

        self.hub._authorize_query = authorize

    async def asyncTearDown(self):
        await self.hub.close()

    async def fetch(self, result=None, query=None, error=None):
        async def provider(*args, **kwargs):
            if error is not None:
                raise error
            return result or Result(rows=[{"metric": 1}], status="complete")

        request = query or self.query
        with patch("app.research_web.datahub.providers.fetch", provider):
            return await self.hub._execute_business(
                self.sid, "call", request, Resolution(request.source, request, [])
            )

    async def test_transcript_quiet_hours_is_unavailable(self):
        query = BusinessQuery(
            capability="search_research",
            source="zhiqiu_transcript",
            parameters={"dataset": "meeting", "query": "阿里巴巴"},
            allow_fallback=False,
        )
        with self.assertRaises(StoreError) as caught:
            await self.fetch(query=query, error=ProviderError("quiet_hours"))
        self.assertEqual((caught.exception.code, caught.exception.status), ("quiet_hours", 503))
        self.assertIn("静默", str(caught.exception))

    async def test_success_is_capability_scoped_and_never_becomes_a_probe(self):
        await self.fetch()
        evidence = self.hub._latest_execution_health()["akshare"]
        self.assertEqual([item["capability"] for item in evidence], ["financials"])
        self.assertEqual(evidence[0]["status"], "success")
        self.assertFalse(evidence[0]["cache_validates_upstream"])
        self.assertEqual(self.hub._latest_probes(), {})
        self.assertNotIn("market_bars", json.dumps(evidence))

    async def test_catalog_connection_center_retains_probe_and_execution_boundaries(self):
        await self.fetch()
        descriptor = {
            "id": "akshare",
            "name": "AKShare",
            "auth_type": "none",
            "readiness": {
                "configured": True,
                "integration_completed": True,
                "callable": True,
                "health": "untested",
            },
        }
        with patch(
            "app.research_web.datahub.build_catalog",
            side_effect=lambda **kwargs: {"sources": [{**descriptor}]},
        ):
            center = self.hub.connection_center()
            source = center["sources"][0]
            self.assertEqual(source["probe_status"], "untested")
            self.assertTrue(source["execution_verified"])
            self.assertEqual(source["execution_scope"], "listed_capabilities_only")
            self.assertEqual(source["execution_evidence"][0]["capability"], "financials")
            self.clock = 30
            expired = self.hub.connection_center()["sources"][0]
            self.assertFalse(expired["execution_verified"])
            self.assertEqual(expired["execution_evidence"], [])

    async def test_revoked_authority_or_changed_configuration_drops_evidence(self):
        await self.fetch()
        self.allowed = False
        self.assertEqual(self.hub._latest_execution_health(), {})
        self.allowed = True
        await self.fetch()
        self.digest = "b" * 64
        self.assertEqual(self.hub._latest_execution_health(), {})

    async def test_configuration_changed_during_actual_call_not_recorded(self):
        async def changed(*args, **kwargs):
            self.digest = "b" * 64
            return Result(rows=[{"metric": 1}], status="complete")

        with (
            patch("app.research_web.datahub.providers.fetch", changed),
            self.assertRaises(StoreError),
        ):
            await self.hub._execute_business(
                self.sid, "call", self.query, Resolution("akshare", self.query, [])
            )
        self.assertEqual(self.hub._latest_execution_health(), {})

    async def test_translated_business_provider_query_uses_original_business_capability(self):
        business = BusinessQuery(
            capability="fund_data",
            source="eastmoney_fund",
            parameters={"dataset": "nav", "code": "000001"},
        )

        async def provider(request, **kwargs):
            self.assertIsInstance(request, BusinessQuery)
            return Result(rows=[{"nav": 1}], status="complete")

        with patch("app.research_web.datahub.providers.fetch", provider):
            await self.hub._execute_business(
                self.sid, "translated", business, Resolution("eastmoney_fund", business, [])
            )
        evidence = self.hub._latest_execution_health()["eastmoney_fund"][0]
        self.assertEqual(evidence["capability"], "fund_data")
        self.assertEqual(evidence["status"], "success")

    async def test_authority_read_error_hides_evidence_without_disclosing_exception(self):
        await self.fetch()
        self.hub.source_configuration_digest = lambda _: (_ for _ in ()).throw(
            RuntimeError("private endpoint secret")
        )
        self.assertEqual(self.hub._latest_execution_health(), {})

    async def test_ttl_and_bounded_history(self):
        await self.fetch()
        self.clock = 29
        self.assertIn("akshare", self.hub._latest_execution_health())
        self.clock = 30
        self.assertEqual(self.hub._latest_execution_health(), {})
        for capability in ("financials", "market_activity", "index_data"):
            await self.fetch(query=BusinessQuery(capability=capability, source="akshare"))
        self.assertEqual(len(self.hub._execution_health), 2)

    async def test_partial_failed_empty_and_missing_never_mark_success(self):
        for status, missing, expected in (
            ("partial", [], "partial"),
            ("failed", [], "failed"),
            ("empty", [], "empty"),
            ("complete", ["metric"], "partial"),
        ):
            await self.fetch(
                Result(
                    rows=[{"metric": 1}],
                    status=status,
                    missing=missing,
                    limitations=["secret-token-text"],
                )
            )
            evidence = self.hub._latest_execution_health()["akshare"][0]
            self.assertEqual(evidence["status"], expected)
            self.assertNotIn("secret-token-text", json.dumps(evidence))
            self.assertIn(
                evidence["failure_code"], {"provider_error", "provider_partial", "provider_empty"}
            )

    async def test_unknown_provider_exception_diagnostics_are_fixed_and_redacted(self):
        with self.assertRaises(ProviderError):
            await self.fetch(error=ProviderError("account=secret password=hidden"))
        evidence = self.hub._latest_execution_health()["akshare"][0]
        self.assertEqual(evidence["failure_code"], "provider_error")
        self.assertNotIn("secret", json.dumps(evidence))

    async def test_session_cache_and_receipt_do_not_refresh_upstream_evidence(self):
        calls = []

        async def provider(*args, **kwargs):
            calls.append(1)
            return Result(rows=[{"metric": 1}], raw=[b"{}"], status="complete")

        with patch("app.research_web.datahub.providers.fetch", provider):
            await self.hub.query(self.sid, "initial", self.query)
            before = self.hub._latest_execution_health()
            self.clock = 15
            await self.hub.query(self.sid, "initial", self.query)
            await self.hub.query(self.sid, "cached", self.query)
        self.assertEqual(calls, [1])
        self.assertEqual(self.hub._latest_execution_health(), before)
        self.clock = 30
        self.assertEqual(self.hub._latest_execution_health(), {})

    async def test_warehouse_hit_does_not_create_upstream_evidence(self):
        key = (self.query.source, self.query.capability, self.digest)
        for _ in range(3):
            self.hub.runtime_health.record(key, accepted=False, code="provider_timeout")
        before = self.hub.runtime_health.snapshot()
        self.assertFalse(self.hub.runtime_health.available(key))
        self.hub.warehouse = SimpleNamespace(
            read=lambda *args: Result(
                rows=[{"metric": 1}], status="complete", metadata={"warehouse_hit": True}
            )
        )
        self.hub.storage_runner = StorageRunner()
        with patch(
            "app.research_web.datahub.providers.fetch", side_effect=AssertionError("no upstream")
        ):
            await self.hub.query(self.sid, "warehouse", self.query)
        self.assertEqual(self.hub.runtime_health.snapshot(), before)
        self.assertEqual(self.hub._latest_execution_health(), {})


def verification(hub, capability="search_research"):
    return next(
        row["verification"]
        for row in hub.catalog_source("zhiqiu_reports")["bindings"]
        if row["capability_id"] == capability
    )


@pytest.mark.asyncio
async def test_registered_tool_verifies_only_the_actual_pool_member(tmp_path, monkeypatch):
    clock = [0]
    store = Store(tmp_path)
    sid = store.create("claw", "registration")["id"]
    hub = DataHub(store, monotonic_clock=lambda: clock[0], probe_ttl_seconds=30)
    accounts = [
        {"id": name, "username": "private-name", "secret_configured": True}
        for name in ("private-first", "private-second")
    ]
    status = {"configured": True, "secret_configured": True, "accounts": accounts}
    monkeypatch.setattr(
        hub.connections,
        "source_status",
        lambda source: status if source == "zhiqiu_reports" else {},
    )
    monkeypatch.setattr(hub.connections, "statuses", lambda: {"zhiqiu_reports": status})
    monkeypatch.setattr(hub.connections, "read_zhiqiu_accounts", lambda: accounts)
    responses = iter(
        [
            ({"reports": [{"id": "unknown"}]}, "unknown-account"),
            ({"reports": [{"id": "one", "title": "sample"}]}, "private-first"),
            ({"reports": []}, "private-second"),
            ({"reports": [{"id": "two"}]}, "unknown-account"),
        ]
    )
    pool = SimpleNamespace(execute=lambda *_: next(responses))
    monkeypatch.setattr(providers_zhiqiu, "_pool_for_connections", lambda _: pool)
    try:
        detail = hub.catalog_capability("search_research")
        assert "search_research_reports" in detail["canonical_tools"]
        initial = verification(hub)
        assert initial["registered"] and initial["eligible"] and not initial["available"]
        assert [c["status"] for c in initial["connections"]] == ["unverified"] * 2
        await hub.execute_tool(
            sid, "fixture-unknown", "search_research_reports", {"query": "unknown"}
        )
        assert verification(hub) == initial
        for index in range(3):
            await hub.execute_tool(
                sid,
                f"fixture-{index}",
                "search_research_reports",
                {"query": f"sample-{index}"},
                overrides={"refresh": True},
            )
            current = verification(hub)
            assert current["available"]
            assert [c["status"] for c in current["connections"]] == [
                "success",
                "empty" if index else "unverified",
            ]
            assert not verification(hub, "search_announcements")["available"]
        catalog = hub.catalog()
        assert not any(
            value in json.dumps(catalog)
            for value in ("private-name", "private-first", "unknown-account")
        )
        assert (
            next(b for b in catalog["bindings"] if not b["implemented"])["verification"][
                "available"
            ]
            is False
        )
        assert (
            next(
                b
                for b in hub.catalog_capability("search_research")["bindings"]
                if b["source_id"] == "zhiqiu_reports"
            )["verification"]
            == current
        )
        accounts[0]["secret_configured"] = False
        assert [c["status"] for c in verification(hub)["connections"]] == [
            "unconfigured",
            "unverified",
        ]
        accounts[0]["secret_configured"] = True
        assert not verification(hub)["available"]
    finally:
        await hub.close()


@pytest.mark.asyncio
async def test_probe_replay_is_bound_to_configuration(tmp_path, monkeypatch):
    hub = DataHub(Store(tmp_path))
    digest = ["a" * 64]
    monkeypatch.setattr(hub, "source_configuration_digest", lambda _: digest[0])
    monkeypatch.setattr(hub.connections, "statuses", dict)
    try:
        first = await hub.run_probe("bing", "registration-probe")
        assert (await hub.run_probe("bing", "registration-probe"))["id"] == first["id"]
        digest[0] = "b" * 64
        assert not hub._latest_probes()
        assert (await hub.run_probe("bing", "registration-probe"))["id"] != first["id"]
        assert not hub._latest_execution_health()
    finally:
        await hub.close()
