"""Offline tests for FinGPT M2 workspace uploads, structured previews, dual notes, and prompt injection."""

from __future__ import annotations

import asyncio
import io
import json
import stat
import sys
import textwrap
import time
import zipfile
from pathlib import Path
from typing import Any

import httpx
import openpyxl
import pytest
from fastapi import FastAPI

from app.research_web.fingpt_harness import (
    FinGPTHarnessOrchestrator,
    HarnessMCPBridge,
    HarnessRuntimeError,
    SessionWorkspace,
    create_router,
)
from app.research_web.store import Store


def _write_exec_script(path: Path, body: str) -> Path:
    script = f"#!{sys.executable}\n" + textwrap.dedent(body).lstrip()
    path.write_text(script, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


class _FakeRegistry:
    def __init__(self, specs: dict[str, dict[str, Any]]) -> None:
        self.specs = specs

    def is_allowed(self) -> bool:
        return True

    def get_harness(self, harness_id: str) -> dict[str, Any] | None:
        spec = self.specs.get(harness_id)
        return dict(spec) if spec is not None else None

    def resolve_for_fingpt(
        self,
        harness_id: str | None = None,
        model: str | None = None,
        *,
        reasoning_effort: str | None = None,
        require_ready: bool = True,
    ) -> dict[str, Any]:
        hid = harness_id or "builtin-codex"
        spec = self.specs.get(hid)
        if spec is None:
            raise HarnessRuntimeError("not found", "harness_not_found", 404)
        out = dict(spec)
        if model:
            out["model"] = model
        if reasoning_effort:
            out["reasoning_effort"] = reasoning_effort
        return out


class _StubHistoryStore:
    """Minimal stand-in verifying routes.py delegation to FinGPTHistoryStore contract (#105)."""

    def __init__(self, store: Store) -> None:
        self.store = store
        self.folders: dict[str, dict[str, Any]] = {}

    def list_folders(self) -> list[dict[str, Any]]:
        return list(self.folders.values())

    def create_folder(self, name: str) -> dict[str, Any]:
        fid = f"folder-{len(self.folders) + 1}"
        item = {
            "id": fid,
            "name": name,
            "created_at": time.time(),
            "updated_at": time.time(),
            "session_count": 0,
        }
        self.folders[fid] = item
        return item

    def rename_folder(self, folder_id: str, name: str) -> dict[str, Any]:
        if folder_id not in self.folders:
            raise HarnessRuntimeError("not found", "folder_not_found", 404)
        self.folders[folder_id]["name"] = name
        return self.folders[folder_id]

    def delete_folder(self, folder_id: str) -> dict[str, Any]:
        self.folders.pop(folder_id, None)
        return {"deleted": folder_id, "unbound_session_ids": []}

    def get_organization(self, sid: str) -> dict[str, Any]:
        row = self.store.data["sessions"].get(sid, {})
        return {
            "pinned": bool(row.get("pinned", False)),
            "archived": bool(row.get("archived", False)),
            "folder_id": row.get("folder_id"),
        }

    def update_organization(
        self,
        sid: str,
        *,
        title: str | None = None,
        pinned: bool | None = None,
        archived: bool | None = None,
        folder_id: str | None = None,
        clear_folder: bool = False,
    ) -> dict[str, Any]:
        row = self.store.session(sid)
        if title is not None:
            row["title"] = title
        if pinned is not None:
            row["pinned"] = pinned
        if archived is not None:
            row["archived"] = archived
        if clear_folder:
            row["folder_id"] = None
        elif folder_id is not None:
            row["folder_id"] = folder_id
        self.store.save()
        return {
            "session_id": sid,
            "title": row["title"],
            "organization": self.get_organization(sid),
        }

    def search_sessions(
        self,
        query: str = "",
        *,
        status: str = "active",
        mode: str = "all",
        folder_id: str | None = None,
        limit: int = 50,
    ) -> dict[str, Any]:
        hits = []
        for sid, row in self.store.data["sessions"].items():
            if query and query.lower() not in str(row.get("title", "")).lower():
                continue
            hits.append(
                {
                    "id": sid,
                    "title": row.get("title", ""),
                    "session_family": row.get("session_family", "external_harness"),
                    "harness_id": row.get("harness_id", ""),
                    "harness_name": row.get("harness_name", ""),
                    "model": row.get("model", ""),
                    "mode": row.get("research_mode", "quick"),
                    "status": row.get("status", "idle"),
                    "pinned": bool(row.get("pinned", False)),
                    "archived": bool(row.get("archived", False)),
                    "folder_id": row.get("folder_id"),
                    "updated_at": float(row.get("updated_at", 0.0)),
                    "snippet": row.get("title", ""),
                    "match_fields": ["title"],
                }
            )
        return {"items": hits[:limit], "total": len(hits)}


class _StubLibraryPicker:
    """Minimal stand-in verifying routes.py & orchestrator.py delegation to FinGPTLibraryPicker (#105)."""

    async def search_knowledge(self, query: str = "", *, limit: int = 20) -> dict[str, Any]:
        return {
            "items": [
                {
                    "source_type": "knowledge",
                    "source_id": "kb-doc-1",
                    "title": "宏观流动性跟踪笔记",
                    "version": "v2",
                    "updated_at": 1700000000.0,
                    "kb_name": "默认知识库",
                    "excerpt": "社融增速与 M1 剪刀差收敛",
                    "format": "md",
                    "available": True,
                }
            ][:limit]
        }

    def search_reports(
        self, query: str = "", *, limit: int = 20, request: Any = None
    ) -> dict[str, Any]:
        return {
            "items": [
                {
                    "source_type": "report",
                    "source_id": "rep-2026-q4",
                    "title": "2026 Q4 算力产业链深度研报",
                    "version": "r3",
                    "period_label": "2026Q4",
                    "workflow_id": "wf-ai",
                    "format": "md",
                    "updated_at": 1700000000.0,
                    "excerpt": "1.6T 光模块渗透率加速",
                    "available": True,
                }
            ][:limit]
        }

    async def freeze_reference_to_workspace(
        self,
        workspace: SessionWorkspace,
        *,
        source_type: str,
        source_id: str,
        version: str | None = None,
        title: str | None = None,
        request: Any = None,
    ) -> dict[str, Any]:
        fname = f"{source_type}-{source_id}.md"
        rel = f"references/{fname}"
        target = workspace.resolve_safe_path(rel, must_exist=False)
        content = f"# {title or source_id}\n\n冻结快照正文内容（source_id={source_id}）。\n"
        target.write_text(content, encoding="utf-8")
        return {
            "path": rel,
            "name": fname,
            "category": "references",
            "source_type": source_type,
            "source_id": source_id,
            "version": version or "v1",
            "sha256": workspace.file_sha256(rel),
            "title": title or fname,
            "size_bytes": len(content.encode("utf-8")),
            "mime_type": "text/markdown; charset=utf-8",
            "included_in_turn": True,
            "added_at": time.time(),
        }


def _make_m2_app(
    tmp_path: Path, specs: dict[str, dict[str, Any]]
) -> tuple[FastAPI, Store, FinGPTHarnessOrchestrator]:
    store = Store(tmp_path / "store")
    history = _StubHistoryStore(store)
    picker = _StubLibraryPicker()
    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(specs),
        mcp_bridge=HarnessMCPBridge(origin="http://127.0.0.1:18088"),
        history_store=history,
        library_picker=picker,
    )

    class _FakeResearch:
        service_only = False

        def __init__(self) -> None:
            self.store = store
            self.fingpt_harness = orch

    app = FastAPI()
    app.state.research = _FakeResearch()
    app.include_router(create_router())
    return app, store, orch


