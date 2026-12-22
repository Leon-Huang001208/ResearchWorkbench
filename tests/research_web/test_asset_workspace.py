"""Asset workspace state, personal observations and alert regressions."""

import asyncio
from copy import deepcopy
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from threading import Event
from types import SimpleNamespace
from unittest.mock import Mock

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.research_web import valuation
from app.research_web.asset_routes import ObservationRequest
from app.research_web.asset_scope import AssetRef, promote_asset_note, resolve_asset_scope
from app.research_web.datahub.subject_identity import (
    Evidence,
    Identifier,
    Issuance,
    Subject,
    resolve_subject,
)
from app.research_web.main import create_app
from app.research_web.service import ResearchService
from app.research_web.store import Store, StoreError


@pytest.fixture(autouse=True)
def isolated_host_credentials(monkeypatch):
    """Use explicit memory storage and reject unexpected OS credential access."""
    import sys

    import keyring

    from app.research_web import credential_backend

    class MemoryCredentials:
        def __init__(self):
            self.values = {}

        def get_password(self, service, account):
            return self.values.get((service, account))

        def set_password(self, service, account, value):
            self.values[(service, account)] = value

        def delete_password(self, service, account):
            self.values.pop((service, account), None)

    def deny(*_args, **_kwargs):
        pytest.fail("asset fixture must not access host credentials")

    for module in list(sys.modules.values()):
        if (
            module
            and getattr(module, "__name__", "").startswith("app.research_web")
            and hasattr(module, "default_credential_backend")
        ):
            monkeypatch.setattr(module, "default_credential_backend", MemoryCredentials)
    for backend in (
        credential_backend.SystemKeyringBackend,
        credential_backend.PrivateFileCredentialBackend,
    ):
        monkeypatch.setattr(backend, "__init__", deny)
        for method in ("get_password", "set_password", "delete_password"):
            monkeypatch.setattr(backend, method, deny)
    for method in ("get_password", "set_password", "delete_password"):
        monkeypatch.setattr(keyring, method, deny)


def test_tinysoft_canonical_asset_query_translates_cycle_and_adjustment(monkeypatch):
    import sys

    from app.research_web.datahub import providers_cjpy
    from app.research_web.datahub.contracts import BusinessQuery

    calls = []

    def market_data(**kwargs):
        calls.append(kwargs)
        return [{"date": "2026-10-20", "close": 10}]

    monkeypatch.setattr(providers_cjpy, "_client", lambda token: object())
    monkeypatch.setitem(sys.modules, "cjpy", SimpleNamespace(get_market_data=market_data))
    providers_cjpy._sync_query(
        BusinessQuery(
            capability="market_bars",
            source="tinysoft",
            parameters={
                "asset": "603986.SH",
                "asset_type": "stock",
                "frequency": "daily",
                "adjustment": "qfq",
                "start_date": "2026-10-01",
                "end_date": "2026-10-20",
            },
        ),
        "isolated-test-token",
    )
    assert calls[0]["cycle"] == "day"
    assert calls[0]["rate"] == "前复权"


class ObservationWindAdapter:
    """Only replaces the vendor boundary; Broker and snapshots remain real."""

    def __init__(self):
        self.calls = []
        self.fail = False
        self.started = Event()
        self.release = Event()
        self.block = False

    def is_available(self):
        return True

    def close(self):
        return None

    def _frame(self, method, kwargs, values):
        self.calls.append((method, kwargs))
        self.started.set()
        if self.block:
            assert self.release.wait(2), "fixture release timed out"
        if self.fail:
            raise ValueError("private vendor diagnostic must not leak")
        return pd.DataFrame([{"code": "600519.SH", **values}])

    def fetch_market_snapshot(self, **kwargs):
        return self._frame(
            "snapshot",
            kwargs,
            {"trade_date": "2026-09-11", "close": 1500, "pe_ttm": 20, "pb": 6, "total_shares": 100},
        )

    def fetch_daily_quotes(self, **kwargs):
        return self._frame("history", kwargs, {"date": "2026-09-11", "close": 1500})

    def fetch_financial_statements(self, **kwargs):
        return self._frame("financials", kwargs, {"trade_date": "2026-09-11", "revenue": 12})

    def fetch_margin_trading(self, **kwargs):
        return self._frame("margin", kwargs, {"date": "2026-09-11", "margin_balance": 10})

    def fetch_fund_flow(self, **kwargs):
        return self._frame("activity", kwargs, {"date": "2026-09-11", "main_force_inflow": 10})

    def fetch_holder_data(self, **kwargs):
        return self._frame(
            "holders", kwargs, {"report_date": kwargs["report_date"], "holder_num": 3}
        )


@pytest.fixture
def wind_workspace(tmp_path, monkeypatch):
    from app.research_web.asset_workspace import AssetWorkspace
    from app.research_web.datahub import DataHub, catalog, providers_wind

    monkeypatch.setattr(
        catalog,
        "_dependency_status",
        lambda source_id, dependencies: (
            source_id == "wind",
            None if source_id == "wind" else "blocked_dependency",
        ),
    )
    service = SimpleNamespace(store=Store(tmp_path), notify=lambda: None)
    service.datahub = DataHub(service.store)
    service.asset_workspace = AssetWorkspace(service)
    monkeypatch.setattr(service.datahub, "_latest_probes", lambda: {"wind": {"health": "healthy"}})
    monkeypatch.setattr(
        service.datahub.connections,
        "statuses",
        lambda: {
            "wind": {
                "configured": True,
                "credential_store_available": True,
                "preferred_adapter": "excel",
            }
        },
    )
    adapter = ObservationWindAdapter()
    monkeypatch.setattr(providers_wind, "_make_adapter", lambda: adapter)
    sid = service.store.create("fingpt", "asset provider contract")["id"]
    return service, sid, adapter


async def _observe_wind(service, sid, section, **changes):
    body = ObservationRequest(
        **{
            "session_id": sid,
            "asset": "600519.SH",
            "asset_type": "stock",
            "source": "wind",
            "sections": [section],
            "start_date": "2026-09-01",
            "end_date": "2026-09-11",
            **changes,
        }
    )
    item = await service.asset_workspace.create_observation(body, f"contract:{section}")
    await asyncio.wait_for(service.asset_workspace.tasks[item["id"]], 2)
    return service.asset_workspace.observation(item["id"])


