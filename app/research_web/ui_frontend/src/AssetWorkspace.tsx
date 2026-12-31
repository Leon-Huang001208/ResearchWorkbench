import { canonicalSymbol, filterWatchlistMembers, overseasIndices, rankCandidates } from './asset-candidates';
import React, { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Badge, Button, GlassCard, GlassModal, GlassSurface, StateView, StatusBanner } from './components';
import { StockValuation } from './StockValuation';
import { AssetF9View } from './AssetF9View';
import { ShellIcon } from './icons';
import { AssetChartTerminal } from './AssetChartTerminal';
import { KlineOverlayToolbar, StockResonancePanel } from './StockResonancePanel';
import { AssetWindRail, AssetWindRailHeadTools, AssetWindRailLiveStamp } from './AssetWindRail';
import { AssetSearchBox, fetchMultiAssetDirectoryItems } from './AssetSearchBox';
import {
  ASSET_CLASS_SUBNAV_TABS,
  type AssetSearchCandidate,
  type AssetWorkspaceExtendedProps,
  MAX_RECENT_ASSETS,
  type RecentAssetEntry,
  SEARCH_QUICK_JUMP_GROUPS,
  type WatchlistLiveItem,
  type WatchlistSortKey,
  type WatchlistSortState,
  computeLandingWatchlist,
  readRecentAssets,
  reorderListByTarget,
  toTone,
  writeRecentAssets,
} from './assets/asset-workspace-helpers';
import { AssetDetailActionControls } from './assets/AssetDetailActionControls';
import { AssetTerminalRailFallback } from './assets/AssetTerminalRailFallback';
import { AssetTopicPanel } from './assets/AssetTopicPanel';
import { AssetWorkbenchSection } from './assets/AssetWorkbenchSection';
import { TeamWatchlistPoolsModal } from './assets/TeamWatchlistPoolsModal';
import { WatchlistImportHost } from './assets/WatchlistImportHost';
import { WatchlistInlineAddForm } from './assets/WatchlistInlineAddForm';
import { WatchlistManagerModal } from './assets/WatchlistManagerModal';
import { WatchlistPreviewAside } from './assets/WatchlistPreviewAside';
import { WatchlistSidebar } from './assets/WatchlistSidebar';

export type { AssetWorkspaceExtendedProps };

function useMarketColorThemeVersion(): number {
  const [version, setVersion] = useState(0);

  useEffect(() => {
    if (
      typeof MutationObserver === 'undefined' ||
      typeof document === 'undefined' ||
      !document.documentElement
    ) {
      return;
    }
    const observer = new MutationObserver(() => {
      setVersion((v) => v + 1);
    });
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ['data-theme', 'data-theme-preset', 'data-market-color'],
    });
    return () => observer.disconnect();
  }, []);

  return version;
}

export function AssetWorkspace(props: AssetWorkspaceExtendedProps) {
  if (props.valuation) return <StockValuation symbol={props.symbol} tabs={props.topicTabs} controller={props.valuation} />;
  return <AssetDashboard {...props} />;
}

