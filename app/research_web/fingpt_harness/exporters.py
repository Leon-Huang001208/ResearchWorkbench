"""Professional server-side FinGPT M3 exporters (report-grade DOCX, A4 PDF, MD, ZIP bundle)."""

from __future__ import annotations

import csv
import html
import io
import json
import re
import stat
import threading
import zipfile
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path, PurePosixPath
from typing import Any, Literal
from urllib.parse import unquote, urlparse

from PIL import Image as PILImage

from core.observability import get_logger

from .chart_spec import (
    CHART_DEFAULT_HEIGHT,
    CHART_DEFAULT_WIDTH,
    CHART_SPEC_MAX_BYTES,
    CHART_SPEC_SUFFIX,
    ChartSpecError,
    is_chart_spec_path,
    parse_chart_spec,
    render_chart_png,
)
from .events import (
    HarnessRuntimeError,
    deduplicate_sources,
    normalize_harness_display_name,
)
from .orchestrator import FinGPTHarnessOrchestrator
from .workspace import SessionWorkspace

log = get_logger(__name__)

ExportFormat = Literal["docx", "pdf", "zip", "md"]
ExportScope = Literal["report", "notes"]
ZipFormat = Literal["md", "docx", "pdf"]

DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
PDF_MEDIA_TYPE = "application/pdf"
ZIP_MEDIA_TYPE = "application/zip"
MD_MEDIA_TYPE = "text/markdown; charset=utf-8"

RASTER_CHART_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp"})
ALL_CHART_EXTENSIONS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".svg"})
MAX_EXPORT_CHARTS = 20
MAX_CHART_FILE_BYTES = 15 * 1024 * 1024  # 15 MiB per chart
MAX_CHART_IMAGE_PIXELS = 25_000_000  # decompression bomb guard
MAX_CSV_FILES = 30
MAX_CSV_FILE_BYTES = 10 * 1024 * 1024  # 10 MiB per CSV
MAX_ZIP_ENTRIES = 100
MAX_ZIP_UNCOMPRESSED_BYTES = 100 * 1024 * 1024  # 100 MiB total

_EXTERNAL_SCHEMES = frozenset({"http", "https", "data", "ftp", "ftps", "mailto", "javascript"})
_NUMERIC_CELL_RE = re.compile(
    r"^[+\-−]?\s*[$¥€£]?\s*\d[\d,]*(?:\.\d+)?\s*(?:%|‰|bp|bps|倍|x|X|亿|万|元|美元|港币|亿元|万元)?$"
)
_CONCLUSION_KEYWORDS = (
    "核心结论",
    "研究结论",
    "投资建议",
    "投资结论",
    "核心观点",
    "摘要",
    "summary",
    "conclusion",
)
_RISK_KEYWORDS = (
    "风险提示",
    "主要风险",
    "风险因素",
    "免责声明",
    "注意事项",
    "risk",
    "warning",
    "caveat",
)
_INLINE_TOKEN_RE = re.compile(
    r"(\*\*[^*\n]+?\*\*|`[^`\n]+?`|\[(?:S\d+|\d+)\]|\[[^\]\n]+\]\([^)\n]+\)|\*[^*\n]+?\*)"
)
_MD_IMAGE_LINE_RE = re.compile(r"^\s*!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)\s*$")
_MD_CHART_LINK_LINE_RE = re.compile(
    r"^\s*\[([^\]]+)\]\(([^)\s]+\.chart\.json)(?:\s+\"[^\"]*\")?\)\s*$",
    re.IGNORECASE,
)
_MD_IMAGE_INLINE_RE = re.compile(r"!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_MD_CHART_LINK_INLINE_RE = re.compile(
    r"(?<!!)\[([^\]]+)\]\(([^)\s]+\.chart\.json)(?:\s+\"[^\"]*\")?\)",
    re.IGNORECASE,
)
_HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*#*\s*$")
_UL_RE = re.compile(r"^\s*[-*+]\s+(.+)$")
_OL_RE = re.compile(r"^\s*(\d+)\.\s+(.+)$")
_HR_RE = re.compile(r"^\s*(?:---+|\*\*\*+|___+)\s*$")
_TABLE_SEP_RE = re.compile(r"^\s*\|?(?:\s*:?-{3,}:?\s*\|)+\s*:?-{3,}:?\s*\|?\s*$")

_PDF_FONT_LOCK = threading.RLock()
_PDF_FONT_NAME: str | None = None
_PDF_FONT_GLYPHS: set[int] | None = None

_MODE_LABELS = {
    "quick": "快速问答",
    "deep": "深度研究",
    "agent": "Agent 模式",
}
_SOURCE_KIND_LABELS = {
    "datahub": "DataHub 权威数据",
    "web": "外部网页",
    "document": "附件 / 库文档",
}


@dataclass(slots=True)
class ExportChart:
    rel_path: str
    filename: str
    caption: str
    ext: str
    width: int
    height: int
    raw_bytes: bytes
    raster_bytes: bytes | None
    media_type: str


@dataclass(slots=True)
class ExportCsvFile:
    zip_name: str
    source_id: str | None
    dataset_id: str | None
    raw_bytes: bytes


@dataclass(slots=True)
class ExportContext:
    session_id: str
    scope: ExportScope
    turn_id: str | None
    title: str
    research_question: str
    markdown: str
    generated_at: str
    harness_id: str
    harness_name: str
    model: str
    reasoning_effort: str | None
    mode: str
    as_of: str | None
    duration_ms: int | None
    token_usage: dict[str, int | None] | None
    sources: list[dict[str, Any]] = field(default_factory=list)
    charts: list[ExportChart] = field(default_factory=list)
    charts_by_rel: dict[str, ExportChart] = field(default_factory=dict)
    csv_files: list[ExportCsvFile] = field(default_factory=list)
    quality_summary: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class ExportArtifact:
    data: bytes
    media_type: str
    filename: str
    ascii_filename: str
    fmt: ExportFormat
    chart_count: int
    source_count: int


def _safe_slug(text: str, fallback: str = "fingpt-report", max_len: int = 48) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|\x00-\x1f]+', "_", str(text or "").strip())
    cleaned = re.sub(r"\s+", "_", cleaned).strip("._ ")
    if not cleaned:
        return fallback
    return cleaned[:max_len]


def _ascii_filename(base: str, ext: str) -> str:
    ascii_only = re.sub(r"[^A-Za-z0-9._-]+", "-", base).strip("-._")
    if not ascii_only:
        ascii_only = "fingpt-export"
    return f"{ascii_only[:48]}.{ext}"


