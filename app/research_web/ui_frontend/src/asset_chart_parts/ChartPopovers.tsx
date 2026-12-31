import { useEffect, useRef, useState } from 'react';
import type { AssetChartBenchmarkEntry, AssetChartViewModel } from '../workspace-types';
import { typeLabelFor } from './chartDefaults';

export interface BenchmarkPickerPopoverProps {
  benchmark: AssetChartViewModel['benchmark'];
  hidden: boolean;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSelect: (symbol: string, name?: string) => void;
  onSearch: (query: string) => Promise<AssetChartBenchmarkEntry[]>;
}

export function BenchmarkPickerPopover({
  benchmark,
  hidden,
  open,
  onOpenChange,
  onSelect,
  onSearch,
}: BenchmarkPickerPopoverProps) {
  const rootRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<AssetChartBenchmarkEntry[]>([]);
  const [searching, setSearching] = useState(false);
  const seqRef = useRef(0);

  const activeSym = benchmark.symbol;
  const activeName = benchmark.name || activeSym;
  const noDataSuffix = activeSym && !benchmark.loading && !benchmark.hasBars && benchmark.error ? ' (无数据)' : '';
  const triggerText = activeSym
    ? `对比: ${activeName.slice(0, 6)}${benchmark.loading ? '…' : noDataSuffix}`
    : '对比';

  useEffect(() => {
    if (hidden && open) onOpenChange(false);
  }, [hidden, open, onOpenChange]);

  useEffect(() => {
    if (!open) return;
    setQuery('');
    setResults([]);
    setSearching(false);
    inputRef.current?.focus?.({ preventScroll: true });
  }, [open]);

  useEffect(() => {
    if (!open) return;
    const trimmed = query.trim();
    const seq = ++seqRef.current;
    if (!trimmed) {
      setResults([]);
      setSearching(false);
      return;
    }
    setSearching(true);
    const timer = globalThis.setTimeout(() => {
      void Promise.resolve(onSearch(trimmed))
        .then((items) => {
          if (seq !== seqRef.current) return;
          setResults(Array.isArray(items) ? items.slice(0, 8) : []);
          setSearching(false);
        })
        .catch(() => {
          if (seq !== seqRef.current) return;
          setResults([]);
          setSearching(false);
        });
    }, 120);
    return () => globalThis.clearTimeout(timer);
  }, [open, query, onSearch]);

  useEffect(() => {
    if (!open) return;
    const onDocClick = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        onOpenChange(false);
      }
    };
    const onDocKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        onOpenChange(false);
        triggerRef.current?.focus?.({ preventScroll: true });
      }
    };
    document.addEventListener('click', onDocClick);
    document.addEventListener('keydown', onDocKeyDown, true);
    return () => {
      document.removeEventListener('click', onDocClick);
      document.removeEventListener('keydown', onDocKeyDown, true);
    };
  }, [open, onOpenChange]);

  const trimmedQuery = query.trim();

  return (
    <div
      ref={rootRef}
      className={`kline-compare-menu${open ? ' is-open' : ''}`}
      data-asset-chart-benchmark=""
      hidden={hidden}
    >
      <button
        ref={triggerRef}
        type="button"
        className={`kline-compare-trigger${activeSym ? ' is-active' : ''}`}
        data-asset-benchmark-toggle="1"
        aria-haspopup="true"
        aria-expanded={open}
        aria-label="叠加对比标的"
        title="叠加任意个股、指数、ETF 或可转债对比收益率"
        onClick={(event) => {
          event.stopPropagation();
          onOpenChange(!open);
        }}
      >
        {triggerText}
      </button>
      <div
        className="kline-compare-panel"
        data-asset-benchmark-panel=""
        role="dialog"
        aria-label="选择叠加对比标的"
        aria-hidden={!open}
        onClick={(event) => event.stopPropagation()}
      >
        <div className="kline-compare-search-wrap">
          <input
            ref={inputRef}
            type="search"
            className="kline-compare-input"
            data-asset-benchmark-input=""
            placeholder="代码 / 简称 / 简拼"
            autoComplete="off"
            spellCheck={false}
            aria-label="搜索叠加对比标的"
            value={query}
            onChange={(event) => setQuery(event.currentTarget.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter') {
                event.preventDefault();
                const top = results[0];
                const sym = top?.symbol || trimmedQuery;
                const name = top?.name || '';
                if (sym) {
                  onSelect(sym, name);
                  onOpenChange(false);
                }
              }
            }}
          />
        </div>
        <div className="kline-compare-results" data-asset-benchmark-results="" hidden={!trimmedQuery}>
          {searching && results.length === 0 ? (
            <div className="kline-compare-empty">搜索中…</div>
          ) : results.length === 0 ? (
            <div className="kline-compare-empty">未找到匹配标的，可输入 6 位代码回车直达</div>
          ) : (
            <div className="kline-compare-list">
              {results.map((item) => {
                const badge = typeLabelFor(item.assetType);
                return (
                  <button
                    key={item.symbol}
                    type="button"
                    className={`kline-compare-row${activeSym === item.symbol ? ' is-active' : ''}`}
                    data-asset-benchmark-pick={item.symbol}
                    data-asset-benchmark-name={item.name || item.symbol}
                    onClick={() => {
                      onSelect(item.symbol, item.name || item.symbol);
                      onOpenChange(false);
                    }}
                  >
                    <span className="kline-compare-row-name">
                      {item.name || item.symbol}
                      {badge ? <em className="kline-compare-tag">{badge}</em> : null}
                    </span>
                    <span className="kline-compare-row-code">{item.symbol}</span>
                  </button>
                );
              })}
            </div>
          )}
        </div>
        <div className="kline-compare-defaults" data-asset-benchmark-defaults="" hidden={Boolean(trimmedQuery)}>
          <div className="kline-compare-section">
            <div className="kline-compare-sec-lbl">常用指数</div>
            <div className="kline-compare-chips">
              {benchmark.presets.map((preset) => (
                <button
                  key={preset.symbol}
                  type="button"
                  className={`kline-compare-chip${activeSym === preset.symbol ? ' is-active' : ''}`}
                  data-asset-benchmark-pick={preset.symbol}
                  data-asset-benchmark-name={preset.name}
                  onClick={() => {
                    onSelect(preset.symbol, preset.name);
                    onOpenChange(false);
                  }}
                >
                  {preset.name}
                </button>
              ))}
            </div>
          </div>
          {benchmark.watchlist.length > 0 ? (
            <div className="kline-compare-section" data-asset-benchmark-wl="">
              <div className="kline-compare-sec-lbl">自选快捷对比</div>
              <div className="kline-compare-list">
                {benchmark.watchlist.map((item) => (
                  <button
                    key={item.symbol}
                    type="button"
                    className={`kline-compare-row${activeSym === item.symbol ? ' is-active' : ''}`}
                    data-asset-benchmark-pick={item.symbol}
                    data-asset-benchmark-name={item.name || item.symbol}
                    onClick={() => {
                      onSelect(item.symbol, item.name || item.symbol);
                      onOpenChange(false);
                    }}
                  >
                    <span className="kline-compare-row-name">{item.name || item.symbol}</span>
                    <span className="kline-compare-row-code">{item.symbol}</span>
                  </button>
                ))}
              </div>
            </div>
          ) : null}
        </div>
        <div className="kline-compare-foot" data-asset-benchmark-foot="" hidden={!activeSym}>
          <span className="kline-compare-cur" data-asset-benchmark-cur="">
            {activeSym ? `当前：${activeName}${noDataSuffix}` : ''}
          </span>
          <button
            type="button"
            className="kline-annotate-foot-btn"
            data-asset-benchmark-clear="1"
            onClick={() => {
              onSelect('', '');
              onOpenChange(false);
            }}
          >
            清除对比
          </button>
        </div>
      </div>
    </div>
  );
}

