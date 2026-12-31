"""Offline DataHub boundaries using actual-shaped provider payloads, never live data."""

import asyncio
import importlib
import json
import os
import sqlite3
import threading
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest

from app.research_web.store import Store, StoreError


def test_datahub_module_exists():
    assert (
        Path(__file__).parents[2] / "app/research_web/datahub/__init__.py"
    ).exists(), "DataHub implementation missing"


@pytest.fixture
def hub_module(monkeypatch, tmp_path):
    from app.research_web.datahub import catalog

    monkeypatch.setattr(catalog, "CNSTOCK_ARCHIVE", tmp_path / "archive.db")
    path = Path(__file__).parents[2] / "app/research_web/datahub/__init__.py"
    assert path.exists(), "DataHub implementation missing"
    return importlib.import_module("app.research_web.datahub")


def nav_row(day, value="1.2"):
    return {"FSRQ": day, "DWJZ": value, "LJJZ": " ", "JZZZL": "--", "FHSP": ""}


def nav_page(rows, total, index=1, size=20):
    return {
        "ErrCode": 0,
        "TotalCount": total,
        "PageSize": size,
        "PageIndex": index,
        "Data": {"LSJZList": rows, "FundType": "002"},
    }


def query(module, *, refresh=False, **kw):
    return module.BusinessQuery(
        capability="fund_data",
        source="eastmoney_fund",
        refresh=refresh,
        parameters={
            "dataset": "nav",
            "code": "000001",
            "start_date": "2025-01-01",
            "end_date": "2025-12-31",
            **kw,
        },
    )


def make_hub(module, tmp_path, handler):
    store = Store(tmp_path)
    sid = store.create("claw", "test")["id"]
    return module.DataHub(store, transport=httpx.MockTransport(handler)), store, sid


def test_configuration_digest_changes_without_exposing_safe_input(hub_module, tmp_path):
    hub = hub_module.DataHub(Store(tmp_path))
    safe_status = {
        "configured": True,
        "host": "database.internal",
        "secret_configured": False,
    }
    hub.connections.source_status = lambda _source_id: safe_status
    before = hub.source_configuration_digest("mysql")
    safe_status["secret_configured"] = True
    after = hub.source_configuration_digest("mysql")

    assert len(before) == 64 and len(after) == 64
    assert before != after
    assert "database.internal" not in before + after


@pytest.mark.asyncio
async def test_catalog_handles_probe_insert_during_digest_check(hub_module, tmp_path):
    hub = hub_module.DataHub(Store(tmp_path))
    digest = hub.source_configuration_digest
    entered = threading.Event()
    resume = threading.Event()

    def pause_first_digest(source_id):
        if not entered.is_set():
            entered.set()
            assert resume.wait(5), "catalog blocked concurrent probe registration"
        return digest(source_id)

    try:
        await hub.run_probe("cnstock", "initial-probe")
        hub.source_configuration_digest = pause_first_digest
        reader = asyncio.create_task(asyncio.to_thread(hub.catalog))
        try:
            assert await asyncio.to_thread(entered.wait, 5)
            pending = hub.start_probe("cnstock", "concurrent-probe")
        finally:
            resume.set()
        assert (await reader)["sources"]
        result = await hub.run_probe("cnstock", "concurrent-probe")
        assert result["id"] == pending["id"]
        assert result["status"] == "completed"
    finally:
        await hub.close()


@pytest.mark.asyncio
async def test_probe_reads_are_detached_from_retained_state(hub_module, tmp_path):
    hub = hub_module.DataHub(Store(tmp_path))
    try:
        observed = []
        hub.add_probe_listener(lambda _source, snapshot: snapshot.clear())
        hub.add_probe_listener(lambda _source, snapshot: observed.append(snapshot))
        record = await hub.run_probe("cnstock", "snapshot-probe")
        original = record.copy()
        assert observed == [original]
        record["status"] = "cancelled"
        hub.probe(record["id"])["health"] = "corrupt"
        hub.start_probe("cnstock", "snapshot-probe")["failure_code"] = "corrupt"
        latest = hub._latest_probes()["cnstock"]
        assert latest == original
        latest.clear()
        assert hub.probe(original["id"]) == original
    finally:
        await hub.close()


@pytest.mark.asyncio
async def test_cancelled_probe_waiter_releases_retention_guard(hub_module, tmp_path):
    started = asyncio.Event()
    release = asyncio.Event()

    async def probe_runner(*_args):
        started.set()
        await release.wait()
        return {"health": "healthy"}

    hub = hub_module.DataHub(Store(tmp_path), probe_runner=probe_runner)
    hub.connections.source_configuration = lambda _: SimpleNamespace(
        model_dump=lambda: {"preferred_adapter": "auto"}
    )
    hub.connections.statuses = dict
    try:
        waiter = asyncio.create_task(hub.run_probe("wind", "cancel-waiter"))
        await asyncio.wait_for(started.wait(), 5)
        pending = hub.start_probe("wind", "cancel-waiter")
        waiter.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiter
        assert not hub._probe_waiters
        release.set()
        result = await hub.run_probe("wind", "cancel-waiter")
        assert result["id"] == pending["id"]
        assert result["health"] == "healthy"
        assert pending["status"] == "checking"
        assert not hub._probe_waiters
    finally:
        release.set()
        await hub.close()


@pytest.mark.asyncio
async def test_probe_retention_bounds_records_and_idempotency_keys(hub_module, tmp_path):
    now = [100.0]
    hub = hub_module.DataHub(
        Store(tmp_path),
        probe_ttl_seconds=10,
        max_retained_probes=2,
        monotonic_clock=lambda: now[0],
    )
    completed = []
    for key in ("probe-key-one", "probe-key-two", "probe-key-three"):
        completed.append(await hub.run_probe("cnstock", key))

    assert len(hub.probes) == 2
    assert len(hub.probe_keys) == 2
    with pytest.raises(StoreError, match="检测记录不存在"):
        hub.probe(completed[0]["id"])
    replay = hub.start_probe("cnstock", "probe-key-three")
    assert replay["id"] == completed[-1]["id"]

    now[0] += 11
    with pytest.raises(StoreError, match="检测记录不存在"):
        hub.probe(completed[-1]["id"])
    assert hub.probe_keys == {}
    await hub.close()


@pytest.mark.asyncio
async def test_out_of_order_probe_completion_protects_awaited_result(hub_module, tmp_path):
    first_started = asyncio.Event()
    release_first = asyncio.Event()
    calls = 0

    async def probe_runner(_source_id, _configuration, _read_secret):
        nonlocal calls
        calls += 1
        if calls == 1:
            first_started.set()
            await release_first.wait()
        return {"health": "healthy", "failure_code": None}

    hub = hub_module.DataHub(
        Store(tmp_path),
        probe_runner=probe_runner,
        max_retained_probes=1,
    )
    hub.connections.source_configuration = lambda _source_id: SimpleNamespace(
        model_dump=lambda: {"preferred_adapter": "auto"}
    )
    hub.connections.statuses = lambda: {
        "wind": {
            "configured": True,
            "secret_configured": False,
            "credential_store_available": True,
            "restart_required": False,
            "failure_code": None,
        }
    }

    slow_task = asyncio.create_task(hub.run_probe("wind", "out-of-order-slow"))
    await first_started.wait()
    fast = await hub.run_probe("wind", "out-of-order-fast")
    release_first.set()
    slow = await slow_task

    assert slow["status"] == "completed"
    assert hub.probe(slow["id"])["id"] == slow["id"]
    with pytest.raises(StoreError, match="检测记录不存在"):
        hub.probe(fast["id"])
    assert len(hub.probes) == 1
    await hub.close()


def test_legacy_query_class_is_retired(hub_module):
    from app.research_web.datahub import contracts

    assert not hasattr(contracts, "Query")
    assert not hasattr(hub_module, "Query")


@pytest.mark.parametrize(
    "overrides",
    [
        {"start_date": "2025-01-01"},
        {"start_date": "2025-02-30", "end_date": "2025-03-01"},
        {"start_date": "2025-03-01", "end_date": "2025-01-01"},
        {"start_date": "2000-01-01", "end_date": "2025-01-01"},
        {
            "start_date": "2025-01-01",
            "end_date": (datetime.now(UTC).date() + timedelta(days=2)).isoformat(),
        },
        {"limit": 101},
        {"limit": True},
        {"url": "https://evil.test"},
        {"session": "other"},
        {"code": "../xx"},
        {"year": 2025},
    ],
)
def test_query_rejects_untrusted_or_invalid_business_arguments(hub_module, overrides):
    from app.research_web.datahub.broker import resolve

    with pytest.raises((ValueError, StoreError)):
        bq = hub_module.BusinessQuery(
            capability="fund_data",
            source="eastmoney_fund",
            parameters={"dataset": "nav", "code": "000001", **overrides},
        )
        resolve(bq, environ={})


