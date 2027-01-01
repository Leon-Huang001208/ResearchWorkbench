import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Button } from '../components';
import { ShellIcon } from '../icons';
import '../styles/vibe-kline-ai.css';
import {
  KlineSignalDrawer,
  drawerRegimeMeta,
  formatAccuracyBucket,
  formatDrawerPct,
  formatDrawerPrice,
  type AccuracyStats,
  type BosPoint,
  type FvgZone,
  type KlineAiDrawPayload,
  type OrderBlock,
  type SupportResistanceLevel,
  type TimingZone,
} from './KlineSignalDrawer';

export type {
  AccuracyStatBucket,
  AccuracyStats,
  BarsPreviewPoint,
  BosPoint,
  DivisionVerdictItem,
  FactorBreakdownItem,
  FvgZone,
  KlineAiDrawPayload,
  KlineIndicators,
  OrderBlock,
  SupportResistanceLevel,
  TimingZone,
} from './KlineSignalDrawer';

export const KLINE_AI_API_PREFIX = '/api/research/f5-kline';
export const KLINE_AI_OVERLAY_SERIES_ID = 'rwb-kline-ai-overlay';

export interface KlineAiLayerState {
  timingZones: boolean;
  supportResistance: boolean;
  bos: boolean;
  fvg: boolean;
  orderBlocks: boolean;
  ma200: boolean;
}

export const DEFAULT_KLINE_AI_LAYERS: KlineAiLayerState = {
  timingZones: true,
  supportResistance: true,
  bos: true,
  fvg: true,
  orderBlocks: true,
  ma200: true,
};

export interface KlineLayerSpec {
  key: keyof KlineAiLayerState;
  label: string;
  apiKey: string;
}

export const KLINE_LAYER_SPECS: ReadonlyArray<KlineLayerSpec> = [
  { key: 'timingZones', label: '阶段择时带', apiKey: 'timing_zones' },
  { key: 'supportResistance', label: '支撑阻力', apiKey: 'support_resistance' },
  { key: 'bos', label: 'BOS 结构', apiKey: 'bos_points' },
  { key: 'fvg', label: 'FVG 缺口', apiKey: 'fvg_zones' },
  { key: 'orderBlocks', label: '订单块', apiKey: 'order_blocks' },
  { key: 'ma200', label: '200日线', apiKey: 'ma200' },
];

export interface OverlayPalette {
  up: string;
  down: string;
  success: string;
  warning: string;
  danger: string;
  info: string;
  text: string;
  muted: string;
  line: string;
  surface: string;
  accent: string;
}

export const TOKEN_FALLBACK_PALETTE: OverlayPalette = {
  up: 'var(--color-up)',
  down: 'var(--color-down)',
  success: 'var(--color-success)',
  warning: 'var(--color-warning)',
  danger: 'var(--color-danger)',
  info: 'var(--chart-s2)',
  text: 'var(--text)',
  muted: 'var(--muted)',
  line: 'var(--line)',
  surface: 'var(--surface)',
  accent: 'var(--accent)',
};

export interface BuildOverlayOptions {
  palette?: Partial<OverlayPalette>;
  xAxisDates?: ReadonlyArray<string>;
}

export interface EChartsMarkLineData {
  silent: boolean;
  animation: boolean;
  symbol: [string, string];
  data: Array<Record<string, unknown>>;
}

export interface EChartsMarkAreaData {
  silent: boolean;
  animation: boolean;
  data: Array<[Record<string, unknown>, Record<string, unknown>]>;
}

export interface EChartsMarkPointData {
  silent: boolean;
  animation: boolean;
  data: Array<Record<string, unknown>>;
}

export interface EChartsAiDrawOverlay {
  seriesId: string;
  hasOverlay: boolean;
  markLine: EChartsMarkLineData;
  markArea: EChartsMarkAreaData;
  markPoint: EChartsMarkPointData;
  series: Record<string, unknown>;
  counts: {
    timingZones: number;
    supportResistance: number;
    bosPoints: number;
    fvgZones: number;
    orderBlocks: number;
    ma200: number;
  };
}

export interface InlineWaveSegment {
  id: string;
  label: string;
  regime: 'bullish' | 'cautious' | 'risk';
  xPct: number;
  widthPct: number;
  zone: TimingZone;
}

export interface InlineWaveMarker {
  id: string;
  label: string;
  direction: 'bullish' | 'bearish';
  xPct: number;
  yPct: number;
  bos: BosPoint;
}

export interface InlineWaveGeometry {
  segments: InlineWaveSegment[];
  markers: InlineWaveMarker[];
  polylinePoints: string;
  startDate: string;
  endDate: string;
}

export interface KlineAiDrawBarProps {
  symbol: string;
  activeAsOf?: string;
  chartInstance?: unknown;
  onOverlaysChange?: (payload: KlineAiDrawPayload | null, layers: KlineAiLayerState) => void;
  onAskFinGPT?: (prompt: string) => void;
  fetchJson?: <T>(path: string, init?: RequestInit) => Promise<T>;
}

function asFiniteNumber(val: unknown): number | null {
  if (typeof val === 'number' && Number.isFinite(val)) return val;
  if (typeof val === 'string' && val.trim() !== '') {
    const parsed = Number(val);
    if (Number.isFinite(parsed)) return parsed;
  }
  return null;
}

function formatOverlayPrice(val: number): string {
  if (!Number.isFinite(val)) return '--';
  if (Math.abs(val) >= 1000) return val.toFixed(1);
  if (Math.abs(val) >= 10) return val.toFixed(2);
  return val.toFixed(3);
}

export function buildKlineAiUrl(symbol: string, asOf?: string, lookback = 250): string {
  const cleanSymbol = String(symbol || '').trim();
  const base = `${KLINE_AI_API_PREFIX}/${encodeURIComponent(cleanSymbol)}/ai-draw`;
  const params = new URLSearchParams();
  if (Number.isFinite(lookback) && lookback > 0) {
    params.set('lookback', String(Math.round(lookback)));
  }
  const trimmedAsOf = String(asOf || '').trim();
  if (trimmedAsOf) {
    params.set('as_of', trimmedAsOf);
  }
  const qs = params.toString();
  return qs ? `${base}?${qs}` : base;
}

