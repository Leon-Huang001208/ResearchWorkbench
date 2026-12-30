"""Offline unit tests for Reports Phase 2 Pivot (方案一): Microsoft Office Native Add-in & Web Reader Companion."""

from __future__ import annotations

import ast
import io
import json
import sys
import xml.etree.ElementTree as ET
from pathlib import Path
from types import SimpleNamespace as NS

import docx
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from lxml import etree

from app.research_web import report_workflow_routes as routes
from app.research_web.report_workflows import editor, office_companion, office_edits
from app.research_web.report_workflows.manager import ReportWorkflowManager
from app.research_web.report_workflows.models import WorkflowError
from app.research_web.store import Store, StoreError
from scripts import office_addin_sideload as sideload_cli

USER_ACTION = {"X-Research-User-Action": "?1"}


def _parse_sse(raw_text: str) -> list[tuple[str, dict]]:
    events: list[tuple[str, dict]] = []
    current_event = "message"
    data_lines: list[str] = []
    for line in raw_text.splitlines():
        if not line.strip():
            if data_lines:
                events.append((current_event, json.loads("\n".join(data_lines))))
                current_event = "message"
                data_lines = []
            continue
        if line.startswith("event:"):
            current_event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            data_lines.append(line.split(":", 1)[1].strip())
    if data_lines:
        events.append((current_event, json.loads("\n".join(data_lines))))
    return events


@pytest.fixture
def office_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setitem(sys.modules, "xlwings", None)
    store = Store(tmp_path / "account_office")
    service = NS(
        store=store,
        asset_workspace=NS(list_observations=list),
        dossiers=NS(list=lambda **_kw: {"items": []}),
        frameworks=NS(catalog=lambda: {"items": []}),
        logic=None,
        market=NS(overview=lambda: {"sections": {}, "market_state": {}}),
        knowledge=None,
        datahub=None,
    )
    service.report_workflows = ReportWorkflowManager(service)

    app = FastAPI()
    app.state.research = service

    @app.exception_handler(WorkflowError)
    async def _wf_err(_request, exc: WorkflowError):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}},
            status_code=exc.status,
        )

    @app.exception_handler(StoreError)
    async def _store_err(_request, exc: StoreError):
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}},
            status_code=exc.status,
        )

    app.include_router(routes.router)
    client = TestClient(app)
    return NS(app=app, client=client, service=service, manager=service.report_workflows)


def test_office_addin_bootstrap_and_manifest_xml(office_app):
    client = office_app.client

    # Seed one active report run
    created = client.post(
        "/api/research/report-runs/editor/create",
        json={"mode": "scratch", "title": "华安 ETF 周报", "period": "2026-W52"},
    )
    assert created.status_code == 201

    boot = client.get("/api/research/office-addin/bootstrap")
    assert boot.status_code == 200, boot.text
    payload = boot.json()
    assert payload["harnesses"]
    assert all(h["kind"] != "desktop_app" for h in payload["harnesses"])
    assert payload["default_harness_id"]
    assert len(payload["active_runs"]) == 1
    assert payload["host_capabilities"]["sideload_manifest_url"].endswith(
        "/api/research/office-addin/manifest.xml"
    )

    # Valid HTTPS manifest XML covering Document + Workbook + Presentation
    m_resp = client.get(
        "/api/research/office-addin/manifest.xml",
        params={"origin": "https://mac-mini.example.ts.net:18088"},
    )
    assert m_resp.status_code == 200, m_resp.text
    assert "application/xml" in m_resp.headers["content-type"]
    root = ET.fromstring(m_resp.text)
    ns = {"o": "http://schemas.microsoft.com/office/appforoffice/1.1"}
    host_names = {el.attrib.get("Name") for el in root.findall(".//o:Hosts/o:Host", ns)}
    assert host_names == {"Document", "Workbook", "Presentation"}
    src_el = root.find(".//o:DefaultSettings/o:SourceLocation", ns)
    assert src_el is not None
    assert src_el.attrib["DefaultValue"] == "https://mac-mini.example.ts.net:18088/office-addin/"
    perm_el = root.find(".//o:Permissions", ns)
    assert perm_el is not None and perm_el.text == "ReadWriteDocument"

    # Reject unsafe origins
    for bad_origin in (
        "javascript:alert(1)",
        "http://evil.example.com",
        "https://ok.example.com\r\nX-Bad: 1",
    ):
        bad = client.get("/api/research/office-addin/manifest.xml", params={"origin": bad_origin})
        assert bad.status_code == 422


