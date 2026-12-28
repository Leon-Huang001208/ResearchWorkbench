"""Deterministic institutional-grade high-DPI `.chart.json` (v1/v2) PNG renderer.

Uses matplotlib's thread-safe OO Agg backend (`Figure` + `FigureCanvasAgg`) with
bundled `NotoSansSC-Regular.ttf` + macOS/Linux CJK font fallbacks to avoid tofu
boxes, and gracefully falls back to the pure-Python Pillow renderer in
`chart_spec.py` if matplotlib encounters an unexpected runtime error.
"""

from __future__ import annotations

import io
import math
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from core.observability import get_logger

from .chart_spec import (
    CHART_DEFAULT_HEIGHT,
    CHART_DEFAULT_WIDTH,
    CHART_SPEC_MAX_BYTES,
    ChartSpecError,
    _coerce_finite_float,
    _extract_numeric_y,
    _extract_scatter_xy,
    _format_tick,
    _nice_range,
    _pick_data_label_indices,
    parse_chart_spec,
    render_chart_png,
    resolve_chart_view,
)

log = get_logger(__name__)

CHART_DEFAULT_DPI = 200
CHART_MIN_DPI = 96
CHART_MAX_DPI = 360

# Institutional research color palette (colorblind-safe, crisp on white paper).
INSTITUTIONAL_PALETTE: tuple[str, ...] = (
    "#1D4ED8",  # Deep Blue
    "#0D9488",  # Teal
    "#D97706",  # Amber
    "#DC2626",  # Crimson
    "#7C3AED",  # Violet
    "#475569",  # Slate
    "#059669",  # Emerald
    "#E11D48",  # Rose
)

_INK_PRIMARY = "#0F172A"
_INK_SECONDARY = "#334155"
_INK_MUTED = "#64748B"
_GRID_COLOR = "#E2E8F0"
_AXIS_COLOR = "#94A3B8"
_REF_LINE_COLOR = "#DC2626"
_PILL_BG = "#F1F5F9"
_PILL_EDGE = "#CBD5E1"

_BUNDLED_CJK_FONT = (
    Path(__file__).resolve().parent.parent / "resources" / "fonts" / "NotoSansSC-Regular.ttf"
)
_SYSTEM_CJK_FONT_PATHS: tuple[Path, ...] = (
    Path("/System/Library/Fonts/PingFang.ttc"),
    Path("/System/Library/Fonts/STHeiti Light.ttc"),
    Path("/System/Library/Fonts/Hiragino Sans GB.ttc"),
    Path("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc"),
    Path("/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc"),
)
_CJK_FAMILY_PRIORITY: tuple[str, ...] = (
    "Noto Sans SC",
    "PingFang SC",
    "Hiragino Sans GB",
    "Heiti SC",
    "STHeiti",
    "Noto Sans CJK SC",
    "WenQuanYi Zen Hei",
    "Microsoft YaHei",
    "SimHei",
    "Arial Unicode MS",
    "DejaVu Sans",
)

_FONT_INIT_LOCK = threading.RLock()
_FONT_INITIALIZED = False
_PRIMARY_FONT_PATH: Path | None = None
_RESOLVED_FONT_FAMILIES: list[str] = ["DejaVu Sans"]

__all__ = [
    "CHART_DEFAULT_DPI",
    "INSTITUTIONAL_PALETTE",
    "RenderedChart",
    "render_chart_file",
    "render_chart_spec",
    "render_chart_spec_png",
    "resolve_cjk_font_stack",
]


@dataclass(slots=True)
class RenderedChart:
    """High-DPI rendered chart PNG bytes plus normalized caption/footnote metadata."""

    png_bytes: bytes
    width: int
    height: int
    dpi: int
    title: str
    subtitle: str
    footnote: str
    source_note: str
    active_view_id: str | None
    active_view_label: str
    engine: Literal["matplotlib", "pillow"]


