"""AI-Assisted Versioned Template Package Editor (Word / PPT / Excel).

Invariants:
- Versioned immutable snapshots (`v1 -> v2 -> ... -> vN`) stored under
  `<store.root>/report-template-packages/<package_id>/versions/vN/`.
- Atomic synchronization between template files (`.docx`/`.pptx`/`.xlsx`), `placeholders.json`,
  and `extraction_rules.json` so template prose/slides/sheets never drift from JSON rules.
- Preview diff metadata comparing any two versions, including pure-stdlib `.pptx` slide text-box
  overflow checks and `.xlsx` honest Wind-formula boundary checks.
- One-click rollback to any prior version (creates a new auditable snapshot `vN+1` without
  destroying history).
- AI editing routed strictly through `agent_executors.py` / `HarnessRegistryService` (zero
  built-in DSH or AlphaDesk usage).
- Strictly enforces `report-projects` primary-admin write boundary per `draft_handoff.py` plus
  `X-Research-User-Action: ?1` on all mutating operations.
"""

from __future__ import annotations

import copy
import difflib
import hashlib
import io
import json
import os
import re
import shutil
import tempfile
import threading
import time
import uuid
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote
from zipfile import ZIP_DEFLATED, ZipFile

import openpyxl
from docx import Document as DocxDocument
from fastapi import Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from . import (
    agent_executors,
    correction_impact,
    draft_handoff,
    ooxml_engine,
    placeholder_rules,
)
from .external_harness import MAX_ARTIFACT_BYTES, _atomic_write, _safe_filename
from .models import WorkflowError
from .office_edits import OfficeDocument

log = get_logger(__name__)

_PKG_LOCK = threading.RLock()
TemplateFormat = Literal["docx", "pptx", "xlsx"]

_P_NS = "http://schemas.openxmlformats.org/presentationml/2006/main"
_A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"


class TemplatePackageOperation(BaseModel):
    model_config = ConfigDict(extra="allow")

    op: Literal[
        "add_section",
        "remove_section",
        "replace_text",
        "add_placeholder",
        "update_placeholder_rule",
        "add_slide",
        "update_slide_text",
        "add_sheet",
        "set_excel_cell",
        "set_excel_formula",
        "update_extraction_rule",
    ]
    heading: str = Field(default="", max_length=200)
    body: str = Field(default="", max_length=16000)
    old_text: str = Field(default="", max_length=4000)
    new_text: str = Field(default="", max_length=16000)
    placeholder_key: str = Field(default="", max_length=120)
    slot_id: str = Field(default="", max_length=160)
    rule: dict[str, Any] = Field(default_factory=dict)
    slide_index: int | None = Field(default=None, ge=1, le=200)
    slide_title: str = Field(default="", max_length=200)
    slide_bullets: list[str] = Field(default_factory=list, max_length=32)
    sheet: str = Field(default="", max_length=120)
    coord: str = Field(default="", max_length=32)
    value: Any = None
    formula: str = Field(default="", max_length=500)
    number_format: str = Field(default="", max_length=80)
    extraction_rule: dict[str, Any] = Field(default_factory=dict)


class CreateTemplatePackageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=160)
    format: TemplateFormat = "docx"
    workflow_id: str = Field(default="", max_length=80)
    description: str = Field(default="", max_length=2000)
    sections: list[str] = Field(default_factory=list, max_length=32)
    sheets: list[str] = Field(default_factory=list, max_length=16)


class AiEditTemplatePackageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    instruction: str = Field(default="", max_length=6000)
    agent_id: str = Field(default="", max_length=120)
    model_override: str = Field(default="", max_length=120)
    reasoning_effort: Literal["", "low", "medium", "high", "max"] = ""
    operations: list[TemplatePackageOperation] = Field(default_factory=list, max_length=64)
    placeholder_updates: dict[str, dict[str, Any]] = Field(default_factory=dict)
    extraction_rule_updates: dict[str, Any] = Field(default_factory=dict)
    change_summary: str = Field(default="", max_length=500)
    dry_run: bool = False


class RollbackTemplatePackageRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    target_version: int = Field(ge=1)
    reason: str = Field(default="", max_length=500)


def _enforce_admin_write_boundary(request: Request) -> str:
    """Strictly enforce `report-projects` admin write boundary per `draft_handoff.py`."""
    draft_handoff.require_explicit_user_action(request)
    if (
        os.environ.get("RWB_TENANT_MODE") == "1"
        or getattr(request.state, "user", None) is not None
        or callable(getattr(request.app.state, "report_principal_resolver", None))
    ):
        principal = draft_handoff.resolve_request_principal(request)
        draft_handoff.enforce_report_project_write_boundary(principal)
        return principal.principal_id
    principal = correction_impact.resolve_request_principal(request)
    correction_impact.enforce_report_write_boundary(principal)
    return principal.principal_id


def _packages_root(request: Request) -> Path:
    root = request.app.state.research.store.root / "report-template-packages"
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root


def _pkg_dir(request: Request, package_id: str) -> Path:
    if not re.fullmatch(r"^[a-z0-9][a-z0-9_-]{2,64}$", package_id):
        raise WorkflowError("模板包 ID 格式无效", "template_package_invalid_id", 400)
    base = _packages_root(request).resolve()
    target = (base / package_id).resolve()
    if not target.is_relative_to(base):
        raise WorkflowError("模板包路径非法", "template_package_invalid_id", 400)
    return target