def test_office_stream_word_excel_ppt_numeric_checker_and_thread_immutability(office_app):
    client = office_app.client
    app = office_app.app

    # 1. Word host deterministic stream: Track Changes diff_segments + comment + NumericChecker
    s_word = client.post(
        "/api/research/office-addin/stream",
        json={
            "host": "word",
            "doc_key": "word-doc-001",
            "instruction": "按买方研报口径润色第 1 段并核对批注",
            "harness_id": "claude_code",
            "model": "claude-sonnet-4.5",
            "selection": {
                "text": "本期全市场股票型 ETF 净流入 12.5亿元，同比增速 18.4%。",
                "location": "第 1 段",
                "paragraph_index": 0,
            },
            "document_context": {
                "title": "宽基 ETF 周报",
                "paragraphs": [
                    {"index": 0, "text": "本期全市场股票型 ETF 净流入 12.5亿元，同比增速 18.4%。"},
                    {"index": 1, "text": "沪深300 ETF 单周贡献 8.2亿元。"},
                ],
            },
        },
    )
    assert s_word.status_code == 200
    assert "text/event-stream" in s_word.headers["content-type"]
    ev_word = _parse_sse(s_word.text)
    names = [n for n, _ in ev_word]
    assert {"step", "delta", "operations", "done"}.issubset(set(names))
    op_ev = next(d for n, d in ev_word if n == "operations")
    assert op_ev["numeric_check"]["status"] == "consistent"
    kinds = {op["kind"] for op in op_ev["operations"]}
    assert "word_replace_paragraph" in kinds
    assert "word_add_comment" in kinds
    rep_op = next(op for op in op_ev["operations"] if op["kind"] == "word_replace_paragraph")
    assert rep_op["use_track_changes"] is True
    assert any(seg["op"] == "ins" for seg in rep_op["diff_segments"])

    # 2. Second turn switches harness -> codex and injects a drifted number & unit mismatch
    async def _drifted_exec(ctx):
        assert ctx["harness_id"] == "codex"
        assert len(ctx["prior_turns"]) == 2
        yield {"type": "delta", "text": "已按要求改写。"}
        yield {
            "type": "operations",
            "operations": [
                {
                    "kind": "word_replace_paragraph",
                    "target_index": 0,
                    "original_text": "本期净流入 12.5亿元，同比增速 18.4%。",
                    "new_text": "本期净流入 12.5万元，同比暴涨 99.9%，增速 18.4%。",
                    "reason": "测试数值漂移检测",
                }
            ],
        }

    app.state.office_companion_executor = _drifted_exec
    s_drift = client.post(
        "/api/research/office-addin/stream",
        json={
            "host": "word",
            "doc_key": "word-doc-001",
            "instruction": "再改一版",
            "harness_id": "codex",
            "model": "gpt-5.4",
        },
    )
    ev_drift = _parse_sse(s_drift.text)
    drift_ops = next(d for n, d in ev_drift if n == "operations")
    assert drift_ops["numeric_check"]["status"] == "warning"
    issue_cats = {i["category"] for i in drift_ops["numeric_check"]["issues"]}
    assert {"fabricated_number", "unit_mismatch"}.issubset(issue_cats)

    # Historical turn 1 metadata stays IMMUTABLE (claude_code / claude-sonnet-4.5)
    thread = client.get("/api/research/office-addin/threads/word-doc-001").json()
    assistants = [t for t in thread["turns"] if t["role"] == "assistant"]
    assert len(assistants) == 2
    assert assistants[0]["harness_id"] == "claude_code"
    assert assistants[0]["model"] == "claude-sonnet-4.5"
    assert assistants[1]["harness_id"] == "codex"
    assert assistants[1]["model"] == "gpt-5.4"

    # Clear thread requires X-Research-User-Action: ?1
    assert client.delete("/api/research/office-addin/threads/word-doc-001").status_code == 403
    assert (
        client.delete(
            "/api/research/office-addin/threads/word-doc-001", headers=USER_ACTION
        ).status_code
        == 200
    )
    assert client.get("/api/research/office-addin/threads/word-doc-001").json()["turns"] == []

    # 3. Excel & PowerPoint hosts (restore default synthesizer)
    app.state.office_companion_executor = None
    s_excel = client.post(
        "/api/research/office-addin/stream",
        json={
            "host": "excel",
            "doc_key": "excel-book-001",
            "instruction": "核对资金流底稿数值并添加口径批注",
            "selection": {"location": "B2:C3"},
            "document_context": {
                "excel_sheet": {
                    "name": "资金流底稿",
                    "address": "B2:C3",
                    "values": [["沪深300ETF", 8.2], ["中证500ETF", 4.3]],
                }
            },
        },
    )
    excel_ops = next(d for n, d in _parse_sse(s_excel.text) if n == "operations")["operations"]
    assert {o["kind"] for o in excel_ops} == {"excel_set_values", "excel_add_note"}

    s_ppt = client.post(
        "/api/research/office-addin/stream",
        json={
            "host": "powerpoint",
            "doc_key": "ppt-deck-001",
            "instruction": "精炼本页标题要点",
            "document_context": {
                "ppt_slide": {
                    "slide_index": 2,
                    "shapes": [{"shape_id": "sp_2", "text": "宽基 ETF 资金持续净流入。"}],
                }
            },
        },
    )
    ppt_ops = next(d for n, d in _parse_sse(s_ppt.text) if n == "operations")["operations"]
    assert ppt_ops[0]["kind"] == "ppt_replace_text"
    assert ppt_ops[0]["slide_index"] == 2


