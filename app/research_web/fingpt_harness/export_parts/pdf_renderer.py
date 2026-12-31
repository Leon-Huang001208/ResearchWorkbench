"""Standard A4 PDF renderer (.pdf via ReportLab) for FinGPT exporters."""

from __future__ import annotations

import html
import io
from pathlib import Path
from typing import Any

from .models import ExportChart, ExportContext, _facade


def _ensure_pdf_cjk_font() -> tuple[str, set[int] | None]:
    ex = _facade()
    with ex._PDF_FONT_LOCK:
        if ex._PDF_FONT_NAME is not None:
            return ex._PDF_FONT_NAME, ex._PDF_FONT_GLYPHS

        from reportlab.pdfbase import pdfmetrics  # type: ignore[import-untyped]
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont  # type: ignore[import-untyped]
        from reportlab.pdfbase.ttfonts import TTFont  # type: ignore[import-untyped]

        bundled = (
            Path(ex.__file__).resolve().parent.parent
            / "resources"
            / "fonts"
            / "NotoSansSC-Regular.ttf"
        )
        if bundled.is_file() and not bundled.is_symlink():
            try:
                ttf = TTFont("FinGPTCJK", str(bundled))
                pdfmetrics.registerFont(ttf)
                pdfmetrics.registerFontFamily(
                    "FinGPTCJK",
                    normal="FinGPTCJK",
                    bold="FinGPTCJK",
                    italic="FinGPTCJK",
                    boldItalic="FinGPTCJK",
                )
                ex._PDF_FONT_NAME = "FinGPTCJK"
                ex._PDF_FONT_GLYPHS = set(ttf.face.charToGlyph.keys())
                return ex._PDF_FONT_NAME, ex._PDF_FONT_GLYPHS
            except Exception as exc:  # noqa: BLE001
                ex.log.warning("fingpt_pdf_ttf_fallback", error_type=type(exc).__name__)

        cid_name = "STSong-Light"
        pdfmetrics.registerFont(UnicodeCIDFont(cid_name))
        pdfmetrics.registerFontFamily(
            cid_name,
            normal=cid_name,
            bold=cid_name,
            italic=cid_name,
            boldItalic=cid_name,
        )
        ex._PDF_FONT_NAME = cid_name
        ex._PDF_FONT_GLYPHS = None
        return ex._PDF_FONT_NAME, ex._PDF_FONT_GLYPHS


def _sanitize_pdf_text(text: str, glyphs: set[int] | None) -> str:
    if glyphs is None:
        return text
    chars: list[str] = []
    for ch in text:
        code = ord(ch)
        if ch in "\n\r\t " or code in glyphs:
            chars.append(ch)
        elif code > 0xFFFF:
            # Strip 4-byte emoji characters absent from CJK TTF to prevent missing-glyph boxes.
            continue
        else:
            chars.append(" ")
    return "".join(chars)


def _pdf_inline_markup(
    text: str,
    glyphs: set[int] | None,
    *,
    citation_map: dict[str, int] | None = None,
) -> str:
    ex = _facade()
    parts: list[str] = []
    for kind, value in ex._tokenize_inline(text, citation_map=citation_map):
        safe = html.escape(ex._sanitize_pdf_text(value, glyphs))
        if kind == "bold":
            parts.append(f"<b>{safe}</b>")
        elif kind == "italic":
            parts.append(f"<i>{safe}</i>")
        elif kind == "code":
            parts.append(f'<font name="Courier" color="#0F2942">{safe}</font>')
        elif kind == "citation":
            parts.append(f'<super><font color="#1D4ED8" size="7">{safe}</font></super>')
        elif kind == "link":
            parts.append(f'<font color="#1D4ED8"><u>{safe}</u></font>')
        else:
            parts.append(safe)
    return "".join(parts)