export function normalizeKlineAiPayload(raw: unknown): KlineAiDrawPayload | null {
  if (!raw || typeof raw !== 'object') return null;
  const obj = raw as Record<string, unknown>;
  const root =
    obj.data && typeof obj.data === 'object' && !Array.isArray(obj.data)
      ? (obj.data as Record<string, unknown>)
      : obj;

  const symbol = typeof root.symbol === 'string' ? root.symbol : '';
  const supportResistance = Array.isArray(root.support_resistance)
    ? (root.support_resistance as SupportResistanceLevel[]).filter(
        (item) => item && typeof item.price === 'number' && Number.isFinite(item.price),
      )
    : [];
  const bosPoints = Array.isArray(root.bos_points)
    ? (root.bos_points as BosPoint[]).filter(
        (item) => item && typeof item.date === 'string' && typeof item.price === 'number' && Number.isFinite(item.price),
      )
    : [];
  const fvgZones = Array.isArray(root.fvg_zones)
    ? (root.fvg_zones as FvgZone[]).filter(
        (item) => item && typeof item.start_date === 'string' && typeof item.low === 'number' && typeof item.high === 'number',
      )
    : [];
  const orderBlocks = Array.isArray(root.order_blocks)
    ? (root.order_blocks as OrderBlock[]).filter(
        (item) => item && typeof item.date === 'string' && typeof item.low === 'number' && typeof item.high === 'number',
      )
    : [];
  const timingZones = Array.isArray(root.timing_zones)
    ? (root.timing_zones as TimingZone[]).filter(
        (item) => item && typeof item.start_date === 'string' && typeof item.end_date === 'string',
      )
    : [];
  const thinkingSteps = Array.isArray(root.thinking_steps)
    ? root.thinking_steps.map((s) => String(s)).filter(Boolean)
    : [];
  const keyLevelsSummary = Array.isArray(root.key_levels_summary)
    ? root.key_levels_summary.map((s) => String(s)).filter(Boolean)
    : [];
  const activeLayers = Array.isArray(root.active_layers)
    ? root.active_layers.map((s) => String(s)).filter(Boolean)
    : null;

  const rawIndicators =
    root.indicators && typeof root.indicators === 'object'
      ? (root.indicators as Record<string, unknown>)
      : null;
  const indLatest =
    rawIndicators?.latest && typeof rawIndicators.latest === 'object'
      ? (rawIndicators.latest as Record<string, unknown>)
      : null;
  const indSrc = indLatest || rawIndicators;
  const normalizedIndicators: KlineAiDrawPayload['indicators'] = indSrc
    ? {
        rsi14: asFiniteNumber(indSrc.rsi14),
        weekly_rsi14: asFiniteNumber(indSrc.weekly_rsi14),
        macd: asFiniteNumber(indSrc.macd ?? indSrc.macd_dif),
        macd_signal: asFiniteNumber(indSrc.macd_signal ?? indSrc.macd_dea),
        macd_hist: asFiniteNumber(indSrc.macd_hist),
        ma20: asFiniteNumber(indSrc.ma20),
        ma60: asFiniteNumber(indSrc.ma60),
        ma200: asFiniteNumber(indSrc.ma200),
        above_ma200: typeof indSrc.above_ma200 === 'boolean' ? indSrc.above_ma200 : null,
        close: asFiniteNumber(indSrc.close),
      }
    : null;

  let barsPreview: KlineAiDrawPayload['bars_preview'] = Array.isArray(root.bars_preview)
    ? (root.bars_preview as KlineAiDrawPayload['bars_preview'])
    : undefined;
  if (!barsPreview && rawIndicators?.series && typeof rawIndicators.series === 'object') {
    const seriesObj = rawIndicators.series as Record<string, unknown>;
    const sDates = Array.isArray(seriesObj.dates) ? seriesObj.dates : [];
    const sClose = Array.isArray(seriesObj.close) ? seriesObj.close : [];
    const sMa200 = Array.isArray(seriesObj.ma200) ? seriesObj.ma200 : [];
    if (sDates.length >= 2 && sDates.length === sClose.length) {
      const derived: NonNullable<KlineAiDrawPayload['bars_preview']> = [];
      for (let i = 0; i < sDates.length; i += 1) {
        const c = asFiniteNumber(sClose[i]);
        if (typeof sDates[i] === 'string' && c !== null) {
          derived.push({
            date: sDates[i] as string,
            close: c,
            ma200: asFiniteNumber(sMa200[i]),
          });
        }
      }
      if (derived.length >= 2) {
        barsPreview = derived;
      }
    }
  }

  return {
    symbol,
    name: typeof root.name === 'string' ? root.name : null,
    as_of: typeof root.as_of === 'string' ? root.as_of : null,
    lookback: asFiniteNumber(root.lookback),
    latest_date: typeof root.latest_date === 'string' ? root.latest_date : null,
    latest_close: asFiniteNumber(root.latest_close),
    bars_count: asFiniteNumber(root.bars_count),
    data_source: typeof root.data_source === 'string' ? root.data_source : null,
    elapsed_ms: asFiniteNumber(root.elapsed_ms ?? root.compute_ms),
    active_layers: activeLayers,
    prompt: typeof root.prompt === 'string' ? root.prompt : null,
    support_resistance: supportResistance,
    bos_points: bosPoints,
    fvg_zones: fvgZones,
    order_blocks: orderBlocks,
    indicators: normalizedIndicators,
    timing_zones: timingZones,
    thinking_steps: thinkingSteps,
    key_levels_summary: keyLevelsSummary,
    bars_preview: barsPreview,
    accuracy_stats:
      root.accuracy_stats && typeof root.accuracy_stats === 'object'
        ? (root.accuracy_stats as AccuracyStats)
        : null,
  };
}

export function applyBackendActiveLayers(
  activeLayers: ReadonlyArray<string> | null | undefined,
  fallback: KlineAiLayerState = DEFAULT_KLINE_AI_LAYERS,
): KlineAiLayerState {
  if (!Array.isArray(activeLayers) || activeLayers.length === 0) return { ...fallback };
  const lowered = new Set(activeLayers.map((item) => String(item || '').trim().toLowerCase()));
  if (lowered.has('all')) return { ...DEFAULT_KLINE_AI_LAYERS };
  return {
    timingZones: lowered.has('timing_zones') || lowered.has('timingzones') || lowered.has('timing'),
    supportResistance:
      lowered.has('support_resistance') || lowered.has('supportresistance') || lowered.has('sr'),
    bos: lowered.has('bos') || lowered.has('bos_points'),
    fvg: lowered.has('fvg') || lowered.has('fvg_zones'),
    orderBlocks: lowered.has('order_blocks') || lowered.has('orderblocks') || lowered.has('ob'),
    ma200: lowered.has('ma200') || lowered.has('ma_200'),
  };
}

