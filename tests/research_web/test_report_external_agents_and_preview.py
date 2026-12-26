"""End-to-end tests for pluggable external agents and LibreOffice PDF/page preview."""

from __future__ import annotations

import asyncio
import shutil
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.research_web.main import create_app
from app.research_web.report_workflows.document_preview import find_soffice
from app.research_web.service import ResearchService
from app.research_web.store import Store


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


@pytest.fixture(autouse=True)
def _isolated_keyring(monkeypatch):
    import keyring

    values: dict[tuple[str, str], str] = {}
    monkeypatch.setitem(sys.modules, "xlwings", None)
    monkeypatch.delenv("RESEARCH_CREDENTIAL_HOME", raising=False)
    monkeypatch.setattr(keyring, "get_password", lambda s, a: values.get((s, a)))
    monkeypatch.setattr(keyring, "set_password", lambda s, a, v: values.__setitem__((s, a), v))
    monkeypatch.setattr(keyring, "delete_password", lambda s, a: values.pop((s, a), None))


def _make_client(tmp_path: Path) -> TestClient:
    service = ResearchService(_NativeStub(), Store(tmp_path / "state"))
    return TestClient(create_app(service))


def test_external_agents_registry_probe_execute_and_apply_docx(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        # 1. Built-in CLI presets are listed without vendor lock-in
        res = client.get("/api/research/report-agents")
        assert res.status_code == 200, res.text
        listing = res.json()
        ids = {item["id"] for item in listing["items"]}
        assert {
            "builtin-claude",
            "builtin-codex",
            "builtin-opencode",
            "builtin-openclaw",
            "builtin-agy",
            "builtin-hermes",
            "builtin-workbuddy",
            "builtin-claude-desktop",
            "builtin-ollama",
        }.issubset(ids)

        # 2. Register a real custom local CLI agent using current Python executable
        agent_script = tmp_path / "mock_cli_agent.py"
        agent_script.write_text(
            "import sys\n"
            "prompt = sys.stdin.read() if len(sys.argv) < 2 else sys.argv[1]\n"
            "assert '润色' in prompt or len(prompt) > 0\n"
            "print('经外部自定义 Agent 润色后的机构口径结论：2026年Q4核心增速保持稳健。')\n",
            encoding="utf-8",
        )
        save_res = client.post(
            "/api/research/report-agents",
            json={
                "name": "自定义 Python Agent",
                "kind": "local_cli",
                "description": "测试任意自定义外部 CLI 接入",
                "command": sys.executable,
                "args": [str(agent_script), "{prompt}"],
                "input_mode": "arg",
                "timeout_seconds": 30,
                "set_default": True,
            },
        )
        assert save_res.status_code == 201, save_res.text
        saved = save_res.json()
        custom_id = saved["agent"]["id"]
        assert saved["agent"]["available"] is True
        assert saved["default_agent_id"] == custom_id

        # 3. Also register an OpenAI-compatible agent (secret must never be echoed back)
        oai_res = client.post(
            "/api/research/report-agents",
            json={
                "name": "自定义 OpenAI 兼容模型",
                "kind": "openai_compatible",
                "base_url": "https://api.example.com/v1",
                "model": "gpt-4.1",
                "api_key": "sk-secret-do-not-leak",
            },
        )
        assert oai_res.status_code == 201, oai_res.text
        oai_agent = oai_res.json()["agent"]
        assert oai_agent["has_secret"] is True
        assert "sk-secret-do-not-leak" not in oai_res.text

        # 4. Probe custom CLI executable
        probe_res = client.post(f"/api/research/report-agents/{custom_id}/probe")
        assert probe_res.status_code == 200, probe_res.text
        assert probe_res.json()["available"] is True

        # 5. Create a real scratch .docx report run
        create_res = client.post(
            "/api/research/report-runs/editor/create",
            json={
                "mode": "scratch",
                "title": "宏观策略周报",
                "period": "2026-W51",
                "sections": ["核心结论", "风险提示"],
            },
        )
        assert create_res.status_code == 201, create_res.text
        run = create_res.json()
        run_id = run["id"]

        # Switch default agent specifically for this workflow
        wf_def = client.post(
            "/api/research/report-agents/default",
            json={"agent_id": custom_id, "workflow_id": run["workflow"]},
        )
        assert wf_def.status_code == 200
        assert wf_def.json()["workflow_default_agent_id"] == custom_id

        # Read draft .docx items and pick a body paragraph
        doc_res = client.get(f"/api/research/report-runs/{run_id}/editor/report.docx")
        assert doc_res.status_code == 200, doc_res.text
        doc_data = doc_res.json()
        text_items = [
            it for it in doc_data["items"] if it["kind"] == "text" and it["value"].strip()
        ]
        assert text_items
        target_item = text_items[-1]

        # 6. Execute real custom CLI agent on target paragraph
        exec_res = client.post(
            f"/api/research/report-runs/{run_id}/agent-execute",
            json={
                "agent_id": custom_id,
                "filename": "report.docx",
                "revision": doc_data["revision"],
                "task_kind": "rewrite_object",
                "object_id": target_item["id"],
                "instruction": "请按机构研报风格润色本段",
                "preserve_numbers": False,
                "wait_seconds": 10.0,
            },
        )
        assert exec_res.status_code == 201, exec_res.text
        job = exec_res.json()
        assert job["status"] == "completed", job
        assert "经外部自定义 Agent 润色后的机构口径结论" in job["proposed_text"]
        assert job["diff"]["changed"] is True

        # 7. Apply result directly back to real .docx
        apply_res = client.post(
            f"/api/research/report-agent-jobs/{job['job_id']}/apply",
            json={"revision": doc_data["revision"], "preserve_numbers": False},
        )
        assert apply_res.status_code == 200, apply_res.text
        applied = apply_res.json()
        assert applied["job"]["applied"] is True
        assert applied["revision"] != doc_data["revision"]

        # Verify updated paragraph persisted in .docx
        after_doc = client.get(f"/api/research/report-runs/{run_id}/editor/report.docx").json()
        updated_item = next(it for it in after_doc["items"] if it["id"] == target_item["id"])
        assert "经外部自定义 Agent 润色后的机构口径结论" in updated_item["value"]

        # 8. Delete custom agents & verify builtin protection
        del_builtin = client.delete("/api/research/report-agents/builtin-claude")
        assert del_builtin.status_code == 409
        del_custom = client.delete(f"/api/research/report-agents/{custom_id}")
        assert del_custom.status_code == 200
        assert all(it["id"] != custom_id for it in del_custom.json()["items"])


def test_document_preview_libreoffice_pdf_and_pages(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        create_res = client.post(
            "/api/research/report-runs/editor/create",
            json={
                "mode": "scratch",
                "title": "PDF预览验证周报",
                "period": "2026-W51",
                "sections": ["核心结论", "数据跟踪"],
            },
        )
        assert create_res.status_code == 201
        run_id = create_res.json()["id"]

        status_res = client.get(
            f"/api/research/report-runs/{run_id}/editor/report.docx/preview-status"
        )
        assert status_res.status_code == 200
        status_data = status_res.json()
        assert "available" in status_data

        if not find_soffice():
            pytest.skip("LibreOffice (soffice) not installed on this host")

        render_res = client.post(
            f"/api/research/report-runs/{run_id}/editor/report.docx/preview-render"
        )
        assert render_res.status_code == 200, render_res.text
        rendered = render_res.json()
        assert rendered["pdf_ready"] is True

        pdf_res = client.get(f"/api/research/report-runs/{run_id}/editor/report.docx/preview.pdf")
        assert pdf_res.status_code == 200
        assert pdf_res.content.startswith(b"%PDF-")

        if shutil.which("pdftoppm") or Path("/opt/homebrew/bin/pdftoppm").is_file():
            assert rendered["page_count"] >= 1
            page_res = client.get(
                f"/api/research/report-runs/{run_id}/editor/report.docx/preview-pages/1"
            )
            assert page_res.status_code == 200
            assert page_res.content.startswith(b"\x89PNG")


def test_attach_existing_markdown_run_edit_and_preview(tmp_path: Path) -> None:
    with _make_client(tmp_path) as client:
        # 1. Create and publish a standard fixed-report workflow (v1)
        wf_res = client.post(
            "/api/research/report-workflows/quick-create",
            json={
                "workflow_id": "etf-weekly-md-test",
                "name": "ETF 周度资金观察",
                "description": "验证已有固定报告直接进入文档工作室",
                "delivery_formats": ["md"],
                "instructions": "输出周度 ETF 资金观察",
                "publish": True,
            },
        )
        assert wf_res.status_code == 201, wf_res.text

        # 2. Dispatch a fixed-report run and upload a Markdown report artifact
        disp_res = client.post(
            "/api/research/report-workflows/etf-weekly-md-test/dispatch",
            json={"period_label": "2026-W50"},
        )
        assert disp_res.status_code == 201, disp_res.text
        run_id = disp_res.json()["run"]["id"]

        md_body = (
            "# ETF 周度资金与配置观察（2026-W50）\n\n"
            "## 一、核心结论\n\n"
            "本周宽基 ETF 净流入 128 亿元，风格向大盘蓝筹收敛。\n\n"
            "## 二、重点宽基申赎\n\n"
            "| 标的 | 本周净流入（亿元） |\n"
            "| --- | --- |\n"
            "| 沪深300ETF | +68.4 |\n"
            "| 创业板50ETF | +24.1 |\n"
        )
        up_res = client.post(
            f"/api/research/report-runs/{run_id}/artifacts",
            files={"file": ("etf-weekly-2026-W50.md", md_body.encode("utf-8"), "text/markdown")},
            data={"mark_ready_for_review": "true"},
        )
        assert up_res.status_code == 201, up_res.text

        # 3. Periods listing marks the existing run as editable
        periods_res = client.get("/api/research/report-runs/editor/periods")
        assert periods_res.status_code == 200
        item = next(r for r in periods_res.json()["items"] if r["id"] == run_id)
        assert item["editable"] is True
        assert item["editor"] is None

        # 4. Opening the run attaches editor state without mutating review status
        open_res = client.post(f"/api/research/report-runs/{run_id}/editor/open")
        assert open_res.status_code == 200, open_res.text
        opened = open_res.json()
        assert opened["status"] == "awaiting_review"
        assert "etf-weekly-2026-W50.md" in opened["editor"]["versions"]

        # 5. Read parsed blocks and edit a paragraph directly
        doc_res = client.get(f"/api/research/report-runs/{run_id}/editor/etf-weekly-2026-W50.md")
        assert doc_res.status_code == 200, doc_res.text
        doc_data = doc_res.json()
        para = next(it for it in doc_data["items"] if "128 亿元" in it["value"])
        patch_res = client.patch(
            f"/api/research/report-runs/{run_id}/editor/etf-weekly-2026-W50.md",
            json={
                "revision": doc_data["revision"],
                "origin": "web",
                "edits": [
                    {
                        "id": para["id"],
                        "value": "本周宽基 ETF 净流入 135 亿元，资金继续向核心资产集中。",
                    }
                ],
            },
        )
        assert patch_res.status_code == 200, patch_res.text

        after_doc = client.get(
            f"/api/research/report-runs/{run_id}/editor/etf-weekly-2026-W50.md"
        ).json()
        assert after_doc["revision"] != doc_data["revision"]
        assert any("135 亿元" in it["value"] for it in after_doc["items"])

        # 6. Verify LibreOffice renders the Markdown report to a valid PDF
        if find_soffice():
            render_res = client.post(
                f"/api/research/report-runs/{run_id}/editor/etf-weekly-2026-W50.md/preview-render"
            )
            assert render_res.status_code == 200, render_res.text
            assert render_res.json()["pdf_ready"] is True
            pdf_res = client.get(
                f"/api/research/report-runs/{run_id}/editor/etf-weekly-2026-W50.md/preview.pdf"
            )
            assert pdf_res.status_code == 200
            assert pdf_res.content.startswith(b"%PDF-")

        # 7. Even a newly dispatched run with zero uploaded artifacts can open via outline/template fallback
        disp2 = client.post(
            "/api/research/report-workflows/etf-weekly-md-test/dispatch",
            json={"period_label": "2026-W51"},
        )
        assert disp2.status_code == 201, disp2.text
        run2_id = disp2.json()["run"]["id"]
        open2 = client.post(f"/api/research/report-runs/{run2_id}/editor/open")
        assert open2.status_code == 200, open2.text
        assert open2.json()["status"] == "dispatched"
        assert "report.docx" in open2.json()["editor"]["versions"]


def _build_embedded_chart_docx_bytes() -> bytes:
    """Create a valid `.docx` containing a native OOXML chart + embedded `.xlsx` workbook."""
    import io
    from zipfile import ZIP_DEFLATED, ZipFile

    import openpyxl
    from docx import Document as DocxDocument

    doc = DocxDocument()
    doc.add_heading("华安 ETF 周报（内嵌图表测试）", level=1)
    doc.add_paragraph("保留段落：{{etf_flow_summary}}")
    doc.add_paragraph("无关兄弟段落：保持原样不得变动。")
    docx_buf = io.BytesIO()
    doc.save(docx_buf)

    wb = openpyxl.Workbook()
    ws = wb.active
    assert ws is not None
    ws.title = "Sheet1"
    ws["A1"] = "指数"
    ws["B1"] = "周涨跌幅"
    ws["A2"], ws["B2"] = "沪深300", 1.2
    ws["A3"], ws["B3"] = "创业板50", 2.4
    ws["A4"], ws["B4"] = "中证500", -0.5
    xlsx_buf = io.BytesIO()
    wb.save(xlsx_buf)

    chart_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<c:chartSpace xmlns:c="http://schemas.openxmlformats.org/drawingml/2006/chart" '
        'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<c:chart>"
        "<c:title><c:tx><c:rich><a:bodyPr/><a:lstStyle/>"
        "<a:p><a:r><a:t>主要指数周涨跌幅</a:t></a:r></a:p>"
        "</c:rich></c:tx></c:title>"
        "<c:plotArea><c:barChart><c:ser>"
        '<c:idx val="0"/><c:order val="0"/>'
        "<c:tx><c:strRef><c:f>Sheet1!$B$1</c:f>"
        '<c:strCache><c:ptCount val="1"/><c:pt idx="0"><c:v>周涨跌幅</c:v></c:pt></c:strCache>'
        "</c:strRef></c:tx>"
        "<c:cat><c:strRef><c:f>Sheet1!$A$2:$A$4</c:f>"
        '<c:strCache><c:ptCount val="3"/>'
        '<c:pt idx="0"><c:v>沪深300</c:v></c:pt>'
        '<c:pt idx="1"><c:v>创业板50</c:v></c:pt>'
        '<c:pt idx="2"><c:v>中证500</c:v></c:pt>'
        "</c:strCache></c:strRef></c:cat>"
        "<c:val><c:numRef><c:f>Sheet1!$B$2:$B$4</c:f>"
        '<c:numCache><c:ptCount val="3"/>'
        '<c:pt idx="0"><c:v>1.2</c:v></c:pt>'
        '<c:pt idx="1"><c:v>2.4</c:v></c:pt>'
        '<c:pt idx="2"><c:v>-0.5</c:v></c:pt>'
        "</c:numCache></c:numRef></c:val>"
        "</c:ser></c:barChart></c:plotArea>"
        "</c:chart>"
        '<c:externalData r:id="rId1"/>'
        "</c:chartSpace>"
    ).encode()

    chart_rels = (
        b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        b'<Relationship Id="rId1" '
        b'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/package" '
        b'Target="../embeddings/Microsoft_Excel_Worksheet1.xlsx"/>'
        b"</Relationships>"
    )

    out = io.BytesIO()
    with (
        ZipFile(io.BytesIO(docx_buf.getvalue()), "r") as zin,
        ZipFile(out, "w", compression=ZIP_DEFLATED) as zout,
    ):
        for info in zin.infolist():
            zout.writestr(info, zin.read(info.filename))
        zout.writestr("word/charts/chart1.xml", chart_xml)
        zout.writestr("word/charts/_rels/chart1.xml.rels", chart_rels)
        zout.writestr("word/embeddings/Microsoft_Excel_Worksheet1.xlsx", xlsx_buf.getvalue())
    return out.getvalue()


def test_r2_placeholder_rules_and_single_slot_rerun_docx_pptx_md(tmp_path: Path) -> None:
    from app.research_web.report_workflows.template_packages import _build_starter_pptx

    headers = {"X-Research-User-Action": "?1"}
    with _make_client(tmp_path) as client:
        # Register a local CLI external harness for single-slot rerun
        agent_script = tmp_path / "slot_rerun_agent.py"
        agent_script.write_text(
            "import sys\n"
            "prompt = sys.argv[1] if len(sys.argv) > 1 else sys.stdin.read()\n"
            "if 'FORBID_TRIGGER' in prompt:\n"
            "    print('本产品稳赚不赔，建议买入。')\n"
            "else:\n"
            "    print('本周宽基ETF资金净流入142.8亿元，大盘价值风格占优。')\n",
            encoding="utf-8",
        )
        reg = client.post(
            "/api/research/report-agents",
            json={
                "name": "R2 单节重跑 Harness",
                "kind": "local_cli",
                "command": sys.executable,
                "args": [str(agent_script), "{prompt}"],
                "input_mode": "arg",
                "timeout_seconds": 30,
                "set_default": True,
            },
        )
        assert reg.status_code == 201, reg.text
        agent_id = reg.json()["agent"]["id"]

        # 1) DOCX with inline {{etf_flow_summary}} placeholder
        docx_raw = _build_embedded_chart_docx_bytes()
        up_docx = client.post(
            "/api/research/report-runs/editor/upload",
            files={
                "file": (
                    "weekly.docx",
                    docx_raw,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
            data={"period": "2026-W52", "title": "华安ETF周报"},
        )
        assert up_docx.status_code == 201, up_docx.text
        docx_run_id = up_docx.json()["id"]

        ph_list = client.get(f"/api/research/report-runs/{docx_run_id}/placeholders")
        assert ph_list.status_code == 200, ph_list.text
        ph_data = ph_list.json()
        assert ph_data["format"] == "docx"
        target_slot = next(
            s for s in ph_data["slots"] if s.get("placeholder_key") == "etf_flow_summary"
        )
        slot_id = target_slot["slot_id"]

        # Missing X-Research-User-Action must be rejected with 403
        no_hdr = client.put(
            f"/api/research/report-runs/{docx_run_id}/placeholders/{slot_id}",
            json={"prompt": "更新资金流向", "keywords": ["ETF", "净流入"]},
        )
        assert no_hdr.status_code == 403

        # Save rich JSON rule config for this placeholder
        rule_put = client.put(
            f"/api/research/report-runs/{docx_run_id}/placeholders/{slot_id}",
            headers=headers,
            json={
                "slot_id": slot_id,
                "label": "{{etf_flow_summary}}",
                "section": target_slot["section"],
                "object_id": target_slot["object_id"],
                "placeholder_key": "etf_flow_summary",
                "replace_mode": "token",
                "prompt": "用机构买方口吻总结本周宽基 ETF 申赎情况",
                "keywords": ["宽基ETF", "资金净流入", "沪深300"],
                "knowledge_scope": {
                    "mode": "selected",
                    "kb_ids": ["kb-etf"],
                    "time_window_days": 14,
                },
                "rag_config": {"enabled": True, "top_k": 6, "chunk_size": 600, "hybrid_alpha": 0.6},
                "rerank": {"enabled": True, "model": "bge-reranker", "top_n": 3},
                "semantic_filter": {
                    "enabled": True,
                    "min_score": 0.72,
                    "include_topics": ["ETF资金"],
                    "exclude_topics": ["个股公告"],
                },
                "data_bindings": [
                    {"kind": "datahub", "metric_key": "etf_net_flow", "label": "宽基ETF净流入"}
                ],
                "constraints": {
                    "min_chars": 10,
                    "max_chars": 120,
                    "preserve_numbers": False,
                    "forbidden_terms": ["稳赚不赔"],
                    "tone": "买方严谨",
                },
            },
        )
        assert rule_put.status_code == 200, rule_put.text

        # Forbidden term constraint must block auto_apply
        blocked_res = client.post(
            f"/api/research/report-runs/{docx_run_id}/placeholders/{slot_id}/rerun",
            headers=headers,
            json={
                "mode": "agent",
                "agent_id": agent_id,
                "extra_instruction": "FORBID_TRIGGER",
                "auto_apply": True,
            },
        )
        assert blocked_res.status_code == 422
        assert blocked_res.json()["error"]["code"] == "slot_constraint_blocked"

        # Valid single-slot rerun with auto_apply replaces ONLY the placeholder token
        rerun_res = client.post(
            f"/api/research/report-runs/{docx_run_id}/placeholders/{slot_id}/rerun",
            headers=headers,
            json={
                "mode": "agent",
                "agent_id": agent_id,
                "reasoning_effort": "medium",
                "auto_apply": True,
            },
        )
        assert rerun_res.status_code == 200, rerun_res.text
        rerun_data = rerun_res.json()
        assert rerun_data["applied"] is True
        assert rerun_data["constraint_checks"]["passed"] is True
        assert rerun_data["updated_paragraph"].startswith(
            "保留段落：本周宽基ETF资金净流入142.8亿元"
        )

        after_docx = client.get(
            f"/api/research/report-runs/{docx_run_id}/editor/weekly.docx"
        ).json()
        texts = [it["value"] for it in after_docx["items"] if it["kind"] == "text"]
        assert any("142.8亿元" in t for t in texts)
        assert any("无关兄弟段落：保持原样不得变动。" == t for t in texts)

        # 2) PPTX single-slot rerun
        pptx_raw = _build_starter_pptx("华安ETF投资风向标", ["核心观点", "行业资金"])
        up_pptx = client.post(
            "/api/research/report-runs/editor/upload",
            files={
                "file": (
                    "windvane.pptx",
                    pptx_raw,
                    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
                )
            },
            data={"period": "2026-W52", "title": "华安ETF投资风向标"},
        )
        assert up_pptx.status_code == 201, up_pptx.text
        pptx_run_id = up_pptx.json()["id"]
        pptx_slots = client.get(f"/api/research/report-runs/{pptx_run_id}/placeholders").json()
        assert pptx_slots["format"] == "pptx"
        slide1_slot = next(
            s for s in pptx_slots["slots"] if s.get("placeholder_key") == "slide_1_summary"
        )
        pptx_rerun = client.post(
            f"/api/research/report-runs/{pptx_run_id}/placeholders/{slide1_slot['slot_id']}/rerun",
            headers=headers,
            json={"mode": "agent", "agent_id": agent_id, "auto_apply": True},
        )
        assert pptx_rerun.status_code == 200, pptx_rerun.text
        assert pptx_rerun.json()["applied"] is True
        pptx_after = client.get(
            f"/api/research/report-runs/{pptx_run_id}/editor/windvane.pptx"
        ).json()
        pptx_texts = [it["value"] for it in pptx_after["items"] if it["kind"] == "text"]
        assert any("142.8亿元" in t for t in pptx_texts)
        assert any("{{slide_2_summary}}" in t for t in pptx_texts)

        # 3) Markdown single-slot rerun
        wf_res = client.post(
            "/api/research/report-workflows/quick-create",
            json={
                "workflow_id": "r2-md-slot-test",
                "name": "现代MD专题",
                "delivery_formats": ["md"],
                "publish": True,
            },
        )
        assert wf_res.status_code == 201
        disp = client.post(
            "/api/research/report-workflows/r2-md-slot-test/dispatch",
            json={"period_label": "2026-W52"},
        )
        md_run_id = disp.json()["run"]["id"]
        md_content = (
            "# 专题研报\n\n## 核心结论\n\n{{md_core_conclusion}}\n\n## 风险提示\n\n保持原文不变。\n"
        )
        assert (
            client.post(
                f"/api/research/report-runs/{md_run_id}/artifacts",
                files={"file": ("report.md", md_content.encode("utf-8"), "text/markdown")},
            ).status_code
            == 201
        )
        md_slots = client.get(f"/api/research/report-runs/{md_run_id}/placeholders").json()
        md_slot = next(
            s for s in md_slots["slots"] if s.get("placeholder_key") == "md_core_conclusion"
        )
        md_rerun = client.post(
            f"/api/research/report-runs/{md_run_id}/placeholders/{md_slot['slot_id']}/rerun",
            headers=headers,
            json={"mode": "agent", "agent_id": agent_id, "auto_apply": True},
        )
        assert md_rerun.status_code == 200, md_rerun.text
        assert md_rerun.json()["applied"] is True
        md_after = client.get(f"/api/research/report-runs/{md_run_id}/editor/report.md").json()
        md_texts = [it["value"] for it in md_after["items"]]
        assert any("142.8亿元" in t for t in md_texts)
        assert any("保持原文不变。" in t for t in md_texts)


def test_r2_ooxml_embedded_chart_updater_and_excel_writeback(tmp_path: Path) -> None:
    import io
    from zipfile import ZipFile

    import openpyxl
    from openpyxl.styles import Font

    headers = {"X-Research-User-Action": "?1"}
    with _make_client(tmp_path) as client:
        # 1) Upload DOCX with native embedded chart + embedded xlsx
        docx_raw = _build_embedded_chart_docx_bytes()
        up = client.post(
            "/api/research/report-runs/editor/upload",
            files={
                "file": (
                    "weekly_charts.docx",
                    docx_raw,
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
            data={"period": "2026-W52", "title": "华安周报图表测试"},
        )
        assert up.status_code == 201, up.text
        run_id = up.json()["id"]

        # Inspect native embedded chart
        insp = client.get(f"/api/research/report-runs/{run_id}/ooxml/weekly_charts.docx/charts")
        assert insp.status_code == 200, insp.text
        insp_data = insp.json()
        assert insp_data["chart_count"] == 1
        chart0 = insp_data["charts"][0]
        assert chart0["embedded_workbook"] == "word/embeddings/Microsoft_Excel_Worksheet1.xlsx"
        assert chart0["series"][0]["categories"] == ["沪深300", "创业板50", "中证500"]
        assert chart0["series"][0]["values"] == [1.2, 2.4, -0.5]

        # Headlessly update chart XML + embedded workbook (grow from 3 -> 4 points!)
        upd = client.post(
            f"/api/research/report-runs/{run_id}/ooxml/weekly_charts.docx/charts/update",
            headers=headers,
            json={
                "revision": insp_data["revision"],
                "sync_embedded_workbook": True,
                "updates": [
                    {
                        "chart_part": "word/charts/chart1.xml",
                        "title": "主要宽基周涨跌幅（更新）",
                        "categories": ["沪深300", "创业板50", "中证500", "科创50"],
                        "series": [
                            {"index": 0, "name": "本期涨跌幅", "values": [1.85, 3.1, 0.4, 4.2]}
                        ],
                    }
                ],
            },
        )
        assert upd.status_code == 200, upd.text
        upd_data = upd.json()
        assert len(upd_data["charts_updated"]) == 1
        assert upd_data["embedded_workbooks_updated"][0]["cells_updated"] >= 8

        # Re-inspect chart XML & verify embedded xlsx cells actually updated
        insp2 = client.get(
            f"/api/research/report-runs/{run_id}/ooxml/weekly_charts.docx/charts"
        ).json()
        c2 = insp2["charts"][0]
        assert c2["title"] == "主要宽基周涨跌幅（更新）"
        assert c2["series"][0]["val_formula"] == "Sheet1!$B$2:$B$5"
        assert c2["series"][0]["categories"] == ["沪深300", "创业板50", "中证500", "科创50"]
        assert c2["series"][0]["values"] == [1.85, 3.1, 0.4, 4.2]

        # Download raw revision bytes and inspect embedded workbook directly with openpyxl
        raw_rev = client.get(
            f"/api/research/report-runs/{run_id}/editor/weekly_charts.docx/versions/{upd_data['revision']}"
        ).content
        with ZipFile(io.BytesIO(raw_rev), "r") as zf:
            emb_wb = openpyxl.load_workbook(
                io.BytesIO(zf.read("word/embeddings/Microsoft_Excel_Worksheet1.xlsx"))
            )
            ws = emb_wb["Sheet1"]
            assert ws["A5"].value == "科创50"
            assert ws["B5"].value == 4.2

        # 2) Excel `.xlsx` DataHub/PIT writeback preserving styles/formulas + honest Wind boundary
        wb = openpyxl.Workbook()
        ws = wb.active
        assert ws is not None
        ws.title = "周报数据"
        ws["A1"] = "指数"
        ws["B1"] = "本周收益"
        ws["C1"] = "上周收益"
        ws["D1"] = "变化"
        ws["A2"] = "沪深300"
        ws["B2"] = 0.012
        ws["B2"].font = Font(bold=True, name="Calibri")
        ws["B2"].number_format = "0.00%"
        ws["C2"] = 0.005
        ws["D2"] = "=B2-C2"
        ws["E2"] = '=WSD("510300.SH","close","2026-12-25")'
        ws["A4"] = "截止日期"
        ws["B4"] = "2026-12-25"
        xbuf = io.BytesIO()
        wb.save(xbuf)

        up_x = client.post(
            "/api/research/report-runs/editor/upload",
            files={
                "file": (
                    "weekly_data.xlsx",
                    xbuf.getvalue(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
            data={"period": "2026-W52", "title": "周报数据底稿"},
        )
        assert up_x.status_code == 201, up_x.text
        x_run_id = up_x.json()["id"]

        wb_res = client.post(
            f"/api/research/report-runs/{x_run_id}/ooxml/weekly_data.xlsx/workbook/writeback",
            headers=headers,
            json={
                "updates": [
                    {"sheet": "周报数据", "coord": "B2", "value": 0.0235},
                    {"sheet": "周报数据", "coord": "D2", "value": 999},  # formula cell -> skipped!
                ],
                "required_cells": [{"sheet": "周报数据", "coord": "B2", "label": "本周收益"}],
                "date_cells": [
                    {
                        "sheet": "周报数据",
                        "coord": "B4",
                        "label": "截止日期",
                        "min_date": "2026-01-01",
                        "max_date": "2026-12-31",
                    }
                ],
            },
        )
        assert wb_res.status_code == 200, wb_res.text
        wb_data = wb_res.json()
        assert wb_data["applied_count"] == 1
        assert wb_data["skipped_formula_count"] == 1
        assert wb_data["validation_passed"] is True
        assert wb_data["wind_boundary"]["wind_formula_count"] == 1
        if sys.platform != "win32":
            assert wb_data["wind_boundary"]["wind_execution_supported"] is False

        # Verify formatting & formulas survived intact
        new_x_raw = client.get(
            f"/api/research/report-runs/{x_run_id}/editor/weekly_data.xlsx/versions/{wb_data['revision']}"
        ).content
        wb_after = openpyxl.load_workbook(io.BytesIO(new_x_raw), data_only=False)
        ws_after = wb_after["周报数据"]
        assert ws_after["B2"].value == 0.0235
        assert ws_after["B2"].font.bold is True
        assert ws_after["B2"].number_format == "0.00%"
        assert ws_after["D2"].value == "=B2-C2"
        assert ws_after["E2"].value == '=WSD("510300.SH","close","2026-12-25")'


def test_r2_modern_md_export_pdf_and_reference_docx(tmp_path: Path) -> None:
    import io

    from docx import Document as DocxDocument

    with _make_client(tmp_path) as client:
        caps_res = client.get("/api/research/report-runs/export/capabilities")
        assert caps_res.status_code == 200, caps_res.text
        caps = caps_res.json()
        assert "pdf" in caps and "docx" in caps
        assert caps["docx"]["python_docx"]["available"] is True

        wf_res = client.post(
            "/api/research/report-workflows/quick-create",
            json={
                "workflow_id": "r2-modern-export-md",
                "name": "现代出版级研报导出",
                "delivery_formats": ["md", "pdf", "docx"],
                "publish": True,
            },
        )
        assert wf_res.status_code == 201
        run_id = client.post(
            "/api/research/report-workflows/r2-modern-export-md/dispatch",
            json={"period_label": "2026-W52"},
        ).json()["run"]["id"]

        md_doc = (
            "# 2026年四季度 ETF 配置深度观察\n\n"
            "> 核心结论：资金持续向低费率宽基与红利低波收敛。\n\n"
            "## 一、资金流向明细\n\n"
            "| 宽基标的 | 本周净流入（亿元） | 周涨跌幅 |\n"
            "| --- | --- | --- |\n"
            "| 沪深300ETF | +68.4 | +1.85% |\n"
            "| 创业板50ETF | +24.1 | +3.10% |\n\n"
            "## 二、策略要点\n\n"
            "- **核心仓位**：维持宽基均衡配置\n"
            "- **风险控制**：密切跟踪海外利率波动\n"
        )
        assert (
            client.post(
                f"/api/research/report-runs/{run_id}/artifacts",
                files={"file": ("modern-report.md", md_doc.encode("utf-8"), "text/markdown")},
            ).status_code
            == 201
        )

        # 1) Export PDF (binary download)
        pdf_res = client.post(
            f"/api/research/report-runs/{run_id}/export/modern",
            json={"format": "pdf", "prefer_engine": "reportlab", "download": True},
        )
        assert pdf_res.status_code == 200, pdf_res.text
        assert pdf_res.content.startswith(b"%PDF-")
        assert pdf_res.headers.get("X-RWB-Export-Engine") == "reportlab"

        # 2) Export Word DOCX with save_as_artifact=True MUST enforce X-Research-User-Action & admin write boundary
        from app.research_web.report_workflows import draft_handoff

        no_hdr_save = client.post(
            f"/api/research/report-runs/{run_id}/export/modern",
            json={"format": "docx", "prefer_engine": "auto", "save_as_artifact": True},
        )
        assert no_hdr_save.status_code == 403
        assert no_hdr_save.json()["error"]["code"] == "explicit_user_action_required"

        client.app.state.report_principal_resolver = lambda _req: draft_handoff.PrincipalContext(
            principal_id="member-reader",
            is_admin=False,
            is_primary=False,
            auth_source="test_resolver",
        )
        non_admin_save = client.post(
            f"/api/research/report-runs/{run_id}/export/modern",
            headers={"X-Research-User-Action": "?1"},
            json={"format": "docx", "prefer_engine": "auto", "save_as_artifact": True},
        )
        assert non_admin_save.status_code == 403
        assert non_admin_save.json()["error"]["code"] == "primary_administrator_required"

        client.app.state.report_principal_resolver = lambda _req: draft_handoff.PrincipalContext(
            principal_id="admin-primary",
            is_admin=True,
            is_primary=True,
            auth_source="test_resolver",
        )
        docx_meta = client.post(
            f"/api/research/report-runs/{run_id}/export/modern",
            headers={"X-Research-User-Action": "?1"},
            json={"format": "docx", "prefer_engine": "auto", "save_as_artifact": True},
        )
        assert docx_meta.status_code == 200, docx_meta.text
        meta_json = docx_meta.json()
        assert meta_json["engine_used"] in {"pandoc_reference_doc", "python_docx_fallback"}
        assert meta_json["saved_as_artifact"] is True

        # 3) Export Word DOCX via explicit python_docx fallback & parse with python-docx
        docx_bin = client.post(
            f"/api/research/report-runs/{run_id}/export/modern",
            json={"format": "docx", "prefer_engine": "python_docx", "download": True},
        )
        assert docx_bin.status_code == 200, docx_bin.text
        parsed = DocxDocument(io.BytesIO(docx_bin.content))
        all_text = "\n".join(p.text for p in parsed.paragraphs)
        assert "资金流向明细" in all_text
        assert len(parsed.tables) == 1
        assert parsed.tables[0].cell(1, 0).text == "沪深300ETF"


def test_r2_ai_template_packages_versioning_overflow_rollback_and_admin_boundary(
    tmp_path: Path,
) -> None:
    import json

    from app.research_web.report_workflows import draft_handoff

    headers = {"X-Research-User-Action": "?1"}
    with _make_client(tmp_path) as client:
        # 1) Strict admin write boundary per draft_handoff.py
        client.app.state.report_principal_resolver = lambda _req: draft_handoff.PrincipalContext(
            principal_id="member-bob",
            is_admin=False,
            is_primary=False,
            auth_source="test_resolver",
        )
        denied = client.post(
            "/api/research/report-template-packages",
            headers=headers,
            json={"name": "越权模板包", "format": "docx"},
        )
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "primary_administrator_required"

        # Switch to verified primary admin
        client.app.state.report_principal_resolver = lambda _req: draft_handoff.PrincipalContext(
            principal_id="admin-primary",
            is_admin=True,
            is_primary=True,
            auth_source="test_resolver",
        )

        # Register mock external Harness that emits a JSON template edit plan
        plan_script = tmp_path / "template_editor_harness.py"
        plan_payload = {
            "change_summary": "新增资金流向章节并联动占位符规则",
            "operations": [
                {
                    "op": "add_section",
                    "heading": "资金流向专题",
                    "placeholder_key": "capital_flow_section",
                }
            ],
            "placeholder_updates": {
                "ph:capital_flow_section": {
                    "prompt": "汇总北向资金与宽基ETF净申购",
                    "keywords": ["资金流向", "ETF申赎"],
                }
            },
        }
        plan_script.write_text(
            f"import json\nprint(json.dumps({json.dumps(plan_payload, ensure_ascii=False)}, ensure_ascii=False))\n",
            encoding="utf-8",
        )
        reg = client.post(
            "/api/research/report-agents",
            json={
                "name": "模板包AI外置Harness",
                "kind": "local_cli",
                "command": sys.executable,
                "args": [str(plan_script)],
                "input_mode": "stdin",
                "timeout_seconds": 30,
                "set_default": True,
            },
        )
        assert reg.status_code == 201
        harness_id = reg.json()["agent"]["id"]

        # 2) Create DOCX template package v1 -> AI-edit v1->v2 -> rollback v2->v3(from v1)
        created = client.post(
            "/api/research/report-template-packages",
            headers=headers,
            json={
                "name": "华安ETF周报母版",
                "format": "docx",
                "sections": ["核心结论", "风险提示"],
            },
        )
        assert created.status_code == 201, created.text
        pkg_id = created.json()["package"]["id"]
        v1_sha = created.json()["snapshot"]["template_sha256"]
        assert created.json()["package"]["current_version"] == 1

        # Dry-run preview first
        dry = client.post(
            f"/api/research/report-template-packages/{pkg_id}/ai-edit",
            headers=headers,
            json={
                "instruction": "增加一个资金流向专题章节并绑定占位符",
                "agent_id": harness_id,
                "dry_run": True,
            },
        )
        assert dry.status_code == 200, dry.text
        assert dry.json()["dry_run"] is True
        assert "ph:capital_flow_section" in dry.json()["diff"]["placeholders_added"]

        # Commit v1 -> v2 via external Harness
        v2 = client.post(
            f"/api/research/report-template-packages/{pkg_id}/ai-edit",
            headers=headers,
            json={
                "instruction": "增加一个资金流向专题章节并绑定占位符",
                "agent_id": harness_id,
                "dry_run": False,
            },
        )
        assert v2.status_code == 200, v2.text
        assert v2.json()["package"]["current_version"] == 2
        assert "ph:capital_flow_section" in v2.json()["placeholders"]["slots"]
        assert (
            v2.json()["placeholders"]["slots"]["ph:capital_flow_section"]["prompt"]
            == "汇总北向资金与宽基ETF净申购"
        )

        # Diff v2 vs v1
        diff_res = client.get(
            f"/api/research/report-template-packages/{pkg_id}/versions/2/diff?against_version=1"
        )
        assert diff_res.status_code == 200
        assert "ph:capital_flow_section" in diff_res.json()["diff"]["placeholders_added"]

        # One-click rollback back to v1 -> produces auditable v3
        rb = client.post(
            f"/api/research/report-template-packages/{pkg_id}/rollback",
            headers=headers,
            json={"target_version": 1, "reason": "恢复初版结构"},
        )
        assert rb.status_code == 200, rb.text
        assert rb.json()["package"]["current_version"] == 3
        assert rb.json()["snapshot"]["rolled_back_from"] == 1
        assert rb.json()["snapshot"]["template_sha256"] == v1_sha
        assert "ph:capital_flow_section" not in rb.json()["placeholders"]["slots"]

        # Download Chinese-named template package version -> RFC 5987 header must not 500
        dl_res = client.get(f"/api/research/report-template-packages/{pkg_id}/versions/1/download")
        assert dl_res.status_code == 200
        cd = dl_res.headers.get("content-disposition") or ""
        assert f'filename="{pkg_id}-v1.docx"' in cd
        assert "filename*=UTF-8''" in cd
        assert dl_res.content[:2] == b"PK"

        # Also test uploading a Chinese-filename template and downloading it cleanly
        up_cn = client.post(
            "/api/research/report-template-packages/upload",
            headers=headers,
            files={
                "file": (
                    "华安ETF周报.docx",
                    _build_embedded_chart_docx_bytes(),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
            data={"name": "华安ETF周报母版上传测试"},
        )
        assert up_cn.status_code == 201, up_cn.text
        cn_pkg_id = up_cn.json()["package"]["id"]
        dl_cn = client.get(
            f"/api/research/report-template-packages/{cn_pkg_id}/versions/1/download"
        )
        assert dl_cn.status_code == 200
        assert "filename*=UTF-8''" in (dl_cn.headers.get("content-disposition") or "")
        assert dl_cn.content[:2] == b"PK"

        # 3) PPTX template package with slide overflow check metadata
        ppt_pkg = client.post(
            "/api/research/report-template-packages",
            headers=headers,
            json={"name": "投资风向标PPT母版", "format": "pptx", "sections": ["封面"]},
        )
        assert ppt_pkg.status_code == 201, ppt_pkg.text
        ppt_id = ppt_pkg.json()["package"]["id"]
        assert ppt_pkg.json()["snapshot"]["diff_metadata"]["slide_overflow_check"]["passed"] is True

        # Add a slide with excessively long bullets to trigger overflow warning/detection
        overflow_bullets = [
            "这是一段超长的行业配置观点说明用于测试幻灯片文本框溢出检测。" * 4 for _ in range(8)
        ]
        ppt_v2 = client.post(
            f"/api/research/report-template-packages/{ppt_id}/ai-edit",
            headers=headers,
            json={
                "operations": [
                    {
                        "op": "add_slide",
                        "slide_title": "超长内容测试页",
                        "slide_bullets": overflow_bullets,
                    }
                ],
                "change_summary": "测试PPT防溢出检查",
            },
        )
        assert ppt_v2.status_code == 200, ppt_v2.text
        ov_check = ppt_v2.json()["diff"]["slide_overflow_check"]
        assert ov_check["slide_count"] == 2
        assert ov_check["passed"] is False
        assert ov_check["overflow_count"] >= 1

        # 4) Excel template package formula protection check
        xls_pkg = client.post(
            "/api/research/report-template-packages",
            headers=headers,
            json={"name": "周报底稿模板", "format": "xlsx"},
        )
        assert xls_pkg.status_code == 201, xls_pkg.text
        xls_id = xls_pkg.json()["package"]["id"]
        # Overwriting formula cell D2 with static value must be blocked with 409
        bad_xls = client.post(
            f"/api/research/report-template-packages/{xls_id}/ai-edit",
            headers=headers,
            json={
                "operations": [
                    {"op": "set_excel_cell", "sheet": "核心数据", "coord": "D2", "value": 5}
                ]
            },
        )
        assert bad_xls.status_code == 409
        assert bad_xls.json()["error"]["code"] == "xlsx_formula_protected"
        # Writing a valid formula succeeds cleanly
        ok_xls = client.post(
            f"/api/research/report-template-packages/{xls_id}/ai-edit",
            headers=headers,
            json={
                "operations": [
                    {
                        "op": "set_excel_formula",
                        "sheet": "核心数据",
                        "coord": "E2",
                        "formula": "=IF(C2=0,0,(B2-C2)/C2)",
                        "number_format": "0.00%",
                    }
                ]
            },
        )
        assert ok_xls.status_code == 200, ok_xls.text
        assert ok_xls.json()["extraction_rules"]["formula_count"] >= 2
