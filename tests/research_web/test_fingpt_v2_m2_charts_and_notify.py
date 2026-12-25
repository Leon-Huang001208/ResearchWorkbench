"""Offline unit & contract tests for FinGPT V2-M2 interactive chart specs, PNG export fallback, and completion notifications."""

from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PIL import Image as PILImage

from app.research_web.automation.models import AutomationError
from app.research_web.fingpt_harness.chart_spec import (
    CHART_DEFAULT_HEIGHT,
    CHART_DEFAULT_WIDTH,
    CHART_SPEC_MAX_POINTS,
    CHART_SPEC_MAX_SERIES,
    ChartSpecError,
    is_chart_spec_path,
    parse_chart_spec,
    render_chart_png,
)
from app.research_web.fingpt_harness.events import HarnessRuntimeError
from app.research_web.fingpt_harness.exporters import (
    build_export_context,
    render_report_docx,
    render_report_pdf,
    render_report_zip,
)
from app.research_web.fingpt_harness.linkages import (
    FinGPTLinkageService,
    dispatch_completion_notification,
)
from app.research_web.fingpt_harness.workspace import SessionWorkspace

# ---------------------------------------------------------------------------
# 1. Interactive Chart Spec Validation & Pure-Python Pillow HD PNG Renderer
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "spec",
    [
        {
            "version": 1,
            "type": "line",
            "title": "贵州茅台历年营业收入走势",
            "subtitle": "2021-2025 年报口径（单位：亿元）",
            "x_axis": {"label": "年度", "categories": ["2021", "2022", "2023", "2024", "2025"]},
            "y_axis": {"label": "营业收入", "unit": "亿元"},
            "series": [
                {
                    "name": "营业收入",
                    "data": [1061.9, 1241.0, 1476.9, None, 1741.4],
                    "unit": "亿元",
                },
                {"name": "归母净利润", "data": [524.6, 627.2, 747.3, 862.3, 940.1], "unit": "亿元"},
            ],
            "source_note": "数据来源：DataHub 财务报表 · 仅供研究参考",
        },
        {
            "version": 1,
            "type": "bar",
            "title": "同业毛利率对比",
            "x_axis": {"categories": ["贵州茅台", "五粮液", "泸州老窖", "山西汾酒"]},
            "y_axis": {"label": "毛利率", "unit": "%"},
            "series": [
                {"name": "2024 毛利率", "data": [91.9, 76.9, 88.3, 75.5], "unit": "%"},
                {"name": "2025E 毛利率", "data": [92.1, 77.2, 88.0, 76.1], "unit": "%"},
            ],
            "source_note": "数据来源：DataHub",
        },
        {
            "version": 1,
            "type": "dual_axis",
            "title": "营收规模与同比增速双轴图",
            "subtitle": "柱状图=左轴（亿元），折线图=右轴（%）",
            "x_axis": {"categories": ["2022Q1", "2022Q2", "2022Q3", "2022Q4", "2023Q1"]},
            "y_axis": {"label": "单季营收", "unit": "亿元"},
            "y_axis_right": {"label": "同比增速", "unit": "%"},
            "series": [
                {
                    "name": "单季营收",
                    "type": "bar",
                    "axis": "left",
                    "data": [322, 253, 295, 370, 387],
                },
                {
                    "name": "营收 YoY",
                    "type": "line",
                    "axis": "right",
                    "data": [18.4, 15.9, 15.2, 16.5, 20.1],
                },
            ],
            "source_note": "数据来源：DataHub",
        },
        {
            "version": 1,
            "type": "area",
            "title": "自由现金流累计趋势",
            "x_axis": {"categories": ["2021", "2022", "2023", "2024"]},
            "y_axis": {"label": "FCF", "unit": "亿元"},
            "series": [{"name": "自由现金流", "data": [480.0, 560.5, 670.2, 790.8]}],
        },
        {
            "version": 1,
            "type": "scatter",
            "title": "ROE 与 PE(TTM) 估值散点分布",
            "x_axis": {"label": "ROE (%)"},
            "y_axis": {"label": "PE(TTM)", "unit": "x"},
            "series": [
                {
                    "name": "白酒龙头",
                    "data": [
                        {"x": 31.5, "y": 21.8, "label": "茅台"},
                        {"x": 24.2, "y": 15.1, "label": "五粮液"},
                        [28.0, 16.4, "老窖"],
                    ],
                }
            ],
            "source_note": "数据来源：DataHub",
        },
    ],
)
def test_chart_spec_validates_and_renders_crisp_hd_png(spec: dict[str, Any]):
    normalized = parse_chart_spec(spec)
    assert normalized["type"] == spec["type"]
    assert normalized["title"] == spec["title"]

    png_bytes = render_chart_png(normalized)
    assert png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    with PILImage.open(io.BytesIO(png_bytes)) as img:
        assert img.format == "PNG"
        assert img.size == (CHART_DEFAULT_WIDTH, CHART_DEFAULT_HEIGHT)
        # Ensure non-blank chart (contains more than just solid white pixels)
        extrema = img.convert("L").getextrema()
        assert extrema[0] < 200 and extrema[1] == 255


