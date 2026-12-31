import { memo, useMemo } from 'react';
import {
  AnyRow,
  MARKET_GROUP_META,
  cleanSecurityName,
  fmtPrice,
  fmtSignedNum,
  fmtSignedPct,
  indexTargetHref,
  toNum,
  toneOf,
} from '../market-metrics';
import { EmptyAction, HubSkeleton } from './MarketPrimitives';

function IndexSparklineSvg({
  bars,
  prevClose,
  tone,
  compact = false,
}: {
  bars?: AnyRow[];
  prevClose?: number | null;
  tone: 'up' | 'down' | 'flat';
  compact?: boolean;
}) {
  const valid = useMemo(
    () =>
      (Array.isArray(bars) ? bars : [])
        .map((b) => ({
          date: String(b?.date || b?.time || '').slice(0, 10),
          close: toNum(b?.close ?? b?.price),
        }))
        .filter((b): b is { date: string; close: number } => b.close !== null)
        .slice(-45),
    [bars],
  );
  if (valid.length < 2) {
    return <div className={`rwb-mkt-spark-empty${compact ? ' is-compact' : ''}`}>—</div>;
  }
  const vals = valid.map((b) => b.close);
  const lo = Math.min(...vals);
  const hi = Math.max(...vals);
  const span = Math.max(hi - lo, hi * 0.004 || 1);
  const w = compact ? 160 : 220;
  const h = compact ? 34 : 58;
  const padX = compact ? 2 : 4;
  const padTop = compact ? 4 : 6;
  const padBot = compact ? 4 : 14;
  const plotH = h - padTop - padBot;
  const xAt = (i: number) => padX + (i / (valid.length - 1)) * (w - padX * 2);
  const yAt = (v: number) => padTop + (1 - (v - lo) / span) * plotH;
  const pts = valid.map((b, i) => `${xAt(i).toFixed(1)},${yAt(b.close).toFixed(1)}`).join(' ');
  const area = `${padX},${(padTop + plotH).toFixed(1)} ${pts} ${(w - padX).toFixed(1)},${(padTop + plotH).toFixed(1)}`;
  const refVal = toNum(prevClose);
  const showRef = refVal !== null && refVal >= lo && refVal <= hi;
  if (compact) {
    return (
      <svg className={`rwb-mkt-spark is-compact tone-${tone}`} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img" aria-label="近期指数走势">
        {showRef ? <line className="rwb-mkt-spark-ref" x1={padX} y1={yAt(refVal!).toFixed(1)} x2={w - padX} y2={yAt(refVal!).toFixed(1)} vectorEffect="non-scaling-stroke" /> : null}
        <polygon className="rwb-mkt-spark-area" points={area} />
        <polyline className="rwb-mkt-spark-line" points={pts} fill="none" vectorEffect="non-scaling-stroke" />
      </svg>
    );
  }
  const startLbl = valid[0].date ? valid[0].date.slice(5) : '';
  const endLbl = valid[valid.length - 1]?.date ? valid[valid.length - 1].date.slice(5) : '';
  return (
    <svg className={`rwb-mkt-spark tone-${tone}`} viewBox={`0 0 ${w} ${h}`} role="img" aria-label="近期指数走势">
      {showRef ? <line className="rwb-mkt-spark-ref" x1={padX} y1={yAt(refVal!).toFixed(1)} x2={w - padX} y2={yAt(refVal!).toFixed(1)} vectorEffect="non-scaling-stroke" /> : null}
      <polygon className="rwb-mkt-spark-area" points={area} />
      <polyline className="rwb-mkt-spark-line" points={pts} fill="none" />
      <text className="rwb-mkt-spark-lbl" x={padX} y={h - 2}>{startLbl}</text>
      <text className="rwb-mkt-spark-lbl" x={w - padX} y={h - 2} textAnchor="end">{endLbl}</text>
    </svg>
  );
}

const TOP_REGION_INDEX_EXCLUDE = new Set(['CSI300', '000300.SH', 'HXC', 'HSCCI']);
const TOP_REGION_INDEX_ORDER: Record<string, string[]> = {
  CN: ['SSE', '000001.SH', 'CHINEXT', '399006.SZ', 'STAR_ALL', '000680.SH'],
  HK: ['HSI', 'HSCEI', 'HSTECH'],
  US: ['SP500', 'NASDAQ', 'DJI'],
};