@pytest.mark.asyncio
@pytest.mark.parametrize("section", ["overview", "history", "financials", "margin", "holders"])
async def test_observation_uses_real_broker_wind_and_public_metadata(wind_workspace, section):
    service, sid, adapter = wind_workspace
    item = await _observe_wind(service, sid, section)
    block = item["blocks"][section]
    assert block["status"] == "complete", block
    dataset = block["dataset"]
    assert adapter.calls
    assert dataset["fields"]
    assert dataset["coverage"]
    assert dataset["retrieved_at"]
    assert item["request_parameters"] == {
        "start_date": "2026-09-01",
        "end_date": "2026-09-11",
        "frequency": "daily",
        "adjustment": "qfq",
        "section_sources": {},
        "section_ranges": {},
    }
    assert "request" not in item
    assert "authorization_fingerprint" not in dataset
    if section in {"overview", "history"}:
        assert dataset["query"]["parameters"]["asset_type"] == "stock"
        assert dataset["fields"]["price" if section == "overview" else "close"]["currency"] == "CNY"
    if section == "overview":
        from app.research_web.mcp_facade.task_contracts import business_query

        _, quote = business_query(
            "get_stock_quote", {"request_id": "mcp-parity-quote", "assets": ["600519.SH"]}
        )
        assert dataset["query"]["parameters"] == quote.parameters
        assert dataset["query"]["source"] == "wind"
        rows = service.datahub.rows(sid, dataset["dataset_id"])["items"]
        assert rows[0]["price"] == 1500
        assert rows[0]["pe_ttm"] == 20
    if section == "financials":
        assert dataset["query"]["parameters"] == {
            "asset": "600519.SH",
            "statements": ["indicators"],
            "periods": [],
        }
        assert dataset["provider_query"]["parameters"]["statements"] == ["metrics"]
        assert adapter.calls == [("financials", {"codes": ["600519.SH"], "report_date": None})]
        assert any("最新一期" in limitation for limitation in dataset["limitations"])
    if section == "holders":
        assert dataset["query"]["parameters"] == {
            "asset": "600519.SH",
            "dataset": "holder_data",
            "end_date": "2026-09-11",
        }
        assert adapter.calls == [("holders", {"codes": ["600519.SH"], "report_date": "2026-09-11"})]
    await service.datahub.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("asset_type", ["index", "etf"])
async def test_observation_preserves_asset_type_and_wind_rejection(wind_workspace, asset_type):
    service, sid, adapter = wind_workspace
    item = await _observe_wind(service, sid, "history", asset_type=asset_type)
    block = item["blocks"]["history"]
    assert block["status"] == "unavailable"
    assert block["failure_code"] == "data_not_equivalent"
    assert block["dataset"]["query"]["parameters"]["asset_type"] == asset_type
    assert adapter.calls == []
    await service.datahub.close()


@pytest.mark.asyncio
async def test_asset_and_mcp_raw_history_share_broker_and_frozen_rows(wind_workspace, monkeypatch):
    from app.research_web.mcp_facade.task_contracts import business_query

    service, sid, adapter = wind_workspace
    values = {
        "date": "2026-09-11",
        "open": 1495,
        "high": 1510,
        "low": 1490,
        "close": 1500,
        "volume": 100,
        "amount": 150000,
    }
    monkeypatch.setattr(
        adapter,
        "fetch_daily_quotes",
        lambda **kwargs: adapter._frame("history", kwargs, values),
    )
    try:
        item = await _observe_wind(service, sid, "history", source="auto", adjustment="none")
        block = item["blocks"]["history"]
        assert block["status"] == "complete", block
        asset_manifest = service.datahub.detail(sid, block["dataset"]["dataset_id"])
        _, query = business_query(
            "get_stock_kline",
            {
                "request_id": "mcp-parity-history",
                "asset": "600519.SH",
                "start_date": "2026-09-01",
                "end_date": "2026-09-11",
            },
        )
        result = await service.datahub.query(sid, "mcp-parity-history", query)
        mcp_manifest = service.datahub.detail(sid, result["dataset_id"])
        assert asset_manifest["query"] == mcp_manifest["query"]
        assert asset_manifest["query"]["required_semantics"] == "cn_stock_daily_cny_share_v1"
        assert asset_manifest["provider"] == mcp_manifest["provider"] == "wind"
        asset_rows = service.datahub.rows(sid, block["dataset"]["dataset_id"], 0, 100)
        mcp_rows = service.datahub.rows(sid, result["dataset_id"], 0, 100)
        assert asset_rows == mcp_rows
        assert asset_rows["items"][0]["volume"] == 100
        assert asset_rows["items"][0]["turnover"] == 150000
    finally:
        await service.asset_workspace.close()
        await service.datahub.close()


@pytest.mark.asyncio
async def test_observation_refresh_is_independent_and_preserves_previous_snapshot(wind_workspace):
    service, sid, adapter = wind_workspace
    item = await _observe_wind(service, sid, "overview", sections=["overview", "history"])
    workspace = service.asset_workspace
    original_id = item["blocks"]["overview"]["dataset"]["dataset_id"]
    history_id = item["blocks"]["history"]["dataset"]["dataset_id"]
    first = await workspace.refresh_block(item["id"], "overview", "refresh-contract-1")
    assert first["session_id"] == sid
    await asyncio.wait_for(asyncio.gather(*list(workspace.tasks.values())), 2)
    refreshed = workspace.observation(item["id"])
    new_id = refreshed["blocks"]["overview"]["dataset"]["dataset_id"]
    assert original_id != new_id
    assert refreshed["blocks"]["history"]["dataset"]["dataset_id"] == history_id
    assert service.datahub.detail(sid, original_id)["dataset_id"] == original_id
    repeated = await workspace.refresh_block(item["id"], "overview", "refresh-contract-1")
    assert repeated["blocks"]["overview"]["dataset"]["dataset_id"] == new_id
    assert len(adapter.calls) == 3
    adapter.fail = True
    await workspace.refresh_block(item["id"], "overview", "refresh-contract-2")
    await asyncio.wait_for(asyncio.gather(*list(workspace.tasks.values())), 2)
    failed = workspace.observation(item["id"])["blocks"]["overview"]
    assert failed["status"] == "unavailable"
    assert failed["failure_code"] == "wind_provider_error"
    assert failed["dataset"]["dataset_id"] == new_id
    assert "private vendor" not in str(failed)
    assert len(adapter.calls) == 4
    await service.datahub.close()


@pytest.mark.asyncio
async def test_observation_refresh_rejects_inflight_duplicate_and_recovers_restart(wind_workspace):
    from app.research_web.asset_workspace import AssetWorkspace
    from app.research_web.store import StoreError

    service, sid, adapter = wind_workspace
    item = await _observe_wind(service, sid, "overview", sections=["overview", "history"])
    adapter.block = True
    adapter.started.clear()
    workspace = service.asset_workspace
    await workspace.refresh_block(item["id"], "overview", "refresh-inflight-1")
    for _ in range(100):
        if adapter.started.is_set():
            break
        await asyncio.sleep(0.001)
    assert adapter.started.is_set()
    replay = await workspace.refresh_block(item["id"], "overview", "refresh-inflight-1")
    assert replay["blocks"]["overview"]["status"] == "loading"
    with pytest.raises(StoreError) as error:
        await workspace.refresh_block(item["id"], "overview", "refresh-inflight-2")
    assert error.value.status == 409
    with pytest.raises(StoreError) as other_block_error:
        await workspace.refresh_block(item["id"], "history", "refresh-inflight-3")
    assert other_block_error.value.status == 409
    adapter.release.set()
    await asyncio.wait_for(asyncio.gather(*list(workspace.tasks.values())), 2)
    row = service.store.data["asset_observations"][item["id"]]
    row["blocks"]["overview"]["status"] = "loading"
    row["status"] = "running"
    recovered = AssetWorkspace(service).observation(item["id"])
    assert recovered["blocks"]["overview"]["status"] == "unavailable"
    assert recovered["blocks"]["overview"]["failure_code"] == "interrupted"
    assert recovered["status"] == "partial"
    await service.datahub.close()


