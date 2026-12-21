"""Stage A deterministic document & archive parser for Logic OS.

Security & dependency constraints:
- ZERO new dependencies: `.pptx` and `.zip` parsed via stdlib `zipfile` + `xml.etree.ElementTree`.
- `.pdf` via `pdfplumber`, `.docx` via `python-docx`, `.xlsx` via `openpyxl`.
- Strict path traversal, symlink, single-file (20 MiB), and zip-bomb (64 MiB / 100 items) guards.
- NEVER logs raw document contents.
"""

from __future__ import annotations

import hashlib
import io
import posixpath
import re
import stat
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ..store import StoreError

log = get_logger(__name__)

MAX_SINGLE_FILE_BYTES = 20 * 1024 * 1024  # 20 MiB
MAX_ZIP_TOTAL_BYTES = 64 * 1024 * 1024  # 64 MiB
MAX_ZIP_ITEMS = 100
MAX_PDF_PAGES = 120
MAX_EXCERPT_CHARS = 8000
MAX_XLSX_ROWS_PER_SHEET = 500
MAX_XLSX_SHEETS = 20

SUPPORTED_DOC_EXTENSIONS = frozenset({".pptx", ".pdf", ".docx", ".xlsx", ".md", ".txt"})
SUPPORTED_EXTENSIONS = SUPPORTED_DOC_EXTENSIONS | {".zip"}

_SLIDE_RE = re.compile(r"^ppt/slides/slide(\d+)\.xml$")
_WIN_DRIVE_RE = re.compile(r"^[A-Za-z]:")
_DRAWING_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"


@dataclass
class ParsedDocument:
    input_type: str
    filename: str
    content_sha256: str
    text: str
    excerpt: str
    pages: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    char_count: int = 0
    page_count: int = 0


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_zip_symlink(info: zipfile.ZipInfo) -> bool:
    mode = (info.external_attr >> 16) & 0o170000
    return mode == stat.S_IFLNK


def _validate_zip_entry_name(name: str) -> str:
    """Validate zip member path against traversal, absolute paths, and null bytes."""
    if not name or "\x00" in name:
        raise StoreError("压缩包包含非法文件名", "logic_intake_unsafe_path", 400)
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or _WIN_DRIVE_RE.match(normalized):
        raise StoreError("压缩包包含绝对路径，已拦截", "logic_intake_path_traversal", 400)
    parts = normalized.split("/")
    if any(p == ".." for p in parts):
        raise StoreError("压缩包包含路径穿越（..），已拦截", "logic_intake_path_traversal", 400)
    return normalized


def _is_junk_entry(normalized: str) -> bool:
    parts = [p for p in normalized.split("/") if p]
    if not parts:
        return True
    if "__MACOSX" in parts:
        return True
    base = parts[-1]
    return base.startswith("._") or base == ".DS_Store"


def _read_zip_member_bounded(
    zf: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    *,
    max_single: int,
    remaining_budget: int,
) -> bytes:
    """Stream-read a zip entry while strictly enforcing uncompressed byte limits."""
    if _is_zip_symlink(info):
        raise StoreError("压缩包包含符号链接，已拦截", "logic_intake_symlink_blocked", 400)
    if info.file_size > max_single:
        raise StoreError("压缩包内单文件超过 20 MiB 上限", "logic_intake_file_too_large", 413)
    if info.file_size > remaining_budget:
        raise StoreError("压缩包展开总大小超过 64 MiB 安全上限", "logic_intake_zip_bomb", 413)

    limit = min(max_single, remaining_budget)
    chunks: list[bytes] = []
    total = 0
    with zf.open(info, "r") as stream:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                code = (
                    "logic_intake_file_too_large" if total > max_single else "logic_intake_zip_bomb"
                )
                raise StoreError("压缩包实际解压体积超出安全上限（防 Zip Bomb）", code, 413)
            chunks.append(chunk)
    return b"".join(chunks)


def decode_text_bytes(data: bytes) -> tuple[str, list[str]]:
    warnings: list[str] = []
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(enc), warnings
        except UnicodeDecodeError:
            continue
    warnings.append("text_encoding_fallback_replace")
    return data.decode("utf-8", errors="replace"), warnings


