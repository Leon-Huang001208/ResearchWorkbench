"""Publication-grade FinGPT report export tests (Track 4).

Covers:
(a) Deterministic high-DPI `.chart.json` v2 rendering (`line`, `bar`, `dual_axis`,
    `area`, `scatter`, multi-view, reference lines, CJK titles, Pillow fallback).
(b) `.docx` export: embeds rendered `.chart.json` & workspace figures (`w:drawing` /
    `word/media/`), renders caption & footnote without raw markdown leakage, converts
    `[S1]`, `[S2][S3]`, and `[1](#fg-source-1)` into native Word superscript runs
    (`w:vertAlign w:val="superscript"`), and appends a deduplicated humanized
    `参考文献与数据来源` section without raw machine dumps or duplicate bibliographies.
(c) `.pdf` export: produces valid A4 PDF (`%PDF-`) embedding rendered charts,
    superscript citations, and clean deduplicated references without errors.
(d) Graceful fallback when `.chart.json` is malformed, invalid schema, or missing.
"""

from __future__ import annotations

import io
import json
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

import pdfplumber
import pytest
from PIL import Image, ImageDraw

from app.research_web.fingpt_harness import chart_renderer as chart_renderer_mod
from app.research_web.fingpt_harness.chart_renderer import (
    CHART_DEFAULT_DPI,
    render_chart_file,
    render_chart_spec,
    render_chart_spec_png,
)
from app.research_web.fingpt_harness.chart_spec import (
    CHART_DEFAULT_HEIGHT,
    CHART_DEFAULT_WIDTH,
    ChartSpecError,
)
from app.research_web.fingpt_harness.exporters import (
    build_export_context,
    humanize_source_provider,
    humanize_source_title,
    render_report_docx,
    render_report_markdown,
    render_report_pdf,
)
from app.research_web.fingpt_harness.workspace import SessionWorkspace

_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _make_static_png(width: int = 360, height: int = 200) -> bytes:
    img = Image.new("RGB", (width, height), (248, 250, 252))
    draw = ImageDraw.Draw(img)
    draw.rectangle([24, 32, width - 24, height - 28], fill=(29, 78, 216))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


class _FakeExportOrch:
    def __init__(
        self,
        ws: SessionWorkspace,
        *,
        markdown: str,
        sources: list[dict[str, Any]],
        title: str = "宁德时代 2026Q3 深度研究报告",
    ) -> None:
        self._ws = ws
        self._markdown = markdown
        self._sources = sources
        self._title = title

    def _workspace(self, _sid: str) -> SessionWorkspace:
        return self._ws

    def detail(self, sid: str) -> dict[str, Any]:
        return {
            "id": sid,
            "title": self._title,
            "harness_id": "builtin-codex",
            "harness_name": "Codex CLI",
            "model": "gpt-5.4",
            "reasoning_effort": "high",
            "mode": "deep",
            "as_of": "2026-10-31",
            "messages": [
                {"role": "user", "turn_id": "t-pro-1", "text": "分析宁德时代盈利质量与估值"},
                {"role": "assistant", "turn_id": "t-pro-1", "text": self._markdown},
            ],
            "turns": [
                {
                    "turn_id": "t-pro-1",
                    "harness_id": "builtin-codex",
                    "harness_name": "Codex CLI",
                    "model": "gpt-5.4",
                    "reasoning_effort": "high",
                    "mode": "deep",
                    "duration_ms": 18200,
                    "token_usage": {
                        "input_tokens": 4100,
                        "output_tokens": 2200,
                        "total_tokens": 6300,
                    },
                }
            ],
            "sources": self._sources,
            "quality_summary": {},
        }


def _extract_docx_superscript_texts(docx_bytes: bytes) -> list[str]:
    """Parse word/document.xml and return text of every run with w:vertAlign w:val='superscript'."""
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    sup_texts: list[str] = []
    for r in root.iter(f"{_W_NS}r"):
        rpr = r.find(f"{_W_NS}rPr")
        if rpr is None:
            continue
        va = rpr.find(f"{_W_NS}vertAlign")
        if va is not None and va.attrib.get(f"{_W_NS}val") == "superscript":
            text = "".join(t.text or "" for t in r.iter(f"{_W_NS}t"))
            if text:
                sup_texts.append(text)
    return sup_texts


