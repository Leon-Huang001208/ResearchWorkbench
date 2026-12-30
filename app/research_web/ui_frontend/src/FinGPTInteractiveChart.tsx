import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Button } from './components';
import { ShellIcon } from './icons';
import type {
  ChartDataPoint,
  ChartReferenceLineSpec,
  ChartSeriesSpec,
  ChartViewSpec,
  FinGPTM2Api,
  InteractiveChartSpec,
  WorkspaceFileItem,
} from './fingpt-m2-types';

const SERIES_COLOR_VARS = [
  'var(--fg-chart-c1)',
  'var(--fg-chart-c2)',
  'var(--fg-chart-c3)',
  'var(--fg-chart-c4)',
  'var(--fg-chart-c5)',
  'var(--fg-chart-c6)',
] as const;

const VALID_CHART_TYPES = new Set(['line', 'bar', 'dual_axis', 'area', 'scatter']);
const MAX_POINTS = 2500;
const MAX_VIEWS = 8;
const MAX_REF_LINES = 8;

function normalizeChartType(raw: unknown): InteractiveChartSpec['type'] {
  const s = String(raw || 'line').trim().toLowerCase();
  return (VALID_CHART_TYPES.has(s) ? s : 'line') as InteractiveChartSpec['type'];
}

function normalizeSeriesList(rawSeries: unknown): ChartSeriesSpec[] {
  if (!Array.isArray(rawSeries)) return [];
  return rawSeries
    .slice(0, 12)
    .map((entry, idx): ChartSeriesSpec | null => {
      if (!entry || typeof entry !== 'object' || Array.isArray(entry)) return null;
      const e = entry as Record<string, unknown>;
      const data = Array.isArray(e.data) ? (e.data.slice(0, MAX_POINTS) as ChartDataPoint[]) : [];
      if (!data.length) return null;
      const stRaw = String(e.type || '').trim().toLowerCase();
      const seriesType = (['line', 'bar', 'area', 'scatter'].includes(stRaw) ? stRaw : undefined) as
        | ChartSeriesSpec['type']
        | undefined;
      const badge = typeof e.badge === 'string' && e.badge.trim() ? e.badge.trim().slice(0, 32) : undefined;
      let dataLabels: ChartSeriesSpec['data_labels'];
      if (typeof e.data_labels === 'boolean') {
        dataLabels = e.data_labels;
      } else if (Array.isArray(e.data_labels)) {
        dataLabels = e.data_labels.slice(0, MAX_POINTS).map((item) =>
          item == null ? null : typeof item === 'number' ? item : String(item),
        );
      }
      const isBenchmark = Boolean(e.is_benchmark);
      const rawStyle = String(e.style || '').trim().toLowerCase();
      const seriesStyle = rawStyle === 'dashed' || rawStyle === 'solid' ? rawStyle : undefined;
      return {
        name: String(e.name || `系列 ${idx + 1}`).trim(),
        data,
        axis: e.axis === 'right' ? 'right' : 'left',
        unit: e.unit ? String(e.unit) : undefined,
        type: seriesType,
        ...(badge ? { badge } : {}),
        ...(dataLabels !== undefined ? { data_labels: dataLabels } : {}),
        ...(isBenchmark ? { is_benchmark: true } : {}),
        ...(seriesStyle ? { style: seriesStyle } : {}),
      };
    })
    .filter((item): item is ChartSeriesSpec => item !== null);
}

function normalizeReferenceLines(raw: unknown): ChartReferenceLineSpec[] | undefined {
  if (!Array.isArray(raw) || !raw.length) return undefined;
  const out = raw
    .slice(0, MAX_REF_LINES)
    .map((entry): ChartReferenceLineSpec | null => {
      if (!entry || typeof entry !== 'object' || Array.isArray(entry)) return null;
      const e = entry as Record<string, unknown>;
      const val = Number(e.value);
      if (!Number.isFinite(val)) return null;
      const label = typeof e.label === 'string' && e.label.trim() ? e.label.trim().slice(0, 64) : undefined;
      const style = String(e.style || 'dashed').trim().toLowerCase() === 'solid' ? 'solid' : 'dashed';
      return {
        value: val,
        ...(label ? { label } : {}),
        axis: e.axis === 'right' ? 'right' : 'left',
        style,
      };
    })
    .filter((item): item is ChartReferenceLineSpec => item !== null);
  return out.length ? out : undefined;
}

function normalizeAxis(rawAxis: unknown, fallbackLabel?: unknown, fallbackCategories?: unknown) {
  const rec = rawAxis && typeof rawAxis === 'object' && !Array.isArray(rawAxis) ? (rawAxis as Record<string, unknown>) : {};
  const label = rec.label ? String(rec.label) : fallbackLabel ? String(fallbackLabel) : undefined;
  const unit = rec.unit ? String(rec.unit) : undefined;
  const rawCats = Array.isArray(rec.categories) ? rec.categories : Array.isArray(fallbackCategories) ? fallbackCategories : undefined;
  const categories = rawCats
    ? rawCats.slice(0, MAX_POINTS).map((c) => (typeof c === 'number' ? c : String(c ?? '')))
    : undefined;
  return {
    ...(label ? { label } : {}),
    ...(unit ? { unit } : {}),
    ...(categories ? { categories } : {}),
  };
}

