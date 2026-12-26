"""Engine 2 Modern Markdown Exporter: publication-grade PDF & reference-DOCX.

Capabilities (zero new pip packages; honest host detection + graceful fallback):
- PDF export priority:
  1. `typst` CLI (if installed on host) -> native Typst publication-grade PDF
  2. `weasyprint` Python library (if installed) -> CSS `@page` HTML-Paged PDF
  3. Headless LibreOffice (`soffice`) HTML-Paged -> PDF (when available)
  4. `reportlab` pure-Python publication A4 PDF with CJK font discovery (always available)
- Word `.docx` export priority:
  1. `pandoc --reference-doc=<style.docx>` using institutional Zinc baseline (or custom reference)
  2. Clean styled `python-docx` fallback supporting headings, inline styling, GFM tables,
     blockquotes, lists, raster images, and `.chart.json` rendered charts.
"""

from __future__ import annotations

import hashlib
import html
import importlib.util
import io
import os
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import suppress
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

from docx import Document as DocxDocument
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor
from fastapi import Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from . import correction_impact, document_preview, draft_handoff, editor
from .models import WorkflowError

log = get_logger(__name__)

ExportTargetFormat = Literal["pdf", "docx"]
PdfEngineChoice = Literal["auto", "typst", "weasyprint", "html_paged_soffice", "reportlab"]
DocxEngineChoice = Literal["auto", "pandoc", "python_docx"]

_TYPST_CANDIDATES = ("/opt/homebrew/bin/typst", "/usr/local/bin/typst", "/usr/bin/typst")
_PANDOC_CANDIDATES = ("/opt/homebrew/bin/pandoc", "/usr/local/bin/pandoc", "/usr/bin/pandoc")

_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*#*\s*$")
_UL_RE = re.compile(r"^\s*[-*+]\s+(.+)$")
_OL_RE = re.compile(r"^\s*(\d+)\.\s+(.+)$")
_HR_RE = re.compile(r"^\s*(?:---+|\*\*\*+|___+)\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$")
_IMAGE_LINE_RE = re.compile(r"^\s*!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)\s*$")
_CHART_LINK_RE = re.compile(
    r"^\s*!?\[([^\]]*)\]\(([^)\s]+\.chart\.json)(?:\s+\"[^\"]*\")?\)\s*$", re.IGNORECASE
)
_INLINE_RE = re.compile(r"(\*\*[^*\n]+?\*\*|`[^`\n]+?`|\*[^*\n]+?\*)")

_CJK_FONT_CANDIDATES = (
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/Hiragino Sans GB.ttc",
    "/System/Library/Fonts/Supplemental/Songti.ttc",
    "/Library/Fonts/Arial Unicode.ttf",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
)


class ModernExportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: ExportTargetFormat = "pdf"
    filename: str = Field(default="", max_length=160)
    markdown: str = Field(default="", max_length=300000)
    title: str = Field(default="", max_length=200)
    subtitle: str = Field(default="", max_length=300)
    period: str = Field(default="", max_length=80)
    author: str = Field(default="Research Workbench", max_length=120)
    prefer_engine: str = Field(default="auto", max_length=40)
    reference_doc: str = Field(default="", max_length=240)
    save_as_artifact: bool = False
    download: bool = False


def find_typst() -> str | None:
    found = shutil.which("typst")
    if found:
        return found
    for path in _TYPST_CANDIDATES:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def find_pandoc() -> str | None:
    found = shutil.which("pandoc")
    if found:
        return found
    for path in _PANDOC_CANDIDATES:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def has_weasyprint() -> bool:
    return importlib.util.find_spec("weasyprint") is not None


def has_reportlab() -> bool:
    return importlib.util.find_spec("reportlab") is not None


def detect_export_capabilities() -> dict[str, Any]:
    """Honest host export capability matrix without faking unavailable tools."""
    typst_path = find_typst()
    pandoc_path = find_pandoc()
    weasy_ok = has_weasyprint()
    soffice_path = document_preview.find_soffice()
    reportlab_ok = has_reportlab()

    pdf_primary = (
        "typst"
        if typst_path
        else (
            "weasyprint"
            if weasy_ok
            else (
                "html_paged_soffice"
                if soffice_path
                else ("reportlab" if reportlab_ok else "unavailable")
            )
        )
    )
    docx_primary = "pandoc_reference_doc" if pandoc_path else "python_docx_fallback"

    return {
        "host_platform": sys.platform,
        "pdf": {
            "primary_engine": pdf_primary,
            "typst": {"available": bool(typst_path), "path": typst_path or ""},
            "weasyprint": {"available": weasy_ok},
            "html_paged_soffice": {"available": bool(soffice_path), "path": soffice_path or ""},
            "reportlab": {"available": reportlab_ok},
        },
        "docx": {
            "primary_engine": docx_primary,
            "pandoc": {"available": bool(pandoc_path), "path": pandoc_path or ""},
            "python_docx": {"available": True},
            "default_zinc_reference_doc": True,
        },
    }


def _resolve_local_asset(asset_ref: str, base_dir: Path | None) -> Path | None:
    if base_dir is None:
        return None
    cleaned = asset_ref.strip().split("?", 1)[0].split("#", 1)[0]
    if not cleaned or re.match(r"^(?:https?|data|ftp|mailto|javascript):", cleaned, re.IGNORECASE):
        return None
    root = base_dir.resolve()
    candidate = (root / cleaned.lstrip("/")).resolve()
    try:
        if not candidate.is_relative_to(root) or not candidate.is_file():
            return None
        return candidate
    except OSError:
        return None