def _extract_docx_plain_text(docx_bytes: bytes) -> str:
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zf:
        root = ET.fromstring(zf.read("word/document.xml"))
    return "\n".join(
        "".join(t.text or "" for t in p.iter(f"{_W_NS}t")) for p in root.iter(f"{_W_NS}p")
    )


# ---------------------------------------------------------------------------
# (a) Deterministic High-DPI `.chart.json` v2 Rendering
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "spec",
    [
        {
            "version": 2,
            "type": "line",
            "title": "宁德时代季度毛利率走势",
            "subtitle": "2024Q1-2026Q3 单季口径",
            "x_axis": {
                "label": "报告期",
                "categories": ["2024Q1", "2024Q2", "2024Q3", "2025Q1", "2026Q3"],
            },
            "y_axis": {"label": "毛利率", "unit": "%"},
            "show_data_labels": True,
            "series": [
                {"name": "宁德时代", "data": [26.4, 26.6, 27.1, 27.5, 27.8], "badge": "27.8%"},
                {"name": "行业均值", "data": [20.1, 20.5, 20.8, None, 21.3]},
            ],
            "reference_lines": [
                {"value": 25.0, "label": "高盈利门槛 25%", "axis": "left", "style": "dashed"}
            ],
            "footnote": "数据来源：DataHub 财务报表 · 仅供研究参考",
        },
        {
            "version": 2,
            "type": "bar",
            "title": "锂电龙头营收与资本开支对比",
            "x_axis": {"categories": ["宁德时代", "比亚迪", "亿纬锂能", "国轩高科"]},
            "y_axis": {"label": "金额", "unit": "亿元"},
            "series": [
                {"name": "营业收入", "type": "bar", "data": [1042.5, 1896.2, 134.8, 86.4]},
                {"name": "归母净利润", "type": "bar", "data": [148.6, 116.2, 10.5, -2.4]},
            ],
            "footnote": "单位：亿元人民币",
        },
        {
            "version": 2,
            "type": "dual_axis",
            "title": "营收规模与同比增速双轴图",
            "subtitle": "柱状=左轴（亿元），折线=右轴（%）",
            "x_axis": {"categories": ["2023Q3", "2024Q3", "2025Q3", "2026Q3"]},
            "y_axis": {"label": "单季营收", "unit": "亿元"},
            "y_axis_right": {"label": "同比增速", "unit": "%"},
            "series": [
                {
                    "name": "单季营收",
                    "type": "bar",
                    "axis": "left",
                    "data": [1054.3, 922.8, 985.6, 1042.5],
                },
                {
                    "name": "营收 YoY",
                    "type": "line",
                    "axis": "right",
                    "data": [8.3, -12.5, 6.8, 5.8],
                },
            ],
            "reference_lines": [
                {"value": 0.0, "axis": "right", "style": "solid", "label": "零增速线"}
            ],
            "footnote": "数据来源：DataHub PIT 财报库",
        },
        {
            "version": 2,
            "type": "area",
            "title": "自由现金流累计趋势",
            "x_axis": {"categories": ["2022", "2023", "2024", "2025", "2026E"]},
            "y_axis": {"label": "自由现金流", "unit": "亿元"},
            "series": [
                {"name": "FCF", "type": "area", "data": [240.0, 510.2, 680.5, 792.1, 865.0]}
            ],
        },
        {
            "version": 2,
            "type": "scatter",
            "title": "全球电池企业 ROE 与估值分布",
            "x_axis": {"label": "ROE (%)"},
            "y_axis": {"label": "PE(TTM)", "unit": "x"},
            "series": [
                {
                    "name": "锂电龙头",
                    "type": "scatter",
                    "data": [
                        {"x": 24.1, "y": 18.2, "label": "宁德时代"},
                        {"x": 19.3, "y": 21.5, "label": "比亚迪"},
                        [14.2, 24.8, "LGES"],
                    ],
                }
            ],
        },
    ],
)
def test_chart_renderer_v2_types_produce_high_dpi_cjk_png(spec: dict[str, Any]) -> None:
    res = render_chart_spec(spec)
    assert res.engine == "matplotlib"
    assert res.png_bytes.startswith(b"\x89PNG\r\n\x1a\n")
    assert len(res.png_bytes) > 5_000
    assert res.width == CHART_DEFAULT_WIDTH
    assert res.height == CHART_DEFAULT_HEIGHT
    assert res.dpi == CHART_DEFAULT_DPI

    with Image.open(io.BytesIO(res.png_bytes)) as img:
        assert img.format == "PNG"
        assert img.size == (CHART_DEFAULT_WIDTH, CHART_DEFAULT_HEIGHT)
        dpi_info = img.info.get("dpi")
        assert dpi_info is not None and dpi_info[0] >= 180
        lo, hi = img.convert("L").getextrema()
        assert lo < 180 and hi == 255