@pytest.mark.asyncio
async def test_wind_observation_does_not_overlap_its_own_blocks(wind_workspace):
    service, sid, adapter = wind_workspace
    item = await _observe_wind(
        service,
        sid,
        "overview",
        sections=["overview", "history", "financials", "margin", "holders"],
    )
    assert item["status"] == "complete", item
    assert [method for method, kwargs in adapter.calls] == [
        "snapshot",
        "history",
        "financials",
        "margin",
        "holders",
    ]
    await service.datahub.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["tinysoft", "akshare"])
async def test_single_capacity_source_blocks_are_not_started_concurrently(tmp_path, source):
    from app.research_web.asset_workspace import AssetWorkspace

    store = Store(tmp_path)
    sid = store.create("fingpt", "isolated source scheduling")["id"]
    active = 0
    peak = 0

    async def query(*args, **kwargs):
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return {"status": "empty", "row_count": 0, "sample": []}

    service = SimpleNamespace(
        store=store, datahub=SimpleNamespace(query=query), notify=lambda: None
    )
    workspace = AssetWorkspace(service)
    await workspace.create_observation(
        ObservationRequest(
            session_id=sid,
            asset="603986.SH",
            asset_type="stock",
            source=source,
            sections=["overview", "history"],
        ),
        "single-capacity-scheduling",
    )
    await asyncio.gather(*list(workspace.tasks.values()))
    assert peak == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["wind", "auto"])
async def test_cancelled_sequential_observation_settles_pending_blocks_and_allows_refresh(
    wind_workspace, source
):
    service, sid, adapter = wind_workspace
    workspace = service.asset_workspace
    adapter.block = True
    item = await workspace.create_observation(
        ObservationRequest(
            session_id=sid,
            asset="600519.SH",
            asset_type="stock",
            source=source,
            sections=["overview", "history"],
            start_date="2026-09-01",
            end_date="2026-09-11",
        ),
        "cancel-sequential-observation",
    )
    task = workspace.tasks[item["id"]]
    for _ in range(100):
        if adapter.started.is_set():
            break
        await asyncio.sleep(0.001)
    assert adapter.started.is_set()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    adapter.release.set()
    await asyncio.gather(*list(service.datahub.tasks.values()))
    cancelled = workspace.observation(item["id"])
    assert cancelled["status"] == "cancelled"
    assert all(
        block["status"] == "unavailable" and block["failure_code"] == "cancelled"
        for block in cancelled["blocks"].values()
    )
    persisted = Store(service.store.root).data["asset_observations"][item["id"]]
    assert persisted["blocks"]["history"]["status"] == "unavailable"
    assert [method for method, _ in adapter.calls] == ["snapshot"]
    await workspace.refresh_block(item["id"], "history", "retry-cancelled-history")
    await asyncio.gather(*list(workspace.tasks.values()))
    assert workspace.observation(item["id"])["blocks"]["history"]["status"] == "complete"
    await service.datahub.close()


@pytest.mark.asyncio
async def test_cancel_before_observation_task_starts_settles_all_blocks(wind_workspace):
    service, sid, adapter = wind_workspace
    workspace = service.asset_workspace
    item = await workspace.create_observation(
        ObservationRequest(
            session_id=sid,
            asset="600519.SH",
            asset_type="stock",
            source="wind",
            sections=["overview", "history"],
        ),
        "cancel-before-task-starts",
    )
    task = workspace.tasks[item["id"]]
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    cancelled = workspace.observation(item["id"])
    assert cancelled["status"] == "cancelled"
    assert all(
        block["status"] == "unavailable" and block["failure_code"] == "cancelled"
        for block in cancelled["blocks"].values()
    )
    assert adapter.calls == []
    await service.datahub.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("shared_store", [True, False])
async def test_workspace_construction_preserves_active_observation_owner(
    wind_workspace, shared_store
):
    from app.research_web.asset_workspace import AssetWorkspace

    service, sid, adapter = wind_workspace
    workspace = service.asset_workspace
    adapter.block = True
    item = await workspace.create_observation(
        ObservationRequest(
            session_id=sid,
            asset="600519.SH",
            asset_type="stock",
            source="wind",
            sections=["overview"],
        ),
        "constructor-active-owner",
    )
    task = workspace.tasks[item["id"]]
    try:
        duplicate = AssetWorkspace(
            SimpleNamespace(store=service.store if shared_store else Store(service.store.root))
        )
        assert duplicate.observation(item["id"])["blocks"]["overview"]["status"] == "loading"
        assert workspace.observation(item["id"])["blocks"]["overview"]["status"] == "loading"
        assert (
            Store(service.store.root).data["asset_observations"][item["id"]]["status"] == "running"
        )
    finally:
        adapter.release.set()
        await task
        await service.datahub.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("write_then_fail", [False, True])
async def test_refresh_save_failure_rolls_back_admission_and_allows_new_key(
    wind_workspace, monkeypatch, write_then_fail
):
    from app.research_web.store import StoreError

    service, sid, adapter = wind_workspace
    workspace = service.asset_workspace
    item = await _observe_wind(service, sid, "overview")
    before = deepcopy(service.store.data["asset_observations"][item["id"]])
    save = service.store.save

    def save_failed():
        if write_then_fail:
            save()
        raise StoreError("fixture persistence failure")

    monkeypatch.setattr(service.store, "save", save_failed)
    with pytest.raises(StoreError):
        await workspace.refresh_block(item["id"], "overview", "refresh-save-failed")
    assert len(adapter.calls) == 1
    assert not any(not task.done() for task in workspace.tasks.values())
    assert service.store.data["asset_observations"][item["id"]] == before
    monkeypatch.setattr(service.store, "save", save)
    await workspace.refresh_block(item["id"], "overview", "refresh-save-recovered")
    await asyncio.gather(*list(workspace.tasks.values()))
    assert workspace.observation(item["id"])["blocks"]["overview"]["status"] == "complete"
    assert len(adapter.calls) == 2
    await service.datahub.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("status", ["error", "invalid", "unexpected"])
async def test_observation_never_marks_provider_error_or_unknown_status_complete(
    wind_workspace, status
):
    service, sid, _ = wind_workspace

    async def invalid_result(*args):
        return {"status": status, "sample": [], "limitations": ["row_limit"]}

    service.datahub.query = invalid_result
    item = await service.asset_workspace.create_observation(
        ObservationRequest(
            session_id=sid, asset="600519.SH", asset_type="stock", sections=["overview"]
        ),
        "provider-error-status",
    )
    await service.asset_workspace.tasks[item["id"]]
    result = service.asset_workspace.observation(item["id"])
    assert result["blocks"]["overview"]["status"] == "error"
    assert result["blocks"]["overview"]["failure_code"] == "row_limit"
    assert result["status"] == "failed"


