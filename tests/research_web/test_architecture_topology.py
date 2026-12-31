"""Tests for code-driven architecture topology introspection endpoint."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web.architecture_topology import (
    DOMAIN_SPECS,
    _match_repo_file_domain,
    _summarize_commit_zh,
    build_architecture_topology,
    build_module_internal_topology,
    record_http_flow_event,
    should_observe_flow_path,
    should_publish_flow_event,
)
from app.research_web.architecture_topology import router as architecture_topology_router


def test_build_architecture_topology_introspects_routes_files_and_auto_discovers_new_domain():
    app = FastAPI()
    app.include_router(architecture_topology_router)

    @app.get("/api/research/data/catalog")
    def _catalog():
        return {}

    @app.get("/api/research/logic/themes")
    def _logic():
        return {}

    @app.get("/api/research/experimental-new-domain/ping")
    def _experimental():
        return {"ok": True}

    payload = build_architecture_topology(app)
    assert payload["schema"] == "rwb-architecture-topology-v1"
    assert len(payload["stages"]) == 5
    assert [s["code"] for s in payload["stages"]] == ["L5", "L4", "L3", "L2", "L1"]
    assert payload["topology_hash"]
    assert payload["summary"]["total_routes"] >= 4
    assert payload["summary"]["total_py_files"] > 20
    assert payload["summary"]["ast_verified_edges"] > 0
    assert payload["summary"]["rsi_feedback_edges"] > 0

    node_by_id = {n["id"]: n for n in payload["nodes"]}
    assert "datahub" in node_by_id
    assert "logic_os" in node_by_id
    assert "rsi_research" in node_by_id
    assert "rsi_datahub" in node_by_id
    assert node_by_id["datahub"]["route_count"] >= 1
    assert node_by_id["logic_os"]["route_count"] >= 1

    # Unmapped AI-added routes must be auto-discovered rather than silently hidden.
    assert "discovered_experimental_new_domain" in node_by_id
    discovered = node_by_id["discovered_experimental_new_domain"]
    assert discovered["discovered"] is True
    assert discovered["route_count"] == 1


def test_architecture_topology_http_endpoint_returns_live_runtime_counters():
    app = FastAPI()
    app.include_router(architecture_topology_router)

    class _FakeDataHub:
        def catalog_summary(self):
            return {
                "sources": [
                    {
                        "id": "wind",
                        "name": "Wind",
                        "readiness": {"configured": True, "allowed": True, "callable": True},
                    },
                    {
                        "id": "broken",
                        "name": "BrokenSource",
                        "readiness": {
                            "configured": True,
                            "allowed": True,
                            "callable": False,
                            "failure_code": "auth_failed",
                        },
                    },
                ]
            }

    class _FakeStore:
        def __init__(self):
            self.data = {
                "sessions": {
                    "s1": {"title": "测试深度研究", "status": "running", "updated_at": 1735600000},
                },
                "automation_events": [
                    {
                        "id": "a" * 64,
                        "source": "fed",
                        "kind": "announcement",
                        "created_at": 1735600100,
                        "blocked": None,
                        "subscriptions": {"archive": {"status": "succeeded", "attempt": 1}},
                    }
                ],
            }

    class _FakeResearch:
        datahub = _FakeDataHub()
        store = _FakeStore()

    app.state.research = _FakeResearch()

    client = TestClient(app)
    resp = client.get("/api/research/operations/architecture-topology")
    assert resp.status_code == 200
    body = resp.json()
    rt = body["summary"]["runtime"]
    assert rt["data_sources_total"] == 2
    assert rt["data_sources_callable"] == 1
    assert rt["data_sources_failing"] == 1
    assert rt["sessions_running"] == 1
    assert rt["automation_events_total"] == 1
    assert any(ev["kind"] == "data_error" for ev in body["recent_events"])
    assert any(ev["kind"] == "session" for ev in body["recent_events"])


def test_live_flow_event_bus_filters_passive_get_polls_and_emits_real_actions():
    app = FastAPI()
    app.include_router(architecture_topology_router)

    assert should_observe_flow_path("/api/research/data/catalog") is True
    assert should_observe_flow_path("/api/research/operations/architecture-topology") is False
    assert should_observe_flow_path("/api/research/operations/architecture-flow/stream") is False
    assert should_observe_flow_path("/api/research/resident") is False
    assert should_observe_flow_path("/api/research/navigation") is False
    assert should_observe_flow_path("/api/research/notifications") is False
    assert should_observe_flow_path("/api/research/today") is False

    # Passive read-only GET UI polling MUST NOT emit to LIVE_FLOW_BUS.
    for passive_path in (
        "/api/research/assets",
        "/api/research/data/catalog",
        "/api/research/reports",
        "/api/research/fingpt/sessions",
        "/api/research/operations/health",
        "/api/research/market/ticker",
        "/api/research/intel/flash",
        "/api/research/today",
        "/api/research/notifications",
        "/api/research/navigation",
    ):
        assert should_publish_flow_event(method="GET", path=passive_path, status_code=200) is False
        assert (
            record_http_flow_event(
                app,
                method="GET",
                path=passive_path,
                status_code=200,
                duration_ms=12.0,
            )
            is None
        )

    # Real mutations / execute actions / >=500 failures MUST emit to LIVE_FLOW_BUS.
    ev = record_http_flow_event(
        app,
        method="POST",
        path="/api/research/data/tools/get_index_quote/execute",
        status_code=200,
        duration_ms=24.6,
    )
    assert ev is not None
    assert ev["node_id"] == "datahub"
    assert ev["target_node_id"] == "dq_governance"
    assert ev["tone"] == "success"

    probe_ev = record_http_flow_event(
        app,
        method="GET",
        path="/api/research/data/probes",
        status_code=200,
        duration_ms=31.0,
    )
    assert probe_ev is not None
    assert probe_ev["node_id"] == "datahub"

    err_ev = record_http_flow_event(
        app,
        method="GET",
        path="/api/research/assets",
        status_code=502,
        duration_ms=88.0,
    )
    assert err_ev is not None
    assert err_ev["node_id"] == "assets"
    assert err_ev["tone"] == "danger"

    client = TestClient(app)
    resp = client.get("/api/research/operations/architecture-flow/recent")
    assert resp.status_code == 200
    items = resp.json()["items"]
    assert len(items) == 3
    assert {item["node_id"] for item in items} == {"datahub", "assets"}


def test_all_19_nodes_have_adjacent_layer_edges_and_valid_channel():
    app = FastAPI()
    app.include_router(architecture_topology_router)

    payload = build_architecture_topology(app)
    stage_order = {s["id"]: s["order"] for s in payload["stages"]}
    node_stage = {n["id"]: stage_order[n["stage"]] for n in payload["nodes"] if not n["discovered"]}
    assert len(node_stage) == 19

    # Every edge must carry a valid channel classification.
    for edge in payload["edges"]:
        assert edge["channel"] in {"data", "control", "rsi"}
        if edge["kind"] == "rsi_feedback":
            assert edge["channel"] == "rsi"

    # Zero isolated islands in the adjacent-layer (|Δstage| <= 1) canonical/dataflow view.
    adj_degree = {nid: 0 for nid in node_stage}
    for edge in payload["edges"]:
        if edge["kind"] == "code_import":
            continue
        src, dst = edge["source"], edge["target"]
        if src in node_stage and dst in node_stage and abs(node_stage[src] - node_stage[dst]) <= 1:
            adj_degree[src] += 1
            adj_degree[dst] += 1
    isolated = [nid for nid, deg in adj_degree.items() if deg == 0]
    assert isolated == [], f"Found isolated islands in adjacent-layer view: {isolated}"


def test_module_internal_topology_drills_into_datahub_and_generic_modules():
    app = FastAPI()
    app.include_router(architecture_topology_router)

    @app.get("/api/research/data/catalog")
    def _catalog():
        return {}

    client = TestClient(app)

    dh_resp = client.get("/api/research/operations/architecture-topology/module/datahub")
    assert dh_resp.status_code == 200
    dh = dh_resp.json()
    assert dh["scope"] == "module"
    assert dh["parent_node"]["id"] == "datahub"
    assert [s["code"] for s in dh["stages"]] == ["D4", "D3", "D2", "D1"]
    node_ids = {n["id"] for n in dh["nodes"]}
    assert {
        "dh_http_routes",
        "dh_broker_engine",
        "dh_snapshots",
        "dh_prov_commercial",
        "dh_prov_public",
    }.issubset(node_ids)
    assert dh["summary"]["total_py_files"] > 50
    assert dh["summary"]["ast_verified_edges"] > 0

    logic_resp = client.get("/api/research/operations/architecture-topology/module/logic_os")
    assert logic_resp.status_code == 200
    lg = logic_resp.json()
    assert lg["scope"] == "module"
    assert [s["code"] for s in lg["stages"]] == ["M4", "M3", "M2", "M1"]
    assert len(lg["nodes"]) > 0

    missing = client.get("/api/research/operations/architecture-topology/module/nonexistent_xyz")
    assert missing.status_code == 404


def test_all_19_modules_internal_topology_have_clean_chinese_layers_and_dataflow():
    app = FastAPI()
    app.include_router(architecture_topology_router)

    assert len(DOMAIN_SPECS) == 19
    rsi_expected = {"datahub", "dq_governance", "rsi_datahub", "rsi_research"}

    for spec in DOMAIN_SPECS:
        payload = build_module_internal_topology(app, spec.id)
        assert payload["scope"] == "module"
        assert payload["parent_node"]["id"] == spec.id
        assert len(payload["stages"]) >= 2, f"{spec.id} should have >=2 stages"
        assert len(payload["nodes"]) >= 3, f"{spec.id} should have >=3 internal nodes"
        assert payload["summary"]["total_py_files"] > 0, f"{spec.id} should ground real py files"

        for node in payload["nodes"]:
            assert not node["id"].startswith("f_0_"), f"raw id in {spec.id}: {node['id']}"
            assert ".py" not in node["title"], f"raw filename title in {spec.id}: {node['title']}"
            assert node["short_title"].strip()
            assert node["icon"].strip()
            assert node["file_count"] > 0 or node["route_count"] > 0

        dataflow_edges = [e for e in payload["edges"] if e["kind"] == "dataflow"]
        assert len(dataflow_edges) >= 1, f"{spec.id} missing canonical dataflow edges"

        if spec.id in rsi_expected:
            rsi_edges = [e for e in payload["edges"] if e["kind"] == "rsi_feedback"]
            assert len(rsi_edges) >= 1, f"{spec.id} missing rsi_feedback edge"


def test_live_brief_eight_dimensions_and_operational_node_metrics():
    app = FastAPI()
    app.include_router(architecture_topology_router)

    class _FakeDataHub:
        def __init__(self):
            self.tasks = {}

        def admission_catalog(self):
            return {
                "sources": [
                    {
                        "id": "wind_api",
                        "name": "Wind 终端",
                        "readiness": {"configured": True, "allowed": True, "callable": True},
                    },
                    {
                        "id": "akshare_cn",
                        "name": "AkShare 行情",
                        "readiness": {
                            "configured": True,
                            "allowed": True,
                            "callable": False,
                            "failure_code": "timeout",
                        },
                    },
                    {
                        "id": "cls_news",
                        "name": "财联社快讯",
                        "readiness": {
                            "configured": True,
                            "allowed": True,
                            "callable": False,
                            "failure_code": "rate_limited",
                        },
                    },
                ]
            }

    class _FakeReportCatalog:
        def __init__(self):
            self.data = {
                "workflows": {"wf_weekly": {"title": "周报", "enabled": True}},
                "runs": {
                    "r_blocked": {
                        "workflow_id": "wf_weekly",
                        "period_label": "2026W52",
                        "status": "blocked_data",
                        "blocked_reason": "缺少北向资金快照",
                        "updated_at": 1735600300,
                    },
                    "r_review": {
                        "workflow_id": "wf_weekly",
                        "period_label": "2026W51",
                        "status": "awaiting_review",
                        "updated_at": 1735600200,
                    },
                    "r_done": {
                        "workflow_id": "wf_weekly",
                        "period_label": "2026W50",
                        "status": "completed",
                        "updated_at": 1735600100,
                    },
                },
            }

    class _FakeReportWorkflows:
        def __init__(self):
            self.catalog = _FakeReportCatalog()

    class _FakeStore:
        def __init__(self):
            self.data = {
                "sessions": {
                    "s_run": {
                        "title": "算力产业链深研",
                        "status": "running",
                        "updated_at": 1735600400,
                    },
                    "s_done": {
                        "title": "宏观流动性复盘",
                        "status": "completed",
                        "updated_at": 1735600050,
                    },
                },
                "automation_events": [
                    {
                        "id": "auto-ok-001",
                        "source": "fed",
                        "kind": "announcement",
                        "created_at": 1735600100,
                        "blocked": None,
                        "subscriptions": {"notify": {"status": "succeeded"}},
                    },
                    {
                        "id": "auto-blk-002",
                        "source": "cls",
                        "kind": "research_update",
                        "created_at": 1735600250,
                        "blocked": "等待更正窗口结束",
                        "subscriptions": {"report": {"status": "failed"}},
                    },
                ],
                "approvals": [{"id": "ap1", "title": "放行研报自动外发", "status": "pending"}],
                "source_requests": [{"id": "sr1", "source": "ifind", "status": "pending"}],
            }

    class _FakeRsiService:
        def status(self):
            return {
                "active_rules_count": 3,
                "pending_proposals_count": 2,
                "friction_rate": 0.14,
            }

    class _FakeResearch:
        def __init__(self):
            self.datahub = _FakeDataHub()
            self.report_workflows = _FakeReportWorkflows()
            self.store = _FakeStore()
            self.approvals = {}
            self.questions = {}
            self.source_requests = {}
            self.connected = {"mux", "host"}
            self.default_model = {"provider": "deepseek-official", "model": "deepseek-flash"}

    app.state.research = _FakeResearch()
    app.state.datahub_rsi_service = _FakeRsiService()
    record_http_flow_event(
        app,
        method="POST",
        path="/api/research/data/tools/get_index_quote/execute",
        status_code=200,
        duration_ms=18.2,
    )

    payload = build_architecture_topology(app)
    brief = payload["live_brief"]
    expected_dims = (
        "doing",
        "tasks",
        "issues",
        "blockers",
        "outputs",
        "freshness",
        "evolution",
        "guardrails",
    )
    required_item_keys = {"id", "title", "detail", "node_id", "href", "severity", "status", "at"}
    assert set(brief["counts"].keys()) == set(expected_dims)
    for dim in expected_dims:
        assert isinstance(brief[dim], list)
        assert brief["counts"][dim] == len(brief[dim])
        assert brief["counts"][dim] >= 1, f"expected non-empty {dim} in rich runtime fixture"
        for item in brief[dim]:
            assert required_item_keys.issubset(item.keys())
            assert item["severity"] in {"info", "success", "warning", "danger"}
            if "quick_action" in item:
                assert item["quick_action"]["kind"] in {"probe_datahub", "open_route", "ask_fingpt"}
                assert item["quick_action"]["label"].strip()

    assert any(b.get("quick_action", {}).get("kind") == "open_route" for b in brief["blockers"])
    assert any(i.get("quick_action", {}).get("kind") == "probe_datahub" for i in brief["issues"])

    assert any("blocked_data" == b["status"] for b in brief["blockers"])
    assert any("awaiting_review" == b["status"] for b in brief["blockers"])
    assert any(b["node_id"] == "rsi_datahub" for b in brief["blockers"])
    assert any(i["node_id"] == "datahub" for i in brief["issues"])
    assert any(o["node_id"] == "reports" for o in brief["outputs"])
    assert any(o["node_id"] == "fingpt" for o in brief["outputs"])
    assert any(g["id"] == "guardrail-code-baseline" for g in brief["guardrails"])

    node_by_id = {n["id"]: n for n in payload["nodes"]}
    assert node_by_id["reports"]["status"] == "blocked"
    assert node_by_id["reports"]["metrics"][0]["label"] == "数据阻塞"
    assert node_by_id["datahub"]["metrics"][0]["label"] == "可用源"
    assert node_by_id["dq_governance"]["status"] == "warning"
    assert node_by_id["dq_governance"]["metrics"][0]["label"] in {"待审批源", "异常源"}
    assert node_by_id["automation_gate"]["metrics"][0]["label"] == "待审批"
    assert node_by_id["fingpt"]["metrics"][0]["label"] == "活跃会话"
    assert node_by_id["rsi_datahub"]["metrics"][0]["label"] == "待审提案"


def test_live_brief_doing_is_zero_when_only_idle_or_pending_items_exist():
    app = FastAPI()
    app.include_router(architecture_topology_router)

    class _IdleReportCatalog:
        def __init__(self):
            self.data = {
                "workflows": {"wf1": {"title": "周报", "enabled": True}},
                "runs": {
                    "r1": {
                        "workflow_id": "wf1",
                        "period_label": "2026W52",
                        "status": "awaiting_review",
                    },
                    "r2": {
                        "workflow_id": "wf1",
                        "period_label": "2026W51",
                        "status": "blocked_data",
                    },
                    "r3": {"workflow_id": "wf1", "period_label": "2026W50", "status": "queued"},
                },
            }

    class _IdleReportWorkflows:
        def __init__(self):
            self.catalog = _IdleReportCatalog()

    class _IdleStore:
        def __init__(self):
            self.data = {
                "sessions": {
                    "s1": {"title": "排队会话", "status": "pending"},
                    "s2": {"title": "完成会话", "status": "completed"},
                },
                "automation_events": [
                    {
                        "id": "ev1",
                        "source": "cls",
                        "kind": "announcement",
                        "subscriptions": {"s": {"status": "pending"}},
                    }
                ],
            }

    class _IdleResearch:
        def __init__(self):
            self.store = _IdleStore()
            self.report_workflows = _IdleReportWorkflows()

    app.state.research = _IdleResearch()
    # Passive poll should not enter LIVE_FLOW_BUS or inflate `doing`.
    record_http_flow_event(
        app, method="GET", path="/api/research/assets", status_code=200, duration_ms=10.0
    )

    payload = build_architecture_topology(app)
    brief = payload["live_brief"]
    assert brief["counts"]["doing"] == 0
    assert brief["doing"] == []
    assert brief["counts"]["blockers"] >= 2
    assert brief["counts"]["tasks"] >= 2


def test_live_brief_sanitizes_debug_strings_and_deduplicates_entities():
    app = FastAPI()
    app.include_router(architecture_topology_router)

    class _PendingTask:
        def done(self):
            return False

    class _NoisyDataHub:
        def __init__(self):
            self.tasks = {
                ("frameworks", "sys-frameworks-e2eb1234"): _PendingTask(),
                ("frameworks", "sys-frameworks-99aa5678"): _PendingTask(),
            }

        def admission_catalog(self):
            return {
                "sources": [
                    {
                        "id": "openbb",
                        "name": "OpenBB",
                        "readiness": {
                            "configured": True,
                            "allowed": True,
                            "callable": False,
                            "failure_code": "blocked_dependency",
                        },
                    },
                    {
                        "id": "cnstock",
                        "name": "上证报",
                        "readiness": {
                            "configured": True,
                            "allowed": True,
                            "callable": False,
                            "failure_code": "cnstock_archive_stale",
                        },
                    },
                ]
            }

    class _DupReportCatalog:
        def __init__(self):
            self.data = {
                "workflows": {"chinext-50-weekly": {"enabled": True}},
                "runs": {
                    "r1": {
                        "workflow_id": "chinext-50-weekly",
                        "period_label": "2026W52",
                        "status": "blocked_data",
                        "updated_at": 1735600500,
                    },
                    "r2": {
                        "workflow_id": "chinext-50-weekly",
                        "period_label": "2026W51",
                        "status": "blocked_data",
                        "updated_at": 1735600400,
                    },
                },
            }

    class _DupReportWorkflows:
        def __init__(self):
            self.catalog = _DupReportCatalog()

    class _FailedSessionStore:
        def __init__(self):
            self.data = {
                "sessions": {
                    "s_fail": {
                        "title": "半导体估值分析",
                        "status": "failed",
                        "updated_at": 1735600300,
                    },
                },
            }

    class _NoisyResearch:
        def __init__(self):
            self.datahub = _NoisyDataHub()
            self.report_workflows = _DupReportWorkflows()
            self.store = _FailedSessionStore()

    app.state.research = _NoisyResearch()
    # Emit two live HTTP executions for the same tool so `doing` must deduplicate into one `指数行情`.
    record_http_flow_event(
        app,
        method="POST",
        path="/api/research/data/tools/get_index_quote/execute",
        status_code=200,
        duration_ms=94.3,
    )
    record_http_flow_event(
        app,
        method="POST",
        path="/api/research/data/tools/get_index_quote/execute",
        status_code=200,
        duration_ms=52.1,
    )

    payload = build_architecture_topology(app)
    brief = payload["live_brief"]

    forbidden = (
        "POST /",
        "HTTP 200",
        "blocked_dependency",
        "cnstock_archive_stale",
        "状态 failed",
        "chinext-50-weekly",
        "('frameworks'",
        "sys-frameworks-",
    )
    for dim in (
        "doing",
        "tasks",
        "issues",
        "blockers",
        "outputs",
        "freshness",
        "evolution",
        "guardrails",
    ):
        for item in brief[dim]:
            blob = f"{item['title']} {item['detail']}"
            for bad in forbidden:
                assert bad not in blob, f"Leaked raw debug substring {bad!r} in {dim}: {blob!r}"

    # Duplicate `blocked_data` runs for `chinext-50-weekly` collapse into 1 deduplicated item with `×2`.
    report_blockers = [
        b for b in brief["blockers"] if b["node_id"] == "reports" and b["status"] == "blocked_data"
    ]
    assert len(report_blockers) == 1
    assert report_blockers[0]["title"] == "创业板50周报 ×2"
    assert "2 期必需数据缺失" in report_blockers[0]["detail"]

    # Duplicate live HTTP pulses for `get_index_quote` collapse into 1 executive Chinese `doing` row.
    quote_doing = [d for d in brief["doing"] if d["title"] == "指数行情"]
    assert len(quote_doing) == 1
    assert "DataHub → DQ 治理门" in quote_doing[0]["detail"]

    # Tuple-keyed active datahub_tasks must render as clean executive Chinese without raw tuple repr.
    dh_doing = [d for d in brief["doing"] if d["id"] == "doing-datahub-tasks"]
    assert len(dh_doing) == 1
    assert "宏观框架" in dh_doing[0]["detail"]
    assert "2 项后台同步任务执行中" in dh_doing[0]["detail"]

    # Translated Chinese reasons present in issues (collapsed into calm optional summary).
    issue_blob = " ".join(f"{i['title']} {i['detail']}" for i in brief["issues"])
    assert "缺依赖" in issue_blob
    assert "陈旧" in issue_blob
    assert "推理中断" in issue_blob


def test_v6_activity_ticks_stale_trivial_filter_and_living_internal_cutaway():
    app = FastAPI()
    app.include_router(architecture_topology_router)

    class _V6DataHub:
        def admission_catalog(self):
            return {
                "sources": [
                    {
                        "id": "wind_api",
                        "name": "Wind",
                        "readiness": {"configured": True, "allowed": True, "callable": True},
                    },
                    {
                        "id": "akshare_cn",
                        "name": "AkShare",
                        "readiness": {
                            "configured": True,
                            "allowed": True,
                            "callable": False,
                            "failure_code": "timeout",
                        },
                    },
                ]
            }

    class _V6ReportCatalog:
        def __init__(self):
            self.data = {
                "workflows": {"etf-weekly-strategy": {"enabled": True}},
                "runs": {
                    "r_blk": {
                        "workflow_id": "etf-weekly-strategy",
                        "period_label": "2026W52",
                        "status": "blocked_data",
                        "updated_at": 1735600400,
                    },
                    "r_rev": {
                        "workflow_id": "etf-weekly-strategy",
                        "period_label": "2026W51",
                        "status": "awaiting_review",
                        "updated_at": 1735600300,
                    },
                },
            }

    class _V6ReportWorkflows:
        def __init__(self):
            self.catalog = _V6ReportCatalog()

    class _V6Store:
        def __init__(self):
            self.data = {
                "sessions": {
                    "s_active": {
                        "title": "医药板块景气跟踪",
                        "status": "running",
                        "updated_at": 1735600500,
                    },
                    # Stale trivial short test session (>2h old) must be filtered out of top issues.
                    "s_trivial_old": {
                        "title": "你好",
                        "status": "failed",
                        "updated_at": 1700000000,
                    },
                },
                "automation_events": [
                    {
                        "id": "auto-v6-1",
                        "source": "cls",
                        "kind": "research_update",
                        "created_at": 1735600200,
                        "blocked": None,
                        "subscriptions": {"s": {"status": "succeeded"}},
                    }
                ],
            }

    class _V6RsiService:
        def status(self):
            return {
                "active_rules_count": 2,
                "pending_proposals_count": 1,
                "friction_rate": 0.12,
            }

    class _V6Research:
        def __init__(self):
            self.datahub = _V6DataHub()
            self.report_workflows = _V6ReportWorkflows()
            self.store = _V6Store()

    app.state.research = _V6Research()
    app.state.datahub_rsi_service = _V6RsiService()
    record_http_flow_event(
        app,
        method="POST",
        path="/api/research/data/tools/get_index_quote/execute",
        status_code=200,
        duration_ms=42.5,
    )
    record_http_flow_event(
        app,
        method="POST",
        path="/api/research/logic/adjudicate",
        status_code=200,
        duration_ms=61.0,
    )

    payload = build_architecture_topology(app)
    brief = payload["live_brief"]

    # Direction 7: stale trivial "你好" session failure is filtered from top issues.
    assert not any("你好" in item["title"] for item in brief["issues"])

    # Direction 8: real-only chronological `activity_ticks` (oldest -> newest).
    ticks = brief["activity_ticks"]
    assert isinstance(ticks, list)
    assert len(ticks) >= 3
    timestamps = [t["at"] for t in ticks]
    assert timestamps == sorted(timestamps), "activity_ticks must be chronological oldest -> newest"
    for tk in ticks:
        assert set(tk.keys()) == {"id", "at", "node_id", "label", "tone", "duration_ms", "hops"}
        assert tk["tone"] in {"success", "warning", "danger", "info"}
        assert tk["label"].strip()
        assert isinstance(tk["hops"], list) and len(tk["hops"]) >= 1

    # Direction 9: Living internal cutaway telemetry across reports, fingpt, dq_governance, rsi_datahub, logic_os.
    rep_int = build_module_internal_topology(app, "reports")
    rep_nodes = {n["id"]: n for n in rep_int["nodes"]}
    assert rep_nodes["rp_draft_quality"]["status"] == "blocked"
    assert rep_nodes["rp_draft_quality"]["metrics"][0]["label"] == "数据阻塞"

    fg_int = build_module_internal_topology(app, "fingpt")
    fg_nodes = {n["id"]: n for n in fg_int["nodes"]}
    assert fg_nodes["fg_orchestrator_core"]["status"] == "active"
    assert fg_nodes["fg_orchestrator_core"]["metrics"][0] == {
        "label": "活跃会话",
        "value": "1",
        "tone": "success",
    }

    dq_int = build_module_internal_topology(app, "dq_governance")
    dq_nodes = {n["id"]: n for n in dq_int["nodes"]}
    assert dq_nodes["dq_quality_engine"]["status"] == "ready"
    assert dq_nodes["dq_quality_engine"]["metrics"][0]["label"] == "在线"

    rsi_int = build_module_internal_topology(app, "rsi_datahub")
    rsi_nodes = {n["id"]: n for n in rsi_int["nodes"]}
    assert rsi_nodes["rd_service"]["status"] == "warning"
    assert rsi_nodes["rd_service"]["metrics"][0]["label"] == "待审提案"

    lo_int = build_module_internal_topology(app, "logic_os")
    lo_nodes = {n["id"]: n for n in lo_int["nodes"]}
    assert lo_nodes["lo_service_adj"]["status"] == "active"
    assert lo_nodes["lo_service_adj"]["metrics"][0]["label"] == "近期触发"


def test_v8_zero_truncation_compact_copy_for_narrow_ledger():
    app = FastAPI()
    app.include_router(architecture_topology_router)

    class _ManyFailingDataHub:
        def admission_catalog(self):
            sources = [
                {
                    "id": "openbb",
                    "name": "OpenBB",
                    "readiness": {
                        "configured": True,
                        "allowed": True,
                        "callable": False,
                        "failure_code": "blocked_dependency",
                    },
                },
                {
                    "id": "eastmoney",
                    "name": "东方财富公开市场行情",
                    "readiness": {
                        "configured": True,
                        "allowed": True,
                        "callable": False,
                        "failure_code": "error",
                    },
                },
                {
                    "id": "cnstock_rss",
                    "name": "中国证券网",
                    "readiness": {
                        "configured": True,
                        "allowed": True,
                        "callable": False,
                        "failure_code": "cnstock_archive_stale",
                    },
                },
                {
                    "id": "nyfed_macro",
                    "name": "纽约联储",
                    "readiness": {
                        "configured": True,
                        "allowed": True,
                        "callable": False,
                        "failure_code": "error",
                    },
                },
            ]
            for idx in range(5):
                sources.append(
                    {
                        "id": f"pub_extra_{idx}",
                        "name": f"公开源{idx}",
                        "readiness": {
                            "configured": True,
                            "allowed": True,
                            "callable": False,
                            "failure_code": "timeout",
                        },
                    }
                )
            for idx in range(2):
                sources.append(
                    {
                        "id": f"mcp_extra_{idx}",
                        "name": f"宏观源{idx}",
                        "readiness": {
                            "configured": True,
                            "allowed": True,
                            "callable": False,
                            "failure_code": "timeout",
                        },
                    }
                )
            return {"sources": sources}

    class _TickerSessionStore:
        def __init__(self):
            self.data = {
                "sessions": {
                    "s_ticker": {
                        "title": "兆易创新 (603986.SH) 深度分析",
                        "status": "failed",
                        "updated_at": 1735600500,
                    },
                    "s_dangling": {
                        "title": "中芯国际 (688981",
                        "status": "failed",
                        "updated_at": 1735600400,
                    },
                },
            }

    class _V8Research:
        def __init__(self):
            self.datahub = _ManyFailingDataHub()
            self.store = _TickerSessionStore()

    app.state.research = _V8Research()

    payload = build_architecture_topology(app)
    issues = payload["live_brief"]["issues"]

    opt_issue = next(i for i in issues if i["id"] == "issue-src-optional-degraded")
    assert opt_issue["severity"] == "info"
    assert opt_issue["status"] == "optional"
    assert "可选数据源待补齐 (11)" in opt_issue["title"]
    assert "OpenBB 缺依赖 · 东方财富异常等" == opt_issue["detail"]
    assert "东方财富公开市场行情" not in opt_issue["detail"]
    assert "中国证券网" not in opt_issue["detail"]

    sess_issues = [i for i in issues if i["node_id"] == "fingpt"]
    assert any(i["title"] == "FinGPT · 兆易创新" for i in sess_issues)
    assert any(i["title"] == "FinGPT · 中芯国际" for i in sess_issues)
    for si in sess_issues:
        assert len(si["title"]) <= 14
        assert "(" not in si["title"] and "（" not in si["title"]
        assert si["detail"] == "会话推理中断"
        assert "603986" not in si["title"]


def test_v10_hops_slow_edges_autonomy_git_history_and_sandboxed_code_peek():
    app = FastAPI()
    app.include_router(architecture_topology_router)

    # Emit one fast event and two slow (>=2000ms) events across real business endpoints
    record_http_flow_event(
        app,
        method="POST",
        path="/api/research/data/tools/get_index_quote/execute",
        status_code=200,
        duration_ms=2650.4,
    )
    record_http_flow_event(
        app,
        method="POST",
        path="/api/research/data/tools/get_index_quote/execute",
        status_code=200,
        duration_ms=2150.0,
    )
    record_http_flow_event(
        app,
        method="POST",
        path="/api/research/data/tools/get_financial_news/execute",
        status_code=200,
        duration_ms=120.0,
    )

    payload = build_architecture_topology(app)
    brief = payload["live_brief"]

    # 1. Multi-hop `hops` on activity_ticks
    ticks = brief["activity_ticks"]
    quote_tick = next(t for t in ticks if t["label"] == "指数行情")
    assert quote_tick["hops"] == ["datahub", "dq_governance", "market"]
    news_tick = next(t for t in ticks if t["label"] == "财经快讯")
    assert news_tick["hops"] == ["datahub", "dq_governance", "intel"]

    # 2. `slow_edges` aggregated for duration_ms >= 2000
    slow_edges = brief["slow_edges"]
    assert len(slow_edges) == 1
    assert slow_edges[0]["source"] == "datahub"
    assert slow_edges[0]["target"] == "dq_governance"
    assert slow_edges[0]["count"] == 2
    assert slow_edges[0]["max_ms"] == 2650.4
    assert slow_edges[0]["avg_ms"] == 2400.2

    # 3. `autonomy` summary
    autonomy = brief["autonomy"]
    assert set(autonomy.keys()) == {"pct", "auto", "hybrid", "manual_gate", "remaining_gates"}
    assert autonomy["manual_gate"] == len(autonomy["remaining_gates"])
    assert autonomy["manual_gate"] >= 1
    for gate in autonomy["remaining_gates"]:
        assert set(gate.keys()) == {
            "node_id",
            "title",
            "reason",
            "blocker_count",
            "proposal_count",
            "live_summary",
        }
        assert gate["reason"].strip()
        assert gate["live_summary"].strip()

    client = TestClient(app)

    # 4. Git commit history endpoint
    hist_resp = client.get("/api/research/operations/architecture-topology/history?limit=4")
    assert hist_resp.status_code == 200
    hist_body = hist_resp.json()
    assert isinstance(hist_body["commits"], list)
    assert len(hist_body["commits"]) >= 1
    first_commit = hist_body["commits"][0]
    assert {
        "sha",
        "short_sha",
        "committed_at",
        "subject",
        "touched_nodes",
        "files_changed",
        "insertions",
        "deletions",
        "change_type",
        "change_label",
        "title_zh",
        "summary_zh",
        "is_working_tree",
    }.issubset(first_commit.keys())
    assert isinstance(first_commit["touched_nodes"], list)

    # 5. Sandboxed code-peek: valid file succeeds with AST symbols + preview + recent_logs
    ok_resp = client.get(
        "/api/research/operations/architecture-topology/code-peek",
        params={"path": "app/research_web/architecture_topology.py", "node_id": "datahub"},
    )
    assert ok_resp.status_code == 200
    peek = ok_resp.json()
    assert peek["path"] == "app/research_web/architecture_topology.py"
    assert peek["total_lines"] > 200
    assert len(peek["symbols"]) >= 5
    assert any(s["name"] == "build_architecture_topology" for s in peek["symbols"])
    assert len(peek["preview"].splitlines()) <= 55
    assert len(peek["recent_logs"]) >= 1
    assert set(peek["recent_logs"][0].keys()) == {"at", "label", "detail", "tone"}

    # Strictly reject directory traversal, absolute paths, .env, and non-source extensions
    for bad_path in (
        "../../etc/passwd",
        "app/research_web/../../.env",
        ".env",
        "/etc/passwd",
        "app/research_web/../../README.md",
        "app/research_web/foo.sqlite3",
    ):
        bad_resp = client.get(
            "/api/research/operations/architecture-topology/code-peek",
            params={"path": bad_path},
        )
        assert bad_resp.status_code in {
            400,
            403,
        }, f"Expected 400/403 for {bad_path}, got {bad_resp.status_code}"


def test_v13_chinese_git_history_no_merges_and_ui_domain_mapping():
    app = FastAPI()
    app.include_router(architecture_topology_router)
    client = TestClient(app)

    resp = client.get("/api/research/operations/architecture-topology/history?limit=6")
    assert resp.status_code == 200
    commits = resp.json()["commits"]
    assert len(commits) >= 1

    for c in commits:
        assert c["files_changed"] > 0
        assert not c["subject"].lower().startswith("merge pull request")
        assert c["change_type"] in {"feat", "fix", "refactor", "perf", "docs", "chore", "wip"}
        assert c["change_label"] in {"新增", "修复", "重构", "优化", "文档", "维护", "当前改动"}
        assert any(
            "\u4e00" <= ch <= "\u9fff" for ch in c["title_zh"]
        ), f"Missing Chinese in title_zh: {c}"
        assert any(
            "\u4e00" <= ch <= "\u9fff" for ch in c["summary_zh"]
        ), f"Missing Chinese in summary_zh: {c}"

    # Verify smart ui_frontend/src/ fallback domain mappings
    assert (
        _match_repo_file_domain("app/research_web/ui_frontend/src/styles/p2-ia-nav-prefs.css")
        == "operations"
    )
    assert (
        _match_repo_file_domain("app/research_web/ui_frontend/src/PrimaryRail.tsx") == "operations"
    )
    assert (
        _match_repo_file_domain("app/research_web/ui_frontend/src/FinGPTProjectsView.tsx")
        == "fingpt"
    )
    assert (
        _match_repo_file_domain("app/research_web/ui_frontend/src/ReportDetailDrawer.tsx")
        == "reports"
    )
    assert (
        _match_repo_file_domain("app/research_web/ui_frontend/src/MarketBreadthCard.tsx")
        == "market"
    )
    assert _match_repo_file_domain("app/research_web/ui_frontend/src/AssetF9Panel.tsx") == "assets"
    assert (
        _match_repo_file_domain("app/research_web/ui_frontend/src/IntelNewsTicker.tsx") == "intel"
    )
    assert (
        _match_repo_file_domain("app/research_web/ui_frontend/src/LogicDossierView.tsx")
        == "logic_os"
    )
    assert (
        _match_repo_file_domain("app/research_web/ui_frontend/src/DataHubSourceProbe.tsx")
        == "datahub"
    )
    assert (
        _match_repo_file_domain("app/research_web/ui_frontend/src/RsiSensitivityGrid.tsx")
        == "rsi_research"
    )
    assert (
        _match_repo_file_domain("app/research_web/ui_frontend/src/StrategyPortfolioCard.tsx")
        == "strategy"
    )
    assert (
        _match_repo_file_domain("app/research_web/ui_frontend/src/DeliveryChannelModal.tsx")
        == "delivery"
    )
    assert (
        _match_repo_file_domain("app/research_web/ui_frontend/src/KnowledgeWikiGraph.tsx")
        == "knowledge"
    )
    assert (
        _match_repo_file_domain("app/research_web/ui_frontend/src/SkillPluginCatalog.tsx")
        == "capabilities"
    )
    assert (
        _match_repo_file_domain("app/research_web/ui_frontend/src/AutomationScheduleList.tsx")
        == "automation_gate"
    )

    # Verify deterministic Chinese commit translation
    ctype, clabel, title_zh, summary_zh = _summarize_commit_zh(
        "fix(ui): remove dock flyout double scrollbars and subpixel header clipping",
        ["operations"],
        3,
    )
    assert ctype == "fix"
    assert clabel == "修复"
    assert title_zh == "修复侧栏弹层与顶栏样式"
    assert summary_zh == "涉及 1 个模块 · 改 3 文件"

    ctype2, clabel2, title_zh2, _ = _summarize_commit_zh(
        "feat(logic): 新增主线共振评分卡片",
        ["logic_os"],
        2,
    )
    assert ctype2 == "feat"
    assert clabel2 == "新增"
    assert title_zh2 == "新增主线共振评分卡片"


def test_v27_alert_fatigue_split_sse_hops_changed_files_and_gate_live_counts():
    app = FastAPI()
    app.include_router(architecture_topology_router)

    # 1. Published live SSE events always carry canonical multi-hop `hops`
    ev = record_http_flow_event(
        app,
        method="POST",
        path="/api/research/data/tools/get_index_quote/execute",
        status_code=200,
        duration_ms=45.0,
    )
    assert ev is not None
    assert ev["hops"] == ["datahub", "dq_governance", "market"]

    # 2. Optional degraded sources alone keep DQ 治理门 `ready` and collapse into ONE `info` issue
    class _OptionalOnlyDataHub:
        def admission_catalog(self):
            return {
                "sources": [
                    {
                        "id": "wind_api",
                        "name": "Wind",
                        "readiness": {"configured": True, "allowed": True, "callable": True},
                    },
                    {
                        "id": "openbb",
                        "name": "OpenBB",
                        "readiness": {
                            "configured": True,
                            "allowed": True,
                            "callable": False,
                            "failure_code": "blocked_dependency",
                        },
                    },
                    {
                        "id": "cnstock",
                        "name": "中国证券网",
                        "readiness": {
                            "configured": True,
                            "allowed": True,
                            "callable": False,
                            "failure_code": "cnstock_archive_stale",
                        },
                    },
                ]
            }

    class _OptResearch:
        def __init__(self):
            self.datahub = _OptionalOnlyDataHub()

    app.state.research = _OptResearch()
    opt_payload = build_architecture_topology(app)
    opt_rt = opt_payload["summary"]["runtime"]
    assert opt_rt["data_sources_core_failing"] == 0
    assert opt_rt["data_sources_optional_degraded"] == 2

    opt_nodes = {n["id"]: n for n in opt_payload["nodes"]}
    assert opt_nodes["dq_governance"]["status"] == "ready"
    assert opt_nodes["dq_governance"]["metrics"][0] == {
        "label": "在线",
        "value": "1/3",
        "tone": "success",
    }
    assert opt_nodes["dq_governance"]["metrics"][1] == {
        "label": "可选待配",
        "value": "2",
        "tone": "neutral",
    }

    src_issues = [i for i in opt_payload["live_brief"]["issues"] if i["node_id"] == "datahub"]
    assert len(src_issues) == 1
    assert src_issues[0]["severity"] == "info"
    assert src_issues[0]["status"] == "optional"
    assert "可选数据源待补齐 (2)" in src_issues[0]["title"]

    # 3. Core configured commercial source failing triggers `核心异常 1` & `warning` on DQ 治理门
    class _CoreFailingDataHub:
        def admission_catalog(self):
            return {
                "sources": [
                    {
                        "id": "wind_api",
                        "name": "Wind",
                        "readiness": {
                            "configured": True,
                            "allowed": True,
                            "callable": False,
                            "failure_code": "auth_failed",
                        },
                    },
                    {
                        "id": "openbb",
                        "name": "OpenBB",
                        "readiness": {
                            "configured": True,
                            "allowed": True,
                            "callable": False,
                            "failure_code": "blocked_dependency",
                        },
                    },
                ]
            }

    class _CoreResearch:
        def __init__(self):
            self.datahub = _CoreFailingDataHub()

    app.state.research = _CoreResearch()
    core_payload = build_architecture_topology(app)
    core_rt = core_payload["summary"]["runtime"]
    assert core_rt["data_sources_core_failing"] == 1
    assert core_rt["data_sources_optional_degraded"] == 1
    core_nodes = {n["id"]: n for n in core_payload["nodes"]}
    assert core_nodes["dq_governance"]["status"] == "warning"
    assert core_nodes["dq_governance"]["metrics"][0] == {
        "label": "核心异常",
        "value": "1",
        "tone": "danger",
    }
    assert any(
        i["severity"] == "danger" and "Wind" in i["title"]
        for i in core_payload["live_brief"]["issues"]
    )

    dq_gate = next(
        g
        for g in core_payload["live_brief"]["autonomy"]["remaining_gates"]
        if g["node_id"] == "dq_governance"
    )
    assert "核心异常 1" in dq_gate["live_summary"]

    # 4. Git history entries include `changed_files` with path/basename/insertions/deletions/node_id
    client = TestClient(app)
    hist_resp = client.get("/api/research/operations/architecture-topology/history?limit=4")
    assert hist_resp.status_code == 200
    for c in hist_resp.json()["commits"]:
        assert isinstance(c.get("changed_files"), list)
        assert len(c["changed_files"]) >= 1
        assert len(c["changed_files"]) <= 8
        for fentry in c["changed_files"]:
            assert set(fentry.keys()) == {"path", "basename", "insertions", "deletions", "node_id"}
            assert fentry["basename"].strip()
