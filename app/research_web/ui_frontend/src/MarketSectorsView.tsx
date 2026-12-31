import { memo, useCallback, useEffect, useMemo, useState } from 'react';
import { EmptyAction, HoldingBadge, HubSkeleton } from './MarketDashboardView';
import { ShellIcon } from './icons';
import * as marketHandoffs from './market-handoffs';
import {
  AnyRow,
  PERIOD_LABELS,
  beijingTodayYmd,
  cleanSecurityName,
  fmtMoney,
  fmtSignedPct,
  normalizeSymbol,
  toNum,
  toneOf,
} from './market-metrics';
import { BoardDrillBody } from './market_sectors_parts/BoardDrillPanel';
import { SectorTreemap } from './market_sectors_parts/SectorTreemap';
import { SentimentPoolTable } from './market_sectors_parts/SentimentPoolTable';
import { Sw1SectorPanel } from './market_sectors_parts/Sw1SectorPanel';
import { VirtualMarketTable } from './market_sectors_parts/VirtualMarketTable';
import {
  EMPTY_POOL_MESSAGE,
  SW_PERIOD_LABELS,
  buildBoardLogicIntakePayload,
  buildBoardPromptSafe,
  buildDrillMembers,
  buildEnrichedFlows,
  buildSwMeta,
  compareNullable,
  computeLadderTiers,
  computeSentimentSummarySafe,
  computeTopIndustryChips,
  filterAndSortSentimentRows,
  matchLogicThemesForSectorSafe,
  type LimitUpSentimentCardProps,
  type MarketSectorsViewProps,
  type SectorClassKind,
  type SectorHeatmapCardProps,
  type SentimentPoolId,
  type SortDir,
  type SortableThProps,
} from './market_sectors_parts/sectorHelpers';
import { sanitizeHref } from './workspace-utils';

export type { MarketSectorsViewProps };

const POOL_TABS: ReadonlyArray<{ id: SentimentPoolId; label: string }> = [
  { id: 'limit_up', label: '涨停池' },
  { id: 'broken', label: '炸板池' },
  { id: 'limit_down', label: '跌停池' },
  { id: 'prev_limit_up', label: '昨日涨停' },
  { id: 'billboard', label: '当日龙虎榜' },
];

/** Right-aligned numeric sortable TH places sort arrow on the LEFT per UI_STANDARDS.md. */
export function SortableTh({
  label,
  colKey,
  sortKey,
  sortDir,
  align = 'right',
  tooltip,
  onSort,
}: SortableThProps) {
  const isActive = sortKey === colKey;
  const iconName = isActive ? (sortDir === 'asc' ? 'chevronUp' : 'chevronDown') : 'chevronsUpDown';
  const isNum = align === 'right';
  return (
    <th
      scope="col"
      className={isNum ? 'is-num' : undefined}
      aria-sort={isActive ? (sortDir === 'asc' ? 'ascending' : 'descending') : 'none'}
    >
      <button
        type="button"
        className={`rwb-mkt-th-sort${isNum ? ' is-num-sort' : ''}${isActive ? ' is-active' : ''}`}
        data-mkt-sort-col={colKey}
        data-tooltip={tooltip || `按${label}排序`}
        onClick={() => onSort(colKey)}
      >
        {isNum ? (
          <>
            <ShellIcon name={iconName} className="rwb-mkt-sort-icon" />
            <span>{label}</span>
          </>
        ) : (
          <>
            <span>{label}</span>
            <ShellIcon name={iconName} className="rwb-mkt-sort-icon" />
          </>
        )}
      </button>
    </th>
  );
}