function normalizeViews(rawViews: unknown, fallbackType: InteractiveChartSpec['type']): ChartViewSpec[] | undefined {
  if (!Array.isArray(rawViews) || !rawViews.length) return undefined;
  const out = rawViews
    .slice(0, MAX_VIEWS)
    .map((entry, idx): ChartViewSpec | null => {
      if (!entry || typeof entry !== 'object' || Array.isArray(entry)) return null;
      const e = entry as Record<string, unknown>;
      const series = normalizeSeriesList(e.series);
      if (!series.length) return null;
      const id = String(e.id || `view_${idx + 1}`).trim();
      const label = String(e.label || id).trim();
      const viewType = e.type || e.chart_type ? normalizeChartType(e.type || e.chart_type) : fallbackType;
      const xAxis = normalizeAxis(e.x_axis, undefined, e.categories);
      const yAxis = normalizeAxis(e.y_axis, e.y_label);
      const hasRight = Boolean(e.y_axis_right || e.y2_label);
      const yAxisRight = hasRight ? normalizeAxis(e.y_axis_right, e.y2_label) : undefined;
      const refLines = normalizeReferenceLines(e.reference_lines);
      return {
        id,
        label,
        type: viewType,
        subtitle: e.subtitle ? String(e.subtitle).trim() : undefined,
        footnote: e.footnote ? String(e.footnote).trim().slice(0, 320) : undefined,
        source_note: e.source_note ? String(e.source_note).trim() : undefined,
        ...(typeof e.show_data_labels === 'boolean' ? { show_data_labels: e.show_data_labels } : {}),
        ...(Object.keys(xAxis).length ? { x_axis: xAxis } : {}),
        ...(Object.keys(yAxis).length ? { y_axis: yAxis } : {}),
        ...(yAxisRight && Object.keys(yAxisRight).length ? { y_axis_right: yAxisRight } : {}),
        series,
        ...(refLines ? { reference_lines: refLines } : {}),
      };
    })
    .filter((item): item is ChartViewSpec => item !== null);
  return out.length ? out : undefined;
}

export function parseInteractiveChartSpec(raw: unknown): InteractiveChartSpec | null {
  let obj: unknown = raw;
  if (typeof obj === 'string') {
    try {
      obj = JSON.parse(obj);
    } catch {
      return null;
    }
  }
  if (!obj || typeof obj !== 'object' || Array.isArray(obj)) return null;
  const rec = obj as Record<string, unknown>;
  const baseType = normalizeChartType(rec.type || rec.chart_type || 'line');
  const views = normalizeViews(rec.views, baseType);
  const defaultViewId = typeof rec.default_view === 'string' ? rec.default_view.trim() : undefined;
  const resolvedDefaultView = views?.find((v) => v.id === defaultViewId) || views?.[0];

  let series = normalizeSeriesList(rec.series);
  if (!series.length && resolvedDefaultView) {
    series = resolvedDefaultView.series;
  }
  if (!series.length) return null;

  const xAxis = normalizeAxis(rec.x_axis, undefined, rec.categories);
  const yAxis = normalizeAxis(rec.y_axis, rec.y_label);
  const hasRight = Boolean(rec.y_axis_right || rec.y2_label);
  const yAxisRight = hasRight ? normalizeAxis(rec.y_axis_right, rec.y2_label) : undefined;
  const referenceLines = normalizeReferenceLines(rec.reference_lines) || resolvedDefaultView?.reference_lines;
  const footnote = typeof rec.footnote === 'string' && rec.footnote.trim() ? rec.footnote.trim().slice(0, 320) : undefined;
  const sourceNote = typeof rec.source_note === 'string' && rec.source_note.trim() ? rec.source_note.trim() : undefined;
  const hasV2 = Boolean(views?.length || referenceLines?.length || footnote || rec.show_data_labels || series.some((s) => s.badge || s.data_labels !== undefined));

  return {
    version: typeof rec.version === 'number' ? rec.version : hasV2 ? 2 : 1,
    type: rec.type || rec.chart_type ? baseType : resolvedDefaultView?.type || baseType,
    title: String(rec.title || '交互图表').trim(),
    subtitle: rec.subtitle ? String(rec.subtitle).trim() : resolvedDefaultView?.subtitle,
    x_axis: Object.keys(xAxis).length ? xAxis : resolvedDefaultView?.x_axis || {},
    y_axis: Object.keys(yAxis).length ? yAxis : resolvedDefaultView?.y_axis || {},
    ...(yAxisRight && Object.keys(yAxisRight).length
      ? { y_axis_right: yAxisRight }
      : resolvedDefaultView?.y_axis_right
        ? { y_axis_right: resolvedDefaultView.y_axis_right }
        : {}),
    series,
    ...(referenceLines ? { reference_lines: referenceLines } : {}),
    ...(typeof rec.show_data_labels === 'boolean' ? { show_data_labels: rec.show_data_labels } : {}),
    ...(views ? { views } : {}),
    ...(defaultViewId ? { default_view: defaultViewId } : views ? { default_view: views[0].id } : {}),
    ...(footnote ? { footnote } : {}),
    ...(sourceNote ? { source_note: sourceNote } : {}),
  };
}

function extractNumericY(pt: ChartDataPoint): number | null {
  if (typeof pt === 'number') return Number.isFinite(pt) ? pt : null;
  if (pt == null) return null;
  if (Array.isArray(pt)) {
    const n = Number(pt[1]);
    return Number.isFinite(n) ? n : null;
  }
  if (typeof pt === 'object' && 'y' in pt) {
    const n = Number(pt.y);
    return Number.isFinite(n) ? n : null;
  }
  return null;
}

function extractNumericX(pt: ChartDataPoint, fallbackIdx: number): number {
  if (Array.isArray(pt)) {
    const n = Number(pt[0]);
    return Number.isFinite(n) ? n : fallbackIdx;
  }
  if (pt && typeof pt === 'object' && 'x' in pt) {
    const n = Number(pt.x);
    return Number.isFinite(n) ? n : fallbackIdx;
  }
  return fallbackIdx;
}

function extractPointLabel(pt: ChartDataPoint, fallback: string): string {
  if (pt && typeof pt === 'object' && !Array.isArray(pt) && pt.label) {
    return String(pt.label);
  }
  return fallback;
}

function formatAxisNumber(value: number): string {
  if (!Number.isFinite(value)) return '';
  const abs = Math.abs(value);
  if (abs >= 1e8) return `${(value / 1e8).toFixed(1)}亿`;
  if (abs >= 1e4) return `${(value / 1e4).toFixed(1)}万`;
  if (abs >= 100) return value.toFixed(0);
  if (abs >= 1) return Number(value.toFixed(2)).toString();
  return Number(value.toFixed(3)).toString();
}

function estimateSvgTextWidth(text: string): number {
  let width = 0;
  for (const ch of text) {
    const code = ch.codePointAt(0) ?? 0;
    if (code >= 0x2e80) {
      width += 10.6;
    } else if (code > 0x7f) {
      width += 7.5;
    } else {
      width += 6.2;
    }
  }
  return Math.ceil(width);
}

