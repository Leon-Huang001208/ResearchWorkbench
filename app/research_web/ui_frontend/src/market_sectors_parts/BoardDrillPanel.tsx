import React from 'react';
import {
  computeSquarifiedTreemap,
  fmtMoney,
  fmtPrice,
  fmtSignedPct,
  heatBucket,
  toneOf,
} from '../market-metrics';
import {
  EmptyAction,
  HubSkeleton,
  MarketHoldingBadge,
  WatchlistStarBtn,
} from '../market_dashboard_parts/MarketPrimitives';
import { VirtualMarketTable } from './VirtualMarketTable';
import type { DrillMemberRow, SortDir, SortableThProps } from './sectorHelpers';

export interface BoardDrillBodyProps {
  selectedBoardId: string;
  drillTitle: string;
  drillView: 'table' | 'heatmap';
  drillSort: { key: string; dir: SortDir };
  drillMembers: DrillMemberRow[];
  drillSiblings: Array<{ symbol: string; name: string }>;
  boardMembersLoading: boolean;
  watchedSet: Set<string> | null | undefined;
  previewSymbol: string;
  SortableThComponent: React.ComponentType<SortableThProps>;
  onDrillSort: (colKey: string) => void;
  onSelectBoard: (boardId: string, boardName: string) => void;
  onToggleWatchlist: (symbol: string, name: string) => void;
  onOpenPreview: (symbol: string, name: string, siblings: Array<{ symbol: string; name: string }>) => void;
}

export function BoardDrillBody({
  selectedBoardId,
  drillTitle,
  drillView,
  drillSort,
  drillMembers,
  drillSiblings,
  boardMembersLoading,
  watchedSet,
  previewSymbol,
  SortableThComponent: SortableTh,
  onDrillSort,
  onSelectBoard,
  onToggleWatchlist,
  onOpenPreview,
}: BoardDrillBodyProps) {
  if (boardMembersLoading) {
    return <HubSkeleton kind="rows" count={5} />;
  }
  if (!drillMembers.length) {
    return <EmptyAction text="暂未获取到该板块成分股" onAction={() => onSelectBoard(selectedBoardId, drillTitle)} />;
  }
  if (drillView === 'heatmap') {
    return (
      <div className="rwb-mkt-treemap" role="region" aria-label="板块成分股热图">
        {computeSquarifiedTreemap(
          drillMembers
            .filter((m) => (m.mv || m.amount || 0) > 0)
            .map((m) => ({ ...m, weight: Math.max(1, m.mv || m.amount || 1) }))
            .slice(0, 60),
          340,
          100,
        ).map((r) => {
          const tone = toneOf(r.changePct);
          const bucket = heatBucket(r.changePct, 8);
          const wp = (r.w / 340) * 100;
          const hp = (r.h / 100) * 100;
          const compact = wp < 8 || hp < 14;
          const tiny = wp < 5 || hp < 9;
          return (
            <button
              key={r.symbol}
              type="button"
              className={`rwb-mkt-tm-tile tone-${tone} is-heat-${bucket}${tiny ? ' is-tiny' : compact ? ' is-compact' : ''}${r.isHolding ? ' is-holding' : r.isWatched ? ' is-watched' : ''}`}
              style={{ left: `${((r.x / 340) * 100).toFixed(3)}%`, top: `${((r.y / 100) * 100).toFixed(3)}%`, width: `${wp.toFixed(3)}%`, height: `${hp.toFixed(3)}%` }}
              data-tooltip={`${r.name} (${r.symbol}) · ${fmtPrice(r.price)} · ${fmtSignedPct(r.changePct)}`}
              onClick={() => onOpenPreview(r.symbol, r.name, drillSiblings)}
            >
              <span className="rwb-mkt-tm-name">{r.name}</span>
              <strong className="rwb-mkt-tm-pct">{fmtSignedPct(r.changePct, 1)}</strong>
            </button>
          );
        })}
      </div>
    );
  }

  return (
    <VirtualMarketTable
      items={drillMembers}
      colCount={7}
      ariaLabel="板块成分股表"
      threshold={60}
      estimatedRowHeight={36}
      viewportHeight={520}
      getKey={(m) => m.symbol}
      thead={
        <tr>
          <th scope="col">标的</th>
          <SortableTh label="现价" colKey="price" sortKey={drillSort.key} sortDir={drillSort.dir} onSort={onDrillSort} />
          <SortableTh label="涨幅" colKey="changePct" sortKey={drillSort.key} sortDir={drillSort.dir} onSort={onDrillSort} />
          <SortableTh label="5分钟" colKey="change5mPct" sortKey={drillSort.key} sortDir={drillSort.dir} onSort={onDrillSort} />
          <SortableTh label="成交额" colKey="amount" sortKey={drillSort.key} sortDir={drillSort.dir} onSort={onDrillSort} />
          <SortableTh label="换手" colKey="turnoverPct" sortKey={drillSort.key} sortDir={drillSort.dir} onSort={onDrillSort} />
          <SortableTh label="总市值" colKey="mv" sortKey={drillSort.key} sortDir={drillSort.dir} onSort={onDrillSort} />
        </tr>
      }
      renderRow={(m) => (
        <tr className={previewSymbol === m.symbol ? 'is-selected' : undefined}>
          <td>
            <span className="rwb-mkt-cell-ops">
              <WatchlistStarBtn symbol={m.symbol} name={m.name} watchedSet={watchedSet} onToggle={onToggleWatchlist} />
              <button type="button" className="rwb-mkt-stock-btn" onClick={() => onOpenPreview(m.symbol, m.name, drillSiblings)}>
                <strong>{m.name}</strong>
                {m.isHolding ? <MarketHoldingBadge /> : null}
                {!m.isHolding && m.isWatched ? <span className="rwb-mkt-watch-tag">自选</span> : null}
                <small>{m.symbol}</small>
              </button>
            </span>
          </td>
          <td className="is-num">{fmtPrice(m.price)}</td>
          <td className={`is-num tone-${toneOf(m.changePct)}`}><strong>{fmtSignedPct(m.changePct)}</strong></td>
          <td className={`is-num tone-${toneOf(m.change5mPct)}`}>{fmtSignedPct(m.change5mPct)}</td>
          <td className="is-num">{fmtMoney(m.amount)}</td>
          <td className="is-num">{m.turnoverPct !== null ? `${m.turnoverPct.toFixed(2)}%` : '—'}</td>
          <td className="is-num">{fmtMoney(m.mv)}</td>
        </tr>
      )}
    />
  );
}
