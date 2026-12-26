"""Engine 1 OOXML enhancement: headless embedded chart XML/workbook updater & Excel writeback.

Supports:
- Inspecting and headlessly updating native embedded charts (`charts/chart*.xml` +
  `embeddings/*.xlsx`) inside `.docx` and `.pptx` packages using stdlib `zipfile` /
  `xml.etree.ElementTree` + already-installed `openpyxl` (zero new pip packages).
- Clean Excel `.xlsx` DataHub/PIT writeback preserving formatting, formulas, and chart
  references, with required-cell / date validation and honest Wind-formula boundaries.
- Pure-stdlib `.pptx` slide text-box overflow inspection for template package QA.
"""

from __future__ import annotations

import datetime as dt
import io
import math
import os
import posixpath
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import unquote
from zipfile import ZIP_DEFLATED, BadZipFile, ZipFile

import openpyxl
from fastapi import Request
from openpyxl.utils.cell import column_index_from_string, get_column_letter, range_boundaries
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from . import correction_impact, draft_handoff, editor
from .models import WorkflowError
from .office_edits import OfficeDocument

log = get_logger(__name__)

_MAX_ZIP_BYTES = 64 * 1024 * 1024
_MAX_ZIP_ENTRIES = 4096

_C_NS = "http://schemas.openxmlformats.org/drawingml/2006/chart"
_A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_C14_NS = "http://schemas.microsoft.com/office/drawing/2007/8/2/chart"

for _prefix, _uri in (
    ("c", _C_NS),
    ("a", _A_NS),
    ("r", _R_NS),
    ("p", _P_NS),
    ("w", _W_NS),
    ("mc", _MC_NS),
    ("c14", _C14_NS),
):
    ET.register_namespace(_prefix, _uri)

_CHART_PART_RE = re.compile(r"^(word|ppt)/charts/chart(\d+)\.xml$")
_SLIDE_PART_RE = re.compile(r"^ppt/slides/slide(\d+)\.xml$")
_FORMULA_REF_RE = re.compile(r"^'?(.*?)'?!\$?([A-Z]{1,3})\$?(\d+)(?::\$?([A-Z]{1,3})\$?(\d+))?$")
_WIND_FORMULA_RE = re.compile(
    r"^=\s*(?:_xlfn\.)?(?:WSD|WSS|EDB|WSET|WSDQ|WST|WTD|WFIN|THS_[A-Z0-9_]+|BDP|BDH|BDS)\s*\(",
    re.IGNORECASE,
)
_EXCEL_ERROR_TOKENS = frozenset(
    {"#REF!", "#N/A", "#VALUE!", "#NAME?", "#DIV/0!", "#NUM!", "#NULL!"}
)
_CHART_TYPE_TAGS = (
    "barChart",
    "bar3DChart",
    "lineChart",
    "line3DChart",
    "pieChart",
    "pie3DChart",
    "areaChart",
    "area3DChart",
    "scatterChart",
    "doughnutChart",
    "radarChart",
    "bubbleChart",
    "stockChart",
)


class ChartSeriesUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: int | None = Field(default=None, ge=0, le=100)
    name: str | None = Field(default=None, max_length=200)
    values: list[float | int | str | None] = Field(default_factory=list, max_length=5000)


class SingleChartUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chart_part: str = Field(default="", max_length=240)
    chart_index: int | None = Field(default=None, ge=1, le=500)
    title: str | None = Field(default=None, max_length=240)
    categories: list[str | int | float] | None = Field(default=None, max_length=5000)
    series: list[ChartSeriesUpdate] = Field(default_factory=list, max_length=64)


class UpdateEmbeddedChartsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: str = Field(default="", max_length=64)
    source_workbook: str = Field(default="", max_length=160)
    updates: list[SingleChartUpdate] = Field(default_factory=list, max_length=64)
    sync_embedded_workbook: bool = True


class ExcelCellUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sheet: str = Field(min_length=1, max_length=120)
    coord: str = Field(pattern=r"^[A-Z]{1,3}[1-9]\d{0,6}$")
    value: str | int | float | bool | None = None
    number_format: str | None = Field(default=None, max_length=80)


class ExcelRequiredCellCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sheet: str = Field(min_length=1, max_length=120)
    coord: str = Field(pattern=r"^[A-Z]{1,3}[1-9]\d{0,6}$")
    label: str = Field(default="", max_length=120)


class ExcelDateCellCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sheet: str = Field(min_length=1, max_length=120)
    coord: str = Field(pattern=r"^[A-Z]{1,3}[1-9]\d{0,6}$")
    label: str = Field(default="", max_length=120)
    min_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    max_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")


class ExcelWorkbookWritebackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: str = Field(default="", max_length=64)
    updates: list[ExcelCellUpdate] = Field(default_factory=list, max_length=5000)
    from_refresh_snapshot: bool = False
    snapshot_cell_map: dict[str, str] = Field(default_factory=dict)
    required_cells: list[ExcelRequiredCellCheck] = Field(default_factory=list, max_length=200)
    date_cells: list[ExcelDateCellCheck] = Field(default_factory=list, max_length=100)
    allow_overwrite_formula: bool = False
    strict_formula_guard: bool = False
    fail_on_validation_error: bool = False


def _enforce_write_boundary(request: Request) -> None:
    draft_handoff.require_explicit_user_action(request)
    if (
        os.environ.get("RWB_TENANT_MODE") == "1"
        or getattr(request.state, "user", None) is not None
        or callable(getattr(request.app.state, "report_principal_resolver", None))
    ):
        principal = draft_handoff.resolve_request_principal(request)
        draft_handoff.enforce_report_project_write_boundary(principal)
        return
    principal = correction_impact.resolve_request_principal(request)
    correction_impact.enforce_report_write_boundary(principal)


