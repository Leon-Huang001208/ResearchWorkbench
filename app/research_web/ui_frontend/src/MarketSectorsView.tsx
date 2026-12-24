import React, { memo, useCallback, useEffect, useMemo, useState } from 'react';
import { EmptyAction, HoldingBadge, HubSkeleton, WatchlistStarBtn, isWatchedSymbol } from './MarketDashboardView';
import { ShellIcon } from './icons';
import * as marketHandoffs from './market-handoffs';
import * as marketMetrics from './market-metrics';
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
import { sanitizeHref } from './workspace-utils';
import type { PitCockpitIndustriesData } from './workspace-types';

type SentimentPoolId = 'limit_up' | 'broken' | 'limit_down' | 'prev_limit_up' | 'billboard';
type SectorClassKind = 'industry' | 'concept' | 'sw1';
type SortDir = 'desc' | 'asc';

interface SentimentPromotionRate {
  label: string;
  fromStreak: number;
  promoted: number;
  prevTotal: number;
  ratePct: number | null;
}

interface IndustryLeaderStat {
  count: number;
  leader: {
    symbol: string;
    name: string;
    streak: number;
    changePct: number | null;
  } | null;
}

interface SentimentSummary {
  limitUpCount: number;
  brokenCount: number;
  limitDownCount: number;
  firstBoardCount: number;
  multiBoardCount: number;
  maxStreak: number;
  maxStreakName: string;
  totalSealFund: number;
  oneWordCount: number;
  turnoverBoardCount: number;
  brokenEverCount: number;
  cleanSealPct: number | null;
  trueSealRatePct: number | null;
  trueSealRateExact: boolean;
  prevLimitUpCount: number;
  prevLimitUpAvgPct: number | null;
  prevLimitUpWinPct: number | null;
  promotionRates: SentimentPromotionRate[];
  industryLimitUpStats: Record<string, IndustryLeaderStat>;
}

const POOL_TABS: ReadonlyArray<{ id: SentimentPoolId; label: string }> = [
  { id: 'limit_up', label: '涨停池' },
  { id: 'broken', label: '炸板池' },
  { id: 'limit_down', label: '跌停池' },
  { id: 'prev_limit_up', label: '昨日涨停' },
  { id: 'billboard', label: '当日龙虎榜' },
];

const SW_PERIOD_LABELS: Record<'ret_5d_pct' | 'ret_20d_pct' | 'ret_60d_pct', string> = {
  ret_5d_pct: '5日',
  ret_20d_pct: '20日',
  ret_60d_pct: '60日',
};

