"""Offline unit & integration tests for FinGPT V3-M4 styled Excel/CSV previews, workspace metadata, and `.chart.json` v2."""

from __future__ import annotations

import io
import json
import math
import time
import zipfile
from pathlib import Path
from typing import Any

import httpx
import openpyxl
import pytest
from fastapi import FastAPI
from openpyxl.styles import Alignment, Font, PatternFill
from PIL import Image as PILImage

from app.research_web.fingpt_harness.chart_spec import (
    CHART_DEFAULT_HEIGHT,
    CHART_DEFAULT_WIDTH,
    CHART_SPEC_MAX_POINTS,
    CHART_SPEC_MAX_REF_LINES,
    CHART_SPEC_MAX_VIEWS,
    ChartSpecError,
    parse_chart_spec,
    render_chart_png,
    resolve_chart_view,
)
from app.research_web.fingpt_harness.events import HarnessRuntimeError
from app.research_web.fingpt_harness.exporters import (
    build_export_context,
    render_report_docx,
    render_report_pdf,
)
from app.research_web.fingpt_harness.orchestrator import (
    FinGPTHarnessOrchestrator,
    build_mode_instructions,
)
from app.research_web.fingpt_harness.routes import create_router
from app.research_web.fingpt_harness.workspace import SessionWorkspace
from app.research_web.store import Store


class _StubHarnessRegistry:
    def __init__(self, entries: dict[str, dict[str, Any]]) -> None:
        self._entries = entries

    def is_allowed(self) -> bool:
        return True

    def get_harness(self, harness_id: str) -> dict[str, Any] | None:
        entry = self._entries.get(harness_id)
        return dict(entry) if entry is not None else None

    def resolve_for_fingpt(
        self,
        harness_id: str | None = None,
        model: str | None = None,
        *,
        reasoning_effort: str | None = None,
        require_ready: bool = True,
    ) -> dict[str, Any]:
        hid = harness_id or "builtin-codex"
        entry = self._entries.get(hid)
        if entry is None:
            raise HarnessRuntimeError("not found", "harness_not_found", 404)
        out = dict(entry)
        if model:
            out["model"] = model
        if reasoning_effort:
            out["reasoning_effort"] = reasoning_effort
        return out


def _make_v3_m4_app(
    tmp_path: Path,
    *,
    service_only: bool = False,
) -> tuple[FastAPI, Store, FinGPTHarnessOrchestrator]:
    store = Store(tmp_path / "store")
    registry = _StubHarnessRegistry(
        {
            "builtin-codex": {
                "id": "builtin-codex",
                "name": "Codex CLI",
                "kind": "local_cli",
                "adapter_type": "codex",
                "enabled": True,
                "status": "ready",
                "default_model": "gpt-5.4",
                "command": "codex",
            }
        }
    )
    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=registry,
        service_only=service_only,
    )
    app = FastAPI()

    class _ResearchState:
        pass

    state = _ResearchState()
    state.store = store  # type: ignore[attr-defined]
    state.harness_registry = registry  # type: ignore[attr-defined]
    state.fingpt_harness = orch  # type: ignore[attr-defined]
    state.service_only = service_only  # type: ignore[attr-defined]
    app.state.research = state
    app.include_router(create_router())
    return app, store, orch


