"""Zero-cloud local L0 PDF extractor (refactored from GJ mineru-pdf-extractor) wired to 00-intake."""

from __future__ import annotations

import csv
import hashlib
import re
import signal
import subprocess
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from app.research_web.llm_wiki.graph_schema import (
    compute_atom_id,
    dump_frontmatter,
    get_wiki_logger,
    utc_now_iso,
)
from app.research_web.llm_wiki.graph_vault import verify_workdisk_volume_uuid
from app.research_web.research_skills.kb_classify import classify_research_text

log = get_wiki_logger(__name__)

PdfEngine = Literal["auto_l0", "pypdfium2_only", "mineru_cli"]
ValueTier = Literal[
    "P0_deep_framework", "P1_sector_company", "P2_tracking_brief", "P3_morning_noise"
]

DEFAULT_LOCAL_MINERU_BIN = Path("/Users/leon/.local/bin/mineru")
MAX_VECTOR_OBJECTS_FOR_TABLES = 2500
DEFAULT_PAGE_TIMEOUT_SECONDS = 8
DEFAULT_PDFPLUMBER_BUDGET_SECONDS = 20.0


class _PageExtractTimeoutError(BaseException):
    """Raised when pdfplumber exceeds per-page wall-clock budget (BaseException avoids pdfminer re-wrap)."""


@contextmanager
def _page_alarm_timeout(seconds: int):
    """POSIX SIGALRM guard active on main thread of each worker process."""
    use_alarm = (
        seconds > 0
        and hasattr(signal, "SIGALRM")
        and threading.current_thread() is threading.main_thread()
    )
    if not use_alarm:
        yield
        return

    def _handler(_signum: int, _frame: Any) -> None:
        raise _PageExtractTimeoutError(f"page_extract_timeout:{seconds}s")

    prev_handler = signal.signal(signal.SIGALRM, _handler)
    signal.alarm(seconds)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, prev_handler)


_CHART_CAPTION_RE = re.compile(
    r"(?:^|\n)\s*(?:图表?\s*\d+|图\s*[一二三四五六七八九十\d]+|Figure\s*\d+|Chart\s*\d+)\s*[：:.\s]",
    re.IGNORECASE,
)
_DATE_RE = re.compile(r"(202[0-9][-/.年](?:0?[1-9]|1[0-2])[-/.月](?:0?[1-9]|[12]\d|3[01])日?)")
_SHORT_DATE_RE = re.compile(r"(?<!\d)(2[456])(0[1-9]|1[0-2])(0[1-9]|[12]\d|3[01])(?!\d)")

_P3_NOISE_KW = (
    "晨会纪要",
    "晨会集萃",
    "早报",
    "晨报",
    "每日速递",
    "日评",
    "早参",
    "简评",
    "金股组合",
)
_P0_DEEP_KW = (
    "深度报告",
    "深度研究",
    "专题报告",
    "专题研究",
    "金工",
    "量化",
    "因子",
    "框架",
    "周期",
    "白皮书",
    "首次覆盖",
    "首次报告",
    "策略深度",
    "宏观专题",
    "系列",
)
_P1_SECTOR_KW = ("行业深度", "公司深度", "深度", "专题", "季报", "年报", "中报", "半年报", "调研")
_P2_TRACKING_KW = ("周报", "双周报", "月报", "点评", "快评", "跟踪", "观察", "动态")


@dataclass(frozen=True)
class PdfExtractionResult:
    """Structured result of local zero-cloud PDF extraction for 00-intake/."""

    source_path: str
    source_sha256: str
    doc_id: str
    atom_id: str
    title: str
    broker: str
    publish_date: str
    page_count: int
    char_count: int
    chars_per_page: float
    is_scanned: bool
    engine_used: str
    status: Literal["ok", "scanned_low_text", "failed"]
    error: str = ""
    markdown_path: str = ""
    tables_dir: str = ""
    charts_dir: str = ""
    table_paths: tuple[str, ...] = ()
    chart_paths: tuple[str, ...] = ()
    provenance_card_path: str = ""
    value_tier: ValueTier = "P2_tracking_brief"
    report_type: str = "tracking"
    sw1: str = ""
    detected_codes: tuple[str, ...] = ()
    extra_warnings: tuple[str, ...] = field(default_factory=tuple)


def compute_file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with path.open("rb") as handle:
        while True:
            chunk = handle.read(1024 * 1024)
            if not chunk:
                break
            hasher.update(chunk)
    return hasher.hexdigest()


