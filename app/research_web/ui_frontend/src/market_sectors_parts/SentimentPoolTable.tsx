import React from 'react';
import {
  AnyRow,
  cleanSecurityName,
  fmtMoney,
  fmtPrice,
  fmtSignedPct,
  matchSymbolRecord,
  normalizeSymbol,
  toNum,
  toneOf,
} from '../market-metrics';
import { MarketHoldingBadge, WatchlistStarBtn } from '../market_dashboard_parts/MarketPrimitives';
import { VirtualMarketTable } from './VirtualMarketTable';
import type { SentimentPoolId, SortDir, SortableThProps } from './sectorHelpers';

export interface SentimentPoolTableProps {
  activePool: SentimentPoolId;
  rows: AnyRow[];
  siblings: Array<{ symbol: string; name: string }>;
  sortState: { key: string; dir: SortDir };
  holdingsBySymbol?: Record<string, AnyRow> | null;
  watchedSet: Set<string> | null | undefined;
  previewSymbol: string;
  SortableThComponent: React.ComponentType<SortableThProps>;
  onSort: (colKey: string) => void;
  onToggleWatchlist: (symbol: string, name: string) => void;
  onOpenPreview: (symbol: string, name: string, siblings: Array<{ symbol: string; name: string }>) => void;
}

