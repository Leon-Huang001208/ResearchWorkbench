"""Research desk handoff and read-only operations regressions."""

import asyncio
import hashlib
import json
import os
import time
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient
from test_api import isolated_keyring  # noqa: F401

from app.research_web.main import create_app
from app.research_web.operations import _managed_state
from app.research_web.service import ResearchService
from app.research_web.store import Store


class NativeFixture:
    def __init__(self):
        self.history_calls = 0

    async def rpc(self, method, payload):
        if method == "host.describe":
            return {
                "version": "fixture",
                "provider": "fixture",
                "cwd": payload.get("cwd"),
            }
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
        self.history_calls += 1
        return []

    async def close(self):
        return None

    async def frames(self, channel):
        yield {"type": "connected", "channel": channel}
        await asyncio.Event().wait()


def nav_payload():
    return {
        "ErrCode": 0,
        "TotalCount": 1,
        "PageSize": 100,
        "PageIndex": 1,
        "Data": {
            "LSJZList": [
                {
                    "FSRQ": "2025-12-31",
                    "DWJZ": "1.2",
                    "LJJZ": "1.3",
                    "JZZZL": "0.1",
                    "FHSP": "",
                }
            ],
            "FundType": "002",
        },
    }


@pytest.fixture
def api(tmp_path):
    service = ResearchService(NativeFixture(), Store(tmp_path))
    service.datahub.transport = httpx.MockTransport(
        lambda request: httpx.Response(200, json=nav_payload())
    )
    with TestClient(create_app(service)) as client:
        service.connected = {"mux", "host"}
        yield client, service


def _wait_for_desk_query(client, query_id):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        response = client.get(f"/api/research/data/queries/{query_id}")
        assert response.status_code == 200, response.text
        status = response.json()
        if status["status"] != "running":
            return status
        time.sleep(0.01)
    raise AssertionError("Research desk query still running after 5 seconds")


def test_research_desk_query_is_idempotent_and_exposes_safe_status(api):
    client, service = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    payload = {
        "session_id": sid,
        "section": "funds",
        "query": {
            "capability": "fund_data",
            "parameters": {"dataset": "nav", "code": "000001", "limit": 20},
        },
    }
    headers = {"Idempotency-Key": "desk-query-0001"}
    first = client.post("/api/research/data/queries", json=payload, headers=headers)
    second = client.post("/api/research/data/queries", json=payload, headers=headers)
    assert first.status_code == 202, first.text
    assert second.status_code == 202
    assert first.json()["id"] == second.json()["id"]
    query_id = first.json()["id"]
    status = _wait_for_desk_query(client, query_id)
    assert status["status"] == "completed"
    assert status["dataset"]["row_count"] == 1
    assert "sample" not in status["dataset"]
    listed = client.get("/api/research/data/queries?section=funds").json()["items"]
    assert listed[0] == status
    assert client.get("/api/research/data/queries?section=market").json()["items"] == []
    assert len(service.datahub.list(sid)) == 1


def test_index_workspace_query_persists_and_reads_a_frozen_quote(api, monkeypatch):
    import pandas as pd

    from app.research_web.datahub import catalog, providers_wind

    client, service = api
    monkeypatch.setattr(
        catalog,
        "_dependency_status",
        lambda source_id, _dependencies: (
            source_id == "wind",
            None if source_id == "wind" else "blocked_dependency",
        ),
    )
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

    def fetch_index_quotes(*, codes):
        assert codes == ["000300.SH"]
        return pd.DataFrame(
            [
                {
                    "code": codes[0],
                    "name": "沪深300",
                    "trade_date": "2026-11-27",
                    "close": 3912.5,
                    "pct_change": 0,
                }
            ]
        )

    monkeypatch.setattr(
        providers_wind,
        "_make_adapter",
        lambda: SimpleNamespace(
            is_available=lambda: True, close=lambda: None, fetch_index_quotes=fetch_index_quotes
        ),
    )
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    submitted = client.post(
        "/api/research/data/queries",
        json={
            "session_id": sid,
            "section": "indexes",
            "query": {
                "capability": "index_data",
                "source": "wind",
                "parameters": {"index": "000300.SH", "dataset": "quotes"},
            },
        },
        headers={"Idempotency-Key": "asset-index-quote-test"},
    )
    assert submitted.status_code == 202, submitted.text
    query_id = submitted.json()["id"]
    record = _wait_for_desk_query(client, query_id)
    assert record["dataset"]["status"] == "complete", record
    assert client.get("/api/research/data/queries?section=indexes").json()["items"] == [record]
    assert client.get("/api/research/data/queries?section=funds").json()["items"] == []
    did = record["dataset"]["dataset_id"]
    rows = client.get(f"/api/research/sessions/{sid}/datasets/{did}/rows").json()["items"]
    assert len(rows) == 1
    assert rows[0]["asset"] == "000300.SH"
    assert rows[0]["price"] == 3912.5
    assert rows[0]["change_pct"] == 0