def clean_extracted_text(raw: str) -> str:
    """Normalize extracted PDF text (preserving semantic lines while stripping noise)."""
    if not raw:
        return ""
    text = raw.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text)
    cleaned_lines: list[str] = []
    for line in text.splitlines():
        stripped = re.sub(r"[ \t]+", " ", line).strip()
        if not stripped:
            if cleaned_lines and cleaned_lines[-1] != "":
                cleaned_lines.append("")
            continue
        # Drop pure isolated page number lines like "- 3 -" or "12 / 30"
        if re.fullmatch(r"[-—\s]*\d+(?:\s*/\s*\d+)?[-—\s]*", stripped):
            continue
        cleaned_lines.append(stripped)
    return "\n".join(cleaned_lines).strip()


def infer_publish_date(title: str, text_head: str, fallback: str = "") -> str:
    for candidate in (fallback, title, text_head[:1200]):
        if not candidate:
            continue
        m = _DATE_RE.search(candidate)
        if m:
            raw = m.group(1)
            nums = re.findall(r"\d+", raw)
            if len(nums) >= 3:
                return f"{int(nums[0]):04d}-{int(nums[1]):02d}-{int(nums[2]):02d}"
        m2 = _SHORT_DATE_RE.search(candidate)
        if m2:
            return f"20{m2.group(1)}-{m2.group(2)}-{m2.group(3)}"
    return ""


def classify_pdf_value_tier(
    title: str,
    text_preview: str,
    page_count: int,
    is_scanned: bool,
) -> tuple[ValueTier, str]:
    """Deterministic L0 value grading queue: filter morning noise, prioritize deep/quant/cycle."""
    if is_scanned:
        return "P3_morning_noise", "scanned_ocr_needed"
    combined = f"{title} {text_preview[:600]}"
    if any(kw in title for kw in _P3_NOISE_KW):
        return "P3_morning_noise", "morning_brief"
    if page_count >= 15 or (page_count >= 8 and any(kw in combined for kw in _P0_DEEP_KW)):
        return "P0_deep_framework", "deep_framework"
    if any(kw in title for kw in _P0_DEEP_KW):
        return "P0_deep_framework", "deep_framework"
    if page_count >= 8 or any(kw in title for kw in _P1_SECTOR_KW):
        return "P1_sector_company", "sector_or_company_analysis"
    if any(kw in title for kw in _P2_TRACKING_KW):
        return "P2_tracking_brief", "tracking_brief"
    if page_count <= 3:
        return "P3_morning_noise", "short_note"
    return "P2_tracking_brief", "general_report"


def _write_clean_table_csv(rows: list[list[Any]], target_csv: Path) -> bool:
    normalized_rows: list[list[str]] = []
    for row in rows:
        if not row:
            continue
        cleaned = [re.sub(r"\s+", " ", str(cell or "")).strip() for cell in row]
        if any(cleaned):
            normalized_rows.append(cleaned)
    if len(normalized_rows) < 2:
        return False
    col_count = max(len(r) for r in normalized_rows)
    if col_count < 2:
        return False
    target_csv.parent.mkdir(parents=True, exist_ok=True)
    with target_csv.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        for row in normalized_rows:
            padded = row + [""] * (col_count - len(row))
            writer.writerow(padded)
    return True


def _run_local_mineru_cli(
    pdf_path: Path,
    out_dir: Path,
    *,
    mineru_bin: Path = DEFAULT_LOCAL_MINERU_BIN,
    timeout_seconds: int = 300,
) -> Path:
    """Invoke local-only MinerU CLI (never calls cloud mineru.net API)."""
    if not mineru_bin.is_file():
        raise FileNotFoundError(f"local_mineru_cli_missing:{mineru_bin}")
    out_dir.mkdir(parents=True, exist_ok=True)
    proc = subprocess.run(
        [str(mineru_bin), "-p", str(pdf_path), "-o", str(out_dir)],
        capture_output=True,
        text=True,
        timeout=timeout_seconds,
        check=False,
    )
    if proc.returncode != 0:
        raise RuntimeError(f"local_mineru_cli_failed:rc={proc.returncode}:{proc.stderr[:400]}")
    md_files = sorted(out_dir.rglob("*.md"))
    if not md_files:
        raise RuntimeError("local_mineru_cli_no_markdown_output")
    return md_files[0]