def render_report_pdf(ctx: ExportContext) -> tuple[bytes, int]:
    """Render standard A4 PDF with cover, running headers/footers/page numbers, tables & charts."""
    from reportlab.lib import colors  # type: ignore[import-untyped]
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT  # type: ignore[import-untyped]
    from reportlab.lib.pagesizes import A4  # type: ignore[import-untyped]
    from reportlab.lib.styles import ParagraphStyle  # type: ignore[import-untyped]
    from reportlab.lib.units import mm  # type: ignore[import-untyped]
    from reportlab.pdfgen import canvas as rl_canvas  # type: ignore[import-untyped]
    from reportlab.platypus import (  # type: ignore[import-untyped]
        HRFlowable,
        Image,
        KeepTogether,
        PageBreak,
        Paragraph,
        SimpleDocTemplate,
        Spacer,
        Table,
        TableStyle,
    )

    ex = _facade()
    font_name, glyphs = ex._ensure_pdf_cjk_font()
    is_report = ctx.scope == "report"
    navy = colors.HexColor("#0F2942")
    accent = colors.HexColor("#1D4ED8")
    ink = colors.HexColor("#1E293B")
    muted = colors.HexColor("#64748B")
    line_color = colors.HexColor("#CBD5E1")
    soft_bg = colors.HexColor("#F8FAFC")
    hdr_bg = colors.HexColor("#F1F5F9")

    safe_header_title = ex._sanitize_pdf_text(ctx.title[:46], glyphs)

    class _FinGPTCanvas(rl_canvas.Canvas):
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self._saved_page_states: list[dict[str, Any]] = []

        def showPage(self) -> None:
            self._saved_page_states.append(dict(self.__dict__))
            self._startPage()

        def save(self) -> None:
            total_pages = len(self._saved_page_states)
            for state in self._saved_page_states:
                self.__dict__.update(state)
                self._draw_chrome(total_pages)
                super().showPage()
            super().save()

        def _draw_chrome(self, total_pages: int) -> None:
            page_w, page_h = A4
            page_no = self._pageNumber
            self.saveState()
            if is_report and page_no == 1:
                # Institutional top accent band on cover page
                self.setFillColor(navy)
                self.rect(0, page_h - 8 * mm, page_w, 8 * mm, stroke=0, fill=1)
                self.setStrokeColor(line_color)
                self.setLineWidth(0.5)
                self.line(20 * mm, 18 * mm, page_w - 20 * mm, 18 * mm)
                self.setFont(font_name, 8)
                self.setFillColor(muted)
                self.drawString(20 * mm, 12.5 * mm, "FinGPT 智能投研 · 内部研究参考")
                self.drawRightString(page_w - 20 * mm, 12.5 * mm, ctx.generated_at)
            else:
                # Running header
                self.setFont(font_name, 8)
                self.setFillColor(muted)
                self.drawString(20 * mm, page_h - 14 * mm, "FinGPT 研究报告")
                self.drawRightString(page_w - 20 * mm, page_h - 14 * mm, safe_header_title)
                self.setStrokeColor(line_color)
                self.setLineWidth(0.5)
                self.line(20 * mm, page_h - 16.5 * mm, page_w - 20 * mm, page_h - 16.5 * mm)
                # Running footer with page numbers
                self.line(20 * mm, 16.5 * mm, page_w - 20 * mm, 16.5 * mm)
                self.drawString(20 * mm, 11.5 * mm, "FinGPT 智能投研 · 内部研究参考")
                self.drawRightString(
                    page_w - 20 * mm, 11.5 * mm, f"第 {page_no} / {total_pages} 页"
                )
            self.restoreState()

    styles = {
        "eyebrow": ParagraphStyle(
            "eyebrow", fontName=font_name, fontSize=9, leading=13, textColor=accent, wordWrap="CJK"
        ),
        "cover_title": ParagraphStyle(
            "cover_title",
            fontName=font_name,
            fontSize=21 if is_report else 15,
            leading=28 if is_report else 21,
            textColor=navy,
            wordWrap="CJK",
            spaceAfter=10,
        ),
        "cover_q": ParagraphStyle(
            "cover_q",
            fontName=font_name,
            fontSize=10.5,
            leading=16,
            textColor=muted,
            wordWrap="CJK",
            spaceAfter=16,
        ),
        "h1": ParagraphStyle(
            "h1",
            fontName=font_name,
            fontSize=14.5,
            leading=21,
            textColor=navy,
            wordWrap="CJK",
            spaceBefore=12,
            spaceAfter=6,
            keepWithNext=True,
        ),
        "h2": ParagraphStyle(
            "h2",
            fontName=font_name,
            fontSize=12.5,
            leading=18,
            textColor=navy,
            wordWrap="CJK",
            spaceBefore=10,
            spaceAfter=5,
            keepWithNext=True,
        ),
        "h3": ParagraphStyle(
            "h3",
            fontName=font_name,
            fontSize=11,
            leading=16,
            textColor=accent,
            wordWrap="CJK",
            spaceBefore=8,
            spaceAfter=4,
            keepWithNext=True,
        ),
        "h4": ParagraphStyle(
            "h4",
            fontName=font_name,
            fontSize=10,
            leading=15,
            textColor=ink,
            wordWrap="CJK",
            spaceBefore=6,
            spaceAfter=3,
            keepWithNext=True,
        ),
        "body": ParagraphStyle(
            "body",
            fontName=font_name,
            fontSize=9.8,
            leading=16,
            textColor=ink,
            wordWrap="CJK",
            splitLongWords=True,
            spaceAfter=6,
        ),
        "list": ParagraphStyle(
            "list",
            fontName=font_name,
            fontSize=9.6,
            leading=15.5,
            textColor=ink,
            leftIndent=12,
            firstLineIndent=-8,
            wordWrap="CJK",
            spaceAfter=3,
        ),
        "code": ParagraphStyle(
            "code",
            fontName="Courier",
            fontSize=8.2,
            leading=12,
            textColor=ink,
            wordWrap="CJK",
        ),
        "caption": ParagraphStyle(
            "caption",
            fontName=font_name,
            fontSize=8.5,
            leading=12,
            textColor=colors.HexColor("#334155"),
            alignment=TA_CENTER,
            wordWrap="CJK",
            spaceBefore=3,
            spaceAfter=2,
        ),
        "footnote": ParagraphStyle(
            "footnote",
            fontName=font_name,
            fontSize=7.6,
            leading=11,
            textColor=muted,
            alignment=TA_CENTER,
            wordWrap="CJK",
            spaceBefore=0,
            spaceAfter=8,
        ),
        "bib": ParagraphStyle(
            "bib",
            fontName=font_name,
            fontSize=8.5,
            leading=13.5,
            textColor=colors.HexColor("#334155"),
            wordWrap="CJK",
            spaceAfter=3,
        ),
    }

    usable_w = A4[0] - 40 * mm
    story: list[Any] = []

    # Cover Page / Header Block
    if is_report:
        story.append(Spacer(1, 24 * mm))
    story.append(
        Paragraph(
            (
                "RESEARCH WORKBENCH · FINGPT RESEARCH REPORT"
                if is_report
                else "RESEARCH WORKBENCH · PERSONAL WORK NOTES"
            ),
            styles["eyebrow"],
        )
    )
    story.append(Spacer(1, 3 * mm))
    story.append(
        Paragraph(html.escape(ex._sanitize_pdf_text(ctx.title, glyphs)), styles["cover_title"])
    )
    if is_report and ctx.research_question:
        cover_q = ex.format_cover_question(ctx.research_question)
        if cover_q:
            story.append(
                Paragraph(
                    f"研究问题：{html.escape(ex._sanitize_pdf_text(cover_q, glyphs))}",
                    styles["cover_q"],
                )
            )

    meta_cell_l = ParagraphStyle(
        "m_l", fontName=font_name, fontSize=9, leading=13, textColor=muted, wordWrap="CJK"
    )
    meta_cell_v = ParagraphStyle(
        "m_v", fontName=font_name, fontSize=9, leading=13, textColor=ink, wordWrap="CJK"
    )
    meta_data = [
        [
            Paragraph(html.escape(ex._sanitize_pdf_text(k, glyphs)), meta_cell_l),
            Paragraph(html.escape(ex._sanitize_pdf_text(v, glyphs)), meta_cell_v),
        ]
        for k, v in ex._build_cover_meta_rows(ctx)
    ]
    meta_tbl = Table(meta_data, colWidths=[usable_w * 0.28, usable_w * 0.72])
    meta_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), soft_bg),
                ("BACKGROUND", (1, 0), (1, -1), colors.white),
                ("LINEABOVE", (0, 0), (-1, 0), 0.8, navy),
                ("LINEBELOW", (0, -1), (-1, -1), 0.8, navy),
                ("LINEBELOW", (0, 0), (-1, -2), 0.4, colors.HexColor("#E2E8F0")),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                ("LEFTPADDING", (0, 0), (-1, -1), 8),
                ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
        )
    )
    story.append(meta_tbl)
    if is_report:
        story.append(PageBreak())
    else:
        story.append(Spacer(1, 6 * mm))

    def _append_chart(chart: ExportChart, fig_idx: int) -> bool:
        if chart.raster_bytes is None or chart.width <= 0 or chart.height <= 0:
            story.append(
                Paragraph(
                    html.escape(
                        ex._sanitize_pdf_text(
                            f"[图 {fig_idx}：{chart.caption}（矢量文件 {chart.filename}，详见 ZIP 成果包）]",
                            glyphs,
                        )
                    ),
                    styles["caption"],
                )
            )
            return False
        max_w = usable_w - 6 * mm
        max_h = 105 * mm
        scale = min(max_w / float(chart.width), max_h / float(chart.height), 1.0)
        draw_w = (
            max(40 * mm, chart.width * scale)
            if chart.width * scale < 40 * mm
            else chart.width * scale
        )
        draw_h = draw_w * (chart.height / float(chart.width))
        if draw_h > max_h:
            draw_h = max_h
            draw_w = draw_h * (chart.width / float(chart.height))
        rl_img = Image(io.BytesIO(chart.raster_bytes), width=draw_w, height=draw_h)
        rl_img.hAlign = "CENTER"
        cap = Paragraph(
            f"<b>{html.escape(ex._sanitize_pdf_text(f'图 {fig_idx}：{chart.caption}', glyphs))}</b>",
            styles["caption"],
        )
        items: list[Any] = [Spacer(1, 2 * mm), rl_img, cap]
        foot_note = (chart.footnote or chart.source_note or "").strip()
        if foot_note:
            items.append(
                Paragraph(
                    html.escape(ex._sanitize_pdf_text(foot_note, glyphs)),
                    styles["footnote"],
                )
            )
        else:
            items.append(Spacer(1, 2 * mm))
        story.append(KeepTogether(items))
        return True

    # Body blocks
    bib_sources, citation_map = ex._resolve_export_sources(ctx)
    blocks = ex._parse_markdown_blocks(
        ctx.markdown,
        session_id=ctx.session_id,
        charts_by_rel=ctx.charts_by_rel,
    )
    embedded_rels: set[str] = set()
    embedded_count = 0
    fig_num = 0

    for blk in blocks:
        btype = blk["type"]
        if btype == "heading":
            lvl = min(4, max(1, int(blk["level"])))
            story.append(
                Paragraph(
                    ex._pdf_inline_markup(blk["text"], glyphs, citation_map=citation_map),
                    styles[f"h{lvl}"],
                )
            )
            if lvl == 1:
                story.append(
                    HRFlowable(width="100%", thickness=0.6, color=line_color, spaceAfter=6)
                )
        elif btype == "callout":
            pal = {
                "conclusion": ("#1D4ED8", "#EFF6FF", "#1E3A8A"),
                "risk": ("#B45309", "#FFFBEB", "#92400E"),
                "note": ("#475569", "#F8FAFC", "#334155"),
            }
            b_hex, f_hex, t_hex = pal.get(blk["kind"], pal["note"])
            c_title_style = ParagraphStyle(
                f"ct_{blk['kind']}",
                fontName=font_name,
                fontSize=9.8,
                leading=14,
                textColor=colors.HexColor(t_hex),
                wordWrap="CJK",
                spaceAfter=3,
            )
            c_body_style = ParagraphStyle(
                f"cb_{blk['kind']}",
                fontName=font_name,
                fontSize=9.3,
                leading=14.5,
                textColor=ink,
                wordWrap="CJK",
                spaceAfter=2,
            )
            cell_flow = [Paragraph(f"<b>{html.escape(blk['title'])}</b>", c_title_style)]
            for ln in blk["lines"]:
                cell_flow.append(
                    Paragraph(
                        ex._pdf_inline_markup(ln, glyphs, citation_map=citation_map),
                        c_body_style,
                    )
                )
            c_tbl = Table([[cell_flow]], colWidths=[usable_w])
            c_tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(f_hex)),
                        ("LINEBEFORE", (0, 0), (0, -1), 3.0, colors.HexColor(b_hex)),
                        ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
                        ("TOPPADDING", (0, 0), (-1, -1), 7),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 7),
                        ("LEFTPADDING", (0, 0), (-1, -1), 10),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 9),
                    ]
                )
            )
            story.append(c_tbl)
            story.append(Spacer(1, 3 * mm))
        elif btype == "table":
            headers = blk["headers"]
            rows = blk["rows"]
            aligns = blk["alignments"]
            col_count = max(1, len(headers))
            col_w = usable_w / float(col_count)
            ta_map = {"left": TA_LEFT, "center": TA_CENTER, "right": TA_RIGHT}
            t_data: list[list[Any]] = []
            hdr_cells = []
            for c_idx, h_text in enumerate(headers):
                align = ta_map.get(aligns[c_idx] if c_idx < len(aligns) else "left", TA_LEFT)
                h_style = ParagraphStyle(
                    f"th_{c_idx}",
                    fontName=font_name,
                    fontSize=8.8,
                    leading=12.5,
                    textColor=navy,
                    alignment=align,
                    wordWrap="CJK",
                )
                hdr_cells.append(
                    Paragraph(
                        f"<b>{ex._pdf_inline_markup(h_text, glyphs, citation_map=citation_map)}</b>",
                        h_style,
                    )
                )
            t_data.append(hdr_cells)
            for row_vals in rows:
                r_cells = []
                for c_idx in range(col_count):
                    align = ta_map.get(aligns[c_idx] if c_idx < len(aligns) else "left", TA_LEFT)
                    d_style = ParagraphStyle(
                        f"td_{c_idx}",
                        fontName=font_name,
                        fontSize=8.5,
                        leading=12,
                        textColor=ink,
                        alignment=align,
                        wordWrap="CJK",
                    )
                    val = row_vals[c_idx] if c_idx < len(row_vals) else ""
                    r_cells.append(
                        Paragraph(
                            ex._pdf_inline_markup(val, glyphs, citation_map=citation_map),
                            d_style,
                        )
                    )
                t_data.append(r_cells)
            tbl = Table(t_data, colWidths=[col_w] * col_count, repeatRows=1, splitByRow=1)
            t_style_cmds: list[Any] = [
                ("BACKGROUND", (0, 0), (-1, 0), hdr_bg),
                ("LINEABOVE", (0, 0), (-1, 0), 1.2, navy),
                ("LINEBELOW", (0, 0), (-1, 0), 0.8, navy),
                ("LINEBELOW", (0, -1), (-1, -1), 1.2, navy),
                ("TOPPADDING", (0, 0), (-1, -1), 5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ]
            for r_idx in range(1, len(t_data)):
                if r_idx % 2 == 0:
                    t_style_cmds.append(("BACKGROUND", (0, r_idx), (-1, r_idx), soft_bg))
                if r_idx < len(t_data) - 1:
                    t_style_cmds.append(
                        ("LINEBELOW", (0, r_idx), (-1, r_idx), 0.35, colors.HexColor("#E2E8F0"))
                    )
            tbl.setStyle(TableStyle(t_style_cmds))
            story.append(tbl)
            story.append(Spacer(1, 3 * mm))
        elif btype == "ul":
            for item in blk["items"]:
                story.append(
                    Paragraph(
                        f'<font color="#1D4ED8">•</font>  {ex._pdf_inline_markup(item, glyphs, citation_map=citation_map)}',
                        styles["list"],
                    )
                )
            story.append(Spacer(1, 2 * mm))
        elif btype == "ol":
            for idx, item in enumerate(blk["items"], start=1):
                story.append(
                    Paragraph(
                        f"{idx}.  {ex._pdf_inline_markup(item, glyphs, citation_map=citation_map)}",
                        styles["list"],
                    )
                )
            story.append(Spacer(1, 2 * mm))
        elif btype == "code":
            code_html = html.escape(ex._sanitize_pdf_text(blk["code"], glyphs)).replace(
                "\n", "<br/>"
            )
            code_tbl = Table([[Paragraph(code_html, styles["code"])]], colWidths=[usable_w])
            code_tbl.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, -1), soft_bg),
                        ("LINEBEFORE", (0, 0), (0, -1), 2.0, colors.HexColor("#94A3B8")),
                        ("BOX", (0, 0), (-1, -1), 0.4, colors.HexColor("#E2E8F0")),
                        ("TOPPADDING", (0, 0), (-1, -1), 6),
                        ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
                        ("LEFTPADDING", (0, 0), (-1, -1), 8),
                        ("RIGHTPADDING", (0, 0), (-1, -1), 8),
                    ]
                )
            )
            story.append(code_tbl)
            story.append(Spacer(1, 2.5 * mm))
        elif btype == "image":
            chart = blk.get("chart")
            if isinstance(chart, ExportChart):
                fig_num += 1
                if _append_chart(chart, fig_num):
                    embedded_count += 1
                embedded_rels.add(chart.rel_path)
            else:
                story.append(
                    Paragraph(
                        html.escape(ex._sanitize_pdf_text(ex._fallback_image_notice(blk), glyphs)),
                        styles["footnote"],
                    )
                )
        elif btype == "hr":
            story.append(
                HRFlowable(
                    width="100%", thickness=0.5, color=line_color, spaceBefore=4, spaceAfter=6
                )
            )
        elif btype == "paragraph":
            story.append(
                Paragraph(
                    ex._pdf_inline_markup(blk["text"], glyphs, citation_map=citation_map),
                    styles["body"],
                )
            )

    # Remaining workspace charts
    remaining_charts = [c for c in ctx.charts if c.rel_path not in embedded_rels]
    if remaining_charts:
        story.append(Paragraph("附图：工作区生成图表", styles["h2"]))
        for chart in remaining_charts:
            fig_num += 1
            if _append_chart(chart, fig_num):
                embedded_count += 1

    # Deduplicated, humanized numbered Bibliography (skipped if markdown already ends with one)
    if (
        bib_sources
        and is_report
        and not ex._markdown_has_equivalent_bibliography(ctx.markdown, bib_sources)
    ):
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("参考文献与数据来源", styles["h2"]))
        for idx, src in enumerate(bib_sources, start=1):
            entry = ex._structured_source_entry(idx, src)
            num_s = html.escape(ex._sanitize_pdf_text(entry["num"], glyphs))
            title_s = html.escape(ex._sanitize_pdf_text(entry["title"], glyphs))
            meta_s = html.escape(ex._sanitize_pdf_text(entry["meta"], glyphs))
            url_s = html.escape(ex._sanitize_pdf_text(entry["url"], glyphs))
            line_parts = [f'<b><font color="#0F2942">[{num_s}]</font></b> {title_s}']
            if meta_s:
                line_parts.append(f' <font color="#64748B">— {meta_s}</font>')
            if url_s:
                line_parts.append(f' <font color="#1D4ED8">· {url_s}</font>')
            story.append(Paragraph("".join(line_parts), styles["bib"]))

    output = io.BytesIO()
    doc = SimpleDocTemplate(
        output,
        pagesize=A4,
        title=ctx.title,
        author="FinGPT Research Workbench",
        leftMargin=20 * mm,
        rightMargin=20 * mm,
        topMargin=22 * mm,
        bottomMargin=22 * mm,
    )
    doc.build(story, canvasmaker=_FinGPTCanvas)
    return output.getvalue(), embedded_count