def test_chart_renderer_multiview_and_pillow_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    multiview_spec = {
        "version": 2,
        "title": "宏观择时多视图净值",
        "footnote": "数据来源：RWB PIT 研究湖",
        "default_view": "nav",
        "views": [
            {
                "id": "nav",
                "label": "累计净值",
                "type": "line",
                "x_axis": {"categories": ["2024-01", "2024-06", "2024-12", "2025-06", "2026-06"]},
                "y_axis": {"label": "净值"},
                "series": [{"name": "策略净值", "data": [1.0, 1.12, 1.28, 1.44, 1.68]}],
            },
            {
                "id": "position",
                "label": "仓位与得分",
                "type": "dual_axis",
                "x_axis": {"categories": ["2024-01", "2024-06", "2024-12", "2025-06", "2026-06"]},
                "y_axis": {"label": "宏观得分"},
                "y_axis_right": {"label": "仓位", "unit": "%"},
                "series": [
                    {
                        "name": "宏观得分",
                        "type": "bar",
                        "axis": "left",
                        "data": [0.1, 0.4, 0.6, 0.3, 0.7],
                    },
                    {
                        "name": "目标仓位",
                        "type": "line",
                        "axis": "right",
                        "data": [40, 75, 90, 65, 95],
                    },
                ],
            },
        ],
    }

    chart_path = tmp_path / "macro_views.chart.json"
    chart_path.write_text(json.dumps(multiview_spec, ensure_ascii=False), encoding="utf-8")

    default_res = render_chart_file(chart_path)
    alt_res = render_chart_spec(multiview_spec, view_id="position")
    assert default_res.active_view_id == "nav"
    assert alt_res.active_view_id == "position"
    assert default_res.png_bytes != alt_res.png_bytes
    assert render_chart_spec_png(multiview_spec).startswith(b"\x89PNG\r\n\x1a\n")

    # Verify graceful Pillow fallback if matplotlib raises an unexpected runtime error
    def _boom(*_args: Any, **_kwargs: Any) -> bytes:
        raise RuntimeError("simulated agg crash")

    monkeypatch.setattr(chart_renderer_mod, "_render_matplotlib_png", _boom)
    fb_res = render_chart_spec(multiview_spec)
    assert fb_res.engine == "pillow"
    assert fb_res.png_bytes.startswith(b"\x89PNG\r\n\x1a\n")

    with pytest.raises(ChartSpecError):
        render_chart_file(tmp_path / "does_not_exist.chart.json")


# ---------------------------------------------------------------------------
# (b) & (c) Publication-Grade `.docx` & `.pdf` Export (Charts + Superscripts + Refs)
# ---------------------------------------------------------------------------