def _build_styled_multisheet_xlsx() -> bytes:
    wb = openpyxl.Workbook()

    # Sheet 1: Styled KPI & merged banner
    ws1 = wb.active
    assert ws1 is not None
    ws1.title = "总览看板"
    ws1.merge_cells("A1:D1")
    ws1["A1"] = "宏观轮动策略收益总览"
    ws1["A1"].font = Font(bold=True, color="FFFFFF")
    ws1["A1"].fill = PatternFill("solid", fgColor="1D4ED8")
    ws1["A1"].alignment = Alignment(horizontal="center")
    ws1.row_dimensions[1].height = 28.0

    ws1["A2"] = "口径：2022-2026 实证"
    ws1["A2"].font = Font(italic=True, color="64748B")

    headers = ["策略", "累计收益", "最大回撤", "期末净值(元)"]
    for col_idx, label in enumerate(headers, start=1):
        cell = ws1.cell(row=3, column=col_idx, value=label)
        cell.font = Font(bold=True, color="0F172A")
        cell.fill = PatternFill("solid", fgColor="E2E8F0")
        cell.alignment = Alignment(horizontal="center")

    ws1.append(["纯宏观", 1.1428, -0.0685, 2142800.5])
    ws1.append(["基准", 0.3210, -0.1820, 1321000.0])

    for r in (4, 5):
        ws1.cell(row=r, column=2).number_format = "0.00%"
        ws1.cell(row=r, column=3).number_format = "0.00%"
        ws1.cell(row=r, column=4).number_format = "¥#,##0.00"

    ws1["B4"].fill = PatternFill("solid", fgColor="FEF3C7")
    ws1["B4"].font = Font(bold=True, color="DC2626")
    ws1.column_dimensions["A"].width = 22.0
    ws1.column_dimensions["D"].width = 18.0

    # Sheet 2: Monthly table
    ws2 = wb.create_sheet("月度明细")
    ws2.append(["月份", "宏观得分", "目标仓位"])
    ws2.append(["2026-01", 0.42, 0.85])
    ws2.append(["2026-02", -0.08, 0.20])

    # Sheet 3: Large wide table for bounded truncation tests (25 rows x 14 cols)
    ws3 = wb.create_sheet("大宽表")
    ws3.append([f"指标_{c}" for c in range(1, 15)])
    for r in range(1, 25):
        ws3.append([r * 10 + c for c in range(1, 15)])

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _build_v2_multiview_nav_spec(n_points: int = 1200) -> dict[str, Any]:
    dates = [f"2022-{(i // 30) % 12 + 1:02d}-{i % 28 + 1:02d}" for i in range(n_points)]
    nav_macro = [round(1.0 + 0.00095 * i + 0.04 * math.sin(i / 25.0), 4) for i in range(n_points)]
    nav_bench = [round(1.0 + 0.00028 * i + 0.03 * math.cos(i / 31.0), 4) for i in range(n_points)]
    score_vals = [round(0.35 * math.sin(i / 40.0), 4) for i in range(24)]
    pos_vals = [round(max(0.0, min(1.0, 0.5 + 0.45 * math.sin(i / 40.0))), 2) for i in range(24)]
    months = [f"2025-{m:02d}" for m in range(1, 13)] + [f"2026-{m:02d}" for m in range(1, 13)]

    return {
        "version": 2,
        "title": "宏观择时组合净值与信号监控",
        "subtitle": "2022 年至今高频净值对比",
        "footnote": "数据来源：DataHub PIT 实证湖 · 日频回测净值（扣费后）",
        "default_view": "since_2022",
        "views": [
            {
                "id": "since_2022",
                "label": "2022 年起",
                "chart_type": "line",
                "categories": dates,
                "y_label": "累计净值",
                "series": [
                    {
                        "name": "纯宏观",
                        "data": nav_macro,
                        "badge": "114.28%",
                        "data_labels": True,
                    },
                    {
                        "name": "沪深300",
                        "data": nav_bench,
                        "badge": "32.10%",
                    },
                ],
                "reference_lines": [
                    {"value": 1.0, "label": "基准线 1.0", "axis": "left", "style": "dashed"}
                ],
            },
            {
                "id": "signal_score",
                "label": "得分",
                "chart_type": "dual_axis",
                "categories": months,
                "y_label": "宏观得分",
                "y2_label": "目标仓位",
                "show_data_labels": True,
                "series": [
                    {
                        "name": "综合得分",
                        "type": "line",
                        "axis": "left",
                        "data": score_vals,
                        "badge": "0.18",
                    },
                    {
                        "name": "目标仓位",
                        "type": "bar",
                        "axis": "right",
                        "data": pos_vals,
                        "badge": "80%",
                    },
                ],
                "reference_lines": [
                    {"value": -0.05, "label": "退出阈值 -0.05", "axis": "left", "style": "dashed"},
                    {"value": 0.5, "label": "半仓线", "axis": "right", "style": "solid"},
                ],
            },
        ],
    }