@pytest.mark.asyncio
async def test_observation_dataset_read_failure_is_error_and_not_complete(
    wind_workspace, monkeypatch
):
    service, sid, _ = wind_workspace

    def unreadable_dataset(*args):
        raise OSError("private filesystem diagnostic")

    monkeypatch.setattr(service.datahub, "rows", unreadable_dataset)
    item = await _observe_wind(service, sid, "overview")
    assert item["status"] == "failed"
    assert item["blocks"]["overview"]["status"] == "error"
    assert item["blocks"]["overview"]["failure_code"] == "query_failed"
    assert "private filesystem" not in str(item)
    await service.datahub.close()


@pytest.mark.asyncio
async def test_observation_does_not_downgrade_or_chunk_wind_calendar_limit(wind_workspace):
    service, sid, adapter = wind_workspace
    item = await _observe_wind(service, sid, "history", start_date="2026-06-01")
    block = item["blocks"]["history"]
    assert block["status"] == "error"
    assert block["failure_code"] == "workload_too_large"
    assert block["dataset"] is None
    assert block["requested_range"] == {
        "start_date": "2026-06-01",
        "end_date": "2026-09-11",
    }
    assert adapter.calls == []
    await service.datahub.close()


def test_observation_block_refresh_http_contract(api):
    client, _ = api
    created = client.post(
        "/api/research/assets/observations",
        json={"asset": "600519.SH", "asset_type": "stock", "sections": ["overview", "history"]},
        headers={"Idempotency-Key": "refresh-http-observation"},
    ).json()
    _wait(client, created["id"])
    endpoint = f"/api/research/assets/observations/{created['id']}/blocks"
    response = client.post(
        f"{endpoint}/overview/refresh", headers={"Idempotency-Key": "refresh-http-request"}
    )
    assert response.status_code == 202, response.text
    assert response.json()["id"] == created["id"]
    assert response.json()["session_id"] == created["session_id"]
    _wait(client, created["id"])
    assert (
        client.post(
            f"{endpoint}/overview/refresh", headers={"Idempotency-Key": "refresh-http-request"}
        ).status_code
        == 202
    )
    assert (
        client.post(
            f"{endpoint}/history/refresh", headers={"Idempotency-Key": "refresh-http-request"}
        ).status_code
        == 409
    )
    assert (
        client.post(
            f"{endpoint}/holders/refresh", headers={"Idempotency-Key": "refresh-no-holder"}
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"{endpoint}/unknown/refresh", headers={"Idempotency-Key": "refresh-unknown"}
        ).status_code
        == 422
    )


class NativeFixture:
    async def rpc(self, method, payload):
        if method == "host.describe":
            return {"version": "fixture", "provider": "fixture", "cwd": payload.get("cwd")}
        if method == "credentials.describe":
            return {"credentials": {"RESEARCH_DSH_API_KEY": {"configured": True}}}
        if method == "session.list":
            return {"items": []}
        if method == "subagent.list":
            return {"entries": []}
        if method == "skill.list":
            return {"skills": []}
        return {"accepted": True}

    async def history(self, sid):
        return []

    async def close(self):
        return None

    async def frames(self, channel):
        yield {"type": "connected", "channel": channel}
        await asyncio.Event().wait()


@pytest.fixture
def api(tmp_path: Path):
    service = ResearchService(NativeFixture(), Store(tmp_path))

    async def query(sid, call_id, request):
        capability = request.capability
        if capability == "market_snapshot":
            return {
                "dataset_id": "11111111-1111-1111-1111-111111111111",
                "name": "贵州茅台快照",
                "capability": capability,
                "source": "akshare",
                "provider": "akshare",
                "status": "snapshot",
                "row_count": 1,
                "as_of": "2026-09-05T07:00:00+00:00",
                "actual_range": {"start_date": None, "end_date": None},
                "missing": [],
                "limitations": [],
                "files": [],
                "sample": [{"asset": "600519", "price": 1500.0, "change_pct": 2.1}],
            }
        if capability == "market_bars":
            return {
                "dataset_id": "22222222-2222-2222-2222-222222222222",
                "name": "贵州茅台历史行情",
                "capability": capability,
                "source": "akshare",
                "provider": "akshare",
                "status": "complete",
                "row_count": 2,
                "as_of": "2026-09-05",
                "actual_range": {"start_date": "2026-09-04", "end_date": "2026-09-05"},
                "missing": [],
                "limitations": [],
                "files": [],
                "sample": [
                    {"date": "2026-09-04", "close": 1490.0, "volume": 10},
                    {"date": "2026-09-05", "close": 1500.0, "volume": 11},
                ],
            }
        raise ValueError("provider unavailable")

    service.datahub.query = query
    with TestClient(create_app(service)) as client:
        service.connected = {"mux", "host"}
        yield client, service


def _wait(client, observation_id):
    for _ in range(50):
        item = client.get(f"/api/research/assets/observations/{observation_id}").json()
        if item["status"] != "running":
            return item
    return item


def test_asset_observation_tracks_each_block_and_freezes_handoff_context(api):
    client, _ = api
    response = client.post(
        "/api/research/assets/observations",
        json={
            "asset": "600519.SH",
            "asset_type": "stock",
            "sections": ["overview", "history", "financials"],
            "start_date": "2026-09-01",
            "end_date": "2026-09-05",
        },
        headers={"Idempotency-Key": "asset-observation-0001"},
    )
    assert response.status_code == 202, response.text
    repeated = client.post(
        "/api/research/assets/observations",
        json={
            "asset": "600519.SH",
            "asset_type": "stock",
            "sections": ["overview", "history", "financials"],
            "start_date": "2026-09-01",
            "end_date": "2026-09-05",
        },
        headers={"Idempotency-Key": "asset-observation-0001"},
    )
    assert repeated.json()["id"] == response.json()["id"]

    item = _wait(client, response.json()["id"])
    assert item["status"] == "partial"
    assert item["blocks"]["overview"]["status"] == "complete"
    assert item["blocks"]["history"]["status"] == "complete"
    assert item["blocks"]["financials"]["status"] == "error"
    assert item["dataset_ids"] == [
        "11111111-1111-1111-1111-111111111111",
        "22222222-2222-2222-2222-222222222222",
    ]
    assert "sample" not in item["blocks"]["overview"]["dataset"]


