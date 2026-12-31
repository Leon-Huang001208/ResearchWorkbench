import * as marketHandoffs from '../market-handoffs';
import * as marketMetrics from '../market-metrics';
import {
  AnyRow,
  PERIOD_LABELS,
  cleanSecurityName,
  extractCode6,
  fmtMoney,
  fmtSignedPct,
  matchSymbolRecord,
  normalizeSymbol,
  toNum,
} from '../market-metrics';
import { isWatchedSymbol } from '../market_dashboard_parts/MarketPrimitives';
import type { PitCockpitIndustriesData } from '../workspace-types';

export type SentimentPoolId = 'limit_up' | 'broken' | 'limit_down' | 'prev_limit_up' | 'billboard';
export type SectorClassKind = 'industry' | 'concept' | 'sw1';
export type SortDir = 'desc' | 'asc';

export interface SentimentPromotionRate {
  label: string;
  fromStreak: number;
  promoted: number;
  prevTotal: number;
  ratePct: number | null;
}

export interface IndustryLeaderStat {
  count: number;
  leader: {
    symbol: string;
    name: string;
    streak: number;
    changePct: number | null;
  } | null;
}

export interface SentimentSummary {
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

export interface EnrichedFlowRow extends AnyRow {
  _bid: string;
  _name: string;
  _luCount: number;
  _leader: IndustryLeaderStat['leader'];
  _themes: AnyRow[];
}

export interface DrillMemberRow {
  symbol: string;
  name: string;
  price: number | null;
  changePct: number | null;
  change5mPct: number | null;
  amount: number | null;
  turnoverPct: number | null;
  mv: number | null;
  isHolding: boolean;
  isWatched: boolean;
  pinRank: number;
}

export interface SwMeta {
  available: boolean;
  asOfDate: string;
  rows: AnyRow[];
}

export interface SortableThProps {
  label: string;
  colKey: string;
  sortKey: string;
  sortDir: SortDir;
  align?: 'left' | 'right';
  tooltip?: string;
  onSort: (colKey: string) => void;
}

export const SW_PERIOD_LABELS: Record<'ret_5d_pct' | 'ret_20d_pct' | 'ret_60d_pct', string> = {
  ret_5d_pct: '5日',
  ret_20d_pct: '20日',
  ret_60d_pct: '60日',
};

export const EMPTY_POOL_MESSAGE: Record<SentimentPoolId, string> = {
  limit_up: '暂无今日涨停股记录',
  broken: '暂无今日炸板股记录',
  limit_down: '暂无今日跌停股记录',
  prev_limit_up: '暂无昨日涨停表现数据',
  billboard: '暂无当日龙虎榜明细记录',
};

export function computeSentimentSummarySafe(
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

export function matchLogicThemesForSectorSafe(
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

export function buildBoardPromptSafe(board: AnyRow, members: AnyRow[], limitUps: AnyRow[]): string {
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

export function lookupIndustryStat(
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

export function compareNullable(a: number | null, b: number | null, dir: SortDir): number {
  if (a === null && b === null) return 0;
  if (a === null) return 1;
  if (b === null) return -1;
  return dir === 'asc' ? a - b : b - a;
}

export function filterAndSortSentimentRows(params: {
  rows: AnyRow[];
  activePool: SentimentPoolId;
  selectedInd: string;
  selectedStreak: number | null;
  nonOneWord: boolean;
  brokenOnly: boolean;
  excludeSt: boolean;
  focusOnly: boolean;
  holdingsBySymbol?: Record<string, AnyRow> | null;
  watchedSet: Set<string> | null | undefined;
  qLower: string;
  sortState: { key: string; dir: SortDir };
}): AnyRow[] {
  const {
    rows,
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
  } = params;

  const list = rows.filter((r) => {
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
    return compareNullable(toNum(a[key]), toNum(b[key]), dir);
  });
}

export function buildDrillMembers(params: {
  selectedBoardId: string;
  boardMembersById: Record<string, AnyRow[]>;
  allQuotes: AnyRow[];
  holdingsBySymbol?: Record<string, AnyRow> | null;
  watchedSet: Set<string> | null | undefined;
  drillSort: { key: string; dir: SortDir };
}): DrillMemberRow[] {
  const { selectedBoardId, boardMembersById, allQuotes, holdingsBySymbol, watchedSet, drillSort } = params;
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
    if (b.pinRank !== a.pinRank) return b.pinRank - a.pinRank;
    return compareNullable(toNum((a as AnyRow)[key]), toNum((b as AnyRow)[key]), dir);
  });
}

export function buildSwMeta(swIndustries?: PitCockpitIndustriesData | AnyRow[] | null): SwMeta {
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
}

export interface BoardLogicIntakePayload {
  title: string;
  text: string;
  target_symbol?: string;
  source_label?: string;
  origin_href?: string;
  evidence_tier?: 'L0' | 'L1' | 'L2';
  doc_date?: string;
  target_theme_slug?: string;
}

export interface LimitUpSentimentCardProps {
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
}

export interface SectorHeatmapCardProps {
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
  onSendToLogicIntake?: (payload: BoardLogicIntakePayload) => void;
  onToggleWatchlist: (symbol: string, name: string) => void;
  onOpenPreview: (symbol: string, name: string, siblings: Array<{ symbol: string; name: string }>) => void;
  onRefresh: () => void;
}

export interface MarketSectorsViewProps extends LimitUpSentimentCardProps, SectorHeatmapCardProps {}

export function computeLadderTiers(limitUpRows: AnyRow[]): Array<[number, AnyRow[]]> {
  const groups = new Map<number, AnyRow[]>();
  for (const r of limitUpRows) {
    const k = Math.max(1, Number(r?.streak) || 1);
    if (!groups.has(k)) groups.set(k, []);
    groups.get(k)!.push(r);
  }
  return [...groups.entries()].sort((a, b) => b[0] - a[0]).slice(0, 6);
}

export function computeTopIndustryChips(
  activePool: SentimentPoolId,
  rows: AnyRow[],
): Array<[string, number]> {
  if (activePool === 'billboard') return [];
  const counts = new Map<string, number>();
  for (const r of rows) {
    const ind = String(r?.industry || '').trim();
    if (!ind) continue;
    counts.set(ind, (counts.get(ind) || 0) + 1);
  }
  return [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 10);
}

export function buildEnrichedFlows(params: {
  flowRows: AnyRow[];
  industryLimitUpStats: Record<string, IndustryLeaderStat>;
  boardMembersById: Record<string, AnyRow[]>;
  logicThemes: AnyRow[];
}): EnrichedFlowRow[] {
  const { flowRows, industryLimitUpStats, boardMembersById, logicThemes } = params;
  return flowRows.map((r) => {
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
  });
}

export function buildBoardLogicIntakePayload(params: {
  drillTitle: string;
  sectorPeriod: 'today' | '5d' | '10d';
  selectedBoardRow: EnrichedFlowRow | null;
  drillMembers: DrillMemberRow[];
}): BoardLogicIntakePayload {
  const { drillTitle, sectorPeriod, selectedBoardRow, drillMembers } = params;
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
  return {
    title: `${drillTitle} 板块资金与景气拆解`,
    text: summaryParts.join(' · '),
    target_symbol: drillMembers[0]?.symbol || undefined,
    source_label: '市场板块钻取',
    origin_href: globalThis.location?.hash || '#/market?view=sectors',
    target_theme_slug: selectedBoardRow?._themes?.[0]?.slug ? String(selectedBoardRow._themes[0].slug) : undefined,
  };
}
