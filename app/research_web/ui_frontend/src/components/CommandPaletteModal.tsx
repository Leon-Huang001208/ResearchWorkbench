import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import type { KeyboardEvent as ReactKeyboardEvent } from 'react';
import { Badge, Button, GlassModal, StateView } from '../components';
import { ShellIcon } from '../icons';
import '../styles/wave5-collab-ux.css';

export type CommandPaletteCategory = 'asset' | 'skill' | 'route' | 'action';

export interface CommandPaletteItem {
  id: string;
  category: CommandPaletteCategory;
  title: string;
  subtitle?: string;
  keywords?: readonly string[];
  shortcut?: string;
  icon?: string;
  badge?: string;
  disabled?: boolean;
  onSelect?: () => void;
  payload?: Record<string, unknown>;
}

export interface CommandPaletteModalProps {
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
  items: readonly CommandPaletteItem[];
  onSelectItem?: (item: CommandPaletteItem) => void;
  asyncSearch?: (query: string, signal?: AbortSignal) => Promise<CommandPaletteItem[]>;
  queryDebounceMs?: number;
  onCopilotQuery?: (query: string) => void;
  placeholder?: string;
  enableGlobalShortcut?: boolean;
  recentIds?: readonly string[];
  emptyTitle?: string;
  className?: string;
}

export async function searchShellAssetsForPalette(
  query: string,
  signal?: AbortSignal,
  fetchImpl: typeof globalThis.fetch | undefined = globalThis.fetch,
): Promise<CommandPaletteItem[]> {
  const cleaned = String(query || '').trim();
  if (!cleaned || typeof fetchImpl !== 'function') return [];

  const encoded = encodeURIComponent(cleaned);
  const readRows = async (
    url: string,
    extractor: (payload: Record<string, unknown>) => Array<Record<string, unknown>>,
  ): Promise<Array<Record<string, unknown>>> => {
    try {
      const resp = await fetchImpl(url, {
        credentials: 'same-origin',
        headers: { Accept: 'application/json' },
        signal,
      });
      if (!resp.ok) return [];
      const payload = (await resp.json()) as Record<string, unknown>;
      return extractor(payload);
    } catch {
      return [];
    }
  };

  const [assetRows, mentionRows] = await Promise.all([
    readRows(`/api/research/assets/search?q=${encoded}&limit=8`, (p) =>
      Array.isArray(p?.items) ? (p.items as Array<Record<string, unknown>>) : [],
    ),
    readRows(`/api/research/fingpt-harness/mentions?q=${encoded}&limit=8`, (p) =>
      Array.isArray(p?.tickers) ? (p.tickers as Array<Record<string, unknown>>) : [],
    ),
  ]);

  const seen = new Set<string>();
  const out: CommandPaletteItem[] = [];
  for (const row of [...assetRows, ...mentionRows]) {
    const symbol = String(row?.asset || row?.symbol || row?.id || '').trim().toUpperCase();
    const name = String(row?.name || symbol).trim();
    if (!symbol || !name || seen.has(symbol)) continue;
    seen.add(symbol);
    const assetType = String(row?.asset_type || 'stock').trim().toLowerCase();
    const exchange = String(row?.exchange || row?.market || symbol.split('.').at(-1) || '').trim();
    const pinyin = String(row?.pinyin || row?.abbr || row?.initials || '').trim();
    const badge =
      assetType === 'etf'
        ? 'ETF'
        : assetType === 'index'
          ? '指数'
          : assetType === 'fund'
            ? '基金'
            : exchange || '标的';

    out.push({
      id: `asset:${symbol}`,
      category: 'asset',
      title: `${name} ${symbol}`,
      subtitle: `${badge} · 打开个股终端与 F9 档案`,
      keywords: [cleaned, symbol, symbol.split('.')[0] || '', name, pinyin, exchange, assetType].filter(Boolean),
      icon: 'candles',
      badge,
      payload: {
        kind: 'asset',
        symbol,
        name,
        assetType,
        href: `#/assets?asset=${encodeURIComponent(symbol)}&type=${encodeURIComponent(assetType || 'stock')}`,
      },
    });
    if (out.length >= 10) break;
  }
  return out;
}

