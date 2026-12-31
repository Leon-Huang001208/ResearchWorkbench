"""Report-grade Word (.docx) renderer for FinGPT exporters."""

from __future__ import annotations

import io
from typing import Any

from .models import ExportChart, ExportContext, _facade


def _docx_set_font(
    run: Any,
    *,
    size_pt: float,
    bold: bool = False,
    italic: bool = False,
    color_hex: str | None = None,
    mono: bool = False,
) -> None:
    from docx.oxml import OxmlElement  # type: ignore[import-untyped]
    from docx.oxml.ns import qn  # type: ignore[import-untyped]
    from docx.shared import Pt, RGBColor  # type: ignore[import-untyped]

    font_name = "Courier New" if mono else "PingFang SC"
    run.font.name = font_name
    run.font.size = Pt(size_pt)
    run.bold = bold
    run.italic = italic
    if color_hex:
        run.font.color.rgb = RGBColor.from_string(color_hex.lstrip("#"))
    r_pr = run._r.get_or_add_rPr()
    r_fonts = r_pr.find(qn("w:rFonts"))
    if r_fonts is None:
        r_fonts = OxmlElement("w:rFonts")
        r_pr.insert(0, r_fonts)
    r_fonts.set(qn("w:ascii"), "Consolas" if mono else "Calibri")
    r_fonts.set(qn("w:hAnsi"), "Consolas" if mono else "Calibri")
    r_fonts.set(qn("w:eastAsia"), "PingFang SC")


def _docx_set_cell_shading(cell: Any, fill_hex: str) -> None:
    from docx.oxml import OxmlElement  # type: ignore[import-untyped]
    from docx.oxml.ns import qn  # type: ignore[import-untyped]

    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill_hex.lstrip("#"))
    tc_pr.append(shd)


def _docx_set_cell_margins(
    cell: Any, *, top: int = 90, bottom: int = 90, left: int = 130, right: int = 130
) -> None:
    from docx.oxml import OxmlElement  # type: ignore[import-untyped]
    from docx.oxml.ns import qn  # type: ignore[import-untyped]

    tc_pr = cell._tc.get_or_add_tcPr()
    tc_mar = OxmlElement("w:tcMar")
    for side, val in (("top", top), ("bottom", bottom), ("left", left), ("right", right)):
        node = OxmlElement(f"w:{side}")
        node.set(qn("w:w"), str(val))
        node.set(qn("w:type"), "dxa")
        tc_mar.append(node)
    tc_pr.append(tc_mar)


def _docx_set_cell_borders(cell: Any, borders: dict[str, tuple[str, int, str]]) -> None:
    from docx.oxml import OxmlElement  # type: ignore[import-untyped]
    from docx.oxml.ns import qn  # type: ignore[import-untyped]

    tc_pr = cell._tc.get_or_add_tcPr()
    tc_borders = OxmlElement("w:tcBorders")
    for side, (val, sz, color) in borders.items():
        edge = OxmlElement(f"w:{side}")
        edge.set(qn("w:val"), val)
        if val != "none":
            edge.set(qn("w:sz"), str(sz))
            edge.set(qn("w:space"), "0")
            edge.set(qn("w:color"), color.lstrip("#"))
        tc_borders.append(edge)
    tc_pr.append(tc_borders)


def _docx_add_field(paragraph: Any, field_name: str) -> None:
    from docx.oxml import OxmlElement  # type: ignore[import-untyped]
    from docx.oxml.ns import qn  # type: ignore[import-untyped]

    ex = _facade()
    run = paragraph.add_run()
    ex._docx_set_font(run, size_pt=8.5, color_hex="64748B")
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {field_name} "
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    run._r.append(fld_begin)
    run._r.append(instr)
    run._r.append(fld_sep)
    run._r.append(fld_end)


