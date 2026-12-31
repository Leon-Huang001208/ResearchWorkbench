"""Offline tests for FinGPT M3 server-side exporters (DOCX, A4 PDF, ZIP bundle, MD & security)."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pdfplumber
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

from app.research_web.fingpt_harness import exporters as exporters_mod
from app.research_web.fingpt_harness.events import append_source, empty_ledger
from app.research_web.fingpt_harness.export_routes import create_fingpt_export_router
from app.research_web.fingpt_harness.orchestrator import FinGPTHarnessOrchestrator
from app.research_web.store import Store


def _make_png_bytes(
    width: int = 320, height: int = 180, color: tuple[int, int, int] = (29, 78, 216)
) -> bytes:
    img = Image.new("RGB", (width, height), (248, 250, 252))
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 40, width - 20, height - 30], fill=color)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_jpg_bytes(width: int = 280, height: int = 160) -> bytes:
    img = Image.new("RGB", (width, height), (15, 41, 66))
    draw = ImageDraw.Draw(img)
    draw.ellipse([40, 25, width - 40, height - 25], fill=(245, 158, 11))
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=85)
    return buf.getvalue()


class _FakeRegistry:
    def list_harnesses(self) -> list[dict[str, Any]]:
        return [
            {
                "id": "codex",
                "name": "Codex CLI",
                "enabled": True,
                "ready": True,
                "default_model": "gpt-5.4",
                "effective_model": "gpt-5.4",
                "effective_reasoning_effort": "high",
                "models": ["gpt-5.4"],
            }
        ]

    def get_harness(self, harness_id: str) -> dict[str, Any] | None:
        return next((h for h in self.list_harnesses() if h["id"] == harness_id), None)

    def resolve_effective(
        self,
        harness_id: str,
        *,
        model: str | None = None,
        reasoning_effort: str | None = None,
    ) -> dict[str, Any]:
        spec = dict(self.get_harness(harness_id) or {})
        spec["effective_model"] = model or spec.get("default_model") or "gpt-5.4"
        spec["effective_reasoning_effort"] = reasoning_effort or "high"
        return spec


def _seed_rich_session(
    tmp_path: Path,
) -> tuple[FastAPI, TestClient, FinGPTHarnessOrchestrator, str]:
    store = Store(tmp_path / "sessions")
    orch = FinGPTHarnessOrchestrator(store, harness_registry=_FakeRegistry())
    created = orch.create_session(
        harness_id="codex",
        model="gpt-5.4",
        reasoning_effort="high",
        mode="deep",
        title="宁德时代 2026Q3 盈利质量深度研报",
        as_of="2026-10-31",
    )
    sid = created["id"]
    ws = orch._workspace(sid)
    session_root = store.directory(sid)

    # Seed workspace charts (PNG, JPG, SVG) & artifact CSV
    (ws.root / "artifacts" / "margin_trend.png").write_bytes(_make_png_bytes())
    (ws.root / "artifacts" / "extra_valuation.jpg").write_bytes(_make_jpg_bytes())
    (ws.root / "artifacts" / "pipeline_flow.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="120" height="60">'
        '<rect width="120" height="60" fill="#1D4ED8"/></svg>',
        encoding="utf-8",
    )
    (ws.root / "artifacts" / "battery_metrics.csv").write_text(
        "ticker,quarter,gross_margin_pct,roe_pct\n300750.SZ,2026Q3,27.8,24.1\n002594.SZ,2026Q3,21.5,19.3\n",
        encoding="utf-8",
    )

    # Seed ledger with turns, messages, and 3 distinct source_kinds
    ledger = empty_ledger()
    turn_id = "turn-m3-001"
    ledger["turns"].append(
        {
            "turn_id": turn_id,
            "harness_id": "codex",
            "harness_name": "Codex CLI",
            "model": "gpt-5.4",
            "reasoning_effort": "high",
            "mode": "deep",
            "status": "completed",
            "duration_ms": 14200,
            "token_usage": {
                "input_tokens": 3200,
                "output_tokens": 1850,
                "cache_read_tokens": 900,
                "total_tokens": 5050,
            },
        }
    )
    ledger["messages"].extend(
        [
            {
                "id": "m-u1",
                "role": "user",
                "turn_id": turn_id,
                "content": "分析宁德时代 300750.SZ 2026Q3 毛利率与现金流变化，并与比亚迪对比",
            },
            {
                "id": "m-a1",
                "role": "assistant",
                "turn_id": turn_id,
                "content": (
                    "# 宁德时代 2026Q3 盈利质量深度分析\n\n"
                    "> **核心结论**：公司 2026Q3 单季毛利率提升至 **27.8%** [S1]，经营性现金流覆盖净利润 1.32 倍，高端神行电池占比提升驱动盈利韧性超预期。\n\n"
                    "> **风险提示**：上游碳酸锂价格剧烈波动、欧美储能关税政策变化及行业产能出清节奏不及预期 [S2]。\n\n"
                    "## 一、核心财务指标对比\n\n"
                    "结合 DataHub 财务口径 [S1] 与公开调研纪要 [S2]，主要锂电龙头关键指标如下（含罕见符号测试 📊）：\n\n"
                    "| 标的 | 季度 | 毛利率 | ROE | 营收(亿元) |\n"
                    "| --- | --- | ---: | ---: | ---: |\n"
                    "| 宁德时代 (300750.SZ) | 2026Q3 | 27.8% | 24.1% | 1,042.5 |\n"
                    "| 比亚迪 (002594.SZ) | 2026Q3 | 21.5% | 19.3% | 1,896.2 |\n\n"
                    "## 二、毛利率趋势与图表演示\n\n"
                    "![宁德时代毛利率季度走势](artifacts/margin_trend.png)\n\n"
                    "- 电池单位 Wh 毛利维持高位，规模效应抵消碳酸锂降价传导 [S1]\n"
                    "- 海外储能订单交付放量，欧洲工厂爬坡顺利 [S2]\n\n"
                    "```python\n"
                    "margin_spread = 27.8 - 21.5\n"
                    "```\n"
                ),
            },
        ]
    )
    s1 = append_source(
        ledger,
        turn_id=turn_id,
        source_kind="datahub",
        title="锂电行业 2026Q3 财务核心指标",
        provider="datahub.fin_indicators",
        dataset_id="fin_q3_battery_2026",
        as_of="2026-10-31",
    )
    # Attach inline tabular rows on DataHub source so ZIP packages data/S1_...csv
    s1["columns"] = ["symbol", "gross_margin", "net_profit_bn"]
    s1["preview_rows"] = [
        {"symbol": "300750.SZ", "gross_margin": 27.8, "net_profit_bn": 148.6},
        {"symbol": "002594.SZ", "gross_margin": 21.5, "net_profit_bn": 116.2},
    ]
    append_source(
        ledger,
        turn_id=turn_id,
        source_kind="web",
        title="2026Q3 动力电池装机量行业追踪",
        url="https://example.org/battery-q3-2026",
        accessed_at="2026-12-24T09:30:00Z",
    )
    append_source(
        ledger,
        turn_id=turn_id,
        source_kind="document",
        title="宁德时代 2026 年三季报原文.pdf",
    )
    orch.ledgers.save(sid, session_root, ledger)

    # Seed personal work notes
    orch.update_notes(
        sid,
        content="## 我的跟踪假设\n\n- 重点核验 2026Q4 储能毛利率是否维持 >25% [S1]\n- 关注欧美关税听证会窗口期",
        inject_to_context=True,
    )

    app = FastAPI()
    app.state.research = SimpleNamespace(
        store=store,
        fingpt_harness=orch,
        service_only=False,
    )
    app.include_router(create_fingpt_export_router(lambda _req: orch))
    return app, TestClient(app), orch, sid


def test_export_report_docx_embeds_real_charts_tables_callouts_and_citations(
    tmp_path: Path,
) -> None:
    _app, client, _orch, sid = _seed_rich_session(tmp_path)

    resp = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/export",
        json={"format": "docx", "scope": "report", "include_charts": True},
    )
    assert resp.status_code == 200, resp.text
    assert (
        resp.headers["content-type"]
        == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    assert resp.headers["x-content-type-options"] == "nosniff"
    assert resp.headers["cache-control"] == "private, no-store"
    assert resp.headers["x-fingpt-export-format"] == "docx"
    assert resp.headers["x-fingpt-export-charts"] == "2"  # inline PNG + extra JPG
    assert resp.headers["x-fingpt-export-sources"] == "3"
    assert "attachment;" in resp.headers["content-disposition"]
    assert "filename*=UTF-8''" in resp.headers["content-disposition"]

    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        names = zf.namelist()
        assert "word/document.xml" in names
        media_files = [n for n in names if n.startswith("word/media/")]
        assert len(media_files) == 2, f"Expected 2 embedded raster charts, got {media_files}"
        doc_xml = zf.read("word/document.xml").decode("utf-8")
        assert "宁德时代 2026Q3 盈利质量深度分析" in doc_xml
        assert "核心结论" in doc_xml
        assert "风险提示" in doc_xml
        assert "参考文献与数据来源" in doc_xml
        assert "superscript" in doc_xml
        assert "tblHeader" in doc_xml
        assert "27.8%" in doc_xml
        assert "附图：工作区生成图表" in doc_xml


def test_export_report_pdf_is_valid_a4_with_cjk_and_embedded_charts(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _app, client, _orch, sid = _seed_rich_session(tmp_path)

    resp = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/export",
        json={"format": "pdf", "scope": "report", "include_charts": True},
    )
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/pdf"
    assert resp.headers["x-fingpt-export-format"] == "pdf"
    assert resp.headers["x-fingpt-export-charts"] == "2"
    assert resp.content.startswith(b"%PDF-")

    with pdfplumber.open(io.BytesIO(resp.content)) as pdf:
        assert len(pdf.pages) >= 2  # cover page + body page(s)
        p0 = pdf.pages[0]
        assert abs(float(p0.width) - 595.28) < 2.0
        assert abs(float(p0.height) - 841.89) < 2.0
        all_text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        assert "宁德时代" in all_text
        assert "27.8%" in all_text
        assert "参考文献与数据来源" in all_text
        total_images = sum(len(page.images) for page in pdf.pages)
        assert total_images >= 2

    # Also verify STSong-Light CIDFont clean-install fallback when TTF path is absent.
    monkeypatch.setattr(exporters_mod, "_PDF_FONT_NAME", None)
    monkeypatch.setattr(exporters_mod, "_PDF_FONT_GLYPHS", None)
    orig_is_file = Path.is_file

    def _hide_noto(self: Path) -> bool:
        if self.name == "NotoSansSC-Regular.ttf":
            return False
        return orig_is_file(self)

    monkeypatch.setattr(Path, "is_file", _hide_noto)
    resp_cid = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/export",
        json={"format": "pdf", "scope": "notes"},
    )
    assert resp_cid.status_code == 200, resp_cid.text
    assert resp_cid.content.startswith(b"%PDF-")
    # Reset cached font so subsequent tests use the real bundled TTF again.
    monkeypatch.setattr(exporters_mod, "_PDF_FONT_NAME", None)
    monkeypatch.setattr(exporters_mod, "_PDF_FONT_GLYPHS", None)


def test_export_zip_bundle_contains_reports_charts_datahub_csvs_and_manifest(
    tmp_path: Path,
) -> None:
    _app, client, _orch, sid = _seed_rich_session(tmp_path)

    resp = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/export",
        json={
            "format": "zip",
            "scope": "report",
            "include_charts": True,
            "include_datahub_csv": True,
            "zip_formats": ["md", "docx", "pdf"],
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"] == "application/zip"
    assert resp.headers["x-fingpt-export-format"] == "zip"
    assert resp.headers["x-fingpt-export-charts"] == "3"  # png + jpg + svg

    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        names = zf.namelist()
        # Strict anti-zip-slip check on every member
        for name in names:
            assert not name.startswith("/")
            assert ".." not in name.split("/")
            assert "\\" not in name

        assert any(n.startswith("report/") and n.endswith(".md") for n in names)
        assert any(n.startswith("report/") and n.endswith(".docx") for n in names)
        assert any(n.startswith("report/") and n.endswith(".pdf") for n in names)
        assert "charts/margin_trend.png" in names
        assert "charts/extra_valuation.jpg" in names
        assert "charts/pipeline_flow.svg" in names
        assert "data/battery_metrics.csv" in names
        assert any(
            n.startswith("data/S1_") and n.endswith(".csv") for n in names
        ), f"Missing DataHub inline CSV in {names}"
        assert "sources-manifest.json" in names

        pdf_member = next(n for n in names if n.startswith("report/") and n.endswith(".pdf"))
        assert zf.read(pdf_member).startswith(b"%PDF-")

        manifest = json.loads(zf.read("sources-manifest.json").decode("utf-8"))
        assert manifest["session_id"] == sid
        assert manifest["harness"]["id"] == "codex"
        assert len(manifest["charts"]) == 3
        assert len(manifest["datasets"]) == 2
        kinds = {s["source_kind"] for s in manifest["sources"]}
        assert kinds == {"datahub", "web", "document"}


def test_export_notes_md_docx_and_empty_notes_422(tmp_path: Path) -> None:
    _app, client, orch, sid = _seed_rich_session(tmp_path)

    resp_md = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/export",
        json={"format": "md", "scope": "notes"},
    )
    assert resp_md.status_code == 200
    assert "我的跟踪假设" in resp_md.text

    resp_docx = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/export",
        json={"format": "docx", "scope": "notes"},
    )
    assert resp_docx.status_code == 200
    with zipfile.ZipFile(io.BytesIO(resp_docx.content)) as zf:
        assert "我的跟踪假设" in zf.read("word/document.xml").decode("utf-8")

    # Clearing notes -> 422 export_empty_content
    orch.update_notes(sid, content="")
    resp_empty = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/export",
        json={"format": "docx", "scope": "notes"},
    )
    assert resp_empty.status_code == 422
    assert resp_empty.json()["error"]["code"] == "export_empty_content"


def test_export_security_guards_traversal_symlink_ssrf_tenant_and_openapi(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    app, client, orch, sid = _seed_rich_session(tmp_path)
    ws = orch._workspace(sid)

    # 1. Path traversal in markdown image -> 403 workspace_path_denied
    for evil_md in (
        "![evil](../../etc/passwd)",
        "![abs](/etc/passwd)",
        "![uri](file:///etc/passwd)",
    ):
        resp = client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/export",
            json={"format": "docx", "markdown": evil_md},
        )
        assert resp.status_code == 403, f"Expected 403 for {evil_md}, got {resp.status_code}"
        assert resp.json()["error"]["code"] == "workspace_path_denied"

    # 2. Symlink image inside workspace -> 403 workspace_path_denied
    outside = tmp_path / "secret_outside.png"
    outside.write_bytes(_make_png_bytes())
    symlink_path = ws.root / "artifacts" / "leak_link.png"
    symlink_path.symlink_to(outside)
    resp_sym = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/export",
        json={"format": "pdf", "markdown": "![sym](artifacts/leak_link.png)"},
    )
    assert resp_sym.status_code == 403
    assert resp_sym.json()["error"]["code"] == "workspace_path_denied"
    symlink_path.unlink()

    # 3. External HTTP/HTTPS URL image -> skipped safely without network fetch (no SSRF)
    resp_ext = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/export",
        json={
            "format": "docx",
            "include_charts": True,
            "markdown": "# 安全报告\n\n![remote](https://127.0.0.1:9/should-not-fetch.png)\n\n正文。",
        },
    )
    assert resp_ext.status_code == 200

    # 4. Unknown body field rejected (extra="forbid")
    resp_extra = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/export",
        json={"format": "md", "unexpected_param": 123},
    )
    assert resp_extra.status_code == 422

    # 5. Non-primary multiuser tenant -> 403 external_harness_forbidden fail-closed
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "0")
    resp_denied = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/export",
        json={"format": "pdf"},
    )
    assert resp_denied.status_code == 403
    assert resp_denied.json()["error"]["code"] == "external_harness_forbidden"

    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    monkeypatch.delenv("RWB_TENANT_PRIMARY", raising=False)
    app.state.research.service_only = True
    try:
        resp_service_only = client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/export",
            json={"format": "docx"},
        )
        assert resp_service_only.status_code == 403
        assert resp_service_only.json()["error"]["code"] == "external_harness_forbidden"
    finally:
        app.state.research.service_only = False

    # 6. OpenAPI parameter docs compliance (every Path/Query parameter must have description)
    schema = app.openapi()
    for path_str, ops in schema.get("paths", {}).items():
        for method, spec in ops.items():
            for param in spec.get("parameters", []):
                assert str(
                    param.get("description") or ""
                ).strip(), f"Missing OpenAPI description on {method.upper()} {path_str} param {param.get('name')}"


def test_real_ledger_text_field_export_workspace_pruning_venv_path_and_web_gap_suppression(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression test for #170 live E2E findings (P0 text export, P1 lib flood + 1-pass detail + venv PATH, P2 web gap)."""
    import os
    import sys

    from app.research_web.fingpt_harness.adapters.base import AdapterContext, build_child_env
    from app.research_web.fingpt_harness.events import compute_quality_summary, upsert_step
    from app.research_web.fingpt_harness.workspace import mode_permission_policy

    store = Store(tmp_path / "sessions_real")
    orch = FinGPTHarnessOrchestrator(store, harness_registry=_FakeRegistry())
    created = orch.create_session(
        harness_id="codex",
        model="gpt-5.4",
        mode="agent",
        title="真实实测会话导出与工作区过滤验证",
    )
    sid = created["id"]
    ws = orch._workspace(sid)
    session_root = store.directory(sid)

    # Seed legitimate artifacts + noisy pip-installed dependency tree under artifacts/lib/
    (ws.root / "artifacts" / "valuation_comparison.png").write_bytes(_make_png_bytes())
    (ws.root / "artifacts" / "valuation_metrics.csv").write_text(
        "ticker,pe\n300750.SZ,18.2\n", encoding="utf-8"
    )
    (ws.root / "artifacts" / "report.md").write_text("# 估值草稿\n\n核心观察。", encoding="utf-8")
    (ws.root / "artifacts" / "lib" / "PIL").mkdir(parents=True)
    (ws.root / "artifacts" / "lib" / "PIL" / "_imaging.cpython-312-darwin.so").write_bytes(b"\x00")
    (ws.root / "artifacts" / "lib" / "matplotlib-3.10.0.dist-info").mkdir(parents=True)
    (ws.root / "artifacts" / "lib" / "matplotlib-3.10.0.dist-info" / "METADATA").write_text(
        "x", encoding="utf-8"
    )
    (ws.root / "artifacts" / "temp.cpython-312.so").write_bytes(b"\x00")
    (ws.root / "artifacts" / "cache.pyc").write_bytes(b"\x00")

    # Seed real ledger schema using `text` (NOT `content`) + 1 web source + 1 empty failed web_search step
    ledger = empty_ledger()
    tid = "turn-real-001"
    ledger["turns"].append(
        {
            "turn_id": tid,
            "harness_id": "codex",
            "harness_name": "Codex CLI",
            "model": "gpt-5.4",
            "mode": "agent",
            "status": "completed",
            "duration_ms": 9500,
            "token_usage": {"input_tokens": 1200, "output_tokens": 450, "total_tokens": 1650},
        }
    )
    ledger["messages"].extend(
        [
            {
                "id": "u1",
                "role": "user",
                "turn_id": tid,
                "text": "对比宁德时代与比亚迪 2026 年估值",
            },
            {
                "id": "a1",
                "role": "assistant",
                "turn_id": tid,
                "text": (
                    "# 估值对比报告\n\n"
                    "> **核心结论**：宁德时代 PE 18.2x 具备较高安全边际 [S1]。\n\n"
                    "![估值对比图](artifacts/valuation_comparison.png)\n"
                ),
            },
        ]
    )
    append_source(
        ledger,
        turn_id=tid,
        source_kind="web",
        title="锂电行业估值对比来源",
        url="https://example.org/valuation",
    )
    upsert_step(
        ledger,
        step_id="item_17",
        turn_id=tid,
        kind="tool_call",
        title="联网搜索",
        tool_name="web_search",
        status="failed",
        summary="",
        result_summary="",
    )
    orch.ledgers.save(sid, session_root, ledger)

    # P1(a): workspace excludes artifacts/lib/**, *.dist-info, *.so, *.pyc
    all_files, _inputs, artifacts = ws.list_partitioned_files()
    rel_paths = {f["path"] for f in all_files}
    assert rel_paths == {
        "artifacts/valuation_comparison.png",
        "artifacts/valuation_metrics.csv",
        "artifacts/report.md",
    }
    assert len(artifacts) == 3

    # P1(b): detail() scans workspace only ONCE (not 3-4 times)
    walk_calls = 0
    orig_iter = ws._iter_workspace_files

    def _counting_iter() -> list[Any]:
        nonlocal walk_calls
        walk_calls += 1
        return orig_iter()

    monkeypatch.setattr(ws, "_iter_workspace_files", _counting_iter)
    monkeypatch.setattr(orch, "_workspace", lambda _sid: ws)
    detail = orch.detail(sid)
    assert walk_calls == 1, f"Expected 1 workspace scan in detail(), got {walk_calls}"
    assert len(detail["artifact_files"]) == 3

    # P2: generic empty failed web_search suppressed when web_count > 0
    assert detail["quality_summary"]["web_count"] == 1
    assert detail["quality_summary"]["gaps"] == []

    # Verify real failed step WITH detail is still surfaced
    upsert_step(
        ledger,
        step_id="item_18",
        turn_id=tid,
        kind="tool_call",
        title="联网搜索",
        tool_name="web_search",
        status="failed",
        result_summary="429 rate limited",
    )
    qs_with_detail = compute_quality_summary(ledger, all_files)
    assert any("429 rate limited" in g for g in qs_with_detail["gaps"])

    # P0: Export DOCX/PDF/ZIP without explicit markdown succeeds from real `text` ledger
    app = FastAPI()
    app.state.research = SimpleNamespace(store=store, fingpt_harness=orch, service_only=False)
    app.include_router(create_fingpt_export_router(lambda _req: orch))
    client = TestClient(app)

    for fmt in ("docx", "pdf", "zip"):
        resp = client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/export",
            json={"format": fmt, "scope": "report"},
        )
        assert resp.status_code == 200, f"{fmt} failed: {resp.text}"
        if fmt == "docx":
            with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
                doc_xml = zf.read("word/document.xml").decode("utf-8")
                assert "估值对比报告" in doc_xml
                assert "对比宁德时代与比亚迪 2026 年估值" in doc_xml
                assert any(n.startswith("word/media/") for n in zf.namelist())
        elif fmt == "pdf":
            assert resp.content.startswith(b"%PDF-")
        elif fmt == "zip":
            with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
                manifest = json.loads(zf.read("sources-manifest.json").decode("utf-8"))
                assert manifest["research_question"] == "对比宁德时代与比亚迪 2026 年估值"
                assert "charts/valuation_comparison.png" in zf.namelist()
                assert "data/valuation_metrics.csv" in zf.namelist()

    # P1(c): build_child_env prepends current Python venv bin dir to PATH without resolving symlink
    ctx = AdapterContext(
        session_id=sid,
        turn_id=tid,
        harness_id="codex",
        harness_name="Codex CLI",
        adapter_type="codex",
        model="gpt-5.4",
        mode="agent",
        prompt="hi",
        system_instructions="",
        workspace_dir=ws.root,
        policy=mode_permission_policy("agent"),
    )
    child_env = build_child_env(ctx)
    first_path = child_env["PATH"].split(os.pathsep)[0]
    assert first_path == str(Path(sys.executable).parent)