def _extract_xml_paragraphs_and_tables(xml_bytes: bytes) -> str:
    root = ET.fromstring(xml_bytes)
    lines: list[str] = []
    t_tag = f"{{{_DRAWING_NS}}}t"
    p_tag = f"{{{_DRAWING_NS}}}p"
    tbl_tag = f"{{{_DRAWING_NS}}}tbl"
    tr_tag = f"{{{_DRAWING_NS}}}tr"
    tc_tag = f"{{{_DRAWING_NS}}}tc"

    # Track table elements so we don't duplicate table text when scanning paragraphs
    table_ps: set[int] = set()
    for tbl in root.iter(tbl_tag):
        for p in tbl.iter(p_tag):
            table_ps.add(id(p))

    for elem in root.iter():
        if elem.tag == p_tag and id(elem) not in table_ps:
            parts = [t.text for t in elem.iter(t_tag) if t.text]
            line = "".join(parts).strip()
            if line:
                lines.append(line)
        elif elem.tag == tbl_tag:
            for tr in elem.findall(tr_tag):
                cells: list[str] = []
                for tc in tr.findall(tc_tag):
                    c_parts = [t.text for t in tc.iter(t_tag) if t.text]
                    cells.append("".join(c_parts).strip())
                if any(cells):
                    lines.append(" | ".join(cells))
    return "\n".join(lines)


def _find_notes_target(zf: zipfile.ZipFile, slide_num: int, names_set: set[str]) -> str | None:
    rels_path = f"ppt/slides/_rels/slide{slide_num}.xml.rels"
    if rels_path in names_set:
        try:
            rel_info = zf.getinfo(rels_path)
            rel_bytes = _read_zip_member_bounded(
                zf, rel_info, max_single=2 * 1024 * 1024, remaining_budget=2 * 1024 * 1024
            )
            rel_root = ET.fromstring(rel_bytes)
            for rel in rel_root.iter(f"{{{_REL_NS}}}Relationship"):
                r_type = str(rel.attrib.get("Type") or "")
                target = str(rel.attrib.get("Target") or "")
                if "notesSlide" in r_type and target:
                    resolved = posixpath.normpath(posixpath.join("ppt/slides", target))
                    if resolved in names_set and not resolved.startswith(".."):
                        return resolved
        except (ET.ParseError, KeyError, StoreError):
            pass
    fallback = f"ppt/notesSlides/notesSlide{slide_num}.xml"
    return fallback if fallback in names_set else None