def test_chart_spec_rejects_malformed_and_oversized_inputs():
    assert is_chart_spec_path("artifacts/valuation.chart.json") is True
    assert is_chart_spec_path("artifacts/valuation.png") is False

    with pytest.raises(ChartSpecError) as exc_json:
        parse_chart_spec(b"{not-valid-json")
    assert exc_json.value.code == "invalid_chart_json"

    with pytest.raises(ChartSpecError) as exc_type:
        parse_chart_spec({"type": "pie3d", "title": "x", "series": [{"name": "a", "data": [1]}]})
    assert exc_type.value.code == "unsupported_chart_type"

    with pytest.raises(ChartSpecError) as exc_empty:
        parse_chart_spec({"type": "line", "title": "x", "series": []})
    assert exc_empty.value.code == "missing_chart_series"

    with pytest.raises(ChartSpecError) as exc_series:
        parse_chart_spec(
            {
                "type": "line",
                "title": "too many",
                "series": [
                    {"name": f"s{i}", "data": [1, 2]} for i in range(CHART_SPEC_MAX_SERIES + 1)
                ],
            }
        )
    assert exc_series.value.code == "chart_too_many_series"

    with pytest.raises(ChartSpecError) as exc_pts:
        parse_chart_spec(
            {
                "type": "line",
                "title": "too many points",
                "series": [{"name": "s", "data": list(range(CHART_SPEC_MAX_POINTS + 1))}],
            }
        )
    assert exc_pts.value.code == "chart_too_many_points"

    # Non-finite values (NaN / Inf) are safely coerced to None without crashing renderer
    clean = parse_chart_spec(
        {
            "type": "line",
            "title": "异常值保护测试",
            "series": [{"name": "指标", "data": [1.0, float("nan"), float("inf"), 3.5]}],
        }
    )
    assert clean["series"][0]["data"] == [1.0, None, None, 3.5]
    assert render_chart_png(clean).startswith(b"\x89PNG\r\n\x1a\n")


# ---------------------------------------------------------------------------
# 2. Exporters `.chart.json` -> HD PNG Fallback in DOCX, A4 PDF, and ZIP
# ---------------------------------------------------------------------------


class _FakeExportOrchestrator:
    def __init__(self, ws: SessionWorkspace, *, markdown: str) -> None:
        self._ws = ws
        self._markdown = markdown

    def _workspace(self, sid: str) -> SessionWorkspace:
        return self._ws

    def detail(self, sid: str) -> dict[str, Any]:
        return {
            "id": sid,
            "title": "中际旭创深度财务分析",
            "harness_id": "builtin-codex",
            "harness_name": "Codex CLI",
            "model": "gpt-5.4",
            "mode": "deep",
            "as_of": "2026-12-25",
            "messages": [
                {"role": "user", "turn_id": "t1", "text": "请分析中际旭创营收增速与估值"},
                {"role": "assistant", "turn_id": "t1", "text": self._markdown},
            ],
            "turns": [
                {
                    "turn_id": "t1",
                    "harness_id": "builtin-codex",
                    "harness_name": "Codex CLI",
                    "model": "gpt-5.4",
                    "mode": "deep",
                    "duration_ms": 12400,
                    "token_usage": {
                        "input_tokens": 1200,
                        "output_tokens": 450,
                        "total_tokens": 1650,
                    },
                }
            ],
            "sources": [
                {
                    "id": "S1",
                    "source_kind": "datahub",
                    "title": "DataHub · get_stock_financials (300308.SZ)",
                    "provider": "wind",
                    "dataset_id": "ds-fin-01",
                }
            ],
            "quality_summary": {},
        }


def _write_chart_json(path: Path, spec: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(spec, ensure_ascii=False), encoding="utf-8")


