import React, { useEffect, useRef, useState } from 'react';
import { Button, RefreshButton } from '../components';
import { ShellIcon } from '../icons';
import {
  type AssetWorkspaceExtendedProps,
  type WatchlistLiveItem,
  sanitizeHref,
} from './asset-workspace-helpers';

export function AssetDetailActionControls({
  symbol,
  assetType,
  assetName,
  loading,
  watchlists,
  watchlistItems,
  fingptHandoffHref = '#/fingpt',
  onHandoffToFinGPT,
  onCreateWatchlist,
  onAddWatchlistSymbol,
  onRemoveWatchlistItem,
}: {
  symbol: string;
  assetType: string;
  assetName?: string;
  loading?: boolean;
  watchlists: Array<{ id: string; name: string }>;
  watchlistItems: WatchlistLiveItem[];
  fingptHandoffHref?: string;
  onHandoffToFinGPT?: AssetWorkspaceExtendedProps['onHandoffToFinGPT'];
  onCreateWatchlist?: AssetWorkspaceExtendedProps['onCreateWatchlist'];
  onAddWatchlistSymbol?: AssetWorkspaceExtendedProps['onAddWatchlistSymbol'];
  onRemoveWatchlistItem?: AssetWorkspaceExtendedProps['onRemoveWatchlistItem'];
}) {
  const [starMenuOpen, setStarMenuOpen] = useState(false);
  const [starNewGroup, setStarNewGroup] = useState('');
  const [starBusyId, setStarBusyId] = useState('');
  const starWrapRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    setStarMenuOpen(false);
    setStarNewGroup('');
  }, [symbol]);

  useEffect(() => {
    if (!starMenuOpen) return;
    const onPointerDown = (e: MouseEvent) => {
      if (starWrapRef.current && !starWrapRef.current.contains(e.target as Node | null)) {
        setStarMenuOpen(false);
      }
    };
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setStarMenuOpen(false);
    };
    globalThis.document?.addEventListener('mousedown', onPointerDown);
    globalThis.addEventListener?.('keydown', onKeyDown);
    return () => {
      globalThis.document?.removeEventListener('mousedown', onPointerDown);
      globalThis.removeEventListener?.('keydown', onKeyDown);
    };
  }, [starMenuOpen]);

  const matchedWatchlistEntries = watchlistItems.filter((item) => item.symbol === symbol);
  const starredKeys = new Map<string, string>();
  const ambiguousGroups = new Set<string>();
  for (const entry of matchedWatchlistEntries) {
    if (!entry.listId) continue;
    if (entry.storedAssetType && entry.storedAssetType !== assetType) {
      ambiguousGroups.add(entry.listId);
      continue;
    }
    const key = entry.storedSymbol || entry.symbol;
    const previousKey = starredKeys.get(entry.listId);
    if (previousKey && previousKey !== key) ambiguousGroups.add(entry.listId);
    starredKeys.set(entry.listId, key);
  }
  const isInWatchlist =
    starredKeys.size > 0 ||
    matchedWatchlistEntries.some(
      (entry) => !entry.listId && (!entry.storedAssetType || entry.storedAssetType === assetType),
    );
  const defaultWatchlistId = watchlists[0]?.id || '';
  const detailGroupCounts = new Map<string, number>();
  for (const item of watchlistItems) {
    const key = item.listId || item.listName || '';
    if (key) detailGroupCounts.set(key, (detailGroupCounts.get(key) || 0) + 1);
  }

  return (
    <div className="asset-rail-meta-actions" role="group" aria-label="标的快捷操作">
      <div className="asset-star-wrap" ref={starWrapRef}>
        <form className="asset-quick-star-form" data-watchlist-item="" hidden>
          <input type="hidden" name="asset" value={symbol} />
          <input type="hidden" name="name" value={assetName || symbol} />
          <input type="hidden" name="watchlist_id" value={defaultWatchlistId} />
        </form>
        <Button
          variant="ghost"
          size="sm"
          className={`asset-star-btn${isInWatchlist ? ' is-starred' : ''}`}
          disabled={!symbol}
          pressed={isInWatchlist}
          aria-expanded={starMenuOpen}
          aria-haspopup="menu"
          data-tooltip={isInWatchlist ? '管理所在自选板块' : '加入自选板块'}
          onClick={() => {
            if (!symbol) return;
            if (!watchlists.length && onAddWatchlistSymbol) {
              void onAddWatchlistSymbol({
                watchlistId: '',
                asset: symbol,
                asset_type: assetType,
                name: assetName || symbol,
              });
              return;
            }
            setStarMenuOpen((v) => !v);
          }}
        >
          {isInWatchlist ? '★ 已自选' : '☆ 加自选'}
        </Button>
        {starMenuOpen ? (
          <div className="asset-star-popover" role="menu" aria-label="选择自选板块">
            <div className="asset-star-pop-head">加入自选板块</div>
            {ambiguousGroups.size > 0 ? (
              <div className="asset-star-pop-head">同码记录请在「板块管理」按原代码操作</div>
            ) : null}
            <div className="asset-star-pop-list">
              {watchlists.map((wl) => {
                const key = starredKeys.get(wl.id);
                const checked = Boolean(key);
                const needsChoice = ambiguousGroups.has(wl.id);
                const choiceMessage = '请在自选列表的「板块管理」按原代码操作';
                const count = detailGroupCounts.get(wl.id) ?? detailGroupCounts.get(wl.name) ?? 0;
                const busy = starBusyId === wl.id;
                return (
                  <button
                    key={wl.id}
                    type="button"
                    role="menuitemcheckbox"
                    aria-checked={checked}
                    className={`asset-star-pop-item${checked ? ' is-checked' : ''}`}
                    disabled={busy || needsChoice}
                    title={needsChoice ? choiceMessage : undefined}
                    onClick={() => {
                      if (!symbol || busy || needsChoice) return;
                      setStarBusyId(wl.id);
                      const task = checked
                        ? onRemoveWatchlistItem?.(wl.id, key || symbol)
                        : onAddWatchlistSymbol?.({
                            watchlistId: wl.id,
                            asset: symbol,
                            asset_type: assetType,
                            name: assetName || symbol,
                          });
                      void Promise.resolve(task).finally(() => setStarBusyId(''));
                    }}
                  >
                    <span className={`asset-star-check${checked ? ' is-checked' : ''}`} aria-hidden="true">
                      {checked ? '✓' : ''}
                    </span>
                    <span className="asset-star-pop-name">{wl.name}</span>
                    <span className="asset-wl-group-count">{count}</span>
                  </button>
                );
              })}
            </div>
            {onCreateWatchlist && onAddWatchlistSymbol ? (
              <form
                className="asset-star-pop-create"
                onSubmit={(e) => {
                  e.preventDefault();
                  const clean = starNewGroup.trim();
                  if (!clean || starBusyId) return;
                  setStarBusyId('__create__');
                  setStarNewGroup('');
                  void onCreateWatchlist(clean)
                    .then((res) => {
                      if (res && res.ok !== false && res.id) {
                        return onAddWatchlistSymbol({
                          watchlistId: res.id,
                          asset: symbol,
                          asset_type: assetType,
                          name: assetName || symbol,
                        });
                      }
                      return undefined;
                    })
                    .finally(() => setStarBusyId(''));
                }}
              >
                <input
                  type="text"
                  className="asset-wl-create-input"
                  value={starNewGroup}
                  onChange={(e) => setStarNewGroup(e.currentTarget.value)}
                  maxLength={80}
                  placeholder="+ 新建板块并加入，回车确认"
                  aria-label="新建板块并加入当前股票"
                  disabled={Boolean(starBusyId)}
                />
              </form>
            ) : null}
          </div>
        ) : null}
      </div>
      <a
        className="rwb-btn rwb-btn-primary asset-rail-research-btn"
        href={sanitizeHref(fingptHandoffHref) || '#/fingpt'}
        data-asset-handoff="fingpt"
        onClick={
          onHandoffToFinGPT
            ? (e) => {
                e.preventDefault();
                e.stopPropagation();
                onHandoffToFinGPT(symbol);
              }
            : undefined
        }
      >
        <ShellIcon name="chat" />
        <span>发起深研</span>
      </a>
      <form className="asset-observation-form" data-asset-observation="">
        <input type="hidden" name="asset" value={symbol} />
        <input type="hidden" name="asset_type" value={assetType} />
        <RefreshButton
          type="submit"
          iconOnly
          size="md"
          className="asset-icon-action"
          data-asset-action="refresh"
          loading={Boolean(loading)}
          disabled={!symbol}
          aria-label="刷新数据"
          title="刷新数据"
        />
      </form>
    </div>
  );
}