def parse_pptx_bytes(data: bytes, filename: str) -> ParsedDocument:
    if len(data) > MAX_SINGLE_FILE_BYTES:
        raise StoreError("PPTX 文件超过 20 MiB 上限", "logic_intake_file_too_large", 413)
    warnings: list[str] = []
    pages: list[dict[str, Any]] = []
    remaining = MAX_ZIP_TOTAL_BYTES

    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            infos = zf.infolist()
            if len(infos) > 2000:
                raise StoreError("PPTX 内部条目异常过多，已拦截", "logic_intake_zip_bomb", 413)
            slide_entries: list[tuple[int, zipfile.ZipInfo]] = []
            names_set: set[str] = set()
            for info in infos:
                norm = _validate_zip_entry_name(info.filename)
                if _is_zip_symlink(info):
                    raise StoreError("PPTX 包含非法符号链接", "logic_intake_symlink_blocked", 400)
                names_set.add(norm)
                m = _SLIDE_RE.match(norm)
                if m:
                    slide_entries.append((int(m.group(1)), info))

            slide_entries.sort(key=lambda pair: pair[0])
            for slide_num, info in slide_entries:
                try:
                    raw_xml = _read_zip_member_bounded(
                        zf, info, max_single=MAX_SINGLE_FILE_BYTES, remaining_budget=remaining
                    )
                    remaining -= len(raw_xml)
                    slide_text = _extract_xml_paragraphs_and_tables(raw_xml)
                except ET.ParseError:
                    warnings.append(f"slide_{slide_num}_xml_parse_error")
                    slide_text = ""

                notes_text = ""
                notes_path = _find_notes_target(zf, slide_num, names_set)
                if notes_path:
                    try:
                        n_info = zf.getinfo(notes_path)
                        raw_notes = _read_zip_member_bounded(
                            zf, n_info, max_single=MAX_SINGLE_FILE_BYTES, remaining_budget=remaining
                        )
                        remaining -= len(raw_notes)
                        notes_text = _extract_xml_paragraphs_and_tables(raw_notes)
                    except (ET.ParseError, KeyError):
                        warnings.append(f"slide_{slide_num}_notes_parse_error")

                combined_slide = slide_text
                if notes_text:
                    combined_slide = (
                        f"{slide_text}\n[Slide {slide_num} Notes]\n{notes_text}"
                        if slide_text
                        else f"[Slide {slide_num} Notes]\n{notes_text}"
                    )
                pages.append(
                    {
                        "page": slide_num,
                        "label": f"Slide {slide_num}",
                        "text": combined_slide.strip(),
                    }
                )
    except zipfile.BadZipFile as exc:
        raise StoreError(
            "PPTX 文件格式损坏或不是有效的压缩文档", "logic_intake_invalid_pptx", 422
        ) from exc

    full_text = "\n\n".join(f"[Slide {p['page']}]\n{p['text']}" for p in pages if p["text"]).strip()
    log.info(
        "logic_intake_parsed",
        input_type="pptx",
        size_bytes=len(data),
        page_count=len(pages),
        char_count=len(full_text),
        warning_count=len(warnings),
    )
    return ParsedDocument(
        input_type="pptx",
        filename=filename,
        content_sha256=_sha256_bytes(data),
        text=full_text,
        excerpt=full_text[:MAX_EXCERPT_CHARS],
        pages=pages,
        warnings=warnings,
        char_count=len(full_text),
        page_count=len(pages),
    )


def parse_pdf_bytes(data: bytes, filename: str) -> ParsedDocument:
    if len(data) > MAX_SINGLE_FILE_BYTES:
        raise StoreError("PDF 文件超过 20 MiB 上限", "logic_intake_file_too_large", 413)
    import pdfplumber

    warnings: list[str] = []
    pages: list[dict[str, Any]] = []
    try:
        with pdfplumber.open(io.BytesIO(data)) as pdf:
            total_pages = len(pdf.pages)
            if total_pages > MAX_PDF_PAGES:
                warnings.append(f"pdf_truncated_to_{MAX_PDF_PAGES}_of_{total_pages}_pages")
            for idx, page in enumerate(pdf.pages[:MAX_PDF_PAGES], start=1):
                parts: list[str] = []
                try:
                    txt = page.extract_text() or ""
                    if txt.strip():
                        parts.append(txt.strip())
                    tables = page.extract_tables() or []
                    for tbl in tables:
                        for row in tbl:
                            cells = [str(c or "").strip() for c in row]
                            if any(cells):
                                parts.append(" | ".join(cells))
                except Exception as exc:  # noqa: BLE001 - capture bad PDF pages safely
                    warnings.append(f"pdf_page_{idx}_error:{type(exc).__name__}")
                pages.append(
                    {
                        "page": idx,
                        "label": f"Page {idx}",
                        "text": "\n".join(parts).strip(),
                    }
                )
    except Exception as exc:
        raise StoreError("PDF 文件解析失败或已损坏", "logic_intake_invalid_pdf", 422) from exc

    full_text = "\n\n".join(f"[Page {p['page']}]\n{p['text']}" for p in pages if p["text"]).strip()
    log.info(
        "logic_intake_parsed",
        input_type="pdf",
        size_bytes=len(data),
        page_count=len(pages),
        char_count=len(full_text),
        warning_count=len(warnings),
    )
    return ParsedDocument(
        input_type="pdf",
        filename=filename,
        content_sha256=_sha256_bytes(data),
        text=full_text,
        excerpt=full_text[:MAX_EXCERPT_CHARS],
        pages=pages,
        warnings=warnings,
        char_count=len(full_text),
        page_count=len(pages),
    )


