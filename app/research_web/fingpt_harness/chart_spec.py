"""Safe interactive chart spec validator and pure-Python Pillow HD PNG renderer for FinGPT V2-M2."""

from __future__ import annotations

import io
import json
import math
from pathlib import Path
from typing import Any, Literal

from PIL import Image, ImageDraw, ImageFont

from core.observability import get_logger

log = get_logger(__name__)

CHART_SPEC_SUFFIX = ".chart.json"
CHART_SPEC_MAX_BYTES = 1 * 1024 * 1024  # 1 MiB
CHART_SPEC_MAX_SERIES = 12
CHART_SPEC_MAX_POINTS = 500
CHART_DEFAULT_WIDTH = 1200
CHART_DEFAULT_HEIGHT = 640

ChartType = Literal["line", "bar", "dual_axis", "area", "scatter"]
SeriesType = Literal["line", "bar", "area", "scatter"]
SUPPORTED_CHART_TYPES: frozenset[str] = frozenset({"line", "bar", "dual_axis", "area", "scatter"})
SUPPORTED_SERIES_TYPES: frozenset[str] = frozenset({"line", "bar", "area", "scatter"})

# Institutional research chart palette (distinct, colorblind-friendly, crisp on white).
DEFAULT_PALETTE: tuple[tuple[int, int, int], ...] = (
    (29, 78, 216),  # Deep Blue
    (13, 148, 136),  # Teal
    (217, 119, 6),  # Amber
    (220, 38, 38),  # Crimson
    (124, 58, 237),  # Violet
    (71, 85, 105),  # Slate
    (5, 150, 105),  # Emerald
    (225, 29, 72),  # Rose
)

