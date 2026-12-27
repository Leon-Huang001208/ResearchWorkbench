"""Tests for fixed report workflow external Harness control plane & Inbound MCP tools."""

from __future__ import annotations

import asyncio
import os
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web.main import create_app
from app.research_web.mcp_facade.backend import DataHubBackend, ReadError
from app.research_web.mcp_facade.models import CONFIGURED_DATA_SCOPE, SCOPE
from app.research_web.mcp_facade.tools import CONFIGURED_TOOL_ARGUMENTS, TOOL_ARGUMENTS
from app.research_web.report_workflow_routes import router
from app.research_web.report_workflows import draft_handoff
from app.research_web.report_workflows.external_harness import compute_next_run
from app.research_web.report_workflows.manager import ReportWorkflowManager
from app.research_web.report_workflows.models import WorkflowError
from app.research_web.service import ResearchService
from app.research_web.store import Store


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


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "change",
    [
        "first",
        "replay",
        "missing",
        "submission",
        "status",
        "flag",
        "extra",
        "run",
        "artifact",
        "no_scope",
    ],
)
async def test_identified_report_receipt(change):
    record = _make_record(configured=change != "no_scope")
    backend = DataHubBackend(pool=SimpleNamespace(), client=SimpleNamespace())
    backend._backend = AsyncMock(return_value=SimpleNamespace())
    receipt = {"status": "received", "submission_id": "part-2", "replayed": change == "replay"}
    result = {"run": {"id": "run-1"}, "artifact": {"name": "r.md"}, "receipt": receipt}
    if change == "missing":
        del result["receipt"]
    elif change == "submission":
        receipt["submission_id"] = "part-1"
    elif change == "status":
        receipt["status"] = "approved"
    elif change == "flag":
        receipt["replayed"] = 1
    elif change == "extra":
        receipt["detail"] = "unexpected"
    elif change == "run":
        result["run"] = {"id": "run-2"}
    elif change == "artifact":
        result["artifact"] = {"name": "other.md"}
    backend._request = AsyncMock(return_value=result)
    call = backend.submit_report_run_artifact(
        record, "run-1", filename="reports/r.md", content="B", append=True, submission_id="part-2"
    )
    if change == "no_scope":
        with pytest.raises(ReadError, match="^access_denied$"):
            await call
        backend._backend.assert_not_awaited()
        backend._request.assert_not_awaited()
        return
    if change in ("first", "replay"):
        assert await call == result
    else:
        with pytest.raises(ReadError, match="^report_receipt_invalid$"):
            await call
    backend._request.assert_awaited_once()
    assert backend._request.await_args.kwargs["report_grant"] == record.grant_id
    assert backend._request.await_args.kwargs["body"]["submission_id"] == "part-2"


# Tests for R29 Q6=C: Report-side idempotent draft intake, retry lookup, and authorization.
class _NativeStub:
    async def rpc(self, method, _payload):
        if method == "host.describe":
            return {"version": "fixture", "provider": "fixture", "cwd": None}
        if method == "credentials.describe":
            return {"credentials": {}}
        return {"items": [], "entries": [], "skills": [], "accepted": True}

    async def history(self, _sid):
        return []

    async def close(self):
        return None

    async def frames(self, _channel):
        yield {"type": "connected", "channel": _channel}
        await asyncio.Event().wait()


@pytest.fixture
def _isolated_keyring(monkeypatch):
    import keyring

    values: dict[tuple[str, str], str] = {}
    monkeypatch.setitem(sys.modules, "xlwings", None)
    monkeypatch.delenv("RESEARCH_CREDENTIAL_HOME", raising=False)
    monkeypatch.delenv("RWB_TENANT_USER", raising=False)
    monkeypatch.delenv("RWB_TENANT_PRIMARY", raising=False)
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    monkeypatch.setattr(keyring, "get_password", lambda s, a: values.get((s, a)))
    monkeypatch.setattr(keyring, "set_password", lambda s, a, v: values.__setitem__((s, a), v))
    monkeypatch.setattr(keyring, "delete_password", lambda s, a: values.pop((s, a), None))


def _make_app(state_dir: Path, *, principal_box: dict | None = None, source_checker=None):
    service = ResearchService(_NativeStub(), Store(state_dir))
    app = create_app(service)
    if principal_box is not None:
        app.state.report_principal_resolver = lambda _req: draft_handoff.PrincipalContext(
            principal_id=principal_box["id"],
            principal_groups=tuple(principal_box.get("groups") or ()),
            is_admin=principal_box.get("is_admin") is True,
            is_primary=principal_box.get("is_primary") is True,
            auth_source="app_resolver",
        )
    elif not os.getenv("RWB_TENANT_USER"):
        app.state.report_principal_resolver = lambda _req: draft_handoff.PrincipalContext(
            principal_id="owner_default", is_admin=True, is_primary=True, auth_source="app_resolver"
        )
    app.state.report_source_access_checker = source_checker or (
        lambda **kw: kw["source_kind"] == "strategy_run"
        and kw["source_run_id"]
        in {"strat_run_2026w50", "other_run_999", "nonexistent_strategy_run"}
    )
    return app, service


def _sample_payload(**overrides) -> dict:
    base = {
        "source_kind": "strategy_run",
        "source_run_id": "strat_run_2026w50",
        "source_version": "v3",
        "source_snapshot_ref": "snap_sha_abc123",
        "source_title": "宽基 ETF 轮动策略实验",
        "request_id": "req-handoff-001",
        "title": "宽基 ETF 策略配置周报草稿",
        "period": "2026-W50",
        "summary": "本周宽基动量占优，建议保持沪深300与中证500均衡配置。",
        "universe_version": "pool_core_v4",
        "claim_versions": ["claim_001@v2", "claim_002@v1"],
        "data_as_of": "2026-12-18",
        "sections": [
            {
                "id": "sec_perf",
                "heading": "一、策略回测核心指标",
                "markdown": "样本外年化收益 14.2%，最大回撤 -6.8%，夏普比率 1.52。",
                "citations": [
                    {
                        "source_kind": "strategy_run",
                        "source_id": "strat_run_2026w50",
                        "source_version": "v3",
                        "metric_key": "oos_annual_return",
                        "captured_value": "14.2%",
                        "captured_unit": "%",
                    }
                ],
            },
            {
                "id": "sec_alloc",
                "heading": "二、下周仓位与风险提示",
                "markdown": "权益预算维持 65%，重点关注成交额与北向资金变化。",
            },
        ],
    }
    base.update(overrides)
    return base


@pytest.mark.usefixtures("_isolated_keyring")
def test_preview_does_not_persist_or_enter_formal_report_list(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path / "state")
    with TestClient(app) as client:
        res = client.post("/api/research/report-runs/handoffs/preview", json=_sample_payload())
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["persisted"] is False
        assert data["in_formal_report_list"] is False
        assert data["approved"] is False
        assert data["sent"] is False
        assert data["auto_delivery_triggered"] is False
        assert data["preview_id"].startswith("prev_")
        assert data["provenance"]["source_run_id"] == "strat_run_2026w50"
        assert len(data["sections"]) == 2

        # Formal report list and workflows must remain completely untouched
        assert client.get("/api/research/report-runs/editor/periods").json()["items"] == []
        assert client.get("/api/research/report-workflows").json()["items"] == []


@pytest.mark.usefixtures("_isolated_keyring")
def test_formal_draft_intake_persists_real_docx_and_never_approves_or_sends(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path / "state")
    with TestClient(app) as client:
        # Missing explicit user action header is rejected fail-closed
        denied = client.post("/api/research/report-runs/handoffs/drafts", json=_sample_payload())
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "explicit_user_action_required"

        # Explicit user action persists real draft
        res = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(),
            headers={"X-Research-User-Action": "?1"},
        )
        assert res.status_code == 201, res.text
        body = res.json()
        assert body["created"] is True
        assert body["idempotent_replay"] is False
        assert body["persisted"] is True
        assert body["in_formal_report_list"] is True
        assert body["status"] == "editing"
        assert body["finalization_status"] == "pending"
        assert body["delivery_status"] == "pending"
        assert body["approved"] is False
        assert body["sent"] is False
        assert body["auto_delivery_triggered"] is False
        assert body["citations_count"] == 1
        draft_id = body["draft_id"]
        assert body["editor_url"] == f"#/reports?run={draft_id}&workflow={body['workflow_id']}"

        # Formal report list contains the created draft
        periods = client.get("/api/research/report-runs/editor/periods").json()["items"]
        assert [p["id"] for p in periods] == [draft_id]

        # Real .docx artifact is editable in Document Studio
        doc_res = client.get(f"/api/research/report-runs/{draft_id}/editor/report.docx")
        assert doc_res.status_code == 200, doc_res.text
        texts = [item["value"] for item in doc_res.json()["items"] if item["kind"] == "text"]
        assert any("样本外年化收益 14.2%" in t for t in texts)

        # Bidirectional traceability from report back to source
        trace_res = client.get(f"/api/research/report-runs/{draft_id}/handoff")
        assert trace_res.status_code == 200, trace_res.text
        trace = trace_res.json()
        assert trace["approved"] is False
        assert trace["sent"] is False
        assert trace["source_handoff"]["source_run_id"] == "strat_run_2026w50"
        assert trace["source_handoff"]["source_route"] == "#/strategy?run=strat_run_2026w50"
        assert trace["source_handoff"]["universe_version"] == "pool_core_v4"
        assert trace["source_handoff"]["claim_versions"] == ["claim_001@v2", "claim_002@v1"]