def parse_docx_bytes(data: bytes, filename: str) -> ParsedDocument:
    if len(data) > MAX_SINGLE_FILE_BYTES:
        raise StoreError("DOCX 文件超过 20 MiB 上限", "logic_intake_file_too_large", 413)
    import docx

    warnings: list[str] = []
    lines: list[str] = []
    try:
        doc = docx.Document(io.BytesIO(data))
        for para in doc.paragraphs:
            t = para.text.strip()
            if t:
                lines.append(t)
        for tbl in doc.tables:
            for row in tbl.rows:
                cells = [cell.text.strip().replace("\n", " ") for cell in row.cells]
                if any(cells):
                    lines.append(" | ".join(cells))
    except Exception as exc:
        raise StoreError("DOCX 文件解析失败或已损坏", "logic_intake_invalid_docx", 422) from exc

    full_text = "\n".join(lines).strip()
    pages = [{"page": 1, "label": "Document", "text": full_text}]
    log.info(
        "logic_intake_parsed",
        input_type="docx",
        size_bytes=len(data),
        page_count=1,
        char_count=len(full_text),
    )
    return ParsedDocument(
        input_type="docx",
        filename=filename,
        content_sha256=_sha256_bytes(data),
        text=full_text,
        excerpt=full_text[:MAX_EXCERPT_CHARS],
        pages=pages,
        warnings=warnings,
        char_count=len(full_text),
        page_count=1,
    )


def parse_xlsx_bytes(data: bytes, filename: str) -> ParsedDocument:
    if len(data) > MAX_SINGLE_FILE_BYTES:
        raise StoreError("XLSX 文件超过 20 MiB 上限", "logic_intake_file_too_large", 413)
    import openpyxl

    warnings: list[str] = []
    pages: list[dict[str, Any]] = []
    wb = None
    try:
        wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        sheet_names = wb.sheetnames[:MAX_XLSX_SHEETS]
        if len(wb.sheetnames) > MAX_XLSX_SHEETS:
            warnings.append(f"xlsx_truncated_to_{MAX_XLSX_SHEETS}_sheets")
        for idx, name in enumerate(sheet_names, start=1):
            ws = wb[name]
            rows_text: list[str] = []
            for r_idx, row in enumerate(ws.iter_rows(values_only=True)):
                if r_idx >= MAX_XLSX_ROWS_PER_SHEET:
                    warnings.append(f"sheet_{name}_truncated_at_{MAX_XLSX_ROWS_PER_SHEET}_rows")
                    break
                cells = [str(v).strip() for v in row if v is not None and str(v).strip()]
                if cells:
                    rows_text.append(" | ".join(cells))
            pages.append(
                {
                    "page": idx,
                    "label": f"Sheet:{name}",
                    "text": "\n".join(rows_text),
                }
            )
    except Exception as exc:
        raise StoreError("XLSX 文件解析失败或已损坏", "logic_intake_invalid_xlsx", 422) from exc
    finally:
        if wb is not None:
            wb.close()

    full_text = "\n\n".join(f"[{p['label']}]\n{p['text']}" for p in pages if p["text"]).strip()
    log.info(
        "logic_intake_parsed",
        input_type="xlsx",
        size_bytes=len(data),
        page_count=len(pages),
        char_count=len(full_text),
    )
    return ParsedDocument(
        input_type="xlsx",
        filename=filename,
        content_sha256=_sha256_bytes(data),
        text=full_text,
        excerpt=full_text[:MAX_EXCERPT_CHARS],
        pages=pages,
        warnings=warnings,
        char_count=len(full_text),
        page_count=len(pages),
    )


def parse_plain_bytes(data: bytes, filename: str, input_type: str = "txt") -> ParsedDocument:
    if len(data) > MAX_SINGLE_FILE_BYTES:
        raise StoreError("文本文件超过 20 MiB 上限", "logic_intake_file_too_large", 413)
    text, warnings = decode_text_bytes(data)
    text = text.strip()
    pages = [{"page": 1, "label": "Text", "text": text}]
    log.info(
        "logic_intake_parsed",
        input_type=input_type,
        size_bytes=len(data),
        page_count=1,
        char_count=len(text),
    )
    return ParsedDocument(
        input_type=input_type,
        filename=filename,
        content_sha256=_sha256_bytes(data),
        text=text,
        excerpt=text[:MAX_EXCERPT_CHARS],
        pages=pages,
        warnings=warnings,
        char_count=len(text),
        page_count=1,
    )


