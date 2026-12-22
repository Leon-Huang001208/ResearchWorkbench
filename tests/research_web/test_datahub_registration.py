"""Offline registration discovery through real business routing and provider normalization."""

import json
from types import SimpleNamespace

import pytest

from app.research_web.datahub import DataHub, providers_zhiqiu
from app.research_web.store import Store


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