def resolve_cjk_font_stack() -> tuple[Path | None, list[str]]:
    """Register bundled CJK TTF with matplotlib and return (primary_font_path, family_chain)."""
    global _FONT_INITIALIZED, _PRIMARY_FONT_PATH, _RESOLVED_FONT_FAMILIES
    with _FONT_INIT_LOCK:
        if _FONT_INITIALIZED:
            return _PRIMARY_FONT_PATH, list(_RESOLVED_FONT_FAMILIES)

        import matplotlib
        from matplotlib import font_manager

        families: list[str] = []
        primary_path: Path | None = None

        candidates = (_BUNDLED_CJK_FONT, *_SYSTEM_CJK_FONT_PATHS)
        for path in candidates:
            if not path.is_file():
                continue
            try:
                font_manager.fontManager.addfont(str(path))
                prop = font_manager.FontProperties(fname=str(path))
                name = prop.get_name()
                if name and name not in families:
                    families.append(name)
                if primary_path is None:
                    primary_path = path
                    break
            except Exception as exc:  # noqa: BLE001
                log.debug(
                    "fingpt_chart_font_register_skipped",
                    font_path=path.name,
                    error_type=type(exc).__name__,
                )

        installed_names = {f.name for f in font_manager.fontManager.ttflist}
        for fam in _CJK_FAMILY_PRIORITY:
            if fam in installed_names and fam not in families:
                families.append(fam)
        if "DejaVu Sans" not in families:
            families.append("DejaVu Sans")

        matplotlib.rcParams["font.family"] = "sans-serif"
        matplotlib.rcParams["font.sans-serif"] = families
        matplotlib.rcParams["axes.unicode_minus"] = False

        _PRIMARY_FONT_PATH = primary_path
        _RESOLVED_FONT_FAMILIES = families
        _FONT_INITIALIZED = True
        return _PRIMARY_FONT_PATH, list(_RESOLVED_FONT_FAMILIES)


def _make_font_props(
    primary_path: Path | None,
    families: list[str],
    *,
    size: float,
    weight: str = "normal",
) -> Any:
    from matplotlib.font_manager import FontProperties

    if primary_path is not None:
        return FontProperties(fname=str(primary_path), size=size, weight=weight)
    return FontProperties(family=families, size=size, weight=weight)


def _format_axis_header(axis_cfg: dict[str, Any]) -> str:
    label = str(axis_cfg.get("label") or "").strip()
    unit = str(axis_cfg.get("unit") or "").strip()
    if label and unit:
        return f"{label} ({unit})"
    return label or (f"({unit})" if unit else "")