@pytest.mark.asyncio
async def test_actual_twenty_row_pages_are_drained_and_snapshot_is_scoped(hub_module, tmp_path):
    rows = [nav_row((date(2025, 12, 31) - timedelta(days=i)).isoformat()) for i in range(43)]
    requests = []

    def respond(request):
        requests.append(request)
        page = int(request.url.params["pageIndex"])
        assert request.url.params["pageSize"] == "100"
        return httpx.Response(200, json=nav_page(rows[(page - 1) * 20 : page * 20], 43, page))

    hub, store, sid = make_hub(hub_module, tmp_path, respond)
    result = await hub.query(sid, "call-1", query(hub_module))
    assert result["status"] == "complete"
    assert (result["row_count"], result["pages_fetched"], result["provider_total"]) == (
        43,
        3,
        43,
    )
    assert result["pagination_complete"] is True
    assert len(result["sample"]) <= 3
    did = result["dataset_id"]
    assert len(hub.rows(sid, did, 0, 20)["items"]) == 20
    detail = hub.detail(sid, did)
    assert detail["actual_range"] == {
        "start_date": "2025-11-19",
        "end_date": "2025-12-31",
    }
    assert detail["fields"]["unit_nav"]["currency"] is None
    assert len(detail["raw_files"]) == 3
    assert all(item["sha256"] for item in detail["files"])
    assert not any("datasets" in str(item) for item in store.files(sid))
    other = store.create("claw", "other")["id"]
    with pytest.raises(StoreError):
        hub.detail(other, did)
    parsed = store.directory(sid) / detail["files"][0]["path"]
    parsed.write_text("corrupt")
    with pytest.raises(StoreError, match="校验"):
        hub.rows(sid, did, 0, 20)
    await hub.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "problem,expected",
    [
        ("same", "partial"),
        ("conflict", "partial"),
        ("total", "partial"),
        ("repeat", "partial"),
        ("bad", "partial"),
        ("http", "partial"),
    ],
)
async def test_pagination_inconsistencies_never_become_complete(
    hub_module, tmp_path, problem, expected
):
    calls = 0

    def respond(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            return httpx.Response(
                200,
                json=nav_page([nav_row("2025-12-31"), nav_row("2025-12-30")], 4, size=2),
            )
        if problem == "http":
            return httpx.Response(503)
        rows = [nav_row("2025-12-30"), nav_row("2025-12-29")]
        if problem == "conflict":
            rows[0]["DWJZ"] = "3.4"
        if problem == "repeat":
            rows = [nav_row("2025-12-31"), nav_row("2025-12-30")]
        if problem == "bad":
            rows[1]["DWJZ"] = "NaN"
        return httpx.Response(200, json=nav_page(rows, 5 if problem == "total" else 4, calls, 2))

    hub, _, sid = make_hub(hub_module, tmp_path, respond)
    result = await hub.query(sid, "call-1", query(hub_module))
    assert result["status"] == expected
    assert calls == 2
    assert result["pagination_complete"] is (problem == "same")
    assert result["limitations"]
    if problem == "same":
        assert result["row_count"] == 3
    if problem == "conflict":
        assert "2025-12-30" not in [
            r["date"] for r in hub.rows(sid, result["dataset_id"], 0, 20)["items"]
        ]
    await hub.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("payload,status", [(nav_page([], 0), "empty"), ({"ErrCode": 1}, "failed")])
async def test_empty_is_distinct_from_failed(hub_module, tmp_path, payload, status):
    hub, _, sid = make_hub(hub_module, tmp_path, lambda r: httpx.Response(200, json=payload))
    result = await hub.query(sid, "empty", query(hub_module))
    assert result["status"] == status
    assert result["row_count"] == 0
    assert result["pagination_complete"] is (status == "empty")
    await hub.close()


@pytest.mark.asyncio
async def test_cache_refresh_same_call_and_restart_receipts(hub_module, tmp_path):
    calls = 0

    def respond(request):
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=nav_page([nav_row("2025-12-31")], 1))

    hub, _, sid = make_hub(hub_module, tmp_path, respond)
    first = await hub.query(sid, "first", query(hub_module))
    cached = await hub.query(sid, "second", query(hub_module))
    assert cached["dataset_id"] == first["dataset_id"] and cached["cache_hit"]
    assert cached["retrieved_at"] == first["retrieved_at"]
    refreshed = await hub.query(sid, "third", query(hub_module, refresh=True))
    assert refreshed["dataset_id"] != first["dataset_id"] and not refreshed["cache_hit"]
    assert calls == 2
    with pytest.raises(StoreError):
        await hub.query(
            sid,
            "first",
            hub_module.BusinessQuery(
                capability="fund_data",
                source="eastmoney_fund",
                parameters={"dataset": "nav", "code": "000002"},
            ),
        )
    await hub.close()
    restarted = hub_module.DataHub(Store(tmp_path), transport=httpx.MockTransport(respond))
    assert (await restarted.query(sid, "first", query(hub_module)))["dataset_id"] == first[
        "dataset_id"
    ]
    assert calls == 2
    other = restarted.store.create("claw", "other")["id"]
    # A different session never reuses the first session's data.
    assert (await restarted.query(other, "first", query(hub_module)))["dataset_id"] != first[
        "dataset_id"
    ]
    await restarted.close()


@pytest.mark.asyncio
async def test_cancel_and_shutdown_stop_http_and_never_publish(hub_module, tmp_path):
    started = asyncio.Event()
    stopped = asyncio.Event()

    async def respond(request):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            stopped.set()

    hub, _, sid = make_hub(hub_module, tmp_path, respond)
    task = asyncio.create_task(hub.query(sid, "cancel-me", query(hub_module)))
    await started.wait()
    await hub.cancel(sid, "cancel-me")
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stopped.is_set() and hub.list(sid) == []
    with pytest.raises(StoreError):
        await hub.query(sid, "cancel-me", query(hub_module))
    started.clear()
    task = asyncio.create_task(hub.query(sid, "shutdown", query(hub_module)))
    await started.wait()
    await hub.close()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert hub.list(sid) == []


@pytest.mark.asyncio
async def test_legacy_limit_is_a_snapshot_not_all_history(hub_module, tmp_path):
    hub, _, sid = make_hub(
        hub_module,
        tmp_path,
        lambda r: httpx.Response(200, json=nav_page([nav_row("2025-12-31")], 1000)),
    )
    result = await hub.query(
        sid,
        "legacy",
        hub_module.BusinessQuery(
            capability="fund_data",
            source="eastmoney_fund",
            parameters={"dataset": "nav", "code": "000001", "limit": 20},
        ),
    )
    assert result["pages_fetched"] == 1 and not result["pagination_complete"]
    assert result["status"] == "snapshot"
    await hub.close()


def test_private_configuration_rejects_links_permissions_and_remote_addresses(hub_module, tmp_path):
    config = hub_module.load_control(tmp_path, "http://127.0.0.1:18088")
    path = tmp_path / ".control/datahub.json"
    assert len(config["token"]) >= 43 and path.stat().st_mode & 0o777 == 0o600
    assert hub_module.load_control(tmp_path)["token"] == config["token"]
    path.chmod(0o644)
    with pytest.raises(StoreError):
        hub_module.load_control(tmp_path)
    path.chmod(0o600)
    os.link(path, tmp_path / "linked")
    with pytest.raises(StoreError):
        hub_module.load_control(tmp_path)
    for url in [
        "https://evil.test",
        "http://127.0.0.1:8088/x",
        "http://user@127.0.0.1:8088",
        "http://127.0.0.1:8088?x=1",
    ]:
        with pytest.raises(StoreError):
            hub_module.load_control(tmp_path / "new", url)


def test_windows_control_fallback_preserves_token_and_rejects_reparse_points(tmp_path):
    security = importlib.import_module("app.research_web.datahub.security")
    root = tmp_path / "windows-control"
    first = security._windows_control(root, "http://127.0.0.1:18088")
    second = security._windows_control(root, None)

    assert second == first
    assert len(first["token"]) >= 43

    path = root / ".control" / "datahub.json"
    original = root / "control-original.json"
    path.replace(original)
    try:
        path.symlink_to(original)
    except OSError:
        pytest.skip("host does not allow symlink creation")
    with pytest.raises(StoreError):
        security._windows_control(root, None)


def test_windows_path_fallback_reads_and_atomically_replaces_owned_files(tmp_path):
    security = importlib.import_module("app.research_web.datahub.security")
    root = tmp_path / "windows-data"
    root.mkdir()

    with security._windows_directory(
        root, (".control", "snapshots"), create=True, private=True
    ) as folder:
        security.write_new(folder, "record.json", security.json_bytes({"value": "旧"}))
        security.atomic_json(folder, "record.json", {"value": "新"})
        assert json.loads(security.read_file(folder, "record.json", private=True)) == {
            "value": "新"
        }


@pytest.mark.asyncio
async def test_windows_path_fallback_publishes_complete_snapshot(hub_module, tmp_path, monkeypatch):
    security = importlib.import_module("app.research_web.datahub.security")
    snapshots = importlib.import_module("app.research_web.datahub.snapshots")
    monkeypatch.setattr(snapshots, "directory", security._windows_directory)
    hub, _, sid = make_hub(
        hub_module,
        tmp_path,
        lambda request: httpx.Response(200, json=nav_page([nav_row("2025-12-31")], 1)),
    )

    result = await hub.query(sid, "windows-path", query(hub_module))

    assert result["status"] == "complete"
    assert hub.detail(sid, result["dataset_id"])["row_count"] == 1
    await hub.close()


@pytest.mark.asyncio
async def test_provider_size_deadline_and_page_cap(hub_module, tmp_path, monkeypatch):
    providers = importlib.import_module("app.research_web.datahub.providers")
    monkeypatch.setattr(providers, "MAX_PAGES", 2)

    def respond(request):
        page = int(request.url.params["pageIndex"])
        return httpx.Response(200, json=nav_page([nav_row(f"2025-12-{32 - page:02d}")], 4, page, 1))

    hub, _, sid = make_hub(hub_module, tmp_path, respond)
    result = await hub.query(sid, "cap", query(hub_module))
    assert result["status"] == "partial" and result["pages_fetched"] == 2
    await hub.close()

    async def slow(request):
        await asyncio.Event().wait()

    monkeypatch.setattr(providers, "DEADLINE", 0.01)
    hub = hub_module.DataHub(Store(tmp_path), transport=httpx.MockTransport(slow))
    result = await hub.query(sid, "timeout", query(hub_module, refresh=True))
    assert result["status"] == "failed" and "deadline" in str(result["limitations"])
    await hub.close()
    hub = hub_module.DataHub(
        Store(tmp_path),
        transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"x" * 1048577)),
    )
    result = await hub.query(sid, "size", query(hub_module, refresh=True))
    assert result["status"] == "failed"
    await hub.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "source,payload,expected",
    [
        (
            "fund_profile",
            '<table class="info"><tr><th>基金全称</th><td>测试基金</td><th>业绩比较基准</th><td>指数70%</td></tr><tr><th>销售服务费率</th><td>---</td></tr></table>',
            "测试基金",
        ),
        (
            "fund_distributions",
            "<table><tr><th>年份</th><th>权益登记日</th><th>除息日</th><th>每10份分红</th><th>分红发放日</th></tr><tr><td>2025年</td><td>2025-09-22</td><td>2025-09-22</td><td>每10份派现金0.1000元</td><td>2025-09-23</td></tr></table>",
            "0.1000",
        ),
        (
            "fund_holdings",
            'var apidata={ content: "<div><h4 class=\\"t\\">2025年4季度股票投资明细 截止至2025-12-31</h4><table><tr><th>序号</th><th>股票代码</th><th>股票名称</th><th>占净值比例</th><th>持股数（万股）</th><th>持仓市值（万元）</th></tr><tr><td>1</td><td>600001</td><td>测试</td><td>4.57%</td><td>22.00</td><td>13,420.00</td></tr></table></div>",arryear:[2025]};',
            "2025-12-31",
        ),
    ],
)
async def test_verified_supplemental_tables_preserve_original_units(
    hub_module, tmp_path, source, payload, expected
):
    hub, _, sid = make_hub(hub_module, tmp_path, lambda r: httpx.Response(200, text=payload))
    result = await hub.query(
        sid,
        "supplement",
        hub_module.BusinessQuery(
            capability="fund_data",
            source="eastmoney_fund",
            parameters={"dataset": source, "code": "000001"},
        ),
    )
    assert result["status"] == "snapshot", result
    rows = hub.rows(sid, result["dataset_id"], 0, 100)["items"]
    assert expected in json.dumps(rows, ensure_ascii=False)
    assert "benchmark_timeseries" in result["missing"]
    await hub.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("original", ["每10份派现金0.1000美元", "每10份派现金0.1000元", "---"])
