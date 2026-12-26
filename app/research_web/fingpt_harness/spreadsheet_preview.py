"""Safe styled multi-sheet `.xlsx`/`.xlsm` and `.csv`/`.tsv` preview helpers for FinGPT V3-M4."""

from __future__ import annotations

import csv
import datetime
import io
import math
import re
import zipfile
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

from core.observability import get_logger

from .events import HarnessRuntimeError

log = get_logger(__name__)

DEFAULT_TABLE_MAX_ROWS = 200
ABSOLUTE_TABLE_MAX_ROWS = 500
DEFAULT_TABLE_MAX_COLS = 50
ABSOLUTE_TABLE_MAX_COLS = 100
MAX_CSV_READ_BYTES = 8 * 1024 * 1024
MAX_CSV_RAW_TEXT_BYTES = 128 * 1024
MAX_XLSX_ZIP_BYTES = 32 * 1024 * 1024
MAX_XLSX_CELL_TEXT_LEN = 500
MIN_COL_WIDTH_PX = 72
MAX_COL_WIDTH_PX = 320
DEFAULT_COL_WIDTH_PX = 112
MIN_ROW_HEIGHT_PX = 20
MAX_ROW_HEIGHT_PX = 160

# Standard Office 2013+ fallback theme colors when workbook XML omits explicit clrScheme.
_DEFAULT_OFFICE_THEME_HEX: tuple[str, ...] = (
    "FFFFFF",  # 0: lt1 (background 1)
    "000000",  # 1: dk1 (text 1)
    "E7E6E6",  # 2: lt2 (background 2)
    "44546A",  # 3: dk2 (text 2)
    "4472C4",  # 4: accent1
    "ED7D31",  # 5: accent2
    "A5A5A5",  # 6: accent3
    "FFC000",  # 7: accent4
    "5B9BD5",  # 8: accent5
    "70AD47",  # 9: accent6
    "0563C1",  # 10: hlink
    "954F72",  # 11: folHlink
)

_THEME_SCHEME_ORDER: tuple[str, ...] = (
    "lt1",
    "dk1",
    "lt2",
    "dk2",
    "accent1",
    "accent2",
    "accent3",
    "accent4",
    "accent5",
    "accent6",
    "hlink",
    "folHlink",
)

_HEX6_RE = re.compile(r"^[0-9A-Fa-f]{6}$")
_HEX8_RE = re.compile(r"^[0-9A-Fa-f]{8}$")
_PERCENT_DECIMALS_RE = re.compile(r"\.(0+).*%", re.ASCII)
_THOUSANDS_DECIMALS_RE = re.compile(r"\.(0+)", re.ASCII)


def clamp_table_bounds(
    *,
    max_rows: int = DEFAULT_TABLE_MAX_ROWS,
    max_cols: int = DEFAULT_TABLE_MAX_COLS,
) -> tuple[int, int]:
    """Clamp requested row/column limits to safe bounded preview windows."""
    bounded_rows = max(1, min(int(max_rows or DEFAULT_TABLE_MAX_ROWS), ABSOLUTE_TABLE_MAX_ROWS))
    bounded_cols = max(1, min(int(max_cols or DEFAULT_TABLE_MAX_COLS), ABSOLUTE_TABLE_MAX_COLS))
    return bounded_rows, bounded_cols


def _cell_str(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, datetime.datetime):
        if value.hour == 0 and value.minute == 0 and value.second == 0:
            return value.strftime("%Y-%m-%d")
        return value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, datetime.date):
        return value.isoformat()
    if isinstance(value, float):
        if not math.isfinite(value):
            return ""
        return f"{value:g}"
    return str(value)[:MAX_XLSX_CELL_TEXT_LEN]