def _parse_xml_safe(raw: bytes) -> ET.Element:
    upper = raw[:4096].upper()
    if b"<!DOCTYPE" in upper or b"<!ENTITY" in upper:
        raise WorkflowError("XML 包含不安全的 DTD/实体声明", "ooxml_unsafe_xml", 400)
    try:
        return ET.fromstring(raw)
    except ET.ParseError as exc:
        raise WorkflowError("OOXML XML 解析失败", "ooxml_invalid_xml", 422) from exc


def _read_zip_parts(raw: bytes) -> tuple[list[str], dict[str, bytes]]:
    try:
        with ZipFile(io.BytesIO(raw), "r") as zf:
            infos = zf.infolist()
            if len(infos) > _MAX_ZIP_ENTRIES:
                raise WorkflowError("OOXML 压缩包条目过多", "ooxml_too_large", 413)
            total_size = sum(info.file_size for info in infos)
            if total_size > _MAX_ZIP_BYTES:
                raise WorkflowError("OOXML 压缩包解压体积超过安全上限", "ooxml_too_large", 413)
            order: list[str] = []
            parts: dict[str, bytes] = {}
            for info in infos:
                name = info.filename
                if (
                    name in parts
                    or PurePosixPath(name).is_absolute()
                    or ".." in PurePosixPath(name).parts
                    or "\\" in name
                ):
                    raise WorkflowError("OOXML 压缩包路径非法", "ooxml_invalid_zip", 422)
                order.append(name)
                parts[name] = zf.read(name)
            return order, parts
    except WorkflowError:
        raise
    except (BadZipFile, OSError, KeyError, ValueError) as exc:
        raise WorkflowError(
            "无法打开 OOXML 文件，请确认原件完整", "ooxml_invalid_zip", 422
        ) from exc