export const GlobalIndicesSection = memo(function GlobalIndicesSection({
  globalIndices,
  loading,
  onRefresh,
}: {
  globalIndices: AnyRow[];
  loading: boolean;
  onRefresh: () => void;
}) {
  const groups = useMemo(
    () =>
      MARKET_GROUP_META.map((grp) => {
        const order = TOP_REGION_INDEX_ORDER[grp.id] || [];
        const marketItems = globalIndices.filter((item) => String(item?.market || '').toUpperCase() === grp.id);
        const filtered = marketItems.filter((item) => {
          const id = String(item?.index_id || '').trim().toUpperCase();
          const code = String(item?.code || '').trim().toUpperCase();
          return !TOP_REGION_INDEX_EXCLUDE.has(id) && !TOP_REGION_INDEX_EXCLUDE.has(code);
        });
        const chosen = (filtered.length ? filtered : marketItems)
          .slice()
          .sort((a, b) => {
            const rank = (row: AnyRow) => {
              const id = String(row?.index_id || '').trim().toUpperCase();
              const code = String(row?.code || '').trim().toUpperCase();
              const idx = order.findIndex((k) => k === id || k === code);
              return idx >= 0 ? idx : 99;
            };
            return rank(a) - rank(b);
          })
          .slice(0, 3);
        return { ...grp, items: chosen };
      }).filter((g) => g.items.length > 0),
    [globalIndices],
  );

  if (!groups.length) {
    if (loading) return <HubSkeleton kind="regions" />;
    return (
      <section className="rwb-mkt-card">
        <div className="rwb-mkt-sec-head">
          <h2>全球核心指数</h2>
          <span className="rwb-mkt-meta">A 股 · 港股 · 美股</span>
        </div>
        <EmptyAction text="暂无全球指数快照" onAction={onRefresh} />
      </section>
    );
  }

  return (
    <section className="rwb-mkt-region-grid" aria-label="全球核心指数">
      {groups.map((grp) => (
        <article key={grp.id} className="rwb-mkt-region-card">
          <header className="rwb-mkt-region-head">
            <h2>{grp.label}</h2>
            <span className="rwb-mkt-region-tag">{grp.id}</span>
          </header>
          <div className="rwb-mkt-idx-rows">
            {grp.items.map((item) => {
              const tone = toneOf(item.change_pct);
              const fullName = cleanSecurityName(item.name || item.index_id || '');
              const code = String(item.code || item.index_id || '');
              const displayName =
                String(item.index_id || '').toUpperCase() === 'HXC' || fullName === '纳斯达克中国金龙指数'
                  ? '中国金龙指数'
                  : fullName;
              return (
                <a
                  key={code || fullName}
                  className="rwb-mkt-idx-row"
                  href={indexTargetHref(item)}
                  data-tooltip={`点击进入 ${fullName} F5 看盘`}
                >
                  <div className="rwb-mkt-idx-id">
                    <strong className="rwb-mkt-idx-name" data-tooltip={fullName}>{displayName}</strong>
                    <span className="rwb-mkt-idx-code">{code}</span>
                  </div>
                  <div className="rwb-mkt-idx-spark-slot">
                    <IndexSparklineSvg bars={item.daily_bars} prevClose={item.previous_close} tone={tone} compact />
                  </div>
                  <div className="rwb-mkt-idx-quote">
                    <span className={`rwb-mkt-idx-px tone-${tone}`}>{fmtPrice(item.price)}</span>
                    <span className="rwb-mkt-idx-delta-row">
                      <span className={`rwb-mkt-idx-chg tone-${tone}`}>{fmtSignedNum(item.change)}</span>
                      <span className={`rwb-mkt-idx-pill tone-${tone}`}>{fmtSignedPct(item.change_pct)}</span>
                    </span>
                  </div>
                </a>
              );
            })}
          </div>
        </article>
      ))}
    </section>
  );
});