def test_pro_export_docx_and_pdf_embed_charts_superscripts_and_humanized_refs(
    tmp_path: Path,
) -> None:
    ws = SessionWorkspace("sess-pro-export", tmp_path / "sess-pro-export")
    chart_v2 = {
        "version": 2,
        "title": "宁德时代季度营收与毛利率走势",
        "subtitle": "2024Q3-2026Q3 财报口径",
        "footnote": "数据来源：DataHub PIT 财务快照 · 扣非口径",
        "default_view": "dual",
        "views": [
            {
                "id": "dual",
                "label": "双轴对比",
                "type": "dual_axis",
                "x_axis": {"categories": ["2024Q3", "2025Q3", "2026Q3"]},
                "y_axis": {"label": "营业收入", "unit": "亿元"},
                "y_axis_right": {"label": "毛利率", "unit": "%"},
                "series": [
                    {"name": "营收", "type": "bar", "axis": "left", "data": [922.8, 985.6, 1042.5]},
                    {"name": "毛利率", "type": "line", "axis": "right", "data": [27.1, 27.5, 27.8]},
                ],
                "reference_lines": [
                    {"value": 26.0, "axis": "right", "style": "dashed", "label": "基准 26%"}
                ],
            }
        ],
    }
    (ws.root / "artifacts" / "catl_dual.chart.json").write_text(
        json.dumps(chart_v2, ensure_ascii=False), encoding="utf-8"
    )
    (ws.root / "artifacts" / "valuation_band.png").write_bytes(_make_static_png())

    markdown = (
        "# 宁德时代 2026Q3 盈利质量深度研报\n\n"
        "## 一、核心结论\n\n"
        "公司 2026Q3 毛利率提升至 **27.8%** [S1]，结合行业装机追踪与海外储能放量 [S2][S3]，"
        "同时参见公告原文 [1](#fg-source-1) 与估值验证 [2](#fg-source-2)[3](#fg-source-3)。\n\n"
        "详见盈利拆解图：![宁德时代双轴盈利图](artifacts/catl_dual.chart.json) 以上趋势表明龙头溢价稳固。\n\n"
        "![估值分位走势](artifacts/valuation_band.png)\n"
    )

    # Includes raw DataHub tool title, raw machine-dump excerpt/title, and duplicate web source
    sources = [
        {
            "id": "S1",
            "source_kind": "datahub",
            "title": "DataHub · get_stock_financials (300750.SZ · financial_highlights)",
            "provider": "eastmoney_market",
            "dataset_id": "ds_catl_fin_q3",
            "as_of": "2026-10-31",
            "excerpt": "返回 24 条 DataHub 记录 · 字段: asset, name, gross_margin, roe",
        },
        {
            "id": "S2",
            "source_kind": "web",
            "title": "2026Q3 全球动力电池装机量排行榜",
            "provider": "cls",
            "url": "https://example.org/battery-rank-q3?utm_source=feed",
            "accessed_at": "2026-12-24T10:15:00Z",
        },
        {
            "id": "S3",
            "source_kind": "web",
            "title": "2026Q3 全球动力电池装机量排行榜",
            "provider": "cls",
            "url": "https://example.org/battery-rank-q3",
            "accessed_at": "2026-12-24T10:20:00Z",
        },
        {
            "id": "S4",
            "source_kind": "datahub",
            "title": "返回 12 条 DataHub 记录 · 字段: asset, name, close, pe_ttm",
            "provider": "ext_alphadesk",
            "dataset_id": "ds_catl_quote",
            "as_of": "2026-10-31",
        },
    ]

    orch = _FakeExportOrch(ws, markdown=markdown, sources=sources)
    ctx = build_export_context(orch, "sess-pro-export", include_charts=True)

    # Deduplicated 4 raw sources -> 3 clean unique sources (S2 & S3 merged)
    assert len(ctx.sources) == 3
    assert (
        humanize_source_title(sources[0]["title"], source_kind="datahub")
        == "财务报表 · 300750.SZ · 财务摘要"
    )
    assert humanize_source_provider(sources[0]) == "东方财富"
    assert humanize_source_provider(sources[3]) == "AlphaDesk"
    assert "字段:" not in humanize_source_title(sources[3]["title"], source_kind="datahub")

    # 1) DOCX verification
    docx_bytes, docx_charts = render_report_docx(ctx)
    assert docx_charts == 2
    with zipfile.ZipFile(io.BytesIO(docx_bytes)) as zf:
        media_files = [n for n in zf.namelist() if n.startswith("word/media/")]
        assert len(media_files) == 2
        doc_xml = zf.read("word/document.xml").decode("utf-8")
        assert "w:drawing" in doc_xml
        assert 'w:val="superscript"' in doc_xml
        assert "![宁德时代双轴盈利图]" not in doc_xml
        assert "artifacts/catl_dual.chart.json" not in doc_xml
        assert "字段: asset" not in doc_xml

    sup_runs = _extract_docx_superscript_texts(docx_bytes)
    assert "1" in sup_runs
    # S2 and S3 deduplicated into bibliography #2, so `[S2][S3]` collapses cleanly to `2`
    assert "2" in sup_runs
    # Check caption + chart footnote + clean humanized bibliography entries [1]..[3]
    plain_docx = _extract_docx_plain_text(docx_bytes)
    assert "图 1：宁德时代双轴盈利图" in plain_docx
    assert "数据来源：DataHub PIT 财务快照 · 扣非口径" in plain_docx
    assert "参考文献与数据来源" in plain_docx
    assert "[1] 财务报表 · 300750.SZ · 财务摘要" in plain_docx
    assert "东方财富" in plain_docx
    assert "[2] 2026Q3 全球动力电池装机量排行榜" in plain_docx
    assert "https://example.org/battery-rank-q3" in plain_docx
    assert "[3] DataHub 数据快照" in plain_docx
    assert "AlphaDesk" in plain_docx
    assert "字段: asset" not in plain_docx

    # 2) PDF verification
    pdf_bytes, pdf_charts = render_report_pdf(ctx)
    assert pdf_charts == 2
    assert pdf_bytes.startswith(b"%PDF-")
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        assert len(pdf.pages) >= 2
        total_images = sum(len(p.images) for p in pdf.pages)
        assert total_images >= 2
        all_pdf_text = "\n".join(p.extract_text() or "" for p in pdf.pages)
        assert "![宁德时代双轴盈利图]" not in all_pdf_text
        assert "catl_dual.chart.json" not in all_pdf_text
        assert "图 1：宁德时代双轴盈利图" in all_pdf_text
        assert "参考文献与数据来源" in all_pdf_text
        assert "财务报表 · 300750.SZ · 财务摘要" in all_pdf_text
        assert "字段: asset" not in all_pdf_text