def _write_zip_parts(order: list[str], parts: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with ZipFile(buf, "w", compression=ZIP_DEFLATED) as zf:
        seen: set[str] = set()
        for name in order:
            if name in parts and name not in seen:
                zf.writestr(name, parts[name])
                seen.add(name)
        for name, data in parts.items():
            if name not in seen:
                zf.writestr(name, data)
    return buf.getvalue()


def _resolve_chart_workbook_part(parts: dict[str, bytes], chart_part: str) -> tuple[str, str]:
    """Return (embedded_xlsx_part, external_target_filename)."""
    p = PurePosixPath(chart_part)
    rels_part = str(p.parent / "_rels" / f"{p.name}.rels")
    if rels_part not in parts:
        return "", ""
    rels_root = _parse_xml_safe(parts[rels_part])
    embedded_part = ""
    external_book = ""
    for rel in rels_root:
        if not rel.tag.endswith("Relationship"):
            continue
        rel_type = str(rel.get("Type") or "")
        target = unquote(str(rel.get("Target") or "")).replace("\\", "/")
        mode = str(rel.get("TargetMode") or "").lower()
        if not (rel_type.endswith(("/package", "/oleObject")) or target.lower().endswith(".xlsx")):
            continue
        if mode == "external":
            external_book = target.rsplit("/", 1)[-1]
        else:
            normalized = posixpath.normpath(posixpath.join(str(p.parent), target)).lstrip("/")
            if normalized in parts and normalized.lower().endswith(".xlsx"):
                embedded_part = normalized
    return embedded_part, external_book


def _extract_chart_title(chart_root: ET.Element) -> str:
    title_el = chart_root.find(f".//{{{_C_NS}}}chart/{{{_C_NS}}}title")
    if title_el is None:
        return ""
    texts = [t.text or "" for t in title_el.iter(f"{{{_A_NS}}}t")]
    joined = "".join(texts).strip()
    if joined:
        return joined
    v_el = title_el.find(f".//{{{_C_NS}}}v")
    return (v_el.text or "").strip() if v_el is not None else ""


def _set_chart_title(chart_root: ET.Element, new_title: str) -> bool:
    title_el = chart_root.find(f".//{{{_C_NS}}}chart/{{{_C_NS}}}title")
    if title_el is None:
        return False
    a_texts = list(title_el.iter(f"{{{_A_NS}}}t"))
    if a_texts:
        a_texts[0].text = new_title
        for extra in a_texts[1:]:
            extra.text = ""
        return True
    v_el = title_el.find(f".//{{{_C_NS}}}v")
    if v_el is not None:
        v_el.text = new_title
        return True
    return False


def _detect_chart_type(chart_root: ET.Element) -> str:
    plot = chart_root.find(f".//{{{_C_NS}}}plotArea")
    if plot is None:
        return "unknown"
    for tag in _CHART_TYPE_TAGS:
        if plot.find(f"{{{_C_NS}}}{tag}") is not None:
            return tag
    return "unknown"


def _parse_formula_range(formula: str) -> tuple[str, int, int, int, int] | None:
    if not formula:
        return None
    m = _FORMULA_REF_RE.fullmatch(formula.strip())
    if not m:
        return None
    sheet = m.group(1).strip("'").replace("''", "'")
    c1 = column_index_from_string(m.group(2))
    r1 = int(m.group(3))
    c2 = column_index_from_string(m.group(4)) if m.group(4) else c1
    r2 = int(m.group(5)) if m.group(5) else r1
    return sheet, c1, r1, c2, r2


def _format_formula_range(sheet: str, c1: int, r1: int, c2: int, r2: int) -> str:
    quoted = (
        f"'{sheet.replace(chr(39), chr(39) * 2)}'" if any(ch in sheet for ch in " !-'") else sheet
    )
    col1 = get_column_letter(c1)
    col2 = get_column_letter(c2)
    if c1 == c2 and r1 == r2:
        return f"{quoted}!${col1}${r1}"
    return f"{quoted}!${col1}${r1}:${col2}${r2}"


def _read_cache_points(container: ET.Element | None) -> tuple[str, list[str | None]]:
    if container is None:
        return "", []
    f_el = container.find(f".//{{{_C_NS}}}f")
    formula = (f_el.text or "").strip() if f_el is not None else ""
    cache = None
    for tag in ("strCache", "numCache", "strLit", "numLit"):
        found = container.find(f".//{{{_C_NS}}}{tag}")
        if found is not None:
            cache = found
            break
    if cache is None:
        v_el = container.find(f"{{{_C_NS}}}v")
        if v_el is not None:
            return formula, [v_el.text or ""]
        return formula, []
    pt_count_el = cache.find(f"{{{_C_NS}}}ptCount")
    pts_by_idx: dict[int, str] = {}
    max_idx = -1
    for pt in cache.findall(f"{{{_C_NS}}}pt"):
        idx_raw = pt.get("idx")
        if idx_raw is None or not idx_raw.isdigit():
            continue
        idx = int(idx_raw)
        v_el = pt.find(f"{{{_C_NS}}}v")
        pts_by_idx[idx] = (v_el.text or "") if v_el is not None else ""
        max_idx = max(max_idx, idx)
    count = (
        int(pt_count_el.get("val", "0"))
        if pt_count_el is not None and str(pt_count_el.get("val", "")).isdigit()
        else max_idx + 1
    )
    count = max(count, max_idx + 1)
    return formula, [pts_by_idx.get(i) for i in range(count)]


def _rewrite_cache_points(
    container: ET.Element,
    values: list[Any],
    *,
    numeric: bool,
) -> tuple[str, list[tuple[int, int, Any]]]:
    """Rewrite chart strCache/numCache/strLit/numLit and expand/shrink 1D formula range."""
    updated_formula = ""
    cell_writes: list[tuple[int, int, Any]] = []

    ref_tag = "numRef" if numeric else "strRef"
    lit_tag = "numLit" if numeric else "strLit"
    cache_tag = "numCache" if numeric else "strCache"

    ref_el = container.find(f"{{{_C_NS}}}{ref_tag}")
    if ref_el is None and not numeric:
        ref_el = container.find(f"{{{_C_NS}}}numRef")
        if ref_el is not None:
            cache_tag = "numCache"
    if ref_el is not None:
        f_el = ref_el.find(f"{{{_C_NS}}}f")
        if f_el is not None and f_el.text:
            parsed = _parse_formula_range(f_el.text)
            if parsed is not None:
                sheet, c1, r1, c2, r2 = parsed
                n_vals = len(values)
                if n_vals > 0:
                    if c1 == c2:
                        new_r2 = r1 + n_vals - 1
                        updated_formula = _format_formula_range(sheet, c1, r1, c2, new_r2)
                        f_el.text = updated_formula
                        for offset, val in enumerate(values):
                            cell_writes.append((c1, r1 + offset, val))
                    elif r1 == r2:
                        new_c2 = c1 + n_vals - 1
                        updated_formula = _format_formula_range(sheet, c1, r1, new_c2, r2)
                        f_el.text = updated_formula
                        for offset, val in enumerate(values):
                            cell_writes.append((c1 + offset, r1, val))
        cache = ref_el.find(f"{{{_C_NS}}}{cache_tag}")
        if cache is None:
            cache = ET.SubElement(ref_el, f"{{{_C_NS}}}{cache_tag}")
    else:
        cache = container.find(f"{{{_C_NS}}}{lit_tag}")
        if cache is None:
            cache = ET.SubElement(container, f"{{{_C_NS}}}{lit_tag}")

    format_code_el = cache.find(f"{{{_C_NS}}}formatCode")
    preserved_fmt = format_code_el.text if format_code_el is not None else None
    for child in list(cache):
        cache.remove(child)
    if preserved_fmt is not None:
        fc = ET.SubElement(cache, f"{{{_C_NS}}}formatCode")
        fc.text = preserved_fmt
    ET.SubElement(cache, f"{{{_C_NS}}}ptCount", {"val": str(len(values))})
    for idx, val in enumerate(values):
        if val is None or val == "":
            continue
        pt = ET.SubElement(cache, f"{{{_C_NS}}}pt", {"idx": str(idx)})
        v = ET.SubElement(pt, f"{{{_C_NS}}}v")
        v.text = str(val)
    return updated_formula, cell_writes


def _set_series_name(series_el: ET.Element, name: str) -> tuple[str, tuple[int, int, str] | None]:
    tx = series_el.find(f"{{{_C_NS}}}tx")
    if tx is None:
        tx = ET.SubElement(series_el, f"{{{_C_NS}}}tx")
    str_ref = tx.find(f"{{{_C_NS}}}strRef")
    if str_ref is not None:
        f_el = str_ref.find(f"{{{_C_NS}}}f")
        formula = (f_el.text or "").strip() if f_el is not None else ""
        cache = str_ref.find(f"{{{_C_NS}}}strCache")
        if cache is None:
            cache = ET.SubElement(str_ref, f"{{{_C_NS}}}strCache")
        for child in list(cache):
            cache.remove(child)
        ET.SubElement(cache, f"{{{_C_NS}}}ptCount", {"val": "1"})
        pt = ET.SubElement(cache, f"{{{_C_NS}}}pt", {"idx": "0"})
        ET.SubElement(pt, f"{{{_C_NS}}}v").text = name
        parsed = _parse_formula_range(formula)
        if parsed is not None:
            sheet, c1, r1, _c2, _r2 = parsed
            return sheet, (c1, r1, name)
        return "", None
    v_el = tx.find(f"{{{_C_NS}}}v")
    if v_el is None:
        v_el = ET.SubElement(tx, f"{{{_C_NS}}}v")
    v_el.text = name
    return "", None


def _coerce_numeric(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val) if math.isfinite(float(val)) else None
    text = str(val).strip().replace(",", "").replace("%", "")
    if not text:
        return None
    try:
        num = float(text)
        return num if math.isfinite(num) else None
    except ValueError:
        return None


def _apply_writes_to_embedded_xlsx(
    xlsx_bytes: bytes,
    writes_by_sheet: dict[str, list[tuple[int, int, Any]]],
) -> tuple[bytes, int]:
    """Update cells inside an embedded `.xlsx` workbook while preserving styles."""
    if not writes_by_sheet:
        return xlsx_bytes, 0
    wb = openpyxl.load_workbook(io.BytesIO(xlsx_bytes), data_only=False)
    updated_cells = 0
    for sheet_name, writes in writes_by_sheet.items():
        ws = None
        if sheet_name in wb.sheetnames:
            ws = wb[sheet_name]
        else:
            for candidate in wb.sheetnames:
                if candidate.casefold() == sheet_name.casefold():
                    ws = wb[candidate]
                    break
        if ws is None and wb.sheetnames:
            ws = wb.active
        if ws is None:
            continue
        for col, row, raw_val in writes:
            cell = ws.cell(row=row, column=col)
            if isinstance(cell.value, str) and cell.value.startswith("="):
                continue
            cell.value = raw_val
            updated_cells += 1
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue(), updated_cells


def _read_workbook_range_values(
    wb_values: openpyxl.Workbook,
    wb_formulas: openpyxl.Workbook,
    formula: str,
) -> list[Any] | None:
    parsed = _parse_formula_range(formula)
    if parsed is None:
        return None
    sheet, c1, r1, c2, r2 = parsed
    ws_val = wb_values[sheet] if sheet in wb_values.sheetnames else None
    ws_raw = wb_formulas[sheet] if sheet in wb_formulas.sheetnames else None
    if ws_val is None:
        for name in wb_values.sheetnames:
            if name.casefold() == sheet.casefold():
                ws_val = wb_values[name]
                ws_raw = wb_formulas[name]
                break
    if ws_val is None or ws_raw is None:
        return None
    out: list[Any] = []
    if c1 == c2:
        for r in range(r1, r2 + 1):
            v = ws_val.cell(row=r, column=c1).value
            if v is None:
                raw_v = ws_raw.cell(row=r, column=c1).value
                if not (isinstance(raw_v, str) and raw_v.startswith("=")):
                    v = raw_v
            out.append(v)
    elif r1 == r2:
        for c in range(c1, c2 + 1):
            v = ws_val.cell(row=r1, column=c).value
            if v is None:
                raw_v = ws_raw.cell(row=r1, column=c).value
                if not (isinstance(raw_v, str) and raw_v.startswith("=")):
                    v = raw_v
            out.append(v)
    else:
        return None
    return out


def inspect_embedded_charts(raw: bytes, filename: str) -> dict[str, Any]:
    """Inspect all native OOXML charts and their embedded workbooks in a `.docx`/`.pptx`."""
    suffix = Path(filename).suffix.lower()
    if suffix not in {".docx", ".pptx"}:
        raise WorkflowError(
            "仅支持检查 Word (.docx) 或 PPT (.pptx) 内嵌图表", "ooxml_unsupported", 422
        )
    _order, parts = _read_zip_parts(raw)
    charts: list[dict[str, Any]] = []
    for part_name in sorted(parts):
        match = _CHART_PART_RE.fullmatch(part_name)
        if not match:
            continue
        chart_idx = int(match.group(2))
        chart_root = _parse_xml_safe(parts[part_name])
        embedded_xlsx, external_book = _resolve_chart_workbook_part(parts, part_name)
        series_list: list[dict[str, Any]] = []
        for s_idx, ser in enumerate(chart_root.findall(f".//{{{_C_NS}}}ser")):
            tx_formula, tx_pts = _read_cache_points(ser.find(f"{{{_C_NS}}}tx"))
            cat_el = ser.find(f"{{{_C_NS}}}cat")
            if cat_el is None:
                cat_el = ser.find(f"{{{_C_NS}}}xVal")
            cat_formula, cat_pts = _read_cache_points(cat_el)
            val_el = ser.find(f"{{{_C_NS}}}val")
            if val_el is None:
                val_el = ser.find(f"{{{_C_NS}}}yVal")
            val_formula, val_pts = _read_cache_points(val_el)
            series_list.append(
                {
                    "index": s_idx,
                    "name": tx_pts[0] if tx_pts and tx_pts[0] is not None else f"系列 {s_idx + 1}",
                    "tx_formula": tx_formula,
                    "cat_formula": cat_formula,
                    "val_formula": val_formula,
                    "categories": cat_pts,
                    "values": [_coerce_numeric(v) if v is not None else None for v in val_pts],
                }
            )
        charts.append(
            {
                "chart_part": part_name,
                "chart_index": chart_idx,
                "chart_type": _detect_chart_type(chart_root),
                "title": _extract_chart_title(chart_root),
                "embedded_workbook": embedded_xlsx,
                "external_workbook": external_book,
                "series_count": len(series_list),
                "series": series_list,
            }
        )
    return {
        "filename": Path(filename).name,
        "format": suffix.lstrip("."),
        "chart_count": len(charts),
        "charts": charts,
    }


def update_embedded_charts(
    raw: bytes,
    filename: str,
    *,
    updates: list[dict[str, Any]] | None = None,
    source_workbook: bytes | None = None,
    sync_embedded_workbook: bool = True,
) -> tuple[bytes, dict[str, Any]]:
    """Headlessly update chart XML and embedded `.xlsx` inside `.docx`/`.pptx`."""
    suffix = Path(filename).suffix.lower()
    if suffix not in {".docx", ".pptx"}:
        raise WorkflowError(
            "仅支持更新 Word (.docx) 或 PPT (.pptx) 内嵌图表", "ooxml_unsupported", 422
        )
    order, parts = _read_zip_parts(raw)

    chart_parts = [p for p in sorted(parts) if _CHART_PART_RE.fullmatch(p)]
    if not chart_parts:
        raise WorkflowError("当前文档未检测到原生 OOXML 内嵌图表", "ooxml_no_charts", 404)

    src_wb_val = (
        openpyxl.load_workbook(io.BytesIO(source_workbook), data_only=True)
        if source_workbook is not None
        else None
    )
    src_wb_raw = (
        openpyxl.load_workbook(io.BytesIO(source_workbook), data_only=False)
        if source_workbook is not None
        else None
    )

    update_by_part: dict[str, dict[str, Any]] = {}
    update_by_idx: dict[int, dict[str, Any]] = {}
    for entry in updates or []:
        if entry.get("chart_part"):
            update_by_part[str(entry["chart_part"])] = entry
        elif entry.get("chart_index") is not None:
            update_by_idx[int(entry["chart_index"])] = entry

    updated_charts: list[dict[str, Any]] = []
    embedded_writes: dict[str, dict[str, list[tuple[int, int, Any]]]] = {}

    for part_name in chart_parts:
        match = _CHART_PART_RE.fullmatch(part_name)
        assert match is not None
        chart_idx = int(match.group(2))
        spec = update_by_part.get(part_name) or update_by_idx.get(chart_idx)
        if spec is None and src_wb_val is None:
            continue

        chart_root = _parse_xml_safe(parts[part_name])
        embedded_xlsx, _external = _resolve_chart_workbook_part(parts, part_name)
        sheet_writes = embedded_writes.setdefault(embedded_xlsx, {}) if embedded_xlsx else {}
        chart_dirty = False
        series_updated = 0

        if (
            spec
            and spec.get("title") is not None
            and _set_chart_title(chart_root, str(spec["title"]))
        ):
            chart_dirty = True

        series_els = chart_root.findall(f".//{{{_C_NS}}}ser")

        # Mode A: Sync from an external source workbook using existing chart formulas
        if src_wb_val is not None and src_wb_raw is not None:
            for ser in series_els:
                cat_el = ser.find(f"{{{_C_NS}}}cat")
                if cat_el is None:
                    cat_el = ser.find(f"{{{_C_NS}}}xVal")
                if cat_el is not None:
                    cat_f, _ = _read_cache_points(cat_el)
                    wb_cats = _read_workbook_range_values(src_wb_val, src_wb_raw, cat_f)
                    if wb_cats is not None:
                        _new_f, writes = _rewrite_cache_points(cat_el, wb_cats, numeric=False)
                        parsed_cat = _parse_formula_range(cat_f)
                        if parsed_cat and embedded_xlsx:
                            sheet_writes.setdefault(parsed_cat[0], []).extend(writes)
                        chart_dirty = True
                val_el = ser.find(f"{{{_C_NS}}}val")
                if val_el is None:
                    val_el = ser.find(f"{{{_C_NS}}}yVal")
                if val_el is not None:
                    val_f, _ = _read_cache_points(val_el)
                    wb_vals = _read_workbook_range_values(src_wb_val, src_wb_raw, val_f)
                    if wb_vals is not None:
                        numeric_vals = [
                            _coerce_numeric(v) if v is not None else None for v in wb_vals
                        ]
                        _new_f, writes = _rewrite_cache_points(val_el, numeric_vals, numeric=True)
                        parsed_val = _parse_formula_range(val_f)
                        if parsed_val and embedded_xlsx:
                            sheet_writes.setdefault(parsed_val[0], []).extend(writes)
                        chart_dirty = True
                        series_updated += 1

        # Mode B: Explicit JSON series/category updates
        if spec:
            categories = spec.get("categories")
            if categories is not None:
                for ser in series_els:
                    cat_el = ser.find(f"{{{_C_NS}}}cat")
                    if cat_el is None:
                        cat_el = ser.find(f"{{{_C_NS}}}xVal")
                    if cat_el is None:
                        continue
                    cat_f, _ = _read_cache_points(cat_el)
                    _new_f, writes = _rewrite_cache_points(cat_el, list(categories), numeric=False)
                    parsed_cat = _parse_formula_range(cat_f)
                    if parsed_cat and embedded_xlsx:
                        sheet_writes.setdefault(parsed_cat[0], []).extend(writes)
                    chart_dirty = True

            for pos, s_spec in enumerate(spec.get("series") or []):
                target_idx = s_spec.get("index")
                if target_idx is None:
                    target_idx = pos
                if not (0 <= target_idx < len(series_els)):
                    raise WorkflowError(
                        f"图表 {part_name} 不存在系列索引 {target_idx}",
                        "ooxml_series_not_found",
                        404,
                    )
                ser = series_els[target_idx]
                if s_spec.get("name") is not None:
                    sheet_name, write_item = _set_series_name(ser, str(s_spec["name"]))
                    if write_item and sheet_name and embedded_xlsx:
                        sheet_writes.setdefault(sheet_name, []).append(write_item)
                    chart_dirty = True
                raw_vals = s_spec.get("values")
                if raw_vals is not None and len(raw_vals) > 0:
                    val_el = ser.find(f"{{{_C_NS}}}val")
                    if val_el is None:
                        val_el = ser.find(f"{{{_C_NS}}}yVal")
                    if val_el is not None:
                        val_f, _ = _read_cache_points(val_el)
                        coerced = [_coerce_numeric(v) for v in raw_vals]
                        _new_f, writes = _rewrite_cache_points(val_el, coerced, numeric=True)
                        parsed_val = _parse_formula_range(val_f)
                        if parsed_val and embedded_xlsx:
                            sheet_writes.setdefault(parsed_val[0], []).extend(writes)
                        chart_dirty = True
                        series_updated += 1

        if chart_dirty:
            parts[part_name] = ET.tostring(chart_root, encoding="utf-8", xml_declaration=True)
            updated_charts.append(
                {
                    "chart_part": part_name,
                    "chart_index": chart_idx,
                    "series_updated": series_updated,
                    "embedded_workbook": embedded_xlsx,
                }
            )

    embedded_workbooks_updated: list[dict[str, Any]] = []
    if sync_embedded_workbook:
        for emb_part, s_writes in embedded_writes.items():
            if not emb_part or emb_part not in parts or not s_writes:
                continue
            new_xlsx, cell_count = _apply_writes_to_embedded_xlsx(parts[emb_part], s_writes)
            parts[emb_part] = new_xlsx
            embedded_workbooks_updated.append({"part": emb_part, "cells_updated": cell_count})

    rendered = _write_zip_parts(order, parts)
    log.info(
        "ooxml_embedded_charts_updated",
        doc_name=Path(filename).name,
        charts_updated=len(updated_charts),
        embedded_workbooks=len(embedded_workbooks_updated),
    )
    return rendered, {
        "filename": Path(filename).name,
        "charts_updated": updated_charts,
        "embedded_workbooks_updated": embedded_workbooks_updated,
    }


def _parse_cell_date(value: Any) -> dt.date | None:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        if 20000 <= float(value) <= 80000:
            return dt.date(1899, 12, 30) + dt.timedelta(days=int(value))
        return None
    if isinstance(value, str):
        s = value.strip()
        for fmt in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y%m%d"):
            try:
                return dt.datetime.strptime(s[:10], fmt).date()
            except ValueError:
                continue
        m = re.match(r"^(\d{4})年(\d{1,2})月(\d{1,2})日?$", s)
        if m:
            try:
                return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            except ValueError:
                return None
    return None


def scan_wind_formulas(wb: openpyxl.Workbook) -> list[dict[str, str]]:
    """Detect Wind/Bloomberg/iFinD terminal formulas honestly without faking execution."""
    found: list[dict[str, str]] = []
    for ws in wb.worksheets:
        for row in ws.iter_rows():
            for cell in row:
                if isinstance(cell.value, str) and _WIND_FORMULA_RE.match(cell.value.strip()):
                    found.append(
                        {
                            "sheet": ws.title,
                            "coord": cell.coordinate,
                            "formula": cell.value.strip()[:240],
                        }
                    )
                    if len(found) >= 200:
                        return found
    return found


def writeback_excel_workbook(
    raw: bytes,
    *,
    updates: list[dict[str, Any]],
    required_cells: list[dict[str, Any]] | None = None,
    date_cells: list[dict[str, Any]] | None = None,
    allow_overwrite_formula: bool = False,
    strict_formula_guard: bool = False,
) -> tuple[bytes, dict[str, Any]]:
    """Write DataHub/PIT values into an `.xlsx` preserving styles, formulas, and charts."""
    try:
        wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=False)
    except Exception as exc:
        raise WorkflowError("无法解析 Excel (.xlsx) 工作簿", "xlsx_invalid", 422) from exc

    wind_formulas = scan_wind_formulas(wb)
    wind_boundary = {
        "host_platform": sys.platform,
        "wind_execution_supported": False if sys.platform != "win32" else None,
        "wind_formula_count": len(wind_formulas),
        "wind_formulas": wind_formulas[:50],
        "honest_note": (
            "检测到 Wind/外部终端公式，当前非 Windows 宿主不会伪造执行 =WSD/=WSS 等公式；"
            "公式单元格保持原样，请改用 DataHub/PIT 写回非公式数据区或上传 Windows 刷新后的底稿。"
            if wind_formulas and sys.platform != "win32"
            else (
                "工作簿未检测到 Wind 终端公式，可直接由 DataHub/PIT 无头写回。"
                if not wind_formulas
                else "检测到 Wind 终端公式；写回操作不会覆盖现有公式单元格。"
            )
        ),
    }

    applied: list[dict[str, Any]] = []
    skipped_formulas: list[dict[str, Any]] = []

    for upd in updates:
        sheet_name = str(upd["sheet"])
        coord = str(upd["coord"]).upper()
        if sheet_name not in wb.sheetnames:
            raise WorkflowError(f"工作簿缺少工作表：{sheet_name}", "xlsx_sheet_missing", 404)
        ws = wb[sheet_name]
        cell = ws[coord]
        existing = cell.value
        if isinstance(existing, str) and existing.startswith("=") and not allow_overwrite_formula:
            skipped_formulas.append(
                {"sheet": sheet_name, "coord": coord, "formula": existing[:200]}
            )
            if strict_formula_guard:
                raise WorkflowError(
                    f"拒绝覆盖公式单元格 {sheet_name}!{coord}（禁止用静态值覆盖 Excel 公式）",
                    "xlsx_formula_protected",
                    409,
                )
            continue
        cell.value = upd.get("value")
        if upd.get("number_format"):
            cell.number_format = str(upd["number_format"])
        applied.append({"sheet": sheet_name, "coord": coord, "value": cell.value})

    # Count preserved charts across all sheets
    preserved_charts = sum(len(getattr(ws, "_charts", []) or []) for ws in wb.worksheets)

    # Required-cell and date validation
    validation_issues: list[dict[str, Any]] = []
    for req in required_cells or []:
        sh = str(req["sheet"])
        co = str(req["coord"]).upper()
        lbl = str(req.get("label") or f"{sh}!{co}")
        if sh not in wb.sheetnames:
            validation_issues.append(
                {
                    "kind": "required_cell",
                    "target": f"{sh}!{co}",
                    "label": lbl,
                    "reason": "工作表不存在",
                }
            )
            continue
        val = wb[sh][co].value
        if val is None or (isinstance(val, str) and not val.strip()):
            validation_issues.append(
                {
                    "kind": "required_cell",
                    "target": f"{sh}!{co}",
                    "label": lbl,
                    "reason": "必检单元格为空",
                }
            )
        elif isinstance(val, str) and val.strip().upper() in _EXCEL_ERROR_TOKENS:
            validation_issues.append(
                {
                    "kind": "required_cell",
                    "target": f"{sh}!{co}",
                    "label": lbl,
                    "reason": f"单元格包含错误值 {val.strip()}",
                }
            )

    for dcheck in date_cells or []:
        sh = str(dcheck["sheet"])
        co = str(dcheck["coord"]).upper()
        lbl = str(dcheck.get("label") or f"{sh}!{co}")
        if sh not in wb.sheetnames:
            validation_issues.append(
                {
                    "kind": "date_cell",
                    "target": f"{sh}!{co}",
                    "label": lbl,
                    "reason": "工作表不存在",
                }
            )
            continue
        val = wb[sh][co].value
        parsed_d = _parse_cell_date(val)
        if parsed_d is None:
            validation_issues.append(
                {
                    "kind": "date_cell",
                    "target": f"{sh}!{co}",
                    "label": lbl,
                    "reason": f"无法识别为有效日期（当前值：{val!r}）",
                }
            )
            continue
        if dcheck.get("min_date"):
            min_d = dt.date.fromisoformat(str(dcheck["min_date"]))
            if parsed_d < min_d:
                validation_issues.append(
                    {
                        "kind": "date_cell",
                        "target": f"{sh}!{co}",
                        "label": lbl,
                        "reason": f"日期 {parsed_d.isoformat()} 早于下限 {min_d.isoformat()}",
                    }
                )
        if dcheck.get("max_date"):
            max_d = dt.date.fromisoformat(str(dcheck["max_date"]))
            if parsed_d > max_d:
                validation_issues.append(
                    {
                        "kind": "date_cell",
                        "target": f"{sh}!{co}",
                        "label": lbl,
                        "reason": f"日期 {parsed_d.isoformat()} 晚于上限 {max_d.isoformat()}",
                    }
                )

    out = io.BytesIO()
    wb.save(out)
    result = {
        "applied_count": len(applied),
        "applied": applied,
        "skipped_formula_count": len(skipped_formulas),
        "skipped_formulas": skipped_formulas,
        "preserved_charts_count": preserved_charts,
        "validation_passed": len(validation_issues) == 0,
        "validation_issues": validation_issues,
        "wind_boundary": wind_boundary,
    }
    log.info(
        "ooxml_excel_writeback_completed",
        applied=len(applied),
        skipped_formulas=len(skipped_formulas),
        wind_formulas=len(wind_formulas),
        validation_passed=result["validation_passed"],
    )
    return out.getvalue(), result