def _sha256(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def _read_json_file(path: Path, default: Any) -> Any:
    if not path.is_file():
        return copy.deepcopy(default)
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return copy.deepcopy(default)


def _build_starter_docx(name: str, sections: list[str]) -> bytes:
    doc = DocxDocument()
    doc.add_heading(name, level=1)
    doc.add_paragraph("报告期：{{report_period}}")
    for idx, sec in enumerate(sections or ["核心结论", "市场与数据跟踪", "风险提示"], 1):
        clean = sec.strip() or f"章节 {idx}"
        doc.add_heading(clean, level=2)
        doc.add_paragraph(f"{{{{section_{idx}_summary}}}}")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _xml_escape_text(text: str) -> str:
    return (
        text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
    )


def _build_slide_xml(title: str, bullets: list[str]) -> bytes:
    bullet_paras = "".join(
        f'<a:p><a:r><a:rPr lang="zh-CN" sz="1800"/><a:t>{_xml_escape_text(b)}</a:t></a:r></a:p>'
        for b in (bullets or ["{{slide_body}}"])
    )
    xml = f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<p:sld xmlns:a="{_A_NS}" xmlns:r="{_R_NS}" xmlns:p="{_P_NS}">
  <p:cSld>
    <p:spTree>
      <p:nvGrpSpPr><p:cNvPr id="1" name=""/><p:cNvGrpSpPr/><p:nvPr/></p:nvGrpSpPr>
      <p:grpSpPr/>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="2" name="Title 1"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
        <p:spPr><a:xfrm><a:off x="457200" y="274638"/><a:ext cx="8229600" cy="914400"/></a:xfrm></p:spPr>
        <p:txBody><a:bodyPr/><a:lstStyle/>
          <a:p><a:r><a:rPr lang="zh-CN" sz="2800" b="1"/><a:t>{_xml_escape_text(title)}</a:t></a:r></a:p>
        </p:txBody>
      </p:sp>
      <p:sp>
        <p:nvSpPr><p:cNvPr id="3" name="Content 2"/><p:cNvSpPr/><p:nvPr/></p:nvSpPr>
        <p:spPr><a:xfrm><a:off x="457200" y="1371600"/><a:ext cx="8229600" cy="4572000"/></a:xfrm></p:spPr>
        <p:txBody><a:bodyPr/><a:lstStyle/>{bullet_paras}</p:txBody>
      </p:sp>
    </p:spTree>
  </p:cSld>
</p:sld>"""
    return xml.encode("utf-8")


def _build_starter_pptx(name: str, sections: list[str]) -> bytes:
    """Create a valid minimal OOXML `.pptx` using stdlib `zipfile` (no python-pptx needed)."""
    slide_titles = [
        s.strip() for s in (sections or ["封面与核心结论", "数据与策略跟踪"]) if s.strip()
    ]
    buf = io.BytesIO()
    with ZipFile(buf, "w", compression=ZIP_DEFLATED) as zf:
        slide_overrides = "".join(
            f'<Override PartName="/ppt/slides/slide{i}.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
            for i in range(1, len(slide_titles) + 1)
        )
        zf.writestr(
            "[Content_Types].xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Types xmlns="{_CT_NS}">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/ppt/presentation.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
            f"{slide_overrides}</Types>",
        )
        zf.writestr(
            "_rels/.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{_REL_NS}">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="ppt/presentation.xml"/>'
            "</Relationships>",
        )
        sld_ids = "".join(
            f'<p:sldId id="{255 + i}" r:id="rId{i}"/>' for i in range(1, len(slide_titles) + 1)
        )
        zf.writestr(
            "ppt/presentation.xml",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<p:presentation xmlns:a="{_A_NS}" xmlns:r="{_R_NS}" xmlns:p="{_P_NS}">'
            f"<p:sldIdLst>{sld_ids}</p:sldIdLst>"
            '<p:sldSz cx="9144000" cy="6858000" type="screen16x9"/>'
            "</p:presentation>",
        )
        pres_rels = "".join(
            f'<Relationship Id="rId{i}" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" '
            f'Target="slides/slide{i}.xml"/>'
            for i in range(1, len(slide_titles) + 1)
        )
        zf.writestr(
            "ppt/_rels/presentation.xml.rels",
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            f'<Relationships xmlns="{_REL_NS}">{pres_rels}</Relationships>',
        )
        for i, title in enumerate(slide_titles, 1):
            body = [f"{name} · {{{{slide_{i}_summary}}}}"]
            zf.writestr(f"ppt/slides/slide{i}.xml", _build_slide_xml(title, body))
    return buf.getvalue()


def _build_starter_xlsx(name: str, sheets: list[str]) -> bytes:
    wb = openpyxl.Workbook()
    names = [s.strip() for s in (sheets or ["核心数据", "图表底稿"]) if s.strip()]
    ws0 = wb.active
    assert ws0 is not None
    ws0.title = names[0][:31]
    ws0["A1"] = "指标名称"
    ws0["B1"] = "本期数值"
    ws0["C1"] = "上期数值"
    ws0["D1"] = "环比变化"
    ws0["A2"] = f"{name}核心指标"
    ws0["B2"] = 100.0
    ws0["C2"] = 95.0
    ws0["D2"] = "=B2-C2"
    ws0["A4"] = "数据截止日期"
    ws0["B4"] = time.strftime("%Y-%m-%d")
    for extra in names[1:]:
        ws = wb.create_sheet(title=extra[:31])
        ws["A1"] = "项目"
        ws["B1"] = "数值"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _extract_package_rules_and_outline(
    filename: str,
    raw: bytes,
    previous_placeholders: dict[str, Any] | None = None,
    previous_extraction_rules: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], dict[str, Any], list[str], dict[str, Any]]:
    """Atomically extract placeholders.json, extraction_rules.json, outline, and QA checks."""
    suffix = Path(filename).suffix.lower()
    prev_slots = (previous_placeholders or {}).get("slots") or {}
    extraction = copy.deepcopy(previous_extraction_rules or {})
    qa_meta: dict[str, Any] = {}
    outline: list[str] = []

    if suffix in {".docx", ".pptx"}:
        discovered = placeholder_rules.discover_document_slots(filename, raw)
        slots_out: dict[str, dict[str, Any]] = {}
        for slot in discovered:
            sid = slot["slot_id"]
            existing = prev_slots.get(sid) or (
                prev_slots.get(slot["placeholder_key"]) if slot.get("placeholder_key") else None
            )
            entry = copy.deepcopy(slot)
            entry.pop("current_value", None)
            entry.pop("has_custom_rule", None)
            if isinstance(existing, dict):
                for key in (
                    "prompt",
                    "keywords",
                    "knowledge_scope",
                    "rag_config",
                    "rerank",
                    "semantic_filter",
                    "data_bindings",
                    "constraints",
                    "replace_mode",
                ):
                    if key in existing:
                        entry[key] = copy.deepcopy(existing[key])
            slots_out[sid] = entry
            outline.append(f"[{slot.get('section')}] {slot.get('current_value', '')[:160]}")

        charts_info = ooxml_engine.inspect_embedded_charts(raw, filename)
        extraction.update(
            {
                "format": suffix.lstrip("."),
                "chart_count": charts_info["chart_count"],
                "charts": [
                    {
                        "chart_part": c["chart_part"],
                        "title": c["title"],
                        "chart_type": c["chart_type"],
                        "embedded_workbook": c["embedded_workbook"],
                    }
                    for c in charts_info["charts"]
                ],
                "slot_count": len(slots_out),
                "placeholder_keys": [
                    s["placeholder_key"] for s in slots_out.values() if s.get("placeholder_key")
                ],
            }
        )
        if suffix == ".pptx":
            qa_meta["slide_overflow_check"] = ooxml_engine.inspect_pptx_slide_overflow(raw)
        placeholders_doc = {
            "schema_version": 1,
            "filename": filename,
            "slot_count": len(slots_out),
            "slots": slots_out,
        }
        return placeholders_doc, extraction, outline, qa_meta

    # Excel `.xlsx`
    wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=False)
    wind_formulas = ooxml_engine.scan_wind_formulas(wb)
    sheet_summaries: list[dict[str, Any]] = []
    formula_cells: list[dict[str, str]] = []
    for ws in wb.worksheets:
        sheet_summaries.append(
            {
                "name": ws.title,
                "max_row": ws.max_row,
                "max_column": ws.max_column,
                "chart_count": len(getattr(ws, "_charts", []) or []),
            }
        )
        outline.append(f"[Sheet: {ws.title}] rows={ws.max_row}, cols={ws.max_column}")
        for row in ws.iter_rows(
            max_row=min(ws.max_row or 0, 200), max_col=min(ws.max_column or 0, 50)
        ):
            for cell in row:
                if isinstance(cell.value, str) and cell.value.startswith("="):
                    formula_cells.append(
                        {"sheet": ws.title, "coord": cell.coordinate, "formula": cell.value[:200]}
                    )
    extraction.setdefault("required_cells", [])
    extraction.setdefault("date_cells", [])
    extraction.update(
        {
            "format": "xlsx",
            "sheets": sheet_summaries,
            "formula_count": len(formula_cells),
            "formulas_sample": formula_cells[:50],
            "wind_formula_count": len(wind_formulas),
            "wind_formulas": wind_formulas[:30],
        }
    )
    qa_meta["excel_formula_check"] = {
        "formula_count": len(formula_cells),
        "wind_formula_count": len(wind_formulas),
        "wind_honest_note": (
            "检测到 Wind 公式，非 Windows 环境不伪造执行，仅保持公式原样。"
            if wind_formulas
            else "所有公式均为标准 Excel 公式。"
        ),
    }
    placeholders_doc = {
        "schema_version": 1,
        "filename": filename,
        "slot_count": len(prev_slots),
        "slots": copy.deepcopy(prev_slots),
    }
    return placeholders_doc, extraction, outline, qa_meta


def _apply_operations_docx(raw: bytes, ops: list[TemplatePackageOperation]) -> bytes:
    doc = DocxDocument(io.BytesIO(raw))
    for op in ops:
        if op.op == "add_section":
            if op.heading:
                doc.add_heading(op.heading, level=2)
            body = op.body or (f"{{{{{op.placeholder_key}}}}}" if op.placeholder_key else "")
            if body:
                doc.add_paragraph(body)
        elif op.op == "remove_section":
            needle = (op.heading or op.old_text).strip()
            if needle:
                removing = False
                for p in list(doc.paragraphs):
                    txt = p.text.strip()
                    style_name = (p.style.name or "").lower() if p.style else ""
                    is_heading = "heading" in style_name or "标题" in style_name
                    if txt == needle:
                        removing = True
                        p._element.getparent().remove(p._element)
                        continue
                    if removing:
                        if is_heading:
                            removing = False
                        else:
                            p._element.getparent().remove(p._element)
        elif op.op == "replace_text":
            if op.old_text:
                for p in doc.paragraphs:
                    if op.old_text in p.text:
                        p.text = p.text.replace(op.old_text, op.new_text)
        elif op.op == "add_placeholder":
            token = op.placeholder_key.strip()
            if token:
                if op.heading:
                    doc.add_heading(op.heading, level=2)
                doc.add_paragraph(f"{{{{{token}}}}}")
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _apply_operations_pptx(raw: bytes, ops: list[TemplatePackageOperation]) -> bytes:
    order, parts = ooxml_engine._read_zip_parts(raw)
    slide_re = re.compile(r"^ppt/slides/slide(\d+)\.xml$")

    def _slide_numbers() -> list[int]:
        return sorted(int(m.group(1)) for p in parts if (m := slide_re.fullmatch(p)))

    for op in ops:
        if op.op == "replace_text" and op.old_text:
            for p_name in list(parts):
                if not slide_re.fullmatch(p_name):
                    continue
                root = ooxml_engine._parse_xml_safe(parts[p_name])
                changed = False
                for p_el in root.findall(f".//{{{_A_NS}}}p"):
                    t_els = p_el.findall(f".//{{{_A_NS}}}t")
                    full = "".join(t.text or "" for t in t_els)
                    if op.old_text in full and t_els:
                        t_els[0].text = full.replace(op.old_text, op.new_text)
                        for extra in t_els[1:]:
                            extra.text = ""
                        changed = True
                if changed:
                    parts[p_name] = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        elif op.op == "update_slide_text":
            idx = op.slide_index or 1
            s_part = f"ppt/slides/slide{idx}.xml"
            if s_part not in parts:
                raise WorkflowError(f"PPT 不存在第 {idx} 页", "pptx_slide_not_found", 404)
            root = ooxml_engine._parse_xml_safe(parts[s_part])
            shapes = [
                sp
                for sp in root.findall(f".//{{{_P_NS}}}sp")
                if sp.find(f"{{{_P_NS}}}txBody") is not None
            ]
            if op.slide_title and shapes:
                t_els = shapes[0].findall(f".//{{{_A_NS}}}t")
                if t_els:
                    t_els[0].text = op.slide_title
                    for extra in t_els[1:]:
                        extra.text = ""
            if (op.slide_bullets or op.new_text) and len(shapes) >= 2:
                tx_body = shapes[1].find(f"{{{_P_NS}}}txBody")
                assert tx_body is not None
                for old_p in list(tx_body.findall(f"{{{_A_NS}}}p")):
                    tx_body.remove(old_p)
                lines = op.slide_bullets or [op.new_text]
                for line in lines:
                    p_el = ET.SubElement(tx_body, f"{{{_A_NS}}}p")
                    r_el = ET.SubElement(p_el, f"{{{_A_NS}}}r")
                    ET.SubElement(r_el, f"{{{_A_NS}}}rPr", {"lang": "zh-CN", "sz": "1800"})
                    t_el = ET.SubElement(r_el, f"{{{_A_NS}}}t")
                    t_el.text = line
            parts[s_part] = ET.tostring(root, encoding="utf-8", xml_declaration=True)
        elif op.op in {"add_slide", "add_section", "add_placeholder"}:
            nums = _slide_numbers()
            next_no = (max(nums) + 1) if nums else 1
            title = op.slide_title or op.heading or f"第 {next_no} 页"
            bullets = list(op.slide_bullets)
            if not bullets:
                if op.placeholder_key:
                    bullets = [f"{{{{{op.placeholder_key}}}}}"]
                elif op.body:
                    bullets = [op.body]
                else:
                    bullets = [f"{{{{slide_{next_no}_body}}}}"]
            new_slide_part = f"ppt/slides/slide{next_no}.xml"
            parts[new_slide_part] = _build_slide_xml(title, bullets)
            order.append(new_slide_part)
            # Register in presentation.xml, presentation.xml.rels, and [Content_Types].xml
            rels_root = ooxml_engine._parse_xml_safe(parts["ppt/_rels/presentation.xml.rels"])
            existing_rids = {str(r.get("Id") or "") for r in rels_root}
            rid_num = next_no
            while f"rId{rid_num}" in existing_rids:
                rid_num += 1
            new_rid = f"rId{rid_num}"
            ET.SubElement(
                rels_root,
                f"{{{_REL_NS}}}Relationship",
                {
                    "Id": new_rid,
                    "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide",
                    "Target": f"slides/slide{next_no}.xml",
                },
            )
            parts["ppt/_rels/presentation.xml.rels"] = ET.tostring(
                rels_root, encoding="utf-8", xml_declaration=True
            )
            pres_root = ooxml_engine._parse_xml_safe(parts["ppt/presentation.xml"])
            sld_lst = pres_root.find(f"{{{_P_NS}}}sldIdLst")
            if sld_lst is None:
                sld_lst = ET.SubElement(pres_root, f"{{{_P_NS}}}sldIdLst")
            max_id = max(
                (int(el.get("id", "255")) for el in sld_lst if str(el.get("id", "")).isdigit()),
                default=255,
            )
            ET.SubElement(
                sld_lst, f"{{{_P_NS}}}sldId", {"id": str(max_id + 1), f"{{{_R_NS}}}id": new_rid}
            )
            parts["ppt/presentation.xml"] = ET.tostring(
                pres_root, encoding="utf-8", xml_declaration=True
            )
            ct_root = ooxml_engine._parse_xml_safe(parts["[Content_Types].xml"])
            ET.SubElement(
                ct_root,
                f"{{{_CT_NS}}}Override",
                {
                    "PartName": f"/{new_slide_part}",
                    "ContentType": "application/vnd.openxmlformats-officedocument.presentationml.slide+xml",
                },
            )
            parts["[Content_Types].xml"] = ET.tostring(
                ct_root, encoding="utf-8", xml_declaration=True
            )

    return ooxml_engine._write_zip_parts(order, parts)


def _apply_operations_xlsx(raw: bytes, ops: list[TemplatePackageOperation]) -> bytes:
    wb = openpyxl.load_workbook(io.BytesIO(raw), data_only=False)
    for op in ops:
        if op.op == "add_sheet":
            title = (op.sheet or op.heading or "新工作表").strip()[:31]
            if title and title not in wb.sheetnames:
                wb.create_sheet(title=title)
        elif op.op == "set_excel_cell":
            if not op.sheet or not op.coord:
                continue
            if op.sheet not in wb.sheetnames:
                wb.create_sheet(title=op.sheet[:31])
            ws = wb[op.sheet]
            cell = ws[op.coord.upper()]
            if isinstance(cell.value, str) and cell.value.startswith("="):
                raise WorkflowError(
                    f"禁止用静态值覆盖公式单元格 {op.sheet}!{op.coord.upper()}，请使用 set_excel_formula",
                    "xlsx_formula_protected",
                    409,
                )
            cell.value = op.value
            if op.number_format:
                cell.number_format = op.number_format
        elif op.op == "set_excel_formula":
            if not op.sheet or not op.coord or not op.formula.strip():
                continue
            formula = op.formula.strip()
            if not formula.startswith("="):
                formula = "=" + formula
            if op.sheet not in wb.sheetnames:
                wb.create_sheet(title=op.sheet[:31])
            ws = wb[op.sheet]
            cell = ws[op.coord.upper()]
            cell.value = formula
            if op.number_format:
                cell.number_format = op.number_format
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _compute_version_diff(
    before_snap: dict[str, Any] | None,
    before_placeholders: dict[str, Any] | None,
    before_extraction: dict[str, Any] | None,
    before_outline: list[str],
    after_file_sha: str,
    after_placeholders: dict[str, Any],
    after_extraction: dict[str, Any],
    after_outline: list[str],
    qa_meta: dict[str, Any],
) -> dict[str, Any]:
    prev_slots = (before_placeholders or {}).get("slots") or {}
    next_slots = after_placeholders.get("slots") or {}
    prev_keys = set(prev_slots.keys())
    next_keys = set(next_slots.keys())

    added = sorted(next_keys - prev_keys)
    removed = sorted(prev_keys - next_keys)
    modified = sorted(k for k in (prev_keys & next_keys) if prev_slots[k] != next_slots[k])

    outline_diff = list(
        difflib.unified_diff(
            before_outline,
            after_outline,
            fromfile=f"v{before_snap['version']}" if before_snap else "empty",
            tofile="next",
            lineterm="",
            n=2,
        )
    )
    prev_sha = str((before_snap or {}).get("template_sha256") or "")
    return {
        "template_changed": prev_sha != after_file_sha,
        "template_sha256_before": prev_sha,
        "template_sha256_after": after_file_sha,
        "placeholders_added": added,
        "placeholders_removed": removed,
        "placeholders_modified": modified,
        "extraction_rules_changed": (before_extraction or {}) != after_extraction,
        "outline_unified_diff": "\n".join(outline_diff[:120]),
        **qa_meta,
    }


def _write_version_snapshot_atomic(
    pkg_dir: Path,
    *,
    version_num: int,
    template_filename: str,
    template_bytes: bytes,
    placeholders_doc: dict[str, Any],
    extraction_rules: dict[str, Any],
    outline: list[str],
    diff_metadata: dict[str, Any],
    parent_version: int | None,
    change_summary: str,
    actor_id: str,
    agent_id: str = "",
    rolled_back_from: int | None = None,
) -> dict[str, Any]:
    versions_root = pkg_dir / "versions"
    versions_root.mkdir(parents=True, exist_ok=True)
    target_dir = versions_root / f"v{version_num}"
    if target_dir.exists():
        raise WorkflowError(f"模板版本 v{version_num} 已存在", "template_version_conflict", 409)

    staging_dir = Path(tempfile.mkdtemp(prefix=f".v{version_num}-", dir=str(versions_root)))
    try:
        file_sha = _sha256(template_bytes)
        (staging_dir / template_filename).write_bytes(template_bytes)
        (staging_dir / "placeholders.json").write_text(
            json.dumps(placeholders_doc, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        (staging_dir / "extraction_rules.json").write_text(
            json.dumps(extraction_rules, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        snapshot = {
            "version": version_num,
            "version_label": f"v{version_num}",
            "parent_version": parent_version,
            "rolled_back_from": rolled_back_from,
            "template_filename": template_filename,
            "template_sha256": file_sha,
            "placeholders_sha256": _sha256((staging_dir / "placeholders.json").read_bytes()),
            "extraction_rules_sha256": _sha256(
                (staging_dir / "extraction_rules.json").read_bytes()
            ),
            "slot_count": int(placeholders_doc.get("slot_count") or 0),
            "outline": outline[:200],
            "diff_metadata": diff_metadata,
            "change_summary": change_summary,
            "actor_id": actor_id,
            "agent_id": agent_id,
            "created_at": time.time(),
        }
        (staging_dir / "snapshot.json").write_text(
            json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        os.replace(staging_dir, target_dir)
        return snapshot
    except Exception:
        shutil.rmtree(staging_dir, ignore_errors=True)
        raise


def _parse_ai_plan_json(raw_output: str) -> dict[str, Any]:
    text = raw_output.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if m:
        text = m.group(1).strip()
    else:
        start = text.find("{")
        end = text.rfind("}")
        if start != -1 and end > start:
            text = text[start : end + 1]
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise WorkflowError(
            "外置 Harness 返回的模板编辑方案不是合法 JSON，请重试或改用结构化操作",
            "ai_template_plan_invalid",
            422,
        ) from exc
    if not isinstance(parsed, dict):
        raise WorkflowError(
            "外置 Harness 返回的模板编辑方案格式无效", "ai_template_plan_invalid", 422
        )
    return parsed


def _invoke_harness_for_template_plan(
    request: Request,
    *,
    meta: dict[str, Any],
    snapshot: dict[str, Any],
    placeholders_doc: dict[str, Any],
    extraction_rules: dict[str, Any],
    body: AiEditTemplatePackageRequest,
) -> tuple[dict[str, Any], dict[str, Any]]:
    registry = agent_executors._registry_service(request)
    chosen_id = body.agent_id
    if not chosen_id:
        listing = registry.list_report_agents(workflow_id=meta.get("workflow_id") or "")
        chosen_id = str(
            listing.get("workflow_default_agent_id") or listing.get("default_agent_id") or ""
        )
    if not chosen_id:
        raise WorkflowError("请指定可用的外置 Harness Agent", "agent_required", 422)
    profile, secrets = registry.get_report_agent_with_secrets(chosen_id)
    if not profile:
        raise WorkflowError("指定的外置 Harness Agent 不存在", "agent_not_found", 404)
    if profile["kind"] == "mcp":
        raise WorkflowError("MCP 代理不适用于直接模板包编辑", "agent_kind_unsupported", 422)
    if not profile.get("available"):
        raise WorkflowError(
            f"外置 Agent「{profile['name']}」当前不可用：{profile.get('status_label')}",
            "agent_unavailable",
            409,
        )

    prompt = (
        f"你是机构研报模板包架构师。请针对模板包「{meta['name']}」（格式：{meta['format']}，当前版本 v{meta['current_version']}）"
        "给出严格的 JSON 编辑方案。\n"
        f"[当前文档大纲]\n" + "\n".join(snapshot.get("outline") or [])[:2500] + "\n\n"
        f"[当前 placeholders.json]\n{json.dumps(placeholders_doc, ensure_ascii=False)[:3000]}\n\n"
        f"[当前 extraction_rules.json]\n{json.dumps(extraction_rules, ensure_ascii=False)[:2000]}\n\n"
        f"[用户修改指令]\n{body.instruction}\n\n"
        "请严格输出 JSON（不要附加解释文字），格式如下：\n"
        '{"change_summary":"简短中文说明","operations":[{"op":"add_section|remove_section|replace_text|add_placeholder|update_placeholder_rule|add_slide|update_slide_text|add_sheet|set_excel_cell|set_excel_formula|update_extraction_rule", ...}],'
        '"placeholder_updates":{"slot_id":{"prompt":"...","keywords":[...]}},"extraction_rule_updates":{}}\n'
        "注意：编辑 Excel 时严禁把公式结果写死，必须使用 set_excel_formula 编写标准公式。"
    )
    job_id = uuid.uuid4().hex
    exec_meta = {
        "agent_id": profile["id"],
        "agent_name": profile["name"],
        "agent_kind": profile["kind"],
        "model": body.model_override or profile.get("model") or "",
        "reasoning_effort": body.reasoning_effort,
    }
    if profile["kind"] == "local_cli":
        raw_out, _stderr = agent_executors._run_local_cli(
            job_id, profile, prompt, body.model_override
        )
    elif profile["kind"] == "webhook":
        raw_out, _stderr = agent_executors._run_webhook(
            profile,
            secrets,
            {
                "event": "rwb.report.template_package_edit",
                "package_id": meta["id"],
                "version": meta["current_version"],
                "format": meta["format"],
                "instruction": body.instruction,
                "prompt": prompt,
            },
        )
    elif profile["kind"] == "openai_compatible":
        raw_out, _stderr = agent_executors._run_openai_compatible(
            profile, secrets, prompt, body.model_override
        )
    else:
        return {"handoff": True, "handoff_prompt": prompt}, exec_meta

    return _parse_ai_plan_json(raw_out), exec_meta


# --- FastAPI Route Handlers ---


def list_template_packages_route(
    request: Request, *, workflow_id: str = "", fmt: str = ""
) -> dict[str, Any]:
    root = _packages_root(request)
    items: list[dict[str, Any]] = []
    with _PKG_LOCK:
        for child in sorted(root.iterdir()):
            if not child.is_dir():
                continue
            meta = _read_json_file(child / "meta.json", None)
            if not isinstance(meta, dict):
                continue
            if workflow_id and meta.get("workflow_id") != workflow_id:
                continue
            if fmt and fmt != "all" and meta.get("format") != fmt:
                continue
            items.append(meta)
    items.sort(key=lambda x: float(x.get("updated_at") or 0), reverse=True)
    return {"items": items, "total": len(items)}


def create_template_package_route(
    request: Request,
    *,
    name: str,
    fmt: TemplateFormat = "docx",
    workflow_id: str = "",
    description: str = "",
    sections: list[str] | None = None,
    sheets: list[str] | None = None,
    upload: UploadFile | None = None,
) -> dict[str, Any]:
    actor_id = _enforce_admin_write_boundary(request)
    clean_name = name.strip()
    if not clean_name:
        raise WorkflowError("请输入模板包名称", "template_name_required", 422)

    if upload is not None and upload.filename:
        safe_name, ext = _safe_filename(upload.filename)
        if ext not in {"docx", "pptx", "xlsx"}:
            raise WorkflowError(
                "模板包仅支持 Word (.docx)、PPT (.pptx) 或 Excel (.xlsx)",
                "unsupported_template_file",
                422,
            )
        template_bytes = upload.file.read(MAX_ARTIFACT_BYTES + 1)
        if not template_bytes or len(template_bytes) > MAX_ARTIFACT_BYTES:
            raise WorkflowError("模板文件大小需在 1 字节至 32 MiB 之间", "artifact_too_large", 413)
        OfficeDocument(safe_name, template_bytes)
        actual_fmt: TemplateFormat = ext  # type: ignore[assignment]
        template_filename = f"template.{ext}"
    else:
        actual_fmt = fmt
        template_filename = f"template.{fmt}"
        if fmt == "docx":
            template_bytes = _build_starter_docx(clean_name, sections or [])
        elif fmt == "pptx":
            template_bytes = _build_starter_pptx(clean_name, sections or [])
        else:
            template_bytes = _build_starter_xlsx(clean_name, sheets or [])
        OfficeDocument(template_filename, template_bytes)

    placeholders_doc, extraction_rules, outline, qa_meta = _extract_package_rules_and_outline(
        template_filename, template_bytes
    )
    diff_meta = _compute_version_diff(
        None,
        None,
        None,
        [],
        _sha256(template_bytes),
        placeholders_doc,
        extraction_rules,
        outline,
        qa_meta,
    )
    pkg_id = f"pkg-{uuid.uuid4().hex[:12]}"
    pkg_dir = _pkg_dir(request, pkg_id)
    now = time.time()

    with _PKG_LOCK:
        pkg_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        snap = _write_version_snapshot_atomic(
            pkg_dir,
            version_num=1,
            template_filename=template_filename,
            template_bytes=template_bytes,
            placeholders_doc=placeholders_doc,
            extraction_rules=extraction_rules,
            outline=outline,
            diff_metadata=diff_meta,
            parent_version=None,
            change_summary="初始创建模板包 v1",
            actor_id=actor_id,
        )
        meta = {
            "id": pkg_id,
            "name": clean_name,
            "format": actual_fmt,
            "template_filename": template_filename,
            "workflow_id": workflow_id.strip(),
            "description": description.strip(),
            "current_version": 1,
            "version_count": 1,
            "created_by": actor_id,
            "created_at": now,
            "updated_at": now,
        }
        _atomic_write(
            pkg_dir / "meta.json",
            (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        )

    log.info("template_package_created", package_id=pkg_id, format=actual_fmt, version=1)
    return {
        "package": meta,
        "snapshot": snap,
        "placeholders": placeholders_doc,
        "extraction_rules": extraction_rules,
    }


def get_template_package_route(package_id: str, request: Request) -> dict[str, Any]:
    pkg_dir = _pkg_dir(request, package_id)
    with _PKG_LOCK:
        meta = _read_json_file(pkg_dir / "meta.json", None)
        if not isinstance(meta, dict):
            raise WorkflowError("模板包不存在", "template_package_not_found", 404)
        ver = int(meta["current_version"])
        vdir = pkg_dir / "versions" / f"v{ver}"
        snap = _read_json_file(vdir / "snapshot.json", {})
        placeholders_doc = _read_json_file(vdir / "placeholders.json", {})
        extraction_rules = _read_json_file(vdir / "extraction_rules.json", {})
        versions = []
        v_root = pkg_dir / "versions"
        if v_root.is_dir():
            for child in sorted(
                v_root.iterdir(),
                key=lambda p: (
                    int(p.name[1:]) if p.name.startswith("v") and p.name[1:].isdigit() else 0
                ),
                reverse=True,
            ):
                s = _read_json_file(child / "snapshot.json", None)
                if isinstance(s, dict):
                    versions.append(s)
    return {
        "package": meta,
        "current_snapshot": snap,
        "placeholders": placeholders_doc,
        "extraction_rules": extraction_rules,
        "versions": versions,
    }


def list_template_package_versions_route(package_id: str, request: Request) -> dict[str, Any]:
    detail = get_template_package_route(package_id, request)
    return {
        "package_id": package_id,
        "current_version": detail["package"]["current_version"],
        "items": detail["versions"],
    }


def diff_template_package_versions_route(
    package_id: str, version: int, request: Request, *, against_version: int | None = None
) -> dict[str, Any]:
    pkg_dir = _pkg_dir(request, package_id)
    with _PKG_LOCK:
        meta = _read_json_file(pkg_dir / "meta.json", None)
        if not isinstance(meta, dict):
            raise WorkflowError("模板包不存在", "template_package_not_found", 404)
        v_dir = pkg_dir / "versions" / f"v{version}"
        if not v_dir.is_dir():
            raise WorkflowError(f"模板版本 v{version} 不存在", "template_version_not_found", 404)
        snap = _read_json_file(v_dir / "snapshot.json", {})
        placeholders_doc = _read_json_file(v_dir / "placeholders.json", {})
        extraction_rules = _read_json_file(v_dir / "extraction_rules.json", {})

        base_ver = against_version if against_version is not None else snap.get("parent_version")
        before_snap = None
        before_ph = None
        before_ex = None
        before_outline: list[str] = []
        if base_ver is not None:
            b_dir = pkg_dir / "versions" / f"v{base_ver}"
            if not b_dir.is_dir():
                raise WorkflowError(
                    f"对比基准版本 v{base_ver} 不存在", "template_version_not_found", 404
                )
            before_snap = _read_json_file(b_dir / "snapshot.json", {})
            before_ph = _read_json_file(b_dir / "placeholders.json", {})
            before_ex = _read_json_file(b_dir / "extraction_rules.json", {})
            before_outline = list(before_snap.get("outline") or [])

        qa_meta: dict[str, Any] = {}
        existing_diff = snap.get("diff_metadata") or {}
        if "slide_overflow_check" in existing_diff:
            qa_meta["slide_overflow_check"] = existing_diff["slide_overflow_check"]
        if "excel_formula_check" in existing_diff:
            qa_meta["excel_formula_check"] = existing_diff["excel_formula_check"]

        diff_meta = _compute_version_diff(
            before_snap,
            before_ph,
            before_ex,
            before_outline,
            str(snap.get("template_sha256") or ""),
            placeholders_doc,
            extraction_rules,
            list(snap.get("outline") or []),
            qa_meta,
        )
    return {
        "package_id": package_id,
        "version": version,
        "against_version": base_ver,
        "diff": diff_meta,
    }


def ai_edit_template_package_route(
    package_id: str, body: AiEditTemplatePackageRequest, request: Request
) -> dict[str, Any]:
    actor_id = _enforce_admin_write_boundary(request)
    pkg_dir = _pkg_dir(request, package_id)

    with _PKG_LOCK:
        meta = _read_json_file(pkg_dir / "meta.json", None)
        if not isinstance(meta, dict):
            raise WorkflowError("模板包不存在", "template_package_not_found", 404)
        cur_ver = int(meta["current_version"])
        vdir = pkg_dir / "versions" / f"v{cur_ver}"
        cur_snap = _read_json_file(vdir / "snapshot.json", {})
        cur_ph = _read_json_file(vdir / "placeholders.json", {"slots": {}})
        cur_ex = _read_json_file(vdir / "extraction_rules.json", {})
        tpl_filename = str(meta["template_filename"])
        cur_bytes = (vdir / tpl_filename).read_bytes()

    operations = list(body.operations)
    placeholder_updates = copy.deepcopy(body.placeholder_updates)
    extraction_updates = copy.deepcopy(body.extraction_rule_updates)
    change_summary = body.change_summary
    exec_meta: dict[str, Any] = {"mode": "structured"}

    if not operations and not placeholder_updates and not extraction_updates:
        if not body.instruction.strip():
            raise WorkflowError(
                "请提供自然语言修改指令 instruction 或结构化 operations",
                "template_edit_empty",
                422,
            )
        plan, exec_meta = _invoke_harness_for_template_plan(
            request,
            meta=meta,
            snapshot=cur_snap,
            placeholders_doc=cur_ph,
            extraction_rules=cur_ex,
            body=body,
        )
        if plan.get("handoff"):
            return {
                "ok": True,
                "status": "handoff",
                "package_id": package_id,
                "current_version": cur_ver,
                "handoff_prompt": plan["handoff_prompt"],
                "execution": exec_meta,
            }
        raw_ops = plan.get("operations") or []
        operations = [
            TemplatePackageOperation.model_validate(item)
            for item in raw_ops
            if isinstance(item, dict)
        ]
        if isinstance(plan.get("placeholder_updates"), dict):
            placeholder_updates.update(plan["placeholder_updates"])
        if isinstance(plan.get("extraction_rule_updates"), dict):
            extraction_updates.update(plan["extraction_rule_updates"])
        if not change_summary and plan.get("change_summary"):
            change_summary = str(plan["change_summary"])[:500]

    # Apply template file operations according to format
    fmt = str(meta["format"])
    if fmt == "docx":
        next_bytes = _apply_operations_docx(cur_bytes, operations)
    elif fmt == "pptx":
        next_bytes = _apply_operations_pptx(cur_bytes, operations)
    else:
        next_bytes = _apply_operations_xlsx(cur_bytes, operations)

    # Validate resulting Office package before committing
    OfficeDocument(tpl_filename, next_bytes)

    # Merge explicit placeholder rule updates & extraction rule updates atomically
    pre_ph = copy.deepcopy(cur_ph)
    for op in operations:
        if op.op == "update_placeholder_rule" and (op.slot_id or op.placeholder_key):
            sid = op.slot_id or f"ph:{placeholder_rules._slugify_slot_id(op.placeholder_key)}"
            existing = pre_ph.setdefault("slots", {}).setdefault(sid, {"slot_id": sid})
            existing.update(copy.deepcopy(op.rule))
        elif op.op == "add_placeholder" and op.placeholder_key and op.rule:
            sid = f"ph:{placeholder_rules._slugify_slot_id(op.placeholder_key)}"
            existing = pre_ph.setdefault("slots", {}).setdefault(sid, {"slot_id": sid})
            existing.update(copy.deepcopy(op.rule))
        elif op.op == "update_extraction_rule" and op.extraction_rule:
            extraction_updates.update(op.extraction_rule)

    for sid, upd in placeholder_updates.items():
        if isinstance(upd, dict):
            existing = pre_ph.setdefault("slots", {}).setdefault(sid, {"slot_id": sid})
            existing.update(copy.deepcopy(upd))

    pre_ex = copy.deepcopy(cur_ex)
    pre_ex.update(copy.deepcopy(extraction_updates))

    next_ph, next_ex, next_outline, qa_meta = _extract_package_rules_and_outline(
        tpl_filename,
        next_bytes,
        previous_placeholders=pre_ph,
        previous_extraction_rules=pre_ex,
    )
    # Also retain any explicit placeholder_updates on newly added/existing keys
    for sid, upd in placeholder_updates.items():
        if sid in next_ph["slots"] and isinstance(upd, dict):
            next_ph["slots"][sid].update(copy.deepcopy(upd))

    diff_meta = _compute_version_diff(
        cur_snap,
        cur_ph,
        cur_ex,
        list(cur_snap.get("outline") or []),
        _sha256(next_bytes),
        next_ph,
        next_ex,
        next_outline,
        qa_meta,
    )

    if body.dry_run:
        return {
            "ok": True,
            "dry_run": True,
            "package_id": package_id,
            "from_version": cur_ver,
            "proposed_version": cur_ver + 1,
            "change_summary": change_summary or body.instruction[:160] or "模板包预览调整",
            "diff": diff_meta,
            "placeholders": next_ph,
            "extraction_rules": next_ex,
            "execution": exec_meta,
        }

    with _PKG_LOCK:
        live_meta = _read_json_file(pkg_dir / "meta.json", None)
        if not isinstance(live_meta, dict) or int(live_meta["current_version"]) != cur_ver:
            raise WorkflowError(
                "模板包已被其他操作更新，请刷新后重试", "template_version_conflict", 409
            )
        next_ver = cur_ver + 1
        snap = _write_version_snapshot_atomic(
            pkg_dir,
            version_num=next_ver,
            template_filename=tpl_filename,
            template_bytes=next_bytes,
            placeholders_doc=next_ph,
            extraction_rules=next_ex,
            outline=next_outline,
            diff_metadata=diff_meta,
            parent_version=cur_ver,
            change_summary=change_summary or body.instruction[:160] or f"更新至 v{next_ver}",
            actor_id=actor_id,
            agent_id=str(exec_meta.get("agent_id") or ""),
        )
        live_meta["current_version"] = next_ver
        live_meta["version_count"] = int(live_meta.get("version_count") or cur_ver) + 1
        live_meta["updated_at"] = time.time()
        _atomic_write(
            pkg_dir / "meta.json",
            (json.dumps(live_meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        )

    log.info(
        "template_package_version_created",
        package_id=package_id,
        from_version=cur_ver,
        to_version=next_ver,
        agent_id=exec_meta.get("agent_id") or "",
    )
    return {
        "ok": True,
        "dry_run": False,
        "package": live_meta,
        "snapshot": snap,
        "diff": diff_meta,
        "placeholders": next_ph,
        "extraction_rules": next_ex,
        "execution": exec_meta,
    }


def rollback_template_package_route(
    package_id: str, body: RollbackTemplatePackageRequest, request: Request
) -> dict[str, Any]:
    actor_id = _enforce_admin_write_boundary(request)
    pkg_dir = _pkg_dir(request, package_id)

    with _PKG_LOCK:
        meta = _read_json_file(pkg_dir / "meta.json", None)
        if not isinstance(meta, dict):
            raise WorkflowError("模板包不存在", "template_package_not_found", 404)
        cur_ver = int(meta["current_version"])
        target_ver = int(body.target_version)
        if target_ver == cur_ver:
            raise WorkflowError(f"当前已是 v{cur_ver}，无需回滚", "template_rollback_noop", 409)
        target_dir = pkg_dir / "versions" / f"v{target_ver}"
        if not target_dir.is_dir():
            raise WorkflowError(
                f"目标历史版本 v{target_ver} 不存在", "template_version_not_found", 404
            )

        cur_dir = pkg_dir / "versions" / f"v{cur_ver}"
        cur_snap = _read_json_file(cur_dir / "snapshot.json", {})
        cur_ph = _read_json_file(cur_dir / "placeholders.json", {})
        cur_ex = _read_json_file(cur_dir / "extraction_rules.json", {})

        tpl_filename = str(meta["template_filename"])
        target_bytes = (target_dir / tpl_filename).read_bytes()
        target_ph = _read_json_file(target_dir / "placeholders.json", {})
        target_ex = _read_json_file(target_dir / "extraction_rules.json", {})
        target_snap = _read_json_file(target_dir / "snapshot.json", {})
        target_outline = list(target_snap.get("outline") or [])

        qa_meta: dict[str, Any] = {}
        if meta["format"] == "pptx":
            qa_meta["slide_overflow_check"] = ooxml_engine.inspect_pptx_slide_overflow(target_bytes)
        diff_meta = _compute_version_diff(
            cur_snap,
            cur_ph,
            cur_ex,
            list(cur_snap.get("outline") or []),
            _sha256(target_bytes),
            target_ph,
            target_ex,
            target_outline,
            qa_meta,
        )
        next_ver = cur_ver + 1
        snap = _write_version_snapshot_atomic(
            pkg_dir,
            version_num=next_ver,
            template_filename=tpl_filename,
            template_bytes=target_bytes,
            placeholders_doc=target_ph,
            extraction_rules=target_ex,
            outline=target_outline,
            diff_metadata=diff_meta,
            parent_version=cur_ver,
            change_summary=body.reason or f"从 v{cur_ver} 一键回滚至 v{target_ver}",
            actor_id=actor_id,
            rolled_back_from=target_ver,
        )
        meta["current_version"] = next_ver
        meta["version_count"] = int(meta.get("version_count") or cur_ver) + 1
        meta["updated_at"] = time.time()
        _atomic_write(
            pkg_dir / "meta.json",
            (json.dumps(meta, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
        )

    log.info(
        "template_package_rolled_back",
        package_id=package_id,
        from_version=cur_ver,
        target_version=target_ver,
        new_version=next_ver,
    )
    return {
        "ok": True,
        "package": meta,
        "snapshot": snap,
        "rolled_back_to": target_ver,
        "diff": diff_meta,
        "placeholders": target_ph,
        "extraction_rules": target_ex,
    }


def download_template_package_version_route(
    package_id: str, version: int, request: Request
) -> Response:
    pkg_dir = _pkg_dir(request, package_id)
    with _PKG_LOCK:
        meta = _read_json_file(pkg_dir / "meta.json", None)
        if not isinstance(meta, dict):
            raise WorkflowError("模板包不存在", "template_package_not_found", 404)
        vdir = pkg_dir / "versions" / f"v{version}"
        tpl_filename = str(meta["template_filename"])
        fpath = vdir / tpl_filename
        if not fpath.is_file():
            raise WorkflowError(
                f"模板版本 v{version} 文件不存在", "template_version_not_found", 404
            )
        raw = fpath.read_bytes()
    ext = Path(tpl_filename).suffix.lower() or f".{meta.get('format', 'docx')}"
    ascii_stem = (
        re.sub(r"[^A-Za-z0-9._-]+", "_", f"{package_id}-v{version}").strip("._") or "template"
    )
    ascii_name = f"{ascii_stem}{ext}"
    display_stem = (
        re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", str(meta.get("name") or package_id)).strip("._ ")
        or package_id
    )
    utf8_name = f"{display_stem}-v{version}{ext}"
    disposition = f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(utf8_name)}"
    return Response(
        content=raw,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": disposition,
            "X-Content-Type-Options": "nosniff",
        },
    )
