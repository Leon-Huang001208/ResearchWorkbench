"""High-fidelity PDF and paginated image preview via headless LibreOffice (soffice) + pdftoppm."""

from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import threading
import time
from contextlib import suppress
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.responses import FileResponse

from core.observability import get_logger

from . import editor as report_editor
from .models import WorkflowError

log = get_logger(__name__)

_RENDER_LOCK = threading.Lock()
_SOFFICE_CANDIDATES = (
    "/opt/homebrew/bin/soffice",
    "/Applications/LibreOffice.app/Contents/MacOS/soffice",
    "/usr/local/bin/soffice",
    "/usr/bin/soffice",
)
_PDFTOPPM_CANDIDATES = (
    "/opt/homebrew/bin/pdftoppm",
    "/usr/local/bin/pdftoppm",
    "/usr/bin/pdftoppm",
)


def find_soffice() -> str | None:
    found = shutil.which("soffice")
    if found:
        return found
    for path in _SOFFICE_CANDIDATES:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def find_pdftoppm() -> str | None:
    found = shutil.which("pdftoppm")
    if found:
        return found
    for path in _PDFTOPPM_CANDIDATES:
        if os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def _cache_dir(manager, run_id: str, filename: str, revision: str) -> Path:
    safe_stem = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in Path(filename).name)[
        :64
    ]
    return manager.catalog.run_path(run_id) / "preview_cache" / f"{safe_stem}-{revision[:16]}"


def _list_pages(cache_dir: Path) -> list[Path]:
    if not cache_dir.is_dir():
        return []
    pages = sorted(
        cache_dir.glob("page-*.png"),
        key=lambda p: int(p.stem.rsplit("-", 1)[-1]) if p.stem.rsplit("-", 1)[-1].isdigit() else 0,
    )
    return pages


def preview_status(run_id: str, filename: str, request: Request) -> dict[str, Any]:
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        row = report_editor._run(manager, run_id)
        raw = report_editor._current(manager, row, filename)
        revision = report_editor._digest(raw)
    soffice = find_soffice()
    pdftoppm = find_pdftoppm()
    cdir = _cache_dir(manager, run_id, filename, revision)
    pdf_path = cdir / "preview.pdf"
    pages = _list_pages(cdir)
    return {
        "available": bool(soffice),
        "converter": "libreoffice" if soffice else None,
        "soffice_path": soffice or "",
        "pdftoppm_available": bool(pdftoppm),
        "revision": revision,
        "filename": filename,
        "pdf_ready": pdf_path.is_file(),
        "page_count": len(pages),
    }


