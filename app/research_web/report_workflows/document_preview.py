"""High-fidelity PDF and paginated image preview via headless LibreOffice (soffice) + pdftoppm."""

from __future__ import annotations

import html
import os
import re
import shutil
import subprocess
import sys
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
    return manager.catalog.run_path(run_id) / "preview_cache" / f"{safe_stem}-v2-{revision[:16]}"


def _soffice_env(cache_root: Path) -> dict[str, str]:
    """Ensure headless LibreOffice on macOS resolves system CJK fonts reliably."""
    env = dict(os.environ)
    env.setdefault("LANG", "zh_CN.UTF-8")
    env.setdefault("LC_CTYPE", "zh_CN.UTF-8")
    if sys.platform == "darwin" and not env.get("FONTCONFIG_FILE"):
        fc_dir = cache_root / ".fontconfig"
        fc_dir.mkdir(parents=True, exist_ok=True)
        fc_conf = fc_dir / "fonts.conf"
        fc_cache = fc_dir / "cache"
        fc_cache.mkdir(parents=True, exist_ok=True)
        font_dirs = [
            d
            for d in (
                "/System/Library/Fonts",
                "/System/Library/Fonts/Supplemental",
                "/Library/Fonts",
                str(Path.home() / "Library" / "Fonts"),
            )
            if os.path.isdir(d)
        ]
        if font_dirs:
            dirs_xml = "\n".join(f"  <dir>{html.escape(d)}</dir>" for d in font_dirs)
            conf_text = (
                '<?xml version="1.0"?>\n'
                '<!DOCTYPE fontconfig SYSTEM "fonts.dtd">\n'
                "<fontconfig>\n"
                f"{dirs_xml}\n"
                f"  <cachedir>{html.escape(str(fc_cache))}</cachedir>\n"
                "</fontconfig>\n"
            )
            if not fc_conf.is_file() or fc_conf.read_text(encoding="utf-8") != conf_text:
                fc_conf.write_text(conf_text, encoding="utf-8")
            env["FONTCONFIG_FILE"] = str(fc_conf)
    return env


def _list_pages(cache_dir: Path) -> list[Path]:
    if not cache_dir.is_dir():
        return []
    pages = sorted(
        cache_dir.glob("page-*.png"),
        key=lambda p: int(p.stem.rsplit("-", 1)[-1]) if p.stem.rsplit("-", 1)[-1].isdigit() else 0,
    )
    return pages


def _inline_md(text: str) -> str:
    escaped = html.escape(text)
    escaped = re.sub(r"`([^`]+)`", r"<code>\1</code>", escaped)
    escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"\*([^*]+)\*", r"<em>\1</em>", escaped)
    return escaped