async def test_distribution_currency_is_unverified_and_original_is_preserved(
    hub_module, tmp_path, original
):
    payload = (
        "<table><tr><th>权益登记日</th><th>除息日</th><th>每10份分红</th>"
        "<th>分红发放日</th></tr><tr><td>2025-09-22</td><td>2025-09-22</td>"
        f"<td>{original}</td><td>2025-09-23</td></tr></table>"
    )
    hub, _, sid = make_hub(hub_module, tmp_path, lambda r: httpx.Response(200, text=payload))
    result = await hub.query(
        sid,
        "distribution-currency",
        hub_module.BusinessQuery(
            capability="fund_data",
            source="eastmoney_fund",
            parameters={"dataset": "distributions", "code": "000001"},
        ),
    )
    assert result["status"] == "snapshot"
    assert result["fields"]["每10份分红"]["currency"] is None
    assert "verified_currency" in result["missing"]
    assert hub.rows(sid, result["dataset_id"])["items"][0]["每10份分红"] == original
    await hub.close()


@pytest.mark.asyncio
async def test_real_holdings_headers_with_breaks_and_profile_asset_label(hub_module, tmp_path):
    html = '<h4 class="t">2025年4季度股票投资明细 截止至2025-12-31</h4><table><tr><th>股票代码</th><th>股票名称</th><th>占净值<br/>比例</th><th>持股数<br/>（万股）</th><th>持仓市值<br/>（万元）</th></tr><tr><td>600001</td><td>测试</td><td>4.57%</td><td>22.00</td><td>13,420.00</td></tr></table>'
    hub, _, sid = make_hub(
        hub_module,
        tmp_path,
        lambda r: httpx.Response(
            200, text="var apidata={ content:" + json.dumps(html) + ",arryear:[2025]};"
        ),
    )
    result = await hub.query(
        sid,
        "real-header",
        hub_module.BusinessQuery(
            capability="fund_data",
            source="eastmoney_fund",
            parameters={"dataset": "holdings", "code": "000001", "year": 2025},
        ),
    )
    assert result["status"] == "snapshot"
    assert result["row_count"] == 1
    assert any(value["unit"] == "万股" for value in result["fields"].values())
    await hub.close()
    hub = hub_module.DataHub(
        Store(tmp_path),
        transport=httpx.MockTransport(
            lambda r: httpx.Response(
                200,
                text='<table class="info"><tr><th>净资产规模</th><td>12亿元（截止至：2026年06月30日）</td></tr></table>',
            )
        ),
    )
    result = await hub.query(
        sid,
        "profile-real",
        hub_module.BusinessQuery(
            capability="fund_data",
            source="eastmoney_fund",
            parameters={"dataset": "profile", "code": "000001"},
        ),
    )
    assert result["status"] == "snapshot"
    assert result["sample"][0]["field"] == "净资产规模"
    await hub.close()


def test_csv_preserves_json_but_escapes_formula_text_and_not_numeric_values(hub_module):
    from app.research_web.datahub.snapshots import csv_bytes

    text = csv_bytes([{"text": "=1+1", "n": -2.3, "original_numeric": "-2.3"}]).decode("utf-8-sig")
    assert "'=1+1" in text and "'-2.3" not in text
    assert csv_bytes([{"=1+1": "x"}]).decode("utf-8-sig").startswith("'=1+1")


@pytest.mark.asyncio
async def test_cancel_before_query_and_dataset_symlink_hardlink_rejection(hub_module, tmp_path):
    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(200, json=nav_page([nav_row("2025-12-31")], 1))

    hub, store, sid = make_hub(hub_module, tmp_path, respond)
    await hub.cancel(sid, "before")
    with pytest.raises(StoreError):
        await hub.query(sid, "before", query(hub_module))
    assert calls == []
    result = await hub.query(sid, "one", query(hub_module))
    path = store.directory(sid) / result["files"][0]["path"]
    os.link(path, tmp_path / "hardlink")
    with pytest.raises(StoreError):
        hub.detail(sid, result["dataset_id"])
    (tmp_path / "hardlink").unlink()
    saved = path.read_bytes()
    path.unlink()
    (tmp_path / "external").write_bytes(saved)
    path.symlink_to(tmp_path / "external")
    with pytest.raises(StoreError):
        hub.detail(sid, result["dataset_id"])
    await hub.close()


@pytest.mark.asyncio
async def test_alphadesk_registered_only_named_local_queries(monkeypatch):
    from app.research_web.datahub import providers
    from app.research_web.datahub.external_sources import catalog_entries
    from app.research_web.datahub.task_contracts import business_query

    def query(dataset, **args):
        return business_query(
            "query_external_dataset",
            {
                "request_id": "fingpt-case-001",
                "source": "ext_alphadesk",
                "dataset": dataset,
                "arguments_json": args,
            },
        )[1]

    calls = []

    def respond(request):
        calls.append(request)
        assert request.url.host == "127.0.0.1" and request.url.port == 3010
        if request.method == "GET":
            return httpx.Response(
                200,
                json={
                    "question": "历史测试",
                    "mode": "agent",
                    "events": [
                        {"event": "_cot", "data": {"content": "excluded"}},
                        {"event": "_qa", "data": {"content": "initial"}},
                        {"event": "update", "data": {"id": "_qa_retract"}},
                        {"event": "_qa", "data": {"content": "final"}},
                        {
                            "event": "answer_source",
                            "data": {"content": [{"title": "S1", "url": "javascript:test"}]},
                        },
                    ],
                },
            )
        assert request.url.path == "/api/capabilities/call"
        assert json.loads(request.content) == {
            "name": "search_glossary",
            "arguments": {"query": "ETF", "limit": 2},
        }
        return httpx.Response(200, json={"ok": True, "result": {"data": ["ETF"]}})

    transport = httpx.MockTransport(respond)
    sources, bindings = catalog_entries()
    assert next(s for s in sources if s["id"] == "ext_alphadesk")["auth_type"] == "local"
    datasets = next(b for b in bindings if b["source_id"] == "ext_alphadesk")["datasets"]
    assert "search_glossary" in datasets and "get_realtime_quote" not in datasets
    lookup = query("search_glossary", query="ETF", limit="2")
    with monkeypatch.context() as preview:
        preview.setenv("RWB_DEV_PREVIEW_PRIVATE_ORIGIN", "https://preview.invalid")
        assert (await providers.fetch(lookup, transport=transport)).status == "failed"
        assert not calls

    # Model an isolated host for the MockTransport cases, independent of the test runner.
    monkeypatch.delenv("RWB_DEV_PREVIEW_PRIVATE_ORIGIN", raising=False)
    monkeypatch.delenv("RESEARCH_WEB_PRIVATE_ORIGIN", raising=False)
    result = await providers.fetch(lookup, transport=transport)
    assert result.status == "snapshot" and result.rows[0]["data"] == ["ETF"]
    replay = await providers.fetch(query("recorded_case", rec="t_0123456789"), transport=transport)
    assert replay.rows[0]["answer"] == "final"
    assert not any(value in replay.raw[0] for value in (b"excluded", b"initial", b"javascript:"))
    for invalid in (
        query("search_glossary", query="ETF", limit="51"),
        query("search_glossary", query="ETF", limit=True),
        query("recorded_case", rec="../unexpected"),
        query("search_glossary", query="ETF", url="http://example.org"),
        query("get_realtime_quote", code="600000"),
        query("search_reports", sort="latest"),
        query("ifind_stock_query", tool="get_stock_summary", query="unbounded"),
        query(
            "ifind_stock_query",
            tool="arbitrary_tool",
            query="300308.SZ 最新估值 ROE 净利率 资产周转率 权益乘数",
        ),
    ):
        assert (await providers.fetch(invalid, transport=transport)).status == "failed"
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "1")
    assert (await providers.fetch(query("featured_cases"), transport=transport)).status == "failed"
    assert len(calls) == 2


def test_dsh_tool_manifest_has_no_drift_and_preserves_business_fields():
    from app.research_web.datahub.task_contracts import TASKS, dsh_tool_definitions

    root = Path(__file__).parents[2]
    checked_in = json.loads(
        (root / "app/research_web/runtime/datahub-tools-schema.json").read_text(encoding="utf-8")
    )
    generated = dsh_tool_definitions()
    assert checked_in == generated
    assert list(checked_in["tools"]) == list(TASKS)
    assert len(checked_in["tools"]) == 48

    forbidden = {
        "$defs",
        "$ref",
        "anyOf",
        "pattern",
        "minLength",
        "maxLength",
        "minimum",
        "maximum",
        "minItems",
        "maxItems",
        "format",
    }

    def walk(node):
        if isinstance(node, dict):
            assert not (forbidden & node.keys()), forbidden & node.keys()
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    for name, spec in checked_in["tools"].items():
        assert not name.startswith("datahub_")
        params = spec["parameters"]
        assert "request_id" not in params["required"]
        assert "request_id" in params["properties"]
        assert params["additionalProperties"] is False
        walk(params)

    econ = checked_in["tools"]["get_economic_series"]
    assert econ["policy_source_field"] == "datahub_source"
    assert "source" in econ["business_fields"]
    assert "datahub_source" in econ["parameters"]["properties"]
    assert econ["parameters"]["properties"]["source"]["oneOf"][0] == {"type": "string"}

    ext = checked_in["tools"]["query_external_dataset"]
    assert ext["policy_source_field"] == "datahub_source"
    assert "source" in ext["business_fields"]
    assert "datahub_source" in ext["parameters"]["properties"]
    assert ext["parameters"]["properties"]["source"]["enum"] == [
        "ext_daole",
        "ext_gjresearch",
        "ext_finance_mcp",
        "ext_alphadesk",
        "zhiqiu_reports",
        "zhiqiu_wechat",
        "zhiqiu_transcript",
    ]

    tbl = checked_in["tools"]["query_database_table"]
    assert tbl["parameters"]["properties"]["filters"]["oneOf"][0]["items"]["type"] == "object"

    for refresh_tool in (
        "get_stock_quote",
        "get_index_quote",
    ):
        entry = checked_in["tools"][refresh_tool]
        assert "refresh" in entry["business_fields"]
        assert entry["parameters"]["properties"]["refresh"]["type"] == "boolean"
        assert entry["parameters"]["properties"]["refresh"]["default"] is False