# ---------------------------------------------------------------------------
# 1. Styled Multi-Sheet `.xlsx` + `.csv`/`.tsv` Preview + Security & Primary Gate
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_styled_multisheet_xlsx_and_csv_preview_endpoints(tmp_path: Path) -> None:
    app, store, orch = _make_v3_m4_app(tmp_path)
    detail = orch.create_session(harness_id="builtin-codex", title="V3-M4 Preview Test")
    sid = detail["id"]
    ws = SessionWorkspace(sid, store.directory(sid))

    # Write styled multi-sheet `.xlsx`
    xlsx_path = ws.root / "artifacts" / "macro_dashboard.xlsx"
    xlsx_path.write_bytes(_build_styled_multisheet_xlsx())

    # Write UTF-8-SIG CSV & GB18030 CSV & TSV & large CSV (> 128 KiB raw_text)
    (ws.root / "artifacts" / "raw").mkdir(parents=True, exist_ok=True)
    (ws.root / "artifacts" / "raw" / "utf8_bom.csv").write_bytes(
        "\ufeff代码,名称,最新价,涨跌幅,成交额,换手率\n"
        "600519.SH,贵州茅台,1520.5,1.25%,38.2,0.41%\n"
        "000858.SZ,五粮液,141.2,-0.55%,21.6,0.88%\n"
        "000568.SZ,泸州老窖,136.8,0.82%,14.3,0.72%\n".encode("utf-8")
    )
    (ws.root / "artifacts" / "raw" / "gbk_table.csv").write_bytes(
        "行业,权重,超额收益\n食品饮料,18.5%,4.2%\n银行,12.0%,1.8%\n".encode("gb18030")
    )
    (ws.root / "artifacts" / "raw" / "factors.tsv").write_text(
        "因子\tIC\tIR\n动量\t0.062\t2.41\n估值\t0.048\t1.95\n",
        encoding="utf-8",
    )
    large_csv_lines = ["col_a,col_b"] + [f"row_{i},{'X' * 120}" for i in range(1400)]
    (ws.root / "artifacts" / "raw" / "large.csv").write_text(
        "\n".join(large_csv_lines),
        encoding="utf-8",
    )

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1) Styled `.xlsx` via `/files/{rel_path:path}/preview`
        r_xlsx = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/files/artifacts/macro_dashboard.xlsx/preview"
        )
        assert r_xlsx.status_code == 200
        d1 = r_xlsx.json()
        assert d1["kind"] == "table"
        assert d1["table_format"] == "xlsx"
        assert d1["sheet_names"] == ["总览看板", "月度明细", "大宽表"]
        assert d1["sheet_count"] == 3
        assert d1["active_sheet"] == "总览看板"

        grid = d1["grid"]
        assert grid["row_count"] == 5
        assert grid["col_count"] == 4
        assert grid["truncated_rows"] is False
        assert grid["truncated_cols"] is False
        assert grid["merged_cells"] == [{"r": 0, "c": 0, "row_span": 1, "col_span": 4}]
        assert len(grid["column_widths"]) == 4
        assert all(72 <= w <= 320 for w in grid["column_widths"])
        assert grid["row_heights"][0] is not None and grid["row_heights"][0] >= 28

        # Row 0 banner cell style
        banner = grid["rows"][0][0]
        assert banner["v"] == "宏观轮动策略收益总览"
        assert banner["bold"] is True
        assert banner["fg"] == "#FFFFFF"
        assert banner["bg"] == "#1D4ED8"
        assert banner["align"] == "center"

        # Row 1 italic note
        sub = grid["rows"][1][0]
        assert sub["italic"] is True
        assert sub["fg"] == "#64748B"

        # Row 3 KPI cell with percentage + fill + font color + currency cell
        kpi = grid["rows"][3][1]
        assert kpi["v"] == "114.28%"
        assert kpi["is_num"] is True
        assert kpi["bold"] is True
        assert kpi["bg"] == "#FEF3C7"
        assert kpi["fg"] == "#DC2626"
        assert kpi["num_fmt"] == "0.00%"

        nav_cell = grid["rows"][3][3]
        assert nav_cell["v"] == "¥2,142,800.50"
        assert nav_cell["is_num"] is True

        # 2) Same `.xlsx` via alias `/file-preview?path=...&sheet=月度明细`
        r_sheet2 = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/file-preview",
            params={"path": "artifacts/macro_dashboard.xlsx", "sheet": "月度明细"},
        )
        assert r_sheet2.status_code == 200
        d2 = r_sheet2.json()
        assert d2["active_sheet"] == "月度明细"
        assert d2["columns"] == ["月份", "宏观得分", "目标仓位"]
        assert d2["rows"][0] == ["2026-01", "0.42", "0.85"]

        # 3) Bounded row/col truncation on `大宽表`
        r_trunc = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/file-preview",
            params={
                "path": "artifacts/macro_dashboard.xlsx",
                "sheet": "大宽表",
                "max_rows": 5,
                "max_cols": 4,
            },
        )
        assert r_trunc.status_code == 200
        dt = r_trunc.json()
        assert dt["total_cols"] == 14
        assert dt["truncated"] is True
        assert dt["truncated_cols"] is True
        assert dt["grid"]["row_count"] == 5
        assert dt["grid"]["col_count"] == 4
        assert dt["grid"]["total_rows"] == 25
        assert dt["grid"]["total_cols"] == 14
        assert dt["grid"]["truncated_rows"] is True
        assert dt["grid"]["truncated_cols"] is True

        # 4) UTF-8-SIG CSV with `max_rows` & `max_cols` + `raw_text`
        r_csv = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/file-preview",
            params={"path": "artifacts/raw/utf8_bom.csv", "max_rows": 2, "max_cols": 4},
        )
        assert r_csv.status_code == 200
        c1 = r_csv.json()
        assert c1["kind"] == "table"
        assert c1["table_format"] == "csv"
        assert c1["headers"] == ["代码", "名称", "最新价", "涨跌幅"]
        assert c1["columns"] == c1["headers"]
        assert len(c1["rows"]) == 2
        assert c1["total_rows"] == 3
        assert c1["total_cols"] == 6
        assert c1["truncated"] is True
        assert c1["truncated_cols"] is True
        assert "贵州茅台" in c1["raw_text"]
        assert c1["raw_truncated"] is False

        # 5) GB18030 CSV fallback
        r_gbk = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/file-preview",
            params={"path": "artifacts/raw/gbk_table.csv"},
        )
        assert r_gbk.status_code == 200
        cg = r_gbk.json()
        assert cg["headers"] == ["行业", "权重", "超额收益"]
        assert cg["rows"][0] == ["食品饮料", "18.5%", "4.2%"]
        assert "食品饮料" in cg["raw_text"]

        # 6) TSV format
        r_tsv = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/file-preview",
            params={"path": "artifacts/raw/factors.tsv"},
        )
        assert r_tsv.status_code == 200
        ct = r_tsv.json()
        assert ct["table_format"] == "tsv"
        assert ct["headers"] == ["因子", "IC", "IR"]
        assert ct["rows"][0] == ["动量", "0.062", "2.41"]

        # 7) Large CSV raw_text capped at 128 KiB
        r_big = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/file-preview",
            params={"path": "artifacts/raw/large.csv", "max_rows": 10},
        )
        assert r_big.status_code == 200
        cb = r_big.json()
        assert cb["raw_truncated"] is True
        assert len(cb["raw_text"].encode("utf-8")) <= 128 * 1024

        # 8) Traversal, absolute path, symlink, and missing file protection on `/file-preview`
        outside = tmp_path / "secret.csv"
        outside.write_text("a,b\n1,2\n", encoding="utf-8")
        (ws.root / "artifacts" / "evil_link.csv").symlink_to(outside)

        for bad_path in (
            "../secret.csv",
            "artifacts/../../secret.csv",
            "/etc/passwd",
            "artifacts/evil_link.csv",
        ):
            r_bad = await client.get(
                f"/api/research/fingpt-harness/sessions/{sid}/file-preview",
                params={"path": bad_path},
            )
            assert r_bad.status_code == 403
            assert r_bad.json()["error"]["code"] == "workspace_path_denied"

        r_missing = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/file-preview",
            params={"path": "artifacts/does_not_exist.xlsx"},
        )
        assert r_missing.status_code == 404
        assert r_missing.json()["error"]["code"] == "workspace_file_not_found"

    await orch.close()