def test_source_dedup_log_pruning_and_institutional_cover_question_formatting(
    tmp_path: Path,
) -> None:
    """Regression test for #177 Track 2: web source dedup, *.log pruning, & clean DOCX/PDF cover text."""
    from app.research_web.fingpt_harness.events import deduplicate_sources
    from app.research_web.fingpt_harness.exporters import format_cover_question

    # 1. Web source deduplication (tracking URLs + mirror subdomains sharing exact title/domain)
    raw_sources = [
        {
            "id": "S1",
            "source_kind": "web",
            "title": "贵州茅台(600519)市盈率|估值|基本面 - 理杏仁",
            "provider": "www.lixinger.com",
            "url": "https://WWW.LIXINGER.COM/equity/600519/pe-ttm/?utm_source=search&from=pc#top",
            "accessed_at": "2026-12-24T09:00:00Z",
            "excerpt": "PE-TTM 23.1x",
        },
        {
            "id": "S2",
            "source_kind": "web",
            "title": "贵州茅台(600519)市盈率|估值|基本面 - 理杏仁",
            "provider": "www.lixinger.com",
            "url": "https://www.lixinger.com/equity/600519/pe-ttm?spm=abc.1",
            "accessed_at": "2026-12-24T09:05:00Z",
            "excerpt": "PE-TTM 23.1x，近五年分位 18.4%，股息率 3.2%",
        },
        {
            "id": "S3",
            "source_kind": "web",
            "title": "贵州茅台(600519)_股票行情，行情首页_中财网",
            "provider": "quote.cfi.cn",
            "url": "https://quote.cfi.cn/quote.aspx?stockcode=600519",
            "accessed_at": "2026-12-24T09:01:00Z",
            "excerpt": "昨收:1535.84",
        },
        {
            "id": "S4",
            "source_kind": "web",
            "title": "贵州茅台(600519)_股票行情，行情首页_中财网",
            "provider": "gg.cfi.cn",
            "url": "https://gg.cfi.cn/quote1243_600519.html",
            "accessed_at": "2026-12-24T09:02:00Z",
            "excerpt": "今开:1529.57 最高:1538.00 昨收:1535.84 市盈率:23.19倍",
        },
        {
            "id": "S5",
            "source_kind": "web",
            "title": "贵州茅台(600519)_股票行情，行情首页_中财网",
            "provider": "quoteimg.cfi.cn",
            "url": "https://quoteimg.cfi.cn/600519.html",
            "accessed_at": "2026-12-24T09:03:00Z",
            "excerpt": "短摘要",
        },
        {
            "id": "S6",
            "source_kind": "web",
            "title": "贵州茅台(600519)市净率|估值|基本面 - 理杏仁",
            "provider": "www.lixinger.com",
            "url": "https://www.lixinger.com/equity/600519/pb",
            "accessed_at": "2026-12-24T09:04:00Z",
            "excerpt": "PB 6.7x",
        },
        {
            "id": "S7",
            "source_kind": "datahub",
            "title": "贵州茅台财务快照 Q3",
            "dataset_id": "ds_q3_600519",
            "provider": "DataHub",
        },
        {
            "id": "S8",
            "source_kind": "datahub",
            "title": "宁德时代财务快照 Q3",
            "dataset_id": "ds_q3_300750",
            "provider": "DataHub",
        },
        {
            "id": "S9",
            "source_kind": "document",
            "title": "茅台三季报.pdf",
            "provider": "Workspace",
        },
        {
            "id": "S10",
            "source_kind": "document",
            "title": "宁德三季报.pdf",
            "provider": "Workspace",
        },
    ]
    deduped = deduplicate_sources(raw_sources)
    assert [s["id"] for s in deduped] == ["S1", "S3", "S6", "S7", "S8", "S9", "S10"]
    assert deduped[0]["visit_count"] == 2
    assert "股息率" in deduped[0]["excerpt"]
    assert deduped[0]["accessed_at"] == "2026-12-24T09:05:00Z"
    assert deduped[1]["visit_count"] == 3
    assert "市盈率:23.19倍" in deduped[1]["excerpt"]
    assert deduped[1]["accessed_at"] == "2026-12-24T09:03:00Z"
    assert deduped[2]["visit_count"] == 1

    # 2. Institutional cover question formatting: strips Markdown & never breaks mid-number/paren
    long_md_prompt = (
        "请以机构投研分析师视角，在 Agent 模式下完成对 **贵州茅台（600519.SH）** 与 "
        "**宁德时代（300750.SZ）** 的核心财务对比与估值复盘，并严格完成以下交付：\n"
        "1. 制定 4 步可验收的任务拆解计划；\n"
        "2. 核实最新行情、PE/PB 估值与 ROE 等核心指标（含 600519.SH 与 300750.SZ 历史分位对比）；\n"
        "3. 在工作区 `artifacts/` 目录下编写脚本 `artifacts/analyze_comparison.py` 并生成 [对比图表](artifacts/chart.png)。"
    )
    formatted = format_cover_question(long_md_prompt, max_chars=120)
    assert "**" not in formatted
    assert "`" not in formatted
    assert "\n" not in formatted
    assert formatted.endswith("…")
    assert len(formatted) <= 121
    assert formatted.count("（") == formatted.count("）")
    assert "（含 600" not in formatted

    # 3. End-to-end session detail + *.log pruning + DOCX/PDF cover text verification
    store = Store(tmp_path / "sessions_polish99")
    orch = FinGPTHarnessOrchestrator(store, harness_registry=_FakeRegistry())
    created = orch.create_session(
        harness_id="codex",
        model="gpt-5.4",
        mode="agent",
        title="贵州茅台与宁德时代估值对比",
    )
    sid = created["id"]
    ws = orch._workspace(sid)
    session_root = store.directory(sid)

    (ws.root / "artifacts" / "install.log").write_text(
        "Collecting matplotlib...\n", encoding="utf-8"
    )
    (ws.root / "artifacts" / "report.md").write_text("# 估值对比\n\n摘要。", encoding="utf-8")
    (ws.root / "artifacts" / "metrics.csv").write_text(
        "symbol,pe\n600519.SH,23.1\n", encoding="utf-8"
    )

    ledger = empty_ledger()
    tid = "turn-p99-1"
    ledger["turns"].append(
        {
            "turn_id": tid,
            "harness_id": "codex",
            "harness_name": "Codex CLI",
            "model": "gpt-5.4",
            "mode": "agent",
            "status": "completed",
            "duration_ms": 5000,
        }
    )
    ledger["messages"].extend(
        [
            {"id": "u1", "role": "user", "turn_id": tid, "text": long_md_prompt},
            {
                "id": "a1",
                "role": "assistant",
                "turn_id": tid,
                "text": "# 对比研报\n\n核心结论 [S1]。",
            },
        ]
    )
    ledger["sources"] = raw_sources
    orch.ledgers.save(sid, session_root, ledger)

    detail = orch.detail(sid)
    artifact_names = {f["name"] for f in detail["artifact_files"]}
    assert "install.log" not in artifact_names
    assert artifact_names == {"report.md", "metrics.csv"}
    assert detail["quality_summary"]["web_count"] == 3
    assert len(detail["sources"]) == 7

    app = FastAPI()
    app.state.research = SimpleNamespace(store=store, fingpt_harness=orch, service_only=False)
    app.include_router(create_fingpt_export_router(lambda _req: orch))
    client = TestClient(app)

    r_docx = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/export",
        json={"format": "docx", "scope": "report"},
    )
    assert r_docx.status_code == 200
    assert r_docx.headers["x-fingpt-export-sources"] == "7"
    with zipfile.ZipFile(io.BytesIO(r_docx.content)) as zf:
        xml = zf.read("word/document.xml").decode("utf-8")
        assert "**贵州茅台" not in xml
        assert "`artifacts/" not in xml
        assert "贵州茅台（600519.SH）" in xml

    r_pdf = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/export",
        json={"format": "pdf", "scope": "report"},
    )
    assert r_pdf.status_code == 200
    with pdfplumber.open(io.BytesIO(r_pdf.content)) as pdf:
        p1_text = pdf.pages[0].extract_text() or ""
        assert "**" not in p1_text
        assert "`" not in p1_text
        assert "贵州茅台（600519.SH）" in p1_text