def inspect_pptx_slide_overflow(raw: bytes) -> dict[str, Any]:
    """Heuristic pure-stdlib PPTX text-box overflow detector using shape EMUs & font sizes."""
    _order, parts = _read_zip_parts(raw)
    slide_parts = sorted(
        (p for p in parts if _SLIDE_PART_RE.fullmatch(p)),
        key=lambda p: int(_SLIDE_PART_RE.fullmatch(p).group(1)),  # type: ignore[union-attr]
    )
    slides_report: list[dict[str, Any]] = []
    overflow_count = 0
    warning_count = 0

    for slide_part in slide_parts:
        m = _SLIDE_PART_RE.fullmatch(slide_part)
        assert m is not None
        slide_no = int(m.group(1))
        root = _parse_xml_safe(parts[slide_part])
        shapes_issues: list[dict[str, Any]] = []
        for sp in root.findall(f".//{{{_P_NS}}}sp"):
            tx_body = sp.find(f"{{{_P_NS}}}txBody")
            if tx_body is None:
                continue
            paragraphs = tx_body.findall(f"{{{_A_NS}}}p")
            para_texts = [
                "".join(t.text or "" for t in p.findall(f".//{{{_A_NS}}}t")).strip()
                for p in paragraphs
            ]
            non_empty = [t for t in para_texts if t]
            if not non_empty:
                continue
            cnv = sp.find(f"{{{_P_NS}}}nvSpPr/{{{_P_NS}}}cNvPr")
            shape_id = str(cnv.get("id") or "") if cnv is not None else ""
            shape_name = str(cnv.get("name") or f"Shape {shape_id}") if cnv is not None else "Shape"

            ext = sp.find(f"{{{_P_NS}}}spPr/{{{_A_NS}}}xfrm/{{{_A_NS}}}ext")
            if ext is None or not ext.get("cx") or not ext.get("cy"):
                continue
            try:
                width_pt = int(ext.get("cx", "0")) / 12700.0
                height_pt = int(ext.get("cy", "0")) / 12700.0
            except ValueError:
                continue
            if width_pt <= 1 or height_pt <= 1:
                continue

            # Determine font size (OOXML stores hundredths of a point; default 18pt)
            font_sizes: list[float] = []
            for rpr in tx_body.findall(f".//{{{_A_NS}}}rPr"):
                sz = rpr.get("sz")
                if sz and sz.isdigit():
                    font_sizes.append(int(sz) / 100.0)
            font_pt = sum(font_sizes) / len(font_sizes) if font_sizes else 18.0
            font_pt = max(8.0, min(72.0, font_pt))

            # Estimate wrapped lines (CJK chars ~1.0em, ASCII ~0.55em)
            usable_w = max(12.0, width_pt - 14.0)
            usable_h = max(10.0, height_pt - 8.0)
            total_lines = 0
            for txt in non_empty:
                visual_units = sum(1.0 if ord(ch) > 127 else 0.56 for ch in txt)
                line_w = visual_units * font_pt
                total_lines += max(1, math.ceil(line_w / usable_w))
            est_height = total_lines * (font_pt * 1.32)
            fill_ratio = round(est_height / usable_h, 2)
            risk = "none"
            if fill_ratio > 1.05:
                risk = "overflow"
                overflow_count += 1
            elif fill_ratio > 0.88:
                risk = "warning"
                warning_count += 1
            if risk != "none":
                shapes_issues.append(
                    {
                        "shape_id": shape_id,
                        "shape_name": shape_name,
                        "overflow_risk": risk,
                        "estimated_fill_ratio": fill_ratio,
                        "estimated_lines": total_lines,
                        "font_pt": round(font_pt, 1),
                        "box_pt": {"width": round(width_pt, 1), "height": round(height_pt, 1)},
                        "text_preview": " / ".join(non_empty)[:120],
                    }
                )
        slides_report.append(
            {
                "slide_index": slide_no,
                "slide_part": slide_part,
                "overflow_risk": (
                    "overflow"
                    if any(i["overflow_risk"] == "overflow" for i in shapes_issues)
                    else ("warning" if shapes_issues else "none")
                ),
                "issues": shapes_issues,
            }
        )

    return {
        "slide_count": len(slide_parts),
        "overflow_count": overflow_count,
        "warning_count": warning_count,
        "passed": overflow_count == 0,
        "slides": slides_report,
    }