@pytest.mark.usefixtures("_isolated_keyring")
def test_idempotent_retry_survives_user_edit_and_service_restart(tmp_path: Path) -> None:
    state_dir = tmp_path / "state"
    payload = _sample_payload(request_id="req-lost-response-42")
    headers = {"X-Research-User-Action": "?1"}

    app1, _ = _make_app(state_dir)
    with TestClient(app1) as client1:
        first = client1.post(
            "/api/research/report-runs/handoffs/drafts", json=payload, headers=headers
        )
        assert first.status_code == 201, first.text
        draft_id = first.json()["draft_id"]

        # Simulate researcher manually editing the saved draft afterwards
        doc_resp = client1.get(f"/api/research/report-runs/{draft_id}/editor/report.docx").json()
        target_item = next(
            it for it in doc_resp["items"] if it["kind"] == "text" and "14.2%" in it["value"]
        )
        patch_res = client1.patch(
            f"/api/research/report-runs/{draft_id}/editor/report.docx",
            json={
                "revision": doc_resp["revision"],
                "edits": [{"id": target_item["id"], "value": "研究员补充手写批注与最新观点。"}],
            },
        )
        assert patch_res.status_code == 200, patch_res.text

    # Restart completely fresh app instance against same persisted state directory
    app2, _ = _make_app(state_dir)
    with TestClient(app2) as client2:
        # Retrying original lost-response request MUST still match original fingerprint & return SAME draft
        retry = client2.post(
            "/api/research/report-runs/handoffs/drafts", json=payload, headers=headers
        )
        assert retry.status_code == 200, retry.text
        retry_body = retry.json()
        assert retry_body["draft_id"] == draft_id
        assert retry_body["created"] is False
        assert retry_body["idempotent_replay"] is True

        # Still only 1 formal run exists
        periods = client2.get("/api/research/report-runs/editor/periods").json()["items"]
        assert len(periods) == 1

        # Retry lookup by request_id AND by source_run_id recovers the exact draft
        by_req = client2.get(
            "/api/research/report-runs/handoffs/drafts",
            params={"request_id": "req-lost-response-42"},
        ).json()
        assert by_req["found"] is True
        assert [it["draft_id"] for it in by_req["items"]] == [draft_id]

        by_src = client2.get(
            "/api/research/report-runs/handoffs/drafts",
            params={"source_kind": "strategy_run", "source_run_id": "strat_run_2026w50"},
        ).json()
        assert by_src["found"] is True
        assert [it["draft_id"] for it in by_src["items"]] == [draft_id]


@pytest.mark.usefixtures("_isolated_keyring")
def test_concurrent_retries_with_same_request_id_create_single_draft(tmp_path: Path) -> None:
    app, service = _make_app(tmp_path / "state")
    with TestClient(app):
        principal = draft_handoff.PrincipalContext(
            principal_id="alice", is_admin=True, is_primary=True
        )
        req_payload = draft_handoff.DraftHandoffPayload.model_validate(
            _sample_payload(request_id="req-concurrent-burst")
        )

        def _invoke(_idx: int):
            return draft_handoff.intake_handoff_draft(
                service.report_workflows, req_payload, principal=principal
            )

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(_invoke, range(6)))

        draft_ids = {res[0]["draft_id"] for res in results}
        assert len(draft_ids) == 1
        created_count = sum(1 for body, code in results if body["created"] and code == 201)
        replay_count = sum(1 for body, code in results if body["idempotent_replay"] and code == 200)
        assert created_count == 1
        assert replay_count == 5
        assert len(service.report_workflows.catalog.data["runs"]) == 1


@pytest.mark.usefixtures("_isolated_keyring")
def test_conflicting_payload_same_request_id_rejected_409(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path / "state")
    headers = {"X-Research-User-Action": "?1"}
    with TestClient(app) as client:
        first = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-conflict-01"),
            headers=headers,
        )
        assert first.status_code == 201

        mutated = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-conflict-01", summary="被篡改的不同摘要内容"),
            headers=headers,
        )
        assert mutated.status_code == 409
        assert mutated.json()["error"]["code"] == "handoff_idempotency_conflict"

        diff_source = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-conflict-01", source_run_id="other_run_999"),
            headers=headers,
        )
        assert diff_source.status_code == 409
        assert diff_source.json()["error"]["code"] == "handoff_idempotency_conflict"

        assert len(client.get("/api/research/report-runs/editor/periods").json()["items"]) == 1


@pytest.mark.usefixtures("_isolated_keyring")
def test_save_as_new_creates_distinct_draft_preserving_original(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path / "state")
    headers = {"X-Research-User-Action": "?1"}
    with TestClient(app) as client:
        first = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-base-1"),
            headers=headers,
        )
        assert first.status_code == 201
        first_body = first.json()

        second = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-save-new-2",
                save_as_new=True,
                workflow_id=first_body["workflow_id"],
            ),
            headers=headers,
        )
        assert second.status_code == 201, second.text
        second_body = second.json()
        assert second_body["draft_id"] != first_body["draft_id"]
        assert second_body["workflow_id"] == first_body["workflow_id"]
        assert second_body["period"] != first_body["period"]

        listed = client.get(
            "/api/research/report-runs/handoffs/drafts",
            params={"source_kind": "strategy_run", "source_run_id": "strat_run_2026w50"},
        ).json()
        assert listed["count"] == 2
        assert {it["draft_id"] for it in listed["items"]} == {
            first_body["draft_id"],
            second_body["draft_id"],
        }


@pytest.mark.usefixtures("_isolated_keyring")
def test_cross_account_isolation_and_no_title_leakage(tmp_path: Path) -> None:
    principal_box = {"id": "alice", "groups": ["alpha_team"], "is_admin": True, "is_primary": True}
    app, _ = _make_app(tmp_path / "state", principal_box=principal_box)
    headers = {"X-Research-User-Action": "?1"}
    secret_title = "机密内部策略Alpha绝密标题"

    with TestClient(app) as client:
        saved = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-alice-secret",
                title=secret_title,
                source_title=secret_title,
                source_owner_id="alice",
            ),
            headers=headers,
        )
        assert saved.status_code == 201, saved.text
        alice_draft = saved.json()

        # Switch authenticated caller to bob
        principal_box["id"] = "bob"
        principal_box["groups"] = ["other_team"]

        # Bob cannot recover Alice's draft by request_id or source_run_id
        by_req = client.get(
            "/api/research/report-runs/handoffs/drafts",
            params={"request_id": "req-alice-secret"},
        )
        assert by_req.status_code == 200
        assert by_req.json()["found"] is False
        assert secret_title not in by_req.text

        by_src = client.get(
            "/api/research/report-runs/handoffs/drafts",
            params={"source_kind": "strategy_run", "source_run_id": "strat_run_2026w50"},
        )
        assert by_src.status_code == 200
        assert by_src.json()["found"] is False
        assert secret_title not in by_src.text

        # Bob cannot read Alice's run handoff provenance
        trace = client.get(f"/api/research/report-runs/{alice_draft['draft_id']}/handoff")
        assert trace.status_code == 403
        assert secret_title not in trace.text

        # Bob cannot write into Alice's personal workflow
        wf_write = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-bob-hijack",
                workflow_id=alice_draft["workflow_id"],
            ),
            headers=headers,
        )
        assert wf_write.status_code == 403
        assert wf_write.json()["error"]["code"] == "handoff_workflow_denied"
        assert secret_title not in wf_write.text

        # Bob cannot spoof expected_account_id="alice"
        spoof = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-bob-spoof", expected_account_id="alice"),
            headers=headers,
        )
        assert spoof.status_code == 403
        assert spoof.json()["error"]["code"] == "handoff_account_mismatch"

        # Bob cannot preview or save from Alice's private source without explicit grant
        src_denied = client.post(
            "/api/research/report-runs/handoffs/preview",
            json=_sample_payload(source_owner_id="alice", source_title=secret_title),
        )
        assert src_denied.status_code == 403
        assert src_denied.json()["error"]["code"] == "handoff_source_denied"
        assert secret_title not in src_denied.text