const LimitUpSentimentCard = memo(function LimitUpSentimentCard({
  limitUpRows,
  brokenLimitRows = [],
  limitDownRows = [],
  prevLimitUpRows = [],
  dailyBillboardRows = [],
  limitUpDate,
  sentimentDate,
  holdingsBySymbol,
  watchedSet,
  previewSymbol,
  loading,
  sentimentLoading = false,
  onToggleWatchlist,
  onOpenPreview,
  onRefresh,
}: LimitUpSentimentCardProps) {
  const [activePool, setActivePool] = useState<SentimentPoolId>('limit_up');
  const [selectedInd, setSelectedInd] = useState('');
  const [selectedStreak, setSelectedStreak] = useState<number | null>(null);
  const [query, setQuery] = useState('');
  const [nonOneWord, setNonOneWord] = useState(false);
  const [brokenOnly, setBrokenOnly] = useState(false);
  const [excludeSt, setExcludeSt] = useState(false);
  const [focusOnly, setFocusOnly] = useState(false);
  const [sortState, setSortState] = useState<{ key: string; dir: SortDir }>({ key: 'streak', dir: 'desc' });

  const handlePoolSwitch = useCallback((pool: SentimentPoolId) => {
    setActivePool(pool);
    setSelectedInd('');
    setSelectedStreak(null);
    const defaultSort: Record<SentimentPoolId, string> = {
      limit_up: 'streak',
      broken: 'amount',
      limit_down: 'streak',
      prev_limit_up: 'changePct',
      billboard: 'netBuy',
    };
    setSortState({ key: defaultSort[pool], dir: 'desc' });
  }, []);

  const handleSort = useCallback((colKey: string) => {
    setSortState((prev) =>
      prev.key === colKey ? { key: colKey, dir: prev.dir === 'desc' ? 'asc' : 'desc' } : { key: colKey, dir: 'desc' },
    );
  }, []);

  const resetFilters = useCallback(() => {
    setSelectedInd('');
    setSelectedStreak(null);
    setQuery('');
    setNonOneWord(false);
    setBrokenOnly(false);
    setExcludeSt(false);
    setFocusOnly(false);
  }, []);

  const summary = useMemo(
    () => computeSentimentSummarySafe(limitUpRows, brokenLimitRows, limitDownRows, prevLimitUpRows),
    [limitUpRows, brokenLimitRows, limitDownRows, prevLimitUpRows],
  );
  const ladderTiers = useMemo(() => computeLadderTiers(limitUpRows), [limitUpRows]);

  const activePoolRawRows = useMemo(() => {
    if (activePool === 'broken') return brokenLimitRows;
    if (activePool === 'limit_down') return limitDownRows;
    if (activePool === 'prev_limit_up') return prevLimitUpRows;
    if (activePool === 'billboard') return dailyBillboardRows;
    return limitUpRows;
  }, [activePool, limitUpRows, brokenLimitRows, limitDownRows, prevLimitUpRows, dailyBillboardRows]);

  const topIndChips = useMemo(
    () => computeTopIndustryChips(activePool, activePoolRawRows),
    [activePool, activePoolRawRows],
  );

  const poolCounts: Record<SentimentPoolId, number> = {
    limit_up: limitUpRows.length,
    broken: brokenLimitRows.length,
    limit_down: limitDownRows.length,
    prev_limit_up: prevLimitUpRows.length,
    billboard: dailyBillboardRows.length,
  };

  const qLower = query.trim().toLowerCase();
  const hasFilters = Boolean(
    selectedInd ||
      (activePool === 'limit_up' && (selectedStreak || nonOneWord || brokenOnly)) ||
      qLower ||
      excludeSt ||
      focusOnly,
  );

  const filteredRows = useMemo(
    () =>
      filterAndSortSentimentRows({
        rows: activePoolRawRows,
        activePool,
        selectedInd,
        selectedStreak,
        nonOneWord,
        brokenOnly,
        excludeSt,
        focusOnly,
        holdingsBySymbol,
        watchedSet,
        qLower,
        sortState,
      }),
    [
      activePoolRawRows,
      activePool,
      selectedInd,
      selectedStreak,
      nonOneWord,
      brokenOnly,
      excludeSt,
      focusOnly,
      holdingsBySymbol,
      watchedSet,
      qLower,
      sortState,
    ],
  );

  const siblings = useMemo(
    () =>
      filteredRows.slice(0, 60).map((r) => ({
        symbol: String(r.symbol || normalizeSymbol(r) || ''),
        name: cleanSecurityName(r.name || r.symbol || ''),
      })),
    [filteredRows],
  );

  const displayDate = sentimentDate || limitUpDate || beijingTodayYmd();
  const isBusy = loading || sentimentLoading;
  const hasPromotionData = summary.promotionRates.some((p) => p.prevTotal > 0);
  void HoldingBadge;

  return (
    <section className="rwb-mkt-card" data-mkt-slot="sec-sentiment">
      <div className="rwb-mkt-sec-head">
        <div className="rwb-mkt-head-left">
          <h2>短线情绪复盘</h2>
          {summary.trueSealRatePct !== null ? (
            <span
              className={`rwb-mkt-temp-badge tone-${summary.trueSealRatePct >= 70 ? 'up' : summary.trueSealRatePct < 50 ? 'down' : 'flat'}`}
              data-tooltip={
                summary.trueSealRateExact
                  ? `真封板率 = 涨停 ${summary.limitUpCount} / (涨停 ${summary.limitUpCount} + 炸板 ${summary.brokenCount})`
                  : '当前暂未获取到炸板池，按涨停池内未破板比例估算'
              }
            >
              {summary.trueSealRateExact ? '真封板率' : '封板率'} {summary.trueSealRatePct}%
            </span>
          ) : null}
        </div>
        <span className="rwb-mkt-meta">{displayDate}</span>
      </div>

      <div className="rwb-mkt-kpi-row is-sentiment-5" data-mkt-sentiment-kpis="">
        <div className="rwb-mkt-kpi">
          <span className="rwb-mkt-k">涨停 / 跌停</span>
          <strong className="rwb-mkt-v">
            <em className="tone-up">{summary.limitUpCount}</em>
            <span className="rwb-mkt-kpi-slash">/</span>
            <em className="tone-down">{summary.limitDownCount}</em>
          </strong>
          <small className="rwb-mkt-kpi-sub">
            首 {summary.firstBoardCount} · 连 {summary.multiBoardCount}
          </small>
        </div>

        <div className="rwb-mkt-kpi">
          <span className="rwb-mkt-k">真封板率</span>
          <strong
            className={`rwb-mkt-v tone-${
              summary.trueSealRatePct === null
                ? 'flat'
                : summary.trueSealRatePct >= 70
                  ? 'up'
                  : summary.trueSealRatePct < 50
                    ? 'down'
                    : 'flat'
            }`}
          >
            {summary.trueSealRatePct !== null ? `${summary.trueSealRatePct}%` : '—'}
          </strong>
          <small className="rwb-mkt-kpi-sub">炸板 {summary.brokenCount} 只</small>
        </div>

        <div className="rwb-mkt-kpi">
          <span className="rwb-mkt-k">昨涨停溢价</span>
          <strong className={`rwb-mkt-v tone-${toneOf(summary.prevLimitUpAvgPct)}`}>
            {summary.prevLimitUpAvgPct !== null ? fmtSignedPct(summary.prevLimitUpAvgPct) : '—'}
          </strong>
          <small className="rwb-mkt-kpi-sub">
            红盘率 {summary.prevLimitUpWinPct !== null ? `${summary.prevLimitUpWinPct}%` : '—'}
          </small>
        </div>

        <div className="rwb-mkt-kpi">
          <span className="rwb-mkt-k">连板高度 &amp; 晋级率</span>
          <strong className="rwb-mkt-v tone-up">
            {summary.maxStreak > 0 ? `${summary.maxStreak}连板` : '—'}
            {summary.maxStreakName ? <small className="rwb-mkt-kpi-sub">{summary.maxStreakName}</small> : null}
          </strong>
          <div className="rwb-mkt-promo-pills" data-mkt-promo-pills="">
            {summary.promotionRates.map((p) => (
              <span
                key={p.label}
                className="rwb-mkt-promo-item"
                data-tooltip={
                  p.prevTotal > 0
                    ? `${p.label}：昨日 ${p.prevTotal} 只中今日晋级 ${p.promoted} 只（${p.ratePct}%）`
                    : `${p.label}：暂无昨日对应梯队样本`
                }
              >
                <span>{p.label}</span>
                <strong>{p.ratePct !== null ? `${p.ratePct}%` : hasPromotionData ? '0%' : '—'}</strong>
              </span>
            ))}
          </div>
        </div>

        <div className="rwb-mkt-kpi">
          <span className="rwb-mkt-k">封板资金</span>
          <strong className="rwb-mkt-v">{fmtMoney(summary.totalSealFund)}</strong>
          <small className="rwb-mkt-kpi-sub">
            一字 {summary.oneWordCount} · 换手 {summary.turnoverBoardCount}
          </small>
        </div>
      </div>

      <div className="rwb-mkt-pool-bar">
        <div className="rwb-mkt-mini-tabs" role="tablist" aria-label="短线情绪池子切换">
          {POOL_TABS.map((tab) => {
            const count = poolCounts[tab.id];
            const active = activePool === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                role="tab"
                aria-selected={active}
                className={`rwb-mkt-mini-tab${active ? ' is-active' : ''}`}
                data-mkt-sentiment-pool={tab.id}
                onClick={() => handlePoolSwitch(tab.id)}
              >
                <span>{tab.label}</span>
                {count > 0 ? <small className="rwb-mkt-tab-cnt">{count}</small> : null}
              </button>
            );
          })}
        </div>
      </div>

      {activePool === 'limit_up' && ladderTiers.length ? (
        <div className="rwb-mkt-ladder" role="group" aria-label="连板梯队金字塔">
          {ladderTiers.map(([streak, rows]) => {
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

      {activePoolRawRows.length > 0 ? (
        <>
          <div className="rwb-mkt-lu-filters">
            <div className="rwb-mkt-lu-flags" role="group" aria-label="池子筛选条件">
              {activePool === 'limit_up' ? (
                <>
                  <button
                    type="button"
                    className={`rwb-mkt-flag-btn${nonOneWord ? ' is-active' : ''}`}
                    onClick={() => setNonOneWord((v) => !v)}
                  >
                    非一字
                  </button>
                  <button
                    type="button"
                    className={`rwb-mkt-flag-btn${brokenOnly ? ' is-active' : ''}`}
                    onClick={() => setBrokenOnly((v) => !v)}
                  >
                    曾破板
                  </button>
                </>
              ) : null}
              {activePool !== 'billboard' ? (
                <button
                  type="button"
                  className={`rwb-mkt-flag-btn${excludeSt ? ' is-active' : ''}`}
                  onClick={() => setExcludeSt((v) => !v)}
                >
                  去ST
                </button>
              ) : null}
              <button
                type="button"
                className={`rwb-mkt-flag-btn${focusOnly ? ' is-active' : ''}`}
                onClick={() => setFocusOnly((v) => !v)}
              >
                持仓/自选
              </button>
              {hasFilters ? (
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
                placeholder={activePool === 'billboard' ? '筛代码/名称/上榜原因…' : '筛代码/名称/行业…'}
                aria-label="筛选情绪池标的"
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

          {topIndChips.length ? (
            <div className="rwb-mkt-chips" role="group" aria-label="按行业筛选">
              <button type="button" className={`rwb-mkt-chip${!selectedInd ? ' is-active' : ''}`} onClick={() => setSelectedInd('')}>
                全部 ({activePoolRawRows.length})
              </button>
              {topIndChips.map(([ind, cnt]) => (
                <button
                  key={ind}
                  type="button"
                  className={`rwb-mkt-chip${selectedInd === ind ? ' is-active' : ''}`}
                  onClick={() => setSelectedInd(ind)}
                >
                  {ind} ({cnt})
                </button>
              ))}
            </div>
          ) : null}
        </>
      ) : null}

      {filteredRows.length ? (
        <SentimentPoolTable
          activePool={activePool}
          rows={filteredRows}
          siblings={siblings}
          sortState={sortState}
          holdingsBySymbol={holdingsBySymbol}
          watchedSet={watchedSet}
          previewSymbol={previewSymbol}
          SortableThComponent={SortableTh}
          onSort={handleSort}
          onToggleWatchlist={onToggleWatchlist}
          onOpenPreview={onOpenPreview}
        />
      ) : isBusy ? (
        <HubSkeleton kind="rows" count={6} />
      ) : hasFilters ? (
        <div className="rwb-mkt-empty">
          <span>暂无符合条件的记录</span>
          <button type="button" className="rwb-mkt-empty-btn" data-mkt-lu-reset="" onClick={resetFilters}>
            重置筛选
          </button>
        </div>
      ) : (
        <EmptyAction text={EMPTY_POOL_MESSAGE[activePool]} onAction={onRefresh} />
      )}
    </section>
  );
});

const SectorHeatmapCard = memo(function SectorHeatmapCard({
  limitUpRows,
  sectorKind,
  sectorPeriod,
  sectorFlowsByKey,
  industryFlows,
  selectedBoardId,
  selectedBoardName,
  boardMembersById,
  boardMembersLoading,
  swIndustries,
  swIndustriesLoading = false,
  logicThemes = [],
  accountNamespace = 'single-user',
  allQuotes,
  holdingsBySymbol,
  watchedSet,
  previewSymbol,
  loading,
  onSelectSectorKind,
  onSelectSectorPeriod,
  onSelectBoard,
  onCloseBoard,
  onAskBoardFinGPT,
  onSendToLogicIntake,
  onToggleWatchlist,
  onOpenPreview,
  onRefresh,
}: SectorHeatmapCardProps) {
  const [sectorClass, setSectorClass] = useState<SectorClassKind>(sectorKind);
  const [flowSort, setFlowSort] = useState<{ key: string; dir: SortDir }>({ key: 'main_net', dir: 'desc' });
  const [treeSize, setTreeSize] = useState<'flow' | 'equal'>('flow');
  const [drillView, setDrillView] = useState<'table' | 'heatmap'>('table');
  const [drillSort, setDrillSort] = useState<{ key: string; dir: SortDir }>({ key: 'changePct', dir: 'desc' });
  const [swPeriod, setSwPeriod] = useState<'ret_5d_pct' | 'ret_20d_pct' | 'ret_60d_pct'>('ret_20d_pct');
  const [swSort, setSwSort] = useState<{ key: string; dir: SortDir }>({ key: 'ret_20d_pct', dir: 'desc' });

  useEffect(() => {
    setSectorClass((prev) => (prev === 'sw1' ? prev : sectorKind));
  }, [sectorKind]);

  const handleClassSwitch = useCallback(
    (next: SectorClassKind) => {
      setSectorClass(next);
      if (next === 'industry' || next === 'concept') onSelectSectorKind(next);
    },
    [onSelectSectorKind],
  );

  const handleFlowSort = useCallback((colKey: string) => {
    setFlowSort((prev) =>
      prev.key === colKey ? { key: colKey, dir: prev.dir === 'desc' ? 'asc' : 'desc' } : { key: colKey, dir: 'desc' },
    );
  }, []);

  const handleDrillSort = useCallback((colKey: string) => {
    setDrillSort((prev) =>
      prev.key === colKey ? { key: colKey, dir: prev.dir === 'desc' ? 'asc' : 'desc' } : { key: colKey, dir: 'desc' },
    );
  }, []);

  const handleSwSort = useCallback((colKey: string) => {
    setSwSort((prev) =>
      prev.key === colKey ? { key: colKey, dir: prev.dir === 'desc' ? 'asc' : 'desc' } : { key: colKey, dir: 'desc' },
    );
  }, []);

  const industryLimitUpStats = useMemo(
    () => computeSentimentSummarySafe(limitUpRows, [], [], []).industryLimitUpStats,
    [limitUpRows],
  );

  const flowRows = useMemo(() => {
    const kind = sectorClass === 'concept' ? 'concept' : 'industry';
    const key = `${kind}:${sectorPeriod}`;
    if (Array.isArray(sectorFlowsByKey?.[key])) return sectorFlowsByKey[key];
    return kind === 'industry' && sectorPeriod === 'today' ? industryFlows : [];
  }, [sectorClass, sectorPeriod, sectorFlowsByKey, industryFlows]);

  const enrichedFlows = useMemo(
    () => buildEnrichedFlows({ flowRows, industryLimitUpStats, boardMembersById, logicThemes }),
    [flowRows, industryLimitUpStats, boardMembersById, logicThemes],
  );

  const sortedFlows = useMemo(() => {
    const { key, dir } = flowSort;
    return [...enrichedFlows].sort((a, b) =>
      key === 'luCount' ? compareNullable(a._luCount, b._luCount, dir) : compareNullable(toNum(a[key]), toNum(b[key]), dir),
    );
  }, [enrichedFlows, flowSort]);

  const selectedBoardRow = useMemo(
    () => enrichedFlows.find((r) => r._bid === selectedBoardId) || null,
    [enrichedFlows, selectedBoardId],
  );

  const drillMembers = useMemo(
    () =>
      buildDrillMembers({
        selectedBoardId,
        boardMembersById,
        allQuotes,
        holdingsBySymbol,
        watchedSet,
        drillSort,
      }),
    [selectedBoardId, boardMembersById, allQuotes, holdingsBySymbol, watchedSet, drillSort],
  );

  const drillTitle = selectedBoardName || selectedBoardRow?._name || selectedBoardId;
  const drillSiblings = useMemo(
    () => drillMembers.slice(0, 60).map((m) => ({ symbol: m.symbol, name: m.name })),
    [drillMembers],
  );

  const handleAskBoardFinGPT = useCallback(() => {
    const boardObj = selectedBoardRow
      ? { ...selectedBoardRow, name: drillTitle, board_id: selectedBoardId, period: sectorPeriod }
      : { name: drillTitle, board_id: selectedBoardId, period: sectorPeriod };
    if (onAskBoardFinGPT) {
      onAskBoardFinGPT(boardObj, drillMembers);
      return;
    }
    const boardLimitUps = limitUpRows.filter((r) => cleanSecurityName(r?.industry || '') === cleanSecurityName(drillTitle));
    marketHandoffs.handoffPromptToFinGPT(accountNamespace, buildBoardPromptSafe(boardObj, drillMembers, boardLimitUps));
  }, [selectedBoardRow, drillTitle, selectedBoardId, sectorPeriod, onAskBoardFinGPT, drillMembers, limitUpRows, accountNamespace]);

  const handleBoardLogicIntake = useCallback(() => {
    const payload = buildBoardLogicIntakePayload({ drillTitle, sectorPeriod, selectedBoardRow, drillMembers });
    if (onSendToLogicIntake) {
      onSendToLogicIntake(payload);
      return;
    }
    marketHandoffs.handoffToLogicIntake(payload);
  }, [drillTitle, sectorPeriod, selectedBoardRow, drillMembers, onSendToLogicIntake]);

  const swMeta = useMemo(() => buildSwMeta(swIndustries), [swIndustries]);
  const secUpCount = flowRows.filter((r) => (toNum(r.change_pct) ?? 0) > 0).length;
  const secDownCount = flowRows.filter((r) => (toNum(r.change_pct) ?? 0) < 0).length;
  const swUpCount = swMeta.rows.filter((r) => (toNum(r[swPeriod]) ?? 0) > 0).length;
  const swDownCount = swMeta.rows.filter((r) => (toNum(r[swPeriod]) ?? 0) < 0).length;
  const cockpitHref = sanitizeHref('#/simulation/cockpit') || '#/simulation/cockpit';
  void matchLogicThemesForSectorSafe;

  return (
    <section className="rwb-mkt-card" data-mkt-slot="sec-sectors">
      <div className="rwb-mkt-sec-head">
        <div className="rwb-mkt-head-left">
          <h2>
            {sectorClass === 'sw1'
              ? '申万一级 31 行业周期'
              : sectorClass === 'concept'
                ? '东财概念热图与资金'
                : '东财行业热图与资金'}
          </h2>
          {sectorClass === 'sw1' ? (
            swMeta.rows.length ? (
              <span className="rwb-mkt-meta">
                <em className="tone-up">{swUpCount}↑</em> <em className="tone-down">{swDownCount}↓</em>
                {swMeta.asOfDate ? ` · ${swMeta.asOfDate}` : ''}
              </span>
            ) : null
          ) : flowRows.length ? (
            <span className="rwb-mkt-meta">
              <em className="tone-up">{secUpCount}↑</em> <em className="tone-down">{secDownCount}↓</em>
            </span>
          ) : null}
        </div>
        <div className="rwb-mkt-controls">
          <div className="rwb-mkt-seg" role="group" aria-label="板块分类">
            <button
              type="button"
              className={`rwb-mkt-seg-btn${sectorClass === 'industry' ? ' is-active' : ''}`}
              data-mkt-sector-class="industry"
              onClick={() => handleClassSwitch('industry')}
            >
              东财行业
            </button>
            <button
              type="button"
              className={`rwb-mkt-seg-btn${sectorClass === 'concept' ? ' is-active' : ''}`}
              data-mkt-sector-class="concept"
              onClick={() => handleClassSwitch('concept')}
            >
              东财概念
            </button>
            <button
              type="button"
              className={`rwb-mkt-seg-btn${sectorClass === 'sw1' ? ' is-active' : ''}`}
              data-mkt-sector-class="sw1"
              onClick={() => handleClassSwitch('sw1')}
            >
              申万一级 (31行业)
            </button>
          </div>
          {sectorClass === 'sw1' ? (
            <>
              <div className="rwb-mkt-seg" role="group" aria-label="申万收益周期">
                {(['ret_5d_pct', 'ret_20d_pct', 'ret_60d_pct'] as const).map((pid) => (
                  <button
                    key={pid}
                    type="button"
                    className={`rwb-mkt-seg-btn${swPeriod === pid ? ' is-active' : ''}`}
                    onClick={() => {
                      setSwPeriod(pid);
                      setSwSort({ key: pid, dir: 'desc' });
                    }}
                  >
                    {SW_PERIOD_LABELS[pid]}
                  </button>
                ))}
              </div>
              <a className="rwb-mkt-sec-link" href={cockpitHref} data-mkt-sw-cockpit-link="">
                策略驾驶舱 →
              </a>
            </>
          ) : (
            <>
              <div className="rwb-mkt-seg" role="group" aria-label="资金周期">
                {(['today', '5d', '10d'] as const).map((pid) => (
                  <button
                    key={pid}
                    type="button"
                    className={`rwb-mkt-seg-btn${sectorPeriod === pid ? ' is-active' : ''}`}
                    onClick={() => onSelectSectorPeriod(pid)}
                  >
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
            </>
          )}
        </div>
      </div>

      {sectorClass === 'sw1' ? (
        <Sw1SectorPanel
          swMeta={swMeta}
          swPeriod={swPeriod}
          swSort={swSort}
          swIndustriesLoading={swIndustriesLoading}
          loading={loading}
          logicThemes={logicThemes}
          cockpitHref={cockpitHref}
          SortableThComponent={SortableTh}
          onSort={handleSwSort}
          onRefresh={onRefresh}
        />
      ) : (
        <>
          <SectorTreemap
            enrichedFlows={enrichedFlows}
            treeSize={treeSize}
            selectedBoardId={selectedBoardId}
            loading={loading}
            onSelectBoard={onSelectBoard}
            onRefresh={onRefresh}
          />

          {selectedBoardId ? (
            <div className="rwb-mkt-drill" data-mkt-board-drill={selectedBoardId}>
              <div className="rwb-mkt-drill-head">
                <div className="rwb-mkt-head-left">
                  <h3>{drillTitle} · 成分股联动</h3>
                  <span className="rwb-mkt-meta">
                    {boardMembersLoading ? '正在加载成分股…' : `共 ${drillMembers.length} 只`}
                  </span>
                </div>
                <div className="rwb-mkt-controls">
                  <button
                    type="button"
                    className="rwb-mkt-drill-action"
                    data-mkt-action="ask-board-fingpt"
                    data-tooltip="携带板块资金、涨停梯队与领涨成分股前往 FinGPT（仅预填不自动发送）"
                    onClick={handleAskBoardFinGPT}
                  >
                    <ShellIcon name="spark" className="ui-icon" />
                    <span>FinGPT 问板块</span>
                  </button>
                  <button
                    type="button"
                    className="rwb-mkt-drill-action"
                    data-mkt-action="board-logic-intake"
                    data-tooltip="送入 Logic OS 逻辑拆解工作台"
                    onClick={handleBoardLogicIntake}
                  >
                    <ShellIcon name="network" className="ui-icon" />
                    <span>送入逻辑拆解</span>
                  </button>
                  <span className="rwb-mkt-vsep" aria-hidden="true" />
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
              <BoardDrillBody
                selectedBoardId={selectedBoardId}
                drillTitle={drillTitle}
                drillView={drillView}
                drillSort={drillSort}
                drillMembers={drillMembers}
                drillSiblings={drillSiblings}
                boardMembersLoading={boardMembersLoading}
                watchedSet={watchedSet}
                previewSymbol={previewSymbol}
                SortableThComponent={SortableTh}
                onDrillSort={handleDrillSort}
                onSelectBoard={onSelectBoard}
                onToggleWatchlist={onToggleWatchlist}
                onOpenPreview={onOpenPreview}
              />
            </div>
          ) : null}

          {sortedFlows.length ? (
            <VirtualMarketTable
              items={sortedFlows}
              colCount={8}
              ariaLabel="板块主力资金流向表"
              threshold={40}
              estimatedRowHeight={36}
              viewportHeight={560}
              getKey={(r) => String(r._bid || r._name)}
              thead={
                <tr>
                  <th scope="col">板块</th>
                  <SortableTh label="涨幅" colKey="change_pct" sortKey={flowSort.key} sortDir={flowSort.dir} onSort={handleFlowSort} />
                  <SortableTh label="主力净流" colKey="main_net" sortKey={flowSort.key} sortDir={flowSort.dir} onSort={handleFlowSort} />
                  <SortableTh label="净占比" colKey="main_ratio_pct" sortKey={flowSort.key} sortDir={flowSort.dir} onSort={handleFlowSort} />
                  <SortableTh label="涨停" colKey="luCount" sortKey={flowSort.key} sortDir={flowSort.dir} onSort={handleFlowSort} />
                  <th scope="col">领涨龙头</th>
                  <SortableTh label="超大单" colKey="super_net" sortKey={flowSort.key} sortDir={flowSort.dir} onSort={handleFlowSort} />
                  <SortableTh label="大单" colKey="large_net" sortKey={flowSort.key} sortDir={flowSort.dir} onSort={handleFlowSort} />
                </tr>
              }
              renderRow={(r) => {
                const firstTheme = r._themes?.[0] || null;
                const themeHref = firstTheme?.slug
                  ? sanitizeHref(`#/frameworks/themes?theme=${encodeURIComponent(String(firstTheme.slug))}`) || '#/frameworks/themes'
                  : '#/frameworks/themes';
                const leader = r._leader;
                return (
                  <tr className={selectedBoardId && selectedBoardId === r._bid ? 'is-selected' : undefined}>
                    <td>
                      <span className="rwb-mkt-sector-name-cell">
                        <button type="button" className="rwb-mkt-board-btn" onClick={() => onSelectBoard(r._bid, r._name)}>
                          {r._name}
                        </button>
                        {firstTheme ? (
                          <a
                            className="rwb-mkt-theme-tag"
                            href={themeHref}
                            data-mkt-sector-theme-badge=""
                            data-tooltip={`Logic OS 活跃主线：${r._themes.map((t: AnyRow) => t.name || t.slug).join('、')}`}
                          >
                            主线
                          </a>
                        ) : null}
                      </span>
                    </td>
                    <td className={`is-num tone-${toneOf(r.change_pct)}`}>{fmtSignedPct(r.change_pct)}</td>
                    <td className={`is-num tone-${toneOf(r.main_net)}`}><strong>{fmtMoney(r.main_net, { signed: true })}</strong></td>
                    <td className={`is-num tone-${toneOf(r.main_ratio_pct)}`}>{fmtSignedPct(r.main_ratio_pct)}</td>
                    <td className={`is-num${r._luCount > 0 ? ' tone-up' : ''}`}>{r._luCount > 0 ? r._luCount : '—'}</td>
                    <td>
                      {leader ? (
                        <button
                          type="button"
                          className="rwb-mkt-leader-btn"
                          data-mkt-sector-leader={leader.symbol}
                          data-tooltip={`点击预览 ${leader.name} (${leader.symbol})`}
                          onClick={() =>
                            onOpenPreview(leader.symbol, leader.name, [{ symbol: leader.symbol, name: leader.name }])
                          }
                        >
                          <span>{leader.name}</span>
                          {leader.streak >= 2 ? <small className="tone-up">{leader.streak}板</small> : null}
                        </button>
                      ) : (
                        <span className="rwb-mkt-meta">—</span>
                      )}
                    </td>
                    <td className={`is-num tone-${toneOf(r.super_net)}`}>{fmtMoney(r.super_net, { signed: true })}</td>
                    <td className={`is-num tone-${toneOf(r.large_net)}`}>{fmtMoney(r.large_net, { signed: true })}</td>
                  </tr>
                );
              }}
            />
          ) : loading ? (
            <HubSkeleton kind="rows" count={8} />
          ) : (
            <EmptyAction text="暂无该分类资金流数据" onAction={onRefresh} />
          )}
        </>
      )}
    </section>
  );
});

export const MarketSectorsView = memo(function MarketSectorsView(props: MarketSectorsViewProps) {
  return (
    <>
      <LimitUpSentimentCard {...props} />
      <SectorHeatmapCard {...props} />
    </>
  );
});
