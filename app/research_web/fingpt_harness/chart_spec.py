"""Safe interactive chart spec validator (v1 + v2 multi-view) and pure-Python Pillow HD PNG renderer."""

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
CHART_SPEC_MAX_BYTES = 2 * 1024 * 1024  # 2 MiB
CHART_SPEC_MAX_SERIES = 12
CHART_SPEC_MAX_POINTS = 2500
CHART_SPEC_MAX_VIEWS = 8
CHART_SPEC_MAX_REF_LINES = 8
CHART_DEFAULT_WIDTH = 1200
CHART_DEFAULT_HEIGHT = 640

ChartType = Literal["line", "bar", "dual_axis", "area", "scatter"]
SeriesType = Literal["line", "bar", "area", "scatter"]
SUPPORTED_CHART_TYPES: frozenset[str] = frozenset({"line", "bar", "dual_axis", "area", "scatter"})
SUPPORTED_SERIES_TYPES: frozenset[str] = frozenset({"line", "bar", "area", "scatter"})
SUPPORTED_REF_LINE_STYLES: frozenset[str] = frozenset({"dashed", "solid"})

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
    "CHART_SPEC_MAX_REF_LINES",
    "CHART_SPEC_MAX_SERIES",
    "CHART_SPEC_MAX_VIEWS",
    "CHART_SPEC_SUFFIX",
    "SUPPORTED_CHART_TYPES",
    "ChartSpecError",
    "is_chart_spec_path",
    "parse_chart_spec",
    "render_chart_png",
    "resolve_chart_view",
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


def _normalize_axis(raw: Any, *, label_alias: Any = None) -> dict[str, Any]:
    if isinstance(raw, dict):
        label = _clean_text(raw.get("label"), max_len=80) or _clean_text(label_alias, max_len=80)
        unit = _clean_text(raw.get("unit"), max_len=24)
        return {"label": label, "unit": unit}
    return {
        "label": _clean_text(label_alias, max_len=80),
        "unit": "",
    }


def _normalize_categories(raw_cats: Any) -> list[str | float]:
    categories: list[str | float] = []
    if not isinstance(raw_cats, list):
        return categories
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
    return categories