@pytest.mark.usefixtures("_isolated_keyring")
def test_revoked_source_blocks_preview_save_replay_and_lookup(tmp_path: Path) -> None:
    principal_box = {"id": "alice", "groups": [], "is_admin": True, "is_primary": True}
    revoked_flag = {"revoked": False}

    def checker(*, principal, source_kind, source_run_id):
        if revoked_flag["revoked"]:
            return {"allowed": False, "code": "handoff_source_revoked"}
        return {"allowed": True}

    app, _ = _make_app(tmp_path / "state", principal_box=principal_box, source_checker=checker)
    headers = {"X-Research-User-Action": "?1"}
    secret_title = "授权后被撤回的敏感报告"

    with TestClient(app) as client:
        saved = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-revoke-test", title=secret_title),
            headers=headers,
        )
        assert saved.status_code == 201, saved.text
        draft_id = saved.json()["draft_id"]

        # Revoke source authorization
        revoked_flag["revoked"] = True

        # Preview denied
        prev = client.post(
            "/api/research/report-runs/handoffs/preview",
            json=_sample_payload(title=secret_title),
        )
        assert prev.status_code == 403
        assert secret_title not in prev.text

        # Even idempotent replay of same request_id MUST re-check current source authorization
        replay = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-revoke-test", title=secret_title),
            headers=headers,
        )
        assert replay.status_code == 403
        assert secret_title not in replay.text

        # Lookup by request_id denied without leaking title
        lookup = client.get(
            "/api/research/report-runs/handoffs/drafts",
            params={"request_id": "req-revoke-test"},
        )
        assert lookup.status_code == 403
        assert secret_title not in lookup.text

        # Direct run handoff read denied without leaking title
        trace = client.get(f"/api/research/report-runs/{draft_id}/handoff")
        assert trace.status_code == 403
        assert secret_title not in trace.text


@pytest.mark.usefixtures("_isolated_keyring")
def test_tenant_env_principal_and_header_idempotency_key(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("RWB_TENANT_USER", "tenant_carol")
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "1")
    app, service = _make_app(tmp_path / "state")
    headers = {
        "X-Research-User-Action": "?1",
        "Idempotency-Key": "hdr-key-carol-99",
    }
    with TestClient(app) as client:
        # Environment variables alone do not authenticate a loopback request.
        assert (
            client.post(
                _DRAFT_PATH, json=_sample_payload(request_id=""), headers=headers
            ).status_code
            == 403
        )
        identity = {"principal_id": "tenant_carol", "is_admin": True, "is_primary": True}
        app.state.report_principal_resolver = lambda req: identity
        res = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id=""),
            headers=headers,
        )
        assert res.status_code == 201, res.text
        body = res.json()
        assert body["source_handoff"]["account_id"] == "tenant_carol"
        assert body["source_handoff"]["request_id"] == headers["Idempotency-Key"]

        # Workflow ACL owner was bound to tenant_carol
        pol = client.get(
            f"/api/research/report-workflows/{body['workflow_id']}/access-policy"
        ).json()["policy"]
        assert pol["owner_id"] == "tenant_carol"

        # Replay via header Idempotency-Key returns same draft
        replay = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id=""),
            headers=headers,
        )
        assert replay.status_code == 200
        assert replay.json()["draft_id"] == body["draft_id"]
        assert replay.json()["idempotent_replay"] is True

        # Non-primary ordinary tenant member MUST be blocked with 403 primary_administrator_required
        monkeypatch.delenv("RWB_TENANT_PRIMARY", raising=False)
        monkeypatch.setenv("RWB_TENANT_USER", "member_dave")
        identity.update(principal_id="member_dave", is_admin=False, is_primary=False)
        member_denied = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-member-bypass"),
            headers={"X-Research-User-Action": "?1"},
        )
        assert member_denied.status_code == 403
        assert member_denied.json()["error"]["code"] == "primary_administrator_required"

        # Verify request.state.user overrides tenant env when gateway sets authenticated user
        req_stub = SimpleNamespace(
            state=SimpleNamespace(
                user=SimpleNamespace(id="gw_user_1", role="admin", is_primary=True, groups=["g1"])
            ),
            app=app,
        )
        resolved = draft_handoff.resolve_request_principal(req_stub)  # type: ignore[arg-type]
        assert resolved.principal_id == "gw_user_1"
        assert resolved.is_admin is True
        assert resolved.is_primary is True
        assert resolved.principal_groups == ("g1",)
        assert (
            service.report_workflows.catalog.data["runs"][body["draft_id"]]["status"] == "editing"
        )


@pytest.mark.usefixtures("_isolated_keyring")
def test_frozen_pool_evidence_segregation_and_gaps_contract(tmp_path: Path) -> None:
    pool_checks: list[dict] = []

    def pool_checker(*, principal, snapshot):
        pool_checks.append({"principal": principal.principal_id, "pool_id": snapshot["pool_id"]})
        if snapshot["pool_id"] == "pool_revoked":
            return {"allowed": False, "code": "pool_access_revoked"}
        return {"allowed": True}

    app, _ = _make_app(tmp_path / "state")
    app.state.report_pool_snapshot_checker = pool_checker
    headers = {"X-Research-User-Action": "?1"}

    with TestClient(app) as client:
        # 1. DataHub capture_ref MUST NEVER be accepted as a Knowledge Base original
        bad_ev = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-bad-capture-as-kb",
                evidence_refs=[
                    {
                        "evidence_id": "ev_cap_1",
                        "origin_kind": "knowledge_original",
                        "source_kind": "datahub",
                        "capture_ref": "capture_ref:dh_20261222_001",
                    }
                ],
            ),
            headers=headers,
        )
        assert bad_ev.status_code == 422
        assert bad_ev.json()["error"]["code"] == "datahub_capture_not_knowledge_original"

        # Also rejected if origin_kind="datahub_capture" tries to set as_knowledge_original=True
        bad_flag = client.post(
            "/api/research/report-runs/handoffs/preview",
            json=_sample_payload(
                evidence_refs=[
                    {
                        "evidence_id": "ev_cap_2",
                        "origin_kind": "datahub_capture",
                        "capture_ref": "capture_ref:dh_20261222_002",
                        "as_knowledge_original": True,
                    }
                ]
            ),
        )
        assert bad_flag.status_code == 422
        assert bad_flag.json()["error"]["code"] == "datahub_capture_not_knowledge_original"

        # 2. Revoked frozen pool snapshot denied fail-closed
        denied_pool = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-revoked-pool",
                frozen_pool_snapshot={
                    "pool_id": "pool_revoked",
                    "snapshot_id": "snap_99",
                    "as_of": "2026-12-22T15:00:00+08:00",
                    "members": ["510300.SH", "510500.SH"],
                },
            ),
            headers=headers,
        )
        assert denied_pool.status_code == 403
        assert denied_pool.json()["error"]["code"] == "pool_access_revoked"

        # 3. Valid frozen pool + DataHub capture (kept separate) surfaces explicit missing_kb_original gap
        cap_only = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-frozen-pool-with-gap",
                frozen_pool_snapshot={
                    "pool_id": "pool_core_etf",
                    "snapshot_id": "snap_pool_20261222",
                    "as_of": "2026-12-22T15:00:00+08:00",
                    "members": ["510300.SH", "510500.SH"],
                    "snapshot_sha256": "a" * 64,
                    "source_contract": "watchlist_run_snapshot",
                    "execution_id": "exec_report_001",
                },
                evidence_refs=[
                    {
                        "evidence_id": "ev_dh_1",
                        "origin_kind": "datahub_capture",
                        "source_kind": "datahub",
                        "capture_ref": "capture_ref:dh_20261222_001",
                        "as_of": "2026-12-22T15:00:00+08:00",
                    }
                ],
                declared_gaps=[
                    {
                        "code": "hk_quote_delayed",
                        "detail": "港股收盘数据延迟未到齐",
                        "severity": "warning",
                    }
                ],
            ),
            headers=headers,
        )
        assert cap_only.status_code == 201, cap_only.text
        cap_body = cap_only.json()
        handoff = cap_body["source_handoff"]
        assert handoff["frozen_pool_snapshot"]["members"] == ["510300.SH", "510500.SH"]
        assert handoff["knowledge_originals"] == []
        assert len(handoff["datahub_captures"]) == 1
        assert handoff["datahub_captures"][0]["usable_as_knowledge_original"] is False
        gap_codes = {g["code"] for g in cap_body["gaps"]}
        assert "knowledge_original_missing" in gap_codes
        assert "hk_quote_delayed" in gap_codes
        assert cap_body["has_gaps"] is True

        # 4. Complete frozen pool + real Knowledge Base original -> zero structural gaps
        complete = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-frozen-pool-complete",
                frozen_pool_snapshot={
                    "pool_id": "pool_core_etf",
                    "snapshot_id": "snap_pool_20261222",
                    "as_of": "2026-12-22T15:00:00+08:00",
                    "members": ["510300.SH", "510500.SH"],
                    "snapshot_sha256": "a" * 64,
                },
                evidence_refs=[
                    {
                        "evidence_id": "ev_kb_01",
                        "origin_kind": "knowledge_original",
                        "source_kind": "knowledge",
                        "source_ref": "knowledge://originals/sha256/" + ("b" * 64),
                        "sha256": "b" * 64,
                        "as_of": "2026-12-22T12:00:00+08:00",
                    }
                ],
            ),
            headers=headers,
        )
        assert complete.status_code == 201, complete.text
        comp_body = complete.json()
        assert comp_body["has_gaps"] is False
        assert comp_body["gaps"] == []
        assert len(comp_body["source_handoff"]["knowledge_originals"]) == 1
        assert (
            comp_body["source_handoff"]["knowledge_originals"][0]["usable_as_knowledge_original"]
            is True
        )
        assert len(pool_checks) >= 3


