"""One-click ZIP deliverable bundle packager for FinGPT exporters."""

from __future__ import annotations

import io
import json
import re
import zipfile
from pathlib import PurePosixPath
from typing import Any

from ..events import HarnessRuntimeError
from .models import ExportContext, ZipFormat, _facade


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
    ex = _facade()
    chosen: list[ZipFormat] = list(dict.fromkeys(zip_formats or ["md", "docx", "pdf"]))
    slug = ex._safe_slug(ctx.title, fallback="fingpt-report")
    entries: list[tuple[str, bytes]] = []
    embedded_chart_count = len(ctx.charts)

    if "md" in chosen:
        entries.append((f"report/{slug}.md", ex.render_report_markdown(ctx)))
    if "docx" in chosen:
        docx_bytes, _ = ex.render_report_docx(ctx)
        entries.append((f"report/{slug}.docx", docx_bytes))
    if "pdf" in chosen:
        pdf_bytes, _ = ex.render_report_pdf(ctx)
        entries.append((f"report/{slug}.pdf", pdf_bytes))

    used_chart_names: set[str] = set()
    chart_manifest: list[dict[str, Any]] = []
    for chart in ctx.charts:
        base_stem = ex._safe_slug(PurePosixPath(chart.filename).stem, fallback="chart", max_len=56)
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

    if len(entries) > ex.MAX_ZIP_ENTRIES:
        raise HarnessRuntimeError("成果包文件数量超过上限", "export_zip_limit", 413)
    total_bytes = sum(len(payload) for _, payload in entries)
    if total_bytes > ex.MAX_ZIP_UNCOMPRESSED_BYTES:
        raise HarnessRuntimeError("成果包总大小超过 100 MB 上限", "export_zip_limit", 413)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for member_name, payload in entries:
            safe_member = ex._validate_zip_member(member_name)
            zf.writestr(safe_member, payload)
    return buf.getvalue(), embedded_chart_count