export function SentimentPoolTable({
  activePool,
  rows,
  siblings,
  sortState,
  holdingsBySymbol,
  watchedSet,
  previewSymbol,
  SortableThComponent: SortableTh,
  onSort,
  onToggleWatchlist,
  onOpenPreview,
}: SentimentPoolTableProps) {
  const colCount = activePool === 'limit_up' ? 11 : 9;

  const thead =
    activePool === 'limit_up' ? (
      <tr>
        <th scope="col">标的</th>
        <th scope="col">行业</th>
        <SortableTh label="现价" colKey="price" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="涨幅" colKey="changePct" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="连板" colKey="streak" sortKey={sortState.key} sortDir={sortState.dir} align="left" onSort={onSort} />
        <SortableTh label="首封" colKey="firstSeal" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="炸板" colKey="brokenCount" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="封板资金" colKey="sealFund" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="封单占比" colKey="sealRatioPct" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="成交额" colKey="amount" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="换手" colKey="turnoverPct" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
      </tr>
    ) : activePool === 'broken' ? (
      <tr>
        <th scope="col">标的</th>
        <th scope="col">行业</th>
        <SortableTh label="现价" colKey="price" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="涨幅" colKey="changePct" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="最高涨幅" colKey="highPct" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="炸板" colKey="brokenCount" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="首封" colKey="firstSeal" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="成交额" colKey="amount" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="换手" colKey="turnoverPct" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
      </tr>
    ) : activePool === 'limit_down' ? (
      <tr>
        <th scope="col">标的</th>
        <th scope="col">行业</th>
        <SortableTh label="现价" colKey="price" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="涨幅" colKey="changePct" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="连跌" colKey="streak" sortKey={sortState.key} sortDir={sortState.dir} align="left" onSort={onSort} />
        <SortableTh label="撬板" colKey="openCount" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="封单额" colKey="sealFund" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="成交额" colKey="amount" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="换手" colKey="turnoverPct" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
      </tr>
    ) : activePool === 'prev_limit_up' ? (
      <tr>
        <th scope="col">标的</th>
        <th scope="col">行业</th>
        <SortableTh label="现价" colKey="price" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="今日涨幅" colKey="changePct" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="开盘溢价" colKey="openPct" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="昨连板" colKey="prevStreak" sortKey={sortState.key} sortDir={sortState.dir} align="left" onSort={onSort} />
        <th scope="col">状态</th>
        <SortableTh label="成交额" colKey="amount" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="换手" colKey="turnoverPct" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
      </tr>
    ) : (
      <tr>
        <th scope="col">标的</th>
        <th scope="col">上榜原因</th>
        <SortableTh label="收盘价" colKey="close" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="涨幅" colKey="changePct" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="龙虎净买" colKey="netBuy" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="机构净买" colKey="instNetBuy" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="买入额" colKey="buyAmount" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="卖出额" colKey="sellAmount" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
        <SortableTh label="换手" colKey="turnoverPct" sortKey={sortState.key} sortDir={sortState.dir} onSort={onSort} />
      </tr>
    );

  return (
    <VirtualMarketTable
      items={rows}
      colCount={colCount}
      ariaLabel="情绪复盘明细表"
      thead={thead}
      threshold={60}
      estimatedRowHeight={36}
      viewportHeight={560}
      getKey={(r, idx) => `${activePool}:${String(r.symbol || normalizeSymbol(r) || '')}:${r.reason || idx}`}
      renderRow={(r) => {
        const sym = String(r.symbol || normalizeSymbol(r) || '');
        const name = cleanSecurityName(r.name || sym);
        const isHolding = Boolean(matchSymbolRecord(holdingsBySymbol, sym));
        const stockCell = (
          <td>
            <span className="rwb-mkt-cell-ops">
              <WatchlistStarBtn symbol={sym} name={name} watchedSet={watchedSet} onToggle={onToggleWatchlist} />
              <button
                type="button"
                className="rwb-mkt-stock-btn"
                data-mkt-preview={sym}
                onClick={() => onOpenPreview(sym, name, siblings)}
              >
                <strong>{name}</strong>
                {isHolding ? <MarketHoldingBadge /> : null}
                <small>{sym}</small>
              </button>
            </span>
          </td>
        );

        if (activePool === 'limit_up') {
          return (
            <tr className={previewSymbol === sym ? 'is-selected' : undefined}>
              {stockCell}
              <td><span className="rwb-mkt-ind-badge">{r.industry || '—'}</span></td>
              <td className="is-num">{fmtPrice(r.price)}</td>
              <td className="is-num tone-up">{fmtSignedPct(r.changePct)}</td>
              <td>
                <span className={`rwb-mkt-streak${Number(r.streak) >= 3 ? ' is-hot' : ''}`}>{r.streak}连板</span>
                {r.streakDesc ? <small className="rwb-mkt-streak-sub">{r.streakDesc}</small> : null}
              </td>
              <td className="is-num">{r.firstSeal || '—'}</td>
              <td className="is-num">{r.brokenCount ?? '—'}</td>
              <td className="is-num">{fmtMoney(r.sealFund)}</td>
              <td className="is-num">{r.sealRatioPct !== null && r.sealRatioPct !== undefined ? `${Number(r.sealRatioPct).toFixed(2)}%` : '—'}</td>
              <td className="is-num">{fmtMoney(r.amount)}</td>
              <td className="is-num">{r.turnoverPct !== null && r.turnoverPct !== undefined ? `${Number(r.turnoverPct).toFixed(1)}%` : '—'}</td>
            </tr>
          );
        }

        if (activePool === 'broken') {
          return (
            <tr className={previewSymbol === sym ? 'is-selected' : undefined}>
              {stockCell}
              <td><span className="rwb-mkt-ind-badge">{r.industry || '—'}</span></td>
              <td className="is-num">{fmtPrice(r.price)}</td>
              <td className={`is-num tone-${toneOf(r.changePct)}`}>{fmtSignedPct(r.changePct)}</td>
              <td className="is-num tone-up">{fmtSignedPct(r.highPct)}</td>
              <td className="is-num">{r.brokenCount ?? '—'}</td>
              <td className="is-num">{r.firstSeal || '—'}</td>
              <td className="is-num">{fmtMoney(r.amount)}</td>
              <td className="is-num">{r.turnoverPct !== null && r.turnoverPct !== undefined ? `${Number(r.turnoverPct).toFixed(1)}%` : '—'}</td>
            </tr>
          );
        }

        if (activePool === 'limit_down') {
          return (
            <tr className={previewSymbol === sym ? 'is-selected' : undefined}>
              {stockCell}
              <td><span className="rwb-mkt-ind-badge">{r.industry || '—'}</span></td>
              <td className="is-num">{fmtPrice(r.price)}</td>
              <td className="is-num tone-down">{fmtSignedPct(r.changePct)}</td>
              <td>
                <span className="rwb-mkt-streak tone-down">{r.streak ? `${r.streak}连跌` : '首跌'}</span>
              </td>
              <td className="is-num">{r.openCount ?? '—'}</td>
              <td className="is-num">{fmtMoney(r.sealFund)}</td>
              <td className="is-num">{fmtMoney(r.amount)}</td>
              <td className="is-num">{r.turnoverPct !== null && r.turnoverPct !== undefined ? `${Number(r.turnoverPct).toFixed(1)}%` : '—'}</td>
            </tr>
          );
        }

        if (activePool === 'prev_limit_up') {
          return (
            <tr className={previewSymbol === sym ? 'is-selected' : undefined}>
              {stockCell}
              <td><span className="rwb-mkt-ind-badge">{r.industry || '—'}</span></td>
              <td className="is-num">{fmtPrice(r.price)}</td>
              <td className={`is-num tone-${toneOf(r.changePct)}`}><strong>{fmtSignedPct(r.changePct)}</strong></td>
              <td className={`is-num tone-${toneOf(r.openPct)}`}>{fmtSignedPct(r.openPct)}</td>
              <td><span className="rwb-mkt-ind-badge">{r.prevStreak ? `昨${r.prevStreak}板` : '—'}</span></td>
              <td>
                <span className={`rwb-mkt-promo-tag ${r.isPromoted ? 'tone-up' : 'tone-flat'}`}>
                  {r.isPromoted ? '晋级' : '断板'}
                </span>
              </td>
              <td className="is-num">{fmtMoney(r.amount)}</td>
              <td className="is-num">{r.turnoverPct !== null && r.turnoverPct !== undefined ? `${Number(r.turnoverPct).toFixed(1)}%` : '—'}</td>
            </tr>
          );
        }

        const reasonText = String(r.reason || '—').trim();
        const instSummary = String(r.explain || r.instSummary || '').trim();
        const hasNumericInst = toNum(r.instNetBuy) !== null;
        return (
          <tr className={previewSymbol === sym ? 'is-selected' : undefined}>
            {stockCell}
            <td>
              <span className="rwb-mkt-reason-cell" data-tooltip={reasonText}>
                {reasonText}
              </span>
            </td>
            <td className="is-num">{fmtPrice(r.close ?? r.price)}</td>
            <td className={`is-num tone-${toneOf(r.changePct)}`}>{fmtSignedPct(r.changePct)}</td>
            <td className={`is-num tone-${toneOf(r.netBuy)}`}><strong>{fmtMoney(r.netBuy, { signed: true })}</strong></td>
            <td className={hasNumericInst ? `is-num tone-${toneOf(r.instNetBuy)}` : undefined}>
              {hasNumericInst ? (
                fmtMoney(r.instNetBuy, { signed: true })
              ) : instSummary ? (
                <span className="rwb-mkt-reason-cell" data-tooltip={instSummary}>
                  {instSummary}
                </span>
              ) : (
                '—'
              )}
            </td>
            <td className="is-num">{fmtMoney(r.buyAmount)}</td>
            <td className="is-num">{fmtMoney(r.sellAmount)}</td>
            <td className="is-num">{r.turnoverPct !== null && r.turnoverPct !== undefined ? `${Number(r.turnoverPct).toFixed(1)}%` : '—'}</td>
          </tr>
        );
      }}
    />
  );
}