def test_desk_query_response_models_document_shape_without_filtering_runtime(api):
    """The documented schema must never become a runtime serializer.

    Attaching these models through ``response_model`` would add validation and
    coercion to live responses. The contract is documentation-only: assert the
    OpenAPI schema is registered, no route uses ``response_model``, the models
    tolerate unknown keys, and the raw envelope is unchanged.
    """
    client, _service = api
    schema = client.get("/openapi.json").json()

    created = schema["paths"]["/api/research/data/queries"]["post"]["responses"]["202"]
    created_ref = created["content"]["application/json"]["schema"]["$ref"]
    assert created_ref.endswith("/DeskQueryRecord")
    listed = schema["paths"]["/api/research/data/queries"]["get"]["responses"]["200"]
    assert listed["content"]["application/json"]["schema"]["$ref"].endswith("/DeskQueryList")
    detail = schema["paths"]["/api/research/data/queries/{query_id}"]["get"]["responses"]["200"]
    assert detail["content"]["application/json"]["schema"]["$ref"].endswith("/DeskQueryRecord")

    # Runtime projection is owned by ``_public_query``; the model is wider
    # (``extra="allow"``) and adds no validation to the response path.
    from app.research_web.asset_routes import router as asset_router
    from app.research_web.schemas_responses import DeskQueryRecord
    from app.research_web.workbench import router as workbench_router

    assert DeskQueryRecord.model_config.get("extra") == "allow"
    documented = {
        ("/api/research/data/queries", "POST"),
        ("/api/research/data/queries", "GET"),
        ("/api/research/data/queries/{query_id}", "GET"),
        ("/api/research/data/queries/{query_id}/cancel", "POST"),
        ("/api/research/assets/observations", "POST"),
        ("/api/research/assets/observations", "GET"),
        ("/api/research/assets/observations/{observation_id}", "GET"),
    }
    routes = {
        (route.path, method): route
        for route in (*workbench_router.routes, *asset_router.routes)
        for method in route.methods
    }
    assert all(routes[key].response_model is None for key in documented)
    body = client.get("/api/research/data/queries").json()
    assert set(body) == {"items"}


def test_handoff_copies_only_selected_datasets_and_freezes_page_context(api):
    client, service = api
    source = client.post("/api/research/sessions", json={}).json()["id"]
    query = service.datahub.query
    from app.research_web.datahub import BusinessQuery

    one = asyncio.run(
        query(
            source,
            "one",
            BusinessQuery(
                capability="fund_data",
                parameters={"dataset": "nav", "code": "000001", "limit": 20},
            ),
        )
    )
    two = asyncio.run(
        query(
            source,
            "two",
            BusinessQuery(
                capability="fund_data",
                parameters={"dataset": "profile", "code": "000001"},
                refresh=True,
            ),
        )
    )
    response = client.post(
        "/api/research/handoffs",
        json={
            "source_session_id": source,
            "target_mode": "claw",
            "section": "funds",
            "dataset_ids": [one["dataset_id"]],
            "context": {
                "code": "000001",
                "source": "eastmoney_fund",
                "as_of": "2025-12-31",
            },
        },
        headers={"Idempotency-Key": "handoff-0001"},
    )
    assert response.status_code == 201, response.text
    target = response.json()
    assert target["mode"] == "claw"
    copied = service.datahub.list(target["session_id"])
    assert len(copied) == 1
    assert copied[0]["origin_dataset_id"] == one["dataset_id"]
    assert copied[0]["origin_dataset_id"] != two["dataset_id"]
    context_path = (
        service.store.directory(target["session_id"]) / response.json()["context_file"]["path"]
    )
    frozen = json.loads(context_path.read_text())
    assert frozen["section"] == "funds"
    assert frozen["context"]["code"] == "000001"
    assert str(service.store.root) not in response.text


