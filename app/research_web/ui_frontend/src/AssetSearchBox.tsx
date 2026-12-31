import { canonicalSymbol, isRegionalIndex, isStockCode, marketLabel, overseasIndices, rankCandidates } from './asset-candidates';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Button } from './components';
import type {
  AssetSearchItem,
  AssetSearchResponse,
  AssetSearchStatus,
} from './workspace-types';

const VALID_MULTI_RE = /^[A-Za-z0-9][A-Za-z0-9._-]{1,31}$/;
const MULTI_ASSET_TYPES = new Set(['stock', 'index', 'etf', 'fund', 'bond', 'futures', 'commodity']);
const VALID_RESPONSE_STATUSES = new Set(['loading', 'ready', 'stale', 'error', 'unavailable']);
const RECENT_DISPLAY_LIMIT = 8;
const MAX_RECENT_STORED = 8;
const DEFAULT_SEARCH_DEBOUNCE_MS = 180;

function getDefaultStorage(): StorageLike | null {
  try {
    return typeof globalThis !== 'undefined' ? (globalThis.localStorage ?? null) : null;
  } catch {
    return null;
  }
}

export function normalizeAssetSearch(value: unknown): string {
  return String(value || '').normalize('NFKC').trim().toLowerCase().slice(0, 120);
}

function detectAssetTypeFallback(symbol: string): string {
  const upper = canonicalSymbol(symbol);
  if (!upper) return 'stock';
  if (isRegionalIndex(upper)) return 'index';
  if (['HSI', 'HSTECH', 'HSCEI', 'DJI', 'NASDAQ', 'NDX.GI', 'SP500', 'SSE', 'CSI300', 'CHINEXT'].includes(upper)) {
    return 'index';
  }
  if (
    /^(?:000001|000300|000688|000905|000852|000016)\.SH$|^(?:399001|399006|399300)\.SZ$|^899050\.BJ$|^(?:000\d{3}|9[35]\d{4}|[HNL]\d{5})\.CSI$|^[A-Z0-9]{4,12}\.(?:CNI|SSI)$|^801\d{3}\.SI$/.test(
      upper,
    )
  ) {
    return 'index';
  }
  if (/^(?:51|56|58)\d{4}\.SH$|^159\d{3}\.SZ$/.test(upper)) return 'etf';
  return 'stock';
}

export function assetCategoryBadge(symbol = '', fallback = '', assetType = ''): string {
  const upper = canonicalSymbol(symbol);
  const type = String(assetType || '').trim().toLowerCase() || (upper ? detectAssetTypeFallback(upper) : '');
  if (type === 'index') return '指数';
  if (type === 'etf') return 'ETF';
  if (type === 'bond') return '债券';
  if (type === 'fund') return '基金';
  if (type === 'futures') return '期货';
  if (type === 'commodity') return '商品';
  if (upper.endsWith('.SH') || upper.endsWith('.SZ') || upper.endsWith('.BJ')) return 'A股';
  if (upper.endsWith('.HK')) return '港股';
  if (upper.endsWith('.US')) return '美股';
  return String(fallback || upper.split('.')[1] || '').trim();
}

export function marketTagForSymbol(symbol = '', fallback = '', assetType = ''): string {
  return assetCategoryBadge(symbol, fallback, assetType);
}

function validStockItem(item: AssetSearchItem | null | undefined): item is AssetSearchItem {
  return Boolean(
    item &&
      item.asset_type === 'stock' &&
      typeof item.asset === 'string' &&
      isStockCode(canonicalSymbol(item.asset)) &&
      typeof item.name === 'string' &&
      item.name.trim(),
  );
}

function validMultiItem(item: AssetSearchItem | null | undefined): item is AssetSearchItem {
  return Boolean(
    item &&
      item.asset_type &&
      typeof item.asset === 'string' &&
      MULTI_ASSET_TYPES.has(item.asset_type) &&
      (item.asset_type !== 'stock' || isStockCode(canonicalSymbol(item.asset))) &&
      VALID_MULTI_RE.test(item.asset) &&
      typeof item.name === 'string' &&
      item.name.trim(),
  );
}

