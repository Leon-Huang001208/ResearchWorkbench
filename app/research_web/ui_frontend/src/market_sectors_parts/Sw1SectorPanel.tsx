import React, { useMemo } from 'react';
import {
  AnyRow,
  computeSquarifiedTreemap,
  fmtSignedPct,
  heatBucket,
  toNum,
  toneOf,
} from '../market-metrics';
import { HubSkeleton } from '../market_dashboard_parts/MarketPrimitives';
import { sanitizeHref } from '../workspace-utils';
import { VirtualMarketTable } from './VirtualMarketTable';
import {
  SW_PERIOD_LABELS,
  compareNullable,
  matchLogicThemesForSectorSafe,
  type SortDir,
  type SortableThProps,
  type SwMeta,
} from './sectorHelpers';

export interface Sw1SectorPanelProps {
  swMeta: SwMeta;
  swPeriod: 'ret_5d_pct' | 'ret_20d_pct' | 'ret_60d_pct';
  swSort: { key: string; dir: SortDir };
  swIndustriesLoading: boolean;
  loading: boolean;
  logicThemes: AnyRow[];
  cockpitHref: string;
  SortableThComponent: React.ComponentType<SortableThProps>;
  onSort: (colKey: string) => void;
  onRefresh: () => void;
}

export function Sw1SectorPanel({
  swMeta,
  swPeriod,
  swSort,
  swIndustriesLoading,
  loading,
  logicThemes,
  cockpitHref,
  SortableThComponent: SortableTh,
  onSort,
  onRefresh,
}: Sw1SectorPanelProps) {
  const swSortedRows = useMemo(() => {
    const { key, dir } = swSort;
    return [...swMeta.rows].sort((a, b) => compareNullable(toNum(a[key]), toNum(b[key]), dir));
  }, [swMeta.rows, swSort]);

  const swTreemapRects = useMemo(() => {
    if (!swMeta.rows.length) return [];
    const weighted = swMeta.rows.map((r) => ({
      symbol: String(r.symbol || ''),
      name: String(r.name || ''),
      quadrant: String(r.quadrant || ''),
      crowding_score: toNum(r.crowding_score),
      composite_score: toNum(r.composite_score),
      odds_score: toNum(r.odds_score),
      _ret: toNum(r[swPeriod]),
      weight: Math.max(1, Math.abs(toNum(r.composite_score) ?? toNum(r.trend_score) ?? 1) + 2),
    }));
    const vw = 340;
    const vh = 105;
    return computeSquarifiedTreemap(weighted, vw, vh).map((r) => ({
      ...r,
      xp: (r.x / vw) * 100,
      yp: (r.y / vh) * 100,
      wp: (r.w / vw) * 100,
      hp: (r.h / vh) * 100,
    }));
  }, [swMeta.rows, swPeriod]);

  if (!swMeta.rows.length) {
    if (swIndustriesLoading || loading) {
      return <HubSkeleton kind="rows" count={8} />;
    }
    return (
      <div className="rwb-mkt-empty" data-mkt-sw-empty="">
        <span>PIT 行业湖未挂载或暂无申万一级 31 行业数据</span>
        <a className="rwb-mkt-sec-link" href={cockpitHref}>
          前往策略驾驶舱 →
        </a>
        <button type="button" className="rwb-mkt-empty-btn" onClick={onRefresh}>
          重试
        </button>
      </div>
    );
  }

  return (
    <>
      <div className="rwb-mkt-treemap" role="region" aria-label="申万一级 31 行业热力图" data-mkt-sw-treemap="">
        {swTreemapRects.map((r) => {
          const ret = r._ret;
          const tone = toneOf(ret);
          const bucket = heatBucket(ret, swPeriod === 'ret_60d_pct' ? 20 : swPeriod === 'ret_20d_pct' ? 12 : 6);
          const compact = r.wp < 9 || r.hp < 14;
          const tiny = r.wp < 5.5 || r.hp < 9;
          const crowd = toNum(r.crowding_score);
          const comp = toNum(r.composite_score ?? r.odds_score);
          const tipParts = [
            `${r.name} (${r.symbol})`,
            `${SW_PERIOD_LABELS[swPeriod]} ${fmtSignedPct(ret)}`,
            r.quadrant ? `阶段：${r.quadrant}` : '',
            crowd !== null ? `拥挤度 ${crowd.toFixed(1)}` : '',
            comp !== null ? `策略评分 ${comp.toFixed(1)}` : '',
            '点击前往策略驾驶舱',
          ].filter(Boolean);
          return (
            <a
              key={r.symbol || r.name}
              href={cockpitHref}
              className={`rwb-mkt-tm-tile tone-${tone} is-heat-${bucket}${tiny ? ' is-tiny' : compact ? ' is-compact' : ''}`}
              style={{ left: `${r.xp.toFixed(3)}%`, top: `${r.yp.toFixed(3)}%`, width: `${r.wp.toFixed(3)}%`, height: `${r.hp.toFixed(3)}%` }}
              data-tooltip={tipParts.join(' · ')}
            >
              <span className="rwb-mkt-tm-name">{r.name}</span>
              <strong className="rwb-mkt-tm-pct">{fmtSignedPct(ret, 1)}</strong>
              {!compact && r.quadrant ? <span className="rwb-mkt-tm-sub">{r.quadrant}</span> : null}
            </a>
          );
        })}
      </div>

      <VirtualMarketTable
        items={swSortedRows}
        colCount={9}
        ariaLabel="申万一级 31 行业周期与拥挤度表"
        dataAttr={{ 'data-mkt-sw-table': '' }}
        threshold={60}
        estimatedRowHeight={36}
        viewportHeight={560}
        getKey={(r) => String(r.symbol || r.name)}
        thead={
          <tr>
            <th scope="col">申万行业</th>
            <th scope="col">趋势 / 周期阶段</th>
            <SortableTh label="5日" colKey="ret_5d_pct" sortKey={swSort.key} sortDir={swSort.dir} onSort={onSort} />
            <SortableTh label="20日" colKey="ret_20d_pct" sortKey={swSort.key} sortDir={swSort.dir} onSort={onSort} />
            <SortableTh label="60日" colKey="ret_60d_pct" sortKey={swSort.key} sortDir={swSort.dir} onSort={onSort} />
            <SortableTh label="60日回撤" colKey="max_dd_60d_pct" sortKey={swSort.key} sortDir={swSort.dir} onSort={onSort} />
            <SortableTh label="拥挤度" colKey="crowding_score" sortKey={swSort.key} sortDir={swSort.dir} onSort={onSort} />
            <SortableTh label="趋势分" colKey="trend_score" sortKey={swSort.key} sortDir={swSort.dir} onSort={onSort} />
            <SortableTh label="策略评分" colKey="composite_score" sortKey={swSort.key} sortDir={swSort.dir} onSort={onSort} />
          </tr>
        }
        renderRow={(r) => {
          const matchedThemes = matchLogicThemesForSectorSafe(logicThemes, String(r.name || ''));
          const firstTheme = matchedThemes[0] || null;
          const themeHref = firstTheme?.slug
            ? sanitizeHref(`#/frameworks/themes?theme=${encodeURIComponent(String(firstTheme.slug))}`) || '#/frameworks/themes'
            : '#/frameworks/themes';
          const crowd = toNum(r.crowding_score);
          const trend = toNum(r.trend_score);
          const score = toNum(r.composite_score ?? r.odds_score);
          const highCrowd = crowd !== null && crowd >= 80;
          return (
            <tr>
              <td>
                <span className="rwb-mkt-sector-name-cell">
                  <a className="rwb-mkt-board-link" href={cockpitHref} data-tooltip={`前往策略驾驶舱查看 ${r.name} 轮动详情`}>
                    {r.name}
                  </a>
                  {firstTheme ? (
                    <a
                      className="rwb-mkt-theme-tag"
                      href={themeHref}
                      data-mkt-sector-theme-badge=""
                      data-tooltip={`Logic OS 活跃主线：${matchedThemes.map((t) => t.name || t.slug).join('、')}`}
                    >
                      主线
                    </a>
                  ) : null}
                </span>
              </td>
              <td>
                <span className="rwb-mkt-ind-badge">{r.quadrant || '—'}</span>
              </td>
              <td className={`is-num tone-${toneOf(r.ret_5d_pct)}`}>{fmtSignedPct(r.ret_5d_pct)}</td>
              <td className={`is-num tone-${toneOf(r.ret_20d_pct)}`}><strong>{fmtSignedPct(r.ret_20d_pct)}</strong></td>
              <td className={`is-num tone-${toneOf(r.ret_60d_pct)}`}>{fmtSignedPct(r.ret_60d_pct)}</td>
              <td className="is-num tone-down">{fmtSignedPct(r.max_dd_60d_pct)}</td>
              <td className={`is-num${highCrowd ? ' tone-warn' : ''}`}>{crowd !== null ? crowd.toFixed(1) : '—'}</td>
              <td className="is-num">{trend !== null ? trend.toFixed(1) : '—'}</td>
              <td className="is-num"><strong>{score !== null ? score.toFixed(1) : '—'}</strong></td>
            </tr>
          );
        }}
      />
    </>
  );
}