def test_artifacts_and_operations_never_return_contents_or_secrets(api, tmp_path):
    client, service = api
    sid = client.post("/api/research/sessions", json={}).json()["id"]
    output = service.store.directory(sid) / "outputs" / "report.html"
    output.write_text("<p>private prompt canary</p>")
    service.store.files(sid)
    service.store.data.setdefault("operation_audit", []).append(
        {"kind": "approval", "outcome": "approve", "at": 1767225600.0}
    )
    service.store.save()

    artifacts = client.get("/api/research/artifacts").json()
    assert artifacts["items"][0]["name"] == "report.html"
    assert "private prompt canary" not in json.dumps(artifacts)

    for endpoint in ("summary", "usage", "tools", "datahub", "services", "storage"):
        response = client.get(f"/api/research/operations/{endpoint}?range=30d")
        assert response.status_code == 200, response.text
        text = response.text
        assert "private prompt canary" not in text
        assert "api_key" not in text.casefold()
    usage = client.get("/api/research/operations/usage?range=30d").json()
    assert usage["cost"]["status"] == "not_configured"
    assert usage["tokens"]["known"] is False
    storage = client.get("/api/research/operations/storage").json()
    assert {item["id"] for item in storage["categories"]} >= {
        "attachments",
        "datasets",
        "artifacts",
        "logs",
        "dsh_source",
        "report_projects",
    }
    assert Path(storage["scope"]).resolve() == tmp_path.resolve()


def test_global_artifacts_ignore_deleted_sessions_until_restored(api):
    client, service = api
    active = client.post("/api/research/sessions", json={}).json()["id"]
    deleted = client.post("/api/research/sessions", json={}).json()["id"]
    for sid, filename in ((active, "active.md"), (deleted, "deleted.md")):
        output = service.store.directory(sid) / "outputs" / filename
        output.write_text(filename, encoding="utf-8")
        service.store.files(sid)

    assert client.delete(f"/api/research/sessions/{deleted}").status_code == 200
    global_items = client.get("/api/research/artifacts").json()["items"]
    assert [item["name"] for item in global_items] == ["active.md"]

    explicit = client.get(f"/api/research/artifacts?session_id={deleted}")
    assert explicit.status_code == 410
    assert explicit.json()["error"]["code"] == "session_deleted"

    assert client.post(f"/api/research/sessions/{deleted}/restore").status_code == 200
    restored_names = {
        item["name"] for item in client.get("/api/research/artifacts").json()["items"]
    }
    assert restored_names == {"active.md", "deleted.md"}


def test_handoff_rejects_unknown_dataset_before_creating_target(api):
    client, service = api
    source = client.post("/api/research/sessions", json={}).json()["id"]
    before = set(service.store.data["sessions"])
    response = client.post(
        "/api/research/handoffs",
        json={
            "source_session_id": source,
            "target_mode": "fingpt",
            "section": "market",
            "dataset_ids": ["00000000-0000-0000-0000-000000000000"],
            "context": {"market": "CN"},
        },
        headers={"Idempotency-Key": "handoff-invalid-dataset"},
    )
    assert response.status_code == 400
    assert set(service.store.data["sessions"]) == before


def test_handoff_rejects_oversized_page_context_before_creating_target(api):
    client, service = api
    source = client.post("/api/research/sessions", json={}).json()["id"]
    before = set(service.store.data["sessions"])
    response = client.post(
        "/api/research/handoffs",
        json={
            "source_session_id": source,
            "target_mode": "claw",
            "section": "documents",
            "context": {"summary": "x" * (65 * 1024)},
        },
        headers={"Idempotency-Key": "handoff-large-context"},
    )
    assert response.status_code == 400
    assert "64 KiB" in response.text
    assert set(service.store.data["sessions"]) == before


def test_operations_summary_loads_each_session_history_once(api):
    client, service = api
    client.post("/api/research/sessions", json={})
    service.client.history_calls = 0
    response = client.get("/api/research/operations/summary?range=today")
    assert response.status_code == 200, response.text
    assert service.client.history_calls == 1
    assert "reports" in response.json()