@pytest.mark.asyncio
async def test_xlsx_zip_bomb_budget_and_primary_only_403(tmp_path: Path) -> None:
    app, store, orch = _make_v3_m4_app(tmp_path)
    detail = orch.create_session(harness_id="builtin-codex", title="Zip Guard Test")
    sid = detail["id"]
    ws = SessionWorkspace(sid, store.directory(sid))

    # Craft a highly-compressed zip-bomb `.xlsx` exceeding 32 MiB uncompressed
    bomb_path = ws.root / "artifacts" / "bomb.xlsx"
    with zipfile.ZipFile(bomb_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/worksheets/sheet1.xml", b"0" * (33 * 1024 * 1024))

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_bomb = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/file-preview",
            params={"path": "artifacts/bomb.xlsx"},
        )
        assert r_bomb.status_code == 413
        assert r_bomb.json()["error"]["code"] == "preview_too_large"
    await orch.close()

    # Non-primary (`service_only=True`) rejected with 403 external_harness_forbidden
    app_ro, _, orch_ro = _make_v3_m4_app(tmp_path / "ro", service_only=True)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app_ro), base_url="http://test"
    ) as client:
        r_forbid = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/file-preview",
            params={"path": "artifacts/macro_dashboard.xlsx"},
        )
        assert r_forbid.status_code == 403
        assert r_forbid.json()["error"]["code"] == "external_harness_forbidden"
    await orch_ro.close()