def test_web_apply_operations_concurrency_and_finalized_lock(office_app):
    client = office_app.client
    created = client.post(
        "/api/research/report-runs/editor/create",
        json={
            "mode": "scratch",
            "title": "A4 在线修订测试",
            "period": "2026-W52",
            "sections": ["核心结论", "资金流向"],
        },
    ).json()
    run_id = created["id"]
    doc_before = client.get(f"/api/research/report-runs/{run_id}/editor/report.docx").json()
    rev1 = doc_before["revision"]
    target_obj = next(
        it for it in doc_before["items"] if it["kind"] == "text" and "撰写" in it["value"]
    )

    # Missing X-Research-User-Action -> 403
    assert (
        client.post(
            f"/api/research/report-runs/{run_id}/companion/apply-operations",
            json={
                "filename": "report.docx",
                "expected_revision": rev1,
                "operations": [
                    {
                        "op_id": "op_1",
                        "kind": "word_replace_paragraph",
                        "object_id": target_obj["id"],
                        "new_text": "经 A4 纸面内联修订接受后的正式正文。",
                    }
                ],
            },
        ).status_code
        == 403
    )

    # Apply replace + insert_after atomically
    applied = client.post(
        f"/api/research/report-runs/{run_id}/companion/apply-operations",
        headers=USER_ACTION,
        json={
            "filename": "report.docx",
            "expected_revision": rev1,
            "operations": [
                {
                    "op_id": "op_1",
                    "kind": "word_replace_paragraph",
                    "object_id": target_obj["id"],
                    "new_text": "经 A4 纸面内联修订接受后的正式正文。",
                },
                {
                    "op_id": "op_2",
                    "kind": "word_insert_after",
                    "object_id": target_obj["id"],
                    "new_text": "补充结论：机构资金延续净申购。",
                },
            ],
        },
    )
    assert applied.status_code == 200, applied.text
    rev2 = applied.json()["revision"]
    assert rev2 != rev1
    assert applied.json()["applied_op_ids"] == ["op_1", "op_2"]

    doc_after = client.get(f"/api/research/report-runs/{run_id}/editor/report.docx").json()
    all_text = "\n".join(it["value"] for it in doc_after["items"] if it["kind"] == "text")
    assert "经 A4 纸面内联修订接受后的正式正文。" in all_text
    assert "补充结论：机构资金延续净申购。" in all_text

    # Stale expected_revision -> 409
    stale = client.post(
        f"/api/research/report-runs/{run_id}/companion/apply-operations",
        headers=USER_ACTION,
        json={
            "filename": "report.docx",
            "expected_revision": rev1,
            "operations": [
                {
                    "op_id": "op_3",
                    "kind": "word_replace_paragraph",
                    "object_id": target_obj["id"],
                    "new_text": "旧版本冲突测试",
                }
            ],
        },
    )
    assert stale.status_code == 409

    # Finalized run -> 409 run_already_finalized
    with office_app.manager.catalog._exclusive():
        office_app.manager.catalog.data["runs"][run_id]["finalization_status"] = "finalized"
        office_app.manager.catalog._save()
    locked = client.post(
        f"/api/research/report-runs/{run_id}/companion/apply-operations",
        headers=USER_ACTION,
        json={
            "filename": "report.docx",
            "expected_revision": rev2,
            "operations": [
                {
                    "op_id": "op_4",
                    "kind": "word_replace_paragraph",
                    "object_id": target_obj["id"],
                    "new_text": "定稿锁定测试",
                }
            ],
        },
    )
    assert locked.status_code == 409
    assert locked.json()["error"]["code"] == "run_already_finalized"