function recentStorageKey(accountId: string): string {
  const id = String(accountId || 'single-user').trim() || 'single-user';
  return `rwb.asset.recent.v1:${id}`;
}

interface StorageLike {
  getItem?: (key: string) => string | null;
  setItem?: (key: string, value: string) => void;
  removeItem?: (key: string) => void;
}

export function readRecentHistory(
  storage: StorageLike | null | undefined,
  accountId: string,
  limit = RECENT_DISPLAY_LIMIT,
): AssetSearchItem[] {
  try {
    if (!storage || typeof storage.getItem !== 'function') return [];
    const raw = storage.getItem(recentStorageKey(accountId));
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    const out: AssetSearchItem[] = [];
    const seen = new Set<string>();
    for (const row of parsed) {
      const sym = canonicalSymbol(String(row?.symbol || row?.asset || ''), row?.assetType || row?.asset_type);
      if (!sym || seen.has(sym)) continue;
      seen.add(sym);
      const name = String(row?.name || sym).trim();
      const assetType = String(row?.assetType || row?.asset_type || detectAssetTypeFallback(sym)).trim();
      out.push({
        asset: sym,
        name,
        asset_type: assetType,
        exchange: isRegionalIndex(sym) ? '' : sym.split('.').at(-1),
        tag: marketTagForSymbol(sym, '', assetType),
      });
      if (out.length >= limit) break;
    }
    return out;
  } catch {
    return [];
  }
}

export function recordRecentHistory(
  item: AssetSearchItem,
  storage: StorageLike | null | undefined,
  accountId: string,
): void {
  try {
    if (!storage || typeof storage.getItem !== 'function' || typeof storage.setItem !== 'function') return;
    const sym = canonicalSymbol(String(item?.asset || ''), item?.asset_type);
    if (!sym) return;
    const name = String(item?.name || sym).trim();
    const assetType = String(item?.asset_type || detectAssetTypeFallback(sym)).trim();
    const key = recentStorageKey(accountId);
    const raw = storage.getItem(key);
    const parsed = raw ? JSON.parse(raw) : [];
    const list = Array.isArray(parsed) ? parsed : [];
    const next = [
      { symbol: sym, name, assetType },
      ...list.filter((row: { symbol?: string; assetType?: string; asset_type?: string }) => canonicalSymbol(String(row?.symbol || ''), row?.assetType || row?.asset_type) !== sym),
    ].slice(0, MAX_RECENT_STORED);
    storage.setItem(key, JSON.stringify(next));
  } catch {
    // Ignore storage quota or private-mode failures.
  }
}

export function clearRecentHistory(storage: StorageLike | null | undefined, accountId: string): void {
  try {
    if (!storage || typeof storage.removeItem !== 'function') return;
    storage.removeItem(recentStorageKey(accountId));
  } catch {
    // Ignore storage failures.
  }
}

function nextVerticalIndex(key: string, count: number, current: number): number | null {
  if (count <= 0) return null;
  if (key === 'Home') return 0;
  if (key === 'End') return count - 1;
  if (key === 'ArrowDown') return current < 0 ? 0 : (current + 1) % count;
  if (key === 'ArrowUp') return current <= 0 ? count - 1 : current - 1;
  return null;
}

