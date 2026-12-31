import React, { memo, useMemo, useState } from 'react';
import {
  AnyRow,
  SCALE_BAROMETER_INDICES,
  assetHref,
  fmtSignedPct,
  normalizeIndexSeries,
  toneOf,
} from '../market-metrics';
import { EmptyAction, HubSkeleton } from './MarketPrimitives';
import { useRafHoverIndex } from './visibilityGuard';

export const ScaleBarometerCard = memo(function ScaleBarometerCard({
  scaleSeriesByCode,
  loading,
  onRefresh,
  titleSlot,
}: {
  scaleSeriesByCode: Record<string, AnyRow[]>;
  loading: boolean;
  onRefresh: () => void;
  titleSlot?: React.ReactNode;
}) {
  const [rangeDays, setRangeDays] = useState<5 | 20 | 60>(20);
  const [focusCode, setFocusCode] = useState('');
  const { hoverIdx, scheduleHoverIdx, clearHoverIdx } = useRafHoverIndex();

  const built = useMemo(
    () =>
      SCALE_BAROMETER_INDICES.map((meta) => {
        const raw = normalizeIndexSeries(scaleSeriesByCode?.[meta.code] || []);
        const slice = raw.slice(-(rangeDays + 1));
        if (slice.length < 2) return { ...meta, points: [] as Array<{ date: string; pct: number }>, latestCum: null as number | null };
        const base = slice[0].close;
        const points = slice.map((p) => ({
          date: p.date,
          pct: ((p.close - base) / base) * 100,
        }));
        return { ...meta, points, latestCum: points[points.length - 1]?.pct ?? null };
      }),
    [scaleSeriesByCode, rangeDays],
  );

  const activeSeries = useMemo(() => built.filter((s) => s.points.length >= 2), [built]);
  const styleSpread = useMemo(() => {
    if (activeSeries.length < 2) return null;
    const byCode = new Map<string, (typeof activeSeries)[number]>(activeSeries.map((s) => [s.code, s]));
    const growth = byCode.get('000688.SH') || byCode.get('399006.SZ');
    const large = byCode.get('000016.SH') || byCode.get('000300.SH');
    if (growth?.latestCum == null || large?.latestCum == null || growth.code === large.code) return null;
    const spread = growth.latestCum - large.latestCum;
    const bias = Math.abs(spread) < 0.8 ? '风格均衡' : spread > 0 ? '成长占优' : '权重占优';
    const tone: 'up' | 'down' | 'flat' = Math.abs(spread) < 0.8 ? 'flat' : spread > 0 ? 'up' : 'down';
    return {
      tone,
      text: `${bias} · ${growth.label}−${large.label} ${fmtSignedPct(spread, 1)}`,
      tooltip: `${rangeDays}日区间：${growth.label} ${fmtSignedPct(growth.latestCum)} vs ${large.label} ${fmtSignedPct(large.latestCum)}`,
    };
  }, [activeSeries, rangeDays]);

  const chartModel = useMemo(() => {
    if (!activeSeries.length) return null;
    const allDates = [...new Set(activeSeries.flatMap((s) => s.points.map((p) => p.date)))].sort();
    const dateIdx = new Map(allDates.map((d, i) => [d, i]));
    const allVals = activeSeries.flatMap((s) => s.points.map((p) => p.pct));
    let lo = Math.min(0, ...allVals);
    let hi = Math.max(0, ...allVals);
    const padVal = Math.max(0.5, (hi - lo) * 0.12);
    lo -= padVal;
    hi += padVal;
    const span = Math.max(1, hi - lo);
    const w = 1000;
    const h = 210;
    const padTop = 10;
    const padBot = 10;
    const plotH = h - padTop - padBot;
    const xAt = (i: number) => (allDates.length > 1 ? (i / (allDates.length - 1)) * w : w / 2);
    const yAt = (v: number) => padTop + (1 - (v - lo) / span) * plotH;
    const zeroPct = Math.max(4, Math.min(96, ((hi - 0) / span) * 100));
    const lines = activeSeries.map((s) => {
      const valByDate = new Map(s.points.map((p) => [p.date, p.pct]));
      return {
        ...s,
        pts: s.points.map((p) => `${xAt(dateIdx.get(p.date) || 0).toFixed(1)},${yAt(p.pct).toFixed(1)}`).join(' '),
        values: allDates.map((d) => (valByDate.has(d) ? Number(valByDate.get(d)!.toFixed(2)) : null)),
      };
    });
    const ranked = [...activeSeries].sort((a, b) => (b.latestCum ?? -999) - (a.latestCum ?? -999));
    const maxAbsCum = Math.max(0.5, ...ranked.map((s) => Math.abs(s.latestCum ?? 0)));
    return { allDates, lo, hi, w, h, yZero: yAt(0), yTop: yAt(hi), yBot: yAt(lo), zeroPct, lines, ranked, maxAbsCum };
  }, [activeSeries]);

  const pctLeft = chartModel && hoverIdx !== null ? (hoverIdx / Math.max(1, chartModel.allDates.length - 1)) * 100 : 0;

  return (
    <section className="rwb-mkt-card" data-mkt-slot="dash-scale">
      <div className="rwb-mkt-sec-head">
        <div className="rwb-mkt-head-left">
          {titleSlot ?? <h2>规模风向标</h2>}
          {styleSpread ? (
            <span className={`rwb-mkt-temp-badge tone-${styleSpread.tone}`} data-tooltip={styleSpread.tooltip}>
              {styleSpread.text}
            </span>
          ) : null}
        </div>
        <div className="rwb-mkt-seg" role="group" aria-label="规模风向标周期">
          {([5, 20, 60] as const).map((d) => (
            <button
              key={d}
              type="button"
              className={`rwb-mkt-seg-btn${rangeDays === d ? ' is-active' : ''}`}
              data-mkt-scale-range={d}
              onClick={() => {
                setRangeDays(d);
                clearHoverIdx();
              }}
            >
              {d}日
            </button>
          ))}
        </div>
      </div>
      {chartModel ? (
        <div className="rwb-mkt-scale-layout">
          <div className="rwb-mkt-scale-chart-wrap">
            <div className="rwb-mkt-scale-plot-row">
              <div className="rwb-mkt-scale-yaxis" aria-hidden="true">
                <span>{fmtSignedPct(chartModel.hi, 1)}</span>
                <span className="is-zero" style={{ top: `${chartModel.zeroPct.toFixed(1)}%` }}>0.0%</span>
                <span>{fmtSignedPct(chartModel.lo, 1)}</span>
              </div>
              <div
                className="rwb-mkt-scale-canvas"
                onMouseMove={(ev) => {
                  const rect = ev.currentTarget.getBoundingClientRect();
                  if (!rect.width) return;
                  const rel = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width));
                  scheduleHoverIdx(Math.round(rel * (chartModel.allDates.length - 1)));
                }}
                onMouseLeave={clearHoverIdx}
              >
                <svg className="rwb-mkt-scale-svg" viewBox={`0 0 ${chartModel.w} ${chartModel.h}`} preserveAspectRatio="none" role="img" aria-label="规模风向标多指数累计涨跌幅对比">
                  <line className="rwb-mkt-scale-grid" x1={0} y1={chartModel.yTop.toFixed(1)} x2={chartModel.w} y2={chartModel.yTop.toFixed(1)} vectorEffect="non-scaling-stroke" />
                  <line className="rwb-mkt-scale-zero" x1={0} y1={chartModel.yZero.toFixed(1)} x2={chartModel.w} y2={chartModel.yZero.toFixed(1)} vectorEffect="non-scaling-stroke" />
                  <line className="rwb-mkt-scale-grid" x1={0} y1={chartModel.yBot.toFixed(1)} x2={chartModel.w} y2={chartModel.yBot.toFixed(1)} vectorEffect="non-scaling-stroke" />
                  {chartModel.lines.map((s) => {
                    const cls = focusCode ? (focusCode === s.code ? ' is-focused' : ' is-dimmed') : '';
                    return (
                      <polyline
                        key={s.code}
                        className={`rwb-mkt-scale-line is-slot-${s.slot}${cls}`}
                        points={s.pts}
                        fill="none"
                        vectorEffect="non-scaling-stroke"
                      />
                    );
                  })}
                </svg>
                {hoverIdx !== null ? (
                  <>
                    <div className="rwb-mkt-crosshair" style={{ left: `${pctLeft.toFixed(2)}%` }} />
                    <div
                      className={`rwb-mkt-tooltip${pctLeft > 62 ? ' is-left' : ''}`}
                      style={{ left: `${Math.min(96, Math.max(4, pctLeft)).toFixed(2)}%` }}
                    >
                      <div className="rwb-mkt-tip-date">{chartModel.allDates[hoverIdx]}</div>
                      {chartModel.lines
                        .flatMap((s) => {
                          const v = s.values[hoverIdx];
                          return typeof v === 'number' ? [{ label: String(s.label), slot: Number(s.slot), v }] : [];
                        })
                        .sort((a, b) => b.v - a.v)
                        .map((r) => (
                          <div key={r.label} className="rwb-mkt-tip-row">
                            <span>
                              <i className={`rwb-mkt-scale-dot is-slot-${r.slot}`} />
                              {r.label}
                            </span>
                            <strong className={`tone-${r.v > 0 ? 'up' : r.v < 0 ? 'down' : 'flat'}`}>
                              {`${r.v > 0 ? '+' : ''}${r.v.toFixed(2)}%`}
                            </strong>
                          </div>
                        ))}
                    </div>
                  </>
                ) : null}
              </div>
            </div>
            <div className="rwb-mkt-scale-xaxis">
              <span>{chartModel.allDates[0]?.slice(5) || ''}</span>
              <span>{chartModel.allDates[Math.floor(chartModel.allDates.length / 2)]?.slice(5) || ''}</span>
              <span>{chartModel.allDates[chartModel.allDates.length - 1]?.slice(5) || ''}</span>
            </div>
          </div>
          <div className="rwb-mkt-scale-rank">
            {chartModel.ranked.map((s) => {
              const barW = Math.max(6, Math.round((Math.abs(s.latestCum ?? 0) / chartModel.maxAbsCum) * 100));
              const isFocused = focusCode === s.code;
              return (
                <div key={s.code} className={`rwb-mkt-scale-rank-row${isFocused ? ' is-focused' : ''}`}>
                  <button
                    type="button"
                    className="rwb-mkt-scale-focus-btn"
                    data-mkt-scale-focus={s.code}
                    data-tooltip={`点击高亮/取消聚焦 ${s.label} 走势`}
                    onClick={() => setFocusCode((prev) => (prev === s.code ? '' : s.code))}
                  >
                    <span className="rwb-mkt-scale-rank-lbl">
                      <i className={`rwb-mkt-scale-dot is-slot-${s.slot}`} />
                      {s.label}
                    </span>
                    <span className="rwb-mkt-scale-rank-bar">
                      <i className={`is-slot-${s.slot}`} style={{ width: `${barW}%` }} />
                    </span>
                    <strong className={`tone-${toneOf(s.latestCum)}`}>{fmtSignedPct(s.latestCum)}</strong>
                  </button>
                  <a className="rwb-mkt-mini-jump" href={assetHref(s.code, 'index')} data-tooltip={`进入 ${s.label} 看盘`} aria-label={`进入 ${s.label} 看盘`}>
                    ↗
                  </a>
                </div>
              );
            })}
          </div>
        </div>
      ) : loading ? (
        <HubSkeleton kind="chart" />
      ) : (
        <EmptyAction text="暂无规模指数历史走势" onAction={onRefresh} />
      )}
    </section>
  );
});