def test_open_in_office_security_and_platform_guard(office_app, monkeypatch: pytest.MonkeyPatch):
    client = office_app.client
    app = office_app.app
    created = client.post(
        "/api/research/report-runs/editor/create",
        json={"mode": "scratch", "title": "唤起本地 Word 测试", "period": "2026-W52"},
    ).json()
    run_id = created["id"]

    launched_calls: list[tuple[str, Path]] = []
    app.state.office_app_launcher = lambda app_name, path: launched_calls.append((app_name, path))
    monkeypatch.setattr(sys, "platform", "darwin")

    # Missing user action header -> 403
    assert (
        client.post(f"/api/research/report-runs/{run_id}/open-in-office", json={}).status_code
        == 403
    )

    # Path traversal blocked -> 400
    bad = client.post(
        f"/api/research/report-runs/{run_id}/open-in-office",
        headers=USER_ACTION,
        json={"filename": "../secret.docx"},
    )
    assert bad.status_code == 400

    # Clean macOS launch
    ok = client.post(
        f"/api/research/report-runs/{run_id}/open-in-office",
        headers=USER_ACTION,
        json={"filename": "report.docx"},
    )
    assert ok.status_code == 200, ok.text
    assert ok.json() == {
        "ok": True,
        "app": "Microsoft Word",
        "filename": "report.docx",
        "launched": True,
    }
    assert len(launched_calls) == 1
    assert launched_calls[0][0] == "Microsoft Word"
    assert launched_calls[0][1].name == "report.docx"

    # Non-macOS returns clean 409 unsupported_platform
    monkeypatch.setattr(sys, "platform", "linux")
    non_mac = client.post(
        f"/api/research/report-runs/{run_id}/open-in-office",
        headers=USER_ACTION,
        json={"filename": "report.docx"},
    )
    assert non_mac.status_code == 409
    assert non_mac.json()["error"]["code"] == "unsupported_platform"


def test_office_addin_sideload_cli_isolated_tmp_home(tmp_path: Path):
    fake_home = tmp_path / "fake_user_home"
    fake_home.mkdir()

    st0 = sideload_cli.sideload_status(apps=["word", "excel", "powerpoint"], home=fake_home)
    assert st0["installed_count"] == 0

    res = sideload_cli.install_manifest(
        origin="https://mac-mini.example.ts.net:18088",
        apps=["word", "excel", "powerpoint"],
        home=fake_home,
    )
    assert res["ok"] is True
    assert len(res["installed"]) == 3
    for item in res["installed"]:
        xml_path = Path(item["path"])
        assert xml_path.is_file()
        root = ET.fromstring(xml_path.read_text(encoding="utf-8"))
        assert root.tag.endswith("OfficeApp")

    st1 = sideload_cli.sideload_status(apps=["word", "excel", "powerpoint"], home=fake_home)
    assert st1["installed_count"] == 3

    un = sideload_cli.uninstall_manifest(apps=["word", "excel", "powerpoint"], home=fake_home)
    assert all(r["removed"] for r in un["results"])
    assert (
        sideload_cli.sideload_status(apps=["word", "excel", "powerpoint"], home=fake_home)[
            "installed_count"
        ]
        == 0
    )


def test_docx_header_footer_extraction_via_editor_api(office_app):
    client = office_app.client
    created = client.post(
        "/api/research/report-runs/editor/create",
        json={"mode": "scratch", "title": "页眉页脚解析测试", "period": "2026-W52"},
    ).json()
    run_id = created["id"]

    # Build a real .docx containing headers, footers, duplicate/blank lines, tabs & field codes
    word_doc = docx.Document()
    section = word_doc.sections[0]
    header = section.header
    header.paragraphs[0].text = "兴业研究 · 宏观策略周报"
    header.add_paragraph("2026-W52\t内部研究资料")
    header.add_paragraph("兴业研究 · 宏观策略周报")
    header.add_paragraph("   ")

    footer = section.footer
    fp = footer.paragraphs[0]
    fp.text = "仅供机构投资者参考"
    # Inject a Word PAGE field instruction (<w:instrText>) to ensure field codes are never leaked
    w_ns = office_edits.W
    fld_run = etree.SubElement(fp._p, f"{{{w_ns}}}r")
    instr = etree.SubElement(fld_run, f"{{{w_ns}}}instrText")
    instr.text = " PAGE \\* MERGEFORMAT "

    word_doc.add_heading("核心结论", level=1)
    word_doc.add_paragraph("宏观经济延续温和修复。")

    buf = io.BytesIO()
    word_doc.save(buf)
    raw_docx = buf.getvalue()

    with office_app.manager.catalog._exclusive():
        row = office_app.manager.catalog.data["runs"][run_id]
        editor._save(office_app.manager, row, "report.docx", raw_docx, "upload")

    resp = client.get(f"/api/research/report-runs/{run_id}/editor/report.docx")
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["headers"] == ["兴业研究 · 宏观策略周报", "2026-W52 内部研究资料"]
    assert payload["footers"] == ["仅供机构投资者参考"]

    # Header/footer text must stay read-only and must not pollute editable body items
    item_values = [it["value"] for it in payload["items"]]
    assert "宏观经济延续温和修复。" in item_values
    assert "兴业研究 · 宏观策略周报" not in item_values
    assert "仅供机构投资者参考" not in item_values

    # Body writeback remains intact and preserves headers/footers untouched
    body_item = next(it for it in payload["items"] if it["value"] == "宏观经济延续温和修复。")
    applied = client.post(
        f"/api/research/report-runs/{run_id}/companion/apply-operations",
        headers=USER_ACTION,
        json={
            "filename": "report.docx",
            "expected_revision": payload["revision"],
            "operations": [
                {
                    "op_id": "op_hf_1",
                    "kind": "word_replace_paragraph",
                    "object_id": body_item["id"],
                    "new_text": "宏观经济延续温和修复，制造业景气边际改善。",
                }
            ],
        },
    )
    assert applied.status_code == 200, applied.text

    after = client.get(f"/api/research/report-runs/{run_id}/editor/report.docx").json()
    assert after["headers"] == ["兴业研究 · 宏观策略周报", "2026-W52 内部研究资料"]
    assert after["footers"] == ["仅供机构投资者参考"]
    assert any(it["value"] == "宏观经济延续温和修复，制造业景气边际改善。" for it in after["items"])

    # Non-.docx formats gracefully expose empty lists
    md_doc = office_edits.OfficeDocument("notes.md", b"# Heading\n\nBody paragraph.")
    assert md_doc.headers == []
    assert md_doc.footers == []