def _render_chart_json_to_png(chart_path: Path, out_dir: Path) -> Path | None:
    """Render a `.chart.json` spec to a PNG using FinGPT's existing Pillow renderer."""
    try:
        from ..fingpt_harness.chart_spec import parse_chart_spec, render_chart_png

        raw = chart_path.read_bytes()
        spec = parse_chart_spec(raw)
        png_bytes = render_chart_png(spec)
        target = out_dir / f"{chart_path.stem}-{hashlib.sha256(raw).hexdigest()[:8]}.png"
        target.write_bytes(png_bytes)
        return target
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "modern_export_chart_json_render_failed",
            chart_name=chart_path.name,
            error_type=type(exc).__name__,
        )
        return None


def _parse_markdown_blocks(
    markdown: str, *, base_dir: Path | None = None, asset_tmp_dir: Path | None = None
) -> list[dict[str, Any]]:
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: list[dict[str, Any]] = []
    idx = 0
    n = len(lines)

    while idx < n:
        raw_line = lines[idx]
        stripped = raw_line.strip()
        if not stripped:
            idx += 1
            continue

        if stripped.startswith("```"):
            lang = stripped[3:].strip()
            code_lines: list[str] = []
            idx += 1
            while idx < n and not lines[idx].strip().startswith("```"):
                code_lines.append(lines[idx])
                idx += 1
            idx += 1
            blocks.append({"type": "code", "lang": lang, "text": "\n".join(code_lines)})
            continue

        heading = _HEADING_RE.match(stripped)
        if heading:
            blocks.append(
                {
                    "type": "heading",
                    "level": len(heading.group(1)),
                    "text": heading.group(2).strip(),
                }
            )
            idx += 1
            continue

        if _HR_RE.match(stripped):
            blocks.append({"type": "hr"})
            idx += 1
            continue

        chart_m = _CHART_LINK_RE.match(stripped)
        if chart_m:
            caption, ref = chart_m.group(1).strip(), chart_m.group(2).strip()
            resolved = _resolve_local_asset(ref, base_dir)
            img_path = (
                _render_chart_json_to_png(resolved, asset_tmp_dir)
                if resolved is not None and asset_tmp_dir is not None
                else None
            )
            blocks.append(
                {
                    "type": "image",
                    "caption": caption or Path(ref).stem,
                    "ref": ref,
                    "path": img_path,
                }
            )
            idx += 1
            continue

        img_m = _IMAGE_LINE_RE.match(stripped)
        if img_m:
            caption, ref = img_m.group(1).strip(), img_m.group(2).strip()
            resolved = _resolve_local_asset(ref, base_dir)
            blocks.append(
                {
                    "type": "image",
                    "caption": caption or Path(ref).stem,
                    "ref": ref,
                    "path": resolved,
                }
            )
            idx += 1
            continue

        if "|" in stripped and idx + 1 < n and _TABLE_SEP_RE.match(lines[idx + 1]):
            headers = [c.strip() for c in stripped.strip("|").split("|")]
            idx += 2
            rows: list[list[str]] = []
            while idx < n and lines[idx].strip() and "|" in lines[idx]:
                row = [c.strip() for c in lines[idx].strip().strip("|").split("|")]
                while len(row) < len(headers):
                    row.append("")
                rows.append(row[: len(headers)])
                idx += 1
            blocks.append({"type": "table", "headers": headers, "rows": rows})
            continue

        if stripped.startswith(">"):
            q_lines: list[str] = []
            while idx < n and lines[idx].strip().startswith(">"):
                q_lines.append(lines[idx].strip().lstrip(">").strip())
                idx += 1
            blocks.append({"type": "quote", "text": " ".join(q_lines)})
            continue

        if _UL_RE.match(raw_line):
            items: list[str] = []
            while idx < n:
                m_ul = _UL_RE.match(lines[idx])
                if not m_ul:
                    break
                items.append(m_ul.group(1).strip())
                idx += 1
            blocks.append({"type": "ul", "items": items})
            continue

        if _OL_RE.match(raw_line):
            items = []
            while idx < n:
                m_ol = _OL_RE.match(lines[idx])
                if not m_ol:
                    break
                items.append(m_ol.group(2).strip())
                idx += 1
            blocks.append({"type": "ol", "items": items})
            continue

        para_lines = [stripped]
        idx += 1
        while (
            idx < n
            and lines[idx].strip()
            and not _HEADING_RE.match(lines[idx].strip())
            and not _HR_RE.match(lines[idx].strip())
            and not _UL_RE.match(lines[idx])
            and not _OL_RE.match(lines[idx])
            and not lines[idx].strip().startswith(("```", ">"))
            and not _IMAGE_LINE_RE.match(lines[idx].strip())
        ):
            if "|" in lines[idx] and idx + 1 < n and _TABLE_SEP_RE.match(lines[idx + 1]):
                break
            para_lines.append(lines[idx].strip())
            idx += 1
        blocks.append({"type": "paragraph", "text": " ".join(para_lines)})

    return blocks


def build_default_zinc_reference_docx() -> bytes:
    """Create a clean buy-side Zinc monochrome institutional `reference.docx` baseline."""
    doc = DocxDocument()
    for section in doc.sections:
        section.top_margin = Inches(0.85)
        section.bottom_margin = Inches(0.85)
        section.left_margin = Inches(0.9)
        section.right_margin = Inches(0.9)

    normal = doc.styles["Normal"]
    normal.font.name = "PingFang SC"
    normal.font.size = Pt(10.5)
    normal.font.color.rgb = RGBColor(0x18, 0x18, 0x1B)
    rpr = normal._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), "PingFang SC")
    normal.paragraph_format.line_spacing = 1.45
    normal.paragraph_format.space_after = Pt(6)

    for lvl, sz in ((1, 18), (2, 14), (3, 12), (4, 11)):
        style_name = f"Heading {lvl}"
        if style_name in doc.styles:
            st = doc.styles[style_name]
            st.font.name = "PingFang SC"
            st.font.size = Pt(sz)
            st.font.bold = True
            st.font.color.rgb = (
                RGBColor(0x18, 0x18, 0x1B) if lvl <= 2 else RGBColor(0x3F, 0x3F, 0x46)
            )
            st.paragraph_format.space_before = Pt(14 if lvl == 1 else 10)
            st.paragraph_format.space_after = Pt(6)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _set_cell_shading(cell: Any, fill_hex: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill_hex)
    tc_pr.append(shd)