const CATEGORY_ORDER: readonly CommandPaletteCategory[] = ['asset', 'skill', 'route', 'action'];
const EMPTY_RECENT_IDS: readonly string[] = [];

const CATEGORY_LABELS: Record<CommandPaletteCategory, string> = {
  asset: '标的资产',
  skill: '研究技能',
  route: '页面导航',
  action: '快捷指令',
};

const CATEGORY_DEFAULT_ICONS: Record<CommandPaletteCategory, string> = {
  asset: 'candles',
  skill: 'spark',
  route: 'layers',
  action: 'zap',
};

export function isCommandPaletteShortcut(
  event: Pick<KeyboardEvent, 'key' | 'metaKey' | 'ctrlKey' | 'altKey' | 'shiftKey'>,
): boolean {
  return (
    (Boolean(event.metaKey) || Boolean(event.ctrlKey)) &&
    !event.altKey &&
    !event.shiftKey &&
    typeof event.key === 'string' &&
    event.key.toLowerCase() === 'k'
  );
}

function scoreCommandItem(
  item: CommandPaletteItem,
  tokens: readonly string[],
  recentSet: ReadonlySet<string>,
): number {
  const titleLower = item.title.toLowerCase();
  const subtitleLower = (item.subtitle || '').toLowerCase();
  const idLower = item.id.toLowerCase();
  const badgeLower = (item.badge || '').toLowerCase();
  const keywordJoined = (item.keywords || []).join(' ').toLowerCase();
  const haystack = `${titleLower} ${subtitleLower} ${idLower} ${badgeLower} ${keywordJoined}`;

  if (tokens.length === 0) {
    return recentSet.has(item.id) ? 200 : 100;
  }

  let score = 0;
  for (const token of tokens) {
    if (!haystack.includes(token)) return -1;
    if (titleLower === token || idLower === token) score += 120;
    else if (titleLower.startsWith(token) || idLower.startsWith(token)) score += 80;
    else if (titleLower.includes(token)) score += 50;
    else if (keywordJoined.includes(token)) score += 35;
    else score += 20;
  }
  if (recentSet.has(item.id)) score += 15;
  return score;
}

export function filterCommandPaletteItems(
  items: readonly CommandPaletteItem[],
  query: string,
  categoryFilter: CommandPaletteCategory | 'all' = 'all',
  recentIds: readonly string[] = [],
): CommandPaletteItem[] {
  const tokens = query
    .trim()
    .toLowerCase()
    .split(/\s+/)
    .filter(Boolean);
  const recentSet = new Set(recentIds);
  const scored: Array<{ item: CommandPaletteItem; score: number; index: number }> = [];

  for (let index = 0; index < items.length; index += 1) {
    const item = items[index];
    if (categoryFilter !== 'all' && item.category !== categoryFilter) continue;
    const score = scoreCommandItem(item, tokens, recentSet);
    if (score >= 0) {
      scored.push({ item, score, index });
    }
  }

  scored.sort((a, b) => {
    if (b.score !== a.score) return b.score - a.score;
    return a.index - b.index;
  });
  return scored.map((entry) => entry.item);
}

export function groupCommandPaletteItems(
  items: readonly CommandPaletteItem[],
): Array<{ category: CommandPaletteCategory; label: string; items: CommandPaletteItem[] }> {
  const buckets = new Map<CommandPaletteCategory, CommandPaletteItem[]>();
  for (const category of CATEGORY_ORDER) {
    buckets.set(category, []);
  }
  for (const item of items) {
    const bucket = buckets.get(item.category);
    if (bucket) bucket.push(item);
  }
  const groups: Array<{ category: CommandPaletteCategory; label: string; items: CommandPaletteItem[] }> = [];
  for (const category of CATEGORY_ORDER) {
    const list = buckets.get(category) || [];
    if (list.length > 0) {
      groups.push({ category, label: CATEGORY_LABELS[category], items: list });
    }
  }
  return groups;
}