def test_office_companion_has_zero_reserved_log_kwargs_and_zero_forbidden_imports():
    reserved = {
        "name",
        "msg",
        "args",
        "levelname",
        "levelno",
        "pathname",
        "filename",
        "module",
        "exc_info",
        "exc_text",
        "stack_info",
        "lineno",
        "funcName",
        "created",
        "msecs",
        "relativeCreated",
        "thread",
        "threadName",
        "processName",
        "process",
        "message",
        "asctime",
    }
    for mod in (office_companion, office_edits, sideload_cli):
        path = Path(mod.__file__)
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith(("reporting", "research_engine", "data_layer"))
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith(("reporting", "research_engine", "data_layer"))
            elif (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "log"
            ):
                for kw in node.keywords:
                    assert kw.arg not in reserved, f"Reserved LogRecord kwarg {kw.arg} in {path}"


def test_r3_companion_model_override_reasoning_effort_and_slash_tokens(office_app):
    client = office_app.client
    app = office_app.app

    boot = client.get("/api/research/office-addin/bootstrap")
    assert boot.status_code == 200, boot.text
    harnesses = boot.json()["harnesses"]
    assert harnesses
    first = harnesses[0]
    assert "available_models" in first
    assert "default_reasoning_effort" in first
    assert "reasoning_levels" in first
    assert all(h["id"] not in {"builtin_dsh", "alphadesk_qa"} for h in harnesses)

    captured: dict = {}

    async def _capture_exec(ctx):
        captured.update(ctx)
        yield {"type": "delta", "text": "已按高思考档位完成口径核对。"}
        yield {
            "type": "operations",
            "operations": [
                {
                    "kind": "word_add_comment",
                    "target_index": 0,
                    "anchor_text": "本期净流入 12.5亿元",
                    "comment_text": "口径已核对一致",
                    "reason": "/核对口径",
                }
            ],
        }

    app.state.office_companion_executor = _capture_exec
    resp = client.post(
        "/api/research/office-addin/stream",
        json={
            "host": "web_preview",
            "doc_key": "r3-doc-001",
            "instruction": "请核对 @周报数据.xlsx 与 $600519.SH 口径",
            "harness_id": "claude_code",
            "model_override": "claude-opus-4.1",
            "reasoning_effort": "high",
            "slash_command": "/核对口径",
            "referenced_materials": [
                {"source_type": "session_file", "id": "周报数据.xlsx", "title": "周报数据.xlsx"}
            ],
            "referenced_tickers": [{"symbol": "600519.SH", "name": "贵州茅台"}],
            "selected_skills": ["data-reconciliation"],
        },
    )
    assert resp.status_code == 200, resp.text
    events = _parse_sse(resp.text)
    done_ev = next(d for name, d in events if name == "done")
    assert captured["model"] == "claude-opus-4.1"
    assert captured["model_override"] == "claude-opus-4.1"
    assert captured["reasoning_effort"] == "high"
    assert captured["slash_command"] == "/核对口径"
    assert captured["referenced_tickers"] == [{"symbol": "600519.SH", "name": "贵州茅台"}]
    assert captured["selected_skills"] == ["data-reconciliation"]
    assert done_ev["turn"]["model"] == "claude-opus-4.1"
    assert done_ev["turn"]["reasoning_effort"] == "high"

    # Offline deterministic slash commands (/生成摘要 & /合规自检)
    app.state.office_companion_executor = None
    summary_resp = client.post(
        "/api/research/office-addin/stream",
        json={
            "host": "web_preview",
            "doc_key": "r3-doc-002",
            "instruction": "/生成摘要",
            "slash_command": "/生成摘要",
            "reasoning_effort": "max",
        },
    )
    assert summary_resp.status_code == 200
    summary_ops = next(d for n, d in _parse_sse(summary_resp.text) if n == "operations")[
        "operations"
    ]
    assert any(op["kind"] == "word_insert_after" for op in summary_ops)

    # Invalid reasoning_effort rejected cleanly with 422
    bad = client.post(
        "/api/research/office-addin/stream",
        json={
            "host": "web_preview",
            "doc_key": "r3-doc-003",
            "instruction": "润色",
            "reasoning_effort": "ultra_turbo",
        },
    )
    assert bad.status_code == 422