def test_managed_process_requires_matching_state_fingerprint_and_command(tmp_path, monkeypatch):
    root = tmp_path / "research-web"
    run = tmp_path / "run"
    root.mkdir()
    run.mkdir()
    command = ["python", "-m", "uvicorn", "app.research_web.main:app"]
    signature = ["app.research_web.main:app", "8088"]
    payload = json.dumps(command, ensure_ascii=False, separators=(",", ":"))
    state = {
        "version": 1,
        "role": "web",
        "pid": os.getpid(),
        "port": 8088,
        "started_at": 1.0,
        "project_root": str(Path(__file__).parents[2].resolve()),
        "data_root": str(root.resolve()),
        "command": command,
        "fingerprint": hashlib.sha256(payload.encode()).hexdigest(),
        "signature": signature,
    }
    (run / "web.json").write_text(json.dumps(state))
    monkeypatch.setattr(
        "app.research_web.operations.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0,
            stdout="python -m uvicorn app.research_web.main:app --port 8088",
        ),
    )
    assert _managed_state(root, "web", 8088)["process_running"] is True

    state["command"].append("--tampered")
    (run / "web.json").write_text(json.dumps(state))
    assert _managed_state(root, "web", 8088)["process_running"] is False


def test_desk_reports_unavailable_session_before_accepting_query(api):
    client, service = api
    payload = {
        "session_id": "11111111-1111-4111-8111-111111111111",
        "section": "funds",
        "query": {"capability": "fund_data", "parameters": {"dataset": "nav", "code": "161725"}},
    }
    response = client.post(
        "/api/research/data/queries",
        json=payload,
        headers={"Idempotency-Key": "fund-missing-session"},
    )
    assert response.json()["error"]["code"] == "workbench_session_unavailable"
    assert not service.store.data["data_query_keys"]
    payload["session_id"] = None
    response = client.post(
        "/api/research/data/queries", json=payload, headers={"Idempotency-Key": "fund-new-session"}
    )
    assert response.status_code == 202, response.text


def test_unified_datahub_tools_and_queries_endpoints(api):
    client, service = api

    tools = client.get("/api/research/data/tools")
    assert tools.status_code == 200
    assert len(tools.json()["domains"]) == 10

    detail = client.get("/api/research/data/tools/get_fund_quote")
    assert detail.status_code == 200
    assert detail.json()["tool"]["name"] == "get_fund_quote"
    assert client.get("/api/research/data/tools/nonexistent_tool").status_code == 404

    executed = client.post(
        "/api/research/data/tools/get_fund_quote/execute",
        json={"scope": "market", "arguments": {"code": "000001"}, "refresh": True},
    )
    assert executed.status_code == 200, executed.text
    body = executed.json()
    assert body["data_success"] is True
    assert body["scope"] == "market"
    assert len(body["rows"]) == 1
    assert body["export_url"].startswith("/api/research/data/system/market/datasets/")

    csv_file = client.get(body["export_url"])
    assert csv_file.status_code == 200
    assert "text/csv" in csv_file.headers["content-type"]
    assert "1.2" in csv_file.text

    csv_export = client.get(f"/api/research/data/system/market/{body['dataset_id']}/export")
    assert csv_export.status_code == 200
    assert "text/csv" in csv_export.headers["content-type"]

    sessions_before = set(service.store.data["sessions"])
    sys_q = client.post(
        "/api/research/data/queries",
        json={
            "scope": "market",
            "tool_name": "get_fund_quote",
            "arguments": {"code": "000001"},
            "refresh": True,
        },
        headers={"Idempotency-Key": "desk-system-tool-1"},
    )
    assert sys_q.status_code == 202, sys_q.text
    qid = sys_q.json()["id"]
    for _ in range(50):
        st = client.get(f"/api/research/data/queries/{qid}").json()
        if st["status"] != "running":
            break
        client.portal.call(asyncio.sleep, 0.01)
    assert st["status"] == "completed"
    assert st["session_id"] == "market"
    assert set(service.store.data["sessions"]) == sessions_before

    sid = client.post("/api/research/sessions", json={}).json()["id"]
    internal = client.post(
        "/api/research/internal/data/business-query",
        json={
            "session_id": sid,
            "call_id": "internal-tool-call-1",
            "tool_name": "get_fund_quote",
            "arguments": {"code": "000001"},
            "refresh": True,
        },
        headers={"X-Research-Data-Key": service.datahub.control["token"]},
    )
    assert internal.status_code == 200, internal.text
    assert internal.json()["data_success"] is True