def _docx_add_inline_runs(
    paragraph: Any,
    text: str,
    *,
    size_pt: float = 10.5,
    base_color: str = "1E293B",
    base_bold: bool = False,
    citation_map: dict[str, int] | None = None,
) -> None:
    ex = _facade()
    for kind, value in ex._tokenize_inline(text, citation_map=citation_map):
        run = paragraph.add_run(value)
        if kind == "bold":
            ex._docx_set_font(run, size_pt=size_pt, bold=True, color_hex="0F172A")
        elif kind == "italic":
            ex._docx_set_font(run, size_pt=size_pt, italic=True, color_hex=base_color)
        elif kind == "code":
            ex._docx_set_font(run, size_pt=max(8.5, size_pt - 1.0), color_hex="0F2942", mono=True)
        elif kind == "citation":
            ex._docx_set_font(run, size_pt=max(7.5, size_pt - 2.0), bold=True, color_hex="1D4ED8")
            run.font.superscript = True
        elif kind == "link":
            ex._docx_set_font(run, size_pt=size_pt, bold=base_bold, color_hex="1D4ED8")
            run.underline = True
        else:
            ex._docx_set_font(run, size_pt=size_pt, bold=base_bold, color_hex=base_color)


def _docx_add_callout(
    doc: Any,
    *,
    kind: str,
    title: str,
    lines: list[str],
    citation_map: dict[str, int] | None = None,
) -> None:
    from docx.shared import Cm, Pt  # type: ignore[import-untyped]

    ex = _facade()
    palette = {
        "conclusion": ("1D4ED8", "EFF6FF", "1E3A8A"),
        "risk": ("B45309", "FFFBEB", "92400E"),
        "note": ("475569", "F8FAFC", "334155"),
    }
    border_hex, fill_hex, title_hex = palette.get(kind, palette["note"])

    tbl = doc.add_table(rows=1, cols=1)
    tbl.autofit = False
    cell = tbl.cell(0, 0)
    cell.width = Cm(16.6)
    ex._docx_set_cell_shading(cell, fill_hex)
    ex._docx_set_cell_margins(cell, top=110, bottom=110, left=180, right=160)
    ex._docx_set_cell_borders(
        cell,
        {
            "left": ("single", 24, border_hex),
            "top": ("single", 4, "E2E8F0"),
            "right": ("single", 4, "E2E8F0"),
            "bottom": ("single", 4, "E2E8F0"),
        },
    )
    title_p = cell.paragraphs[0]
    title_p.paragraph_format.space_before = Pt(0)
    title_p.paragraph_format.space_after = Pt(4)
    r_title = title_p.add_run(title)
    ex._docx_set_font(r_title, size_pt=10.5, bold=True, color_hex=title_hex)

    for idx, ln in enumerate(lines):
        p = cell.add_paragraph()
        p.paragraph_format.space_before = Pt(1)
        p.paragraph_format.space_after = Pt(2 if idx < len(lines) - 1 else 0)
        p.paragraph_format.line_spacing = 1.25
        ex._docx_add_inline_runs(
            p, ln, size_pt=10.0, base_color="1E293B", citation_map=citation_map
        )

    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_before = Pt(0)
    spacer.paragraph_format.space_after = Pt(6)