export function snapDateToAxis(dateStr: string, xAxisDates?: ReadonlyArray<string>): string {
  if (!dateStr || !Array.isArray(xAxisDates) || xAxisDates.length === 0) return dateStr;
  if (xAxisDates.includes(dateStr)) return dateStr;
  // Find nearest trading date <= dateStr; if earlier than first bar, clamp to first bar
  let best = xAxisDates[0];
  for (let i = 0; i < xAxisDates.length; i += 1) {
    const candidate = xAxisDates[i];
    if (candidate <= dateStr) {
      best = candidate;
    } else {
      break;
    }
  }
  return best;
}

export function buildEChartsAiDrawOverlay(
  payload: KlineAiDrawPayload | null | undefined,
  layersInput?: Partial<KlineAiLayerState>,
  options?: BuildOverlayOptions,
): EChartsAiDrawOverlay {
  const layers: KlineAiLayerState = {
    ...DEFAULT_KLINE_AI_LAYERS,
    ...(layersInput || {}),
  };
  const palette: OverlayPalette = {
    ...TOKEN_FALLBACK_PALETTE,
    ...(options?.palette || {}),
  };
  const xAxisDates = options?.xAxisDates;

  const markLineItems: Array<Record<string, unknown>> = [];
  const markAreaItems: Array<[Record<string, unknown>, Record<string, unknown>]> = [];
  const markPointItems: Array<Record<string, unknown>> = [];
  const counts = {
    timingZones: 0,
    supportResistance: 0,
    bosPoints: 0,
    fvgZones: 0,
    orderBlocks: 0,
    ma200: 0,
  };

  if (payload) {
    // 1. Timing Zones -> ECharts markArea vertical phase bands (clickable via zoneId)
    if (layers.timingZones && Array.isArray(payload.timing_zones)) {
      for (const zone of payload.timing_zones) {
        const startX = snapDateToAxis(zone.start_date, xAxisDates);
        const endX = snapDateToAxis(zone.end_date, xAxisDates);
        const toneColor =
          zone.regime === 'bullish'
            ? palette.success
            : zone.regime === 'risk'
              ? palette.danger
              : palette.warning;
        markAreaItems.push([
          {
            name: zone.label || (zone.regime === 'bullish' ? '偏多择时' : zone.regime === 'risk' ? '防守警示' : '震荡观察'),
            xAxis: startX,
            zoneId: zone.id,
            overlayKind: 'timing_zone',
            itemStyle: {
              color: toneColor,
              opacity: zone.regime === 'cautious' ? 0.08 : 0.11,
            },
            label: {
              show: true,
              position: 'insideTopLeft',
              color: toneColor,
              fontSize: 10,
              fontWeight: 500,
              distance: 4,
            },
          },
          {
            xAxis: endX,
          },
        ]);
        counts.timingZones += 1;
      }
    }

    // 2. Support & Resistance -> horizontal markLine (+ subtle band markArea when band_low/band_high differ)
    if (layers.supportResistance && Array.isArray(payload.support_resistance)) {
      for (const lv of payload.support_resistance) {
        if (!Number.isFinite(lv.price)) continue;
        const isRes = lv.kind === 'resistance';
        const lineColor = isRes ? palette.danger : palette.success;
        markLineItems.push({
          name: lv.label || (isRes ? '阻力位' : '支撑位'),
          yAxis: lv.price,
          levelId: lv.id,
          overlayKind: 'support_resistance',
          lineStyle: {
            color: lineColor,
            width: lv.touches && lv.touches >= 3 ? 1.5 : 1,
            type: isRes ? 'dashed' : 'solid',
            opacity: 0.88,
          },
          label: {
            show: true,
            position: 'insideEndTop',
            formatter: `${lv.label || (isRes ? '阻力' : '支撑')} ${formatOverlayPrice(lv.price)}`,
            color: lineColor,
            fontSize: 10,
            fontWeight: 500,
          },
        });
        if (
          typeof lv.band_low === 'number' &&
          typeof lv.band_high === 'number' &&
          Number.isFinite(lv.band_low) &&
          Number.isFinite(lv.band_high) &&
          lv.band_high > lv.band_low
        ) {
          markAreaItems.push([
            {
              name: '',
              yAxis: lv.band_low,
              levelId: lv.id,
              overlayKind: 'sr_band',
              itemStyle: {
                color: lineColor,
                opacity: 0.06,
              },
              label: { show: false },
            },
            {
              yAxis: lv.band_high,
            },
          ]);
        }
        counts.supportResistance += 1;
      }
    }

    // 3. BOS Structure Breaks -> ECharts markPoint pins
    if (layers.bos && Array.isArray(payload.bos_points)) {
      payload.bos_points.forEach((pt, idx) => {
        if (!Number.isFinite(pt.price) || !pt.date) return;
        const isBull = pt.direction === 'bullish';
        const ptColor = isBull ? palette.up : palette.down;
        const coordX = snapDateToAxis(pt.date, xAxisDates);
        markPointItems.push({
          name: pt.label || (isBull ? 'BOS+' : 'BOS-'),
          coord: [coordX, pt.price],
          value: pt.label || (isBull ? 'BOS+' : 'BOS-'),
          bosIndex: idx,
          overlayKind: 'bos',
          symbol: 'triangle',
          symbolSize: 9,
          symbolRotate: isBull ? 0 : 180,
          itemStyle: {
            color: ptColor,
            borderColor: palette.surface,
            borderWidth: 1,
          },
          label: {
            show: true,
            position: isBull ? 'top' : 'bottom',
            distance: 4,
            formatter: pt.label || (isBull ? 'BOS+' : 'BOS-'),
            color: ptColor,
            fontSize: 10,
            fontWeight: 600,
          },
        });
        counts.bosPoints += 1;
      });
    }

    // 4. Fair Value Gaps (FVG) -> bounded price-time rectangles in markArea
    if (layers.fvg && Array.isArray(payload.fvg_zones)) {
      const fallbackEnd =
        payload.latest_date ||
        payload.as_of ||
        (Array.isArray(xAxisDates) && xAxisDates.length > 0 ? xAxisDates[xAxisDates.length - 1] : '');
      for (const gap of payload.fvg_zones) {
        if (!Number.isFinite(gap.low) || !Number.isFinite(gap.high) || !gap.start_date) continue;
        const startX = snapDateToAxis(gap.start_date, xAxisDates);
        const endX = snapDateToAxis(gap.end_date || fallbackEnd || gap.start_date, xAxisDates);
        const gapColor = gap.direction === 'bullish' ? palette.info : palette.warning;
        markAreaItems.push([
          {
            name: gap.label || (gap.filled ? 'FVG(已回补)' : 'FVG 缺口'),
            xAxis: startX,
            yAxis: Math.min(gap.low, gap.high),
            fvgId: gap.id,
            overlayKind: 'fvg',
            itemStyle: {
              color: gapColor,
              opacity: gap.filled ? 0.06 : 0.14,
              borderColor: gapColor,
              borderWidth: 1,
              borderType: gap.filled ? 'dotted' : 'dashed',
            },
            label: {
              show: true,
              position: 'insideLeft',
              color: gapColor,
              fontSize: 9,
            },
          },
          {
            xAxis: endX,
            yAxis: Math.max(gap.low, gap.high),
          },
        ]);
        counts.fvgZones += 1;
      }
    }

    // 5. Order Blocks -> bounded impulsive origin rectangles in markArea
    if (layers.orderBlocks && Array.isArray(payload.order_blocks)) {
      const fallbackEnd =
        payload.latest_date ||
        payload.as_of ||
        (Array.isArray(xAxisDates) && xAxisDates.length > 0 ? xAxisDates[xAxisDates.length - 1] : '');
      for (const ob of payload.order_blocks) {
        if (!Number.isFinite(ob.low) || !Number.isFinite(ob.high) || !ob.date) continue;
        const startX = snapDateToAxis(ob.date, xAxisDates);
        const endX = snapDateToAxis(ob.end_date || fallbackEnd || ob.date, xAxisDates);
        const obColor = ob.direction === 'bullish' ? palette.up : palette.down;
        markAreaItems.push([
          {
            name: ob.label || (ob.direction === 'bullish' ? '多头订单块' : '空头订单块'),
            xAxis: startX,
            yAxis: Math.min(ob.low, ob.high),
            orderBlockId: ob.id,
            overlayKind: 'order_block',
            itemStyle: {
              color: obColor,
              opacity: 0.1,
              borderColor: obColor,
              borderWidth: 1,
              borderType: 'solid',
            },
            label: {
              show: true,
              position: 'insideRight',
              color: obColor,
              fontSize: 9,
            },
          },
          {
            xAxis: endX,
            yAxis: Math.max(ob.low, ob.high),
          },
        ]);
        counts.orderBlocks += 1;
      }
    }

    // 6. MA200 Reference Line
    const ma200Val = payload.indicators?.ma200;
    if (layers.ma200 && typeof ma200Val === 'number' && Number.isFinite(ma200Val) && ma200Val > 0) {
      markLineItems.push({
        name: 'MA200',
        yAxis: ma200Val,
        overlayKind: 'ma200',
        lineStyle: {
          color: palette.info,
          width: 1.5,
          type: 'dotted',
          opacity: 0.9,
        },
        label: {
          show: true,
          position: 'insideStartTop',
          formatter: `MA200 ${formatOverlayPrice(ma200Val)}`,
          color: palette.info,
          fontSize: 10,
          fontWeight: 600,
        },
      });
      counts.ma200 = 1;
    }
  }

  const hasOverlay =
    markLineItems.length > 0 || markAreaItems.length > 0 || markPointItems.length > 0;

  const markLine: EChartsMarkLineData = {
    silent: false,
    animation: false,
    symbol: ['none', 'none'],
    data: markLineItems,
  };
  const markArea: EChartsMarkAreaData = {
    silent: false,
    animation: false,
    data: markAreaItems,
  };
  const markPoint: EChartsMarkPointData = {
    silent: false,
    animation: false,
    data: markPointItems,
  };

  const series: Record<string, unknown> = {
    id: KLINE_AI_OVERLAY_SERIES_ID,
    name: '结构与择时标注',
    type: 'line',
    xAxisIndex: 0,
    yAxisIndex: 0,
    data: [],
    silent: false,
    animation: false,
    showSymbol: false,
    z: 6,
    markLine,
    markArea,
    markPoint,
  };

  return {
    seriesId: KLINE_AI_OVERLAY_SERIES_ID,
    hasOverlay,
    markLine,
    markArea,
    markPoint,
    series,
    counts,
  };
}

