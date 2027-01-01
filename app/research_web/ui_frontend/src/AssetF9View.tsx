import React, { lazy, useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  Badge,
  Button,
  GlassModal,
  RefreshButton,
  StateView,
  StatusBanner,
  TightSelect,
} from './components';
import { ShellIcon } from './icons';
import { DomainLazyPane, DomainModuleShell, domainFetchJson } from './vibe/DomainModuleShell';
import { sanitizeHref } from './workspace-utils';
import {
  FIN_PERIOD_FILTERS,
  buildF9ViewModel,
  buildStatementFreshnessNotice,
  computeSevenDimensionResonance,
  filterFinancialRows,
  fmtDate,
  fmtPct,
  fmtReportAmount,
  safeExternalHref,
  tabsForAssetType,
  toNum,
  type F9DataHubSnapshot,
  type F9FeedTab,
  type F9FinPeriodId,
  type F9Mode,
  type F9PitInsights,
  type F9TabId,
  type F9WatchlistEntry,
} from './asset-f9-model';
import { dispatchFinGPT, isEditableTarget, modalBlocksKey } from './assets/f9/f9-helpers';
import { F9ArticleList, F9Table, type F9ArticleItem } from './assets/f9/F9Primitives';
import { F9EChartsCanvas } from './assets/f9/F9Charts';
import { F9ResonanceGrid } from './assets/f9/F9ResonanceGrid';
import { F9OverviewTab } from './assets/f9/F9OverviewTab';
import { F9PitTab } from './assets/f9/F9PitTab';
import { F9CapitalTab } from './assets/f9/F9CapitalTab';
import {
  F9DistributionsTab,
  F9HoldersTab,
  F9HoldingsTab,
} from './assets/f9/F9FundAndHoldersTabs';
import { F9MaterialsTab } from './assets/f9/F9MaterialsTab';
import { F9ResearchTab } from './assets/f9/F9ResearchTab';
import './styles/asset-f9.css';

const LazyDeepResearchCenter = lazy(() => import('./rsi600/DeepResearchCenter'));

export interface AssetF9ViewProps {
  symbol: string;
  assetType?: string;
  snapshot?: F9DataHubSnapshot | null;
  watchlists?: F9WatchlistEntry[];
  mode?: F9Mode;
  activeTab?: F9TabId;
  resonanceOpen?: boolean;
  onModeChange?: (mode: F9Mode) => void;
  onTabChange?: (tab: F9TabId) => void;
  onResonanceOpenChange?: (open: boolean) => void;
  onToggleWatchlist?: (payload: {
    watchlistId: string;
    asset: string;
    name: string;
    remove: boolean;
  }) => Promise<boolean | void> | boolean | void;
  onCreateWatchlist?: (payload: {
    groupName: string;
    asset: string;
    name: string;
  }) => Promise<boolean | void> | boolean | void;
  onRefresh?: () => Promise<void> | void;
  onLoadTopic?: (topic: string, options?: { refresh?: boolean }) => Promise<unknown> | void;
  onLoadMore?: (topic: string) => Promise<unknown> | void;
  onCloseRestore?: () => void;
}