# ---------------------------------------------------------------------------
# 2. `.chart.json` v2 Multi-View Protocol + Pillow HD PNG + DOCX/PDF Export
# ---------------------------------------------------------------------------


def test_chart_spec_v2_multiview_validation_and_pillow_rendering() -> None:
    # v1 remains version 1 and 100% backward compatible
    v1_norm = parse_chart_spec(
        {
            "version": 1,
            "type": "line",
            "title": "旧版单视图图表",
            "x_axis": {"categories": ["2023", "2024", "2025"]},
            "series": [{"name": "营收", "data": [100, 120, 145]}],
            "source_note": "DataHub",
        }
    )
    assert v1_norm["version"] == 1
    assert "views" not in v1_norm

    # v2 multi-view spec with 1,200 daily NAV points, badges, reference lines, data labels, footnote
    raw_v2 = _build_v2_multiview_nav_spec(n_points=1200)
    norm_v2 = parse_chart_spec(raw_v2)
    assert norm_v2["version"] == 2
    assert norm_v2["default_view"] == "since_2022"
    assert len(norm_v2["views"]) == 2
    assert norm_v2["footnote"].startswith("数据来源：DataHub")
    # Top-level series auto-populated from default_view for v1 readers
    assert len(norm_v2["series"]) == 2
    assert norm_v2["series"][0]["badge"] == "114.28%"
    assert len(norm_v2["series"][0]["data"]) == 1200
    assert norm_v2["reference_lines"][0]["value"] == 1.0
    assert norm_v2["reference_lines"][0]["style"] == "dashed"

    # Resolve second view explicitly
    v_sig = resolve_chart_view(norm_v2, view_id="signal_score")
    assert v_sig["type"] == "dual_axis"
    assert v_sig["y_axis"]["label"] == "宏观得分"
    assert v_sig["y_axis_right"]["label"] == "目标仓位"
    assert len(v_sig["reference_lines"]) == 2

    # Render both views to HD PNG and verify performance + distinct visual output
    t0 = time.monotonic()
    png_default = render_chart_png(norm_v2)
    elapsed = time.monotonic() - t0
    assert elapsed < 3.0
    assert png_default.startswith(b"\x89PNG\r\n\x1a\n")

    png_signal = render_chart_png(norm_v2, view_id="signal_score")
    assert png_signal.startswith(b"\x89PNG\r\n\x1a\n")
    assert png_default != png_signal

    for blob in (png_default, png_signal):
        with PILImage.open(io.BytesIO(blob)) as img:
            assert img.format == "PNG"
            assert img.size == (CHART_DEFAULT_WIDTH, CHART_DEFAULT_HEIGHT)
            extrema = img.convert("L").getextrema()
            assert extrema[0] < 200 and extrema[1] == 255


