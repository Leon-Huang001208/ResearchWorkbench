import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Button } from './components';
import { ShellIcon } from './icons';
import type {
  ChartDataPoint,
  ChartSeriesSpec,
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
  const rawType = String(rec.type || 'line').trim().toLowerCase();
  const type = (VALID_CHART_TYPES.has(rawType) ? rawType : 'line') as InteractiveChartSpec['type'];
  const rawSeries = Array.isArray(rec.series) ? rec.series : [];
  if (!rawSeries.length) return null;

  const series: ChartSeriesSpec[] = rawSeries
    .slice(0, 12)
    .map((entry, idx): ChartSeriesSpec | null => {
      if (!entry || typeof entry !== 'object' || Array.isArray(entry)) return null;
      const e = entry as Record<string, unknown>;
      const data = Array.isArray(e.data) ? (e.data.slice(0, 500) as ChartDataPoint[]) : [];
      if (!data.length) return null;
      const stRaw = String(e.type || '').trim().toLowerCase();
      const seriesType = (['line', 'bar', 'area', 'scatter'].includes(stRaw) ? stRaw : undefined) as
        | ChartSeriesSpec['type']
        | undefined;
      return {
        name: String(e.name || `系列 ${idx + 1}`).trim(),
        data,
        axis: e.axis === 'right' ? 'right' : 'left',
        unit: e.unit ? String(e.unit) : undefined,
        type: seriesType,
      };
    })
    .filter((item): item is ChartSeriesSpec => item !== null);

  if (!series.length) return null;

  const rawX = rec.x_axis && typeof rec.x_axis === 'object' ? (rec.x_axis as Record<string, unknown>) : {};
  const rawY = rec.y_axis && typeof rec.y_axis === 'object' ? (rec.y_axis as Record<string, unknown>) : {};
  const rawYR =
    rec.y_axis_right && typeof rec.y_axis_right === 'object'
      ? (rec.y_axis_right as Record<string, unknown>)
      : undefined;

  return {
    version: typeof rec.version === 'number' ? rec.version : 1,
    type,
    title: String(rec.title || '交互图表').trim(),
    subtitle: rec.subtitle ? String(rec.subtitle).trim() : undefined,
    x_axis: {
      label: rawX.label ? String(rawX.label) : undefined,
      categories: Array.isArray(rawX.categories)
        ? rawX.categories.slice(0, 500).map((c) => (typeof c === 'number' ? c : String(c ?? '')))
        : undefined,
    },
    y_axis: {
      label: rawY.label ? String(rawY.label) : undefined,
      unit: rawY.unit ? String(rawY.unit) : undefined,
    },
    ...(rawYR
      ? {
          y_axis_right: {
            label: rawYR.label ? String(rawYR.label) : undefined,
            unit: rawYR.unit ? String(rawYR.unit) : undefined,
          },
        }
      : {}),
    series,
    source_note: rec.source_note ? String(rec.source_note).trim() : undefined,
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

export interface FinGPTInteractiveChartProps {
  spec: InteractiveChartSpec;
  compact?: boolean;
  lineageFile?: WorkspaceFileItem;
  onZoom?: () => void;
  onOpenLineageFile?: (relPath: string) => void;
}

export function FinGPTInteractiveChart({
  spec,
  compact = false,
  lineageFile,
  onZoom,
  onOpenLineageFile,
}: FinGPTInteractiveChartProps) {
  const [hiddenSeries, setHiddenSeries] = useState<Record<number, boolean>>({});
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);
  const svgRef = useRef<SVGSVGElement>(null);

  const isScatter = spec.type === 'scatter';
  const hasRightAxis =
    spec.type === 'dual_axis' ||
    Boolean(spec.y_axis_right) ||
    spec.series.some((s) => s.axis === 'right');

  const width = 720;
  const height = compact ? 270 : 320;
  const padLeft = 56;
  const padRight = hasRightAxis ? 56 : 24;
  const padTop = 18;
  const padBottom = 40;
  const plotW = width - padLeft - padRight;
  const plotH = height - padTop - padBottom;

  const pointCount = useMemo(() => {
    const catLen = spec.x_axis?.categories?.length || 0;
    const maxData = spec.series.reduce((acc, s) => Math.max(acc, s.data.length), 0);
    return Math.max(1, catLen, maxData);
  }, [spec]);

  const categories = useMemo(() => {
    const raw = spec.x_axis?.categories || [];
    return Array.from({ length: pointCount }, (_, idx) => (raw[idx] !== undefined ? String(raw[idx]) : String(idx + 1)));
  }, [spec.x_axis?.categories, pointCount]);

  const visibleSeries = useMemo(
    () =>
      spec.series
        .map((s, idx) => ({ series: s, idx, color: SERIES_COLOR_VARS[idx % SERIES_COLOR_VARS.length] }))
        .filter(({ idx }) => !hiddenSeries[idx]),
    [spec.series, hiddenSeries],
  );

  const { leftBounds, rightBounds, scatterXBounds } = useMemo(() => {
    const leftVals: number[] = [];
    const rightVals: number[] = [];
    const xVals: number[] = [];
    let hasBarLeft = false;
    let hasBarRight = false;

    for (const { series } of visibleSeries) {
      const effectiveType = series.type || (spec.type === 'dual_axis' ? (series.axis === 'right' ? 'line' : 'bar') : spec.type);
      const isRight = hasRightAxis && series.axis === 'right';
      if (effectiveType === 'bar') {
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
    return {
      leftBounds: computeNiceBounds(leftVals, hasBarLeft),
      rightBounds: computeNiceBounds(rightVals.length ? rightVals : leftVals, hasBarRight),
      scatterXBounds: computeNiceBounds(xVals.length ? xVals : [0, 1], false),
    };
  }, [visibleSeries, spec.type, hasRightAxis, isScatter]);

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
    const effective = series.type || (spec.type === 'dual_axis' ? (series.axis === 'right' ? 'line' : 'bar') : spec.type);
    return effective === 'bar';
  });

  const barSeriesList = visibleSeries.filter(({ series }) => {
    const effective = series.type || (spec.type === 'dual_axis' ? (series.axis === 'right' ? 'line' : 'bar') : spec.type);
    return effective === 'bar';
  });

  const yTicks = [0, 0.25, 0.5, 0.75, 1];
  const xTickStep = Math.max(1, Math.ceil(pointCount / 7));

  const toggleSeries = (idx: number) => {
    setHiddenSeries((prev) => {
      const visibleCount = spec.series.filter((_, i) => !prev[i]).length;
      if (!prev[idx] && visibleCount <= 1) return prev;
      return { ...prev, [idx]: !prev[idx] };
    });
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

  const hoverTooltipRows = useMemo(() => {
    if (hoverIdx === null) return [];
    return visibleSeries.map(({ series, color }) => {
      const pt = series.data[hoverIdx];
      const y = pt !== undefined ? extractNumericY(pt) : null;
      const unit = series.unit || (series.axis === 'right' ? spec.y_axis_right?.unit : spec.y_axis?.unit) || '';
      return {
        name: series.name,
        color,
        valueText: y === null ? '--' : `${formatAxisNumber(y)}${unit ? ` ${unit}` : ''}`,
      };
    });
  }, [hoverIdx, visibleSeries, spec.y_axis?.unit, spec.y_axis_right?.unit]);

  const hoverHeading =
    hoverIdx === null
      ? ''
      : isScatter && visibleSeries[0]?.series.data[hoverIdx] !== undefined
        ? extractPointLabel(visibleSeries[0].series.data[hoverIdx], categories[hoverIdx] || `#${hoverIdx + 1}`)
        : categories[hoverIdx] || '';

  const dataPath = lineageFile?.lineage?.dataPaths?.[0];
  const scriptPath = lineageFile?.lineage?.scriptPath;
  const showAuditBar = Boolean(onZoom || (onOpenLineageFile && (dataPath || scriptPath)));

  return (
    <figure className="fg-ichart" data-interactive-chart="true" data-chart-type={spec.type}>
      <div className="fg-ichart-head">
        <div className="fg-ichart-titles">
          <strong className="fg-ichart-title">{spec.title}</strong>
          {spec.subtitle && <span className="fg-ichart-sub">{spec.subtitle}</span>}
        </div>
        <div className="fg-ichart-legend" role="group" aria-label="图例系列切换">
          {spec.series.map((s, idx) => {
            const off = Boolean(hiddenSeries[idx]);
            const color = SERIES_COLOR_VARS[idx % SERIES_COLOR_VARS.length];
            return (
              <button
                key={`${s.name}-${idx}`}
                type="button"
                className="fg-ichart-legend-btn"
                data-chart-legend-item={s.name}
                aria-pressed={!off}
                data-hidden={off ? 'true' : undefined}
                onClick={() => toggleSeries(idx)}
              >
                <span className="fg-ichart-swatch" style={{ backgroundColor: color }} aria-hidden="true" />
                <span>{s.name}</span>
              </button>
            );
          })}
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
          {spec.y_axis?.unit && (
            <text x={padLeft - 8} y={padTop - 5} textAnchor="end" className="fg-ichart-axis-unit">
              {spec.y_axis.unit}
            </text>
          )}
          {hasRightAxis && spec.y_axis_right?.unit && (
            <text x={width - padRight + 8} y={padTop - 5} textAnchor="start" className="fg-ichart-axis-unit">
              {spec.y_axis_right.unit}
            </text>
          )}

          {/* X Axis labels */}
          {!isScatter &&
            categories.map((cat, idx) => {
              if (idx % xTickStep !== 0 && idx !== pointCount - 1) return null;
              const x = mapCategoryX(idx, hasAnyBars);
              return (
                <text key={idx} x={x} y={height - 14} textAnchor="middle" className="fg-ichart-axis-label">
                  {cat.slice(0, 12)}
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
                  return (
                    <rect
                      key={pIdx}
                      x={x}
                      y={rectY}
                      width={singleW}
                      height={rectH}
                      rx={2}
                      fill={color}
                      fillOpacity={hoverIdx === null || hoverIdx === pIdx ? 0.86 : 0.45}
                    />
                  );
                })}
              </g>
            );
          })}

          {/* Area / Line / Scatter series */}
          {visibleSeries.map(({ series, idx, color }) => {
            const effective =
              series.type || (spec.type === 'dual_axis' ? (series.axis === 'right' ? 'line' : 'bar') : spec.type);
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
                return { x: mapCategoryX(pIdx, hasAnyBars), y: mapY(yVal, axis), pIdx };
              })
              .filter((c): c is { x: number; y: number; pIdx: number } => Boolean(c));

            if (!coords.length) return null;
            const linePath = coords.map((c, i) => `${i === 0 ? 'M' : 'L'}${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(' ');
            const baselineY = padTop + plotH;
            const areaPath =
              effective === 'area'
                ? `${linePath} L${coords[coords.length - 1].x.toFixed(1)},${baselineY} L${coords[0].x.toFixed(1)},${baselineY} Z`
                : '';

            return (
              <g key={`ln-${idx}`} data-series-name={series.name}>
                {areaPath && <path d={areaPath} fill={color} fillOpacity={0.14} />}
                <path d={linePath} fill="none" stroke={color} strokeWidth={2.1} strokeLinecap="round" strokeLinejoin="round" />
                {coords.map((c) => (
                  <circle
                    key={c.pIdx}
                    cx={c.x}
                    cy={c.y}
                    r={hoverIdx === c.pIdx ? 4.5 : coords.length <= 16 ? 2.6 : 0}
                    fill={color}
                  />
                ))}
              </g>
            );
          })}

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
          <div className="fg-ichart-tooltip" role="status" data-chart-tooltip="true">
            {hoverHeading && <strong className="fg-ichart-tooltip-head">{hoverHeading}</strong>}
            <ul className="fg-ichart-tooltip-list">
              {hoverTooltipRows.map((row) => (
                <li key={row.name}>
                  <span className="fg-ichart-swatch" style={{ backgroundColor: row.color }} aria-hidden="true" />
                  <span className="fg-ichart-tooltip-name">{row.name}</span>
                  <strong className="is-num">{row.valueText}</strong>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>

      {(spec.source_note || showAuditBar) && (
        <figcaption className="fg-ichart-foot">
          {spec.source_note && <span className="fg-ichart-source">{spec.source_note}</span>}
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
          const parsed = preview.chartSpec || parseInteractiveChartSpec(preview.text);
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