export async function fetchMultiAssetDirectoryItems(
  query: string,
  options?: { signal?: AbortSignal; limit?: number },
): Promise<AssetSearchItem[]> {
  const q = String(query || '').trim();
  if (!q || typeof globalThis.fetch !== 'function') return [];
  const limit = Math.max(1, Math.min(20, options?.limit ?? 12));
  try {
    const resp = await globalThis.fetch(
      `/api/research/fingpt-harness/mentions?q=${encodeURIComponent(q)}&limit=${encodeURIComponent(String(limit))}`,
      {
        credentials: 'same-origin',
        headers: { Accept: 'application/json' },
        signal: options?.signal,
      },
    );
    if (!resp.ok) return [];
    const payload = (await resp.json()) as { tickers?: Array<Record<string, unknown>> };
    const rows = Array.isArray(payload?.tickers) ? payload.tickers : [];
    const out: AssetSearchItem[] = [];
    for (const row of rows) {
      const asset = String(row?.symbol || row?.id || '').trim().toUpperCase();
      const name = String(row?.name || asset).trim();
      const assetType = String(row?.asset_type || 'stock').trim().toLowerCase();
      if (!asset || !name) continue;
      if (!['stock', 'index', 'etf', 'fund', 'bond', 'futures', 'commodity'].includes(assetType)) continue;
      const suffix = asset.includes('.') ? asset.split('.').pop() || '' : '';
      const exchange = String(row?.market || suffix).trim().toUpperCase();
      out.push({
        asset,
        name: name.slice(0, 120),
        exchange: suffix || exchange,
        asset_type: assetType,
      });
    }
    return out;
  } catch {
    return [];
  }
}

export async function defaultFetchSearchAssets(
  query: string,
  options?: { signal?: AbortSignal; limit?: number },
): Promise<AssetSearchResponse> {
  const limit = options?.limit ?? 20;
  const [resp, multiItems] = await Promise.all([
    globalThis.fetch(
      `/api/research/assets/search?q=${encodeURIComponent(query)}&limit=${encodeURIComponent(String(limit))}`,
      {
        headers: { Accept: 'application/json' },
        signal: options?.signal,
      },
    ),
    fetchMultiAssetDirectoryItems(query, { signal: options?.signal, limit: Math.min(limit, 12) }),
  ]);
  if (!resp.ok) {
    if (multiItems.length) {
      return { status: 'ready', items: multiItems.slice(0, limit), total_count: multiItems.length };
    }
    let message = '证券目录读取失败，请重试。';
    try {
      const payload = await resp.json();
      if (payload?.detail) message = String(payload.detail);
      else if (payload?.message) message = String(payload.message);
    } catch {
      if (resp.status === 401 || resp.status === 403) message = '登录状态已失效，请重新登录后搜索。';
    }
    throw new Error(message);
  }
  const base = (await resp.json()) as AssetSearchResponse;
  if (!multiItems.length) return base;
  const baseItems = Array.isArray(base.items) ? base.items : [];
  const merged: AssetSearchItem[] = [];
  const seen = new Set<string>();
  const qLow = query.trim().toLowerCase();
  const exactMulti = multiItems.filter(
    (item) =>
      item.asset.toLowerCase() === qLow ||
      item.asset.split('.')[0].toLowerCase() === qLow ||
      item.name.toLowerCase() === qLow ||
      ['etf', 'fund', 'bond', 'commodity', 'futures'].includes(String(item.asset_type || '').toLowerCase()),
  );
  const restMulti = multiItems.filter((item) => !exactMulti.includes(item));
  // Keep exact stock/index hits first when query directly matches them, while letting multi-asset ETF/fund/bond/commodity surface immediately
  const exactBase = baseItems.filter(
    (item) =>
      String(item.asset || '').toLowerCase() === qLow ||
      String(item.asset || '').split('.')[0].toLowerCase() === qLow ||
      String(item.name || '').toLowerCase() === qLow,
  );
  const restBase = baseItems.filter((item) => !exactBase.includes(item));
  for (const item of [...exactBase, ...exactMulti, ...restBase, ...restMulti]) {
    const key = String(item?.asset || '').trim().toUpperCase();
    if (!key || seen.has(key)) continue;
    seen.add(key);
    merged.push(item);
    if (merged.length >= limit) break;
  }
  return {
    ...base,
    items: merged,
    total_count: Math.max(Number(base.total_count || 0), merged.length),
  };
}

export interface AssetSearchBoxProps {
  className?: string;
  accountNamespace?: string;
  currentAsset?: string;
  placeholder?: string;
  multiAsset?: boolean;
  debounceMs?: number;
  pollMs?: number;
  maxPollMs?: number;
  storage?: StorageLike | null;
  inputId?: string;
  listId?: string;
  searchAssets?: (query: string, options?: { signal?: AbortSignal; limit?: number }) => Promise<AssetSearchResponse>;
  searchLocalCatalog?: (query: string, options?: { limit?: number }) => AssetSearchItem[];
  onSelect?: (item: AssetSearchItem) => void | Promise<void>;
}

