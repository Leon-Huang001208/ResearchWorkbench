import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { sanitizeHref } from '../workspace-utils';
import {
  INSTITUTE_BUCKET_MAP,
  dayKey,
  flattenNewsGroupsForVirtualList,
  isPortfolioHit,
} from './newsBuckets';
import type {
  FlashFeedSummary,
  NewsCenterDigestItem,
  NewsCenterEvent,
  NewsCenterFeed,
  TranslationResult,
} from './newsTypes';

function mapEventBucketsInternal(ev: Pick<NewsCenterEvent, 'cats' | 'cat'>): string[] {
  const buckets: string[] = [];
  const seen = new Set<string>();
  const rawCats = ev.cats?.length ? ev.cats : ev.cat ? [ev.cat] : [];
  for (const c of rawCats) {
    const mapped = INSTITUTE_BUCKET_MAP[c];
    if (mapped && !seen.has(mapped)) {
      seen.add(mapped);
      buckets.push(mapped);
    }
  }
  if (!buckets.length) buckets.push('策略市场');
  return buckets;
}

export interface UseNewsCenterFeedParams {
  initialQuery: string;
  controlledQuery?: string;
  onQueryChange?: (next: string) => void;
  controlledGroup?: string;
  onSelectedGroupChange?: (next: string) => void;
  refreshSignal: number;
  onRefreshingChange?: (refreshing: boolean) => void;
  onFeedSummary?: (summary: FlashFeedSummary) => void;
}

