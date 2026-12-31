import { useMemo } from 'react';
import {
  AnyRow,
  computeSquarifiedTreemap,
  fmtMoney,
  fmtSignedPct,
  heatBucket,
  toNum,
  toneOf,
} from '../market-metrics';
import { EmptyAction, HubSkeleton } from '../market_dashboard_parts/MarketPrimitives';
import type { EnrichedFlowRow } from './sectorHelpers';

export interface SectorTreemapProps {
  enrichedFlows: EnrichedFlowRow[];
  treeSize: 'flow' | 'equal';
  selectedBoardId: string;
  loading: boolean;
  onSelectBoard: (boardId: string, boardName: string) => void;
  onRefresh: () => void;
}

export function SectorTreemap({
  enrichedFlows,
  treeSize,
  selectedBoardId,
  loading,
  onSelectBoard,
  onRefresh,
}: SectorTreemapProps) {
  const treemapRects = useMemo(() => {
    const topByFlow = [...enrichedFlows]
      .filter((r) => r._name)
      .sort((a, b) => Math.abs(toNum(b.main_net) || 0) - Math.abs(toNum(a.main_net) || 0))
      .slice(0, 32);
    if (!topByFlow.length) return [];
    const weighted = topByFlow.map((r) => ({
      name: r._name,
      change_pct: r.change_pct,
      main_net: r.main_net,
      boardId: r._bid,
      luCount: r._luCount,
      leader: r._leader,
      themes: r._themes,
      weight: treeSize === 'equal' ? 1 : Math.max(1e6, Math.abs(toNum(r.main_net) || 0)),
    }));
    const vw = 340;
    const vh = 100;
    return computeSquarifiedTreemap(weighted, vw, vh).map((r) => ({
      ...r,
      xp: (r.x / vw) * 100,
      yp: (r.y / vh) * 100,
      wp: (r.w / vw) * 100,
      hp: (r.h / vh) * 100,
    }));
  }, [enrichedFlows, treeSize]);

  if (!treemapRects.length) {
    return loading ? <HubSkeleton kind="chart" /> : <EmptyAction text="暂无板块热力数据" onAction={onRefresh} />;
  }

  return (
    <div className="rwb-mkt-treemap" role="region" aria-label="板块资金与涨跌幅加权热力图">
      {treemapRects.map((r) => {
        const pct = toNum(r.change_pct);
        const tone = toneOf(pct);
        const bucket = heatBucket(pct, 5);
        const active = Boolean(selectedBoardId && selectedBoardId === r.boardId);
        const compact = r.wp < 9 || r.hp < 14;
        const tiny = r.wp < 5.5 || r.hp < 9;
        const tipParts = [
          r.name,
          `涨幅 ${fmtSignedPct(pct)}`,
          `主力净流 ${fmtMoney(r.main_net, { signed: true })}`,
          r.luCount > 0 ? `涨停 ${r.luCount} 只` : '',
          r.leader ? `领涨龙头 ${r.leader.name}(${r.leader.streak}板)` : '',
          r.themes?.length ? `主线：${r.themes.map((t: AnyRow) => t.name || t.slug).slice(0, 2).join('、')}` : '',
          '点击展开成分股',
        ].filter(Boolean);
        return (
          <button
            key={r.boardId || r.name}
            type="button"
            className={`rwb-mkt-tm-tile tone-${tone} is-heat-${bucket}${active ? ' is-selected' : ''}${tiny ? ' is-tiny' : compact ? ' is-compact' : ''}`}
            style={{ left: `${r.xp.toFixed(3)}%`, top: `${r.yp.toFixed(3)}%`, width: `${r.wp.toFixed(3)}%`, height: `${r.hp.toFixed(3)}%` }}
            data-tooltip={tipParts.join(' · ')}
            onClick={() => onSelectBoard(r.boardId, r.name)}
          >
            <span className="rwb-mkt-tm-name">{r.name}</span>
            <strong className="rwb-mkt-tm-pct">{fmtSignedPct(pct, 1)}</strong>
            {!compact ? (
              <span className="rwb-mkt-tm-sub">
                {r.luCount > 0 ? `${r.luCount}涨停 · ` : ''}
                {fmtMoney(r.main_net, { signed: true })}
              </span>
            ) : null}
          </button>
        );
      })}
    </div>
  );
}
