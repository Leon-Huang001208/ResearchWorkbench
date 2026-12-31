import { useEffect, useMemo, useRef, useState } from 'react';
import {
  buildF9FinancialsChartOption,
  buildF9MarginChartOption,
  readF9ChartPalette,
  type F9FinPeriodId,
} from '../../asset-f9-model';

interface EChartsInstanceLike {
  setOption: (option: Record<string, unknown>, notMerge?: boolean) => void;
  resize?: () => void;
  dispose?: () => void;
}

interface EChartsLibLike {
  init?: (
    dom: HTMLElement,
    theme?: string | null,
    opts?: { devicePixelRatio?: number },
  ) => EChartsInstanceLike;
}

export function F9EChartsCanvas({
  kind,
  rows,
  periodFilter = 'all',
  ariaLabel,
}: {
  kind: 'financials' | 'margin';
  rows: Array<Record<string, any>>;
  periodFilter?: F9FinPeriodId;
  ariaLabel: string;
}) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const instanceRef = useRef<EChartsInstanceLike | null>(null);
  const lastSigRef = useRef<string>('');
  const [themeTick, setThemeTick] = useState(0);

  const dataSig = useMemo(() => {
    const first = rows[0] || {};
    const last = rows[rows.length - 1] || {};
    if (kind === 'margin') {
      return `m:${rows.length}:${first.date || first.TRADE_DATE || ''}:${last.date || last.TRADE_DATE || ''}:${last.rzye ?? last.financing_balance ?? ''}:${last.rqye ?? ''}`;
    }
    return `f:${periodFilter}:${rows.length}:${first.REPORTDATE || first.REPORT_DATE || first.date || ''}:${last.REPORTDATE || last.REPORT_DATE || last.date || ''}:${first.TOTAL_OPERATE_INCOME ?? first.TOTALOPERATEREVE ?? ''}:${first.PARENT_NETPROFIT ?? first.PARENTNETPROFIT ?? ''}`;
  }, [kind, rows, periodFilter]);

  useEffect(() => {
    if (typeof MutationObserver === 'undefined' || typeof document === 'undefined' || !document.documentElement) {
      return;
    }
    const observer = new MutationObserver(() => {
      setThemeTick((t) => t + 1);
    });
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme', 'data-theme-preset', 'data-market-color'],
    });
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    const el = containerRef.current;
    const echartsLib = (globalThis as { echarts?: EChartsLibLike }).echarts;
    if (!el || !echartsLib?.init) return;

    const palette = readF9ChartPalette(el);
    const fullKey = `${kind}|${dataSig}|${themeTick}|${JSON.stringify(palette)}`;
    if (instanceRef.current && fullKey === lastSigRef.current) return;

    const option =
      kind === 'margin'
        ? buildF9MarginChartOption(rows, palette)
        : buildF9FinancialsChartOption(rows, palette, periodFilter);

    if (!instanceRef.current) {
      try {
        instanceRef.current = echartsLib.init(el, null, {
          devicePixelRatio: typeof window !== 'undefined' ? window.devicePixelRatio || 1 : 1,
        });
      } catch {
        instanceRef.current = null;
        return;
      }
    }
    try {
      instanceRef.current.setOption(option, true);
      lastSigRef.current = fullKey;
    } catch {
      // Ignore synthetic chart error
    }
  }, [kind, rows, periodFilter, dataSig, themeTick]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el || typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(() => {
      try {
        instanceRef.current?.resize?.();
      } catch {
        // Ignore resize error
      }
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  useEffect(() => {
    return () => {
      try {
        instanceRef.current?.dispose?.();
      } catch {
        // Ignore dispose error
      }
      instanceRef.current = null;
      lastSigRef.current = '';
    };
  }, [kind]);

  return (
    <div
      ref={containerRef}
      className="rwb-f9-chart"
      data-f9-chart={kind}
      role="img"
      aria-label={ariaLabel}
    />
  );
}