export function applyOverlayToChartInstance(
  chartInstance: unknown,
  overlay: EChartsAiDrawOverlay,
): boolean {
  if (!chartInstance || typeof chartInstance !== 'object') return false;
  const chart = chartInstance as {
    setOption?: (opt: Record<string, unknown>, notMerge?: boolean) => void;
    isDisposed?: () => boolean;
  };
  if (typeof chart.setOption !== 'function') return false;
  if (typeof chart.isDisposed === 'function' && chart.isDisposed()) return false;
  try {
    chart.setOption({ series: [overlay.series] }, false);
    return true;
  } catch {
    return false;
  }
}

export function extractXAxisDatesFromChart(chartInstance: unknown): string[] | undefined {
  if (!chartInstance || typeof chartInstance !== 'object') return undefined;
  const chart = chartInstance as {
    getOption?: () => Record<string, unknown>;
    isDisposed?: () => boolean;
  };
  if (typeof chart.getOption !== 'function') return undefined;
  if (typeof chart.isDisposed === 'function' && chart.isDisposed()) return undefined;
  try {
    const opt = chart.getOption();
    const xAxis = Array.isArray(opt?.xAxis) ? (opt.xAxis[0] as Record<string, unknown>) : null;
    if (xAxis && Array.isArray(xAxis.data) && xAxis.data.length > 0) {
      return xAxis.data.map((d) => String(d));
    }
  } catch {
    return undefined;
  }
  return undefined;
}