def test_r3_agent_executors_pass_model_override_and_reasoning_effort(
    monkeypatch: pytest.MonkeyPatch,
):
    from app.research_web.report_workflows import agent_executors

    assert agent_executors.normalize_reasoning_effort("HIGH") == "high"
    with pytest.raises(WorkflowError) as exc_info:
        agent_executors.normalize_reasoning_effort("bogus")
    assert exc_info.value.status == 422

    recorded_calls: list[tuple[list[str], dict[str, str]]] = []

    class _FakeProc:
        returncode = 0

        def communicate(self, input=None, timeout=None):
            return "润色后的正文", ""

    def _fake_popen(argv, **kwargs):
        recorded_calls.append((list(argv), dict(kwargs.get("env") or {})))
        return _FakeProc()

    monkeypatch.setattr(agent_executors, "resolve_executable", lambda cmd: f"/usr/local/bin/{cmd}")
    monkeypatch.setattr(agent_executors.subprocess, "Popen", _fake_popen)

    out_claude, _ = agent_executors._run_local_cli(
        "job-claude",
        {
            "id": "claude_code",
            "command": "claude",
            "model_flag": "--model",
            "args": ["-p", "{prompt}"],
        },
        "请润色",
        "claude-opus-4.1",
        "max",
    )
    assert out_claude == "润色后的正文"
    claude_argv, claude_env = recorded_calls[0]
    assert "--model" in claude_argv and "claude-opus-4.1" in claude_argv
    assert "--effort" in claude_argv and "max" in claude_argv
    assert claude_env["RWB_FINGPT_REASONING_EFFORT"] == "max"
    assert claude_env["RWB_REPORT_REASONING_EFFORT"] == "max"

    out_codex, _ = agent_executors._run_local_cli(
        "job-codex",
        {"id": "codex", "command": "codex", "model_flag": "--model", "args": ["exec", "{prompt}"]},
        "请核数",
        "gpt-5.4",
        "high",
    )
    assert out_codex == "润色后的正文"
    codex_argv, _ = recorded_calls[1]
    assert "-c" in codex_argv
    assert 'model_reasoning_effort="high"' in codex_argv