@pytest.mark.asyncio
async def test_profile_malformed_real_cells_do_not_merge_fields_and_decorated_missing_is_null(
    hub_module, tmp_path
):
    html = '<table class="info"><tr><th>基金代码</th><td>000001（前端）、000002（后端）<th>基金类型</th><td>混合型-灵活</td></td></tr><tr><th>净资产规模</th><td>39.38亿元（截止至：2026年06月30日）<th>份额规模</th><td><a href="gmbd_000001.html">24.0598亿份</a>（截止至：2026年06月30日）</td></td></tr><tr><th>销售服务费率</th><td>---（每年）</td><th>最高认购费率</th><td>1.00%（前端）</td></tr></table>'
    hub, _, sid = make_hub(hub_module, tmp_path, lambda r: httpx.Response(200, text=html))
    result = await hub.query(
        sid,
        "malformed-profile",
        hub_module.BusinessQuery(
            capability="fund_data",
            source="eastmoney_fund",
            parameters={"dataset": "profile", "code": "000001"},
        ),
    )
    rows = {row["field"]: row for row in hub.rows(sid, result["dataset_id"])["items"]}
    assert rows["基金代码"]["value"] == "000001（前端）、000002（后端）"
    assert rows["净资产规模"]["value"] == "39.38亿元（截止至：2026年06月30日）"
    assert rows["销售服务费率"]["value"] is None
    assert rows["销售服务费率"]["original_value"] == "---（每年）"
    await hub.close()


@pytest.mark.asyncio
async def test_page_size_change_and_row_byte_budgets_are_partial(hub_module, tmp_path, monkeypatch):
    providers = importlib.import_module("app.research_web.datahub.providers")

    def respond(request):
        page = int(request.url.params["pageIndex"])
        return httpx.Response(
            200, json=nav_page([nav_row(f"2025-12-{32 - page:02d}")], 3, page, page)
        )

    hub, _, sid = make_hub(hub_module, tmp_path, respond)
    result = await hub.query(sid, "sizes", query(hub_module))
    assert result["status"] == "partial" and "provider_page_size_changed" in result["limitations"]
    await hub.close()
    monkeypatch.setattr(providers, "MAX_ROWS", 1)
    hub = hub_module.DataHub(Store(tmp_path), transport=httpx.MockTransport(respond))
    result = await hub.query(sid, "rows", query(hub_module, refresh=True))
    assert result["status"] == "partial" and "row_limit" in result["limitations"]
    assert result["row_count"] <= 1
    await hub.close()
    monkeypatch.setattr(providers, "MAX_ROWS", 5000)
    monkeypatch.setattr(providers, "MAX_QUERY_BYTES", 300)
    hub = hub_module.DataHub(Store(tmp_path), transport=httpx.MockTransport(respond))
    result = await hub.query(sid, "bytes", query(hub_module, refresh=True))
    assert result["status"] == "partial" and "query_size_limit" in result["limitations"]
    await hub.close()


@pytest.mark.asyncio
async def test_cls_timestamp_validation_and_ttl_expiry(hub_module, tmp_path, monkeypatch):
    calls = []

    def respond(request):
        calls.append(request)
        assert request.url.host == "www.cls.cn" and request.url.params["name"] == "telegraphList"
        return httpx.Response(
            200,
            json={
                "errno": 0,
                "data": {
                    "roll_data": [{"id": 123, "ctime": 1788326831, "content": "<em>news</em>"}]
                },
            },
        )

    hub, _, sid = make_hub(hub_module, tmp_path, respond)
    q = hub_module.BusinessQuery(capability="search_news", source="cls", parameters={"limit": 2})
    first = await hub.query(sid, "cls-1", q)
    assert first["sample"][0]["content"] == "news"
    assert first["sample"][0]["source_url"] == "https://www.cls.cn/detail/123"
    assert (await hub.query(sid, "cls-2", q))["cache_hit"]

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(UTC) + timedelta(seconds=61)

    monkeypatch.setattr(hub_module, "datetime", Later)
    later = await hub.query(sid, "cls-3", q)
    assert not later["cache_hit"] and later["dataset_id"] != first["dataset_id"]
    assert len(calls) == 2
    await hub.close()


@pytest.mark.asyncio
async def test_cls_keeps_valid_rows_when_provider_includes_empty_content(hub_module, tmp_path):
    def respond(request):
        return httpx.Response(
            200,
            json={
                "errno": 0,
                "data": {
                    "roll_data": [
                        {"id": 123, "ctime": 1788326831, "content": "有效电报"},
                        {"id": 124, "ctime": 1788326830, "content": ""},
                    ]
                },
            },
        )

    hub, _, sid = make_hub(hub_module, tmp_path, respond)
    result = await hub.query(
        sid,
        "cls-partial",
        hub_module.BusinessQuery(capability="search_news", source="cls", parameters={"limit": 2}),
    )
    assert result["status"] == "partial"
    assert result["row_count"] == 1
    assert any("1 条空内容已跳过" in item for item in result["limitations"])
    await hub.close()


def test_non_ascii_auth_and_empty_userinfo_are_rejected(hub_module, tmp_path):
    store = Store(tmp_path)
    hub = hub_module.DataHub(store)
    assert not hub.authenticate("é" * 43)
    with pytest.raises(StoreError):
        hub_module.load_control(tmp_path / "unsafe", "http://@127.0.0.1:8088")


@pytest.mark.asyncio
async def test_crash_between_snapshot_renames_does_not_poison_catalog_or_retry_pending(
    hub_module, tmp_path, monkeypatch
):
    from app.research_web.datahub.providers import Result

    calls = []

    def respond(request):
        calls.append(request)
        return httpx.Response(200, json=nav_page([nav_row("2025-12-31")], 1))

    hub, store, sid = make_hub(hub_module, tmp_path, respond)
    healthy = await hub.query(sid, "healthy", query(hub_module))
    interrupted_query = hub_module.BusinessQuery(
        capability="fund_data",
        source="eastmoney_fund",
        parameters={"dataset": "nav", "code": "000002"},
    )
    hub.snapshots.receipt(
        sid,
        "interrupted",
        {
            "status": "pending",
            "fingerprint": interrupted_query.fingerprint(include_refresh=True),
        },
    )
    original_rename = os.rename
    destinations = []

    class ProcessExit(BaseException):
        pass

    def crash_before_second_rename(src, dst, **kwargs):
        destinations.append(dst)
        if len(destinations) == 2:
            raise ProcessExit
        return original_rename(src, dst, **kwargs)

    with monkeypatch.context() as patch:
        patch.setattr(os, "rename", crash_before_second_rename)
        with pytest.raises(ProcessExit):
            hub.snapshots.publish(
                sid,
                interrupted_query,
                Result(
                    rows=[{"date": "2025-12-31", "unit_nav": 1.2}],
                    status="complete",
                    pagination_complete=True,
                    raw=[b'{"offline":"raw"}'],
                ),
            )
    assert len(destinations) == 2
    orphan_id = destinations[0]
    await hub.close()
    restarted = hub_module.DataHub(Store(tmp_path), transport=httpx.MockTransport(respond))
    assert [item["dataset_id"] for item in restarted.summaries(sid)] == [healthy["dataset_id"]]
    assert restarted.rows(sid, healthy["dataset_id"])["total"] == 1
    assert restarted.store.files(sid) == []
    with pytest.raises(StoreError):
        restarted.detail(sid, orphan_id)
    with pytest.raises(StoreError, match="不自动重发"):
        await restarted.query(sid, "interrupted", interrupted_query)
    assert len(calls) == 1
    fresh = await restarted.query(sid, "fresh-call", interrupted_query)
    assert len(calls) == 2 and fresh["dataset_id"] not in {
        orphan_id,
        healthy["dataset_id"],
    }
    assert len(restarted.summaries(sid)) == 2
    # The process-exit orphan remains isolated for diagnosis, never auto-deleted or listed.
    assert any(
        path.name == orphan_id or path.name == ".pending-" + orphan_id
        for path in (store.directory(sid) / "inputs/datasets").iterdir()
    )
    await restarted.close()


@pytest.mark.asyncio
@pytest.mark.parametrize("call_id", ["first", "second"])
async def test_business_cache_cannot_bypass_current_source_revocation(
    hub_module, tmp_path, monkeypatch, call_id
):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=nav_page([nav_row("2025-01-02")], 1))

    hub, _store, sid = make_hub(hub_module, tmp_path, handler)
    business = hub_module.BusinessQuery(
        capability="fund_data",
        source="eastmoney_fund",
        parameters={"dataset": "nav", "code": "000001", "limit": 1},
    )
    first = await hub.query(sid, "first", business)
    assert first["row_count"] == 1
    monkeypatch.setattr(
        hub, "_latest_probes", lambda: {"eastmoney_fund": {"health": "unavailable"}}
    )
    with pytest.raises(StoreError):
        await hub.query(sid, call_id, business)
    assert len(calls) == 1
    # Historical material remains auditable; it cannot authorize a new query.
    assert hub.rows(sid, first["dataset_id"])["total"] == 1


def test_secret_replacement_with_same_public_configuration_invalidates_authority(
    hub_module, tmp_path
):
    from test_connection_center import MappingKeyring
    from test_mysql_configuration import config

    from app.research_web.datahub.connections import MySQLConnectionStore

    hub = hub_module.DataHub(Store(tmp_path))
    hub.connections = MySQLConnectionStore(tmp_path, keyring_backend=MappingKeyring())
    hub.connections.save(config(), password="old-synthetic")
    first = hub.source_configuration_digest("mysql")
    hub.connections.save(config(), password="new-synthetic")
    second = hub.source_configuration_digest("mysql")
    assert first != second
    assert hub.connections.source_status("mysql")["secret_configured"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "capability,parameters",
    [
        ("market_activity", {"asset": "600519.SH", "dataset": "northbound"}),
        ("market_activity", {"asset": "600519.SH", "dataset": "money_flow"}),
        ("market_snapshot", {"assets": ["600519.SH"], "asset_type": "index"}),
        ("market_snapshot", {"assets": ["510300.SH"], "asset_type": "etf"}),
    ],
)
@pytest.mark.parametrize("call_id", ["legacy", "new-call"])
async def test_old_akshare_nonequivalent_cache_is_rejected_without_deleting_history(
    hub_module, tmp_path, monkeypatch, capability, parameters, call_id
):
    from app.research_web.datahub import catalog, providers

    monkeypatch.setattr(catalog, "find_spec", lambda name: object() if name == "akshare" else None)
    hub, _store, sid = make_hub(
        hub_module, tmp_path, lambda _request: (_ for _ in ()).throw(AssertionError("no network"))
    )
    monkeypatch.setattr(hub.connections, "statuses", dict)

    async def reject(*_args, **_kwargs):
        raise AssertionError("cached invalid query must not reach provider")

    monkeypatch.setattr(providers, "fetch", reject)
    q = hub_module.BusinessQuery(capability=capability, source="akshare", parameters=parameters)
    bad = providers.Result(
        provider_id="akshare",
        status="complete",
        rows=[{"date": "2026-10-13", "synthetic": 1}],
        raw=[b'{"synthetic":1}'],
    )
    manifest = hub.snapshots.publish(
        sid,
        q,
        bad,
        request_query=q,
        authorization_fingerprint=hub.source_configuration_digest("akshare"),
    )
    hub.snapshots.receipt(
        sid,
        "legacy",
        {
            "status": "completed",
            "fingerprint": q.fingerprint(include_refresh=True),
            "dataset_id": manifest["dataset_id"],
            "cache_hit": True,
        },
    )
    with pytest.raises(StoreError) as failure:
        await hub.query(sid, call_id, q)
    assert failure.value.code == "data_not_equivalent"
    assert hub.rows(sid, manifest["dataset_id"])["total"] == 1
    assert (hub.store.root / manifest["raw_files"][0]["path"]).read_bytes() == b'{"synthetic":1}'
    await hub.close()