def test_operations_storage_cleanup_preserves_active_logs_and_user_data(api):
    client, service = api
    root = service.store.root

    # Seed regenerable caches
    market_cache = root / "market-cache"
    market_cache.mkdir(parents=True, exist_ok=True)
    cache_file = market_cache / "quote.json"
    cache_file.write_text('{"cached": true}', encoding="utf-8")

    # Seed old (>24h) and active (<24h) logs plus a protected JSON baseline
    logs_dir = root.parent / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    old_log = logs_dir / "model-upgrade.log"
    old_log.write_bytes(b"old" * 1024)
    old_ts = time.time() - 90000
    os.utime(old_log, (old_ts, old_ts))
    active_log = logs_dir / "web.log"
    active_log.write_bytes(b"live" * 512)
    baseline_json = logs_dir / "resident-baseline.json"
    baseline_json.write_text("{}", encoding="utf-8")

    # Seed protected user report project, symlink inside cache, and subdir log under logs/
    report_dir = root / "report-projects" / "p1"
    report_dir.mkdir(parents=True, exist_ok=True)
    user_report = report_dir / "report.md"
    user_report.write_text("# Keep me", encoding="utf-8")
    outside_secret = root / "keep-outside.txt"
    outside_secret.write_text("do-not-delete", encoding="utf-8")
    symlink_in_cache = market_cache / "escape-link.json"
    symlink_in_cache.symlink_to(outside_secret)
    sub_logs = logs_dir / "feishu-bot"
    sub_logs.mkdir(parents=True, exist_ok=True)
    nested_old_log = sub_logs / "old-nested.log"
    nested_old_log.write_bytes(b"keep-nested")
    os.utime(nested_old_log, (old_ts, old_ts))

    # Missing X-Research-User-Action header is rejected with 403.
    denied = client.post(
        "/api/research/operations/storage/cleanup", json={"scope": "caches_and_logs"}
    )
    assert denied.status_code == 403
    assert denied.json()["error"]["code"] == "explicit_user_action_required"

    # Storage projection reports reclaimable estimate.
    st_before = client.get("/api/research/operations/storage")
    assert st_before.status_code == 200
    cleanable = st_before.json()["cleanable"]
    assert cleanable["reclaimable_files"] == 2
    assert cleanable["reclaimable_bytes"] == len(b"old" * 1024) + len('{"cached": true}')
    assert cleanable["skipped_active_logs"] == 1

    # Explicit user action safely cleans only caches and >24h old .log files.
    res = client.post(
        "/api/research/operations/storage/cleanup",
        json={"scope": "caches_and_logs"},
        headers={"X-Research-User-Action": "?1"},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["ok"] is True
    assert body["removed_files"] == 2
    assert body["reclaimed_bytes"] == len(b"old" * 1024) + len('{"cached": true}')
    assert not cache_file.exists()
    assert not old_log.exists()
    assert active_log.exists()
    assert baseline_json.exists()
    assert user_report.exists()
    assert outside_secret.exists()
    assert symlink_in_cache.is_symlink()
    assert nested_old_log.exists()


def test_operations_storage_selective_cleanup_by_category_and_item(api):
    client, service = api
    root = service.store.root

    # 1. Logs: 2 old (>24h, one >7d) + 1 active (<24h)
    logs_dir = root.parent / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_3d = logs_dir / "medium-old.log"
    log_3d.write_bytes(b"a" * 2048)
    ts_3d = time.time() - 3 * 86400
    os.utime(log_3d, (ts_3d, ts_3d))

    log_10d = logs_dir / "very-old.log"
    log_10d.write_bytes(b"b" * 4096)
    ts_10d = time.time() - 10 * 86400
    os.utime(log_10d, (ts_10d, ts_10d))

    active_log = logs_dir / "web.log"
    active_log.write_bytes(b"live" * 128)

    # 2. Historical report workflow runs & history/ vs protected draft/ & versions/ & active run
    wf_root = root / "report-workflows"
    draft_file = wf_root / "weekly" / "draft" / "workflow.yaml"
    draft_file.parent.mkdir(parents=True, exist_ok=True)
    draft_file.write_text("name: weekly\n", encoding="utf-8")
    ver_file = wf_root / "weekly" / "versions" / "1" / "workflow.yaml"
    ver_file.parent.mkdir(parents=True, exist_ok=True)
    ver_file.write_text("version: 1\n", encoding="utf-8")
    hist_a = wf_root / "weekly" / "history" / "page-001.png"
    hist_a.parent.mkdir(parents=True, exist_ok=True)
    hist_a.write_bytes(b"pngA" * 512)
    hist_b = wf_root / "weekly" / "history" / "page-002.png"
    hist_b.write_bytes(b"pngB" * 256)
    old_run_file = wf_root / "runs" / "run-done-1" / "output.pdf"
    old_run_file.parent.mkdir(parents=True, exist_ok=True)
    old_run_file.write_bytes(b"pdf" * 1024)

    # 3. Historical dataset snapshot under idle session vs running session
    idle_sid = client.post("/api/research/sessions", json={"title": "旧研究"}).json()["id"]
    running_sid = client.post("/api/research/sessions", json={"title": "运行中"}).json()["id"]
    service.running[running_sid] = True

    idle_ds = root / "sessions" / idle_sid / "inputs" / "datasets" / "ds-idle-0001"
    idle_ds.mkdir(parents=True, exist_ok=True)
    (idle_ds / "manifest.json").write_text(
        json.dumps({"capability": "get_stock_kline", "provider": "baostock"}), encoding="utf-8"
    )
    (idle_ds / "rows.json").write_text("[1,2,3]", encoding="utf-8")

    run_ds = root / "sessions" / running_sid / "inputs" / "datasets" / "ds-active-0001"
    run_ds.mkdir(parents=True, exist_ok=True)
    (run_ds / "rows.json").write_text("[4,5,6]", encoding="utf-8")

    # 4. Legacy report project history/ vs protected versions/
    proj_ver = root / "report-projects" / "p1" / "versions" / "1" / "template.docx"
    proj_ver.parent.mkdir(parents=True, exist_ok=True)
    proj_ver.write_bytes(b"tpl")
    proj_hist = root / "report-projects" / "p1" / "history" / "old.pdf"
    proj_hist.parent.mkdir(parents=True, exist_ok=True)
    proj_hist.write_bytes(b"oldpdf" * 300)

    # Fetch 7-day retention catalog: only log_10d appears in old_logs; log_3d & active_log skipped.
    res_7d = client.get("/api/research/operations/storage?include_items=true&min_log_age_hours=168")
    assert res_7d.status_code == 200, res_7d.text
    groups_7d = {g["id"]: g for g in res_7d.json()["cleanup_groups"]}
    assert [i["label"] for i in groups_7d["old_logs"]["items"]] == ["very-old.log"]
    assert groups_7d["old_logs"]["skipped_active_logs"] == 2
    assert groups_7d["datasets"]["default_selected"] is False
    assert [i["id"] for i in groups_7d["datasets"]["items"]] == [
        f"datasets:{idle_sid}:ds-idle-0001"
    ]
    assert len(groups_7d["report_workflow_history"]["items"]) == 3
    assert [i["id"] for i in groups_7d["report_project_history"]["items"]] == [
        "report_project_history:p1:old.pdf"
    ]

    # Pick only 1 specific log file + 1 specific workflow history file + forged traversal ID.
    res_pick = client.post(
        "/api/research/operations/storage/cleanup",
        json={
            "categories": ["report_project_history"],
            "item_ids": [
                "old_logs:very-old.log",
                "report_workflow_history:history:weekly:page-001.png",
                "old_logs:../research-web/index.json",
                f"datasets:{running_sid}:ds-active-0001",
            ],
            "min_log_age_hours": 168,
            "dry_run": False,
        },
        headers={"X-Research-User-Action": "?1"},
    )
    assert res_pick.status_code == 200, res_pick.text
    body = res_pick.json()
    assert body["ok"] is True
    assert body["removed_items"] == 3
    assert body["removed_files"] == 3
    assert body["rejected_item_ids_count"] == 2
    assert not log_10d.exists()
    assert log_3d.exists()
    assert active_log.exists()
    assert not hist_a.exists()
    assert hist_b.exists()
    assert old_run_file.exists()
    assert not proj_hist.exists()
    # Protected templates, versions, running session dataset remain untouched.
    assert draft_file.exists()
    assert ver_file.exists()
    assert proj_ver.exists()
    assert run_ds.exists()
    assert idle_ds.exists()

    # Now clean idle dataset snapshot explicitly by item_id.
    res_ds = client.post(
        "/api/research/operations/storage/cleanup",
        json={"item_ids": [f"datasets:{idle_sid}:ds-idle-0001"]},
        headers={"X-Research-User-Action": "?1"},
    )
    assert res_ds.status_code == 200, res_ds.text
    assert res_ds.json()["removed_files"] == 2
    assert not idle_ds.exists()
    assert run_ds.exists()


@pytest.mark.parametrize(
    "asset,status,expected",
    [
        ("00700.HK", 403, "gjresearch_data_access_denied"),
        ("00700.HK", None, "gjresearch_request_failed"),
        ("BABA.US", 429, "gjresearch_request_failed"),
        ("BABA.US", 401, "gjresearch_credential_missing"),
    ],
)
def test_gj_equity_failure_reaches_business_audit_and_history(tmp_path, asset, status, expected):
    from unittest.mock import AsyncMock, Mock, patch

    from app.research_web.asset_workspace import AssetWorkspace
    from app.research_web.datahub import providers_gjresearch as gj
    from app.research_web.datahub.providers_gjresearch import SOURCE, fetch
    from app.research_web.datahub.reliability import execute
    from app.research_web.store import StoreError
    from app.research_web.workbench import _extract_audit_failure_code

    dates = {"start_date": "2026-12-10", "end_date": "2026-12-16"}
    request = httpx.Request("POST", gj.ENDPOINT)
    failure = (
        httpx.ReadTimeout("opaque upstream detail", request=request)
        if status is None
        else httpx.HTTPStatusError(
            "opaque upstream detail",
            request=request,
            response=httpx.Response(status, request=request),
        )
    )
    jobs = AssetWorkspace(Mock(store=Store(tmp_path))).history_jobs
    jobs.hub.source_configuration_digest.return_value = "fixture"
    row = dict(
        id="job",
        state="running",
        session_id="sid",
        asset=asset,
        source=SOURCE,
        source_configuration_digests={SOURCE: "fixture"},
        **dates,
    )
    connections = Mock(read_source_secret=Mock(return_value="fixture"))

    async def query_history(sid, call_id, query):
        async def run(source):
            assert source == SOURCE
            return await fetch(query, connections=connections)

        result, _ = await execute(
            resolve=lambda skipped: "global_indices" if skipped else SOURCE,
            source_id=lambda source: source,
            fetch=run,
            allow_fallback=True,
        )
        assert result.status == "failed" and len(result.attempted_sources) == 1
        assert result.attempted_sources[0]["failure_code"] is None
        response = {
            "status": result.status,
            "provider": SOURCE,
            "provider_metadata": {"execution_attempts": result.attempted_sources},
            "limitations": result.limitations,
        }
        assert _extract_audit_failure_code(response) == expected
        assert result.limitations == [
            expected,
            "historical_pit_not_verified",
            "provider_native_fields",
        ]
        return response

    jobs.hub.query = AsyncMock(side_effect=query_history)
    with (
        patch.object(gj, "_call_mcp", side_effect=failure) as upstream,
        pytest.raises(StoreError) as error,
    ):
        asyncio.run(jobs._query(row, "market_bars", dict(asset=asset, **dates), "bars"))
    assert error.value.code == expected and "opaque upstream detail" not in str(error.value)
    upstream.assert_awaited_once()


def test_workbench_audit_extracts_failure_code_from_limitations_and_attempts():
    from app.research_web.workbench import _extract_audit_failure_code

    assert (
        _extract_audit_failure_code(
            {
                "status": "failed",
                "provider_metadata": {"execution_attempts": [{"failure_code": None}]},
                "limitations": ["gjresearch_tool_failed", "CSV公式样式文本前置单引号"],
            }
        )
        == "gjresearch_tool_failed"
    )
    assert (
        _extract_audit_failure_code(
            {
                "status": "failed",
                "provider_metadata": {"execution_attempts": [{"failure_code": "upstream_timeout"}]},
                "limitations": ["gjresearch_tool_failed"],
            }
        )
        == "upstream_timeout"
    )
    assert (
        _extract_audit_failure_code(
            {
                "status": "failed",
                "limitations": ["Contains secret=123 or spaces"],
            }
        )
        == "provider_error"
    )


def test_operations_storage_cleanup_blocks_intermediate_symlinks_and_fails_closed(api, tmp_path):
    client, service = api
    root = service.store.root

    # 1. Intermediate symlink escape: sessions/<sid>/inputs -> external_dir/datasets/victim
    ext_dir = tmp_path.parent / f"external-victim-{int(time.time() * 1000)}"
    victim_file = ext_dir / "datasets" / "ds-victim" / "secret.json"
    victim_file.parent.mkdir(parents=True, exist_ok=True)
    victim_file.write_text('{"keep": true}', encoding="utf-8")

    sid = client.post("/api/research/sessions", json={"title": "链接测试"}).json()["id"]
    sess_dir = root / "sessions" / sid
    inputs_path = sess_dir / "inputs"
    if inputs_path.exists():
        import shutil

        shutil.rmtree(inputs_path)
    inputs_path.symlink_to(ext_dir)

    # 2. Protected dsh-source & workflow catalog.json + active workflow run + corrupt catalog fail-closed
    dsh_file = root.parent / "dsh-source" / "index.js"
    dsh_file.parent.mkdir(parents=True, exist_ok=True)
    dsh_file.write_text("console.log('keep');", encoding="utf-8")

    wf_root = root / "report-workflows"
    run_active = wf_root / "runs" / "run-active-1" / "draft.pdf"
    run_active.parent.mkdir(parents=True, exist_ok=True)
    run_active.write_bytes(b"running-pdf")
    run_done = wf_root / "runs" / "run-done-2" / "done.pdf"
    run_done.parent.mkdir(parents=True, exist_ok=True)
    run_done.write_bytes(b"done-pdf")

    # Mark run-active-1 as running in report_workflows catalog
    manager = service.report_workflows
    with manager.catalog._exclusive():
        manager.catalog.data.setdefault("runs", {})["run-active-1"] = {
            "id": "run-active-1",
            "workflow_id": "weekly",
            "status": "running",
        }
        manager.catalog.data["runs"]["run-done-2"] = {
            "id": "run-done-2",
            "workflow_id": "weekly",
            "status": "completed",
        }
        manager.catalog._save()

    # Invalid min_log_age_hours rejected cleanly (400)
    bad_age = client.get("/api/research/operations/storage?include_items=true&min_log_age_hours=99")
    assert bad_age.status_code == 400

    # Intermediate symlink dataset must NOT appear; active run must NOT appear; completed run DOES appear
    res = client.get("/api/research/operations/storage?include_items=true")
    assert res.status_code == 200, res.text
    groups = {g["id"]: g for g in res.json()["cleanup_groups"]}
    assert all("ds-victim" not in item["id"] for item in groups["datasets"]["items"])
    wf_ids = {item["id"] for item in groups["report_workflow_history"]["items"]}
    assert "report_workflow_history:run:run-active-1" not in wf_ids
    assert "report_workflow_history:run:run-done-2" in wf_ids

    # dry_run=True reports reclaimable bytes without deleting anything
    dry = client.post(
        "/api/research/operations/storage/cleanup",
        json={"categories": ["report_workflow_history"], "dry_run": True},
        headers={"X-Research-User-Action": "?1"},
    )
    assert dry.status_code == 200, dry.text
    assert dry.json()["dry_run"] is True
    assert dry.json()["removed_files"] == 1
    assert run_done.exists()

    # Corrupt workflow catalog.json -> fail-closed: neither active nor done runs are listed or deleted
    catalog_json = wf_root / "catalog.json"
    catalog_json.write_text("{corrupt json", encoding="utf-8")
    res_corrupt = client.get("/api/research/operations/storage?include_items=true")
    assert res_corrupt.status_code == 200, res_corrupt.text
    corrupt_wf_ids = {
        item["id"]
        for item in {g["id"]: g for g in res_corrupt.json()["cleanup_groups"]}[
            "report_workflow_history"
        ]["items"]
    }
    assert "report_workflow_history:run:run-active-1" not in corrupt_wf_ids
    assert "report_workflow_history:run:run-done-2" not in corrupt_wf_ids

    # Attempt cleanup while catalog is corrupt and against victim symlink
    clean_corrupt = client.post(
        "/api/research/operations/storage/cleanup",
        json={
            "categories": ["datasets", "report_workflow_history"],
            "item_ids": [
                f"datasets:{sid}:ds-victim",
                "report_workflow_history:run:run-active-1",
                "report_workflow_history:run:run-done-2",
            ],
        },
        headers={"X-Research-User-Action": "?1"},
    )
    assert clean_corrupt.status_code == 200, clean_corrupt.text
    assert clean_corrupt.json()["removed_files"] == 0
    assert victim_file.exists()
    assert run_active.exists()
    assert run_done.exists()
    assert dsh_file.exists()
    assert catalog_json.exists()