def test_r3_fingpt_one_click_handoff_preserves_chart_json_xlsx_and_studio_url(
    office_app, tmp_path: Path
):
    import base64

    import openpyxl

    from app.research_web.report_workflows import draft_handoff

    client = office_app.client
    app = office_app.app
    service = office_app.service

    # Wire a mock FinGPT session workspace containing a .chart.json and .xlsx file
    session_id = "fg-sess-r3-001"
    session_dir = tmp_path / "fingpt_sessions" / session_id
    artifacts_dir = session_dir / "workspace" / "artifacts"
    artifacts_dir.mkdir(parents=True, exist_ok=True)
    chart_payload = {
        "version": 2,
        "type": "line",
        "title": "宽基 ETF 资金净流入",
        "x_axis": {"categories": ["W1", "W2", "W3"]},
        "series": [{"name": "沪深300ETF", "data": [10.2, 14.5, 18.8]}],
    }
    (artifacts_dir / "etf_flow.chart.json").write_text(
        json.dumps(chart_payload, ensure_ascii=False), encoding="utf-8"
    )
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "资金汇总"
    ws.append(["标的", "净流入(亿元)"])
    ws.append(["沪深300ETF", 18.8])
    ws2 = wb.create_sheet("行业分布")
    ws2.append(["行业", "权重%"])
    ws2.append(["电子", 14.2])
    xlsx_buf = io.BytesIO()
    wb.save(xlsx_buf)
    xlsx_bytes = xlsx_buf.getvalue()
    (artifacts_dir / "weekly_data.xlsx").write_bytes(xlsx_bytes)

    service.fingpt_harness = NS(
        store=NS(directory=lambda sid: session_dir if sid == session_id else tmp_path / "missing")
    )
    app.state.report_principal_resolver = lambda _req: draft_handoff.PrincipalContext(
        principal_id="primary-owner",
        is_admin=True,
        is_primary=True,
        auth_source="test",
    )

    resp = client.post(
        "/api/research/report-runs/handoffs/drafts",
        headers={**USER_ACTION, "Idempotency-Key": "req-fingpt-r3-001"},
        json={
            "source_kind": "fingpt_session",
            "source_run_id": session_id,
            "source_version": "turn_42",
            "source_title": "宽基 ETF 资金流深度研究",
            "title": "宽基 ETF 资金流深度研究",
            "summary": "沪深300ETF 近三周资金持续净流入。",
            "markdown": "# 核心结论\n\n沪深300ETF 近三周累计净流入 43.5 亿元。",
            "evidence_refs": [
                {
                    "evidence_id": "dh_1",
                    "origin_kind": "datahub_capture",
                    "capture_ref": "capture:etf_flow_2026w52",
                    "label": "DataHub ETF 资金流",
                }
            ],
            "attachments": [
                {
                    "filename": "inline_chart.chart.json",
                    "kind": "chart_json",
                    "content_text": json.dumps(chart_payload, ensure_ascii=False),
                },
                {
                    "filename": "inline_sheet.xlsx",
                    "kind": "excel",
                    "content_base64": base64.b64encode(xlsx_bytes).decode("ascii"),
                },
            ],
            "auto_attach_session_artifacts": True,
        },
    )
    assert resp.status_code == 201, resp.text
    body = resp.json()
    wf_id = body["workflow_id"]
    run_id = body["run_id"]
    assert body["editor_url"] == f"#/reports?run={run_id}&workflow={wf_id}"
    assert body["studio_url"] == f"#/reports/{wf_id}?tab=production&view=edit&run={run_id}"
    assert body["approved"] is False
    assert body["sent"] is False
    assert body["auto_delivery_triggered"] is False

    att_names = {item["filename"] for item in body["attached_artifacts"]}
    assert {
        "inline_chart.chart.json",
        "inline_sheet.xlsx",
        "etf_flow.chart.json",
        "weekly_data.xlsx",
    }.issubset(att_names)

    # Verify attached .chart.json and .xlsx are real run artifacts readable via artifact route
    chart_art = client.get(f"/api/research/report-runs/{run_id}/artifacts/etf_flow.chart.json")
    assert chart_art.status_code == 200
    assert chart_art.json()["title"] == "宽基 ETF 资金净流入"

    xlsx_art = client.get(f"/api/research/report-runs/{run_id}/editor/weekly_data.xlsx")
    assert xlsx_art.status_code == 200
    groups = {it["group"] for it in xlsx_art.json()["items"]}
    assert {"资金汇总", "行业分布"}.issubset(groups)

    # Idempotent replay returns same draft, studio_url, and attached_artifacts
    replay = client.post(
        "/api/research/report-runs/handoffs/drafts",
        headers={**USER_ACTION, "Idempotency-Key": "req-fingpt-r3-001"},
        json={
            "source_kind": "fingpt_session",
            "source_run_id": session_id,
            "source_version": "turn_42",
            "source_title": "宽基 ETF 资金流深度研究",
            "title": "宽基 ETF 资金流深度研究",
            "summary": "沪深300ETF 近三周资金持续净流入。",
            "markdown": "# 核心结论\n\n沪深300ETF 近三周累计净流入 43.5 亿元。",
            "evidence_refs": [
                {
                    "evidence_id": "dh_1",
                    "origin_kind": "datahub_capture",
                    "capture_ref": "capture:etf_flow_2026w52",
                    "label": "DataHub ETF 资金流",
                }
            ],
            "attachments": [
                {
                    "filename": "inline_chart.chart.json",
                    "kind": "chart_json",
                    "content_text": json.dumps(chart_payload, ensure_ascii=False),
                },
                {
                    "filename": "inline_sheet.xlsx",
                    "kind": "excel",
                    "content_base64": base64.b64encode(xlsx_bytes).decode("ascii"),
                },
            ],
            "auto_attach_session_artifacts": True,
        },
    )
    assert replay.status_code == 200
    assert replay.json()["run_id"] == run_id
    assert replay.json()["idempotent_replay"] is True
    assert replay.json()["studio_url"] == body["studio_url"]

    # Reject invalid .chart.json attachment
    bad_chart = client.post(
        "/api/research/report-runs/handoffs/drafts",
        headers={**USER_ACTION, "Idempotency-Key": "req-fingpt-r3-bad-chart"},
        json={
            "source_kind": "fingpt_session",
            "source_run_id": session_id,
            "summary": "测试非法图表",
            "attachments": [
                {
                    "filename": "broken.chart.json",
                    "kind": "chart_json",
                    "content_text": "{not-json",
                }
            ],
        },
    )
    assert bad_chart.status_code == 422