def test_csv_export_sanitizes_spreadsheet_formula_injection(tmp_path: Path) -> None:
    """FinGPT CSV serializer neutralizes =, +, -, @, tab, and leading-space formula cells."""
    import csv

    raw_csv = exporters_mod._serialize_rows_to_csv(
        ["ticker", "=EvilHeader", "note"],
        [
            ["300750.SZ", "=CMD|' /C calc'!A0", "+1+1"],
            ["002594.SZ", "-2+3", "@SUM(A1:A2)"],
            ["600519.SH", '\t=HYPERLINK("http://evil")', " =1+1"],
            ["000001.SZ", "正常文本", None],
        ],
    )
    decoded = raw_csv.decode("utf-8-sig")
    parsed = list(csv.reader(io.StringIO(decoded)))
    assert parsed[0] == ["ticker", "'=EvilHeader", "note"]
    assert parsed[1] == ["300750.SZ", "'=CMD|' /C calc'!A0", "'+1+1"]
    assert parsed[2] == ["002594.SZ", "'-2+3", "'@SUM(A1:A2)"]
    assert parsed[3] == ["600519.SH", '\'\t=HYPERLINK("http://evil")', "' =1+1"]
    assert parsed[4] == ["000001.SZ", "正常文本", ""]

    # End-to-end ZIP export carries sanitized inline DataHub CSV
    _app, client, orch, sid = _seed_rich_session(tmp_path)
    session_root = orch.store.directory(sid)
    ledger = orch.ledgers.load(sid, session_root)
    for src in ledger["sources"]:
        if src.get("source_kind") == "datahub":
            src["preview_rows"] = [
                {
                    "symbol": '=HYPERLINK("http://evil")',
                    "gross_margin": 27.8,
                    "net_profit_bn": "+148.6",
                }
            ]
    orch.ledgers.save(sid, session_root, ledger)

    resp = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/export",
        json={
            "format": "zip",
            "scope": "report",
            "include_charts": False,
            "include_datahub_csv": True,
            "zip_formats": ["md"],
        },
    )
    assert resp.status_code == 200, resp.text
    with zipfile.ZipFile(io.BytesIO(resp.content)) as zf:
        dh_csv_name = next(
            n for n in zf.namelist() if n.startswith("data/S1_") and n.endswith(".csv")
        )
        rows = list(csv.reader(io.StringIO(zf.read(dh_csv_name).decode("utf-8-sig"))))
        assert rows[1][0] == '\'=HYPERLINK("http://evil")'
        assert rows[1][2] == "'+148.6"