_FONT_CANDIDATES: tuple[Path, ...] = (
    Path(__file__).resolve().parents[1] / "resources" / "fonts" / "NotoSansSC-Regular.ttf",
    Path("/System/Library/Fonts/PingFang.ttc"),
    Path("/System/Library/Fonts/STHeiti Light.ttc"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
)

__all__ = [
    "CHART_DEFAULT_HEIGHT",
    "CHART_DEFAULT_WIDTH",
    "CHART_SPEC_MAX_BYTES",
    "CHART_SPEC_MAX_POINTS",
    "CHART_SPEC_MAX_SERIES",
    "CHART_SPEC_SUFFIX",
    "SUPPORTED_CHART_TYPES",
    "ChartSpecError",
    "is_chart_spec_path",
    "parse_chart_spec",
    "render_chart_png",
    "validate_chart_spec",
]


class ChartSpecError(ValueError):
    """Raised when an interactive .chart.json specification is invalid or exceeds safety limits."""

    def __init__(self, message: str, code: str = "invalid_chart_spec") -> None:
        super().__init__(message)
        self.code = code


def is_chart_spec_path(path: str | None) -> bool:
    """Return True if path ends with `.chart.json` (case-insensitive)."""
    return bool(isinstance(path, str) and path.strip().lower().endswith(CHART_SPEC_SUFFIX))


def _clean_text(value: Any, *, max_len: int, default: str = "") -> str:
    if value is None:
        return default
    text = " ".join(str(value).replace("\x00", "").split()).strip()
    return text[:max_len] if text else default


def _coerce_finite_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        return num if math.isfinite(num) else None
    if isinstance(value, str):
        cleaned = value.strip().replace(",", "")
        if not cleaned:
            return None
        try:
            num = float(cleaned)
            return num if math.isfinite(num) else None
        except ValueError:
            return None
    return None


def _normalize_axis(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {"label": "", "unit": ""}
    return {
        "label": _clean_text(raw.get("label"), max_len=80),
        "unit": _clean_text(raw.get("unit"), max_len=24),
    }


def _normalize_x_axis(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {"label": "", "categories": []}
    raw_cats = raw.get("categories")
    categories: list[str | float] = []
    if isinstance(raw_cats, list):
        if len(raw_cats) > CHART_SPEC_MAX_POINTS:
            raise ChartSpecError(
                f"x_axis.categories 超过最大点数上限 ({CHART_SPEC_MAX_POINTS})",
                "chart_too_many_points",
            )
        for item in raw_cats:
            if isinstance(item, bool):
                categories.append(str(item))
            elif isinstance(item, (int, float)) and math.isfinite(float(item)):
                categories.append(item)
            else:
                categories.append(_clean_text(item, max_len=48))
    return {
        "label": _clean_text(raw.get("label"), max_len=80),
        "categories": categories,
    }


def _normalize_point(
    raw_point: Any,
    *,
    chart_type: str,
) -> float | None | dict[str, Any]:
    if raw_point is None or isinstance(raw_point, (int, float, str, bool)):
        return _coerce_finite_float(raw_point)
    if isinstance(raw_point, (list, tuple)) and len(raw_point) >= 2:
        x_val = _coerce_finite_float(raw_point[0])
        y_val = _coerce_finite_float(raw_point[1])
        if x_val is None or y_val is None:
            return None
        lbl = _clean_text(raw_point[2], max_len=36) if len(raw_point) >= 3 else ""
        pt: dict[str, Any] = {"x": x_val, "y": y_val}
        if lbl:
            pt["label"] = lbl
        return pt
    if isinstance(raw_point, dict):
        y_val = _coerce_finite_float(raw_point.get("y"))
        raw_x = raw_point.get("x")
        if chart_type == "scatter" or raw_x is not None:
            x_num = _coerce_finite_float(raw_x)
            if x_num is None and isinstance(raw_x, str) and raw_x.strip():
                x_val_out: Any = _clean_text(raw_x, max_len=48)
            else:
                x_val_out = x_num
            if x_val_out is None or y_val is None:
                return None
            out: dict[str, Any] = {"x": x_val_out, "y": y_val}
            lbl = _clean_text(raw_point.get("label"), max_len=36)
            if lbl:
                out["label"] = lbl
            return out
        return y_val
    return None


def validate_chart_spec(raw: Any) -> dict[str, Any]:
    """Validate and normalize a decoded `.chart.json` dict into canonical bounded form."""
    if not isinstance(raw, dict):
        raise ChartSpecError("图表规格必须是 JSON 对象", "invalid_chart_spec")

    version = raw.get("version", 1)
    if isinstance(version, bool) or not isinstance(version, int) or version < 1:
        version = 1

    chart_type = str(raw.get("type") or "line").strip().lower()
    if chart_type not in SUPPORTED_CHART_TYPES:
        raise ChartSpecError(
            f"不支持的图表类型：{chart_type}（允许：{', '.join(sorted(SUPPORTED_CHART_TYPES))}）",
            "unsupported_chart_type",
        )

    title = _clean_text(raw.get("title"), max_len=160, default="数据分析图表")
    subtitle = _clean_text(raw.get("subtitle"), max_len=200)
    source_note = _clean_text(raw.get("source_note"), max_len=240)
    x_axis = _normalize_x_axis(raw.get("x_axis"))
    y_axis = _normalize_axis(raw.get("y_axis"))
    y_axis_right = _normalize_axis(raw.get("y_axis_right"))

    raw_series = raw.get("series")
    if not isinstance(raw_series, list) or not raw_series:
        raise ChartSpecError("图表规格缺少有效的 series 数据系列", "missing_chart_series")
    if len(raw_series) > CHART_SPEC_MAX_SERIES:
        raise ChartSpecError(
            f"图表数据系列数量超过上限 ({CHART_SPEC_MAX_SERIES})",
            "chart_too_many_series",
        )

    normalized_series: list[dict[str, Any]] = []
    max_data_len = 0
    for idx, entry in enumerate(raw_series):
        if not isinstance(entry, dict):
            continue
        raw_data = entry.get("data")
        if not isinstance(raw_data, list):
            continue
        if len(raw_data) > CHART_SPEC_MAX_POINTS:
            raise ChartSpecError(
                f"系列 {idx + 1} 数据点数超过上限 ({CHART_SPEC_MAX_POINTS})",
                "chart_too_many_points",
            )
        series_name = _clean_text(entry.get("name"), max_len=80, default=f"系列 {idx + 1}")
        axis_raw = str(entry.get("axis") or "left").strip().lower()
        axis = "right" if axis_raw == "right" else "left"
        unit = _clean_text(entry.get("unit"), max_len=24)
        stype_raw = str(entry.get("type") or "").strip().lower()
        if stype_raw in SUPPORTED_SERIES_TYPES:
            stype = stype_raw
        elif chart_type == "dual_axis":
            stype = "bar" if axis == "left" and idx == 0 else "line"
        else:
            stype = chart_type
        points = [_normalize_point(pt, chart_type=stype) for pt in raw_data]
        max_data_len = max(max_data_len, len(points))
        normalized_series.append(
            {
                "name": series_name,
                "data": points,
                "axis": axis,
                "unit": unit,
                "type": stype,
            }
        )

    if not normalized_series:
        raise ChartSpecError("图表规格中没有可渲染的有效数据系列", "empty_chart_series")

    # Auto-synthesize ordinal categories when non-scatter chart omits x_axis.categories
    if chart_type != "scatter" and not x_axis["categories"] and max_data_len > 0:
        x_axis["categories"] = [str(i + 1) for i in range(max_data_len)]

    return {
        "version": version,
        "type": chart_type,
        "title": title,
        "subtitle": subtitle,
        "x_axis": x_axis,
        "y_axis": y_axis,
        "y_axis_right": y_axis_right,
        "series": normalized_series,
        "source_note": source_note,
    }


def parse_chart_spec(raw: bytes | str | dict[str, Any]) -> dict[str, Any]:
    """Safely parse and validate raw JSON bytes/string or dict into a normalized chart spec."""
    if isinstance(raw, dict):
        return validate_chart_spec(raw)
    if isinstance(raw, bytes):
        if len(raw) > CHART_SPEC_MAX_BYTES:
            raise ChartSpecError(
                f"图表规格文件超过 {CHART_SPEC_MAX_BYTES} 字节上限",
                "chart_spec_too_large",
            )
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ChartSpecError("图表规格文件不是合法的 UTF-8 文本", "invalid_chart_json") from exc
    elif isinstance(raw, str):
        if len(raw.encode("utf-8")) > CHART_SPEC_MAX_BYTES:
            raise ChartSpecError(
                f"图表规格文本超过 {CHART_SPEC_MAX_BYTES} 字节上限",
                "chart_spec_too_large",
            )
        text = raw
    else:
        raise ChartSpecError("不支持的图表规格输入类型", "invalid_chart_spec")

    try:
        decoded = json.loads(text)
    except ValueError as exc:
        raise ChartSpecError("图表规格 JSON 解析失败", "invalid_chart_json") from exc
    return validate_chart_spec(decoded)


# ---------------------------------------------------------------------------
# Pure-Python Pillow HD PNG Renderer (2x supersampled -> LANCZOS downscale)
# ---------------------------------------------------------------------------


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    for candidate in _FONT_CANDIDATES:
        if candidate.is_file():
            try:
                return ImageFont.truetype(str(candidate), size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _format_tick(value: float) -> str:
    abs_v = abs(value)
    if abs_v == 0:
        return "0"
    if abs_v >= 1_000_000_000:
        return f"{value / 1_000_000_000:.2g}B"
    if abs_v >= 1_000_000:
        return f"{value / 1_000_000:.2g}M"
    if abs_v >= 10_000:
        return f"{value / 1_000:.1f}k"
    if abs_v >= 100:
        return f"{value:.0f}"
    if abs_v >= 10:
        return f"{value:.1f}".rstrip("0").rstrip(".")
    return f"{value:.2f}".rstrip("0").rstrip(".")


def _nice_range(
    values: list[float],
    *,
    include_zero: bool = False,
    ticks: int = 5,
) -> tuple[float, float, list[float]]:
    if not values:
        lo, hi = 0.0, 1.0
    else:
        lo, hi = min(values), max(values)
        if include_zero:
            lo = min(lo, 0.0)
            hi = max(hi, 0.0)
        if math.isclose(lo, hi):
            pad = abs(lo) * 0.15 if lo != 0 else 1.0
            lo -= pad
            hi += pad
        else:
            span = hi - lo
            lo -= span * 0.08
            hi += span * 0.10
            if include_zero and min(values) >= 0:
                lo = 0.0
            if include_zero and max(values) <= 0:
                hi = 0.0

    raw_step = (hi - lo) / max(1, ticks - 1)
    if raw_step <= 0 or not math.isfinite(raw_step):
        raw_step = 1.0
    magnitude = 10.0 ** math.floor(math.log10(raw_step))
    norm = raw_step / magnitude
    if norm <= 1.5:
        step = 1.0 * magnitude
    elif norm <= 3.0:
        step = 2.0 * magnitude
    elif norm <= 7.0:
        step = 5.0 * magnitude
    else:
        step = 10.0 * magnitude

    nice_lo = math.floor(lo / step) * step
    nice_hi = math.ceil(hi / step) * step
    if math.isclose(nice_lo, nice_hi):
        nice_hi = nice_lo + step
    tick_vals: list[float] = []
    cur = nice_lo
    for _ in range(12):
        if cur > nice_hi + step * 1e-6:
            break
        tick_vals.append(0.0 if abs(cur) < step * 1e-9 else cur)
        cur += step
    if len(tick_vals) < 2:
        tick_vals = [nice_lo, nice_hi]
    return nice_lo, nice_hi, tick_vals


def _text_size(
    draw: ImageDraw.ImageDraw,
    text: str,
    font: ImageFont.FreeTypeFont | ImageFont.ImageFont,
) -> tuple[int, int]:
    bbox = draw.textbbox((0, 0), text, font=font)
    return max(0, int(bbox[2] - bbox[0])), max(0, int(bbox[3] - bbox[1]))


def _extract_numeric_y(pt: Any) -> float | None:
    if isinstance(pt, (int, float)) and not isinstance(pt, bool):
        return float(pt) if math.isfinite(float(pt)) else None
    if isinstance(pt, dict):
        return _coerce_finite_float(pt.get("y"))
    return None


def _extract_scatter_xy(pt: Any, fallback_x: float) -> tuple[float, float, str] | None:
    if isinstance(pt, dict):
        x_val = _coerce_finite_float(pt.get("x"))
        y_val = _coerce_finite_float(pt.get("y"))
        if y_val is None:
            return None
        return (x_val if x_val is not None else fallback_x, y_val, str(pt.get("label") or ""))
    if isinstance(pt, (int, float)) and not isinstance(pt, bool):
        y_val = float(pt)
        return (fallback_x, y_val, "") if math.isfinite(y_val) else None
    return None


def render_chart_png(
    spec_or_raw: dict[str, Any] | bytes | str,
    *,
    width: int = CHART_DEFAULT_WIDTH,
    height: int = CHART_DEFAULT_HEIGHT,
) -> bytes:
    """Render a validated `.chart.json` spec to crisp high-resolution PNG bytes using Pillow."""
    spec = parse_chart_spec(spec_or_raw)
    out_w = max(480, min(2400, int(width)))
    out_h = max(300, min(1600, int(height)))
    scale = 2
    w, h = out_w * scale, out_h * scale

    img = Image.new("RGBA", (w, h), (255, 255, 255, 255))
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    odraw = ImageDraw.Draw(overlay)

    font_title = _load_font(22 * scale)
    font_sub = _load_font(13 * scale)
    font_legend = _load_font(13 * scale)
    font_axis = _load_font(12 * scale)
    font_axis_label = _load_font(12 * scale)
    font_foot = _load_font(11 * scale)
    font_pt = _load_font(10 * scale)

    ink_primary = (15, 23, 42, 255)
    ink_muted = (100, 116, 139, 255)
    grid_color = (226, 232, 240, 255)
    axis_color = (148, 163, 184, 255)
    border_color = (226, 232, 240, 255)

    # Outer frame
    draw.rectangle((scale, scale, w - scale - 1, h - scale - 1), outline=border_color, width=scale)

    pad_x = 36 * scale
    cursor_y = 24 * scale

    # Title
    draw.text((pad_x, cursor_y), spec["title"], font=font_title, fill=ink_primary)
    _, title_h = _text_size(draw, spec["title"], font_title)
    cursor_y += title_h + 6 * scale

    # Subtitle
    if spec["subtitle"]:
        draw.text((pad_x, cursor_y), spec["subtitle"], font=font_sub, fill=ink_muted)
        _, sub_h = _text_size(draw, spec["subtitle"], font_sub)
        cursor_y += sub_h + 8 * scale

    # Legend (horizontal wrapping)
    series_list = spec["series"]
    leg_x = pad_x
    leg_row_h = 20 * scale
    for idx, ser in enumerate(series_list):
        color = DEFAULT_PALETTE[idx % len(DEFAULT_PALETTE)]
        label = ser["name"] + (f" ({ser['unit']})" if ser.get("unit") else "")
        tw, th = _text_size(draw, label, font_legend)
        item_w = 24 * scale + tw + 18 * scale
        if leg_x + item_w > w - pad_x and leg_x > pad_x:
            leg_x = pad_x
            cursor_y += leg_row_h
        cy = cursor_y + leg_row_h // 2
        if ser["type"] == "bar":
            draw.rounded_rectangle(
                (leg_x, cy - 5 * scale, leg_x + 14 * scale, cy + 5 * scale),
                radius=2 * scale,
                fill=(*color, 230),
            )
        elif ser["type"] == "scatter":
            r = 5 * scale
            draw.ellipse((leg_x + 3 * scale, cy - r, leg_x + 3 * scale + 2 * r, cy + r), fill=color)
        else:
            draw.line(
                (leg_x, cy, leg_x + 16 * scale, cy),
                fill=(*color, 255),
                width=3 * scale,
            )
            r = 3 * scale
            draw.ellipse(
                (leg_x + 8 * scale - r, cy - r, leg_x + 8 * scale + r, cy + r),
                fill=(255, 255, 255, 255),
                outline=(*color, 255),
                width=2 * scale,
            )
        draw.text(
            (leg_x + 22 * scale, cy - th // 2 - scale), label, font=font_legend, fill=ink_primary
        )
        leg_x += item_w
    cursor_y += leg_row_h + 12 * scale

    # Determine axes & margins
    has_right_axis = any(s.get("axis") == "right" for s in series_list)
    left_vals: list[float] = []
    right_vals: list[float] = []
    left_has_bar = False
    right_has_bar = False
    for ser in series_list:
        target = right_vals if ser.get("axis") == "right" else left_vals
        if ser["type"] == "bar":
            if ser.get("axis") == "right":
                right_has_bar = True
            else:
                left_has_bar = True
        for pt in ser["data"]:
            yv = _extract_numeric_y(pt)
            if yv is not None:
                target.append(yv)

    y_left_lo, y_left_hi, y_left_ticks = _nice_range(left_vals, include_zero=left_has_bar)
    y_right_lo, y_right_hi, y_right_ticks = (
        _nice_range(right_vals, include_zero=right_has_bar) if has_right_axis else (0.0, 1.0, [])
    )

    left_margin = 84 * scale
    right_margin = (84 if has_right_axis else 36) * scale
    footer_h = (34 if spec["source_note"] else 18) * scale
    x_axis_h = (46 if spec["x_axis"].get("label") else 32) * scale

    plot_left = left_margin
    plot_right = w - right_margin
    plot_top = cursor_y + 16 * scale
    plot_bottom = h - footer_h - x_axis_h
    plot_w = max(100, plot_right - plot_left)
    plot_h = max(100, plot_bottom - plot_top)

    def _map_y(val: float, axis: str) -> float:
        lo, hi = (y_right_lo, y_right_hi) if axis == "right" else (y_left_lo, y_left_hi)
        span = hi - lo if not math.isclose(hi, lo) else 1.0
        frac = (val - lo) / span
        return plot_bottom - frac * plot_h

    # Y-axis labels & units above plot corners
    left_header = " ".join(
        p
        for p in (
            spec["y_axis"].get("label"),
            f"({spec['y_axis']['unit']})" if spec["y_axis"].get("unit") else "",
        )
        if p
    )
    if left_header:
        draw.text(
            (plot_left, plot_top - 18 * scale), left_header, font=font_axis_label, fill=ink_muted
        )
    if has_right_axis:
        right_header = " ".join(
            p
            for p in (
                spec["y_axis_right"].get("label"),
                f"({spec['y_axis_right']['unit']})" if spec["y_axis_right"].get("unit") else "",
            )
            if p
        )
        if right_header:
            rw, _ = _text_size(draw, right_header, font_axis_label)
            draw.text(
                (plot_right - rw, plot_top - 18 * scale),
                right_header,
                font=font_axis_label,
                fill=ink_muted,
            )

    # Horizontal gridlines & left Y ticks
    for tv in y_left_ticks:
        py = _map_y(tv, "left")
        if py < plot_top - 2 * scale or py > plot_bottom + 2 * scale:
            continue
        is_zero = math.isclose(tv, 0.0, abs_tol=1e-9)
        line_col = axis_color if is_zero else grid_color
        draw.line((plot_left, py, plot_right, py), fill=line_col, width=scale)
        tlabel = _format_tick(tv)
        tw, th = _text_size(draw, tlabel, font_axis)
        draw.text(
            (plot_left - tw - 10 * scale, py - th // 2), tlabel, font=font_axis, fill=ink_muted
        )

    # Right Y ticks
    if has_right_axis:
        for tv in y_right_ticks:
            py = _map_y(tv, "right")
            if py < plot_top - 2 * scale or py > plot_bottom + 2 * scale:
                continue
            tlabel = _format_tick(tv)
            _, th = _text_size(draw, tlabel, font_axis)
            draw.text(
                (plot_right + 10 * scale, py - th // 2), tlabel, font=font_axis, fill=ink_muted
            )

    # Axes spines
    draw.line((plot_left, plot_bottom, plot_right, plot_bottom), fill=axis_color, width=scale)
    draw.line((plot_left, plot_top, plot_left, plot_bottom), fill=axis_color, width=scale)
    if has_right_axis:
        draw.line((plot_right, plot_top, plot_right, plot_bottom), fill=axis_color, width=scale)

    # Render data depending on scatter vs categorical X
    is_scatter = spec["type"] == "scatter" or all(s["type"] == "scatter" for s in series_list)
    if is_scatter:
        all_x: list[float] = []
        parsed_scatter: list[tuple[int, dict[str, Any], list[tuple[float, float, str]]]] = []
        for idx, ser in enumerate(series_list):
            pts: list[tuple[float, float, str]] = []
            for p_idx, raw_pt in enumerate(ser["data"]):
                xy = _extract_scatter_xy(raw_pt, float(p_idx))
                if xy is not None:
                    pts.append(xy)
                    all_x.append(xy[0])
            parsed_scatter.append((idx, ser, pts))
        x_lo, x_hi, x_ticks = _nice_range(all_x, include_zero=False)
        x_span = x_hi - x_lo if not math.isclose(x_hi, x_lo) else 1.0

        def _map_x_num(vx: float) -> float:
            return plot_left + ((vx - x_lo) / x_span) * plot_w

        for tx in x_ticks:
            px = _map_x_num(tx)
            if px < plot_left - 2 * scale or px > plot_right + 2 * scale:
                continue
            draw.line((px, plot_top, px, plot_bottom), fill=grid_color, width=scale)
            tlabel = _format_tick(tx)
            tw, _ = _text_size(draw, tlabel, font_axis)
            draw.text(
                (px - tw // 2, plot_bottom + 8 * scale), tlabel, font=font_axis, fill=ink_muted
            )

        labeled_total = sum(1 for _, _, pts in parsed_scatter for _, _, lbl in pts if lbl)
        for idx, ser, pts in parsed_scatter:
            color = DEFAULT_PALETTE[idx % len(DEFAULT_PALETTE)]
            axis = ser.get("axis", "left")
            r = 6 * scale
            for vx, vy, lbl in pts:
                px = _map_x_num(vx)
                py = _map_y(vy, axis)
                odraw.ellipse(
                    (px - r, py - r, px + r, py + r),
                    fill=(*color, 175),
                    outline=(*color, 255),
                    width=2 * scale,
                )
                if lbl and labeled_total <= 16:
                    draw.text(
                        (px + r + 4 * scale, py - 7 * scale),
                        lbl[:20],
                        font=font_pt,
                        fill=ink_primary,
                    )
    else:
        categories = list(spec["x_axis"].get("categories") or [])
        n_cats = max(len(categories), max((len(s["data"]) for s in series_list), default=1), 1)
        while len(categories) < n_cats:
            categories.append(str(len(categories) + 1))

        bar_series = [(i, s) for i, s in enumerate(series_list) if s["type"] == "bar"]
        has_bars = bool(bar_series)
        slot_w = plot_w / max(1, n_cats)

        def _cat_x(cat_idx: int) -> float:
            if has_bars or n_cats == 1:
                return plot_left + (cat_idx + 0.5) * slot_w
            return plot_left + (cat_idx / max(1, n_cats - 1)) * plot_w

        # X-axis category ticks (auto-thinned to avoid overlap)
        max_labels = max(2, int(plot_w / (95 * scale)))
        step_x = max(1, math.ceil(n_cats / max_labels))
        for ci in range(0, n_cats, step_x):
            px = _cat_x(ci)
            label = str(categories[ci])[:16]
            tw, _ = _text_size(draw, label, font_axis)
            draw.line((px, plot_bottom, px, plot_bottom + 4 * scale), fill=axis_color, width=scale)
            tx = max(plot_left, min(plot_right - tw, px - tw / 2))
            draw.text((tx, plot_bottom + 8 * scale), label, font=font_axis, fill=ink_muted)

        # 1) Draw bar series first (grouped side-by-side)
        if bar_series:
            n_bars = len(bar_series)
            group_w = slot_w * 0.68
            single_w = max(4 * scale, group_w / max(1, n_bars) - 2 * scale)
            for b_pos, (orig_idx, ser) in enumerate(bar_series):
                color = DEFAULT_PALETTE[orig_idx % len(DEFAULT_PALETTE)]
                axis = ser.get("axis", "left")
                zero_y = max(plot_top, min(plot_bottom, _map_y(0.0, axis)))
                for ci in range(min(n_cats, len(ser["data"]))):
                    yv = _extract_numeric_y(ser["data"][ci])
                    if yv is None:
                        continue
                    cx = _cat_x(ci) - group_w / 2 + b_pos * (group_w / n_bars) + scale
                    py = _map_y(yv, axis)
                    top_y = min(py, zero_y)
                    bot_y = max(py, zero_y)
                    odraw.rounded_rectangle(
                        (cx, top_y, cx + single_w, bot_y),
                        radius=min(3 * scale, max(1, int(single_w / 4))),
                        fill=(*color, 215),
                    )

        # 2) Draw area & line series on top
        for orig_idx, ser in enumerate(series_list):
            if ser["type"] not in {"line", "area"}:
                continue
            color = DEFAULT_PALETTE[orig_idx % len(DEFAULT_PALETTE)]
            axis = ser.get("axis", "left")
            segments: list[list[tuple[float, float]]] = []
            current_seg: list[tuple[float, float]] = []
            for ci in range(min(n_cats, len(ser["data"]))):
                yv = _extract_numeric_y(ser["data"][ci])
                if yv is None:
                    if current_seg:
                        segments.append(current_seg)
                        current_seg = []
                    continue
                current_seg.append((_cat_x(ci), _map_y(yv, axis)))
            if current_seg:
                segments.append(current_seg)

            base_y = max(plot_top, min(plot_bottom, _map_y(0.0, axis)))
            for seg in segments:
                if ser["type"] == "area" and len(seg) >= 2:
                    poly = [(seg[0][0], base_y), *seg, (seg[-1][0], base_y)]
                    odraw.polygon(poly, fill=(*color, 46))
                if len(seg) >= 2:
                    odraw.line(seg, fill=(*color, 255), width=int(2.5 * scale), joint="curve")
                # Markers when point count is readable
                if n_cats <= 36:
                    mr = 3.5 * scale
                    for px, py in seg:
                        odraw.ellipse(
                            (px - mr, py - mr, px + mr, py + mr),
                            fill=(255, 255, 255, 255),
                            outline=(*color, 255),
                            width=2 * scale,
                        )

    # X-axis title
    x_label = spec["x_axis"].get("label") or ""
    if x_label:
        xw, _ = _text_size(draw, x_label, font_axis_label)
        draw.text(
            (plot_left + (plot_w - xw) / 2, plot_bottom + 26 * scale),
            x_label,
            font=font_axis_label,
            fill=ink_muted,
        )

    # Source footnote
    if spec["source_note"]:
        draw.text(
            (pad_x, h - footer_h + 6 * scale),
            spec["source_note"],
            font=font_foot,
            fill=ink_muted,
        )

    composed = Image.alpha_composite(img, overlay).convert("RGB")
    final_img = composed.resize((out_w, out_h), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    final_img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
