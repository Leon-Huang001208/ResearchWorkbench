"""Structured safe file preview for session workspace files (image, CSV/XLSX table, text/code, PDF)."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from core.observability import get_logger

from .chart_spec import CHART_SPEC_MAX_BYTES, is_chart_spec_path
from .spreadsheet_preview import (
    ABSOLUTE_TABLE_MAX_COLS,
    ABSOLUTE_TABLE_MAX_ROWS,
    DEFAULT_TABLE_MAX_COLS,
    DEFAULT_TABLE_MAX_ROWS,
    MAX_CSV_READ_BYTES,
    MAX_XLSX_ZIP_BYTES,
    clamp_table_bounds,
    preview_csv_spreadsheet,
    preview_xlsx_spreadsheet,
)
from .workspace import (
    IMAGE_PREVIEW_EXTENSIONS,
    MAX_PREVIEW_BYTES,
    SessionWorkspace,
    _guess_mime,
)

log = get_logger(__name__)

TEXT_EXTENSIONS = frozenset(
    {
        ".md",
        ".markdown",
        ".txt",
        ".py",
        ".json",
        ".yaml",
        ".yml",
        ".toml",
        ".sql",
        ".html",
        ".htm",
        ".js",
        ".ts",
        ".tsx",
        ".jsx",
        ".mjs",
        ".css",
        ".sh",
        ".log",
        ".xml",
    }
)
TABLE_CSV_EXTENSIONS = frozenset({".csv", ".tsv"})
TABLE_XLSX_EXTENSIONS = frozenset({".xlsx", ".xlsm"})

__all__ = [
    "ABSOLUTE_TABLE_MAX_COLS",
    "ABSOLUTE_TABLE_MAX_ROWS",
    "DEFAULT_TABLE_MAX_COLS",
    "DEFAULT_TABLE_MAX_ROWS",
    "MAX_CSV_READ_BYTES",
    "MAX_XLSX_ZIP_BYTES",
    "TABLE_CSV_EXTENSIONS",
    "TABLE_XLSX_EXTENSIONS",
    "TEXT_EXTENSIONS",
    "structured_file_preview",
]


def structured_file_preview(
    workspace: SessionWorkspace,
    rel_path: str,
    *,
    sheet: str | None = None,
    max_rows: int = DEFAULT_TABLE_MAX_ROWS,
    max_cols: int = DEFAULT_TABLE_MAX_COLS,
) -> dict[str, Any]:
    """Return structured JSON preview for a workspace file (image, CSV/XLSX table, text/code, PDF, binary)."""
    bounded_rows, bounded_cols = clamp_table_bounds(max_rows=max_rows, max_cols=max_cols)
    target = workspace.resolve_safe_path(rel_path, must_exist=True)
    info = target.lstat()
    trusted_root = workspace.root.resolve(strict=True)
    rel_posix = target.relative_to(trusted_root).as_posix()
    encoded_path = quote(rel_posix, safe="/")
    base_url = f"/api/research/fingpt-harness/sessions/{workspace.session_id}/files/{encoded_path}"
    ext = target.suffix.lower()

    base: dict[str, Any] = {
        "path": rel_posix,
        "name": target.name,
        "mime_type": _guess_mime(target),
        "size_bytes": max(0, int(info.st_size)),
        "preview_url": base_url,
        "download_url": f"{base_url}?download=1",
    }

    if ext in IMAGE_PREVIEW_EXTENSIONS:
        return {**base, "kind": "image", "truncated": False}

    if ext == ".pdf":
        return {**base, "kind": "pdf", "truncated": False}

    if ext in TABLE_CSV_EXTENSIONS:
        return {
            **base,
            **preview_csv_spreadsheet(
                target,
                max_rows=bounded_rows,
                max_cols=bounded_cols,
            ),
        }

    if ext in TABLE_XLSX_EXTENSIONS:
        return {
            **base,
            **preview_xlsx_spreadsheet(
                target,
                sheet=sheet,
                max_rows=bounded_rows,
                max_cols=bounded_cols,
            ),
        }

    if ext in TEXT_EXTENSIONS:
        byte_limit = CHART_SPEC_MAX_BYTES if is_chart_spec_path(rel_posix) else MAX_PREVIEW_BYTES
        with target.open("rb") as stream:
            raw = stream.read(byte_limit + 1)
        truncated = len(raw) > byte_limit
        text = raw[:byte_limit].decode("utf-8", errors="replace")
        return {
            **base,
            "kind": "text",
            "text": text,
            "truncated": truncated,
        }

    return {**base, "kind": "binary", "truncated": False}