export function CommandPaletteModal({
  open: controlledOpen,
  onOpenChange,
  items,
  onSelectItem,
  asyncSearch,
  queryDebounceMs = 120,
  onCopilotQuery,
  placeholder = '搜索标的（支持拼音首字母如 tftx）、技能、页面路由或问 AI Copilot…',
  enableGlobalShortcut = true,
  recentIds = EMPTY_RECENT_IDS,
  emptyTitle = '未找到匹配的命令或标的',
  className,
}: CommandPaletteModalProps) {
  const [uncontrolledOpen, setUncontrolledOpen] = useState(false);
  const isControlled = controlledOpen !== undefined;
  const open = isControlled ? Boolean(controlledOpen) : uncontrolledOpen;

  const setOpen = useCallback(
    (next: boolean) => {
      if (!isControlled) setUncontrolledOpen(next);
      onOpenChange?.(next);
    },
    [isControlled, onOpenChange],
  );

  const [query, setQuery] = useState('');
  const [categoryFilter, setCategoryFilter] = useState<CommandPaletteCategory | 'all'>('all');
  const [activeIndex, setActiveIndex] = useState(0);
  const [remoteItems, setRemoteItems] = useState<CommandPaletteItem[]>([]);
  const [remoteLoading, setRemoteLoading] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const listboxId = useId();

  useEffect(() => {
    if (!enableGlobalShortcut || typeof window === 'undefined') return;
    const onGlobalKeyDown = (event: KeyboardEvent) => {
      if (!isCommandPaletteShortcut(event)) return;
      event.preventDefault();
      setOpen(!open);
    };
    window.addEventListener('keydown', onGlobalKeyDown);
    return () => window.removeEventListener('keydown', onGlobalKeyDown);
  }, [enableGlobalShortcut, open, setOpen]);

  useEffect(() => {
    if (!open) {
      setQuery('');
      setCategoryFilter('all');
      setActiveIndex(0);
      setRemoteItems([]);
      setRemoteLoading(false);
      return;
    }
    inputRef.current?.focus?.({ preventScroll: true });
  }, [open]);

  useEffect(() => {
    const trimmed = query.trim();
    if (!open || !asyncSearch || !trimmed) {
      setRemoteItems([]);
      setRemoteLoading(false);
      return;
    }
    let cancelled = false;
    const controller = typeof AbortController !== 'undefined' ? new AbortController() : null;
    const runSearch = async () => {
      setRemoteLoading(true);
      try {
        const fetched = await asyncSearch(trimmed, controller?.signal);
        if (!cancelled) {
          setRemoteItems(Array.isArray(fetched) ? fetched : []);
        }
      } catch {
        if (!cancelled) setRemoteItems([]);
      } finally {
        if (!cancelled) setRemoteLoading(false);
      }
    };

    const delay = Math.max(0, queryDebounceMs);
    if (delay === 0) {
      void runSearch();
      return () => {
        cancelled = true;
        controller?.abort?.();
      };
    }
    const timer = globalThis.setTimeout(() => {
      void runSearch();
    }, delay);
    return () => {
      cancelled = true;
      globalThis.clearTimeout(timer);
      controller?.abort?.();
    };
  }, [open, query, asyncSearch, queryDebounceMs]);

  const combinedItems = useMemo(() => {
    const trimmed = query.trim();
    const merged: CommandPaletteItem[] = [];
    const seen = new Set<string>();
    for (const item of remoteItems) {
      if (!seen.has(item.id)) {
        seen.add(item.id);
        merged.push(item);
      }
    }
    for (const item of items) {
      if (!seen.has(item.id)) {
        seen.add(item.id);
        merged.push(item);
      }
    }
    if (trimmed && onCopilotQuery) {
      const copilotId = `copilot-query:${trimmed}`;
      if (!seen.has(copilotId)) {
        merged.push({
          id: copilotId,
          category: 'action',
          title: `问 AI Copilot：「${trimmed}」`,
          subtitle: '带入当前关键词启动 FinGPT 投研对话',
          keywords: [trimmed, 'ai', 'copilot', 'fingpt'],
          icon: 'spark',
          badge: 'Copilot',
          onSelect: () => onCopilotQuery(trimmed),
          payload: { kind: 'copilot', query: trimmed },
        });
      }
    }
    return merged;
  }, [items, remoteItems, query, onCopilotQuery]);

  const categoryCounts = useMemo(() => {
    const allFiltered = filterCommandPaletteItems(combinedItems, query, 'all', recentIds);
    const counts: Record<CommandPaletteCategory | 'all', number> = {
      all: allFiltered.length,
      asset: 0,
      skill: 0,
      route: 0,
      action: 0,
    };
    for (const item of allFiltered) {
      counts[item.category] += 1;
    }
    return counts;
  }, [combinedItems, query, recentIds]);

  const filteredItems = useMemo(
    () => filterCommandPaletteItems(combinedItems, query, categoryFilter, recentIds),
    [combinedItems, query, categoryFilter, recentIds],
  );

  const grouped = useMemo(() => groupCommandPaletteItems(filteredItems), [filteredItems]);
  const orderedItems = useMemo(() => grouped.flatMap((group) => group.items), [grouped]);
  const orderedIdsKey = useMemo(
    () => orderedItems.map((item) => `${item.id}:${item.disabled ? '1' : '0'}`).join('\0'),
    [orderedItems],
  );

  useEffect(() => {
    const firstEnabled = orderedItems.findIndex((item) => !item.disabled);
    setActiveIndex(firstEnabled >= 0 ? firstEnabled : 0);
  }, [orderedIdsKey]);

  const moveSelection = useCallback(
    (step: 1 | -1) => {
      if (orderedItems.length === 0) return;
      for (let offset = 1; offset <= orderedItems.length; offset += 1) {
        const nextIdx = (activeIndex + step * offset + orderedItems.length) % orderedItems.length;
        if (!orderedItems[nextIdx]?.disabled) {
          setActiveIndex(nextIdx);
          return;
        }
      }
    },
    [activeIndex, orderedItems],
  );

  const executeItem = useCallback(
    (item: CommandPaletteItem | undefined) => {
      if (!item || item.disabled) return;
      item.onSelect?.();
      onSelectItem?.(item);
      setOpen(false);
    },
    [onSelectItem, setOpen],
  );

  const handleInputKeyDown = (event: ReactKeyboardEvent<HTMLInputElement>) => {
    if (event.nativeEvent?.isComposing) return;
    if (event.key === 'ArrowDown') {
      event.preventDefault();
      moveSelection(1);
    } else if (event.key === 'ArrowUp') {
      event.preventDefault();
      moveSelection(-1);
    } else if (event.key === 'Home') {
      event.preventDefault();
      const first = orderedItems.findIndex((item) => !item.disabled);
      if (first >= 0) setActiveIndex(first);
    } else if (event.key === 'End') {
      event.preventDefault();
      for (let i = orderedItems.length - 1; i >= 0; i -= 1) {
        if (!orderedItems[i]?.disabled) {
          setActiveIndex(i);
          break;
        }
      }
    } else if (event.key === 'Enter') {
      event.preventDefault();
      executeItem(orderedItems[activeIndex]);
    } else if (event.key === 'Escape') {
      event.preventDefault();
      setOpen(false);
    }
  };

  const activeItem = orderedItems[activeIndex];
  const activeOptionId = activeItem ? `${listboxId}-opt-${activeItem.id}` : undefined;
  let runningIndex = 0;

  return (
    <GlassModal
      title="全局命令面板"
      open={open}
      onClose={() => setOpen(false)}
      size="md"
      className={['rwb-cmdk-dialog', className].filter(Boolean).join(' ')}
      headerActions={<kbd className="rwb-cmdk-kbd">⌘K</kbd>}
    >
      <div className="rwb-cmdk-search-row">
        <span className="rwb-cmdk-search-icon" aria-hidden="true">
          <ShellIcon name="search" className="ui-icon" />
        </span>
        <input
          ref={inputRef}
          type="text"
          role="combobox"
          className="rwb-cmdk-input"
          data-autofocus="true"
          data-cmdk-input="true"
          placeholder={placeholder}
          value={query}
          aria-label="搜索标的、技能、路由或快捷指令"
          aria-expanded={open}
          aria-controls={listboxId}
          aria-activedescendant={activeOptionId}
          aria-autocomplete="list"
          onChange={(event) => setQuery(event.currentTarget.value)}
          onKeyDown={handleInputKeyDown}
        />
        {query ? (
          <Button
            variant="ghost"
            size="sm"
            aria-label="清空搜索"
            data-tooltip="清空搜索"
            onClick={() => {
              setQuery('');
              inputRef.current?.focus?.({ preventScroll: true });
            }}
          >
            <ShellIcon name="close" className="ui-icon" />
          </Button>
        ) : null}
      </div>

      <div className="rwb-cmdk-filters" role="group" aria-label="命令分类筛选">
        {(['all', ...CATEGORY_ORDER] as const).map((cat) => (
          <button
            key={cat}
            type="button"
            className="rwb-cmdk-filter-btn"
            aria-pressed={categoryFilter === cat}
            data-cmdk-filter={cat}
            onClick={() => setCategoryFilter(cat)}
          >
            <span>{cat === 'all' ? '全部' : CATEGORY_LABELS[cat]}</span>
            <span className="rwb-cmdk-filter-count">{categoryCounts[cat]}</span>
          </button>
        ))}
      </div>

      <div id={listboxId} className="rwb-cmdk-list" role="listbox" aria-label="命令搜索结果">
        {remoteLoading ? (
          <div className="rwb-cmdk-loading" role="status" aria-live="polite" data-cmdk-loading="true">
            <ShellIcon name="spinner" className="ui-icon rwb-state-spinner" />
            <span>正在检索全市场标的与拼音缩写…</span>
          </div>
        ) : null}
        {orderedItems.length === 0 ? (
          <StateView
            variant="empty"
            title={emptyTitle}
            action={
              query || categoryFilter !== 'all' ? (
                <Button
                  variant="secondary"
                  size="sm"
                  onClick={() => {
                    setQuery('');
                    setCategoryFilter('all');
                  }}
                >
                  重置筛选
                </Button>
              ) : undefined
            }
          >
            尝试输入证券代码、技能名称或页面路由关键词。
          </StateView>
        ) : (
          grouped.map((group) => (
            <div key={group.category} className="rwb-cmdk-group" role="group" aria-label={group.label}>
              <div className="rwb-cmdk-group-label">{group.label}</div>
              {group.items.map((item) => {
                const currentIdx = runningIndex;
                runningIndex += 1;
                const isActive = currentIdx === activeIndex;
                return (
                  <button
                    key={item.id}
                    id={`${listboxId}-opt-${item.id}`}
                    type="button"
                    role="option"
                    aria-selected={isActive}
                    disabled={item.disabled}
                    data-cmdk-item-id={item.id}
                    data-cmdk-category={item.category}
                    className={`rwb-cmdk-item${isActive ? ' is-active' : ''}`}
                    onMouseEnter={() => {
                      if (!item.disabled) setActiveIndex(currentIdx);
                    }}
                    onClick={() => executeItem(item)}
                  >
                    <span className="rwb-cmdk-item-icon" aria-hidden="true">
                      <ShellIcon
                        name={item.icon || CATEGORY_DEFAULT_ICONS[item.category]}
                        className="ui-icon"
                      />
                    </span>
                    <span className="rwb-cmdk-item-copy">
                      <span className="rwb-cmdk-item-title" data-tooltip={item.title}>
                        {item.title}
                      </span>
                      {item.subtitle ? (
                        <span className="rwb-cmdk-item-subtitle" data-tooltip={item.subtitle}>
                          {item.subtitle}
                        </span>
                      ) : null}
                    </span>
                    <span className="rwb-cmdk-item-meta">
                      {item.badge ? (
                        <Badge tone="neutral" size="sm">
                          {item.badge}
                        </Badge>
                      ) : null}
                      {item.shortcut ? <kbd className="rwb-cmdk-kbd">{item.shortcut}</kbd> : null}
                    </span>
                  </button>
                );
              })}
            </div>
          ))
        )}
      </div>

      <div className="rwb-cmdk-footer">
        <div className="rwb-cmdk-hints">
          <span className="rwb-cmdk-hint">
            <kbd className="rwb-cmdk-kbd">↑↓</kbd> 选择
          </span>
          <span className="rwb-cmdk-hint">
            <kbd className="rwb-cmdk-kbd">↵</kbd> 执行
          </span>
          <span className="rwb-cmdk-hint">
            <kbd className="rwb-cmdk-kbd">Esc</kbd> 关闭
          </span>
        </div>
        <span className="rwb-cmdk-filter-count">{orderedItems.length} 项结果</span>
      </div>
    </GlassModal>
  );
}