def extract_pdf_local(
    pdf_path: Path,
    derived_dir: Path,
    *,
    max_table_pages: int = 24,
    max_charts: int = 6,
    render_dpi: int = 120,
    max_vector_objects: int = MAX_VECTOR_OBJECTS_FOR_TABLES,
    page_timeout_seconds: int = DEFAULT_PAGE_TIMEOUT_SECONDS,
    pdfplumber_budget_seconds: float = DEFAULT_PDFPLUMBER_BUDGET_SECONDS,
    engine: PdfEngine = "auto_l0",
    mineru_bin: Path = DEFAULT_LOCAL_MINERU_BIN,
    broker: str = "",
    title: str = "",
    publish_date: str = "",
    source_sha256: str = "",
) -> PdfExtractionResult:
    """Extract clean Markdown, structured CSV tables, and chart PNG crops strictly locally (0 Token).

    Read-only on `pdf_path`; never copies raw PDF into the wiki directory.
    """
    if not pdf_path.is_file():
        raise FileNotFoundError(f"pdf_source_missing:{pdf_path}")

    verify_workdisk_volume_uuid(derived_dir)
    sha = source_sha256.strip() or compute_file_sha256(pdf_path)
    doc_id = f"src_{sha[:16]}"
    resolved_title = title.strip() or pdf_path.stem
    resolved_broker = broker.strip() or pdf_path.parent.name
    atom_id = compute_atom_id(
        source_id=doc_id,
        claim=resolved_title,
        event_date=publish_date,
        target_hint=resolved_broker,
    )

    if engine == "mineru_cli":
        try:
            md_file = _run_local_mineru_cli(pdf_path, derived_dir, mineru_bin=mineru_bin)
            text = clean_extracted_text(md_file.read_text(encoding="utf-8", errors="replace"))
            classified = classify_research_text(f"{resolved_title}\n{text[:3000]}")
            pub = infer_publish_date(resolved_title, text, publish_date)
            tier, rtype = classify_pdf_value_tier(resolved_title, text, 1, len(text) < 200)
            return PdfExtractionResult(
                source_path=str(pdf_path),
                source_sha256=sha,
                doc_id=doc_id,
                atom_id=atom_id,
                title=resolved_title,
                broker=resolved_broker,
                publish_date=pub,
                page_count=1,
                char_count=len(text),
                chars_per_page=float(len(text)),
                is_scanned=len(text) < 200,
                engine_used="mineru_cli_local",
                status="scanned_low_text" if len(text) < 200 else "ok",
                markdown_path=str(md_file),
                value_tier=tier,
                report_type=rtype,
                sw1=classified.industries[0] if classified.industries else "",
                detected_codes=tuple(classified.detected_codes),
            )
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            log.warning("mineru_cli_extraction_failed", pdf=str(pdf_path), error=str(exc))
            return PdfExtractionResult(
                source_path=str(pdf_path),
                source_sha256=sha,
                doc_id=doc_id,
                atom_id=atom_id,
                title=resolved_title,
                broker=resolved_broker,
                publish_date=publish_date,
                page_count=0,
                char_count=0,
                chars_per_page=0.0,
                is_scanned=False,
                engine_used="mineru_cli_local",
                status="failed",
                error=str(exc),
            )

    try:
        import pypdfium2
    except ImportError as exc:
        raise RuntimeError(f"pypdfium2_not_available:{exc}") from exc

    derived_dir.mkdir(parents=True, exist_ok=True)
    tables_dir = derived_dir / "tables"
    charts_dir = derived_dir / "charts"
    warnings_list: list[str] = []

    page_texts: list[str] = []
    page_count = 0
    try:
        pdf_doc = pypdfium2.PdfDocument(str(pdf_path))
        page_count = len(pdf_doc)
        for idx in range(page_count):
            page = pdf_doc[idx]
            textpage = page.get_textpage()
            raw_page_text = textpage.get_text_range()
            textpage.close()
            page.close()
            page_texts.append(clean_extracted_text(raw_page_text))
        pdf_doc.close()
    except (OSError, RuntimeError, ValueError) as exc:
        log.warning("pdf_pypdfium2_failed", pdf=str(pdf_path), error=str(exc))
        return PdfExtractionResult(
            source_path=str(pdf_path),
            source_sha256=sha,
            doc_id=doc_id,
            atom_id=atom_id,
            title=resolved_title,
            broker=resolved_broker,
            publish_date=publish_date,
            page_count=0,
            char_count=0,
            chars_per_page=0.0,
            is_scanned=False,
            engine_used="pypdfium2",
            status="failed",
            error=f"pypdfium2_error:{exc}",
        )

    full_text = "\n\n".join(t for t in page_texts if t)
    char_count = len(full_text)
    chars_per_page = round(char_count / max(page_count, 1), 1)
    is_scanned = (char_count < 200) and (chars_per_page < 50.0)

    table_paths: list[str] = []
    chart_paths: list[str] = []
    engine_used = "pypdfium2"

    # Table CSV + Chart PNG extraction via pdfplumber + pypdfium2 raster crop
    if engine == "auto_l0" and not is_scanned:
        try:
            import pdfplumber
        except ImportError:
            warnings_list.append("pdfplumber_unavailable_text_only")
        else:
            try:
                from pdfplumber.utils.exceptions import PdfminerException
            except ImportError:
                PdfminerException = RuntimeError  # type: ignore[assignment,misc]
            try:
                engine_used = "pypdfium2+pdfplumber"
                scale = render_dpi / 72.0
                plumber_started = time.perf_counter()
                render_doc = pypdfium2.PdfDocument(str(pdf_path))
                try:
                    with pdfplumber.open(str(pdf_path)) as plumber_pdf:
                        scan_limit = min(page_count, max_table_pages)
                        for page_idx in range(scan_limit):
                            if (time.perf_counter() - plumber_started) >= pdfplumber_budget_seconds:
                                warnings_list.append(
                                    f"pdfplumber_budget_exceeded_at_page_{page_idx + 1}"
                                )
                                break
                            page_no = page_idx + 1
                            try:
                                with _page_alarm_timeout(page_timeout_seconds):
                                    pl_page = plumber_pdf.pages[page_idx]
                                    pw = float(pl_page.width or 1.0)
                                    ph = float(pl_page.height or 1.0)
                                    rects = pl_page.rects
                                    lines = pl_page.lines
                                    curves = getattr(pl_page, "curves", ())
                                    vector_count = len(rects) + len(lines) + len(curves)

                                    # 1) Structured tables -> CSV (skip high-density vector art pages)
                                    if vector_count > max_vector_objects:
                                        warnings_list.append(
                                            f"page_{page_no}_high_vector_density_table_skipped:{vector_count}"
                                        )
                                    elif rects or lines:
                                        try:
                                            extracted = pl_page.extract_tables() or []
                                        except (ValueError, TypeError, RuntimeError):
                                            extracted = []
                                        for t_counter, tbl in enumerate(extracted, start=1):
                                            csv_path = (
                                                tables_dir
                                                / f"page_{page_no:03d}_table_{t_counter:02d}.csv"
                                            )
                                            if _write_clean_table_csv(tbl, csv_path):
                                                table_paths.append(str(csv_path))

                                    # 2) Chart / figure crops -> PNG (bounded by max_charts)
                                    candidate_boxes: list[tuple[float, float, float, float]] = []
                                    if len(chart_paths) < max_charts:
                                        for im in pl_page.images:
                                            im_w = float(im.get("width") or 0.0)
                                            im_h = float(im.get("height") or 0.0)
                                            if im_w < 140 or im_h < 90:
                                                continue
                                            if im_w > pw * 0.96 and im_h > ph * 0.92:
                                                continue
                                            aspect = im_w / max(im_h, 1.0)
                                            if not (0.25 <= aspect <= 4.5):
                                                continue
                                            x0 = max(0.0, float(im.get("x0", 0.0)))
                                            top = max(0.0, float(im.get("top", 0.0)))
                                            x1 = min(pw, float(im.get("x1", pw)))
                                            bottom = min(ph, float(im.get("bottom", ph)))
                                            if (x1 - x0) >= 140 and (bottom - top) >= 90:
                                                candidate_boxes.append((x0, top, x1, bottom))

                                        if (
                                            not candidate_boxes
                                            and page_idx < len(page_texts)
                                            and _CHART_CAPTION_RE.search(page_texts[page_idx])
                                            and vector_count >= 18
                                        ):
                                            candidate_boxes.append(
                                                (pw * 0.05, ph * 0.12, pw * 0.95, ph * 0.85)
                                            )
                            except (_PageExtractTimeoutError, PdfminerException) as exc:
                                warnings_list.append(
                                    f"page_{page_no}_pdfplumber_degraded:{type(exc).__name__}"
                                )
                                if (
                                    len(chart_paths) < max_charts
                                    and page_idx < len(page_texts)
                                    and _CHART_CAPTION_RE.search(page_texts[page_idx])
                                ):
                                    pdf_page_obj = render_doc[page_idx]
                                    try:
                                        bitmap = pdf_page_obj.render(scale=scale)
                                        pil_img = bitmap.to_pil()
                                        img_w, img_h = pil_img.size
                                        cropped = pil_img.crop(
                                            (
                                                int(img_w * 0.05),
                                                int(img_h * 0.12),
                                                int(img_w * 0.95),
                                                int(img_h * 0.85),
                                            )
                                        )
                                        charts_dir.mkdir(parents=True, exist_ok=True)
                                        png_path = charts_dir / f"page_{page_no:03d}_chart_01.png"
                                        cropped.save(png_path, format="PNG", optimize=True)
                                        chart_paths.append(str(png_path))
                                    finally:
                                        pdf_page_obj.close()
                                if isinstance(exc, _PageExtractTimeoutError):
                                    break
                                continue

                            if candidate_boxes and len(chart_paths) < max_charts:
                                pdf_page_obj = render_doc[page_idx]
                                try:
                                    bitmap = pdf_page_obj.render(scale=scale)
                                    pil_img = bitmap.to_pil()
                                    img_w, img_h = pil_img.size
                                    c_idx = 0
                                    for x0, top, x1, bottom in candidate_boxes:
                                        if len(chart_paths) >= max_charts:
                                            break
                                        c_idx += 1
                                        left_px = max(0, int(x0 * scale))
                                        top_px = max(0, int(top * scale))
                                        right_px = min(img_w, int(x1 * scale))
                                        bot_px = min(img_h, int(bottom * scale))
                                        if (right_px - left_px) < 120 or (bot_px - top_px) < 80:
                                            continue
                                        cropped = pil_img.crop((left_px, top_px, right_px, bot_px))
                                        charts_dir.mkdir(parents=True, exist_ok=True)
                                        png_path = (
                                            charts_dir / f"page_{page_no:03d}_chart_{c_idx:02d}.png"
                                        )
                                        cropped.save(png_path, format="PNG", optimize=True)
                                        chart_paths.append(str(png_path))
                                finally:
                                    pdf_page_obj.close()
                finally:
                    render_doc.close()
            except (
                OSError,
                RuntimeError,
                ValueError,
                TypeError,
                PdfminerException,
                _PageExtractTimeoutError,
            ) as exc:
                warnings_list.append(f"pdfplumber_partial_error:{exc}")

    pub_date = infer_publish_date(resolved_title, full_text, publish_date)
    classified = classify_research_text(f"{resolved_title}\n{full_text[:3000]}")
    sw1 = classified.industries[0] if classified.industries else ""
    value_tier, report_type = classify_pdf_value_tier(
        resolved_title, full_text, page_count, is_scanned
    )

    md_path = derived_dir / "content.md"
    md_lines = [
        f"# {resolved_title}",
        "",
        f"- **doc_id**: `{doc_id}` | **atom_id**: `{atom_id}`",
        f"- **券商**: {resolved_broker} | **日期**: {pub_date or 'unknown'} | **申万一级**: {sw1 or '未分类'}",
        f"- **价值分级**: `{value_tier}` (`{report_type}`) | **页数**: {page_count} | **字符数**: {char_count}",
        f"- **只读原件**: `{pdf_path}` | **SHA-256**: `{sha}`",
        f"- **抽取统计**: 表格 `{len(table_paths)}` 张 · 图表切图 `{len(chart_paths)}` 张",
        "",
    ]
    if is_scanned:
        md_lines.append("> [!WARNING] 疑似扫描件/低文本密度 PDF（需本地 MinerU OCR 队列复核）。\n")
    for idx, page_txt in enumerate(page_texts, start=1):
        if page_txt:
            md_lines.append(f"## Page {idx}")
            md_lines.append("")
            md_lines.append(page_txt)
            md_lines.append("")
    if table_paths:
        md_lines.append("## 提取表格清单 (CSV)")
        for tp in table_paths:
            md_lines.append(f"- `{Path(tp).name}`")
        md_lines.append("")
    if chart_paths:
        md_lines.append("## 提取图表清单 (PNG)")
        for cp in chart_paths:
            md_lines.append(f"- `{Path(cp).name}`")
        md_lines.append("")
    md_path.write_text("\n".join(md_lines), encoding="utf-8")

    return PdfExtractionResult(
        source_path=str(pdf_path),
        source_sha256=sha,
        doc_id=doc_id,
        atom_id=atom_id,
        title=resolved_title,
        broker=resolved_broker,
        publish_date=pub_date,
        page_count=page_count,
        char_count=char_count,
        chars_per_page=chars_per_page,
        is_scanned=is_scanned,
        engine_used=engine_used,
        status="scanned_low_text" if is_scanned else "ok",
        markdown_path=str(md_path),
        tables_dir=str(tables_dir) if table_paths else "",
        charts_dir=str(charts_dir) if chart_paths else "",
        table_paths=tuple(table_paths),
        chart_paths=tuple(chart_paths),
        value_tier=value_tier,
        report_type=report_type,
        sw1=sw1,
        detected_codes=tuple(classified.detected_codes),
        extra_warnings=tuple(warnings_list),
    )