def _resolve_snapshot_updates(
    manager: Any, run_id: str, snapshot_cell_map: dict[str, str]
) -> list[dict[str, Any]]:
    snap_path = manager.catalog.run_path(run_id) / "outputs" / "datahub-refresh-snapshot.json"
    if not snap_path.is_file():
        raise WorkflowError(
            "本期尚未生成 DataHub/PIT 刷新快照，请先执行一次数据刷新",
            "refresh_snapshot_missing",
            404,
        )
    import json

    payload = json.loads(snap_path.read_text(encoding="utf-8"))
    metrics = {
        str(m.get("key") or ""): m.get("value")
        for m in (payload.get("metrics") or [])
        if isinstance(m, dict) and m.get("key")
    }
    updates: list[dict[str, Any]] = []
    for metric_key, target_ref in snapshot_cell_map.items():
        if metric_key not in metrics:
            continue
        sheet, _, coord = str(target_ref).rpartition("!")
        sheet = sheet.strip().strip("'")
        coord = coord.strip().upper()
        if sheet and re.fullmatch(r"^[A-Z]{1,3}[1-9]\d{0,6}$", coord):
            updates.append({"sheet": sheet, "coord": coord, "value": metrics[metric_key]})
    return updates


# --- FastAPI Route Handlers ---