def parse_paste_text(text: str) -> ParsedDocument:
    raw = text.encode("utf-8")
    if len(raw) > MAX_SINGLE_FILE_BYTES:
        raise StoreError("粘贴文本超过 20 MiB 上限", "logic_intake_file_too_large", 413)
    cleaned = text.strip()
    pages = [{"page": 1, "label": "Paste", "text": cleaned}]
    return ParsedDocument(
        input_type="paste",
        filename="",
        content_sha256=_sha256_bytes(raw),
        text=cleaned,
        excerpt=cleaned[:MAX_EXCERPT_CHARS],
        pages=pages,
        warnings=[],
        char_count=len(cleaned),
        page_count=1,
    )


def parse_single_document(data: bytes, filename: str) -> ParsedDocument:
    ext = Path(filename).suffix.lower()
    if ext == ".pptx":
        return parse_pptx_bytes(data, filename)
    if ext == ".pdf":
        return parse_pdf_bytes(data, filename)
    if ext == ".docx":
        return parse_docx_bytes(data, filename)
    if ext == ".xlsx":
        return parse_xlsx_bytes(data, filename)
    if ext == ".md":
        return parse_plain_bytes(data, filename, input_type="md")
    if ext == ".txt":
        return parse_plain_bytes(data, filename, input_type="txt")
    raise StoreError(
        f"不支持的文档类型：{ext or '无后缀'}（支持 pptx/pdf/docx/xlsx/md/txt/zip）",
        "logic_intake_unsupported_type",
        422,
    )


def parse_zip_archive(data: bytes, filename: str) -> tuple[str, list[ParsedDocument], list[str]]:
    """Safely unpack and parse up to 100 documents / 64 MiB uncompressed from a ZIP archive."""
    if len(data) > MAX_ZIP_TOTAL_BYTES:
        raise StoreError("ZIP 压缩包超过 64 MiB 上限", "logic_intake_file_too_large", 413)

    archive_sha = _sha256_bytes(data)
    docs: list[ParsedDocument] = []
    warnings: list[str] = []
    remaining_budget = MAX_ZIP_TOTAL_BYTES

    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            for info in zf.infolist():
                norm = _validate_zip_entry_name(info.filename)
                if _is_zip_symlink(info):
                    raise StoreError(
                        "压缩包包含符号链接，已拦截", "logic_intake_symlink_blocked", 400
                    )
                if info.is_dir() or _is_junk_entry(norm):
                    continue
                ext = Path(norm).suffix.lower()
                if ext == ".zip":
                    warnings.append(f"skipped_nested_zip:{Path(norm).name}")
                    continue
                if ext not in SUPPORTED_DOC_EXTENSIONS:
                    warnings.append(f"skipped_unsupported_entry:{Path(norm).name}")
                    continue
                if len(docs) >= MAX_ZIP_ITEMS:
                    raise StoreError(
                        f"压缩包内有效文档数量超过 {MAX_ZIP_ITEMS} 个安全上限",
                        "logic_intake_zip_too_many_items",
                        413,
                    )
                entry_bytes = _read_zip_member_bounded(
                    zf,
                    info,
                    max_single=MAX_SINGLE_FILE_BYTES,
                    remaining_budget=remaining_budget,
                )
                remaining_budget -= len(entry_bytes)
                child_name = Path(norm).name
                try:
                    parsed = parse_single_document(entry_bytes, child_name)
                    docs.append(parsed)
                except StoreError as exc:
                    warnings.append(f"child_parse_failed:{child_name}:{exc.code}")
    except zipfile.BadZipFile as exc:
        raise StoreError("ZIP 压缩包损坏或格式无效", "logic_intake_invalid_zip", 422) from exc

    log.info(
        "logic_intake_zip_parsed",
        archive_bytes=len(data),
        doc_count=len(docs),
        warning_count=len(warnings),
    )
    return archive_sha, docs, warnings