@pytest.mark.asyncio
async def test_old_akshare_semantics_digest_blocks_receipt_and_refreshes_new_call(
    hub_module, tmp_path, monkeypatch
):
    import hashlib

    from app.research_web.datahub import catalog, providers

    monkeypatch.setattr(catalog, "find_spec", lambda name: object() if name == "akshare" else None)
    hub, _store, sid = make_hub(
        hub_module, tmp_path, lambda _request: (_ for _ in ()).throw(AssertionError("no network"))
    )
    monkeypatch.setattr(hub.connections, "statuses", dict)
    q = hub_module.BusinessQuery(
        capability="market_activity",
        source="akshare",
        parameters={
            "asset": "600519.SH",
            "dataset": "fund_flow",
            "start_date": "2026-10-13",
            "end_date": "2026-10-13",
        },
    )
    old_payload = json.dumps(
        {
            "status": {"source_id": "akshare"},
            "revision": hub.connections.configuration_revision("akshare"),
            "namespace": hub.connections.credential_service,
        },
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
    )
    old_digest = hashlib.sha256(old_payload.encode()).hexdigest()
    assert hub.source_configuration_digest("akshare") != old_digest
    old = providers.Result(
        provider_id="akshare",
        status="complete",
        rows=[{"date": "2026-01-01", "synthetic": 1}],
        raw=[b'{"synthetic-old":1}'],
    )
    manifest = hub.snapshots.publish(
        sid, q, old, request_query=q, authorization_fingerprint=old_digest
    )
    hub.snapshots.receipt(
        sid,
        "legacy",
        {
            "status": "completed",
            "fingerprint": q.fingerprint(include_refresh=True),
            "dataset_id": manifest["dataset_id"],
            "cache_hit": True,
        },
    )
    with pytest.raises(StoreError) as failure:
        await hub.query(sid, "legacy", q)
    assert failure.value.code == "data_cache_authorization_changed"
    calls = []

    async def fresh(query, **_kwargs):
        calls.append(query)
        return providers.Result(
            provider_id="akshare",
            status="complete",
            rows=[{"date": "2026-10-13", "synthetic": 2}],
            raw=[b'{"synthetic-new":2}'],
        )

    monkeypatch.setattr(providers, "fetch", fresh)
    result = await hub.query(sid, "fresh", q)
    assert len(calls) == 1 and result["cache_hit"] is False
    assert result["dataset_id"] != manifest["dataset_id"]
    assert hub.rows(sid, manifest["dataset_id"])["items"][0]["date"] == "2026-01-01"
    assert (
        hub.store.root / manifest["raw_files"][0]["path"]
    ).read_bytes() == b'{"synthetic-old":1}'
    assert (await hub.query(sid, "fresh", q))["cache_hit"] is False
    assert len(calls) == 1
    await hub.close()


@pytest.mark.asyncio
async def test_cnstock_archive_snapshot(hub_module, tmp_path):
    from app.research_web.datahub import bridge_client, catalog, providers
    from app.research_web.datahub.broker import resolve
    from app.research_web.datahub.task_contracts import business_query
    from scripts.rwb_data_bridge import LocalExecutor

    db = sqlite3.connect(catalog.CNSTOCK_ARCHIVE)
    try:
        db.executescript("""
            CREATE TABLE sources_registry(source_id,status,last_ok_at,updated_at);
            INSERT INTO sources_registry VALUES('cnstock_depth','error',NULL,NULL);
            CREATE TABLE kol_posts(platform,kol_id,url_hash,title,url,ingested_at,body_coverage,published_at,content_md);
        """)
        for i, channel in enumerate(("公司", "快讯", "盯盘", "快讯·公司", "公司快讯")):
            url = f"https://www.cnstock.com/commonDetail/{i}"
            db.execute(
                "INSERT INTO kol_posts VALUES('cnstock','direct_cnstock',?,'公司动态',?,'2026-12-20T16:01:00Z','full',?,?)",
                (
                    str(i),
                    url,
                    "刚刚" if not i else "2026-12-19T08:00:00Z",
                    f"# 公司动态\n\n- 频道：上海证券报·{channel}\n- 链接：{url}\n\n浦发银行 600000",
                ),
            )
        db.commit()
    finally:
        db.close()
    before = catalog.CNSTOCK_ARCHIVE.read_bytes()
    hub, _, sid = make_hub(hub_module, tmp_path, lambda _: pytest.fail("unexpected network"))

    def news(source, **kwargs):
        return business_query(
            "get_financial_news", dict(request_id="news", source=source, **kwargs)
        )[1]

    try:
        assert resolve(news("auto")).provider_id == "cls"
        for invalid in ("cnstock_news", "cnstock_flash"):
            with pytest.raises(ValueError):
                news(invalid)
        with pytest.raises(ValueError):
            news("cnstock", content_type="other")
        with pytest.raises(ValueError, match="cnstock_source_required"):
            news("auto", content_type="flash")
        assert news("cnstock") == news("cnstock", content_type="all")
        mixed = await hub.query(sid, "mixed", news("cnstock", limit=3))
        combined = hub.rows(sid, mixed["dataset_id"])["items"]
        assert [r["id"] for r in combined] == ["0", "1", "2"]
        assert [r["content_type"] for r in combined] == ["news", "flash", "flash"]
        assert [r["doc_type"] for r in combined] == ["news", "news_flash", "news_flash"]
        articles = await hub.query(sid, "articles", news("cnstock", content_type="news"))
        assert {r["channel"] for r in articles["sample"]} == {"公司", "公司快讯"}
        mismatch = await hub.query(
            sid, "mismatch", news("cnstock", channel="公司", content_type="flash")
        )
        assert mismatch["status"] == "empty"
        q = news(
            "cnstock",
            asset="600000.SH",
            query="浦发",
            channel="公司",
            start_date="20261221",
            end_date="2026-12-21",
        )
        assert not q.allow_fallback and q.source == "cnstock"
        executor = LocalExecutor(
            mode="rwb", data_home=tmp_path / "data", rwb_home=tmp_path / "bridge"
        )
        payload = await asyncio.to_thread(executor.execute, q.model_dump(mode="json"))
        decoded = bridge_client._decode_result(payload, q)
        assert decoded.status == "snapshot" and decoded.rows[0]["source"] == q.source
        assert decoded.metadata["via_local_data_bridge"]
        assert decoded.metadata["collector_status"] == "error"
        with pytest.raises(providers.ProviderError, match="local_data_bridge_invalid_response"):
            bridge_client._decode_result(payload, news("cnstock", content_type="flash"))
        for invalid in (
            {"rows": []},
            {"rows": [*payload["rows"], {"source": "cls", "content_type": "news"}]},
            {"provider_id": "cls"},
        ):
            with pytest.raises(providers.ProviderError, match="local_data_bridge_invalid_response"):
                bridge_client._decode_result({**payload, **invalid}, q)
        result = await hub.execute_tool(
            sid,
            "archive",
            "get_financial_news",
            {
                "source": "cnstock",
                "asset": "600000.SH",
                "query": "浦发",
                "channel": "公司",
                "start_date": "20261221",
                "end_date": "2026-12-21",
            },
        )
        assert (
            result["status"] == "snapshot"
            and result["provider_metadata"]["collector_status"] == "error"
        )
        rows = hub.rows(sid, result["dataset_id"])["items"]
        assert len(rows) == 1 and rows[0]["content"] == "浦发银行 600000"
        assert rows[0]["published_at"] is None and rows[0]["date_basis"] == "ingested_at"
        assert rows[0]["publication_label"] == "刚刚"
        assert (await hub.run_probe("cnstock", "local-probe"))["health"] == "degraded"
        flash = await hub.query(
            sid, "flash", news("cnstock", content_type="flash", end_date="20261219")
        )
        assert {r["channel"] for r in flash["sample"]} == {"快讯", "盯盘", "快讯·公司"}
        empty = await hub.query(
            sid, "none", news("cnstock", content_type="flash", query="%' OR 1=1 --")
        )
        assert empty["status"] == "empty" and empty["data_success"] and not empty["sample"]
        assert catalog.CNSTOCK_ARCHIVE.read_bytes() == before
    finally:
        await hub.close()


@pytest.mark.asyncio
async def test_cnstock_missing_archive_and_bridge(hub_module, monkeypatch):
    from app.research_web import tenant_policy
    from app.research_web.datahub import bridge_client, catalog, providers
    from app.research_web.datahub.broker import resolve
    from app.research_web.datahub.task_contracts import business_query

    q = hub_module.BusinessQuery(capability="search_news", source="cnstock", allow_fallback=True)
    with pytest.raises(StoreError):
        resolve(q)
    assert (await providers.fetch(q)).status == "failed"
    assert not catalog.CNSTOCK_ARCHIVE.exists()
    with pytest.raises(ValueError, match="cnstock_negative_only_unsupported"):
        business_query(
            "get_financial_news",
            {"request_id": "bad", "source": "cnstock", "negative_only": True},
        )

    async def bridge(query):
        assert query == q
        return providers.Result(status="empty")

    monkeypatch.setattr(tenant_policy, "local_data_bridge_required", lambda: True)
    monkeypatch.setattr(bridge_client, "bridge_execute", bridge)
    assert (await providers.fetch(q)).status == "empty"