export function AssetF9View({
  symbol,
  assetType,
  snapshot = null,
  watchlists = [],
  mode: controlledMode,
  activeTab: controlledTab,
  resonanceOpen: controlledResonanceOpen,
  onModeChange,
  onTabChange,
  onResonanceOpenChange,
  onToggleWatchlist,
  onCreateWatchlist,
  onRefresh,
  onLoadTopic,
  onLoadMore,
  onCloseRestore,
}: AssetF9ViewProps) {
  const [internalMode, setInternalMode] = useState<F9Mode>('f5');
  const [internalTab, setInternalTab] = useState<F9TabId>('overview');
  const [internalResonanceOpen, setInternalResonanceOpen] = useState(false);
  const [feedTab, setFeedTab] = useState<F9FeedTab>('news');
  const [finPeriod, setFinPeriod] = useState<F9FinPeriodId>('all');
  const [starMenuOpen, setStarMenuOpen] = useState(false);
  const [starBusyId, setStarBusyId] = useState('');
  const [newWatchlistName, setNewWatchlistName] = useState('');
  const [refreshing, setRefreshing] = useState(false);
  const [pitCache, setPitCache] = useState<{ symbol: string; data: F9PitInsights | null }>({
    symbol: '',
    data: null,
  });
  const [pitLoading, setPitLoading] = useState(false);
  const [pitError, setPitError] = useState('');
  const [layerBox, setLayerBox] = useState<{
    top: number;
    left: number;
    width: number;
    height: number;
  } | null>(null);

  const barRef = useRef<HTMLElement | null>(null);
  const starWrapRef = useRef<HTMLDivElement | null>(null);
  const bodyRef = useRef<HTMLDivElement | null>(null);
  const lastPrefetchSymbolRef = useRef('');
  const pitSeqRef = useRef(0);
  const pitAbortRef = useRef<AbortController | null>(null);
  const pitAttemptedSymbolRef = useRef('');

  const effectiveMode: F9Mode = controlledMode ?? internalMode;
  const effectiveResonanceOpen: boolean = controlledResonanceOpen ?? internalResonanceOpen;

  const dh = useMemo<F9DataHubSnapshot>(() => {
    const base = snapshot && typeof snapshot === 'object' ? snapshot : {};
    return {
      ...base,
      symbol: base.symbol || symbol,
      assetType: base.assetType || assetType || 'stock',
    };
  }, [snapshot, symbol, assetType]);

  const model = useMemo(() => buildF9ViewModel(dh, symbol), [dh, symbol]);
  const activeTabs = useMemo(() => tabsForAssetType(model.assetType, model.symbol), [model.assetType, model.symbol]);

  const rawTab: F9TabId = controlledTab ?? internalTab;
  const effectiveTab: F9TabId = activeTabs.some((t) => t.id === rawTab) ? rawTab : 'overview';

  const setMode = useCallback(
    (nextMode: F9Mode, restoreChart = false) => {
      if (controlledMode === undefined) setInternalMode(nextMode);
      onModeChange?.(nextMode);
      if (nextMode === 'f5' && restoreChart) {
        onCloseRestore?.();
      }
    },
    [controlledMode, onModeChange, onCloseRestore],
  );

  const setTab = useCallback(
    (nextTab: F9TabId) => {
      const valid = activeTabs.some((t) => t.id === nextTab) ? nextTab : 'overview';
      if (controlledTab === undefined) setInternalTab(valid);
      onTabChange?.(valid);
    },
    [activeTabs, controlledTab, onTabChange],
  );

  const setResonanceOpen = useCallback(
    (next: boolean) => {
      if (controlledResonanceOpen === undefined) setInternalResonanceOpen(next);
      onResonanceOpenChange?.(next);
    },
    [controlledResonanceOpen, onResonanceOpenChange],
  );

  const safeLoadTopic = useCallback(
    (topic: string, options?: { refresh?: boolean }) => {
      if (typeof onLoadTopic !== 'function') return;
      try {
        const res = options ? onLoadTopic(topic, options) : onLoadTopic(topic);
        if (res && typeof (res as Promise<unknown>).catch === 'function') {
          void (res as Promise<unknown>).catch(() => {
            // Swallow async topic load errors; DataHub stores error state
          });
        }
      } catch {
        // Guard synchronous throw from caller
      }
    },
    [onLoadTopic],
  );

  const loadPitInsights = useCallback((sym: string, { force = false } = {}) => {
    const clean = String(sym || '').trim();
    if (!clean || typeof globalThis.fetch !== 'function') return;
    const changed = pitAttemptedSymbolRef.current !== clean;
    if (!force && !changed) return;

    if (pitAbortRef.current) {
      try {
        pitAbortRef.current.abort();
      } catch {
        // Ignore abort errors
      }
      pitAbortRef.current = null;
    }

    pitAttemptedSymbolRef.current = clean;
    const seq = ++pitSeqRef.current;
    const controller = typeof AbortController === 'function' ? new AbortController() : null;
    pitAbortRef.current = controller;
    if (changed) {
      setPitCache({ symbol: clean, data: null });
    }
    setPitLoading(true);
    setPitError('');

    void globalThis
      .fetch(`/api/research/assets/pit-insights?asset=${encodeURIComponent(clean)}`, {
        headers: { Accept: 'application/json' },
        ...(controller ? { signal: controller.signal } : {}),
      })
      .then((resp) => (resp.ok ? resp.json() : Promise.reject(new Error(`HTTP ${resp.status}`))))
      .then((data: F9PitInsights) => {
        if (seq !== pitSeqRef.current) return;
        setPitCache({ symbol: clean, data });
        setPitError('');
      })
      .catch((err: unknown) => {
        if (seq !== pitSeqRef.current) return;
        if (err && typeof err === 'object' && 'name' in err && (err as { name?: string }).name === 'AbortError') {
          return;
        }
        const msg = err instanceof Error && err.message ? err.message : 'PIT 实证接口暂不可用';
        setPitError(msg);
      })
      .finally(() => {
        if (seq !== pitSeqRef.current) return;
        if (pitAbortRef.current === controller) pitAbortRef.current = null;
        setPitLoading(false);
      });
  }, []);

  // Cancel in-flight PIT request on unmount
  useEffect(() => {
    return () => {
      pitSeqRef.current += 1;
      try {
        pitAbortRef.current?.abort();
      } catch {
        // Ignore abort error
      }
      pitAbortRef.current = null;
    };
  }, []);

  // Sync body classes for asset pinned bar & F9 open state
  useEffect(() => {
    if (typeof document === 'undefined' || !document.body?.classList) return;
    document.body.classList.add?.('rwb-asset-pinned-on');
    document.body.classList.add?.('rwb-asset-bar-inline');
    return () => {
      document.body.classList.remove?.('rwb-asset-pinned-on');
      document.body.classList.remove?.('rwb-asset-bar-inline');
      document.body.classList.remove?.('rwb-asset-f9-open');
      document.documentElement?.style?.removeProperty?.('--rwb-asset-pinned-h');
    };
  }, []);

  useEffect(() => {
    if (typeof document === 'undefined' || !document.body?.classList) return;
    document.body.classList.toggle?.('rwb-asset-f9-open', effectiveMode === 'f9');
  }, [effectiveMode]);

  // Measure `#main` and pinned bar to overlay `#rwb-asset-f9-layer` cleanly without unmounting K-line
  useLayoutEffect(() => {
    if (effectiveMode !== 'f9') {
      setLayerBox(null);
      return;
    }
    const measure = () => {
      if (typeof document === 'undefined') return;
      const main = document.getElementById('main');
      if (!main || typeof main.getBoundingClientRect !== 'function') {
        setLayerBox(null);
        return;
      }
      const rect = main.getBoundingClientRect();
      if (!rect || rect.width <= 0 || rect.height <= 0) {
        setLayerBox(null);
        return;
      }
      const barRect = barRef.current?.getBoundingClientRect?.();
      const barH = Math.round(barRect?.height || 38);
      const top = Math.max(0, Math.round(barRect && barRect.bottom > rect.top ? barRect.bottom : rect.top + barH));
      const left = Math.max(0, Math.round(rect.left));
      const width = Math.max(0, Math.round(rect.width));
      const height = Math.max(0, Math.round(rect.top + rect.height - top));
      setLayerBox((prev) =>
        prev && prev.top === top && prev.left === left && prev.width === width && prev.height === height
          ? prev
          : { top, left, width, height },
      );
    };
    measure();
    let ro: ResizeObserver | null = null;
    if (typeof ResizeObserver !== 'undefined') {
      ro = new ResizeObserver(measure);
      const main = document.getElementById('main');
      if (main) ro.observe(main);
      if (barRef.current) ro.observe(barRef.current);
    }
    window?.addEventListener?.('resize', measure);
    window?.addEventListener?.('scroll', measure, { passive: true, capture: true });
    return () => {
      ro?.disconnect();
      window?.removeEventListener?.('resize', measure);
      window?.removeEventListener?.('scroll', measure, true);
    };
  }, [effectiveMode]);

  // Reset F9 body scrollTop on tab or symbol navigation (preserve on live quote updates)
  useEffect(() => {
    if (effectiveMode === 'f9' && bodyRef.current) {
      bodyRef.current.scrollTop = 0;
    }
  }, [effectiveMode, effectiveTab, model.symbol]);

  // Trigger lazy topic data loads when F9 tab opens/changes
  useEffect(() => {
    if (effectiveMode !== 'f9' || !model.symbol) return;
    const type = model.assetType;
    if (type === 'fund' || type === 'etf') {
      if (effectiveTab === 'overview' && !dh.loadedTopics?.holdings) {
        safeLoadTopic('holdings');
        return;
      }
      if ((effectiveTab === 'holdings' || effectiveTab === 'distributions') && !dh.loadedTopics?.[effectiveTab]) {
        safeLoadTopic(effectiveTab);
      }
      return;
    }
    if (type === 'index' && effectiveTab === 'materials' && !dh.loadedTopics?.materials) safeLoadTopic('materials');
    if (type !== 'stock') return;
    if (/\.(HK|US)$/.test(model.symbol) && effectiveTab === 'overview') return;
    if (effectiveTab === 'overview') {
      if (lastPrefetchSymbolRef.current !== model.symbol) {
        lastPrefetchSymbolRef.current = model.symbol;
        if (!dh.loadedTopics?.news) safeLoadTopic('news');
        if (!dh.loadedTopics?.announcements) safeLoadTopic('announcements');
        if (!dh.loadedTopics?.holders) safeLoadTopic('holders');
      }
      return;
    }
    if (effectiveTab === 'pit') {
      if (!dh.pitInsights) {
        loadPitInsights(model.symbol, { force: false });
      }
      return;
    }
    if (!dh.loadedTopics?.[effectiveTab]) {
      safeLoadTopic(effectiveTab);
    }
  }, [effectiveMode, effectiveTab, model.symbol, model.assetType, dh.loadedTopics, dh.pitInsights, safeLoadTopic, loadPitInsights]);

  // Prefetch missing topics + PIT when 7D Resonance modal opens
  useEffect(() => {
    if (!effectiveResonanceOpen || !model.symbol) return;
    for (const topic of ['financials', 'capital', 'announcements', 'news', 'research']) {
      if (!dh.loadedTopics?.[topic]) safeLoadTopic(topic);
    }
    if (!dh.pitInsights) {
      loadPitInsights(model.symbol, { force: false });
    }
  }, [effectiveResonanceOpen, model.symbol, dh.loadedTopics, dh.pitInsights, safeLoadTopic, loadPitInsights]);

  // Outside click closes star watchlist popover
  useEffect(() => {
    if (!starMenuOpen) return;
    const onDocMouseDown = (event: MouseEvent) => {
      if (starWrapRef.current?.contains(event.target as Node)) return;
      setStarMenuOpen(false);
    };
    document.addEventListener('mousedown', onDocMouseDown);
    return () => document.removeEventListener('mousedown', onDocMouseDown);
  }, [starMenuOpen]);

  // F9 / F5 / Escape keyboard shortcuts with strict `.rwb-settings-modal` open guard
  useEffect(() => {
    if (typeof window === 'undefined' || typeof window.addEventListener !== 'function') return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      if (typeof document !== 'undefined' && document.querySelector?.('.rwb-settings-modal')) return;
      if (isEditableTarget(event.target)) return;
      if (event.key === 'Escape' && effectiveResonanceOpen) {
        event.preventDefault();
        setResonanceOpen(false);
        return;
      }
      if (typeof document !== 'undefined' && modalBlocksKey(document)) return;
      if (
        event.key === 'F9' &&
        (event.shiftKey ||
          event.isComposing ||
          (typeof document !== 'undefined' && document.querySelector?.('.rwb-gqs-popup:not([hidden])')))
      ) {
        return;
      }
      if (event.key === 'Escape' && starMenuOpen) {
        event.preventDefault();
        setStarMenuOpen(false);
        return;
      }
      if (event.key === 'F9') {
        event.preventDefault();
        if (effectiveMode === 'f9') setMode('f5', true);
        else setMode('f9', false);
      } else if (event.key === 'F5' && effectiveMode === 'f9') {
        event.preventDefault();
        setMode('f5', true);
      } else if (event.key === 'Escape' && effectiveMode === 'f9') {
        event.preventDefault();
        setMode('f5', true);
      }
    };
    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [effectiveMode, effectiveResonanceOpen, starMenuOpen, setMode, setResonanceOpen]);

  const effectivePitInsights: F9PitInsights | null =
    pitCache.symbol === model.symbol && pitCache.data ? pitCache.data : dh.pitInsights ?? null;
  const effectivePitLoading =
    pitCache.symbol === model.symbol ? pitLoading : Boolean(dh.pitLoading);
  const effectivePitError =
    pitCache.symbol === model.symbol && pitError ? pitError : dh.pitError || '';

  const resonanceSummary = useMemo(
    () =>
      computeSevenDimensionResonance({
        ...dh,
        pitInsights: effectivePitInsights,
      }),
    [dh, effectivePitInsights],
  );

  const symUpper = model.symbol.trim().toUpperCase();
  const starredIds = useMemo(() => {
    const set = new Set<string>();
    for (const wl of Array.isArray(watchlists) ? watchlists : []) {
      const items = Array.isArray(wl?.items) ? wl.items : [];
      if (items.some((it) => {
        const type = it?.asset_type || it?.assetType;
        return (!type || type === model.assetType) && String(it?.asset || it?.symbol || '').trim().toUpperCase() === symUpper;
      })) {
        if (wl?.id) set.add(String(wl.id));
      }
    }
    return set;
  }, [watchlists, symUpper, model.assetType]);
  const isStarred = starredIds.size > 0;
  const isF5 = effectiveMode === 'f5';
  const hasDelta = Boolean(model.change || model.changePct);
  const stampText = [model.marketStamp, model.quoteDate, model.quoteStatus].filter(Boolean).join(' · ');

  const handleAiPrompt = useCallback(
    (id: string) => {
      if (id === 'resonance') {
        setResonanceOpen(false);
        dispatchFinGPT(
          `请从基本面与经营、行业景气度、资金与筹码、政策与事件、情绪与题材、量价与技术、系统性风险七个维度，结合真实行情与财报数据对 ${model.name}（${model.symbol}）做结构化共振评估：`,
          `已带入标的：${model.name} (${model.symbol}) · 七维共振预研`,
        );
        return;
      }
      if (id === 'pit') {
        dispatchFinGPT(
          `请结合本地严格 PIT 实证仓的形态胜率、上方套牢筹码压制、双级别波段归因与当前大盘电风扇状态，对 ${model.name}（${model.symbol}）输出短/中/长三周期综合研判与仓位/止损计划：`,
          `已带入标的：${model.name} (${model.symbol}) · PIT 实证联合深研`,
        );
        return;
      }
      const hit = model.aiPrompts.find((p) => p.id === id);
      if (hit) {
        dispatchFinGPT(hit.prompt, `已带入标的：${model.name} (${model.symbol}) · ${hit.title}`);
      }
    },
    [model.aiPrompts, model.name, model.symbol, setResonanceOpen],
  );

  const handleDeepResearch = useCallback(() => {
    dispatchFinGPT(
      `请针对标的「${model.name}（${model.symbol}）」展开基本面、估值、资金流与风险深度研究：`,
      `已带入标的：${model.name} (${model.symbol})`,
    );
  }, [model.name, model.symbol]);

  const handleRefreshClick = useCallback(() => {
    if (refreshing || !model.symbol) return;
    setRefreshing(true);
    void Promise.resolve(onRefresh?.()).finally(() => {
      setRefreshing(false);
    });
  }, [refreshing, model.symbol, onRefresh]);

  const handleStarToggle = useCallback(() => {
    if (!model.symbol) return;
    if (!watchlists.length) {
      setStarBusyId('__quick__');
      void Promise.resolve(
        onToggleWatchlist?.({
          watchlistId: '',
          asset: model.symbol,
          name: model.name,
          remove: false,
        }),
      ).finally(() => setStarBusyId(''));
      return;
    }
    setStarMenuOpen((prev) => !prev);
  }, [model.symbol, model.name, watchlists.length, onToggleWatchlist]);

  const handleToggleWatchlistItem = useCallback(
    (watchlistId: string, checked: boolean) => {
      if (!model.symbol || !watchlistId || starBusyId) return;
      setStarBusyId(watchlistId);
      void Promise.resolve(
        onToggleWatchlist?.({
          watchlistId,
          asset: model.symbol,
          name: model.name,
          remove: checked,
        }),
      ).finally(() => setStarBusyId(''));
    },
    [model.symbol, model.name, starBusyId, onToggleWatchlist],
  );

  const handleCreateWatchlistSubmit = useCallback(
    (event: React.FormEvent) => {
      event.preventDefault();
      const groupName = newWatchlistName.trim();
      if (!groupName || !model.symbol || starBusyId) return;
      setStarBusyId('__create__');
      setNewWatchlistName('');
      void Promise.resolve(
        onCreateWatchlist?.({
          groupName,
          asset: model.symbol,
          name: model.name,
        }),
      ).finally(() => setStarBusyId(''));
    },
    [newWatchlistName, model.symbol, model.name, starBusyId, onCreateWatchlist],
  );

  const handleTabKeyDown = useCallback(
    (event: React.KeyboardEvent, idx: number) => {
      if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      let nextIdx = idx;
      if (event.key === 'ArrowRight') nextIdx = (idx + 1) % activeTabs.length;
      else if (event.key === 'ArrowLeft') nextIdx = (idx - 1 + activeTabs.length) % activeTabs.length;
      else if (event.key === 'Home') nextIdx = 0;
      else if (event.key === 'End') nextIdx = activeTabs.length - 1;
      const target = activeTabs[nextIdx];
      if (target) setTab(target.id);
    },
    [activeTabs, setTab],
  );

  const finPeriodOptions = useMemo<ReadonlyArray<readonly [string, string]>>(
    () => FIN_PERIOD_FILTERS.map((f) => [f.id, f.label] as const),
    [],
  );

  const renderActiveSubTab = () => {
    const errors = dh.errors || {};
    const topicLoading = dh.loadingTopic === effectiveTab;

    if (effectiveTab === 'overview') {
      return (
        <F9OverviewTab
          model={model}
          feedTab={feedTab}
          loadingNews={!dh.loadedTopics?.news && !model.recentNews.length}
          loadingAnn={!dh.loadedTopics?.announcements && !model.recentAnnouncements.length}
          onFeedTabChange={setFeedTab}
          onSelectTab={setTab}
          onAiPrompt={handleAiPrompt}
        />
      );
    }

    if (topicLoading && effectiveTab !== 'pit') {
      return (
        <div className="rwb-f9-sub">
          <StateView variant="loading" layout="table" title="正在加载专题数据" />
        </div>
      );
    }

    if (effectiveTab === 'financials') {
      const annualOnly = /\.(HK|US)$/.test(model.symbol);
      const filtered = filterFinancialRows(dh.financials, annualOnly ? 'all' : finPeriod).slice(0, 20);
      const rows = filtered.map((r) => {
        const rev = toNum(r?.TOTAL_OPERATE_INCOME ?? r?.revenue);
        const np = toNum(r?.PARENT_NETPROFIT ?? r?.net_profit);
        const npm = rev && np !== null ? `${((np / rev) * 100).toFixed(2)}%` : '--';
        return {
          reportDate: fmtDate(r?.REPORTDATE || r?.report_date),
          revenue: fmtReportAmount(rev, annualOnly),
          netProfit: fmtReportAmount(np, annualOnly),
          netMargin: npm,
          roe: fmtPct(r?.WEIGHTAVG_ROE ?? r?.roe),
        };
      });
      return (
        <section className="rwb-f9-sub">
          <div className="rwb-f9-sec-head">
            <h3>
              核心财务指标
              {/\.(HK|US)$/.test(model.symbol)
                ? ` · 年报 · ${filtered[0]?.currency || '币种待核'} · 同截止日取来源排序首条，金额单位待核`
                : ''}
            </h3>
            {!annualOnly && (
              <div className="rwb-f9-sub-head-tools">
                <TightSelect
                  label="财务报告期筛选"
                  value={finPeriod}
                  options={finPeriodOptions}
                  className="rwb-f9-period-select"
                  selectDataAttr={{ 'data-f9-fin-period-select': 'true' }}
                  onChange={(val) => setFinPeriod((val as F9FinPeriodId) || 'all')}
                />
              </div>
            )}
          </div>
          {filtered.length ? (
            <>
              <div className="rwb-f9-chart-legend">
                <span>
                  <i className="is-rev" />
                  营业总收入(左轴)
                </span>
                <span>
                  <i className="is-np" />
                  {annualOnly ? '净利润' : '归母净利润'}(左轴)
                </span>
                <span>
                  <i className="is-roe" />
                  加权 ROE(右轴)
                </span>
              </div>
              <F9EChartsCanvas
                kind="financials"
                rows={Array.isArray(dh.financials) ? dh.financials : []}
                periodFilter={annualOnly ? 'all' : finPeriod}
                ariaLabel="核心财务指标趋势图"
              />
            </>
          ) : null}
          {errors.financials && !rows.length ? (
            <StatusBanner tone="warning">{errors.financials}</StatusBanner>
          ) : (
            <F9Table
              ariaLabel="核心财务指标明细"
              columns={[
                { key: 'reportDate', label: '报告期' },
                { key: 'revenue', label: '营业总收入', align: 'right' },
                { key: 'netProfit', label: annualOnly ? '净利润' : '归母净利润', align: 'right' },
                { key: 'netMargin', label: '净利率', align: 'right' },
                { key: 'roe', label: '加权 ROE', align: 'right' },
              ]}
              rows={rows}
              emptyText="暂无财务指标数据"
            />
          )}
          {annualOnly && (
            <section key={model.symbol}>
              <h3>财务报表与指标</h3>
              <p>保留来源字段和各披露版本，金额单位待核。季度披露可能不完整。</p>
              {Object.entries({ annual: '年度', quarter: '季度' }).map(([period, label]) => (
                <div key={period}>
                  {Object.entries({
                    income_statement: '利润表',
                    balance_sheet: '资产负债表',
                    cash_flow: '现金流量表',
                    indicators: '财务指标',
                  }).map(([dataset, title]) => {
                    const topic = `statement:${dataset}:${period}`;
                    const statement = dh.statements?.[topic];
                    const annualStatement = dh.statements?.[`statement:${dataset}:annual`];
                    const freshnessNotice = statement
                      ? buildStatementFreshnessNotice({
                          period,
                          datasetTitle: title,
                          statement,
                          annualStatement,
                          annualFinancials: Array.isArray(dh.financials) ? dh.financials : null,
                          financialsProvider: dh.financialsMeta?.provider || null,
                        })
                      : '';
                    return (
                      <details
                        key={topic}
                        onToggle={(event) => {
                          if (event.currentTarget.open && !statement) {
                            safeLoadTopic(topic, { refresh: Boolean(errors[topic]) });
                          }
                        }}
                      >
                        <summary>
                          {label} · {title}
                        </summary>
                        {errors[topic] ? (
                          <StatusBanner tone="warning">{errors[topic]}，收起再展开可重试</StatusBanner>
                        ) : !statement ? (
                          <p role="status">正在读取报表…</p>
                        ) : (
                          <>
                            <p>
                              {statement.provider} · {statement.rows.length} 条记录
                            </p>
                            {freshnessNotice ? <StatusBanner tone="warning">{freshnessNotice}</StatusBanner> : null}
                            {statement.rows.map((row, i) => (
                              <details key={i}>
                                <summary>
                                  {String(row.report_period || row.period_ending || row.date || '报告期待核')} ·{' '}
                                  {String(row.currency || '币种待核')} ·{' '}
                                  {String(row.announcement_date || row.fiscal_period || `记录 ${i + 1}`)}
                                </summary>
                                <div className="rwb-f9-kv-grid is-materials">
                                  {Object.entries(row)
                                    .filter(([, v]) => v != null && typeof v !== 'object' && v !== '')
                                    .map(([field, value]) => (
                                      <div className="rwb-f9-kv-row" key={field}>
                                        <span className="rwb-f9-kv-k" title={field}>
                                          {field}
                                        </span>
                                        <strong className="rwb-f9-kv-v">{String(value)}</strong>
                                      </div>
                                    ))}
                                </div>
                              </details>
                            ))}
                          </>
                        )}
                      </details>
                    );
                  })}
                </div>
              ))}
            </section>
          )}
        </section>
      );
    }

    if (effectiveTab === 'capital') {
      return <F9CapitalTab dh={dh} errors={errors} onLoadMore={onLoadMore} />;
    }

    if (effectiveTab === 'holders') {
      return <F9HoldersTab dh={dh} errors={errors} onReloadTopic={safeLoadTopic} />;
    }

    if (effectiveTab === 'news') {
      const items: F9ArticleItem[] = (Array.isArray(dh.news) ? dh.news : []).slice(0, 50).map((r) => ({
        title: String(r?.title || '个股资讯'),
        meta: [r?.publisher || r?.source, fmtDate(r?.published_at)].filter((x) => x && x !== '--').join(' · '),
        summary: String(r?.summary || ''),
        href: sanitizeHref(safeExternalHref(r?.url || r?.href || r?.source_url)) || '',
      }));
      return (
        <section className="rwb-f9-sub">
          <div className="rwb-f9-sec-head">
            <h3>个股相关资讯</h3>
            <RefreshButton
              size="sm"
              label="刷新资讯"
              data-f9-reload="news"
              onClick={() => safeLoadTopic('news', { refresh: true })}
              aria-label="刷新个股资讯"
            />
          </div>
          <F9ArticleList items={items} emptyText={errors.news || '暂无相关个股资讯'} />
          {items.length ? (
            <div className="rwb-f9-list-foot">
              已展示上游关联资讯快照全部 {items.length} 条（当前数据源单股上限）
            </div>
          ) : null}
        </section>
      );
    }

    if (effectiveTab === 'announcements') {
      const rawAnn = Array.isArray(dh.announcements) ? dh.announcements : [];
      const items: F9ArticleItem[] = rawAnn.map((r) => ({
        title: String(r?.title || '公司公告'),
        meta: [r?.publisher, fmtDate(r?.document_date || r?.notice_date || r?.published_at)]
          .filter((x) => x && x !== '--')
          .join(' · '),
        summary: String(r?.summary || ''),
        href: sanitizeHref(safeExternalHref(r?.url || r?.href)) || '',
      }));
      const loadingMore = Boolean(dh.announcementsLoadingMore);
      const hasMore = Boolean(dh.announcementsHasMore);
      return (
        <section className="rwb-f9-sub">
          <div className="rwb-f9-sec-head">
            <h3>交易所公司公告</h3>
            <span className="rwb-f9-sec-meta">共 {items.length} 条</span>
          </div>
          <F9ArticleList items={items} emptyText={errors.announcements || '暂无公司公告'} />
          {items.length ? (
            <div className="rwb-f9-list-foot">
              {hasMore ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  className="rwb-f9-more-btn"
                  data-f9-more="announcements"
                  pending={loadingMore}
                  onClick={() => void onLoadMore?.('announcements')}
                >
                  {loadingMore ? '正在加载更多公告…' : `已加载 ${items.length} 条 · 加载更多公告`}
                </Button>
              ) : (
                `已加载全部 ${items.length} 条可用公告`
              )}
            </div>
          ) : null}
        </section>
      );
    }

    if (effectiveTab === 'holdings') {
      return <F9HoldingsTab dh={dh} errors={errors} onReloadTopic={safeLoadTopic} />;
    }

    if (effectiveTab === 'distributions') {
      return <F9DistributionsTab dh={dh} errors={errors} />;
    }

    if (effectiveTab === 'materials') {
      return <F9MaterialsTab dh={dh} model={model} errors={errors} />;
    }

    if (effectiveTab === 'research') {
      return <F9ResearchTab dh={dh} errors={errors} onLoadMore={onLoadMore} />;
    }

    if (effectiveTab === 'pit') {
      return (
        <F9PitTab
          pitData={effectivePitInsights}
          loading={effectivePitLoading}
          error={effectivePitError}
          symbol={model.symbol}
          onReload={() => loadPitInsights(model.symbol, { force: true })}
          onAiPit={() => handleAiPrompt('pit')}
        />
      );
    }

    return null;
  };

  const resonancePillText =
    resonanceSummary.composite !== null
      ? `综合分 ${resonanceSummary.composite} · ${resonanceSummary.label}（已量化 ${resonanceSummary.scoredCount}/${resonanceSummary.totalCount} 维）`
      : '数据同步中 · 综合分 --';

  return (
    <div
      className={`rwb-f9-react-root${effectiveMode === 'f9' ? ' is-f9-open' : ''}`}
      data-rwb-react-f9="true"
      data-f9-mode-state={effectiveMode}
      data-f9-active-tab={effectiveTab}
    >
      <header
        ref={barRef}
        id="rwb-asset-pinned-bar"
        className="rwb-f9-topbar rwb-asset-pinned-bar is-inline-flow"
        aria-label="标的固定信息与视图切换栏"
      >
        <div className="rwb-f9-identity">
          {model.assetTypeBadge ? (
            <Badge tone="neutral" className="rwb-f9-type-pill">
              {model.assetTypeBadge}
            </Badge>
          ) : null}
          <strong className="rwb-f9-name">{model.name}</strong>
          <span className="rwb-f9-code">{model.symbol}</span>
          <strong className={`rwb-f9-price${model.tone !== 'flat' ? ` tone-${model.tone}` : ''}`}>
            {model.price}
          </strong>
          {hasDelta ? (
            <span className={`rwb-f9-delta${model.tone !== 'flat' ? ` tone-${model.tone}` : ''}`}>
              {model.change} {model.changePct}
            </span>
          ) : null}
          {stampText ? <span className="rwb-f9-stamp">{stampText}</span> : null}
        </div>

        <div className="rwb-f9-actions">
          <div className="rwb-f9-mode-switch" role="group" aria-label="看盘与深度资料切换">
            <button
              type="button"
              className={`rwb-f9-mode-btn${isF5 ? ' is-active' : ''}`}
              data-f9-mode="f5"
              aria-pressed={isF5}
              data-tooltip="F5 看盘模式（快捷键 F5）"
              onClick={() => setMode('f5', true)}
            >
              F5 看盘
            </button>
            <button
              type="button"
              className={`rwb-f9-mode-btn${!isF5 ? ' is-active' : ''}`}
              data-f9-mode="f9"
              aria-pressed={!isF5}
              data-tooltip="F9 深度资料（快捷键 F9）"
              onClick={() => setMode('f9', false)}
            >
              F9 资料
            </button>
          </div>

          {(!model.assetType || model.assetType === 'stock') && !/\.(HK|US)$/.test(model.symbol) ? (
            <button
              type="button"
              className={`rwb-f9-star-btn${effectiveResonanceOpen ? ' is-res-active' : ''}`}
              data-f9-resonance-open=""
              aria-expanded={effectiveResonanceOpen}
              aria-haspopup="dialog"
              data-tooltip="查看七维共振量化评估"
              onClick={() => {
                setStarMenuOpen(false);
                setResonanceOpen(!effectiveResonanceOpen);
              }}
            >
              七维共振
            </button>
          ) : null}

          <div className="rwb-f9-star-wrap" ref={starWrapRef}>
            <button
              type="button"
              className={`rwb-f9-star-btn${isStarred ? ' is-starred' : ''}`}
              data-f9-star-toggle=""
              aria-expanded={starMenuOpen}
              aria-haspopup="menu"
              data-tooltip={isStarred ? '管理所在自选板块' : '加入自选板块'}
              disabled={!model.symbol}
              onClick={handleStarToggle}
            >
              <span>{isStarred ? '★ 已自选' : '☆ 加自选'}</span>
            </button>

            {starMenuOpen ? (
              <div className="rwb-f9-star-pop" role="menu" aria-label="选择自选板块">
                <div className="rwb-f9-star-pop-head">加入自选板块</div>
                <div className="rwb-f9-star-pop-list">
                  {watchlists.length ? (
                    watchlists.map((wl) => {
                      const id = String(wl?.id || '');
                      const checked = starredIds.has(id);
                      const count = Array.isArray(wl?.items) ? wl.items.length : 0;
                      const busy = starBusyId === id;
                      return (
                        <button
                          key={id}
                          type="button"
                          role="menuitemcheckbox"
                          aria-checked={checked}
                          className={`rwb-f9-star-item${checked ? ' is-checked' : ''}`}
                          data-f9-wl-id={id}
                          data-f9-wl-checked={checked ? '1' : '0'}
                          disabled={busy}
                          onClick={() => handleToggleWatchlistItem(id, checked)}
                        >
                          <span className="rwb-f9-star-chk" aria-hidden="true">
                            {checked ? <ShellIcon name="check" /> : null}
                          </span>
                          <span className="rwb-f9-star-name">{wl?.name || '自选板块'}</span>
                          <span className="rwb-f9-star-cnt">{count}</span>
                        </button>
                      );
                    })
                  ) : (
                    <div className="rwb-f9-empty">暂无板块，下方输入名称新建</div>
                  )}
                </div>
                <form
                  className="rwb-f9-star-create"
                  data-f9-wl-create=""
                  onSubmit={handleCreateWatchlistSubmit}
                >
                  <input
                    type="text"
                    name="watchlist_name"
                    maxLength={80}
                    value={newWatchlistName}
                    onChange={(e) => setNewWatchlistName(e.currentTarget.value)}
                    placeholder="+ 新建板块并加入，回车确认"
                    aria-label="新建板块并加入当前股票"
                    autoComplete="off"
                    disabled={Boolean(starBusyId)}
                  />
                </form>
              </div>
            ) : null}
          </div>

          <Button
            type="button"
            variant="primary"
            size="sm"
            className="rwb-f9-deep-btn"
            data-f9-deep=""
            onClick={handleDeepResearch}
          >
            发起深研
          </Button>

          <RefreshButton
            iconOnly
            size="sm"
            className="rwb-f9-refresh-btn"
            loading={refreshing}
            disabled={!model.symbol}
            data-f9-refresh=""
            aria-label="刷新标的实时数据"
            title="刷新标的实时数据"
            onClick={handleRefreshClick}
          />
        </div>
      </header>

      {effectiveMode === 'f9' ? (
        <section
          id="rwb-asset-f9-layer"
          className="rwb-f9-layer"
          aria-label="F9 深度资料工作台"
          style={
            layerBox
              ? {
                  top: `${layerBox.top}px`,
                  left: `${layerBox.left}px`,
                  width: `${layerBox.width}px`,
                  height: `${layerBox.height}px`,
                }
              : undefined
          }
        >
          <DomainModuleShell
            domain="asset-f9"
            ariaLabel="资产 F9 深度模块切换"
            compact
            fill
            hashParam="vibe_tab"
            tabs={[
              {
                id: 'f9-core',
                label: 'F9 深度资料',
                render: () => (
                  <>
                    <nav className="rwb-f9-tabs" role="tablist" aria-label="F9 深度资料专题">
                      {activeTabs.map((t, idx) => {
                        const badge = model.badges[t.id];
                        const isSelected = effectiveTab === t.id;
                        return (
                          <button
                            key={t.id}
                            type="button"
                            role="tab"
                            className={`rwb-f9-tab${isSelected ? ' is-active' : ''}`}
                            data-f9-tab={t.id}
                            aria-selected={isSelected}
                            tabIndex={isSelected ? 0 : -1}
                            onClick={() => setTab(t.id)}
                            onKeyDown={(e) => handleTabKeyDown(e, idx)}
                          >
                            <span>{t.label}</span>
                            {badge ? <em className="rwb-f9-badge">{badge}</em> : null}
                          </button>
                        );
                      })}
                    </nav>

                    <div ref={bodyRef} className="rwb-f9-body">
                      {renderActiveSubTab()}
                    </div>
                  </>
                ),
              },
              {
                id: 'deep-valuation',
                label: '三表估值与隐含预期',
                subtitle: model.symbol
                  ? `${model.symbol} · 经营驱动三表与隐含增长率反推`
                  : '经营驱动三表估值与隐含预期反推',
                render: () => (
                  <div
                    className="rwb-f9-body vibe-f9-deep-body"
                    data-f9-deep-valuation-symbol={model.symbol}
                  >
                    <DomainLazyPane loadingTitle="加载三表估值与隐含预期">
                      <LazyDeepResearchCenter
                        key={model.symbol || 'default'}
                        defaultSymbol={model.symbol || undefined}
                        fetchJson={domainFetchJson}
                      />
                    </DomainLazyPane>
                  </div>
                ),
              },
            ]}
          />
        </section>
      ) : null}

      <GlassModal
        open={effectiveResonanceOpen}
        onClose={() => setResonanceOpen(false)}
        title="七维共振量化评分"
        size="lg"
        className="rwb-f9-res-modal"
      >
        {effectiveResonanceOpen ? (
          <>
            <div className="rwb-f9-res-modal-bar">
              <div className="rwb-f9-res-summary">
                <span className="rwb-f9-code">
                  {model.name} {model.symbol}
                </span>
                <Badge
                  tone={
                    resonanceSummary.tone === 'up'
                      ? 'success'
                      : resonanceSummary.tone === 'down'
                        ? 'danger'
                        : 'neutral'
                  }
                >
                  {resonancePillText}
                </Badge>
              </div>
              <Button
                type="button"
                variant="primary"
                size="sm"
                className="rwb-f9-deep-btn"
                data-f9-ai="resonance"
                onClick={() => handleAiPrompt('resonance')}
              >
                <span>AI 七维深研</span>
                <ShellIcon name="externalLink" />
              </Button>
            </div>
            <F9ResonanceGrid
              res={resonanceSummary}
              onJumpTab={(targetTab) => {
                setResonanceOpen(false);
                setMode('f9', false);
                setTab(targetTab);
              }}
            />
          </>
        ) : null}
      </GlassModal>
    </div>
  );
}