function computeNiceBounds(values: number[], includeZero = false): { min: number; max: number } {
  const valid = values.filter((v) => Number.isFinite(v));
  if (!valid.length) return { min: 0, max: 100 };
  let min = Math.min(...valid);
  let max = Math.max(...valid);
  if (includeZero) {
    if (min > 0) min = 0;
    if (max < 0) max = 0;
  }
  if (min === max) {
    const pad = Math.abs(min) * 0.1 || 1;
    return { min: min - pad, max: max + pad };
  }
  const span = max - min;
  const pad = span * 0.08;
  return { min: includeZero && min === 0 ? 0 : min - pad, max: includeZero && max === 0 ? 0 : max + pad };
}

function pickKeyLabelIndices(values: Array<{ pIdx: number; yVal: number }>): Set<number> {
  const chosen = new Set<number>();
  if (!values.length) return chosen;
  if (values.length <= 14) {
    values.forEach((v) => chosen.add(v.pIdx));
    return chosen;
  }
  chosen.add(values[0].pIdx);
  chosen.add(values[values.length - 1].pIdx);
  let minEntry = values[0];
  let maxEntry = values[0];
  for (const v of values) {
    if (v.yVal < minEntry.yVal) minEntry = v;
    if (v.yVal > maxEntry.yVal) maxEntry = v;
  }
  chosen.add(minEntry.pIdx);
  chosen.add(maxEntry.pIdx);
  return chosen;
}

function computeSampledXTicks(pointCount: number, maxTicks = 6): number[] {
  if (pointCount <= 1) return [0];
  if (pointCount <= maxTicks) {
    return Array.from({ length: pointCount }, (_, i) => i);
  }
  const indices: number[] = [];
  const step = (pointCount - 1) / (maxTicks - 1);
  for (let i = 0; i < maxTicks; i += 1) {
    const idx = Math.round(i * step);
    if (!indices.length || indices[indices.length - 1] !== idx) {
      indices.push(idx);
    }
  }
  if (indices[indices.length - 1] !== pointCount - 1) {
    indices[indices.length - 1] = pointCount - 1;
  }
  return indices;
}

export interface FinGPTInteractiveChartProps {
  spec: InteractiveChartSpec;
  compact?: boolean;
  embedded?: boolean;
  lineageFile?: WorkspaceFileItem;
  onZoom?: () => void;
  onOpenLineageFile?: (relPath: string) => void;
  onActiveViewChange?: (viewId: string) => void;
}