def _set_table_borders(table: Any, color_hex: str = "D4D4D8") -> None:
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single")
        el.set(qn("w:sz"), "4")
        el.set(qn("w:space"), "0")
        el.set(qn("w:color"), color_hex)
        borders.append(el)
    tbl_pr.append(borders)


def _add_inline_runs(paragraph: Any, text: str) -> None:
    pos = 0
    for m in _INLINE_RE.finditer(text):
        if m.start() > pos:
            paragraph.add_run(text[pos : m.start()])
        token = m.group(0)
        if token.startswith("**") and token.endswith("**"):
            run = paragraph.add_run(token[2:-2])
            run.bold = True
        elif token.startswith("`") and token.endswith("`"):
            run = paragraph.add_run(token[1:-1])
            run.font.name = "Menlo"
            run.font.size = Pt(9.5)
        elif token.startswith("*") and token.endswith("*"):
            run = paragraph.add_run(token[1:-1])
            run.italic = True
        else:
            paragraph.add_run(token)
        pos = m.end()
    if pos < len(text):
        paragraph.add_run(text[pos:])


def _export_docx_python_fallback(
    markdown: str,
    *,
    title: str,
    subtitle: str,
    period: str,
    author: str,
    reference_docx_bytes: bytes | None,
    base_dir: Path | None,
) -> bytes:
    base_bytes = reference_docx_bytes or build_default_zinc_reference_docx()
    doc = DocxDocument(io.BytesIO(base_bytes))
    # Remove any placeholder paragraphs from reference doc
    for p in list(doc.paragraphs):
        p._element.getparent().remove(p._element)

    if title.strip():
        h = doc.add_heading(title.strip(), level=1)
        h.alignment = WD_ALIGN_PARAGRAPH.LEFT
    meta_parts = [p for p in (f"报告期：{period}" if period else "", subtitle, author) if p]
    if meta_parts:
        meta_p = doc.add_paragraph(" ｜ ".join(meta_parts))
        for r in meta_p.runs:
            r.font.size = Pt(9.5)
            r.font.color.rgb = RGBColor(0x71, 0x71, 0x7A)

    with tempfile.TemporaryDirectory(prefix="rwb-md-docx-") as tmpdir:
        blocks = _parse_markdown_blocks(markdown, base_dir=base_dir, asset_tmp_dir=Path(tmpdir))
        for blk in blocks:
            btype = blk["type"]
            if btype == "heading":
                doc.add_heading(blk["text"], level=min(4, max(1, int(blk["level"]))))
            elif btype == "paragraph":
                p = doc.add_paragraph()
                _add_inline_runs(p, blk["text"])
            elif btype == "quote":
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = Inches(0.25)
                ppr = p._p.get_or_add_pPr()
                pbdr = OxmlElement("w:pBdr")
                left = OxmlElement("w:left")
                left.set(qn("w:val"), "single")
                left.set(qn("w:sz"), "12")
                left.set(qn("w:space"), "8")
                left.set(qn("w:color"), "71717A")
                pbdr.append(left)
                ppr.append(pbdr)
                run = p.add_run(blk["text"])
                run.font.color.rgb = RGBColor(0x52, 0x52, 0x5B)
            elif btype == "code":
                p = doc.add_paragraph()
                run = p.add_run(blk["text"])
                run.font.name = "Menlo"
                run.font.size = Pt(9)
            elif btype in {"ul", "ol"}:
                style = "List Bullet" if btype == "ul" else "List Number"
                for item in blk["items"]:
                    p = doc.add_paragraph(style=style if style in doc.styles else None)
                    _add_inline_runs(p, item)
            elif btype == "table":
                headers = blk["headers"]
                rows = blk["rows"]
                tbl = doc.add_table(rows=1 + len(rows), cols=max(1, len(headers)))
                tbl.alignment = WD_TABLE_ALIGNMENT.CENTER
                _set_table_borders(tbl)
                for c_idx, h_text in enumerate(headers):
                    cell = tbl.rows[0].cells[c_idx]
                    _set_cell_shading(cell, "F4F4F5")
                    p = cell.paragraphs[0]
                    r = p.add_run(h_text)
                    r.bold = True
                    r.font.size = Pt(9.5)
                for r_idx, row in enumerate(rows, 1):
                    for c_idx, val in enumerate(row):
                        cell = tbl.rows[r_idx].cells[c_idx]
                        p = cell.paragraphs[0]
                        r = p.add_run(val)
                        r.font.size = Pt(9.5)
            elif btype == "image":
                img_path = blk.get("path")
                if isinstance(img_path, Path) and img_path.is_file():
                    with suppress(Exception):
                        doc.add_picture(str(img_path), width=Inches(5.8))
                        cap = doc.add_paragraph(f"图：{blk.get('caption') or ''}")
                        cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                        for r in cap.runs:
                            r.font.size = Pt(8.5)
                            r.font.color.rgb = RGBColor(0x71, 0x71, 0x7A)
                else:
                    p = doc.add_paragraph(f"[图表引用：{blk.get('caption') or blk.get('ref')}]")
                    for r in p.runs:
                        r.font.color.rgb = RGBColor(0x71, 0x71, 0x7A)
            elif btype == "hr":
                p = doc.add_paragraph("─" * 48)
                for r in p.runs:
                    r.font.color.rgb = RGBColor(0xD4, 0xD4, 0xD8)

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def export_markdown_to_docx(
    markdown: str,
    *,
    title: str = "",
    subtitle: str = "",
    period: str = "",
    author: str = "Research Workbench",
    reference_docx_bytes: bytes | None = None,
    base_dir: Path | None = None,
    prefer_engine: DocxEngineChoice = "auto",
) -> tuple[bytes, dict[str, Any]]:
    """Convert modern Markdown to styled Word `.docx` using Pandoc `--reference-doc` or fallback."""
    pandoc_path = find_pandoc()
    use_pandoc = bool(pandoc_path) and prefer_engine in {"auto", "pandoc"}
    degraded_reason = ""

    if use_pandoc and pandoc_path:
        try:
            with tempfile.TemporaryDirectory(prefix="rwb-pandoc-") as tmpdir:
                tmp = Path(tmpdir)
                ref_file = tmp / "reference.docx"
                ref_file.write_bytes(reference_docx_bytes or build_default_zinc_reference_docx())
                # Pre-render `.chart.json` links to local PNGs so Pandoc embeds them natively
                processed_md = markdown
                if base_dir is not None:

                    def _replace_chart(match: re.Match[str]) -> str:
                        cap, ref = match.group(1).strip(), match.group(2).strip()
                        resolved = _resolve_local_asset(ref, base_dir)
                        if resolved is not None:
                            png = _render_chart_json_to_png(resolved, tmp)
                            if png is not None:
                                return f"![{cap}]({png.as_posix()})"
                        return match.group(0)

                    processed_md = re.sub(
                        r"!?\[([^\]]*)\]\(([^)\s]+\.chart\.json)(?:\s+\"[^\"]*\")?\)",
                        _replace_chart,
                        processed_md,
                        flags=re.IGNORECASE,
                    )
                header_lines: list[str] = []
                if title.strip() and not re.match(r"^\s*#\s+", processed_md):
                    header_lines.append(f"# {title.strip()}")
                meta_parts = [
                    p for p in (f"报告期：{period}" if period else "", subtitle, author) if p
                ]
                if meta_parts:
                    header_lines.append(" ｜ ".join(meta_parts))
                md_body = (
                    "\n\n".join(header_lines) + "\n\n" if header_lines else ""
                ) + processed_md
                src_md = tmp / "input.md"
                out_docx = tmp / "output.docx"
                src_md.write_text(md_body, encoding="utf-8")
                cmd = [
                    pandoc_path,
                    str(src_md),
                    "-f",
                    "markdown+pipe_tables+fenced_code_blocks+strikeout",
                    "-t",
                    "docx",
                    f"--reference-doc={ref_file}",
                    "-o",
                    str(out_docx),
                ]
                if base_dir is not None:
                    cmd.extend(["--resource-path", f"{base_dir}:{tmp}"])
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    timeout=60,
                    check=False,
                    shell=False,
                )
                if proc.returncode == 0 and out_docx.is_file():
                    raw = out_docx.read_bytes()
                    return raw, {
                        "engine_used": "pandoc_reference_doc",
                        "pandoc_available": True,
                        "reference_doc_used": "custom" if reference_docx_bytes else "builtin_zinc",
                        "fallback_used": False,
                        "degraded_reason": "",
                    }
                degraded_reason = (
                    f"Pandoc 转换失败（退出码 {proc.returncode}），已优雅降级至 python-docx"
                )
                log.warning(
                    "modern_export_pandoc_failed",
                    returncode=proc.returncode,
                    stderr=(proc.stderr or "")[:240],
                )
        except (OSError, subprocess.SubprocessError) as exc:
            degraded_reason = f"Pandoc 调用异常（{type(exc).__name__}），已优雅降级至 python-docx"
            log.warning("modern_export_pandoc_error", error_type=type(exc).__name__)
    elif not pandoc_path and prefer_engine in {"auto", "pandoc"}:
        degraded_reason = "宿主机未安装 pandoc，已自动降级为内置 python-docx 样式排版引擎"

    raw = _export_docx_python_fallback(
        markdown,
        title=title,
        subtitle=subtitle,
        period=period,
        author=author,
        reference_docx_bytes=reference_docx_bytes,
        base_dir=base_dir,
    )
    return raw, {
        "engine_used": "python_docx_fallback",
        "pandoc_available": bool(pandoc_path),
        "reference_doc_used": "custom" if reference_docx_bytes else "builtin_zinc",
        "fallback_used": prefer_engine != "python_docx",
        "degraded_reason": degraded_reason,
    }


