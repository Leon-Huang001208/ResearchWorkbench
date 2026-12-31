import { memo, useMemo, useState } from 'react';
import { VirtualList } from '../components/VirtualList';
import { AnyRow, fmtMoney, fmtSignedPct, toNum, toneOf } from '../market-metrics';
import { EmptyAction, HubSkeleton } from './MarketPrimitives';

export const SectorFlowsCard = memo(function SectorFlowsCard({
  industryFlows,
  flowsTradeDate,
  flowsPreviousSession,
  flowsFallbackPeriod,
  loading,
  onRefresh,
}: {
  industryFlows: AnyRow[];
  flowsTradeDate?: string;
  flowsPreviousSession?: boolean;
  flowsFallbackPeriod?: string;
  loading: boolean;
  onRefresh: () => void;
}) {
  const [flowDir, setFlowDir] = useState<'in' | 'out'>('in');
  const topSectors = useMemo(
    () =>
      [...industryFlows]
        .filter((r) => toNum(r.main_net) !== null)
        .sort((a, b) =>
          flowDir === 'out'
            ? (toNum(a.main_net) ?? Infinity) - (toNum(b.main_net) ?? Infinity)
            : (toNum(b.main_net) ?? -Infinity) - (toNum(a.main_net) ?? -Infinity),
        )
        .slice(0, 8),
    [industryFlows, flowDir],
  );
  const maxFlow = Math.max(1, ...topSectors.map((r) => Math.abs(toNum(r.main_net) || 0)));

  return (
    <section className="rwb-mkt-card" data-mkt-slot="dash-flows">
      <div className="rwb-mkt-sec-head">
        <div className="rwb-mkt-head-left">
          <h2>主力资金 Top 8</h2>
          {flowsPreviousSession ? (
            <span
              className="rwb-mkt-meta"
              data-tooltip={
                flowsFallbackPeriod === '5d'
                  ? 'A 股尚未开盘且无前日缓存，暂以近 5 日主力资金作为参考'
                  : `未开盘，当前显示前一交易日${flowsTradeDate ? ` ${flowsTradeDate}` : ''}行业资金流向`
              }
            >
              {flowsFallbackPeriod === '5d'
                ? '盘前 · 5日'
                : flowsTradeDate
                  ? `${flowsTradeDate.slice(5)} 收盘`
                  : '前一交易日'}
            </span>
          ) : null}
          <div className="rwb-mkt-seg" role="group" aria-label="主力资金方向">
            <button
              type="button"
              className={`rwb-mkt-seg-btn${flowDir === 'in' ? ' is-active' : ''}`}
              data-mkt-flow-dir="in"
              onClick={() => setFlowDir('in')}
            >
              净流入
            </button>
            <button
              type="button"
              className={`rwb-mkt-seg-btn${flowDir === 'out' ? ' is-active' : ''}`}
              data-mkt-flow-dir="out"
              onClick={() => setFlowDir('out')}
            >
              净流出
            </button>
          </div>
        </div>
        <a className="rwb-mkt-sec-link" href="#/market?view=sectors">板块 →</a>
      </div>
      {topSectors.length ? (
        <VirtualList
          items={topSectors}
          className="rwb-mkt-flow-list"
          estimatedItemHeight={34}
          viewportHeight={360}
          threshold={24}
          getKey={(r, idx) => String(r.board_id || r.name || idx)}
          renderItem={(r, idx) => {
            const net = toNum(r.main_net) || 0;
            const pctW = Math.max(8, Math.round((Math.abs(net) / maxFlow) * 100));
            const tone = toneOf(net);
            const boardHref = r.board_id
              ? `#/market?view=sectors&board_id=${encodeURIComponent(r.board_id)}`
              : '#/market?view=sectors';
            return (
              <a className="rwb-mkt-flow-row" href={boardHref}>
                <span className={`rwb-mkt-flow-idx${idx < 3 ? ' is-top' : ''}`}>{idx + 1}</span>
                <span className="rwb-mkt-flow-name" data-tooltip={r.name}>{r.name}</span>
                <span className={`rwb-mkt-flow-chg tone-${toneOf(r.change_pct)}`}>{fmtSignedPct(r.change_pct)}</span>
                <span className="rwb-mkt-flow-track">
                  <i className={`is-${tone}`} style={{ width: `${pctW}%` }} />
                </span>
                <strong className={`rwb-mkt-flow-val tone-${tone}`}>{fmtMoney(net, { signed: true })}</strong>
              </a>
            );
          }}
        />
      ) : loading ? (
        <div className="rwb-mkt-flow-list">
          <HubSkeleton kind="rows" count={8} />
        </div>
      ) : (
        <div className="rwb-mkt-flow-list">
          <EmptyAction text="暂无行业资金流向" onAction={onRefresh} />
        </div>
      )}
    </section>
  );
});