def write_pdf_provenance_card(
    vault_root: Path,
    result: PdfExtractionResult,
    *,
    duplicate_paths: list[str] | None = None,
    extra_meta: dict[str, Any] | None = None,
) -> Path:
    """Emit a lightweight 00-intake/sources/ provenance card referencing read-only PDF source."""
    verify_workdisk_volume_uuid(vault_root)
    sources_dir = vault_root / "00-intake" / "sources"
    sources_dir.mkdir(parents=True, exist_ok=True)
    card_path = sources_dir / f"{result.doc_id}.md"

    dups = list(duplicate_paths or [])
    meta: dict[str, Any] = {
        "id": result.doc_id,
        "atom_id": result.atom_id,
        "title": result.title,
        "domain": "00-intake",
        "node_type": "source",
        "source_tier": "broker_report",
        "source_sha256": result.source_sha256,
        "source_path": result.source_path,
        "broker": result.broker,
        "publish_date": result.publish_date,
        "report_type": result.report_type,
        "value_tier": result.value_tier,
        "sw1": result.sw1,
        "sw2": "",
        "themes": [],
        "entities": list(result.detected_codes),
        "page_count": result.page_count,
        "char_count": result.char_count,
        "table_count": len(result.table_paths),
        "chart_count": len(result.chart_paths),
        "is_scanned": result.is_scanned,
        "extraction_status": result.status,
        "engine_used": result.engine_used,
        "derived_md_path": result.markdown_path,
        "duplicate_count": len(dups),
        "updated_at": utc_now_iso(),
    }
    if extra_meta:
        for k, v in extra_meta.items():
            if k not in meta and v is not None:
                meta[k] = v

    snippet = ""
    if result.markdown_path and Path(result.markdown_path).is_file():
        md_text = Path(result.markdown_path).read_text(encoding="utf-8", errors="replace")
        body_part = md_text.split("## Page 1", 1)[-1] if "## Page 1" in md_text else md_text
        snippet = re.sub(r"\s+", " ", body_part).strip()[:400]

    body_lines = [
        f"# 研报溯源卡：{result.title}",
        "",
        f"- **券商**: {result.broker} | **发布日期**: {result.publish_date or '未知'} | **申万一级**: {result.sw1 or '待分类'}",
        f"- **价值分级**: `{result.value_tier}` (`{result.report_type}`) | **状态**: `{result.status}`",
        f"- **体量与抽取**: `{result.page_count}` 页 · `{result.char_count}` 字 · 表格 `{len(result.table_paths)}` 张 · 图表 `{len(result.chart_paths)}` 张",
        f"- **只读原件路径**: `{result.source_path}`",
        f"- **去重指纹 (SHA-256)**: `{result.source_sha256}` | **原子 ID**: `{result.atom_id}`",
        f"- **衍生 Markdown**: `{result.markdown_path}`",
    ]
    if dups:
        body_lines.append(
            f"- **已折叠重复副本 ({len(dups)})**: " + "; ".join(f"`{p}`" for p in dups[:5])
        )
    if result.error:
        body_lines.append(f"- **错误原因**: `{result.error}`")
    if snippet:
        body_lines.extend(["", "## 正文首段摘要（L0 自动截取）", "", snippet])
    body_lines.append("")

    card_path.write_text(dump_frontmatter(meta) + "\n" + "\n".join(body_lines), encoding="utf-8")
    return card_path