@pytest.mark.usefixtures("_isolated_keyring")
def test_verify_local_source_missing_fails_closed_without_creating_draft(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path / "state")
    with TestClient(app) as client:
        res = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-missing-local",
                source_run_id="nonexistent_strategy_run",
                verify_local_source=True,
            ),
            headers={"X-Research-User-Action": "?1"},
        )
        assert res.status_code == 404
        assert res.json()["error"]["code"] == "handoff_source_not_found"
        assert client.get("/api/research/report-runs/editor/periods").json()["items"] == []


@pytest.mark.usefixtures("_isolated_keyring")
def test_revoked_frozen_pool_blocks_lookup_and_run_handoff_read(tmp_path: Path) -> None:
    revoked = {"pool": False}

    def pool_checker(*, principal, snapshot):
        if revoked["pool"]:
            return {"allowed": False, "code": "pool_access_revoked"}
        return {"allowed": True}

    app, _ = _make_app(tmp_path / "state")
    app.state.report_pool_snapshot_checker = pool_checker
    headers = {"X-Research-User-Action": "?1"}
    secret_member = "510300.SH"

    with TestClient(app) as client:
        saved = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-pool-revoke-read",
                frozen_pool_snapshot={
                    "pool_id": "pool_alpha",
                    "snapshot_id": "snap_alpha_1",
                    "as_of": "2026-12-22T15:00:00+08:00",
                    "members": [secret_member, "510500.SH"],
                    "snapshot_sha256": "c" * 64,
                },
            ),
            headers=headers,
        )
        assert saved.status_code == 201, saved.text
        draft_id = saved.json()["draft_id"]

        for invalid in ("false", {"allowed": "false"}):
            app.state.report_pool_snapshot_checker = lambda value=invalid, **kw: value
            denied = client.get(f"/api/research/report-runs/{draft_id}/handoff")
            assert denied.status_code == 403
            assert secret_member not in denied.text
        app.state.report_pool_snapshot_checker = pool_checker
        revoked["pool"] = True

        # Direct request_id lookup fails closed 403 and does not leak members
        by_req = client.get(
            "/api/research/report-runs/handoffs/drafts",
            params={"request_id": "req-pool-revoke-read"},
        )
        assert by_req.status_code == 403
        assert secret_member not in by_req.text

        # Broad list lookup omits the revoked-pool draft
        by_src = client.get(
            "/api/research/report-runs/handoffs/drafts",
            params={"source_kind": "strategy_run", "source_run_id": "strat_run_2026w50"},
        )
        assert by_src.status_code == 200
        assert by_src.json()["items"] == []
        assert secret_member not in by_src.text

        # Direct run handoff read fails closed 403 without leaking pool members
        trace = client.get(f"/api/research/report-runs/{draft_id}/handoff")
        assert trace.status_code == 403
        assert secret_member not in trace.text


@pytest.mark.usefixtures("_isolated_keyring")
def test_datahub_capture_smuggling_vectors_and_citation_boundary_rejected(tmp_path: Path) -> None:
    app, _ = _make_app(tmp_path / "state")
    headers = {"X-Research-User-Action": "?1"}
    with TestClient(app) as client:
        # Smuggling capture_ref via evidence_id
        r1 = client.post(
            "/api/research/report-runs/handoffs/preview",
            json=_sample_payload(
                evidence_refs=[
                    {
                        "evidence_id": "capture_ref:dh_999",
                        "origin_kind": "knowledge_original",
                        "source_ref": "kb://doc/1",
                    }
                ]
            ),
        )
        assert r1.status_code == 422
        assert r1.json()["error"]["code"] == "datahub_capture_not_knowledge_original"

        # Smuggling via datahub_mcp / /captures/ URL
        r2 = client.post(
            "/api/research/report-runs/handoffs/preview",
            json=_sample_payload(
                evidence_refs=[
                    {
                        "evidence_id": "ev_2",
                        "origin_kind": "knowledge_original",
                        "source_kind": "datahub_mcp",
                        "source_ref": "/api/research/data/captures/abc123",
                    }
                ]
            ),
        )
        assert r2.status_code == 422
        assert r2.json()["error"]["code"] == "datahub_capture_not_knowledge_original"

        # Empty knowledge_original without source_ref or sha256 rejected
        r3 = client.post(
            "/api/research/report-runs/handoffs/preview",
            json=_sample_payload(
                evidence_refs=[{"evidence_id": "ev_empty_kb", "origin_kind": "knowledge_original"}]
            ),
        )
        assert r3.status_code == 422
        assert r3.json()["error"]["code"] == "knowledge_original_locator_required"

        # Smuggling via citations
        r4 = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(
                request_id="req-cit-smuggle",
                citations=[
                    {
                        "source_kind": "knowledge_original",
                        "source_id": "capture_ref:dh_sneak",
                    }
                ],
            ),
            headers=headers,
        )
        assert r4.status_code == 422
        assert r4.json()["error"]["code"] == "datahub_capture_not_knowledge_original"


@pytest.mark.usefixtures("_isolated_keyring")
def test_primary_admin_boundary_and_mismatched_request_ids(tmp_path: Path, monkeypatch) -> None:
    app, service = _make_app(tmp_path / "state")
    app.state.primary_user_id = "primary_admin_1"

    # Real Account-like object without is_primary attribute: non-primary admin MUST be denied!
    non_primary_admin_req = SimpleNamespace(
        state=SimpleNamespace(user=SimpleNamespace(id="other_admin_2", role="admin")),
        app=app,
    )
    resolved_other = draft_handoff.resolve_request_principal(
        non_primary_admin_req  # type: ignore[arg-type]
    )
    assert resolved_other.is_admin is True
    assert resolved_other.is_primary is False
    with pytest.raises(draft_handoff.WorkflowError) as exc_info:
        draft_handoff.enforce_report_project_write_boundary(resolved_other)
    assert exc_info.value.code == "primary_administrator_required"
    assert exc_info.value.status == 403

    # Primary admin passes
    primary_admin_req = SimpleNamespace(
        state=SimpleNamespace(user=SimpleNamespace(id="primary_admin_1", role="admin")),
        app=app,
    )
    resolved_primary = draft_handoff.resolve_request_principal(
        primary_admin_req  # type: ignore[arg-type]
    )
    assert resolved_primary.is_primary is True
    draft_handoff.enforce_report_project_write_boundary(resolved_primary)

    # RWB_TENANT_MODE=1 without RWB_TENANT_USER / RWB_TENANT_PRIMARY fails closed!
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    bare_req = SimpleNamespace(
        state=SimpleNamespace(), app=SimpleNamespace(state=SimpleNamespace())
    )
    resolved_tenant_mode = draft_handoff.resolve_request_principal(bare_req)  # type: ignore[arg-type]
    assert resolved_tenant_mode.is_primary is False
    with pytest.raises(draft_handoff.WorkflowError) as tenant_exc:
        draft_handoff.enforce_report_project_write_boundary(resolved_tenant_mode)
    assert tenant_exc.value.code == "primary_administrator_required"
    assert tenant_exc.value.status == 403

    with TestClient(app) as client:
        denied = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-tenant-mode-no-user"),
            headers={"X-Research-User-Action": "?1"},
        )
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] in {
            "primary_administrator_required",
            "tenant_backend_auth_denied",
        }

    # Mismatched body request_id vs Idempotency-Key header returns 422
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    with TestClient(app) as client:
        mismatch = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-body-1"),
            headers={"X-Research-User-Action": "?1", "Idempotency-Key": "req-header-2"},
        )
        assert mismatch.status_code == 422
        assert mismatch.json()["error"]["code"] == "handoff_request_id_mismatch"
        assert service.report_workflows.catalog.data["runs"] == {}