def test_watchlist_notes_and_alert_false_to_true_deduplication(api):
    client, service = api
    watchlist = client.post("/api/research/watchlists", json={"name": "核心观察"}).json()
    added = client.post(
        f"/api/research/watchlists/{watchlist['id']}/items",
        json={"asset": "600519.SH", "asset_type": "stock", "name": "贵州茅台"},
    )
    assert added.status_code == 201
    duplicate = client.post(
        f"/api/research/watchlists/{watchlist['id']}/items",
        json={"asset": "600519.SH", "asset_type": "stock", "name": "贵州茅台"},
    )
    assert duplicate.status_code == 409

    note = client.post(
        "/api/research/asset-notes",
        json={"asset": "600519.SH", "text": "关注渠道库存。"},
    ).json()
    patched = client.patch(
        f"/api/research/asset-notes/{note['id']}", json={"text": "关注渠道库存与批价。"}
    ).json()
    assert patched["text"].endswith("批价。")

    alert = client.post(
        "/api/research/asset-alerts",
        json={
            "asset": "600519.SH",
            "field": "price",
            "operator": "gte",
            "threshold": 1499,
            "cooldown_minutes": 60,
        },
    ).json()
    first = service.asset_workspace.evaluate_alerts(
        "600519.SH", {"status": "snapshot", "price": 1500.0, "as_of": "2026-09-05"}
    )
    second = service.asset_workspace.evaluate_alerts(
        "600519.SH", {"status": "snapshot", "price": 1501.0, "as_of": "2026-09-05"}
    )
    assert len(first) == 1
    assert second == []
    assert (
        client.get("/api/research/asset-notifications").json()["items"][0]["alert_id"]
        == alert["id"]
    )

    # stale/unavailable never trigger; a false result resolves the active edge.
    assert (
        service.asset_workspace.evaluate_alerts(
            "600519.SH", {"status": "unavailable", "price": 1600.0}
        )
        == []
    )
    service.asset_workspace.evaluate_alerts(
        "600519.SH", {"status": "snapshot", "price": 1400.0, "as_of": "2026-09-05"}
    )
    assert service.store.data["asset_alerts"][alert["id"]]["condition_active"] is False


def test_personal_asset_resources_reject_unknown_ids_and_bad_polling(api):
    client, _ = api
    assert (
        client.patch(
            "/api/research/asset-notes/00000000-0000-0000-0000-000000000000",
            json={"text": "x"},
        ).status_code
        == 400
    )
    assert (
        client.post(
            "/api/research/watchlists", json={"name": "x", "polling_minutes": 10}
        ).status_code
        == 422
    )


def test_observation_schema_accepts_explicit_sections_sources_and_ranges():
    body = ObservationRequest(
        asset="600519.SH",
        asset_type="stock",
        sections=[
            "overview",
            "history",
            "valuation",
            "financials",
            "activity",
            "margin",
            "holders",
            "announcements",
            "news",
            "research",
        ],
        section_sources={"history": "tinysoft", "valuation": "wind"},
        section_ranges={"history": {"start_date": "2024-02-29", "end_date": "2026-09-11"}},
    )
    assert len(body.sections) == 10
    assert body.model_dump()["section_sources"] == {"history": "tinysoft", "valuation": "wind"}
    assert body.model_dump()["section_ranges"]["history"]["start_date"] == "2024-02-29"
    legacy = ObservationRequest(asset="600519.SH", asset_type="stock")
    assert legacy.model_dump()["section_sources"] == {}
    assert legacy.model_dump()["section_ranges"] == {}


@pytest.mark.parametrize(
    "changes",
    [
        {"section_sources": {"unknown": "wind"}},
        {"section_sources": {"history": "Wind"}},
        {"section_sources": {"history": "wind;other"}},
        {"section_sources": {"history": ""}},
        {"section_sources": {"history": None}},
        {"section_ranges": {"holders": {"start_date": "2026-09-01", "end_date": "2026-09-11"}}},
        {"section_ranges": {"unknown": {"start_date": "2026-09-01", "end_date": "2026-09-11"}}},
        {"section_ranges": {"history": {"start_date": "2026-09-01"}}},
        {"section_ranges": {"history": {"end_date": "2026-09-11"}}},
        {"section_ranges": {"history": {"start_date": "2026-02-29", "end_date": "2026-09-11"}}},
        {"section_ranges": {"history": {"start_date": "2026-09-12", "end_date": "2026-09-11"}}},
        {"section_ranges": {"history": {"start_date": "20260901", "end_date": "2026-09-11"}}},
        {"section_ranges": {"history": {"start_date": None, "end_date": "2026-09-11"}}},
        {
            "section_ranges": {
                "history": {"start_date": "2026-09-01", "end_date": "2026-09-11", "limit": 60}
            }
        },
    ],
)
def test_observation_schema_rejects_invalid_section_contract(changes):
    with pytest.raises(ValidationError):
        ObservationRequest(asset="600519.SH", asset_type="stock", **changes)


@pytest.mark.asyncio
@pytest.mark.parametrize("section", ["history", "activity", "margin"])
@pytest.mark.parametrize("days", [60, 61])
async def test_section_range_hits_real_wind_provider_calendar_gate(wind_workspace, section, days):
    from datetime import date, timedelta

    service, sid, adapter = wind_workspace
    end = "2026-09-11"
    start = (date.fromisoformat(end) - timedelta(days=days - 1)).isoformat()
    requested_range = {"start_date": start, "end_date": end}
    item = await _observe_wind(
        service,
        sid,
        section,
        start_date="2025-09-11",
        section_ranges={section: requested_range},
    )
    block = item["blocks"][section]
    assert block["requested_range"] == requested_range
    assert block["requested_source"] == "wind"
    if block["dataset"]:
        assert block["dataset"]["query"]["parameters"]["start_date"] == start
        assert block["dataset"]["query"]["parameters"]["end_date"] == end
    if days == 60:
        assert block["status"] == "complete", block
        assert len(adapter.calls) == 1
        assert adapter.calls[0][1]["start_date"] == start
        assert adapter.calls[0][1]["end_date"] == end
    else:
        assert block["status"] == ("error" if section == "history" else "unavailable"), block
        if section == "history":
            assert block["dataset"] is None
        assert block["failure_code"] == "workload_too_large"
        assert adapter.calls == []
    await service.datahub.close()