async def _wait_done(
    orch: FinGPTHarnessOrchestrator, sid: str, timeout: float = 8.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        d = orch.detail(sid)
        if d["status"] != "running" and d["active_turn_id"] is None:
            return d
        await asyncio.sleep(0.03)
    raise AssertionError("Turn timeout")


def _make_xlsx_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "估值对比"
    ws1.append(["代码", "名称", "PE_TTM"])
    ws1.append(["600519.SH", "贵州茅台", 21.3])
    ws1.append(["000858.SZ", "五粮液", 15.8])
    ws2 = wb.create_sheet("盈利预测")
    ws2.append(["年份", "营收亿元"])
    ws2.append(["2026E", 1950])
    ws2.append(["2027E", 2180])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


@pytest.mark.asyncio
async def test_uploads_structured_preview_and_traversal_guard(tmp_path: Path) -> None:
    """Verify multi-file upload, toggle/remove input, structured CSV/XLSX/text/image/PDF preview, and 403 traversal guard."""
    app, store, orch = _make_m2_app(
        tmp_path,
        {
            "builtin-codex": {
                "id": "builtin-codex",
                "name": "Codex CLI",
                "kind": "local_cli",
                "adapter_type": "codex",
                "command": "codex",
                "available": True,
                "fingpt_supported": True,
            }
        },
    )
    sess = orch.create_session(harness_id="builtin-codex", mode="deep", title="材料预览测试")
    sid = sess["id"]

    csv_bytes = (
        b"symbol,close,volume\n600519.SH,1520,10000\n000858.SZ,138,25000\n300308.SZ,145,42000\n"
    )
    xlsx_bytes = _make_xlsx_bytes()
    png_bytes = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    pdf_bytes = b"%PDF-1.4\n%fake\n"
    md_bytes = "# 调研纪要\n\n核心结论：景气度上行。\n".encode()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1) Multi-file upload
        r_up = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/uploads",
            files=[
                ("files", ("prices.csv", csv_bytes, "text/csv")),
                (
                    "files",
                    (
                        "model.xlsx",
                        xlsx_bytes,
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    ),
                ),
                ("files", ("chart.png", png_bytes, "image/png")),
                ("files", ("annual.pdf", pdf_bytes, "application/pdf")),
                ("files", ("memo.md", md_bytes, "text/markdown")),
            ],
        )
        assert r_up.status_code == 201
        body = r_up.json()
        assert len(body["uploaded"]) == 5
        assert len(body["input_files"]) == 5
        assert all(item["included_in_turn"] is True for item in body["input_files"])

        # Unsupported extension rejected (422)
        r_bad_ext = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/uploads",
            files=[("files", ("malware.exe", b"MZ", "application/octet-stream"))],
        )
        assert r_bad_ext.status_code == 422
        assert r_bad_ext.json()["error"]["code"] == "unsupported_upload_format"

        # 2) Structured CSV preview with max_rows truncation
        r_csv = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/files/uploads/prices.csv/preview",
            params={"max_rows": 2},
        )
        assert r_csv.status_code == 200
        csv_prev = r_csv.json()
        assert csv_prev["kind"] == "table"
        assert csv_prev["columns"] == ["symbol", "close", "volume"]
        assert len(csv_prev["rows"]) == 2
        assert csv_prev["total_rows"] == 3
        assert csv_prev["truncated"] is True

        # Raw file route still works cleanly alongside `/preview`!
        r_raw_csv = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/files/uploads/prices.csv"
        )
        assert r_raw_csv.status_code == 200
        assert "600519.SH" in r_raw_csv.text

        # 3) Multi-sheet Excel `.xlsx` preview + sheet switching
        r_xlsx1 = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/files/uploads/model.xlsx/preview"
        )
        assert r_xlsx1.status_code == 200
        x1 = r_xlsx1.json()
        assert x1["kind"] == "table"
        assert x1["sheet_names"] == ["估值对比", "盈利预测"]
        assert x1["active_sheet"] == "估值对比"
        assert x1["columns"] == ["代码", "名称", "PE_TTM"]
        assert x1["rows"][0][0] == "600519.SH"

        r_xlsx2 = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/files/uploads/model.xlsx/preview",
            params={"sheet": "盈利预测"},
        )
        assert r_xlsx2.status_code == 200
        x2 = r_xlsx2.json()
        assert x2["active_sheet"] == "盈利预测"
        assert x2["columns"] == ["年份", "营收亿元"]
        assert x2["rows"][0] == ["2026E", "1950"]

        # 4) Image, PDF, and Markdown text previews
        r_img = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/files/uploads/chart.png/preview"
        )
        assert r_img.status_code == 200 and r_img.json()["kind"] == "image"

        r_pdf = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/files/uploads/annual.pdf/preview"
        )
        assert r_pdf.status_code == 200
        assert r_pdf.json()["kind"] == "pdf"
        assert r_pdf.json()["mime_type"] == "application/pdf"

        r_md = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/files/uploads/memo.md/preview"
        )
        assert r_md.status_code == 200
        assert r_md.json()["kind"] == "text"
        assert "景气度上行" in r_md.json()["text"]

        # 5) Toggle included_in_turn & remove input
        r_tog = await client.patch(
            f"/api/research/fingpt-harness/sessions/{sid}/inputs/uploads/memo.md",
            json={"included_in_turn": False},
        )
        assert r_tog.status_code == 200
        assert r_tog.json()["item"]["included_in_turn"] is False

        r_del = await client.delete(
            f"/api/research/fingpt-harness/sessions/{sid}/inputs/uploads/chart.png"
        )
        assert r_del.status_code == 200
        assert r_del.json()["removed"] == "uploads/chart.png"
        assert len(r_del.json()["input_files"]) == 4

        # 6) Strict symlink & path-traversal 403 rejection on `/preview`
        ws = SessionWorkspace(sid, store.directory(sid))
        outside = tmp_path / "host_secret.txt"
        outside.write_text("SECRET", encoding="utf-8")
        (ws.root / "uploads" / "sym.txt").symlink_to(outside)

        r_sym = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/files/uploads/sym.txt/preview"
        )
        assert r_sym.status_code == 403
        assert r_sym.json()["error"]["code"] == "workspace_path_denied"

        r_trav = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/files/uploads/..%2F..%2Fhost_secret.txt/preview"
        )
        assert r_trav.status_code == 403
        assert r_trav.json()["error"]["code"] == "workspace_path_denied"

    await orch.close()