def test_asset_registry_ssot_and_datahub_modular_split():
    from app.research_web.datahub import (
        ASSET_FAMILY_SPECS,
        CORE_BENCHMARK_INDICES,
        DataHub,
        classify_asset_symbol,
        resolve_benchmark_index,
    )
    from core.asset_registry import benchmark_display_names, overseas_index_meta

    summary = DataHub.asset_registry_summary()
    assert summary["schema"] == "rwb_asset_source_registry_v1"
    assert summary["asset_families_count"] == len(ASSET_FAMILY_SPECS) >= 12
    assert summary["core_benchmark_indices_count"] == len(CORE_BENCHMARK_INDICES) >= 20
    assert summary["lake_source_mappings_count"] >= 20

    assert classify_asset_symbol("600519.SH").family_id == "cn_stock"
    assert classify_asset_symbol("510300.SH").family_id == "cn_etf"
    assert classify_asset_symbol("H00922.CSI").family_id == "csi_index"
    assert classify_asset_symbol("399300.CNI").family_id == "cni_index"
    assert classify_asset_symbol("801010.SI").family_id == "sw_index"
    assert classify_asset_symbol("HSI").family_id == "hk_index"
    assert classify_asset_symbol("SPX").family_id == "us_global_index"
    assert classify_asset_symbol("00700.HK").family_id == "hk_us_stock"
    assert classify_asset_symbol("113050.SH").family_id == "cn_bond"

    h00922 = resolve_benchmark_index("H00922.CSI")
    assert h00922 is not None and h00922.name == "中证红利全收益指数"
    spx = resolve_benchmark_index("SPX")
    assert spx is not None and spx.symbol == "SP500.GI"
    assert benchmark_display_names()["H00922.CSI"] == "中证红利全收益指数"
    assert overseas_index_meta()["HSI"][0] == "恒生指数"


@pytest.mark.asyncio
async def test_provider_http_retry_budget_proxy_strip_and_sanitized_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import io
    import urllib.error

    from app.research_web.datahub.provider_http import (
        RetryPolicy,
        TimeoutBudget,
        async_request_with_retry,
        build_httpx_client_kwargs,
        classify_http_status,
        no_proxy_env,
        sanitize_http_error,
        strip_proxy_env,
        sync_urlopen_with_retry,
    )
    from app.research_web.datahub.providers import ProviderError

    # 1. Proxy-strip helpers
    monkeypatch.setenv("HTTP_PROXY", "http://proxy.internal:8080")
    monkeypatch.setenv("https_proxy", "http://proxy.internal:8443")
    monkeypatch.setenv("KEEP_ME", "ok")
    cleaned = strip_proxy_env()
    assert "HTTP_PROXY" not in cleaned
    assert "https_proxy" not in cleaned
    assert cleaned["KEEP_ME"] == "ok"
    with no_proxy_env():
        assert "HTTP_PROXY" not in os.environ
        assert "https_proxy" not in os.environ
        assert os.environ["KEEP_ME"] == "ok"
    assert os.environ["HTTP_PROXY"] == "http://proxy.internal:8080"
    assert os.environ["https_proxy"] == "http://proxy.internal:8443"

    kwargs = build_httpx_client_kwargs(timeout=5.0, headers={"X-Test": "1"})
    assert kwargs["trust_env"] is False
    assert kwargs["follow_redirects"] is False
    assert kwargs["headers"] == {"X-Test": "1"}

    # 2. TimeoutBudget & RetryPolicy
    fake_now = [100.0]
    budget = TimeoutBudget(total_seconds=5.0, clock=lambda: fake_now[0])
    assert budget.remaining() == pytest.approx(5.0)
    assert budget.per_attempt_timeout(cap=2.0) == pytest.approx(2.0)
    fake_now[0] = 104.0
    assert budget.per_attempt_timeout(cap=2.0) == pytest.approx(1.0)
    fake_now[0] = 106.0
    assert budget.expired() is True
    with pytest.raises(ProviderError, match="deadline"):
        budget.per_attempt_timeout()

    policy = RetryPolicy(max_attempts=3, base_delay=0.1, max_delay=0.25, backoff_factor=3.0)
    assert policy.delay_for_attempt(1) == pytest.approx(0.1)
    assert policy.delay_for_attempt(2) == pytest.approx(0.25)

    # 3. Error classification & sanitization never leaks raw vendor details
    assert classify_http_status(302) == "redirect_denied"
    assert classify_http_status(401) == "vendor_auth_failed"
    assert classify_http_status(403) == "vendor_permission_denied"
    assert classify_http_status(429) == "vendor_rate_limited"
    assert classify_http_status(503) == "vendor_unreachable"
    sanitized = sanitize_http_error(httpx.ConnectError("secret_token=abc123 host=internal"))
    assert str(sanitized) == "vendor_unreachable"
    assert "secret_token" not in str(sanitized)

    # 4. async_request_with_retry retries 503 + ConnectError, then succeeds
    attempts = 0
    sleeps: list[float] = []

    async def fake_sleep(sec: float) -> None:
        sleeps.append(sec)

    def flaky_handler(request: httpx.Request) -> httpx.Response:
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise httpx.ConnectError("transient network drop")
        if attempts == 2:
            return httpx.Response(503, text="service unavailable")
        return httpx.Response(200, json={"ok": True})

    async with httpx.AsyncClient(
        **build_httpx_client_kwargs(transport=httpx.MockTransport(flaky_handler))
    ) as client:
        resp = await async_request_with_retry(
            client,
            "GET",
            "https://example.test/data",
            policy=RetryPolicy(max_attempts=3, base_delay=0.05, max_delay=0.5),
            sleep=fake_sleep,
        )
    assert resp.status_code == 200
    assert resp.json() == {"ok": True}
    assert attempts == 3
    assert len(sleeps) == 2

    # 5. Non-retryable 401 & 302 redirect fail immediately without retrying
    auth_calls = 0

    def auth_fail(_request: httpx.Request) -> httpx.Response:
        nonlocal auth_calls
        auth_calls += 1
        return httpx.Response(401, text="bad key")

    async with httpx.AsyncClient(
        **build_httpx_client_kwargs(transport=httpx.MockTransport(auth_fail))
    ) as client:
        with pytest.raises(ProviderError, match="vendor_auth_failed"):
            await async_request_with_retry(
                client,
                "GET",
                "https://example.test/auth",
                policy=RetryPolicy(max_attempts=3, base_delay=0.01),
                sleep=fake_sleep,
            )
    assert auth_calls == 1

    async with httpx.AsyncClient(
        **build_httpx_client_kwargs(
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(302, headers={"Location": "https://evil.test"})
            )
        )
    ) as client:
        with pytest.raises(ProviderError, match="redirect_denied"):
            await async_request_with_retry(
                client,
                "GET",
                "https://example.test/redir",
                policy=RetryPolicy(max_attempts=3, base_delay=0.01),
                sleep=fake_sleep,
            )

    # 6. Response size cap enforced
    async with httpx.AsyncClient(
        **build_httpx_client_kwargs(
            transport=httpx.MockTransport(lambda _req: httpx.Response(200, content=b"x" * 128))
        )
    ) as client:
        with pytest.raises(ProviderError, match="response_size_limit"):
            await async_request_with_retry(
                client, "GET", "https://example.test/big", max_bytes=64, sleep=fake_sleep
            )

    # 7. Pure-stdlib sync_urlopen_with_retry retries transient URLError and enforces max_bytes
    sync_attempts = 0

    class _FakeResp(io.BytesIO):
        def __init__(self, payload: bytes) -> None:
            super().__init__(payload)
            self.status = 200
            self.headers = {"Content-Type": "application/json"}

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            self.close()

    class _FakeOpener:
        def open(self, _req, timeout: float = 10.0):
            nonlocal sync_attempts
            sync_attempts += 1
            if sync_attempts == 1:
                raise urllib.error.URLError("temporary reset")
            return _FakeResp(b'{"v":1}')

    code, hdrs, body = sync_urlopen_with_retry(
        "https://example.test/sync",
        policy=RetryPolicy(max_attempts=2, base_delay=0.0),
        opener=_FakeOpener(),  # type: ignore[arg-type]
        sleep=lambda _d: None,
        max_bytes=32,
    )
    assert code == 200 and body == b'{"v":1}' and hdrs["content-type"] == "application/json"
    assert sync_attempts == 2


def test_datahub_conforms_to_host_protocol(hub_module, tmp_path: Path) -> None:
    from app.research_web.datahub.host_protocol import DataHubHostProtocol

    hub = hub_module.DataHub(Store(tmp_path))
    assert isinstance(hub, DataHubHostProtocol)


def test_data_registry_readonly_route_returns_ssot_summary_and_benchmarks() -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from app.research_web.datahub.routes import router as datahub_router
    from core.asset_registry import CORE_BENCHMARK_INDICES, registry_summary

    app = FastAPI()
    app.include_router(datahub_router)
    client = TestClient(app)

    resp = client.get("/api/research/data/registry")
    assert resp.status_code == 200
    body = resp.json()
    expected = registry_summary()
    assert body["schema"] == expected["schema"]
    assert body["asset_families_count"] == expected["asset_families_count"]
    assert body["core_benchmark_indices_count"] == len(CORE_BENCHMARK_INDICES)
    assert body["asset_families"] == expected["asset_families"]
    assert len(body["benchmark_indices"]) == len(CORE_BENCHMARK_INDICES)
    symbols = {item["symbol"] for item in body["benchmark_indices"]}
    assert {"000300.SH", "SP500.GI", "HSI.HI"} <= symbols
    # Ensure pure read-only response contains no secret or credential fields.
    serialized = json.dumps(body, ensure_ascii=False).lower()
    for forbidden in ("password", "api_key", "secret", "refresh_token", "rwb_pat_"):
        assert forbidden not in serialized