function computeSentimentSummarySafe(
  limitUpRows: AnyRow[],
  brokenLimitRows: AnyRow[],
  limitDownRows: AnyRow[],
  prevLimitUpRows: AnyRow[],
): SentimentSummary {
  const controllerFn = (marketMetrics as AnyRow).computeSentimentSummary;
  if (typeof controllerFn === 'function') {
    return controllerFn(limitUpRows, brokenLimitRows, limitDownRows, prevLimitUpRows) as SentimentSummary;
  }

  const lu = Array.isArray(limitUpRows) ? limitUpRows : [];
  const broken = Array.isArray(brokenLimitRows) ? brokenLimitRows : [];
  const ld = Array.isArray(limitDownRows) ? limitDownRows : [];
  const prev = Array.isArray(prevLimitUpRows) ? prevLimitUpRows : [];

  const limitUpCount = lu.length;
  const brokenCount = broken.length;
  const limitDownCount = ld.length;
  let multiBoardCount = 0;
  let brokenEverCount = 0;
  let oneWordCount = 0;
  let totalSealFund = 0;
  let maxStreak = 0;
  let maxStreakName = '';
  const industryLimitUpStats: Record<string, IndustryLeaderStat> = {};

  for (const r of lu) {
    const streak = Math.max(1, toNum(r?.streak) ?? 1);
    if (streak >= 2) multiBoardCount += 1;
    if ((toNum(r?.brokenCount) ?? 0) > 0) brokenEverCount += 1;
    if (r?.isOneWord) oneWordCount += 1;
    totalSealFund += toNum(r?.sealFund) ?? 0;
    if (streak > maxStreak) {
      maxStreak = streak;
      maxStreakName = cleanSecurityName(r?.name || r?.symbol || '');
    }
    const ind = String(r?.industry || '').trim();
    if (ind) {
      const prevStat = industryLimitUpStats[ind] || { count: 0, leader: null };
      prevStat.count += 1;
      const pct = toNum(r?.changePct);
      const curLeader = prevStat.leader;
      if (
        !curLeader ||
        streak > curLeader.streak ||
        (streak === curLeader.streak && (pct ?? -999) > (curLeader.changePct ?? -999))
      ) {
        prevStat.leader = {
          symbol: String(r?.symbol || ''),
          name: cleanSecurityName(r?.name || r?.symbol || ''),
          streak,
          changePct: pct,
        };
      }
      industryLimitUpStats[ind] = prevStat;
    }
  }

  const firstBoardCount = Math.max(0, limitUpCount - multiBoardCount);
  const turnoverBoardCount = Math.max(0, limitUpCount - oneWordCount);
  const cleanSealPct = limitUpCount ? Math.round(((limitUpCount - brokenEverCount) / limitUpCount) * 100) : null;
  const hasBrokenPool = brokenCount > 0;
  const trueSealRateExact = limitUpCount > 0 && hasBrokenPool;
  const trueSealRatePct =
    limitUpCount + brokenCount > 0
      ? hasBrokenPool
        ? Math.round((limitUpCount / (limitUpCount + brokenCount)) * 100)
        : cleanSealPct
      : null;

  const prevPcts = prev.map((r) => toNum(r?.changePct)).filter((v): v is number => v !== null);
  const prevLimitUpAvgPct = prevPcts.length ? prevPcts.reduce((s, v) => s + v, 0) / prevPcts.length : null;
  const prevLimitUpWinPct = prevPcts.length
    ? Math.round((prevPcts.filter((v) => v > 0).length / prevPcts.length) * 100)
    : null;

  const promoDefs = [
    { label: '1进2', fromStreak: 1, match: (s: number) => s === 1 },
    { label: '2进3', fromStreak: 2, match: (s: number) => s === 2 },
    { label: '3进4+', fromStreak: 3, match: (s: number) => s >= 3 },
  ];
  const promotionRates: SentimentPromotionRate[] = promoDefs.map((d) => {
    const group = prev.filter((r) => d.match(Math.max(1, toNum(r?.prevStreak) ?? 1)));
    const promoted = group.filter((r) => Boolean(r?.isPromoted)).length;
    const prevTotal = group.length;
    return {
      label: d.label,
      fromStreak: d.fromStreak,
      promoted,
      prevTotal,
      ratePct: prevTotal > 0 ? Math.round((promoted / prevTotal) * 100) : null,
    };
  });

  return {
    limitUpCount,
    brokenCount,
    limitDownCount,
    firstBoardCount,
    multiBoardCount,
    maxStreak,
    maxStreakName,
    totalSealFund,
    oneWordCount,
    turnoverBoardCount,
    brokenEverCount,
    cleanSealPct,
    trueSealRatePct,
    trueSealRateExact,
    prevLimitUpCount: prev.length,
    prevLimitUpAvgPct,
    prevLimitUpWinPct,
    promotionRates,
    industryLimitUpStats,
  };
}

function matchLogicThemesForSectorSafe(
  themes: AnyRow[] | null | undefined,
  boardName: string,
  memberSymbols: string[] = [],
): AnyRow[] {
  const controllerFn = (marketMetrics as AnyRow).matchLogicThemesForSector;
  if (typeof controllerFn === 'function') {
    return controllerFn(themes, boardName, memberSymbols) as AnyRow[];
  }
  if (!Array.isArray(themes) || !themes.length) return [];
  const bn = cleanSecurityName(boardName).toLowerCase();
  if (!bn && !memberSymbols.length) return [];
  const memSet = new Set(memberSymbols.map((s) => normalizeSymbol(s).toUpperCase()).filter(Boolean));
  const out: AnyRow[] = [];
  for (const t of themes) {
    if (!t || typeof t !== 'object' || t.archived === true || t.archived === 1) continue;
    const tName = cleanSecurityName(t.name || t.title || '').toLowerCase();
    let hit = Boolean(bn && tName && (tName.includes(bn) || bn.includes(tName)));
    if (!hit && bn && Array.isArray(t.keywords)) {
      hit = t.keywords.some((kw: unknown) => {
        const s = cleanSecurityName(kw).toLowerCase();
        return s.length >= 2 && (bn.includes(s) || s.includes(bn));
      });
    }
    if (!hit && memSet.size && Array.isArray(t.symbols)) {
      hit = t.symbols.some((sym: unknown) => memSet.has(normalizeSymbol(String(sym || '')).toUpperCase()));
    }
    if (hit) out.push(t);
  }
  return out;
}

function buildBoardPromptSafe(board: AnyRow, members: AnyRow[], limitUps: AnyRow[]): string {
  const controllerFn = (marketHandoffs as AnyRow).buildBoardAnalysisPrompt;
  if (typeof controllerFn === 'function') {
    return String(controllerFn(board, members, limitUps) || '');
  }
  const name = cleanSecurityName(board?.name || '该板块');
  const lines = [
    `请以买方投研视角分析板块「${name}」的盘面资金与结构共振（核心催化、领涨梯队、持续性与证伪点）：`,
    `- 板块表现：涨跌幅 ${fmtSignedPct(board?.change_pct)} · 主力净流 ${fmtMoney(board?.main_net, { signed: true })}`,
  ];
  if (limitUps.length) {
    lines.push(
      `- 板块内涨停股（${limitUps.length} 只）：${limitUps
        .slice(0, 6)
        .map((r) => `${cleanSecurityName(r.name)}(${r.streak || 1}连板)`)
        .join('、')}`,
    );
  }
  if (members.length) {
    lines.push(
      `- 领涨成分股：${members
        .slice(0, 8)
        .map((m) => `${cleanSecurityName(m.name)}(${m.symbol}) ${fmtSignedPct(m.changePct)}`)
        .join('、')}`,
    );
  }
  return lines.join('\n');
}

