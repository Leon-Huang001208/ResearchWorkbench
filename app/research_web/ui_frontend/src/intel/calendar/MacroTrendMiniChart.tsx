import { formatShortPeriodDate, formatTrendDelta, formatTrendNumber } from './helpers';
import type { CalendarMacroTrendPayload } from './types';

export function MacroTrendMiniChart({ trend }: { trend: CalendarMacroTrendPayload }) {
  const points = (trend.points || []).slice(-6);
  if (!trend.available || points.length === 0) return null;

  const width = 240;
  const height = 64;
  const padX = 14;
  const padTop = 10;
  const padBottom = 10;
  const plotW = width - padX * 2;
  const plotH = height - padTop - padBottom;

  const values = points.map((p) => p.value);
  const minVal = Math.min(...values);
  const maxVal = Math.max(...values);
  const span = maxVal - minVal;

  const coords = points.map((pt, idx) => {
    const x = points.length === 1 ? width / 2 : padX + (idx / (points.length - 1)) * plotW;
    const norm = span > 1e-9 ? (pt.value - minVal) / span : 0.5;
    const y = padTop + (1 - norm) * plotH;
    return { ...pt, x, y, norm };
  });

  const polylinePoints = coords.map((c) => `${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(' ');
  const barWidth = Math.min(18, Math.max(8, plotW / Math.max(points.length, 3) - 8));
  const deltaInfo = formatTrendDelta(trend.delta, trend.unit);

  return (
    <section className="rwb-cal2-trend-card" data-cal-macro-trend="true" aria-label="宏观近 6 期历史趋势">
      <div className="rwb-cal2-trend-head">
        <span className="rwb-cal2-trend-title" data-tooltip={`${trend.series_name}（近 ${points.length} 期）`}>
          近 {points.length} 期 · {trend.series_name}
        </span>
        <span className="rwb-cal2-trend-stats">
          <span className="rwb-cal2-trend-latest">{formatTrendNumber(trend.latest_value, trend.unit)}</span>
          {deltaInfo ? (
            <span className={`rwb-cal2-trend-delta ${deltaInfo.cls}`} data-tooltip="较前一期变动">
              {deltaInfo.text}
            </span>
          ) : null}
        </span>
      </div>

      <svg
        className="rwb-cal2-trend-svg"
        viewBox={`0 0 ${width} ${height}`}
        role="img"
        aria-label={`${trend.series_name}近${points.length}期趋势图`}
      >
        <line
          x1={padX}
          y1={height - padBottom}
          x2={width - padX}
          y2={height - padBottom}
          stroke="var(--line)"
          strokeWidth="1"
        />
        <line
          x1={padX}
          y1={padTop}
          x2={width - padX}
          y2={padTop}
          stroke="var(--line)"
          strokeWidth="1"
          strokeDasharray="2 3"
          opacity="0.65"
        />
        {coords.map((c, idx) => {
          const isLatest = idx === coords.length - 1;
          const barH = Math.max(4, height - padBottom - c.y);
          return (
            <rect
              key={`bar-${c.date}`}
              x={(c.x - barWidth / 2).toFixed(1)}
              y={(height - padBottom - barH).toFixed(1)}
              width={barWidth.toFixed(1)}
              height={barH.toFixed(1)}
              rx="2"
              fill={isLatest ? 'var(--accent)' : 'var(--color-well)'}
              opacity={isLatest ? '0.24' : '0.85'}
            >
              <title>{`${c.date}: ${formatTrendNumber(c.value, trend.unit)}`}</title>
            </rect>
          );
        })}
        {coords.length >= 2 ? (
          <polyline
            points={polylinePoints}
            fill="none"
            stroke="var(--text)"
            strokeWidth="1.65"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
        ) : null}
        {coords.map((c, idx) => {
          const isLatest = idx === coords.length - 1;
          return (
            <circle
              key={`pt-${c.date}`}
              cx={c.x.toFixed(1)}
              cy={c.y.toFixed(1)}
              r={isLatest ? '3' : '2'}
              fill={isLatest ? 'var(--accent)' : 'var(--surface)'}
              stroke={isLatest ? 'var(--accent)' : 'var(--text)'}
              strokeWidth="1.5"
            >
              <title>{`${c.date}: ${formatTrendNumber(c.value, trend.unit)}`}</title>
            </circle>
          );
        })}
      </svg>

      <div className="rwb-cal2-trend-points">
        {points.map((pt, idx) => (
          <div
            key={pt.date}
            className={`rwb-cal2-trend-pt${idx === points.length - 1 ? ' is-latest' : ''}`}
            data-tooltip={`${pt.date}: ${formatTrendNumber(pt.value, trend.unit)}`}
          >
            <span className="rwb-cal2-trend-pt-val">{formatTrendNumber(pt.value)}</span>
            <span className="rwb-cal2-trend-pt-date">{formatShortPeriodDate(pt.date)}</span>
          </div>
        ))}
      </div>
    </section>
  );
}