@pytest.mark.asyncio
async def test_mixed_sources_use_real_broker_providers_and_saved_refresh_scope(
    wind_workspace, monkeypatch
):
    import sys

    from app.research_web.asset_workspace import AssetWorkspace
    from app.research_web.datahub import catalog, providers_cjpy

    service, sid, adapter = wind_workspace
    tinysoft_calls = []

    def market_data(**kwargs):
        tinysoft_calls.append(kwargs)
        return [{"date": "2026-09-11", "close": 1500}]

    monkeypatch.setattr(catalog, "_dependency_status", lambda *_: (True, None))
    monkeypatch.setattr(
        service.datahub.connections,
        "statuses",
        lambda: {
            source: {
                "configured": True,
                "secret_configured": True,
                "credential_store_available": True,
            }
            for source in ("wind", "tinysoft")
        },
    )
    monkeypatch.setattr(
        service.datahub.connections, "read_source_secret", lambda *_: "fixture-token"
    )
    monkeypatch.setattr(providers_cjpy, "_client", lambda token: object())
    monkeypatch.setitem(sys.modules, "cjpy", SimpleNamespace(get_market_data=market_data))
    ranges = {
        "history": {"start_date": "2025-09-11", "end_date": "2026-09-11"},
        "margin": {"start_date": "2026-09-01", "end_date": "2026-09-11"},
    }
    sources = {"history": "tinysoft", "valuation": "wind", "news": "wind", "margin": "wind"}
    workspace = service.asset_workspace
    item = await workspace.create_observation(
        ObservationRequest(
            session_id=sid,
            asset="600519.SH",
            asset_type="stock",
            source="wind",
            sections=["history", "valuation", "holders", "news"],
            start_date="2026-09-01",
            end_date="2026-09-11",
            section_sources=sources,
            section_ranges=ranges,
        ),
        "mixed-section-source-contract",
    )
    await workspace.tasks[item["id"]]
    item = workspace.observation(item["id"])
    assert item["status"] == "partial"
    assert item["request_parameters"]["section_sources"] == sources
    assert item["request_parameters"]["section_ranges"] == ranges
    assert set(item["blocks"]) == {"history", "valuation", "holders", "news"}
    assert item["blocks"]["history"]["dataset"]["provider"] == "tinysoft"
    assert item["blocks"]["history"]["dataset"]["query"]["allow_fallback"] is False
    assert tinysoft_calls[0]["start"] == "2025-09-11"
    assert tinysoft_calls[0]["end"] == "2026-09-11"
    valuation = item["blocks"]["valuation"]
    assert valuation["status"] == "partial", valuation
    assert "partial_fields_missing" in valuation["dataset"]["limitations"]
    assert valuation["requested_source"] == "wind"
    assert valuation["requested_range"] == {}
    assert valuation["dataset"]["query"]["parameters"] == {
        "assets": ["600519.SH"],
        "asset_type": "stock",
        "fields": ["close", "pe_ttm", "pb", "pb_mrq", "ps_ttm", "total_shares"],
    }
    assert item["blocks"]["holders"]["dataset"]["query"]["parameters"] == {
        "asset": "600519.SH",
        "dataset": "holder_data",
        "end_date": "2026-09-11",
    }
    assert item["blocks"]["news"]["status"] == "error"
    assert item["blocks"]["news"]["requested_source"] == "wind"
    assert item["blocks"]["news"]["requested_range"] == {}
    assert [call[0] for call in adapter.calls] == ["snapshot", "holders"]
    # Recover an interrupted block from disk, preserving the frozen request and other blocks.
    service.store.data["asset_observations"][item["id"]]["blocks"]["history"]["status"] = "loading"
    service.store.save()
    service.store = Store(service.store.root)
    recovered = AssetWorkspace(service)
    assert recovered.observation(item["id"])["request_parameters"] == item["request_parameters"]
    assert recovered.observation(item["id"])["blocks"]["history"]["failure_code"] == "interrupted"
    await recovered.refresh_block(item["id"], "history", "mixed-history-refresh")
    await asyncio.gather(*list(recovered.tasks.values()))
    refreshed = recovered.observation(item["id"])
    assert len(tinysoft_calls) == 2
    assert tinysoft_calls[1]["start"] == "2025-09-11"
    assert len(adapter.calls) == 2
    assert refreshed["blocks"]["valuation"] == valuation
    assert refreshed["blocks"]["history"]["requested_range"] == ranges["history"]
    await service.datahub.close()


@pytest.mark.asyncio
async def test_valuation_missing_vendor_fields_remains_partial(wind_workspace, monkeypatch):
    service, sid, adapter = wind_workspace
    monkeypatch.setattr(
        adapter,
        "fetch_market_snapshot",
        lambda **kwargs: adapter._frame(
            "snapshot", kwargs, {"trade_date": "2026-09-11", "close": 1500}
        ),
    )
    item = await _observe_wind(service, sid, "valuation")
    block = item["blocks"]["valuation"]
    assert block["status"] == "partial"
    assert block["dataset"]["provider"] == "wind"
    assert block["dataset"]["query"]["allow_fallback"] is False
    assert block["requested_source"] == "wind"
    assert len(adapter.calls) == 1
    await service.datahub.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("effective_source", ["auto", "wind", "tinysoft", "akshare"])
async def test_effective_section_sources_protect_single_capacity(tmp_path, effective_source):
    from app.research_web.asset_workspace import AssetWorkspace

    store = Store(tmp_path)
    sid = store.create("fingpt", "effective scheduling")["id"]
    active = peak = 0
    sources = []

    async def query(sid, call_id, request):
        nonlocal active, peak
        sources.append(request.source)
        active += 1
        peak = max(peak, active)
        await asyncio.sleep(0.01)
        active -= 1
        return {"status": "empty", "row_count": 0, "sample": []}

    service = SimpleNamespace(
        store=store, datahub=SimpleNamespace(query=query), notify=lambda: None
    )
    workspace = AssetWorkspace(service)
    item = await workspace.create_observation(
        ObservationRequest(
            session_id=sid,
            asset="600519.SH",
            asset_type="stock",
            source="cls",
            sections=["overview", "history"],
            section_sources={"history": effective_source},
        ),
        "mixed-single-capacity-contract",
    )
    await workspace.tasks[item["id"]]
    assert peak == 1
    assert sources == ["cls", effective_source]


@pytest.mark.asyncio
async def test_legacy_saved_observation_reads_without_migration_and_preserves_global_scope(
    wind_workspace,
):
    from app.research_web.asset_workspace import AssetWorkspace

    service, sid, adapter = wind_workspace
    item = await _observe_wind(service, sid, "history", start_date="2025-09-11")
    row = service.store.data["asset_observations"][item["id"]]
    row["request"].pop("section_sources", None)
    row["request"].pop("section_ranges", None)
    row["blocks"]["history"].pop("requested_source", None)
    row["blocks"]["history"].pop("requested_range", None)
    service.store.save()
    before = service.store.index.read_bytes()
    recovered = AssetWorkspace(service)
    public = recovered.observation(item["id"])
    assert service.store.index.read_bytes() == before
    assert public["request_parameters"]["section_sources"] == {}
    assert public["request_parameters"]["section_ranges"] == {}
    assert public["blocks"]["history"]["requested_source"] == "wind"
    assert public["blocks"]["history"]["requested_range"] == {
        "start_date": "2025-09-11",
        "end_date": "2026-09-11",
    }
    await recovered.refresh_block(item["id"], "history", "legacy-exact-scope-refresh")
    await asyncio.gather(*list(recovered.tasks.values()))
    assert (
        recovered.observation(item["id"])["blocks"]["history"]["failure_code"]
        == "workload_too_large"
    )
    assert adapter.calls == []
    await service.datahub.close()


