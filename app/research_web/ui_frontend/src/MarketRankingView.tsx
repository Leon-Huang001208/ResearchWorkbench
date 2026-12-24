import React, { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { TightSelect } from './components';
import { ShellIcon } from './icons';
import {
  CompactStatus,
  EmptyAction,
  HoldingBadge,
  HubSkeleton,
  WatchlistStarBtn,
  isWatchedSymbol,
} from './MarketDashboardView';
import { SortableTh } from './MarketSectorsView';
import * as marketMetrics from './market-metrics';
import {
  AnyRow,
  SCOPE_OPTIONS,
  assetHref,
  cleanSecurityName,
  computeRankingPanels,
  computeSquarifiedTreemap,
  filterQuotesByScope,
  fmtMoney,
  fmtPrice,
  fmtSignedPct,
  heatBucket,
  isStName,
  matchSymbolRecord,
  normalizeSymbol,
  toNum,
  toneOf,
} from './market-metrics';
import type { MarketHubProps } from './workspace-types';

type SortDir = 'desc' | 'asc';
type OverseasMarket = 'hk' | 'us';

const MIN_AMOUNT_OPTIONS: ReadonlyArray<readonly [string, string]> = [
  ['0', '不限'],
  ['100000000', '≥1亿'],
  ['500000000', '≥5亿'],
];

const A_SHARE_SCOPE_OPTIONS: ReadonlyArray<readonly [string, string]> = SCOPE_OPTIONS.map(
  (opt) => [opt.id, opt.label] as const,
);

const FALLBACK_HK_POOL: ReadonlyArray<{ symbol: string; name: string; sector: string }> = [
  { symbol: '00700.HK', name: '腾讯控股', sector: '科技互联网' },
  { symbol: '09988.HK', name: '阿里巴巴-W', sector: '科技互联网' },
  { symbol: '03690.HK', name: '美团-W', sector: '科技互联网' },
  { symbol: '01810.HK', name: '小米集团-W', sector: '科技硬件' },
  { symbol: '00981.HK', name: '中芯国际', sector: '半导体' },
  { symbol: '00941.HK', name: '中国移动', sector: '高股息红利' },
  { symbol: '00883.HK', name: '中国海洋石油', sector: '高股息红利' },
  { symbol: '00005.HK', name: '汇丰控股', sector: '金融' },
];

const FALLBACK_US_POOL: ReadonlyArray<{ symbol: string; name: string; sector: string }> = [
  { symbol: 'NVDA', name: '英伟达', sector: '半导体' },
  { symbol: 'AAPL', name: '苹果', sector: '科技巨头' },
  { symbol: 'MSFT', name: '微软', sector: '科技巨头' },
  { symbol: 'GOOGL', name: '谷歌-A', sector: '科技巨头' },
  { symbol: 'AMZN', name: '亚马逊', sector: '科技巨头' },
  { symbol: 'META', name: 'Meta', sector: '科技巨头' },
  { symbol: 'TSLA', name: '特斯拉', sector: '新能源车' },
  { symbol: 'BABA', name: '阿里巴巴', sector: '中概' },
];

function getFeaturedPool(market: OverseasMarket): ReadonlyArray<{ symbol: string; name: string; sector: string }> {
  const m = marketMetrics as AnyRow;
  if (market === 'hk' && Array.isArray(m.HK_FEATURED_POOL) && m.HK_FEATURED_POOL.length) {
    return m.HK_FEATURED_POOL;
  }
  if (market === 'us' && Array.isArray(m.US_FEATURED_POOL) && m.US_FEATURED_POOL.length) {
    return m.US_FEATURED_POOL;
  }
  return market === 'hk' ? FALLBACK_HK_POOL : FALLBACK_US_POOL;
}

function isNewListing(row: AnyRow, daysThreshold = 60): boolean {
  const raw = String(row?.listing_date || row?.list_date || '').trim();
  if (!raw) return false;
  const iso = /^\d{8}$/.test(raw) ? `${raw.slice(0, 4)}-${raw.slice(4, 6)}-${raw.slice(6, 8)}` : raw.slice(0, 10);
  const ts = Date.parse(iso);
  if (!Number.isFinite(ts)) return false;
  return (Date.now() - ts) / 86400000 < daysThreshold;
}

function filterRankingQuotesSafe(
  quoteRows: AnyRow[],
  opts: {
    scope: string;
    excludeSt: boolean;
    excludeNew: boolean;
    minAmount: number;
    holdingsBySymbol?: Record<string, AnyRow> | null;
    watchedSet?: Set<string> | null;
    focusOnly: boolean;
  },
): AnyRow[] {
  const controllerFn = (marketMetrics as AnyRow).filterRankingQuotes;
  if (typeof controllerFn === 'function') {
    return controllerFn(quoteRows, opts) as AnyRow[];
  }
  const scoped = filterQuotesByScope(quoteRows, opts.scope);
  return scoped.filter((r) => {
    if (!r || typeof r !== 'object') return false;
    if (opts.excludeSt && isStName(r.name || '')) return false;
    if (opts.excludeNew && isNewListing(r, 60)) return false;
    if (opts.minAmount > 0 && (toNum(r.amount) ?? 0) < opts.minAmount) return false;
    if (opts.focusOnly) {
      const sym = normalizeSymbol(r);
      const held = Boolean(matchSymbolRecord(opts.holdingsBySymbol, sym));
      const watched = isWatchedSymbol(sym, opts.watchedSet);
      if (!held && !watched) return false;
    }
    return true;
  });
}

function compareNullable(a: number | null, b: number | null, dir: SortDir): number {
  if (a === null && b === null) return 0;
  if (a === null) return 1;
  if (b === null) return -1;
  return dir === 'asc' ? a - b : b - a;
}

export interface MarketRankingViewProps {
  allQuotes: AnyRow[];
  limitUpRows: AnyRow[];
  holdingsBySymbol?: Record<string, AnyRow> | null;
  watchedSet: Set<string> | null | undefined;
  previewSymbol: string;
  loading: boolean;
  livePollingActive: boolean;
  lastUpdatedAt: string;
  previousSessionDate?: string;
  overseasQuotesByMarket?: Partial<Record<OverseasMarket, AnyRow[]>>;
  overseasLoadingByMarket?: Partial<Record<OverseasMarket, boolean>>;
  onLoadOverseasFeatured?: (market: OverseasMarket, refresh?: boolean) => Promise<void> | void;
  onOpenDetail?: MarketHubProps['onOpenDetail'];
  onToggleWatchlist: (symbol: string, name: string) => void;
  onOpenPreview: (symbol: string, name: string, siblings: Array<{ symbol: string; name: string }>) => void;
  onRefresh: () => void;
  onOpenRecap: () => void;
  onOpenBriefPush?: () => void;
}

export const MarketRankingView = memo(function MarketRankingView({
  allQuotes,
  holdingsBySymbol,
  watchedSet,
  previewSymbol,
  loading,
  livePollingActive,
  lastUpdatedAt,
  previousSessionDate,
  overseasQuotesByMarket,
  overseasLoadingByMarket,
  onLoadOverseasFeatured,
  onOpenDetail,
  onToggleWatchlist,
  onOpenPreview,
  onRefresh,
  onOpenRecap,
  onOpenBriefPush,
}: MarketRankingViewProps) {
  const [mode, setMode] = useState<'grid' | 'heatmap'>('grid');
  const [scope, setScope] = useState<string>('all');
  const [lastAShareScope, setLastAShareScope] = useState<string>('all');
  const [excludeSt, setExcludeSt] = useState(true);
  const [excludeNew, setExcludeNew] = useState(false);
  const [focusOnly, setFocusOnly] = useState(false);
  const [minAmountStr, setMinAmountStr] = useState('0');
  const [filterOpen, setFilterOpen] = useState(false);
  const filterWrapRef = useRef<HTMLDivElement | null>(null);
  const [expandId, setExpandId] = useState('');
  const [expandSort, setExpandSort] = useState<{ key: string; dir: SortDir } | null>(null);
  const [sizeBy, setSizeBy] = useState<'total_market_cap' | 'amount'>('total_market_cap');
  const [colorBy, setColorBy] = useState<'change_pct' | 'change_5m_pct' | 'change_60d_pct'>('change_pct');
  const [limit, setLimit] = useState<40 | 80 | 120>(80);

  // Instant code/name search dropdown state
  const [searchQuery, setSearchQuery] = useState('');
  const [searchOpen, setSearchOpen] = useState(false);
  const searchWrapRef = useRef<HTMLDivElement | null>(null);

  // Overseas featured state
  const [overseasMode, setOverseasMode] = useState<'table' | 'heatmap'>('table');
  const [overseasSector, setOverseasSector] = useState('');
  const [overseasSort, setOverseasSort] = useState<{ key: string; dir: SortDir }>({ key: 'changePct', dir: 'desc' });

  const isOverseas = scope === 'hk' || scope === 'us';
  const overseasMarket: OverseasMarket | null = isOverseas ? (scope as OverseasMarket) : null;
  const minAmount = Number(minAmountStr) || 0;

  useEffect(() => {
    if (!overseasMarket || !onLoadOverseasFeatured) return;
    const cached = overseasQuotesByMarket?.[overseasMarket];
    const busy = Boolean(overseasLoadingByMarket?.[overseasMarket]);
    if ((!Array.isArray(cached) || !cached.length) && !busy) {
      onLoadOverseasFeatured(overseasMarket, false);
    }
  }, [overseasMarket, onLoadOverseasFeatured, overseasQuotesByMarket, overseasLoadingByMarket]);

  useEffect(() => {
    setExpandSort(null);
  }, [expandId]);

  useEffect(() => {
    setOverseasSector('');
  }, [overseasMarket]);

  useEffect(() => {
    if (!searchOpen) return;
    const onOutside = (ev: MouseEvent) => {
      if (searchWrapRef.current && !searchWrapRef.current.contains(ev.target as Node)) {
        setSearchOpen(false);
      }
    };
    document.addEventListener('mousedown', onOutside);
    return () => document.removeEventListener('mousedown', onOutside);
  }, [searchOpen]);

  useEffect(() => {
    if (!filterOpen) return;
    const onOutside = (ev: MouseEvent) => {
      if (filterWrapRef.current && !filterWrapRef.current.contains(ev.target as Node)) {
        setFilterOpen(false);
      }
    };
    const onKey = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') setFilterOpen(false);
    };
    document.addEventListener('mousedown', onOutside);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onOutside);
      document.removeEventListener('keydown', onKey);
    };
  }, [filterOpen]);

  const handleScopeChange = useCallback((nextScope: string) => {
    setScope(nextScope);
    if (nextScope !== 'hk' && nextScope !== 'us') {
      setLastAShareScope(nextScope);
    } else {
      setFilterOpen(false);
    }
    setExpandId('');
    setExpandSort(null);
  }, []);

  const activeFilterCount = (excludeSt ? 1 : 0) + (excludeNew ? 1 : 0) + (minAmount > 0 ? 1 : 0);
  const hasNonDefaultFilters = !excludeSt || excludeNew || minAmount > 0;

  const handleExpandSort = useCallback((colKey: string) => {
    setExpandSort((prev) =>
      prev && prev.key === colKey
        ? { key: colKey, dir: prev.dir === 'desc' ? 'asc' : 'desc' }
        : { key: colKey, dir: 'desc' },
    );
  }, []);

  const handleOverseasSort = useCallback((colKey: string) => {
    setOverseasSort((prev) =>
      prev.key === colKey ? { key: colKey, dir: prev.dir === 'desc' ? 'asc' : 'desc' } : { key: colKey, dir: 'desc' },
    );
  }, []);

  /* ── Filtered A-share quotes ── */
  const filteredAShareQuotes = useMemo(() => {
    if (isOverseas || !allQuotes.length) return [];
    return filterRankingQuotesSafe(allQuotes, {
      scope,
      excludeSt,
      excludeNew,
      minAmount,
      holdingsBySymbol,
      watchedSet,
      focusOnly,
    });
  }, [isOverseas, allQuotes, scope, excludeSt, excludeNew, minAmount, holdingsBySymbol, watchedSet, focusOnly]);

  const panels10 = useMemo(
    () =>
      !isOverseas && mode === 'grid' && !expandId && filteredAShareQuotes.length
        ? computeRankingPanels(filteredAShareQuotes, { scope: 'all', excludeSt: false, limit: 10 })
        : [],
    [isOverseas, filteredAShareQuotes, mode, expandId],
  );

  const expandedPanel = useMemo(() => {
    if (isOverseas || mode !== 'grid' || !expandId || !filteredAShareQuotes.length) return null;
    const panels50 = computeRankingPanels(filteredAShareQuotes, { scope: 'all', excludeSt: false, limit: 50 });
    return panels50.find((p) => p.id === expandId) || panels50[0] || null;
  }, [isOverseas, filteredAShareQuotes, mode, expandId]);

  const sortedExpandedRows = useMemo(() => {
    if (!expandedPanel) return [];
    if (!expandSort) return expandedPanel.rows;
    const { key, dir } = expandSort;
    return [...expandedPanel.rows].sort((a, b) => compareNullable(toNum((a as AnyRow)[key]), toNum((b as AnyRow)[key]), dir));
  }, [expandedPanel, expandSort]);

  const stockTreemapRects = useMemo(() => {
    if (isOverseas || mode !== 'heatmap' || !filteredAShareQuotes.length) return [];
    const items = filteredAShareQuotes
      .filter((r) => {
        if (!r || typeof r !== 'object') return false;
        const st = String(r.trade_status || '').toLowerCase();
        if (st === 'suspended' || st === 'unlisted' || st === 'delisted') return false;
        const w = toNum(r[sizeBy]);
        if (w === null || w <= 0) return false;
        return toNum(r[colorBy]) !== null;
      })
      .map((r) => ({
        symbol: normalizeSymbol(r),
        name: cleanSecurityName(r.name || r.asset || ''),
        price: toNum(r.price),
        metric: toNum(r[colorBy]),
        amount: toNum(r.amount),
        mv: toNum(r.total_market_cap),
        weight: toNum(r[sizeBy]) || 0,
      }))
      .sort((a, b) => b.weight - a.weight)
      .slice(0, limit);
    const vw = 340;
    const vh = 160;
    return computeSquarifiedTreemap(items, vw, vh).map((r) => ({
      ...r,
      xp: (r.x / vw) * 100,
      yp: (r.y / vh) * 100,
      wp: (r.w / vw) * 100,
      hp: (r.h / vh) * 100,
    }));
  }, [isOverseas, filteredAShareQuotes, mode, sizeBy, colorBy, limit]);

  const heatmapSiblings = useMemo(
    () => stockTreemapRects.map((r) => ({ symbol: r.symbol, name: r.name })),
    [stockTreemapRects],
  );
  const maxAbs = colorBy === 'change_60d_pct' ? 60 : colorBy === 'change_5m_pct' ? 3 : 8;

  /* ── Overseas Featured (HK / US) derived rows & treemap ── */
  const overseasMergedRows = useMemo(() => {
    if (!overseasMarket) return [];
    const pool = getFeaturedPool(overseasMarket);
    const poolBySym = new Map<string, { symbol: string; name: string; sector: string }>();
    for (const item of pool) {
      const upper = item.symbol.toUpperCase();
      poolBySym.set(upper, item);
      if (upper.endsWith('.US')) {
        poolBySym.set(upper.slice(0, -3), item);
      } else if (overseasMarket === 'us' && !upper.includes('.')) {
        poolBySym.set(`${upper}.US`, item);
      }
    }
    const rawQuotes = Array.isArray(overseasQuotesByMarket?.[overseasMarket])
      ? overseasQuotesByMarket![overseasMarket]!
      : [];
    return rawQuotes
      .map((q) => {
        const rawSym = String(q?.symbol || q?.asset || q?.code || '').trim().toUpperCase();
        if (!rawSym) return null;
        const strippedUs = rawSym.endsWith('.US') ? rawSym.slice(0, -3) : rawSym;
        const meta = poolBySym.get(rawSym) || poolBySym.get(strippedUs);
        return {
          symbol: rawSym,
          name: cleanSecurityName(q?.name || meta?.name || rawSym),
          sector: String(q?.sector || meta?.sector || '其他'),
          price: toNum(q?.price ?? q?.close),
          changePct: toNum(q?.change_pct ?? q?.changePct),
          change5mPct: toNum(q?.change_5m_pct ?? q?.change5mPct),
          amount: toNum(q?.amount),
          marketCap: toNum(q?.total_market_cap ?? q?.market_cap ?? q?.marketCap),
          currency: String(q?.currency || (overseasMarket === 'hk' ? 'HKD' : 'USD')),
        };
      })
      .filter((x): x is NonNullable<typeof x> => Boolean(x));
  }, [overseasMarket, overseasQuotesByMarket]);

  const overseasSectors = useMemo(() => {
    const counts = new Map<string, number>();
    for (const r of overseasMergedRows) {
      counts.set(r.sector, (counts.get(r.sector) || 0) + 1);
    }
    return [...counts.entries()].sort((a, b) => b[1] - a[1]);
  }, [overseasMergedRows]);

  const overseasFilteredSorted = useMemo(() => {
    const filtered = overseasSector
      ? overseasMergedRows.filter((r) => r.sector === overseasSector)
      : overseasMergedRows;
    const { key, dir } = overseasSort;
    return [...filtered].sort((a, b) => compareNullable(toNum((a as AnyRow)[key]), toNum((b as AnyRow)[key]), dir));
  }, [overseasMergedRows, overseasSector, overseasSort]);

  const overseasTreemapRects = useMemo(() => {
    if (!isOverseas || overseasMode !== 'heatmap' || !overseasFilteredSorted.length) return [];
    const weighted = overseasFilteredSorted.map((r) => ({
      ...r,
      weight: Math.max(1, r.marketCap || r.amount || 1),
    }));
    const vw = 340;
    const vh = 155;
    return computeSquarifiedTreemap(weighted, vw, vh).map((r) => ({
      ...r,
      xp: (r.x / vw) * 100,
      yp: (r.y / vh) * 100,
      wp: (r.w / vw) * 100,
      hp: (r.h / vh) * 100,
    }));
  }, [isOverseas, overseasMode, overseasFilteredSorted]);

  const overseasSiblings = useMemo(
    () => overseasFilteredSorted.map((r) => ({ symbol: r.symbol, name: r.name })),
    [overseasFilteredSorted],
  );

  /* ── Instant Code / Name Quick Search Matches ── */
  const quickSearchMatches = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return [];
    const source = isOverseas
      ? overseasMergedRows.map((r) => ({
          symbol: r.symbol,
          name: r.name,
          price: r.price,
          changePct: r.changePct,
          sub: r.sector,
        }))
      : allQuotes.map((r) => ({
          symbol: normalizeSymbol(r),
          name: cleanSecurityName(r?.name || r?.symbol || ''),
          price: toNum(r?.price),
          changePct: toNum(r?.change_pct),
          sub: fmtMoney(r?.amount),
        }));
    const hits: Array<{ symbol: string; name: string; price: number | null; changePct: number | null; sub: string; score: number }> = [];
    for (const item of source) {
      if (!item.symbol) continue;
      const symLow = item.symbol.toLowerCase();
      const nameLow = item.name.toLowerCase();
      let score = 0;
      if (symLow.startsWith(q) || nameLow.startsWith(q)) score = 2;
      else if (symLow.includes(q) || nameLow.includes(q)) score = 1;
      if (score > 0) hits.push({ ...item, score });
    }
    return hits.sort((a, b) => b.score - a.score || (b.changePct ?? -999) - (a.changePct ?? -999)).slice(0, 8);
  }, [searchQuery, isOverseas, overseasMergedRows, allQuotes]);

  const handleSelectSearchHit = useCallback(
    (hit: { symbol: string; name: string }) => {
      onOpenPreview(
        hit.symbol,
        hit.name,
        quickSearchMatches.map((m) => ({ symbol: m.symbol, name: m.name })),
      );
      setSearchOpen(false);
    },
    [onOpenPreview, quickSearchMatches],
  );

  const handleToolbarRefresh = useCallback(() => {
    if (overseasMarket && onLoadOverseasFeatured) {
      onLoadOverseasFeatured(overseasMarket, true);
      return;
    }
    onRefresh();
  }, [overseasMarket, onLoadOverseasFeatured, onRefresh]);

  const overseasLoading = overseasMarket ? Boolean(overseasLoadingByMarket?.[overseasMarket]) : false;

  return (
    <section className="rwb-mkt-card is-ranking-shell">
      <div className="rwb-mkt-rank-toolbar is-sticky-bar">
        <div className="rwb-mkt-rank-tb-left">
          <div className="rwb-mkt-scope-bar" role="tablist" aria-label="市场切换">
            <button
              type="button"
              role="tab"
              aria-selected={!isOverseas}
              className={`rwb-mkt-scope-btn${!isOverseas ? ' is-active' : ''}`}
              data-mkt-ranking-market="cn"
              data-mkt-ranking-scope={isOverseas ? lastAShareScope : scope}
              onClick={() => handleScopeChange(lastAShareScope)}
            >
              A股
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={scope === 'hk'}
              className={`rwb-mkt-scope-btn${scope === 'hk' ? ' is-active' : ''}`}
              data-mkt-ranking-scope="hk"
              onClick={() => handleScopeChange('hk')}
            >
              港股精选
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={scope === 'us'}
              className={`rwb-mkt-scope-btn${scope === 'us' ? ' is-active' : ''}`}
              data-mkt-ranking-scope="us"
              onClick={() => handleScopeChange('us')}
            >
              美股精选
            </button>
          </div>
          {!isOverseas ? (
            <>
              <span className="rwb-mkt-vsep" aria-hidden="true" />
              <TightSelect
                label="A股板块范围"
                value={scope}
                options={A_SHARE_SCOPE_OPTIONS}
                className="rwb-mkt-scope-tight-select"
                selectDataAttr={{ 'data-mkt-ranking-scope-select': scope }}
                onChange={handleScopeChange}
              />
            </>
          ) : null}
        </div>

        <div className="rwb-mkt-controls">
          {/* Instant code / name search jump to preview drawer */}
          <div ref={searchWrapRef} className={`rwb-search-box rwb-mkt-rank-search-wrap${searchQuery ? ' has-value' : ''}`}>
            <input
              type="search"
              className="rwb-mkt-search rwb-mkt-rank-search"
              data-mkt-ranking-search=""
              value={searchQuery}
              placeholder="搜代码/名称…"
              aria-label="快速检索标的"
              onFocus={() => setSearchOpen(true)}
              onChange={(ev) => {
                setSearchQuery(ev.target.value);
                setSearchOpen(true);
              }}
              onKeyDown={(ev) => {
                if (ev.key === 'Escape') {
                  ev.preventDefault();
                  setSearchQuery('');
                  setSearchOpen(false);
                } else if (ev.key === 'Enter' && quickSearchMatches.length > 0) {
                  ev.preventDefault();
                  handleSelectSearchHit(quickSearchMatches[0]);
                }
              }}
            />
            {searchOpen && searchQuery.trim() ? (
              <div className="rwb-mkt-rank-search-pop" role="listbox" aria-label="快速定位结果" data-mkt-ranking-search-results="">
                {quickSearchMatches.length ? (
                  quickSearchMatches.map((hit) => {
                    const held = Boolean(matchSymbolRecord(holdingsBySymbol, hit.symbol));
                    return (
                      <button
                        key={hit.symbol}
                        type="button"
                        role="option"
                        className="rwb-mkt-search-hit"
                        data-mkt-search-hit={hit.symbol}
                        onClick={() => handleSelectSearchHit(hit)}
                      >
                        <span className="rwb-mkt-search-hit-id">
                          <strong>{hit.name}</strong>
                          {held ? <HoldingBadge /> : null}
                          <small>{hit.symbol}</small>
                        </span>
                        <span className="rwb-mkt-search-hit-val">
                          <span>{fmtPrice(hit.price)}</span>
                          <em className={`tone-${toneOf(hit.changePct)}`}>{fmtSignedPct(hit.changePct)}</em>
                        </span>
                      </button>
                    );
                  })
                ) : (
                  <div className="rwb-mkt-search-empty">未匹配到标的</div>
                )}
              </div>
            ) : null}
          </div>

          {!isOverseas ? (
            <>
              <div className="rwb-mkt-seg" role="group" aria-label="视图模式">
                <button
                  type="button"
                  className={`rwb-mkt-seg-btn${mode === 'grid' ? ' is-active' : ''}`}
                  data-mkt-ranking-mode="grid"
                  onClick={() => {
                    setMode('grid');
                    setExpandId('');
                  }}
                >
                  九宫格
                </button>
                <button
                  type="button"
                  className={`rwb-mkt-seg-btn${mode === 'heatmap' ? ' is-active' : ''}`}
                  data-mkt-ranking-mode="heatmap"
                  onClick={() => {
                    setMode('heatmap');
                    setExpandId('');
                  }}
                >
                  热图
                </button>
              </div>
              <button
                type="button"
                className={`rwb-mkt-flag-btn${focusOnly ? ' is-active' : ''}`}
                data-mkt-ranking-focus=""
                aria-pressed={focusOnly}
                data-tooltip="只看活跃持仓与自选标的（未开启时仍自动高亮）"
                onClick={() => setFocusOnly((v) => !v)}
              >
                持仓/自选
              </button>
              <div
                ref={filterWrapRef}
                className={`rwb-mkt-filter-wrap${filterOpen ? ' is-open' : ''}`}
              >
                <button
                  type="button"
                  className={`rwb-mkt-filter-trigger${hasNonDefaultFilters ? ' has-active' : ''}`}
                  data-mkt-ranking-filter-btn=""
                  aria-expanded={filterOpen}
                  aria-haspopup="true"
                  onClick={() => setFilterOpen((v) => !v)}
                >
                  <span>筛选</span>
                  {activeFilterCount > 0 ? (
                    <em className="rwb-mkt-filter-cnt">{activeFilterCount}</em>
                  ) : null}
                  <ShellIcon name="chevron" className="rwb-mkt-filter-chevron" />
                </button>
                <div
                  className="rwb-mkt-filter-pop"
                  role="region"
                  aria-label="榜单筛选条件"
                  aria-hidden={!filterOpen}
                  data-mkt-ranking-filter-pop=""
                >
                  <div className="rwb-mkt-filter-head">
                    <span>榜单筛选</span>
                    {hasNonDefaultFilters ? (
                      <button
                        type="button"
                        className="rwb-mkt-filter-reset"
                        tabIndex={filterOpen ? 0 : -1}
                        onClick={() => {
                          setExcludeSt(true);
                          setExcludeNew(false);
                          setMinAmountStr('0');
                        }}
                      >
                        恢复默认
                      </button>
                    ) : null}
                  </div>
                  <div className="rwb-mkt-filter-group">
                    <button
                      type="button"
                      className={`rwb-mkt-filter-opt${excludeSt ? ' is-active' : ''}`}
                      data-mkt-ranking-nost=""
                      aria-pressed={excludeSt}
                      tabIndex={filterOpen ? 0 : -1}
                      onClick={() => setExcludeSt((v) => !v)}
                    >
                      <span className="rwb-mkt-filter-opt-copy">
                        <strong>去ST</strong>
                        <small>剔除 ST / *ST 风险警示股</small>
                      </span>
                      <span className="rwb-mkt-filter-check" aria-hidden="true">
                        {excludeSt ? <ShellIcon name="check" /> : null}
                      </span>
                    </button>
                    <button
                      type="button"
                      className={`rwb-mkt-filter-opt${excludeNew ? ' is-active' : ''}`}
                      data-mkt-ranking-nonew=""
                      aria-pressed={excludeNew}
                      tabIndex={filterOpen ? 0 : -1}
                      onClick={() => setExcludeNew((v) => !v)}
                    >
                      <span className="rwb-mkt-filter-opt-copy">
                        <strong>去次新</strong>
                        <small>剔除上市不足 60 个自然日</small>
                      </span>
                      <span className="rwb-mkt-filter-check" aria-hidden="true">
                        {excludeNew ? <ShellIcon name="check" /> : null}
                      </span>
                    </button>
                  </div>
                  <div className="rwb-mkt-filter-amount">
                    <span className="rwb-mkt-filter-lbl">成交额门槛</span>
                    <div className="rwb-mkt-filter-pills" role="group" aria-label="成交额门槛">
                      {MIN_AMOUNT_OPTIONS.map(([val, lbl]) => (
                        <button
                          key={val}
                          type="button"
                          className={`rwb-mkt-filter-pill${minAmountStr === val ? ' is-active' : ''}`}
                          data-mkt-ranking-min-amount={val}
                          aria-pressed={minAmountStr === val}
                          tabIndex={filterOpen ? 0 : -1}
                          onClick={() => setMinAmountStr(val)}
                        >
                          {lbl}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              </div>
            </>
          ) : (
            <div className="rwb-mkt-seg" role="group" aria-label="港美精选视图">
              <button
                type="button"
                className={`rwb-mkt-seg-btn${overseasMode === 'heatmap' ? ' is-active' : ''}`}
                data-mkt-overseas-mode="heatmap"
                onClick={() => setOverseasMode('heatmap')}
              >
                热图
              </button>
              <button
                type="button"
                className={`rwb-mkt-seg-btn${overseasMode === 'table' ? ' is-active' : ''}`}
                data-mkt-overseas-mode="table"
                onClick={() => setOverseasMode('table')}
              >
                排行表
              </button>
            </div>
          )}

          <span className="rwb-mkt-vsep" aria-hidden="true" />
          <CompactStatus
            activeView="ranking"
            loading={isOverseas ? overseasLoading : loading}
            livePollingActive={!isOverseas && livePollingActive}
            lastUpdatedAt={lastUpdatedAt}
            previousSessionDate={!isOverseas ? previousSessionDate : undefined}
            onRefresh={handleToolbarRefresh}
            onOpenRecap={onOpenRecap}
            onOpenBriefPush={onOpenBriefPush}
          />
        </div>
      </div>

      <div className="rwb-mkt-rank-content">
        {/* ── Overseas Featured View (HK / US) ── */}
        {isOverseas && overseasMarket ? (
          <div className="rwb-mkt-overseas-pane" data-mkt-overseas-view={overseasMarket}>
            <div className="rwb-mkt-hm-toolbar">
              <div className="rwb-mkt-chips" role="group" aria-label="按行业筛选港美精选">
                <button
                  type="button"
                  className={`rwb-mkt-chip${!overseasSector ? ' is-active' : ''}`}
                  data-mkt-overseas-sector=""
                  onClick={() => setOverseasSector('')}
                >
                  全部 ({overseasMergedRows.length})
                </button>
                {overseasSectors.map(([sec, cnt]) => (
                  <button
                    key={sec}
                    type="button"
                    className={`rwb-mkt-chip${overseasSector === sec ? ' is-active' : ''}`}
                    data-mkt-overseas-sector={sec}
                    onClick={() => setOverseasSector(sec)}
                  >
                    {sec} ({cnt})
                  </button>
                ))}
              </div>
              <span className="rwb-mkt-meta rwb-mkt-overseas-hint">
                {overseasMarket === 'hk' ? '港股精选' : '美股精选'} · 按需快照
              </span>
            </div>

            {overseasLoading && !overseasMergedRows.length ? (
              <div className="rwb-mkt-overseas-pad">
                <HubSkeleton kind="rows" count={8} />
              </div>
            ) : !overseasFilteredSorted.length ? (
              <EmptyAction
                text={`暂无${overseasMarket === 'hk' ? '港股精选' : '美股精选'}行情快照`}
                onAction={() => onLoadOverseasFeatured?.(overseasMarket, true)}
              />
            ) : overseasMode === 'heatmap' ? (
              <div className="rwb-mkt-treemap is-tall" role="region" aria-label={`${overseasMarket === 'hk' ? '港股' : '美股'}精选热力图`}>
                {overseasTreemapRects.map((r) => {
                  const tone = toneOf(r.changePct);
                  const bucket = heatBucket(r.changePct, 6);
                  const compact = r.wp < 8 || r.hp < 10;
                  const tiny = r.wp < 5 || r.hp < 6;
                  const isHolding = Boolean(matchSymbolRecord(holdingsBySymbol, r.symbol));
                  const isWatched = isWatchedSymbol(r.symbol, watchedSet);
                  return (
                    <button
                      key={r.symbol}
                      type="button"
                      className={`rwb-mkt-tm-tile tone-${tone} is-heat-${bucket}${tiny ? ' is-tiny' : compact ? ' is-compact' : ''}${isHolding ? ' is-holding' : isWatched ? ' is-watched' : ''}`}
                      data-mkt-preview={r.symbol}
                      style={{ left: `${r.xp.toFixed(3)}%`, top: `${r.yp.toFixed(3)}%`, width: `${r.wp.toFixed(3)}%`, height: `${r.hp.toFixed(3)}%` }}
                      data-tooltip={`${r.name} (${r.symbol}) · ${r.sector} · ${fmtPrice(r.price)} · ${fmtSignedPct(r.changePct)} · 成交 ${fmtMoney(r.amount)}`}
                      onClick={() => onOpenPreview(r.symbol, r.name, overseasSiblings)}
                    >
                      <span className="rwb-mkt-tm-name">{r.name}</span>
                      <strong className="rwb-mkt-tm-pct">{fmtSignedPct(r.changePct, 1)}</strong>
                      {!compact ? <span className="rwb-mkt-tm-sub">{r.sector}</span> : null}
                    </button>
                  );
                })}
              </div>
            ) : (
              <div className="rwb-mkt-table-wrap rwb-mkt-overseas-table-wrap" tabIndex={0} role="region" aria-label="港美精选排行表">
                <table className="rwb-mkt-table">
                  <thead>
                    <tr>
                      <th scope="col" className="is-num">#</th>
                      <th scope="col">标的</th>
                      <th scope="col">板块</th>
                      <SortableTh label="现价" colKey="price" sortKey={overseasSort.key} sortDir={overseasSort.dir} onSort={handleOverseasSort} />
                      <SortableTh label="涨幅" colKey="changePct" sortKey={overseasSort.key} sortDir={overseasSort.dir} onSort={handleOverseasSort} />
                      <SortableTh label="5分钟" colKey="change5mPct" sortKey={overseasSort.key} sortDir={overseasSort.dir} onSort={handleOverseasSort} />
                      <SortableTh label="成交额" colKey="amount" sortKey={overseasSort.key} sortDir={overseasSort.dir} onSort={handleOverseasSort} />
                      <SortableTh label="市值" colKey="marketCap" sortKey={overseasSort.key} sortDir={overseasSort.dir} onSort={handleOverseasSort} />
                      <th scope="col" className="is-num">终端</th>
                    </tr>
                  </thead>
                  <tbody>
                    {overseasFilteredSorted.map((r, idx) => {
                      const isHolding = Boolean(matchSymbolRecord(holdingsBySymbol, r.symbol));
                      const isWatched = isWatchedSymbol(r.symbol, watchedSet);
                      return (
                        <tr
                          key={r.symbol}
                          className={
                            previewSymbol === r.symbol
                              ? 'is-selected'
                              : isHolding || isWatched
                                ? 'is-focused-row'
                                : undefined
                          }
                        >
                          <td className="is-num">
                            <span className={`rwb-mkt-r9-i${idx < 3 ? ' is-top' : ''}`}>{idx + 1}</span>
                          </td>
                          <td>
                            <span className="rwb-mkt-cell-ops">
                              <WatchlistStarBtn symbol={r.symbol} name={r.name} watchedSet={watchedSet} onToggle={onToggleWatchlist} />
                              <button
                                type="button"
                                className="rwb-mkt-stock-btn"
                                data-mkt-preview={r.symbol}
                                onClick={() => onOpenPreview(r.symbol, r.name, overseasSiblings)}
                              >
                                <strong>{r.name}</strong>
                                {isHolding ? <HoldingBadge /> : null}
                                <small>{r.symbol}</small>
                              </button>
                            </span>
                          </td>
                          <td><span className="rwb-mkt-ind-badge">{r.sector}</span></td>
                          <td className={`is-num tone-${toneOf(r.changePct)}`}>{fmtPrice(r.price)}</td>
                          <td className={`is-num tone-${toneOf(r.changePct)}`}><strong>{fmtSignedPct(r.changePct)}</strong></td>
                          <td className={`is-num tone-${toneOf(r.change5mPct)}`}>{fmtSignedPct(r.change5mPct)}</td>
                          <td className="is-num">{fmtMoney(r.amount)}</td>
                          <td className="is-num">{fmtMoney(r.marketCap)}</td>
                          <td className="is-num">
                            <span className="rwb-mkt-row-actions">
                              <a
                                className="rwb-mkt-row-link"
                                href={assetHref(r.symbol, 'stock')}
                                data-tooltip={`进入 ${r.name} F5 看盘`}
                              >
                                F5
                              </a>
                              <a
                                className="rwb-mkt-row-link"
                                href={assetHref(r.symbol, 'stock')}
                                data-tooltip={`查看 ${r.name} F9 资料`}
                                onClick={(ev) => {
                                  if (!onOpenDetail || ev.defaultPrevented || ev.button > 0 || ev.metaKey || ev.ctrlKey || ev.shiftKey || ev.altKey) return;
                                  ev.preventDefault();
                                  onOpenDetail(r.symbol);
                                }}
                              >
                                F9
                              </a>
                            </span>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        ) : !allQuotes.length ? (
          loading ? (
            <HubSkeleton kind="grid9" />
          ) : (
            <EmptyAction text="暂无全市场行情数据" onAction={onRefresh} />
          )
        ) : mode === 'heatmap' ? (
          <>
            <div className="rwb-mkt-hm-toolbar">
              <div className="rwb-mkt-seg" role="group" aria-label="热图面积">
                <button type="button" className={`rwb-mkt-seg-btn${sizeBy === 'total_market_cap' ? ' is-active' : ''}`} onClick={() => setSizeBy('total_market_cap')}>
                  总市值
                </button>
                <button type="button" className={`rwb-mkt-seg-btn${sizeBy === 'amount' ? ' is-active' : ''}`} onClick={() => setSizeBy('amount')}>
                  成交额
                </button>
              </div>
              <div className="rwb-mkt-seg" role="group" aria-label="热图口径">
                <button type="button" className={`rwb-mkt-seg-btn${colorBy === 'change_pct' ? ' is-active' : ''}`} onClick={() => setColorBy('change_pct')}>
                  当日
                </button>
                <button type="button" className={`rwb-mkt-seg-btn${colorBy === 'change_5m_pct' ? ' is-active' : ''}`} onClick={() => setColorBy('change_5m_pct')}>
                  5分钟
                </button>
                <button type="button" className={`rwb-mkt-seg-btn${colorBy === 'change_60d_pct' ? ' is-active' : ''}`} onClick={() => setColorBy('change_60d_pct')}>
                  60日
                </button>
              </div>
              <div className="rwb-mkt-seg" role="group" aria-label="显示数量">
                {([40, 80, 120] as const).map((n) => (
                  <button key={n} type="button" className={`rwb-mkt-seg-btn${limit === n ? ' is-active' : ''}`} onClick={() => setLimit(n)}>
                    {n}
                  </button>
                ))}
              </div>
              <div className="rwb-mkt-hm-legend" aria-label="涨跌幅热力色阶">
                <span className="tone-down is-heat-4">-5%</span>
                <span className="tone-down is-heat-3">-3%</span>
                <span className="tone-down is-heat-2">-1%</span>
                <span className="is-heat-0">0%</span>
                <span className="tone-up is-heat-2">+1%</span>
                <span className="tone-up is-heat-3">+3%</span>
                <span className="tone-up is-heat-4">+5%</span>
              </div>
            </div>
            {stockTreemapRects.length ? (
              <div className="rwb-mkt-treemap is-tall" role="region" aria-label="全市场个股面积加权热力图">
                {stockTreemapRects.map((r) => {
                  const tone = toneOf(r.metric);
                  const bucket = heatBucket(r.metric, maxAbs);
                  const compact = r.wp < 7.5 || r.hp < 9;
                  const tiny = r.wp < 4.5 || r.hp < 5.5;
                  const isHolding = Boolean(matchSymbolRecord(holdingsBySymbol, r.symbol));
                  const isWatched = isWatchedSymbol(r.symbol, watchedSet);
                  return (
                    <button
                      key={r.symbol}
                      type="button"
                      className={`rwb-mkt-tm-tile tone-${tone} is-heat-${bucket}${tiny ? ' is-tiny' : compact ? ' is-compact' : ''}${isHolding ? ' is-holding' : isWatched ? ' is-watched' : ''}`}
                      data-mkt-preview={r.symbol}
                      style={{ left: `${r.xp.toFixed(3)}%`, top: `${r.yp.toFixed(3)}%`, width: `${r.wp.toFixed(3)}%`, height: `${r.hp.toFixed(3)}%` }}
                      data-tooltip={`${r.name} (${r.symbol})${isHolding ? ' · 持仓' : isWatched ? ' · 自选' : ''} · 现价 ${fmtPrice(r.price)} · ${fmtSignedPct(r.metric)} · 成交 ${fmtMoney(r.amount)} · 总值 ${fmtMoney(r.mv)}`}
                      onClick={() => onOpenPreview(r.symbol, r.name, heatmapSiblings)}
                    >
                      <span className="rwb-mkt-tm-name">{r.name}</span>
                      <strong className="rwb-mkt-tm-pct">{fmtSignedPct(r.metric, 1)}</strong>
                      {!compact ? <span className="rwb-mkt-tm-sub">{fmtMoney(sizeBy === 'amount' ? r.amount : r.mv)}</span> : null}
                    </button>
                  );
                })}
              </div>
            ) : (
              <EmptyAction text="当前筛选暂无满足条件个股" onAction={onRefresh} />
            )}
          </>
        ) : expandedPanel ? (
          <>
            <div className="rwb-mkt-expand-bar">
              <button type="button" className="rwb-mkt-back-btn" data-mkt-rank-expand="" onClick={() => setExpandId('')}>
                ← 九宫格
              </button>
              <strong>
                {expandedPanel.title} · Top {sortedExpandedRows.length}
              </strong>
            </div>
            <div className="rwb-mkt-table-wrap" tabIndex={0} role="region" aria-label={`${expandedPanel.title}排行表`}>
              <table className="rwb-mkt-table">
                <thead>
                  <tr>
                    <th scope="col" className="is-num">#</th>
                    <th scope="col">标的</th>
                    <SortableTh label="现价" colKey="price" sortKey={expandSort?.key || ''} sortDir={expandSort?.dir || 'desc'} onSort={handleExpandSort} />
                    <SortableTh label="涨幅" colKey="changePct" sortKey={expandSort?.key || ''} sortDir={expandSort?.dir || 'desc'} onSort={handleExpandSort} />
                    <SortableTh label="5分钟" colKey="change5mPct" sortKey={expandSort?.key || ''} sortDir={expandSort?.dir || 'desc'} onSort={handleExpandSort} />
                    <SortableTh label="换手" colKey="turnoverPct" sortKey={expandSort?.key || ''} sortDir={expandSort?.dir || 'desc'} onSort={handleExpandSort} />
                    <SortableTh label="成交额" colKey="amount" sortKey={expandSort?.key || ''} sortDir={expandSort?.dir || 'desc'} onSort={handleExpandSort} />
                    <SortableTh label="振幅" colKey="amplitudePct" sortKey={expandSort?.key || ''} sortDir={expandSort?.dir || 'desc'} onSort={handleExpandSort} />
                    <SortableTh label="量比" colKey="volumeRatio" sortKey={expandSort?.key || ''} sortDir={expandSort?.dir || 'desc'} onSort={handleExpandSort} />
                    <SortableTh label="60日" colKey="change60dPct" sortKey={expandSort?.key || ''} sortDir={expandSort?.dir || 'desc'} onSort={handleExpandSort} />
                    <SortableTh label="总值" colKey="totalMv" sortKey={expandSort?.key || ''} sortDir={expandSort?.dir || 'desc'} onSort={handleExpandSort} />
                  </tr>
                </thead>
                <tbody>
                  {sortedExpandedRows.map((r, i) => {
                    const sibs = sortedExpandedRows.map((x) => ({ symbol: x.symbol, name: x.name }));
                    const isHolding = Boolean(matchSymbolRecord(holdingsBySymbol, r.symbol));
                    const isWatched = isWatchedSymbol(r.symbol, watchedSet);
                    return (
                      <tr
                        key={r.symbol}
                        className={
                          previewSymbol === r.symbol
                            ? 'is-selected'
                            : isHolding || isWatched
                              ? 'is-focused-row'
                              : undefined
                        }
                      >
                        <td className="is-num">
                          <span className={`rwb-mkt-r9-i${i < 3 ? ' is-top' : ''}`}>{i + 1}</span>
                        </td>
                        <td>
                          <span className="rwb-mkt-cell-ops">
                            <WatchlistStarBtn symbol={r.symbol} name={r.name} watchedSet={watchedSet} onToggle={onToggleWatchlist} />
                            <button type="button" className="rwb-mkt-stock-btn" data-mkt-preview={r.symbol} onClick={() => onOpenPreview(r.symbol, r.name, sibs)}>
                              <strong>{r.name}</strong>
                              {isHolding ? <HoldingBadge /> : null}
                              <small>{r.symbol}</small>
                            </button>
                          </span>
                        </td>
                        <td className={`is-num tone-${toneOf(r.changePct)}`}>{fmtPrice(r.price)}</td>
                        <td className={`is-num tone-${toneOf(r.changePct)}`}><strong>{fmtSignedPct(r.changePct)}</strong></td>
                        <td className={`is-num tone-${toneOf(r.change5mPct)}`}>{fmtSignedPct(r.change5mPct)}</td>
                        <td className="is-num">{r.turnoverPct !== null ? `${r.turnoverPct.toFixed(2)}%` : '—'}</td>
                        <td className="is-num">{fmtMoney(r.amount)}</td>
                        <td className="is-num">{r.amplitudePct !== null ? `${r.amplitudePct.toFixed(2)}%` : '—'}</td>
                        <td className="is-num">{r.volumeRatio !== null ? r.volumeRatio.toFixed(2) : '—'}</td>
                        <td className={`is-num tone-${toneOf(r.change60dPct)}`}>{fmtSignedPct(r.change60dPct)}</td>
                        <td className="is-num">{fmtMoney(r.totalMv)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </>
        ) : (
          <div className="rwb-mkt-rank9-grid">
            {panels10.map((panel) => {
              const sibs = panel.rows.map((x) => ({ symbol: x.symbol, name: x.name }));
              return (
                <article key={panel.id} className="rwb-mkt-rank9-panel" data-mkt-rank-panel={panel.id}>
                  <header className="rwb-mkt-rank9-head">
                    <div className="rwb-mkt-rank9-head-left">
                      <h3>{panel.title}</h3>
                      <button
                        type="button"
                        className="rwb-mkt-rank9-more"
                        data-mkt-rank-expand={panel.id}
                        data-tooltip={`展开 ${panel.title} Top 50`}
                        aria-label={`展开 ${panel.title} Top 50`}
                        onClick={() => setExpandId(panel.id)}
                      >
                        <span>Top 50</span>›
                      </button>
                    </div>
                    <div className={`rwb-mkt-rank9-cols${panel.showPct ? ' has-pct' : ''}`} aria-hidden="true">
                      <span>现价</span>
                      {panel.showPct ? <span>涨幅</span> : null}
                      <span>{panel.colLabel || panel.title}</span>
                    </div>
                  </header>
                  <div className="rwb-mkt-rank9-rows">
                    {panel.rows.length ? (
                      panel.rows.map((r, i) => {
                        const isHolding = Boolean(matchSymbolRecord(holdingsBySymbol, r.symbol));
                        const isWatched = isWatchedSymbol(r.symbol, watchedSet);
                        return (
                          <div
                            key={r.symbol}
                            className={`rwb-mkt-rank9-row${previewSymbol === r.symbol ? ' is-active' : ''}${isHolding || isWatched ? ' is-focused' : ''}`}
                          >
                            <span className={`rwb-mkt-r9-i${i < 3 ? ' is-top' : ''}`}>{i + 1}</span>
                            <WatchlistStarBtn symbol={r.symbol} name={r.name} watchedSet={watchedSet} onToggle={onToggleWatchlist} />
                            <button
                              type="button"
                              className={`rwb-mkt-r9-trigger${panel.showPct ? ' has-pct' : ''}`}
                              data-mkt-preview={r.symbol}
                              onClick={() => onOpenPreview(r.symbol, r.name, sibs)}
                            >
                              <span className="rwb-mkt-r9-code">{r.symbol}</span>
                              <span className="rwb-mkt-r9-name" data-tooltip={`${r.name} · ${r.symbol}`}>
                                {r.name}
                                {isHolding ? <HoldingBadge /> : null}
                              </span>
                              <span className={`rwb-mkt-r9-px tone-${toneOf(r.changePct)}`}>{fmtPrice(r.price)}</span>
                              {panel.showPct ? <span className={`rwb-mkt-r9-chg tone-${toneOf(r.changePct)}`}>{fmtSignedPct(r.changePct, 1)}</span> : null}
                              <strong className={`rwb-mkt-r9-val tone-${r.metricTone}`}>
                                <i className={`rwb-mkt-r9-bar is-${r.metricTone}`} style={{ width: `${r.relPct}%` }} />
                                <span>{r.metricText}</span>
                              </strong>
                            </button>
                          </div>
                        );
                      })
                    ) : (
                      <div className="rwb-mkt-rank9-empty">无异动</div>
                    )}
                  </div>
                </article>
              );
            })}
          </div>
        )}
      </div>
    </section>
  );
});