def _normalize_x_axis(raw: Any, *, categories_alias: Any = None) -> dict[str, Any]:
    if isinstance(raw, dict):
        label = _clean_text(raw.get("label"), max_len=80)
        raw_cats = raw.get("categories")
        if not isinstance(raw_cats, list) and isinstance(categories_alias, list):
            raw_cats = categories_alias
        return {
            "label": label,
            "categories": _normalize_categories(raw_cats),
        }
    return {
        "label": "",
        "categories": _normalize_categories(categories_alias),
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


def _normalize_data_labels(raw: Any) -> bool | list[str | None] | None:
    if isinstance(raw, bool):
        return raw
    if isinstance(raw, list):
        if len(raw) > CHART_SPEC_MAX_POINTS:
            raise ChartSpecError(
                f"data_labels 数量超过最大点数上限 ({CHART_SPEC_MAX_POINTS})",
                "chart_too_many_points",
            )
        labels: list[str | None] = []
        for item in raw:
            if item is None or isinstance(item, bool):
                labels.append(None)
            elif isinstance(item, (int, float)):
                num = float(item)
                labels.append(f"{num:g}" if math.isfinite(num) else None)
            else:
                cleaned = _clean_text(item, max_len=24)
                labels.append(cleaned or None)
        return labels
    return None


def _normalize_reference_lines(raw: Any) -> list[dict[str, Any]]:
    if raw is None:
        return []
    if not isinstance(raw, list):
        return []
    if len(raw) > CHART_SPEC_MAX_REF_LINES:
        raise ChartSpecError(
            f"reference_lines 数量超过上限 ({CHART_SPEC_MAX_REF_LINES})",
            "chart_too_many_reference_lines",
        )
    out: list[dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        val = _coerce_finite_float(entry.get("value"))
        if val is None:
            continue
        axis_raw = str(entry.get("axis") or "left").strip().lower()
        axis = "right" if axis_raw == "right" else "left"
        style_raw = str(entry.get("style") or "dashed").strip().lower()
        style = style_raw if style_raw in SUPPORTED_REF_LINE_STYLES else "dashed"
        item: dict[str, Any] = {
            "value": val,
            "axis": axis,
            "style": style,
        }
        label = _clean_text(entry.get("label"), max_len=64)
        if label:
            item["label"] = label
        out.append(item)
    return out


def _normalize_series_list(
    raw_series: Any,
    *,
    chart_type: str,
) -> tuple[list[dict[str, Any]], int, bool]:
    if not isinstance(raw_series, list) or not raw_series:
        raise ChartSpecError("图表规格缺少有效的 series 数据系列", "missing_chart_series")
    if len(raw_series) > CHART_SPEC_MAX_SERIES:
        raise ChartSpecError(
            f"图表数据系列数量超过上限 ({CHART_SPEC_MAX_SERIES})",
            "chart_too_many_series",
        )

    normalized_series: list[dict[str, Any]] = []
    max_data_len = 0
    has_v2_features = False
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

        ser_out: dict[str, Any] = {
            "name": series_name,
            "data": points,
            "axis": axis,
            "unit": unit,
            "type": stype,
        }
        badge = _clean_text(entry.get("badge"), max_len=32)
        if badge:
            ser_out["badge"] = badge
            has_v2_features = True
        data_labels = _normalize_data_labels(entry.get("data_labels"))
        if data_labels is not None:
            ser_out["data_labels"] = data_labels
            has_v2_features = True
        normalized_series.append(ser_out)

    if not normalized_series:
        raise ChartSpecError("图表规格中没有可渲染的有效数据系列", "empty_chart_series")

    return normalized_series, max_data_len, has_v2_features


def _normalize_chart_type(raw_type: Any, *, default: str = "line") -> str:
    chart_type = str(raw_type or default).strip().lower()
    if chart_type not in SUPPORTED_CHART_TYPES:
        raise ChartSpecError(
            f"不支持的图表类型：{chart_type}（允许：{', '.join(sorted(SUPPORTED_CHART_TYPES))}）",
            "unsupported_chart_type",
        )
    return chart_type


def validate_chart_spec(raw: Any) -> dict[str, Any]:
    """Validate and normalize a decoded `.chart.json` v1/v2 dict into canonical bounded form."""
    if not isinstance(raw, dict):
        raise ChartSpecError("图表规格必须是 JSON 对象", "invalid_chart_spec")

    raw_version = raw.get("version", 1)
    if isinstance(raw_version, bool) or not isinstance(raw_version, int) or raw_version < 1:
        version = 1
    else:
        version = 2 if raw_version >= 2 else 1

    title = _clean_text(raw.get("title"), max_len=160, default="数据分析图表")
    subtitle = _clean_text(raw.get("subtitle"), max_len=200)
    source_note = _clean_text(raw.get("source_note"), max_len=240)
    footnote = _clean_text(raw.get("footnote"), max_len=320)
    show_data_labels = bool(raw.get("show_data_labels", False))
    top_ref_lines = _normalize_reference_lines(raw.get("reference_lines"))

    has_v2_features = bool(
        footnote
        or show_data_labels
        or top_ref_lines
        or raw.get("views") is not None
        or raw.get("default_view") is not None
    )

    top_type_raw = raw.get("type") or raw.get("chart_type")
    top_x_axis = _normalize_x_axis(raw.get("x_axis"), categories_alias=raw.get("categories"))
    top_y_axis = _normalize_axis(raw.get("y_axis"), label_alias=raw.get("y_label"))
    top_y_axis_right = _normalize_axis(raw.get("y_axis_right"), label_alias=raw.get("y2_label"))

    # Optional v2 multi-view array
    raw_views = raw.get("views")
    normalized_views: list[dict[str, Any]] = []
    if raw_views is not None:
        if not isinstance(raw_views, list) or not raw_views:
            raise ChartSpecError("图表规格 views 必须是非空数组", "invalid_chart_views")
        if len(raw_views) > CHART_SPEC_MAX_VIEWS:
            raise ChartSpecError(
                f"图表视图数量超过上限 ({CHART_SPEC_MAX_VIEWS})",
                "chart_too_many_views",
            )
        seen_ids: set[str] = set()
        for v_idx, v_raw in enumerate(raw_views):
            if not isinstance(v_raw, dict):
                continue
            vid = _clean_text(v_raw.get("id"), max_len=48, default=f"view_{v_idx + 1}")
            if vid in seen_ids:
                vid = f"{vid}_{v_idx + 1}"
            seen_ids.add(vid)
            vlabel = _clean_text(v_raw.get("label"), max_len=48, default=vid)
            vtype = _normalize_chart_type(
                v_raw.get("type") or v_raw.get("chart_type") or top_type_raw or "line"
            )
            vx_axis = _normalize_x_axis(
                v_raw.get("x_axis"),
                categories_alias=v_raw.get("categories"),
            )
            if not vx_axis["categories"] and top_x_axis["categories"]:
                vx_axis["categories"] = list(top_x_axis["categories"])
            if not vx_axis["label"] and top_x_axis["label"]:
                vx_axis["label"] = top_x_axis["label"]

            vy_axis = _normalize_axis(v_raw.get("y_axis"), label_alias=v_raw.get("y_label"))
            if not vy_axis["label"] and top_y_axis["label"]:
                vy_axis["label"] = top_y_axis["label"]
            if not vy_axis["unit"] and top_y_axis["unit"]:
                vy_axis["unit"] = top_y_axis["unit"]

            vy_right = _normalize_axis(v_raw.get("y_axis_right"), label_alias=v_raw.get("y2_label"))
            if not vy_right["label"] and top_y_axis_right["label"]:
                vy_right["label"] = top_y_axis_right["label"]
            if not vy_right["unit"] and top_y_axis_right["unit"]:
                vy_right["unit"] = top_y_axis_right["unit"]

            v_series, v_max_len, v_ser_v2 = _normalize_series_list(
                v_raw.get("series"),
                chart_type=vtype,
            )
            if v_ser_v2:
                has_v2_features = True
            if vtype != "scatter" and not vx_axis["categories"] and v_max_len > 0:
                vx_axis["categories"] = [str(i + 1) for i in range(v_max_len)]

            v_ref_lines = _normalize_reference_lines(
                v_raw.get("reference_lines") if "reference_lines" in v_raw else top_ref_lines
            )
            v_subtitle = _clean_text(v_raw.get("subtitle"), max_len=200)
            v_footnote = _clean_text(v_raw.get("footnote"), max_len=320)
            v_source_note = _clean_text(v_raw.get("source_note"), max_len=240)
            v_show_labels = (
                bool(v_raw["show_data_labels"]) if "show_data_labels" in v_raw else show_data_labels
            )

            view_obj: dict[str, Any] = {
                "id": vid,
                "label": vlabel,
                "type": vtype,
                "x_axis": vx_axis,
                "y_axis": vy_axis,
                "y_axis_right": vy_right,
                "series": v_series,
                "reference_lines": v_ref_lines,
                "show_data_labels": v_show_labels,
            }
            if v_subtitle:
                view_obj["subtitle"] = v_subtitle
            if v_footnote:
                view_obj["footnote"] = v_footnote
            if v_source_note:
                view_obj["source_note"] = v_source_note
            normalized_views.append(view_obj)

        if not normalized_views:
            raise ChartSpecError("图表规格 views 中没有可渲染的有效视图", "invalid_chart_views")

    default_view_id: str | None = None
    default_view_obj: dict[str, Any] | None = None
    if normalized_views:
        requested_default = _clean_text(raw.get("default_view"), max_len=48)
        for v in normalized_views:
            if v["id"] == requested_default:
                default_view_obj = v
                break
        if default_view_obj is None:
            default_view_obj = normalized_views[0]
        default_view_id = default_view_obj["id"]

    # Normalize top-level series (or backfill from default view when views-only v2 spec omits top-level series)
    raw_top_series = raw.get("series")
    if isinstance(raw_top_series, list) and raw_top_series:
        chart_type = _normalize_chart_type(
            top_type_raw or (default_view_obj["type"] if default_view_obj else "line")
        )
        normalized_series, max_data_len, ser_v2 = _normalize_series_list(
            raw_top_series,
            chart_type=chart_type,
        )
        if ser_v2:
            has_v2_features = True
        if chart_type != "scatter" and not top_x_axis["categories"] and max_data_len > 0:
            top_x_axis["categories"] = [str(i + 1) for i in range(max_data_len)]
        effective_ref_lines = top_ref_lines
    elif default_view_obj is not None:
        chart_type = default_view_obj["type"]
        top_x_axis = {
            "label": default_view_obj["x_axis"]["label"],
            "categories": list(default_view_obj["x_axis"]["categories"]),
        }
        top_y_axis = dict(default_view_obj["y_axis"])
        top_y_axis_right = dict(default_view_obj["y_axis_right"])
        normalized_series = list(default_view_obj["series"])
        effective_ref_lines = list(default_view_obj["reference_lines"])
        if not subtitle and default_view_obj.get("subtitle"):
            subtitle = default_view_obj["subtitle"]
        if not footnote and default_view_obj.get("footnote"):
            footnote = default_view_obj["footnote"]
        if not source_note and default_view_obj.get("source_note"):
            source_note = default_view_obj["source_note"]
    else:
        # Validate top-level chart type first to preserve v1 error code ordering (`unsupported_chart_type` before `missing_chart_series`)
        _normalize_chart_type(top_type_raw or "line")
        raise ChartSpecError("图表规格缺少有效的 series 数据系列", "missing_chart_series")

    if has_v2_features and version < 2:
        version = 2

    out: dict[str, Any] = {
        "version": version,
        "type": chart_type,
        "title": title,
        "subtitle": subtitle,
        "x_axis": top_x_axis,
        "y_axis": top_y_axis,
        "y_axis_right": top_y_axis_right,
        "series": normalized_series,
        "source_note": source_note,
        "footnote": footnote,
        "show_data_labels": show_data_labels,
        "reference_lines": effective_ref_lines,
    }
    if normalized_views:
        out["views"] = normalized_views
        out["default_view"] = default_view_id
    return out


def resolve_chart_view(
    spec: dict[str, Any],
    *,
    view_id: str | None = None,
) -> dict[str, Any]:
    """Resolve the active single-view rendering payload from a normalized v1/v2 chart spec."""
    views = spec.get("views")
    if isinstance(views, list) and views:
        target_id = str(view_id or spec.get("default_view") or "").strip()
        chosen = None
        for view in views:
            if isinstance(view, dict) and view.get("id") == target_id:
                chosen = view
                break
        if chosen is None:
            chosen = views[0]
        return {
            "type": chosen.get("type") or spec.get("type") or "line",
            "title": spec.get("title") or "数据分析图表",
            "subtitle": chosen.get("subtitle") or spec.get("subtitle") or "",
            "source_note": chosen.get("source_note") or spec.get("source_note") or "",
            "footnote": chosen.get("footnote") or spec.get("footnote") or "",
            "show_data_labels": bool(
                chosen.get("show_data_labels", spec.get("show_data_labels", False))
            ),
            "x_axis": chosen.get("x_axis") or spec.get("x_axis") or {"label": "", "categories": []},
            "y_axis": chosen.get("y_axis") or spec.get("y_axis") or {"label": "", "unit": ""},
            "y_axis_right": chosen.get("y_axis_right")
            or spec.get("y_axis_right")
            or {"label": "", "unit": ""},
            "series": chosen.get("series") or spec.get("series") or [],
            "reference_lines": (
                chosen.get("reference_lines")
                if isinstance(chosen.get("reference_lines"), list)
                else (spec.get("reference_lines") or [])
            ),
            "active_view_id": chosen.get("id"),
            "active_view_label": chosen.get("label") or chosen.get("id") or "",
            "view_count": len(views),
        }

    return {
        "type": spec.get("type") or "line",
        "title": spec.get("title") or "数据分析图表",
        "subtitle": spec.get("subtitle") or "",
        "source_note": spec.get("source_note") or "",
        "footnote": spec.get("footnote") or "",
        "show_data_labels": bool(spec.get("show_data_labels", False)),
        "x_axis": spec.get("x_axis") or {"label": "", "categories": []},
        "y_axis": spec.get("y_axis") or {"label": "", "unit": ""},
        "y_axis_right": spec.get("y_axis_right") or {"label": "", "unit": ""},
        "series": spec.get("series") or [],
        "reference_lines": spec.get("reference_lines") or [],
        "active_view_id": None,
        "active_view_label": "",
        "view_count": 1,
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


def _draw_horizontal_dashed_line(
    draw: ImageDraw.ImageDraw,
    x0: float,
    x1: float,
    y: float,
    *,
    fill: tuple[int, int, int, int],
    width: int,
    dash_len: float,
    gap_len: float,
) -> None:
    cur = x0
    step = dash_len + gap_len
    while cur < x1:
        end = min(cur + dash_len, x1)
        draw.line((cur, y, end, y), fill=fill, width=width)
        cur += step


def _pick_data_label_indices(
    ser: dict[str, Any],
    *,
    n_cats: int,
    show_data_labels: bool,
) -> dict[int, str]:
    """Determine bounded {index: text} data labels for a categorical series."""
    raw_dl = ser.get("data_labels")
    data = ser.get("data") or []
    limit = min(n_cats, len(data))
    if isinstance(raw_dl, list):
        out: dict[int, str] = {}
        for idx in range(min(limit, len(raw_dl))):
            lbl = raw_dl[idx]
            if lbl and _extract_numeric_y(data[idx]) is not None:
                out[idx] = str(lbl)[:24]
                if len(out) >= 24:
                    break
        return out

    enabled = raw_dl is True or (show_data_labels and raw_dl is not False)
    if not enabled:
        return {}

    numeric_pts: list[tuple[int, float]] = []
    for idx in range(limit):
        yv = _extract_numeric_y(data[idx])
        if yv is not None:
            numeric_pts.append((idx, yv))
    if not numeric_pts:
        return {}

    if len(numeric_pts) <= 14:
        return {idx: _format_tick(yv) for idx, yv in numeric_pts}

    # For dense series, label key inflection/boundary points: first, min, max, last
    first_idx, first_val = numeric_pts[0]
    last_idx, last_val = numeric_pts[-1]
    min_idx, min_val = min(numeric_pts, key=lambda item: item[1])
    max_idx, max_val = max(numeric_pts, key=lambda item: item[1])
    key_pts: dict[int, str] = {}
    for idx, yv in (
        (first_idx, first_val),
        (min_idx, min_val),
        (max_idx, max_val),
        (last_idx, last_val),
    ):
        key_pts[idx] = _format_tick(yv)
    return key_pts


def render_chart_png(
    spec_or_raw: dict[str, Any] | bytes | str,
    *,
    width: int = CHART_DEFAULT_WIDTH,
    height: int = CHART_DEFAULT_HEIGHT,
    view_id: str | None = None,
) -> bytes:
    """Render a validated `.chart.json` v1/v2 spec (or specific view) to crisp HD PNG bytes."""
    full_spec = parse_chart_spec(spec_or_raw)
    spec = resolve_chart_view(full_spec, view_id=view_id)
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
    ref_line_color = (220, 38, 38, 195)
    pill_bg = (241, 245, 249, 255)

    # Outer frame
    draw.rectangle((scale, scale, w - scale - 1, h - scale - 1), outline=border_color, width=scale)

    pad_x = 36 * scale
    cursor_y = 24 * scale

    # Title (+ subtle active view pill on top-right for multi-view specs)
    draw.text((pad_x, cursor_y), spec["title"], font=font_title, fill=ink_primary)
    _, title_h = _text_size(draw, spec["title"], font_title)
    if spec.get("view_count", 1) > 1 and spec.get("active_view_label"):
        v_tag = str(spec["active_view_label"])
        vw, vh = _text_size(draw, v_tag, font_sub)
        pill_pad_x = 10 * scale
        pill_pad_y = 4 * scale
        rx1 = w - pad_x
        rx0 = rx1 - vw - pill_pad_x * 2
        ry0 = cursor_y + max(0, (title_h - vh) // 2 - pill_pad_y)
        ry1 = ry0 + vh + pill_pad_y * 2
        draw.rounded_rectangle(
            (rx0, ry0, rx1, ry1),
            radius=6 * scale,
            fill=pill_bg,
            outline=border_color,
            width=scale,
        )
        draw.text(
            (rx0 + pill_pad_x, ry0 + pill_pad_y - scale), v_tag, font=font_sub, fill=ink_muted
        )
    cursor_y += title_h + 6 * scale

    # Subtitle
    if spec["subtitle"]:
        draw.text((pad_x, cursor_y), spec["subtitle"], font=font_sub, fill=ink_muted)
        _, sub_h = _text_size(draw, spec["subtitle"], font_sub)
        cursor_y += sub_h + 8 * scale

    # Legend (horizontal wrapping, with inline v2 `badge` metric suffix)
    series_list = spec["series"]
    leg_x = pad_x
    leg_row_h = 20 * scale
    for idx, ser in enumerate(series_list):
        color = DEFAULT_PALETTE[idx % len(DEFAULT_PALETTE)]
        label = ser["name"] + (f" ({ser['unit']})" if ser.get("unit") else "")
        badge = str(ser.get("badge") or "").strip()
        tw, th = _text_size(draw, label, font_legend)
        bw = 0
        if badge:
            bw, _ = _text_size(draw, badge, font_legend)
        item_w = 24 * scale + tw + (bw + 8 * scale if badge else 0) + 18 * scale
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
        text_x = leg_x + 22 * scale
        draw.text((text_x, cy - th // 2 - scale), label, font=font_legend, fill=ink_primary)
        if badge:
            draw.text(
                (text_x + tw + 6 * scale, cy - th // 2 - scale),
                badge,
                font=font_legend,
                fill=(*color, 255),
            )
        leg_x += item_w
    cursor_y += leg_row_h + 12 * scale

    # Determine axes & margins (include reference line values so thresholds stay visible inside plot)
    reference_lines: list[dict[str, Any]] = list(spec.get("reference_lines") or [])
    has_right_axis = any(s.get("axis") == "right" for s in series_list) or any(
        r.get("axis") == "right" for r in reference_lines
    )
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

    for ref in reference_lines:
        r_val = _coerce_finite_float(ref.get("value"))
        if r_val is None:
            continue
        if ref.get("axis") == "right":
            right_vals.append(r_val)
        else:
            left_vals.append(r_val)

    y_left_lo, y_left_hi, y_left_ticks = _nice_range(left_vals, include_zero=left_has_bar)
    y_right_lo, y_right_hi, y_right_ticks = (
        _nice_range(right_vals, include_zero=right_has_bar) if has_right_axis else (0.0, 1.0, [])
    )

    footer_text = str(spec.get("footnote") or spec.get("source_note") or "").strip()
    left_margin = 84 * scale
    right_margin = (84 if has_right_axis else 36) * scale
    footer_h = (34 if footer_text else 18) * scale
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

        # X-axis category ticks (auto-thinned cleanly for dense daily series)
        max_labels = max(2, int(plot_w / (95 * scale)))
        step_x = max(1, math.ceil(n_cats / max_labels))
        for ci in range(0, n_cats, step_x):
            px = _cat_x(ci)
            label = str(categories[ci])[:16]
            tw, _ = _text_size(draw, label, font_axis)
            draw.line((px, plot_bottom, px, plot_bottom + 4 * scale), fill=axis_color, width=scale)
            tx = max(plot_left, min(plot_right - tw, px - tw / 2))
            draw.text((tx, plot_bottom + 8 * scale), label, font=font_axis, fill=ink_muted)

        show_labels_global = bool(spec.get("show_data_labels", False))

        # 1) Draw bar series first (grouped side-by-side)
        if bar_series:
            n_bars = len(bar_series)
            group_w = slot_w * 0.68
            single_w = max(4 * scale, group_w / max(1, n_bars) - 2 * scale)
            for b_pos, (orig_idx, ser) in enumerate(bar_series):
                color = DEFAULT_PALETTE[orig_idx % len(DEFAULT_PALETTE)]
                axis = ser.get("axis", "left")
                zero_y = max(plot_top, min(plot_bottom, _map_y(0.0, axis)))
                label_map = _pick_data_label_indices(
                    ser, n_cats=n_cats, show_data_labels=show_labels_global
                )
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
                    lbl = label_map.get(ci)
                    if lbl:
                        ltw, lth = _text_size(draw, lbl, font_pt)
                        lx = max(plot_left, min(plot_right - ltw, cx + single_w / 2 - ltw / 2))
                        ly = max(plot_top, top_y - lth - 4 * scale)
                        odraw.text((lx, ly), lbl, font=font_pt, fill=ink_primary)

        # 2) Draw area & line series on top (fast curve rendering for dense 500-2,500+ daily NAV series)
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
                    if len(seg) > 80:
                        odraw.line(seg, fill=(*color, 255), width=int(2.2 * scale))
                    else:
                        odraw.line(seg, fill=(*color, 255), width=int(2.5 * scale), joint="curve")
                # Markers only when point count is readable (skip for dense series)
                if n_cats <= 36:
                    mr = 3.5 * scale
                    for px, py in seg:
                        odraw.ellipse(
                            (px - mr, py - mr, px + mr, py + mr),
                            fill=(255, 255, 255, 255),
                            outline=(*color, 255),
                            width=2 * scale,
                        )

            label_map = _pick_data_label_indices(
                ser, n_cats=n_cats, show_data_labels=show_labels_global
            )
            for ci, lbl in label_map.items():
                yv = _extract_numeric_y(ser["data"][ci])
                if yv is None:
                    continue
                px = _cat_x(ci)
                py = _map_y(yv, axis)
                ltw, lth = _text_size(draw, lbl, font_pt)
                lx = max(plot_left + 2 * scale, min(plot_right - ltw - 2 * scale, px - ltw / 2))
                ly = max(plot_top + 2 * scale, py - lth - 7 * scale)
                odraw.rounded_rectangle(
                    (lx - 3 * scale, ly - scale, lx + ltw + 3 * scale, ly + lth + 2 * scale),
                    radius=3 * scale,
                    fill=(255, 255, 255, 215),
                )
                odraw.text((lx, ly), lbl, font=font_pt, fill=(*color, 255))

    # 3) Draw v2 horizontal reference threshold lines on top so they stay legible
    for ref in reference_lines:
        r_val = _coerce_finite_float(ref.get("value"))
        if r_val is None:
            continue
        r_axis = str(ref.get("axis") or "left")
        py = _map_y(r_val, r_axis)
        if py < plot_top - 2 * scale or py > plot_bottom + 2 * scale:
            continue
        if ref.get("style") == "solid":
            odraw.line(
                (plot_left, py, plot_right, py),
                fill=ref_line_color,
                width=int(1.6 * scale),
            )
        else:
            _draw_horizontal_dashed_line(
                odraw,
                plot_left,
                plot_right,
                py,
                fill=ref_line_color,
                width=int(1.6 * scale),
                dash_len=8.0 * scale,
                gap_len=5.0 * scale,
            )
        r_label = str(ref.get("label") or "").strip()
        if r_label:
            rtw, rth = _text_size(draw, r_label, font_pt)
            rx = max(plot_left + 6 * scale, plot_right - rtw - 8 * scale)
            ry = max(plot_top + 2 * scale, py - rth - 5 * scale)
            odraw.rounded_rectangle(
                (rx - 4 * scale, ry - 2 * scale, rx + rtw + 4 * scale, ry + rth + 2 * scale),
                radius=3 * scale,
                fill=(255, 255, 255, 230),
                outline=(220, 38, 38, 90),
                width=scale,
            )
            odraw.text((rx, ry), r_label, font=font_pt, fill=ref_line_color)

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

    # Footnote / source_note
    if footer_text:
        draw.text(
            (pad_x, h - footer_h + 6 * scale),
            footer_text,
            font=font_foot,
            fill=ink_muted,
        )

    composed = Image.alpha_composite(img, overlay).convert("RGB")
    final_img = composed.resize((out_w, out_h), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    final_img.save(buf, format="PNG", optimize=True)
    return buf.getvalue()