def _docx_add_three_line_table(
    doc: Any,
    headers: list[str],
    rows: list[list[str]],
    alignments: list[str],
    *,
    citation_map: dict[str, int] | None = None,
) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH  # type: ignore[import-untyped]
    from docx.oxml import OxmlElement  # type: ignore[import-untyped]
    from docx.shared import Pt  # type: ignore[import-untyped]

    ex = _facade()
    align_map = {
        "left": WD_ALIGN_PARAGRAPH.LEFT,
        "center": WD_ALIGN_PARAGRAPH.CENTER,
        "right": WD_ALIGN_PARAGRAPH.RIGHT,
    }
    col_count = max(1, len(headers))
    tbl = doc.add_table(rows=1 + len(rows), cols=col_count)
    tbl.autofit = True

    # Header row
    hdr_row = tbl.rows[0]
    tr_pr = hdr_row._tr.get_or_add_trPr()
    tr_pr.append(OxmlElement("w:tblHeader"))
    tr_pr.append(OxmlElement("w:cantSplit"))
    for c_idx, h_text in enumerate(headers):
        cell = hdr_row.cells[c_idx]
        ex._docx_set_cell_shading(cell, "F1F5F9")
        ex._docx_set_cell_margins(cell, top=80, bottom=80, left=100, right=100)
        ex._docx_set_cell_borders(
            cell,
            {
                "top": ("single", 12, "0F2942"),
                "bottom": ("single", 8, "0F2942"),
                "left": ("none", 0, "FFFFFF"),
                "right": ("none", 0, "FFFFFF"),
            },
        )
        p = cell.paragraphs[0]
        p.alignment = align_map.get(
            alignments[c_idx] if c_idx < len(alignments) else "left", WD_ALIGN_PARAGRAPH.LEFT
        )
        p.paragraph_format.space_before = Pt(0)
        p.paragraph_format.space_after = Pt(0)
        ex._docx_add_inline_runs(
            p,
            h_text,
            size_pt=9.5,
            base_color="0F2942",
            base_bold=True,
            citation_map=citation_map,
        )

    # Body rows with zebra tint & closing rule
    for r_idx, row_vals in enumerate(rows):
        row_obj = tbl.rows[r_idx + 1]
        row_obj._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        is_last = r_idx == len(rows) - 1
        is_zebra = r_idx % 2 == 1
        for c_idx in range(col_count):
            cell = row_obj.cells[c_idx]
            if is_zebra:
                ex._docx_set_cell_shading(cell, "F8FAFC")
            ex._docx_set_cell_margins(cell, top=65, bottom=65, left=100, right=100)
            ex._docx_set_cell_borders(
                cell,
                {
                    "top": ("none", 0, "FFFFFF"),
                    "bottom": (("single", 12, "0F2942") if is_last else ("single", 4, "E2E8F0")),
                    "left": ("none", 0, "FFFFFF"),
                    "right": ("none", 0, "FFFFFF"),
                },
            )
            p = cell.paragraphs[0]
            p.alignment = align_map.get(
                alignments[c_idx] if c_idx < len(alignments) else "left", WD_ALIGN_PARAGRAPH.LEFT
            )
            p.paragraph_format.space_before = Pt(0)
            p.paragraph_format.space_after = Pt(0)
            val = row_vals[c_idx] if c_idx < len(row_vals) else ""
            ex._docx_add_inline_runs(
                p, val, size_pt=9.0, base_color="1E293B", citation_map=citation_map
            )

    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_before = Pt(0)
    spacer.paragraph_format.space_after = Pt(6)


def _docx_add_chart(doc: Any, chart: ExportChart, fig_num: int) -> bool:
    from docx.enum.text import WD_ALIGN_PARAGRAPH  # type: ignore[import-untyped]
    from docx.shared import Mm, Pt  # type: ignore[import-untyped]

    ex = _facade()
    if chart.raster_bytes is None or chart.width <= 0 or chart.height <= 0:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(
            f"[图 {fig_num}：{chart.caption}（矢量文件 {chart.filename}，已随 ZIP 成果包附带）]"
        )
        ex._docx_set_font(r, size_pt=9.0, italic=True, color_hex="64748B")
        return False

    max_w_mm = 158.0
    max_h_mm = 112.0
    aspect = chart.width / float(chart.height)
    target_w_mm = min(max_w_mm, max_h_mm * aspect)

    img_p = doc.add_paragraph()
    img_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    img_p.paragraph_format.space_before = Pt(6)
    img_p.paragraph_format.space_after = Pt(3)
    img_p.paragraph_format.keep_with_next = True
    img_p.add_run().add_picture(io.BytesIO(chart.raster_bytes), width=Mm(target_w_mm))

    foot_note = (chart.footnote or chart.source_note or "").strip()
    cap_p = doc.add_paragraph()
    cap_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap_p.paragraph_format.space_before = Pt(0)
    cap_p.paragraph_format.space_after = Pt(2 if foot_note else 8)
    if foot_note:
        cap_p.paragraph_format.keep_with_next = True
    r_cap = cap_p.add_run(f"图 {fig_num}：{chart.caption}")
    ex._docx_set_font(r_cap, size_pt=9.0, bold=True, color_hex="334155")

    if foot_note:
        fn_p = doc.add_paragraph()
        fn_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        fn_p.paragraph_format.space_before = Pt(0)
        fn_p.paragraph_format.space_after = Pt(8)
        r_fn = fn_p.add_run(foot_note)
        ex._docx_set_font(r_fn, size_pt=8.0, color_hex="64748B")
    return True