def _format_duration(duration_ms: int | None) -> str:
    if duration_ms is None or duration_ms <= 0:
        return "--"
    if duration_ms < 1000:
        return f"{duration_ms} ms"
    secs = duration_ms / 1000.0
    if secs < 60:
        return f"{secs:.1f} s"
    mins = int(secs // 60)
    rem = secs - mins * 60
    return f"{mins}m {rem:.1f}s"


def _format_tokens(token_usage: dict[str, int | None] | None) -> str:
    if not isinstance(token_usage, dict):
        return "--"
    total = token_usage.get("total_tokens")
    inp = token_usage.get("input_tokens")
    out = token_usage.get("output_tokens")
    if total is None and inp is None and out is None:
        return "--"
    parts: list[str] = []
    if total is not None:
        parts.append(f"总计 {total:,}")
    if inp is not None:
        parts.append(f"输入 {inp:,}")
    if out is not None:
        parts.append(f"输出 {out:,}")
    return " / ".join(parts) if parts else "--"


def format_cover_question(raw_text: str, max_chars: int = 200) -> str:
    """Strip Markdown syntax and truncate only at natural sentence/clause/word boundaries for cover pages."""
    text = str(raw_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return ""
    # Remove fenced code markers while preserving any inner label
    text = re.sub(r"```[^\n]*\n?", " ", text)
    # Replace Markdown images & links with clean display labels
    text = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    # Strip inline code, bold, italic, strikethrough delimiters
    text = re.sub(r"`([^`\n]+)`", r"\1", text)
    text = re.sub(r"\*\*([^*\n]+)\*\*", r"\1", text)
    text = re.sub(r"__([^_\n]+)__", r"\1", text)
    text = re.sub(r"(?<!\w)\*([^*\n]+)\*(?!\w)", r"\1", text)
    text = re.sub(r"~~([^~\n]+)~~", r"\1", text)
    text = text.replace("**", "").replace("`", "")

    cleaned_lines: list[str] = []
    for raw_line in text.split("\n"):
        line = raw_line.strip()
        if not line:
            continue
        # Strip heading & blockquote prefixes
        line = re.sub(r"^#{1,6}\s+", "", line)
        line = re.sub(r"^>+\s*", "", line)
        # Strip bullet prefixes; keep clean clause text
        line = re.sub(r"^[-*+•]\s+", "", line)
        line = re.sub(r"^\d+[.)、]\s+", "", line)
        line = re.sub(r"\s+", " ", line).strip()
        if line:
            cleaned_lines.append(line)

    if not cleaned_lines:
        return ""

    # Join lines cleanly without duplicate punctuation
    parts: list[str] = []
    for line in cleaned_lines:
        if parts:
            prev = parts[-1]
            if prev[-1] not in "。！？；：.,!?;:":
                parts.append("；" if re.search(r"[\u4e00-\u9fff]", prev) else "; ")
        parts.append(line)
    cleaned = re.sub(r"\s+", " ", "".join(parts)).strip()

    if len(cleaned) <= max_chars:
        return cleaned

    window = cleaned[:max_chars]
    min_cut = max(24, int(max_chars * 0.45))

    def _strip_unclosed_brackets(candidate: str) -> str:
        for open_ch, close_ch in (("（", "）"), ("(", ")"), ("【", "】"), ("[", "]")):
            while candidate.count(open_ch) > candidate.count(close_ch):
                idx = candidate.rfind(open_ch)
                if idx <= 0:
                    break
                candidate = candidate[:idx]
        return candidate

    cut_pos = -1
    # 1. Prefer strong sentence/clause boundary
    for sep in ("。", "！", "？", "；", ". ", "! ", "? ", "; "):
        idx = window.rfind(sep)
        if idx >= min_cut:
            cut_pos = max(cut_pos, idx + 1)
    # 2. Fallback to comma / Chinese enumeration / whitespace whole-word boundary
    if cut_pos < min_cut:
        for sep in ("，", ", ", "、", "："):
            idx = window.rfind(sep)
            if idx >= min_cut:
                cut_pos = max(cut_pos, idx)
    if cut_pos < min_cut:
        # Avoid splitting an ASCII word/ticker/number token
        ws_idx = window.rfind(" ")
        if ws_idx >= min_cut:
            cut_pos = ws_idx
        else:
            pos = len(window)
            while (
                pos > min_cut
                and pos < len(cleaned)
                and re.match(r"[A-Za-z0-9._%+-]", cleaned[pos - 1])
                and re.match(r"[A-Za-z0-9._%+-]", cleaned[pos])
            ):
                pos -= 1
            cut_pos = pos

    prefix = _strip_unclosed_brackets(window[:cut_pos].rstrip())
    prefix = prefix.rstrip(" ，,；;：:、-—([（【")
    if not prefix:
        prefix = window.rstrip()
    return f"{prefix}…"


def _extract_first_h1(markdown: str) -> str | None:
    for line in markdown.splitlines()[:25]:
        match = re.match(r"^#\s+(.+?)\s*#*\s*$", line.strip())
        if match:
            title = match.group(1).strip()
            if title:
                return title[:120]
    return None


def _normalize_chart_ref(raw_src: str, session_id: str) -> str | None:
    """Normalize a Markdown image target into a workspace-relative path, or None for external URLs."""
    src = raw_src.strip().strip("<>")
    if not src:
        return None
    parsed = urlparse(src)
    scheme = parsed.scheme.lower()
    if scheme in _EXTERNAL_SCHEMES:
        # Never fetch external URLs (prevents SSRF).
        log.debug("fingpt_export_external_image_skipped", session_id=session_id, scheme=scheme)
        return None
    if scheme == "file":
        # Explicit local file URI is a security violation -> let resolve_safe_path reject 403.
        return parsed.path or "/forbidden"

    path_part = unquote(parsed.path or src).strip()
    api_prefix = f"/api/research/fingpt-harness/sessions/{session_id}/files/"
    path_part = path_part.removeprefix(api_prefix)
    path_part = path_part.removeprefix("./")
    path_part = path_part.removeprefix("workspace/")
    return path_part


def _load_chart_file(
    ws: SessionWorkspace,
    rel_path: str,
    *,
    caption: str | None = None,
    strict_security: bool = True,
) -> ExportChart | None:
    """Resolve and validate a chart inside the session workspace (reject traversal/symlinks)."""
    try:
        # Validate traversal/absolute/symlink first (always raises 403 workspace_path_denied).
        target = ws.resolve_safe_path(rel_path, must_exist=False)
    except HarnessRuntimeError as exc:
        if strict_security and exc.code == "workspace_path_denied":
            raise
        log.warning(
            "fingpt_export_chart_rejected",
            session_id=ws.session_id,
            code=exc.code,
        )
        return None

    if not target.exists() or not target.is_file():
        return None
    info = target.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise HarnessRuntimeError("仅允许嵌入普通图片文件", "workspace_path_denied", 403)

    ext = target.suffix.lower()
    if ext not in ALL_CHART_EXTENSIONS:
        return None
    if info.st_size <= 0 or info.st_size > MAX_CHART_FILE_BYTES:
        log.warning(
            "fingpt_export_chart_size_skipped",
            session_id=ws.session_id,
            size_bytes=info.st_size,
        )
        return None

    raw_bytes = target.read_bytes()
    canonical_rel = target.relative_to(ws.root.resolve(strict=True)).as_posix()
    clean_caption = (caption or "").strip() or target.stem.replace("_", " ").replace("-", " ")

    if ext == ".svg":
        return ExportChart(
            rel_path=canonical_rel,
            filename=target.name,
            caption=clean_caption,
            ext=ext,
            width=0,
            height=0,
            raw_bytes=raw_bytes,
            raster_bytes=None,
            media_type="image/svg+xml",
        )

    # Validate raster image with Pillow & guard decompression bombs.
    try:
        with PILImage.open(io.BytesIO(raw_bytes)) as img:
            width, height = img.size
            if width <= 0 or height <= 0 or width * height > MAX_CHART_IMAGE_PIXELS:
                log.warning(
                    "fingpt_export_chart_dimensions_rejected",
                    session_id=ws.session_id,
                    width=width,
                    height=height,
                )
                return None
            img.load()
            if ext in {".png", ".jpg", ".jpeg"} and img.mode in {"RGB", "RGBA", "L", "P"}:
                if ext == ".png" or img.mode == "RGBA":
                    buf = io.BytesIO()
                    img.convert("RGB" if ext in {".jpg", ".jpeg"} else "RGBA").save(
                        buf, format="PNG"
                    )
                    raster_bytes = buf.getvalue()
                    media_type = "image/png"
                else:
                    raster_bytes = raw_bytes
                    media_type = "image/jpeg"
            else:
                buf = io.BytesIO()
                img.convert("RGB").save(buf, format="PNG")
                raster_bytes = buf.getvalue()
                media_type = "image/png"
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "fingpt_export_chart_decode_failed",
            session_id=ws.session_id,
            error_type=type(exc).__name__,
        )
        return None

    return ExportChart(
        rel_path=canonical_rel,
        filename=target.name,
        caption=clean_caption,
        ext=ext,
        width=width,
        height=height,
        raw_bytes=raw_bytes,
        raster_bytes=raster_bytes,
        media_type=media_type,
    )


def _chart_spec_stem(filename: str) -> str:
    low = filename.lower()
    if low.endswith(CHART_SPEC_SUFFIX):
        stem = filename[: -len(CHART_SPEC_SUFFIX)]
        if stem:
            return stem
    return PurePosixPath(filename).stem or "chart"


def _load_chart_spec_file(
    ws: SessionWorkspace,
    rel_path: str,
    *,
    caption: str | None = None,
    strict_security: bool = True,
) -> ExportChart | None:
    """Resolve an interactive `.chart.json` spec inside workspace and render a fallback PNG in memory."""
    try:
        target = ws.resolve_safe_path(rel_path, must_exist=False)
    except HarnessRuntimeError as exc:
        if strict_security and exc.code == "workspace_path_denied":
            raise
        log.warning(
            "fingpt_export_chart_spec_rejected",
            session_id=ws.session_id,
            code=exc.code,
        )
        return None

    if not target.exists() or not target.is_file():
        return None
    info = target.lstat()
    if not stat.S_ISREG(info.st_mode):
        raise HarnessRuntimeError("仅允许嵌入普通图表规格文件", "workspace_path_denied", 403)
    if info.st_size <= 0 or info.st_size > CHART_SPEC_MAX_BYTES:
        log.warning(
            "fingpt_export_chart_spec_size_skipped",
            session_id=ws.session_id,
            size_bytes=info.st_size,
        )
        return None

    canonical_rel = target.relative_to(ws.root.resolve(strict=True)).as_posix()
    stem = _chart_spec_stem(target.name)
    parent_rel = PurePosixPath(canonical_rel).parent.as_posix()
    sibling_png_rel = f"{parent_rel}/{stem}.png" if parent_rel not in {"", "."} else f"{stem}.png"

    # Prefer existing static PNG sibling if already generated by harness.
    existing_png = _load_chart_file(
        ws,
        sibling_png_rel,
        caption=caption,
        strict_security=False,
    )
    if existing_png is not None:
        return existing_png

    try:
        raw_json = target.read_bytes()
        spec = parse_chart_spec(raw_json)
        png_bytes = render_chart_png(
            spec,
            width=CHART_DEFAULT_WIDTH,
            height=CHART_DEFAULT_HEIGHT,
            view_id=spec.get("default_view"),
        )
    except (ChartSpecError, OSError, ValueError) as exc:
        log.warning(
            "fingpt_export_chart_spec_render_failed",
            session_id=ws.session_id,
            error_type=type(exc).__name__,
        )
        return None

    clean_caption = (
        (caption or "").strip()
        or str(spec.get("title") or "").strip()
        or stem.replace("_", " ").replace("-", " ")
    )
    return ExportChart(
        rel_path=canonical_rel,
        filename=f"{stem}.png",
        caption=clean_caption,
        ext=".png",
        width=CHART_DEFAULT_WIDTH,
        height=CHART_DEFAULT_HEIGHT,
        raw_bytes=png_bytes,
        raster_bytes=png_bytes,
        media_type="image/png",
    )


def _collect_charts(
    ws: SessionWorkspace,
    markdown: str,
    *,
    include_charts: bool,
) -> tuple[list[ExportChart], dict[str, ExportChart]]:
    if not include_charts:
        return [], {}
    charts: list[ExportChart] = []
    by_rel: dict[str, ExportChart] = {}

    def _register_chart(chart: ExportChart, *aliases: str) -> None:
        if chart.rel_path not in by_rel and len(charts) < MAX_EXPORT_CHARTS:
            charts.append(chart)
            by_rel[chart.rel_path] = chart
        existing = by_rel.get(chart.rel_path) or chart
        for alias in aliases:
            if alias:
                by_rel[alias] = existing

    # 1. Inspect explicit Markdown image & `.chart.json` link references first (enforce 403 traversal guard).
    inline_refs: list[tuple[str, str]] = [
        (m.group(1), m.group(2)) for m in _MD_IMAGE_INLINE_RE.finditer(markdown)
    ]
    inline_refs.extend(
        (m.group(1), m.group(2)) for m in _MD_CHART_LINK_INLINE_RE.finditer(markdown)
    )
    for alt_text, raw_src in inline_refs:
        normalized = _normalize_chart_ref(raw_src, ws.session_id)
        if normalized is None:
            continue
        if is_chart_spec_path(normalized):
            chart = _load_chart_spec_file(ws, normalized, caption=alt_text, strict_security=True)
        else:
            chart = _load_chart_file(ws, normalized, caption=alt_text, strict_security=True)
        if chart is None:
            continue
        _register_chart(chart, normalized)

    # 2. Scan workspace artifacts for any generated static charts not explicitly referenced inline.
    artifact_items = ws.list_artifact_files()
    for item in artifact_items:
        if len(charts) >= MAX_EXPORT_CHARTS:
            break
        rel = str(item.get("path") or "")
        ext = PurePosixPath(rel).suffix.lower()
        if ext not in ALL_CHART_EXTENSIONS or rel in by_rel:
            continue
        chart = _load_chart_file(ws, rel, strict_security=False)
        if chart is not None:
            _register_chart(chart, rel)

    # 3. Scan workspace artifacts for `*.chart.json` interactive specs lacking a matching static PNG.
    for item in artifact_items:
        if len(charts) >= MAX_EXPORT_CHARTS:
            break
        rel = str(item.get("path") or "")
        if not is_chart_spec_path(rel) or rel in by_rel:
            continue
        chart = _load_chart_spec_file(ws, rel, strict_security=False)
        if chart is not None:
            _register_chart(chart, rel)

    return charts, by_rel


def _serialize_rows_to_csv(columns: list[str], rows: list[list[Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    if columns:
        writer.writerow(columns)
    for row in rows:
        writer.writerow(["" if cell is None else cell for cell in row])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def _extract_tabular_from_source(source: dict[str, Any]) -> bytes | None:
    raw_rows = source.get("rows") or source.get("preview_rows") or source.get("data")
    raw_cols = source.get("columns")
    if isinstance(raw_rows, list) and raw_rows:
        if isinstance(raw_rows[0], dict):
            cols = (
                [str(c) for c in raw_cols]
                if isinstance(raw_cols, list) and raw_cols
                else list(dict.fromkeys(k for r in raw_rows if isinstance(r, dict) for k in r))
            )
            matrix = [[r.get(c, "") for c in cols] for r in raw_rows if isinstance(r, dict)]
            return _serialize_rows_to_csv(cols, matrix)
        if isinstance(raw_rows[0], (list, tuple)):
            cols = [str(c) for c in raw_cols] if isinstance(raw_cols, list) else []
            matrix = [list(r) for r in raw_rows if isinstance(r, (list, tuple))]
            return _serialize_rows_to_csv(cols, matrix)
    return None


def _collect_datahub_csvs(
    ws: SessionWorkspace,
    sources: list[dict[str, Any]],
    *,
    include_datahub_csv: bool,
) -> list[ExportCsvFile]:
    if not include_datahub_csv:
        return []
    collected: list[ExportCsvFile] = []
    used_names: set[str] = set()

    def _unique_name(base: str) -> str:
        stem = _safe_slug(PurePosixPath(base).stem, fallback="dataset", max_len=60)
        candidate = f"{stem}.csv"
        idx = 2
        while candidate in used_names:
            candidate = f"{stem}_{idx}.csv"
            idx += 1
        used_names.add(candidate)
        return candidate

    # 1. Workspace artifact CSV files (created by harness / DataHub extraction scripts).
    for item in ws.list_artifact_files():
        if len(collected) >= MAX_CSV_FILES:
            break
        rel = str(item.get("path") or "")
        if PurePosixPath(rel).suffix.lower() != ".csv":
            continue
        try:
            target = ws.resolve_safe_path(rel, must_exist=True)
            size = target.lstat().st_size
            if size <= 0 or size > MAX_CSV_FILE_BYTES:
                continue
            raw = target.read_bytes()
        except HarnessRuntimeError:
            continue
        collected.append(
            ExportCsvFile(
                zip_name=_unique_name(target.name),
                source_id=None,
                dataset_id=target.stem,
                raw_bytes=raw,
            )
        )

    # 2. Inline tabular rows carried on DataHub sources in the session ledger.
    for src in sources:
        if len(collected) >= MAX_CSV_FILES:
            break
        if src.get("source_kind") != "datahub":
            continue
        csv_bytes = _extract_tabular_from_source(src)
        if csv_bytes is None or len(csv_bytes) > MAX_CSV_FILE_BYTES:
            continue
        sid_label = str(src.get("id") or "S")
        ds_id = str(src.get("dataset_id") or src.get("title") or "datahub")
        collected.append(
            ExportCsvFile(
                zip_name=_unique_name(f"{sid_label}_{ds_id}"),
                source_id=sid_label,
                dataset_id=ds_id,
                raw_bytes=csv_bytes,
            )
        )

    return collected


def build_export_context(
    orchestrator: FinGPTHarnessOrchestrator,
    sid: str,
    *,
    scope: ExportScope = "report",
    turn_id: str | None = None,
    title: str | None = None,
    markdown: str | None = None,
    include_charts: bool = True,
    include_datahub_csv: bool = True,
) -> ExportContext:
    """Assemble authoritative export context for a FinGPT external harness session."""
    detail = orchestrator.detail(sid)
    ws = orchestrator._workspace(sid)
    session_title = str(detail.get("title") or "FinGPT 研究报告").strip()
    sources = deduplicate_sources(
        [dict(s) for s in detail.get("sources", []) if isinstance(s, dict)]
    )
    messages = [m for m in detail.get("messages", []) if isinstance(m, dict)]
    turns = [t for t in detail.get("turns", []) if isinstance(t, dict)]
    turns_by_id = {str(t.get("turn_id")): t for t in turns if t.get("turn_id")}

    selected_turn_id: str | None = turn_id
    selected_turn_meta: dict[str, Any] | None = None
    research_question = ""
    resolved_markdown = (markdown or "").strip()

    if scope == "notes":
        if not resolved_markdown:
            user_notes = detail.get("user_notes") or {}
            resolved_markdown = str(user_notes.get("content") or "").strip()
        if not resolved_markdown:
            raise HarnessRuntimeError(
                "当前研究笔记为空，暂无可导出内容", "export_empty_content", 422
            )
        resolved_title = (title or "").strip() or f"{session_title} — 个人研究笔记"
        selected_turn_meta = turns[-1] if turns else None
    else:
        target_msg: dict[str, Any] | None = None
        if turn_id:
            for msg in reversed(messages):
                if msg.get("role") == "assistant" and msg.get("turn_id") == turn_id:
                    target_msg = msg
                    break
            if target_msg is None and not resolved_markdown:
                raise HarnessRuntimeError("未找到指定研究轮次", "turn_not_found", 404)
        else:
            for msg in reversed(messages):
                body_text = str(msg.get("text") or msg.get("content") or "").strip()
                if msg.get("role") == "assistant" and body_text:
                    target_msg = msg
                    break

        if target_msg is not None:
            selected_turn_id = str(target_msg.get("turn_id") or "") or selected_turn_id
            if not resolved_markdown:
                resolved_markdown = str(
                    target_msg.get("text") or target_msg.get("content") or ""
                ).strip()
            selected_turn_meta = (
                target_msg.get("turn_meta")
                if isinstance(target_msg.get("turn_meta"), dict)
                else turns_by_id.get(selected_turn_id or "")
            )
            # Locate the corresponding user question for this turn.
            for msg in messages:
                if msg.get("role") == "user" and (
                    (selected_turn_id and msg.get("turn_id") == selected_turn_id)
                    or not research_question
                ):
                    research_question = str(msg.get("text") or msg.get("content") or "").strip()
                    if selected_turn_id and msg.get("turn_id") == selected_turn_id:
                        break
        elif selected_turn_id:
            selected_turn_meta = turns_by_id.get(selected_turn_id)

        if not resolved_markdown:
            raise HarnessRuntimeError(
                "当前会话暂无可导出的研究报告正文", "export_empty_content", 422
            )
        resolved_title = (
            (title or "").strip()
            or _extract_first_h1(resolved_markdown)
            or session_title
            or "FinGPT 研究报告"
        )

    charts, charts_by_rel = _collect_charts(
        ws,
        resolved_markdown,
        include_charts=include_charts and scope == "report",
    )
    csv_files = _collect_datahub_csvs(
        ws,
        sources,
        include_datahub_csv=include_datahub_csv and scope == "report",
    )

    meta = selected_turn_meta or {}
    harness_id = str(meta.get("harness_id") or detail.get("harness_id") or "")
    harness_name = normalize_harness_display_name(
        meta.get("harness_name") or detail.get("harness_name") or harness_id
    )
    model = str(meta.get("model") or detail.get("model") or "")
    reasoning_effort = meta.get("reasoning_effort") or detail.get("reasoning_effort")
    mode = str(meta.get("mode") or detail.get("mode") or "quick")
    duration_ms = meta.get("duration_ms") if isinstance(meta.get("duration_ms"), int) else None
    token_usage = meta.get("token_usage") if isinstance(meta.get("token_usage"), dict) else None

    return ExportContext(
        session_id=sid,
        scope=scope,
        turn_id=selected_turn_id,
        title=resolved_title[:200],
        research_question=research_question[:2000],
        markdown=resolved_markdown,
        generated_at=datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M"),
        harness_id=harness_id,
        harness_name=harness_name,
        model=model,
        reasoning_effort=str(reasoning_effort) if reasoning_effort else None,
        mode=mode,
        as_of=str(detail.get("as_of")) if detail.get("as_of") else None,
        duration_ms=duration_ms,
        token_usage=token_usage,
        sources=sources,
        charts=charts,
        charts_by_rel=charts_by_rel,
        csv_files=csv_files,
        quality_summary=dict(detail.get("quality_summary") or {}),
    )


# ---------------------------------------------------------------------------
# Lightweight Institutional Markdown Block & Inline Parser
# ---------------------------------------------------------------------------


def _split_table_row(line: str) -> list[str]:
    stripped = line.strip()
    stripped = stripped.removeprefix("|")
    stripped = stripped.removesuffix("|")
    return [cell.strip() for cell in stripped.split("|")]


def _parse_table_alignments(sep_line: str, col_count: int) -> list[str]:
    cells = _split_table_row(sep_line)
    aligns: list[str] = []
    for idx in range(col_count):
        token = cells[idx].strip() if idx < len(cells) else "---"
        left = token.startswith(":")
        right = token.endswith(":")
        if left and right:
            aligns.append("center")
        elif right:
            aligns.append("right")
        else:
            aligns.append("left")
    return aligns


def _infer_numeric_alignments(
    headers: list[str], rows: list[list[str]], explicit: list[str]
) -> list[str]:
    out = list(explicit)
    for col_idx in range(len(headers)):
        if col_idx < len(out) and out[col_idx] in {"right", "center"}:
            continue
        non_empty = [
            row[col_idx].strip()
            for row in rows
            if col_idx < len(row) and row[col_idx].strip() not in {"", "-", "--", "—", "N/A"}
        ]
        if (
            non_empty
            and sum(1 for v in non_empty if _NUMERIC_CELL_RE.match(v)) / len(non_empty) >= 0.65
        ):
            out[col_idx] = "right"
    return out


def _classify_callout(lines: list[str]) -> tuple[str, str]:
    joined = " ".join(lines).lower()
    first = lines[0].strip() if lines else ""
    first_clean = re.sub(r"[*_`#：:]+", "", first).strip().lower()
    for kw in _RISK_KEYWORDS:
        if kw in first_clean or joined.startswith(kw):
            return "risk", "风险提示"
    for kw in _CONCLUSION_KEYWORDS:
        if kw in first_clean or joined.startswith(kw):
            return "conclusion", "核心结论"
    return "note", "要点摘录"


def _parse_markdown_blocks(
    markdown: str,
    *,
    session_id: str,
    charts_by_rel: dict[str, ExportChart],
) -> list[dict[str, Any]]:
    blocks: list[dict[str, Any]] = []
    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    i = 0
    n = len(lines)

    while i < n:
        line = lines[i]
        stripped = line.strip()
        if not stripped:
            i += 1
            continue

        # Fenced code block
        if stripped.startswith("```"):
            lang = stripped[3:].strip()[:40]
            code_lines: list[str] = []
            i += 1
            while i < n and not lines[i].strip().startswith("```"):
                code_lines.append(lines[i])
                i += 1
            if i < n:
                i += 1
            blocks.append({"type": "code", "language": lang, "code": "\n".join(code_lines)})
            continue

        # Horizontal rule
        if _HR_RE.match(stripped):
            blocks.append({"type": "hr"})
            i += 1
            continue

        # Standalone image or `.chart.json` link line
        img_match = _MD_IMAGE_LINE_RE.match(line) or _MD_CHART_LINK_LINE_RE.match(line)
        if img_match:
            alt_text, raw_src = img_match.group(1).strip(), img_match.group(2).strip()
            norm = _normalize_chart_ref(raw_src, session_id)
            chart = charts_by_rel.get(norm) if norm else None
            blocks.append(
                {
                    "type": "image",
                    "alt": alt_text,
                    "raw_src": raw_src,
                    "chart": chart,
                }
            )
            i += 1
            continue

        # Heading
        h_match = _HEADING_RE.match(stripped)
        if h_match:
            level = len(h_match.group(1))
            text = h_match.group(2).strip()
            blocks.append({"type": "heading", "level": level, "text": text})
            i += 1
            continue

        # Blockquote / Callout
        if stripped.startswith(">"):
            q_lines: list[str] = []
            while i < n and lines[i].strip().startswith(">"):
                q_lines.append(re.sub(r"^\s*>\s?", "", lines[i]).strip())
                i += 1
            non_empty_q = [ln for ln in q_lines if ln]
            if non_empty_q:
                kind, label = _classify_callout(non_empty_q)
                blocks.append(
                    {"type": "callout", "kind": kind, "title": label, "lines": non_empty_q}
                )
            continue

        # GFM Table
        if "|" in stripped and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1].strip()):
            headers = _split_table_row(stripped)
            explicit_aligns = _parse_table_alignments(lines[i + 1], len(headers))
            i += 2
            rows: list[list[str]] = []
            while i < n:
                row_line = lines[i].strip()
                if not row_line or "|" not in row_line:
                    break
                cells = _split_table_row(row_line)
                if len(cells) < len(headers):
                    cells.extend([""] * (len(headers) - len(cells)))
                rows.append(cells[: len(headers)])
                i += 1
            aligns = _infer_numeric_alignments(headers, rows, explicit_aligns)
            blocks.append({"type": "table", "headers": headers, "rows": rows, "alignments": aligns})
            continue

        # Unordered list
        if _UL_RE.match(line):
            items: list[str] = []
            while i < n:
                m_ul = _UL_RE.match(lines[i])
                if not m_ul:
                    break
                items.append(m_ul.group(1).strip())
                i += 1
            blocks.append({"type": "ul", "items": items})
            continue

        # Ordered list
        if _OL_RE.match(line):
            items = []
            while i < n:
                m_ol = _OL_RE.match(lines[i])
                if not m_ol:
                    break
                items.append(m_ol.group(2).strip())
                i += 1
            blocks.append({"type": "ol", "items": items})
            continue

        # Paragraph (collect contiguous plain lines)
        para_lines: list[str] = []
        while i < n:
            cur = lines[i]
            cur_s = cur.strip()
            if (
                not cur_s
                or cur_s.startswith(("```", ">"))
                or _HR_RE.match(cur_s)
                or _HEADING_RE.match(cur_s)
                or _UL_RE.match(cur)
                or _OL_RE.match(cur)
                or _MD_IMAGE_LINE_RE.match(cur)
                or ("|" in cur_s and i + 1 < n and _TABLE_SEP_RE.match(lines[i + 1].strip()))
            ):
                break
            para_lines.append(cur_s)
            i += 1
        if para_lines:
            blocks.append({"type": "paragraph", "text": " ".join(para_lines)})

    return blocks


def _tokenize_inline(text: str) -> list[tuple[str, str]]:
    """Split inline Markdown text into (kind, value) tokens: text/bold/italic/code/citation/link."""
    tokens: list[tuple[str, str]] = []
    pos = 0
    for match in _INLINE_TOKEN_RE.finditer(text):
        if match.start() > pos:
            tokens.append(("text", text[pos : match.start()]))
        raw = match.group(0)
        if raw.startswith("**") and raw.endswith("**"):
            tokens.append(("bold", raw[2:-2]))
        elif raw.startswith("`") and raw.endswith("`"):
            tokens.append(("code", raw[1:-1]))
        elif raw.startswith("[") and raw.endswith("]") and "(" not in raw:
            tokens.append(("citation", raw))
        elif raw.startswith("[") and "](" in raw and raw.endswith(")"):
            label = raw[1 : raw.index("](")]
            tokens.append(("link", label))
        elif raw.startswith("*") and raw.endswith("*"):
            tokens.append(("italic", raw[1:-1]))
        else:
            tokens.append(("text", raw))
        pos = match.end()
    if pos < len(text):
        tokens.append(("text", text[pos:]))
    return tokens


# ---------------------------------------------------------------------------
# 1. Markdown Exporter (.md)
# ---------------------------------------------------------------------------


def _format_source_entry(idx: int, src: dict[str, Any]) -> str:
    sid_tag = str(src.get("id") or f"S{idx}")
    kind = str(src.get("source_kind") or "document")
    kind_label = _SOURCE_KIND_LABELS.get(kind, kind)
    title = str(src.get("title") or src.get("label") or src.get("dataset_id") or "来源")
    extras: list[str] = [kind_label]
    if src.get("provider"):
        extras.append(f"数据源: {src['provider']}")
    if src.get("dataset_id"):
        extras.append(f"Dataset: {src['dataset_id']}")
    if src.get("as_of"):
        extras.append(f"As-of: {src['as_of']}")
    if src.get("url"):
        extras.append(str(src["url"]))
    if src.get("accessed_at"):
        extras.append(f"访问时间: {src['accessed_at']}")
    return f"[{sid_tag}] {title}（{' · '.join(extras)}）"


def render_report_markdown(ctx: ExportContext) -> bytes:
    """Render standalone Markdown report or personal notes with metadata and bibliography."""
    lines: list[str] = []
    if not ctx.markdown.lstrip().startswith("# "):
        lines.append(f"# {ctx.title}")
        lines.append("")
    meta_parts = [f"生成时间：{ctx.generated_at}"]
    if ctx.harness_name:
        engine_label = f"{ctx.harness_name} / {ctx.model}" if ctx.model else ctx.harness_name
        if ctx.reasoning_effort:
            engine_label += f" ({ctx.reasoning_effort})"
        meta_parts.append(f"执行引擎：{engine_label}")
    if ctx.scope == "report":
        meta_parts.append(f"模式：{_MODE_LABELS.get(ctx.mode, ctx.mode)}")
    if ctx.as_of:
        meta_parts.append(f"研究时点：{ctx.as_of}")
    lines.append(f"> {' ｜ '.join(meta_parts)}")
    if ctx.research_question and ctx.scope == "report":
        lines.append(f"> 研究问题：{format_cover_question(ctx.research_question)}")
    lines.append("")
    lines.append(ctx.markdown.strip())
    if ctx.sources and ctx.scope == "report":
        lines.append("")
        lines.append("---")
        lines.append("")
        lines.append("## 参考文献与数据来源")
        lines.append("")
        for idx, src in enumerate(ctx.sources, start=1):
            lines.append(f"- {_format_source_entry(idx, src)}")
    lines.append("")
    return "\n".join(lines).encode("utf-8")


# ---------------------------------------------------------------------------
# 2. Report-Grade Word Exporter (.docx via python-docx)
# ---------------------------------------------------------------------------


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

    run = paragraph.add_run()
    _docx_set_font(run, size_pt=8.5, color_hex="64748B")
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
) -> None:
    for kind, value in _tokenize_inline(text):
        run = paragraph.add_run(value)
        if kind == "bold":
            _docx_set_font(run, size_pt=size_pt, bold=True, color_hex="0F172A")
        elif kind == "italic":
            _docx_set_font(run, size_pt=size_pt, italic=True, color_hex=base_color)
        elif kind == "code":
            _docx_set_font(run, size_pt=max(8.5, size_pt - 1.0), color_hex="0F2942", mono=True)
        elif kind == "citation":
            _docx_set_font(run, size_pt=max(7.5, size_pt - 2.0), bold=True, color_hex="1D4ED8")
            run.font.superscript = True
        elif kind == "link":
            _docx_set_font(run, size_pt=size_pt, bold=base_bold, color_hex="1D4ED8")
            run.underline = True
        else:
            _docx_set_font(run, size_pt=size_pt, bold=base_bold, color_hex=base_color)


def _docx_add_callout(doc: Any, *, kind: str, title: str, lines: list[str]) -> None:
    from docx.shared import Cm, Pt  # type: ignore[import-untyped]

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
    _docx_set_cell_shading(cell, fill_hex)
    _docx_set_cell_margins(cell, top=110, bottom=110, left=180, right=160)
    _docx_set_cell_borders(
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
    _docx_set_font(r_title, size_pt=10.5, bold=True, color_hex=title_hex)

    for idx, ln in enumerate(lines):
        p = cell.add_paragraph()
        p.paragraph_format.space_before = Pt(1)
        p.paragraph_format.space_after = Pt(2 if idx < len(lines) - 1 else 0)
        p.paragraph_format.line_spacing = 1.25
        _docx_add_inline_runs(p, ln, size_pt=10.0, base_color="1E293B")

    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_before = Pt(0)
    spacer.paragraph_format.space_after = Pt(6)


def _docx_add_three_line_table(
    doc: Any,
    headers: list[str],
    rows: list[list[str]],
    alignments: list[str],
) -> None:
    from docx.enum.text import WD_ALIGN_PARAGRAPH  # type: ignore[import-untyped]
    from docx.oxml import OxmlElement  # type: ignore[import-untyped]
    from docx.shared import Pt  # type: ignore[import-untyped]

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
        _docx_set_cell_shading(cell, "F1F5F9")
        _docx_set_cell_margins(cell, top=80, bottom=80, left=100, right=100)
        _docx_set_cell_borders(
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
        _docx_add_inline_runs(p, h_text, size_pt=9.5, base_color="0F2942", base_bold=True)

    # Body rows with zebra tint & closing rule
    for r_idx, row_vals in enumerate(rows):
        row_obj = tbl.rows[r_idx + 1]
        row_obj._tr.get_or_add_trPr().append(OxmlElement("w:cantSplit"))
        is_last = r_idx == len(rows) - 1
        is_zebra = r_idx % 2 == 1
        for c_idx in range(col_count):
            cell = row_obj.cells[c_idx]
            if is_zebra:
                _docx_set_cell_shading(cell, "F8FAFC")
            _docx_set_cell_margins(cell, top=65, bottom=65, left=100, right=100)
            _docx_set_cell_borders(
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
            _docx_add_inline_runs(p, val, size_pt=9.0, base_color="1E293B")

    spacer = doc.add_paragraph()
    spacer.paragraph_format.space_before = Pt(0)
    spacer.paragraph_format.space_after = Pt(6)


def _docx_add_chart(doc: Any, chart: ExportChart, fig_num: int) -> bool:
    from docx.enum.text import WD_ALIGN_PARAGRAPH  # type: ignore[import-untyped]
    from docx.shared import Mm, Pt  # type: ignore[import-untyped]

    if chart.raster_bytes is None or chart.width <= 0 or chart.height <= 0:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.CENTER
        r = p.add_run(
            f"[图 {fig_num}：{chart.caption}（矢量文件 {chart.filename}，已随 ZIP 成果包附带）]"
        )
        _docx_set_font(r, size_pt=9.0, italic=True, color_hex="64748B")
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

    cap_p = doc.add_paragraph()
    cap_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap_p.paragraph_format.space_before = Pt(0)
    cap_p.paragraph_format.space_after = Pt(8)
    r_cap = cap_p.add_run(f"图 {fig_num}：{chart.caption}")
    _docx_set_font(r_cap, size_pt=9.0, color_hex="475569")
    return True


def _build_cover_meta_rows(ctx: ExportContext) -> list[tuple[str, str]]:
    engine = f"{ctx.harness_name} · {ctx.model}" if ctx.model else (ctx.harness_name or "--")
    if ctx.reasoning_effort:
        engine = f"{engine}（思考深度：{ctx.reasoning_effort}）"
    dh_count = sum(1 for s in ctx.sources if s.get("source_kind") == "datahub")
    web_count = sum(1 for s in ctx.sources if s.get("source_kind") == "web")
    doc_count = sum(1 for s in ctx.sources if s.get("source_kind") == "document")
    source_desc = (
        f"共 {len(ctx.sources)} 条（DataHub {dh_count} / 外部网页 {web_count} / 文档 {doc_count}）"
        if ctx.sources
        else "0 条"
    )
    rows: list[tuple[str, str]] = [
        ("生成日期", ctx.generated_at),
        ("研究模式", _MODE_LABELS.get(ctx.mode, ctx.mode)),
        ("执行引擎 / 模型", engine),
        ("证据来源统计", source_desc),
    ]
    if ctx.as_of:
        rows.append(("历史研究时点 (as_of)", ctx.as_of))
    if ctx.duration_ms is not None or ctx.token_usage is not None:
        rows.append(
            (
                "耗时 / Token",
                f"{_format_duration(ctx.duration_ms)} ｜ {_format_tokens(ctx.token_usage)}",
            )
        )
    if ctx.charts:
        rows.append(("嵌入工作区图表", f"{len(ctx.charts)} 幅"))
    return rows


def render_report_docx(ctx: ExportContext) -> tuple[bytes, int]:
    """Render institutional research-grade Word (.docx) with cover, tables, callouts & charts."""
    from docx import Document  # type: ignore[import-untyped]
    from docx.enum.text import WD_ALIGN_PARAGRAPH  # type: ignore[import-untyped]
    from docx.oxml import OxmlElement  # type: ignore[import-untyped]
    from docx.oxml.ns import qn  # type: ignore[import-untyped]
    from docx.shared import Cm, Mm, Pt  # type: ignore[import-untyped]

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
    _docx_set_font(r_hdr, size_pt=8.5, color_hex="64748B")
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
    _docx_set_font(r_ftr_l, size_pt=8.5, color_hex="64748B")
    _docx_add_field(ftr_p, "PAGE")
    r_ftr_m = ftr_p.add_run(" / ")
    _docx_set_font(r_ftr_m, size_pt=8.5, color_hex="64748B")
    _docx_add_field(ftr_p, "NUMPAGES")
    r_ftr_r = ftr_p.add_run(" 页")
    _docx_set_font(r_ftr_r, size_pt=8.5, color_hex="64748B")

    # Cover Page (Report) or Compact Header (Notes)
    eyebrow = doc.add_paragraph()
    eyebrow.paragraph_format.space_before = Pt(36 if is_report else 0)
    eyebrow.paragraph_format.space_after = Pt(8)
    r_eye = eyebrow.add_run(
        "RESEARCH WORKBENCH · FINGPT RESEARCH REPORT"
        if is_report
        else "RESEARCH WORKBENCH · PERSONAL WORK NOTES"
    )
    _docx_set_font(r_eye, size_pt=9.5, bold=True, color_hex="1D4ED8")

    title_p = doc.add_paragraph()
    title_p.paragraph_format.space_before = Pt(4)
    title_p.paragraph_format.space_after = Pt(12)
    r_t = title_p.add_run(ctx.title)
    _docx_set_font(r_t, size_pt=22.0 if is_report else 16.0, bold=True, color_hex="0F2942")

    if is_report and ctx.research_question:
        cover_q = format_cover_question(ctx.research_question)
        if cover_q:
            q_p = doc.add_paragraph()
            q_p.paragraph_format.space_before = Pt(0)
            q_p.paragraph_format.space_after = Pt(18)
            r_q = q_p.add_run(f"研究问题：{cover_q}")
            _docx_set_font(r_q, size_pt=11.0, color_hex="475569")

    # Metadata summary card
    meta_rows = _build_cover_meta_rows(ctx)
    meta_tbl = doc.add_table(rows=len(meta_rows), cols=2)
    meta_tbl.autofit = False
    for idx, (label, val) in enumerate(meta_rows):
        c0, c1 = meta_tbl.rows[idx].cells
        c0.width = Cm(4.4)
        c1.width = Cm(12.2)
        _docx_set_cell_shading(c0, "F8FAFC")
        _docx_set_cell_shading(c1, "FFFFFF")
        _docx_set_cell_margins(c0, top=70, bottom=70, left=120, right=100)
        _docx_set_cell_margins(c1, top=70, bottom=70, left=120, right=100)
        border_spec = {
            "top": ("single", 4, "E2E8F0"),
            "bottom": ("single", 4, "E2E8F0"),
            "left": ("none", 0, "FFFFFF"),
            "right": ("none", 0, "FFFFFF"),
        }
        _docx_set_cell_borders(c0, border_spec)
        _docx_set_cell_borders(c1, border_spec)
        p0 = c0.paragraphs[0]
        p0.paragraph_format.space_after = Pt(0)
        _docx_set_font(p0.add_run(label), size_pt=9.5, bold=True, color_hex="475569")
        p1 = c1.paragraphs[0]
        p1.paragraph_format.space_after = Pt(0)
        _docx_set_font(p1.add_run(val), size_pt=9.5, color_hex="0F172A")

    if is_report:
        doc.add_page_break()
    else:
        sp = doc.add_paragraph()
        sp.paragraph_format.space_after = Pt(8)

    # Parse & render Markdown blocks
    blocks = _parse_markdown_blocks(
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
            _docx_add_inline_runs(
                p,
                blk["text"],
                size_pt=heading_sizes.get(lvl, 10.5),
                base_color=heading_colors.get(lvl, "0F2942"),
                base_bold=True,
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
            _docx_add_callout(doc, kind=blk["kind"], title=blk["title"], lines=blk["lines"])
        elif btype == "table":
            _docx_add_three_line_table(doc, blk["headers"], blk["rows"], blk["alignments"])
        elif btype == "ul":
            for item in blk["items"]:
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = Mm(6)
                p.paragraph_format.space_before = Pt(1)
                p.paragraph_format.space_after = Pt(3)
                p.paragraph_format.line_spacing = 1.25
                _docx_set_font(p.add_run("•  "), size_pt=10.0, bold=True, color_hex="1D4ED8")
                _docx_add_inline_runs(p, item, size_pt=10.0)
        elif btype == "ol":
            for idx, item in enumerate(blk["items"], start=1):
                p = doc.add_paragraph()
                p.paragraph_format.left_indent = Mm(6)
                p.paragraph_format.space_before = Pt(1)
                p.paragraph_format.space_after = Pt(3)
                p.paragraph_format.line_spacing = 1.25
                _docx_set_font(p.add_run(f"{idx}.  "), size_pt=10.0, bold=True, color_hex="0F2942")
                _docx_add_inline_runs(p, item, size_pt=10.0)
        elif btype == "code":
            tbl = doc.add_table(rows=1, cols=1)
            cell = tbl.cell(0, 0)
            _docx_set_cell_shading(cell, "F8FAFC")
            _docx_set_cell_margins(cell, top=80, bottom=80, left=120, right=120)
            _docx_set_cell_borders(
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
            _docx_set_font(p.add_run(blk["code"]), size_pt=8.5, color_hex="1E293B", mono=True)
            sp = doc.add_paragraph()
            sp.paragraph_format.space_after = Pt(4)
        elif btype == "image":
            chart = blk.get("chart")
            if isinstance(chart, ExportChart):
                fig_num += 1
                if _docx_add_chart(doc, chart, fig_num):
                    embedded_count += 1
                embedded_rels.add(chart.rel_path)
            elif blk.get("alt"):
                p = doc.add_paragraph()
                _docx_set_font(
                    p.add_run(f"[图片：{blk['alt']}]"), size_pt=9.0, italic=True, color_hex="64748B"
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
            _docx_add_inline_runs(p, blk["text"], size_pt=10.5)

    # Append remaining workspace charts not embedded inline
    remaining_charts = [c for c in ctx.charts if c.rel_path not in embedded_rels]
    if remaining_charts:
        h_p = doc.add_paragraph()
        h_p.paragraph_format.space_before = Pt(14)
        h_p.paragraph_format.space_after = Pt(6)
        h_p.paragraph_format.keep_with_next = True
        _docx_set_font(
            h_p.add_run("附图：工作区生成图表"), size_pt=13.5, bold=True, color_hex="0F2942"
        )
        for chart in remaining_charts:
            fig_num += 1
            if _docx_add_chart(doc, chart, fig_num):
                embedded_count += 1

    # Numbered Bibliography
    if ctx.sources and is_report:
        b_h = doc.add_paragraph()
        b_h.paragraph_format.space_before = Pt(14)
        b_h.paragraph_format.space_after = Pt(6)
        b_h.paragraph_format.keep_with_next = True
        _docx_set_font(
            b_h.add_run("参考文献与数据来源"), size_pt=13.5, bold=True, color_hex="0F2942"
        )
        for idx, src in enumerate(ctx.sources, start=1):
            p = doc.add_paragraph()
            p.paragraph_format.left_indent = Mm(4)
            p.paragraph_format.space_before = Pt(1)
            p.paragraph_format.space_after = Pt(3)
            _docx_set_font(
                p.add_run(_format_source_entry(idx, src)), size_pt=9.0, color_hex="334155"
            )

    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue(), embedded_count


# ---------------------------------------------------------------------------
# 3. Standard A4 PDF Exporter (.pdf via ReportLab)
# ---------------------------------------------------------------------------


def _ensure_pdf_cjk_font() -> tuple[str, set[int] | None]:
    global _PDF_FONT_NAME, _PDF_FONT_GLYPHS
    with _PDF_FONT_LOCK:
        if _PDF_FONT_NAME is not None:
            return _PDF_FONT_NAME, _PDF_FONT_GLYPHS

        from reportlab.pdfbase import pdfmetrics  # type: ignore[import-untyped]
        from reportlab.pdfbase.cidfonts import UnicodeCIDFont  # type: ignore[import-untyped]
        from reportlab.pdfbase.ttfonts import TTFont  # type: ignore[import-untyped]

        bundled = (
            Path(__file__).resolve().parent.parent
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
                _PDF_FONT_NAME = "FinGPTCJK"
                _PDF_FONT_GLYPHS = set(ttf.face.charToGlyph.keys())
                return _PDF_FONT_NAME, _PDF_FONT_GLYPHS
            except Exception as exc:  # noqa: BLE001
                log.warning("fingpt_pdf_ttf_fallback", error_type=type(exc).__name__)

        cid_name = "STSong-Light"
        pdfmetrics.registerFont(UnicodeCIDFont(cid_name))
        pdfmetrics.registerFontFamily(
            cid_name,
            normal=cid_name,
            bold=cid_name,
            italic=cid_name,
            boldItalic=cid_name,
        )
        _PDF_FONT_NAME = cid_name
        _PDF_FONT_GLYPHS = None
        return _PDF_FONT_NAME, _PDF_FONT_GLYPHS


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


def _pdf_inline_markup(text: str, glyphs: set[int] | None) -> str:
    parts: list[str] = []
    for kind, value in _tokenize_inline(text):
        safe = html.escape(_sanitize_pdf_text(value, glyphs))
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

    font_name, glyphs = _ensure_pdf_cjk_font()
    is_report = ctx.scope == "report"
    navy = colors.HexColor("#0F2942")
    accent = colors.HexColor("#1D4ED8")
    ink = colors.HexColor("#1E293B")
    muted = colors.HexColor("#64748B")
    line_color = colors.HexColor("#CBD5E1")
    soft_bg = colors.HexColor("#F8FAFC")
    hdr_bg = colors.HexColor("#F1F5F9")

    safe_header_title = _sanitize_pdf_text(ctx.title[:46], glyphs)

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
            textColor=muted,
            alignment=TA_CENTER,
            wordWrap="CJK",
            spaceBefore=3,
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
        Paragraph(html.escape(_sanitize_pdf_text(ctx.title, glyphs)), styles["cover_title"])
    )
    if is_report and ctx.research_question:
        cover_q = format_cover_question(ctx.research_question)
        if cover_q:
            story.append(
                Paragraph(
                    f"研究问题：{html.escape(_sanitize_pdf_text(cover_q, glyphs))}",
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
            Paragraph(html.escape(_sanitize_pdf_text(k, glyphs)), meta_cell_l),
            Paragraph(html.escape(_sanitize_pdf_text(v, glyphs)), meta_cell_v),
        ]
        for k, v in _build_cover_meta_rows(ctx)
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
                        _sanitize_pdf_text(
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
            html.escape(_sanitize_pdf_text(f"图 {fig_idx}：{chart.caption}", glyphs)),
            styles["caption"],
        )
        story.append(KeepTogether([Spacer(1, 2 * mm), rl_img, cap]))
        return True

    # Body blocks
    blocks = _parse_markdown_blocks(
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
            story.append(Paragraph(_pdf_inline_markup(blk["text"], glyphs), styles[f"h{lvl}"]))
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
                cell_flow.append(Paragraph(_pdf_inline_markup(ln, glyphs), c_body_style))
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
                hdr_cells.append(Paragraph(f"<b>{_pdf_inline_markup(h_text, glyphs)}</b>", h_style))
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
                    r_cells.append(Paragraph(_pdf_inline_markup(val, glyphs), d_style))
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
                        f'<font color="#1D4ED8">•</font>  {_pdf_inline_markup(item, glyphs)}',
                        styles["list"],
                    )
                )
            story.append(Spacer(1, 2 * mm))
        elif btype == "ol":
            for idx, item in enumerate(blk["items"], start=1):
                story.append(
                    Paragraph(f"{idx}.  {_pdf_inline_markup(item, glyphs)}", styles["list"])
                )
            story.append(Spacer(1, 2 * mm))
        elif btype == "code":
            code_html = html.escape(_sanitize_pdf_text(blk["code"], glyphs)).replace("\n", "<br/>")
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
            elif blk.get("alt"):
                story.append(
                    Paragraph(
                        html.escape(_sanitize_pdf_text(f"[图片：{blk['alt']}]", glyphs)),
                        styles["caption"],
                    )
                )
        elif btype == "hr":
            story.append(
                HRFlowable(
                    width="100%", thickness=0.5, color=line_color, spaceBefore=4, spaceAfter=6
                )
            )
        elif btype == "paragraph":
            story.append(Paragraph(_pdf_inline_markup(blk["text"], glyphs), styles["body"]))

    # Remaining workspace charts
    remaining_charts = [c for c in ctx.charts if c.rel_path not in embedded_rels]
    if remaining_charts:
        story.append(Paragraph("附图：工作区生成图表", styles["h2"]))
        for chart in remaining_charts:
            fig_num += 1
            if _append_chart(chart, fig_num):
                embedded_count += 1

    # Bibliography
    if ctx.sources and is_report:
        story.append(Spacer(1, 3 * mm))
        story.append(Paragraph("参考文献与数据来源", styles["h2"]))
        for idx, src in enumerate(ctx.sources, start=1):
            story.append(
                Paragraph(
                    html.escape(_sanitize_pdf_text(_format_source_entry(idx, src), glyphs)),
                    styles["bib"],
                )
            )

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


# ---------------------------------------------------------------------------
# 4. One-Click ZIP Deliverable Bundle Exporter (.zip)
# ---------------------------------------------------------------------------


def _validate_zip_member(member: str) -> str:
    """Guarantee every ZIP member is strictly normalized & safe against zip-slip."""
    clean = member.replace("\\", "/").lstrip("/")
    posix = PurePosixPath(clean)
    parts = posix.parts
    if (
        not parts
        or "\x00" in clean
        or any(part in {"", ".", ".."} for part in parts)
        or re.match(r"^[A-Za-z]:", clean)
    ):
        raise HarnessRuntimeError("ZIP 打包路径非法", "export_zip_path_denied", 403)
    normalized = posix.as_posix()
    if normalized != "sources-manifest.json" and not normalized.startswith(
        ("report/", "charts/", "data/")
    ):
        raise HarnessRuntimeError("ZIP 打包目录超出允许范围", "export_zip_path_denied", 403)
    return normalized


def render_report_zip(
    ctx: ExportContext,
    *,
    zip_formats: list[ZipFormat] | None = None,
) -> tuple[bytes, int]:
    """Package report (MD/DOCX/PDF) + workspace charts + DataHub CSVs + sources-manifest.json."""
    chosen: list[ZipFormat] = list(dict.fromkeys(zip_formats or ["md", "docx", "pdf"]))
    slug = _safe_slug(ctx.title, fallback="fingpt-report")
    entries: list[tuple[str, bytes]] = []
    embedded_chart_count = len(ctx.charts)

    if "md" in chosen:
        entries.append((f"report/{slug}.md", render_report_markdown(ctx)))
    if "docx" in chosen:
        docx_bytes, _ = render_report_docx(ctx)
        entries.append((f"report/{slug}.docx", docx_bytes))
    if "pdf" in chosen:
        pdf_bytes, _ = render_report_pdf(ctx)
        entries.append((f"report/{slug}.pdf", pdf_bytes))

    used_chart_names: set[str] = set()
    chart_manifest: list[dict[str, Any]] = []
    for chart in ctx.charts:
        base_stem = _safe_slug(PurePosixPath(chart.filename).stem, fallback="chart", max_len=56)
        fname = f"{base_stem}{chart.ext}"
        idx = 2
        while fname in used_chart_names:
            fname = f"{base_stem}_{idx}{chart.ext}"
            idx += 1
        used_chart_names.add(fname)
        member = f"charts/{fname}"
        entries.append((member, chart.raw_bytes))
        chart_manifest.append(
            {
                "zip_path": member,
                "workspace_path": chart.rel_path,
                "caption": chart.caption,
                "width": chart.width,
                "height": chart.height,
                "size_bytes": len(chart.raw_bytes),
            }
        )

    csv_manifest: list[dict[str, Any]] = []
    for csv_file in ctx.csv_files:
        member = f"data/{csv_file.zip_name}"
        entries.append((member, csv_file.raw_bytes))
        csv_manifest.append(
            {
                "zip_path": member,
                "source_id": csv_file.source_id,
                "dataset_id": csv_file.dataset_id,
                "size_bytes": len(csv_file.raw_bytes),
            }
        )

    manifest_payload = {
        "schema_version": 1,
        "generated_at": ctx.generated_at,
        "session_id": ctx.session_id,
        "turn_id": ctx.turn_id,
        "scope": ctx.scope,
        "title": ctx.title,
        "research_question": ctx.research_question,
        "harness": {
            "id": ctx.harness_id,
            "name": ctx.harness_name,
            "model": ctx.model,
            "reasoning_effort": ctx.reasoning_effort,
            "mode": ctx.mode,
        },
        "as_of": ctx.as_of,
        "duration_ms": ctx.duration_ms,
        "token_usage": ctx.token_usage,
        "formats": chosen,
        "charts": chart_manifest,
        "datasets": csv_manifest,
        "sources": [
            {
                "id": src.get("id"),
                "source_kind": src.get("source_kind"),
                "title": src.get("title") or src.get("label"),
                "provider": src.get("provider"),
                "dataset_id": src.get("dataset_id"),
                "as_of": src.get("as_of"),
                "url": src.get("url"),
                "accessed_at": src.get("accessed_at"),
            }
            for src in ctx.sources
        ],
    }
    entries.append(
        (
            "sources-manifest.json",
            json.dumps(manifest_payload, ensure_ascii=False, indent=2).encode("utf-8"),
        )
    )

    if len(entries) > MAX_ZIP_ENTRIES:
        raise HarnessRuntimeError("成果包文件数量超过上限", "export_zip_limit", 413)
    total_bytes = sum(len(payload) for _, payload in entries)
    if total_bytes > MAX_ZIP_UNCOMPRESSED_BYTES:
        raise HarnessRuntimeError("成果包总大小超过 100 MB 上限", "export_zip_limit", 413)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for member_name, payload in entries:
            safe_member = _validate_zip_member(member_name)
            zf.writestr(safe_member, payload)
    return buf.getvalue(), embedded_chart_count


# ---------------------------------------------------------------------------
# Unified Export Entrypoint
# ---------------------------------------------------------------------------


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