def render_preview(
    run_id: str, filename: str, request: Request, force: bool = False
) -> dict[str, Any]:
    soffice = find_soffice()
    if not soffice:
        raise WorkflowError(
            "本机未安装 LibreOffice（soffice），暂无法在网页内渲染成品 PDF 预览；可改用原生 Word 打开",
            "preview_converter_unavailable",
            503,
        )
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        row = report_editor._run(manager, run_id)
        raw = report_editor._current(manager, row, filename)
        revision = report_editor._digest(raw)

    cdir = _cache_dir(manager, run_id, filename, revision)
    pdf_path = cdir / "preview.pdf"
    pdftoppm = find_pdftoppm()

    with _RENDER_LOCK:
        if not force and pdf_path.is_file() and (not pdftoppm or _list_pages(cdir)):
            pages = _list_pages(cdir)
            return {
                "available": True,
                "converter": "libreoffice",
                "pdftoppm_available": bool(pdftoppm),
                "revision": revision,
                "filename": filename,
                "pdf_ready": True,
                "page_count": len(pages),
                "cached": True,
                "duration_ms": 0,
            }

        started = time.perf_counter()
        cdir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="rwb-lo-preview-") as tmpdir:
            tmp_path = Path(tmpdir)
            profile_dir = tmp_path / "profile"
            profile_dir.mkdir(parents=True, exist_ok=True)
            suffix = Path(filename).suffix.lower() or ".docx"
            src_file = tmp_path / f"source{suffix}"
            src_file.write_bytes(raw)
            out_dir = tmp_path / "out"
            out_dir.mkdir(parents=True, exist_ok=True)

            cmd = [
                soffice,
                "--headless",
                "--nologo",
                "--nodefault",
                "--nofirststartwizard",
                f"-env:UserInstallation={profile_dir.as_uri()}",
                "--convert-to",
                "pdf",
                "--outdir",
                str(out_dir),
                str(src_file),
            ]
            try:
                proc = subprocess.run(
                    cmd,
                    check=False,
                    capture_output=True,
                    text=True,
                    timeout=90,
                    shell=False,
                )
            except subprocess.TimeoutExpired as exc:
                log.warning("report_preview_render_timeout", run_id=run_id, doc_name=filename)
                raise WorkflowError(
                    "PDF 渲染超时，请稍后重试或用原生 Office 打开", "preview_timeout", 504
                ) from exc
            except OSError as exc:
                raise WorkflowError(f"启动 LibreOffice 失败：{exc}", "preview_failed", 500) from exc

            generated_pdf = out_dir / "source.pdf"
            if proc.returncode != 0 or not generated_pdf.is_file():
                err = (proc.stderr or proc.stdout or "").strip()[:300]
                log.warning(
                    "report_preview_render_failed", run_id=run_id, code=proc.returncode, err=err
                )
                raise WorkflowError(
                    f"LibreOffice 转换 PDF 失败：{err or '未知错误'}",
                    "preview_failed",
                    500,
                )

            # Clear old pages on force rebuild
            for old in cdir.glob("page-*.png"):
                with suppress(OSError):
                    old.unlink()
            shutil.copy2(generated_pdf, pdf_path)

            if pdftoppm:
                try:
                    ppm = subprocess.run(
                        [pdftoppm, "-png", "-r", "144", str(pdf_path), str(cdir / "page")],
                        check=False,
                        capture_output=True,
                        text=True,
                        timeout=60,
                        shell=False,
                    )
                    if ppm.returncode != 0:
                        log.warning(
                            "report_preview_pdftoppm_failed",
                            run_id=run_id,
                            err=(ppm.stderr or "")[:200],
                        )
                except (OSError, subprocess.SubprocessError) as exc:
                    log.warning(
                        "report_preview_pdftoppm_error", run_id=run_id, error=type(exc).__name__
                    )

        pages = _list_pages(cdir)
        duration_ms = int((time.perf_counter() - started) * 1000)
        log.info(
            "report_preview_rendered",
            run_id=run_id,
            doc_name=filename,
            pages=len(pages),
            duration_ms=duration_ms,
        )
        return {
            "available": True,
            "converter": "libreoffice",
            "pdftoppm_available": bool(pdftoppm),
            "revision": revision,
            "filename": filename,
            "pdf_ready": pdf_path.is_file(),
            "page_count": len(pages),
            "cached": False,
            "duration_ms": duration_ms,
        }


def preview_pdf_response(
    run_id: str, filename: str, request: Request, download: bool = False
) -> FileResponse:
    info = render_preview(run_id, filename, request, force=False)
    manager = request.app.state.research.report_workflows
    cdir = _cache_dir(manager, run_id, filename, info["revision"])
    pdf_path = cdir / "preview.pdf"
    if not pdf_path.is_file():
        raise WorkflowError("PDF 预览文件不存在", "preview_not_found", 404)
    pdf_name = f"{Path(filename).stem}.pdf"
    return FileResponse(
        pdf_path,
        media_type="application/pdf",
        filename=pdf_name,
        content_disposition_type="attachment" if download else "inline",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
    )


def preview_page_response(
    run_id: str, filename: str, page_no: int, request: Request
) -> FileResponse:
    if page_no < 1:
        raise WorkflowError("页码无效", "invalid_page_number", 422)
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        row = report_editor._run(manager, run_id)
        raw = report_editor._current(manager, row, filename)
        revision = report_editor._digest(raw)
    cdir = _cache_dir(manager, run_id, filename, revision)
    pages = _list_pages(cdir)
    if not pages:
        render_preview(run_id, filename, request, force=False)
        pages = _list_pages(cdir)
    if page_no > len(pages):
        raise WorkflowError("请求的预览页码超出总页数", "page_not_found", 404)
    return FileResponse(
        pages[page_no - 1],
        media_type="image/png",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": "no-store"},
    )
