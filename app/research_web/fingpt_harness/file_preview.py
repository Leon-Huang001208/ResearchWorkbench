"""Structured safe file preview for session workspace files (image, CSV/XLSX table, text/code, PDF)."""

from __future__ import annotations

import csv
import io
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import quote
from xml.etree import ElementTree

from core.observability import get_logger

from .events import HarnessRuntimeError
from .workspace import (
    IMAGE_PREVIEW_EXTENSIONS,
    MAX_PREVIEW_BYTES,
    SessionWorkspace,
    _guess_mime,
)

log = get_logger(__name__)

DEFAULT_TABLE_MAX_ROWS = 200
ABSOLUTE_TABLE_MAX_ROWS = 500
MAX_CSV_READ_BYTES = 8 * 1024 * 1024
MAX_XLSX_ZIP_BYTES = 32 * 1024 * 1024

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


def _cell_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)[:500]


def _decode_csv_bytes(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _preview_csv(target: Path, *, max_rows: int) -> dict[str, Any]:
    with target.open("rb") as stream:
        raw = stream.read(MAX_CSV_READ_BYTES + 1)
    byte_truncated = len(raw) > MAX_CSV_READ_BYTES
    text = _decode_csv_bytes(raw[:MAX_CSV_READ_BYTES])
    delimiter = "\t" if target.suffix.lower() == ".tsv" else ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)

    columns: list[str] = []
    rows: list[list[str]] = []
    total_rows = 0

    for idx, raw_row in enumerate(reader):
        if idx == 0:
            columns = [_cell_str(c) or f"col_{i + 1}" for i, c in enumerate(raw_row)]
            continue
        if not raw_row or all(not str(cell).strip() for cell in raw_row):
            continue
        total_rows += 1
        if len(rows) < max_rows:
            padded = [_cell_str(c) for c in raw_row]
            if len(padded) < len(columns):
                padded.extend([""] * (len(columns) - len(padded)))
            elif len(padded) > len(columns):
                for extra in range(len(columns), len(padded)):
                    columns.append(f"col_{extra + 1}")
            rows.append(padded)

    return {
        "kind": "table",
        "columns": columns,
        "rows": rows,
        "total_rows": total_rows,
        "truncated": byte_truncated or total_rows > len(rows),
        "sheet_names": [],
        "active_sheet": None,
    }


def _preview_xlsx_stdlib(target: Path, *, sheet: str | None, max_rows: int) -> dict[str, Any]:
    """Minimal stdlib XML fallback for .xlsx preview if openpyxl is unavailable."""
    with zipfile.ZipFile(target, "r") as zf:
        total_uncompressed = sum(info.file_size for info in zf.infolist())
        if total_uncompressed > MAX_XLSX_ZIP_BYTES:
            raise HarnessRuntimeError("表格文件过大，暂不支持在线预览", "preview_too_large", 413)
        shared_strings: list[str] = []
        if "xl/sharedStrings.xml" in zf.namelist():
            root = ElementTree.fromstring(zf.read("xl/sharedStrings.xml"))
            for si in root.iter():
                if si.tag.endswith("}si") or si.tag == "si":
                    parts = [
                        t.text or "" for t in si.iter() if t.tag.endswith("}t") or t.tag == "t"
                    ]
                    shared_strings.append("".join(parts))

        sheet_files = sorted(
            name
            for name in zf.namelist()
            if name.startswith("xl/worksheets/sheet") and name.endswith(".xml")
        )
        if not sheet_files:
            return {
                "kind": "table",
                "columns": [],
                "rows": [],
                "total_rows": 0,
                "truncated": False,
                "sheet_names": [],
                "active_sheet": None,
            }
        sheet_names = [Path(name).stem for name in sheet_files]
        active = sheet if sheet in sheet_names else sheet_names[0]
        chosen_file = sheet_files[sheet_names.index(active)]
        ws_root = ElementTree.fromstring(zf.read(chosen_file))

        columns: list[str] = []
        rows: list[list[str]] = []
        total_rows = 0
        for row_el in ws_root.iter():
            if not (row_el.tag.endswith("}row") or row_el.tag == "row"):
                continue
            vals: list[str] = []
            for c_el in row_el:
                if not (c_el.tag.endswith("}c") or c_el.tag == "c"):
                    continue
                ctype = c_el.attrib.get("t", "")
                val_text = ""
                for child in c_el:
                    if child.tag.endswith("}v") or child.tag == "v":
                        val_text = child.text or ""
                        break
                    if child.tag.endswith("}is") or child.tag == "is":
                        val_text = "".join(
                            t.text or ""
                            for t in child.iter()
                            if t.tag.endswith("}t") or t.tag == "t"
                        )
                        break
                if ctype == "s" and val_text.isdigit():
                    idx_s = int(val_text)
                    val_text = shared_strings[idx_s] if 0 <= idx_s < len(shared_strings) else ""
                vals.append(val_text)
            if not vals or all(not v.strip() for v in vals):
                continue
            if not columns:
                columns = [v or f"col_{i + 1}" for i, v in enumerate(vals)]
                continue
            total_rows += 1
            if len(rows) < max_rows:
                padded = vals + [""] * max(0, len(columns) - len(vals))
                rows.append(padded[: max(len(columns), len(padded))])

        return {
            "kind": "table",
            "columns": columns,
            "rows": rows,
            "total_rows": total_rows,
            "truncated": total_rows > len(rows),
            "sheet_names": sheet_names,
            "active_sheet": active,
        }