def test_exporters_embed_rendered_chart_json_png_in_docx_pdf_and_zip(tmp_path: Path):
    ws = SessionWorkspace("sess-chart-export", tmp_path / "sess-chart-export")

    # 1) Referenced inline via image syntax `![...](artifacts/rev_growth.chart.json)` (no PNG sibling)
    _write_chart_json(
        ws.root / "artifacts" / "rev_growth.chart.json",
        {
            "version": 1,
            "type": "dual_axis",
            "title": "营收规模与同比增速",
            "x_axis": {"categories": ["2022", "2023", "2024", "2025E"]},
            "y_axis": {"label": "营收", "unit": "亿元"},
            "y_axis_right": {"label": "YoY", "unit": "%"},
            "series": [
                {
                    "name": "营收",
                    "type": "bar",
                    "axis": "left",
                    "data": [96.4, 107.2, 238.6, 360.0],
                },
                {
                    "name": "同比增速",
                    "type": "line",
                    "axis": "right",
                    "data": [25.3, 11.2, 122.6, 50.9],
                },
            ],
            "source_note": "数据来源：DataHub",
        },
    )
    # 2) Referenced via link syntax `[毛利率趋势](artifacts/margin_trend.chart.json)` (no PNG sibling)
    _write_chart_json(
        ws.root / "artifacts" / "margin_trend.chart.json",
        {
            "version": 1,
            "type": "line",
            "title": "毛利率趋势",
            "x_axis": {"categories": ["2022", "2023", "2024"]},
            "y_axis": {"unit": "%"},
            "series": [{"name": "毛利率", "data": [29.3, 33.0, 35.1]}],
        },
    )
    # 3) Has an existing static PNG sibling -> must reuse static PNG without duplicating!
    static_png_path = ws.root / "artifacts" / "already_static.png"
    buf = io.BytesIO()
    PILImage.new("RGB", (320, 180), (15, 76, 129)).save(buf, format="PNG")
    static_png_bytes = buf.getvalue()
    static_png_path.write_bytes(static_png_bytes)
    _write_chart_json(
        ws.root / "artifacts" / "already_static.chart.json",
        {
            "version": 1,
            "type": "bar",
            "title": "已有静态图",
            "x_axis": {"categories": ["A", "B"]},
            "series": [{"name": "指标", "data": [10, 20]}],
        },
    )

    markdown = (
        "# 中际旭创深度分析\n\n"
        "## 一、核心结论\n\n"
        "光模块景气度高企，营收与毛利率双升 [S1]。\n\n"
        "![营收规模与同比增速](artifacts/rev_growth.chart.json)\n\n"
        "[毛利率趋势](artifacts/margin_trend.chart.json)\n"
    )
    orch = _FakeExportOrchestrator(ws, markdown=markdown)
    ctx = build_export_context(orch, "sess-chart-export")

    # 3 distinct charts total (rev_growth rendered, margin_trend rendered, already_static reused)
    assert len(ctx.charts) == 3
    by_fname = {c.filename: c for c in ctx.charts}
    assert set(by_fname) == {"rev_growth.png", "margin_trend.png", "already_static.png"}
    assert by_fname["rev_growth.png"].width == CHART_DEFAULT_WIDTH
    assert by_fname["already_static.png"].width == 320  # Reused existing static PNG!

    # DOCX contains embedded media PNGs
    docx_bytes, docx_chart_count = render_report_docx(ctx)
    assert docx_chart_count == 3
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zf:
        media_files = [name for name in zf.namelist() if name.startswith("word/media/")]
        assert len(media_files) >= 3

    # A4 PDF is valid and embeds all 3 charts
    pdf_bytes, pdf_chart_count = render_report_pdf(ctx)
    assert pdf_bytes.startswith(b"%PDF-")
    assert pdf_chart_count == 3

    # ZIP includes charts/<stem>.png for all 3 charts
    zip_bytes, zip_chart_count = render_report_zip(ctx, zip_formats=["md", "docx", "pdf"])
    assert zip_chart_count == 3
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as zf:
        names = set(zf.namelist())
        assert "charts/rev_growth.png" in names
        assert "charts/margin_trend.png" in names
        assert "charts/already_static.png" in names
        assert zf.read("charts/rev_growth.png").startswith(b"\x89PNG\r\n\x1a\n")
        assert zf.read("charts/already_static.png") == static_png_bytes


def test_exporters_reject_chart_json_path_traversal(tmp_path: Path):
    ws = SessionWorkspace("sess-sec", tmp_path / "sess-sec")
    orch = _FakeExportOrchestrator(
        ws,
        markdown="# 安全校验\n\n![evil](../../etc/passwd.chart.json)\n",
    )
    with pytest.raises(HarnessRuntimeError) as exc_info:
        build_export_context(orch, "sess-sec")
    assert exc_info.value.code == "workspace_path_denied"
    assert exc_info.value.status == 403