def test_bridge_protocol_envelopes_errors_and_proxy_helpers(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.research_web.datahub import bridge_protocol as bp

    # 1. Loopback endpoint validation
    ep = bp.parse_loopback_endpoint("http://127.0.0.1:8088/", "Host.Local", "user-1")
    assert ep is not None
    assert ep.base_url == "http://127.0.0.1:8088"
    assert ep.host == "host.local"
    assert ep.port == 8088
    assert ep.user_id == "user-1"
    assert bp.parse_loopback_endpoint("https://127.0.0.1:8088", "h", "u") is None
    assert bp.parse_loopback_endpoint("http://10.0.0.1:8088", "h", "u") is None
    assert bp.parse_loopback_endpoint("http://127.0.0.1:8088/extra", "h", "u") is None

    # 2. Query envelope build & validate round-trip
    q_env = bp.build_query_envelope(
        capability="market_bars",
        source="akshare",
        parameters={"asset": "600519.SH"},
        job_id="job-1",
    )
    assert q_env["protocol"] == bp.BRIDGE_PROTOCOL_VERSION
    assert q_env["job_id"] == "job-1"
    validated_q = bp.validate_query_envelope(q_env)
    assert validated_q["capability"] == "market_bars"
    assert validated_q["source"] == "akshare"
    assert validated_q["parameters"] == {"asset": "600519.SH"}

    with pytest.raises(bp.BridgeProtocolError) as bad_q:
        bp.build_query_envelope(capability="INVALID CAP", source="akshare")
    assert bad_q.value.code == "invalid_bridge_query"
    assert bad_q.value.status_code == 400

    # 3. Result envelope build, validation, row limit & status enforcement
    r_env = bp.build_result_envelope(
        rows=[{"date": "2026-12-18", "close": 1500.0}],
        provider_id="akshare",
        source_url="bridge://akshare/market_bars",
        job_id="job-1",
    )
    assert r_env["ok"] is True
    decoded = bp.validate_result_envelope(
        r_env, default_source="akshare", default_capability="market_bars"
    )
    assert decoded["status"] == "complete"
    assert decoded["provider_total"] == 1
    assert decoded["metadata"]["via_local_data_bridge"] is True
    assert "close" in decoded["fields"]

    with pytest.raises(bp.BridgeProtocolError) as row_err:
        bp.validate_result_envelope({"rows": [{"x": 1}, {"x": 2}]}, max_rows=1)
    assert row_err.value.code == "row_limit"
    assert row_err.value.status_code == 413

    with pytest.raises(bp.BridgeProtocolError) as status_err:
        bp.validate_result_envelope({"rows": [], "status": "snapshot"}, allow_snapshot=False)
    assert status_err.value.code == "local_data_bridge_invalid_response"
    assert status_err.value.status_code == 502

    # 4. Sanitized error envelope & secret redaction
    err_env = bp.make_error_envelope(
        "local_data_bridge_timeout",
        job_id="job-2",
        detail="Authorization: Bearer super_secret_token_9999 and rwb_pat_abcdef123456",
    )
    assert err_env["ok"] is False
    assert err_env["error"]["code"] == "local_data_bridge_timeout"
    assert err_env["error"]["status"] == 504
    assert "super_secret_token_9999" not in err_env["error"]["detail"]
    assert "rwb_pat_abcdef123456" not in err_env["error"]["detail"]
    assert "[REDACTED]" in err_env["error"]["detail"]

    assert (
        bp.extract_error_code_from_payload({"error": {"code": "local_data_bridge_offline"}})
        == "local_data_bridge_offline"
    )
    assert (
        bp.extract_error_code_from_payload({"error": {"code": "raw secret / leak!"}})
        == "local_data_bridge_error"
    )

    # 5. Client metadata validators & status normalization
    assert bp.validate_client_id("mac-mini-01") == "mac-mini-01"
    assert bp.validate_sources(["wind", "akshare", "wind"]) == ("wind", "akshare")
    assert bp.validate_platform("Darwin") == "darwin"
    assert bp.validate_mode("Standalone") == "standalone"
    assert bp.validate_device_role(None) == "data"
    assert bp.parse_version_tuple("2.6") == (2, 6, 0)
    assert bp.normalize_bridge_status(None)["connected"] is False

    # 6. Proxy stripping & client kwargs helpers
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:7890")
    stripped = bp.strip_bridge_proxy_env({"HTTP_PROXY": "http://127.0.0.1:7890", "KEEP": "1"})
    assert stripped == {"KEEP": "1"}
    with bp.bridge_no_proxy_env():
        assert "HTTP_PROXY" not in os.environ
    assert os.environ["HTTP_PROXY"] == "http://127.0.0.1:7890"
    kwargs = bp.build_bridge_httpx_kwargs(timeout=5.0, strip_proxy=True)
    assert kwargs["trust_env"] is False
    assert kwargs["follow_redirects"] is False
    opener = bp.build_bridge_urllib_opener(strip_proxy=True)
    assert opener is not None


@pytest.mark.asyncio
async def test_phase2_and_global_indices_use_provider_http_retry_and_sanitize() -> None:
    from app.research_web.datahub import providers_global_indices, providers_public_phase2
    from app.research_web.datahub.contracts import BusinessQuery

    # 1. providers_public_phase2 retries transient 503 via provider_http and succeeds
    phase2_calls = 0

    def phase2_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal phase2_calls
        phase2_calls += 1
        if phase2_calls == 1:
            return httpx.Response(503, text="upstream busy")
        return httpx.Response(200, json=[{"question": "Retry worked?"}])

    res = await providers_public_phase2.fetch(
        BusinessQuery(
            capability="industry_alt_data",
            source="ext_polymarket",
            parameters={"dataset": "markets", "limit": 5},
        ),
        transport=httpx.MockTransport(phase2_handler),
    )
    assert res.status == "snapshot"
    assert phase2_calls == 2
    assert res.rows[0]["question"] == "Retry worked?"

    # 2. providers_public_phase2 denies redirects cleanly
    redir_res = await providers_public_phase2.fetch(
        BusinessQuery(
            capability="industry_alt_data",
            source="ext_polymarket",
            parameters={"dataset": "markets", "limit": 5},
        ),
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(302, headers={"Location": "https://evil.example/"})
        ),
    )
    assert redir_res.status == "failed"
    assert "redirect_denied" in redir_res.limitations

    # 3. providers_global_indices retries transient 503 via provider_http and succeeds
    gi_calls = 0

    def gi_handler(req: httpx.Request) -> httpx.Response:
        nonlocal gi_calls
        gi_calls += 1
        if gi_calls == 1:
            return httpx.Response(503, text="transient")
        sym = req.url.params["param"].split(",")[0]
        qt = [""] * 33
        qt[2:5] = [sym[2:], "1250.0", "1200.0"]
        qt[30] = "20261218150000"
        qt[31:33] = ["50.0", "4.17"]
        bars = [
            [
                (date(2026, 11, 20) + timedelta(days=i)).isoformat(),
                "1200",
                "1200",
                "1260",
                "1190",
                "100",
            ]
            for i in range(22)
        ]
        return httpx.Response(200, json={"code": 0, "data": {sym: {"qt": {sym: qt}, "day": bars}}})

    gi_res = await providers_global_indices.fetch(
        BusinessQuery(
            capability="index_data",
            source="global_indices",
            parameters={"index": "STAR_ALL"},
        ),
        transport=httpx.MockTransport(gi_handler),
    )
    assert gi_calls == 2
    assert gi_res.status == "complete"
    assert gi_res.rows[0]["index_id"] == "STAR_ALL"


@pytest.mark.asyncio
async def test_provider_http_pool_streaming_and_sync_httpx_helpers() -> None:
    import asyncio

    from app.research_web.datahub.provider_http import (
        RetryPolicy,
        SharedAsyncClientPool,
        TimeoutBudget,
        acquire_async_client,
        async_stream_bytes_with_retry,
        close_shared_async_clients,
        get_shared_async_client,
        log_provider_http_failure,
        sync_httpx_bytes_with_retry,
    )
    from app.research_web.datahub.providers import ProviderError

    # 1. SharedAsyncClientPool reuses per-loop clients, isolates custom transports, and closes cleanly
    c1 = get_shared_async_client("wave3_test_pool")
    c2 = get_shared_async_client("wave3_test_pool")
    assert c1 is c2
    assert not c1.is_closed

    async with acquire_async_client(
        "wave3_test_pool",
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, text="ok")),
    ) as isolated:
        assert isolated is not c1
        resp = await isolated.get("https://example.test/ping")
        assert resp.text == "ok"
    assert isolated.is_closed
    assert not c1.is_closed

    closed_count = await close_shared_async_clients()
    assert closed_count >= 1
    assert c1.is_closed

    # Isolated loop test: a new pool on another event loop never collides with a closed loop
    pool = SharedAsyncClientPool()

    def _run_on_fresh_loop() -> bool:
        async def _inner() -> bool:
            client = pool.get("loop_iso")
            assert not client.is_closed
            closed = await pool.aclose_current_loop()
            return closed == 1 and client.is_closed

        return asyncio.run(_inner())

    assert await asyncio.to_thread(_run_on_fresh_loop)

    # 2. async_stream_bytes_with_retry retries 503 and enforces max_bytes & redirect denial
    stream_calls = 0

    def stream_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal stream_calls
        stream_calls += 1
        if stream_calls == 1:
            return httpx.Response(503, text="busy")
        return httpx.Response(
            200, content=b'{"ok":true}', headers={"Content-Type": "application/json"}
        )

    async with acquire_async_client(
        "wave3_stream",
        transport=httpx.MockTransport(stream_handler),
    ) as client:
        raw, headers, encoding = await async_stream_bytes_with_retry(
            client,
            "GET",
            "https://example.test/stream",
            policy=RetryPolicy(max_attempts=2, base_delay=0.0),
            budget=TimeoutBudget(5.0),
            max_bytes=128,
            provider="wave3_test",
        )
        assert raw == b'{"ok":true}'
        assert headers["content-type"] == "application/json"
        assert encoding
        assert stream_calls == 2

    async with acquire_async_client(
        "wave3_limit",
        transport=httpx.MockTransport(lambda _req: httpx.Response(200, content=b"x" * 64)),
    ) as client:
        with pytest.raises(ProviderError, match="response_size_limit"):
            await async_stream_bytes_with_retry(
                client,
                "GET",
                "https://example.test/big",
                policy=RetryPolicy(max_attempts=1),
                max_bytes=16,
                provider="wave3_test",
            )

    # 3. sync_httpx_bytes_with_retry retries transient 503 and denies 302 redirect
    sync_calls = 0

    def sync_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal sync_calls
        sync_calls += 1
        if sync_calls == 1:
            return httpx.Response(503, text="retry")
        return httpx.Response(200, content=b"hello")

    raw_sync, _, _ = sync_httpx_bytes_with_retry(
        "GET",
        "https://example.test/sync",
        transport=httpx.MockTransport(sync_handler),
        policy=RetryPolicy(max_attempts=2, base_delay=0.0),
        budget=TimeoutBudget(5.0),
        max_bytes=64,
        provider="wave3_sync",
    )
    assert raw_sync == b"hello"
    assert sync_calls == 2

    with pytest.raises(ProviderError, match="redirect_denied"):
        sync_httpx_bytes_with_retry(
            "GET",
            "https://example.test/redir",
            transport=httpx.MockTransport(
                lambda _req: httpx.Response(302, headers={"Location": "https://evil.test/"})
            ),
            policy=RetryPolicy(max_attempts=1),
            provider="wave3_sync",
        )

    # 4. log_provider_http_failure emits structured provider + duration_ms + sanitized error_code
    logged: list[tuple[str, dict]] = []

    class _FakeLog:
        def warning(self, event: str, **kwargs) -> None:
            logged.append((event, kwargs))

    sanitized = log_provider_http_failure(
        _FakeLog(),
        "test_http_failure",
        provider="demo_provider",
        exc=httpx.ConnectError("Bearer super_secret_token_999 failed"),
        started_at=0.0,
    )
    assert str(sanitized) == "vendor_unreachable"
    assert len(logged) == 1
    ev, fields = logged[0]
    assert ev == "test_http_failure"
    assert fields["provider"] == "demo_provider"
    assert fields["error_code"] == "vendor_unreachable"
    assert isinstance(fields["duration_ms"], float)
    assert "super_secret_token_999" not in json.dumps(fields)