def test_chart_spec_v2_enforces_view_refline_and_point_limits() -> None:
    with pytest.raises(ChartSpecError) as exc_views:
        parse_chart_spec(
            {
                "title": "too many views",
                "views": [
                    {"id": f"v{i}", "label": f"V{i}", "series": [{"name": "a", "data": [1, 2]}]}
                    for i in range(CHART_SPEC_MAX_VIEWS + 1)
                ],
            }
        )
    assert exc_views.value.code == "chart_too_many_views"

    with pytest.raises(ChartSpecError) as exc_refs:
        parse_chart_spec(
            {
                "title": "too many refs",
                "series": [{"name": "a", "data": [1, 2]}],
                "reference_lines": [
                    {"value": float(i)} for i in range(CHART_SPEC_MAX_REF_LINES + 1)
                ],
            }
        )
    assert exc_refs.value.code == "chart_too_many_reference_lines"

    with pytest.raises(ChartSpecError) as exc_pts:
        parse_chart_spec(
            {
                "title": "too many points",
                "series": [{"name": "a", "data": list(range(CHART_SPEC_MAX_POINTS + 1))}],
            }
        )
    assert exc_pts.value.code == "chart_too_many_points"


@pytest.mark.asyncio
async def test_chart_v2_preview_route_and_docx_pdf_export(tmp_path: Path) -> None:
    app, store, orch = _make_v3_m4_app(tmp_path)
    detail = orch.create_session(harness_id="builtin-codex", title="Chart V2 Export")
    sid = detail["id"]
    ws = SessionWorkspace(sid, store.directory(sid))

    v2_spec = _build_v2_multiview_nav_spec(n_points=1000)
    chart_file = ws.root / "artifacts" / "macro_nav.chart.json"
    chart_file.write_text(json.dumps(v2_spec, ensure_ascii=False), encoding="utf-8")

    # Structured preview returns normalized v2 chart_spec
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_chart = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/file-preview",
            params={"path": "artifacts/macro_nav.chart.json"},
        )
        assert r_chart.status_code == 200
        payload = r_chart.json()
        assert payload["kind"] == "chart"
        assert payload["preview_kind"] == "chart_json"
        assert payload["chart_spec"]["version"] == 2
        assert len(payload["chart_spec"]["views"]) == 2
        assert len(payload["chart_spec"]["series"][0]["data"]) == 1000

    # DOCX and A4 PDF export embed Pillow HD PNG of the v2 multi-view chart
    class _FakeExportOrch:
        def _workspace(self, _sid: str) -> SessionWorkspace:
            return ws

        def detail(self, _sid: str) -> dict[str, Any]:
            return {
                "id": sid,
                "title": "宏观择时深度复盘",
                "harness_id": "builtin-codex",
                "harness_name": "Codex CLI",
                "model": "gpt-5.4",
                "mode": "deep",
                "as_of": "2026-12-25",
                "messages": [
                    {"role": "user", "turn_id": "t1", "text": "生成宏观择时净值图"},
                    {
                        "role": "assistant",
                        "turn_id": "t1",
                        "text": (
                            "## 核心结论\n\n"
                            "纯宏观择时组合 2022 年至今累计收益 **114.28%**。\n\n"
                            "![宏观择时净值](artifacts/macro_nav.chart.json)\n"
                        ),
                    },
                ],
                "turns": [],
                "sources": [],
                "quality_summary": {},
            }

    ctx = build_export_context(_FakeExportOrch(), sid, include_charts=True)
    assert len(ctx.charts) == 1
    assert ctx.charts[0].raw_bytes.startswith(b"\x89PNG\r\n\x1a\n")

    docx_bytes, docx_charts = render_report_docx(ctx)
    assert docx_charts == 1
    with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as zf:
        media_files = [name for name in zf.namelist() if name.startswith("word/media/")]
        assert len(media_files) >= 1

    pdf_bytes, pdf_charts = render_report_pdf(ctx)
    assert pdf_charts == 1
    assert pdf_bytes.startswith(b"%PDF-")
    assert len(pdf_bytes) > 5000

    await orch.close()


