import { useCallback, useEffect, useRef, type RefObject } from 'react';
import { emitSelectToAsk } from '../vibe/selectToAskBus';
import type { KlineAiDrawPayload, KlineAiLayerState } from '../vibe/KlineAiDrawBar';

export interface KlineAiOverlayDeps {
  mainCanvasRef: RefObject<HTMLDivElement | null>;
  symbol: string;
  chartHeight: number;
  layoutHeight: number;
  visibleStart: unknown;
  visibleEnd: unknown;
  period: unknown;
  adjustment: unknown;
  overlay: unknown;
}

export function useKlineAiOverlays({
  mainCanvasRef,
  symbol,
  chartHeight,
  layoutHeight,
  visibleStart,
  visibleEnd,
  period,
  adjustment,
  overlay,
}: KlineAiOverlayDeps) {
  const klineOverlayStateRef = useRef<{
    payload: KlineAiDrawPayload | null;
    layers: KlineAiLayerState;
  } | null>(null);
  const klineOverlayTimerRef = useRef<number | null>(null);

  const getMainEChartsInstance = useCallback((): unknown => {
    const el = mainCanvasRef.current;
    if (!el || typeof globalThis === 'undefined') return null;
    const ec = (globalThis as { echarts?: { getInstanceByDom?: (dom: HTMLElement) => unknown } }).echarts;
    return ec?.getInstanceByDom?.(el) ?? null;
  }, [mainCanvasRef]);

  const applyActiveKlineOverlay = useCallback(() => {
    const inst = getMainEChartsInstance();
    if (!inst) return;
    void import('../vibe/KlineAiDrawBar').then((mod) => {
      const latest = klineOverlayStateRef.current;
      const currentInst = getMainEChartsInstance();
      if (!currentInst) return;
      const dates = mod.extractXAxisDatesFromChart(currentInst);
      const nextOverlay = mod.buildEChartsAiDrawOverlay(
        latest?.payload ?? null,
        latest?.layers ?? mod.DEFAULT_KLINE_AI_LAYERS,
        { xAxisDates: dates },
      );
      mod.applyOverlayToChartInstance(currentInst, nextOverlay);
    });
  }, [getMainEChartsInstance]);

  const handleKlineOverlaysChange = useCallback(
    (payload: KlineAiDrawPayload | null, layers: KlineAiLayerState) => {
      klineOverlayStateRef.current = payload ? { payload, layers } : null;
      if (klineOverlayTimerRef.current !== null && typeof window !== 'undefined') {
        window.clearTimeout(klineOverlayTimerRef.current);
        klineOverlayTimerRef.current = null;
      }
      applyActiveKlineOverlay();
      if (payload && typeof window !== 'undefined') {
        klineOverlayTimerRef.current = window.setTimeout(() => {
          klineOverlayTimerRef.current = null;
          applyActiveKlineOverlay();
        }, 220);
      }
    },
    [applyActiveKlineOverlay],
  );

  useEffect(() => {
    return () => {
      if (klineOverlayTimerRef.current !== null && typeof window !== 'undefined') {
        window.clearTimeout(klineOverlayTimerRef.current);
        klineOverlayTimerRef.current = null;
      }
    };
  }, []);

  useEffect(() => {
    const active = klineOverlayStateRef.current;
    if (!active?.payload) return;
    const rafId =
      typeof requestAnimationFrame === 'function'
        ? requestAnimationFrame(() => {
            applyActiveKlineOverlay();
          })
        : 0;
    return () => {
      if (rafId && typeof cancelAnimationFrame === 'function') cancelAnimationFrame(rafId);
    };
  }, [
    applyActiveKlineOverlay,
    chartHeight,
    layoutHeight,
    visibleStart,
    visibleEnd,
    period,
    adjustment,
    overlay,
    symbol,
  ]);

  const handleAskFinGPTFromKline = useCallback(
    (prompt: string) => {
      emitSelectToAsk(
        {
          sourceModule: 'asset_f9',
          selectionKind: 'chart_range',
          label: symbol ? `${symbol} K 线结构标注` : 'K 线结构标注',
          symbol: symbol || undefined,
          presetIntent: 'custom',
          customQuestion: prompt,
        },
        { navigateToFinGPT: true },
      );
    },
    [symbol],
  );

  return {
    getMainEChartsInstance,
    handleKlineOverlaysChange,
    handleAskFinGPTFromKline,
  };
}