def render_report_docx(ctx: ExportContext) -> tuple[bytes, int]:
    """Render institutional research-grade Word (.docx) with cover, tables, callouts & charts."""
    from docx import Document  # type: ignore[import-untyped]
    from docx.enum.text import WD_ALIGN_PARAGRAPH  # type: ignore[import-untyped]
    from docx.oxml import OxmlElement  # type: ignore[import-untyped]
    from docx.oxml.ns import qn  # type: ignore[import-untyped]
    from docx.shared import Cm, Mm, Pt  # type: ignore[import-untyped]

    ex = _facade()
    doc = Document()
    section = doc.sections[0]
    section.page_width = Mm(210)
    section.page_height = Mm(297)
    section.left_margin = Mm(22)
    section.right_margin = Mm(22)
    section.top_margin = Mm(24)
    section.bottom_margin = Mm(24)

    is_report = ctx.scope == "report"
    section.different_first_page_header_footer = is_report

    # Configure running header & footer (body pages)
    hdr_p = section.header.paragraphs[0]
    hdr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r_hdr = hdr_p.add_run(f"FinGPT 研究报告 ｜ {ctx.title[:60]}")
    ex._docx_set_font(r_hdr, size_pt=8.5, color_hex="64748B")
    p_bdr = OxmlElement("w:pBdr")
    bot = OxmlElement("w:bottom")
    bot.set(qn("w:val"), "single")
    bot.set(qn("w:sz"), "4")
    bot.set(qn("w:space"), "4")
    bot.set(qn("w:color"), "CBD5E1")
    p_bdr.append(bot)
    hdr_p._p.get_or_add_pPr().append(p_bdr)

    ftr_p = section.footer.paragraphs[0]
    ftr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r_ftr_l = ftr_p.add_run("FinGPT 智能投研 · 内部研究参考    第 ")
    ex._docx_set_font(r_ftr_l, size_pt=8.5, color_hex="64748B")
    ex._docx_add_field(ftr_p, "PAGE")
    r_ftr_m = ftr_p.add_run(" / ")
    ex._docx_set_font(r_ftr_m, size_pt=8.5, color_hex="64748B")
    ex._docx_add_field(ftr_p, "NUMPAGES")
    r_ftr_r = ftr_p.add_run(" 页")
    ex._docx_set_font(r_ftr_r, size_pt=8.5, color_hex="64748B")

    # Cover Page (Report) or Compact Header (Notes)
    eyebrow = doc.add_paragraph()
    eyebrow.paragraph_format.space_before = Pt(36 if is_report else 0)
    eyebrow.paragraph_format.space_after = Pt(8)
    r_eye = eyebrow.add_run(
        "RESEARCH WORKBENCH · FINGPT RESEARCH REPORT"
        if is_report
        else "RESEARCH WORKBENCH · PERSONAL WORK NOTES"
    )
    ex._docx_set_font(r_eye, size_pt=9.5, bold=True, color_hex="1D4ED8")

    title_p = doc.add_paragraph()
    title_p.paragraph_format.space_before = Pt(4)
    title_p.paragraph_format.space_after = Pt(12)
    r_t = title_p.add_run(ctx.title)
    ex._docx_set_font(r_t, size_pt=22.0 if is_report else 16.0, bold=True, color_hex="0F2942")

    if is_report and ctx.research_question:
        cover_q = ex.format_cover_question(ctx.research_question)
        if cover_q:
            q_p = doc.add_paragraph()
            q_p.paragraph_format.space_before = Pt(0)
            q_p.paragraph_format.space_after = Pt(18)
            r_q = q_p.add_run(f"研究问题：{cover_q}")
            ex._docx_set_font(r_q, size_pt=11.0, color_hex="475569")

    # Metadata summary card
    meta_rows = ex._build_cover_meta_rows(ctx)
    meta_tbl = doc.add_table(rows=len(meta_rows), cols=2)
    meta_tbl.autofit = False
    for idx, (label, val) in enumerate(meta_rows):
        c0, c1 = meta_tbl.rows[idx].cells
        c0.width = Cm(4.4)
        c1.width = Cm(12.2)
        ex._docx_set_cell_shading(c0, "F8FAFC")
        ex._docx_set_cell_shading(c1, "FFFFFF")
        ex._docx_set_cell_margins(c0, top=70, bottom=70, left=120, right=100)
        ex._docx_set_cell_margins(c1, top=70, bottom=70, left=120, right=100)
        border_spec = {
            "top": ("single", 4, "E2E8F0"),
            "bottom": ("single", 4, "E2E8F0"),
            "left": ("none", 0, "FFFFFF"),
            "right": ("none", 0, "FFFFFF"),
        }
        ex._docx_set_cell_borders(c0, border_spec)
        ex._docx_set_cell_borders(c1, border_spec)
        p0 = c0.paragraphs[0]
        p0.paragraph_format.space_after = Pt(0)
        ex._docx_set_font(p0.add_run(label), size_pt=9.5, bold=True, color_hex="475569")
        p1 = c1.paragraphs[0]
        p1.paragraph_format.space_after = Pt(0)
        ex._docx_set_font(p1.add_run(val), size_pt=9.5, color_hex="0F172A")

    if is_report:
        doc.add_page_break()
    else:
        sp = doc.add_paragraph()
        sp.paragraph_format.space_after = Pt(8)

    # Parse & render Markdown blocks
    bib_sources, citation_map = ex._resolve_export_sources(ctx)
    blocks = ex._parse_markdown_blocks(
        ctx.markdown,
        session_id=ctx.session_id,
        charts_by_rel=ctx.charts_by_rel,
    )
    embedded_rels: set[str] = set()
    embedded_count = 0
    fig_num = 0
    heading_sizes = {1: 16.0, 2: 13.5, 3: 11.5, 4: 10.5}
    heading_colors = {1: "0F2942", 2: "0F2942", 3: "1D4ED8", 4: "334155"}

    for blk in blocks:
        btype = blk["type"]
        if btype == "heading":
            lvl = int(blk["level"])
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(14 if lvl <= 2 else 10)
            p.paragraph_format.space_after = Pt(5)
            p.paragraph_format.keep_with_next = True
            ex._docx_add_inline_runs(
                p,
                blk["text"],
                size_pt=heading_sizes.get(lvl, 10.5),
                base_color=heading_colors.get(lvl, "0F2942"),
                base_bold=True,
                citation_map=citation_map,
            )
            if lvl == 1:
                pb = OxmlElement("w:pBdr")
                line_el = OxmlElement("w:bottom")
                line_el.set(qn("w:val"), "single")
                line_el.set(qn("w:sz"), "6")
                line_el.set(qn("w:space"), "3")
                line_el.set(qn("w:color"), "CBD5E1")
                pb.append(line_el)
                p._p.get_or_add_pPr().append(pb)
        elif btype == "callout":
            ex._docx_add_callout(
                doc,
                kind=blk["kind"],
                title=blk["title"],
                lines=blk["lines"],
                citation_map=citation_map,
            )
        elif btype == "table":
            ex._docx_add_three_line_table(
                doc,
                blk["headers"],
                blk["rows"],
                blk["alignments"],
                citation_map=citation_map,
            )
        elif btype == "ul":
            for item in blk["items"]:
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = Mm(6)
                p.paragraph_format.space_before = Pt(1)
                p.paragraph_format.space_after = Pt(3)
                p.paragraph_format.line_spacing = 1.25
                ex._docx_set_font(p.add_run("•  "), size_pt=10.0, bold=True, color_hex="1D4ED8")
                ex._docx_add_inline_runs(p, item, size_pt=10.0, citation_map=citation_map)
        elif btype == "ol":
            for idx, item in enumerate(blk["items"], start=1):
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = Mm(6)
                p.paragraph_format.space_before = Pt(1)
                p.paragraph_format.space_after = Pt(3)
                p.paragraph_format.line_spacing = 1.25
                ex._docx_set_font(
                    p.add_run(f"{idx}.  "), size_pt=10.0, bold=True, color_hex="0F2942"
                )
                ex._docx_add_inline_runs(p, item, size_pt=10.0, citation_map=citation_map)
        elif btype == "code":
            tbl = doc.add_table(rows=1, cols=1)
            cell = tbl.cell(0, 0)
            ex._docx_set_cell_shading(cell, "F8FAFC")
            ex._docx_set_cell_margins(cell, top=80, bottom=80, left=120, right=120)
            ex._docx_set_cell_borders(
                cell,
                {
                    "left": ("single", 8, "94A3B8"),
                    "top": ("single", 4, "E2E8F0"),
                    "right": ("single", 4, "E2E8F0"),
                    "bottom": ("single", 4, "E2E8F0"),
                },
            )
            p = cell.paragraphs[0]
            p.paragraph_format.space_after = Pt(0)
            ex._docx_set_font(p.add_run(blk["code"]), size_pt=8.5, color_hex="1E293B", mono=True)
            sp = doc.add_paragraph()
            sp.paragraph_format.space_after = Pt(4)
        elif btype == "image":
            chart = blk.get("chart")
            if isinstance(chart, ExportChart):
                fig_num += 1
                if ex._docx_add_chart(doc, chart, fig_num):
                    embedded_count += 1
                embedded_rels.add(chart.rel_path)
            else:
                p = doc.add_paragraph()
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                ex._docx_set_font(
                    p.add_run(ex._fallback_image_notice(blk)),
                    size_pt=9.0,
                    italic=True,
                    color_hex="64748B",
                )
        elif btype == "hr":
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(6)
            p.paragraph_format.space_after = Pt(6)
            pb = OxmlElement("w:pBdr")
            ln = OxmlElement("w:bottom")
            ln.set(qn("w:val"), "single")
            ln.set(qn("w:sz"), "4")
            ln.set(qn("w:space"), "1")
            ln.set(qn("w:color"), "CBD5E1")
            pb.append(ln)
            p._p.get_or_add_pPr().append(pb)
        elif btype == "paragraph":
            p = doc.add_paragraph()
            p.paragraph_format.space_before = Pt(2)
            p.paragraph_format.space_after = Pt(6)
            p.paragraph_format.line_spacing = 1.32
            ex._docx_add_inline_runs(p, blk["text"], size_pt=10.5, citation_map=citation_map)

    # Append remaining workspace charts not embedded inline
    remaining_charts = [c for c in ctx.charts if c.rel_path not in embedded_rels]
    if remaining_charts:
        h_p = doc.add_paragraph()
        h_p.paragraph_format.space_before = Pt(14)
        h_p.paragraph_format.space_after = Pt(6)
        h_p.paragraph_format.keep_with_next = True
        ex._docx_set_font(
            h_p.add_run("附图：工作区生成图表"), size_pt=13.5, bold=True, color_hex="0F2942"
        )
        for chart in remaining_charts:
            fig_num += 1
            if ex._docx_add_chart(doc, chart, fig_num):
                embedded_count += 1

    # Deduplicated, humanized numbered Bibliography (skipped if markdown already ends with one)
    if (
        bib_sources
        and is_report
        and not ex._markdown_has_equivalent_bibliography(ctx.markdown, bib_sources)
    ):
        b_h = doc.add_paragraph()
        b_h.paragraph_format.space_before = Pt(14)
        b_h.paragraph_format.space_after = Pt(6)
        b_h.paragraph_format.keep_with_next = True
        ex._docx_set_font(
            b_h.add_run("参考文献与数据来源"), size_pt=13.5, bold=True, color_hex="0F2942"
        )
        for idx, src in enumerate(bib_sources, start=1):
            entry = ex._structured_source_entry(idx, src)
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Mm(4)
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(3)
            p.paragraph_format.line_spacing = 1.22
            ex._docx_set_font(
                p.add_run(f"[{entry['num']}] "), size_pt=9.0, bold=True, color_hex="0F2942"
            )
            ex._docx_set_font(p.add_run(entry["title"]), size_pt=9.0, color_hex="1E293B")
            if entry["meta"]:
                ex._docx_set_font(p.add_run(f" — {entry['meta']}"), size_pt=8.5, color_hex="64748B")
            if entry["url"]:
                ex._docx_set_font(p.add_run(f" · {entry['url']}"), size_pt=8.5, color_hex="1D4ED8")

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue(), embedded_count