export function buildInlineWaveGeometry(payload: KlineAiDrawPayload | null): InlineWaveGeometry {
  if (!payload) {
    return { segments: [], markers: [], polylinePoints: '', startDate: '', endDate: '' };
  }
  const zones = payload.timing_zones || [];
  const bosPoints = payload.bos_points || [];
  const preview = payload.bars_preview || [];

  const allDates: string[] = [];
  for (const p of preview) {
    if (p.date) allDates.push(p.date);
  }
  for (const z of zones) {
    if (z.start_date) allDates.push(z.start_date);
    if (z.end_date) allDates.push(z.end_date);
  }
  for (const b of bosPoints) {
    if (b.date) allDates.push(b.date);
  }
  allDates.sort();

  const startDate = allDates[0] || '';
  const endDate = allDates[allDates.length - 1] || startDate;
  const startMs = Date.parse(startDate);
  const endMs = Date.parse(endDate);
  const spanMs = Number.isFinite(startMs) && Number.isFinite(endMs) && endMs > startMs ? endMs - startMs : 0;

  const toXPct = (dateStr: string, fallbackIndex: number, fallbackTotal: number): number => {
    const ms = Date.parse(dateStr);
    if (spanMs > 0 && Number.isFinite(ms)) {
      return Math.max(0, Math.min(100, ((ms - startMs) / spanMs) * 100));
    }
    if (fallbackTotal <= 1) return 0;
    return (fallbackIndex / fallbackTotal) * 100;
  };

  const segments: InlineWaveSegment[] = zones.map((zone, idx) => {
    const x1 = toXPct(zone.start_date, idx, Math.max(1, zones.length));
    const x2 = toXPct(zone.end_date, idx + 1, Math.max(1, zones.length));
    const widthPct = Math.max(4, Math.min(100 - x1, x2 - x1 || 100 / Math.max(1, zones.length)));
    return {
      id: zone.id || `zone-${idx}`,
      label: zone.label || drawerRegimeMeta(zone.regime).label,
      regime: zone.regime,
      xPct: Number(x1.toFixed(2)),
      widthPct: Number(widthPct.toFixed(2)),
      zone,
    };
  });

  let polylinePoints = '';
  let minP = Infinity;
  let maxP = -Infinity;
  if (preview.length >= 2) {
    for (const pt of preview) {
      if (Number.isFinite(pt.close)) {
        minP = Math.min(minP, pt.close);
        maxP = Math.max(maxP, pt.close);
      }
    }
    const pSpan = maxP > minP ? maxP - minP : 1;
    polylinePoints = preview
      .map((pt, idx) => {
        const x = (idx / Math.max(1, preview.length - 1)) * 100;
        const y = 86 - ((pt.close - minP) / pSpan) * 72;
        return `${x.toFixed(2)},${y.toFixed(2)}`;
      })
      .join(' ');
  }

  const markers: InlineWaveMarker[] = bosPoints.map((bos, idx) => {
    const xPct = toXPct(bos.date, idx, Math.max(1, bosPoints.length));
    let yPct = bos.direction === 'bullish' ? 28 : 72;
    if (Number.isFinite(minP) && maxP > minP && Number.isFinite(bos.price)) {
      yPct = Math.max(12, Math.min(88, 86 - ((bos.price - minP) / (maxP - minP)) * 72));
    }
    return {
      id: bos.id || `bos-${idx}`,
      label: bos.label || (bos.direction === 'bullish' ? 'BOS+' : 'BOS-'),
      direction: bos.direction,
      xPct: Number(xPct.toFixed(2)),
      yPct: Number(yPct.toFixed(2)),
      bos,
    };
  });

  return { segments, markers, polylinePoints, startDate, endDate };
}

function resolveRuntimeOverlayPalette(): OverlayPalette {
  if (typeof window === 'undefined' || typeof document === 'undefined' || typeof window.getComputedStyle !== 'function') {
    return TOKEN_FALLBACK_PALETTE;
  }
  try {
    const styles = window.getComputedStyle(document.documentElement);
    const pick = (token: string, fallback: string) => styles.getPropertyValue(token).trim() || fallback;
    return {
      up: pick('--color-up', TOKEN_FALLBACK_PALETTE.up),
      down: pick('--color-down', TOKEN_FALLBACK_PALETTE.down),
      success: pick('--color-success', TOKEN_FALLBACK_PALETTE.success),
      warning: pick('--color-warning', TOKEN_FALLBACK_PALETTE.warning),
      danger: pick('--color-danger', TOKEN_FALLBACK_PALETTE.danger),
      info: pick('--chart-s2', TOKEN_FALLBACK_PALETTE.info),
      text: pick('--text', TOKEN_FALLBACK_PALETTE.text),
      muted: pick('--muted', TOKEN_FALLBACK_PALETTE.muted),
      line: pick('--line', TOKEN_FALLBACK_PALETTE.line),
      surface: pick('--surface', TOKEN_FALLBACK_PALETTE.surface),
      accent: pick('--accent', TOKEN_FALLBACK_PALETTE.accent),
    };
  } catch {
    return TOKEN_FALLBACK_PALETTE;
  }
}

async function defaultFetchJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(path, {
    credentials: 'same-origin',
    ...init,
    headers: {
      Accept: 'application/json',
      ...(init?.body ? { 'Content-Type': 'application/json' } : {}),
      ...(init?.headers || {}),
    },
  });
  if (!response.ok) {
    let detail = `请求失败 (${response.status})`;
    try {
      const errBody = (await response.json()) as { detail?: string; message?: string };
      if (errBody?.detail) detail = String(errBody.detail);
      else if (errBody?.message) detail = String(errBody.message);
    } catch {
      // keep status message
    }
    throw new Error(detail);
  }
  return (await response.json()) as T;
}