@pytest.mark.asyncio
async def test_old_valuation_admission_checks_every_write_path_before_charging(
    monkeypatch, tmp_path
):
    from unittest.mock import AsyncMock

    from app.research_web.asset_routes import BlockLoadRequest
    from app.research_web.asset_workspace import AssetWorkspace
    from app.research_web.store import StoreError

    query = AsyncMock(return_value={"status": "complete", "dataset_id": "admin-marker"})

    def workspace(name):
        store = Store(tmp_path / name)
        service = SimpleNamespace(
            store=store, datahub=SimpleNamespace(query=query), notify=lambda: None
        )
        return AssetWorkspace(service), store.create("fingpt", name)["id"]

    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "1")
    admin, sid = workspace("admin")
    body = ObservationRequest(
        asset="600000.SH",
        asset_type="stock",
        session_id=sid,
        sections=["valuation"],
        section_sources={"valuation": "wind"},
    )
    oid = (await admin.create_observation(body, "admin-key"))["id"]
    await asyncio.gather(*admin.tasks.values())
    assert admin.observation(oid)["dataset_ids"] == ["admin-marker"]
    query.assert_awaited_once()
    assert query.await_args.args[2].source == "wind"
    query.reset_mock()
    monkeypatch.delenv("RWB_TENANT_PRIMARY")
    user, uid = workspace("alice")
    body = body.model_copy(update={"session_id": uid})
    with pytest.raises(StoreError):
        user.observation(oid)
    own_id = "b" * 36
    user.store.data["asset_observations"][own_id] = {
        "id": own_id,
        "asset": body.asset,
        "asset_type": "stock",
        "source": "wind",
        "request": {},
        "blocks": {"valuation": {"status": "complete", "dataset": {"dataset_id": "own-marker"}}},
    }
    before = user.store.index.read_bytes()
    with pytest.raises(StoreError) as create:
        await user.create_observation(body, "alice-key")
    with pytest.raises(StoreError) as refresh:
        await user.refresh_block(own_id, "valuation", "alice-refresh")
    with pytest.raises(StoreError) as load:
        await user.load_block(
            own_id, "valuation", BlockLoadRequest(refresh=True, source="wind"), "alice-load"
        )
    assert all(exc.value.status == 403 for exc in (create, refresh, load))
    assert user.observation(own_id)["dataset_ids"] == ["own-marker"]
    assert not user.tasks
    assert user.store.index.read_bytes() == before
    query.assert_not_called()
    own_query = AsyncMock(return_value={"status": "complete", "dataset_id": "own-financials"})
    user.service.datahub.query = own_query
    other = body.model_copy(update={"sections": ["financials"]})
    await user.create_observation(other, "alice-other")
    await asyncio.gather(*user.tasks.values())
    own_query.assert_awaited_once()


# Synthetic valuation snapshots and grants. No broker or live data.
SYMBOL = "600000.SH"
DAY = "2026-12-11"
STAMP = "2026-12-11T08:00:00Z"


def _grant():
    snapshot = valuation.SharedSnapshot(
        SYMBOL, "stock_valuation", DAY, STAMP, "synthetic", {"close": 0, "pb": 1, "pe_ttm": 777}
    )
    return valuation.SharedGrant(
        "alice",
        SYMBOL,
        "stock_valuation",
        DAY,
        frozenset({"close", "pb", "pb_mrq"}),
        datetime.now(UTC) + timedelta(hours=1),
        snapshot,
    )


def test_shared_approval_is_bound_to_user_dataset_date_symbol_and_fields():
    grant = _grant()
    denied = valuation.shared_valuation("alice", SYMBOL)
    assert denied["status"] == "denied" and denied["source"] is None
    assert valuation.shared_valuation("alice", SYMBOL, grants=(grant, grant)) == denied
    for invalid in (
        replace(grant, user_id="bob"),
        replace(grant, dataset="other"),
        replace(grant, data_date="2026-12-10"),
        replace(grant, symbol="600001.SH"),
        replace(grant, snapshot=replace(grant.snapshot, symbol="600001.SH")),
        replace(grant, snapshot=replace(grant.snapshot, dataset="other")),
        replace(grant, fields=frozenset()),
        replace(grant, snapshot=replace(grant.snapshot, source="wind")),
    ):
        assert valuation.shared_valuation("alice", SYMBOL, grants=(invalid,)) == denied
    result = valuation.shared_valuation("alice", SYMBOL, grants=(grant,))
    assert result["status"] == "ok" and result["mode"] == "shared"
    assert (result["data_date"], result["collected_at"], result["source"]) == (
        DAY,
        STAMP,
        "synthetic",
    )
    assert result["fields"]["close"] == {"status": "ok", "value": 0}
    assert result["fields"]["pb"]["value"] == 1
    assert result["fields"]["pb_mrq"] == {"status": "missing", "value": None}
    assert result["fields"]["pe_ttm"] == {"status": "denied", "value": None}
    assert "777" not in str(result)
    for status, sample in (
        ("missing", replace(grant, snapshot=None)),
        ("expired", replace(grant, expires_at=datetime.now(UTC))),
    ):
        empty = valuation.shared_valuation("alice", SYMBOL, grants=(sample,))
        assert empty["status"] == status and empty["fields"]["close"]["status"] == status
        assert all(field["value"] is None for field in empty["fields"].values())


def test_personal_contract_is_minimal_and_never_substitutes_fields_or_dates():
    query = valuation.personal_query(SYMBOL, "wind")
    assert query == {
        "source": "wind",
        "symbol": SYMBOL,
        "capability": "personal_valuation",
        "fields": ["close", "pe_ttm", "pb", "pb_mrq", "ps_ttm", "total_shares"],
    }
    for symbol, source in [
        ("000001.SH", "wind"),
        ("600000.SZ", "wind"),
        (SYMBOL, "auto"),
        (SYMBOL, "admin"),
        (SYMBOL + ",600001.SH", "wind"),
    ]:
        with pytest.raises(ValueError):
            valuation.personal_query(symbol, source)
    payload = {
        "data_date": None,
        "collected_at": STAMP,
        "fields": {
            "pb": {"status": "ok", "value": 0},
            "close": {"status": "expired", "value": None},
            "ps_ttm": {"status": "unsupported", "value": None},
            "pe_ttm": {"status": "denied", "value": None},
        },
    }
    result = valuation.personal_valuation(SYMBOL, "wind", payload)
    assert result["mode"] == "personal" and result["data_date"] is None
    assert result["fields"]["pb_mrq"] == {"status": "missing", "value": None}
    assert result["fields"]["pb"]["value"] == 0
    assert {k: result["fields"][k] for k in payload["fields"]} == payload["fields"]
    for extra in (
        {"rows": []},
        {"error": "private"},
        {"data_date": "2026-02-30"},
        {"collected_at": "2026-12-11X08:00:00"},
        {"fields": {"unknown": {}}},
        {"fields": {"pb_mrq": {"status": "ok", "value": 1}}},
        {"fields": {"pb": {"status": "ok", "value": 1, "notes": "private"}}},
        {"fields": {"pb": {"status": "denied", "value": 1}}},
        *(
            {"fields": {"pb": {"status": "ok", "value": v}}}
            for v in (False, float("nan"), float("inf"), "private", 10**400)
        ),
    ):
        with pytest.raises(ValueError) as error:
            valuation.personal_valuation(SYMBOL, "wind", {**payload, **extra})
        assert "private" not in str(error.value)


def test_valuation_pilot_binds_approval_to_account_grant_and_generation():
    pilot = valuation.ValuationPilot()
    now = datetime.now(UTC)
    until = now + timedelta(minutes=5)
    assert not pilot.has_personal("alice")
    with pytest.raises(ValueError, match="invalid_personal_valuation_approval"):
        pilot.allow_personal("alice", "grant", until.replace(tzinfo=None))
    pilot.allow_personal("alice", "grant", until)
    first = pilot.personal_binding("alice", "grant")
    assert first is not None and pilot.personal_binding("alice", "grant") is first
    assert pilot.has_personal("alice") and not pilot.has_personal("bob")
    assert not pilot.permits_personal("bob", "grant")
    assert not pilot.permits_personal("alice", "other")
    pilot.revoke_personal("alice", "grant")
    assert not pilot.permits_personal("alice", "grant")
    pilot.allow_personal("alice", "grant", until)
    assert pilot.permits_personal("alice", "grant")
    assert pilot.personal_binding("alice", "grant") is not first
    pilot.allow_personal("alice", "grant", now)
    assert not pilot.has_personal("alice") and not pilot.permits_personal("alice", "grant")


