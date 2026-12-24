import React, { memo, useCallback, useMemo, useState } from 'react';
import { EmptyAction, HoldingBadge, HubSkeleton, WatchlistStarBtn } from './MarketDashboardView';
import {
  AnyRow,
  PERIOD_LABELS,
  beijingTodayYmd,
  cleanSecurityName,
  computeSquarifiedTreemap,
  extractCode6,
  fmtMoney,
  fmtPrice,
  fmtSignedPct,
  heatBucket,
  matchSymbolRecord,
  normalizeSymbol,
  toNum,
  toneOf,
} from './market-metrics';

const LimitUpSentimentCard = memo(function LimitUpSentimentCard({
  limitUpRows,
  limitUpDate,
  holdingsBySymbol,
  watchedSet,
  previewSymbol,
  loading,
  onToggleWatchlist,
  onOpenPreview,
  onRefresh,
}: {
  limitUpRows: AnyRow[];
  limitUpDate: string;
  holdingsBySymbol?: Record<string, AnyRow> | null;
  watchedSet: Set<string> | null | undefined;
  previewSymbol: string;
  loading: boolean;
  onToggleWatchlist: (symbol: string, name: string) => void;
  onOpenPreview: (symbol: string, name: string, siblings: Array<{ symbol: string; name: string }>) => void;
  onRefresh: () => void;
}) {
  const [selectedInd, setSelectedInd] = useState('');
  const [selectedStreak, setSelectedStreak] = useState<number | null>(null);
  const [query, setQuery] = useState('');
  const [nonOneWord, setNonOneWord] = useState(false);
  const [brokenOnly, setBrokenOnly] = useState(false);
  const [excludeSt, setExcludeSt] = useState(false);

  const resetFilters = useCallback(() => {
    setSelectedInd('');
    setSelectedStreak(null);
    setQuery('');
    setNonOneWord(false);
    setBrokenOnly(false);
    setExcludeSt(false);
  }, []);

  const stats = useMemo(() => {
    const maxStreakRow = limitUpRows[0] || null;
    const multiBoardCount = limitUpRows.filter((r) => r.streak >= 2).length;
    const firstBoardCount = Math.max(0, limitUpRows.length - multiBoardCount);
    const brokenEverCount = limitUpRows.filter((r) => r.brokenCount > 0).length;
    const oneWordCount = limitUpRows.filter((r) => r.isOneWord).length;
    const cleanSealPct = limitUpRows.length ? Math.round(((limitUpRows.length - brokenEverCount) / limitUpRows.length) * 100) : null;
    const totalSealFund = limitUpRows.reduce((acc, r) => acc + (r.sealFund || 0), 0);
    const indCounts = new Map<string, number>();
    const streakGroups = new Map<number, AnyRow[]>();
    for (const r of limitUpRows) {
      indCounts.set(r.industry, (indCounts.get(r.industry) || 0) + 1);
      const k = Math.max(1, Number(r.streak) || 1);
      if (!streakGroups.has(k)) streakGroups.set(k, []);
      streakGroups.get(k)!.push(r);
    }
    const topIndChips = [...indCounts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 10);
    const tiers = [...streakGroups.entries()].sort((a, b) => b[0] - a[0]).slice(0, 6);
    return { maxStreakRow, multiBoardCount, firstBoardCount, brokenEverCount, oneWordCount, cleanSealPct, totalSealFund, topIndChips, tiers };
  }, [limitUpRows]);

  const limitFilter = query.trim().toLowerCase();
  const hasLuFilters = Boolean(selectedInd || selectedStreak || limitFilter || nonOneWord || brokenOnly || excludeSt);
  const filteredLimitUps = useMemo(
    () =>
      limitUpRows.filter((r) => {
        if (selectedInd && r.industry !== selectedInd) return false;
        if (selectedStreak && Number(r.streak) !== Number(selectedStreak)) return false;
        if (nonOneWord && r.isOneWord) return false;
        if (brokenOnly && !(r.brokenCount > 0)) return false;
        if (excludeSt && r.isSt) return false;
        if (
          limitFilter &&
          !String(r.name || '').toLowerCase().includes(limitFilter) &&
          !String(r.symbol || '').toLowerCase().includes(limitFilter) &&
          !String(r.industry || '').toLowerCase().includes(limitFilter)
        ) {
          return false;
        }
        return true;
      }),
    [limitUpRows, selectedInd, selectedStreak, nonOneWord, brokenOnly, excludeSt, limitFilter],
  );

  const siblings = useMemo(() => filteredLimitUps.slice(0, 60).map((r) => ({ symbol: r.symbol, name: r.name })), [filteredLimitUps]);

  return (
    <section className="rwb-mkt-card" data-mkt-slot="sec-sentiment">
      <div className="rwb-mkt-sec-head">
        <div className="rwb-mkt-head-left">
          <h2>涨停情绪</h2>
          {stats.cleanSealPct !== null ? (
            <span className={`rwb-mkt-temp-badge tone-${stats.cleanSealPct >= 65 ? 'up' : stats.cleanSealPct < 45 ? 'down' : 'flat'}`}>
              封板率 {stats.cleanSealPct}%
            </span>
          ) : null}
        </div>
        <span className="rwb-mkt-meta">{limitUpDate || beijingTodayYmd()}</span>
      </div>
      <div className="rwb-mkt-kpi-row">
        <div className="rwb-mkt-kpi">
          <span className="rwb-mkt-k">今日涨停</span>
          <strong className="rwb-mkt-v tone-up">
            {limitUpRows.length} 只<small className="rwb-mkt-kpi-sub">首 {stats.firstBoardCount} · 连 {stats.multiBoardCount}</small>
          </strong>
        </div>
        <div className="rwb-mkt-kpi">
          <span className="rwb-mkt-k">最高连板</span>
          <strong className="rwb-mkt-v tone-up">
            {stats.maxStreakRow ? `${stats.maxStreakRow.streak}连板 · ${stats.maxStreakRow.name}` : '—'}
          </strong>
        </div>
        <div className="rwb-mkt-kpi">
          <span className="rwb-mkt-k">封板资金</span>
          <strong className="rwb-mkt-v">
            {fmtMoney(stats.totalSealFund)}
            <small className="rwb-mkt-kpi-sub">一字 {stats.oneWordCount} 只</small>
          </strong>
        </div>
        <div className="rwb-mkt-kpi">
          <span className="rwb-mkt-k">曾炸板</span>
          <strong className="rwb-mkt-v">
            {stats.brokenEverCount} 只<small className="rwb-mkt-kpi-sub">换手 {Math.max(0, limitUpRows.length - stats.oneWordCount)} 只</small>
          </strong>
        </div>
      </div>

      {stats.tiers.length ? (
        <div className="rwb-mkt-ladder" role="group" aria-label="连板梯队金字塔">
          {stats.tiers.map(([streak, rows]) => {
            const isSelected = selectedStreak === streak;
            const label = streak === 1 ? '首板' : `${streak}连板`;
            const names = rows.slice(0, 3).map((r) => r.name).join(' · ');
            const extra = rows.length > 3 ? ' 等' : '';
            const allNames = rows.slice(0, 10).map((r) => r.name).join('、');
            return (
              <button
                key={streak}
                type="button"
                className={`rwb-mkt-ladder-tier${streak >= 3 ? ' is-high' : ''}${isSelected ? ' is-active' : ''}`}
                data-mkt-lu-streak={streak}
                data-tooltip={`${label}（${rows.length}只）：${allNames}`}
                onClick={() => setSelectedStreak((prev) => (prev === streak ? null : streak))}
              >
                <div className="rwb-mkt-ladder-top">
                  <strong>{label}</strong>
                  <span>{rows.length} 只</span>
                </div>
                <div className="rwb-mkt-ladder-names">
                  {names}
                  {extra}
                </div>
              </button>
            );
          })}
        </div>
      ) : null}

      {stats.topIndChips.length ? (
        <>
          <div className="rwb-mkt-lu-filters">
            <div className="rwb-mkt-lu-flags" role="group" aria-label="涨停形态过滤">
              <button type="button" className={`rwb-mkt-flag-btn${nonOneWord ? ' is-active' : ''}`} onClick={() => setNonOneWord((v) => !v)}>
                非一字
              </button>
              <button type="button" className={`rwb-mkt-flag-btn${brokenOnly ? ' is-active' : ''}`} onClick={() => setBrokenOnly((v) => !v)}>
                曾破板
              </button>
              <button type="button" className={`rwb-mkt-flag-btn${excludeSt ? ' is-active' : ''}`} onClick={() => setExcludeSt((v) => !v)}>
                去ST
              </button>
              {hasLuFilters ? (
                <button type="button" className="rwb-mkt-reset-btn" data-mkt-lu-reset="" onClick={resetFilters}>
                  重置
                </button>
              ) : null}
            </div>
            <span className={`rwb-search-box rwb-mkt-search-wrap${query ? ' has-value' : ''}`}>
              <input
                type="search"
                className="rwb-mkt-search"
                data-mkt-lu-query=""
                value={query}
                placeholder="筛代码/名称/行业…"
                aria-label="筛选涨停股"
                onChange={(ev) => setQuery(ev.target.value)}
                onKeyDown={(ev) => {
                  if (ev.key === 'Escape' && query) {
                    ev.preventDefault();
                    setQuery('');
                  }
                }}
              />
            </span>
          </div>
          <div className="rwb-mkt-chips" role="group" aria-label="按涨停行业筛选">
            <button type="button" className={`rwb-mkt-chip${!selectedInd ? ' is-active' : ''}`} onClick={() => setSelectedInd('')}>
              全部 ({limitUpRows.length})
            </button>
            {stats.topIndChips.map(([ind, cnt]) => (
              <button key={ind} type="button" className={`rwb-mkt-chip${selectedInd === ind ? ' is-active' : ''}`} onClick={() => setSelectedInd(ind)}>
                {ind} ({cnt})
              </button>
            ))}
          </div>
        </>
      ) : null}

      {filteredLimitUps.length ? (
        <div className="rwb-mkt-table-wrap" tabIndex={0} role="region" aria-label="涨停连板明细表">
          <table className="rwb-mkt-table">
            <thead>
              <tr>
                <th scope="col">标的</th>
                <th scope="col">行业</th>
                <th scope="col" className="is-num">现价</th>
                <th scope="col" className="is-num">涨幅</th>
                <th scope="col">连板</th>
                <th scope="col" className="is-num">首封</th>
                <th scope="col" className="is-num">炸板</th>
                <th scope="col" className="is-num">封板资金</th>
                <th scope="col" className="is-num">封单占比</th>
                <th scope="col" className="is-num">成交额</th>
                <th scope="col" className="is-num">换手</th>
              </tr>
            </thead>
            <tbody>
              {filteredLimitUps.slice(0, 60).map((r) => {
                const isHolding = Boolean(matchSymbolRecord(holdingsBySymbol, r.symbol));
                return (
                  <tr key={r.symbol} className={previewSymbol === r.symbol ? 'is-selected' : undefined}>
                    <td>
                      <span className="rwb-mkt-cell-ops">
                        <WatchlistStarBtn symbol={r.symbol} name={r.name} watchedSet={watchedSet} onToggle={onToggleWatchlist} />
                        <button type="button" className="rwb-mkt-stock-btn" data-mkt-preview={r.symbol} onClick={() => onOpenPreview(r.symbol, r.name, siblings)}>
                          <strong>{r.name}</strong>
                          {isHolding ? <HoldingBadge /> : null}
                          <small>{r.symbol}</small>
                        </button>
                      </span>
                    </td>
                    <td>
                      <span className="rwb-mkt-ind-badge">{r.industry}</span>
                    </td>
                    <td className="is-num">{fmtPrice(r.price)}</td>
                    <td className="is-num tone-up">{fmtSignedPct(r.changePct)}</td>
                    <td>
                      <span className={`rwb-mkt-streak${r.streak >= 3 ? ' is-hot' : ''}`}>{r.streak}连板</span>
                      {r.streakDesc ? <small className="rwb-mkt-streak-sub">{r.streakDesc}</small> : null}
                    </td>
                    <td className="is-num">{r.firstSeal}</td>
                    <td className="is-num">{r.brokenCount}</td>
                    <td className="is-num">{fmtMoney(r.sealFund)}</td>
                    <td className="is-num">{r.sealRatioPct !== null ? `${Number(r.sealRatioPct).toFixed(2)}%` : '—'}</td>
                    <td className="is-num">{fmtMoney(r.amount)}</td>
                    <td className="is-num">{r.turnoverPct !== null ? `${Number(r.turnoverPct).toFixed(1)}%` : '—'}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : loading ? (
        <HubSkeleton kind="rows" count={6} />
      ) : hasLuFilters ? (
        <div className="rwb-mkt-empty">
          <span>暂无符合条件的涨停股记录</span>
          <button type="button" className="rwb-mkt-empty-btn" data-mkt-lu-reset="" onClick={resetFilters}>
            重置筛选
          </button>
        </div>
      ) : (
        <EmptyAction text="暂无今日涨停股记录" onAction={onRefresh} />
      )}
    </section>
  );
});

const SectorHeatmapCard = memo(function SectorHeatmapCard({
  sectorKind,
  sectorPeriod,
  sectorFlowsByKey,
  industryFlows,
  selectedBoardId,
  selectedBoardName,
  boardMembersById,
  boardMembersLoading,
  allQuotes,
  holdingsBySymbol,
  watchedSet,
  previewSymbol,
  loading,
  onSelectSectorKind,
  onSelectSectorPeriod,
  onSelectBoard,
  onCloseBoard,
  onToggleWatchlist,
  onOpenPreview,
  onRefresh,
}: {
  sectorKind: 'industry' | 'concept';
  sectorPeriod: 'today' | '5d' | '10d';
  sectorFlowsByKey: Record<string, AnyRow[]>;
  industryFlows: AnyRow[];
  selectedBoardId: string;
  selectedBoardName: string;
  boardMembersById: Record<string, AnyRow[]>;
  boardMembersLoading: boolean;
  allQuotes: AnyRow[];
  holdingsBySymbol?: Record<string, AnyRow> | null;
  watchedSet: Set<string> | null | undefined;
  previewSymbol: string;
  loading: boolean;
  onSelectSectorKind: (kind: 'industry' | 'concept') => void;
  onSelectSectorPeriod: (period: 'today' | '5d' | '10d') => void;
  onSelectBoard: (boardId: string, boardName: string) => void;
  onCloseBoard: () => void;
  onToggleWatchlist: (symbol: string, name: string) => void;
  onOpenPreview: (symbol: string, name: string, siblings: Array<{ symbol: string; name: string }>) => void;
  onRefresh: () => void;
}) {
  const [sortMode, setSortMode] = useState<'main_net_desc' | 'main_net_asc' | 'change_desc'>('main_net_desc');
  const [treeSize, setTreeSize] = useState<'flow' | 'equal'>('flow');
  const [drillView, setDrillView] = useState<'table' | 'heatmap'>('table');

  const flowRows = useMemo(() => {
    const key = `${sectorKind}:${sectorPeriod}`;
    if (Array.isArray(sectorFlowsByKey?.[key])) return sectorFlowsByKey[key];
    return sectorKind === 'industry' && sectorPeriod === 'today' ? industryFlows : [];
  }, [sectorKind, sectorPeriod, sectorFlowsByKey, industryFlows]);

  const treemapRects = useMemo(() => {
    const topByFlow = [...flowRows]
      .filter((r) => r?.name)
      .sort((a, b) => Math.abs(toNum(b.main_net) || 0) - Math.abs(toNum(a.main_net) || 0))
      .slice(0, 32);
    if (!topByFlow.length) return [];
    const weighted = topByFlow.map((r) => ({
      name: String(r.name || ''),
      change_pct: r.change_pct,
      main_net: r.main_net,
      boardId: String(r.board_id || r.code || ''),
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
  }, [flowRows, treeSize]);

  const sortedFlows = useMemo(
    () =>
      [...flowRows].sort((a, b) => {
        if (sortMode === 'main_net_asc') return (toNum(a.main_net) ?? Infinity) - (toNum(b.main_net) ?? Infinity);
        if (sortMode === 'change_desc') return (toNum(b.change_pct) ?? -Infinity) - (toNum(a.change_pct) ?? -Infinity);
        return (toNum(b.main_net) ?? -Infinity) - (toNum(a.main_net) ?? -Infinity);
      }),
    [flowRows, sortMode],
  );

  const drillMembers = useMemo(() => {
    if (!selectedBoardId) return [];
    const rawMembers = Array.isArray(boardMembersById?.[selectedBoardId]) ? boardMembersById[selectedBoardId] : [];
    const quoteByCode = new Map<string, AnyRow>();
    for (const q of allQuotes) {
      const c6 = extractCode6(q);
      if (c6) quoteByCode.set(c6, q);
    }
    return rawMembers
      .map((m) => {
        const c6 = extractCode6(m.code || m.symbol || m.asset || '');
        const q = quoteByCode.get(c6) || null;
        const symbol = q ? normalizeSymbol(q) : normalizeSymbol({ code: c6, market: m.market });
        return {
          symbol,
          name: cleanSecurityName(q?.name || m.name || symbol),
          price: toNum(q?.price),
          changePct: toNum(q?.change_pct),
          change5mPct: toNum(q?.change_5m_pct),
          amount: toNum(q?.amount),
          turnoverPct: toNum(q?.turnover_rate_pct),
          mv: toNum(q?.total_market_cap),
        };
      })
      .filter((r) => r.symbol)
      .sort((a, b) => (b.changePct ?? -999) - (a.changePct ?? -999));
  }, [selectedBoardId, boardMembersById, allQuotes]);

  const drillTitle = useMemo(() => {
    if (selectedBoardName) return selectedBoardName;
    const hit = flowRows.find((r) => String(r.board_id || r.code || '') === selectedBoardId);
    return hit?.name || selectedBoardId;
  }, [selectedBoardName, flowRows, selectedBoardId]);

  const drillSiblings = useMemo(() => drillMembers.slice(0, 60).map((m) => ({ symbol: m.symbol, name: m.name })), [drillMembers]);
  const secUpCount = flowRows.filter((r) => (toNum(r.change_pct) ?? 0) > 0).length;
  const secDownCount = flowRows.filter((r) => (toNum(r.change_pct) ?? 0) < 0).length;
  const nextFlowSort = sortMode === 'main_net_desc' ? 'main_net_asc' : 'main_net_desc';
  const flowSortGlyph = sortMode === 'main_net_desc' ? '↓' : sortMode === 'main_net_asc' ? '↑' : '↕';
  const chgSortGlyph = sortMode === 'change_desc' ? '↓' : '↕';

  return (
    <section className="rwb-mkt-card" data-mkt-slot="sec-sectors">
      <div className="rwb-mkt-sec-head">
        <div className="rwb-mkt-head-left">
          <h2>{sectorKind === 'industry' ? '行业' : '概念'}热图与资金</h2>
          {flowRows.length ? (
            <span className="rwb-mkt-meta">
              <em className="tone-up">{secUpCount}↑</em> <em className="tone-down">{secDownCount}↓</em>
            </span>
          ) : null}
        </div>
        <div className="rwb-mkt-controls">
          <div className="rwb-mkt-seg" role="group" aria-label="板块分类">
            <button type="button" className={`rwb-mkt-seg-btn${sectorKind === 'industry' ? ' is-active' : ''}`} onClick={() => onSelectSectorKind('industry')}>
              行业
            </button>
            <button type="button" className={`rwb-mkt-seg-btn${sectorKind === 'concept' ? ' is-active' : ''}`} onClick={() => onSelectSectorKind('concept')}>
              概念
            </button>
          </div>
          <div className="rwb-mkt-seg" role="group" aria-label="资金周期">
            {(['today', '5d', '10d'] as const).map((pid) => (
              <button key={pid} type="button" className={`rwb-mkt-seg-btn${sectorPeriod === pid ? ' is-active' : ''}`} onClick={() => onSelectSectorPeriod(pid)}>
                {PERIOD_LABELS[pid]}
              </button>
            ))}
          </div>
          <div className="rwb-mkt-seg" role="group" aria-label="热图面积">
            <button type="button" className={`rwb-mkt-seg-btn${treeSize === 'flow' ? ' is-active' : ''}`} onClick={() => setTreeSize('flow')}>
              净流面积
            </button>
            <button type="button" className={`rwb-mkt-seg-btn${treeSize === 'equal' ? ' is-active' : ''}`} onClick={() => setTreeSize('equal')}>
              均等
            </button>
          </div>
        </div>
      </div>

      {treemapRects.length ? (
        <div className="rwb-mkt-treemap" role="region" aria-label="板块资金与涨跌幅加权热力图">
          {treemapRects.map((r) => {
            const pct = toNum(r.change_pct);
            const tone = toneOf(pct);
            const bucket = heatBucket(pct, 5);
            const active = Boolean(selectedBoardId && selectedBoardId === r.boardId);
            const compact = r.wp < 9 || r.hp < 14;
            const tiny = r.wp < 5.5 || r.hp < 9;
            return (
              <button
                key={r.boardId || r.name}
                type="button"
                className={`rwb-mkt-tm-tile tone-${tone} is-heat-${bucket}${active ? ' is-selected' : ''}${tiny ? ' is-tiny' : compact ? ' is-compact' : ''}`}
                style={{ left: `${r.xp.toFixed(3)}%`, top: `${r.yp.toFixed(3)}%`, width: `${r.wp.toFixed(3)}%`, height: `${r.hp.toFixed(3)}%` }}
                data-tooltip={`${r.name} · 涨幅 ${fmtSignedPct(pct)} · 主力净流 ${fmtMoney(r.main_net, { signed: true })} · 点击展开成分股`}
                onClick={() => onSelectBoard(r.boardId, r.name)}
              >
                <span className="rwb-mkt-tm-name">{r.name}</span>
                <strong className="rwb-mkt-tm-pct">{fmtSignedPct(pct, 1)}</strong>
                {!compact ? <span className="rwb-mkt-tm-sub">{fmtMoney(r.main_net, { signed: true })}</span> : null}
              </button>
            );
          })}
        </div>
      ) : loading ? (
        <HubSkeleton kind="chart" />
      ) : (
        <EmptyAction text="暂无板块热力数据" onAction={onRefresh} />
      )}

      {selectedBoardId ? (
        <div className="rwb-mkt-drill">
          <div className="rwb-mkt-drill-head">
            <div className="rwb-mkt-head-left">
              <h3>{drillTitle} · 成分股联动</h3>
              <span className="rwb-mkt-meta">
                {boardMembersLoading ? '正在加载成分股…' : `共 ${drillMembers.length} 只`}
              </span>
            </div>
            <div className="rwb-mkt-controls">
              <div className="rwb-mkt-seg" role="group" aria-label="成分股视图">
                <button type="button" className={`rwb-mkt-seg-btn${drillView === 'table' ? ' is-active' : ''}`} onClick={() => setDrillView('table')}>
                  列表
                </button>
                <button type="button" className={`rwb-mkt-seg-btn${drillView === 'heatmap' ? ' is-active' : ''}`} onClick={() => setDrillView('heatmap')}>
                  热图
                </button>
              </div>
              <button type="button" className="rwb-mkt-close-btn" onClick={onCloseBoard} aria-label="关闭成分股联动">
                收起 ×
              </button>
            </div>
          </div>
          {boardMembersLoading ? (
            <HubSkeleton kind="rows" count={5} />
          ) : !drillMembers.length ? (
            <EmptyAction text="暂未获取到该板块成分股" onAction={() => onSelectBoard(selectedBoardId, drillTitle)} />
          ) : drillView === 'heatmap' ? (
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
                    className={`rwb-mkt-tm-tile tone-${tone} is-heat-${bucket}${tiny ? ' is-tiny' : compact ? ' is-compact' : ''}`}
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
          ) : (
            <div className="rwb-mkt-table-wrap" tabIndex={0} role="region" aria-label="板块成分股表">
              <table className="rwb-mkt-table">
                <thead>
                  <tr>
                    <th scope="col">标的</th>
                    <th scope="col" className="is-num">现价</th>
                    <th scope="col" className="is-num">涨幅</th>
                    <th scope="col" className="is-num">5分钟</th>
                    <th scope="col" className="is-num">成交额</th>
                    <th scope="col" className="is-num">换手</th>
                    <th scope="col" className="is-num">总市值</th>
                  </tr>
                </thead>
                <tbody>
                  {drillMembers.slice(0, 60).map((m) => {
                    const isHolding = Boolean(matchSymbolRecord(holdingsBySymbol, m.symbol));
                    return (
                      <tr key={m.symbol} className={previewSymbol === m.symbol ? 'is-selected' : undefined}>
                        <td>
                          <span className="rwb-mkt-cell-ops">
                            <WatchlistStarBtn symbol={m.symbol} name={m.name} watchedSet={watchedSet} onToggle={onToggleWatchlist} />
                            <button type="button" className="rwb-mkt-stock-btn" onClick={() => onOpenPreview(m.symbol, m.name, drillSiblings)}>
                              <strong>{m.name}</strong>
                              {isHolding ? <HoldingBadge /> : null}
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
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      ) : null}

      {sortedFlows.length ? (
        <div className="rwb-mkt-table-wrap" tabIndex={0} role="region" aria-label="板块主力资金流向表">
          <table className="rwb-mkt-table">
            <thead>
              <tr>
                <th scope="col">板块</th>
                <th scope="col" className="is-num">
                  <button
                    type="button"
                    className={`rwb-mkt-th-sort${sortMode === 'change_desc' ? ' is-active' : ''}`}
                    data-tooltip="按涨跌幅排序"
                    onClick={() => setSortMode('change_desc')}
                  >
                    涨幅 <span>{chgSortGlyph}</span>
                  </button>
                </th>
                <th scope="col" className="is-num">
                  <button
                    type="button"
                    className={`rwb-mkt-th-sort${sortMode !== 'change_desc' ? ' is-active' : ''}`}
                    data-tooltip="切换主力净流入/净流出排序"
                    onClick={() => setSortMode(nextFlowSort)}
                  >
                    主力净流 <span>{flowSortGlyph}</span>
                  </button>
                </th>
                <th scope="col" className="is-num">净占比</th>
                <th scope="col" className="is-num">超大单</th>
                <th scope="col" className="is-num">大单</th>
                <th scope="col" className="is-num">中单</th>
                <th scope="col" className="is-num">小单</th>
              </tr>
            </thead>
            <tbody>
              {sortedFlows.slice(0, 40).map((r) => {
                const bid = String(r.board_id || r.code || '');
                return (
                  <tr key={bid || r.name} className={selectedBoardId && selectedBoardId === bid ? 'is-selected' : undefined}>
                    <td>
                      <button type="button" className="rwb-mkt-board-btn" onClick={() => onSelectBoard(bid, r.name)}>
                        {r.name}
                      </button>
                    </td>
                    <td className={`is-num tone-${toneOf(r.change_pct)}`}>{fmtSignedPct(r.change_pct)}</td>
                    <td className={`is-num tone-${toneOf(r.main_net)}`}><strong>{fmtMoney(r.main_net, { signed: true })}</strong></td>
                    <td className={`is-num tone-${toneOf(r.main_ratio_pct)}`}>{fmtSignedPct(r.main_ratio_pct)}</td>
                    <td className={`is-num tone-${toneOf(r.super_net)}`}>{fmtMoney(r.super_net, { signed: true })}</td>
                    <td className={`is-num tone-${toneOf(r.large_net)}`}>{fmtMoney(r.large_net, { signed: true })}</td>
                    <td className={`is-num tone-${toneOf(r.medium_net)}`}>{fmtMoney(r.medium_net, { signed: true })}</td>
                    <td className={`is-num tone-${toneOf(r.small_net)}`}>{fmtMoney(r.small_net, { signed: true })}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      ) : loading ? (
        <HubSkeleton kind="rows" count={8} />
      ) : (
        <EmptyAction text="暂无该分类资金流数据" onAction={onRefresh} />
      )}
    </section>
  );
});

export interface MarketSectorsViewProps {
  limitUpRows: AnyRow[];
  limitUpDate: string;
  sectorKind: 'industry' | 'concept';
  sectorPeriod: 'today' | '5d' | '10d';
  sectorFlowsByKey: Record<string, AnyRow[]>;
  industryFlows: AnyRow[];
  selectedBoardId: string;
  selectedBoardName: string;
  boardMembersById: Record<string, AnyRow[]>;
  boardMembersLoading: boolean;
  allQuotes: AnyRow[];
  holdingsBySymbol?: Record<string, AnyRow> | null;
  watchedSet: Set<string> | null | undefined;
  previewSymbol: string;
  loading: boolean;
  onSelectSectorKind: (kind: 'industry' | 'concept') => void;
  onSelectSectorPeriod: (period: 'today' | '5d' | '10d') => void;
  onSelectBoard: (boardId: string, boardName: string) => void;
  onCloseBoard: () => void;
  onToggleWatchlist: (symbol: string, name: string) => void;
  onOpenPreview: (symbol: string, name: string, siblings: Array<{ symbol: string; name: string }>) => void;
  onRefresh: () => void;
}

export const MarketSectorsView = memo(function MarketSectorsView(props: MarketSectorsViewProps) {
  return (
    <>
      <LimitUpSentimentCard
        limitUpRows={props.limitUpRows}
        limitUpDate={props.limitUpDate}
        holdingsBySymbol={props.holdingsBySymbol}
        watchedSet={props.watchedSet}
        previewSymbol={props.previewSymbol}
        loading={props.loading}
        onToggleWatchlist={props.onToggleWatchlist}
        onOpenPreview={props.onOpenPreview}
        onRefresh={props.onRefresh}
      />
      <SectorHeatmapCard
        sectorKind={props.sectorKind}
        sectorPeriod={props.sectorPeriod}
        sectorFlowsByKey={props.sectorFlowsByKey}
        industryFlows={props.industryFlows}
        selectedBoardId={props.selectedBoardId}
        selectedBoardName={props.selectedBoardName}
        boardMembersById={props.boardMembersById}
        boardMembersLoading={props.boardMembersLoading}
        allQuotes={props.allQuotes}
        holdingsBySymbol={props.holdingsBySymbol}
        watchedSet={props.watchedSet}
        previewSymbol={props.previewSymbol}
        loading={props.loading}
        onSelectSectorKind={props.onSelectSectorKind}
        onSelectSectorPeriod={props.onSelectSectorPeriod}
        onSelectBoard={props.onSelectBoard}
        onCloseBoard={props.onCloseBoard}
        onToggleWatchlist={props.onToggleWatchlist}
        onOpenPreview={props.onOpenPreview}
        onRefresh={props.onRefresh}
      />
    </>
  );
});