def _format_grid_value(value: Any, num_fmt: str | None) -> str:
    """Format a cell value for institutional spreadsheet display while respecting basic Excel number formats."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, datetime.datetime):
        if value.hour == 0 and value.minute == 0 and value.second == 0:
            return value.strftime("%Y-%m-%d")
        return value.strftime("%Y-%m-%d %H:%M")
    if isinstance(value, datetime.date):
        return value.isoformat()
    if isinstance(value, (int, float)):
        num = float(value)
        if not math.isfinite(num):
            return ""
        fmt = str(num_fmt or "").strip()
        if fmt and fmt.lower() != "general":
            # Use only the positive format section before `;`
            section = fmt.split(";", 1)[0]
            # Strip color/locale tags like `[Red]`, `[$-409]`, quoted literals
            cleaned = re.sub(r"\[[^\]]*\]", "", section)
            cleaned_no_quotes = re.sub(r'"[^"]*"', "", cleaned)
            if "%" in cleaned_no_quotes:
                m = _PERCENT_DECIMALS_RE.search(cleaned_no_quotes)
                decimals = len(m.group(1)) if m else 0
                return f"{num * 100:.{min(decimals, 4)}f}%"
            currency = ""
            if "¥" in cleaned or "￥" in cleaned:
                currency = "¥"
            elif "$" in cleaned:
                currency = "$"
            elif "€" in cleaned:
                currency = "€"
            if "," in cleaned_no_quotes or currency:
                m = _THOUSANDS_DECIMALS_RE.search(cleaned_no_quotes)
                decimals = len(m.group(1)) if m else 0
                formatted = f"{num:,.{min(decimals, 4)}f}"
                if currency:
                    return (
                        f"-{currency}{formatted[1:]}"
                        if formatted.startswith("-")
                        else f"{currency}{formatted}"
                    )
                return formatted
            m = _THOUSANDS_DECIMALS_RE.search(cleaned_no_quotes)
            if m and ("0" in cleaned_no_quotes or "#" in cleaned_no_quotes):
                decimals = len(m.group(1))
                return f"{num:.{min(decimals, 4)}f}"
        if isinstance(value, int):
            return str(value)
        return f"{num:g}"
    return str(value)[:MAX_XLSX_CELL_TEXT_LEN]


def _decode_csv_bytes(raw: bytes) -> str:
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(encoding)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _truncate_utf8_text(text: str, max_bytes: int) -> tuple[str, bool]:
    encoded = text.encode("utf-8")
    if len(encoded) <= max_bytes:
        return text, False
    truncated = encoded[:max_bytes].decode("utf-8", errors="ignore")
    return truncated, True


def preview_csv_spreadsheet(
    target: Path,
    *,
    max_rows: int = DEFAULT_TABLE_MAX_ROWS,
    max_cols: int = DEFAULT_TABLE_MAX_COLS,
) -> dict[str, Any]:
    """Parse bounded `.csv`/`.tsv` preview with encoding fallback and bounded raw text for `</>` toggle."""
    bounded_rows, bounded_cols = clamp_table_bounds(max_rows=max_rows, max_cols=max_cols)
    with target.open("rb") as stream:
        raw = stream.read(MAX_CSV_READ_BYTES + 1)
    byte_truncated = len(raw) > MAX_CSV_READ_BYTES
    text = _decode_csv_bytes(raw[:MAX_CSV_READ_BYTES])
    raw_text, raw_text_capped = _truncate_utf8_text(text, MAX_CSV_RAW_TEXT_BYTES)

    is_tsv = target.suffix.lower() == ".tsv"
    delimiter = "\t" if is_tsv else ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)

    all_columns: list[str] = []
    rows: list[list[str]] = []
    total_rows = 0
    total_cols = 0

    for idx, raw_row in enumerate(reader):
        if idx == 0:
            total_cols = max(total_cols, len(raw_row))
            all_columns = [
                _cell_str(c) or f"col_{i + 1}" for i, c in enumerate(raw_row[:bounded_cols])
            ]
            continue
        if not raw_row or all(not str(cell).strip() for cell in raw_row):
            continue
        total_rows += 1
        total_cols = max(total_cols, len(raw_row))
        if len(rows) < bounded_rows:
            sliced = [_cell_str(c) for c in raw_row[:bounded_cols]]
            if len(sliced) < len(all_columns):
                sliced.extend([""] * (len(all_columns) - len(sliced)))
            elif len(sliced) > len(all_columns):
                for extra in range(len(all_columns), len(sliced)):
                    all_columns.append(f"col_{extra + 1}")
            rows.append(sliced)

    # Ensure every buffered row has uniform width matching final columns length
    col_len = len(all_columns)
    for row in rows:
        if len(row) < col_len:
            row.extend([""] * (col_len - len(row)))

    truncated_cols = total_cols > col_len
    return {
        "kind": "table",
        "table_format": "tsv" if is_tsv else "csv",
        "columns": all_columns,
        "headers": list(all_columns),
        "rows": rows,
        "total_rows": total_rows,
        "total_cols": total_cols,
        "truncated": byte_truncated or total_rows > len(rows) or truncated_cols,
        "truncated_cols": truncated_cols,
        "raw_text": raw_text,
        "raw_truncated": byte_truncated or raw_text_capped,
        "sheet_names": [],
        "active_sheet": None,
    }


def _apply_tint(hex6: str, tint: float | None) -> str:
    """Apply OOXML theme color tint (-1.0..1.0) to a 6-digit RGB hex string."""
    if (
        tint is None
        or not isinstance(tint, (int, float))
        or not math.isfinite(tint)
        or abs(tint) < 1e-6
    ):
        return hex6.upper()
    r = int(hex6[0:2], 16)
    g = int(hex6[2:4], 16)
    b = int(hex6[4:6], 16)
    t = max(-1.0, min(1.0, float(tint)))
    if t < 0:
        factor = 1.0 + t
        r = round(r * factor)
        g = round(g * factor)
        b = round(b * factor)
    else:
        r = round(r * (1.0 - t) + 255.0 * t)
        g = round(g * (1.0 - t) + 255.0 * t)
        b = round(b * (1.0 - t) + 255.0 * t)
    r = max(0, min(255, r))
    g = max(0, min(255, g))
    b = max(0, min(255, b))
    return f"{r:02X}{g:02X}{b:02X}"


def _extract_workbook_theme_palette(wb: Any) -> tuple[str, ...]:
    """Parse workbook theme XML colors when embedded, falling back to standard Office palette."""
    raw_theme = getattr(wb, "loaded_theme", None)
    if not isinstance(raw_theme, (bytes, bytearray)) or not raw_theme:
        return _DEFAULT_OFFICE_THEME_HEX
    try:
        root = ElementTree.fromstring(raw_theme)
    except ElementTree.ParseError:
        return _DEFAULT_OFFICE_THEME_HEX

    scheme_el = None
    for el in root.iter():
        if el.tag.endswith("}clrScheme") or el.tag == "clrScheme":
            scheme_el = el
            break
    if scheme_el is None:
        return _DEFAULT_OFFICE_THEME_HEX

    found: dict[str, str] = {}
    for child in scheme_el:
        local = child.tag.rsplit("}", 1)[-1]
        if local not in _THEME_SCHEME_ORDER:
            continue
        for sub in child:
            val = sub.attrib.get("lastClr") or sub.attrib.get("val") or ""
            if _HEX6_RE.match(val):
                found[local] = val.upper()
                break
    return tuple(
        found.get(name, _DEFAULT_OFFICE_THEME_HEX[idx])
        for idx, name in enumerate(_THEME_SCHEME_ORDER)
    )


def _normalize_openpyxl_color(
    color: Any,
    *,
    theme_palette: tuple[str, ...],
    is_fill: bool = False,
) -> str | None:
    """Safely normalize an openpyxl Color object into `#RRGGBB`, ignoring auto/transparent sentinels."""
    if color is None:
        return None
    ctype = getattr(color, "type", None)
    if ctype == "auto" or getattr(color, "auto", None) is True:
        return None
    tint = getattr(color, "tint", None)

    if ctype == "rgb":
        rgb = str(getattr(color, "rgb", "") or "").strip()
        if not rgb or rgb == "00000000":
            return None
        if _HEX8_RE.match(rgb):
            # Note: openpyxl stores 6-char hex inputs as `00RRGGBB` and standard opaque ARGB as `FFRRGGBB`.
            # Reject only `00000000` (handled above); normalize any other 8-char value to `#RRGGBB`.
            hex6 = rgb[2:].upper()
            if is_fill and hex6 == "000000" and rgb[:2].upper() == "00":
                return None
            return f"#{hex6}"
        if _HEX6_RE.match(rgb):
            return f"#{rgb.upper()}"
        return None

    if ctype == "theme":
        theme_idx = getattr(color, "theme", None)
        if isinstance(theme_idx, int) and 0 <= theme_idx < len(theme_palette):
            hex6 = _apply_tint(theme_palette[theme_idx], tint)
            return f"#{hex6}"
        return None

    if ctype == "indexed":
        idx = getattr(color, "indexed", None)
        # Indexed 0 (often unassigned default) and 64/65 (system fg/bg) are non-explicit fills/colors.
        if not isinstance(idx, int) or idx in {0, 64, 65}:
            return None
        try:
            from openpyxl.styles.colors import COLOR_INDEX  # type: ignore[import-untyped]

            if 0 <= idx < len(COLOR_INDEX):
                entry = str(COLOR_INDEX[idx] or "")
                if _HEX8_RE.match(entry) and entry != "00000000":
                    return f"#{entry[2:].upper()}"
        except Exception:  # noqa: BLE001
            return None
    return None


def _normalize_alignment(horizontal: Any, *, is_num: bool) -> str | None:
    h = str(horizontal or "").strip().lower()
    if h in {"center", "centercontinuous", "distributed"}:
        return "center"
    if h == "right":
        return "right"
    if h in {"left", "justify", "fill"}:
        return "left"
    return "right" if is_num else None


def _check_xlsx_zip_budget(target: Path) -> None:
    try:
        with zipfile.ZipFile(target, "r") as zf:
            total_uncompressed = sum(info.file_size for info in zf.infolist())
            if total_uncompressed > MAX_XLSX_ZIP_BYTES:
                raise HarnessRuntimeError(
                    "表格文件过大，暂不支持在线预览", "preview_too_large", 413
                )
    except HarnessRuntimeError:
        raise
    except zipfile.BadZipFile as exc:
        raise HarnessRuntimeError("表格文件格式损坏，无法预览", "invalid_spreadsheet", 422) from exc


def _empty_xlsx_payload(
    sheet_names: list[str] | None = None, active_sheet: str | None = None
) -> dict[str, Any]:
    names = list(sheet_names or [])
    return {
        "kind": "table",
        "table_format": "xlsx",
        "columns": [],
        "rows": [],
        "total_rows": 0,
        "total_cols": 0,
        "truncated": False,
        "truncated_cols": False,
        "sheet_names": names,
        "sheet_count": len(names),
        "active_sheet": active_sheet,
        "grid": {
            "row_count": 0,
            "col_count": 0,
            "total_rows": 0,
            "total_cols": 0,
            "truncated_rows": False,
            "truncated_cols": False,
            "column_widths": [],
            "row_heights": [],
            "merged_cells": [],
            "rows": [],
        },
    }


def _preview_xlsx_stdlib(
    target: Path,
    *,
    sheet: str | None,
    max_rows: int,
    max_cols: int,
) -> dict[str, Any]:
    """Minimal stdlib XML fallback for `.xlsx` preview if openpyxl is unavailable."""
    _check_xlsx_zip_budget(target)
    with zipfile.ZipFile(target, "r") as zf:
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
            return _empty_xlsx_payload()

        sheet_names = [Path(name).stem for name in sheet_files]
        active = sheet if sheet in sheet_names else sheet_names[0]
        chosen_file = sheet_files[sheet_names.index(active)]
        ws_root = ElementTree.fromstring(zf.read(chosen_file))

        raw_rows: list[list[str]] = []
        max_seen_cols = 0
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
            max_seen_cols = max(max_seen_cols, len(vals))
            raw_rows.append(vals)

        if not raw_rows:
            return _empty_xlsx_payload(sheet_names, active)

        grid_total_rows = len(raw_rows)
        grid_total_cols = max_seen_cols
        render_rows = min(grid_total_rows, max_rows)
        render_cols = min(grid_total_cols, max_cols)

        columns = [v or f"col_{i + 1}" for i, v in enumerate(raw_rows[0][:render_cols])]
        legacy_rows: list[list[str]] = []
        for r_vals in raw_rows[1 : 1 + max_rows]:
            padded = r_vals[: len(columns)] + [""] * max(0, len(columns) - len(r_vals))
            legacy_rows.append(padded)

        grid_rows = [
            [{"v": r_vals[c] if c < len(r_vals) else ""} for c in range(render_cols)]
            for r_vals in raw_rows[:render_rows]
        ]
        truncated_rows = grid_total_rows > render_rows
        truncated_cols = grid_total_cols > render_cols

        return {
            "kind": "table",
            "table_format": "xlsx",
            "columns": columns,
            "rows": legacy_rows,
            "total_rows": max(0, grid_total_rows - 1),
            "total_cols": grid_total_cols,
            "truncated": truncated_rows
            or truncated_cols
            or (max(0, grid_total_rows - 1) > len(legacy_rows)),
            "truncated_cols": truncated_cols,
            "sheet_names": sheet_names,
            "sheet_count": len(sheet_names),
            "active_sheet": active,
            "grid": {
                "row_count": render_rows,
                "col_count": render_cols,
                "total_rows": grid_total_rows,
                "total_cols": grid_total_cols,
                "truncated_rows": truncated_rows,
                "truncated_cols": truncated_cols,
                "column_widths": [DEFAULT_COL_WIDTH_PX] * render_cols,
                "row_heights": [None] * render_rows,
                "merged_cells": [],
                "rows": grid_rows,
            },
        }


def _compute_used_extent(ws: Any) -> tuple[int, int]:
    """Compute true (max_row, max_col) extent containing non-empty values, fills, or merged regions."""
    max_r = 0
    max_c = 0
    cells_dict = getattr(ws, "_cells", None)
    if isinstance(cells_dict, dict):
        for (r_idx, c_idx), cell in cells_dict.items():
            val = getattr(cell, "value", None)
            has_val = val is not None and str(val) != ""
            fill = getattr(cell, "fill", None)
            has_fill = bool(
                fill is not None and getattr(fill, "fill_type", None) not in {None, "none"}
            )
            if has_val or has_fill:
                max_r = max(max_r, r_idx)
                max_c = max(max_c, c_idx)
    else:
        max_r = int(ws.max_row or 0)
        max_c = int(ws.max_column or 0)

    for rng in getattr(ws.merged_cells, "ranges", ()):
        max_r = max(max_r, rng.max_row)
        max_c = max(max_c, rng.max_col)

    return max_r, max_c


def _estimate_col_width_px(ws: Any, col_idx: int, sample_texts: list[str]) -> int:
    from openpyxl.utils import get_column_letter  # type: ignore[import-untyped]

    col_letter = get_column_letter(col_idx)
    dim = ws.column_dimensions.get(col_letter)
    excel_width = getattr(dim, "width", None) if dim is not None else None
    if isinstance(excel_width, (int, float)) and math.isfinite(excel_width) and excel_width > 0:
        return max(MIN_COL_WIDTH_PX, min(MAX_COL_WIDTH_PX, round(excel_width * 8.0 + 16.0)))

    max_units = 6.0
    for text in sample_texts:
        if not text:
            continue
        # Count CJK characters as ~1.8 width units for readable auto-sizing.
        units = sum(1.8 if ord(ch) > 127 else 1.0 for ch in text[:40])
        max_units = max(max_units, units)
    return max(MIN_COL_WIDTH_PX, min(MAX_COL_WIDTH_PX, round(max_units * 8.0 + 24.0)))


def preview_xlsx_spreadsheet(
    target: Path,
    *,
    sheet: str | None = None,
    max_rows: int = DEFAULT_TABLE_MAX_ROWS,
    max_cols: int = DEFAULT_TABLE_MAX_COLS,
) -> dict[str, Any]:
    """Safely parse multi-sheet `.xlsx`/`.xlsm` with styled grid, merges, widths, and legacy table compat."""
    bounded_rows, bounded_cols = clamp_table_bounds(max_rows=max_rows, max_cols=max_cols)
    _check_xlsx_zip_budget(target)

    try:
        import openpyxl  # type: ignore[import-untyped]
    except ImportError:
        return _preview_xlsx_stdlib(
            target,
            sheet=sheet,
            max_rows=bounded_rows,
            max_cols=bounded_cols,
        )

    wb = None
    try:
        wb = openpyxl.load_workbook(target, read_only=False, data_only=True, keep_links=False)
        sheet_names = list(wb.sheetnames)
        if not sheet_names:
            return _empty_xlsx_payload()

        active = sheet if sheet and sheet in sheet_names else sheet_names[0]
        ws = wb[active]
        theme_palette = _extract_workbook_theme_palette(wb)

        grid_total_rows, grid_total_cols = _compute_used_extent(ws)
        if grid_total_rows == 0 or grid_total_cols == 0:
            return _empty_xlsx_payload(sheet_names, active)

        render_rows = min(grid_total_rows, bounded_rows)
        render_cols = min(grid_total_cols, bounded_cols)
        truncated_rows = grid_total_rows > render_rows
        truncated_cols = grid_total_cols > render_cols

        # Build styled grid (0-indexed rows/cols corresponding to Excel row 1..render_rows, col 1..render_cols)
        grid_rows: list[list[dict[str, Any]]] = []
        col_samples: list[list[str]] = [[] for _ in range(render_cols)]
        row_heights: list[int | None] = []
        cells_dict = getattr(ws, "_cells", {})

        for r_idx in range(1, render_rows + 1):
            r_dim = ws.row_dimensions.get(r_idx)
            r_pt = getattr(r_dim, "height", None) if r_dim is not None else None
            if isinstance(r_pt, (int, float)) and math.isfinite(r_pt) and r_pt > 0:
                row_heights.append(
                    max(MIN_ROW_HEIGHT_PX, min(MAX_ROW_HEIGHT_PX, round(r_pt * 1.333)))
                )
            else:
                row_heights.append(None)

            row_cells: list[dict[str, Any]] = []
            for c_idx in range(1, render_cols + 1):
                cell = cells_dict.get((r_idx, c_idx))
                if cell is None:
                    row_cells.append({"v": ""})
                    continue

                raw_val = cell.value
                is_num = isinstance(raw_val, (int, float)) and not isinstance(raw_val, bool)
                num_fmt = str(getattr(cell, "number_format", "") or "").strip()
                display_val = _format_grid_value(raw_val, num_fmt)

                if display_val and len(col_samples[c_idx - 1]) < 40:
                    col_samples[c_idx - 1].append(display_val)

                entry: dict[str, Any] = {"v": display_val}
                if is_num:
                    entry["is_num"] = True

                font = getattr(cell, "font", None)
                if font is not None:
                    if getattr(font, "bold", False):
                        entry["bold"] = True
                    if getattr(font, "italic", False):
                        entry["italic"] = True
                    fg = _normalize_openpyxl_color(
                        getattr(font, "color", None),
                        theme_palette=theme_palette,
                        is_fill=False,
                    )
                    if fg:
                        entry["fg"] = fg

                fill = getattr(cell, "fill", None)
                if fill is not None and getattr(fill, "fill_type", None) not in {None, "none"}:
                    fill_color = getattr(fill, "fgColor", None) or getattr(
                        fill, "start_color", None
                    )
                    bg = _normalize_openpyxl_color(
                        fill_color,
                        theme_palette=theme_palette,
                        is_fill=True,
                    )
                    if bg:
                        entry["bg"] = bg

                alignment = getattr(cell, "alignment", None)
                align = _normalize_alignment(
                    getattr(alignment, "horizontal", None) if alignment is not None else None,
                    is_num=is_num,
                )
                if align:
                    entry["align"] = align

                if num_fmt and num_fmt.lower() != "general":
                    entry["num_fmt"] = num_fmt[:64]

                row_cells.append(entry)
            grid_rows.append(row_cells)

        # Extract merged cells clipped safely to the rendered window
        merged_cells: list[dict[str, int]] = []
        for rng in getattr(ws.merged_cells, "ranges", ()):
            r0 = rng.min_row - 1
            c0 = rng.min_col - 1
            if r0 < 0 or c0 < 0 or r0 >= render_rows or c0 >= render_cols:
                continue
            r_end = min(rng.max_row, render_rows)
            c_end = min(rng.max_col, render_cols)
            row_span = max(1, r_end - r0)
            col_span = max(1, c_end - c0)
            if row_span > 1 or col_span > 1:
                merged_cells.append(
                    {
                        "r": r0,
                        "c": c0,
                        "row_span": row_span,
                        "col_span": col_span,
                    }
                )
        merged_cells.sort(key=lambda m: (m["r"], m["c"]))

        column_widths = [
            _estimate_col_width_px(ws, c_idx, col_samples[c_idx - 1])
            for c_idx in range(1, render_cols + 1)
        ]

        # Build backward-compatible flat `columns` + `rows` + `total_rows` (V2 contract)
        # First non-empty row becomes `columns`, subsequent non-empty rows become `rows`.
        columns: list[str] = []
        legacy_rows: list[list[str]] = []
        header_row_idx: int | None = None
        for r_idx in range(1, render_rows + 1):
            vals = [
                _cell_str(
                    cells_dict[(r_idx, c_idx)].value if (r_idx, c_idx) in cells_dict else None
                )
                for c_idx in range(1, render_cols + 1)
            ]
            if not vals or all(not v.strip() for v in vals):
                continue
            if header_row_idx is None:
                trimmed = list(vals)
                while trimmed and not trimmed[-1].strip():
                    trimmed.pop()
                columns = [v or f"col_{i + 1}" for i, v in enumerate(trimmed)]
                header_row_idx = r_idx
                continue
            if len(legacy_rows) < bounded_rows:
                padded = vals[: len(columns)]
                if len(padded) < len(columns):
                    padded.extend([""] * (len(columns) - len(padded)))
                legacy_rows.append(padded)

        # Count remaining non-empty rows beyond `render_rows` using sparse `ws._cells` keys (O(non-empty cells))
        if header_row_idx is None:
            legacy_total_rows = 0
        else:
            non_empty_data_rows = {
                r_idx
                for (r_idx, _), cell in cells_dict.items()
                if r_idx > header_row_idx
                and cell.value is not None
                and str(cell.value).strip() != ""
            }
            legacy_total_rows = len(non_empty_data_rows)

        return {
            "kind": "table",
            "table_format": "xlsx",
            "columns": columns,
            "rows": legacy_rows,
            "total_rows": legacy_total_rows,
            "total_cols": grid_total_cols,
            "truncated": truncated_rows or truncated_cols or legacy_total_rows > len(legacy_rows),
            "truncated_cols": truncated_cols,
            "sheet_names": sheet_names,
            "sheet_count": len(sheet_names),
            "active_sheet": active,
            "grid": {
                "row_count": render_rows,
                "col_count": render_cols,
                "total_rows": grid_total_rows,
                "total_cols": grid_total_cols,
                "truncated_rows": truncated_rows,
                "truncated_cols": truncated_cols,
                "column_widths": column_widths,
                "row_heights": row_heights,
                "merged_cells": merged_cells,
                "rows": grid_rows,
            },
        }
    except HarnessRuntimeError:
        raise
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