def test_shared_pilot_gateway_freezes_only_approved_fields_and_revokes_live(tmp_path):
    import secrets
    from unittest.mock import AsyncMock

    from app.research_web.multiuser.accounts import AccountStore
    from app.research_web.multiuser.gateway import COOKIE, create_gateway

    origin = "https://rwb.tail1234.ts.net"
    root = tmp_path / "server"
    root.mkdir(mode=0o700)
    accounts = AccountStore(root)
    pilot = valuation.ValuationPilot()
    pool = SimpleNamespace(primary_user_id="primary", backend_for=AsyncMock(), close=AsyncMock())
    app = create_gateway(accounts, pool, origin=origin, valuation_pilot=pilot, mcp_enabled=False)
    app.state.data_bridge.dispatch = AsyncMock()
    with TestClient(app, base_url=origin) as client:

        def page(name):
            password = secrets.token_urlsafe(24)
            user = accounts.create_user(name, password, role="user")
            token, _ = accounts.login(name, password)
            headers = {
                "Cookie": f"{COOKIE}={token}",
                "Origin": origin,
                "X-RWB-Page-User": user.id,
            }
            me = client.get("/api/server/me", headers=headers)
            assert me.status_code == 200
            headers["X-RWB-Valuation-Session"] = me.json()["valuation_session"]
            return headers

        def read(headers):
            response = client.get(
                "/api/server/me/valuation/shared", headers=headers, params={"symbol": SYMBOL}
            )
            assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
            return response.json()

        alice, bob = page("alice"), page("bob")
        grant = replace(_grant(), user_id=alice["X-RWB-Page-User"])
        denied = read(alice)
        assert denied["status"] == "denied"
        with pytest.raises(ValueError, match="invalid_valuation_publication"):
            pilot.publish(replace(grant, snapshot=replace(grant.snapshot, source="wind")))
        pilot.publish(grant)
        with pytest.raises(ValueError, match="duplicate_valuation_publication"):
            pilot.publish(grant)
        grant.snapshot.values["close"] = 777
        result = read(alice)
        assert result["fields"]["close"] == {"status": "ok", "value": 0}
        assert result["fields"]["pe_ttm"]["status"] == "denied" and "777" not in str(result)
        assert read(bob) == denied
        pilot.revoke_shared(grant.user_id, SYMBOL)
        assert read(alice) == denied
        pilot.publish(replace(grant, expires_at=datetime.now(UTC)))
        assert read(alice)["status"] == "expired"
        pilot.revoke_shared(grant.user_id, SYMBOL)
        pilot.publish(replace(grant, snapshot=None))
        assert read(alice)["status"] == "missing"
        pool.backend_for.assert_not_called()
        app.state.data_bridge.dispatch.assert_not_called()


def mapped(symbol, scope, *, fund_ids=frozenset(), allowed=True):
    now = datetime.now(UTC)
    evidence = Evidence("catalog", "record", now, now)
    company = Subject("company", "c1")
    stock = Subject("security", symbol)
    resolution = resolve_subject(
        stock,
        at=now,
        identifiers=[
            Identifier(company, "name", "name", evidence),
            Identifier(stock, "code", symbol, evidence),
        ],
        issuances=[Issuance(company, stock, evidence)],
        authorized=lambda _: allowed,
        covered=True,
    )
    return resolve_asset_scope(scope, resolution, reference_version="revision1", fund_ids=fund_ids)


def test_scope_boundaries():
    assert mapped("A", "issuer").applies_to(mapped("H", "issuer"))
    assert not mapped("A", "security").applies_to(mapped("H", "security"))
    assert not mapped("A", "issuer").applies_to(mapped("A", "security"))
    etf = mapped("ETF", "fund", fund_ids=frozenset({"f1"}))
    assert etf.fund_id == "f1" and not mapped("A", "issuer").applies_to(etf)
    assert mapped("ETF", "issuer", fund_ids=frozenset({"f1"})).match_status == "pending"
    assert mapped("A", "issuer", allowed=False) == AssetRef(scope="issuer")
    assert mapped("A", "issuer", fund_ids=None).match_status == "pending"
    with pytest.raises(ValueError):
        AssetRef(scope="security", security_id="a")
    with pytest.raises(ValueError):
        AssetRef(scope="issuer", issuer_id="a", match_status="matched")


def test_explicit_promotion_and_retry(tmp_path):
    store = Store(tmp_path)
    store.data["asset_notes"]["n"] = {"id": "n", "asset": "ABC.US", "text": "profit"}
    logic = Mock()
    logic.access_asset_claim.side_effect = lambda cid, body, **kw: {"id": cid}
    logic.create_asset_claim.side_effect = lambda body, **kw: {"id": kw["space_id"] + "-claim"}

    def promote(space="one", allowed=True, confirmed=True, matched=True):
        return promote_asset_note(
            store,
            logic,
            "n",
            space_id=space,
            authorize=lambda s: allowed,
            confirmed=confirmed,
            scope="issuer",
            resolve=lambda s, a, k: mapped(a, k, allowed=matched),
        )

    for args in ({"allowed": False}, {"confirmed": False}, {"matched": False}):
        with pytest.raises(StoreError):
            promote(**args)
    logic.create_asset_claim.assert_not_called()
    assert promote() == promote()
    assert logic.create_asset_claim.call_count == 1
    assert logic.access_asset_claim.call_count == 1
    assert logic.create_asset_claim.call_args.args[0].intake_batch_id == "n"
    assert promote("two")["claim_id"] == "two-claim"
    assert Store(tmp_path).data["asset_claim_links"]["one"]["n"]["claim_id"] == "one-claim"
    assert "claim_id" not in store.data["asset_notes"]["n"]
    with pytest.raises(StoreError):
        promote(allowed=False)


def test_save_failure_and_retry(tmp_path, monkeypatch):
    store = Store(tmp_path)
    store.data["asset_notes"]["n"] = {"id": "n", "asset": "ABC.US", "text": "profit"}
    logic = Mock()
    logic.access_asset_claim.return_value = {"id": "claim"}
    logic.create_asset_claim.return_value = {"id": "claim"}

    def promote():
        return promote_asset_note(
            store,
            logic,
            "n",
            space_id="space",
            authorize=lambda _: True,
            confirmed=True,
            scope="security",
            resolve=lambda s, a, k: mapped(a, k),
        )

    with monkeypatch.context() as patch:
        patch.setattr(store, "save", Mock(side_effect=StoreError("failed")))
        with pytest.raises(StoreError):
            promote()
    assert "n" not in store.data["asset_claim_links"]["space"]
    result = promote()
    result["asset_ref"]["security_id"] = "changed"
    assert promote()["asset_ref"]["security_id"] == "ABC.US"
    assert logic.create_asset_claim.call_count == 2
    assert logic.access_asset_claim.call_count == 1