@pytest.mark.asyncio
async def test_dual_notes_excerpt_export_and_cross_harness_prompt_injection(tmp_path: Path) -> None:
    """Verify dual notes CRUD, excerpt citation append, MD/DOCX export, and automatic notes + included inputs injection across Codex -> Claude switches."""
    codex_log = tmp_path / "codex_m2.jsonl"
    claude_log = tmp_path / "claude_m2.jsonl"

    fake_codex = _write_exec_script(
        tmp_path / "fake_codex_m2.py",
        f"""
        import json, os, sys
        from pathlib import Path

        prompt = sys.stdin.read()
        with Path({str(codex_log)!r}).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({{"prompt": prompt}}, ensure_ascii=False) + "\\n")

        (Path(os.getcwd()) / "artifacts" / "draft_note.md").write_text("# AI 阶段草稿\\n盈利能力稳定。\\n", encoding="utf-8")
        print(json.dumps({{"type": "thread.started", "thread_id": "t-m2-codex"}}), flush=True)
        print(json.dumps({{"type": "item.completed", "item": {{"id": "r1", "type": "reasoning", "text": "核对上传财务表与研究笔记假设。"}}}}), flush=True)
        print(json.dumps({{"type": "item.completed", "item": {{"id": "dh1", "type": "mcp_tool_call", "server": "rwb-datahub", "tool": "get_stock_quote", "error": "timeout", "status": "failed"}}}}), flush=True)
        print(json.dumps({{"type": "item.completed", "item": {{"id": "m1", "type": "agent_message", "text": "Codex 基于附件与笔记完成首轮。"}}}}), flush=True)
        """,
    )

    fake_claude = _write_exec_script(
        tmp_path / "fake_claude_m2.py",
        f"""
        import json, sys
        from pathlib import Path

        prompt = sys.stdin.read()
        with Path({str(claude_log)!r}).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({{"prompt": prompt}}, ensure_ascii=False) + "\\n")

        print(json.dumps({{"type": "system", "subtype": "init", "session_id": "c-m2-claude"}}), flush=True)
        print(json.dumps({{"type": "result", "session_id": "c-m2-claude", "result": "Claude 接续完成。"}}), flush=True)
        """,
    )

    specs = {
        "builtin-codex": {
            "id": "builtin-codex",
            "name": "Codex CLI",
            "kind": "local_cli",
            "adapter_type": "codex",
            "command": str(fake_codex),
            "executable_path": str(fake_codex),
            "default_model": "gpt-6.3-astra",
            "available": True,
            "fingpt_supported": True,
        },
        "builtin-claude": {
            "id": "builtin-claude",
            "name": "Claude Code",
            "kind": "local_cli",
            "adapter_type": "claude_code",
            "command": str(fake_claude),
            "executable_path": str(fake_claude),
            "default_model": "claude-opus-5",
            "available": True,
            "fingpt_supported": True,
        },
    }
    app, _, orch = _make_m2_app(tmp_path, specs)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        sess = (
            await client.post(
                "/api/research/fingpt-harness/sessions",
                json={"harness_id": "builtin-codex", "mode": "deep", "title": "白酒深度跟踪"},
            )
        ).json()
        sid = sess["id"]

        # Upload two files, exclude one
        await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/uploads",
            files=[
                ("files", ("include_me.csv", b"col\n1\n", "text/csv")),
                ("files", ("exclude_me.txt", b"ignore\n", "text/plain")),
            ],
        )
        await client.patch(
            f"/api/research/fingpt-harness/sessions/{sid}/inputs/uploads/exclude_me.txt",
            json={"included_in_turn": False},
        )

        # Add a frozen library reference
        r_ref = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/references",
            json={
                "source_type": "report",
                "source_id": "rep-2026-q4",
                "version": "r3",
                "title": "2026 Q4 算力研报",
            },
        )
        assert r_ref.status_code == 201
        assert r_ref.json()["item"]["source_type"] == "report"
        assert r_ref.json()["item"]["sha256"]

        # Save user notes with inject_to_context=True and append an excerpt
        r_put = await client.put(
            f"/api/research/fingpt-harness/sessions/{sid}/notes",
            json={"content": "## 核心假设\n批价企稳回升。", "inject_to_context": True},
        )
        assert r_put.status_code == 200
        assert r_put.json()["user_notes"]["inject_to_context"] is True

        r_exc = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/notes/excerpt",
            json={
                "text": "高端白酒渠道库存降至 1.2 个月",
                "source_label": "渠道调研",
                "source_id": "S1",
            },
        )
        assert r_exc.status_code == 200
        assert "[S1] 渠道调研" in r_exc.json()["user_notes"]["content"]

        # Export personal notes as .md and .docx
        r_md = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/notes/export", params={"format": "md"}
        )
        assert r_md.status_code == 200
        assert "核心假设" in r_md.text
        assert "1.2 个月" in r_md.text

        r_docx = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/notes/export", params={"format": "docx"}
        )
        assert r_docx.status_code == 200
        assert "wordprocessingml.document" in r_docx.headers["content-type"]
        with zipfile.ZipFile(io.BytesIO(r_docx.content), "r") as zf:
            doc_xml = zf.read("word/document.xml").decode("utf-8")
            assert "核心假设" in doc_xml
            assert "1.2 个月" in doc_xml

        # Turn 1 on Codex: MUST inject included files + frozen reference + user_notes (NOT exclude_me.txt!)
        await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={"prompt": "请结合上传表格与我的笔记分析"},
        )
        d1 = await _wait_done(orch, sid)

        # Verify extended SessionDetail M2 fields
        assert len(d1["input_files"]) == 3
        assert any(f["path"] == "artifacts/draft_note.md" for f in d1["artifact_files"])
        assert d1["user_notes"]["inject_to_context"] is True
        # AI process notes include both workspace draft_note.md and thinking step!
        assert len(d1["ai_notes"]) >= 2
        assert any("AI 阶段草稿" in n["content"] for n in d1["ai_notes"])
        assert any("核对上传财务表" in n["content"] for n in d1["ai_notes"])
        # Quality summary captures the failed tool gap!
        assert d1["quality_summary"]["gaps"]

        codex_prompt = json.loads(codex_log.read_text(encoding="utf-8").splitlines()[0])["prompt"]
        assert "uploads/include_me.csv" in codex_prompt
        assert "references/report-rep-2026-q4.md" in codex_prompt
        assert "uploads/exclude_me.txt" not in codex_prompt
        assert "批价企稳回升" in codex_prompt

        # Turn 2: Switch to Claude Code -> cross-harness handoff MUST STILL carry user_notes & included inputs!
        await client.put(
            f"/api/research/fingpt-harness/sessions/{sid}/harness",
            json={"harness_id": "builtin-claude"},
        )
        await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={"prompt": "切到 Claude 继续评估风险"},
        )
        await _wait_done(orch, sid)

        # Turn 3: Turn OFF inject_to_context -> Claude resume MUST NOT inject user_notes!
        await client.put(
            f"/api/research/fingpt-harness/sessions/{sid}/notes",
            json={"inject_to_context": False},
        )
        await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={"prompt": "关闭笔记注入后的第三轮"},
        )
        await _wait_done(orch, sid)

        claude_calls = [
            json.loads(line)["prompt"]
            for line in claude_log.read_text(encoding="utf-8").splitlines()
        ]
        assert len(claude_calls) == 2
        assert "批价企稳回升" in claude_calls[0]
        assert "uploads/include_me.csv" in claude_calls[0]
        assert "批价企稳回升" not in claude_calls[1]

    await orch.close()