def _markdown_to_html(raw: bytes, title: str) -> str:
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("utf-8", errors="replace")
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    parts: list[str] = []
    idx = 0
    n = len(lines)
    while idx < n:
        line = lines[idx]
        stripped = line.strip()
        if not stripped:
            idx += 1
            continue
        if stripped.startswith("```"):
            code_lines: list[str] = []
            idx += 1
            while idx < n and not lines[idx].strip().startswith("```"):
                code_lines.append(lines[idx])
                idx += 1
            idx += 1
            parts.append(f"<pre><code>{html.escape(chr(10).join(code_lines))}</code></pre>")
            continue
        heading = re.match(r"^(#{1,6})\s+(.+)$", stripped)
        if heading:
            lvl = len(heading.group(1))
            parts.append(f"<h{lvl}>{_inline_md(heading.group(2).strip())}</h{lvl}>")
            idx += 1
            continue
        if re.fullmatch(r"[-*_]{3,}", stripped):
            parts.append("<hr />")
            idx += 1
            continue
        if (
            "|" in stripped
            and idx + 1 < n
            and re.fullmatch(r"[\s|:-]+", lines[idx + 1].strip())
            and "-" in lines[idx + 1]
        ):
            headers = [c.strip() for c in stripped.strip("|").split("|")]
            idx += 2
            rows_html: list[str] = []
            while idx < n and "|" in lines[idx].strip() and lines[idx].strip():
                cols = [c.strip() for c in lines[idx].strip().strip("|").split("|")]
                rows_html.append(
                    "<tr>" + "".join(f"<td>{_inline_md(c)}</td>" for c in cols) + "</tr>"
                )
                idx += 1
            thead = "<tr>" + "".join(f"<th>{_inline_md(h)}</th>" for h in headers) + "</tr>"
            parts.append(
                f"<table><thead>{thead}</thead><tbody>{''.join(rows_html)}</tbody></table>"
            )
            continue
        if stripped.startswith(">"):
            quote_lines: list[str] = []
            while idx < n and lines[idx].strip().startswith(">"):
                quote_lines.append(lines[idx].strip().lstrip(">").strip())
                idx += 1
            parts.append(f"<blockquote>{_inline_md(' '.join(quote_lines))}</blockquote>")
            continue
        if re.match(r"^[-*+]\s+", stripped):
            items_html: list[str] = []
            while idx < n and re.match(r"^[-*+]\s+", lines[idx].strip()):
                item_text = re.sub(r"^[-*+]\s+", "", lines[idx].strip())
                items_html.append(f"<li>{_inline_md(item_text)}</li>")
                idx += 1
            parts.append(f"<ul>{''.join(items_html)}</ul>")
            continue
        if re.match(r"^\d+\.\s+", stripped):
            items_html = []
            while idx < n and re.match(r"^\d+\.\s+", lines[idx].strip()):
                item_text = re.sub(r"^\d+\.\s+", "", lines[idx].strip())
                items_html.append(f"<li>{_inline_md(item_text)}</li>")
                idx += 1
            parts.append(f"<ol>{''.join(items_html)}</ol>")
            continue
        para_lines = [stripped]
        idx += 1
        while (
            idx < n
            and lines[idx].strip()
            and not re.match(r"^(#{1,6}\s+|[-*+]\s+|\d+\.\s+|```|>|[-*_]{3,}$)", lines[idx].strip())
        ):
            para_lines.append(lines[idx].strip())
            idx += 1
        parts.append(f"<p>{'<br />'.join(_inline_md(p) for p in para_lines)}</p>")

    body = "\n".join(parts)
    safe_title = html.escape(title or "研究报告")
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<title>{safe_title}</title>
<style>
@page {{ size: A4; margin: 18mm 20mm; }}
body {{
  font-family: "Hiragino Sans GB", "Heiti SC", "Songti SC", "Arial Unicode MS", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif;
  font-size: 11pt;
  line-height: 1.7;
  color: #1c1917;
}}
h1 {{ font-size: 18pt; margin: 0 0 12pt; border-bottom: 1pt solid #e7e5e4; padding-bottom: 6pt; }}
h2 {{ font-size: 14pt; margin: 16pt 0 8pt; color: #1c1917; }}
h3 {{ font-size: 12pt; margin: 12pt 0 6pt; color: #292524; }}
p {{ margin: 0 0 8pt; }}
ul, ol {{ margin: 4pt 0 10pt 18pt; padding: 0; }}
li {{ margin: 2pt 0; }}
blockquote {{ margin: 8pt 0; padding: 6pt 12pt; border-left: 3pt solid #a8a29e; color: #57534e; background: #fafaf9; }}
table {{ width: 100%; border-collapse: collapse; margin: 10pt 0; font-size: 10pt; }}
th, td {{ border: 0.6pt solid #d6d3d1; padding: 5pt 8pt; text-align: left; }}
th {{ background: #f5f5f4; font-weight: 600; }}
code {{ font-family: monospace; background: #f5f5f4; padding: 1pt 3pt; border-radius: 2pt; }}
pre {{ background: #f5f5f4; padding: 8pt 10pt; border-radius: 4pt; white-space: pre-wrap; font-size: 9.5pt; }}
hr {{ border: none; border-top: 0.6pt solid #e7e5e4; margin: 12pt 0; }}
</style>
</head>
<body>
{body}
</body>
</html>
"""


def preview_status(run_id: str, filename: str, request: Request) -> dict[str, Any]:
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        row = report_editor._run(manager, run_id, auto_attach=True)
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
        row = report_editor._run(manager, run_id, auto_attach=True)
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
            if suffix in {".md", ".markdown"}:
                src_file = tmp_path / "source.html"
                src_file.write_text(_markdown_to_html(raw, Path(filename).stem), encoding="utf-8")
            else:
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
                    env=_soffice_env(tmp_path),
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
        row = report_editor._run(manager, run_id, auto_attach=True)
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