export interface AnnotatePopoverProps {
  annotations: AssetChartViewModel['annotations'];
  hidden: boolean;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onToggle: (id: string, checked: boolean) => void;
  onBulk: (enabled: boolean) => void;
}

export function AnnotatePopover({
  annotations,
  hidden,
  open,
  onOpenChange,
  onToggle,
  onBulk,
}: AnnotatePopoverProps) {
  const rootRef = useRef<HTMLDivElement | null>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const activeCount = annotations.reduce((n, item) => n + (item.checked ? 1 : 0), 0);
  const triggerLabel = activeCount > 0 ? `标注 (${activeCount})` : '标注';

  useEffect(() => {
    if (hidden && open) onOpenChange(false);
  }, [hidden, open, onOpenChange]);

  useEffect(() => {
    if (!open) return;
    const onDocClick = (event: MouseEvent) => {
      if (rootRef.current && !rootRef.current.contains(event.target as Node)) {
        onOpenChange(false);
      }
    };
    const onDocKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        onOpenChange(false);
        triggerRef.current?.focus?.({ preventScroll: true });
      }
    };
    document.addEventListener('click', onDocClick);
    document.addEventListener('keydown', onDocKeyDown, true);
    return () => {
      document.removeEventListener('click', onDocClick);
      document.removeEventListener('keydown', onDocKeyDown, true);
    };
  }, [open, onOpenChange]);

  return (
    <div
      ref={rootRef}
      className={`kline-annotate-menu${open ? ' is-open' : ''}`}
      data-asset-chart-annotate=""
      hidden={hidden}
    >
      <button
        ref={triggerRef}
        type="button"
        className={`kline-annotate-trigger${activeCount > 0 ? ' is-active' : ''}`}
        data-asset-annotate-toggle="1"
        aria-haspopup="true"
        aria-expanded={open}
        aria-label="K线标注多选"
        onClick={(event) => {
          event.stopPropagation();
          onOpenChange(!open);
        }}
      >
        {triggerLabel}
      </button>
      <div
        className="kline-annotate-panel"
        data-asset-annotate-panel=""
        role="group"
        aria-label="K线标注多选"
        aria-hidden={!open}
        onClick={(event) => event.stopPropagation()}
      >
        {annotations.map((item) => (
          <label
            key={item.id}
            className={`kline-annotate-item${item.checked ? ' is-checked' : ''}${item.disabled ? ' is-disabled' : ''}`}
          >
            <input
              type="checkbox"
              data-asset-annotate-item={item.id}
              checked={item.checked}
              disabled={item.disabled}
              onChange={(event) => onToggle(item.id, event.currentTarget.checked)}
            />
            <span className="kline-annotate-item-body">
              <span className="kline-annotate-item-lbl">{item.label}</span>
              <span className="kline-annotate-item-hint">
                {item.disabled ? '日/周/月K可用' : item.hint}
              </span>
            </span>
          </label>
        ))}
        <div className="kline-annotate-foot">
          <button
            type="button"
            className="kline-annotate-foot-btn"
            data-asset-annotate-bulk="all"
            onClick={() => onBulk(true)}
          >
            全选
          </button>
          <button
            type="button"
            className="kline-annotate-foot-btn"
            data-asset-annotate-bulk="clear"
            onClick={() => onBulk(false)}
          >
            清空
          </button>
        </div>
      </div>
    </div>
  );
}