interface SearchState {
  query: string;
  items: AssetSearchItem[];
  status: AssetSearchStatus;
  open: boolean;
  selected: number;
  error: string;
  totalCount: number;
}

const INITIAL_STATE: SearchState = {
  query: '',
  items: [],
  status: 'idle',
  open: false,
  selected: -1,
  error: '',
  totalCount: 0,
};

/**
 * Native React Asset Search Box replacing `asset-search.mjs` DOM rendering.
 * Preserves `data-asset-search-slot`, `role="combobox"`/`role="listbox"`,
 * NFKC/pinyin normalization, debounced + polling cold-start/stale states,
 * recent history, keyboard navigation, and below-4px optical shadow dropdown.
 */
export function AssetSearchBox({
  className = '',
  accountNamespace = 'single-user',
  currentAsset = '',
  placeholder,
  multiAsset = true,
  debounceMs = DEFAULT_SEARCH_DEBOUNCE_MS,
  pollMs = 500,
  maxPollMs = 60000,
  storage,
  inputId = 'asset-search-input',
  listId = 'asset-search-results',
  searchAssets,
  searchLocalCatalog,
  onSelect,
}: AssetSearchBoxProps) {
  const resolvedPlaceholder = placeholder || (multiAsset ? '搜索代码 / 简称 / 简拼' : '代码 / 名称 / 简拼');
  const resolvedStorage: StorageLike | null =
    storage !== undefined ? storage : getDefaultStorage();

  const [inputValue, setInputValue] = useState('');
  const [state, setState] = useState<SearchState>(INITIAL_STATE);

  const slotRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const stateRef = useRef<SearchState>(INITIAL_STATE);
  const generationRef = useRef(0);
  const abortRef = useRef<AbortController | null>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const disposedRef = useRef(false);
  const ownerRef = useRef(accountNamespace);
  const currentAssetRef = useRef(currentAsset);
  const searchAssetsRef = useRef(searchAssets);
  const searchLocalRef = useRef(searchLocalCatalog);
  const onSelectRef = useRef(onSelect);
  const storageRef = useRef(resolvedStorage);

  searchAssetsRef.current = searchAssets;
  searchLocalRef.current = searchLocalCatalog;
  onSelectRef.current = onSelect;
  storageRef.current = resolvedStorage;

  const commitState = useCallback((next: SearchState | ((prev: SearchState) => SearchState)) => {
    if (disposedRef.current) return;
    const resolved = typeof next === 'function' ? next(stateRef.current) : next;
    stateRef.current = resolved;
    setState(resolved);
  }, []);

  const cancelPending = useCallback(() => {
    generationRef.current += 1;
    abortRef.current?.abort();
    abortRef.current = null;
    if (timerRef.current !== null) {
      clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  }, []);

  const validItem = useCallback(
    (item: AssetSearchItem | null | undefined): item is AssetSearchItem =>
      multiAsset ? validMultiItem(item) : validStockItem(item),
    [multiAsset],
  );

  const loadRecents = useCallback((): AssetSearchItem[] => {
    if (!multiAsset) return [];
    const acct = ownerRef.current;
    let list = readRecentHistory(storageRef.current, acct, RECENT_DISPLAY_LIMIT);
    if (!list.length && acct === 'local') {
      list = readRecentHistory(storageRef.current, 'single-user', RECENT_DISPLAY_LIMIT);
    }
    return list.filter(validItem);
  }, [multiAsset, validItem]);

  const openRecent = useCallback((): boolean => {
    if (disposedRef.current || !multiAsset) return false;
    if (stateRef.current.query) return false;
    const recents = loadRecents();
    commitState({
      query: '',
      items: recents,
      status: 'recent',
      open: true,
      selected: recents.length ? 0 : -1,
      error: '',
      totalCount: 0,
    });
    return recents.length > 0;
  }, [commitState, loadRecents, multiAsset]);

  const clearRecent = useCallback(() => {
    if (disposedRef.current) return;
    clearRecentHistory(storageRef.current, ownerRef.current);
    if (ownerRef.current === 'local') {
      clearRecentHistory(storageRef.current, 'single-user');
    }
    if (!stateRef.current.query) {
      commitState({
        ...stateRef.current,
        items: [],
        status: 'recent',
        open: true,
        selected: -1,
        error: '',
      });
    }
  }, [commitState]);

  const executeRead = useCallback(
    async (ticket: number, query: string, started: number): Promise<AssetSearchItem[]> => {
      const isCurrent = () =>
        !disposedRef.current && ticket === generationRef.current && ownerRef.current === accountNamespace;
      if (!isCurrent()) return [];

      const controller = new AbortController();
      abortRef.current = controller;
      try {
        const localHits =
          multiAsset && typeof searchLocalRef.current === 'function'
            ? (searchLocalRef.current(query, { limit: 6 }) || []).filter(validItem)
            : multiAsset ? overseasIndices(query) : [];
        const customFetcher = searchAssetsRef.current;
        const fetcher = customFetcher || defaultFetchSearchAssets;
        let data: AssetSearchResponse | null = null;
        let multiHits: AssetSearchItem[] = [];
        try {
          const [fetchedData, extraMulti] = await Promise.all([
            fetcher(query, { signal: controller.signal, limit: 20 }).catch((err: unknown) => {
              const errName = (err as { name?: string })?.name;
              if (errName === 'AbortError' || !multiAsset) throw err;
              return { status: 'ready' as const, items: [], total_count: 0, _err: err };
            }),
            multiAsset && customFetcher
              ? fetchMultiAssetDirectoryItems(query, { signal: controller.signal, limit: 12 })
              : Promise.resolve([]),
          ]);
          multiHits = extraMulti;
          const maybeErr = (fetchedData as { _err?: unknown })?._err;
          if (maybeErr && !localHits.length && !multiHits.length) throw maybeErr;
          data = fetchedData;
        } catch (err: unknown) {
          const errName = (err as { name?: string })?.name;
          if (errName === 'AbortError' || !multiAsset || (!localHits.length && !multiHits.length)) throw err;
          data = { status: 'ready', items: [], total_count: localHits.length + multiHits.length };
        }
        if (!isCurrent()) return [];
        if (!data || !Array.isArray(data.items) || !VALID_RESPONSE_STATUSES.has(data.status)) {
          throw new Error('证券目录响应格式异常，请重试。');
        }
        const finalItems = rankCandidates(
          query,
          [...data.items.filter(validItem), ...multiHits.filter(validItem), ...localHits],
          20,
        )
          .map((item) => ({
            ...item,
            tag: assetCategoryBadge(item.asset, item.exchange || marketLabel(item), item.asset_type),
          }));

        const totalCount = Number.isSafeInteger(data.total_count) ? Number(data.total_count) : 0;
        let nextStatus: AssetSearchStatus =
          data.status === 'ready' && !finalItems.length ? 'empty' : data.status;
        let nextError =
          ['error', 'unavailable'].includes(data.status) && !finalItems.length
            ? '证券目录暂不可用，请重试。'
            : '';

        if (data.status === 'loading' || data.status === 'stale') {
          if (Date.now() - started < maxPollMs) {
            timerRef.current = setTimeout(() => {
              void executeRead(ticket, query, started);
            }, pollMs);
          } else {
            nextStatus = 'error';
            nextError = '证券目录仍未加载完成，请稍后重试。';
          }
        }

        const previous = stateRef.current.items[stateRef.current.selected];
        const prevSelected = finalItems.findIndex((item) => item.asset === previous?.asset && item.asset_type === previous.asset_type);
        const nextSelected = finalItems.length
          ? Math.min(Math.max(0, prevSelected), finalItems.length - 1)
          : -1;

        commitState({
          query,
          items: finalItems,
          status: nextStatus,
          open: true,
          selected: nextSelected,
          error: nextError,
          totalCount,
        });
        return finalItems;
      } catch (err: unknown) {
        if (!isCurrent()) return [];
        const errObj = err as { name?: string; message?: string };
        const errorText =
          errObj?.name === 'AbortError'
            ? '证券目录读取已取消，请重试。'
            : errObj?.message || '证券目录读取失败，请重试。';
        commitState({
          query,
          items: [],
          status: 'error',
          open: true,
          selected: -1,
          error: errorText,
          totalCount: 0,
        });
        return [];
      } finally {
        if (abortRef.current === controller) {
          abortRef.current = null;
        }
      }
    },
    [accountNamespace, commitState, maxPollMs, multiAsset, pollMs, validItem],
  );

  const runImmediateSearch = useCallback(
    async (rawValue: string): Promise<AssetSearchItem[]> => {
      if (disposedRef.current) return [];
      cancelPending();
      const query = normalizeAssetSearch(rawValue);
      if (!query) {
        commitState(INITIAL_STATE);
        return [];
      }
      commitState({
        query,
        items: [],
        selected: -1,
        status: 'loading',
        open: true,
        error: '',
        totalCount: 0,
      });
      return executeRead(generationRef.current, query, Date.now());
    },
    [cancelPending, commitState, executeRead],
  );

  const scheduleSearch = useCallback(
    (rawValue: string) => {
      if (disposedRef.current) return;
      cancelPending();
      const query = normalizeAssetSearch(rawValue);
      if (!query) {
        if (multiAsset) {
          openRecent();
          return;
        }
        commitState(INITIAL_STATE);
        return;
      }
      commitState({
        query,
        items: [],
        selected: -1,
        status: 'loading',
        open: true,
        error: '',
        totalCount: 0,
      });
      const ticket = generationRef.current;
      timerRef.current = setTimeout(() => {
        if (!disposedRef.current && ticket === generationRef.current) {
          void executeRead(ticket, query, Date.now());
        }
      }, debounceMs);
    },
    [cancelPending, commitState, debounceMs, executeRead, multiAsset, openRecent],
  );

  const selectIndex = useCallback(
    (index: number, itemsOverride?: AssetSearchItem[]) => {
      if (disposedRef.current) return;
      const list = itemsOverride || stateRef.current.items;
      if (!itemsOverride && !stateRef.current.open) return;
      if (!Number.isInteger(index) || !validItem(list[index])) return;
      const item = { ...list[index] };
      commitState((prev) => ({ ...prev, open: false }));
      setInputValue('');
      inputRef.current?.blur?.();
      if (multiAsset) {
        recordRecentHistory(item, storageRef.current, ownerRef.current);
      }
      try {
        void Promise.resolve(onSelectRef.current?.(item)).catch(() => {
          // Navigation errors are handled by the caller.
        });
      } catch {
        // Ignore synchronous navigation errors.
      }
    },
    [commitState, multiAsset, validItem],
  );

  // Reset state when account changes.
  useEffect(() => {
    if (ownerRef.current !== accountNamespace) {
      ownerRef.current = accountNamespace;
      cancelPending();
      setInputValue('');
      commitState(INITIAL_STATE);
    }
  }, [accountNamespace, cancelPending, commitState]);

  // Reset input when active route asset changes.
  useEffect(() => {
    if (currentAsset !== currentAssetRef.current) {
      currentAssetRef.current = currentAsset;
      cancelPending();
      setInputValue('');
      commitState(INITIAL_STATE);
    }
  }, [currentAsset, cancelPending, commitState]);

  // Cleanup on unmount.
  useEffect(() => {
    disposedRef.current = false;
    return () => {
      disposedRef.current = true;
      cancelPending();
    };
  }, [cancelPending]);

  // Outside pointerdown closes popup.
  useEffect(() => {
    const onPointerDown = (event: Event) => {
      const slot = slotRef.current;
      if (slot && !slot.contains(event.target as Node | null) && stateRef.current.open) {
        commitState((prev) => (prev.open ? { ...prev, open: false } : prev));
      }
    };
    const doc = slotRef.current?.ownerDocument || (typeof document !== 'undefined' ? document : null);
    doc?.addEventListener?.('pointerdown', onPointerDown);
    return () => {
      doc?.removeEventListener?.('pointerdown', onPointerDown);
    };
  }, [commitState]);

  const handleInputChange = useCallback(
    (event: React.ChangeEvent<HTMLInputElement>) => {
      const nextRaw = event.currentTarget.value;
      setInputValue(nextRaw);
      scheduleSearch(nextRaw);
    },
    [scheduleSearch],
  );

  const handleFocusOrClick = useCallback(() => {
    const normalized = normalizeAssetSearch(inputRef.current?.value ?? inputValue);
    if (normalized) {
      if (!stateRef.current.open) {
        commitState((prev) => ({ ...prev, open: true }));
      }
    } else if (multiAsset && !stateRef.current.open) {
      openRecent();
    }
  }, [commitState, inputValue, multiAsset, openRecent]);

  const handleClear = useCallback(
    (event: React.MouseEvent<HTMLButtonElement>) => {
      event.preventDefault();
      event.stopPropagation();
      cancelPending();
      setInputValue('');
      if (multiAsset) {
        openRecent();
      } else {
        commitState(INITIAL_STATE);
      }
      inputRef.current?.focus?.({ preventScroll: true });
    },
    [cancelPending, commitState, multiAsset, openRecent],
  );

  const handleKeyDown = useCallback(
    (event: React.KeyboardEvent<HTMLInputElement>) => {
      if (event.nativeEvent?.isComposing) return;
      const k = event.key;
      if (k === 'Escape') {
        event.preventDefault();
        if (stateRef.current.open) {
          commitState((prev) => ({ ...prev, open: false }));
        } else if (inputRef.current?.value || inputValue) {
          cancelPending();
          setInputValue('');
          commitState(INITIAL_STATE);
        } else {
          inputRef.current?.blur?.();
        }
        return;
      }

      const cur = stateRef.current;
      const liveRaw = inputRef.current?.value ?? inputValue;
      const effectiveQuery = cur.query || normalizeAssetSearch(liveRaw);
      if (k === 'Enter' && effectiveQuery) {
        event.preventDefault();
        if (cur.items.length > 0 && cur.query === effectiveQuery) {
          selectIndex(Math.max(0, cur.selected));
          return;
        }
        void runImmediateSearch(liveRaw).then((items) => {
          if (!disposedRef.current && items.length > 0) {
            selectIndex(0, items);
          }
        });
        return;
      }

      if (!['ArrowDown', 'ArrowUp', 'Home', 'End', 'Enter'].includes(k)) {
        return;
      }

      if (!cur.items.length) {
        if ((k === 'ArrowDown' || k === 'ArrowUp') && !effectiveQuery && multiAsset) {
          event.preventDefault();
          openRecent();
        }
        return;
      }

      event.preventDefault();
      if (k === 'Enter') {
        selectIndex(Math.max(0, cur.selected));
        return;
      }

      const nextIdx = nextVerticalIndex(k, cur.items.length, cur.selected);
      commitState((prev) => ({
        ...prev,
        open: true,
        selected: nextIdx ?? prev.selected,
      }));
      if (nextIdx !== null && slotRef.current) {
        const optionEl = slotRef.current.querySelector?.(`[data-asset-search-result="${nextIdx}"]`);
        if (optionEl && typeof (optionEl as HTMLElement).scrollIntoView === 'function') {
          (optionEl as HTMLElement).scrollIntoView({ block: 'nearest' });
        }
      }
    },
    [cancelPending, commitState, inputValue, multiAsset, openRecent, runImmediateSearch, selectIndex],
  );

  const popupVisible = Boolean(state.open && (state.query || state.status === 'recent'));
  const isRecent = !state.query && state.status === 'recent';
  const optionId = (idx: number) => `asset-search-option-${idx}`;

  const statusNote = isRecent
    ? (!state.items.length ? '暂无最近浏览记录，输入代码/简称搜索' : '')
    : state.status === 'loading'
      ? '正在准备证券目录…'
      : state.status === 'stale'
        ? '正在更新目录，以下为已保存结果。'
        : state.status === 'empty'
          ? '没有匹配的证券。'
          : state.error || '';

  const showRetry = state.status === 'error' || state.status === 'unavailable';
  const wrapClass = `${className}${inputValue ? ' has-value' : ''}`.trim();

  return (
    <div
      ref={slotRef}
      className={wrapClass}
      data-asset-search-slot=""
      data-rwb-react-asset-search="true"
      data-placeholder={resolvedPlaceholder}
    >
      <div className="asset-code-search">
        <label className="sr-only" htmlFor={inputId}>
          搜索证券：代码、名称或拼音首字母
        </label>
        <input
          ref={inputRef}
          id={inputId}
          type="search"
          maxLength={120}
          role="combobox"
          aria-autocomplete="list"
          aria-controls={listId}
          aria-expanded={popupVisible}
          aria-activedescendant={
            popupVisible && state.selected >= 0 ? optionId(state.selected) : undefined
          }
          autoComplete="off"
          spellCheck={false}
          placeholder={resolvedPlaceholder}
          value={inputValue}
          onChange={handleInputChange}
          onKeyDown={handleKeyDown}
          onFocus={handleFocusOrClick}
          onClick={handleFocusOrClick}
        />
        <div data-asset-search-results="">
          {popupVisible ? (
            <div className={`asset-search-popup${isRecent ? ' is-recent' : ''}`}>
              {isRecent ? (
                <div className="asset-search-recent-head">
                  <span>历史记录</span>
                </div>
              ) : null}
              <div
                id={listId}
                role="listbox"
                aria-label={isRecent ? '历史浏览记录' : '匹配的资产'}
              >
                {state.items.map((item, idx) => (
                  <button
                    key={`${item.asset}-${idx}`}
                    type="button"
                    role="option"
                    id={optionId(idx)}
                    data-asset-search-result={idx}
                    aria-selected={state.selected === idx}
                    onMouseDown={(e) => {
                      e.preventDefault();
                      selectIndex(idx);
                    }}
                    onMouseEnter={() => {
                      if (stateRef.current.selected !== idx) {
                        commitState((prev) => ({ ...prev, selected: idx }));
                      }
                    }}
                  >
                    <span
                      className="asset-search-tag"
                      data-asset-category={assetCategoryBadge(item.asset, item.exchange, item.asset_type)}
                    >
                      {item.tag || assetCategoryBadge(item.asset, item.exchange, item.asset_type)}
                    </span>
                    <span className="asset-search-code">{item.asset}</span>
                    <strong className="asset-search-name">{item.name}</strong>
                  </button>
                ))}
              </div>
              {statusNote ? <p role="status">{statusNote}</p> : null}
              {showRetry ? (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  data-asset-search-retry=""
                  onMouseDown={(e) => {
                    e.preventDefault();
                    void runImmediateSearch(inputRef.current?.value ?? inputValue);
                  }}
                >
                  重试目录查询
                </Button>
              ) : null}
              {isRecent && state.items.length > 0 ? (
                <div className="asset-search-recent-foot">
                  <button
                    type="button"
                    className="asset-search-recent-clear"
                    data-asset-search-clear-recent=""
                    onMouseDown={(e) => {
                      e.preventDefault();
                      e.stopPropagation();
                      clearRecent();
                    }}
                  >
                    删除历史记录
                  </button>
                </div>
              ) : null}
            </div>
          ) : null}
        </div>
      </div>
      <button
        type="button"
        className="rwb-search-clear-btn"
        data-search-clear=""
        aria-label="清空搜索"
        tabIndex={-1}
        hidden={!inputValue}
        onMouseDown={(e) => e.preventDefault()}
        onClick={handleClear}
      >
        ×
      </button>
    </div>
  );
}