# ---------------------------------------------------------------------------
# 3. Explicit Completion Delivery Notification (`linkages.py`)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_completion_notification_skips_when_channel_ids_empty():
    called: list[Any] = []

    async def _never_called(channel: Any, event: Any) -> None:
        called.append((channel, event))

    res = await dispatch_completion_notification(
        SimpleNamespace(automations=SimpleNamespace(channels=object())),
        session_id="sess-quiet",
        title="未启用通知会话",
        summary="不应发送",
        status="completed",
        channel_ids=[],
        harness_name="Codex CLI",
        model="gpt-5.4",
        transport_factory=lambda _store: _never_called,
    )
    assert res["skipped"] is True
    assert res["reason"] == "no_channels"
    assert res["sent"] == 0
    assert called == []


@pytest.mark.asyncio
async def test_completion_notification_dispatches_and_handles_failures_safely():
    sent_payloads: list[tuple[dict[str, Any], dict[str, Any]]] = []

    class _FakeChannelStore:
        def get(self, cid: str) -> dict[str, Any]:
            if cid == "ch-feishu":
                return {"id": "ch-feishu", "name": "投研飞书群", "kind": "feishu", "enabled": True}
            if cid == "ch-disabled":
                return {
                    "id": "ch-disabled",
                    "name": "停用渠道",
                    "kind": "webhook",
                    "enabled": False,
                }
            if cid == "ch-boom":
                return {"id": "ch-boom", "name": "故障渠道", "kind": "webhook", "enabled": True}
            raise AutomationError("渠道不存在", "delivery_channel_not_found", 404)

    async def _fake_transport(channel: dict[str, Any], event: dict[str, Any]) -> None:
        if channel["id"] == "ch-boom":
            raise RuntimeError("upstream failed with Bearer sk-top-secret-999")
        sent_payloads.append((channel, event))

    research = SimpleNamespace(automations=SimpleNamespace(channels=_FakeChannelStore()))

    # 1) Clean success via FinGPTLinkageService.dispatch_completion_notification
    ok_res = await FinGPTLinkageService.dispatch_completion_notification(
        research,
        session_id="sess-notify-1",
        title="宁德时代季报跟踪",
        summary="# 核心结论\n\n动储出货超预期，毛利率维持高位。",
        status="completed",
        channel_ids=["ch-feishu", "ch-feishu"],
        harness_name="Antigravity",
        model="gemini-4-neon",
        transport_factory=lambda _store: _fake_transport,
    )
    assert ok_res["ok"] is True
    assert ok_res["skipped"] is False
    assert ok_res["sent"] == 1
    assert ok_res["total"] == 1
    assert ok_res["session_url"] == "#/fingpt?view=ask&session=sess-notify-1&harness=1"
    assert len(sent_payloads) == 1
    ch, ev = sent_payloads[0]
    assert ch["id"] == "ch-feishu"
    assert ev["session_id"] == "sess-notify-1"
    assert ev["session_url"] == "#/fingpt?view=ask&session=sess-notify-1&harness=1"
    assert "#/fingpt?view=ask&session=sess-notify-1&harness=1" in ev["summary"]
    assert "动储出货超预期" in ev["summary"]

    # 2) Mixed disabled / missing / crashing channels -> NEVER raises, zero secret leakage
    mixed_res = await dispatch_completion_notification(
        research,
        session_id="sess-notify-2",
        title="故障隔离测试",
        summary="测试容错",
        status="failed",
        channel_ids=["ch-feishu", "ch-disabled", "ch-missing", "ch-boom"],
        harness_name="DeepSeek Harness",
        model="deepseek-reasoner",
        transport_factory=lambda _store: _fake_transport,
    )
    assert mixed_res["ok"] is False
    assert mixed_res["skipped"] is False
    assert mixed_res["sent"] == 1
    assert mixed_res["total"] == 4
    by_ch = {r["channel_id"]: r for r in mixed_res["results"]}
    assert by_ch["ch-feishu"]["status"] == "sent"
    assert by_ch["ch-disabled"]["error_code"] == "delivery_channel_disabled"
    assert by_ch["ch-missing"]["error_code"] == "delivery_channel_not_found"
    assert by_ch["ch-boom"]["error_code"] == "delivery_failed"
    assert "sk-top-secret" not in json.dumps(mixed_res, ensure_ascii=False)

    # 3) Missing channel store -> graceful skip without raising
    unavail = await dispatch_completion_notification(
        SimpleNamespace(automations=None),
        session_id="sess-notify-3",
        title="无渠道服务",
        channel_ids=["ch-feishu"],
    )
    assert unavail["skipped"] is True
    assert unavail["reason"] == "delivery_channels_unavailable"