function lookupIndustryStat(
  stats: Record<string, IndustryLeaderStat> | Map<string, IndustryLeaderStat> | null | undefined,
  boardName: string,
): IndustryLeaderStat | null {
  if (!stats || !boardName) return null;
  const clean = cleanSecurityName(boardName);
  if (stats instanceof Map) {
    return stats.get(clean) || stats.get(boardName) || null;
  }
  return stats[clean] || stats[boardName] || null;
}

function compareNullable(a: number | null, b: number | null, dir: SortDir): number {
  if (a === null && b === null) return 0;
  if (a === null) return 1;
  if (b === null) return -1;
  return dir === 'asc' ? a - b : b - a;
}

/** Right-aligned numeric sortable TH places sort arrow on the LEFT per UI_STANDARDS.md. */
export function SortableTh({
  label,
  colKey,
  sortKey,
  sortDir,
  align = 'right',
  tooltip,
  onSort,
}: {
  label: string;
  colKey: string;
  sortKey: string;
  sortDir: SortDir;
  align?: 'left' | 'right';
  tooltip?: string;
  onSort: (colKey: string) => void;
}) {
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
}: {
  limitUpRows: AnyRow[];
  brokenLimitRows?: AnyRow[];
  limitDownRows?: AnyRow[];
  prevLimitUpRows?: AnyRow[];
  dailyBillboardRows?: AnyRow[];
  limitUpDate: string;
  sentimentDate?: string;
  holdingsBySymbol?: Record<string, AnyRow> | null;
  watchedSet: Set<string> | null | undefined;
  previewSymbol: string;
  loading: boolean;
  sentimentLoading?: boolean;
  onToggleWatchlist: (symbol: string, name: string) => void;
  onOpenPreview: (symbol: string, name: string, siblings: Array<{ symbol: string; name: string }>) => void;
  onRefresh: () => void;
}) {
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

  const ladderTiers = useMemo(() => {
    const groups = new Map<number, AnyRow[]>();
    for (const r of limitUpRows) {
      const k = Math.max(1, Number(r?.streak) || 1);
      if (!groups.has(k)) groups.set(k, []);
      groups.get(k)!.push(r);
    }
    return [...groups.entries()].sort((a, b) => b[0] - a[0]).slice(0, 6);
  }, [limitUpRows]);

  const activePoolRawRows = useMemo(() => {
    if (activePool === 'broken') return brokenLimitRows;
    if (activePool === 'limit_down') return limitDownRows;
    if (activePool === 'prev_limit_up') return prevLimitUpRows;
    if (activePool === 'billboard') return dailyBillboardRows;
    return limitUpRows;
  }, [activePool, limitUpRows, brokenLimitRows, limitDownRows, prevLimitUpRows, dailyBillboardRows]);

  const topIndChips = useMemo(() => {
    if (activePool === 'billboard') return [] as Array<[string, number]>;
    const counts = new Map<string, number>();
    for (const r of activePoolRawRows) {
      const ind = String(r?.industry || '').trim();
      if (!ind) continue;
      counts.set(ind, (counts.get(ind) || 0) + 1);
    }
    return [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 10);
  }, [activePool, activePoolRawRows]);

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

  const filteredRows = useMemo(() => {
    const list = activePoolRawRows.filter((r) => {
      if (!r || typeof r !== 'object') return false;
      const sym = String(r.symbol || normalizeSymbol(r) || '');
      if (selectedInd && String(r.industry || '').trim() !== selectedInd) return false;
      if (activePool === 'limit_up') {
        if (selectedStreak && Number(r.streak) !== Number(selectedStreak)) return false;
        if (nonOneWord && r.isOneWord) return false;
        if (brokenOnly && !(Number(r.brokenCount) > 0)) return false;
      }
      if (excludeSt && r.isSt) return false;
      if (focusOnly) {
        const held = Boolean(matchSymbolRecord(holdingsBySymbol, sym));
        const watched = isWatchedSymbol(sym, watchedSet);
        if (!held && !watched) return false;
      }
      if (qLower) {
        const hay = `${r.name || ''} ${sym} ${r.industry || ''} ${r.reason || ''}`.toLowerCase();
        if (!hay.includes(qLower)) return false;
      }
      return true;
    });

    const { key, dir } = sortState;
    return [...list].sort((a, b) => {
      if (key === 'firstSeal') {
        const sa = String(a.firstSeal || '');
        const sb = String(b.firstSeal || '');
        return dir === 'asc' ? sa.localeCompare(sb) : sb.localeCompare(sa);
      }
      const va = toNum(a[key]);
      const vb = toNum(b[key]);
      return compareNullable(va, vb, dir);
    });
  }, [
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
  ]);

  const siblings = useMemo(
    () =>
      filteredRows.slice(0, 60).map((r) => ({
        symbol: String(r.symbol || normalizeSymbol(r) || ''),
        name: cleanSecurityName(r.name || r.symbol || ''),
      })),
    [filteredRows],
  );

  const emptyPoolMessage: Record<SentimentPoolId, string> = {
    limit_up: '暂无今日涨停股记录',
    broken: '暂无今日炸板股记录',
    limit_down: '暂无今日跌停股记录',
    prev_limit_up: '暂无昨日涨停表现数据',
    billboard: '暂无当日龙虎榜明细记录',
  };

  const displayDate = sentimentDate || limitUpDate || beijingTodayYmd();
  const isBusy = loading || sentimentLoading;
  const hasPromotionData = summary.promotionRates.some((p) => p.prevTotal > 0);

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

      {/* Compact 5-item frameless KPI strip (zero vertical dividers per UI_STANDARDS.md) */}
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

      {/* Multi-pool T2 underline tabs (frameless active underline, zero static wash) */}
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

      {/* Ladder pyramid (limit_up pool only) */}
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

      {/* Shared filter & search bar */}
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

      {/* Pool Data Table */}
      {filteredRows.length ? (
        <div className="rwb-mkt-table-wrap" tabIndex={0} role="region" aria-label="情绪复盘明细表">
          <table className="rwb-mkt-table">
            <thead>
              {activePool === 'limit_up' ? (
                <tr>
                  <th scope="col">标的</th>
                  <th scope="col">行业</th>
                  <SortableTh label="现价" colKey="price" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="涨幅" colKey="changePct" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="连板" colKey="streak" sortKey={sortState.key} sortDir={sortState.dir} align="left" onSort={handleSort} />
                  <SortableTh label="首封" colKey="firstSeal" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="炸板" colKey="brokenCount" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="封板资金" colKey="sealFund" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="封单占比" colKey="sealRatioPct" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="成交额" colKey="amount" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="换手" colKey="turnoverPct" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                </tr>
              ) : activePool === 'broken' ? (
                <tr>
                  <th scope="col">标的</th>
                  <th scope="col">行业</th>
                  <SortableTh label="现价" colKey="price" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="涨幅" colKey="changePct" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="最高涨幅" colKey="highPct" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="炸板" colKey="brokenCount" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="首封" colKey="firstSeal" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="成交额" colKey="amount" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="换手" colKey="turnoverPct" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                </tr>
              ) : activePool === 'limit_down' ? (
                <tr>
                  <th scope="col">标的</th>
                  <th scope="col">行业</th>
                  <SortableTh label="现价" colKey="price" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="涨幅" colKey="changePct" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="连跌" colKey="streak" sortKey={sortState.key} sortDir={sortState.dir} align="left" onSort={handleSort} />
                  <SortableTh label="撬板" colKey="openCount" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="封单额" colKey="sealFund" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="成交额" colKey="amount" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="换手" colKey="turnoverPct" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                </tr>
              ) : activePool === 'prev_limit_up' ? (
                <tr>
                  <th scope="col">标的</th>
                  <th scope="col">行业</th>
                  <SortableTh label="现价" colKey="price" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="今日涨幅" colKey="changePct" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="开盘溢价" colKey="openPct" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="昨连板" colKey="prevStreak" sortKey={sortState.key} sortDir={sortState.dir} align="left" onSort={handleSort} />
                  <th scope="col">状态</th>
                  <SortableTh label="成交额" colKey="amount" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="换手" colKey="turnoverPct" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                </tr>
              ) : (
                <tr>
                  <th scope="col">标的</th>
                  <th scope="col">上榜原因</th>
                  <SortableTh label="收盘价" colKey="close" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="涨幅" colKey="changePct" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="龙虎净买" colKey="netBuy" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="机构净买" colKey="instNetBuy" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="买入额" colKey="buyAmount" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="卖出额" colKey="sellAmount" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                  <SortableTh label="换手" colKey="turnoverPct" sortKey={sortState.key} sortDir={sortState.dir} onSort={handleSort} />
                </tr>
              )}
            </thead>
            <tbody>
              {filteredRows.slice(0, 60).map((r, idx) => {
                const sym = String(r.symbol || normalizeSymbol(r) || '');
                const name = cleanSecurityName(r.name || sym);
                const isHolding = Boolean(matchSymbolRecord(holdingsBySymbol, sym));
                const rowKey = `${activePool}:${sym}:${r.reason || idx}`;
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
                        {isHolding ? <HoldingBadge /> : null}
                        <small>{sym}</small>
                      </button>
                    </span>
                  </td>
                );

                if (activePool === 'limit_up') {
                  return (
                    <tr key={rowKey} className={previewSymbol === sym ? 'is-selected' : undefined}>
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
                    <tr key={rowKey} className={previewSymbol === sym ? 'is-selected' : undefined}>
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
                    <tr key={rowKey} className={previewSymbol === sym ? 'is-selected' : undefined}>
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
                    <tr key={rowKey} className={previewSymbol === sym ? 'is-selected' : undefined}>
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
                  <tr key={rowKey} className={previewSymbol === sym ? 'is-selected' : undefined}>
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
              })}
            </tbody>
          </table>
        </div>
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
        <EmptyAction text={emptyPoolMessage[activePool]} onAction={onRefresh} />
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
}: {
  limitUpRows: AnyRow[];
  sectorKind: 'industry' | 'concept';
  sectorPeriod: 'today' | '5d' | '10d';
  sectorFlowsByKey: Record<string, AnyRow[]>;
  industryFlows: AnyRow[];
  selectedBoardId: string;
  selectedBoardName: string;
  boardMembersById: Record<string, AnyRow[]>;
  boardMembersLoading: boolean;
  swIndustries?: PitCockpitIndustriesData | AnyRow[] | null;
  swIndustriesLoading?: boolean;
  logicThemes?: AnyRow[];
  accountNamespace?: string;
  allQuotes: AnyRow[];
  holdingsBySymbol?: Record<string, AnyRow> | null;
  watchedSet: Set<string> | null | undefined;
  previewSymbol: string;
  loading: boolean;
  onSelectSectorKind: (kind: 'industry' | 'concept') => void;
  onSelectSectorPeriod: (period: 'today' | '5d' | '10d') => void;
  onSelectBoard: (boardId: string, boardName: string) => void;
  onCloseBoard: () => void;
  onAskBoardFinGPT?: (board: AnyRow, members?: AnyRow[]) => void;
  onSendToLogicIntake?: (payload: {
    title: string;
    text: string;
    target_symbol?: string;
    source_label?: string;
    origin_href?: string;
    evidence_tier?: 'L0' | 'L1' | 'L2';
    doc_date?: string;
    target_theme_slug?: string;
  }) => void;
  onToggleWatchlist: (symbol: string, name: string) => void;
  onOpenPreview: (symbol: string, name: string, siblings: Array<{ symbol: string; name: string }>) => void;
  onRefresh: () => void;
}) {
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
      if (next === 'industry' || next === 'concept') {
        onSelectSectorKind(next);
      }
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

  const enrichedFlows = useMemo<
    Array<
      AnyRow & {
        _bid: string;
        _name: string;
        _luCount: number;
        _leader: IndustryLeaderStat['leader'];
        _themes: AnyRow[];
      }
    >
  >(
    () =>
      flowRows.map((r) => {
        const name = cleanSecurityName(r?.name || '');
        const bid = String(r?.board_id || r?.code || '');
        const stat = lookupIndustryStat(industryLimitUpStats, name);
        const members = Array.isArray(boardMembersById?.[bid]) ? boardMembersById[bid] : [];
        const memberSyms = members.map((m) => normalizeSymbol(m)).filter(Boolean);
        const themes = matchLogicThemesForSectorSafe(logicThemes, name, memberSyms);
        return {
          ...r,
          _bid: bid,
          _name: name,
          _luCount: stat?.count ?? 0,
          _leader: stat?.leader ?? null,
          _themes: themes,
        };
      }),
    [flowRows, industryLimitUpStats, boardMembersById, logicThemes],
  );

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

  const sortedFlows = useMemo(() => {
    const { key, dir } = flowSort;
    return [...enrichedFlows].sort((a, b) => {
      if (key === 'luCount') return compareNullable(a._luCount, b._luCount, dir);
      return compareNullable(toNum(a[key]), toNum(b[key]), dir);
    });
  }, [enrichedFlows, flowSort]);

  const selectedBoardRow = useMemo(
    () => enrichedFlows.find((r) => r._bid === selectedBoardId) || null,
    [enrichedFlows, selectedBoardId],
  );

  const drillMembers = useMemo(() => {
    if (!selectedBoardId) return [];
    const rawMembers = Array.isArray(boardMembersById?.[selectedBoardId]) ? boardMembersById[selectedBoardId] : [];
    const quoteByCode = new Map<string, AnyRow>();
    for (const q of allQuotes) {
      const c6 = extractCode6(q);
      if (c6) quoteByCode.set(c6, q);
    }
    const items = rawMembers
      .map((m) => {
        const c6 = extractCode6(m.code || m.symbol || m.asset || '');
        const q = quoteByCode.get(c6) || null;
        const symbol = q ? normalizeSymbol(q) : normalizeSymbol({ code: c6, market: m.market });
        const isHolding = Boolean(matchSymbolRecord(holdingsBySymbol, symbol));
        const isWatched = isWatchedSymbol(symbol, watchedSet);
        return {
          symbol,
          name: cleanSecurityName(q?.name || m.name || symbol),
          price: toNum(q?.price),
          changePct: toNum(q?.change_pct),
          change5mPct: toNum(q?.change_5m_pct),
          amount: toNum(q?.amount),
          turnoverPct: toNum(q?.turnover_rate_pct),
          mv: toNum(q?.total_market_cap),
          isHolding,
          isWatched,
          pinRank: isHolding ? 2 : isWatched ? 1 : 0,
        };
      })
      .filter((r) => r.symbol);

    const { key, dir } = drillSort;
    return items.sort((a, b) => {
      // Pin active holdings & watchlist on top, then sort by selected column within each tier
      if (b.pinRank !== a.pinRank) return b.pinRank - a.pinRank;
      return compareNullable(toNum((a as AnyRow)[key]), toNum((b as AnyRow)[key]), dir);
    });
  }, [selectedBoardId, boardMembersById, allQuotes, holdingsBySymbol, watchedSet, drillSort]);

  const drillTitle = useMemo(() => {
    if (selectedBoardName) return selectedBoardName;
    return selectedBoardRow?._name || selectedBoardId;
  }, [selectedBoardName, selectedBoardRow, selectedBoardId]);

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
    const prompt = buildBoardPromptSafe(boardObj, drillMembers, boardLimitUps);
    marketHandoffs.handoffPromptToFinGPT(accountNamespace, prompt);
  }, [selectedBoardRow, drillTitle, selectedBoardId, sectorPeriod, onAskBoardFinGPT, drillMembers, limitUpRows, accountNamespace]);

  const handleBoardLogicIntake = useCallback(() => {
    const topMem = drillMembers
      .slice(0, 6)
      .map((m) => `${m.name}(${m.symbol} ${fmtSignedPct(m.changePct)})`)
      .join('、');
    const summaryParts = [
      `板块：${drillTitle}（${PERIOD_LABELS[sectorPeriod] || sectorPeriod}）`,
      selectedBoardRow?.change_pct != null ? `涨跌幅 ${fmtSignedPct(selectedBoardRow.change_pct)}` : '',
      selectedBoardRow?.main_net != null ? `主力净流 ${fmtMoney(selectedBoardRow.main_net, { signed: true })}` : '',
      selectedBoardRow?._luCount ? `今日涨停 ${selectedBoardRow._luCount} 只` : '',
      topMem ? `核心领涨：${topMem}` : '',
    ].filter(Boolean);
    const payload = {
      title: `${drillTitle} 板块资金与景气拆解`,
      text: summaryParts.join(' · '),
      target_symbol: drillMembers[0]?.symbol || undefined,
      source_label: '市场板块钻取',
      origin_href: globalThis.location?.hash || '#/market?view=sectors',
      target_theme_slug: selectedBoardRow?._themes?.[0]?.slug ? String(selectedBoardRow._themes[0].slug) : undefined,
    };
    if (onSendToLogicIntake) {
      onSendToLogicIntake(payload);
      return;
    }
    marketHandoffs.handoffToLogicIntake(payload);
  }, [drillTitle, sectorPeriod, selectedBoardRow, drillMembers, onSendToLogicIntake]);

  /* ── Shenwan Level-1 (31 industries) derived data ── */
  const swMeta = useMemo<{ available: boolean; asOfDate: string; rows: AnyRow[] }>(() => {
    if (Array.isArray(swIndustries)) {
      return { available: swIndustries.length > 0, asOfDate: '', rows: swIndustries as AnyRow[] };
    }
    if (swIndustries && typeof swIndustries === 'object') {
      const rows: AnyRow[] = Array.isArray(swIndustries.industries) ? (swIndustries.industries as AnyRow[]) : [];
      return {
        available: Boolean(swIndustries.available) && rows.length > 0,
        asOfDate: String(swIndustries.as_of_date || ''),
        rows,
      };
    }
    return { available: false, asOfDate: '', rows: [] };
  }, [swIndustries]);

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

  const secUpCount = flowRows.filter((r) => (toNum(r.change_pct) ?? 0) > 0).length;
  const secDownCount = flowRows.filter((r) => (toNum(r.change_pct) ?? 0) < 0).length;
  const swUpCount = swMeta.rows.filter((r) => (toNum(r[swPeriod]) ?? 0) > 0).length;
  const swDownCount = swMeta.rows.filter((r) => (toNum(r[swPeriod]) ?? 0) < 0).length;
  const cockpitHref = sanitizeHref('#/simulation/cockpit') || '#/simulation/cockpit';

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

      {/* ── Shenwan Level-1 (31 Industries) View ── */}
      {sectorClass === 'sw1' ? (
        swMeta.rows.length ? (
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

            <div className="rwb-mkt-table-wrap" tabIndex={0} role="region" aria-label="申万一级 31 行业周期与拥挤度表" data-mkt-sw-table="">
              <table className="rwb-mkt-table">
                <thead>
                  <tr>
                    <th scope="col">申万行业</th>
                    <th scope="col">趋势 / 周期阶段</th>
                    <SortableTh label="5日" colKey="ret_5d_pct" sortKey={swSort.key} sortDir={swSort.dir} onSort={handleSwSort} />
                    <SortableTh label="20日" colKey="ret_20d_pct" sortKey={swSort.key} sortDir={swSort.dir} onSort={handleSwSort} />
                    <SortableTh label="60日" colKey="ret_60d_pct" sortKey={swSort.key} sortDir={swSort.dir} onSort={handleSwSort} />
                    <SortableTh label="60日回撤" colKey="max_dd_60d_pct" sortKey={swSort.key} sortDir={swSort.dir} onSort={handleSwSort} />
                    <SortableTh label="拥挤度" colKey="crowding_score" sortKey={swSort.key} sortDir={swSort.dir} onSort={handleSwSort} />
                    <SortableTh label="趋势分" colKey="trend_score" sortKey={swSort.key} sortDir={swSort.dir} onSort={handleSwSort} />
                    <SortableTh label="策略评分" colKey="composite_score" sortKey={swSort.key} sortDir={swSort.dir} onSort={handleSwSort} />
                  </tr>
                </thead>
                <tbody>
                  {swSortedRows.map((r) => {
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
                      <tr key={r.symbol || r.name}>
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
                  })}
                </tbody>
              </table>
            </div>
          </>
        ) : swIndustriesLoading || loading ? (
          <HubSkeleton kind="rows" count={8} />
        ) : (
          <div className="rwb-mkt-empty" data-mkt-sw-empty="">
            <span>PIT 行业湖未挂载或暂无申万一级 31 行业数据</span>
            <a className="rwb-mkt-sec-link" href={cockpitHref}>
              前往策略驾驶舱 →
            </a>
            <button type="button" className="rwb-mkt-empty-btn" onClick={onRefresh}>
              重试
            </button>
          </div>
        )
      ) : (
        /* ── EastMoney Industry / Concept Heatmap + Drill-down + Table ── */
        <>
          {treemapRects.length ? (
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
          ) : loading ? (
            <HubSkeleton kind="chart" />
          ) : (
            <EmptyAction text="暂无板块热力数据" onAction={onRefresh} />
          )}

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
              ) : (
                <div className="rwb-mkt-table-wrap" tabIndex={0} role="region" aria-label="板块成分股表">
                  <table className="rwb-mkt-table">
                    <thead>
                      <tr>
                        <th scope="col">标的</th>
                        <SortableTh label="现价" colKey="price" sortKey={drillSort.key} sortDir={drillSort.dir} onSort={handleDrillSort} />
                        <SortableTh label="涨幅" colKey="changePct" sortKey={drillSort.key} sortDir={drillSort.dir} onSort={handleDrillSort} />
                        <SortableTh label="5分钟" colKey="change5mPct" sortKey={drillSort.key} sortDir={drillSort.dir} onSort={handleDrillSort} />
                        <SortableTh label="成交额" colKey="amount" sortKey={drillSort.key} sortDir={drillSort.dir} onSort={handleDrillSort} />
                        <SortableTh label="换手" colKey="turnoverPct" sortKey={drillSort.key} sortDir={drillSort.dir} onSort={handleDrillSort} />
                        <SortableTh label="总市值" colKey="mv" sortKey={drillSort.key} sortDir={drillSort.dir} onSort={handleDrillSort} />
                      </tr>
                    </thead>
                    <tbody>
                      {drillMembers.slice(0, 60).map((m) => (
                        <tr key={m.symbol} className={previewSymbol === m.symbol ? 'is-selected' : undefined}>
                          <td>
                            <span className="rwb-mkt-cell-ops">
                              <WatchlistStarBtn symbol={m.symbol} name={m.name} watchedSet={watchedSet} onToggle={onToggleWatchlist} />
                              <button type="button" className="rwb-mkt-stock-btn" onClick={() => onOpenPreview(m.symbol, m.name, drillSiblings)}>
                                <strong>{m.name}</strong>
                                {m.isHolding ? <HoldingBadge /> : null}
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
                      ))}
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
                    <SortableTh label="涨幅" colKey="change_pct" sortKey={flowSort.key} sortDir={flowSort.dir} onSort={handleFlowSort} />
                    <SortableTh label="主力净流" colKey="main_net" sortKey={flowSort.key} sortDir={flowSort.dir} onSort={handleFlowSort} />
                    <SortableTh label="净占比" colKey="main_ratio_pct" sortKey={flowSort.key} sortDir={flowSort.dir} onSort={handleFlowSort} />
                    <SortableTh label="涨停" colKey="luCount" sortKey={flowSort.key} sortDir={flowSort.dir} onSort={handleFlowSort} />
                    <th scope="col">领涨龙头</th>
                    <SortableTh label="超大单" colKey="super_net" sortKey={flowSort.key} sortDir={flowSort.dir} onSort={handleFlowSort} />
                    <SortableTh label="大单" colKey="large_net" sortKey={flowSort.key} sortDir={flowSort.dir} onSort={handleFlowSort} />
                  </tr>
                </thead>
                <tbody>
                  {sortedFlows.slice(0, 40).map((r) => {
                    const firstTheme = r._themes?.[0] || null;
                    const themeHref = firstTheme?.slug
                      ? sanitizeHref(`#/frameworks/themes?theme=${encodeURIComponent(String(firstTheme.slug))}`) || '#/frameworks/themes'
                      : '#/frameworks/themes';
                    const leader = r._leader;
                    return (
                      <tr key={r._bid || r._name} className={selectedBoardId && selectedBoardId === r._bid ? 'is-selected' : undefined}>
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
                  })}
                </tbody>
              </table>
            </div>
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

export interface MarketSectorsViewProps {
  limitUpRows: AnyRow[];
  brokenLimitRows?: AnyRow[];
  limitDownRows?: AnyRow[];
  prevLimitUpRows?: AnyRow[];
  dailyBillboardRows?: AnyRow[];
  limitUpDate: string;
  sentimentDate?: string;
  sentimentLoading?: boolean;
  swIndustries?: PitCockpitIndustriesData | AnyRow[] | null;
  swIndustriesLoading?: boolean;
  logicThemes?: AnyRow[];
  accountNamespace?: string;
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
  onAskBoardFinGPT?: (board: AnyRow, members?: AnyRow[]) => void;
  onSendToLogicIntake?: (payload: {
    title: string;
    text: string;
    target_symbol?: string;
    source_label?: string;
    origin_href?: string;
    evidence_tier?: 'L0' | 'L1' | 'L2';
    doc_date?: string;
    target_theme_slug?: string;
  }) => void;
  onToggleWatchlist: (symbol: string, name: string) => void;
  onOpenPreview: (symbol: string, name: string, siblings: Array<{ symbol: string; name: string }>) => void;
  onRefresh: () => void;
}

export const MarketSectorsView = memo(function MarketSectorsView(props: MarketSectorsViewProps) {
  return (
    <>
      <LimitUpSentimentCard
        limitUpRows={props.limitUpRows}
        brokenLimitRows={props.brokenLimitRows}
        limitDownRows={props.limitDownRows}
        prevLimitUpRows={props.prevLimitUpRows}
        dailyBillboardRows={props.dailyBillboardRows}
        limitUpDate={props.limitUpDate}
        sentimentDate={props.sentimentDate}
        holdingsBySymbol={props.holdingsBySymbol}
        watchedSet={props.watchedSet}
        previewSymbol={props.previewSymbol}
        loading={props.loading}
        sentimentLoading={props.sentimentLoading}
        onToggleWatchlist={props.onToggleWatchlist}
        onOpenPreview={props.onOpenPreview}
        onRefresh={props.onRefresh}
      />
      <SectorHeatmapCard
        limitUpRows={props.limitUpRows}
        sectorKind={props.sectorKind}
        sectorPeriod={props.sectorPeriod}
        sectorFlowsByKey={props.sectorFlowsByKey}
        industryFlows={props.industryFlows}
        selectedBoardId={props.selectedBoardId}
        selectedBoardName={props.selectedBoardName}
        boardMembersById={props.boardMembersById}
        boardMembersLoading={props.boardMembersLoading}
        swIndustries={props.swIndustries}
        swIndustriesLoading={props.swIndustriesLoading}
        logicThemes={props.logicThemes}
        accountNamespace={props.accountNamespace}
        allQuotes={props.allQuotes}
        holdingsBySymbol={props.holdingsBySymbol}
        watchedSet={props.watchedSet}
        previewSymbol={props.previewSymbol}
        loading={props.loading}
        onSelectSectorKind={props.onSelectSectorKind}
        onSelectSectorPeriod={props.onSelectSectorPeriod}
        onSelectBoard={props.onSelectBoard}
        onCloseBoard={props.onCloseBoard}
        onAskBoardFinGPT={props.onAskBoardFinGPT}
        onSendToLogicIntake={props.onSendToLogicIntake}
        onToggleWatchlist={props.onToggleWatchlist}
        onOpenPreview={props.onOpenPreview}
        onRefresh={props.onRefresh}
      />
    </>
  );
});
