import React, { useEffect, useMemo, useState } from 'react';
import { Button, RefreshButton, StatusBanner } from '../../components';
import { ShellIcon } from '../../icons';
import type { HotInsightCluster, IntelWorkspaceProps } from '../../workspace-types';
import { IntelSearchBox } from '../IntelSearchBox';
import {
  IntelNavStrip,
  NEWS_INDUSTRY_SECTORS,
  NEWS_MACRO_SECTORS,
  mapDiscoveryCategoryToInstituteGroup,
  shortSectorLabel,
} from '../intel-shared';
import {
  buildHotClusterHarnessPrompt,
  buildHotComparePrompt,
  buildHotMorningBriefPrompt,
  type HotAihotDrawerState,
  type HotThemeEnrichment,
  type RemoteAihotDigest,
  type RemoteAihotStory,
  type TrackedThemeItem,
} from './hot/hot-helpers';
import { HotClusterDetailView } from './hot/HotClusterDetailView';
import { HotEngineWorkspace } from './hot/HotEngineWorkspace';
import { HotInsightDrawers } from './hot/HotInsightDrawers';
import { HotInsightsList } from './hot/HotInsightsList';

export function HotWorkspaceView({ props }: { props: IntelWorkspaceProps }) {
  const hot = props.hot;
  const [engineMode, setEngineMode] = useState(() => Boolean(hot && hot.view !== 'events'));
  const [activeChannel, setActiveChannel] = useState<string>('全市场');
  const [activeStageFilter, setActiveStageFilter] = useState<string>('all');
  const [sortMode, setSortMode] = useState<'heat' | 'catalyst' | 'excess' | 'pulse'>('heat');
  const [compareIds, setCompareIds] = useState<string[]>([]);
  const [compareDrawerOpen, setCompareDrawerOpen] = useState<boolean>(false);
  const [clusterQuery, setClusterQuery] = useState<string>('');
  const [selectedClusterId, setSelectedClusterId] = useState<string | null>(() => {
    if (typeof window === 'undefined') return null;
    const hash = window.location?.hash || '';
    const qIdx = hash.indexOf('?');
    if (qIdx < 0) return null;
    return new URLSearchParams(hash.slice(qIdx + 1)).get('theme');
  });
  const [refKindFilter, setRefKindFilter] = useState<string>('全部');
  const [detailRightTab, setDetailRightTab] = useState<'events' | 'reports' | 'wechat'>('events');
  const [trackedMap, setTrackedMap] = useState<Record<string, TrackedThemeItem>>({});
  const [trackingBusyId, setTrackingBusyId] = useState<string | null>(null);
  const [enrichmentMap, setEnrichmentMap] = useState<
    Record<string, { loading: boolean; data: HotThemeEnrichment | null; error: string }>
  >({});
  const [aihotDrawer, setAihotDrawer] = useState<HotAihotDrawerState>({
    open: false,
    mode: 'digest',
    kind: 'daily',
    loading: false,
    digest: null,
    story: null,
    error: '',
  });

  useEffect(() => {
    if (hot && hot.view !== 'events') {
      setEngineMode(true);
    }
  }, [hot?.view]);

  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return undefined;
    const syncThemeFromHash = () => {
      const hash = window.location?.hash || '';
      const qIdx = hash.indexOf('?');
      if (qIdx < 0) return;
      const themeParam = new URLSearchParams(hash.slice(qIdx + 1)).get('theme');
      if (themeParam) {
        setEngineMode(false);
        setSelectedClusterId(themeParam);
      }
    };
    window.addEventListener('hashchange', syncThemeFromHash);
    return () => window.removeEventListener('hashchange', syncThemeFromHash);
  }, []);

  useEffect(() => {
    if (typeof fetch !== 'function') return undefined;
    let cancelled = false;
    void fetch('/api/research/hot/tracked', {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    })
      .then((res) => (res.ok ? res.json() : null))
      .then((json) => {
        if (cancelled || !json || !Array.isArray(json.items)) return;
        const map: Record<string, TrackedThemeItem> = {};
        for (const item of json.items as TrackedThemeItem[]) {
          if (item?.theme_id) map[item.theme_id] = item;
        }
        setTrackedMap(map);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [hot?.insights?.retrievedAt]);

  const loadThemeEnrichment = (themeId: string, forceRefresh = false) => {
    setEnrichmentMap((prev) => ({
      ...prev,
      [themeId]: {
        loading: true,
        data: prev[themeId]?.data || null,
        error: '',
      },
    }));
    void fetch(
      `/api/research/hot/insights/${encodeURIComponent(themeId)}/enrich?refresh=${forceRefresh ? 'true' : 'false'}`,
      { credentials: 'same-origin', headers: { Accept: 'application/json' } },
    )
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return (await res.json()) as HotThemeEnrichment;
      })
      .then((data) => {
        setEnrichmentMap((prev) => ({
          ...prev,
          [themeId]: { loading: false, data, error: '' },
        }));
      })
      .catch(() => {
        setEnrichmentMap((prev) => ({
          ...prev,
          [themeId]: {
            loading: false,
            data: prev[themeId]?.data || null,
            error: '卖方增强资料加载失败，可稍后重试。',
          },
        }));
      });
  };

  useEffect(() => {
    if (!selectedClusterId) return;
    const existing = enrichmentMap[selectedClusterId];
    if (!existing) {
      loadThemeEnrichment(selectedClusterId, false);
    }
  }, [selectedClusterId]);

  const toggleTrackCluster = (cluster: HotInsightCluster) => {
    const isTracked = Boolean(trackedMap[cluster.id]);
    setTrackingBusyId(cluster.id);
    if (isTracked) {
      void fetch(`/api/research/hot/tracked/${encodeURIComponent(cluster.id)}`, {
        method: 'DELETE',
        credentials: 'same-origin',
        headers: { 'X-Research-User-Action': '?1' },
      })
        .then((res) => {
          if (!res.ok) throw new Error();
          setTrackedMap((prev) => {
            const next = { ...prev };
            delete next[cluster.id];
            return next;
          });
        })
        .catch(() => {})
        .finally(() => setTrackingBusyId(null));
    } else {
      void fetch('/api/research/hot/tracked', {
        method: 'POST',
        credentials: 'same-origin',
        headers: {
          'Content-Type': 'application/json',
          'X-Research-User-Action': '?1',
        },
        body: JSON.stringify({
          theme_id: cluster.id,
          name: cluster.name,
          baseline_return_5d: cluster.market?.return5d ?? null,
          baseline_doc_count: cluster.docCount || 0,
          beneficiaries: cluster.beneficiaries.slice(0, 6).map((b) => ({
            symbol: b.symbol,
            name: b.name,
          })),
          milestones: cluster.milestones.slice(0, 4),
        }),
      })
        .then(async (res) => {
          if (!res.ok) throw new Error();
          const json = await res.json();
          if (json?.item?.theme_id) {
            setTrackedMap((prev) => ({ ...prev, [json.item.theme_id]: json.item }));
          }
        })
        .catch(() => {})
        .finally(() => setTrackingBusyId(null));
    }
  };

  const openAihotDigest = (kind: 'daily' | 'weekly' | 'monthly' = 'daily') => {
    setAihotDrawer({
      open: true,
      mode: 'digest',
      kind,
      loading: true,
      digest: null,
      story: null,
      error: '',
    });
    void fetch(`/api/research/hot/aihot/digest?kind=${kind}`, {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return (await res.json()) as RemoteAihotDigest;
      })
      .then((digest) => {
        setAihotDrawer((prev) => ({ ...prev, loading: false, digest, error: '' }));
      })
      .catch(() => {
        setAihotDrawer((prev) => ({
          ...prev,
          loading: false,
          error: 'AIHOT 远程简报加载失败，请稍后重试。',
        }));
      });
  };

  const openAihotStory = (storyId: string) => {
    setAihotDrawer((prev) => ({
      ...prev,
      open: true,
      mode: 'story',
      loading: true,
      story: null,
      error: '',
    }));
    void fetch(`/api/research/hot/aihot/story/${encodeURIComponent(storyId)}`, {
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
    })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        return (await res.json()) as RemoteAihotStory;
      })
      .then((story) => {
        setAihotDrawer((prev) => ({ ...prev, loading: false, story, error: '' }));
      })
      .catch(() => {
        setAihotDrawer((prev) => ({
          ...prev,
          loading: false,
          error: 'AIHOT 故事时间线加载失败，请稍后重试。',
        }));
      });
  };

  if (!hot) return null;

  const insights = hot.insights;
  const watchlistItems = hot.watchlistItems || [];
  const allClusters = insights?.clusters || [];
  const watchlistExactMatch = (c: HotInsightCluster): boolean => {
    if (!watchlistItems.length) return false;
    const benCodes = new Set(c.beneficiaries.map((b) => b.symbol.toUpperCase()));
    const benBases = new Set(c.beneficiaries.map((b) => b.symbol.split('.')[0].toUpperCase()));
    return watchlistItems.some((w) => {
      const norm = w.asset.toUpperCase();
      const base = norm.split('.')[0];
      return benCodes.has(norm) || (base.length >= 5 && benBases.has(base));
    });
  };
  const watchlistMatchCluster = (c: HotInsightCluster): boolean => {
    if (trackedMap[c.id]) return true;
    if (watchlistExactMatch(c)) return true;
    if (!watchlistItems.length) return false;
    const text = `${c.name} ${c.title} ${c.thesis} ${c.beneficiaries.map((b) => `${b.symbol} ${b.name}`).join(' ')}`.toLowerCase();
    return watchlistItems.some((w) => w.name.length >= 2 && text.includes(w.name.toLowerCase()));
  };
  const watchlistClusterCount = allClusters.filter(watchlistMatchCluster).length;
  const channelFilteredClusters = allClusters.filter((c) => {
    if (activeChannel === '自选' && !watchlistMatchCluster(c)) return false;
    if (
      activeChannel !== '全市场' &&
      activeChannel !== '自选' &&
      !c.channelBuckets.includes(activeChannel)
    ) {
      return false;
    }
    const q = clusterQuery.trim().toLowerCase();
    if (q) {
      const hay = `${c.name} ${c.title} ${c.thesis} ${c.chainRaw || ''} ${c.beneficiaries.map((b) => `${b.symbol} ${b.name}`).join(' ')}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
  const stageCounts = {
    catalyst_start: channelFilteredClusters.filter((c) => c.tradingStage?.code === 'catalyst_start').length,
    main_trend: channelFilteredClusters.filter((c) => c.tradingStage?.code === 'main_trend').length,
    high_divergence: channelFilteredClusters.filter((c) => c.tradingStage?.code === 'high_divergence').length,
    cooling: channelFilteredClusters.filter((c) => c.tradingStage?.code === 'cooling').length,
  };
  const filteredClusters = channelFilteredClusters
    .filter((c) => activeStageFilter === 'all' || c.tradingStage?.code === activeStageFilter)
    .sort((a, b) => {
      if (activeChannel === '自选') {
        const aTracked = trackedMap[a.id] ? 1 : 0;
        const bTracked = trackedMap[b.id] ? 1 : 0;
        if (aTracked !== bTracked) return bTracked - aTracked;
      }
      if (sortMode === 'catalyst') {
        const diff = (b.catalystPriority ?? 50) - (a.catalystPriority ?? 50);
        if (diff !== 0) return diff;
      } else if (sortMode === 'excess') {
        const aEx = a.market?.excess5d ?? a.market?.return5d ?? -999;
        const bEx = b.market?.excess5d ?? b.market?.return5d ?? -999;
        if (bEx !== aEx) return bEx - aEx;
      } else if (sortMode === 'pulse') {
        const diff = (b.recentFlashCount || 0) - (a.recentFlashCount || 0);
        if (diff !== 0) return diff;
      }
      return b.heatScore - a.heatScore;
    });
  const selectedCluster = selectedClusterId
    ? allClusters.find((c) => c.id === selectedClusterId) || null
    : null;
  const selectedEnrichment = selectedCluster ? enrichmentMap[selectedCluster.id] : undefined;
  const activeBriefings = useMemo(
    () => (insights?.briefings || []).filter((b) => (b.items?.length || 0) > 0),
    [insights?.briefings],
  );
  const triggerHotHarness = (cluster: HotInsightCluster) => {
    if (typeof window === 'undefined' || typeof window.dispatchEvent !== 'function') return;
    const enrichData = enrichmentMap[cluster.id]?.data || null;
    window.dispatchEvent(
      new CustomEvent('rwb:harness-open', {
        detail: {
          groupId: mapDiscoveryCategoryToInstituteGroup(cluster.name || cluster.group),
          prompt: buildHotClusterHarnessPrompt(cluster, enrichData),
          statusMessage: `已带入热点主线「${cluster.name}」四维上下文到 Harness 深度推演（未自动发送）`,
        },
      }),
    );
  };
  const triggerQuickHarnessPrompt = (title: string, context: string, groupHint?: string) => {
    if (typeof window === 'undefined' || typeof window.dispatchEvent !== 'function') return;
    window.dispatchEvent(
      new CustomEvent('rwb:harness-open', {
        detail: {
          groupId: mapDiscoveryCategoryToInstituteGroup(groupHint || title),
          prompt: `请基于以下投研线索做买方影响评估与受益/受损标的拆解：\n- 线索标题：${title}\n- 关键内容：${context}\n请给出产业链传导路径、预期差及后续验证指标。`,
          statusMessage: `已带入「${title.slice(0, 20)}」到 Harness 推演（未自动发送）`,
        },
      }),
    );
  };
  const toggleCompareCluster = (themeId: string) => {
    setCompareIds((prev) => {
      if (prev.includes(themeId)) return prev.filter((id) => id !== themeId);
      if (prev.length >= 3) return [...prev.slice(1), themeId];
      return [...prev, themeId];
    });
  };
  const compareClusters = useMemo(
    () =>
      compareIds
        .map((id) => allClusters.find((c) => c.id === id))
        .filter((c): c is HotInsightCluster => Boolean(c)),
    [compareIds, allClusters],
  );
  const triggerMorningBriefHarness = () => {
    if (typeof window === 'undefined' || typeof window.dispatchEvent !== 'function') return;
    window.dispatchEvent(
      new CustomEvent('rwb:harness-open', {
        detail: {
          groupId: 'strategy',
          prompt: buildHotMorningBriefPrompt(allClusters, activeBriefings),
          statusMessage: '已打包今日全市场 27 条主线全景与甜点区到 Harness 晨会简报（未自动发送）',
        },
      }),
    );
  };
  const triggerCompareHarness = () => {
    if (typeof window === 'undefined' || typeof window.dispatchEvent !== 'function' || compareClusters.length < 2) return;
    window.dispatchEvent(
      new CustomEvent('rwb:harness-open', {
        detail: {
          groupId: 'strategy',
          prompt: buildHotComparePrompt(compareClusters),
          statusMessage: `已带入 ${compareClusters.map((c) => c.name).join(' vs ')} 横向赔率对比到 Harness（未自动发送）`,
        },
      }),
    );
  };

  const hotInitialLoading = Boolean(hot.insightsLoading || props.loading) && !allClusters.length;
  const hotChannelCountMap = useMemo(() => {
    const map = new Map<string, number>();
    for (const ch of insights?.channels || []) {
      map.set(ch.id, ch.count);
    }
    return map;
  }, [insights?.channels]);
  const hotMacroChannels = NEWS_MACRO_SECTORS.filter(
    (sec) => (hotChannelCountMap.get(sec) || 0) > 0,
  );
  const hotIndustryChannels = NEWS_INDUSTRY_SECTORS.filter(
    (sec) => (hotChannelCountMap.get(sec) || 0) > 0,
  );
  const hotOtherCount = hotChannelCountMap.get('其他') || 0;

  return (
    <section
      className={engineMode || hot.view !== 'events' ? 'hot-reader rwb-hot-page' : 'rwb-hot-page'}
      data-hot-workspace="true"
      aria-busy={Boolean(props.loading || hot.insightsLoading)}
    >
      {engineMode || hot.view !== 'events' ? (
        <div className="rwb-sticky-page-head">
          <header className="page-header">
            <div>
              <h1>本地热点与事件引擎</h1>
              <p className="muted">共享事实与原文，按研究方向判断重要性。</p>
            </div>
            <div className="rwb-hot-header-actions">
              <Button
                variant="secondary"
                size="sm"
                data-hot-action="refresh-insights"
                disabled={Boolean(hot.insightsLoading || props.loading)}
                onClick={() =>
                  props.onHotAction ? props.onHotAction('refresh') : props.onRefresh?.()
                }
              >
                <ShellIcon name="restore" />
                刷新
              </Button>
              <Button variant="primary" size="sm" onClick={() => setEngineMode(false)}>
                返回热点洞察
              </Button>
            </div>
          </header>
        </div>
      ) : null}

      <IntelNavStrip tabs={props.navTabs} />

      {!engineMode && hot.view === 'events' ? (
        <div className="rwb-hot-insights-root" data-hot-insights="true">
          {hot.insightsError ? <StatusBanner tone="warning">{hot.insightsError}</StatusBanner> : null}

          <div className="rwb-wl-subnav" role="group" aria-label="热点研究所分类">
            <div className="rwb-wl-subnav-links rwb-wl-subnav-scroll">
              <button
                type="button"
                className={`rwb-wl-subnav-tab${activeChannel === '全市场' ? ' is-active' : ''}`}
                aria-pressed={activeChannel === '全市场'}
                onClick={() => {
                  setActiveChannel('全市场');
                  setSelectedClusterId(null);
                }}
              >
                全部
                {!hotInitialLoading ? (
                  <span className="rwb-wl-subnav-cnt">{allClusters.length}</span>
                ) : null}
              </button>
              <button
                type="button"
                className={`rwb-wl-subnav-tab${activeChannel === '自选' ? ' is-active' : ''}`}
                aria-pressed={activeChannel === '自选'}
                onClick={() => {
                  setActiveChannel('自选');
                  setSelectedClusterId(null);
                }}
              >
                自选 / 追踪
                {!hotInitialLoading && watchlistClusterCount > 0 ? (
                  <span className="rwb-wl-subnav-cnt">{watchlistClusterCount}</span>
                ) : null}
              </button>

              {hotMacroChannels.length > 0 ? (
                <span className="rwb-news-sector-sep" aria-hidden="true" />
              ) : null}
              {hotMacroChannels.map((sec) => (
                <button
                  key={sec}
                  type="button"
                  title={sec}
                  aria-label={sec}
                  className={`rwb-wl-subnav-tab${activeChannel === sec ? ' is-active' : ''}`}
                  aria-pressed={activeChannel === sec}
                  onClick={() => {
                    setActiveChannel(sec);
                    setSelectedClusterId(null);
                  }}
                >
                  {shortSectorLabel(sec)}
                  <span className="rwb-wl-subnav-cnt">{hotChannelCountMap.get(sec) || 0}</span>
                </button>
              ))}

              {hotIndustryChannels.length > 0 ? (
                <span className="rwb-news-sector-sep" aria-hidden="true" />
              ) : null}
              {hotIndustryChannels.map((sec) => (
                <button
                  key={sec}
                  type="button"
                  title={sec}
                  aria-label={sec}
                  className={`rwb-wl-subnav-tab${activeChannel === sec ? ' is-active' : ''}`}
                  aria-pressed={activeChannel === sec}
                  onClick={() => {
                    setActiveChannel(sec);
                    setSelectedClusterId(null);
                  }}
                >
                  {shortSectorLabel(sec)}
                  <span className="rwb-wl-subnav-cnt">{hotChannelCountMap.get(sec) || 0}</span>
                </button>
              ))}

              {hotOtherCount > 0 ? (
                <button
                  type="button"
                  className={`rwb-wl-subnav-tab${activeChannel === '其他' ? ' is-active' : ''}`}
                  aria-pressed={activeChannel === '其他'}
                  onClick={() => {
                    setActiveChannel('其他');
                    setSelectedClusterId(null);
                  }}
                >
                  其他
                  <span className="rwb-wl-subnav-cnt">{hotOtherCount}</span>
                </button>
              ) : null}

              {hotInitialLoading ? (
                <>
                  <span className="rwb-news-sector-sep" aria-hidden="true" />
                  <span className="rwb-skel rwb-skel-tab" aria-hidden="true" />
                  <span className="rwb-skel rwb-skel-tab is-wide" aria-hidden="true" />
                  <span className="rwb-skel rwb-skel-tab" aria-hidden="true" />
                  <span className="rwb-skel rwb-skel-tab is-wide" aria-hidden="true" />
                </>
              ) : null}
            </div>
            <div className="rwb-wl-subnav-right">
              <IntelSearchBox
                scope="hot"
                value={clusterQuery}
                ariaLabel="筛选热点主线"
                placeholder="搜索主线 / 产业链 / 标的…"
                onChange={(next) => setClusterQuery(next)}
              />
              <RefreshButton
                iconOnly
                size="md"
                loading={Boolean(hot.insightsLoading || props.loading)}
                data-hot-action="refresh-insights"
                aria-label={hot.insightsLoading ? '正在刷新热点洞察' : '刷新热点洞察'}
                title="刷新热点洞察"
                onClick={() =>
                  props.onHotAction ? props.onHotAction('refresh-insights') : props.onRefresh?.()
                }
              />
              {hot.statusState === 'ready' ? (
                <button
                  type="button"
                  className="rwb-wl-text-toggle rwb-hot-engine-more"
                  title="本地热点引擎管理（高级）"
                  aria-label="本地热点引擎管理"
                  onClick={() => setEngineMode(true)}
                >
                  ⋯
                </button>
              ) : null}
            </div>
          </div>


          {!selectedCluster ? (
            <HotInsightsList
              hotInitialLoading={hotInitialLoading}
              channelFilteredClusters={channelFilteredClusters}
              filteredClusters={filteredClusters}
              stageCounts={stageCounts}
              activeChannel={activeChannel}
              setActiveChannel={setActiveChannel}
              activeStageFilter={activeStageFilter}
              setActiveStageFilter={setActiveStageFilter}
              sortMode={sortMode}
              setSortMode={setSortMode}
              clusterQuery={clusterQuery}
              setClusterQuery={setClusterQuery}
              compareIds={compareIds}
              setCompareIds={setCompareIds}
              compareClusters={compareClusters}
              toggleCompareCluster={toggleCompareCluster}
              setCompareDrawerOpen={setCompareDrawerOpen}
              setSelectedClusterId={setSelectedClusterId}
              setRefKindFilter={setRefKindFilter}
              setDetailRightTab={setDetailRightTab}
              trackedMap={trackedMap}
              trackingBusyId={trackingBusyId}
              toggleTrackCluster={toggleTrackCluster}
              watchlistExactMatch={watchlistExactMatch}
              activeBriefings={activeBriefings}
              openAihotDigest={openAihotDigest}
              openAihotStory={openAihotStory}
              triggerHotHarness={triggerHotHarness}
              triggerQuickHarnessPrompt={triggerQuickHarnessPrompt}
              triggerMorningBriefHarness={triggerMorningBriefHarness}
            />
          ) : (
            <HotClusterDetailView
              allClusters={allClusters}
              selectedCluster={selectedCluster}
              selectedEnrichment={selectedEnrichment}
              refKindFilter={refKindFilter}
              setRefKindFilter={setRefKindFilter}
              detailRightTab={detailRightTab}
              setDetailRightTab={setDetailRightTab}
              setSelectedClusterId={setSelectedClusterId}
              trackedMap={trackedMap}
              trackingBusyId={trackingBusyId}
              toggleTrackCluster={toggleTrackCluster}
              loadThemeEnrichment={loadThemeEnrichment}
              triggerHotHarness={triggerHotHarness}
              triggerQuickHarnessPrompt={triggerQuickHarnessPrompt}
            />
          )}

          <HotInsightDrawers
            compareDrawerOpen={compareDrawerOpen}
            setCompareDrawerOpen={setCompareDrawerOpen}
            compareClusters={compareClusters}
            triggerCompareHarness={triggerCompareHarness}
            setSelectedClusterId={setSelectedClusterId}
            setRefKindFilter={setRefKindFilter}
            setDetailRightTab={setDetailRightTab}
            aihotDrawer={aihotDrawer}
            setAihotDrawer={setAihotDrawer}
            openAihotDigest={openAihotDigest}
          />
        </div>
      ) : (
        <HotEngineWorkspace hot={hot} props={props} />
      )}
    </section>
  );
}