export function FinGPTInteractiveChart({
  spec,
  compact = false,
  embedded = false,
  lineageFile,
  onZoom,
  onOpenLineageFile,
  onActiveViewChange,
}: FinGPTInteractiveChartProps) {
  const views = spec.views && spec.views.length > 0 ? spec.views : null;
  const initialViewId = useMemo(() => {
    if (!views) return '';
    if (spec.default_view && views.some((v) => v.id === spec.default_view)) return spec.default_view;
    return views[0].id;
  }, [spec, views]);

  const [activeViewId, setActiveViewId] = useState(initialViewId);
  const [hiddenSeries, setHiddenSeries] = useState<Record<number, boolean>>({});
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);

  useEffect(() => {
    setActiveViewId(initialViewId);
    setHiddenSeries({});
    setHoverIdx(null);
  }, [initialViewId]);

  const activeView = useMemo(() => {
    if (!views) return null;
    return views.find((v) => v.id === activeViewId) || views[0];
  }, [views, activeViewId]);

  const effectiveType = activeView?.type || spec.type;
  const effectiveSeries = activeView?.series || spec.series;
  const effectiveXAxis = activeView?.x_axis || spec.x_axis;
  const effectiveYAxis = activeView?.y_axis || spec.y_axis;
  const effectiveYAxisRight = activeView?.y_axis_right || spec.y_axis_right;
  const effectiveRefLines = activeView?.reference_lines ?? spec.reference_lines ?? [];
  const effectiveSubtitle = activeView?.subtitle ?? spec.subtitle;
  const effectiveFootnote = activeView?.footnote || activeView?.source_note || spec.footnote || spec.source_note;
  const effectiveShowDataLabels = activeView?.show_data_labels ?? spec.show_data_labels ?? false;

  const isScatter = effectiveType === 'scatter';
  const hasRightAxis =
    effectiveType === 'dual_axis' ||
    Boolean(effectiveYAxisRight) ||
    effectiveSeries.some((s) => s.axis === 'right') ||
    effectiveRefLines.some((r) => r.axis === 'right');

  const width = 720;
  const height = embedded ? 256 : compact ? 270 : 320;
  const padLeft = 56;
  const padRight = hasRightAxis ? 56 : 28;
  const padTop = 22;
  const padBottom = 36;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  const pointCount = useMemo(() => {
    const catLen = effectiveXAxis?.categories?.length || 0;
    const maxData = effectiveSeries.reduce((acc, s) => Math.max(acc, s.data.length), 0);
    return Math.max(1, catLen, maxData);
  }, [effectiveXAxis?.categories, effectiveSeries]);

  const categories = useMemo(() => {
    const raw = effectiveXAxis?.categories || [];
    return Array.from({ length: pointCount }, (_, idx) => (raw[idx] !== undefined ? String(raw[idx]) : String(idx + 1)));
  }, [effectiveXAxis?.categories, pointCount]);

  const seriesPalette = useMemo(() => {
    let colorIdx = 0;
    return effectiveSeries.map((s) => {
      const isBenchmark = Boolean(s.is_benchmark);
      const isDashed = s.style === 'dashed' || isBenchmark;
      if (isBenchmark) {
        return { color: 'var(--muted)', isBenchmark: true, isDashed: true };
      }
      const color = SERIES_COLOR_VARS[colorIdx % SERIES_COLOR_VARS.length];
      colorIdx += 1;
      return { color, isBenchmark: false, isDashed };
    });
  }, [effectiveSeries]);

  const visibleSeries = useMemo(
    () =>
      effectiveSeries
        .map((s, idx) => ({
          series: s,
          idx,
          color: seriesPalette[idx]?.color || SERIES_COLOR_VARS[idx % SERIES_COLOR_VARS.length],
          isBenchmark: Boolean(seriesPalette[idx]?.isBenchmark),
          isDashed: Boolean(seriesPalette[idx]?.isDashed),
        }))
        .filter(({ idx }) => !hiddenSeries[idx]),
    [effectiveSeries, hiddenSeries, seriesPalette],
  );

  const { leftBounds, rightBounds, scatterXBounds } = useMemo(() => {
    const leftVals: number[] = [];
    const rightVals: number[] = [];
    const xVals: number[] = [];
    let hasBarLeft = false;
    let hasBarRight = false;

    for (const { series } of visibleSeries) {
      const seriesChartType =
        series.type || (effectiveType === 'dual_axis' ? (series.axis === 'right' ? 'line' : 'bar') : effectiveType);
      const isRight = hasRightAxis && series.axis === 'right';
      if (seriesChartType === 'bar') {
        if (isRight) hasBarRight = true;
        else hasBarLeft = true;
      }
      series.data.forEach((pt, idx) => {
        const y = extractNumericY(pt);
        if (y !== null) {
          if (isRight) rightVals.push(y);
          else leftVals.push(y);
        }
        if (isScatter) xVals.push(extractNumericX(pt, idx));
      });
    }
    for (const ref of effectiveRefLines) {
      if (Number.isFinite(ref.value)) {
        if (hasRightAxis && ref.axis === 'right') rightVals.push(ref.value);
        else leftVals.push(ref.value);
      }
    }
    return {
      leftBounds: computeNiceBounds(leftVals, hasBarLeft),
      rightBounds: computeNiceBounds(rightVals.length ? rightVals : leftVals, hasBarRight),
      scatterXBounds: computeNiceBounds(xVals.length ? xVals : [0, 1], false),
    };
  }, [visibleSeries, effectiveType, hasRightAxis, isScatter, effectiveRefLines]);

  const mapY = (val: number, axis: 'left' | 'right' = 'left') => {
    const b = axis === 'right' && hasRightAxis ? rightBounds : leftBounds;
    const ratio = (val - b.min) / (b.max - b.min || 1);
    return padTop + plotH - ratio * plotH;
  };

  const mapCategoryX = (idx: number, useBandCenter: boolean) => {
    if (useBandCenter) {
      const bandW = plotW / Math.max(1, pointCount);
      return padLeft + bandW * idx + bandW / 2;
    }
    if (pointCount <= 1) return padLeft + plotW / 2;
    return padLeft + (plotW * idx) / (pointCount - 1);
  };

  const mapScatterX = (xVal: number) => {
    const ratio = (xVal - scatterXBounds.min) / (scatterXBounds.max - scatterXBounds.min || 1);
    return padLeft + ratio * plotW;
  };

  const hasAnyBars = visibleSeries.some(({ series }) => {
    const effective =
      series.type || (effectiveType === 'dual_axis' ? (series.axis === 'right' ? 'line' : 'bar') : effectiveType);
    return effective === 'bar';
  });

  const barSeriesList = visibleSeries.filter(({ series }) => {
    const effective =
      series.type || (effectiveType === 'dual_axis' ? (series.axis === 'right' ? 'line' : 'bar') : effectiveType);
    return effective === 'bar';
  });

  const barBounds = useMemo(() => {
    const rects: Array<{ x1: number; x2: number; y1: number; y2: number }> = [];
    if (!barSeriesList.length) return rects;
    const bandW = plotW / Math.max(1, pointCount);
    const groupW = bandW * 0.68;
    const singleW = Math.max(3, groupW / Math.max(1, barSeriesList.length) - 2);
    barSeriesList.forEach(({ series }, barOrder) => {
      const axis = series.axis === 'right' && hasRightAxis ? 'right' : 'left';
      const zeroY = mapY(0, axis);
      series.data.forEach((pt, pIdx) => {
        const yVal = extractNumericY(pt);
        if (yVal === null) return;
        const yPos = mapY(yVal, axis);
        const rectY = Math.min(yPos, zeroY);
        const rectH = Math.max(1, Math.abs(zeroY - yPos));
        const x =
          padLeft +
          bandW * pIdx +
          (bandW - groupW) / 2 +
          barOrder * (groupW / Math.max(1, barSeriesList.length));
        const extraTop = yVal >= 0 ? 14 : 0;
        const extraBottom = yVal < 0 ? 14 : 0;
        rects.push({ x1: x, x2: x + singleW, y1: rectY - extraTop, y2: rectY + rectH + extraBottom });
      });
    });
    return rects;
  }, [barSeriesList, plotW, pointCount, hasRightAxis, leftBounds, rightBounds, padLeft, padTop, plotH]);

  const yTicks = [0, 0.25, 0.5, 0.75, 1];
  const xTickIndices = useMemo(() => computeSampledXTicks(pointCount, compact ? 5 : 7), [pointCount, compact]);

  const toggleSeries = (idx: number) => {
    setHiddenSeries((prev) => {
      const visibleCount = effectiveSeries.filter((_, i) => !prev[i]).length;
      if (!prev[idx] && visibleCount <= 1) return prev;
      return { ...prev, [idx]: !prev[idx] };
    });
  };

  const handleSelectView = (viewId: string) => {
    if (viewId === activeViewId) return;
    setActiveViewId(viewId);
    setHiddenSeries({});
    setHoverIdx(null);
    onActiveViewChange?.(viewId);
  };

  const handlePointerMove = (event: React.MouseEvent<SVGSVGElement>) => {
    const svg = svgRef.current;
    if (!svg) return;
    const rect = svg.getBoundingClientRect();
    if (!rect.width) return;
    const svgX = ((event.clientX - rect.left) / rect.width) * width;
    if (svgX < padLeft - 8 || svgX > width - padRight + 8) {
      setHoverIdx(null);
      return;
    }
    if (isScatter) {
      let bestIdx: number | null = null;
      let bestDist = Infinity;
      const firstSeries = visibleSeries[0]?.series;
      if (firstSeries) {
        firstSeries.data.forEach((pt, idx) => {
          const px = mapScatterX(extractNumericX(pt, idx));
          const dist = Math.abs(px - svgX);
          if (dist < bestDist) {
            bestDist = dist;
            bestIdx = idx;
          }
        });
      }
      setHoverIdx(bestIdx);
      return;
    }
    const clamped = Math.max(padLeft, Math.min(width - padRight, svgX));
    const idx = hasAnyBars
      ? Math.min(pointCount - 1, Math.max(0, Math.floor(((clamped - padLeft) / plotW) * pointCount)))
      : Math.min(pointCount - 1, Math.max(0, Math.round(((clamped - padLeft) / plotW) * Math.max(1, pointCount - 1))));
    setHoverIdx(idx);
  };

  const hoverX =
    hoverIdx === null
      ? null
      : isScatter && visibleSeries[0]?.series.data[hoverIdx] !== undefined
        ? mapScatterX(extractNumericX(visibleSeries[0].series.data[hoverIdx], hoverIdx))
        : mapCategoryX(hoverIdx, hasAnyBars);

  const tooltipSide = hoverX !== null && hoverX > width * 0.6 ? 'left' : 'right';

  const hoverTooltipRows = useMemo(() => {
    if (hoverIdx === null) return [];
    return visibleSeries.map(({ series, color, isDashed }) => {
      const pt = series.data[hoverIdx];
      const y = pt !== undefined ? extractNumericY(pt) : null;
      const unit = series.unit || (series.axis === 'right' ? effectiveYAxisRight?.unit : effectiveYAxis?.unit) || '';
      return {
        name: series.name,
        color,
        isDashed,
        valueText: y === null ? '--' : `${formatAxisNumber(y)}${unit ? ` ${unit}` : ''}`,
      };
    });
  }, [hoverIdx, visibleSeries, effectiveYAxis?.unit, effectiveYAxisRight?.unit]);

  const hoverHeading =
    hoverIdx === null
      ? ''
      : isScatter && visibleSeries[0]?.series.data[hoverIdx] !== undefined
        ? extractPointLabel(visibleSeries[0].series.data[hoverIdx], categories[hoverIdx] || `#${hoverIdx + 1}`)
        : categories[hoverIdx] || '';

  const dataPath = lineageFile?.lineage?.dataPaths?.[0];
  const scriptPath = lineageFile?.lineage?.scriptPath;
  const showAuditBar = Boolean(!embedded && (onZoom || (onOpenLineageFile && (dataPath || scriptPath))));
  const allIsoDates = useMemo(
    () => categories.length >= 2 && categories.every((c) => /^\d{4}-\d{2}-\d{2}$/.test(c)),
    [categories],
  );
  const sameIsoYear = useMemo(
    () => allIsoDates && new Set(categories.map((c) => c.slice(0, 4))).size === 1,
    [allIsoDates, categories],
  );
  const formatXAxisLabel = (raw: string): string => {
    if (allIsoDates && /^\d{4}-\d{2}-\d{2}$/.test(raw)) {
      return sameIsoYear ? raw.slice(5) : raw.slice(2);
    }
    return raw.slice(0, 12);
  };

  return (
    <figure
      className={`fg-ichart${compact ? ' fg-ichart-compact' : ''}${embedded ? ' fg-ichart--embedded' : ''}`}
      data-interactive-chart="true"
      data-chart-embedded={embedded ? 'true' : undefined}
      data-chart-type={effectiveType}
      data-chart-version={spec.version || 1}
      data-active-view={activeView?.id || undefined}
    >
      <div className="fg-ichart-head">
        {!embedded && (
          <div className="fg-ichart-head-top">
            <div className="fg-ichart-title-wrap">
              <strong className="fg-ichart-title">{spec.title}</strong>
              {effectiveSubtitle && <span className="fg-ichart-subtitle">{effectiveSubtitle}</span>}
            </div>
            {views && views.length > 1 && (
              <div className="fg-ichart-views" role="tablist" aria-label="图表视图切换" data-chart-views="true">
                {views.map((v) => {
                  const isActive = v.id === activeView?.id;
                  return (
                    <button
                      key={v.id}
                      type="button"
                      role="tab"
                      aria-selected={isActive}
                      className="fg-ichart-view-btn"
                      data-chart-view-id={v.id}
                      data-active={isActive ? 'true' : undefined}
                      onClick={() => handleSelectView(v.id)}
                    >
                      {v.label}
                    </button>
                  );
                })}
              </div>
            )}
          </div>
        )}
        <div className={embedded ? 'fg-ichart-embedded-bar' : undefined}>
          <div className="fg-ichart-legend" role="group" aria-label="图例系列切换">
            {effectiveSeries.map((s, idx) => {
              const off = Boolean(hiddenSeries[idx]);
              const meta = seriesPalette[idx];
              const color = meta?.color || SERIES_COLOR_VARS[idx % SERIES_COLOR_VARS.length];
              const isBenchmark = Boolean(meta?.isBenchmark);
              const isDashed = Boolean(meta?.isDashed);
              return (
                <button
                  key={`${s.name}-${idx}`}
                  type="button"
                  className={`fg-ichart-legend-btn${isBenchmark ? ' is-benchmark' : ''}`}
                  data-chart-legend-item={s.name}
                  data-chart-series-benchmark={isBenchmark ? 'true' : undefined}
                  aria-pressed={!off}
                  data-hidden={off ? 'true' : undefined}
                  onClick={() => toggleSeries(idx)}
                >
                  <span
                    className={`fg-ichart-swatch${isDashed ? ' fg-ichart-swatch--dashed' : ''}`}
                    style={isDashed ? { borderTopColor: color } : { backgroundColor: color }}
                    aria-hidden="true"
                  />
                  <span>{s.name}</span>
                  {s.badge && (
                    <span className="fg-ichart-legend-badge is-num" data-chart-badge={s.badge}>
                      {s.badge}
                    </span>
                  )}
                </button>
              );
            })}
          </div>
          {embedded && views && views.length > 1 && (
            <div className="fg-ichart-views" role="tablist" aria-label="图表视图切换" data-chart-views="true">
              {views.map((v) => {
                const isActive = v.id === activeView?.id;
                return (
                  <button
                    key={v.id}
                    type="button"
                    role="tab"
                    aria-selected={isActive}
                    className="fg-ichart-view-btn"
                    data-chart-view-id={v.id}
                    data-active={isActive ? 'true' : undefined}
                    onClick={() => handleSelectView(v.id)}
                  >
                    {v.label}
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </div>

      <div className="fg-ichart-stage">
        <svg
          ref={svgRef}
          className="fg-ichart-svg"
          viewBox={`0 0 ${width} ${height}`}
          role="img"
          aria-label={spec.title}
          onMouseMove={handlePointerMove}
          onMouseLeave={() => setHoverIdx(null)}
        >
          {/* Horizontal gridlines & left/right Y axis labels */}
          {yTicks.map((ratio, idx) => {
            const y = padTop + plotH - ratio * plotH;
            const leftVal = leftBounds.min + ratio * (leftBounds.max - leftBounds.min);
            const rightVal = rightBounds.min + ratio * (rightBounds.max - rightBounds.min);
            return (
              <g key={idx}>
                <line
                  x1={padLeft}
                  y1={y}
                  x2={width - padRight}
                  y2={y}
                  className="fg-ichart-grid"
                />
                <text x={padLeft - 8} y={y + 3} textAnchor="end" className="fg-ichart-axis-label">
                  {formatAxisNumber(leftVal)}
                </text>
                {hasRightAxis && (
                  <text x={width - padRight + 8} y={y + 3} textAnchor="start" className="fg-ichart-axis-label">
                    {formatAxisNumber(rightVal)}
                  </text>
                )}
              </g>
            );
          })}

          {/* Axis unit hints */}
          {(effectiveYAxis?.unit || effectiveYAxis?.label) && (
            <text x={padLeft - 8} y={padTop - 7} textAnchor="end" className="fg-ichart-axis-unit">
              {effectiveYAxis.unit || effectiveYAxis.label}
            </text>
          )}
          {hasRightAxis && (effectiveYAxisRight?.unit || effectiveYAxisRight?.label) && (
            <text x={width - padRight + 8} y={padTop - 7} textAnchor="start" className="fg-ichart-axis-unit">
              {effectiveYAxisRight.unit || effectiveYAxisRight.label}
            </text>
          )}

          {/* X Axis sampled labels (flush-aligned edge ticks prevent right-edge truncation) */}
          {!isScatter &&
            xTickIndices.map((idx, tickPos) => {
              const cat = categories[idx] || '';
              const x = mapCategoryX(idx, hasAnyBars);
              const anchor: 'start' | 'middle' | 'end' =
                !hasAnyBars && xTickIndices.length >= 2
                  ? tickPos === 0
                    ? 'start'
                    : tickPos === xTickIndices.length - 1
                      ? 'end'
                      : 'middle'
                  : 'middle';
              return (
                <text key={idx} x={x} y={height - 12} textAnchor={anchor} className="fg-ichart-axis-label">
                  {formatXAxisLabel(cat)}
                </text>
              );
            })}

          {/* Bar series */}
          {barSeriesList.map(({ series, idx, color }, barOrder) => {
            const bandW = plotW / Math.max(1, pointCount);
            const groupW = bandW * 0.68;
            const singleW = Math.max(3, groupW / Math.max(1, barSeriesList.length) - 2);
            const axis = series.axis === 'right' && hasRightAxis ? 'right' : 'left';
            const zeroY = mapY(0, axis);
            const wantsLabels =
              Array.isArray(series.data_labels) ||
              series.data_labels === true ||
              (effectiveShowDataLabels && series.data_labels !== false);
            const validPoints = wantsLabels && !Array.isArray(series.data_labels)
              ? series.data
                  .map((pt, pIdx) => ({ pIdx, yVal: extractNumericY(pt) }))
                  .filter((p): p is { pIdx: number; yVal: number } => p.yVal !== null)
              : [];
            const keyIdxSet = wantsLabels && !Array.isArray(series.data_labels) ? pickKeyLabelIndices(validPoints) : null;

            return (
              <g key={`bar-${idx}`} data-series-name={series.name}>
                {series.data.map((pt, pIdx) => {
                  const yVal = extractNumericY(pt);
                  if (yVal === null) return null;
                  const yPos = mapY(yVal, axis);
                  const rectY = Math.min(yPos, zeroY);
                  const rectH = Math.max(1, Math.abs(zeroY - yPos));
                  const x =
                    padLeft +
                    bandW * pIdx +
                    (bandW - groupW) / 2 +
                    barOrder * (groupW / Math.max(1, barSeriesList.length));
                  let labelStr = '';
                  if (Array.isArray(series.data_labels)) {
                    const custom = series.data_labels[pIdx];
                    if (custom != null && String(custom).trim() !== '') labelStr = String(custom);
                  } else if (wantsLabels && keyIdxSet?.has(pIdx)) {
                    labelStr = formatAxisNumber(yVal);
                  }
                  return (
                    <React.Fragment key={pIdx}>
                      <rect
                        x={x}
                        y={rectY}
                        width={singleW}
                        height={rectH}
                        rx={2}
                        fill={color}
                        fillOpacity={hoverIdx === null || hoverIdx === pIdx ? 0.86 : 0.45}
                      />
                      {labelStr && (
                        <text
                          x={x + singleW / 2}
                          y={yVal >= 0 ? rectY - 4 : rectY + rectH + 11}
                          textAnchor="middle"
                          className="fg-ichart-data-label is-num"
                          data-chart-data-label="true"
                        >
                          {labelStr}
                        </text>
                      )}
                    </React.Fragment>
                  );
                })}
              </g>
            );
          })}

          {/* Area / Line / Scatter series */}
          {visibleSeries.map(({ series, idx, color, isBenchmark, isDashed }) => {
            const effective =
              series.type ||
              (effectiveType === 'dual_axis' ? (series.axis === 'right' ? 'line' : 'bar') : effectiveType);
            if (effective === 'bar') return null;
            const axis = series.axis === 'right' && hasRightAxis ? 'right' : 'left';

            if (effective === 'scatter' || isScatter) {
              return (
                <g key={`sc-${idx}`} data-series-name={series.name}>
                  {series.data.map((pt, pIdx) => {
                    const yVal = extractNumericY(pt);
                    if (yVal === null) return null;
                    const cx = mapScatterX(extractNumericX(pt, pIdx));
                    const cy = mapY(yVal, axis);
                    return (
                      <circle
                        key={pIdx}
                        cx={cx}
                        cy={cy}
                        r={hoverIdx === pIdx ? 5.5 : 4}
                        fill={color}
                        fillOpacity={0.85}
                      />
                    );
                  })}
                </g>
              );
            }

            const coords = series.data
              .map((pt, pIdx) => {
                const yVal = extractNumericY(pt);
                if (yVal === null) return null;
                return { x: mapCategoryX(pIdx, hasAnyBars), y: mapY(yVal, axis), pIdx, yVal };
              })
              .filter((c): c is { x: number; y: number; pIdx: number; yVal: number } => Boolean(c));

            if (!coords.length) return null;
            const linePath = coords.map((c, i) => `${i === 0 ? 'M' : 'L'}${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(' ');
            const baselineY = padTop + plotH;
            const areaPath =
              effective === 'area'
                ? `${linePath} L${coords[coords.length - 1].x.toFixed(1)},${baselineY} L${coords[0].x.toFixed(1)},${baselineY} Z`
                : '';

            const isDense = coords.length > 24;
            const hoveredPoint = hoverIdx !== null ? coords.find((c) => c.pIdx === hoverIdx) : null;

            const wantsLabels =
              Array.isArray(series.data_labels) ||
              series.data_labels === true ||
              (effectiveShowDataLabels && series.data_labels !== false);
            const keyIdxSet =
              wantsLabels && !Array.isArray(series.data_labels) ? pickKeyLabelIndices(coords) : null;

            return (
              <g
                key={`ln-${idx}`}
                data-series-name={series.name}
                data-chart-series-benchmark={isBenchmark ? 'true' : undefined}
              >
                {areaPath && <path d={areaPath} fill={color} fillOpacity={0.14} />}
                <path
                  d={linePath}
                  fill="none"
                  stroke={color}
                  strokeWidth={isBenchmark ? 1.5 : 2}
                  strokeOpacity={isBenchmark ? 0.85 : 1}
                  strokeDasharray={isDashed ? '5 4' : undefined}
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                {!isDense &&
                  !isBenchmark &&
                  coords.map((c) => (
                    <circle
                      key={c.pIdx}
                      cx={c.x}
                      cy={c.y}
                      r={hoverIdx === c.pIdx ? 4.5 : 2.6}
                      fill={color}
                    />
                  ))}
                {(isDense || isBenchmark) && hoveredPoint && (
                  <circle
                    cx={hoveredPoint.x}
                    cy={hoveredPoint.y}
                    r={isBenchmark ? 3.5 : 4.5}
                    fill={color}
                    data-chart-hover-dot="true"
                  />
                )}
                {wantsLabels &&
                  coords.map((c) => {
                    let labelStr = '';
                    if (Array.isArray(series.data_labels)) {
                      const custom = series.data_labels[c.pIdx];
                      if (custom != null && String(custom).trim() !== '') labelStr = String(custom);
                    } else if (keyIdxSet?.has(c.pIdx)) {
                      labelStr = formatAxisNumber(c.yVal);
                    }
                    if (!labelStr) return null;
                    return (
                      <text
                        key={`dl-${c.pIdx}`}
                        x={c.x}
                        y={Math.max(padTop + 10, c.y - 7)}
                        textAnchor="middle"
                        className="fg-ichart-data-label is-num"
                        data-chart-data-label="true"
                      >
                        {labelStr}
                      </text>
                    );
                  })}
              </g>
            );
          })}

          {/* Horizontal reference threshold lines (rendered above series with readable token-based pill) */}
          {effectiveRefLines.length > 0 && (
            <g data-chart-reference-lines="true">
              {effectiveRefLines.map((ref, idx) => {
                const axis = ref.axis === 'right' && hasRightAxis ? 'right' : 'left';
                const y = mapY(ref.value, axis);
                const labelText = ref.label || formatAxisNumber(ref.value);
                const defaultAnchor: 'start' | 'end' = axis === 'right' ? 'start' : 'end';
                const pillH = 16;
                const pillPadX = 6;
                const pillW = Math.min(Math.max(24, plotW - 12), estimateSvgTextWidth(labelText) + pillPadX * 2);
                const pillY =
                  y - pillH - 3 >= padTop
                    ? y - pillH - 3
                    : Math.min(padTop + plotH - pillH - 2, y + 3);
                const leftPillX = padLeft + 4;
                const rightPillX = width - padRight - 4 - pillW;
                const countOverlap = (px: number) =>
                  barBounds.reduce(
                    (acc, r) =>
                      acc +
                      (r.x2 >= px - 2 && r.x1 <= px + pillW + 2 && r.y2 >= pillY - 1 && r.y1 <= pillY + pillH + 1
                        ? 1
                        : 0),
                    0,
                  );
                let anchor: 'start' | 'end' = defaultAnchor;
                if (barBounds.length > 0) {
                  const rightHits = countOverlap(rightPillX);
                  const leftHits = countOverlap(leftPillX);
                  if (defaultAnchor === 'end' && rightHits > leftHits) {
                    anchor = 'start';
                  } else if (defaultAnchor === 'start' && leftHits > rightHits) {
                    anchor = 'end';
                  }
                }
                const pillX = anchor === 'start' ? leftPillX : rightPillX;
                const textX = anchor === 'start' ? pillX + pillPadX : pillX + pillW - pillPadX;
                const textY = pillY + 11.5;
                return (
                  <g key={`ref-${idx}`}>
                    <line
                      x1={padLeft}
                      y1={y}
                      x2={width - padRight}
                      y2={y}
                      className={ref.style === 'solid' ? 'fg-ichart-refline fg-ichart-refline-solid' : 'fg-ichart-refline'}
                      data-reference-line={ref.value}
                      data-reference-style={ref.style || 'dashed'}
                    />
                    <rect
                      x={pillX}
                      y={pillY}
                      width={pillW}
                      height={pillH}
                      rx={4}
                      className="fg-ichart-refline-pill"
                      data-reference-line-pill={ref.value}
                      style={{
                        fill: 'var(--surface)',
                        fillOpacity: 0.92,
                        stroke: 'var(--line)',
                        strokeWidth: 0.75,
                        pointerEvents: 'none',
                      }}
                    />
                    <text
                      x={textX}
                      y={textY}
                      textAnchor={anchor}
                      className="fg-ichart-refline-label is-num"
                      data-reference-line-label={ref.value}
                      style={{
                        paintOrder: 'stroke',
                        stroke: 'var(--surface)',
                        strokeWidth: 2,
                        strokeLinejoin: 'round',
                        pointerEvents: 'none',
                      }}
                    >
                      {labelText}
                    </text>
                  </g>
                );
              })}
            </g>
          )}

          {/* Hover vertical crosshair */}
          {hoverX !== null && (
            <line
              x1={hoverX}
              y1={padTop}
              x2={hoverX}
              y2={padTop + plotH}
              className="fg-ichart-crosshair"
              data-chart-crosshair="true"
            />
          )}
        </svg>

        {/* Floating hover value tooltip */}
        {hoverIdx !== null && hoverTooltipRows.length > 0 && (
          <div className="fg-ichart-tooltip" role="status" data-chart-tooltip="true" data-side={tooltipSide}>
            {hoverHeading && <strong className="fg-ichart-tooltip-title">{hoverHeading}</strong>}
            <ul className="fg-ichart-tooltip-list">
              {hoverTooltipRows.map((row) => (
                <li key={row.name} className="fg-ichart-tooltip-row">
                  <span
                    className={`fg-ichart-swatch${row.isDashed ? ' fg-ichart-swatch--dashed' : ''}`}
                    style={row.isDashed ? { borderTopColor: row.color } : { backgroundColor: row.color }}
                    aria-hidden="true"
                  />
                  <span className="fg-ichart-tooltip-name">{row.name}</span>
                  <strong className="is-num">{row.valueText}</strong>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>

      {!embedded && (effectiveFootnote || showAuditBar) && (
        <figcaption className="fg-ichart-foot">
          {effectiveFootnote && (
            <span className="fg-ichart-source" data-chart-footnote="true">
              {effectiveFootnote}
            </span>
          )}
          {showAuditBar && (
            <div className="fg-figure-audit" data-figure-audit="true">
              {onZoom && (
                <Button
                  size="sm"
                  variant="ghost"
                  className="fg-figure-audit-btn"
                  data-figure-action="zoom"
                  onClick={onZoom}
                >
                  <ShellIcon name="maximize" />
                  放大原图
                </Button>
              )}
              {dataPath && onOpenLineageFile && (
                <Button
                  size="sm"
                  variant="ghost"
                  className="fg-figure-audit-btn"
                  data-figure-action="data"
                  data-lineage-path={dataPath}
                  onClick={() => onOpenLineageFile(dataPath)}
                >
                  <ShellIcon name="table" />
                  查看数据
                </Button>
              )}
              {scriptPath && onOpenLineageFile && (
                <Button
                  size="sm"
                  variant="ghost"
                  className="fg-figure-audit-btn"
                  data-figure-action="script"
                  data-lineage-path={scriptPath}
                  onClick={() => onOpenLineageFile(scriptPath)}
                >
                  <ShellIcon name="code" />
                  查看脚本
                </Button>
              )}
            </div>
          )}
        </figcaption>
      )}
    </figure>
  );
}

export function FinGPTInteractiveChartLoader({
  rawPath,
  resolvedUrl,
  alt,
  sessionId,
  m2,
  lineageFile,
  onZoom,
  onOpenLineageFile,
}: {
  rawPath: string;
  resolvedUrl?: string;
  alt?: string;
  sessionId?: string;
  m2?: FinGPTM2Api;
  lineageFile?: WorkspaceFileItem;
  onZoom?: (file: WorkspaceFileItem) => void;
  onOpenLineageFile?: (relPath: string) => void;
}) {
  const [spec, setSpec] = useState<InteractiveChartSpec | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const m2Ref = useRef(m2);
  m2Ref.current = m2;

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError('');
    const normalized = rawPath.replace(/^\.\//, '');

    async function loadSpec() {
      try {
        if (m2Ref.current && sessionId) {
          const preview = await m2Ref.current.previewFile(normalized);
          if (cancelled) return;
          const parsed = preview.chartSpec ? parseInteractiveChartSpec(preview.chartSpec) : parseInteractiveChartSpec(preview.text);
          if (parsed) {
            setSpec(parsed);
            return;
          }
        }
        if (resolvedUrl && typeof globalThis.fetch === 'function') {
          const res = await globalThis.fetch(resolvedUrl, { credentials: 'same-origin' });
          if (!res.ok) throw new Error(`图表加载失败（HTTP ${res.status}）`);
          const json = await res.json();
          if (cancelled) return;
          const parsed = parseInteractiveChartSpec(json);
          if (parsed) {
            setSpec(parsed);
            return;
          }
        }
        throw new Error('图表规格为空或格式无效');
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : '图表加载失败');
      } finally {
        if (!cancelled) setLoading(false);
      }
    }

    void loadSpec();
    return () => {
      cancelled = true;
    };
  }, [rawPath, resolvedUrl, sessionId]);

  if (loading) {
    return (
      <div className="fg-ichart-loading" role="status" data-interactive-chart-loading="true">
        <ShellIcon name="loaderDashed" />
        <span>正在加载交互图表 {alt || rawPath}…</span>
      </div>
    );
  }
  if (error || !spec) {
    return (
      <div className="fg-ichart-error" role="status">
        <ShellIcon name="chart" />
        <span>{alt || rawPath}：{error || '无法解析图表规格'}</span>
      </div>
    );
  }

  const fileItem: WorkspaceFileItem = lineageFile || {
    path: rawPath.replace(/^\.\//, ''),
    name: rawPath.split('/').pop() || rawPath,
    category: 'artifacts',
    previewUrl: resolvedUrl || '',
    downloadUrl: resolvedUrl ? `${resolvedUrl}${resolvedUrl.includes('?') ? '&' : '?'}download=1` : '',
  };

  return (
    <FinGPTInteractiveChart
      spec={spec}
      lineageFile={fileItem}
      onZoom={onZoom ? () => onZoom(fileItem) : undefined}
      onOpenLineageFile={onOpenLineageFile}
    />
  );
}
