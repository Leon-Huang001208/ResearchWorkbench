import React from 'react';
import type { PreviewKlineBar } from './asset-workspace-helpers';

export function WatchlistMiniChart({ bars, tone }: { bars: PreviewKlineBar[]; tone?: string }) {
  if (!bars || bars.length < 2) {
    return (
      <div className="asset-wl-chart-empty rwb-inline-skel-chart" role="status" aria-label="正在加载近期日线走势">
        <div className="rwb-skel-bar is-chart" />
      </div>
    );
  }
  const w = 320;
  const h = 152;
  const padX = 6;
  const padTop = 12;
  const priceBottom = 112;
  const volTop = 120;
  const volBottom = 148;
  const closes = bars.map((b) => Number(b.close)).filter(Number.isFinite);
  if (closes.length < 2) return null;
  const minVal = Math.min(...closes);
  const maxVal = Math.max(...closes);
  const span = Math.max(maxVal - minVal, maxVal * 0.005 || 1);
  const toX = (i: number) => padX + (i / (closes.length - 1)) * (w - padX * 2);
  const toY = (v: number) => padTop + (1 - (v - minVal) / span) * (priceBottom - padTop);
  const linePoints = closes.map((v, i) => `${toX(i).toFixed(1)},${toY(v).toFixed(1)}`).join(' ');
  const areaPoints = `${padX},${priceBottom} ${linePoints} ${(w - padX).toFixed(1)},${priceBottom}`;
  const ma5Points = closes
    .map((_, i) => {
      const start = Math.max(0, i - 4);
      const slice = closes.slice(start, i + 1);
      const avg = slice.reduce((a, b) => a + b, 0) / slice.length;
      return `${toX(i).toFixed(1)},${toY(avg).toFixed(1)}`;
    })
    .join(' ');
  const vols = bars.map((b) => Math.max(0, Number(b.volume) || 0));
  const maxVol = Math.max(...vols, 1);
  const barW = Math.max(1.5, ((w - padX * 2) / bars.length) * 0.65);
  const strokeClass = tone === 'down' ? 'is-down' : 'is-up';
  const midY = (padTop + priceBottom) / 2;
  return (
    <div className="asset-wl-chart-box">
      <div className="asset-wl-chart-bounds">
        <span>高 {maxVal.toFixed(2)}</span>
        <span>
          {bars[0]?.date?.slice(5)} ~ {bars[bars.length - 1]?.date?.slice(5)}
        </span>
        <span>低 {minVal.toFixed(2)}</span>
      </div>
      <svg
        className={`asset-wl-mini-svg ${strokeClass}`}
        viewBox={`0 0 ${w} ${h}`}
        preserveAspectRatio="none"
        role="img"
        aria-label="近期日线与成交量走势"
      >
        <line className="wl-grid" x1={padX} y1={padTop} x2={w - padX} y2={padTop} />
        <line className="wl-grid" x1={padX} y1={midY} x2={w - padX} y2={midY} />
        <line className="wl-grid" x1={padX} y1={priceBottom} x2={w - padX} y2={priceBottom} />
        <polygon className="wl-area" points={areaPoints} />
        <polyline className="wl-ma5" points={ma5Points} fill="none" />
        <polyline className="wl-line" points={linePoints} fill="none" />
        {bars.map((b, i) => {
          const vh = Math.max(1, (vols[i] / maxVol) * (volBottom - volTop));
          const up = Number(b.close) >= Number(b.open ?? b.close);
          return (
            <rect
              key={b.date || i}
              className={up ? 'wl-vol-up' : 'wl-vol-down'}
              x={(toX(i) - barW / 2).toFixed(1)}
              y={(volBottom - vh).toFixed(1)}
              width={barW.toFixed(1)}
              height={vh.toFixed(1)}
            />
          );
        })}
      </svg>
    </div>
  );
}

export function WatchlistDayRange({
  low,
  high,
  open,
  price,
  tone,
}: {
  low?: string;
  high?: string;
  open?: string;
  price?: string;
  tone?: string;
}) {
  const l = Number(low);
  const h = Number(high);
  const p = Number(price);
  const o = Number(open);
  if (!Number.isFinite(l) || !Number.isFinite(h) || !Number.isFinite(p) || h <= l) return null;
  const pct = Math.max(0, Math.min(100, ((p - l) / (h - l)) * 100));
  const openPct = Number.isFinite(o) ? Math.max(0, Math.min(100, ((o - l) / (h - l)) * 100)) : null;
  return (
    <div className="asset-wl-range" aria-label={`日内区间 ${low} 至 ${high}`}>
      <div className="asset-wl-range-head">
        <span>日内区间</span>
        <span>
          {low} – {high}
        </span>
      </div>
      <div className="asset-wl-range-track">
        <span
          className={`asset-wl-range-fill${tone && tone !== 'flat' ? ` tone-${tone}` : ''}`}
          style={{ width: `${pct}%` }}
        />
        {openPct !== null ? (
          <span className="asset-wl-range-open" style={{ left: `${openPct}%` }} title={`今开 ${open}`} />
        ) : null}
        <span
          className={`asset-wl-range-dot${tone && tone !== 'flat' ? ` tone-${tone}` : ''}`}
          style={{ left: `${pct}%` }}
          title={`现价 ${price}`}
        />
      </div>
    </div>
  );
}