@pytest.mark.usefixtures("_isolated_keyring")
def test_rollback_atomicity_and_corrupt_ledger_fail_closed(tmp_path: Path, monkeypatch) -> None:
    app, service = _make_app(tmp_path / "state")
    headers = {"X-Research-User-Action": "?1"}
    with TestClient(app) as client:
        # Inject failure on ledger save -> workflow, run, disk dir, and ACL policy must ALL roll back
        def boom(_manager, _payload):
            raise OSError("simulated disk write failure")

        monkeypatch.setattr(draft_handoff, "_save_ledger", boom)
        with pytest.raises(OSError, match="simulated disk write failure"):
            client.post(
                "/api/research/report-runs/handoffs/drafts",
                json=_sample_payload(request_id="req-rollback-check"),
                headers=headers,
            )

        mgr = service.report_workflows
        assert mgr.catalog.data["runs"] == {}
        assert mgr.catalog.data["workflows"] == {}
        acl_store = draft_handoff.collaboration_acl._load_store(mgr)
        assert acl_store["policies"] == {}
        # No orphaned workflow directory left under catalog.root (besides runs/ and index)
        workflow_dirs = [
            p.name for p in mgr.catalog.root.iterdir() if p.is_dir() and p.name != "runs"
        ]
        assert workflow_dirs == []

        # Corrupt ledger file MUST fail closed with 503 without overwriting the file
        monkeypatch.undo()
        ledger_file = draft_handoff._ledger_path(mgr)
        ledger_file.parent.mkdir(parents=True, exist_ok=True)
        ledger_file.write_text("{corrupt-json", encoding="utf-8")
        res = client.post(
            "/api/research/report-runs/handoffs/drafts",
            json=_sample_payload(request_id="req-after-corrupt"),
            headers=headers,
        )
        assert res.status_code == 503
        assert res.json()["error"]["code"] == "handoff_ledger_unavailable"
        assert ledger_file.read_text(encoding="utf-8") == "{corrupt-json"


@pytest.mark.usefixtures("_isolated_keyring")
def test_real_experiment_handoff_rechecks_frozen_source_and_actor(tmp_path, monkeypatch):
    from test_strategy_workspace_v2 import _base_r29_5_payload

    from app.research_web.strategy_experiments import (
        AuthorizedPrincipal,
        StrategyExperimentError,
        _market_watchlist_digest,
    )

    app = create_app(ResearchService(_NativeStub(), Store(tmp_path / "state")))
    principal = {}
    market_symbols = [
        {"symbol": "510300.SH", "name": "", "note": ""},
        {"symbol": "510500.SH", "name": "", "note": ""},
    ]
    member_version = _market_watchlist_digest(market_symbols)
    first_key = "A._:-" + "1" * 123
    second_key = "b"
    market_executions = {
        first_key: {
            "purpose": "experiment",
            "execution_id": first_key,
            "actor_id": "alice",
            "pool_id": "pool",
            "pool_name": "ETF",
            "symbols": market_symbols,
            "member_version": member_version,
            "frozen_at": "2026-12-23T07:00:00Z",
        },
        second_key: {
            "purpose": "experiment",
            "execution_id": second_key,
            "actor_id": "alice",
            "pool_id": "pool",
            "pool_name": "ETF",
            "symbols": market_symbols,
            "member_version": member_version,
            "frozen_at": "2026-12-23T08:00:00Z",
        },
    }

    def resolve_watchlist(request, *, principal, pool_id, purpose, execution_id):
        rec = market_executions.get(execution_id)
        if rec is None or rec["pool_id"] != pool_id or rec["purpose"] != purpose:
            raise StrategyExperimentError("watchlist_execution_not_found", 404)
        return rec

    app.state.strategy_watchlist_execution_resolver = resolve_watchlist

    @app.middleware("http")
    async def verified_context(request, call_next):
        if principal:
            request.state.strategy_principal = AuthorizedPrincipal(subject=principal["actor"])
            request.state.user = SimpleNamespace(id="alice", role="admin", is_primary=True)
        return await call_next(request)

    base = "/api/research/report-runs/handoffs"
    runs = "/api/research/strategy-experiments/runs"
    headers = {"X-Research-User-Action": "?1", "X-RWB-Page-User": "alice"}
    with TestClient(app, headers=headers) as client:
        assert client.get(runs).status_code == 403
        assert client.post(base + "/drafts", json=_sample_payload()).status_code == 403
        principal["actor"] = "alice"
        sample = {
            "source_pool_id": "pool",
            "pool_name": "ETF",
            "pool_version": member_version,
            "frozen_at": "2026-12-23T07:00:00Z",
            "members": [{"symbol": "510300.SH"}, {"symbol": "510500.SH"}],
        }
        experiment = _base_r29_5_payload(sample)
        legacy = client.post(runs, json=experiment)
        assert legacy.status_code == 201
        experiment["parameters"]["watchlist_execution_id"] = first_key
        created = client.post(runs, json=experiment)
        assert created.status_code == 201, created.text
        run = created.json()
        sample = run["locked_inputs"]["sample"]
        snapshot = {
            "pool_id": "pool",
            "snapshot_id": member_version,
            "as_of": sample["frozen_at"],
            "members": [m["symbol"] for m in sample["members"]],
            "snapshot_sha256": sample["membership_sha256"],
            "execution_id": run["run_id"],
        }
        body = {
            "source_kind": "experiment",
            "source_run_id": run["run_id"],
            "source_version": run["frozen_version"],
            "request_id": "r1",
            "summary": "本次实验存在不可复现区间",
            "frozen_pool_snapshot": snapshot,
        }
        for changed in (
            {"source_version": "latest"},
            {"frozen_pool_snapshot": dict(snapshot, members=["510300.SH"])},
            {"source_kind": "strategy_run"},
        ):
            assert client.post(base + "/preview", json=body | changed).status_code == 403
        app.state.report_source_access_checker = lambda **kw: True
        assert (
            client.post(base + "/preview", json=body | {"source_version": "latest"}).status_code
            == 403
        )
        assert client.post(base + "/preview", json=body).status_code == 403
        app.state.report_pool_snapshot_checker = lambda **kw: True
        assert client.post(base + "/preview", json=body).status_code == 403
        snapshot["execution_id"] = first_key
        app.state.report_pool_snapshot_checker = lambda **kw: False
        assert client.post(base + "/preview", json=body).status_code == 403
        second_sample_payload = {
            "source_pool_id": "pool",
            "pool_name": "ETF",
            "pool_version": member_version,
            "frozen_at": "2026-12-23T08:00:00Z",
            "members": [{"symbol": "510300.SH"}, {"symbol": "510500.SH"}],
        }
        second_snapshot = dict(snapshot, as_of="2026-12-23T08:00:00Z", execution_id=second_key)
        executions = {
            first_key: dict(snapshot, execution_id=first_key),
            second_key: second_snapshot,
        }

        def verify_execution(*, principal, snapshot):
            frozen = executions.get(snapshot.get("execution_id"))
            return (
                principal.principal_id == "alice"
                and frozen is not None
                and all(snapshot.get(k) == v for k, v in frozen.items())
            )

        app.state.report_pool_snapshot_checker = verify_execution

        def reference(record, key, snap=None):
            base_snap = snap if snap is not None else snapshot
            return body | {
                "source_run_id": record["run_id"],
                "source_version": record["frozen_version"],
                "frozen_pool_snapshot": dict(base_snap, execution_id=key),
            }

        revision = client.post(
            runs + "/" + run["run_id"] + "/revise",
            json={
                "revision_note": "更新观察池执行号",
                "sample": second_sample_payload,
                "parameters": experiment["parameters"] | {"watchlist_execution_id": second_key},
            },
        )
        assert revision.status_code == 201, revision.text
        revised = revision.json()
        assert revised["locked_inputs"]["sample"]["frozen_at"] == "2026-12-23T08:00:00Z"
        assert client.get(runs + "/" + legacy.json()["run_id"]).status_code == 200
        assert (
            client.post(
                base + "/preview", json=reference(revised, second_key, second_snapshot)
            ).status_code
            == 200
        )
        assert client.post(base + "/preview", json=body).status_code == 200
        denied = [
            reference(run, second_key),
            reference(revised, first_key, second_snapshot),
            reference(legacy.json(), first_key),
        ]
        outcomes = [client.post(base + "/preview", json=entry).status_code for entry in denied]
        assert outcomes == [403, 403, 403]
        for entry in denied:
            assert client.post(base + "/drafts", json=entry).status_code == 403
        app.state.report_pool_snapshot_checker = lambda **kw: True
        for key in ("a" * 129, "-invalid", "abc/def", "含中文"):
            bad_rev = client.post(
                runs + "/" + run["run_id"] + "/revise",
                json={
                    "revision_note": "非法执行号",
                    "sample": second_sample_payload,
                    "parameters": experiment["parameters"] | {"watchlist_execution_id": key},
                },
            )
            assert bad_rev.status_code == 422
            assert bad_rev.json()["error"]["code"] == "watchlist_execution_id_invalid"
        assert (
            client.post(
                base + "/preview", json=reference(revised, " b ", second_snapshot)
            ).status_code
            == 403
        )
        app.state.report_pool_snapshot_checker = verify_execution
        saved = client.post(base + "/drafts", json=body)
        assert saved.status_code == 201, saved.text
        assert client.post(base + "/drafts", json=body).status_code == 200
        trace = f"/api/research/report-runs/{saved.json()['draft_id']}/handoff"
        assert client.get(trace).status_code == 200
        app.state.report_source_access_checker = lambda **kw: False
        assert client.get(trace).status_code == 403
        del app.state.report_source_access_checker
        principal["actor"] = "bob"
        assert client.get(trace).status_code == 403
        assert client.get(base + "/drafts?request_id=r1").status_code == 403
        assert client.post(base + "/drafts", json=body).status_code == 403

        principal["actor"] = "alice"
        store = app.state.strategy_experiments_store
        original = draft_handoff._build_handoff_docx_and_citations

        def revoke_experiment(*args, **kw):
            store.set_run_status(AuthorizedPrincipal(subject="alice"), run["run_id"], "revoked")
            return original(*args, **kw)

        monkeypatch.setattr(draft_handoff, "_build_handoff_docx_and_citations", revoke_experiment)
        assert client.post(base + "/drafts", json=body | {"request_id": "r2"}).status_code == 403
        assert client.get(trace).status_code == 403
        assert len(app.state.research.report_workflows.catalog.data["runs"]) == 1


