import React, { useEffect, useRef, useState } from 'react';
import { InlineTokenGlyph } from '../FinGPTRichComposer';
import { ShellIcon } from '../icons';
import { FinGPTDateRangeCalendar } from './FinGPTDateRangeCalendar';
import type {
  CompareDimensionId,
  CompareWindowId,
  MentionTickerItem,
  ReferencedTickerPayload,
} from '../fingpt-m2-types';

const WINDOW_OPTIONS: ReadonlyArray<{ id: Exclude<CompareWindowId, 'custom'>; label: string }> = [
  { id: '1m', label: '近1月' },
  { id: '3m', label: '近3月' },
  { id: '6m', label: '近6月' },
  { id: 'ytd', label: '今年以来' },
  { id: '1y', label: '近1年' },
  { id: '3y', label: '近3年' },
  { id: '5y', label: '近5年' },
];

export const DEFAULT_COMPARE_WINDOW: CompareWindowId = '1y';
export const DEFAULT_COMPARE_DIMENSIONS: CompareDimensionId[] = [
  'performance',
  'profitability',
  'valuation',
  'risk',
];

function pad2(n: number): string {
  return String(n).padStart(2, '0');
}

function toIsoDate(d: Date): string {
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())}`;
}

function resolveCompareDateBounds(
  windowId: CompareWindowId,
  startDate?: string,
  endDate?: string,
): { start: string; end: string } {
  const today = new Date();
  const todayStr = toIsoDate(today);
  if (windowId === 'custom' && startDate) {
    return { start: startDate, end: endDate || todayStr };
  }
  const start = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  if (windowId === '1m') start.setMonth(start.getMonth() - 1);
  else if (windowId === '3m') start.setMonth(start.getMonth() - 3);
  else if (windowId === '6m') start.setMonth(start.getMonth() - 6);
  else if (windowId === 'ytd') start.setMonth(0, 1);
  else if (windowId === '3y') start.setFullYear(start.getFullYear() - 3);
  else if (windowId === '5y') start.setFullYear(start.getFullYear() - 5);
  else start.setFullYear(start.getFullYear() - 1);
  return { start: toIsoDate(start), end: todayStr };
}

function shortIsoDate(iso: string): string {
  return iso.length === 10 ? iso.slice(2) : iso;
}

export function formatCompareRangeLabel(
  windowId: CompareWindowId,
  startDate?: string,
  endDate?: string,
): string {
  const { start, end } = resolveCompareDateBounds(windowId, startDate, endDate);
  return `${shortIsoDate(start)} ~ ${shortIsoDate(end)}`;
}

export function FinGPTInlineTickerSearch({
  selectedSymbols,
  showVsPrefix = false,
  menuDirection = 'auto',
  placeholder = '输入代码或名称…',
  onSearchTickers,
  onPick,
  onClose,
  onBackspaceEmpty,
  keepOpenOnPick = false,
  inputDataAttr = 'data-compare-search-input',
  menuDataAttr = 'data-compare-search-menu',
}: {
  selectedSymbols: string[];
  showVsPrefix?: boolean;
  menuDirection?: 'auto' | 'down';
  placeholder?: string;
  onSearchTickers: (query: string, signal?: AbortSignal) => Promise<MentionTickerItem[]>;
  onPick: (ticker: ReferencedTickerPayload) => void;
  onClose: () => void;
  onBackspaceEmpty?: () => void;
  keepOpenOnPick?: boolean;
  inputDataAttr?: string;
  menuDataAttr?: string;
}) {
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<MentionTickerItem[]>([]);
  const [resultsQuery, setResultsQuery] = useState<string | null>(null);
  const [searching, setSearching] = useState(false);
  const [activeIdx, setActiveIdx] = useState(0);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  const trimmedQuery = query.trim();
  const selectedSet = new Set(selectedSymbols.map((s) => s.trim().toUpperCase()));
  const queryLower = trimmedQuery.toLowerCase();
  const filteredResults = results.filter((item) => {
    if (selectedSet.has(item.symbol.trim().toUpperCase())) return false;
    if (!queryLower) return true;
    if (resultsQuery === trimmedQuery) return true;
    return (
      item.symbol.toLowerCase().includes(queryLower) ||
      (item.name || '').toLowerCase().includes(queryLower)
    );
  });

  useEffect(() => {
    const onPointerDown = (ev: MouseEvent) => {
      if (wrapRef.current && !wrapRef.current.contains(ev.target as Node)) {
        onClose();
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
    };
  }, [onClose]);

  useEffect(() => {
    requestAnimationFrame(() => inputRef.current?.focus());
  }, []);

  useEffect(() => {
    const trimmed = query.trim();
    const timer = window.setTimeout(() => {
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      setSearching(true);
      void onSearchTickers(trimmed, ctrl.signal)
        .then((items) => {
          if (ctrl.signal.aborted) return;
          setResults(items);
          setResultsQuery(trimmed);
          setActiveIdx(0);
        })
        .catch(() => {
          if (ctrl.signal.aborted) return;
          setResults([]);
          setResultsQuery(trimmed);
        })
        .finally(() => {
          if (!ctrl.signal.aborted) setSearching(false);
        });
    }, trimmed ? 120 : 0);
    return () => {
      window.clearTimeout(timer);
    };
  }, [query, onSearchTickers]);

  useEffect(
    () => () => {
      abortRef.current?.abort();
    },
    [],
  );

  const commitCandidate = (item: MentionTickerItem) => {
    onPick({
      symbol: item.symbol,
      name: item.name || item.symbol,
      market: item.market,
      asset_type: item.assetType,
    });
    setQuery('');
    setActiveIdx(0);
    if (keepOpenOnPick) {
      requestAnimationFrame(() => inputRef.current?.focus());
    } else {
      onClose();
    }
  };

  const inputExtraProps = { [inputDataAttr]: 'true' };
  const menuExtraProps = { [menuDataAttr]: 'true' };

  return (
    <div
      className={`fg-compare-search-wrap${menuDirection === 'down' ? ' is-down' : ''}`}
      ref={wrapRef}
      data-compare-search-open="true"
    >
      {showVsPrefix && (
        <span className="fg-compare-vs" aria-hidden="true">
          vs
        </span>
      )}
      <input
        ref={inputRef}
        type="text"
        className="fg-compare-search-input"
        {...inputExtraProps}
        value={query}
        placeholder={placeholder}
        aria-label="搜索并添加对比标的"
        aria-autocomplete="list"
        aria-expanded="true"
        onChange={(e) => {
          setQuery(e.target.value);
          setActiveIdx(0);
        }}
        onKeyDown={(e) => {
          if (e.nativeEvent.isComposing) return;
          if (e.key === 'ArrowDown') {
            e.preventDefault();
            if (filteredResults.length > 0) {
              setActiveIdx((i) => (i + 1) % filteredResults.length);
            }
            return;
          }
          if (e.key === 'ArrowUp') {
            e.preventDefault();
            if (filteredResults.length > 0) {
              setActiveIdx((i) => (i - 1 + filteredResults.length) % filteredResults.length);
            }
            return;
          }
          if (e.key === 'Enter') {
            e.preventDefault();
            const picked = filteredResults[activeIdx] || filteredResults[0];
            if (picked) commitCandidate(picked);
            return;
          }
          if (e.key === 'Escape') {
            e.preventDefault();
            e.stopPropagation();
            onClose();
            return;
          }
          if (e.key === 'Backspace' && !query && onBackspaceEmpty) {
            e.preventDefault();
            onBackspaceEmpty();
          }
        }}
      />

      <div className="fg-compare-search-menu" role="listbox" aria-label="匹配标的" {...menuExtraProps}>
        {searching && filteredResults.length === 0 ? (
          <div className="fg-compare-search-empty">正在检索标的…</div>
        ) : filteredResults.length === 0 ? (
          <div className="fg-compare-search-empty">
            {query.trim() ? `未找到「${query.trim()}」` : '输入代码、简称或拼音检索'}
          </div>
        ) : (
          filteredResults.slice(0, 8).map((item, idx) => {
            const title = item.name && item.name !== item.symbol ? item.name : item.symbol;
            const active = idx === activeIdx;
            return (
              <button
                key={item.symbol}
                type="button"
                role="option"
                aria-selected={active}
                className={`fg-compare-search-item${active ? ' is-active' : ''}`}
                data-compare-search-option={item.symbol}
                onMouseEnter={() => setActiveIdx(idx)}
                onMouseDown={(e) => {
                  e.preventDefault();
                  commitCandidate(item);
                }}
              >
                <span className="fg-compare-search-item-main fg-inline-token--ticker">
                  <InlineTokenGlyph
                    token={{
                      kind: 'ticker',
                      symbol: item.symbol,
                      label: title,
                      asset_type: item.assetType,
                      market: item.market,
                    }}
                    size={14}
                  />
                  <span className="fg-compare-search-item-name">{title}</span>
                  {item.name && item.name !== item.symbol && (
                    <span className="fg-compare-search-item-code is-num">{item.symbol}</span>
                  )}
                </span>
                {item.market && <span className="fg-compare-search-item-meta">{item.market}</span>}
              </button>
            );
          })
        )}
      </div>
    </div>
  );
}

export function FinGPTCompareBar({
  tickers,
  windowId,
  startDate,
  endDate,
  onSelectTimeframe,
  onPickTicker,
  onRemoveTicker,
  onSearchTickers,
  onDoneSearch,
}: {
  tickers: ReferencedTickerPayload[];
  windowId: CompareWindowId;
  startDate?: string;
  endDate?: string;
  onSelectTimeframe: (next: { window: CompareWindowId; startDate?: string; endDate?: string }) => void;
  onPickTicker: (ticker: ReferencedTickerPayload) => void;
  onRemoveTicker: (symbol: string) => void;
  onSearchTickers: (query: string, signal?: AbortSignal) => Promise<MentionTickerItem[]>;
  onDoneSearch?: () => void;
}) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [customView, setCustomView] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);
  const menuWrapRef = useRef<HTMLDivElement | null>(null);
  const canAddMore = tickers.length < 6;
  const resolvedBounds = resolveCompareDateBounds(windowId, startDate, endDate);
  const activeWindowLabel = `${shortIsoDate(resolvedBounds.start)} ~ ${shortIsoDate(resolvedBounds.end)}`;

  useEffect(() => {
    if (!canAddMore && searchOpen) {
      setSearchOpen(false);
    }
  }, [canAddMore, searchOpen]);

  useEffect(() => {
    if (!menuOpen) {
      setCustomView(false);
      return;
    }
    const onPointerDown = (ev: MouseEvent) => {
      if (menuWrapRef.current && !menuWrapRef.current.contains(ev.target as Node)) {
        setMenuOpen(false);
      }
    };
    const onKeyDown = (ev: KeyboardEvent) => {
      if (ev.key === 'Escape') {
        ev.stopPropagation();
        setMenuOpen(false);
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [menuOpen]);

  return (
    <div className="fg-compare-bar" data-compare-bar="true" role="region" aria-label="横向对比配置">
      <div className="fg-compare-targets" data-compare-targets="true">
        {tickers.map((item, idx) => {
          const title = item.name && item.name !== item.symbol ? item.name : item.symbol;
          const showCode = Boolean(item.name && item.name !== item.symbol);
          return (
            <React.Fragment key={item.symbol}>
              {idx > 0 && (
                <span className="fg-compare-vs" aria-hidden="true">
                  vs
                </span>
              )}
              <span className="fg-compare-target fg-inline-token--ticker" data-compare-target={item.symbol}>
                <InlineTokenGlyph
                  token={{
                    kind: 'ticker',
                    symbol: item.symbol,
                    label: title,
                    asset_type: item.asset_type,
                    market: item.market,
                  }}
                  size={14}
                />
                <span className="fg-compare-target-name">{title}</span>
                {showCode && <span className="fg-compare-target-code is-num">{item.symbol}</span>}
                <button
                  type="button"
                  className="fg-compare-target-remove"
                  data-compare-remove={item.symbol}
                  aria-label={`移除对比标的 ${title}`}
                  onClick={() => onRemoveTicker(item.symbol)}
                >
                  <ShellIcon name="close" />
                </button>
              </span>
            </React.Fragment>
          );
        })}

        {canAddMore && searchOpen && (
          <FinGPTInlineTickerSearch
            selectedSymbols={tickers.map((t) => t.symbol)}
            showVsPrefix={tickers.length > 0}
            menuDirection="auto"
            keepOpenOnPick={tickers.length + 1 < 6}
            onSearchTickers={onSearchTickers}
            onPick={(picked) => {
              onPickTicker(picked);
              if (tickers.length + 1 >= 6) {
                setSearchOpen(false);
                onDoneSearch?.();
              }
            }}
            onClose={() => {
              setSearchOpen(false);
              onDoneSearch?.();
            }}
            onBackspaceEmpty={() => {
              const last = tickers[tickers.length - 1];
              if (last) onRemoveTicker(last.symbol);
            }}
          />
        )}

        {canAddMore && !searchOpen && (
          <button
            type="button"
            className={`fg-compare-add-btn${tickers.length >= 2 ? ' is-icon-only' : ''}`}
            data-compare-add-ticker="true"
            aria-label={tickers.length >= 2 ? '继续添加对比标的' : '添加对比标的'}
            data-tooltip={tickers.length >= 2 ? '继续添加标的（最多 6 只）' : undefined}
            onClick={() => {
              setMenuOpen(false);
              setSearchOpen(true);
            }}
          >
            <ShellIcon name="plus" />
            {tickers.length === 0 && <span>添加对比标的</span>}
            {tickers.length === 1 && <span>再选 1 只</span>}
          </button>
        )}
        {tickers.length === 0 && !searchOpen && (
          <span className="fg-compare-hint" data-compare-hint="true">
            至少 2 只
          </span>
        )}
      </div>

      <div className="fg-compare-opts-wrap" ref={menuWrapRef} data-open={menuOpen ? 'true' : undefined}>
        <button
          type="button"
          className="fg-compare-opts-trigger"
          data-compare-opts-trigger="true"
          aria-haspopup="menu"
          aria-expanded={menuOpen}
          aria-label="选择对比时间周期或起止日期"
          onClick={() => {
            setSearchOpen(false);
            setMenuOpen((v) => !v);
          }}
        >
          <span className="is-num">{activeWindowLabel}</span>
          <ShellIcon name="chevronDown" className="ui-icon fg-compare-opts-chev" />
        </button>

        {menuOpen && (
          <div
            className={`fg-compare-win-menu${customView ? ' is-custom' : ''}`}
            role={customView ? 'dialog' : 'menu'}
            aria-label="对比时间选择"
            data-compare-opts-popover="true"
          >
            {!customView ? (
              <>
                {WINDOW_OPTIONS.map((opt) => {
                  const active = windowId === opt.id;
                  return (
                    <button
                      key={opt.id}
                      type="button"
                      role="menuitemradio"
                      aria-checked={active}
                      className={`fg-compare-win-item${active ? ' is-active' : ''}`}
                      data-compare-window={opt.id}
                      onClick={() => {
                        onSelectTimeframe({ window: opt.id });
                        setMenuOpen(false);
                      }}
                    >
                      <span>{opt.label}</span>
                      {active && <ShellIcon name="check" className="ui-icon fg-compare-win-check" />}
                    </button>
                  );
                })}
                <div className="fg-compare-win-divider" role="separator" />
                <button
                  type="button"
                  role="menuitem"
                  className={`fg-compare-win-item fg-compare-win-custom-entry${windowId === 'custom' ? ' is-active' : ''}`}
                  data-compare-window-custom="true"
                  onClick={() => setCustomView(true)}
                >
                  <span>自定义区间…</span>
                  {windowId === 'custom' && <ShellIcon name="check" className="ui-icon fg-compare-win-check" />}
                </button>
              </>
            ) : (
              <FinGPTDateRangeCalendar
                initialStart={resolvedBounds.start}
                initialEnd={windowId === 'custom' ? endDate : undefined}
                onBack={() => setCustomView(false)}
                onApply={({ startDate: s, endDate: e }) => {
                  onSelectTimeframe({ window: 'custom', startDate: s, endDate: e });
                  setMenuOpen(false);
                }}
              />
            )}
          </div>
        )}
      </div>
    </div>
  );
}