def test_pro_export_multi_citation_cluster_and_no_duplicate_bibliography(tmp_path: Path) -> None:
    ws = SessionWorkspace("sess-dedup-bib", tmp_path / "sess-dedup-bib")
    sources = [
        {
            "id": "S1",
            "source_kind": "datahub",
            "title": "get_stock_quote (600519.SH)",
            "provider": "wind",
            "dataset_id": "ds_600519_quote",
            "as_of": "2026-10-31",
        },
        {
            "id": "S2",
            "source_kind": "web",
            "title": "白酒行业渠道库存周报",
            "provider": "wallstreetcn",
            "url": "https://example.org/baijiu-weekly",
            "accessed_at": "2026-12-20T08:00:00Z",
        },
        {
            "id": "S3",
            "source_kind": "document",
            "title": "贵州茅台2026三季报.pdf",
            "provider": "Workspace",
        },
    ]

    # Case 1: Markdown WITHOUT bibliography -> multi-citations become `2,3` & `1,2`, bibliography auto-appended once
    md_without_bib = (
        "# 贵州茅台跟踪报告\n\n"
        "最新估值具安全边际 [S1]，渠道库存改善 [S2][S3]，交叉印证 [S1、S3]，详见锚点 [1](#fg-source-1)[2](#fg-source-2)。\n"
    )
    orch1 = _FakeExportOrch(ws, markdown=md_without_bib, sources=sources, title="贵州茅台跟踪报告")
    ctx1 = build_export_context(orch1, "sess-dedup-bib", include_charts=False)
    docx1, _ = render_report_docx(ctx1)
    sup_runs = _extract_docx_superscript_texts(docx1)
    assert "1" in sup_runs
    assert "2,3" in sup_runs
    assert "1,3" in sup_runs
    assert "1,2" in sup_runs
    plain1 = _extract_docx_plain_text(docx1)
    assert plain1.count("参考文献与数据来源") == 1

    # Case 2: Markdown ALREADY ending with `## 参考文献与数据来源` -> must NOT duplicate in MD/DOCX/PDF!
    md_with_bib = (
        "# 贵州茅台跟踪报告\n\n"
        "核心结论 [S1][S2]。\n\n"
        "## 参考文献与数据来源\n\n"
        "- [1] 个股行情 · 600519.SH（DataHub · Wind · 2026-10-31）\n"
        "- [2] 白酒行业渠道库存周报（外部网页 · 华尔街见闻 · https://example.org/baijiu-weekly）\n"
        "- [3] 贵州茅台2026三季报.pdf（附件 / 库文档）\n"
    )
    orch2 = _FakeExportOrch(ws, markdown=md_with_bib, sources=sources, title="贵州茅台跟踪报告")
    ctx2 = build_export_context(orch2, "sess-dedup-bib", include_charts=False)

    md_bytes = render_report_markdown(ctx2).decode("utf-8")
    assert md_bytes.count("参考文献与数据来源") == 1

    docx2, _ = render_report_docx(ctx2)
    assert _extract_docx_plain_text(docx2).count("参考文献与数据来源") == 1

    pdf2, _ = render_report_pdf(ctx2)
    assert pdf2.startswith(b"%PDF-")
    with pdfplumber.open(io.BytesIO(pdf2)) as pdf:
        pdf_text = "\n".join(p.extract_text() or "" for p in pdf.pages)
        assert pdf_text.count("参考文献与数据来源") == 1