export function useNewsCenterFeed({
  initialQuery,
  controlledQuery,
  onQueryChange,
  controlledGroup,
  onSelectedGroupChange,
  refreshSignal,
  onRefreshingChange,
  onFeedSummary,
}: UseNewsCenterFeedParams) {
  const [feed, setFeed] = useState<NewsCenterFeed | null>(null);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [error, setError] = useState('');
  const [uncontrolledGroup, setUncontrolledGroup] = useState('全部');
  const [uncontrolledQuery, setUncontrolledQuery] = useState(initialQuery);
  const [visibleLimit, setVisibleLimit] = useState(60);
  const abortRef = useRef<AbortController | null>(null);
  const lastRefreshSignalRef = useRef(refreshSignal);

  const selectedGroup = controlledGroup !== undefined ? controlledGroup : uncontrolledGroup;
  const setSelectedGroup = useCallback(
    (next: string) => {
      if (controlledGroup === undefined) setUncontrolledGroup(next);
      onSelectedGroupChange?.(next);
      setVisibleLimit(60);
    },
    [controlledGroup, onSelectedGroupChange],
  );

  const query = controlledQuery !== undefined ? controlledQuery : uncontrolledQuery;
  const setQuery = useCallback(
    (next: string) => {
      if (controlledQuery === undefined) setUncontrolledQuery(next);
      onQueryChange?.(next);
      setVisibleLimit(60);
    },
    [controlledQuery, onQueryChange],
  );

  useEffect(() => {
    onRefreshingChange?.(refreshing);
  }, [refreshing, onRefreshingChange]);

  const loadFeed = useCallback(
    async (forceRefresh = false, silent = false) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;
      if (forceRefresh) setRefreshing(true);
      else if (!silent) setLoading(true);
      try {
        const resp = await fetch(
          `/api/research/discovery/news-center?refresh=${forceRefresh ? 'true' : 'false'}`,
          { credentials: 'same-origin', signal: controller.signal },
        );
        if (!resp.ok) {
          let msg = `HTTP ${resp.status}`;
          try {
            const errJson = await resp.json();
            if (errJson?.detail?.message) msg = String(errJson.detail.message);
            else if (typeof errJson?.detail === 'string') msg = errJson.detail;
          } catch {
            // keep HTTP status message
          }
          throw new Error(msg);
        }
        const data = (await resp.json()) as NewsCenterFeed;
        if (controller.signal.aborted) return;
        setFeed(data);
        setError('');
        const bucketCounts: Record<string, number> = {};
        let importantCount = 0;
        let portfolioCount = 0;
        for (const ev of data.events || []) {
          if (ev.important) importantCount += 1;
          if (isPortfolioHit(ev)) portfolioCount += 1;
          for (const b of mapEventBucketsInternal(ev)) {
            bucketCounts[b] = (bucketCounts[b] || 0) + 1;
          }
        }
        onFeedSummary?.({
          total: (data.events || []).length,
          importantCount,
          portfolioCount,
          bucketCounts,
          holdings: data.holdings_stats || [],
          watchlist: data.watchlist_stats || [],
          asOf: data.asOf || '',
        });
      } catch (err) {
        if ((err as Error)?.name === 'AbortError') return;
        setError((err as Error)?.message || '实时资讯加载失败，请稍后重试');
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
          setRefreshing(false);
        }
      }
    },
    [onFeedSummary],
  );

  useEffect(() => {
    void loadFeed(false, false);
    const timer = window.setInterval(() => {
      void loadFeed(false, true);
    }, 60_000);
    return () => {
      window.clearInterval(timer);
      abortRef.current?.abort();
    };
  }, [loadFeed]);

  useEffect(() => {
    if (refreshSignal !== lastRefreshSignalRef.current) {
      lastRefreshSignalRef.current = refreshSignal;
      void loadFeed(true, true);
    }
  }, [refreshSignal, loadFeed]);

  const eventsById = useMemo(() => {
    const map = new Map<string, NewsCenterEvent>();
    for (const ev of feed?.events || []) map.set(ev.id, ev);
    for (const ev of feed?.hot || []) if (!map.has(ev.id)) map.set(ev.id, ev);
    return map;
  }, [feed]);

  const { bucketCounts, importantCount, portfolioCount } = useMemo(() => {
    const counts: Record<string, number> = {};
    let imp = 0;
    let port = 0;
    for (const ev of feed?.events || []) {
      if (ev.important) imp += 1;
      if (isPortfolioHit(ev)) port += 1;
      for (const b of mapEventBucketsInternal(ev)) counts[b] = (counts[b] || 0) + 1;
    }
    return { bucketCounts: counts, importantCount: imp, portfolioCount: port };
  }, [feed]);

  const filteredEvents = useMemo(() => {
    const kw = query.trim().toLowerCase();
    return (feed?.events || []).filter((ev) => {
      if (selectedGroup === '__priority__') {
        if (!ev.important) return false;
      } else if (selectedGroup === '__portfolio__') {
        if (!isPortfolioHit(ev)) return false;
      } else if (selectedGroup !== '全部') {
        const buckets = mapEventBucketsInternal(ev);
        if (!buckets.includes(selectedGroup) && !ev.cats.includes(selectedGroup)) {
          return false;
        }
      }
      if (kw) {
        const assetHay = [
          ...(ev.matched_holdings || []).map((h) => `${h.name} ${h.symbol}`),
          ...(ev.matched_watchlist || []).map((w) => `${w.name} ${w.symbol}`),
          ...(ev.matched_assets || []),
          ...(ev.matched_logic_themes || []).map((t) => t.name),
        ].join(' ');
        const hay = `${ev.title} ${ev.titleEn || ''} ${ev.text} ${ev.sources.join(' ')} ${assetHay}`.toLowerCase();
        if (!hay.includes(kw)) return false;
      }
      return true;
    });
  }, [feed, selectedGroup, query]);

  const groupedByDay = useMemo(() => {
    const groups: Array<[string, NewsCenterEvent[]]> = [];
    for (const ev of filteredEvents.slice(0, visibleLimit)) {
      const key = dayKey(ev.ts);
      const last = groups[groups.length - 1];
      if (last && last[0] === key) last[1].push(ev);
      else groups.push([key, [ev]]);
    }
    return groups;
  }, [filteredEvents, visibleLimit]);

  const todayStr = dayKey(Date.now());
  const virtualRows = useMemo(
    () => flattenNewsGroupsForVirtualList(groupedByDay, todayStr),
    [groupedByDay, todayStr],
  );

  const digestFlat = useMemo(() => {
    const out: Array<NewsCenterDigestItem & { catName: string }> = [];
    for (const [catName, items] of Object.entries(feed?.digest || {})) {
      for (const item of items) {
        if (out.length < 10) out.push({ ...item, catName });
      }
    }
    return out;
  }, [feed]);

  const handleResetFilters = useCallback(() => {
    setSelectedGroup('全部');
    setQuery('');
    setVisibleLimit(60);
  }, [setSelectedGroup, setQuery]);

  return {
    feed,
    loading,
    error,
    selectedGroup,
    setSelectedGroup,
    query,
    setQuery,
    visibleLimit,
    setVisibleLimit,
    loadFeed,
    eventsById,
    bucketCounts,
    importantCount,
    portfolioCount,
    filteredEvents,
    virtualRows,
    digestFlat,
    handleResetFilters,
  };
}

export function buildReaderClipboardText(
  readerEvent: NewsCenterEvent,
  translated: TranslationResult | undefined,
  formattedTime: string,
): string {
  const titleOut =
    translated?.status === 'ok' && translated.translated_title
      ? translated.translated_title
      : readerEvent.title;
  const bodyOut =
    translated?.status === 'ok' && translated.translated_text
      ? translated.translated_text
      : readerEvent.text && readerEvent.text !== readerEvent.title
        ? readerEvent.text
        : '';
  const parts = [titleOut];
  if (bodyOut) parts.push(bodyOut);
  const meta = [readerEvent.sources.join(' · '), formattedTime].filter(Boolean).join(' · ');
  if (meta) parts.push(meta);
  const url = sanitizeHref(readerEvent.url);
  if (url) parts.push(url);
  return parts.join('\n\n');
}
