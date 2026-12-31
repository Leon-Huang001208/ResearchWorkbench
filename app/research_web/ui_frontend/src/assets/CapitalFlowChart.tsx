import React, { useEffect, useRef } from 'react';
import type { AssetTopicBlock } from '../workspace-types';
import {
  type ChartJsInstanceLike,
  type ChartJsLike,
  readCapitalChartTheme,
} from './asset-workspace-helpers';

function applyCapitalChartTheme(instance: ChartJsInstanceLike) {
  const next = readCapitalChartTheme();
  const opts = instance.options;
  if (!opts) return;
  if (opts.plugins?.legend?.labels) opts.plugins.legend.labels.color = next.text;
  if (opts.plugins?.tooltip) {
    opts.plugins.tooltip.backgroundColor = next.surface;
    opts.plugins.tooltip.titleColor = next.text;
    opts.plugins.tooltip.bodyColor = next.text;
    opts.plugins.tooltip.borderColor = next.line;
  }
  if (opts.scales) {
    for (const axis of Object.values(opts.scales)) {
      if (axis.ticks) axis.ticks.color = next.muted;
      if (axis.grid) axis.grid.color = next.line;
    }
  }
  instance.update?.('none');
}

export function CapitalFlowChart({
  block,
  themeVersion,
}: {
  block: AssetTopicBlock;
  themeVersion?: number;
}) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const instanceRef = useRef<ChartJsInstanceLike | null>(null);
  const chart = block.chart;
  const externallyObserved = themeVersion !== undefined;

  useEffect(() => {
    const canvas = canvasRef.current;
    const ChartCtor = (globalThis as { Chart?: ChartJsLike }).Chart;
    if (!canvas || !ChartCtor || !chart?.labels?.length) return;

    const datasets = chart.series?.length
      ? chart.series.map((s) => ({ label: s.name, data: s.values }))
      : [{ label: chart.title || '资金净流向', data: chart.values || [] }];

    const initialTheme = readCapitalChartTheme();
    const instance = new ChartCtor(canvas, {
      type: 'bar',
      data: {
        labels: chart.labels,
        datasets,
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { labels: { color: initialTheme.text } },
          tooltip: {
            backgroundColor: initialTheme.surface,
            titleColor: initialTheme.text,
            bodyColor: initialTheme.text,
            borderColor: initialTheme.line,
            borderWidth: 1,
          },
        },
        scales: {
          x: { ticks: { color: initialTheme.muted }, grid: { color: initialTheme.line } },
          y: { ticks: { color: initialTheme.muted }, grid: { color: initialTheme.line } },
        },
      },
    });
    instanceRef.current = instance;
    canvas.setAttribute('data-chart-ready', 'true');

    let themeObserver: MutationObserver | null = null;
    if (
      !externallyObserved &&
      typeof MutationObserver !== 'undefined' &&
      typeof document !== 'undefined' &&
      document.documentElement
    ) {
      themeObserver = new MutationObserver(() => {
        applyCapitalChartTheme(instance);
      });
      themeObserver.observe(document.documentElement, {
        attributes: true,
        attributeFilter: ['data-theme', 'data-theme-preset', 'data-market-color'],
      });
    }

    return () => {
      themeObserver?.disconnect();
      instance.destroy();
      instanceRef.current = null;
      canvas.removeAttribute('data-chart-ready');
    };
  }, [chart, externallyObserved]);

  useEffect(() => {
    if (!externallyObserved || !instanceRef.current) return;
    applyCapitalChartTheme(instanceRef.current);
  }, [externallyObserved, themeVersion]);

  if (!chart) return null;

  return (
    <div className="asset-capital-chart">
      {chart.title ? <div className="asset-block-subtitle">{chart.title}</div> : null}
      <div className="asset-capital-canvas-wrap">
        <canvas ref={canvasRef} data-capital-flow-canvas="" />
      </div>
      {!(globalThis as { Chart?: ChartJsLike }).Chart && chart.values?.length ? (
        <div className="fingpt-mini-bars" aria-label={chart.title || '资金流向'}>
          {chart.values.map((val, idx) => {
            const max = Math.max(...(chart.values || []).map((v) => Math.abs(v)), 1);
            const pct = Math.max(8, Math.round((Math.abs(val) / max) * 100));
            return (
              <div key={`${block.id}-cf-${idx}`} className="fingpt-mini-bar-col">
                <div className="fingpt-mini-bar" style={{ height: `${pct}%` }} />
                <span className="fingpt-mini-bar-label">{chart.labels?.[idx] ?? `${idx + 1}`}</span>
              </div>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