def _preview_xlsx(target: Path, *, sheet: str | None, max_rows: int) -> dict[str, Any]:
    try:
        import openpyxl  # type: ignore[import-untyped]
    except ImportError:
        return _preview_xlsx_stdlib(target, sheet=sheet, max_rows=max_rows)

    wb = None
    try:
        wb = openpyxl.load_workbook(target, read_only=True, data_only=True)
        sheet_names = list(wb.sheetnames)
        if not sheet_names:
            return {
                "kind": "table",
                "columns": [],
                "rows": [],
                "total_rows": 0,
                "truncated": False,
                "sheet_names": [],
                "active_sheet": None,
            }
        active = sheet if sheet and sheet in sheet_names else sheet_names[0]
        ws = wb[active]
        columns: list[str] = []
        rows: list[list[str]] = []
        total_rows = 0

        for raw_row in ws.iter_rows(values_only=True):
            if raw_row is None:
                continue
            values = [_cell_str(cell) for cell in raw_row]
            if not values or all(not v.strip() for v in values):
                continue
            if not columns:
                # Trim trailing empty header columns
                while values and not values[-1].strip():
                    values.pop()
                columns = [v or f"col_{i + 1}" for i, v in enumerate(values)]
                continue
            total_rows += 1
            if len(rows) < max_rows:
                padded = values[: len(columns)]
                if len(padded) < len(columns):
                    padded.extend([""] * (len(columns) - len(padded)))
                rows.append(padded)

        return {
            "kind": "table",
            "columns": columns,
            "rows": rows,
            "total_rows": total_rows,
            "truncated": total_rows > len(rows),
            "sheet_names": sheet_names,
            "active_sheet": active,
        }
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "fingpt_xlsx_preview_failed",
            filename=target.name,
            error_type=type(exc).__name__,
        )
        return {
            "kind": "binary",
            "truncated": False,
        }
    finally:
        if wb is not None:
            try:
                wb.close()
            except Exception as exc:  # noqa: BLE001
                log.debug("fingpt_xlsx_close_failed", error_type=type(exc).__name__)


def structured_file_preview(
    workspace: SessionWorkspace,
    rel_path: str,
    *,
    sheet: str | None = None,
    max_rows: int = DEFAULT_TABLE_MAX_ROWS,
) -> dict[str, Any]:
    """Return structured JSON preview for a workspace file (image, CSV/XLSX table, text/code, PDF, binary)."""
    bounded_rows = max(1, min(int(max_rows or DEFAULT_TABLE_MAX_ROWS), ABSOLUTE_TABLE_MAX_ROWS))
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
        return {**base, **_preview_csv(target, max_rows=bounded_rows)}

    if ext in TABLE_XLSX_EXTENSIONS:
        return {**base, **_preview_xlsx(target, sheet=sheet, max_rows=bounded_rows)}

    if ext in TEXT_EXTENSIONS:
        with target.open("rb") as stream:
            raw = stream.read(MAX_PREVIEW_BYTES + 1)
        truncated = len(raw) > MAX_PREVIEW_BYTES
        text = raw[:MAX_PREVIEW_BYTES].decode("utf-8", errors="replace")
        return {
            **base,
            "kind": "text",
            "text": text,
            "truncated": truncated,
        }

    return {**base, "kind": "binary", "truncated": False}