def test_live_harness_bridge_english_slash_commands_and_honest_unavailable(
    office_app, monkeypatch: pytest.MonkeyPatch
):
    client = office_app.client
    app = office_app.app
    app.state.office_companion_executor = None
    app.state.office_companion_allow_live_in_tests = True
    try:
        captured: dict = {}

        def _fake_resolve(_request, harness_id):
            return (
                {
                    "id": harness_id or "codex",
                    "name": "Codex CLI",
                    "kind": "local_cli",
                    "model": "ds/flash-fast",
                    "available": True,
                },
                {},
                "",
            )

        def _fake_exec(**kwargs):
            captured.update(kwargs)
            payload = {
                "reply": "已按买方投研口径润色第 1 段，保留 12.5亿元 与 18.4% 原始数值。",
                "operations": [
                    {
                        "kind": "word_replace_paragraph",
                        "target_index": 0,
                        "original_text": "本期全市场股票型 ETF 净流入 12.5亿元，同比增速 18.4%。",
                        "new_text": "本期全市场股票型 ETF 录得净流入 12.5亿元，同比增长 18.4%，资金配置意愿显著增强。",
                        "reason": "提升买方研报表达密度",
                    }
                ],
            }
            return f"```json\n{json.dumps(payload, ensure_ascii=False)}\n```", ""

        monkeypatch.setattr(office_companion, "_resolve_live_harness_profile", _fake_resolve)
        monkeypatch.setattr(office_companion, "_execute_live_harness_sync", _fake_exec)

        resp = client.post(
            "/api/research/office-addin/stream",
            json={
                "host": "web_preview",
                "doc_key": "live-bridge-001",
                "instruction": "/polish 润色第 1 段",
                "slash_command": "/polish",
                "harness_id": "codex",
                "model_override": "ds/flash-fast",
                "reasoning_effort": "high",
                "selection": {
                    "text": "本期全市场股票型 ETF 净流入 12.5亿元，同比增速 18.4%。",
                    "paragraph_index": 0,
                },
                "document_context": {
                    "title": "ETF 周报",
                    "paragraphs": [
                        {
                            "index": 0,
                            "text": "本期全市场股票型 ETF 净流入 12.5亿元，同比增速 18.4%。",
                        }
                    ],
                },
            },
        )
        assert resp.status_code == 200, resp.text
        events = _parse_sse(resp.text)
        op_ev = next(d for n, d in events if n == "operations")
        assert op_ev["numeric_check"]["status"] == "consistent"
        assert len(op_ev["operations"]) == 1
        assert op_ev["operations"][0]["kind"] == "word_replace_paragraph"
        assert op_ev["operations"][0]["use_track_changes"] is True
        assert "/polish" in captured["prompt"]
        assert captured["model_override"] == "ds/flash-fast"
        assert captured["reasoning_effort"] == "high"

        # Honest unavailable error (never silently fall back to fake stub in live mode)
        monkeypatch.setattr(
            office_companion,
            "_resolve_live_harness_profile",
            lambda _req, _hid: (None, {}, "外置底座当前未就绪"),
        )
        err_resp = client.post(
            "/api/research/office-addin/stream",
            json={
                "host": "web_preview",
                "doc_key": "live-bridge-002",
                "instruction": "/summary",
                "slash_command": "/summary",
                "harness_id": "codex",
            },
        )
        assert err_resp.status_code == 200
        err_events = _parse_sse(err_resp.text)
        assert any(n == "error" and "未就绪" in str(d.get("message") or "") for n, d in err_events)
    finally:
        app.state.office_companion_allow_live_in_tests = False


def test_companion_partial_json_unicode_and_ppt_replace_normalization():
    # Unicode escape decoding (including truncated trailing \u sequence in partial stream)
    partial = '{"reply": "\\u4e2d\\u6587\\n\\u6d4b\\u8bd5\\u4e'
    assert office_companion._extract_partial_json_reply(partial) == "中文\n测试"
    complete = '{"reply": "\\u5df2\\u5b8c\\u6210\\r\\n\\u6da6\\u8272", "operations": []}'
    assert office_companion._extract_partial_json_reply(complete) == "已完成\r\n润色"

    # ppt_replace_text normalization resolves object_id, scrubs text, and populates diff_segments
    raw = json.dumps(
        {
            "reply": "已优化幻灯片表述。",
            "operations": [
                {
                    "kind": "ppt_replace_text",
                    "target_index": 0,
                    "new_text": "全市场股票型 ETF 本周净流入 12.5 亿元，同比增 18.4%。",
                    "reason": "精简标题",
                }
            ],
        },
        ensure_ascii=False,
    )
    reply, ops = office_companion._parse_companion_llm_output(
        raw,
        run_paragraphs=[
            {
                "index": 0,
                "object_id": "ppt/slides/slide1.xml:shape2",
                "text": "股票型 ETF 净流入 12.5 亿元。",
            }
        ],
        document_context=None,
        selection=None,
    )
    assert reply == "已优化幻灯片表述。"
    assert len(ops) == 1
    assert ops[0]["kind"] == "ppt_replace_text"
    assert ops[0]["object_id"] == "ppt/slides/slide1.xml:shape2"
    assert ops[0]["original_text"] == "股票型 ETF 净流入 12.5 亿元。"
    assert ops[0]["diff_segments"]
