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