# ---------------------------------------------------------------------------
# 3. Workspace File Tree Metadata & Orchestrator Prompt Guidance
# ---------------------------------------------------------------------------


def test_workspace_list_files_metadata_and_prompt_guidance(tmp_path: Path) -> None:
    ws = SessionWorkspace("sess-tree-01", tmp_path / "sess-tree-01")
    (ws.root / "artifacts" / "notes").mkdir(parents=True, exist_ok=True)
    (ws.root / "artifacts" / "raw").mkdir(parents=True, exist_ok=True)
    (ws.root / "artifacts" / "notes" / "1.1_macro.md").write_text("# 笔记\n", encoding="utf-8")
    (ws.root / "artifacts" / "raw" / "daily.csv").write_text(
        "d,v\n2026-01-01,1\n", encoding="utf-8"
    )
    (ws.root / "artifacts" / "model.xlsx").write_bytes(_build_styled_multisheet_xlsx())
    (ws.root / "artifacts" / "nav.chart.json").write_text("{}", encoding="utf-8")

    items = ws.list_files()
    by_path = {item["path"]: item for item in items}

    assert "artifacts/notes/1.1_macro.md" in by_path
    assert "artifacts/raw/daily.csv" in by_path
    assert "artifacts/model.xlsx" in by_path
    assert "artifacts/nav.chart.json" in by_path

    md_item = by_path["artifacts/notes/1.1_macro.md"]
    assert md_item["extension"] == ".md"
    assert md_item["file_kind"] == "markdown"
    assert md_item["updated_at"].endswith("Z")
    assert md_item["size_bytes"] > 0

    csv_item = by_path["artifacts/raw/daily.csv"]
    assert csv_item["extension"] == ".csv"
    assert csv_item["file_kind"] == "spreadsheet"

    xlsx_item = by_path["artifacts/model.xlsx"]
    assert xlsx_item["extension"] == ".xlsx"
    assert xlsx_item["file_kind"] == "spreadsheet"

    chart_item = by_path["artifacts/nav.chart.json"]
    assert chart_item["extension"] == ".chart.json"
    assert chart_item["file_kind"] == "chart"

    # Prompt guidance mentions v2 multi-view charts, styled xlsx/csv, and clickable artifact links
    prompt_deep = build_mode_instructions(
        "deep",
        workspace_dir=ws.root,
        deep_research=True,
    )
    assert ".chart.json" in prompt_deep
    assert "views" in prompt_deep
    assert "reference_lines" in prompt_deep
    assert ".xlsx" in prompt_deep
    assert "[底表数据](artifacts/summary.csv)" in prompt_deep
