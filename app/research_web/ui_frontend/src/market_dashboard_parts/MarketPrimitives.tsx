import { useMemo } from 'react';
import {
  AnyRow,
  MARKET_GROUP_META,
  SCOPE_OPTIONS,
  computeMarketBreadth,
  extractCode6,
  fmtMoney,
} from '../market-metrics';

export function HubSkeleton({
  kind = 'rows',
  count = 5,
}: {
  kind?: 'rows' | 'chart' | 'timing' | 'grid9' | 'regions';
  count?: number;
}) {
  if (kind === 'regions') {
    return (
      <section className="rwb-mkt-region-grid rwb-mkt-skel-regions" role="status" aria-label="全球核心指数加载中">
        {MARKET_GROUP_META.map((grp) => (
          <article key={grp.id} className="rwb-mkt-region-card">
            <header className="rwb-mkt-region-head">
              <h2>{grp.label}</h2>
              <span className="rwb-mkt-region-tag">{grp.id}</span>
            </header>
            <div className="rwb-inline-skel-rows rwb-mkt-skel-pad">
              {[0, 1, 2].map((i) => (
                <span key={i} className="rwb-skel-bar" style={{ width: `${92 - i * 8}%`, height: '1.875rem' }} />
              ))}
            </div>
          </article>
        ))}
      </section>
    );
  }
  if (kind === 'timing') {
    return (
      <div className="rwb-mkt-timing-grid" role="status" aria-label="量化择时信号加载中">
        {[0, 1, 2].map((i) => (
          <article key={i} className="rwb-mkt-timing-card">
            <div className="rwb-inline-skel-rows">
              <span className="rwb-skel-bar" style={{ width: '52%', height: '0.875rem' }} />
              <span className="rwb-skel-bar" style={{ width: '100%', height: '0.5rem' }} />
              <span className="rwb-skel-bar" style={{ width: '84%', height: '1.75rem' }} />
            </div>
          </article>
        ))}
      </div>
    );
  }
  if (kind === 'grid9') {
    return (
      <div className="rwb-mkt-skel-grid9" role="status" aria-label="综合排名加载中">
        {Array.from({ length: 9 }, (_, i) => (
          <div key={i} className="rwb-mkt-skel-cell">
            <div className="rwb-inline-skel-rows">
              <span className="rwb-skel-bar" style={{ width: '48%', height: '0.875rem' }} />
              <span className="rwb-skel-bar" style={{ width: '92%', height: '0.75rem' }} />
              <span className="rwb-skel-bar" style={{ width: '84%', height: '0.75rem' }} />
              <span className="rwb-skel-bar" style={{ width: '88%', height: '0.75rem' }} />
            </div>
          </div>
        ))}
      </div>
    );
  }
  if (kind === 'chart') {
    return (
      <div className="rwb-inline-skel-chart" role="status" aria-label="图表数据加载中">
        <span className="rwb-skel-bar" style={{ width: '100%', height: '5.5rem' }} />
      </div>
    );
  }
  const widths = [94, 86, 91, 78, 88, 82, 90, 74];
  return (
    <div className="rwb-inline-skel-rows" role="status" aria-label="数据加载中">
      {Array.from({ length: count }, (_, idx) => (
        <span key={idx} className="rwb-skel-bar" style={{ width: `${widths[idx % widths.length]}%`, height: '1.125rem' }} />
      ))}
    </div>
  );
}

export function EmptyAction({
  text,
  label = '重试',
  onAction,
}: {
  text: string;
  label?: string;
  onAction?: () => void;
}) {
  return (
    <div className="rwb-mkt-empty">
      <span>{text}</span>
      {onAction ? (
        <button type="button" className="rwb-mkt-empty-btn" onClick={onAction}>
          {label}
        </button>
      ) : null}
    </div>
  );
}

export function isWatchedSymbol(symbol: string, watchedSet: Set<string> | null | undefined): boolean {
  if (!(watchedSet instanceof Set) || !symbol) return false;
  const upper = symbol.toUpperCase();
  return watchedSet.has(upper) || watchedSet.has(extractCode6(upper));
}

export function MarketHoldingBadge({ tooltip }: { tooltip?: string }) {
  return (
    <span className="rwb-mkt-holding-tag" data-mkt-holding-badge="" data-tooltip={tooltip || '当前活跃持仓标的'}>
      持仓
    </span>
  );
}

export function WatchlistStarBtn({
  symbol,
  name,
  watchedSet,
  onToggle,
}: {
  symbol: string;
  name: string;
  watchedSet: Set<string> | null | undefined;
  onToggle: (symbol: string, name: string) => void;
}) {
  const watched = isWatchedSymbol(symbol, watchedSet);
  return (
    <button
      type="button"
      className={`rwb-mkt-star-btn${watched ? ' is-watched' : ''}`}
      data-mkt-star={symbol}
      aria-pressed={watched}
      aria-label={watched ? `移出自选 ${name}` : `加入自选 ${name}`}
      data-tooltip={watched ? '已在自选（点击移出）' : '加入自选'}
      onClick={(ev) => {
        ev.preventDefault();
        ev.stopPropagation();
        onToggle(symbol, name);
      }}
    >
      {watched ? '★' : '☆'}
    </button>
  );
}

export function ScopePills({
  activeScope,
  onChange,
  attrName,
}: {
  activeScope: string;
  onChange: (scope: string) => void;
  attrName: 'breadth' | 'ranking';
}) {
  return (
    <div className="rwb-mkt-scope-bar" role="group" aria-label="板块范围筛选">
      {SCOPE_OPTIONS.map((opt) => (
        <button
          key={opt.id}
          type="button"
          className={`rwb-mkt-scope-btn${activeScope === opt.id ? ' is-active' : ''}`}
          {...(attrName === 'breadth' ? { 'data-mkt-breadth-scope': opt.id } : { 'data-mkt-ranking-scope': opt.id })}
          onClick={() => onChange(opt.id)}
        >
          {opt.label}
        </button>
      ))}
    </div>
  );
}

export function CompactPulse({ allQuotes, limitUpRows }: { allQuotes: AnyRow[]; limitUpRows: AnyRow[] }) {
  const b = useMemo(
    () => (allQuotes.length ? computeMarketBreadth(allQuotes, limitUpRows) : null),
    [allQuotes, limitUpRows],
  );
  if (!b || !b.totalValid) return null;
  return (
    <span className="rwb-mkt-pulse-pill">
      <em className="tone-up">{b.up}↑</em>
      <em className="tone-down">{b.down}↓</em>
      <i>·</i>
      <span>{fmtMoney(b.totalAmount)}</span>
    </span>
  );
}