def inspect_run_charts_route(run_id: str, filename: str, request: Request) -> dict[str, Any]:
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        row = editor._run(manager, run_id, auto_attach=True)
        raw = editor._current(manager, row, filename)
        revision = editor._digest(raw)
    info = inspect_embedded_charts(raw, filename)
    return {"run_id": run_id, "revision": revision, **info}


def update_run_charts_route(
    run_id: str, filename: str, body: UpdateEmbeddedChartsRequest, request: Request
) -> dict[str, Any]:
    _enforce_write_boundary(request)
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        row = editor._run(manager, run_id, auto_attach=True)
        editor._writable(row)
        raw = editor._current(manager, row, filename, body.revision or None)
        wb_bytes: bytes | None = None
        if body.source_workbook:
            wb_bytes = editor._current(manager, row, body.source_workbook)
        rendered, report = update_embedded_charts(
            raw,
            filename,
            updates=[u.model_dump(mode="json") for u in body.updates],
            source_workbook=wb_bytes,
            sync_embedded_workbook=body.sync_embedded_workbook,
        )
        # Validate updated package remains parseable
        OfficeDocument(filename, rendered)
        editor._save(
            manager,
            row,
            filename,
            rendered,
            "ooxml_chart_update",
            charts_updated=len(report["charts_updated"]),
        )
        new_rev = row["editor"]["versions"][filename][-1]["sha"]
        summary = editor._summary(manager.runtime.public_run(row))
    return {"run_id": run_id, "revision": new_rev, "run": summary, **report}