def _typst_escape(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("#", "\\#")
        .replace("$", "\\$")
        .replace("*", "\\*")
        .replace("_", "\\_")
        .replace("<", "\\<")
        .replace(">", "\\>")
        .replace("@", "\\@")
    )


def _export_pdf_typst(
    typst_path: str,
    markdown: str,
    *,
    title: str,
    subtitle: str,
    period: str,
    author: str,
    base_dir: Path | None,
) -> bytes:
    with tempfile.TemporaryDirectory(prefix="rwb-typst-") as tmpdir:
        tmp = Path(tmpdir)
        blocks = _parse_markdown_blocks(markdown, base_dir=base_dir, asset_tmp_dir=tmp)
        lines = [
            '#set page(paper: "a4", margin: (x: 20mm, y: 20mm),',
            f'  header: align(right, text(size: 8.5pt, fill: rgb("#71717A"))[{_typst_escape(title or "研究报告")}]),',
            '  footer: context align(right, text(size: 8.5pt, fill: rgb("#71717A"))[Page #counter(page).display()]),',
            ")",
            '#set text(size: 10.5pt, fill: rgb("#18181B"))',
            "#set par(leading: 0.72em, justify: false)",
        ]
        if title.strip():
            lines.append(f"= {_typst_escape(title.strip())}")
        meta = " | ".join(p for p in (f"报告期：{period}" if period else "", subtitle, author) if p)
        if meta:
            lines.append(f'#text(size: 9pt, fill: rgb("#71717A"))[{_typst_escape(meta)}]')
            lines.append('#line(length: 100%, stroke: 0.5pt + rgb("#E4E4E7"))')
        for blk in blocks:
            bt = blk["type"]
            if bt == "heading":
                prefix = "=" * min(4, max(1, int(blk["level"])))
                lines.append(f"{prefix} {_typst_escape(blk['text'])}")
            elif bt == "paragraph":
                lines.append(_typst_escape(blk["text"]) + "\n")
            elif bt == "quote":
                lines.append(
                    f'#block(inset: (left: 10pt, y: 6pt), stroke: (left: 2.5pt + rgb("#71717A")), fill: rgb("#FAFAFA"))[{_typst_escape(blk["text"])}]'
                )
            elif bt == "ul":
                for item in blk["items"]:
                    lines.append(f"- {_typst_escape(item)}")
            elif bt == "ol":
                for item in blk["items"]:
                    lines.append(f"+ {_typst_escape(item)}")
            elif bt == "table":
                cols = len(blk["headers"])
                cells = [f"[*{_typst_escape(h)}*]" for h in blk["headers"]]
                for row in blk["rows"]:
                    cells.extend(f"[{_typst_escape(c)}]" for c in row)
                lines.append(
                    f"#table(columns: {cols}, stroke: 0.5pt + rgb(\"#D4D4D8\"), {', '.join(cells)})"
                )
            elif bt == "image" and isinstance(blk.get("path"), Path) and blk["path"].is_file():
                rel_copy = tmp / blk["path"].name
                if rel_copy != blk["path"]:
                    shutil.copy2(blk["path"], rel_copy)
                lines.append(f'#image("{rel_copy.name}", width: 92%)')
            elif bt == "hr":
                lines.append('#line(length: 100%, stroke: 0.5pt + rgb("#E4E4E7"))')
        src_typ = tmp / "report.typ"
        out_pdf = tmp / "report.pdf"
        src_typ.write_text("\n\n".join(lines), encoding="utf-8")
        proc = subprocess.run(
            [typst_path, "compile", str(src_typ), str(out_pdf)],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
            shell=False,
        )
        if proc.returncode != 0 or not out_pdf.is_file():
            raise RuntimeError(f"typst compile failed ({proc.returncode}): {proc.stderr[:240]}")
        return out_pdf.read_bytes()