@pytest.mark.asyncio
async def test_wave3_top5_providers_retry_sanitize_and_bridge_protocol_wiring(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from unittest.mock import patch

    from app.research_web.datahub import (
        bridge_client,
        bridge_protocol,
        providers_akshare,
        providers_external,
        providers_gsdatabase,
        providers_market,
    )
    from app.research_web.datahub.contracts import BusinessQuery
    from app.research_web.datahub.providers import ProviderError

    # 1. providers_akshare: _direct_connection strips proxy env and restores it; _fetch_probe_payload retries 503
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:7890")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:7890")
    with providers_akshare._direct_connection():
        assert "HTTP_PROXY" not in os.environ
        assert "HTTPS_PROXY" not in os.environ
        assert os.environ.get("NO_PROXY") == "*"
    assert os.environ["HTTP_PROXY"] == "http://127.0.0.1:7890"

    ak_probe_calls = 0

    def ak_probe_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal ak_probe_calls
        ak_probe_calls += 1
        if ak_probe_calls == 1:
            return httpx.Response(503, text="busy")
        return httpx.Response(200, content=b'var datelist="abc";var KLC_TD_SH=datelist;')

    probe_bytes = await providers_akshare._fetch_probe_payload(
        transport=httpx.MockTransport(ak_probe_handler)
    )
    assert ak_probe_calls == 2
    assert probe_bytes.startswith(b'var datelist="')

    # 2. providers_external: retries transient 503 on GET while preserving http_403 & redirect_denied
    ext_calls = 0

    def ext_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal ext_calls
        ext_calls += 1
        if ext_calls == 1:
            return httpx.Response(503, text="temporary")
        return httpx.Response(
            200,
            text="observation_date,DFF\n2026-12-18,4.33\n",
            headers={"Content-Type": "text/csv"},
        )

    ext_res = await providers_external.fetch(
        BusinessQuery(
            capability="external_data",
            source="ext_fred",
            parameters={"dataset": "series", "arguments_json": '{"params": {"series": "DFF"}}'},
        ),
        transport=httpx.MockTransport(ext_handler),
    )
    assert ext_calls == 2
    assert ext_res.status == "snapshot"
    assert ext_res.rows[0]["DFF"] == "4.33"

    # 3. providers_market: retries transient 503 via provider_http
    mkt_calls = 0

    def mkt_handler(_req: httpx.Request) -> httpx.Response:
        nonlocal mkt_calls
        mkt_calls += 1
        if mkt_calls == 1:
            return httpx.Response(503, text="busy")
        return httpx.Response(200, content=b'var datelist="ok";var KLC_TD_SH=datelist;')

    async with providers_market.MarketProvider(
        transport=httpx.MockTransport(mkt_handler)
    ) as market_provider:
        reader = providers_market._Reader(market_provider._client, market_provider._semaphore)
        raw_cal = await reader.raw(providers_market.CALENDAR_URL)
        assert mkt_calls == 2
        assert b"datelist" in raw_cal

    # 4. providers_gsdatabase: strips proxy env (trust_env=False) and retries transient 503
    providers_gsdatabase.clear_token_cache()
    monkeypatch.setenv("GSDATABASE_TOKEN", "synthetic-static-token")
    gs_calls = 0

    def gs_handler(req: httpx.Request) -> httpx.Response:
        nonlocal gs_calls
        gs_calls += 1
        if gs_calls == 1:
            return httpx.Response(503, text="upstream busy")
        return httpx.Response(
            200, json={"modules": [{"module_key": "six_cycle", "title": "六周期"}]}
        )

    gs_res = await providers_gsdatabase.fetch(
        BusinessQuery(
            capability="quant_factor_data",
            source="gsdatabase",
            parameters={"dataset": "gs_macro", "view": "modules"},
        ),
        transport=httpx.MockTransport(gs_handler),
    )
    assert gs_calls == 2
    assert gs_res.status == "complete"
    assert gs_res.rows[0]["module_key"] == "six_cycle"

    # 5. bridge_client wired to bridge_protocol: rejects non-loopback & sends canonical protocol envelope
    key_file = tmp_path / "gw.key"
    key_file.write_text("k" * 40, encoding="ascii")
    os.chmod(key_file, 0o600)
    monkeypatch.setenv("RWB_TENANT_GATEWAY_KEY_FILE", str(key_file))
    monkeypatch.setenv("RWB_TENANT_USER", "user-wave3")
    monkeypatch.setenv("RWB_DATA_BRIDGE_HOST", "localhost")
    monkeypatch.setenv("RWB_DATA_BRIDGE_URL", "http://127.0.0.1:8089/unexpected-path")
    assert bridge_client.bridge_configured() is False

    monkeypatch.setenv("RWB_DATA_BRIDGE_URL", "http://127.0.0.1:8089")
    assert bridge_client.bridge_configured() is True

    captured_envelopes: list[dict] = []

    def bridge_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/server/internal/data-bridge/query":
            body = json.loads(request.content)
            captured_envelopes.append(body)
            if body["query"]["source"] == "cls":
                return httpx.Response(
                    502,
                    json={"error": {"code": "raw secret leak / invalid!"}},
                )
            return httpx.Response(
                200,
                json=bridge_protocol.build_result_envelope(
                    rows=[{"symbol": "600519.SH", "close": 1500.0}],
                    provider_id="akshare",
                ),
            )
        return httpx.Response(404)

    real_async_client = httpx.AsyncClient

    def _patched_bridge_client(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(bridge_handler)
        return real_async_client(*args, **kwargs)

    with patch(
        "app.research_web.datahub.bridge_client.httpx.AsyncClient",
        side_effect=_patched_bridge_client,
    ):
        res = await bridge_client.bridge_execute(
            BusinessQuery(
                capability="market_bars", source="akshare", parameters={"asset": "600519.SH"}
            )
        )
        assert res.status == "complete"
        assert res.metadata["via_local_data_bridge"] is True
        assert captured_envelopes[0]["protocol"] == bridge_protocol.BRIDGE_PROTOCOL_VERSION

        with pytest.raises(ProviderError) as err:
            await bridge_client.bridge_execute(
                BusinessQuery(capability="search_news", source="cls", parameters={"query": "test"})
            )
        # Non-snake-case raw error string is sanitized to canonical fallback code
        assert str(err.value) == "local_data_bridge_error"


@pytest.mark.asyncio
async def test_akshare_index_kline_sh_csi_and_sz_cni_fallback_on_stale_or_empty_slice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """When Sina/EM return stale/empty frames for .SH/.SZ price indices, fall back to CSI/CNI preserving requested asset."""
    import sys
    from types import ModuleType

    import pandas as pd

    import app.research_web.datahub.providers_akshare as ak_provider
    from app.research_web.datahub.contracts import BusinessQuery

    package = ModuleType("akshare")
    csi_calls: list[dict[str, str]] = []
    cni_calls: list[dict[str, str]] = []

    def stale_sina(**kwargs):
        # Returns rows strictly before requested 2026 range (simulating discontinued Sina feed for 000922)
        return pd.DataFrame(
            [{"date": "2020-01-02", "open": 4000.0, "high": 4050.0, "low": 3980.0, "close": 4020.0}]
        )

    def empty_em(**kwargs):
        return pd.DataFrame(columns=["date", "open", "high", "low", "close"])

    def fake_csindex(**kwargs):
        csi_calls.append(dict(kwargs))
        if kwargs.get("start_date") == "20261231":
            return pd.DataFrame()
        return pd.DataFrame(
            [
                {
                    "日期": "2026-12-30",
                    "开盘": 5600.0,
                    "最高": 5630.0,
                    "最低": 5590.0,
                    "收盘": 5620.0,
                    "涨跌": 10.0,
                    "涨跌幅": 0.18,
                    "成交量": 1000000.0,
                    "成交金额": 120.5,
                    "滚动市盈率": 8.5,
                }
            ]
        )

    def fake_cni(**kwargs):
        cni_calls.append(dict(kwargs))
        return pd.DataFrame(
            [
                {
                    "日期": "2026-12-30",
                    "开盘价": 9000.0,
                    "最高价": 9050.0,
                    "最低价": 8980.0,
                    "收盘价": 9030.0,
                    "涨跌幅": 0.0055,
                    "成交量": 500000.0,
                    "成交额": 80.0,
                }
            ]
        )

    package.stock_zh_index_daily = stale_sina
    package.stock_zh_index_daily_em = empty_em
    package.stock_zh_index_hist_csindex = fake_csindex
    package.index_hist_cni = fake_cni
    monkeypatch.setitem(sys.modules, "akshare", package)
    monkeypatch.setattr(ak_provider, "_invoke", ak_provider.invoke_public)

    # 1. 000922.SH & 935000.SH fall back to CSI official endpoint with requested .SH asset label
    for sym, code in (("000922.SH", "000922"), ("935000.SH", "935000")):
        res = await ak_provider.fetch(
            BusinessQuery(
                capability="market_bars",
                source="akshare",
                parameters={
                    "asset": sym,
                    "asset_type": "index",
                    "start_date": "2026-01-01",
                    "end_date": "2026-12-31",
                    "frequency": "daily",
                    "adjustment": "none",
                },
            )
        )
        assert res.status == "complete"
        assert len(res.rows) == 1
        assert res.rows[0]["asset"] == sym
        assert res.rows[0]["date"] == "2026-12-30"
        assert res.rows[0]["close"] == 5620.0
        assert res.metadata["upstream_id"] == "csindex"
        assert csi_calls[-1]["symbol"] == code

    # 2. 399303.SZ falls back to CNI official endpoint with requested .SZ asset label
    res_sz = await ak_provider.fetch(
        BusinessQuery(
            capability="market_bars",
            source="akshare",
            parameters={
                "asset": "399303.SZ",
                "asset_type": "index",
                "start_date": "2026-01-01",
                "end_date": "2026-12-31",
                "frequency": "daily",
                "adjustment": "none",
            },
        )
    )
    assert res_sz.status == "complete"
    assert len(res_sz.rows) == 1
    assert res_sz.rows[0]["asset"] == "399303.SZ"
    assert res_sz.rows[0]["close"] == 9030.0
    assert res_sz.metadata["upstream_id"] == "cnindex"
    assert cni_calls[-1]["symbol"] == "399303"

    # 3. Single unclosed-today query where Sina/EM/CSI all have 0 rows in range -> clean empty (NOT failed/vendor_unreachable)
    res_empty = await ak_provider.fetch(
        BusinessQuery(
            capability="market_bars",
            source="akshare",
            parameters={
                "asset": "000922.SH",
                "asset_type": "index",
                "start_date": "2026-12-31",
                "end_date": "2026-12-31",
                "frequency": "daily",
                "adjustment": "none",
            },
        )
    )
    assert res_empty.status == "empty"
    assert res_empty.rows == []