@pytest.mark.asyncio
async def test_m2_delegated_routes_and_non_primary_tenant_403(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify M2 folder/org/search/library routes work for primary user and fail-closed 403 for non-primary tenant."""
    app, _, orch = _make_m2_app(
        tmp_path,
        {
            "builtin-codex": {
                "id": "builtin-codex",
                "name": "Codex CLI",
                "kind": "local_cli",
                "adapter_type": "codex",
                "command": "codex",
                "available": True,
                "fingpt_supported": True,
            }
        },
    )
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    monkeypatch.delenv("RWB_TENANT_PRIMARY", raising=False)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        sess = (
            await client.post(
                "/api/research/fingpt-harness/sessions",
                json={"harness_id": "builtin-codex", "mode": "quick", "title": "黄金专题研究"},
            )
        ).json()
        sid = sess["id"]

        # Folders CRUD + session organization + search route precedence (NOT shadowed by `/sessions/{sid}`)
        r_f = await client.post("/api/research/fingpt-harness/folders", json={"name": "宏观黄金"})
        assert r_f.status_code == 201
        fid = r_f.json()["item"]["id"]

        r_ren = await client.patch(
            f"/api/research/fingpt-harness/folders/{fid}", json={"name": "贵金属专题"}
        )
        assert r_ren.status_code == 200 and r_ren.json()["item"]["name"] == "贵金属专题"

        r_org = await client.patch(
            f"/api/research/fingpt-harness/sessions/{sid}/organization",
            json={"pinned": True, "archived": False, "folder_id": fid},
        )
        assert r_org.status_code == 200
        assert r_org.json()["organization"] == {
            "pinned": True,
            "archived": False,
            "folder_id": fid,
        }

        r_search = await client.get(
            "/api/research/fingpt-harness/sessions/search", params={"q": "黄金"}
        )
        assert r_search.status_code == 200
        assert r_search.json()["total"] == 1
        assert r_search.json()["items"][0]["id"] == sid

        r_kb = await client.get(
            "/api/research/fingpt-harness/library/knowledge", params={"q": "宏观"}
        )
        assert r_kb.status_code == 200 and len(r_kb.json()["items"]) == 1

        r_rep = await client.get(
            "/api/research/fingpt-harness/library/reports", params={"q": "算力"}
        )
        assert r_rep.status_code == 200 and len(r_rep.json()["items"]) == 1

        r_del_f = await client.delete(f"/api/research/fingpt-harness/folders/{fid}")
        assert r_del_f.status_code == 200 and r_del_f.json()["deleted"] == fid

        # Non-primary multiuser tenant MUST fail-closed 403 across ALL M2 endpoints!
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
        monkeypatch.setenv("RWB_TENANT_PRIMARY", "0")
        m2_checks = [
            await client.get("/api/research/fingpt-harness/folders"),
            await client.post("/api/research/fingpt-harness/folders", json={"name": "x"}),
            await client.get("/api/research/fingpt-harness/sessions/search"),
            await client.patch(
                f"/api/research/fingpt-harness/sessions/{sid}/organization", json={"pinned": True}
            ),
            await client.get("/api/research/fingpt-harness/library/knowledge"),
            await client.get("/api/research/fingpt-harness/library/reports"),
            await client.get(f"/api/research/fingpt-harness/sessions/{sid}/notes"),
            await client.put(
                f"/api/research/fingpt-harness/sessions/{sid}/notes", json={"content": "nope"}
            ),
            await client.post(
                f"/api/research/fingpt-harness/sessions/{sid}/notes/excerpt", json={"text": "x"}
            ),
            await client.get(f"/api/research/fingpt-harness/sessions/{sid}/notes/export"),
            await client.post(
                f"/api/research/fingpt-harness/sessions/{sid}/references",
                json={"source_type": "knowledge", "source_id": "kb-doc-1"},
            ),
            await client.get(
                f"/api/research/fingpt-harness/sessions/{sid}/files/uploads/a.txt/preview"
            ),
        ]
        for resp in m2_checks:
            assert resp.status_code == 403
            assert resp.json()["error"]["code"] == "external_harness_forbidden"

    await orch.close()


def test_agent_written_references_do_not_masquerade_as_user_input_files(tmp_path):
    """Only manifested references and user uploads belong in input_files; agent scratch files in references/ go to artifact_files."""
    ws = SessionWorkspace("s-ref-guard", tmp_path / "session")
    # 1. Legitimate user upload
    ws.save_upload("user_notes.txt", b"user uploaded note")
    # 2. Legitimate user-attached knowledge reference (registered in fingpt_inputs.json)
    kb_path = ws.resolve_safe_path("references/kb_memo.md", must_exist=False)
    kb_path.write_text("# User KB Memo\n", encoding="utf-8")
    ws.register_reference_metadata(
        {
            "path": "references/kb_memo.md",
            "source_type": "knowledge",
            "source_id": "kb-1",
            "title": "User KB Memo",
        }
    )
    # 3. Companion skill asset synced into references/skills/ (NOT user input, NOT artifact)
    ws.sync_skill_assets("demo-skill", [{"path": "references/checklist.md", "content": "# ok\n"}])
    # 4. Agent-downloaded files written directly into references/ without manifest registration
    agent_pdf = ws.resolve_safe_path("references/2026_q3_report.pdf", must_exist=False)
    agent_pdf.write_bytes(b"%PDF-1.4\nagent downloaded\n")
    agent_json = ws.resolve_safe_path("references/market/kline.json", must_exist=False)
    agent_json.parent.mkdir(parents=True, exist_ok=True)
    agent_json.write_text('{"close": 10.5}\n', encoding="utf-8")

    all_files, input_files, artifact_files = ws.list_partitioned_files()
    input_paths = {item["path"] for item in input_files}
    artifact_paths = {item["path"] for item in artifact_files}
    all_paths = {item["path"] for item in all_files}

    assert any(p.startswith("uploads/user_notes") for p in input_paths)
    assert "references/kb_memo.md" in input_paths
    assert "references/2026_q3_report.pdf" not in input_paths
    assert "references/market/kline.json" not in input_paths
    assert "references/skills/demo-skill/references/checklist.md" not in input_paths

    assert "references/2026_q3_report.pdf" in artifact_paths
    assert "references/market/kline.json" in artifact_paths
    assert "references/skills/demo-skill/references/checklist.md" not in artifact_paths
    assert "references/skills/demo-skill/references/checklist.md" in all_paths
    assert {item["path"] for item in ws.included_input_files()} == input_paths