@pytest.mark.usefixtures("_isolated_keyring")
def test_metrics_http_catalog_and_score_binding(tmp_path):
    app, _ = _make_app(tmp_path / "state")
    with TestClient(app, headers={"X-Research-User-Action": "?1"}) as client:
        (metric,) = client.get(
            "/api/research/analytics/metrics?category=risk&scenario=strategy"
        ).json()
        component = {
            "metric_id": metric["metric_id"],
            "metric_version": metric["version"],
            "unit": metric["unit"],
            "weight": 1,
            "lower": -1,
            "upper": 0,
            "direction": "higher",
        }
        method = {
            "method_id": "risk",
            "version": "v1",
            "dimension": "risk",
            "applies_to": "fund",
            "missing": "require_all",
            "limitations": "test",
            "components": [component],
        }
        body = {
            "subject": "fund1",
            "subject_type": "fund",
            "methods": [method],
            "current": {"period": "2026", "observations": []},
            "method_id": "risk",
            "version": "v1",
        }
        url = "/api/research/analytics/scores/preview"
        assert client.post(url, json=body).status_code == 200
        component["metric_version"] = "latest"
        assert client.post(url, json=body).status_code == 422
        component["metric_id"] = "custom"
        assert client.post(url, json=body).status_code == 200


_DRAFT_PATH = "/api/research/report-runs/handoffs/drafts"
_ACTION = {"X-Research-User-Action": "?1"}


@pytest.mark.usefixtures("_isolated_keyring")
def test_save_new_requires_stable_request(tmp_path):
    app, _ = _make_app(tmp_path / "state")
    with TestClient(app, headers=_ACTION) as client:
        payload = _sample_payload(save_as_new=True, request_id="")
        assert client.post(_DRAFT_PATH, json=payload).status_code == 422


@pytest.mark.usefixtures("_isolated_keyring")
def test_resolver_requires_primary_admin(tmp_path):
    app, _ = _make_app(tmp_path / "state")
    with TestClient(app, headers=_ACTION) as client:
        for value in (False, None, "false"):
            app.state.report_principal_resolver = lambda req, flag=value: {
                "principal_id": "x",
                "is_admin": True,
                "is_primary": flag,
            }
            assert client.post(_DRAFT_PATH, json=_sample_payload()).status_code == 403
            assert client.get(_DRAFT_PATH, params={"request_id": "x"}).status_code == 403


@pytest.mark.usefixtures("_isolated_keyring")
def test_handoff_public_metadata_and_document_revocation(tmp_path):
    app, _service = _make_app(tmp_path / "state")
    with TestClient(app, headers=_ACTION) as client:
        draft = client.post(_DRAFT_PATH, json=_sample_payload()).json()
        run_id = draft["draft_id"]
        base = f"/api/research/report-runs/{run_id}"
        public = client.get(base)
        assert public.status_code == 200
        assert "source_handoff" not in public.text and "source_citations" not in public.text
        assert "strat_run_2026w50" not in public.text
        app.state.report_source_access_checker = lambda **kw: False
        for suffix in (
            "/editor/report.docx",
            "/artifacts/report.docx",
            "/artifacts/report.docx/preview",
            "/brief",
        ):
            assert client.get(base + suffix).status_code == 403
        assert client.post(base + "/editor/open").status_code == 403
        assert (
            client.post(
                "/api/research/report-templates/extract",
                data={"workflow_id": draft["workflow_id"], "run_ids": run_id},
            ).status_code
            == 403
        )
        history = {
            "mode": "history",
            "workflow_id": draft["workflow_id"],
            "period": "new",
            "source": run_id,
        }
        assert (
            client.post("/api/research/report-runs/editor/create", json=history).status_code == 403
        )
        workflow = "/api/research/report-workflows/" + draft["workflow_id"]
        assert client.get(workflow + "/brief", params={"run_id": run_id}).status_code == 403
        assert (
            client.post(workflow + "/editor", json={"source": run_id, "period": "new"}).status_code
            == 403
        )


@pytest.mark.usefixtures("_isolated_keyring")
def test_catalog_commit_recovers_missing_handoff_ledger(tmp_path):
    root = tmp_path / "state"
    app, service = _make_app(root)
    with TestClient(app, headers=_ACTION) as client:
        saved = client.post(_DRAFT_PATH, json=_sample_payload()).json()
        draft_handoff._ledger_path(service.report_workflows).unlink()
    app, service = _make_app(root)
    with TestClient(app, headers=_ACTION) as client:
        retry = client.post(_DRAFT_PATH, json=_sample_payload())
        assert retry.status_code == 200
        assert retry.json()["draft_id"] == saved["draft_id"]
        assert len(service.report_workflows.catalog.data["runs"]) == 1


@pytest.mark.usefixtures("_isolated_keyring")
def test_failed_brief_rolls_back_run(tmp_path, monkeypatch):
    app, service = _make_app(tmp_path / "state")
    with TestClient(app, headers=_ACTION) as client:
        manager = service.report_workflows

        def fail(*args, **kwargs):
            raise OSError("brief write failed")

        with monkeypatch.context() as ctx:
            ctx.setattr(manager.harness, "build_brief", fail)
            with pytest.raises(OSError, match="brief write failed"):
                client.post(_DRAFT_PATH, json=_sample_payload())
        assert manager.catalog.data["runs"] == {}
        assert client.post(_DRAFT_PATH, json=_sample_payload()).status_code == 201
        assert len(manager.catalog.data["runs"]) == 1


@pytest.mark.usefixtures("_isolated_keyring")
def test_source_revocation_during_document_build(tmp_path, monkeypatch):
    app, service = _make_app(tmp_path / "state")
    original = draft_handoff._build_handoff_docx_and_citations

    def revoke(*args, **kwargs):
        app.state.report_source_access_checker = lambda **kw: False
        return original(*args, **kwargs)

    monkeypatch.setattr(draft_handoff, "_build_handoff_docx_and_citations", revoke)
    with TestClient(app, headers=_ACTION) as client:
        assert client.post(_DRAFT_PATH, json=_sample_payload()).status_code == 403
        assert service.report_workflows.catalog.data["runs"] == {}


