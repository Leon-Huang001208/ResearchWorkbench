"""Professional server-side FinGPT M3 exporters (report-grade DOCX, A4 PDF, MD, ZIP bundle).

Backward-compatible facade over cohesive submodules under `export_parts/`.
"""

from __future__ import annotations

import threading

from PIL import Image as PILImage  # noqa: F401

from core.observability import get_logger

from .chart_renderer import (  # noqa: F401
    CHART_DEFAULT_DPI,
    render_chart_spec,
)
from .chart_spec import (  # noqa: F401
    CHART_DEFAULT_HEIGHT,
    CHART_DEFAULT_WIDTH,
    CHART_SPEC_MAX_BYTES,
    CHART_SPEC_SUFFIX,
    ChartSpecError,
    is_chart_spec_path,
    parse_chart_spec,
)
from .events import (  # noqa: F401
    HarnessRuntimeError,
    deduplicate_sources,
    normalize_harness_display_name,
    normalize_web_url,
)
from .export_parts.charts import (  # noqa: F401
    _chart_spec_stem,
    _collect_charts,
    _collect_datahub_csvs,
    _extract_tabular_from_source,
    _fallback_image_notice,
    _load_chart_file,
    _load_chart_spec_file,
    _normalize_chart_ref,
    _serialize_rows_to_csv,
)
from .export_parts.context import build_export_context
from .export_parts.docx_renderer import (  # noqa: F401
    _docx_add_callout,
    _docx_add_chart,
    _docx_add_field,
    _docx_add_inline_runs,
    _docx_add_three_line_table,
    _docx_set_cell_borders,
    _docx_set_cell_margins,
    _docx_set_cell_shading,
    _docx_set_font,
    render_report_docx,
)
from .export_parts.markdown_parser import (  # noqa: F401
    _CITATION_ATOM_PAT,
    _CITATION_BRACKET_RE,
    _CITATION_CLUSTER_PAT,
    _CITATION_CLUSTER_RE,
    _CITATION_FG_SOURCE_RE,
    _CONCLUSION_KEYWORDS,
    _HEADING_RE,
    _HR_RE,
    _INLINE_TOKEN_RE,
    _MD_CHART_LINK_INLINE_RE,
    _MD_CHART_LINK_LINE_RE,
    _MD_EMBED_ANY_RE,
    _MD_IMAGE_INLINE_RE,
    _MD_IMAGE_LINE_RE,
    _NUMERIC_CELL_RE,
    _OL_RE,
    _RISK_KEYWORDS,
    _TABLE_SEP_RE,
    _UL_RE,
    _classify_callout,
    _format_citation_cluster,
    _infer_numeric_alignments,
    _parse_markdown_blocks,
    _parse_table_alignments,
    _split_table_row,
    _tokenize_inline,
    render_report_markdown,
)
from .export_parts.models import (  # noqa: F401
    _EXTERNAL_SCHEMES,
    _MODE_LABELS,
    _SOURCE_KIND_LABELS,
    ALL_CHART_EXTENSIONS,
    DOCX_MEDIA_TYPE,
    MAX_CHART_FILE_BYTES,
    MAX_CHART_IMAGE_PIXELS,
    MAX_CSV_FILE_BYTES,
    MAX_CSV_FILES,
    MAX_EXPORT_CHARTS,
    MAX_ZIP_ENTRIES,
    MAX_ZIP_UNCOMPRESSED_BYTES,
    MD_MEDIA_TYPE,
    PDF_MEDIA_TYPE,
    RASTER_CHART_EXTENSIONS,
    ZIP_MEDIA_TYPE,
    ExportArtifact,
    ExportChart,
    ExportContext,
    ExportCsvFile,
    ExportFormat,
    ExportScope,
    ZipFormat,
    _ascii_filename,
    _build_cover_meta_rows,
    _extract_first_h1,
    _format_duration,
    _format_tokens,
    _safe_slug,
    format_cover_question,
)
from .export_parts.pdf_renderer import (  # noqa: F401
    _ensure_pdf_cjk_font,
    _pdf_inline_markup,
    _sanitize_pdf_text,
    render_report_pdf,
)
from .export_parts.sources import (  # noqa: F401
    _BIB_HEADING_KEYWORDS,
    _MACHINE_DUMP_RE,
    _SOURCE_PARAM_LABELS,
    _SOURCE_PROVIDER_LABELS,
    _SOURCE_TOOL_LABELS,
    _format_source_date_short,
    _format_source_entry,
    _humanize_source_param,
    _markdown_has_equivalent_bibliography,
    _prepare_bibliography_sources,
    _resolve_export_sources,
    _strip_machine_dump,
    _structured_source_entry,
    humanize_source_provider,
    humanize_source_title,
)
from .export_parts.zip_packager import (  # noqa: F401
    _validate_zip_member,
    render_report_zip,
)
from .orchestrator import FinGPTHarnessOrchestrator
from .workspace import SessionWorkspace  # noqa: F401

log = get_logger(__name__)

_PDF_FONT_LOCK = threading.RLock()
_PDF_FONT_NAME: str | None = None
_PDF_FONT_GLYPHS: set[int] | None = None


def export_session_deliverable(
    orchestrator: FinGPTHarnessOrchestrator,
    sid: str,
    *,
    fmt: ExportFormat,
    scope: ExportScope = "report",
    turn_id: str | None = None,
    title: str | None = None,
    markdown: str | None = None,
    include_charts: bool = True,
    include_datahub_csv: bool = True,
    zip_formats: list[ZipFormat] | None = None,
) -> ExportArtifact:
    """Build export context and render the requested deliverable format."""
    ctx = build_export_context(
        orchestrator,
        sid,
        scope=scope,
        turn_id=turn_id,
        title=title,
        markdown=markdown,
        include_charts=include_charts,
        include_datahub_csv=include_datahub_csv,
    )
    slug = _safe_slug(ctx.title, fallback="fingpt-notes" if scope == "notes" else "fingpt-report")

    if fmt == "md":
        data = render_report_markdown(ctx)
        media_type = MD_MEDIA_TYPE
        chart_count = 0
    elif fmt == "docx":
        data, chart_count = render_report_docx(ctx)
        media_type = DOCX_MEDIA_TYPE
    elif fmt == "pdf":
        data, chart_count = render_report_pdf(ctx)
        media_type = PDF_MEDIA_TYPE
    elif fmt == "zip":
        data, chart_count = render_report_zip(ctx, zip_formats=zip_formats)
        media_type = ZIP_MEDIA_TYPE
    else:
        raise HarnessRuntimeError(f"不支持的导出格式：{fmt}", "unsupported_export_format", 422)

    filename = f"{slug}.{fmt}"
    ascii_name = _ascii_filename(slug, fmt)
    log.info(
        "fingpt_export_completed",
        session_id=sid,
        format=fmt,
        scope=scope,
        size_bytes=len(data),
        chart_count=chart_count,
        source_count=len(ctx.sources),
    )
    return ExportArtifact(
        data=data,
        media_type=media_type,
        filename=filename,
        ascii_filename=ascii_name,
        fmt=fmt,
        chart_count=chart_count,
        source_count=len(ctx.sources),
    )