# ---------------------------------------------------------------------------
# (d) Graceful Fallback on Malformed / Missing `.chart.json`
# ---------------------------------------------------------------------------


def test_pro_export_graceful_fallback_on_malformed_and_missing_chart_json(tmp_path: Path) -> None:
    ws = SessionWorkspace("sess-bad-chart", tmp_path / "sess-bad-chart")
    (ws.root / "artifacts" / "broken_syntax.chart.json").write_text(
        "{not valid json", encoding="utf-8"
    )
    (ws.root / "artifacts" / "invalid_schema.chart.json").write_text(
        json.dumps({"version": 2, "type": "unsupported_3d_pie", "series": []}),
        encoding="utf-8",
    )

    markdown = (
        "# 图表容错测试报告\n\n"
        "以下三张图表分别对应语法损坏、Schema 非法、文件缺失场景：\n\n"
        "![损坏图](artifacts/broken_syntax.chart.json)\n\n"
        "![非法图](artifacts/invalid_schema.chart.json)\n\n"
        "段内缺失引用 ![缺失图](artifacts/missing_chart.chart.json) 不应残留原始语法。\n"
    )
    orch = _FakeExportOrch(ws, markdown=markdown, sources=[], title="图表容错测试报告")
    ctx = build_export_context(orch, "sess-bad-chart", include_charts=True)
    assert ctx.charts == []

    docx_bytes, docx_charts = render_report_docx(ctx)
    assert docx_charts == 0
    plain_docx = _extract_docx_plain_text(docx_bytes)
    assert "![损坏图]" not in plain_docx
    assert "broken_syntax.chart.json" not in plain_docx
    assert "missing_chart.chart.json" not in plain_docx
    assert "图表暂不可用：损坏图" in plain_docx
    assert "图表暂不可用：非法图" in plain_docx
    assert "图表暂不可用：缺失图" in plain_docx

    pdf_bytes, pdf_charts = render_report_pdf(ctx)
    assert pdf_charts == 0
    assert pdf_bytes.startswith(b"%PDF-")
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as pdf:
        pdf_text = "\n".join(p.extract_text() or "" for p in pdf.pages)
        assert "![损坏图]" not in pdf_text
        assert "broken_syntax.chart.json" not in pdf_text
        assert "图表暂不可用：损坏图" in pdf_text
        assert "图表暂不可用：缺失图" in pdf_text