export function KlineAiDrawBar({
  symbol,
  activeAsOf = '',
  chartInstance = null,
  onOverlaysChange,
  onAskFinGPT,
  fetchJson,
}: KlineAiDrawBarProps) {
  const [payload, setPayload] = useState<KlineAiDrawPayload | null>(null);
  const [layers, setLayers] = useState<KlineAiLayerState>(() => ({ ...DEFAULT_KLINE_AI_LAYERS }));
  const [asOf, setAsOf] = useState<string>(activeAsOf);
  const [promptInput, setPromptInput] = useState<string>('');
  const [loading, setLoading] = useState<boolean>(false);
  const [errorMsg, setErrorMsg] = useState<string>('');
  const [selectedZone, setSelectedZone] = useState<TimingZone | null>(null);
  const [selectedBos, setSelectedBos] = useState<BosPoint | null>(null);
  const [drawerOpen, setDrawerOpen] = useState<boolean>(false);

  const abortRef = useRef<AbortController | null>(null);
  const prevSymbolRef = useRef<string>(symbol);

  const requestJson = fetchJson || defaultFetchJson;

  // Sync PIT date when parent activeAsOf changes
  useEffect(() => {
    setAsOf(activeAsOf || '');
  }, [activeAsOf]);

  // Clear stale annotations when switching symbols
  useEffect(() => {
    if (prevSymbolRef.current !== symbol) {
      prevSymbolRef.current = symbol;
      abortRef.current?.abort();
      setPayload(null);
      setErrorMsg('');
      setSelectedZone(null);
      setSelectedBos(null);
      setDrawerOpen(false);
    }
  }, [symbol]);

  // Abort pending fetch on unmount
  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  const currentOverlay = useMemo(() => {
    const xAxisDates = extractXAxisDatesFromChart(chartInstance);
    return buildEChartsAiDrawOverlay(payload, layers, {
      palette: resolveRuntimeOverlayPalette(),
      xAxisDates,
    });
  }, [payload, layers, chartInstance]);

  // Apply overlay cleanly to chartInstance & notify parent on every payload/layer change
  useEffect(() => {
    if (chartInstance) {
      applyOverlayToChartInstance(chartInstance, currentOverlay);
    }
    onOverlaysChange?.(payload, layers);
  }, [chartInstance, currentOverlay, payload, layers, onOverlaysChange]);

  // Wire ECharts click-to-penetrate listener when chartInstance supports .on/.off
  useEffect(() => {
    if (!chartInstance || typeof chartInstance !== 'object' || !payload) return;
    const chart = chartInstance as {
      on?: (event: string, handler: (params: Record<string, unknown>) => void) => void;
      off?: (event: string, handler: (params: Record<string, unknown>) => void) => void;
    };
    if (typeof chart.on !== 'function') return;

    const handleChartClick = (params: Record<string, unknown>) => {
      const data = params?.data as Record<string, unknown> | undefined;
      if (!data) return;
      if (data.overlayKind === 'timing_zone' && typeof data.zoneId === 'string') {
        const match = payload.timing_zones.find((z) => z.id === data.zoneId);
        if (match) {
          setSelectedBos(null);
          setSelectedZone(match);
          setDrawerOpen(true);
        }
      } else if (data.overlayKind === 'bos' && typeof data.bosIndex === 'number') {
        const match = payload.bos_points[data.bosIndex];
        if (match) {
          setSelectedZone(null);
          setSelectedBos(match);
          setDrawerOpen(true);
        }
      }
    };

    chart.on('click', handleChartClick);
    return () => {
      chart.off?.('click', handleChartClick);
    };
  }, [chartInstance, payload]);

  const runAnnotateGet = useCallback(
    async (overrideAsOf?: string) => {
      const cleanSymbol = String(symbol || '').trim();
      if (!cleanSymbol) {
        setErrorMsg('请先选择具体证券代码后再执行结构标注');
        return;
      }
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      setLoading(true);
      setErrorMsg('');
      try {
        const effectiveDate = overrideAsOf !== undefined ? overrideAsOf : asOf;
        const url = buildKlineAiUrl(cleanSymbol, effectiveDate);
        const raw = await requestJson<unknown>(url, { method: 'GET', signal: controller.signal });
        if (controller.signal.aborted) return;
        const normalized = normalizeKlineAiPayload(raw);
        if (!normalized) {
          setErrorMsg('未获取到有效 K 线标注数据');
          return;
        }
        setPayload(normalized);
        if (normalized.active_layers && normalized.active_layers.length > 0) {
          setLayers((prev) => applyBackendActiveLayers(normalized.active_layers, prev));
        }
      } catch (err) {
        if ((err as { name?: string })?.name === 'AbortError') return;
        setErrorMsg(err instanceof Error ? err.message : '结构与择时计算失败');
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    },
    [symbol, asOf, requestJson],
  );

  const runAnnotatePost = useCallback(
    async (promptText: string) => {
      const cleanSymbol = String(symbol || '').trim();
      if (!cleanSymbol) {
        setErrorMsg('请先选择具体证券代码后再执行筛选标注');
        return;
      }
      const trimmedPrompt = promptText.trim();
      if (!trimmedPrompt) {
        await runAnnotateGet();
        return;
      }
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      setLoading(true);
      setErrorMsg('');
      try {
        const url = `${KLINE_AI_API_PREFIX}/${encodeURIComponent(cleanSymbol)}/ai-draw`;
        const enabledLayerKeys = KLINE_LAYER_SPECS.filter((spec) => layers[spec.key]).map(
          (spec) => spec.apiKey,
        );
        const raw = await requestJson<unknown>(url, {
          method: 'POST',
          signal: controller.signal,
          headers: {
            'Content-Type': 'application/json',
            'X-Research-User-Action': '?1',
          },
          body: JSON.stringify({
            lookback: 250,
            as_of: asOf.trim() || undefined,
            prompt: trimmedPrompt,
            layers: enabledLayerKeys,
          }),
        });
        if (controller.signal.aborted) return;
        const normalized = normalizeKlineAiPayload(raw);
        if (!normalized) {
          setErrorMsg('未获取到有效筛选标注结果');
          return;
        }
        setPayload(normalized);
        if (normalized.active_layers && normalized.active_layers.length > 0) {
          setLayers((prev) => applyBackendActiveLayers(normalized.active_layers, prev));
        }
      } catch (err) {
        if ((err as { name?: string })?.name === 'AbortError') return;
        setErrorMsg(err instanceof Error ? err.message : '指令筛选标注失败');
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    },
    [symbol, asOf, layers, requestJson, runAnnotateGet],
  );

  const handleClear = useCallback(() => {
    abortRef.current?.abort();
    setLoading(false);
    setErrorMsg('');
    setPayload(null);
    setSelectedZone(null);
    setSelectedBos(null);
    setDrawerOpen(false);
  }, []);

  const toggleLayer = useCallback((key: keyof KlineAiLayerState) => {
    setLayers((prev) => ({ ...prev, [key]: !prev[key] }));
  }, []);

  const openZoneDrawer = useCallback((zone: TimingZone) => {
    setSelectedBos(null);
    setSelectedZone(zone);
    setDrawerOpen(true);
  }, []);

  const openBosDrawer = useCallback((bos: BosPoint) => {
    setSelectedZone(null);
    setSelectedBos(bos);
    setDrawerOpen(true);
  }, []);

  const layerCounts = useMemo(() => {
    if (!payload) return null;
    return {
      timingZones: payload.timing_zones.length,
      supportResistance: payload.support_resistance.length,
      bos: payload.bos_points.length,
      fvg: payload.fvg_zones.length,
      orderBlocks: payload.order_blocks.length,
      ma200: payload.indicators?.ma200 ? 1 : 0,
    } as Record<keyof KlineAiLayerState, number>;
  }, [payload]);

  const waveGeom = useMemo(() => buildInlineWaveGeometry(payload), [payload]);

  const accuracySummary = useMemo(() => {
    const stats = payload?.accuracy_stats;
    if (!stats) return null;
    return {
      lookback: stats.lookback_bars ?? null,
      honestyNote: stats.honesty_note || '',
      fvgFillPct:
        typeof stats.fvg_fill_rate_pct === 'number' && Number.isFinite(stats.fvg_fill_rate_pct)
          ? `${stats.fvg_fill_rate_pct.toFixed(1)}%`
          : '--',
      buckets: [
        { key: 'sup', label: '支撑反弹', ...formatAccuracyBucket(stats.support_bounce, '10日') },
        { key: 'res', label: '阻力受阻', ...formatAccuracyBucket(stats.resistance_reject, '10日') },
        { key: 'bos-up', label: 'BOS+', ...formatAccuracyBucket(stats.bos_bullish, '20日') },
        { key: 'bos-dn', label: 'BOS-', ...formatAccuracyBucket(stats.bos_bearish, '20日') },
      ],
    };
  }, [payload]);

  return (
    <section
      className="vibe-kline-bar"
      data-kline-ai-bar=""
      data-symbol={symbol}
      aria-label="K线结构与择时标注工具栏"
    >
      {/* Row 1: Primary Deterministic Trigger + Quick Instruction + PIT Time Machine + Clear */}
      <div className="vibe-kline-toolbar">
        <div className="vibe-kline-brand">
          <Button
            variant="primary"
            size="sm"
            pending={loading}
            data-kline-ai-trigger=""
            onClick={() => {
              void runAnnotateGet();
            }}
          >
            <ShellIcon name="candles" className="vibe-kline-icon" />
            结构与择时标注
          </Button>
          <span className="vibe-kline-subtitle" data-tooltip="全部支撑阻力、BOS、FVG、订单块与择时带均由本地规则引擎确定性计算，零大模型幻觉、0 Token">
            纯代码确定性计算 · 0 Token
          </span>
        </div>

        <form
          className="vibe-kline-prompt-form"
          onSubmit={(event) => {
            event.preventDefault();
            void runAnnotatePost(promptInput);
          }}
        >
          <input
            type="text"
            className="vibe-kline-prompt-input"
            value={promptInput}
            onChange={(event) => setPromptInput(event.currentTarget.value)}
            placeholder="输入标注指令，如：只看支撑阻力与缺口"
            aria-label="标注图层筛选指令"
            data-kline-ai-prompt=""
          />
          <Button variant="ghost" size="sm" type="submit" pending={loading} data-kline-ai-submit="">
            <ShellIcon name="search" className="vibe-kline-icon" />
            应用
          </Button>
        </form>

        <div className="vibe-kline-pit-group">
          <label className="vibe-kline-pit-label" data-tooltip="PIT 时光机：冻结任意历史交易日，查看当日视角下的严格无前视标注">
            <ShellIcon name="calendarClock" className="vibe-kline-icon" />
            <span>PIT</span>
            <input
              type="date"
              className="vibe-kline-pit-input"
              value={asOf}
              onChange={(event) => {
                const nextDate = event.currentTarget.value;
                setAsOf(nextDate);
                if (payload) {
                  void runAnnotateGet(nextDate);
                }
              }}
              aria-label="PIT 时光机日期"
              data-kline-ai-asof=""
            />
          </label>
          {asOf ? (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setAsOf('');
                if (payload) {
                  void runAnnotateGet('');
                }
              }}
            >
              最新
            </Button>
          ) : null}

          <Button
            variant="danger"
            size="sm"
            disabled={!payload && !loading}
            data-kline-ai-clear=""
            onClick={handleClear}
          >
            <ShellIcon name="trash" className="vibe-kline-icon" />
            清除标注
          </Button>
        </div>
      </div>

      {/* Row 2: Borderless Pure-Luminance Layer Toggles (UI_STANDARDS Module 8) */}
      <div className="vibe-kline-layer-row" role="group" aria-label="标注图层开关">
        <div className="vibe-kline-layer-toggles">
          {KLINE_LAYER_SPECS.map((spec) => {
            const active = layers[spec.key];
            const count = layerCounts ? layerCounts[spec.key] : null;
            return (
              <button
                key={spec.key}
                type="button"
                className={`vibe-kline-layer-btn${active ? ' is-active' : ''}`}
                aria-pressed={active}
                data-kline-layer={spec.apiKey}
                onClick={() => toggleLayer(spec.key)}
              >
                <span>{spec.label}</span>
                {count !== null ? <span className="vibe-kline-layer-count">{count}</span> : null}
              </button>
            );
          })}
        </div>

        {payload ? (
          <div className="vibe-kline-status-meta">
            {payload.as_of || payload.latest_date ? (
              <span className="vibe-kline-num">PIT 截至 {payload.as_of || payload.latest_date}</span>
            ) : null}
            {typeof payload.elapsed_ms === 'number' && Number.isFinite(payload.elapsed_ms) ? (
              <span className="vibe-kline-num">{payload.elapsed_ms.toFixed(0)} ms</span>
            ) : null}
          </div>
        ) : null}
      </div>

      {/* Error Banner */}
      {errorMsg ? (
        <div className="vibe-kline-error" role="alert" data-kline-ai-error="">
          <ShellIcon name="warning" className="vibe-kline-icon" />
          <span>{errorMsg}</span>
        </div>
      ) : null}

      {/* Row 3: Historical Accuracy Empirical Strip (pure deterministic PIT) */}
      {accuracySummary ? (
        <div className="vibe-kline-accuracy-strip" data-kline-accuracy-strip="" aria-label="历史命中率实证">
          <div className="vibe-kline-accuracy-head">
            <ShellIcon name="activity" className="vibe-kline-icon" />
            <span className="vibe-kline-accuracy-title">历史命中率实证（纯代码 PIT）</span>
            {accuracySummary.lookback ? (
              <span className="vibe-kline-num vibe-kline-muted">
                近 {accuracySummary.lookback} 根日线
              </span>
            ) : null}
          </div>
          <div className="vibe-kline-accuracy-items">
            {accuracySummary.buckets.map((b) => (
              <span key={b.key} className="vibe-kline-accuracy-item">
                <span className="vibe-kline-muted">{b.label}</span>
                <strong className="vibe-kline-num">{b.primary}</strong>
                <span className="vibe-kline-num vibe-kline-muted">({b.detail})</span>
              </span>
            ))}
            <span className="vibe-kline-accuracy-item">
              <span className="vibe-kline-muted">FVG 回补率</span>
              <strong className="vibe-kline-num">{accuracySummary.fvgFillPct}</strong>
            </span>
          </div>
          {accuracySummary.honestyNote ? (
            <span className="vibe-kline-honesty-inline" data-tooltip={accuracySummary.honestyNote}>
              {accuracySummary.honestyNote}
            </span>
          ) : null}
        </div>
      ) : null}

      {/* Row 4: Loaded Analysis Body (Thinking Steps + Playbook + Interactive Wave Strip + Clickable Zones) */}
      {payload ? (
        <div className="vibe-kline-analysis" data-kline-ai-analysis="">
          {/* Collapsible Calculation Steps + Multi-Timeframe Readout */}
          {payload.thinking_steps.length > 0 ? (
            <details className="vibe-kline-steps" data-kline-thinking-steps="">
              <summary className="vibe-kline-steps-summary">
                <ShellIcon name="chevronRight" className="vibe-kline-step-chevron" />
                <span>思考步骤（看了 {payload.thinking_steps.length} 步 · 纯规则引擎）</span>
                {payload.indicators ? (
                  <span className="vibe-kline-ind-readout vibe-kline-num">
                    日RSI {payload.indicators.rsi14 !== null && payload.indicators.rsi14 !== undefined ? payload.indicators.rsi14.toFixed(1) : '--'}
                    {' · '}周RSI {payload.indicators.weekly_rsi14 !== null && payload.indicators.weekly_rsi14 !== undefined ? payload.indicators.weekly_rsi14.toFixed(1) : '--'}
                    {' · '}MA200 {formatDrawerPrice(payload.indicators.ma200)}
                  </span>
                ) : null}
              </summary>
              <ol className="vibe-kline-steps-list">
                {payload.thinking_steps.map((step, idx) => (
                  <li key={`${idx}-${step.slice(0, 16)}`}>{step}</li>
                ))}
              </ol>
            </details>
          ) : null}

          {/* Trend IQ Style 3-4 Line Key-Level Playbook */}
          {payload.key_levels_summary.length > 0 ? (
            <div className="vibe-kline-playbook" data-kline-playbook="" aria-label="关键价位剧本">
              <div className="vibe-kline-playbook-head">
                <ShellIcon name="info" className="vibe-kline-icon" />
                <span>关键价位剧本</span>
              </div>
              <ul className="vibe-kline-playbook-list">
                {payload.key_levels_summary.map((line, idx) => (
                  <li key={`${idx}-${line.slice(0, 16)}`} className="vibe-kline-num-mixed">
                    {line}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {/* Inline Mini Annotated Wave Strip + Clickable Timing Zone Cards */}
          {waveGeom.segments.length > 0 || payload.bos_points.length > 0 ? (
            <div className="vibe-kline-wave-section" data-kline-wave-strip="">
              <div className="vibe-kline-wave-head">
                <span className="vibe-kline-wave-title">
                  <ShellIcon name="layers" className="vibe-kline-icon" />
                  阶段择时带与结构突破（点击卡片穿透白盒因子与大组 PIT 裁决）
                </span>
                {waveGeom.startDate && waveGeom.endDate ? (
                  <span className="vibe-kline-num vibe-kline-muted">
                    {waveGeom.startDate} ~ {waveGeom.endDate}
                  </span>
                ) : null}
              </div>

              {/* Compact SVG Mini Wave Strip */}
              <svg
                className="vibe-kline-wave-svg"
                viewBox="0 0 100 24"
                preserveAspectRatio="none"
                role="img"
                aria-label="阶段择时带时间轴预览"
              >
                {waveGeom.segments.map((seg) => (
                  <rect
                    key={seg.id}
                    x={seg.xPct}
                    y={2}
                    width={seg.widthPct}
                    height={20}
                    className={`vibe-kline-wave-rect is-${seg.regime}`}
                    onClick={() => openZoneDrawer(seg.zone)}
                  />
                ))}
                {waveGeom.polylinePoints ? (
                  <polyline
                    points={waveGeom.polylinePoints
                      .split(' ')
                      .map((pair) => {
                        const [x, y] = pair.split(',').map(Number);
                        const scaledY = 2 + (y / 100) * 20;
                        return `${x.toFixed(2)},${scaledY.toFixed(2)}`;
                      })
                      .join(' ')}
                    className="vibe-kline-wave-line"
                  />
                ) : null}
                {waveGeom.markers.map((m) => (
                  <line
                    key={m.id}
                    x1={m.xPct}
                    y1={2}
                    x2={m.xPct}
                    y2={22}
                    className={`vibe-kline-wave-bos is-${m.direction}`}
                  />
                ))}
              </svg>

              {/* Clickable Border-First Timing Zone Cards (Zero Pills, Zero Dots) */}
              {payload.timing_zones.length > 0 ? (
                <div className="vibe-kline-zone-grid" role="list" aria-label="阶段择时带列表">
                  {payload.timing_zones.map((zone) => {
                    const meta = drawerRegimeMeta(zone.regime);
                    const isSelected = drawerOpen && selectedZone?.id === zone.id;
                    return (
                      <button
                        key={zone.id}
                        type="button"
                        role="listitem"
                        className={`vibe-kline-zone-card${isSelected ? ' is-selected' : ''}`}
                        data-kline-zone-card={zone.id}
                        onClick={() => openZoneDrawer(zone)}
                      >
                        <div className="vibe-kline-zone-card-top">
                          <span className={`vibe-kline-tone-tag ${meta.toneClass}`}>
                            {zone.label || meta.label}
                          </span>
                          {typeof zone.score === 'number' && Number.isFinite(zone.score) ? (
                            <span className="vibe-kline-num vibe-kline-zone-score">
                              {zone.score.toFixed(0)}分
                            </span>
                          ) : null}
                        </div>
                        <div className="vibe-kline-zone-dates vibe-kline-num">
                          {zone.start_date} ~ {zone.end_date}
                        </div>
                        {zone.trigger_reason ? (
                          <p
                            className="vibe-kline-zone-reason rwb-ellipsis"
                            data-tooltip={zone.trigger_reason}
                          >
                            {zone.trigger_reason}
                          </p>
                        ) : null}
                        <span className="vibe-kline-zone-cta">
                          穿透因子与 PIT 裁决
                          <ShellIcon name="arrowRight" className="vibe-kline-icon-xs" />
                        </span>
                      </button>
                    );
                  })}
                </div>
              ) : null}

              {/* Clickable BOS Structure Items */}
              {payload.bos_points.length > 0 ? (
                <div className="vibe-kline-bos-row" aria-label="BOS 结构突破点">
                  {payload.bos_points.map((bos, idx) => (
                    <button
                      key={bos.id || `${bos.date}-${idx}`}
                      type="button"
                      className="vibe-kline-bos-item"
                      data-kline-bos-item={idx}
                      onClick={() => openBosDrawer(bos)}
                    >
                      <ShellIcon
                        name={bos.direction === 'bullish' ? 'trendingUp' : 'trendingDown'}
                        className={`vibe-kline-icon ${bos.direction === 'bullish' ? 'is-up' : 'is-down'}`}
                      />
                      <span className="vibe-kline-bos-label">{bos.label}</span>
                      <span className="vibe-kline-num vibe-kline-muted">
                        {bos.date} · {formatDrawerPrice(bos.price)}
                      </span>
                    </button>
                  ))}
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      ) : null}

      {/* White-Box Signal Penetration Drawer */}
      <KlineSignalDrawer
        open={drawerOpen}
        onClose={() => setDrawerOpen(false)}
        symbol={symbol}
        asOf={asOf || payload?.as_of || payload?.latest_date}
        zone={selectedZone}
        bosPoint={selectedBos}
        payload={payload}
        onAskFinGPT={onAskFinGPT}
      />
    </section>
  );
}

export { formatDrawerPct, formatDrawerPrice };
export default KlineAiDrawBar;
