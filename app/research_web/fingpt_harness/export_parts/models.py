"""Shared data models, constants, and cover/slug utilities for FinGPT exporters."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal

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
    footnote: str = ""
    source_note: str = ""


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
    citation_map: dict[str, int] = field(default_factory=dict)


@dataclass(slots=True)
class ExportArtifact:
    data: bytes
    media_type: str
    filename: str
    ascii_filename: str
    fmt: ExportFormat
    chart_count: int
    source_count: int


def _facade() -> Any:
    from .. import exporters

    return exporters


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


def _build_cover_meta_rows(ctx: ExportContext) -> list[tuple[str, str]]:
    ex = _facade()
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
        ("研究模式", ex._MODE_LABELS.get(ctx.mode, ctx.mode)),
        ("执行引擎 / 模型", engine),
        ("证据来源统计", source_desc),
    ]
    if ctx.as_of:
        rows.append(("历史研究时点 (as_of)", ctx.as_of))
    if ctx.duration_ms is not None or ctx.token_usage is not None:
        rows.append(
            (
                "耗时 / Token",
                f"{ex._format_duration(ctx.duration_ms)} ｜ {ex._format_tokens(ctx.token_usage)}",
            )
        )
    if ctx.charts:
        rows.append(("嵌入工作区图表", f"{len(ctx.charts)} 幅"))
    return rows
