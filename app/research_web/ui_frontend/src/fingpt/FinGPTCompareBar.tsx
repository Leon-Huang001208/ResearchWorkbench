import React, { useEffect, useRef, useState } from 'react';
import { InlineTokenGlyph } from '../FinGPTRichComposer';
import { ShellIcon } from '../icons';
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

function todayIsoDate(): string {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

function defaultCustomStartIso(): string {
  const now = new Date();
  now.setMonth(now.getMonth() - 6);
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
}

export function formatCompareRangeLabel(
  windowId: CompareWindowId,
  startDate?: string,
  endDate?: string,
): string {
  if (windowId === 'custom' && startDate) {
    if (endDate) {
      if (startDate.slice(0, 4) === endDate.slice(0, 4)) {
        return `${startDate} ~ ${endDate.slice(5)}`;
      }
      return `${startDate.slice(2)} ~ ${endDate.slice(2)}`;
    }
    return `${startDate} 起`;
  }
  return WINDOW_OPTIONS.find((w) => w.id === windowId)?.label || '近1年';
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
  const [draftStart, setDraftStart] = useState(() => startDate || defaultCustomStartIso());
  const [draftEnd, setDraftEnd] = useState(() => endDate || '');
  const [dateError, setDateError] = useState('');
  const [searchOpen, setSearchOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<MentionTickerItem[]>([]);
  const [resultsQuery, setResultsQuery] = useState<string | null>(null);
  const [searching, setSearching] = useState(false);
  const [activeIdx, setActiveIdx] = useState(0);
  const menuWrapRef = useRef<HTMLDivElement | null>(null);
  const searchWrapRef = useRef<HTMLDivElement | null>(null);
  const searchInputRef = useRef<HTMLInputElement | null>(null);
  const searchAbortRef = useRef<AbortController | null>(null);
  const canAddMore = tickers.length < 6;
  const activeWindowLabel = formatCompareRangeLabel(windowId, startDate, endDate);
  const maxIso = todayIsoDate();

  const trimmedQuery = query.trim();
  const selectedSet = new Set(tickers.map((t) => t.symbol.trim().toUpperCase()));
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
    if (!canAddMore && searchOpen) {
      setSearchOpen(false);
      setQuery('');
    }
  }, [canAddMore, searchOpen]);

  useEffect(() => {
    if (!menuOpen) {
      setCustomView(false);
      setDateError('');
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

  useEffect(() => {
    if (!searchOpen) {
      searchAbortRef.current?.abort();
      searchAbortRef.current = null;
      return;
    }
    const onPointerDown = (ev: MouseEvent) => {
      if (searchWrapRef.current && !searchWrapRef.current.contains(ev.target as Node)) {
        setSearchOpen(false);
        setQuery('');
      }
    };
    document.addEventListener('mousedown', onPointerDown);
    return () => {
      document.removeEventListener('mousedown', onPointerDown);
    };
  }, [searchOpen]);

  useEffect(() => {
    if (!searchOpen) return;
    requestAnimationFrame(() => searchInputRef.current?.focus());
  }, [searchOpen]);

  useEffect(() => {
    if (!searchOpen) return;
    const trimmed = query.trim();
    const timer = window.setTimeout(() => {
      searchAbortRef.current?.abort();
      const ctrl = new AbortController();
      searchAbortRef.current = ctrl;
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
  }, [searchOpen, query, onSearchTickers]);

  useEffect(
    () => () => {
      searchAbortRef.current?.abort();
    },
    [],
  );

  const commitCandidate = (item: MentionTickerItem) => {
    onPickTicker({
      symbol: item.symbol,
      name: item.name || item.symbol,
      market: item.market,
      asset_type: item.assetType,
    });
    setQuery('');
    setActiveIdx(0);
    if (tickers.length + 1 >= 6) {
      setSearchOpen(false);
      onDoneSearch?.();
    } else {
      requestAnimationFrame(() => searchInputRef.current?.focus());
    }
  };

  const applyCustomDates = () => {
    const s = draftStart.trim();
    const e = draftEnd.trim();
    if (!s) {
      setDateError('请选择开始日期');
      return;
    }
    if (s > maxIso) {
      setDateError('开始日期不能晚于今天');
      return;
    }
    if (e && e > maxIso) {
      setDateError('截止日期不能晚于今天');
      return;
    }
    if (e && s >= e) {
      setDateError('开始日期必须早于截止日期');
      return;
    }
    setDateError('');
    onSelectTimeframe({ window: 'custom', startDate: s, endDate: e || undefined });
    setMenuOpen(false);
  };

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
          <div className="fg-compare-search-wrap" ref={searchWrapRef} data-compare-search-open="true">
            {tickers.length > 0 && (
              <span className="fg-compare-vs" aria-hidden="true">
                vs
              </span>
            )}
            <input
              ref={searchInputRef}
              type="text"
              className="fg-compare-search-input"
              data-compare-search-input="true"
              value={query}
              placeholder="输入代码或名称…"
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
                  setSearchOpen(false);
                  setQuery('');
                  onDoneSearch?.();
                  return;
                }
                if (e.key === 'Backspace' && !query && tickers.length > 0) {
                  e.preventDefault();
                  const last = tickers[tickers.length - 1];
                  if (last) onRemoveTicker(last.symbol);
                }
              }}
            />

            <div className="fg-compare-search-menu" role="listbox" aria-label="匹配标的" data-compare-search-menu="true">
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
          <span className={windowId === 'custom' ? 'is-num' : undefined}>{activeWindowLabel}</span>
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
                  onClick={() => {
                    setDraftStart(startDate || defaultCustomStartIso());
                    setDraftEnd(endDate || '');
                    setDateError('');
                    setCustomView(true);
                  }}
                >
                  <span>自定义区间…</span>
                  {windowId === 'custom' && <ShellIcon name="check" className="ui-icon fg-compare-win-check" />}
                </button>
              </>
            ) : (
              <div className="fg-compare-date-panel" data-compare-date-panel="true">
                <button
                  type="button"
                  className="fg-compare-date-back"
                  onClick={() => {
                    setDateError('');
                    setCustomView(false);
                  }}
                >
                  ← 返回预设
                </button>
                <label className="fg-compare-date-field">
                  <span className="fg-compare-date-label">起始</span>
                  <input
                    type="date"
                    className="fg-compare-date-input is-num"
                    data-compare-date-start="true"
                    value={draftStart}
                    max={draftEnd || maxIso}
                    onChange={(e) => {
                      setDraftStart(e.target.value);
                      setDateError('');
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        applyCustomDates();
                      }
                    }}
                  />
                </label>
                <label className="fg-compare-date-field">
                  <span className="fg-compare-date-label">截止</span>
                  <input
                    type="date"
                    className="fg-compare-date-input is-num"
                    data-compare-date-end="true"
                    value={draftEnd}
                    min={draftStart || undefined}
                    max={maxIso}
                    placeholder="至今"
                    onChange={(e) => {
                      setDraftEnd(e.target.value);
                      setDateError('');
                    }}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        applyCustomDates();
                      }
                    }}
                  />
                </label>
                {dateError && (
                  <div className="fg-compare-date-error" role="alert">
                    {dateError}
                  </div>
                )}
                <div className="fg-compare-date-actions">
                  {draftEnd ? (
                    <button
                      type="button"
                      className="fg-compare-date-clear"
                      onClick={() => {
                        setDraftEnd('');
                        setDateError('');
                      }}
                    >
                      设至今日
                    </button>
                  ) : (
                    <span className="fg-compare-date-note">截止留空即至今</span>
                  )}
                  <button
                    type="button"
                    className="fg-compare-date-apply"
                    data-compare-date-apply="true"
                    onClick={applyCustomDates}
                  >
                    应用
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