def _build_paged_html(
    markdown: str,
    *,
    title: str,
    subtitle: str,
    period: str,
    author: str,
    base_dir: Path | None,
    asset_tmp_dir: Path,
) -> str:
    blocks = _parse_markdown_blocks(markdown, base_dir=base_dir, asset_tmp_dir=asset_tmp_dir)
    parts: list[str] = []
    if title.strip():
        parts.append(f'<h1 class="doc-title">{html.escape(title.strip())}</h1>')
    meta_items = [p for p in (f"报告期：{period}" if period else "", subtitle, author) if p]
    if meta_items:
        parts.append(f'<div class="doc-meta">{html.escape(" ｜ ".join(meta_items))}</div>')

    def _fmt_inline(text: str) -> str:
        esc = html.escape(text)
        esc = re.sub(r"`([^`]+)`", r"<code>\1</code>", esc)
        esc = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", esc)
        esc = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", esc)
        return esc

    for blk in blocks:
        bt = blk["type"]
        if bt == "heading":
            lvl = min(4, max(1, int(blk["level"])))
            parts.append(f"<h{lvl}>{_fmt_inline(blk['text'])}</h{lvl}>")
        elif bt == "paragraph":
            parts.append(f"<p>{_fmt_inline(blk['text'])}</p>")
        elif bt == "quote":
            parts.append(f"<blockquote>{_fmt_inline(blk['text'])}</blockquote>")
        elif bt == "code":
            parts.append(f"<pre><code>{html.escape(blk['text'])}</code></pre>")
        elif bt == "ul":
            parts.append(
                "<ul>" + "".join(f"<li>{_fmt_inline(i)}</li>" for i in blk["items"]) + "</ul>"
            )
        elif bt == "ol":
            parts.append(
                "<ol>" + "".join(f"<li>{_fmt_inline(i)}</li>" for i in blk["items"]) + "</ol>"
            )
        elif bt == "table":
            th = "".join(f"<th>{_fmt_inline(h)}</th>" for h in blk["headers"])
            tb = "".join(
                "<tr>" + "".join(f"<td>{_fmt_inline(c)}</td>" for c in r) + "</tr>"
                for r in blk["rows"]
            )
            parts.append(f"<table><thead><tr>{th}</tr></thead><tbody>{tb}</tbody></table>")
        elif bt == "image":
            p_img = blk.get("path")
            if isinstance(p_img, Path) and p_img.is_file():
                parts.append(
                    f'<figure><img src="file://{p_img.as_posix()}" />'
                    f"<figcaption>{html.escape(str(blk.get('caption') or ''))}</figcaption></figure>"
                )
        elif bt == "hr":
            parts.append("<hr />")

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>{html.escape(title or "研究报告")}</title>
<style>
@page {{
  size: A4;
  margin: 18mm 18mm 20mm 18mm;
  @top-right {{ content: "{html.escape(title or '研究报告')}"; font-size: 8pt; color: #71717a; }}
  @bottom-right {{ content: counter(page) " / " counter(pages); font-size: 8pt; color: #71717a; }}
}}
body {{
  font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
  font-size: 10.5pt; line-height: 1.65; color: #18181b;
}}
.doc-title {{ font-size: 18pt; margin: 0 0 6pt; border-bottom: 1.5pt solid #18181b; padding-bottom: 6pt; }}
.doc-meta {{ font-size: 9pt; color: #71717a; margin-bottom: 14pt; }}
h1 {{ font-size: 16pt; margin: 16pt 0 8pt; }}
h2 {{ font-size: 13pt; margin: 14pt 0 6pt; border-bottom: 0.6pt solid #e4e4e7; padding-bottom: 3pt; }}
h3 {{ font-size: 11.5pt; margin: 10pt 0 4pt; color: #3f3f46; }}
p {{ margin: 0 0 8pt; }}
blockquote {{ margin: 8pt 0; padding: 6pt 10pt; border-left: 2.5pt solid #71717a; background: #fafafa; color: #3f3f46; }}
table {{ width: 100%; border-collapse: collapse; margin: 10pt 0; font-size: 9.5pt; }}
th, td {{ border: 0.5pt solid #d4d4d8; padding: 5pt 7pt; text-align: left; }}
th {{ background: #f4f4f5; font-weight: 600; }}
pre {{ background: #f4f4f5; padding: 8pt; border-radius: 3pt; font-size: 9pt; white-space: pre-wrap; }}
figure {{ margin: 10pt 0; text-align: center; }}
figure img {{ max-width: 96%; height: auto; }}
figcaption {{ font-size: 8.5pt; color: #71717a; margin-top: 4pt; }}
hr {{ border: none; border-top: 0.6pt solid #e4e4e7; margin: 12pt 0; }}
</style>
</head>
<body>
{"".join(parts)}
</body>
</html>"""


def _export_pdf_reportlab(
    markdown: str,
    *,
    title: str,
    subtitle: str,
    period: str,
    author: str,
    base_dir: Path | None,
) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import mm
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import (
        HRFlowable,
        Image,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    font_name = "Helvetica"
    for cand in _CJK_FONT_CANDIDATES:
        if os.path.isfile(cand):
            try:
                registered = "RWBZincCJK"
                if registered not in pdfmetrics.getRegisteredFontNames():
                    pdfmetrics.registerFont(TTFont(registered, cand, subfontIndex=0))
                font_name = registered
                break
            except Exception as exc:  # noqa: BLE001
                log.debug("modern_export_cjk_font_skip", error_type=type(exc).__name__)
                continue

    styles = getSampleStyleSheet()
    zinc_900 = colors.HexColor("#18181B")
    zinc_600 = colors.HexColor("#52525B")
    zinc_500 = colors.HexColor("#71717A")
    zinc_200 = colors.HexColor("#E4E4E7")
    zinc_100 = colors.HexColor("#F4F4F5")

    s_title = ParagraphStyle(
        "RwbTitle",
        parent=styles["Title"],
        fontName=font_name,
        fontSize=17,
        leading=22,
        textColor=zinc_900,
        alignment=0,
        spaceAfter=6,
    )
    s_meta = ParagraphStyle(
        "RwbMeta",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=9,
        leading=13,
        textColor=zinc_500,
        spaceAfter=10,
    )
    s_body = ParagraphStyle(
        "RwbBody",
        parent=styles["Normal"],
        fontName=font_name,
        fontSize=10,
        leading=15.5,
        textColor=zinc_900,
        spaceAfter=6,
    )
    s_quote = ParagraphStyle(
        "RwbQuote",
        parent=s_body,
        leftIndent=12,
        textColor=zinc_600,
        backColor=colors.HexColor("#FAFAFA"),
    )
    s_h = {
        1: ParagraphStyle(
            "RwbH1", parent=s_body, fontSize=14, leading=19, spaceBefore=12, spaceAfter=6
        ),
        2: ParagraphStyle(
            "RwbH2", parent=s_body, fontSize=12, leading=17, spaceBefore=10, spaceAfter=5
        ),
        3: ParagraphStyle(
            "RwbH3",
            parent=s_body,
            fontSize=11,
            leading=15,
            spaceBefore=8,
            spaceAfter=4,
            textColor=zinc_600,
        ),
        4: ParagraphStyle(
            "RwbH4",
            parent=s_body,
            fontSize=10.5,
            leading=14.5,
            spaceBefore=6,
            spaceAfter=4,
            textColor=zinc_600,
        ),
    }

    story: list[Any] = []
    if title.strip():
        story.append(Paragraph(html.escape(title.strip()), s_title))
    meta_parts = [p for p in (f"报告期：{period}" if period else "", subtitle, author) if p]
    if meta_parts:
        story.append(Paragraph(html.escape(" ｜ ".join(meta_parts)), s_meta))
    story.append(HRFlowable(width="100%", thickness=0.8, color=zinc_200, spaceAfter=10))

    with tempfile.TemporaryDirectory(prefix="rwb-rl-pdf-") as tmpdir:
        blocks = _parse_markdown_blocks(markdown, base_dir=base_dir, asset_tmp_dir=Path(tmpdir))
        for blk in blocks:
            bt = blk["type"]
            if bt == "heading":
                lvl = min(4, max(1, int(blk["level"])))
                story.append(Paragraph(html.escape(blk["text"]), s_h[lvl]))
            elif bt == "paragraph":
                story.append(Paragraph(html.escape(blk["text"]), s_body))
            elif bt == "quote":
                story.append(Paragraph(html.escape(blk["text"]), s_quote))
            elif bt == "code":
                story.append(Paragraph(html.escape(blk["text"]).replace("\n", "<br/>"), s_quote))
            elif bt == "ul":
                for item in blk["items"]:
                    story.append(Paragraph(f"• {html.escape(item)}", s_body))
            elif bt == "ol":
                for idx_i, item in enumerate(blk["items"], 1):
                    story.append(Paragraph(f"{idx_i}. {html.escape(item)}", s_body))
            elif bt == "table":
                data = [
                    [Paragraph(html.escape(h), s_body) for h in blk["headers"]],
                    *[[Paragraph(html.escape(c), s_body) for c in row] for row in blk["rows"]],
                ]
                tbl = Table(data, repeatRows=1)
                tbl.setStyle(
                    TableStyle(
                        [
                            ("BACKGROUND", (0, 0), (-1, 0), zinc_100),
                            ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#D4D4D8")),
                            ("VALIGN", (0, 0), (-1, -1), "TOP"),
                            ("TOPPADDING", (0, 0), (-1, -1), 4),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                            ("LEFTPADDING", (0, 0), (-1, -1), 6),
                            ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                        ]
                    )
                )
                story.append(tbl)
                story.append(Spacer(1, 6))
            elif bt == "image":
                p_img = blk.get("path")
                if isinstance(p_img, Path) and p_img.is_file():
                    with suppress(Exception):
                        story.append(
                            Image(str(p_img), width=160 * mm, height=85 * mm, kind="proportional")
                        )
                        story.append(Spacer(1, 6))
            elif bt == "hr":
                story.append(
                    HRFlowable(
                        width="100%", thickness=0.5, color=zinc_200, spaceBefore=6, spaceAfter=6
                    )
                )

        buf = io.BytesIO()
        doc = SimpleDocTemplate(
            buf,
            pagesize=A4,
            leftMargin=18 * mm,
            rightMargin=18 * mm,
            topMargin=18 * mm,
            bottomMargin=18 * mm,
            title=title or "研究报告",
            author=author,
        )
        doc.build(story)
        return buf.getvalue()


def export_markdown_to_pdf(
    markdown: str,
    *,
    title: str = "",
    subtitle: str = "",
    period: str = "",
    author: str = "Research Workbench",
    base_dir: Path | None = None,
    prefer_engine: PdfEngineChoice = "auto",
) -> tuple[bytes, dict[str, Any]]:
    """Convert modern Markdown to publication-grade PDF with honest capability fallback."""
    caps = detect_export_capabilities()["pdf"]
    typst_path = caps["typst"]["path"] or None
    weasy_ok = bool(caps["weasyprint"]["available"])
    soffice_path = caps["html_paged_soffice"]["path"] or None
    reportlab_ok = bool(caps["reportlab"]["available"])

    order = (
        [prefer_engine]
        if prefer_engine != "auto"
        else ["typst", "weasyprint", "html_paged_soffice", "reportlab"]
    )
    if prefer_engine != "auto":
        for fallback in ("typst", "weasyprint", "html_paged_soffice", "reportlab"):
            if fallback not in order:
                order.append(fallback)

    errors: list[str] = []
    for engine in order:
        if engine == "typst" and typst_path:
            try:
                raw = _export_pdf_typst(
                    typst_path,
                    markdown,
                    title=title,
                    subtitle=subtitle,
                    period=period,
                    author=author,
                    base_dir=base_dir,
                )
                return raw, {
                    "engine_used": "typst",
                    "fallback_used": prefer_engine not in {"auto", "typst"},
                    "degraded_reason": "; ".join(errors),
                    "available_engines": caps,
                }
            except Exception as exc:  # noqa: BLE001
                errors.append(f"typst 失败({type(exc).__name__})")
        elif engine == "weasyprint" and weasy_ok:
            try:
                import weasyprint  # type: ignore[import-not-found]

                with tempfile.TemporaryDirectory(prefix="rwb-weasy-") as tmpdir:
                    html_str = _build_paged_html(
                        markdown,
                        title=title,
                        subtitle=subtitle,
                        period=period,
                        author=author,
                        base_dir=base_dir,
                        asset_tmp_dir=Path(tmpdir),
                    )
                    raw = weasyprint.HTML(string=html_str).write_pdf()
                return raw, {
                    "engine_used": "weasyprint",
                    "fallback_used": prefer_engine not in {"auto", "weasyprint"},
                    "degraded_reason": "; ".join(errors),
                    "available_engines": caps,
                }
            except Exception as exc:  # noqa: BLE001
                errors.append(f"weasyprint 失败({type(exc).__name__})")
        elif engine == "html_paged_soffice" and soffice_path:
            try:
                with tempfile.TemporaryDirectory(prefix="rwb-html-pdf-") as tmpdir:
                    tmp = Path(tmpdir)
                    html_str = _build_paged_html(
                        markdown,
                        title=title,
                        subtitle=subtitle,
                        period=period,
                        author=author,
                        base_dir=base_dir,
                        asset_tmp_dir=tmp,
                    )
                    src_html = tmp / "report.html"
                    out_dir = tmp / "out"
                    out_dir.mkdir(parents=True, exist_ok=True)
                    src_html.write_text(html_str, encoding="utf-8")
                    profile = tmp / "profile"
                    profile.mkdir(parents=True, exist_ok=True)
                    proc = subprocess.run(
                        [
                            soffice_path,
                            "--headless",
                            "--norestore",
                            f"-env:UserInstallation=file://{profile.as_posix()}",
                            "--convert-to",
                            "pdf",
                            "--outdir",
                            str(out_dir),
                            str(src_html),
                        ],
                        capture_output=True,
                        text=True,
                        timeout=60,
                        check=False,
                        shell=False,
                        env=document_preview._soffice_env(tmp),
                    )
                    out_pdf = out_dir / "report.pdf"
                    if proc.returncode == 0 and out_pdf.is_file():
                        return out_pdf.read_bytes(), {
                            "engine_used": "html_paged_soffice",
                            "fallback_used": bool(not typst_path and not weasy_ok),
                            "degraded_reason": "; ".join(errors)
                            or "宿主机未安装 typst/weasyprint，使用无头 HTML-Paged(soffice) 排版输出 PDF",
                            "available_engines": caps,
                        }
                    errors.append(f"soffice 失败(code={proc.returncode})")
            except Exception as exc:  # noqa: BLE001
                errors.append(f"soffice 异常({type(exc).__name__})")
        elif engine == "reportlab" and reportlab_ok:
            raw = _export_pdf_reportlab(
                markdown,
                title=title,
                subtitle=subtitle,
                period=period,
                author=author,
                base_dir=base_dir,
            )
            return raw, {
                "engine_used": "reportlab",
                "fallback_used": prefer_engine != "reportlab",
                "degraded_reason": "; ".join(errors)
                or "宿主机未安装 typst/weasyprint，已优雅降级至内置 ReportLab 出版级 PDF 引擎",
                "available_engines": caps,
            }

    raise WorkflowError(
        "当前宿主未找到可用的 PDF 排版引擎（typst/weasyprint/soffice/reportlab 均不可用）",
        "pdf_exporter_unavailable",
        503,
    )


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


def export_run_modern_route(run_id: str, body: ModernExportRequest, request: Request) -> Any:
    if body.save_as_artifact:
        _enforce_write_boundary(request)
    manager = request.app.state.research.report_workflows
    base_dir: Path | None = None
    markdown_text = body.markdown
    resolved_title = body.title.strip()
    resolved_period = body.period.strip()
    ref_docx_bytes: bytes | None = None
    source_name = body.filename.strip()

    with manager.catalog._exclusive():
        row = editor._run(manager, run_id, auto_attach=True)
        run_root = manager.catalog.run_path(run_id)
        base_dir = run_root / "outputs"
        wf_row = manager.catalog._row(row["workflow_id"])
        if not resolved_title:
            resolved_title = str(wf_row.get("draft_manifest", {}).get("name") or row["workflow_id"])
        if not resolved_period:
            resolved_period = str(row.get("period_label") or "")
        if not markdown_text.strip():
            if not source_name:
                md_candidates = [
                    name
                    for name in row["editor"]["versions"]
                    if Path(name).suffix.lower() in {".md", ".markdown"}
                ]
                if not md_candidates:
                    raise WorkflowError(
                        "当前期次没有 Markdown (.md) 稿件，请指定 filename 或传入 markdown 正文",
                        "markdown_source_required",
                        422,
                    )
                source_name = md_candidates[0]
            raw_md = editor._current(manager, row, source_name)
            markdown_text = raw_md.decode("utf-8", errors="replace")
        if body.reference_doc:
            ref_candidate = (base_dir / Path(body.reference_doc).name).resolve()
            if ref_candidate.is_relative_to(base_dir.resolve()) and ref_candidate.is_file():
                ref_docx_bytes = ref_candidate.read_bytes()

    if body.format == "pdf":
        pref_pdf: PdfEngineChoice = (
            body.prefer_engine  # type: ignore[assignment]
            if body.prefer_engine
            in {"auto", "typst", "weasyprint", "html_paged_soffice", "reportlab"}
            else "auto"
        )
        out_bytes, meta = export_markdown_to_pdf(
            markdown_text,
            title=resolved_title,
            subtitle=body.subtitle,
            period=resolved_period,
            author=body.author,
            base_dir=base_dir,
            prefer_engine=pref_pdf,
        )
        out_ext = "pdf"
        media_type = "application/pdf"
    else:
        pref_docx: DocxEngineChoice = (
            body.prefer_engine  # type: ignore[assignment]
            if body.prefer_engine in {"auto", "pandoc", "python_docx"}
            else "auto"
        )
        out_bytes, meta = export_markdown_to_docx(
            markdown_text,
            title=resolved_title,
            subtitle=body.subtitle,
            period=resolved_period,
            author=body.author,
            reference_docx_bytes=ref_docx_bytes,
            base_dir=base_dir,
            prefer_engine=pref_docx,
        )
        out_ext = "docx"
        media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

    stem = Path(source_name).stem if source_name else "report"
    safe_stem = re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fff]+", "_", stem).strip("_") or "report"
    out_filename = f"{safe_stem}.{out_ext}"
    sha = hashlib.sha256(out_bytes).hexdigest()

    if body.save_as_artifact:
        with manager.catalog._exclusive():
            live_row = editor._run(manager, run_id, auto_attach=True)
            editor._writable(live_row)
            manager.harness.ingest_artifact(
                run_id,
                filename=out_filename,
                content_bytes=out_bytes,
                source_label="modern_export",
                editor_write=True,
            )

    log.info(
        "modern_export_completed",
        run_id=run_id,
        format=body.format,
        engine=meta["engine_used"],
        bytes_len=len(out_bytes),
    )

    if body.download:
        ascii_name = f"export.{out_ext}"
        disposition = (
            f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{quote(out_filename)}"
        )
        return Response(
            content=out_bytes,
            media_type=media_type,
            headers={
                "Content-Disposition": disposition,
                "X-Content-Type-Options": "nosniff",
                "X-RWB-Export-Engine": str(meta["engine_used"]),
                "X-RWB-Export-Sha256": sha,
            },
        )

    return {
        "ok": True,
        "run_id": run_id,
        "format": body.format,
        "filename": out_filename,
        "size_bytes": len(out_bytes),
        "sha256": sha,
        "saved_as_artifact": body.save_as_artifact,
        **meta,
    }