@pytest.mark.usefixtures("_isolated_keyring")
def test_multihop_handoff_history_rechecks_every_source(tmp_path):
    app, service = _make_app(tmp_path / "state")
    with TestClient(app, headers=_ACTION) as client:
        saved = client.post(_DRAFT_PATH, json=_sample_payload()).json()
        wf = saved["workflow_id"]
        root = saved["draft_id"]
        history = "/api/research/report-runs/editor/create"
        begin = f"/api/research/report-workflows/{wf}/editor"

        def copy_history(source, period):
            return client.post(
                history,
                json={"workflow_id": wf, "mode": "history", "period": period, "source": source},
            )

        def copy_editor(source, period):
            return client.post(begin, json={"period": period, "source": source})

        child = copy_history(root, "B").json()["id"]
        leaf = copy_editor(child, "C").json()["id"]
        base = "/api/research/report-runs/"
        assert client.get(base + leaf + "/editor/report.docx").status_code == 200
        mgr = service.report_workflows
        assert all("source_handoff" not in mgr.catalog.data["runs"][item] for item in (child, leaf))
        checker = app.state.report_source_access_checker
        app.state.report_source_access_checker = lambda **kw: False
        for item in (child, leaf):
            for suffix in ("/artifacts/report.docx", "/editor/report.docx", "/handoff"):
                assert client.get(base + item + suffix).status_code == 403
            assert copy_history(item, "D").status_code == 403
            assert copy_editor(item, "E").status_code == 403
        app.state.report_source_access_checker = checker
        for invalid in (leaf, "0" * 32):
            with mgr.catalog._exclusive():
                mgr.catalog.data["runs"][child]["editor"]["source"] = invalid
                mgr.catalog._save()
            assert client.get(base + leaf + "/editor/report.docx").status_code == 403


@pytest.mark.usefixtures("_isolated_keyring")
def test_replay_waiting_for_lock_rechecks_current_access(tmp_path, monkeypatch):
    from threading import Event

    app, _ = _make_app(tmp_path / "state")
    body = _sample_payload(
        frozen_pool_snapshot={
            "pool_id": "p",
            "snapshot_id": "s",
            "as_of": "2026-12-22T15:00:00+08:00",
            "members": ["510500.SH"],
            "snapshot_sha256": "a" * 64,
        }
    )
    app.state.report_pool_snapshot_checker = lambda **kw: True
    lock = draft_handoff._HANDOFF_LOCK
    waiting = Event()

    class SignallingLock:
        def __enter__(self):
            waiting.set()
            return lock.__enter__()

        def __exit__(self, *args):
            return lock.__exit__(*args)

    with TestClient(app, headers=_ACTION) as client, ThreadPoolExecutor(max_workers=1) as executor:
        assert client.post(_DRAFT_PATH, json=body).status_code == 201
        monkeypatch.setattr(draft_handoff, "_HANDOFF_LOCK", SignallingLock())
        for name in (
            "report_source_access_checker",
            "report_pool_snapshot_checker",
            "report_principal_resolver",
        ):
            old = getattr(app.state, name)
            with lock:
                waiting.clear()
                future = executor.submit(client.post, _DRAFT_PATH, json=body)
                assert waiting.wait(timeout=6)
                setattr(app.state, name, lambda *args, **kwargs: False)
            response = future.result(timeout=6)
            assert response.status_code == 403
            assert "510500.SH" not in response.text
            setattr(app.state, name, old)


@pytest.mark.usefixtures("_isolated_keyring")
def test_pending_dispatch_rejects_duplicate_after_restart(tmp_path, monkeypatch):
    root = tmp_path / "state"
    app, service = _make_app(root)
    with TestClient(app, headers=_ACTION):
        manager = service.report_workflows

        class SimulatedExit(BaseException):
            pass

        def interrupt(*args, **kwargs):
            raise SimulatedExit()

        monkeypatch.setattr(manager.harness, "build_brief", interrupt)
        with pytest.raises(SimulatedExit):
            draft_handoff.intake_handoff_draft(
                manager,
                draft_handoff.DraftHandoffPayload.model_validate(_sample_payload()),
                principal=draft_handoff.PrincipalContext(
                    principal_id="owner_default", is_primary=True, is_admin=True
                ),
            )
        (run_id,) = manager.catalog.data["runs"]
    app, service = _make_app(root)
    with TestClient(app, headers=_ACTION) as client:
        manager = service.report_workflows
        assert manager.catalog.data["runs"][run_id]["handoff_pending"]
        for legacy in (False, True):
            if legacy:
                with manager.catalog._exclusive():
                    manager.catalog.data["runs"][run_id].pop("handoff_pending", None)
                    manager.catalog._save()
            assert client.post(_DRAFT_PATH, json=_sample_payload()).status_code == 503
            assert list(manager.catalog.data["runs"]) == [run_id]
            for suffix in ("", "/handoff", "/brief"):
                assert client.get("/api/research/report-runs/" + run_id + suffix).status_code == 403
            assert (
                "handoff_pending" not in client.get("/api/research/report-runs/editor/periods").text
            )


@pytest.mark.parametrize("operation", ["lookup", "provenance"])
@pytest.mark.usefixtures("_isolated_keyring")
def test_handoff_read_rechecks_access_after_wait(tmp_path, monkeypatch, operation):
    from threading import Event

    app, service = _make_app(tmp_path / "state")
    body = _sample_payload(
        frozen_pool_snapshot={
            "pool_id": "p",
            "snapshot_id": "s",
            "as_of": "2026-12-22T15:00:00+08:00",
            "members": ["510500.SH"],
            "snapshot_sha256": "a" * 64,
        }
    )
    app.state.report_pool_snapshot_checker = lambda **kw: True
    with TestClient(app, headers=_ACTION) as client, ThreadPoolExecutor(max_workers=1) as executor:
        created = client.post(_DRAFT_PATH, json=body)
        assert created.status_code == 201
        run_id = created.json()["draft_id"]
        url = (
            _DRAFT_PATH + "?request_id=" + body["request_id"]
            if operation == "lookup"
            else f"/api/research/report-runs/{run_id}/handoff"
        )
        assert client.get(url).status_code == 200
        owner, attribute = (
            (draft_handoff, "_HANDOFF_LOCK")
            if operation == "lookup"
            else (service.report_workflows.catalog, "_thread_lock")
        )
        lock = getattr(owner, attribute)
        resolved, proceed, waiting = Event(), Event(), Event()
        resolver = app.state.report_principal_resolver

        def signal_resolution(request):
            principal = resolver(request)
            resolved.set()
            assert proceed.wait(timeout=6)
            return principal

        class SignallingLock:
            def __enter__(self):
                if resolved.is_set():
                    waiting.set()
                return lock.__enter__()

            def __exit__(self, *args):
                return lock.__exit__(*args)

        monkeypatch.setattr(owner, attribute, SignallingLock())
        app.state.report_principal_resolver = signal_resolution
        results = []
        for name in ("report_pool_snapshot_checker", "report_principal_resolver"):
            old = getattr(app.state, name)
            resolved.clear()
            proceed.clear()
            waiting.clear()
            future = executor.submit(client.get, url)
            assert resolved.wait(timeout=6)
            with lock:
                proceed.set()
                assert waiting.wait(timeout=6)
                setattr(app.state, name, lambda *args, **kwargs: False)
            response = future.result(timeout=6)
            results.append((response.status_code, "510500.SH" in response.text))
            setattr(app.state, name, old)
        assert results == [(403, False), (403, False)]


