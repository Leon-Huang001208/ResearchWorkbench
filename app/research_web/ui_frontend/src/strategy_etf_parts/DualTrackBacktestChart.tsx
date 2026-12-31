import React, { memo, useMemo, useState } from 'react';
import { toNum } from './etfSimHelpers';
import type { AnyRow } from './etfSimTypes';

export const DualTrackBacktestChart = memo(function DualTrackBacktestChart({
  curve,
  benchmarkLabel,
}: {
  curve: AnyRow[];
  benchmarkLabel: string;
}) {
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const points = useMemo(
    () =>
      (Array.isArray(curve) ? curve : [])
        .map((p) => ({
          date: String(p?.date || ''),
          pNav: toNum(p?.portfolio_nav),
          bNav: toNum(p?.benchmark_nav),
          dd: toNum(p?.drawdown_pct) ?? 0,
        }))
        .filter((p): p is { date: string; pNav: number; bNav: number | null; dd: number } => p.pNav !== null),
    [curve],
  );

  if (points.length < 2) {
    return <div className="rwb-strat-chart-empty">暂无净值与回撤曲线数据</div>;
  }

  const w = 680;
  const navH = 140;
  const ddH = 68;
  const padY = 10;

  const navVals: number[] = [];
  for (const p of points) {
    navVals.push(p.pNav);
    if (p.bNav !== null) navVals.push(p.bNav);
  }
  const navLo = Math.min(...navVals, 1);
  const navHi = Math.max(...navVals, 1);
  const navSpan = Math.max(navHi - navLo, 0.02);

  const ddLo = Math.min(...points.map((p) => p.dd), -1);
  const ddSpan = Math.max(Math.abs(ddLo), 1);

  const xAt = (i: number) => (i / (points.length - 1)) * w;
  const yNav = (v: number) => padY + (1 - (v - navLo) / navSpan) * (navH - padY * 2);
  const yDd = (v: number) => padY + (Math.abs(Math.min(0, v)) / ddSpan) * (ddH - padY * 2);

  const pLine = points.map((p, i) => `${xAt(i).toFixed(1)},${yNav(p.pNav).toFixed(1)}`).join(' ');
  const pArea = `0,${(navH - padY).toFixed(1)} ${pLine} ${w},${(navH - padY).toFixed(1)}`;
  const bLine = points
    .map((p, i) => (p.bNav !== null ? `${xAt(i).toFixed(1)},${yNav(p.bNav).toFixed(1)}` : null))
    .filter(Boolean)
    .join(' ');
  const ddLine = points.map((p, i) => `${xAt(i).toFixed(1)},${yDd(p.dd).toFixed(1)}`).join(' ');
  const ddArea = `0,${padY.toFixed(1)} ${ddLine} ${w},${padY.toFixed(1)}`;

  const pctLeft = hoverIdx !== null ? (hoverIdx / Math.max(1, points.length - 1)) * 100 : 0;
  const hovered = hoverIdx !== null ? points[hoverIdx] : null;

  const handleMove = (ev: React.MouseEvent<HTMLDivElement>) => {
    const rect = ev.currentTarget.getBoundingClientRect();
    if (!rect.width) return;
    const rel = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
    setHoverIdx(Math.round(rel * (points.length - 1)));
  };

  return (
    <div className="rwb-strat-dual-chart">
      <div className="rwb-strat-dual-legend">
        <span className="rwb-strat-legend-item">
          <span className="rwb-strat-swatch equity" />
          组合净值
        </span>
        <span className="rwb-strat-legend-item">
          <span className="rwb-strat-swatch cash" />
          {benchmarkLabel}
        </span>
        <span className="rwb-strat-legend-item">
          <span className="rwb-strat-swatch rwb-strat-swatch-dd" />
          组合回撤 %
        </span>
      </div>

      <div
        className="rwb-strat-dual-interactive"
        onMouseMove={handleMove}
        onMouseLeave={() => setHoverIdx(null)}
      >
        <div className="rwb-strat-nav-canvas">
          <svg
            className="rwb-strat-spark tone-accent"
            viewBox={`0 0 ${w} ${navH}`}
            preserveAspectRatio="none"
            role="img"
            aria-label="组合与基准净值走势"
          >
            <line
              className="rwb-strat-spark-ref"
              x1={0}
              y1={yNav(1).toFixed(1)}
              x2={w}
              y2={yNav(1).toFixed(1)}
              vectorEffect="non-scaling-stroke"
            />
            <polygon className="rwb-strat-spark-area" points={pArea} />
            {bLine ? (
              <polyline
                className="rwb-strat-bench-line"
                points={bLine}
                fill="none"
                vectorEffect="non-scaling-stroke"
              />
            ) : null}
            <polyline className="rwb-strat-spark-line" points={pLine} fill="none" vectorEffect="non-scaling-stroke" />
          </svg>
        </div>

        <div className="rwb-strat-dd-canvas">
          <svg
            className="rwb-strat-spark rwb-strat-dd-svg"
            viewBox={`0 0 ${w} ${ddH}`}
            preserveAspectRatio="none"
            role="img"
            aria-label="组合动态回撤曲线"
          >
            <line
              className="rwb-strat-spark-ref"
              x1={0}
              y1={padY.toFixed(1)}
              x2={w}
              y2={padY.toFixed(1)}
              vectorEffect="non-scaling-stroke"
            />
            <polygon className="rwb-strat-dd-area" points={ddArea} />
            <polyline className="rwb-strat-dd-line" points={ddLine} fill="none" vectorEffect="non-scaling-stroke" />
          </svg>
        </div>

        {hovered ? (
          <>
            <div className="rwb-strat-crosshair" style={{ left: `${pctLeft.toFixed(2)}%` }} />
            <div
              className={`rwb-strat-tooltip${pctLeft > 62 ? ' is-left' : ''}`}
              style={{ left: `${Math.min(96, Math.max(4, pctLeft)).toFixed(2)}%` }}
            >
              <div className="rwb-strat-tip-date rwb-strat-num">{hovered.date}</div>
              <div className="rwb-strat-tip-row">
                <span>组合净值</span>
                <strong className="rwb-strat-num">{hovered.pNav.toFixed(3)}</strong>
              </div>
              {hovered.bNav !== null ? (
                <div className="rwb-strat-tip-row">
                  <span>基准净值</span>
                  <strong className="rwb-strat-num">{hovered.bNav.toFixed(3)}</strong>
                </div>
              ) : null}
              <div className="rwb-strat-tip-row">
                <span>动态回撤</span>
                <strong className="rwb-strat-num rwb-strat-danger">{hovered.dd.toFixed(2)}%</strong>
              </div>
            </div>
          </>
        ) : null}
      </div>

      <div className="rwb-strat-chart-xaxis rwb-strat-num">
        <span>{points[0].date}</span>
        <span>最小回撤 {ddLo.toFixed(1)}%</span>
        <span>{points[points.length - 1].date}</span>
      </div>
    </div>
  );
});
