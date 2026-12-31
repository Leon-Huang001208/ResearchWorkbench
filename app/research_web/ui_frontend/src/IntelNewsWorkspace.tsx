import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { Button, RefreshButton, StateView, StatusBanner } from './components';
import type { IntelWorkspaceProps } from './workspace-types';
import {
  AlphaDeskNewsCenter,
  type FlashFeedSummary,
  type NewsCenterAssetStat,
  type NewsCenterMatchedAsset,
} from './AlphaDeskNewsCenter';
import { IntelSearchBox } from './intel/IntelSearchBox';
import { handoffToFinGPT, handoffToLogicIntake } from './intel/intel-handoffs';
import { FOCUSABLE_SELECTOR, IntelNavStrip } from './intel/intel-shared';
import {
  buildHotTopicLookup,
  normalizeDedupeKey,
  prepareAihotSections,
  sanitizeAihotItemDisplay,
} from './intel/news/aihot-helpers';
import type {
  AihotCardItem,
  AihotDigestKind,
  AihotLeadModel,
  LogicThemeRecord,
  NewsWorkspaceMode,
  RemoteAihotDigest,
  RemoteAihotStory,
  RemoteAihotSummary,
} from './intel/news/aihot-types';
import { AihotFeedSection } from './intel/news/AihotFeedSection';
import { AihotStoryDrawer } from './intel/news/AihotStoryDrawer';
import { DiscoveryLegacyDrawer } from './intel/news/DiscoveryLegacyDrawer';

// Re-export handoff and sanitization helpers so downstream consumers keep a clean import surface.
export { handoffToFinGPT, sanitizeAihotItemDisplay };

function DiscoveryWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const discovery = props.discovery;
  const pageRef = useRef<HTMLDivElement>(null);
  const drawerRef = useRef<HTMLElement>(null);
  const openerRef = useRef<HTMLElement | null>(null);
  const wasDrawerOpenRef = useRef(false);
  const onDiscoveryActionRef = useRef(props.onDiscoveryAction);
  onDiscoveryActionRef.current = props.onDiscoveryAction;

  // Shared ultra-clean top bar state across 实时快讯 | AI 资讯
  const [discoveryMode, setDiscoveryMode] = useState<NewsWorkspaceMode>('flash');
  const [selectedFlashGroup, setSelectedFlashGroup] = useState<string>('全部');
  const [sharedQuery, setSharedQuery] = useState<string>(discovery?.query || '');
  const [flashRefreshSignal, setFlashRefreshSignal] = useState(0);
  const [flashRefreshing, setFlashRefreshing] = useState(false);
  const [knownHoldings, setKnownHoldings] = useState<NewsCenterAssetStat[]>([]);
  const [knownWatchlist, setKnownWatchlist] = useState<NewsCenterAssetStat[]>([]);
  const [logicThemes, setLogicThemes] = useState<LogicThemeRecord[]>([]);
  const logicThemesLoadedRef = useRef(false);

  // AI 资讯 (migrated AIHOT) state
  const [aihotKind, setAihotKind] = useState<AihotDigestKind>('daily');
  const [selectedAihotSection, setSelectedAihotSection] = useState<string>('全部');
  const [aihotLoading, setAihotLoading] = useState(false);
  const [aihotRefreshing, setAihotRefreshing] = useState(false);
  const [aihotError, setAihotError] = useState('');
  const [aihotSummary, setAihotSummary] = useState<RemoteAihotSummary | null>(null);
  const [aihotDigests, setAihotDigests] = useState<Partial<Record<AihotDigestKind, RemoteAihotDigest>>>({});
  const [aihotDrawerOpen, setAihotDrawerOpen] = useState(false);
  const [aihotStoryLoading, setAihotStoryLoading] = useState(false);
  const [aihotStoryError, setAihotStoryError] = useState('');
  const [aihotStory, setAihotStory] = useState<RemoteAihotStory | null>(null);
  const [aihotFallbackItem, setAihotFallbackItem] = useState<AihotCardItem | null>(null);
  const aihotAbortRef = useRef<AbortController | null>(null);
  const aihotStoryAbortRef = useRef<AbortController | null>(null);
  const logicThemesAbortRef = useRef<AbortController | null>(null);

  const isDrawerOpen = Boolean(discovery?.drawer);

  const handleFlashSummary = useCallback((summary: FlashFeedSummary) => {
    setKnownHoldings(summary.holdings || []);
    setKnownWatchlist(summary.watchlist || []);
  }, []);

  useEffect(() => {
    if (typeof discovery?.query === 'string' && discovery.query !== sharedQuery) {
      setSharedQuery(discovery.query);
    }
  }, [discovery?.query]);

  const handleQueryChange = useCallback(
    (next: string) => {
      setSharedQuery(next);
      props.onDiscoveryFilterChange?.('query', next);
    },
    [props.onDiscoveryFilterChange],
  );

  const loadAihot = useCallback(
    (kind: AihotDigestKind, forceRefresh = false) => {
      aihotAbortRef.current?.abort();
      const controller = new AbortController();
      aihotAbortRef.current = controller;
      if (forceRefresh) {
        setAihotRefreshing(true);
      } else {
        setAihotLoading(true);
      }
      setAihotError('');
      const refreshQ = forceRefresh ? 'true' : 'false';
      const summaryPromise =
        forceRefresh || !aihotSummary
          ? fetch(`/api/research/hot/aihot/summary?refresh=${refreshQ}`, {
              credentials: 'same-origin',
              headers: { Accept: 'application/json' },
              signal: controller.signal,
            }).then(async (res) => {
              if (!res.ok) throw new Error(`HTTP ${res.status}`);
              return (await res.json()) as RemoteAihotSummary;
            })
          : Promise.resolve(aihotSummary);
      const digestPromise = fetch(
        `/api/research/hot/aihot/digest?kind=${encodeURIComponent(kind)}&refresh=${refreshQ}`,
        {
          credentials: 'same-origin',
          headers: { Accept: 'application/json' },
          signal: controller.signal,
        },
      ).then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return (await res.json()) as RemoteAihotDigest;
      });

      void Promise.allSettled([summaryPromise, digestPromise])
        .then(([sumRes, digRes]) => {
          if (controller.signal.aborted) return;
          let gotAny = false;
          if (sumRes.status === 'fulfilled' && sumRes.value) {
            setAihotSummary(sumRes.value);
            gotAny = true;
          }
          if (digRes.status === 'fulfilled' && digRes.value) {
            setAihotDigests((prev) => ({ ...prev, [kind]: digRes.value }));
            gotAny = true;
          }
          if (!gotAny) {
            setAihotError('AI 资讯加载失败，请稍后点击刷新重试。');
          }
        })
        .finally(() => {
          if (!controller.signal.aborted) {
            setAihotLoading(false);
            setAihotRefreshing(false);
          }
        });
    },
    [aihotSummary],
  );

  const openAihotStory = useCallback((storyId: string, fallback?: AihotCardItem) => {
    aihotStoryAbortRef.current?.abort();
    setAihotDrawerOpen(true);
    setAihotStoryError('');
    setAihotStory(null);
    setAihotFallbackItem(fallback || null);

    if (!storyId) {
      setAihotStoryLoading(false);
      return;
    }

    const controller = new AbortController();
    aihotStoryAbortRef.current = controller;
    setAihotStoryLoading(true);
    void fetch(`/api/research/hot/aihot/story/${encodeURIComponent(storyId)}`, {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
      signal: controller.signal,
    })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return (await res.json()) as RemoteAihotStory;
      })
      .then((story) => {
        if (controller.signal.aborted) return;
        setAihotStory(story);
      })
      .catch((err: unknown) => {
        if ((err as Error)?.name === 'AbortError') return;
        setAihotStoryError('AI 资讯专题时间线加载失败，请稍后重试。');
      })
      .finally(() => {
        if (!controller.signal.aborted) setAihotStoryLoading(false);
      });
  }, []);

  useEffect(() => {
    if (discoveryMode === 'aihot' && !aihotDigests[aihotKind] && !aihotLoading) {
      loadAihot(aihotKind, false);
    }
  }, [discoveryMode, aihotKind, aihotDigests, aihotLoading, loadAihot]);

  // Read-only fetch of Logic OS active themes when AI 资讯 is active (graceful empty fallback)
  useEffect(() => {
    if (discoveryMode !== 'aihot' || logicThemesLoadedRef.current) return;
    logicThemesLoadedRef.current = true;
    logicThemesAbortRef.current?.abort();
    const controller = new AbortController();
    logicThemesAbortRef.current = controller;
    void fetch('/api/research/logic/themes', {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
      signal: controller.signal,
    })
      .then(async (res) => {
        if (!res.ok) return null;
        return (await res.json()) as { items?: LogicThemeRecord[]; themes?: LogicThemeRecord[] };
      })
      .then((json) => {
        if (!json || controller.signal.aborted) return;
        const list = (json.items || json.themes || []).filter((t) => !t.archived && t.slug && t.name);
        setLogicThemes(list);
      })
      .catch(() => {
        // Graceful empty fallback if Logic OS themes endpoint unavailable
      });
  }, [discoveryMode]);

  useEffect(() => {
    if (isDrawerOpen) {
      setAihotDrawerOpen(false);
    }
  }, [isDrawerOpen]);

  useEffect(() => {
    if (discoveryMode !== 'aihot') {
      setAihotDrawerOpen(false);
    }
  }, [discoveryMode]);

  useEffect(() => {
    return () => {
      aihotAbortRef.current?.abort();
      aihotStoryAbortRef.current?.abort();
      logicThemesAbortRef.current?.abort();
    };
  }, []);

  // Legacy discovery drawer inert & focus management (keeps contract tests green when discovery.drawer is used)
  useEffect(() => {
    const pageEl = pageRef.current;
    if (!isDrawerOpen) {
      if (wasDrawerOpenRef.current) {
        wasDrawerOpenRef.current = false;
        const prior = openerRef.current;
        openerRef.current = null;
        if (prior && prior.isConnected) {
          prior.focus({ preventScroll: true });
        }
      }
      return;
    }

    wasDrawerOpenRef.current = true;
    if (!openerRef.current && document.activeElement instanceof HTMLElement) {
      openerRef.current = document.activeElement;
    }

    const modifiedInert: HTMLElement[] = [];
    const setInert = (el: Element | null) => {
      if (!(el instanceof HTMLElement)) return;
      if (el.inert) return;
      el.inert = true;
      modifiedInert.push(el);
    };

    if (pageEl) {
      for (const child of Array.from(pageEl.children)) {
        if (!child.classList.contains('d-drawer-backdrop')) {
          setInert(child);
        }
      }
    }
    for (const chrome of Array.from(document.querySelectorAll('.navigation-column, .topbar'))) {
      setInert(chrome);
    }

    const drawerEl = drawerRef.current;
    const titleEl = document.getElementById('discovery-drawer-title');
    if (titleEl) {
      titleEl.focus({ preventScroll: true });
    } else if (drawerEl) {
      const firstFocusable = drawerEl.querySelector<HTMLElement>(FOCUSABLE_SELECTOR);
      firstFocusable?.focus({ preventScroll: true });
    }

    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        onDiscoveryActionRef.current?.('close');
        return;
      }
      if (event.key === 'Tab' && drawerEl) {
        const focusables = Array.from(
          drawerEl.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR),
        ).filter((node) => !node.hasAttribute('disabled') && !node.closest('[hidden], [inert]'));
        if (!focusables.length) {
          event.preventDefault();
          drawerEl.focus({ preventScroll: true });
          return;
        }
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        const active = document.activeElement;
        if (event.shiftKey) {
          if (active === first || active === drawerEl || !drawerEl.contains(active)) {
            event.preventDefault();
            last.focus({ preventScroll: true });
          }
        } else if (active === last || !drawerEl.contains(active)) {
          event.preventDefault();
          first.focus({ preventScroll: true });
        }
      }
    };

    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('keydown', onKeyDown);
      for (const el of modifiedInert) {
        el.inert = false;
      }
    };
  }, [isDrawerOpen]);

  const activeAihotDigest = aihotDigests[aihotKind] || null;
  const aihotQuery = sharedQuery.trim().toLowerCase();

  const hotTopicLookup = useMemo(
    () => buildHotTopicLookup(aihotSummary?.hot_topics),
    [aihotSummary],
  );

  const aihotLead = useMemo<AihotLeadModel | null>(() => {
    const rawLead = activeAihotDigest?.lead?.title
      ? activeAihotDigest.lead
      : aihotKind === 'daily'
        ? aihotSummary?.daily_lead
        : undefined;
    if (!rawLead?.title) return null;
    const sanitized = sanitizeAihotItemDisplay({
      title: rawLead.title,
      summary: rawLead.summary,
      source_name: 'AI 资讯',
    });
    const titleKey = normalizeDedupeKey(rawLead.title);
    const matchedTopic = hotTopicLookup.byTitle.get(titleKey);
    return {
      title: sanitized.title,
      summary: sanitized.summary,
      rawTitleKey: titleKey,
      displayTitleKey: normalizeDedupeKey(sanitized.title),
      storyId: matchedTopic?.story_id,
      sourceCount: matchedTopic?.source_count,
      signalCount: matchedTopic?.signal_count,
    };
  }, [activeAihotDigest, aihotSummary, aihotKind, hotTopicLookup]);

  const mergedHoldings = useMemo<NewsCenterMatchedAsset[]>(
    () => knownHoldings.map((h) => ({ symbol: h.symbol, name: h.name })),
    [knownHoldings],
  );

  const mergedWatchlist = useMemo<NewsCenterMatchedAsset[]>(() => {
    const map = new Map<string, NewsCenterMatchedAsset>();
    for (const w of knownWatchlist) {
      const k = w.symbol.trim().toUpperCase();
      if (k) map.set(k, { symbol: w.symbol, name: w.name });
    }
    for (const w of discovery?.watchlistItems || []) {
      const k = w.asset.trim().toUpperCase();
      if (k && !map.has(k)) map.set(k, { symbol: w.asset, name: w.name });
    }
    return [...map.values()];
  }, [knownWatchlist, discovery?.watchlistItems]);

  const aihotPreparedSections = useMemo(
    () =>
      prepareAihotSections({
        activeAihotDigest,
        aihotSummary,
        aihotLead,
        selectedAihotSection,
        aihotQuery,
        hotTopicLookup,
        mergedHoldings,
        mergedWatchlist,
        logicThemes,
      }),
    [
      activeAihotDigest,
      aihotSummary,
      aihotLead,
      selectedAihotSection,
      aihotQuery,
      hotTopicLookup,
      mergedHoldings,
      mergedWatchlist,
      logicThemes,
    ],
  );

  const aihotTotalCount = useMemo(
    () => aihotPreparedSections.reduce((acc, s) => acc + s.items.length, 0),
    [aihotPreparedSections],
  );

  const visibleAihotSections = useMemo(() => {
    return aihotPreparedSections
      .filter((sec) => selectedAihotSection === '全部' || sec.label === selectedAihotSection)
      .map((sec) => ({
        ...sec,
        items: sec.items.filter((it) => {
          if (!aihotQuery) return true;
          const hay = `${it.title} ${it.summary} ${it.sourceName} ${it.sectionLabel}`.toLowerCase();
          return hay.includes(aihotQuery);
        }),
      }))
      .filter((sec) => sec.items.length > 0);
  }, [aihotPreparedSections, selectedAihotSection, aihotQuery]);

  const aihotHotTopics = useMemo(() => {
    return (aihotSummary?.hot_topics || []).filter((t) => {
      const text = `${t.title} ${t.source_name} ${(t.source_names || []).join(' ')}`;
      return !aihotQuery || text.toLowerCase().includes(aihotQuery);
    });
  }, [aihotSummary, aihotQuery]);

  const handleCloseAihotDrawer = useCallback(() => {
    aihotStoryAbortRef.current?.abort();
    setAihotDrawerOpen(false);
  }, []);

  const handleResetAihotFilters = useCallback(() => {
    setSelectedAihotSection('全部');
    handleQueryChange('');
  }, [handleQueryChange]);

  if (!discovery) return null;

  const freshness = discovery.freshness;
  const activeRefreshing =
    discoveryMode === 'flash' ? flashRefreshing : aihotRefreshing || aihotLoading;

  const handleUnifiedRefresh = () => {
    if (discoveryMode === 'flash') {
      setFlashRefreshSignal((n) => n + 1);
    } else {
      loadAihot(aihotKind, true);
    }
  };

  const showAihotHero = selectedAihotSection === '全部' && !aihotQuery && Boolean(aihotLead);

  return (
    <div
      ref={pageRef}
      className="intel-page discovery-page d-page rwb-news-page"
      data-discovery-feed={discovery.feedView}
      data-news-mode={discoveryMode}
    >
      <IntelNavStrip tabs={props.navTabs} />

      {props.error ? <StatusBanner tone="danger">{props.error}</StatusBanner> : null}

      {/* Ultra-Clean Single-Row Top Bar: ONLY [实时快讯 | AI 资讯] on Left, [Search + Refresh] on Right */}
      <div className="rwb-wl-subnav rwb-news-topstrip" data-news-unified-toolbar="true">
        <div className="rwb-wl-subnav-links rwb-wl-subnav-scroll" role="tablist" aria-label="实时资讯模式">
          <div className="rwb-intel-mode-switch" role="group" aria-label="资讯流模式">
            <button
              type="button"
              className={`rwb-intel-mode-btn${discoveryMode === 'flash' ? ' is-active' : ''}`}
              aria-pressed={discoveryMode === 'flash'}
              data-news-mode-btn="flash"
              onClick={() => setDiscoveryMode('flash')}
            >
              实时快讯
            </button>
            <button
              type="button"
              className={`rwb-intel-mode-btn${discoveryMode === 'aihot' ? ' is-active' : ''}`}
              aria-pressed={discoveryMode === 'aihot'}
              data-news-mode-btn="aihot"
              onClick={() => setDiscoveryMode('aihot')}
            >
              AI 资讯
              {aihotSummary?.hot_topics?.length ? (
                <span className="rwb-wl-subnav-cnt">{aihotSummary.hot_topics.length}</span>
              ) : null}
            </button>
          </div>
        </div>

        <div className="rwb-wl-subnav-right">
          <IntelSearchBox
            scope="discovery"
            id="discovery-query"
            dataDiscoveryQuery
            value={sharedQuery}
            ariaLabel="搜索标题、正文、标的或信源"
            placeholder="搜索标题 / 标的 / 来源…"
            onChange={handleQueryChange}
          />
          {freshness?.news?.retrievedAt ? (
            <span className="sr-only" data-discovery-freshness="">
              {freshness.news.retrievedAt}
            </span>
          ) : null}
          <RefreshButton
            id="discovery-refresh-button"
            iconOnly
            size="md"
            loading={activeRefreshing}
            data-discovery-action="refresh"
            aria-label={
              activeRefreshing
                ? '正在刷新当前资讯'
                : discoveryMode === 'flash'
                  ? '刷新实时快讯'
                  : '刷新 AI 资讯'
            }
            onClick={handleUnifiedRefresh}
          />
        </div>
      </div>

      {/* Mode 1: 实时快讯 (Lightweight 13-Category Institute Left Rail + rwb-news-main + rwb-news-sidebar) */}
      {discoveryMode === 'flash' ? (
        <AlphaDeskNewsCenter
          onSendLogic={handoffToLogicIntake}
          query={sharedQuery}
          onQueryChange={handleQueryChange}
          selectedGroup={selectedFlashGroup}
          onSelectedGroupChange={setSelectedFlashGroup}
          refreshSignal={flashRefreshSignal}
          onRefreshingChange={setFlashRefreshing}
          onFeedSummary={handleFlashSummary}
        />
      ) : null}

      {/* Mode 2: AI 资讯 (Same Clean 3-Pane rwb-nc-shell Skeleton as 实时快讯) */}
      {discoveryMode === 'aihot' ? (
        <div className="rwb-aihot-mode" data-discovery-aihot="true">
          {aihotError && !activeAihotDigest && !aihotSummary ? (
            <StateView
              variant="error"
              title="AI 资讯暂不可用"
              action={
                <Button variant="primary" size="sm" onClick={() => loadAihot(aihotKind, true)}>
                  重试
                </Button>
              }
            >
              <p>{aihotError}</p>
            </StateView>
          ) : (
            <>
              {aihotError ? <StatusBanner tone="warning">{aihotError}</StatusBanner> : null}
              {activeAihotDigest?.stale || aihotSummary?.stale ? (
                <StatusBanner tone="warning">
                  AIHOT 远端更新延迟，当前展示缓存快照；可点击右上角刷新重试。
                </StatusBanner>
              ) : null}

              <div className="rwb-nc-shell">
                {/* Left Rail: Period Switcher (日报/周报/月报) + Dynamic Digest Sections */}
                <nav className="rwb-nc-rail" aria-label="AI 资讯周期与栏目" data-aihot-rail="true">
                  <div className="rwb-nc-rail-group is-first">周期</div>
                  {(['daily', 'weekly', 'monthly'] as const).map((k) => (
                    <button
                      key={k}
                      type="button"
                      aria-pressed={aihotKind === k}
                      data-aihot-period={k}
                      className={`rwb-nc-rail-item${aihotKind === k ? ' is-active' : ''}`}
                      onClick={() => {
                        setAihotKind(k);
                        setSelectedAihotSection('全部');
                        if (!aihotDigests[k]) loadAihot(k, false);
                      }}
                    >
                      <span>{k === 'daily' ? '日报' : k === 'weekly' ? '周报' : '月报'}</span>
                    </button>
                  ))}

                  <div className="rwb-nc-rail-group">栏目</div>
                  <button
                    type="button"
                    aria-pressed={selectedAihotSection === '全部'}
                    className={`rwb-nc-rail-item${selectedAihotSection === '全部' ? ' is-active' : ''}`}
                    onClick={() => setSelectedAihotSection('全部')}
                  >
                    <span>全部</span>
                    <span className="rwb-nc-rail-cnt">{aihotTotalCount}</span>
                  </button>
                  {aihotPreparedSections.map((sec) => (
                    <button
                      key={sec.label}
                      type="button"
                      aria-pressed={selectedAihotSection === sec.label}
                      className={`rwb-nc-rail-item${selectedAihotSection === sec.label ? ' is-active' : ''}`}
                      onClick={() => setSelectedAihotSection(sec.label)}
                    >
                      <span className="rwb-nc-rail-label" data-tooltip={sec.label}>
                        {sec.label}
                      </span>
                      <span className="rwb-nc-rail-cnt">{sec.items.length}</span>
                    </button>
                  ))}
                </nav>

                <AihotFeedSection
                  aihotKind={aihotKind}
                  aihotLoading={aihotLoading}
                  activeAihotDigest={activeAihotDigest}
                  aihotSummary={aihotSummary}
                  aihotLead={aihotLead}
                  showAihotHero={showAihotHero}
                  selectedAihotSection={selectedAihotSection}
                  aihotQuery={aihotQuery}
                  visibleAihotSections={visibleAihotSections}
                  aihotHotTopics={aihotHotTopics}
                  onResetFilters={handleResetAihotFilters}
                  onOpenStory={openAihotStory}
                />
              </div>
            </>
          )}
        </div>
      ) : null}

      <AihotStoryDrawer
        open={aihotDrawerOpen}
        loading={aihotStoryLoading}
        error={aihotStoryError}
        story={aihotStory}
        fallbackItem={aihotFallbackItem}
        onClose={handleCloseAihotDrawer}
      />

      <DiscoveryLegacyDrawer props={props} drawerRef={drawerRef} />
    </div>
  );
}

export function IntelNewsWorkspace({ props }: { props: IntelWorkspaceProps }) {
  return <DiscoveryWorkspaceView props={props} />;
}