@pytest.mark.usefixtures("_isolated_keyring")
def test_experiment_read_and_preview_recheck_after_store_lock(tmp_path, monkeypatch):
    from threading import Event

    from test_strategy_workspace_v2 import _base_r29_5_payload

    from app.research_web.strategy_experiments import (
        AuthorizedPrincipal,
        _market_watchlist_digest,
    )

    app, _ = _make_app(tmp_path / "state", source_checker=lambda **kw: True)
    race_symbols = [
        {"symbol": "510300.SH", "name": "", "note": ""},
        {"symbol": "510500.SH", "name": "", "note": ""},
    ]
    race_member_version = _market_watchlist_digest(race_symbols)
    app.state.strategy_watchlist_execution_resolver = (
        lambda request, *, principal, pool_id, purpose, execution_id: {
            "purpose": purpose,
            "execution_id": execution_id,
            "actor_id": principal.subject,
            "pool_id": pool_id,
            "pool_name": "ETF",
            "symbols": race_symbols,
            "member_version": race_member_version,
            "frozen_at": "2026-12-23T07:00:00Z",
        }
    )

    @app.middleware("http")
    async def verified_context(request, call_next):
        request.state.strategy_principal = AuthorizedPrincipal(subject="owner_default")
        return await call_next(request)

    app.state.report_pool_snapshot_checker = (
        lambda **kw: kw["snapshot"]["execution_id"] == "frozen-1"
    )
    with TestClient(app, headers=_ACTION) as client, ThreadPoolExecutor(max_workers=1) as executor:
        experiment = _base_r29_5_payload(
            {
                "source_pool_id": "pool",
                "pool_name": "ETF",
                "pool_version": race_member_version,
                "frozen_at": "2026-12-23T07:00:00Z",
                "members": [{"symbol": "510300.SH"}, {"symbol": "510500.SH"}],
            }
        )
        experiment["parameters"]["watchlist_execution_id"] = "frozen-1"
        created = client.post("/api/research/strategy-experiments/runs", json=experiment)
        assert created.status_code == 201, created.text
        run = created.json()
        sample = run["locked_inputs"]["sample"]
        body = {
            "source_kind": "experiment",
            "source_run_id": run["run_id"],
            "source_version": run["frozen_version"],
            "request_id": "race-1",
            "summary": "仅限有权成员",
            "frozen_pool_snapshot": {
                "pool_id": "pool",
                "snapshot_id": race_member_version,
                "as_of": sample["frozen_at"],
                "members": [m["symbol"] for m in sample["members"]],
                "snapshot_sha256": sample["membership_sha256"],
                "execution_id": "frozen-1",
            },
        }
        saved = client.post(_DRAFT_PATH, json=body)
        assert saved.status_code == 201, saved.text
        body["workflow_id"] = saved.json()["workflow_id"]
        paths = [
            ("GET", _DRAFT_PATH + "?request_id=race-1", {}),
            ("GET", f"/api/research/report-runs/{saved.json()['draft_id']}/handoff", {}),
            ("POST", "/api/research/report-runs/handoffs/preview", {"json": body}),
            ("GET", _DRAFT_PATH, {}),
        ]
        store = app.state.strategy_experiments_store
        lock = store._lock
        waiting = Event()

        class SignallingLock:
            def __enter__(self):
                waiting.set()
                return lock.__enter__()

            def __exit__(self, *args):
                return lock.__exit__(*args)

        monkeypatch.setattr(store, "_lock", SignallingLock())
        outcomes = []
        for method, url, params in paths:
            allowed = client.request(method, url, **params)
            assert allowed.status_code == 200 and "510500.SH" in allowed.text
            for name in ("report_principal_resolver", "report_pool_snapshot_checker"):
                old = getattr(app.state, name)
                with lock:
                    waiting.clear()
                    future = executor.submit(client.request, method, url, **params)
                    assert waiting.wait(timeout=6)
                    setattr(app.state, name, lambda *args, **kwargs: False)
                response = future.result(timeout=6)
                setattr(app.state, name, old)
                outcomes.append((response.status_code, "510500.SH" in response.text))
                if (
                    url == _DRAFT_PATH
                    and response.status_code == 200
                    and "510500.SH" not in response.text
                ):
                    assert response.json()["items"] == []
        assert outcomes == [(403, False)] * 7 + [(200, False)]


def test_handoff_report_access_is_read_only_and_rechecks_team_membership(monkeypatch):
    from copy import deepcopy

    acl = draft_handoff.collaboration_acl
    principal = draft_handoff.PrincipalContext(principal_id="alice", principal_groups=("team",))
    row = {
        "id": "r",
        "workflow_id": "w",
        "collaboration": {
            "grants": [{"principal_type": "user", "principal_id": "alice", "status": "revoked"}]
        },
    }
    original = deepcopy(row)
    policy = {
        "space_type": "team",
        "members": [{"principal_type": "group", "principal_id": "team"}],
    }
    monkeypatch.setattr(acl, "_policy_for_workflow", lambda *_: policy)
    monkeypatch.setattr(
        acl, "_extract_scoped_excerpts", lambda *args, **kw: pytest.fail("unexpected artifact read")
    )
    assert draft_handoff._can_read_report(None, row, principal)
    assert row == original
    policy["members"].clear()
    assert not draft_handoff._can_read_report(None, row, principal)
    assert row == original


def test_resolve_request_principal_and_controlled_delivery_fail_closed_boundaries(monkeypatch):
    """Fail-closed checks for resolve_request_principal and controlled-delivery guards."""
    from app.research_web import report_workflow_routes as routes

    for env_key in (
        "RWB_TENANT_MODE",
        "RWB_TENANT_USER",
        "RWB_TENANT_PRIMARY",
        "RWB_TENANT_SERVICE_ONLY",
        "RWB_TENANT_GATEWAY_KEY_FILE",
    ):
        monkeypatch.delenv(env_key, raising=False)

    def _make_req(*, user=None, resolver=None, service_only=False):
        app_state = SimpleNamespace(
            report_principal_resolver=resolver,
            primary_user_id=None,
            pool=None,
            research=SimpleNamespace(service_only=service_only),
            delivery_session_valid=lambda *_a, **_kw: True,
            delivery_independent_file=lambda *_a, **_kw: None,
            delivery_retention_resolver=lambda *_a, **_kw: None,
        )
        return SimpleNamespace(
            state=SimpleNamespace(user=user),
            app=SimpleNamespace(state=app_state),
            headers=SimpleNamespace(getlist=lambda _k: []),
        )

    # 1. Empty request.state.user.id must fail closed, never escalate to local_primary
    with pytest.raises(WorkflowError) as exc:
        draft_handoff.resolve_request_principal(
            _make_req(user=SimpleNamespace(id="   ", is_admin=False))
        )
    assert exc.value.status == 403 and exc.value.code == "handoff_identity_required"

    # 2. Malformed RWB_TENANT_MODE must fail closed
    for bad_mode in (" 1 ", "true", "bogus"):
        monkeypatch.setenv("RWB_TENANT_MODE", bad_mode)
        with pytest.raises(WorkflowError) as exc:
            draft_handoff.resolve_request_principal(_make_req())
        assert exc.value.status == 403 and exc.value.code == "handoff_identity_required"
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)

    # 3. Partial tenant env markers must block local_resident fallback
    for env_key, env_val in (
        ("RWB_TENANT_USER", "u1"),
        ("RWB_TENANT_PRIMARY", "0"),
        ("RWB_TENANT_SERVICE_ONLY", "1"),
        ("RWB_TENANT_GATEWAY_KEY_FILE", "/tmp/key"),
    ):
        monkeypatch.setenv(env_key, env_val)
        with pytest.raises(WorkflowError) as exc:
            draft_handoff.resolve_request_principal(_make_req())
        assert exc.value.status == 403 and exc.value.code == "handoff_identity_required"
        monkeypatch.delenv(env_key, raising=False)

    # 4. Non-callable or invalid-returning report_principal_resolver must fail closed
    for bad_resolver in ("not-callable", lambda _r: None, lambda _r: {}, lambda _r: False):
        with pytest.raises(WorkflowError) as exc:
            draft_handoff.resolve_request_principal(_make_req(resolver=bad_resolver))
        assert exc.value.status == 403 and exc.value.code == "handoff_identity_required"

    # 5. research.service_only=True must block local_resident fallback
    with pytest.raises(WorkflowError) as exc:
        draft_handoff.resolve_request_principal(_make_req(service_only=True))
    assert exc.value.status == 403 and exc.value.code == "handoff_identity_required"

    # 6. Controlled-delivery guards MUST reject synthetic local_resident principal
    local_req = _make_req()
    assert draft_handoff.resolve_request_principal(local_req).auth_source == "local_resident"
    assert routes.upload_principal(local_req) is None

    # 6a. _guard_editor_preview rejects local_resident on a protected run
    class _Lock:
        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

    protected_data = {
        "runs": {"r1": {"id": "r1"}},
        "delivery_links": {"k1": {"run_id": "r1", "filename": "report.pdf", "session_id": "s1"}},
        "delivery_records": [{"run_id": "r1", "controlled": True}],
    }
    catalog = SimpleNamespace(_exclusive=lambda: _Lock(), data=protected_data)
    local_req.app.state.research = SimpleNamespace(
        service_only=False, report_workflows=SimpleNamespace(catalog=catalog)
    )
    monkeypatch.setattr(routes, "_protected_run", lambda _data, _rid: True)
    with pytest.raises(WorkflowError) as exc:
        routes._guard_editor_preview(local_req, "r1")
    assert exc.value.status == 403

    # 6b. _verify_origin rejects local_resident even when delivery_session_valid returns True
    with pytest.raises(WorkflowError) as exc:
        routes._verify_origin(
            local_req, None, protected_data, "s1", "f1", "outputs/a.pdf", "preview", "deadbeef"
        )
    assert exc.value.status == 403

    # 6c. _controlled_pdf rejects local_resident even with matching link & delivery_session_valid
    local_req.headers = SimpleNamespace(
        getlist=lambda k: ["k1"] if k == "X-RWB-Delivery-Link" else []
    )
    with pytest.raises(WorkflowError) as exc:
        routes._controlled_pdf(local_req, "r1", "report.pdf", True)
    assert exc.value.status == 403
