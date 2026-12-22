"""Tests for fixed report workflow external Harness control plane & Inbound MCP tools."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI

from app.research_web.mcp_facade.backend import DataHubBackend, ReadError
from app.research_web.mcp_facade.models import CONFIGURED_DATA_SCOPE, SCOPE
from app.research_web.mcp_facade.tools import CONFIGURED_TOOL_ARGUMENTS, TOOL_ARGUMENTS
from app.research_web.report_workflow_routes import router
from app.research_web.report_workflows.external_harness import compute_next_run
from app.research_web.report_workflows.manager import ReportWorkflowManager
from app.research_web.report_workflows.models import WorkflowError


class _FakeStore:
    def __init__(self, root):
        self.root = root


class _FakeService:
    def __init__(self, root):
        self.store = _FakeStore(root)
        self.report_workflows = ReportWorkflowManager(self)


def _make_record(*, configured: bool = True):
    scopes = (SCOPE, CONFIGURED_DATA_SCOPE) if configured else (SCOPE,)
    return SimpleNamespace(
        grant_id="grant-1",
        user_id="user-1",
        client_id="rwb-weknora",
        issuer="https://rwb.example",
        scopes=scopes,
    )


def test_mcp_report_workflow_tools_registered():
    expected = {
        "list_report_workflows",
        "get_report_workflow_brief",
        "claim_report_run",
        "update_report_run_status",
        "submit_report_run_artifact",
        "list_report_runs",
    }
    assert expected.issubset(CONFIGURED_TOOL_ARGUMENTS)
    assert expected.issubset(TOOL_ARGUMENTS)


def test_compute_next_run_daily_weekly_monthly():
    now = datetime(2026, 12, 10, 7, 0, tzinfo=UTC)  # 15:00 Asia/Shanghai (Thursday)
    daily = compute_next_run(
        {"kind": "daily", "enabled": True, "timezone": "Asia/Shanghai", "hour": 16, "minute": 30},
        now,
    )
    assert daily is not None
    assert datetime.fromisoformat(daily) == datetime(2026, 12, 10, 8, 30, tzinfo=UTC)

    monthly = compute_next_run(
        {
            "kind": "monthly",
            "enabled": True,
            "timezone": "Asia/Shanghai",
            "day_of_month": 31,
            "hour": 9,
            "minute": 0,
        },
        datetime(2026, 2, 10, 0, 0, tzinfo=UTC),
    )
    assert monthly is not None
    # February clamps day 31 to Feb 28
    assert datetime.fromisoformat(monthly).astimezone(UTC).month == 2
    assert datetime.fromisoformat(monthly).astimezone(UTC).day == 28


@pytest.mark.asyncio
async def test_external_harness_full_mcp_scheduled_lifecycle(tmp_path):
    service = _FakeService(tmp_path)
    mgr = service.report_workflows
    harness = mgr.harness

    detail = harness.quick_create_workflow(
        workflow_id="macro-weekly",
        name="宏观与大类资产周报",
        description="周度宏观与资产配置复盘",
        institute_group="macro",
        skill_ids=["macro-weekly-review"],
        datahub_tools=["get_macro_indicators", "get_index_kline"],
        instructions="所有数据标注截至时间与来源。",
        delivery_formats=["md", "html"],
        schedule={
            "kind": "weekly",
            "enabled": True,
            "timezone": "Asia/Shanghai",
            "weekday": 4,
            "hour": 16,
            "minute": 0,
            "dispatch_mode": "mcp_pull",
        },
        publish=True,
        manager=mgr,
    )
    assert detail["status"] == "enabled"
    assert detail["current_version"] == 1
    assert detail["schedule"]["enabled"] is True
    assert detail["schedule"]["dispatch_mode"] == "mcp_pull"

    # Before due time: due_only returns 0
    not_due = harness.list_workflows(due_only=True, now=datetime(2026, 12, 10, 0, 0, tzinfo=UTC))
    assert not_due["due_count"] == 0

    # Make schedule due
    past = datetime.now(UTC) - timedelta(minutes=5)
    mgr.runtime._set_schedule_due_for_test("macro-weekly", past)

    # Local scheduler tick must NOT execute local Claw for mcp_pull!
    called_local = False

    async def _fail_if_local(*args, **kwargs):
        nonlocal called_local
        called_local = True

    mgr.runtime.start_run = _fail_if_local  # type: ignore[method-assign]
    await mgr.runtime.tick()
    assert called_local is False

    # External Codex polls due workflows
    due = harness.list_workflows(due_only=True)
    assert due["due_count"] == 1
    assert due["items"][0]["workflow_id"] == "macro-weekly"
    assert due["items"][0]["due_reason"] == "schedule_due"

    # External Codex claims the due workflow run
    claimed = harness.claim_run("macro-weekly", agent_name="codex", period_label="2026-W50")
    run_id = claimed["run"]["id"]
    assert claimed["run"]["status"] == "running"
    assert claimed["run"]["agent_name"] == "codex"
    assert claimed["brief"]["schema_version"] == "rwb-report-dispatch-v1"
    assert "macro-weekly-review" in claimed["brief"]["recommended_skills"]

    # Schedule window advanced, so no duplicate due trigger
    after_claim = harness.list_workflows(due_only=True)
    assert after_claim["due_count"] == 0

    # Submit markdown artifact + chunked HTML artifact
    res_md = harness.ingest_artifact_encoded(
        run_id,
        filename="macro-2026-W50.md",
        content="# 宏观周报\n核心结论",
        encoding="utf-8",
    )
    assert res_md["run"]["delivery_status"] == "incomplete"

    harness.ingest_artifact_encoded(
        run_id,
        filename="macro-2026-W50.html",
        content="<html><body><h1>宏观周报</h1>",
        encoding="utf-8",
        append=False,
    )
    res_html = harness.ingest_artifact_encoded(
        run_id,
        filename="macro-2026-W50.html",
        content="<p>完整正文</p></body></html>",
        encoding="utf-8",
        append=True,
        mark_ready_for_review=True,
    )
    assert res_html["run"]["delivery_status"] == "complete"
    assert res_html["run"]["status"] == "awaiting_review"

    artifact_path, media_type = harness.artifact_file(run_id, "macro-2026-W50.html")
    assert (
        artifact_path.read_text(encoding="utf-8")
        == "<html><body><h1>宏观周报</h1><p>完整正文</p></body></html>"
    )
    assert "text/html" in media_type

    # Update status with evidence
    updated = harness.update_run_status(
        run_id,
        status="awaiting_review",
        summary="已完成本期 CPI 与大类资产复盘。",
        evidence=[
            {
                "source": "DataHub",
                "tool": "get_macro_indicators",
                "as_of": "2026-12-10",
                "note": "官方口径",
            }
        ],
    )
    assert updated["summary"].startswith("已完成")
    assert len(updated["evidence"]) == 1

    # Reject with revision notes & auto-redispatch
    rejected = harness.review_run(
        run_id,
        decision="reject",
        notes="请补充人民币汇率与美债10Y收益率表格。",
        redispatch=True,
    )
    assert rejected["run"]["status"] == "revision_requested"
    assert rejected["redispatched"] is not None
    rev_run_id = rejected["redispatched"]["run"]["id"]
    assert rev_run_id != run_id
    assert rejected["redispatched"]["run"]["status"] == "dispatched"

    # Revision run immediately appears as due for external MCP polling
    due_rev = harness.list_workflows(due_only=True)
    assert due_rev["due_count"] == 1
    assert due_rev["items"][0]["pending_runs"][0]["run_id"] == rev_run_id

    # Claim revision run, upload artifacts, approve finalization
    claimed_rev = harness.claim_run("macro-weekly", agent_name="codex")
    assert claimed_rev["run"]["id"] == rev_run_id
    assert "美债10Y" in claimed_rev["brief"]["revision_notes"]

    harness.ingest_artifact_encoded(
        rev_run_id, filename="v2.md", content="# 修订版", encoding="utf-8"
    )
    harness.ingest_artifact_encoded(
        rev_run_id,
        filename="v2.html",
        content="<h1>修订版</h1>",
        encoding="utf-8",
        mark_ready_for_review=True,
    )
    approved = harness.review_run(rev_run_id, decision="approve", notes="核验通过")
    assert approved["run"]["status"] == "completed"
    assert approved["run"]["finalization_status"] == "finalized"

    # Tampering with finalized artifact on disk invalidates finalization_status
    rev_file, _ = harness.artifact_file(rev_run_id, "v2.html")
    rev_file.write_text("<h1>tampered</h1>", encoding="utf-8")
    public_after_tamper = mgr.runtime.public_run(mgr.runtime._run(rev_run_id))
    assert public_after_tamper["finalization_status"] == "invalidated"


@pytest.mark.asyncio
async def test_mcp_backend_report_workflow_methods_scope_and_forwarding():
    backend = DataHubBackend(pool=SimpleNamespace(), client=SimpleNamespace())
    backend._backend = AsyncMock(return_value=SimpleNamespace(url="http://127.0.0.1:9999", key="k"))
    backend._request = AsyncMock(
        side_effect=[
            {
                "total": 1,
                "due_count": 1,
                "items": [{"workflow_id": "macro-weekly", "is_due": True}],
            },
            {"schema_version": "rwb-report-dispatch-v1", "workflow_id": "macro-weekly"},
            {
                "run": {"id": "a" * 32, "status": "running"},
                "brief": {"workflow_id": "macro-weekly"},
            },
            {"artifact": {"name": "r.md"}, "run": {"id": "a" * 32, "delivery_status": "complete"}},
            {"id": "a" * 32, "status": "awaiting_review"},
            {
                "items": [
                    {"id": "a" * 32, "version": 1, "status": "awaiting_review", "artifacts": []}
                ]
            },
        ]
    )

    rec = _make_record(configured=True)
    listed = await backend.list_report_workflows(rec, due_only=True)
    assert listed["due_count"] == 1

    brief = await backend.get_report_workflow_brief(rec, "macro-weekly")
    assert brief["workflow_id"] == "macro-weekly"

    claimed = await backend.claim_report_run(rec, "macro-weekly", agent_name="codex")
    assert claimed["run"]["id"] == "a" * 32

    submitted = await backend.submit_report_run_artifact(
        rec, "a" * 32, filename="r.md", content="# ok", mark_ready_for_review=True
    )
    assert submitted["artifact"]["name"] == "r.md"

    updated = await backend.update_report_run_status(
        rec,
        "a" * 32,
        status="awaiting_review",
        summary="done",
        step_updates=[{"step_id": "refresh_001", "status": "completed", "note": "Wind 刷新完成"}],
    )
    assert updated["status"] == "awaiting_review"
    patch_call = backend._request.call_args_list[4]
    assert patch_call.kwargs["body"]["step_updates"][0]["step_id"] == "refresh_001"

    runs = await backend.list_report_runs(rec, "macro-weekly", limit=5)
    assert runs["total"] == 1

    # Scope check: missing CONFIGURED_DATA_SCOPE must be rejected
    with pytest.raises(ReadError, match="access_denied"):
        await backend.list_report_workflows(_make_record(configured=False))


def test_workflow_steps_blueprint_and_per_step_progress_tracking(tmp_path):
    mgr = _FakeService(tmp_path).report_workflows
    harness = mgr.harness

    detail = harness.quick_create_workflow(
        workflow_id="etf-pipeline-test",
        name="ETF 多步骤周报",
        description="含 Wind 底稿、全网检索与原生图表的测试周报",
        datahub_tools=["get_index_kline", "get_fund_etf_flows"],
        delivery_formats=["docx", "html"],
        steps=[
            {
                "id": "wind_refresh",
                "title": "刷新 Excel Wind 底稿",
                "stage": "workbook_refresh",
                "channels": ["Wind Excel"],
                "instruction": "刷新周报数据.xlsx 与周报图表.xlsx 并核验日期单元格。",
            },
            {
                "id": "web_kb_write",
                "title": "全网检索与知识库召回撰写",
                "stage": "research_write",
                "channels": ["Web Search", "知识库检索", "DataHub MCP"],
                "instruction": "汇总宏观与行业催化，完成正文段落。",
            },
            {
                "id": "assemble_deliver",
                "title": "组装图表表格并回传",
                "stage": "assemble",
                "channels": ["原生图表更新", "RWB MCP 回传"],
                "instruction": "更新图表与表格，回传 DOCX/HTML。",
            },
        ],
        publish=True,
        manager=mgr,
    )

    assert detail["step_count"] == 3
    assert [s["id"] for s in detail["workflow_steps"]] == [
        "wind_refresh",
        "web_kb_write",
        "assemble_deliver",
    ]
    assert detail["workflow_steps"][0]["channels"] == ["Wind Excel"]

    dispatched = harness.create_dispatched_run("etf-pipeline-test", period_label="2026-W50")
    run_id = dispatched["run"]["id"]
    assert len(dispatched["run"]["step_states"]) == 3
    assert all(s["status"] == "pending" for s in dispatched["run"]["step_states"])
    assert len(dispatched["brief"]["workflow_steps"]) == 3
    assert "## 标准执行步骤（Workflow Steps）" in dispatched["brief"]["clipboard_prompt"]
    assert "刷新 Excel Wind 底稿" in dispatched["brief"]["clipboard_prompt"]

    updated = harness.update_run_status(
        run_id,
        status="running",
        agent_name="codex",
        step_updates=[
            {"step_id": "wind_refresh", "status": "completed", "note": "已刷新 28 个单元格"},
            {"step_id": "web_kb_write", "status": "running", "note": "正在检索 18 个行业段落"},
        ],
    )
    by_id = {s["id"]: s for s in updated["step_states"]}
    assert by_id["wind_refresh"]["status"] == "completed"
    assert by_id["wind_refresh"]["note"] == "已刷新 28 个单元格"
    assert by_id["web_kb_write"]["status"] == "running"
    assert by_id["assemble_deliver"]["status"] == "pending"

    with pytest.raises(WorkflowError) as exc_info:
        harness.update_run_status(
            run_id,
            step_updates=[{"step_id": "wind_refresh", "status": "bogus_state"}],
        )
    assert exc_info.value.code == "invalid_step_status"


def test_legacy_workflow_yaml_and_report_config_blueprint_enrichment(tmp_path):
    import yaml

    mgr = _FakeService(tmp_path).report_workflows

    mgr.create_draft(
        {
            "schema_version": 1,
            "workflow_id": "legacy-rich-weekly",
            "name": "华安风格周报",
            "version": 1,
            "execution_mode": "external_harness",
            "blocks": [
                {
                    "id": "b1",
                    "title": "A股市场回顾",
                    "kind": "narrative",
                    "required": True,
                    "source_refs": [],
                },
                {
                    "id": "b2",
                    "title": "黄金价格走势",
                    "kind": "chart",
                    "required": True,
                    "source_refs": [],
                },
                {
                    "id": "b3",
                    "title": "下周全球投资日历",
                    "kind": "table",
                    "required": True,
                    "source_refs": [],
                },
            ],
            "delivery": {"formats": ["docx", "html", "xlsx"]},
        }
    )
    report_cfg = {
        "defaults": {
            "retrieval": {"mode": "hybrid", "top_k": 10},
            "rerank": {"enabled": True, "provider": "bge-reranker"},
            "validators": {"forbidden_terms": ["保本", "目标价"]},
            "generation_constraints": ["严禁虚构事实"],
        },
        "charts": {
            "gold": {
                "title": "黄金价格走势",
                "workbook": "周报图表.xlsx",
                "type": "dual_axis_line",
                "native_chart_part": "word/charts/chart2.xml",
                "source_data": {
                    "sheet": "伦敦金_Au9999",
                    "series": [{"name": "伦敦金"}, {"name": "黄金Au9999"}],
                },
            }
        },
        "tables": {
            "calendar": {
                "title": "下周全球投资日历",
                "workbook": "全球经济日历.xlsx",
                "sheet": "经济数据",
                "columns": ["日期", "国家/地区", "指标名称"],
                "filter": {"column": "重要性", "equals": "重要"},
            }
        },
        "placeholders": {
            "A股市场回顾": {
                "title": "A股市场回顾",
                "type": "paragraph",
                "mode": "data_template_plus_evidence_ai",
                "target_words": 220,
                "data_source": {"workbook": "周报数据.xlsx"},
            }
        },
    }
    mgr.upload_resource(
        "legacy-rich-weekly",
        "assets/config/report_config.yaml",
        yaml.safe_dump(report_cfg, allow_unicode=True).encode("utf-8"),
    )
    mgr.update_draft(
        "legacy-rich-weekly",
        workflow={
            "steps": [
                {
                    "id": "refresh_001",
                    "type": "workbook_refresh",
                    "workbook": "workbooks/周报图表.xlsx",
                },
                {"id": "extract", "type": "data_snapshot"},
                {"id": "research", "type": "claw_research"},
                {"id": "assemble", "type": "file_assembly"},
                {"id": "validate", "type": "delivery_check"},
            ]
        },
    )
    ver = mgr.create_version("legacy-rich-weekly")
    mgr.publish("legacy-rich-weekly", int(ver["version"]))

    detail = mgr.detail("legacy-rich-weekly")
    steps = detail["workflow_steps"]
    assert len(steps) == 5
    assert "周报图表.xlsx" in steps[0]["title"]
    assert "知识库检索" in steps[2]["channels"]
    assert "Web Search" in steps[2]["channels"]
    assert "原生图表更新" in steps[3]["channels"]
    assert "动态表格回填" in steps[3]["channels"]

    bp = detail["content_blueprint"]
    assert len(bp["charts"]) == 1
    assert bp["charts"][0]["chart_type"] == "双轴折线图"
    assert bp["tables"][0]["filter_summary"] == "重要性 = 重要"
    assert bp["narratives"][0]["mode"] == "Excel 底稿 + 检索写作"
    assert bp["retrieval"]["rerank_enabled"] is True
    assert bp["forbidden_terms"] == ["保本", "目标价"]


def test_rename_reorder_and_delete_report_workflows(tmp_path):
    mgr = _FakeService(tmp_path).report_workflows
    harness = mgr.harness

    harness.quick_create_workflow(
        workflow_id="alpha-report",
        name="Alpha 报告",
        delivery_formats=["html", "md"],
        publish=True,
        manager=mgr,
    )
    harness.quick_create_workflow(
        workflow_id="beta-report",
        name="Beta 报告",
        delivery_formats=["html", "md"],
        publish=False,
        manager=mgr,
    )
    harness.quick_create_workflow(
        workflow_id="gamma-report",
        name="Gamma 报告",
        delivery_formats=["html", "md"],
        publish=True,
        manager=mgr,
    )

    # Rename published workflow without bumping version
    renamed = mgr.rename("alpha-report", "宏观周度跟踪")
    assert renamed["name"] == "宏观周度跟踪"
    assert renamed["current_version"] == 1
    brief = harness.build_brief("alpha-report")
    assert brief["name"] == "宏观周度跟踪"

    # Reorder persists across list() calls
    reordered = mgr.reorder(["gamma-report", "alpha-report", "beta-report"])
    assert [item["id"] for item in reordered] == ["gamma-report", "alpha-report", "beta-report"]
    assert [item["sort_order"] for item in reordered] == [0, 1, 2]
    assert [item["id"] for item in mgr.list()] == ["gamma-report", "alpha-report", "beta-report"]

    # Active running workflow cannot be deleted
    dispatched = harness.create_dispatched_run("gamma-report", period_label="2026-W50")
    harness.update_run_status(dispatched["run"]["id"], status="running")
    with pytest.raises(WorkflowError) as exc_info:
        mgr.delete("gamma-report")
    assert exc_info.value.code == "workflow_busy"

    # Non-active workflow (including with completed/dispatched runs) deletes cleanly
    harness.update_run_status(dispatched["run"]["id"], status="awaiting_review")
    deleted = mgr.delete("gamma-report")
    assert deleted["deleted"] == "gamma-report"
    assert [item["id"] for item in deleted["items"]] == ["alpha-report", "beta-report"]
    assert not (mgr.catalog.root / "gamma-report").exists()
    assert dispatched["run"]["id"] not in mgr.catalog.data["runs"]


def _research_service(root):
    service = _FakeService(root)
    manager = service.report_workflows
    manager.harness.quick_create_workflow(
        workflow_id="test-report", name="合成研究任务", delivery_formats=["md"], manager=manager
    )
    return service


def test_concurrent_claim_creates_one_owned_run(tmp_path):
    harness = _research_service(tmp_path).report_workflows.harness

    def claim(grant):
        try:
            return harness.claim_run("test-report", grant_id=grant)["run"]["id"]
        except WorkflowError as exc:
            assert exc.code == "report_grant_denied"
            return None

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(claim, ("a", "b")))
    assert outcomes.count(None) == 1
    assert len(harness.catalog.data["runs"]) == 1


@pytest.mark.asyncio
async def test_report_claim_and_receipts_through_in_process_gateway(tmp_path):
    service = _research_service(tmp_path)
    harness = service.report_workflows.harness
    pending = (await harness.dispatch_with_webhook("test-report"))["run"]
    assert pending["webhook_delivery"] is None
    run_id = pending["id"]
    assert pending["status"] == "dispatched" and not pending["claimed_at"]
    app = FastAPI()
    app.state.research = service
    app.include_router(router)
    owner, other = _make_record(), _make_record()
    owner.grant_id = "11111111-1111-4111-8111-111111111111"
    other.grant_id = "22222222-2222-4222-8222-222222222222"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client:
        backend = DataHubBackend(pool=SimpleNamespace(), client=client)
        backend._backend = AsyncMock(
            return_value=SimpleNamespace(url="http://127.0.0.1:9999", key=None)
        )
        with pytest.raises(WorkflowError, match="领取"):
            await backend.update_report_run_status(other, run_id, status="running")
        claimed = await backend.claim_report_run(owner, "test-report", run_id=run_id)
        assert owner.grant_id not in str(claimed)
        assert claimed["brief"]["callback_contract"]["http_artifact_upload"] is None
        assert claimed["run"]["status"] == "running"
        retry = await backend.claim_report_run(owner, "test-report", run_id=run_id)
        assert retry["run"] == claimed["run"]
        for target in (None, run_id):
            with pytest.raises(WorkflowError, match="领取"):
                await backend.claim_report_run(other, "test-report", run_id=target)
        with pytest.raises(WorkflowError, match="领取"):
            await backend.update_report_run_status(other, run_id, status="failed")
        with pytest.raises(WorkflowError, match="领取"):
            harness.ingest_artifact(run_id, filename="r.md", content_bytes=b"manual")
        await backend.submit_report_run_artifact(owner, run_id, filename="r.md", content="A")
        options = {
            "filename": "r.md",
            "append": True,
            "mark_ready_for_review": True,
            "submission_id": "part-2",
        }
        first = await backend.submit_report_run_artifact(owner, run_id, content="B", **options)
        with pytest.raises(WorkflowError, match="领取"):
            await backend.submit_report_run_artifact(other, run_id, content="B", **options)
        replay = await backend.submit_report_run_artifact(owner, run_id, content="B", **options)
        assert replay["receipt"] == {
            "status": "received",
            "submission_id": "part-2",
            "replayed": True,
        }
        assert replay["artifact"] == first["artifact"]
        assert replay["run"] == first["run"]
        assert replay["run"]["status"] == "awaiting_review"
        assert replay["run"]["finalization_status"] != "finalized"
        assert "submission_receipts" not in replay["run"]
        with pytest.raises(WorkflowError, match="提交标识"):
            await backend.submit_report_run_artifact(owner, run_id, content="C", **options)
        assert harness.artifact_file(run_id, "r.md")[0].read_bytes() == b"AB"
        approved = harness.review_run(run_id, decision="approve")["run"]
        recovered = await backend.submit_report_run_artifact(owner, run_id, content="B", **options)
        assert recovered["receipt"]["replayed"]
        assert recovered["run"] == approved
        with pytest.raises(WorkflowError):
            await backend.submit_report_run_artifact(owner, run_id, filename="r.md", content="C")
        assert harness.artifact_file(run_id, "r.md")[0].read_bytes() == b"AB"


@pytest.mark.parametrize("after_write", [True, False])
def test_recover_interrupted_chunk(tmp_path, monkeypatch, after_write):
    from app.research_web.report_workflows import external_harness

    harness = _research_service(tmp_path).report_workflows.harness
    key = harness.claim_run("test-report", grant_id="a")["run"]["id"]
    harness.ingest_artifact(key, grant_id="a", filename="r.md", content_bytes=b"A")
    args = {
        "grant_id": "a",
        "filename": "r.md",
        "append": True,
        "submission_id": "second",
        "content_bytes": b"B",
    }
    save = harness.catalog._save

    def interrupted(*unused):
        if after_write and harness.catalog.data["runs"][key].get("pending_submission"):
            return save()
        raise OSError("interrupted")

    with monkeypatch.context() as patch:
        if after_write:
            patch.setattr(harness.catalog, "_save", interrupted)
        else:
            patch.setattr(external_harness, "_atomic_write", interrupted)
        with pytest.raises(OSError, match="interrupted"):
            harness.ingest_artifact(key, **args)
    reopened = _FakeService(tmp_path).report_workflows.harness
    with pytest.raises(WorkflowError, match="未完成"):
        reopened.review_run(key, decision="approve")
    with pytest.raises(WorkflowError, match="未完成"):
        reopened.ingest_artifact(key, **{**args, "content_bytes": b"C"})
    result = reopened.ingest_artifact(key, **args)
    assert "pending_submission" not in result["run"]
    assert reopened.ingest_artifact(key, **args)["receipt"]["replayed"]
    assert reopened.artifact_file(key, "r.md")[0].read_bytes() == b"AB"


def test_pending_manual_submission_keeps_owner(tmp_path, monkeypatch):
    from app.research_web.report_workflows import external_harness

    harness = _research_service(tmp_path).report_workflows.harness
    key = harness.create_dispatched_run("test-report", period_label="2026-W50")["run"]["id"]
    args = {"filename": "r.md", "submission_id": "manual", "content_bytes": b"A"}

    def interrupted(*unused):
        raise OSError("interrupted")

    with monkeypatch.context() as patch:
        patch.setattr(external_harness, "_atomic_write", interrupted)
        with pytest.raises(OSError, match="interrupted"):
            harness.ingest_artifact(key, **args)
    reopened = _FakeService(tmp_path).report_workflows.harness
    with pytest.raises(WorkflowError, match="领取"):
        reopened.claim_run("test-report", run_id=key, grant_id="other")
    reopened.ingest_artifact(key, **args)
    assert reopened.artifact_file(key, "r.md")[0].read_bytes() == b"A"