function AssetDashboard(props: AssetWorkspaceExtendedProps) {
  const {
    section,
    landingMode = 'watchlist',
    accountNamespace,
    draftInstanceId,
    symbol,
    assetType = 'stock',
    assetIdentity,
    assetName,
    marketLabel,
    observationId = '',
    activeTopic,
    title,
    f9,
    notices = [],
    loading = false,
    error = null,
    listDrawerOpen = false,
    listsJson = '[]',
    watchlists = [],
    watchlistNames = [],
    activeListName = '',
    watchlistItems = [],
    watchlistLoading = false,
    watchlistQuotesBySymbol = {},
    watchlistPreview = null,
    quoteMetrics = [],
    windMetrics = [],
    windRail = null,
    assetSearch = null,
    terminalSnapshot = null,
    topicTabs,
    topicBlocks = [],
    topicLoading = false,
    topicError = null,
    searchPlaceholder = '筛选指数、基金或债券代码/名称',
    workbenchQuery = '',
    workbenchHandoffHref = '#/fingpt',
    fingptHandoffHref = '#/fingpt',
    workbenchRows = [],
    workbenchColumns = [],
    workbenchSummaryCards = [],
    workbenchCapabilities = [],
    workbenchDatasetIds = [],
    workbenchSourceSession = '',
    workbenchResult = null,
    chartController = null,
    onSelectSymbol,
    onSelectTopic,
    onToggleListDrawer,
    onWorkbenchSearch,
    onHandoffToFinGPT,
    onImportWatchlist,
    onRefresh,
    onPreviewSymbol,
    onSearchAssets,
    onCreateWatchlist,
    onAddWatchlistSymbol,
    onRemoveWatchlistItem,
    onDeleteWatchlist,
    onRenameWatchlist,
    onReorderWatchlists,
    onReorderWatchlistItems,
  } = props;

  const themeVersion = useMarketColorThemeVersion();
  const [drawerOpen, setDrawerOpen] = useState(Boolean(listDrawerOpen));
  const [listFilterQuery, setListFilterQuery] = useState('');
  const listFilterInputRef = useRef<HTMLInputElement | null>(null);
  const listDrawerAsideRef = useRef<HTMLElement | null>(null);
  const [selectedListFilter, setSelectedListFilter] = useState<string>('');
  const [memberQuery, setMemberQuery] = useState('');
  const [managerOpen, setManagerOpen] = useState(false);
  const [teamPoolsOpen, setTeamPoolsOpen] = useState(false);
  const [teamPoolsCount, setTeamPoolsCount] = useState(0);
  const [confirmDeleteGroup, setConfirmDeleteGroup] = useState<{ id: string; name: string; count: number } | null>(null);
  const [dragRowSymbol, setDragRowSymbol] = useState<string>('');
  const [dragOverRow, setDragOverRow] = useState<{ symbol: string; pos: 'before' | 'after' } | null>(null);
  const [sortBy, setSortBy] = useState<WatchlistSortState>({ key: 'index', dir: 'asc' });
  const [selectedWlSymbol, setSelectedWlSymbol] = useState<string>('');
  const [recentAssets, setRecentAssets] = useState<RecentAssetEntry[]>(() => readRecentAssets(accountNamespace));

  useEffect(() => {
    setMemberQuery('');
  }, [accountNamespace, selectedListFilter]);

  useEffect(() => {
    setDrawerOpen(Boolean(listDrawerOpen));
  }, [listDrawerOpen]);

  useLayoutEffect(() => {
    const aside = listDrawerAsideRef.current;
    if (!aside) return;
    for (const row of aside.querySelectorAll?.('[data-asset-list-code]') || []) {
      (row as HTMLElement).hidden = false;
    }
  }, [listFilterQuery, watchlistItems, drawerOpen]);

  useEffect(() => {
    setRecentAssets(readRecentAssets(accountNamespace));
  }, [accountNamespace]);

  useEffect(() => {
    if (section !== 'assets' || !symbol) return;
    const cleanSym = canonicalSymbol(symbol);
    if (!cleanSym) return;
    const displayName = assetName && assetName !== '资产工作台' ? assetName : cleanSym;
    setRecentAssets((prev) => {
      const existing = prev.find((item) => item.symbol === cleanSym);
      const bestName = displayName !== cleanSym ? displayName : existing?.name || displayName;
      const next = [
        { symbol: cleanSym, name: bestName, assetType },
        ...prev.filter((item) => item.symbol !== cleanSym),
      ].slice(0, MAX_RECENT_ASSETS);
      writeRecentAssets(accountNamespace, next);
      return next;
    });
  }, [section, symbol, assetName, assetType, accountNamespace]);

  const navigateToStock = (targetSymbol: string, type?: string) => {
    if (!targetSymbol) return;
    if (onSelectSymbol) {
      onSelectSymbol(targetSymbol);
    } else if (globalThis.location) {
      const kind = type || recentAssets.find((row) => row.symbol === targetSymbol)?.assetType || 'stock';
      globalThis.location.hash = `#/assets?asset=${encodeURIComponent(targetSymbol)}&asset_type=${encodeURIComponent(kind)}&view=overview`;
    }
  };

  // The chart request and the highlighted row must use the same visible selection.
  const landing =
    section === 'assets' && !symbol
      ? computeLandingWatchlist({
          watchlistItems: watchlistItems as WatchlistLiveItem[],
          watchlists,
          selectedListFilter,
          recentAssets,
          watchlistQuotesBySymbol,
          memberQuery,
          sortBy,
          selectedWlSymbol,
        })
      : null;
  const landingActiveSymbol = landing?.activePreviewItem?.navigationUnavailable
    ? ''
    : landing?.activePreviewItem?.symbol || '';

  const onPreviewSymbolRef = useRef(onPreviewSymbol);
  onPreviewSymbolRef.current = onPreviewSymbol;

  useEffect(() => {
    if (!landingActiveSymbol) return;
    onPreviewSymbolRef.current?.(landingActiveSymbol);
  }, [landingActiveSymbol]);

  const queryAssetCandidates = async (rawQuery: string): Promise<AssetSearchCandidate[]> => {
    const q = rawQuery.normalize('NFKC').trim();
    if (!q) return [];
    const local = assetSearch?.searchLocalCatalog?.(q, { limit: 6 }) || overseasIndices(q);
    const [fetchedItems, multiItems] = await Promise.all([
      onSearchAssets
        ? onSearchAssets(q, { limit: 20 })
            .then((res) => res?.items || [])
            .catch(() => [])
        : typeof globalThis.fetch === 'function'
          ? globalThis
              .fetch(`/api/research/assets/search?q=${encodeURIComponent(q)}&limit=20`)
              .then((resp) => (resp.ok ? resp.json() : null))
              .then((payload) => payload?.items || [])
              .catch(() => [])
          : Promise.resolve([]),
      fetchMultiAssetDirectoryItems(q, { limit: 12 }),
    ]);
    const items = [...fetchedItems, ...multiItems];
    return rankCandidates(q, [...items.map((row) => ({ ...row, name: row?.name || row?.asset })), ...local], 10);
  };

  if (section !== 'assets') {
    return (
      <AssetWorkbenchSection
        section={section}
        title={title}
        symbol={symbol}
        notices={notices}
        loading={loading}
        error={error}
        searchPlaceholder={searchPlaceholder}
        workbenchQuery={workbenchQuery}
        workbenchHandoffHref={workbenchHandoffHref}
        workbenchRows={workbenchRows}
        workbenchColumns={workbenchColumns}
        workbenchSummaryCards={workbenchSummaryCards}
        workbenchCapabilities={workbenchCapabilities}
        workbenchDatasetIds={workbenchDatasetIds}
        workbenchSourceSession={workbenchSourceSession}
        workbenchResult={workbenchResult}
        onWorkbenchSearch={onWorkbenchSearch}
        onHandoffToFinGPT={onHandoffToFinGPT}
        onRefresh={onRefresh}
      />
    );
  }

  if (landing) {
    const {
      liveWatchlist,
      groupCounts,
      isRecentTab,
      activeWatchlist,
      dedupedWatchlist,
      editKeys,
      memberTerm,
      matchingMembers,
      sortedWatchlist,
      activePreviewItem,
    } = landing;
    const activePreviewBars =
      activePreviewItem && watchlistPreview?.symbol === activePreviewItem.symbol
        ? watchlistPreview.bars || []
        : [];
    const targetWatchlistId = activeWatchlist?.id || watchlists[0]?.id || '';
    const activeGroupTitle = isRecentTab ? '最近浏览' : activeWatchlist?.name || '我的自选';

    const toggleSort = (key: WatchlistSortKey) => {
      setSortBy((prev) => {
        if (key === 'index') {
          if (prev.key !== 'index') return { key: 'index', dir: 'asc' };
          return { key: 'index', dir: prev.dir === 'asc' ? 'desc' : 'asc' };
        }
        if (prev.key !== key) return { key, dir: 'desc' };
        if (prev.dir === 'desc') return { key, dir: 'asc' };
        return { key: 'index', dir: 'asc' };
      });
    };
    const sortArrow = (key: WatchlistSortKey) => {
      if (sortBy.key !== key) return '';
      if (key === 'index' && sortBy.dir === 'asc') return '';
      return sortBy.dir === 'desc' ? ' ↓' : ' ↑';
    };

    const handleRemoveRow = async (item: WatchlistLiveItem) => {
      if (!onRemoveWatchlistItem) return;
      const lid = item.listId || targetWatchlistId;
      if (lid) await onRemoveWatchlistItem(lid, item.storedSymbol || item.symbol);
    };

    if (landingMode === 'search') {
      return (
        <section
          className="asset-landing-page is-search-mode"
          data-rwb-react-asset="true"
          data-asset-landing="true"
          data-asset-subpage="search"
        >
          <div className="rwb-sticky-page-head asset-landing-sticky-head">
            <div className="asset-subnav-bar">
              <nav className="asset-subnav-links" aria-label="资产子页面">
                <a href="#/assets" className="asset-subnav-tab">自选</a>
                {ASSET_CLASS_SUBNAV_TABS.map((tab) => (
                  <a key={tab.id} href={tab.href} className="asset-subnav-tab" data-wlb-nav-tab={tab.id}>
                    {tab.label}
                  </a>
                ))}
              </nav>
            </div>
          </div>

          <div className="asset-landing-top is-search-mode">
            <header className="asset-landing-hero">
              <h1>全市场资产看盘</h1>
              <p className="asset-landing-subtitle">
                个股 · 指数 · ETF · 基金 · 债券 · 商品，一页直达 K 线看盘与 F9 深研
              </p>
              <AssetSearchBox
                className="asset-landing-search"
                accountNamespace={accountNamespace}
                currentAsset={symbol}
                multiAsset
                placeholder="输入代码 / 简称 / 简拼，如 600519、09988.HK、BABA.US"
                searchAssets={assetSearch?.searchAssets}
                searchLocalCatalog={assetSearch?.searchLocalCatalog}
                onSelect={(item) => {
                  if (assetSearch?.onSelect) {
                    void assetSearch.onSelect(item);
                  } else {
                    navigateToStock(item.asset, item.asset_type);
                  }
                }}
              />
              <div className="asset-search-kbd-hint" aria-hidden="true">
                <span><kbd>↑</kbd><kbd>↓</kbd> 选择</span>
                <span><kbd>Enter</kbd> 直达看盘</span>
                <span><kbd>F5</kbd> / <kbd>F9</kbd> 视图切换</span>
              </div>
            </header>

            <section className="asset-landing-recent-bar" aria-label="最近浏览">
              <div className="asset-landing-sec-head">
                <span className="asset-landing-sec-title">最近浏览</span>
                {recentAssets.length > 0 ? (
                  <button
                    type="button"
                    className="asset-landing-action-btn"
                    data-asset-recent-clear=""
                    onClick={() => {
                      setRecentAssets([]);
                      writeRecentAssets(accountNamespace, []);
                    }}
                  >
                    清空
                  </button>
                ) : null}
              </div>
              {recentAssets.length > 0 ? (
                <div className="asset-recent-chips">
                  {recentAssets.slice(0, 12).map((item) => (
                    <button
                      key={item.symbol}
                      type="button"
                      className="asset-recent-chip"
                      data-asset-recent-item={item.symbol}
                      onClick={() => navigateToStock(item.symbol)}
                    >
                      <span className="asset-recent-name">{item.name}</span>
                      <span className="asset-recent-code">{item.symbol}</span>
                    </button>
                  ))}
                </div>
              ) : (
                <p className="asset-recent-empty">暂无浏览记录，可从下方热门标的快速切入。</p>
              )}
            </section>

            <section className="asset-landing-quick-section" aria-label="热门标的直达">
              <div className="asset-landing-sec-head">
                <span className="asset-landing-sec-title">热门标的直达</span>
                <a href="#/assets" className="asset-landing-action-btn">进入自选 →</a>
              </div>
              <div className="asset-quick-groups">
                {SEARCH_QUICK_JUMP_GROUPS.map((group) => (
                  <div key={group.label} className="asset-quick-group">
                    <span className="asset-quick-group-label">{group.label}</span>
                    <div className="asset-quick-grid">
                      {group.items.map((item) => (
                        <button
                          key={item.symbol}
                          type="button"
                          className="asset-quick-card"
                          data-asset-quick-jump={item.symbol}
                          onClick={() => navigateToStock(item.symbol)}
                        >
                          <span className="asset-quick-card-top">
                            <strong className="asset-quick-name">{item.name}</strong>
                            <span className="asset-quick-tag">{item.tag}</span>
                          </span>
                          <span className="asset-quick-code">{item.symbol}</span>
                        </button>
                      ))}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </div>
        </section>
      );
    }

    return (
      <section
        className="asset-landing-page is-watchlist-mode"
        data-rwb-react-asset="true"
        data-asset-landing="true"
        data-asset-subpage="watchlist"
      >
        <div className="asset-subnav-bar">
          <nav className="asset-subnav-links" aria-label="资产子页面">
            <a href="#/assets" className="asset-subnav-tab is-active">自选</a>
            {ASSET_CLASS_SUBNAV_TABS.map((tab) => (
              <a key={tab.id} href={tab.href} className="asset-subnav-tab" data-wlb-nav-tab={tab.id}>
                {tab.label}
              </a>
            ))}
          </nav>
          <AssetSearchBox
            className="asset-subnav-search"
            accountNamespace={accountNamespace}
            currentAsset={symbol}
            multiAsset
            placeholder="搜索代码 / 简称 / 简拼"
            searchAssets={assetSearch?.searchAssets}
            searchLocalCatalog={assetSearch?.searchLocalCatalog}
            onSelect={(item) => {
              if (assetSearch?.onSelect) {
                void assetSearch.onSelect(item);
              } else {
                navigateToStock(item.asset, item.asset_type);
              }
            }}
          />
        </div>

        <section className="asset-wl-terminal" aria-label="自选股行情终端">
          <WatchlistSidebar
            watchlists={watchlists}
            groupCounts={groupCounts}
            isRecentTab={isRecentTab}
            activeWatchlistId={activeWatchlist?.id}
            recentCount={recentAssets.length}
            teamPoolsCount={teamPoolsCount}
            onSelectGroup={(groupId) => setSelectedListFilter(groupId)}
            onOpenManager={() => setManagerOpen(true)}
            onOpenTeamPools={() => setTeamPoolsOpen(true)}
            onRequestDeleteGroup={(target) => setConfirmDeleteGroup(target)}
            onCreateWatchlist={onCreateWatchlist}
            onRenameWatchlist={onRenameWatchlist}
            onDeleteWatchlist={onDeleteWatchlist}
            onReorderWatchlists={onReorderWatchlists}
          />

          <div className="asset-wl-main">
            <div className="asset-wl-toolbar">
              <div className="asset-wl-toolbar-title">
                <strong>{activeGroupTitle}</strong>
                <span className="asset-count-pill" aria-live="polite">
                  {memberTerm ? `${matchingMembers.length}/${dedupedWatchlist.length}` : dedupedWatchlist.length}
                </span>
                {watchlistLoading ? (
                  <span className="asset-wl-syncing" role="status" aria-live="polite">
                    <i className="asset-wl-sync-dot" aria-hidden="true" />
                    同步中
                  </span>
                ) : null}
              </div>
              <input
                type="text"
                role="searchbox"
                className="rwb-input asset-wl-member-query"
                data-watchlist-member-query=""
                aria-label="筛选当前列表成员"
                placeholder="筛选代码或名称"
                autoComplete="off"
                value={memberQuery}
                onChange={(event) => setMemberQuery(event.currentTarget.value)}
                onKeyDown={(event) => {
                  if (event.key !== 'Escape') return;
                  if (event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229) {
                    event.stopPropagation();
                    return;
                  }
                  if (!memberQuery) return;
                  event.stopPropagation();
                  setMemberQuery('');
                }}
              />
            </div>

            <div className="asset-wl-table-wrap market-table-scroll" tabIndex={0} role="region" aria-label="自选股行情表">
              <table className="asset-wl-table">
                <thead>
                  <tr>
                    <th scope="col" className="col-idx">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('index')} title="恢复原始排序或倒序">
                        序号{sortArrow('index')}
                      </button>
                    </th>
                    <th scope="col" className="col-code">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('symbol')}>
                        代码{sortArrow('symbol')}
                      </button>
                    </th>
                    <th scope="col" className="col-name">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('name')}>
                        名称{sortArrow('name')}
                      </button>
                    </th>
                    <th scope="col" className="col-num">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('priceNum')}>
                        现价{sortArrow('priceNum')}
                      </button>
                    </th>
                    <th scope="col" className="col-num">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('changeNum')}>
                        涨跌{sortArrow('changeNum')}
                      </button>
                    </th>
                    <th scope="col" className="col-num">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('changePctNum')}>
                        涨跌幅{sortArrow('changePctNum')}
                      </button>
                    </th>
                    <th scope="col" className="col-num">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('amplitudeNum')}>
                        振幅{sortArrow('amplitudeNum')}
                      </button>
                    </th>
                    <th scope="col" className="col-num">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('openNum')}>
                        今开{sortArrow('openNum')}
                      </button>
                    </th>
                    <th scope="col" className="col-num">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('highNum')}>
                        最高{sortArrow('highNum')}
                      </button>
                    </th>
                    <th scope="col" className="col-num">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('lowNum')}>
                        最低{sortArrow('lowNum')}
                      </button>
                    </th>
                    <th scope="col" className="col-num">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('volumeNum')}>
                        成交量{sortArrow('volumeNum')}
                      </button>
                    </th>
                    <th scope="col" className="col-num">
                      <button type="button" className="asset-wl-sort" onClick={() => toggleSort('amountNum')}>
                        成交额{sortArrow('amountNum')}
                      </button>
                    </th>
                    {!isRecentTab && onRemoveWatchlistItem ? (
                      <th scope="col" className="col-act" aria-label="操作" />
                    ) : null}
                  </tr>
                </thead>
                <tbody>
                  {sortedWatchlist.length > 0 ? (
                    sortedWatchlist.map((item, idx) => {
                      const isSelected = activePreviewItem?.symbol === item.symbol;
                      const toneCls = item.tone && item.tone !== 'flat' ? ` tone-${item.tone}` : '';
                      const needsChoice = (editKeys.get(item.symbol)?.length || 0) > 1;
                      const removeLabel = needsChoice
                        ? `在板块管理中选择要移除的 ${item.name} 记录`
                        : `移出自选 ${item.name}${item.storedSymbol ? ` ${item.storedSymbol}` : ''}`;
                      const canDragRow = !memberTerm && !isRecentTab && Boolean(onReorderWatchlistItems) && sortedWatchlist.length > 1;
                      const rowDropCls =
                        dragOverRow?.symbol === item.symbol && dragRowSymbol && dragRowSymbol !== item.symbol
                          ? ` is-drop-${dragOverRow.pos}`
                          : '';
                      return (
                        <tr
                          key={`${item.listName || 'default'}:${item.symbol}`}
                          className={`asset-wl-row${isSelected ? ' is-selected' : ''}${dragRowSymbol === item.symbol ? ' is-dragging' : ''}${rowDropCls}`}
                          data-watchlist-symbol={item.symbol}
                          data-navigation-unavailable={item.navigationUnavailable}
                          draggable={canDragRow}
                          title={item.navigationUnavailable || (canDragRow ? '单击预览走势，双击进入详情，拖动可调整顺序' : '单击预览走势，双击进入个股详情')}
                          tabIndex={0}
                          onDragStart={(e) => {
                            if (!canDragRow) return;
                            setDragRowSymbol(item.symbol);
                            e.dataTransfer.effectAllowed = 'move';
                            e.dataTransfer.setData('text/plain', item.symbol);
                          }}
                          onDragOver={(e) => {
                            if (!canDragRow || !dragRowSymbol || dragRowSymbol === item.symbol) return;
                            e.preventDefault();
                            e.dataTransfer.dropEffect = 'move';
                            const rect = e.currentTarget.getBoundingClientRect();
                            const pos: 'before' | 'after' = e.clientY >= rect.top + rect.height / 2 ? 'after' : 'before';
                            setDragOverRow((prev) => (prev?.symbol === item.symbol && prev.pos === pos ? prev : { symbol: item.symbol, pos }));
                          }}
                          onDragLeave={(e) => {
                            if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
                              setDragOverRow((prev) => (prev?.symbol === item.symbol ? null : prev));
                            }
                          }}
                          onDrop={(e) => {
                            if (!canDragRow || !dragRowSymbol || !targetWatchlistId) return;
                            e.preventDefault();
                            const pos = dragOverRow?.symbol === item.symbol ? dragOverRow.pos : 'before';
                            const nextOrder = reorderListByTarget(
                              sortedWatchlist.map((row) => row.symbol),
                              dragRowSymbol,
                              item.symbol,
                              pos,
                            );
                            setDragRowSymbol('');
                            setDragOverRow(null);
                            if (nextOrder) {
                              if (sortBy.key !== 'index') setSortBy({ key: 'index', dir: 'asc' });
                              void onReorderWatchlistItems?.(
                                targetWatchlistId,
                                nextOrder.flatMap((code) => editKeys.get(code) || [code]),
                              );
                            }
                          }}
                          onDragEnd={() => {
                            setDragRowSymbol('');
                            setDragOverRow(null);
                          }}
                          onClick={() => {
                            setSelectedWlSymbol(item.symbol);
                            if (!item.navigationUnavailable) onPreviewSymbol?.(item.symbol);
                          }}
                          onDoubleClick={item.navigationUnavailable ? undefined : () => navigateToStock(item.symbol)}
                          onKeyDown={(e) => {
                            if (!item.navigationUnavailable && e.key === 'Enter') {
                              e.preventDefault();
                              navigateToStock(item.symbol);
                            }
                          }}
                        >
                          <td className="col-idx">{idx + 1}</td>
                          <td className="col-code">
                            <span className="asset-wl-code-text">{item.symbol}</span>
                          </td>
                          <td className="col-name">
                            <span className="asset-wl-name-text">{item.name}</span>
                          </td>
                          <td className={`col-num${toneCls}`} title={item.navigationUnavailable || item.quoteInfo}>
                            {item.navigationUnavailable ? '缺市场代码' : item.price || '—'}
                          </td>
                          <td className={`col-num${toneCls}`}>{item.change || '—'}</td>
                          <td className={`col-num${toneCls}`}>{item.changePct || '—'}</td>
                          <td className="col-num">{item.amplitude || '—'}</td>
                          <td className="col-num">{item.open || '—'}</td>
                          <td className="col-num">{item.high || '—'}</td>
                          <td className="col-num">{item.low || '—'}</td>
                          <td className="col-num">{item.volume || '—'}</td>
                          <td className="col-num">{item.amount || '—'}</td>
                          {!isRecentTab && onRemoveWatchlistItem ? (
                            <td className="col-act">
                              <button
                                type="button"
                                className="asset-wl-del-btn"
                                data-watchlist-remove={item.symbol}
                                title={removeLabel}
                                aria-label={removeLabel}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  if (needsChoice) setManagerOpen(true);
                                  else void handleRemoveRow(item);
                                }}
                              >
                                ×
                              </button>
                            </td>
                          ) : null}
                        </tr>
                      );
                    })
                  ) : (
                    <tr className="asset-wl-empty-row">
                      <td colSpan={!isRecentTab && onRemoveWatchlistItem ? 13 : 12} className="asset-wl-empty-cell">
                        {memberTerm
                          ? '当前列表未匹配到标的，请修改或清空筛选'
                          : isRecentTab
                            ? '暂无浏览记录'
                            : '当前板块暂无自选，下方输入代码或简拼回车加入'}
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
              {!isRecentTab ? (
                <WatchlistInlineAddForm
                  accountNamespace={accountNamespace}
                  targetWatchlistId={targetWatchlistId}
                  resetKey={selectedListFilter}
                  queryAssetCandidates={queryAssetCandidates}
                  onAddWatchlistSymbol={onAddWatchlistSymbol}
                  onAddedSymbol={(sym) => setSelectedWlSymbol(sym)}
                />
              ) : null}
            </div>
          </div>

          <WatchlistPreviewAside
            activePreviewItem={activePreviewItem}
            activePreviewBars={activePreviewBars}
            onOpenDetail={(sym) => navigateToStock(sym)}
          />
        </section>

        <WatchlistManagerModal
          open={managerOpen}
          onClose={() => setManagerOpen(false)}
          watchlists={watchlists}
          liveWatchlist={liveWatchlist}
          initialGroupId={activeWatchlist?.id || watchlists[0]?.id || ''}
          queryAssetCandidates={queryAssetCandidates}
          onCreateWatchlist={onCreateWatchlist}
          onRenameWatchlist={onRenameWatchlist}
          onDeleteWatchlist={onDeleteWatchlist}
          onReorderWatchlists={onReorderWatchlists}
          onAddWatchlistSymbol={onAddWatchlistSymbol}
          onRemoveWatchlistItem={onRemoveWatchlistItem}
          onReorderWatchlistItems={onReorderWatchlistItems}
        />

        <TeamWatchlistPoolsModal
          open={teamPoolsOpen}
          onClose={() => setTeamPoolsOpen(false)}
          selectedListFilter={selectedListFilter}
          watchlists={watchlists}
          onCreateWatchlist={onCreateWatchlist}
          onAddWatchlistSymbol={onAddWatchlistSymbol}
          onPoolsCountChange={setTeamPoolsCount}
        />

        <GlassModal
          open={Boolean(confirmDeleteGroup)}
          onClose={() => setConfirmDeleteGroup(null)}
          title="删除板块"
          size="sm"
          className="asset-wl-confirm-dialog"
          footer={
            <>
              <Button variant="secondary" size="sm" autoFocus onClick={() => setConfirmDeleteGroup(null)}>
                取消
              </Button>
              <Button
                variant="danger"
                size="sm"
                onClick={() => {
                  const target = confirmDeleteGroup;
                  if (!target) return;
                  setConfirmDeleteGroup(null);
                  if (activeWatchlist?.id === target.id) {
                    const nextWl = watchlists.find((w) => w.id !== target.id);
                    setSelectedListFilter(nextWl?.id || '');
                  }
                  void onDeleteWatchlist?.(target.id);
                }}
              >
                确认删除
              </Button>
            </>
          }
        >
          {confirmDeleteGroup ? (
            <p className="asset-wl-confirm-desc">
              确认删除板块「{confirmDeleteGroup.name}」吗？
              {confirmDeleteGroup.count > 0
                ? `内含的 ${confirmDeleteGroup.count} 只自选股也将从该板块移除。`
                : '删除后无法恢复。'}
            </p>
          ) : null}
        </GlassModal>
      </section>
    );
  }

  const detailActionControls = (
    <AssetDetailActionControls
      symbol={symbol}
      assetType={assetType}
      assetName={assetName}
      loading={loading}
      watchlists={watchlists}
      watchlistItems={watchlistItems as WatchlistLiveItem[]}
      fingptHandoffHref={fingptHandoffHref}
      onHandoffToFinGPT={onHandoffToFinGPT}
      onCreateWatchlist={onCreateWatchlist}
      onAddWatchlistSymbol={onAddWatchlistSymbol}
      onRemoveWatchlistItem={onRemoveWatchlistItem}
    />
  );

  const hasCockpitData = Boolean(
    terminalSnapshot || quoteMetrics.length > 0 || windMetrics.length > 0 || topicBlocks.length > 0,
  );

  return (
    <section
      className="asset-observation-page"
      data-rwb-react-asset="true"
      data-asset-identity={assetIdentity}
      data-asset-view={activeTopic}
      data-observation-id={observationId}
    >
      {f9 !== null ? <AssetF9View symbol={symbol} assetType={assetType} {...(f9 || {})} /> : null}
      <form className="asset-select-form" data-asset-select="" hidden>
        <input type="hidden" name="asset" defaultValue={symbol} />
        <input type="hidden" name="asset_type" defaultValue={assetType} />
      </form>

      {!terminalSnapshot || error ? (
        <div className="rwb-sticky-page-head">
          <header className="asset-page-head">
            <div className="asset-title-group">
              <div className="asset-title-row">
                <a className="asset-back-link" href="#/assets" data-tooltip="返回自选行情">
                  ← 自选
                </a>
                <h1>{assetName || title}</h1>
                {symbol ? <span className="asset-code-chip">{symbol}</span> : null}
                {marketLabel ? <span className="asset-market-chip">{marketLabel}</span> : null}
              </div>
            </div>
            <div className="asset-head-controls">{detailActionControls}</div>
          </header>
        </div>
      ) : null}

      <div className="asset-notices" data-asset-workspace-notices="">
        {notices.map((n, idx) => (
          <StatusBanner key={n.id || `asset-notice-${idx}`} tone={toTone(n.tone)}>
            {n.text}
          </StatusBanner>
        ))}
      </div>

      {drawerOpen ? (
        <aside ref={listDrawerAsideRef} className="asset-list-drawer" aria-label="自选与持仓清单">
          <GlassCard
            title="自选股与观察列表"
            elevated
            actions={
              <Button
                type="button"
                variant="ghost"
                data-asset-list-close=""
                onClick={() => {
                  setDrawerOpen(false);
                  onToggleListDrawer?.(false);
                }}
              >
                <ShellIcon name="close" />
              </Button>
            }
          >
            {watchlistNames.length > 0 ? (
              <div className="asset-watchlist-names">
                {watchlistNames.map((name) => (
                  <Badge key={name} tone={name === activeListName ? 'info' : 'neutral'}>
                    {name}
                  </Badge>
                ))}
              </div>
            ) : null}
            <form
              className="asset-list-filter"
              data-asset-list-filter=""
              onSubmit={(e) => e.preventDefault()}
            >
              <input
                ref={listFilterInputRef}
                name="query"
                type="search"
                className="rwb-input"
                data-asset-list-query=""
                aria-label="筛选自选股"
                placeholder="输入代码筛选"
                autoComplete="off"
                value={listFilterQuery}
                onChange={(e) => setListFilterQuery(e.currentTarget.value)}
              />
              {listFilterQuery ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  data-asset-list-filter-clear=""
                  aria-label="清空自选筛选"
                  onClick={() => {
                    setListFilterQuery('');
                    listFilterInputRef.current?.focus?.({ preventScroll: true });
                  }}
                >
                  清空
                </Button>
              ) : null}
            </form>
            <form className="asset-watchlist-create" data-asset-watchlist-create="">
              <input
                name="name"
                type="text"
                className="rwb-input"
                required
                maxLength={80}
                placeholder="新建自选列表名称"
              />
              <Button type="submit" variant="ghost">
                创建列表
              </Button>
            </form>
            <WatchlistImportHost
              accountNamespace={accountNamespace}
              draftInstanceId={draftInstanceId}
              listsJson={listsJson}
              onImportWatchlist={onImportWatchlist}
            />
            {(() => {
              if (!watchlistItems.length) {
                return <div className="rwb-muted">当前分组暂无标的，可上传或导入自选列表。</div>;
              }
              const q = listFilterQuery.normalize('NFKC').trim().toUpperCase();
              const filteredItems = filterWatchlistMembers(watchlistItems, q);
              if (!filteredItems.length) {
                return (
                  <div className="asset-wl-filter-empty" role="status">
                    <span>未匹配到「{listFilterQuery.trim()}」的自选标的</span>
                    <Button
                      type="button"
                      variant="ghost"
                      size="sm"
                      data-asset-list-filter-clear=""
                      onClick={() => {
                        setListFilterQuery('');
                        listFilterInputRef.current?.focus?.({ preventScroll: true });
                      }}
                    >
                      清空筛选
                    </Button>
                  </div>
                );
              }
              return (
                <div className="asset-watchlist-items">
                  {filteredItems.map((item) => (
                    <button
                      key={`${item.listName || 'default'}-${item.symbol}`}
                      type="button"
                      className={`asset-watchlist-row${item.active || item.symbol === symbol ? ' is-active' : ''}`}
                      data-asset-watchlist-symbol={item.symbol}
                      disabled={Boolean(item.navigationUnavailable)}
                      title={item.navigationUnavailable}
                      data-asset-list-code={`${item.symbol.toUpperCase()} ${(item.name || '').toUpperCase()}`.trim()}
                      onClick={onSelectSymbol ? () => onSelectSymbol(item.symbol) : undefined}
                    >
                      <div className="asset-watchlist-title">
                        <strong>{item.name}</strong>
                        <span className="rwb-muted">
                          {item.symbol}
                          {item.navigationUnavailable ? ' · 缺市场代码' : ''}
                        </span>
                      </div>
                      <div className="asset-watchlist-quote">
                        {item.price ? <span>{item.price}</span> : null}
                        {item.changePct ? (
                          <span className={item.tone && item.tone !== 'flat' ? `tone-${item.tone}` : undefined}>
                            {item.changePct}
                          </span>
                        ) : null}
                      </div>
                    </button>
                  ))}
                </div>
              );
            })()}
          </GlassCard>
        </aside>
      ) : null}

      {error && !hasCockpitData ? (
        <StateView variant="error" title="标的数据加载失败">
          <p>{error}</p>
        </StateView>
      ) : loading && !hasCockpitData ? (
        <StateView variant="loading" layout="split" title="正在加载标的工作台">
          <p>正在同步 {symbol || '标的'} 行情与研究数据。</p>
        </StateView>
      ) : (
        <>
          {error ? (
            <StatusBanner tone="danger" title="行情刷新异常">
              {error}
            </StatusBanner>
          ) : null}
          <div
            className={`asset-wind-cockpit${terminalSnapshot || windRail || quoteMetrics.length > 0 || windMetrics.length > 0 ? ' has-rail' : ''}${terminalSnapshot && windRail?.vm ? (windRail.isDual ? ' rwb-rail-dual' : ' rwb-rail-single') : ''}`}
          >
            <GlassSurface className="rwb-card asset-chart-card asset-cockpit-main">
              <KlineOverlayToolbar symbol={symbol} />
              <div className="asset-chart-slot" data-asset-chart-slot="">
                {chartController ? <AssetChartTerminal controller={chartController} /> : null}
              </div>
            </GlassSurface>

            {terminalSnapshot || windRail || quoteMetrics.length > 0 || windMetrics.length > 0 ? (
              <GlassSurface
                className={`rwb-card asset-cockpit-rail${terminalSnapshot && windRail?.vm ? ` rwb-has-wind-rail ${windRail.isDual ? 'is-dual' : 'is-single'}` : ''}`}
                aria-label="标的报价与基本面概览"
              >
                {terminalSnapshot ? (
                  <>
                    <div className="asset-rail-hero">
                      <div className="asset-rail-hero-top">
                        <div className="asset-rail-price-block">
                          <strong
                            className={`asset-rail-price${terminalSnapshot.tone && terminalSnapshot.tone !== 'flat' ? ` tone-${terminalSnapshot.tone}` : ''}`}
                          >
                            {terminalSnapshot.price || '--'}
                          </strong>
                          {terminalSnapshot.change || terminalSnapshot.changePct ? (
                            <div
                              className={`asset-rail-delta${terminalSnapshot.tone && terminalSnapshot.tone !== 'flat' ? ` tone-${terminalSnapshot.tone}` : ''}`}
                            >
                              {terminalSnapshot.change ? <span>{terminalSnapshot.change}</span> : null}
                              {terminalSnapshot.changePct ? <span>{terminalSnapshot.changePct}</span> : null}
                            </div>
                          ) : null}
                        </div>
                        <div className="asset-rail-identity" aria-label="标的简称与代码">
                          {assetName || title ? <strong className="asset-rail-name">{assetName || title}</strong> : null}
                          {symbol ? <span className="asset-rail-code">{symbol}</span> : null}
                        </div>
                      </div>
                      <div className="asset-rail-meta">
                        <div className="asset-rail-meta-stamp">
                          {terminalSnapshot.marketStamp ? <span>{terminalSnapshot.marketStamp}</span> : null}
                          {terminalSnapshot.quoteDate ? <span>{terminalSnapshot.quoteDate}</span> : null}
                          {windRail?.vm ? (
                            <AssetWindRailLiveStamp
                              liveTime={windRail.vm.liveTime}
                              tradingStatus={windRail.vm.tradingStatus}
                            />
                          ) : null}
                        </div>
                        {detailActionControls}
                        {windRail?.vm ? (
                          <AssetWindRailHeadTools
                            badges={windRail.vm.badges}
                            isDual={windRail.isDual}
                            wideViewport={windRail.wideViewport}
                            onToggleLayout={windRail.onToggleLayout}
                          />
                        ) : null}
                      </div>
                    </div>

                    {windRail?.vm ? (
                      <AssetWindRail
                        vm={windRail.vm}
                        isDual={windRail.isDual}
                        layoutPref={windRail.layoutPref}
                        activeTab={windRail.activeTab}
                        loadingTab={windRail.loadingTab}
                        orderBookUnit={windRail.orderBookUnit}
                        onToggleOrderBookUnit={windRail.onToggleOrderBookUnit}
                        onSelectTab={windRail.onSelectTab}
                        onOpenF9={windRail.onOpenF9}
                        onNewsClick={windRail.onNewsClick}
                      />
                    ) : (
                      <AssetTerminalRailFallback
                        terminalSnapshot={terminalSnapshot}
                        topicTabs={topicTabs}
                        onSelectTopic={onSelectTopic}
                      />
                    )}
                  </>
                ) : (
                  <div className="asset-rail-section asset-rail-kv">
                    {[...quoteMetrics, ...windMetrics].map((m) => (
                      <div key={m.label} className="asset-rail-kv-row">
                        <span className="asset-rail-k">{m.label}</span>
                        <strong className={`asset-rail-v${m.tone && m.tone !== 'default' ? ` tone-${m.tone}` : ''}`}>
                          {m.value}
                        </strong>
                      </div>
                    ))}
                  </div>
                )}
              </GlassSurface>
            ) : null}
          </div>

          <AssetTopicPanel
            activeTopic={activeTopic}
            topicTabs={topicTabs}
            topicBlocks={topicBlocks}
            topicLoading={topicLoading}
            topicError={topicError}
            themeVersion={themeVersion}
            onSelectTopic={onSelectTopic}
          />

          <StockResonancePanel symbol={symbol} assetName={assetName || title} />
          <form data-asset-note="" hidden />
          <form data-asset-alert="" hidden />
        </>
      )}
    </section>
  );
}