def _render_matplotlib_png(
    spec: dict[str, Any],
    *,
    width: int,
    height: int,
    dpi: int,
) -> bytes:
    """Render a resolved single-view chart payload to high-DPI PNG bytes via OO Agg Figure."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.lines import Line2D
    from matplotlib.patches import Patch
    from matplotlib.ticker import FixedLocator, FuncFormatter

    primary_path, families = resolve_cjk_font_stack()

    fig_w_in = width / float(dpi)
    fig_h_in = height / float(dpi)
    # Keep typography crisp and legible across arbitrary DPI/size requests by scaling to figure height.
    base_pt = max(6.2, min(11.5, fig_h_in * 2.55))

    fp_title = _make_font_props(primary_path, families, size=base_pt * 1.45, weight="bold")
    fp_sub = _make_font_props(primary_path, families, size=base_pt * 0.92)
    fp_legend = _make_font_props(primary_path, families, size=base_pt * 0.88)
    fp_axis = _make_font_props(primary_path, families, size=base_pt * 0.84)
    fp_axis_title = _make_font_props(primary_path, families, size=base_pt * 0.86, weight="bold")
    fp_data_lbl = _make_font_props(primary_path, families, size=base_pt * 0.76)
    fp_foot = _make_font_props(primary_path, families, size=base_pt * 0.78)

    fig = Figure(figsize=(fig_w_in, fig_h_in), dpi=dpi, facecolor="#FFFFFF")
    canvas = FigureCanvasAgg(fig)

    series_list: list[dict[str, Any]] = list(spec.get("series") or [])
    reference_lines: list[dict[str, Any]] = list(spec.get("reference_lines") or [])
    has_right_axis = any(s.get("axis") == "right" for s in series_list) or any(
        r.get("axis") == "right" for r in reference_lines
    )
    subtitle = str(spec.get("subtitle") or "").strip()
    footer_text = str(spec.get("footnote") or spec.get("source_note") or "").strip()
    x_label = str((spec.get("x_axis") or {}).get("label") or "").strip()

    # Reserve clean institutional whitespace for header, legend, axes, and footnote.
    legend_rows = max(1, math.ceil(len(series_list) / 4))
    has_y_hdr = bool(
        _format_axis_header(spec.get("y_axis") or {})
        or (has_right_axis and _format_axis_header(spec.get("y_axis_right") or {}))
    )
    top_margin = (
        0.79
        - (0.048 if subtitle else 0.0)
        - (0.032 if has_y_hdr else 0.0)
        - max(0, legend_rows - 1) * 0.048
    )
    top_margin = max(0.58, min(0.81, top_margin))
    bottom_margin = 0.13 + (0.055 if footer_text else 0.0) + (0.055 if x_label else 0.0)
    left_margin = 0.095
    right_margin = 0.905 if has_right_axis else 0.965

    ax = fig.add_axes(
        (left_margin, bottom_margin, right_margin - left_margin, top_margin - bottom_margin)
    )
    ax.set_facecolor("#FFFFFF")
    ax_right = ax.twinx() if has_right_axis else None

    # Compute clean axis ranges including reference lines so thresholds never clip.
    left_vals: list[float] = []
    right_vals: list[float] = []
    left_has_bar = False
    right_has_bar = False
    for ser in series_list:
        is_right = ser.get("axis") == "right"
        target = right_vals if is_right else left_vals
        if ser.get("type") == "bar":
            if is_right:
                right_has_bar = True
            else:
                left_has_bar = True
        for pt in ser.get("data") or []:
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
    ax.set_ylim(y_left_lo, y_left_hi)
    ax.yaxis.set_major_locator(FixedLocator(y_left_ticks))
    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _pos: _format_tick(v)))

    if ax_right is not None:
        y_right_lo, y_right_hi, y_right_ticks = _nice_range(right_vals, include_zero=right_has_bar)
        ax_right.set_ylim(y_right_lo, y_right_hi)
        ax_right.yaxis.set_major_locator(FixedLocator(y_right_ticks))
        ax_right.yaxis.set_major_formatter(FuncFormatter(lambda v, _pos: _format_tick(v)))
    else:
        y_right_lo, y_right_hi = 0.0, 1.0

    # Institutional gridlines & despined look
    ax.grid(axis="y", color=_GRID_COLOR, linewidth=0.75, zorder=0)
    ax.set_axisbelow(True)
    ax.spines["top"].set_visible(False)
    ax.spines["right"].set_visible(False)
    ax.spines["left"].set_color(_AXIS_COLOR)
    ax.spines["left"].set_linewidth(0.8)
    ax.spines["bottom"].set_color(_AXIS_COLOR)
    ax.spines["bottom"].set_linewidth(0.8)
    ax.tick_params(axis="both", colors=_INK_MUTED, length=3, width=0.7)
    for tick_lbl in ax.get_yticklabels():
        tick_lbl.set_fontproperties(fp_axis)
        tick_lbl.set_color(_INK_MUTED)

    if ax_right is not None:
        ax_right.spines["top"].set_visible(False)
        ax_right.spines["left"].set_visible(False)
        ax_right.spines["bottom"].set_visible(False)
        ax_right.spines["right"].set_color(_AXIS_COLOR)
        ax_right.spines["right"].set_linewidth(0.8)
        ax_right.tick_params(axis="y", colors=_INK_MUTED, length=3, width=0.7)
        for tick_lbl in ax_right.get_yticklabels():
            tick_lbl.set_fontproperties(fp_axis)
            tick_lbl.set_color(_INK_MUTED)

    # Zero baseline emphasis when left axis crosses zero
    if y_left_lo < 0.0 < y_left_hi:
        ax.axhline(0.0, color=_AXIS_COLOR, linewidth=0.9, zorder=1)

    # Plot series
    is_scatter = spec.get("type") == "scatter" or all(
        s.get("type") == "scatter" for s in series_list
    )
    show_labels_global = bool(spec.get("show_data_labels", False))

    if is_scatter:
        all_x: list[float] = []
        parsed_scatter: list[tuple[int, dict[str, Any], list[tuple[float, float, str]]]] = []
        for idx, ser in enumerate(series_list):
            pts: list[tuple[float, float, str]] = []
            for p_idx, raw_pt in enumerate(ser.get("data") or []):
                xy = _extract_scatter_xy(raw_pt, float(p_idx))
                if xy is not None:
                    pts.append(xy)
                    all_x.append(xy[0])
            parsed_scatter.append((idx, ser, pts))

        x_lo, x_hi, x_ticks = _nice_range(all_x, include_zero=False)
        ax.set_xlim(x_lo, x_hi)
        ax.xaxis.set_major_locator(FixedLocator(x_ticks))
        ax.xaxis.set_major_formatter(FuncFormatter(lambda v, _pos: _format_tick(v)))
        ax.grid(axis="x", color=_GRID_COLOR, linewidth=0.6, linestyle=":", zorder=0)

        labeled_total = sum(1 for _, _, pts in parsed_scatter for _, _, lbl in pts if lbl)
        for idx, ser, pts in parsed_scatter:
            color = INSTITUTIONAL_PALETTE[idx % len(INSTITUTIONAL_PALETTE)]
            target_ax = ax_right if (ser.get("axis") == "right" and ax_right is not None) else ax
            if not pts:
                continue
            xs = [p[0] for p in pts]
            ys = [p[1] for p in pts]
            target_ax.scatter(
                xs,
                ys,
                s=44,
                color=color,
                alpha=0.78,
                edgecolors=color,
                linewidths=1.1,
                zorder=4,
            )
            if labeled_total <= 16:
                for vx, vy, lbl in pts:
                    if lbl:
                        target_ax.annotate(
                            lbl[:20],
                            (vx, vy),
                            xytext=(5, 3),
                            textcoords="offset points",
                            fontproperties=fp_data_lbl,
                            color=_INK_PRIMARY,
                            zorder=6,
                        )
    else:
        categories = list((spec.get("x_axis") or {}).get("categories") or [])
        n_cats = max(
            len(categories), max((len(s.get("data") or []) for s in series_list), default=1), 1
        )
        while len(categories) < n_cats:
            categories.append(str(len(categories) + 1))

        bar_series = [(i, s) for i, s in enumerate(series_list) if s.get("type") == "bar"]
        has_bars = bool(bar_series)

        # 1) Bar series (grouped side-by-side)
        if bar_series:
            n_bars = len(bar_series)
            group_w = 0.66
            bar_w = group_w / max(1, n_bars)
            for b_pos, (orig_idx, ser) in enumerate(bar_series):
                color = INSTITUTIONAL_PALETTE[orig_idx % len(INSTITUTIONAL_PALETTE)]
                target_ax = (
                    ax_right if (ser.get("axis") == "right" and ax_right is not None) else ax
                )
                offset = -group_w / 2.0 + (b_pos + 0.5) * bar_w
                xs_bar: list[float] = []
                ys_bar: list[float] = []
                for ci in range(min(n_cats, len(ser.get("data") or []))):
                    yv = _extract_numeric_y(ser["data"][ci])
                    if yv is None:
                        continue
                    xs_bar.append(ci + offset)
                    ys_bar.append(yv)
                if xs_bar:
                    target_ax.bar(
                        xs_bar,
                        ys_bar,
                        width=bar_w * 0.88,
                        color=color,
                        alpha=0.86,
                        edgecolor="none",
                        zorder=3,
                    )
                label_map = _pick_data_label_indices(
                    ser, n_cats=n_cats, show_data_labels=show_labels_global
                )
                for ci, lbl in label_map.items():
                    yv = _extract_numeric_y(ser["data"][ci])
                    if yv is None:
                        continue
                    va = "bottom" if yv >= 0 else "top"
                    dy = 3 if yv >= 0 else -4
                    target_ax.annotate(
                        lbl,
                        (ci + offset, yv),
                        xytext=(0, dy),
                        textcoords="offset points",
                        ha="center",
                        va=va,
                        fontproperties=fp_data_lbl,
                        color=_INK_PRIMARY,
                        zorder=6,
                    )

        # 2) Line & area series
        for orig_idx, ser in enumerate(series_list):
            stype = ser.get("type")
            if stype not in {"line", "area"}:
                continue
            color = INSTITUTIONAL_PALETTE[orig_idx % len(INSTITUTIONAL_PALETTE)]
            target_ax = ax_right if (ser.get("axis") == "right" and ax_right is not None) else ax
            y_lo_cur, y_hi_cur = (
                (y_right_lo, y_right_hi) if target_ax is ax_right else (y_left_lo, y_left_hi)
            )
            base_y = max(y_lo_cur, min(y_hi_cur, 0.0))

            segments: list[tuple[list[float], list[float]]] = []
            cur_x: list[float] = []
            cur_y: list[float] = []
            for ci in range(min(n_cats, len(ser.get("data") or []))):
                yv = _extract_numeric_y(ser["data"][ci])
                if yv is None:
                    if cur_x:
                        segments.append((cur_x, cur_y))
                        cur_x, cur_y = [], []
                    continue
                cur_x.append(float(ci))
                cur_y.append(yv)
            if cur_x:
                segments.append((cur_x, cur_y))

            lw = 1.55 if n_cats > 120 else 2.0
            use_markers = n_cats <= 36
            for seg_x, seg_y in segments:
                if stype == "area" and len(seg_x) >= 2:
                    target_ax.fill_between(
                        seg_x,
                        seg_y,
                        base_y,
                        color=color,
                        alpha=0.14,
                        zorder=2,
                    )
                if len(seg_x) >= 2:
                    target_ax.plot(
                        seg_x,
                        seg_y,
                        color=color,
                        linewidth=lw,
                        marker="o" if use_markers else None,
                        markersize=4.0 if use_markers else 0,
                        markerfacecolor="#FFFFFF",
                        markeredgecolor=color,
                        markeredgewidth=1.4,
                        solid_capstyle="round",
                        solid_joinstyle="round",
                        zorder=4,
                    )
                elif len(seg_x) == 1:
                    target_ax.scatter(
                        seg_x,
                        seg_y,
                        s=28,
                        color="#FFFFFF",
                        edgecolors=color,
                        linewidths=1.6,
                        zorder=4,
                    )

            label_map = _pick_data_label_indices(
                ser, n_cats=n_cats, show_data_labels=show_labels_global
            )
            for ci, lbl in label_map.items():
                yv = _extract_numeric_y(ser["data"][ci])
                if yv is None:
                    continue
                target_ax.annotate(
                    lbl,
                    (float(ci), yv),
                    xytext=(0, 6),
                    textcoords="offset points",
                    ha="center",
                    va="bottom",
                    fontproperties=fp_data_lbl,
                    color=color,
                    bbox={
                        "boxstyle": "round,pad=0.18",
                        "facecolor": "#FFFFFF",
                        "edgecolor": "none",
                        "alpha": 0.82,
                    },
                    zorder=6,
                )

        # Clean X-axis bounds & auto-thinned category ticks
        if has_bars or n_cats == 1:
            ax.set_xlim(-0.55, n_cats - 0.45)
        else:
            pad_x = max(0.15, (n_cats - 1) * 0.015)
            ax.set_xlim(-pad_x, (n_cats - 1) + pad_x)

        max_ticks = max(2, min(10, int(width / 125)))
        step_x = max(1, math.ceil(n_cats / max_ticks))
        tick_indices = list(range(0, n_cats, step_x))
        if n_cats > 2 and (n_cats - 1) - tick_indices[-1] >= max(1, int(step_x * 0.65)):
            tick_indices.append(n_cats - 1)
        ax.xaxis.set_major_locator(FixedLocator(tick_indices))
        ax.set_xticklabels([str(categories[ci])[:16] for ci in tick_indices])

    for tick_lbl in ax.get_xticklabels():
        tick_lbl.set_fontproperties(fp_axis)
        tick_lbl.set_color(_INK_MUTED)

    # Reference threshold lines on top
    for ref in reference_lines:
        r_val = _coerce_finite_float(ref.get("value"))
        if r_val is None:
            continue
        target_ax = ax_right if (ref.get("axis") == "right" and ax_right is not None) else ax
        linestyle = "-" if ref.get("style") == "solid" else "--"
        target_ax.axhline(
            r_val,
            color=_REF_LINE_COLOR,
            linestyle=linestyle,
            linewidth=1.15,
            alpha=0.85,
            zorder=5,
        )
        r_label = str(ref.get("label") or "").strip()
        if r_label:
            x0, x1 = ax.get_xlim()
            target_ax.annotate(
                r_label,
                (x1 - (x1 - x0) * 0.01, r_val),
                xytext=(-4, 4),
                textcoords="offset points",
                ha="right",
                va="bottom",
                fontproperties=fp_data_lbl,
                color=_REF_LINE_COLOR,
                bbox={
                    "boxstyle": "round,pad=0.22",
                    "facecolor": "#FFFFFF",
                    "edgecolor": "#FCA5A5",
                    "linewidth": 0.6,
                    "alpha": 0.92,
                },
                zorder=7,
            )

    # Axis titles positioned cleanly above top-left / top-right corners (institutional style)
    left_hdr = _format_axis_header(spec.get("y_axis") or {})
    if left_hdr:
        ax.text(
            0.0,
            1.025,
            left_hdr,
            transform=ax.transAxes,
            ha="left",
            va="bottom",
            fontproperties=fp_axis_title,
            color=_INK_MUTED,
        )
    if ax_right is not None:
        right_hdr = _format_axis_header(spec.get("y_axis_right") or {})
        if right_hdr:
            ax.text(
                1.0,
                1.025,
                right_hdr,
                transform=ax.transAxes,
                ha="right",
                va="bottom",
                fontproperties=fp_axis_title,
                color=_INK_MUTED,
            )
    if x_label:
        ax.set_xlabel(x_label, fontproperties=fp_axis_title, color=_INK_MUTED, labelpad=6)

    # Title, subtitle, active multi-view pill, and unified top legend
    fig.text(
        0.04,
        0.955,
        str(spec.get("title") or "数据分析图表"),
        ha="left",
        va="top",
        fontproperties=fp_title,
        color=_INK_PRIMARY,
    )
    if int(spec.get("view_count") or 1) > 1 and spec.get("active_view_label"):
        fig.text(
            0.965,
            0.952,
            str(spec["active_view_label"]),
            ha="right",
            va="top",
            fontproperties=fp_sub,
            color=_INK_SECONDARY,
            bbox={
                "boxstyle": "round,pad=0.3",
                "facecolor": _PILL_BG,
                "edgecolor": _PILL_EDGE,
                "linewidth": 0.7,
            },
        )
    if subtitle:
        fig.text(
            0.04,
            0.895,
            subtitle,
            ha="left",
            va="top",
            fontproperties=fp_sub,
            color=_INK_MUTED,
        )

    handles: list[Any] = []
    labels: list[str] = []
    for idx, ser in enumerate(series_list):
        color = INSTITUTIONAL_PALETTE[idx % len(INSTITUTIONAL_PALETTE)]
        name = str(ser.get("name") or f"系列 {idx + 1}")
        unit = str(ser.get("unit") or "").strip()
        badge = str(ser.get("badge") or "").strip()
        lbl = f"{name} ({unit})" if unit else name
        if badge:
            lbl = f"{lbl}  [{badge}]"
        stype = ser.get("type")
        if stype == "bar":
            handles.append(Patch(facecolor=color, edgecolor="none", alpha=0.86))
        elif stype == "scatter":
            handles.append(
                Line2D([0], [0], marker="o", linestyle="None", color=color, markersize=5.5)
            )
        else:
            handles.append(
                Line2D(
                    [0],
                    [0],
                    color=color,
                    linewidth=2.0,
                    marker="o",
                    markersize=3.8,
                    markerfacecolor="#FFFFFF",
                    markeredgecolor=color,
                    markeredgewidth=1.2,
                )
            )
        labels.append(lbl)

    if handles:
        leg_y = 0.855 if subtitle else 0.892
        fig.legend(
            handles,
            labels,
            loc="upper left",
            bbox_to_anchor=(0.035, leg_y),
            ncol=min(4, len(handles)),
            frameon=False,
            prop=fp_legend,
            labelcolor=_INK_PRIMARY,
            handlelength=1.6,
            columnspacing=1.2,
            borderaxespad=0.0,
        )

    if footer_text:
        fig.text(
            0.04,
            0.022,
            footer_text,
            ha="left",
            va="bottom",
            fontproperties=fp_foot,
            color=_INK_MUTED,
        )

    buf = io.BytesIO()
    canvas.print_png(buf)
    raw_png = buf.getvalue()
    # Ensure exact DPI metadata is embedded in PNG pHYs chunk via savefig-compatible buffer
    # (FigureCanvasAgg.print_png uses figure.dpi automatically in matplotlib >= 3.x).
    return raw_png


def render_chart_spec(
    spec_or_raw: dict[str, Any] | bytes | str,
    *,
    width: int = CHART_DEFAULT_WIDTH,
    height: int = CHART_DEFAULT_HEIGHT,
    dpi: int = CHART_DEFAULT_DPI,
    view_id: str | None = None,
) -> RenderedChart:
    """Validate & render a `.chart.json` v1/v2 spec into a high-DPI institutional PNG."""
    full_spec = parse_chart_spec(spec_or_raw)
    resolved = resolve_chart_view(full_spec, view_id=view_id)
    out_w = max(480, min(2400, int(width)))
    out_h = max(300, min(1600, int(height)))
    out_dpi = max(CHART_MIN_DPI, min(CHART_MAX_DPI, int(dpi)))

    engine: Literal["matplotlib", "pillow"] = "matplotlib"
    try:
        png_bytes = _render_matplotlib_png(resolved, width=out_w, height=out_h, dpi=out_dpi)
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "fingpt_chart_matplotlib_fallback",
            chart_type=resolved.get("type"),
            error_type=type(exc).__name__,
        )
        engine = "pillow"
        png_bytes = render_chart_png(full_spec, width=out_w, height=out_h, view_id=view_id)

    return RenderedChart(
        png_bytes=png_bytes,
        width=out_w,
        height=out_h,
        dpi=out_dpi,
        title=str(resolved.get("title") or ""),
        subtitle=str(resolved.get("subtitle") or ""),
        footnote=str(resolved.get("footnote") or ""),
        source_note=str(resolved.get("source_note") or ""),
        active_view_id=resolved.get("active_view_id"),
        active_view_label=str(resolved.get("active_view_label") or ""),
        engine=engine,
    )


def render_chart_spec_png(
    spec_or_raw: dict[str, Any] | bytes | str,
    *,
    width: int = CHART_DEFAULT_WIDTH,
    height: int = CHART_DEFAULT_HEIGHT,
    dpi: int = CHART_DEFAULT_DPI,
    view_id: str | None = None,
) -> bytes:
    """Render a `.chart.json` v1/v2 spec directly to high-DPI PNG bytes."""
    return render_chart_spec(
        spec_or_raw,
        width=width,
        height=height,
        dpi=dpi,
        view_id=view_id,
    ).png_bytes


def render_chart_file(
    path: Path,
    *,
    width: int = CHART_DEFAULT_WIDTH,
    height: int = CHART_DEFAULT_HEIGHT,
    dpi: int = CHART_DEFAULT_DPI,
    view_id: str | None = None,
) -> RenderedChart:
    """Read, validate, and render a `.chart.json` file from disk safely."""
    if not path.is_file():
        raise ChartSpecError(f"图表文件不存在：{path.name}", "chart_file_not_found")
    size = path.stat().st_size
    if size <= 0 or size > CHART_SPEC_MAX_BYTES:
        raise ChartSpecError(
            f"图表规格文件大小超出限制 ({CHART_SPEC_MAX_BYTES} bytes)",
            "chart_spec_too_large",
        )
    return render_chart_spec(
        path.read_bytes(),
        width=width,
        height=height,
        dpi=dpi,
        view_id=view_id,
    )