def writeback_run_workbook_route(
    run_id: str, filename: str, body: ExcelWorkbookWritebackRequest, request: Request
) -> dict[str, Any]:
    _enforce_write_boundary(request)
    if not filename.lower().endswith(".xlsx"):
        raise WorkflowError("工作簿写回仅支持 Excel (.xlsx) 文件", "xlsx_required", 422)
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        row = editor._run(manager, run_id, auto_attach=True)
        editor._writable(row)
        raw = editor._current(manager, row, filename, body.revision or None)
        updates = [u.model_dump(mode="json") for u in body.updates]
        if body.from_refresh_snapshot and body.snapshot_cell_map:
            updates.extend(_resolve_snapshot_updates(manager, run_id, body.snapshot_cell_map))
        rendered, report = writeback_excel_workbook(
            raw,
            updates=updates,
            required_cells=[c.model_dump(mode="json") for c in body.required_cells],
            date_cells=[c.model_dump(mode="json") for c in body.date_cells],
            allow_overwrite_formula=body.allow_overwrite_formula,
            strict_formula_guard=body.strict_formula_guard,
        )
        if body.fail_on_validation_error and not report["validation_passed"]:
            raise WorkflowError(
                f"工作簿校验未通过（{len(report['validation_issues'])} 项问题）",
                "xlsx_validation_failed",
                422,
            )
        OfficeDocument(filename, rendered)
        editor._save(
            manager,
            row,
            filename,
            rendered,
            "datahub_xlsx_writeback",
            applied_count=report["applied_count"],
        )
        new_rev = row["editor"]["versions"][filename][-1]["sha"]
        summary = editor._summary(manager.runtime.public_run(row))
    return {"run_id": run_id, "revision": new_rev, "run": summary, **report}


# Keep openpyxl range_boundaries referenced for callers needing range inspection
__all__ = [
    "ExcelWorkbookWritebackRequest",
    "UpdateEmbeddedChartsRequest",
    "inspect_embedded_charts",
    "inspect_pptx_slide_overflow",
    "inspect_run_charts_route",
    "range_boundaries",
    "scan_wind_formulas",
    "update_embedded_charts",
    "update_run_charts_route",
    "writeback_excel_workbook",
    "writeback_run_workbook_route",
]
