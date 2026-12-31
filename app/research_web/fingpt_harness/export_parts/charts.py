"""Workspace chart, `.chart.json` fallback rendering, and DataHub CSV collection helpers."""

from __future__ import annotations

import csv
import io
import stat
from pathlib import PurePosixPath
from typing import Any
from urllib.parse import unquote, urlparse

from ...multiuser.collaboration_policy import sanitize_csv_cell
from ..chart_spec import CHART_SPEC_SUFFIX, ChartSpecError
from ..events import HarnessRuntimeError
from ..workspace import SessionWorkspace
from .models import ExportChart, ExportCsvFile, _facade


def _normalize_chart_ref(raw_src: str, session_id: str) -> str | None:
    """Normalize a Markdown image target into a workspace-relative path, or None for external URLs."""
    ex = _facade()
    src = raw_src.strip().strip("<>")
    if not src:
        return None
    parsed = urlparse(src)
    scheme = parsed.scheme.lower()
    if scheme in ex._EXTERNAL_SCHEMES:
        # Never fetch external URLs (prevents SSRF).
        ex.log.debug("fingpt_export_external_image_skipped", session_id=session_id, scheme=scheme)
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
    ex = _facade()
    try:
        # Validate traversal/absolute/symlink first (always raises 403 workspace_path_denied).
        target = ws.resolve_safe_path(rel_path, must_exist=False)
    except HarnessRuntimeError as exc:
        if strict_security and exc.code == "workspace_path_denied":
            raise
        ex.log.warning(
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
    if ext not in ex.ALL_CHART_EXTENSIONS:
        return None
    if info.st_size <= 0 or info.st_size > ex.MAX_CHART_FILE_BYTES:
        ex.log.warning(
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
        with ex.PILImage.open(io.BytesIO(raw_bytes)) as img:
            width, height = img.size
            if width <= 0 or height <= 0 or width * height > ex.MAX_CHART_IMAGE_PIXELS:
                ex.log.warning(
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
        ex.log.warning(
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
    ex = _facade()
    try:
        target = ws.resolve_safe_path(rel_path, must_exist=False)
    except HarnessRuntimeError as exc:
        if strict_security and exc.code == "workspace_path_denied":
            raise
        ex.log.warning(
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
    if info.st_size <= 0 or info.st_size > ex.CHART_SPEC_MAX_BYTES:
        ex.log.warning(
            "fingpt_export_chart_spec_size_skipped",
            session_id=ws.session_id,
            size_bytes=info.st_size,
        )
        return None

    canonical_rel = target.relative_to(ws.root.resolve(strict=True)).as_posix()
    stem = ex._chart_spec_stem(target.name)
    parent_rel = PurePosixPath(canonical_rel).parent.as_posix()
    sibling_png_rel = f"{parent_rel}/{stem}.png" if parent_rel not in {"", "."} else f"{stem}.png"

    parsed_spec: dict[str, Any] | None = None
    try:
        parsed_spec = ex.parse_chart_spec(target.read_bytes())
    except (ChartSpecError, OSError, ValueError) as exc:
        ex.log.warning(
            "fingpt_export_chart_spec_render_failed",
            session_id=ws.session_id,
            error_type=type(exc).__name__,
        )

    # Prefer existing static PNG sibling if already generated by harness.
    existing_png = ex._load_chart_file(
        ws,
        sibling_png_rel,
        caption=caption,
        strict_security=False,
    )
    if existing_png is not None:
        if parsed_spec is not None:
            if not existing_png.footnote:
                existing_png.footnote = str(parsed_spec.get("footnote") or "").strip()
            if not existing_png.source_note:
                existing_png.source_note = str(parsed_spec.get("source_note") or "").strip()
        return existing_png

    if parsed_spec is None:
        return None

    try:
        rendered = ex.render_chart_spec(
            parsed_spec,
            width=ex.CHART_DEFAULT_WIDTH,
            height=ex.CHART_DEFAULT_HEIGHT,
            dpi=ex.CHART_DEFAULT_DPI,
            view_id=parsed_spec.get("default_view"),
        )
    except (ChartSpecError, OSError, ValueError) as exc:
        ex.log.warning(
            "fingpt_export_chart_spec_render_failed",
            session_id=ws.session_id,
            error_type=type(exc).__name__,
        )
        return None

    clean_caption = (
        (caption or "").strip() or rendered.title or stem.replace("_", " ").replace("-", " ")
    )
    return ExportChart(
        rel_path=canonical_rel,
        filename=f"{stem}.png",
        caption=clean_caption,
        ext=".png",
        width=rendered.width,
        height=rendered.height,
        raw_bytes=rendered.png_bytes,
        raster_bytes=rendered.png_bytes,
        media_type="image/png",
        footnote=rendered.footnote,
        source_note=rendered.source_note,
    )


def _collect_charts(
    ws: SessionWorkspace,
    markdown: str,
    *,
    include_charts: bool,
) -> tuple[list[ExportChart], dict[str, ExportChart]]:
    ex = _facade()
    if not include_charts:
        return [], {}
    charts: list[ExportChart] = []
    by_rel: dict[str, ExportChart] = {}

    def _register_chart(chart: ExportChart, *aliases: str) -> None:
        if chart.rel_path not in by_rel and len(charts) < ex.MAX_EXPORT_CHARTS:
            charts.append(chart)
            by_rel[chart.rel_path] = chart
        existing = by_rel.get(chart.rel_path) or chart
        for alias in aliases:
            if alias:
                by_rel[alias] = existing

    # 1. Inspect explicit Markdown image & `.chart.json` link references first (enforce 403 traversal guard).
    inline_refs: list[tuple[str, str]] = [
        (m.group(1), m.group(2)) for m in ex._MD_IMAGE_INLINE_RE.finditer(markdown)
    ]
    inline_refs.extend(
        (m.group(1), m.group(2)) for m in ex._MD_CHART_LINK_INLINE_RE.finditer(markdown)
    )
    for alt_text, raw_src in inline_refs:
        normalized = ex._normalize_chart_ref(raw_src, ws.session_id)
        if normalized is None:
            continue
        if ex.is_chart_spec_path(normalized):
            chart = ex._load_chart_spec_file(ws, normalized, caption=alt_text, strict_security=True)
        else:
            chart = ex._load_chart_file(ws, normalized, caption=alt_text, strict_security=True)
        if chart is None:
            continue
        _register_chart(chart, normalized)

    # 2. Scan workspace artifacts for any generated static charts not explicitly referenced inline.
    artifact_items = ws.list_artifact_files()
    for item in artifact_items:
        if len(charts) >= ex.MAX_EXPORT_CHARTS:
            break
        rel = str(item.get("path") or "")
        ext = PurePosixPath(rel).suffix.lower()
        if ext not in ex.ALL_CHART_EXTENSIONS or rel in by_rel:
            continue
        chart = ex._load_chart_file(ws, rel, strict_security=False)
        if chart is not None:
            _register_chart(chart, rel)

    # 3. Scan workspace artifacts for `*.chart.json` interactive specs lacking a matching static PNG.
    for item in artifact_items:
        if len(charts) >= ex.MAX_EXPORT_CHARTS:
            break
        rel = str(item.get("path") or "")
        if not ex.is_chart_spec_path(rel) or rel in by_rel:
            continue
        chart = ex._load_chart_spec_file(ws, rel, strict_security=False)
        if chart is not None:
            _register_chart(chart, rel)

    return charts, by_rel


def _serialize_rows_to_csv(columns: list[str], rows: list[list[Any]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    if columns:
        writer.writerow([sanitize_csv_cell(col) for col in columns])
    for row in rows:
        writer.writerow([sanitize_csv_cell(cell) for cell in row])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def _extract_tabular_from_source(source: dict[str, Any]) -> bytes | None:
    ex = _facade()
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
            return ex._serialize_rows_to_csv(cols, matrix)
        if isinstance(raw_rows[0], (list, tuple)):
            cols = [str(c) for c in raw_cols] if isinstance(raw_cols, list) else []
            matrix = [list(r) for r in raw_rows if isinstance(r, (list, tuple))]
            return ex._serialize_rows_to_csv(cols, matrix)
    return None


def _collect_datahub_csvs(
    ws: SessionWorkspace,
    sources: list[dict[str, Any]],
    *,
    include_datahub_csv: bool,
) -> list[ExportCsvFile]:
    ex = _facade()
    if not include_datahub_csv:
        return []
    collected: list[ExportCsvFile] = []
    used_names: set[str] = set()

    def _unique_name(base: str) -> str:
        stem = ex._safe_slug(PurePosixPath(base).stem, fallback="dataset", max_len=60)
        candidate = f"{stem}.csv"
        idx = 2
        while candidate in used_names:
            candidate = f"{stem}_{idx}.csv"
            idx += 1
        used_names.add(candidate)
        return candidate

    # 1. Workspace artifact CSV files (created by harness / DataHub extraction scripts).
    for item in ws.list_artifact_files():
        if len(collected) >= ex.MAX_CSV_FILES:
            break
        rel = str(item.get("path") or "")
        if PurePosixPath(rel).suffix.lower() != ".csv":
            continue
        try:
            target = ws.resolve_safe_path(rel, must_exist=True)
            size = target.lstat().st_size
            if size <= 0 or size > ex.MAX_CSV_FILE_BYTES:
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
        if len(collected) >= ex.MAX_CSV_FILES:
            break
        if src.get("source_kind") != "datahub":
            continue
        csv_bytes = ex._extract_tabular_from_source(src)
        if csv_bytes is None or len(csv_bytes) > ex.MAX_CSV_FILE_BYTES:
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


def _fallback_image_notice(blk: dict[str, Any]) -> str:
    ex = _facade()
    alt = str(blk.get("alt") or "").strip()
    raw_src = str(blk.get("raw_src") or "").strip()
    label = alt or ex._chart_spec_stem(PurePosixPath(raw_src).name) if raw_src else alt
    if ex.is_chart_spec_path(raw_src):
        return f"[图表暂不可用：{label or '未命名图表'}]"
    return f"[图片：{label or '未命名图片'}]"
